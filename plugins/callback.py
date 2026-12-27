# plugins\callback.py
from pyrogram.types import (InlineKeyboardButton, InlineKeyboardMarkup)
from pyrogram import Client , filters
from script import *
from helper.menus import home_rows





@Client.on_callback_query(filters.regex('^about$'))
async def about(bot,update):
    await update.answer("Piracy is Crime...", show_alert=False)
    text = script.ABOUT_TXT.format(bot.me.mention)
    keybord = InlineKeyboardMarkup([  
                    [InlineKeyboardButton("🔙 Back",callback_data = "home")]
                  ])
    await update.message.edit(text = text,reply_markup = keybord)



@Client.on_message(filters.private & filters.command(["donate"]))
async def donatecm(bot,message):
    text = script.DONATE_TXT
    keybord = InlineKeyboardMarkup([
        [InlineKeyboardButton("🦋 Admin",url = "https://t.me/CallAdminRobot"),
        InlineKeyboardButton("✖️ Close",callback_data = "cancel") ]])
    await message.answer(text = text,reply_markup = keybord)    



@Client.on_callback_query(filters.regex('^help$'))
async def help(bot,update):
    await update.answer("Piracy is Crime...", show_alert=False)
    text = script.HELP_TXT.format(update.from_user.mention)
    keybord = InlineKeyboardMarkup([ 
                    [InlineKeyboardButton('⚙️ Settings', callback_data='settings'),
                    InlineKeyboardButton('💳 My Plan', callback_data='myplan')],
                    [InlineKeyboardButton('🏠 Home', callback_data='home'),
                    InlineKeyboardButton('💵 Donate', callback_data='donate')]
                   ])
    await update.message.edit(text = text,reply_markup = keybord)



@Client.on_callback_query(filters.regex('^donate$'))
async def donate(bot,update):
    await update.answer("Piracy is Crime...", show_alert=False)
    text = script.DONATE_TXT
    keybord = InlineKeyboardMarkup([  
                    [InlineKeyboardButton("🔙 Back",callback_data = "help")]
		  ])
    await update.message.edit(text = text,reply_markup = keybord)


@Client.on_callback_query(filters.regex('^home$'))
async def home_callback_handler(bot, query):
    await query.answer("Piracy is Crime...", show_alert=False)
    text = f"""Hello {query.from_user.mention} \n\n➻ This Is An Advanced And Yet Powerful Rename Bot.\n\n➻ Using This Bot You Can Rename And Change Thumbnail Of Your Files.\n\n➻ You Can Also Convert Video To File Aɴᴅ File To Video.\n\n➻ This Bot Also Supports Custom Thumbnail And Custom Caption.\n\n<b>Bot Is Made By @Filmyswap123 </b>"""
    keybord = InlineKeyboardMarkup([  
                    *home_rows(query.from_user.id),
                    [InlineKeyboardButton("📢 Updates", url="https://t.me/Filmyswap_Bots"),
                    InlineKeyboardButton("💬 Support", url="https://t.me/Filmyswap_Support")],
                    [InlineKeyboardButton("🛠️ Help", callback_data='help'),
		            InlineKeyboardButton("❤️‍🩹 About", callback_data='about')],
                    [InlineKeyboardButton("🧑‍💻 Developer 🧑‍💻", url="https://t.me/CallAdminRobot")]
		  ])
    await query.message.edit_text(text=text, reply_markup=keybord)

