"""Flow benchmark and deterministic equivalence tests (Milestone M1).

Verifies that incremental flow.py optimizations (memoized genre_group /
gospel subgroup, deque + count dicts, precomputed decades / 12x12 genre
table / mood neighbors, unused_indices, and polish index loops) preserve
exact deterministic ordering and exact energy values across count-based,
time-aware, and AI-mood runs, and keep 1,000-track prepare_flow under
2.0 seconds.
"""

from __future__ import annotations

import random
import time
import unittest
from datetime import datetime, timedelta, timezone

from seter_shuffle.flow import (
    MOODS,
    AiTag,
    _flow_order_cost,
    _gospel_subgroup_nudge,
    _gospel_subgroup_nudge_cached,
    _genre_group_cached,
    flow_order,
    genre_group,
    mood_cost,
    prepare_flow,
)
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


def _build_library(n: int, *, with_durations: bool = True) -> list[Track]:
    genres = (
        "Hip-Hop/Rap",
        "Alternative Rap",
        "Pop",
        "Rock",
        "Indie Rock",
        "Jazz",
        "Country",
        "Classical",
        "Gospel Choir",
        "Contemporary Christian",
        "Latin",
        "Afrobeats",
        "Dancehall",
        "Soundtrack",
        "",
    )
    tracks: list[Track] = []
    for i in range(n):
        bpm: float | None = None
        if i % 5 == 0:
            bpm = float(75 + (i * 11) % 95)
        played_date = (
            NOW - timedelta(days=15 + (i * 17) % 800) if i % 4 != 0 else None
        )
        tracks.append(
            Track(
                persistent_id=f"T{i:04d}",
                name=f"Track {i}" + (" (Live)" if i % 19 == 0 else ""),
                artist=f"Artist {i % 85}",
                genre=genres[i % len(genres)],
                album=f"Album {i % 60}" if i % 10 != 0 else "",
                bpm=bpm,
                year=1975 + (i % 51),
                played_count=(i * 7) % 80,
                skipped_count=(i % 7) if i % 6 == 0 else 0,
                rating=(i % 6) * 20,
                favorited=(i % 8 == 0),
                played_date=played_date,
                date_added=NOW - timedelta(days=30 + (i * 13) % 1000),
                duration_seconds=(
                    float(135 + (i * 23) % 210)
                    if (with_durations and i % 12 != 0)
                    else None
                ),
            )
        )
    return tracks


