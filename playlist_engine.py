#!/usr/bin/env python3
"""
playlist_engine.py
Web UI for generating smart playlists from acoustic features + genre data.
Pushes playlists directly to Plex.

Run on processing machine:
    source ~/music_env/bin/activate
    pip install -r requirements.txt
    python3 playlist_engine.py

Then open http://localhost:5000 in your browser.
"""

from flask import Flask, request, jsonify, render_template_string
import sqlite3
import requests
import json
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# --- CONFIG ---
ACOUSTIC_DB = os.environ.get("ACOUSTIC_DB", str(Path.home() / "acoustic_features.db"))
GENRE_DB = os.environ.get("GENRE_DB", str(Path.home() / "music_audit.db"))
PLEX_HOST = os.environ.get("PLEX_HOST", "http://localhost:32400")
PLEX_TOKEN = os.environ.get("PLEX_TOKEN", "")
PLEX_MACHINE_ID = os.environ.get("PLEX_MACHINE_ID", "")
PLEX_MUSIC_SECTION = os.environ.get("PLEX_MUSIC_SECTION", "3")
MODEL_DIR = os.environ.get("MODEL_DIR", str(Path(__file__).parent / "models"))
# --------------

# Maps canonical genre names to Discogs style labels from the EffNet model.
# Entries ending in "---" are prefix matches (catch all sub-styles).
CANONICAL_TO_DISCOGS = {
    "Jungle":           ["Electronic---Jungle", "Electronic---Drum n Bass"],
    "Drum and Bass":    ["Electronic---Drum n Bass", "Electronic---Jungle",
                         "Electronic---Halftime", "Electronic---Breakcore"],
    "Hardcore":         ["Electronic---Hardcore", "Electronic---Gabber",
                         "Electronic---Happy Hardcore", "Electronic---Hard Techno",
                         "Electronic---Hardstyle", "Electronic---Speedcore"],
    "House":            ["Electronic---House", "Electronic---Deep House",
                         "Electronic---Tech House", "Electronic---Progressive House",
                         "Electronic---Acid House", "Electronic---Italo House",
                         "Electronic---Euro House", "Electronic---Electro House",
                         "Electronic---Tribal House", "Electronic---Garage House",
                         "Electronic---Ghetto House", "Electronic---Hi NRG",
                         "Electronic---Hard House"],
    "Techno":           ["Electronic---Techno", "Electronic---Minimal Techno",
                         "Electronic---Deep Techno", "Electronic---Dub Techno",
                         "Electronic---Hard Techno", "Electronic---Schranz"],
    "Detroit Techno":   ["Electronic---Techno", "Electronic---Deep Techno"],
    "Acid Techno":      ["Electronic---Acid", "Electronic---Techno"],
    "Bleep Techno":     ["Electronic---Bleep", "Electronic---Techno"],
    "Ambient Techno":   ["Electronic---Techno", "Electronic---Ambient"],
    "Melodic Techno":   ["Electronic---Techno", "Electronic---Deep Techno"],
    "Rave":             ["Electronic---Techno", "Electronic---Hardcore"],
    "Progressive Electronic": ["Electronic---Progressive House", "Electronic---Progressive Breaks",
                               "Electronic---Progressive Trance"],
    "Trance":           ["Electronic---Trance", "Electronic---Progressive Trance",
                         "Electronic---Psy-Trance", "Electronic---Goa Trance",
                         "Electronic---Hard Trance", "Electronic---Tech Trance"],
    "Ambient":          ["Electronic---Ambient", "Electronic---Dark Ambient",
                         "Electronic---Drone", "Electronic---Berlin-School"],
    "IDM":              ["Electronic---IDM", "Electronic---Experimental",
                         "Electronic---Glitch", "Electronic---Abstract"],
    "Breakbeat":        ["Electronic---Breakbeat", "Electronic---Breaks",
                         "Electronic---Progressive Breaks", "Electronic---Big Beat",
                         "Electronic---Broken Beat"],
    "Dubstep":          ["Electronic---Dubstep"],
    "UK Garage":        ["Electronic---UK Garage", "Electronic---Speed Garage",
                         "Electronic---Bassline"],
    "Grime":            ["Electronic---Grime", "Hip Hop---Grime"],
    "Downtempo":        ["Electronic---Downtempo", "Electronic---Trip Hop",
                         "Electronic---Chillwave"],
    "Vaporwave":        ["Electronic---Vaporwave", "Electronic---Chillwave",
                         "Electronic---Synthwave"],
    "Synth-pop":        ["Electronic---Synth-pop", "Electronic---Synthwave",
                         "Electronic---New Wave"],
    "Disco":            ["Electronic---Disco", "Funk / Soul---Disco",
                         "Electronic---Nu-Disco", "Electronic---Italo-Disco",
                         "Electronic---Euro-Disco"],
    "Electronic":       ["Electronic---"],
    "Hip Hop":          ["Hip Hop---"],
    "Trap":             ["Hip Hop---Trap"],
    "Rock":             ["Rock---"],
    "Metal":            ["Rock---Heavy Metal", "Rock---Death Metal", "Rock---Black Metal",
                         "Rock---Doom Metal", "Rock---Speed Metal", "Rock---Thrash",
                         "Rock---Power Metal", "Rock---Sludge Metal", "Rock---Folk Metal",
                         "Rock---Gothic Metal", "Rock---Nu Metal",
                         "Rock---Progressive Metal", "Rock---Metalcore",
                         "Rock---Deathcore", "Rock---Technical Death Metal",
                         "Rock---Melodic Death Metal", "Rock---Atmospheric Black Metal",
                         "Rock---Funeral Doom Metal", "Rock---Viking Metal"],
    "Punk":             ["Rock---Punk", "Rock---Pop Punk", "Rock---Hardcore",
                         "Rock---Post-Hardcore", "Rock---Melodic Hardcore"],
    "Jazz":             ["Jazz---"],
    "Soul":             ["Funk / Soul---Soul", "Funk / Soul---Neo Soul",
                         "Funk / Soul---Rhythm & Blues"],
    "Funk":             ["Funk / Soul---Funk", "Funk / Soul---Afrobeat",
                         "Funk / Soul---Boogie"],
    "R&B":              ["Funk / Soul---Rhythm & Blues", "Funk / Soul---Contemporary R&B",
                         "Funk / Soul---New Jack Swing", "Funk / Soul---Swingbeat"],
    "Reggae":           ["Reggae---"],
    # Naming mismatches -- Discogs uses different labels
    "Drum & Bass":          ["Electronic---Drum n Bass", "Electronic---Jungle",
                             "Electronic---Halftime", "Electronic---Breakcore"],
    "Synthpop":             ["Electronic---Synth-pop", "Electronic---Synthwave",
                             "Electronic---New Wave"],
    "Nu Disco":             ["Electronic---Nu-Disco", "Electronic---Disco"],
    "Italo Disco":          ["Electronic---Italo-Disco", "Electronic---Disco"],
    "Psytrance":            ["Electronic---Psy-Trance", "Electronic---Goa Trance"],
    "P-Funk":               ["Funk / Soul---P.Funk", "Funk / Soul---Funk"],
    "Berlin School":        ["Electronic---Berlin-School", "Electronic---Ambient"],
    # Hip Hop sub-genres
    "Conscious Hip Hop":    ["Hip Hop---Conscious"],
    "Hardcore Hip Hop":     ["Hip Hop---Hardcore Hip-Hop"],
    "Instrumental Hip Hop": ["Hip Hop---Instrumental"],
    "Jazz Rap":             ["Hip Hop---Jazzy Hip-Hop"],
    "Abstract Hip Hop":     ["Electronic---Abstract", "Hip Hop---Instrumental"],
    "Lo-Fi Hip Hop":        ["Hip Hop---Instrumental", "Rock---Lo-Fi"],
    "West Coast Hip Hop":   ["Hip Hop---G-Funk", "Hip Hop---Gangsta"],
    "Dirty South":          ["Hip Hop---Gangsta", "Hip Hop---Thug Rap", "Hip Hop---Crunk"],
    "Southern Hip Hop":     ["Hip Hop---Thug Rap", "Hip Hop---Bounce", "Hip Hop---Crunk"],
    "Cloud Rap":            ["Hip Hop---Cloud Rap"],
    "Underground Hip Hop":  ["Hip Hop---Boom Bap", "Hip Hop---Conscious"],
    "Political Hip Hop":    ["Hip Hop---Conscious"],
    "Comedy Hip Hop":       ["Hip Hop---Comedy Rap"],
    "Experimental Hip Hop": ["Hip Hop---", "Electronic---Abstract"],
    "Hip Hop Soul":         ["Hip Hop---RnB/Swing", "Funk / Soul---Contemporary R&B"],
    # Bass / Club
    "2-Step":               ["Electronic---UK Garage", "Electronic---Speed Garage"],
    "Future Garage":        ["Electronic---UK Garage", "Electronic---Bassline"],
    "UK Funky":             ["Electronic---UK Garage", "Electronic---Funky"],
    "Future Bass":          ["Electronic---Bass Music", "Electronic---Dubstep"],
    "Post-Dubstep":         ["Electronic---Dubstep", "Electronic---Bass Music"],
    "Ghettotech":           ["Electronic---Juke", "Electronic---Techno"],
    "Baltimore Club":       ["Electronic---Juke"],
    "Juke":                 ["Electronic---Juke"],
    "Deconstructed Club":   ["Electronic---Experimental", "Electronic---Abstract"],
    "Breakstep":            ["Electronic---Breakbeat", "Electronic---Dubstep"],
    # Disco / Boogie
    "Dark Disco":           ["Electronic---Nu-Disco", "Electronic---Disco"],
    "Deep Funk":            ["Funk / Soul---Funk", "Funk / Soul---Soul"],
    "Afro-Funk":            ["Funk / Soul---Afrobeat", "Funk / Soul---Funk"],
    # Downtempo
    "Balearic":             ["Electronic---Ambient", "Electronic---Downtempo",
                             "Electronic---House"],
    # IDM / Ambient
    "Hauntology":           ["Electronic---Ambient", "Electronic---Dark Ambient"],
    "Glitch Hop":           ["Electronic---Glitch", "Hip Hop---Instrumental"],
    "Witch House":          ["Electronic---Dark Ambient", "Electronic---Ambient"],
    # Soul / R&B
    "Jazz Funk":            ["Funk / Soul---Funk", "Jazz---"],
    "Quiet Storm":          ["Funk / Soul---Soul", "Funk / Soul---Contemporary R&B"],
    "Smooth Soul":          ["Funk / Soul---Soul", "Funk / Soul---Contemporary R&B"],
    "Southern Soul":        ["Funk / Soul---Soul", "Funk / Soul---Rhythm & Blues"],
    "Classical":        ["Classical---"],
    "Blues":            ["Blues---"],
    # Newly resolved canonicals from Discogs sub-genre tags
    "EBM":              ["Electronic---EBM"],
    "Beatdown":         ["Electronic---Beatdown"],
    "Screw Music":      ["Hip Hop---Screw"],
    "New Jack Swing":   ["Funk / Soul---RnB/Swing", "Funk / Soul---Swingbeat"],
    "Neo Soul":         ["Funk / Soul---Neo Soul"],
    "Bounce":           ["Hip Hop---Bounce"],
}

