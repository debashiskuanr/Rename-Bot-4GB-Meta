# helper/menus.py
"""Button menus. A page is a (text, keyboard) pair in HTML, shown in place of the page before it."""
import html

from pyrogram.enums import ParseMode
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions

from config import ADMINS
from helper.database import end_plan

STYLE = {"parse_mode": ParseMode.HTML, "link_preview_options": LinkPreviewOptions(is_disabled=True)}

FILE_GONE = "❌ The original file was deleted. Please send it again."
PLAN_ENDED = "<b>Your plan ended on {}. You are on the Free plan now.</b>"

# user ID -> (ID of the question message, function for the answer, accept files too?)
waiting = {}


def esc(text, limit=500):
    """Text from a user, made safe and short enough for a page."""
    text = str(text if text is not None else "")
    return html.escape(text if len(text) <= limit else text[:limit] + "…")


def keyboard(*rows):
    """keyboard([("Text", "callback data"), ...], ...): one list per row. Empty rows are left out."""
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d) for t, d in row] for row in rows if row])


def home_rows(user_id):
    """The rows the start menu adds for this user."""
    return keyboard(
        [("⚙️ Settings", "settings"), ("💳 My Plan", "myplan")],
        [("🔐 Admin Panel", "admin")] if user_id in ADMINS else [],
    ).inline_keyboard


async def show(message, text, buttons):
    """Show a page in place of a menu message. Returns the message that now holds the page."""
    if message.photo:  # the start picture: its caption is too short for some pages
        await message.delete()
        return await message.answer(text, reply_markup=buttons, **STYLE)
    try:
        await message.edit(text, reply_markup=buttons, **STYLE)
    except MessageNotModified:
        pass
    return message


async def sent_file(client, message):
    """The user's file that this menu message belongs to. None if it was deleted, and then the user is told.
    Telegram is asked, because message.reply_to_message can be an old copy of a deleted message."""
    file_id = message.reply_to_message_id
    file = await client.get_messages(message.chat.id, file_id) if file_id else None
    if file and file.media:
        return file
    await message.answer(FILE_GONE)


async def check_plan(client, user_id):
    """Call this before using the user's limits. Tells the user once when the paid plan has ended."""
    ended = end_plan(user_id)
    if ended:
        await client.send_message(user_id, PLAN_ENDED.format(ended), reply_markup=keyboard([("💳 Upgrade", "upgrade")]), **STYLE)


async def ask(query, question, save, back, *rows, files=False):
    """Show a question. The user's next text goes to save(bot, message), which returns the page to show then.
    Pressing any button (such as Cancel) drops the question."""
    message = await show(query.message, question, keyboard(*rows, [("✖️ Cancel", back)]))
    waiting[query.from_user.id] = (message.id, save, files)
