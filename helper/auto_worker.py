# helper/auto_worker.py
"""Auto Rename: source channel post -> MongoDB queue -> one worker renames the files one by one.

Per file: rules -> backup -> download -> new name -> new title + our metadata (no re-encode) -> thumbnail
-> caption -> upload to the destination channel, or replace the file in the source post -> delete temp files.

Telegram numbers a channel's posts 1, 2, 3 ... so a source is read by number, from the last post that was read
("last_msg_id") to the newest one. A new post only wakes the reader. That keeps the order of the channel, and also
finds the posts made while the bot was offline or the pipeline was off. The queue survives restarts.

Helper bots and accounts (helper/helpers.py) take files of the Library from the same queue, each one its own file.
Premium accounts do the files that are too big for bots, the bots do all others.

"Pipeline" is the name in the code for one Auto Rename job of a user; "job" is one file in the queue.
"""
import asyncio
import functools
import html
import logging
import os
import re
import shutil
import time
from datetime import timedelta

import psutil
from pyrogram import Client, StopTransmission, enums
from pyrogram.errors import BadRequest, FloodWait, Forbidden, NotAcceptable
from pyrogram.types import InputMediaAudio, InputMediaDocument, InputMediaVideo

from helper import queue_db as qdb
from helper.database import count_rename, find_one
from helper.ffmpeg import ai_rename_file
from helper.media_tools import clean_metadata, has_av, probe
from helper.menus import STYLE, esc, keyboard
from helper.name_cleaner import literal, render_name, safe_name, split_ext
from helper.pictures import picture_settings, prepare_pictures
from helper.progress import humanbytes
from helper.smart_name import NAME_FORMAT, add_tag, file_details, new_caption, new_name, read_details, short_name

log = logging.getLogger("auto")

WORK_ROOT = os.path.join("downloads", "auto")
BOT_UPLOAD_LIMIT = 2_090_000_000          # bots can't upload more than ~2GB
PREMIUM_UPLOAD_LIMIT = 4_190_000_000      # Telegram Premium accounts: 4GB
PROGRESS_SAVE_INTERVAL = 10               # seconds between progress writes to MongoDB
READ_SIZE = 100                           # posts read from a source at once
SETTLE = 2                                # seconds to wait for more posts that come in together
LOOK_EVERY = 300                          # seconds between looks for posts that Telegram did not announce
LONG_WAIT = 60                            # a helper bot gives its file back when Telegram asks for a longer wait
RIGHTS_EVERY = 300                        # seconds between looks whether a helper bot got its missing rights
FILE_MEMORY = 100 * 1024 ** 2              # what one file needs at most (measured: about 60 MB)
FREE_MEMORY = 200 * 1024 ** 2              # always left for the rest of the server
BUSY_PROCESSOR = 90                       # percent; then no other file starts
LEFT_LIST = 20                            # forwarded posts in one message to the user ...
LEFT_MOST = 100                           # ... and in all messages about one look at the source
VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm", ".ts", ".m2ts", ".flv", ".wmv", ".mpg", ".mpeg", ".vob", ".3gp"}

_bot: Client = None
_user: Client = None
_wake = asyncio.Event()     # there is a file to rename
_posted = asyncio.Event()   # there is something to read in a source channel
_tasks = []
_helpers = {}   # Telegram ID -> {"client", "task", "on", "state": what it does, "files", "bytes": done since the start}
_running = {}   # job number -> {"job", "cancel", "need": bytes on the disk}, the files being renamed now
_pipes = []     # all pipelines, on or off
_first = {}     # source chat id -> first new post seen, for pipelines that start with it
_newest = {}    # source chat id -> newest post seen
_starting = asyncio.Lock()  # the bots look one after the other whether the server has room for a file


class PermanentError(Exception):
    """A failure that retrying won't fix (file too big, not enough rights...)."""


class Skipped(Exception):
    """The file is not renamed, and that is fine."""


class DiskFull(Exception):
    """The files of the other bots need the space now. Later there is room."""


# ------------------------------------------------------------------ pipeline cache

async def reload_sources():
    global _pipes
    _pipes = await qdb.list_pipelines()
    for seen in (_first, _newest):  # these numbers go stale when nobody watches the channel any more
        for chat_id in set(seen) - {p["source_id"] for p in _pipes}:
            del seen[chat_id]


