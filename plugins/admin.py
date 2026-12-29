# plugins\admin.py
from pyrogram.types import (InlineKeyboardButton, InlineKeyboardMarkup)
from config import *
from pyrogram import Client, filters
from helper.date import add_date
from helper.database import uploadlimit, usertype, used_limit, addpre, addpredata, find_one
from helper.menus import STYLE, ask, esc, keyboard, show
from helper.progress import humanbytes


ADMIN_PAGE = ("<b>🔐 Admin Panel</b>", keyboard(
    [("⚡ Auto Rename", "ar"), ("📋 Queue", "q:show")],
    [("📚 Library", "lib"), ("🤖 Helpers", "hl")],
    [("👥 Stats", "users"), ("💎 Manage User", "user_ask")],
    [("📢 Broadcast", "bc_ask"), ("🔁 Restart", "restart_ask")],
    [("🏠 Home", "home")],
))


@Client.on_message(filters.private & filters.user(ADMINS) & filters.command(["admin_cmds"]))
async def admincm(bot, message):
    text, buttons = ADMIN_PAGE
    await message.answer(text, reply_markup=buttons, **STYLE)


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^admin$"))
async def admin_panel(bot, query):
    await query.answer()
    await show(query.message, *ADMIN_PAGE)





@Client.on_message(filters.private & filters.user(ADMINS) & filters.command(["warn"]))
async def warn(c, m):
    parts = m.text.split(None, 2)
    if len(parts) < 3 or not parts[1].isdigit():
        return await m.reply_text("⚠️ Please give a user ID and a text.\nExample: `/warn 123456789 Please stop`")
    try:
        await c.send_message(chat_id=int(parts[1]), text=parts[2])
    except Exception as e:
        return await m.reply_text(f"❌ Not sent: {e}")
    await m.reply_text("✅ User notified.")
            
            

@Client.on_message(filters.private & filters.user(ADMINS) & filters.command(["addpremium"]))
async def buypremium(bot, message):
    print("📌Add premium Command.", message)
    # Split by spaces (all parts)
    parts = message.text.strip().split()
    print(f"Parts lenth {len(parts)} :: \n {parts}")

    if len(parts) < 2:
        await message.reply_text(
            "⚠️ Please provide a user ID.\nExample: `/addpremium 123456789`"
        )
        return
    elif len(parts) > 2:
        await message.reply_text(
            "⚠️ Please provide One user ID at a time.\nExample: `/addpremium 123456789`"
        )
        return
    else:
        user_id = parts[1]
        # Check if it's a valid number
        if not user_id.isdigit():
            await message.reply_text(
                "❌ Invalid user ID format.\nPlease provide only numeric user ID.\nExample: `/addpremium 123456789`"
            )
            return
    
    try:
        user_id = int(parts[1])
        user_data = find_one(user_id)
        if user_data:
            user = await bot.get_users(user_id)
            print("User fetched successfully:", user.first_name)
        else:
            await message.reply_text(
                "❌ Invalid or unreachable user ID.\n"
                "This user has not started the bot yet.\n\n"
                "Ask them to send /start to the bot first."
            )
            return
    except Exception as e:
        await message.reply_text(f"⚠️ Error checking user ID: `{e}`")
        return

    button = InlineKeyboardMarkup([
        [InlineKeyboardButton("🪙 Basic", callback_data="vip1"),
        InlineKeyboardButton("⚡ Standard", callback_data="vip2")],
        [InlineKeyboardButton("💎 Pro", callback_data="vip3")],
        [InlineKeyboardButton("✖️ Cancel ✖️",callback_data = "cancel")]
        ])
        
    await message.reply_text(f"🦋 Select Plan To Upgrade...\n For user : [{user.first_name}](tg://user?id={user.id}) ", reply_markup=button)
    
    

@Client.on_message((filters.channel | filters.private) & filters.user(ADMINS) & filters.command(["ceasepower"]))
async def ceasepremium(bot, message):
    button = InlineKeyboardMarkup([
        [InlineKeyboardButton("Limit 1GB", callback_data="cp1"),
        InlineKeyboardButton("All Power Cease", callback_data="cp2")],
        [InlineKeyboardButton("✖️ Cancel ✖️",callback_data = "cancel")]
        ])
	
    await message.reply_text("😁 Power Cease Mode...", reply_markup=button)



@Client.on_message((filters.channel | filters.private) & filters.user(ADMINS) & filters.command(["resetpower"]))
async def resetpower(bot, message):
    button = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Yes",callback_data = "dft"),
        InlineKeyboardButton("❌ No",callback_data = "cancel")]
        ])
        
    await message.reply_text(text=f"Do You Really Want To Reset Daily Limit To Default Data Limit 2GB ?", reply_markup=button)
    
    

