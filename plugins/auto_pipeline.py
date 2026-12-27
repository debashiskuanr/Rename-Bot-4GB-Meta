# plugins/auto_pipeline.py
"""Admin commands and buttons for the auto pipeline (source channel -> rename/clean -> destination channel).

/newpipe  create a pipeline           /pipes      list, pause/resume, change, delete
/pipeset  change a pipeline setting   /queue      queue status
/pause /resume                        /skip [job] /retry [job|all] /clearfailed
/backfill <pipe> <from_msg_id> <to_msg_id>
"""
import asyncio
import html
import re

from pyrogram import Client, StopPropagation, enums, filters
from pyrogram.errors import ChannelPrivate, PeerIdInvalid, UserNotParticipant
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, MessageOriginChannel

from config import ADMINS
from helper import auto_worker
from helper import queue_db as qdb
from helper.ask import AskCancelled, ask
from helper.menus import STYLE, ask as ask_in_menu, keyboard, show
from helper.name_cleaner import render_name
from helper.progress import humanbytes

ADMIN_ONLY = filters.private & filters.user(ADMINS)
MEDIA = filters.video | filters.document | filters.audio
SAMPLE_NAME = "[Join @OldChannel] Movie.Name.2024.1080p.WEB-DL.DD+5.1.H.264-www.site.com.mkv"


# ------------------------------------------------------------------ listener (bot account)

@Client.on_message(filters.channel & MEDIA, group=-2)
async def bot_channel_post(bot, message):
    """Runs before the manual renamer (group 0). Pipeline channels never get the manual
    "What do you want me to do with this file?" prompt."""
    await auto_worker.handle_post(message, "bot")
    if auto_worker.is_pipeline_chat(message.chat.id):
        raise StopPropagation


# ------------------------------------------------------------------ helpers

def esc(text):
    return html.escape(str(text if text is not None else ""))


async def _resolve_channel(client, answer):
    """Accept a forwarded post, @username, t.me link or numeric id. Returns a Chat or raises ValueError."""
    ref = None
    origin = getattr(answer, "forward_origin", None)
    if isinstance(origin, MessageOriginChannel):
        ref = origin.chat.id
    elif answer.text:
        text = answer.text.strip()
        m = re.search(r"(?:t\.me/|telegram\.me/)(?!c/)([\w\d_]+)", text)
        if m:
            ref = m.group(1)
        elif re.fullmatch(r"-?\d+", text):
            ref = int(text)
        else:
            ref = text.lstrip("@")
    if ref is None:
        raise ValueError("Forward a post from the channel, or send its @username or ID.")
    try:
        chat = await client.get_chat(ref)
    except (PeerIdInvalid, KeyError, ValueError):
        await auto_worker.warm_peers(client)  # the session may not have seen this channel yet
        try:
            chat = await client.get_chat(ref)
        except Exception:
            raise ValueError("That account can't see this channel. Make sure it has joined the channel.")
    except ChannelPrivate:
        raise ValueError("That channel is private and the account isn't a member.")
    if chat.type != enums.ChatType.CHANNEL:
        raise ValueError("That's not a channel.")
    return chat


class _UserCancelled(Exception):
    pass


async def _ask(bot, chat_id, text, timeout=180):
    answer = await ask(bot, chat_id=chat_id, text=text, timeout=timeout,
                       reply_markup=keyboard([("✖️ Cancel", "pipes")]))
    if answer.text and answer.text.strip().lower() in ("/cancel", "cancel"):
        raise _UserCancelled
    return answer


def _pipe_text(p):
    meta = "from your /metadata" if p.get("metadata_text") is None else (esc(p["metadata_text"]) or "off (only wipe old metadata)")
    cap = "from your /set_caption" if p.get("caption_template") is None else esc(p["caption_template"])
    state = "✅ on" if p.get("enabled", True) else "⏸ paused"
    account = "premium account (4GB)" if p.get("client") == "user" else "bot (2GB)"
    return (
        f"<b>#{p['pid']} • {esc(p['name'])}</b>  {state}\n"
        f"<b>Source:</b> {esc(p['source_title'])} (<code>{p['source_id']}</code>)\n"
        f"<b>Destination:</b> {esc(p['dest_title'])} (<code>{p['dest_id']}</code>)\n"
        f"<b>Account:</b> {account}\n"
        f"<b>Rename:</b> {p.get('rename_mode', 'clean')} • template <code>{esc(p.get('rename_template', '{name}'))}</code>\n"
        f"<b>Metadata:</b> {meta}\n"
        f"<b>Caption:</b> {cap}\n"
        f"<b>Thumbnail, cover and watermark:</b> from your /settings\n"
        f"<b>Upload as:</b> {p.get('upload_as', 'auto')}"
    )


