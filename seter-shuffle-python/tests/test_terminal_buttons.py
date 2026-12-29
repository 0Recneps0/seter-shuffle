"""Unit and PTY integration tests for seter_shuffle.terminal_buttons."""

from __future__ import annotations

import os
import pty
import select
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from seter_shuffle import terminal_buttons as tb
from seter_shuffle.terminal_ui import visible_len

ROOT = Path(__file__).resolve().parents[1]
RUN_SH = ROOT / "run.sh"


def _sample_buttons(count: int = 6) -> list[tb.Button]:
    return [tb.Button(value=str(i), label=f"{i}) Action {i}") for i in range(1, count + 1)]


def _read_available(fd: int, timeout: float = 0.25) -> bytes:
    chunks: list[bytes] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = max(0.01, deadline - time.monotonic())
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            break
        try:
            data = os.read(fd, 8192)
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
        if len(data) < 8192:
            deadline = min(deadline, time.monotonic() + 0.05)
    return b"".join(chunks)


def _drive_pty(
    buttons: list[tb.Button],
    script_fn,
    *,
    style: str = "box",
    max_cols: int = 2,
    use_color: bool = True,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, str | None, bytes]:
    master_fd, slave_fd = pty.openpty()
    in_file = os.fdopen(slave_fd, "r", encoding="utf-8", closefd=False)
    ui_file = os.fdopen(slave_fd, "w", encoding="utf-8", closefd=False)
    result: dict[str, object] = {}
    old_env: dict[str, str | None] = {}

    env_overrides: dict[str, str] = {"TERM": "xterm-256color"}
    if extra_env:
        env_overrides.update(extra_env)
    for k, v in env_overrides.items():
        old_env[k] = os.environ.get(k)
        os.environ[k] = v

    def worker() -> None:
        try:
            rc, val = tb.pick_button_interactive(
                buttons,
                title="Test Menu",
                style=style,
                max_cols=max_cols,
                use_color=use_color,
                in_stream=in_file,
                ui_stream=ui_file,
                size_provider=lambda: (78, 28),
            )
            result["rc"] = rc
            result["val"] = val
        except Exception as exc:  # pragma: no cover - surfaced by assertions
            result["exc"] = exc

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    captured = bytearray()
    try:
        captured.extend(script_fn(master_fd))
        t.join(timeout=5.0)
        captured.extend(_read_available(master_fd, timeout=0.15))
    finally:
        for k, prev in old_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
        try:
            in_file.close()
        except OSError:
            pass
        try:
            ui_file.close()
        except OSError:
            pass
        try:
            os.close(slave_fd)
        except OSError:
            pass
        try:
            os.close(master_fd)
        except OSError:
            pass

    if "exc" in result:
        raise result["exc"]  # type: ignore[misc]
    assert "rc" in result, f"PTY worker timed out; output={bytes(captured)!r}"
    return int(result["rc"]), result["val"], bytes(captured)  # type: ignore[return-value]


class ParsingAndDecoderTests(unittest.TestCase):
    def test_parse_sgr_mouse_and_dsr(self):
        self.assertEqual(tb.parse_sgr_mouse("\x1b[<0;12;5M"), (0, 12, 5, True))
        self.assertEqual(tb.parse_sgr_mouse("\x1b[<0;12;5m"), (0, 12, 5, False))
        self.assertEqual(tb.parse_sgr_mouse("\x1b[<64;3;9M"), (64, 3, 9, True))
        self.assertIsNone(tb.parse_sgr_mouse("\x1b[A"))
        self.assertEqual(tb.parse_dsr_reply("\x1b[24;1R"), (24, 1))
        self.assertIsNone(tb.parse_dsr_reply("\x1b[24;1M"))

    def test_input_decoder_handles_arrows_mouse_dsr_split_chunks_and_esc(self):
        dec = tb.InputDecoder()
        self.assertEqual(
            dec.feed(b"\x1b[A\x1b[B\x1b[C\x1b[D\x1b[Z\x1bOA\x1bOB"),
            [
                ("key", "up"),
                ("key", "down"),
                ("key", "right"),
                ("key", "left"),
                ("key", "shift_tab"),
                ("key", "up"),
                ("key", "down"),
            ],
        )
        # Split SGR mouse event across two reads.
        self.assertEqual(dec.feed(b"\x1b[<0;"), [])
        self.assertTrue(dec.has_pending_escape)
        self.assertEqual(dec.feed(b"15;8M"), [("mouse", 0, 15, 8, True)])
        # DSR + chars + control keys.
        self.assertEqual(
            dec.feed(b"\x1b[20;1Rf shape\x7f\r\x03\x04\x15"),
            [
                ("dsr", 20, 1),
                ("char", "f"),
                ("char", " "),
                ("char", "s"),
                ("char", "h"),
                ("char", "a"),
                ("char", "p"),
                ("char", "e"),
                ("key", "backspace"),
                ("key", "enter"),
                ("key", "ctrl_c"),
                ("key", "ctrl_d"),
                ("key", "ctrl_u"),
            ],
        )
        # Bare ESC flushed on idle timeout.
        self.assertEqual(dec.feed(b"\x1b"), [])
        self.assertEqual(dec.flush_escape(), [("key", "esc")])

    def test_parse_item_arg_and_options_buttons(self):
        btn = tb.parse_item_arg("8|8) Options")
        self.assertEqual(btn, tb.Button("8", "8) Options"))
        with self.assertRaises(ValueError):
            tb.parse_item_arg("no-pipe")
        with self.assertRaises(ValueError):
            tb.parse_item_arg("|missing-value")

        all_btns = tb.options_buttons("")
        self.assertEqual(len(all_btns), 27)  # 25 options + p + 0
        self.assertEqual(all_btns[-2].value, "p")
        self.assertEqual(all_btns[-1].value, "0")
        filtered = tb.options_buttons("SETER_FLOW_SHAPE")
        self.assertEqual([b.value for b in filtered], ["17", "p", "0"])


