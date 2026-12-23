"""Listening-time summary shared by the order previews.

Flow previews have printed a runtime line since the 2026-12-11
time-aware arc, but shuffle and Rediscover previews only ever said
how many songs they picked. A sized shuffle (`--size 20`) or a
Rediscover list therefore hid the one number that decides whether
the list fits a drive or a workout: how long it plays. Every
preview now prints the same line under its own label, computed
here so the three commands can never drift apart.

The estimate is honest about missing data: songs with no usable
duration count at the median of the known ones, the line says how
many durations were actually known, and below 80% coverage it
prints nothing at all, because a runtime guessed from a minority
of the set would be a made-up number. It changes no order; it
only describes one already computed.
"""

from __future__ import annotations

import math
import statistics
from typing import Sequence

# Below this share of known durations the missing songs could be
# exactly the long or short ones that move the total, so no line
# is printed. Flow's time-aware arc trusts durations at the same
# coverage, so the two rules stay one number.
DURATION_COVERAGE_MIN = 0.8


def usable_duration(duration: float | None) -> float | None:
    """A duration worth trusting: a real, positive, finite number.

    Booleans are not durations, and a NaN or infinity from a bad
    dump must never reach the clock arithmetic.
    """
    if (
        isinstance(duration, (int, float))
        and not isinstance(duration, bool)
        and math.isfinite(duration)
        and duration > 0
    ):
        return float(duration)
    return None


def usable_durations(
    durations: Sequence[float | None] | None,
) -> list[float]:
    """The durations worth trusting, in order (see usable_duration)."""
    if not durations:
        return []
    return [
        usable
        for d in durations
        if (usable := usable_duration(d)) is not None
    ]


def runtime_summary(tracks: Sequence, label: str) -> str | None:
    """One-line runtime of an ordered list, for previews only.

    ``label`` names the list ("Flow", "Shuffle", "Rediscover").
    Sums the ordered songs' durations, estimating a song with no
    usable duration at the median of the known ones, and says how
    many durations were actually known so the estimate never poses
    as exact. Returns None for an empty list, or when fewer than
    80% of the songs carry a duration. It changes nothing.
    """
    if not tracks:
        return None
    known = usable_durations([t.duration_seconds for t in tracks])
    if len(known) < DURATION_COVERAGE_MIN * len(tracks):
        return None
    median = statistics.median(known)
    total_seconds = sum(known) + median * (len(tracks) - len(known))
    minutes = int(round(total_seconds / 60.0))
    if total_seconds < 60:
        span = f"{int(round(total_seconds))}s"
    elif minutes >= 60:
        span = f"{minutes // 60}h {minutes % 60:02d}m"
    else:
        span = f"{max(1, minutes)}m"
    noun = "song" if len(tracks) == 1 else "songs"
    return (
        f"{label} runtime: about {span} of music "
        f"({len(tracks)} {noun}, durations known for {len(known)})."
    )
