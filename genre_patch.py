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
LOG_PATH = str(Path(__file__).resolve().parent / "logs/genre_patch.log")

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
    # Discogs-style Parent---SubGenre tags that slipped through normalization
    "Electronic---Nu-Disco":                        "Nu Disco",
    "Electronic---Drum n Bass":                     "Drum & Bass",
    "Electronic---Industrial":                      "Industrial",
    "Electronic---Deep Techno":                     "Deep Techno",
    "Electronic---Dungeon Synth":                   "Ambient",
    "Electronic---Halftime":                        "Drum & Bass",
    "Electronic---Dark Ambient":                    "Dark Ambient",
    "Electronic---Breakcore":                       "Breakcore",
    "Electronic---Progressive Breaks":              "Breaks",
    "Electronic---Euro-Disco":                      "Italo Disco",
    "Electronic---Speed Garage":                    "UK Garage",
    "Electronic---Trance":                          "Trance",
    "Electronic---Berlin-School":                   "Berlin School",
    "Electronic---Ghetto":                          "Ghetto House",
    "Electronic---New Beat":                        "New Beat",
    "Electronic---Power Electronics":               "Industrial",
    "Electronic---Chiptune":                        "Chiptune",
    "Electronic---Illbient":                        "Illbient",
    "Electronic---Noise":                           "Noise",
    "Electronic---EBM":                             "EBM",
    "Electronic---Freestyle":                       "Electro",
    "Electronic---Drone":                           "Drone",
    "Electronic---Euro House":                      "House",
    "Electronic---Rhythmic Noise":                  "Industrial",
    "Electronic---Tech Trance":                     "Trance",
    "Electronic---Tropical House":                  "House",
    "Electronic---Goa Trance":                      "Psytrance",
    "Electronic---Tribal House":                    "House",
    "Electronic---Bleep":                           "Bleep Techno",
    "Electronic---Darkwave":                        "Coldwave",
    "Electronic---Hard House":                      "House",
    "Electronic---Hardcore":                        "Hardcore",
    "Electronic---Speedcore":                       "Hardcore",
    "Electronic---Tribal":                          "Electronic",
    "Electronic---Beatdown":                        "Beatdown",
    "Hip Hop---Cloud Rap":                          "Cloud Rap",
    "Hip Hop---Gangsta":                            "Hip Hop",
    "Hip Hop---Screw":                              "Screw Music",
    "Hip Hop---Trap":                               "Trap",
    "Hip Hop---Conscious":                          "Conscious Hip Hop",
    "Hip Hop---DJ Battle Tool":                     None,
    "Hip Hop---Hardcore Hip-Hop":                   "Hardcore Hip Hop",
    "Hip Hop---Jazzy Hip-Hop":                      "Jazz Rap",
    "Hip Hop---Bounce":                             "Bounce",
    "Hip Hop---Cut-up":                             None,
    "Hip Hop---Miami Bass":                         "Miami Bass",
    "Soul---New Jack Swing":                        "New Jack Swing",
    "Soul---Neo Soul":                              "Neo Soul",
    "Soul---P.Funk":                                "P-Funk",
    "Soul---Free Funk":                             "Funk",
    "Soul---Swingbeat":                             "R&B",
    "Soul---Rhythm & Blues":                        "R&B",
    "Soul---UK Street Soul":                        "Soul",
    "Rock---Heavy Metal":                           "Metal",
    "Rock---No Wave":                               "Post-Punk",
    "Rock---Dream Pop":                             "Dream Pop",
    "Rock---Arena Rock":                            "Rock",
    "Rock---Pop Rock":                              "Rock",
    "Rock---Funeral Doom Metal":                    "Metal",
    "Rock---Thrash":                                "Metal",
    "Rock---Coldwave":                              "Coldwave",
    "Rock---Deathrock":                             "Post-Punk",
    "Rock---Ethereal":                              "Ethereal Wave",
    "Rock---Atmospheric Black Metal":               "Metal",
    "Rock---Depressive Black Metal":                "Metal",
    "Rock---Doom Metal":                            "Metal",
    "Rock---Post-Metal":                            "Metal",
    "Rock---Prog Rock":                             "Progressive Rock",
    "Rock---Pub Rock":                              "Rock",
    "Rock---Rock & Roll":                           "Rock",
    "Rock---Speed Metal":                           "Metal",
    "Rock---Surf":                                  "Rock",
    "Rock---Yé-Yé":                                 "Pop",
    "Reggae---Lovers Rock":                         "Reggae",
    "Reggae---Calypso":                             "World",
    "Reggae---Ragga":                               "Reggae",
    "Reggae---Reggae-Pop":                          "Reggae",
    "Jazz---Hard Bop":                              "Jazz",
    "Jazz---Afro-Cuban Jazz":                       "Afro-Cuban Jazz",
    "Jazz---Bop":                                   "Jazz",
    "Jazz---Latin Jazz":                            "Latin Jazz",
    "Jazz---Post Bop":                              "Post-Bop",
    "Latin---MPB":                                  "Brazilian",
    "Latin---Samba":                                "Brazilian",
    "Latin---Cumbia":                               "Latin",
    "Classical---Impressionist":                    "Classical",
    "Classical---Contemporary":                     "Classical",
    "Classical---Neo-Classical":                    "Classical",
    "Classical---Modern":                           "Classical",
    "Classical---Post-Modern":                      "Classical",
    "Pop---Vocal":                                  None,
    "Pop---K-pop":                                  "K-Pop",
    "Pop---Kayōkyoku":                              "J-Pop",
    "Pop---Schlager":                               "Pop",
    "Pop---Ballad":                                 "Pop",
    "Folk, World, & Country---Honky Tonk":          "Country",
    "Folk, World, & Country---Indian Classical":    "World",
    "Folk, World, & Country---Pacific":             "World",
    "Blues---Harmonica Blues":                      "Blues",
    "Brass & Military---Brass Band":                "World",
    "Non-Music---Audiobook":                        None,
    "Non-Music---Dialogue":                         None,
    "Non-Music---Radioplay":                        None,

    # Fix EBM casing from prior normalization path
    "Ebm":                          "EBM",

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
