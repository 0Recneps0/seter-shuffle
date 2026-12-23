"""Measured per-song audio features, fused with confidence.

Spencer's 2026-12-22 direction: the AI tagger guesses energy from
title/artist/genre text because it never hears the song and has no
measured numbers. He delegated the source pick ("pick the best two,
or use all three and average it"). The chosen architecture is NOT a
naive average:

1. RECCOBEATS lookup through existing Spotify matches. Key-free,
   Spotify-style panel (energy, valence, danceability, tempo,
   loudness, acousticness, instrumentalness, speechiness, liveness,
   key, mode). Live sample 2026-12-22: batch
   GET /v1/audio-features?ids=<spotify ids> returned 27/30 sampled
   library songs; the 3 misses return an empty content list, not an
   error. Calm sample mean energy 0.43, intense 0.64, with honest
   outliers (EVIL J0RDAN 0.36) that the second source exists to
   catch. Values are ReccoBeats estimates, not Spotify originals.
2. LOCAL ANALYSIS of Apple 30-second previews (iTunes Search API,
   key-free, about 20 calls/min, strict title/artist/duration
   match). Decoded with ffmpeg when present, else macOS afconvert,
   then measured with stdlib DSP: RMS loudness, crest, dynamic
   range, zero-crossing brightness, onset density, tempo by onset
   autocorrelation. Live sample 2026-12-22: 7/9 strict matches with
   previews (EVIL J0RDAN and On Sight correctly refused rather than
   matched to a wrong version); RMS ordered White Ferrari -20.0 dBFS
   up to SIRENS -8.0 dBFS. There is no Essentia/librosa/arousal-
   valence model in the core and none is faked: valence comes from
   ReccoBeats only, and the preview energy is a documented
   calibration of measured loudness/onset/brightness.
3. FULL FILES on Spencer's Mac use the same analyzer as previews.
   A decodable full file REPLACES the preview result in fusion at
   higher weight; it is not a third independent vote, because it is
   the same measurement of more audio.

ENERGY PROFILE (2026-12-22, Spencer's EVIL J0RDAN case: slow for
about 1:30, then high energy, ReccoBeats scalar 36, preview could
not strict-match). A single scalar hides slow-start/late-peak
songs, so local analysis also splits the decoded audio into 10s
windows and stores per-segment energies with timestamps. Only a
full file proves intro/outro/time-to-peak and earns slow_start /
late_peak flags. A 30s preview gets a labeled SNIPPET profile
(mean/peak inside the snippet, position in the song unknown) and
never claims intro energy. ReccoBeats stays scalar-only. The
full-file scalar Flow fuses is 65% duration-weighted mean segment
energy + 35% peak segment energy, so a slow intro cannot drag a
late-peak song down to its mean without the flag and the
intro/peak numbers showing in the prompt and data-quality.

Fusion rules:
- Every source is normalized to energy 0..100 and stored raw with
  provenance, fetched date and confidence. Per-source values are
  never thrown away.
- Fused energy is confidence-weighted (source base weight times
  confidence), never a plain average.
- Sources disagreeing by more than DISAGREE_GAP points are flagged
  and fused confidence is cut; the flag reaches the AI prompt and
  the data-quality report instead of being averaged into silence.
- Only measured sources can be stored. An AI/heuristic guess is
  refused as a source, and a lower-confidence re-fetch does not
  overwrite a higher-confidence stored measurement without force.

Fetching is explicit only (`fetch-features`, the fetch-overviews
pattern): a normal Flow run reads the on-disk cache and never
touches the network. Everything is fail-soft: a failed fetch leaves
the song with whatever it already had, which may be nothing, and
tagging then works exactly as before.

DEEZER PANEL SOURCE (adapted from Claude's 2026-12-23 patch,
reviewed before integration). Claude's parallel measured.py
blended Deezer bpm/gain into Flow energy with the gain sign
INVERTED: in the live sample gain correlates r=+0.83 with
ReccoBeats loudness (more negative = quieter, same direction as
loudness), while his measured energy correlated r=-0.41 with
ReccoBeats energy (White Ferrari read 81.6 against ReccoBeats
10). So Deezer here is PANEL-ONLY: strict-matched bpm and gain
are stored raw, shown in the prompt panel and data-quality, and
carry zero fusion weight and no energy vote, ever. Gain is shown
as deezer_gain_db, an integrated-loudness figure in the same
direction as ReccoBeats loudness (more negative = quieter); it
is not negated and not turned into energy. Deezer's
unauthenticated API is expected to end in January 2027, so
`fetch-features --source deezer` (explicit only, never part of
--source both) is a one-time backfill: cached data keeps
working after the API ends. A bulk run needs Spencer's approval
and should be chunked with --limit.

Standard library only. HTTP and subprocess decoding go through
injectable callables so tests never touch the network or a Mac.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .tracks import Track

CACHE_FORMAT = 1
DISAGREE_GAP = 25.0

# Energy-profile shape. Segments are non-overlapping windows; intro
# is the duration-weighted mean of the first PROFILE_INTRO_S seconds
# and outro the last PROFILE_OUTRO_S (full files only). Thresholds:
# slow_start needs a song at least 60s, an intro at or under 45, a
# peak at or over 65, a peak-minus-intro gap of at least 25, and the
# peak segment starting at or after 45s. late_peak needs a peak at
# or over 65 whose segment starts at or after 60s and at or after
# one third of the song. The full-file scalar is mean/peak weighted
# so the peak always counts, but a mostly-quiet song with one loud
# moment does not become a high-energy song.
PROFILE_WINDOW_S = 10.0
PROFILE_INTRO_S = 30.0
PROFILE_OUTRO_S = 30.0
PROFILE_MEAN_WEIGHT = 0.65
PROFILE_PEAK_WEIGHT = 0.35
SLOW_START_MIN_DURATION_S = 60.0
SLOW_START_MAX_INTRO = 45.0
SLOW_START_MIN_PEAK = 65.0
SLOW_START_MIN_GAP = 25.0
SLOW_START_MIN_PEAK_TIME_S = 45.0
LATE_PEAK_MIN_PEAK = 65.0
LATE_PEAK_MIN_TIME_S = 60.0
LATE_PEAK_MIN_FRACTION = 1.0 / 3.0

# source -> (base fusion weight, default confidence)
SOURCES = {
    "reccobeats": (1.0, 0.80),
    "apple_preview": (0.7, 0.55),
    "local_file": (1.0, 0.85),
    # Panel-only: base fusion weight 0.0, no energy vote (see the
    # module docstring for the inverted-gain-sign review). The
    # default confidence is the duration-verified match confidence.
    "deezer": (0.0, 0.70),
}

# Sources that may vote on fused energy. Deezer is deliberately
# absent; fuse_sources enforces this even if a cache entry carries
# a stored deezer "energy" value.
VOTING_SOURCES = frozenset({"reccobeats", "apple_preview", "local_file"})
PANEL_ONLY_SOURCES = frozenset({"deezer"})

RECCOBEATS_BASE = os.environ.get(
    "SETER_FEATURES_RECCOBEATS_BASE", "https://api.reccobeats.com"
)
ITUNES_BASE = os.environ.get(
    "SETER_FEATURES_ITUNES_BASE", "https://itunes.apple.com"
)
DEEZER_BASE = os.environ.get(
    "SETER_FEATURES_DEEZER_BASE", "https://api.deezer.com"
)
_DEEZER_DELAY = 0.2  # seconds between requests; Deezer allows about 10/s
_DEEZER_MISS_RETRY_DAYS = 90
_DEEZER_UNVERIFIED_CONFIDENCE = 0.45
_USER_AGENT = "SeTeRShuffle/3.5 (experimental; local Apple Music helper)"
_RECCO_BATCH = 40
_RECCO_DELAY = 0.5
_ITUNES_DELAY = 3.1  # Apple asks for about 20 calls/minute

# (url, headers) -> (status, body text); raises on network failure.
HttpGet = Callable[[str, Mapping[str, str]], "tuple[int, str]"]
# (url, headers) -> (status, body bytes); raises on network failure.
HttpGetBytes = Callable[[str, Mapping[str, str]], "tuple[int, bytes]"]


_MAX_TEXT_BYTES = 5_000_000
_MAX_AUDIO_BYTES = 15_000_000


def default_http_get(url: str, headers: Mapping[str, str]) -> tuple[int, str]:
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=25) as resp:
            body = resp.read(_MAX_TEXT_BYTES + 1)
            if len(body) > _MAX_TEXT_BYTES:
                raise ValueError("response too large")
            return resp.status, body.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(_MAX_TEXT_BYTES).decode(
            "utf-8", errors="replace")


def default_http_get_bytes(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            body = resp.read(_MAX_AUDIO_BYTES + 1)
            if len(body) > _MAX_AUDIO_BYTES:
                raise ValueError("preview too large")
            return resp.status, body
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(_MAX_AUDIO_BYTES)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _num(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _num_in_range(value: object, lo: float, hi: float) -> float | None:
    """A numeric field inside [lo, hi], else None. Strings are not
    numbers here (a string bpm is malformed data, not a tempo),
    bools are not numbers, and 0 is Deezer's "not measured"."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    if not math.isfinite(number) or number == 0 or not lo <= number <= hi:
        return None
    return number


