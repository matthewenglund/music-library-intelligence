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
import collections
import re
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

LOG_PATH = str(Path(__file__).resolve().parent / "logs/plex_tag_writer.log")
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
                    # Discogs EffNet model labels are formatted "Genre---Style";
                    # only the specific style (or the genre, if no style) is useful as a tag.
                    raw_label = items[0]["genre"]
                    discogs_top = raw_label.split("---")[-1] if raw_label else raw_label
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


def has_real_bpm(value):
    """True if a BPM tag holds a usable tempo. Other taggers often write "0" or
    a blank as a placeholder; those count as empty so the analyzed BPM replaces them."""
    try:
        return float(str(value).strip()) > 0
    except (TypeError, ValueError):
        return False


WRITABLE_EXTENSIONS = {".flac", ".mp3"}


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


_COMMA_SEMI_PIPE_RE = re.compile(r'\s*[,;|]\s*')
_SPACED_SLASH_RE = re.compile(r'\s+/\s+')
_BARE_SLASH_RE = re.compile(r'/')


def split_genre_value(g):
    """Split a single genre tag value into its component genres, without
    breaking legitimate compound genre names that happen to contain a bare
    slash (e.g. "Electronica/Dance", "R&B/Soul", "Singer/Songwriter").

    Comma, semicolon, pipe, and spaced slash (' / ') are always treated as
    list separators -- a survey of this library found no legitimate genre
    name using any of those forms. A bare slash ('/', no surrounding
    whitespace)
    is only treated as a separator when it would produce 3+ segments, since
    two-segment bare-slash values are usually a single canonical genre name
    (this is exactly the pattern that caused the "Singer/Songwriter" ->
    "Singer" + "Songwriter" fragmentation bug fixed in genre_patch.py).
    """
    parts = _COMMA_SEMI_PIPE_RE.split(g)
    expanded = []
    for p in parts:
        expanded.extend(_SPACED_SLASH_RE.split(p))

    final = []
    for p in expanded:
        bare_parts = _BARE_SLASH_RE.split(p)
        if len(bare_parts) >= 3:
            final.extend(x.strip() for x in bare_parts if x.strip())
        else:
            p = p.strip()
            if p:
                final.append(p)
    return final


def fix_concatenated_genres(file_path):
    """If a file has a single genre tag containing multiple concatenated
    values (comma/semicolon/spaced-slash/3+-segment-bare-slash separated),
    split it into proper separate genre tags. Returns True if modified."""
    ext = Path(file_path).suffix.lower()
    try:
        if ext == ".flac":
            audio = FLAC(file_path)
            raw = audio.get("genre", [])
            expanded = []
            for g in raw:
                expanded.extend(split_genre_value(g))
            if expanded != raw:
                audio["genre"] = expanded
                audio.save()
                return True
        elif ext in (".mp3", ".wav", ".aiff"):
            try:
                audio = ID3(file_path)
            except ID3NoHeaderError:
                return False
            if "TCON" not in audio:
                return False
            raw = audio["TCON"].text
            expanded = []
            for g in raw:
                expanded.extend(split_genre_value(g))
            if expanded != raw:
                audio["TCON"] = TCON(encoding=3, text=expanded)
                audio.save(file_path)
                return True
    except (MutagenError, Exception) as e:
        log.warning(f"Error fixing genres [{Path(file_path).name}]: {e}")
        return None  # failed, as opposed to False (nothing to fix)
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


def init_state(conn):
    """Per-file record of the last successful pass, so unchanged files aren't reopened.

    candidates = which values were available to write ("genre", "bpm"). Only their
    presence matters: a file is written only when it lacks a tag and a value exists,
    so a new value for a file that already has the tag changes nothing.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tag_writer_state (
            file_path TEXT PRIMARY KEY,
            file_mtime REAL,
            file_size INTEGER,
            candidates TEXT
        )
    """)
    conn.commit()
    return {
        fp: (mtime, size, cands)
        for fp, mtime, size, cands in conn.execute(
            "SELECT file_path, file_mtime, file_size, candidates FROM tag_writer_state"
        )
    }


def run():
    genre_conn = sqlite3.connect(GENRE_DB)
    acoustic_conn = sqlite3.connect(ACOUSTIC_DB)
    state = init_state(genre_conn)

    log.info("Loading track data...")
    tracks = load_tracks(genre_conn, acoustic_conn)
    log.info(f"Tracks to evaluate: {len(tracks)}")

    written = skipped = errors = missing = fixed_genres = unchanged = 0
    unsupported = collections.Counter()
    done = []  # (file_path, candidates) that finished cleanly; state is saved for these

    for i, track in enumerate(tracks):
        fp = track["file_path"]

        try:
            st = os.stat(fp)
        except OSError:
            missing += 1
            continue

        candidates = ",".join(
            name for name, present in (
                ("genre", track["canonical_genre"] or track["discogs_top"]),
                ("bpm", track["bpm"] and track["bpm"] > 0),
            ) if present
        )
        if state.get(fp) == (st.st_mtime, st.st_size, candidates):
            unchanged += 1
            continue

        fixed = fix_concatenated_genres(fp)
        if fixed:
            fixed_genres += 1

        existing_genre, existing_bpm = read_existing_tags(fp)

        genre_to_write = None if existing_genre else (track["canonical_genre"] or track["discogs_top"])
        bpm_to_write = None if has_real_bpm(existing_bpm) else (track["bpm"] if track["bpm"] and track["bpm"] > 0 else None)

        if not genre_to_write and not bpm_to_write:
            skipped += 1
            if fixed is not None:
                done.append((fp, candidates))
            continue

        ext = Path(fp).suffix.lower()
        if ext not in WRITABLE_EXTENSIONS:
            # write_tags() only handles these; count separately so "Errors" means real failures
            unsupported[ext] += 1
            done.append((fp, candidates))
            continue

        if write_tags(fp, genre=genre_to_write, bpm=bpm_to_write):
            written += 1
            done.append((fp, candidates))
            if written % 500 == 0:
                log.info(f"  {written} tags written...")
        else:
            errors += 1

    # Re-stat after writing so tomorrow's comparison sees the file as it is now
    rows = []
    for fp, candidates in done:
        try:
            st = os.stat(fp)
        except OSError:
            continue
        rows.append((fp, st.st_mtime, st.st_size, candidates))
    genre_conn.executemany("INSERT OR REPLACE INTO tag_writer_state VALUES (?, ?, ?, ?)", rows)
    genre_conn.commit()

    genre_conn.close()
    acoustic_conn.close()

    log.info(f"\n--- TAG WRITE COMPLETE ---")
    log.info(f"  Unchanged since last run (not reopened): {unchanged}")
    log.info(f"  Written:  {written}")
    log.info(f"  Fixed concatenated genres: {fixed_genres}")
    log.info(f"  Skipped (tags already present): {skipped}")
    log.info(f"  Missing files: {missing}")
    log.info(f"  Unsupported format (not written): {sum(unsupported.values())}"
             + (f" ({', '.join(f'{e} {n}' for e, n in unsupported.most_common())})" if unsupported else ""))
    log.info(f"  Errors: {errors}")

    if written > 0 or fixed_genres > 0:
        log.info("Triggering Plex rescan...")
        trigger_plex_rescan()
    else:
        log.info("No new tags written -- skipping Plex rescan")


if __name__ == "__main__":
    run()
