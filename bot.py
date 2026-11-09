# Rename-Bot-4GB-Meta\bot.py
import asyncio
import logging
import traceback
from pyrogram import Client, filters, idle
from pyrogram.handlers import MessageHandler
from plugins.cb_data import app as Client2
from config import *
from server import start_web_server
from helper import auto_worker

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logging.getLogger("pyrogram").setLevel(logging.ERROR)

# Kurigram already handles the newer (-100 + 13 digit) channel IDs, so the old
# pyrogram.utils.MIN_CHAT_ID / MIN_CHANNEL_ID override is no longer needed.

bot = Client("ZRenamer", bot_token=BOT_TOKEN, api_id=API_ID, api_hash=API_HASH, plugins=dict(root='plugins'))

async def notify_admins():
    """Send startup message to admin(s)."""
    try:
        await bot.send_message(
            chat_id=ADMIN,
            text="✅ Bot & Stream Server started successfully! Ready to rename files."
        )
        logging.info(f"Startup message sent to admin {ADMIN}")
    except Exception as e:
        logging.error(f"Failed to send startup message to admin {ADMIN}: {e}")

async def _premium_channel_post(client, message):
    """New posts in channels the premium account can see -> auto pipeline queue."""
    await auto_worker.handle_post(message, "user")


async def main():
    started = []
    premium = None
    try:
        # 1. Start the main bot client
        await bot.start()
        started.append(bot)
        logging.info("✅ Main Bot started successfully")

        # 2. Start the premium string session client (if it exists)
        if STRING_SESSION:
            try:
                await Client2.start()
                started.append(Client2)
                premium = Client2
                Client2.add_handler(MessageHandler(
                    _premium_channel_post,
                    filters.channel & (filters.video | filters.document | filters.audio)), group=-2)
                logging.info("✅ Premium Client started successfully")
            except Exception as e:
                logging.error(f"Failed to start Premium Client: {e}")

        # 3. Start the internal web server for FFmpeg streaming
        await start_web_server(bot)

        # 4. Auto pipeline worker (MongoDB queue, one file at a time)
        auto_worker.start(bot, premium)

        # Command menus: users see user commands, admins see admin ones too
        try:
            from plugins.commands_menu import update_menus
            await update_menus(bot)
        except Exception as e:
            logging.error(f"Failed to update command menus: {e}")

        # 5. Notify Admins
        await notify_admins()

        # 6. Keep the bot alive and listening for messages
        await idle()
    finally:
        # 7. Stop everything gracefully when shutting down
        await auto_worker.stop()
        for app in reversed(started):
            await app.stop()
        if started:
            logging.info("🛑 All clients stopped gracefully")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        logging.error(f"Bot crashed: {e}\n{traceback.format_exc()}")
