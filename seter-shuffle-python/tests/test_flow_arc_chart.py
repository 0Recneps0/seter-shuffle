"""Flow arc chart (2026-12-06 experimental).

flowPreview prints only the first preview_show songs plus a one-line
arc summary, so the shape of the whole order was still numbers only.
The chart draws it: one marker per position bucket, top row highest
energy, printed under the summary line in both `flow` and
`flowPreview`. Print-only: it describes an order already computed,
changes no order, no file, and no playlist.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.flow import flow_arc_chart, prepare_flow
from seter_shuffle.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


class FlowArcChartTests(unittest.TestCase):
    def test_empty_returns_none(self):
        self.assertIsNone(flow_arc_chart([]))

    def test_single_song_is_one_marker_on_middle_row(self):
        self.assertEqual(flow_arc_chart([50], width=5, height=3), ["", "█", ""])

    def test_rise_and_fall(self):
        self.assertEqual(
            flow_arc_chart([40, 60, 90, 70, 40], width=5, height=4),
            ["  █", "   █", " █", "█   █"],
        )

    def test_flat_list_is_one_horizontal_line(self):
        self.assertEqual(
            flow_arc_chart([50, 50, 50], width=3, height=3), ["", "███", ""]
        )

    def test_bucket_keeps_the_peak_visible(self):
        # 8 songs in 4 columns: the 90 shares a column with a 10 and
        # must still show, on the top row.
        self.assertEqual(
            flow_arc_chart([10, 90, 10, 10, 10, 10, 10, 10], width=4, height=2),
            ["█", " ███"],
        )

    def test_bucket_peak_buried_mid_list(self):
        # 6 songs in 2 columns: the 90 shares its column with two
        # 30s and must still own the top row.
        self.assertEqual(
            flow_arc_chart([30, 90, 30, 30, 30, 30], width=2, height=2),
            ["█", " █"],
        )

    def test_dimensions_follow_width_and_height(self):
        rows = flow_arc_chart([20, 40, 60, 80, 100, 80, 60, 40, 20], width=9, height=6)
        self.assertEqual(len(rows), 6)
        for row in rows:
            self.assertLessEqual(len(row), 9)
        self.assertEqual(sum(row.count("█") for row in rows), 9)

    def test_every_song_lands_in_exactly_one_row(self):
        # No song is dropped and none is drawn twice.
        energies = [45, 60, 90, 70, 40, 55, 80, 35]
        rows = flow_arc_chart(energies, width=8, height=8)
        self.assertEqual(sum(row.count("█") for row in rows), len(energies))

    def test_cli_flow_preview_prints_chart_after_summary(self):
        records = []
        bpms = [70, 90, 110, 130, 150, 170]
        for i in range(30):
            records.append({
                "persistent_id": f"T{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i}",
                "genre": "Pop",
                "bpm": bpms[i % len(bpms)],
                "played_count": 0,
                "rating": 0,
            })
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "lib.json"
            lib.write_text(json.dumps(records), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "seter_shuffle.cli", "flowPreview",
                 "--library", str(lib),
                 "--out", str(Path(tmp) / "order.json"),
                 "--order-txt", str(Path(tmp) / "order.txt")],
                capture_output=True, text=True, cwd=ROOT,
                env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)},
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        summary_idx = next(
            i for i, line in enumerate(lines) if line.startswith("Flow arc:")
        )
        chart = lines[summary_idx + 1:summary_idx + 9]
        self.assertTrue(chart, "no chart lines after the summary")
        self.assertTrue(any("█" in line for line in chart))
        self.assertTrue(all(len(line) <= 40 for line in chart))

    def test_prepare_flow_chart_matches_its_energies(self):
        # The chart is drawn from the same energies prepare_flow
        # returns, so a chart row count can never disagree with the
        # order length.
        tracks = []
        for i, bpm in enumerate([70, 90, 110, 130, 150, 170] * 5):
            tracks.append({
                "persistent_id": f"T{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i}",
                "genre": "Pop",
                "bpm": bpm,
                "played_count": 0,
                "rating": 0,
            })
        from seter_shuffle.tracks import Track, track_from_dict

        ordered, energies, _eligible = prepare_flow(
            [track_from_dict(r) for r in tracks],
            Settings(),
            random.Random(7),
        )
        rows = flow_arc_chart(energies)
        self.assertIsNotNone(rows)
        assert rows is not None
        self.assertEqual(len(rows), 8)
        self.assertEqual(
            sum(row.count("█") for row in rows), min(len(ordered), 40)
        )


if __name__ == "__main__":
    unittest.main()
