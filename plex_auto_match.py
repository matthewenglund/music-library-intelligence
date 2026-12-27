#!/usr/bin/env python3
"""
Plex Auto-Match for Unmatched Albums

Identifies albums in the Plex music library that are unmatched (no MusicBrainz GUID),
queries the MusicBrainz API to find matches, and calls Plex's match endpoint to
resolve them automatically.

Run on the machine that can reach Plex:
    python3 plex_auto_match.py [--dry-run] [--limit N] [--update-db]

Options:
    --dry-run   Report what would be matched without calling Plex match API
    --limit N   Cap the number of albums to process (default: all)
    --update-db Update music_audit.db plex_matched status (requires --update-db)
"""

import os
import sys
import time
import json
import sqlite3
import argparse
import logging
import urllib.parse
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# --- CONFIG ---
PLEX_HOST = os.environ.get("PLEX_HOST", "http://localhost:32400")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
PLEX_MUSIC_SECTION = os.environ.get("PLEX_MUSIC_SECTION", "3")
DB_PATH = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
LOG_PATH = str(Path(__file__).resolve().parent / "logs/plex_auto_match.log")

# MusicBrainz requires a User-Agent with contact info
MB_USER_AGENT = "plex-auto-match/1.0 (https://github.com/matthewenglund/music-library-intelligence; contact@matteng.run)"
MB_RATE_LIMIT = 1.0  # 1 request per second (anonymous limit)

# --- LOGGING ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)


def plex_headers():
    return {"X-Plex-Token": PLEX_TOKEN, "Accept": "application/json"}


def fetch_unmatched_albums():
    """Fetch all albums from Plex that lack a MusicBrainz GUID."""
    headers = plex_headers()
    unmatched = []

    try:
        r = requests.get(
            f"{PLEX_HOST}/library/sections/{PLEX_MUSIC_SECTION}/all?type=8",
            headers=headers, timeout=30
        )
        r.raise_for_status()
        container = r.json()["MediaContainer"]
        albums = container.get("Metadata", [])

        log.info(f"Total albums in library: {len(albums)}")

        for album in albums:
            rating_key = album.get("ratingKey")
            guid = album.get("guid", "")
            title = album.get("title", "Unknown Album")

            # Get artist name (album-level artist)
            artist = "Unknown Artist"
            for parent in album.get("Parent", []) or []:
                artist = parent.get("title", artist)
            for grandparent in album.get("Grandparent", []) or []:
                artist = grandparent.get("title", artist)
            # Fallback: check the raw XML for parentTitle
            artist = album.get("parentTitle", artist)

            # Check if album is matched
            # Unmatched = guid is empty, "none", or doesn't contain "musicbrainz"
            is_matched = (
                guid
                and "none" not in guid.lower()
                and "musicbrainz" in guid.lower()
            )

            if not is_matched:
                unmatched.append({
                    "rating_key": rating_key,
                    "title": title,
                    "artist": artist,
                    "year": album.get("year"),
                    "guid": guid or "none",
                    "thumb": album.get("thumb", ""),
                })

    except Exception as e:
        log.error(f"Error fetching albums: {e}")

    log.info(f"Unmatched albums: {len(unmatched)}")
    return unmatched


def search_musicbrainz(artist, album_title, year=None):
    """
    Search MusicBrainz for a release group matching the album.
    Returns the best match's release-group MBID, or None.
    """
    base_url = "https://musicbrainz.org/ws/2/release-group"
    params = {
        "artist": artist,
        "release": album_title,
        "type": "album",
        "fmt": "json",
        "inc": "artist-credits",
    }

    try:
        resp = requests.get(
            base_url,
            params=params,
            headers={"User-Agent": MB_USER_AGENT},
            timeout=15
        )
        resp.raise_for_status()
        data = resp.json()
        release_groups = data.get("release-group-list", [])

        if not release_groups:
            # Try a broader search without the artist constraint
            params2 = {
                "release": album_title,
                "type": "album",
                "fmt": "json",
                "inc": "artist-credits",
            }
            resp2 = requests.get(
                base_url,
                params=params2,
                headers={"User-Agent": MB_USER_AGENT},
                timeout=15
            )
            resp2.raise_for_status()
            data2 = resp2.json()
            release_groups = data2.get("release-group-list", [])

            # Filter to ones that contain our artist
            for rg in release_groups:
                for credit in rg.get("artist-credit", []):
                    if isinstance(credit, dict):
                        name = credit.get("name", "")
                        if name and name.lower() in artist.lower():
                            return rg.get("id")
            if release_groups:
                # Take top result if artist filter didn't help
                return release_groups[0].get("id")

        # Pick the best match: exact artist + title match preferred
        for rg in release_groups:
            rg_title = rg.get("title", "").lower()
            if rg_title == album_title.lower():
                return rg.get("id")

        # Just return the top result
        if release_groups:
            return release_groups[0].get("id")

    except Exception as e:
        log.warning(f"MusicBrainz search error for '{artist} - {album_title}': {e}")

    return None


