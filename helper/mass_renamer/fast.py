"""Fast transfers for the helpers. Kurigram asks for one part of a file, waits for it and then asks for the next, and
the way to Telegram is long. A fast helper asks for several parts at once. Every part is checked, so a file is complete
or the transfer fails."""
import asyncio
import logging
import os
import random
import time
from collections import deque
from types import SimpleNamespace

from pyrogram import Client, StopTransmission, raw
from pyrogram.crypto import aes
from pyrogram.errors import FloodPremiumWait, FloodWait
from pyrogram.file_id import FileType
from pyrogram.session import Session

from helper.auto_worker import _name_of as name_of
from helper.mass_renamer import programs
from helper.progress import humanbytes

log = logging.getLogger("helpers")

MB = 1024 * 1024
# Downloads use one connection on purpose: with 4, the real server got slower (25 instead of 44 MB/s). See AGENTS.md.
DOWN = 4             # parts of 1 MB that are downloaded at once
UP = 8               # parts of 512 KB that are uploaded at once (Kurigram: 4)
EXTRA_UP = 16        # the same for an extra fast helper, over all its connections
CONNECTIONS = 4      # for each upload of an extra fast helper; one alone reached 4.5 MB/s at most
ACCOUNT_UPLOADS = 2  # files that a Premium account uploads at once in another program; the bots download for it
UP_PART = MB // 2
SMALL = 10 * MB      # smaller files go the normal way: Telegram wants them in another form
LONGEST_WAIT = 30    # seconds; for a longer one the file goes back in the queue
TRIES = 3            # for a part that comes back wrong
ASKS = 10            # for a part that does not come at all
SIGNS = ("", " ⚡", " 🚀", " 🧩")  # normal, fast, extra fast, own program: behind the name of a helper
BIG = (FileType.VIDEO, FileType.DOCUMENT, FileType.AUDIO)

try:
    import cryptg  # encrypts with a third of the processor time of TgCrypto, for all Telegram connections of the bot
except ImportError:
    log.warning("The package cryptg is missing, so the transfers need more of the processor")
else:
    def _decrypt(data, key, iv):
        if not data or len(data) % 16:  # a damaged packet: Kurigram connects again after a ValueError, cryptg has an error of its own
            raise ValueError("Data size must match a multiple of 16 bytes")
        return cryptg.decrypt_ige(data, key, iv)

    aes.ige256_encrypt, aes.ige256_decrypt = cryptg.encrypt_ige, _decrypt


