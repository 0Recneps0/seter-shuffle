"""Time-aware Flow arc + runtime line (2026-12-11 experimental).

The arc used to advance by song count, so a set whose opening songs
run long peaked late in listening time and a set of short openers
peaked early. When at least 80% of the pool carries a usable
duration, the walk now advances the arc by elapsed listening time
(elapsed plus one pool-median duration per remaining slot, picked
durations capped to [median/3, 3x median]); below that coverage it
is the old count-based walk exactly. flow/flowPreview also print
the set's runtime when the ordered songs carry enough durations.
"""

from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.flow import (
    flow_order,
    flow_runtime_summary,
    flow_target_energy_fraction,
    prepare_flow,
)
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]


def _walk(energies, durations=None, total=50, shape="arc"):
    n = len(energies)
    return flow_order(
        energies,
        [7] * n,
        [None] * n,
        [f"artist{i}" for i in range(n)],
        total,
        2,
        album_keys=[f"album{i}" for i in range(n)],
        shape=shape,
        durations=durations,
    )


def _time_rms(order, energies, durations):
    """Time-weighted RMS distance from the ideal arc, by runtime."""
    total = sum(durations[i] for i in order)
    elapsed = 0.0
    squared = 0.0
    for i in order:
        mid = (elapsed + durations[i] / 2.0) / total
        squared += durations[i] * (
            energies[i] - flow_target_energy_fraction(mid)
        ) ** 2
        elapsed += durations[i]
    return math.sqrt(squared / total)


def _peak_time_fraction(order, energies, durations):
    total = sum(durations[i] for i in order)
    elapsed = 0.0
    peak = max(energies[i] for i in order)
    for i in order:
        if energies[i] == peak:
            return (elapsed + durations[i] / 2.0) / total
        elapsed += durations[i]
    raise AssertionError("peak not in order")


class FractionTargetTests(unittest.TestCase):
    def test_arc_peaks_at_two_thirds(self):
        self.assertAlmostEqual(flow_target_energy_fraction(0.0), 45.0)
        self.assertAlmostEqual(flow_target_energy_fraction(2 / 3), 90.0)
        self.assertAlmostEqual(flow_target_energy_fraction(1.0), 40.0)

    def test_other_shapes(self):
        self.assertAlmostEqual(flow_target_energy_fraction(0.0, "rise"), 40.0)
        self.assertAlmostEqual(flow_target_energy_fraction(1.0, "rise"), 90.0)
        self.assertAlmostEqual(flow_target_energy_fraction(0.0, "fall"), 90.0)
        self.assertAlmostEqual(flow_target_energy_fraction(1.0, "fall"), 40.0)
        self.assertAlmostEqual(flow_target_energy_fraction(0.25, "wave"), 90.0)
        self.assertAlmostEqual(flow_target_energy_fraction(0.5, "wave"), 55.0)

    def test_fraction_clamps_and_unknown_shape_reads_as_arc(self):
        self.assertAlmostEqual(flow_target_energy_fraction(-1.0), 45.0)
        self.assertAlmostEqual(flow_target_energy_fraction(2.0), 40.0)
        self.assertAlmostEqual(
            flow_target_energy_fraction(0.5, "bogus"),
            flow_target_energy_fraction(0.5, "arc"),
        )


