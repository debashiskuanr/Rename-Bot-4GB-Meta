from pyrogram import Client, filters, raw, types
from pyrogram.enums import ButtonStyle, ParseMode
from pyrogram.file_id import FileId, FileUniqueType, b64_encode, rle_encode
import os, json, math, struct
from datetime import datetime
from enum import Enum
from html import escape


# -------------------- CALLBACK -------------------- #
@Client.on_callback_query(filters.regex("^getthumb$"))
async def get_thumb_callback(client, update):
    await update.answer("Piracy is Crime...", show_alert=False)
    await download_thumb(client, update.message)

@Client.on_callback_query(filters.regex("^getcover$"))
async def get_cover_callback(client, update):
    await update.answer("Piracy is Crime...", show_alert=False)
    await download_cover(client, update.message)

@Client.on_callback_query(filters.regex("^jsondump$"))
async def jsondump_callback(client, update):
    await update.answer("Piracy is Crime...", show_alert=False)
    await jsondump(client, update.message)


# -------------------- COMMAND -------------------- #
@Client.on_message(filters.private & filters.command("get_thumb"))
async def get_thumb_command(client, message):
    await download_thumb(client, message)


@Client.on_message(filters.private & filters.command("get_cover"))
async def get_cover_command(client, message):
    await download_cover(client, message)

@Client.on_message(filters.command("jsondump"))
async def get_json_command(client, message):
    await jsondump(client, message)



# ------------------- GET THUMB FUNCTION LOGIC ------------------- #
async def download_thumb(client, message):
    try:
        replied = message.reply_to_message
        if not replied or not replied.media:
            return await message.answer("⚠️ Please reply to a media file first.")

        ms = await message.answer("⏳ Downloading thumbnail...")

        thumb_path = None
        if replied.photo:
            thumb_path = await client.download_media(replied.photo.file_id, file_name="thumb.jpg")
        elif replied.video and replied.video.thumbs:
            thumb_path = await client.download_media(replied.video.thumbs[0].file_id, file_name="thumb.jpg")
        elif replied.document and replied.document.thumbs:
            thumb_path = await client.download_media(replied.document.thumbs[0].file_id, file_name="thumb.jpg")

        if thumb_path:
            await ms.edit("📤 Uploading thumbnail...")
            await message.answer_photo(thumb_path, caption="🖼 Here is the thumbnail")
            os.remove(thumb_path)
            await ms.delete()
        else:
            await ms.edit("⚠️ No thumbnail available for this media.")
    except Exception as e:
        await message.answer(f"⚠️ Error: {e}")


# ------------------- GET COVER FUNCTION LOGIC ------------------- #
async def download_cover(client, message):
    try:
        print("This is in Download cover , Message object :: \n",message)
        replied = message.reply_to_message
        if not replied or not replied.media:
            return await message.answer("⚠️ Please reply to a media file first.")

        ms = await message.answer("⏳ Downloading Cover...")

        cover_path = None

        if replied.video and replied.video.video_cover:
            cover_path = await client.download_media(replied.video.video_cover.file_id, file_name="thumb.jpg")
        elif replied.photo:
            await replied.reply(f"This is not a Video File")
            return
        elif replied.document and replied.document:
            await replied.reply(f"This is not a Video File")
            return
        else:
            await message.answer("⚠️ Unknow error ocuured at downloading or detecting the cover.")

        if cover_path:
            await ms.edit("📤 Uploading Cover...")
            await message.answer_photo(cover_path, caption="🖼 Here is the Cover")
            os.remove(cover_path)
            await ms.delete()
        else:
            await ms.edit("⚠️ No cover available for this media.")
    except Exception as e:
        await message.answer(f"⚠️ Error: {e}")


# ------------------- JSON FUNCTION LOGIC ------------------- #
FILES = ("animation", "audio", "document", "sticker", "video", "video_note", "voice")

# Message fields that only Kurigram has (or that are handled separately below)
SKIP = {"id", "photo", *FILES, "raw", "media", "service", "empty", "outgoing", "mentioned", "unread_media",
        "channel_post", "pinned", "legacy", "silent", "scheduled", "from_scheduled", "edit_hidden",
        "video_processing_pending", "views", "forwards", "reactions", "web_page", "topic", "matches", "command",
        "reply_to_message_id", "reply_to_top_message_id", "reply_to_story_id", "reply_to_story_user_id"}

# Kurigram name -> Bot API name
RENAME = {"from_user": "from", "topic_message": "is_topic_message",
          "automatic_forward": "is_automatic_forward", "from_offline": "is_from_offline"}
