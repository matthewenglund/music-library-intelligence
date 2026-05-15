#!/usr/bin/env python3
"""
plex_tag_writer.py
Writes normalized genres and BPM back to audio file tags using mutagen.
Fill-in-only: never overwrites existing tag values.
Triggers a Plex library rescan only when tags were actually written.

Run:
    source ~/music_env/bin/activate
    python3 plex_tag_writer.py
"""

import os
import json
import sqlite3
import logging
import requests
from pathlib import Path
from dotenv import load_dotenv

from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, ID3NoHeaderError, TCON, TBPM
from mutagen import MutagenError

load_dotenv(Path(__file__).parent / ".env")

ACOUSTIC_DB = os.environ.get("ACOUSTIC_DB", str(Path.home() / "acoustic_features.db"))
GENRE_DB = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
PLEX_HOST = os.environ.get("PLEX_HOST", "http://localhost:32400")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
PLEX_MUSIC_SECTION = os.environ.get("PLEX_MUSIC_SECTION", "3")
DISCOGS_THRESHOLD = float(os.environ.get("TAG_DISCOGS_THRESHOLD", "0.25"))

LOG_PATH = str(Path.home() / "logs/plex_tag_writer.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler()]
)
log = logging.getLogger(__name__)


def load_tracks(genre_conn, acoustic_conn):
    canonical = {}
    for fp, genre in genre_conn.execute(
        "SELECT file_path, canonical_genre FROM track_genres WHERE canonical_genre IS NOT NULL"
    ).fetchall():
        if fp not in canonical:
            canonical[fp] = genre

    acoustic = {}
    for fp, bpm, discogs_json in acoustic_conn.execute(
        "SELECT file_path, bpm, discogs_genres FROM acoustic_features WHERE error IS NULL"
    ).fetchall():
        discogs_top = None
        if discogs_json and discogs_json != "[]":
            try:
                items = json.loads(discogs_json)
                if items and items[0].get("confidence", 0) >= DISCOGS_THRESHOLD:
                    discogs_top = items[0]["genre"]
            except (ValueError, KeyError):
                pass
        acoustic[fp] = {"bpm": bpm, "discogs_top": discogs_top}

    all_paths = set(canonical) | set(acoustic)
    return [
        {
            "file_path": fp,
            "canonical_genre": canonical.get(fp),
            "bpm": acoustic.get(fp, {}).get("bpm"),
            "discogs_top": acoustic.get(fp, {}).get("discogs_top"),
        }
        for fp in all_paths
    ]


def read_existing_tags(file_path):
    ext = Path(file_path).suffix.lower()
    try:
        if ext == ".flac":
            audio = FLAC(file_path)
            return (
                audio.get("genre", [None])[0],
                audio.get("bpm", [None])[0],
            )
        elif ext in (".mp3", ".wav", ".aiff"):
            try:
                audio = ID3(file_path)
            except ID3NoHeaderError:
                return None, None
            return (
                str(audio["TCON"]) if "TCON" in audio else None,
                str(audio["TBPM"]) if "TBPM" in audio else None,
            )
    except (MutagenError, Exception):
        pass
    return None, None


def write_tags(file_path, genre=None, bpm=None):
    ext = Path(file_path).suffix.lower()
    written = False
    try:
        if ext == ".flac":
            audio = FLAC(file_path)
            if genre:
                audio["genre"] = [genre]
                written = True
            if bpm:
                audio["bpm"] = [str(round(bpm))]
                written = True
            if written:
                audio.save()
        elif ext == ".mp3":
            try:
                audio = ID3(file_path)
            except ID3NoHeaderError:
                audio = ID3()
            if genre:
                audio["TCON"] = TCON(encoding=3, text=genre)
                written = True
            if bpm:
                audio["TBPM"] = TBPM(encoding=3, text=str(round(bpm)))
                written = True
            if written:
                audio.save(file_path)
    except (MutagenError, Exception) as e:
        log.warning(f"Error writing [{Path(file_path).name}]: {e}")
        return False
    return written


def trigger_plex_rescan():
    if not all([PLEX_HOST, PLEX_TOKEN, PLEX_MUSIC_SECTION]):
        log.warning("Plex credentials not fully configured -- skipping rescan")
        return
    try:
        r = requests.get(
            f"{PLEX_HOST}/library/sections/{PLEX_MUSIC_SECTION}/refresh",
            headers={"X-Plex-Token": PLEX_TOKEN},
            timeout=10
        )
        if r.status_code in (200, 204):
            log.info("Plex library rescan triggered")
        else:
            log.warning(f"Plex rescan returned status {r.status_code}")
    except Exception as e:
        log.warning(f"Failed to trigger Plex rescan: {e}")


def run():
    genre_conn = sqlite3.connect(GENRE_DB)
    acoustic_conn = sqlite3.connect(ACOUSTIC_DB)

    log.info("Loading track data...")
    tracks = load_tracks(genre_conn, acoustic_conn)
    log.info(f"Tracks to evaluate: {len(tracks)}")

    written = skipped = errors = missing = 0

    for i, track in enumerate(tracks):
        fp = track["file_path"]

        if not os.path.exists(fp):
            missing += 1
            continue

        existing_genre, existing_bpm = read_existing_tags(fp)

        genre_to_write = None if existing_genre else (track["canonical_genre"] or track["discogs_top"])
        bpm_to_write = None if existing_bpm else (track["bpm"] if track["bpm"] and track["bpm"] > 0 else None)

        if not genre_to_write and not bpm_to_write:
            skipped += 1
            continue

        if write_tags(fp, genre=genre_to_write, bpm=bpm_to_write):
            written += 1
            if written % 500 == 0:
                log.info(f"  {written} tags written...")
        else:
            errors += 1

    genre_conn.close()
    acoustic_conn.close()

    log.info(f"\n--- TAG WRITE COMPLETE ---")
    log.info(f"  Written:  {written}")
    log.info(f"  Skipped (tags already present): {skipped}")
    log.info(f"  Missing files: {missing}")
    log.info(f"  Errors: {errors}")

    if written > 0:
        log.info("Triggering Plex rescan...")
        trigger_plex_rescan()
    else:
        log.info("No new tags written -- skipping Plex rescan")


if __name__ == "__main__":
    run()
