# Rename-Bot-4GB-Meta-main\plugins\cb_data.py
import functools
import os
import shutil
from helper.name_cleaner import safe_name, split_ext
from helper.progress import cancel_rename, progress_for_pyrogram, running
from pyrogram import Client, StopTransmission, filters
from pyrogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, ForceReply, CallbackQuery, ReplyParameters)
from hachoir.metadata import extractMetadata
from hachoir.parser import createParser
from helper.database import *
from helper.media_tools import fit_thumbnail
import os, random, time, asyncio, humanize
from PIL import Image
from datetime import timedelta
from helper.ffmpeg import (
    take_screen_shot,
    fix_thumb,
    add_metadata,
    ai_rename_file,
    smart_language_detection,
    probe_media_with_ffprobe
)
from iso639 import languages

from helper.progress import humanbytes
from helper.set import escape_invalid_curly_brackets
from config import *
from helper.media_scanner import extract_media_info



app = Client("VickyBotz", api_id=API_ID, api_hash=API_HASH, session_string=STRING_SESSION)




def _rename_job(handler):
    """Shared by the three upload buttons. Each rename gets its own folder and counts towards the quota.
    On an error or Cancel the quota is given back; the folder is always deleted."""
    @functools.wraps(handler)
    async def run(bot, update):
        await update.answer("Piracy is Crime...", show_alert=False)
        ms = update.message
        key = (ms.chat.id, ms.id)
        if key in running:  # button pressed twice
            return
        new_filename = safe_name(ms.text.split(":-", 1)[1])
        file = ms.reply_to_message.document or ms.reply_to_message.video or ms.reply_to_message.audio
        user_id = update.from_user.id
        workdir = f"downloads/{ms.chat.id}_{ms.id}"
        used_limit(user_id, find_one(user_id)["used_limit"] + file.file_size)
        running[key] = False
        try:
            await handler(bot, update, file, new_filename, workdir)
            if running[key]:
                raise StopTransmission
            await ms.delete()
        except Exception as e:
            used_limit(user_id, max(0, find_one(user_id)["used_limit"] - file.file_size))
            if not running[key]:
                print("Rename failed ::", type(e).__name__, e)
                await ms.edit(str(e))
        finally:
            del running[key]
            shutil.rmtree(workdir, ignore_errors=True)
    return run


async def _fetch(bot, ms, file, new_filename, workdir):
    """Download the file, then apply the AI name and the metadata if wanted. Returns (path to upload, file name)."""
    path = await bot.download_media(
        message=file,
        file_name=f"{workdir}/source/file{split_ext(file.file_name)[1]}",
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Downloading...  ⚡",  ms, time.time())
    )
    if not path:
        raise StopTransmission  # cancelled

    if new_filename == "AI_Renamer":
        new_filename = safe_name(await ai_rename_file(bot, path, file.file_name or "file.mkv"))

    final_path = f"{workdir}/{new_filename}"
    _, _, use_metadata, metadata = find(ms.chat.id)
    if not use_metadata:
        await ms.edit("🚀 Mode Changing...  ⚡")
    elif await add_metadata(path, final_path, metadata, ms):
        return final_path, new_filename
    os.rename(path, final_path)
    return final_path, new_filename


@Client.on_callback_query(filters.regex('^cancel$'))
async def cancel(bot, update):
    cancel_rename(update.message)
    await update.answer("Piracy is Crime...", show_alert=False)
    try:
        await update.message.delete()
        await update.message.reply_to_message.delete()
        await update.message.continue_propagation()
    except:
        await update.message.delete()
        await update.message.continue_propagation()
        return



@Client.on_callback_query(filters.regex('^rename$'))
async def rename(bot, update):
    await update.answer("Piracy is Crime...", show_alert=False)
    print("📌 Manual renamer is called.")
    date = int(update.message.date.timestamp())
    chat_id = update.message.chat.id
    id = update.message.reply_to_message_id
    await update.message.delete()
    await update.message.answer(f"__Please Enter The New Filename...__\n\n**Note :** Extension Not Required",
                                    reply_parameters=ReplyParameters(message_id=id),
                                    reply_markup=ForceReply(True)
                                    )
    dateupdate(chat_id, date)





