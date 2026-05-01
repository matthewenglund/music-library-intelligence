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
# --------------

app = Flask(__name__)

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
      <input type="text" id="playlist_name" placeholder="e.g. Moody Deep House" value="Smart Playlist">
    </div>
  </div>

  <div class="section-title">Genres</div>
  <div class="field">
    <label>Select one or more genres</label>
    <div class="genre-grid" id="genre-grid">
      <!-- populated by JS -->
    </div>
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

  <div class="section-title">Energy &amp; Feel</div>
  <div class="grid-3">
    <div class="field">
      <label>Danceability Min</label>
      <div class="range-row">
        <input type="range" id="dance_min" min="0" max="3" step="0.1" value="0" oninput="document.getElementById('dance_min_val').textContent=parseFloat(this.value).toFixed(1)">
        <span class="range-val" id="dance_min_val">0.0</span>
      </div>
    </div>
    <div class="field">
      <label>Energy Min</label>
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
const GENRES = {{ genres|tojson }};
let previewTracks = [];

// Build genre pills
const grid = document.getElementById('genre-grid');
GENRES.forEach(g => {
  const pill = document.createElement('div');
  pill.className = 'genre-pill';
  pill.textContent = g;
  pill.dataset.genre = g;
  pill.onclick = () => pill.classList.toggle('selected');
  grid.appendChild(pill);
});

function getParams() {
  const selected = [...document.querySelectorAll('.genre-pill.selected')].map(p => p.dataset.genre);
  return {
    playlist_name: document.getElementById('playlist_name').value,
    genres: selected,
    bpm_min: parseFloat(document.getElementById('bpm_min').value),
    bpm_max: parseFloat(document.getElementById('bpm_max').value),
    dance_min: parseFloat(document.getElementById('dance_min').value),
    energy_min: parseFloat(document.getElementById('energy_min').value),
    mood: document.getElementById('mood').value,
    track_count: parseInt(document.getElementById('track_count').value),
    sort_by: document.getElementById('sort_by').value,
  };
}

function setStatus(msg, type) {
  const el = document.getElementById('status');
  el.textContent = msg;
  el.className = type;
  el.style.display = 'block';
}

async function preview() {
  const params = getParams();
  if (params.genres.length === 0) {
    setStatus('Select at least one genre.', 'error');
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
          <div class="track-bpm">${t.bpm ? t.bpm.toFixed(0) + ' bpm' : ''}</div>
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
  document.getElementById('results').innerHTML = '';
  document.getElementById('status').style.display = 'none';
  document.getElementById('push-btn').style.display = 'none';
  previewTracks = [];
}
</script>
</body>
</html>
"""


def get_genres():
    conn = sqlite3.connect(GENRE_DB)
    rows = conn.execute("""
        SELECT canonical_genre, COUNT(*) as cnt
        FROM track_genres
        WHERE canonical_genre IS NOT NULL
        GROUP BY canonical_genre
        ORDER BY cnt DESC
    """).fetchall()
    conn.close()
    return [row[0] for row in rows if row[1] >= 10]


def query_tracks(params):
    genres = params.get("genres", [])
    bpm_min = params.get("bpm_min", 0)
    bpm_max = params.get("bpm_max", 300)
    dance_min = params.get("dance_min", 0)
    energy_min = params.get("energy_min", 0)
    mood = params.get("mood", "")
    track_count = params.get("track_count", 50)
    sort_by = params.get("sort_by", "random")

    sort_map = {
        "random": "RANDOM()",
        "bpm_asc": "af.bpm ASC",
        "bpm_desc": "af.bpm DESC",
        "energy_desc": "af.energy DESC",
        "danceability_desc": "af.danceability DESC",
    }
    order = sort_map.get(sort_by, "RANDOM()")

    # Build genre filter using track_genres table from genre DB
    genre_placeholders = ",".join("?" * len(genres))

    # Attach genre DB to acoustic DB connection
    conn = sqlite3.connect(ACOUSTIC_DB)
    conn.execute(f"ATTACH DATABASE '{GENRE_DB}' AS gdb")

    mood_clause = f"AND af.scale = ?" if mood else ""
    mood_params = [mood] if mood else []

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
            t.album
        FROM acoustic_features af
        JOIN gdb.tracks t ON t.file_path = af.file_path
        JOIN gdb.track_genres tg ON tg.file_path = af.file_path
        WHERE af.bpm BETWEEN ? AND ?
          AND af.danceability >= ?
          AND af.energy >= ?
          AND af.error IS NULL
          {mood_clause}
          AND tg.canonical_genre IN ({genre_placeholders})
        ORDER BY {order}
        LIMIT ?
    """

    base_params = [bpm_min, bpm_max, dance_min, energy_min] + mood_params + genres + [track_count]

    rows = conn.execute(query, base_params).fetchall()

    # Also get total count
    count_query = f"""
        SELECT COUNT(DISTINCT af.file_path)
        FROM acoustic_features af
        JOIN gdb.tracks t ON t.file_path = af.file_path
        JOIN gdb.track_genres tg ON tg.file_path = af.file_path
        WHERE af.bpm BETWEEN ? AND ?
          AND af.danceability >= ?
          AND af.energy >= ?
          AND af.error IS NULL
          {mood_clause}
          AND tg.canonical_genre IN ({genre_placeholders})
    """
    count_params = [bpm_min, bpm_max, dance_min, energy_min] + mood_params + genres
    total = conn.execute(count_query, count_params).fetchone()[0]

    conn.close()

    tracks = []
    for row in rows:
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
        })

    return tracks, total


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
    genres = get_genres()
    return render_template_string(HTML, genres=genres)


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
        genre_summary = ", ".join(genres[:3]) + ("..." if len(genres) > 3 else "")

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
    print("Starting Playlist Engine at http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