app = Flask(__name__)

GENRE_GROUPS = [
    ("Electronic",      ["Electronic", "Experimental Electronic", "Progressive Electronic",
                         "Industrial", "Post-Industrial", "Cyberpunk"]),
    ("House",           ["House", "Deep House", "Tech House", "Progressive House",
                         "Chicago House", "French House", "Garage House", "Ambient House",
                         "Acid House", "Electro House", "Ghetto House", "Lo-Fi House",
                         "Melodic House", "Minimal House", "Microhouse", "Organic House",
                         "Outsider House", "Vocal House", "Future House", "Afro House"]),
    ("Techno",          ["Techno", "Minimal Techno", "Hard Techno", "Detroit Techno",
                         "Acid Techno", "Ambient Techno", "Bleep Techno", "Deep Techno",
                         "Dub Techno", "Melodic Techno", "Rave"]),
    ("Drum & Bass",     ["Drum & Bass", "Jungle", "Breakcore", "Drill And Bass"]),
    ("Breaks",          ["Breaks", "Broken Beat", "Breakstep"]),
    ("Bass / Club",     ["Bass", "Dubstep", "Post-Dubstep", "Grime", "UK Garage", "UK Funky",
                         "Future Bass", "Baltimore Club", "Juke", "Deconstructed Club",
                         "Ghettotech", "2-Step", "Gabber", "Future Garage", "New Beat",
                         "Hardcore", "Beatdown"]),
    ("IDM / Ambient",   ["IDM", "Ambient", "Dark Ambient", "Berlin School", "Drone",
                         "Hauntology", "Field Recording", "Glitch Hop", "Electroacoustic",
                         "Minimal", "Noise", "Chiptune", "Experimental"]),
    ("Trance",          ["Trance", "Psytrance", "Spacesynth"]),
    ("Electro",         ["Electro", "Synth", "French Electro"]),
    ("Disco / Boogie",  ["Disco", "Nu Disco", "Italo Disco", "Dark Disco",
                         "Boogie", "Deep Funk", "Funk", "Funky", "P-Funk", "Afro-Funk"]),
    ("Downtempo",       ["Downtempo", "Trip Hop", "Leftfield", "Illbient", "Balearic"]),
    ("Vaporwave",       ["Vaporwave", "Chillwave", "Synthwave", "Mallsoft", "Slushwave",
                         "Chillsynth", "Future Funk", "Vaportrap",
                         "Utopian Virtual", "Hypnagogic Pop"]),
    ("Synthpop",        ["Synthpop", "New Wave", "Coldwave", "Minimal Wave", "EBM",
                         "Electropop", "Dance-Punk", "Dance-Rock", "Ethereal Wave",
                         "Witch House"]),
    ("Hip Hop",         ["Hip Hop", "Abstract Hip Hop", "Conscious Hip Hop",
                         "Experimental Hip Hop", "Hardcore Hip Hop", "Instrumental Hip Hop",
                         "Jazz Rap", "Lo-Fi Hip Hop", "Comedy Hip Hop", "Cloud Rap",
                         "Crunk", "Dirty South", "Political Hip Hop", "Pop Rap",
                         "Southern Hip Hop", "Underground Hip Hop", "West Coast Hip Hop",
                         "Trap", "Miami Bass", "Bounce", "Hip Hop Soul", "Freestyle",
                         "Screw Music"]),
    ("Soul / R&B",      ["Soul", "R&B", "Neo Soul", "New Jack Swing", "Smooth Soul",
                         "Southern Soul", "Urban", "Quiet Storm", "Jazz Funk", "Swing"]),
    ("Rock",            ["Rock", "Alternative Rock", "Art Rock", "Classic Rock",
                         "Indie Rock", "Experimental Rock", "Folk Rock", "Garage Rock",
                         "Glam Rock", "Hard Rock", "Instrumental Rock", "Krautrock",
                         "Noise Rock", "Post-Rock", "Psychedelic Rock", "Slacker Rock",
                         "Comedy Rock", "Anatolian Rock", "Progressive Rock", "Soft Rock",
                         "Jazz Rock", "Surf", "Rap Rock", "Math Rock"]),
    ("Punk / Metal",    ["Punk", "Hardcore Punk", "Post-Punk", "Art Punk", "Pop Punk",
                         "Punk Rock", "Metal", "Sludge Metal"]),
    ("Alternative",     ["Alternative", "Indie", "Indie Pop", "Indie Surf", "Shoegaze",
                         "Dream Pop", "Emo", "Neo-Psychedelia", "Psychedelic Pop",
                         "Britpop", "Indietronica", "Lo-Fi", "Alternative Dance",
                         "Psychedelic Rock"]),
    ("Jazz",            ["Jazz", "Acid Jazz", "Afro-Cuban Jazz", "Contemporary Jazz",
                         "Cool Jazz", "Experimental Jazz", "Free Jazz", "Jazz Fusion",
                         "Latin Jazz", "Post-Bop", "Smooth Jazz", "Soul Jazz",
                         "Ethio-Jazz", "Samba-Jazz", "Bossa Nova"]),
    ("Classical",       ["Classical", "Modern Classical", "Impressionism",
                         "Electroacoustic", "New Age"]),
    ("Folk / Country",  ["Folk", "Folk Pop", "Alternative Country", "Country",
                         "Country Rock", "Americana", "Western", "French Chanson",
                         "Singer-Songwriter", "Mpb", "Brazilian", "Psychedelic Folk"]),
    ("Pop",             ["Pop", "Art Pop", "Indie Pop", "J-Pop", "K-Pop", "City Pop",
                         "Power Pop", "Sunshine Pop", "Yacht Rock", "AOR", "Mod", "Mod Beat"]),
    ("Reggae",          ["Reggae", "Ska", "Dub", "Reggaeton"]),
    ("Blues",           ["Blues"]),
    ("World",           ["World", "Latin", "Afrobeat", "Japanese Percussion"]),
    ("Lounge / Library",["Lounge", "Easy Listening", "Library Music", "Exotica"]),
    ("Other",           ["Comedy", "Spoken Word", "Soundtrack", "A Cappella",
                         "Children's", "Oldies", "Instrumental", "Cabaret", "Gospel"]),
]
_GROUPED_GENRES = {g for _, genres in GENRE_GROUPS for g in genres}

HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Playlist Engine</title>
<link href="https://fonts.googleapis.com/css2?family=Bebas+Neue&family=IBM+Plex+Mono:wght@300;400;500&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #0a0a0a;
    --surface: #111111;
    --border: #222222;
    --accent: #c8f566;
    --accent-dim: #8aaa3a;
    --text: #e8e8e8;
    --text-dim: #666666;
    --error: #ff4444;
    --success: #c8f566;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    background: var(--bg);
    color: var(--text);
    font-family: 'IBM Plex Mono', monospace;
    min-height: 100vh;
    padding: 40px 24px;
  }

  .grain {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 100;
    opacity: 0.03;
    background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='noise'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23noise)'/%3E%3C/svg%3E");
  }

  .container {
    max-width: 900px;
    margin: 0 auto;
  }

  header {
    margin-bottom: 48px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 24px;
  }

  h1 {
    font-family: 'Bebas Neue', sans-serif;
    font-size: clamp(48px, 8vw, 80px);
    letter-spacing: 0.04em;
    line-height: 1;
    color: var(--accent);
  }

  .subtitle {
    color: var(--text-dim);
    font-size: 11px;
    letter-spacing: 0.15em;
    text-transform: uppercase;
    margin-top: 8px;
  }

  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
    margin-bottom: 16px;
  }

  .grid-3 {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 16px;
    margin-bottom: 16px;
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .field.full {
    grid-column: 1 / -1;
  }

  label {
    font-size: 10px;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    color: var(--text-dim);
  }

  input, select {
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--text);
    font-family: 'IBM Plex Mono', monospace;
    font-size: 13px;
    padding: 10px 12px;
    outline: none;
    transition: border-color 0.15s;
    -webkit-appearance: none;
    border-radius: 0;
  }

  input:focus, select:focus {
    border-color: var(--accent);
  }

  input[type="range"] {
    -webkit-appearance: auto;
    padding: 0;
    height: 36px;
    border: none;
    background: transparent;
    cursor: pointer;
  }

  .range-row {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .range-val {
    font-size: 13px;
    color: var(--accent);
    min-width: 36px;
    text-align: right;
  }

  .info-wrap {
    display: inline-block;
    position: relative;
    vertical-align: middle;
    margin-left: 5px;
  }

  .info-btn {
    display: inline-block;
    vertical-align: middle;
    cursor: default;
    color: var(--text-dim);
  }

  .info-wrap .tooltip {
    display: none;
    position: absolute;
    bottom: calc(100% + 6px);
    left: 50%;
    transform: translateX(-50%);
    background: #1a1a1a;
    border: 1px solid var(--border);
    color: var(--text);
    font-size: 11px;
    line-height: 1.5;
    padding: 8px 10px;
    white-space: nowrap;
    z-index: 200;
    pointer-events: none;
    letter-spacing: 0.02em;
    text-transform: none;
  }

  .info-wrap:hover .tooltip {
    display: block;
  }

  .genre-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 4px;
  }

  .genre-pill {
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--text-dim);
    font-family: 'IBM Plex Mono', monospace;
    font-size: 11px;
    padding: 5px 10px;
    cursor: pointer;
    transition: all 0.12s;
    letter-spacing: 0.05em;
    user-select: none;
  }

  .genre-pill:hover {
    border-color: var(--accent-dim);
    color: var(--text);
  }

  .genre-pill.selected {
    background: var(--accent);
    border-color: var(--accent);
    color: #000;
  }

  .genre-group-label {
    width: 100%;
    font-size: 9px;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    color: var(--text-dim);
    padding: 12px 0 4px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 2px;
  }

  .section-title {
    font-size: 10px;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    color: var(--text-dim);
    margin: 24px 0 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
  }

  .actions {
    display: flex;
    gap: 12px;
    margin-top: 24px;
    align-items: center;
  }

  button {
    font-family: 'Bebas Neue', sans-serif;
    font-size: 18px;
    letter-spacing: 0.1em;
    padding: 12px 28px;
    border: none;
    cursor: pointer;
    transition: all 0.12s;
  }

  .btn-primary {
    background: var(--accent);
    color: #000;
  }

  .btn-primary:hover {
    background: #fff;
  }

  .btn-secondary {
    background: transparent;
    color: var(--text-dim);
    border: 1px solid var(--border);
    font-size: 14px;
    font-family: 'IBM Plex Mono', monospace;
  }

  .btn-secondary:hover {
    border-color: var(--accent);
    color: var(--accent);
  }

  #status {
    margin-top: 24px;
    padding: 16px;
    border: 1px solid var(--border);
    font-size: 12px;
    line-height: 1.6;
    display: none;
  }

  #status.success { border-color: var(--success); color: var(--success); }
  #status.error { border-color: var(--error); color: var(--error); }
  #status.loading { border-color: var(--text-dim); color: var(--text-dim); }

  #results {
    margin-top: 24px;
  }

  .track-list {
    border: 1px solid var(--border);
    max-height: 400px;
    overflow-y: auto;
  }

  .track-item {
    display: grid;
    grid-template-columns: 40px 1fr 80px 60px;
    gap: 12px;
    padding: 10px 14px;
    border-bottom: 1px solid var(--border);
    font-size: 11px;
    align-items: center;
    transition: background 0.1s;
  }

  .track-item:hover { background: var(--surface); }
  .track-item:last-child { border-bottom: none; }

  .track-num { color: var(--text-dim); text-align: right; }
  .track-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .track-artist { color: var(--text-dim); font-size: 10px; }
  .track-bpm { color: var(--accent); text-align: right; }
  .track-key { color: var(--text-dim); text-align: right; }

  .track-info {
    overflow: hidden;
  }

  .result-meta {
    font-size: 11px;
    color: var(--text-dim);
    margin-bottom: 12px;
    display: flex;
    gap: 20px;
  }

  .result-meta span { color: var(--accent); }

  ::-webkit-scrollbar { width: 4px; }
  ::-webkit-scrollbar-track { background: var(--bg); }
  ::-webkit-scrollbar-thumb { background: var(--border); }
