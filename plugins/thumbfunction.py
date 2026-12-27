# plugins\thumbfunction.py
import json
from pyrogram import Client, filters
from helper.database import find, delthumb, addthumb
from helper.menus import STYLE
from plugins.settings import thumbnail_page

@Client.on_message(filters.private & filters.command(['viewthumb']))
async def viewthumb(client, message):
    print(message.chat.id)
    thumb = find(int(message.chat.id))[0]
    if thumb:
        await client.send_photo(message.chat.id, photo=f"{thumb}")
    else:
        await message.answer("You Don't Have Any Thumbnail ❌")

@Client.on_message(filters.private & filters.command(['delthumb']))
async def removethumb(client, message):
    delthumb(int(message.chat.id))
    await message.answer("Thumbnail Deleted Successfully 🗑️")

@Client.on_message(filters.private & filters.photo)
async def addthumbs(client, message):
    file_id = str(message.photo.file_id)
    addthumb(message.chat.id, file_id)
    text, buttons = thumbnail_page(message.chat.id)
    await message.answer("Thumbnail Saved Successfully ✅\n\n" + text, reply_markup=buttons, **STYLE)


