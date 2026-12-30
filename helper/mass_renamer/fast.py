"""Fast transfers for the helpers. Kurigram asks for one part of a file, waits for it and then asks for the next, and
the way to Telegram is long. A fast helper asks for several parts at once. Every part is checked, so a file is complete
or the transfer fails."""
import asyncio
import logging
import os
import time
from collections import deque
from types import SimpleNamespace

from pyrogram import Client, raw
from pyrogram.crypto import aes
from pyrogram.errors import FloodPremiumWait, FloodWait
from pyrogram.file_id import FileType

from helper.auto_worker import _name_of as name_of
from helper.progress import humanbytes

log = logging.getLogger("helpers")

MB = 1024 * 1024
DOWN = 4             # parts of 1 MB that are downloaded at once
EXTRA_DOWN = 8       # the same for an extra fast helper, over all its connections
UP = 8               # parts of 512 KB that are uploaded at once (Kurigram: 4)
EXTRA_UP = 16        # the same for an extra fast helper, over all its connections
CONNECTIONS = 4      # for each file of an extra fast helper; one alone reached 4.5 MB/s at most
UP_PART = MB // 2
SMALL = 10 * MB      # smaller files go the normal way: Telegram wants them in another form
LONGEST_WAIT = 30    # seconds; for a longer one the file goes back in the queue
TRIES = 3            # for a part that comes back wrong
SIGNS = ("", " ⚡", " 🚀")  # normal, fast, extra fast: behind the name of a helper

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
    fast = 0         # 1: fast, 2: extra fast; the admin switches it on the Helpers page, it counts from the next file on

    async def _part(self, session, query, is_good, window):
        """Transfer one part. When Telegram asks to wait, this file goes on with fewer parts at once."""
        tries = 0
        while tries < TRIES:
            try:
                answer = await session.invoke(query, sleep_threshold=0)
            except (FloodWait, FloodPremiumWait) as e:
                if e.value > LONGEST_WAIT:
                    raise FloodWait(e.value)
                if time.monotonic() - window.slowed > 10:  # the parts at once are all asked to wait
                    window.size, window.slowed = max(1, window.size // 2), time.monotonic()
                    log.warning("Helper %s: Telegram asks to wait %s s, the %s goes on with %s part(s) at once",
                                name_of(self), e.value, window.kind, window.size)
                await asyncio.sleep(e.value)
                continue
            if is_good(answer):
                return answer
            tries += 1
        raise RuntimeError("Telegram sent a wrong part of the file")

    async def _connections(self, dc_id):
        """The connections for one file. An extra fast helper opens more; all but the first are closed after the file."""
        sessions = [await self.get_session(dc_id, is_media=True)]
        if self.fast > 1:  # the others use the key of the first one, so they need no login of their own
            more = await asyncio.gather(*(self.get_session(dc_id, is_media=True, temporary=True, export_authorization=False)
                                          for _ in range(CONNECTIONS - 1)), return_exceptions=True)
            sessions += [session for session in more if not isinstance(session, BaseException)]
        return sessions

    async def get_file(self, file_id, file_size=0, limit=0, offset=0, progress=None, progress_args=()):
        if (not self.fast or file_size <= SMALL or limit or offset
                or file_id.file_type not in (FileType.VIDEO, FileType.DOCUMENT, FileType.AUDIO)):
            async for chunk in super().get_file(file_id, file_size, limit, offset, progress, progress_args):
                yield chunk
            return
        async with self.get_file_semaphore:
            began, sessions = time.monotonic(), await self._connections(file_id.dc_id)
            location = raw.types.InputDocumentFileLocation(id=file_id.media_id, access_hash=file_id.access_hash,
                                                           file_reference=file_id.file_reference,
                                                           thumb_size=file_id.thumbnail_size)
            window = SimpleNamespace(size=EXTRA_DOWN if len(sessions) > 1 else DOWN, slowed=-60, kind="download")
            parts, start, done = deque(), 0, 0  # parts: the parts in their order, each with its connection
            try:
                while done < file_size:
                    while start < file_size and len(parts) < window.size:
                        size, busy = min(MB, file_size - start), [used for part, used in parts if not part.done()]
                        session = min(sessions, key=busy.count)
                        part = asyncio.create_task(self._part(
                            session, raw.functions.upload.GetFile(location=location, offset=start, limit=MB),
                            lambda a, size=size: isinstance(a, raw.types.upload.File) and len(a.bytes) == size, window))
                        parts.append((part, session))
                        start += MB
                    chunk = (await parts[0][0]).bytes
                    parts.popleft()
                    yield chunk
                    done += len(chunk)
                    if progress:
                        await progress(done, file_size, *progress_args)
            finally:
                await _cancel([part for part, _ in parts])
                await asyncio.gather(*(session.stop() for session in sessions[1:]), return_exceptions=True)
            log.info("Helper %s: downloaded %s with %s/s over %s connection(s)", name_of(self), humanbytes(file_size),
                     humanbytes(file_size / max(time.monotonic() - began, 1)), len(sessions))

    async def save_file(self, path, file_id=None, file_part=0, progress=None, progress_args=()):
        size = os.path.getsize(path) if isinstance(path, str) else 0
        if not self.fast or file_id is not None or not SMALL < size <= (4000 if self.me.is_premium else 2000) * MB:
            return await super().save_file(path, file_id, file_part, progress, progress_args)
        async with self.save_file_semaphore:
            began, dc_id = time.monotonic(), await self.storage.dc_id()
            sessions = await self._connections(dc_id)
            number, total = self.rnd_id(), -(-size // UP_PART)
            window = SimpleNamespace(size=EXTRA_UP if len(sessions) > 1 else UP, slowed=-60, kind="upload")
            parts, asked, done = {}, 0, 0  # parts: the running part -> its connection
            with open(path, "rb") as file:
                try:
                    while done < total:
                        while asked < total and len(parts) < window.size:
                            session = min(sessions, key=list(parts.values()).count)
                            parts[asyncio.create_task(self._part(session, raw.functions.upload.SaveBigFilePart(
                                file_id=number, file_part=asked, file_total_parts=total, bytes=file.read(UP_PART)),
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
                    await asyncio.gather(*(session.stop() for session in sessions[1:]), return_exceptions=True)
            log.info("Helper %s: uploaded %s with %s/s over %s connection(s)", name_of(self), humanbytes(size),
                     humanbytes(size / max(time.monotonic() - began, 1)), len(sessions))
            return raw.types.InputFileBig(id=number, parts=total, name=os.path.basename(path))


async def _cancel(parts):
    for part in parts:
        part.cancel()
    await asyncio.gather(*parts, return_exceptions=True)
