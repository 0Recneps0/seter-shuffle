"""Flow repeat-artist / repeat-album cost (2026-12-18 experimental).

Spacing only keeps repeats apart: a dominant artist whose songs fit
the arc could still fill a 50-song Flow set a few slots apart (17 of
50 measured, the spacing limit), and one soundtrack album could do
the same through different artists. The walk now charges escalating
extra for a fourth and later pick by the same artist or from the
same album (+5, +10, ...; three free picks matches the Rediscover
per-artist cap's default). Soft, not a cap: a one-artist pool still
fills, and blank keys never count. The preview prints a variety
line so the balance is visible.
"""

from __future__ import annotations

import collections
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.flow import _repeat_cost, flow_order, flow_variety_summary
from seter_shuffle.tracks import Track

ROOT = Path(__file__).resolve().parents[1]


def dominant_pool(seed: int):
    """100 arc-fitting songs by one artist, 300 by distinct artists."""
    rng = random.Random(seed)
    energies = [35 + (i * 60 // 99) for i in range(100)]
    energies += [rng.randint(35, 95) for _ in range(300)]
    keys = ["dominant"] * 100 + [f"artist{i}" for i in range(300)]
    return energies, keys


class FlowRepeatCostTests(unittest.TestCase):
    def test_repeat_cost_escalates_after_three_free_picks(self):
        self.assertEqual([_repeat_cost(n) for n in range(7)],
                         [0, 0, 0, 5, 10, 15, 20])

    def test_dominant_artist_no_longer_fills_the_set(self):
        # Before this build the dominant artist took 17 of 50 on
        # every seed (the spacing limit); the repeat cost holds it
        # to the three free picks while the set still fills.
        for seed in range(10):
            energies, keys = dominant_pool(seed)
            order = flow_order(energies, [1] * 400, [2020] * 400,
                               keys, 50, 2)
            self.assertEqual(len(order), 50)
            counts = collections.Counter(keys[i] for i in order)
            self.assertLessEqual(counts["dominant"], 3, f"seed {seed}")
            self.assertGreaterEqual(len(counts), 45, f"seed {seed}")

    def test_soundtrack_album_no_longer_fills_the_set(self):
        # Same pool, but the dominant songs name different artists
        # and share one album: the album repeat cost must catch
        # what the artist cost cannot see.
        for seed in range(10):
            energies, _keys = dominant_pool(seed)
            keys = [f"s{i}" for i in range(100)]
            keys += [f"artist{i}" for i in range(300)]
            albums = ["soundtrack"] * 100
            albums += [f"album{i}" for i in range(300)]
            order = flow_order(energies, [1] * 400, [2020] * 400,
                               keys, 50, 2, album_keys=albums)
            self.assertEqual(len(order), 50)
            soundtrack = sum(1 for i in order if albums[i] == "soundtrack")
            self.assertLessEqual(soundtrack, 3, f"seed {seed}")

    def test_soft_cost_not_a_cap_one_artist_pool_still_fills(self):
        energies = [35 + (i * 60 // 59) for i in range(60)]
        order = flow_order(energies, [1] * 60, [2020] * 60,
                           ["only"] * 60, 50, 2,
                           album_keys=["one album"] * 60)
        self.assertEqual(len(order), 50)
        self.assertEqual(len(set(order)), 50)

    def test_blank_keys_never_count(self):
        energies = [35 + (i * 60 // 59) for i in range(60)]
        order = flow_order(energies, [1] * 60, [2020] * 60,
                           [""] * 60, 50, 2, album_keys=[""] * 60)
        self.assertEqual(len(order), 50)
        tracks = [Track(persistent_id=f"T{i}", name=f"S{i}", artist="")
                  for i in range(5)]
        self.assertIsNone(flow_variety_summary(tracks))
        self.assertIsNone(flow_variety_summary([]))

    def test_variety_summary_counts_with_walk_keys(self):
        tracks = [
            Track(persistent_id="1", name="A", artist="Kendrick",
                  album="DAMN."),
            Track(persistent_id="2", name="B", artist="kendrick",
                  album="damn."),
            Track(persistent_id="3", name="C", artist="Tyler",
                  album="IGOR"),
            Track(persistent_id="4", name="D", artist="", album=""),
        ]
        self.assertEqual(
            flow_variety_summary(tracks),
            "Flow variety: 2 artists, max 2 by one artist, "
            "max 2 from one album.",
        )
        # Split collabs count the primary artist, like the walk.
        collab = [
            Track(persistent_id="1", name="A", artist="A & B"),
            Track(persistent_id="2", name="B", artist="A"),
        ]
        self.assertEqual(
            flow_variety_summary(collab, split_collabs=True),
            "Flow variety: 1 artist, max 2 by one artist.",
        )

    def test_cli_flow_preview_prints_variety_line(self):
        records = []
        bpms = [70, 90, 110, 130, 150, 170]
        for i in range(30):
            records.append({
                "persistent_id": f"T{i:02d}",
                "name": f"Song {i}",
                "artist": "Same Artist" if i < 15 else f"Artist {i}",
                "album": "Same Album" if i < 15 else f"Album {i}",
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
        variety = [l for l in lines if l.startswith("Flow variety:")]
        self.assertEqual(len(variety), 1)
        # 30-song set from 30 tracks: every song is in, so the max
        # counts are the library's own.
        self.assertIn("max 15 by one artist", variety[0])
        self.assertIn("max 15 from one album", variety[0])


if __name__ == "__main__":
    unittest.main()
