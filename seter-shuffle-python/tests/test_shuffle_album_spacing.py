"""Shuffle spreads albums apart, not just artists (2026-11-29 experimental).

Flow got album spacing on 2026-11-27, but shuffle's repair pass was
still artist-only: a soundtrack or compilation has a different artist
on nearly every track, so three songs from the same album could land
adjacent even though no artist repeated. Measured before the fix, a
100-song shuffle with 30 tracks from one soundtrack left 14.05
same-album clashes per run (worst 17), essentially the pure-random
level (15.06), while artist clashes were 0. The repair pass now
treats a repeated album within the spacing window as a clash too,
repaired by the same swaps; a swap partner is skipped only when
swapping it cannot change either clash count (same artist AND same
album). `shuffle_tracks` and Rediscover's final ordering both pass
album keys through. The leftover clashes are true local minima: no
single swap strictly reduces the clash count (verified by an
exhaustive check on the probe pool), so the pass is best effort
exactly like the artist repair.
"""

from __future__ import annotations

import random
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seter_shuffle.artists import album_key, artist_compare_key
from seter_shuffle.flow import album_key as flow_album_key
from seter_shuffle.rediscover import pick_rediscover
from seter_shuffle.settings import Settings
from seter_shuffle.shuffle import (
    fisher_yates,
    shuffle_summary,
    shuffle_tracks,
    spread_artists,
)
from seter_shuffle.tracks import Track, track_from_dict

NOW = datetime(2026, 10, 28, tzinfo=timezone.utc)
OLD = datetime(2021, 1, 1, tzinfo=timezone.utc)
ADDED = datetime(2020, 1, 1, tzinfo=timezone.utc)
SOUNDTRACK = "Epic Soundtrack"


def _track(pid: str, artist: str, album: str = "") -> Track:
    return track_from_dict(
        {
            "persistent_id": pid,
            "name": f"Song {pid}",
            "artist": artist,
            "album": album,
            "played_count": 0,
        }
    )


def _soundtrack_pool(soundtrack_songs: int = 30, other_songs: int = 70) -> list[Track]:
    """One soundtrack (distinct artists) plus distinct-artist singles."""
    tracks = [
        _track(f"s{i}", f"Soundtrack Artist {i}", SOUNDTRACK)
        for i in range(soundtrack_songs)
    ]
    tracks += [
        _track(f"o{i}", f"Other Artist {i}", f"Album {i}")
        for i in range(other_songs)
    ]
    return tracks


def _album_clashes(order: list[Track], spacing: int) -> int:
    """Same-album clash positions, counted directly from the tracks.

    Deliberately NOT via _clashes_at: the helper measures the code
    under test, so it must not share the function a mutation would
    break (a _clashes_at that ignores albums would otherwise make
    every album count read 0 and the tests pass vacuously).
    """
    keys = [album_key(t.album) for t in order]
    n = len(order)
    count = 0
    for p in range(n - 1):
        if keys[p] == "":
            continue
        last = min(p + spacing, n - 1)
        for q in range(p + 1, last + 1):
            if keys[q] == keys[p]:
                count += 1
                break
    return count


def _artist_clashes(order: list[Track], spacing: int) -> int:
    """Same-artist clash positions, counted directly from the tracks."""
    keys = [artist_compare_key(t.artist) for t in order]
    n = len(order)
    count = 0
    for p in range(n - 1):
        if keys[p] == "":
            continue
        last = min(p + spacing, n - 1)
        for q in range(p + 1, last + 1):
            if keys[q] == keys[p]:
                count += 1
                break
    return count


class TestAlbumKey(unittest.TestCase):
    def test_case_and_whitespace_fold(self):
        self.assertEqual(album_key("Greatest Hits"), album_key("greatest  hits "))
        self.assertEqual(album_key("  Abbey Road "), album_key("abbey road"))

    def test_blank_never_clashes(self):
        self.assertEqual(album_key(""), "")
        self.assertEqual(album_key("   "), "")
        self.assertEqual(album_key(None), "")

    def test_flow_shares_the_same_function(self):
        # album_key moved to artists.py so shuffle can use it without
        # a circular import; Flow still exposes the same name.
        self.assertIs(flow_album_key, album_key)


