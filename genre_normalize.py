#!/usr/bin/env python3
"""
Genre Normalization Script
Reads the music_audit.db, re-reads raw multi-value genre tags from files,
normalizes them, and writes clean results to a track_genres table.

Run on processing machine:
    source ~/music_env/bin/activate
    python3 genre_normalize.py
"""

import os
import re
import json
import sqlite3
import logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.wave import WAVE

# --- CONFIG ---
DB_PATH = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
LOG_PATH = str(Path(__file__).resolve().parent / "logs/genre_normalize.log")
# --------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# NORMALIZATION MAP
# Format: "raw value (lowercase)" -> "canonical genre"
# ---------------------------------------------------------------------------
GENRE_MAP = {
    # Hip Hop
    "hip hop": "Hip Hop",
    "hip-hop": "Hip Hop",
    "hip hop/rap": "Hip Hop",
    "hip-hop/rap": "Hip Hop",
    "hip  hop": "Hip Hop",
    "hip-hop/rap|reggae": "Hip Hop",
    "rap": "Hip Hop",
    "rap & hip hop": "Hip Hop",
    "rap & hip-hop": "Hip Hop",
    "hip-hop/rap|reggae": "Hip Hop",
    "rap & hip-hop": "Hip Hop",
    "hip hop/experimental": "Hip Hop",
    "alternative hip hop": "Hip Hop",
    "east coast rap": "Hip Hop",
    "east coast hip hop": "Hip Hop",
    "hardcore rap": "Hip Hop",
    "gangsta rap": "Hip Hop",
    "underground hip hop/rap": "Hip Hop",
    "general hip hop": "Hip Hop",
    "old school hip hop": "Hip Hop",
    "boom bap": "Hip Hop",
    "turntablism": "Hip Hop",
    "ukhh": "Hip Hop",
    "hip-hop/rap": "Hip Hop",
    "hip-hop/rap|reggae": "Hip Hop",
    "hip hop / electronic": "Hip Hop",
    "electronic / hip hop": "Hip Hop",
    "electronic/hip-hop": "Hip Hop",
    "rap": "Hip Hop",
    "hip-hop": "Hip Hop",
    "rap": "Hip Hop",

    # Electronic (broad)
    "electronic": "Electronic",
    "electronica/dance": "Electronic",
    "electronica": "Electronic",
    "electronica & dance": "Electronic",
    "dance/electronic": "Electronic",
    "dance & dj": "Electronic",
    "electronic/rock/experimental": "Electronic",
    "electronica_dance": "Electronic",
    "eletronic": "Electronic",
    "electonic": "Electronic",
    "dance & house": "Electronic",
    "general club dance": "Electronic",
    "general dance": "Electronic",
    "club": "Electronic",
    "dance": "Electronic",
    "dance-classic": "Electronic",
    "dance-pop": "Electronic",
    "dance/dj": "Electronic",

    # House
    "house": "House",
    "deep house": "Deep House",
    "tech house": "Tech House",
    "chicago house": "Chicago House",
    "acid house": "Acid House",
    "garage house": "Garage House",
    "ambient house": "Ambient House",
    "progressive house": "Progressive House",
    "left-field house": "Leftfield House",
    "electro house": "Electro House",
    "minimal house": "Minimal House",
    "ghetto house": "Ghetto House",
    "proto house": "House",
    "funky/vocal/disco/club house": "House",
    "house/classic": "House",
    "house/disco": "House",
    "haunted house": "House",
    "neo-romantic dance / house": "House",
    "broken house": "House",
    "jazzy house": "House",
    "click house": "House",
    "club-house": "House",
    "classic house": "House",
    "disco classics": "Disco",
    "techno detroit deep house": "Detroit Techno",

    # Techno
    "techno": "Techno",
    "dub techno": "Dub Techno",
    "acid techno": "Acid Techno",
    "minimal techno": "Minimal Techno",
    "detroit techno": "Detroit Techno",
    "ambient techno": "Ambient Techno",
    "techno/tech house/minimal": "Techno",
    "techno/dub-techno/minimal": "Techno",
    "techno/minimal/tech house": "Techno",
    "techno, house, minimal": "Techno",
    "experimental dub techno": "Dub Techno",

    # IDM / Experimental Electronic
    "idm": "IDM",
    "idm": "IDM",
    "glitch": "IDM",
    "wonky": "IDM",
    "plunderphonics": "Experimental",
    "experimental": "Experimental",
    "avant-garde": "Experimental",
    "avantgarde": "Experimental",
    "avant-garde jazz": "Experimental Jazz",
    "free improvisation": "Experimental",
    "new age/experimental": "Experimental",
    "experimental/electronica": "Experimental",
    "abstract": "Experimental",
    "abstract down-tempo": "Downtempo",
    "abstract/experimental/electronica/hip-hop/alternative/indie": "Experimental",

    # Ambient / Downtempo
    "ambient": "Ambient",
    "downtempo": "Downtempo",
    "chillwave": "Chillwave",
    "trip hop": "Trip Hop",
    "trip-hop": "Trip Hop",
    "lounge compilation": "Lounge",
    "easy listening": "Easy Listening",
    "new age": "New Age",
    "chill": "Ambient",
    "chill out": "Ambient",
    "arctic ambient": "Ambient",
    "ambient surf": "Ambient",
    "lo-fi": "Lo-Fi",
    "bedroom pop": "Lo-Fi",
    "vaporwave": "Vaporwave",
    "synthwave": "Synthwave",
    "chillwave": "Chillwave",
    "balearic": "Balearic",

    # Disco / Funk / Soul
    "disco": "Disco",
    "nu disco": "Nu Disco",
    "indie dance / nu disco": "Nu Disco",
    "nu disco;re-edits": "Nu Disco",
    "indie dance": "Nu Disco",
    "disco re-edit": "Nu Disco",
    "italo-disco": "Italo Disco",
    "italo disco": "Italo Disco",
    "italo": "Italo Disco",
    "italo boogie": "Italo Disco",
    "space disco": "Disco",
    "daytime disco": "Disco",
    "cosmic disco": "Disco",
    "disco boogie": "Disco",
    "soul - disco": "Soul",
    "soul/disco": "Soul",
    "soul/disc": "Soul",
    "funk": "Funk",
    "soul": "Soul",
    "r&b": "R&B",
    "rnb": "R&B",
    "r & b": "R&B",
    "r&b/soul": "R&B",
    "r&b/urban": "R&B",
    "classic soul & r&b": "R&B",
    "soul and r&b": "R&B",
    "soul and r&b": "R&B",
    "soul/funk": "Funk",
    "funk / soul": "Funk",
    "funk/soul": "Funk",
    "funk & soul": "Funk",
    "funk, jazz, easy listening": "Funk",
    "funk / soul / r&b": "Funk",
    "funk/r&b": "Funk",
    "sweet funk/soul": "Funk",
    "funk comps": "Funk",
    "soulful": "Soul",
    "classic soul": "Soul",
    "soul / hip hop": "Soul",
    "modern soul": "Soul",
    "old school r&b": "R&B",
    "contemporary r&b": "R&B",
    "general r&b": "R&B",
    "pbr&b": "R&B",
    "alternative r&b": "R&B",
    "slow jam": "R&B",
    "urban crossover": "R&B",
    "soul, funk": "Soul",
    "boogie": "Boogie",
    "boogie-funk": "Boogie",
    "boogie funk": "Boogie",
    "afrobeat": "Afrobeat",
    "afro beat": "Afrobeat",

    # Jazz
    "jazz": "Jazz",
    "jazz funk": "Jazz Funk",
    "jazz+funk": "Jazz Funk",
    "jazz-funk": "Jazz Funk",
    "funk-jazz": "Jazz Funk",
    "jazz/funk": "Jazz Funk",
    "fusion": "Jazz Fusion",
    "fusion- jazz": "Jazz Fusion",
    "fusion, aor,": "Jazz Fusion",
    "fusion-jazz": "Jazz Fusion",
    "acid jazz": "Acid Jazz",
    "contemporary jazz": "Contemporary Jazz",
    "cool jazz": "Cool Jazz",
    "post-bop": "Post-Bop",
    "smooth jazz": "Smooth Jazz",
    "soul-jazz": "Soul Jazz",
    "jazz rock": "Jazz Rock",
    "jazz, funk, soul": "Jazz Funk",
    "vocal jazz, soul": "Jazz",
    "jazz vocal": "Jazz",
    "doom jazz": "Experimental Jazz",
    "lounge - jazz": "Lounge",
    "crossover jazz": "Jazz",
    "general jazz": "Jazz",
    "nu jazz": "Jazz",
    "funk / soul; jazz; jazz-funk; disco": "Jazz Funk",
    "funky jazz": "Jazz Funk",

    # Rock / Indie
    "rock": "Rock",
    "indie": "Indie",
    "indie rock": "Indie Rock",
    "alternative": "Alternative",
    "alternative & punk": "Alternative",
    "alternative rock": "Alternative Rock",
    "indie pop": "Indie Pop",
    "indie folk": "Folk",
    "psychedelic rock": "Psychedelic Rock",
    "psychedelic": "Psychedelic Rock",
    "psyc rock": "Psychedelic Rock",
    "progressive rock": "Progressive Rock",
    "symphonic rock": "Progressive Rock",
    "post-rock": "Post-Rock",
    "post-rock": "Post-Rock",
    "krautrock": "Krautrock",
    "classic rock": "Classic Rock",
    "hard rock": "Hard Rock",
    "art rock": "Art Rock",
    "shoegaze": "Shoegaze",
    "new wave": "New Wave",
    "new-wave": "New Wave",
    "post-punk": "Post-Punk",
    "post-punk revival": "Post-Punk",
    "punk": "Punk",
    "power pop": "Power Pop",
    "rock/pop": "Rock",
    "rock and roll": "Rock",
    "rock / blues": "Blues Rock",
    "general rock": "Rock",
    "jangle pop": "Indie Pop",
    "chamber pop": "Indie Pop",
    "sophisti-pop": "Indie Pop",
    "brit pop": "Britpop",
    "britpop": "Britpop",
    "folk rock": "Folk Rock",
    "folk-rock": "Folk Rock",
    "folktronica": "Folk",
    "stoner rock": "Rock",
    "garage-punk": "Punk",
    "alternative pop/rock": "Alternative",
    "altrnrock": "Alternative",
    "indie / pop": "Indie Pop",
    "indie electro": "Indie",
    "indie, electronic": "Indie",
    "indie pop;pop;rock": "Indie Pop",
    "electronic, indie, rock": "Indie",
    "electronic, indie, rock ": "Indie",
    "electro, indie": "Indie",
    "electronic|indie": "Indie",

    # Pop
    "pop": "Pop",
    "pop/funk": "Pop",
    "pop-funk": "Pop",
    "electropop": "Electropop",
    "synthpop": "Synthpop",
    "synth-pop": "Synthpop",
    "dance-pop": "Electropop",
    "europop": "Pop",
    "electronic, pop": "Electropop",
    "electronic/pop": "Electropop",
    "city pop": "City Pop",
    "jpop": "J-Pop",
    "j-pop": "J-Pop",
    "j-pop": "J-Pop",
    "aor": "AOR",

    # Electro / Breaks / Bass
    "electro": "Electro",
    "breaks": "Breaks",
    "breakbeat": "Breaks",
    "broken beat": "Broken Beat",
    "big beat": "Breaks",
    "breakbeat hardcore": "Jungle",
    "drum & bass": "Drum & Bass",
    "drum and bass": "Drum & Bass",
    "jungle": "Jungle",
    "chicago-juke": "Juke",
    "juke": "Juke",
    "footwork": "Juke",
    "b'more": "Baltimore Club",
    "baltimore club": "Baltimore Club",
    "baltimore bass": "Baltimore Club",
    "booty bass": "Bass",
    "bass": "Bass",
    "bassline": "Bass",
    "grime": "Grime",
    "grime/dubstep": "Grime",
    "dubstep": "Dubstep",
    "dubstep / grime / funky": "Dubstep",
    "dubstep, uk garage": "Dubstep",
    "dubstep  grime  funky": "Dubstep",
    "dubstep gutter house": "Dubstep",
    "u.k. garage": "UK Garage",
    "uk garage": "UK Garage",
    "uk funky/4 4 garage/2 step": "UK Garage",
    "garage": "UK Garage",
    "electronic / downtempo / dubstep": "Dubstep",
    "electronic/dnb": "Drum & Bass",

    # Dub / Reggae
    "dub": "Dub",
    "reggae": "Reggae",
    "dance hall": "Reggae",
    "reggaeton": "Reggaeton",

    # Blues / Country / Folk / World
    "blues": "Blues",
    "general blues": "Blues",
    "blues rock": "Blues Rock",
    "country": "Country",
    "folk": "Folk",
    "folk & bluegrass": "Folk",
    "folk, world, & country": "Folk",
    "world": "World",
    "world & folk": "World",
    "world music": "World",
    "international": "World",
    "latin": "Latin",
    "latin rock": "Latin Rock",
    "brazilian": "Brazilian",
    "bossa nova": "Bossa Nova",
    "chanson française": "French Chanson",
    "french chanson": "French Chanson",
    "americana": "Americana",
    "big band": "Jazz",
    "classical": "Classical",
    "contemporary classical": "Classical",
    "singer/songwriter": "Singer-Songwriter",

    # French House (specific enough to keep)
    "french house": "French House",
    "french house ": "French House",

    # Microhouse / Minimal
    "microhouse": "Microhouse",
    "minimal": "Minimal",
    "minimal electronic": "Minimal",
    "minimal techno, house, techno, idm, electro, electronic, minimal": "Minimal Techno",
    "minimal / dancefloor": "Minimal",
    "minimal  dancefloor": "Minimal",

    # Synth
    "synth": "Synth",
    "synth-funk": "Funk",
    "coldwave/synth": "Coldwave",
    "wave": "New Wave",
    "ethereal wave": "Ethereal Wave",
    "witch house": "Witch House",

    # Soundtrack / Other legit
    "soundtrack": "Soundtrack",
    "library": "Library Music",
    "library music": "Library Music",
    "instrumental": "Instrumental",
    "instrumental hip-hop": "Instrumental Hip Hop",
    "children's music": "Children's",
    "comedy": "Comedy",
    "spoken word": "Spoken Word",
    "books & spoken": "Spoken Word",
    "podcast": None,  # discard
    "a cappella": "A Cappella",
    "acapella": "A Cappella",
    "ska": "Ska",
    "metal": "Metal",
    "black metal": "Metal",
    "hard rock": "Hard Rock",
    "thrash metal": "Metal",
    "deathcore": "Metal",
    "screamo": "Metal",
    "horrorcore": "Hip Hop",
    "emo": "Emo",
    "oldies": "Oldies",
    "doo wop": "Oldies",
    "big band": "Jazz",
    "game": "Soundtrack",
    "musical": "Soundtrack",
    "8-bit": "Chiptune",
    "bollywood": "World",
    "kuduro": "World",

    # EBM variants
    "e.b.m": "EBM",
    "techno body music": "EBM",
    "minimal synth": "Coldwave",
    "new romantic": "New Wave",

    # House variants
    "lofi house": "Lo-Fi House",
    "hip house": "House",
    "jackin house": "House",
    "gospel house": "House",
    "hard house": "House",

    # Electronic variants
    "bass music": "Bass",
    "new electronic": "Electronic",
    "pluggnb": "R&B",
    "electro-disco": "Nu Disco",

    # Drum & Bass variants
    "intelligent dnb": "Drum & Bass",
    "ambient jungle": "Jungle",
    "atmospheric drum and bass": "Drum & Bass",
    "liquid": "Drum & Bass",
    "dnb": "Drum & Bass",
    "d&b": "Drum & Bass",

    # Rock variants
    "math rock": "Math Rock",
    "midwest emo": "Emo",
    "gothic rock": "Post-Punk",

    # Folk variants
    "psychedelic folk": "Psychedelic Folk",

    # Jazz variants
    "hard bop": "Jazz",

    # Soul / Funk variants
    "sweet funk": "Funk",
    "pop soul": "Soul",
    "samba soul": "Brazilian",
    "gospel": "Gospel",

    # Misc legit
    "sound collage": "Experimental",
    "progressive": "Progressive Rock",
    "oldschool": "Electronic",
    "groovy": None,
    "groove": None,
    "underground": None,
    "focus": None,
    "chill": "Ambient",
    "experim": "Experimental",

    # Geographic names -- discard (Bandcamp city/country tags)
    "berlin": None,
    "new york": None,
    "new york city": None,
    "london": None,
    "paris": None,
    "milan": None,
    "philadelphia": None,
    "leipzig": None,
    "santiago": None,
    "washington": None,
    "portugal": None,
    "canada": None,
    "réunion": None,
    "reunion": None,
    "switzerland": None,
    "los angeles": None,
    "chicago": None,
    "detroit": None,
    "glasgow": None,
    "amsterdam": None,
    "brussels": None,
    "toronto": None,
    "melbourne": None,
    "tokyo": None,
    "stockholm": None,

    # Artist names used as tags -- discard
    "surgeon": None,
    "speedy j": None,
    "luke slater": None,
    "lady starlight": None,
    "kmru": None,
    "martyn": None,
    "erosie": None,
    "avalon emerson": None,
    "roi perez": None,
    "gerd janson": None,
    "ryan elliott": None,
    "anthony child": None,
    "tom moth": None,
    "konrad sprenger": None,
    "oren ambarchi": None,
    "phillip sollmann": None,
    "altinbas": None,
    "andré galluzzi": None,
    "andre galluzzi": None,

    # Label / venue names used as tags -- discard
    "berghain": None,
    "panorama bar": None,
    "3024": None,
    "omni": None,
    "a-ton": None,
    "broken transmission": None,
    "archive": None,
    "people & blogs": None,

    # Junk / Labels / Useless -- map to None to discard
    "other": None,
    "music": None,
    "unknown": None,
    "unclassifiable": None,
    "various": None,
    "convert": None,
    "duplicate": None,
    "data": None,
    "genre": None,
    "whatever": None,
    "fucking awesome": None,
    "hyperbole": None,
    "styles": None,
    "tapes": None,
    "ep": None,
    "mix cd": None,
    "dj mix": None,
    "remix": None,
    "sound clip": None,
    "satire": None,
    "mashup": None,
    "eskimo": None,
    "forgiveness rock": None,
    "madlib invazion": None,
    "stones throw": None,
    "merck": None,
    "warp": None,
    "all city": None,
    "matador": None,
    "maddecent.com/blog": None,
    "www.maddecent.com": None,
    "blowing up the workshop": None,
    "the broadest beats": None,
    "ab's": None,
    "365 days project": None,
    "christian gangsta rap": None,  # keep as Hip Hop if you want, currently discarding
    "raggamuffingangsterkrunkdubstepsurfrock": None,
    "sister of mercy cover": None,
    "atlanta underground": None,
    "disco-rap": None,
    "disco/80's": "Disco",
    "donk": None,
    "drumstep": "Drum & Bass",
    "slow": None,
    "smooth jamz": "R&B",
    "warehouse": None,
    "divers": None,
    "general club dance": "Electronic",
    "funk / soul / r&b": "Funk",
    "disco / nu disco / re-edits": "Nu Disco",
    "disco / funk / soul": "Funk",
    "disco / edits / funk": "Funk",
    "edits": None,
    "space funk": "Funk",
    "soul/r&b": "R&B",
    "funk, jazz, easy listening": "Jazz Funk",
    "beats / downtempo / wonky": "Downtempo",
    "beats  downtempo": "Downtempo",
    "beat": "Downtempo",
    "beats / downtempo / boogie": "Downtempo",
    "barber beats": "Downtempo",
    "electronic / beats / synth": "Electronic",
    "electronic / boogie / beat / funk": "Funk",
    "electronic / wonky / beats": "IDM",
    "electronic , disco , funk": "Funk",
    "electronic, wonky": "IDM",
    "electronic, minimal": "Minimal",
    "electronic, funk, lo-fi, jazz-funk": "Jazz Funk",
    "electronic, hip hop": "Hip Hop",
    "electronic, pop, rock": "Electronic",
    "electronic / experimental": "Experimental",
    "electronic|dubstep/electronica": "Dubstep",
    "post punk, electronic": "Post-Punk",
    "ambient, downtempo, dub techno, folk, leftfield, techno": "Ambient",
    "downtempo, house, deep house, disco": "Downtempo",
    "downtempo, deep house": "Deep House",
    "house / downtempo": "Downtempo",
    "house, disco": "House",
    "house, breaks, leftfield, ambient, techno": "House",
    "house, techno": "Techno",
    "techno, house, minimal": "Techno",
    "balearic, breaks, dub, minimal": "Balearic",
    "balearic, disco, downtempo": "Balearic",
    "balearic, downtempo, disco": "Balearic",
    "balearic, house, dub, disco": "Balearic",
    "deep house, disco": "Deep House",
    "disco;electronic;garage house;hip hop": "Disco",
    "disco;garage house;electronic;house": "Disco",
    "leftfield, idm, ambient, downtempo": "IDM",
    "synth-pop, leftfield, edits": "Synthpop",
    "nu disco;indie dance": "Nu Disco",
    "soul - disco": "Soul",
    "funk / soul, jazz": "Jazz Funk",
    "jazz, funk, soul": "Jazz Funk",
    "soul, funk": "Soul",
    "soul / hip hop": "Soul",
    "vocal jazz, soul": "Jazz",
    "classic soul & r&b": "R&B",
    "contemporary r&b;electronic;pop": "R&B",
    "alternative hip hop;hip hop": "Hip Hop",
    "punk;hardcore punk;rock": "Punk",
    "jungle;breaks;broken beat;dance;electronica": "Jungle",
    "jungle;electronic": "Jungle",
    "jungle;electronic;drum and bass;breakbeat hardcore": "Jungle",
    "jungle;breakbeat": "Jungle",
    "jungle;breaks": "Jungle",
    "drum and bass;jungle": "Drum & Bass",
    "drum and bass;electronic;jungle": "Drum & Bass",
    "drum and bass;63": "Drum & Bass",
    "ambient;electronic;experimental;idm;techno": "IDM",
    "ambient;electronic;experimental;house;industrial;techno": "Ambient",
    "ambient;breakbeat;electro;electronic": "Electro",
    "ambient;deep house;downtempo;electronic;experimental;house;techno": "Ambient",
    "electronic;house;uk garage": "UK Garage",
    "electronic;house": "House",
    "electronic;house;techno": "Techno",
    "electronic;house;dubstep;progressive house;tech house;post-dubstep;microhouse": "House",
    "electronic;house;techno;french house": "French House",
    "electronic;techno": "Techno",
    "house;deep house;electronic": "Deep House",
    "house;disco;funk;jazz": "House",
    "funk;boogie": "Boogie",
    "funk;soul": "Funk",
    "indie pop;pop;rock": "Indie Pop",
    "minimal techno, house, techno, idm, electro, electronic, minimal": "Minimal Techno",
    "abstract/experimental/electronica/hip-hop/alternative/indie": "Experimental",
    "breakbeat\\instrumental\\downtempo\\electronic\\hip hop": "Breaks",
    "ambient;electronic;experimental;idm;techno": "IDM",
    "electronic/rock/experimental": "Experimental",
    " electronic": "Electronic",
    " ": None,
    "大塚詠一": None,
    "大滝詠一": None,
}

