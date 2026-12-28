# helper\ffmpeg.py
import os

from collections import defaultdict

from PIL import Image

import logging
import subprocess
# from .geminiAI import get_metadata_from_gemini
from config import LOG_CHANNEL, PORT
from .ai_language_detector import ai_detect_languages
from .stream_utils import get_hash
from .media_tools import clean_metadata, probe
from .name_cleaner import clean_name, split_ext
from .progress import running, step
from .smart_name import must_listen, new_name, read_details






async def add_metadata(input_path, output_path, title, metadata, ms):
    """Write the new title and the user's text. Other old information stays, but not the ads in it."""
    step(ms, "🏷 Cleaning Old Metadata & Adding Yours...  ⚡", os.path.getsize(input_path), output_path)
    try:
        if await clean_metadata(input_path, output_path, title, metadata or ""):
            return output_path
    except Exception:
        logging.exception("Adding the metadata failed")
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
        except Exception:
            logging.exception("The AI could not listen to the file")
    return new_name(template, details, ext)


def stream_link(message):
    """The bot's own link to a file on Telegram. ffmpeg can jump to any part of it, so the file isn't downloaded whole."""
    return f"http://127.0.0.1:{PORT}/{message.chat.id}/{message.id}?hash={get_hash(message.chat.id, message.id)}"


async def smart_language_detection(message, ms):
    """The language spoken in each audio track, from short samples of the file on Telegram (it is not downloaded whole).
    A list of (language, probability), or None for a track without clear speech."""
    source = stream_link(message)
    info = await probe(source)
    tracks = sum(s["type"] == "audio" for s in info["streams"])
    if not tracks:
        return []
    await ms.edit(f"<b>🎙 AI Is Listening To {tracks} Audio Track{'s' if tracks > 1 else ''}...</b>")
    return await ai_detect_languages(source, info)
