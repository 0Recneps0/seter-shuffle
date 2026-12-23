"""Measured song features: fusion, cache, fetchers, preview DSP.

No network, no Mac: HTTP and decoding are injected fakes. The live
2026-12-22 sample (ReccoBeats 27/30, preview RMS ordering) is
recorded in song_features.py's docstring, not re-run here.
"""

import json
import math
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seter_shuffle import song_features
from seter_shuffle.ai_tags import build_prompt, track_signature
from seter_shuffle.song_data import data_quality_report, format_data_quality
from seter_shuffle.song_features import (
    FeatureStore,
    SourceFeature,
    analyze_audio_file,
    analyze_pcm,
    decode_audio,
    energy_profile,
    fetch_previews,
    fetch_reccobeats,
    fuse_sources,
    load_spotify_cache,
    normalize_name,
    preview_energy_from_metrics,
    profile_scalar_energy,
    spotify_id_for,
    strict_itunes_match,
)
from seter_shuffle.tracks import Track


def tr(pid="p1", name="Song", artist="Artist", **kw):
    return Track(persistent_id=pid, name=name, artist=artist, **kw)


def src(source, energy, confidence, raw=None):
    return SourceFeature(
        source=source, energy=energy, confidence=confidence,
        fetched_at="2026-12-22", raw=raw or {},
    )


class FusionTests(unittest.TestCase):
    def test_no_sources_no_fusion(self):
        self.assertIsNone(fuse_sources([]))

    def test_confidence_weighted_not_naive_average(self):
        fused = fuse_sources([
            src("reccobeats", 80, 0.8),
            src("apple_preview", 40, 0.55),
        ])
        # weights 0.8 vs 0.7*0.55=0.385: fused pulls toward ReccoBeats,
        # it is not the plain average of 60.
        self.assertGreater(fused.energy, 65)
        self.assertLess(fused.energy, 72)

    def test_disagreement_flagged_and_confidence_cut(self):
        agree = fuse_sources([src("reccobeats", 60, 0.8),
                              src("apple_preview", 55, 0.55)])
        disagree = fuse_sources([src("reccobeats", 85, 0.8),
                                 src("apple_preview", 40, 0.55)])
        self.assertFalse(agree.disagreement)
        self.assertTrue(disagree.disagreement)
        self.assertEqual(disagree.max_gap, 45)
        self.assertLess(disagree.confidence, agree.confidence)
        self.assertIn("SOURCES DISAGREE", disagree.panel_line())

    def test_local_file_replaces_preview_not_third_vote(self):
        fused = fuse_sources([
            src("reccobeats", 60, 0.8),
            src("apple_preview", 20, 0.55),
            src("local_file", 65, 0.85),
        ])
        self.assertEqual(
            [s.source for s in fused.sources],
            ["local_file", "reccobeats"],
        )
        self.assertGreater(fused.energy, 60)

    def test_panel_carries_recco_fields(self):
        fused = fuse_sources([src("reccobeats", 54, 0.8, raw={
            "valence": 0.37, "danceability": 0.665, "tempo": 138.8,
            "loudness": -7.1, "key": 4, "mode": 0,
        })])
        line = fused.panel_line()
        self.assertIn("measured energy 54", line)
        self.assertIn("valence 37", line)
        self.assertIn("tempo bpm 139", line)
        self.assertIn("key 4 minor", line)

    def test_feature_hash_changes_with_energy(self):
        a = fuse_sources([src("reccobeats", 50, 0.8)])
        b = fuse_sources([src("reccobeats", 80, 0.8)])
        self.assertNotEqual(a.feature_hash(), b.feature_hash())


