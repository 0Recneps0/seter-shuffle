"""Shuffle/Rediscover runtime lines + split-collabs summaries
(2026-12-19 experimental).

Flow previews have printed a runtime line since 2026-12-11, but
shuffle and Rediscover previews only said how many songs they
picked, so a sized shuffle or a Rediscover list hid how long it
plays. Both now print the same shared runtime line under their
own label (seter_shuffle/runtime.py; Flow delegates to it, so the
three estimates cannot drift).

Fixed alongside: shuffle_summary and rediscover_summary ignored
split_collabs while the spacing/caps they describe honored it, so
with split-collabs on the shuffle summary reported clashes the
spacing pass had separated and split one artist across collab
strings, and the Rediscover max-per-artist could read lower than
the cap the picks were held to.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from seter_shuffle.flow import flow_runtime_summary
from seter_shuffle.rediscover import rediscover_summary
from seter_shuffle.runtime import runtime_summary
from seter_shuffle.shuffle import shuffle_summary
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _track(pid: str, artist: str = "Artist", duration=None, **fields) -> Track:
    return Track(
        persistent_id=pid,
        name=f"Song {pid}",
        artist=artist,
        duration_seconds=duration,
        **fields,
    )


class RuntimeSummaryTests(unittest.TestCase):
    def test_labels_share_one_estimate(self):
        tracks = [_track(f"T{i}", duration=180.0) for i in range(10)]
        self.assertEqual(
            runtime_summary(tracks, "Shuffle"),
            "Shuffle runtime: about 30m of music "
            "(10 songs, durations known for 10).",
        )
        self.assertEqual(
            runtime_summary(tracks, "Rediscover"),
            "Rediscover runtime: about 30m of music "
            "(10 songs, durations known for 10).",
        )
        # Flow's line is the same estimate under its own label.
        self.assertEqual(
            flow_runtime_summary(tracks),
            "Flow runtime: about 30m of music "
            "(10 songs, durations known for 10).",
        )

    def test_hours_and_seconds_spans(self):
        long = [_track(f"T{i}", duration=360.0) for i in range(15)]
        self.assertIn("about 1h 30m", runtime_summary(long, "Shuffle"))
        short = [_track("T1", duration=42.0)]
        self.assertEqual(
            runtime_summary(short, "Shuffle"),
            "Shuffle runtime: about 42s of music "
            "(1 song, durations known for 1).",
        )

    def test_missing_duration_estimated_at_median_and_counted(self):
        tracks = [_track(f"T{i}", duration=120.0) for i in range(9)]
        tracks.append(_track("T9", duration=None))
        self.assertEqual(
            runtime_summary(tracks, "Rediscover"),
            "Rediscover runtime: about 20m of music "
            "(10 songs, durations known for 9).",
        )

    def test_below_coverage_and_empty_print_nothing(self):
        self.assertIsNone(runtime_summary([], "Shuffle"))
        tracks = [_track(f"T{i}", duration=180.0) for i in range(7)]
        tracks += [_track(f"X{i}", duration=None) for i in range(3)]
        self.assertIsNone(runtime_summary(tracks, "Shuffle"))
        # Exactly 80% known still prints.
        tracks = [_track(f"T{i}", duration=180.0) for i in range(8)]
        tracks += [_track(f"X{i}", duration=None) for i in range(2)]
        self.assertIsNotNone(runtime_summary(tracks, "Shuffle"))

    def test_unusable_durations_never_count(self):
        tracks = [
            _track("T1", duration=180.0),
            _track("T2", duration=180.0),
            _track("T3", duration=180.0),
            _track("T4", duration=180.0),
            _track("T5", duration=math.nan),
        ]
        self.assertEqual(
            runtime_summary(tracks, "Shuffle"),
            "Shuffle runtime: about 15m of music "
            "(5 songs, durations known for 4).",
        )
        for bad in (0, -5, math.inf, True, None):
            with self.subTest(bad=bad):
                self.assertIsNone(
                    runtime_summary([_track("T1", duration=bad)], "Shuffle")
                )


class SplitCollabsSummaryTests(unittest.TestCase):
    def test_shuffle_summary_counts_collabs_as_primary_artist(self):
        tracks = [
            _track("T1", artist="A & B"),
            _track("T2", artist="C"),
            _track("T3", artist="A"),
            _track("T4", artist="D"),
            _track("T5", artist="A x E"),
        ]
        # Without split-collabs these are five distinct artists and
        # no clash; with it, A recurs within spacing 2 at #1 and #3.
        self.assertIn("5 artists", shuffle_summary(tracks, 2))
        self.assertIn(
            "0 same-artist clashes", shuffle_summary(tracks, 2)
        )
        split = shuffle_summary(tracks, 2, split_collabs=True)
        self.assertIn("3 artists", split)
        self.assertIn("2 same-artist clashes within spacing 2", split)
        self.assertIn("max 3 by one artist", split)

    def test_rediscover_summary_counts_collabs_as_primary_artist(self):
        picks = [
            _track("T1", artist="A & B"),
            _track("T2", artist="A"),
            _track("T3", artist="A x E"),
            _track("T4", artist="C"),
        ]
        self.assertIn(
            "max 1 per artist", rediscover_summary(picks, NOW)
        )
        self.assertIn(
            "max 3 per artist",
            rediscover_summary(picks, NOW, split_collabs=True),
        )


class CliRuntimeLineTests(unittest.TestCase):
    def _dump(self, tmp: str, count: int = 10) -> Path:
        tracks = [
            {
                "persistent_id": f"P{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i}",
                "enabled": True,
                "disliked": False,
                "played_count": 0,
                "duration_ms": 180000,
            }
            for i in range(count)
        ]
        path = Path(tmp) / "library.json"
        path.write_text(json.dumps({"tracks": tracks}), encoding="utf-8")
        return path

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "seter_shuffle.cli", *args],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )

    def test_shuffle_preview_prints_runtime_after_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(
                "shuffle-preview", "--library", str(self._dump(tmp)),
                "--seed", "42", "--size", "10",
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertTrue(lines[-2].startswith("Shuffle: 10 songs,"))
        self.assertEqual(
            lines[-1],
            "Shuffle runtime: about 30m of music "
            "(10 songs, durations known for 10).",
        )

    def test_rediscover_preview_prints_runtime_after_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(
                "rediscover-preview", "--library", str(self._dump(tmp)),
                "--seed", "42",
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertTrue(lines[-2].startswith("Rediscover picks:"))
        self.assertEqual(
            lines[-1],
            "Rediscover runtime: about 30m of music "
            "(10 songs, durations known for 10).",
        )

    def test_no_durations_no_runtime_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.json"
            path.write_text(
                json.dumps({"tracks": [
                    {"persistent_id": "P1", "name": "S", "artist": "A",
                     "enabled": True, "disliked": False},
                ]}),
                encoding="utf-8",
            )
            result = self._run(
                "shuffle-preview", "--library", str(path), "--seed", "1",
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("runtime", result.stdout)


if __name__ == "__main__":
    unittest.main()