def match_album_in_plex(rating_key, musicbrainz_release_group_id, force=True):
    """
    Call Plex's match endpoint to match an album with a MusicBrainz release group.
    """
    guid = f"musicbrainz://release-group/{musicbrainz_release_group_id}"
    params = {
        "match[guid]": guid,
        "match[force]": "1" if force else "0",
    }

    try:
        r = requests.put(
            f"{PLEX_HOST}/library/metadata/{rating_key}",
            params=params,
            headers=plex_headers(),
            timeout=30
        )
        if r.status_code == 200:
            return True
        else:
            log.warning(f"Plex match returned {r.status_code} for ratingKey={rating_key}: {r.text[:200]}")
            return False
    except Exception as e:
        log.error(f"Plex match error for ratingKey={rating_key}: {e}")
        return False


def update_audit_db(rating_key, musicbrainz_id):
    """Update the music_audit.db with the match result."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE tracks SET plex_matched = 1 WHERE plex_rating_key = ?",
            (str(rating_key),)
        )
        conn.commit()
        conn.close()
        log.info(f"  Updated audit DB: rating_key={rating_key} -> matched")
    except Exception as e:
        log.warning(f"DB update error: {e}")


def run(dry_run=False, limit=None, update_db=False):
    log.info("=" * 60)
    log.info("Starting Plex auto-match for unmatched albums")
    log.info(f"Mode: {'DRY RUN' if dry_run else 'LIVE'}")
    log.info(f"Plex host: {PLEX_HOST}")
    log.info(f"Music section: {PLEX_MUSIC_SECTION}")
    log.info("=" * 60)

    unmatched = fetch_unmatched_albums()
    if not unmatched:
        log.info("No unmatched albums found. Exiting.")
        return

    if limit:
        unmatched = unmatched[:limit]
        log.info(f"Limiting to first {limit} unmatched albums")

    matched = 0
    failed = 0

    for i, album in enumerate(unmatched):
        artist = album["artist"]
        title = album["title"]
        year = album.get("year")
        rk = album["rating_key"]

        log.info(f"\n[{i+1}/{len(unmatched)}] {artist} - {title} ({year})")
        log.info(f"  ratingKey={rk}, current_guid={album['guid']}")

        # Search MusicBrainz (rate-limited)
        mbid = search_musicbrainz(artist, title, year)

        if mbid:
            log.info(f"  MusicBrainz match: release-group/{mbid}")

            if dry_run:
                log.info(f"  [DRY RUN] Would call Plex match API with guid=musicbrainz://release-group/{mbid}")
            else:
                success = match_album_in_plex(rk, mbid)
                if success:
                    log.info(f"  MATCH: successfully matched in Plex")
                    matched += 1
                    if update_db:
                        update_audit_db(rk, mbid)
                else:
                    log.warning(f"  FAILED: Plex match API call failed")
                    failed += 1
        else:
            log.info(f"  No MusicBrainz match found")
            failed += 1

        # Rate limit: 1 request per second for MusicBrainz
        if not dry_run or mbid:
            time.sleep(MB_RATE_LIMIT)

    log.info("\n" + "=" * 60)
    log.info(f"SUMMARY: {matched} matched, {failed} failed/unmatched, {len(unmatched)} total processed")
    log.info(f"DB updates: {'yes' if update_db else 'no (pass --update-db)'}")
    log.info("=" * 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Auto-match unmatched Plex albums via MusicBrainz")
    parser.add_argument("--dry-run", action="store_true", help="Report matches without calling Plex API")
    parser.add_argument("--limit", type=int, default=None, help="Cap number of albums to process")
    parser.add_argument("--update-db", action="store_true", help="Update music_audit.db match status")
    args = parser.parse_args()

    run(dry_run=args.dry_run, limit=args.limit, update_db=args.update_db)
