"""Deezer API sunset & deprecation handling tests (Milestone M1).

Covers DeezerApiDeprecated on HTTP 403/410 and JSON deprecation error
codes/markers, zero-retry fail-fast behavior, miss-queue preservation,
cached entry preservation, stats["deprecated"], and fetch_previews
disabling Deezer fallback without blocking iTunes previews.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.features_deezer import (
    DeezerApiDeprecated,
    LookupFailed,
    deezer_lookup,
    fetch_deezer,
)
from seter_shuffle.features_store import FeatureStore, SourceFeature
from seter_shuffle.song_features import fetch_previews
from seter_shuffle.tracks import Track

TODAY = "2026-12-27"


def _tr(pid: str = "p1", name: str = "Song", artist: str = "Band", **kw) -> Track:
    kw.setdefault("duration_seconds", 200.0)
    return Track(persistent_id=pid, name=name, artist=artist, **kw)


class DeezerSunsetLookupTests(unittest.TestCase):
    def test_deprecated_is_subclass_of_lookup_failed(self):
        self.assertTrue(issubclass(DeezerApiDeprecated, LookupFailed))

    def test_http_403_and_410_raise_immediately_without_retries(self):
        for status in (403, 410):
            calls: list[str] = []
            sleeps: list[float] = []

            def fake_get(url: str, headers: dict[str, str], code: int = status):
                calls.append(url)
                return code, json.dumps({"error": "forbidden"})

            with self.assertRaises(DeezerApiDeprecated):
                deezer_lookup(
                    _tr(),
                    http_get=fake_get,
                    sleep=sleeps.append,
                    today=TODAY,
                )
            self.assertEqual(len(calls), 1, f"HTTP {status} must not retry")
            self.assertEqual(len(sleeps), 1, f"HTTP {status} must not backoff")

    def test_json_error_codes_and_markers_raise_immediately(self):
        payloads = (
            {"error": {"code": 100, "type": "ParameterException", "message": "bad"}},
            {"error": {"code": 200, "type": "OAuthException", "message": "auth"}},
            {"error": {"code": 300, "type": "OAuthException", "message": "invalid token"}},
            {"error": {"code": 403, "message": "forbidden"}},
            {"error": {"code": "410", "message": "gone"}},
            {"error": {"code": 999, "type": "ApiException", "message": "Endpoint deprecated"}},
            {"error": {"code": 999, "type": "SunsetError", "message": "API will sunset"}},
            {"error": {"code": 999, "message": "This service is discontinued"}},
            {"error": {"code": 999, "message": "No longer supported without OAuth"}},
            {"error": {"code": 999, "message": "Missing access token or app_id"}},
            {"error": {"code": 999, "message": "Permission required; unauthenticated"}},
        )
        for payload in payloads:
            calls: list[str] = []
            sleeps: list[float] = []

            def fake_get(url: str, headers: dict[str, str], body: dict = payload):
                calls.append(url)
                return 200, json.dumps(body)

            with self.assertRaises(DeezerApiDeprecated, msg=str(payload)):
                deezer_lookup(
                    _tr(),
                    http_get=fake_get,
                    sleep=sleeps.append,
                    today=TODAY,
                )
            self.assertEqual(len(calls), 1, str(payload))
            self.assertEqual(len(sleeps), 1, str(payload))

    def test_transient_quota_and_busy_still_retry_as_lookup_failed(self):
        for code in (4, 700):
            calls: list[str] = []
            sleeps: list[float] = []

            def fake_get(url: str, headers: dict[str, str], err_code: int = code):
                calls.append(url)
                return 200, json.dumps({"error": {"code": err_code, "message": "busy"}})

            with self.assertRaises(LookupFailed) as ctx:
                deezer_lookup(_tr(), http_get=fake_get, sleep=sleeps.append, today=TODAY)
            self.assertNotIsInstance(ctx.exception, DeezerApiDeprecated)
            self.assertEqual(len(calls), 3)
            self.assertEqual(sleeps, [0.2, 5.0, 0.2, 10.0, 0.2, 15.0])


class FetchDeezerSunsetTests(unittest.TestCase):
    def test_fetch_deezer_stops_immediately_preserves_cache_and_skips_put_miss(self):
        cached_track = _tr("c1", name="Cached", artist="Artist", played_count=100, favorited=True)
        missed_track = _tr("m1", name="OldMiss", artist="Artist", played_count=90, favorited=True)
        pending_1 = _tr("p1", name="First", artist="Artist", played_count=50)
        pending_2 = _tr("p2", name="Second", artist="Artist", played_count=40)
        pending_3 = _tr("p3", name="Third", artist="Artist", played_count=30)

        calls: list[str] = []
        progress_events: list[tuple[int, int, str, str]] = []
        logs: list[str] = []

        def fake_get(url: str, headers: dict[str, str]):
            calls.append(url)
            return 410, json.dumps({"error": {"code": 410, "message": "API sunset"}})

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "song-features.json")
            store.put_source(
                cached_track,
                SourceFeature(
                    source="deezer",
                    energy=None,
                    confidence=0.7,
                    fetched_at="2026-12-01",
                    raw={"bpm": 120.0, "gain": -8.5},
                ),
            )
            store.put_miss(missed_track, "deezer", TODAY, reason="no_match")

            stats = fetch_deezer(
                [cached_track, missed_track, pending_1, pending_2, pending_3],
                store,
                http_get=fake_get,
                sleep=lambda _s: None,
                today=TODAY,
                log=logs.append,
                progress=lambda done, total, label, outcome: progress_events.append(
                    (done, total, label, outcome)
                ),
            )

            self.assertEqual(len(calls), 1)
            self.assertEqual(stats["deprecated"], 1)
            self.assertEqual(stats["failed"], 1)
            self.assertEqual(stats["skipped"], 2)
            self.assertEqual(stats["misses_recorded"], 0)
            self.assertEqual(stats["cached"], 2)
            self.assertEqual(stats["cached_hit"], 1)
            self.assertEqual(stats["miss_cached"], 1)
            # Pending tracks must not have misses recorded.
            self.assertNotIn("p1", store.entries)
            self.assertNotIn("p2", store.entries)
            self.assertNotIn("p3", store.entries)
            # Existing cached data remains intact.
            self.assertTrue(store.has_source(cached_track, "deezer"))
            self.assertEqual(
                progress_events,
                [(1, 3, "Artist - First", "deprecated")],
            )
            self.assertTrue(any("deprecated" in msg.lower() for msg in logs))


class FetchPreviewsDeezerSunsetTests(unittest.TestCase):
    def test_fetch_previews_disables_deezer_fallback_without_blocking_itunes(self):
        t1 = _tr("t1", name="No Itunes One", artist="Artist", played_count=100)
        t2 = _tr("t2", name="No Itunes Two", artist="Artist", played_count=80)
        t3 = _tr("t3", name="Itunes Hit", artist="Artist", played_count=60)

        itunes_calls: list[str] = []
        deezer_calls: list[str] = []
        logs: list[str] = []

        def fake_get(url: str, headers: dict[str, str]):
            if "api.deezer.com" in url:
                deezer_calls.append(url)
                return 403, json.dumps({"error": {"code": 403, "message": "sunset"}})
            itunes_calls.append(url)
            if "Itunes+Hit" in url:
                return 200, json.dumps(
                    {
                        "results": [
                            {
                                "trackName": "Itunes Hit",
                                "artistName": "Artist",
                                "previewUrl": "https://example.invalid/preview.m4a",
                                "trackTimeMillis": 200000,
                                "trackId": 42,
                                "collectionName": "Album",
                                "primaryGenreName": "Pop",
                            }
                        ]
                    }
                )
            return 200, json.dumps({"results": []})

        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "song-features.json")
            stats = fetch_previews(
                [t1, t2, t3],
                store,
                http_get=fake_get,
                http_get_bytes=lambda _u, _h: (200, b"audio-bytes"),
                sleep=lambda _s: None,
                today=TODAY,
                log=logs.append,
                analyzer=lambda _p: SourceFeature(
                    source="apple_preview",
                    energy=72.0,
                    confidence=0.55,
                    fetched_at=TODAY,
                ),
                deezer_fallback=True,
            )

            # Deezer was tried once (for t1), deprecated, and never called for t2.
            self.assertEqual(len(deezer_calls), 1)
            self.assertEqual(len(itunes_calls), 3)
            self.assertEqual(stats["deezer_deprecated"], 1)
            self.assertEqual(stats["no_match"], 2)
            self.assertEqual(stats["fetched"], 1)
            # t1 triggered DeezerApiDeprecated, so no miss is recorded for t1.
            self.assertFalse(store.miss_active(t1, "apple_preview", TODAY))
            # t2 had no iTunes match once Deezer fallback was disabled, so miss recorded.
            self.assertTrue(store.miss_active(t2, "apple_preview", TODAY))
            self.assertEqual(stats["misses_recorded"], 1)
            # t3 still succeeded via iTunes.
            self.assertTrue(store.has_source(t3, "apple_preview"))
            self.assertTrue(any("disabled" in msg.lower() for msg in logs))


if __name__ == "__main__":
    unittest.main()
