"""Tests for the 2026-12-04 experimental Options page: the same 19
settings as the terminal Options submenu, as an HTML page with
real buttons, toggles, dropdowns and number inputs, served on
127.0.0.1 by seter_shuffle/options_page.py (standard library
only, no internet).

Design, so the tests pin the right contract:

  * The page never reads or writes a settings file itself.
    Every read goes through ``run.sh options-state`` and every
    write through ``run.sh options-set``, which use the same
    getters, validators and setters the menu uses, so the page
    and the menu can never disagree about a value, a range, or
    an environment override. The Python schema is only
    presentation (labels, descriptions, control kinds, ranges).
  * options-state prints exactly one JSON object on stdout
    (the python line at run.sh startup already goes to the log
    file only for it), and options-set prints exactly one
    OK/ERROR line and exits 0/1.
  * An env var set before the process started still wins:
    the setting shows as locked on the page and a change is
    refused, exactly like the menu. The server scrubs every
    SETER_* option var from the environment it hands to run.sh
    children (its own env carries the values run.sh exported
    from the files) and re-adds only the user's real overrides
    from SETER_OPTIONS_PAGE_OVERRIDES, so a file value never
    masquerades as an override.
  * The terminal Options menu is untouched: all 19 entries
    still work, and a change made in either UI shows up in the
    other.
  * No Mac is involved: SETER_AI_DIR is the test hook for the
    settings dir, SETER_MENU_LIST_FILE is the test hook for the
    playlist list, and the server binds an ephemeral port.
    Without osascript the playlist rows fall back to typed
    names; the settings still work.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "run.sh"
RUN_TEXT = RUN_SH.read_text()

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_menu_options as _menu  # noqa: E402  (harness + menu tests)

from seter_shuffle import options_page as _page  # noqa: E402

# The bash functions under test, plus every function they call.
# (Same extraction pattern as test_menu_options: the functions
# are pulled out of run.sh and run with bash -c.)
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
    "options_page_overrides_json",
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
    def test_state_reports_all_19_defaults(self):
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
                    by_key[key]["env_var"], _page.SCHEMA_BY_KEY[key]["env_var"], key
                )

    def test_state_stdout_is_only_json(self):
        # The python line at run.sh startup must not leak onto
        # stdout, or the page could not parse the state.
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


class MenuPageAgreementTests(unittest.TestCase):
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


class OverridesJsonTests(unittest.TestCase):
    def test_overrides_only_include_user_set_vars(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # A marker file alone is NOT an override: the loader
            # exports it, but the marker for "env set" stays clear.
            (tmp / "flow-size").write_text("75\n", encoding="utf-8")
            out, err, rc = _run_options_script(
                "load_persisted_options\n"
                "printf 'OVERRIDES=%s\\n' \"$(options_page_overrides_json)\"\n",
                "",
                tmp,
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("OVERRIDES={}", out)
            # An env var set before the process started IS one.
            out, err, rc = _run_options_script(
                "load_persisted_options\n"
                "printf 'OVERRIDES=%s\\n' \"$(options_page_overrides_json)\"\n",
                "",
                tmp,
                extra_env={"SETER_FLOW_SIZE": "50", "SETER_AI": "1"},
            )
            self.assertEqual(rc, 0, err)
            line = next(
                line for line in out.splitlines() if line.startswith("OVERRIDES=")
            )
            overrides = json.loads(line[len("OVERRIDES="):])
            self.assertEqual(
                overrides, {"SETER_FLOW_SIZE": "50", "SETER_AI": "1"}
            )
            # An unrecognized SETER_AI value does not decide, so
            # it is not an override either.
            out, err, rc = _run_options_script(
                "load_persisted_options\n"
                "printf 'OVERRIDES=%s\\n' \"$(options_page_overrides_json)\"\n",
                "",
                tmp,
                extra_env={"SETER_AI": "maybe"},
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("OVERRIDES={}", out)


class _ServerCase(unittest.TestCase):
    """Base for the HTTP tests: a server on an ephemeral port with
    a temp settings dir, HOME pointed at the temp dir so run.sh
    state stays there too."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._saved_env = dict(os.environ)
        os.environ["HOME"] = str(self.tmp)
        os.environ["SETER_AI_DIR"] = str(self.tmp / "settings")
        os.environ["SETER_STATE_DIR"] = str(self.tmp / "state")
        for var in list(os.environ):
            if var in _page.OPTION_ENV_VARS or var in (
                "SETER_OPTIONS_PAGE_OVERRIDES",
                "SETER_MENU_LIST_FILE",
            ):
                del os.environ[var]
        (self.tmp / "settings").mkdir()
        self.server = _page.make_server(0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
        os.environ.clear()
        os.environ.update(self._saved_env)
        self._tmp.cleanup()

    def _get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")

    def _post(self, path, payload):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))


