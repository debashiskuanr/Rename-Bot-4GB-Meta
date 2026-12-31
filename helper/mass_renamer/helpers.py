"""The logins of the helper bots and premium accounts. They do all downloads and uploads of the Mass Renamer. The main
bot is the manager: it copies the posts, fills the queue, gives out the files and looks after the server.

The admin adds them in the main bot (Admin Panel -> Mass Renamer -> Helpers). MongoDB keeps only their login session, so
they are back after a restart without a new login. Their work is done in worker.py.
"""
import asyncio
import logging

from pyrogram.errors import AccessTokenExpired, AccessTokenInvalid, FloodWait

from config import API_HASH, API_ID
from helper import auto_worker, error_log
from helper import queue_db as qdb
from helper.mass_renamer import programs, worker
from helper.mass_renamer.fast import FastClient

log = logging.getLogger("helpers")

logins = qdb._db["helpers"]

_taken = set()   # the Telegram IDs that work already: the main bot and the premium account of the settings
problems = {}    # Telegram ID -> why this helper is not connected
_tasks = {}      # Telegram ID -> its connecting


def _client(name, **login):
    return FastClient(f"helper_{name}", api_id=API_ID, api_hash=API_HASH, in_memory=True, no_updates=True, **login)


def start(bot, premium=None):
    _taken.add(bot.me.id)
    if premium:  # it does the files over 2 GB
        _taken.add(premium.me.id)
        worker.add_helper(premium)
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
            client.fast = speed_of(doc)
            return worker.add_helper(client, doc["on"])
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
    for uid, entry in list(worker.workers.items()):
        await worker.remove_helper(uid)
        if uid not in _taken:  # bot.py stops the premium account of the settings
            await entry["client"].stop()
    await programs.stop()


async def saved():
    return await logins.find({}).sort("name", 1).to_list(None)


async def add(kind, secret):
    """Log a helper in and let it work. kind: "bot" with its token, or "user" with a session text.
    Returns its Telegram user. Raises ValueError with a text for the admin when that doesn't work."""
    error_log.SESSIONS.append(secret)
    client = _client("new", **({"bot_token": secret} if kind == "bot" else {"session_string": secret}))
    try:
        await client.start()
    except FloodWait as e:
        raise ValueError(f"Telegram asks to wait {e.value // 60 + 1} minutes.")
    except (AccessTokenExpired, AccessTokenInvalid):
        raise ValueError("The token is complete, but Telegram does not accept it. Most likely it was replaced by a newer one. "
                         "Get the current one from @BotFather: /mybots → your bot → API Token.")
    except Exception as e:
        log.info("A new helper could not log in: %s", type(e).__name__)
        raise ValueError(f"The login did not work ({type(e).__name__}). Is the {'token' if kind == 'bot' else 'session text'} complete?")
    me, problem = client.me, None
    if me.is_bot != (kind == "bot"):
        problem = "This is a bot, not an account." if me.is_bot else "This is an account, not a bot."
    elif me.id in _taken:
        problem = "This one works here already."
    elif await logins.find_one({"_id": me.id}):
        problem = "This one is in the list already."
    if problem:
        await client.stop()
        raise ValueError(problem)
    session = await client.export_session_string()
    error_log.SESSIONS.append(session)
    await logins.insert_one({"_id": me.id, "session": session, "bot": me.is_bot, "premium": bool(me.is_premium),
                                  "name": worker.name_of(client), "on": True})
    worker.add_helper(client)
    return me


async def switch(uid, on):
    """Pause a helper (its file is finished first), or let it work again."""
    await logins.update_one({"_id": uid}, {"$set": {"on": on}})
    if uid in worker.workers:
        worker.workers[uid]["on"] = on
        auto_worker.wake()


def speed_of(doc):
    """0 normal, 1 fast, 2 extra fast, 3 extra fast in another program, 4 there with bbr. The last two have fields of their own,
    because older versions of the bot don't know them."""
    return 3 + bool(doc.get("bbr")) if doc.get("own_program") else int(doc.get("fast", 0))


async def set_fast(uid, fast):
    """How fast this helper transfers from its next file on, see speed_of()."""
    await logins.update_one({"_id": uid}, {"$set": {"fast": min(fast, 2), "own_program": fast >= 3, "bbr": fast == 4}})
    if uid in worker.workers:
        client = worker.workers[uid]["client"]
        client.fast = fast
        log.info("Helper %s: %s from the next file on", worker.name_of(client),
                 ("normal transfers", "fast transfers", "extra fast transfers", "extra fast transfers in another program",
                  "extra fast transfers in another program with bbr")[fast])


async def remove(uid):
    task = _tasks.pop(uid, None)
    if task:
        task.cancel()
    entry = worker.workers.get(uid)
    await logins.delete_one({"_id": uid})
    problems.pop(uid, None)
    if entry:
        await worker.remove_helper(uid)
        await entry["client"].stop()
        programs.forget(uid)


def doing(uid, on):
    """What this helper does now, in words. The files themselves are on the Live status page."""
    entry = worker.workers.get(uid)
    if not entry:
        return f"not connected: {problems[uid]}" if uid in problems else "connecting"
    files = [file.get("now", "starting") for file in auto_worker._running.values() if worker.who(file) is entry["client"]]
    return "\n   ".join(files + ([] if on else ["then it pauses"])) if files else entry["state"]
