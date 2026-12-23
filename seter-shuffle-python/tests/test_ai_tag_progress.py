"""Live AI-tag progress lines (Spencer, 2026-12-13).

While Flow fetches AI tags, each song is listed as it is fetched:
running count and total, artist and title, fetched energy and mood
when available, flushed immediately so it shows during the run in
the terminal and the daily log, not only in the final summary.
Cached songs get no individual line. Failures are listed as they
happen too.

The key proof is timing: a fake `fm` runner snapshots the progress
lines at the start of every respond call, so a build that buffered
the lines until the end (or only printed the summary) fails here.
"""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from seter_shuffle.ai_tags import FlowTagger, FmClient, TagCache
from seter_shuffle.flow import AiTag
from seter_shuffle.tracks import Track

ITEM_SCHEMA = '{"type":"object","properties":{"n":{"type":"integer"},"energy":{"type":"integer"},"mood":{"type":"string"}}}'
BATCH_SCHEMA = '{"type":"object","properties":{"tags":{"type":"array","items":' + ITEM_SCHEMA + "}}}"


def tr(pid, name=None, artist="A", **kw):
    return Track(persistent_id=pid, name=name or pid, artist=artist,
                 genre="Pop", year=2020, **kw)


class FakeFm:
    """Runner standing in for `fm`; snapshots progress lines per call."""

    def __init__(self, lines, mode="ok", mood="upbeat"):
        self.lines = lines          # the tagger's progress sink
        self.mode = mode
        self.mood = mood
        self.snapshots = []         # len(lines) at each respond call
        self.respond_calls = 0

    def __call__(self, argv, stdin):
        if argv[1] == "schema":
            return 0, (BATCH_SCHEMA if "--array" in argv else ITEM_SCHEMA), ""
        self.respond_calls += 1
        self.snapshots.append(len(self.lines))
        if self.mode == "fail":
            return 1, "", "boom"
        if self.mode == "license_on_single" and "item" in argv[argv.index("--schema") + 1]:
            return 1, "", "You must accept the license: sudo fm license"
        rows = [l for l in stdin.splitlines()
                if l.strip() and l.split("|")[0].strip().isdigit()]
        tags = []
        for line in rows:
            n = int(line.split("|")[0])
            tag = {"n": n, "energy": 40 + n}
            if self.mood is not None:
                tag["mood"] = self.mood
            tags.append(tag)
        if self.mode in ("drop_last", "license_on_single") and len(tags) > 1:
            tags = tags[:-1]
        if "item" in argv[argv.index("--schema") + 1]:
            return 0, json.dumps(tags[0]), ""
        return 0, json.dumps({"tags": tags}), ""


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.lines = []

    def tagger(self, fm, **kw):
        client = FmClient(self.dir, runner=fm)
        return FlowTagger(TagCache(self.dir / "ai-tags.json"), client,
                          log=lambda m: None, progress=self.lines.append, **kw)

    def test_lines_are_emitted_during_tagging_not_at_the_end(self):
        fm = FakeFm(self.lines)
        tracks = [tr(f"t{i}", name=f"Song {i}", artist=f"Artist {i}")
                  for i in range(4)]
        out = self.tagger(fm, batch_size=2)(tracks)
        self.assertEqual(len(out), 4)
        # At the second batch call, the first batch's two lines were
        # already out. Buffered-until-the-end would snapshot 0 here.
        self.assertEqual(fm.snapshots, [0, 2])
        self.assertEqual(self.lines, [
            "AI tag 1/4: Artist 0 - Song 0 (energy 41, mood upbeat)",
            "AI tag 2/4: Artist 1 - Song 1 (energy 42, mood upbeat)",
            "AI tag 3/4: Artist 2 - Song 2 (energy 41, mood upbeat)",
            "AI tag 4/4: Artist 3 - Song 3 (energy 42, mood upbeat)",
        ])

    def test_cached_songs_get_no_line_and_total_counts_only_fetches(self):
        cache = TagCache(self.dir / "ai-tags.json")
        cached = tr("c0", name="Cached Song", artist="Old Artist")
        cache.put(cached, AiTag(55, "calm"))
        cache.save()
        fm = FakeFm(self.lines)
        out = self.tagger(fm, batch_size=20)(
            [cached, tr("t1", name="New Song", artist="New Artist")])
        self.assertEqual(len(out), 2)
        self.assertEqual(self.lines, [
            "AI tag 1/1: New Artist - New Song (energy 41, mood upbeat)",
        ])
        # A fully cached run fetches nothing and lists nothing.
        self.lines.clear()
        fm2 = FakeFm(self.lines)
        self.tagger(fm2, batch_size=20)(
            [cached, tr("t1", name="New Song", artist="New Artist")])
        self.assertEqual(self.lines, [])
        self.assertEqual(fm2.respond_calls, 0)

    def test_failures_are_listed_as_they_happen(self):
        fm = FakeFm(self.lines, mode="fail")
        t = self.tagger(fm, batch_size=2, max_consecutive_failures=5)
        out = t([tr("a", name="First", artist="X"),
                 tr("b", name="Second", artist="Y")])
        self.assertEqual(out, {})
        self.assertEqual(self.lines, [
            "AI tag 1/2: X - First (failed, keeping heuristic energy)",
            "AI tag 2/2: Y - Second (failed, keeping heuristic energy)",
        ])
        self.assertEqual(t.stats["failed"], 2)

    def test_retry_success_lists_after_the_batch_lines(self):
        fm = FakeFm(self.lines, mode="drop_last")
        out = self.tagger(fm, batch_size=3)(
            [tr(f"t{i}", name=f"Song {i}", artist="A") for i in range(3)])
        self.assertEqual(len(out), 3)
        # Batch returned songs 0 and 1; song 2 was retried alone and
        # its line came when that retry returned, still 3/3.
        self.assertEqual([l.split(":")[0] for l in self.lines],
                         ["AI tag 1/3", "AI tag 2/3", "AI tag 3/3"])
        self.assertIn("Song 2", self.lines[2])

    def test_energy_without_mood_still_lists(self):
        fm = FakeFm(self.lines, mood=None)
        self.tagger(fm, batch_size=20)([tr("a", name="Song", artist="X")])
        self.assertEqual(self.lines,
                         ["AI tag 1/1: X - Song (energy 41)"])

    def test_unavailable_mid_chunk_keeps_fetched_songs_and_lists_failure(self):
        # Batch tags 2 of 3, the single retry hits the license wall:
        # the 2 fetched songs stay tagged (their lines already went
        # out), the retried song lists as failed, the rest is skipped
        # under the stopped line instead of listed one by one.
        fm = FakeFm(self.lines, mode="license_on_single")
        t = self.tagger(fm, batch_size=3)
        out = t([tr(f"t{i}", name=f"Song {i}", artist="A") for i in range(5)])
        self.assertEqual(sorted(out), ["t0", "t1"])
        self.assertIn("sudo fm license", t.stopped)
        self.assertEqual(len(self.lines), 3)
        self.assertIn("(failed,", self.lines[2])
        self.assertIn("Song 2", self.lines[2])
        self.assertEqual(t.stats["tagged"], 2)
        self.assertEqual(t.stats["failed"], 1)
        self.assertEqual(t.stats["skipped"], 2)
        self.assertEqual(len(TagCache(self.dir / "ai-tags.json").entries), 2)

    def test_default_progress_flushes_every_line_to_stderr(self):
        class RecordingStderr(io.StringIO):
            flushes = 0

            def flush(self):
                self.flushes += 1
                super().flush()

        stderr = RecordingStderr()
        fm = FakeFm([])
        client = FmClient(self.dir, runner=fm)
        tagger = FlowTagger(TagCache(self.dir / "ai-tags.json"), client,
                            batch_size=2)
        with mock.patch.object(sys, "stderr", stderr):
            tagger([tr(f"t{i}", name=f"Song {i}", artist="A")
                    for i in range(4)])
        text = stderr.getvalue()
        self.assertEqual(text.count("AI tag "), 4)
        self.assertIn("AI tag 4/4: A - Song 3", text)
        # One flush per line at minimum, so a piped daily log sees
        # each line as it happens instead of in one buffered dump.
        self.assertGreaterEqual(stderr.flushes, 4)


