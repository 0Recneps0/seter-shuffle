"""Tests for the 2026-12-02 Flow arc shapes.

Flow used to aim at one fixed arc (45..90..40, rise for the first
two thirds, then fall). Spencer can now pick the shape of the
energy path: arc (the original, still the default), rise (a steady
40..90 climb, for getting going), fall (a steady 90..40 wind-down,
for evenings), or wave (two peaks, 45..90..55..90..40). The shape
is a Settings value (flow_shape), a --flow-shape CLI flag, a
SETER_FLOW_SHAPE env var, and a menu option (17, cycles the four).

The tests pin the targets for each shape, the walk direction each
shape implies, the end-to-end order each shape produces, and the
fallback: an unknown shape reads as arc everywhere, so a bad
setting can never break Flow. No test here touches Music or the
network. Standard library only.
"""

from __future__ import annotations

import os
import random
import unittest
from pathlib import Path
from unittest import mock

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seter_shuffle.cli import _settings_from, build_parser
from seter_shuffle.flow import (
    FLOW_SHAPES,
    _arc_direction,
    _arc_target,
    flow_order,
    flow_target_energy,
    normalize_flow_shape,
    prepare_flow,
)
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

TOTAL = 9
GRADED = [40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90]
# One pool value per 5-energy step, so every target has a song
# within 2.5 and the walk's shape is visible in the order itself.
GROUPS = [1] * len(GRADED)
YEARS: list[int | None] = [None] * len(GRADED)
KEYS = [""] * len(GRADED)


def _targets(shape: str, total: int = TOTAL) -> list[float]:
    return [flow_target_energy(p, total, shape) for p in range(1, total + 1)]


def _track(i: int, bpm: float) -> Track:
    # BPM path energies with genre rock, 5 plays, rating 60:
    # bpm 70 -> 33, bpm 110 -> 63, bpm 155 -> 93. No recency or
    # skip term touches the BPM path, so these are exact.
    return Track(
        persistent_id=f"t{i}",
        name=f"s{i}",
        artist=f"artist{i}",
        album="",
        genre="rock",
        bpm=bpm,
        played_count=5,
        rating=60,
        favorited=False,
        enabled=True,
        disliked=False,
        skipped_count=0,
        played_date=None,
        date_added=None,
        year=2020,
    )


def _banded_library() -> list[Track]:
    # 10 cold, 10 mid, 10 hot: every shape has material to work with.
    bpms = [70.0] * 10 + [110.0] * 10 + [155.0] * 10
    return [_track(i, bpm) for i, bpm in enumerate(bpms)]


class FlowShapeTargetsTests(unittest.TestCase):
    def test_arc_targets_unchanged(self):
        # The original arc, pinned exactly as test_core pins it.
        self.assertAlmostEqual(flow_target_energy(1, 1), 50.0)
        self.assertAlmostEqual(flow_target_energy(1, 9), 45.0)
        self.assertAlmostEqual(flow_target_energy(6, 9), 90.0)
        self.assertAlmostEqual(flow_target_energy(9, 9), 40.0)
        self.assertAlmostEqual(flow_target_energy(2, 2), 90.0)
        self.assertAlmostEqual(flow_target_energy(1, 9, "arc"), 45.0)
        self.assertAlmostEqual(flow_target_energy(9, 9, "arc"), 40.0)

    def test_rise_targets(self):
        targets = _targets("rise")
        self.assertAlmostEqual(targets[0], 40.0)
        self.assertAlmostEqual(targets[-1], 90.0)
        self.assertAlmostEqual(targets[4], 65.0)
        for a, b in zip(targets, targets[1:]):
            self.assertLess(a, b)

    def test_fall_targets(self):
        targets = _targets("fall")
        self.assertAlmostEqual(targets[0], 90.0)
        self.assertAlmostEqual(targets[-1], 40.0)
        self.assertAlmostEqual(targets[4], 65.0)
        for a, b in zip(targets, targets[1:]):
            self.assertGreater(a, b)

    def test_wave_targets(self):
        targets = _targets("wave")
        self.assertAlmostEqual(targets[0], 45.0)
        self.assertAlmostEqual(targets[2], 90.0)  # first peak, 1/4 in
        self.assertAlmostEqual(targets[4], 55.0)  # the dip, halfway
        self.assertAlmostEqual(targets[6], 90.0)  # second peak, 3/4 in
        self.assertAlmostEqual(targets[-1], 40.0)
        self.assertLess(targets[4], targets[2])
        self.assertLess(targets[4], targets[6])

    def test_single_song_is_50_for_every_shape(self):
        for shape in FLOW_SHAPES:
            self.assertEqual(flow_target_energy(1, 1, shape), 50.0)

    def test_unknown_shape_reads_as_arc(self):
        self.assertEqual(normalize_flow_shape("sideways"), "arc")
        self.assertEqual(normalize_flow_shape(None), "arc")
        self.assertEqual(normalize_flow_shape(""), "arc")
        self.assertEqual(normalize_flow_shape(" RISE "), "rise")
        for p in range(1, TOTAL + 1):
            self.assertAlmostEqual(
                flow_target_energy(p, TOTAL, "sideways"),
                flow_target_energy(p, TOTAL, "arc"),
            )


