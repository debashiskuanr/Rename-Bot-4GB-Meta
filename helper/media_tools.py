# helper/media_tools.py
"""ffprobe / ffmpeg helpers shared by the manual renamer and the auto pipeline."""
import asyncio
import json
import logging
import os
import re
from xml.etree import ElementTree

from helper.name_cleaner import has_ad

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
    "dan": "Danish", "da": "Danish", "swe": "Swedish", "sv": "Swedish", "nor": "Norwegian", "nob": "Norwegian", "no": "Norwegian",
    "dut": "Dutch", "nld": "Dutch", "nl": "Dutch", "pol": "Polish", "pl": "Polish", "vie": "Vietnamese", "vi": "Vietnamese",
    "fil": "Filipino", "tl": "Filipino", "per": "Persian", "fas": "Persian", "fa": "Persian", "gre": "Greek", "ell": "Greek",
    "el": "Greek", "nep": "Nepali", "ne": "Nepali", "asm": "Assamese", "as": "Assamese", "sin": "Sinhala", "si": "Sinhala",
    "bho": "Bhojpuri", "may": "Malay", "msa": "Malay", "ms": "Malay", "ukr": "Ukrainian", "uk": "Ukrainian",
    "heb": "Hebrew", "he": "Hebrew", "fin": "Finnish", "fi": "Finnish", "hun": "Hungarian", "hu": "Hungarian",
    "cze": "Czech", "ces": "Czech", "cs": "Czech", "rum": "Romanian", "ron": "Romanian", "ro": "Romanian",
}

MP4_LIKE = {".mp4", ".m4v", ".mov"}
MKV_LIKE = {".mkv", ".mka"}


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
    except asyncio.CancelledError:
        proc.kill()  # or it goes on writing after its folder is deleted
        raise
    return proc.returncode, out, err


async def probe(path):
    """Return {'duration', 'width', 'height', 'streams': [...], 'tags': {...}, 'chapters': [names]} for a local file
    (empty streams if not media)."""
    info = {"duration": 0, "width": 0, "height": 0, "streams": [], "tags": {}, "chapters": []}
    code, out, err = await run([
        "ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-show_chapters", path
    ], timeout=120)
    if code != 0 or not out:
        log.warning("ffprobe failed for %s: %s", path, err.decode(errors="ignore")[-300:])
        return info
    data = json.loads(out.decode(errors="ignore"))
    try:
        info["duration"] = int(float(data.get("format", {}).get("duration") or 0))
    except ValueError:
        pass
    info["tags"] = data.get("format", {}).get("tags") or {}
    info["chapters"] = [(c.get("tags") or {}).get("title") or "" for c in data.get("chapters", [])]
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
            "title": tags.get("title"),
            "filename": tags.get("filename"),  # of an attachment, such as a font
            "mimetype": tags.get("mimetype"),
            "tags": tags,
        })
        if kind == "video" and not info["width"]:
            info["width"] = s.get("width") or 0
            info["height"] = s.get("height") or 0
    return info


def has_av(info):
    return any(s["type"] in ("video", "audio") for s in info["streams"])


def _is_old(key, value, ours):
    """Is this old tag an ad, or another version of one that we write ("title-eng")?"""
    return has_ad(f"{key} {value}") or key.split("-")[0].lower() in ours


def _without_ads(option, tags, ours):
    """ffmpeg options that take ads out of the old tags, and other versions of the ones we write ("title-eng")."""
    return [part for key, value in tags.items() if key.lower() not in ours
            and _is_old(key, value, ours) for part in (option, f"{key}=")]


def _write_tags(path, tags):
    """The file with tags that mkvpropedit reads."""
    root = ElementTree.Element("Tags")
    tag = ElementTree.SubElement(root, "Tag")
    for key, value in tags.items():
        name, language = re.fullmatch(r"(.+?)(?:-([a-z]{3}))?", key, re.S).groups()
        simple = ElementTree.SubElement(tag, "Simple")
        for part, text in (("Name", name.upper()), ("String", value), ("TagLanguage", language or "und")):
            ElementTree.SubElement(simple, part).text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)
    ElementTree.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def _is_complete(path):
    """Is nothing missing at the end of this MKV file? It has two parts, and each one starts with its length."""
    with open(path, "rb") as file:
        for part in (b"\x1a\x45\xdf\xa3", b"\x18\x53\x80\x67"):  # the header, then all the rest
            if file.read(4) != part:
                return False
            first = file.read(1)[0]
            more = 8 - first.bit_length()  # so many bytes of the length come after the first one
            file.seek(int.from_bytes(bytes([first & 0x7F >> more]) + file.read(more), "big"), os.SEEK_CUR)
        return file.tell() <= os.path.getsize(path)


