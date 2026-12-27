# plugins\broadcast.py
from pyrogram.errors import FloodWait, InputUserDeactivated
import asyncio
from pyrogram import Client, filters
from helper.database import getid, delete
import time
from config import *




@Client.on_message(filters.private & filters.user(ADMINS) & filters.command(["broadcast"]))
async def broadcast(bot, message):
    if (message.reply_to_message):
        ms = await message.answer("Getting All IDs From Database. Please Wait...")
        ids = [i for i in getid() if i != bot.me.id]  # the bot's own entry holds the rename stats
        tot = len(ids)
        success = 0
        failed = 0
        await ms.edit(f"Starting Broadcast... \n\nSending Message To {tot} Users")
        for id in ids:
            try:
                await asyncio.sleep(1)
                try:
                    await message.reply_to_message.copy(id)
                except FloodWait as e:
                    await asyncio.sleep(e.value)
                    await message.reply_to_message.copy(id)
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


