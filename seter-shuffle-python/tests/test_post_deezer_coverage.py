"""Tests for the read-only post-Deezer source resilience breakdown."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.cli import main as cli_main
from seter_shuffle.features_store import SourceFeature, fuse_sources
from seter_shuffle.song_data import data_quality_report, format_data_quality
from seter_shuffle.tracks import Track


def _track(pid, name="Song", artist="Artist", played_count=0, **kw):
    base = dict(
        persistent_id=pid,
        name=name,
        artist=artist,
        genre="Rock",
        album="Album",
        year=2022,
        duration_seconds=200.0,
        played_count=played_count,
    )
    base.update(kw)
    return Track(**base)


def _src(source, energy, confidence=0.8, provenance=None, raw=None):
    return SourceFeature(
        source=source,
        energy=energy,
        confidence=confidence,
        fetched_at="2026-12-26",
        provenance={} if provenance is None else provenance,
        raw={} if raw is None else raw,
    )


def _deezer_panel(bpm=120.0, gain=-8.5):
    return _src("deezer", None, 0.7, raw={"bpm": bpm, "gain": gain})


class PostDeezerResilienceTests(unittest.TestCase):
    def test_mutually_exclusive_tiers_sum_to_total(self):
        tracks = [
            _track("1", "Local + Recco", "A"),
            _track("2", "Local Replaces Deezer Preview", "B"),
            _track("3", "Recco + Deezer Preview", "C"),
            _track("4", "iTunes Preview Only", "D"),
            _track("5", "Deezer Preview Low Plays", "E", played_count=3),
            _track("6", "Deezer Preview High Plays", "F", played_count=42),
            _track("7", "Deezer Panel Only Low", "G", played_count=2),
            _track("8", "Deezer Panel Only High", "H", played_count=19),
            _track("9", "Uncovered", "I"),
        ]
        features = {
            "1": fuse_sources([_src("local_file", 70, 0.85), _src("reccobeats", 72, 0.8)]),
            "2": fuse_sources([
                _src("local_file", 65, 0.85),
                _src("apple_preview", 62, 0.55, provenance={"preview_provider": "deezer"}),
            ]),
            "3": fuse_sources([
                _src("reccobeats", 58, 0.8),
                _src("apple_preview", 60, 0.55, provenance={"preview_provider": "DEEZER"}),
            ]),
            "4": fuse_sources([
                _src("apple_preview", 55, 0.55, provenance={"preview_provider": "itunes"}),
            ]),
            "5": fuse_sources([
                _src("apple_preview", 50, 0.55, provenance={"preview_provider": "deezer"}),
            ]),
            "6": fuse_sources([
                _src("apple_preview", 52, 0.55, provenance={"preview_provider": "deezer"}),
            ]),
            "7": fuse_sources([_deezer_panel()]),
            "8": fuse_sources([_deezer_panel(bpm=128.0, gain=-6.0)]),
        }

        report = data_quality_report(
            tracks,
            known_genre=lambda t: True,
            energy=lambda t: 50,
            examples=10,
            features=features,
        )
        res = report["features"]["source_resilience"]

        self.assertEqual(res["resilient"], 3)
        self.assertEqual(res["resilient_local_file"], 2)
        self.assertEqual(res["resilient_reccobeats"], 2)
        self.assertEqual(res["resilient_both"], 1)
        self.assertEqual(res["preview_only_itunes"], 1)
        self.assertEqual(res["preview_only_deezer"], 2)
        self.assertEqual(res["deezer_panel_only"], 2)
        self.assertEqual(res["uncovered"], 1)
        # Track 2's Deezer preview was replaced by local_file; tracks 3, 5, 6 remain active.
        self.assertEqual(res["deezer_preview_total"], 3)
        self.assertEqual(
            res["resilient"]
            + res["preview_only_itunes"]
            + res["preview_only_deezer"]
            + res["deezer_panel_only"]
            + res["uncovered"],
            len(tracks),
        )
        self.assertEqual(
            [row["persistent_id"] for row in res["preview_only_deezer_examples"]],
            ["6", "5"],
        )
        self.assertEqual(
            [row["persistent_id"] for row in res["deezer_panel_only_examples"]],
            ["8", "7"],
        )

        lines = format_data_quality(report)
        text = "\n".join(lines)
        self.assertIn("Source resilience (post-Deezer sunset):", text)
        self.assertIn(
            "Resilient (local_file/reccobeats): 3/9 (33.3%) "
            "[local_file 2, reccobeats 2, both 1]",
            text,
        )
        self.assertIn("Preview-only (iTunes): 1/9 (11.1%)", text)
        self.assertIn("Preview-only (Deezer fallback, cached): 2/9 (22.2%)", text)
        self.assertIn("Deezer panel-only (no energy vote): 2/9 (22.2%)", text)
        self.assertIn("Uncovered (no measured features): 1/9 (11.1%)", text)
        self.assertIn("Active Deezer-fallback previews: 3", text)
        self.assertIn("DEEZER-FALLBACK PREVIEW F - Deezer Preview High Plays (42 plays)", text)
        self.assertIn("DEEZER-ONLY PANEL H - Deezer Panel Only High (19 plays)", text)
        self.assertIn("strengthen 4 Deezer-dependent songs", text)
        self.assertEqual(lines[-1], "Nothing was changed.")

    def test_empty_library_and_zero_examples_and_legacy_report(self):
        report = data_quality_report(
            [],
            known_genre=lambda t: True,
            energy=lambda t: 50,
            examples=0,
            features={},
        )
        res = report["features"]["source_resilience"]
        self.assertEqual(res["resilient"], 0)
        self.assertEqual(res["uncovered"], 0)
        self.assertEqual(res["preview_only_deezer_examples"], [])
        text = "\n".join(format_data_quality(report))
        self.assertIn("Resilient (local_file/reccobeats): 0/0 (0.0%)", text)
        self.assertNotIn("Tip:", text)

        # Legacy feature report dict lacking source_resilience still formats cleanly.
        legacy = {
            "total": 1,
            "confidence_mean": 80.0,
            "confidence_bands": {"80-100": 1, "60-79": 0, "40-59": 0, "0-39": 0},
            "missing": {},
            "subgenre_known": 0,
            "subgenres": [],
            "markers": [],
            "explicit_known": 0,
            "nudged": 0,
            "examples": [],
            "features": {
                "covered": 1,
                "energy_covered": 1,
                "deezer_covered": 0,
                "sources": {"reccobeats": 1},
                "mean_confidence": 0.8,
                "disagreements": [],
                "disagreement_count": 0,
            },
        }
        legacy_text = "\n".join(format_data_quality(legacy))
        self.assertNotIn("Source resilience", legacy_text)
        self.assertTrue(legacy_text.endswith("Nothing was changed."))

    def test_unknown_preview_provider_counts_as_itunes_and_malformed_metadata_safe(self):
        malformed = _track("m1", artist=None, name=123, played_count=True)  # type: ignore[arg-type]
        features = {
            "m1": fuse_sources([
                _src("apple_preview", 48, 0.55, provenance="not-a-dict"),  # type: ignore[arg-type]
            ]),
        }
        report = data_quality_report(
            [malformed],
            known_genre=lambda t: True,
            energy=lambda t: 50,
            features=features,
        )
        res = report["features"]["source_resilience"]
        self.assertEqual(res["preview_only_itunes"], 1)
        self.assertEqual(res["preview_only_deezer"], 0)

        malformed_dz = _track("m2", artist=None, name=None, played_count=False)  # type: ignore[arg-type]
        report_dz = data_quality_report(
            [malformed_dz],
            known_genre=lambda t: True,
            energy=lambda t: 50,
            features={"m2": fuse_sources([_deezer_panel()])},
        )
        ex = report_dz["features"]["source_resilience"]["deezer_panel_only_examples"]
        self.assertEqual(
            ex,
            [{"persistent_id": "m2", "artist": "", "title": "", "played_count": 0}],
        )

    def test_cli_data_quality_emits_resilience_and_leaves_cache_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            lib = tmp_path / "lib.json"
            lib.write_text(
                json.dumps({
                    "tracks": [
                        {
                            "persistent_id": "P1",
                            "name": "Fallback Hit",
                            "artist": "Band",
                            "genre": "Rock",
                            "year": 2021,
                            "duration_ms": 180000,
                            "played_count": 11,
                        },
                        {
                            "persistent_id": "P2",
                            "name": "Local Cut",
                            "artist": "Band",
                            "genre": "Rock",
                            "year": 2021,
                            "duration_ms": 200000,
                        },
                    ]
                }),
                encoding="utf-8",
            )
            ai_dir = tmp_path / "ai"
            ai_dir.mkdir()
            cache_path = ai_dir / "song-features.json"
            raw_cache = json.dumps({
                "format": 1,
                "entries": {
                    "P1": {
                        "sources": {
                            "apple_preview": {
                                "energy": 61.0,
                                "confidence": 0.55,
                                "fetched_at": "2026-12-20",
                                "provenance": {"preview_provider": "deezer"},
                                "raw": {"tempo_bpm": 118.0},
                            }
                        }
                    },
                    "P2": {
                        "sources": {
                            "local_file": {
                                "energy": 74.0,
                                "confidence": 0.85,
                                "fetched_at": "2026-12-20",
                                "provenance": {},
                                "raw": {"tempo_bpm": 124.0},
                            }
                        }
                    },
                },
            })
            cache_path.write_text(raw_cache, encoding="utf-8")
            out_path = tmp_path / "dq.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main([
                    "data-quality",
                    "--library", str(lib),
                    "--ai-dir", str(ai_dir),
                    "--out", str(out_path),
                ])
            self.assertEqual(rc, 0)
            self.assertEqual(cache_path.read_text(encoding="utf-8"), raw_cache)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            res = data["features"]["source_resilience"]
            self.assertEqual(res["resilient"], 1)
            self.assertEqual(res["preview_only_deezer"], 1)
            self.assertEqual(res["deezer_preview_total"], 1)
            stdout_text = buf.getvalue()
            self.assertIn("Source resilience (post-Deezer sunset):", stdout_text)
            self.assertIn("strengthen 1 Deezer-dependent song", stdout_text)
            self.assertIn("DEEZER-FALLBACK PREVIEW Band - Fallback Hit (11 plays)", stdout_text)


if __name__ == "__main__":
    unittest.main()
