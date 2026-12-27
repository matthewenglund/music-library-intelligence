#!/usr/bin/env python3
"""Find lossy files and likely fake FLACs (MP3/AAC transcodes) in a folder.

Usage:
    music_env/bin/python flac_check.py "/path/to/music/Artist"
    music_env/bin/python flac_check.py --all FOLDER    # list every FLAC, not just suspects

How it works: decodes up to 60 seconds from the middle of each FLAC, averages
its spectrum, and looks for a "cliff" above 15 kHz: a drop of 25 dB or more
inside about 1 kHz, below 20.3 kHz. MP3 encoders cut everything above
~16 kHz (128k) to ~19.5-20 kHz (320k/V0); real CD rips keep going to ~20.5-22 kHz.
Old recordings, vinyl/tape rips and lo-fi masters can be flagged too, so an
album where every track has the same cutoff is the strongest sign.
Results are for review only; nothing is changed or deleted.
"""
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

LOSSY = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
CLIFF_DB = 25
MAX_CLIFF_HZ = 20300


def spectrum(path):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=sample_rate:format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True).stdout.split()
    sr, dur = int(probe[0]), float(probe[1])
    start = max(0.0, dur / 2 - 30)
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.1f}", "-t", "60", "-i", str(path),
         "-ac", "1", "-f", "f32le", "-"],
        capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    n = 4096
    frames = x[: len(x) // n * n].reshape(-1, n) * np.hanning(n)
    power = (np.abs(np.fft.rfft(frames, axis=1)) ** 2).mean(0)
    freqs = np.fft.rfftfreq(n, 1 / sr)
    db = 10 * np.log10(power + 1e-20)
    return freqs, db - np.median(db[(freqs > 2000) & (freqs < 8000)])


def find_cliff(freqs, rel):
    """Biggest drop between the 750 Hz just below and just above a point, 15 kHz up."""
    best_db, best_hz = 0.0, 0
    for hz in range(15000, MAX_CLIFF_HZ + 1, 100):
        below = rel[(freqs >= hz - 900) & (freqs < hz - 150)]
        above = rel[(freqs > hz + 150) & (freqs <= hz + 900)]
        if len(below) and len(above):
            drop = below.mean() - above.mean()
            if drop > best_db:
                best_db, best_hz = drop, hz
    return best_db, best_hz


def main():
    args = sys.argv[1:]
    show_all = "--all" in args
    args = [a for a in args if a != "--all"]
    if len(args) != 1:
        sys.exit(__doc__)
    root = Path(args[0])

    lossy = sorted(p for p in root.rglob("*") if p.suffix.lower() in LOSSY and not p.name.startswith("._"))
    flacs = sorted(p for p in root.rglob("*") if p.suffix.lower() == ".flac" and not p.name.startswith("._"))

    print(f"== Lossy files ({len(lossy)}) ==")
    for p in lossy:
        print(f"  {p.relative_to(root)}")

    print(f"\n== FLACs ({len(flacs)}): SUSPECT = cliff of {CLIFF_DB}+ dB below {MAX_CLIFF_HZ/1000:.1f} kHz ==")
    albums = defaultdict(lambda: [0, 0, []])
    for p in flacs:
        for attempt in (1, 2):  # SMB reads occasionally come back empty; retry once
            try:
                drop, hz = find_cliff(*spectrum(p))
                break
            except Exception as e:  # unreadable or truncated file
                err = e
        else:
            print(f"  ERROR    {p.relative_to(root)} ({err})")
            continue
        suspect = drop >= CLIFF_DB
        a = albums[p.parent]
        a[0] += 1
        if suspect:
            a[1] += 1
            a[2].append(hz)
        if suspect or show_all:
            where = f"at {hz/1000:4.1f} kHz" if drop >= 10 else "         "
            print(f"  {'SUSPECT' if suspect else 'ok':8} {drop:4.0f} dB {where}  {p.relative_to(root)}")

    flagged = {k: v for k, v in albums.items() if v[1]}
    print(f"\n== Albums with suspects ({len(flagged)} of {len(albums)}) ==")
    for folder, (total, bad, hzs) in sorted(flagged.items()):
        print(f"  {bad}/{total} tracks, cutoff ~{np.median(hzs)/1000:.1f} kHz  {folder.relative_to(root) if folder != root else '.'}")


if __name__ == "__main__":
    main()
