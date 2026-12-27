"""Feature cache, fusion logic, HTTP helpers, and matching utilities.

Extracted from song_features.py; import from song_features for the
public facade.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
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
_USER_AGENT = "SeTeRShuffle/4.0 (local Apple Music helper)"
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
        energy = _num(self.energy) if self.energy is not None else None
        confidence = _num(self.confidence)
        return {
            "energy": round(energy, 2) if energy is not None else None,
            "confidence": round(confidence, 3) if confidence is not None else 0.0,
            "fetched_at": self.fetched_at,
            "provenance": _sanitize_json_value(dict(self.provenance)),
            "raw": _sanitize_json_value(dict(self.raw)),
        }

    @classmethod
    def from_dict(cls, source: str, data: Mapping) -> "SourceFeature | None":
        if not isinstance(data, Mapping):
            return None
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
    raw_segments = raw.get("segments")
    if not isinstance(raw_segments, list):
        return None
    segments = []
    for seg in raw_segments:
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


def sources_from_entry(entry: Mapping | None) -> list[SourceFeature]:
    """Parse all valid SourceFeature records from one cache entry dict."""
    if not isinstance(entry, Mapping):
        return []
    stored = entry.get("sources")
    out: list[SourceFeature] = []
    for source, data in (stored if isinstance(stored, Mapping) else {}).items():
        if isinstance(data, Mapping):
            parsed = SourceFeature.from_dict(str(source), data)
            if parsed is not None:
                out.append(parsed)
    return out


def load_feature_entries_readonly(
    path: str | Path,
) -> tuple[dict[str, dict], str]:
    """Read song-features.json strictly read-only (never quarantines).

    Returns `(entries, status)` where `status` is `"ok"`, `"missing"`,
    or `"unreadable"`. Unlike `FeatureStore.load()`, a corrupt or
    wrong-format file is left untouched on disk so read-only commands
    and inspectors never rename or modify user cache files.
    """
    cache_path = Path(path)
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, "missing"
    except (OSError, ValueError):
        return {}, "unreadable"
    entries = raw.get("entries") if isinstance(raw, dict) else None
    if not isinstance(entries, dict) or raw.get("format") != CACHE_FORMAT:
        return {}, "unreadable"
    cleaned: dict[str, dict] = {}
    for pid, entry in entries.items():
        if isinstance(entry, dict) and (
            isinstance(entry.get("sources"), dict)
            or isinstance(entry.get("misses"), dict)
        ):
            cleaned[str(pid)] = entry
    return cleaned, "ok"


def _sanitize_json_value(value: object) -> object:
    """Replace non-finite floats recursively so JSON never gets NaN/Inf."""
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): _sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_value(v) for v in value]
    return value


class FeatureStore:
    """JSON cache of per-source measured features, keyed by persistent ID.

    Same atomic-save + quarantine pattern as ai_tags.TagCache. A
    missing or unreadable file is an empty store, never an error:
    Flow must not fail because feature data is absent.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.entries: dict[str, dict] = {}
        self._sources_cache: dict[
            str, tuple[object, object, int, tuple[SourceFeature, ...]]
        ] = {}
        self._fused_cache: dict[
            str, tuple[object, object, int, FusedFeatures | None]
        ] = {}
        self.load()

    def load(self) -> None:
        self.entries = {}
        self._sources_cache.clear()
        self._fused_cache.clear()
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

    def _entry_cache_key(self, entry: object) -> tuple[object, object, int] | None:
        if not isinstance(entry, Mapping):
            return None
        sources_ref = entry.get("sources")
        sources_len = len(sources_ref) if isinstance(sources_ref, Mapping) else 0
        return (entry, sources_ref, sources_len)

    def sources_for(self, track: Track) -> list[SourceFeature]:
        pid = track.persistent_id
        entry = self.entries.get(pid)
        key_parts = self._entry_cache_key(entry)
        if key_parts is None:
            return []
        cached = self._sources_cache.get(pid)
        if cached is not None and cached[:3] == key_parts:
            return list(cached[3])
        parsed = tuple(sources_from_entry(entry))
        self._sources_cache[pid] = (*key_parts, parsed)
        return list(parsed)

    def fused_for(self, track: Track) -> FusedFeatures | None:
        pid = track.persistent_id
        entry = self.entries.get(pid)
        key_parts = self._entry_cache_key(entry)
        if key_parts is None:
            return None
        cached = self._fused_cache.get(pid)
        if cached is not None and cached[:3] == key_parts:
            return cached[3]
        fused = fuse_sources(self.sources_for(track))
        self._fused_cache[pid] = (*key_parts, fused)
        return fused

    def has_source(self, track: Track, source: str) -> bool:
        # Parsed, not merely present: a stored deezer record with
        # neither bpm nor gain is a miss and must not block a retry.
        if source not in SOURCES:
            return False
        entry = self.entries.get(track.persistent_id)
        if not isinstance(entry, Mapping):
            return False
        stored = entry.get("sources")
        if not isinstance(stored, Mapping):
            return False
        raw = stored.get(source)
        if not isinstance(raw, Mapping):
            return False
        return SourceFeature.from_dict(source, raw) is not None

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
        self._sources_cache.pop(track.persistent_id, None)
        self._fused_cache.pop(track.persistent_id, None)
        return retry_after

    def miss_active(self, track: Track, source: str, today: str) -> bool:
        """True while a recorded miss for this source is still fresh."""
        entry = self.entries.get(track.persistent_id)
        if not isinstance(entry, dict):
            return False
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
        self._sources_cache.pop(track.persistent_id, None)
        self._fused_cache.pop(track.persistent_id, None)
        return True

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = _sanitize_json_value(
            {"format": CACHE_FORMAT, "entries": self.entries}
        )
        fd, tmp = tempfile.mkstemp(
            prefix=self.path.name + ".", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    payload, handle, indent=1, sort_keys=True, allow_nan=False
                )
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


