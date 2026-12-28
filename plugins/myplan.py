# plugins\myplan.py
from pyrogram import Client, filters
from helper.database import end_plan, find_one, new_day
from datetime import datetime
from helper.progress import humanbytes
from helper.menus import PLAN_ENDED, STYLE, keyboard, show




def plan_page(person):
    ended = end_plan(person.id)
    new_day(person.id)
    _newus = find_one(person.id)
    used = int(_newus["used_limit"])
    limit = int(_newus["uploadlimit"])
    limit, used, remain = (humanbytes(size) or "0 B" for size in (limit, used, max(0, limit - used)))
    user = _newus["usertype"]
    ends = _newus["prexdate"]
    if ends == None:
        text = f"<b>User ID :</b> <code>{person.id}</code> \n<b>Name :</b> {person.mention} \n\n<b>🏷 Plan :</b> {user} \n\n✓ Upload 2GB Files \n✓ Daily Upload : {limit} \n✓ Today Used : {used} \n✓ Remain : {remain} \n✓ Timeout : 2 Minutes \n✓ Parallel process : Unlimited \n✓ Time Gap : Yes \n\n<b>Validity :</b> Lifetime"
    else:
        normal_date = datetime.fromtimestamp(ends).strftime('%Y-%m-%d')
        text = f"<b>User ID :</b> <code>{person.id}</code> \n<b>Name :</b> {person.mention} \n\n<b>🏷 Plan :</b> {user} \n\n✓ High Priority \n✓ Upload 4GB Files \n✓ Daily Upload : {limit} \n✓ Today Used : {used} \n✓ Remain : {remain} \n✓ Timeout : 0 Second \n✓ Parallel process : Unlimited \n✓ Time Gap : Yes \n\n<b>Your Plan Ends On :</b> {normal_date}"
    if ended:
        text = PLAN_ENDED.format(ended) + "\n\n" + text

    return text, keyboard(
        [] if ends else [("💳 Upgrade", "upgrade")],
        [("🔙 Settings", "settings"), ("✖️ Close", "cancel")],
    )


@Client.on_message(filters.private & filters.command(["myplan"]))
async def start(client, message):
    text, buttons = plan_page(message.from_user)
    await message.reply(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.regex("^myplan$"))
async def open_plan(bot, query):
    await query.answer()
    await show(query.message, *plan_page(query.from_user))
