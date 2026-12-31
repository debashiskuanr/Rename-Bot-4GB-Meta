"""One of the programs that only download and upload. The bot starts it (programs.py): python -m helper.mass_renamer.transfer

Orders, one line of JSON each:  {"n": 7, "size", "helper", "bbr", "session", "me", and "get": file ID, "to": [folder, name]
                                                                               or "put": path}, {"stop": 7}, {"forget": helper}
Answers:  {"n": 7, "at": bytes} while it runs, then one of "done": path or [id, parts, name], "wait": seconds, "error", "stopped"
"""
import asyncio
import json
import logging
import os
import signal
import sys
import threading
import time
from types import SimpleNamespace

from pyrogram.errors import FloodWait
from pyrogram.file_id import FileId

from config import API_HASH, API_ID
from helper.mass_renamer.fast import ACCOUNT_UPLOADS, BbrTCP, FastClient, has_bbr, name_of

log = logging.getLogger("helpers")

EVERY = 0.5  # seconds between two answers about the progress of a transfer

_clients = {}  # (Telegram ID, with bbr?) -> the task that connects this helper
_running = {}  # number of the transfer -> its task
_out = None


def _answer(n, **answer):
    _out.write(json.dumps({"n": n, **answer}) + "\n")
    _out.flush()


async def _connect(order):
    client = FastClient(f"transfer_{order['helper']}", api_id=API_ID, api_hash=API_HASH, in_memory=True, no_updates=True,
                        session_string=order["session"],
                        max_concurrent_transmissions=ACCOUNT_UPLOADS if order["me"]["is_premium"] else 1,
                        **({"protocol_factory": BbrTCP} if order["bbr"] else {}))
    await client.connect()
    client.me, client.fast = SimpleNamespace(id=order["helper"], **order["me"]), 2
    if order["bbr"]:
        log.info("Helper %s: %s", name_of(client), "sends with bbr" if has_bbr() else
                 "bbr is not available on this server, so it sends as before")
    return client


async def _client_of(order):
    key = order["helper"], order["bbr"]  # a switched helper gets new connections
    task = _clients.get(key)
    if not task:
        task = _clients[key] = asyncio.create_task(_connect(order))
    try:
        return await asyncio.shield(task)  # its other transfer may wait for it too
    except Exception:
        if _clients.get(key) is task:
            del _clients[key]  # the next transfer tries it again
        raise


async def _transfer(order):
    n, size, last = order["n"], order["size"], 0

    async def progress(at, _):
        nonlocal last
        if at == size or time.monotonic() - last >= EVERY:
            last = time.monotonic()
            _answer(n, at=at)

    try:
        client = await _client_of(order)
        if "get" in order:
            done = await client.handle_download((FileId.decode(order["get"]), *order["to"], False, size, progress, ()))
        else:
            file = await client.save_file(order["put"], progress=progress)
            done = [file.id, file.parts, file.name]
        _answer(n, done=done)
    except FloodWait as e:
        _answer(n, wait=e.value)
    except Exception as e:
        log.exception("A transfer of helper %s failed", order["helper"])
        _answer(n, error=f"{type(e).__name__}: {e}")


async def _stop(task):
    while not task.done():  # before Python 3.12, wait_for() can swallow the cancelling
        task.cancel()
        await asyncio.wait([task], timeout=0.5)


async def _forget(key):
    client = await _clients.pop(key)
    for session in [*client.media_sessions.values(), *client.sessions.values()]:
        await session.stop()
    await client.disconnect()


def _read(loop, orders):
    for line in sys.stdin.buffer:
        loop.call_soon_threadsafe(orders.put_nowait, json.loads(line))
    os._exit(0)  # the main program has ended or wants no more


async def main():
    orders = asyncio.Queue()
    threading.Thread(target=_read, args=(asyncio.get_running_loop(), orders), daemon=True).start()
    while True:
        order = await orders.get()
        if "stop" in order:
            if order["stop"] in _running:
                asyncio.create_task(_stop(_running[order["stop"]]))
        elif "forget" in order:
            for key in [key for key in _clients if key[0] == order["forget"]]:
                asyncio.create_task(_forget(key))
        else:
            n = order["n"]
            task = _running[n] = asyncio.create_task(_transfer(order))
            task.add_done_callback(lambda task, n=n: (_running.pop(n), task.cancelled() and _answer(n, stopped=True)))


if __name__ == "__main__":
    for number in signal.SIGINT, signal.SIGTERM:  # the bot stops first, and this program with it
        signal.signal(number, signal.SIG_IGN)
    _out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # so a print() somewhere can't get between the answers
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%d %b %H:%M:%S",
                        force=True)
    logging.getLogger("pyrogram").setLevel(logging.ERROR)
    asyncio.run(main())