# button: (daily limit in bytes, plan name, answer to the admin, message to the user)
CONTACT = "\n\n<b>Contact Admin :</b> @FilmyswapOfficial"
PLANS = {
    "vip1": (21474836500, "🪙 Basic", "Added Successfully To Premium Upload Limit 20 GB",
             "You Are Upgraded To <b>🪙 Basic</b>. Check Your Plan Here /myplan"),
    "vip2": (53687091200, "⚡ Standard", "Added Successfully To Premium Upload Limit 50 GB",
             "You Are Upgraded To <b>⚡ Standard</b>. Check Your Plan Here /myplan"),
    "vip3": (107374182400, "💎 Pro", "Added Successfully To Premium Upload Limit 100 GB",
             "You Are Upgraded To <b>💎 Pro</b>. Check Your Plan Here /myplan"),
    "cp1": (2147483652, "⚠️ Account Downgraded", "Added Successfully To Upload Limit 2GB",
            "You Are Downgraded To Cease <b>Limit 2GB</b>. Check Your Plan Here /myplan" + CONTACT),
    "cp2": (0, "⚠️ Account Downgraded", "Added Successfully To Upload Limit 0GB",
            "You Are Downgraded To Cease <b>Limit 0GB</b>. Check Your Plan Here /myplan" + CONTACT),
    "dft": (2147483652, "🆓 Free", "Daily Data Limit Has Been Reset Successfully.\n\nThis Account Has Default 2GB Remaining Capacity",
            "Your Daily Data Limit Has Been Reset Successfully. Check Your Plan Here /myplan" + CONTACT),
}


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^(vip1|vip2|vip3|cp1|cp2|dft)(?::(\d+))?$"))
async def set_plan(bot, query):
    """The user ID is in the button, or in the /addpremium, /ceasepower or /resetpower command it belongs to."""
    plan, user_id = query.matches[0].groups()
    if not user_id:
        user_id = query.message.reply_to_message.text.split()[-1]
        if not user_id.isdigit():
            return await query.answer("Add the user's ID to the command, for example: /ceasepower 123456789", show_alert=True)
    await query.answer()
    user_id = int(user_id)
    limit, name, done, note = PLANS[plan]
    uploadlimit(user_id, limit)
    usertype(user_id, name)
    if plan.startswith("vip"):
        addpre(user_id)
    else:
        addpredata(user_id)  # not a paid plan
    if plan == "dft":
        used_limit(user_id, 0)
    await show(query.message, done, keyboard([("🔙 Back", f"user:{user_id}")]))
    await bot.send_message(user_id, "Hey Dear \n\n" + note)


# ------------------------------------------------------------------ "Manage User" pages

def user_page(user_id):
    user = find_one(user_id)
    if not user or "usertype" not in user:
        return "❌ This user has not started the bot yet.", keyboard([("🔍 Another User", "user_ask"), ("🔙 Admin", "admin")])
    text = (
        f"<b>💎 User</b> <a href='tg://user?id={user_id}'>{user_id}</a>\n\n"
        f"<b>Plan:</b> {esc(user['usertype'])}\n"
        f"<b>Daily limit:</b> {humanbytes(user['uploadlimit']) or '0 B'}\n"
        f"<b>Used today:</b> {humanbytes(user['used_limit']) or '0 B'}"
    )
    return text, keyboard(
        [("🪙 Basic", f"vip1:{user_id}"), ("⚡ Standard", f"vip2:{user_id}"), ("💎 Pro", f"vip3:{user_id}")],
        [("⬇️ Limit 2GB", f"cp1:{user_id}"), ("⛔ Limit 0GB", f"cp2:{user_id}")],
        [("♻️ Reset To Free", f"dft:{user_id}"), ("✉️ Message", f"msg:{user_id}")],
        [("🔍 Another User", "user_ask"), ("🔙 Admin", "admin")],
    )


@Client.on_callback_query(filters.user(ADMINS) & filters.regex("^user_ask$"))
async def ask_user_id(bot, query):
    await query.answer()

    async def save(bot, message):
        if not message.text.strip().isdigit():
            return "❌ That is not a user ID. It has only numbers.", keyboard([("🔁 Try Again", "user_ask"), ("🔙 Admin", "admin")])
        return user_page(int(message.text))

    await ask(query, "<b>💎 Manage User</b>\n\nSend me the user's ID.", save, "admin")


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^user:(\d+)$"))
async def open_user(bot, query):
    await query.answer()
    await show(query.message, *user_page(int(query.matches[0].group(1))))


@Client.on_callback_query(filters.user(ADMINS) & filters.regex(r"^msg:(\d+)$"))
async def ask_user_message(bot, query):
    await query.answer()
    user_id = int(query.matches[0].group(1))

    async def save(bot, message):
        try:
            await bot.send_message(user_id, message.text)
            result = "✅ Message sent"
        except Exception as e:
            result = f"❌ Not sent: {esc(e)}"
        text, buttons = user_page(user_id)
        return f"{result}\n\n{text}", buttons

    await ask(query, f"<b>✉️ Message to {user_id}</b>\n\nSend me the text.", save, f"user:{user_id}")