def client_for(kind):
    return _user if kind == "user" and _user else _bot


def media_of(message):
    return message.video or message.document or message.audio


def pipe_title(p):
    return f"{p['source_title']} → {p['dest_title']}" if p["mode"] == "dest" else f"{p['source_title']} ♻️"


async def tell(owner_id, text, *rows):
    try:
        # Telegram may refuse a message with an empty keyboard
        await _bot.send_message(owner_id, text, reply_markup=keyboard(*rows) if rows else None, **STYLE)
    except Exception:
        log.info("This did not reach user %s: %s", owner_id, text)
        log.exception("Could not send a message to user %s", owner_id)


# ------------------------------------------------------------------ rights

async def missing_rights(p, client=None):
    """What the pipeline's account (or this helper bot) can't do in its channels, in words for the user. Empty when all is fine."""
    if p["client"] == "user" and not _user:
        return ["your premium account is not connected (STRING_SESSION)"]
    source = []
    if p["mode"] == "replace":
        source.append(("can_edit_messages", "Edit messages"))
    elif p["delete_source"]:
        source.append(("can_delete_messages", "Delete messages"))
    post = [("can_post_messages", "Post messages")]
    channels = [(p["source_id"], p["source_title"], source)]
    if p["mode"] == "dest":
        channels.append((p["dest_id"], p["dest_title"], post))
    if p["backup_id"]:
        channels.append((p["backup_id"], p["backup_title"], post))

    missing = []
    for chat_id, title, rights in channels:
        try:
            me = await (client or client_for(p["client"])).get_chat_member(chat_id, "me")
        except (BadRequest, Forbidden, NotAcceptable, KeyError, ValueError):
            missing.append(f"{title}: add it to the channel")
            continue
        if me.status == enums.ChatMemberStatus.OWNER:
            continue
        if me.status == enums.ChatMemberStatus.ADMINISTRATOR:
            missing += [f"{title}: {words}" for right, words in rights if not getattr(me.privileges, right, False)]
        elif p["client"] == "bot" or rights:  # a bot only gets a channel's posts as an admin
            missing.append(f"{title}: make it an admin" + "".join(f" with '{words}'" for _, words in rights))
        elif me.status in (enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED):
            missing.append(f"{title}: add it to the channel")
    return missing


async def _lost_rights(p, helper):
    """After an error: the file is not to blame when the helper bot lost its rights."""
    try:
        return bool(await missing_rights({**p, "client": "bot"}, helper))
    except Exception:
        return False  # for example, no connection


async def _paused_without_rights(p):
    """After an error: if the account lost its rights, switch the pipeline off instead of failing every file."""
    try:
        missing = await missing_rights(p)
    except Exception:
        return False  # for example, no connection
    if missing:
        await qdb.update_pipeline(p["pid"], enabled=False)
        await reload_sources()
        await tell(p["owner_id"], f"⏸ <b>Auto Rename #{p['pid']} is off now</b>\n{esc(pipe_title(p))}\n\n<b>"
                                  f"{'Your premium account' if p['client'] == 'user' else 'This bot'} needs:</b>\n"
                   + "\n".join(f"• {esc(m)}" for m in missing) + "\n\nNo file is lost. Give the rights back, then press Start.",
                   [("⚡ Open", f"ar:open:{p['pid']}")])
    return bool(missing)


# ------------------------------------------------------------------ reading the sources

async def handle_post(message):
    """Called for every new file in a channel that the bot or the premium account can see."""
    chat_id = message.chat.id
    if any(p["source_id"] == chat_id for p in _pipes):
        _first[chat_id] = min(_first.get(chat_id, message.id), message.id)
        _newest[chat_id] = max(_newest.get(chat_id, 0), message.id)
        _posted.set()


async def newest_post(kind, chat_id):
    """The number of a channel's newest post, or None. Bots may not ask for it, they only know the posts they saw."""
    if kind == "user":
        async for message in _user.get_chat_history(chat_id, limit=1):
            return message.id
        return 0
    return _newest.get(chat_id)


def look():
    """Read the sources now."""
    _posted.set()