@Client.on_callback_query(filters.regex("^upload_video$"))
@_rename_job
async def vid(bot, update, file, new_filename, workdir):
    print("📌 This is in Video call back data :: ")
    print("file name :",new_filename)

    ms = await update.message.edit("🚀 Try To Download...  ⚡")
    final_path, new_filename = await _fetch(bot, ms, file, new_filename, workdir)

    user_id = int(update.message.chat.id)
    data = find(user_id)
    try:
        c_caption = data[1]
    except:
        pass
    thumb = data[0]

    duration = 0
    width = file.width if hasattr(file, "width") else 0
    height = file.height if hasattr(file, "height") else 0
    print(width,"x",height)

    metadata = extractMetadata(createParser(final_path))
    if metadata:
        if metadata.has("duration"):
            duration = metadata.get("duration").seconds


    if c_caption:
        vid_list = ["filename", "filesize", "duration"]
        new_tex = escape_invalid_curly_brackets(c_caption, vid_list)
        caption = new_tex.format(filename=new_filename, filesize=humanbytes(
            file.file_size), duration=timedelta(seconds=duration))
    else:
        caption = f"**{new_filename}**"

    ph_path = None
    thumb_path = f"{workdir}/source/thumb.jpg"
    if thumb:
        ph_path = await bot.download_media(thumb, file_name=thumb_path)
        fit_thumbnail(ph_path)
    elif (update.message.reply_to_message.video):
        media = update.message.reply_to_message.video
        if (media.video_cover):
            print("Cover Detected, adding cover Image to the Video.")
            ph_path = await bot.download_media(media.video_cover.file_id, file_name=thumb_path)
        elif media.thumbs:
            print("✅ Adding Thumb Image to the Video.")
            first_thumb = media.thumbs[0]  # pick the first thumbnail
            ph_path = await bot.download_media(first_thumb.file_id, file_name=thumb_path)
        else:
            print("No Cover & Thumb Detected.")

    else:
        try:
            ph_path_ = await take_screen_shot(
                final_path,
                os.path.dirname(os.path.abspath(final_path)),
                max(1, int(duration * 0.15))
            )
            width, height, ph_path = await fix_thumb(ph_path_)
            if ph_path:
                fit_thumbnail(ph_path)
        except Exception as e:
            ph_path = None
            print("Error at screenshot for thumb :: ",e)


    value = 2090000000
    await ms.edit("🚀 Try To Upload...  ⚡")
    big = file.file_size > value  # too big for a bot: the premium account uploads it to the log channel first
    sent = await (app if big else bot).send_video(
        LOG_CHANNEL if big else update.from_user.id,
        video=final_path,
        file_name=new_filename,
        thumb=ph_path,
        duration=duration,
        width=width,
        height=height,
        caption=caption,
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Uploading...  ⚡",  ms, time.time())
    )
    if big and sent:
        await asyncio.sleep(2)
        await bot.copy_message(update.from_user.id, sent.chat.id, sent.id)


@Client.on_callback_query(filters.regex("^upload_document$"))
@_rename_job
async def doc(bot, update, file, new_filename, workdir):
    ms = await update.message.edit("🚀 Try To Download...  ⚡")
    final_path, new_filename = await _fetch(bot, ms, file, new_filename, workdir)

    user_id = int(update.message.chat.id)
    data = find(user_id)
    try:
        c_caption = data[1]
    except:
        pass
    thumb = data[0]
    if c_caption:
        doc_list = ["filename", "filesize"]
        new_tex = escape_invalid_curly_brackets(c_caption, doc_list)
        caption = new_tex.format(
            filename=new_filename, filesize=humanbytes(file.file_size))
    else:
        caption = f"**{new_filename}**"
    ph_path = None
    if thumb:
        ph_path = await bot.download_media(thumb, file_name=f"{workdir}/source/thumb.jpg")
        fit_thumbnail(ph_path)

    value = 2090000000
    await ms.edit("🚀 Try To Upload...  ⚡")
    big = file.file_size > value  # too big for a bot: the premium account uploads it to the log channel first
    sent = await (app if big else bot).send_document(
        LOG_CHANNEL if big else update.from_user.id,
        document=final_path,
        file_name=new_filename,
        thumb=ph_path,
        caption=caption,
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Uploading...  ⚡",  ms, time.time())
    )
    if big and sent:
        await asyncio.sleep(2)
        await bot.copy_message(update.from_user.id, sent.chat.id, sent.id)



@Client.on_callback_query(filters.regex("^upload_audio$"))
@_rename_job
async def aud(bot, update, file, new_filename, workdir):
    ms = await update.message.edit("🚀 Try To Download...  ⚡")
    final_path, new_filename = await _fetch(bot, ms, file, new_filename, workdir)

    duration = 0
    metadata = extractMetadata(createParser(final_path))
    if metadata and metadata.has("duration"):
        duration = metadata.get('duration').seconds
    user_id = int(update.message.chat.id)
    data = find(user_id)
    c_caption = data[1]
    thumb = data[0]
    if c_caption:
        aud_list = ["filename", "filesize", "duration"]
        new_tex = escape_invalid_curly_brackets(c_caption, aud_list)
        caption = new_tex.format(filename=new_filename, filesize=humanbytes(
            file.file_size), duration=timedelta(seconds=duration))
    else:
        caption = f"**{new_filename}**"

    ph_path = None
    if thumb:
        ph_path = await bot.download_media(thumb, file_name=f"{workdir}/source/thumb.jpg")
        fit_thumbnail(ph_path)

    await ms.edit("🚀 Try To Upload...  ⚡")
    await bot.send_audio(
        update.message.chat.id,
        audio=final_path,
        file_name=new_filename,
        caption=caption,
        thumb=ph_path,
        duration=duration,
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Uploading...  ⚡",  ms, time.time())
    )






