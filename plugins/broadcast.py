# plugins\broadcast.py
from pyrogram.errors import FloodWait, InputUserDeactivated
import asyncio
from pyrogram import Client, filters
from helper.database import getid, delete
from helper.menus import ask, keyboard
import time
from config import *




@Client.on_message(filters.private & filters.user(ADMINS) & filters.command(["broadcast"]))
async def broadcast(bot, message):
    if (message.reply_to_message):
        ms = await message.answer("Getting All IDs From Database. Please Wait...")
        await _send_to_all(bot, message.reply_to_message, ms)


def _user_ids(bot):
    """Only users: the list also has channels (numbers below 0) and the bot's own entry with the rename stats."""
    return [i for i in getid() if i > 0 and i != bot.me.id]


async def _send_to_all(bot, post, ms):
    ids = _user_ids(bot)
    tot = len(ids)
    success = 0
    failed = 0
    await ms.edit(f"Starting Broadcast... \n\nSending Message To {tot} Users")
    for id in ids:
        try:
            await asyncio.sleep(1)
            try:
                await post.copy(id)
            except FloodWait as e:
                await asyncio.sleep(e.value)
                await post.copy(id)
            success += 1
        except InputUserDeactivated:  # deleted account
            failed += 1
            delete({"_id": id})
        except Exception:
            failed += 1
        try:
            await ms.edit(f"Message Sent To {success} Chats. \n\n{failed} Chats Failed On Receiving Message. \n\nTotal - {tot}")
        except FloodWait as e:
            await asyncio.sleep(e.value)
        except Exception:
            pass  # for example, the status message was deleted: the other users still get the post


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^bc_ask$"))
async def ask_broadcast(bot, query):
    await query.answer()

    async def save(bot, message):
        text = f"<b>📢 Broadcast</b>\n\nSend the message above to <b>{len(_user_ids(bot))}</b> users? This can't be undone."
        return text, keyboard([("✅ Send", f"bc_send:{message.id}"), ("✖️ Cancel", "admin")])

    await ask(query, "<b>📢 Broadcast</b>\n\nSend me the message for all users: text, a photo, a video or a file.", save, "admin", files=True)


sent_posts = set()  # so that pressing "Send" twice doesn't send it twice


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^bc_send:(\d+)$"))
async def start_broadcast(bot, query):
    await query.answer()
    post = (query.message.chat.id, int(query.matches[0].group(1)))
    if post in sent_posts:
        return
    sent_posts.add(post)
    await _send_to_all(bot, await bot.get_messages(*post), query.message)
