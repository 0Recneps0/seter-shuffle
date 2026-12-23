"""Claude patch integration: genre overrides, Flow ordering pin,
and the Deezer panel-only source (adapted, gain sign corrected).

No network: Deezer HTTP and sleeping are injected fakes. The
rejected half of the patch (measured.py energy blend with the
inverted gain sign) is pinned absent by the fusion tests here:
Deezer data must never move fused energy.
"""

import contextlib
import io
import json
import random
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from seter_shuffle import cli
from seter_shuffle.ai_tags import build_prompt
from seter_shuffle.flow import flow_energy, genre_group, prepare_flow
from seter_shuffle.settings import Settings
from seter_shuffle.song_data import data_quality_report, format_data_quality
from seter_shuffle.song_features import (
    FeatureStore,
    LookupFailed,
    SourceFeature,
    deezer_lookup,
    fetch_deezer,
    fuse_sources,
)
from seter_shuffle.tracks import Track

TODAY = "2026-12-22"


def tr(pid="p1", name="Song", artist="Band", **kw):
    kw.setdefault("duration_seconds", 200.0)
    return Track(persistent_id=pid, name=name, artist=artist, **kw)


def src(source, energy, confidence, raw=None, provenance=None):
    return SourceFeature(
        source=source, energy=energy, confidence=confidence,
        fetched_at=TODAY, raw=raw or {}, provenance=provenance or {},
    )


def deezer_src(bpm=120.0, gain=-9.0, confidence=0.7, verified=True):
    return src(
        "deezer", None, confidence,
        raw={"bpm": bpm, "gain": gain, "deezer_id": 7, "isrc": "X1",
             "album": "Album", "duration": 200},
        provenance={"matched_title": "Song", "matched_artist": "Band",
                    "query": "q", "duration_verified": verified},
    )


def hit(id=7, title="Song", artist="Band", duration=201, album="Album"):
    item = {"id": id, "title": title, "duration": duration,
            "artist": {"name": artist}}
    if album is not None:
        item["album"] = {"title": album}
    return item


class FakeDeezer:
    """Search results + per-id full records, with call/sleep logs."""

    def __init__(self, results=(), full=None, full_by_id=None):
        self.results = list(results)
        self.full = full if full is not None else {
            "bpm": 120.0, "gain": -9.0, "isrc": "USXXX1",
            "title": "Song", "artist": {"name": "Band"},
            "album": {"title": "Album"}, "duration": 201,
        }
        self.full_by_id = full_by_id or {}
        self.urls = []
        self.sleeps = []

    def get(self, url, headers):
        self.urls.append(url)
        if "/track/" in url:
            track_id = int(url.rsplit("/", 1)[-1])
            body = self.full_by_id.get(track_id, self.full)
        else:
            body = {"data": self.results}
        return 200, json.dumps(body)

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    def lookup(self, track):
        return deezer_lookup(
            track, http_get=self.get, sleep=self.sleep, today=TODAY)

    def fetch(self, tracks, store, **kw):
        kw.setdefault("today", TODAY)
        return fetch_deezer(
            tracks, store, http_get=self.get, sleep=self.sleep, **kw)


