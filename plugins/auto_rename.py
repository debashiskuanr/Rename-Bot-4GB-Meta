# plugins/auto_rename.py
"""Auto Rename: the files of a source channel are renamed one by one, into another channel or in the same posts.
All its pages are buttons (Admin Panel -> Auto Rename, or /autorename). The work is done in helper/auto_worker.py.

Queue commands: /queue   /pause /resume   /skip [file]   /retry [file|all]   /clearfailed
"""
import re

from pyrogram import Client, StopPropagation, enums, filters
from pyrogram.errors import RPCError
from pyrogram.types import MessageOriginChannel

from config import ADMINS
from helper import auto_worker
from helper import queue_db as qdb
from helper.database import find_one
from helper.menus import STYLE, ask, esc, keyboard, show
from helper.name_cleaner import render_name
from helper.progress import humanbytes
from helper.smart_name import DOT_FORMAT, NAME_FORMAT, add_tag, clean_tag, example_name, format_error
from script import script

ADMIN_ONLY = filters.private & filters.user(ADMINS)
MEDIA = filters.video | filters.document | filters.audio
SAMPLE_NAME = "[Join @OldChannel] Movie.Name.2024.1080p.WEB-DL.DD+5.1.H.264-www.site.com.mkv"
CAM_WORDS = ["HDCAM", "HDTC", "HDTS", "HQCAM", "CAM", "CAMRip", "HDCamRip", "TC", "Telesync", "Telecine", "PreDVD",
             "PreDVDRip", "DVDScr"]
LEFT_ON_PAGE = 20
ACCOUNTS = {"user": "your premium account (files up to 4 GB)", "bot": "this bot (files up to 2 GB)"}

_new = {}  # user ID -> the Auto Rename job they are setting up


# ------------------------------------------------------------------ listener (bot account)

@Client.on_message(filters.channel & MEDIA, group=-2)
async def bot_channel_post(bot, message):
    """Runs before the manual renamer (group 0). Channels of Auto Rename never get the manual
    "What do you want me to do with this file?" question."""
    await auto_worker.handle_post(message)
    if auto_worker.is_pipeline_chat(message.chat.id):
        raise StopPropagation


# ------------------------------------------------------------------ pages

async def jobs_page(uid):
    pipes = await qdb.list_pipelines(uid)
    text = ("<b>⚡ Auto Rename</b>\n\nI rename every file of a channel, one by one, into another channel or in the same posts.\n\n"
            + ("Tap one to open it." if pipes else "You have none yet."))
    return text, keyboard(
        *[[(f"{'✅' if p['enabled'] else '⏸'} #{p['pid']} {auto_worker.pipe_title(p)}", f"ar:open:{p['pid']}")] for p in pipes],
        [("➕ New", "ar:new"), ("🔙 Admin", "admin")],
    )


def _files_text(p):
    """The rules of a job in one line."""
    short = lambda words: ", ".join(words[:4]) + (f" +{len(words) - 4}" if len(words) > 4 else "")
    rules = [
        "videos only" if p["videos_only"] else "",
        f"{humanbytes(p['min_size'])} or more" if p["min_size"] else "",
        f"{humanbytes(p['max_size'])} or less" if p["max_size"] else "",
        f"only with {short(p['only_words'])}" if p["only_words"] else "",
        f"not with {short(p['skip_words'])}" if p["skip_words"] else "",
    ]
    return esc(" · ".join(r for r in rules if r) or "all files", 300)


def _original_text(p):
    if p["mode"] == "dest" and not p["delete_source"]:
        return "stays in the source"
    copied = f"copied to {p['backup_title']}, then " if p["backup_id"] else ""
    return esc(copied + ("replaced" if p["mode"] == "replace" else "deleted")) + ("" if copied else " (no backup)")


async def job_page(p):
    names = {"smart": "smart AI names", "clean": "only cleaned", "keep": "not changed"}[p["rename_mode"]]
    tag = auto_worker.owner_tag(p, find_one(p["owner_id"]) or {})
    n = await qdb.counts(pid=p["pid"])
    left = f" · Left alone <b>{n['left']}</b>" if n["left"] else ""
    text = (
        f"<b>⚡ Auto Rename #{p['pid']}</b>  {'✅ On' if p['enabled'] else '⏸ Off'}\n\n"
        f"<b>From:</b> {esc(p['source_title'])}\n"
        f"<b>To:</b> {'♻️ the same posts' if p['mode'] == 'replace' else esc(p['dest_title'])}\n"
        f"<b>Names:</b> {names}{f' · tag <code>{esc(tag)}</code>' if tag else ''}\n"
        f"<b>Files:</b> {_files_text(p)}\n"
        f"<b>Original:</b> {_original_text(p)}\n"
        f"<b>Works with:</b> {ACCOUNTS[p['client']]}\n\n"
        f"Waiting <b>{n['queued'] + n['running']}</b> · Done <b>{n['done']}</b>"
        f"{left} · Failed <b>{n['failed']}</b>"
    )
    pid = p["pid"]
    return text, keyboard(
        [("⏸ Stop", f"ar:do:off:{pid}") if p["enabled"] else ("▶️ Start", f"ar:do:on:{pid}"), ("👀 Preview names", f"ar:see:{pid}")],
        [("📝 Names & caption", f"ar:names:{pid}"), ("🔎 Which files", f"ar:which:{pid}")],
        [("📤 Where & how", f"ar:how:{pid}"), ("⏪ Older posts", f"ar:older:{pid}")],
        [("🗑 Delete", f"ar:del:{pid}"), ("🔙 Back", "ar")],
    )


