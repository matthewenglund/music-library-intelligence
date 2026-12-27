#!/usr/bin/env python3
"""
genre_dash_cleanup.py
One-time retroactive fix for genre tags written before 2026-07-31 containing
raw Discogs "Genre---Style" labels (e.g. "Electronic---Deep House") instead of
just the style ("Deep House"). Only touches files where a genre value actually
contains "---"; leaves everything else untouched.

Run:
    source ~/music_env/bin/activate
    python3 genre_dash_cleanup.py
"""

import os
import logging
import requests
from pathlib import Path
from dotenv import load_dotenv

from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, ID3NoHeaderError, TCON
from mutagen import MutagenError

load_dotenv(Path(__file__).parent / ".env")

MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/Volumes/data/media/music")
SUPPORTED_EXTENSIONS = {".flac", ".mp3"}
UNSUPPORTED_EXTENSIONS = {".wav", ".m4a", ".opus", ".aiff", ".ogg"}

PLEX_HOST = os.environ.get("PLEX_HOST", "http://localhost:32400")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
PLEX_MUSIC_SECTION = os.environ.get("PLEX_MUSIC_SECTION", "3")

LOG_PATH = str(Path(__file__).resolve().parent / "logs/genre_dash_cleanup.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler()]
)
log = logging.getLogger(__name__)


def walk_music_files(root):
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext in SUPPORTED_EXTENSIONS or ext in UNSUPPORTED_EXTENSIONS:
                yield os.path.join(dirpath, fname)


def clean_dash_genres(file_path):
    """If any genre value contains '---', replace it with just the text after
    the last '---'. Returns True if the file was modified."""
    ext = Path(file_path).suffix.lower()

    if ext in UNSUPPORTED_EXTENSIONS:
        return None  # signals "skipped, unsupported format" -- not an error

    try:
        if ext == ".flac":
            audio = FLAC(file_path)
            raw = audio.get("genre", [])
            if not any("---" in g for g in raw):
                return False
            cleaned = [g.split("---")[-1] if "---" in g else g for g in raw]
            audio["genre"] = cleaned
            audio.save()
            return True

        elif ext == ".mp3":
            try:
                audio = ID3(file_path)
            except ID3NoHeaderError:
                return False
            if "TCON" not in audio:
                return False
            raw = audio["TCON"].text
            if not any("---" in g for g in raw):
                return False
            cleaned = [g.split("---")[-1] if "---" in g else g for g in raw]
            audio["TCON"] = TCON(encoding=3, text=cleaned)
            audio.save(file_path)
            return True

    except (MutagenError, Exception) as e:
        log.warning(f"Error cleaning [{Path(file_path).name}]: {e}")
        return None

    return False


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
    log.info("Starting retroactive Genre---Style tag cleanup")
    log.info(f"Music root: {MUSIC_ROOT}")

    scanned = fixed = unchanged = skipped_format = errors = 0

    for i, fp in enumerate(walk_music_files(MUSIC_ROOT)):
        scanned += 1
        result = clean_dash_genres(fp)
        if result is True:
            fixed += 1
            if fixed % 500 == 0:
                log.info(f"  {fixed} files fixed so far ({scanned} scanned)...")
        elif result is False:
            unchanged += 1
        elif Path(fp).suffix.lower() in UNSUPPORTED_EXTENSIONS:
            skipped_format += 1
        else:
            errors += 1

        if scanned % 10000 == 0:
            log.info(f"  Scanned {scanned} files so far...")

    log.info("\n--- DASH CLEANUP COMPLETE ---")
    log.info(f"  Scanned: {scanned}")
    log.info(f"  Fixed: {fixed}")
    log.info(f"  Unchanged (no dash pattern found): {unchanged}")
    log.info(f"  Skipped (unsupported format): {skipped_format}")
    log.info(f"  Errors: {errors}")

    if fixed > 0:
        log.info("Triggering Plex rescan...")
        trigger_plex_rescan()
    else:
        log.info("No tags changed -- skipping Plex rescan")


if __name__ == "__main__":
    run()
