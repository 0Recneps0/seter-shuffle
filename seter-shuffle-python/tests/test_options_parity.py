"""Parity guard keeping options_page.py, run.sh, and Settings in sync.

options_state(), options_set(), and options_page_overrides_json() in
run.sh delegate to seter_shuffle.options (the terminal menu's shell
helpers still live in run.sh). This test fails loudly if an option
env var or schema default drifts between options_page.py, options.py,
run.sh, and settings.Settings.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from seter_shuffle import options_page
from seter_shuffle.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


class OptionsParityTests(unittest.TestCase):
    def test_schema_env_vars_match_option_env_vars(self):
        schema_vars = [entry["env_var"] for entry in options_page.SETTINGS_SCHEMA]
        self.assertEqual(len(schema_vars), len(set(schema_vars)))
        self.assertEqual(set(schema_vars), set(options_page.OPTION_ENV_VARS))

    def test_run_sh_delegates_to_options_module(self):
        from seter_shuffle import options

        text = (ROOT / "run.sh").read_text(encoding="utf-8")
        self.assertIn("seter_shuffle.options state", text)
        self.assertIn("seter_shuffle.options set", text)
        self.assertIn("seter_shuffle.options overrides", text)
        self.assertEqual(
            set(options._MARKER_BY_ENV), set(options_page.OPTION_ENV_VARS)
        )

    def test_schema_defaults_align_with_settings_dataclass(self):
        defaults = Settings()
        by_key = {entry["key"]: entry for entry in options_page.SETTINGS_SCHEMA}
        mapping = {
            "ai": "ai_enabled",
            "ai_overviews": "ai_overviews",
            "ai_blend": "ai_blend",
            "ai_mood_cost": "ai_mood_cost",
            "ai_batch_size": "ai_batch_size",
            "flow_size": "flow_size",
            "flow_pool": "flow_pool_max",
            "flow_shape": "flow_shape",
            "flow_skip_recent": "flow_skip_recent_days",
            "artist_spacing": "artist_spacing",
            "rediscover_max": "rediscover_max",
            "rediscover_max_per_artist": "rediscover_max_per_artist",
            "rediscover_cooldown": "rediscover_cooldown_days",
            "rediscover_stale": "stale_days",
            "featuring": "featuring_is_same_artist",
            "split_collabs": "split_collabs",
        }
        for schema_key, attr in mapping.items():
            self.assertIn(schema_key, by_key, f"unknown schema key: {schema_key}")
            self.assertEqual(
                by_key[schema_key]["default"],
                getattr(defaults, attr),
                f"default mismatch for {schema_key} vs Settings.{attr}",
            )

    def test_song_features_facade_exports_all_submodules(self):
        from seter_shuffle import song_features

        for name in song_features.__all__:
            self.assertTrue(
                hasattr(song_features, name),
                f"song_features.__all__ lists missing attribute {name}",
            )


if __name__ == "__main__":
    unittest.main()
