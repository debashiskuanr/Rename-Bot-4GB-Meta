# helper\ffmpeg.py
import os
import asyncio

from collections import defaultdict

from PIL import Image

import json
import subprocess
# from .geminiAI import get_metadata_from_gemini
from config import LOG_CHANNEL, PORT
from .ai_language_detector import ai_detect_languages
from .stream_utils import get_hash
from .media_tools import clean_metadata, probe
from .name_cleaner import clean_name, split_ext
from .progress import running, step
from .smart_name import must_listen, new_name, read_details






async def add_metadata(input_path, output_path, metadata, ms):
    """Wipe every old tag (title, comments, track names, chapters) and write ours. Languages are kept."""
    step(ms, "🏷 Cleaning Old Metadata & Adding Yours...  ⚡", os.path.getsize(input_path), output_path)
    try:
        if await clean_metadata(input_path, output_path, metadata or ""):
            return output_path
    except Exception as e:
        print(f"Error occurred while adding metadata: {str(e)}")
    running[ms.chat.id, ms.id].note = "<i>Failed To Add Metadata, Sending The Plain Renamed File ❌</i>"
    return None


async def ai_rename_file(file_path, file_name, caption, template, listen=True):
    """A clean name made from the old name, the caption and the file itself.
    The AI listens only when none of them tells the language (and listen is on)."""
    info = await probe(file_path)
    ext = split_ext(file_name)[1] or ".mkv"
    kinds = [s["type"] for s in info["streams"]]
    if "video" not in kinds:  # music, a book, a zip: there is no episode or quality to look for
        return clean_name(file_name)[0] + ext
    details = read_details(file_name, caption, info)
    if listen and must_listen(details, info):
        try:
            heard = await ai_detect_languages(file_path, info)
            details = read_details(file_name, caption, info, [h and h[0] for h in heard])
        except Exception as e:
            print("❌ The AI could not listen to the file ::", e)
    return new_name(template, details, ext)


async def probe_media_with_ffprobe(client, message, temp_dir="downloads"):
    print("\n================= FFPROBE DEBUG START =================")

    if not message:
        print("❌ Message is None")
        return None

    media = message.video or message.document or message.audio
    if not media:
        print("❌ No media found in message")
        return None

    print(f"📁 File name: {getattr(media, 'file_name', None)}")
    print(f"📦 File size: {getattr(media, 'file_size', None)}")
    print(f"⏱ Duration: {getattr(media, 'duration', None)}")

    os.makedirs(temp_dir, exist_ok=True)
    temp_path = os.path.join(temp_dir, f"probe_{message.id}.mkv")

    CHUNK_LIMIT = 1 * 1024 * 1024  # 1MB
    downloaded = 0

    try:
        print("📥 Starting header download...")

        with open(temp_path, "wb") as f:
            async for chunk in client.stream_media(media, limit=CHUNK_LIMIT):
                f.write(chunk)
                downloaded += len(chunk)
                print(f"   ➜ Downloaded: {downloaded} bytes")

                if downloaded >= CHUNK_LIMIT:
                    break

        print(f"✅ Header download complete. Total: {downloaded} bytes")

        if not os.path.exists(temp_path):
            print("❌ Temp file not created")
            return None

        if downloaded == 0:
            print("❌ Nothing downloaded")
            return None

        # FFPROBE COMMAND
        cmd = [
            "ffprobe",
            "-v", "error",
            "-show_entries",
            "stream=index,codec_type:stream_tags=language",
            "-of", "json",
            temp_path
        ]

        print("🚀 Running ffprobe command:")
        print(" ".join(cmd))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        stdout, stderr = await proc.communicate()

        print(f"🔢 ffprobe return code: {proc.returncode}")
        print("📤 STDOUT:")
        print(stdout.decode(errors="ignore"))
        print("📤 STDERR:")
        print(stderr.decode(errors="ignore"))

        if proc.returncode != 0:
            print("❌ ffprobe failed with non-zero return code")
            return None

        if not stdout:
            print("❌ ffprobe returned empty stdout")
            return None

        try:
            probe_data = json.loads(stdout.decode())
            print("✅ JSON parsed successfully")
            print("Streams found:", probe_data.get("streams"))
            return probe_data
        except Exception as e:
            print("❌ JSON parse error:", e)
            return None

    except Exception as e:
        print("❌ Exception in probe_media_with_ffprobe:", e)
        return None

    finally:
        print("🧹 Cleaning up temp file")
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
                print("✅ Temp file removed")
            except Exception as e:
                print("❌ Failed to remove temp file:", e)

        print("================= FFPROBE DEBUG END =================\n")




async def smart_language_detection(message, ms):
    """The language spoken in each audio track, from short samples of the file on Telegram (it is not downloaded whole).
    A list of (language, probability), or None for a track without clear speech."""
    source = f"http://127.0.0.1:{PORT}/{message.chat.id}/{message.id}?hash={get_hash(message.chat.id, message.id)}"
    info = await probe(source)
    tracks = sum(s["type"] == "audio" for s in info["streams"])
    if not tracks:
        return []
    await ms.edit(f"<b>🎙 AI Is Listening To {tracks} Audio Track{'s' if tracks > 1 else ''}...</b>")
    return await ai_detect_languages(source, info)
