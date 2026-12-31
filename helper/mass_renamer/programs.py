"""The transfers of the 🧩 helpers run in programs of their own: one Python program uses only one processor core, and all
transfers together need more. The main program still gives out the files and does all other work. Here it only tells
another program "download this" or "upload that" (transfer.py) and waits for the answer.

They talk in lines of JSON over stdin and stdout. A program starts with its first transfer and ends when the main program
closes its stdin, also when the main program crashes."""
import asyncio
import itertools
import json
import logging
import sys
from asyncio.subprocess import PIPE

from pyrogram.errors import FloodWait

log = logging.getLogger("helpers")

PROGRAMS = 3   # one processor core is left for the main program and ffmpeg
TRIES = 2      # programs for a transfer whose program ends by accident
STOP_TIME = 10  # seconds for a transfer to close its file, or for a program to end

_programs = []
_numbers = itertools.count(1)


class Ended(Exception):
    """The programs end by themselves, so the main program must do this transfer."""


class _Program:
    def __init__(self):
        self.helpers = set()  # their Telegram IDs; a helper always gets the same program, where it is connected already
        self.process = None
        self.starting = asyncio.Lock()
        self.answers = {}     # number of the transfer -> the answers about it

    async def start(self):
        async with self.starting:
            if not self.process:
                self.process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "helper.mass_renamer.transfer", stdin=PIPE, stdout=PIPE)
                self.reader = asyncio.create_task(self._read(self.process), name="transfer-program")
                log.info("Program %s for transfers has started (process %s)", _programs.index(self) + 1, self.process.pid)

    async def _read(self, process):
        async for line in process.stdout:
            answer = json.loads(line)
            if answer["n"] in self.answers:
                self.answers[answer["n"]].put_nowait(answer)
        self.process = None
        for answers in self.answers.values():
            answers.put_nowait({"ended": True})
        if self in _programs:
            log.error("Program %s for transfers has ended by accident, %s transfer(s) begin again",
                      _programs.index(self) + 1, len(self.answers))
        await process.wait()

    def send(self, **order):
        if self.process:
            self.process.stdin.write(json.dumps(order).encode() + b"\n")


def _program_of(uid):
    program = next((p for p in _programs if uid in p.helpers), None)
    if not program:
        if len(_programs) < PROGRAMS:
            _programs.append(_Program())
        program = min(_programs, key=lambda p: len(p.helpers))
        program.helpers.add(uid)
    return program


async def transfer(client, size, progress, progress_args=(), **what):
    """Let another program do a download or an upload for this helper. Returns its answer. what: see transfer.py"""
    me = client.me
    what.update(size=size, helper=me.id, session=await client.export_session_string(),
                me={"username": me.username, "first_name": me.first_name, "is_premium": me.is_premium})
    program = _program_of(me.id)
    for _ in range(TRIES):
        await program.start()
        n, answers = next(_numbers), asyncio.Queue()
        program.answers[n] = answers
        program.send(n=n, **what)
        try:
            while "at" in (answer := await answers.get()):
                if progress:
                    await progress(answer["at"], size, *progress_args)
        except BaseException:  # the helper is removed, or the admin skips the file. Its folder is deleted next
            program.send(stop=n)
            try:
                await asyncio.wait_for(_last(answers), STOP_TIME)
            except asyncio.TimeoutError:
                log.warning("A transfer of helper %s did not stop in time", me.id)
            raise
        finally:
            del program.answers[n]
        if "wait" in answer:
            raise FloodWait(answer["wait"])
        if "lost" in answer:
            raise ConnectionError(answer["lost"])
        if "error" in answer:
            raise RuntimeError(answer["error"])
        if "done" in answer:
            return answer["done"]
    raise Ended


async def _last(answers):
    while "at" in await answers.get():
        pass


def forget(uid):
    """This helper is removed: its program closes its connections."""
    for program in _programs:
        if uid in program.helpers:
            program.helpers.discard(uid)
            program.send(forget=uid)


async def stop():
    programs, _programs[:] = list(_programs), []
    processes = [program.process for program in programs if program.process]
    for process in processes:
        process.stdin.close()
    for process in processes:
        try:
            await asyncio.wait_for(process.wait(), STOP_TIME)
        except asyncio.TimeoutError:
            process.kill()
