"""Tests for the 2026-12-15 Flow relocate polish moves.

The 2026-12-12 polish pass only swaps pairs of nearby songs, so
every song between a swapped pair stays put. Some orders no single
swap can fix are one relocation away: a song a few slots from where
it belongs, where moving it there (shifting the songs between by
one) lowers the cost but trading it with the song at its home slot
does not. The polish now also relocates each interior song up to 6
positions either way, in phases after the swaps converge (so it
can never end worse than swap-only), under the swap rules: strict
cost improvement only, opener and closer never move, no new
back-to-back artist or album repeat.

Measured before adding it (30 seeds each, 50 picked, relocation
applied after the swap polish had converged): a small 60-song
pool's cost fell a further 5.96 on average (22 of 30 runs
improved), a bimodal cold/hot pool fell 7.67 (18 of 30), a dense
200-song pool barely moved (0.28, 5 of 30). Synthetic pools, not
his library.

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
from seter_shuffle.flow import _arc_target, _flow_order_cost, flow_order


def cost_of(order, energies, groups, years, artists, albums, spacing):
    targets = [
        _arc_target(p, len(order), None, None, "arc")
        for p in range(1, len(order) + 1)
    ]
    return _flow_order_cost(
        order, energies, groups, years, artists, albums, spacing,
        targets, None, 0,
    )


def swap_only(*args, **kwargs):
    """flow_order with relocate moves disabled, for comparison."""
    with mock.patch.object(flow, "_POLISH_RELOCATE_WINDOW", 0):
        return flow_order(*args, **kwargs)


def adjacent_repeats(order, keys):
    return {
        keys[a]
        for a, b in zip(order, order[1:])
        if keys[a] != "" and keys[a] == keys[b]
    }


class RelocatePolishTests(unittest.TestCase):
    def test_relocation_fixes_what_swaps_cannot(self):
        # Pinned pool: the swap polish converges at cost 229.5 with
        # the 81 stranded after the peak; relocating it back onto
        # the climb (shifting the songs between by one) reaches
        # 227.25, a move no single swap makes because trading 81
        # with the song at its home slot overshoots that song.
        energies = [79, 83, 35, 63, 95, 92, 81, 68, 91, 75, 57, 94,
                    47, 66]
        n = len(energies)
        args = (energies, [7] * n, [None] * n, [""] * n, n, 2)
        swapped = swap_only(*args)
        relocated = flow_order(*args)
        self.assertEqual([energies[i] for i in swapped],
                         [47, 57, 63, 68, 66, 75, 83, 95, 91, 92, 81,
                          94, 79, 35])
        self.assertEqual([energies[i] for i in relocated],
                         [47, 57, 63, 68, 66, 75, 81, 83, 95, 92, 91,
                          94, 79, 35])
        blank = [""] * n
        self.assertEqual(
            cost_of(swapped, energies, [7] * n, [None] * n, blank,
                    blank, 2),
            229.5,
        )
        self.assertEqual(
            cost_of(relocated, energies, [7] * n, [None] * n, blank,
                    blank, 2),
            227.25,
        )
        # The ends are the walk's, untouched by either move kind.
        self.assertEqual(relocated[0], swapped[0])
        self.assertEqual(relocated[-1], swapped[-1])

    def test_cost_never_rises_vs_swap_only_and_ends_never_move(self):
        for seed in range(20):
            rng = random.Random(700 + seed)
            n = 60
            energies = [rng.randint(30, 98) for _ in range(n)]
            groups = [rng.randint(0, 6) for _ in range(n)]
            years = [rng.choice([None, 1995, 2005, 2015, 2023])
                     for _ in range(n)]
            artists = [f"a{i % 25}" for i in range(n)]
            albums = [f"al{i % 20}" for i in range(n)]
            args = (energies, groups, years, artists, 50, 2)
            kwargs = {"album_keys": albums}
            swapped = swap_only(*args, **kwargs)
            relocated = flow_order(*args, **kwargs)
            self.assertEqual(sorted(relocated), sorted(swapped))
            self.assertEqual(relocated[0], swapped[0])
            self.assertEqual(relocated[-1], swapped[-1])
            self.assertLessEqual(
                cost_of(relocated, energies, groups, years, artists,
                        albums, 2),
                cost_of(swapped, energies, groups, years, artists,
                        albums, 2) + 1e-9,
            )
            self.assertLessEqual(
                adjacent_repeats(relocated, artists),
                adjacent_repeats(swapped, artists),
            )
            self.assertLessEqual(
                adjacent_repeats(relocated, albums),
                adjacent_repeats(swapped, albums),
            )

    def test_final_order_is_local_optimum_under_full_cost(self):
        # The polish scores only the span a move rearranges; this
        # brute-forces every swap and relocation against the full
        # order cost, so a span that missed a changed position
        # (a shifted song, a spacing window, a transition) would
        # leave an improving move behind and fail here. Distinct
        # artists and albums, so the back-to-back rule blocks
        # nothing and the optimum is purely about cost.
        for seed in range(6):
            rng = random.Random(300 + seed)
            n = 24
            energies = [rng.randint(30, 98) for _ in range(n)]
            groups = [rng.randint(0, 6) for _ in range(n)]
            years = [rng.choice([None, 1995, 2015]) for _ in range(n)]
            artists = [f"a{i}" for i in range(n)]
            albums = [f"al{i}" for i in range(n)]
            order = flow_order(energies, groups, years, artists, n, 2,
                               album_keys=albums)
            best = cost_of(order, energies, groups, years, artists,
                           albums, 2)
            for i in range(1, n - 1):
                for j in range(max(1, i - 6), min(n - 1, i + 7)):
                    if i == j:
                        continue
                    swapped = list(order)
                    swapped[i], swapped[j] = swapped[j], swapped[i]
                    self.assertGreaterEqual(
                        cost_of(swapped, energies, groups, years,
                                artists, albums, 2),
                        best - 1e-9,
                    )
                    moved = list(order)
                    song = moved.pop(i)
                    moved.insert(j, song)
                    self.assertGreaterEqual(
                        cost_of(moved, energies, groups, years,
                                artists, albums, 2),
                        best - 1e-9,
                    )

    def test_time_aware_order_still_valid_and_no_worse(self):
        # With durations a relocation shifts the clock for every
        # song between the old and new slot; the result is still a
        # permutation of the swap-only picks with the same ends,
        # and its time-aware cost (each order scored against its
        # own clock targets) never rises.
        for seed in range(8):
            rng = random.Random(500 + seed)
            n = 60
            energies = [rng.randint(30, 98) for _ in range(n)]
            groups = [rng.randint(0, 6) for _ in range(n)]
            artists = [f"a{i % 30}" for i in range(n)]
            albums = [f"al{i % 25}" for i in range(n)]
            durations = [rng.choice([120.0, 200.0, 300.0, 480.0])
                         for _ in range(n)]
            args = (energies, groups, [None] * n, artists, 50, 2)
            kwargs = {"album_keys": albums, "durations": durations}
            swapped = swap_only(*args, **kwargs)
            relocated = flow_order(*args, **kwargs)
            self.assertEqual(sorted(relocated), sorted(swapped))
            self.assertEqual(relocated[0], swapped[0])
            self.assertEqual(relocated[-1], swapped[-1])

            clock = flow._FlowClock(durations, n, 50)
            self.assertTrue(clock.active)

            def time_cost(order):
                targets = clock.fraction_targets(
                    order, None, None, "arc")
                return _flow_order_cost(
                    order, energies, groups, [None] * n, artists,
                    albums, 2, targets, None, 0,
                )

            self.assertLessEqual(time_cost(relocated),
                                 time_cost(swapped) + 1e-9)

    def test_small_sets_and_determinism(self):
        # Fewer than 4 songs have no interior pair a relocation
        # could rearrange beyond the adjacent swap.
        for energies in ([40, 90], [40, 90, 45], [40, 70, 90, 45]):
            n = len(energies)
            args = (energies, [7] * n, [None] * n, [""] * n, n, 2)
            self.assertEqual(flow_order(*args), swap_only(*args))
        rng = random.Random(9)
        n = 80
        energies = [rng.randint(30, 98) for _ in range(n)]
        args = (energies, [rng.randint(0, 6) for _ in range(n)],
                [None] * n, [f"a{i % 25}" for i in range(n)], 50, 2)
        self.assertEqual(flow_order(*args), flow_order(*args))


if __name__ == "__main__":
    unittest.main()