async def _read_loop():
    while True:
        _posted.clear()
        for pid in [p["pid"] for p in _pipes]:
            try:
                await _read_safely(pid)
            except Exception:
                log.exception("Reader loop error")  # for example, no database: the next look tries again
        try:
            await asyncio.wait_for(_posted.wait(), LOOK_EVERY)
            await asyncio.sleep(SETTLE)
        except asyncio.TimeoutError:
            pass


async def _read_safely(pid):
    try:
        await read_source(pid)
    except FloodWait as e:
        await asyncio.sleep(e.value + 2)
        _posted.set()
    except Exception:
        p = _pipe(pid)
        if not (p and p["enabled"] and await _paused_without_rights(p)):
            log.exception("Reading the source of Auto Rename #%s failed", pid)


def _pipe(pid):
    return next((p for p in _pipes if p["pid"] == pid), None)


async def read_source(pid):
    """Put the posts after the last read one in the queue, in the order of the channel."""
    p = _pipe(pid)
    if not p or p.get("library"):  # helper/library.py fills its queue
        return
    source, last = p["source_id"], p["last_msg_id"]
    if last is None:
        if source not in _first:
            return  # it starts with the first new post
        last = _first[source] - 1
        await qdb.set_last_read(p["_id"], last)
        p["last_msg_id"] = last
    if not p["enabled"]:
        return
    newest = max(_newest.get(source, 0), (await newest_post("user", source)) if p["client"] == "user" else 0)
    left = []
    try:
        while p and p["enabled"]:
            posts = await _posts(p, range(last + 1, last + 1 + READ_SIZE))
            if not posts and last + READ_SIZE >= newest:
                break
            await _enqueue(p, posts, left)
            last = posts[-1].id if posts else last + READ_SIZE  # numbers without a post are deleted posts
            await qdb.set_last_read(p["_id"], last)
            p = _pipe(pid)  # it may be changed, off or deleted by now
            if p:
                p["last_msg_id"] = last
    finally:
        await _tell_left(pid, left)


async def backfill(pipeline, from_id, to_id):
    """Queue the older posts with the numbers from_id to to_id. Returns how many files that are."""
    count, left = 0, []
    for start in range(from_id, to_id + 1, READ_SIZE):
        posts = await _posts(pipeline, range(start, min(start + READ_SIZE, to_id + 1)))
        count += await _enqueue(pipeline, posts, left)
    await _tell_left(pipeline["pid"], left)
    return count


async def _posts(p, numbers):
    """The source's posts with these numbers, without the deleted ones."""
    client, found = client_for(p["client"]), {}
    for attempt in range(2):
        wanted = [n for n in numbers if n not in found]
        messages = await _with_floodwait(lambda: client.get_messages(p["source_id"], wanted, replies=0))
        found.update((m.id, m) for m in messages if not m.empty)
        newest = found.get(max(found, default=None))
        # A number that is missing below a brand new post may just not be visible yet: look once more
        if attempt or not newest or time.time() - newest.date.timestamp() > 30 or all(n in found for n in numbers if n < newest.id):
            break
        await asyncio.sleep(3)
    return [found[n] for n in sorted(found)]


async def _enqueue(p, posts, left):
    """Queue the files that match the pipeline's rules. Forwarded ones that can't be replaced go to the left list."""
    count = 0
    for message in posts:
        if not media_of(message) or why_not(p, message):
            continue
        forwarded = p["mode"] == "replace" and message.forward_origin
        if await qdb.enqueue(p, message, media_of(message), "left" if forwarded else "queued"):
            if forwarded:
                left.append(message)
            else:
                count += 1
    if count:
        _wake.set()
    return count


async def _tell_left(pid, messages):
    p = _pipe(pid)
    listed = messages[:LEFT_MOST] if p else []
    for start in range(0, len(listed), LEFT_LIST):
        part = listed[start:start + LEFT_LIST]
        more = len(messages) - LEFT_MOST if start + LEFT_LIST >= LEFT_MOST else 0
        await tell(p["owner_id"], f"↩️ <b>{len(messages)} forwarded file(s) left alone</b> · Auto Rename #{pid}\n"
                   f"Telegram doesn't allow replacing the file of a forwarded post.\n\n" + "\n".join(
                       f"• <a href=\"{m.link}\">{esc(media_of(m).file_name or f'Post {m.id}', 90)}</a>"
                       f" · {humanbytes(media_of(m).file_size)}" for m in part) + (f"\n…and {more} more" if more > 0 else ""),
                   [("↩️ Show all left files", "q:left:0")])
        await asyncio.sleep(1)