class StoreTests(unittest.TestCase):
    def test_round_trip_and_fused(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "song-features.json"
            store = FeatureStore(path)
            store.put_source(tr(), src("reccobeats", 70, 0.8))
            store.save()
            again = FeatureStore(path)
            fused = again.fused_for(tr())
            self.assertEqual(fused.energy, 70)
            self.assertTrue(again.has_source(tr(), "reccobeats"))

    def test_guess_source_refused(self):
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            with self.assertRaises(ValueError):
                store.put_source(tr(), src("ai_guess", 50, 0.9))

    def test_low_confidence_refetch_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            self.assertTrue(store.put_source(tr(), src("reccobeats", 70, 0.8)))
            self.assertFalse(store.put_source(tr(), src("reccobeats", 20, 0.4)))
            self.assertEqual(store.fused_for(tr()).energy, 70)
            self.assertTrue(
                store.put_source(tr(), src("reccobeats", 20, 0.4), force=True)
            )
            self.assertEqual(store.fused_for(tr()).energy, 20)

    def test_corrupt_cache_quarantined_not_fatal(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "song-features.json"
            path.write_text("{nope", encoding="utf-8")
            store = FeatureStore(path)
            self.assertEqual(store.entries, {})
            self.assertTrue((Path(d) / "song-features.json.bad").exists())


class MatchingTests(unittest.TestCase):
    def test_normalize_strips_feat_and_accents(self):
        self.assertEqual(
            normalize_name("tv off (feat. Lefty Gunplay)"), "tv off"
        )
        self.assertEqual(normalize_name("JAŸ-Z"), "jay z")

    def test_spotify_cache_and_unique_title_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "track-cache.json"
            path.write_text(json.dumps({
                "pride|kendrick lamar": {
                    "uri": "spotify:track:AAA", "title": "PRIDE.",
                    "artist": "Kendrick Lamar",
                },
                "dup|one": {"uri": "spotify:track:BBB", "title": "Dup",
                            "artist": "One"},
                "dup|two": {"uri": "spotify:track:CCC", "title": "Dup",
                            "artist": "Two"},
                "gone|x": None,
            }), encoding="utf-8")
            mapping = load_spotify_cache(path)
            self.assertEqual(
                spotify_id_for(tr(name="PRIDE.", artist="Kendrick Lamar"),
                               mapping),
                "AAA",
            )
            # Unique title, artist spelling differs: still matches.
            self.assertEqual(
                spotify_id_for(tr(name="PRIDE.", artist="K. Lamar"), mapping),
                "AAA",
            )
            # Ambiguous title: refused.
            self.assertIsNone(
                spotify_id_for(tr(name="Dup", artist="Three"), mapping)
            )
            # Unique title, wholly different artist: a different song,
            # refused (review fix 2026-12-22).
            self.assertIsNone(
                spotify_id_for(tr(name="PRIDE.", artist="Someone Else"),
                               mapping)
            )

    def test_strict_itunes_match(self):
        track = tr(name="tv off", artist="Kendrick Lamar",
                   duration_seconds=220.7)
        results = [
            {"trackName": "tv off (Remix)", "artistName": "Kendrick Lamar",
             "previewUrl": "https://x/1", "trackTimeMillis": 220700},
            {"trackName": "tv off (feat. Lefty Gunplay)",
             "artistName": "Kendrick Lamar",
             "previewUrl": "https://x/2", "trackTimeMillis": 220700},
        ]
        match = strict_itunes_match(track, results)
        self.assertEqual(match["previewUrl"], "https://x/2")
        # Duration far off: a different edit, refused.
        results[1]["trackTimeMillis"] = 180000
        self.assertIsNone(strict_itunes_match(track, results))
        # No preview: refused.
        results[1]["trackTimeMillis"] = 220700
        results[1]["previewUrl"] = ""
        self.assertIsNone(strict_itunes_match(track, results))


class DspTests(unittest.TestCase):
    def _tone(self, seconds=2.0, rate=22050, freq=440.0, amp=0.5):
        return [
            amp * math.sin(2 * math.pi * freq * i / rate)
            for i in range(int(seconds * rate))
        ], rate

    def test_loud_vs_quiet_ordering(self):
        loud, rate = self._tone(amp=0.8)
        quiet, _ = self._tone(amp=0.05)
        loud_m = analyze_pcm(loud, rate)
        quiet_m = analyze_pcm(quiet, rate)
        self.assertGreater(loud_m["rms_dbfs"], quiet_m["rms_dbfs"] + 15)
        self.assertGreater(
            preview_energy_from_metrics(loud_m),
            preview_energy_from_metrics(quiet_m) + 30,
        )

    def test_silence_and_empty_are_safe(self):
        self.assertEqual(analyze_pcm([], 22050), {})
        metrics = analyze_pcm([0.0] * 22050, 22050)
        self.assertLess(metrics["rms_dbfs"], -60)
        self.assertLess(preview_energy_from_metrics(metrics), 20)

    def test_decode_via_injected_ffmpeg(self):
        pcm = struct.pack("<4h", 0, 16384, -16384, 0)

        def runner(argv):
            self.assertEqual(argv[0], "ffmpeg")
            return 0, pcm

        samples, rate = decode_audio(
            "x.m4a", runner=runner, which=lambda name: "/usr/bin/" + name
        )
        self.assertEqual(rate, 22050)
        self.assertEqual(samples[1], 0.5)

    def test_decode_no_tools_returns_none(self):
        self.assertIsNone(
            decode_audio("x.m4a", runner=lambda argv: (127, b""),
                         which=lambda name: None)
        )


class FetcherTests(unittest.TestCase):
    def test_reccobeats_batch_and_misses(self):
        tracks = [
            tr("p1", name="PRIDE.", artist="Kendrick Lamar"),
            tr("p2", name="Unknown", artist="Nobody"),
            tr("p3", name="No Match", artist="Someone"),
        ]
        mapping = {
            ("pride", "kendrick lamar"): "AAA",
            ("unknown", "nobody"): "BBB",
        }

        def http_get(url, headers):
            self.assertIn("ids=AAA,BBB", url)
            return 200, json.dumps({"content": [{
                "id": "rb1", "href": "https://open.spotify.com/track/AAA",
                "isrc": "X", "energy": 0.535, "valence": 0.37,
                "tempo": 138.8,
            }]})

        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fetch_reccobeats(
                tracks, store, mapping, http_get=http_get,
                sleep=lambda s: None, today="2026-12-22",
            )
            self.assertEqual(stats["fetched"], 1)
            self.assertEqual(stats["failed"], 1)      # BBB not in ReccoBeats
            self.assertEqual(stats["no_match"], 1)    # p3 has no Spotify ID
            fused = store.fused_for(tracks[0])
            self.assertAlmostEqual(fused.energy, 53.5)
            self.assertEqual(fused.panel["valence"], 0.37)
            # Second run: cached song skipped, no refetch of it.
            stats2 = fetch_reccobeats(
                tracks, store, mapping,
                http_get=lambda url, h: (200, '{"content": []}'),
                sleep=lambda s: None,
            )
            self.assertEqual(stats2["cached"], 1)

    def test_reccobeats_offline_is_fail_soft(self):
        def boom(url, headers):
            raise OSError("offline")

        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fetch_reccobeats(
                [tr(name="PRIDE.", artist="Kendrick Lamar")], store,
                {("pride", "kendrick lamar"): "AAA"},
                http_get=boom, sleep=lambda s: None,
            )
            self.assertEqual(stats["failed"], 1)
            self.assertEqual(stats["fetched"], 0)

    def test_preview_fetch_strict_and_analyzed(self):
        track = tr(name="Moon", artist="Kanye West", duration_seconds=156.1)

        def http_get(url, headers):
            return 200, json.dumps({"results": [{
                "trackName": "Moon", "artistName": "Kanye West",
                "collectionName": "Donda", "primaryGenreName": "Hip-Hop/Rap",
                "trackId": 1, "trackTimeMillis": 156100,
                "previewUrl": "https://x/preview.m4a",
            }]})

        def analyzer(path):
            self.assertTrue(Path(path).exists())
            return src("apple_preview", 45, 0.55)

        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fetch_previews(
                [track], store, http_get=http_get,
                http_get_bytes=lambda url, h: (200, b"fake-audio"),
                sleep=lambda s: None, analyzer=analyzer,
            )
            self.assertEqual(stats["fetched"], 1)
            self.assertEqual(store.fused_for(track).energy, 45)

    def test_preview_no_strict_match_counts_no_match(self):
        track = tr(name="EVIL J0RDAN", artist="Playboi Carti")

        def http_get(url, headers):
            return 200, json.dumps({"results": [{
                "trackName": "EVIL J0RDAN", "artistName": "vanquish",
                "previewUrl": "https://x/p.m4a", "trackTimeMillis": 1000,
            }]})

        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fetch_previews(
                [track], store, http_get=http_get,
                http_get_bytes=lambda url, h: (200, b"x"),
                sleep=lambda s: None,
            )
            self.assertEqual(stats["no_match"], 1)
            self.assertEqual(stats["fetched"], 0)


    def test_preview_limit_caps_attempts_not_successes(self):
        # Review fix: --limit 2 with all misses must stop after 2
        # searches, not keep searching until 2 successes land.
        tracks = [tr(f"p{i}", name=f"Song {i}", artist="Artist")
                  for i in range(5)]
        calls = []

        def http_get(url, headers):
            calls.append(url)
            return 200, json.dumps({"results": []})

        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            stats = fetch_previews(
                tracks, store, http_get=http_get,
                http_get_bytes=lambda url, h: (200, b"x"),
                sleep=lambda s: None, limit=2,
            )
            self.assertEqual(len(calls), 2)
            self.assertEqual(stats["no_match"], 2)
            self.assertEqual(stats["skipped"], 3)


class ReviewFixTests(unittest.TestCase):
    def test_put_source_survives_corrupt_entry(self):
        with tempfile.TemporaryDirectory() as d:
            store = FeatureStore(Path(d) / "f.json")
            track = tr()
            store.entries[track.persistent_id] = {
                "sources": {"reccobeats": "garbage"}}
            self.assertTrue(
                store.put_source(track, src("reccobeats", 70, 0.8)))
            store.entries[track.persistent_id] = "garbage"
            self.assertTrue(
                store.put_source(track, src("reccobeats", 70, 0.8)))

    def test_unknown_key_not_printed(self):
        fused = fuse_sources([src(
            "reccobeats", 70, 0.8, raw={"key": -1, "mode": 1})])
        self.assertNotIn("key -1", fused.panel_line())


class ProfileTests(unittest.TestCase):
    RATE = 8000

    def _tone(self, seconds, freq, amp):
        return [
            amp * math.sin(2 * math.pi * freq * i / self.RATE)
            for i in range(int(seconds * self.RATE))
        ]

    def _evil_jordan_shape(self):
        # Spencer's case: slow for about 1:30, then high energy.
        return self._tone(90, 220, 0.04) + self._tone(90, 440, 0.85)

    def test_slow_intro_high_later_flags_and_numbers(self):
        profile = energy_profile(
            self._evil_jordan_shape(), self.RATE, "full")
        self.assertEqual(profile["kind"], "full")
        self.assertEqual(len(profile["segments"]), 18)
        self.assertEqual(profile["segments"][0]["start_s"], 0.0)
        self.assertEqual(profile["segments"][-1]["end_s"], 180.0)
        self.assertLess(profile["intro_energy"], 20)
        self.assertGreater(profile["peak_energy"], 70)
        self.assertGreater(profile["outro_energy"], 70)
        self.assertGreaterEqual(profile["time_to_peak_s"], 90)
        self.assertTrue(profile["slow_start"])
        self.assertTrue(profile["late_peak"])
        # Scalar is the documented mean/peak blend, above the mean:
        # the slow intro does not drag it to the average.
        self.assertAlmostEqual(
            profile["scalar_energy"],
            profile_scalar_energy(
                profile["mean_energy"], profile["peak_energy"]),
            places=1,
        )
        self.assertGreater(
            profile["scalar_energy"], profile["mean_energy"] + 5)
        self.assertGreater(profile["scalar_energy"], 45)

    def test_steady_song_no_flags_scalar_tracks_mean(self):
        profile = energy_profile(self._tone(120, 330, 0.6), self.RATE, "full")
        self.assertFalse(profile["slow_start"])
        self.assertFalse(profile["late_peak"])
        self.assertAlmostEqual(
            profile["intro_energy"], profile["peak_energy"], delta=3)
        self.assertAlmostEqual(
            profile["scalar_energy"], profile["mean_energy"], delta=3)

    def test_preview_snippet_never_claims_intro(self):
        samples = self._tone(10, 220, 0.04) + self._tone(20, 440, 0.85)
        profile = energy_profile(samples, self.RATE, "snippet")
        self.assertEqual(profile["kind"], "snippet")
        self.assertFalse(profile["flags_assessed"])
        for key in ("intro_energy", "outro_energy", "time_to_peak_s",
                    "slow_start", "late_peak", "scalar_energy"):
            self.assertNotIn(key, profile)
        self.assertGreater(profile["peak_energy"], profile["mean_energy"])
        fused = fuse_sources([src(
            "apple_preview", 60, 0.55, raw={"profile": profile})])
        line = fused.panel_line()
        self.assertIn("snippet profile", line)
        self.assertIn("not intro", line)
        self.assertNotIn("slow-start", line)

    def test_cached_snippet_profile_claiming_intro_is_stripped(self):
        lying = {
            "kind": "snippet", "duration_s": 30,
            "segments": [{"start_s": 0, "end_s": 30, "energy": 80}],
            "mean_energy": 80, "peak_energy": 80,
            "intro_energy": 5, "slow_start": True,
            "time_to_peak_s": 90,
        }
        fused = fuse_sources([src(
            "apple_preview", 80, 0.55, raw={"profile": lying})])
        self.assertNotIn("intro_energy", fused.profile)
        self.assertNotIn("slow_start", fused.profile)
        self.assertIn("not intro", fused.panel_line())

    def test_evil_jordan_fusion_flagged_not_unflagged_low(self):
        profile = energy_profile(
            self._evil_jordan_shape(), self.RATE, "full")
        local = src("local_file", profile["scalar_energy"], 0.85,
                    raw={"profile": profile})
        fused = fuse_sources([src("reccobeats", 36, 0.8), local])
        # ReccoBeats alone said 36; the profile pulls the scalar up
        # and, crucially, the flag and numbers ride along.
        self.assertGreater(fused.energy, 45)
        self.assertTrue(fused.profile["slow_start"])
        line = fused.panel_line()
        self.assertIn("profile intro", line)
        self.assertIn("peak", line)
        self.assertIn("at 1:30", line)
        self.assertIn("slow-start", line)
        self.assertIn("late-peak", line)
        # Profile arrival changes the tag signature hash.
        bare = fuse_sources([src("reccobeats", 36, 0.8)])
        self.assertNotEqual(fused.feature_hash(), bare.feature_hash())

    def test_analyze_audio_file_full_vs_snippet_scalar(self):
        samples = self._evil_jordan_shape()
        with mock.patch.object(
            song_features, "decode_audio",
            return_value=(samples, self.RATE),
        ):
            local = analyze_audio_file("x.m4a", source="local_file")
            preview = analyze_audio_file(
                "x.m4a", source="apple_preview")
        self.assertEqual(local.raw["profile"]["kind"], "full")
        self.assertTrue(local.raw["profile"]["slow_start"])
        self.assertAlmostEqual(
            local.energy, local.raw["profile"]["scalar_energy"], places=1)
        self.assertEqual(preview.raw["profile"]["kind"], "snippet")
        self.assertNotIn("intro_energy", preview.raw["profile"])

    def test_profile_cache_round_trip_and_report(self):
        profile = energy_profile(
            self._evil_jordan_shape(), self.RATE, "full")
        track = tr(name="EVIL J0RDAN", artist="Playboi Carti")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "song-features.json"
            store = FeatureStore(path)
            store.put_source(track, src(
                "local_file", profile["scalar_energy"], 0.85,
                raw={"profile": profile}))
            store.save()
            fused = FeatureStore(path).fused_for(track)
        self.assertTrue(fused.profile["slow_start"])
        self.assertEqual(len(fused.profile["segments"]), 18)
        report = data_quality_report(
            [track], known_genre=lambda t: True, energy=lambda t: 50,
            features={track.persistent_id: fused},
        )
        self.assertEqual(report["features"]["full_profiles"], 1)
        self.assertEqual(report["features"]["slow_start_count"], 1)
        self.assertEqual(report["features"]["late_peak_count"], 1)
        lines = "\n".join(format_data_quality(report))
        self.assertIn("Energy profiles: 1 full, 0 snippet", lines)
        self.assertIn("PROFILE Playboi Carti - EVIL J0RDAN", lines)
        self.assertIn("slow-start", lines)
        prompt = build_prompt([track], None, {track.persistent_id: fused})
        self.assertIn("profile intro", prompt)
        self.assertIn("slow-start", prompt)


class PromptAndReportTests(unittest.TestCase):
    def test_prompt_carries_measured_line_and_signature_moves(self):
        track = tr(genre="Hip-Hop/Rap", year=2017)
        fused = fuse_sources([src("reccobeats", 54, 0.8,
                                  raw={"valence": 0.37})])
        prompt = build_prompt([track], None, {"p1": fused})
        self.assertIn("Measured features", prompt)
        self.assertIn("measured energy 54", prompt)
        self.assertEqual(build_prompt([track]), "1|Song|Artist|Hip-Hop/Rap|2017|")
        self.assertNotEqual(
            track_signature(track),
            track_signature(track, None, fused.feature_hash()),
        )

    def test_data_quality_feature_coverage_and_disagreements(self):
        tracks = [tr("p1", name="A", artist="X"), tr("p2", name="B", artist="Y")]
        features = {
            "p1": fuse_sources([src("reccobeats", 85, 0.8),
                                src("apple_preview", 40, 0.55)]),
        }
        report = data_quality_report(
            tracks, known_genre=lambda t: True, energy=lambda t: 50,
            features=features,
        )
        self.assertEqual(report["features"]["covered"], 1)
        self.assertEqual(report["features"]["disagreement_count"], 1)
        lines = "\n".join(format_data_quality(report))
        self.assertIn("Measured features: 1/2 songs covered", lines)
        self.assertIn("DISAGREE X - A", lines)

    def test_data_quality_without_features_says_so(self):
        report = data_quality_report(
            [tr()], known_genre=lambda t: True, energy=lambda t: 50,
        )
        self.assertIsNone(report["features"])
        self.assertIn(
            "no feature cache found",
            "\n".join(format_data_quality(report)),
        )


if __name__ == "__main__":
    unittest.main()
