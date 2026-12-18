"""Rediscover caps songs per album too (2026-12-17 experimental).

The artist cap alone could not stop one soundtrack or compilation
flooding the picks: its tracks all name different artists, so every
one passed the cap. The album cap shares the artist cap's number
(and its 0 = no limit), blank album tags never count against each
other, and the caps still relax before the cooldown does, so a
small pool fills instead of repeating a recent pick. The summary
line names the max per album next to the max per artist.
"""

import random
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seter_shuffle.rediscover import pick_rediscover, rediscover_summary
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def make_track(pid, artist, album="", **fields):
    record = dict(
        persistent_id=pid,
        name=f"Song {pid}",
        artist=artist,
        album=album,
        genre="Pop",
        year=2020,
        played_count=5,
        played_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        date_added=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    record.update(fields)
    return Track(**record)


def settings_for(target, cap):
    return Settings(
        rediscover_percent=100,
        rediscover_min=target,
        rediscover_max=target,
        rediscover_max_per_artist=cap,
    )


class RediscoverAlbumCapTests(unittest.TestCase):
    def test_soundtrack_cannot_flood_picks(self):
        # 10 soundtrack tracks, all different artists, plus 10 songs
        # on their own albums. Cap 2, target 6: at most 2 picks may
        # come from the soundtrack, on every seed, and the playlist
        # still fills.
        tracks = [
            make_track(f"s{i}", f"Soundtrack Artist {i}", "The Soundtrack")
            for i in range(10)
        ] + [
            make_track(f"o{i}", f"Other {i}", f"Album {i}") for i in range(10)
        ]
        for seed in range(30):
            picked, _candidates, target = pick_rediscover(
                tracks, NOW, settings_for(6, 2), rng=random.Random(seed)
            )
            self.assertEqual(target, 6)
            self.assertEqual(len(picked), 6, f"seed {seed} left it short")
            from_soundtrack = sum(
                1 for t in picked if t.album == "The Soundtrack"
            )
            self.assertLessEqual(
                from_soundtrack, 2,
                f"seed {seed} took {from_soundtrack} soundtrack songs",
            )

    def test_album_cap_ignores_case_and_spacing(self):
        # The same album tagged three ways is one album for the cap.
        tracks = [
            make_track("a1", "A", "Greatest Hits"),
            make_track("b1", "B", "greatest  hits"),
            make_track("c1", "C", " GREATEST HITS "),
        ] + [make_track(f"o{i}", f"Other {i}", f"Album {i}") for i in range(6)]
        for seed in range(30):
            picked, _c, _t = pick_rediscover(
                tracks, NOW, settings_for(4, 1), rng=random.Random(seed)
            )
            hits = sum(
                1 for t in picked
                if t.persistent_id in {"a1", "b1", "c1"}
            )
            self.assertLessEqual(
                hits, 1, f"seed {seed} treated one album as several"
            )

    def test_caps_relax_before_cooldown_repeats(self):
        # Three fresh soundtrack songs and one history song, cap 1,
        # target 3: the caps relax before the cooldown, so all
        # three soundtrack songs fill it and the recent pick is not
        # repeated, on every seed.
        tracks = [
            make_track(f"s{i}", f"Artist {i}", "The Soundtrack")
            for i in range(3)
        ] + [make_track("h1", "History", "Old Album")]
        for seed in range(20):
            picked, _c, _t = pick_rediscover(
                tracks, NOW, settings_for(3, 1),
                history_ids={"h1"}, rng=random.Random(seed),
            )
            self.assertEqual(
                {t.persistent_id for t in picked}, {"s0", "s1", "s2"},
                f"seed {seed} repeated a cooldown song instead of "
                "relaxing the album cap",
            )

    def test_zero_cap_means_no_album_limit(self):
        # Cap 0 is no limit for artists and albums alike: heavy
        # soundtrack songs may take every slot.
        tracks = [
            make_track(f"s{i}", f"Artist {i}", "The Soundtrack",
                       played_count=10, favorited=True, rating=100)
            for i in range(6)
        ] + [
            make_track(f"o{i}", f"Other {i}", f"Album {i}",
                       played_count=0, rating=20)
            for i in range(6)
        ]
        for seed in range(10):
            picked, _c, _t = pick_rediscover(
                tracks, NOW, settings_for(4, 0), rng=random.Random(seed)
            )
            self.assertEqual(len(picked), 4)
            self.assertTrue(
                all(t.album == "The Soundtrack" for t in picked),
                f"seed {seed} capped the album at cap 0",
            )

    def test_summary_names_max_per_album(self):
        picks = [
            make_track("a1", "A", "Greatest Hits"),
            make_track("b1", "B", "greatest hits"),
            make_track("c1", "C", "Other Album"),
            make_track("d1", "D", ""),
        ]
        self.assertEqual(
            rediscover_summary(picks, None),
            "Rediscover picks: 4 songs, 0 never played, 0 favorited, "
            "0 rated 4-5 stars, max 1 per artist, max 2 per album.",
        )

    def test_summary_omits_album_clause_when_all_blank(self):
        picks = [make_track("a1", "A"), make_track("b1", "B", "  ")]
        summary = rediscover_summary(picks, None)
        self.assertNotIn("per album", summary)


if __name__ == "__main__":
    unittest.main()
