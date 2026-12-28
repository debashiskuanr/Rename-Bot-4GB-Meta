# plugins\totalusers.py
import io
from config import *
from pyrogram import Client, filters
from helper.database import botdata, find_one, total_user
from helper.menus import keyboard, show
from helper.progress import humanbytes
from plugins.broadcast import _user_ids

token = BOT_TOKEN
botid = token.split(':')[0]




def stats_text():
    botdata(int(botid))
    data = find_one(int(botid))
    return f"<b>⚡️ Total User :</b> {total_user()}\n\n<b>⚡️ Total Renamed File :</b> {data['total_rename']}\n<b>⚡ Total Size Renamed :</b> {humanbytes(int(data['total_size'])) or '0 B'}"


@Client.on_message(filters.private & filters.user(ADMINS)  & filters.command(["users"]))
async def users(client,message):
    await message.reply(stats_text(), reply_markup=keyboard([("🦋 Close 🦋", "cancel")]))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^users$"))
async def open_stats(client, query):
    await query.answer()
    await show(query.message, stats_text(), keyboard([("🔄 Refresh", "users"), ("🔙 Admin", "admin")]))


@Client.on_message(filters.private & filters.user(ADMINS)  & filters.command(["allids"]))
async def allids(client,message):
    # A file, because a message has room for about 250 IDs only
    file = io.BytesIO("\n".join(map(str, _user_ids(client))).encode() or b"No users yet")
    file.name = "users.txt"
    await message.reply_document(file, caption=stats_text(), reply_markup=keyboard([("🦋 Close 🦋", "cancel")]))

