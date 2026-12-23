"""Local audio decoding (ffmpeg/afconvert) and stdlib PCM DSP analysis.

Extracted from song_features.py; import from song_features for the
public facade.
"""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import tempfile
import wave
from datetime import date
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .features_store import (
    LATE_PEAK_MIN_FRACTION,
    LATE_PEAK_MIN_PEAK,
    LATE_PEAK_MIN_TIME_S,
    PROFILE_INTRO_S,
    PROFILE_MEAN_WEIGHT,
    PROFILE_OUTRO_S,
    PROFILE_PEAK_WEIGHT,
    PROFILE_WINDOW_S,
    SLOW_START_MAX_INTRO,
    SLOW_START_MIN_DURATION_S,
    SLOW_START_MIN_GAP,
    SLOW_START_MIN_PEAK,
    SLOW_START_MIN_PEAK_TIME_S,
    SOURCES,
    SourceFeature,
    _clamp,
    _num,
)

# ---------------------------------------------------------------------------
# Preview / local-file DSP (stdlib only, no numpy, no Essentia)
# ---------------------------------------------------------------------------


def analyze_pcm(
    samples: Sequence[float], sample_rate: int, include_tempo: bool = True
) -> dict:
    """Measured features from mono float samples in [-1, 1].

    Loudness, crest, dynamic range, brightness (zero-crossing rate),
    onset density and a tempo estimate from onset-envelope
    autocorrelation. This is signal measurement, not a mood model:
    there is no valence/arousal here and none is claimed.
    include_tempo=False skips the autocorrelation (profile segments
    do not need a tempo each).
    """
    n = len(samples)
    if n == 0 or sample_rate <= 0:
        return {}
    duration = n / sample_rate
    mean_sq = sum(s * s for s in samples) / n
    rms = math.sqrt(mean_sq)
    peak = max(abs(s) for s in samples)
    rms_dbfs = 20 * math.log10(rms) if rms > 0 else -90.0
    crest_db = 20 * math.log10(peak / rms) if rms > 0 and peak > 0 else 0.0

    frame, hop = 1024, 512
    frame_rms: list[float] = []
    zcrs: list[float] = []
    start = 0
    while start + frame <= n:
        chunk = samples[start : start + frame]
        frame_rms.append(math.sqrt(sum(s * s for s in chunk) / frame))
        crossings = sum(
            1 for a, b in zip(chunk, chunk[1:]) if (a < 0) != (b < 0)
        )
        zcrs.append(crossings / frame)
        start += hop
    if not frame_rms:
        frame_rms = [rms]
        zcrs = [0.0]

    def percentile(values: Sequence[float], pct: float) -> float:
        ordered = sorted(values)
        idx = min(len(ordered) - 1, max(0, int(pct / 100 * len(ordered))))
        return ordered[idx]

    # Onset envelope: positive jumps in log frame energy.
    envelope = []
    for prev, cur in zip(frame_rms, frame_rms[1:]):
        envelope.append(max(0.0, math.log(cur + 1e-6) - math.log(prev + 1e-6)))
    onset_density = 0.0
    tempo_bpm = None
    tempo_confidence = 0.0
    if len(envelope) > 8:
        mean = sum(envelope) / len(envelope)
        var = sum((e - mean) ** 2 for e in envelope) / len(envelope)
        threshold = mean + math.sqrt(var)
        peaks = sum(
            1
            for i in range(1, len(envelope) - 1)
            if envelope[i] > threshold
            and envelope[i] >= envelope[i - 1]
            and envelope[i] >= envelope[i + 1]
        )
        onset_density = peaks / duration if duration else 0.0
    if include_tempo and len(envelope) > 8:
        mean = sum(envelope) / len(envelope)
        # Tempo: autocorrelate the mean-removed envelope over lags
        # for 50..200 BPM. Confidence is peak height over lag-0.
        centered = [e - mean for e in envelope]
        hop_sec = hop / sample_rate
        min_lag = max(1, int(60 / 200 / hop_sec))
        max_lag = min(len(centered) - 1, int(60 / 50 / hop_sec))
        lag0 = sum(e * e for e in centered)
        best_lag, best_val = None, 0.0
        for lag in range(min_lag, max_lag + 1):
            val = sum(
                centered[i] * centered[i + lag]
                for i in range(len(centered) - lag)
            )
            if val > best_val:
                best_lag, best_val = lag, val
        if best_lag and lag0 > 0:
            tempo_bpm = 60.0 / (best_lag * hop_sec)
            # Onset autocorrelation has octave ambiguity: the live
            # sample read PRIDE. at 69.8 (ReccoBeats 138.8) and
            # tv off at 198.8 (ReccoBeats 100). Fold into 70..180,
            # the range this library lives in; a genuine sub-70
            # ballad will read double, which is why preview tempo
            # is only a fallback behind the ReccoBeats tempo.
            while tempo_bpm > 180:
                tempo_bpm /= 2
            while tempo_bpm < 70:
                tempo_bpm *= 2
            tempo_confidence = max(0.0, min(1.0, best_val / lag0))

    p10 = percentile(frame_rms, 10)
    p90 = percentile(frame_rms, 90)
    return {
        "duration_s": round(duration, 2),
        "rms_dbfs": round(rms_dbfs, 2),
        "peak_dbfs": round(20 * math.log10(peak), 2) if peak > 0 else -90.0,
        "crest_db": round(crest_db, 2),
        "dynamic_range_db": round(
            20 * math.log10(p90 / p10), 2
        ) if p10 > 0 and p90 > 0 else 0.0,
        "zcr_median": round(percentile(zcrs, 50), 4),
        "onset_density": round(onset_density, 3),
        "tempo_bpm": round(tempo_bpm, 1) if tempo_bpm else None,
        "tempo_confidence": round(tempo_confidence, 3),
    }


