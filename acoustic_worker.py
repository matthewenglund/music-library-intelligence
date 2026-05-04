#!/usr/bin/env python3
"""
acoustic_worker.py
Processes a single audio file and prints JSON features to stdout.
Called as a subprocess by acoustic_extract.py.
Usage: python3 acoustic_worker.py <file_path>
"""

import os
import sys
import json
import numpy as np

import essentia.standard as es
import essentia
essentia.log.warningActive = False
essentia.log.infoActive = False

SAMPLE_RATE = 44100
DISCOGS_SAMPLE_RATE = 16000
TOP_N_GENRES = 10

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_MODEL_DIR = os.environ.get("MODEL_DIR", os.path.join(_SCRIPT_DIR, "models"))
DISCOGS_MODEL_PATH = os.path.join(_MODEL_DIR, "discogs-effnet-bs64-1.pb")
DISCOGS_LABELS_PATH = os.path.join(_MODEL_DIR, "discogs-effnet-bs64-1.json")


def predict_discogs_genres(audio_44k):
    if not os.path.exists(DISCOGS_MODEL_PATH) or not os.path.exists(DISCOGS_LABELS_PATH):
        return None
    with open(DISCOGS_LABELS_PATH) as f:
        labels = json.load(f)["classes"]
    resampler = es.Resample(inputSampleRate=SAMPLE_RATE, outputSampleRate=DISCOGS_SAMPLE_RATE)
    audio_16k = resampler(audio_44k)
    model = es.TensorflowPredictEffnetDiscogs(graphFilename=DISCOGS_MODEL_PATH, output="PartitionedCall:0")
    preds = model(audio_16k)
    avg = np.mean(preds, axis=0) if preds.ndim > 1 else preds
    top_indices = np.argsort(avg)[::-1][:TOP_N_GENRES]
    return [
        {"genre": labels[i], "confidence": round(float(avg[i]), 4)}
        for i in top_indices
        if avg[i] > 0.01
    ]


