# plugins/settings.py
"""Settings with buttons: thumbnail, video cover, caption and metadata. Also passes on the answers to menu questions."""
from pyrogram import Client, StopPropagation, filters

from helper.ask import cancel_ask
from helper.database import (addcaption, delcaption, delthumb, find_one, insert, setcover, setmeta, setmetacode,
                             use_cover)
from helper.menus import STYLE, ask, esc, keyboard, show, waiting
from script import script


# ------------------------------------------------------------------ pages

def _user(user_id):
    user = find_one(user_id)
    if not user:
        insert(user_id)
        user = find_one(user_id)
    return user


def settings_page(user_id):
    user, cover = _user(user_id), use_cover(user_id)
    text = (
        "<b>⚙️ Your settings</b>\n\n"
        f"🖼 <b>Thumbnail:</b> {'your photo' if user.get('file_id') else 'not set'}\n"
        f"🎬 <b>Use video cover:</b> {'on' if cover else 'off'}\n"
        f"💬 <b>Caption:</b> {'your caption' if user.get('caption') else 'file name'}\n"
        f"🏷 <b>Metadata:</b> {'on' if user.get('metadata') else 'off'}\n\n"
        "Tap a button to change it."
    )
    return text, keyboard(
        [("🖼 Thumbnail", "thumbnail"), ("🎬 Use cover: ON ✅", "cover_off") if cover else ("🎬 Use cover: OFF ❌", "cover_on")],
        [("💬 Caption", "caption"), ("🏷 Metadata", "metadata")],
        [("💳 My Plan", "myplan"), ("🏠 Home", "home")],
    )


def thumbnail_page(user_id):
    photo = _user(user_id).get("file_id")
    order = ["the video's cover"] if use_cover(user_id) else []
    order += ["your photo"] if photo else []
    order += ["the file's own thumbnail", "a frame from the video"]
    text = (
        "<b>🖼 Thumbnail</b>\n\n"
        f"<b>Your photo:</b> {'✅ set' if photo else '❌ not set'}\n\n"
        "Send me a photo at any time to set or change it.\n\n"
        "<b>For each upload I use the first one I find:</b>\n" + "\n".join(f"{i}. {o}" for i, o in enumerate(order, 1))
    )
    return text, keyboard(
        [("👁 View", "thumb_view"), ("🗑 Delete", "thumb_delete")] if photo else [],
        [("🔙 Settings", "settings")],
    )


def caption_page(user_id):
    caption = _user(user_id).get("caption")
    text = "<b>💬 Caption</b>\n\n" + (f"<code>{esc(caption)}</code>" if caption else "Not set: I use the file name.")
    return text, keyboard(
        [("✏️ Change", "caption_set"), ("🗑 Delete", "caption_delete")] if caption else [("✏️ Set caption", "caption_set")],
        [("🔙 Settings", "settings")],
    )


def metadata_page(user_id):
    user = _user(user_id)
    on = user.get("metadata")
    text = f"<b>🏷 Metadata</b>\n\nYour text, written into each file:\n➜ <code>{esc(user.get('metadata_code'))}</code>"
    return text, keyboard(
        [("Metadata: ON ✅", "metadata_1") if on else ("Metadata: OFF ❌", "metadata_0")],
        [("✏️ Change text", "cutom_metadata")],
        [("🔙 Settings", "settings")],
    )


PAGES = {"settings": settings_page, "thumbnail": thumbnail_page, "caption": caption_page, "metadata": metadata_page}


# ------------------------------------------------------------------ commands and buttons

@Client.on_message(filters.private & filters.command(["settings", "metadata"]))
async def settings_cmd(bot, message):
    text, buttons = PAGES[message.command[0].lower()](message.from_user.id)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.regex("^(settings|thumbnail|caption|metadata)$"))
async def open_page(bot, query):
    await query.answer()
    await show(query.message, *PAGES[query.data](query.from_user.id))


@Client.on_callback_query(filters.regex("^(cover_on|cover_off|thumb_delete|caption_delete|metadata_[01])$"))
async def change_setting(bot, query):
    user_id, data = query.from_user.id, query.data
    if data.startswith("cover"):
        setcover(user_id, data == "cover_on")
        page = settings_page
    elif data == "thumb_delete":
        delthumb(user_id)
        page = thumbnail_page
    elif data == "caption_delete":
        delcaption(user_id)
        page = caption_page
    else:  # metadata_0 is the button shown while it is off, so it turns it on
        setmeta(user_id, data == "metadata_0")
        page = metadata_page
    await query.answer("Saved ✅")
    await show(query.message, *page(user_id))


@Client.on_callback_query(filters.regex("^thumb_view$"))
async def view_photo(bot, query):
    await query.answer()
    photo = _user(query.from_user.id).get("file_id")
    if photo:
        await bot.send_photo(query.message.chat.id, photo, reply_markup=keyboard([("✖️ Close", "cancel")]))


@Client.on_callback_query(filters.regex("^caption_set$"))
async def ask_caption(bot, query):
    await query.answer()

    async def save(bot, message):
        addcaption(message.from_user.id, message.text)
        text, buttons = caption_page(message.from_user.id)
        return "✅ Saved\n\n" + text, buttons

    await ask(query, script.CAPTION_TXT, save, "caption")


@Client.on_callback_query(filters.regex("^cutom_metadata$"))
async def ask_metadata(bot, query):
    await query.answer()

    async def save(bot, message):
        setmetacode(message.from_user.id, message.text)
        text, buttons = metadata_page(message.from_user.id)
        return "✅ Saved\n\n" + text, buttons

    await ask(query, script.METADATA_TXT, save, "metadata")


# ------------------------------------------------------------------ answers to menu questions

@Client.on_callback_query(group=-1)
async def drop_question(bot, query):
    """Any button press means the user moved on, so their next message is not an answer any more."""
    waiting.pop(query.from_user.id, None)
    cancel_ask(query.from_user.id)


async def _is_answer(_, __, message):
    question = message.from_user and waiting.get(message.from_user.id)
    if not question or message.reply_to_message_id not in (None, question[0]):
        return False
    return not message.text.startswith("/") if message.text else question[2]


@Client.on_message(filters.private & filters.create(_is_answer), group=-1)
async def take_answer(bot, message):
    question_id, save, _ = waiting.pop(message.from_user.id)
    text, buttons = await save(bot, message)
    await bot.delete_messages(message.chat.id, question_id)
    await message.answer(text, reply_markup=buttons, **STYLE)
    raise StopPropagation