# ---------------------------------------------------------------------------
# Data model + fusion (pure)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceFeature:
    """One measured source's view of one song. Raw is kept verbatim."""

    source: str
    energy: float | None  # normalized 0..100; None for panel-only
    confidence: float  # 0..1
    fetched_at: str  # ISO date
    provenance: Mapping[str, object] = field(default_factory=dict)
    raw: Mapping[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "energy": (
                round(self.energy, 2) if self.energy is not None else None
            ),
            "confidence": round(self.confidence, 3),
            "fetched_at": self.fetched_at,
            "provenance": dict(self.provenance),
            "raw": dict(self.raw),
        }

    @classmethod
    def from_dict(cls, source: str, data: Mapping) -> "SourceFeature | None":
        confidence = _num(data.get("confidence"))
        if confidence is None or source not in SOURCES:
            return None
        raw = data.get("raw") if isinstance(data.get("raw"), Mapping) else {}
        if source in PANEL_ONLY_SOURCES:
            # Panel-only honesty is enforced on load, not trusted
            # from the cache: a stored deezer energy is discarded,
            # and a deezer record with neither bpm nor gain is a
            # miss wearing a hit's clothes, so it reads as absent.
            if (
                _num_in_range(raw.get("bpm"), 40, 250) is None
                and _num_in_range(raw.get("gain"), -40, 20) is None
            ):
                return None
            energy = None
        else:
            parsed = _num(data.get("energy"))
            if parsed is None:
                return None
            energy = _clamp(parsed)
        return cls(
            source=source,
            energy=energy,
            confidence=max(0.0, min(1.0, confidence)),
            fetched_at=str(data.get("fetched_at") or ""),
            provenance=(
                data.get("provenance")
                if isinstance(data.get("provenance"), Mapping) else {}
            ),
            raw=raw,
        )


def _clean_profile(source: str, raw: object) -> dict | None:
    """A validated energy profile from a source's raw dict, or None.

    Honesty is enforced here, not trusted from the cache: a preview
    profile is snippet-only whatever the stored dict claims (intro,
    outro, time-to-peak and flags are stripped), and a full profile
    is only accepted from local_file.
    """
    if not isinstance(raw, Mapping):
        return None
    kind = raw.get("kind")
    if source == "local_file" and kind != "full":
        return None
    if source == "apple_preview" and kind != "snippet":
        return None
    if source not in ("local_file", "apple_preview"):
        return None
    segments = []
    for seg in raw.get("segments") or []:
        if not isinstance(seg, Mapping):
            continue
        start, end, energy = (
            _num(seg.get("start_s")), _num(seg.get("end_s")),
            _num(seg.get("energy")),
        )
        if start is None or end is None or energy is None or end <= start:
            continue
        segments.append({
            "start_s": round(start, 2), "end_s": round(end, 2),
            "energy": round(_clamp(energy), 2),
        })
    if not segments:
        return None
    out: dict = {
        "kind": kind,
        "window_s": _num(raw.get("window_s")) or PROFILE_WINDOW_S,
        "duration_s": _num(raw.get("duration_s")) or segments[-1]["end_s"],
        "segments": segments,
        "mean_energy": _num(raw.get("mean_energy")),
        "peak_energy": _num(raw.get("peak_energy")),
        "flags_assessed": kind == "full",
    }
    if out["mean_energy"] is None or out["peak_energy"] is None:
        return None
    if kind == "snippet":
        offset = _num(raw.get("peak_offset_s"))
        out["peak_offset_s"] = offset if offset is not None else 0.0
        return out
    for key in ("intro_energy", "outro_energy", "time_to_peak_s",
                "scalar_energy"):
        value = _num(raw.get(key))
        if value is None:
            return None
        out[key] = value
    out["slow_start"] = bool(raw.get("slow_start"))
    out["late_peak"] = bool(raw.get("late_peak"))
    return out