class OptionsPageServerTests(_ServerCase):
    def test_root_serves_page(self):
        status, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("SeTeR Shuffle — Options", body)
        self.assertIn("/api/settings", body)
        self.assertIn("127.0.0.1", body)

    def test_api_settings_returns_schema_and_values(self):
        status, body = self._get("/api/settings")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["settings"]), 25)
        self.assertEqual(
            [s["key"] for s in data["settings"]],
            [s["key"] for s in _page.SETTINGS_SCHEMA],
        )
        for entry in data["settings"]:
            schema = _page.SCHEMA_BY_KEY[entry["key"]]
            self.assertEqual(entry["label"], schema["label"])
            self.assertEqual(entry["desc"], schema["desc"])
            self.assertEqual(entry["kind"], schema["kind"])
            self.assertEqual(entry["value"], schema["default"])
            self.assertIs(entry["env_locked"], False)

    def test_api_settings_post_round_trip(self):
        status, data = self._post(
            "/api/settings", {"key": "flow_size", "value": 75}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(
            (self.tmp / "settings" / "flow-size").read_text(encoding="utf-8"),
            "75\n",
        )
        status, body = self._get("/api/settings")
        by_key = {s["key"]: s for s in json.loads(body)["settings"]}
        self.assertEqual(by_key["flow_size"]["value"], 75)
        # And the terminal menu agrees: it prints the new value.
        out, err, rc = _run_options_script(
            "load_persisted_options\nmenu_options\n",
            "0\n",
            self.tmp / "settings",
        )
        self.assertEqual(rc, 0, err)
        self.assertIn("Flow size: 75 songs", out)

    def test_api_settings_post_rejects_bad_value(self):
        (self.tmp / "settings" / "flow-size").write_text("75\n", encoding="utf-8")
        status, data = self._post(
            "/api/settings", {"key": "flow_size", "value": 999}
        )
        self.assertEqual(status, 422)
        self.assertFalse(data["ok"])
        self.assertIn("Flow size must be 10-200", data["error"])
        self.assertEqual(
            (self.tmp / "settings" / "flow-size").read_text(encoding="utf-8"),
            "75\n",
        )
        # The error response still carries the unchanged state.
        self.assertEqual(
            next(
                s["value"]
                for s in data["settings"]
                if s["key"] == "flow_size"
            ),
            75,
        )

    def test_api_settings_post_env_locked(self):
        os.environ["SETER_OPTIONS_PAGE_OVERRIDES"] = json.dumps(
            {"SETER_FLOW_SIZE": "50"}
        )
        status, body = self._get("/api/settings")
        by_key = {s["key"]: s for s in json.loads(body)["settings"]}
        self.assertIs(by_key["flow_size"]["env_locked"], True)
        self.assertEqual(by_key["flow_size"]["env_value"], "50")
        status, data = self._post(
            "/api/settings", {"key": "flow_size", "value": 75}
        )
        self.assertEqual(status, 422)
        self.assertFalse(data["ok"])
        self.assertIn("SETER_FLOW_SIZE=50 in the environment", data["error"])
        self.assertFalse((self.tmp / "settings" / "flow-size").exists())

    def test_api_settings_scrubs_exported_env(self):
        # The stale-env trap: run.sh exports file values into the
        # env of its children, so this process carries a
        # SETER_FLOW_SIZE that came from a file, not from the
        # user. The page must NOT treat it as an override: the
        # value comes from the file and the change must land.
        os.environ["SETER_FLOW_SIZE"] = "99"
        status, body = self._get("/api/settings")
        by_key = {s["key"]: s for s in json.loads(body)["settings"]}
        self.assertEqual(by_key["flow_size"]["value"], 50)
        self.assertIs(by_key["flow_size"]["env_locked"], False)
        status, data = self._post(
            "/api/settings", {"key": "flow_size", "value": 75}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(
            (self.tmp / "settings" / "flow-size").read_text(encoding="utf-8"),
            "75\n",
        )

    def test_api_settings_toggle_and_playlist(self):
        status, data = self._post("/api/settings", {"key": "ai", "value": True})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue((self.tmp / "settings" / "ai-enabled").exists())
        status, data = self._post(
            "/api/settings", {"key": "flow_shape", "value": "wave"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(
            (self.tmp / "settings" / "flow-shape").read_text(encoding="utf-8"),
            "wave\n",
        )
        status, data = self._post(
            "/api/settings", {"key": "flow_source", "value": "My Mix"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(
            (self.tmp / "settings" / "flow-source-playlist").read_text(
                encoding="utf-8"
            ),
            "My Mix\n",
        )

    def test_api_playlists_fixture(self):
        fixture = self.tmp / "playlists.txt"
        fixture.write_text(
            "My New Sandwich Recipe\nSeTeR Flow\n", encoding="utf-8"
        )
        os.environ["SETER_MENU_LIST_FILE"] = str(fixture)
        status, body = self._get("/api/playlists")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["available"])
        self.assertEqual(
            data["playlists"], ["My New Sandwich Recipe", "SeTeR Flow"]
        )

    def test_api_playlists_unavailable_without_music(self):
        # No fixture and simulated missing osascript (so the test is
        # deterministic on macOS with Music.app installed too): the page
        # must say so instead of failing, and the settings endpoints
        # still work.
        os.environ.pop("SETER_MENU_LIST_FILE", None)
        with mock.patch.object(
            _page.subprocess,
            "run",
            side_effect=FileNotFoundError("osascript"),
        ):
            status, body = self._get("/api/playlists")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIs(data["available"], False)
        self.assertEqual(data["playlists"], [])
        status, body = self._get("/api/settings")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_api_post_rejects_foreign_host_and_origin(self):
        port = self.server.server_address[1]

        def post_with(path: str, payload: dict, headers: dict) -> tuple[int, dict]:
            req_headers = {"Content-Type": "application/json", **headers}
            req = urllib.request.Request(
                self.base + path,
                data=json.dumps(payload).encode("utf-8"),
                headers=req_headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

        # Allowed same-origin loopback Origin headers.
        for host in (f"127.0.0.1:{port}", f"localhost:{port}"):
            status, data = post_with(
                "/api/action",
                {"action": "nope"},
                {"Host": host, "Origin": f"http://{host}"},
            )
            self.assertEqual(status, 422, host)
            self.assertIn("unknown action", data["error"])

        # Foreign Host, foreign/null/wrong-port Origin, and cross-site fetch.
        bad_cases = [
            ("/api/settings", {"Host": f"evil.example:{port}"}, "forbidden host"),
            ("/api/settings", {"Origin": "https://evil.example"}, "forbidden origin"),
            ("/api/settings", {"Origin": f"http://127.0.0.1:{port + 1}"}, "forbidden origin"),
            ("/api/settings", {"Origin": "null"}, "forbidden origin"),
            ("/api/action", {"Sec-Fetch-Site": "cross-site"}, "cross-site request blocked"),
            ("/api/action", {"Origin": "http://evil.example"}, "forbidden origin"),
        ]
        for path, hdrs, expected_err in bad_cases:
            status, data = post_with(path, {"action": "audit", "key": "ai", "value": True}, hdrs)
            self.assertEqual(status, 403, f"{path} {hdrs}")
            self.assertEqual(data["error"], expected_err)

    def test_api_rejects_bad_requests(self):
        status, data = self._post("/api/settings", {"key": "nonsense", "value": 1})
        self.assertEqual(status, 422)
        self.assertIn("unknown setting", data["error"])
        req = urllib.request.Request(
            self.base + "/api/settings",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self.base + "/nope", timeout=10)
        self.assertEqual(ctx.exception.code, 404)


class OptionsPageCommandTests(unittest.TestCase):
    def test_usage_lists_options_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_sh(["nonsense"], "", Path(tmp))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("options-page [port]", proc.stderr)
        self.assertIn("options-state", proc.stderr)
        self.assertIn("options-set <key> <value>", proc.stderr)

    def test_menu_prints_browser_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_sh(["menu"], "0\n", Path(tmp))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("10) Options in browser", proc.stdout)
            self.assertIn("8) Options", proc.stdout)

    def test_options_page_command_serves(self):
        # End to end: the real command starts the server and
        # prints its URL; the page answers. The server is
        # stopped by terminating the process, like Ctrl-C.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            env = dict(os.environ)
            env["HOME"] = str(tmp)
            env["SETER_AI_DIR"] = str(tmp / "settings")
            env["SETER_STATE_DIR"] = str(tmp / "state")
            env["SETER_OPTIONS_PAGE_PORT"] = str(port)
            proc = subprocess.Popen(
                ["bash", str(RUN_SH), "options-page"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=env,
                # Own process group: terminating the bash parent
                # must also take the python server child, or the
                # child keeps the pipe open and communicate hangs.
                start_new_session=True,
            )
            try:
                body = None
                deadline = time.time() + 15
                while time.time() < deadline:
                    try:
                        with urllib.request.urlopen(
                            f"http://127.0.0.1:{port}/", timeout=2
                        ) as resp:
                            body = resp.read().decode("utf-8")
                        break
                    except OSError:
                        if proc.poll() is not None:
                            break
                        time.sleep(0.2)
                self.assertIsNotNone(body, "server never answered")
                self.assertIn("SeTeR Shuffle — Options", body)
            finally:
                import signal

                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    out, _ = proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
                    out, _ = proc.communicate(timeout=10)
                self.assertIn(f"http://127.0.0.1:{port}/", out)


class OptionsPageStructureTests(unittest.TestCase):
    def test_run_sh_syntax(self):
        proc = subprocess.run(
            ["bash", "-n", str(RUN_SH)], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_schema_keys_match_state_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = _state_via_sh(Path(tmp))
            self.assertEqual(
                [s["key"] for s in state["settings"]],
                [s["key"] for s in _page.SETTINGS_SCHEMA],
            )

    def test_menu_still_offers_all_19(self):
        # Rendered output, not the source: the feat. label is
        # written with escaped quotes in run.sh, so the raw
        # file text does not match what Spencer sees.
        labels = (
            "1) Toggle AI tagging",
            "2) Set AI blend (0.0-1.0)",
            "3) Set AI mood cost (0-10)",
            "4) Set Flow size (10-200 songs)",
            "5) Set Flow pool (0-1000, 0 = no cap)",
            "6) Set Flow source playlist",
            "7) Set Flow target playlist",
            "8) Set artist spacing (1-5)",
            "9) Toggle split collabs",
            '10) Toggle "feat." counts as same artist',
            "11) Set Rediscover size (5-500 songs)",
            "12) Set max per artist (0-10, 0 = no limit)",
            "13) Set Rediscover cooldown (0-90 days, 0 = off)",
            "14) Set stale after (7-365 days)",
            "15) Set probe max age (0-40 hours)",
            "16) Toggle dedupe match (song/id)",
            "17) Cycle Flow shape (arc/rise/fall/wave)",
            "18) Set Flow skip recent (0-90 days, 0 = off)",
            "19) Toggle song overviews for AI tagging",
            "0) Back",
        )
        with tempfile.TemporaryDirectory() as tmp:
            # Main menu 8 = Options submenu, 0 = back, 0 = quit.
            proc = _run_sh(["menu"], "8\n0\n0\n", Path(tmp))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            for label in labels:
                self.assertIn(label, proc.stdout, label)

    def test_menu_overviews_toggle_works_after_load(self):
        # Regression: options_overviews_env_set used to check
        # the VALUE of SETER_AI_OVERVIEWS, which
        # load_persisted_options always exports (0/1) even when
        # the env was never set, so the toggle could never work
        # in a real run.sh invocation (menu choice 19 and
        # options-set alike). It now checks the marker.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proc = _run_sh(["menu"], "8\n19\n0\n0\n", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn(
                "Song overviews for AI tagging are now OFF.", proc.stdout
            )
            self.assertTrue((tmp / "ai-overviews-off").exists())
            proc = _run_sh(["menu"], "8\n19\n0\n0\n", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn(
                "Song overviews for AI tagging are now ON.", proc.stdout
            )
            self.assertFalse((tmp / "ai-overviews-off").exists())

    def test_options_commands_skip_the_lock(self):
        # The lock case is the case "$CMD" block whose *) arm
        # calls acquire_lock; the options commands must be in
        # its skip list (they take no lock, like the menu).
        import re

        lock_cases = re.findall(
            r'case "\$CMD" in\n  ([^)]+)\) ;;',
            RUN_TEXT,
        )
        self.assertTrue(lock_cases)
        skip_lists = [c for c in lock_cases if "acquire_lock" in RUN_TEXT.split(c, 1)[1][:400]]
        self.assertEqual(len(skip_lists), 1)
        for cmd in ("options-page", "options-state", "options-set"):
            self.assertIn(cmd, skip_lists[0], cmd)

    def test_env_var_lists_stay_in_sync(self):
        # options.py is the single source of truth shared by
        # options_page.py and run.sh's options-state/set/overrides.
        from seter_shuffle import options as _opts

        self.assertEqual(set(_opts._MARKER_BY_ENV), set(_page.OPTION_ENV_VARS))
        self.assertEqual(
            len(_page.OPTION_ENV_VARS), len(set(_page.OPTION_ENV_VARS))
        )
        schema_env_vars = {s["env_var"] for s in _page.SETTINGS_SCHEMA}
        self.assertEqual(schema_env_vars, set(_page.OPTION_ENV_VARS))
        self.assertIs(_page.SETTINGS_SCHEMA, _opts.SETTINGS_SCHEMA)
        self.assertIs(_page.OPTION_ENV_VARS, _opts.OPTION_ENV_VARS)


if __name__ == "__main__":
    unittest.main()
