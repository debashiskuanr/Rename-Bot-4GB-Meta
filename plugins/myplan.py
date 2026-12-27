# plugins\myplan.py
import time, datetime
from pyrogram import Client, filters
from helper.database import find_one, used_limit
from helper.database import daily as daily_
from datetime import datetime
from datetime import date as date_
from helper.progress import humanbytes
from helper.database import daily as daily_
from helper.date import check_expi
from helper.database import uploadlimit, usertype
from helper.menus import STYLE, keyboard, show




def plan_page(person):
    used_ = find_one(person.id)
    daily = used_["daily"]
    expi = daily - \
        int(time.mktime(time.strptime(str(date_.today()), '%Y-%m-%d')))
    if expi != 0:
        today = date_.today()
        pattern = '%Y-%m-%d'
        epcho = int(time.mktime(time.strptime(str(today), pattern)))
        daily_(person.id, epcho)
        used_limit(person.id, 0)
    _newus = find_one(person.id)
    used = _newus["used_limit"]
    limit = _newus["uploadlimit"]
    remain = int(limit) - int(used)
    user = _newus["usertype"]
    ends = _newus["prexdate"]
    if ends:
        pre_check = check_expi(ends)
        if pre_check == False:
            uploadlimit(person.id, 2147483652)
            usertype(person.id, "Free")
    if ends == None:
        text = f"<b>User ID :</b> <code>{person.id}</code> \n<b>Name :</b> {person.mention} \n\n<b>🏷 Plan :</b> {user} \n\n✓ Upload 2GB Files \n✓ Daily Upload : {humanbytes(limit)} \n✓ Today Used : {humanbytes(used)} \n✓ Remain : {humanbytes(remain)} \n✓ Timeout : 2 Minutes \n✓ Parallel process : Unlimited \n✓ Time Gap : Yes \n\n<b>Validity :</b> Lifetime"
    else:
        normal_date = datetime.fromtimestamp(ends).strftime('%Y-%m-%d')
        text = f"<b>User ID :</b> <code>{person.id}</code> \n<b>Name :</b> {person.mention} \n\n<b>🏷 Plan :</b> {user} \n\n✓ High Priority \n✓ Upload 4GB Files \n✓ Daily Upload : {humanbytes(limit)} \n✓ Today Used : {humanbytes(used)} \n✓ Remain : {humanbytes(remain)} \n✓ Timeout : 0 Second \n✓ Parallel process : Unlimited \n✓ Time Gap : Yes \n\n<b>Your Plan Ends On :</b> {normal_date}"

    return text, keyboard(
        [] if ends and check_expi(ends) else [("💳 Upgrade", "upgrade")],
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
