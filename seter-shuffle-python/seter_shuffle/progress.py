"""Inline terminal progress bars and skip-reason formatting (stdlib only).

Provides:
- `InlineProgressBar`: single-line `\r` progress bar on interactive TTYs
  (disabled by `NO_COLOR` or `tty=False`) with elapsed time, rate-based
  ETA, and trailing detail, falling back to throttled plain lines when
  output is piped or logged.
- `format_skip_breakdown`: human-readable summary of non-zero cache,
  90-day miss, no-match, ambiguous, failed, and skipped counts.
"""

from __future__ import annotations

import os
import re
import sys
import time
from typing import Callable, Mapping, Optional, TextIO

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def format_duration(seconds: float) -> str:
    """Format a non-negative duration in seconds concisely (e.g. 5s, 1m30s)."""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        mins, secs = divmod(total, 60)
        return f"{mins}m{secs:02d}s"
    hours, rem = divmod(total, 3600)
    mins = rem // 60
    return f"{hours}h{mins:02d}m"


def _sanitize_detail(detail: str, max_len: int = 48) -> str:
    if not isinstance(detail, str):
        detail = str(detail)
    cleaned = _ANSI_RE.sub("", detail).replace("\r", " ").replace("\n", " ").strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


class InlineProgressBar:
    """Single-line TTY progress bar with throttled plain-text fallback."""

    def __init__(
        self,
        label: str,
        total: int,
        stream: Optional[TextIO] = None,
        tty: Optional[bool] = None,
        clock: Callable[[], float] = time.monotonic,
        width: int = 24,
        min_interval: float = 0.5,
    ) -> None:
        self.label = label
        self.total = max(0, int(total))
        self.stream: TextIO = sys.stderr if stream is None else stream
        if tty is None:
            isatty_fn = getattr(self.stream, "isatty", None)
            is_tty = bool(isatty_fn()) if callable(isatty_fn) else False
            self.tty = is_tty and not os.environ.get("NO_COLOR")
        else:
            self.tty = bool(tty)
        self._clock = clock
        self.width = max(4, int(width))
        self.min_interval = max(0.0, float(min_interval))
        self._start = float(self._clock())
        self._last_len = 0
        self._last_emit_time: Optional[float] = None
        self._last_emitted_done: Optional[int] = None
        self._done = 0
        self._detail = ""
        self._finished = False

    def _format_line(self, done: int, detail: str, now: float) -> str:
        done = max(0, int(done))
        total = self.total
        if total <= 0:
            frac = 1.0
            pct = 100
        else:
            frac = min(1.0, max(0.0, done / total))
            pct = min(100, max(0, int(round(frac * 100))))
        filled = min(self.width, max(0, int(round(frac * self.width))))
        bar = "█" * filled + "░" * (self.width - filled)
        elapsed = max(0.0, now - self._start)
        elapsed_str = format_duration(elapsed)
        if total <= 0 or done >= total:
            eta_str = "0s"
        elif done <= 0 or elapsed <= 0.0:
            eta_str = "--"
        else:
            rate = done / elapsed
            eta_str = format_duration((total - done) / rate)

        prefix = f"{self.label}: " if self.label else ""
        line = f"{prefix}[{bar}] {done}/{total} ({pct}%) · elapsed {elapsed_str} · ETA {eta_str}"
        clean_detail = _sanitize_detail(detail)
        if clean_detail:
            line += f" · {clean_detail}"
        return line

    def update(self, done: int, detail: str = "", force: bool = False) -> None:
        """Render or throttle a progress update."""
        now = float(self._clock())
        self._done = max(0, int(done))
        if detail:
            self._detail = detail
        elif not detail:
            self._detail = ""

        if self.tty:
            line = self._format_line(self._done, self._detail, now)
            pad = max(0, self._last_len - len(line))
            self.stream.write("\r" + line + (" " * pad))
            self.stream.flush()
            self._last_len = len(line)
            self._last_emit_time = now
            self._last_emitted_done = self._done
            return

        is_complete = self.total > 0 and self._done >= self.total
        due = (
            self._last_emit_time is None
            or (now - self._last_emit_time) >= self.min_interval
        )
        if force or is_complete or due:
            line = self._format_line(self._done, self._detail, now)
            self.stream.write(line + "\n")
            self.stream.flush()
            self._last_emit_time = now
            self._last_emitted_done = self._done

    def finish(self, detail: str = "") -> None:
        """Finalize the progress bar, ensuring a clean trailing newline."""
        if self._finished:
            return
        self._finished = True
        now = float(self._clock())
        final_done = self.total if self.total > 0 and self._done < self.total else self._done
        if self.total == 0:
            final_done = 0
        final_detail = detail if detail else self._detail
        if self.tty:
            line = self._format_line(final_done, final_detail, now)
            pad = max(0, self._last_len - len(line))
            self.stream.write("\r" + line + (" " * pad) + "\n")
            self.stream.flush()
            self._last_len = 0
            return

        if self._last_emitted_done != final_done or detail:
            line = self._format_line(final_done, final_detail, now)
            self.stream.write(line + "\n")
            self.stream.flush()

    def __call__(
        self, done: int, total: int, item_label: str = "", outcome: str = ""
    ) -> None:
        """Callback adapter matching `(done, total, item_label, outcome)`."""
        if total > 0 and self.total != total:
            self.total = int(total)
        parts = [p for p in (item_label, outcome) if p]
        self.update(done, detail=" · ".join(parts))


def _nonneg_int(stats: Mapping[str, int], key: str) -> int:
    val = stats.get(key, 0)
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        return 0
    return val


def format_skip_breakdown(stats: Mapping[str, int]) -> str:
    """Format non-zero skip/cache/failure counts from a fetch stats mapping."""
    cached_key = "cached_hit" if "cached_hit" in stats else "cached"
    fields = (
        (cached_key, "cached"),
        ("miss_cached", "90d miss"),
        ("no_match", "no strict match"),
        ("ambiguous", "ambiguous"),
        ("failed", "failed"),
        ("skipped", "skipped"),
    )
    parts: list[str] = []
    for key, label in fields:
        count = _nonneg_int(stats, key)
        if count > 0:
            parts.append(f"{count} {label}")
    return ", ".join(parts)
