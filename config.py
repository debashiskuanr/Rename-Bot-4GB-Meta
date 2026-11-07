# config.py
import os

#add this two buildpack to heroku in settings serially

# https://github.com/jonathanong/heroku-buildpack-ffmpeg-latest
# heroku/python


# Required Variables Config
API_ID = int(os.environ.get("API_ID", ""))
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN = int(os.environ.get("ADMIN", ""))

# Premium 4GB Renaming Client Config
STRING_SESSION = os.environ.get("STRING_SESSION", "")

# Log & Force Channel Config
# FORCE_SUBS is optional: a channel username (without @) or a numeric channel ID.
_force_subs = os.environ.get("FORCE_SUBS", "").strip().lstrip("@")
FORCE_SUBS = int(_force_subs) if _force_subs.lstrip("-").isdigit() else (_force_subs or None)
LOG_CHANNEL = int(os.environ.get("LOG_CHANNEL", ""))

# Mongo DB Database Config
DATABASE_URL = os.environ.get("DATABASE_URL", "")
DATABASE_NAME = os.environ.get("DATABASE_NAME", "") or "RenameBot"

# Other Variables Config
START_PIC = os.environ.get("START_PIC", "")

# SHORTNER_URL = os.environ.get("SHORTNER_URL", "")
# SHORTNER_API = os.environ.get("SHORTNER_API", "")
# TOKEN_TIMEOUT = os.environ.get("TOKEN_TIMEOUT", "")