# ------------------------------------------------------------------ which files

def _words(text):
    """ "Dark.S02-HDTC" -> " dark s02 hdtc ": every word stands between two spaces."""
    return " " + re.sub(r"[\W_]+", " ", text.lower()).strip() + " "


def _is_video(message):
    media = media_of(message)
    return bool(message.video) or (media.mime_type or "").startswith("video/") or split_ext(media.file_name)[1] in VIDEO_EXTS


def why_not(p, message):
    """Why the pipeline's rules leave this file out, or None. Words count whole: "TC" is not in "Watch"."""
    media = media_of(message)
    size, text = media.file_size or 0, _words(f"{media.file_name or ''} {message.caption or ''}")
    if p["videos_only"] and not _is_video(message):
        return "not a video"
    if size < p["min_size"]:
        return "too small"
    if p["max_size"] and size > p["max_size"]:
        return "too large"
    skip = next((word for word in p["skip_words"] if _words(word) in text), None)
    if skip:
        return f"has the word {skip}"
    if p["only_words"] and not any(_words(word) in text for word in p["only_words"]):
        return "has none of your words"


async def next_posts(p, limit=5):
    """The files this pipeline does next, or else the last ones of its source."""
    waiting = await qdb.find_jobs("queued", limit, pid=p["pid"])
    if waiting:
        return await _posts(p, [job["src_msg_id"] for job in waiting])
    last = p["last_msg_id"]
    if last is None:  # it starts with the next new post
        last = await newest_post(p["client"], p["source_id"]) or p.get("seen_id")
        if not last:
            return []
    after = [m for m in await _posts(p, range(last + 1, last + 1 + READ_SIZE)) if media_of(m)]
    if after or not last:
        return after[:limit]
    return [m for m in await _posts(p, range(max(1, last + 1 - READ_SIZE), last + 1)) if media_of(m)][-limit:]


# ------------------------------------------------------------------ worker control

def start(bot, user=None):
    global _bot, _user
    _bot, _user = bot, user
    _tasks.append(asyncio.create_task(_run(), name="auto-worker"))


async def stop():
    for task in _tasks:
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)


def current_jobs():
    return [entry["job"] for entry in _running.values()]


def current_job():
    return next(iter(current_jobs()), None)


def cancel_current(jid=None):
    """Skip this file, or the first one of those being renamed."""
    entry = _running.get(jid) if jid else next(iter(_running.values()), None)
    if entry:
        entry["cancel"] = True
    return bool(entry)


def wake():
    _wake.set()


async def _warm_peers(client):
    """Session strings start with an empty peer cache; walking the dialogs fills it so
    get_messages() on channel ids works after a restart."""
    try:
        async for _ in client.get_dialogs():
            pass
    except Exception as e:
        log.warning("Could not load dialogs: %s", e)


async def _run():
    """Prepare and work. After an error (for example, no database) both start again."""
    reader = None
    while True:
        try:
            await qdb.ensure_indexes()
            await qdb.upgrade_old_pipelines()
            await reload_sources()
            reset = await qdb.reset_interrupted(_running)
            if reset:
                log.info("Re-queued %s interrupted job(s)", reset)
            await qdb.skip_deleted()
            if not reader:
                if _user:
                    await _warm_peers(_user)
                    add_helper(_user)  # the Library's files over 2 GB
                reader = asyncio.create_task(_read_loop(), name="auto-reader")
                _tasks.append(reader)
                log.info("Auto worker started")
            await _work()
        except Exception:
            log.exception("The Auto Rename worker had an error and starts again")
            await asyncio.sleep(10)


async def _server_full():
    """What the server has too little of for one more file, or None. One file can always run."""
    if not _running:
        return None
    if psutil.virtual_memory().available < FREE_MEMORY + FILE_MEMORY * (len(_running) + 1):
        return "memory"
    if await asyncio.to_thread(psutil.cpu_percent, 0.5) > BUSY_PROCESSOR:
        return "processor"


def _still_to_write(jid, entry):
    """Bytes that this file will still need on the disk. What it has written is gone from the free space already."""
    written = sum(os.path.getsize(os.path.join(folder, name))
                  for folder, _, names in os.walk(os.path.join(WORK_ROOT, str(jid))) for name in names)
    return max(entry["need"] - written, 0)


