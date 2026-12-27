"""Strictly read-only Snapshot History Browser for SeTeR Shuffle.

Scans:
- `state_dir`: `backup-*.txt`, `.prev`, `.pre-undo`, `.fix-snapshot`, and
  `.run-*.txt` playlist snapshots
- `backup_dir`: `library-manifest-*.tsv` daily library manifests

Computes diffs (`added_ids`, `removed_ids`, `unchanged_count`, plus optional
resolved `Artist - Title` labels from a manifest TSV or `--library` dump).
Never creates, modifies, renames, or deletes any snapshot or cache file.

CLI:
    python3 -m seter_shuffle.snapshots list [--state-dir DIR] [--backup-dir DIR] [--playlist NAME]
    python3 -m seter_shuffle.snapshots diff <older> <newer> [--library PATH] [--backup-dir DIR]
    python3 -m seter_shuffle.snapshots browse [--state-dir DIR] [--backup-dir DIR] [--library PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from .tracks import load_library

_ANSI_RESET = "\033[0m"
_ANSI_BOLD = "\033[1m"
_ANSI_DIM = "\033[2m"
_ANSI_CYAN = "\033[36m"
_ANSI_GREEN = "\033[32m"
_ANSI_RED = "\033[31m"
_ANSI_YELLOW = "\033[33m"

_BACKUP_HASH_RE = re.compile(r"^backup-(.+)-([0-9a-f]{12}|nohash)\.txt(.*)$")
_RUN_STAMP_RE = re.compile(r"^\.run-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})-\d+\.txt$")
_MANIFEST_DATE_RE = re.compile(r"^library-manifest-(\d{4}-\d{2}-\d{2})\.tsv$")


def _paint(text: str, code: str, use_color: bool) -> str:
    if not use_color or not code:
        return text
    return f"{code}{text}{_ANSI_RESET}"


@dataclass(frozen=True)
class SnapshotEntry:
    path: Path
    kind: str  # "main" | "previous" | "pre-undo" | "pre-restore" | "run" | "manifest"
    playlist: str
    timestamp: str
    mtime: float
    track_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "name": self.path.name,
            "kind": self.kind,
            "playlist": self.playlist,
            "timestamp": self.timestamp,
            "mtime": self.mtime,
            "track_count": self.track_count,
        }


def _default_state_dir() -> Path:
    raw = os.environ.get("SETER_STATE_DIR")
    if raw:
        return Path(raw)
    home = os.environ.get("HOME") or str(Path.home())
    return Path(home) / "Library" / "Logs" / "seter-shuffle-python"


def _default_backup_dir() -> Path | None:
    raw = os.environ.get("SETER_BACKUP_DIR")
    if raw:
        return Path(raw)
    home = os.environ.get("HOME") or str(Path.home())
    candidate = Path(home) / "Documents" / "SeTeRShuffle" / "backups"
    if candidate.is_dir():
        return candidate
    return None


def _count_snapshot_tracks(path: Path, is_manifest: bool = False) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            count = 0
            for idx, line in enumerate(handle):
                stripped = line.strip()
                if not stripped:
                    continue
                if is_manifest and idx == 0 and line.lower().startswith("persistent_id\t"):
                    continue
                count += 1
            return count
    except OSError:
        return 0


def _parse_backup_entry(path: Path) -> SnapshotEntry | None:
    name = path.name
    if not name.startswith("backup-"):
        return None
    m = _BACKUP_HASH_RE.match(name)
    if m:
        safe_pl, _hash, tail = m.group(1), m.group(2), m.group(3)
        playlist = safe_pl.replace("_", " ").strip() or safe_pl
    else:
        # Legacy backup-*.txt without hash
        if name.endswith(".txt"):
            tail = ""
            playlist = name[len("backup-"):-4].replace("_", " ").strip()
        elif ".txt." in name:
            stem, ext = name.split(".txt.", 1)
            tail = "." + ext
            playlist = stem[len("backup-"):].replace("_", " ").strip()
        else:
            return None

    try:
        st = path.stat()
        mtime = float(st.st_mtime)
    except OSError:
        mtime = 0.0

    ts = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S") if mtime else ""

    if tail == "":
        kind = "main"
    elif tail == ".prev":
        kind = "previous"
    elif tail == ".pre-undo":
        kind = "pre-undo"
    elif tail == ".fix-snapshot":
        kind = "pre-restore"
    else:
        rm = _RUN_STAMP_RE.match(tail)
        if rm:
            kind = "run"
            ts = (
                f"{rm.group(1)}-{rm.group(2)}-{rm.group(3)} "
                f"{rm.group(4)}:{rm.group(5)}:{rm.group(6)}"
            )
        elif tail.startswith(".run-") and tail.endswith(".txt"):
            kind = "run"
        else:
            return None

    return SnapshotEntry(
        path=path,
        kind=kind,
        playlist=playlist,
        timestamp=ts,
        mtime=mtime,
        track_count=_count_snapshot_tracks(path, is_manifest=False),
    )


def _parse_manifest_entry(path: Path) -> SnapshotEntry | None:
    m = _MANIFEST_DATE_RE.match(path.name)
    if not m:
        return None
    try:
        mtime = float(path.stat().st_mtime)
    except OSError:
        mtime = 0.0
    hms = datetime.fromtimestamp(mtime).strftime("%H:%M:%S") if mtime else "00:00:00"
    return SnapshotEntry(
        path=path,
        kind="manifest",
        playlist="Library Manifest",
        timestamp=f"{m.group(1)} {hms}",
        mtime=mtime,
        track_count=_count_snapshot_tracks(path, is_manifest=True),
    )


def scan_snapshots(
    state_dir: str | Path | None = None,
    backup_dir: str | Path | None = None,
    *,
    playlist: str | None = None,
) -> list[SnapshotEntry]:
    """Scan state_dir and backup_dir strictly read-only, newest first."""
    entries: list[SnapshotEntry] = []
    sdir = Path(state_dir) if state_dir is not None else _default_state_dir()
    if sdir.is_dir():
        try:
            for item in sdir.iterdir():
                if not item.is_file():
                    continue
                parsed = _parse_backup_entry(item)
                if parsed is not None:
                    entries.append(parsed)
        except OSError:
            pass

    bdir = Path(backup_dir) if backup_dir is not None else _default_backup_dir()
    if bdir is not None and bdir.is_dir():
        try:
            for item in bdir.iterdir():
                if not item.is_file():
                    continue
                parsed = _parse_manifest_entry(item)
                if parsed is not None:
                    entries.append(parsed)
        except OSError:
            pass

    if playlist:
        needle = playlist.strip().casefold()
        entries = [
            e for e in entries
            if needle in e.playlist.casefold() or needle in e.path.name.casefold()
        ]

    entries.sort(key=lambda e: (-e.mtime, -len(e.timestamp), e.path.name))
    return entries


def read_snapshot_ids(path: str | Path) -> list[str]:
    """Read persistent IDs from a snapshot .txt or manifest .tsv read-only."""
    p = Path(path)
    is_tsv = p.suffix.lower() == ".tsv"
    ids: list[str] = []
    with p.open("r", encoding="utf-8", errors="replace") as handle:
        for idx, line in enumerate(handle):
            stripped = line.strip()
            if not stripped:
                continue
            if is_tsv:
                if idx == 0 and line.lower().startswith("persistent_id\t"):
                    continue
                pid = line.split("\t", 1)[0].strip()
                if pid:
                    ids.append(pid)
            else:
                ids.append(stripped)
    return ids


def load_snapshot_catalog(
    *,
    library_path: str | Path | None = None,
    manifest_paths: Sequence[str | Path] = (),
    backup_dir: str | Path | None = None,
) -> dict[str, str]:
    """Build {persistent_id: 'Artist - Title'} read-only from manifests/library."""
    catalog: dict[str, str] = {}

    paths_to_read: list[Path] = [Path(p) for p in manifest_paths]
    if backup_dir is not None:
        bdir = Path(backup_dir)
        if bdir.is_dir():
            paths_to_read.extend(sorted(bdir.glob("library-manifest-*.tsv")))

    for mpath in paths_to_read:
        if not mpath.is_file():
            continue
        try:
            with mpath.open("r", encoding="utf-8", errors="replace") as handle:
                for idx, line in enumerate(handle):
                    if idx == 0 and line.lower().startswith("persistent_id\t"):
                        continue
                    parts = line.rstrip("\r\n").split("\t")
                    if len(parts) >= 4 and parts[0].strip():
                        pid = parts[0].strip()
                        artist = parts[1].strip() or "unknown artist"
                        title = parts[3].strip() or "(untitled)"
                        catalog[pid] = f"{artist} - {title}"
        except OSError:
            continue

    if library_path is not None:
        try:
            tracks = load_library(library_path, allow_duplicates=True)
            for t in tracks:
                artist = t.artist.strip() or "unknown artist"
                title = t.name.strip() or f"(untitled, id {t.persistent_id})"
                catalog[t.persistent_id] = f"{artist} - {title}"
        except (OSError, ValueError):
            pass

    return catalog


def diff_snapshots(
    older_ids: Sequence[str],
    newer_ids: Sequence[str],
    catalog: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Compute a multiplicity-aware diff between two snapshot ID sequences."""
    old_counts = Counter(older_ids)
    new_counts = Counter(newer_ids)

    added_ids: list[str] = []
    seen_new: Counter[str] = Counter()
    for pid in newer_ids:
        seen_new[pid] += 1
        if seen_new[pid] > old_counts.get(pid, 0):
            added_ids.append(pid)

    removed_ids: list[str] = []
    seen_old: Counter[str] = Counter()
    for pid in older_ids:
        seen_old[pid] += 1
        if seen_old[pid] > new_counts.get(pid, 0):
            removed_ids.append(pid)

    unchanged_count = sum(
        min(old_counts[pid], new_counts[pid])
        for pid in (set(old_counts) & set(new_counts))
    )

    cat = catalog or {}
    added_labels = [cat.get(pid, pid) for pid in added_ids]
    removed_labels = [cat.get(pid, pid) for pid in removed_ids]
    resolved_count = sum(
        1 for pid in set(added_ids) | set(removed_ids) if pid in cat
    )

    return {
        "older_count": len(older_ids),
        "newer_count": len(newer_ids),
        "added_ids": added_ids,
        "removed_ids": removed_ids,
        "unchanged_count": unchanged_count,
        "order_changed": list(older_ids) != list(newer_ids),
        "added_labels": added_labels,
        "removed_labels": removed_labels,
        "resolved_count": resolved_count,
    }


