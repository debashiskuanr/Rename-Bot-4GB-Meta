# plugins/helpers.py
"""Helpers: the page to add, pause and remove helper bots and premium accounts (Admin Panel -> Mass Renamer -> Helpers).
The work is done in helper/mass_renamer/helpers.py."""
import re

from pyrogram import Client, filters

from config import ADMINS
from helper.mass_renamer import helpers, worker
from helper.mass_renamer.fast import SIGNS, has_bbr
from helper.menus import ask, esc, keyboard, show
from helper.progress import humanbytes

ASK = {
    "bot": "<b>🤖 Add a bot</b>\n\nMake a bot with @BotFather and send me its token.\n\n"
           "Then make it an admin with “Edit messages” in the new channel.",
    "user": "<b>👤 Add an account</b>\n\nSend me the session text of the account (Pyrogram v2 or Kurigram). An account with Premium "
            "does the files over 2 GB, the bots do all others.\n\nThen make it an admin with “Edit messages” in the new channel.\n\n"
            "⚠️ A session text opens the whole account. Only use your own accounts.",
}

SPEEDS = ("slow", "fast", "extra", "own", "bbr")
NEXT = (("⚡ Fast", "fast"), ("🚀 Extra fast", "extra"), ("🧩 More cores", "own"), ("📡 bbr", "bbr"),
        ("🐢 Normal", "slow"))  # the button at each speed

LOGIN = {"bot": r"(?<!\d)\d{6,}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])", "user": r"[A-Za-z0-9_-]{200,}={0,2}"}


def login_in(text, kind):
    """The token or session in a message, also in a whole message of @BotFather. Telegram apps turn __this__ into italic
    and drop the underscores; text.markdown has them again."""
    found = re.findall(LOGIN[kind], text.markdown) + re.findall(LOGIN[kind], text) if text else []
    return max(found, key=len, default=None)


async def helpers_page():
    docs = await helpers.saved()
    own = [{"_id": uid, "name": f"{worker.name_of(e['client'])} (from the settings)", "bot": False, "on": True,
            "premium": e["client"].me.is_premium} for uid, e in worker.workers.items() if uid in helpers._taken]
    text = ("<b>🤖 Helpers</b>\n\nThe main bot is the manager and gives out the files. "
            "The helpers download and upload them, all at the same time.\n\n"
            "⚡ Fast: the helper transfers several parts of a file at once.\n"
            "🚀 Extra fast: it also uses several connections for each upload. Try it with one helper first.\n"
            "🧩 More cores: extra fast, and the transfers run in other programs, so they can use more processor cores. "
            "A 💎 account then only uploads, two files at once, and the bots download them.\n"
            "📡 bbr: like 🧩, but it sends in another way, for a line that loses data. Try it with one helper first."
            f"{'' if has_bbr() else ' ⚠️ This server does not have it yet, so it works like 🧩.'}\n")
    text += f"\n🖥 <b>Server:</b> {await worker.server()}\n"
    for doc in own + docs:
        entry = worker.workers.get(doc["_id"], {"files": 0, "bytes": 0})
        text += (f"\n{'🤖' if doc['bot'] else '💎' if doc['premium'] else '👤'} <b>{esc(doc['name'])}</b>{SIGNS[helpers.speed_of(doc)]}: "
                 f"{entry['files']:,} files, {humanbytes(entry['bytes']) or '0 B'} since the start\n"
                 f"   {esc(helpers.doing(doc['_id'], doc['on']))}\n")
    if not any(doc["bot"] for doc in docs):
        text += "\n⚠️ Add at least one bot. Until then no file up to 2 GB is renamed.\n"
    if not worker.big_helper():
        text += "\n⚠️ Files over 2 GB wait until you add an account with Premium.\n"
    bots = [helpers.speed_of(doc) for doc in docs if doc["bot"]]
    return text[:4000], keyboard(
        *[[(f"{'⏸' if d['on'] else '▶️'} {d['name'][:25]}", f"hl:{'off' if d['on'] else 'on'}:{d['_id']}"),
           (NEXT[helpers.speed_of(d)][0], f"hl:{NEXT[helpers.speed_of(d)][1]}:{d['_id']}"),
           ("🗑 Remove", f"hl:ask:{d['_id']}")] for d in docs],
        [("🚀 All bots: extra fast", "hl:all:extra") if min(bots) >= 3 else ("🧩 All bots: more cores", "hl:all:own")] if bots else [],
        [("➕ Add a bot", "hl:add:bot"), ("➕ Add an account", "hl:add:user")],
        [("🔄 Refresh", "hl"), ("🔙 Back", "lib")],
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
        secret = login_in(message.text, kind)
        await message.delete()  # it is a login
        try:
            if not secret:
                raise ValueError("I see no complete token in your message. It looks like 1234567890:AAabc… with 35 characters after the colon."
                                 if kind == "bot" else "I see no complete session text in your message.")
            await helpers.add(kind, secret)
        except ValueError as e:
            return f"❌ {esc(e)}", keyboard([("🔁 Try Again", f"hl:add:{kind}"), ("✖️ Cancel", "hl")])
        text, buttons = await helpers_page()
        return f"✅ Added\n\n{text}", buttons

    await ask(query, ASK[kind], save, "hl")


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^hl:all:(extra|own)$"))
async def change_all(bot, query):
    await query.answer("From their next files on.")
    for doc in await helpers.saved():
        if doc["bot"]:
            await helpers.set_fast(doc["_id"], SPEEDS.index(query.matches[0].group(1)))
    await show(query.message, *await helpers_page())


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^hl:(on|off|slow|fast|extra|own|bbr|ask|del):(\d+)$"))
async def change_helper(bot, query):
    action, uid = query.matches[0].group(1), int(query.matches[0].group(2))
    if action == "ask":
        await query.answer()
        return await show(query.message, "<b>🗑 Remove this helper?</b>\n\nIts login is deleted here. A file it works on goes back in the queue.",
                          keyboard([("🗑 Yes, remove", f"hl:del:{uid}"), ("✖️ Cancel", "hl")]))
    await query.answer("Its current file will finish first." if action == "off" else "From its next file on." if action in SPEEDS else None)
    if action == "del":
        await helpers.remove(uid)
    elif action in SPEEDS:
        await helpers.set_fast(uid, SPEEDS.index(action))
    else:
        await helpers.switch(uid, action == "on")
    await show(query.message, *await helpers_page())
