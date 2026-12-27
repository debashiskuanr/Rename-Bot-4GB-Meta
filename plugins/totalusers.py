# plugins\totalusers.py
from config import *
from pyrogram import Client, filters
from pyrogram.types import ( InlineKeyboardButton, InlineKeyboardMarkup)
from helper.database import botdata, find_one, total_user,getid
from helper.menus import keyboard, show
from helper.progress import humanbytes

token = BOT_TOKEN
botid = token.split(':')[0]




def stats_text():
    botdata(int(botid))
    data = find_one(int(botid))
    return f"<b>⚡️ Total User :</b> {total_user()}\n\n<b>⚡️ Total Renamed File :</b> {data['total_rename']}\n<b>⚡ Total Size Renamed :</b> {humanbytes(int(data['total_size']))}"


@Client.on_message(filters.private & filters.user(ADMINS)  & filters.command(["users"]))
async def users(client,message):
    await message.reply(stats_text(), reply_markup=keyboard([("🦋 Close 🦋", "cancel")]))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^users$"))
async def open_stats(client, query):
    await query.answer()
    await show(query.message, stats_text(), keyboard([("🔄 Refresh", "users"), ("🔙 Admin", "admin")]))


@Client.on_message(filters.private & filters.user(ADMINS)  & filters.command(["allids"]))
async def allids(client,message):
    botdata(int(botid))
    data = find_one(int(botid))
    total_rename = data["total_rename"]
    total_size = data["total_size"]
    id = str(getid())
    ids = id.split(',')
    
    await message.reply(f"<b>⚡️ All IDs :</b> {ids}\n\n<b>⚡️ Total User :</b> {total_user()}\n\n<b>⚡️ Total Renamed File :</b> {total_rename}\n<b>⚡ Total Size Renamed :</b> {humanbytes(int(total_size))}", reply_markup= InlineKeyboardMarkup([
        [InlineKeyboardButton("🦋 Close 🦋", callback_data="cancel")]])
        )

