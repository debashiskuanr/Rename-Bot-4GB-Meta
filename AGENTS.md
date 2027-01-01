# Read this first (developers and AI agents)

A Telegram bot that renames files and changes their metadata without re-encoding: Python 3.12, Kurigram (imported as
`pyrogram`), MongoDB, ffmpeg and mkvtoolnix. This file says how the parts fit together, what was tried and measured, and
what must stay as it is.

## Don't do this again

**Don't download a file over several connections.** It was built, tested and undone (commit 23b3f60, undone in 430369c).
It looked almost 3 times faster on a PC, but the real server got slower:

| On the server, about 10 minutes after a restart | 4 connections per download | 1 connection (now) |
|---|---|---|
| Coming in | 25 MB/s | **44 MB/s** |
| Going out | 35 MB/s | **53 MB/s** |

- The processor, the disk and the line had room, but most connections only waited. The reason is not proven. At that time all
  transfers shared one full program (see the next part), so that may have been it, and not Telegram.
- A file is written in order, so one late part stops all its connections. In a test, one connection that was 20 times
  slower than the others brought a file down from 12 to 1.4 MB/s. One connection alone can make 14 MB/s (31 December).
- **Keep the current way:** 1 connection for a download (`DOWN`), 4 connections for an upload of an extra fast helper
  (`CONNECTIONS`, `EXTRA_UP`), all in `helper/mass_renamer/fast.py`.

## Speed: what was tried (30 and 31 December 2026, times in UTC)

Until 18:31 the server had 2 cores (AWS t2.large, us-east-1), with 10 helper bots and 1 Premium account. Since then it has
4 cores and a line of 1 Gbit/s in each direction, and on 31 December there were 14 bots and 1 account.

| When | Change | Before | After | Result |
|---|---|---|---|---|
| 09:26 | 4 connections for each upload (90eb5f2) | 2.9 MB/s per file | 4.8 to 9.5 MB/s | kept |
| 10:55 | Metadata changed inside the MKV file, no second copy (0f2f45a) | 51.8 GB per half hour | 70.7 GB | kept |
| 12:17 | Encryption with `cryptg` (fc7d3ce) | processor 83% busy | 64%, same total speed | kept |
| 14:15 | 4 connections for each download (23b3f60) | 46 MB/s in | 25 MB/s in | **undone** |
| 14:41 | Back to 1 connection for each download (430369c) | 25 MB/s in | 44 MB/s in | kept |
| 16:33 | Parts of an upload are read in a thread (256537a) | 71.7 GB per half hour | 77.4 GB | kept |
| 18:31 | Server with 4 cores, same code | 77.4 GB per half hour | 80.8 GB | runs now |
| 31 Dec 02:30 | Transfers of all bots in 3 other programs (6376ba1) | 80.8 GB per half hour | 173.8 GB | runs now, best step |
| 31 Dec 13:38 | New connection when Telegram does not answer for 15 seconds (d213205) | 47 MB/s in, 44 out, 6 failed tries in 10 minutes | 37 in, 29 out, none failed | **undone** |

- **The limit was our one main program, not Telegram.** With all transfers in it, each bot made about 4 MB/s down and 6 up. The
  first bot whose transfers ran in another program made 14 down and 16 up at the same time.
- **Now the limit is the line:** up to 96% full in one direction. 8 to 9 bots at full speed fill it, so more bots don't help.
- **A slow file must not keep a helper busy.** With d213205 no file failed, but some downloads held their helper for 17 to 32 minutes.
  Without it the helper gives up after about 3 minutes and takes the next file. That is probably why it was slower.
- Telegram now asks for short waits (1 to 7 seconds, about 70 in half an hour for all helpers). They cost almost nothing.
- Files over 2 GB need a Telegram Premium account. One account makes only about 2 MB/s, so these files take the longest.

**How to test a speed idea**
1. A pretend Telegram on a PC shows whether files stay exact and errors are handled. It does **not** show the real speed.
   Also test very slow connections (20 times slower), late answers and lost connections.
