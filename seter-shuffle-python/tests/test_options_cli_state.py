"""Tests for options state/set parity across options.py, terminal_ui.py, and run.sh.

Replaces the retired browser-server tests (`test_options_page.py` and
`test_options_actions.py`) after single-surface terminal UI consolidation.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "run.sh"
RUN_TEXT = RUN_SH.read_text(encoding="utf-8")

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_menu_options as _menu  # noqa: E402
from seter_shuffle import options  # noqa: E402

OPTION_FUNCS = [
    "options_dir",
    "options_ai_on",
    "options_ai_env_set",
    "options_set_ai",
    "options_overviews_on",
    "options_overviews_env_set",
    "options_set_overviews",
    "options_split_collabs_on",
    "options_set_split_collabs",
    "options_probe_max_age",
    "options_write_probe_max_age",
    "options_flow_source",
    "options_flow_source_env_set",
    "options_write_flow_source",
    "options_set_flow_source",
    "options_flow_target",
    "options_flow_target_env_set",
    "options_write_flow_target",
    "options_set_flow_target",
    "options_read_file",
    "options_write_file",
    "options_read_int_file",
    "options_ai_blend",
    "options_ai_mood_cost",
    "options_flow_size",
    "options_flow_pool_max",
    "options_flow_shape",
    "options_set_flow_shape",
    "options_flow_skip_recent_days",
    "options_set_flow_skip_recent_days",
    "options_artist_spacing",
    "options_rediscover_size",
    "options_rediscover_max_per_artist",
    "options_rediscover_cooldown_days",
    "options_rediscover_stale_days",
    "options_featuring_on",
    "options_set_featuring",
    "options_dedupe_match",
    "options_set_dedupe_match",
    "options_set_ai_blend",
    "options_set_ai_mood_cost",
    "options_set_flow_size",
    "options_set_flow_pool_max",
    "options_set_artist_spacing",
    "options_set_rediscover_size",
    "options_set_rediscover_max_per_artist",
    "options_set_rediscover_cooldown_days",
    "options_set_rediscover_stale_days",
    "options_ai_batch_size",
    "options_set_ai_batch_size",
    "options_shuffle_size",
    "options_set_shuffle_size",
    "options_rediscover_max",
    "options_set_rediscover_max",
    "options_sync_bar_on",
    "options_set_sync_bar",
    "options_selfheal_on",
    "options_set_selfheal",
    "options_sync_timeout_seconds",
    "options_set_sync_timeout_seconds",
    "options_validate_number",
    "options_validate_blend",
    "options_env_note",
    "menu_options_set_value",
    "load_persisted_options",
    "menu_pick_playlist",
    "menu_options",
    "options_state",
    "options_set",
]

OPTIONS_LIB = "\n".join(
    "\n".join(_menu._function_lines(RUN_TEXT, name)) for name in OPTION_FUNCS
)


def _run_options_script(tail, stdin, tmp, extra_env=None):
    merged_env = {
        "PY": sys.executable,
        "ROOT": str(ROOT),
    }
    if extra_env:
        merged_env.update(extra_env)
    return _menu._run_options_script(
        "set -u\n" + OPTIONS_LIB + "\n" + tail, stdin, tmp, merged_env
    )


def _run_sh(args, stdin, tmp, extra_env=None):
    return _menu._run_sh(args, stdin, tmp, extra_env)


def _state_via_sh(tmp, extra_env=None):
    proc = _run_sh(["options-state"], "", tmp, extra_env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout)


def _state_by_key(tmp, extra_env=None):
    state = _state_via_sh(tmp, extra_env)
    return {entry["key"]: entry for entry in state["settings"]}


class OptionsStateTests(unittest.TestCase):
    def test_state_reports_all_25_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = _state_via_sh(Path(tmp))
            self.assertEqual(len(state["settings"]), 25)
            by_key = {e["key"]: e for e in state["settings"]}
            expected = {
                "ai": False,
                "ai_overviews": True,
                "ai_blend": 0.6,
                "ai_mood_cost": 4,
                "flow_size": 50,
                "flow_pool": 400,
                "flow_shape": "arc",
                "flow_skip_recent": 0,
                "flow_source": "library",
                "flow_target": "SeTeR Flow",
                "artist_spacing": 2,
                "split_collabs": False,
                "featuring": True,
                "rediscover_size": 30,
                "rediscover_max_per_artist": 3,
                "rediscover_cooldown": 14,
                "rediscover_stale": 60,
                "dedupe_match": "song",
                "probe_max_age": 0,
                "ai_batch_size": 20,
                "shuffle_size": 0,
                "rediscover_max": 500,
                "sync_bar": True,
                "daily_selfheal": True,
                "sync_timeout": 900,
            }
            self.assertEqual(set(by_key), set(expected))
            for key, value in expected.items():
                self.assertEqual(by_key[key]["value"], value, key)
                self.assertIs(by_key[key]["env_locked"], False, key)
                self.assertEqual(
                    by_key[key]["env_var"],
                    options.SCHEMA_BY_KEY[key]["env_var"],
                    key,
                )

    def test_state_stdout_is_only_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_sh(["options-state"], "", Path(tmp))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn("python:", proc.stdout)
            self.assertEqual(proc.stdout.count("\n"), 1)
            json.loads(proc.stdout)

    def test_state_env_locked_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            by_key = _state_by_key(
                Path(tmp),
                extra_env={"SETER_FLOW_SIZE": "50", "SETER_AI": "1"},
            )
            self.assertIs(by_key["flow_size"]["env_locked"], True)
            self.assertEqual(by_key["flow_size"]["env_value"], "50")
            self.assertIs(by_key["ai"]["env_locked"], True)
            self.assertEqual(by_key["ai"]["env_value"], "1")
            self.assertIs(by_key["flow_pool"]["env_locked"], False)
            self.assertNotIn("env_value", by_key["flow_pool"])

    def test_state_garbage_file_reads_as_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "flow-size").write_text("abc\n", encoding="utf-8")
            (tmp / "ai-blend").write_text("2.5\n", encoding="utf-8")
            by_key = _state_by_key(tmp)
            self.assertEqual(by_key["flow_size"]["value"], 50)
            self.assertEqual(by_key["ai_blend"]["value"], 1)

    def test_state_escapes_playlist_quote(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "flow-target-playlist").write_text(
                'My "Quoted" Mix\n', encoding="utf-8"
            )
            by_key = _state_by_key(tmp)
            self.assertEqual(by_key["flow_target"]["value"], 'My "Quoted" Mix')


class OptionsSetTests(unittest.TestCase):
    def test_set_number_writes_file_and_reads_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proc = _run_sh(["options-set", "flow_size", "75"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout.strip(), "OK Flow size is now 75 songs.")
            self.assertEqual(
                (tmp / "flow-size").read_text(encoding="utf-8"), "75\n"
            )
            self.assertEqual(_state_by_key(tmp)["flow_size"]["value"], 75)

    def test_set_number_rejects_out_of_range_and_keeps_old(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.assertEqual(
                _run_sh(["options-set", "flow_size", "75"], "", tmp).returncode, 0
            )
            proc = _run_sh(["options-set", "flow_size", "999"], "", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR Flow size must be 10-200", proc.stdout)
            self.assertEqual(
                (tmp / "flow-size").read_text(encoding="utf-8"), "75\n"
            )

    def test_set_number_rejects_non_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_sh(["options-set", "flow_size", "abc"], "", Path(tmp))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR not a number 10-200", proc.stdout)

    def test_set_blend_normalizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proc = _run_sh(["options-set", "ai_blend", "1.00"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(
                (tmp / "ai-blend").read_text(encoding="utf-8"), "1\n"
            )
            proc = _run_sh(["options-set", "ai_blend", "0.6"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(_state_by_key(tmp)["ai_blend"]["value"], 0.6)
            proc = _run_sh(["options-set", "ai_blend", "1.5"], "", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR AI blend must be 0.0-1.0", proc.stdout)

    def test_set_toggles_write_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proc = _run_sh(["options-set", "ai", "on"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((tmp / "ai-enabled").exists())
            self.assertIs(_state_by_key(tmp)["ai"]["value"], True)
            proc = _run_sh(["options-set", "ai", "off"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertFalse((tmp / "ai-enabled").exists())
            proc = _run_sh(["options-set", "ai_overviews", "off"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((tmp / "ai-overviews-off").exists())
            self.assertIs(_state_by_key(tmp)["ai_overviews"]["value"], False)
            proc = _run_sh(["options-set", "featuring", "off"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(
                (tmp / "featuring-same-artist").read_text(encoding="utf-8"), "0\n"
            )
            proc = _run_sh(["options-set", "split_collabs", "maybe"], "", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR Split collabs must be on or off", proc.stdout)

    def test_set_enum_and_playlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proc = _run_sh(["options-set", "flow_shape", "wave"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(_state_by_key(tmp)["flow_shape"]["value"], "wave")
            proc = _run_sh(["options-set", "flow_shape", "round"], "", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR Flow shape must be one of", proc.stdout)
            self.assertEqual(_state_by_key(tmp)["flow_shape"]["value"], "wave")
            proc = _run_sh(["options-set", "dedupe_match", "id"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(_state_by_key(tmp)["dedupe_match"]["value"], "id")
            proc = _run_sh(
                ["options-set", "flow_source", "My New Sandwich Recipe"], "", tmp
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(
                _state_by_key(tmp)["flow_source"]["value"],
                "My New Sandwich Recipe",
            )
            proc = _run_sh(["options-set", "flow_source", "LIBRARY"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(_state_by_key(tmp)["flow_source"]["value"], "library")
            proc = _run_sh(["options-set", "flow_target", "   "], "", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR Flow target needs a playlist name", proc.stdout)
            proc = _run_sh(["options-set", "flow_target", "SeTeR Flow"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(
                _state_by_key(tmp)["flow_target"]["value"], "SeTeR Flow"
            )

    def test_set_probe_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proc = _run_sh(["options-set", "probe_max_age", "12"], "", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(
                (tmp / "probe-max-age-hours").read_text(encoding="utf-8"), "12\n"
            )
            proc = _run_sh(["options-set", "probe_max_age", "41"], "", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                (tmp / "probe-max-age-hours").read_text(encoding="utf-8"), "12\n"
            )

    def test_set_env_locked_refuses_and_keeps_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "flow-size").write_text("75\n", encoding="utf-8")
            proc = _run_sh(
                ["options-set", "flow_size", "80"],
                "",
                tmp,
                extra_env={"SETER_FLOW_SIZE": "50"},
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("SETER_FLOW_SIZE=50 in the environment", proc.stdout)
            self.assertEqual(
                (tmp / "flow-size").read_text(encoding="utf-8"), "75\n"
            )
            proc = _run_sh(
                ["options-set", "ai", "on"],
                "",
                tmp,
                extra_env={"SETER_AI": "0"},
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("SETER_AI=0 in the environment", proc.stdout)
            self.assertFalse((tmp / "ai-enabled").exists())

    def test_set_unknown_key_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_sh(["options-set", "nonsense", "1"], "", Path(tmp))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR unknown setting: nonsense", proc.stdout)
            proc = _run_sh(["options-set"], "", Path(tmp))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR unknown setting", proc.stdout)


class MenuStateAgreementTests(unittest.TestCase):
    def test_menu_change_visible_in_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, err, rc = _run_options_script(
                "load_persisted_options\nmenu_options\n",
                "4\n75\n0\n",
                Path(tmp),
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("Flow size is now 75 songs.", out)
            self.assertEqual(_state_by_key(Path(tmp))["flow_size"]["value"], 75)

    def test_set_change_visible_in_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.assertEqual(
                _run_sh(["options-set", "flow_size", "80"], "", tmp).returncode, 0
            )
            out, err, rc = _run_options_script(
                "load_persisted_options\nmenu_options\n",
                "0\n",
                tmp,
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("Flow size: 80 songs", out)

    def test_menu_toggle_visible_in_state_and_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out, err, rc = _run_options_script(
                "load_persisted_options\nmenu_options\n",
                "1\n0\n",
                tmp,
            )
            self.assertEqual(rc, 0, err)
            self.assertTrue((tmp / "ai-enabled").exists())
            self.assertIs(_state_by_key(tmp)["ai"]["value"], True)
            self.assertEqual(
                _run_sh(["options-set", "ai", "off"], "", tmp).returncode, 0
            )
            out, err, rc = _run_options_script(
                "load_persisted_options\nmenu_options\n",
                "0\n",
                tmp,
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("AI tagging for Flow: OFF", out)

    def test_menu_playlist_pick_visible_in_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fixture = tmp / "playlists.txt"
            fixture.write_text(
                "My New Sandwich Recipe\nSeTeR Flow\nSeTeR Rediscover\n",
                encoding="utf-8",
            )
            out, err, rc = _run_options_script(
                "load_persisted_options\nmenu_options\n",
                "6\n2\n0\n",
                tmp,
                extra_env={"SETER_MENU_LIST_FILE": str(fixture)},
            )
            self.assertEqual(rc, 0, err)
            self.assertIn('Flow source is now "SeTeR Flow".', out)
            self.assertEqual(
                _state_by_key(tmp)["flow_source"]["value"], "SeTeR Flow"
            )


class RetiredOptionsPageTests(unittest.TestCase):
    def test_options_page_module_and_command_retired(self):
        self.assertFalse((ROOT / "seter_shuffle" / "options_page.py").exists())
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_sh(["options-page"], "", Path(tmp))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("usage:", proc.stderr)
            self.assertNotIn("options-page", proc.stderr)


if __name__ == "__main__":
    unittest.main()