class LayoutAndNavigationTests(unittest.TestCase):
    def test_box_and_pill_layouts_align_and_auto_selects_style(self):
        small = _sample_buttons(6)
        box = tb.render_buttons(small, 1, width=78, height=28, style="auto", max_cols=2)
        self.assertEqual(box.style, "box")
        self.assertEqual(box.columns, 2)
        self.assertEqual(len(box.lines), 9)  # 3 rows * 3 lines
        widths = {visible_len(line) for line in box.lines}
        self.assertEqual(len(widths), 1, f"misaligned box lines: {widths}")
        joined = "\n".join(box.lines)
        self.assertIn("╭", joined)
        self.assertIn("▸ 2) Action 2", joined)

        dense = _sample_buttons(18)
        pill = tb.render_buttons(dense, 0, width=78, height=24, style="auto", max_cols=2)
        self.assertEqual(pill.style, "pill")
        self.assertEqual(len(pill.lines), 9)
        pill_widths = {visible_len(line) for line in pill.lines}
        self.assertEqual(len(pill_widths), 1, f"misaligned pill lines: {pill_widths}")

        # No-color mode omits SGR color codes while keeping bold/reverse highlight.
        mono = tb.render_buttons(small, 0, width=78, height=28, style="box", use_color=False)
        self.assertIn("\x1b[7;1m", "\n".join(mono.lines))
        self.assertNotIn("46m", "\n".join(mono.lines))

    def test_hit_test_and_grid_navigation_with_partial_last_row(self):
        buttons = _sample_buttons(5)  # 3 rows in 2 columns; last row has index 4 only
        layout = tb.render_buttons(buttons, 0, width=78, height=28, style="box", max_cols=2)
        top_row = 10
        # Click inside button index 3 (row 1, col 1 -> lines 3..5).
        pb3 = layout.buttons[3]
        self.assertEqual(
            tb.hit_test(layout, top_row, pb3.col_start + 2, top_row + pb3.row_start + 1),
            3,
        )
        # Click outside grid returns None.
        self.assertIsNone(tb.hit_test(layout, top_row, 1, top_row - 1))
        self.assertIsNone(tb.hit_test(layout, top_row, pb3.col_end + 2, top_row + 1))

        # Arrow navigation across 2-col grid with partial last row.
        self.assertEqual(tb.move_selection(layout, 0, "right"), 1)
        self.assertEqual(tb.move_selection(layout, 1, "down"), 3)
        self.assertEqual(tb.move_selection(layout, 3, "down"), 4)  # snaps to partial row end
        self.assertEqual(tb.move_selection(layout, 4, "up"), 2)
        self.assertEqual(tb.move_selection(layout, 4, "tab"), 0)
        self.assertEqual(tb.move_selection(layout, 0, "shift_tab"), 4)

    def test_truncation_keeps_width_exact(self):
        long_btns = [tb.Button("1", "1) " + ("Very Long Label " * 6))]
        layout = tb.render_buttons(long_btns, 0, width=50, height=20, style="pill", max_cols=1)
        self.assertIn("…", layout.lines[0])
        self.assertLessEqual(visible_len(layout.lines[0]), 50)