def _pipe_buttons(p):
    pid = p["pid"]
    return keyboard(
        [("⏸ Pause" if p.get("enabled", True) else "▶️ Resume", f"pp:tog:{pid}"),
         (f"📤 Upload: {p.get('upload_as', 'auto')}", f"pp:up:{pid}")],
        [(f"✏️ Rename: {p.get('rename_mode', 'clean')}", f"pp:ren:{pid}"), ("🔤 Name format", f"pp:ask:template:{pid}")],
        [("🏷 Metadata", f"pp:ask:metadata:{pid}"), ("💬 Caption", f"pp:ask:caption:{pid}")],
        [("⏪ Add older posts", f"pp:older:{pid}"), ("📝 Pipeline name", f"pp:ask:name:{pid}")],
        [("🗑 Delete", f"pp:del:{pid}"), ("🔙 Pipelines", "pipes")],
    )


async def _pipes_page(uid):
    pipes = await qdb.list_pipelines(uid)
    text = "<b>🔄 Pipelines</b>\n\n" + ("Tap one to change it." if pipes else "You have no pipelines yet.")
    return text, keyboard(
        *[[(f"{'✅' if p.get('enabled', True) else '⏸'} #{p['pid']} • {p['name']}", f"pp:open:{p['pid']}")] for p in pipes],
        [("➕ New pipeline", "newpipe"), ("🔙 Admin", "admin")],
    )


# ------------------------------------------------------------------ /newpipe

@Client.on_message(ADMIN_ONLY & filters.command("newpipe"))
async def new_pipe(bot, message):
    await _create_pipe(bot, message.from_user.id, message)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^newpipe$"))
async def new_pipe_button(bot, query):
    await query.answer()
    await _create_pipe(bot, query.from_user.id, query.message)


async def _create_pipe(bot, uid, message):
    kind = "user" if auto_worker._user else "bot"
    client = auto_worker.client_for(kind)
    who = "your premium account" if kind == "user" else "this bot"
    try:
        answer = await _ask(bot, uid,
            "<b>🆕 New auto pipeline</b>\n\n<b>Step 1/3 – Source channel</b>\n"
            f"Forward any post from the channel to watch, or send its @username or ID.\n"
            f"{who.capitalize()} must {'be a member' if kind == 'user' else 'be an admin'} there.\n\n/cancel to stop.")
        source = await _resolve_channel(client, answer)
        if not await auto_worker.can_read(client, source.id, is_bot=(kind == "bot")):
            return await message.reply(f"❌ {who.capitalize()} can't read <b>{esc(source.title)}</b>. "
                                       f"{'Join the channel' if kind == 'user' else 'Make the bot an admin'} and try again.")

        answer = await _ask(bot, uid,
            f"✅ Source: <b>{esc(source.title)}</b>\n\n<b>Step 2/3 – Destination channel</b>\n"
            f"Forward a post from it, or send its @username or ID. {who.capitalize()} must be an admin with "
            "permission to post there.")
        dest = await _resolve_channel(client, answer)
        if dest.id == source.id:
            return await message.reply("❌ Source and destination must be different channels.")
        if not await auto_worker.can_post(client, dest.id):
            return await message.reply(f"❌ {who.capitalize()} can't post in <b>{esc(dest.title)}</b>. "
                                       "Make it an admin with 'Post messages' and try again.")
        for p in await qdb.list_pipelines():
            # A destination that is also a source could make files loop forever.
            if dest.id == p["source_id"] or source.id == p["dest_id"]:
                return await message.reply(f"❌ That would chain into pipeline #{p['pid']} ({esc(p['name'])}). "
                                           "A channel can't be both a source and a destination.")

        answer = await _ask(bot, uid,
            f"✅ Destination: <b>{esc(dest.title)}</b>\n\n<b>Step 3/3 – Name</b>\n"
            "Send a short name for this pipeline, or /skip to use the source channel's name.")
        name = source.title if not answer.text or answer.text.strip() == "/skip" else answer.text.strip()[:60]
    except asyncio.TimeoutError:
        return await message.reply("⌛ Timed out. Start again with /newpipe")
    except AskCancelled:
        return  # the pressed button shows its own page
    except _UserCancelled:
        return await message.reply("Cancelled.")
    except ValueError as e:
        return await message.reply(f"❌ {e}\n\nStart again with /newpipe")
    except UserNotParticipant:
        return await message.reply(f"❌ {who.capitalize()} is not in that channel. Start again with /newpipe")

    # Only posts after this moment are processed (use /backfill for older ones).
    last_id = 0
    if kind == "user":
        async for m in client.get_chat_history(source.id, limit=1):
            last_id = m.id
    pipe = await qdb.create_pipeline(uid, name, kind, source, dest, last_id)
    await auto_worker.reload_sources()
    await message.reply(
        "✅ <b>Pipeline created</b>\n\n" + _pipe_text(pipe) +
        f"\n\nNew files posted in the source are now queued automatically.\n"
        f"Older posts: /backfill {pipe['pid']} &lt;from_msg_id&gt; &lt;to_msg_id&gt;\n"
        f"Change its settings with the buttons, or later with /pipes",
        reply_markup=_pipe_buttons(pipe))


