"""Stdlib-only terminal UI helpers for SeTeR Shuffle's unified CLI menu.

Provides:
- A compact, read-only status header card for the main terminal menu
  (last daily run result, measured feature coverage from disk, last
  logged iCloud sync note without calling Music.app, and a time-aware
  Deezer API sunset reminder).
- A grouped, box-aligned, searchable 25-option view backed by
  `seter_shuffle.options` (with modified-from-default markers, locked
  env-var badges, compact action key, and actionable error hints).

Safety rules:
- Pure standard library (Python 3.9+).
- Strictly read-only: never modifies, quarantines, or creates files;
  never calls `osascript`, Music.app, or the network.
- ANSI colors are emitted ONLY when `use_color=True` (`--color`), so
  piped and test output stays plain text with zero escape bytes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence, Union

from .options import SCHEMA_BY_KEY, SETTINGS_SCHEMA, options_dir, state_dict
from .state_reports import (
    DAILY_PLIST_LABEL,
    _parse_daily_plist,
    _parse_line_timestamp,
    _resolve_now_datetime,
    format_selfprobe_statuses,
    selfprobe_statuses,
)

# Expected end of Deezer's unauthenticated public API.
DEEZER_SUNSET_MONTH = date(2027, 1, 31)

_VOTING_SOURCES = frozenset({"reccobeats", "apple_preview", "local_file"})
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_TIMESTAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?)")

# Maps each of the 25 options.py keys to:
#   (menu_choice_number, display_label, action_label, unit_suffix)
# Exact choice numbers and labels match run.sh's Options submenu.
OPTION_MENU_META: Mapping[str, tuple[int, str, str, str]] = {
    "ai": (1, "AI tagging for Flow", "Toggle AI tagging", ""),
    "ai_overviews": (
        19,
        "Song overviews for AI",
        "Toggle song overviews for AI tagging",
        "",
    ),
    "ai_blend": (2, "AI blend", "Set AI blend (0.0-1.0)", ""),
    "ai_mood_cost": (3, "AI mood cost", "Set AI mood cost (0-10)", ""),
    "ai_batch_size": (
        20,
        "AI batch size",
        "Set AI batch size (1-50 songs)",
        "songs",
    ),
    "flow_size": (4, "Flow size", "Set Flow size (10-200 songs)", "songs"),
    "flow_pool": (
        5,
        "Flow pool",
        "Set Flow pool (0-1000, 0 = no cap)",
        "songs",
    ),
    "flow_shape": (
        17,
        "Flow shape",
        "Cycle Flow shape (arc/rise/fall/wave)",
        "",
    ),
    "flow_skip_recent": (
        18,
        "Flow skip recent",
        "Set Flow skip recent (0-90 days, 0 = off)",
        "days",
    ),
    "flow_source": (6, "Flow source", "Set Flow source playlist", ""),
    "flow_target": (7, "Flow target", "Set Flow target playlist", ""),
    "artist_spacing": (8, "Artist spacing", "Set artist spacing (1-5)", ""),
    "shuffle_size": (
        21,
        "Shuffle size",
        "Set shuffle size (0-10000, 0 = all songs)",
        "songs",
    ),
    "split_collabs": (9, "Split collabs", "Toggle split collabs", ""),
    "featuring": (
        10,
        '"Feat." counts as same artist',
        'Toggle "feat." counts as same artist',
        "",
    ),
    "rediscover_size": (
        11,
        "Size",
        "Set Rediscover size (5-500 songs)",
        "songs",
    ),
    "rediscover_max": (
        22,
        "Max",
        "Set Rediscover max (5-1000 songs)",
        "songs",
    ),
    "rediscover_max_per_artist": (
        12,
        "Max per artist",
        "Set max per artist (0-10, 0 = no limit)",
        "",
    ),
    "rediscover_cooldown": (
        13,
        "Cooldown",
        "Set Rediscover cooldown (0-90 days, 0 = off)",
        "days",
    ),
    "rediscover_stale": (
        14,
        "Stale after",
        "Set stale after (7-365 days)",
        "days",
    ),
    "dedupe_match": (
        16,
        "Dedupe match",
        "Toggle dedupe match (song/id)",
        "",
    ),
    "probe_max_age": (
        15,
        "Probe max age",
        "Set probe max age (0-40 hours)",
        "hours",
    ),
    "sync_bar": (23, "Post-daily sync bar", "Toggle post-daily sync bar", ""),
    "daily_selfheal": (
        24,
        "Daily job self-heal",
        "Toggle daily job self-heal",
        "",
    ),
    "sync_timeout": (
        25,
        "Sync bar timeout",
        "Set sync bar timeout (60-7200 seconds)",
        "seconds",
    ),
}

_KEY_BY_CHOICE: Mapping[int, str] = {
    meta[0]: key for key, meta in OPTION_MENU_META.items()
}


class _Palette:
    """Minimal ANSI palette that collapses to empty strings when disabled."""

    def __init__(self, enabled: bool) -> None:
        self.reset = "\033[0m" if enabled else ""
        self.bold = "\033[1m" if enabled else ""
        self.dim = "\033[2m" if enabled else ""
        self.red = "\033[31m" if enabled else ""
        self.green = "\033[32m" if enabled else ""
        self.yellow = "\033[33m" if enabled else ""
        self.cyan = "\033[36m" if enabled else ""
        self.bold_cyan = "\033[1;36m" if enabled else ""
        self.bold_green = "\033[1;32m" if enabled else ""
        self.bold_red = "\033[1;31m" if enabled else ""
        self.dim_yellow = "\033[2;33m" if enabled else ""

    def wrap(self, style: str, text: str) -> str:
        if not style:
            return text
        return f"{style}{text}{self.reset}"


def visible_len(text: str) -> int:
    """Character width ignoring ANSI SGR color escape sequences."""
    return len(_ANSI_RE.sub("", text))


def _mini_bar(done: int, total: int, width: int = 10) -> str:
    if total <= 0 or width <= 0:
        return ""
    ratio = max(0.0, min(1.0, done / total))
    filled = int(round(ratio * width))
    return "█" * filled + "░" * (width - filled)


def _box_lines(title: str, rows: Sequence[str], width: int, pal: _Palette) -> list[str]:
    """Wrap plain or ANSI-styled rows in a clean Unicode box card."""
    title_plain = f" {title} " if title else ""
    max_row = max((visible_len(r) for r in rows), default=0)
    inner = max(width - 2, max_row + 2, visible_len(title_plain) + 2)
    if title_plain:
        dashes = max(1, inner - 1 - visible_len(title_plain))
        top = pal.wrap(pal.cyan, "╭─") + pal.wrap(pal.bold, title_plain) + pal.wrap(
            pal.cyan, "─" * dashes + "╮"
        )
    else:
        top = pal.wrap(pal.cyan, "╭" + "─" * inner + "╮")
    out = [top]
    for row in rows:
        pad = max(0, inner - 2 - visible_len(row))
        out.append(
            pal.wrap(pal.cyan, "│")
            + " "
            + row
            + " " * pad
            + " "
            + pal.wrap(pal.cyan, "│")
        )
    out.append(pal.wrap(pal.cyan, "╰" + "─" * inner + "╯"))
    return out


def _tail_lines(path: Path, max_bytes: int = 65536) -> list[str]:
    """Read up to the last `max_bytes` of a UTF-8 log file without loading huge logs."""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
            chunk = handle.read()
    except OSError:
        return []
    lines = chunk.decode("utf-8", errors="replace").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]  # drop partial leading line
    return lines


def _extract_timestamp(line: str) -> str:
    match = _TIMESTAMP_RE.match(line.strip())
    if not match:
        return ""
    return match.group(1)[:16]


@dataclass(frozen=True)
class DailySummary:
    status: str  # "ok" | "failed" | "running" | "blocked" | "missed" | "none"
    summary: str


def read_daily_summary(
    state_dir: Path,
    launchagents_dir: Optional[Path] = None,
    *,
    now: Optional[Union[datetime, float, int]] = None,
    env: Optional[Mapping[str, str]] = None,
) -> DailySummary:
    """Summarize the latest daily run from daily.log without modifying state."""
    source_env = os.environ if env is None else env
    log_path = state_dir / "daily.log"
    plist_hint = ""
    plist_info: dict[str, Any] = {"present": False}
    if launchagents_dir is not None:
        plist = launchagents_dir / f"{DAILY_PLIST_LABEL}.plist"
        if not plist.is_file():
            plist_hint = " (no launchd plist)"
        else:
            plist_info = _parse_daily_plist(plist)

    lines: list[str] = []
    if log_path.is_file():
        lines = _tail_lines(log_path)

    if lines and any("Operation not permitted" in ln for ln in lines[-100:]):
        start_idx_blk = -1
        for i in range(len(lines) - 1, -1, -1):
            if "daily run starting" in lines[i]:
                start_idx_blk = i
                break
        if start_idx_blk != -1:
            when = _extract_timestamp(lines[start_idx_blk]) or "unknown time"
            return DailySummary(
                "blocked",
                f"blocked {when} (Operation not permitted — check TCC/launchd)",
            )
        return DailySummary(
            "blocked",
            "launchd permission error (TCC) — check Full Disk Access",
        )

    def _missed_window() -> Optional[str]:
        if (
            not plist_info.get("present")
            or plist_info.get("hour") is None
            or plist_info.get("minute") is None
        ):
            return None
        now_dt = _resolve_now_datetime(now, source_env)
        today_sched = now_dt.replace(
            hour=plist_info["hour"],
            minute=plist_info["minute"],
            second=0,
            microsecond=0,
        )
        latest_sched = (
            today_sched
            if now_dt >= today_sched
            else today_sched - timedelta(days=1)
        )
        if now_dt < latest_sched + timedelta(minutes=15):
            return None
        window_start = latest_sched - timedelta(minutes=5)
        for ln in lines:
            if "daily run starting" not in ln:
                continue
            ts_dt = _parse_line_timestamp(ln)
            if ts_dt is not None and ts_dt >= window_start:
                return None
        return latest_sched.strftime("%Y-%m-%d %H:%M")

    if not log_path.is_file():
        missed = _missed_window()
        if missed:
            return DailySummary(
                "missed",
                f"MISSED {missed} (no daily log yet) — run `daily-status`",
            )
        return DailySummary("none", f"no daily log yet{plist_hint}")

    if not lines:
        missed = _missed_window()
        if missed:
            return DailySummary(
                "missed",
                f"MISSED {missed} (daily.log empty) — run `daily-status`",
            )
        return DailySummary("none", f"daily.log is empty{plist_hint}")

    start_idx = -1
    for i in range(len(lines) - 1, -1, -1):
        if "daily run starting" in lines[i]:
            start_idx = i
            break

    if start_idx == -1:
        missed = _missed_window()
        if missed:
            return DailySummary(
                "missed",
                f"MISSED {missed} — run `daily-status`",
            )
        return DailySummary("none", f"no run recorded yet{plist_hint}")

    recent = lines[start_idx:]
    when = _extract_timestamp(recent[0]) or "unknown time"
    for line in recent:
        if "DAILY FAILED" in line:
            return DailySummary(
                "failed",
                f"FAILED {when} — run `daily-status` or inspect daily.log",
            )
        if "daily run done" in line:
            missed = _missed_window()
            if missed:
                return DailySummary(
                    "missed",
                    f"MISSED {missed} (last ok {when}) — run `daily-status`",
                )
            return DailySummary("ok", f"ok {when}{plist_hint}")
    return DailySummary(
        "running",
        f"started {when}, no outcome yet{plist_hint}",
    )


@dataclass(frozen=True)
class FeatureCoverage:
    status: str  # "ok" | "empty" | "unreadable"
    voting_count: int = 0
    deezer_count: int = 0
    total_cached: int = 0
    overviews_count: int = 0
    manifest_tracks: Optional[int] = None
    manifest_label: str = ""


def _latest_manifest_info(install_root: Optional[Path]) -> tuple[Optional[int], str]:
    if install_root is None:
        return None, ""
    backups = install_root / "backups"
    if not backups.is_dir():
        return None, ""
    manifests = sorted(
        p for p in backups.glob("library-manifest-*.tsv") if p.is_file()
    )
    if not manifests:
        return None, ""
    newest = manifests[-1]
    label = newest.stem.removeprefix("library-manifest-")
    try:
        with newest.open("r", encoding="utf-8", errors="replace") as handle:
            rows = 0
            for idx, line in enumerate(handle):
                if idx == 0 and line.lower().startswith("persistent_id\t"):
                    continue
                if line.strip():
                    rows += 1
        return rows, label
    except OSError:
        return None, ""


def read_feature_coverage(
    ai_dir: Path, install_root: Optional[Path] = None
) -> FeatureCoverage:
    """Strictly read-only feature & overview cache summary (never quarantines)."""
    overviews_dir = ai_dir / "song-overviews"
    overviews_count = 0
    try:
        with os.scandir(overviews_dir) as it:
            for entry in it:
                if not entry.name.endswith(".txt"):
                    continue
                try:
                    if entry.is_file():
                        overviews_count += 1
                except OSError:
                    continue
    except OSError:
        overviews_count = 0

    manifest_tracks, manifest_label = _latest_manifest_info(install_root)
    cache_path = ai_dir / "song-features.json"
    if not cache_path.is_file():
        return FeatureCoverage(
            status="empty",
            overviews_count=overviews_count,
            manifest_tracks=manifest_tracks,
            manifest_label=manifest_label,
        )

    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return FeatureCoverage(
            status="unreadable",
            overviews_count=overviews_count,
            manifest_tracks=manifest_tracks,
            manifest_label=manifest_label,
        )

    entries = raw.get("entries") if isinstance(raw, dict) else None
    if not isinstance(entries, dict) or raw.get("format") != 1:
        return FeatureCoverage(
            status="unreadable",
            overviews_count=overviews_count,
            manifest_tracks=manifest_tracks,
            manifest_label=manifest_label,
        )

    voting = 0
    deezer = 0
    total = 0
    for entry in entries.values():
        if not isinstance(entry, dict):
            continue
        sources = entry.get("sources")
        if not isinstance(sources, dict):
            continue
        has_voting = any(
            name in _VOTING_SOURCES and isinstance(sources.get(name), dict)
            for name in sources
        )
        has_deezer = isinstance(sources.get("deezer"), dict)
        if has_voting:
            voting += 1
        if has_deezer:
            deezer += 1
        if has_voting or has_deezer:
            total += 1

    return FeatureCoverage(
        status="ok",
        voting_count=voting,
        deezer_count=deezer,
        total_cached=total,
        overviews_count=overviews_count,
        manifest_tracks=manifest_tracks,
        manifest_label=manifest_label,
    )


def read_last_sync_summary(state_dir: Path) -> str:
    """Read the last logged sync note from run.log/daily.log (never calls Music)."""
    best_ts = ""
    best_text = ""
    for filename in ("daily.log", "run.log"):
        path = state_dir / filename
        if not path.is_file():
            continue
        for line in reversed(_tail_lines(path)):
            lower = line.lower()
            if (
                "queue empty" in lower
                or ("pending" in lower and ("sync" in lower or "icloud" in lower or "upload" in lower))
                or "icloud sync" in lower
            ):
                if "sync-status (no music changes)" in lower or "sync-status done" in lower:
                    continue
                ts = _extract_timestamp(line)
                clean = re.sub(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?\s*", "", line.strip())
                if len(clean) > 46:
                    clean = clean[:43] + "..."
                if ts >= best_ts:
                    best_ts = ts
                    best_text = f"last logged {ts}: {clean}" if ts else f"last logged: {clean}"
                break
    return best_text or "on-demand (option 10; never auto-polls Music)"


def deezer_reminder(today: Optional[date] = None) -> tuple[str, str]:
    """Return (level, text) reminder about Deezer's unauthenticated API sunset."""
    now = date.today() if today is None else today
    if now <= DEEZER_SUNSET_MONTH:
        days_left = (DEEZER_SUNSET_MONTH - now).days
        return (
            "warn",
            f"unauth API ends Jan 2027 (~{days_left}d) — backfill via 9 > 5",
        )
    return (
        "dim",
        "unauth API expected sunset (Jan 2027); cached panel data stays",
    )


