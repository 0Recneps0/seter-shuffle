"""Flow genre streak + share cost (2026-12-20 experimental).

The genre term charged 0 for staying in the previous pick's
group and 3/8 for switching, so once the walk landed in a group
it never left while that group had arc-fitting songs: a pool
half hip-hop and half rock came back 50 of 50 one genre. The
walk now charges escalating extra for extending a same-group
run past four, plus a share cost for a group picked ahead of
its share of the pool (so a 90/10 library does not come back
half minority genre), and the polish pass charges the same
streak term so reordering cannot re-cluster the blocks. Group 7
(anything else, blank tags included) never counts. The variety
line ends with the longest known-genre run.
"""

from __future__ import annotations

import collections
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.flow import (
    _genre_share_cost,
    _genre_streak_cost,
    flow_order,
    flow_variety_summary,
)
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]


def genre_pool(seed: int, groups: list[int]):
    rng = random.Random(seed)
    energies = [rng.randint(35, 95) for _ in groups]
    return energies, groups


def run_order(seed: int, groups: list[int]):
    energies, groups = genre_pool(seed, groups)
    n = len(groups)
    return flow_order(
        energies, groups, [2020] * n,
        [f"a{i}" for i in range(n)], 50, 2,
        album_keys=[f"al{i}" for i in range(n)],
    ), groups


def longest_run(order, groups) -> int:
    best = current = 1
    for a, b in zip(order, order[1:]):
        current = current + 1 if groups[a] == groups[b] else 1
        best = max(best, current)
    return best


class FlowGenreStreakTests(unittest.TestCase):
    def test_streak_cost_escalates_after_four_free_and_caps(self):
        self.assertEqual(
            [_genre_streak_cost(n) for n in range(8)],
            [0, 0, 0, 0, 6, 12, 18, 24],
        )
        # Capped: a run far past the cap charges the same as at it.
        self.assertEqual(_genre_streak_cost(100), _genre_streak_cost(12))

    def test_share_cost_charges_only_excess_over_pool_share(self):
        # Balanced pool: first pick of a group is half a pick
        # ahead, a run of four is two and a half ahead.
        self.assertEqual(_genre_share_cost(0, 0, 0.5), 1.5)
        self.assertEqual(_genre_share_cost(4, 4, 0.5), 7.5)
        # Behind share (or exactly the only group) is free.
        self.assertEqual(_genre_share_cost(0, 9, 0.5), 0.0)
        self.assertEqual(_genre_share_cost(9, 9, 1.0), 0.0)
        # A 90% group's excess grows a tenth of a pick per song.
        self.assertAlmostEqual(_genre_share_cost(9, 9, 0.9), 3.0)

    def test_balanced_pool_no_longer_one_genre(self):
        # Before this build: 50 of 50 one genre, run of 50, every
        # seed. Now both genres land near half, in short blocks.
        groups = [2] * 200 + [1] * 200
        for seed in range(10):
            order, groups = run_order(seed, groups)
            counts = collections.Counter(groups[i] for i in order)
            self.assertEqual(len(order), 50)
            self.assertLessEqual(max(counts.values()), 30, f"seed {seed}")
            self.assertLessEqual(longest_run(order, groups), 6,
                                 f"seed {seed}")

    def test_lopsided_pool_keeps_roughly_its_proportions(self):
        # A streak cap alone handed ~42% of the set to the 10%
        # genre; the share cost keeps the majority dominant while
        # still breaking its run.
        groups = [2] * 360 + [1] * 40
        for seed in range(10):
            order, groups = run_order(seed, groups)
            counts = collections.Counter(groups[i] for i in order)
            self.assertGreaterEqual(counts[2], 35, f"seed {seed}")
            self.assertGreaterEqual(counts[1], 3, f"seed {seed}")
            self.assertLessEqual(longest_run(order, groups), 10,
                                 f"seed {seed}")

    def test_four_genre_pool_uses_all_four(self):
        groups = [2] * 100 + [1] * 100 + [3] * 100 + [4] * 100
        for seed in range(5):
            order, groups = run_order(seed, groups)
            counts = collections.Counter(groups[i] for i in order)
            self.assertEqual(len(counts), 4, f"seed {seed}")
            self.assertLessEqual(longest_run(order, groups), 6,
                                 f"seed {seed}")

    def test_one_genre_and_unknown_pools_rank_as_before(self):
        # Every candidate pays the streak/share alike in a
        # one-genre pool, and group 7 never pays at all, so the
        # two orders must be identical on the same energies.
        rng = random.Random(7)
        energies = [rng.randint(35, 95) for _ in range(120)]
        keys = [f"a{i}" for i in range(120)]
        albums = [f"al{i}" for i in range(120)]
        known = flow_order(energies, [2] * 120, [2020] * 120, keys,
                           50, 2, album_keys=albums)
        unknown = flow_order(energies, [7] * 120, [2020] * 120, keys,
                             50, 2, album_keys=albums)
        self.assertEqual(len(known), 50)
        self.assertEqual(known, unknown)

    def test_variety_summary_longest_genre_run(self):
        tracks = [
            Track(persistent_id="1", name="A", artist="X",
                  genre="Hip-Hop"),
            Track(persistent_id="2", name="B", artist="Y",
                  genre="hip hop"),
            Track(persistent_id="3", name="C", artist="Z",
                  genre="Rap"),
            Track(persistent_id="4", name="D", artist="W",
                  genre="Rock"),
            # Blank genre breaks the run and never counts itself.
            Track(persistent_id="5", name="E", artist="V", genre=""),
            Track(persistent_id="6", name="F", artist="U",
                  genre="Rock"),
        ]
        self.assertEqual(
            flow_variety_summary(tracks),
            "Flow variety: 6 artists, max 1 by one artist, "
            "longest genre run 3.",
        )
        # No known genre at all: the clause is left out.
        untagged = [
            Track(persistent_id="1", name="A", artist="X", genre=""),
            Track(persistent_id="2", name="B", artist="Y", genre=""),
        ]
        self.assertEqual(
            flow_variety_summary(untagged),
            "Flow variety: 2 artists, max 1 by one artist.",
        )

    def test_cli_flow_preview_prints_genre_run(self):
        records = []
        bpms = [70, 90, 110, 130, 150, 170]
        for i in range(60):
            records.append({
                "persistent_id": f"T{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i}",
                "album": f"Album {i}",
                "genre": "Hip-Hop" if i < 30 else "Rock",
                "bpm": bpms[i % len(bpms)],
                "played_count": 0,
                "rating": 0,
            })
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "lib.json"
            lib.write_text(json.dumps(records), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "seter_shuffle.cli", "flowPreview",
                 "--library", str(lib),
                 "--out", str(Path(tmp) / "order.json"),
                 "--order-txt", str(Path(tmp) / "order.txt")],
                capture_output=True, text=True, cwd=ROOT,
                env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)},
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        variety = [line for line in proc.stdout.splitlines()
                   if line.startswith("Flow variety:")]
        self.assertEqual(len(variety), 1)
        self.assertIn("longest genre run", variety[0])


if __name__ == "__main__":
    unittest.main()
