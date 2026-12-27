"""Tests for setup-python.sh .app launcher hardening and state_reports.py."""

from __future__ import annotations

import hashlib
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from seter_shuffle import state_reports

ROOT = Path(__file__).resolve().parents[1]


def _write_plist(
    agents_dir: Path,
    *,
    launcher: str = "/bin/bash",
    script: str = "/tmp/install/daily.sh",
    playlist: str = "My New Sandwich Recipe",
    hour: int = 8,
    minute: int = 0,
) -> Path:
    plist_path = agents_dir / "com.seter.python.daily.plist"
    payload = {
        "Label": "com.seter.python.daily",
        "ProgramArguments": [launcher, script, playlist],
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
    }
    with plist_path.open("wb") as handle:
        plistlib.dump(payload, handle)
    return plist_path


def _write_mapping(
    state_dir: Path,
    target: str,
    *,
    mapping: str = "reversed",
    sort_label: str = "self-probe: target's own sort",
    ts: int = 1795000000,
    recorded_target: str | None = None,
) -> Path:
    path = state_reports.mapping_file_for(state_dir, target)
    t_val = target if recorded_target is None else recorded_target
    path.write_text(
        f"MAPPING: {mapping}\n"
        f"THROWAWAY: {target}\n"
        f"TARGET: {t_val}\n"
        f"SORT: {sort_label}\n"
        f"TIMESTAMP: {ts}\n",
        encoding="utf-8",
    )
    return path