def render_status_header(
    state_dir: Path,
    ai_dir: Path,
    install_root: Optional[Path] = None,
    *,
    launchagents_dir: Optional[Path] = None,
    use_color: bool = False,
    today: Optional[date] = None,
    width: int = 78,
) -> str:
    """Render the compact terminal menu status dashboard card."""
    pal = _Palette(use_color)
    daily = read_daily_summary(state_dir, launchagents_dir=launchagents_dir)
    if daily.status == "ok":
        daily_val = pal.wrap(pal.bold_green, daily.summary)
    elif daily.status in ("failed", "blocked", "missed"):
        daily_val = pal.wrap(pal.bold_red, daily.summary)
    elif daily.status == "running":
        daily_val = pal.wrap(pal.yellow, daily.summary)
    else:
        daily_val = pal.wrap(pal.dim, daily.summary)

    cov = read_feature_coverage(ai_dir, install_root=install_root)
    if cov.status == "unreadable":
        feat_val = pal.wrap(
            pal.bold_red,
            "song-features.json unreadable (not modified; inspect or re-fetch)",
        )
    elif cov.status == "empty":
        extra = f" · overviews {cov.overviews_count}" if cov.overviews_count else ""
        feat_val = pal.wrap(pal.dim, f"no cached features yet{extra}")
    elif cov.manifest_tracks and cov.manifest_tracks > 0:
        pct = min(100.0, 100.0 * cov.voting_count / cov.manifest_tracks)
        bar = _mini_bar(cov.voting_count, cov.manifest_tracks, width=10)
        parts = [
            f"{bar} {cov.voting_count}/{cov.manifest_tracks} ({pct:.0f}%)",
        ]
        if cov.deezer_count:
            parts.append(f"dz {cov.deezer_count}")
        if cov.overviews_count:
            parts.append(f"ov {cov.overviews_count}")
        feat_val = " · ".join(parts)
    else:
        parts = [f"{cov.voting_count} energy-cached"]
        if cov.deezer_count:
            parts.append(f"dz {cov.deezer_count}")
        if cov.overviews_count:
            parts.append(f"ov {cov.overviews_count}")
        feat_val = " · ".join(parts)

    sync_val = read_last_sync_summary(state_dir)
    dz_level, dz_text = deezer_reminder(today=today)
    dz_val = (
        pal.wrap(pal.yellow, dz_text)
        if dz_level == "warn"
        else pal.wrap(pal.dim, dz_text)
    )

    rows = [
        f"{pal.wrap(pal.bold, 'Daily   ')} {daily_val}",
        f"{pal.wrap(pal.bold, 'Features')} {feat_val}",
        f"{pal.wrap(pal.bold, 'Sync    ')} {sync_val}",
        f"{pal.wrap(pal.bold, 'Deezer  ')} {dz_val}",
    ]
    return "\n".join(_box_lines("Status", rows, width=width, pal=pal)) + "\n"


