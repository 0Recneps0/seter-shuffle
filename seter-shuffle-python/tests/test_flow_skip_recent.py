"""Tests for the 2026-12-03 Flow skip-recent setting.

Flow used to pick from every eligible song, so a run could replay
songs he had just heard that morning. With
Settings.flow_skip_recent_days > 0, songs played within that many
days are left out of the pool: the Flow set is fresh, not a replay
of the last listen. 0 (the default) keeps the old behaviour exactly.

The tests pin: the exclusion window and its boundary (a song played
exactly N days ago is kept, one played N-1 days ago is not), songs
with no played date are never skipped, a future played date counts
as played today, the fallback when the skip would empty the pool
(the full eligible set is used, with a stderr warning, instead of
failing the run), the eligible count reflecting the filter, and the
CLI flag / env / flag-wins-over-env / garbage-env rules. No test
here touches Music or the network. Standard library only.
"""

from __future__ import annotations

import io
import os
import random
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seter_shuffle.cli import _settings_from, build_parser
from seter_shuffle.flow import prepare_flow
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def _track(i: int, played_days_ago: int | float | None) -> Track:
    # BPM 110, genre rock, 5 plays, rating 60: energy 63 on the
    # BPM path, exact and identical for every track, so the tests
    # measure membership, not the walk.
    played = None
    if played_days_ago is not None:
        played = NOW - timedelta(days=played_days_ago)
    return Track(
        persistent_id=f"t{i}",
        name=f"s{i}",
        artist=f"artist{i}",
        album="",
        genre="rock",
        bpm=110.0,
        played_count=5,
        rating=60,
        favorited=False,
        enabled=True,
        disliked=False,
        skipped_count=0,
        played_date=played,
        date_added=None,
        year=2020,
    )


def _library(days: list[int | float | None]) -> list[Track]:
    return [_track(i, d) for i, d in enumerate(days)]


def _ids(tracks: list[Track]) -> list[str]:
    return [t.persistent_id for t in tracks]