async def _work():
    while True:
        if await qdb.is_paused():
            await _sleep_or_wake(5)
            continue
        async with _starting:
            full = await _server_full()
            job = None if full else await qdb.claim_next()
        if not job:
            await _sleep_or_wake(15)
            continue
        await asyncio.sleep(await _process_safely(job) or 0)


def add_helper(client, on=True):
    entry = _helpers[client.me.id] = {"client": client, "on": on, "state": "ready", "files": 0, "bytes": 0}
    entry["task"] = asyncio.create_task(_help(client, entry), name=f"helper-{client.name}")


async def remove_helper(uid):
    """Stop this helper now. Its file goes back in the queue."""
    entry = _helpers.pop(uid, None)
    if not entry:
        return
    jobs = [e["job"] for e in _running.values() if e["helper"] is entry["client"]]
    entry["task"].cancel()
    await asyncio.gather(entry["task"], return_exceptions=True)
    for job in jobs:
        if (await qdb.get_job(job["jid"]))["status"] == "running":  # not finished in the last moment
            await qdb.requeue(job["_id"])
    wake()


def big_helper():
    """Is there a helper that can upload files that are too big for bots?"""
    return any(e["on"] and e["client"].me.is_premium for e in _helpers.values())


def _helper_name(client):
    return f"@{client.me.username}" if client.me.username else client.me.first_name


async def _claim_for(client):
    if client.me.is_premium:  # only the files that no bot can take
        return await qdb.claim_library(_helper_name(client), PREMIUM_UPLOAD_LIMIT, BOT_UPLOAD_LIMIT + 1)
    return await qdb.claim_library(_helper_name(client), BOT_UPLOAD_LIMIT)


async def _help(client, entry):
    """The work of one helper."""
    allowed, told = None, False  # allowed: the Library job it has the rights for
    while _helpers.get(client.me.id) is entry:  # before Python 3.12, wait_for() can swallow the cancelling
        try:
            pipe = next((p for p in _pipes if p.get("library") and p["enabled"]), None)
            if not entry["on"] or not pipe or await qdb.is_paused():
                entry["state"] = "paused" if not entry["on"] else "nothing to do"
                await _sleep_or_wake(5)
                continue
            if allowed != pipe["pid"]:
                if not client.me.is_bot:
                    await _warm_peers(client)
                missing = await missing_rights({**pipe, "client": "bot"}, client)
                if missing:
                    entry["state"] = "needs rights: " + ", ".join(missing)
                    if not told:
                        await tell(pipe["owner_id"], f"⏸ <b>Helper {esc(_helper_name(client))} waits</b>\n\n<b>It needs:</b>\n"
                                   + "\n".join(f"• {esc(m)}" for m in missing) + "\n\nIt starts by itself when it has them.")
                    told = True
                    await asyncio.sleep(RIGHTS_EVERY)
                    continue
                allowed, told = pipe["pid"], False
            async with _starting:
                full = await _server_full()
                job = None if full else await _claim_for(client)
            if not job:
                entry["state"] = f"waits, the server's {full} is in use" if full else "nothing to do"
                await _sleep_or_wake(15)
                continue
            entry["state"] = "working"
            pause = await _process_safely(job, client)
            if pause is None:  # an error: maybe the bot lost its rights
                allowed, entry["state"] = None, "waits 1 min after an error"
                await asyncio.sleep(60)  # a bot with a fault must not take one file after the other and fail them all
            elif pause:
                entry["state"] = f"waits {pause // 60 + 1} min, Telegram or the full disk asks for it"
                await asyncio.sleep(pause)
        except Exception:
            log.exception("The helper %s had an error and starts again", client.name)
            await asyncio.sleep(10)


async def _sleep_or_wake(seconds):
    _wake.clear()
    try:
        await asyncio.wait_for(_wake.wait(), seconds)
    except asyncio.TimeoutError:
        pass


