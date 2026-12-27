#!/usr/bin/env python3
"""
Label Normalization Script
Reads tracks.label from music_audit.db, cleans and normalizes raw label strings,
and writes results to a track_labels table.

Reads from the DB (no file access needed -- music_audit.py already extracted
the raw tag). Safe to re-run: drops and recreates track_labels each time.

Run on processing machine:
    source ~/music_env/bin/activate
    python3 label_normalize.py
"""

import os
import re
import sqlite3
import logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

DB_PATH = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "")
LOG_PATH = str(Path(__file__).resolve().parent / "logs/label_normalize.log")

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
# LABEL MAP
# Format: "raw value (lowercase, brackets stripped)" -> "canonical label"
# Covers common variant spellings. Everything else passes through as-is.
# None = discard (not a real label).
# ---------------------------------------------------------------------------
LABEL_MAP = {
    # Junk / non-labels
    "self-released":            None,
    "self released":            None,
    "independent":              None,
    "indie":                    None,
    "unsigned":                 None,
    "unknown":                  None,
    "none":                     None,
    "n/a":                      None,
    "not on label":             None,
    "promo":                    None,
    "white label":              None,
    "bootleg":                  None,
    "various":                  None,

    # Electronic / Dance
    "warp records":             "Warp",
    "warp recordings":          "Warp",
    "ninja tune":               "Ninja Tune",
    "ninja tune ltd":           "Ninja Tune",
    "ninja tune limited":       "Ninja Tune",
    "xl recordings":            "XL Recordings",
    "xl":                       "XL Recordings",
    "rephlex":                  "Rephlex",
    "rephlex records":          "Rephlex",
    "planet mu":                "Planet Mu",
    "hyperdub":                 "Hyperdub",
    "r&s records":              "R&S",
    "r&s":                      "R&S",
    "r & s records":            "R&S",
    "trax records":             "Trax",
    "dance mania":              "Dance Mania",
    "kompakt":                  "Kompakt",
    "ostgut ton":               "Ostgut Ton",
    "ostgut-ton":               "Ostgut Ton",
    "fabric":                   "fabric",
    "fabric records":           "fabric",
    "metalheadz":               "Metalheadz",
    "hospital records":         "Hospital Records",
    "ram records":              "RAM Records",
    "defected records":         "Defected",
    "mute records":             "Mute",
    "mute":                     "Mute",
    "bbe music":                "BBE",
    "bbe":                      "BBE",
    "mo' wax":                  "Mo' Wax",
    "mowax":                    "Mo' Wax",
    "mo wax":                   "Mo' Wax",
    "4ad":                      "4AD",
    "4 a.d.":                   "4AD",
    "ghostly international":    "Ghostly International",
    "ghostly":                  "Ghostly International",
    "kranky":                   "Kranky",
    "temporary residence ltd":  "Temporary Residence",
    "temporary residence limited": "Temporary Residence",
    "temporary residence":      "Temporary Residence",
    "stones throw records":     "Stones Throw",
    "stones throw":             "Stones Throw",
    "stones throw music":       "Stones Throw",

    # Hip Hop / R&B
    "def jam recordings":       "Def Jam",
    "def jam records":          "Def Jam",
    "def jam":                  "Def Jam",
    "interscope records":       "Interscope",
    "interscope":               "Interscope",
    "aftermath records":        "Aftermath",
    "aftermath entertainment":  "Aftermath",
    "death row records":        "Death Row",
    "death row":                "Death Row",
    "bad boy records":          "Bad Boy",
    "bad boy entertainment":    "Bad Boy",
    "roc-a-fella records":      "Roc-A-Fella",
    "roc-a-fella":              "Roc-A-Fella",
    "rawkus records":           "Rawkus",
    "rawkus":                   "Rawkus",
    "duck down records":        "Duck Down",
    "duck down":                "Duck Down",
    "rhymesayers entertainment": "Rhymesayers",
    "rhymesayers":              "Rhymesayers",
    "anticon records":          "Anticon",
    "anticon":                  "Anticon",
    "anticon.":                 "Anticon",
    "aloe city wrld":           "Aloe City Records",
    "decon records":            "Decon",

    # Jazz
    "blue note records":        "Blue Note",
    "blue note":                "Blue Note",
    "prestige records":         "Prestige",
    "prestige":                 "Prestige",
    "impulse!":                 "Impulse!",
    "impulse records":          "Impulse!",
    "impulse":                  "Impulse!",
    "verve records":            "Verve",
    "verve":                    "Verve",
    "ecm records":              "ECM",
    "ecm":                      "ECM",
    "riverside records":        "Riverside",
    "riverside":                "Riverside",
    "columbia records":         "Columbia",
    "columbia":                 "Columbia",

    # Indie / Alternative
    "sub pop records":          "Sub Pop",
    "sub pop":                  "Sub Pop",
    "domino records":           "Domino",
    "domino":                   "Domino",
    "matador records":          "Matador",
    "matador":                  "Matador",
    "merge records":            "Merge",
    "merge":                    "Merge",
    "rough trade records":      "Rough Trade",
    "rough trade":              "Rough Trade",
    "factory records":          "Factory",
    "factory":                  "Factory",
    "4ad records":              "4AD",
    "beggars banquet records":  "Beggars Banquet",
    "beggars banquet":          "Beggars Banquet",
    "touch and go records":     "Touch and Go",
    "touch and go":             "Touch and Go",
    "drag city":                "Drag City",

    # Major labels
    "rca records":              "RCA",
    "rca":                      "RCA",
    "atlantic records":         "Atlantic",
    "atlantic":                 "Atlantic",
    "epic records":             "Epic",
    "epic":                     "Epic",
    "virgin records":           "Virgin",
    "virgin":                   "Virgin",
    "island records":           "Island",
    "island":                   "Island",
    "mercury records":          "Mercury",
    "mercury":                  "Mercury",
    "decca records":            "Decca",
    "decca":                    "Decca",
    "emi":                      "EMI",
    "emi records":              "EMI",
    "capitol records":          "Capitol",
    "capitol":                  "Capitol",
    "elektra records":          "Elektra",
    "elektra":                  "Elektra",
    "geffen records":           "Geffen",
    "geffen":                   "Geffen",
    "warner bros. records":     "Warner Bros.",
    "warner bros records":      "Warner Bros.",
    "warner bros.":             "Warner Bros.",
    "warner brothers records":  "Warner Bros.",
    "a&m records":              "A&M",
    "a&m":                      "A&M",
    "arista records":           "Arista",
    "arista":                   "Arista",
    "polydor records":          "Polydor",
    "polydor":                  "Polydor",
    "motown records":           "Motown",
    "motown":                   "Motown",
    "stax records":             "Stax",
    "stax":                     "Stax",
    "chess records":            "Chess",
    "chess":                    "Chess",
    "atlantic records":         "Atlantic",
}

