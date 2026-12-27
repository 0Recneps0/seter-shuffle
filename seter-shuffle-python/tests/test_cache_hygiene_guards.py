"""NaN/Inf and malformed-metadata / cache-corruption guards (Milestone M1).

Covers Item #5 across tracks.py, flow.py, features_store.py, song_data.py,
and ai_tags.py, ensuring corrupt files, NaN/Inf floats, booleans, and
non-string metadata never crash Flow or write invalid JSON.
"""

from __future__ import annotations

import json
import random
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from seter_shuffle.ai_tags import (
    TagCache,
    _as_number,
    _field,
    build_prompt,
    track_signature,
    validate_tags,
)
from seter_shuffle.features_store import (
    FeatureStore,
    SourceFeature,
    _clean_profile,
    load_feature_entries_readonly,
    load_spotify_cache,
    normalize_name,
    strict_itunes_match,
)
from seter_shuffle.flow import AiTag, flow_energy, genre_group, prepare_flow
from seter_shuffle.settings import Settings
from seter_shuffle.song_data import (
    data_confidence,
    data_quality_report,
    song_data,
)
from seter_shuffle.tracks import (
    Track,
    _as_bool,
    _as_float,
    parse_date,
    track_from_dict,
    track_to_dict,
)

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


class TracksGuardsTests(unittest.TestCase):
    def test_non_finite_floats_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf"), "nan", "inf", True, False):
            self.assertIsNone(_as_float(bad), repr(bad))
        self.assertEqual(_as_float(120.5), 120.5)
        self.assertFalse(_as_bool(float("nan"), False))
        self.assertTrue(_as_bool(float("inf"), True))
        self.assertIsNone(parse_date(float("nan")))
        self.assertIsNone(parse_date(float("inf")))

    def test_track_from_and_to_dict_sanitize_nan_inf(self):
        tr = track_from_dict(
            {
                "persistent_id": "X1",
                "name": "Test",
                "artist": "Artist",
                "bpm": float("nan"),
                "duration_ms": float("inf"),
                "played_date": float("nan"),
            }
        )
        self.assertIsNone(tr.bpm)
        self.assertIsNone(tr.duration_seconds)
        self.assertIsNone(tr.played_date)
        # Even if constructed directly with NaN/Inf, track_to_dict stays finite-safe.
        dirty = Track(
            persistent_id="X2",
            bpm=float("nan"),
            duration_seconds=float("inf"),
        )
        dumped = track_to_dict(dirty)
        self.assertIsNone(dumped["bpm"])
        self.assertIsNone(dumped["duration_ms"])
        json.dumps(dumped, allow_nan=False)


class FlowGuardsTests(unittest.TestCase):
    def test_flow_energy_and_prepare_flow_guard_bad_bpm(self):
        base = Track(
            persistent_id="B0",
            name="Song",
            artist="Artist",
            genre="Pop",
            year=2020,
            bpm=None,
        )
        expected = flow_energy(base, now=NOW)
        for bad_bpm in (
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            "120",
            0.0,
            -10.0,
        ):
            tr = Track(
                persistent_id="B1",
                name="Song",
                artist="Artist",
                genre="Pop",
                year=2020,
                bpm=bad_bpm,  # type: ignore[arg-type]
            )
            self.assertEqual(flow_energy(tr, now=NOW), expected, repr(bad_bpm))

        pool = [
            Track(
                persistent_id=f"T{i}",
                name=f"Song {i}",
                artist=f"Artist {i}",
                genre="Pop",
                year=2015 + i,
                bpm=float("nan") if i % 2 == 0 else None,
                played_count=i * 3,
            )
            for i in range(12)
        ]
        ordered, energies, eligible = prepare_flow(
            pool, Settings(flow_size=10), random.Random(3), now=NOW
        )
        self.assertEqual(eligible, 12)
        self.assertEqual(len(ordered), 10)
        self.assertTrue(all(5 <= e <= 100 for e in energies))