async def edit_metadata(src, dst, title, tag_text, info):
    """The same as clean_metadata() with a tag_text, but inside an MKV file: nothing is copied, so the disk has almost
    no work. src becomes dst. Returns False when the file needs clean_metadata(); src is still there then."""
    streams = [s for s in info["streams"] if s["type"] not in ("cover", "attachment")]
    attached = [s for s in info["streams"] if s["type"] in ("cover", "attachment")]
    if not tag_text or not info["duration"] or os.path.splitext(dst)[1].lower() not in MKV_LIKE \
            or any(has_ad(f"{key} {value}") for s in attached for key, value in s["tags"].items()):
        return False
    folder = os.path.dirname(dst)
    files = [os.path.join(folder, name) for name in ("options.json", "tags.xml")]
    try:
        code, out, _ = await run(["mkvmerge", "-J", src])
        found = json.loads(out.decode(errors="ignore")) if code == 0 else {}
        tracks = found.get("tracks", [])
        if found.get("container", {}).get("type") != "Matroska" or not _is_complete(src) \
                or [t["type"].replace("subtitles", "subtitle") for t in tracks] != [s["type"] for s in streams]:
            return False

        ours = {"title": title, "comment": tag_text, "artist": tag_text, "author": tag_text}
        left_out = {**ours, "encoder": "", "creation_time": ""}  # the last two are not tags in the file
        tags = {key: value for key, value in info["tags"].items() if not _is_old(key, value, left_out)}
        _write_tags(files[1], {**tags, "comment": tag_text, "artist": tag_text, "author": tag_text})
        options = [src, "--tags", f"global:{files[1]}", "--edit", "info", "--set", f"title={title}",
                   "--set", "muxing-application=Lavf", "--set", "writing-application=Lavf"]  # as ffmpeg writes them
        if any(map(has_ad, info["chapters"])):
            options += ["--chapters", ""]
        for track, s in zip(tracks, streams):
            number = track["properties"]["number"]
            name = " - ".join(p for p in (s["type"] != "video" and lang_name(s["language"]), tag_text) if p)
            options += ["--edit", f"track:@{number}", "--set", f"name={name}"]
            old = {key: value for key, value in s["tags"].items() if key.lower() not in ("title", "language")}
            if any(_is_old(key, value, ["title"]) for key, value in old.items()):
                files.append(os.path.join(folder, f"tags{number}.xml"))
                _write_tags(files[-1], {key: value for key, value in old.items() if not _is_old(key, value, ["title"])})
                options += ["--tags", f"track:@{number}:{files[-1]}"]
        with open(files[0], "w", encoding="utf-8") as file:  # in a file, every language works on every server
            json.dump(options, file)
        code, out, _ = await run(["mkvpropedit", f"@{files[0]}"])
        after = await probe(src)
        if code not in (0, 1) or after["tags"].get("title") != title or after["duration"] != info["duration"] \
                or [(s["type"], s["codec"]) for s in after["streams"]] != [(s["type"], s["codec"]) for s in info["streams"]]:
            log.warning("The metadata of %s could not be changed in place: %s", src, out.decode(errors="ignore")[-300:])
            return False
    except FileNotFoundError:  # MKVToolNix is not installed
        return False
    finally:
        for path in files:
            if os.path.exists(path):
                os.remove(path)
    os.replace(src, dst)
    return True


async def _in_order(path):
    """Do the frames of the first 30 seconds come one after the other?"""
    code, out, _ = await run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+30",
                              "-show_entries", "frame=pts_time", "-of", "csv=p=0", path])
    times = [float(line.split(",")[0]) for line in out.decode().split() if line[0].isdigit()]
    return code == 0 and times == sorted(times)


