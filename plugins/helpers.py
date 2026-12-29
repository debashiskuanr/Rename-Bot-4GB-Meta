# plugins/helpers.py
"""Helpers: the page to add, pause and remove helper bots and premium accounts (Admin Panel -> Helpers).
The work is done in helper/helpers.py."""
from pyrogram import Client, filters

from config import ADMINS
from helper import auto_worker, helpers
from helper.menus import ask, esc, keyboard, show
from helper.progress import humanbytes

ASK = {
    "bot": "<b>🤖 Add a bot</b>\n\nMake a bot with @BotFather and send me its token.\n\n"
           "Then make it an admin with “Edit messages” in the new channel.",
    "user": "<b>👤 Add an account</b>\n\nSend me the session text of the account (Pyrogram v2 or Kurigram). An account with Premium "
            "does the files over 2 GB, the bots do all others.\n\nThen make it an admin with “Edit messages” in the new channel.\n\n"
            "⚠️ A session text opens the whole account. Only use your own accounts.",
}


async def helpers_page():
    docs = await helpers.saved()
    text = "<b>🤖 Helpers</b>\n\nEach one renames its own Library file, all at the same time.\n"
    for doc in docs:
        entry = auto_worker._helpers.get(doc["_id"], {"files": 0, "bytes": 0})
        text += (f"\n{'🤖' if doc['bot'] else '💎' if doc['premium'] else '👤'} <b>{esc(doc['name'])}</b>: "
                 f"{entry['files']:,} files, {humanbytes(entry['bytes']) or '0 B'} since the start\n"
                 f"   {esc(helpers.doing(doc['_id'], doc['on']))}\n")
    if not docs:
        text += "\nNo helpers yet. The main bot works alone.\n"
    return text[:4000], keyboard(
        *[[(f"{'⏸ Pause' if d['on'] else '▶️ Start'} {d['name'][:25]}", f"hl:{'off' if d['on'] else 'on'}:{d['_id']}"),
           ("🗑 Remove", f"hl:ask:{d['_id']}")] for d in docs],
        [("➕ Add a bot", "hl:add:bot"), ("➕ Add an account", "hl:add:user")],
        [("🔄 Refresh", "hl"), ("🔙 Admin", "admin")],
    )


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^hl$"))
async def open_helpers(bot, query):
    await query.answer()
    await show(query.message, *await helpers_page())


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^hl:add:(bot|user)$"))
async def add_helper(bot, query):
    kind = query.matches[0].group(1)
    await query.answer()

    async def save(bot, message):
        secret = (message.text or "").strip()
        await message.delete()  # it is a login
        try:
            if not secret:
                raise ValueError("Please send it as text.")
            await helpers.add(kind, secret)
        except ValueError as e:
            return f"❌ {esc(e)}", keyboard([("🔁 Try Again", f"hl:add:{kind}"), ("✖️ Cancel", "hl")])
        text, buttons = await helpers_page()
        return f"✅ Added\n\n{text}", buttons

    await ask(query, ASK[kind], save, "hl")


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^hl:(on|off|ask|del):(\d+)$"))
async def change_helper(bot, query):
    action, uid = query.matches[0].group(1), int(query.matches[0].group(2))
    if action == "ask":
        await query.answer()
        return await show(query.message, "<b>🗑 Remove this helper?</b>\n\nIts login is deleted here. A file it works on goes back in the queue.",
                          keyboard([("🗑 Yes, remove", f"hl:del:{uid}"), ("✖️ Cancel", "hl")]))
    await query.answer("Its current file will finish first." if action == "off" else None)
    if action == "del":
        await helpers.remove(uid)
    else:
        await helpers.switch(uid, action == "on")
    await show(query.message, *await helpers_page())
