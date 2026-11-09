# helper/queue_db.py
"""Async MongoDB storage for the auto pipeline: pipelines, the job queue and worker state.

Collections
- pipelines: one document per source -> destination rule ("pid" is a short number for commands)
- jobs:      one document per source file ("jid" is a short number for commands)
- counters:  auto-increment numbers for pid / jid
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

MAX_ATTEMPTS = 3
ACTIVE = ("running",)
# Statuses a job can be in:
#   queued -> running -> done | failed | skipped | duplicate
STATUSES = ("queued", "running", "done", "failed", "skipped", "duplicate")

PIPELINE_DEFAULTS = {
    "enabled": True,
    "rename_mode": "clean",          # clean | keep
    "rename_template": "{name}",     # {name} = cleaned name, {original} = original name
    "metadata_text": None,           # None -> use the owner's /metadata text
    "caption_template": None,        # None -> use the owner's /set_caption
    "upload_as": "auto",             # auto | video | document
    "skip_duplicates": True,
}


def now():
    return datetime.now(timezone.utc)


async def ensure_indexes():
    await jobs.create_index([("pipeline_id", ASCENDING), ("src_chat", ASCENDING), ("src_msg_id", ASCENDING)], unique=True)
    await jobs.create_index([("status", ASCENDING), ("created_at", ASCENDING), ("src_msg_id", ASCENDING)])
    await jobs.create_index([("jid", ASCENDING)], unique=True)
    await jobs.create_index([("pipeline_id", ASCENDING), ("file_unique_id", ASCENDING), ("status", ASCENDING)])
    await pipelines.create_index([("pid", ASCENDING)], unique=True)
    await pipelines.create_index([("source_id", ASCENDING)])


async def next_number(name):
    doc = await counters.find_one_and_update(
        {"_id": name}, {"$inc": {"value": 1}}, upsert=True, return_document=ReturnDocument.AFTER
    )
    return doc["value"]


# ------------------------------------------------------------------ pipelines

async def create_pipeline(owner_id, name, client_kind, source, dest, last_msg_id=0):
    doc = dict(PIPELINE_DEFAULTS)
    doc.update({
        "pid": await next_number("pipeline"),
        "owner_id": owner_id,
        "name": name,
        "client": client_kind,          # "user" (premium session) or "bot"
        "source_id": source.id,
        "source_title": source.title,
        "dest_id": dest.id,
        "dest_title": dest.title,
        "last_msg_id": last_msg_id,     # newest source post seen; used to catch up after downtime
        "created_at": now(),
    })
    await pipelines.insert_one(doc)
    return doc


async def get_pipeline(pid):
    return await pipelines.find_one({"pid": int(pid)})


async def list_pipelines(owner_id=None):
    query = {} if owner_id is None else {"owner_id": owner_id}
    return await pipelines.find(query).sort("pid", ASCENDING).to_list(None)


async def update_pipeline(pid, **fields):
    await pipelines.update_one({"pid": int(pid)}, {"$set": fields})


async def delete_pipeline(pid):
    p = await get_pipeline(pid)
    if not p:
        return False
    await pipelines.delete_one({"_id": p["_id"]})
    await jobs.update_many({"pipeline_id": p["_id"], "status": "queued"}, {"$set": {"status": "skipped", "error": "pipeline deleted"}})
    return True


async def bump_last_msg_id(pipeline_id, msg_id):
    await pipelines.update_one({"_id": pipeline_id, "last_msg_id": {"$lt": msg_id}}, {"$set": {"last_msg_id": msg_id}})


# ------------------------------------------------------------------ jobs

async def enqueue(pipeline, message, media):
    """Queue one source post. Returns the job, or None if this post is already queued/processed."""
    status = "queued"
    if pipeline.get("skip_duplicates", True) and media.file_unique_id:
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
    }
    try:
        doc["jid"] = await next_number("job")
        await jobs.insert_one(doc)
    except DuplicateKeyError:
        return None
    await bump_last_msg_id(pipeline["_id"], message.id)
    return doc


async def claim_next():
    """Atomically take the oldest runnable job (source order is kept, so episodes stay in order)."""
    disabled = [p["_id"] for p in await pipelines.find({"enabled": False}, {"_id": 1}).to_list(None)]
    query = {
        "status": "queued",
        "pipeline_id": {"$nin": disabled},
        "$or": [{"not_before": {"$exists": False}}, {"not_before": {"$lte": now()}}],
    }
    return await jobs.find_one_and_update(
        query,
        {"$set": {"status": "running", "stage": "starting", "progress": 0, "started_at": now()}},
        sort=[("created_at", ASCENDING), ("src_msg_id", ASCENDING)],
        return_document=ReturnDocument.AFTER,
    )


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


async def reset_interrupted():
    """After a restart (e.g. a new Colab session) put jobs that were mid-way back in the queue."""
    res = await jobs.update_many({"status": "running"}, {"$set": {"status": "queued", "stage": None}, "$unset": {"not_before": ""}})
    return res.modified_count


async def counts(owner_id=None):
    match = {} if owner_id is None else {"owner_id": owner_id}
    result = {s: 0 for s in STATUSES}
    async for row in await jobs.aggregate([{"$match": match}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        result[row["_id"]] = row["n"]
    return result


async def find_jobs(status, limit=5, owner_id=None, newest_first=False):
    query = {"status": status}
    if owner_id is not None:
        query["owner_id"] = owner_id
    order = -1 if newest_first else 1
    return await jobs.find(query).sort([("created_at", order), ("src_msg_id", order)]).to_list(limit)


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


async def clear_failed(owner_id=None):
    query = {"status": "failed"}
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