def _tick(on, label):
    return f"✅ {label}" if on else label


async def names_page(p):
    owner, pid, mode = find_one(p["owner_id"]) or {}, p["pid"], p["rename_mode"]
    tag = auto_worker.owner_tag(p, owner)
    form = p["name_format"] or owner.get("name_format") or NAME_FORMAT
    if mode == "smart":
        example = example_name(form, tag)
        style = {NAME_FORMAT: "Spaces", DOT_FORMAT: "Dots"}.get(form, form)
        what = f"<b>Format:</b> {esc(style, 300)}{'' if p['name_format'] else ' (from your Settings)'}"
    else:
        example = add_tag(render_name(p["rename_template"], SAMPLE_NAME) if mode == "clean" else SAMPLE_NAME, tag)
        what = f"<b>Format:</b> {esc(p['rename_template'], 300)}" if mode == "clean" else "Only the tag is added."
    mine = " (from your Settings)"
    caption = "\n" + esc(p["caption_template"]) if p["caption_template"] else ("yours" if owner.get("caption") else "the file name") + mine
    metadata = esc(p["metadata_text"], 100) if p["metadata_text"] else "only wiped" if p["metadata_text"] == "" else "your text" + mine
    text = (
        f"<b>📝 Names & caption</b> · #{pid}\n\n<b>Example:</b>\n<code>{esc(example)}</code>\n\n{what}\n"
        f"<b>Tag:</b> {esc(tag) if tag else 'none'}{mine if p['name_tag'] is None else ''}\n"
        f"<b>Caption:</b> {caption}\n"
        f"<b>Metadata:</b> {metadata}\n"
        f"<b>Thumbnail and watermark:</b> yours{mine}"
        + ("\n\n🎧 <b>AI listening:</b> " + ("on. It is heavy for a small server." if p["ai_listen"] else
           "off. The AI doesn't listen when no name, caption or track tells the language.") if mode == "smart" else "")
    )
    return text, keyboard(
        [(_tick(mode == "smart", "Smart"), f"ar:do:smart:{pid}"), (_tick(mode == "clean", "Clean"), f"ar:do:clean:{pid}"),
         (_tick(mode == "keep", "Keep"), f"ar:do:keep:{pid}")],
        ([("🔤 Format", f"ar:ask:{'format' if mode == 'smart' else 'template'}:{pid}")] if mode != "keep" else [])
        + [("🏷 Tag", f"ar:ask:tag:{pid}")],
        [("💬 Caption", f"ar:ask:caption:{pid}"), ("🧾 Metadata", f"ar:ask:metadata:{pid}")],
        [(f"🎧 AI listening: {'on' if p['ai_listen'] else 'off'}", f"ar:do:listen:{pid}")] if mode == "smart" else [],
        [("🔙 Back", f"ar:open:{pid}")],
    )


async def which_page(p):
    pid = p["pid"]
    words = lambda key: esc(", ".join(p[key]), 1000) or "none"
    text = (
        f"<b>🔎 Which files</b> · #{pid}\n\n"
        f"<b>Videos only:</b> {'on' if p['videos_only'] else 'off'}\n"
        f"<b>Smallest size:</b> {humanbytes(p['min_size']) or 'no limit'}\n"
        f"<b>Largest size:</b> {humanbytes(p['max_size']) or 'no limit'}\n"
        f"<b>✅ Only with these words:</b> {words('only_words')}\n"
        f"<b>🚫 Never with these words:</b> {words('skip_words')}\n\n"
        "I look for the words in the file name and the caption. Other files are left as they are."
    )
    return text, keyboard(
        [(f"🎬 Videos only: {'on' if p['videos_only'] else 'off'}", f"ar:do:videos:{pid}")],
        [("📉 Smallest size", f"ar:ask:min:{pid}"), ("📈 Largest size", f"ar:ask:max:{pid}")],
        [("✅ Only these words", f"ar:ask:only:{pid}"), ("🚫 Skip these words", f"ar:ask:skip:{pid}")],
        [("🔙 Back", f"ar:open:{pid}")],
    )