</style>
</head>
<body>
<div class="grain"></div>
<div class="container">

  <header>
    <h1>Playlist Engine</h1>
    <p class="subtitle">Smart playlist generator &mdash; powered by acoustic analysis</p>
  </header>

  <div class="section-title">Playlist Identity</div>
  <div class="grid">
    <div class="field full">
      <label>Playlist Name</label>
      <input type="text" id="playlist_name" placeholder="Smart Playlist" autocomplete="off"
             onfocus="this.placeholder=''" onblur="this.placeholder='Smart Playlist'">
    </div>
  </div>

  <div class="section-title">Genres</div>
  <div class="field">
    <label>Select one or more genres</label>
    <div class="genre-grid" id="genre-grid">
      <!-- populated by JS -->
    </div>
  </div>

  <div class="section-title">Record Labels</div>
  <div class="field">
    <label>Filter by label &mdash; type to search, click to select</label>
    <input type="text" id="label-search" placeholder="e.g. Warp, Blue Note, Stones Throw..."
           oninput="filterLabels(this.value)" autocomplete="off" style="margin-bottom:8px">
    <div class="genre-grid" id="label-grid">
      <!-- populated by JS -->
    </div>
    <div id="label-count" style="font-size:10px;color:var(--text-dim);margin-top:6px;letter-spacing:0.1em;"></div>
  </div>

  <div class="section-title">Rhythm</div>
  <div class="grid">
    <div class="field">
      <label>BPM Min</label>
      <div class="range-row">
        <input type="range" id="bpm_min" min="60" max="200" value="115" oninput="document.getElementById('bpm_min_val').textContent=this.value">
        <span class="range-val" id="bpm_min_val">115</span>
      </div>
    </div>
    <div class="field">
      <label>BPM Max</label>
      <div class="range-row">
        <input type="range" id="bpm_max" min="60" max="200" value="130" oninput="document.getElementById('bpm_max_val').textContent=this.value">
        <span class="range-val" id="bpm_max_val">130</span>
      </div>
    </div>
  </div>
  <div class="grid-3">
    <div class="field">
      <label>Stroke Rate (SPM) &mdash; blank = off</label>
      <input type="number" id="spm" min="14" max="40" step="1" placeholder="e.g. 22" oninput="updateSpm()">
    </div>
    <div class="field">
      <label>SPM Tolerance</label>
      <select id="spm_tol" onchange="updateSpm()">
        <option value="2">&plusmn;2%</option>
        <option value="4">&plusmn;4%</option>
        <option value="6">&plusmn;6%</option>
      </select>
    </div>
    <div class="field">
      <label>Max Track Length</label>
      <select id="max_minutes">
        <option value="0">Any</option>
        <option value="12">12 min (skip mixes)</option>
        <option value="8">8 min</option>
      </select>
    </div>
  </div>
  <div id="spm_note" style="font-size:11px;color:var(--text-dim);margin:-4px 0 12px;"></div>

  <div class="section-title">Energy &amp; Feel</div>
  <div class="grid-3">
    <div class="field">
      <label>Danceability Min <span class="info-wrap"><svg class="info-btn" viewBox="0 0 14 14" width="14" height="14" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="7" cy="7" r="6.5" stroke="currentColor" stroke-width="1"/><circle cx="7" cy="4.5" r="0.9" fill="currentColor"/><line x1="7" y1="6.5" x2="7" y2="10.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg><span class="tooltip">0.0 – 3.0 &nbsp;|&nbsp; How rhythmically suitable a track is for dancing.<br>Higher = more driving, groove-forward beat.<br>e.g. high danceability + low energy = bossa nova, downtempo</span></span></label>
      <div class="range-row">
        <input type="range" id="dance_min" min="0" max="3" step="0.1" value="0" oninput="document.getElementById('dance_min_val').textContent=parseFloat(this.value).toFixed(1)">
        <span class="range-val" id="dance_min_val">0.0</span>
      </div>
    </div>
    <div class="field">
      <label>Energy Min <span class="info-wrap"><svg class="info-btn" viewBox="0 0 14 14" width="14" height="14" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="7" cy="7" r="6.5" stroke="currentColor" stroke-width="1"/><circle cx="7" cy="4.5" r="0.9" fill="currentColor"/><line x1="7" y1="6.5" x2="7" y2="10.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg><span class="tooltip">0 – 100 &nbsp;|&nbsp; Perceived intensity and activity of a track.<br>Higher = louder, faster, more dynamic.</span></span></label>
      <div class="range-row">
        <input type="range" id="energy_min" min="0" max="100" value="0" oninput="document.getElementById('energy_min_val').textContent=this.value">
        <span class="range-val" id="energy_min_val">0</span>
      </div>
    </div>
    <div class="field">
      <label>Mood</label>
      <select id="mood">
        <option value="">Any</option>
        <option value="minor">Minor (dark/moody)</option>
        <option value="major">Major (bright/uplifting)</option>
      </select>
    </div>
  </div>

  <div class="section-title">Genre Strictness</div>
  <div class="grid">
    <div class="field full">
      <label>Discogs Model Confidence &mdash; 0 = off &nbsp;|&nbsp; higher = acoustically stricter</label>
      <div class="range-row">
        <input type="range" id="discogs_confidence" min="0" max="50" value="0" step="5"
               oninput="document.getElementById('discogs_confidence_val').textContent=this.value+'%'">
        <span class="range-val" id="discogs_confidence_val">0%</span>
      </div>
    </div>
  </div>

  <div class="section-title">Output</div>
  <div class="grid">
    <div class="field">
      <label>Track Count</label>
      <div class="range-row">
        <input type="range" id="track_count" min="10" max="200" value="50" step="10" oninput="document.getElementById('track_count_val').textContent=this.value">
        <span class="range-val" id="track_count_val">50</span>
      </div>
    </div>
    <div class="field">
      <label>Sort By</label>
      <select id="sort_by">
        <option value="random">Random</option>
        <option value="bpm_asc">BPM (low to high)</option>
        <option value="bpm_desc">BPM (high to low)</option>
        <option value="energy_desc">Energy (highest first)</option>
        <option value="danceability_desc">Danceability (highest first)</option>
      </select>
    </div>
  </div>

  <div class="actions">
    <button class="btn-primary" onclick="preview()">Preview</button>
    <button class="btn-primary" onclick="pushToPlex()" id="push-btn" style="display:none">Push to Plex</button>
    <button class="btn-secondary" onclick="reset()">Reset</button>
  </div>

  <div id="status"></div>
  <div id="results"></div>

