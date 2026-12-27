# plugins/settings.py
"""Settings with buttons: thumbnail, cover, watermark, caption and metadata.
Also passes on the answers to menu questions."""
import asyncio

from pyrogram import Client, StopPropagation, filters

from helper.ask import cancel_ask
from helper.database import addcaption, delcaption, delthumb, find_one, insert, setmeta, setmetacode, setpicture
from helper.menus import STYLE, ask, esc, keyboard, show, waiting
from helper.pictures import (WM_COLORS, WM_MAX_LENGTH, WM_MAX_LINES, WM_PLACES, WM_SIZES, WM_STRENGTHS,
                             picture_order, picture_settings, sample_picture, undrawable)
from script import script


# ------------------------------------------------------------------ pages

def _user(user_id):
    user = find_one(user_id)
    if not user:
        insert(user_id)
        user = find_one(user_id)
    return user


def settings_page(user_id):
    user = _user(user_id)
    s = picture_settings(user)
    picture = "your photo" if s["mine"] else "the file's own picture"
    text = (
        "<b>⚙️ Your settings</b>\n\n"
        f"🖼 <b>Thumbnail:</b> {picture}\n"
        f"💧 <b>Watermark:</b> {'on' if s['wm'] else 'off'}\n"
        f"💬 <b>Caption:</b> {'your caption' if user.get('caption') else 'file name'}\n"
        f"🏷 <b>Metadata:</b> {'on' if user.get('metadata') else 'off'}\n\n"
        "Tap a button to change it."
    )
    return text, keyboard(
        [("🖼 Thumbnail, Cover & Watermark", "thumbnail")],
        [("💬 Caption", "caption"), ("🏷 Metadata", "metadata")],
        [("💳 My Plan", "myplan"), ("🏠 Home", "home")],
    )


def _switch(name, on, data):
    """An on/off button. Pressing it changes the setting to the other state."""
    return (f"{name}: ON ✅", f"{data}_off") if on else (f"{name}: OFF ❌", f"{data}_on")


PICTURES = {"own_photo": "your photo", "cover": "the video's cover", "thumbnail": "the file's own thumbnail",
            "frame": "a frame from the video"}


def thumbnail_page(user_id):
    s = picture_settings(_user(user_id))
    order = "\n".join(f"{i}. {PICTURES[name]}" for i, name in enumerate(picture_order(s), 1))
    text = (
        "<b>🖼 Thumbnail, Cover &amp; Watermark</b>\n\n"
        f"<b>Your photo:</b> {'✅ set' if s['photo'] else '❌ not set'}. Send me a photo at any time to set or change it.\n"
        f"<b>Watermark:</b> {'on' if s['wm'] else 'off'}\n\n"
        f"<b>For each upload I use the first one I find:</b>\n{order}\n\n"
        + ("Videos get it as the thumbnail and, if it is big enough, as the full-size cover." if s["use_cover"]
           else "Only the small thumbnail is sent, without a cover.")
    )
    return text, keyboard(
        [("✅ My photo for every file" if s["mine"] else "My photo for every file", "pic_mine")],
        [("The file's own picture" if s["mine"] else "✅ The file's own picture", "pic_file")],
        [_switch("🎬 Use covers", s["use_cover"], "cover")],
        [_switch("🎞 Make a cover if missing", s["frame_cover"], "frame")] if s["use_cover"] and not s["mine"] else [],
        [("💧 Watermark", "watermark")],
        [("👁 View my photo", "thumb_view"), ("🗑 Delete my photo", "thumb_delete")] if s["photo"] else [],
        [("🔙 Settings", "settings")],
    )


ARROWS = dict(zip(WM_PLACES, ("↖️", "⬆️", "↗️", "⬅️", "⏺", "➡️", "↙️", "⬇️", "↘️")))


def watermark_page(user_id):
    s = picture_settings(_user(user_id))
    if not s["wm_text"]:
        return "<b>💧 Watermark</b>\n\nYour text, drawn on the cover and the thumbnail of each file.", keyboard(
            [("✏️ Set the text", "wm_text")], [("🔙 Thumbnail", "thumbnail")])
    text = f"<b>💧 Watermark</b>\n\n<b>Text:</b>\n<code>{esc(s['wm_text'])}</code>\n\nUse the arrows to choose its place."
    if s["wm"] and s["mine"] and not s["wm_photo"]:
        text += "\n\n⚠️ You use your own photo for every file, and the watermark is off for it."
    places = [("✅" if place == s["wm_place"] else arrow, f"wm_place:{place}") for place, arrow in ARROWS.items()]
    return text, keyboard(
        [_switch("💧 Watermark", s["wm"], "wm")],
        [("✏️ Change text", "wm_text"), ("👁 Preview", "wm_preview")],
        places[:3], places[3:6], places[6:],
        [(f"Size: {s['wm_size']}", "wm_next:size"), (f"Color: {s['wm_color']}", "wm_next:color")],
        [(f"Opacity: {WM_STRENGTHS[s['wm_strength']]:.0%}", "wm_next:strength")],
        [_switch("🖼 Also on my photo", s["wm_photo"], "wmphoto")],
        [("🔙 Thumbnail", "thumbnail")],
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


PAGES = {"settings": settings_page, "thumbnail": thumbnail_page, "watermark": watermark_page, "caption": caption_page, "metadata": metadata_page}


# ------------------------------------------------------------------ commands and buttons

@Client.on_message(filters.private & filters.command(["settings", "metadata"]))
async def settings_cmd(bot, message):
    text, buttons = PAGES[message.command[0].lower()](message.from_user.id)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.regex("^(settings|thumbnail|watermark|caption|metadata)$"))