class GenreOverrideTests(unittest.TestCase):
    def test_compound_genres(self):
        self.assertEqual(genre_group("Alternative Rap"), 2)
        self.assertEqual(genre_group("Alternative Hip-Hop"), 2)
        self.assertEqual(genre_group("alternative r&b"), 2)
        self.assertEqual(genre_group("Alternative Folk"), 5)
        self.assertEqual(genre_group("Alternative Country"), 5)
        self.assertEqual(genre_group("Dancehall"), 10)
        # Untouched neighbours keep their old groups.
        self.assertEqual(genre_group("Alternative"), 1)
        self.assertEqual(genre_group("Dance"), 3)
        self.assertEqual(genre_group(""), 7)
        self.assertEqual(genre_group(None), 7)

    def test_bpm_present_energy_is_legacy_invariant(self):
        # Overrides live in genre_group only; the BPM path scores
        # with the legacy groups exactly as before the patch.
        for genre in ("Alternative Rap", "Alternative Folk", "Dancehall"):
            with_bpm = tr(genre=genre, bpm=120.0)
            self.assertEqual(flow_energy(with_bpm), 83, genre)
        self.assertEqual(
            flow_energy(tr(genre="Alternative Rap", bpm=120.0)),
            flow_energy(tr(genre="Alternative", bpm=120.0)),
        )
        self.assertEqual(
            flow_energy(tr(genre="Dancehall", bpm=120.0)),
            flow_energy(tr(genre="Dance", bpm=120.0)),
        )

    def test_missing_bpm_energy_uses_new_group(self):
        self.assertEqual(flow_energy(tr(genre="Alternative Rap")), 55)
        self.assertEqual(flow_energy(tr(genre="Alternative Folk")), 47)
        self.assertEqual(flow_energy(tr(genre="Dancehall")), 54)
        self.assertEqual(flow_energy(tr(genre="Alternative")), 58)


class FlowOrderingPinTests(unittest.TestCase):
    def test_prepare_flow_ordering_pin(self):
        # Pin for the adopted speedup (stranded bisect+memoize,
        # polish current-cost cache, early-exit cost): genres here
        # are untouched by the overrides, so this order is the
        # pre-patch order and must not drift.
        genres = ["Hip-Hop", "Pop", "Rock", "Jazz", "Country",
                  "Classical", "Gospel", "Latin", "Afrobeats",
                  "Soundtrack"]
        tracks = [
            Track(
                persistent_id=f"p{i:03d}", name=f"Song {i}",
                artist=f"Artist {i % 37}", genre=genres[i % len(genres)],
                album=f"Album {i % 23}", year=1990 + i % 35,
                played_count=(i * 7) % 90, rating=(i % 6) * 20,
                favorited=i % 9 == 0,
                duration_seconds=150 + (i * 13) % 180,
            )
            for i in range(200)
        ]
        ordered, energies, eligible = prepare_flow(
            tracks, Settings(flow_size=50, flow_pool_max=120),
            random.Random(1),
            now=datetime(2026, 12, 22, tzinfo=timezone.utc),
        )
        self.assertEqual(eligible, 200)
        self.assertEqual(
            [t.persistent_id for t in ordered],
            ["p085", "p194", "p115", "p025", "p169", "p079", "p073",
             "p146", "p133", "p163", "p164", "p129", "p139", "p158",
             "p188", "p157", "p067", "p007", "p180", "p000", "p090",
             "p031", "p061", "p152", "p052", "p132", "p027", "p177",
             "p107", "p111", "p108", "p141", "p010", "p162", "p072",
             "p081", "p198", "p063", "p046", "p186", "p084", "p114",
             "p035", "p005", "p075", "p109", "p019", "p104", "p116",
             "p103"],
        )
        self.assertEqual(
            energies,
            [40, 41, 42, 43, 44, 42, 46, 47, 46, 48, 50, 52, 53, 54,
             56, 54, 56, 57, 59, 59, 61, 60, 61, 62, 66, 67, 68, 69,
             70, 71, 68, 73, 74, 76, 74, 75, 70, 67, 65, 60, 59, 60,
             54, 52, 53, 48, 49, 43, 40, 38],
        )