class CliProgressTests(unittest.TestCase):
    """Real subprocess path: progress precedes the summary on stderr,
    and --quiet suppresses both (errors only)."""

    FAKE_FM = r'''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
if a[0] == "schema":
    item = {"type": "object", "properties": {"n": {"type": "integer"}, "energy": {"type": "integer"}, "mood": {"type": "string"}}}
    out = {"type": "object", "properties": {"tags": {"type": "array", "items": item}}} if "--array" in a else item
    print(json.dumps(out)); sys.exit(0)
rows = [l for l in sys.stdin.read().splitlines() if l.strip()]
tags = [{"n": int(r.split("|")[0]), "energy": 90, "mood": "driving"} for r in rows]
print(json.dumps({"tags": tags}) if "batch" in a[a.index("--schema") + 1] else json.dumps(tags[0]))
'''

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        (d / "bin").mkdir()
        fm = d / "bin" / "fm"
        fm.write_text(self.FAKE_FM, encoding="utf-8")
        fm.chmod(fm.stat().st_mode | stat.S_IXUSR)
        lib = [
            {"persistent_id": f"t{i}", "name": f"Song {i}",
             "artist": f"Artist {i}", "genre": "Pop",
             "year": 2000 + i % 20, "bpm": 100 + i, "played_count": i % 4,
             "played_date": "2020-01-01T00:00:00Z",
             "date_added": "2019-01-01T00:00:00Z"}
            for i in range(40)
        ]
        self.lib = d / "lib.json"
        self.lib.write_text(json.dumps({"tracks": lib}), encoding="utf-8")
        self.env = dict(os.environ,
                        PATH=f"{d / 'bin'}{os.pathsep}{os.environ['PATH']}",
                        SETER_AI_DIR=str(d / "ai"), PYTHONPATH=str(ROOT))
        self.env.pop("SETER_AI", None)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "seter_shuffle.cli", *args],
            capture_output=True, text=True, env=self.env, cwd=ROOT)

    def test_flow_lists_each_fetched_song_before_the_summary(self):
        r = self.run_cli("flow", "--library", str(self.lib), "--seed", "3",
                         "--ai", "--flow-size", "10")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stderr.splitlines()
        progress = [l for l in lines if l.startswith("AI tag ")]
        self.assertTrue(progress, r.stderr)
        self.assertRegex(progress[0],
                         r"^AI tag 1/\d+: Artist \d+ - Song \d+ "
                         r"\(energy 90, mood driving\)$")
        total = int(progress[0].split("/")[1].split(":")[0])
        self.assertEqual(len(progress), total)
        self.assertTrue(progress[-1].startswith(f"AI tag {total}/{total}:"))
        # Every progress line lands before the final summary line.
        summary_at = next(i for i, l in enumerate(lines)
                          if l.startswith("AI tags:"))
        self.assertLess(lines.index(progress[-1]), summary_at)

    def test_flow_quiet_suppresses_progress_and_summary(self):
        r = self.run_cli("flow", "--library", str(self.lib), "--seed", "3",
                         "--ai", "--flow-size", "10", "--quiet")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("AI tag ", r.stderr)
        self.assertNotIn("AI tags:", r.stderr)


if __name__ == "__main__":
    unittest.main()
