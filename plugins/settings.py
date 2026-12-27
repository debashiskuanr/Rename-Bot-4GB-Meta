# plugins/settings.py
"""Settings with buttons: thumbnail, watermark, file name, caption and metadata.
Also passes on the answers to menu questions."""
import asyncio
import re

from pyrogram import Client, StopPropagation, filters

from helper.ask import cancel_ask
from helper.database import addcaption, delcaption, delthumb, find_one, insert, setmeta, setmetacode, setname, setpicture
from helper.menus import STYLE, ask, esc, keyboard, show, waiting
from helper.pictures import (WM_COLORS, WM_MAX_LENGTH, WM_MAX_LINES, WM_PLACES, WM_SIZES, WM_STRENGTHS,
                             picture_settings, sample_picture, undrawable)
from helper.smart_name import CAPTION_FIELDS, DOT_FORMAT, FIELDS, NAME_FORMAT, add_tag, field_list, new_caption, new_name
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
        f"📁 <b>Tag in file names:</b> {esc(user.get('name_tag') or 'off')}\n"
        f"💬 <b>Caption:</b> {'your caption' if user.get('caption') else 'file name'}\n"
        f"🏷 <b>Metadata:</b> {'on' if user.get('metadata') else 'off'}\n\n"
        "Tap a button to change it."
    )
    return text, keyboard(
        [("🖼 Thumbnail & Watermark", "thumbnail"), ("📁 File Name", "filename")],
        [("💬 Caption", "caption"), ("🏷 Metadata", "metadata")],
        [("💳 My Plan", "myplan"), ("🏠 Home", "home")],
    )


def thumbnail_page(user_id):
    s = picture_settings(_user(user_id))
    text = "<b>🖼 Thumbnail</b>\n\n<b>Now:</b> " + ("your photo on every file" if s["mine"] else "each file keeps its own picture")
    text += " + your watermark" if s["wm"] else ""
    text += "\n\nTo change your photo, send me a new one." if s["mine"] else ""
    return text, keyboard(
        [("File's picture", "pic_file"), ("✅ My photo", "pic_mine")] if s["mine"]
        else [("✅ File's picture", "pic_file"), ("My photo", "pic_mine")],
        [("👁 View photo", "thumb_view"), ("🗑 Delete photo", "thumb_delete")] if s["mine"] else [],
        [(f"💧 Watermark: {'on' if s['wm'] else 'off'}", "watermark")],
        [("🔙 Settings", "settings")],
    )


ARROWS = dict(zip(WM_PLACES, ("↖️", "⬆️", "↗️", "⬅️", "⏺", "➡️", "↙️", "⬇️", "↘️")))


def watermark_page(user_id):
    s = picture_settings(_user(user_id))
    if not s["wm_text"]:
        return "<b>💧 Watermark</b>\n\nYour text, drawn on the cover and the thumbnail of each file.", keyboard(
            [("✏️ Set the text", "wm_text")], [("🔙 Thumbnail", "thumbnail")])
    text = f"<b>💧 Watermark</b>\n\n<b>Text:</b>\n<code>{esc(s['wm_text'])}</code>\n\nUse the arrows to choose its place."
    places = [("✅" if place == s["wm_place"] else arrow, f"wm_place:{place}") for place, arrow in ARROWS.items()]
    return text, keyboard(
        [("💧 Watermark: ON ✅", "wm_off") if s["wm"] else ("💧 Watermark: OFF ❌", "wm_on")],
        [("✏️ Change text", "wm_text"), ("👁 Preview", "wm_preview")],
        places[:3], places[3:6], places[6:],
        [(f"Size: {s['wm_size']}", "wm_next:size"), (f"Color: {s['wm_color']}", "wm_next:color")],
        [(f"Opacity: {WM_STRENGTHS[s['wm_strength']]:.0%}", "wm_next:strength"),
         (f"Bar: {'on' if s['wm_bar'] else 'off'}", "wm_next:bar")],
        [(f"Watermark on cover: {'on' if s['wm_cover'] else 'off'}", "wm_next:cover")],
        [("🔙 Thumbnail", "thumbnail")],
    )


def filename_page(user_id):
    user = _user(user_id)
    form, tag = user.get("name_format") or NAME_FORMAT, user.get("name_tag")
    own = form not in (NAME_FORMAT, DOT_FORMAT)
    known = FIELDS if own else {**FIELDS, **dict.fromkeys(("year", "edition", "pack", "video", "dub"), "")}  # a usual file
    example = add_tag(new_name(form, known, ".mkv"), tag)
    text = f"<b>📁 File name</b>\n\n<b>AI rename writes names like this:</b>\n<code>{esc(example)}</code>\n\n"
    if own:
        text += f"<b>Your format:</b>\n<code>{esc(form)}</code>\n\n"
    text += f"<b>Your tag, in front of every new name:</b> {f'<code>{esc(tag)}</code>' if tag else 'off'}"
    tick = lambda on, label: f"✅ {label}" if on else label
    return text, keyboard(
        [(tick(form == NAME_FORMAT, "Spaces"), "name_spaces"), (tick(form == DOT_FORMAT, "Dots"), "name_dots"),
         (tick(own, "My format"), "name_format")],
        [("✏️ Change tag", "name_tag"), ("🗑 Remove tag", "name_untag")] if tag else [("🏷 Add a tag", "name_tag")],
        [("🔙 Settings", "settings")],
    )


