# helper/smart_name.py
"""Reads what a video is (title, year, episode, quality, languages ...) from its name, its caption and the file itself,
and writes new file names and captions with it. The words and uploader tags come from 740,000 real file names."""
import re
import unicodedata

from helper.media_tools import lang_name
from helper.name_cleaner import clean_name, decode, literal, safe_name, split_ext

NAME_FORMAT = ("{title} {year} {edition} {se} {pack} {episode_title} {quality} {video} {platform} {source} "
               "{languages} {dub} {audio} {codec} {subs}")

DOT_FORMAT = NAME_FORMAT.replace(" ", ".")

# Everything a name format or a caption can use, with an example of each
FIELDS = {
    "title": "Dark", "year": "2017", "season": "02", "episode": "07", "se": "S02E07", "episode_title": "The White Devil",
    "quality": "1080p", "platform": "NF", "source": "WEB-DL", "video": "10bit HDR", "codec": "H.265",
    "languages": "Hindi + German", "dub": "Studio Dub", "audio": "DDP 5.1", "audio_type": "Dual Audio",
    "subs": "ESub", "subtitles": "English", "edition": "Uncut", "pack": "Complete",
}

_LANGUAGES = {  # name: (whole words, short forms that only count after the title)
    "Hindi": ("hindi|hndi", "hin|hind|hnd"), "English": ("english|engish", "eng|englis|engl|englsih|englh"), "Tamil": ("tamil", "tam"),
    "Telugu": ("telugu|telegu|telgu", "tel"), "Kannada": ("kannada", "kan"),
    "Malayalam": ("malayalam|malayalm|malyalam|malaylam|malaylm|malylm|mlylm|mlym|mylm", "mal"),
    "Bengali": ("bengali|bangla|bangali", "ben"), "Marathi": ("marathi", "mar"), "Punjabi": ("punjabi|panjabi", "pun"),
    "Gujarati": ("gujarati|gujrati|gujurati", "guj"), "Odia": ("odia|oriya", "ori"), "Urdu": ("urdu", "urd"),
    "Bhojpuri": ("bhojpuri", "bho"), "Assamese": ("assamese", "asm"), "Nepali": ("nepali", "nep"),
    "Korean": ("korean|koraean", "kor"), "Japanese": ("japanese|japnese", "jap|jpn"),
    "Chinese": ("chinese|mandarin|mandrine", "chi|zho"),
    "Spanish": ("spanish", "spa"), "French": ("french", "fre|fra"), "German": ("german", "ger|deu"),
    "Italian": ("italian", "ita"), "Russian": ("russian", "rus"), "Arabic": ("arabic", "ara"),
    "Portuguese": ("portuguese", "por"), "Turkish": ("turkish", "tur"), "Thai": ("thai", "tha"),
    "Indonesian": ("indonesian", "ind"), "Danish": ("danish", "dan"), "Swedish": ("swedish", "swe"),
    "Norwegian": ("norwegian", "nor"), "Dutch": ("dutch", "dut|nld"), "Polish": ("polish", "pol"),
    "Vietnamese": ("vietnamese", "vie"), "Filipino": ("filipino|tagalog", "fil|tgl"), "Persian": ("persian|farsi", "per|fas"),
    "Greek": ("greek", "gre|ell"), "Sinhala": ("sinhala", "sinh"), "Haryanvi": ("haryanvi", "bgc"),
}
_ANY_LANGUAGE, _ANY_SHORT = ("|".join(words[i] for words in _LANGUAGES.values()) for i in (0, 1))
_COMMON = ("Hindi", "English", "Tamil", "Telugu", "Korean", "Japanese")
_PLATFORMS = {
    "NF": "nf|netflix", "AMZN": "amzn|amazon(?: prime)?", "DSNP": "dsnp|disney(?: ?plus)?", "JHS": "jhs|jio ?hotstar",
    "HS": "hotstar", "ZEE5": "zee ?5", "SONYLIV": "sony ?liv|sliv", "JC": "jio ?cinema", "HOICHOI": "hoichoi",
    "HULU": "hulu", "HMAX": "hmax", "ATVP": "atvp", "ALTT": "altt|alt ?balaji", "ULLU": "ullu", "SUNNXT": "sun ?nxt",
}
_BEFORE_WEB = "HS|JC|MAX|MX|AHA|VIKI|CR|PMTP|PCOK|KCW|CHTV|LGP|SONY|VOOT|ETV|STAN|iP|JIO"  # too short to trust elsewhere