CHAT_TYPES = {"bot": "private", "forum": "supergroup", "direct": "supergroup"}


def pick(obj, *names):
    """The given fields of an object as Bot API JSON, without the empty ones."""
    result = {}
    for name in names:
        value = getattr(obj, name, None)
        if value is None or value is False or value is ButtonStyle.DEFAULT or (isinstance(value, (str, list)) and not value):
            continue
        result[RENAME.get(name, name)] = math.ceil(value) if name == "duration" else to_bot_api(value)
    return result


def photo_sizes(file_id, sizes):
    """Every size of a photo. Kurigram leaves one size out and gives all of them the same file_unique_id."""
    fid = FileId.decode(file_id)
    result = []
    for size in sizes:
        if isinstance(size, (raw.types.PhotoSize, raw.types.PhotoSizeProgressive)):
            fid.thumbnail_size = size.type
            unique_id = struct.pack("<iqB", FileUniqueType.PHOTO, fid.media_id, ord(size.type) + 5)
            result.append({
                "file_id": fid.encode(),
                "file_unique_id": b64_encode(rle_encode(unique_id)),
                "file_size": size.size if isinstance(size, raw.types.PhotoSize) else max(size.sizes),
                "width": size.w,
                "height": size.h,
            })
    return result


def message_to_bot_api(message):
    data = {"message_id": message.id, **pick(message, "from_user", "sender_chat", "chat", "date", "forward_origin")}

    # The Bot API repeats the forward details in these older fields
    origin = data.get("forward_origin", {})
    for old, new in (("forward_from", "sender_user"), ("forward_from_chat", "chat"), ("forward_from_chat", "sender_chat"),
                     ("forward_from_message_id", "message_id"), ("forward_signature", "author_signature"),
                     ("forward_sender_name", "sender_user_name"), ("forward_date", "date")):
        if new in origin:
            data[old] = origin[new]

    media = getattr(message.raw, "media", None)
    if message.photo:
        data["photo"] = photo_sizes(message.photo.file_id, media.photo.sizes)
    for name in FILES:
        file = getattr(message, name)
        if not file:
            continue
        info = data[name] = pick(file, "duration", "length", "width", "height", "file_name", "mime_type",
                                 "title", "performer", "emoji", "set_name")
        if getattr(file, "video_cover", None):
            info["cover"] = photo_sizes(file.video_cover.file_id, media.video_cover.sizes)
        if getattr(file, "thumbs", None):
            info["thumbnail"] = info["thumb"] = photo_sizes(file.thumbs[0].file_id, media.document.thumbs)[0]
        info.update(pick(file, "file_id", "file_unique_id", "file_size"))

    data.update(pick(message, "caption", "caption_entities"))
    data.update(pick(message, *(k for k in vars(message) if k not in SKIP and not k.startswith("_"))))
    return data


def to_bot_api(obj):
    """Turn a Kurigram object into the JSON that Telegram's Bot API gives for it."""
    if isinstance(obj, list):
        return [to_bot_api(i) for i in obj]
    if isinstance(obj, datetime):
        return int(obj.timestamp())
    if isinstance(obj, Enum):
        return obj.name.lower()
    if isinstance(obj, types.Message):
        return message_to_bot_api(obj)
    if isinstance(obj, types.User):
        return {"id": obj.id, "is_bot": bool(obj.is_bot),
                **pick(obj, "first_name", "last_name", "username", "language_code", "is_premium")}
    if isinstance(obj, types.Chat):
        chat = pick(obj, "id", "title", "first_name", "last_name", "username", "type", "is_forum")
        chat["type"] = CHAT_TYPES.get(chat.get("type"), chat.get("type"))
        return chat
    if hasattr(obj, "__dict__"):
        return pick(obj, *(k for k in vars(obj) if k != "raw" and not k.startswith("_")))
    return obj


async def jsondump(client, message):
    try:
        replied = message.reply_to_message
        if not replied:
            return await message.reply("⚠️ Please reply to a media file.")

        # 🔑 If reply is a bot message with buttons, try to get its "parent" media
        if replied.reply_to_message:
            target = replied.reply_to_message
        else:
            target = replied

        # Convert only the real media message
        json_str = json.dumps(to_bot_api(target), indent=4, ensure_ascii=False, default=str)

        for i in range(0, len(json_str), 4000):
            await message.reply(
                f"<pre>{escape(json_str[i:i+4000])}</pre>",
                parse_mode=ParseMode.HTML
            )

    except Exception as e:
        await message.reply(f"⚠️ Error: {e}")