# Patterns to strip from raw label strings before map lookup.
# Applied in order -- first match wins for each pattern type.
BRACKET_RE = re.compile(r'\s*[\[\(][^\]\)]*[\]\)]\s*$')   # trailing [cat#] or (cat#)
MULTI_SPACE_RE = re.compile(r'\s+')


def clean_raw(raw):
    """Strip catalog numbers and normalize whitespace from a raw label string."""
    if not raw:
        return None
    s = raw.strip()
    # Remove trailing bracketed content (catalog numbers, years, etc.)
    s = BRACKET_RE.sub('', s).strip()
    # Collapse internal whitespace
    s = MULTI_SPACE_RE.sub(' ', s)
    return s or None


def normalize_path(file_path):
    """Remap file paths to the canonical MUSIC_ROOT mount point.
    Handles macOS remounting a NAS volume at /Volumes/name-1/ instead of /Volumes/name/.
    """
    if not MUSIC_ROOT:
        return file_path
    canonical_prefix = MUSIC_ROOT.rstrip("/")
    # Extract just the volume name portion (/Volumes/data from /Volumes/data/media/music)
    parts = canonical_prefix.split("/")
    if len(parts) < 3:
        return file_path
    canonical_vol = "/" + "/".join(parts[1:3])  # e.g. /Volumes/data
    # Replace any /Volumes/name-N/ variant with the canonical volume name
    normalized = re.sub(r'^/Volumes/[^/]+-\d+(?=/)', canonical_vol, file_path)
    return normalized


def normalize_label(raw):
    """Return canonical label name, or None to discard."""
    cleaned = clean_raw(raw)
    if not cleaned:
        return None

    key = cleaned.lower()

    if key in LABEL_MAP:
        return LABEL_MAP[key]

    # Not in map -- keep the cleaned value as-is
    return cleaned


def init_label_table(conn):
    conn.executescript("""
        DROP TABLE IF EXISTS track_labels;
        CREATE TABLE track_labels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id INTEGER NOT NULL,
            file_path TEXT NOT NULL,
            raw_label TEXT,
            canonical_label TEXT,
            FOREIGN KEY (track_id) REFERENCES tracks(id)
        );
        CREATE INDEX IF NOT EXISTS idx_tl_track_id ON track_labels(track_id);
        CREATE INDEX IF NOT EXISTS idx_tl_canonical ON track_labels(canonical_label);
        CREATE INDEX IF NOT EXISTS idx_tl_file ON track_labels(file_path);
    """)
    conn.commit()


def run():
    log.info("Starting label normalization")
    conn = sqlite3.connect(DB_PATH)
    init_label_table(conn)
    cursor = conn.cursor()

    tracks = conn.execute("SELECT id, file_path, label FROM tracks").fetchall()
    log.info(f"Processing {len(tracks)} tracks")

    total = 0
    no_label = 0
    discarded = 0
    label_counts = {}

    for track_id, file_path, raw_label in tracks:
        if not raw_label or not raw_label.strip():
            no_label += 1
            continue

        canonical = normalize_label(raw_label)

        if canonical is None:
            discarded += 1
            continue

        cursor.execute("""
            INSERT INTO track_labels (track_id, file_path, raw_label, canonical_label)
            VALUES (?, ?, ?, ?)
        """, (track_id, normalize_path(file_path), raw_label.strip(), canonical))

        label_counts[canonical] = label_counts.get(canonical, 0) + 1
        total += 1

        if total % 5000 == 0:
            conn.commit()
            log.info(f"  Processed {total} tracks with labels...")

    conn.commit()

    log.info("\n--- LABEL NORMALIZATION COMPLETE ---")
    log.info(f"  Tracks with label tag:    {total + discarded}")
    log.info(f"  Tracks without label tag: {no_label}")
    log.info(f"  Discarded (junk values):  {discarded}")
    log.info(f"  Distinct canonical labels: {len(label_counts)}")

    log.info("\n--- TOP LABELS BY TRACK COUNT ---")
    for label, count in sorted(label_counts.items(), key=lambda x: -x[1])[:100]:
        log.info(f"  {label}: {count}")

    conn.close()
    log.info(f"\nDone. Results in track_labels table in {DB_PATH}")


if __name__ == "__main__":
    run()