class DeezerMatchingTests(unittest.TestCase):
    def test_strict_hit_stores_panel_record(self):
        fake = FakeDeezer([hit()])
        feature, reason = fake.lookup(tr(album="Album"))
        self.assertEqual(reason, "hit")
        self.assertIsNone(feature.energy)
        self.assertEqual(feature.confidence, 0.7)
        self.assertEqual(feature.raw["bpm"], 120.0)
        self.assertEqual(feature.raw["gain"], -9.0)
        self.assertEqual(feature.raw["deezer_id"], 7)
        self.assertEqual(feature.raw["isrc"], "USXXX1")
        self.assertEqual(feature.raw["album"], "Album")
        self.assertEqual(feature.raw["duration"], 201)
        self.assertEqual(feature.provenance["matched_title"], "Song")
        self.assertEqual(feature.provenance["matched_artist"], "Band")
        self.assertIn("artist:", feature.provenance["query"])
        self.assertTrue(feature.provenance["duration_verified"])
        # Pacing: at least 0.2s before every request.
        self.assertTrue(fake.sleeps)
        self.assertTrue(all(s >= 0.2 for s in fake.sleeps))

    def test_feat_parenthetical_and_artist_joiner_match(self):
        fake = FakeDeezer([hit()])
        feature, reason = fake.lookup(
            tr(name="Song (feat. Guest)", artist="Band & Friend"))
        self.assertEqual(reason, "hit")
        self.assertIsNotNone(feature)

    def test_version_artist_and_duration_mismatches_refused(self):
        for bad in (
            hit(title="Song (Live)"),
            hit(title="Song - Remix"),
            hit(artist="Ban"),
            hit(artist="Bandcamp"),
            hit(duration=240),
        ):
            feature, reason = FakeDeezer([bad]).lookup(tr())
            self.assertIsNone(feature, bad)
            self.assertEqual(reason, "no_match", bad)

    def test_album_match_preferred_over_ambiguous_candidates(self):
        results = [
            hit(id=7, album="Other Album"),
            hit(id=8, album="Album"),
        ]
        full_by_id = {
            7: {"bpm": 90.0, "gain": -4.0},
            8: {"bpm": 150.0, "gain": -12.0},
        }
        fake = FakeDeezer(results, full_by_id=full_by_id)
        feature, reason = fake.lookup(tr(album="Album"))
        self.assertEqual(reason, "hit")
        self.assertEqual(feature.raw["deezer_id"], 8)
        self.assertEqual(feature.raw["bpm"], 150.0)

    def test_ambiguous_candidates_refused(self):
        results = [hit(id=7, album="One"), hit(id=8, album="Two")]
        for full_by_id in (
            {7: {"bpm": 90.0, "gain": -9.0},
             8: {"bpm": 150.0, "gain": -9.0}},   # bpm materially apart
            {7: {"bpm": 120.0, "gain": -4.0},
             8: {"bpm": 120.0, "gain": -12.0}},  # gain materially apart
        ):
            fake = FakeDeezer(results, full_by_id=full_by_id)
            feature, reason = fake.lookup(tr(album=""))
            self.assertIsNone(feature)
            self.assertEqual(reason, "ambiguous")

    def test_agreeing_duplicates_are_not_ambiguous(self):
        results = [hit(id=7, duration=203), hit(id=8, duration=200)]
        full_by_id = {
            7: {"bpm": 120.0, "gain": -9.0, "duration": 203},
            8: {"bpm": 121.0, "gain": -9.4, "duration": 200},
        }
        feature, reason = FakeDeezer(
            results, full_by_id=full_by_id).lookup(tr())
        self.assertEqual(reason, "hit")
        self.assertEqual(feature.raw["deezer_id"], 8)  # closest duration

    def test_duration_unknown_lowers_confidence_and_flags(self):
        fake = FakeDeezer([hit(duration=None)])
        feature, reason = fake.lookup(tr())
        self.assertEqual(reason, "hit")
        self.assertEqual(feature.confidence, 0.45)
        self.assertFalse(feature.provenance["duration_verified"])
        fused = fuse_sources([feature])
        self.assertIn("duration-unverified", fused.panel_line())
        # Track duration unknown is unverified too.
        feature2, _ = FakeDeezer([hit()]).lookup(
            tr(duration_seconds=None))
        self.assertEqual(feature2.confidence, 0.45)

    def test_duration_verified_preferred_over_unverified(self):
        results = [hit(id=7, duration=None), hit(id=8, duration=200)]
        full_by_id = {
            7: {"bpm": 90.0, "gain": -4.0},
            8: {"bpm": 120.0, "gain": -9.0, "duration": 200},
        }
        feature, reason = FakeDeezer(
            results, full_by_id=full_by_id).lookup(tr())
        self.assertEqual(reason, "hit")
        self.assertEqual(feature.raw["deezer_id"], 8)
        self.assertEqual(feature.confidence, 0.7)

    def test_deezer_id_validated_before_url_use(self):
        for bad_id in ("../7", "7?x=1", True, 7.5, None, 0, -3, [7]):
            fake = FakeDeezer([hit(id=bad_id)])
            feature, reason = fake.lookup(tr())
            self.assertIsNone(feature, bad_id)
            self.assertEqual(reason, "no_match", bad_id)
            self.assertFalse(
                any("/track/" in url for url in fake.urls), bad_id)
        feature, reason = FakeDeezer([hit(id="7")]).lookup(tr())
        self.assertEqual(reason, "hit")
        self.assertEqual(feature.raw["deezer_id"], 7)

    def test_non_string_fields_do_not_crash(self):
        weird = [
            {"id": 7, "title": 123, "artist": {"name": "Band"}},
            {"id": 8, "title": "Song", "artist": {"name": None}},
            {"id": 9, "title": "Song", "artist": "Band"},
            "not-a-dict",
            None,
        ]
        feature, reason = FakeDeezer(weird).lookup(tr())
        self.assertIsNone(feature)
        self.assertEqual(reason, "no_match")
        # Malformed full-record fields read as missing, not a crash.
        fake = FakeDeezer(
            [hit(album=5)],
            full={"bpm": "fast", "gain": [-9], "isrc": 9,
                  "album": {"title": 5}, "duration": "long"},
        )
        feature, reason = fake.lookup(tr())
        self.assertIsNone(feature)
        self.assertEqual(reason, "empty")

    def test_huge_numeric_fields_do_not_crash(self):
        fake = FakeDeezer([hit(id="9" * 5000)])
        feature, reason = fake.lookup(tr())
        self.assertIsNone(feature)
        self.assertEqual(reason, "no_match")
        fake = FakeDeezer(
            [hit()], full={"bpm": 10**400, "gain": -(10**400)})
        feature, reason = fake.lookup(tr())
        self.assertIsNone(feature)
        self.assertEqual(reason, "empty")
        fused = fuse_sources([deezer_src(bpm=10**400, gain=-9.0)])
        self.assertNotIn("deezer_tempo_bpm", fused.panel)
        self.assertEqual(fused.panel["deezer_gain_db"], -9.0)

    def test_both_bpm_and_gain_null_is_a_miss_not_a_hit(self):
        fake = FakeDeezer([hit()], full={"bpm": 0, "gain": 0})
        feature, reason = fake.lookup(tr())
        self.assertIsNone(feature)
        self.assertEqual(reason, "empty")
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fake.fetch([tr()], store)
            self.assertEqual(stats["fetched"], 0)
            self.assertEqual(stats["no_match"], 1)
            self.assertFalse(store.has_source(tr(), "deezer"))
            self.assertIsNone(store.fused_for(tr()))


