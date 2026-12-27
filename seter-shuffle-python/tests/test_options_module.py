"""Direct unit tests for seter_shuffle.options."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle import options

ROOT = Path(__file__).resolve().parents[1]


class OptionsValidationTests(unittest.TestCase):
    def test_validate_number(self):
        self.assertEqual(options.validate_number("007", 0, 10), (0, "7"))
        self.assertEqual(options.validate_number("0", 0, 10), (0, "0"))
        self.assertEqual(options.validate_number("10000", 0, 10000), (0, "10000"))
        self.assertEqual(options.validate_number("999999", 0, 10000), (1, ""))
        self.assertEqual(options.validate_number("11", 0, 10), (1, ""))
        self.assertEqual(options.validate_number("abc", 0, 10), (2, ""))
        self.assertEqual(options.validate_number("-1", 0, 10), (2, ""))

    def test_validate_blend(self):
        self.assertEqual(options.validate_blend("0.6"), (0, "0.6"))
        self.assertEqual(options.validate_blend("1.00"), (0, "1"))
        self.assertEqual(options.validate_blend("0"), (0, "0"))
        self.assertEqual(options.validate_blend("1.01"), (1, ""))
        self.assertEqual(options.validate_blend("2"), (1, ""))
        self.assertEqual(options.validate_blend("0."), (2, ""))
        self.assertEqual(options.validate_blend("1.2.3"), (2, ""))
        self.assertEqual(options.validate_blend("x"), (2, ""))


class OptionsStateAndSetTests(unittest.TestCase):
    def test_defaults_and_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = {"SETER_AI_DIR": tmp, "HOME": tmp}
            state = {e["key"]: e for e in options.state_dict(base, env)["settings"]}
            self.assertEqual(len(state), 25)
            self.assertFalse(state["ai"]["value"])
            self.assertTrue(state["ai_overviews"]["value"])
            self.assertEqual(state["ai_blend"]["value"], 0.6)
            self.assertEqual(state["flow_source"]["value"], "library")
            self.assertEqual(state["flow_target"]["value"], "SeTeR Flow")

            rc, msg = options.set_option("ai", "on", base, env)
            self.assertEqual((rc, msg), (0, "OK AI tagging is now ON."))
            rc, msg = options.set_option("ai_overviews", "off", base, env)
            self.assertEqual(rc, 0)
            rc, msg = options.set_option("ai_blend", "1.00", base, env)
            self.assertEqual((rc, msg), (0, "OK AI blend is now 1."))
            rc, msg = options.set_option("flow_size", "75", base, env)
            self.assertEqual((rc, msg), (0, "OK Flow size is now 75 songs."))
            rc, msg = options.set_option("flow_source", "LIBRARY", base, env)
            self.assertEqual(rc, 0)
            rc, msg = options.set_option("flow_target", 'My "Best" Mix', base, env)
            self.assertEqual(rc, 0)
            rc, msg = options.set_option("flow_shape", "WAVE", base, env)
            self.assertEqual((rc, msg), (0, "OK Flow shape is now wave."))
            rc, msg = options.set_option("unknown_key", "1", base, env)
            self.assertEqual(rc, 1)
            self.assertIn("unknown setting", msg)

            after = {e["key"]: e for e in options.state_dict(base, env)["settings"]}
            self.assertTrue(after["ai"]["value"])
            self.assertFalse(after["ai_overviews"]["value"])
            self.assertEqual(after["ai_blend"]["value"], 1)
            self.assertEqual(after["flow_size"]["value"], 75)
            self.assertEqual(after["flow_source"]["value"], "library")
            self.assertEqual(after["flow_target"]["value"], 'My "Best" Mix')
            self.assertEqual(after["flow_shape"]["value"], "wave")

    def test_env_locks_and_overrides_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = {
                "SETER_AI_DIR": tmp,
                "HOME": tmp,
                "SETER_AI": "1",
                "SETER_FLOW_SIZE": "80",
                "OPTIONS_FLOW_SIZE_ENV_SET": "1",
                "SETER_FLOW_TARGET": "NotLockedWithoutMarker",
                "SETER_PROBE_MAX_AGE_HOURS": "12",
            }
            ov = options.overrides_dict(env)
            self.assertEqual(
                ov,
                {
                    "SETER_AI": "1",
                    "SETER_FLOW_SIZE": "80",
                    "SETER_PROBE_MAX_AGE_HOURS": "12",
                },
            )
            rc, msg = options.set_option("flow_size", "50", base, env)
            self.assertEqual(rc, 1)
            self.assertIn("SETER_FLOW_SIZE=80", msg)

    def test_cli_entrypoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"SETER_AI_DIR": tmp, "HOME": tmp, "PATH": "/usr/bin:/bin"}
            proc = subprocess.run(
                [sys.executable, "-m", "seter_shuffle.options", "state"],
                capture_output=True,
                text=True,
                env=env,
                cwd=ROOT,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(len(data["settings"]), 25)

            proc = subprocess.run(
                [sys.executable, "-m", "seter_shuffle.options", "overrides"],
                capture_output=True,
                text=True,
                env={**env, "SETER_AI": "0"},
                cwd=ROOT,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), {"SETER_AI": "0"})


    def test_new_complete_options_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = {"SETER_AI_DIR": tmp, "HOME": tmp}
            rc, msg = options.set_option("ai_batch_size", "15", base, env)
            self.assertEqual((rc, msg), (0, "OK AI batch size is now 15 songs."))
            rc, msg = options.set_option("shuffle_size", "10000", base, env)
            self.assertEqual((rc, msg), (0, "OK Shuffle size is now 10000 songs."))
            rc, msg = options.set_option("rediscover_max", "750", base, env)
            self.assertEqual((rc, msg), (0, "OK Rediscover max is now 750 songs."))
            rc, msg = options.set_option("sync_bar", "off", base, env)
            self.assertEqual((rc, msg), (0, "OK Post-daily sync bar is now OFF."))
            rc, msg = options.set_option("daily_selfheal", "off", base, env)
            self.assertEqual((rc, msg), (0, "OK Daily job self-heal is now OFF."))
            rc, msg = options.set_option("sync_timeout", "1800", base, env)
            self.assertEqual((rc, msg), (0, "OK Sync bar timeout is now 1800 seconds."))

            after = {e["key"]: e for e in options.state_dict(base, env)["settings"]}
            self.assertEqual(after["ai_batch_size"]["value"], 15)
            self.assertEqual(after["shuffle_size"]["value"], 10000)
            self.assertEqual(after["rediscover_max"]["value"], 750)
            self.assertFalse(after["sync_bar"]["value"])
            self.assertFalse(after["daily_selfheal"]["value"])
            self.assertEqual(after["sync_timeout"]["value"], 1800)

            # Inverted env var SETER_NO_SYNC_BAR=1 forces sync_bar OFF and locked.
            locked_env = {
                **env,
                "SETER_NO_SYNC_BAR": "1",
                "OPTIONS_NO_SYNC_BAR_ENV_SET": "1",
            }
            locked = {
                e["key"]: e for e in options.state_dict(base, locked_env)["settings"]
            }
            self.assertFalse(locked["sync_bar"]["value"])
            self.assertTrue(locked["sync_bar"]["env_locked"])
            rc, msg = options.set_option("sync_bar", "on", base, locked_env)
            self.assertEqual(rc, 1)
            self.assertIn("SETER_NO_SYNC_BAR=1", msg)

    def test_flow_shape_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            options.set_option("flow_shape", "wave", base, {"SETER_AI_DIR": tmp})
            # Valid env override wins over persisted file (case-insensitive).
            self.assertEqual(
                options.get_option_value(
                    "flow_shape", base, {"SETER_FLOW_SHAPE": "RISE"}
                ),
                "rise",
            )
            # Non-empty invalid env override falls back to default ("arc").
            self.assertEqual(
                options.get_option_value(
                    "flow_shape", base, {"SETER_FLOW_SHAPE": "zigzag"}
                ),
                "arc",
            )
            # Empty/whitespace env override falls back to persisted file.
            self.assertEqual(
                options.get_option_value(
                    "flow_shape", base, {"SETER_FLOW_SHAPE": "  "}
                ),
                "wave",
            )
            # Locked state includes env override value in state_dict.
            locked_env = {
                "SETER_AI_DIR": tmp,
                "SETER_FLOW_SHAPE": "fall",
                "OPTIONS_FLOW_SHAPE_ENV_SET": "1",
            }
            state = {e["key"]: e for e in options.state_dict(base, locked_env)["settings"]}
            self.assertEqual(state["flow_shape"]["value"], "fall")
            self.assertTrue(state["flow_shape"]["env_locked"])


if __name__ == "__main__":
    unittest.main()