class FlowShapeDirectionTests(unittest.TestCase):
    def test_rise_direction_is_up_until_the_last_slot(self):
        for p in range(1, TOTAL):
            self.assertEqual(_arc_direction(p, TOTAL, None, None, "rise"), 1)
        self.assertEqual(_arc_direction(TOTAL, TOTAL, None, None, "rise"), 1)

    def test_fall_direction_is_down(self):
        for p in range(1, TOTAL + 1):
            self.assertEqual(_arc_direction(p, TOTAL, None, None, "fall"), -1)

    def test_wave_direction_turns_at_each_peak_and_dip(self):
        # Wave targets for 9: 45, 67.5, 90, 72.5, 55, 72.5, 90, 65, 40.
        self.assertEqual(_arc_direction(1, TOTAL, None, None, "wave"), 1)
        self.assertEqual(_arc_direction(3, TOTAL, None, None, "wave"), -1)
        self.assertEqual(_arc_direction(5, TOTAL, None, None, "wave"), 1)
        self.assertEqual(_arc_direction(7, TOTAL, None, None, "wave"), -1)
        self.assertEqual(_arc_direction(9, TOTAL, None, None, "wave"), -1)

    def test_default_direction_is_still_arc(self):
        self.assertEqual(_arc_direction(1, TOTAL, None, None), 1)
        self.assertEqual(_arc_direction(6, TOTAL, None, None), -1)

    def test_rescaled_targets_follow_the_shape(self):
        # Rescaling maps the shape's fixed 40..90 range onto [lo, hi].
        self.assertAlmostEqual(_arc_target(1, TOTAL, 50, 70, "rise"), 50.0)
        self.assertAlmostEqual(_arc_target(9, TOTAL, 50, 70, "rise"), 70.0)
        self.assertAlmostEqual(_arc_target(1, TOTAL, 50, 70, "fall"), 70.0)
        self.assertAlmostEqual(_arc_target(9, TOTAL, 50, 70, "fall"), 50.0)
        self.assertAlmostEqual(_arc_target(3, TOTAL, 50, 70, "wave"), 70.0)
        self.assertAlmostEqual(_arc_target(5, TOTAL, 50, 70, "wave"), 56.0)


class FlowShapeOrderTests(unittest.TestCase):
    def _ordered_energies(self, shape: str, total: int = 9) -> list[int]:
        order = flow_order(
            GRADED, GROUPS, YEARS, KEYS, total, spacing=2, shape=shape
        )
        return [GRADED[i] for i in order]

    def test_rise_order_climbs(self):
        energies = self._ordered_energies("rise")
        self.assertEqual(energies, sorted(energies))
        self.assertEqual(energies[0], 40)
        self.assertEqual(energies[-1], 90)

    def test_fall_order_winds_down(self):
        energies = self._ordered_energies("fall")
        self.assertEqual(energies, sorted(energies, reverse=True))
        self.assertEqual(energies[0], 90)
        self.assertEqual(energies[-1], 40)

    def test_wave_order_has_two_peaks(self):
        energies = self._ordered_energies("wave")
        self.assertEqual(energies[0], 45)
        self.assertEqual(energies[-1], 40)
        self.assertIn(90, energies)
        # Two separate climbs: a dip between the peaks.
        first_peak = energies.index(90)
        self.assertLess(energies[first_peak + 1], 90)
        self.assertLess(min(energies), 50)

    def test_default_order_is_arc(self):
        default = flow_order(GRADED, GROUPS, YEARS, KEYS, 9, spacing=2)
        arc = flow_order(GRADED, GROUPS, YEARS, KEYS, 9, spacing=2, shape="arc")
        self.assertEqual(default, arc)

    def test_unknown_shape_orders_as_arc(self):
        unknown = flow_order(
            GRADED, GROUPS, YEARS, KEYS, 9, spacing=2, shape="sideways"
        )
        arc = flow_order(GRADED, GROUPS, YEARS, KEYS, 9, spacing=2, shape="arc")
        self.assertEqual(unknown, arc)