async def how_page(p):
    pid, replace = p["pid"], p["mode"] == "replace"
    text = (
        f"<b>📤 Where & how</b> · #{pid}\n\n"
        f"<b>From:</b> {esc(p['source_title'])}\n"
        f"<b>To:</b> {'♻️ the same posts' if replace else esc(p['dest_title'])}\n"
        f"<b>Send as:</b> {'video, audio or file, whatever fits' if p['upload_as'] == 'auto' else p['upload_as']}\n"
        f"<b>Original:</b> {_original_text(p)}\n"
        f"<b>Backup channel:</b> {esc(p['backup_title'] or 'none')}\n\n"
        + ("Telegram can't replace the file of a forwarded post. I leave those alone and send you their links."
           if replace else "The backup is only used when the source posts are deleted.")
    )
    return text, keyboard(
        [(_tick(not replace, "Another channel"), f"ar:ask:dest:{pid}"), (_tick(replace, "Same channel"), f"ar:do:replace:{pid}")],
        [(f"🎞 Send as: {p['upload_as']}", f"ar:do:as:{pid}"), ("💾 Backup", f"ar:ask:backup:{pid}")],
        [] if replace else [(f"🗑 Delete from source: {'on' if p['delete_source'] else 'off'}", f"ar:do:delete:{pid}")],
        [("🔙 Back", f"ar:open:{pid}")],
    )


PAGES = {"open": job_page, "names": names_page, "which": which_page, "how": how_page}


@Client.on_message(ADMIN_ONLY & filters.command("autorename"))
async def open_jobs_cmd(bot, message):
    text, buttons = await jobs_page(message.from_user.id)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^ar$"))
async def open_jobs(bot, query):
    await query.answer()
    await show(query.message, *await jobs_page(query.from_user.id))


async def _own_job(query):
    """The Auto Rename job of a button (its number is the last part), or None (with a note) if it isn't theirs."""
    p = await qdb.get_pipeline(query.data.rsplit(":", 1)[1])
    if query.from_user.id in ADMINS and p and p["owner_id"] == query.from_user.id:
        return p
    await query.answer("Not found. It may be deleted.", show_alert=True)


@Client.on_callback_query(filters.regex(r"^ar:(open|names|which|how):\d+$"))
async def open_page(bot, query):
    p = await _own_job(query)
    if p:
        await query.answer()
        await show(query.message, *await PAGES[query.matches[0].group(1)](p))


# ------------------------------------------------------------------ changing settings

async def _clash(p):
    """Why this job can't run next to the user's other ones, or None."""
    changes = lambda q: q["mode"] == "replace" or q["delete_source"]
    if p["source_id"] in (p["dest_id"], p["backup_id"]):
        return "The source, the destination and the backup must be different channels."
    for q in await qdb.list_pipelines():
        if q["pid"] == p.get("pid"):
            continue
        if q["source_id"] in (p["dest_id"], p["backup_id"]) or p["source_id"] in (q["dest_id"], q["backup_id"]):
            return f"That would feed into Auto Rename #{q['pid']} and rename files again and again."
        if q["source_id"] == p["source_id"] and (changes(p) or changes(q)):
            return (f"Auto Rename #{q['pid']} uses the same source channel. "
                    "Replacing or deleting there works only when one job uses it.")


async def _problem(p):
    """Why a job can't work like this, as text for the user, or None."""
    clash = await _clash(p)
    if clash:
        return f"❌ {clash}"
    missing = await auto_worker.missing_rights(p)
    if missing:
        return f"❌ <b>{ACCOUNTS[p['client']].split(' (')[0].capitalize()} needs:</b>\n" + "\n".join(f"• {esc(m)}" for m in missing)


async def _change(p, page, **new):
    """Save new settings and return the page to show. What the job could not work with is not saved."""
    changed = {**p, **new}
    if any(new.get(key) for key in ("enabled", "mode", "backup_id", "delete_source")):
        problem = await _problem(changed)
        if problem:
            text, buttons = await PAGES[page](p)
            return f"{problem}\n\nNothing was changed.\n\n{text}", buttons
    await qdb.update_pipeline(p["pid"], **new)
    await auto_worker.reload_sources()
    if new.get("enabled"):
        auto_worker.look()
        auto_worker.wake()
    text, buttons = await PAGES[page](changed)
    return ("" if "enabled" in new else "✅ Saved\n\n") + text, buttons


# button -> (the page it is on, the new settings)
SWITCHES = {
    "on": ("open", lambda p: {"enabled": True}),
    "off": ("open", lambda p: {"enabled": False}),
    "smart": ("names", lambda p: {"rename_mode": "smart"}),
    "clean": ("names", lambda p: {"rename_mode": "clean"}),
    "keep": ("names", lambda p: {"rename_mode": "keep"}),
    "listen": ("names", lambda p: {"ai_listen": not p["ai_listen"]}),
    "videos": ("which", lambda p: {"videos_only": not p["videos_only"]}),
    "as": ("how", lambda p: {"upload_as": {"auto": "video", "video": "document", "document": "auto"}[p["upload_as"]]}),
    "replace": ("how", lambda p: {"mode": "replace", "dest_id": None, "dest_title": None, "delete_source": False}),
    "delete": ("how", lambda p: {"delete_source": not p["delete_source"]}),
}


