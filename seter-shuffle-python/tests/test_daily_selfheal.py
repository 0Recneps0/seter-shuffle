"""Tests for the daily self-heal in run.sh (exp-2026-12-04).

The 8am launchd job com.seter.python.daily fired Nov 2, 4 and 7
2026, then never again: the plist sat there looking fine while
the job was not loaded, so nothing ran. On every interactive
manual run.sh invocation, run.sh now checks whether the job is
loaded and reloads it (same bootout then bootstrap/load sequence
setup-python.sh uses) when the plist exists but the job is not
loaded. Fail-soft is mandatory: the check must never break the
run that follows, and it logs to run.log only, never to stdout.

No Mac is involved: the real run.sh runs against fake install
trees with a stub launchctl on PATH, so no real launchd job is
ever touched. The stub records every call and pretends the job
is loaded only when its control dir says so (a successful
bootstrap/load creates the loaded marker, like the real thing).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LAUNCHCTL_STUB = """#!/bin/bash
echo "$*" >> "$LAUNCHCTL_CALLS"
ctl="$LAUNCHCTL_CTL"
case "$1" in
  list)
    if [ -f "$ctl/list_fail" ]; then exit 1; fi
    if [ -f "$ctl/loaded" ]; then printf '123\\t0\\tcom.seter.python.daily\\n'; else printf '456\\t0\\tcom.example.other\\n'; fi
    ;;
  bootout|unload)
    rm -f "$ctl/loaded"
    ;;
  bootstrap)
    if [ -f "$ctl/bootstrap_fail" ]; then exit 1; fi
    touch "$ctl/loaded"
    ;;
  load)
    if [ -f "$ctl/load_fail" ]; then exit 1; fi
    touch "$ctl/loaded"
    ;;