async def _process_safely(job, helper=None):
    """Returns the seconds that the helper bot must wait now, or None after an error."""
    _running[job["jid"]] = {"job": job, "cancel": False, "need": 0, "helper": helper}
    workdir = os.path.join(WORK_ROOT, str(job["jid"]))
    try:
        await _process(job, workdir, helper)
        return 0
    except DiskFull:
        await qdb.requeue(job["_id"], delay_seconds=60)
        return 60
    except FloodWait as e:
        if helper:  # only this bot waits, another one can take the file
            log.warning("Helper %s must wait %ss, job #%s goes back", helper.name, e.value, job["jid"])
            await qdb.requeue(job["_id"])
            wake()
            return e.value + 5
        log.warning("FloodWait %ss on job #%s, will resume", e.value, job["jid"])
        await qdb.requeue(job["_id"], delay_seconds=e.value + 5)
        await qdb.skip_deleted()  # its pipeline may be gone by now
    except Skipped as e:
        await qdb.mark(job["_id"], "skipped", str(e))
        return 0
    except asyncio.CancelledError:
        # Shutting down: leave the job "running"; it is re-queued on the next start.
        raise
    except Exception as e:
        final = isinstance(e, PermanentError)
        error = str(e) if final else f"{type(e).__name__}: {e}"
        pipe = await qdb.get_pipeline(job["pid"])
        if not pipe:
            await qdb.mark(job["_id"], "skipped", "deleted in Auto Rename")
        elif not helper and await _paused_without_rights(pipe) or helper and await _lost_rights(pipe, helper):
            await qdb.requeue(job["_id"])
        else:
            if not final:
                log.exception("Auto Rename #%s: file #%s failed (%s)", job["pid"], job["jid"], job.get("file_name"))
            if await qdb.fail(job, error, retry=not final):
                await _notify_failure(job, error)
    finally:
        del _running[job["jid"]]
        shutil.rmtree(workdir, ignore_errors=True)


def _check_cancel(job):
    if _running[job["jid"]]["cancel"]:
        raise Skipped("cancelled by /skip")


def post_link(job):
    return f"https://t.me/c/{str(job['src_chat']).removeprefix('-100')}/{job['src_msg_id']}"


async def _notify_failure(job, error):
    await tell(job["owner_id"], f"❌ <b>A file was not renamed</b> · Auto Rename #{job['pid']}\n\n"
               f"<b>File:</b> <a href=\"{post_link(job)}\">{esc(job.get('file_name') or 'this post')}</a>\n"
               f"<b>Error:</b> <code>{esc(error)}</code>\n\nThe next files go on.",
               [("🔁 Try again", f"q:again:{job['jid']}"), ("📋 Queue", "q:show")])


# ------------------------------------------------------------------ the actual job

def _progress_cb(job, stage, client):
    last = {"t": 0.0}
    began = time.time()

    async def cb(current, total):
        if _running[job["jid"]]["cancel"]:
            client.stop_transmission()
        t = time.time()
        _running[job["jid"]]["now"] = f"{stage} {current * 100 // max(total, 1)}% · {humanbytes(current / max(t - began, 1))}/s"
        if t - last["t"] >= PROGRESS_SAVE_INTERVAL or current == total:
            last["t"] = t
            await qdb.set_stage(job["_id"], stage, current * 100 / max(total, 1))
    return cb


async def _with_floodwait(make_call, retries=3, longest=None):
    """Run a call, waiting out FloodWaits (up to so many seconds) instead of failing the job."""
    for attempt in range(retries):
        try:
            return await make_call()
        except FloodWait as e:
            if attempt == retries - 1 or longest and e.value > longest:
                raise
            await asyncio.sleep(e.value + 2)


async def file_name_for(pipe, owner, original, caption, path=None):
    """The new name of a file. Without its path only the old name and the caption are read, for a preview."""
    if pipe["rename_mode"] == "keep":
        name = safe_name(original)
    elif pipe["rename_mode"] == "clean":
        name = render_name(pipe["rename_template"], original)
    else:
        template = pipe["name_format"] or owner.get("name_format") or NAME_FORMAT
        ext = split_ext(original)[1]
        if path:
            name = await ai_rename_file(path, original, caption, template, pipe["ai_listen"])
        else:
            name = new_name(template, read_details(original, caption), ext) if ext in VIDEO_EXTS else render_name("{name}", original)
    return add_tag(name, owner_tag(pipe, owner))


def owner_tag(pipe, owner):
    return owner.get("name_tag") if pipe["name_tag"] is None else pipe["name_tag"]


