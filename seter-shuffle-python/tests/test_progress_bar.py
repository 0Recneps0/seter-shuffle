"""Tests for InlineProgressBar and format_skip_breakdown (Item #13)."""

from __future__ import annotations

import io
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from seter_shuffle.progress import (
    InlineProgressBar,
    format_duration,
    format_skip_breakdown,
)


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeTTYStream(io.StringIO):
    def __init__(self, tty: bool = True) -> None:
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


class DurationFormatTests(unittest.TestCase):
    def test_seconds_minutes_hours(self) -> None:
        self.assertEqual(format_duration(0), "0s")
        self.assertEqual(format_duration(12.4), "12s")
        self.assertEqual(format_duration(65), "1m05s")
        self.assertEqual(format_duration(3665), "1h01m")


class InlineProgressBarTests(unittest.TestCase):
    def test_tty_single_line_redraw_padding_and_finish(self) -> None:
        clock = FakeClock(0.0)
        buf = io.StringIO()
        bar = InlineProgressBar(
            "ReccoBeats", 10, stream=buf, tty=True, clock=clock, width=10
        )
        clock.advance(2.0)
        bar.update(2, "Very Long Song Title - Some Featured Artist Name")
        clock.advance(2.0)
        bar.update(4, "Short")
        bar.finish("done")

        raw = buf.getvalue()
        self.assertIn("\r", raw)
        self.assertTrue(raw.endswith("\n"))
        self.assertEqual(raw.count("\n"), 1)
        self.assertIn("ReccoBeats: [██░░░░░░░░] 2/10 (20%) · elapsed 2s · ETA 8s", raw)
        self.assertIn("ReccoBeats: [████░░░░░░] 4/10 (40%) · elapsed 4s · ETA 6s · Short", raw)
        self.assertIn("10/10 (100%)", raw)
        # Shorter second update must pad spaces to clear the longer first line.
        segments = raw.split("\r")
        first_line = segments[1]
        second_line = segments[2]
        self.assertGreaterEqual(len(second_line), len(first_line))
        # Second finish() is a no-op.
        before = buf.getvalue()
        bar.finish()
        self.assertEqual(buf.getvalue(), before)

    def test_non_tty_emits_throttled_plain_lines_without_cr_or_ansi(self) -> None:
        clock = FakeClock(10.0)
        buf = io.StringIO()
        bar = InlineProgressBar(
            "Previews",
            10,
            stream=buf,
            tty=False,
            clock=clock,
            width=10,
            min_interval=5.0,
        )
        bar.update(1, "Track 1")
        clock.advance(1.0)
        bar.update(2, "Track 2")  # throttled
        clock.advance(1.0)
        bar.update(3, "Track 3")  # throttled
        clock.advance(4.0)  # total 6s >= 5.0s
        bar.update(6, "Track 6")
        clock.advance(4.0)
        bar.update(10, "Track 10")  # complete -> emitted immediately
        bar.finish()  # already emitted at 10/10

        text = buf.getvalue()
        self.assertNotIn("\r", text)
        self.assertNotIn("\x1b", text)
        lines = text.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("1/10 (10%)", lines[0])
        self.assertIn("6/10 (60%)", lines[1])
        self.assertIn("10/10 (100%)", lines[2])

    def test_auto_tty_respects_no_color(self) -> None:
        tty_stream = FakeTTYStream(tty=True)
        prev = os.environ.get("NO_COLOR")
        try:
            os.environ.pop("NO_COLOR", None)
            bar_tty = InlineProgressBar("Test", 2, stream=tty_stream)
            self.assertTrue(bar_tty.tty)

            os.environ["NO_COLOR"] = "1"
            bar_no_color = InlineProgressBar("Test", 2, stream=tty_stream)
            self.assertFalse(bar_no_color.tty)
        finally:
            if prev is None:
                os.environ.pop("NO_COLOR", None)
            else:
                os.environ["NO_COLOR"] = prev

    def test_zero_total_and_zero_elapsed_do_not_divide_by_zero(self) -> None:
        clock = FakeClock(50.0)
        buf = io.StringIO()
        bar_zero = InlineProgressBar("Empty", 0, stream=buf, tty=False, clock=clock)
        bar_zero.update(0)
        bar_zero.finish("nothing to fetch")
        text = buf.getvalue()
        self.assertIn("0/0 (100%)", text)
        self.assertIn("ETA 0s", text)

        buf2 = io.StringIO()
        bar_fast = InlineProgressBar("Fast", 5, stream=buf2, tty=False, clock=clock)
        bar_fast.update(0, "starting")
        bar_fast.update(1, "same instant", force=True)
        out2 = buf2.getvalue()
        self.assertIn("elapsed 0s · ETA --", out2)

    def test_callback_adapter_and_detail_sanitization(self) -> None:
        clock = FakeClock(0.0)
        buf = io.StringIO()
        bar = InlineProgressBar("Overviews", 0, stream=buf, tty=False, clock=clock)
        clock.advance(1.0)
        bar(2, 4, "Song\r\n\x1b[31mRed\x1b[0m", "ok")
        bar.finish()
        text = buf.getvalue()
        self.assertNotIn("\r", text)
        self.assertNotIn("\x1b", text)
        self.assertIn("2/4 (50%)", text)
        self.assertIn("Song  Red · ok", text)


class SkipBreakdownTests(unittest.TestCase):
    def test_empty_when_all_zero(self) -> None:
        self.assertEqual(format_skip_breakdown({}), "")
        self.assertEqual(
            format_skip_breakdown(
                {"cached": 0, "miss_cached": 0, "no_match": 0, "failed": 0}
            ),
            "",
        )

    def test_formats_nonzero_reasons_in_order(self) -> None:
        got = format_skip_breakdown(
            {
                "cached": 12,
                "miss_cached": 3,
                "no_match": 2,
                "ambiguous": 1,
                "failed": 4,
                "skipped": 5,
            }
        )
        self.assertEqual(
            got,
            "12 cached, 3 90d miss, 2 no strict match, 1 ambiguous, 4 failed, 5 skipped",
        )

    def test_avoids_double_counting_when_cached_hit_present(self) -> None:
        got = format_skip_breakdown(
            {"cached": 15, "cached_hit": 10, "miss_cached": 5, "no_match": 1}
        )
        self.assertEqual(got, "10 cached, 5 90d miss, 1 no strict match")

    def test_ignores_bool_and_negative_values(self) -> None:
        got = format_skip_breakdown(
            {"cached": True, "miss_cached": -2, "failed": 2}  # type: ignore[dict-item]
        )
        self.assertEqual(got, "2 failed")


if __name__ == "__main__":
    unittest.main()