class FeatureStoreGuardsTests(unittest.TestCase):
    def test_clean_profile_rejects_non_list_segments(self):
        for bad_segments in (123, {"start_s": 0}, "segments", None):
            raw = {
                "kind": "snippet",
                "segments": bad_segments,
                "mean_energy": 50.0,
                "peak_energy": 70.0,
            }
            self.assertIsNone(_clean_profile("apple_preview", raw))

    def test_normalize_name_handles_non_strings(self):
        self.assertEqual(normalize_name(None), "")  # type: ignore[arg-type]
        self.assertEqual(normalize_name(12345), "12345")  # type: ignore[arg-type]
        self.assertEqual(normalize_name(["Song"]), "song")  # type: ignore[arg-type]

    def test_load_spotify_cache_skips_malformed_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spotify-cache.json"
            path.write_text(
                json.dumps(
                    {
                        "bad_title": {
                            "uri": "spotify:track:BAD1",
                            "title": ["not", "a", "str"],
                            "artist": "Artist",
                        },
                        "bad_artist": {
                            "uri": "spotify:track:BAD2",
                            "title": "Song",
                            "artist": {"name": "Dict"},
                        },
                        "good": {
                            "uri": "spotify:track:GOOD",
                            "title": "Good Song",
                            "artist": "Good Artist",
                        },
                    }
                ),
                encoding="utf-8",
            )
            mapping = load_spotify_cache(path)
            self.assertEqual(mapping, {("good song", "good artist"): "GOOD"})

    def test_strict_itunes_match_skips_non_mapping_and_bad_duration(self):
        tr = Track(
            persistent_id="M1",
            name="Song",
            artist="Artist",
            duration_seconds=float("nan"),
        )
        results = [
            "not-a-dict",
            None,
            {"trackName": 123, "artistName": "Artist", "previewUrl": "https://x"},
            {"trackName": "Song", "artistName": None, "previewUrl": "https://x"},
            {
                "trackName": "Song",
                "artistName": "Artist",
                "previewUrl": "https://example.invalid/p.m4a",
                "trackTimeMillis": float("nan"),
            },
        ]
        # Does not crash; matches primary valid entry when duration is NaN.
        match = strict_itunes_match(tr, results)  # type: ignore[arg-type]
        self.assertIsNotNone(match)
        self.assertEqual(match["previewUrl"], "https://example.invalid/p.m4a")

    def test_feature_store_save_sanitizes_nan_inf_and_uses_allow_nan_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "song-features.json"
            store = FeatureStore(path)
            feat = SourceFeature(
                source="reccobeats",
                energy=65.0,
                confidence=0.8,
                fetched_at="2026-12-27",
                provenance={"score": float("nan"), "nested": [1.0, float("inf")]},
                raw={"valence": float("nan"), "tempo": 120.0, "meta": {"x": float("-inf")}},
            )
            dumped = feat.to_dict()
            self.assertIsNone(dumped["provenance"]["score"])
            self.assertEqual(dumped["provenance"]["nested"], [1.0, None])
            self.assertIsNone(dumped["raw"]["valence"])
            self.assertIsNone(dumped["raw"]["meta"]["x"])

            tr = Track(persistent_id="S1", name="Song", artist="Artist")
            store.put_source(tr, feat)
            # Also inject non-finite float directly into entries to verify save() sanitization.
            store.entries["S1"]["extra"] = float("nan")
            store.save()

            raw_text = path.read_text(encoding="utf-8")
            self.assertNotIn("NaN", raw_text)
            self.assertNotIn("Infinity", raw_text)
            parsed = json.loads(
                raw_text,
                parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)),
            )
            self.assertEqual(parsed["format"], 1)

    def test_malformed_song_features_json_quarantine_vs_readonly(self):
        bad_payloads = (
            b"{truncated",
            b"[1, 2, 3]",
            json.dumps({"format": 999, "entries": {}}).encode("utf-8"),
            b"\xff\xfe\x00\x00invalid-utf8",
        )
        for idx, raw in enumerate(bad_payloads):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"song-features-{idx}.json"
                path.write_bytes(raw)
                entries, status = load_feature_entries_readonly(path)
                self.assertEqual(entries, {})
                self.assertEqual(status, "unreadable")
                # Strictly read-only must NEVER rename/quarantine!
                self.assertTrue(path.exists())
                self.assertFalse(path.with_name(path.name + ".bad").exists())

                store = FeatureStore(path)
                self.assertEqual(store.entries, {})
                self.assertTrue(path.with_name(path.name + ".bad").exists())

    def test_miss_active_handles_non_dict_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = FeatureStore(Path(tmp) / "f.json")
            tr = Track(persistent_id="M1", name="Song", artist="Artist")
            store.entries["M1"] = "corrupt"  # type: ignore[assignment]
            self.assertFalse(store.miss_active(tr, "deezer", "2026-12-27"))
            store.entries["M1"] = {"misses": "corrupt"}  # type: ignore[dict-item]
            self.assertFalse(store.miss_active(tr, "deezer", "2026-12-27"))