esac
exit 0
"""


def _run(script: Path, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    full_env = dict(os.environ)
    full_env.update(env)
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        env=full_env,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )


class DailySelfhealTests(unittest.TestCase):
    """run.sh reloads a dropped daily job on manual runs, fail-soft."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.install = self.base / "install"
        self.install.mkdir()
        self.agents = self.base / "agents"
        self.agents.mkdir()
        self.state = self.base / "state"
        self.state.mkdir()
        self.settings = self.base / "settings"
        self.settings.mkdir()
        (self.install / "bridge").mkdir()
        (self.install / "seter_shuffle").mkdir()
        shutil.copy(ROOT / "run.sh", self.install / "run.sh")
        shutil.copy(ROOT / "check-python.sh", self.install / "check-python.sh")
        self.bin = self.base / "bin"
        self.bin.mkdir()
        (self.bin / "launchctl").write_text(LAUNCHCTL_STUB, encoding="utf-8")
        (self.bin / "launchctl").chmod(0o755)
        self.calls = self.base / "launchctl.calls"
        self.ctl = self.base / "launchctl.ctl"
        self.ctl.mkdir()
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "SETER_STATE_DIR": str(self.state),
            "SETER_LAUNCHAGENTS_DIR": str(self.agents),
            "SETER_AI_DIR": str(self.settings),
            "SETER_DAILY_SELFHEAL_FORCE": "1",
            "LAUNCHCTL_CALLS": str(self.calls),
            "LAUNCHCTL_CTL": str(self.ctl),
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_plist(self) -> None:
        (self.agents / "com.seter.python.daily.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<plist version="1.0">\n<dict>\n'
            "\t<key>Label</key>\n\t<string>com.seter.python.daily</string>\n"
            "\t<key>ProgramArguments</key>\n\t<array>\n"
            "\t\t<string>/bin/bash</string>\n"
            f"\t\t<string>{self.install}/daily.sh</string>\n"
            "\t\t<string>My New Sandwich Recipe</string>\n"
            "\t</array>\n"
            "\t<key>StartCalendarInterval</key>\n\t<dict>\n"
            "\t\t<key>Hour</key>\n\t\t<integer>8</integer>\n"
            "\t\t<key>Minute</key>\n\t\t<integer>0</integer>\n"
            "\t</dict>\n</dict>\n</plist>\n",
            encoding="utf-8",
        )

    def run_organize(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return _run(self.install / "run.sh", ["organize"], env)

    def launchctl_calls(self) -> list[str]:
        if not self.calls.exists():
            return []
        return self.calls.read_text(encoding="utf-8").splitlines()

    def run_log(self) -> str:
        log = self.state / "run.log"
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def test_job_loaded_means_no_reload_and_no_log(self) -> None:
        self.write_plist()
        (self.ctl / "loaded").touch()
        result = self.run_organize()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launchctl_calls(), ["list"])
        self.assertNotIn("daily self-heal", self.run_log())

    def test_unloaded_job_is_reloaded_and_repair_logged(self) -> None:
        self.write_plist()
        result = self.run_organize()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.launchctl_calls()
        self.assertIn("list", calls[0])
        self.assertTrue(any(c.startswith("bootout ") for c in calls), calls)
        self.assertTrue(any(c.startswith("bootstrap ") for c in calls), calls)
        self.assertIn("list", calls[-1])
        self.assertIn(
            "daily self-heal: com.seter.python.daily was not loaded; reloaded it",
            self.run_log(),
        )

    def test_bootstrap_failure_falls_back_to_load(self) -> None:
        self.write_plist()
        (self.ctl / "bootstrap_fail").touch()
        result = self.run_organize()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.launchctl_calls()
        self.assertTrue(any(c.startswith("bootstrap ") for c in calls), calls)
        self.assertTrue(any(c.startswith("load ") for c in calls), calls)
        self.assertIn("was not loaded; reloaded it", self.run_log())

    def test_reload_failure_is_logged_and_run_survives(self) -> None:
        self.write_plist()
        (self.ctl / "bootstrap_fail").touch()
        (self.ctl / "load_fail").touch()
        result = self.run_organize()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("organize: moved 0, skipped 0", result.stdout)
        self.assertIn(
            "daily self-heal: com.seter.python.daily is not loaded and reload failed",
            self.run_log(),
        )
        self.assertIn("re-run ./setup-python.sh", self.run_log())

    def test_no_launchctl_means_silent_skip(self) -> None:
        self.write_plist()
        env = dict(self.env)
        # Build a PATH without launchctl so this test behaves identically
        # on macOS (where /bin/launchctl exists) and Linux, and never
        # invokes the host's real launchctl.
        filtered_dirs = []
        for idx, entry in enumerate(os.environ["PATH"].split(os.pathsep)):
            if not entry or not os.path.isdir(entry):
                continue
            if os.path.exists(os.path.join(entry, "launchctl")):
                mirror = Path(self.tmp.name) / f"nolctl_bin_{idx}"
                mirror.mkdir(exist_ok=True)
                for name in os.listdir(entry):
                    if name == "launchctl":
                        continue
                    target = os.path.join(entry, name)
                    link = mirror / name
                    if not link.exists():
                        os.symlink(target, link)
                filtered_dirs.append(str(mirror))
            else:
                filtered_dirs.append(entry)
        env["PATH"] = os.pathsep.join(filtered_dirs)
        result = _run(self.install / "run.sh", ["organize"], env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("daily self-heal", self.run_log())

    def test_missing_plist_means_no_launchctl_calls(self) -> None:
        result = self.run_organize()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launchctl_calls(), [])
        self.assertNotIn("daily self-heal", self.run_log())

    def test_lock_held_means_skip(self) -> None:
        self.write_plist()
        result = self.run_organize({"SETER_LOCK_HELD": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launchctl_calls(), [])

    def test_opt_out_means_skip(self) -> None:
        self.write_plist()
        result = self.run_organize({"SETER_NO_DAILY_SELFHEAL": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launchctl_calls(), [])

    def test_no_force_and_no_tty_means_skip(self) -> None:
        self.write_plist()
        env = dict(self.env)
        del env["SETER_DAILY_SELFHEAL_FORCE"]
        # Subprocess stdin is a pipe, not a terminal: the check
        # must not run without the test-only force override.
        result = _run(self.install / "run.sh", ["organize"], env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launchctl_calls(), [])

    def test_daily_status_never_repairs(self) -> None:
        self.write_plist()
        result = _run(self.install / "run.sh", ["daily-status"], self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.launchctl_calls()
        # daily-status itself asks launchctl list for its report;
        # the self-heal must add no reload attempt of any kind.
        self.assertEqual(calls, ["list"])
        self.assertIn("daily job loaded: no", result.stdout)
        self.assertNotIn("daily self-heal", self.run_log())

    def test_selfheal_ships_once_and_touches_no_other_job(self) -> None:
        text = (ROOT / "run.sh").read_text(encoding="utf-8")
        self.assertEqual(text.count("daily_selfheal() {"), 1)
        self.assertEqual(text.count("daily_selfheal || true"), 1)
        # The call sits after the command validation and before
        # the lock: it runs on every invocation, never inside a
        # command that could capture its output as data.
        self.assertLess(
            text.index("daily_selfheal || true"),
            text.index("# ---- single-run lock"),
        )
        self.assertGreater(
            text.index("daily_selfheal || true"),
            text.index('esac\n\n# The daily self-heal runs before the lock'),
        )
        start = text.index("# ---- daily self-heal")
        end = text.index("# Bare ./run.sh opens the interactive menu")
        block = text[start:end]
        code_lines = [
            line for line in block.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertIn("com.seter.python.daily", "\n".join(code_lines))
        for line in code_lines:
            self.assertNotIn("com.seter.daily", line.replace("com.seter.python.daily", ""))

    def test_repair_logs_to_file_only_not_stdout(self) -> None:
        self.write_plist()
        result = self.run_organize()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("daily self-heal", result.stdout)
        self.assertNotIn("daily self-heal", result.stderr)
        self.assertIn("daily self-heal", self.run_log())


if __name__ == "__main__":
    unittest.main()
