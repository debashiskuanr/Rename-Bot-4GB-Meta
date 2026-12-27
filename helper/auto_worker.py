# helper/auto_worker.py
"""Auto pipeline: source channel post -> MongoDB job -> one worker processes jobs one by one.

Per job: download -> clean name -> wipe old metadata + write ours (no re-encode) -> thumbnail
-> caption -> upload straight to the destination channel -> delete temp files.

The worker survives restarts: jobs live in MongoDB, interrupted jobs are re-queued on start, and
posts made while the bot was offline are picked up from the source channel history (catch-up).
"""
import asyncio
import logging
import os
import shutil
import time
from datetime import timedelta

from pyrogram import Client, enums
from pyrogram.errors import FloodWait

from helper import queue_db as qdb
from helper.database import find as find_user_settings
from helper.media_tools import clean_metadata, fit_thumbnail, has_av, make_thumbnail, probe
from helper.name_cleaner import render_name, safe_name, split_ext
from helper.progress import humanbytes
from helper.set import escape_invalid_curly_brackets

log = logging.getLogger("auto")

WORK_ROOT = os.path.join("downloads", "auto")
BOT_UPLOAD_LIMIT = 2_090_000_000          # bots can't upload more than ~2GB
PREMIUM_UPLOAD_LIMIT = 4_190_000_000      # Telegram Premium accounts: 4GB
PROGRESS_SAVE_INTERVAL = 10               # seconds between progress writes to MongoDB
CATCH_UP_LIMIT = 1000                     # max missed posts fetched per pipeline on start

_bot: Client = None
_user: Client = None
_wake = asyncio.Event()
_task = None
_current = {"job": None, "cancel": False}
_sources = {}   # source chat id -> [pipeline, ...] (enabled pipelines only)
_dests = set()  # destination chat ids (the manual renamer must ignore posts there)


class PermanentError(Exception):
    """A failure that retrying won't fix (file too big, message deleted, no rights...)."""


# ------------------------------------------------------------------ pipeline cache

async def reload_sources():
    global _sources, _dests
    sources, dests = {}, set()
    for p in await qdb.list_pipelines():
        dests.add(p["dest_id"])
        if p.get("enabled", True):
            sources.setdefault(p["source_id"], []).append(p)
    _sources, _dests = sources, dests


def is_pipeline_chat(chat_id):
    """True for any source or destination channel of a pipeline (enabled or not)."""
    return chat_id in _sources or chat_id in _dests


def client_for(kind):
    return _user if kind == "user" and _user else _bot


def media_of(message):
    return message.video or message.document or message.audio


# ------------------------------------------------------------------ listener

async def handle_post(message, client_kind):
    """Called for every new channel post seen by the bot or the premium account."""
    pipes = [p for p in _sources.get(message.chat.id, []) if p.get("client") == client_kind]
    media = media_of(message)
    if not pipes or not media:
        return False
    for p in pipes:
        job = await qdb.enqueue(p, message, media)
        if job:
            log.info("Queued job #%s (%s) from pipeline #%s", job["jid"], job["file_name"], p["pid"])
    _wake.set()
    return True


async def catch_up():
    """Queue posts that arrived while the bot was offline (premium-account pipelines only:
    bots are not allowed to read channel history)."""
    if not _user:
        return 0
    total = 0
    for pipes in list(_sources.values()):
        for p in pipes:
            if p.get("client") != "user" or not p.get("last_msg_id"):
                continue
            try:
                async for msg in _user.get_chat_history(p["source_id"], limit=CATCH_UP_LIMIT,
                                                        min_id=p["last_msg_id"] + 1, reverse=True):
                    media = media_of(msg)
                    if media and await qdb.enqueue(p, msg, media):
                        total += 1
            except Exception as e:
                log.warning("Catch-up failed for pipeline #%s: %s", p["pid"], e)
    if total:
        log.info("Catch-up queued %s missed post(s)", total)
        _wake.set()
    return total


async def backfill(pipeline, from_id, to_id, limit=2000):
    """Queue older posts with message ids from_id..to_id (needs the premium account)."""
    if pipeline.get("client") != "user" or not _user:
        raise PermanentError("Backfill needs the premium account (STRING_SESSION); bots can't read channel history.")
    count = 0
    async for msg in _user.get_chat_history(pipeline["source_id"], limit=limit, min_id=from_id, max_id=to_id, reverse=True):
        media = media_of(msg)
        if media and await qdb.enqueue(pipeline, msg, media):
            count += 1
    _wake.set()
    return count


async def warm_peers(client):
    """Session strings start with an empty peer cache; walking the dialogs fills it so
    get_messages() on channel ids works after a restart."""
    try:
        async for _ in client.get_dialogs():
            pass
    except Exception as e:
        log.warning("Could not load dialogs: %s", e)


# ------------------------------------------------------------------ worker control