# Discogs sub-genre names (after the --- separator), lowercase keys.
# Checked against GENRE_GROUPS so resolved canonicals appear as named pills.
DISCOGS_SUBGENRE_MAP = {
    # Electronic
    "drum n bass":              "Drum & Bass",
    "nu-disco":                 "Nu Disco",
    "dark ambient":             "Dark Ambient",
    "deep techno":              "Deep Techno",
    "dungeon synth":            "Ambient",
    "halftime":                 "Drum & Bass",
    "industrial":               "Industrial",
    "breakcore":                "Breakcore",
    "progressive breaks":       "Breaks",
    "euro-disco":               "Italo Disco",
    "speed garage":             "UK Garage",
    "trance":                   "Trance",
    "berlin-school":            "Berlin School",
    "ghetto":                   "Ghetto House",
    "new beat":                 "New Beat",
    "power electronics":        "Industrial",
    "chiptune":                 "Chiptune",
    "illbient":                 "Illbient",
    "noise":                    "Noise",
    "ebm":                      "EBM",
    "freestyle":                "Electro",
    "drone":                    "Drone",
    "euro house":               "House",
    "rhythmic noise":           "Industrial",
    "tech trance":              "Trance",
    "tropical house":           "House",
    "goa trance":               "Psytrance",
    "tribal house":             "House",
    "bleep":                    "Bleep Techno",
    "darkwave":                 "Coldwave",
    "hard house":               "House",
    "hardcore":                 "Hardcore",
    "speedcore":                "Hardcore",
    "tribal":                   "Electronic",
    "beatdown":                 "Beatdown",
    # Hip Hop
    "cloud rap":                "Cloud Rap",
    "gangsta":                  "Hip Hop",
    "screw":                    "Screw Music",
    "trap":                     "Trap",
    "conscious":                "Conscious Hip Hop",
    "dj battle tool":           None,
    "hardcore hip-hop":         "Hardcore Hip Hop",
    "jazzy hip-hop":            "Jazz Rap",
    "bounce":                   "Bounce",
    "cut-up":                   None,
    "miami bass":               "Miami Bass",
    # Soul / R&B
    "new jack swing":           "New Jack Swing",
    "neo soul":                 "Neo Soul",
    "p.funk":                   "P-Funk",
    "free funk":                "Funk",
    "swingbeat":                "R&B",
    "rhythm & blues":           "R&B",
    "uk street soul":           "Soul",
    # Rock
    "heavy metal":              "Metal",
    "no wave":                  "Post-Punk",
    "dream pop":                "Dream Pop",
    "arena rock":               "Rock",
    "pop rock":                 "Rock",
    "funeral doom metal":       "Metal",
    "thrash":                   "Metal",
    "coldwave":                 "Coldwave",
    "deathrock":                "Post-Punk",
    "ethereal":                 "Ethereal Wave",
    "atmospheric black metal":  "Metal",
    "depressive black metal":   "Metal",
    "doom metal":               "Metal",
    "post-metal":               "Metal",
    "prog rock":                "Progressive Rock",
    "pub rock":                 "Rock",
    "rock & roll":              "Rock",
    "speed metal":              "Metal",
    "surf":                     "Rock",
    "yé-yé":                    "Pop",
    # Reggae
    "lovers rock":              "Reggae",
    "calypso":                  "World",
    "ragga":                    "Reggae",
    "reggae-pop":               "Reggae",
    # Jazz
    "hard bop":                 "Jazz",
    "afro-cuban jazz":          "Afro-Cuban Jazz",
    "bop":                      "Jazz",
    "latin jazz":               "Latin Jazz",
    "post bop":                 "Post-Bop",
    # Latin
    "mpb":                      "Brazilian",
    "samba":                    "Brazilian",
    "cumbia":                   "Latin",
    # Classical
    "impressionist":            "Classical",
    "contemporary":             "Classical",
    "neo-classical":            "Classical",
    "modern":                   "Classical",
    "post-modern":              "Classical",
    # Pop
    "vocal":                    None,
    "k-pop":                    "K-Pop",
    "kayōkyoku":                "J-Pop",
    "schlager":                 "Pop",
    "ballad":                   "Pop",
    # Folk / World
    "honky tonk":               "Country",
    "indian classical":         "World",
    "pacific":                  "World",
    # Blues
    "harmonica blues":          "Blues",
    # Brass
    "brass band":               "World",
    # Non-Music
    "audiobook":                None,
    "dialogue":                 None,
    "radioplay":                None,
}

