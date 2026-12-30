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
from pyrogram.errors import FloodPremiumWait, FloodWait
from pyrogram.file_id import FileType

log = logging.getLogger("helpers")

MB = 1024 * 1024
DOWN = 4             # parts of 1 MB that are downloaded at once
UP = 8               # parts of 512 KB that are uploaded at once (Kurigram: 4)
UP_PART = MB // 2
SMALL = 10 * MB      # smaller files go the normal way: Telegram wants them in another form
LONGEST_WAIT = 30    # seconds; for a longer one the file goes back in the queue
TRIES = 3            # for a part that comes back wrong


class FastClient(Client):
    fast = False     # the admin switches it on the Helpers page; it counts from the next file on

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
                    log.warning("Helper %s: Telegram asks to wait %s s, the file goes on with %s part(s) at once",
                                self.name, e.value, window.size)
                await asyncio.sleep(e.value)
                continue
            if is_good(answer):
                return answer
            tries += 1
        raise RuntimeError("Telegram sent a wrong part of the file")

    async def get_file(self, file_id, file_size=0, limit=0, offset=0, progress=None, progress_args=()):
        if (not self.fast or file_size <= SMALL or limit or offset
                or file_id.file_type not in (FileType.VIDEO, FileType.DOCUMENT, FileType.AUDIO)):
            async for chunk in super().get_file(file_id, file_size, limit, offset, progress, progress_args):
                yield chunk
            return
        async with self.get_file_semaphore:
            session = await self.get_session(file_id.dc_id, is_media=True)
            location = raw.types.InputDocumentFileLocation(id=file_id.media_id, access_hash=file_id.access_hash,
                                                           file_reference=file_id.file_reference,
                                                           thumb_size=file_id.thumbnail_size)
            window, parts, start, done = SimpleNamespace(size=DOWN, slowed=-60), deque(), 0, 0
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
        async with self.save_file_semaphore:
            session = await self.get_session(await self.storage.dc_id(), is_media=True)
            number, total = self.rnd_id(), -(-size // UP_PART)
            window, parts, asked, done = SimpleNamespace(size=UP, slowed=-60), set(), 0, 0
            with open(path, "rb") as file:
                try:
                    while done < total:
                        while asked < total and len(parts) < window.size:
                            parts.add(asyncio.create_task(self._part(session, raw.functions.upload.SaveBigFilePart(
                                file_id=number, file_part=asked, file_total_parts=total, bytes=file.read(UP_PART)),
                                lambda a: a is True, window)))
                            asked += 1
                        ready, _ = await asyncio.wait(parts, return_when=asyncio.FIRST_COMPLETED)
                        for part in ready:
                            part.result()
                            parts.remove(part)
                        done += len(ready)
                        if progress:
                            await progress(min(done * UP_PART, size), size, *progress_args)
                finally:
                    await _cancel(parts)
            return raw.types.InputFileBig(id=number, parts=total, name=os.path.basename(path))


async def _cancel(parts):
    for part in parts:
        part.cancel()
    await asyncio.gather(*parts, return_exceptions=True)