class DeezerFetchTests(unittest.TestCase):
    def test_miss_recorded_with_retry_date_and_skipped_until_then(self):
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            fake = FakeDeezer([])
            stats = fake.fetch([tr()], store)
            self.assertEqual(stats["no_match"], 1)
            self.assertEqual(stats["misses_recorded"], 1)
            record = store.entries["p1"]["misses"]["deezer"]
            self.assertEqual(record["checked_at"], TODAY)
            self.assertEqual(record["retry_after"], "2027-03-22")
            calls = len(fake.urls)
            stats = fake.fetch([tr()], store)
            self.assertEqual(stats["cached"], 1)
            self.assertEqual(len(fake.urls), calls)  # no new requests
            stats = fake.fetch([tr()], store, today="2027-03-22")
            self.assertEqual(stats["no_match"], 1)
            self.assertGreater(len(fake.urls), calls)

    def test_hit_clears_miss_and_cached_hit_skips(self):
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            store.put_miss(tr(), "deezer", "2026-01-01", reason="no_match")
            fake = FakeDeezer([hit()])
            stats = fake.fetch([tr()], store)
            self.assertEqual(stats["fetched"], 1)
            self.assertNotIn("misses", store.entries["p1"])
            calls = len(fake.urls)
            stats = fake.fetch([tr()], store)
            self.assertEqual(stats["cached"], 1)
            self.assertEqual(len(fake.urls), calls)

    def test_limit_caps_attempted_favorites_and_most_played_first(self):
        tracks = [
            tr("plain", "Plain", "Band", played_count=1),
            tr("played", "Played", "Band", played_count=90),
            tr("fav", "Fav", "Band", played_count=2, favorited=True),
        ]
        results = [hit(id=1, title="Plain"), hit(id=2, title="Played"),
                   hit(id=3, title="Fav")]
        full_by_id = {i: {"bpm": 120.0, "gain": -9.0} for i in (1, 2, 3)}
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            fake = FakeDeezer(results, full_by_id=full_by_id)
            stats = fake.fetch(tracks, store, limit=2)
            self.assertEqual(stats["fetched"], 2)
            self.assertEqual(stats["skipped"], 1)
            self.assertTrue(store.has_source(tracks[2], "deezer"))
            self.assertTrue(store.has_source(tracks[1], "deezer"))
            self.assertFalse(store.has_source(tracks[0], "deezer"))

    def test_quota_retries_with_backoff_then_succeeds(self):
        calls = {"n": 0}
        sleeps = []

        def get(url, headers):
            calls["n"] += 1
            if calls["n"] == 1:
                return 200, json.dumps({"error": {"code": 4}})
            if "/track/" in url:
                return 200, json.dumps({"bpm": 120.0, "gain": -9.0})
            return 200, json.dumps({"data": [hit()]})

        feature, reason = deezer_lookup(
            tr(), http_get=get, sleep=sleeps.append, today=TODAY)
        self.assertEqual(reason, "hit")
        self.assertIn(5.0, sleeps)  # quota backoff
        self.assertTrue(all(s >= 0.2 for s in sleeps))

    def test_lookup_failed_never_cached_as_miss_and_stops_at_three(self):
        def down(url, headers):
            raise OSError("offline")

        tracks = [tr(f"p{i}", f"Song {i}") for i in range(6)]
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fetch_deezer(
                tracks, store, http_get=down, sleep=lambda s: None,
                today=TODAY)
            self.assertEqual(stats["failed"], 3)
            self.assertEqual(stats["skipped"], 3)
            self.assertEqual(stats["misses_recorded"], 0)
            self.assertEqual(store.entries, {})

    def test_malformed_responses_are_failures_not_misses(self):
        for status, body in (
            (500, "boom"),
            (200, "not json"),
            (200, json.dumps({"data": {"not": "a list"}})),
            (200, json.dumps({"error": {"code": 999}})),
        ):
            with self.assertRaises(LookupFailed, msg=body):
                deezer_lookup(
                    tr(), http_get=lambda u, h: (status, body),
                    sleep=lambda s: None, today=TODAY)