def _fmt_time(seconds: float) -> str:
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"


@dataclass(frozen=True)
class FusedFeatures:
    """Confidence-weighted fusion of the measured sources for a song."""

    energy: float | None  # 0..100; None when only panel data exists
    confidence: float  # 0..1; 0 when no source voted on energy
    sources: tuple[SourceFeature, ...]  # sources that voted
    disagreement: bool
    max_gap: float
    panel: Mapping[str, float]  # valence/danceability/tempo/... when known
    profile: Mapping[str, object] | None = None  # full or snippet, cleaned
    panel_sources: tuple[SourceFeature, ...] = ()  # panel-only (deezer)
    panel_flags: tuple[str, ...] = ()  # tempo/loudness divergence notes
    tempo_source: str | None = None  # which source panel["tempo"] came from

    def panel_line(self) -> str:
        """The one line the AI tagger prompt carries for this song."""
        if self.energy is not None:
            votes = " + ".join(
                f"{s.source} {s.energy:.0f}"
                for s in self.sources if s.energy is not None
            )
            parts = [
                f"measured energy {self.energy:.0f} "
                f"(confidence {self.confidence:.2f}; {votes}"
                + ("; SOURCES DISAGREE" if self.disagreement else "")
                + ")"
            ]
        else:
            # Panel data with no energy vote: say so in the line
            # itself, so the tagger cannot read tempo/gain as an
            # energy measurement. This self-describing line is why
            # PROMPT_VERSION does not bump for Deezer; the feature
            # hash retags only songs whose panel actually changed.
            parts = ["no measured energy (panel data only, no energy vote)"]
        for key, label, scale in (
            ("valence", "valence", 100),
            ("danceability", "danceability", 100),
            ("acousticness", "acousticness", 100),
            ("tempo", "tempo bpm", 1),
            ("loudness", "loudness db", 1),
        ):
            if key not in self.panel:
                continue
            if key == "tempo" and self.tempo_source == "deezer":
                continue  # the deezer tempo line below carries it
            parts.append(f"{label} {self.panel[key] * scale:.0f}")
        if "deezer_tempo_bpm" in self.panel:
            parts.append(
                f"deezer tempo bpm {self.panel['deezer_tempo_bpm']:.0f}"
            )
        if "deezer_gain_db" in self.panel:
            parts.append(
                f"deezer_gain_db {self.panel['deezer_gain_db']:.1f} "
                "(integrated loudness, more negative = quieter)"
            )
        for flag in self.panel_flags:
            parts.append(flag)
        if ("key" in self.panel and "mode" in self.panel
                and 0 <= self.panel["key"] <= 11):
            mode = "major" if self.panel["mode"] >= 0.5 else "minor"
            parts.append(f"key {int(self.panel['key'])} {mode}")
        if self.profile is not None:
            p = self.profile
            if p.get("kind") == "full":
                flags = []
                if p.get("slow_start"):
                    flags.append("slow-start")
                if p.get("late_peak"):
                    flags.append("late-peak")
                parts.append(
                    f"profile intro {float(p['intro_energy']):.0f}, "
                    f"peak {float(p['peak_energy']):.0f} at "
                    f"{_fmt_time(float(p['time_to_peak_s']))}, "
                    f"outro {float(p['outro_energy']):.0f}"
                    + (", " + ", ".join(flags) if flags else "")
                )
            else:
                parts.append(
                    f"snippet profile mean {float(p['mean_energy']):.0f}, "
                    f"peak {float(p['peak_energy']):.0f} inside preview "
                    "(position in song unknown, not intro)"
                )
        return ", ".join(parts)

    def feature_hash(self) -> str:
        """Short hash of the fused result; part of the tag signature,
        so a song retags when its measured features arrive or change."""
        raw = json.dumps(
            {
                "energy": (
                    round(self.energy, 1) if self.energy is not None else None
                ),
                "confidence": round(self.confidence, 2),
                "sources": {
                    s.source: round(s.energy, 1)
                    for s in self.sources if s.energy is not None
                },
                "panel_sources": {
                    s.source: {
                        "confidence": round(s.confidence, 3),
                        "bpm": _num_in_range(s.raw.get("bpm"), 40, 250),
                        "gain": _num_in_range(s.raw.get("gain"), -40, 20),
                    }
                    for s in self.panel_sources
                },
                "panel": {k: round(v, 3) for k, v in sorted(self.panel.items())},
                "panel_flags": list(self.panel_flags),
                "tempo_source": self.tempo_source,
                "profile": dict(self.profile) if self.profile else None,
            },
            sort_keys=True,
        )
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _tempo_disagreement(
    deezer_bpm: float, reference_bpm: float, reference_label: str
) -> str | None:
    """Flag text when Deezer tempo disagrees with the reference
    tempo by more than 3%, or None. A clean 2:1 / 1:2 ratio (within
    3% of exact double/half) is labeled an octave disagreement,
    the usual half/double-time reading, not a different song."""
    if reference_bpm <= 0:
        return None
    ratio = deezer_bpm / reference_bpm
    if abs(ratio - 1.0) <= 0.03:
        return None
    octave = ""
    if abs(ratio - 2.0) / 2.0 <= 0.03 or abs(ratio - 0.5) / 0.5 <= 0.03:
        octave = " (octave)"
    return (
        f"TEMPO DISAGREE deezer {deezer_bpm:.0f} vs "
        f"{reference_label} {reference_bpm:.0f} bpm{octave}"
    )