# (what it says, how to write it (None: work it out in _read), what it looks like). The first one that fits wins.
# "E01-E04", "E01 to E04", "E01T04", "E01 T E04", "E01 E04". Not "E01 T20 World Cup"
_LAST = r"(?: ?(?:-|to?|~|&)? ?(?:episode|ep|e) ?\d{1,4}|(?:t| t )\d{1,3})?"
_MANY = r"(?: ?(?:-|to|~) ?\d{1,4}| \d{2,3}(?= (?:\d{3,4}p|web|hdrip|bluray|hevc|hindi|tamil|org|combined|complete|dual|multi)))?"
_RULES = [
    ("size", "", r"\d+(?:\.\d+)? ?[mg]b"), ("size", "", r"\d+ ?kbps"),
    ("se", None, r"s(?:eason)? ?\d{1,2} ?-? ?(?:episodes?|ep|e) ?\d{1,4}" + _LAST + _MANY),
    ("se", None, r"\d{1,2}x(?!26[45])\d{2,3}"),
    ("se", None, r"s\d{1,2} ?-? ?(?!360|480|540|576|720)\d{2,3}" + _MANY),
    ("season", None, r"s(?:eason)? ?\d{1,2}(?: ?(?:-|to) ?(?:s|season)? ?\d{1,2})?"),
    ("episode", None, r"(?:(?:episodes?|epi?) ?|e)\d{1,4}" + _LAST + _MANY),
    ("episode", None, r"e \d{1,3}(?: ?(?:-|to|~) ?| t )(?:ep?)? ?\d{1,3}"),  # "E 01 To 07", but not "Jung E 2023"
    ("year", None, r"(?:19[2-9]|20[0-4])\d"),
    ("part", None, r"part ?-? ?0?\d{1,2}(?:-\d\d| ?(?:&|and|to|\+|-)? ?part ?-? ?(?!0\d\d)0?\d{1,2})?"),  # see is_part()
    ("video", "DS4K", "ds4k"), ("quality", None, r"\d{3,4}p"), ("uhd", "2160p", "4k(?: ?uhd)?|uhd"),
    ("source", "WEB-DL", r"(?:true )?web ?-? ?dl(?: ?rip)?"), ("source", "WEBRip", "web ?-? ?rip|webhd ?rip"), ("source", "WEB", "web(?:hd)?"),
    ("source", "PreDVD", "(?:hq )?p(?:re ?-?)?dvd(?: ?rip|ri?)?"), ("source", "HDRip", "(?:hq )?hd ?-?rip"),
    ("source", "BluRay REMUX", "(?:blu ?-?ray|bd) ?remux"), ("source", "BluRay", "blu ?-?ray"), ("source", "BDRip", "bd ?-?rip"),
    ("source", "BRRip", "br ?-?rip|brip"), ("source", "DVDRip", "dvd ?-?rip"), ("source", "DVDScr", "dvd ?-?scr"),
    ("source", "HDTV", "hd ?-?tv(?: ?rip)?"), ("source", "TVRip", "tv ?-?rip"), ("source", "S-Print", "(?:hq )?s ?-?print"),
    ("source", "HDTC", "(?:hq )?hd ?-?tc(?: ?rip)?"), ("source", "HDTS", "(?:hq )?hd ?-?ts(?: ?rip)?"),
    ("source", "HDCAM", "hd ?-?cam(?: ?rip)?|cam ?-?rip"), ("source", "SDTVRip", "sd ?-?tv ?-?rip"),
    ("source", "DTHRip", "dth ?-?rip"), ("source", "TSRip", "ts ?-?rip"), ("source", "TeleSync", "(?:hd ?)?tele ?sync"),
    ("source", "TeleCine", "(?:hd ?)?tele ?cine"),
    ("print", "CAM", "(?:hq ?)?cam"), ("print", "DVD", "dvd[59]?"), ("print", "BluRay", "bd"),  # words too: see is_print()
    ("video", "10bit", "10 ?-?bits?"), ("video", "HDR10+", r"hdr ?10 ?(?:\+|plus)"), ("video", "HDR", "hdr(?: ?10)?"),
    ("video", "DV", "dv|do ?vi|dolby vision"), ("video", "IMAX", "imax"), ("video", "60fps", "60 ?fps"),
    ("codec", None, r"[hx]\.? ?26[45]"), ("codec", "HEVC", "hevc"), ("codec", "H.264", "avc"), ("codec", "AV1", "av1"),
    ("audio", None, r"(?:ddpa?|dd\+|dd|e-?ac-?3|ac-?3|(?:he-?)?aac|dts(?:[ -]?hd)?(?: ?ma)?|truehd|flac|opus)"
                    r"(?: ?[1-7](?:[ .][01])?)?(?: atmos)?"),
    ("audio", None, "[268]ch"), ("channels", None, r"[257][ .][01]"),
    ("subs", None, rf"(?:{_ANY_LANGUAGE}|{_ANY_SHORT})[ -]?(?:subs?|subtitles?|subbed)"),  # "PerSub"
    ("subs", "ESub", "e ?-?subs?|esubt?|subs?|subtitles?|subbed"), ("subs", "MSub", "m(?:ulti)? ?-?subs?"),
    ("dub", "Studio Dub", "studio ?-?dub(?:bed)?"), ("dub", "Fan Dub", "fan ?-?dub(?:bed)?"), ("dub", "HQ Dub", "hq ?-?dub(?:bed)?"),
    ("dub", "Dubbed", "dub(?:bed)?"), ("audio_type", "Dual Audio", "dual(?: ?-?audio)?"),
    ("audio_type", "Multi Audio", "multi(?: ?-?audio)?"),
    ("edition", "Uncut", "uncut"), ("edition", "Unrated", "unrated"), ("edition", "Extended", "extended(?: cut| edition)?"),
    ("edition", "Director's Cut", "directors?(?: s)?'?s? cut"), ("edition", "Remastered", "remastered"),
    ("pack", "Combined", "combined"), ("pack", "Complete", "complete(?:d)?(?: season| series)?|full season|all episodes"),
    *(("platform", name, f"(?:on )?(?:{words})") for name, words in _PLATFORMS.items()),
    ("platform", None, rf"(?:{_BEFORE_WEB})(?= web)"),
    *(("languages", name, words) for name, (words, _) in _LANGUAGES.items()),
    *(("short", name, words) for name, (_, words) in _LANGUAGES.items()),
    *(("cut", name, "|".join(name[:k] for k in range(4, len(name)))) for name in _LANGUAGES if len(name) > 4),  # see is_cut()
    ("movie", "", r"full (?:hd )?movies?"),
    ("junk", "", r"org(?:inal)?|original|audio|hq|hd|proper|movies?|(?:hot )?(?:web ?)?series|"
                 r"south|hollywood|bollywood|new|esu?|msu?|x2?|[a-z]"),
]
_SCAN = re.compile("|".join(rf"(?P<r{i}>(?<![^\W_])(?:{p})(?![^\W_]))" for i, (_, _, p) in enumerate(_RULES)), re.I)
# These can be a part of a title ("Hindi Medium", "Uncut Gems"); the others end it
_WEAK = {"languages", "short", "edition", "pack", "dub", "audio_type", "platform", "junk", "movie", "subs", "channels",
         "print"}
_AUDIO = {"ddp": "DDP", "ddpa": "DDP", "dd+": "DDP", "eac3": "DDP", "dd": "DD", "ac3": "DD", "aac": "AAC", "heaac": "AAC",
          "dts": "DTS", "dtshd": "DTS-HD", "dtsma": "DTS-HD MA", "dtshdma": "DTS-HD MA", "truehd": "TrueHD", "flac": "FLAC",
          "opus": "Opus"}
