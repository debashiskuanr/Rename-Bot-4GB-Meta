# helper/pictures.py
"""The thumbnail and the cover of every upload: choose one picture, draw the watermark on it once, make both from it."""
import asyncio
import io
import logging
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps

from helper.media_tools import probe, run

log = logging.getLogger(__name__)

THUMB_SIDE = 320            # Telegram's limits for a thumbnail
THUMB_BYTES = 200 * 1024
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


async def prepare_pictures(client, media, path, s, folder, own_photo_client=None):
    """Returns (thumbnail, cover) for an upload. Both can be None; only videos can be sent with a cover.
    Uses the first picture that works: the user's photo (if chosen), the video's cover, the file's thumbnail, a frame.
    media: the Telegram file, path: the downloaded one, s: picture_settings(), folder: where the pictures are saved.
    own_photo_client: the bot, when another account reads the file (a file ID only works for the account that got it)."""
    cover, thumbs = getattr(media, "video_cover", None), getattr(media, "thumbs", None)
    sources = {
        "own_photo": (own_photo_client or client, s["photo"]),
        "cover": (client, cover and cover.file_id),
        "thumbnail": (client, thumbs and thumbs[0].file_id),
    }
    for name in (["own_photo"] if s["mine"] else []) + ["cover", "thumbnail", "frame"]:
        target = os.path.join(folder, f"{name}.jpg")
        try:
            if name == "frame":
                picture = await _grab_frame(path, target)
            else:
                account, file_id = sources[name]
                picture = file_id and await account.download_media(file_id, file_name=target)
            if picture:
                return await asyncio.to_thread(_make_both, picture, s, folder)
        except Exception as e:
            log.warning("Could not use the %s: %s", name, e)
    return None, None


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
    """A frame from about 15% into the video (skips intros/black frames), or None if the file is not a video."""
    info = await probe(video_path)
    if not any(stream["type"] == "video" for stream in info["streams"]):
        return None
    seek = max(1, int(info["duration"] * 0.15)) if info["duration"] else 5
    code, _, _ = await run([
        "ffmpeg", "-y", "-v", "error", "-ss", str(seek), "-i", video_path,
        "-vf", "scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease,thumbnail",
        "-frames:v", "1", "-q:v", "2", out_path
    ], timeout=180)
    return out_path if code == 0 and os.path.exists(out_path) else None


# ------------------------------------------------------------------ watermark

def watermark(img, s):
    """The picture with the user's text (one or more lines) on it. It grows with the picture and always fits its width."""
    w, h = img.size
    size = max(8, round(min(w, h) * WM_SIZES[s["wm_size"]]))
    font = ImageFont.load_default(size)
    too_wide = max(font.getlength(line) for line in s["wm_text"].split("\n")) / (w * 0.92)
    font = ImageFont.load_default(max(1, int(size / max(1, too_wide))))
    color, alpha = WM_COLORS[s["wm_color"]], round(255 * WM_STRENGTHS[s["wm_strength"]])
    outline = (255, 255, 255) if s["wm_color"] == "black" else (0, 0, 0)
    x, y = WM_PLACES[s["wm_place"]]
    margin = min(w, h) * 0.04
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
        draw.text(
            (across, margin + y * (h - 2 * margin)), s["wm_text"], font=font,
            anchor=side + "amd"[int(y * 2)], align=("left", "center", "right")[int(x * 2)],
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