class FlowShapeEndToEndTests(unittest.TestCase):
    def _run(self, shape: str) -> list[int]:
        _ordered, energies, _n = prepare_flow(
            _banded_library(),
            Settings(flow_size=12, flow_pool_max=0, flow_shape=shape),
            random.Random(7),
        )
        return energies

    def _mean_error(self, energies: list[int], shape: str) -> float:
        total = len(energies)
        return sum(
            abs(e - flow_target_energy(p + 1, total, shape))
            for p, e in enumerate(energies)
        ) / total

    def test_rise_flow_climbs_end_to_end(self):
        energies = self._run("rise")
        self.assertEqual(len(energies), 12)
        self.assertLessEqual(energies[0], 45)
        self.assertGreaterEqual(energies[-1], 85)
        # The rise order tracks the rise targets better than the
        # fall or arc targets: the shape is what steers it.
        self.assertLess(self._mean_error(energies, "rise"), self._mean_error(energies, "fall"))
        self.assertLess(self._mean_error(energies, "rise"), self._mean_error(energies, "arc"))

    def test_fall_flow_winds_down_end_to_end(self):
        energies = self._run("fall")
        self.assertEqual(len(energies), 12)
        self.assertGreaterEqual(energies[0], 85)
        self.assertLessEqual(energies[-1], 45)
        self.assertLess(self._mean_error(energies, "fall"), self._mean_error(energies, "rise"))
        self.assertLess(self._mean_error(energies, "fall"), self._mean_error(energies, "arc"))

    def test_wave_flow_peaks_twice_end_to_end(self):
        energies = self._run("wave")
        self.assertEqual(len(energies), 12)
        self.assertEqual(energies[0], 33)
        self.assertIn(93, energies)
        self.assertLessEqual(energies[-1], 45)

    def test_default_flow_is_still_arc_end_to_end(self):
        default = prepare_flow(
            _banded_library(),
            Settings(flow_size=12, flow_pool_max=0),
            random.Random(7),
        )[1]
        arc = self._run("arc")
        self.assertEqual(default, arc)


class FlowShapeCliTests(unittest.TestCase):
    def _settings(self, argv, env=None):
        with mock.patch.dict(os.environ, env or {}, clear=False):
            args = build_parser().parse_args(argv)
            return _settings_from(args)

    def test_flag_sets_shape(self):
        settings = self._settings(
            ["flow", "--library", "x", "--flow-shape", "rise"]
        )
        self.assertEqual(settings.flow_shape, "rise")

    def test_env_sets_shape(self):
        settings = self._settings(
            ["flow", "--library", "x"], {"SETER_FLOW_SHAPE": "fall"}
        )
        self.assertEqual(settings.flow_shape, "fall")

    def test_flag_wins_over_env(self):
        settings = self._settings(
            ["flow", "--library", "x", "--flow-shape", "wave"],
            {"SETER_FLOW_SHAPE": "rise"},
        )
        self.assertEqual(settings.flow_shape, "wave")

    def test_garbage_env_reads_as_arc(self):
        settings = self._settings(
            ["flow", "--library", "x"], {"SETER_FLOW_SHAPE": "sideways"}
        )
        self.assertEqual(settings.flow_shape, "arc")

    def test_bad_flag_value_is_rejected(self):
        with self.assertRaises(SystemExit):
            build_parser().parse_args(
                ["flow", "--library", "x", "--flow-shape", "sideways"]
            )

    def test_default_is_arc(self):
        settings = self._settings(["flow", "--library", "x"])
        self.assertEqual(settings.flow_shape, "arc")
        self.assertEqual(Settings().flow_shape, "arc")


if __name__ == "__main__":
    unittest.main()
