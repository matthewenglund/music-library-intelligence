#!/usr/bin/env python3
"""
Music Library Audit Script
Walks local music files, reads tags, cross-references Plex API,
and outputs a SQLite database for analysis.

Run on the machine that has access to both the music files and Plex:
    pip3 install -r requirements.txt
    python3 music_audit.py
"""

import os
import sqlite3
import requests
import logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.wave import WAVE
from mutagen import MutagenError

# --- CONFIG ---
MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/Volumes/data/media/music")
PLEX_HOST = os.environ.get("PLEX_HOST", "http://localhost:32400")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
DB_PATH = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
LOG_PATH = str(Path.home() / "logs/music_audit.log")
SUPPORTED_EXTENSIONS = {".flac", ".mp3", ".wav"}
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


def init_db(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT UNIQUE,
            file_ext TEXT,
            title TEXT,
            artist TEXT,
            album TEXT,
            album_artist TEXT,
            year TEXT,
            genre TEXT,
            musicbrainz_track_id TEXT,
            musicbrainz_release_id TEXT,
            musicbrainz_artist_id TEXT,
            duration_secs REAL,
            bitrate_kbps INTEGER,
            sample_rate INTEGER,
            has_genre INTEGER DEFAULT 0,
            plex_matched INTEGER DEFAULT 0,
            plex_genre TEXT,
            plex_rating_key TEXT
        );

        CREATE TABLE IF NOT EXISTS audit_summary (
            key TEXT PRIMARY KEY,
            value TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_genre ON tracks(genre);
        CREATE INDEX IF NOT EXISTS idx_artist ON tracks(artist);
        CREATE INDEX IF NOT EXISTS idx_has_genre ON tracks(has_genre);
    """)
    conn.commit()


def read_flac_tags(path):
    try:
        audio = FLAC(path)
        info = audio.info
        return {
            "title": (audio.get("title") or [None])[0],
            "artist": (audio.get("artist") or [None])[0],
            "album": (audio.get("album") or [None])[0],
            "album_artist": (audio.get("albumartist") or [None])[0],
            "year": (audio.get("date") or [None])[0],
            "genre": (audio.get("genre") or [None])[0],
            "musicbrainz_track_id": (audio.get("musicbrainz_trackid") or [None])[0],
            "musicbrainz_release_id": (audio.get("musicbrainz_albumid") or [None])[0],
            "musicbrainz_artist_id": (audio.get("musicbrainz_artistid") or [None])[0],
            "duration_secs": info.length,
            "bitrate_kbps": None,
            "sample_rate": info.sample_rate,
        }
    except Exception as e:
        log.warning(f"FLAC read error {path}: {e}")
        return None


def read_mp3_tags(path):
    try:
        audio = MP3(path)
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = {}

        def get_tag(key):
            frame = tags.get(key)
            if frame is None:
                return None
            return str(frame) if not hasattr(frame, "text") else frame.text[0] if frame.text else None

        return {
            "title": get_tag("TIT2"),
            "artist": get_tag("TPE1"),
            "album": get_tag("TALB"),
            "album_artist": get_tag("TPE2"),
	    "year": str(get_tag("TDRC") or get_tag("TYER") or ""),
            "genre": get_tag("TCON"),
            "musicbrainz_track_id": get_tag("UFID:http://musicbrainz.org") or get_tag("TXXX:MusicBrainz Track Id"),
            "musicbrainz_release_id": get_tag("TXXX:MusicBrainz Album Id"),
            "musicbrainz_artist_id": get_tag("TXXX:MusicBrainz Artist Id"),
            "duration_secs": audio.info.length,
            "bitrate_kbps": int(audio.info.bitrate / 1000) if audio.info.bitrate else None,
            "sample_rate": audio.info.sample_rate,
        }
    except Exception as e:
        log.warning(f"MP3 read error {path}: {e}")
        return None


def read_wav_tags(path):
    try:
        audio = WAVE(path)
        info = audio.info
        tags = audio.tags or {}

        def get_tag(key):
            frame = tags.get(key)
            if frame is None:
                return None
            return frame.text[0] if hasattr(frame, "text") and frame.text else str(frame)

        return {
            "title": get_tag("TIT2"),
            "artist": get_tag("TPE1"),
            "album": get_tag("TALB"),
            "album_artist": get_tag("TPE2"),
            "year": str(get_tag("TDRC") or get_tag("TYER") or ""),
            "genre": get_tag("TCON"),
            "musicbrainz_track_id": None,
            "musicbrainz_release_id": None,
            "musicbrainz_artist_id": None,
            "duration_secs": info.length,
            "bitrate_kbps": None,
            "sample_rate": info.sample_rate,
        }
    except Exception as e:
        log.warning(f"WAV read error {path}: {e}")
        return None


def read_tags(path):
    ext = Path(path).suffix.lower()
    if ext == ".flac":
        return read_flac_tags(path)
    elif ext == ".mp3":
        return read_mp3_tags(path)
    elif ext == ".wav":
        return read_wav_tags(path)
    return None


def fetch_plex_library(host, token):
    """Fetch all music tracks from Plex and return a dict keyed by file path."""
    headers = {"X-Plex-Token": token, "Accept": "application/json"}
    plex_tracks = {}

    try:
        # Get all music library sections
        r = requests.get(f"{host}/library/sections", headers=headers, timeout=10)
        r.raise_for_status()
        sections = r.json()["MediaContainer"]["Directory"]
        music_sections = [s for s in sections if s["type"] == "artist"]

        if not music_sections:
            log.warning("No music library sections found in Plex.")
            return plex_tracks

        for section in music_sections:
            key = section["key"]
            log.info(f"Fetching Plex section: {section['title']} (key={key})")

            # Fetch all tracks in this section
            offset = 0
            batch_size = 500
            while True:
                url = f"{host}/library/sections/{key}/all?type=10&X-Plex-Container-Start={offset}&X-Plex-Container-Size={batch_size}"
                r = requests.get(url, headers=headers, timeout=30)
                r.raise_for_status()
                container = r.json()["MediaContainer"]
                items = container.get("Metadata", [])

                if not items:
                    break

                for item in items:
                    genres = [g["tag"] for g in item.get("Genre", [])]
                    genre_str = "|".join(genres) if genres else None
                    rating_key = item.get("ratingKey")

                    for media in item.get("Media", []):
                        for part in media.get("Part", []):
                            file_path = part.get("file")
                            if file_path:
                                plex_tracks[file_path.replace("/music/", MUSIC_ROOT.rstrip("/") + "/", 1)] = {
                                    "plex_genre": genre_str,
                                    "plex_rating_key": rating_key,
                                }

                offset += len(items)
                log.info(f"  Fetched {offset} tracks so far...")

                if offset >= container.get("totalSize", 0):
                    break

    except Exception as e:
        log.error(f"Plex API error: {e}")

    log.info(f"Total Plex tracks fetched: {len(plex_tracks)}")
    return plex_tracks


def walk_music_files(root):
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext in SUPPORTED_EXTENSIONS:
                yield os.path.join(dirpath, fname)


def run_audit():
    log.info("Starting music library audit")
    log.info(f"Music root: {MUSIC_ROOT}")
    log.info(f"DB path: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    # Fetch Plex data first
    log.info("Fetching Plex library metadata...")
    plex_tracks = fetch_plex_library(PLEX_HOST, PLEX_TOKEN)

    # Walk files and insert
    total = 0
    skipped = 0
    no_genre = 0
    plex_matched = 0

    cursor = conn.cursor()

    for file_path in walk_music_files(MUSIC_ROOT):
        tags = read_tags(file_path)
        if tags is None:
            skipped += 1
            continue

        ext = Path(file_path).suffix.lower()
        genre = tags.get("genre")
        has_genre = 1 if genre else 0
        if not has_genre:
            no_genre += 1

        plex_data = plex_tracks.get(file_path, {})
        matched = 1 if plex_data else 0
        if matched:
            plex_matched += 1

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO tracks (
                    file_path, file_ext, title, artist, album, album_artist,
                    year, genre, musicbrainz_track_id, musicbrainz_release_id,
                    musicbrainz_artist_id, duration_secs, bitrate_kbps, sample_rate,
                    has_genre, plex_matched, plex_genre, plex_rating_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                file_path, ext,
                tags.get("title"), tags.get("artist"), tags.get("album"),
                tags.get("album_artist"), tags.get("year"), genre,
                tags.get("musicbrainz_track_id"), tags.get("musicbrainz_release_id"),
                tags.get("musicbrainz_artist_id"), tags.get("duration_secs"),
                tags.get("bitrate_kbps"), tags.get("sample_rate"),
                has_genre, matched,
                plex_data.get("plex_genre"), plex_data.get("plex_rating_key")
            ))
        except Exception as e:
            log.warning(f"DB insert error for {file_path}: {e}")
            skipped += 1
            continue

        total += 1
        if total % 1000 == 0:
            conn.commit()
            log.info(f"  Processed {total} tracks...")

    conn.commit()

    # Summary
    genre_coverage = ((total - no_genre) / total * 100) if total > 0 else 0
    plex_match_rate = (plex_matched / total * 100) if total > 0 else 0

    summary = {
        "total_tracks": total,
        "skipped_files": skipped,
        "tracks_with_genre": total - no_genre,
        "tracks_without_genre": no_genre,
        "genre_coverage_pct": f"{genre_coverage:.1f}",
        "plex_matched_tracks": plex_matched,
        "plex_match_rate_pct": f"{plex_match_rate:.1f}",
    }

    for k, v in summary.items():
        cursor.execute("INSERT OR REPLACE INTO audit_summary VALUES (?, ?)", (k, str(v)))
    conn.commit()

    log.info("--- AUDIT COMPLETE ---")
    for k, v in summary.items():
        log.info(f"  {k}: {v}")

    # Genre breakdown
    log.info("\n--- TOP 50 GENRES (by track count) ---")
    rows = conn.execute("""
        SELECT genre, COUNT(*) as cnt
        FROM tracks
        WHERE genre IS NOT NULL
        GROUP BY genre
        ORDER BY cnt DESC
        LIMIT 50
    """).fetchall()
    for genre, cnt in rows:
        log.info(f"  {genre}: {cnt}")

    # Genre mismatch sample (file genre != plex genre)
    log.info("\n--- GENRE MISMATCH SAMPLE (file tag vs Plex, first 20) ---")
    mismatches = conn.execute("""
        SELECT file_path, genre, plex_genre
        FROM tracks
        WHERE plex_matched = 1
          AND genre IS NOT NULL
          AND plex_genre IS NOT NULL
          AND genre != plex_genre
        LIMIT 20
    """).fetchall()
    for path, file_genre, plex_genre in mismatches:
        log.info(f"  FILE: {file_genre} | PLEX: {plex_genre} | {path}")

    conn.close()
    log.info(f"\nDatabase saved to: {DB_PATH}")
    log.info(f"Log saved to: {LOG_PATH}")


if __name__ == "__main__":
    run_audit()
