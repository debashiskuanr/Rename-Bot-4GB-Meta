"""The work of the helpers: each one takes its own file from the queue of the Mass Renamer. Premium accounts do the
files that are too big for bots, the bots do all others. A helper downloads its next file while it uploads the last one.
The file itself is done in helper/auto_worker.py."""
import asyncio
import logging
import shutil
from collections import deque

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
NEEDS_CPU = 85      # percent busy over the last 5 minutes, from then on the server needs more processor cores
AWS_TAKES = 5       # percent of the processor that AWS takes away over the last 5 minutes, then it slows the server down

_measured = deque(maxlen=6)  # the processor's times of the last 5 minutes, one look per minute

# Telegram ID -> {"client", "task", "on", "state": what it does, "files", "bytes": done since the start, "busy": files in
# work, "rests": why it takes no file now, "allowed": the Auto Rename job it has the rights for}
workers = {}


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
    entry = workers[client.me.id] = {"client": client, "on": on, "state": "ready", "files": 0, "bytes": 0,
                                     "busy": 0, "rests": None, "allowed": None}
    entry["task"] = asyncio.create_task(_help_twice(client, entry), name=f"helper-{client.name}")
    log.info("Helper %s is connected (%s)%s", name_of(client), "bot, files up to 2 GB" if client.me.is_bot else
             "Premium account, files over 2 GB" if client.me.is_premium else "account WITHOUT Premium, files up to 2 GB",
             ("", ", fast transfers", ", extra fast transfers", ", extra fast transfers in another program")[getattr(client, "fast", 0)]
             + ("" if on else ", paused"))


def _state(client, entry, text):
    """What the helper does now, for the Helpers page. The log gets it when it changes."""
    if text != entry["state"] and (text == "working" or not entry["busy"]):
        entry["state"] = text
        if text != "working":  # the file has its own lines
            log.info("Helper %s: %s", name_of(client), text)


async def _rest(client, entry, seconds, why):
    """This helper takes no file for a while. The one it still works on goes on."""
    entry["rests"] = why
    _state(client, entry, why)
    try:
        await asyncio.sleep(seconds)
    finally:
        entry["rests"] = None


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


def measure():
    """Note the processor's times. Called once a minute."""
    times = psutil.cpu_times()
    total = sum(times) - getattr(times, "guest", 0) - getattr(times, "guest_nice", 0)  # user and nice have these already
    taken = getattr(times, "steal", 0)
    _measured.append((total, total - times.idle - getattr(times, "iowait", 0) - taken, taken))


def load():
    """How busy the processor was in the last 5 minutes and how much of it AWS took away, in percent.
    None in the first 5 minutes."""
    if len(_measured) < _measured.maxlen:
        return None
    total, busy, taken = (new - old for old, new in zip(_measured[0], _measured[-1]))
    return busy * 100 / total, taken * 100 / total


def warning():
    """What the server has too little of, in words, or None."""
    busy, taken = load() or (0, 0)
    if taken >= AWS_TAKES:
        return (f"AWS slows the server down: it took away {taken:.0f}% of the processor in the last 5 minutes. "
                "Set the CPU credits to Unlimited, or use a server type without credits.")
    if busy >= NEEDS_CPU:
        return f"The server needs more CPU cores: the processor was {busy:.0f}% busy in the last 5 minutes."
    return None


async def _claim_for(client):
    if client.me.is_premium:  # only the files that no bot can take
        return await claim(name_of(client), PREMIUM_UPLOAD_LIMIT, BOT_UPLOAD_LIMIT + 1)
    return await claim(name_of(client), BOT_UPLOAD_LIMIT)


def _downloads(client):
    """Is this helper still downloading a file?"""
    return any(e["helper"] is client and e.get("stage") in (None, "downloading") for e in auto_worker._running.values())


async def _help_twice(client, entry):
    await asyncio.gather(_help(client, entry, True), _help(client, entry, False), return_exceptions=True)


async def _help(client, entry, first):
    """The work of one helper. It runs twice, so that one file is downloaded while the other is uploaded."""
    told = False
    while workers.get(client.me.id) is entry:  # before Python 3.12, wait_for() can swallow the cancelling
        try:
            pipe = next((p for p in auto_worker._pipes if p.get("library") and p["enabled"]), None)
            if not entry["on"] or not pipe or await qdb.is_paused():
                _state(client, entry, "paused" if not entry["on"] else "nothing to do")
                await auto_worker._sleep_or_wake(5)
                continue
            if entry["rests"]:
                _state(client, entry, entry["rests"])
                await asyncio.sleep(2)
                continue
            if entry["allowed"] != pipe["pid"]:
                if not first:  # one of the two asks for the rights
                    await asyncio.sleep(2)
                    continue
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
                entry["allowed"], told = pipe["pid"], False
            async with auto_worker._starting:
                downloads = _downloads(client)
                full = None if downloads else await auto_worker._server_full()
                job = None if downloads or full else await _claim_for(client)
            if downloads:
                await asyncio.sleep(2)
                continue
            if not job:
                _state(client, entry, f"waits, the server's {full} is in use" if full else "nothing to do")
                await auto_worker._sleep_or_wake(15)
                continue
            _state(client, entry, "working")
            entry["busy"] += 1
            try:
                pause = await auto_worker._process_safely(job, client)
            finally:
                entry["busy"] -= 1
            if pause is None:  # an error: maybe the bot lost its rights
                entry["allowed"] = None
                await _rest(client, entry, 60, "waits 1 min after an error")  # a bot with a fault must not fail one file after the other
            elif not pause and (await qdb.get_job(job["jid"]) or {}).get("status") == "done":
                entry["files"] += 1
                entry["bytes"] += job["file_size"]
            elif pause:
                await _rest(client, entry, pause, f"waits {pause // 60 + 1} min, Telegram or the full disk asks for it")
        except Exception:
            log.exception("The helper %s had an error and starts again", client.name)
            await asyncio.sleep(10)