class SongDataGuardsTests(unittest.TestCase):
    def test_non_string_fields_and_nan_bpm_in_song_data(self):
        tr = Track(
            persistent_id="D1",
            name=None,  # type: ignore[arg-type]
            artist=123,  # type: ignore[arg-type]
            genre=["Trap"],  # type: ignore[arg-type]
            album={"title": "Live"},  # type: ignore[arg-type]
            bpm=float("nan"),
            year=True,  # type: ignore[arg-type]
            duration_seconds=float("inf"),
        )
        sd = song_data(tr)
        self.assertIsNone(sd.subgenre)
        self.assertEqual(sd.markers, ())
        score, missing = data_confidence(tr, known_genre=False, data=sd)
        self.assertEqual(score, 0)
        self.assertIn("bpm", missing)
        self.assertIn("duration", missing)
        report = data_quality_report(
            [tr],
            known_genre=lambda t: genre_group(t.genre) != 7,
            energy=flow_energy,
        )
        self.assertEqual(report["total"], 1)


class AiTagsGuardsTests(unittest.TestCase):
    def test_as_number_and_validate_tags_reject_nan_inf_and_bool(self):
        for bad in (float("nan"), float("inf"), float("-inf"), "NaN", "Infinity", True, False):
            self.assertIsNone(_as_number(bad), repr(bad))
        reply = json.dumps(
            [
                {"n": 1, "energy": 55, "mood": "calm"},
                {"n": 2, "energy": float("nan"), "mood": "calm"},
                {"n": 3, "energy": float("inf"), "mood": "dark"},
                {"n": 4, "energy": True, "mood": "upbeat"},
            ],
            allow_nan=True,
        )
        parsed = validate_tags(reply, [1, 2, 3, 4])
        self.assertEqual(parsed, {1: AiTag(55, "calm")})

    def test_field_handles_non_str_and_null_bytes(self):
        self.assertEqual(_field(None), "")
        self.assertEqual(_field("A\x00B|C\nD"), "A B C D")
        self.assertEqual(_field(42), "42")
        tr = Track(
            persistent_id="A1",
            name="Song\x00Name",
            artist="Art",
            bpm=float("nan"),
        )
        self.assertTrue(track_signature(tr))
        self.assertEqual(build_prompt([tr]), "1|Song Name|Art|||")

    def test_tag_cache_load_quarantines_bad_files_and_filters_bad_entries(self):
        for idx, raw in enumerate(
            (
                b"{broken",
                b"[1, 2]",
                b'{"format": 1, "entries": {"a": {"energy": 50}}}\x00',
                b"\xff\xfe\x00\x00",
            )
        ):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"ai-tags-{idx}.json"
                path.write_bytes(raw)
                cache = TagCache(path)
                self.assertEqual(cache.entries, {})
                self.assertTrue(path.with_name(path.name + ".bad").exists())

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ai-tags.json"
            tr_ok = Track(persistent_id="ok", name="Ok", artist="A")
            sig_ok = track_signature(tr_ok)
            path.write_text(
                json.dumps(
                    {
                        "format": 1,
                        "entries": {
                            "bad_bool": {"energy": True, "sig": sig_ok},
                            "bad_hi": {"energy": 101, "sig": sig_ok},
                            "bad_lo": {"energy": -1, "sig": sig_ok},
                            "bad_type": "not-a-dict",
                            "ok": {"energy": 60, "mood": "calm", "sig": sig_ok},
                        },
                    }
                ),
                encoding="utf-8",
            )
            cache = TagCache(path)
            self.assertEqual(list(cache.entries.keys()), ["ok"])
            self.assertEqual(cache.get(tr_ok), AiTag(60, "calm"))
            # Save with allow_nan=False even if metadata holds NaN float.
            cache.entries["ok"]["extra"] = float("nan")
            cache.save()
            saved = path.read_text(encoding="utf-8")
            self.assertNotIn("NaN", saved)
            json.loads(
                saved,
                parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)),
            )


if __name__ == "__main__":
    unittest.main()
