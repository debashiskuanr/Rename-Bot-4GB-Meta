# plugins\filedetect.py
import logging
from pyrogram import Client, filters
from pyrogram.enums import MessageMediaType
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ForceReply, ReplyParameters
from helper.database import dateupdate
from helper.menus import sent_file
from helper.name_cleaner import KNOWN_EXTS, literal, safe_name, split_ext




@Client.on_message(filters.private & filters.reply)
async def refunc(client, message):
    reply_message = message.reply_to_message
    if not (message.text and reply_message and isinstance(reply_message.reply_markup, ForceReply)):
        message.continue_propagation()  # not a new file name: a command or a file sent as a reply
    else:
        new_name = safe_name(message.text)
        await message.delete() 
        file = await sent_file(client, reply_message)
        await reply_message.delete()
        if not file:
            return
        media = getattr(file, file.media.value)
        if "." in (media.file_name or ""):
            extn = media.file_name.rsplit('.', 1)[-1]
        else:
            extn = "mkv"
        # "Mr. Robot S01E01" and "Movie.2024.x265" have a dot but no extension
        if not new_name.lower().endswith("." + extn.lower()) and split_ext(new_name)[1][1:] not in KNOWN_EXTS:
            new_name = new_name + "." + extn

        button = []

        if file.media in [MessageMediaType.VIDEO, MessageMediaType.DOCUMENT]:
            button.append(
                [
                    InlineKeyboardButton("📁 𝗗𝗼𝗰𝘂𝗺𝗲𝗻𝘁",callback_data = "upload_document"),
                    InlineKeyboardButton("🎥 𝗩𝗶𝗱𝗲𝗼", callback_data = "upload_video")
                ]
            )
        elif file.media == MessageMediaType.AUDIO:
            button.append(
                [
                    InlineKeyboardButton("📁 𝗗𝗼𝗰𝘂𝗺𝗲𝗻𝘁",callback_data = "upload_document"),
                    InlineKeyboardButton("🎵 𝗔𝘂𝗱𝗶𝗼", callback_data = "upload_audio")
                ]
            )
        button.extend([
            [
                InlineKeyboardButton("✖️ 𝗖𝗮𝗻𝗰𝗲𝗹", callback_data="cancel")
            ]
        ])


        await message.answer(
            text=f"**Select The Output File Type**\n\n**File Name :-** `{literal(new_name)}`",
            reply_parameters=ReplyParameters(message_id=file.id),
            reply_markup=InlineKeyboardMarkup(button)
        )


@Client.on_callback_query(filters.regex("^airename$"))
async def ai_rename(bot, update):
    await update.answer("Piracy is Crime...", show_alert=False)
    print("🤖 AI Renamer Triggered")
    message = update.message
    file = await sent_file(bot, message)
    if not file:
        return
    media = getattr(file, file.media.value)

    # Create a placeholder name tag for AI
    ai_tag = "File Name will Set by :- AI_Renamer"

    button = []
    if file.media in [MessageMediaType.VIDEO, MessageMediaType.DOCUMENT]:
        button.append(
            [
                InlineKeyboardButton("📁 𝗗𝗼𝗰𝘂𝗺𝗲𝗻𝘁", callback_data="upload_document"),
                InlineKeyboardButton("🎥 𝗩𝗶𝗱𝗲𝗼", callback_data="upload_video")
            ]
        )
    elif file.media == MessageMediaType.AUDIO:
        button.append(
            [
                InlineKeyboardButton("📁 𝗗𝗼𝗰𝘂𝗺𝗲𝗻𝘁", callback_data="upload_document"),
                InlineKeyboardButton("🎵 𝗔𝘂𝗱𝗶𝗼", callback_data="upload_audio")
            ]
        )

    button.extend([
        [
            InlineKeyboardButton("✖️ 𝗖𝗮𝗻𝗰𝗲𝗹", callback_data="cancel")
        ]
    ])

    try:
        await message.delete()
        await message.answer(
            text=f"**Select The Output File Type**\n\n**{ai_tag}**",
            reply_parameters=ReplyParameters(message_id=file.id),
            reply_markup=InlineKeyboardMarkup(button)
        )
        dateupdate(message.chat.id, int(message.date.timestamp()))  # the user must wait before the next file
    except Exception:
        logging.exception("The AI rename page could not be sent")

