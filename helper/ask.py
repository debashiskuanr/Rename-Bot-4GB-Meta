# helper\ask.py
"""Small replacement for pyromod's ``Client.ask()``.

Kurigram has no built-in conversation helper, and the ``pyromod`` package
depends on the official ``pyrogram`` distribution, which would overwrite
kurigram's files (both install the ``pyrogram`` module). This helper covers
the one way the bot uses ``ask()``: send a prompt and wait for the next
matching message in that chat.
"""
import asyncio

from pyrogram import Client, StopPropagation
from pyrogram import filters as f
from pyrogram.handlers import MessageHandler

# Plugin handlers live in group 0, so this group runs first and the answer
# is not also processed as a regular message.
ASK_HANDLER_GROUP = -1

_open = {}  # chat ID -> the question still waiting for an answer there


class AskCancelled(Exception):
    """The user pressed a button instead of answering."""


def cancel_ask(chat_id):
    future = _open.pop(chat_id, None)
    if future and not future.done():
        future.set_exception(AskCancelled())


async def ask(client: Client, chat_id: int, text: str, filters=None, timeout: float | None = None, **kwargs):
    """Send ``text`` to ``chat_id`` and return the next incoming message there that matches ``filters``.

    Extra keyword arguments are passed to ``client.send_message``.
    Raises ``asyncio.TimeoutError`` if no answer arrives within ``timeout`` seconds,
    ``AskCancelled`` if the user presses a button instead.
    """
    future = asyncio.get_running_loop().create_future()

    async def on_answer(_, message):
        if future.done():
            return  # Already answered (or timed out): let other handlers process it.
        future.set_result(message)
        raise StopPropagation

    answer_filter = f.chat(chat_id) & f.incoming
    if filters is not None:
        answer_filter = answer_filter & filters

    handler = MessageHandler(on_answer, answer_filter)
    client.add_handler(handler, ASK_HANDLER_GROUP)
    _open[chat_id] = future
    try:
        await client.send_message(chat_id, text, **kwargs)
        return await asyncio.wait_for(future, timeout)
    finally:
        client.remove_handler(handler, ASK_HANDLER_GROUP)
        if _open.get(chat_id) is future:
            del _open[chat_id]
