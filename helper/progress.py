# helper\progress.py
import asyncio
import math
import os
import time
from collections import deque
from contextlib import asynccontextmanager

from pyrogram import StopTransmission
from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

# Telegram allows about one message or edit per second in a chat, and slows a bot down that sends more.
UPDATE_EVERY = 3  # seconds between two updates of a progress message
CHAT_GAP = 1.5    # shortest time between two edits in one chat, for new steps and when several renames run there

running = {}      # (chat_id, message_id) of a progress message -> its Job
_next_edit = {}   # chat_id -> when the next edit is allowed there


class Job:
    """What a running rename is doing. The steps only write it down here and live_status() shows it,
    so the file transfer never waits for a message edit."""

    def __init__(self):
        self.cancelled = False
        self.over = False
        self.note = ""
        self.new_step = asyncio.Event()
        self.start("🚀 Try To Download...  ⚡")

    def start(self, title, total=0, current=0, path=None):
        """total: bytes to do, for a step with a progress bar. path: a file that grows to that size."""
        self.title, self.total, self.current, self.path = title, total, current, path
        self.since = time.monotonic()
        self.samples = deque([(self.since, current)], maxlen=5)  # the speed is measured over the last updates
        self.new_step.set()

    def text(self):
        now = time.monotonic()
        if self.path:
            self.current = min(os.path.getsize(self.path), self.total) if os.path.exists(self.path) else 0
            if self.current > self.total * 0.99:  # ffmpeg goes over an MP4 a second time, without the file growing
                self.start("⏳ Finishing The File...  ⚡")
        if self.total:
            self.samples.append((now, self.current))
            before, done = self.samples[0]
            speed = (self.current - done) / (now - before) if now - before > 0.5 else 0
            percentage = self.current * 100 / self.total
            filled_blocks = math.floor(percentage / 5)
            details = PROGRESS_BAR.format(
                round(percentage, 2),
                humanbytes(self.current) or "0 B",
                humanbytes(self.total),
                f"{humanbytes(speed)}/s" if speed else "...",
                (TimeFormatter(round((self.total - self.current) / speed) * 1000) or "0s") if speed else "...",
                "■" * filled_blocks + "□" * (20 - filled_blocks)
            )
        else:
            details = f"<b>⏱ Time</b> : {TimeFormatter(int(now - self.since) * 1000) or '0s'}"
        return "\n\n".join(part for part in (self.title, details, self.note) if part)


def _job(message):
    """The job shown in this message. Stops the rename if Cancel was pressed."""
    job = running[message.chat.id, message.id]
    if job.cancelled:
        raise StopTransmission  # a download/upload call then returns None
    return job


def step(message, title, total=0, path=None):
    """The rename goes on with its next step."""
    _job(message).start(title, total, path=path)


def cancel_rename(message):
    job = running.get((message.chat.id, message.id))
    if job:
        job.cancelled = True


async def progress_for_pyrogram(current, total, title, message):
    job = _job(message)
    if job.title != title:
        job.start(title, total, current)
    job.current = current
    if current == total:
        job.start("⏳ Finishing...  ⚡")


@asynccontextmanager
async def live_status(message, job):
    """Keeps the message of a running rename up to date."""
    task = asyncio.create_task(_show(message, job))
    try:
        yield
    finally:
        job.over = True  # before Python 3.12, a cancel can get lost when a new step starts at the same moment
        task.cancel()
        await asyncio.wait([task])


async def _show(message, job):
    chat_id, shown = message.chat.id, None
    cancel_button = InlineKeyboardMarkup([[InlineKeyboardButton("✖️ Cancel ✖️", callback_data="cancel")]])
    while not job.over:
        turn = max(time.monotonic(), _next_edit.get(chat_id, 0))
        _next_edit[chat_id] = turn + CHAT_GAP
        await asyncio.sleep(turn - time.monotonic())
        if job.cancelled:
            return
        job.new_step.clear()
        text = job.text()
        try:
            if text != shown:
                await message.edit(text, reply_markup=cancel_button)
                shown = text
        except FloodWait as e:
            _next_edit[chat_id] = time.monotonic() + e.value
        except Exception:
            pass  # for example, the user deleted the message
        try:
            await asyncio.wait_for(job.new_step.wait(), UPDATE_EVERY)
        except asyncio.TimeoutError:
            pass


def humanbytes(size):
    if not size:
        return ""
    power = 2 ** 10
    n = 0
    Dic_powerN = {0: ' ', 1: 'K', 2: 'M', 3: 'G', 4: 'T'}
    while size > power:
        size /= power
        n += 1
    return str(round(size, 2)) + " " + Dic_powerN[n] + 'B'


def TimeFormatter(milliseconds: int) -> str:
    seconds, milliseconds = divmod(int(milliseconds), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    tmp = (
        (str(days) + "d, ") if days else ""
    ) + (
        (str(hours) + "h, ") if hours else ""
    ) + (
        (str(minutes) + "m, ") if minutes else ""
    ) + (
        (str(seconds) + "s, ") if seconds else ""
    ) + (
        (str(milliseconds) + "ms, ") if milliseconds else ""
    )
    return tmp[:-2]


PROGRESS_BAR = """\
{5}

<b>📁 Size</b> : {1} | {2}
<b>⏳️ Done</b> : {0}%
<b>🚀 Speed</b> : {3}
<b>⏰️ ETA</b> : {4} """