@Client.on_callback_query(filters.regex(rf"^ar:do:({'|'.join(SWITCHES)}):\d+$"))
async def switch(bot, query):
    p = await _own_job(query)
    if not p:
        return
    action = query.matches[0].group(1)
    page, new = SWITCHES[action]
    running = auto_worker.current_job()
    await query.answer("The current file will finish first." if action == "off" and running and running["pid"] == p["pid"] else None)
    await show(query.message, *await _change(p, page, **new(p)))


SAME = ("Same as my Settings", "default")
WORDS_TXT = ("Send me the words, with commas between them.\n\nWhole words only: <code>TC</code> is not found in “Watch”. "
             "Big or small letters don't matter.\n\n<b>Example:</b> <code>HDCAM, HDTC, Season 1</code>")
CHANNEL_TXT = "Forward me a post from the channel, or send its link, @username or ID."
# setting: (the page it is on, question, quick answers as buttons)
QUESTIONS = {
    "format": ("names", script.FORMAT_TXT, [SAME]),
    "template": ("names", "<b>🔤 Format</b>\n\nSend me the format for the cleaned names.\n\n<code>{name}</code> cleaned name\n"
                          "<code>{original}</code> original name\n\nThe extension is added automatically.\n\n"
                          "<b>Example:</b> <code>{name} - @MyChannel</code>", [("Only the cleaned name", "default")]),
    "tag": ("names", script.TAG_TXT, [SAME, ("No tag", "none")]),
    "caption": ("names", script.CAPTION_TXT, [SAME]),
    "metadata": ("names", "<b>🧾 Metadata</b>\n\nSend me the text to write into each file.", [SAME, ("Only wipe the old", "none")]),
    "min": ("which", "<b>📉 Smallest size</b>\n\nSmaller files are left out, for example samples.\n\n<b>Example:</b> <code>50 MB</code>",
            [("No limit", "none")]),
    "max": ("which", "<b>📈 Largest size</b>\n\nLarger files are left out.\n\n<b>Example:</b> <code>1.9 GB</code>", [("No limit", "none")]),
    "only": ("which", f"<b>✅ Only these words</b>\n\nOnly files with at least one of the words are renamed. {WORDS_TXT}",
             [("🎥 CAM/TC list", "cam"), ("No words", "none")]),
    "skip": ("which", f"<b>🚫 Skip these words</b>\n\nFiles with one of the words are left out. {WORDS_TXT}",
             [("🎥 CAM/TC list", "cam"), ("No words", "none")]),
    "dest": ("how", f"<b>📤 Destination channel</b>\n\n{CHANNEL_TXT}", []),
    "backup": ("how", "<b>💾 Backup channel</b>\n\nBefore a file is replaced or deleted, I copy the original post there. "
                      f"This needs no upload.\n\n{CHANNEL_TXT}", [("No backup", "none")]),
}
QUICK = {
    ("format", "default"): {"name_format": None}, ("template", "default"): {"rename_template": "{name}"},
    ("tag", "default"): {"name_tag": None}, ("tag", "none"): {"name_tag": ""},
    ("caption", "default"): {"caption_template": None},
    ("metadata", "default"): {"metadata_text": None}, ("metadata", "none"): {"metadata_text": ""},
    ("min", "none"): {"min_size": 0}, ("max", "none"): {"max_size": 0},
    ("only", "none"): {"only_words": []}, ("only", "cam"): {"only_words": CAM_WORDS},
    ("skip", "none"): {"skip_words": []}, ("skip", "cam"): {"skip_words": CAM_WORDS},
    ("backup", "none"): {"backup_id": None, "backup_title": None},
}


