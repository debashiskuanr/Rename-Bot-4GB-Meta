# plugins\thumbfunction.py
import json
from pyrogram import Client, filters
from helper.database import find, delthumb, addthumb, use_cover
from helper.menus import keyboard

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
    note = "\n\nVideos with their own cover still use that cover. You can turn this off in Settings." if use_cover(message.chat.id) else ""
    await message.answer("Thumbnail Saved Successfully ✅" + note, reply_markup=keyboard([("⚙️ Settings", "settings")]))