def preview_energy_from_metrics(metrics: Mapping) -> float:
    """Calibrated 0..100 energy from measured preview metrics.

    Loudness dominates (it ordered the 2026-12-22 sample cleanly:
    White Ferrari -20 dBFS to SIRENS -8 dBFS); onset density and
    brightness adjust. A 30s preview is usually a loud section, so
    this source carries low confidence and a lower fusion weight
    instead of pretending to be a whole-song measurement.
    """
    rms_dbfs = _num(metrics.get("rms_dbfs")) or -90.0
    loud = _clamp((rms_dbfs + 22) / 16 * 90 + 5)
    onset = _num(metrics.get("onset_density")) or 0.0
    onset_score = _clamp(20 + (onset - 0.5) / 2.5 * 70)
    zcr = _num(metrics.get("zcr_median")) or 0.0
    bright = _clamp(25 + (zcr - 0.02) / 0.10 * 60)
    return _clamp(0.70 * loud + 0.15 * onset_score + 0.15 * bright)


def profile_scalar_energy(mean_energy: float, peak_energy: float) -> float:
    """The full-file scalar Flow fuses: 65% mean + 35% peak.

    Mean alone would let a 90s slow intro drag a late-peak song to
    its average; peak alone would call a mostly-quiet song with one
    loud moment high-energy. The blend keeps both facts in the
    scalar, and the profile flags/numbers travel with it.
    """
    return _clamp(
        PROFILE_MEAN_WEIGHT * mean_energy
        + PROFILE_PEAK_WEIGHT * peak_energy
    )


def energy_profile(
    samples: Sequence[float], sample_rate: int, kind: str
) -> dict:
    """Per-segment energy profile from decoded mono samples.

    kind="full" (a whole local file): segments with timestamps,
    intro/outro/mean/peak energy, time-to-peak (start of the peak
    segment, earliest on ties), slow_start/late_peak flags under the
    documented thresholds, and the mean/peak scalar.
    kind="snippet" (a 30s Apple preview): segments, mean and peak
    INSIDE the snippet only, peak_offset_s relative to the snippet,
    flags_assessed=False, and no intro/outro/time-to-peak keys at
    all, because where the snippet sits in the song is unknown.
    Segment energy uses the same loudness/onset/brightness
    calibration as the whole-audio preview energy.
    """
    if kind not in ("full", "snippet"):
        raise ValueError(f"unknown profile kind: {kind}")
    n = len(samples)
    if n == 0 or sample_rate <= 0:
        return {}
    duration = n / sample_rate
    window = max(1, int(PROFILE_WINDOW_S * sample_rate))
    segments = []
    for start in range(0, n, window):
        chunk = samples[start : start + window]
        metrics = analyze_pcm(chunk, sample_rate, include_tempo=False)
        segments.append({
            "start_s": round(start / sample_rate, 2),
            "end_s": round((start + len(chunk)) / sample_rate, 2),
            "energy": round(preview_energy_from_metrics(metrics), 2),
            "rms_dbfs": metrics.get("rms_dbfs"),
            "onset_density": metrics.get("onset_density"),
            "zcr_median": metrics.get("zcr_median"),
        })

    def weighted_mean(lo: float, hi: float) -> float:
        total = weight = 0.0
        for seg in segments:
            overlap = min(seg["end_s"], hi) - max(seg["start_s"], lo)
            if overlap > 0:
                total += seg["energy"] * overlap
                weight += overlap
        return total / weight if weight else 0.0

    mean_energy = weighted_mean(0.0, duration)
    peak_seg = max(segments, key=lambda s: s["energy"])
    profile: dict = {
        "kind": kind,
        "window_s": PROFILE_WINDOW_S,
        "duration_s": round(duration, 2),
        "segments": segments,
        "mean_energy": round(mean_energy, 2),
        "peak_energy": round(peak_seg["energy"], 2),
        "flags_assessed": kind == "full",
    }
    if kind == "snippet":
        profile["peak_offset_s"] = peak_seg["start_s"]
        return profile
    intro = weighted_mean(0.0, min(PROFILE_INTRO_S, duration))
    outro = weighted_mean(max(0.0, duration - PROFILE_OUTRO_S), duration)
    time_to_peak = peak_seg["start_s"]
    profile.update({
        "intro_energy": round(intro, 2),
        "outro_energy": round(outro, 2),
        "time_to_peak_s": time_to_peak,
        "scalar_energy": round(
            profile_scalar_energy(mean_energy, peak_seg["energy"]), 2),
        "slow_start": bool(
            duration >= SLOW_START_MIN_DURATION_S
            and intro <= SLOW_START_MAX_INTRO
            and peak_seg["energy"] >= SLOW_START_MIN_PEAK
            and peak_seg["energy"] - intro >= SLOW_START_MIN_GAP
            and time_to_peak >= SLOW_START_MIN_PEAK_TIME_S
        ),
        "late_peak": bool(
            peak_seg["energy"] >= LATE_PEAK_MIN_PEAK
            and time_to_peak >= LATE_PEAK_MIN_TIME_S
            and duration > 0
            and time_to_peak / duration >= LATE_PEAK_MIN_FRACTION
        ),
    })
    return profile