</div>

<script>
const GENRE_GROUPS = {{ genre_groups|tojson }};
const ALL_LABELS = {{ all_labels|tojson }};
const LABEL_MIN_PILL_COUNT = {{ label_min_pill_count }};
let previewTracks = [];

// Build genre pills grouped by category
const grid = document.getElementById('genre-grid');
GENRE_GROUPS.forEach(([groupName, genres]) => {
  const label = document.createElement('div');
  label.className = 'genre-group-label';
  label.textContent = groupName;
  grid.appendChild(label);
  genres.forEach(g => {
    const pill = document.createElement('div');
    pill.className = 'genre-pill';
    pill.textContent = g;
    pill.dataset.genre = g;
    pill.onclick = () => pill.classList.toggle('selected');
    grid.appendChild(pill);
  });
});

// Build label pills
const labelGrid = document.getElementById('label-grid');
const labelCountEl = document.getElementById('label-count');

ALL_LABELS.forEach(([name, count]) => {
  const pill = document.createElement('div');
  pill.className = 'genre-pill';
  pill.textContent = name;
  pill.dataset.label = name;
  pill.dataset.count = count;
  pill.style.display = count >= LABEL_MIN_PILL_COUNT ? '' : 'none';
  pill.onclick = () => pill.classList.toggle('selected');
  labelGrid.appendChild(pill);
});

function updateLabelCount() {
  const visible = [...labelGrid.querySelectorAll('.genre-pill')].filter(p => p.style.display !== 'none').length;
  const total = ALL_LABELS.length;
  labelCountEl.textContent = visible < total
    ? `Showing ${visible} of ${total} labels — type to search more`
    : `${total} labels`;
}
updateLabelCount();

