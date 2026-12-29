# helper/pictures.py
"""The thumbnail and the cover of every upload: choose one picture, draw the watermark on it once, make both from it."""
import asyncio
import io
import logging
import os

import aiohttp
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from helper.media_tools import probe, run

log = logging.getLogger(__name__)

THUMB_SIDE = 320            # Telegram's limits for a thumbnail
THUMB_BYTES = 200 * 1024
POSTER_BYTES = 20 * 1024 ** 2  # a larger picture from the internet is not a poster
POSTER_SIDE = 2560
FRAME_GOOD = 25             # brightness and contrast (0-255) that a frame should have
WM_MAX_LENGTH = 40          # characters in each line
WM_MAX_LINES = 3

# Watermark choices
WM_SIZES = {"S": 0.055, "M": 0.08, "L": 0.11}  # text height, as a share of the picture's shorter side
WM_COLORS = {"white": (255, 255, 255), "yellow": (255, 221, 0), "red": (235, 45, 45), "black": (0, 0, 0)}
WM_STRENGTHS = {"light": 0.4, "medium": 0.65, "strong": 0.9}
WM_PLACES = {"tl": (0, 0), "t": (0.5, 0), "tr": (1, 0),
             "l": (0, 0.5), "c": (0.5, 0.5), "r": (1, 0.5),
             "bl": (0, 1), "b": (0.5, 1), "br": (1, 1)}


def picture_settings(user):
    """A user's picture settings: their database entry (or None) with the defaults filled in."""
    user = user or {}
    photo = user.get("file_id")
    return {
        "photo": photo,
        "mine": bool(photo) and user.get("picture", "mine") == "mine",  # the user's photo for every file?
        "wm": bool(user.get("wm") and user.get("wm_text")),
        "wm_text": user.get("wm_text") or "",
        "wm_place": user.get("wm_place", "b"),
        "wm_size": user.get("wm_size", "M"),
        "wm_color": user.get("wm_color", "white"),
        "wm_strength": user.get("wm_strength", "strong"),
        "wm_bar": bool(user.get("wm_bar")),
        "wm_cover": user.get("wm_cover", True),  # on the cover too, or only on the thumbnail?
    }


async def prepare_pictures(client, media, path, s, folder, own_photo_client=None, poster=None):
    """Returns (thumbnail, cover) for an upload. Both can be None; only videos can be sent with a cover.
    Uses the first picture that works: the poster (a link), the user's photo (if chosen), the video's cover, the file's thumbnail, a frame.
    With s["old"] = False the old cover and thumbnail are never used.
    media: the Telegram file, path: the downloaded one, s: picture_settings(), folder: where the pictures are saved.
    own_photo_client: the bot, when another account reads the file (a file ID only works for the account that got it)."""
    cover, thumbs = getattr(media, "video_cover", None), getattr(media, "thumbs", None)
    sources = {
        "own_photo": (own_photo_client or client, s["photo"]),
        "cover": (client, cover and cover.file_id),
        "thumbnail": (client, thumbs and thumbs[0].file_id),
    }
    for name in (["poster"] if poster else []) + (["own_photo"] if s["mine"] else []) \
            + (["cover", "thumbnail"] if s.get("old", True) else []) + ["frame"]:
        target = os.path.join(folder, f"{name}.jpg")
        try:
            if name == "frame":
                picture = await _grab_frame(path, target)
            elif name == "poster":
                picture = await _fetch(poster, target)
            else:
                account, file_id = sources[name]
                picture = file_id and await account.download_media(file_id, file_name=target)
            if picture:
                pair = await asyncio.to_thread(_make_both, picture, s, folder)
                log.info("Picture for %s: %s", os.path.basename(path), f"the poster {poster}" if name == "poster" else
                         "a screenshot" if name == "frame" else f"its {name}")
                return pair
        except Exception as e:
            log.warning("Could not use the %s: %s", name, e)
    return None, None


