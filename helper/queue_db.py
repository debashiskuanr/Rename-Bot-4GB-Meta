# helper/queue_db.py
"""Async MongoDB storage for Auto Rename: the user's Auto Rename jobs, the file queue and worker state.

Collections
- pipelines: one document per Auto Rename job of a user ("pid" is its short number)
- jobs:      one document per source file ("jid" is a short number for commands)
- counters:  auto-increment numbers for pid / jid
- helpers:   the helper bots and accounts, with their login
- state:     worker state that must survive restarts (paused flag)
"""
from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING, AsyncMongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

from config import DATABASE_NAME, DATABASE_URL

_client = AsyncMongoClient(DATABASE_URL, tz_aware=True)
_db = _client[DATABASE_NAME or "renameBot"]
pipelines = _db["pipelines"]
jobs = _db["jobs"]
counters = _db["counters"]
state = _db["state"]
helpers = _db["helpers"]

MAX_ATTEMPTS = 3
ACTIVE = ("running",)
# Statuses a job can be in:
#   queued -> running -> done | failed | skipped | duplicate | left (forwarded: its file can't be replaced)
STATUSES = ("queued", "running", "done", "failed", "skipped", "duplicate", "left")

PIPELINE_DEFAULTS = {
    "enabled": False,                # the user presses Start after checking the settings
    "mode": "dest",                  # dest: upload to another channel | replace: change the file in the source post
    "rename_mode": "smart",          # smart (as AI rename) | clean | keep
    "name_format": None,             # for smart. None -> the owner's format from Settings
    "rename_template": "{name}",     # for clean. {name} = cleaned name, {original} = original name
    "name_tag": None,                # None -> the owner's tag from Settings, "" -> no tag
    "ai_listen": False,              # may the AI listen when nothing else tells the language?
    "metadata_text": None,           # None -> use the owner's /metadata text
    "caption_template": None,        # None -> use the owner's /set_caption
    "upload_as": "auto",             # auto | video | document
    "videos_only": False,
    "min_size": 0,                   # bytes, 0 = no limit
    "max_size": 0,
    "only_words": [],
    "skip_words": [],
    "backup_id": None,               # the original is copied there before it is replaced or deleted
    "backup_title": None,
    "delete_source": False,          # for "dest": delete the source post after the upload
    "skip_duplicates": True,         # for "dest"
}


def now():
    return datetime.now(timezone.utc)


async def ensure_indexes():
    await jobs.create_index([("pipeline_id", ASCENDING), ("src_chat", ASCENDING), ("src_msg_id", ASCENDING)], unique=True)
    await jobs.create_index([("status", ASCENDING), ("created_at", ASCENDING), ("src_msg_id", ASCENDING)])
    await jobs.create_index([("pipeline_id", ASCENDING), ("status", ASCENDING), ("src_msg_id", ASCENDING)])
    await jobs.create_index([("jid", ASCENDING)], unique=True)
    await jobs.create_index([("pipeline_id", ASCENDING), ("file_unique_id", ASCENDING), ("status", ASCENDING)])
    await pipelines.create_index([("pid", ASCENDING)], unique=True)
    await pipelines.create_index([("source_id", ASCENDING)])


async def upgrade_old_pipelines():
    """Pipelines from before Auto Rename go on as they were: cleaned names, without the tag."""
    old = {"mode": {"$exists": False}}
    await pipelines.update_many({**old, "last_msg_id": 0}, {"$set": {"last_msg_id": None}})
    await pipelines.update_many(old, {"$set": {"mode": "dest", "name_tag": ""}})


async def next_number(name):
    doc = await counters.find_one_and_update(
        {"_id": name}, {"$inc": {"value": 1}}, upsert=True, return_document=ReturnDocument.AFTER
    )
    return doc["value"]


# ------------------------------------------------------------------ pipelines

async def create_pipeline(owner_id, **fields):
    """fields: client ("user" = premium account, or "bot"), source_id, source_title, mode, dest_id, dest_title,
    last_msg_id (the last source post that was read; None = start with the first new one)."""
    doc = {**PIPELINE_DEFAULTS, **fields, "pid": await next_number("pipeline"), "owner_id": owner_id, "created_at": now()}
    await pipelines.insert_one(doc)
    return doc


