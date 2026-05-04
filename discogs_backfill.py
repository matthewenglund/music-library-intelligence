#!/usr/bin/env python3
"""
discogs_backfill.py
Adds Discogs EffNet genre predictions to already-extracted tracks in acoustic_features.db.
Loads the model once and iterates -- much faster than re-running full extraction.
Safe to interrupt and restart: skips rows where discogs_genres is already set.

Run:
    source ~/music_env/bin/activate
    caffeinate -i python3 discogs_backfill.py
"""

import os
import sys
import json
import sqlite3
import logging
import numpy as np
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import essentia
import essentia.standard as es
essentia.log.warningActive = False
essentia.log.infoActive = False

DB_PATH = os.environ.get("ACOUSTIC_DB", str(Path.home() / "acoustic_features.db"))
MODEL_DIR = os.environ.get("MODEL_DIR", str(Path(__file__).parent / "models"))
DISCOGS_MODEL_PATH = os.path.join(MODEL_DIR, "discogs-effnet-bs64-1.pb")
DISCOGS_LABELS_PATH = os.path.join(MODEL_DIR, "discogs-effnet-bs64-1.json")
SAMPLE_RATE = 44100
DISCOGS_SAMPLE_RATE = 16000
TOP_N = 10
COMMIT_EVERY = 25

LOG_PATH = str(Path.home() / "discogs_backfill.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler()]
)
log = logging.getLogger(__name__)


def predict(audio_44k, model, labels):
    resampler = es.Resample(inputSampleRate=SAMPLE_RATE, outputSampleRate=DISCOGS_SAMPLE_RATE)
    audio_16k = resampler(audio_44k)
    preds = model(audio_16k)
    avg = np.mean(preds, axis=0) if preds.ndim > 1 else preds
    top_indices = np.argsort(avg)[::-1][:TOP_N]
    return [
        {"genre": labels[i], "confidence": round(float(avg[i]), 4)}
        for i in top_indices
        if avg[i] > 0.01
    ]


def run():
    if not os.path.exists(DISCOGS_MODEL_PATH):
        log.error(f"Model not found: {DISCOGS_MODEL_PATH}")
        sys.exit(1)

    log.info(f"Loading Discogs EffNet model...")
    model = es.TensorflowPredictEffnetDiscogs(
        graphFilename=DISCOGS_MODEL_PATH,
        output="PartitionedCall:0"
    )
    with open(DISCOGS_LABELS_PATH) as f:
        labels = json.load(f)["classes"]
    log.info(f"Model loaded. {len(labels)} genre classes.")

    conn = sqlite3.connect(DB_PATH)

    existing_cols = [row[1] for row in conn.execute("PRAGMA table_info(acoustic_features)").fetchall()]
    if "discogs_genres" not in existing_cols:
        conn.execute("ALTER TABLE acoustic_features ADD COLUMN discogs_genres TEXT")
        conn.commit()
        log.info("Added discogs_genres column")

    pending = conn.execute(
        "SELECT file_path FROM acoustic_features WHERE discogs_genres IS NULL AND error IS NULL"
    ).fetchall()
    total = len(pending)
    log.info(f"Tracks pending: {total}")

    done = errors = 0
    cursor = conn.cursor()

    for i, (file_path,) in enumerate(pending):
        if not os.path.exists(file_path):
            cursor.execute(
                "UPDATE acoustic_features SET discogs_genres = ? WHERE file_path = ?",
                (json.dumps([]), file_path)
            )
            errors += 1
        else:
            try:
                audio = es.MonoLoader(filename=file_path, sampleRate=SAMPLE_RATE)()
                genres = predict(audio, model, labels)
                cursor.execute(
                    "UPDATE acoustic_features SET discogs_genres = ? WHERE file_path = ?",
                    (json.dumps(genres), file_path)
                )
                done += 1
            except Exception as e:
                log.warning(f"Error [{os.path.basename(file_path)}]: {e}")
                cursor.execute(
                    "UPDATE acoustic_features SET discogs_genres = ? WHERE file_path = ?",
                    (json.dumps([]), file_path)
                )
                errors += 1

        if (i + 1) % COMMIT_EVERY == 0:
            conn.commit()
            pct = round((i + 1) / total * 100, 1)
            log.info(f"  {i+1}/{total} ({pct}%) -- {done} ok, {errors} errors/missing")

    conn.commit()
    conn.close()
    log.info(f"\n--- BACKFILL COMPLETE ---")
    log.info(f"  Done: {done}")
    log.info(f"  Errors/missing: {errors}")
    log.info(f"  Total: {total}")


if __name__ == "__main__":
    run()
