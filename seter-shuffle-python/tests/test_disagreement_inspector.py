"""Unit tests for the read-only Source Disagreement Inspector."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.cli import main as cli_main
from seter_shuffle.features_store import (
    SourceFeature,
    load_feature_entries_readonly,
)
from seter_shuffle.song_data import (
    disagreement_inspector_report,
    format_disagreements,
)
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "run.sh"


def _track(pid="p1", name="Song", artist="Artist", **kw) -> Track:
    base = dict(
        persistent_id=pid,
        name=name,
        artist=artist,
        duration_seconds=215.0,
        bpm=0,
    )
    base.update(kw)
    return Track(**base)


def _src(source, energy, confidence=0.8, raw=None, provenance=None):
    return SourceFeature(
        source=source,
        energy=energy,
        confidence=confidence,
        fetched_at="2026-12-25",
        provenance=provenance or {},
        raw=raw or {},
    )


class DisagreementInspectorTests(unittest.TestCase):
    def test_threshold_boundary_and_sorting_include_every_disagreement(self):
        tracks = [
            _track("exact", name="Boundary", artist="B"),
            _track("small_gap", name="Moderate", artist="M"),
            _track("big_gap", name="Huge", artist="A"),
            _track("tie_z", name="Zulu", artist="Z"),
            _track("tie_a", name="Alpha", artist="A"),
            _track("deezer_only", name="PanelOnly", artist="P"),
        ]
        # Build >10 disagreements by adding 12 tracks so we verify no cap.
        for i in range(12):
            tracks.append(_track(f"extra_{i:02d}", name=f"Extra {i}", artist="E"))

        raw_sources = {
            "exact": [_src("reccobeats", 75.0), _src("apple_preview", 50.0)],
            "small_gap": [_src("reccobeats", 70.0), _src("apple_preview", 40.0)],
            "big_gap": [_src("reccobeats", 90.0), _src("apple_preview", 30.0)],
            "tie_z": [_src("reccobeats", 80.0), _src("apple_preview", 45.0)],
            "tie_a": [_src("reccobeats", 80.0), _src("apple_preview", 45.0)],
            "deezer_only": [
                _src(
                    "deezer",
                    None,
                    confidence=0.45,
                    raw={"bpm": 120, "gain": -9.0},
                    provenance={"duration_verified": False},
                )
            ],
        }
        for i in range(12):
            raw_sources[f"extra_{i:02d}"] = [
                _src("reccobeats", 80.0),
                _src("apple_preview", 52.0),
            ]

        report = disagreement_inspector_report(tracks, raw_sources)
        self.assertEqual(report["covered"], 18)
        self.assertEqual(report["energy_covered"], 17)
        # 1 (big) + 2 (tie) + 1 (small) + 12 (extra) = 16; exact 25.0 excluded
        self.assertEqual(report["disagreement_count"], 16)
        self.assertEqual(report["panel_flag_only_count"], 1)
        self.assertEqual(
            [r["persistent_id"] for r in report["rows"][:4]],
            ["big_gap", "tie_a", "tie_z", "small_gap"],
        )
        self.assertNotIn("exact", [r["persistent_id"] for r in report["rows"]])

    def test_side_by_side_roles_replaced_preview_deezer_flags_and_profiles(self):
        track = _track(
            "t1",
            name="EVIL J0RDAN",
            artist="Playboi Carti",
            duration_seconds=184.0,
            bpm=140,
        )
        raw_sources = {
            "t1": [
                _src(
                    "reccobeats",
                    36.0,
                    confidence=0.80,
                    raw={"tempo": 138.8, "loudness": -7.1},
                ),
                _src(
                    "apple_preview",
                    72.0,
                    confidence=0.55,
                    provenance={"preview_provider": "deezer"},
                    raw={
                        "tempo_bpm": 141.0,
                        "rms_dbfs": -10.5,
                        "profile": {
                            "kind": "snippet",
                            "mean_energy": 68.0,
                            "peak_energy": 80.0,
                            "segments": [
                                {"start_s": 0.0, "end_s": 10.0, "energy": 68.0}
                            ],
                        },
                    },
                ),
                _src(
                    "local_file",
                    82.0,
                    confidence=0.85,
                    raw={
                        "tempo_bpm": 140.2,
                        "rms_dbfs": -8.2,
                        "profile": {
                            "kind": "full",
                            "duration_s": 184.0,
                            "mean_energy": 60.0,
                            "peak_energy": 95.0,
                            "intro_energy": 30.0,
                            "outro_energy": 55.0,
                            "time_to_peak_s": 95.0,
                            "scalar_energy": 82.0,
                            "slow_start": True,
                            "late_peak": True,
                            "segments": [
                                {"start_s": 0.0, "end_s": 10.0, "energy": 30.0}
                            ],
                        },
                    },
                ),
                _src(
                    "deezer",
                    None,
                    confidence=0.45,
                    provenance={"duration_verified": False},
                    raw={"bpm": 70.0, "gain": -12.5},
                ),
            ]
        }

        report = disagreement_inspector_report([track], raw_sources)
        self.assertEqual(report["disagreement_count"], 1)
        row = report["rows"][0]
        self.assertEqual(row["library_bpm"], 140.0)
        self.assertEqual(row["max_gap"], 46.0)
        self.assertEqual(row["sources"]["reccobeats"]["role"], "vote")
        self.assertEqual(row["sources"]["local_file"]["role"], "vote")
        self.assertEqual(row["sources"]["apple_preview"]["role"], "replaced")
        self.assertEqual(row["sources"]["deezer"]["role"], "panel")
        self.assertIsNone(row["sources"]["deezer"]["energy"])
        self.assertEqual(row["sources"]["deezer"]["bpm"], 70.0)
        self.assertEqual(row["sources"]["deezer"]["loudness_db"], -12.5)
        self.assertIn("deezer-preview", row["sources"]["apple_preview"]["note"])
        self.assertIn(
            "replaced by local_file", row["sources"]["apple_preview"]["note"]
        )
        self.assertIn("snippet", row["sources"]["apple_preview"]["note"])
        self.assertIn("slow-start", row["sources"]["local_file"]["note"])
        self.assertIn("late-peak", row["sources"]["local_file"]["note"])
        self.assertIn("dur-unverified", row["sources"]["deezer"]["note"])
        self.assertTrue(any("TEMPO DISAGREE" in f for f in row["panel_flags"]))
        self.assertTrue(any("LOUDNESS DIVERGE" in f for f in row["panel_flags"]))

        plain_lines = format_disagreements(report, use_color=False)
        plain = "\n".join(plain_lines)
        self.assertNotIn("\033[", plain)
        self.assertIn("Playboi Carti - EVIL J0RDAN (3:04, lib BPM 140)", plain)
        self.assertIn("reccobeats", plain)
        self.assertIn("apple_preview", plain)
        self.assertIn("local_file", plain)
        self.assertIn("deezer", plain)
        self.assertIn("replaced", plain)
        self.assertIn("-12.5 dB", plain)
        self.assertIn("more negative = quieter", plain)
        self.assertEqual(plain_lines[-1], "Nothing was changed.")

        colored = "\n".join(format_disagreements(report, use_color=True))
        self.assertIn("\033[", colored)

    def test_malformed_metadata_is_ignored_safely(self):
        track = _track(
            "bad",
            name="Weird $ Song (日本語)",
            artist="A$AP",
            duration_seconds=float("nan"),
            bpm=float("inf"),
        )
        raw_sources = {
            "bad": [
                _src(
                    "reccobeats",
                    80.0,
                    raw={"tempo": "not-a-number", "loudness": float("nan")},
                ),
                _src(
                    "apple_preview",
                    20.0,
                    raw={"tempo_bpm": True, "rms_dbfs": float("inf")},
                ),
                _src(
                    "deezer",
                    None,
                    raw={"bpm": 0, "gain": -8.0},
                ),
            ]
        }
        report = disagreement_inspector_report([track], raw_sources)
        self.assertEqual(report["disagreement_count"], 1)
        row = report["rows"][0]
        self.assertIsNone(row["duration_seconds"])
        self.assertIsNone(row["library_bpm"])
        self.assertIsNone(row["sources"]["reccobeats"]["bpm"])
        self.assertIsNone(row["sources"]["reccobeats"]["loudness_db"])
        self.assertIsNone(row["sources"]["apple_preview"]["bpm"])
        self.assertIsNone(row["sources"]["apple_preview"]["loudness_db"])
        self.assertIsNone(row["sources"]["deezer"]["bpm"])
        self.assertEqual(row["sources"]["deezer"]["loudness_db"], -8.0)
        text = "\n".join(format_disagreements(report))
        self.assertIn("A$AP - Weird $ Song (日本語) (—, lib BPM —)", text)

    def test_zero_missing_and_unreadable_states(self):
        empty = disagreement_inspector_report([], {}, cache_status="missing")
        empty_text = "\n".join(format_disagreements(empty))
        self.assertIn("fetch-features", empty_text)
        self.assertTrue(empty_text.endswith("Nothing was changed."))

        unreadable = disagreement_inspector_report(
            [], {}, cache_status="unreadable"
        )
        unreadable_text = "\n".join(format_disagreements(unreadable))
        self.assertIn("left untouched, not quarantined", unreadable_text)

        zero = disagreement_inspector_report(
            [_track("p1")],
            {"p1": [_src("reccobeats", 60.0), _src("apple_preview", 55.0)]},
            cache_status="ok",
        )
        zero_text = "\n".join(format_disagreements(zero))
        self.assertIn("No source disagreements over 25 energy points", zero_text)


class ReadonlyCacheAndCliTests(unittest.TestCase):
    def test_corrupt_cache_never_quarantined_by_readonly_loader_or_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ai_dir = base / "ai"
            ai_dir.mkdir()
            cache = ai_dir / "song-features.json"
            cache.write_text("{truncated json", encoding="utf-8")

            entries, status = load_feature_entries_readonly(cache)
            self.assertEqual((entries, status), ({}, "unreadable"))
            self.assertTrue(cache.is_file())
            self.assertFalse((ai_dir / "song-features.json.bad").exists())

            lib = base / "lib.json"
            lib.write_text(
                json.dumps({"tracks": [{"persistent_id": "1", "name": "S", "artist": "A"}]}),
                encoding="utf-8",
            )
            for extra in (["--disagreements"], []):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli_main(
                        ["data-quality", "--library", str(lib), "--ai-dir", str(ai_dir)]
                        + extra
                    )
                self.assertEqual(rc, 0)
                self.assertIn("left untouched, not quarantined", buf.getvalue())
                self.assertTrue(cache.is_file())
                self.assertFalse((ai_dir / "song-features.json.bad").exists())

    def test_cli_disagreements_outputs_json_and_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ai_dir = base / "ai"
            ai_dir.mkdir()
            cache = ai_dir / "song-features.json"
            cache.write_text(
                json.dumps(
                    {
                        "format": 1,
                        "entries": {
                            "p1": {
                                "sources": {
                                    "reccobeats": {
                                        "energy": 88.0,
                                        "confidence": 0.8,
                                        "fetched_at": "2026-12-25",
                                        "raw": {"tempo": 128.0, "loudness": -6.2},
                                    },
                                    "apple_preview": {
                                        "energy": 35.0,
                                        "confidence": 0.55,
                                        "fetched_at": "2026-12-25",
                                        "raw": {"tempo_bpm": 127.0, "rms_dbfs": -14.8},
                                    },
                                    "deezer": {
                                        "energy": 99.0,  # ignored: panel-only
                                        "confidence": 0.7,
                                        "fetched_at": "2026-12-25",
                                        "raw": {"bpm": 128, "gain": -7.0},
                                    },
                                }
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            lib = base / "lib.json"
            lib.write_text(
                json.dumps(
                    {
                        "tracks": [
                            {
                                "persistent_id": "p1",
                                "name": "Test Cut",
                                "artist": "Tester",
                                "duration_ms": 200000,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            out = base / "disagreements.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(
                    [
                        "data-quality",
                        "--library",
                        str(lib),
                        "--ai-dir",
                        str(ai_dir),
                        "--disagreements",
                        "--out",
                        str(out),
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(payload["disagreement_count"], 1)
            self.assertIsNone(payload["rows"][0]["sources"]["deezer"]["energy"])
            text = buf.getvalue()
            self.assertIn("Tester - Test Cut", text)
            self.assertIn("53.0 pt", text)
            self.assertNotIn("\033[", text)

    def test_run_sh_wires_disagreements_cli_and_menu_14(self):
        run_text = RUN_SH.read_text(encoding="utf-8")
        self.assertIn("data-quality [--disagreements]", run_text)
        self.assertIn("13) Song data quality report", run_text)
        self.assertIn("14) Inspect source disagreements (>25pt)", run_text)
        self.assertIn('bash "$ROOT/run.sh" data-quality --disagreements', run_text)
        self.assertIn(
            'if [ "${2:-}" = "--disagreements" ] || [ "${2:-}" = "disagreements" ]; then',
            run_text,
        )


if __name__ == "__main__":
    unittest.main()
