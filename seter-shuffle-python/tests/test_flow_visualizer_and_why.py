"""Unit tests for seter_shuffle.explain (Flow visualizer + --why explainers)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from seter_shuffle.ai_tags import track_signature
from seter_shuffle.explain import (
    explain_flow_pick,
    explain_rediscover_pick,
    flow_arc_visualizer,
    load_ai_tags_readonly,
    load_flow_context_readonly,
)
from seter_shuffle.features_store import FusedFeatures, SourceFeature
from seter_shuffle.flow import AiTag, flow_energy, flow_target_energy
from seter_shuffle.rediscover import rediscover_weight
from seter_shuffle.settings import Settings
from seter_shuffle.tracks import Track, track_from_dict

NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _track(pid: str, **fields: object) -> Track:
    data: dict[str, object] = {
        "persistent_id": pid,
        "name": f"Track {pid}",
        "artist": f"Artist {pid}",
        "genre": "Pop",
        "played_count": 0,
    }
    data.update(fields)
    return track_from_dict(data)


class FlowArcVisualizerTests(unittest.TestCase):
    def test_empty_returns_empty_list(self):
        self.assertEqual(flow_arc_visualizer([], []), [])

    def test_renders_curve_targets_axis_peak_disagreements_moods_and_ruler(self):
        tracks = [_track(f"T{i}") for i in range(6)]
        energies = [45, 60, 92, 80, 55, 40]
        targets = [flow_target_energy(i + 1, len(tracks), shape="arc") for i in range(6)]
        moods = ["calm", "mellow", "euphoric", "driving", "upbeat", "dark"]
        disagreements = [False, False, True, False, False, False]

        lines = flow_arc_visualizer(
            tracks,
            energies,
            shape="arc",
            target_energies=targets,
            moods=moods,
            disagreements=disagreements,
            width=18,
            height=6,
            use_color=False,
        )
        joined = "\n".join(lines)
        self.assertNotIn("\x1b", joined)
        self.assertIn("│", joined)
        self.assertIn("█", joined)
        self.assertIn("·", joined)
        self.assertIn("^ #3 (92)", joined)
        self.assertIn("#1", joined)
        self.assertIn("#6", joined)
        self.assertIn(" ! │", joined)
        self.assertIn("!", joined)
        self.assertIn("md │", joined)
        for code in ("C", "M", "E", "D", "U", "K"):
            self.assertIn(code, joined)
        self.assertIn("Moods: C=calm M=mellow U=upbeat D=driving K=dark E=euphoric", joined)

    def test_use_color_emits_ansi_when_enabled(self):
        tracks = [_track("A"), _track("B"), _track("C")]
        lines = flow_arc_visualizer(
            tracks, [40, 85, 50], width=12, height=5, use_color=True
        )
        self.assertIn("\x1b[", "\n".join(lines))

    def test_read_only_on_corrupt_caches_never_quarantines(self):
        with tempfile.TemporaryDirectory() as raw:
            ai_dir = Path(raw)
            feat = ai_dir / "song-features.json"
            tags = ai_dir / "ai-tags.json"
            feat.write_text("{broken json", encoding="utf-8")
            tags.write_text("{broken tags", encoding="utf-8")

            tracks = [_track("A"), _track("B"), _track("C")]
            fused_map, ai_tags, dis_map = load_flow_context_readonly(tracks, ai_dir)
            self.assertEqual(fused_map, {})
            self.assertEqual(ai_tags, {})
            self.assertEqual(dis_map, {})
            self.assertTrue(feat.is_file())
            self.assertTrue(tags.is_file())
            self.assertFalse((ai_dir / "song-features.json.bad").exists())
            self.assertFalse((ai_dir / "ai-tags.json.bad").exists())

            entries, status = load_ai_tags_readonly(tags)
            self.assertEqual(entries, {})
            self.assertEqual(status, "unreadable")
            self.assertFalse((ai_dir / "ai-tags.json.bad").exists())

    def test_visualizer_reads_valid_ai_dir_readonly(self):
        with tempfile.TemporaryDirectory() as raw:
            ai_dir = Path(raw)
            t1 = _track("A", bpm=120)
            t2 = _track("B", bpm=140)
            feat_payload = {
                "format": 1,
                "entries": {
                    "B": {
                        "sources": {
                            "reccobeats": {"energy": 88, "confidence": 0.8, "fetched_at": "2026-05-01"},
                            "apple_preview": {"energy": 40, "confidence": 0.6, "fetched_at": "2026-05-01"},
                        }
                    }
                },
            }
            (ai_dir / "song-features.json").write_text(
                json.dumps(feat_payload), encoding="utf-8"
            )
            fused_map, _, _ = load_flow_context_readonly([t1, t2], ai_dir)
            sig1 = track_signature(t1)
            sig2 = track_signature(t2, None, fused_map["B"].feature_hash())
            (ai_dir / "ai-tags.json").write_text(
                json.dumps(
                    {
                        "format": 1,
                        "entries": {
                            "A": {"energy": 55, "mood": "calm", "sig": sig1},
                            "B": {"energy": 82, "mood": "driving", "sig": sig2},
                        },
                    }
                ),
                encoding="utf-8",
            )
            lines = flow_arc_visualizer(
                [t1, t2], [55, 82], width=10, height=4, ai_dir=ai_dir
            )
            joined = "\n".join(lines)
            self.assertIn(" ! │", joined)
            self.assertIn("md │", joined)
            self.assertIn("C", joined)
            self.assertIn("D", joined)


class ExplainPickTests(unittest.TestCase):
    def test_explain_flow_pick_with_bpm_measured_ai_mood_and_recency(self):
        track = _track(
            "T1",
            bpm=132,
            genre="Pop",
            played_count=25,
            played_date="2026-05-20T00:00:00Z",
        )
        fused = FusedFeatures(
            energy=80.0,
            confidence=0.85,
            sources=(
                SourceFeature("reccobeats", 80.0, 0.85, "2026-05-01"),
            ),
            disagreement=False,
            max_gap=0.0,
            panel={},
        )
        settings = Settings(ai_enabled=True, ai_blend=0.6, ai_mood_cost=4, flow_skip_recent_days=7)
        heur = flow_energy(track, now=NOW)
        text = explain_flow_pick(
            track,
            position=2,
            total=10,
            target_energy=75.0,
            settings=settings,
            now=NOW,
            fused=fused,
            ai_tag=AiTag(energy=85, mood="driving"),
            prev_mood="calm",
        )
        self.assertIn(f"heuristic {heur} (BPM 132)", text)
        self.assertIn("measured 80 (reccobeats conf 0.85)", text)
        self.assertIn("AI 85 (blend 0.6)", text)
        self.assertIn("target 75", text)
        self.assertIn("mood: calm->driving (cost 4)", text)
        self.assertIn("played 12d ago (skip_recent: 7d)", text)

    def test_explain_flow_pick_fallback_never_played_skip_off(self):
        track = _track("T2", genre="Indie Rock", name="Song (Acoustic)")
        text = explain_flow_pick(
            track,
            position=1,
            total=5,
            target_energy=45.0,
            settings=Settings(flow_skip_recent_days=0),
            now=NOW,
        )
        self.assertIn("fallback group 1", text)
        self.assertIn("subgenre indie rock", text)
        self.assertIn("markers acoustic", text)
        self.assertIn("never played (skip_recent: off)", text)

    def test_explain_rediscover_pick_matches_weight_formula(self):
        track = _track(
            "R1",
            played_count=6,
            favorited=True,
            rating=100,
            skipped_count=2,
            played_date="2025-12-01T00:00:00Z",
        )
        settings = Settings(stale_days=60, rediscover_cooldown_days=14)
        expected_weight = rediscover_weight(track, NOW, settings)
        text = explain_rediscover_pick(
            track,
            now=NOW,
            settings=settings,
            history_ids=set(),
        )
        self.assertIn(f"weight {expected_weight:.2f}:", text)
        self.assertIn("plays_base 4", text)
        self.assertIn("fav 3", text)
        self.assertIn("rating 2", text)
        self.assertIn("skip_div 2", text)
        self.assertIn("cooldown: 14d clear", text)

        off_text = explain_rediscover_pick(
            track,
            now=NOW,
            settings=Settings(rediscover_cooldown_days=0),
        )
        self.assertIn("cooldown: off", off_text)


if __name__ == "__main__":
    unittest.main()
