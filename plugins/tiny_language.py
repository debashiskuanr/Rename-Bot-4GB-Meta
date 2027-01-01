"""The button "TinyASR Lang Detect" under a file."""
import html
import logging
import time

from pyrogram import Client, filters
from pyrogram.types import ReplyParameters

from helper.ffmpeg import stream_link
from helper.media_tools import probe
from helper.menus import sent_file
from helper.tiny_language import tiny_detect_languages

HOW = {"sure": "✅ Sure", "likely": "☑️ Most likely", "unsure": "❔ Not sure, better try 🌐 AI Lᴀɴɢ Dᴇᴛᴇᴄᴛ"}


@Client.on_callback_query(filters.regex("^tiny_detect_language$"))
async def tiny_detect_language(bot, update):
    await update.answer("TinyASR is listening, please wait...")
    message = await sent_file(bot, update.message)
    if not message:
        return
    ms = await update.message.answer("<b>🎧 Reading The File...</b>", reply_parameters=ReplyParameters(message_id=message.id))
    started = time.time()
    try:
        source = stream_link(message)
        info = await probe(source)
        if not any(s["type"] == "audio" for s in info["streams"]):
            return await ms.edit("<b>❌ No audio track found in this file.</b>")

        async def tell(parts):
            await ms.edit(f"<b>🚀 TinyASR Is Listening To {parts} Parts Of The File...</b>")
        answers, parts = await tiny_detect_languages(source, info, tell)
    except Exception as e:
        logging.exception("TinyASR could not detect the language")
        return await ms.edit(f"<b>❌ Error while detecting language:</b>\n<code>{html.escape(str(e))}</code>")
    lines = ["<b>🚀 Language By TinyASR:</b>", ""]
    for n, answer in enumerate(answers, 1):
        if answer:
            name, how, votes, everything, certainty = answer
            lines.append(f"▫️ <b>Audio Track {n}:</b> {html.escape(name)} ({certainty:.0%})")
            lines.append(f"      {HOW[how]}, {votes} of {everything} votes")
        else:
            lines.append(f"▫️ <b>Audio Track {n}:</b> No clear language found")
    lines.append(f"\n⏱ <b>Total time:</b> {int(time.time() - started)}s, {parts} parts heard")
    await ms.edit("\n".join(lines))