def format_snapshot_history(
    snapshots: Sequence[SnapshotEntry],
    use_color: bool = False,
    limit: int = 40,
) -> list[str]:
    """Render discovered snapshots into readable numbered rows."""
    if not snapshots:
        return ["Snapshots: none found (read-only)."]
    cap = max(1, int(limit))
    shown = snapshots[:cap]
    lines = [
        _paint(
            f"Snapshots ({len(snapshots)} total, newest first, read-only):",
            _ANSI_BOLD,
            use_color,
        )
    ]
    for idx, snap in enumerate(shown, start=1):
        noun = "song" if snap.track_count == 1 else "songs"
        kind_str = _paint(f"[{snap.kind}]", _ANSI_CYAN, use_color)
        lines.append(
            f"  {idx:>2}) {snap.timestamp or '?'}  {kind_str} "
            f"{snap.playlist} ({snap.track_count} {noun}) — {snap.path.name}"
        )
    if len(snapshots) > len(shown):
        lines.append(f"  ... and {len(snapshots) - len(shown)} more")
    return lines


def format_snapshot_diff(
    diff: Mapping[str, Any],
    older_label: str = "older",
    newer_label: str = "newer",
    use_color: bool = False,
    limit: int = 25,
) -> list[str]:
    """Render a snapshot diff summary."""
    added_ids = diff.get("added_ids") or []
    removed_ids = diff.get("removed_ids") or []
    added_labels = diff.get("added_labels") or added_ids
    removed_labels = diff.get("removed_labels") or removed_ids
    unchanged = int(diff.get("unchanged_count") or 0)
    order_changed = bool(diff.get("order_changed"))

    lines = [
        _paint(
            f"Snapshot diff: {older_label} ({diff.get('older_count', 0)}) -> "
            f"{newer_label} ({diff.get('newer_count', 0)})",
            _ANSI_BOLD,
            use_color,
        ),
        (
            f"  +{len(added_ids)} added, -{len(removed_ids)} removed, "
            f"{unchanged} unchanged"
            + (" (order changed)" if order_changed and not added_ids and not removed_ids else "")
        ),
    ]
    cap = max(1, int(limit))
    if added_ids:
        lines.append(_paint("  Added:", _ANSI_GREEN, use_color))
        for pid, lbl in list(zip(added_ids, added_labels))[:cap]:
            text = f"{lbl} [{pid}]" if lbl != pid else pid
            lines.append(f"    + {text}")
        if len(added_ids) > cap:
            lines.append(f"    ... and {len(added_ids) - cap} more added")
    if removed_ids:
        lines.append(_paint("  Removed:", _ANSI_RED, use_color))
        for pid, lbl in list(zip(removed_ids, removed_labels))[:cap]:
            text = f"{lbl} [{pid}]" if lbl != pid else pid
            lines.append(f"    - {text}")
        if len(removed_ids) > cap:
            lines.append(f"    ... and {len(removed_ids) - cap} more removed")
    if not added_ids and not removed_ids:
        lines.append(
            _paint(
                "  Same track membership"
                + (" (reordered)." if order_changed else " (identical)."),
                _ANSI_DIM,
                use_color,
            )
        )
    return lines


