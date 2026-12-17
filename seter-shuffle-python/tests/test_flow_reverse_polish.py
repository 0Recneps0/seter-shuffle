"""Tests for the 2026-12-16 Flow reverse polish moves.

The polish pass swapped pairs and relocated single songs, but a
short run can sit backwards as a whole, descending where the arc
climbs, even when no single swap or relocation in it helps,
because fixing one song at a time breaks its neighbours. The
polish now also reverses interior runs of 3 to 7 songs, in its
own phase after swaps and relocations converge (then the phases
repeat), under the same rules: strict cost improvement only,
opener and closer never move, no new back-to-back artist or
album repeat.

Measured before adding it (30 seeds each, 50 picked, reversal
applied after the swap+relocate polish had converged): a small
60-song pool's cost fell a further 3.70 on average (15 of 30 runs
improved), a bimodal cold/hot pool fell 3.88 (18 of 30), a dense
200-song pool barely moved (0.15, 4 of 30). Synthetic pools, not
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


def no_reverse(*args, **kwargs):
    """flow_order with reverse moves disabled, for comparison."""
    with mock.patch.object(flow, "_POLISH_REVERSE_WINDOW", 0):
        return flow_order(*args, **kwargs)


def adjacent_repeats(order, keys):
    return {
        keys[a]
        for a, b in zip(order, order[1:])
        if keys[a] != "" and keys[a] == keys[b]
    }


class ReversePolishTests(unittest.TestCase):
    def test_reversal_fixes_what_swap_and_relocate_cannot(self):
        # Pinned pool: swap+relocate converges at cost 200.75 with
        # the run 78, 88, 97, 90, 91, 77 sitting backwards across
        # the peak; reversing runs there (then re-polishing)
        # reaches 197.25.
        energies = [90, 64, 97, 74, 48, 78, 31, 77, 91, 65, 88, 59,
                    30, 48]
        n = len(energies)
        args = (energies, [7] * n, [None] * n, [""] * n, n, 2)
        before = no_reverse(*args)
        after = flow_order(*args)
        self.assertEqual([energies[i] for i in before],
                         [48, 48, 59, 64, 65, 78, 88, 97, 90, 91, 77,
                          74, 31, 30])
        self.assertEqual([energies[i] for i in after],
                         [48, 48, 59, 64, 65, 77, 78, 91, 90, 97, 88,
                          74, 31, 30])
        blank = [""] * n
        self.assertEqual(
            cost_of(before, energies, [7] * n, [None] * n, blank,
                    blank, 2),
            200.75,
        )
        self.assertEqual(
            cost_of(after, energies, [7] * n, [None] * n, blank,
                    blank, 2),
            197.25,
        )
        self.assertEqual(after[0], before[0])
        self.assertEqual(after[-1], before[-1])

    def test_cost_never_rises_vs_no_reverse_and_ends_never_move(self):
        for seed in range(20):
            rng = random.Random(1100 + seed)
            n = 60
            energies = [rng.randint(30, 98) for _ in range(n)]
            groups = [rng.randint(0, 6) for _ in range(n)]
            years = [rng.choice([None, 1995, 2005, 2015, 2023])
                     for _ in range(n)]
            artists = [f"a{i % 25}" for i in range(n)]
            albums = [f"al{i % 20}" for i in range(n)]
            args = (energies, groups, years, artists, 50, 2)
            kwargs = {"album_keys": albums}
            before = no_reverse(*args, **kwargs)
            after = flow_order(*args, **kwargs)
            self.assertEqual(sorted(after), sorted(before))
            self.assertEqual(after[0], before[0])
            self.assertEqual(after[-1], before[-1])
            self.assertLessEqual(
                cost_of(after, energies, groups, years, artists,
                        albums, 2),
                cost_of(before, energies, groups, years, artists,
                        albums, 2) + 1e-9,
            )
            self.assertLessEqual(
                adjacent_repeats(after, artists),
                adjacent_repeats(before, artists),
            )
            self.assertLessEqual(
                adjacent_repeats(after, albums),
                adjacent_repeats(before, albums),
            )

    def test_final_order_is_local_optimum_under_full_cost(self):
        # Brute-forces every swap, relocation, and reversal
        # against the full order cost, so a span that missed a
        # changed position would leave an improving move behind.
        # Distinct artists and albums, so the back-to-back rule
        # blocks nothing.
        for seed in range(6):
            rng = random.Random(1300 + seed)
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
                for j in range(i + 2, min(n - 1, i + 7)):
                    flipped = (order[:i]
                               + list(reversed(order[i:j + 1]))
                               + order[j + 1:])
                    self.assertGreaterEqual(
                        cost_of(flipped, energies, groups, years,
                                artists, albums, 2),
                        best - 1e-9,
                    )

    def test_time_aware_order_still_valid_and_no_worse(self):
        # With durations a reversal shifts the clock for every
        # song in the run; the result is still a permutation of
        # the no-reverse picks with the same ends, and its
        # time-aware cost never rises.
        for seed in range(8):
            rng = random.Random(1500 + seed)
            n = 60
            energies = [rng.randint(30, 98) for _ in range(n)]
            groups = [rng.randint(0, 6) for _ in range(n)]
            artists = [f"a{i % 30}" for i in range(n)]
            albums = [f"al{i % 25}" for i in range(n)]
            durations = [rng.choice([120.0, 200.0, 300.0, 480.0])
                         for _ in range(n)]
            args = (energies, groups, [None] * n, artists, 50, 2)
            kwargs = {"album_keys": albums, "durations": durations}
            before = no_reverse(*args, **kwargs)
            after = flow_order(*args, **kwargs)
            self.assertEqual(sorted(after), sorted(before))
            self.assertEqual(after[0], before[0])
            self.assertEqual(after[-1], before[-1])

            clock = flow._FlowClock(durations, n, 50)
            self.assertTrue(clock.active)

            def time_cost(order):
                targets = clock.fraction_targets(
                    order, None, None, "arc")
                return _flow_order_cost(
                    order, energies, groups, [None] * n, artists,
                    albums, 2, targets, None, 0,
                )

            self.assertLessEqual(time_cost(after),
                                 time_cost(before) + 1e-9)

    def test_small_sets_and_determinism(self):
        # Fewer than 5 songs have no interior run of 3 to flip.
        for energies in ([40, 90], [40, 90, 45], [40, 70, 90, 45]):
            n = len(energies)
            args = (energies, [7] * n, [None] * n, [""] * n, n, 2)
            self.assertEqual(flow_order(*args), no_reverse(*args))
        rng = random.Random(9)
        n = 80
        energies = [rng.randint(30, 98) for _ in range(n)]
        args = (energies, [rng.randint(0, 6) for _ in range(n)],
                [None] * n, [f"a{i % 25}" for i in range(n)], 50, 2)
        self.assertEqual(flow_order(*args), flow_order(*args))


if __name__ == "__main__":
    unittest.main()
