# helper/helpers.py
"""Helper bots and premium accounts: they do all downloads and uploads of the Library. The main bot is the manager: it copies
the posts, fills the queue, gives out the files and looks after the server, but downloads and uploads nothing for the Library.

The admin adds them in the main bot (Admin Panel -> Helpers). MongoDB keeps only their login session, so they are
back after a restart without a new login. Their work is done in helper/auto_worker.py.
"""
import asyncio
import logging

from pyrogram import Client
from pyrogram.errors import FloodWait

from config import API_HASH, API_ID
from helper import auto_worker, error_log
from helper import queue_db as qdb

log = logging.getLogger("helpers")

_taken = set()   # the Telegram IDs that work already: the main bot and the premium account of the settings
problems = {}    # Telegram ID -> why this helper is not connected
_tasks = {}      # Telegram ID -> its connecting


def _client(name, **login):
    return Client(f"helper_{name}", api_id=API_ID, api_hash=API_HASH, in_memory=True, no_updates=True, **login)


def start(*own):
    _taken.update(client.me.id for client in own if client)
    _tasks[0] = asyncio.create_task(_connect_all(), name="helpers")


async def _connect_all():
    for doc in await saved():
        _tasks[doc["_id"]] = asyncio.create_task(_connect(doc), name=f"helper-login-{doc['_id']}")


async def _connect(doc):
    error_log.SESSIONS.append(doc["session"])
    while True:
        client = _client(doc["_id"], session_string=doc["session"])
        try:
            await client.start()
            problems.pop(doc["_id"], None)
            return auto_worker.add_helper(client, doc["on"])
        except FloodWait as e:
            pause = e.value + 5
            problems[doc["_id"]] = f"Telegram asks to wait {pause // 60 + 1} min"
        except Exception as e:
            pause = 600
            problems[doc["_id"]] = f"{type(e).__name__}: {e}"[:150]
            log.error("Could not connect helper %s: %s", doc["name"], e)
        await asyncio.sleep(pause)


async def stop():
    for task in _tasks.values():
        task.cancel()
    await asyncio.gather(*_tasks.values(), return_exceptions=True)
    for uid, entry in list(auto_worker._helpers.items()):
        await auto_worker.remove_helper(uid)
        if uid not in _taken:  # bot.py stops the premium account of the settings
            await entry["client"].stop()


async def saved():
    return await qdb.helpers.find({}).sort("name", 1).to_list(None)


async def add(kind, secret):
    """Log a helper in and let it work. kind: "bot" with its token, or "user" with a session text.
    Returns its Telegram user. Raises ValueError with a text for the admin when that doesn't work."""
    error_log.SESSIONS.append(secret)
    client = _client("new", **({"bot_token": secret} if kind == "bot" else {"session_string": secret}))
    try:
        await client.start()
    except FloodWait as e:
        raise ValueError(f"Telegram asks to wait {e.value // 60 + 1} minutes.")
    except Exception as e:
        log.info("A new helper could not log in: %s", type(e).__name__)
        raise ValueError(f"The login did not work ({type(e).__name__}). Is the {'token' if kind == 'bot' else 'session text'} complete?")
    me, problem = client.me, None
    if me.is_bot != (kind == "bot"):
        problem = "This is a bot, not an account." if me.is_bot else "This is an account, not a bot."
    elif me.id in _taken:
        problem = "This one works here already."
    elif await qdb.helpers.find_one({"_id": me.id}):
        problem = "This one is in the list already."
    if problem:
        await client.stop()
        raise ValueError(problem)
    session = await client.export_session_string()
    error_log.SESSIONS.append(session)
    await qdb.helpers.insert_one({"_id": me.id, "session": session, "bot": me.is_bot, "premium": bool(me.is_premium),
                                  "name": auto_worker._helper_name(client), "on": True})
    auto_worker.add_helper(client)
    return me


async def switch(uid, on):
    """Pause a helper (its file is finished first), or let it work again."""
    await qdb.helpers.update_one({"_id": uid}, {"$set": {"on": on}})
    if uid in auto_worker._helpers:
        auto_worker._helpers[uid]["on"] = on
        auto_worker.wake()


async def remove(uid):
    task = _tasks.pop(uid, None)
    if task:
        task.cancel()
    entry = auto_worker._helpers.get(uid)
    await qdb.helpers.delete_one({"_id": uid})
    problems.pop(uid, None)
    if entry:
        await auto_worker.remove_helper(uid)
        await entry["client"].stop()


def doing(uid, on):
    """What this helper does now, in words."""
    entry = auto_worker._helpers.get(uid)
    if not entry:
        return f"not connected: {problems[uid]}" if uid in problems else "connecting"
    for file in auto_worker._running.values():
        if file["helper"] is entry["client"]:
            return f"{file.get('now', 'starting')}\n   {file['job'].get('new_name') or file['job']['file_name']}" + ("" if on else "\n   then it pauses")
    return entry["state"]
