"""Tests for the Options page Data & Fetch actions and main menu additions."""

from __future__ import annotations

import json
import subprocess
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from seter_shuffle import options_page

ROOT = Path(__file__).resolve().parents[1]


class OptionsActionsTests(unittest.TestCase):
    def test_rejects_unknown_action_and_bad_limits(self):
        self.assertFalse(options_page.run_action("rm_rf")["ok"])
        self.assertFalse(options_page.run_action("fetch_deezer", 0)["ok"])
        self.assertFalse(options_page.run_action("fetch_deezer", -5)["ok"])
        self.assertFalse(options_page.run_action("fetch_deezer", "abc")["ok"])
        self.assertFalse(options_page.run_action("fetch_deezer", True)["ok"])

    def test_dispatches_exact_read_only_commands(self):
        seen: list[list[str]] = []

        def fake_run(args, timeout=60):
            seen.append(list(args))
            return subprocess.CompletedProcess(args, 0, stdout="OK", stderr="")

        with mock.patch.object(options_page, "_run_options", side_effect=fake_run):
            for action, limit, expected in (
                (
                    "fetch_reccobeats",
                    25,
                    ["fetch-features", "--source", "reccobeats", "--limit", "25"],
                ),
                (
                    "fetch_preview",
                    None,
                    ["fetch-features", "--source", "preview"],
                ),
                (
                    "fetch_deezer",
                    10,
                    ["fetch-features", "--source", "deezer", "--limit", "10"],
                ),
                ("fetch_overviews", 50, ["fetch-overviews", "50"]),
                ("data_quality", 99, ["data-quality"]),
                ("audit", None, ["audit"]),
            ):
                seen.clear()
                res = options_page.run_action(action, limit)
                self.assertTrue(res["ok"], action)
                self.assertEqual(seen, [expected])

    def test_html_and_menu_expose_actions(self):
        for label in (
            "Fetch ReccoBeats",
            "Fetch Apple Previews",
            "Fetch Deezer Panel",
            "Fetch Song Overviews",
            "Data Quality Report",
            "Library Audit",
            "/api/action",
        ):
            self.assertIn(label, options_page.HTML_PAGE)
        run_sh = (ROOT / "run.sh").read_text(encoding="utf-8")
        self.assertIn("12) Fetch measured features", run_sh)
        self.assertIn("13) Song data quality report", run_sh)

    def test_http_api_action_endpoint(self):
        server = options_page.make_server(0)
        port = server.server_address[1]
        import threading

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def post(body: dict) -> tuple[int, dict]:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/action",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as exc:
                    return exc.code, json.loads(exc.read().decode("utf-8"))

            status, data = post({})
            self.assertEqual(status, 400)
            self.assertFalse(data["ok"])

            status, data = post({"action": "nope"})
            self.assertEqual(status, 422)
            self.assertFalse(data["ok"])

            fake = subprocess.CompletedProcess([], 0, stdout="Audit ok", stderr="")
            with mock.patch.object(options_page, "_run_options", return_value=fake):
                status, data = post({"action": "audit"})
            self.assertEqual(status, 200)
            self.assertEqual(data["output"], "Audit ok")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
