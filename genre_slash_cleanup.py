#!/usr/bin/env python3
"""
genre_slash_cleanup.py
One-time retroactive sweep for concatenated genre tags (comma/semicolon/pipe/
spaced-slash/3+-segment-bare-slash separated, e.g. "Electronic / Wonky / Synth")
that the regular pipeline's DB-driven track list misses because of stale file
paths in music_audit.db. Scans the live filesystem directly and reuses the
same split_genre_value()/fix_concatenated_genres() logic already fixed in
plex_tag_writer.py, so behavior is identical to what runs nightly.

Run:
    source ~/music_env/bin/activate
    python3 genre_slash_cleanup.py
"""

import os
import logging
import requests
from pathlib import Path
from dotenv import load_dotenv

from plex_tag_writer import fix_concatenated_genres

load_dotenv(Path(__file__).parent / ".env")

MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/Volumes/data/media/music")
SUPPORTED_EXTENSIONS = {".flac", ".mp3"}
UNSUPPORTED_EXTENSIONS = {".wav", ".m4a", ".opus", ".aiff", ".ogg"}

PLEX_HOST = os.environ.get("PLEX_HOST", "http://localhost:32400")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
PLEX_MUSIC_SECTION = os.environ.get("PLEX_MUSIC_SECTION", "3")

LOG_PATH = str(Path(__file__).resolve().parent / "logs/genre_slash_cleanup.log")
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
    log.info("Starting retroactive concatenated-genre cleanup (live filesystem scan)")
    log.info(f"Music root: {MUSIC_ROOT}")

    scanned = fixed = unchanged = skipped_format = errors = 0

    for i, fp in enumerate(walk_music_files(MUSIC_ROOT)):
        scanned += 1
        ext = Path(fp).suffix.lower()
        if ext in UNSUPPORTED_EXTENSIONS:
            skipped_format += 1
            continue

        result = fix_concatenated_genres(fp)
        if result:
            fixed += 1
            if fixed % 500 == 0:
                log.info(f"  {fixed} files fixed so far ({scanned} scanned)...")
        else:
            unchanged += 1

        if scanned % 10000 == 0:
            log.info(f"  Scanned {scanned} files so far...")

    log.info("\n--- SLASH/CONCATENATION CLEANUP COMPLETE ---")
    log.info(f"  Scanned: {scanned}")
    log.info(f"  Fixed: {fixed}")
    log.info(f"  Unchanged: {unchanged}")
    log.info(f"  Skipped (unsupported format): {skipped_format}")

    if fixed > 0:
        log.info("Triggering Plex rescan...")
        trigger_plex_rescan()
    else:
        log.info("No tags changed -- skipping Plex rescan")


if __name__ == "__main__":
    run()