def _pcm16_to_floats(raw: bytes) -> list[float]:
    count = len(raw) // 2
    if count == 0:
        return []
    return [v / 32768.0 for v in struct.unpack(f"<{count}h", raw[: count * 2])]


# (argv) -> (returncode, stdout bytes). Never raises.
DecodeRunner = Callable[[Sequence[str]], "tuple[int, bytes]"]


def default_decode_runner(argv: Sequence[str]) -> tuple[int, bytes]:
    try:
        proc = subprocess.run(list(argv), capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return 127, b""
    return proc.returncode, proc.stdout


def decode_audio(
    path: str | Path,
    sample_rate: int = 22050,
    runner: DecodeRunner | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> tuple[list[float], int] | None:
    """Decode an audio file to mono float PCM, or None.

    ffmpeg first (raw s16le on stdout), then macOS afconvert to a
    temp WAV read with the stdlib wave module. Protected Apple
    Music downloads that neither tool can decode return None; the
    caller keeps whatever other sources it has. The afconvert path
    is untested on a real Mac (written on Linux).
    """
    run = runner or default_decode_runner
    if which("ffmpeg"):
        rc, raw = run([
            "ffmpeg", "-v", "error", "-i", str(path),
            "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-",
        ])
        if rc == 0 and raw:
            return _pcm16_to_floats(raw), sample_rate
    if which("afconvert"):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = str(Path(tmp) / "decoded.wav")
            rc, _ = run([
                "afconvert", "-f", "WAVE", "-d", f"LEI16@{sample_rate}",
                "-c", "1", str(path), wav_path,
            ])
            if rc == 0:
                try:
                    with wave.open(wav_path, "rb") as handle:
                        rate = handle.getframerate()
                        frames = handle.readframes(handle.getnframes())
                    if frames:
                        return _pcm16_to_floats(frames), rate
                except (OSError, wave.Error):
                    return None
    return None


def analyze_audio_file(
    path: str | Path,
    source: str = "local_file",
    provenance: Mapping[str, object] | None = None,
    runner: DecodeRunner | None = None,
    which: Callable[[str], str | None] = shutil.which,
    today: str | None = None,
) -> SourceFeature | None:
    """Measure one audio file (preview download or full local file).

    Both get an energy profile in raw. A full local file's scalar is
    the profile mean/peak blend; a preview's scalar stays the
    whole-snippet calibration (already loud-section biased, so no
    extra peak weighting) and its profile is snippet-labeled.
    """
    if source not in ("local_file", "apple_preview"):
        raise ValueError(f"not an analyzable source: {source}")
    decoded = decode_audio(path, runner=runner, which=which)
    if decoded is None:
        return None
    samples, rate = decoded
    metrics = analyze_pcm(samples, rate)
    if not metrics:
        return None
    kind = "full" if source == "local_file" else "snippet"
    profile = energy_profile(samples, rate, kind)
    if profile:
        metrics = {**metrics, "profile": profile}
    if source == "local_file" and profile:
        energy = float(profile["scalar_energy"])
    else:
        energy = preview_energy_from_metrics(metrics)
    return SourceFeature(
        source=source,
        energy=energy,
        confidence=SOURCES[source][1],
        fetched_at=today or date.today().isoformat(),
        provenance=dict(provenance or {}),
        raw=metrics,
    )
