# plugins/commands_menu.py
"""Telegram "/" command menus: users see user commands, admins also see admin commands.
/commands (admin) rebuilds both menus; they are also refreshed on every bot start."""
import asyncio
import html

from pyrogram import Client, filters
from pyrogram.types import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat

from config import ADMINS
from helper.database import find_one

USER_COMMANDS = [
    ("start", "Check if the bot is running"),
    ("help", "All commands and how to use them"),
    ("settings", "Your current rename settings"),
    ("myplan", "Your plan and today's usage"),
    ("upgrade", "Plans and prices"),
    ("set_caption", "Set a custom caption"),
    ("see_caption", "Show your caption"),
    ("del_caption", "Delete your caption"),
    ("viewthumb", "Show your thumbnail"),
    ("delthumb", "Delete your thumbnail"),
    ("metadata", "Set or toggle your metadata"),
    ("get_thumb", "Get a file's thumbnail (reply to it)"),
    ("get_cover", "Get a video's cover (reply to it)"),
    ("ping", "Check bot speed"),
    ("donate", "Support the developer"),
]

ADMIN_COMMANDS = [
    ("newpipe", "Create an auto rename pipeline"),
    ("pipes", "Manage pipelines"),
    ("pipeset", "Change a pipeline setting"),
    ("queue", "Auto queue status"),
    ("pause", "Pause the auto queue"),
    ("resume", "Resume the auto queue"),
    ("skip", "Skip the current or a queued file"),
    ("retry", "Retry failed files"),
    ("clearfailed", "Clear failed files"),
    ("backfill", "Queue older posts of a pipeline"),
    ("users", "Total users and stats"),
    ("allids", "All user IDs"),
    ("broadcast", "Broadcast a message (reply to it)"),
    ("warn", "Message a user"),
    ("addpremium", "Upgrade a user's plan"),
    ("ceasepower", "Downgrade a user's limit"),
    ("resetpower", "Reset a user's limit to 2GB"),
    ("generate_session", "Generate a premium session string"),
    ("jsondump", "Raw JSON of a message (reply to it)"),
    ("admin_cmds", "Admin command list"),
    ("commands", "Refresh these command menus"),
    ("restart", "Restart the bot"),
]


def _cmds(items):
    return [BotCommand(c, d) for c, d in items]


async def update_menus(bot):
    """Returns (admins_updated, failed_admin_ids)."""
    await bot.set_bot_commands(_cmds(USER_COMMANDS), scope=BotCommandScopeAllPrivateChats())
    done, failed = 0, []
    for admin_id in ADMINS:
        try:
            await bot.set_bot_commands(_cmds(USER_COMMANDS + ADMIN_COMMANDS), scope=BotCommandScopeChat(admin_id))
            done += 1
        except Exception:
            failed.append(admin_id)  # usually: that admin hasn't started the bot yet
    return done, failed


def _list(items):
    return "\n".join(f"/{c} – {d}" for c, d in items)


@Client.on_message(filters.private & filters.user(ADMINS) & filters.command("commands"))
async def refresh_commands(bot, message):
    done, failed = await update_menus(bot)
    text = f"✅ Command menus updated.\nUsers: {len(USER_COMMANDS)} commands • Admins ({done}): {len(USER_COMMANDS) + len(ADMIN_COMMANDS)} commands"
    if failed:
        text += f"\n⚠️ Not set for {', '.join(map(str, failed))} – they must /start the bot first, then run /commands again."
    await message.reply(text + "\n\nReopen the chat if the menu doesn't change straight away.")


@Client.on_message(filters.private & filters.command("help"))
async def help_cmd(bot, message):
    text = "<b>📖 Commands</b>\n\n" + _list(USER_COMMANDS)
    if message.from_user and message.from_user.id in ADMINS:
        text += "\n\n<b>🔐 Admin</b>\n\n" + _list(ADMIN_COMMANDS)
    text += "\n\n<b>Rename:</b> just send me a file."
    await message.reply(text)


@Client.on_message(filters.private & filters.command("settings"))
async def settings_cmd(bot, message):
    u = await asyncio.to_thread(find_one, message.from_user.id)
    if not u:
        return await message.reply("Send /start first.")
    meta = f"✅ on – <code>{html.escape(u.get('metadata_code') or '')}</code>" if u.get("metadata") else "❌ off"
    cap = f"<code>{html.escape(u['caption'])}</code>" if u.get("caption") else "default (file name)"
    await message.reply(
        "<b>⚙️ Your settings</b>\n\n"
        f"<b>Plan:</b> {html.escape(str(u.get('usertype', 'Free')))}\n"
        f"<b>Thumbnail:</b> {'✅ set (/viewthumb)' if u.get('file_id') else '❌ none – send me a photo'}\n"
        f"<b>Caption:</b> {cap}\n"
        f"<b>Metadata:</b> {meta}\n\n"
        "Change: /set_caption • /metadata • send a photo for a thumbnail")
