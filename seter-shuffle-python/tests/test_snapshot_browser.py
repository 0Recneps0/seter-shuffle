"""Unit tests for seter_shuffle.snapshots (Read-only Snapshot History Browser)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.snapshots import (
    diff_snapshots,
    format_snapshot_diff,
    format_snapshot_history,
    interactive_browse,
    load_snapshot_catalog,
    read_snapshot_ids,
    scan_snapshots,
)

ROOT = Path(__file__).resolve().parents[1]


def _backup_name(playlist: str, suffix: str = "") -> str:
    safe = playlist.replace(" ", "_").replace("/", "_")
    digest = hashlib.sha256(playlist.encode("utf-8")).hexdigest()[:12]
    return f"backup-{safe}-{digest}.txt{suffix}"


class SnapshotBrowserTests(unittest.TestCase):
    def test_scan_snapshots_and_diff_with_catalog_strictly_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            state_dir = base / "state"
            backup_dir = base / "backups"
            state_dir.mkdir()
            backup_dir.mkdir()

            main_p = state_dir / _backup_name("SeTeR Flow")
            prev_p = state_dir / _backup_name("SeTeR Flow", ".prev")
            pre_undo_p = state_dir / _backup_name("SeTeR Flow", ".pre-undo")
            fix_p = state_dir / _backup_name("SeTeR Flow", ".fix-snapshot")
            run_p = state_dir / _backup_name(
                "SeTeR Flow", ".run-20261220-081500-123.txt"
            )
            manifest_p = backup_dir / "library-manifest-2026-12-20.tsv"

            prev_p.write_text("ID1\nID2\nID3\n", encoding="utf-8")
            main_p.write_text("ID2\nID3\nID4\n", encoding="utf-8")
            pre_undo_p.write_text("ID1\nID2\n", encoding="utf-8")
            fix_p.write_text("ID1\n", encoding="utf-8")
            run_p.write_text("ID1\nID3\n", encoding="utf-8")
            manifest_p.write_text(
                "persistent_id\tartist\talbum\ttitle\n"
                "ID1\tArtist A\tAlb\tSong One\n"
                "ID2\tArtist B\tAlb\tSong Two\n"
                "ID3\tArtist C\tAlb\tSong Three\n"
                "ID4\tArtist D\tAlb\tSong Four\n",
                encoding="utf-8",
            )

            for idx, p in enumerate((fix_p, prev_p, pre_undo_p, run_p, main_p, manifest_p)):
                ts = 1790000000 + idx * 100
                os.utime(p, (ts, ts))

            before_mtimes = {p.name: p.stat().st_mtime_ns for p in state_dir.iterdir()}
            snaps = scan_snapshots(state_dir, backup_dir)
            self.assertEqual(len(snaps), 6)
            self.assertEqual(snaps[0].kind, "manifest")
            self.assertEqual(snaps[0].track_count, 4)
            self.assertEqual(snaps[1].kind, "main")
            self.assertEqual({s.kind for s in snaps}, {
                "main", "previous", "pre-undo", "pre-restore", "run", "manifest"
            })

            catalog = load_snapshot_catalog(backup_dir=backup_dir)
            diff = diff_snapshots(
                read_snapshot_ids(prev_p),
                read_snapshot_ids(main_p),
                catalog=catalog,
            )
            self.assertEqual(diff["added_ids"], ["ID4"])
            self.assertEqual(diff["removed_ids"], ["ID1"])
            self.assertEqual(diff["unchanged_count"], 2)
            self.assertEqual(diff["added_labels"], ["Artist D - Song Four"])
            self.assertEqual(diff["removed_labels"], ["Artist A - Song One"])

            hist_lines = format_snapshot_history(snaps, use_color=False)
            self.assertIn("6 total, newest first", hist_lines[0])
            diff_lines = format_snapshot_diff(diff, "prev", "main", use_color=False)
            joined = "\n".join(diff_lines)
            self.assertIn("+1 added, -1 removed, 2 unchanged", joined)
            self.assertIn("Artist D - Song Four [ID4]", joined)
            self.assertIn("Artist A - Song One [ID1]", joined)

            # Strictly read-only: no mtime changes, no extra files
            self.assertEqual(
                {p.name: p.stat().st_mtime_ns for p in state_dir.iterdir()},
                before_mtimes,
            )

    def test_interactive_browse_diffs_selected_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            p1 = state_dir / _backup_name("Mix", ".prev")
            p2 = state_dir / _backup_name("Mix")
            p1.write_text("A\nB\n", encoding="utf-8")
            p2.write_text("B\nC\n", encoding="utf-8")
            os.utime(p1, (1790000100, 1790000100))
            os.utime(p2, (1790000200, 1790000200))

            outputs: list[str] = []
            inputs = iter(["1", "0"])
            rc = interactive_browse(
                state_dir,
                use_color=False,
                input_fn=lambda _prompt: next(inputs),
                out_fn=outputs.append,
            )
            self.assertEqual(rc, 0)
            joined = "\n".join(outputs)
            self.assertIn("+1 added, -1 removed, 1 unchanged", joined)

    def test_cli_list_and_diff_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            state_dir = base / "state"
            state_dir.mkdir()
            old_p = state_dir / _backup_name("Chill", ".prev")
            new_p = state_dir / _backup_name("Chill")
            old_p.write_text("A\nB\n", encoding="utf-8")
            new_p.write_text("B\nC\n", encoding="utf-8")
            lib = base / "lib.json"
            lib.write_text(
                json.dumps(
                    [
                        {"persistent_id": "A", "name": "One", "artist": "Art"},
                        {"persistent_id": "B", "name": "Two", "artist": "Art"},
                        {"persistent_id": "C", "name": "Three", "artist": "Art"},
                    ]
                ),
                encoding="utf-8",
            )
            proc_list = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seter_shuffle.snapshots",
                    "--state-dir",
                    str(state_dir),
                    "list",
                    "--json",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_list.returncode, 0, proc_list.stderr)
            self.assertEqual(len(json.loads(proc_list.stdout)), 2)

            proc_diff = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seter_shuffle.snapshots",
                    "--library",
                    str(lib),
                    "diff",
                    str(old_p),
                    str(new_p),
                    "--json",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_diff.returncode, 0, proc_diff.stderr)
            diff = json.loads(proc_diff.stdout)
            self.assertEqual(diff["added_labels"], ["Art - Three"])
            self.assertEqual(diff["removed_labels"], ["Art - One"])


if __name__ == "__main__":
    unittest.main()