def _format_option_value(spec: Mapping[str, Any], value: Any, unit: str) -> str:
    kind = spec["kind"]
    if kind == "toggle":
        return "ON" if value else "OFF"
    if spec["key"] == "flow_source" and value == "library":
        return "Whole library"
    text = str(value)
    if unit:
        return f"{text} {unit}"
    return text


def _values_equal(default: Any, current: Any) -> bool:
    if isinstance(default, bool) or isinstance(current, bool):
        return bool(default) is bool(current)
    if isinstance(default, (int, float)) and isinstance(current, (int, float)):
        return float(default) == float(current)
    return str(default) == str(current)


def filter_option_keys(query: str) -> list[str]:
    """Return schema keys matching a case-insensitive keyword filter."""
    needle = query.strip().lower()
    if not needle:
        return [spec["key"] for spec in SETTINGS_SCHEMA]
    out: list[str] = []
    for spec in SETTINGS_SCHEMA:
        key = spec["key"]
        choice, display_label, action_label, _unit = OPTION_MENU_META[key]
        haystack = " ".join(
            [
                str(choice),
                key,
                spec["group"],
                spec["label"],
                display_label,
                action_label,
                spec["desc"],
                spec["env_var"],
            ]
        ).lower()
        if needle in haystack:
            out.append(key)
    return out