class InteractivePtyTests(unittest.TestCase):
    def test_arrow_navigation_and_enter_selects_button(self):
        buttons = _sample_buttons(6)

        def script(fd: int) -> bytes:
            out = _read_available(fd, 0.25)
            os.write(fd, b"\x1b[B\x1b[C\r")  # Down (0->2), Right (2->3), Enter
            return out

        rc, val, raw = _drive_pty(buttons, script)
        self.assertEqual(rc, 0)
        self.assertEqual(val, "4")
        text = raw.decode("utf-8", errors="replace")
        self.assertIn(tb.ENABLE_MOUSE_SEQ, text)
        self.assertIn(tb.DISABLE_MOUSE_SEQ, text)
        self.assertIn(tb.SHOW_CURSOR_SEQ, text)

    def test_sgr_mouse_click_activates_clicked_button(self):
        buttons = _sample_buttons(6)
        layout = tb.render_buttons(buttons, 0, width=78, height=28, style="box", max_cols=2)
        target = layout.buttons[3]  # Button 4
        # Title takes 1 line (row 1), so button block starts at row 2.
        button_top_row = 2
        click_col = target.col_start + 3 + 1  # 1-indexed
        click_row = button_top_row + target.row_start + 1  # middle line of box

        def script(fd: int) -> bytes:
            out = _read_available(fd, 0.25)
            # Answer DSR query indicating cursor is on final line:
            # 1 title + 9 button lines + 1 hint + 1 prompt = 12 lines total.
            os.write(fd, b"\x1b[12;1R")
            time.sleep(0.05)
            os.write(fd, f"\x1b[<0;{click_col};{click_row}M".encode("ascii"))
            return out

        rc, val, raw = _drive_pty(buttons, script)
        self.assertEqual(rc, 0)
        self.assertEqual(val, "4")
        text = raw.decode("utf-8", errors="replace")
        self.assertIn(tb.DISABLE_MOUSE_SEQ, text)
        self.assertIn(tb.SHOW_CURSOR_SEQ, text)

    def test_typed_command_and_ctrl_d_and_ctrl_c(self):
        buttons = tb.options_buttons("")

        def type_filter(fd: int) -> bytes:
            out = _read_available(fd, 0.25)
            os.write(fd, b"f flow_shape\r")
            return out

        rc, val, _ = _drive_pty(buttons, type_filter, style="pill")
        self.assertEqual(rc, 0)
        self.assertEqual(val, "f flow_shape")

        def send_eof(fd: int) -> bytes:
            out = _read_available(fd, 0.25)
            os.write(fd, b"\x04")
            return out

        rc, val, raw = _drive_pty(buttons, send_eof, style="pill")
        self.assertEqual(rc, tb.EXIT_EOF)
        self.assertIsNone(val)
        self.assertIn(tb.DISABLE_MOUSE_SEQ, raw.decode("utf-8", errors="replace"))

        def send_ctrl_c(fd: int) -> bytes:
            out = _read_available(fd, 0.25)
            os.write(fd, b"\x03")
            return out

        rc, val, raw = _drive_pty(buttons, send_ctrl_c, style="pill")
        self.assertEqual(rc, tb.EXIT_INTERRUPT)
        self.assertIsNone(val)
        self.assertIn(tb.DISABLE_MOUSE_SEQ, raw.decode("utf-8", errors="replace"))

    def test_non_tty_and_no_buttons_env_fallback(self):
        proc = subprocess.run(
            [
                "python3",
                "-m",
                "seter_shuffle.terminal_buttons",
                "pick",
                "--item",
                "1|1) One",
            ],
            cwd=str(ROOT),
            input="1\n",
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, tb.EXIT_FALLBACK)
        self.assertNotIn("\x1b", proc.stdout + proc.stderr)

        def noop(fd: int) -> bytes:
            return _read_available(fd, 0.1)

        rc, val, raw = _drive_pty(
            _sample_buttons(2), noop, extra_env={"SETER_NO_BUTTONS": "1"}
        )
        self.assertEqual(rc, tb.EXIT_FALLBACK)
        self.assertIsNone(val)
        self.assertEqual(raw, b"")

        rc_dumb, val_dumb, raw_dumb = _drive_pty(
            _sample_buttons(2), noop, extra_env={"TERM": "dumb"}
        )
        self.assertEqual(rc_dumb, tb.EXIT_FALLBACK)
        self.assertIsNone(val_dumb)
        self.assertEqual(raw_dumb, b"")

    def test_run_sh_menu_under_pty_enables_buttons_and_quits_cleanly(self):
        if shutil.which("script") is None:
            self.skipTest("no script(1) for a pty")
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            env = dict(os.environ)
            env["HOME"] = str(tmp)
            env["TERM"] = "xterm-256color"
            env["SETER_AI_DIR"] = str(tmp / "ai")
            env["SETER_STATE_DIR"] = str(tmp / "state")
            env["SETER_LAUNCHAGENTS_DIR"] = str(tmp / "agents")
            cmd = (
                ["script", "-q", "/dev/null", "bash", str(RUN_SH), "menu"]
                if os.uname().sysname == "Darwin"
                else ["script", "-qec", f"bash {RUN_SH} menu", "/dev/null"]
            )
            proc = subprocess.run(
                cmd,
                input="0\n",
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn(tb.ENABLE_MOUSE_SEQ, proc.stdout)
            self.assertIn(tb.DISABLE_MOUSE_SEQ, proc.stdout)
            self.assertIn("8) Options", proc.stdout)
            self.assertIn("Status", proc.stdout)

    def test_run_sh_menu_options_arrows_and_filter_under_pty(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            env = dict(os.environ)
            env["HOME"] = str(tmp)
            env["TERM"] = "xterm-256color"
            env["SETER_AI_DIR"] = str(tmp / "ai")
            env["SETER_STATE_DIR"] = str(tmp / "state")
            env["SETER_LAUNCHAGENTS_DIR"] = str(tmp / "agents")
            master_fd, slave_fd = pty.openpty()
            proc = subprocess.Popen(
                ["bash", str(RUN_SH), "menu"],
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                env=env,
                close_fds=True,
            )
            os.close(slave_fd)
            captured = bytearray()

            def _wait_for(needle: bytes, start: int = 0, timeout: float = 8.0) -> int:
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    pos = captured.find(needle, start)
                    if pos != -1:
                        return pos + len(needle)
                    rem = max(0.05, deadline - time.monotonic())
                    ready, _, _ = select.select([master_fd], [], [], rem)
                    if ready:
                        try:
                            chunk = os.read(master_fd, 8192)
                        except OSError:
                            break
                        if not chunk:
                            break
                        captured.extend(chunk)
                return -1

            try:
                pos = _wait_for(b"Choice:")
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                os.write(master_fd, b"8\r")
                pos = _wait_for(b"Options actions", start=pos)
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                pos = _wait_for(b"Choice:", start=pos)
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                os.write(master_fd, b"f flow_shape\r")
                pos = _wait_for(b'filter "flow_shape" (1/25)', start=pos)
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                pos = _wait_for(b"Choice:", start=pos)
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                os.write(master_fd, b"0\r")
                pos = _wait_for(b"17) Daily health status", start=pos)
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                pos = _wait_for(b"Choice:", start=pos)
                self.assertNotEqual(pos, -1, captured.decode("utf-8", errors="replace"))
                os.write(master_fd, b"0\r")
                deadline = time.monotonic() + 8.0
                while proc.poll() is None and time.monotonic() < deadline:
                    ready, _, _ = select.select([master_fd], [], [], 0.05)
                    if ready:
                        try:
                            chunk = os.read(master_fd, 8192)
                        except OSError:
                            break
                        if not chunk:
                            break
                        captured.extend(chunk)
                proc.wait(timeout=2.0)
                captured.extend(_read_available(master_fd, 0.2))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2.0)
                os.close(master_fd)

            out = captured.decode("utf-8", errors="replace")
            self.assertEqual(proc.returncode, 0, out)
            self.assertIn("Options actions", out)
            self.assertIn('filter "flow_shape" (1/25)', out)
            self.assertIn("17) Cycle Flow shape", out)
            self.assertIn(tb.ENABLE_MOUSE_SEQ, out)
            self.assertIn(tb.DISABLE_MOUSE_SEQ, out)

    def test_run_sh_menu_piped_has_zero_escapes(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            env = dict(os.environ)
            env["HOME"] = str(tmp)
            env["SETER_AI_DIR"] = str(tmp / "ai")
            env["SETER_STATE_DIR"] = str(tmp / "state")
            env["SETER_LAUNCHAGENTS_DIR"] = str(tmp / "agents")
            proc = subprocess.run(
                ["bash", str(RUN_SH), "menu"],
                input="9\n0\n14\n0\n16\n0\n0\n",
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn("\x1b", proc.stdout)
            self.assertIn("Fetch song data (features & overviews)", proc.stdout)
            self.assertIn("Flow presets:", proc.stdout)
            self.assertIn("Smart Vibe Playlist", proc.stdout)


if __name__ == "__main__":
    unittest.main()
