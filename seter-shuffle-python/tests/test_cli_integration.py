"""End-to-end CLI & run.sh integration tests for M5 features.

Covers:
- `fetch-data` (recommended/all/overviews, Deezer sunset hint, --quiet)
- `hygiene` (CLI + run.sh)
- `snapshots` (CLI list/diff + run.sh)
- `smart-playlist` (themes, export-prompt, import, Gemini generate via local HTTP)
- `flowPreview --why` + annotated arc visualizer (and unchanged without --why)
- `rediscover-preview --why` (and unchanged without --why)
- `flow --preset` & `flowPreview --preset` (in-memory only, disk untouched)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "sample-library.json"


def _write_library(path: Path, tracks: list[dict]) -> None:
    path.write_text(json.dumps({"tracks": tracks}), encoding="utf-8")


def _sample_tracks(n: int = 16) -> list[dict]:
    bpms = [72, 92, 114, 136, 158, 174]
    genres = ["Pop", "Rock", "Jazz", "Electronic"]
    rows = []
    for i in range(n):
        rows.append(
            {
                "persistent_id": f"ID{i:02d}",
                "name": f"Song {i}",
                "artist": f"Artist {i % 8}",
                "album": f"Album {i % 4}",
                "genre": genres[i % len(genres)],
                "year": 2005 + (i % 15),
                "bpm": bpms[i % len(bpms)],
                "played_count": i % 5,
                "rating": 80 if i % 3 == 0 else 60,
                "favorited": i % 4 == 0,
                "duration_ms": 200000 + i * 1000,
                "played_date": "2025-01-10T00:00:00Z",
                "date_added": "2024-01-01T00:00:00Z",
            }
        )
    return rows


class CliNewCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.ai_dir = self.base / "ai"
        self.ai_dir.mkdir()
        self.state_dir = self.base / "state"
        self.state_dir.mkdir()
        self.lib = self.base / "lib.json"
        _write_library(self.lib, _sample_tracks(18))

    def _run_cli(
        self, *args: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["SETER_AI_DIR"] = str(self.ai_dir)
        env["SETER_STATE_DIR"] = str(self.state_dir)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-m", "seter_shuffle.cli", *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    def test_flow_preview_why_and_visualizer_leaving_default_unchanged(self) -> None:
        plain = self._run_cli(
            "flowPreview", "--library", str(self.lib), "--seed", "7"
        )
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("sources:", plain.stdout)
        self.assertNotIn("Moods:", plain.stdout)
        self.assertNotIn("│", plain.stdout)

        why = self._run_cli(
            "flowPreview",
            "--library",
            str(self.lib),
            "--seed",
            "7",
            "--why",
            "--ai-dir",
            str(self.ai_dir),
        )
        self.assertEqual(why.returncode, 0, why.stderr)
        self.assertIn("sources: heuristic", why.stdout)
        self.assertIn("target ", why.stdout)
        self.assertIn("│", why.stdout)
        self.assertIn("^ #", why.stdout)
        # Transition report still precedes the annotated arc visualizer.
        self.assertLess(
            why.stdout.index("Flow transitions:"),
            why.stdout.index("│"),
        )

    def test_rediscover_preview_why_and_default_unchanged(self) -> None:
        plain = self._run_cli(
            "rediscover-preview", "--library", str(FIXTURE), "--seed", "42"
        )
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("plays_base", plain.stdout)

        why = self._run_cli(
            "rediscover-preview",
            "--library",
            str(FIXTURE),
            "--seed",
            "42",
            "--why",
        )
        self.assertEqual(why.returncode, 0, why.stderr)
        self.assertIn("plays_base", why.stdout)
        self.assertIn("cooldown:", why.stdout)

    def test_flow_and_flow_preview_preset_in_memory_only(self) -> None:
        out_json = self.base / "flow_preset.json"
        res = self._run_cli(
            "flowPreview",
            "--library",
            str(self.lib),
            "--seed",
            "3",
            "--preset",
            "Morning Walk",
            "--out",
            str(out_json),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        # Morning Walk sets flow_size=35; library has 18 tracks.
        self.assertEqual(payload["count"], 18)
        # Disk options must remain untouched by --preset.
        self.assertFalse((self.ai_dir / "flow-shape").exists())
        self.assertFalse((self.ai_dir / "flow-size").exists())

        out_flow = self.base / "flow_fall.json"
        res_flow = self._run_cli(
            "flow",
            "--library",
            str(self.lib),
            "--seed",
            "3",
            "--preset",
            "Late Night",
            "--size",
            "12",
            "--out",
            str(out_flow),
        )
        self.assertEqual(res_flow.returncode, 0, res_flow.stderr)
        self.assertEqual(json.loads(out_flow.read_text())["count"], 12)
        self.assertFalse((self.ai_dir / "flow-shape").exists())

        bad = self._run_cli(
            "flow", "--library", str(self.lib), "--preset", "NoSuchPreset"
        )
        self.assertEqual(bad.returncode, 2)

    def test_hygiene_command_outputs_report_and_json(self) -> None:
        dup_tracks = _sample_tracks(4)
        dup_tracks.append(
            {
                "persistent_id": "ID_DUP",
                "name": "Song 0",
                "artist": "Artist 0",
                "album": "Album 0",
                "genre": "",
                "duration_ms": 200500,
                "played_count": 0,
            }
        )
        dup_lib = self.base / "dup_lib.json"
        _write_library(dup_lib, dup_tracks)
        out_json = self.base / "hygiene.json"
        res = self._run_cli(
            "hygiene",
            "--library",
            str(dup_lib),
            "--out",
            str(out_json),
            "--examples",
            "5",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Library Hygiene Advisor:", res.stdout)
        self.assertIn("Exact same-song duplicates:", res.stdout)
        self.assertEqual(
            json.loads(out_json.read_text())["exact_duplicate_clusters"], 1
        )

    def test_snapshots_command_list_and_diff(self) -> None:
        s1 = self.state_dir / "backup-SeTeR_Flow-000000000000.txt"
        s2 = self.state_dir / "backup-SeTeR_Flow-000000000000.txt.prev"
        s1.write_text("ID00\nID01\nID02\n", encoding="utf-8")
        s2.write_text("ID00\nID01\n", encoding="utf-8")

        listed = self._run_cli(
            "snapshots",
            "list",
            "--state-dir",
            str(self.state_dir),
            "--json",
        )
        self.assertEqual(listed.returncode, 0, listed.stderr)
        rows = json.loads(listed.stdout)
        self.assertEqual(len(rows), 2)

        diffed = self._run_cli(
            "snapshots",
            "--library",
            str(self.lib),
            "diff",
            str(s2),
            str(s1),
        )
        self.assertEqual(diffed.returncode, 0, diffed.stderr)
        self.assertIn("+1 added, -0 removed, 2 unchanged", diffed.stdout)
        self.assertIn("Artist 2 - Song 2", diffed.stdout)

    def test_smart_playlist_themes_export_import_and_generate(self) -> None:
        themes = self._run_cli("smart-playlist", "themes")
        self.assertEqual(themes.returncode, 0, themes.stderr)
        self.assertIn("hype", themes.stdout)
        self.assertIn("chill", themes.stdout)

        prompt_file = self.base / "prompt.txt"
        exported = self._run_cli(
            "smart-playlist",
            "export-prompt",
            "--library",
            str(self.lib),
            "--theme",
            "chill",
            "--size",
            "5",
            "--ai-dir",
            str(self.ai_dir),
            "--out",
            str(prompt_file),
        )
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertIn("Target vibe: Chill", prompt_file.read_text(encoding="utf-8"))

        reply_file = self.base / "reply.json"
        reply_file.write_text(
            json.dumps(
                {
                    "playlist_title": "Imported Chill",
                    "ids": ["ID00", "ID01", "NOPE", "ID02", "ID03", "ID04"],
                    "reasons": {"ID00": "mellow opener"},
                }
            ),
            encoding="utf-8",
        )
        order_txt = self.base / "smart.txt"
        out_json = self.base / "smart.json"
        imported = self._run_cli(
            "smart-playlist",
            "import",
            "--library",
            str(self.lib),
            "--input",
            str(reply_file),
            "--size",
            "5",
            "--out",
            str(out_json),
            "--order-txt",
            str(order_txt),
        )
        self.assertEqual(imported.returncode, 0, imported.stderr)
        self.assertEqual(order_txt.read_text().splitlines(), ["ID00", "ID01", "ID02", "ID03", "ID04"])
        self.assertIn("mellow opener", imported.stdout)

        # Gemini API key generation against local fake HTTP server.
        class GeminiHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                _ = self.rfile.read(length)
                reply = {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "playlist_title": "SeTeR Hype",
                                                "ids": ["ID05", "ID04", "ID03", "ID02", "ID01"],
                                                "reasons": {"ID05": "high BPM kick"},
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                }
                body = json.dumps(reply).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), GeminiHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            gen_txt = self.base / "gen.txt"
            gen = self._run_cli(
                "smart-playlist",
                "generate",
                "--library",
                str(self.lib),
                "--theme",
                "hype",
                "--size",
                "5",
                "--ai-dir",
                str(self.ai_dir),
                "--order-txt",
                str(gen_txt),
                extra_env={
                    "SETER_GEMINI_API_KEY": "secret-test-key",
                    "SETER_GEMINI_BASE": f"http://127.0.0.1:{srv.server_address[1]}",
                },
            )
            self.assertEqual(gen.returncode, 0, gen.stderr)
            self.assertEqual(gen_txt.read_text().splitlines(), ["ID05", "ID04", "ID03", "ID02", "ID01"])
            self.assertNotIn("secret-test-key", gen.stdout + gen.stderr)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_fetch_data_unified_and_deezer_sunset_hint(self) -> None:
        # Local server covering ReccoBeats, iTunes (404), Deezer (403 sunset),
        # Wikipedia, and MusicBrainz.
        small_lib = self.base / "small.json"
        _write_library(
            small_lib,
            [
                {
                    "persistent_id": "S1",
                    "name": "Yellow",
                    "artist": "Coldplay",
                    "genre": "Rock",
                    "duration_ms": 269000,
                }
            ],
        )
        (self.ai_dir / "spotify-track-cache.json").write_text(
            json.dumps(
                {
                    "k": {
                        "title": "Yellow",
                        "artist": "Coldplay",
                        "uri": "spotify:track:sp123",
                    }
                }
            ),
            encoding="utf-8",
        )

        class FetchHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/v1/audio-features"):
                    body = json.dumps(
                        {
                            "content": [
                                {
                                    "id": "rb1",
                                    "href": "https://open.spotify.com/track/sp123",
                                    "energy": 0.62,
                                    "valence": 0.45,
                                }
                            ]
                        }
                    ).encode()
                    self.send_response(200)
                elif self.path.startswith("/deezer/"):
                    body = b'{"error": {"type": "OAuthException", "code": 403, "message": "API sunset"}}'
                    self.send_response(403)
                elif self.path.startswith("/wiki/"):
                    title = unquote(self.path[len("/wiki/"):]).replace("_", " ")
                    if "Yellow (Coldplay song)" in title:
                        body = json.dumps(
                            {
                                "type": "standard",
                                "title": title,
                                "description": "2000 song by Coldplay",
                                "extract": "The song has a slow dreamy tempo.",
                            }
                        ).encode()
                        self.send_response(200)
                    else:
                        body = b"{}"
                        self.send_response(404)
                elif self.path.startswith("/mb/"):
                    body = json.dumps({"recordings": []}).encode()
                    self.send_response(200)
                else:
                    body = json.dumps({"results": []}).encode()
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), FetchHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            res = self._run_cli(
                "fetch-data",
                "--library",
                str(small_lib),
                "--ai-dir",
                str(self.ai_dir),
                "--source",
                "all",
                extra_env={
                    "SETER_FEATURES_RECCOBEATS_BASE": base,
                    "SETER_FEATURES_ITUNES_BASE": base + "/itunes",
                    "SETER_FEATURES_DEEZER_BASE": base + "/deezer",
                    "SETER_OVERVIEW_WIKIPEDIA_BASE": base + "/wiki/",
                    "SETER_OVERVIEW_MUSICBRAINZ_BASE": base + "/mb/",
                },
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("ReccoBeats features: 1 fetched", res.stdout)
            self.assertIn("Song overviews: 1 fetched", res.stdout)
            self.assertIn("Deezer's unauthenticated API returned a deprecated/blocked response", res.stdout)
            self.assertTrue((self.ai_dir / "song-features.json").is_file())
            self.assertTrue((self.ai_dir / "song-overviews" / "coldplay-yellow.txt").is_file())

            quiet_res = self._run_cli(
                "fetch-data",
                "--library",
                str(small_lib),
                "--ai-dir",
                str(self.ai_dir),
                "--source",
                "recommended",
                "--quiet",
            )
            self.assertEqual(quiet_res.returncode, 0, quiet_res.stderr)
            self.assertEqual(quiet_res.stdout, "")
        finally:
            srv.shutdown()
            srv.server_close()


class RunShNewCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.install = self.base / "install"
        shutil.copytree(
            ROOT,
            self.install,
            ignore=shutil.ignore_patterns("__pycache__", ".git"),
        )
        self.state = self.base / "state"
        self.state.mkdir()
        self.ai_dir = self.base / "ai"
        self.ai_dir.mkdir()
        self.bindir = self.base / "bin"
        self.bindir.mkdir()
        stub = self.bindir / "osascript"
        stub.write_text(
            '#!/bin/bash\nif [ "$1" = "-e" ]; then exit 0; fi\ncp "$FAKE_FIXTURE" "$2"\n',
            encoding="utf-8",
        )
        stub.chmod(0o755)
        self.env = dict(os.environ)
        self.env.update(
            {
                "HOME": str(self.home),
                "SETER_STATE_DIR": str(self.state),
                "SETER_AI_DIR": str(self.ai_dir),
                "FAKE_FIXTURE": str(FIXTURE),
                "PATH": f"{self.bindir}{os.pathsep}{os.environ.get('PATH', '')}",
            }
        )

    def _run_sh(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.install / "run.sh"), *args],
            capture_output=True,
            text=True,
            env=self.env,
            timeout=60,
        )

    def test_run_sh_hygiene_snapshots_presets_and_smart_playlist_preview(self) -> None:
        hy = self._run_sh("hygiene")
        self.assertEqual(hy.returncode, 0, hy.stdout + hy.stderr)
        self.assertIn("Library Hygiene Advisor:", hy.stdout)

        snap = self._run_sh("snapshots", "list")
        self.assertEqual(snap.returncode, 0, snap.stdout + snap.stderr)
        self.assertIn("Snapshots:", snap.stdout)

        pr = self._run_sh("flow-presets", "list")
        self.assertEqual(pr.returncode, 0, pr.stdout + pr.stderr)
        self.assertIn("Morning Walk", pr.stdout)

        sp = self._run_sh("smart-playlist", "themes")
        self.assertEqual(sp.returncode, 0, sp.stdout + sp.stderr)
        self.assertIn("hype", sp.stdout)


if __name__ == "__main__":
    unittest.main()