def fuse_sources(sources: Sequence[SourceFeature]) -> FusedFeatures | None:
    """Fuse measured sources. None when nothing measured exists.

    A local_file result replaces apple_preview (same analyzer, more
    audio); the preview stays in the cache for provenance but does
    not vote. Weights are base weight times confidence.

    Deezer is panel-only: it never votes, never changes fused
    energy/confidence/disagreement, and a Deezer-only song fuses to
    energy None with its tempo/gain in the panel (no division by a
    zero total weight, and no invented energy). Panel tempo
    precedence is ReccoBeats, then Deezer bpm, then the local
    preview/file tempo estimate.
    """
    by_source = {s.source: s for s in sources if s.source in SOURCES}
    if "local_file" in by_source:
        by_source.pop("apple_preview", None)
    voting = [
        s for s in by_source.values()
        if s.source in VOTING_SOURCES and s.energy is not None
    ]
    panel_only = [
        s for s in by_source.values() if s.source in PANEL_ONLY_SOURCES
    ]
    if not voting and not panel_only:
        return None
    if voting:
        weights = {
            s.source: SOURCES[s.source][0] * max(0.05, s.confidence)
            for s in voting
        }
        total_weight = sum(weights.values())
        energy: float | None = _clamp(
            sum(float(s.energy) * weights[s.source] for s in voting)
            / total_weight
        )
        confidence = (
            sum(s.confidence * weights[s.source] for s in voting)
            / total_weight
        )
        energies = [float(s.energy) for s in voting]
        max_gap = max(energies) - min(energies) if len(energies) > 1 else 0.0
        disagreement = max_gap > DISAGREE_GAP
        if len(voting) > 1 and not disagreement:
            # Corroboration never lowers confidence below the best source.
            confidence = min(
                0.95, max(confidence, max(s.confidence for s in voting)) + 0.03
            )
        if disagreement:
            confidence *= 0.75
        confidence = max(0.0, min(1.0, confidence))
    else:
        energy, confidence, max_gap, disagreement = None, 0.0, 0.0, False
    panel: dict[str, float] = {}
    flags: list[str] = []
    recco = by_source.get("reccobeats")
    if recco is not None:
        for key in (
            "valence", "danceability", "acousticness", "instrumentalness",
            "speechiness", "liveness", "tempo", "loudness", "key", "mode",
        ):
            value = _num(recco.raw.get(key))
            if value is not None:
                panel[key] = value
    # Profile: the full-file profile when present, else the labeled
    # snippet profile. A replaced preview's snippet is not surfaced
    # once a local file exists, even if that file predates profiles.
    profile = None
    if "local_file" in by_source:
        profile = _clean_profile(
            "local_file", by_source["local_file"].raw.get("profile"))
    elif "apple_preview" in by_source:
        profile = _clean_profile(
            "apple_preview", by_source["apple_preview"].raw.get("profile"))
    local = by_source.get("local_file") or by_source.get("apple_preview")
    local_tempo = (
        _num_in_range(local.raw.get("tempo_bpm"), 20, 300)
        if local is not None else None
    )
    deezer = by_source.get("deezer")
    deezer_bpm = (
        _num_in_range(deezer.raw.get("bpm"), 40, 250)
        if deezer is not None else None
    )
    deezer_gain = (
        _num_in_range(deezer.raw.get("gain"), -40, 20)
        if deezer is not None else None
    )
    if deezer is not None and deezer_bpm is None and deezer_gain is None:
        # A deezer record with neither number is a miss, not panel
        # data; it must not make the song read as covered.
        panel_only = [s for s in panel_only if s.source != "deezer"]
        deezer = None
        if not voting:
            return None
    if deezer_bpm is not None:
        panel["deezer_tempo_bpm"] = deezer_bpm
    if deezer_gain is not None:
        panel["deezer_gain_db"] = deezer_gain
    # Tempo precedence: ReccoBeats > Deezer > preview/local estimate.
    tempo_source = None
    if "tempo" in panel:
        tempo_source = "reccobeats"
    elif deezer_bpm is not None:
        panel["tempo"] = deezer_bpm
        tempo_source = "deezer"
    elif local_tempo:
        panel["tempo"] = local_tempo
        tempo_source = local.source if local is not None else None
    if deezer_bpm is not None:
        reference = None
        reference_label = ""
        if recco is not None and _num(recco.raw.get("tempo")):
            reference = float(_num(recco.raw.get("tempo")))  # type: ignore[arg-type]
            reference_label = "reccobeats"
        elif local_tempo:
            reference = local_tempo
            reference_label = local.source if local is not None else "preview"
        if reference is not None:
            flag = _tempo_disagreement(deezer_bpm, reference, reference_label)
            if flag is not None:
                flags.append(flag)
    if deezer_gain is not None and recco is not None:
        recco_loudness = _num(recco.raw.get("loudness"))
        # Comparable only because gain runs the same direction as
        # ReccoBeats loudness (more negative = quieter); a gap over
        # 4 dB means one of the two matched a different master.
        if recco_loudness is not None and abs(deezer_gain - recco_loudness) > 4.0:
            flags.append(
                f"LOUDNESS DIVERGE deezer_gain_db {deezer_gain:.1f} vs "
                f"reccobeats loudness {recco_loudness:.1f} db"
            )
    if deezer is not None and deezer.provenance.get("duration_verified") is False:
        flags.append("deezer match duration-unverified")
    if local is not None and "loudness" not in panel:
        loud = _num(local.raw.get("rms_dbfs"))
        if loud is not None:
            panel["loudness"] = loud
    return FusedFeatures(
        energy=energy,
        confidence=confidence,
        sources=tuple(sorted(voting, key=lambda s: s.source)),
        disagreement=disagreement,
        max_gap=max_gap,
        panel=panel,
        profile=profile,
        panel_sources=tuple(sorted(panel_only, key=lambda s: s.source)),
        panel_flags=tuple(flags),
        tempo_source=tempo_source,
    )


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


