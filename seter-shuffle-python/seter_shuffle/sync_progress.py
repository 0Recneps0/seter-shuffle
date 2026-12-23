"""iCloud Music Library sync progress: parse, bar, poll.

After the daily run applies new playlist orders on the Mac, iCloud
Music Library still has to carry them to the phone and the web.
While that sync is in flight, opening Music on the phone can
duplicate songs, so the daily run ends with a progress bar that
watches the upload queue. It must never claim the library is
fully synced or safe for the phone from upload counts alone
(2026-12-22: queue empty, phone still showed the old playlist
order): playlist-order propagation has no signal Music exposes,
so the final line says only what was measured and names the
phone check that actually proves order landed.

What the bar measures: the AppleScript bridge
(bridge/sync-status.applescript) bulk-reads the `cloud status` of
every song in the library and counts how many are still waiting
to upload or uploading. That count is the only sync signal Music
exposes to scripting: playlist-order sync itself has no direct
signal, so once the pending count hits zero the bar waits one
short settle window (default 90s, still polling, so a count that
climbs again resumes the bar) before reporting the queue empty.
That is all it can honestly report. The bar never invents progress: it prints measured
counts, and when the bridge cannot answer it says so in one plain
line instead of drawing a bar.

No test touches Music or osascript: the bridge is an injected
runner, and the poll loop takes an injected query function, sleep
function, clock and output stream.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Optional, TextIO

DEFAULT_POLL_SECONDS = 10
DEFAULT_TIMEOUT_SECONDS = 900  # 15 minutes: sync takes a while, but never hang forever
DEFAULT_SETTLE_SECONDS = 90
BAR_WIDTH = 30


class SyncQueryError(Exception):
    """The bridge could not be run or its answer could not be read."""


@dataclass(frozen=True)
class SyncStatus:
    """One sync-status reading: counts of tracks by cloud state."""

    total: int
    waiting: int
    uploading: int
    unknown: int
    synced: int
    icloud_library: Optional[bool]  # True: iCloud has data; False: looks off; None: empty library

    @property
    def pending(self) -> int:
        return self.waiting + self.uploading

    @property
    def done(self) -> int:
        return self.total - self.pending


def parse_sync_status(text: str) -> SyncStatus:
    """Parse one JSON object from the sync-status bridge, fail closed.

    The parts must be non-negative ints and must fit inside total;
    pending and synced are always derived from the parts, never
    trusted from the bridge, so a lying or stale field cannot
    inflate the bar. icloud_library must be true, false, or null.
    """
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"sync status is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("sync status is not a JSON object")
    parts = {}
    for key in ("total", "waiting", "uploading", "unknown"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"sync status field {key!r} must be a non-negative integer")
        parts[key] = value
    if parts["waiting"] + parts["uploading"] + parts["unknown"] > parts["total"]:
        raise ValueError("sync status counts add up to more than total")
    icloud = data.get("icloud_library")
    if icloud is not None and not isinstance(icloud, bool):
        raise ValueError("sync status field 'icloud_library' must be true, false, or null")
    pending = parts["waiting"] + parts["uploading"]
    return SyncStatus(
        total=parts["total"],
        waiting=parts["waiting"],
        uploading=parts["uploading"],
        unknown=parts["unknown"],
        synced=parts["total"] - pending - parts["unknown"],
        icloud_library=icloud,
    )


def render_bar(status: SyncStatus, width: int = BAR_WIDTH) -> str:
    """One progress line from a measured status, never invented.

    The fraction is (total - pending) / total: tracks with no
    upload left. Unknown tracks count as done here (they are not
    pending); the line still names them when there are any, so
    the bar never hides that part of the library.
    """
    if status.total <= 0:
        return "iCloud sync: library is empty (0 tracks)"
    done = status.done
    frac = done / status.total
    filled = min(width, max(0, round(frac * width)))
    bar = "█" * filled + "░" * (width - filled)
    if status.pending == 0:
        tail = "none waiting to upload"
    elif status.pending == 1:
        tail = "1 track waiting to upload"
    else:
        tail = f"{status.pending} tracks waiting to upload"
    if status.unknown:
        tail += f" ({status.unknown} unknown)"
    return f"iCloud sync: [{bar}] {done}/{status.total} · {tail}"


def default_bridge_path() -> Path:
    return Path(__file__).resolve().parent.parent / "bridge" / "sync-status.applescript"


def query_sync_status(
    runner: Optional[Callable] = None,
    bridge_path: Optional[Path] = None,
    playlist: Optional[str] = None,
    timeout: float = 120,
) -> SyncStatus:
    """Run the sync-status bridge once and parse its answer.

    runner is an injected subprocess.run-shaped callable, so tests
    never touch osascript: it takes (args, timeout) and returns an
    object with .returncode, .stdout and .stderr.
    """
    bridge = Path(bridge_path) if bridge_path is not None else default_bridge_path()
    if not bridge.is_file():
        raise SyncQueryError(f"sync-status bridge not found: {bridge}")
    args = ["osascript", str(bridge)]
    if playlist:
        args.append(playlist)
    run = runner if runner is not None else _default_runner
    try:
        proc = run(args, timeout=timeout)
    except FileNotFoundError as exc:
        raise SyncQueryError(f"osascript not found: {exc}") from exc
    except Exception as exc:  # TimeoutExpired and anything the runner raises
        raise SyncQueryError(f"could not run the sync-status bridge: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        detail = detail[-1] if detail else f"osascript exited {proc.returncode}"
        raise SyncQueryError(detail)
    out = (proc.stdout or "").strip()
    if not out:
        raise SyncQueryError("the sync-status bridge printed nothing")
    try:
        return parse_sync_status(out)
    except ValueError as exc:
        raise SyncQueryError(str(exc)) from exc


def _default_runner(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


class SyncOutcome(Enum):
    SYNCED = "synced"
    PARTIAL = "partial"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"


@dataclass
class SyncResult:
    outcome: SyncOutcome
    status: Optional[SyncStatus]
    message: str
    polls: int = 0
    elapsed_seconds: float = 0.0


def _poll_once(query_fn: Callable[[], SyncStatus]) -> SyncStatus:
    return query_fn()


def wait_for_sync(
    query_fn: Callable[[], SyncStatus],
    poll_seconds: int = DEFAULT_POLL_SECONDS,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    settle_seconds: int = DEFAULT_SETTLE_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    out: Optional[TextIO] = None,
    tty: bool = True,
) -> SyncResult:
    """Poll until the library is synced, or the cap, or a Ctrl-C.

    Returns a SyncResult, never raises for a bridge failure: a
    first-query failure is UNAVAILABLE, iCloud looking off is
    SKIPPED, a timeout with tracks still waiting is PARTIAL, and
    pending hitting zero plus the settle window is SYNCED. The
    settle window is still polling, so a count that climbs again
    resumes the bar instead of declaring a false sync.
    """
    stream = out if out is not None else sys.stdout
    start = clock_fn()
    deadline = start + max(0, timeout_seconds)
    polls = 0
    try:
        status = _poll_once(query_fn)
    except SyncQueryError as exc:
        return SyncResult(
            SyncOutcome.UNAVAILABLE, None,
            f"could not read iCloud sync status: {exc}",
            polls=0, elapsed_seconds=clock_fn() - start,
        )
    except KeyboardInterrupt:
        return SyncResult(
            SyncOutcome.PARTIAL, None,
            "sync check stopped before the first read.",
            polls=0, elapsed_seconds=clock_fn() - start,
        )
    polls += 1
    if status.icloud_library is False:
        return SyncResult(
            SyncOutcome.SKIPPED, status,
            "iCloud Music Library looks off (every track reports unknown "
            "cloud status), so there is nothing to wait for — skipping "
            "the sync check. Check again with ./run.sh sync-status.",
            polls=polls, elapsed_seconds=clock_fn() - start,
        )
    if status.total == 0:
        return SyncResult(
            SyncOutcome.SYNCED, status,
            "library is empty, nothing to sync.",
            polls=polls, elapsed_seconds=clock_fn() - start,
        )
    last = status
    settle_until: Optional[float] = None
    try:
        while True:
            now = clock_fn()
            if last.pending == 0:
                if settle_until is None:
                    if settle_seconds > 0:
                        stream.write(
                            "no tracks waiting to upload — giving iCloud a moment "
                            "to finish the playlist sync…\n"
                        )
                        stream.flush()
                    settle_until = now + max(0, settle_seconds)
                if now >= settle_until:
                    line = render_bar(last)
                    _emit(stream, line, tty)
                    return SyncResult(
                        SyncOutcome.SYNCED, last,
                        f"upload queue empty: {last.total}/{last.total} tracks, "
                        f"none waiting to upload. Playlist order on your "
                        f"phone cannot be measured from here; check the top "
                        f"of the playlist on your phone to confirm the new "
                        f"order landed before trusting it.",
                        polls=polls, elapsed_seconds=clock_fn() - start,
                    )
                if now >= deadline:
                    return SyncResult(
                        SyncOutcome.SYNCED, last,
                        "upload queue empty: no tracks waiting to upload "
                        "(settle window cut short by the time cap). "
                        "Playlist order on your phone cannot be measured "
                        "from here; check the playlist top on your phone.",
                        polls=polls, elapsed_seconds=clock_fn() - start,
                    )
                wait = min(poll_seconds, settle_until - now, deadline - now)
                sleep_fn(max(0.0, wait))
                try:
                    status = _poll_once(query_fn)
                except SyncQueryError:
                    return SyncResult(
                        SyncOutcome.SYNCED, last,
                        "upload queue was empty at the last check (lost "
                        "contact with Music during the settle window). "
                        "Playlist order on your phone cannot be measured "
                        "from here; check the playlist top on your phone.",
                        polls=polls, elapsed_seconds=clock_fn() - start,
                    )
                polls += 1
                if status.pending > 0:
                    settle_until = None
                last = status
                continue
            _emit(stream, render_bar(last), tty)
            if now >= deadline:
                cap = (
                    f"{timeout_seconds // 60} min"
                    if timeout_seconds >= 60
                    else f"{timeout_seconds} sec"
                )
                return SyncResult(
                    SyncOutcome.PARTIAL, last,
                    f"still syncing after {cap}: "
                    f"{last.pending} track(s) still waiting to upload — "
                    f"check again with ./run.sh sync-status.",
                    polls=polls, elapsed_seconds=clock_fn() - start,
                )
            sleep_fn(max(0.0, poll_seconds))
            try:
                status = _poll_once(query_fn)
            except SyncQueryError:
                return SyncResult(
                    SyncOutcome.PARTIAL, last,
                    f"lost contact with Music while {last.pending} track(s) "
                    f"were still waiting — check again with "
                    f"./run.sh sync-status.",
                    polls=polls, elapsed_seconds=clock_fn() - start,
                )
            polls += 1
            last = status
    except KeyboardInterrupt:
        return SyncResult(
            SyncOutcome.PARTIAL, last,
            f"sync check stopped — {last.pending} track(s) were still "
            f"waiting to upload.",
            polls=polls, elapsed_seconds=clock_fn() - start,
        )


def _emit(stream: TextIO, line: str, tty: bool) -> None:
    if tty:
        stream.write("\r" + line)
    else:
        stream.write(line + "\n")
    stream.flush()


def one_shot_status(query_fn: Callable[[], SyncStatus]) -> tuple[int, str]:
    """One sync reading as (exit code, line): 0 synced, 1 pending, 2 skipped, 3 unavailable."""
    try:
        status = query_fn()
    except SyncQueryError as exc:
        return 3, f"could not read iCloud sync status: {exc}"
    if status.icloud_library is False:
        return 2, "iCloud Music Library looks off (every track reports unknown cloud status)."
    if status.total == 0:
        return 0, "library is empty, nothing to sync."
    if status.pending == 0:
        return 0, (
            f"upload queue empty ({status.total} tracks, none waiting "
            f"to upload). Playlist order on your phone cannot be "
            f"measured from here; check the playlist top on your phone."
        )
    return 1, (
        f"iCloud sync: {status.pending} track(s) waiting to upload "
        f"({status.done}/{status.total} done)."
    )


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    import os

    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(lo, min(hi, value))


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Watch the iCloud Music Library upload queue until "
        "nothing is waiting to upload (or the time cap). Playlist "
        "order on the phone cannot be measured from here. "
        "Read-only: it never touches a playlist."
    )
    parser.add_argument("--bridge", default=None, help="path to sync-status.applescript")
    parser.add_argument("--playlist", default=None, help="check one playlist, not the library")
    parser.add_argument("--poll-seconds", type=int, default=None)
    parser.add_argument("--timeout-seconds", type=int, default=None)
    parser.add_argument("--settle-seconds", type=int, default=None)
    parser.add_argument("--once", action="store_true", help="one reading, no waiting")
    parser.add_argument("--no-bar", action="store_true", help="plain lines, never redraw")
    args = parser.parse_args(argv)

    poll = args.poll_seconds if args.poll_seconds is not None else _env_int(
        "SETER_SYNC_POLL_SECONDS", DEFAULT_POLL_SECONDS, 1, 300
    )
    timeout = args.timeout_seconds if args.timeout_seconds is not None else _env_int(
        "SETER_SYNC_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS, 60, 7200
    )
    settle = args.settle_seconds if args.settle_seconds is not None else _env_int(
        "SETER_SYNC_SETTLE_SECONDS", DEFAULT_SETTLE_SECONDS, 0, 600
    )
    poll = max(1, min(300, poll))
    timeout = max(60, min(7200, timeout))
    settle = max(0, min(600, settle))

    def query() -> SyncStatus:
        return query_sync_status(
            bridge_path=args.bridge, playlist=args.playlist, timeout=120
        )

    if args.once:
        code, line = one_shot_status(query)
        print(line)
        return code
    tty = sys.stdout.isatty() and not args.no_bar
    try:
        result = wait_for_sync(
            query,
            poll_seconds=poll,
            timeout_seconds=timeout,
            settle_seconds=settle,
            tty=tty,
        )
    except KeyboardInterrupt:
        print("sync check stopped.")
        return 1
    if tty:
        print()
    print(result.message)
    return {
        SyncOutcome.SYNCED: 0,
        SyncOutcome.PARTIAL: 1,
        SyncOutcome.SKIPPED: 2,
        SyncOutcome.UNAVAILABLE: 3,
    }[result.outcome]


if __name__ == "__main__":
    raise SystemExit(main())
