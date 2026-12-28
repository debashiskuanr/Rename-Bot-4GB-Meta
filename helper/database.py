# helper\database.py
import pymongo
import os
from datetime import datetime
from helper.date import add_date, check_expi, day_start
from config import *
mongo = pymongo.MongoClient(DATABASE_URL)
db = mongo[DATABASE_NAME]
dbcol = db["user"]



# Total User
def total_user():
    """Without channels (numbers below 0) and the bot's own entry, which holds the totals."""
    return dbcol.count_documents({"_id": {"$gt": 0, "$ne": int(BOT_TOKEN.split(":")[0])}})


# Insert Bot Data
def botdata(chat_id):
    bot_id = int(chat_id)
    try:
        bot_data = {"_id": bot_id, "total_rename": 0, "total_size": 0}
        dbcol.insert_one(bot_data)
    except:
        pass


# Total Renamed Files And Their Size
def count_rename(size):
    """Call this when a renamed file has been uploaded."""
    bot_id = int(BOT_TOKEN.split(":")[0])
    botdata(bot_id)
    data = find_one(bot_id)
    dbcol.update_one({"_id": bot_id}, {"$set": {"total_rename": str(int(data["total_rename"]) + 1),
                                                "total_size": str(int(data["total_size"]) + size)}})


# Insert User Data
def insert(chat_id):
    user_id = int(chat_id)
    user_det = {"_id": user_id, "file_id": None, "caption": None, "daily": 0, "date": 0,
                "uploadlimit": 2147483648, "used_limit": 0, "usertype": "Free", "prexdate": None,
                "metadata": False, "metadata_code": "By:- Filmyswap.in"}
    try:
        dbcol.insert_one(user_det)
    except:
        return True
        pass


# Add Thumbnail Data
def addthumb(chat_id, file_id):
    dbcol.update_one({"_id": chat_id}, {"$set": {"file_id": file_id, "picture": "mine"}})

def delthumb(chat_id):
    dbcol.update_one({"_id": chat_id}, {"$set": {"file_id": None}})




def setpicture(chat_id, **settings):
    """Change thumbnail, cover and watermark settings. Their names and defaults: helper/pictures.py, picture_settings()"""
    dbcol.update_one({"_id": chat_id}, {"$set": settings})


def setname(chat_id, **settings):
    """name_format: how the AI writes new names, name_tag: the text in front of every new name. None: not set.
    keep_tag: the tag stays in names that are too long for Telegram, at any cost."""
    dbcol.update_one({"_id": chat_id}, {"$set": settings})


# ============= Metadata Function Code =============== #

def setmeta(chat_id, bool_meta):
    dbcol.update_one({"_id": chat_id}, {"$set": {"metadata": bool_meta}})

def setmetacode(chat_id, metadata_code):
    dbcol.update_one({"_id": chat_id}, {"$set": {"metadata_code": metadata_code}})

# ============= Metadata Function Code =============== #



# Add Caption Data
def addcaption(chat_id, caption):
    dbcol.update_one({"_id": chat_id}, {"$set": {"caption": caption}})

def delcaption(chat_id):
    dbcol.update_one({"_id": chat_id}, {"$set": {"caption": None}})



def dateupdate(chat_id, date):
    dbcol.update_one({"_id": chat_id}, {"$set": {"date": date}})

def used_limit(chat_id, used):
    dbcol.update_one({"_id": chat_id}, {"$set": {"used_limit": used}})

def usertype(chat_id, type):
    dbcol.update_one({"_id": chat_id}, {"$set": {"usertype": type}})

def uploadlimit(chat_id, limit):
    dbcol.update_one({"_id": chat_id}, {"$set": {"uploadlimit": limit}})


# Add Premium Data
def addpre(chat_id):
    date = add_date()
    dbcol.update_one({"_id": chat_id}, {"$set": {"prexdate": date[0]}})

def addpredata(chat_id):
    dbcol.update_one({"_id": chat_id}, {"$set": {"prexdate": None}})

def end_plan(chat_id):
    """Back to the Free plan when the paid plan is over. Returns its last date then, so the user can be told once."""
    ends = find_one(chat_id)["prexdate"]
    if ends and not check_expi(ends):
        uploadlimit(chat_id, 2147483648)
        usertype(chat_id, "Free")
        addpredata(chat_id)
        return datetime.fromtimestamp(ends).strftime('%Y-%m-%d')

def daily(chat_id, date):
    dbcol.update_one({"_id": chat_id}, {"$set": {"daily": date}})

def new_day(chat_id):
    """Every day the used amount starts at 0 again. Call this before reading it."""
    if find_one(chat_id)["daily"] != day_start():
        daily(chat_id, day_start())
        used_limit(chat_id, 0)

def find(chat_id):
    id = {"_id": chat_id}
    x = dbcol.find(id)
    for i in x:
        file = i["file_id"]
        try:
            caption = i["caption"]
        except:
            caption = None
        try:
            metadata = i["metadata"]
        except:
            metadata = False
        try:
            metadata_code = i["metadata_code"]
        except:
            metadata_code = None
            


        return [file, caption, metadata, metadata_code]

def getid():
    values = []
    for key in dbcol.find():
        id = key["_id"]
        values.append((id))
    return values

def delete(id):
    dbcol.delete_one(id)

def find_one(id):
    return dbcol.find_one({"_id": id})