async def _fetch(link, target):
    """Download a poster and save it as a JPEG that Telegram takes as a cover."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60), headers={"User-Agent": "Mozilla/5.0"}) as web:
        async with web.get(link, raise_for_status=True) as answer:
            data = await answer.content.read(POSTER_BYTES + 1)
            while len(data) <= POSTER_BYTES and (more := await answer.content.read(POSTER_BYTES)):
                data += more
    if len(data) > POSTER_BYTES:
        raise ValueError("the poster is too large")

    def save():
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.thumbnail((POSTER_SIDE, POSTER_SIDE))
        img.save(target, "JPEG", quality=92)
        return target
    return await asyncio.to_thread(save)


def _make_both(path, s, folder):
    img = Image.open(path).convert("RGB")
    if s["wm"]:
        img = watermark(img, s)
        if s["wm_cover"]:
            path = os.path.join(folder, "marked.jpg")
            img.save(path, "JPEG", quality=92)
    # a small picture is no better as a cover than as a thumbnail
    cover = path if max(img.size) > THUMB_SIDE else None
    return _save_thumbnail(img, os.path.join(folder, "thumb.jpg")), cover


def _save_thumbnail(img, path):
    """Telegram thumbnails: JPEG, longest side <= 320px, under 200KB. Keeps the aspect ratio."""
    img.thumbnail((THUMB_SIDE, THUMB_SIDE))
    quality = 90
    while True:
        img.save(path, "JPEG", quality=quality)
        if os.path.getsize(path) <= THUMB_BYTES or quality <= 40:
            return path
        quality -= 10


async def _grab_frame(video_path, out_path):
    """A frame of the video that is not dark or empty, or None if the file is not a video. The first try is about 15% into it."""
    info = await probe(video_path)
    if not any(stream["type"] == "video" for stream in info["streams"]):
        return None
    best = None
    for part in (0.15, 0.3, 0.45, 0.6) if info["duration"] else (0,):
        seek = max(1, int(info["duration"] * part)) if info["duration"] else 5
        frame = f"{out_path}.{seek}.jpg"
        code, _, _ = await run([
            "ffmpeg", "-y", "-v", "error", "-ss", str(seek), "-i", video_path,
            "-vf", "scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease,thumbnail",
            "-frames:v", "1", "-q:v", "2", frame
        ], timeout=180)
        if code != 0 or not os.path.exists(frame):
            continue
        with Image.open(frame) as img:
            gray = ImageStat.Stat(img.convert("L"))
        good = min(gray.mean[0], gray.stddev[0])  # dark, or one flat color
        if not best or good > best[0]:
            best = good, frame
        if good >= FRAME_GOOD:
            break
    if not best:
        return None
    os.replace(best[1], out_path)
    return out_path


# ------------------------------------------------------------------ watermark

def _free_place(img, width, height, margin):
    """The calmest place for a text of this size, as (across, down) from 0 to 1: away from the title, faces and details.
    Letters and faces are full of edges. The worst spot under the text counts as much as the average, so that it
    does not touch the end of a title. The middle and the top left corner (Telegram's play button and time) cost extra."""
    w, h = img.size
    scale = 240 / w
    edges = img.convert("L").resize((240, max(1, round(h * scale)))).filter(ImageFilter.FIND_EDGES)
    edges = edges.crop((2, 2, edges.width - 2, edges.height - 2)).resize(edges.size)  # its frame is not a real edge
    calm = edges.filter(ImageFilter.BoxBlur(3))
    best = None
    for x in (0, 0.5, 1):
        for step in range(9):
            y = step / 8
            left, top = margin + x * (w - 2 * margin - width), margin + y * (h - 2 * margin - height)
            box = [round(v * scale) for v in (left, top, left + width, top + height)]
            box[2:] = max(box[2], box[0] + 1), max(box[3], box[1] + 1)
            part = calm.crop(box)
            busy = ImageStat.Stat(part).mean[0] + part.getextrema()[1] + 12 * (1 - abs(2 * y - 1)) + 15 * (x == 0 and y < 0.2)
            if best is None or busy < best[0]:
                best = busy, x, y
    return best[1:]


def watermark(img, s):
    """The picture with the user's text (one or more lines) on it. It grows with the picture and always fits its width."""
    w, h = img.size
    size = max(8, round(min(w, h) * WM_SIZES[s["wm_size"]]))
    font = ImageFont.load_default(size)
    too_wide = max(font.getlength(line) for line in s["wm_text"].split("\n")) / (w * 0.92)
    font = ImageFont.load_default(max(1, int(size / max(1, too_wide))))
    color, alpha = WM_COLORS[s["wm_color"]], round(255 * WM_STRENGTHS[s["wm_strength"]])
    outline = (255, 255, 255) if s["wm_color"] == "black" else (0, 0, 0)
    margin = min(w, h) * 0.04
    if s["wm_place"] == "auto":
        box = ImageDraw.Draw(img).multiline_textbbox((0, 0), s["wm_text"], font=font, spacing=font.size * 0.2)
        text_height = box[3]
        x, y = _free_place(img, box[2], text_height, margin)
    else:
        x, y = WM_PLACES[s["wm_place"]]
    across, side = margin + x * (w - 2 * margin), "lmr"[int(x * 2)]
    layer = Image.new("RGBA", img.size)
    draw = ImageDraw.Draw(layer)
    if s["wm_bar"]:  # one bar for each line, as wide as its text; the letters need no outline then
        lines = s["wm_text"].split("\n")
        _, up, _, down = font.getbbox("Ag" + "".join(lines), anchor="ls")  # from the baseline
        space = font.size * 0.08
        row = round(down - up + 2 * space)
        top = round(margin + y * (h - 2 * margin - row * len(lines)))
        for line in lines:
            place = dict(xy=(across, top + space - up), text=line, font=font, anchor=side + "s")
            x0, _, x1, _ = draw.textbbox(**place)
            draw.rectangle((x0 - font.size * 0.18, top, x1 + font.size * 0.18, top + row - 1), fill=(*outline, alpha))
            draw.text(**place, fill=(*color, alpha))
            top += row
    else:
        auto = s["wm_place"] == "auto"
        draw.text(
            (across, margin + y * (h - 2 * margin - (text_height if auto else 0))), s["wm_text"], font=font,
            anchor=side + ("a" if auto else "amd"[int(y * 2)]), align=("left", "center", "right")[int(x * 2)],
            spacing=font.size * 0.2, fill=(*color, alpha),
            stroke_width=max(1, round(font.size * 0.08)), stroke_fill=(*outline, alpha))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def undrawable(text):
    """The characters of a text that the built-in font doesn't have (it has English letters, numbers and signs)."""
    font = ImageFont.load_default(40)
    box = bytes(font.getmask("\uffff"))
    return [c for c in dict.fromkeys(text) if bytes(font.getmask(c)) == box]


def sample_picture(s):
    """A sample cover with the user's watermark, ready to send."""
    img = ImageOps.colorize(Image.linear_gradient("L"), "#1d2b53", "#f2c48d").resize((1280, 720))
    out = io.BytesIO()
    out.name = "preview.jpg"
    watermark(img, s).save(out, "JPEG", quality=92)
    return out