function filterLabels(query) {
  const q = query.trim().toLowerCase();
  labelGrid.querySelectorAll('.genre-pill').forEach(pill => {
    const name = pill.dataset.label.toLowerCase();
    const count = parseInt(pill.dataset.count, 10);
    if (!q) {
      pill.style.display = count >= LABEL_MIN_PILL_COUNT ? '' : 'none';
    } else {
      pill.style.display = name.includes(q) ? '' : 'none';
    }
  });
  updateLabelCount();
}

function getParams() {
  const selected = [...document.querySelectorAll('#genre-grid .genre-pill.selected')].map(p => p.dataset.genre);
  const selectedLabels = [...document.querySelectorAll('#label-grid .genre-pill.selected')].map(p => p.dataset.label);
  return {
    playlist_name: document.getElementById('playlist_name').value.trim() || 'Smart Playlist',
    genres: selected,
    labels: selectedLabels,
    bpm_min: parseFloat(document.getElementById('bpm_min').value),
    bpm_max: parseFloat(document.getElementById('bpm_max').value),
    dance_min: parseFloat(document.getElementById('dance_min').value),
    energy_min: parseFloat(document.getElementById('energy_min').value),
    mood: document.getElementById('mood').value,
    track_count: parseInt(document.getElementById('track_count').value),
    sort_by: document.getElementById('sort_by').value,
    discogs_min_confidence: parseInt(document.getElementById('discogs_confidence').value) / 100,
    spm: parseFloat(document.getElementById('spm').value) || 0,
    spm_tolerance: parseFloat(document.getElementById('spm_tol').value) / 100,
    max_minutes: parseFloat(document.getElementById('max_minutes').value) || 0,
  };
}

// Rowing: music BPM = SPM x 8 (full time) or SPM x 4 (half time). Both bands are
// searched because the BPM detector often reports fast tracks at half speed.
// Stroke-rate mixes only use beat-driven tracks, so danceability has a 1.5 floor.
const SPM_DANCE_MIN = {{ spm_dance_min }};
let danceBeforeSpm = null;
function updateDanceFloor(active) {
  const el = document.getElementById('dance_min');
  if (active && danceBeforeSpm === null) {
    danceBeforeSpm = el.value;
    el.min = SPM_DANCE_MIN;
    el.value = Math.max(parseFloat(danceBeforeSpm), SPM_DANCE_MIN);
  } else if (!active && danceBeforeSpm !== null) {
    el.min = 0;
    el.value = danceBeforeSpm;
    danceBeforeSpm = null;
  }
  document.getElementById('dance_min_val').textContent = parseFloat(el.value).toFixed(1);
}

function updateSpm() {
  const spm = parseFloat(document.getElementById('spm').value) || 0;
  const tol = parseFloat(document.getElementById('spm_tol').value) / 100;
  const note = document.getElementById('spm_note');
  ['bpm_min', 'bpm_max'].forEach(id => document.getElementById(id).disabled = spm > 0);
  updateDanceFloor(spm > 0);
  if (spm > 0) {
    document.getElementById('max_minutes').value = '12';
    const f = n => n.toFixed(0);
    note.textContent = `Searching ${f(spm*8*(1-tol))}\u2013${f(spm*8*(1+tol))} BPM and ${f(spm*4*(1-tol))}\u2013${f(spm*4*(1+tol))} BPM (half time). BPM sliders ignored; genre optional. Danceability ${SPM_DANCE_MIN}+ only.`;
  } else {
    note.textContent = '';
  }
}

function setStatus(msg, type) {
  const el = document.getElementById('status');
  el.textContent = msg;
  el.className = type;
  el.style.display = 'block';
}

async function preview() {
  const params = getParams();
  if (params.genres.length === 0 && params.labels.length === 0 && !params.spm) {
    setStatus('Select at least one genre or label, or enter a stroke rate.', 'error');
    return;
  }
  setStatus('Querying...', 'loading');
  document.getElementById('results').innerHTML = '';
  document.getElementById('push-btn').style.display = 'none';

  const res = await fetch('/preview', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(params)
  });
  const data = await res.json();

  if (data.error) {
    setStatus(data.error, 'error');
    return;
  }

  previewTracks = data.tracks;
  renderResults(data);
}

function renderResults(data) {
  if (data.tracks.length === 0) {
    setStatus('No tracks matched. Try broadening your filters.', 'error');
    return;
  }

  setStatus(`Found ${data.total_matched} matching tracks. Showing ${data.tracks.length}.`, 'success');
  document.getElementById('push-btn').style.display = 'block';

  const html = `
    <div class="result-meta">
      <div>Tracks: <span>${data.tracks.length}</span></div>
      <div>Avg BPM: <span>${data.avg_bpm}</span></div>
      <div>Genres: <span>${data.genre_summary}</span></div>
    </div>
    <div class="track-list">
      ${data.tracks.map((t, i) => `
        <div class="track-item">
          <div class="track-num">${i+1}</div>
          <div class="track-info">
            <div class="track-title">${t.title || t.filename}</div>
            <div class="track-artist">${t.artist || ''}</div>
          </div>
          <div class="track-bpm">${t.bpm ? t.bpm.toFixed(0) + ' bpm' : ''}${t.spm ? ' \u00b7 ' + t.spm.toFixed(1) + ' spm' : ''}</div>
          <div class="track-key">${t.key ? t.key + ' ' + t.scale : ''}</div>
        </div>
      `).join('')}
    </div>
  `;
  document.getElementById('results').innerHTML = html;
}

async function pushToPlex() {
  const params = getParams();
  if (previewTracks.length === 0) return;

  setStatus('Pushing to Plex...', 'loading');

  const res = await fetch('/push', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({...params, tracks: previewTracks})
  });
  const data = await res.json();

  if (data.error) {
    setStatus('Error: ' + data.error, 'error');
  } else {
    setStatus(`Playlist "${params.playlist_name}" pushed to Plex with ${data.track_count} tracks.`, 'success');
  }
}

