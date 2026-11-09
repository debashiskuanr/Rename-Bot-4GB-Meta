# config.py
import os
from dotenv import load_dotenv


#add this two buildpack to heroku in settings serially

# https://github.com/jonathanong/heroku-buildpack-ffmpeg-latest
# heroku/python

# Load variables from .env file
load_dotenv()

# Required Variables Config
API_ID = int(os.environ.get("API_ID", "12345678"))
API_HASH = os.environ.get("API_HASH", "REMOVED")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "REMOVED")
ADMIN = int(os.environ.get("ADMIN", "123456789"))

# Premium 4GB Renaming Client Config
STRING_SESSION = os.environ.get("STRING_SESSION", "")

# Heroku Dynamic Port
PORT = int(os.environ.get("PORT", "24047"))

# Log & Force Channel Config
FORCE_SUBS = int(os.environ.get("FORCE_SUBS", "-1001234567890"))
LOG_CHANNEL = int(os.environ.get("LOG_CHANNEL", "-1001234567890"))

# Mongo DB Database Config
DATABASE_URL = os.environ.get("DATABASE_URL", "REMOVED")
DATABASE_NAME = "renameBot"

# Other Variables Config
START_PIC = os.environ.get("START_PIC", "https://postimg.cc/zHRXGsGc")

# SHORTNER_URL = os.environ.get("SHORTNER_URL", "")
# SHORTNER_API = os.environ.get("SHORTNER_API", "")
# TOKEN_TIMEOUT = os.environ.get("TOKEN_TIMEOUT", "")