# Delimiters to split multi-value genre strings
# Comma included to handle Bandcamp-style tags: "electronic, Berlin, techno"
SPLIT_PATTERN = re.compile(r'[;|/\\,]')

# These are clearly label names or non-genre strings to discard even if not in map
LABEL_PATTERNS = [
    r'^\d{3} days project',
    r'^www\.',
    r'\.com',
    r'^ab\'s$',
]


def is_label_or_junk(value):
    v = value.strip().lower()
    for pattern in LABEL_PATTERNS:
        if re.search(pattern, v):
            return True
    return False


def normalize_genre(raw):
    """Take a raw genre string, split it, normalize each part, return list of canonical genres."""
    if not raw:
        return []

    # Split on common delimiters
    parts = SPLIT_PATTERN.split(str(raw))
    results = set()

    for part in parts:
        part = part.strip()
        if not part:
            continue

        if is_label_or_junk(part):
            continue

        key = part.lower().strip()

        # Handle Discogs-style "Parent---SubGenre" tags.
        # Check GENRE_MAP then DISCOGS_SUBGENRE_MAP on the sub-genre key.
        # If neither matches, skip rather than storing the raw "Parent---SubGenre" string.
        if "---" in key:
            sub_key = key.split("---", 1)[1].strip()
            if sub_key in GENRE_MAP:
                canonical = GENRE_MAP[sub_key]
                if canonical:
                    results.add(canonical)
                continue
            if sub_key in DISCOGS_SUBGENRE_MAP:
                canonical = DISCOGS_SUBGENRE_MAP[sub_key]
                if canonical:
                    results.add(canonical)
                continue
            log.debug(f"Unknown Discogs sub-genre (skipped): '{part}'")
            continue

        if key in GENRE_MAP:
            canonical = GENRE_MAP[key]
            if canonical:
                results.add(canonical)
        else:
            log.debug(f"Unmapped genre: '{part}'")
            results.add(part.strip())

    return sorted(results)


