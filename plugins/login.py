# Ultra-Forward-Bot-main\plugins\login.py
from pyrogram import Client, filters
from pyrogram.errors import SessionPasswordNeeded, PhoneCodeInvalid, PasswordHashInvalid, PhoneNumberInvalid, ApiIdInvalid, ApiIdPublishedFlood
import asyncio
from config import ADMINS
from helper.ask import AskCancelled, ask as ask_user
import os

class Stop(Exception):
    """The login ends here. The text is the answer for the admin."""


async def _ask(bot, user_id, text):
    try:
        answer = await ask_user(bot, chat_id=user_id, text=text, filters=filters.text, timeout=300)
    except asyncio.TimeoutError:
        raise Stop("⏰ Time ran out. Send /generate_session to start again.")
    except AskCancelled:
        raise Stop("Cancelled.")
    if answer.text == "/cancel":
        raise Stop("Cancelled.")
    return answer.text


@Client.on_message(filters.command("generate_session") & filters.private & filters.user(ADMINS))
async def generate_session(bot, message):
    user_id = message.from_user.id
    try:
        # 1. API ID
        api_id = await _ask(bot, user_id, "<b>Send your API ID:</b>\n\n/cancel to stop.")
        try:
            api_id = int(api_id)
        except ValueError:
            raise Stop("Invalid API ID. Cancelled.")

        # 2. API HASH
        api_hash = await _ask(bot, user_id, "<b>Send your API HASH:</b>")

        # 3. Phone Number
        phone_number = await _ask(bot, user_id, "<b>Send your Phone Number</b> (with country code, e.g., +91...):")

        # 4. Attempt Connection
        msg = await bot.send_message(user_id, "♻️ Processing...")

        client = Client(f"session_gen_{user_id}", api_id, api_hash, in_memory=True)
        try:
            await client.connect()
        except Exception as e:
            return await msg.edit(f"❌ Connection Failed: {e}")
        try:
            await _sign_in(bot, user_id, client, phone_number, msg)
        finally:
            await client.disconnect()
    except Stop as e:
        await bot.send_message(user_id, str(e))


async def _sign_in(bot, user_id, client, phone_number, msg):
    try:
        code = await client.send_code(phone_number)
    except PhoneNumberInvalid:
        await msg.edit("❌ Invalid Phone Number.")
        return
    except ApiIdInvalid:
        await msg.edit("❌ Invalid API ID/Hash.")
        return
    except Exception as e:
        await msg.edit(f"❌ Error sending code: {e}")
        return
        
    # 5. Ask for OTP
    try:
        phone_code = await _ask(bot, user_id, "<b>Send the OTP code</b> you received on Telegram.\n\nformat: `1 2 3 4 5` (space between numbers).")
        phone_code = phone_code.replace(" ", "")
        
        try:
            await client.sign_in(phone_number, code.phone_code_hash, phone_code)
        except PhoneCodeInvalid:
            await msg.edit("❌ Invalid OTP.")
            return
        except SessionPasswordNeeded:
            # 6. 2FA Password
            password = await _ask(bot, user_id, "<b>Two-Step Verification detected.</b>\nSend your Password:")
            try:
                await client.check_password(password)
            except PasswordHashInvalid:
                await msg.edit("❌ Invalid Password.")
                return
                
        # 7. Generate String
        session_string = await client.export_session_string()
        await bot.send_message(user_id, f"<b>✅ Session Generated!</b>\n\nTap to copy:\n<code>{session_string}</code>\n\n⚠️ Keep this safe!")
        await msg.delete()
        
    except Stop:
        raise
    except Exception as e:
        await msg.edit(f"An error occurred: {e}")