# ------------------------------------------------------------------ /pipes and its buttons

@Client.on_message(ADMIN_ONLY & filters.command("pipes"))
async def list_pipes(bot, message):
    text, buttons = await _pipes_page(message.from_user.id)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^pipes$"))
async def open_pipes(bot, query):
    await query.answer()
    await show(query.message, *await _pipes_page(query.from_user.id))


async def _own_pipe(query, pid):
    """The pipeline behind a button, or None (with a note to the user) if it isn't theirs."""
    p = await qdb.get_pipeline(pid)
    if query.from_user.id in ADMINS and p and p["owner_id"] == query.from_user.id:
        return p
    await query.answer("Pipeline not found.", show_alert=True)


@Client.on_callback_query(filters.regex(r"^pp:(open|tog|up|ren|del|delok|nodel):(\d+)$"))
async def pipe_buttons(bot, query):
    action, pid = query.matches[0].group(1), int(query.matches[0].group(2))
    p = await _own_pipe(query, pid)
    if not p:
        return

    if action == "tog":
        await qdb.update_pipeline(pid, enabled=not p.get("enabled", True))
    elif action == "up":
        order = ["auto", "video", "document"]
        await qdb.update_pipeline(pid, upload_as=order[(order.index(p.get("upload_as", "auto")) + 1) % 3])
    elif action == "ren":
        await qdb.update_pipeline(pid, rename_mode="keep" if p.get("rename_mode", "clean") == "clean" else "clean")
    elif action == "del":
        await query.answer()
        return await query.message.edit_reply_markup(InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Yes, delete", callback_data=f"pp:delok:{pid}"),
            InlineKeyboardButton("↩️ Keep it", callback_data=f"pp:nodel:{pid}"),
        ]]))
    elif action == "delok":
        await qdb.delete_pipeline(pid)
        await auto_worker.reload_sources()
        await query.answer()
        return await query.message.edit_text(f"🗑 Pipeline #{pid} deleted. Its queued files were skipped.",
                                             reply_markup=keyboard([("🔙 Pipelines", "pipes")]))

    if action in ("tog", "up", "ren"):
        await auto_worker.reload_sources()
        p = await qdb.get_pipeline(pid)
    await query.answer("Saved" if action in ("tog", "up", "ren") else None)
    await show(query.message, _pipe_text(p), _pipe_buttons(p))


# setting: (question, quick answers as buttons)
QUESTIONS = {
    "template": ("<b>🔤 Name format</b>\n\nSend me the format for the new names.\n\n<code>{name}</code> = cleaned name\n"
                 "<code>{original}</code> = original name\n\nThe extension is added automatically.\n"
                 "Example: <code>{name} - @MyChannel</code>", [("Only the cleaned name", "default")]),
    "metadata": ("<b>🏷 Metadata</b>\n\nSend me the text to write into each file.",
                 [("Use my metadata", "default"), ("Only wipe the old", "off")]),
    "caption": ("<b>💬 Caption</b>\n\nSend me the caption. These words are filled in for each file:\n"
                "<code>{filename}</code>  <code>{filesize}</code>  <code>{duration}</code>", [("Use my caption", "default")]),
    "name": ("<b>📝 Pipeline name</b>\n\nSend me a new name.", []),
}


