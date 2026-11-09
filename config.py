# config.py
import os
from dotenv import load_dotenv


#add this two buildpack to heroku in settings serially

# https://github.com/jonathanong/heroku-buildpack-ffmpeg-latest
# heroku/python

# Load variables from .env file (never commit real secrets here)
load_dotenv()


def _int_env(name, default=0):
    value = os.environ.get(name, "").strip()
    return int(value) if value.lstrip("-").isdigit() else default


# Required Variables Config
API_ID = _int_env("API_ID")
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
# ADMIN: one or more user IDs separated by spaces. ADMIN is the first one (used for notifications),
# ADMINS is the full list (used for admin-only command filters).
ADMINS = [int(x) for x in os.environ.get("ADMIN", "").split() if x.lstrip("-").isdigit()]
ADMIN = ADMINS[0] if ADMINS else 0

# Premium 4GB Renaming Client Config
STRING_SESSION = os.environ.get("STRING_SESSION", "")

# Heroku Dynamic Port
PORT = _int_env("PORT", 24047)

# Log & Force Channel Config
# FORCE_SUBS is optional: a channel username (without @) or a numeric channel ID.
_force_subs = os.environ.get("FORCE_SUBS", "").strip().lstrip("@")
FORCE_SUBS = int(_force_subs) if _force_subs.lstrip("-").isdigit() else (_force_subs or None)
LOG_CHANNEL = _int_env("LOG_CHANNEL")

# Mongo DB Database Config
DATABASE_URL = os.environ.get("DATABASE_URL", "")
DATABASE_NAME = os.environ.get("DATABASE_NAME", "") or "renameBot"

# Other Variables Config
START_PIC = os.environ.get("START_PIC", "https://ibb.co/qFy8Jzyk")

# SHORTNER_URL = os.environ.get("SHORTNER_URL", "")
# SHORTNER_API = os.environ.get("SHORTNER_API", "")
# TOKEN_TIMEOUT = os.environ.get("TOKEN_TIMEOUT", "")
