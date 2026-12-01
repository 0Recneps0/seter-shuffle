"""Tests for the 2026-11-30 Flow stratified pool draw.

When more songs are eligible than `flow_pool_max`, the pool used to
be a uniform random draw. In a library where hot or cold songs are
rare, that draw can leave the pool with too few of them for the arc
to rise or fall: measured here before the fix, a 10,000-song library
that is 98% mid-energy came back with the arc peaking at 63 instead
of 90 and ending at 63 instead of 33 on the worst of 30 seeds, while
a balanced library was fine. The pool is now drawn stratified by
energy band (cold / low / mid / hot get equal shares, with leftover
slots filled by a uniform draw over what is left), so the pool
always holds hot and cold material for the arc to work with, and a
balanced library is unaffected.

The tests pin the draw itself (quotas, shortfall redistribution,
empty bands, determinism) and the end-to-end arc on skewed and
balanced libraries. No test here touches Music or the network.
Standard library only.
"""

from __future__ import annotations

import random
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seter_shuffle.flow import draw_flow_pool, flow_target_energy, prepare_flow
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

COLD = 33  # bpm 70: base 25 + rock nudge 8
MID = 63  # bpm 110: base 55 + rock nudge 8
HOT = 93  # bpm 155: base 85 + rock nudge 8


def _track(i: int, bpm: float) -> Track:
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


def _library(n: int, band_of) -> list[Track]:
    bpms = {"cold": 70.0, "mid": 110.0, "hot": 155.0}
    return [_track(i, bpms[band_of(i)]) for i in range(n)]


def _skewed_library(n: int = 10000) -> list[Track]:
    # 98% mid, 1% cold, 1% hot: the library the uniform draw starved.
    def band_of(i: int) -> str:
        r = i % 100
        if r < 98:
            return "mid"
        return "cold" if r == 98 else "hot"

    return _library(n, band_of)


def _balanced_library(n: int = 5000) -> list[Track]:
    def band_of(i: int) -> str:
        r = i % 100
        if r < 60:
            return "mid"
        return "cold" if r < 80 else "hot"

    return _library(n, band_of)


def _arc_error(energies: list[int]) -> float:
    total = len(energies)
    return sum(
        abs(e - flow_target_energy(p + 1, total))
        for p, e in enumerate(energies)
    ) / total


class DrawFlowPoolTests(unittest.TestCase):
    def test_no_cap_returns_everything_in_order(self):
        energies = [COLD, MID, HOT] * 10
        self.assertEqual(
            draw_flow_pool(energies, 0, random.Random(1)), list(range(30))
        )
        self.assertEqual(
            draw_flow_pool(energies, 30, random.Random(1)), list(range(30))
        )
        self.assertEqual(
            draw_flow_pool(energies, 100, random.Random(1)), list(range(30))
        )

    def test_skewed_pool_gives_each_band_its_share(self):
        energies = [MID] * 9800 + [COLD] * 100 + [HOT] * 100
        pool = draw_flow_pool(energies, 400, random.Random(3))
        self.assertEqual(len(pool), 400)
        self.assertEqual(len(set(pool)), 400)
        self.assertTrue(all(0 <= i < len(energies) for i in pool))
        cold_idx = set(range(9800, 9900))
        hot_idx = set(range(9900, 10000))
        # Each rare band has exactly its 100-song quota in the pool:
        # a uniform draw would hold about 4 of each.
        self.assertEqual(len(cold_idx & set(pool)), 100)
        self.assertEqual(len(hot_idx & set(pool)), 100)

    def test_shortfall_redistributes_to_the_rest(self):
        # Only 10 cold songs: the cold band gives up 90 slots, and
        # the pool still reaches its size from the other bands.
        energies = [COLD] * 10 + [MID] * 990
        pool = draw_flow_pool(energies, 400, random.Random(3))
        self.assertEqual(len(pool), 400)
        self.assertEqual(len(set(pool)), 400)
        self.assertEqual(len(set(range(10)) & set(pool)), 10)

    def test_empty_band_is_not_an_error(self):
        # No song in the 40-60 band at all: the pool still fills.
        energies = [COLD] * 100 + [MID] * 500 + [HOT] * 100
        pool = draw_flow_pool(energies, 400, random.Random(3))
        self.assertEqual(len(pool), 400)
        self.assertEqual(len(set(pool)), 400)

    def test_out_of_range_energies_land_in_edge_bands(self):
        energies = [0] * 10 + [150] * 10 + [50] * 400
        pool = draw_flow_pool(energies, 40, random.Random(3))
        self.assertEqual(len(pool), 40)
        self.assertEqual(len(set(range(10)) & set(pool)), 10)
        self.assertEqual(len(set(range(10, 20)) & set(pool)), 10)

    def test_same_seed_same_pool(self):
        energies = [MID] * 900 + [COLD] * 50 + [HOT] * 50
        first = draw_flow_pool(energies, 400, random.Random(7))
        second = draw_flow_pool(energies, 400, random.Random(7))
        self.assertEqual(first, second)


class StratifiedFlowIntegrationTests(unittest.TestCase):
    SETTINGS = Settings(flow_size=50, flow_pool_max=400)

    def _run(self, library, seeds=30):
        peaks, ends, errors = [], [], []
        for seed in range(seeds):
            _ordered, energies, _n = prepare_flow(
                library, self.SETTINGS, random.Random(seed)
            )
            self.assertEqual(len(energies), 50)
            peaks.append(max(energies))
            ends.append(energies[-1])
            errors.append(_arc_error(energies))
        return peaks, ends, errors

    def test_skewed_library_arc_rises_and_falls_every_seed(self):
        peaks, ends, errors = self._run(_skewed_library())
        # Before the fix the worst seed peaked at 63 and ended at 63
        # (mean arc error 11.40); the stratified pool reaches the hot
        # band at the peak and the cold band at the tail every time.
        self.assertEqual(min(peaks), HOT)
        self.assertEqual(max(ends), COLD)
        self.assertLess(sum(errors) / len(errors), 9.0)

    def test_balanced_library_arc_is_unchanged(self):
        peaks, ends, errors = self._run(_balanced_library())
        self.assertEqual(min(peaks), HOT)
        self.assertEqual(max(ends), COLD)
        # The same arc fit the uniform draw gave on this library.
        self.assertLess(sum(errors) / len(errors), 9.0)

    def test_all_mid_library_still_completes(self):
        # One band only: every quota shortfall redistributes, and
        # Flow still returns a full order instead of stalling.
        library = _library(1000, lambda i: "mid")
        ordered, energies, _n = prepare_flow(
            library, self.SETTINGS, random.Random(1)
        )
        self.assertEqual(len(ordered), 50)
        self.assertTrue(all(e == MID for e in energies))


if __name__ == "__main__":
    unittest.main()
