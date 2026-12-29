# plugins/library.py
"""Mass Renamer: the pages for copying a prepared list of files into one new channel (Admin Panel -> Mass Renamer).
The work is done in helper/mass_renamer/library.py."""
import asyncio
import logging
import os
import time

from pyrogram import Client, filters
from pyrogram.errors import RPCError

from config import ADMINS
from helper.mass_renamer import library, worker
from helper import queue_db as qdb
from helper.menus import ask, esc, keyboard, show
from helper.progress import humanbytes
from plugins.auto_rename import CHANNEL_TXT, _find_channel

log = logging.getLogger("library")

ON_PAGE = 8

_search = {}  # user ID -> the words of their last search


async def library_page():
    if not library.ready():
        return ("<b>🚚 Mass Renamer</b>\n\nI copy a prepared list of files into one new channel, in order and with clean captions.\n\n"
                "First I need the list."), keyboard([("📥 Send the list", "lib:list"), ("🤖 Helpers", "hl")], [("🔙 Admin", "admin")])
    n, on, dest = await asyncio.to_thread(library.numbers), library.setting("on"), library.setting("dest_title")
    left = n["total"] - n["done"] - n["failed"]
    days = left * library.PAUSE / 86400
    text = (f"<b>🚚 Mass Renamer</b>\n\n<b>{'▶️ Copying' if on else '✅ Finished' if not left else '⏸ Stopped'}</b>\n\n"
            f"<b>New channel:</b> {esc(dest) if dest else 'not set'}\n"
            f"<b>Copied:</b> {n['done']:,} of {n['total']:,}\n")
    if n["failed"]:
        text += f"<b>Not copied:</b> {n['failed']:,}\n"
    if left:
        row = library.sql(f"select name from files where {library.WAITING} order by n limit 1")[0]
        text += (f"<b>Time left:</b> about {f'{days:.0f} days' if days >= 2 else f'{days * 24:.0f} hours'}\n"
                 f"<b>Next:</b> <code>{esc(row['name'])}</code>\n")
    if n["chosen"]:
        pid = library.setting("pid")
        done = (await qdb.counts(pid=pid))["done"] if pid else 0
        text += f"<b>Really renamed:</b> {done:,} of {n['chosen']:,} chosen files\n"
        if not any(e["on"] for e in worker.workers.values()):
            text += "\n⚠️ The chosen files wait for a helper. Add one in 🤖 Helpers.\n"
    return text, keyboard(
        [("⏸ Stop", "lib:off") if on else ("▶️ Start", "lib:on")] * bool(left) + [("🔄 Refresh", "lib")],
        [("✏️ Choose files to rename", "lib:find"), ("✅ Rename all files", "lib:all")],
        [("📊 Live status", "lib:live"), ("🤖 Helpers", "hl")],
        [("🔁 Try the failed again", "lib:again")] if n["failed"] else [],
        [("📤 New channel", "lib:dest"), ("📥 New list", "lib:list")] if not n["done"] else [],
        [("🧹 Start over", "lib:over")] if n["done"] or n["failed"] or n["chosen"] else [],
        [("🔙 Admin", "admin")],
    )


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib$"))
async def open_library(bot, query):
    await query.answer()
    await show(query.message, *await library_page())


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib:list$"))
async def ask_list(bot, query):
    await query.answer()

    async def save(bot, message):
        if not message.document:
            return "❌ Please send the list as a file.", keyboard([("🔁 Try Again", "lib:list"), ("✖️ Cancel", "lib")])
        path = os.path.join("downloads", f"library_{message.id}.db")
        status, shown = await message.reply_text("📥 I am downloading the list: 0%"), time.monotonic()

        async def progress(current, total):
            nonlocal shown
            if time.monotonic() - shown > 5:
                shown = time.monotonic()
                try:
                    await status.edit_text(f"📥 I am downloading the list: {current * 100 // total}%")
                except RPCError:
                    pass  # an unchanged text or a wait must not stop the download

        try:
            path = await bot.download_media(message, file_name=path, progress=progress)
            if os.path.getsize(path) != message.document.file_size:
                raise ValueError("The list did not arrive completely. Please send it again.")
            await asyncio.to_thread(library.install, path)
            log.info("The list is saved: %s files", library.numbers()["total"])
        except Exception as e:
            if not isinstance(e, ValueError):  # that one is a text for the admin
                log.exception("The list could not be used")
            if path and os.path.exists(path):
                os.remove(path)
            return f"❌ {esc(e if isinstance(e, ValueError) else f'{type(e).__name__}: {e}')}", keyboard(
                [("🔁 Try Again", "lib:list"), ("🚚 Mass Renamer", "lib")])
        finally:
            await status.delete()
        text, buttons = await library_page()
        return f"✅ Saved\n\n{text}", buttons

    await ask(query, "<b>📥 The list</b>\n\nSend me the file <code>final.db</code>. A large one takes me some minutes. I show you how far I am.", save, "lib", files=True)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib:dest$"))
