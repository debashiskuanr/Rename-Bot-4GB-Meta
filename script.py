# script.py
class script(object):
    HELP_TXT = """<b>Hey</b> {}

<b>⦿ Send me a file to rename it</b>
<b>⦿ Send me a photo to set your thumbnail</b>
<b>⦿ Use ⚙️ Settings for the thumbnail, cover, watermark, caption and metadata</b>

/help shows all commands."""

    CAPTION_TXT = """<b><u>📝  SET YOUR CAPTION</u></b>

Send me the caption for your files. These words are filled in for each file:
<code>{filename}</code>  <code>{filesize}</code>  <code>{duration}</code>

For Example :-

<code>📕 Name ➠ : {filename}

🔗 Size ➠ : {filesize}

⏰ Duration ➠ : {duration}</code>"""

    ABOUT_TXT = """<b>🤖 My Name :</b> {}
<b>📝 Language :</b> <a href='https://python.org'>Python 3</a>
<b>📚 Library :</b> <a href='https://github.com/KurimuzonAkuma/pyrogram'>Kurigram</a>
<b>🚀 Server :</b> <a href='https://heroku.com'>Heroku</a>
<b>📢 Channel :</b> <a href='https://t.me/FilmyswapBots'>Filmyswap Botz</a>
<b>🧑‍💻 Developer :</b> <a href='https://t.me/FilmyswapAdmin'>Filmyswap Developer</a>

<b>♻️ Bot Made By :</b> @FIlmyswapBots"""

    DONATE_TXT = """
<b>🥲 Thanks For Showing Interest In Donation! ❤️</b>

If You Like My Bots & Projects, You Can 🎁 Donate Me Any Amount From 10 Rs Upto Your Choice.

<b>🛍 UPI ID:</b> <code>upil@axl</code> 

<b>📸 Send Screenshot After Donation To Activate Your Premium Plan </b> """


    METADATA_TXT = """<b><u>🏷  SET YOUR METADATA</u></b>

Send me the text to write into your files.

For Example :-

<code>By @FIlmyswapBots</code>

💬 For Any Help Contact @FIlmyswapOfficial
"""

