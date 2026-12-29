"""The work of the helpers: each one takes its own file from the queue of the Mass Renamer. Premium accounts do the
files that are too big for bots, the bots do all others. The file itself is done in helper/auto_worker.py."""
import asyncio
import logging
import shutil

import psutil
from pymongo import ASCENDING, ReturnDocument

from helper import auto_worker
from helper import queue_db as qdb
from helper.auto_worker import BOT_UPLOAD_LIMIT, PREMIUM_UPLOAD_LIMIT
from helper.auto_worker import _name_of as name_of
from helper.menus import esc
from helper.progress import humanbytes

log = logging.getLogger("helpers")

RIGHTS_EVERY = 300  # seconds between looks whether a helper got its missing rights

workers = {}  # Telegram ID -> {"client", "task", "on", "state": what it does, "files", "bytes": done since the start}


async def waiting(pid, **size):
    """How many files of this size wait in the queue of a pipeline, for example waiting(1, **{"$gt": 2_000_000_000})."""
    return await qdb.jobs.count_documents({"pid": pid, "status": "queued", "file_size": size})


async def claim(worker, max_size, min_size=0):
    """Take the next file for a helper. Its post is there already, so the files need no order: one that
    waits for its next try holds up nobody. Taking it is one step in the database, so no two helpers get the same file."""
    pids = await qdb.pipelines.distinct("pid", {"enabled": True, "library": True})
    return await qdb.jobs.find_one_and_update(
        {"pid": {"$in": pids}, "status": "queued", "file_size": {"$gte": min_size, "$lte": max_size},
         "$or": [{"not_before": {"$exists": False}}, {"not_before": {"$lte": qdb.now()}}]},
        {"$set": {"status": "running", "stage": "starting", "progress": 0, "started_at": qdb.now(), "worker": worker}},
        sort=[("src_msg_id", ASCENDING)], return_document=ReturnDocument.AFTER)


def add_helper(client, on=True):
    entry = workers[client.me.id] = {"client": client, "on": on, "state": "ready", "files": 0, "bytes": 0}
    entry["task"] = asyncio.create_task(_help(client, entry), name=f"helper-{client.name}")
    log.info("Helper %s is connected (%s)%s", name_of(client), "bot, files up to 2 GB" if client.me.is_bot else
             "Premium account, files over 2 GB" if client.me.is_premium else "account WITHOUT Premium, files up to 2 GB", "" if on else ", paused")


def _state(client, entry, text):
    """What the helper does now, for the Helpers page. The log gets it when it changes."""
    if text != entry["state"]:
        entry["state"] = text
        if text != "working":  # the file has its own lines
            log.info("Helper %s: %s", name_of(client), text)


async def remove_helper(uid):
    """Stop this helper now. Its file goes back in the queue."""
    entry = workers.pop(uid, None)
    if not entry:
        return
    jobs = [e["job"] for e in auto_worker._running.values() if e["helper"] is entry["client"]]
    entry["task"].cancel()
    await asyncio.gather(entry["task"], return_exceptions=True)
    for job in jobs:
        if (await qdb.get_job(job["jid"]) or {}).get("status") == "running":  # not finished in the last moment
            await qdb.requeue(job["_id"])
    auto_worker.wake()
    log.info("Helper %s is removed", name_of(entry["client"]))


def big_helper():
    """Is there a helper that can upload files that are too big for bots?"""
    return any(e["on"] and e["client"].me.is_premium for e in workers.values())


async def server():
    """The server's storage, memory and processor, in words."""
    disk, memory = shutil.disk_usage("."), psutil.virtual_memory()
    return (f"{humanbytes(disk.free)} of {humanbytes(disk.total)} storage free, {humanbytes(memory.available)} of "
            f"{humanbytes(memory.total)} memory free, processor {await asyncio.to_thread(psutil.cpu_percent, 0.5):.0f}% busy")


async def _claim_for(client):
    if client.me.is_premium:  # only the files that no bot can take
        return await claim(name_of(client), PREMIUM_UPLOAD_LIMIT, BOT_UPLOAD_LIMIT + 1)
    return await claim(name_of(client), BOT_UPLOAD_LIMIT)


async def _help(client, entry):
    """The work of one helper."""
    allowed, told = None, False  # allowed: the Auto Rename job it has the rights for
    while workers.get(client.me.id) is entry:  # before Python 3.12, wait_for() can swallow the cancelling
        try:
            pipe = next((p for p in auto_worker._pipes if p.get("library") and p["enabled"]), None)
            if not entry["on"] or not pipe or await qdb.is_paused():
                _state(client, entry, "paused" if not entry["on"] else "nothing to do")
                await auto_worker._sleep_or_wake(5)
                continue
            if allowed != pipe["pid"]:
                if not client.me.is_bot:
                    await auto_worker._warm_peers(client)
                missing = await auto_worker.missing_rights({**pipe, "client": "bot"}, client)
                if missing:
                    _state(client, entry, "needs rights: " + ", ".join(missing))
                    if not told:
                        await auto_worker.tell(
                            pipe["owner_id"], f"⏸ <b>Helper {esc(name_of(client))} waits</b>\n\n<b>It needs:</b>\n"
                            + "\n".join(f"• {esc(m)}" for m in missing) + "\n\nIt starts by itself when it has them.")
                    told = True
                    await asyncio.sleep(RIGHTS_EVERY)
                    continue
                allowed, told = pipe["pid"], False
            async with auto_worker._starting:
                full = await auto_worker._server_full()
                job = None if full else await _claim_for(client)
            if not job:
                _state(client, entry, f"waits, the server's {full} is in use" if full else "nothing to do")
                await auto_worker._sleep_or_wake(15)
                continue
            _state(client, entry, "working")
            pause = await auto_worker._process_safely(job, client)
            if pause is None:  # an error: maybe the bot lost its rights
                allowed = None
                _state(client, entry, "waits 1 min after an error")
                await asyncio.sleep(60)  # a bot with a fault must not take one file after the other and fail them all
            elif not pause and (await qdb.get_job(job["jid"]) or {}).get("status") == "done":
                entry["files"] += 1
                entry["bytes"] += job["file_size"]
            elif pause:
                _state(client, entry, f"waits {pause // 60 + 1} min, Telegram or the full disk asks for it")
                await asyncio.sleep(pause)
        except Exception:
            log.exception("The helper %s had an error and starts again", client.name)
            await asyncio.sleep(10)
