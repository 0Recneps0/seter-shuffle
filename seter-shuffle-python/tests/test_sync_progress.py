"""Tests for the post-daily iCloud sync progress bar (exp-2026-12-04).

After the daily run applies new playlist orders on the Mac, iCloud
Music Library still has to carry them to the phone and the web, and
opening Music on the phone meanwhile can duplicate songs. The daily
run now ends with a progress bar that polls the sync-status bridge
and only then reports the upload queue empty (never fully
synced / safe for the phone: order propagation is unmeasurable).

No test touches Music or osascript: the bridge is a fake runner, the
poll loop takes a scripted query function plus a fake clock/sleep,
and the end-to-end main() tests run the real module against a stub
osascript on PATH. The AppleScript itself cannot run here.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from seter_shuffle.sync_progress import (
    SyncOutcome,
    SyncQueryError,
    SyncStatus,
    format_signal_summary,
    library_db_mtime,
    one_shot_status,
    parse_sync_status,
    prompt_phone_confirmation,
    query_sync_status,
    render_bar,
    render_settle_bar,
    sync_daemon_active,
    wait_for_sync,
)


def st(total=100, waiting=0, uploading=0, unknown=0, icloud=True):
    return SyncStatus(
        total=total,
        waiting=waiting,
        uploading=uploading,
        unknown=unknown,
        synced=total - waiting - uploading - unknown,
        icloud_library=icloud,
    )


def js(**kw):
    base = {
        "icloud_library": True,
        "total": 100,
        "pending": 0,
        "waiting": 0,
        "uploading": 0,
        "unknown": 0,
        "synced": 100,
    }
    base.update(kw)
    return json.dumps(base)


class FakeClock:
    """Deterministic clock: sleep advances time, nothing really waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class ScriptedQuery:
    """Return canned statuses in order, then repeat the last one."""

    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.calls = 0

    def __call__(self) -> SyncStatus:
        self.calls += 1
        item = self.statuses[min(self.calls - 1, len(self.statuses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


class ParseTests(unittest.TestCase):
    def test_valid(self):
        got = parse_sync_status(js(total=3224, waiting=3, uploading=2, unknown=10, synced=3209))
        self.assertEqual(got.total, 3224)
        self.assertEqual(got.pending, 5)
        self.assertEqual(got.synced, 3209)
        self.assertIs(got.icloud_library, True)

    def test_pending_field_is_derived_not_trusted(self):
        # A bridge that reports pending=999 while its parts say 5
        # must not inflate the bar: pending always comes from parts.
        got = parse_sync_status(js(waiting=3, uploading=2, pending=999))
        self.assertEqual(got.pending, 5)

    def test_missing_pending_field(self):
        data = json.loads(js(waiting=1))
        del data["pending"]
        got = parse_sync_status(json.dumps(data))
        self.assertEqual(got.pending, 1)

    def test_icloud_false_and_null(self):
        self.assertIs(parse_sync_status(js(icloud_library=False)).icloud_library, False)
        self.assertIs(parse_sync_status(js(icloud_library=None)).icloud_library, None)

    def test_bad_json(self):
        with self.assertRaises(ValueError):
            parse_sync_status("not json{")

    def test_not_an_object(self):
        with self.assertRaises(ValueError):
            parse_sync_status("[1, 2]")

    def test_negative_and_bool_and_missing(self):
        with self.assertRaises(ValueError):
            parse_sync_status(js(waiting=-1))
        with self.assertRaises(ValueError):
            parse_sync_status(js(waiting=True))
        with self.assertRaises(ValueError):
            parse_sync_status(js(waiting="3"))
        data = json.loads(js())
        del data["total"]
        with self.assertRaises(ValueError):
            parse_sync_status(json.dumps(data))

    def test_parts_exceed_total(self):
        with self.assertRaises(ValueError):
            parse_sync_status(js(total=5, waiting=3, uploading=3))

    def test_icloud_wrong_type(self):
        with self.assertRaises(ValueError):
            parse_sync_status(js(icloud_library="yes"))


class RenderBarTests(unittest.TestCase):
    def test_empty_library(self):
        self.assertIn("empty", render_bar(st(total=0)))

    def test_full_when_nothing_pending(self):
        line = render_bar(st(total=10, waiting=0), width=10)
        self.assertEqual(line, "iCloud sync: [██████████] 10/10 · none waiting to upload")

    def test_half(self):
        line = render_bar(st(total=10, waiting=5), width=10)
        self.assertEqual(line, "iCloud sync: [█████░░░░░] 5/10 · 5 tracks waiting to upload")

    def test_one_pending_singular(self):
        self.assertIn("1 track waiting", render_bar(st(total=10, waiting=1)))

    def test_unknown_named(self):
        line = render_bar(st(total=10, waiting=0, unknown=2))
        self.assertIn("(2 unknown)", line)


class FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bridge = Path(self.tmp.name) / "sync-status.applescript"
        self.bridge.write_text("-- fake bridge\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_ok_and_playlist_arg(self):
        seen = {}

        def run(args, timeout):
            seen["args"] = args
            return FakeProc(0, js(total=50, waiting=2), "")

        got = query_sync_status(runner=run, bridge_path=self.bridge, playlist="SeTeR Flow")
        self.assertEqual((got.total, got.pending), (50, 2))
        self.assertEqual(seen["args"][-1], "SeTeR Flow")
        self.assertEqual(seen["args"][0], "osascript")

    def test_no_playlist_arg(self):
        seen = {}

        def run(args, timeout):
            seen["args"] = args
            return FakeProc(0, js(), "")

        query_sync_status(runner=run, bridge_path=self.bridge)
        self.assertEqual(len(seen["args"]), 2)  # osascript + bridge only

    def test_missing_bridge(self):
        with self.assertRaises(SyncQueryError):
            query_sync_status(bridge_path=Path(self.tmp.name) / "nope.applescript")

    def test_nonzero_exit_uses_stderr_last_line(self):
        def run(args, timeout):
            return FakeProc(1, "", "line one\nsync-status: no playlist named \"X\"")

        with self.assertRaises(SyncQueryError) as cm:
            query_sync_status(runner=run, bridge_path=self.bridge)
        self.assertIn('no playlist named "X"', str(cm.exception))

    def test_empty_stdout(self):
        def run(args, timeout):
            return FakeProc(0, "   ", "")

        with self.assertRaises(SyncQueryError):
            query_sync_status(runner=run, bridge_path=self.bridge)

    def test_bad_json(self):
        def run(args, timeout):
            return FakeProc(0, "hello", "")

        with self.assertRaises(SyncQueryError):
            query_sync_status(runner=run, bridge_path=self.bridge)

    def test_missing_osascript(self):
        def run(args, timeout):
            raise FileNotFoundError("osascript")

        with self.assertRaises(SyncQueryError):
            query_sync_status(runner=run, bridge_path=self.bridge)


def run_wait(statuses, clock=None, tty=True, **kw):
    clock = clock or FakeClock()
    out = io.StringIO()
    query = ScriptedQuery(statuses)
    result = wait_for_sync(
        query, clock_fn=clock, sleep_fn=clock.sleep, out=out, tty=tty, **kw
    )
    return result, out.getvalue(), clock, query


class WaitTests(unittest.TestCase):
    def test_already_synced_waits_the_settle(self):
        result, text, clock, query = run_wait(
            [st(total=100)], poll_seconds=10, timeout_seconds=900, settle_seconds=90
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertIn("upload queue empty", result.message)
        self.assertNotIn("fully synced", result.message)
        self.assertNotIn("safe to use your phone", result.message)
        # Settle waited in poll-sized chunks: 9 sleeps of 10s.
        self.assertEqual(clock.sleeps, [10.0] * 9)
        self.assertEqual(query.calls, 10)
        self.assertIn("giving iCloud a moment", text)

    def test_settle_zero_returns_at_once(self):
        result, _, clock, _ = run_wait(
            [st(total=100)], poll_seconds=10, timeout_seconds=900, settle_seconds=0
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertEqual(clock.sleeps, [])

    def test_shrinking_pending_then_synced(self):
        result, text, _, query = run_wait(
            [st(total=10, waiting=4), st(total=10, waiting=2), st(total=10)],
            poll_seconds=10, timeout_seconds=900, settle_seconds=10,
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertIn("4 tracks waiting", text)
        self.assertIn("2 tracks waiting", text)
        self.assertIn("upload queue empty", result.message)
        self.assertNotIn("fully synced", result.message)
        self.assertNotIn("safe to use your phone", result.message)
        # The bar never declared sync while tracks were waiting:
        # it polled at least once per shrinking step.
        self.assertGreaterEqual(query.calls, 3)

    def test_pending_climbs_again_during_settle(self):
        result, _, _, _ = run_wait(
            [st(total=10, waiting=1), st(total=10), st(total=10, waiting=2), st(total=10)],
            poll_seconds=10, timeout_seconds=900, settle_seconds=30,
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertIn("upload queue empty", result.message)
        self.assertNotIn("fully synced", result.message)
        self.assertNotIn("safe to use your phone", result.message)

    def test_stuck_pending_times_out_partial(self):
        result, _, clock, _ = run_wait(
            [st(total=10, waiting=3)],
            poll_seconds=10, timeout_seconds=25, settle_seconds=90,
        )
        self.assertEqual(result.outcome, SyncOutcome.PARTIAL)
        self.assertIn("still syncing after 25 sec", result.message)
        self.assertIn("3 track(s) still waiting", result.message)
        self.assertIn("./run.sh sync-status", result.message)
        self.assertGreaterEqual(clock.now, 25)

    def test_icloud_off_skips_at_once(self):
        result, _, clock, query = run_wait(
            [st(total=100, unknown=100, icloud=False)],
            poll_seconds=10, timeout_seconds=900, settle_seconds=90,
        )
        self.assertEqual(result.outcome, SyncOutcome.SKIPPED)
        self.assertEqual(query.calls, 1)
        self.assertEqual(clock.sleeps, [])
        self.assertIn("looks off", result.message)

    def test_first_query_error_is_unavailable(self):
        result, _, clock, query = run_wait(
            [SyncQueryError("boom")],
            poll_seconds=10, timeout_seconds=900, settle_seconds=90,
        )
        self.assertEqual(result.outcome, SyncOutcome.UNAVAILABLE)
        self.assertEqual(query.calls, 1)
        self.assertEqual(clock.sleeps, [])

    def test_mid_loop_error_is_partial_with_last_count(self):
        result, _, _, _ = run_wait(
            [st(total=10, waiting=4), SyncQueryError("Music went away")],
            poll_seconds=10, timeout_seconds=900, settle_seconds=90,
        )
        self.assertEqual(result.outcome, SyncOutcome.PARTIAL)
        self.assertIn("4 track(s)", result.message)

    def test_empty_library_synced_at_once(self):
        result, _, clock, query = run_wait(
            [st(total=0, icloud=None)],
            poll_seconds=10, timeout_seconds=900, settle_seconds=90,
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertEqual(query.calls, 1)
        self.assertEqual(clock.sleeps, [])

    def test_non_tty_prints_plain_lines(self):
        _, text, _, _ = run_wait(
            [st(total=10, waiting=2), st(total=10)],
            poll_seconds=10, timeout_seconds=900, settle_seconds=10, tty=False,
        )
        self.assertNotIn("\r", text)
        self.assertIn("2 tracks waiting", text)

    def test_tty_redraws_in_place(self):
        _, text, _, _ = run_wait(
            [st(total=10, waiting=2), st(total=10)],
            poll_seconds=10, timeout_seconds=900, settle_seconds=10, tty=True,
        )
        self.assertIn("\r", text)

    def test_settle_cut_short_by_timeout_is_still_synced(self):
        result, _, _, _ = run_wait(
            [st(total=10)],
            poll_seconds=10, timeout_seconds=25, settle_seconds=90,
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertIn("cut short by the time cap", result.message)

    def test_ctrl_c_is_partial_not_a_crash(self):
        clock = FakeClock()

        def interrupt(_seconds):
            clock.now += _seconds
            raise KeyboardInterrupt

        query = ScriptedQuery([st(total=10, waiting=2)])
        out = io.StringIO()
        result = wait_for_sync(
            query, poll_seconds=10, timeout_seconds=900, settle_seconds=90,
            sleep_fn=interrupt, clock_fn=clock, out=out, tty=False,
        )
        self.assertEqual(result.outcome, SyncOutcome.PARTIAL)
        self.assertIn("stopped", result.message)


class OneShotTests(unittest.TestCase):
    def test_synced(self):
        code, line = one_shot_status(lambda: st(total=50))
        self.assertEqual(code, 0)
        self.assertIn("upload queue empty", line)
        self.assertNotIn("fully synced", line)

    def test_pending(self):
        code, line = one_shot_status(lambda: st(total=50, waiting=3))
        self.assertEqual(code, 1)
        self.assertIn("3 track(s) waiting", line)

    def test_icloud_off(self):
        code, line = one_shot_status(lambda: st(total=50, unknown=50, icloud=False))
        self.assertEqual(code, 2)
        self.assertIn("looks off", line)

    def test_unavailable(self):
        code, line = one_shot_status(lambda: (_ for _ in ()).throw(SyncQueryError("nope")))
        self.assertEqual(code, 3)
        self.assertIn("could not read", line)


OSASCRIPT_STUB = """#!/bin/bash
cat "$SYNC_STUB_JSON"
"""

OSASCRIPT_FAIL_STUB = """#!/bin/bash
echo "sync-status: could not read cloud status" >&2
exit 1
"""


class MainTests(unittest.TestCase):
    """The real module CLI against a stub osascript on PATH."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.bindir = self.base / "bin"
        self.bindir.mkdir()
        self.json_file = self.base / "status.json"
        self.env = dict(os.environ)
        self.env["PATH"] = str(self.bindir) + os.pathsep + self.env.get("PATH", "")

    def tearDown(self):
        self.tmp.cleanup()

    def _stub(self, body):
        stub = self.bindir / "osascript"
        stub.write_text(body)
        stub.chmod(0o755)

    def _run_module(self, args, extra_env=None):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-m", "seter_shuffle.sync_progress", *args],
            capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=60,
        )

    def test_once_synced(self):
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50))
        proc = self._run_module(["--once"], {"SYNC_STUB_JSON": str(self.json_file)})
        self.assertEqual(proc.returncode, 0)
        self.assertIn("upload queue empty", proc.stdout)

    def test_once_pending(self):
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50, waiting=4))
        proc = self._run_module(["--once"], {"SYNC_STUB_JSON": str(self.json_file)})
        self.assertEqual(proc.returncode, 1)
        self.assertIn("4 track(s) waiting", proc.stdout)

    def test_once_bridge_error(self):
        self._stub(OSASCRIPT_FAIL_STUB)
        proc = self._run_module(["--once"])
        self.assertEqual(proc.returncode, 3)
        self.assertIn("could not read", proc.stdout)

    def test_bar_completes_with_tiny_timings(self):
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=50))
        proc = self._run_module(
            ["--poll-seconds", "1", "--timeout-seconds", "60", "--settle-seconds", "0",
             "--no-bar"],
            {"SYNC_STUB_JSON": str(self.json_file)},
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("upload queue empty", proc.stdout)
        self.assertNotIn("safe to use your phone", proc.stdout)

    def test_missing_bridge_file(self):
        self._stub(OSASCRIPT_STUB)
        proc = self._run_module(["--once", "--bridge", str(self.base / "nope.applescript")])
        self.assertEqual(proc.returncode, 3)

    def test_confirm_phone_flag_prompts_on_synced(self):
        self._stub(OSASCRIPT_STUB)
        self.json_file.write_text(js(total=20))
        env = dict(self.env, SYNC_STUB_JSON=str(self.json_file))
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "seter_shuffle.sync_progress",
                "--poll-seconds",
                "1",
                "--timeout-seconds",
                "60",
                "--settle-seconds",
                "0",
                "--no-bar",
                "--confirm-phone",
            ],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            env=env,
            input="\n",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Press Enter after confirming order on phone", proc.stdout)
        self.assertIn("Phone playlist order confirmed by user.", proc.stdout)


class SignalHelpersAndPhase2Tests(unittest.TestCase):
    def test_library_db_mtime_reads_without_modifying(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "Library.musicdb"
            p2 = Path(tmp) / "iTunes Library.itl"
            self.assertIsNone(library_db_mtime([p1, p2]))
            p1.write_bytes(b"db-bytes")
            os.utime(p1, (1000.0, 1000.0))
            p2.write_bytes(b"itl-bytes")
            os.utime(p2, (2000.0, 2000.0))
            self.assertEqual(library_db_mtime([p1, p2]), 2000.0)
            self.assertEqual(p1.read_bytes(), b"db-bytes")

    def test_sync_daemon_active_states(self):
        def active_runner(args, timeout):
            return FakeProc(0 if args[-1] == "amplibraryd" else 1)

        def idle_runner(args, timeout):
            return FakeProc(1)

        def missing_runner(args, timeout):
            raise FileNotFoundError("pgrep")

        self.assertIs(sync_daemon_active(runner=active_runner), True)
        self.assertIs(sync_daemon_active(runner=idle_runner), False)
        self.assertIsNone(sync_daemon_active(runner=missing_runner))

    def test_format_signal_summary_variants(self):
        self.assertEqual(
            format_signal_summary(True, 995.0, 1000.0),
            "amplibraryd active, DB updated 5s ago",
        )
        self.assertEqual(
            format_signal_summary(False, 100.0, 1000.0),
            "daemons idle, DB idle",
        )
        self.assertEqual(
            format_signal_summary(None, None, 1000.0),
            "signals unavailable",
        )

    def test_phase1_eta_and_phase2_settle_bar_with_honesty_invariant(self):
        result, text, _, _ = run_wait(
            [st(total=10, waiting=6), st(total=10, waiting=4), st(total=10)],
            poll_seconds=10,
            timeout_seconds=900,
            settle_seconds=30,
            tty=False,
            db_mtime_fn=lambda: 996.0,
            daemon_active_fn=lambda: True,
            wall_clock_fn=lambda: 1000.0,
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertIn("elapsed 10s · ETA 20s", text)
        self.assertIn("iCloud propagation wait (est.):", text)
        self.assertIn("0s/30s · upload queue empty · amplibraryd active, DB updated 4s ago", text)
        self.assertIn("20s/30s", text)

        lowered = result.message.lower()
        self.assertNotIn("safe on phone", lowered)
        self.assertNotIn("safe to use your phone", lowered)
        self.assertNotIn("order landed on phone", lowered)
        self.assertIn("cannot be verified remotely", lowered)
        self.assertIn("phone", lowered)

    def test_pending_resumes_from_phase2_settle_back_to_phase1(self):
        result, text, _, _ = run_wait(
            [
                st(total=10, waiting=2),
                st(total=10),
                st(total=10, waiting=3),
                st(total=10),
            ],
            poll_seconds=10,
            timeout_seconds=900,
            settle_seconds=20,
            tty=False,
            db_mtime_fn=lambda: None,
            daemon_active_fn=lambda: False,
        )
        self.assertEqual(result.outcome, SyncOutcome.SYNCED)
        self.assertIn("iCloud propagation wait (est.):", text)
        self.assertIn("3 tracks waiting to upload", text)

    def test_render_bar_optional_elapsed_eta_and_settle_bar(self):
        bar = render_bar(
            st(total=10, waiting=5), width=10, elapsed_seconds=12, eta_seconds=12
        )
        self.assertEqual(
            bar,
            "iCloud sync: [█████░░░░░] 5/10 · 5 tracks waiting to upload · elapsed 12s · ETA 12s",
        )
        settle = render_settle_bar(15, 30, "DB idle", width=10)
        self.assertEqual(
            settle,
            "iCloud propagation wait (est.): [█████░░░░░] 15s/30s · upload queue empty · DB idle",
        )

    def test_prompt_phone_confirmation_choices(self):
        self.assertTrue(prompt_phone_confirmation(lambda _p: ""))
        self.assertFalse(prompt_phone_confirmation(lambda _p: "s"))
        self.assertFalse(prompt_phone_confirmation(lambda _p: "skip"))

        def raise_eof(_p):
            raise EOFError

        self.assertFalse(prompt_phone_confirmation(raise_eof))


if __name__ == "__main__":
    unittest.main()