class DeezerFusionPanelTests(unittest.TestCase):
    def test_deezer_never_moves_fused_energy(self):
        voting = [
            src("reccobeats", 80, 0.8, raw={"tempo": 140.0,
                                            "loudness": -7.0}),
            src("apple_preview", 40, 0.55, raw={"tempo_bpm": 138.0}),
        ]
        plain = fuse_sources(voting)
        with_deezer = fuse_sources(voting + [deezer_src()])
        self.assertEqual(with_deezer.energy, plain.energy)
        self.assertEqual(with_deezer.confidence, plain.confidence)
        self.assertEqual(with_deezer.disagreement, plain.disagreement)
        self.assertEqual(with_deezer.max_gap, plain.max_gap)
        self.assertEqual(
            [s.source for s in with_deezer.sources],
            [s.source for s in plain.sources],
        )
        self.assertEqual(
            [s.source for s in with_deezer.panel_sources], ["deezer"])

    def test_deezer_only_fuses_without_energy_or_div_zero(self):
        fused = fuse_sources([deezer_src(bpm=98.0, gain=-18.0)])
        self.assertIsNone(fused.energy)
        self.assertEqual(fused.confidence, 0.0)
        self.assertEqual(fused.sources, ())
        self.assertEqual(fused.panel["tempo"], 98.0)
        self.assertEqual(fused.tempo_source, "deezer")
        line = fused.panel_line()
        self.assertIn("no measured energy", line)
        self.assertIn("no energy vote", line)
        self.assertIn("deezer tempo bpm 98", line)
        # Sign-corrected: gain is loudness-direction, never negated.
        self.assertIn("deezer_gain_db -18.0", line)
        self.assertIn("more negative = quieter", line)
        self.assertNotIn("measured energy 98", line)

    def test_stored_deezer_energy_is_discarded_on_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "f.json"
            path.write_text(json.dumps({
                "format": 1,
                "entries": {"p1": {
                    "artist": "Band", "title": "Song",
                    "sources": {"deezer": {
                        "energy": 99, "confidence": 0.7,
                        "fetched_at": TODAY, "provenance": {},
                        "raw": {"bpm": 70.0, "gain": -20.0},
                    }},
                }},
            }), encoding="utf-8")
            fused = FeatureStore(path).fused_for(tr())
            self.assertIsNone(fused.energy)
            self.assertEqual(fused.panel["deezer_gain_db"], -20.0)

    def test_tempo_precedence_recco_then_deezer_then_preview(self):
        preview = src("apple_preview", 50, 0.55, raw={"tempo_bpm": 100.0})
        recco = src("reccobeats", 60, 0.8, raw={"tempo": 140.0})
        fused = fuse_sources([preview, deezer_src(bpm=120.0), recco])
        self.assertEqual(fused.panel["tempo"], 140.0)
        self.assertEqual(fused.tempo_source, "reccobeats")
        fused = fuse_sources([preview, deezer_src(bpm=120.0)])
        self.assertEqual(fused.panel["tempo"], 120.0)
        self.assertEqual(fused.tempo_source, "deezer")
        fused = fuse_sources([preview])
        self.assertEqual(fused.panel["tempo"], 100.0)
        self.assertEqual(fused.tempo_source, "apple_preview")

    def test_tempo_disagreement_and_octave_flags(self):
        recco = src("reccobeats", 60, 0.8, raw={"tempo": 140.0})
        fused = fuse_sources([recco, deezer_src(bpm=70.0)])
        self.assertIn("TEMPO DISAGREE", fused.panel_line())
        self.assertIn("(octave)", fused.panel_line())
        fused = fuse_sources([
            src("reccobeats", 60, 0.8, raw={"tempo": 70.0}),
            deezer_src(bpm=141.0),
        ])
        self.assertIn("(octave)", fused.panel_line())
        fused = fuse_sources([recco, deezer_src(bpm=110.0)])
        self.assertIn("TEMPO DISAGREE", fused.panel_line())
        self.assertNotIn("(octave)", fused.panel_line())
        fused = fuse_sources([recco, deezer_src(bpm=143.0)])
        self.assertNotIn("TEMPO DISAGREE", fused.panel_line())

    def test_gain_divergence_flag(self):
        recco = src("reccobeats", 60, 0.8, raw={"loudness": -7.0})
        fused = fuse_sources([recco, deezer_src(gain=-13.0)])
        self.assertIn("LOUDNESS DIVERGE", fused.panel_line())
        fused = fuse_sources([recco, deezer_src(gain=-9.0)])
        self.assertNotIn("LOUDNESS DIVERGE", fused.panel_line())

    def test_feature_hash_and_prompt_carry_deezer_panel(self):
        plain = fuse_sources([src("reccobeats", 60, 0.8)])
        with_deezer = fuse_sources(
            [src("reccobeats", 60, 0.8), deezer_src()])
        self.assertNotEqual(plain.feature_hash(), with_deezer.feature_hash())
        prompt = build_prompt(
            [tr()], features={"p1": fuse_sources([deezer_src()])})
        self.assertIn("deezer tempo bpm 120", prompt)
        self.assertIn("deezer_gain_db -9.0", prompt)
        self.assertIn("no energy vote", prompt)

    def test_data_quality_counts_deezer_coverage(self):
        tracks = [tr("p1"), tr("p2", "Other")]
        features = {
            "p1": fuse_sources([deezer_src()]),
            "p2": fuse_sources([src("reccobeats", 60, 0.8)]),
        }
        report = data_quality_report(
            tracks, known_genre=lambda t: True, energy=lambda t: 50,
            features=features)
        feature_report = report["features"]
        self.assertEqual(feature_report["covered"], 2)
        self.assertEqual(feature_report["energy_covered"], 1)
        self.assertEqual(feature_report["deezer_covered"], 1)
        self.assertEqual(feature_report["sources"]["deezer"], 1)
        # Mean confidence is over energy-covered songs only.
        self.assertEqual(feature_report["mean_confidence"], 0.8)
        lines = format_data_quality(report)
        self.assertTrue(any("Deezer panel data: 1/2" in line
                            for line in lines))