async def open_page(bot, query):
    await query.answer()
    await show(query.message, *PAGES[query.data](query.from_user.id))


@Client.on_callback_query(filters.regex("^(thumb_delete|caption_delete|metadata_[01])$"))
async def change_setting(bot, query):
    user_id, data = query.from_user.id, query.data
    if data == "thumb_delete":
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


# ------------------------------------------------------------------ thumbnail, cover and watermark

@Client.on_callback_query(filters.regex("^pic_(mine|file)$"))
async def choose_picture(bot, query):
    user_id, picture = query.from_user.id, query.matches[0].group(1)
    if picture == "mine" and not _user(user_id).get("file_id"):
        return await query.answer("Send me a photo first. Then I use it for every file.", show_alert=True)
    setpicture(user_id, picture=picture)
    await query.answer("Saved ✅")
    await show(query.message, *thumbnail_page(user_id))


SWITCHES = {"cover": ("use_cover", thumbnail_page), "frame": ("frame_cover", thumbnail_page),
            "wm": ("wm", watermark_page), "wmphoto": ("wm_photo", watermark_page)}


@Client.on_callback_query(filters.regex("^(cover|frame|wm|wmphoto)_(on|off)$"))
async def flip_switch(bot, query):
    user_id, (switch, state) = query.from_user.id, query.matches[0].groups()
    setting, page = SWITCHES[switch]
    setpicture(user_id, **{setting: state == "on"})
    await query.answer("Saved ✅")
    await show(query.message, *page(user_id))


@Client.on_callback_query(filters.regex(f"^wm_place:({'|'.join(WM_PLACES)})$"))
async def place_watermark(bot, query):
    setpicture(query.from_user.id, wm_place=query.matches[0].group(1))
    await query.answer("Saved ✅")
    await show(query.message, *watermark_page(query.from_user.id))


@Client.on_callback_query(filters.regex("^wm_next:(size|color|strength)$"))
async def next_choice(bot, query):
    """Size, colour and opacity (strength): each press goes to the next choice."""
    user_id, setting = query.from_user.id, "wm_" + query.matches[0].group(1)
    choices = list({"wm_size": WM_SIZES, "wm_color": WM_COLORS, "wm_strength": WM_STRENGTHS}[setting])
    now = choices.index(picture_settings(_user(user_id))[setting])
    setpicture(user_id, **{setting: choices[(now + 1) % len(choices)]})
    await query.answer("Saved ✅")
    await show(query.message, *watermark_page(user_id))


@Client.on_callback_query(filters.regex("^wm_text$"))
async def ask_watermark(bot, query):
    await query.answer()

    async def save(bot, message):
        lines = [" ".join(line.split()) for line in message.text.splitlines() if line.strip()]
        bad, error, longest = undrawable("".join(lines)), None, max(map(len, lines))
        if len(lines) > WM_MAX_LINES:
            error = f"That is {len(lines)} lines. The limit is {WM_MAX_LINES}."
        elif longest > WM_MAX_LENGTH:
            error = f"One line has {longest} characters. The limit is {WM_MAX_LENGTH}."
        elif bad:
            error = f"I can't draw these: {esc(' '.join(bad))}\n\nPlease use English letters, numbers and signs like @ . - _ |"
        if error:
            return f"❌ {error}", keyboard([("🔁 Try Again", "wm_text"), ("🔙 Watermark", "watermark")])
        setpicture(message.from_user.id, wm_text="\n".join(lines), wm=True)
        page, buttons = watermark_page(message.from_user.id)
        return "✅ Saved\n\n" + page, buttons

    await ask(query, f"<b>💧 Watermark</b>\n\nSend me the text to draw on the pictures: up to {WM_MAX_LINES} lines "
                     f"of {WM_MAX_LENGTH} characters.\n\n<b>Example:</b>\n<code>Telegram : MyChannel\nWebsite : MySite.com</code>",
              save, "watermark")


@Client.on_callback_query(filters.regex("^wm_preview$"))
async def preview_watermark(bot, query):
    s = picture_settings(_user(query.from_user.id))
    if not s["wm_text"]:
        return await query.answer("Set the text first.", show_alert=True)
    await query.answer()
    await bot.send_photo(query.message.chat.id, await asyncio.to_thread(sample_picture, s),
                         caption="👁 Your watermark on a sample cover. The thumbnail is a small copy of it.",
                         reply_markup=keyboard([("✖️ Close", "cancel")]))


# ------------------------------------------------------------------ caption and metadata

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
