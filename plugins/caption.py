# plugins\caption.py
from pyrogram import Client, filters 
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from helper.database import *





@Client.on_message(filters.private & filters.command('set_caption'))
async def add_caption(client, message):
    if len(message.command) == 1:
       return await message.answer("<b><u>Give Me A Caption To Set</u></b>\n\n<b>Example :</b> <code>/set_caption 📕 Name ➠ : {filename} \n\n🔗 Size ➠ : {filesize} \n\n⏰ Duration ➠ : {duration}</code>")
    caption = message.text.split(None, 1)[1]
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
       await message.answer(f"<b><u>Your Caption:</b></u>\n\n<code>{caption}</code>")
    else:
       await message.answer("You Don't Have Any Custom Caption ❌")
          