def start(bot, user=None):
    global _bot, _user, _task
    _bot, _user = bot, user
    _task = asyncio.create_task(_run(), name="auto-worker")
    return _task


async def stop():
    if _task:
        _task.cancel()
        try:
            await _task
        except (asyncio.CancelledError, Exception):
            pass


def current_job():
    return _current["job"]


def cancel_current():
    if _current["job"]:
        _current["cancel"] = True
        return True
    return False


def wake():
    _wake.set()


async def _run():
    await qdb.ensure_indexes()
    await reload_sources()
    if _user:
        await warm_peers(_user)
    reset = await qdb.reset_interrupted()
    if reset:
        log.info("Re-queued %s job(s) interrupted by the last shutdown", reset)
    await catch_up()
    log.info("Auto worker started")
    while True:
        try:
            if await qdb.is_paused():
                await _sleep_or_wake(5)
                continue
            job = await qdb.claim_next()
            if not job:
                await _sleep_or_wake(15)
                continue
            await _process_safely(job)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Worker loop error")
            await asyncio.sleep(10)


async def _sleep_or_wake(seconds):
    _wake.clear()
    try:
        await asyncio.wait_for(_wake.wait(), seconds)
    except asyncio.TimeoutError:
        pass


async def _process_safely(job):
    _current["job"], _current["cancel"] = job, False
    workdir = os.path.join(WORK_ROOT, str(job["jid"]))
    try:
        await _process(job, workdir)
    except FloodWait as e:
        log.warning("FloodWait %ss on job #%s, will resume", e.value, job["jid"])
        await qdb.requeue(job["_id"], delay_seconds=e.value + 5)
    except _Cancelled:
        await qdb.mark(job["_id"], "skipped", "cancelled by /skip")
    except PermanentError as e:
        await qdb.fail(job, str(e), retry=False)
        await _notify_failure(job, str(e))
    except asyncio.CancelledError:
        # Shutting down: leave the job "running"; it is re-queued on the next start.
        raise
    except Exception as e:
        log.exception("Job #%s failed", job["jid"])
        if await qdb.fail(job, f"{type(e).__name__}: {e}"):
            await _notify_failure(job, f"{type(e).__name__}: {e}")
    finally:
        _current["job"], _current["cancel"] = None, False
        shutil.rmtree(workdir, ignore_errors=True)


class _Cancelled(Exception):
    pass


def _check_cancel():
    if _current["cancel"]:
        raise _Cancelled()


async def _notify_failure(job, error):
    try:
        await _bot.send_message(
            job["owner_id"],
            f"❌ <b>Auto rename failed</b> (job #{job['jid']}, pipeline #{job['pid']})\n"
            f"<b>File:</b> <code>{job.get('file_name') or '?'}</code>\n<b>Error:</b> <code>{error[:500]}</code>\n\n"
            f"Retry with /retry {job['jid']}",
        )
    except Exception:
        pass


# ------------------------------------------------------------------ the actual job

def _progress_cb(job, stage, client):
    last = {"t": 0.0}

    async def cb(current, total):
        if _current["cancel"]:
            client.stop_transmission()
        t = time.time()
        if t - last["t"] >= PROGRESS_SAVE_INTERVAL or current == total:
            last["t"] = t
            await qdb.set_stage(job["_id"], stage, current * 100 / max(total, 1))
    return cb


async def _with_floodwait(make_call, retries=3):
    """Run an upload/download call, waiting out FloodWaits instead of failing the job."""
    for attempt in range(retries):
        try:
            return await make_call()
        except FloodWait as e:
            if attempt == retries - 1:
                raise
            await asyncio.sleep(e.value + 2)