def get_raw_genres_flac(path):
    try:
        audio = FLAC(path)
        return audio.get("genre") or []
    except Exception as e:
        log.warning(f"FLAC read error {path}: {e}")
        return []


def get_raw_genres_mp3(path):
    try:
        tags = ID3(path)
        tcon = tags.get("TCON")
        if tcon is None:
            return []
        # TCON can be a single string or list
        if hasattr(tcon, "text"):
            return tcon.text
        return [str(tcon)]
    except ID3NoHeaderError:
        return []
    except Exception as e:
        log.warning(f"MP3 read error {path}: {e}")
        return []


def get_raw_genres_wav(path):
    try:
        audio = WAVE(path)
        tags = audio.tags
        if not tags:
            return []
        tcon = tags.get("TCON")
        if tcon is None:
            return []
        if hasattr(tcon, "text"):
            return tcon.text
        return [str(tcon)]
    except Exception as e:
        log.warning(f"WAV read error {path}: {e}")
        return []


def get_raw_genres(path):
    ext = Path(path).suffix.lower()
    if ext == ".flac":
        return get_raw_genres_flac(path)
    elif ext == ".mp3":
        return get_raw_genres_mp3(path)
    elif ext == ".wav":
        return get_raw_genres_wav(path)
    return []


def init_genre_table(conn):
    conn.executescript("""
        DROP TABLE IF EXISTS track_genres;
        CREATE TABLE track_genres (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id INTEGER NOT NULL,
            file_path TEXT NOT NULL,
            raw_genre TEXT,
            canonical_genre TEXT,
            FOREIGN KEY (track_id) REFERENCES tracks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_tg_track_id ON track_genres(track_id);
        CREATE INDEX IF NOT EXISTS idx_tg_canonical ON track_genres(canonical_genre);
        CREATE INDEX IF NOT EXISTS idx_tg_file ON track_genres(file_path);
    """)
    conn.commit()