class FeatureStore:
    """JSON cache of per-source measured features, keyed by persistent ID.

    Same atomic-save + quarantine pattern as ai_tags.TagCache. A
    missing or unreadable file is an empty store, never an error:
    Flow must not fail because feature data is absent.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.entries: dict[str, dict] = {}
        self.load()

    def load(self) -> None:
        self.entries = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self._quarantine()
            return
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, dict) or raw.get("format") != CACHE_FORMAT:
            self._quarantine()
            return
        for pid, entry in entries.items():
            if isinstance(entry, dict) and (
                isinstance(entry.get("sources"), dict)
                or isinstance(entry.get("misses"), dict)
            ):
                self.entries[str(pid)] = entry

    def _quarantine(self) -> None:
        try:
            self.path.replace(self.path.with_name(self.path.name + ".bad"))
        except OSError:
            pass

    def sources_for(self, track: Track) -> list[SourceFeature]:
        entry = self.entries.get(track.persistent_id) or {}
        stored = entry.get("sources")
        out = []
        for source, data in (stored if isinstance(stored, dict) else {}).items():
            if isinstance(data, dict):
                parsed = SourceFeature.from_dict(source, data)
                if parsed is not None:
                    out.append(parsed)
        return out

    def fused_for(self, track: Track) -> FusedFeatures | None:
        return fuse_sources(self.sources_for(track))

    def has_source(self, track: Track, source: str) -> bool:
        # Parsed, not merely present: a stored deezer record with
        # neither bpm nor gain is a miss and must not block a retry.
        return any(s.source == source for s in self.sources_for(track))

    def _entry_for(self, track: Track) -> dict:
        entry = self.entries.get(track.persistent_id)
        if not isinstance(entry, dict):
            entry = {"artist": track.artist, "title": track.name,
                     "sources": {}}
            self.entries[track.persistent_id] = entry
        if not isinstance(entry.get("sources"), dict):
            entry["sources"] = {}
        entry["artist"] = track.artist
        entry["title"] = track.name
        return entry

    def put_miss(
        self, track: Track, source: str, today: str,
        retry_days: int = _DEEZER_MISS_RETRY_DAYS, reason: str = "",
    ) -> str:
        """Record that a source was checked and had nothing usable.

        Returns the retry-after ISO date. A miss is only ever a
        real answer from the source (no strict match, ambiguous
        candidates, or bpm+gain both null); a LookupFailed network
        or quota failure is never recorded here, so it retries on
        the next run instead of being cached as "not there".
        """
        if source not in SOURCES:
            raise ValueError(f"not a measured source: {source}")
        try:
            checked = date.fromisoformat(today)
        except (TypeError, ValueError):
            checked = date.today()
        retry_after = (checked + timedelta(days=max(0, retry_days))).isoformat()
        entry = self._entry_for(track)
        misses = entry.get("misses")
        if not isinstance(misses, dict):
            misses = entry["misses"] = {}
        misses[source] = {
            "checked_at": checked.isoformat(),
            "retry_after": retry_after,
            "reason": reason,
        }
        return retry_after

    def miss_active(self, track: Track, source: str, today: str) -> bool:
        """True while a recorded miss for this source is still fresh."""
        entry = self.entries.get(track.persistent_id) or {}
        misses = entry.get("misses")
        record = misses.get(source) if isinstance(misses, dict) else None
        if not isinstance(record, dict):
            return False
        try:
            retry_after = date.fromisoformat(str(record.get("retry_after")))
            checked = date.fromisoformat(today)
        except (TypeError, ValueError):
            return False
        return checked < retry_after

    def put_source(
        self, track: Track, feature: SourceFeature, force: bool = False
    ) -> bool:
        """Store one measured source. Returns True when stored.

        Refuses non-measured sources outright, and refuses to let a
        much lower-confidence re-fetch overwrite a stored measurement
        unless forced: measured data is never replaced by a guess.
        """
        if feature.source not in SOURCES:
            raise ValueError(f"not a measured source: {feature.source}")
        entry = self._entry_for(track)
        existing = entry["sources"].get(feature.source)
        if not isinstance(existing, dict):
            existing = {}
        existing_conf = _num(existing.get("confidence"))
        if (
            not force
            and existing_conf is not None
            and feature.confidence < existing_conf - 0.10
        ):
            return False
        entry["sources"][feature.source] = feature.to_dict()
        misses = entry.get("misses")
        if isinstance(misses, dict):
            misses.pop(feature.source, None)
            if not misses:
                entry.pop("misses", None)
        return True

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"format": CACHE_FORMAT, "entries": self.entries}
        fd, tmp = tempfile.mkstemp(
            prefix=self.path.name + ".", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=1, sort_keys=True)
                handle.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# ---------------------------------------------------------------------------
# Name matching (Spotify cache + iTunes strict match)
# ---------------------------------------------------------------------------

_FEAT = re.compile(r"[\(\[]\s*(feat\.?|featuring|with)\b[^)\]]*[\)\]]", re.I)


def normalize_name(text: str) -> str:
    folded = (
        unicodedata.normalize("NFKD", text or "")
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    folded = _FEAT.sub(" ", folded)
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return " ".join(folded.split())


def load_spotify_cache(path: str | Path) -> dict[tuple[str, str], str]:
    """{(normalized title, normalized artist): spotify_id} from a
    spotify-mirror track-cache.json. Unreadable file -> empty map."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[tuple[str, str], str] = {}
    ambiguous: set[tuple[str, str]] = set()
    if not isinstance(raw, dict):
        return out
    for value in raw.values():
        if not isinstance(value, dict):
            continue
        uri = str(value.get("uri") or "")
        if not uri.startswith("spotify:track:"):
            continue
        key = (
            normalize_name(str(value.get("title") or "")),
            normalize_name(str(value.get("artist") or "")),
        )
        if key[0]:
            sid = uri.rsplit(":", 1)[-1]
            if key in out and out[key] != sid:
                ambiguous.add(key)
            else:
                out[key] = sid
    for key in ambiguous:
        out.pop(key, None)
    return out


def spotify_id_for(
    track: Track, mapping: Mapping[tuple[str, str], str]
) -> str | None:
    """Exact normalized title+artist match, else a unique-title match
    whose artist shares a token with the track artist (spellings
    differ between Apple and Spotify often enough that exact-only
    would strand real matches, but a unique title by a wholly
    different artist is a different song, not a spelling variant;
    a title shared by two Spotify IDs is ambiguous and refused)."""
    title = normalize_name(track.name)
    artist = normalize_name(track.artist)
    if (title, artist) in mapping:
        return mapping[(title, artist)]
    artist_tokens = set(artist.split()) - {"the", "feat", "featuring"}
    ids = {
        sid for (t, a), sid in mapping.items()
        if t == title and artist_tokens & set(a.split())
    }
    return ids.pop() if len(ids) == 1 else None


def strict_itunes_match(track: Track, results: Sequence[Mapping]) -> Mapping | None:
    """The one iTunes result that is this recording, or None.

    Title must match after normalization, the artist must share its
    first token, duration must agree within 3s when both are known,
    and a preview must exist. Anything looser risks analyzing a
    remix, a cover or a sped-up edit and calling it the song.
    """
    title = normalize_name(track.name)
    artist_tokens = [
        t for t in normalize_name(track.artist).split() if t != "the"
    ]
    artist_first = (artist_tokens or [""])[0]
    for result in results:
        if normalize_name(str(result.get("trackName") or "")) != title:
            continue
        if artist_first and artist_first not in normalize_name(
            str(result.get("artistName") or "")
        ).split():
            continue
        if not result.get("previewUrl"):
            continue
        millis = _num(result.get("trackTimeMillis"))
        if track.duration_seconds and millis:
            if abs(millis / 1000.0 - track.duration_seconds) > 3.0:
                continue
        return result
    return None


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