async def get_pipeline(pid):
    doc = await pipelines.find_one({"pid": int(pid)})
    return doc and {**PIPELINE_DEFAULTS, **doc}


async def list_pipelines(owner_id=None):
    query = {} if owner_id is None else {"owner_id": owner_id}
    return [{**PIPELINE_DEFAULTS, **doc} for doc in await pipelines.find(query).sort("pid", ASCENDING).to_list(None)]


async def update_pipeline(pid, **fields):
    await pipelines.update_one({"pid": int(pid)}, {"$set": fields})


async def delete_pipeline(pid):
    p = await get_pipeline(pid)
    if not p:
        return False
    await pipelines.delete_one({"_id": p["_id"]})
    await skip_deleted()
    return True


async def skip_deleted():
    """Files of deleted pipelines never get their turn again: take them out of the queue and off the failed list."""
    open_jobs = {"status": {"$in": ["queued", "failed"]}}
    gone = set(await jobs.distinct("pipeline_id", open_jobs)) - set(await pipelines.distinct("_id"))
    if gone:
        await jobs.update_many({**open_jobs, "pipeline_id": {"$in": list(gone)}},
                               {"$set": {"status": "skipped", "error": "pipeline deleted"}})


async def set_last_read(pipeline_id, msg_id):
    await pipelines.update_one({"_id": pipeline_id}, {"$max": {"last_msg_id": msg_id}})


# ------------------------------------------------------------------ jobs

async def enqueue(pipeline, message, media, status="queued", **extra):
    """Queue one source post. Returns the job, or None if this post is already queued/processed.
    extra: new_name, new_caption and poster (a link), when they are known already."""
    if pipeline["mode"] == "dest" and pipeline["skip_duplicates"] and media.file_unique_id:
        seen = await jobs.find_one({
            "pipeline_id": pipeline["_id"], "file_unique_id": media.file_unique_id,
            "status": {"$in": ["queued", "running", "done"]},
        })
        if seen:
            status = "duplicate"
    doc = {
        "pipeline_id": pipeline["_id"],
        "pid": pipeline["pid"],
        "owner_id": pipeline["owner_id"],
        "src_chat": message.chat.id,
        "src_msg_id": message.id,
        "file_unique_id": media.file_unique_id,
        "file_name": getattr(media, "file_name", None) or "",
        "file_size": getattr(media, "file_size", 0) or 0,
        "status": status,
        "attempts": 0,
        "created_at": now(),
        **extra,
    }
    try:
        doc["jid"] = await next_number("job")
        await jobs.insert_one(doc)
    except DuplicateKeyError:
        return None
    return doc


async def waiting(pid, **size):
    """How many files of this size wait in the queue of a pipeline, for example waiting(1, **{"$gt": 2_000_000_000})."""
    return await jobs.count_documents({"pid": pid, "status": "queued", "file_size": size})


async def claim_library(worker, max_size, min_size=0, **match):
    """Take the next file of the Library (or of the pipelines that match). Its post is there already, so the files need no order: one that
    waits for its next try holds up nobody. Taking it is one step in the database, so no two bots get the same file."""
    pids = await pipelines.distinct("pid", {"enabled": True, "library": True, **match})
    return await jobs.find_one_and_update(
        {"pid": {"$in": pids}, "status": "queued", "file_size": {"$gte": min_size, "$lte": max_size},
         "$or": [{"not_before": {"$exists": False}}, {"not_before": {"$lte": now()}}]},
        {"$set": {"status": "running", "stage": "starting", "progress": 0, "started_at": now(), "worker": worker}},
        sort=[("src_msg_id", ASCENDING)], return_document=ReturnDocument.AFTER)


async def claim_next(bot_limit, user_limit):
    """Take the next file. The pipelines take turns; in each one the files go by post number, so while a failed
    file waits for its next try, the ones after it wait too and episodes stay in order."""
    for p in await pipelines.find({"enabled": True}).sort("served_at", ASCENDING).to_list(None):
        if p.get("library"):  # the helper bots take these files too
            job = await claim_library("main", user_limit if p["client"] == "user" else bot_limit, pid=p["pid"])
            if job:
                await pipelines.update_one({"_id": p["_id"]}, {"$set": {"served_at": now()}})
                return job
            continue
        job = await jobs.find_one({"pipeline_id": p["_id"], "status": "queued"}, sort=[("src_msg_id", ASCENDING)])
        if not job or job.get("not_before", now()) > now():
            continue
        await pipelines.update_one({"_id": p["_id"]}, {"$set": {"served_at": now()}})
        job = await jobs.find_one_and_update(
            {"_id": job["_id"], "status": "queued"},
            {"$set": {"status": "running", "stage": "starting", "progress": 0, "started_at": now()}},
            return_document=ReturnDocument.AFTER,
        )
        if job:
            return job