class FastClient(Client):
    # 1: fast, 2: extra fast, 3: the same in another program; the admin switches it on the Helpers page, from the next file on
    fast = 0

    async def _part(self, session, query, is_good, window):
        """Transfer one part. When Telegram asks to wait, this file goes on with fewer parts at once. A connection that is
        slow or hangs does not get better: Kurigram would ask over it again and again, so a new one is opened."""
        tries = asks = 0
        while tries < TRIES:
            connection, asked = session.connection, time.monotonic()
            try:
                answer = await session.invoke(query, retries=1, sleep_threshold=0)
            except (FloodWait, FloodPremiumWait) as e:
                if e.value > LONGEST_WAIT:
                    raise FloodWait(e.value)
                if time.monotonic() - window.slowed > 10:  # the parts at once are all asked to wait
                    window.size, window.slowed = max(1, window.size // 2), time.monotonic()
                    log.warning("Helper %s: Telegram asks to wait %s s, the %s goes on with %s part(s) at once",
                                name_of(self), e.value, window.kind, window.size)
                await asyncio.sleep(e.value)
                continue
            except TimeoutError:  # no answer in time, or Telegram had an error of its own: then the connection is good
                late, asks = time.monotonic() - asked >= Session.WAIT_TIMEOUT, asks + 1
                if asks == ASKS:
                    raise TimeoutError(f"The {window.kind} got {'no answer' if late else 'only errors'} from Telegram, {ASKS} times")
                if late:
                    await self._connect_again(session, connection, window)
                continue
            if is_good(answer):
                return answer
            tries += 1
        raise RuntimeError("Telegram sent a wrong part of the file")

    async def _connect_again(self, session, connection, window):
        """Open a new connection instead of this one, only once: all its parts come here at the same moment."""
        old, restart = getattr(session, "replaced", (None, None))
        if old is not connection:
            if session.connection is not connection or session.restart_lock.locked():
                return  # Kurigram did it already or does it now, because nothing at all came for 10 seconds
            log.warning("Helper %s: Telegram (DC %s) does not answer, the %s goes on over a new connection",
                        name_of(self), session.dc_id, window.kind)
            restart = asyncio.ensure_future(session.restart())
            session.replaced = connection, restart
        await asyncio.shield(restart)  # it goes on when this file is stopped, because the next one needs the connection

    async def handle_download(self, packet):
        file_id, folder, name, in_memory, size, progress, progress_args = packet
        if self.fast == 3 and not in_memory and size > SMALL and file_id.file_type in BIG:
            try:
                return await programs.transfer(self, size, progress, progress_args, get=file_id.encode(),
                                               to=[str(folder), name])
            except StopTransmission:
                return None
            except programs.Ended:
                log.error("Helper %s: the main program does this download itself", name_of(self))
        return await super().handle_download(packet)

    async def get_file(self, file_id, file_size=0, limit=0, offset=0, progress=None, progress_args=()):
        if not self.fast or file_size <= SMALL or limit or offset or file_id.file_type not in BIG:
            async for chunk in super().get_file(file_id, file_size, limit, offset, progress, progress_args):
                yield chunk
            return
        async with self.get_file_semaphore:
            session = await self.get_session(file_id.dc_id, is_media=True)
            location = raw.types.InputDocumentFileLocation(id=file_id.media_id, access_hash=file_id.access_hash,
                                                           file_reference=file_id.file_reference,
                                                           thumb_size=file_id.thumbnail_size)
            window, parts, start, done = SimpleNamespace(size=DOWN, slowed=-60, kind="download"), deque(), 0, 0
            try:
                while done < file_size:
                    while start < file_size and len(parts) < window.size:
                        size = min(MB, file_size - start)
                        parts.append(asyncio.create_task(self._part(
                            session, raw.functions.upload.GetFile(location=location, offset=start, limit=MB),
                            lambda a, size=size: isinstance(a, raw.types.upload.File) and len(a.bytes) == size, window)))
                        start += MB
                    chunk = (await parts[0]).bytes
                    parts.popleft()
                    yield chunk
                    done += len(chunk)
                    if progress:
                        await progress(done, file_size, *progress_args)
            finally:
                await _cancel(parts)

    async def save_file(self, path, file_id=None, file_part=0, progress=None, progress_args=()):
        size = os.path.getsize(path) if isinstance(path, str) else 0
        if not self.fast or file_id is not None or not SMALL < size <= (4000 if self.me.is_premium else 2000) * MB:
            return await super().save_file(path, file_id, file_part, progress, progress_args)
        if self.fast == 3:
            try:
                number, total, name = await programs.transfer(self, size, progress, progress_args, put=path)
                return raw.types.InputFileBig(id=number, parts=total, name=name)
            except programs.Ended:
                log.error("Helper %s: the main program does this upload itself", name_of(self))
        async with self.save_file_semaphore:
            began, dc_id = time.monotonic(), await self.storage.dc_id()
            own = self.me.is_premium  # an account uploads two files at once, and one connection for both would slow them down
            sessions = [await self.get_session(dc_id, is_media=True, temporary=own)]
            if self.fast > 1:
                more = await asyncio.gather(*(self.get_session(dc_id, is_media=True, temporary=True)
                                              for _ in range(CONNECTIONS - 1)), return_exceptions=True)
                sessions += [session for session in more if not isinstance(session, BaseException)]
            # not rnd_id(): it is made from the clock, and another program can get the same number at the same moment
            number, total = random.getrandbits(63), -(-size // UP_PART)
            window = SimpleNamespace(size=EXTRA_UP if len(sessions) > 1 else UP, slowed=-60, kind="upload")
            parts, asked, done = {}, 0, 0  # parts: the running part -> its connection
            with open(path, "rb") as file:
                try:
                    while done < total:
                        while asked < total and len(parts) < window.size:
                            data = await asyncio.to_thread(file.read, UP_PART)  # all helpers would wait for the disk
                            session = min(sessions, key=list(parts.values()).count)
                            parts[asyncio.create_task(self._part(session, raw.functions.upload.SaveBigFilePart(
                                file_id=number, file_part=asked, file_total_parts=total, bytes=data),
                                lambda a: a is True, window))] = session
                            asked += 1
                        ready, _ = await asyncio.wait(parts, return_when=asyncio.FIRST_COMPLETED)
                        for part in ready:
                            part.result()
                            del parts[part]
                        done += len(ready)
                        if progress:
                            await progress(min(done * UP_PART, size), size, *progress_args)
                finally:
                    await _cancel(parts)
                    await asyncio.gather(*(session.stop() for session in sessions[0 if own else 1:]), return_exceptions=True)
            log.info("Helper %s: uploaded %s with %s/s over %s connection(s)", name_of(self), humanbytes(size),
                     humanbytes(size / max(time.monotonic() - began, 1)), len(sessions))
            return raw.types.InputFileBig(id=number, parts=total, name=os.path.basename(path))


async def _cancel(parts):
    for part in parts:
        part.cancel()
    await asyncio.gather(*parts, return_exceptions=True)
