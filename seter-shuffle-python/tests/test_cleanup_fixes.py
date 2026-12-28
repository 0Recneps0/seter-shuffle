"""Regression tests for cleanup fixes on experimental."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import typing
import unittest
from pathlib import Path
from unittest import mock

from seter_shuffle import cli, rediscover
from seter_shuffle.ai_tags import FlowTagger, TagCache
from seter_shuffle.flow import flow_energy, genre_group
from seter_shuffle.song_features import FeatureStore, SourceFeature, fetch_previews
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]


def _track(pid: str, name: str = "Song", artist: str = "Artist", **kw) -> Track:
    return Track(persistent_id=pid, name=name, artist=artist, **kw)


class RediscoverTypeHintsTests(unittest.TestCase):
    def test_type_hints_resolve(self):
        for fn in (
            rediscover._base_date,
            rediscover.is_rediscover_eligible,
            rediscover.rediscover_weight,
            rediscover.pick_rediscover,
            rediscover.rediscover_reason,
            rediscover.rediscover_summary,
            rediscover.load_rediscover_history,
            rediscover.record_rediscover_history,
        ):
            hints = typing.get_type_hints(fn)
            self.assertTrue(hints)


class CompoundGenreOverrideTests(unittest.TestCase):
    def test_extended_compound_genres(self):
        self.assertEqual(genre_group("Alternative Dance"), 3)
        self.assertEqual(genre_group("Alternative Electronic"), 3)
        self.assertEqual(genre_group("Alternative Soul"), 4)
        self.assertEqual(genre_group("Alternative Jazz"), 4)
        self.assertEqual(genre_group("Lo-Fi Hip-Hop"), 6)
        self.assertEqual(genre_group("Lofi Hip Hop"), 6)
        self.assertEqual(genre_group("Pop Country"), 5)

    def test_bpm_legacy_path_unchanged(self):
        for genre, expected in (
            ("Alternative Dance", 83),
            ("Alternative Soul", 83),
            ("Lo-Fi Hip-Hop", 80),
        ):
            self.assertEqual(
                flow_energy(_track("1", genre=genre, bpm=120.0)),
                expected,
                genre,
            )


class PreviewCircuitBreakerTests(unittest.TestCase):
    def test_stops_after_three_consecutive_search_failures(self):
        tracks = [_track(f"p{i}", name=f"S{i}") for i in range(6)]
        calls: list[str] = []
        logs: list[str] = []

        def fail_get(url, headers):
            calls.append(url)
            return 429, "rate limited"

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "song-features.json")
            stats = fetch_previews(
                tracks,
                store,
                http_get=fail_get,
                sleep=lambda _s: None,
                log=logs.append,
            )
        self.assertEqual(len(calls), 3)
        self.assertEqual(stats["failed"], 3)
        self.assertEqual(stats["skipped"], 3)
        self.assertEqual(stats["checked"], 6)
        self.assertTrue(any("3 failures in a row" in m for m in logs))

    def test_no_match_resets_failure_streak(self):
        tracks = [_track(f"p{i}", name=f"S{i}") for i in range(5)]
        statuses = [500, 500, 200, 500, 500]
        idx = 0

        def mixed_get(url, headers):
            nonlocal idx
            code = statuses[idx]
            idx += 1
            return code, json.dumps({"results": []})

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "song-features.json")
            stats = fetch_previews(
                tracks,
                store,
                http_get=mixed_get,
                sleep=lambda _s: None,
            )
        self.assertEqual(idx, 5)
        self.assertEqual(stats["failed"], 4)
        self.assertEqual(stats["no_match"], 1)
        self.assertEqual(stats["skipped"], 0)
        self.assertEqual(stats["checked"], 5)

    def test_progress_lines_emitted_with_log(self):
        logs: list[str] = []

        def empty_get(url, headers):
            return 200, json.dumps({"results": []})

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "song-features.json")
            fetch_previews(
                [_track("p1", name="SongA"), _track("p2", name="SongB")],
                store,
                http_get=empty_get,
                sleep=lambda _s: None,
                log=logs.append,
            )
        self.assertTrue(any("apple preview: 2 songs to check" in m for m in logs))
        self.assertTrue(any("preview [1/2]: Artist - SongA -> no strict match" in m for m in logs))
        self.assertTrue(any("preview [2/2]: Artist - SongB -> no strict match" in m for m in logs))

    def test_feat_stripped_miss_cached_and_deezer_preview_fallback(self):
        track = _track("p1", name="ORDER OF PROTECTION (feat. Guest)", artist="A$AP Rocky", duration_seconds=171.8)
        seen_urls: list[str] = []

        def fake_get(url, headers):
            seen_urls.append(url)
            if "itunes.apple.com" in url:
                return 200, json.dumps({"results": []})
            if "/search?" in url:
                return 200, json.dumps({
                    "data": [{
                        "id": 999,
                        "title": "ORDER OF PROTECTION (feat. Guest)",
                        "artist": {"name": "A$AP Rocky"},
                        "album": {"title": "Don't Be Dumb"},
                        "duration": 172,
                    }]
                })
            return 200, json.dumps({
                "id": 999,
                "title": "ORDER OF PROTECTION (feat. Guest)",
                "artist": {"name": "A$AP Rocky"},
                "preview": "https://cdns-preview.dzcdn.net/stream/x.mp3",
            })

        def fake_bytes(url, headers):
            return 200, b"fake-mp3"

        def fake_analyzer(path):
            self.assertTrue(str(path).endswith(".mp3"))
            return SourceFeature(
                source="apple_preview",
                energy=72.0,
                confidence=0.55,
                fetched_at="2026-12-23",
                provenance={"preview_provider": "deezer", "deezer_id": 999},
            )

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "song-features.json")
            stats = fetch_previews(
                [track],
                store,
                http_get=fake_get,
                http_get_bytes=fake_bytes,
                sleep=lambda _s: None,
                today="2026-12-23",
                analyzer=fake_analyzer,
                deezer_fallback=True,
            )
            self.assertEqual(stats["fetched"], 1)
            self.assertTrue(store.has_source(track, "apple_preview"))
            # (feat. Guest) stripped from iTunes query term
            self.assertNotIn("feat.", seen_urls[0].lower())

            # Miss caching: a second track with no match records a fresh miss and is skipped on rerun
            miss_track = _track("p2", name="Missing", artist="Nobody")
            def always_empty(url, headers):
                return 200, json.dumps({"results": [], "data": []})
            stats1 = fetch_previews(
                [miss_track], store, http_get=always_empty, sleep=lambda _s: None,
                today="2026-12-23", deezer_fallback=True,
            )
            self.assertEqual(stats1["misses_recorded"], 1)
            self.assertTrue(store.miss_active(miss_track, "apple_preview", "2026-12-23"))
            stats2 = fetch_previews(
                [miss_track], store, http_get=always_empty, sleep=lambda _s: None,
                today="2026-12-24", deezer_fallback=True,
            )
            self.assertEqual(stats2["cached"], 1)
            self.assertEqual(stats2["no_match"], 0)


class IncrementalSaveTests(unittest.TestCase):
    def test_cli_fetch_features_saves_on_mid_run_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            lib = tmp_path / "lib.json"
            lib.write_text(
                json.dumps(
                    {
                        "tracks": [
                            {"persistent_id": "1", "name": "A", "artist": "X"},
                            {"persistent_id": "2", "name": "B", "artist": "Y"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            ai_dir = tmp_path / "ai"
            ai_dir.mkdir()

            def partial_fetch(tracks, store, **kw):
                store.put_source(
                    tracks[0],
                    SourceFeature(
                        source="deezer",
                        energy=None,
                        confidence=0.7,
                        fetched_at="2026-12-22",
                        raw={"bpm": 120.0, "gain": -8.0, "deezer_id": 1},
                    ),
                )
                raise RuntimeError("boom")

            buf = io.StringIO()
            with (
                mock.patch.object(cli, "fetch_deezer", side_effect=partial_fetch),
                contextlib.redirect_stdout(buf),
                self.assertRaises(RuntimeError),
            ):
                cli.main(
                    [
                        "fetch-features",
                        "--library",
                        str(lib),
                        "--ai-dir",
                        str(ai_dir),
                        "--source",
                        "deezer",
                    ]
                )
            saved = FeatureStore(ai_dir / "song-features.json")
            self.assertTrue(saved.has_source(Track(persistent_id="1"), "deezer"))


class FlowTaggerFeatureCacheTests(unittest.TestCase):
    def test_fused_for_called_once_per_track_per_run(self):
        class CountingFeatures:
            def __init__(self):
                self.calls = 0

            def fused_for(self, track):
                self.calls += 1
                return None

        class StubClient:
            batch_schema = None
            item_schema = Path("/nonexistent")

            def ensure_schemas(self):
                return None

            def respond(self, tracks, schema, overviews, features):
                return json.dumps(
                    {"items": [{"id": 1, "energy": 55, "mood": "mellow"}]}
                )

        with tempfile.TemporaryDirectory() as tmp:
            cache = TagCache(Path(tmp) / "ai-tags.json")
            features = CountingFeatures()
            tagger = FlowTagger(
                cache,
                StubClient(),
                features=features,
                overviews_enabled=False,
            )
            tagger([_track("p1")])
        self.assertEqual(features.calls, 1)


class ScriptHygieneTests(unittest.TestCase):
    def test_run_sh_supports_fetch_features_flags(self):
        text = (ROOT / "run.sh").read_text(encoding="utf-8")
        self.assertIn("fetch-features deezer [limit]", text)
        self.assertIn('[ "${2#-}" != "$2" ]', text)

    def test_dump_library_clears_properties(self):
        text = (ROOT / "bridge" / "dump-library.applescript").read_text(
            encoding="utf-8"
        )
        self.assertIn("set my cPID to {}\n\tset my cName to {}", text)
        self.assertIn('set my cOut to {}\n\treturn "dumped "', text)


if __name__ == "__main__":
    unittest.main()