def caption_page(user_id):
    caption = _user(user_id).get("caption")
    text = "<b>💬 Caption</b>\n\n" + (
        f"<code>{esc(caption, 1100)}</code>\n\n<b>Example:</b>\n{esc(new_caption(caption, CAPTION_FIELDS), 1100)}" if caption
        else "Not set: I use the file name.")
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


PAGES = {"settings": settings_page, "thumbnail": thumbnail_page, "watermark": watermark_page,
         "filename": filename_page, "caption": caption_page, "metadata": metadata_page}


# ------------------------------------------------------------------ commands and buttons

@Client.on_message(filters.private & filters.command(["settings", "metadata"]))
async def settings_cmd(bot, message):
    text, buttons = PAGES[message.command[0].lower()](message.from_user.id)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.regex("^(settings|thumbnail|watermark|filename|caption|metadata)$"))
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


# ------------------------------------------------------------------ thumbnail and watermark

@Client.on_callback_query(filters.regex("^pic_(mine|file)$"))
async def choose_picture(bot, query):
    user_id, picture = query.from_user.id, query.matches[0].group(1)
    if picture == "mine" and not _user(user_id).get("file_id"):
        await query.answer()  # plugins/thumbfunction.py saves the photo and shows the page again
        return await show(query.message, "<b>🖼 My photo</b>\n\nSend me the photo you want on every file.",
                          keyboard([("✖️ Cancel", "thumbnail")]))
    setpicture(user_id, picture=picture)
    await query.answer("Saved ✅")
    await show(query.message, *thumbnail_page(user_id))


@Client.on_callback_query(filters.regex("^wm_(on|off)$"))
async def switch_watermark(bot, query):
    setpicture(query.from_user.id, wm=query.data == "wm_on")
    await query.answer("Saved ✅")
    await show(query.message, *watermark_page(query.from_user.id))


@Client.on_callback_query(filters.regex(f"^wm_place:({'|'.join(WM_PLACES)})$"))
async def place_watermark(bot, query):
    setpicture(query.from_user.id, wm_place=query.matches[0].group(1))
    await query.answer("Saved ✅")
    await show(query.message, *watermark_page(query.from_user.id))


@Client.on_callback_query(filters.regex("^wm_next:(size|color|strength|bar|cover)$"))
async def next_choice(bot, query):
    """Size, colour, opacity (strength), the bar behind the text, on the cover or not: each press goes to the next choice."""
    user_id, setting = query.from_user.id, "wm_" + query.matches[0].group(1)
    choices = list({"wm_size": WM_SIZES, "wm_color": WM_COLORS, "wm_strength": WM_STRENGTHS,
                    "wm_bar": (False, True), "wm_cover": (False, True)}[setting])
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
                         caption="👁 Your watermark on a sample cover. The thumbnail is a small copy of it." if s["wm_cover"]
                         else "👁 Your watermark on a sample thumbnail. The cover stays without it.",
                         reply_markup=keyboard([("✖️ Close", "cancel")]))


# ------------------------------------------------------------------ file name

@Client.on_callback_query(filters.regex("^name_(spaces|dots|untag)$"))
async def choose_name(bot, query):
    user_id, choice = query.from_user.id, query.matches[0].group(1)
    if choice == "untag":
        setname(user_id, name_tag=None)
    else:
        setname(user_id, name_format=DOT_FORMAT if choice == "dots" else None)
    await query.answer("Saved ✅")
    await show(query.message, *filename_page(user_id))


@Client.on_callback_query(filters.regex("^name_format$"))
async def ask_format(bot, query):
    await query.answer()

    async def save(bot, message):
        form = " ".join(message.text.split())
        unknown = [word for word in re.findall(r"\{(.*?)\}", form) if word not in FIELDS]
        if unknown or "{title}" not in form:
            error = f"I don't know {esc(', '.join(f'{{{word}}}' for word in unknown))}." if unknown else "The format needs {title}."
            return f"❌ {error}", keyboard([("🔁 Try Again", "name_format"), ("🔙 File name", "filename")])
        setname(message.from_user.id, name_format=form)
        text, buttons = filename_page(message.from_user.id)
        return "✅ Saved\n\n" + text, buttons

    await ask(query, "<b>📁 My format</b>\n\nSend me how the AI should write new names. It can use these words:\n\n"
                     f"{field_list(FIELDS)}\n\nWhat is not known for a file is left out, together with its ( ) or [ ] and the text in them. "
                     "The extension is added automatically.\n\n"
                     "<b>Example:</b>\n<code>{title} ({year}) {se} [{quality} {languages}]</code>", save, "filename")


@Client.on_callback_query(filters.regex("^name_tag$"))
async def ask_tag(bot, query):
    await query.answer()

    async def save(bot, message):
        tag = " ".join(re.sub(r'[<>:"/\\|?*]', " ", message.text).split())
        if not tag or len(tag) > 40:
            return ("❌ Send a tag of 1 to 40 characters, without &lt; &gt; : \" / \\ | ? *",
                    keyboard([("🔁 Try Again", "name_tag"), ("🔙 File name", "filename")]))
        setname(message.from_user.id, name_tag=tag)
        text, buttons = filename_page(message.from_user.id)
        return "✅ Saved\n\n" + text, buttons

    await ask(query, "<b>🏷 Tag</b>\n\nSend me the text to put in front of every new file name.\n\n"
                     "<b>Example:</b> <code>[TG @MyChannel]</code>", save, "filename")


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