async def _saved_page(pid, key, value):
    error, note = await _save_setting(pid, key, value)
    p = await qdb.get_pipeline(pid)
    return (f"❌ {error}\n\n" if error else "✅ Saved\n\n") + _pipe_text(p) + note, _pipe_buttons(p)


@Client.on_callback_query(filters.regex(r"^pp:ask:(template|metadata|caption|name):(\d+)$"))
async def ask_pipe_setting(bot, query):
    key, pid = query.matches[0].group(1), int(query.matches[0].group(2))
    if not await _own_pipe(query, pid):
        return
    await query.answer()

    async def save(bot, message):
        return await _saved_page(pid, key, message.text.strip())

    question, quick = QUESTIONS[key]
    await ask_in_menu(query, question, save, f"pp:open:{pid}", [(t, f"pp:set:{key}:{value}:{pid}") for t, value in quick])


@Client.on_callback_query(filters.regex(r"^pp:set:(template|metadata|caption):(default|off):(\d+)$"))
async def quick_pipe_setting(bot, query):
    key, value, pid = query.matches[0].groups()
    if not await _own_pipe(query, int(pid)):
        return
    await query.answer()
    await show(query.message, *await _saved_page(int(pid), key, value))


@Client.on_callback_query(filters.regex(r"^pp:older:(\d+)$"))
async def ask_older_posts(bot, query):
    p = await _own_pipe(query, int(query.matches[0].group(1)))
    if not p:
        return
    await query.answer()

    async def save(bot, message):
        ids = [int(m.group(1)) for m in (re.search(r"(\d+)/?$", part) for part in message.text.split()) if m]
        if len(ids) != 2:
            result = "❌ I need two post links or numbers: the first and the last post."
        else:
            status = await message.reply("⏳ Reading the source channel…")
            try:
                n = await auto_worker.backfill(p, min(ids), max(ids))
                result = f"✅ Queued {n} file(s) from posts {min(ids)}–{max(ids)}."
            except auto_worker.PermanentError as e:
                result = f"❌ {esc(e)}"
            await status.delete()
        return f"{result}\n\n{_pipe_text(p)}", _pipe_buttons(p)

    await ask_in_menu(query, "<b>⏪ Add older posts</b>\n\nSend me the links (or numbers) of the first and the last post, "
                             "with a space between them.\n\nExample: <code>120 450</code>", save, f"pp:open:{p['pid']}")


# ------------------------------------------------------------------ /pipeset

PIPESET_HELP = (
    "<b>Usage:</b> <code>/pipeset &lt;pipe no&gt; &lt;setting&gt; &lt;value&gt;</code>\n\n"
    "<code>template</code> – file name template. <code>{name}</code> = cleaned name, <code>{original}</code> = original name. "
    "The extension is added automatically.\n  e.g. <code>/pipeset 1 template {name} - @MyChannel</code>\n"
    "<code>metadata</code> – text written into the file's metadata. <code>off</code> = only wipe old metadata, "
    "<code>default</code> = use your /metadata text\n"
    "<code>caption</code> – caption template ({filename}, {filesize}, {duration}). <code>default</code> = use your /set_caption\n"
    "<code>rename</code> – <code>clean</code> or <code>keep</code>\n"
    "<code>upload</code> – <code>auto</code>, <code>video</code> or <code>document</code>\n"
    "<code>name</code> – rename the pipeline itself"
)


async def _save_setting(pid, key, value):
    """Check and save one pipeline setting. Returns (error, extra text for the reply)."""
    note = ""
    if key == "template":
        value = "{name}" if value.lower() == "default" else value
        if "{name}" not in value and "{original}" not in value:
            return "The template must contain {name} or {original}.", ""
        await qdb.update_pipeline(pid, rename_template=value)
        note = f"\n\n<b>Example:</b>\n<code>{esc(SAMPLE_NAME)}</code>\n→ <code>{esc(render_name(value, SAMPLE_NAME))}</code>"
    elif key == "metadata":
        await qdb.update_pipeline(pid, metadata_text=None if value.lower() == "default" else ("" if value.lower() == "off" else value))
    elif key == "caption":
        await qdb.update_pipeline(pid, caption_template=None if value.lower() == "default" else value[:1024])
    elif key == "rename" and value.lower() in ("clean", "keep"):
        await qdb.update_pipeline(pid, rename_mode=value.lower())
    elif key == "upload" and value.lower() in ("auto", "video", "document"):
        await qdb.update_pipeline(pid, upload_as=value.lower())
    elif key == "name":
        await qdb.update_pipeline(pid, name=value[:60])
    else:
        return PIPESET_HELP, ""
    await auto_worker.reload_sources()
    return None, note


