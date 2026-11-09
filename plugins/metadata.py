# plugins\metadata.py
from pyrogram import Client, filters
from pyrogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions
from helper.ask import ask
from helper.database import *
from script import *



ON = [[InlineKeyboardButton('Metadata On ✅', callback_data='metadata_1')], [
    InlineKeyboardButton('Set Custom Metadata', callback_data='cutom_metadata')]]
OFF = [[InlineKeyboardButton('Metadata Off ❌', callback_data='metadata_0')], [
    InlineKeyboardButton('Set Custom Metadata', callback_data='cutom_metadata')]]


@Client.on_message(filters.private & filters.command('metadata'))
async def handle_metadata(bot: Client, message: Message):

    ms = await message.reply("**Please Wait...**")
    bool_metadata = find(int(message.chat.id))[2]
    user_metadata = find(int(message.chat.id))[3]
    await ms.delete()
    if bool_metadata:
        return await message.reply(f"**Your Current Metadata :-**\n\n➜ `{user_metadata}` ", reply_markup=InlineKeyboardMarkup(ON))
    return await message.reply(f"**Your Current Metadata :-**\n\n➜ `{user_metadata}` ", reply_markup=InlineKeyboardMarkup(OFF))


@Client.on_callback_query(filters.regex('.*?(custom_metadata|metadata).*?'))
async def query_metadata(bot: Client, query: CallbackQuery):
    await update.answer("Piracy is Crime...", show_alert=False)


    data = query.data

    if data.startswith('metadata_'):
        _bool = data.split('_')[1]
        user_metadata = find(int(query.message.chat.id))[3]

        if bool(eval(_bool)):
            setmeta(int(query.message.chat.id), bool_meta=False)
            await query.message.edit(f"**Your Current Metadata :-**\n\n➜ `{user_metadata}` ", reply_markup=InlineKeyboardMarkup(OFF))

        else:
            setmeta(int(query.message.chat.id), bool_meta=True)
            await query.message.edit(f"**Your Current Metadata :-**\n\n➜ `{user_metadata}` ", reply_markup=InlineKeyboardMarkup(ON))

    elif data == 'cutom_metadata':
        await query.message.delete()
        try:
            try:
                metadata = await ask(bot, chat_id=query.from_user.id, text=script.METADATA_TXT, filters=filters.text, timeout=30, link_preview_options=LinkPreviewOptions(is_disabled=True))
            except Exception as e:
                await query.message.answer(f"⚠️ Error !! - {e}\n\n**Request Timed Out.**\n\nRestart By Using /metadata")
                return
            print(metadata.text)
            ms = await metadata.reply("**Please Wait...**")
            setmetacode(int(query.message.chat.id), metadata_code=metadata.text)
            await ms.edit("**Your Metadata Code Set Successfully ✅**")
        except Exception as e:
            print(e)