class FlowDeterminismAndEquivalenceTests(unittest.TestCase):
    def test_count_based_determinism_across_shapes(self):
        lib = _build_library(240, with_durations=False)
        for shape in ("arc", "rise", "fall", "wave"):
            settings = Settings(
                flow_size=50,
                flow_pool_max=150,
                flow_shape=shape,
                artist_spacing=2,
            )
            a_tracks, a_energies, a_elig = prepare_flow(
                lib, settings, random.Random(17), now=NOW
            )
            b_tracks, b_energies, b_elig = prepare_flow(
                lib, settings, random.Random(17), now=NOW
            )
            self.assertEqual(a_elig, b_elig)
            self.assertEqual(a_energies, b_energies)
            self.assertEqual(
                [t.persistent_id for t in a_tracks],
                [t.persistent_id for t in b_tracks],
                shape,
            )

    def test_time_aware_determinism(self):
        lib = _build_library(240, with_durations=True)
        for shape in ("arc", "rise", "fall", "wave"):
            settings = Settings(
                flow_size=50,
                flow_pool_max=160,
                flow_shape=shape,
                artist_spacing=2,
            )
            a_tracks, a_energies, a_elig = prepare_flow(
                lib, settings, random.Random(23), now=NOW
            )
            b_tracks, b_energies, b_elig = prepare_flow(
                lib, settings, random.Random(23), now=NOW
            )
            self.assertEqual(a_elig, b_elig)
            self.assertEqual(a_energies, b_energies)
            self.assertEqual(
                [t.persistent_id for t in a_tracks],
                [t.persistent_id for t in b_tracks],
                shape,
            )

    def test_ai_moods_determinism_and_mood_cost_table(self):
        lib = _build_library(180, with_durations=True)

        def fake_tagger(pool: list[Track]) -> dict[str, AiTag]:
            out: dict[str, AiTag] = {}
            for idx, track in enumerate(pool):
                if idx % 7 == 0:
                    continue
                out[track.persistent_id] = AiTag(
                    energy=30 + (idx * 13) % 68,
                    mood=MOODS[idx % len(MOODS)],
                )
            return out

        settings = Settings(
            flow_size=45,
            flow_pool_max=120,
            ai_enabled=True,
            ai_blend=0.6,
            ai_mood_cost=4,
        )
        a_tracks, a_energies, a_elig = prepare_flow(
            lib, settings, random.Random(9), now=NOW, tagger=fake_tagger
        )
        b_tracks, b_energies, b_elig = prepare_flow(
            lib, settings, random.Random(9), now=NOW, tagger=fake_tagger
        )
        self.assertEqual(a_elig, b_elig)
        self.assertEqual(a_energies, b_energies)
        self.assertEqual(
            [t.persistent_id for t in a_tracks],
            [t.persistent_id for t in b_tracks],
        )
        self.assertEqual(mood_cost("calm", "mellow", 4), 2.0)
        self.assertEqual(mood_cost("calm", "driving", 4), 4.0)
        self.assertEqual(mood_cost("calm", "calm", 4), 0.0)
        self.assertEqual(mood_cost("unknown", "calm", 4), 4.0)

    def test_pinned_ordering_equivalence_regression(self):
        genres = [
            "Hip-Hop", "Pop", "Rock", "Jazz", "Country",
            "Classical", "Gospel", "Latin", "Afrobeats", "Soundtrack",
        ]
        tracks = [
            Track(
                persistent_id=f"p{i:03d}",
                name=f"Song {i}",
                artist=f"Artist {i % 37}",
                genre=genres[i % len(genres)],
                album=f"Album {i % 23}",
                year=1990 + i % 35,
                played_count=(i * 7) % 90,
                rating=(i % 6) * 20,
                favorited=i % 9 == 0,
                duration_seconds=150 + (i * 13) % 180,
            )
            for i in range(200)
        ]
        ordered, energies, eligible = prepare_flow(
            tracks,
            Settings(flow_size=50, flow_pool_max=120),
            random.Random(1),
            now=datetime(2026, 12, 22, tzinfo=timezone.utc),
        )
        self.assertEqual(eligible, 200)
        self.assertEqual(
            [t.persistent_id for t in ordered],
            [
                "p085", "p194", "p115", "p025", "p169", "p079", "p073",
                "p146", "p133", "p163", "p164", "p129", "p139", "p158",
                "p188", "p157", "p067", "p007", "p180", "p000", "p090",
                "p031", "p061", "p152", "p052", "p132", "p027", "p177",
                "p107", "p111", "p108", "p141", "p010", "p162", "p072",
                "p081", "p198", "p063", "p046", "p186", "p084", "p114",
                "p035", "p005", "p075", "p109", "p019", "p104", "p116",
                "p103",
            ],
        )
        self.assertEqual(
            energies,
            [
                40, 41, 42, 43, 44, 42, 46, 47, 46, 48, 50, 52, 53, 54,
                56, 54, 56, 57, 59, 59, 61, 60, 61, 62, 66, 67, 68, 69,
                70, 71, 68, 73, 74, 76, 74, 75, 70, 67, 65, 60, 59, 60,
                54, 52, 53, 48, 49, 43, 40, 38,
            ],
        )

    def test_genre_memoization_and_non_string_safety(self):
        _genre_group_cached.cache_clear()
        _gospel_subgroup_nudge_cached.cache_clear()
        self.assertEqual(genre_group("Alternative Rap"), 2)
        self.assertEqual(genre_group("Alternative Rap"), 2)
        self.assertGreaterEqual(_genre_group_cached.cache_info().hits, 1)
        self.assertEqual(_gospel_subgroup_nudge("Gospel Choir"), -4)
        self.assertEqual(_gospel_subgroup_nudge("Gospel Choir"), -4)
        self.assertGreaterEqual(_gospel_subgroup_nudge_cached.cache_info().hits, 1)
        # Non-str / unhashable inputs do not crash memoization.
        self.assertEqual(genre_group(None), 7)
        self.assertEqual(genre_group(123), 7)  # type: ignore[arg-type]
        self.assertEqual(genre_group(["Rock"]), 1)  # type: ignore[arg-type]
        self.assertEqual(_gospel_subgroup_nudge(None), 0)
        self.assertEqual(_gospel_subgroup_nudge(["Gospel Choir"]), -4)  # type: ignore[arg-type]

    def test_custom_non_int_groups_in_flow_order_and_cost(self):
        energies = [45, 55, 70, 85, 60, 40]
        groups = ["pop", "rock", "pop", "jazz", "rock", "pop"]
        years = [2020] * 6
        artists = [f"a{i}" for i in range(6)]
        order = flow_order(energies, groups, years, artists, total=6, spacing=1)  # type: ignore[arg-type]
        self.assertEqual(sorted(order), list(range(6)))
        cost = _flow_order_cost(
            order,
            energies,
            groups,  # type: ignore[arg-type]
            years,
            artists,
            [""] * 6,
            1,
            [50.0] * 6,
            None,
            0,
        )
        self.assertGreaterEqual(cost, 0.0)


class FlowBenchmarkTests(unittest.TestCase):
    def test_prepare_flow_1000_tracks_under_2s(self):
        lib = _build_library(1000, with_durations=True)
        settings = Settings(flow_pool_max=400, flow_size=50, artist_spacing=2)
        start = time.perf_counter()
        ordered, energies, eligible = prepare_flow(
            lib, settings, random.Random(42), now=NOW
        )
        elapsed = time.perf_counter() - start
        self.assertEqual(eligible, 1000)
        self.assertEqual(len(ordered), 50)
        self.assertEqual(len(energies), 50)
        self.assertTrue(all(5 <= e <= 100 for e in energies))
        self.assertLess(
            elapsed,
            2.0,
            f"1,000-track prepare_flow took {elapsed:.3f}s (expected < 2.0s)",
        )


if __name__ == "__main__":
    unittest.main()