def run():
    log.info("Starting genre normalization")
    conn = sqlite3.connect(DB_PATH)
    init_genre_table(conn)
    cursor = conn.cursor()

    # music_audit.py stores every genre value in tracks.raw_genres, so files are
    # only opened for rows it hasn't filled in yet
    tracks = conn.execute("SELECT id, file_path, raw_genres FROM tracks").fetchall()
    log.info(f"Processing {len(tracks)} tracks")

    total = 0
    no_genre = 0
    read_from_file = 0
    unmapped = set()
    genre_counts = {}

    for i, (track_id, file_path, stored) in enumerate(tracks):
        if stored is not None:
            raw_genres = json.loads(stored)
        else:
            raw_genres = get_raw_genres(file_path)
            read_from_file += 1

        if not raw_genres:
            no_genre += 1
            continue

        all_canonical = set()
        for raw in raw_genres:
            canonical_list = normalize_genre(raw)
            for canonical in canonical_list:
                all_canonical.add((raw, canonical))
                genre_counts[canonical] = genre_counts.get(canonical, 0) + 1

            # Track unmapped values
            key = raw.lower().strip()
            if key not in GENRE_MAP and raw.strip():
                unmapped.add(raw.strip())

        for raw, canonical in all_canonical:
            cursor.execute("""
                INSERT INTO track_genres (track_id, file_path, raw_genre, canonical_genre)
                VALUES (?, ?, ?, ?)
            """, (track_id, file_path, raw, canonical))

        total += 1
        if total % 2000 == 0:
            conn.commit()
            log.info(f"  Processed {total} tracks...")

    conn.commit()

    # Summary
    log.info("\n--- NORMALIZATION COMPLETE ---")
    log.info(f"  Tracks with at least one genre: {total}")
    log.info(f"  Tracks with no genre found: {no_genre}")
    log.info(f"  Read from file (no stored genres): {read_from_file}")
    log.info(f"  Unmapped genre values (kept as-is): {len(unmapped)}")

    log.info("\n--- CANONICAL GENRE COUNTS ---")
    for genre, count in sorted(genre_counts.items(), key=lambda x: -x[1]):
        log.info(f"  {genre}: {count}")

    if unmapped:
        log.info("\n--- UNMAPPED GENRES (review these) ---")
        for g in sorted(unmapped):
            log.info(f"  '{g}'")

    conn.close()
    log.info(f"\nDone. Results in track_genres table in {DB_PATH}")


if __name__ == "__main__":
    run()
