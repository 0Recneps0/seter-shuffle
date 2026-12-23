"""Tests for the post-daily iCloud sync bar wiring in run.sh (exp-2026-12-04).

After the daily run applies new playlist orders on the Mac, iCloud
Music Library still has to carry them to the phone and the web, and
opening Music on the phone meanwhile can duplicate songs. run.sh
now ends the daily run with a sync bar (seter_shuffle/sync_progress)
and offers ./run.sh sync-status (menu choice 11) as a one-shot
check. The bar itself is covered by tests/test_sync_progress.py;
these tests pin the run.sh wiring: the command exists and is
read-only, it skips the single-run lock, the daily block calls the
bar after the daily run is done (lock released first, call guarded,
outcome logged), and the menu offers it.

No Mac is involved: the real run.sh runs against a fake install
tree with a stub osascript on PATH that prints canned sync-status
JSON, so no real Music library is ever touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_TEXT = (ROOT / "run.sh").read_text(encoding="utf-8")


def js(**kw):
    base = {
        "icloud_library": True,
        "total": 50,
        "pending": 0,
        "waiting": 0,
        "uploading": 0,
        "unknown": 0,
        "synced": 50,
    }
    base.update(kw)
    return json.dumps(base)


OSASCRIPT_STUB = """#!/bin/bash
cat "$SYNC_STUB_JSON"
"""

OSASCRIPT_FAIL_STUB = """#!/bin/bash
echo "sync-status: could not read cloud status" >&2
exit 1
"""


def _run(script: Path, args: list[str], env: dict[str, str], stdin: str | None = None):
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        env=env,
        input=stdin,
        timeout=60,
    )


class SyncBarWiringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.install = self.base / "install"
        self.install.mkdir()
        (self.install / "bridge").mkdir()
        shutil.copy(ROOT / "run.sh", self.install / "run.sh")
        shutil.copy(ROOT / "check-python.sh", self.install / "check-python.sh")
        shutil.copytree(
            ROOT / "seter_shuffle",
            self.install / "seter_shuffle",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copy(
            ROOT / "bridge" / "sync-status.applescript",
            self.install / "bridge" / "sync-status.applescript",
        )
        self.state = self.base / "state"
        self.state.mkdir()
        self.settings = self.base / "settings"
        self.settings.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.json_file = self.base / "status.json"
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "SETER_STATE_DIR": str(self.state),
            "SETER_AI_DIR": str(self.settings),
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _stub(self, body: str) -> None:
        stub = self.bin / "osascript"
        stub.write_text(body, encoding="utf-8")
        stub.chmod(0o755)

    def _run_sync_status(self, extra_env=None):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return _run(self.install / "run.sh", ["sync-status"], env)

    def run_log(self) -> str:
        log = self.state / "run.log"
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def test_sync_status_synced(self):
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50))
        result = self._run_sync_status({"SYNC_STUB_JSON": str(self.json_file)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("upload queue empty", result.stdout)
        self.assertNotIn("fully synced", result.stdout)
        self.assertIn("sync-status done", self.run_log())

    def test_sync_status_pending_still_exits_zero(self):
        # A report, like daily-status: the line is the answer, and
        # a pending sync is not a failure of the command.
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50, waiting=4))
        result = self._run_sync_status({"SYNC_STUB_JSON": str(self.json_file)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("4 track(s) waiting", result.stdout)

    def test_sync_status_bridge_error_is_a_plain_line(self):
        self._stub(OSASCRIPT_FAIL_STUB)
        result = self._run_sync_status()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("could not read", result.stdout)

    def test_sync_status_skips_the_lock(self):
        # A live lock (owned by this test process) would refuse a
        # locking command with exit 3; sync-status must not care.
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50))
        lock = self.state / "run.lock.d"
        lock.mkdir()
        (lock / "pid").write_text(str(os.getpid()), encoding="utf-8")
        (lock / "started").write_text("9999999999", encoding="utf-8")
        (lock / "what").write_text("another run", encoding="utf-8")
        result = self._run_sync_status({"SYNC_STUB_JSON": str(self.json_file)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("upload queue empty", result.stdout)
        self.assertNotIn("fully synced", result.stdout)
        self.assertTrue(lock.exists())  # the lock was never touched

    def test_menu_choice_11_runs_sync_status(self):
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50))
        env = dict(self.env, SYNC_STUB_JSON=str(self.json_file))
        result = _run(self.install / "run.sh", ["menu"], env, stdin="11\n0\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("11) Check iCloud sync status", result.stdout)
        self.assertIn("upload queue empty", result.stdout)
        self.assertNotIn("fully synced", result.stdout)

    def test_command_is_listed_in_usage(self):
        self.assertIn("sync-status", RUN_TEXT)
        self.assertIn("options-set|sync-status) ;;", RUN_TEXT)

    def test_daily_block_calls_the_bar_after_done(self):
        daily = RUN_TEXT[RUN_TEXT.index('if [ "$CMD" = "daily" ]; then'):]
        done = daily.index('log "daily run done for')
        unlock = daily.index("release_lock", done)
        bar = daily.index("sync_bar || sync_bar_status=$?", unlock)
        logged = daily.index('case "$sync_bar_status" in', bar)
        notified = daily.index('notify "SeTeR Shuffle daily run done', logged)
        # The bar is guarded, never a step (a step failure would
        # stop the run), and every outcome is logged, not fatal.
        self.assertIn('sync_bar_status=0', daily[done:notified])
        self.assertNotIn('step "sync', daily[done:notified])
        self.assertIn('log "sync bar: upload queue empty', daily[done:notified])
        self.assertIn('notify "SeTeR Shuffle: upload queue empty', daily[done:notified])
        self.assertNotIn('safe to use your phone"', daily[done:notified])

    def test_sync_bar_respects_opt_out(self):
        self.assertIn('SETER_NO_SYNC_BAR', RUN_TEXT)
        self.assertIn('sync bar skipped (SETER_NO_SYNC_BAR=1)', RUN_TEXT)


if __name__ == "__main__":
    unittest.main()
