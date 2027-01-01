"""The language spoken in each audio track, heard by TinyASR, Telegram's small speech model (helper/tinyasr).

It is light but often unsure about a single piece of speech. So it hears many, from different times of the film. It can't
hear more than 30 seconds at once, and a minute of film has only about 25 seconds of speech. So the speech of all parts is
joined and cut into pieces of 30 seconds (hear.py).
A piece that is at least 70% sure votes. A language is sure when 3 pieces vote for it and at most 30% vote for others; until
then more parts are fetched, up to 24. After that the average of all pieces gives the most likely language.
Hindi was often taken for Punjabi. Full pieces and COMMON helped, cleaner sound did not.
How this rule was found: 19 tracks of 10 films, 182 files without a known language and real Punjabi and Gujarati voices, in
January 2027."""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from collections import Counter

from iso639 import languages

from helper.media_tools import lang_name, run

HEAR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tinyasr", "hear.py")
PARTS = (4, 6, 9, 12, 18, 24)  # of each track; the next step only for tracks that are not sure yet
SECONDS = 60                   # of every part
SPEECH = 2                     # seconds that a piece must have, only the last one of a track can be short
VOTE = .7                      # a piece votes from here
VOTES, SHARE = 3, .7           # so many votes, and so much of all votes, make a language sure
LIKELY = .4                    # the average of all pieces that is good enough for "most likely"
AT_ONCE = 3                    # parts that are fetched at the same time
# Percent of the files in our list. A common language counts a little more than a rare one that sounds like it. With a BONUS
# of .4 real Punjabi was already taken for Hindi.
COMMON = {"hi": 37, "en": 31, "ja": 6, "ta": 6, "te": 5, "ko": 5, "zh": 2, "yue": 2, "ml": 2, "bn": 1.5, "kn": 1.3, "mr": .7,
          "es": .7, "pa": .4, "fr": .3, "gu": .2, "fa": .2, "tr": .2, "de": .2}
RARE, BONUS = .1, .2


def decide(pieces):
    """(language code, how, votes for it, all votes, certainty) or None without a clear language.
    pieces: [(seconds of speech, {language code: chance})], how: "sure", "likely" or "unsure"."""
    votes, certainty, average = Counter(), Counter(), Counter()
    for seconds, chances in pieces:
        if seconds < SPEECH:
            continue
        chances = dict(chances)
        chances["hi"] = chances.get("hi", 0) + chances.pop("ur", 0)  # they sound the same to the AI
        chances = {code: chance * COMMON.get(code, RARE) ** BONUS for code, chance in chances.items()}
        chances = {code: chance / sum(chances.values()) for code, chance in chances.items()}
        for code, chance in chances.items():
            average[code] += chance * seconds
        code, chance = max(chances.items(), key=lambda x: x[1])
        if chance >= VOTE:
            votes[code] += 1
            certainty[code] += chance
    everything = sum(votes.values())
    if votes:
        code, count = max(votes.items(), key=lambda x: (x[1], certainty[x[0]]))
        if code != "other" and count >= VOTES and count / everything >= SHARE:
            return code, "sure", count, everything, certainty[code] / count
    if not average:
        return None
    code, most = average.most_common(1)[0]
    most /= sum(seconds for seconds, _ in pieces if seconds >= SPEECH)
    return None if code == "other" else (code, "likely" if most >= LIKELY else "unsure", votes[code], everything, most)


def full_name(code):
    name = lang_name(code)
    if name != code.upper():
        return name
    try:
        return languages.get(**{"alpha2" if len(code) == 2 else "part3": code}).name
    except KeyError:  # a variant, such as ku-Sorani
        return code


async def tiny_detect_languages(source, info, tell=None):
    """decide() for each audio track, with the language's name instead of its code, and the number of parts fetched.
    source: a file or a link. info: probe() of it. tell: called with the number of parts before they are fetched."""
    tracks = sum(s["type"] == "audio" for s in info["streams"])
    length = max(0, info["duration"] - SECONDS)
    count = max(1, min(PARTS[-1], int(info["duration"] // SECONDS)))
    # from everywhere in the film, no matter after how many parts it stops
    places = sorted(range(count), key=lambda k: k * .618034 % 1)
    heard, gate, done = [[] for _ in range(tracks)], asyncio.Semaphore(AT_ONCE), 0

    async def fetch(number, wanted, folder):
        # ffmpeg can jump to any part of a link, so the file isn't downloaded whole
        cmd = ["ffmpeg", "-v", "error", "-ss", str(int(length * (.06 + .88 * (places[number] + .5) / count))), "-i", source]
        for n in wanted:
            cmd += ["-map", f"0:a:{n}", "-t", str(SECONDS), "-ac", "1", "-ar", "16000", "-f", "f32le",
                    os.path.join(folder, str(n), f"{number:02}")]
        async with gate:
            return (await run(cmd, timeout=180))[2]

    with tempfile.TemporaryDirectory() as folder:
        for step in PARTS:
            wanted = [n for n in range(tracks) if (decide(heard[n]) or (None, None))[1] != "sure"]
            if not wanted or done >= count:
                break
            step = min(step, count)
            if tell:
                await tell(step)
            folders = [os.path.join(folder, str(n)) for n in wanted]
            for path in folders:
                shutil.rmtree(path, ignore_errors=True)  # the parts of the last step
                os.mkdir(path)
            errors = await asyncio.gather(*(fetch(number, wanted, folder) for number in range(done, step)))
            if not done and not any(part.stat().st_size for path in folders for part in os.scandir(path)):
                raise RuntimeError(f"The sound could not be read. {errors[0].decode(errors='ignore')[-200:]}")
            code, out, err = await run([sys.executable, HEAR, "last" if step == count else "more", *folders], timeout=300)
            if code:
                raise RuntimeError(err.decode(errors="ignore").strip()[-300:] or f"TinyASR stopped with code {code}")
            for path, pieces in json.loads(out).items():
                heard[int(os.path.basename(path))] += pieces
            done = step
    answers = [decide(pieces) for pieces in heard]
    return [answer and (full_name(answer[0]), *answer[1:]) for answer in answers], done