async def _typed(p, key, message):
    """The user's answer as new settings. Raises ValueError with a text for the user when it is no good."""
    text = " ".join((message.text or "").split())
    if key in ("dest", "backup"):
        chat, _ = await _find_channel(message, [p["client"]])
        if key == "backup":
            return {"backup_id": chat.id, "backup_title": chat.title}
        return {"mode": "dest", "dest_id": chat.id, "dest_title": chat.title}
    if key == "format":
        error = format_error(text)
        if error:
            raise ValueError(error)
        return {"name_format": text}
    if key == "template":
        if "{name}" not in text and "{original}" not in text:
            raise ValueError("The format needs {name} or {original}.")
        return {"rename_template": text}
    if key == "tag":
        if not clean_tag(text):
            raise ValueError("Send a tag of 1 to 40 characters, without < > \" / \\ | ? *")
        return {"name_tag": clean_tag(text)}
    if key == "caption":
        return {"caption_template": message.text[:1024]}
    if key == "metadata":
        return {"metadata_text": text}
    if key in ("min", "max"):
        size = re.fullmatch(r"(\d+(?:\.\d+)?) ?([kmg]?)b?", text.lower())
        if not size:
            raise ValueError("Send a size like 50 MB or 1.9 GB.")
        size = int(float(size[1]) * 1024 ** {"k": 1, "": 2, "m": 2, "g": 3}[size[2]])
        smallest, largest = (size, p["max_size"]) if key == "min" else (p["min_size"], size)
        if largest and smallest > largest:
            raise ValueError("The smallest size can't be larger than the largest one.")
        return {f"{key}_size": size}
    words = [w for w in (" ".join(part.split()) for part in re.split(r"[,\n]", message.text)) if re.search(r"[^\W_]", w)]
    if not words:
        raise ValueError("I need at least one word.")
    return {f"{key}_words": list(dict.fromkeys(words))[:50]}


@Client.on_callback_query(filters.regex(rf"^ar:ask:({'|'.join(QUESTIONS)}):\d+$"))
async def ask_setting(bot, query):
    p = await _own_job(query)
    if not p:
        return
    await query.answer()
    key, pid = query.matches[0].group(1), p["pid"]
    page, question, quick = QUESTIONS[key]

    async def save(bot, message):
        job = await qdb.get_pipeline(pid)
        if not job:
            return await jobs_page(message.from_user.id)
        try:
            return await _change(job, page, **await _typed(job, key, message))
        except ValueError as e:
            return f"❌ {esc(e)}", keyboard([("🔁 Try Again", f"ar:ask:{key}:{pid}"), ("🔙 Back", f"ar:{page}:{pid}")])

    await ask(query, question, save, f"ar:{page}:{pid}", [(t, f"ar:set:{key}:{value}:{pid}") for t, value in quick],
              files=key in ("dest", "backup"))


@Client.on_callback_query(filters.regex(r"^ar:set:(\w+):(\w+):\d+$"))
async def quick_setting(bot, query):
    key, value = query.matches[0].groups()
    p = await _own_job(query) if (key, value) in QUICK else None
    if p:
        await query.answer()
        await show(query.message, *await _change(p, QUESTIONS[key][0], **QUICK[key, value]))


# ------------------------------------------------------------------ preview, older posts, delete

@Client.on_callback_query(filters.regex(r"^ar:see:\d+$"))
async def preview_names(bot, query):
    p = await _own_job(query)
    if not p:
        return
    await query.answer("Reading the channel…")
    owner, lines = find_one(p["owner_id"]) or {}, []
    try:
        posts = await auto_worker.next_posts(p)
    except (RPCError, KeyError, ValueError) as e:
        posts, lines = [], [f"❌ I can't read the channel: <code>{esc(e)}</code>"]
    for m in posts:
        old = auto_worker.media_of(m).file_name or "video.mp4"
        reason = auto_worker.why_not(p, m)
        if reason:
            new = f"⏭ left out: {esc(reason)}"
        elif p["mode"] == "replace" and m.forward_origin:
            new = "↩️ forwarded: left alone"
        else:
            new = f"<code>{esc(await auto_worker.file_name_for(p, owner, old, m.caption))}</code>"
        lines.append(f"<a href=\"{m.link}\">{esc(old)}</a>\n→ {new}")
    if not lines:
        lines = ["I don't know a file in this channel yet. I see new files as soon as they are posted; "
                 "for files that are already there, use ⏪ Older posts."]
    await show(query.message, f"<b>👀 Preview</b> · #{p['pid']}\n\n" + "\n\n".join(lines) +
               "\n\nNothing was changed. Details that only the file has, like its audio, are added after the download.",
               keyboard([("🔄 Again", f"ar:see:{p['pid']}"), ("🔙 Back", f"ar:open:{p['pid']}")]))


@Client.on_callback_query(filters.regex(r"^ar:older:\d+$"))
async def ask_older_posts(bot, query):
    p = await _own_job(query)
    if not p:
        return
    await query.answer()

    async def save(bot, message):
        ids = [int(m.group(1)) for m in (re.search(r"(\d+)/?$", part) for part in message.text.split()) if m]
        if len(ids) != 2 or not min(ids):
            result = "❌ I need two post links or numbers: the first and the last post."
        else:
            status = await message.reply("⏳ Reading the source channel…")
            try:
                n = await auto_worker.backfill(p, min(ids), max(ids))
                result = f"✅ {n} file(s) from the posts {min(ids)}–{max(ids)} are waiting now."
            except (RPCError, KeyError, ValueError) as e:
                result = f"❌ I can't read the channel: {esc(e)}"
            await status.delete()
        text, buttons = await job_page(p)
        return f"{result}\n\n{text}", buttons

    await ask(query, "<b>⏪ Older posts</b>\n\nSend me the links (or numbers) of the first and the last post, "
                     "with a space between them.\n\n<b>Example:</b> <code>120 450</code>", save, f"ar:open:{p['pid']}")