class TestSpreadArtistsAlbumSpacing(unittest.TestCase):
    def test_soundtrack_pool_separated(self):
        # Before the fix: 14.05 mean album clashes, worst 17 (random
        # level). After: a small remainder that no single swap can fix.
        tracks = _soundtrack_pool()
        total = worst = artist_total = 0
        for seed in range(20):
            ordered = shuffle_tracks(tracks, spacing=2, rng=random.Random(seed))
            total += _album_clashes(ordered, 2)
            worst = max(worst, _album_clashes(ordered, 2))
            artist_total += _artist_clashes(ordered, 2)
        self.assertLessEqual(total / 20, 3.5)
        self.assertLessEqual(worst, 6)
        self.assertEqual(artist_total, 0)

    def test_harder_pool_still_improves(self):
        # 45 of 100 from one soundtrack cannot be fully separated at
        # spacing 2 (44 gaps need 88 separators, only 55 exist), so
        # this pins improvement over random (~31), not zero.
        tracks = _soundtrack_pool(45, 55)
        total = worst = 0
        for seed in range(20):
            ordered = shuffle_tracks(tracks, spacing=2, rng=random.Random(seed))
            total += _album_clashes(ordered, 2)
            worst = max(worst, _album_clashes(ordered, 2))
        self.assertLessEqual(total / 20, 22)
        self.assertLessEqual(worst, 24)

    def test_spacing_one_is_back_to_back_only(self):
        tracks = _soundtrack_pool()
        for seed in range(20):
            ordered = shuffle_tracks(tracks, spacing=1, rng=random.Random(seed))
            self.assertEqual(_album_clashes(ordered, 1), 0)

    def test_single_album_pool_still_completes(self):
        tracks = [_track(f"a{i}", f"Artist {i}", "Only Album") for i in range(10)]
        ordered = shuffle_tracks(tracks, spacing=2, rng=random.Random(0))
        self.assertEqual(len(ordered), 10)
        self.assertEqual({t.persistent_id for t in ordered}, {t.persistent_id for t in tracks})

    def test_blank_albums_never_spaced(self):
        tracks = [_track(f"t{i}", f"Artist {i}") for i in range(10)]
        keys = [artist_compare_key(t.artist) for t in tracks]
        for seed in range(5):
            # shuffle_tracks runs fisher_yates then the repair on one
            # rng stream; mirror that stream exactly here.
            rng = random.Random(seed)
            order = fisher_yates(range(len(tracks)), rng)
            no_album = spread_artists(list(order), keys, 2, rng)
            blank = shuffle_tracks(tracks, spacing=2, rng=random.Random(seed))
            self.assertEqual([tracks[i] for i in no_album], blank)

    def test_no_album_keys_behaves_as_before(self):
        tracks = _soundtrack_pool()
        keys = [artist_compare_key(t.artist) for t in tracks]
        albums = [album_key(t.album) for t in tracks]
        for seed in range(5):
            order = fisher_yates(range(len(tracks)), random.Random(seed))
            self.assertEqual(
                spread_artists(list(order), keys, 2, random.Random(seed)),
                spread_artists(list(order), keys, 2, random.Random(seed), None),
            )
            # All-blank album keys are the same as no album keys.
            blank = spread_artists(
                list(order), keys, 2, random.Random(seed), [""] * len(tracks)
            )
            self.assertEqual(
                spread_artists(list(order), keys, 2, random.Random(seed)),
                blank,
            )
        # ... but real album keys change the result: the soundtrack
        # pool's album clashes drop.
        self.assertNotEqual(
            spread_artists(
                list(fisher_yates(range(len(tracks)), random.Random(0))),
                keys, 2, random.Random(0),
            ),
            spread_artists(
                list(fisher_yates(range(len(tracks)), random.Random(0))),
                keys, 2, random.Random(0), albums,
            ),
        )

    def test_same_artist_different_album_partner_is_tried(self):
        # One artist on every track, five songs from each of two
        # albums, spacing 1: the artist clashes are inseparable, but
        # the album clashes must still be repaired by swapping
        # same-artist songs from different albums. With the old skip
        # rule (skip every same-artist partner) no swap would ever be
        # tried and the order would stay random (~4 back-to-back
        # same-album pairs per run). The bounds are 1.5 mean / 2 worst,
        # not 0: the only zero-clash order is perfect alternation, and
        # the greedy repair can strand one or two pairs there (a
        # single swap that fixes them would have to move two songs at
        # once), the same best-effort plateau the artist repair has.
        tracks = [_track(f"a{i}", "Solo Artist", "Album A") for i in range(5)]
        tracks += [_track(f"b{i}", "Solo Artist", "Album B") for i in range(5)]
        total = worst = 0
        for seed in range(10):
            ordered = shuffle_tracks(tracks, spacing=1, rng=random.Random(seed))
            total += _album_clashes(ordered, 1)
            worst = max(worst, _album_clashes(ordered, 1))
        self.assertLessEqual(total / 10, 1.5)
        self.assertLessEqual(worst, 2)

    def test_artist_spacing_not_regressed_by_album_keys(self):
        # A dominant artist the walk cannot fully separate: the artist
        # clash mean with album keys must stay within 1.0 of the
        # artist-only mean on the same seeds (measured 6.05 vs 5.95).
        tracks = [_track(f"d{i}", "Dominant", f"Album D{i}") for i in range(20)]
        tracks += [_track(f"o{i}", f"Other {i}", f"Album O{i}") for i in range(30)]
        keys = [artist_compare_key(t.artist) for t in tracks]
        albums = [album_key(t.album) for t in tracks]
        old_total = new_total = 0
        for seed in range(20):
            order = fisher_yates(range(len(tracks)), random.Random(seed))
            old_total += _artist_clashes(
                [tracks[i] for i in spread_artists(list(order), keys, 2, random.Random(seed))],
                2,
            )
            new_total += _artist_clashes(
                [tracks[i] for i in spread_artists(list(order), keys, 2, random.Random(seed), albums)],
                2,
            )
        self.assertLessEqual(abs(new_total - old_total) / 20, 1.0)