def default_reset_arg(key: str) -> str:
    """Return the CLI setter argument corresponding to a setting's default."""
    spec = SCHEMA_BY_KEY[key]
    default = spec["default"]
    if key == "featuring":
        return "1" if default else "0"
    if spec["kind"] == "toggle":
        return "on" if default else "off"
    return str(default)


def reset_info_for_choice(choice: str) -> Optional[tuple[int, str, str, str, str]]:
    """Return (choice_num, key, reset_arg, label, env_var) or None if invalid."""
    raw = choice.strip()
    if not raw.isascii() or not raw.isdigit():
        return None
    num = int(raw)
    key = _KEY_BY_CHOICE.get(num)
    if key is None:
        return None
    spec = SCHEMA_BY_KEY[key]
    _c, display_label, _act, _unit = OPTION_MENU_META[key]
    return num, key, default_reset_arg(key), display_label, spec["env_var"]


def explain_option(choice_or_key: str) -> Optional[str]:
    """Return a readable explanation of one setting from SETTINGS_SCHEMA."""
    raw = (choice_or_key or "").strip()
    if not raw:
        return None
    key: Optional[str] = None
    if raw.isascii() and raw.isdigit():
        key = _KEY_BY_CHOICE.get(int(raw))
    elif raw in SCHEMA_BY_KEY:
        key = raw
    else:
        lowered = raw.lower()
        for candidate in SCHEMA_BY_KEY:
            if candidate.lower() == lowered:
                key = candidate
                break
    if key is None:
        return None
    spec = SCHEMA_BY_KEY[key]
    choice, display_label, _act, unit = OPTION_MENU_META[key]
    default_txt = _format_option_value(spec, spec["default"], unit)
    lines = [
        f"Option #{choice} — {display_label} ({key})",
        f"  {spec['desc']}",
        f"  Default: {default_txt} · Env var: {spec['env_var']}",
    ]
    if spec["kind"] == "number":
        lines.append(f"  Allowed range: {spec['min']}..{spec['max']}")
    elif spec["kind"] == "enum":
        lines.append("  Choices: " + ", ".join(spec["choices"]))
    return "\n".join(lines)