_CHANNELS = {"2ch": "2.0", "6ch": "5.1", "8ch": "7.1", 1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1"}

# Caption lines that are no name
_NO_NAME = re.compile(r"^\W*(?:file\s*)?(?:size\W*\d|type\W|media\W|join\b|duration\b)", re.I)
# Uploader tags found in front of 5 or more different titles that are also there without them
_MORE_TAGS = (
    "nrdramaa|mallu movies|mobile mm|new movies (?:1st)?ontg|new movie 07|newrelease|newreleasedmovies2000|cinematic world|"
    "runningmovies(?:hd)?|cinema beacon|cinemaa? company|cinema villa|cenima villa|cinema library|filmy hub4u|m hj|"
    "\\w+ linkz+`?|linkzz mbbs|links|(?:bm|cb|fc|kdash|swm) links|m2links|cb netflix|fαιвεяsgαтє|αнмα∂ ?[ƒf]αιв[єε]я[ѕs]|"
    "Ꮶᗞᗩᔑᕼ ᕼᗴᐯᑕ|ᎡtᏴt|BᏔF|filmeh کانال فیلمه|tm l(?:mo|cm|hm)|moviesworld(?:738|bkp)|gmovies hub|movies inc|"
    "omkv movies|the 4x team|sy ms|filmy4wap xyz|streamershub|dmovies|bollywe{1,2}bholly|tentkotta|movies4u(?: bid| vip)?|"
    "clipmate movie|clipmatezone|shivaay cineverse|ucmovie|spaciousbackup|llmovie|f&t|bt movies hd filmsclub04|zzmovie100|"
    "otthd(?:flix)?|cinehut|netflix villa(?: original)?|maporiginals|movies 1782|rowdystudios|copy of|sky movies hx?d|"
    "adult moviex|streaming moviess|hevc moviesz|moviestudioabhi|ck moviez|ckmovies|movie fanatics|alpacinodump|fiosionleech|"
    "mallu rockers|a2movies|filmone movies|dubbedmovies|nexleech|southtamilall1?|tif [hb]w|top movies29|trolldcompany|filmdue|"
    "uteam|hindi movie|hindi fhd movies|berlinks45|mfmix(?:hindi|south)|a2zmovieclub|king tv ofcc|rkdzone|limited edition bio|"
    "eliteflix official|smm official|emp official|psmofficial|thriller point13|mashobuc|dvdworld|dvdwopw|moviesweb movies2|"
    "brotherwood|word movis|film korean|korean drama hindi|koreanmoviecafe|tgxmovies|dff update|soumenbot|teamcineplex|"
    "vikktech|sports xyz|letsdlu|mlsbd shop|mlwbd com|ottplex|ottpedia|hdhuk|allinonemoviesforall|supplygang30|hindioldmovies|"
    "crimz movies|cyber prime|dailymoviezhunt|movies platform|cts4u|qualitymovies|kgrockers|paravamedia|hdcinema 1|"
    "bollywood movie f|akatsuki media|binodanpriyo(?:movies)?|professorjay2|tamildisk space|desiflix1|cinedoze com|"
    "rshoworiginal|filmzz zzone|hdfilmsarea|jkripz|mcs4u|filemterbaru123|telugu moviez|uhdprime|moviehunt|movies hunt|"
    "rdxmoviezone|filmycab pro|nanthakps|filmyindia1|r mvzz|mishri movies|tamilmoviez|moviezstorm|movies zone(?: 01)?|devhevc|"
    "bob files1?|bullmovieess|(?:1telegram )?movi3shub|dm entertainment|movie blasters1|movie boy|xd originals|team hdt|"
    "team sarkar|maptap team|mc media|(?:mc )?moviecentral|movie time guru|filmy4cab(?: xyz| com| in)?|"
    "1337xhd (?:shop|vip)|troll movies|hotstar tamil|moviezxstreamz|madxmovies|movizilla|mv pd|movie king|media king|"
    "filmtalkies1|and flix|seantaro|scifimovies4u|movies for you|cinemagramz|hollywoodforum|mcsouth|films?lokaya|animerg|"
    "bmsmovies|moviespalace cfd|cinefixr|ifilms ?studios|sb old movie house|rmk old|kingleech|moviezclubb|ruraljat studio|"
    "onlycinemaz|allmoviez|fullyfilmie|cinimaworld|t a d moviez|simplycinema|vpbackup|vpfill|a8ix live|cinemamovietime4u|"
    "top imdb|imdbmedia|all pixo|theprimezone|c4 villa|moonknight media|horek rokom|moviezmedia|gallerymovies|"
    "english movieschannel|streamz|cinemoviehub4u|primejunction|orgprime|pinoymoviess|movielovers2|lizzie uploads|nzbackup|"
    "moviesmustii|moviecollectionz|kd ash|cinemaglitz|filmstore4u|(?:fp|mohlk) mg|titanrockers xyz|unknownmovieserieszone|"
    "rr studioo|indianfilms|kr movies|malluzhub|tgn movie1|heavenrequest|filmyzilaxyz|filterminal|khatrimaza4u|"
    "backupbyjaggi|gtbmovies|moviemadh|toxicmovie12|film sky|cineone|moviexclusive|cm1 mrk|tr moviez|movie cineplex|"
    "spanishmovies|latestengmov|tgnvs|vellithira|moviesin|moviekeralam|pm mallu|movieemanhd|galaxy videos|mkv cine|"
    "hollytamil|bollyarchives|paramount movie torrentfreak|hoichoihok|country fellows|dkboss4|filmy studioo|filmy men|"
    "cloudmovies|moviez time|foreignmovielovers|cszmovies|movsercolx|tgfilmzone|"
    "judas(?! (?:kiss|and))|r a r b g|(?:(?<=join )|(?<=on ))(?:akatsuki|moonknight)|"
    "a?nim k dram|torrentcouch com|serial asia|koreanmovis|latest tvserials first on net|(?:streamershub )?ember|movies blackx|"
    "moviezaddiction(?: vip)?|「 ?panther studio ?」?|deadtoonsindia|seriesclub|kdw|pkv|mwkott|raje movies|"
    "world4ufree cloud|sl animebay|a8ix pw|ikka bakthans|hashhackers|trollmovies|bb movie|ddh|hezz movies|tvseries|"
    "animetoon hindi|nodrakorid|dvdwolrd|blackharbour|watch(?=.* episode \\d+ on )|"
    "subsplease|cbb|avd|4movierulz \\w+|moviesnowtamil|filmy4wap(?: (?:app|blog))?|dsg|cinema petty|a8ix(?: in)?|ott tamil|hdwebmovies|"
    "telugudubbing movies|(?<=join us )bobfiles|clouddrive|lix movies com|world4ufree1|toonshub|beatrice raws|a2z moviez|"
    "u indian movies|united movies|moviecity tg|filmycab com|maptap|rakushun|ffh|fmcallstuffs|"
    "7hitmovies(?: (?:pics|beauty|rodeo|run|stream|dog|diy))?|t m(?! n t)|60fps|bhadu movies|alm s|s s movies|anime series z|none(?= [a-z0-9]+ [a-z0-9]+)|"
    "(?<=www )(?:1tamilmv|1tamilblasters|htpmovies|tamilmv) \\w+|1tamilmv|1tamilblasters|htpmovies|•")
# Short ones count only when they are written like this, and not when they are the title: "AVA 2020 720p"
_SHORT_TAGS = (
    "PFM|H[Ww]|MLM|IM(?! NOT)|CF|CV|C[Ww]|C[Kk]|OB|KMH|CG|MC|CP|FC|PM(?! Narendra)|MZM|KML|MSM|CB(?! Strike)|MF(?! Ghost)|CPR|DFBC|GC|FP|"
    "CT|TF|CM|CL|TC|YM|FCA|MP|MMT|JM|AVA|RWD|M3(?! ?GAN)|M[Ww]K|MH|FB|AMH|DTMW|B[Ww]F|SDW|MPC|MCU|MEMA|NC|HN|MFB|MFA|TMV|DMX|"
    "HCF|XROW|MT|MB|MW|AM(?! I )|MJ|ML|TM|DnO|NMT|[Nn]mt|bz|Title(?! Role)|"
    r"Dubbed|H[Dd]|ALL(?= [A-Z0-9]\S*[a-z])")
# Tags in front of the episode, with the title behind it: "TIF S04 E06 Prison Break 720p", but not "TWD S01E02 Guts"
_EPISODE_TAGS = re.compile(
    r"^(?:TIF|TH(?:L? HD)?|D&O|KR|CH|YDF|FSK|M[Ww]K|[Aa]1505|[Nn]illo|TMC|DD|ADL|CG|CPR|DFBC|ML|ALL|Film[Ss]erial|Korean|"
    r"Abolfazl|Brewfiles) (?=(?:[Ss] ?\d+ ?)?[Ee][Pp]? ?\d+ (?!\d{3,4}p|(?i:web|hdrip|hdtv|bluray|hindi|end)\b)[^\W\d])")
# Uploader tags that stand in front of titles, and release groups that can stand after the episode number
_TAGS = re.compile(
    r"^(?:(?:tg|telegram|channel|join(?:(?: and support)? us)?|www)\s+)*"
    r"(?:(?:(?:new )?hindi dramaa|vip movies backup|akatsuki media|moonknight media|bull?movie{2,}(?:ss)?(?: join us on telegram)?|(?:m ?hj|m h j)(?: series)?|d glm|seouldl)\s*(?=\S)|hindi drama\s+|"
    r"(?:jesseverse|theprofffesorr|clipmatemovies|goblininhindi|dramaost|ottxstream|filimo85|"
    r"rickychannel|rarefilms|unratedhd|animeindexofficial|theanimeindex|themoviesboss|mcarchives|dvdwoall|dvdwo|filmserial\w*(?: korean)?|"
    r"movieworld\w+|desimovies|moviezday|niloofarss\d*|kaizokumovies|animestreamers|apdbackup|alpacinodump|moviezzclub|dramatichub|moviesclubxyz\d*|highway100bittu|hevchubx|"
    r"mwklinks|desihdflix|mcparadiso|moviesflicker|cinemacompany\d*|tamilrockers|tbpindex|marathihdcinema|mkvcinemas|"
    r"toonworld4all|(?:x265 )?e4e|filmfeve|1xbet|cinevood|bollyflix|hdhub4u|vegamovies|tamilblasters|movie bazar|cinemaa boxoffice|"
    r"tamil linkzz|mm linkz|i m d b|f khj|c v|dk drama|movies zone media|movies hub alpha(?: official)?|file movies uploaded|"
    r"netflix villa original|movies4u vip|hbmoviesfun|bullmoviee|korean series|serial ?korean|wmr|cvm|"
    r"(?:fbm|tgm|cc|mm|mc) (?:new(?! (?:york|year|gods|world|police|delhi|girl|bandits|life|order)\b)|(?-i:OLD|ALL HD|ALL)|series)|"
    r"fbm tamil|fbm|cc|mm)(?:\s+|(?=[A-Z0-9])(?<=\w{8}))|"
    # not before a year: "Vellithira 2003" is a film
    rf"(?:(?:{_MORE_TAGS})\s+|(?-i:{_SHORT_TAGS})\s+(?!(?:\d{{3,4}}p|(?:s|e|ep) ?\d+|season|mkv|mp4)\b))"
    r"(?!(?:19|20)\d\d\b(?! (?:19|20)\d\d)))+", re.I)
_GROUPS = re.compile(
    r"^(?:by .*|new episode|intermedia|telly|psa|pahe|archie|primefix|extraflix|persub|imediashare|galaxytv|"
    r"galaxyrg|moviehunt|rarbg|vista|avk|seriesland4u|filmterminal|lubokvideo|skymovieshd|moviesmod|moviesverse|mkvcage|ganool|yts|tvseriesx|\d+)\b.*$", re.I)
_BEHIND = re.compile(r"(?<=\w) (?:thlakorn|fanszz\d?|hardsub|softsub)$", re.I)
_SMALL_CAPS = str.maketrans("ᴀʙᴄᴅᴇꜰғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡʏᴢ×", "abcdeffghijklmnopqrstuvwyzx")
_LABEL = re.compile(r"^\W*(?:(?:file|movie|series)\s*)?(?:name|title|movie|series|file)\W*[:➠➤»=~∆-]+\W*", re.I)
_MORE = re.compile(  # "🔊 Audio : Hindi, English" in a caption
    r"^\W*(audio|languages?|lang|subtitles?|subs?|quality|season|episodes?|year|released?)\W*[:➠➤»=~-]+\s*(.+)", re.I)


def _plain(text):
    """Styled letters as normal ones: "𝗡𝗲𝘄 Nᴀᴍᴇ" -> "New Name"."""
    return unicodedata.normalize("NFKC", text or "").translate(_SMALL_CAPS)


def _squash(text):
    return re.sub(r"[\W_]+", "", text.lower())


_LINES = "(?:360|480|540|576|720|1080|1440|2160)"


def _add_p(text):
    """"Dark 2019 720" -> "Dark 2019 720p", but not "Gintama 360": a detail has to stand before the number."""
    m = re.search(r"(?<!episode)(?<!ep)(?<!\be) (" + _LINES + r")( p)?(?![^\W_])", text, re.I)
    if not m or re.search(r"\d{3,4}p\b", text, re.I):
        return text
    kind = lambda mark: _RULES[int(mark.lastgroup[1:])][0]
    rest = text[m.end():].strip()
    after = _SCAN.match(rest)
    if m[2] or (any(kind(mark) not in _WEAK | {"size"} for mark in _SCAN.finditer(text[:m.start()]))
                and (not rest or after and kind(after) not in ("junk", "year"))):
        return f"{text[:m.start()]} {m[1]}p{text[m.end():]}"
    return text


def _read(text):
    """The details written in one name. Lists for the ones that can be there more than once."""
    text = re.sub(r"\s+", " ", re.sub(r"[\[\](){}【】|,;~\"“”]+|\s[-+:]+(?=\s)|\s\+", " ", text)).strip(" -:")
    found = {"languages": [], "video": [], "subtitles": [], "groups": 0, "tagged": bool(_TAGS.match(text))}
    text = re.sub(r"\b(s\d\de\d\d|(?:19|20)\d\d)(?=\d{3,4}p\b)", r"\1 ", text, flags=re.I)  # "2015720p"
    # "2018Tamil", "2020S01E02", but not "The 1970s", "1920x1080", "2010bit" and "2000MB"
    text = re.sub(r"(?<![^\W_])((?:19[2-9]|20[0-4])\d)(?=[^\W\d_])(?!(?:p|s|bit|[kmg]b(?:ps)?|x(?!26\d)\d+)(?![^\W_]))", r"\1 ", text, flags=re.I)
    text = re.sub(rf"^(?:0\d{{3}} )?(hevc|hq)({_LINES}p) (.+)", r"\3 \1 \2", text, flags=re.I)  # "0757 hevc720p Jailer"
    # "BluRay720p", "720pHD", "1080px265", but not codes like "TUA720pE04"
    word = r"(?:[^\W\d_]*(?![^\W_])|[xh]26\d|hevc|av1)"
    text = re.sub(rf"([^\W\d_]{{2}})({_LINES}p)(?={word})(?!.*\b{_LINES}p\b)", r"\1 \2", text, flags=re.I)
    text = re.sub(rf"(?<![^\W_])({_LINES}p)(?=[^\W\d_])(?!p\b)(?={word})(hevc(?=10bit))?", r"\1 \2 ", text, flags=re.I)
    text = re.sub(r"(?<=\d)(?=x26[45](?!\d))", " ", text, flags=re.I)  # "DD 5 1x265"
    text = re.sub(r"\b(360|480|540|720) (?:hs|hardsub|softsub)\b(?! web)", r"\1p", text, flags=re.I)
    text = re.sub(r"(?<=\w)(?: (?:anime )?series z| ?sl ?animebay)\b", "", text, flags=re.I)  # tags behind the title
    text = _add_p(text)
    text = re.sub(r"^(?:tg|telegram)\s+(?=\S+ \S)", "", _TAGS.sub("", text), flags=re.I)
    text = _EPISODE_TAGS.sub("", text)
    text = re.sub(r"^(ep?\d+) (\d+ filmserial)", r"\1-\2", text, flags=re.I)  # "Ep9 10 FilmSerial Korean Signal"
    text = re.sub(r"^(ep?(?: ?\d+|\d+-\d+) )(.+)", lambda m: m[1] + _TAGS.sub("", m[2]), text, flags=re.I)  # "Ep5 niloofarss902 Signal"
    text = re.sub(r"^(ep? ?\d+) END (?=\S)", r"\1 ", text, flags=re.I)  # "E10 END Strangers From Hell"
    if not re.search(r"\b(?:s ?\d|e(?:p|pisodes?)? ?\d|season\b|\d+x\d|(?:19|20)\d\d\b)", text, re.I):
        text = re.sub(r"^(\d{1,3}) (?=filmserial)", r"E\1 ", text, flags=re.I)
        text = re.sub(r"^(?!007)(0\d{1,3}) (?=[^\W\d])(?!hevc|hq)", r"E\1 ", text, flags=re.I)  # "0320 One Piece"
    elif not re.search(r"\b(?:s ?\d|e(?:p|pisodes?)? ?\d|season\b)", text, re.I):
        text = re.sub(r"^0[1-9] (?=[^\W\d])", "", text)  # "08 Live and Let Die 1973": a number in a list of films
    # "0901 480p Mumbaikar": the date in front, "HEVC Batman Begins 2005": the quality or the codec
    text = re.sub(r"^(?:0\d{3} (?=\d{3,4}p ))?((?:(?:\d{3,4}p|[hx]26[45]|hevc|bluray|hdts|s print) (?:• ?)?)+)(.+)", r"\2 \1", text, flags=re.I)
    marks = [(m, *_RULES[int(m.lastgroup[1:])][:2]) for m in _SCAN.finditer(text)]

    def gap(n):  # the words between two marks
        return text[marks[n - 1][0].end() if n else 0:marks[n][0].start() if n < len(marks) else len(text)].strip(" -:&'")

    def is_print(n):  # "2023 1080p CAM x264", but not "Nanny Cam 2014" and "S01E05 Cam Girl"
        if gap(n) or all(what in _WEAK for _, what, _ in marks[:n]):
            return False
        return marks[n - 1][1] not in ("se", "episode", "season", "junk") or (n + 1 < len(marks) and not gap(n + 1))

    def is_part(n):  # "2021 1080p part001", "2023 S01 Part 2", but not "Dune Part 2 720p" and "S01E05 The Wedding Part 1"
        number = re.search(r"\d+", marks[n][0][0])[0]
        before = next((k for k in range(n - 1, -1, -1) if marks[k][1] not in ("junk", "part")), None)
        if len(number) == 3:
            return True
        if before is not None and marks[before][1] in ("se", "episode"):
            return not text[marks[before][0].end():marks[n][0].start()].strip(" -:")
        if any(what not in _WEAK | {"part"} and m.start() for m, what, _ in marks[:n]):
            return True
        # "De Dhakka Part 01 1080p": written by new_name() for a film without a year
        return number[0] == "0" and not gap(n + 1)

    def is_cut(n):  # Telegram cut "1080p Hindi Telu" off there, but not "The One With Russ 1080p" and "S01E02 Japan"
        k = n
        while k and not gap(k) and marks[k - 1][1] == "junk":
            k -= 1
        return (k and not gap(k) and marks[k - 1][1] not in ("se", "episode", "season", "cut")
                and not gap(n + 1) and (n + 1 == len(marks) or marks[n + 1][1] != "cut"))  # "Mala Sinha" is a name

    marks = [mark for n, mark in enumerate(marks) if mark[1] != "cut" or is_cut(n)]
    marks = [(m, "languages" if what == "cut" else what, value) for m, what, value in marks]
    marks = [mark for n, mark in enumerate(marks) if mark[1] != "part" or not gap(n) or gap(n + 1) or n + 1 == len(marks)
             or marks[n + 1][1] != "year" or re.search(r"\d{3}", mark[0][0])]  # "Dune Part 2 2024" is a title
    parts = [m[0] for m, what, _ in marks if what == "part"]
    marks = [mark for n, mark in enumerate(marks) if mark[1] != "part" or is_part(n)]
    marks = [mark for n, mark in enumerate(marks) if mark[1] != "print" or is_print(n)]
    marks = [mark for n, mark in enumerate(marks) if mark[0][0].lower() != "bangla" or not gap(n)
             or gap(n + 1) or n + 1 == len(marks) or marks[n + 1][1] != "year"]  # "Bhooth Bangla 2026" is a title

    def in_title(n):  # a year that belongs to the title: "1917 2019", "Scam 1992 The Harshad Mehta Story S01E01"
        if n + 1 < len(marks) and marks[n + 1][1] == "year" and not gap(n + 1):
            return True
        following = next((what for _, what, _ in marks[n + 1:] if what not in _WEAK), "")
        return marks[n][0].start() == 0 or (bool(gap(n + 1)) and following in ("year", "se", "season", "episode"))

    def sure(n):  # "Hin", "Kor" next to another detail; "Dan", "Ben" only next to a language or the sound: they are names too
        near = [marks[k][1] for k, words in ((n - 1, gap(n)), (n + 1, gap(n + 1))) if not words and 0 <= k < len(marks)]
        wanted = ({"languages", "short", "audio", "channels", "audio_type", "dub", "subs"} if marks[n][2] not in _COMMON
                  else {what for _, what, _ in marks} - {"se", "episode", "season", "junk"})
        return any(what in wanted for what in near)

    # the title: everything before the first mark that ends it, without the weak words at its end
    end = next((n for n, (m, what, _) in enumerate(marks) if what not in _WEAK and m.start() > 0
                and not (what == "year" and in_title(n))), len(marks))
    first = end
    while first and marks[first - 1][0].start() > 0 and not gap(first):
        what, before = marks[first - 1][1], text[:marks[first - 1][0].start()].strip()
        sound = what == "channels" and first > 1 and marks[first - 2][1] == "languages" and not gap(first - 1)  # "Hindi 5 1"
        if not sound and what not in _WEAK - {"junk", "short", "platform", "channels"}:
            break
        in_hindi = marks[first - 1][2] == "Hindi" and re.search(r"\w in$", before, re.I)  # "Chip In Hindi S01E13"
        if re.search(r"\b(?:the|an?|no|in|of|and|my)$", before, re.I) and not in_hindi:  # "The English 2022"
            break
        first -= 1
    title = text[:marks[first][0].start() if first < len(marks) else len(text)].strip(" -:&'")
    if not title or marks and marks[0][0].start() == 0 and marks[0][1] in ("se", "episode", "season"):
        first = 0  # "E06 Start Up 2020 540p": the title comes after the episode
        title = ""
        start = next((n for n in range(1, len(marks) + 1) if gap(n)), None)
        if start:  # up to the next detail, with the weak words in it: "E05 My Roommate is a Gumiho 720p"
            stop = next((n for n in range(start, len(marks)) if marks[n][1] not in _WEAK), len(marks))
            while stop > start and not gap(stop):
                stop -= 1
            while start > 1 and len(marks[start - 1][0][0]) == 1:  # "E11 A Poem a Day", "E01 L U C A The Beginning"
                start -= 1
            title = text[marks[start - 1][0].end():marks[stop][0].start() if stop < len(marks) else len(text)].strip(" -:&'")
    elif first < len(marks) and marks[first][2] == "Hindi":
        title = re.sub(r"(?<=\w) in$", "", title, flags=re.I)
    # "Naruto 014", "One Piece 506 720p": the episode, but not "Rx 100", "Class of 07" and anything with a year
    title = _BEHIND.sub("", title)
    number = re.fullmatch(r"(.*[^\W\d].*?) (0\d{1,3}|[1-9]\d\d|1[01]\d\d)(?: (0\d{1,3}|[1-9]\d\d))?", title)
    if number and (re.search(r" (?:19\d|20[0-2])$", text) or re.fullmatch(_LINES, number[2]) and "quality" not in [w for _, w, _ in marks]):
        # "Wonder Woman 201": the year was cut off there, "Argo 720": the quality
        number = None
    if (number and not any(what in ("se", "season", "episode", "year") for _, what, _ in marks)
            and not re.search(r"\b(?:of|rx|siren|dial|section|villa|family|manzil|prisoner|article|room|area|code|part|movie|dubbed|hindi)$", number[1], re.I)):
        title, found["episode"] = number[1], _range([n for n in number.groups()[1:] if n])
    found["title"] = title.title() if title.islower() and marks else title

    for n, (m, what, value) in list(enumerate(marks))[first:]:
        numbers = re.findall(r"\d+", m[0])
        if what == "se":
            found.setdefault("season", numbers[0])
            found.setdefault("episode", _range(numbers[1:3]))
        elif what == "season":
            found.setdefault("season", numbers[0])
            found.setdefault("seasons", numbers)
        elif what == "episode":
            found.setdefault("episode", _range(numbers[:2]))
        elif what in ("languages", "short"):
            if value not in found["languages"] and (what == "languages" or sure(n)):
                found["languages"].append(value)
        elif what == "video":
            if value not in found["video"]:
                found["video"].append(value)
        elif what == "subs" and value is None:  # "English Subs", but "Hindi ESub" is Hindi sound with English subtitles
            language = next(k for k, (words, short) in _LANGUAGES.items() if re.match(rf"(?:{words}|{short})[ -]?sub", m[0], re.I))
            found["subtitles"].append(language)
            found.setdefault("subs", _subs([language]))
        elif what in ("audio", "channels"):
            _add_audio(found, m[0].lower())
        elif what == "codec" and value is None:
            found["codec"] = f"{'x' if m[0][0] in 'xX' else 'H.'}26{m[0][-1]}"  # better than a bare "HEVC"
        elif what == "quality" and value is None:
            found.setdefault("quality", m[0].lower())
        elif what == "platform" and value is None:
            found.setdefault("platform", m[0].upper())
        elif what in ("year", "part"):
            found.setdefault(what, m[0])
        elif what not in ("size", "junk", "movie"):
            found.setdefault(what, value)
        found["groups"] += what not in ("junk", "movie", "short", "part")
        after = what == "part" and n and marks[n - 1][1] in ("se", "episode")  # "S01E05 Part 01 The Wedding"
        if (what in ("se", "episode") or after) and "episode_title" not in found:
            end = next((k for k in range(n + 1, len(marks)) if marks[k][1] != "junk"), len(marks))
            while end > n + 1 and not gap(end):
                end -= 1
            name = text[m.end():marks[end][0].start() if end < len(marks) else len(text)].strip(" -:&'")
            if end == len(marks):  # "Part 2 1": "1080p" was cut off
                name = re.sub(r"(part ?\d+) \d$", r"\1", name, flags=re.I)
            name = _BEHIND.sub("", name)
            if name != title and re.search(r"[^\W\d_]{2}", name) and not _GROUPS.match(name) and len(name.split()) <= 12:
                found["episode_title"] = name
    if "uhd" in found:  # "UHD BluRay 1080p" is 1080p
        found.setdefault("quality", found["uhd"])
    for part in parts:
        if part.lower() not in f"{found['title']} {found.get('episode_title')}".lower():
            found.setdefault("part", part)
    return found


def _subs(languages):
    return "MSub" if len(languages) > 1 else "ESub" if languages in ([], ["English"]) else f"{languages[0]} Sub"


def _range(numbers):
    """["1", "3"] for episodes 1 to 3, but one number for "S01E01 Episode 1"."""
    return numbers if len(numbers) > 1 and int(numbers[1]) > int(numbers[0]) else numbers[:1]


def _add_audio(found, text):
    """"ddp5 1 atmos" -> DDP 5.1 Atmos. The first codec and the first channels are kept."""
    codec = re.match(r"[a-z][a-z+\- ]*(?:3|hd)?(?: ?ma)?", text)
    codec = _AUDIO.get(re.sub(r"[ -]", "", codec[0].replace("atmos", "")).strip()) if codec and "ch" not in text else None
    channels = re.search(r"([1-7])[ .]([01])", text)
    found.setdefault("codecs", codec) if codec else None
    if channels or text in _CHANNELS:
        found.setdefault("channels", f"{channels[1]}.{channels[2]}" if channels else _CHANNELS[text])
    if "atmos" in text or text.startswith("ddpa"):
        found["atmos"] = "Atmos"


def _from_caption(caption, name):
    """(the details in the caption's line that names this file, the details in lines like "Audio : Hindi")."""
    best, best_score, more = {}, 0, {}
    words = set(re.findall(r"[^\W_]+", name["title"].lower())) - {"the", "a", "of"}
    for line in re.split(r"[\n|]+|[❤️🍿]+", _plain(caption)):
        labelled = _MORE.match(line)
        if labelled:
            what, value = labelled[1].lower(), _read("x " + clean_name(labelled[2] + " ")[0])
            if what.startswith("sub"):
                more["subtitles"] = value["languages"] or value["subtitles"]
            elif what.startswith(("aud", "lang")):
                more["languages"] = value["languages"]
            elif what.startswith(("sea", "epi")) and re.match(r"\d{1,4}(?!\d|p)", labelled[2].strip()):
                number = re.match(r"\d+", labelled[2].strip())[0]
                more["season" if what[0] == "s" else "episode"] = number if what[0] == "s" else [number]
            elif what[0] in "qyr":
                more.update({k: value[k] for k in ("quality", "source", "print", "year") if value.get(k)})
            continue
        if _NO_NAME.match(line):
            continue
        line, named = _LABEL.subn("", re.sub(r"^(?:(?!%[\da-fA-F]{2})[^\w\[({@])+", "", line))
        line = re.split(r"(?<=[. ](?:mkv|mp4|avi))\b", line, flags=re.I)[0]  # words after the file name don't belong to it
        line = re.sub(r"[. ](mkv|mp4|avi)$", r".\1", line, flags=re.I)
        details = _read(clean_name(line)[0]) if re.search(r"[^\W\d_]{2}", line) else None
        if not details or not details["title"]:
            continue
        own = set(re.findall(r"[^\W_]+", details["title"].lower()))
        same = len(words & own) / len(words) if words else 0
        end, whole = _squash(details["title"]), _squash(name["title"])
        same = max(same, whole.endswith(end) and len(end) > max(3, len(whole) * 0.3))  # without the uploader's tag
        score = same * 10 + details["groups"] + ("part" in details)
        if (same >= 0.5 or not words or (name["groups"] == 0 and (named or details["groups"] >= 2 or details.get("part", 0) == name.get("part")))) and score > best_score:
            best, best_score = details, score
    return best, more


def _title(name, caption):
    """The better one of the two titles: without an uploader's tag, and not cut off."""
    a, b = name["title"], caption.get("title", "")
    if not b or (name["groups"] and not caption["groups"]):
        return a
    if a and name["tagged"] and _squash(b).endswith(_squash(a)):  # "Mallu Movies Kaaval", in the caption "Movies Kaaval"
        return a
    if not a or not name["groups"]:
        return b
    short, long = sorted((a, b), key=lambda t: len(_squash(t)))
    if _squash(long).endswith(_squash(short)) and not name["tagged"]:
        # "Jesseverse Persuasion" and "Persuasion", but "The Boys" and "Boys"
        front = long[:len(long) - len(short)].strip().lower()
        return long if front in ("the", "a", "an") or short[:1].islower() or (long is a and len(front.split()) > 2) else short
    return a


def read_details(file_name, caption="", info=None, heard=None):
    """What a file is, as text for each of FIELDS ("" when it is not known).
    info: probe() of the file. heard: the languages the AI heard, one for each audio track (None: not understood)."""
    name = _read(clean_name(_plain(file_name))[0] if file_name else "")
    front = _plain(file_name).split("|")[0]
    if front != _plain(file_name) and _TAGS.sub("", front + " ").strip():  # "Tezaab Full Movie | Anil Kapoor | Hindi"
        name.update({key: value for key, value in _read(clean_name(front)[0]).items() if value})
    line, more = _from_caption(caption or "", name)
    first = lambda *keys: next((source[key] for key in keys for source in (name, line, more) if source.get(key)), None)
    longest = lambda key: max((source.get(key) or [] for source in (name, line, more)), key=len)

    d = dict.fromkeys(FIELDS, "")
    d["title"] = _title(name, line)
    for key in ("year", "episode_title", "quality", "platform", "source", "codec", "audio_type", "subs", "edition", "pack", "dub"):
        d[key] = first(key) or ""
    if line.get("episode_title") and _squash(line["episode_title"]).startswith(_squash(d["episode_title"])):
        d["episode_title"] = line["episode_title"]  # the name was cut off there
    d["source"] = d["source"] or first("print") or ""  # "Cam HDTS" is HDTS
    if d["source"] == "WEB" and str(line.get("source", "")).startswith("WEB"):
        d["source"] = line["source"]
    d["video"] = " ".join(longest("video"))
    season, episode, seasons = first("season"), first("episode"), first("seasons") or []
    if episode and (line.get("episode") or [])[:1] == episode:
        episode = line["episode"]  # "S01E01" in the name, "S01E01T03" in the caption: the name was cut off there
    d["season"] = season.zfill(2) if season else ""
    d["episode"] = "-".join(e.zfill(2) for e in episode) if episode else ""
    d["se"] = (f"S{d['season']}" if season else "") + ("E" + d["episode"].replace("-", "-E") if episode else "")
    if len(seasons) > 1 and not episode:
        d["season"] = "-".join(s.zfill(2) for s in seasons)
        d["se"] = "S" + d["season"].replace("-", "-S")
    part = re.findall(r"\d+", first("part") or "")  # "Dune Part 2" says it already, but "Dune Part 2 2024 part002" is a split file
    if part and (part[0][0] == "0" or not re.search(rf"\bpart ?-? ?0?{int(part[0])}\b", f"{d['title']} {d['episode_title']}", re.I)):
        d["se"] = f"{d['se']} Part {'-'.join(n[-2:].zfill(2) for n in part)}".strip()
    languages, subtitles = longest("languages"), longest("subtitles")
    codec, channels = first("codecs"), first("channels")

    if info and info["streams"]:
        tracks = [s for s in info["streams"] if s["type"] == "audio"]
        languages = audio_languages(tracks, languages, heard)
        in_file = list(dict.fromkeys(n for s in info["streams"] if s["type"] == "subtitle" and (n := _language(s["language"]))))
        subtitles = in_file or subtitles
        if any(s["type"] == "subtitle" for s in info["streams"]):
            d["subs"] = d["subs"] or _subs(in_file)
        d["quality"] = d["quality"] or _quality(info["width"], info["height"])
        video = next((s["codec"] for s in info["streams"] if s["type"] == "video"), "")
        d["codec"] = d["codec"] or {"hevc": "H.265", "h264": "H.264", "av1": "AV1", "vp9": "VP9"}.get(video, "")
        if tracks:
            codec = codec or _AUDIO.get(tracks[0]["codec"] or "", "")
            channels = channels or _CHANNELS.get(tracks[0]["channels"], "")
            d["audio_type"] = {1: "", 2: "Dual Audio"}.get(len(tracks), "Multi Audio")
    d["audio"] = " ".join(p for p in (codec, channels, name.get("atmos") or line.get("atmos")) if p)
    d["languages"], d["subtitles"] = " + ".join(languages), ", ".join(subtitles)
    d["audio_type"] = d["audio_type"] or {0: "", 1: "", 2: "Dual Audio"}.get(len(languages), "Multi Audio")
    return d


def audio_languages(tracks, named, heard=None):
    """The languages of a file: what the AI heard, else what the tracks say, else the ones in its name."""
    said = [_language(t["language"]) for t in tracks]
    if heard:
        said = [h or s for h, s in zip(heard, said)]
    known = list(dict.fromkeys(s for s in said if s))
    if None not in said and (set(named) <= set(known) or heard and all(heard)):
        return known
    # a track without a language, or the name says something else
    return list(dict.fromkeys(named + known)) if len(named) < len(tracks) else named


def file_details(file_name, old_name, caption, info):
    """The details for a caption. The new name counts first, then the old name and the old caption."""
    details = read_details(file_name, f"{old_name or ''}\n{caption or ''}", info)
    return {**details, "title": _read(clean_name(file_name)[0])["title"]}


def must_listen(details, info):
    """True when neither the tracks nor the name can tell the languages, so the AI has to listen to the file."""
    tracks = [s for s in info["streams"] if s["type"] == "audio"]
    said = {_language(t["language"]) for t in tracks}
    named = {n for n in details["languages"].split(" + ") if n}
    return bool(tracks) and (None in said and len(named) < len(tracks) or not named <= said and None not in said)


def _language(code):
    """The name of a track's language: "hin" -> "Hindi"."""
    return next((name for name, (_, short) in _LANGUAGES.items() if (code or "").lower() in short.split("|")), lang_name(code))


def _quality(width, height):
    """1920x800 is 1080p too: wide films have fewer lines."""
    lines = max(height or 0, (width or 0) * 9 / 16)
    return next((f"{q}p" for q in (2160, 1440, 1080, 720, 576, 480, 360, 240) if lines >= q * 0.93), "")


# ------------------------------------------------------------------ writing names and captions

_VARIABLE = re.compile(r"\{(\w+)\}")
CAPTION_FIELDS = {"filename": "Dark S02E07 1080p.mkv", "filesize": "1.2 GB", "duration": "0:52:10", **FIELDS}


def field_list(fields):
    """The words a user can write, each with its example, for a Telegram message in HTML."""
    return "\n".join(f"<code>{{{name}}}</code> {example}" for name, example in fields.items())


def new_name(template, details, ext):
    """A file name from a format like "{title} {se} [{quality}]". What is not known leaves no gap or empty brackets.
    A format without spaces is written without them: "{title}.{se}" -> "The.Boys.S01E02"."""
    if not details["languages"] and "{audio_type}" not in template:
        details = {**details, "languages": details["audio_type"]}  # better than nothing: "Dual Audio"
    template = template.replace("S{season}E{episode}", "{se}")
    glue = "" if " " in template.strip() else "." if "." in template else "_" if "_" in template else ""
    # "(Season {season})" goes with its text when nothing in it is known
    text = re.sub(r"[\[(][^\[\]()]*[\])]",
                  lambda m: m[0] if any(details.get(w, "?") for w in _VARIABLE.findall(m[0]) or "?") else " ", template)
    text = _VARIABLE.sub(lambda m: details.get(m[1], m[0]), text)
    text = re.sub(r"[\[({][\s._+-]*[\])}]", " ", re.sub(r'[<>:"/\\|?*]', " ", safe_name(text)))
    text = re.sub(r"([\[(])\s+|\s+([\])])", r"\1\2", re.sub(r"\s+", " ", text))
    text = re.sub(r"(?: - )(?:- )+", " - ", text).strip(" -_.")
    if glue:
        text = re.sub(r"\s*\+\s*", "+", text.replace(details["audio"], re.sub(r" (?=\d\.\d)", "", details["audio"])))  # DDP5.1
        text = re.sub(rf"{re.escape(glue)}{{2,}}", glue, text.replace(" ", glue)).strip(" -_.")
    return _fit(text, ext)


def _fit(base, ext):
    """Not longer than a disk allows (255 bytes; one Hindi letter takes 3)."""
    return (base.encode()[:230].decode(errors="ignore").rstrip(" -_.") or "file") + ext


def add_tag(file_name, tag):
    """The user's own tag in front of a name, written the way the name is: "[TG @Me] Dark S02E07", "[TG @Me].Dark.S02E07"."""
    if not tag or file_name.startswith(tag):
        return file_name
    base, ext = split_ext(file_name)
    return _fit(tag + ("." if "." in base and " " not in base else " ") + base, ext)


# What stays in a name that is too long. Then comes the tag, and then the other details, the most important first.
_MUST = ("title", "year", "se", "season", "episode", "part", "quality")
_EXTRAS = ("languages", "source", "platform", "edition", "pack", "video", "dub", "audio_type", "codec", "audio", "subs", "words")

_WORD = r"(?:[^\W_]|[\u0900-\u0eff])+"  # \w leaves out the vowel signs of Indian letters


def _too_long(base):
    """Telegram writes "_" for every gap and cuts a name at the first gap after 63 letters (seen in 88,000 real names)."""
    return bool(re.search(r"[\W_]", re.sub(r"[^\w@:+]+", "_", base).strip("_")[63:]))


def _parts(base):
    """Where each detail stands in a name: [[start, end, what], ...]. "words" is text that is no detail, like an episode's title."""
    text, front = re.sub("[._]", " ", base), 0
    for m in _SCAN.finditer(text):  # "[1080p] [WEB-DL] Dark (2017)": the title comes after these
        if re.search(_WORD, text[front:m.start()]) or _RULES[int(m.lastgroup[1:])][0] in _WEAK | {"year"}:
            break
        front = m.end()
    name = base[front:].replace("_", " ")
    # A name that has only dots would look like one link: "Search.WWW.S01E08"
    found = _read(clean_name((name if " " in name.strip() else name.replace(".", " ")) + ".mkv")[0])
    words = re.findall(_WORD, re.sub(r" part \d+$", "", found["title"], flags=re.I))  # "Part 2" stays when the title gets shorter
    title = re.compile(r"[\W_]*".join(words), re.I).search(base, front) if words else None
    parts, seen = [[title.start(), title.end(), "title"]] if title else [], set()
    for m in _SCAN.finditer(text):
        what, value, _ = _RULES[int(m.lastgroup[1:])]
        if title and m.start() < title.end() and m.end() > title.start():
            continue
        what = {"uhd": "quality", "channels": "audio"}.get(what, what)
        if what in ("short", "cut") and value in found["languages"]:
            what = "languages"
        if what == "print" and value == found.get("print") and not found.get("source"):
            what = "source"
        if what in _MUST and (what in seen or what in ("season", "episode") and "se" in seen) or what not in _MUST + _EXTRAS:
            what = "words"
        seen.add(what)
        parts.append([m.start(), m.end(), what])
    parts.sort()
    ends = [0] + [end for _, end, _ in parts]
    for start, end in zip(ends, [start for start, _, _ in parts] + [len(base)]):  # the text between two details
        text = re.search(rf"{_WORD}(?:.*{_WORD})?", base[start:end])
        if text:
            parts.append([start + text.start(), start + text.end(), "words"])
    if not title and any(what == "words" for _, _, what in parts):
        min(part for part in parts if part[2] == "words")[2] = "title"
    result = []
    for part in sorted(parts):
        if result and part[2] == result[-1][2] and not re.search(r"[\[\](){}]", base[result[-1][1]:part[0]]):
            result[-1][1] = part[1]  # "Hindi + English" stays together
        else:
            result.append(part)
    return result


def _without(base, parts):
    """The name without these parts, and without the gaps and empty brackets they would leave."""
    for start, end, _ in sorted(parts, reverse=True):
        base = base[:start] + "\0" + base[end:]
    before = None
    while before != base:
        before, base = base, re.sub(r"[\[({][\s._+,&\0-]*\0[\s._+,&\0-]*[\])}]", "\0", base)

    def joint(m):
        if m.string[:m.start()][-1:] in "[({" or m.string[m.end():][:1] in "])}":  # "" is in both: the start or the end
            return ""
        return min((gap for gap in re.split("\0+", m[0]) if gap), key=len, default=" ")
    return re.sub(r"[\s._+,&\0-]*\0[\s._+,&\0-]*", joint, base).strip(" -_.+,&")


def short_name(file_name, tag=None, keep_tag=False):
    """A name that Telegram doesn't cut. The title, year, episode and quality come first, then the tag, then the rest.
    keep_tag: the tag stays at any cost, and the title gets shorter instead."""
    base, ext = split_ext(file_name)
    if not _too_long(base):
        return file_name
    base = safe_name(decode(base))
    front = re.match(re.escape(tag) + r"[\s._-]*", base)[0] if tag and base.startswith(tag) else ""
    base = base[len(front):]
    parts = _parts(base)
    extras = sorted((p for p in parts if p[2] not in _MUST), key=lambda p: _EXTRAS.index(p[2]))
    if front and not keep_tag and _too_long(front + _without(base, extras)):
        front = ""
    title = next((p for p in parts if p[2] == "title"), None)
    if title and _too_long(front + _without(base, extras)):
        whole, end = base[:title[1]], title[1]
        ends = [m.end() for m in re.finditer(_WORD, whole) if m.end() > title[0]]
        for end in ends[-2::-1] + list(range(ends[0] - 1, title[0], -1)):  # word by word, then letter by letter
            if not _too_long(front + _without(base, extras + [[end, title[1], "title"]])):
                break
        return front + _without(base, extras + [[end, title[1], "title"]]) + ext
    for part in extras[:]:
        rest = [p for p in extras if p is not part]
        if not _too_long(front + _without(base, rest)):
            extras = rest
    return front + _without(base, extras) + ext


def clean_tag(text):
    """A user's tag as it can stand in a file name. Empty when there is none or it is too long."""
    tag = " ".join(re.sub(r'[<>"/\\|?*]', " ", text).split())
    return tag if len(tag) <= 40 else ""


def format_error(template):
    """What is wrong with a user's name format, or None."""
    unknown = [word for word in re.findall(r"\{(.*?)\}", template) if word not in FIELDS]
    if unknown:
        return f"I don't know {', '.join(f'{{{word}}}' for word in unknown)}."
    return None if "{title}" in template else "The format needs {title}."


def example_name(template, tag):
    """How a file is named with this format and tag, for the settings pages."""
    known = FIELDS
    if template in (NAME_FORMAT, DOT_FORMAT):  # a usual file does not have all of it
        known = {**FIELDS, **dict.fromkeys(("year", "edition", "pack", "video", "dub"), "")}
    return add_tag(new_name(template, known, ".mkv"), tag)


_TAG = re.compile(r"</?[A-Za-z][^<>]*>")


def _half_tags(text):
    """The tags of bold text and so on that starts or ends in this text, but is not all in it."""
    tags, before = "".join(_TAG.findall(text)), None
    while tags != before:
        before, tags = tags, re.sub(r"<([\w-]+)[^<>]*></\1>", "", tags)
    return tags


def cut_html(text, room):
    """The first letters of a text with HTML tags. The tags all stay and don't count, and "&#95;" is one letter."""
    short = ""
    for i, bit in enumerate(re.split(rf"({_TAG.pattern}|&#?\w+;)", text)):
        if i % 2 and bit[0] == "<":
            short += bit
        elif room > 0:
            short += bit if i % 2 else bit[:room]
            room -= 1 if i % 2 else len(bit)
    return short


def new_caption(template, values):
    """The user's caption. A part in [ ] is left out, with its text, when a word in it is not known: "[🎬 Season {season}]".
    [[ ]] does the same and shows real brackets: "[[{quality}]]" -> "[1080p]".
    [ ] without such a word is normal text, and so is a link: [text](address).
    ( ) works as in file names: "({year})" is left out when nothing in it is known.
    Bold, links and so on are HTML tags, see with_format(). They stay when they go on after a part that is left out."""
    def gone(text):
        return "\2" + _half_tags(text)

    def bracket(m):
        words = [w for w in _VARIABLE.findall(m[1]) if w in values]
        if not words or any(values[w] for w in words):
            return _VARIABLE.sub(lambda v: v[0] if values.get(v[1], "?") else "\2", m[0])
        return gone(m[1])

    def part(m, real=False):
        words = [w for w in _VARIABLE.findall(m[1]) if w in values]
        if not all(values[w] for w in words):
            return gone(m[1])
        return f"\0{m[1]}\1" if real or not words else m[1]  # \0 and \1: brackets to show, put back below

    def gap(m):
        """One space for what was left out, or none at the start or end of a line or ( ). It is never in bold text."""
        tags, line = _half_tags(m[0]), m.string
        end = re.match("(?:</[^<>]*>)*", tags)[0]
        edge = not m.start() or m.end() == len(line) or line[m.start() - 1] in "\0(" or line[m.end()] in "\1)"
        return end + ("" if edge else " ") + tags[len(end):]

    empty = f"(?:{_TAG.pattern}|[ \2])*\2(?:{_TAG.pattern}|[ \2])*"
    text, before = re.sub(r"\[\[([^\[\]]*)\]\](?!\()", lambda m: part(m, real=True),
                          re.sub(r"(?<!\])\(([^()\[\]\n]*)\)", bracket, template)), None
    while text != before:  # from the inside out: "[Season {season}[ Episode {episode}]]"
        before, text = text, re.sub(r"\[([^\[\]]*)\](?!\()", part, re.sub(rf"(?<!\])\(({empty})\)", lambda m: gone(m[1]), text))
    left_out = "\2" in text
    if left_out:
        lines, tags = [], ""
        for line in text.split("\n"):
            if "\2" in line:
                line = re.sub(empty, gap, line).strip()
                if not _TAG.sub("", line):  # nothing to see is left of this line
                    tags += line
                    continue
            lines.append(tags + line if line else "")
            tags = "" if line else tags
        text = "\n".join(lines) + tags
    # the library drops a space at the start or end of bold text: "<b>Dark </b>1080p" -> "Dark1080p"
    text = re.sub(r"(?<!\s)(\s+)((?:</[^<>]*>)+)", r"\2\1", text)
    text = re.sub(r"((?:<[^/<>][^<>]*>)+)(\s+)", r"\2\1", text)
    if left_out:
        text = re.sub(r"\n{3,}", "\n\n", text).strip()  # no double gaps
    text = text.replace("\0", "[").replace("\1", "]")
    return cut_html(_VARIABLE.sub(lambda m: literal(values[m[1]]) if m[1] in values else m[0], text), 1024)  # Telegram's limit
