"""Tests for the 2026-12-12 Flow polish pass.

The greedy walk picks each slot without knowing what later slots
need, so a finished order can hold a nearby swap that is plainly
better. After the walk, interior pairs within a small window are
tried as swaps and kept only when they strictly lower the order's
total cost (arc miss, directional, genre, year, flat repeat, mood,
artist/album spacing, and energy jumps past 15 between
neighbours). The opener and closer never move, and no swap may
create a back-to-back artist or album repeat the walk did not
leave.

Measured before adding it (30 seeds each, 50 picked): charging the
jump term during the walk instead bought almost no smoothness and
cost real arc accuracy (bimodal pool arc RMS 8.8 -> 10.6). The
polish pass on the same pools: small 60-song pool jumps over 20
fell 1.27 -> 0.43 per run and arc RMS 6.59 -> 6.47; bimodal jumps
2.40 -> 2.07, RMS 8.90 -> 8.78; dense pool RMS 2.11 -> 2.12 with
genre cost unchanged. Synthetic pools, not his library.

No test here touches Music or the network. Standard library only.
"""

from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import seter_shuffle.flow as flow
from seter_shuffle.flow import (
    _arc_target,
    _flow_order_cost,
    flow_order,
    flow_target_energy,
)


def walk_only(*args, **kwargs):
    """flow_order with the polish pass disabled, for comparison."""
    with mock.patch.object(
        flow, "_polish_flow_order", side_effect=lambda order, *a, **k: order
    ):
        return flow_order(*args, **kwargs)


def cost_of(order, energies, groups, years, artists, albums, spacing):
    targets = [
        _arc_target(p, len(order), None, None, "arc")
        for p in range(1, len(order) + 1)
    ]
    return _flow_order_cost(
        order, energies, groups, years, artists, albums, spacing,
        targets, None, 0,
    )


def adjacent_repeats(order, keys):
    return {
        keys[a]
        for a, b in zip(order, order[1:])
        if keys[a] != "" and keys[a] == keys[b]
    }


class PolishTests(unittest.TestCase):
    def test_polish_improves_dense_pool_arc_error(self):
        energies = [45, 50, 55, 60, 65, 70, 75, 80, 85, 90]
        n = len(energies)
        args = (energies, [7] * n, [None] * n, [""] * n, n, 3)
        polished = flow_order(*args)
        walk = walk_only(*args)
        self.assertEqual([energies[i] for i in walk],
                         [45, 50, 60, 70, 80, 90, 85, 75, 65, 55])
        self.assertEqual([energies[i] for i in polished],
                         [45, 50, 65, 70, 80, 90, 85, 75, 60, 55])

        def arc_error(order):
            return sum(
                abs(energies[i] - flow_target_energy(p + 1, n))
                for p, i in enumerate(order)
            )

        self.assertEqual(arc_error(walk), 55.0)
        self.assertEqual(arc_error(polished), 49.0)

    def test_cost_never_rises_and_ends_never_move(self):
        for seed in range(20):
            rng = random.Random(900 + seed)
            n = 120
            energies = [rng.randint(30, 98) for _ in range(n)]
            groups = [rng.randint(0, 6) for _ in range(n)]
            years = [rng.choice([None, 1995, 2005, 2015, 2023])
                     for _ in range(n)]
            artists = [f"a{i % 40}" for i in range(n)]
            albums = [f"al{i % 30}" for i in range(n)]
            args = (energies, groups, years, artists, 50, 2)
            kwargs = {"album_keys": albums}
            walk = walk_only(*args, **kwargs)
            polished = flow_order(*args, **kwargs)
            self.assertEqual(sorted(polished), sorted(walk))
            self.assertEqual(polished[0], walk[0])
            self.assertEqual(polished[-1], walk[-1])
            self.assertLessEqual(
                cost_of(polished, energies, groups, years, artists,
                        albums, 2),
                cost_of(walk, energies, groups, years, artists,
                        albums, 2) + 1e-9,
            )
            self.assertLessEqual(
                adjacent_repeats(polished, artists),
                adjacent_repeats(walk, artists),
            )
            self.assertLessEqual(
                adjacent_repeats(polished, albums),
                adjacent_repeats(walk, albums),
            )

    def test_no_new_back_to_back_artist(self):
        # The walk leaves the same-artist pair two apart; a swap
        # that put them back to back would save jump cost, and the
        # polish pass must refuse it.
        energies = [40, 55, 70, 85, 95]
        artists = ["x", "b", "y", "a", "a"]
        order = flow_order(energies, [7] * 5, [None] * 5, artists, 5, 3)
        self.assertEqual([energies[i] for i in order],
                         [40, 55, 95, 70, 85])
        self.assertEqual(adjacent_repeats(order, artists), set())

    def test_small_sets_unchanged(self):
        self.assertEqual(
            flow_order([40, 90], [7, 7], [None, None], ["", ""], 2, 2),
            [0, 1],
        )
        energies = [40, 90, 45]
        order = flow_order(energies, [7] * 3, [None] * 3, [""] * 3, 3, 2)
        self.assertEqual(order[0], walk_only(
            energies, [7] * 3, [None] * 3, [""] * 3, 3, 2)[0])
        self.assertEqual(order[-1], walk_only(
            energies, [7] * 3, [None] * 3, [""] * 3, 3, 2)[-1])

    def test_deterministic(self):
        rng = random.Random(4)
        n = 80
        energies = [rng.randint(30, 98) for _ in range(n)]
        args = (energies, [rng.randint(0, 6) for _ in range(n)],
                [None] * n, [f"a{i % 25}" for i in range(n)], 50, 2)
        self.assertEqual(flow_order(*args), flow_order(*args))

    def test_time_aware_order_still_valid(self):
        # With durations the polish targets move with the order;
        # the result is still a permutation of the walk's picks
        # with the same opener and closer.
        rng = random.Random(11)
        n = 100
        energies = [rng.randint(30, 98) for _ in range(n)]
        durations = [rng.choice([120.0, 200.0, 300.0, 480.0])
                     for _ in range(n)]
        args = (energies, [rng.randint(0, 6) for _ in range(n)],
                [None] * n, [f"a{i % 50}" for i in range(n)], 50, 2)
        kwargs = {"durations": durations}
        walk = walk_only(*args, **kwargs)
        polished = flow_order(*args, **kwargs)
        self.assertEqual(sorted(polished), sorted(walk))
        self.assertEqual(polished[0], walk[0])
        self.assertEqual(polished[-1], walk[-1])


    def test_range_targets_match_full_targets(self):
        rng = random.Random(3)
        n = 60
        durations = [rng.choice([120.0, 200.0, 300.0, 480.0])
                     for _ in range(n)]
        clock = flow._FlowClock(durations, n, 50)
        self.assertTrue(clock.active)
        order = list(range(50))
        rng.shuffle(order)
        full = clock.fraction_targets(order, None, None, "arc")
        prefix = []
        running = 0.0
        for pool_index in order:
            prefix.append(running)
            running += clock.capped_duration(pool_index)
        ranged = clock.fraction_targets_range(
            order, 10, 25, prefix[10], None, None, "arc")
        for position in range(10, 26):
            self.assertAlmostEqual(ranged[position], full[position])


if __name__ == "__main__":
    unittest.main()
