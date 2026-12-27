# helper/media_tools.py
"""ffprobe / ffmpeg helpers shared by the manual renamer and the auto pipeline."""
import asyncio
import json
import logging
import os
import shutil

from PIL import Image

log = logging.getLogger(__name__)

# ISO 639-2 (and a few 639-1) codes -> display names, for audio/subtitle track titles.
LANG_NAMES = {
    "hin": "Hindi", "hi": "Hindi", "eng": "English", "en": "English", "tam": "Tamil", "ta": "Tamil",
    "tel": "Telugu", "te": "Telugu", "mal": "Malayalam", "ml": "Malayalam", "kan": "Kannada", "kn": "Kannada",
    "ben": "Bengali", "bn": "Bengali", "mar": "Marathi", "mr": "Marathi", "guj": "Gujarati", "gu": "Gujarati",
    "pan": "Punjabi", "pa": "Punjabi", "urd": "Urdu", "ur": "Urdu", "ori": "Odia", "or": "Odia",
    "jpn": "Japanese", "ja": "Japanese", "kor": "Korean", "ko": "Korean", "chi": "Chinese", "zho": "Chinese",
    "zh": "Chinese", "spa": "Spanish", "es": "Spanish", "fre": "French", "fra": "French", "fr": "French",
    "ger": "German", "deu": "German", "de": "German", "ita": "Italian", "it": "Italian", "rus": "Russian",
    "ru": "Russian", "ara": "Arabic", "ar": "Arabic", "por": "Portuguese", "pt": "Portuguese",
    "tur": "Turkish", "tr": "Turkish", "ind": "Indonesian", "id": "Indonesian", "tha": "Thai", "th": "Thai",
}

MP4_LIKE = {".mp4", ".m4v", ".mov"}


def lang_name(code):
    """Readable language name for a track tag, or None for missing/undefined."""
    if not code:
        return None
    code = code.strip().lower()
    if code in ("und", "unk", "mis", "zxx", ""):
        return None
    return LANG_NAMES.get(code, code.upper())


async def run(cmd, timeout=None):
    """Run a command without blocking the event loop. Returns (returncode, stdout, stderr)."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return -1, b"", b"timeout"
    return proc.returncode, out, err


async def probe(path):
    """Return {'duration', 'width', 'height', 'streams': [...]} for a local file (empty streams if not media)."""
    info = {"duration": 0, "width": 0, "height": 0, "streams": []}
    code, out, err = await run([
        "ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path
    ], timeout=120)
    if code != 0 or not out:
        log.warning("ffprobe failed for %s: %s", path, err.decode(errors="ignore")[-300:])
        return info
    data = json.loads(out.decode(errors="ignore"))
    try:
        info["duration"] = int(float(data.get("format", {}).get("duration") or 0))
    except ValueError:
        pass
    for s in data.get("streams", []):
        kind = s.get("codec_type")
        if kind == "video" and s.get("disposition", {}).get("attached_pic"):
            kind = "cover"  # embedded cover art, not a real video track
        tags = s.get("tags") or {}
        info["streams"].append({
            "index": s.get("index"),
            "type": kind,
            "codec": s.get("codec_name"),
            "language": tags.get("language") or tags.get("LANGUAGE"),
            "channels": s.get("channels"),
        })
        if kind == "video" and not info["width"]:
            info["width"] = s.get("width") or 0
            info["height"] = s.get("height") or 0
    return info


def has_av(info):
    return any(s["type"] in ("video", "audio") for s in info["streams"])


async def clean_metadata(src, dst, tag_text="", info=None):
    """Copy src to dst without re-encoding, wiping ALL old metadata (global, per-track, chapters)
    and writing our own. Track language tags are read first and written back, so players still
    show the right language. Audio/subtitle titles become e.g. "Hindi - <tag_text>".
    Returns True on success."""
    info = info or await probe(src)
    if not has_av(info):
        return False

    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", src,
        "-map", "0", "-c", "copy",
        "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
        "-fflags", "+bitexact",
    ]
    if tag_text:
        for key in ("title", "comment", "artist", "author"):
            cmd += ["-metadata", f"{key}={tag_text}"]

    for s in info["streams"]:
        idx = s["index"]
        language = (s["language"] or "").strip()
        if language and language.lower() != "und":
            cmd += [f"-metadata:s:{idx}", f"language={language}"]
        if s["type"] == "video" and tag_text:
            cmd += [f"-metadata:s:{idx}", f"title={tag_text}"]
        elif s["type"] in ("audio", "subtitle"):
            name = lang_name(language)
            title = " - ".join(p for p in (name, tag_text) if p)
            if title:
                cmd += [f"-metadata:s:{idx}", f"title={title}"]

    if os.path.splitext(dst)[1].lower() in MP4_LIKE:
        cmd += ["-movflags", "+faststart"]  # lets Telegram start playback before the full download
    cmd.append(dst)

    code, _, err = await run(cmd)
    if code != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
        log.warning("Metadata cleaning failed for %s: %s", src, err.decode(errors="ignore")[-500:])
        if os.path.exists(dst):
            os.remove(dst)
        return False
    return True


def fit_thumbnail(path, max_side=320, max_bytes=200 * 1024):
    """Telegram thumbnails: JPEG, longest side <= 320px, under 200KB. Keeps the aspect ratio."""
    img = Image.open(path).convert("RGB")
    img.thumbnail((max_side, max_side))
    quality = 90
    while True:
        img.save(path, "JPEG", quality=quality)
        if os.path.getsize(path) <= max_bytes or quality <= 40:
            return path
        quality -= 10


async def get_thumbnail(client, media, own_photo, cover_wanted, folder, own_photo_client=None):
    """The picture for an upload: the video's cover (if wanted), else the user's own photo, else the file's thumbnail.
    Returns (thumbnail, cover): the small picture and, if it came from the cover, the full-size one. Both can be None.
    own_photo_client: the bot, when another account reads the file (a file ID only works for the account that got it)."""
    cover = getattr(media, "video_cover", None) if cover_wanted else None
    thumbs = getattr(media, "thumbs", None)
    for account, file_id, name in (
        (client, cover and cover.file_id, "cover.jpg"),
        (own_photo_client or client, own_photo, "own_photo.jpg"),
        (client, thumbs and thumbs[0].file_id, "file_thumb.jpg"),
    ):
        if not file_id:
            continue
        try:
            path = await account.download_media(file_id, file_name=os.path.join(folder, name))
            thumb = fit_thumbnail(shutil.copy(path, os.path.join(folder, "thumb.jpg")))
        except Exception as e:
            log.warning("Could not use %s: %s", name, e)
            continue
        return thumb, path if name == "cover.jpg" else None
    return None, None


async def make_thumbnail(video_path, out_path, duration=0):
    """Grab a representative frame about 15% into the video (skips intros/black frames)."""
    seek = max(1, int(duration * 0.15)) if duration else 5
    code, _, _ = await run([
        "ffmpeg", "-y", "-v", "error", "-ss", str(seek), "-i", video_path,
        "-vf", "thumbnail", "-frames:v", "1", out_path
    ], timeout=180)
    if code != 0 or not os.path.exists(out_path):
        return None
    try:
        return fit_thumbnail(out_path)
    except Exception as e:
        log.warning("Thumbnail resize failed: %s", e)
        return None
