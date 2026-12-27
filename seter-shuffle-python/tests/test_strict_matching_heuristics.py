"""Strict preview matching heuristics tests (Milestone M1, Item #22).

Verifies benign edition/content tag stripping and punctuated artist /
curly-apostrophe matching in strict_itunes_match and Deezer lookups,
while strictly preserving all false-positive refusals (Live, Acoustic,
Remix, Sped Up, Slowed, Instrumental, Karaoke, Demo, >3s duration
mismatches, and unrelated artists).
"""

from __future__ import annotations

import json
import unittest

from seter_shuffle.features_deezer import (
    _deezer_title,
    deezer_lookup,
    deezer_preview_lookup,
)
from seter_shuffle.features_store import (
    artists_punctuated_match,
    strict_itunes_match,
    strip_benign_edition_tags,
)
from seter_shuffle.tracks import Track

TODAY = "2026-12-27"


def _tr(
    name: str = "Song",
    artist: str = "Artist",
    duration_seconds: float | None = 200.0,
    album: str = "Album",
) -> Track:
    return Track(
        persistent_id="p1",
        name=name,
        artist=artist,
        album=album,
        duration_seconds=duration_seconds,
    )


def _itunes_row(
    title: str,
    artist: str = "Artist",
    millis: int = 200000,
    preview: str = "https://example.invalid/preview.m4a",
) -> dict[str, object]:
    return {
        "trackName": title,
        "artistName": artist,
        "trackTimeMillis": millis,
        "previewUrl": preview,
    }


class _FakeDeezer:
    def __init__(self, results: list[dict], full_by_id: dict[int, dict] | None = None):
        self.results = results
        self.full_by_id = full_by_id or {}

    def get(self, url: str, headers: dict[str, str]):
        if "/track/" in url:
            tid = int(url.rsplit("/", 1)[-1])
            return 200, json.dumps(self.full_by_id.get(tid, {}))
        return 200, json.dumps({"data": self.results})


class BenignEditionStrippingTests(unittest.TestCase):
    def test_benign_tags_stripped_in_itunes_and_deezer_when_duration_matches(self):
        benign_variants = (
            "Song (Explicit)",
            "Song [Explicit]",
            "Song - Explicit",
            "Song (Clean)",
            "Song (Deluxe)",
            "Song (Deluxe Edition)",
            "Song (Expanded Edition)",
            "Song (Bonus Track)",
            "Song (Album Version)",
            "Song (Single Version)",
            "Song (2020 Remaster)",
            "Song (Remastered)",
            "Song (Remastered 2011)",
            "Song - 2020 Remaster",
            "Song - Remastered 2011",
        )
        plain = _tr(name="Song", artist="Artist", duration_seconds=200.0)
        for variant in benign_variants:
            self.assertEqual(strip_benign_edition_tags(variant), "Song", variant)

            match = strict_itunes_match(plain, [_itunes_row(variant, millis=201000)])
            self.assertIsNotNone(match, f"iTunes should match {variant}")

            # Also reverse direction: library track has benign tag, result is plain.
            match_rev = strict_itunes_match(
                _tr(name=variant, artist="Artist", duration_seconds=200.0),
                [_itunes_row("Song", millis=201000)],
            )
            self.assertIsNotNone(match_rev, f"iTunes reverse should match {variant}")

            fake = _FakeDeezer(
                [
                    {
                        "id": 10,
                        "title": variant,
                        "artist": {"name": "Artist"},
                        "album": {"title": "Album"},
                        "duration": 201,
                    }
                ],
                {
                    10: {
                        "id": 10,
                        "title": variant,
                        "artist": {"name": "Artist"},
                        "album": {"title": "Album"},
                        "duration": 201,
                        "bpm": 120.0,
                        "gain": -8.0,
                        "preview": "https://cdn.example.invalid/10.mp3",
                    }
                },
            )
            feat, reason = deezer_lookup(plain, http_get=fake.get, sleep=lambda _s: None, today=TODAY)
            self.assertEqual(reason, "hit", variant)
            self.assertIsNotNone(feat, variant)
            prev_url, _ = deezer_preview_lookup(plain, http_get=fake.get, sleep=lambda _s: None)
            self.assertEqual(prev_url, "https://cdn.example.invalid/10.mp3", variant)