@Client.on_callback_query(filters.regex(r"^ar:(del|delok):\d+$"))
async def delete_job(bot, query):
    p = await _own_job(query)
    if not p:
        return
    await query.answer()
    if query.matches[0].group(1) == "del":
        return await show(query.message, f"<b>🗑 Delete Auto Rename #{p['pid']}?</b>\n\n{esc(auto_worker.pipe_title(p))}\n\n"
                                         "The channels and their files stay as they are. Waiting files are not renamed.",
                          keyboard([("✅ Yes, delete", f"ar:delok:{p['pid']}"), ("↩️ Keep it", f"ar:open:{p['pid']}")]))
    await qdb.delete_pipeline(p["pid"])
    await auto_worker.reload_sources()
    await show(query.message, *await jobs_page(query.from_user.id))


# ------------------------------------------------------------------ a new job

def _channel_in(message):
    """(channel ID or username, post number or None) from a forwarded post, a link, a @username or an ID."""
    origin = getattr(message, "forward_origin", None)
    if isinstance(origin, MessageOriginChannel):
        return origin.chat.id, origin.message_id
    text = (message.text or "").strip()
    link = re.fullmatch(r"(?:https?://)?(?:t|telegram)\.me/(?:c/(\d+)|(\w+))(?:/(?:\d+/)?(\d+))?/?(?:\?\S*)?", text)
    if link:
        return int(f"-100{link[1]}") if link[1] else link[2], int(link[3]) if link[3] else None
    if re.fullmatch(r"-?\d+", text):
        return int(text), None
    if re.fullmatch(r"@?[A-Za-z]\w{3,}", text):
        return text.lstrip("@"), None
    raise ValueError("Forward a post from the channel, or send its link, @username or ID.")


async def _find_channel(message, accounts):
    """The channel in a user's answer and the post number in it. Raises ValueError with a text for the user."""
    ref, post = _channel_in(message)
    for account in accounts:
        try:
            chat = await auto_worker.client_for(account).get_chat(ref)
        except (RPCError, KeyError, ValueError):
            continue
        if chat.type != enums.ChatType.CHANNEL:
            raise ValueError("That is not a channel.")
        return chat, post
    raise ValueError("I can't see that channel. Add me there as an admin first, then try again.")


def _accounts():
    return ["user", "bot"] if auto_worker._user else ["bot"]


def _again(error, data):
    return f"❌ {esc(error)}", keyboard([("🔁 Try Again", data), ("✖️ Cancel", "ar")])


OVER = ("This setup is over. Start again.", keyboard([("➕ New", "ar:new"), ("🔙 Back", "ar")]))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^ar:new$"))
async def new_job(bot, query):
    await query.answer()

    async def save(bot, message):
        try:
            chat, post = await _find_channel(message, _accounts())
        except ValueError as e:
            return _again(e, "ar:new")
        _new[message.from_user.id] = {"source_id": chat.id, "source_title": chat.title, "username": chat.username, "seen_id": post}
        return (f"✅ Source: <b>{esc(chat.title)}</b>\n\n<b>Step 2: where should the renamed files go?</b>\n\n"
                "📤 <b>Another channel:</b> the source stays as it is.\n"
                "♻️ <b>Same channel:</b> I replace the file in the same post. The old file is gone then, but you can set a backup channel.",
                keyboard([("📤 Another channel", "ar:new:dest"), ("♻️ Same channel", "ar:new:replace")], [("✖️ Cancel", "ar")]))

    await ask(query, f"<b>➕ New Auto Rename</b>\n\n<b>Step 1: the source channel</b>\n{CHANNEL_TXT}\n\n"
                     "I must be an admin there" + (", or your premium account must be a member." if auto_worker._user else "."),
              save, "ar", files=True)


async def _start_page(uid):
    """Step 4, or what is missing before it. Finds the account that can do the work."""
    draft, problems = _new[uid], []
    for account in _accounts():
        job = {**qdb.PIPELINE_DEFAULTS, **draft, "client": account}
        problem = await _problem(job)
        if not problem:
            draft["client"] = account
            return (f"✅ I have all the rights I need. Works with {ACCOUNTS[account]}.\n\n<b>Last step: where should I start?</b>\n\n"
                    "🆕 <b>Only new files:</b> the files that are posted from now on.\n"
                    "⏪ <b>From a post:</b> that post and everything after it, in order.",
                    keyboard([("🆕 Only new files", "ar:new:now"), ("⏪ From a post", "ar:new:post")], [("✖️ Cancel", "ar")]))
        problems.append(problem)
    return "\n\n<b>or</b>\n\n".join(dict.fromkeys(problems)), keyboard([("🔁 Check again", "ar:new:check"), ("✖️ Cancel", "ar")])


