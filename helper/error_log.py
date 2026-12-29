# helper/error_log.py
"""Sends the bot's errors to the log channel, or to the admin when that fails, with the log as a text file.
It gets everything that is logged as an error: logging.exception(...) in this project, and also what goes wrong in a
button or a command without being caught, because Kurigram logs that."""
import asyncio
import io
import logging
import time
import traceback
from collections import deque
from urllib.parse import unquote, urlsplit

from aiohttp.http_exceptions import BadHttpMessage
from pyrogram.enums import ParseMode
from pyrogram.errors import InputUserDeactivated, MessageNotModified, QueryIdInvalid, UserIsBlocked

from config import ADMIN, API_HASH, BOT_TOKEN, DATABASE_URL, LOG_CHANNEL, STRING_SESSION
from helper.menus import esc

# Nothing is wrong with the bot. BadHttpMessage: a stranger on the internet tries the port of the web server.
NORMAL = (MessageNotModified, QueryIdInvalid, UserIsBlocked, InputUserDeactivated, BadHttpMessage)
AGAIN_AFTER = 3600      # seconds until the same error is sent again
PAUSE = 60              # seconds between two messages
SHOWN = 3               # errors in the message itself, the file has all


SESSIONS = []            # the logins of the helper bots and accounts


def _secrets():
    values = [API_HASH, BOT_TOKEN, STRING_SESSION, DATABASE_URL, *SESSIONS]
    for word in urlsplit(DATABASE_URL or "").netloc.rpartition("@")[0].split(":")[1:]:  # the database password
        values += [word, unquote(word)]
    return [value for value in values if value]


def hide_secrets(text):
    for secret in _secrets():
        text = text.replace(secret, "***")
    return text


class ErrorLog(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        self.lines = deque(maxlen=2000)  # the last lines of the log
        self.errors = {}                # where it went wrong -> the error, how often since the last message, when that was

    def emit(self, record):
        """Runs in any thread, so it only takes notes."""
        try:
            text = self.format(record)
            self.lines.append(text)
            error = record.exc_info[1] if record.exc_info else None
            if record.levelno < logging.ERROR or isinstance(error, NORMAL):
                return
            if error:
                place = type(error), *((f.filename, f.lineno) for f in traceback.extract_tb(error.__traceback__))
            else:
                place = record.pathname, record.lineno
            known = self.errors.setdefault(place, {"count": 0, "sent": None})
            known.update(count=known["count"] + 1, text=text, what=record.getMessage(),
                         error=f"{type(error).__name__}: {error}" if error else "")
        except Exception:
            self.handleError(record)

    async def run(self, bot):
        while True:
            await asyncio.sleep(PAUSE if await self.send(bot) else 10)

    async def send(self, bot):
        """Send the errors that are new, or an hour old and still happening. Returns True if there were any."""
        now = time.monotonic()
        new = [dict(e, known=e) for e in list(self.errors.values())
               if e["count"] and (e["sent"] is None or now - e["sent"] > AGAIN_AFTER)]
        if not new:
            return False
        parts = [f"<b>{esc(hide_secrets(e['what']), 120)}</b>" + (f"\n<code>{esc(hide_secrets(e['error']), 150)}</code>" if e["error"] else "")
                 + (f"\n{e['count']} times" if e["count"] > 1 else "") for e in new[:SHOWN]]
        if len(new) > SHOWN:
            parts.append(f"…and {len(new) - SHOWN} more")
        caption = f"⚠️ <b>{'Error' if len(new) == 1 else f'{len(new)} errors'} in the bot</b>\n\n" + "\n\n".join(parts)
        log = hide_secrets("\n\n".join(e["text"] for e in new) + "\n\n======== The last lines of the log ========\n\n" + "\n".join(self.lines))
        for chat_id in filter(None, (LOG_CHANNEL, ADMIN)):
            file = io.BytesIO(log.encode())
            file.name = "error_log.txt"
            try:
                await bot.send_document(chat_id, file, caption=caption, parse_mode=ParseMode.HTML)
            except Exception as e:
                logging.warning("Could not send the errors to %s: %s", chat_id, e)  # stays noted for the next try
                continue
            for e in new:
                e["known"].update(count=e["known"]["count"] - e["count"], sent=now)
            break
        return True


error_log = ErrorLog()
