<img src="https://ibb.co/mrfjj8KW" alt="logo" target="/blank">

<h1 align="center">
 <b><a href="@v_file_rename_bot" target="/blank">Rename Bot 4GB</a></>
</h1>

<p align="center">💫 Thanks for Being Here 💫</p>





### 🔥 ALL VARIABLES

<b><details><summary>Tap On Me For Environment Variable</summary>

* `API_ID` - Get API ID From <a href="https://my.telegram.org" target="/blank">Telegram Auth</a> 
* `API_HASH` - Get API HASH From <a href="https://my.telegram.org" target="/blank">Telegram Auth</a>
* `BOT_TOKEN` - Get BOT TOKEN From <a href="https://t.me/BotFather" target="/blank">Bot Father</a>
* `ADMIN` - Add Your User ID, If Multiple Is Use Space To Split
* `LOG_CHANNEL` - Bot Logs Channel To Sending User Data, Errors & 4GB Premium Client To Use, Id Must Startswith -100 & Make Sure Bot Is Admin In This Channel
* `DATABASE_URL` - Mongo Database URL From <a href="https://cloud.mongodb.com" target="/blank">Mongo DB</a>
* `DATABASE_NAME`  - Your Mongo Database Name From Mongo DB (Optional)
* `FORCE_SUBS` - Your Force Subscribe Channel Username Without @ Or Its Numeric ID (Optional)
* `START_PIC` - Your Bot Start Command Pic (Optional)
* `STRING_SESSION` - Premium 4GB Client Pyrogram v2 / Kurigram String Session, You Can Get It From <a href="https://t.me/FS_StringGenRobot" target="/blank">String Gen Bot</a> Or By Running `python3 string_generator.py` (Optional)
</b>
</details>



### 🛠 FOR DEVELOPERS AND AI AGENTS

Read [AGENTS.md](AGENTS.md) first: how the parts fit together, what was tested, and what must not be tried again.

### 📚 LIBRARY

This bot runs on <a href="https://github.com/KurimuzonAkuma/pyrogram" target="/blank">Kurigram</a> (a maintained Pyrogram fork, imported as `pyrogram`) with Python 3.10 or newer (3.12 recommended). Existing Pyrogram v2 string sessions keep working.

Do not install `pyrogram`, `pyrofork` or `pyromod` next to it: they all provide the same `pyrogram` module and overwrite each other.



### 📶 DEPLOYEMENT
### 🚀 Deploy to Google Colab

<p>
  <a href="https://colab.research.google.com/github/debashiskuanr/Rename-Bot-4GB-Meta/blob/main/Deploy_to_Colab_Rename_Bot.ipynb">
    <img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open in Colab"/>
  </a>
</p>

1. Click the badge. In Colab open **🔑 Secrets** (left bar) and add `API_ID`, `API_HASH`, `BOT_TOKEN`, `ADMIN`, `LOG_CHANNEL`, `DATABASE_URL` (plus `STRING_SESSION` for 4GB files). Turn on **Notebook access** for each. You only do this once.
2. **Runtime → Run all.** The notebook pulls the latest `main`, installs ffmpeg and the requirements, loads your secrets and starts the bot.
3. Before closing: send `/pause` to the bot, wait for the current file, then **Runtime → Interrupt**. Next time just **Run all** again: the queue is in MongoDB, unfinished files are retried and posts made while you were offline are picked up.

Colab ends sessions after ~12 hours (sooner when idle), so keep the tab open and interact with it now and then. It's for your own daily runs, not 24/7 hosting.

<b><details><summary>Tap On Me For Deply To Heroku</summary>

 - Deploy To Heroku
<p>
<a href="https://heroku.com/deploy?template=https://github.com/debashiskuanr/Rename-Bot-4GB-Meta.git"> <img src="https://www.herokucdn.com/deploy/button.svg" alt="Deploy"> </a>
</p>
</b>
</details>



### 🥰 FEATURES

<b><details><summary>Tap On Me For Bot Features</summary>

 - Renames Very Fast.
 - Support 4GB Rename With Upgrade Plan.
 - Permanent Thumbnail Support.
 - Supports Broadcasts.
 - Set Custom Caption.
 - Has A Custom Start-Up Pic.
 - Force Subscribe Available.
 - Supports Unlimited Renaming At A Time.
 - Deploy To Koyeb + Heroku + Railway.
 - Developer Service 24x7. 🔥
</b>
</details>



### 😍 USER COMMANDS

<b><details><summary>Tap On Me For User Commands</summary>

```
start - Check If The Bot Is Running.
viewthumb - To View Current Thumbnail.
delthumb - To Delete Current Thumbnail.
set_caption - To Set A Custom Caption.
see_caption - To See Your Custom Caption.
del_caption - To Delete Custom Caption.
ping - To Check Bot Ping.
myplan - To View User Current Plan.
donate - To Support Developer.
upgrade - To View All Plans With Price List.
```
</b>
</details>



### 🔐 ADMIN COMMANDS

<b><details><summary>Tap On Me For Admin Commands</summary>

```
generate_session - Generate Pyrogram Session [Admins Only].
users - Use This Command To See Total Users [Admins Only].
allids - Use This Command To See All Users IDs List [Admins Only].
broadcast - Message Broadcast Command [Admins Only].
warn - Use This Command To Send A Message To A User [Admins Only].
ceasepower - To Cease (Downgrade) Renaming Capacity [Admins Only].
resetpower - To Reset Renaming Capacity (To Default 2GB) [Admins Only].
addpremium - To Upgrade User Plan [Admins Only].
restart - Use This Command To Cancel All Process And Restart The Bot [Admins Only].
```
</b>
</details>