def interactive_browse(
    state_dir: str | Path | None = None,
    backup_dir: str | Path | None = None,
    library_path: str | Path | None = None,
    *,
    use_color: bool = False,
    input_fn: Any = input,
    out_fn: Any = print,
) -> int:
    """Interactive read-only browser over snapshots and diffs."""
    snapshots = scan_snapshots(state_dir, backup_dir)
    for line in format_snapshot_history(snapshots, use_color=use_color):
        out_fn(line)
    if not snapshots:
        return 0
    catalog = load_snapshot_catalog(
        library_path=library_path,
        manifest_paths=[s.path for s in snapshots if s.kind == "manifest"],
    )
    while True:
        try:
            choice = input_fn(
                "\nPick snapshot # to diff vs previous (or '<old> <new>', 0/q to quit): "
            ).strip()
        except EOFError:
            break
        if not choice or choice.lower() in ("0", "q", "quit"):
            break
        parts = choice.split()
        if len(parts) == 1 and parts[0].isdigit():
            idx = int(parts[0]) - 1
            if not (0 <= idx < len(snapshots)):
                out_fn(f"Enter a number between 1 and {len(snapshots)}.")
                continue
            newer = snapshots[idx]
            older = next(
                (
                    s
                    for s in snapshots[idx + 1:]
                    if s.playlist == newer.playlist and s.kind != "manifest"
                ),
                snapshots[idx + 1] if idx + 1 < len(snapshots) else None,
            )
            if older is None:
                out_fn("No older snapshot available to compare against.")
                continue
        elif len(parts) == 2 and all(p.isdigit() for p in parts):
            i1, i2 = int(parts[0]) - 1, int(parts[1]) - 1
            if not (0 <= i1 < len(snapshots) and 0 <= i2 < len(snapshots)):
                out_fn(f"Enter numbers between 1 and {len(snapshots)}.")
                continue
            older, newer = snapshots[i1], snapshots[i2]
        else:
            out_fn("Enter one number (diff vs previous), two numbers, or 0 to quit.")
            continue

        diff = diff_snapshots(
            read_snapshot_ids(older.path),
            read_snapshot_ids(newer.path),
            catalog=catalog,
        )
        for line in format_snapshot_diff(
            diff,
            older_label=older.path.name,
            newer_label=newer.path.name,
            use_color=use_color,
        ):
            out_fn(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.snapshots",
        description="Strictly read-only snapshot history browser.",
    )
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--backup-dir", default=None)
    parser.add_argument("--library", default=None)
    parser.add_argument("--color", action="store_true")
    sub = parser.add_subparsers(dest="cmd")

    p_list = sub.add_parser("list", help="list snapshots newest first")
    p_list.add_argument("--playlist", default=None)
    p_list.add_argument("--json", action="store_true")

    p_diff = sub.add_parser("diff", help="diff two snapshot files")
    p_diff.add_argument("older", help="older snapshot file path")
    p_diff.add_argument("newer", help="newer snapshot file path")
    p_diff.add_argument("--json", action="store_true")

    sub.add_parser("browse", help="interactive snapshot browser")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    use_color = bool(args.color) or (
        sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    )
    cmd = args.cmd or ("browse" if sys.stdin.isatty() and sys.stdout.isatty() else "list")

    if cmd == "list":
        snaps = scan_snapshots(
            args.state_dir,
            args.backup_dir,
            playlist=getattr(args, "playlist", None),
        )
        if getattr(args, "json", False):
            print(json.dumps([s.to_dict() for s in snaps], indent=2))
        else:
            for line in format_snapshot_history(snaps, use_color=use_color):
                print(line)
        return 0

    if cmd == "diff":
        try:
            old_ids = read_snapshot_ids(args.older)
            new_ids = read_snapshot_ids(args.newer)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        catalog = load_snapshot_catalog(
            library_path=args.library, backup_dir=args.backup_dir
        )
        diff = diff_snapshots(old_ids, new_ids, catalog=catalog)
        if getattr(args, "json", False):
            print(json.dumps(diff, indent=2))
        else:
            for line in format_snapshot_diff(
                diff,
                older_label=Path(args.older).name,
                newer_label=Path(args.newer).name,
                use_color=use_color,
            ):
                print(line)
        return 0

    if cmd == "browse":
        return interactive_browse(
            args.state_dir,
            args.backup_dir,
            args.library,
            use_color=use_color,
        )

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
