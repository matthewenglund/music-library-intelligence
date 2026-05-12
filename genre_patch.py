#!/usr/bin/env python3
"""
Genre Normalization Patch Script
Fixes remaining mapping issues in the track_genres table in place.
Does NOT re-read files -- operates directly on the database.

Run on processing machine:
    source ~/music_env/bin/activate
    python3 genre_patch.py
"""

import os
import sqlite3
import logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

DB_PATH = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
LOG_PATH = str(Path.home() / "logs/genre_patch.log")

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
# PATCH MAP
# Format: "current canonical_genre value" -> "new value" (None = delete row)
# ---------------------------------------------------------------------------
PATCH_MAP = {
    # Collapse to existing canonical genres
    "Chillout":                 "Ambient",
    "AlternRock":               "Alternative",
    "Alternative en Indie":     "Alternative",
    "Edm":                      "Electronic",
    "TECHNO / HOUSE":           "Techno",
    "SYNTHWAVE / ELECTRO":      "Synthwave",
    "JUNGLE / FOOTWORK":        "Jungle",
    "Funk , Soul":              "Funk",
    "..::CHILLWAVE::..":        "Chillwave",
    "baltimore":                "Baltimore Club",
    "Dub-Techno":               "Dub Techno",
    "DnB":                      "Drum & Bass",
    "Uk Funky":                 "UK Funky",
    "Electronic, Dubstep":      "Dubstep",
    "ElectronicRock":           "Alternative",
    "Rock, Disco":              "Disco",
    "Funk/Disco/Jazz":          "Funk",
    "House; Disco; Funk; Jazz": "House",
    "Electro/Crunk/House":      "Electro",
    "Soul, Jazz":               "Soul Jazz",
    "Re-Edits":                 "Nu Disco",
    "re-Edits":                 "Nu Disco",
    "Elec-DISCO n' POP":        "Electropop",
    "Experimental, Synth-pop":  "Synthpop",
    "club house":               "House",
    "vocal":                    None,
    "Pop Rock":                 "Rock",
    "BEATS":                    "Downtempo",
    "Beats":                    "Downtempo",
    "Dancefloor":               "Electronic",
    "Neo-romantic dance":       "House",
    "Ghetto":                   "Ghetto House",
    "4 4 Garage":               "UK Garage",
    "2 Step":                   "UK Garage",
    "Old School":               None,
    "Adventurous":              None,
    "Non-Music":                None,
    "blog":                     None,
    "63":                       None,
    "Classic":                  None,
    "DJ":                       None,
    "Disc":                     None,
    "80's":                     None,
    "Dance-Rock Sass":          "Dance-Rock",
    "Alternative Pop":          "Alternative",
    "Club Classics":            "House",
    "Acid House;Electronic;House": "Acid House",
    "Breakbeat\\Instrumental\\Downtempo\\Electronic\\Hip Hop": "Breaks",
}

# Singer/Songwriter split artifact -- delete the fragments, ensure the
# combined form exists for any track that had both
SINGER_SONGWRITER_FIX = True

def run():
    log.info("Starting genre patch")
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    total_updated = 0
    total_deleted = 0

    for old_val, new_val in PATCH_MAP.items():
        if new_val is None:
            # Delete rows with this canonical genre
            cursor.execute(
                "DELETE FROM track_genres WHERE canonical_genre = ?",
                (old_val,)
            )
            count = cursor.rowcount
            if count:
                log.info(f"  Deleted {count} rows: '{old_val}'")
                total_deleted += count
        else:
            # Update to new canonical value, but first check for duplicates
            # If a track already has new_val, just delete the old row
            # Otherwise update it
            cursor.execute("""
                SELECT tg1.id
                FROM track_genres tg1
                WHERE tg1.canonical_genre = ?
                  AND EXISTS (
                      SELECT 1 FROM track_genres tg2
                      WHERE tg2.track_id = tg1.track_id
                        AND tg2.canonical_genre = ?
                  )
            """, (old_val, new_val))
            duplicate_ids = [row[0] for row in cursor.fetchall()]

            if duplicate_ids:
                # Track already has the target genre, just delete the old one
                placeholders = ",".join("?" * len(duplicate_ids))
                cursor.execute(
                    f"DELETE FROM track_genres WHERE id IN ({placeholders})",
                    duplicate_ids
                )
                log.info(f"  Removed {len(duplicate_ids)} duplicate rows: '{old_val}' (track already had '{new_val}')")
                total_deleted += len(duplicate_ids)

            # Update remaining rows
            cursor.execute(
                "UPDATE track_genres SET canonical_genre = ? WHERE canonical_genre = ?",
                (new_val, old_val)
            )
            count = cursor.rowcount
            if count:
                log.info(f"  Updated {count} rows: '{old_val}' -> '{new_val}'")
                total_updated += count

    # Fix Singer/Songwriter split artifact
    if SINGER_SONGWRITER_FIX:
        # Find tracks that have both "Singer" and "Songwriter" fragments
        cursor.execute("""
            SELECT DISTINCT tg1.track_id
            FROM track_genres tg1
            JOIN track_genres tg2 ON tg1.track_id = tg2.track_id
            WHERE tg1.canonical_genre = 'Singer'
              AND tg2.canonical_genre = 'Songwriter'
        """)
        affected_tracks = [row[0] for row in cursor.fetchall()]

        for track_id in affected_tracks:
            # Check if Singer-Songwriter already exists for this track
            cursor.execute("""
                SELECT id FROM track_genres
                WHERE track_id = ? AND canonical_genre = 'Singer-Songwriter'
            """, (track_id,))
            existing = cursor.fetchone()

            if not existing:
                # Insert Singer-Songwriter
                cursor.execute("""
                    INSERT INTO track_genres (track_id, file_path, raw_genre, canonical_genre)
                    SELECT track_id, file_path, 'Singer/Songwriter', 'Singer-Songwriter'
                    FROM track_genres WHERE track_id = ? LIMIT 1
                """, (track_id,))

        # Delete all Singer and Songwriter fragments
        cursor.execute("DELETE FROM track_genres WHERE canonical_genre IN ('Singer', 'Songwriter')")
        deleted = cursor.rowcount
        log.info(f"  Fixed Singer/Songwriter split: {len(affected_tracks)} tracks affected, {deleted} fragment rows deleted")
        total_deleted += deleted

    conn.commit()

    # Final summary
    log.info(f"\n--- PATCH COMPLETE ---")
    log.info(f"  Rows updated: {total_updated}")
    log.info(f"  Rows deleted: {total_deleted}")

    # Show final canonical genre counts
    log.info("\n--- FINAL CANONICAL GENRE COUNTS ---")
    rows = conn.execute("""
        SELECT canonical_genre, COUNT(*) as cnt
        FROM track_genres
        WHERE canonical_genre IS NOT NULL
        GROUP BY canonical_genre
        ORDER BY cnt DESC
    """).fetchall()
    for genre, cnt in rows:
        log.info(f"  {genre}: {cnt}")

    conn.close()
    log.info(f"\nDone. Log saved to {LOG_PATH}")


if __name__ == "__main__":
    run()