2. On the server, try it with **one** helper first, never with all.
3. Compare full half hours, or the same time after a restart. Every restart throws away the half-finished files.
4. Write the result in the table above, also when it failed.

**Tools** (they only read; run them on the server):
- `python3 tools/time_left.py [hours]`: progress, speed of each helper, days left, processor, memory, storage, network
- `python3 tools/connections.py`: 30 seconds of all connections that download from Telegram, and which of them wait

## How the parts fit together

| Part | Files |
|---|---|
| Start, settings | `bot.py`, `config.py` (values come from `.env`) |
| Auto Rename: a source channel is renamed file by file | `helper/auto_worker.py`, `helper/queue_db.py`, `plugins/auto_rename.py` |
| Names, metadata, pictures | `helper/name_cleaner.py`, `helper/smart_name.py`, `helper/media_tools.py`, `helper/pictures.py` |
| Spoken language | Whisper: `helper/ai_language_detector.py`; TinyASR, its own button: `helper/tiny_language.py`, `helper/tinyasr/` |
| Mass Renamer: one-time work on a prepared list | `helper/mass_renamer/`, `plugins/mass_renamer/` |

**Mass Renamer**
- The main bot is only the manager: it copies the posts of the list into one new channel (about 20 a minute, more is not
  allowed by Telegram), fills the queue and gives out the files.
- Helper bots and Premium accounts download, clean and upload. Bots take files up to 2 GB, Premium accounts the bigger ones.
- One Python program uses only one processor core. The transfers of helpers with 🧩 (Helpers page) run in 3 other programs
  (`programs.py` starts them, `transfer.py` is what they run). Everything else stays in the main program.
- A Premium account on 🧩 only uploads, two files at once (`ACCOUNT_UPLOADS` in `fast.py`). Bots download its files,
  and up to 3 of them wait ready on the disk (`READY` in `worker.py`). When a bot can't do it, the account downloads the
  file itself.
- 📡 is 🧩 with `bbr` (`BbrTCP` in `fast.py`): Linux then does not slow down so much when packets get lost on the way. Only the
  owner of the machine can make `bbr` available; without it 📡 works like 🧩. Not tried on the server yet (31 December).
- A helper downloads its next file while it uploads the last one. No new file starts when memory or storage is short.
- A file that fails is tried 3 times. When Telegram asks for a long wait, the file goes back into the queue.
- It will be deleted when the work is finished. `helper/mass_renamer/__init__.py` says how.

**The list, `data/library.db`** (not in git; the columns are described in `helper/mass_renamer/library.py`)
- `rename` = 2 means renamed or in the queue: never change or delete these rows.
- `n` is the order and has gaps, because extra versions and pieces of cut files were taken out. Don't number it again.
- Before a change by a script: stop the bot, copy the file, change it, compare the counts, start the bot.

## What the owner decided

- New titles, comments, artists and track names replace the old ones on purpose, and ads in the old metadata go. Everything
  else of the original file stays: all video, sound and subtitle tracks, fonts and languages. Nothing is re-encoded.
- The Mass Renamer never uses old covers or thumbnails, only the new poster or a picture from the film.
- New names don't use the word "Part" for sequels: `Dune_2`, and after a season or an episode `S06_Vol_1`.
- Pieces of cut files (`part001`, CD1/CD2) don't belong in the list. Those that are left because no whole file exists
  are only copied when their name says `part001`.
- Nothing is ever deleted in the source channels.
- Every feature gets a page with buttons (Settings or Admin Panel), not only a command.

## Rules for changes

- Small changes: touch only what the task needs, and match the style of the code around it.
- One fix, one test, one commit. Push only when the owner asks.
- **Never commit** `.env`, tokens, session strings, passwords, channel numbers or anything from `data/`.
- Tests must not use the live bot, the live database or real channels.
- Install only `kurigram`. `pyrogram`, `pyrofork` and `pyromod` overwrite it, because they have the same module name.
- `cryptg` and `mkvpropedit` are optional: without them the bot still works, but slower. Keep it that way.
- Updates and going back to an older version: [DEPLOY_GUIDE.md](DEPLOY_GUIDE.md), part C.