def _default_state_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("SETER_STATE_DIR")
    if raw:
        return Path(raw)
    home = env.get("HOME") or str(Path.home())
    return Path(home) / "Library" / "Logs" / "seter-shuffle-python"


def _default_launchagents_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("SETER_LAUNCHAGENTS_DIR")
    if raw:
        return Path(raw)
    home = env.get("HOME") or str(Path.home())
    return Path(home) / "Library" / "LaunchAgents"


def render_options_panel(
    directory: Optional[Path] = None,
    env: Optional[Mapping[str, str]] = None,
    *,
    query: str = "",
    use_color: bool = False,
    width: int = 78,
    show_actions: bool = True,
    state_dir: Optional[Path] = None,
    launchagents_dir: Optional[Path] = None,
    show_selfprobe: bool = True,
    now: Optional[Union[datetime, float, int]] = None,
) -> str:
    """Render the grouped, searchable 25-option box table + compact action key."""
    pal = _Palette(use_color)
    source_env = os.environ if env is None else env
    base_dir = options_dir(source_env) if directory is None else directory
    state = state_dict(base_dir, source_env)
    by_key = {entry["key"]: entry for entry in state["settings"]}

    total_count = len(SETTINGS_SCHEMA)
    modified_count = sum(
        1
        for spec in SETTINGS_SCHEMA
        if not _values_equal(spec["default"], by_key[spec["key"]]["value"])
    )
    locked_count = sum(
        1 for spec in SETTINGS_SCHEMA if by_key[spec["key"]]["env_locked"]
    )
    matched_keys = set(filter_option_keys(query))

    if query.strip():
        title = f'Options — filter "{query.strip()}" ({len(matched_keys)}/{total_count})'
    else:
        title = (
            f"Options ({total_count} settings · "
            f"{modified_count} modified · {locked_count} env-locked)"
        )

    rows: list[str] = []
    if not matched_keys:
        rows.append(
            pal.wrap(
                pal.yellow,
                f'No settings matched "{query.strip()}". Type "a" to show all 25.',
            )
        )
    else:
        last_group = ""
        for spec in SETTINGS_SCHEMA:
            key = spec["key"]
            if key not in matched_keys:
                continue
            group = spec["group"]
            if group != last_group:
                if rows:
                    rows.append("")
                rows.append(pal.wrap(pal.bold, group))
                last_group = group

            choice, label, _action_label, unit = OPTION_MENU_META[key]
            entry = by_key[key]
            val = entry["value"]
            val_text = _format_option_value(spec, val, unit)
            if spec["kind"] == "toggle":
                styled_val = pal.wrap(pal.bold_green if val else pal.dim, val_text)
            else:
                styled_val = pal.wrap(pal.cyan, val_text)

            badges: list[str] = []
            if not _values_equal(spec["default"], val):
                def_text = _format_option_value(spec, spec["default"], unit)
                badges.append(pal.wrap(pal.yellow, f"* (default {def_text})"))
            if entry["env_locked"]:
                env_var = entry["env_var"]
                env_val = entry.get("env_value", "")
                badges.append(
                    pal.wrap(pal.dim_yellow, f"[ENV: {env_var}={env_val}]")
                )

            prefix = pal.wrap(pal.bold_cyan, f"{choice:>2})")
            line = f"{prefix} {label}: {styled_val}"
            if badges:
                line = f"{line}  {' '.join(badges)}"
            rows.append(line)

        rows.append("")
        rows.append(
            pal.wrap(
                pal.dim,
                "(AI tagging needs sudo fm license once + ai-selftest before Flow uses it.)",
            )
        )

    if show_selfprobe and not query.strip():
        resolved_state = (
            state_dir if state_dir is not None else _default_state_dir(source_env)
        )
        resolved_agents = (
            launchagents_dir
            if launchagents_dir is not None
            else _default_launchagents_dir(source_env)
        )
        statuses = selfprobe_statuses(
            resolved_state,
            base_dir,
            resolved_agents,
            now=now,
            env=source_env,
        )
        if statuses:
            rows.append("")
            rows.append(pal.wrap(pal.bold, "Sort-mapping (selfprobe)"))
            for sline in format_selfprobe_statuses(statuses, use_color=use_color):
                rows.append("  " + sline)

    lines = _box_lines(title, rows, width=width, pal=pal)

    if show_actions:
        lines.append("")
        action_items = sorted(
            (meta[0], meta[2]) for meta in OPTION_MENU_META.values()
        )
        formatted = [f"  {num}) {act}" for num, act in action_items]
        if width >= 100:
            half = (len(formatted) + 1) // 2
            col_w = max(visible_len(item) for item in formatted[:half]) + 2
            for i in range(half):
                left = formatted[i]
                right = formatted[i + half] if i + half < len(formatted) else ""
                row_text = (
                    f"{left:<{col_w}}{right}" if right else left
                )
                lines.append(pal.wrap(pal.bold_cyan, row_text))
        else:
            for item in formatted:
                lines.append(pal.wrap(pal.bold_cyan, item))
        lines.append(
            pal.wrap(
                pal.dim,
                "  f <word> filter · a show all · r <#> reset default · ? <#> explain option",
            )
        )
        lines.append(
            pal.wrap(
                pal.bold_cyan,
                "  p) Probe sort-mapping (one or all yellow/red)",
            )
        )
        lines.append(pal.wrap(pal.bold_cyan, "  0) Back"))

    return "\n".join(lines) + "\n"


