"""Read-only state, backup, daily-health, and selfprobe status reports.

Replaces fragile Bash 3.2 parsing in `run.sh` (`backups` and
`daily-status`) and provides the read-only `selfprobe` health summary
for the terminal Options panel.

Safety rules:
- Pure standard library (Python 3.9+).
- Strictly read-only: never instantiates `FeatureStore` or `TagCache`,
  never modifies, creates, or renames files, and never calls Music.app.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence, Union

from .options import get_option_value, options_dir

DAILY_PLIST_LABEL = "com.seter.python.daily"
DEFAULT_DAILY_PLAYLIST = "My New Sandwich Recipe"
REDISCOVER_PLAYLIST = "SeTeR Rediscover"

MAPPING_TTL_SECONDS = 48 * 3600
MAPPING_YELLOW_SECONDS = 12 * 3600

_TIMESTAMP_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?)"
)
_BACKUP_NAME_RE = re.compile(r"^backup-(.+)-([0-9a-f]{12}|nohash)$")
_EXACT_REV_QUOTED_RE = re.compile(r'verification failed for "([^"]+)"')
_EXACT_REV_SELFPROBE_RE = re.compile(r"selfprobe '([^']+)'")
_EXACT_REV_TARGET_RE = re.compile(r"for target '([^']+)'")


def _safe_playlist_slug(name: str) -> str:
    return (
        name.replace("\n", "_")
        .replace("\r", "_")
        .replace(" ", "_")
        .replace("/", "_")
    )


def _name_digest(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]


def backup_path_for(state_dir: Path, playlist: str) -> Path:
    safe = _safe_playlist_slug(playlist)
    digest = _name_digest(playlist)
    return state_dir / f"backup-{safe}-{digest}.txt"


def mapping_file_for(state_dir: Path, playlist: str) -> Path:
    safe = _safe_playlist_slug(playlist)
    digest = _name_digest(playlist)
    return state_dir / f"sort-mapping-{safe}-{digest}.txt"


def _tail_lines(path: Path, max_bytes: int = 262144) -> list[str]:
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
        lines = lines[1:]
    return lines


def _parse_timestamp_str(raw: str) -> Optional[datetime]:
    text = raw.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_line_timestamp(line: str) -> Optional[datetime]:
    match = _TIMESTAMP_LINE_RE.match(line.strip())
    if not match:
        return None
    return _parse_timestamp_str(match.group(1))


def _resolve_now_datetime(
    now: Optional[Union[datetime, float, int]],
    env: Mapping[str, str],
) -> datetime:
    if isinstance(now, datetime):
        if now.tzinfo is not None:
            return now.astimezone().replace(tzinfo=None)
        return now
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(float(now))
    env_now = env.get("SETER_STATUS_NOW", "").strip()
    if env_now:
        try:
            parsed = datetime.fromisoformat(env_now)
            if parsed.tzinfo is not None:
                return parsed.astimezone().replace(tzinfo=None)
            return parsed
        except ValueError:
            pass
    return datetime.now()


def _resolve_now_epoch(
    now: Optional[Union[datetime, float, int]],
    env: Mapping[str, str],
) -> float:
    if isinstance(now, (int, float)) and not isinstance(now, bool):
        return float(now)
    if isinstance(now, datetime):
        return now.timestamp()
    env_now = env.get("SETER_STATUS_NOW", "").strip()
    if env_now:
        try:
            parsed = datetime.fromisoformat(env_now)
            return parsed.timestamp()
        except ValueError:
            pass
    return time.time()


def _describe_backup_file(path: Path, label: str) -> str:
    if not path.is_file():
        return f"  {label}: none"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        count = sum(1 for line in text.splitlines() if line)
    except OSError:
        count = 0
    try:
        when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        when = "unknown"
    noun = "1 song" if count == 1 else f"{count} songs"
    return f"  {label}: {noun}, {when}, {path}"


def backups_report(state_dir: Path, playlist: Optional[str] = None) -> list[str]:
    """Return read-only backup listing lines matching `run.sh backups`."""
    if playlist:
        backup = backup_path_for(state_dir, playlist)
        lines = [
            f"backups for {playlist}:",
            _describe_backup_file(backup, "main"),
            _describe_backup_file(
                backup.with_name(backup.name + ".prev"), "previous"
            ),
            _describe_backup_file(
                backup.with_name(backup.name + ".pre-undo"), "pre-undo snapshot"
            ),
            _describe_backup_file(
                backup.with_name(backup.name + ".fix-snapshot"),
                "pre-restore snapshot",
            ),
        ]
        snaps: list[tuple[int, str, Path]] = []
        if state_dir.is_dir():
            for snap in state_dir.glob(f"{backup.name}.run-*.txt"):
                if not snap.is_file():
                    continue
                try:
                    mtime_ns = snap.stat().st_mtime_ns
                except OSError:
                    mtime_ns = 0
                snaps.append((mtime_ns, snap.name, snap))
        snaps.sort(key=lambda item: (item[0], item[1]), reverse=True)
        if not snaps:
            lines.append("  run snapshots: none")
        else:
            for _, _, snap_path in snaps[:10]:
                lines.append(_describe_backup_file(snap_path, "run snapshot"))
            if len(snaps) > 10:
                lines.append(f"  ... and {len(snaps) - 10} older run snapshots")
        return lines

    lines = [f"backups in {state_dir}:"]
    entries: list[tuple[int, str, Path]] = []
    if state_dir.is_dir():
        for item in state_dir.glob("backup-*.txt"):
            if not item.is_file():
                continue
            try:
                mtime_ns = item.stat().st_mtime_ns
            except OSError:
                mtime_ns = 0
            entries.append((mtime_ns, item.name, item))
    entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
    if not entries:
        lines.append("  none")
    else:
        for _, _, path in entries[:20]:
            lines.append(_describe_backup_file(path, path.name))
        if len(entries) > 20:
            lines.append(f"  ... and {len(entries) - 20} more")
    return lines


def _parse_daily_plist(plist_path: Path) -> dict[str, Any]:
    if not plist_path.is_file():
        return {"present": False}
    info: dict[str, Any] = {
        "present": True,
        "hour": None,
        "minute": None,
        "launcher": "unknown",
        "script": "unknown",
        "playlist": "unknown",
    }
    try:
        with plist_path.open("rb") as handle:
            data = plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return info
    if not isinstance(data, dict):
        return info

    prog_args = data.get("ProgramArguments")
    if isinstance(prog_args, list):
        str_args = [str(a) for a in prog_args if isinstance(a, str)]
        if str_args:
            info["launcher"] = str_args[0]
            info["playlist"] = str_args[-1]
            for arg in str_args:
                if arg.endswith("daily.sh"):
                    info["script"] = arg
                    break

    cal = data.get("StartCalendarInterval")
    if isinstance(cal, dict):
        hour = cal.get("Hour")
        minute = cal.get("Minute")
        if isinstance(hour, int) and not isinstance(hour, bool) and 0 <= hour <= 23:
            info["hour"] = hour
        if (
            isinstance(minute, int)
            and not isinstance(minute, bool)
            and 0 <= minute <= 59
        ):
            info["minute"] = minute
    return info


def _check_launchctl(
    launchctl_bin: str,
) -> tuple[str, str]:
    resolved = shutil.which(launchctl_bin)
    if not resolved:
        return "cannot check on this system (no launchctl)", "unknown"
    try:
        proc = subprocess.run(
            [resolved, "list"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "cannot check on this system (launchctl list failed)", "unknown"
    if proc.returncode != 0:
        return "cannot check on this system (launchctl list failed)", "unknown"
    if DAILY_PLIST_LABEL in proc.stdout:
        return "yes", "yes"
    return "no", "no"


def _newest_manifest_label(install_root: Optional[Path]) -> str:
    if install_root is None:
        return "none"
    backups_dir = install_root / "backups"
    if not backups_dir.is_dir():
        return "none"
    manifests = sorted(
        p for p in backups_dir.glob("library-manifest-*.tsv") if p.is_file()
    )
    if not manifests:
        return "none"
    stem = manifests[-1].stem
    if stem.startswith("library-manifest-"):
        return stem[len("library-manifest-") :]
    return stem


def daily_status_report(
    state_dir: Path,
    ai_dir: Path,
    install_root: Optional[Path] = None,
    launchagents_dir: Optional[Path] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    now: Optional[Union[datetime, float, int]] = None,
    launchctl_bin: Optional[str] = None,
) -> list[str]:
    """Return read-only daily health status lines (always non-fatal)."""
    source_env = os.environ if env is None else env
    home = Path(source_env.get("HOME") or str(Path.home()))
    agents_dir = (
        launchagents_dir
        if launchagents_dir is not None
        else Path(
            source_env.get("SETER_LAUNCHAGENTS_DIR")
            or (home / "Library" / "LaunchAgents")
        )
    )
    plist_path = agents_dir / f"{DAILY_PLIST_LABEL}.plist"
    plist_info = _parse_daily_plist(plist_path)

    lines: list[str] = [
        f"install dir: {install_root}" if install_root is not None else "install dir: unknown",
        f"daily plist: {plist_path}",
    ]

    if plist_info["present"]:
        hour = plist_info["hour"]
        minute = plist_info["minute"]
        h_str = str(hour) if hour is not None else "?"
        m_str = f"{minute:02d}" if minute is not None else "?"
        launcher = plist_info["launcher"]
        lines.append("daily plist: present")
        lines.append(f"daily schedule: {h_str}:{m_str}")
        lines.append(f"daily launcher: {launcher}")
        if launcher == "/bin/bash":
            lines.append(
                "WARNING: daily plist uses /bin/bash directly; macOS launchd TCC "
                "may block ~/Documents/ with Operation not permitted — re-run "
                "bash setup-python.sh --force to use SeTeR Shuffle Daily.app"
            )
        lines.append(f"daily script: {plist_info['script']}")
        lines.append(f"daily playlist: {plist_info['playlist']}")
    else:
        lines.append("daily plist: missing (no daily job installed)")
        lines.append("daily schedule: unknown")
        lines.append("daily launcher: unknown")
        lines.append("daily script: unknown")
        lines.append("daily playlist: unknown")

    ctl_bin = launchctl_bin or source_env.get("SETER_LAUNCHCTL_BIN") or "launchctl"
    loaded_msg, loaded_state = _check_launchctl(ctl_bin)
    lines.append(f"daily job loaded: {loaded_msg}")

    daily_log = state_dir / "daily.log"
    log_lines: list[str] = []
    start_indices: list[int] = []
    if not daily_log.is_file():
        lines.append("last daily run: no daily log yet")
        lines.append("last daily outcome: unknown")
    else:
        log_lines = _tail_lines(daily_log)
        for idx, line in enumerate(log_lines):
            if "daily run starting" in line:
                start_indices.append(idx)
        if not start_indices:
            lines.append(f"last daily run: no daily run recorded in {daily_log}")
            lines.append("last daily outcome: unknown")
        else:
            last_start_idx = start_indices[-1]
            lines.append(f"last daily run: {log_lines[last_start_idx]}")
            outcome_line = ""
            for line in log_lines[last_start_idx:]:
                if "DAILY FAILED" in line or "daily run done" in line:
                    outcome_line = line
                    break
            if not outcome_line:
                lines.append(
                    "last daily outcome: unknown (no outcome recorded after the last start; "
                    "the run may still be in progress)"
                )
            elif "DAILY FAILED" in outcome_line:
                lines.append(f"last daily outcome: {outcome_line}")
            else:
                lines.append("last daily outcome: done")

    if log_lines and any("Operation not permitted" in ln for ln in log_lines[-100:]):
        lines.append(
            "ALERT: daily run blocked by macOS permissions (Operation not permitted) "
            "— grant Files & Folders / Full Disk Access or re-run setup-python.sh "
            "to use SeTeR Shuffle Daily.app"
        )

    if (
        plist_info["present"]
        and plist_info["hour"] is not None
        and plist_info["minute"] is not None
    ):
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
        if now_dt >= latest_sched + timedelta(minutes=15):
            window_start = latest_sched - timedelta(minutes=5)
            ran_recently = False
            for idx in start_indices:
                ts_dt = _parse_line_timestamp(log_lines[idx])
                if ts_dt is not None and ts_dt >= window_start:
                    ran_recently = True
                    break
            if not ran_recently:
                sched_str = latest_sched.strftime("%Y-%m-%d %H:%M")
                lines.append(
                    f"ALERT: last scheduled daily run ({sched_str}) was missed "
                    f"(daily job loaded: {loaded_state})"
                )

    marker = ai_dir / "ai-enabled"
    if marker.is_file():
        lines.append(f"AI marker: present ({marker})")
    else:
        lines.append("AI marker: absent")

    seter_ai_val = source_env.get("SETER_AI", "")
    lines.append(f"SETER_AI: {seter_ai_val}" if seter_ai_val else "SETER_AI: unset")

    ai_on = bool(get_option_value("ai", ai_dir, source_env))
    lines.append(f"AI tagging for Flow: {'on' if ai_on else 'off'}")

    manifest_label = _newest_manifest_label(install_root)
    lines.append(f"newest library manifest: {manifest_label}")
    return lines


def _discover_tracked_targets(
    state_dir: Path,
    ai_dir: Path,
    agents_dir: Path,
    env: Mapping[str, str],
) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()

    def add_target(name: str) -> None:
        cleaned = name.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            targets.append(cleaned)

    plist_info = _parse_daily_plist(agents_dir / f"{DAILY_PLIST_LABEL}.plist")
    daily_pl = plist_info.get("playlist")
    if isinstance(daily_pl, str) and daily_pl and daily_pl != "unknown":
        add_target(daily_pl)
    else:
        add_target(DEFAULT_DAILY_PLAYLIST)

    add_target(REDISCOVER_PLAYLIST)

    flow_target = str(get_option_value("flow_target", ai_dir, env) or "SeTeR Flow")
    add_target(flow_target)

    if state_dir.is_dir():
        for map_path in sorted(state_dir.glob("sort-mapping-*.txt")):
            if not map_path.is_file():
                continue
            try:
                for line in map_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("TARGET: "):
                        add_target(line[len("TARGET: ") :])
                        break
            except OSError:
                continue

        known_slug_digests = {
            (_safe_playlist_slug(t), _name_digest(t)) for t in targets
        }
        for backup_path in sorted(state_dir.glob("backup-*.txt")):
            if not backup_path.is_file():
                continue
            match = _BACKUP_NAME_RE.match(backup_path.stem)
            if not match:
                continue
            safe, digest = match.group(1), match.group(2)
            if (safe, digest) in known_slug_digests:
                continue
            spaced = safe.replace("_", " ")
            if _name_digest(spaced) == digest:
                add_target(spaced)
                known_slug_digests.add((safe, digest))
            elif _name_digest(safe) == digest:
                add_target(safe)
                known_slug_digests.add((safe, digest))

    return targets


def _scan_exact_reverse_logs(
    state_dir: Path,
    known_targets: Sequence[str],
) -> dict[str, float]:
    """Scan run.log and daily.log for EXACT REVERSE verification errors.

    `bridge/apply-order.applescript` emits `EXACT REVERSE` error lines without a
    leading timestamp, enclosed between `STEP:` and `GATE FAILED:` `log()` lines.
    Track the most recent enclosing timestamp so untimestamped error lines are
    still compared accurately against the target's recorded mapping timestamp.
    """
    latest: dict[str, float] = {}
    for filename in ("run.log", "daily.log"):
        path = state_dir / filename
        if not path.is_file():
            continue
        enclosing_ts: Optional[float] = None
        for line in _tail_lines(path):
            line_dt = _parse_line_timestamp(line)
            if line_dt is not None:
                enclosing_ts = line_dt.timestamp()
            if "EXACT REVERSE" not in line:
                continue
            event_ts = line_dt.timestamp() if line_dt is not None else enclosing_ts
            if event_ts is None:
                continue
            target: Optional[str] = None
            for pattern in (
                _EXACT_REV_QUOTED_RE,
                _EXACT_REV_SELFPROBE_RE,
                _EXACT_REV_TARGET_RE,
            ):
                m = pattern.search(line)
                if m:
                    target = m.group(1)
                    break
            if target is None:
                for cand in known_targets:
                    if f'"{cand}"' in line or f"'{cand}'" in line:
                        target = cand
                        break
            if target is not None:
                prev = latest.get(target)
                if prev is None or event_ts > prev:
                    latest[target] = event_ts
    return latest


def _read_mapping_fields(map_path: Path) -> dict[str, str]:
    fields: dict[str, str] = {}
    try:
        lines = map_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return fields
    for line in lines:
        for key in ("MAPPING", "THROWAWAY", "TARGET", "SORT", "TIMESTAMP"):
            prefix = f"{key}: "
            if line.startswith(prefix) and key not in fields:
                fields[key] = line[len(prefix) :].strip()
    return fields


def selfprobe_statuses(
    state_dir: Path,
    ai_dir: Path,
    launchagents_dir: Optional[Path] = None,
    now: Optional[Union[datetime, float, int]] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
) -> list[dict[str, Any]]:
    """Classify each tracked playlist's selfprobe mapping as green/yellow/red."""
    source_env = os.environ if env is None else env
    home = Path(source_env.get("HOME") or str(Path.home()))
    agents_dir = (
        launchagents_dir
        if launchagents_dir is not None
        else Path(
            source_env.get("SETER_LAUNCHAGENTS_DIR")
            or (home / "Library" / "LaunchAgents")
        )
    )
    now_ts = _resolve_now_epoch(now, source_env)
    targets = _discover_tracked_targets(state_dir, ai_dir, agents_dir, source_env)
    exact_reverses = _scan_exact_reverse_logs(state_dir, targets)

    results: list[dict[str, Any]] = []
    for target in targets:
        map_path = mapping_file_for(state_dir, target)
        if not map_path.is_file():
            results.append(
                {
                    "target": target,
                    "status": "red",
                    "mapping": "none",
                    "age_seconds": None,
                    "remaining_seconds": 0,
                    "sort_label": "",
                    "reason": "missing",
                }
            )
            continue

        fields = _read_mapping_fields(map_path)
        mapping_val = fields.get("MAPPING", "")
        recorded_target = fields.get("TARGET", "")
        sort_label = fields.get("SORT", "")
        ts_raw = fields.get("TIMESTAMP", "")

        valid_ts = ts_raw.isascii() and ts_raw.isdigit()
        if (
            mapping_val not in ("forward", "reversed")
            or recorded_target != target
            or not sort_label
            or not valid_ts
        ):
            results.append(
                {
                    "target": target,
                    "status": "red",
                    "mapping": mapping_val if mapping_val else "invalid",
                    "age_seconds": None,
                    "remaining_seconds": 0,
                    "sort_label": sort_label,
                    "reason": "invalid",
                }
            )
            continue

        ts_val = int(ts_raw)
        age = max(0, int(now_ts - ts_val))
        remaining = max(0, MAPPING_TTL_SECONDS - age)
        rev_ts = exact_reverses.get(target)
        if rev_ts is not None and rev_ts > ts_val:
            status = "red"
            reason = "exact-reverse mismatch in log"
        elif age > MAPPING_TTL_SECONDS:
            status = "red"
            reason = "expired"
        elif remaining <= MAPPING_YELLOW_SECONDS:
            status = "yellow"
            reason = "expiring soon"
        else:
            status = "green"
            reason = "fresh"

        results.append(
            {
                "target": target,
                "status": status,
                "mapping": mapping_val,
                "age_seconds": age,
                "remaining_seconds": remaining,
                "sort_label": sort_label,
                "reason": reason,
            }
        )
    return results