class DeezerCliTests(unittest.TestCase):
    def _library(self, tmp):
        lib = Path(tmp) / "lib.json"
        lib.write_text(json.dumps([{
            "persistent_id": "p1", "name": "Song", "artist": "Band",
            "duration_ms": 200000,
        }]), encoding="utf-8")
        return lib

    def test_source_deezer_explicit_and_saves_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._library(tmp)

            def fake_fetch(tracks, store, limit=None, refresh=False,
                           log=None):
                store.put_miss(tracks[0], "deezer", TODAY,
                               reason="no_match")
                return {"checked": 1, "cached": 0, "fetched": 0,
                        "failed": 0, "no_match": 1, "skipped": 0,
                        "ambiguous": 0, "misses_recorded": 1}

            out = io.StringIO()
            with mock.patch.object(cli, "fetch_deezer", fake_fetch), \
                    contextlib.redirect_stdout(out):
                code = cli.main([
                    "fetch-features", "--library", str(lib),
                    "--ai-dir", tmp, "--source", "deezer", "--limit", "5",
                ])
            self.assertEqual(code, 0)
            self.assertIn("Deezer panel features", out.getvalue())
            self.assertIn("no energy vote", out.getvalue())
            saved = json.loads(
                (Path(tmp) / "song-features.json").read_text())
            self.assertIn("misses", saved["entries"]["p1"])

    def test_both_never_fetches_deezer(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._library(tmp)
            stats = {"checked": 1, "cached": 0, "fetched": 0,
                     "failed": 0, "no_match": 0, "skipped": 0}
            with mock.patch.object(cli, "fetch_deezer") as deezer, \
                    mock.patch.object(
                        cli, "fetch_previews", return_value=stats), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = cli.main([
                    "fetch-features", "--library", str(lib),
                    "--ai-dir", tmp, "--source", "both",
                ])
            self.assertEqual(code, 0)
            deezer.assert_not_called()

    def test_run_sh_wires_deezer_explicitly(self):
        text = (Path(__file__).parent.parent / "run.sh").read_text(
            encoding="utf-8")
        self.assertIn("fetch-features deezer [limit]", text)
        self.assertIn("--source deezer", text)


if __name__ == "__main__":
    unittest.main()