def _default_terminal_width() -> int:
    try:
        cols = shutil.get_terminal_size((78, 24)).columns
    except OSError:
        cols = 78
    return max(60, min(cols, 120))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.terminal_ui",
        description="Read-only terminal UI helpers for SeTeR Shuffle.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_hdr = sub.add_parser("header", help="render main-menu status header box")
    p_hdr.add_argument("--color", action="store_true")
    p_hdr.add_argument("--state-dir", default="")
    p_hdr.add_argument("--ai-dir", default="")
    p_hdr.add_argument("--root", default="")
    p_hdr.add_argument("--launchagents-dir", default="")
    p_hdr.add_argument("--width", type=int, default=78)

    p_opt = sub.add_parser("options", help="render grouped 25-option box table")
    p_opt.add_argument("--color", action="store_true")
    p_opt.add_argument("--filter", dest="query", default="")
    p_opt.add_argument("--width", type=int, default=0)
    p_opt.add_argument("--no-actions", action="store_true")
    p_opt.add_argument("--state-dir", default="")
    p_opt.add_argument("--launchagents-dir", default="")

    p_rst = sub.add_parser("reset-default", help="lookup default reset metadata")
    p_rst.add_argument("choice")

    p_exp = sub.add_parser("explain", help="explain one option from schema")
    p_exp.add_argument("choice")

    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.cmd == "header":
        home = Path(os.environ.get("HOME") or str(Path.home()))
        state_dir = (
            Path(args.state_dir)
            if args.state_dir
            else Path(
                os.environ.get("SETER_STATE_DIR")
                or (home / "Library" / "Logs" / "seter-shuffle-python")
            )
        )
        ai_dir = Path(args.ai_dir) if args.ai_dir else options_dir()
        root = Path(args.root) if args.root else None
        launchagents = (
            Path(args.launchagents_dir)
            if args.launchagents_dir
            else Path(
                os.environ.get("SETER_LAUNCHAGENTS_DIR")
                or (home / "Library" / "LaunchAgents")
            )
        )
        width = max(60, min(args.width, 120))
        sys.stdout.write(
            render_status_header(
                state_dir,
                ai_dir,
                root,
                launchagents_dir=launchagents,
                use_color=args.color,
                width=width,
            )
        )
        return 0

    if args.cmd == "options":
        width = (
            max(60, min(args.width, 120))
            if args.width > 0
            else _default_terminal_width()
        )
        sdir = Path(args.state_dir) if args.state_dir else None
        adir = Path(args.launchagents_dir) if args.launchagents_dir else None
        sys.stdout.write(
            render_options_panel(
                query=args.query,
                use_color=args.color,
                width=width,
                show_actions=not args.no_actions,
                state_dir=sdir,
                launchagents_dir=adir,
            )
        )
        return 0

    if args.cmd == "reset-default":
        info = reset_info_for_choice(args.choice)
        if info is None:
            print(
                f"invalid option number: {args.choice}. "
                "Try a number from 1 to 25 (or f <word> to search).",
                file=sys.stderr,
            )
            return 1
        num, key, reset_arg, label, env_var = info
        print(f"{num}\t{key}\t{reset_arg}\t{label}\t{env_var}")
        return 0

    if args.cmd == "explain":
        text = explain_option(args.choice)
        if text is None:
            print(
                f"unknown option: {args.choice}. Try a number from 1 to 25.",
                file=sys.stderr,
            )
            return 1
        print(text)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