async def _create(uid, last_read):
    draft = _new.pop(uid)
    draft.pop("username")
    p = await qdb.create_pipeline(uid, **draft, last_msg_id=last_read)
    await auto_worker.reload_sources()
    text, buttons = await job_page(p)
    return "✅ <b>Ready.</b> Check the settings and the preview, then press Start.\n\n" + text, buttons


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^ar:new:(dest|replace|check|now|post)$"))
async def new_job_step(bot, query):
    uid, step = query.from_user.id, query.matches[0].group(1)
    draft = _new.get(uid)
    await query.answer()
    if not draft or (step in ("check", "now", "post") and "mode" not in draft):
        return await show(query.message, *OVER)

    async def save_dest(bot, message):
        try:
            chat, _ = await _find_channel(message, _accounts())
        except ValueError as e:
            return _again(e, "ar:new:dest")
        draft.update(mode="dest", dest_id=chat.id, dest_title=chat.title)
        return await _start_page(uid)

    async def save_post(bot, message):
        try:
            ref, post = _channel_in(message)
        except ValueError:
            ref = post = None
        if isinstance(ref, int) and ref > 0:  # just a number
            ref, post = draft["source_id"], ref
        same = ref == draft["source_id"] or str(ref).lower() == (draft["username"] or "").lower()
        if not post or not same:
            return _again("Send me a post of the source channel: forward it, or send its link or number.", "ar:new:post")
        return await _create(uid, post - 1)

    if step == "dest":
        return await ask(query, f"<b>Step 3: the destination channel</b>\n{CHANNEL_TXT}", save_dest, "ar", files=True)
    if step == "post":
        return await ask(query, "<b>Where should I start?</b>\n\nForward me the first post to rename, or send its link or number.",
                         save_post, "ar", files=True)
    if step == "now":
        return await show(query.message, *await _create(uid, await auto_worker.newest_post(draft["client"], draft["source_id"])))
    if step == "replace":
        draft.update(mode="replace", dest_id=None, dest_title=None)
    await show(query.message, *await _start_page(uid))


# ------------------------------------------------------------------ queue control

async def _queue_page(uid):
    c = await qdb.counts(owner_id=uid)
    paused = await qdb.is_paused()
    lines = [
        f"<b>📋 Queue</b> {'⏸ <b>PAUSED</b>' if paused else '▶️ running'}\n",
        f"Queued: <b>{c['queued']}</b> • Running: <b>{c['running']}</b> • Done: <b>{c['done']}</b>",
        f"Failed: <b>{c['failed']}</b> • Skipped: {c['skipped']} • Duplicates: {c['duplicate']} • Left alone: {c['left']}",
    ]
    cur = auto_worker.current_job()
    if cur:
        fresh = await qdb.get_job(cur["jid"]) or cur
        lines.append(f"\n<b>Now:</b> #{fresh['jid']} <code>{esc(fresh.get('file_name'))}</code> "
                     f"({humanbytes(fresh.get('file_size'))})\n{fresh.get('stage') or ''} {fresh.get('progress') or 0}%")
    nxt = await qdb.find_jobs("queued", 5, owner_id=uid)
    if nxt:
        lines.append("\n<b>Next:</b>")
        lines += [f"#{j['jid']} <code>{esc(j.get('file_name'))}</code> ({humanbytes(j.get('file_size'))})" for j in nxt]
    failed = await qdb.find_jobs("failed", 5, newest_first=True, owner_id=uid)
    if failed:
        lines.append("\n<b>Recently failed:</b>")
        lines += [f"#{j['jid']} <code>{esc(j.get('file_name'))}</code>\n   ↳ {esc((j.get('error') or '')[:150])}" for j in failed]
        lines.append("\nOnly one file: /retry &lt;no&gt;")
    return "\n".join(lines), keyboard(
        [("▶️ Resume", "q:resume") if paused else ("⏸ Pause", "q:pause"), ("🔄 Refresh", "q:show")],
        [("⏭ Skip the current file", "q:skip")] if cur else [],
        [("🔁 Retry failed", "q:retry"), ("🧹 Clear failed", "q:clear")] if c["failed"] else [],
        [(f"↩️ Left alone: {c['left']}", "q:left:0")] if c["left"] else [],
        [("⚡ Auto Rename", "ar"), ("🔙 Admin", "admin")],
    )


