# helper/name_cleaner.py
"""Rule-based file name cleaning: strips uploader tags, links and @mentions, normalises separators."""
import os
import re
from urllib.parse import unquote

# Words that mark a bracket group or a chunk as uploader junk, e.g. "[Join @XYZ]", "(TG - MovieHub)".
JUNK_WORDS = r"join|telegram|tg|channel|uploaded|upload|powered|presents|www|https?|t\.me|subscribe"

_TLDS = r"com|in|net|org|me|xyz|io|cc|to|co|link|site|online|club|vip|info|biz|live|pro|fun|top|lol|art|ws"
_STOP = r"[^\s\]\)\}]+"
_URL = re.compile(
    r"(?:https?://" + _STOP + r"|www\.(?!s\d)" + _STOP + r"|t\.me/" + _STOP +
    # A bare link stands alone ("site.org"); inside a dotted name only "site.com" is one, not "HEVC.Org.Hindi"
    r"|(?<![\w.-])(?:[a-z0-9-]+\.){1,2}(?:" + _TLDS + r")(?![\w.])|(?<![^\W_])[a-z0-9-]{4,}\.(?:com|net|xyz)\b)", re.I)
_MENTION = re.compile(r"(?:\b(?:tg|telegram|join)\b[\s:-]*)?@\w+", re.I)
_SITE = re.compile(r"\bwww\.[a-z0-9-]+\.(?:co\.in|[a-z]{2,6})(?=\.)", re.I)
_JUNK_BRACKET = re.compile(r"[\[\(\{][^\]\)\}]*(?:\b(?:" + JUNK_WORDS + r")\b|@)[^\]\)\}]*[\]\)\}]", re.I)
_EMPTY_BRACKET = re.compile(r"[\[\(\{]\s*[-_.\s]*[\]\)\}]")
# Keep dots that are part of audio/codec names ("5.1", "7.1", "H.264"); every other dot is a separator.
_KEEP_DOTS = re.compile(r"(?<![0-9])([0-9])\.([0-9])(?![0-9])|\b([HhXx])\.(26[45])\b")
_DOT_MARK = "\u2024"  # one-dot leader, put back as "." at the end
_GROUP_URL = re.compile(r"-(?=(?:www\.|https?://))", re.I)  # "H.264-www.site.com" -> split before the link
# "%20" and other codes from web addresses. Letters and numbers never have one: "100%Fan" and "JLP2%720p" stay
_CODES = re.compile(r"(?:%(?:0a|2[\da-f]|3[a-f]|40|5[b-f]|60|7[b-e]|[c-f][\da-f](?:%[89ab][\da-f])+))+", re.I)
KNOWN_EXTS = {
    "mkv", "mp4", "avi", "mov", "m4v", "webm", "ts", "m2ts", "flv", "wmv", "mpg", "mpeg", "vob", "3gp",
    "mp3", "m4a", "aac", "flac", "wav", "ogg", "opus", "ac3", "eac3", "dts", "mka",
    "srt", "ass", "ssa", "sub", "vtt", "zip", "rar", "7z", "pdf", "epub", "apk", "iso", "exe", "txt",
}
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SPACES = re.compile(r"\s{2,}")
_EDGE = re.compile(r"^[\s\-_.]+|[\s\-_.]+$")
_DUP_SEP = re.compile(r"(?:\s*-\s*){2,}")

MAX_NAME_LEN = 200


def split_ext(file_name):
    base, ext = os.path.splitext(file_name or "")
    # Treat only short alphanumeric suffixes as extensions ("Movie.2024" has no extension).
    e = (ext or "")[1:]
    if not e or not (e.lower() in KNOWN_EXTS or (e.islower() and e.isalnum() and 2 <= len(e) <= 4 and not e.isdigit())):
        return file_name or "", ""
    return base, ext.lower()


def decode(text):
    """"The%20Matrix%202003" -> "The Matrix 2003". A code that was cut off at the end goes."""
    new = _CODES.sub(lambda m: unquote(m[0], errors="ignore"), text)
    return text if new == text else re.sub(r"(?:%[c-f][\da-f])?(?:%[\da-f]?)?$", "", new, flags=re.I)


def safe_name(text):
    """A typed or sender-given name as one plain file name: no folders, no line breaks."""
    return re.sub(r"[/\\\x00-\x1f]", " ", text).strip()


def literal(text):
    """Text that Telegram shows exactly as it is: "__", "**", "[" and so on would be formatting. Not for HTML pages."""
    return re.sub(r"\*\*|__|--|~~|\|\||[`<>\[]", lambda m: "".join(f"&#{ord(c)};" for c in m[0]), str(text))


def has_ad(text):
    """True when a text names a website, Telegram or an @channel."""
    return bool(_URL.search(text) or _MENTION.search(text) or re.search(r"\btelegram\b", text, re.I))


def clean_name(file_name):
    """'[Join @XYZ] The.Movie.2024.1080p.WEB-DL.www.site.com.mkv' -> ('The Movie 2024 1080p WEB-DL', '.mkv')."""
    base, ext = split_ext(file_name)
    text = decode(base)
    if " " not in text:  # "@Other_Leo_2023", "www.site.com.Leo.2023": without spaces the @name or the link would never end
        text = _SITE.sub(r"\g<0> ", text.replace("_", " "))
    text = _GROUP_URL.sub(" ", text)
    text = _URL.sub(" ", text)
    text = _JUNK_BRACKET.sub(" ", text)
    text = _MENTION.sub(" ", text)
    # Protect "5.1" / "H.264", turn every other dot and underscore into a space, then restore.
    text = _KEEP_DOTS.sub(lambda m: (m.group(1) or m.group(3)) + _DOT_MARK + (m.group(2) or m.group(4)), text)
    text = text.replace("_", " ").replace(".", " ").replace(_DOT_MARK, ".")
    text = _EMPTY_BRACKET.sub(" ", text)
    text = _ILLEGAL.sub(" ", text)
    text = _DUP_SEP.sub(" - ", text)
    text = _SPACES.sub(" ", text)
    text = _EDGE.sub("", text)
    return (text or base.strip() or "file"), ext


def render_name(template, original_name, fallback_ext=""):
    """Build the final file name from a template. Placeholders: {name} (cleaned) and {original}. The extension is added automatically."""
    cleaned, ext = clean_name(original_name)
    ext = ext or fallback_ext
    original_base = split_ext(original_name)[0]
    result = (template or "{name}").replace("{name}", cleaned).replace("{original}", original_base)
    result = _ILLEGAL.sub(" ", result)
    result = _SPACES.sub(" ", result).strip()
    # Users may type the extension in the template; don't add it twice.
    if ext and result.lower().endswith(ext):
        result = result[: -len(ext)]
    result = result[: MAX_NAME_LEN - len(ext)].rstrip(" -_.")
    return (result or "file") + ext