def extract_features(file_path):
    features = {}

    loader = es.MonoLoader(filename=file_path, sampleRate=SAMPLE_RATE)
    audio = loader()
    features["duration_secs"] = len(audio) / SAMPLE_RATE

    windowing = es.Windowing(type="blackmanharris62")
    spectrum = es.Spectrum()
    spectral_peaks = es.SpectralPeaks(orderBy="magnitude", sampleRate=SAMPLE_RATE)
    spectral_peaks_freq = es.SpectralPeaks(orderBy="frequency", sampleRate=SAMPLE_RATE)

    # Rhythm
    rhythm_extractor = es.RhythmExtractor2013(method="multifeature")
    bpm, beats, beats_confidence, _, beats_loudness = rhythm_extractor(audio)
    features["bpm"] = float(bpm)
    features["beat_count"] = int(len(beats))
    features["beat_loudness"] = float(np.mean(beats_loudness)) if len(beats_loudness) > 0 else None

    danceability_extractor = es.Danceability()
    danceability, _ = danceability_extractor(audio)
    features["danceability"] = float(danceability)

    onset_extractor = es.OnsetRate()
    _, onset_rate = onset_extractor(audio)
    features["onset_rate"] = float(onset_rate)

    # Tonal
    key_extractor = es.KeyExtractor()
    key, scale, key_strength = key_extractor(audio)
    features["key"] = key
    features["scale"] = scale
    features["key_strength"] = float(key_strength)

    # Tuning frequency (frame-level)
    tuning_freqs = []
    for frame in es.FrameGenerator(audio, frameSize=4096, hopSize=2048):
        windowed_frame = windowing(frame)
        spec = spectrum(windowed_frame)
        freqs, mags = spectral_peaks(spec)
        if len(freqs) > 0:
            tf, _ = es.TuningFrequency()(freqs, mags)
            tuning_freqs.append(tf)
    features["tuning_frequency"] = float(np.mean(tuning_freqs)) if tuning_freqs else None

    # Chords
    hpcp = es.HPCP()
    chords_det = es.ChordsDetection()
    hpcps = []
    for frame in es.FrameGenerator(audio, frameSize=4096, hopSize=2048):
        windowed_frame = windowing(frame)
        spec = spectrum(windowed_frame)
        freqs, mags = spectral_peaks(spec)
        hpcp_frame = hpcp(freqs, mags)
        hpcps.append(hpcp_frame)

    if hpcps:
        hpcp_array = np.array(hpcps).astype(np.float32)
        chords, chord_strengths = chords_det(hpcp_array)
        chords_changes = es.ChordsDescriptors()
        ch_changes_rate, ch_number_rate, _, _, _ = chords_changes(chords, key, scale)
        features["chords_changes_rate"] = float(np.mean(ch_changes_rate))
        features["chords_number_rate"] = float(np.mean(ch_number_rate))
    else:
        features["chords_changes_rate"] = None
        features["chords_number_rate"] = None

    # Loudness / Energy
    loudness_extractor = es.Loudness()
    features["loudness"] = float(loudness_extractor(audio))

    dynamic_extractor = es.DynamicComplexity()
    dynamic_complexity, _ = dynamic_extractor(audio)
    features["dynamic_complexity"] = float(dynamic_complexity)

    energy_extractor = es.Energy()
    features["energy"] = float(energy_extractor(audio))

    # Spectral (frame-level, averaged)
    centroid_algo = es.SpectralCentroidTime(sampleRate=SAMPLE_RATE)
    rolloff_algo = es.RollOff()
    flux_algo = es.Flux()
    complexity_algo = es.SpectralComplexity()
    dissonance_algo = es.Dissonance()
    zcr_algo = es.ZeroCrossingRate()

    centroids, rolloffs, fluxes, complexities, dissonances, zcrs = [], [], [], [], [], []

    for frame in es.FrameGenerator(audio, frameSize=2048, hopSize=1024):
        windowed_frame = windowing(frame)
        spec = spectrum(windowed_frame)
        freqs, mags = spectral_peaks(spec)

        centroids.append(centroid_algo(frame))
        rolloffs.append(rolloff_algo(spec))
        fluxes.append(flux_algo(spec))
        complexities.append(complexity_algo(spec))
        zcrs.append(zcr_algo(frame))

        if len(freqs) > 1:
            freqs_f, mags_f = spectral_peaks_freq(spec)
            if len(freqs_f) > 1:
                dissonances.append(dissonance_algo(freqs_f, mags_f))

    features["spectral_centroid"] = float(np.mean(centroids)) if centroids else None
    features["spectral_rolloff"] = float(np.mean(rolloffs)) if rolloffs else None
    features["spectral_flux"] = float(np.mean(fluxes)) if fluxes else None
    features["spectral_complexity"] = float(np.mean(complexities)) if complexities else None
    features["dissonance"] = float(np.mean(dissonances)) if dissonances else None
    features["zero_crossing_rate"] = float(np.mean(zcrs)) if zcrs else None
    features["silence_rate"] = float(np.sum(np.array(zcrs) == 0) / len(zcrs)) if zcrs else None

    # MFCC
    mfcc_algo = es.MFCC(numberCoefficients=13)
    mfcc_frames = []
    for frame in es.FrameGenerator(audio, frameSize=2048, hopSize=1024):
        windowed_frame = windowing(frame)
        spec = spectrum(windowed_frame)
        _, mfcc_coeffs = mfcc_algo(spec)
        mfcc_frames.append(mfcc_coeffs)

    if mfcc_frames:
        mfcc_means = np.mean(mfcc_frames, axis=0)
        for i in range(1, 13):
            features[f"mfcc_{i}"] = float(mfcc_means[i]) if i < len(mfcc_means) else None
    else:
        for i in range(1, 13):
            features[f"mfcc_{i}"] = None

    # Discogs EffNet genre prediction
    discogs = predict_discogs_genres(audio)
    features["discogs_genres"] = json.dumps(discogs) if discogs is not None else None

    return features


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(json.dumps({"error": "Usage: acoustic_worker.py <file_path>"}))
        sys.exit(1)

    file_path = sys.argv[1]
    try:
        features = extract_features(file_path)
        print(json.dumps({"ok": True, "features": features}))
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