class PunctuatedArtistTests(unittest.TestCase):
    def test_stylized_artists_and_curly_apostrophes_match(self):
        pairs = (
            ("$uicideboy$", "Suicideboys"),
            ("P!nk", "Pink"),
            ("Ke$ha", "Kesha"),
            ("A$AP Rocky", "ASAP Rocky"),
            ("R.E.M.", "REM"),
            ("AC/DC", "ACDC"),
            ("Anderson .Paak", "Anderson Paak"),
            ("Guns N\u2019 Roses", "Guns N' Roses"),
            ("\u2018Til Tuesday", "'Til Tuesday"),
        )
        for mine, theirs in pairs:
            self.assertTrue(artists_punctuated_match(mine, theirs), f"{mine} vs {theirs}")
            track = _tr(name="Song", artist=mine, duration_seconds=200.0)
            match = strict_itunes_match(track, [_itunes_row("Song", artist=theirs, millis=200500)])
            self.assertIsNotNone(match, f"iTunes failed for {mine} vs {theirs}")

            fake = _FakeDeezer(
                [
                    {
                        "id": 22,
                        "title": "Song",
                        "artist": {"name": theirs},
                        "album": {"title": "Album"},
                        "duration": 200,
                    }
                ],
                {
                    22: {
                        "id": 22,
                        "title": "Song",
                        "artist": {"name": theirs},
                        "album": {"title": "Album"},
                        "duration": 200,
                        "bpm": 115.0,
                        "gain": -7.0,
                        "preview": "https://cdn.example.invalid/22.mp3",
                    }
                },
            )
            feat, reason = deezer_lookup(track, http_get=fake.get, sleep=lambda _s: None, today=TODAY)
            self.assertEqual(reason, "hit", f"Deezer failed for {mine} vs {theirs}")
            self.assertIsNotNone(feat)

    def test_unrelated_artists_still_refused(self):
        for mine, theirs in (
            ("Band", "Bandcamp"),
            ("P!nk", "Pink Floyd"),
            ("R.E.M.", "Someone Else"),
        ):
            self.assertFalse(artists_punctuated_match(mine, theirs), f"{mine} vs {theirs}")
        for mine, theirs in (
            ("Band", "Bandcamp"),
            ("R.E.M.", "Someone Else"),
            ("$uicideboy$", "Other Artist"),
        ):
            track = _tr(name="Song", artist=mine, duration_seconds=200.0)
            self.assertIsNone(
                strict_itunes_match(track, [_itunes_row("Song", artist=theirs, millis=200000)]),
                f"{mine} vs {theirs}",
            )


class FalsePositiveRefusalTests(unittest.TestCase):
    def test_musical_version_markers_never_match_plain_studio_cut(self):
        forbidden = (
            "Song (Live)",
            "Song - Live",
            "Song (Acoustic)",
            "Song (Unplugged)",
            "Song (Remix)",
            "Song - Club Mix",
            "Song (Sped Up)",
            "Song (Slowed)",
            "Song (Instrumental)",
            "Song (Karaoke)",
            "Song (Demo)",
            "Song (Piano Version)",
            "Song (Live) (2020 Remaster)",
            "Song (Acoustic) [Deluxe]",
        )
        plain = _tr(name="Song", artist="Artist", duration_seconds=200.0)
        for bad_title in forbidden:
            self.assertIsNone(
                strict_itunes_match(plain, [_itunes_row(bad_title, millis=200000)]),
                f"iTunes must refuse {bad_title}",
            )
            fake = _FakeDeezer(
                [
                    {
                        "id": 99,
                        "title": bad_title,
                        "artist": {"name": "Artist"},
                        "album": {"title": "Album"},
                        "duration": 200,
                    }
                ],
                {
                    99: {
                        "id": 99,
                        "title": bad_title,
                        "artist": {"name": "Artist"},
                        "duration": 200,
                        "bpm": 120.0,
                        "gain": -8.0,
                    }
                },
            )
            feat, reason = deezer_lookup(plain, http_get=fake.get, sleep=lambda _s: None, today=TODAY)
            self.assertIsNone(feat, f"Deezer must refuse {bad_title}")
            self.assertEqual(reason, "no_match", bad_title)

    def test_duration_mismatch_and_unknown_duration_refused_on_benign_fallback(self):
        track = _tr(name="Song (Deluxe)", artist="Artist", duration_seconds=200.0)
        # >3s off -> refused even though only benign tag differs.
        self.assertIsNone(
            strict_itunes_match(track, [_itunes_row("Song", millis=204000)])
        )
        # Unknown track duration -> benign fallback pass must NOT fire.
        unknown_dur = _tr(name="Song (Deluxe)", artist="Artist", duration_seconds=None)
        self.assertIsNone(
            strict_itunes_match(unknown_dur, [_itunes_row("Song", millis=200000)])
        )

    def test_remix_cross_format_matches_same_remix_only(self):
        self.assertEqual(
            _deezer_title("Song (Club Remix)"),
            _deezer_title("Song - Club Remix"),
        )
        self.assertEqual(
            _deezer_title("Song (Club Remix)"),
            _deezer_title("Song [Club Remix]"),
        )
        self.assertNotEqual(_deezer_title("Song (Club Remix)"), _deezer_title("Song"))

        track = _tr(name="Song (Club Remix)", artist="Artist", duration_seconds=210.0)
        match = strict_itunes_match(
            track, [_itunes_row("Song - Club Remix", millis=210500)]
        )
        self.assertIsNotNone(match)

        fake = _FakeDeezer(
            [
                {
                    "id": 55,
                    "title": "Song - Club Remix",
                    "artist": {"name": "Artist"},
                    "album": {"title": "Album"},
                    "duration": 210,
                }
            ],
            {
                55: {
                    "id": 55,
                    "title": "Song - Club Remix",
                    "artist": {"name": "Artist"},
                    "duration": 210,
                    "bpm": 128.0,
                    "gain": -6.0,
                }
            },
        )
        feat, reason = deezer_lookup(track, http_get=fake.get, sleep=lambda _s: None, today=TODAY)
        self.assertEqual(reason, "hit")
        self.assertIsNotNone(feat)


if __name__ == "__main__":
    unittest.main()
