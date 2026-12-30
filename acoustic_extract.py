#!/usr/bin/env python3
"""
acoustic_extract.py
Main orchestrator for acoustic feature extraction.
Spawns acoustic_worker.py as a subprocess per file so segfaults
don't kill the whole run -- they just log the file as an error and move on.

Run on processing machine:
    source ~/music_env/bin/activate
    caffeinate -i python3 acoustic_extract.py &

Can be safely interrupted and restarted -- already-processed tracks are skipped.
"""

import os
import sys
import json
import sqlite3
import logging
import subprocess
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# --- CONFIG ---
MUSIC_ROOT = os.environ.get("MUSIC_ROOT", "/Volumes/data/media/music")
DB_PATH = os.environ.get("ACOUSTIC_DB", str(Path.home() / "acoustic_features.db"))
LOG_PATH = str(Path(__file__).resolve().parent / "logs/acoustic_extract.log")
WORKER_PATH = os.environ.get("WORKER_PATH", str(Path(__file__).parent / "acoustic_worker.py"))
PYTHON_PATH = os.environ.get("PYTHON_PATH", str(Path.home() / "music_env" / "bin" / "python3"))
SUPPORTED_EXTENSIONS = {".flac", ".mp3", ".wav"}
TIMEOUT_SECS = 300  # 5 min max per track -- catches hung files
MAX_ATTEMPTS = 3  # errored tracks are retried on later runs until this many failures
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
        CREATE TABLE IF NOT EXISTS acoustic_features (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT UNIQUE NOT NULL,
            file_ext TEXT,
            bpm REAL,
            beat_count INTEGER,
            beat_loudness REAL,
            danceability REAL,
            onset_rate REAL,
            key TEXT,
            scale TEXT,
            key_strength REAL,
            tuning_frequency REAL,
            chords_changes_rate REAL,
            chords_number_rate REAL,
            loudness REAL,
            dynamic_complexity REAL,
            energy REAL,
            spectral_centroid REAL,
            spectral_rolloff REAL,
            spectral_flux REAL,
            spectral_complexity REAL,
            dissonance REAL,
            zero_crossing_rate REAL,
            silence_rate REAL,
            mfcc_1 REAL, mfcc_2 REAL, mfcc_3 REAL, mfcc_4 REAL,
            mfcc_5 REAL, mfcc_6 REAL, mfcc_7 REAL, mfcc_8 REAL,
            mfcc_9 REAL, mfcc_10 REAL, mfcc_11 REAL, mfcc_12 REAL,
            duration_secs REAL,
            processed_at TEXT DEFAULT (datetime('now')),
            error TEXT,
            discogs_genres TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_af_file ON acoustic_features(file_path);
        CREATE INDEX IF NOT EXISTS idx_af_bpm ON acoustic_features(bpm);
        CREATE INDEX IF NOT EXISTS idx_af_key ON acoustic_features(key, scale);
        CREATE INDEX IF NOT EXISTS idx_af_energy ON acoustic_features(energy);
        CREATE INDEX IF NOT EXISTS idx_af_danceability ON acoustic_features(danceability);
    """)
    # Migrate existing DBs that predate this column
    existing_cols = [row[1] for row in conn.execute("PRAGMA table_info(acoustic_features)").fetchall()]
    if "discogs_genres" not in existing_cols:
        conn.execute("ALTER TABLE acoustic_features ADD COLUMN discogs_genres TEXT")
    if "attempts" not in existing_cols:
        # Existing error rows start at 0, so each gets MAX_ATTEMPTS fresh retries
        conn.execute("ALTER TABLE acoustic_features ADD COLUMN attempts INTEGER DEFAULT 0")
    conn.commit()


def get_done_paths(conn):
    """Paths to skip: successful rows, plus errors that have used up their retries."""
    rows = conn.execute(
        "SELECT file_path FROM acoustic_features WHERE error IS NULL OR attempts >= ?",
        (MAX_ATTEMPTS,)
    ).fetchall()
    return {row[0] for row in rows}


def get_attempts(conn):
    """Failure counts for errored rows still eligible for retry."""
    rows = conn.execute(
        "SELECT file_path, attempts FROM acoustic_features WHERE error IS NOT NULL AND attempts < ?",
        (MAX_ATTEMPTS,)
    ).fetchall()
    return {fp: (n or 0) for fp, n in rows}


def music_root_available():
    try:
        return os.path.isdir(MUSIC_ROOT) and bool(os.listdir(MUSIC_ROOT))
    except OSError:
        return False


def insert_features(cursor, file_path, ext, features, error=None, attempts=0):
    cursor.execute("""
        INSERT OR REPLACE INTO acoustic_features (
            file_path, file_ext,
            bpm, beat_count, beat_loudness, danceability, onset_rate,
            key, scale, key_strength, tuning_frequency,
            chords_changes_rate, chords_number_rate,
            loudness, dynamic_complexity, energy,
            spectral_centroid, spectral_rolloff, spectral_flux,
            spectral_complexity, dissonance, zero_crossing_rate, silence_rate,
            mfcc_1, mfcc_2, mfcc_3, mfcc_4, mfcc_5, mfcc_6,
            mfcc_7, mfcc_8, mfcc_9, mfcc_10, mfcc_11, mfcc_12,
            duration_secs, error, discogs_genres, attempts
        ) VALUES (
            ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?
        )
    """, (
        file_path, ext,
        features.get("bpm"), features.get("beat_count"),
        features.get("beat_loudness"), features.get("danceability"),
        features.get("onset_rate"),
        features.get("key"), features.get("scale"),
        features.get("key_strength"), features.get("tuning_frequency"),
        features.get("chords_changes_rate"), features.get("chords_number_rate"),
        features.get("loudness"), features.get("dynamic_complexity"),
        features.get("energy"),
        features.get("spectral_centroid"), features.get("spectral_rolloff"),
        features.get("spectral_flux"), features.get("spectral_complexity"),
        features.get("dissonance"), features.get("zero_crossing_rate"),
        features.get("silence_rate"),
        features.get("mfcc_1"), features.get("mfcc_2"), features.get("mfcc_3"),
        features.get("mfcc_4"), features.get("mfcc_5"), features.get("mfcc_6"),
        features.get("mfcc_7"), features.get("mfcc_8"), features.get("mfcc_9"),
        features.get("mfcc_10"), features.get("mfcc_11"), features.get("mfcc_12"),
        features.get("duration_secs"), error, features.get("discogs_genres"), attempts
    ))


def process_file(file_path):
    """
    Spawn worker as subprocess. Returns (features_dict, error_str).
    Handles segfaults, timeouts, and all other failures gracefully.
    """
    try:
        result = subprocess.run(
            [PYTHON_PATH, WORKER_PATH, file_path],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECS
        )

        if result.returncode != 0:
            # Worker exited with error (including segfault exit code -11)
            stderr = result.stderr.strip()
            stdout = result.stdout.strip()
            # Try to parse JSON error from stdout first
            if stdout:
                try:
                    data = json.loads(stdout)
                    return None, data.get("error", f"exit code {result.returncode}")
                except json.JSONDecodeError:
                    pass
            return None, stderr or f"exit code {result.returncode}"

        # Parse JSON output
        data = json.loads(result.stdout)
        if data.get("ok"):
            return data["features"], None
        else:
            return None, data.get("error", "unknown error")

    except subprocess.TimeoutExpired:
        return None, f"timeout after {TIMEOUT_SECS}s"
    except json.JSONDecodeError as e:
        return None, f"JSON parse error: {e}"
    except Exception as e:
        return None, str(e)


def walk_music_files(root):
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext in SUPPORTED_EXTENSIONS:
                yield os.path.join(dirpath, fname)


STALE_PRUNE_MAX_FRACTION = 0.10


def exists_exact(path, cache):
    """True only if every component of path exists with exactly this spelling.

    The macOS SMB mount is case-insensitive, so os.path.exists() still says
    yes for a file that was renamed by capitalization only (01 INTRO.mp3 ->
    01 Intro.mp3), which left ghost rows behind (2026-12-29). Directory
    listings are cached per run in `cache`.
    """
    import unicodedata
    nfc = lambda s: unicodedata.normalize("NFC", s)
    parent = os.path.dirname(path)
    if parent == path:
        return True
    if not exists_exact(parent, cache):
        return False
    if parent not in cache:
        try:
            cache[parent] = {nfc(n) for n in os.listdir(parent)}
        except OSError:
            cache[parent] = None
    names = cache[parent]
    # If the directory can't be listed, fall back to the old (lenient) check
    # rather than risk deleting rows.
    return os.path.exists(path) if names is None else nfc(os.path.basename(path)) in names


def prune_stale_rows(conn):
    """Delete feature rows whose file no longer exists (renamed or removed).

    Runs before extraction so it still happens if a long run is killed.
    Skips if the music root is missing or more than STALE_PRUNE_MAX_FRACTION
    of rows look stale, so a dropped NAS mount can't wipe the DB.
    """
    if not os.path.isdir(MUSIC_ROOT) or not os.listdir(MUSIC_ROOT):
        log.warning("Stale-row prune skipped: music root missing or empty")
        return 0

    rows = [fp for (fp,) in conn.execute("SELECT file_path FROM acoustic_features")]
    cache = {}
    stale = [fp for fp in rows if not exists_exact(fp, cache)]
    if not stale:
        return 0
    if len(stale) > len(rows) * STALE_PRUNE_MAX_FRACTION:
        log.warning(
            f"Stale-row prune skipped: {len(stale)} of {len(rows)} rows look stale "
            f"(over {STALE_PRUNE_MAX_FRACTION:.0%}); check the NAS mount"
        )
        return 0

    conn.executemany("DELETE FROM acoustic_features WHERE file_path = ?", [(fp,) for fp in stale])
    conn.commit()
    log.info(f"Pruned {len(stale)} stale rows (files renamed or removed)")
    return len(stale)


def run():
    log.info("Starting acoustic feature extraction (subprocess mode)")
    log.info(f"Music root: {MUSIC_ROOT}")
    log.info(f"DB path: {DB_PATH}")

    # Verify worker exists
    if not os.path.exists(WORKER_PATH):
        log.error(f"Worker script not found: {WORKER_PATH}")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    cursor = conn.cursor()

    prune_stale_rows(conn)
    processed = get_done_paths(conn)
    attempts = get_attempts(conn)
    log.info(f"Already processed: {len(processed)} tracks (skipping these)")
    log.info(f"Retrying {len(attempts)} previously errored tracks (max {MAX_ATTEMPTS} attempts)")

    total = 0
    errors = 0
    skipped = 0
    retried_ok = 0

    for file_path in walk_music_files(MUSIC_ROOT):
        if file_path in processed:
            skipped += 1
            continue

        ext = Path(file_path).suffix.lower()
        features, error = process_file(file_path)

        if error:
            # A dropped NAS mount looks like "could not open" on every file.
            # Stop instead of burning retry attempts on the rest of the library.
            if not music_root_available():
                log.error("Music root became unavailable mid-run; stopping without recording this error")
                break
            if not os.path.exists(file_path):
                log.warning(f"File vanished during run, not recording: {file_path}")
                continue
            errors += 1
            n = attempts.get(file_path, 0) + 1
            log.warning(f"Error (attempt {n}/{MAX_ATTEMPTS}) [{file_path}]: {error}")
            insert_features(cursor, file_path, ext, {}, error=error, attempts=n)
        else:
            total += 1
            if file_path in attempts:
                retried_ok += 1
            insert_features(cursor, file_path, ext, features)

        if (total + errors) % 50 == 0:
            conn.commit()

        if (total + errors) % 100 == 0:
            log.info(f"  Processed {total} tracks (skipped {skipped}, errors {errors})...")

    conn.commit()
    log.info(f"\n--- EXTRACTION COMPLETE ---")
    log.info(f"  Processed: {total}")
    log.info(f"  Recovered on retry: {retried_ok}")
    log.info(f"  Errors: {errors}")
    log.info(f"  Skipped (already done): {skipped}")
    log.info(f"  DB saved to: {DB_PATH}")
    conn.close()


if __name__ == "__main__":
    run()
