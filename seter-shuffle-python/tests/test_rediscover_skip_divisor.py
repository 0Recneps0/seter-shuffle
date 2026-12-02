"""Rediscover's skip divisor is halved: 1 + skips / 2 (2026-12-01 experimental).

One skip used to halve a song's weight (divided by 1 + skips), a steep
price for what is often an accidental tap or a mood skip, and it stacked
against the favorited/rating boosts the song had already earned. The
eligibility rule already excludes genuinely skip-heavy songs (3+ skips
AND more skips than plays), so the divisor only has to rank the songs
that survive that cut. The penalty still grows with every skip, it is
just half as steep: 1 skip costs a third of the weight instead of half,
2 skips cost half instead of two thirds.

Measured here before the fix, in a 50/50 pool of never-skipped vs
skipped songs (all played 5 times, equally forgotten, 30 picks, 20
seeds): once-skipped songs took 207 of 600 picks (34.5%), twice-skipped
167 of 600 (27.8%). After the fix the same pools give 40% and 33.3%
expected shares. No eligibility, history, cap, or ordering rule changes.
"""

import random
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seter_shuffle.rediscover import pick_rediscover, rediscover_weight
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

NOW = datetime(2026, 10, 28, tzinfo=timezone.utc)
LONG_AGO = NOW - timedelta(days=1095)


def _track(pid: str, skips: int, plays: int = 5) -> Track:
    return Track(
        persistent_id=pid,
        name=f"Song {pid}",
        artist=f"Artist {pid}",
        genre="Pop",
        bpm=120,
        year=2020,
        played_count=plays,
        played_date=LONG_AGO if plays > 0 else None,
        date_added=LONG_AGO,
        skipped_count=skips,
    )


def _settings(target: int = 30) -> Settings:
    # Target exactly `target` for a 100-track pool: 100% of the
    # library, clamped to the same min and max.
    return Settings(
        rediscover_percent=100,
        rediscover_min=target,
        rediscover_max=target,
    )


def _skipped_share(skips: int, seeds: range = range(20)) -> int:
    pool = [_track(f"A{i:03d}", 0) for i in range(50)]
    pool += [_track(f"B{i:03d}", skips) for i in range(50)]
    total = 0
    for seed in seeds:
        picks, _candidates, _target = pick_rediscover(
            pool, NOW, _settings(), rng=random.Random(seed)
        )
        total += sum(1 for t in picks if t.skipped_count == skips)
    return total


class SkipDivisorTests(unittest.TestCase):
    def test_divisor_is_one_plus_half_skips(self):
        # 10 plays, so even 8 skips stays eligible (8 < 10 plays):
        # base 6.0 x forgotten capped at 5 = 30.0, divided by
        # 1 + skips / 2: 0 -> 30.0, 1 -> 20.0, 2 -> 15.0,
        # 3 -> 12.0, 8 -> 6.0. The old divisor (1 + skips) gave
        # 15.0, 10.0, 7.5, 3.33 for 1, 2, 3, 8 skips.
        cases = {0: 30.0, 1: 30.0 / 1.5, 2: 30.0 / 2, 3: 30.0 / 2.5, 8: 30.0 / 5}
        for skips, expected in cases.items():
            with self.subTest(skips=skips):
                self.assertAlmostEqual(
                    rediscover_weight(_track("s", skips, plays=10), NOW, Settings()),
                    expected,
                )

    def test_penalty_still_grows_with_skips(self):
        # The softening is not a free pass: every extra skip still
        # lowers the weight, so the ranking by skip count is unchanged.
        # 10 plays keeps all 0..8 skips eligible (8 < 10).
        weights = [
            rediscover_weight(_track(f"s{i}", i, plays=10), NOW, Settings())
            for i in range(9)
        ]
        for earlier, later in zip(weights, weights[1:]):
            self.assertGreater(earlier, later)

    def test_skip_heavy_still_excluded(self):
        # Eligibility is untouched: 3+ skips AND more skips than
        # plays is still weight 0.0, whatever the new divisor says.
        heavy = _track("h", 4, plays=1)
        self.assertEqual(rediscover_weight(heavy, NOW, Settings()), 0.0)

    def test_once_skipped_share_rises(self):
        # 50 never-skipped (17.5) vs 50 once-skipped (11.67), 30
        # picks x 20 seeds: expected share 11.67 / 29.17 = 40%
        # (~240 of 600). The old divisor took 207 of 600 (34.5%).
        total = _skipped_share(1)
        self.assertGreaterEqual(total, 210)
        self.assertLessEqual(total, 270)

    def test_twice_skipped_share_rises(self):
        # 50 never-skipped (17.5) vs 50 twice-skipped (8.75), 30
        # picks x 20 seeds: expected share 8.75 / 26.25 = 33.3%
        # (~200 of 600). The old divisor took 167 of 600 (27.8%).
        total = _skipped_share(2)
        self.assertGreaterEqual(total, 170)
        self.assertLessEqual(total, 230)

    def test_boosted_song_keeps_its_boost_after_one_skip(self):
        # A favorited 4-5-star song skipped once: 3.5 x 3 x 2 / 1.5
        # x 5 = 70.0. Under the old divisor it was 52.5, so a single
        # skip used to eat more than the rating boost was worth.
        loved = _track("l", 1, plays=10)
        loved = Track(**{**loved.__dict__, "favorited": True, "rating": 100})
        self.assertAlmostEqual(
            rediscover_weight(loved, NOW, Settings()), 6.0 * 3 * 2 / 1.5 * 5
        )


if __name__ == "__main__":
    unittest.main()
