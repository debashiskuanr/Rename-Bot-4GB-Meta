# plugins\caption.py
import re

from pyrogram import Client, filters 
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from helper.database import *
from helper.menus import STYLE, esc, with_format





@Client.on_message(filters.private & filters.command('set_caption'))
async def add_caption(client, message):
    if len(message.command) == 1:
       return await message.answer("<b><u>Give Me A Caption To Set</u></b>\n\n<b>Example :</b> <code>/set_caption 📕 Name ➠ : {filename} \n\n🔗 Size ➠ : {filesize} \n\n⏰ Duration ➠ : {duration}</code>")
    caption = re.sub(r"^((?:<[^<>]*>)*)/[\w@]+\s*", r"\1", with_format(message.text)).strip()  # without the command
    addcaption(int(message.chat.id), caption)
    await message.answer("Your Caption Successfully Added ✅")



@Client.on_message(filters.private & filters.command('del_caption'))
async def delete_caption(client, message): 
    caption = find(int(message.chat.id))[1]
    if not caption:
        await message.answer("You Don't Have Any Custom Caption ❌")
        return
    delcaption(int(message.chat.id))
    await message.answer("Your Caption Successfully Deleted 🗑️")
                                      
                                      
                                       
@Client.on_message(filters.private & filters.command('see_caption'))
async def see_caption(client, message): 
    caption = find(int(message.chat.id))[1]
    if caption:
       caption = caption.replace("&", "&amp;")  # the library decodes it twice
       await message.answer(f"<b><u>Your Caption:</u></b>\n\n<code>{esc(caption, 4000)}</code>", **STYLE)
    else:
       await message.answer("You Don't Have Any Custom Caption ❌")
          