async def clean_metadata(src, dst, title, tag_text="", info=None):
    """Copy src to dst without re-encoding. The old metadata stays, but not the ads in it. The title becomes
    the new one, and tag_text goes into the comment, the artist and the track names, e.g. "Hindi - <tag_text>".
    Without a tag_text ALL old metadata is wiped (global, per-track, chapters), except the languages of the tracks.
    Fonts and covers stay; data tracks (timecodes) are left out, because MP4 files can't be written with them.
    Returns True on success."""
    info = info or await probe(src)
    if not has_av(info):
        return False

    ext = os.path.splitext(dst)[1].lower()
    kept, covers = [], []
    for s in info["streams"]:
        if s["type"] == "cover" and ext in MKV_LIKE:
            covers.append(s)
        elif s["type"] in ("video", "audio", "subtitle", "cover") or s["type"] == "attachment" and ext in MKV_LIKE:
            kept.append(s)

    cmd = ["ffmpeg", "-y", "-v", "error", "-i", src]
    for s in kept:
        cmd += ["-map", f"0:{s['index']}"]
    cmd += ["-c", "copy", "-fflags", "+bitexact"]
    if not tag_text:
        cmd += ["-map_metadata", "-1", "-map_metadata:s", "-1"]
    if not tag_text or any(map(has_ad, info["chapters"])):
        cmd += ["-map_chapters", "-1"]
    pictures = []
    for s in covers:  # ffmpeg would copy a cover as a second video track, so it is saved and attached again
        kind = s["codec"].replace("mjpeg", "jpeg")
        name = f"cover{len(pictures) or ''}.{kind.replace('jpeg', 'jpg')}"
        picture = os.path.join(os.path.dirname(dst), name)
        code, _, err = await run(["ffmpeg", "-y", "-v", "error", "-i", src, "-map", f"0:{s['index']}", "-c", "copy",
                                  "-frames:v", "1", "-update", "1", picture])
        if code == 0:
            cmd += ["-attach", picture]
            kept.append({"type": "attachment", "codec": None, "language": None, "filename": name, "mimetype": f"image/{kind}", "tags": {}})
            pictures.append(picture)
        else:
            log.warning("The cover of %s could not be kept: %s", src, err.decode(errors="ignore")[-300:])
    if tag_text:
        ours = {"title": title, "comment": tag_text, "artist": tag_text, "author": tag_text}
        cmd += _without_ads("-metadata", info["tags"], ours)
        for key, value in ours.items():
            cmd += ["-metadata", f"{key}={value}"]

    for idx, s in enumerate(kept):
        if tag_text:
            cmd += _without_ads(f"-metadata:s:{idx}", s["tags"], ["title"] if s["type"] in ("video", "audio", "subtitle") else [])
        language = (s["language"] or "").strip()
        if language and language.lower() != "und":
            cmd += [f"-metadata:s:{idx}", f"language={language}"]
        if s["codec"] == "mov_text" and ext in MKV_LIKE:  # MP4 subtitles don't fit into MKV as they are
            cmd += [f"-c:{idx}", "srt"]
        if s["type"] == "video" and tag_text:
            cmd += [f"-metadata:s:{idx}", f"title={tag_text}"]
        elif s["type"] in ("audio", "subtitle"):
            name = lang_name(language)
            title = " - ".join(p for p in (name, tag_text) if p)
            if title:
                cmd += [f"-metadata:s:{idx}", f"title={title}"]
        elif s["type"] == "attachment":  # an MKV file can't be written without these two
            cmd += [f"-metadata:s:{idx}", f"filename={s['filename'] or f'attachment{idx}'}",
                    f"-metadata:s:{idx}", f"mimetype={s['mimetype'] or 'application/octet-stream'}"]

    if ext in MP4_LIKE:
        cmd += ["-movflags", "+faststart"]  # lets Telegram start playback before the full download
    cmd.append(dst)

    code, _, err = await run(cmd)
    if code != 0 and b"unknown timestamp" in err:  # old AVI videos don't have the time of every frame, ffmpeg can work it out
        order = [arg for idx, s in enumerate(kept) if s["codec"] in ("h264", "hevc") for arg in (f"-bsf:{idx}", "dts2pts")]
        code, _, err = await run(cmd[:4] + ["-fflags", "+genpts"] + cmd[4:-1] + order + [dst])
        if code == 0 and not await _in_order(dst):
            code, err = 1, b"The frames would be in the wrong order"
    for picture in pictures:
        os.remove(picture)
    if code != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
        log.warning("Metadata cleaning failed for %s: %s", src, err.decode(errors="ignore")[-500:])
        if os.path.exists(dst):
            os.remove(dst)
        return False
    return True
