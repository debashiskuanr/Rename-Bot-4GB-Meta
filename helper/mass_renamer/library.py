# helper/library.py
"""Library: copies a prepared list of files from many channels into one new channel, in order, with new captions.

Copying needs no download, but Telegram keeps the old file name. The files the admin chooses are really renamed:
after they are copied, an Auto Rename job ("library") replaces them in the same post, so the order stays.

The list is data/library.db. Table "files": n (the order), chat, msg, uid, title, year, name, caption, size,
poster (a link, or null), and the progress: new_id (the copy's post), error, rename (0 no, 1 chosen, 2 in the Auto Rename queue).
Table "settings": dest_id, dest_title, owner_id, on, pid (of the Auto Rename job).
"""
import asyncio
import html
import logging
import os
import shutil
import sqlite3
import time
from types import SimpleNamespace

from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, RPCError

from helper import auto_worker
from helper import queue_db as qdb
from helper.mass_renamer import worker
from helper.menus import esc
from helper.name_cleaner import literal

log = logging.getLogger("library")

PATH = os.path.join("data", "library.db")
PAUSE = 3          # seconds from one copy to the next: Telegram allows a bot about 20 posts a minute in one channel
READ = 50          # posts read from the source channels at once
QUEUE = 200        # files that wait in the Auto Rename queue at once; the database is too small for all
REPORT_EVERY = 60  # seconds between status lines in the log
FEED_EVERY = 30    # seconds between looks whether the queue needs more files
MOST_ERRORS = 5    # errors in a row that stop the copying
WAITING = "new_id is null and error is null"
MOVIE = "name not like '%\\_part0__\\_%' escape '\\'"  # pieces of a cut file can't be renamed on their own

_wake = asyncio.Event()
_tasks = []


# ------------------------------------------------------------------ the list

def ready():
    return os.path.exists(PATH)


