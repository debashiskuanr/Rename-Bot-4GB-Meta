# Rename-Bot-4GB-Meta-main\bot.py
import asyncio
import logging
import traceback
from pyrogram import Client, idle
from plugins.cb_data import app as Client2
from config import *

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
            text="✅ Bot started successfully! Ready to rename files."
        )
        logging.info(f"Startup message sent to admin {ADMIN}")
    except Exception as e:
        logging.error(f"Failed to send startup message to admin {ADMIN}: {e}\n{traceback.format_exc()}")

async def main():
    # The premium (4GB) user client is only started when a string session is set.
    apps = [Client2, bot] if STRING_SESSION else [bot]
    started = []
    try:
        for app in apps:
            try:
                await app.start()
            except Exception as e:
                logging.error(f"Failed to start {app.name}: {e}\n{traceback.format_exc()}")
                return
            started.append(app)
            logging.info(f"{app.name} started successfully")
        logging.info("✅ All clients started successfully")
        await notify_admins()
        await idle()
    finally:
        for app in reversed(started):
            await app.stop()
        if started:
            logging.info("🛑 All clients stopped gracefully")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        logging.error(f"Bot crashed: {e}\n{traceback.format_exc()}")
