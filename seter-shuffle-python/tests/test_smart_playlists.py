"""Unit tests for seter_shuffle.smart_playlists (Cloud-LLM Smart Vibe Playlists)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from unittest import mock

from seter_shuffle.smart_playlists import (
    BRIDGE_PLAYLIST_TAG,
    VIBE_THEMES,
    build_smart_playlist_prompt,
    gemini_bridge_status,
    generate_with_gemini,
    list_gemini_bridge_replies,
    mark_gemini_bridge_done,
    parse_llm_selection,
    read_clipboard_text,
    resolve_gemini_bridge_cli,
    resolve_gemini_api_key,
    save_gemini_api_key,
    select_bridge_playlist_reply,
    select_candidates,
    send_prompt_to_gemini_bridge,
    validate_smart_picks,
)
from seter_shuffle.song_overviews import overview_slug
from seter_shuffle.tracks import Track, track_from_dict

ROOT = Path(__file__).resolve().parents[1]


def _make_library(n: int = 20) -> list[Track]:
    tracks: list[Track] = []
    for i in range(n):
        tracks.append(
            track_from_dict(
                {
                    "persistent_id": f"ID{i:03d}",
                    "name": f"Song {i}",
                    "artist": f"Artist {i % 7}",
                    "genre": "Hip-Hop/Rap" if i % 2 == 0 else "Ambient",
                    "bpm": 140 if i % 2 == 0 else 72,
                    "duration_ms": 200_000,
                    "played_count": i,
                    "favorited": i % 3 == 0,
                    "enabled": True,
                    "disliked": False,
                }
            )
        )
    return tracks


class SmartPlaylistsTests(unittest.TestCase):
    def test_vibe_themes_and_candidate_dedupe_and_bound(self):
        self.assertEqual(
            set(VIBE_THEMES.keys()),
            {"hype", "chill", "focus", "late-night", "feel-good", "workout"},
        )
        tracks = _make_library(30)
        # Add duplicate song_key, disabled, and disliked tracks
        tracks.append(
            track_from_dict(
                {
                    "persistent_id": "DUP_SONG",
                    "name": "Song 0",
                    "artist": "Artist 0",
                    "genre": "Hip-Hop/Rap",
                    "duration_ms": 201_000,
                }
            )
        )
        tracks.append(
            track_from_dict(
                {"persistent_id": "DISABLED", "name": "Off", "artist": "X", "enabled": False}
            )
        )
        tracks.append(
            track_from_dict(
                {"persistent_id": "DISLIKED", "name": "No", "artist": "X", "disliked": True}
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            # Corrupt caches must NEVER be quarantined or modified!
            feat_file = ai_dir / "song-features.json"
            tag_file = ai_dir / "ai-tags.json"
            feat_file.write_text("{corrupt", encoding="utf-8")
            tag_file.write_text("{corrupt", encoding="utf-8")

            ov_dir = ai_dir / "song-overviews"
            ov_dir.mkdir()
            ov_path = ov_dir / (overview_slug("Artist 0", "Song 0") + ".txt")
            ov_path.write_text(
                "Artist 0 - Song 0\n\nVibe: driving bassline and punchy drums.\n",
                encoding="utf-8",
            )

            cands = select_candidates(
                tracks,
                theme="hype",
                ai_dir=ai_dir,
                max_candidates=12,
            )
            self.assertEqual(len(cands), 12)
            prompt_text = build_smart_playlist_prompt(cands, theme="hype", size=5)
            self.assertIn("Target vibe: Hype", prompt_text)
            self.assertIn("Return at most 5 IDs.", prompt_text)
            self.assertIn("Candidates (id|artist|title|genre|year|energy|mood|vibe):", prompt_text)
            cand_ids = {c.track.persistent_id for c in cands}
            self.assertNotIn("DISABLED", cand_ids)
            self.assertNotIn("DISLIKED", cand_ids)
            # Only one of ID000 / DUP_SONG survives
            self.assertFalse({"ID000", "DUP_SONG"}.issubset(cand_ids))
            self.assertFalse((ai_dir / "song-features.json.bad").exists())
            self.assertFalse((ai_dir / "ai-tags.json.bad").exists())
            self.assertTrue(feat_file.is_file())
            self.assertTrue(tag_file.is_file())

    def test_key_resolution_precedence_and_permission_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            ai_dir = Path(tmp)
            key_path = save_gemini_api_key("FILE_KEY_SECRET", ai_dir)
            self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)

            key, src, warns = resolve_gemini_api_key(ai_dir=ai_dir, env={})
            self.assertEqual(key, "FILE_KEY_SECRET")
            self.assertEqual(warns, [])

            # Broad permissions emit explicit warning
            os.chmod(key_path, 0o644)
            key, src, warns = resolve_gemini_api_key(ai_dir=ai_dir, env={})
            self.assertEqual(key, "FILE_KEY_SECRET")
            self.assertEqual(len(warns), 1)
            self.assertIn("chmod 600", warns[0])

            # Env precedence: SETER_GEMINI_API_KEY > GEMINI_API_KEY > file
            key, src, _ = resolve_gemini_api_key(
                ai_dir=ai_dir,
                env={"SETER_GEMINI_API_KEY": "SETER_KEY", "GEMINI_API_KEY": "GEM_KEY"},
            )
            self.assertEqual((key, src), ("SETER_KEY", "SETER_GEMINI_API_KEY"))

            key, src, _ = resolve_gemini_api_key(
                "ARG_KEY",
                ai_dir=ai_dir,
                env={"SETER_GEMINI_API_KEY": "SETER_KEY"},
            )
            self.assertEqual((key, src), ("ARG_KEY", "arg"))

    def test_mode1_generate_with_gemini_mock_http_post(self):
        tracks = _make_library(15)
        captured: dict[str, object] = {}

        def fake_post(url, headers, body):
            captured["url"] = url
            captured["headers"] = dict(headers)
            captured["body"] = json.loads(body.decode("utf-8"))
            reply_json = json.dumps(
                {
                    "playlist_title": "Hype Run",
                    "ids": ["ID000", "ID002", "UNKNOWN_ID", "ID004", "ID006", "ID008"],
                    "reasons": {"ID000": "high energy opener"},
                }
            )
            envelope = {
                "candidates": [{"content": {"parts": [{"text": reply_json}]}}]
            }
            return 200, json.dumps(envelope)

        with tempfile.TemporaryDirectory() as tmp:
            res = generate_with_gemini(
                tracks,
                theme="hype",
                size=5,
                ai_dir=tmp,
                api_key="SECRET_TOKEN_XYZ",
                http_post=fake_post,
                env={"SETER_GEMINI_BASE": "https://mock.gemini.test"},
            )
        self.assertEqual(
            captured["url"],
            "https://mock.gemini.test/v1beta/models/gemini-3.5-flash-lite:generateContent",
        )
        self.assertEqual(captured["headers"]["x-goog-api-key"], "SECRET_TOKEN_XYZ")
        self.assertEqual(res["ids"], ["ID000", "ID002", "ID004", "ID006", "ID008"])
        self.assertEqual(res["stats"]["dropped_unknown"], 1)
        self.assertEqual(res["reasons"]["ID000"], "high energy opener")

        # HTTP failure never leaks the API key
        def failing_post(_url, _headers, _body):
            return 403, "forbidden for key SECRET_TOKEN_XYZ"

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RuntimeError) as ctx:
                generate_with_gemini(
                    tracks,
                    theme="chill",
                    ai_dir=tmp,
                    api_key="SECRET_TOKEN_XYZ",
                    http_post=failing_post,
                )
            self.assertNotIn("SECRET_TOKEN_XYZ", str(ctx.exception))
            self.assertIn("[REDACTED]", str(ctx.exception))

    def test_mode2_parse_and_validate_fenced_dict_and_bare_ids(self):
        tracks = _make_library(12)
        tracks.append(
            track_from_dict(
                {
                    "persistent_id": "SAME_SONG",
                    "name": "Song 0",
                    "artist": "Artist 0",
                    "duration_ms": 200_500,
                }
            )
        )
        tracks.append(
            track_from_dict(
                {
                    "persistent_id": "INELIGIBLE",
                    "name": "Bad",
                    "artist": "Art",
                    "disliked": True,
                }
            )
        )

        # Fenced JSON object
        fenced = (
            "Here you go:\n```json\n"
            '{"ids": ["ID000", "SAME_SONG", "ID000", "INELIGIBLE", "FAKE", '
            '"ID001", "ID002", "ID003", "ID004", "ID005"], '
            '"reasons": {"ID000": "opener"}}\n```\n'
        )
        ids, reasons, _ = parse_llm_selection(fenced)
        selected, kept_reasons, stats = validate_smart_picks(
            ids, reasons, tracks, size=5
        )
        self.assertEqual(
            [t.persistent_id for t in selected],
            ["ID000", "ID001", "ID002", "ID003", "ID004"],
        )
        self.assertEqual(kept_reasons, {"ID000": "opener"})
        self.assertEqual(stats["dropped_dup_song"], 1)
        self.assertEqual(stats["dropped_dup_id"], 1)
        self.assertEqual(stats["dropped_ineligible"], 1)
        self.assertEqual(stats["dropped_unknown"], 1)
        self.assertEqual(stats["dropped_over_cap"], 1)

        # List of dicts
        list_dicts = json.dumps(
            [{"id": "ID001", "reason": "nice"}, {"persistent_id": "ID002"}]
        )
        ids2, reasons2, _ = parse_llm_selection(list_dicts)
        self.assertEqual(ids2, ["ID001", "ID002"])
        self.assertEqual(reasons2, {"ID001": "nice"})

        # Bare list of IDs
        ids3, reasons3, _ = parse_llm_selection('["ID003", "ID004"]')
        self.assertEqual(ids3, ["ID003", "ID004"])
        self.assertEqual(reasons3, {})

    def test_cli_export_prompt_and_import_round_trip(self):
        tracks = _make_library(10)
        records = [
            {
                "persistent_id": t.persistent_id,
                "name": t.name,
                "artist": t.artist,
                "genre": t.genre,
                "bpm": t.bpm,
                "duration_ms": 200_000,
                "played_count": t.played_count,
            }
            for t in tracks
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            lib = base / "lib.json"
            prompt_out = base / "prompt.txt"
            reply_in = base / "reply.json"
            order_json = base / "order.json"
            order_txt = base / "order.txt"
            lib.write_text(json.dumps(records), encoding="utf-8")

            proc_exp = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seter_shuffle.smart_playlists",
                    "export-prompt",
                    "--library",
                    str(lib),
                    "--vibe",
                    "rainy evening coffee shop",
                    "--size",
                    "6",
                    "--ai-dir",
                    tmp,
                    "--out",
                    str(prompt_out),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_exp.returncode, 0, proc_exp.stderr)
            prompt_text = prompt_out.read_text(encoding="utf-8")
            self.assertIn("rainy evening coffee shop", prompt_text)
            self.assertIn("ID000|", prompt_text)

            reply_in.write_text(
                json.dumps(
                    {
                        "playlist_title": "Rainy Coffee",
                        "ids": ["ID001", "ID003", "ID005", "ID007", "ID009"],
                        "reasons": {"ID001": "warm ambient feel"},
                    }
                ),
                encoding="utf-8",
            )
            proc_imp = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seter_shuffle.smart_playlists",
                    "import",
                    "--library",
                    str(lib),
                    "--input",
                    str(reply_in),
                    "--size",
                    "10",
                    "--out",
                    str(order_json),
                    "--order-txt",
                    str(order_txt),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_imp.returncode, 0, proc_imp.stderr)
            self.assertEqual(
                order_txt.read_text(encoding="utf-8").splitlines(),
                ["ID001", "ID003", "ID005", "ID007", "ID009"],
            )
            self.assertIn("Smart Vibe Playlist: Rainy Coffee (5 songs", proc_imp.stdout)

    def test_prompt_for_bridge_includes_reply_instructions(self):
        cands = select_candidates(_make_library(6), theme="chill", max_candidates=6)
        prompt = build_smart_playlist_prompt(cands, theme="chill", size=5, for_bridge=True)
        self.assertIn("post_handoff_note", prompt)
        self.assertIn(f"{BRIDGE_PLAYLIST_TAG},chill", prompt)

    def test_gemini_bridge_resolve_status_send_list_select_and_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_cli = Path(tmp) / "cli.mjs"
            fake_cli.write_text("// stub\n", encoding="utf-8")

            path, err = resolve_gemini_bridge_cli(
                env={"SETER_GEMINI_BRIDGE_CLI": str(fake_cli)},
                which_fn=lambda name: "/usr/local/bin/node" if name == "node" else None,
            )
            self.assertEqual(path, fake_cli)
            self.assertIsNone(err)

            missing_path, missing_err = resolve_gemini_bridge_cli(
                env={"SETER_GEMINI_BRIDGE_CLI": str(Path(tmp) / "nope.mjs")},
                which_fn=lambda _name: "/usr/local/bin/node",
            )
            self.assertIsNone(missing_path)
            self.assertIn("not found", missing_err or "")

            no_node, no_node_err = resolve_gemini_bridge_cli(
                env={"SETER_GEMINI_BRIDGE_CLI": str(fake_cli)},
                which_fn=lambda _name: None,
            )
            self.assertIsNone(no_node)
            self.assertIn("node is required", no_node_err or "")

            calls = []

            def fake_run(cmd, **_kw):
                calls.append(list(cmd))
                if cmd[2] == "status":
                    out = json.dumps(
                        {
                            "antigravity": {"attached": True},
                            "inbox": {"pendingForGemini": 1, "pendingForAntigravity": 2},
                            "oauth": {"clients": 1},
                        }
                    )
                elif cmd[2:4] == ["handoff", "send"]:
                    out = json.dumps({"id": "note-123", "title": "SeTeR Smart Playlist: SeTeR Hype"})
                elif cmd[2:4] == ["handoff", "list"]:
                    out = json.dumps(
                        {
                            "items": [
                                {
                                    "id": "unrelated-1",
                                    "body": "just a casual note, no json",
                                    "tags": ["other"],
                                    "createdAt": "2026-12-28T12:00:00Z",
                                },
                                {
                                    "id": "old-hype",
                                    "body": json.dumps({"playlist_title": "Old Hype", "ids": ["ID000"]}),
                                    "tags": [BRIDGE_PLAYLIST_TAG, "hype"],
                                    "createdAt": "2026-12-27T12:00:00Z",
                                },
                                {
                                    "id": "new-chill",
                                    "body": json.dumps(
                                        {
                                            "playlist_title": "New Chill",
                                            "ids": ["ID001", "ID003"],
                                            "reasons": {"ID001": "calm groove"},
                                        }
                                    ),
                                    "tags": [BRIDGE_PLAYLIST_TAG, "chill"],
                                    "createdAt": "2026-12-28T13:00:00Z",
                                },
                            ]
                        }
                    )
                elif cmd[2:4] == ["handoff", "done"]:
                    out = json.dumps({"id": cmd[4], "status": "done"})
                else:
                    raise AssertionError(f"unexpected cmd: {cmd}")
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

            st = gemini_bridge_status(
                env={"SETER_GEMINI_BRIDGE_CLI": str(fake_cli)},
                which_fn=lambda _name: "/usr/local/bin/node",
                runner=fake_run,
            )
            self.assertTrue(st["available"])
            self.assertTrue(st["attached"])
            self.assertEqual(st["pending_for_antigravity"], 2)

            sent = send_prompt_to_gemini_bridge(
                "prompt text",
                title="SeTeR Smart Playlist: SeTeR Hype",
                tags=("hype",),
                no_notify=True,
                bridge_cli=fake_cli,
                runner=fake_run,
            )
            self.assertEqual(sent["id"], "note-123")
            self.assertIn("--no-notify", calls[-1])
            self.assertIn(f"{BRIDGE_PLAYLIST_TAG},hype", calls[-1])

            items = list_gemini_bridge_replies(bridge_cli=fake_cli, runner=fake_run)
            self.assertEqual(len(items), 3)

            # Without theme filter: skips unrelated note and picks newest tagged playlist reply
            best = select_bridge_playlist_reply(items)
            self.assertIsNotNone(best)
            self.assertEqual(best[0]["id"], "new-chill")
            self.assertEqual(best[1], ["ID001", "ID003"])
            self.assertEqual(best[3], "New Chill")

            # With theme filter: prefers matching theme tag over newer unrelated theme
            hype_pick = select_bridge_playlist_reply(items, theme="hype")
            self.assertIsNotNone(hype_pick)
            self.assertEqual(hype_pick[0]["id"], "old-hype")

            # Explicit ID lookup
            explicit = select_bridge_playlist_reply(items, item_id="old-hype")
            self.assertIsNotNone(explicit)
            self.assertEqual(explicit[0]["id"], "old-hype")

            done = mark_gemini_bridge_done("new-chill", bridge_cli=fake_cli, runner=fake_run)
            self.assertEqual(done["status"], "done")

    def test_clipboard_import_helper(self):
        with mock.patch("seter_shuffle.smart_playlists.shutil.which", return_value="/usr/bin/pbpaste"):
            text = read_clipboard_text(
                runner=lambda cmd, **_kw: subprocess.CompletedProcess(
                    cmd, 0, stdout='{"ids": ["ID001"]}', stderr=""
                )
            )
            self.assertEqual(text, '{"ids": ["ID001"]}')
        with mock.patch("seter_shuffle.smart_playlists.shutil.which", return_value=None):
            with self.assertRaises(RuntimeError):
                read_clipboard_text()


if __name__ == "__main__":
    unittest.main()
