"""Unit tests for seter_shuffle.hygiene (Duplicate & Metadata Hygiene Advisor)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.hygiene import format_hygiene_report, hygiene_report
from seter_shuffle.tracks import Track, track_from_dict

ROOT = Path(__file__).resolve().parents[1]


def _track(pid: str, **fields: object) -> Track:
    data: dict[str, object] = {
        "persistent_id": pid,
        "name": f"Song {pid}",
        "artist": "Default Artist",
        "genre": "Pop",
        "album": "Default Album",
        "year": 2022,
        "bpm": 120,
        "duration_ms": 200_000,
        "played_count": 1,
    }
    data.update(fields)
    return track_from_dict(data)


class HygieneReportTests(unittest.TestCase):
    def test_exact_vs_variant_clusters_and_metadata_gaps(self):
        tracks = [
            # Exact same-song cluster (within 3s duration tolerance)
            _track("E1", artist="Noor", name="Midnight Sun", duration_ms=200_000),
            _track("E2", artist="noor", name="  Midnight  Sun ", duration_ms=202_000),
            # Variant cluster (edition tags stripped, NOT exact dup)
            _track("V1", artist="The Weeknd", name="Blinding Lights", duration_ms=200_000),
            _track(
                "V2",
                artist="The Weeknd",
                name="Blinding Lights (Remastered 2024)",
                duration_ms=200_000,
            ),
            _track(
                "V3",
                artist="The Weeknd",
                name="Blinding Lights - Live",
                duration_ms=245_000,
            ),
            # Different duration on same title -> variant candidate, not exact dup
            _track("D1", artist="Daft Punk", name="Around the World", duration_ms=240_000),
            _track("D2", artist="Daft Punk", name="Around the World", duration_ms=429_000),
            # Artist casing variants + metadata gaps
            _track(
                "G1",
                artist="Drake",
                name="Track One",
                bpm=None,
                genre="",
                year=None,
                album="",
                duration_ms=None,
                played_count=42,
                enabled=False,
            ),
            _track("G2", artist="drake", name="Track Two", genre="Obscure Noise", bpm=0),
        ]

        report = hygiene_report(tracks, max_examples=5)
        self.assertEqual(report["total"], 9)
        self.assertEqual(report["exact_duplicate_clusters"], 1)
        self.assertEqual(report["exact_duplicate_extra"], 1)
        self.assertEqual(report["exact_duplicates"][0]["count"], 2)

        # Both Blinding Lights and Around the World (diff durations) are variant clusters.
        self.assertEqual(report["variant_clusters"], 2)
        self.assertEqual(report["variant_tracks"], 5)
        self.assertTrue(
            all(v["kind"] == "variant candidates" for v in report["variants"])
        )

        gaps = report["metadata_gaps"]
        self.assertEqual(gaps["missing_bpm"]["count"], 2)
        self.assertEqual(
            gaps["missing_bpm"]["top_played_examples"][0]["persistent_id"], "G1"
        )
        self.assertEqual(gaps["unknown_genre"]["count"], 2)
        self.assertEqual(gaps["unknown_genre"]["blank_count"], 1)
        self.assertEqual(gaps["missing_year"]["count"], 1)
        self.assertEqual(gaps["missing_album"]["count"], 1)
        self.assertEqual(gaps["missing_duration"]["count"], 1)
        self.assertEqual(gaps["unchecked"]["count"], 1)

        # Whitespace anomaly on E2 ("  Midnight  Sun ")
        self.assertGreaterEqual(report["whitespace"]["count"], 1)
        # Artist casing variants: Noor/noor and Drake/drake
        self.assertEqual(report["artist_casing_variants_count"], 2)

        lines = format_hygiene_report(report, use_color=False)
        joined = "\n".join(lines)
        self.assertNotIn("\x1b", joined)
        self.assertIn("Exact same-song duplicates: 1 clusters (1 extra copies).", joined)
        self.assertIn("[variant candidates]", joined)
        self.assertIn("Nothing was changed.", joined)

    def test_cli_outputs_report_and_json_without_mutating_library(self):
        records = [
            {
                "persistent_id": "A1",
                "name": "Echo",
                "artist": "Band",
                "genre": "Rock",
                "played_count": 5,
            },
            {
                "persistent_id": "A2",
                "name": "Echo",
                "artist": "Band",
                "genre": "Rock",
                "played_count": 1,
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "lib.json"
            out = Path(tmp) / "report.json"
            raw = json.dumps(records)
            lib.write_text(raw, encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seter_shuffle.hygiene",
                    "--library",
                    str(lib),
                    "--out",
                    str(out),
                    "--examples",
                    "3",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(lib.read_text(encoding="utf-8"), raw)
            parsed = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(parsed["exact_duplicate_clusters"], 1)
            self.assertIn("Library Hygiene Advisor: 2 tracks inspected", proc.stdout)


if __name__ == "__main__":
    unittest.main()
