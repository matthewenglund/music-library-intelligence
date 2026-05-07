#!/bin/bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${HOME}/music_env/bin/activate"
python3 "${SCRIPT_DIR}/music_audit.py" >> "${HOME}/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/genre_normalize.py" >> "${HOME}/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/genre_patch.py" >> "${HOME}/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/acoustic_extract.py" >> "${HOME}/pipeline.log" 2>&1
python3 "${SCRIPT_DIR}/discogs_backfill.py" >> "${HOME}/pipeline.log" 2>&1