# ---------------------------------------------------------------------------
# Fetchers (explicit command only; never during a Flow run)
# ---------------------------------------------------------------------------


def _today(today: str | None) -> str:
    return today or date.today().isoformat()


def fetch_reccobeats(
    tracks: Sequence[Track],
    store: FeatureStore,
    spotify_map: Mapping[tuple[str, str], str],
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    today: str | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Batch-fetch ReccoBeats features for tracks with a Spotify match.

    Skips songs already cached (unless refresh), songs with no
    Spotify match, and songs ReccoBeats does not know (empty content
    list, counted failed, retried next run). Never raises per song.
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    stats = {"checked": 0, "cached": 0, "fetched": 0, "failed": 0,
             "no_match": 0, "skipped": 0}
    pending: list[tuple[Track, str]] = []
    seen: set[str] = set()
    for track in tracks:
        if track.persistent_id in seen:
            continue
        seen.add(track.persistent_id)
        stats["checked"] += 1
        if not refresh and store.has_source(track, "reccobeats"):
            stats["cached"] += 1
            continue
        spotify_id = spotify_id_for(track, spotify_map)
        if spotify_id is None:
            stats["no_match"] += 1
            continue
        if limit is not None and len(pending) >= limit:
            stats["skipped"] += 1
            continue
        pending.append((track, spotify_id))
    for i in range(0, len(pending), _RECCO_BATCH):
        batch = pending[i : i + _RECCO_BATCH]
        ids = ",".join(sid for _t, sid in batch)
        url = f"{RECCOBEATS_BASE}/v1/audio-features?ids={ids}"
        try:
            status, body = get(url, {"User-Agent": _USER_AGENT,
                                     "Accept": "application/json"})
            content = json.loads(body).get("content", []) if status == 200 else []
        except Exception as exc:  # offline / bad JSON: whole batch misses
            if log is not None:
                log(f"reccobeats fetch failed for {len(batch)} songs: {exc}")
            content = []
        by_spotify: dict[str, Mapping] = {}
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict):
                href = str(item.get("href") or "")
                by_spotify[href.rstrip("/").rsplit("/", 1)[-1]] = item
        for track, spotify_id in batch:
            raw = by_spotify.get(spotify_id)
            energy = _num(raw.get("energy")) if raw else None
            if raw is None or energy is None:
                stats["failed"] += 1
                continue
            feature = SourceFeature(
                source="reccobeats",
                energy=_clamp(energy * 100),
                confidence=SOURCES["reccobeats"][1],
                fetched_at=_today(today),
                provenance={"spotify_id": spotify_id,
                            "reccobeats_id": raw.get("id"),
                            "isrc": raw.get("isrc")},
                raw={k: v for k, v in raw.items()
                     if k not in ("href", "id", "isrc")},
            )
            if store.put_source(track, feature, force=refresh):
                stats["fetched"] += 1
            else:
                stats["skipped"] += 1
        if i + _RECCO_BATCH < len(pending):
            doze(_RECCO_DELAY)
    return stats


def fetch_previews(
    tracks: Sequence[Track],
    store: FeatureStore,
    http_get: HttpGet | None = None,
    http_get_bytes: HttpGetBytes | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    today: str | None = None,
    log: Callable[[str], None] | None = None,
    analyzer: Callable[[str | Path], "SourceFeature | None"] | None = None,
) -> dict[str, int]:
    """Fetch + analyze Apple 30s previews, strict match only.

    One iTunes Search call per song at about 20/min, so this is the
    slow source: --limit caps attempted songs (not just successes,
    so a run of misses cannot turn a small cap into a marathon)
    for chunked backfills. A song with
    no strict match or no preview is counted failed and keeps
    whatever other sources it has. Never raises per song.
    """
    get = http_get or default_http_get
    get_bytes = http_get_bytes or default_http_get_bytes
    doze = sleep or time.sleep
    stats = {"checked": 0, "cached": 0, "fetched": 0, "failed": 0,
             "no_match": 0, "skipped": 0}
    seen: set[str] = set()
    attempted = 0
    first = True
    for track in tracks:
        if track.persistent_id in seen:
            continue
        seen.add(track.persistent_id)
        stats["checked"] += 1
        if not track.artist.strip() or not track.name.strip():
            stats["skipped"] += 1
            continue
        if not refresh and store.has_source(track, "apple_preview"):
            stats["cached"] += 1
            continue
        if limit is not None and attempted >= limit:
            stats["skipped"] += 1
            continue
        attempted += 1
        if not first:
            doze(_ITUNES_DELAY)
        first = False
        try:
            query = urllib.parse.urlencode({
                "term": f"{track.artist} {track.name}",
                "media": "music", "entity": "song",
                "limit": 10, "country": "US",
            })
            status, body = get(
                f"{ITUNES_BASE}/search?{query}",
                {"User-Agent": _USER_AGENT, "Accept": "application/json"},
            )
            results = json.loads(body).get("results", []) if status == 200 else []
        except Exception as exc:
            if log is not None:
                log(f"preview search failed for {track.artist} - {track.name}: {exc}")
            results = []
        match = strict_itunes_match(track, results if isinstance(results, list) else [])
        if match is None:
            stats["no_match"] += 1
            continue
        feature = None
        try:
            status, audio = get_bytes(
                str(match["previewUrl"]), {"User-Agent": _USER_AGENT}
            )
            if status == 200 and audio:
                with tempfile.TemporaryDirectory() as tmp:
                    preview_path = Path(tmp) / "preview.m4a"
                    preview_path.write_bytes(audio)
                    if analyzer is not None:
                        feature = analyzer(preview_path)
                    else:
                        feature = analyze_audio_file(
                            preview_path,
                            source="apple_preview",
                            provenance={
                                "itunes_track_id": match.get("trackId"),
                                "collection": match.get("collectionName"),
                                "genre": match.get("primaryGenreName"),
                            },
                            today=_today(today),
                        )
        except Exception as exc:
            if log is not None:
                log(f"preview fetch failed for {track.artist} - {track.name}: {exc}")
            feature = None
        if feature is None:
            stats["failed"] += 1
            continue
        if store.put_source(track, feature, force=refresh):
            stats["fetched"] += 1
        else:
            stats["skipped"] += 1
    return stats


# ---------------------------------------------------------------------------
# Deezer panel source (explicit fetch only; panel-only, no energy vote)
# ---------------------------------------------------------------------------

