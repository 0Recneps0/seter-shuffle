"""Song overviews: slug, vibe-first trimming, store, fetcher, backfill.

No test touches the network: HTTP goes through an injected getter,
plus one CLI test that points the fetcher at a local HTTP server
via the SETER_OVERVIEW_*_BASE test hooks.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from seter_shuffle.song_overviews import (
    OverviewStore,
    build_overview_text,
    fetch_missing_overviews,
    fetch_overview,
    overview_slug,
    overview_vibe_line,
    pick_vibe_sentences,
)
from seter_shuffle.tracks import Track


def tr(pid, name=None, artist="Artist", album="Album", year=2020, **kw):
    return Track(persistent_id=pid, name=name or pid, artist=artist, album=album, year=year, **kw)


SONG_EXTRACT = (
    "Yellow is a song by the English rock band Coldplay. "
    "It was released in 2000 as the second single from their debut album. "
    "The song has a slow, dreamy tempo with a gentle acoustic guitar and "
    "a soaring, euphoric chorus. It reached number four on the UK Singles "
    "Chart and became the band's breakthrough hit."
)


class FakeHttp:
    """Canned Wikipedia + MusicBrainz answers, keyed by URL fragment."""

    def __init__(self, wiki=None, mb_tags=None, mb_status=200, fail_all=False):
        self.wiki = wiki or {}  # title fragment -> (status, dict)
        self.mb_tags = mb_tags
        self.mb_status = mb_status
        self.fail_all = fail_all
        self.urls = []
        self.sleeps = []

    def __call__(self, url, headers):
        self.urls.append(url)
        if self.fail_all:
            raise ConnectionError("offline")
        if "recording" in url:
            if self.mb_tags is None:
                return self.mb_status, "{}"
            tags = [{"name": name, "count": 10 - i} for i, name in enumerate(self.mb_tags)]
            return self.mb_status, json.dumps(
                {"recordings": [{"tags": tags, "releases": []}]}
            )
        title = unquote(urlparse(url).path.rsplit("/", 1)[-1]).replace("_", " ")
        for fragment, (status, data) in self.wiki.items():
            # Exact title match: a fragment like "Coldplay" must not
            # match the song candidate "Yellow (Coldplay song)",
            # whose title contains the artist's name.
            if fragment.lower() == title.lower():
                return status, json.dumps(data)
        return 404, json.dumps({"detail": "Not found."})

    def sleep(self, seconds):
        self.sleeps.append(seconds)


def wiki_page(title, extract=SONG_EXTRACT, description="2000 song by Coldplay"):
    return 200, {
        "type": "standard",
        "title": title,
        "description": description,
        "extract": extract,
        "content_urls": {"desktop": {"page": f"https://en.wikipedia.org/wiki/{title}"}},
    }


class SlugTests(unittest.TestCase):
    def test_basic_slug(self):
        self.assertEqual(overview_slug("Coldplay", "Yellow"), "coldplay-yellow")

    def test_punctuation_and_accents_fold(self):
        self.assertEqual(overview_slug("Beyoncé", "Crazy in Love (feat. Jay-Z)"), "beyonce-crazy-in-love-feat-jay-z")

    def test_same_song_same_slug(self):
        self.assertEqual(overview_slug("  Queen ", "Bohemian  Rhapsody"), overview_slug("queen", "bohemian rhapsody"))

    def test_empty_falls_back(self):
        self.assertEqual(overview_slug("", ""), "unknown-song")

    def test_long_title_is_capped(self):
        slug = overview_slug("A" * 80, "B" * 80)
        self.assertLessEqual(len(slug), 100)


class VibePickTests(unittest.TestCase):
    def test_vibe_sentences_win_over_chart_trivia(self):
        text = (
            "It reached number four on the chart and sold a million copies. "
            "The song has a slow, dreamy tempo with a gentle acoustic guitar. "
            "It was recorded in 1999 in Wales. "
            "The chorus is soaring and euphoric, built on a driving beat."
        )
        got = pick_vibe_sentences(text)
        self.assertIn("slow, dreamy tempo", got)
        self.assertIn("soaring and euphoric", got)
        self.assertNotIn("number four", got)
        self.assertNotIn("recorded in 1999", got)

    def test_first_sentences_stand_when_nothing_scores(self):
        text = "It was released in 2000. It sold well in Europe. The video was filmed in Dorset."
        got = pick_vibe_sentences(text)
        self.assertTrue(got.startswith("It was released in 2000."))

    def test_vibe_section_is_capped(self):
        text = " ".join(
            f"The track has a driving beat and a euphoric chorus, part {i}." for i in range(20)
        )
        self.assertLessEqual(len(pick_vibe_sentences(text)), 700)

    def test_empty_extract_is_empty(self):
        self.assertEqual(pick_vibe_sentences(""), "")


class FormatTests(unittest.TestCase):
    def test_vibe_first_facts_brief(self):
        text = build_overview_text(
            "Coldplay", "Yellow", "Parachutes", 2000,
            ["rock", "alternative rock"], SONG_EXTRACT,
            "https://en.wikipedia.org/wiki/Yellow_(Coldplay_song)",
        )
        lines = text.splitlines()
        self.assertEqual(lines[0], "Coldplay - Yellow")
        self.assertTrue(lines[2].startswith("Sounds like: rock, alternative rock"))
        self.assertTrue(lines[3].startswith("Vibe: "))
        self.assertIn("slow, dreamy tempo", lines[3])
        self.assertEqual(lines[4], "Facts: Parachutes, 2000")
        self.assertEqual(lines[5], "Source: https://en.wikipedia.org/wiki/Yellow_(Coldplay_song)")

    def test_missing_facts_are_omitted_not_blank(self):
        text = build_overview_text("X", "Y", None, None, [], "A calm ballad.", "https://example.test/x")
        self.assertNotIn("Facts:", text)
        self.assertIn("Vibe: A calm ballad.", text)

    def test_artist_fallback_says_so(self):
        text = build_overview_text(
            "Coldplay", "Obscure B-Side", None, None, [], "Coldplay are known for anthemic, soaring choruses.",
            "https://en.wikipedia.org/wiki/Coldplay", about_artist=True,
        )
        self.assertIn("Vibe (about the artist, no song article exists):", text)

    def test_vibe_line_extraction(self):
        text = build_overview_text(
            "Coldplay", "Yellow", "Parachutes", 2000, ["rock"], SONG_EXTRACT,
            "https://en.wikipedia.org/wiki/Yellow",
        )
        line = overview_vibe_line(text)
        self.assertIn("slow, dreamy tempo", line)
        self.assertNotIn("Facts:", line)
        self.assertNotIn("Source:", line)
        self.assertLessEqual(len(line), 300)

    def test_vibe_line_falls_back_on_plain_text(self):
        self.assertEqual(overview_vibe_line("Artist - Title\nSome plain note."), "Some plain note.")


class StoreTests(unittest.TestCase):
    def test_roundtrip_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            store = OverviewStore(Path(d) / "song-overviews")
            t = tr("p1", name="Yellow", artist="Coldplay")
            self.assertIsNone(store.get(t))
            store.put(t, "Coldplay - Yellow\n\nVibe: dreamy.\n")
            self.assertEqual(store.get(t), "Coldplay - Yellow\n\nVibe: dreamy.")
            self.assertTrue((Path(d) / "song-overviews" / "coldplay-yellow.txt").exists())

    def test_save_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as d:
            store = OverviewStore(d)
            t = tr("a", name="Song", artist="Art")
            store.put(t, "x"); store.put(t, "y")
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["art-song.txt"])

    def test_same_song_two_ids_share_one_file(self):
        with tempfile.TemporaryDirectory() as d:
            store = OverviewStore(d)
            store.put(tr("id-1", name="Yellow", artist="Coldplay"), "vibe")
            self.assertEqual(store.get(tr("id-2", name="Yellow", artist="Coldplay")), "vibe")


class FetchTests(unittest.TestCase):
    def test_song_article_hit_uses_first_candidate(self):
        http = FakeHttp(
            wiki={"Yellow (Coldplay song)": wiki_page("Yellow (Coldplay song)")},
            mb_tags=["rock", "alternative rock"],
        )
        text = fetch_overview(tr("p", name="Yellow", artist="Coldplay"), http_get=http, sleep=http.sleep)
        self.assertIn("Vibe: ", text)
        self.assertIn("slow, dreamy tempo", text)
        self.assertIn("Sounds like: rock, alternative rock", text)
        self.assertIn("Facts: Album, 2020", text)
        self.assertIn("Source: https://en.wikipedia.org/wiki/Yellow (Coldplay song)", text)
        self.assertTrue(any("Yellow_%28Coldplay_song%29" in u for u in http.urls))

    def test_falls_back_through_song_titles_then_artist(self):
        http = FakeHttp(
            wiki={"Coldplay": wiki_page("Coldplay", extract="Coldplay are known for anthemic, soaring choruses.", description="English rock band")},
            mb_tags=None,
        )
        text = fetch_overview(tr("p", name="No Such Song", artist="Coldplay"), http_get=http, sleep=http.sleep)
        self.assertIn("about the artist, no song article exists", text)
        self.assertIn("anthemic, soaring choruses", text)

    def test_disambiguation_page_is_skipped(self):
        http = FakeHttp(
            wiki={
                "Yellow (song)": (200, {"type": "disambiguation", "extract": "Yellow may refer to:"}),
                "Yellow": wiki_page("Yellow"),
            },
            mb_tags=None,
        )
        text = fetch_overview(tr("p", name="Yellow", artist="Coldplay"), http_get=http, sleep=http.sleep)
        self.assertIsNotNone(text)
        self.assertIn("slow, dreamy tempo", text)

    def test_bare_title_that_is_not_the_song_is_rejected(self):
        # "Yellow" the colour page: no "song" description, no artist
        # in the extract, so it must not become the overview.
        http = FakeHttp(
            wiki={
                "Yellow": wiki_page("Yellow", extract="Yellow is the colour between orange and green.", description="colour"),
            },
            mb_tags=None,
        )
        self.assertIsNone(fetch_overview(tr("p", name="Yellow", artist="Coldplay"), http_get=http, sleep=http.sleep))

    def test_no_article_anywhere_is_none(self):
        http = FakeHttp(wiki={}, mb_tags=None)
        self.assertIsNone(fetch_overview(tr("p", name="Nope", artist="Nobody"), http_get=http, sleep=http.sleep))

    def test_offline_is_none_not_an_exception(self):
        http = FakeHttp(fail_all=True)
        self.assertIsNone(fetch_overview(tr("p", name="Yellow", artist="Coldplay"), http_get=http, sleep=http.sleep))

    def test_musicbrainz_failure_still_builds_overview(self):
        http = FakeHttp(
            wiki={"Yellow (Coldplay song)": wiki_page("Yellow (Coldplay song)")},
            mb_tags=None, mb_status=503,
        )
        text = fetch_overview(tr("p", name="Yellow", artist="Coldplay"), http_get=http, sleep=http.sleep)
        self.assertIsNotNone(text)
        self.assertNotIn("Sounds like:", text)

    def test_no_artist_or_title_is_none_without_a_request(self):
        http = FakeHttp(wiki={"x": wiki_page("x")})
        # tr() defaults an empty name to the pid, so build these
        # directly: a song with no title or no artist is not fetched.
        self.assertIsNone(fetch_overview(Track(persistent_id="p", name="", artist="Coldplay"), http_get=http, sleep=http.sleep))
        self.assertIsNone(fetch_overview(Track(persistent_id="p", name="Yellow", artist=""), http_get=http, sleep=http.sleep))
        self.assertEqual(http.urls, [])

    def test_polite_delays_are_taken(self):
        http = FakeHttp(wiki={"Yellow (Coldplay song)": wiki_page("Yellow (Coldplay song)")}, mb_tags=["rock"])
        fetch_overview(tr("p", name="Yellow", artist="Coldplay"), http_get=http, sleep=http.sleep)
        self.assertEqual(http.sleeps, [1.0])  # only the MusicBrainz pause
        http2 = FakeHttp(wiki={}, mb_tags=None)
        fetch_overview(tr("p", name="Nope", artist="Nobody"), http_get=http2, sleep=http2.sleep)
        self.assertEqual(http2.sleeps, [0.5, 0.5, 0.5])  # three failed song titles


class BackfillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = OverviewStore(Path(self.tmp.name))
        self.http = FakeHttp(
            wiki={"Yellow (Coldplay song)": wiki_page("Yellow (Coldplay song)")},
            mb_tags=["rock"],
        )

    def test_only_missing_are_fetched(self):
        tracks = [tr("a", name="Yellow", artist="Coldplay"), tr("b", name="Nope", artist="Nobody")]
        self.store.put(tracks[0], "already there")
        stats = fetch_missing_overviews(tracks, self.store, http_get=self.http, sleep=self.http.sleep)
        self.assertEqual(stats, {"checked": 2, "cached": 1, "fetched": 0, "failed": 1, "skipped": 0})
        self.assertEqual(self.store.get(tracks[0]), "already there")

    def test_same_song_twice_is_fetched_once(self):
        tracks = [tr("id-1", name="Yellow", artist="Coldplay"), tr("id-2", name="Yellow", artist="Coldplay")]
        stats = fetch_missing_overviews(tracks, self.store, http_get=self.http, sleep=self.http.sleep)
        self.assertEqual(stats["fetched"], 1)
        self.assertEqual(stats["checked"], 1)  # the second copy is the same song
        self.assertEqual(len(list(Path(self.tmp.name).iterdir())), 1)

    def test_limit_caps_the_fetch(self):
        tracks = [tr(f"t{i}", name="Yellow", artist="Coldplay") for i in range(3)]
        tracks[1] = tr("t1", name="Other", artist="Coldplay")
        stats = fetch_missing_overviews(tracks, self.store, http_get=self.http, sleep=self.http.sleep, limit=1)
        self.assertEqual(stats["fetched"], 1)

    def test_empty_artist_or_title_is_skipped(self):
        # tr() defaults an empty name to the pid, so build these directly.
        tracks = [
            Track(persistent_id="a", name="", artist="Coldplay"),
            Track(persistent_id="b", name="Yellow", artist=""),
        ]
        stats = fetch_missing_overviews(tracks, self.store, http_get=self.http, sleep=self.http.sleep)
        self.assertEqual(stats["skipped"], 2)
        self.assertEqual(self.http.urls, [])

    def test_a_fetcher_bug_is_counted_not_fatal(self):
        def boom(url, headers):
            raise RuntimeError("fetcher exploded")
        stats = fetch_missing_overviews(
            [tr("a", name="Yellow", artist="Coldplay")], self.store,
            http_get=boom, sleep=lambda s: None,
        )
        self.assertEqual(stats["failed"], 1)


class CliTests(unittest.TestCase):
    """Real subprocess path: a local HTTP server stands in for the
    Wikipedia and MusicBrainz APIs via the test-hook env vars."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        lib = [
            {"persistent_id": "t1", "name": "Yellow", "artist": "Coldplay",
             "genre": "Rock", "album": "Parachutes", "year": 2000,
             "played_count": 0, "played_date": None, "date_added": None},
            {"persistent_id": "t2", "name": "No Such Song", "artist": "Nobody",
             "genre": "Pop", "year": 2021, "played_count": 0,
             "played_date": None, "date_added": None},
        ]
        self.lib = self.dir / "lib.json"
        self.lib.write_text(json.dumps({"tracks": lib}), encoding="utf-8")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.env = dict(
            os.environ,
            SETER_AI_DIR=str(self.dir / "ai"),
            SETER_OVERVIEW_WIKIPEDIA_BASE=base + "/wiki/",
            SETER_OVERVIEW_MUSICBRAINZ_BASE=base + "/mb/",
            PYTHONPATH=str(ROOT),
        )
        self.env.pop("SETER_AI", None)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _handler(self):
        song = wiki_page("Yellow (Coldplay song)")[1]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/wiki/"):
                    title = unquote(self.path[len("/wiki/"):]).replace("_", " ")
                    if "Yellow (Coldplay song)" in title:
                        body = json.dumps(song).encode()
                        self.send_response(200)
                    else:
                        body = json.dumps({"detail": "Not found."}).encode()
                        self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/mb/"):
                    body = json.dumps(
                        {"recordings": [{"tags": [{"name": "rock", "count": 5}], "releases": []}]}
                    ).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        return Handler

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "seter_shuffle.cli", *args],
            capture_output=True, text=True, env=self.env, cwd=ROOT,
        )

    def test_fetch_overviews_writes_cache_and_reports(self):
        r = self.run_cli("fetch-overviews", "--library", str(self.lib))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 fetched", r.stdout)
        self.assertIn("1 failed", r.stdout)
        cached = self.dir / "ai" / "song-overviews" / "coldplay-yellow.txt"
        self.assertTrue(cached.exists())
        self.assertIn("Vibe:", cached.read_text())
        self.assertIn("slow, dreamy tempo", cached.read_text())
        # second run: everything cached, nothing fetched
        r = self.run_cli("fetch-overviews", "--library", str(self.lib))
        self.assertIn("1 already cached", r.stdout)
        self.assertIn("0 fetched", r.stdout)

    def test_fetch_overviews_limit(self):
        r = self.run_cli("fetch-overviews", "--library", str(self.lib), "--limit", "0")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 fetched", r.stdout)

    def test_ai_overviews_flag_and_env(self):
        from seter_shuffle.cli import _settings_from, build_parser
        args = build_parser().parse_args(["flow", "--library", "x.json", "--no-ai-overviews"])
        self.assertFalse(_settings_from(args).ai_overviews)
        args = build_parser().parse_args(["flow", "--library", "x.json", "--ai-overviews"])
        self.assertTrue(_settings_from(args).ai_overviews)
        args = build_parser().parse_args(["flow", "--library", "x.json"])
        env = dict(os.environ, SETER_AI_OVERVIEWS="0")
        old = os.environ.get("SETER_AI_OVERVIEWS")
        try:
            os.environ["SETER_AI_OVERVIEWS"] = "0"
            self.assertFalse(_settings_from(args).ai_overviews)
            os.environ["SETER_AI_OVERVIEWS"] = "garbage"
            self.assertTrue(_settings_from(args).ai_overviews)  # garbage reads as default
        finally:
            if old is None:
                os.environ.pop("SETER_AI_OVERVIEWS", None)
            else:
                os.environ["SETER_AI_OVERVIEWS"] = old


if __name__ == "__main__":
    unittest.main()