async def set_stage(job_id, stage, progress=None, **extra):
    fields = {"stage": stage, **extra}
    if progress is not None:
        fields["progress"] = round(progress, 1)
    await jobs.update_one({"_id": job_id}, {"$set": fields})


async def finish(job_id, dest_msg_id, final_name, warning=None):
    await jobs.update_one({"_id": job_id}, {"$set": {
        "status": "done", "dest_msg_id": dest_msg_id, "final_name": final_name,
        "warning": warning, "finished_at": now(), "stage": "done", "progress": 100,
    }})


async def fail(job, error, retry=True):
    """Retry later with a growing delay, or mark failed after MAX_ATTEMPTS. Returns True if final."""
    attempts = job.get("attempts", 0) + 1
    if retry and attempts < MAX_ATTEMPTS:
        delay = timedelta(minutes=2 * attempts)
        await jobs.update_one({"_id": job["_id"]}, {"$set": {
            "status": "queued", "attempts": attempts, "error": error, "not_before": now() + delay, "stage": None,
        }})
        return False
    await jobs.update_one({"_id": job["_id"]}, {"$set": {
        "status": "failed", "attempts": attempts, "error": error, "finished_at": now(), "stage": None,
    }})
    return True


async def requeue(job_id, delay_seconds=0, count_attempt=False):
    update = {"$set": {"status": "queued", "stage": None, "not_before": now() + timedelta(seconds=delay_seconds)}}
    if count_attempt:
        update["$inc"] = {"attempts": 1}
    await jobs.update_one({"_id": job_id}, update)


async def mark(job_id, status, error=None):
    await jobs.update_one({"_id": job_id}, {"$set": {"status": status, "error": error, "finished_at": now(), "stage": None}})


async def reset_interrupted(busy=()):
    """After a restart (e.g. a new Colab session) put jobs that were mid-way back in the queue.
    busy: the numbers of the jobs that a helper bot is working on right now."""
    res = await jobs.update_many({"status": "running", "jid": {"$nin": list(busy)}}, {"$set": {"status": "queued", "stage": None}, "$unset": {"not_before": ""}})
    return res.modified_count


async def counts(**match):
    """How many files there are per status, for example counts(owner_id=...) or counts(pid=...)."""
    result = {s: 0 for s in STATUSES}
    async for row in await jobs.aggregate([{"$match": match}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        result[row["_id"]] = row["n"]
    return result


async def find_jobs(status, limit=5, newest_first=False, **match):
    order = [("finished_at", -1), ("jid", -1)] if newest_first else [("src_msg_id", 1)]
    return await jobs.find({"status": status, **match}).sort(order).to_list(limit)


async def get_job(jid):
    return await jobs.find_one({"jid": int(jid)})


async def retry_failed(jid=None, owner_id=None):
    query = {"status": "failed"}
    if jid is not None:
        query["jid"] = int(jid)
    if owner_id is not None:
        query["owner_id"] = owner_id
    res = await jobs.update_many(query, {"$set": {"status": "queued", "attempts": 0, "error": None}, "$unset": {"not_before": ""}})
    return res.modified_count


async def clear(status, owner_id=None):
    """Take the files with this status (failed or left) off the list."""
    query = {"status": status}
    if owner_id is not None:
        query["owner_id"] = owner_id
    res = await jobs.update_many(query, {"$set": {"status": "skipped"}})
    return res.modified_count


# ------------------------------------------------------------------ worker state

async def is_paused():
    doc = await state.find_one({"_id": "worker"})
    return bool(doc and doc.get("paused"))


async def set_paused(paused):
    await state.update_one({"_id": "worker"}, {"$set": {"paused": bool(paused)}}, upsert=True)