function reset() {
  document.querySelectorAll('.genre-pill.selected').forEach(p => p.classList.remove('selected'));
  document.getElementById('label-search').value = '';
  filterLabels('');
  document.getElementById('spm').value = '';
  document.getElementById('max_minutes').value = '0';
  updateSpm();
  document.getElementById('results').innerHTML = '';
  document.getElementById('status').style.display = 'none';
  document.getElementById('push-btn').style.display = 'none';
  previewTracks = [];
}
</script>
</body>
</html>
"""


LABEL_MIN_PILL_COUNT = 50  # labels below this count are hidden until searched

def get_labels():
    """Return all canonical labels with track counts, sorted descending."""
    try:
        conn = sqlite3.connect(GENRE_DB)
        rows = conn.execute("""
            SELECT canonical_label, COUNT(*) as cnt
            FROM track_labels
            WHERE canonical_label IS NOT NULL
            GROUP BY canonical_label
            ORDER BY cnt DESC
        """).fetchall()
        conn.close()
        return [(label, cnt) for label, cnt in rows]
    except Exception:
        return []


def get_genres():
    conn = sqlite3.connect(GENRE_DB)
    rows = conn.execute("""
        SELECT canonical_genre, COUNT(*) as cnt
        FROM track_genres
        WHERE canonical_genre IS NOT NULL
        GROUP BY canonical_genre
    """).fetchall()
    conn.close()
    available = {row[0] for row in rows if row[1] >= 5}

    grouped = []
    seen = set()
    for group_name, genres in GENRE_GROUPS:
        members = [g for g in genres if g in available and g not in seen]
        if members:
            grouped.append([group_name, members])
            seen.update(members)

    # Merge any ungrouped genres into the existing Other group or append a new one
    ungrouped = sorted(available - seen)
    if ungrouped:
        for entry in grouped:
            if entry[0] == "Other":
                entry[1].extend(ungrouped)
                break
        else:
            grouped.append(["Other", ungrouped])

    return grouped


def _passes_discogs_filter(discogs_genres_json, target_styles, min_confidence):
    """Return True if the track has at least one Discogs genre matching target_styles
    at or above min_confidence. Tracks with no Discogs data pass through."""
    if not discogs_genres_json:
        return True
    try:
        genres = json.loads(discogs_genres_json)
    except (ValueError, TypeError):
        return True
    for g in genres:
        if g.get("confidence", 0) < min_confidence:
            continue
        name = g.get("genre", "")
        sub = name.split("---")[-1] if "---" in name else name
        for style in target_styles:
            if style.endswith("---"):
                if name.startswith(style):
                    return True
            elif "---" in style:
                if name == style:
                    return True
            else:
                if style.lower() == sub.lower():
                    return True
    return False


# Stroke-rate mixes only use beat-driven tracks (danceability floor)
SPM_DANCE_MIN = 1.5


def query_tracks(params):
    genres = params.get("genres", [])
    labels = params.get("labels", [])
    bpm_min = params.get("bpm_min", 0)
    bpm_max = params.get("bpm_max", 300)
    dance_min = params.get("dance_min", 0)
    energy_min = params.get("energy_min", 0)
    mood = params.get("mood", "")
    track_count = params.get("track_count", 50)
    sort_by = params.get("sort_by", "random")
    discogs_min_confidence = params.get("discogs_min_confidence", 0.0)
    spm = float(params.get("spm") or 0)
    spm_tol = float(params.get("spm_tolerance") or 0.02)
    max_minutes = float(params.get("max_minutes") or 0)

    # Rowing stroke rate: music BPM = SPM x 8, or SPM x 4 at half time. Search both
    # bands, since the detector often reports fast tracks at half speed (2026-12-30).
    if spm > 0:
        dance_min = max(float(dance_min or 0), SPM_DANCE_MIN)
        full_lo, full_hi = spm * 8 * (1 - spm_tol), spm * 8 * (1 + spm_tol)
        bpm_clause = "((af.bpm BETWEEN ? AND ?) OR (af.bpm BETWEEN ? AND ?))"
        bpm_params = [full_lo, full_hi, full_lo / 2, full_hi / 2]
    else:
        bpm_clause = "af.bpm BETWEEN ? AND ?"
        bpm_params = [bpm_min, bpm_max]
    length_clause = "AND af.duration_secs <= ?" if max_minutes > 0 else ""
    length_params = [max_minutes * 60] if max_minutes > 0 else []

    sort_map = {
        "random": "RANDOM()",
        "bpm_asc": "af.bpm ASC",
        "bpm_desc": "af.bpm DESC",
        "energy_desc": "af.energy DESC",
        "danceability_desc": "af.danceability DESC",
    }
    order = sort_map.get(sort_by, "RANDOM()")

    genre_join = ""
    genre_clause = ""
    genre_params = []
    if genres:
        genre_placeholders = ",".join("?" * len(genres))
        genre_join = "JOIN gdb.track_genres tg ON tg.file_path = af.file_path"
        genre_clause = f"AND tg.canonical_genre IN ({genre_placeholders})"
        genre_params = genres

    label_join = ""
    label_clause = ""
    label_params = []
    if labels:
        label_placeholders = ",".join("?" * len(labels))
        label_join = "JOIN gdb.track_labels tl ON tl.file_path = af.file_path"
        label_clause = f"AND tl.canonical_label IN ({label_placeholders})"
        label_params = labels

    # Attach genre DB to acoustic DB connection
    conn = sqlite3.connect(ACOUSTIC_DB)
    conn.execute(f"ATTACH DATABASE '{GENRE_DB}' AS gdb")

    mood_clause = f"AND af.scale = ?" if mood else ""
    mood_params = [mood] if mood else []

    # Fetch extra rows when Discogs filtering is active so we still hit track_count after filtering
    fetch_limit = track_count * 3 if discogs_min_confidence > 0 else track_count

    query = f"""
        SELECT DISTINCT
            af.file_path,
            af.bpm,
            af.key,
            af.scale,
            af.danceability,
            af.energy,
            t.title,
            t.artist,
            t.album,
            af.discogs_genres
        FROM acoustic_features af
        JOIN gdb.tracks t ON t.file_path = af.file_path
        {genre_join}
        {label_join}
        WHERE {bpm_clause}
          {length_clause}
          AND af.danceability >= ?
          AND af.energy >= ?
          AND af.error IS NULL
          {mood_clause}
          {genre_clause}
          {label_clause}
        ORDER BY {order}
        LIMIT ?
    """

    base_params = bpm_params + length_params + [dance_min, energy_min] + mood_params + genre_params + label_params + [fetch_limit]

    rows = conn.execute(query, base_params).fetchall()

    # Total count (pre-Discogs-filter, used for UI display)
    count_query = f"""
        SELECT COUNT(DISTINCT af.file_path)
        FROM acoustic_features af
        JOIN gdb.tracks t ON t.file_path = af.file_path
        {genre_join}
        {label_join}
        WHERE {bpm_clause}
          {length_clause}
          AND af.danceability >= ?
          AND af.energy >= ?
          AND af.error IS NULL
          {mood_clause}
          {genre_clause}
          {label_clause}
    """
    count_params = bpm_params + length_params + [dance_min, energy_min] + mood_params + genre_params + label_params
    total = conn.execute(count_query, count_params).fetchone()[0]

    conn.close()

    # Post-filter by Discogs confidence if threshold is set
    if discogs_min_confidence > 0 and genres:
        target_styles = []
        for g in genres:
            mapped = CANONICAL_TO_DISCOGS.get(g)
            if mapped:
                target_styles.extend(mapped)
            else:
                target_styles.append(g)
        rows = [r for r in rows if _passes_discogs_filter(r[9], target_styles, discogs_min_confidence)]

    tracks = []
    for row in rows[:track_count]:
        tracks.append({
            "file_path": row[0],
            "bpm": row[1],
            "key": row[2],
            "scale": row[3],
            "danceability": row[4],
            "energy": row[5],
            "title": row[6],
            "artist": row[7],
            "album": row[8],
            "filename": row[0].split("/")[-1],
            # Stroke rate this track supports: BPM/8 in the full-time band, BPM/4 at half time
            "spm": (row[1] / 8 if row[1] >= spm * 6 else row[1] / 4) if spm > 0 and row[1] else None,
        })

    tracks = _spread_artists(tracks)
    return tracks, total


def _spread_artists(tracks):
    """Reorder tracks to spread artists across the playlist.

    Uses a cooldown window that scales with artist diversity: with many artists
    the same artist won't appear again for several tracks; with few artists it
    falls back gracefully rather than blocking placement.
    """
    from collections import deque
    buckets = {}
    for t in tracks:
        buckets.setdefault(t["artist"], deque()).append(t)

    # How many tracks to wait before repeating an artist.
    # Scales with diversity but caps at 4 to stay practical with small pools.
    cooldown = min(4, max(1, len(buckets) - 1))

    result = []
    recent = []  # artists placed in the last `cooldown` slots

    while buckets:
        placed = False
        candidates = sorted(buckets.items(), key=lambda x: -len(x[1]))
        for artist, q in candidates:
            if artist not in recent[-cooldown:]:
                result.append(q.popleft())
                recent.append(artist)
                if not q:
                    del buckets[artist]
                placed = True
                break
        if not placed:
            # Every remaining artist is in cooldown — just take the most available
            for artist, q in candidates:
                if q:
                    result.append(q.popleft())
                    recent.append(artist)
                    if not q:
                        del buckets[artist]
                    break

    return result


def get_plex_rating_keys(file_paths):
    """Look up Plex ratingKey for each file path."""
    conn = sqlite3.connect(GENRE_DB)
    placeholders = ",".join("?" * len(file_paths))
    rows = conn.execute(
        f"SELECT file_path, plex_rating_key FROM tracks WHERE file_path IN ({placeholders})",
        file_paths
    ).fetchall()
    conn.close()
    return {row[0]: row[1] for row in rows if row[1]}


def push_playlist_to_plex(name, tracks):
    """Create or overwrite a Plex playlist."""
    headers = {
        "X-Plex-Token": PLEX_TOKEN,
        "Accept": "application/json"
    }

    # Get rating keys
    file_paths = [t["file_path"] for t in tracks]
    rating_key_map = get_plex_rating_keys(file_paths)
    rating_keys = [rating_key_map[fp] for fp in file_paths if fp in rating_key_map]

    if not rating_keys:
        return None, "No Plex rating keys found for these tracks"

    # Check if playlist already exists
    r = requests.get(f"{PLEX_HOST}/playlists", headers=headers, params={"playlistType": "audio"})
    existing_id = None
    if r.ok:
        playlists = r.json().get("MediaContainer", {}).get("Metadata", [])
        for pl in playlists:
            if pl.get("title") == name:
                existing_id = pl.get("ratingKey")
                break

    # Delete existing playlist if found
    if existing_id:
        requests.delete(f"{PLEX_HOST}/playlists/{existing_id}", headers=headers)

    # Create new playlist
    uri = f"server://{PLEX_MACHINE_ID}/com.plexapp.plugins.library/library/metadata/{','.join(rating_keys)}"
    r = requests.post(
        f"{PLEX_HOST}/playlists",
        headers=headers,
        params={
            "type": "audio",
            "title": name,
            "smart": 0,
            "uri": uri,
        }
    )

    if not r.ok:
        return None, f"Plex API error: {r.status_code} {r.text}"

    return len(rating_keys), None


@app.route("/")
def index():
    genre_groups = get_genres()
    all_labels = get_labels()
    return render_template_string(
        HTML, spm_dance_min=SPM_DANCE_MIN,
        genre_groups=genre_groups,
        all_labels=all_labels,
        label_min_pill_count=LABEL_MIN_PILL_COUNT,
    )


@app.route("/preview", methods=["POST"])
def preview():
    params = request.json
    try:
        tracks, total = query_tracks(params)
        if not tracks:
            return jsonify({"tracks": [], "total_matched": 0})

        bpms = [t["bpm"] for t in tracks if t["bpm"]]
        avg_bpm = round(sum(bpms) / len(bpms), 1) if bpms else 0
        genres = list(set(params.get("genres", [])))
        genre_summary = (", ".join(genres[:3]) + ("..." if len(genres) > 3 else "")) if genres else "Any"

        return jsonify({
            "tracks": tracks,
            "total_matched": total,
            "avg_bpm": avg_bpm,
            "genre_summary": genre_summary,
        })
    except Exception as e:
        return jsonify({"error": str(e)})


@app.route("/push", methods=["POST"])
def push():
    params = request.json
    tracks = params.get("tracks", [])
    name = params.get("playlist_name", "Smart Playlist")

    if not tracks:
        return jsonify({"error": "No tracks to push"})

    try:
        count, error = push_playlist_to_plex(name, tracks)
        if error:
            return jsonify({"error": error})
        return jsonify({"track_count": count})
    except Exception as e:
        return jsonify({"error": str(e)})


if __name__ == "__main__":
    print("Starting Playlist Engine at http://localhost:5005")
    app.run(host="0.0.0.0", port=5005, debug=False)