async def ask_channel(bot, query):
    if library.numbers()["done"]:  # an old message with this button
        return await query.answer("Copying has begun, so the channel stays.", show_alert=True)
    await query.answer()

    async def save(bot, message):
        try:
            chat, _ = await _find_channel(message, ["bot"])
            if library.sql("select 1 from files where chat = ? limit 1", chat.id):
                raise ValueError("That is one of the source channels. The new channel must be another one.")
        except ValueError as e:
            return f"❌ {esc(e)}", keyboard([("🔁 Try Again", "lib:dest"), ("✖️ Cancel", "lib")])
        library.save(dest_id=chat.id, dest_title=chat.title)
        text, buttons = await library_page()
        return f"✅ Saved\n\n{text}", buttons

    await ask(query, f"<b>📤 New channel</b>\n\n{CHANNEL_TXT}\n\nI must be an admin there with “Post messages”.", save, "lib", files=True)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib:over$"))
async def ask_start_over(bot, query):
    await query.answer()
    n = await asyncio.to_thread(library.numbers)

    async def save(bot, message):
        if (message.text or "").strip().lower() != "start over":
            return "Nothing was changed.", keyboard([("🚚 Mass Renamer", "lib")])
        await library.start_over(bot)
        text, buttons = await library_page()
        return f"✅ The progress is cleared\n\n{text}", buttons

    await ask(query, f"<b>🧹 Start over?</b>\n\nI forget that {n['done']:,} files are copied, which files you chose, and the new "
                     "channel. The list and your helpers stay, and nothing is deleted in the channels.\n\n"
                     "⚠️ This is for after a test. In the real channel all files would be copied a second time.\n\n"
                     "If you are sure, send me: <code>start over</code>", save, "lib")


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib:(on|off|again)$"))
async def switch_library(bot, query):
    action, problem = query.matches[0].group(1), ""
    await query.answer()
    log.info("The admin pressed: %s", {"on": "start copying", "off": "stop copying", "again": "try the failed again"}[action])
    if action == "off":
        library.save(on=None)
    elif action == "again":
        library.sql("update files set error = null where error is not null")
    elif not library.setting("dest_id"):
        problem = "❌ Set the new channel first."
    else:
        missing = await library.missing_rights()
        if missing:
            problem = "❌ <b>This bot needs:</b>\n" + "\n".join(f"• {esc(m)}" for m in missing)
        else:
            library.save(on=1, owner_id=query.from_user.id)
            library.wake()
    text, buttons = await library_page()
    await show(query.message, f"{problem}\n\n{text}" if problem else text, buttons)


# ------------------------------------------------------------------ choosing files to rename