async def _left_page(uid, page):
    """The forwarded posts that were left alone, newest first."""
    left = (await qdb.counts(owner_id=uid))["left"]
    start = page * LEFT_ON_PAGE
    files = (await qdb.find_jobs("left", start + LEFT_ON_PAGE, newest_first=True, owner_id=uid))[start:]
    text = f"<b>↩️ Left alone: {left}</b>\n\n" + ("\n".join(
        f"• <a href=\"{auto_worker.post_link(j)}\">{esc(j['file_name'] or 'File without a name', 90)}</a>"
        f" · {humanbytes(j['file_size'])} · #{j['pid']}" for j in files) or "Nothing here.")
    if files:
        text += ("\n\nTelegram doesn't allow replacing the file of a forwarded post. To rename one, forward it to the channel "
                 "again with <b>Hide sender's name</b>, then delete the old post.")
    return text, keyboard(
        ([("⬅️ Newer", f"q:left:{page - 1}")] if page else [])
        + ([("Older ➡️", f"q:left:{page + 1}")] if left > start + LEFT_ON_PAGE else []),
        [("🧹 Clear this list", "q:leftclear")] if left else [],
        [("🔙 Queue", "q:show")],
    )


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^q:left(?::(\d+)|clear)$"))
async def left_files(bot, query):
    uid, page = query.from_user.id, query.matches[0].group(1)
    if page is None:
        await query.answer(f"{await qdb.clear('left', uid)} file(s) taken off the list")
        return await show(query.message, *await _queue_page(uid))
    await query.answer()
    await show(query.message, *await _left_page(uid, int(page)))


@Client.on_message(ADMIN_ONLY & filters.command("queue"))
async def queue_status(bot, message):
    text, buttons = await _queue_page(message.from_user.id)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^q:(show|pause|resume|skip|retry|clear)$"))
async def queue_buttons(bot, query):
    uid, action, note = query.from_user.id, query.matches[0].group(1), None
    if action == "pause":
        await qdb.set_paused(True)
        note = "Paused. The current file will finish first." if auto_worker.current_job() else "Paused"
    elif action == "resume":
        await qdb.set_paused(False)
        auto_worker.wake()
        note = "Resumed"
    elif action == "skip":
        note = "Skipping the current file…" if auto_worker.cancel_current() else "Nothing is running right now."
    elif action == "retry":
        note = f"{await qdb.retry_failed(None, owner_id=uid)} file(s) queued again"
        auto_worker.wake()
    elif action == "clear":
        note = f"{await qdb.clear('failed', uid)} failed file(s) cleared"
    await query.answer(note)
    await show(query.message, *await _queue_page(uid))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^q:again:(\d+)$"))
async def try_again(bot, query):
    n = await qdb.retry_failed(query.matches[0].group(1), owner_id=query.from_user.id)
    auto_worker.wake()
    await query.answer("It is waiting in the queue again." if n else "It is not in the list of failed files any more.")


@Client.on_message(ADMIN_ONLY & filters.command("pause"))
async def pause_queue(bot, message):
    await qdb.set_paused(True)
    note = " The current file will finish first." if auto_worker.current_job() else ""
    await message.reply(f"⏸ Queue paused.{note} New posts are still queued. /resume to continue.")


@Client.on_message(ADMIN_ONLY & filters.command("resume"))
async def resume_queue(bot, message):
    await qdb.set_paused(False)
    auto_worker.wake()
    await message.reply("▶️ Queue resumed.")


@Client.on_message(ADMIN_ONLY & filters.command("skip"))
async def skip_job(bot, message):
    parts = message.command
    cur = auto_worker.current_job()
    if len(parts) == 1 or (cur and parts[1].isdigit() and int(parts[1]) == cur["jid"]):
        if auto_worker.cancel_current():
            return await message.reply("⏭ Skipping the current file…")
        return await message.reply("Nothing is running right now. Use /skip &lt;job no&gt; for a queued file.")
    if not parts[1].isdigit():
        return await message.reply("Usage: /skip or /skip &lt;job no&gt;")
    job = await qdb.get_job(parts[1])
    if not job or job["owner_id"] != message.from_user.id or job["status"] != "queued":
        return await message.reply("❌ No queued job with that number. See /queue")
    await qdb.mark(job["_id"], "skipped", "skipped by /skip")
    await message.reply(f"⏭ Job #{job['jid']} skipped.")


@Client.on_message(ADMIN_ONLY & filters.command("retry"))
async def retry_jobs(bot, message):
    parts = message.command
    if len(parts) < 2 or not (parts[1] == "all" or parts[1].isdigit()):
        return await message.reply("Usage: /retry &lt;job no&gt; or /retry all")
    n = await qdb.retry_failed(None if parts[1] == "all" else parts[1], owner_id=message.from_user.id)
    auto_worker.wake()
    await message.reply(f"🔁 {n} job(s) queued again." if n else "No failed job found.")


@Client.on_message(ADMIN_ONLY & filters.command("clearfailed"))
async def clear_failed(bot, message):
    n = await qdb.clear("failed", message.from_user.id)
    await message.reply(f"🧹 {n} failed job(s) cleared.")