class SetupLauncherHardeningTests(unittest.TestCase):
    def test_setup_python_hardening_guards_and_mode(self) -> None:
        setup_path = ROOT / "setup-python.sh"
        text = setup_path.read_text(encoding="utf-8")
        self.assertNotIn("[@]", text)
        self.assertEqual(setup_path.stat().st_mode & 0o777, 0o644)

        # CLT check before clang, strict codesign check on cached .app,
        # cleanup on codesign failure, and bundle-ID guard in uninstall.
        self.assertIn("xcode-select -p >/dev/null 2>&1", text)
        self.assertLess(
            text.index("xcode-select -p >/dev/null 2>&1"),
            text.index("/usr/bin/clang"),
        )
        self.assertIn(
            '/usr/bin/codesign --verify --strict "$DAILY_APP_PATH" >/dev/null 2>&1',
            text,
        )
        self.assertIn('rm -rf "$DAILY_APP_PATH"', text)
        self.assertIn("CFBundleIdentifier", text)

    def test_uninstall_only_removes_matching_bundle_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            install = base / "install"
            agents = base / "agents"
            state = base / "state"
            app_dir = base / "Applications"
            app_path = app_dir / "SeTeR Shuffle Daily.app"
            (app_path / "Contents" / "MacOS").mkdir(parents=True)
            info_plist = app_path / "Contents" / "Info.plist"

            # Setup fake install first.
            env = dict(os.environ)
            env.update(
                HOME=str(base),
                SETER_TEST_MODE="1",
                SETER_PYTHON_INSTALL_DIR=str(install),
                SETER_LAUNCHAGENTS_DIR=str(agents),
                SETER_STATE_DIR=str(state),
                SETER_DAILY_APP_DIR=str(app_dir),
            )
            setup_res = subprocess.run(
                ["bash", str(ROOT / "setup-python.sh"), "--no-daily"],
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
            )
            self.assertEqual(setup_res.returncode, 0, setup_res.stderr)

            # Case 1: unrelated bundle identifier must NOT be deleted.
            with info_plist.open("wb") as handle:
                plistlib.dump({"CFBundleIdentifier": "com.example.other"}, handle)
            un_res = subprocess.run(
                ["bash", str(ROOT / "setup-python.sh"), "--uninstall"],
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
            )
            self.assertEqual(un_res.returncode, 0, un_res.stderr)
            self.assertTrue(app_path.exists())

            # Re-install and test Case 2: matching bundle ID IS deleted.
            subprocess.run(
                ["bash", str(ROOT / "setup-python.sh"), "--no-daily"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
            )
            with info_plist.open("wb") as handle:
                plistlib.dump(
                    {"CFBundleIdentifier": "com.seter.python.daily.launcher"}, handle
                )
            un_res2 = subprocess.run(
                ["bash", str(ROOT / "setup-python.sh"), "--uninstall"],
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
            )
            self.assertEqual(un_res2.returncode, 0, un_res2.stderr)
            self.assertFalse(app_path.exists())


class BackupsReportTests(unittest.TestCase):
    def test_backups_report_per_playlist_and_global(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            state.mkdir()

            main = state_reports.backup_path_for(state, "SeTeR Flow")
            main.write_text("a\nb\nc\n", encoding="utf-8")
            os.utime(main, (1795000000, 1795000000))

            for i in range(11):
                snap = state / f"{main.name}.run-20261126-{i:02d}0000-111.txt"
                snap.write_text("a\n", encoding="utf-8")
                os.utime(snap, (1794000000 + i * 100, 1794000000 + i * 100))

            lines = state_reports.backups_report(state, "SeTeR Flow")
            out = "\n".join(lines)
            self.assertIn("backups for SeTeR Flow:", out)
            self.assertIn("  main: 3 songs, ", out)
            self.assertIn("  previous: none", out)
            self.assertEqual(out.count("  run snapshot: 1 song, "), 10)
            self.assertIn("  ... and 1 older run snapshots", out)

            all_out = "\n".join(state_reports.backups_report(state))
            self.assertIn(f"backups in {state}:", all_out)
            self.assertIn("  backup-SeTeR_Flow-", all_out)


class DailyStatusReportTests(unittest.TestCase):
    def test_daily_status_alerts_launcher_and_missed_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            install = base / "install"
            agents = base / "agents"
            state = base / "state"
            ai_dir = base / "ai"
            bin_dir = base / "bin"
            for d in (install, agents, state, ai_dir, bin_dir):
                d.mkdir()

            # Stub launchctl saying job is unloaded.
            fake_launchctl = bin_dir / "launchctl"
            fake_launchctl.write_text("#!/bin/sh\necho 'PID\tStatus\tLabel'\n", encoding="utf-8")
            fake_launchctl.chmod(0o755)

            _write_plist(
                agents,
                launcher="/bin/bash",
                script=str(install / "daily.sh"),
                playlist="My New Sandwich Recipe",
                hour=8,
                minute=0,
            )
            # Log has Operation not permitted WITHOUT a "daily run starting" line.
            (state / "daily.log").write_text(
                "/bin/bash: /Users/me/Documents/SeTeRShufflePython/daily.sh: Operation not permitted\n",
                encoding="utf-8",
            )

            now_dt = datetime(2026, 12, 27, 8, 20, 0)
            env = {
                "HOME": str(base),
                "SETER_LAUNCHCTL_BIN": str(fake_launchctl),
                "SETER_STATUS_NOW": now_dt.isoformat(),
            }
            lines = state_reports.daily_status_report(
                state,
                ai_dir,
                install_root=install,
                launchagents_dir=agents,
                env=env,
            )
            text = "\n".join(lines)
            self.assertIn("daily launcher: /bin/bash", text)
            self.assertIn("WARNING: daily plist uses /bin/bash directly", text)
            self.assertIn("daily job loaded: no", text)
            self.assertIn(
                "ALERT: daily run blocked by macOS permissions (Operation not permitted)",
                text,
            )
            self.assertIn(
                "ALERT: last scheduled daily run (2026-12-27 08:00) was missed (daily job loaded: no)",
                text,
            )

            # CLI always exits 0 even when ALERT lines are emitted.
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seter_shuffle.state_reports",
                    "daily-status",
                    "--state-dir",
                    str(state),
                    "--ai-dir",
                    str(ai_dir),
                    "--root",
                    str(install),
                    "--launchagents-dir",
                    str(agents),
                ],
                capture_output=True,
                text=True,
                cwd=ROOT,
                env={**os.environ, **env},
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("ALERT:", proc.stdout)

    def test_daily_status_with_app_launcher_and_timely_run_has_no_alerts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            install = base / "install"
            agents = base / "agents"
            state = base / "state"
            ai_dir = base / "ai"
            bin_dir = base / "bin"
            for d in (install, agents, state, ai_dir, bin_dir):
                d.mkdir()

            fake_launchctl = bin_dir / "launchctl"
            fake_launchctl.write_text(
                "#!/bin/sh\necho '123\t0\tcom.seter.python.daily'\n",
                encoding="utf-8",
            )
            fake_launchctl.chmod(0o755)

            app_bin = str(base / "Applications" / "SeTeR Shuffle Daily.app" / "Contents" / "MacOS" / "SeTeRShuffleDaily")
            _write_plist(
                agents,
                launcher=app_bin,
                script=str(install / "daily.sh"),
                playlist="My New Sandwich Recipe",
                hour=8,
                minute=0,
            )
            (state / "daily.log").write_text(
                "2026-12-27 08:00:01 daily run starting for playlist 'My New Sandwich Recipe'\n"
                "2026-12-27 08:03:00 daily run done for 'My New Sandwich Recipe'\n",
                encoding="utf-8",
            )
            lines = state_reports.daily_status_report(
                state,
                ai_dir,
                install_root=install,
                launchagents_dir=agents,
                env={"HOME": str(base), "SETER_LAUNCHCTL_BIN": str(fake_launchctl)},
                now=datetime(2026, 12, 27, 9, 0, 0),
            )
            text = "\n".join(lines)
            self.assertIn(f"daily launcher: {app_bin}", text)
            self.assertIn("daily job loaded: yes", text)
            self.assertIn("last daily outcome: done", text)
            self.assertNotIn("WARNING:", text)
            self.assertNotIn("ALERT:", text)


class SelfprobeStatusTests(unittest.TestCase):
    def test_green_yellow_red_and_untimestamped_exact_reverse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            state = base / "state"
            ai_dir = base / "ai"
            agents = base / "agents"
            for d in (state, ai_dir, agents):
                d.mkdir()

            _write_plist(agents, playlist="My New Sandwich Recipe")
            now_dt = datetime(2026, 12, 27, 12, 0, 0)
            now_ts = int(now_dt.timestamp())

            # Daily playlist: 6h old -> 42h left -> GREEN
            _write_mapping(
                state,
                "My New Sandwich Recipe",
                mapping="reversed",
                ts=now_ts - 6 * 3600,
            )
            # SeTeR Rediscover: 42h old -> 6h left -> YELLOW
            _write_mapping(
                state,
                "SeTeR Rediscover",
                mapping="forward",
                ts=now_ts - 42 * 3600,
            )
            # SeTeR Flow: fresh mapping at -2h, BUT an untimestamped
            # EXACT REVERSE line inside a later STEP block at -1h -> RED
            _write_mapping(
                state,
                "SeTeR Flow",
                mapping="forward",
                ts=now_ts - 2 * 3600,
            )
            step_ts_str = datetime.fromtimestamp(now_ts - 3600).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            (state / "run.log").write_text(
                f"{step_ts_str} STEP: apply order to SeTeR Flow\n"
                'apply-order: verification failed for "SeTeR Flow" (the playlist landed in the EXACT REVERSE of the desired order under mapping forward)\n'
                f"{step_ts_str} GATE FAILED: apply order to SeTeR Flow\n",
                encoding="utf-8",
            )
            # Extra target discovered via backup file: no mapping -> RED (missing)
            custom_name = "Workout Mix"
            digest = hashlib.sha256(custom_name.encode("utf-8")).hexdigest()[:12]
            (state / f"backup-Workout_Mix-{digest}.txt").write_text(
                "ID1\n", encoding="utf-8"
            )
            # Corrupt song-features.json must never be renamed/quarantined
            corrupt = ai_dir / "song-features.json"
            corrupt.write_text("{corrupt json", encoding="utf-8")

            statuses = state_reports.selfprobe_statuses(
                state,
                ai_dir,
                launchagents_dir=agents,
                now=now_ts,
                env={"HOME": str(base)},
            )
            by_target = {row["target"]: row for row in statuses}
            self.assertEqual(by_target["My New Sandwich Recipe"]["status"], "green")
            self.assertEqual(by_target["SeTeR Rediscover"]["status"], "yellow")
            self.assertEqual(by_target["SeTeR Flow"]["status"], "red")
            self.assertEqual(
                by_target["SeTeR Flow"]["reason"], "exact-reverse mismatch in log"
            )
            self.assertEqual(by_target["Workout Mix"]["status"], "red")
            self.assertEqual(by_target["Workout Mix"]["reason"], "missing")

            formatted = "\n".join(
                state_reports.format_selfprobe_statuses(statuses, use_color=False)
            )
            self.assertIn("[GREEN] My New Sandwich Recipe:", formatted)
            self.assertIn("[YELLOW] SeTeR Rediscover:", formatted)
            self.assertIn("[RED] SeTeR Flow:", formatted)
            self.assertIn("exact-reverse mismatch in log", formatted)
            self.assertIn("[RED] Workout Mix: missing", formatted)

            # Strictly read-only check: corrupt cache was untouched, no .bad created
            self.assertTrue(corrupt.exists())
            self.assertEqual(list(ai_dir.glob("*.bad*")), [])

            # If a newer selfprobe succeeds AFTER the EXACT REVERSE log,
            # SeTeR Flow recovers to green.
            _write_mapping(
                state,
                "SeTeR Flow",
                mapping="reversed",
                ts=now_ts - 60,
            )
            statuses_after = state_reports.selfprobe_statuses(
                state,
                ai_dir,
                launchagents_dir=agents,
                now=now_ts,
                env={"HOME": str(base)},
            )
            by_after = {row["target"]: row for row in statuses_after}
            self.assertEqual(by_after["SeTeR Flow"]["status"], "green")


if __name__ == "__main__":
    unittest.main()