class FlowSkipRecentTests(unittest.TestCase):
    def test_off_by_default_keeps_recent(self):
        # The default (0) is the old behaviour: every eligible
        # song can be picked, including one played today.
        ordered, _energies, eligible = prepare_flow(
            _library([0, 1, 30, None]),
            Settings(),
            rng=random.Random(1),
            now=NOW,
        )
        self.assertEqual(_ids(ordered), ["t0", "t1", "t2", "t3"])
        self.assertEqual(eligible, 4)

    def test_skips_played_within_window_and_keeps_the_rest(self):
        # Skip 7: played 0, 1, 6 days ago are out; played exactly
        # 7 days ago is in (the window is "within the last 7
        # days": 0..6 days ago), and 30 days ago and never played
        # are in.
        ordered, _energies, eligible = prepare_flow(
            _library([0, 1, 6, 7, 30, None]),
            Settings(flow_skip_recent_days=7, flow_pool_max=0),
            rng=random.Random(1),
            now=NOW,
        )
        self.assertEqual(_ids(ordered), ["t3", "t4", "t5"])
        self.assertEqual(eligible, 3)

    def test_one_day_means_only_today_is_skipped(self):
        ordered, _energies, eligible = prepare_flow(
            _library([0, 1, 2, None]),
            Settings(flow_skip_recent_days=1, flow_pool_max=0),
            rng=random.Random(1),
            now=NOW,
        )
        self.assertEqual(_ids(ordered), ["t1", "t2", "t3"])
        self.assertEqual(eligible, 3)

    def test_future_played_date_counts_as_today(self):
        # A played date an hour past "now" (the dump labels local
        # wall-clock time as UTC, so a DST skew can do this) is
        # treated as played today, not as "not played recently".
        ordered, _energies, eligible = prepare_flow(
            _library([-1, 30]),
            Settings(flow_skip_recent_days=7, flow_pool_max=0),
            rng=random.Random(1),
            now=NOW,
        )
        self.assertEqual(_ids(ordered), ["t1"])
        self.assertEqual(eligible, 1)

    def test_all_recent_falls_back_to_full_set_with_warning(self):
        # Everything was played yesterday and the skip is 7 days:
        # failing the run would leave him with no Flow set at
        # all, so the full eligible set is used instead, and the
        # warning says so on stderr.
        err = io.StringIO()
        with redirect_stderr(err):
            ordered, _energies, eligible = prepare_flow(
                _library([1, 1, 2]),
                Settings(flow_skip_recent_days=7, flow_pool_max=0),
                rng=random.Random(1),
                now=NOW,
            )
        self.assertEqual(_ids(ordered), ["t0", "t1", "t2"])
        self.assertEqual(eligible, 3)
        self.assertIn("skip-recent", err.getvalue())
        self.assertIn("7 days", err.getvalue())

    def test_fallback_never_resurrects_disabled_or_disliked(self):
        # The fallback is the eligible set (enabled, not
        # disliked), not the whole library: a disabled song and a
        # disliked song stay out even when the skip empties the pool.
        tracks = _library([1, 1, 1])
        tracks[1].enabled = False
        tracks[2].disliked = True
        err = io.StringIO()
        with redirect_stderr(err):
            ordered, _energies, eligible = prepare_flow(
                tracks,
                Settings(flow_skip_recent_days=7, flow_pool_max=0),
                rng=random.Random(1),
                now=NOW,
            )
        self.assertEqual(_ids(ordered), ["t0"])
        self.assertEqual(eligible, 1)
        self.assertIn("skip-recent", err.getvalue())

    def test_skip_does_not_change_energies_or_order_of_survivors(self):
        # The skip is a filter, not a score: the survivors keep
        # their energies and their walk order.
        _, energies_with, _ = prepare_flow(
            _library([0, 30, 60]),
            Settings(flow_skip_recent_days=7, flow_pool_max=0),
            rng=random.Random(1),
            now=NOW,
        )
        _, energies_without, _ = prepare_flow(
            _library([30, 60]),
            Settings(flow_pool_max=0),
            rng=random.Random(1),
            now=NOW,
        )
        self.assertEqual(energies_with, energies_without)
        self.assertEqual(energies_with, [63, 63])


class FlowSkipRecentCliTests(unittest.TestCase):
    def _settings(self, argv, env=None):
        with mock.patch.dict(os.environ, env or {}, clear=False):
            args = build_parser().parse_args(argv)
            return _settings_from(args)

    def test_flag_sets_skip_recent(self):
        settings = self._settings(
            ["flow", "--library", "x", "--flow-skip-recent-days", "7"]
        )
        self.assertEqual(settings.flow_skip_recent_days, 7)

    def test_env_sets_skip_recent(self):
        settings = self._settings(
            ["flow", "--library", "x"],
            {"SETER_FLOW_SKIP_RECENT_DAYS": "14"},
        )
        self.assertEqual(settings.flow_skip_recent_days, 14)

    def test_flag_wins_over_env(self):
        settings = self._settings(
            ["flow", "--library", "x", "--flow-skip-recent-days", "3"],
            {"SETER_FLOW_SKIP_RECENT_DAYS": "14"},
        )
        self.assertEqual(settings.flow_skip_recent_days, 3)

    def test_garbage_env_reads_as_default(self):
        settings = self._settings(
            ["flow", "--library", "x"],
            {"SETER_FLOW_SKIP_RECENT_DAYS": "many"},
        )
        self.assertEqual(settings.flow_skip_recent_days, 0)

    def test_out_of_range_env_clamps(self):
        high = self._settings(
            ["flow", "--library", "x"],
            {"SETER_FLOW_SKIP_RECENT_DAYS": "500"},
        )
        self.assertEqual(high.flow_skip_recent_days, 90)
        low = self._settings(
            ["flow", "--library", "x"],
            {"SETER_FLOW_SKIP_RECENT_DAYS": "-3"},
        )
        self.assertEqual(low.flow_skip_recent_days, 0)


if __name__ == "__main__":
    unittest.main()
