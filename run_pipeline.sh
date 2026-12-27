#!/bin/bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCK_DIR="${SCRIPT_DIR}/logs/pipeline.lock"
cd "$SCRIPT_DIR"

export GENRE_DB="${SCRIPT_DIR}/music_audit.db"
export ACOUSTIC_DB="${SCRIPT_DIR}/acoustic_features.db"
export PYTHON_PATH="${SCRIPT_DIR}/music_env/bin/python3"

if [ -d "$LOCK_DIR" ] && kill -0 "$(cat "$LOCK_DIR/pid" 2>/dev/null)" 2>/dev/null; then
    echo "$(date '+%F %T') Previous pipeline run still in progress -- skipping this run" >> "${SCRIPT_DIR}/logs/pipeline.log"
    exit 0
fi
rm -rf "$LOCK_DIR"
mkdir "$LOCK_DIR"
echo $$ > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR"' EXIT

# Rotate logs: archive each run's logs to logs/archive as .gz, keep 14 days.
# playlist-engine.log is skipped: the running engine holds it open.
ARCHIVE_DIR="${SCRIPT_DIR}/logs/archive"
mkdir -p "$ARCHIVE_DIR"
STAMP="$(date '+%Y-%m-%d_%H%M')"
for f in "${SCRIPT_DIR}"/logs/*.log; do
    name="$(basename "$f" .log)"
    [ "$name" = "playlist-engine" ] && continue
    [ -s "$f" ] || continue
    gzip -c "$f" > "${ARCHIVE_DIR}/${name}.${STAMP}.log.gz" && : > "$f"
done
find "$ARCHIVE_DIR" -maxdepth 1 -name '*.log.gz' -mtime +14 -delete

source "${SCRIPT_DIR}/music_env/bin/activate"
python3 "${SCRIPT_DIR}/music_audit.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/genre_normalize.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/genre_patch.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/label_normalize.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/acoustic_extract.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/discogs_backfill.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/plex_tag_writer.py" >> "${SCRIPT_DIR}/logs/pipeline.log" 2>&1
