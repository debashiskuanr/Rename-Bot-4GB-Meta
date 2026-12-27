# helper/media_scanner.py
from helper.ffmpeg import stream_link
from helper.media_tools import lang_name, probe

UNREADABLE = "❌ I couldn't read this file. Is it a video or a song?"


async def extract_media_info(message):
    """The audio and subtitle tracks of a file on Telegram, as text for the user."""
    streams = (await probe(stream_link(message)))["streams"]
    if not streams:
        return UNREADABLE

    def tracks(kind):
        names = [(lang_name(s["language"]) or "Unknown") + (f" ({s['title']})" if s["title"] else "")
                 for s in streams if s["type"] == kind]
        return f"({len(names)}):** {', '.join(names) or 'None'}"

    return (f"🎬 **Media Scan Results**\n\n"
            f"⭐ **Audio Tracks {tracks('audio')}\n"
            f"✏️ **Subtitle Tracks {tracks('subtitle')}\n\n")
