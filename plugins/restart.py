# plugins\restart.py
import os, sys, asyncio
from config import *
from helper.menus import keyboard, show
from pyrogram import filters, Client




@Client.on_message(filters.command("restart") & filters.user(ADMINS))
async def stop_button(bot, message):
    msg = await bot.send_message(text="🔄 Processes Stoped. Bot Is Restarting...", chat_id=message.chat.id)       
    await asyncio.sleep(3)
    await msg.edit("✅️ Bot Is Restarted. Now You Can Use Me")
    os.execl(sys.executable, sys.executable, *sys.argv)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^restart_ask$"))
async def ask_restart(bot, query):
    await query.answer()
    await show(query.message, "<b>🔁 Restart</b>\n\nRestart the bot now? Renames that are running will stop.",
               keyboard([("✅ Restart", "restart_yes"), ("✖️ Cancel", "admin")]))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^restart_yes$"))
async def restart_now(bot, query):
    await query.answer()
    await query.message.delete()  # so that it can't be pressed again after the restart
    await stop_button(bot, query.message)