def _format_duration_compact(seconds: Optional[int]) -> str:
    if seconds is None:
        return "?"
    if seconds < 3600:
        mins = max(0, seconds // 60)
        return f"{mins}m"
    hours = seconds // 3600
    return f"{hours}h"


def format_selfprobe_statuses(
    statuses: Sequence[Mapping[str, Any]],
    use_color: bool = False,
) -> list[str]:
    """Format selfprobe status dicts into compact human-readable lines."""
    if use_color:
        colors = {
            "green": "\033[1;32m",
            "yellow": "\033[33m",
            "red": "\033[1;31m",
        }
        reset = "\033[0m"
    else:
        colors = {}
        reset = ""

    out: list[str] = []
    for row in statuses:
        status = str(row.get("status", "red")).lower()
        badge_raw = f"[{status.upper()}]"
        style = colors.get(status, "")
        badge = f"{style}{badge_raw}{reset}" if style else badge_raw
        target = str(row.get("target", ""))
        mapping = str(row.get("mapping", "none"))
        reason = str(row.get("reason", ""))
        age_s = row.get("age_seconds")
        rem_s = row.get("remaining_seconds")

        if reason == "missing":
            detail = "missing (no mapping recorded)"
        elif reason == "invalid":
            detail = f"invalid ({mapping})"
        elif reason == "expired":
            detail = f"{mapping} · age {_format_duration_compact(age_s)} · expired"
        elif reason == "exact-reverse mismatch in log":
            detail = (
                f"{mapping} · age {_format_duration_compact(age_s)} "
                f"· exact-reverse mismatch in log"
            )
        else:
            rem_text = f"{_format_duration_compact(rem_s)} left"
            suffix = f" ({reason})" if reason == "expiring soon" else ""
            detail = (
                f"{mapping} · age {_format_duration_compact(age_s)} "
                f"· {rem_text}{suffix}"
            )
        out.append(f"{badge} {target}: {detail}")
    return out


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


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.state_reports",
        description="Read-only backup, daily-status, and selfprobe reports.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backups", help="list restore points in state_dir")
    p_bak.add_argument("playlist", nargs="?", default=None)
    p_bak.add_argument("--state-dir", default="")

    p_daily = sub.add_parser("daily-status", help="daily health report")
    p_daily.add_argument("--state-dir", default="")
    p_daily.add_argument("--ai-dir", default="")
    p_daily.add_argument("--root", default="")
    p_daily.add_argument("--launchagents-dir", default="")

    p_sp = sub.add_parser("selfprobe-status", help="selfprobe mapping health")
    p_sp.add_argument("--state-dir", default="")
    p_sp.add_argument("--ai-dir", default="")
    p_sp.add_argument("--launchagents-dir", default="")
    p_sp.add_argument("--color", action="store_true")

    args = parser.parse_args(list(argv) if argv is not None else None)
    env = os.environ
    state_dir = (
        Path(args.state_dir) if args.state_dir else _default_state_dir(env)
    )

    if args.cmd == "backups":
        for line in backups_report(state_dir, playlist=args.playlist):
            print(line)
        return 0

    ai_dir = Path(args.ai_dir) if args.ai_dir else options_dir(env)
    agents_dir = (
        Path(args.launchagents_dir)
        if args.launchagents_dir
        else _default_launchagents_dir(env)
    )

    if args.cmd == "daily-status":
        install_root = Path(args.root) if args.root else None
        for line in daily_status_report(
            state_dir,
            ai_dir,
            install_root=install_root,
            launchagents_dir=agents_dir,
            env=env,
        ):
            print(line)
        return 0

    if args.cmd == "selfprobe-status":
        statuses = selfprobe_statuses(
            state_dir,
            ai_dir,
            launchagents_dir=agents_dir,
            env=env,
        )
        for line in format_selfprobe_statuses(statuses, use_color=args.color):
            print(line)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
