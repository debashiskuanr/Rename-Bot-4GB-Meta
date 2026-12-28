# Rename-Bot-4GB-Meta-main\plugins\cb_data.py
import functools
import html
import logging
import os
import shutil
from helper.name_cleaner import literal, safe_name, split_ext
from helper.progress import Job, cancel_rename, live_status, progress_for_pyrogram, running, step
from pyrogram import Client, StopTransmission, filters
from pyrogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, ForceReply, CallbackQuery, ReplyParameters)
from hachoir.metadata import extractMetadata
from hachoir.parser import createParser
from helper.database import *
from helper.media_tools import probe
from helper.menus import FILE_GONE, check_plan, sent_file
from helper.pictures import picture_settings, prepare_pictures
from helper.smart_name import NAME_FORMAT, add_tag, file_details, new_caption, short_name
import os, random, time, asyncio, humanize
from PIL import Image
from datetime import timedelta
from helper.ffmpeg import (
    add_metadata,
    ai_rename_file,
    smart_language_detection,
    stream_link
)
from iso639 import languages

from helper.progress import humanbytes
from config import *
from helper.media_scanner import UNREADABLE, extract_media_info



app = Client("VickyBotz", api_id=API_ID, api_hash=API_HASH, session_string=STRING_SESSION)




def _rename_job(handler):
    """Shared by the three upload buttons. Each rename gets its own folder and counts towards the quota.
    On an error or Cancel the quota is given back; the folder is always deleted."""
    @functools.wraps(handler)
    async def run(bot, update):
        await update.answer("Piracy is Crime...", show_alert=False)
        await check_plan(bot, update.from_user.id)
        ms = update.message
        key = (ms.chat.id, ms.id)
        if key in running:  # button pressed twice
            return
        new_filename = safe_name(ms.text.split(":-", 1)[1])
        original = ms.reply_to_message
        if not (original and original.media):
            return await ms.answer(FILE_GONE)
        file = original.document or original.video or original.audio
        user_id = update.from_user.id
        new_day(user_id)
        user = find_one(user_id)
        limit, used = user["uploadlimit"], user["used_limit"]
        if used + file.file_size > limit:  # there was room when it was sent, but other files were renamed since
            return await ms.reply_text(
                f"<b>Your Daily Limit Is Reached.</b>\n\n<b>This File :</b> {humanbytes(file.file_size)}\n"
                f"<b>Left Today :</b> {humanbytes(max(0, limit - used)) or '0 B'} Of {humanbytes(limit) or '0 B'}\n\n"
                + ("Press The Button Above Again Tomorrow, Or Upgrade Your Plan." if file.file_size <= limit else "Upgrade Your Plan To Rename This File."),
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💳 Upgrade", callback_data="upgrade")]]))
        workdir = f"downloads/{ms.chat.id}_{ms.id}"
        used_limit(user_id, used + file.file_size)
        job = running[key] = Job()
        try:
            async with live_status(ms, job):
                await handler(bot, update, file, new_filename, workdir)
            if job.cancelled:
                raise StopTransmission
            count_rename(file.file_size)
            await ms.delete()
        except Exception as e:
            used_limit(user_id, max(0, find_one(user_id)["used_limit"] - file.file_size))
            if not job.cancelled:
                logging.exception("Renaming a file of user %s failed (%s)", user_id, file.file_name)
                await ms.edit(str(e))
        finally:
            del running[key]
            shutil.rmtree(workdir, ignore_errors=True)
    return run


async def _fetch(bot, ms, file, new_filename, workdir):
    """Download the file, then apply the AI name, the user's tag and the metadata if wanted. Returns (path to upload, file name)."""
    path = await bot.download_media(
        message=file,
        file_name=f"{workdir}/source/file{split_ext(file.file_name)[1]}",
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Downloading...  ⚡", ms)
    )
    if not path:
        raise StopTransmission  # cancelled

    user = find_one(ms.chat.id)
    if new_filename == "AI_Renamer":
        step(ms, "🤖 AI Is Making The New Name...  ⚡")
        new_filename = await ai_rename_file(path, file.file_name or "", ms.reply_to_message.caption, user.get("name_format") or NAME_FORMAT)
    new_filename = add_tag(new_filename, user.get("name_tag"))

    final_path = f"{workdir}/{new_filename.replace(':', '')}"  # Windows can't save a name with ":"
    _, _, use_metadata, metadata = find(ms.chat.id)
    if use_metadata and await add_metadata(path, final_path, split_ext(new_filename)[0], metadata, ms):
        return final_path, new_filename
    os.rename(path, final_path)
    return final_path, new_filename


def _file_name(user_id, file_name):
    """The name of the uploaded file. Telegram would cut a long one; the caption shows the full name."""
    user = find_one(user_id)
    return short_name(file_name, user.get("name_tag"), user.get("keep_tag"))


async def _caption(ms, file, final_path, file_name):
    """The user's caption with the file's details filled in, or just the file name."""
    user = find_one(ms.chat.id)
    if not user["caption"]:
        return f"**{literal(file_name)}**"
    info = await probe(final_path)
    own_name = file_name.removeprefix(user.get("name_tag") or "")
    return new_caption(user["caption"], {
        **file_details(own_name, file.file_name, ms.reply_to_message.caption, info),
        "filename": file_name, "filesize": humanbytes(file.file_size), "duration": str(timedelta(seconds=info["duration"])) if info["duration"] else "",
    })


async def _pictures(bot, file, final_path, user_id, workdir):
    """The (thumbnail, cover) for an upload, made with the user's settings."""
    return await prepare_pictures(bot, file, final_path, picture_settings(find_one(user_id)), f"{workdir}/source")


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
    if not await sent_file(bot, update.message):
        return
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

    ms = update.message
    final_path, new_filename = await _fetch(bot, ms, file, new_filename, workdir)
    step(ms, "🖼 Preparing The Thumbnail...  ⚡")

    user_id = int(update.message.chat.id)

    duration = 0
    width = file.width if hasattr(file, "width") else 0
    height = file.height if hasattr(file, "height") else 0
    print(width,"x",height)

    metadata = await asyncio.to_thread(lambda: extractMetadata(createParser(final_path)))
    if metadata:
        if metadata.has("duration"):
            duration = metadata.get("duration").seconds


    caption = await _caption(ms, file, final_path, new_filename)

    ph_path, cover_path = await _pictures(bot, file, final_path, user_id, workdir)
    if not width:  # it was sent as a document, so Telegram doesn't know the video's size
        info = await probe(final_path)
        width, height = info["width"], info["height"]

    value = 2090000000
    step(ms, "🚀 Try To Upload...  ⚡")
    big = file.file_size > value  # too big for a bot: the premium account uploads it to the log channel first
    sent = await (app if big else bot).send_video(
        LOG_CHANNEL if big else update.from_user.id,
        video=final_path,
        file_name=_file_name(user_id, new_filename),
        thumb=ph_path,
        video_cover=cover_path,
        duration=duration,
        width=width,
        height=height,
        caption=caption,
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Uploading...  ⚡", ms)
    )
    if big and sent:
        await asyncio.sleep(2)
        # a copied message would lose the cover, so send the uploaded video again by its file ID (the bot's own one)
        uploaded = await bot.get_messages(sent.chat.id, sent.id)
        await bot.send_video(update.from_user.id, uploaded.video.file_id, caption=caption, video_cover=cover_path)


@Client.on_callback_query(filters.regex("^upload_document$"))
@_rename_job
async def doc(bot, update, file, new_filename, workdir):
    ms = update.message
    final_path, new_filename = await _fetch(bot, ms, file, new_filename, workdir)
    step(ms, "🖼 Preparing The Thumbnail...  ⚡")

    user_id = int(update.message.chat.id)
    caption = await _caption(ms, file, final_path, new_filename)
    ph_path, _ = await _pictures(bot, file, final_path, user_id, workdir)

    value = 2090000000
    step(ms, "🚀 Try To Upload...  ⚡")
    big = file.file_size > value  # too big for a bot: the premium account uploads it to the log channel first
    sent = await (app if big else bot).send_document(
        LOG_CHANNEL if big else update.from_user.id,
        document=final_path,
        file_name=_file_name(user_id, new_filename),
        thumb=ph_path,
        caption=caption,
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Uploading...  ⚡", ms)
    )
    if big and sent:
        await asyncio.sleep(2)
        await bot.copy_message(update.from_user.id, sent.chat.id, sent.id)



@Client.on_callback_query(filters.regex("^upload_audio$"))
@_rename_job
async def aud(bot, update, file, new_filename, workdir):
    ms = update.message
    final_path, new_filename = await _fetch(bot, ms, file, new_filename, workdir)
    step(ms, "🖼 Preparing The Thumbnail...  ⚡")

    duration = 0
    metadata = await asyncio.to_thread(lambda: extractMetadata(createParser(final_path)))
    if metadata and metadata.has("duration"):
        duration = metadata.get('duration').seconds
    user_id = int(update.message.chat.id)
    caption = await _caption(ms, file, final_path, new_filename)

    ph_path, _ = await _pictures(bot, file, final_path, user_id, workdir)

    step(ms, "🚀 Try To Upload...  ⚡")
    await bot.send_audio(
        update.message.chat.id,
        audio=final_path,
        file_name=_file_name(user_id, new_filename),
        caption=caption,
        thumb=ph_path,
        duration=duration,
        progress=progress_for_pyrogram,
        progress_args=("🚀 Try To Uploading...  ⚡", ms)
    )






@Client.on_callback_query(filters.regex("^ai_detect_language$"))
async def ai_detect_language_handler(bot, update):
    await update.answer("Detecting language, please wait...", show_alert=False)
    message = await sent_file(bot, update.message)
    if not message:
        return

    file = message.document or message.video or message.audio
    if not file:
        await update.message.edit("<b>❌ No media found in replied message.</b>")
        return

    # Initial status
    ms = await update.message.answer(
        "<b>🎧 Reading The File...</b>",
        reply_parameters=ReplyParameters(message_id=message.id)
    )

    overall_start = time.time()

    try:
        lang_results = await smart_language_detection(message, ms)
    except Exception as e:
        logging.exception("Detecting the language failed")
        await ms.edit(f"<b>❌ Error while detecting language:</b>\n<code>{html.escape(str(e))}</code>")
        return

    if not lang_results:
        await ms.edit("<b>❌ No audio track found in this file.</b>")
        return

    total_elapsed = int(time.time() - overall_start)

    # Build result text
    lines = ["<b>✅ Language detection complete:</b>", ""]
    for idx, heard in enumerate(lang_results):
        lang = f"{heard[0]} ({heard[1]:.1%})" if heard else "No clear speech found"
        lines.append(f"▫️ <b>Audio Track {idx + 1}:</b> {lang}")

    lines.append(f"\n⏱ <b>Total time:</b> {total_elapsed}s")

    await ms.edit("\n".join(lines))









@Client.on_callback_query(filters.regex("^ffprobe_detect_language$"))
async def ffprobe_detect_language_callback(bot, callback):
    await callback.answer("Piracy is Crime...", show_alert=False)
    message = await sent_file(bot, callback.message)
    if not message:
        return
    streams = (await probe(stream_link(message)))["streams"]

    if not streams:
        await message.reply_text(UNREADABLE)
        return

    audio_languages = []
    subtitle_languages = []

    for stream in streams:
        codec_type = stream["type"]
        lang_code = stream["language"]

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
    message = await sent_file(bot, update.message)
    if not message:
        return

    print("📤 [Callback] Notifying user that scan is starting...")
    # Optional: Send a temporary new message to show progress so the user knows it's working
    temp_msg = await update.message.reply_text("📡 **Starting media scan... Fetching file headers...**")
    
    try:
        print("🔄 [Callback] Calling extract_media_info...")
        
        # Get the result from the helper file
        result_text = await extract_media_info(message)
        
        print("📤 [Callback] Sending final scan result as a new message.")
        # Send the final result as a NEW message
        await update.message.reply_text(result_text)
        
    except Exception as e:
        logging.exception("The media scan failed")
        await update.message.reply_text(f"❌ An unexpected error occurred: {e}")
        
    finally:
        # Delete the temporary progress message
        await temp_msg.delete()
        # Acknowledge the callback so the button stops loading
        await update.answer()
