"""Song data: subgenre prior, version markers, confidence, report.

2026-12-22 better-data direction: Flow threw away the subgenre in
the raw genre string and every version marker in the title, so an
acoustic cut scored like the studio version and trap scored as
"anything else". These tests pin the conservative parsing (bare
title words are not markers), the capped fallback-only nudge, and
the data-quality report's before/after examples.
"""

import json
import tempfile
import unittest
from pathlib import Path

from seter_shuffle.cli import main as cli_main
from seter_shuffle.flow import flow_energy, genre_group
from seter_shuffle.song_data import (
    data_confidence,
    data_nudge,
    data_quality_report,
    format_data_quality,
    song_data,
)
from seter_shuffle.tracks import Track


def track(**kw):
    base = dict(persistent_id="1", name="Song", artist="Artist",
                genre="Hip-Hop/Rap", album="Album", year=2020,
                duration_seconds=200.0)
    base.update(kw)
    return Track(**base)


class MarkerParsingTest(unittest.TestCase):
    def test_parenthetical_and_suffix_markers(self):
        self.assertEqual(song_data(track(name="Song (Acoustic)")).markers,
                         ("acoustic",))
        self.assertEqual(song_data(track(name="Song - Live")).markers,
                         ("live",))
        self.assertEqual(song_data(track(name="Song [Sped Up]")).markers,
                         ("sped up",))
        self.assertEqual(
            song_data(track(album="Live at Wembley")).markers, ("live",))

    def test_bare_title_words_are_not_markers(self):
        # "Live Your Life" is a title, not a live recording.
        self.assertEqual(song_data(track(name="Live Your Life")).markers, ())
        self.assertEqual(song_data(track(name="Clean")).markers, ())
        self.assertEqual(song_data(track(name="Remix Culture")).markers, ())

    def test_remaster_changes_nothing(self):
        data = song_data(track(name="Song (Remastered 2011)"))
        self.assertEqual(data.markers, ())
        self.assertEqual(data.nudge, 0)

    def test_explicit_and_clean(self):
        self.assertIs(song_data(track(name="Song (Explicit)")).explicit, True)
        self.assertIs(song_data(track(name="Song (Clean)")).explicit, False)
        self.assertIsNone(song_data(track()).explicit)

    def test_nudge_is_capped(self):
        # Acoustic + slowed + lo-fi would be -32 uncapped.
        data = song_data(track(name="Song (Acoustic) (Slowed)",
                               genre="Slowcore"))
        self.assertEqual(data.nudge, -15)


class SubgenreTest(unittest.TestCase):
    def test_subgenre_prior_and_name(self):
        data = song_data(track(genre="Trap"))
        self.assertEqual((data.subgenre, data.subgenre_nudge), ("trap", 5))
        data = song_data(track(genre="Indie Rock"))
        self.assertEqual(data.subgenre, "indie rock")
        self.assertLess(data.subgenre_nudge, 0)

    def test_plain_genre_has_no_subgenre(self):
        self.assertIsNone(song_data(track(genre="Hip-Hop/Rap")).subgenre)
        self.assertEqual(data_nudge(track()), 0)


class FlowIntegrationTest(unittest.TestCase):
    def test_acoustic_scores_below_studio_fallback(self):
        studio = flow_energy(track())
        acoustic = flow_energy(track(name="Song (Acoustic)"))
        self.assertEqual(studio - acoustic, 12)

    def test_bpm_path_unchanged_by_markers(self):
        # A measured tempo outranks the text prior; legacy formula.
        self.assertEqual(flow_energy(track(bpm=120)),
                         flow_energy(track(bpm=120, name="Song (Acoustic)")))

    def test_no_data_no_change(self):
        plain = track(genre="Rock")
        self.assertEqual(data_nudge(plain), 0)


class ConfidenceTest(unittest.TestCase):
    def test_full_and_empty(self):
        full = track(bpm=120, genre="Trap")
        score, missing = data_confidence(full, known_genre=False)
        self.assertEqual(score, 80)  # all but known genre group
        self.assertEqual(missing, ("genre",))
        empty = Track(persistent_id="2")
        score, missing = data_confidence(empty, known_genre=False)
        self.assertEqual(score, 0)
        self.assertIn("bpm", missing)


class ReportTest(unittest.TestCase):
    def test_report_and_cli(self):
        tracks = [
            track(persistent_id="1", name="Song (Acoustic)"),
            track(persistent_id="2", name="Banger", genre="Trap"),
            Track(persistent_id="3", name="Mystery"),
        ]
        report = data_quality_report(
            tracks,
            known_genre=lambda t: genre_group(t.genre) != 7,
            energy=flow_energy,
        )
        self.assertEqual(report["total"], 3)
        self.assertEqual(report["nudged"], 2)
        self.assertEqual(report["subgenre_known"], 1)
        ex = {e["title"]: e for e in report["examples"]}
        self.assertEqual(
            ex["Song (Acoustic)"]["energy_before"]
            - ex["Song (Acoustic)"]["energy_after"], 12)
        lines = format_data_quality(report)
        self.assertTrue(any("mean confidence" in line for line in lines))
        self.assertEqual(lines[-1], "Nothing was changed.")

        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "lib.json"
            lib.write_text(json.dumps({"tracks": [
                {"persistent_id": "1", "name": "Song (Live)",
                 "artist": "A", "genre": "Trap", "album": "Al",
                 "year": 2021, "duration_ms": 180000},
            ]}), encoding="utf-8")
            out = Path(tmp) / "dq.json"
            self.assertEqual(cli_main(
                ["data-quality", "--library", str(lib),
                 "--out", str(out)]), 0)
            self.assertEqual(json.loads(out.read_text())["total"], 1)


if __name__ == "__main__":
    unittest.main()
