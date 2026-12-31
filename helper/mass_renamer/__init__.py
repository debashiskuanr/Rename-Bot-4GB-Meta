"""Mass Renamer: one-time work. It copies a prepared list of files into one new channel, and helper bots and premium
accounts then download each file and upload it again with its new name, metadata, thumbnail and cover.

library.py  copies the posts in order and fills the queue
worker.py   the work of the helpers
helpers.py  their logins
fast.py     fast transfers, for the helpers that the admin chooses
programs.py gives transfers to other programs, so they use more than one processor core
transfer.py what runs in these programs

When the work is finished, the bot goes back to normal like this: delete the folders helper/mass_renamer and
plugins/mass_renamer, and the lines marked "Mass Renamer" in bot.py and plugins/admin.py. The rest of the bot does not
need them. In MongoDB the collection "helpers" can go too: it holds the logins.
"""
from helper.mass_renamer import helpers, library


def start(bot, premium=None):
    library.start(bot)
    helpers.start(bot, premium)


async def stop():
    await library.stop()
    await helpers.stop()
