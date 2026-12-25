"""Focused tests for fetch-features prioritization, early miss skipping,
Spotify title indexing, and normalization memoization."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seter_shuffle import features_deezer, features_store
from seter_shuffle.features_store import (
    FeatureStore,
    _build_spotify_title_index,
    normalize_name,
    prioritize_tracks,
    spotify_id_for,
)
from seter_shuffle.song_features import (
    fetch_deezer,
    fetch_previews,
    fetch_reccobeats,
)
from seter_shuffle.tracks import Track

TODAY = "2026-12-25"


def _track(pid: str, name: str = "Song", artist: str = "Artist", **kw) -> Track:
    return Track(persistent_id=pid, name=name, artist=artist, **kw)


class PrioritizeTracksTests(unittest.TestCase):
    def test_flow_eligible_then_favorites_then_plays_then_input_order(self):
        tracks = [
            _track("disliked_fav", favorited=True, played_count=500, disliked=True),
            _track("disabled_fav", favorited=True, played_count=400, enabled=False),
            _track("low_play", played_count=2),
            _track("high_play", played_count=80),
            _track("fav_low", favorited=True, played_count=1),
            _track("fav_high", favorited=True, played_count=50),
            _track("tie_a", played_count=10),
            _track("tie_b", played_count=10),
            _track("high_play", name="Duplicate", played_count=999),
        ]
        ordered = prioritize_tracks(tracks)
        self.assertEqual(
            [t.persistent_id for t in ordered],
            [
                "fav_high",
                "fav_low",
                "high_play",
                "tie_a",
                "tie_b",
                "low_play",
                "disliked_fav",
                "disabled_fav",
            ],
        )
        # First occurrence wins when deduplicating.
        dup_kept = next(t for t in ordered if t.persistent_id == "high_play")
        self.assertEqual(dup_kept.played_count, 80)


class SpotifyTitleIndexTests(unittest.TestCase):
    def test_indexed_matches_unindexed_behavior(self):
        mapping = {
            ("midnight city", "m83"): "ID_EXACT",
            ("strange song", "the avalanches"): "ID_UNIQUE",
            ("shared title", "alpha one"): "ID_A",
            ("shared title", "beta two"): "ID_B",
        }
        index = _build_spotify_title_index(mapping)
        cases = [
            _track("1", name="Midnight City", artist="M83"),
            _track("2", name="Strange Song", artist="Avalanches Band"),
            _track("3", name="Strange Song", artist="Completely Different"),
            _track("4", name="Shared Title", artist="Alpha"),
            _track("5", name="Shared Title", artist="Gamma"),
            _track("6", name="Missing", artist="Nobody"),
        ]
        for track in cases:
            expected = spotify_id_for(track, mapping)
            actual = spotify_id_for(track, mapping, _title_index=index)
            self.assertEqual(actual, expected, track.persistent_id)
        self.assertEqual(spotify_id_for(cases[0], mapping, _title_index=index), "ID_EXACT")
        self.assertEqual(spotify_id_for(cases[1], mapping, _title_index=index), "ID_UNIQUE")
        self.assertIsNone(spotify_id_for(cases[2], mapping, _title_index=index))
        self.assertEqual(spotify_id_for(cases[3], mapping, _title_index=index), "ID_A")


class FetchEfficiencyTests(unittest.TestCase):
    def test_reccobeats_prioritizes_flow_eligible_and_favorites(self):
        tracks = [
            _track("disliked", name="Disliked", artist="A", favorited=True, played_count=99, disliked=True),
            _track("disabled", name="Disabled", artist="B", favorited=True, played_count=88, enabled=False),
            _track("plain", name="Plain", artist="C", played_count=1),
            _track("nomatch", name="NoMatch", artist="Z", favorited=True, played_count=100),
            _track("played", name="Played", artist="D", played_count=40),
            _track("fav", name="Fav", artist="E", favorited=True, played_count=2),
        ]
        mapping = {
            ("disliked", "a"): "ID_DIS",
            ("disabled", "b"): "ID_OFF",
            ("plain", "c"): "ID_PLN",
            ("played", "d"): "ID_PLY",
            ("fav", "e"): "ID_FAV",
        }
        seen_urls: list[str] = []

        def fake_get(url, headers):
            seen_urls.append(url)
            return 200, json.dumps({
                "content": [
                    {"id": "1", "href": "https://open.spotify.com/track/ID_FAV", "energy": 0.6},
                    {"id": "2", "href": "https://open.spotify.com/track/ID_PLY", "energy": 0.7},
                ]
            })

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "f.json")
            stats = fetch_reccobeats(
                tracks, store, mapping, http_get=fake_get,
                sleep=lambda _s: None, limit=2, today=TODAY,
            )
            self.assertEqual(len(seen_urls), 1)
            self.assertIn("ids=ID_FAV,ID_PLY", seen_urls[0])
            self.assertEqual(stats["checked"], 6)
            self.assertEqual(stats["fetched"], 2)
            self.assertEqual(stats["no_match"], 1)
            self.assertEqual(stats["skipped"], 3)
            self.assertTrue(store.has_source(tracks[5], "reccobeats"))
            self.assertTrue(store.has_source(tracks[4], "reccobeats"))
            self.assertFalse(store.has_source(tracks[0], "reccobeats"))

    def test_previews_prioritize_and_skip_active_miss_single_pass_before_query(self):
        tracks = [
            _track("disliked", name="Disliked", artist="A", favorited=True, played_count=99, disliked=True),
            _track("missed", name="Missed", artist="M", favorited=True, played_count=100),
            _track("plain", name="Plain", artist="C", played_count=1),
            _track("played", name="Played", artist="D", played_count=40),
            _track("fav", name="Fav", artist="E", favorited=True, played_count=2),
        ]
        calls: list[str] = []
        sleeps: list[float] = []

        def fake_get(url, headers):
            calls.append(url)
            return 200, json.dumps({"results": []})

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "f.json")
            store.put_miss(tracks[1], "apple_preview", TODAY, reason="no_match")
            with mock.patch.object(
                store, "has_source", wraps=store.has_source
            ) as has_src_spy, mock.patch.object(
                store, "miss_active", wraps=store.miss_active
            ) as miss_spy, mock.patch(
                "seter_shuffle.song_features.urllib.parse.urlencode",
                wraps=__import__("urllib.parse", fromlist=["urlencode"]).urlencode,
            ) as urlencode_spy:
                stats = fetch_previews(
                    tracks, store, http_get=fake_get,
                    sleep=sleeps.append, limit=2, today=TODAY,
                )
        self.assertEqual(len(calls), 2)
        self.assertEqual(urlencode_spy.call_count, 2)
        self.assertIn("Fav", calls[0])
        self.assertIn("Played", calls[1])
        self.assertEqual(len(sleeps), 1)
        self.assertEqual(has_src_spy.call_count, 5)
        self.assertEqual(miss_spy.call_count, 5)
        self.assertEqual(stats["checked"], 5)
        self.assertEqual(stats["cached"], 1)
        self.assertEqual(stats["no_match"], 2)
        self.assertEqual(stats["skipped"], 2)

    def test_previews_circuit_breaker_does_not_double_count_checked(self):
        tracks = [_track(f"p{i}", name=f"Song{i}", artist="Artist") for i in range(6)]
        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "f.json")
            stats = fetch_previews(
                tracks, store,
                http_get=lambda _u, _h: (503, "down"),
                sleep=lambda _s: None, limit=5, today=TODAY,
            )
        self.assertEqual(stats["checked"], 6)
        self.assertEqual(stats["failed"], 3)
        self.assertEqual(stats["skipped"], 3)

    def test_deezer_prioritizes_flow_eligible_and_skips_miss_single_pass(self):
        tracks = [
            _track("disliked", name="Disliked", artist="A", favorited=True, played_count=99, disliked=True),
            _track("disabled", name="Disabled", artist="B", favorited=True, played_count=88, enabled=False),
            _track("missed", name="Missed", artist="M", favorited=True, played_count=100),
            _track("plain", name="Plain", artist="C", played_count=1),
            _track("played", name="Played", artist="D", played_count=40),
            _track("fav", name="Fav", artist="E", favorited=True, played_count=2),
        ]
        looked_up: list[str] = []

        def fake_lookup(track, http_get=None, sleep=None, today=None):
            looked_up.append(track.persistent_id)
            return None, "no_match"

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "f.json")
            store.put_miss(tracks[2], "deezer", TODAY, reason="no_match")
            with mock.patch.object(
                store, "has_source", wraps=store.has_source
            ) as has_src_spy, mock.patch.object(
                store, "miss_active", wraps=store.miss_active
            ) as miss_spy, mock.patch.object(
                features_deezer, "deezer_lookup", side_effect=fake_lookup
            ):
                stats = fetch_deezer(
                    tracks, store, http_get=lambda _u, _h: (200, "{}"),
                    sleep=lambda _s: None, limit=2, today=TODAY,
                )
        self.assertEqual(looked_up, ["fav", "played"])
        self.assertEqual(has_src_spy.call_count, 6)
        self.assertEqual(miss_spy.call_count, 6)
        self.assertEqual(stats["checked"], 6)
        self.assertEqual(stats["cached"], 1)
        self.assertEqual(stats["no_match"], 2)
        self.assertEqual(stats["skipped"], 3)


class NormalizationMemoTests(unittest.TestCase):
    def test_caches_repeat_calls_and_handles_non_strings(self):
        features_store._normalize_name_cached.cache_clear()
        features_deezer._deezer_norm_cached.cache_clear()
        features_deezer._deezer_title_cached.cache_clear()

        self.assertEqual(normalize_name("Beyoncé (feat. JAY-Z)"), "beyonce")
        self.assertEqual(normalize_name("Beyoncé (feat. JAY-Z)"), "beyonce")
        self.assertEqual(normalize_name(""), "")
        self.assertEqual(normalize_name(None), "")  # type: ignore[arg-type]
        self.assertGreaterEqual(
            features_store._normalize_name_cached.cache_info().hits, 1
        )

        self.assertEqual(features_deezer._deezer_norm("Song  (Live)"), "song (live)")
        self.assertEqual(features_deezer._deezer_norm("Song  (Live)"), "song (live)")
        self.assertIsNone(features_deezer._deezer_norm(None))
        self.assertIsNone(features_deezer._deezer_norm({"bad": "dict"}))
        self.assertIsNone(features_deezer._deezer_norm(["list"]))
        self.assertGreaterEqual(
            features_deezer._deezer_norm_cached.cache_info().hits, 1
        )

        self.assertEqual(
            features_deezer._deezer_title("Song (feat. Guest) (Live)"),
            "song (live)",
        )
        self.assertEqual(
            features_deezer._deezer_title("Song (feat. Guest) (Live)"),
            "song (live)",
        )
        self.assertIsNone(features_deezer._deezer_title(123))
        self.assertGreaterEqual(
            features_deezer._deezer_title_cached.cache_info().hits, 1
        )


if __name__ == "__main__":
    unittest.main()
