"""Read-only Flow arc visualizer and pick explainers (--why).

Provides:
- `flow_arc_visualizer`: terminal chart plotting actual vs. target energy
  curves, Y-axis scale, peak marker, source disagreement `!` flags,
  AI mood row + legend, and track index ruler.
- `explain_flow_pick`: clear per-track breakdown of heuristic energy,
  measured features, AI blend, arc target distance, mood transition
  cost, and played-date recency.
- `explain_rediscover_pick`: clear per-track weight breakdown matching
  `rediscover.rediscover_weight` factor for factor, plus cooldown status.

Strictly read-only: never instantiates `FeatureStore` or `TagCache`, and
never modifies, creates, or quarantines any file on disk.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .ai_tags import CACHE_FORMAT as TAG_CACHE_FORMAT
from .ai_tags import track_signature
from .features_store import (
    FusedFeatures,
    fuse_sources,
    load_feature_entries_readonly,
    sources_from_entry,
)
from .flow import (
    MOODS,
    AiTag,
    flow_energy,
    flow_target_energy,
    genre_group,
    mood_cost,
)
from .rediscover import is_rediscover_eligible, rediscover_weight
from .settings import Settings
from .song_data import song_data
from .song_overviews import list_overview_filenames, overview_slug
from .tracks import Track

MOOD_CODES: Mapping[str, str] = {
    "calm": "C",
    "mellow": "M",
    "upbeat": "U",
    "driving": "D",
    "dark": "K",
    "euphoric": "E",
}

_ANSI_RESET = "\033[0m"
_ANSI_BOLD = "\033[1m"
_ANSI_DIM = "\033[2m"
_ANSI_CYAN = "\033[36m"
_ANSI_GREEN = "\033[32m"
_ANSI_YELLOW = "\033[33m"
_ANSI_RED = "\033[31m"


def _paint(text: str, code: str, use_color: bool) -> str:
    if not use_color or not code:
        return text
    return f"{code}{text}{_ANSI_RESET}"


def load_ai_tags_readonly(path: str | Path) -> tuple[dict[str, dict[str, Any]], str]:
    """Read ai-tags.json strictly read-only (never quarantines or modifies).

    Returns `(entries, status)` where `status` is `"ok"`, `"missing"`,
    or `"unreadable"`.
    """
    cache_path = Path(path)
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, "missing"
    except (OSError, ValueError):
        return {}, "unreadable"
    entries = raw.get("entries") if isinstance(raw, dict) else None
    if not isinstance(entries, dict) or raw.get("format") != TAG_CACHE_FORMAT:
        return {}, "unreadable"
    cleaned: dict[str, dict[str, Any]] = {}
    for pid, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        energy = entry.get("energy")
        if (
            isinstance(energy, int)
            and not isinstance(energy, bool)
            and 0 <= energy <= 100
        ):
            cleaned[str(pid)] = entry
    return cleaned, "ok"


def _read_overview_readonly(
    ai_dir: Path,
    track: Track,
    available_overviews: Optional[frozenset[str]] = None,
) -> Optional[str]:
    if available_overviews is not None:
        if not available_overviews:
            return None
        filename = overview_slug(track.artist, track.name) + ".txt"
        if filename not in available_overviews:
            return None
    else:
        filename = overview_slug(track.artist, track.name) + ".txt"
    path = ai_dir / "song-overviews" / filename
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return text or None


def load_flow_context_readonly(
    tracks: Sequence[Track],
    ai_dir: str | Path | None,
    *,
    overviews_enabled: bool = True,
) -> tuple[dict[str, FusedFeatures], dict[str, AiTag], dict[str, bool]]:
    """Load fused features, valid AI tags, and disagreement flags read-only."""
    if ai_dir is None:
        return {}, {}, {}
    base = Path(ai_dir)
    feat_entries, feat_status = load_feature_entries_readonly(base / "song-features.json")
    fused_map: dict[str, FusedFeatures] = {}
    disagreements: dict[str, bool] = {}
    if feat_status == "ok":
        for track in tracks:
            entry = feat_entries.get(track.persistent_id)
            if entry is None:
                continue
            fused = fuse_sources(sources_from_entry(entry))
            if fused is not None:
                fused_map[track.persistent_id] = fused
                if fused.disagreement:
                    disagreements[track.persistent_id] = True

    tag_entries, tag_status = load_ai_tags_readonly(base / "ai-tags.json")
    ai_tags: dict[str, AiTag] = {}
    if tag_status == "ok":
        available_overviews: Optional[frozenset[str]] = None
        for track in tracks:
            entry = tag_entries.get(track.persistent_id)
            if entry is None:
                continue
            sig = entry.get("sig")
            if sig is not None:
                if overviews_enabled:
                    if available_overviews is None:
                        available_overviews = list_overview_filenames(base / "song-overviews")
                    overview = _read_overview_readonly(
                        base, track, available_overviews=available_overviews
                    )
                else:
                    overview = None
                fused = fused_map.get(track.persistent_id)
                f_hash = fused.feature_hash() if fused is not None else ""
                if sig != track_signature(track, overview, f_hash):
                    continue
            mood_raw = entry.get("mood")
            mood = mood_raw if isinstance(mood_raw, str) and mood_raw in MOODS else None
            ai_tags[track.persistent_id] = AiTag(energy=int(entry["energy"]), mood=mood)

    return fused_map, ai_tags, disagreements


def _fmt_num(value: float, signed: bool = False) -> str:
    rounded = round(value, 1)
    if abs(rounded) < 0.05:
        rounded = 0.0
    if abs(rounded - round(rounded)) < 0.05:
        text = str(int(round(rounded)))
        if signed:
            return f"+{text}" if round(rounded) >= 0 else text
        return text
    if signed:
        return f"{rounded:+.1f}"
    return f"{rounded:.1f}"


def _energy_to_row(value: float, lo: float, hi: float, height: int) -> int:
    if hi <= lo:
        return height // 2
    clamped = max(lo, min(hi, float(value)))
    ratio = (hi - clamped) / (hi - lo)
    row = int(round(ratio * (height - 1)))
    return max(0, min(height - 1, row))


def flow_arc_visualizer(
    tracks: Sequence[Track],
    energies: Sequence[int],
    *,
    shape: str = "arc",
    target_energies: Sequence[float] | None = None,
    moods: Sequence[str | None] | None = None,
    disagreements: Sequence[bool] | None = None,
    width: int = 40,
    height: int = 8,
    use_color: bool = False,
    ai_dir: str | Path | None = None,
) -> list[str]:
    """Render an annotated Flow energy arc chart for terminal previews.

    Plots the actual energy curve (`█`), target shape guide (`·`), Y-axis
    scale, peak marker (`^ #P`), optional disagreement (`!`) flags, optional
    mood code row (`C/M/U/D/K/E` + legend), and track index ruler (`#1`..`#N`).
    """
    n = len(energies)
    if n == 0:
        return []
    width = max(1, int(width))
    height = max(2, int(height))

    if ai_dir is not None and (moods is None or disagreements is None) and len(tracks) >= n:
        _fused, ai_tags, dis_map = load_flow_context_readonly(tracks[:n], ai_dir)
        if moods is None and ai_tags:
            moods = [
                ai_tags[t.persistent_id].mood if t.persistent_id in ai_tags else None
                for t in tracks[:n]
            ]
        if disagreements is None and dis_map:
            disagreements = [
                bool(dis_map.get(t.persistent_id, False)) for t in tracks[:n]
            ]

    if target_energies is not None and len(target_energies) == n:
        targets = [float(v) for v in target_energies]
    else:
        targets = [flow_target_energy(pos, n, shape=shape) for pos in range(1, n + 1)]

    cols = width
    actual_cols: list[int | None] = [None] * cols
    target_cols: list[float | None] = [None] * cols
    col_moods: list[str | None] = [None] * cols
    col_disagree: list[bool] = [False] * cols

    for i, energy in enumerate(energies):
        col = min(cols - 1, i * cols // n)
        if actual_cols[col] is None or energy > actual_cols[col]:
            actual_cols[col] = int(energy)
        if target_cols[col] is None:
            target_cols[col] = targets[i]
        else:
            target_cols[col] = (float(target_cols[col]) + targets[i]) / 2.0
        if moods is not None and i < len(moods) and moods[i] in MOOD_CODES:
            if col_moods[col] is None:
                col_moods[col] = moods[i]
        if disagreements is not None and i < len(disagreements) and disagreements[i]:
            col_disagree[col] = True

    # Fill empty target columns smoothly so the target guide curve is continuous.
    for col in range(cols):
        if target_cols[col] is None:
            pos_float = 1.0 + (col / max(1, cols - 1)) * max(0, n - 1) if cols > 1 else 1.0
            idx_lo = min(n - 1, int(math.floor(pos_float - 1.0)))
            idx_hi = min(n - 1, int(math.ceil(pos_float - 1.0)))
            frac = (pos_float - 1.0) - idx_lo
            target_cols[col] = targets[idx_lo] * (1.0 - frac) + targets[idx_hi] * frac

    all_vals = [float(e) for e in energies] + targets
    lo = min(all_vals)
    hi = max(all_vals)
    if hi - lo < 1.0:
        lo = max(0.0, lo - 5.0)
        hi = min(100.0, hi + 5.0)

    grid: list[list[str]] = [[" " for _ in range(cols)] for _ in range(height)]
    for col in range(cols):
        t_val = target_cols[col]
        if t_val is not None:
            t_row = _energy_to_row(t_val, lo, hi, height)
            grid[t_row][col] = _paint("·", _ANSI_DIM, use_color)
        a_val = actual_cols[col]
        if a_val is not None:
            a_row = _energy_to_row(float(a_val), lo, hi, height)
            grid[a_row][col] = _paint("█", _ANSI_CYAN, use_color)

    lines: list[str] = []
    for row in range(height):
        scale_val = int(round(hi - row * (hi - lo) / (height - 1)))
        lines.append(f"{scale_val:3d}│" + "".join(grid[row]).rstrip())

    lines.append("   └" + "─" * cols)

    # Track index ruler (#1 .. #N) and peak marker (^ #P).
    ruler_chars = [" "] * cols
    start_lbl = "#1"
    end_lbl = f"#{n}"
    for idx, ch in enumerate(start_lbl):
        if idx < cols:
            ruler_chars[idx] = ch
    if n > 1 and cols >= len(start_lbl) + len(end_lbl) + 1:
        end_start = cols - len(end_lbl)
        for idx, ch in enumerate(end_lbl):
            ruler_chars[end_start + idx] = ch
    lines.append("    " + "".join(ruler_chars).rstrip())

    peak_val = max(energies)
    peak_idx = list(energies).index(peak_val)
    peak_pos = peak_idx + 1
    peak_col = min(cols - 1, peak_idx * cols // n)
    peak_tag = f"^ #{peak_pos} ({peak_val})"
    lines.append(
        "    " + (" " * peak_col) + _paint(peak_tag, _ANSI_GREEN, use_color)
    )

    if any(col_disagree):
        flags = "".join(
            _paint("!", _ANSI_RED, use_color) if flag else " "
            for flag in col_disagree
        ).rstrip()
        lines.append(f" ! │{flags}")

    has_moods = moods is not None and any(m in MOOD_CODES for m in moods)
    if has_moods:
        mood_row = "".join(
            MOOD_CODES[m] if m in MOOD_CODES else " "
            for m in col_moods
        ).rstrip()
        lines.append(f"md │{mood_row}")
        legend = " ".join(f"{code}={name}" for name, code in MOOD_CODES.items())
        lines.append(_paint(f"Moods: {legend}", _ANSI_DIM, use_color))

    return lines


def _heuristic_reason(track: Track) -> str:
    if (
        isinstance(track.bpm, (int, float))
        and not isinstance(track.bpm, bool)
        and math.isfinite(track.bpm)
        and track.bpm > 0
    ):
        return f"BPM {track.bpm:g}"
    parts = [f"fallback group {genre_group(track.genre)}"]
    sdata = song_data(track)
    if sdata.subgenre:
        parts.append(f"subgenre {sdata.subgenre}")
    if sdata.markers:
        parts.append("markers " + "+".join(sdata.markers))
    return ", ".join(parts)


def explain_flow_pick(
    track: Track,
    *,
    position: int,
    total: int,
    target_energy: float,
    final_energy: int | None = None,
    settings: Settings | None = None,
    now: datetime | None = None,
    fused: FusedFeatures | None = None,
    ai_tag: AiTag | None = None,
    prev_mood: str | None = None,
) -> str:
    """Format a deterministic one-line explanation for one Flow pick."""
    cfg = settings or Settings()
    heuristic = flow_energy(track, now=now)
    source_parts = [f"heuristic {heuristic} ({_heuristic_reason(track)})"]
    if fused is not None and fused.energy is not None:
        srcs = "+".join(s.source for s in fused.sources) or "measured"
        source_parts.append(
            f"measured {fused.energy:.0f} ({srcs} conf {fused.confidence:.2f})"
        )
    computed_total = heuristic
    if ai_tag is not None:
        blend = max(0.0, min(1.0, cfg.ai_blend))
        computed_total = max(
            5, min(100, round(blend * ai_tag.energy + (1.0 - blend) * heuristic))
        )
        source_parts.append(f"AI {ai_tag.energy} (blend {blend:g})")

    shown_total = computed_total if final_energy is None else int(final_energy)
    diff = shown_total - target_energy
    cur_mood = ai_tag.mood if ai_tag is not None else None
    m_cost = mood_cost(prev_mood, cur_mood, cfg.ai_mood_cost)

    if track.played_date is not None and now is not None:
        days = max(0, (now - track.played_date).days)
        recency_str = f"played {days}d ago"
    elif track.played_count > 0:
        recency_str = "played (no play date)"
    else:
        recency_str = "never played"
    skip_str = (
        f"{cfg.flow_skip_recent_days}d" if cfg.flow_skip_recent_days > 0 else "off"
    )

    return (
        f"energy {shown_total} | "
        f"sources: {', '.join(source_parts)} | "
        f"target {_fmt_num(target_energy)} (diff {_fmt_num(diff, signed=True)}) | "
        f"mood: {prev_mood or 'none'}->{cur_mood or 'none'} (cost {_fmt_num(m_cost)}) | "
        f"recency: {recency_str} (skip_recent: {skip_str})"
    )


def explain_rediscover_pick(
    track: Track,
    *,
    now: datetime,
    settings: Settings | None = None,
    history_ids: set[str] | frozenset[str] | None = None,
) -> str:
    """Format a deterministic weight/cooldown breakdown for a Rediscover pick."""
    cfg = settings or Settings()
    plays = max(0, track.played_count)
    plays_base = 1.0 if plays == 0 else 1.0 + min(plays, 10) * 0.5
    fav = 3.0 if track.favorited else 1.0
    if track.rating >= 80:
        rating_mult = 2.0
    elif 1 <= track.rating <= 40:
        rating_mult = 0.25
    else:
        rating_mult = 1.0
    skip_div = 1.0 + 0.5 * max(0, track.skipped_count)

    base_date = (
        track.played_date
        if (track.played_count > 0 and track.played_date is not None)
        else track.date_added
    )
    if base_date is not None:
        stale_days = max(1, cfg.stale_days)
        days = max(0.0, (now - base_date).total_seconds() / 86400.0)
        forgotten_mult = min(days / stale_days, 5.0)
    else:
        forgotten_mult = 1.0

    eligible = is_rediscover_eligible(track, now, cfg)
    total = rediscover_weight(track, now, cfg) if eligible else 0.0

    if cfg.rediscover_cooldown_days < 1:
        cooldown_str = "off"
    elif history_ids is not None and track.persistent_id in history_ids:
        cooldown_str = f"{cfg.rediscover_cooldown_days}d active (relaxed)"
    else:
        cooldown_str = f"{cfg.rediscover_cooldown_days}d clear"

    return (
        f"weight {total:.2f}: "
        f"plays_base {plays_base:g} * fav {fav:g} * rating {rating_mult:g} "
        f"/ skip_div {skip_div:g} * forgotten_mult {forgotten_mult:.2f} | "
        f"cooldown: {cooldown_str}"
    )