_DEEZER_FEAT = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.|featuring)\s[^\)\]]*[\)\]]", re.I
)
_DEEZER_JOIN = re.compile(
    r"^\s*(?:,|&|x\s|feat\.?\s|ft\.\s|featuring\s|with\s)"
)


class LookupFailed(Exception):
    """Network, quota or server trouble: NOT a miss, never cached."""


def _deezer_norm(value: object) -> str | None:
    """Casefolded, whitespace-collapsed text, or None for non-strings.

    Punctuation is kept on purpose: this is the strict match, so
    "Song (Live)" and "Song" stay different titles and version
    markers must match exactly.
    """
    if not isinstance(value, str):
        return None
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(folded.split())


def _deezer_title(value: object) -> str | None:
    normalized = _deezer_norm(value)
    if normalized is None:
        return None
    return " ".join(_DEEZER_FEAT.sub("", normalized).split())


def _deezer_artist_matches(mine: str, theirs: object) -> bool:
    mine_norm = _deezer_norm(mine)
    theirs_norm = _deezer_norm(theirs)
    if not mine_norm or not theirs_norm:
        return False
    # Deezer names the primary artist only: "A & B" may match "A",
    # but only when a joiner follows the prefix ("Band" must not
    # match "Bandcamp" or the reverse).
    return mine_norm == theirs_norm or (
        mine_norm.startswith(theirs_norm)
        and bool(_DEEZER_JOIN.match(mine_norm[len(theirs_norm):]))
    )


def _deezer_id(value: object) -> int | None:
    """A Deezer track id safe to put in a URL, or None.

    Only int-like values pass (int, integral float, digit string);
    anything else (path fragments, query strings, bools, null) is
    refused before it can reach a URL.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 < value < 10**19 else None
    if isinstance(value, float):
        return (
            int(value)
            if 0 < value < 10**19 and value.is_integer() else None
        )
    if isinstance(value, str):
        digits = value.strip()
        if digits.isdigit() and len(digits) <= 19:
            number = int(digits)
            return number if number > 0 else None
    return None


def _deezer_get(
    path: str, get: HttpGet, doze: Callable[[float], None]
) -> dict:
    """One Deezer API GET through the capped default_http_get path.

    Paces at least _DEEZER_DELAY before every request, retries
    quota (code 4) / busy (code 700) with backoff, treats code 800
    (no such data) as an empty answer, and raises LookupFailed for
    everything else that is not a usable answer. A LookupFailed is
    never a miss and is never cached as one.
    """
    for attempt in range(3):
        doze(_DEEZER_DELAY)
        try:
            status, body = get(
                f"{DEEZER_BASE}{path}",
                {"User-Agent": _USER_AGENT, "Accept": "application/json"},
            )
        except Exception as exc:
            raise LookupFailed(str(exc)) from exc
        if status != 200 or not isinstance(body, str):
            raise LookupFailed(f"HTTP {status}")
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise LookupFailed("unreadable Deezer response") from exc
        if not isinstance(data, dict):
            raise LookupFailed("unreadable Deezer response")
        error = data.get("error")
        if not error:
            return data
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and code.strip().isdigit():
            code = int(code.strip())
        if code == 800:  # no such data
            return {}
        if code not in (4, 700):  # 4 quota, 700 busy (sent with HTTP 200)
            raise LookupFailed(f"Deezer error {code}")
        doze(5.0 * (attempt + 1))
    raise LookupFailed("Deezer quota or busy")


def _deezer_candidates(
    track: Track, results: Sequence[object]
) -> list[dict]:
    """All strict matches in one search result list.

    Strict means: normalized title equal after stripping a
    feat-parenthetical (version markers must match), artist exact
    or prefix-plus-joiner, and duration within 3s when both lengths
    are known. Non-string fields skip the item; they never crash.
    A candidate whose duration cannot be checked is kept but
    flagged duration_verified=False.
    """
    wanted_title = _deezer_title(track.name)
    candidates: list[dict] = []
    seen_ids: set[int] = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        deezer_id = _deezer_id(item.get("id"))
        if deezer_id is None or deezer_id in seen_ids:
            continue
        title = item.get("title")
        if not wanted_title or _deezer_title(title) != wanted_title:
            continue
        artist_obj = item.get("artist")
        artist = artist_obj.get("name") if isinstance(artist_obj, dict) else None
        if not _deezer_artist_matches(track.artist, artist):
            continue
        duration = _num_in_range(item.get("duration"), 0.1, 36000)
        if (
            track.duration_seconds
            and duration is not None
            and abs(duration - track.duration_seconds) > 3.0
        ):
            continue
        album_obj = item.get("album")
        album = album_obj.get("title") if isinstance(album_obj, dict) else None
        seen_ids.add(deezer_id)
        candidates.append({
            "deezer_id": deezer_id,
            "title": title,
            "artist": artist,
            "album": album if isinstance(album, str) and album.strip() else None,
            "duration": duration,
            "duration_verified": bool(track.duration_seconds and duration),
        })
    return candidates


def _deezer_materially_different(a: Mapping, b: Mapping) -> bool:
    """True when two candidate records disagree enough that picking
    either would be a guess: bpm more than 3% apart, or gain more
    than 1 dB apart. A null against a value is missing data, not a
    disagreement."""
    bpm_a, bpm_b = a.get("bpm"), b.get("bpm")
    if bpm_a is not None and bpm_b is not None:
        if abs(bpm_a - bpm_b) / min(bpm_a, bpm_b) > 0.03:
            return True
    gain_a, gain_b = a.get("gain"), b.get("gain")
    if gain_a is not None and gain_b is not None:
        if abs(gain_a - gain_b) > 1.0:
            return True
    return False


def deezer_lookup(
    track: Track,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    today: str | None = None,
) -> tuple[SourceFeature | None, str]:
    """Strict-match one track on Deezer. Returns (feature, reason).

    Reason is "hit", "no_match", "ambiguous" (strict candidates
    with materially different bpm/gain: refused rather than
    guessed) or "empty" (matched, but bpm and gain both null,
    which is a miss, not a hit). Raises LookupFailed on network,
    quota or malformed-response trouble.
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    artist_query = " ".join(track.artist.replace('"', " ").split())
    name_query = " ".join(
        _DEEZER_FEAT.sub("", track.name.replace('"', " ")).split()
    )
    queries = (
        f'artist:"{artist_query}" track:"{name_query}"',
        f"{artist_query} {name_query}",
    )
    candidates: list[dict] = []
    query_used = queries[-1]
    for query in queries:
        data = _deezer_get(
            f"/search?limit=10&q={urllib.parse.quote(query)}", get, doze
        )
        results = data.get("data", [])
        if not isinstance(results, list):
            raise LookupFailed("unreadable Deezer search results")
        candidates = _deezer_candidates(track, results)
        query_used = query
        if candidates:
            break
    if not candidates:
        return None, "no_match"
    # Prefer an album match when the library album is known, then
    # duration-verified candidates over unverified ones.
    if track.album and track.album.strip():
        wanted_album = normalize_name(track.album)
        album_matches = [
            c for c in candidates
            if c["album"] and normalize_name(c["album"]) == wanted_album
            and wanted_album
        ]
        if album_matches:
            candidates = album_matches
    verified = [c for c in candidates if c["duration_verified"]]
    if verified:
        candidates = verified
    records: list[dict] = []
    for candidate in candidates:
        full = _deezer_get(f"/track/{candidate['deezer_id']}", get, doze)
        # A full record naming a different title/artist is a
        # different recording; non-string fields are a miss for
        # this candidate, never a crash.
        full_title = full.get("title")
        if full_title is not None and (
            _deezer_title(full_title) != _deezer_title(track.name)
        ):
            continue
        full_artist_obj = full.get("artist")
        full_artist = (
            full_artist_obj.get("name")
            if isinstance(full_artist_obj, dict) else None
        )
        if full_artist is not None and not _deezer_artist_matches(
            track.artist, full_artist
        ):
            continue
        album_obj = full.get("album")
        album = album_obj.get("title") if isinstance(album_obj, dict) else None
        isrc = full.get("isrc")
        record = {
            **candidate,
            "bpm": _num_in_range(full.get("bpm"), 40, 250),
            "gain": _num_in_range(full.get("gain"), -40, 20),
            "isrc": isrc if isinstance(isrc, str) and isrc.strip() else None,
            "album": (
                album if isinstance(album, str) and album.strip()
                else candidate["album"]
            ),
            "duration": (
                _num_in_range(full.get("duration"), 0.1, 36000)
                or candidate["duration"]
            ),
        }
        if any(
            _deezer_materially_different(record, other) for other in records
        ):
            return None, "ambiguous"
        records.append(record)
    usable = [r for r in records if r["bpm"] is not None or r["gain"] is not None]
    if not usable:
        return None, "empty" if records else "no_match"
    # Candidates agree; prefer the most complete record, then the
    # closest duration, then search order.
    def preference(record: dict) -> tuple:
        completeness = (record["bpm"] is not None) + (record["gain"] is not None)
        duration_gap = (
            abs(record["duration"] - track.duration_seconds)
            if record["duration"] and track.duration_seconds else 9999.0
        )
        return (-completeness, duration_gap)

    chosen = min(usable, key=preference)
    verified_match = bool(chosen["duration_verified"])
    feature = SourceFeature(
        source="deezer",
        energy=None,  # panel-only: no energy vote, ever
        confidence=(
            SOURCES["deezer"][1] if verified_match
            else _DEEZER_UNVERIFIED_CONFIDENCE
        ),
        fetched_at=_today(today),
        provenance={
            "matched_title": chosen["title"],
            "matched_artist": chosen["artist"],
            "matched_album": chosen["album"],
            "query": query_used,
            "duration_verified": verified_match,
        },
        raw={
            "bpm": chosen["bpm"],
            "gain": chosen["gain"],
            "deezer_id": chosen["deezer_id"],
            "isrc": chosen["isrc"],
            "album": chosen["album"],
            "duration": chosen["duration"],
        },
    )
    return feature, "hit"