@Client.on_callback_query(filters.regex("^ai_detect_language$"))
async def ai_detect_language_handler(bot, update):
    await update.answer("Detecting language, please wait...", show_alert=False)
    message = update.message.reply_to_message
    if not message:
        await update.message.edit("<b>❌ Reply-to message not found.</b>")
        return

    file = message.document or message.video or message.audio
    if not file:
        await update.message.edit("<b>❌ No media found in replied message.</b>")
        return

    # Initial status
    ms = await update.message.answer(
        "<b>🎧 Preparing to download first 10% & detect languages...</b>",
        reply_parameters=ReplyParameters(message_id=message.id)
    )

    overall_start = time.time()

    try:
        lang_results = await smart_language_detection(
            bot,        # client
            message,    # original message with media
            ms=ms
        )
    except Exception as e:
        print(f"❌ detect_language_handler error: {e}")
        await ms.edit("<b>❌ Error while detecting language.</b>")
        return

    if not lang_results:
        await ms.edit("<b>❌ No audio streams or language could be detected.</b>")
        return

    total_elapsed = int(time.time() - overall_start)

    # Build result text
    lines = ["<b>✅ Language detection complete (first 10% of file):</b>", ""]
    for idx, lang in lang_results.items():
        lines.append(f"▫️ <b>Audio Track {idx + 1}:</b> {lang}")

    lines.append(f"\n⏱ <b>Total time:</b> {total_elapsed}s")

    await ms.edit("\n".join(lines))









@Client.on_callback_query(filters.regex("^ffprobe_detect_language$"))
async def ffprobe_detect_language_callback(bot, callback):
    await callback.answer("Piracy is Crime...", show_alert=False)
    message = callback.message.reply_to_message
    probe_data = await probe_media_with_ffprobe(bot, message)

    if not probe_data:
        await message.reply_text("❌ Failed to probe media.")
        return

    streams = probe_data.get("streams", [])

    audio_languages = []
    subtitle_languages = []

    for stream in streams:
        codec_type = stream.get("codec_type")
        tags = stream.get("tags", {})
        lang_code = tags.get("language")

        if not lang_code:
            continue

        # Convert ISO code to full language name
        try:
            lang_name = get_full_language_name(lang_code)
        except:
            lang_name = lang_code.upper()

        if codec_type == "audio":
            audio_languages.append(lang_name)

        elif codec_type == "subtitle":
            subtitle_languages.append(lang_name)

    # Remove duplicates
    audio_languages = list(dict.fromkeys(audio_languages))
    subtitle_languages = list(dict.fromkeys(subtitle_languages))

    # Format output
    text = "🎬 <b>Language Information</b>\n\n"

    if audio_languages:
        text += "🔊 <b>Audio Tracks:</b>\n"
        for i, lang in enumerate(audio_languages, 1):
            text += f"  {i}. {lang}\n"
    else:
        text += "🔊 <b>Audio Tracks:</b> Not found\n"

    text += "\n"

    if subtitle_languages:
        text += "💬 <b>Subtitles:</b>\n"
        for i, lang in enumerate(subtitle_languages, 1):
            text += f"  {i}. {lang}\n"
    else:
        text += "💬 <b>Subtitles:</b> Not found\n"

    await callback.message.reply_text(text)




def get_full_language_name(lang_code):
    if not lang_code:
        return None

    lang_code = lang_code.lower()

    try:
        # Try alpha3 (video files may use the older codes too, e.g. "ger" for "deu")
        if len(lang_code) == 3:
            table = languages.part3 if lang_code in languages.part3 else languages.part2b
            return table[lang_code].name

        # Try alpha2
        if len(lang_code) == 2:
            return languages.get(alpha2=lang_code).name

    except:
        pass

    return lang_code.upper()






@Client.on_callback_query(filters.regex("^detect_language$"))
async def detect_language_callback(bot, update):
    await update.answer("Piracy is Crime...", show_alert=False)
    print("🌐 [Callback] 'detect_language' triggered.")
    
    # Get the original message containing the media
    message = update.message.reply_to_message 
    
    if not message:
        print("❌ [Callback] Error: Original message with media not found.")
        await update.message.reply_text("❌ Could not find the original message with the media file.")
        return

    print("📤 [Callback] Notifying user that scan is starting...")
    # Optional: Send a temporary new message to show progress so the user knows it's working
    temp_msg = await update.message.reply_text("📡 **Starting media scan... Fetching file headers...**")
    
    try:
        print("🔄 [Callback] Calling extract_media_info...")
        
        # Get the result from the helper file
        result_text = await extract_media_info(bot, message)
        
        print("📤 [Callback] Sending final scan result as a new message.")
        # Send the final result as a NEW message
        await update.message.reply_text(result_text)
        
    except Exception as e:
        print(f"❌ [Callback] Unexpected error: {e}")
        await update.message.reply_text(f"❌ An unexpected error occurred: {e}")
        
    finally:
        # Delete the temporary progress message
        await temp_msg.delete()
        # Acknowledge the callback so the button stops loading
        await update.answer()