async def _process(job, workdir, helper=None):
    pipe = await qdb.get_pipeline(job["pid"])
    if not pipe:
        raise Skipped("deleted in Auto Rename")
    client = helper or client_for(pipe["client"])
    longest = LONG_WAIT if helper else None
    if not helper and client is _bot and pipe["client"] == "user":
        raise PermanentError("This needs the premium account, but STRING_SESSION is not set")

    msg = await client.get_messages(job["src_chat"], job["src_msg_id"])
    media = media_of(msg) if msg and not getattr(msg, "empty", False) else None
    if not media:
        raise Skipped("the source post was deleted")
    replace = pipe["mode"] == "replace"
    # The settings may have changed since the file was queued
    reason = why_not(pipe, msg)
    if reason:
        raise Skipped(reason)
    if replace and msg.forward_origin:
        await qdb.mark(job["_id"], "left")
        return await _tell_left(pipe["pid"], [msg])

    size = media.file_size or 0
    limit = PREMIUM_UPLOAD_LIMIT if client is _user or helper and helper.me.is_premium else BOT_UPLOAD_LIMIT
    if size > limit:
        raise PermanentError(f"File is {humanbytes(size)}; this account can upload at most {humanbytes(limit)}")

    os.makedirs(workdir, exist_ok=True)
    need = int(size * 2.2) + 300 * 1024 * 1024  # original + cleaned copy + headroom
    free = shutil.disk_usage(workdir).free
    others = sum(_still_to_write(jid, entry) for jid, entry in _running.items() if jid != job["jid"])
    if free < need + others and others:
        raise DiskFull
    _running[job["jid"]]["need"] = need
    if free < need:
        raise RuntimeError(f"Not enough disk space: need {humanbytes(need)}, free {humanbytes(free)}")

    # 1. Backup, before the original is replaced or deleted
    if pipe["backup_id"] and (replace or pipe["delete_source"]) and not job.get("backed_up"):
        try:
            await _with_floodwait(lambda: client.forward_messages(
                pipe["backup_id"], msg.chat.id, msg.id, hide_sender_name=True))
        except FloodWait:
            raise
        except Exception as e:
            raise RuntimeError(f"The backup failed, so the file was not touched. {e}")
        await qdb.set_stage(job["_id"], "backed up", backed_up=True)

    # 2. Download
    _check_cancel(job)
    await qdb.set_stage(job["_id"], "downloading", 0)
    # The sender's file name must not choose the path. A file without a name gets a safe one from the library.
    sender_name = getattr(media, "file_name", None)
    local_name = "file" + split_ext(sender_name)[1] if sender_name else ""
    path = await _with_floodwait(lambda: client.download_media(
        msg, file_name=os.path.join(workdir, local_name), progress=_progress_cb(job, "downloading", client)), longest=longest)
    _check_cancel(job)
    if not path or not os.path.exists(path):
        raise RuntimeError("Download failed")

    # 3. Name
    await qdb.set_stage(job["_id"], "making the new name")
    owner = await asyncio.to_thread(find_one, pipe["owner_id"]) or {}
    original = sender_name or os.path.basename(path)
    if not split_ext(original)[1]:
        original += split_ext(os.path.basename(path))[1] or (".mp4" if msg.video else "")
    new_filename = job.get("new_name") or await file_name_for(pipe, owner, original, msg.caption, path)

    # 4. Metadata: the new title and our text (stream copy, no re-encode). An empty text wipes everything old
    await qdb.set_stage(job["_id"], "cleaning metadata")
    tag_text = pipe["metadata_text"] if pipe["metadata_text"] is not None else (owner.get("metadata_code") or "")
    info = await probe(path)
    out_dir = os.path.join(workdir, "out")
    os.makedirs(out_dir, exist_ok=True)
    final_path = os.path.join(out_dir, new_filename.replace(":", ""))  # Windows can't save a name with ":"
    warning = None
    if has_av(info) and await clean_metadata(path, final_path, split_ext(new_filename)[0], tag_text, info):
        os.remove(path)  # free the space early
    else:
        if has_av(info):
            warning = "metadata could not be cleaned; uploaded with the original metadata"
        if job.get("new_name"):  # it says .mkv, but the file is still what it was
            new_filename = split_ext(new_filename)[0] + split_ext(original)[1]
            final_path = os.path.join(out_dir, new_filename)
        os.replace(path, final_path)
    _running[job["jid"]]["need"] = 0  # all is written, the space it does not need is for the others
    _check_cancel(job)

    # 5. Thumbnail and cover, with the owner's settings and watermark
    pictures = picture_settings(owner)
    if pipe.get("library"):  # the poster with the watermark in a free place, and the clean one as the cover
        pictures.update(mine=False, wm_place="auto", wm_cover=False)
    thumb, cover = await prepare_pictures(client, media, final_path, pictures, workdir, _bot, job.get("poster"))

    # 6. Caption
    template = pipe["caption_template"] or owner.get("caption")
    if job.get("new_caption"):
        caption = f"<b>{literal(html.escape(job['new_caption'], False))}</b>"
    elif template:
        caption = new_caption(template, {
            **file_details(new_filename.removeprefix(owner_tag(pipe, owner) or ""), sender_name, msg.caption, info),
            "filename": new_filename, "filesize": humanbytes(size),
            "duration": str(timedelta(seconds=info["duration"])) if info["duration"] else ""})
    else:
        caption = f"**{literal(new_filename)}**"
    caption = caption[:1024]

    # 7. Upload to the destination channel, or into the source post
    kind = pipe["upload_as"]
    has_video = any(s["type"] == "video" for s in info["streams"])
    has_audio = any(s["type"] == "audio" for s in info["streams"])
    if replace and msg.media_group_id:  # the files of an album must stay what they are
        kind = "video" if msg.video else "audio" if msg.audio else "document"
    elif kind == "auto":
        kind = "video" if has_video else ("audio" if has_audio else "document")
    await qdb.set_stage(job["_id"], "uploading", 0)
    file = {"file_name": short_name(new_filename, owner_tag(pipe, owner), owner.get("keep_tag")), "caption": caption, "thumb": thumb}
    if kind != "document":
        file["duration"] = info["duration"]
    if kind == "video":
        file.update(video_cover=cover, width=info["width"], height=info["height"], supports_streaming=True)
    upload = _replace if replace else _send
    sent = await _with_floodwait(lambda: upload(
        client, msg, pipe["dest_id"], kind, final_path, file, _progress_cb(job, "uploading", client)), longest=longest)
    if not sent:
        _check_cancel(job)
        raise RuntimeError("Upload failed")
    await qdb.finish(job["_id"], sent.id, new_filename, warning)
    count_rename(size)
    if helper and helper.me.id in _helpers:
        _helpers[helper.me.id]["files"] += 1
        _helpers[helper.me.id]["bytes"] += size
    log.info("Job #%s done -> %s", job["jid"], new_filename)
    if warning:
        await tell(pipe["owner_id"], f"⚠️ <b>Renamed, but its old metadata could not be removed</b> · Auto Rename #{pipe['pid']}\n\n"
                                     f"<a href=\"{sent.link}\">{esc(new_filename)}</a>")

    # 8. The source post
    if pipe["delete_source"] and not replace:
        try:
            deleted = await _with_floodwait(lambda: client.delete_messages(msg.chat.id, msg.id))
        except Exception as e:
            log.warning("Could not delete the source post of job #%s: %s", job["jid"], e)
            deleted = 0
        if not deleted:
            await tell(pipe["owner_id"], f"⚠️ <b>Renamed, but I couldn't delete the source post</b> · Auto Rename #{pipe['pid']}\n\n"
                                         f"<a href=\"{msg.link}\">{esc(original)}</a>")


async def _send(client, _, dest_id, kind, path, file, progress):
    if kind == "document":
        file = {**file, "force_document": True}
    return await getattr(client, f"send_{kind}")(dest_id, path, progress=progress, **file)


async def _replace(client, msg, _, kind, path, file, progress):
    """Change the file of the source post. The post keeps its place and its link."""
    media = {"video": InputMediaVideo, "audio": InputMediaAudio, "document": InputMediaDocument}[kind](path, **file)
    media.write = functools.partial(media.write, progress=progress)  # edit_message_media() itself shows no progress
    try:
        return await client.edit_message_media(
            msg.chat.id, msg.id, media, reply_markup=msg.reply_markup if client is _bot else None)
    except StopTransmission:
        return None  # skipped by the user; send_video() and the others return None too