class TimeAwareWalkTests(unittest.TestCase):
    def setUp(self):
        # Energies spread 35..95; calm songs run 6 minutes, hot
        # songs 2, so a count-based arc peaks late in listening time.
        self.energies = [35 + (i * 60 // 199) for i in range(200)]
        self.durations = [360.0 - (e - 35) * 4.0 for e in self.energies]

    def test_peak_lands_at_two_thirds_of_runtime(self):
        order = _walk(self.energies, self.durations)
        self.assertAlmostEqual(
            _peak_time_fraction(order, self.energies, self.durations),
            2 / 3,
            delta=0.03,
        )

    def test_time_arc_tracks_ideal_better_than_count_arc(self):
        count_order = _walk(self.energies)
        time_order = _walk(self.energies, self.durations)
        self.assertLess(
            _time_rms(time_order, self.energies, self.durations),
            _time_rms(count_order, self.energies, self.durations),
        )
        # The set still completes the arc: it ends cold, not stuck
        # near the peak because the openers ran long.
        self.assertLessEqual(self.energies[time_order[-1]], 45)

    def test_short_openers_also_track_better(self):
        durations = [120.0 + (e - 35) * 4.0 for e in self.energies]
        count_order = _walk(self.energies)
        time_order = _walk(self.energies, durations)
        self.assertLess(
            _time_rms(time_order, self.energies, durations),
            _time_rms(count_order, self.energies, durations),
        )

    def test_equal_durations_still_rise_and_fall(self):
        order = _walk(self.energies, [180.0] * 200)
        picked = [self.energies[i] for i in order]
        self.assertLessEqual(picked[0], 50)
        self.assertGreaterEqual(max(picked), 88)
        self.assertLessEqual(picked[-1], 45)

    def test_sparse_durations_fall_back_to_count_arc_exactly(self):
        sparse = [180.0] * 100 + [None] * 100  # 50% coverage
        self.assertEqual(
            _walk(self.energies, sparse), _walk(self.energies)
        )

    def test_unusable_durations_fall_back_exactly(self):
        junk = [None, 0, -5, float("nan"), float("inf"), True, "180"] * 30
        self.assertEqual(
            _walk(self.energies, junk[:200]), _walk(self.energies)
        )

    def test_wrong_length_durations_fall_back_exactly(self):
        self.assertEqual(
            _walk(self.energies, [180.0] * 10), _walk(self.energies)
        )

    def test_two_song_set_keeps_count_arc(self):
        self.assertEqual(
            _walk(self.energies, self.durations, total=2),
            _walk(self.energies, total=2),
        )

    def test_one_huge_track_cannot_hijack_the_clock(self):
        # The opener is a 10-hour track at the arc's start energy.
        # Capped at 3x the median, the walk still rises gradually
        # and reaches the peak instead of jumping to the tail.
        durations = [180.0] * 200
        opener = min(
            range(200), key=lambda i: abs(self.energies[i] - 45)
        )
        durations[opener] = 36000.0
        order = _walk(self.energies, durations)
        picked = [self.energies[i] for i in order]
        self.assertEqual(order[0], opener)
        self.assertLess(picked[1], 60)
        self.assertGreaterEqual(max(picked), 88)
        self.assertLessEqual(picked[-1], 45)

    def test_shapes_work_by_time_too(self):
        for shape in ("rise", "fall", "wave"):
            order = _walk(
                self.energies, self.durations, shape=shape
            )
            self.assertEqual(len(order), 50)
            self.assertEqual(len(set(order)), 50)


class PrepareFlowTimeTests(unittest.TestCase):
    def _library(self, with_durations):
        tracks = []
        for i in range(200):
            bpm = 70 + i * 0.5
            tracks.append(
                Track(
                    persistent_id=f"t{i}",
                    name=f"song{i}",
                    artist=f"artist{i}",
                    album=f"album{i}",
                    genre="Pop",
                    bpm=bpm,
                    year=2020,
                    played_count=5,
                    duration_seconds=(
                        360.0 - (bpm - 70) * 2.4 if with_durations else None
                    ),
                )
            )
        return tracks

    def test_prepare_flow_uses_durations(self):
        settings = Settings(flow_size=50, flow_pool_max=0)
        count_ordered, count_energies, _ = prepare_flow(
            self._library(False), settings, random.Random(1)
        )
        time_ordered, time_energies, _ = prepare_flow(
            self._library(True), settings, random.Random(1)
        )
        self.assertNotEqual(
            [t.persistent_id for t in count_ordered],
            [t.persistent_id for t in time_ordered],
        )

        def rms(ordered, energies):
            durations = [360.0 - (t.bpm - 70) * 2.4 for t in ordered]
            total = sum(durations)
            elapsed = 0.0
            squared = 0.0
            for energy, duration in zip(energies, durations):
                mid = (elapsed + duration / 2.0) / total
                squared += duration * (
                    energy - flow_target_energy_fraction(mid)
                ) ** 2
                elapsed += duration
            return math.sqrt(squared / total)

        self.assertLess(
            rms(time_ordered, time_energies),
            rms(count_ordered, count_energies),
        )


class RuntimeSummaryTests(unittest.TestCase):
    def _tracks(self, durations):
        return [
            Track(persistent_id=f"t{i}", duration_seconds=d)
            for i, d in enumerate(durations)
        ]

    def test_empty_and_sparse_return_none(self):
        self.assertIsNone(flow_runtime_summary([]))
        self.assertIsNone(
            flow_runtime_summary(self._tracks([180.0, None, None]))
        )

    def test_hours_and_minutes(self):
        summary = flow_runtime_summary(self._tracks([3600.0, 2700.0]))
        self.assertEqual(
            summary,
            "Flow runtime: about 1h 45m of music "
            "(2 songs, durations known for 2).",
        )

    def test_unknown_estimated_at_median_and_said_so(self):
        # 4 of 5 known is exactly the 80% floor; the unknown song
        # counts as the 180s median: 4*180 + 180 = 15m.
        summary = flow_runtime_summary(
            self._tracks([180.0, 180.0, 180.0, 180.0, None])
        )
        self.assertEqual(
            summary,
            "Flow runtime: about 15m of music "
            "(5 songs, durations known for 4).",
        )

    def test_single_short_song(self):
        self.assertEqual(
            flow_runtime_summary(self._tracks([42.0])),
            "Flow runtime: about 42s of music "
            "(1 song, durations known for 1).",
        )


class CliRuntimeLineTests(unittest.TestCase):
    def _run_preview(self, records):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "library.json"
            lib.write_text(json.dumps(records), encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "seter_shuffle.cli", "flowPreview",
                 "--library", str(lib), "--seed", "3"],
                capture_output=True, text=True, cwd=ROOT,
                env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)},
            )

    def _records(self, with_durations):
        records = []
        for i, bpm in enumerate([70, 90, 110, 130, 150, 170] * 5):
            record = {
                "persistent_id": f"T{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i}",
                "genre": "Pop",
                "bpm": bpm,
                "played_count": 0,
                "rating": 0,
            }
            if with_durations:
                record["duration_ms"] = 180000
            records.append(record)
        return records

    def test_runtime_line_printed_with_durations(self):
        proc = self._run_preview(self._records(True))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Flow runtime: about", proc.stdout)
        # The runtime line follows the arc chart, not the song list.
        lines = proc.stdout.splitlines()
        runtime_idx = next(
            i for i, line in enumerate(lines)
            if line.startswith("Flow runtime:")
        )
        # 2026-12-18: the variety line follows the runtime line,
        # then the rough-transition report (2026-12-14).
        self.assertTrue(
            lines[runtime_idx + 1].startswith("Flow variety:")
        )
        self.assertTrue(
            lines[runtime_idx + 2].startswith("Flow transitions:")
        )

    def test_no_runtime_line_without_durations(self):
        proc = self._run_preview(self._records(False))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("Flow runtime:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
