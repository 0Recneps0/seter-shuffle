"""Tests for exp-2026-11-28.1: `run.sh shuffle-preview` prints the
would-be shuffle order and changes nothing.

Flow and Rediscover both had preview commands; shuffle did not, so
the only way to see what a shuffle looks like was to apply it and
rebuild the playlist. shuffle-preview fills that gap: it runs the
same compute as shuffle (same Fisher-Yates draw, same artist
spacing, same --size cap) and prints the first preview_show songs
plus the full-list spacing summary, but it never probes a mapping,
never takes the run lock, and never applies. The order is a fresh
random draw, so it shows what a shuffle looks like, not the exact
order a later shuffle will apply (the same convention as
flowPreview and rediscover-preview).

No Mac is involved: the CLI tests run the real Python core against
fixture dumps, and the live run.sh tests run the real run.sh
against a fake install tree with a fake `osascript` standing in
for the bridge dump.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "run.sh"
RUN_TEXT = RUN_SH.read_text(encoding="utf-8")
FIXTURE = ROOT / "tests" / "fixtures" / "sample-library.json"

FAKE_OSASCRIPT = """#!/bin/bash
# Fake osascript for run.sh shuffle-preview tests: notify calls
# pass -e (succeed silently); the dump call passes <script>
# <dump-path> [<playlist>] and the fixture dump is copied to the
# dump path. The playlist argument, when given, is recorded.
if [ "$1" = "-e" ]; then exit 0; fi
echo "$3" >> "$FAKE_OSASCRIPT_CALLS"
cp "$FAKE_OSASCRIPT_FIXTURE" "$2"
"""


def _write_dump(path: Path, count: int, duplicate_id: bool = False) -> None:
    """A synthetic dump: distinct artists, one song each."""
    tracks = []
    for i in range(count):
        tracks.append(
            {
                "persistent_id": "P00" if (duplicate_id and i == 1) else f"P{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i}",
                "enabled": True,
                "disliked": False,
            }
        )
    path.write_text(json.dumps({"tracks": tracks}), encoding="utf-8")


class CliShufflePreviewTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "seter_shuffle.cli", *args],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )

    def test_preview_prints_header_nothing_changed_lines_and_summary(self) -> None:
        result = self.run_cli(
            "shuffle-preview", "--library", str(FIXTURE), "--seed", "42",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(
            lines[0], "Shuffle: 8 songs from 8 input tracks. Nothing was changed."
        )
        self.assertEqual(len(lines), 10)  # header + 8 songs + summary
        self.assertTrue(lines[1].startswith("1. "))
        self.assertTrue(lines[8].startswith("8. "))
        self.assertEqual(
            lines[9],
            "Shuffle: 8 songs, 4 artists, 0 same-artist clashes "
            "within spacing 2, 0 same-album clashes within spacing 2, "
            "max 3 by one artist.",
        )

    def test_preview_same_order_as_shuffle_for_same_seed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            shuffle_out = tmp_path / "shuffle.json"
            shuffle_txt = tmp_path / "shuffle.txt"
            preview_out = tmp_path / "preview.json"
            preview_txt = tmp_path / "preview.txt"
            shuffle = self.run_cli(
                "shuffle", "--library", str(FIXTURE), "--seed", "42",
                "--out", str(shuffle_out), "--order-txt", str(shuffle_txt),
            )
            preview = self.run_cli(
                "shuffle-preview", "--library", str(FIXTURE), "--seed", "42",
                "--out", str(preview_out), "--order-txt", str(preview_txt),
            )
            self.assertEqual(shuffle.returncode, 0, shuffle.stderr)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertEqual(
                shuffle_txt.read_text(encoding="utf-8"),
                preview_txt.read_text(encoding="utf-8"),
            )
            shuffle_payload = json.loads(shuffle_out.read_text(encoding="utf-8"))
            preview_payload = json.loads(preview_out.read_text(encoding="utf-8"))
            self.assertEqual(preview_payload["command"], "shuffle-preview")
            self.assertEqual(preview_payload["ids"], shuffle_payload["ids"])

    def test_preview_alias_shufflePreview(self) -> None:
        result = self.run_cli(
            "shufflePreview", "--library", str(FIXTURE), "--seed", "42",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing was changed.", result.stdout.splitlines()[0])

    def test_preview_size_caps_output(self) -> None:
        result = self.run_cli(
            "shuffle-preview", "--library", str(FIXTURE), "--seed", "42",
            "--size", "3",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(
            lines[0], "Shuffle: 3 songs from 8 input tracks. Nothing was changed."
        )
        self.assertEqual(len(lines), 5)  # header + 3 songs + summary
        self.assertIn("3 songs, 3 artists", lines[4])

    def test_preview_truncates_long_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "library.json"
            _write_dump(dump, 30)
            result = self.run_cli(
                "shuffle-preview", "--library", str(dump), "--seed", "7",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.splitlines()
            self.assertEqual(
                lines[0],
                "Shuffle: 30 songs from 30 input tracks. Nothing was changed.",
            )
            self.assertEqual(lines[26], "... and 5 more")
            self.assertIn("30 songs, 30 artists", lines[27])

    def test_preview_duplicate_id_fails_closed_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "library.json"
            _write_dump(dump, 4, duplicate_id=True)
            result = self.run_cli(
                "shuffle-preview", "--library", str(dump), "--seed", "1",
            )
            self.assertNotEqual(result.returncode, 0)
            allowed = self.run_cli(
                "shuffle-preview", "--library", str(dump), "--seed", "1",
                "--allow-duplicates",
            )
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertIn("4 songs from 4 input tracks", allowed.stdout.splitlines()[0])

    def test_preview_writes_order_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "order.json"
            txt_path = Path(tmp) / "order.txt"
            result = self.run_cli(
                "shuffle-preview", "--library", str(FIXTURE), "--seed", "42",
                "--out", str(out_path), "--order-txt", str(txt_path),
                "--playlist", "My Playlist",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["command"], "shuffle-preview")
            self.assertEqual(payload["playlist"], "My Playlist")
            self.assertEqual(payload["count"], 8)
            self.assertEqual(len(txt_path.read_text().splitlines()), 8)


class ShufflePreviewWiringTests(unittest.TestCase):
    def test_preview_in_command_list_and_usage(self) -> None:
        self.assertIn("shuffle|shuffle-preview|rediscover-preview", RUN_TEXT)
        self.assertIn("shuffle-preview [playlist] [size]", RUN_TEXT)

    def test_preview_skips_lock(self) -> None:
        # Read-only commands skip the single-run lock (see
        # test_run_lock.py, which pins the same list).
        # fetch-overviews is read-only for Music too: it only
        # writes song-overviews/*.txt, so it skips the lock as well.
        # sync-status is read-only too: it only counts cloud statuses.
        self.assertIn(
            "audit|data-quality|hygiene|flowPreview|rediscover-preview|shuffle-preview|menu|daily-status|organize|backups|daily|fetch-overviews|fetch-features|fetch-data|flow-presets|snapshots|options-state|options-set|sync-status) ;;",
            RUN_TEXT,
        )

    def test_preview_never_probes_a_mapping(self) -> None:
        # The pre-dump gate probes a build target before any dump;
        # previews never reach it with a target.
        self.assertNotIn("shuffle-preview) ensure_mapping_for", RUN_TEXT)
        gate = RUN_TEXT.split(
            "# Automatic self-probe before any dump"
        )[1].split("case \"$CMD\" in")[1].split("esac")[0]
        self.assertNotIn("shuffle-preview", gate)

    def test_preview_size_parsing_shared_with_shuffle(self) -> None:
        self.assertIn(
            'if [ "$CMD" = "shuffle" ] || [ "$CMD" = "shuffle-preview" ]; then',
            RUN_TEXT,
        )
        # The sized in-place refusal is shuffle-only: a sized
        # preview prints the first N and drops nothing.
        self.assertIn(
            'if [ "$CMD" = "shuffle" ] && [ -n "$SHUFFLE_PLAYLIST" ] '
            '&& [ -n "$SHUFFLE_SIZE" ] && [ "$SHUFFLE_SIZE" != "all" ]; then',
            RUN_TEXT,
        )

    def test_preview_dump_uses_playlist_source(self) -> None:
        self.assertIn(
            'elif { [ "$CMD" = "shuffle" ] || [ "$CMD" = "shuffle-preview" ]; } '
            '&& [ -n "$SHUFFLE_PLAYLIST" ]; then',
            RUN_TEXT,
        )

    def test_preview_dispatch_calls_cli_and_never_applies(self) -> None:
        branch = RUN_TEXT.split("  shuffle-preview)\n")[1].split(
            "  rediscover-preview)"
        )[0]
        self.assertIn("seter_shuffle.cli shuffle-preview", branch)
        self.assertIn('--allow-duplicates --size "$SHUFFLE_SIZE"', branch)
        self.assertIn('log "shuffle-preview done; nothing was applied"', branch)
        self.assertNotIn("apply_order", branch)
        self.assertNotIn("ensure_mapping_for", branch)


class LiveShufflePreviewTests(unittest.TestCase):
    """Run the real run.sh shuffle-preview against a fake install tree."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.bindir = self.base / "bin"
        self.bindir.mkdir()
        self.install = self.base / "install"
        shutil.copytree(
            ROOT, self.install,
            ignore=shutil.ignore_patterns("__pycache__", ".git"),
        )
        self.state = self.base / "state"
        self.state.mkdir()
        self.calls = self.base / "calls.log"
        self.calls.write_text("", encoding="utf-8")
        stub = self.bindir / "osascript"
        stub.write_text(FAKE_OSASCRIPT, encoding="utf-8")
        stub.chmod(0o755)
        self.env = dict(os.environ)
        self.env.update(
            {
                "HOME": str(self.home),
                "SETER_STATE_DIR": str(self.state),
                "FAKE_OSASCRIPT_FIXTURE": str(FIXTURE),
                "FAKE_OSASCRIPT_CALLS": str(self.calls),
                "PATH": str(self.bindir) + os.pathsep + os.environ["PATH"],
            }
        )
        self._sleepers: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for sleeper in self._sleepers:
            sleeper.kill()
            sleeper.wait()
        self.tmp.cleanup()

    def run_preview(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.install / "run.sh"), "shuffle-preview", *args],
            capture_output=True, text=True, env=self.env, timeout=60,
        )

    def test_live_preview_prints_order_and_touches_nothing(self) -> None:
        result = self.run_preview()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Nothing was changed.", result.stdout)
        self.assertIn("Shuffle: 8 songs, 4 artists", result.stdout)
        self.assertIn("shuffle-preview done; nothing was applied", result.stdout)
        # No lock was taken, no mapping was recorded, no backup made.
        self.assertFalse((self.state / "run.lock.d").exists())
        self.assertEqual(list(self.state.glob("sort-mapping-*.txt")), [])
        self.assertEqual(list(self.state.glob("backup-*.txt")), [])
        # The dump ran against the whole library (no playlist arg).
        self.assertEqual(self.calls.read_text(encoding="utf-8").splitlines(), [""])

    def test_live_preview_with_playlist_and_size(self) -> None:
        # Size 100 is the smallest supported size (100/250/500/1000/
        # all); the 8-song fixture fits inside it, so the preview
        # shows all 8. A bogus size is covered by the test below.
        result = self.run_preview("My Playlist", "100")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Shuffle: 8 songs from 8 input tracks. Nothing was changed.",
            result.stdout,
        )
        # The dump was asked for that playlist, not the library.
        self.assertEqual(
            self.calls.read_text(encoding="utf-8").splitlines(), ["My Playlist"]
        )
        self.assertFalse((self.state / "run.lock.d").exists())

    def test_live_preview_runs_while_a_build_holds_the_lock(self) -> None:
        sleeper = subprocess.Popen(["sleep", "60"])
        self._sleepers.append(sleeper)
        lock = self.state / "run.lock.d"
        lock.mkdir()
        (lock / "pid").write_text(str(sleeper.pid), encoding="utf-8")
        (lock / "started").write_text("9999999999", encoding="utf-8")
        (lock / "what").write_text("run.sh shuffle", encoding="utf-8")
        result = self.run_preview()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Nothing was changed.", result.stdout)
        # The lock is still there, owned by the build: the preview
        # neither took it nor removed it.
        self.assertTrue(lock.exists())
        self.assertEqual((lock / "pid").read_text(encoding="utf-8"), str(sleeper.pid))

    def test_live_preview_bad_size_refuses_before_dump(self) -> None:
        result = self.run_preview("My Playlist", "bogus")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