def prioritize_tracks(tracks: Sequence[Track]) -> list[Track]:
    """Deduplicate by persistent_id and order for high-impact fetching.

    Flow-eligible (enabled and not disliked) tracks go first, then
    favorited tracks, then highest play count, preserving input order
    on ties.
    """
    unique: list[tuple[int, Track]] = []
    seen: set[str] = set()
    for index, track in enumerate(tracks):
        if track.persistent_id in seen:
            continue
        seen.add(track.persistent_id)
        unique.append((index, track))
    return [
        track
        for _index, track in sorted(
            unique,
            key=lambda item: (
                not (item[1].enabled and not item[1].disliked),
                not item[1].favorited,
                -item[1].played_count,
                item[0],
            ),
        )
    ]


@lru_cache(maxsize=4096)
def _normalize_name_cached(text: str) -> str:
    cleaned = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    folded = (
        unicodedata.normalize("NFKD", cleaned)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    folded = _FEAT.sub(" ", folded)
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return " ".join(folded.split())


def normalize_name(text: str) -> str:
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    return _normalize_name_cached(text)


_BENIGN_EDITION_BODY = (
    r"(?:"
    r"explicit|clean"
    r"|deluxe(?:\s+edition)?"
    r"|expanded\s+edition"
    r"|bonus\s+track"
    r"|album\s+version"
    r"|single\s+version"
    r"|(?:19|20)\d{2}\s+remaster(?:ed)?"
    r"|remaster(?:ed)?(?:\s+(?:19|20)\d{2})?"
    r")"
)
_BENIGN_EDITION_PAREN_RE = re.compile(
    rf"\s*[\(\[]\s*{_BENIGN_EDITION_BODY}\s*[\)\]]", re.I
)
_BENIGN_EDITION_SUFFIX_RE = re.compile(
    rf"\s+-\s+{_BENIGN_EDITION_BODY}\s*$", re.I
)


def strip_benign_edition_tags(title: str) -> str:
    """Strip non-musical edition/content tags from parens/brackets/' - ' suffixes.

    Musical version markers (Live, Acoustic, Remix, Sped Up, Slowed,
    Instrumental, Karaoke, Demo, Piano Version, etc.) are preserved.
    """
    if not isinstance(title, str):
        return ""
    cleaned = title.strip()
    for _ in range(4):
        updated = _BENIGN_EDITION_PAREN_RE.sub("", cleaned)
        updated = _BENIGN_EDITION_SUFFIX_RE.sub("", updated).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


_PUNCT_JOIN_RE = re.compile(
    r"(?:\s*(?:,|&)\s*|\s+(?:feat\.?|ft\.?|featuring|with|x)\s+)", re.I
)


def _artist_punctuated_forms(text: str) -> tuple[list[str], str, list[str], str]:
    """Return (tokens, compact, primary_tokens, primary_compact)."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    cleaned = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    folded = (
        unicodedata.normalize("NFKD", cleaned)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    folded = _FEAT.sub(" ", folded)
    sym = (
        folded.replace("$", "s")
        .replace("!", "i")
        .replace("@", "a")
    )
    tokens = [
        t for t in re.sub(r"[^a-z0-9]+", " ", sym).split() if t != "the"
    ]
    compact = re.sub(r"[^a-z0-9]+", "", sym)
    primary = _PUNCT_JOIN_RE.split(sym, maxsplit=1)[0]
    primary_tokens = [
        t for t in re.sub(r"[^a-z0-9]+", " ", primary).split() if t != "the"
    ]
    primary_compact = re.sub(r"[^a-z0-9]+", "", primary)
    return tokens, compact, primary_tokens, primary_compact


def artists_punctuated_match(mine: str, theirs: str) -> bool:
    """Secondary punctuated/stylized artist match (strictly caller-gated)."""
    m_tok, m_cmp, m_ptok, m_pcmp = _artist_punctuated_forms(mine)
    t_tok, t_cmp, t_ptok, t_pcmp = _artist_punctuated_forms(theirs)
    if not m_cmp or not t_cmp:
        return False
    if m_cmp == t_cmp:
        return True
    if m_tok and t_tok and m_tok == t_tok:
        return True
    if m_pcmp and t_pcmp and m_pcmp == t_pcmp:
        return True
    return bool(m_ptok and t_ptok and m_ptok == t_ptok)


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
        uri = value.get("uri")
        if not isinstance(uri, str) or not uri.startswith("spotify:track:"):
            continue
        title_raw = value.get("title")
        artist_raw = value.get("artist")
        if not isinstance(title_raw, str):
            continue
        if artist_raw is not None and not isinstance(artist_raw, str):
            continue
        key = (
            normalize_name(title_raw),
            normalize_name(artist_raw or ""),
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


def load_spotify_cache_indexed(
    path: str | Path,
) -> tuple[
    dict[tuple[str, str], str],
    dict[str, list[tuple[frozenset[str], str]]],
]:
    """Load Spotify track cache and build its title index in one call."""
    mapping = load_spotify_cache(path)
    return mapping, _build_spotify_title_index(mapping)


def _build_spotify_title_index(
    mapping: Mapping[tuple[str, str], str],
) -> dict[str, list[tuple[frozenset[str], str]]]:
    """Index Spotify cache entries by normalized title for fast fallback."""
    index: dict[str, list[tuple[frozenset[str], str]]] = {}
    for (title, artist), sid in mapping.items():
        index.setdefault(title, []).append((frozenset(artist.split()), sid))
    return index


def spotify_id_for(
    track: Track,
    mapping: Mapping[tuple[str, str], str],
    *,
    _title_index: Mapping[str, Sequence[tuple[frozenset[str], str]]] | None = None,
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
    if _title_index is not None:
        ids = {
            sid for a_tokens, sid in _title_index.get(title, ())
            if artist_tokens & a_tokens
        }
    else:
        ids = {
            sid for (t, a), sid in mapping.items()
            if t == title and artist_tokens & set(a.split())
        }
    return ids.pop() if len(ids) == 1 else None


def strict_itunes_match(track: Track, results: Sequence[Mapping]) -> Mapping | None:
    """The one iTunes result that is this recording, or None.

    Primary pass: title must match after normalization, the artist
    must share its first token, duration must agree within 3s when
    both are known, and a preview must exist. Anything looser risks
    analyzing a remix, a cover or a sped-up edit and calling it the
    song.

    Fallback pass (only when primary finds nothing AND both
    durations are known within 3.0s): strips strictly benign
    edition/content tags (explicit/clean/deluxe/remastered) and
    allows secondary punctuated artist matching (R.E.M., AC/DC,
    P!nk, Ke$ha, A$AP, $uicideboy$, Anderson .Paak, curly quotes).
    """
    title = normalize_name(track.name)
    artist_tokens = [
        t for t in normalize_name(track.artist).split() if t != "the"
    ]
    artist_first = (artist_tokens or [""])[0]
    track_dur = _num(track.duration_seconds)
    for result in results:
        if not isinstance(result, Mapping):
            continue
        res_title = result.get("trackName")
        res_artist = result.get("artistName")
        if not isinstance(res_title, str) or not isinstance(res_artist, str):
            continue
        if normalize_name(res_title) != title:
            continue
        if artist_first and artist_first not in normalize_name(res_artist).split():
            continue
        if not result.get("previewUrl"):
            continue
        millis = _num(result.get("trackTimeMillis"))
        if track_dur and track_dur > 0 and millis and millis > 0:
            if abs(millis / 1000.0 - track_dur) > 3.0:
                continue
        return result

    if not track_dur or track_dur <= 0:
        return None
    clean_title = normalize_name(strip_benign_edition_tags(track.name))
    if not clean_title:
        return None
    for result in results:
        if not isinstance(result, Mapping):
            continue
        res_title = result.get("trackName")
        res_artist = result.get("artistName")
        if not isinstance(res_title, str) or not isinstance(res_artist, str):
            continue
        if not result.get("previewUrl"):
            continue
        millis = _num(result.get("trackTimeMillis"))
        if not millis or millis <= 0:
            continue
        if abs(millis / 1000.0 - track_dur) > 3.0:
            continue
        if normalize_name(strip_benign_edition_tags(res_title)) != clean_title:
            continue
        res_artist_tokens = normalize_name(res_artist).split()
        artist_ok = (
            not artist_first
            or artist_first in res_artist_tokens
            or artists_punctuated_match(track.artist, res_artist)
        )
        if artist_ok:
            return result
    return None

def _today(today: str | None) -> str:
    return today or date.today().isoformat()