def sql(query, *values):
    """Run one statement and return its rows."""
    db = sqlite3.connect(PATH, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        with db:
            return db.execute(query, values).fetchall()
    finally:
        db.close()


def setting(key):
    row = sql("select value from settings where key = ?", key)
    return row[0][0] if row else None


def save(**settings):
    for key, value in settings.items():
        sql("insert or replace into settings values (?, ?)", key, value)


def install(path):
    """Use this file as the list. Raises ValueError with a text for the user when it is no good."""
    if ready() and sql("select 1 from files where new_id is not null limit 1"):
        raise ValueError("Copying has already begun with the list I have, so I keep it.")
    try:
        db = sqlite3.connect(path)
        try:
            db.execute("select n, chat, msg, uid, title, year, name, caption, size, new_id, error, rename from files limit 1")
            db.execute("select key, value from settings limit 1")
        finally:
            db.close()
    except sqlite3.DatabaseError:
        raise ValueError("This is not a library list.")
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    shutil.move(path, PATH)  # the folder data can be on another disk
    _upgrade()


def _upgrade():
    """Lists from before the posters have no column for them. The index finds the next files for the queue at once."""
    if "poster" not in [column["name"] for column in sql("pragma table_info(files)")]:
        sql("alter table files add column poster text")
    sql("create index if not exists ready on files (n) where rename = 1 and new_id is not null")


def numbers():
    row = sql("select count(*) as total, count(new_id) as done, count(error) as failed, "
              "sum(rename > 0) as chosen from files")[0]
    return dict(row)


def find(text):
    """The films and series whose new names have all these words, short titles first:
    [{n, title, year, files, size, chosen}]"""
    words = [w.replace("\\", "").replace("%", "").replace("_", "\\_") for w in text.split()][:8]
    return sql(f"select min(n) as n, title, year, count(*) as files, sum(size) as size, sum(rename > 0) as chosen from files "
               f"where {MOVIE}" + " and name like ? escape '\\'" * len(words) + " group by title, year order by length(title), n limit 30",
               *(f"%{w}%" for w in words)) if words else []


def files_of(n, text):
    """The numbers of the files that find(text) counted for the film or series with the number n."""
    film = sql("select title, year from files where n = ?", n)[0]
    words = [w.replace("\\", "").replace("%", "").replace("_", "\\_") for w in text.split()][:8]
    return [row[0] for row in sql(f"select n from files where title is ? and year is ? and {MOVIE}"
                                  + " and name like ? escape '\\'" * len(words) + " order by n",
                                  film["title"], film["year"], *(f"%{w}%" for w in words))]


def not_chosen():
    """How many files can still be chosen, and their size."""
    return dict(sql(f"select count(*) as files, sum(size) as size from files where rename = 0 and {MOVIE}")[0])


def choose_all():
    sql(f"update files set rename = 1 where rename = 0 and {MOVIE}")


# ------------------------------------------------------------------ copying

def start(bot):
    if ready():
        _upgrade()
    _tasks.extend([asyncio.create_task(_run(bot), name="library"), asyncio.create_task(_feed(), name="library-feed"),
                   asyncio.create_task(_report(), name="library-report")])


async def stop():
    for task in _tasks:
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()


async def start_over(bot):
    """Forget the progress, the chosen files and the new channel, for example after a test. The list stays, and nothing
    is deleted in the channels."""
    await stop()
    try:
        pid = setting("pid")
        if pid:
            for job in auto_worker.current_jobs():
                if job["pid"] == pid:
                    auto_worker.cancel_current(job["jid"])
            await qdb.delete_pipeline(pid)
            await qdb.jobs.delete_many({"pid": pid, "status": {"$ne": "running"}})
            await auto_worker.reload_sources()
        await asyncio.to_thread(sql, "update files set new_id = null, error = null, rename = 0 "
                                     "where new_id is not null or error is not null or rename > 0")
        sql("delete from settings")
        log.info("Start over: the progress, the chosen files and the new channel are cleared")
    finally:
        start(bot)


def wake():
    _wake.set()


async def _run(bot):
    while True:
        try:
            while ready() and setting("on") and await _copy_some(bot):
                pass
        except FloodWait as e:
            log.info("Copying: Telegram asks to wait %s s", e.value)
            await asyncio.sleep(e.value + 2)
            continue
        except Exception:  # for example, no connection
            log.exception("The library copying had an error and goes on in a minute")
            await asyncio.sleep(60)
            continue
        _wake.clear()
        await _wake.wait()


async def _copy_some(bot):
    """Copy the next files. False when there is nothing left to do."""
    rows = sql(f"select * from files where {WAITING} order by n limit {READ}")
    if not rows:
        save(on=None)
        done = numbers()
        log.info("Copying is finished: %s copied, %s not copied", done["done"], done["failed"])
        await auto_worker.tell(setting("owner_id"), f"✅ <b>The copying is finished</b>\n\n{done['done']:,} files copied, "
                               f"{done['failed']:,} not copied.", [("🚚 Mass Renamer", "lib")])
        return False
    posts = {}
    for chat in {row["chat"] for row in rows}:
        for message in await bot.get_messages(chat, [row["msg"] for row in rows if row["chat"] == chat], replies=0):
            posts[chat, message.id] = message
    failed = []
    for row in rows:
        if not setting("on"):
            return False
        began = time.monotonic()
        message = posts.get((row["chat"], row["msg"]))
        media = message and not message.empty and auto_worker.media_of(message)
        if not media or row["uid"] and media.file_unique_id != row["uid"]:
            sql("update files set error = 'the source post is gone' where n = ?", row["n"])
            log.warning("Not copied, file %s: the source post %s in %s is gone (%s)", row["n"], row["msg"], row["chat"], row["name"])
            continue
        try:
            sent = await _copy(bot, message, media, row)
        except FloodWait:
            raise
        except RPCError as e:
            failed.append(row["n"])
            log.warning("Not copied, file %s: %s (%s)", row["n"], e, row["name"])
            sql("update files set error = ? where n = ?", f"{type(e).__name__}: {e}"[:300], row["n"])
            if len(failed) >= MOST_ERRORS:  # it is not about these files, so they get another turn
                sql(f"update files set error = null where n in ({', '.join(map(str, failed))})")
                save(on=None)
                await auto_worker.tell(setting("owner_id"), f"⏸ <b>The copying stopped</b>\n\n{MOST_ERRORS} files in a row could "
                                       f"not be copied:\n<code>{esc(e)}</code>\n\nNo file is lost.", [("🚚 Mass Renamer", "lib")])
                return False
        else:
            failed = []
            sql("update files set new_id = ? where n = ?", sent.id, row["n"])
            log.info("Copied file %s to post %s: %s", row["n"], sent.id, row["name"])
            await queue_renames()
        await asyncio.sleep(max(0, PAUSE - (time.monotonic() - began)))
    return True


async def _copy(bot, message, media, row):
    caption = f"<b>{literal(html.escape(row['caption'], False))}</b>"
    kept = {"caption": caption, "parse_mode": ParseMode.HTML, "reply_markup": None}
    cover = message.video and message.video.video_cover
    if cover:  # a plain copy would lose it
        return await bot.send_video(setting("dest_id"), media.file_id, video_cover=cover.file_id, duration=media.duration,
                                    width=media.width, height=media.height, supports_streaming=True, **kept)
    return await message.copy(setting("dest_id"), **kept)


# ------------------------------------------------------------------ renaming

async def _pipeline():
    """The Auto Rename job that replaces the chosen files in the new channel."""
    pipe = setting("pid") and await qdb.get_pipeline(setting("pid"))
    if not pipe:
        pipe = await qdb.create_pipeline(
            setting("owner_id"), client="bot", mode="replace", source_id=setting("dest_id"), source_title=setting("dest_title"),
            dest_id=None, dest_title=None, delete_source=False, backup_id=None, last_msg_id=None, library=True, enabled=True)
        save(pid=pipe["pid"])
        await auto_worker.reload_sources()
    return pipe


async def queue_renames():
    """Put the next chosen files that are copied already in the Auto Rename queue. Files that are too big for bots
    are counted on their own, so they never keep the bots waiting. Without a premium account they stay in the list."""
    chosen = "select * from files where rename = 1 and new_id is not null and size {} ? order by n limit ?"
    if not sql(chosen.format(">="), 0, 1):
        return
    pipe, limit = await _pipeline(), auto_worker.BOT_UPLOAD_LIMIT
    rows = sql(chosen.format("<="), limit, max(0, QUEUE - await worker.waiting(pipe["pid"], **{"$lte": limit})))
    if worker.big_helper():
        rows += sql(chosen.format(">"), limit, max(0, QUEUE - await worker.waiting(pipe["pid"], **{"$gt": limit})))
    if not rows:
        return
    for row in rows:
        post = SimpleNamespace(id=row["new_id"], chat=SimpleNamespace(id=setting("dest_id")))
        media = SimpleNamespace(file_unique_id=row["uid"], file_name=row["name"], file_size=row["size"])
        await qdb.enqueue(pipe, post, media, new_name=row["name"], new_caption=row["caption"], poster=row["poster"])
        sql("update files set rename = 2 where n = ?", row["n"])
    if len(rows) > 1:  # not after every single copy
        log.info("%s more files wait for a helper now", len(rows))
    auto_worker.wake()


async def _feed():
    """Keep the Auto Rename queue filled."""
    while True:
        try:
            if ready():
                await queue_renames()
        except Exception:  # for example, no connection
            log.exception("Could not fill the rename queue, next try soon")
        await asyncio.sleep(FEED_EVERY)


async def _report():
    """A status line in the log every minute, while there is work."""
    while True:
        await asyncio.sleep(REPORT_EVERY)
        try:
            worker.measure()
            if not ready() or not (setting("on") or auto_worker.current_jobs()):
                continue
            n, pid = await asyncio.to_thread(numbers), setting("pid")
            jobs = await qdb.counts(pid=pid) if pid else {"done": 0, "queued": 0, "failed": 0}
            helpers = [entry for entry in worker.workers.values() if entry["on"]]
            load = worker.load()
            log.info("STATUS copied %s of %s (%s errors) | renamed %s of %s chosen, %s waiting, %s failed | %s of %s helpers work | %s%s",
                     n["done"], n["total"], n["failed"], jobs["done"], n["chosen"], jobs["queued"], jobs["failed"],
                     sum(entry["state"] == "working" for entry in helpers), len(helpers), await worker.server(),
                     ", in the last 5 min %.0f%% busy and %.0f%% taken by AWS" % load if load else "")
            if warning := worker.warning():
                log.warning("⚠️ %s", warning)
        except Exception:  # for example, no connection
            log.exception("Could not write the status")


async def missing_rights():
    """What this bot can't do in the source channels and the new one, in words. Empty when all is fine."""
    missing = []
    for row in sql("select distinct chat from files"):
        missing += await auto_worker.missing_rights({
            "client": "bot", "mode": "dest", "delete_source": False, "source_id": row["chat"], "source_title": f"Channel {row['chat']}",
            "dest_id": setting("dest_id"), "dest_title": setting("dest_title"), "backup_id": None})
    return list(dict.fromkeys(missing))