def fetch_deezer(
    tracks: Sequence[Track],
    store: FeatureStore,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    today: str | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Fetch Deezer bpm/gain panel data, explicit command only.

    Favorites and most-played songs go first, so a --limit chunk
    covers the songs Flow actually reaches. The limit caps
    attempted lookups (not just successes). Cached hits and fresh
    recorded misses are skipped unless refresh. A real miss (no
    strict match, ambiguous candidates, or bpm+gain both null) is
    recorded with a retry date; a LookupFailed is never recorded
    and three failures in a row stop the run. Nothing here votes
    on energy: see the module docstring.
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    checked_on = _today(today)
    stats = {"checked": 0, "cached": 0, "fetched": 0, "failed": 0,
             "no_match": 0, "skipped": 0, "ambiguous": 0,
             "misses_recorded": 0}
    unique: list[tuple[int, Track]] = []
    seen: set[str] = set()
    for index, track in enumerate(tracks):
        if track.persistent_id in seen:
            continue
        seen.add(track.persistent_id)
        unique.append((index, track))
    ordered = [
        track for _index, track in sorted(
            unique,
            key=lambda item: (
                not item[1].favorited, -item[1].played_count, item[0]
            ),
        )
    ]
    attempted = 0
    failures_in_a_row = 0
    for position, track in enumerate(ordered):
        stats["checked"] += 1
        if not track.artist.strip() or not track.name.strip():
            stats["skipped"] += 1
            continue
        if not refresh and (
            store.has_source(track, "deezer")
            or store.miss_active(track, "deezer", checked_on)
        ):
            stats["cached"] += 1
            continue
        if limit is not None and attempted >= limit:
            stats["skipped"] += 1
            continue
        attempted += 1
        try:
            feature, reason = deezer_lookup(
                track, http_get=get, sleep=doze, today=checked_on
            )
        except LookupFailed as exc:
            stats["failed"] += 1
            failures_in_a_row += 1
            if log is not None:
                log(
                    f"deezer lookup failed for {track.artist} - "
                    f"{track.name}: {exc}"
                )
            if failures_in_a_row >= 3:
                stats["skipped"] += len(ordered) - position - 1
                stats["checked"] += len(ordered) - position - 1
                if log is not None:
                    log("deezer fetch stopped after 3 failures in a row")
                break
            continue
        failures_in_a_row = 0
        if feature is None:
            stats["no_match"] += 1
            if reason == "ambiguous":
                stats["ambiguous"] += 1
                if log is not None:
                    log(
                        f"deezer match ambiguous for {track.artist} - "
                        f"{track.name}: strict candidates disagree on "
                        "bpm/gain, refused"
                    )
            store.put_miss(track, "deezer", checked_on, reason=reason)
            stats["misses_recorded"] += 1
            continue
        if store.put_source(track, feature, force=refresh):
            stats["fetched"] += 1
        else:
            stats["skipped"] += 1
    return stats
