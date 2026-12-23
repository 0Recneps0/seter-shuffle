"""Rediscover picks explain themselves (2026-12-21 experimental).

rediscover-preview printed each pick as bare "artist - title", so a
surprising pick could not be checked against the scoring: was it
never played, favorited, forgotten for years, or dragged down by
skips and still picked? Each printed pick now carries the exact
factors its weight was built from (rediscover_reason), in the
preview and in the plain command's log alike. Caps are named when
they bind (10 plays, 5x stale_days forgotten), a middle rating
that moves no weight gets no clause, and a played song with no
play date dates from when it was added, said out loud, because
that is the date its forgotten multiplier used. Print-only: no
pick, order, or file changes.

Paired fix in the same preview path: a blank artist/title printed
as "1.  - ", unidentifiable in the log; it now falls back to
"unknown artist" and the persistent ID. A negative preview count
also sliced from the end and overclaimed the remainder; it now
clamps to showing none.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from seter_shuffle.cli import _preview_lines
from seter_shuffle.rediscover import rediscover_reason
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track, track_from_dict

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _track(pid: str, **fields: object) -> Track:
    record = {
        "persistent_id": pid,
        "name": f"Song {pid}",
        "artist": "Artist",
        "played_count": 0,
    }
    record.update(fields)
    return track_from_dict(record)


class RediscoverReasonTests(unittest.TestCase):
    def test_played_favorited_high_rated_caps_named(self):
        track = _track(
            "T1", played_count=30, favorited=True, rating=100,
            played_date="2025-01-01T00:00:00Z",
        )
        self.assertEqual(
            rediscover_reason(track, NOW, Settings()),
            "forgotten 365d [forgotten weight capped], "
            "30 plays [capped at 10], favorited, 4-5 stars",
        )

    def test_never_played_dates_from_added(self):
        track = _track("T1", date_added="2025-10-01T00:00:00Z")
        self.assertEqual(
            rediscover_reason(track, NOW, Settings()),
            "never played, added 92d ago",
        )

    def test_never_played_no_date(self):
        self.assertEqual(
            rediscover_reason(_track("T1"), NOW, Settings()),
            "never played, no add date",
        )

    def test_played_without_play_date_says_so(self):
        # The weight's forgotten multiplier used the add date; the
        # reason must not dress that up as a last-play gap.
        track = _track(
            "T1", played_count=3, date_added="2025-07-01T00:00:00Z",
        )
        self.assertEqual(
            rediscover_reason(track, NOW, Settings()),
            "no play date, added 184d ago, 3 plays",
        )

    def test_low_rating_and_skips_are_named(self):
        track = _track(
            "T1", played_count=1, rating=40, skipped_count=1,
            played_date="2025-11-01T00:00:00Z",
        )
        self.assertEqual(
            rediscover_reason(track, NOW, Settings()),
            "forgotten 61d, 1 play, 1-2 stars, 1 skip",
        )

    def test_middle_rating_moves_nothing_and_gets_no_clause(self):
        track = _track(
            "T1", played_count=2, rating=60, skipped_count=2,
            played_date="2025-11-01T00:00:00Z",
        )
        self.assertEqual(
            rediscover_reason(track, NOW, Settings()),
            "forgotten 61d, 2 plays, 2 skips",
        )

    def test_forgotten_cap_follows_stale_days_setting(self):
        track = _track(
            "T1", played_count=2, played_date="2025-11-01T00:00:00Z",
        )
        # 61 days is under the default 300-day cap but over a
        # 7-day stale window's 35-day cap.
        self.assertNotIn(
            "capped", rediscover_reason(track, NOW, Settings())
        )
        self.assertIn(
            "[forgotten weight capped]",
            rediscover_reason(track, NOW, Settings(stale_days=7)),
        )


class PreviewLineTests(unittest.TestCase):
    def test_blank_artist_and_title_stay_identifiable(self):
        track = _track("XYZ", artist="", name="")
        self.assertEqual(
            _preview_lines([track], None, 25),
            ["1. unknown artist - (untitled, id XYZ)"],
        )

    def test_negative_show_clamps_to_none(self):
        tracks = [_track("A"), _track("B")]
        self.assertEqual(
            _preview_lines(tracks, None, -1), ["... and 2 more"]
        )

    def test_annotation_prints_after_title(self):
        track = _track("A", artist="Noor", name="Quiet Room")
        self.assertEqual(
            _preview_lines([track], None, 25, ["never played, no add date"]),
            ["1. Noor - Quiet Room (never played, no add date)"],
        )


class RediscoverReasonCliTests(unittest.TestCase):
    def _dump(self, tmp: str) -> Path:
        tracks = [
            {
                "persistent_id": "OLD", "name": "Slow Burn",
                "artist": "The Wanderers", "played_count": 30,
                "played_date": "2020-01-01T00:00:00Z",
                "date_added": "2019-01-01T00:00:00Z",
                "favorited": True, "rating": 100,
            },
            {
                "persistent_id": "NEW", "name": "Quiet Room",
                "artist": "Noor", "played_count": 0,
                "date_added": "2020-01-01T00:00:00Z",
            },
        ]
        path = Path(tmp) / "library.json"
        path.write_text(json.dumps({"tracks": tracks}), encoding="utf-8")
        return path

    def test_preview_prints_a_reason_per_pick(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [
                    sys.executable, "-m", "seter_shuffle.cli",
                    "rediscover-preview", "--library", str(self._dump(tmp)),
                    "--seed", "42", "--rediscover-min", "2",
                    "--rediscover-max", "2",
                ],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "Slow Burn (forgotten ", result.stdout
        )
        self.assertIn(
            "30 plays [capped at 10], favorited, 4-5 stars)",
            result.stdout,
        )
        self.assertIn("Quiet Room (never played, added ", result.stdout)
        self.assertIn("d ago [forgotten weight capped])", result.stdout)


if __name__ == "__main__":
    unittest.main()
