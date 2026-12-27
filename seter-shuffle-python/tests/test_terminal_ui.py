"""Unit tests for seter_shuffle.terminal_ui and run.sh unified terminal UI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from seter_shuffle import options, terminal_ui

ROOT = Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "run.sh"


def _run_sh(args, stdin, tmp: Path, extra_env=None):
    env = dict(os.environ)
    env["HOME"] = str(tmp)
    env["SETER_AI_DIR"] = str(tmp / "ai")
    env["SETER_STATE_DIR"] = str(tmp / "state")
    env["SETER_LAUNCHAGENTS_DIR"] = str(tmp / "agents")
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", str(RUN_SH)] + args,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )


class TerminalUiMetadataTests(unittest.TestCase):
    def test_option_menu_meta_covers_all_25_schema_keys(self):
        schema_keys = {entry["key"] for entry in options.SETTINGS_SCHEMA}
        self.assertEqual(len(schema_keys), 25)
        self.assertEqual(set(terminal_ui.OPTION_MENU_META), schema_keys)
        choices = [meta[0] for meta in terminal_ui.OPTION_MENU_META.values()]
        self.assertEqual(sorted(choices), list(range(1, 26)))

    def test_reset_info_for_choice(self):
        self.assertEqual(
            terminal_ui.reset_info_for_choice("1"),
            (1, "ai", "off", "AI tagging for Flow", "SETER_AI"),
        )
        self.assertEqual(
            terminal_ui.reset_info_for_choice("10"),
            (
                10,
                "featuring",
                "1",
                '"Feat." counts as same artist',
                "SETER_FEATURING_SAME_ARTIST",
            ),
        )
        self.assertEqual(
            terminal_ui.reset_info_for_choice("19"),
            (
                19,
                "ai_overviews",
                "on",
                "Song overviews for AI",
                "SETER_AI_OVERVIEWS",
            ),
        )
        self.assertEqual(
            terminal_ui.reset_info_for_choice("25"),
            (
                25,
                "sync_timeout",
                "900",
                "Sync bar timeout",
                "SETER_SYNC_TIMEOUT_SECONDS",
            ),
        )
        self.assertIsNone(terminal_ui.reset_info_for_choice("0"))
        self.assertIsNone(terminal_ui.reset_info_for_choice("26"))
        self.assertIsNone(terminal_ui.reset_info_for_choice("abc"))

    def test_filter_option_keys_matches_keyword_group_env_and_number(self):
        self.assertEqual(len(terminal_ui.filter_option_keys("")), 25)
        self.assertEqual(
            terminal_ui.filter_option_keys("SETER_FLOW_SHAPE"), ["flow_shape"]
        )
        self.assertEqual(terminal_ui.filter_option_keys("15"), ["probe_max_age"])
        rediscover = terminal_ui.filter_option_keys("rediscover")
        self.assertIn("rediscover_size", rediscover)
        self.assertIn("rediscover_max", rediscover)
        self.assertEqual(terminal_ui.filter_option_keys("zzzz-no-match"), [])


class StatusHeaderTests(unittest.TestCase):
    def test_read_daily_summary_variants(self):
        with tempfile.TemporaryDirectory() as raw:
            state = Path(raw) / "state"
            agents = Path(raw) / "agents"
            state.mkdir()
            agents.mkdir()

            none_sum = terminal_ui.read_daily_summary(state, agents)
            self.assertEqual(none_sum.status, "none")
            self.assertIn("no launchd plist", none_sum.summary)

            (agents / "com.seter.python.daily.plist").write_text("<plist/>", encoding="utf-8")
            (state / "daily.log").write_text(
                "2026-12-24 08:00:01 daily run starting\n"
                "2026-12-24 08:04:12 daily run done\n",
                encoding="utf-8",
            )
            ok_sum = terminal_ui.read_daily_summary(state, agents)
            self.assertEqual(ok_sum.status, "ok")
            self.assertIn("2026-12-24 08:00", ok_sum.summary)

            (state / "daily.log").write_text(
                "2026-12-24 08:00:01 daily run starting\n"
                "2026-12-24 08:00:02 DAILY FAILED: probe error\n",
                encoding="utf-8",
            )
            self.assertEqual(terminal_ui.read_daily_summary(state, agents).status, "failed")

            (state / "daily.log").write_text(
                "2026-12-24 08:00:01 daily run starting\n"
                "bash: daily.sh: Operation not permitted\n",
                encoding="utf-8",
            )
            blocked = terminal_ui.read_daily_summary(state, agents)
            self.assertEqual(blocked.status, "blocked")
            self.assertIn("TCC", blocked.summary)

    def test_read_feature_coverage_is_strictly_read_only(self):
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            ai_dir = base / "ai"
            root = base / "root"
            (ai_dir / "song-overviews").mkdir(parents=True)
            (root / "backups").mkdir(parents=True)

            # Corrupt JSON must be reported as unreadable and NEVER quarantined/renamed.
            cache = ai_dir / "song-features.json"
            cache.write_text("{truncated", encoding="utf-8")
            cov = terminal_ui.read_feature_coverage(ai_dir, root)
            self.assertEqual(cov.status, "unreadable")
            self.assertTrue(cache.is_file())
            self.assertFalse((ai_dir / "song-features.json.bad").exists())

            # Valid cache + manifest + overview count.
            cache.write_text(
                json.dumps(
                    {
                        "format": 1,
                        "entries": {
                            "A": {"sources": {"reccobeats": {"energy": 60}}},
                            "B": {"sources": {"apple_preview": {"energy": 40}, "deezer": {"bpm": 120}}},
                            "C": {"sources": {"deezer": {"bpm": 98}}},
                            "D": {"misses": {"deezer": "2026-12-20"}},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (ai_dir / "song-overviews" / "one.txt").write_text("mellow", encoding="utf-8")
            (root / "backups" / "library-manifest-2026-12-24.tsv").write_text(
                "persistent_id\tartist\talbum\ttitle\n"
                "A\tX\tY\tZ1\nB\tX\tY\tZ2\nC\tX\tY\tZ3\nD\tX\tY\tZ4\n",
                encoding="utf-8",
            )
            cov = terminal_ui.read_feature_coverage(ai_dir, root)
            self.assertEqual(cov.status, "ok")
            self.assertEqual(cov.voting_count, 2)
            self.assertEqual(cov.deezer_count, 2)
            self.assertEqual(cov.total_cached, 3)
            self.assertEqual(cov.overviews_count, 1)
            self.assertEqual(cov.manifest_tracks, 4)

    def test_render_status_header_plain_and_color_and_deezer_dates(self):
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            state = base / "state"
            ai_dir = base / "ai"
            state.mkdir()
            ai_dir.mkdir()
            (state / "daily.log").write_text(
                "2026-12-24 08:00:01 daily run starting\n"
                "2026-12-24 08:03:00 Queue empty after 0s.\n"
                "2026-12-24 08:03:01 daily run done\n",
                encoding="utf-8",
            )
            plain = terminal_ui.render_status_header(
                state, ai_dir, use_color=False, today=date(2026, 12, 24)
            )
            self.assertNotIn("\x1b", plain)
            self.assertIn("Status", plain)
            self.assertIn("ok 2026-12-24 08:00", plain)
            self.assertIn("Queue empty", plain)
            self.assertIn("unauth API ends Jan 2027", plain)
            self.assertNotIn("safe on phone", plain.lower())

            colored = terminal_ui.render_status_header(
                state, ai_dir, use_color=True, today=date(2027, 2, 10)
            )
            self.assertIn("\x1b[", colored)
            self.assertIn("cached panel data stays", colored)


class OptionsPanelTests(unittest.TestCase):
    def test_render_options_panel_shows_modified_and_env_locked_and_filter(self):
        with tempfile.TemporaryDirectory() as raw:
            ai_dir = Path(raw)
            (ai_dir / "flow-size").write_text("120\n", encoding="utf-8")
            env = {
                "SETER_AI_DIR": str(ai_dir),
                "SETER_STATE_DIR": str(Path(raw) / "state"),
                "SETER_LAUNCHAGENTS_DIR": str(Path(raw) / "agents"),
                "SETER_FLOW_SHAPE": "wave",
                "OPTIONS_FLOW_SHAPE_ENV_SET": "1",
            }
            out = terminal_ui.render_options_panel(
                ai_dir, env, use_color=False, width=78
            )
            self.assertNotIn("\x1b", out)
            # flow_shape reads "wave" from env (2 modified total: flow_size on disk + flow_shape via env, 1 env-locked).
            self.assertIn("25 settings · 2 modified · 1 env-locked", out)
            self.assertIn("Flow size: 120 songs", out)
            self.assertIn("* (default 50 songs)", out)
            self.assertIn("[ENV: SETER_FLOW_SHAPE=wave]", out)
            self.assertIn("AI tagging for Flow: OFF", out)
            self.assertIn("Flow source: Whole library", out)
            self.assertIn("Sort-mapping (selfprobe)", out)
            self.assertIn("? <#> explain option", out)
            self.assertIn("p) Probe sort-mapping", out)
            self.assertIn("f <word> filter", out)

            # Filter narrows cleanly.
            filtered = terminal_ui.render_options_panel(
                ai_dir, env, query="skip recent", use_color=False
            )
            self.assertIn('filter "skip recent" (1/25)', filtered)
            self.assertIn("Flow skip recent: 0 days", filtered)
            self.assertNotIn("Artist spacing:", filtered)

            # Empty filter hit gives actionable guidance.
            empty = terminal_ui.render_options_panel(
                ai_dir, env, query="nonexistent-xyz", use_color=False
            )
            self.assertIn("0/25", empty)
            self.assertIn('Type "a" to show all 25', empty)

    def test_box_lines_align_with_ansi_escapes(self):
        with tempfile.TemporaryDirectory() as raw:
            ai_dir = Path(raw)
            (ai_dir / "flow-size").write_text("75\n", encoding="utf-8")
            out = terminal_ui.render_options_panel(
                ai_dir, {"SETER_AI_DIR": str(ai_dir)}, use_color=True, width=78, show_actions=False
            )
            self.assertIn("\x1b[", out)
            widths = {terminal_ui.visible_len(line) for line in out.splitlines()}
            self.assertEqual(len(widths), 1, f"unaligned box rows: {widths}")

    def test_reset_default_cli_rejects_bad_choice(self):
        proc = subprocess.run(
            ["python3", "-m", "seter_shuffle.terminal_ui", "reset-default", "99"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("1 to 25", proc.stderr)

    def test_explain_option_and_selfprobe_badges_in_options_panel(self):
        import hashlib
        import time

        desc = terminal_ui.explain_option("8")
        self.assertIsNotNone(desc)
        self.assertIn("Artist spacing", desc)
        self.assertIn("SETER_ARTIST_SPACING", desc)
        self.assertIn("Allowed range: 1..5", desc)
        self.assertIsNone(terminal_ui.explain_option("99"))

        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            ai_dir = base / "ai"
            state_dir = base / "state"
            agents_dir = base / "agents"
            ai_dir.mkdir()
            state_dir.mkdir()
            agents_dir.mkdir()
            now_ts = int(time.time())
            for name, age in (
                ("My New Sandwich Recipe", 2 * 3600),
                ("SeTeR Rediscover", 40 * 3600),
                ("SeTeR Flow", 50 * 3600),
            ):
                safe = name.replace(" ", "_").replace("/", "_")
                digest = hashlib.sha256(name.encode()).hexdigest()[:12]
                (state_dir / f"sort-mapping-{safe}-{digest}.txt").write_text(
                    f"MAPPING: reversed\nTHROWAWAY: {name}\nTARGET: {name}\n"
                    f"SORT: self-probe: target's own sort\nTIMESTAMP: {now_ts - age}\n",
                    encoding="utf-8",
                )
            panel = terminal_ui.render_options_panel(
                ai_dir,
                {
                    "SETER_AI_DIR": str(ai_dir),
                    "SETER_STATE_DIR": str(state_dir),
                    "SETER_LAUNCHAGENTS_DIR": str(agents_dir),
                },
                use_color=False,
                width=78,
                state_dir=state_dir,
                launchagents_dir=agents_dir,
                now=now_ts,
            )
            self.assertIn("[GREEN] My New Sandwich Recipe", panel)
            self.assertIn("[YELLOW] SeTeR Rediscover", panel)
            self.assertIn("[RED] SeTeR Flow", panel)

    def test_read_daily_summary_detects_missed_schedule(self):
        from datetime import datetime

        with tempfile.TemporaryDirectory() as raw:
            state = Path(raw) / "state"
            agents = Path(raw) / "agents"
            state.mkdir()
            agents.mkdir()
            (agents / "com.seter.python.daily.plist").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<plist version="1.0"><dict>\n'
                "<key>StartCalendarInterval</key><dict>"
                "<key>Hour</key><integer>8</integer>"
                "<key>Minute</key><integer>0</integer>"
                "</dict>\n</dict></plist>\n",
                encoding="utf-8",
            )
            (state / "daily.log").write_text(
                "2026-12-23 08:00:01 daily run starting\n"
                "2026-12-23 08:04:00 daily run done\n",
                encoding="utf-8",
            )
            missed = terminal_ui.read_daily_summary(
                state,
                agents,
                now=datetime(2026, 12, 24, 9, 30),
            )
            self.assertEqual(missed.status, "missed")
            self.assertIn("MISSED 2026-12-24 08:00", missed.summary)


class RunShMenuIntegrationTests(unittest.TestCase):
    def test_menu_shows_status_header_and_options_filter_and_reset(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            ai_dir = tmp / "ai"
            state_dir = tmp / "state"
            ai_dir.mkdir()
            state_dir.mkdir()
            (ai_dir / "flow-size").write_text("120\n", encoding="utf-8")
            (state_dir / "daily.log").write_text(
                "2026-12-24 08:00:00 daily run starting\n"
                "2026-12-24 08:02:00 daily run done\n",
                encoding="utf-8",
            )
            # Open menu -> Options (8) -> explain 4 (? 4) -> probe menu (p -> 0) -> filter flow -> show all -> reset 4 -> invalid r 99 -> back -> quit.
            proc = _run_sh(
                ["menu"],
                "8\n? 4\np\n0\nf flow_shape\na\nr 4\nr 99\n0\n0\n",
                tmp,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn("\x1b", proc.stdout)
            self.assertIn("Status", proc.stdout)
            self.assertIn("ok 2026-12-24 08:00", proc.stdout)
            self.assertIn("unauth API ends Jan 2027", proc.stdout)
            self.assertIn("25 settings · 1 modified · 0 env-locked", proc.stdout)
            self.assertIn("Option #4 — Flow size", proc.stdout)
            self.assertIn("Sort-mapping probe targets:", proc.stdout)
            self.assertIn('filter "flow_shape" (1/25)', proc.stdout)
            self.assertIn("Reset Flow size to default (50 songs).", proc.stdout)
            self.assertIn("invalid option number: 99", proc.stdout)
            self.assertEqual(
                (ai_dir / "flow-size").read_text(encoding="utf-8"), "50\n"
            )

    def test_menu_reset_refuses_env_locked_setting(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            proc = _run_sh(
                ["menu"],
                "8\nr 4\n0\n0\n",
                tmp,
                extra_env={"SETER_FLOW_SIZE": "90"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("[ENV: SETER_FLOW_SIZE=90]", proc.stdout)
            self.assertIn("SETER_FLOW_SIZE=90 in the environment", proc.stdout)
            self.assertNotIn("Reset Flow size to default", proc.stdout)

    def test_menu_under_pty_colorizes_status_and_options(self):
        if shutil.which("script") is None:
            self.skipTest("no script(1) for a pty")
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            env = dict(os.environ)
            env["HOME"] = str(tmp)
            env["SETER_AI_DIR"] = str(tmp / "ai")
            env["SETER_STATE_DIR"] = str(tmp / "state")
            env["SETER_LAUNCHAGENTS_DIR"] = str(tmp / "agents")
            cmd = (
                ["script", "-q", "/dev/null", "bash", str(RUN_SH), "menu"]
                if os.uname().sysname == "Darwin"
                else ["script", "-qec", f"bash {RUN_SH} menu", "/dev/null"]
            )
            proc = subprocess.run(
                cmd,
                input="0\n",
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("\x1b[", proc.stdout)
            self.assertIn("Status", proc.stdout)
            self.assertIn("Deezer", proc.stdout)
            colored_opts = subprocess.run(
                ["python3", "-m", "seter_shuffle.terminal_ui", "options", "--color"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=15,
                env=env,
            )
            self.assertEqual(colored_opts.returncode, 0, colored_opts.stderr)
            self.assertIn("\x1b[", colored_opts.stdout)
            self.assertIn("25 settings", colored_opts.stdout)


if __name__ == "__main__":
    unittest.main()
