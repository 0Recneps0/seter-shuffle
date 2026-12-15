"""Flow rough-transition report (2026-12-14 experimental).

The arc summary and chart show the whole shape but never name where
the order lurches. The report lists neighbouring pairs whose energies
differ by more than 15 (the jump the polish pass already charges
for), worst first, with positions and both songs, under the arc
chart in both `flow` and `flowPreview`. A smooth order says so with
its biggest step. Print-only: no order, file, or playlist changes.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.flow import flow_transition_report
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]


def tracks(*names: str) -> list[Track]:
    return [
        Track(persistent_id=f"T{i}", name=name, artist=f"Artist {i}")
        for i, name in enumerate(names)
    ]


class FlowTransitionReportTests(unittest.TestCase):
    def test_no_pair_to_judge_returns_none(self):
        self.assertIsNone(flow_transition_report([], []))
        self.assertIsNone(flow_transition_report(tracks("One"), [50]))
        # Energies that do not line up with the tracks are not guessed at.
        self.assertIsNone(flow_transition_report(tracks("A", "B"), [50]))

    def test_smooth_order_says_so_with_biggest_step(self):
        lines = flow_transition_report(
            tracks("A", "B", "C", "D"), [40, 55, 48, 60]
        )
        self.assertEqual(
            lines,
            ["Flow transitions: no rough jumps "
             "(biggest step 15 energy, rough is over 15)."],
        )

    def test_rough_jumps_worst_first_with_positions_and_songs(self):
        lines = flow_transition_report(
            tracks("Low", "High", "Mid", "Floor"), [30, 80, 60, 25]
        )
        self.assertEqual(
            lines,
            [
                "Flow transitions: 3 rough jumps (over 15 energy), "
                "worst first:",
                "  #1 Artist 0 - Low (energy 30) -> #2 Artist 1 - "
                "High (energy 80), jump 50",
                "  #3 Artist 2 - Mid (energy 60) -> #4 Artist 3 - "
                "Floor (energy 25), jump 35",
                "  #2 Artist 1 - High (energy 80) -> #3 Artist 2 - "
                "Mid (energy 60), jump 20",
            ],
        )

    def test_exactly_at_threshold_is_not_rough(self):
        # 15 is a normal arc step; only past it counts, matching the
        # polish pass. The 20 here is the one rough jump.
        lines = flow_transition_report(
            tracks("A", "B", "C"), [40, 55, 35]
        )
        assert lines is not None
        self.assertTrue(lines[0].startswith("Flow transitions: 1 rough jump "))
        self.assertIn("jump 20", lines[1])

    def test_report_caps_at_limit_and_counts_the_rest(self):
        energies = [10, 90] * 5  # 9 rough jumps of 80
        lines = flow_transition_report(
            tracks(*[f"S{i}" for i in range(10)]), energies
        )
        assert lines is not None
        self.assertEqual(len(lines), 1 + 5 + 1)
        self.assertEqual(lines[-1], "  ... and 4 more rough jumps")
        # Equal jumps keep playlist order.
        self.assertIn("#1 ", lines[1])
        self.assertIn("#5 ", lines[5])

    def test_cli_flow_preview_prints_report_after_chart(self):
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
        report = [l for l in lines if l.startswith("Flow transitions:")]
        self.assertEqual(len(report), 1)
        chart_idx = next(i for i, l in enumerate(lines) if "█" in l)
        self.assertGreater(lines.index(report[0]), chart_idx)


if __name__ == "__main__":
    unittest.main()
