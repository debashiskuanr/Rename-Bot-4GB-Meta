"""Mass Renamer: the Live status page (Admin Panel -> Mass Renamer -> Live status). It shows every running download and
upload like a leech bot does, and updates itself."""
import asyncio
import logging
import time
from collections import deque

from pyrogram import Client, filters
from pyrogram.errors import BadRequest, FloodWait

from config import ADMINS
from helper import auto_worker
from helper import queue_db as qdb
from helper.mass_renamer import library, worker
from helper.mass_renamer.fast import SIGNS
from helper.menus import esc, keyboard, show
from helper.progress import TimeFormatter, humanbytes
from plugins.mass_renamer.library import library_page

log = logging.getLogger("library")

EVERY = 5            # seconds between two updates
LIVE_FOR = 15 * 60   # seconds until a page stops updating itself, or a forgotten one would go on for days
TOTALS_EVERY = 30    # seconds between two looks at the long lists
ON_PAGE = 5

STAGES = {"downloading": "⬇️ Download", "uploading": "⬆️ Upload", "cleaning metadata": "🧹 Metadata",
          "making the new name": "✏️ Name", "making the thumbnail": "🖼 Thumbnail"}

_live = {}     # chat ID -> the task that updates the page there
_samples = {}  # (file number, stage) -> the last (time, bytes), for the speed now
_totals = {"at": None, "text": ""}


def _speed(entry):
    """Bytes per second over the last updates of the page, so a transfer that hangs shows 0."""
    now, current = time.monotonic(), entry["current"]
    samples = _samples.setdefault((entry["job"]["jid"], entry["stage"]), deque(maxlen=4))
    if samples and current < samples[0][1]:  # it began again
        samples.clear()
    samples.append((now, current))
    since, before = samples[0]
    if now - since < 1:  # the first look: the average so far
        return current / max(time.time() - entry["began"], 1)
    return (current - before) / (now - since)


def _time(seconds):
    return TimeFormatter(int(seconds) * 1000) or "0s"


def _file(number, entry, speed):
    job, stage = entry["job"], entry.get("stage")
    lines = []
    if entry.get("total"):
        part = entry["current"] / entry["total"]
        full = int(part * 12)
        lines += [f"[{'■' * full}{'□' * (12 - full)}] {part * 100:.1f}%",
                  f"<b>Processed</b> → {humanbytes(entry['current']) or '0 B'} of {humanbytes(entry['total'])}"]
    waits = stage == "uploading" and not entry.get("total")
    lines.append(f"<b>Status</b> → {'⏳ Ready, waits for its upload' if waits else STAGES.get(stage, '⏳ Starting')}")
    if entry.get("total"):
        left = ("starts" if not entry["current"] else "Telegram finishes it" if entry["current"] >= entry["total"] else
                f"{_time((entry['total'] - entry['current']) / speed)} left" if speed else "nothing moves right now")
        lines += [f"<b>Speed</b> → {humanbytes(speed) or '0 B'}/s", f"<b>Time</b> → {left} ({_time(time.time() - entry['began'])} so far)"]
    elif stage:
        lines.append(f"<b>Time</b> → {_time(time.time() - entry['began'])} so far")
    helper = worker.who(entry)
    lines.append(f"<b>By</b> → {esc(worker.name_of(helper)) + SIGNS[getattr(helper, 'fast', 0)] if helper else 'the main bot'}")
    tree = "\n".join(f"{'┖' if n == len(lines) else '┟' if n == 1 else '┠'} {line}" for n, line in enumerate(lines, 1))
    return f"<b>{number}. {esc(job.get('new_name') or job.get('file_name') or 'a file', 150)}</b>\n{tree}"


async def _all_together():
    """The totals of the long lists. They change slowly, so they are not counted for every update."""
    if _totals["at"] is None or time.monotonic() - _totals["at"] > TOTALS_EVERY:
        text = ""
        if library.ready():
            n, pid = await asyncio.to_thread(library.numbers), library.setting("pid")
            jobs = await qdb.counts(pid=pid) if pid else {"done": 0, "queued": 0, "failed": 0}
            text = (f"<b>Copied</b> → {n['done']:,} of {n['total']:,}\n<b>Renamed</b> → {jobs['done']:,} of {n['chosen']:,} "
                    f"({jobs['queued']:,} waiting, {jobs['failed']:,} failed)\n")
        _totals.update(at=time.monotonic(), text=text)
    return _totals["text"]


async def live_page(page=0, over=False):
    files = list(auto_worker._running.values())
    speeds = [_speed(entry) if entry.get("total") else 0 for entry in files]
    for key in _samples.keys() - {(entry["job"]["jid"], entry.get("stage")) for entry in files}:
        del _samples[key]
    pages = max(1, -(-len(files) // ON_PAGE))
    page = min(page, pages - 1)
    start = page * ON_PAGE
    text = "<b>📊 Live status</b>\n\n" + ("\n\n".join(
        _file(n + 1, files[n], speeds[n]) for n in range(start, min(start + ON_PAGE, len(files)))) or "No file is running now.") + "\n\n"
    text += "⌬ <b>All together</b>\n"
    for stage, sign in ("downloading", "⬇️"), ("uploading", "⬆️"):
        rates = [speed for entry, speed in zip(files, speeds) if entry.get("stage") == stage]
        text += f"{sign} {len(rates)} files, {humanbytes(sum(rates)) or '0 B'}/s\n"
    states = [entry["state"] if entry["on"] else "paused" for entry in worker.workers.values()]
    text += f"<b>Helpers</b> → {states.count('working')} of {len(states)} work\n"
    for state in sorted(set(states) - {"working", "ready"}):
        text += f"   {states.count(state)}: {esc(state, 100)}\n"
    text += await _all_together()
    text += f"<b>Server</b> → {await worker.server()}\n"
    if warning := worker.warning():
        text += f"⚠️ <b>{esc(warning)}</b>\n"
    text += "\n"
    text += "<i>⏸ It stopped updating. Tap Go on.</i>" if over else f"<i>Updates every {EVERY} seconds</i>"
    return text, keyboard(
        [("◀️", f"lib:live:{(page - 1) % pages}"), (f"{page + 1} of {pages}", f"lib:live:{page}"),
         ("▶️", f"lib:live:{(page + 1) % pages}")] if pages > 1 else [],
        [("🔄 Go on", f"lib:live:{page}")] if over else [],
        [("🔙 Mass Renamer", "lib:live:off")])


async def _keep(message, page):
    """Keep this page up to date for a while."""
    until, shown, over = time.monotonic() + LIVE_FOR, None, False
    while not over:
        over = time.monotonic() > until
        try:
            text, buttons = await live_page(page, over)
            if text != shown:
                message, shown = await show(message, text, buttons), text
        except FloodWait as e:
            over = False
            await asyncio.sleep(e.value)
        except BadRequest:  # the admin deleted the page
            return
        except Exception:  # for example, no connection
            log.exception("Could not update the live status")
        await asyncio.sleep(EVERY)


async def _stop(chat_id):
    while task := _live.pop(chat_id, None):  # again, a second tap may have started one meanwhile
        task.cancel()
        await asyncio.wait([task])


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^lib:live(?::(\d+|off))?$"))
async def live(bot, query):
    choice, chat_id = query.matches[0].group(1), query.message.chat.id
    await query.answer()
    await _stop(chat_id)  # one page per chat
    if choice == "off":
        return await show(query.message, *await library_page())
    _live[chat_id] = asyncio.create_task(_keep(query.message, int(choice or 0)), name="library-live")