@Client.on_message(ADMIN_ONLY & filters.command("pipeset"))
async def pipe_set(bot, message):
    parts = message.text.split(maxsplit=3)
    if len(parts) < 4 or not parts[1].isdigit():
        return await message.reply(PIPESET_HELP)
    pid, key, value = int(parts[1]), parts[2].lower(), parts[3].strip()
    p = await qdb.get_pipeline(pid)
    if not p or p["owner_id"] != message.from_user.id:
        return await message.reply("❌ Pipeline not found. See /pipes")
    error, note = await _save_setting(pid, key, value)
    if error:
        return await message.reply(error if error == PIPESET_HELP else f"❌ {error}")
    p = await qdb.get_pipeline(pid)
    await message.reply("✅ Saved\n\n" + _pipe_text(p) + note, reply_markup=_pipe_buttons(p), **STYLE)


# ------------------------------------------------------------------ queue control

async def _queue_page(uid):
    c = await qdb.counts(uid)
    paused = await qdb.is_paused()
    lines = [
        f"<b>📋 Queue</b> {'⏸ <b>PAUSED</b>' if paused else '▶️ running'}\n",
        f"Queued: <b>{c['queued']}</b> • Running: <b>{c['running']}</b> • Done: <b>{c['done']}</b>",
        f"Failed: <b>{c['failed']}</b> • Skipped: {c['skipped']} • Duplicates: {c['duplicate']}",
    ]
    cur = auto_worker.current_job()
    if cur:
        fresh = await qdb.get_job(cur["jid"]) or cur
        lines.append(f"\n<b>Now:</b> #{fresh['jid']} <code>{esc(fresh.get('file_name'))}</code> "
                     f"({humanbytes(fresh.get('file_size'))})\n{fresh.get('stage') or ''} {fresh.get('progress') or 0}%")
    nxt = await qdb.find_jobs("queued", 5, uid)
    if nxt:
        lines.append("\n<b>Next:</b>")
        lines += [f"#{j['jid']} <code>{esc(j.get('file_name'))}</code> ({humanbytes(j.get('file_size'))})" for j in nxt]
    failed = await qdb.find_jobs("failed", 5, uid, newest_first=True)
    if failed:
        lines.append("\n<b>Recently failed:</b>")
        lines += [f"#{j['jid']} <code>{esc(j.get('file_name'))}</code>\n   ↳ {esc((j.get('error') or '')[:150])}" for j in failed]
        lines.append("\nOnly one file: /retry &lt;no&gt;")
    return "\n".join(lines), keyboard(
        [("▶️ Resume", "q:resume") if paused else ("⏸ Pause", "q:pause"), ("🔄 Refresh", "q:show")],
        [("⏭ Skip the current file", "q:skip")] if cur else [],
        [("🔁 Retry failed", "q:retry"), ("🧹 Clear failed", "q:clear")] if c["failed"] else [],
        [("🔄 Pipelines", "pipes"), ("🔙 Admin", "admin")],
    )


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
        note = f"{await qdb.clear_failed(uid)} failed file(s) cleared"
    await query.answer(note)
    await show(query.message, *await _queue_page(uid))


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
    n = await qdb.clear_failed(message.from_user.id)
    await message.reply(f"🧹 {n} failed job(s) cleared.")


@Client.on_message(ADMIN_ONLY & filters.command("backfill"))
async def backfill_cmd(bot, message):
    parts = message.command
    if len(parts) != 4 or not all(x.isdigit() for x in parts[1:]):
        return await message.reply(
            "Usage: <code>/backfill &lt;pipe no&gt; &lt;from_msg_id&gt; &lt;to_msg_id&gt;</code>\n"
            "Message ids are the last number in a post link, e.g. t.me/channel/<b>1234</b>")
    pid, a, b = map(int, parts[1:])
    p = await qdb.get_pipeline(pid)
    if not p or p["owner_id"] != message.from_user.id:
        return await message.reply("❌ Pipeline not found. See /pipes")
    status = await message.reply("⏳ Reading the source channel…")
    try:
        n = await auto_worker.backfill(p, min(a, b), max(a, b))
    except auto_worker.PermanentError as e:
        return await status.edit(f"❌ {e}")
    await status.edit(f"✅ Queued {n} file(s) from posts {min(a, b)}–{max(a, b)}. See /queue")