async def _process(job, workdir):
    pipe = await qdb.get_pipeline(job["pid"])
    if not pipe:
        raise PermanentError("Pipeline was deleted")
    client = client_for(pipe["client"])
    if pipe["client"] == "user" and not _user:
        raise PermanentError("This pipeline uses the premium account, but STRING_SESSION is not set")

    msg = await client.get_messages(job["src_chat"], job["src_msg_id"])
    media = media_of(msg) if msg and not getattr(msg, "empty", False) else None
    if not media:
        raise PermanentError("Source post was deleted or has no file")

    size = media.file_size or 0
    limit = PREMIUM_UPLOAD_LIMIT if client is _user else BOT_UPLOAD_LIMIT
    if size > limit:
        raise PermanentError(f"File is {humanbytes(size)}; this pipeline's account can upload at most {humanbytes(limit)}")

    os.makedirs(workdir, exist_ok=True)
    need = int(size * 2.2) + 300 * 1024 * 1024  # original + cleaned copy + headroom
    free = shutil.disk_usage(workdir).free
    if free < need:
        raise RuntimeError(f"Not enough disk space: need {humanbytes(need)}, free {humanbytes(free)}")

    # 1. Download
    _check_cancel()
    await qdb.set_stage(job["_id"], "downloading", 0)
    # The sender's file name must not choose the path. A file without a name gets a safe one from the library.
    sender_name = getattr(media, "file_name", None)
    local_name = "file" + split_ext(sender_name)[1] if sender_name else ""
    path = await _with_floodwait(lambda: client.download_media(
        msg, file_name=os.path.join(workdir, local_name), progress=_progress_cb(job, "downloading", client)))
    _check_cancel()
    if not path or not os.path.exists(path):
        raise RuntimeError("Download failed")

    # 2. Name
    original = sender_name or os.path.basename(path)
    fallback_ext = split_ext(os.path.basename(path))[1] or (".mp4" if msg.video else "")
    if pipe.get("rename_mode") == "keep":
        new_name = safe_name(original if split_ext(original)[1] else original + fallback_ext)
    else:
        new_name = render_name(pipe.get("rename_template") or "{name}", original, fallback_ext)

    # 3. Owner settings (thumbnail / caption / metadata text from the existing per-user commands)
    owner = await asyncio.to_thread(find_user_settings, pipe["owner_id"]) or [None, None, False, None]
    owner_thumb, owner_caption, _, owner_meta = owner
    tag_text = pipe.get("metadata_text") if pipe.get("metadata_text") is not None else (owner_meta or "")

    # 4. Metadata: wipe everything old, write ours (stream copy, no re-encode)
    await qdb.set_stage(job["_id"], "cleaning metadata")
    info = await probe(path)
    out_dir = os.path.join(workdir, "out")
    os.makedirs(out_dir, exist_ok=True)
    final_path = os.path.join(out_dir, new_name)
    warning = None
    if has_av(info) and await clean_metadata(path, final_path, tag_text, info):
        os.remove(path)  # free the space early
    else:
        if has_av(info):
            warning = "metadata could not be cleaned; uploaded with the original metadata"
        os.replace(path, final_path)
    _check_cancel()

    # 5. Thumbnail: owner's thumbnail, else a frame from the video
    thumb = None
    if owner_thumb:
        try:
            thumb = await _bot.download_media(owner_thumb, file_name=os.path.join(workdir, "thumb.jpg"))
            thumb = fit_thumbnail(thumb)
        except Exception as e:
            log.warning("Owner thumbnail failed: %s", e)
            thumb = None
    has_video = any(s["type"] == "video" for s in info["streams"])
    if not thumb and has_video:
        thumb = await make_thumbnail(final_path, os.path.join(workdir, "auto_thumb.jpg"), info["duration"])

    # 6. Caption
    template = pipe.get("caption_template") or owner_caption
    if template:
        safe = escape_invalid_curly_brackets(template, ["filename", "filesize", "duration"])
        caption = safe.format(filename=new_name, filesize=humanbytes(size),
                              duration=timedelta(seconds=info["duration"]))
    else:
        caption = f"**{new_name}**"
    caption = caption[:1024]

    # 7. Upload straight to the destination channel
    upload_as = pipe.get("upload_as", "auto")
    has_audio = any(s["type"] == "audio" for s in info["streams"])
    if upload_as == "auto":
        upload_as = "video" if has_video else ("audio" if has_audio else "document")
    progress = _progress_cb(job, "uploading", client)
    await qdb.set_stage(job["_id"], "uploading", 0)
    if upload_as == "video":
        sent = await _with_floodwait(lambda: client.send_video(
            pipe["dest_id"], video=final_path, file_name=new_name, caption=caption, thumb=thumb,
            duration=info["duration"], width=info["width"], height=info["height"],
            supports_streaming=True, progress=progress))
    elif upload_as == "audio":
        sent = await _with_floodwait(lambda: client.send_audio(
            pipe["dest_id"], audio=final_path, file_name=new_name, caption=caption, thumb=thumb,
            duration=info["duration"], progress=progress))
    else:
        sent = await _with_floodwait(lambda: client.send_document(
            pipe["dest_id"], document=final_path, file_name=new_name, caption=caption, thumb=thumb,
            force_document=True, progress=progress))
    _check_cancel()
    if not sent:
        raise RuntimeError("Upload failed")
    await qdb.finish(job["_id"], sent.id, new_name, warning)
    log.info("Job #%s done -> %s", job["jid"], new_name)


# ------------------------------------------------------------------ permission checks for /newpipe

async def can_read(client, chat_id, is_bot):
    """Bots only receive channel posts as admins; a user account just needs to be a member."""
    me = await client.get_chat_member(chat_id, "me")
    if is_bot:
        return me.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
    return me.status not in (enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED)


async def can_post(client, chat_id):
    me = await client.get_chat_member(chat_id, "me")
    if me.status == enums.ChatMemberStatus.OWNER:
        return True
    return me.status == enums.ChatMemberStatus.ADMINISTRATOR and bool(me.privileges and me.privileges.can_post_messages)