async def found_page(uid, start=0):
    words = _search.get(uid, "")
    films = await asyncio.to_thread(library.find, words)
    if not films:
        return f"Nothing found for “{esc(words)}”.", keyboard([("🔎 Search again", "lib:find"), ("🔙 Back", "lib")])
    shown = films[start:start + ON_PAGE]
    lines = "\n".join(f"{'✅' if f['chosen'] == f['files'] else '☑️' if f['chosen'] else '•'} <b>{esc(f['title'])}</b>"
                      f"{' (' + str(f['year']) + ')' if f['year'] else ''}: {f['files']:,} files, {humanbytes(f['size'])}" for f in shown)
    return (f"<b>✏️ Rename: {esc(words)}</b>\n\n{lines}\n\nTap one to choose its files, or tap it again to take them back. "
            "✅ all are chosen, ☑️ some are."), keyboard(
        *[[(f"{'✅ ' if f['chosen'] else ''}{f['title'][:40]}{' ' + str(f['year']) if f['year'] else ''}", f"lib:pick:{f['n']}:{start}")]
          for f in shown],
        [("◀️ Back", f"lib:found:{start - ON_PAGE}")] * (start > 0) + [("Next ▶️", f"lib:found:{start + ON_PAGE}")] * (len(films) > start + ON_PAGE),
        [("🔎 Search again", "lib:find"), ("🔙 Back", "lib")],
    )


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib:all(:yes)?$"))
async def choose_all(bot, query):
    if not library.setting("dest_id"):
        return await query.answer("Set the new channel first.", show_alert=True)
    left = await asyncio.to_thread(library.not_chosen)
    if not left["files"]:
        return await query.answer("All files are chosen already.", show_alert=True)
    if not query.matches[0].group(1):
        await query.answer()
        return await show(query.message, f"<b>✅ Rename all files?</b>\n\n{left['files']:,} files, {humanbytes(left['size'])}.\n\n"
                          "Each one is copied first. Then a helper downloads it and uploads it again with its new name, caption, "
                          "metadata, thumbnail and cover.\n\nYou can't take back all of them at once, only title by title.",
                          keyboard([("✅ Yes, all files", "lib:all:yes"), ("✖️ Cancel", "lib")]))
    await query.answer(f"{left['files']:,} files chosen")
    await asyncio.to_thread(library.choose_all)
    log.info("The admin chose all files: %s", left["files"])
    await library.queue_renames()
    await show(query.message, *await library_page())


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^lib:find$"))
async def ask_words(bot, query):
    if not library.setting("dest_id"):
        return await query.answer("Set the new channel first.", show_alert=True)
    await query.answer()

    async def save(bot, message):
        _search[message.from_user.id] = " ".join((message.text or "").split())
        return await found_page(message.from_user.id)

    await ask(query, "<b>✏️ Choose files to rename</b>\n\nThe helpers download these files and upload them again with the new name, your "
                     "tag and your metadata. They keep their place in the new channel.\n\nSend me a title. You can add a year, a quality or a "
                     "language.\n\n<b>Examples:</b> <code>Dark 2017</code>, <code>Iron Man 1080p</code>, <code>2026 1080p</code>", save, "lib")


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^lib:found:(\d+)$"))
async def turn_page(bot, query):
    await query.answer()
    await show(query.message, *await found_page(query.from_user.id, int(query.matches[0].group(1))))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^lib:pick:(\d+):(\d+)$"))
async def pick(bot, query):
    uid = query.from_user.id
    if uid not in _search:  # the bot was restarted
        return await query.answer("Please search again.", show_alert=True)
    n, start = int(query.matches[0].group(1)), int(query.matches[0].group(2))
    numbers = ", ".join(map(str, await asyncio.to_thread(library.files_of, n, _search[uid])))
    counts = library.sql(f"select sum(rename = 0) as free, sum(rename = 1) as chosen from files where n in ({numbers})")[0]
    if counts["free"]:
        library.sql(f"update files set rename = 1 where rename = 0 and n in ({numbers})")
        await library.queue_renames()
        await query.answer(f"{counts['free']} files chosen")
    elif counts["chosen"]:
        library.sql(f"update files set rename = 0 where rename = 1 and n in ({numbers})")
        await query.answer(f"{counts['chosen']} files taken back")
    else:
        await query.answer("They are in the rename queue already.", show_alert=True)
    await show(query.message, *await found_page(uid, start))
