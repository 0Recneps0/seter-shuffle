"""Tests for single-pass song-overviews directory indexing."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seter_shuffle.ai_tags import CACHE_FORMAT as TAG_CACHE_FORMAT
from seter_shuffle.ai_tags import track_signature
from seter_shuffle.explain import load_flow_context_readonly
from seter_shuffle.smart_playlists import select_candidates
from seter_shuffle.song_overviews import (
    OverviewStore,
    fetch_missing_overviews,
    list_overview_filenames,
    overview_slug,
)
from seter_shuffle.terminal_ui import read_feature_coverage
from seter_shuffle.tracks import Track


def _track(pid: str, artist: str, name: str, **kwargs) -> Track:
    return Track(persistent_id=pid, artist=artist, name=name, **kwargs)


class OverviewLookupEfficiencyTests(unittest.TestCase):
    def test_list_overview_filenames_filters_and_handles_missing_or_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "does-not-exist"
            self.assertEqual(list_overview_filenames(missing), frozenset())

            plain_file = root / "not-a-dir"
            plain_file.write_text("x", encoding="utf-8")
            self.assertEqual(list_overview_filenames(plain_file), frozenset())

            ov_dir = root / "song-overviews"
            ov_dir.mkdir()
            (ov_dir / "valid.txt").write_text("Artist - Song\nVibe: upbeat\n", encoding="utf-8")
            (ov_dir / "ignore.json").write_text("{}", encoding="utf-8")
            (ov_dir / "folder.txt").mkdir()
            target = root / "external.txt"
            target.write_text("linked", encoding="utf-8")
            os.symlink(target, ov_dir / "linked.txt")
            os.symlink(root / "missing-target.txt", ov_dir / "broken.txt")

            self.assertEqual(
                list_overview_filenames(ov_dir),
                frozenset({"valid.txt", "linked.txt"}),
            )

    def test_fetch_missing_overviews_skips_exists_for_uncached_and_refetches_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            ov_dir = Path(tmp) / "song-overviews"
            store = OverviewStore(ov_dir)
            cached = _track("1", "Artist A", "Cached Song")
            empty = _track("2", "Artist B", "Empty File")
            missing = _track("3", "Artist C", "Missing Song")
            blank = _track("4", "", "")
            store.put(cached, "Artist A - Cached Song\n\nVibe: warm groove\n")
            empty_path = store.path_for(empty)
            empty_path.write_text("   \n", encoding="utf-8")

            calls: list[str] = []
            orig_exists = store.exists

            def spy_exists(track: Track) -> bool:
                calls.append(track.persistent_id)
                return orig_exists(track)

            def fake_get(url: str, _headers: dict[str, str]) -> tuple[int, str]:
                if "wikipedia.org" in url:
                    return 200, json.dumps({
                        "description": "song",
                        "extract": "An energetic driving song with steady drums.",
                    })
                return 200, json.dumps({"recordings": []})

            with mock.patch.object(store, "exists", side_effect=spy_exists):
                stats = fetch_missing_overviews(
                    [cached, empty, missing, blank],
                    store,
                    http_get=fake_get,
                    sleep=lambda _s: None,
                )

            self.assertEqual(calls, ["1", "2"])
            self.assertEqual(
                stats,
                {"checked": 4, "cached": 1, "fetched": 2, "failed": 0, "skipped": 1},
            )
            self.assertTrue((store.path_for(empty)).read_text(encoding="utf-8").strip())
            self.assertTrue((store.path_for(missing)).read_text(encoding="utf-8").strip())

    def test_fetch_missing_overviews_skips_slug_when_dir_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = OverviewStore(Path(tmp) / "empty-overviews")
            tracks = [_track(f"T{i}", f"Artist {i}", f"Song {i}") for i in range(10)]
            with mock.patch(
                "seter_shuffle.song_overviews.overview_slug",
                wraps=overview_slug,
            ) as slug_spy:
                stats = fetch_missing_overviews(
                    tracks,
                    store,
                    http_get=lambda _u, _h: (404, ""),
                    sleep=lambda _s: None,
                    limit=0,
                )
            self.assertEqual(slug_spy.call_count, 0)
            self.assertEqual(stats["checked"], 10)
            self.assertEqual(stats["cached"], 0)

    def test_select_candidates_only_reads_existing_overviews(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            ov_dir = ai_dir / "song-overviews"
            ov_dir.mkdir()
            tracks = [
                _track(f"T{i:03d}", f"Artist {i}", f"Song {i}", genre="Pop")
                for i in range(30)
            ]
            # Only one overview exists on disk.
            target = tracks[7]
            ov_text = "Artist 7 - Song 7\n\nVibe: euphoric dance anthem with synth pulse\n"
            ov_file = ov_dir / (overview_slug(target.artist, target.name) + ".txt")
            ov_file.write_text(ov_text, encoding="utf-8")

            # Read real Path.read_text calls targeting song-overviews.
            read_targets: list[Path] = []
            orig_read_text = Path.read_text

            def spy_read_text(self: Path, *args, **kwargs):
                if self.parent == ov_dir:
                    read_targets.append(self)
                return orig_read_text(self, *args, **kwargs)

            with mock.patch.object(Path, "read_text", spy_read_text):
                cands = select_candidates(tracks, theme="hype", ai_dir=ai_dir, max_candidates=30)

            self.assertEqual(read_targets, [ov_file])
            matched = [c for c in cands if c.track.persistent_id == "T007"]
            self.assertEqual(len(matched), 1)
            self.assertIn("euphoric dance anthem", matched[0].vibe_line)

    def test_select_candidates_skips_slug_when_overviews_dir_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracks = [_track(f"T{i}", f"Artist {i}", f"Song {i}") for i in range(25)]
            with mock.patch(
                "seter_shuffle.smart_playlists.overview_slug",
                wraps=overview_slug,
            ) as slug_spy:
                cands = select_candidates(tracks, theme="chill", ai_dir=tmp, max_candidates=10)
            self.assertEqual(slug_spy.call_count, 0)
            self.assertEqual(len(cands), 10)

    def test_load_flow_context_scans_overviews_lazily_and_skips_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            ov_dir = ai_dir / "song-overviews"
            ov_dir.mkdir()
            t_hit = _track("HIT", "Artist Hit", "Glow", genre="Pop")
            t_miss = _track("MISS", "Artist Miss", "Drift", genre="Jazz")
            ov_text = "Artist Hit - Glow\n\nVibe: bright upbeat pop\n"
            ov_file = ov_dir / (overview_slug(t_hit.artist, t_hit.name) + ".txt")
            ov_file.write_text(ov_text, encoding="utf-8")

            tag_cache = {
                "format": TAG_CACHE_FORMAT,
                "entries": {
                    "HIT": {
                        "energy": 78,
                        "mood": "upbeat",
                        "sig": track_signature(t_hit, ov_text.strip(), ""),
                    },
                    "MISS": {
                        "energy": 35,
                        "mood": "calm",
                        "sig": track_signature(t_miss, None, ""),
                    },
                },
            }
            (ai_dir / "ai-tags.json").write_text(json.dumps(tag_cache), encoding="utf-8")

            read_targets: list[Path] = []
            orig_read_text = Path.read_text

            def spy_read_text(self: Path, *args, **kwargs):
                if self.parent == ov_dir:
                    read_targets.append(self)
                return orig_read_text(self, *args, **kwargs)

            with mock.patch(
                "seter_shuffle.explain.list_overview_filenames",
                wraps=list_overview_filenames,
            ) as scan_spy, mock.patch.object(Path, "read_text", spy_read_text):
                _fused, ai_tags, _dis = load_flow_context_readonly(
                    [t_hit, t_miss], ai_dir, overviews_enabled=True
                )

            self.assertEqual(scan_spy.call_count, 1)
            self.assertEqual(read_targets, [ov_file])
            self.assertEqual(set(ai_tags.keys()), {"HIT", "MISS"})
            self.assertEqual(ai_tags["HIT"].mood, "upbeat")
            self.assertEqual(ai_tags["MISS"].mood, "calm")

            # No scan when overviews are disabled.
            with mock.patch("seter_shuffle.explain.list_overview_filenames", wraps=list_overview_filenames) as scan_spy2:
                load_flow_context_readonly([t_hit, t_miss], ai_dir, overviews_enabled=False)
            self.assertEqual(scan_spy2.call_count, 0)

    def test_read_feature_coverage_counts_txt_files_via_scandir(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            ov_dir = ai_dir / "song-overviews"
            ov_dir.mkdir()
            (ov_dir / "a.txt").write_text("ok", encoding="utf-8")
            (ov_dir / "b.txt").write_text("ok", encoding="utf-8")
            (ov_dir / "skip.md").write_text("no", encoding="utf-8")
            (ov_dir / "folder.txt").mkdir()
            os.symlink(ai_dir / "gone.txt", ov_dir / "broken.txt")

            cov = read_feature_coverage(ai_dir)
            self.assertEqual(cov.status, "empty")
            self.assertEqual(cov.overviews_count, 2)


if __name__ == "__main__":
    unittest.main()
