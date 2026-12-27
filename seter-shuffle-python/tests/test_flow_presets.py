"""Unit tests for seter_shuffle.presets (Flow preset profiles)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seter_shuffle import options, presets
from seter_shuffle.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


class FlowPresetsTests(unittest.TestCase):
    def test_builtin_presets_and_allowed_keys(self):
        self.assertEqual(
            set(presets.BUILTIN_PRESETS.keys()),
            {"Morning Walk", "Late Night", "Workout"},
        )
        self.assertEqual(
            presets.ALLOWED_PRESET_KEYS,
            frozenset(
                {
                    "flow_shape",
                    "flow_size",
                    "flow_pool",
                    "ai_mood_cost",
                    "ai_blend",
                    "flow_skip_recent",
                    "artist_spacing",
                }
            ),
        )
        for name, vals in presets.BUILTIN_PRESETS.items():
            self.assertTrue(set(vals).issubset(presets.ALLOWED_PRESET_KEYS), name)

    def test_disallowed_keys_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            rc, msg = presets.save_preset(
                "Bad",
                {"flow_target": "Some Playlist", "flow_shape": "rise"},
                ai_dir=ai_dir,
            )
            self.assertEqual(rc, 1)
            self.assertIn("disallowed preset key", msg)
            self.assertFalse((ai_dir / "flow-presets.json").exists())

    def test_save_activate_second_activate_and_restore_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            env = {"SETER_AI_DIR": tmp, "HOME": tmp}
            # Configure user baseline options
            options.set_option("flow_shape", "arc", ai_dir, env)
            options.set_option("flow_size", "60", ai_dir, env)
            options.set_option("flow_target", "My Custom Flow", ai_dir, env)

            # Saving current options as a preset must NOT alter disk option files
            rc, msg = presets.save_preset("My Baseline Copy", ai_dir=ai_dir, env=env)
            self.assertEqual(rc, 0, msg)
            self.assertEqual(options.get_option_value("flow_size", ai_dir, env), 60)

            # Activate Morning Walk -> captures baseline once and applies preset
            rc, msg = presets.activate_preset("Morning Walk", ai_dir=ai_dir, env=env)
            self.assertEqual(rc, 0, msg)
            self.assertEqual(options.get_option_value("flow_shape", ai_dir, env), "rise")
            self.assertEqual(options.get_option_value("flow_size", ai_dir, env), 35)
            self.assertEqual(options.get_option_value("flow_skip_recent", ai_dir, env), 7)
            # Unrelated option flow_target is never touched
            self.assertEqual(
                options.get_option_value("flow_target", ai_dir, env), "My Custom Flow"
            )

            # Activating another preset must NOT overwrite the original baseline!
            rc, msg = presets.activate_preset("Workout", ai_dir=ai_dir, env=env)
            self.assertEqual(rc, 0, msg)
            self.assertEqual(options.get_option_value("flow_shape", ai_dir, env), "wave")
            self.assertEqual(options.get_option_value("flow_size", ai_dir, env), 50)
            store = presets.load_presets_store(ai_dir, env)
            self.assertEqual(store["active"], "Workout")
            self.assertEqual(store["baseline"]["flow_shape"], "arc")
            self.assertEqual(store["baseline"]["flow_size"], 60)

            # Restoring baseline brings back arc / 60 and clears active
            rc, msg = presets.restore_baseline(ai_dir=ai_dir, env=env)
            self.assertEqual(rc, 0, msg)
            self.assertEqual(options.get_option_value("flow_shape", ai_dir, env), "arc")
            self.assertEqual(options.get_option_value("flow_size", ai_dir, env), 60)
            store_after = presets.load_presets_store(ai_dir, env)
            self.assertIsNone(store_after["active"])
            self.assertIsNone(store_after["baseline"])

    def test_activate_respects_env_locks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            env = {
                "SETER_AI_DIR": tmp,
                "HOME": tmp,
                "SETER_FLOW_SHAPE": "fall",
                "OPTIONS_FLOW_SHAPE_ENV_SET": "1",
            }
            rc, msg = presets.activate_preset("Morning Walk", ai_dir=ai_dir, env=env)
            self.assertEqual(rc, 0, msg)
            self.assertIn("Skipped env-locked", msg)
            self.assertFalse((ai_dir / "flow-shape").exists())
            self.assertEqual(options.get_option_value("flow_size", ai_dir, env), 35)

    def test_resolve_preset_overrides_and_in_memory_settings_leave_disk_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            env = {"SETER_AI_DIR": tmp, "HOME": tmp}
            rc, _ = presets.save_preset(
                "Focus Pool",
                {"flow_pool": 180, "flow_skip_recent": 10, "ai_blend": 0.8},
                ai_dir=ai_dir,
                env=env,
            )
            self.assertEqual(rc, 0)
            overrides = presets.resolve_preset_overrides("focus pool", ai_dir=ai_dir)
            self.assertEqual(
                overrides,
                {
                    "flow_pool_max": 180,
                    "flow_skip_recent_days": 10,
                    "ai_blend": 0.8,
                },
            )
            updated = presets.apply_preset_to_settings(
                Settings(), "Focus Pool", ai_dir=ai_dir
            )
            self.assertEqual(updated.flow_pool_max, 180)
            self.assertEqual(updated.flow_skip_recent_days, 10)
            self.assertEqual(updated.ai_blend, 0.8)
            # Disk option files were never written
            self.assertFalse((ai_dir / "flow-pool-max").exists())

    def test_delete_protects_builtin_and_deletes_custom(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            rc, msg = presets.delete_preset("Late Night", ai_dir=ai_dir)
            self.assertEqual(rc, 1)
            self.assertIn("built-in", msg)

            presets.save_preset("Temp", {"flow_size": 25}, ai_dir=ai_dir)
            rc, msg = presets.delete_preset("Temp", ai_dir=ai_dir)
            self.assertEqual(rc, 0, msg)
            names = [p["name"] for p in presets.list_presets(ai_dir)["presets"]]
            self.assertNotIn("Temp", names)

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp, "SETER_AI_DIR": tmp, "PATH": "/usr/bin:/bin"}
            for argv in (
                ["list", "--json"],
                ["--json", "list"],
                ["show", "Morning Walk"],
                ["show", "Morning Walk", "--json"],
                ["--json", "show", "Morning Walk"],
                ["--ai-dir", tmp, "save", "Roadtrip", "--json"],
                ["activate", "Late Night"],
                ["baseline"],
                ["delete", "Roadtrip", "--ai-dir", tmp],
            ):
                proc = subprocess.run(
                    [sys.executable, "-m", "seter_shuffle.presets", *argv],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    env=env,
                )
                self.assertEqual(proc.returncode, 0, f"{argv}: {proc.stderr} {proc.stdout}")

            parser = presets.build_parser()
            ns1 = parser.parse_args(["--ai-dir", "/tmp/a", "save", "foo", "--json"])
            self.assertEqual(ns1.ai_dir, "/tmp/a")
            self.assertTrue(ns1.json)
            ns2 = parser.parse_args(["--json", "list", "--ai-dir", "/tmp/b"])
            self.assertEqual(ns2.ai_dir, "/tmp/b")
            self.assertTrue(ns2.json)
            ns3 = parser.parse_args(["list"])
            self.assertIsNone(ns3.ai_dir)
            self.assertFalse(ns3.json)

            data = json.loads(
                subprocess.run(
                    [sys.executable, "-m", "seter_shuffle.presets", "list", "--json"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    env=env,
                ).stdout
            )
            self.assertIsNone(data["active"])
            self.assertFalse(data["has_baseline"])


if __name__ == "__main__":
    unittest.main()
