#!/bin/bash
source /Users/agent/music_env/bin/activate
python3 /Users/agent/music-library-intelligence/music_audit.py >> /Users/agent/pipeline.log 2>&1
python3 /Users/agent/music-library-intelligence/genre_normalize.py >> /Users/agent/pipeline.log 2>&1
python3 /Users/agent/music-library-intelligence/genre_patch.py >> /Users/agent/pipeline.log 2>&1
python3 /Users/agent/music-library-intelligence/acoustic_extract.py >> /Users/agent/pipeline.log 2>&1