class TestShuffleSummaryAlbum(unittest.TestCase):
    def test_summary_counts_album_clashes(self):
        tracks = [
            _track("A", "Artist A", "Album One"),
            _track("B", "Artist B", "Album Two"),
            _track("C", "Artist C", "Album One"),
        ]
        self.assertEqual(
            shuffle_summary(tracks, 2),
            "Shuffle: 3 songs, 3 artists, 0 same-artist clashes "
            "within spacing 2, 1 same-album clash within spacing 2, "
            "max 1 by one artist.",
        )

    def test_summary_blank_albums_report_zero(self):
        tracks = [_track(p, a) for p, a in zip("ABC", ["A", "B", "C"])]
        self.assertIn("0 same-album clashes within spacing 2", shuffle_summary(tracks, 2))

    def test_summary_album_clash_outside_spacing_not_counted(self):
        tracks = [
            _track("A", "Artist A", "Album One"),
            _track("B", "Artist B", "Album Two"),
            _track("C", "Artist C", "Album Three"),
            _track("D", "Artist D", "Album One"),
        ]
        self.assertIn("0 same-album clashes within spacing 2", shuffle_summary(tracks, 2))
        self.assertIn("1 same-album clash within spacing 3", shuffle_summary(tracks, 3))


class TestRediscoverAlbumSpacing(unittest.TestCase):
    def test_rediscover_picks_spread_by_album(self):
        # 30 soundtrack songs (played once, long ago, like the
        # singles) plus 70 played-once singles, all stale; about 9
        # of the 30 picks are soundtrack songs. Without album keys
        # the re-spread leaves 5.00 same-album clashes per run
        # (worst 9); with them, 1.55 (worst 5) — the same
        # best-effort plateau the shuffle repair has, and a real
        # improvement on the same picks.
        tracks = []
        for i in range(30):
            tracks.append(
                Track(
                    persistent_id=f"s{i}",
                    name=f"Soundtrack {i}",
                    artist=f"Soundtrack Artist {i}",
                    album=SOUNDTRACK,
                    played_count=1,
                    played_date=OLD,
                    date_added=ADDED,
                )
            )
        for i in range(70):
            tracks.append(
                Track(
                    persistent_id=f"o{i}",
                    name=f"Single {i}",
                    artist=f"Other Artist {i}",
                    album=f"Album {i}",
                    played_count=1,
                    played_date=OLD,
                    date_added=ADDED,
                )
            )
        settings = Settings(
            rediscover_percent=100,
            rediscover_min=30,
            rediscover_max=30,
            rediscover_max_per_artist=10,
        )
        total = worst = soundtrack_total = 0
        for seed in range(20):
            picks, _candidates, _target = pick_rediscover(
                tracks, NOW, settings, rng=random.Random(seed)
            )
            self.assertEqual(len(picks), 30)
            total += _album_clashes(picks, 2)
            worst = max(worst, _album_clashes(picks, 2))
            soundtrack_total += sum(1 for t in picks if t.album == SOUNDTRACK)
            self.assertEqual(_artist_clashes(picks, 2), 0)
        self.assertLessEqual(total / 20, 2.5)
        self.assertLessEqual(worst, 6)
        # The test only means something if soundtrack songs are
        # actually being picked.
        self.assertGreaterEqual(soundtrack_total / 20, 5)


if __name__ == "__main__":
    unittest.main()
