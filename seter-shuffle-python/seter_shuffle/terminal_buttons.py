"""Stdlib-only interactive clickable and arrow-key terminal buttons.

Provides ANSI box/pill button grids for SeTeR Shuffle's unified terminal
menu (`run.sh`) and submenus (Options, Fetch Data, Flow Presets, Smart
Vibe Playlist), supporting:
- SGR mouse reporting (`\\x1b[?1000h\\x1b[?1006h`) for direct left-click
  activation and scroll-wheel highlight navigation.
- Arrow keys (`Up`/`Down`/`Left`/`Right`, CSI and SS3 forms) plus
  `Tab`/`Shift-Tab` highlight navigation and `Enter`/`Space` activation.
- Direct keyboard typing (`0`-`25`, `p`, `a`, `q`, `f <word>`, `/<word>`,
  `r <#>`, `? <#>`) echoed on the live `Choice:` line and submitted with
  `Enter`, keeping classic typed workflows instant.
- Normal screen buffer rendering (no alternate screen switch), so status
  headers, banners, and history stay in terminal scrollback.
- Graceful fallback (exit code 3, zero escape bytes) whenever stdin,
  stderr, or TERM is non-interactive or `SETER_NO_BUTTONS=1`.

Safety rules:
- Pure Python standard library (Python 3.9+).
- All interactive UI writes go to `sys.stderr`; only the chosen token is
  written to `sys.stdout` so `choice="$(...)"` in `run.sh` works cleanly.
- Restores `termios`, disables mouse reporting, and shows the cursor on
  every exit path (selection, EOF, Ctrl+C, SIGTERM, or error).
"""

from __future__ import annotations

import argparse
import codecs
import os
import re
import select
import shutil
import signal
import sys
import termios
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence, TextIO

from .terminal_ui import (
    OPTION_MENU_META,
    filter_option_keys,
)

ENABLE_MOUSE_SEQ = "\x1b[?1000h\x1b[?1006h"
DISABLE_MOUSE_SEQ = "\x1b[?1006l\x1b[?1000l"
HIDE_CURSOR_SEQ = "\x1b[?25l"
SHOW_CURSOR_SEQ = "\x1b[?25h"
DSR_QUERY_SEQ = "\x1b[6n"

EXIT_EOF = 1
EXIT_FALLBACK = 3
EXIT_INTERRUPT = 130

_SGR_MOUSE_RE = re.compile(r"^\x1b\[<(\d+);(\d+);(\d+)([Mm])$")
_DSR_RE = re.compile(r"^\x1b\[(\d+);(\d+)R$")
_CSI_FINAL_RE = re.compile(r"^[\x40-\x7e]$")


@dataclass(frozen=True)
class Button:
    value: str
    label: str


@dataclass(frozen=True)
class PlacedButton:
    index: int
    button: Button
    grid_row: int
    grid_col: int
    row_start: int
    row_end: int  # inclusive, 0-indexed offset from top of button block
    col_start: int  # inclusive, 0-indexed column
    col_end: int  # inclusive, 0-indexed column


@dataclass(frozen=True)
class ButtonLayout:
    lines: list[str]
    buttons: list[PlacedButton]
    columns: int
    col_width: int
    style: str  # "box" | "pill"


def _truncate_text(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if len(text) <= max_width:
        return text
    if max_width == 1:
        return "…"
    return text[: max_width - 1] + "…"


def choose_layout_params(
    buttons: Sequence[Button],
    width: int,
    height: int,
    *,
    style: str = "auto",
    max_cols: int = 3,
    gap: int = 2,
) -> tuple[int, int, str]:
    """Choose responsive (columns, col_width, style) for the terminal size."""
    safe_width = max(36, width)
    safe_height = max(12, height)
    count = max(1, len(buttons))
    max_c = max(1, min(max_cols, count))
    longest_label = max((len(b.label) for b in buttons), default=8)
    # Extra chrome inside a button:
    # box: "│ ▸ " (4) + label + " │" (2) = label + 6
    # pill: "[▸ " (3) + label + " ]" (2) = label + 5
    needed_per_col = longest_label + 6

    chosen_cols = 1
    for cols in range(max_c, 0, -1):
        usable = safe_width - (cols - 1) * gap
        if usable <= 0:
            continue
        col_w = usable // cols
        if cols == 1 or (col_w >= needed_per_col and col_w >= 20):
            chosen_cols = cols
            break
    else:
        chosen_cols = 1

    # If everything fits better in 2 columns when labels are medium-long, allow
    # mild truncation only when 1 column would exceed terminal height.
    if chosen_cols == 1 and count > max(6, safe_height - 10) and max_c >= 2:
        col_w_2 = (safe_width - gap) // 2
        if col_w_2 >= 24:
            chosen_cols = 2

    col_width = max(16, (safe_width - (chosen_cols - 1) * gap) // chosen_cols)
    rows = (count + chosen_cols - 1) // chosen_cols

    if style in ("box", "pill"):
        chosen_style = style
    else:
        # Use 3-line rounded Unicode boxes for compact submenus when they fit
        # comfortably on screen; use sleek 1-line pill buttons for dense menus.
        if count <= 12 and rows * 3 + 5 <= safe_height and col_width >= 20:
            chosen_style = "box"
        else:
            chosen_style = "pill"

    return chosen_cols, col_width, chosen_style


def render_buttons(
    buttons: Sequence[Button],
    selected: int,
    *,
    width: int = 78,
    height: int = 24,
    style: str = "auto",
    max_cols: int = 3,
    gap: int = 2,
    use_color: bool = True,
) -> ButtonLayout:
    """Render buttons into ANSI lines and return exact hit-test geometry."""
    if not buttons:
        return ButtonLayout(lines=[], buttons=[], columns=1, col_width=0, style="pill")

    sel = max(0, min(len(buttons) - 1, selected))
    cols, col_width, chosen_style = choose_layout_params(
        buttons, width, height, style=style, max_cols=max_cols, gap=gap
    )
    spacer = " " * gap
    reset = "\x1b[0m"
    if use_color:
        active_border = "\x1b[1;36m"
        idle_border = "\x1b[2;36m"
        active_fill = "\x1b[1;30;46m"  # bold dark text on cyan pill/box
        idle_text = "\x1b[1;36m"
        pill_active = "\x1b[1;30;46m"
        pill_idle_bracket = "\x1b[2;36m"
        pill_idle_text = "\x1b[36m"
    else:
        active_border = "\x1b[1m"
        idle_border = ""
        active_fill = "\x1b[7;1m"  # reverse video stays clear without color
        idle_text = ""
        pill_active = "\x1b[7;1m"
        pill_idle_bracket = ""
        pill_idle_text = ""

    def _paint(seq: str, text: str) -> str:
        return f"{seq}{text}{reset}" if seq else text

    lines: list[str] = []
    placed: list[PlacedButton] = []
    row_count = (len(buttons) + cols - 1) // cols

    for g_row in range(row_count):
        slice_start = g_row * cols
        slice_end = min(len(buttons), slice_start + cols)
        row_start_line = len(lines)

        if chosen_style == "box":
            top_parts: list[str] = []
            mid_parts: list[str] = []
            bot_parts: list[str] = []
            inner = max(10, col_width - 2)
            label_budget = max(4, inner - 4)  # " ▸ " + label + " "
            col_cursor = 0
            for offset, idx in enumerate(range(slice_start, slice_end)):
                btn = buttons[idx]
                is_sel = idx == sel
                lbl = _truncate_text(btn.label, label_budget)
                marker = "▸" if is_sel else " "
                body = f" {marker} {lbl}"
                body_padded = body + (" " * max(0, inner - len(body)))
                b_style = active_border if is_sel else idle_border
                top_parts.append(_paint(b_style, "╭" + "─" * inner + "╮"))
                mid_text = _paint(active_fill if is_sel else idle_text, body_padded)
                mid_parts.append(
                    _paint(b_style, "│") + mid_text + _paint(b_style, "│")
                )
                bot_parts.append(_paint(b_style, "╰" + "─" * inner + "╯"))
                placed.append(
                    PlacedButton(
                        index=idx,
                        button=btn,
                        grid_row=g_row,
                        grid_col=offset,
                        row_start=row_start_line,
                        row_end=row_start_line + 2,
                        col_start=col_cursor,
                        col_end=col_cursor + col_width - 1,
                    )
                )
                col_cursor += col_width + gap
            lines.append(spacer.join(top_parts))
            lines.append(spacer.join(mid_parts))
            lines.append(spacer.join(bot_parts))
        else:
            row_parts: list[str] = []
            label_budget = max(4, col_width - 5)  # "[▸ " + label + " ]"
            col_cursor = 0
            for offset, idx in enumerate(range(slice_start, slice_end)):
                btn = buttons[idx]
                is_sel = idx == sel
                lbl = _truncate_text(btn.label, label_budget)
                marker = "▸" if is_sel else " "
                inner_w = col_width - 2
                body = f"{marker} {lbl}"
                body_padded = body + (" " * max(0, inner_w - len(body)))
                if is_sel:
                    row_parts.append(_paint(pill_active, f"[{body_padded}]"))
                else:
                    row_parts.append(
                        _paint(pill_idle_bracket, "[")
                        + _paint(pill_idle_text, body_padded)
                        + _paint(pill_idle_bracket, "]")
                    )
                placed.append(
                    PlacedButton(
                        index=idx,
                        button=btn,
                        grid_row=g_row,
                        grid_col=offset,
                        row_start=row_start_line,
                        row_end=row_start_line,
                        col_start=col_cursor,
                        col_end=col_cursor + col_width - 1,
                    )
                )
                col_cursor += col_width + gap
            lines.append(spacer.join(row_parts))

    return ButtonLayout(
        lines=lines,
        buttons=placed,
        columns=cols,
        col_width=col_width,
        style=chosen_style,
    )


def hit_test(
    layout: ButtonLayout,
    top_row_1based: int,
    col_1based: int,
    row_1based: int,
) -> Optional[int]:
    """Return button index at 1-indexed screen coordinates, or None."""
    if top_row_1based < 1 or col_1based < 1 or row_1based < 1:
        return None
    rel_row = row_1based - top_row_1based
    rel_col = col_1based - 1
    for pb in layout.buttons:
        if pb.row_start <= rel_row <= pb.row_end and pb.col_start <= rel_col <= pb.col_end:
            return pb.index
    return None


def move_selection(layout: ButtonLayout, selected: int, direction: str) -> int:
    """Grid-aware navigation across placed buttons."""
    count = len(layout.buttons)
    if count <= 1:
        return 0
    cur = max(0, min(count - 1, selected))
    if direction == "tab":
        return (cur + 1) % count
    if direction == "shift_tab":
        return (cur - 1) % count

    pb = layout.buttons[cur]
    by_rc = {(b.grid_row, b.grid_col): b.index for b in layout.buttons}
    max_row = max(b.grid_row for b in layout.buttons)
    cols = max(1, layout.columns)

    if direction == "left":
        target = (pb.grid_row, pb.grid_col - 1)
        if target in by_rc:
            return by_rc[target]
        # Wrap to last item in previous row or end of list.
        return (cur - 1) % count
    if direction == "right":
        target = (pb.grid_row, pb.grid_col + 1)
        if target in by_rc:
            return by_rc[target]
        return (cur + 1) % count
    if direction == "up":
        r = pb.grid_row - 1
        while r >= 0:
            if (r, pb.grid_col) in by_rc:
                return by_rc[(r, pb.grid_col)]
            r -= 1
        # Wrap to bottom-most row having this col (or rightmost item in bottom row).
        for c in range(pb.grid_col, -1, -1):
            if (max_row, c) in by_rc:
                return by_rc[(max_row, c)]
        return cur
    if direction == "down":
        r = pb.grid_row + 1
        while r <= max_row:
            if (r, pb.grid_col) in by_rc:
                return by_rc[(r, pb.grid_col)]
            r += 1
        # If below is a partial last row shorter than current col, snap to its end.
        if pb.grid_row < max_row:
            for c in range(cols - 1, -1, -1):
                if (max_row, c) in by_rc:
                    return by_rc[(max_row, c)]
        # Otherwise wrap to top row same column.
        if (0, pb.grid_col) in by_rc:
            return by_rc[(0, pb.grid_col)]
        return 0
    return cur


def parse_sgr_mouse(seq: str) -> Optional[tuple[int, int, int, bool]]:
    """Parse an SGR mouse sequence into (button_code, col_1, row_1, pressed)."""
    match = _SGR_MOUSE_RE.match(seq)
    if not match:
        return None
    btn, col_1, row_1 = int(match.group(1)), int(match.group(2)), int(match.group(3))
    pressed = match.group(4) == "M"
    return btn, col_1, row_1, pressed


def parse_dsr_reply(seq: str) -> Optional[tuple[int, int]]:
    """Parse a cursor-position report `\\x1b[row;colR` into (row_1, col_1)."""
    match = _DSR_RE.match(seq)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


class InputDecoder:
    """Incremental decoder turning raw TTY byte chunks into structured events."""

    def __init__(self) -> None:
        self._buf = ""
        self._utf8 = codecs.getincrementaldecoder("utf-8")("replace")

    def feed(self, data: bytes) -> list[tuple[Any, ...]]:
        if data:
            self._buf += self._utf8.decode(data, final=False)
        return self._drain(flush_esc=False)

    def flush_escape(self) -> list[tuple[Any, ...]]:
        """Emit a pending bare ESC byte after an idle timeout."""
        return self._drain(flush_esc=True)

    @property
    def has_pending_escape(self) -> bool:
        return self._buf.startswith("\x1b")

    def _drain(self, *, flush_esc: bool) -> list[tuple[Any, ...]]:
        events: list[tuple[Any, ...]] = []
        i = 0
        s = self._buf
        n = len(s)
        while i < n:
            ch = s[i]
            if ch == "\x1b":
                if i + 1 >= n:
                    if flush_esc:
                        events.append(("key", "esc"))
                        i += 1
                        continue
                    break
                nxt = s[i + 1]
                if nxt == "[":
                    # CSI sequence ends with a byte in 0x40..0x7e.
                    j = i + 2
                    while j < n and not _CSI_FINAL_RE.match(s[j]):
                        j += 1
                    if j >= n:
                        if flush_esc:
                            events.append(("key", "esc"))
                            i += 1
                            continue
                        break
                    seq = s[i : j + 1]
                    i = j + 1
                    ev = self._decode_csi(seq)
                    if ev is not None:
                        events.append(ev)
                    continue
                if nxt == "O":
                    if i + 2 >= n:
                        if flush_esc:
                            events.append(("key", "esc"))
                            i += 1
                            continue
                        break
                    code = s[i + 2]
                    i += 3
                    ss3_map = {"A": "up", "B": "down", "C": "right", "D": "left"}
                    if code in ss3_map:
                        events.append(("key", ss3_map[code]))
                    continue
                events.append(("key", "esc"))
                i += 1
                continue
            if ch in ("\r", "\n"):
                events.append(("key", "enter"))
            elif ch == "\t":
                events.append(("key", "tab"))
            elif ch in ("\x7f", "\x08"):
                events.append(("key", "backspace"))
            elif ch == "\x03":
                events.append(("key", "ctrl_c"))
            elif ch == "\x04":
                events.append(("key", "ctrl_d"))
            elif ch == "\x15":
                events.append(("key", "ctrl_u"))
            elif ch >= " ":
                events.append(("char", ch))
            i += 1
        self._buf = s[i:]
        return events

    def _decode_csi(self, seq: str) -> Optional[tuple[Any, ...]]:
        if seq == "\x1b[A":
            return ("key", "up")
        if seq == "\x1b[B":
            return ("key", "down")
        if seq == "\x1b[C":
            return ("key", "right")
        if seq == "\x1b[D":
            return ("key", "left")
        if seq == "\x1b[Z":
            return ("key", "shift_tab")
        mouse = parse_sgr_mouse(seq)
        if mouse is not None:
            btn, col_1, row_1, pressed = mouse
            return ("mouse", btn, col_1, row_1, pressed)
        dsr = parse_dsr_reply(seq)
        if dsr is not None:
            row_1, col_1 = dsr
            return ("dsr", row_1, col_1)
        return None


def parse_item_arg(raw: str) -> Button:
    """Parse a `VALUE|LABEL` item specification."""
    if "|" not in raw:
        raise ValueError(f"button item must be VALUE|LABEL, got: {raw!r}")
    value, label = raw.split("|", 1)
    value = value.strip()
    if not value:
        raise ValueError(f"button item has empty value: {raw!r}")
    return Button(value=value, label=label)


def options_buttons(filter_query: str = "") -> list[Button]:
    """Build clickable button descriptors for Options submenu (filtered or all)."""
    keys = filter_option_keys(filter_query)
    out: list[Button] = []
    for key in keys:
        choice, _display_label, action_label, _unit = OPTION_MENU_META[key]
        out.append(Button(value=str(choice), label=f"{choice}) {action_label}"))
    out.append(Button(value="p", label="p) Probe sort-mapping"))
    out.append(Button(value="0", label="0) Back"))
    return out


def _terminal_size_for(stream: TextIO) -> tuple[int, int]:
    try:
        size = os.get_terminal_size(stream.fileno())
        cols = size.columns if size.columns > 0 else 78
        lines = size.lines if size.lines > 0 else 24
        return max(40, min(cols, 140)), max(12, lines)
    except OSError:
        fallback = shutil.get_terminal_size((78, 24))
        cols = fallback.columns if fallback.columns > 0 else 78
        lines = fallback.lines if fallback.lines > 0 else 24
        return max(40, min(cols, 140)), max(12, lines)


def _format_block(
    layout: ButtonLayout,
    *,
    title: str,
    hint: str,
    typed: str,
    use_color: bool,
    width: int,
) -> tuple[list[str], int]:
    """Build all lines of the interactive widget and return (lines, button_offset)."""
    bold = "\x1b[1m" if use_color else ""
    dim = "\x1b[2m" if use_color else ""
    bold_cyan = "\x1b[1;36m" if use_color else ""
    reset = "\x1b[0m" if use_color else ""

    lines: list[str] = []
    max_w = max(40, width)
    if title:
        trimmed_title = _truncate_text(title, max_w)
        lines.append(f"{bold}{trimmed_title}{reset}" if bold else trimmed_title)
    button_offset = len(lines)
    lines.extend(layout.lines)
    if hint:
        trimmed_hint = _truncate_text(hint, max_w)
        lines.append(f"{dim}{trimmed_hint}{reset}" if dim else trimmed_hint)
    prompt_prefix = f"{bold_cyan}Choice:{reset} " if bold_cyan else "Choice: "
    typed_budget = max(8, max_w - len("Choice: ") - 1)
    shown_typed = (
        "…" + typed[-(typed_budget - 1) :] if len(typed) > typed_budget else typed
    )
    lines.append(f"{prompt_prefix}{shown_typed}")
    return lines, button_offset


def _write_block(
    out: TextIO,
    lines: Sequence[str],
    *,
    prev_line_count: int,
) -> None:
    buf: list[str] = []
    if prev_line_count > 1:
        buf.append(f"\x1b[{prev_line_count - 1}A")
    buf.append("\r\x1b[J")
    buf.append("\n".join(lines))
    out.write("".join(buf))
    out.flush()


def _input_ready(fd: int, timeout: float = 0.0) -> bool:
    try:
        ready, _, _ = select.select([fd], [], [], timeout)
        return bool(ready)
    except (OSError, ValueError):
        return False


def pick_button_interactive(
    buttons: Sequence[Button],
    *,
    title: str = "",
    hint: str = "Click or ↑/↓/←/→ + Enter · or type choice/command + Enter",
    style: str = "auto",
    max_cols: int = 3,
    use_color: Optional[bool] = None,
    in_stream: Optional[TextIO] = None,
    ui_stream: Optional[TextIO] = None,
    size_provider: Optional[Callable[[], tuple[int, int]]] = None,
) -> tuple[int, Optional[str]]:
    """Run the interactive button selector on a live TTY.

    Returns `(exit_code, value)`:
    - `(0, selected_value)` on click, Enter activation, or typed command submit.
    - `(EXIT_EOF, None)` on EOF / Ctrl+D.
    - `(EXIT_INTERRUPT, None)` on Ctrl+C / SIGTERM.
    - `(EXIT_FALLBACK, None)` when not attached to a real interactive TTY.
    """
    if not buttons:
        return EXIT_FALLBACK, None
    if os.environ.get("SETER_NO_BUTTONS"):
        return EXIT_FALLBACK, None
    if os.environ.get("TERM", "") == "dumb":
        return EXIT_FALLBACK, None

    src = sys.stdin if in_stream is None else in_stream
    out = sys.stderr if ui_stream is None else ui_stream
    try:
        in_fd = src.fileno()
        out_is_tty = out.isatty()
        in_is_tty = src.isatty()
    except (OSError, ValueError, AttributeError):
        return EXIT_FALLBACK, None
    if not (in_is_tty and out_is_tty):
        return EXIT_FALLBACK, None

    color = (not bool(os.environ.get("NO_COLOR"))) if use_color is None else use_color
    get_size = (
        (lambda: _terminal_size_for(out)) if size_provider is None else size_provider
    )

    try:
        old_attrs = termios.tcgetattr(in_fd)
    except termios.error:
        return EXIT_FALLBACK, None

    selected = 0
    typed = ""
    prev_line_count = 0
    top_row_1based = 0  # unknown until DSR reply
    button_offset = 0
    layout = ButtonLayout(lines=[], buttons=[], columns=1, col_width=0, style="pill")
    decoder = InputDecoder()
    interrupted = False
    resized = False
    dsr_sent = False

    def _on_sigterm(_signum: int, _frame: Any) -> None:
        nonlocal interrupted
        interrupted = True

    def _on_sigwinch(_signum: int, _frame: Any) -> None:
        nonlocal resized
        resized = True

    prev_sigterm = None
    prev_sigwinch = None
    try:
        prev_sigterm = signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError):
        prev_sigterm = None
    try:
        if hasattr(signal, "SIGWINCH"):
            prev_sigwinch = signal.signal(signal.SIGWINCH, _on_sigwinch)
    except (ValueError, OSError):
        prev_sigwinch = None

    def _redraw() -> None:
        nonlocal layout, prev_line_count, button_offset
        cols, rows = get_size()
        layout = render_buttons(
            buttons,
            selected,
            width=cols,
            height=rows,
            style=style,
            max_cols=max_cols,
            use_color=color,
        )
        block_lines, button_offset = _format_block(
            layout,
            title=title,
            hint=hint,
            typed=typed,
            use_color=color,
            width=cols,
        )
        _write_block(out, block_lines, prev_line_count=prev_line_count)
        prev_line_count = len(block_lines)

    def _request_dsr() -> None:
        nonlocal dsr_sent
        if dsr_sent:
            return
        if _input_ready(in_fd, 0.0):
            return
        dsr_sent = True
        try:
            out.write(DSR_QUERY_SEQ)
            out.flush()
        except OSError:
            pass

    def _finish_selection(chosen_label: str) -> None:
        # Leave a clean summary line below the menu without stray mouse mode.
        cols, rows = get_size()
        nonlocal layout, prev_line_count, button_offset
        layout = render_buttons(
            buttons,
            selected,
            width=cols,
            height=rows,
            style=style,
            max_cols=max_cols,
            use_color=color,
        )
        block_lines, button_offset = _format_block(
            layout,
            title=title,
            hint=hint,
            typed=chosen_label,
            use_color=color,
            width=cols,
        )
        _write_block(out, block_lines, prev_line_count=prev_line_count)
        prev_line_count = len(block_lines)

    try:
        # Build raw input mode with TCSADRAIN (not TCSAFLUSH) so type-ahead
        # keystrokes already buffered in the PTY are preserved, while keeping
        # output post-processing (\n -> \r\n) intact.
        raw_attrs = termios.tcgetattr(in_fd)
        raw_attrs[0] &= ~(
            termios.BRKINT
            | termios.ICRNL
            | termios.INPCK
            | termios.ISTRIP
            | termios.IXON
        )
        raw_attrs[1] |= termios.OPOST
        if hasattr(termios, "ONLCR"):
            raw_attrs[1] |= termios.ONLCR
        raw_attrs[2] &= ~(termios.CSIZE | termios.PARENB)
        raw_attrs[2] |= termios.CS8
        raw_attrs[3] &= ~(
            termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG
        )
        raw_attrs[6][termios.VMIN] = 1
        raw_attrs[6][termios.VTIME] = 0
        termios.tcsetattr(in_fd, termios.TCSADRAIN, raw_attrs)

        out.write(HIDE_CURSOR_SEQ + ENABLE_MOUSE_SEQ)
        out.flush()
        _redraw()
        _request_dsr()

        while not interrupted:
            if resized:
                resized = False
                top_row_1based = 0
                dsr_sent = False
                _redraw()
                _request_dsr()

            wait_timeout = 0.03 if decoder.has_pending_escape else 0.15
            try:
                ready, _, _ = select.select([in_fd], [], [], wait_timeout)
            except InterruptedError:
                continue

            if not ready:
                if decoder.has_pending_escape:
                    events = decoder.flush_escape()
                else:
                    if not dsr_sent:
                        _request_dsr()
                    continue
            else:
                # Read 1 byte at a time so type-ahead input intended for the
                # next prompt or shell `read` stays in the kernel PTY buffer.
                chunk = os.read(in_fd, 1)
                if not chunk:
                    return EXIT_EOF, None
                events = decoder.feed(chunk)

            for ev in events:
                kind = ev[0]
                if kind == "dsr":
                    end_row = ev[1]
                    # After drawing `prev_line_count` lines, the cursor sits on
                    # the final line (`end_row`).
                    block_top = end_row - (prev_line_count - 1)
                    if block_top >= 1:
                        top_row_1based = block_top + button_offset
                    continue

                if kind == "mouse":
                    btn_code, col_1, row_1, pressed = ev[1], ev[2], ev[3], ev[4]
                    if not pressed:
                        continue
                    if btn_code == 64:
                        selected = move_selection(layout, selected, "up")
                        _redraw()
                        continue
                    if btn_code == 65:
                        selected = move_selection(layout, selected, "down")
                        _redraw()
                        continue
                    if btn_code == 0 and top_row_1based >= 1:
                        hit = hit_test(layout, top_row_1based, col_1, row_1)
                        if hit is not None:
                            selected = hit
                            chosen = buttons[selected]
                            _finish_selection(chosen.label)
                            return 0, chosen.value
                    continue

                if kind == "key":
                    name = ev[1]
                    if name == "ctrl_c":
                        return EXIT_INTERRUPT, None
                    if name == "ctrl_d":
                        if not typed:
                            return EXIT_EOF, None
                        continue
                    if name == "ctrl_u":
                        if typed:
                            typed = ""
                            _redraw()
                        continue
                    if name == "esc":
                        if typed:
                            typed = ""
                            _redraw()
                        continue
                    if name == "backspace":
                        if typed:
                            typed = typed[:-1]
                            _redraw()
                        continue
                    if name in ("up", "down", "left", "right", "tab", "shift_tab"):
                        selected = move_selection(layout, selected, name)
                        _redraw()
                        continue
                    if name == "enter":
                        stripped = typed.strip()
                        if stripped:
                            _finish_selection(stripped)
                            return 0, stripped
                        chosen = buttons[selected]
                        _finish_selection(chosen.label)
                        return 0, chosen.value
                    continue

                if kind == "char":
                    ch = ev[1]
                    if ch == " " and not typed:
                        chosen = buttons[selected]
                        _finish_selection(chosen.label)
                        return 0, chosen.value
                    typed += ch
                    _redraw()

        return EXIT_INTERRUPT, None
    finally:
        try:
            termios.tcsetattr(in_fd, termios.TCSADRAIN, old_attrs)
        except termios.error:
            pass
        try:
            out.write(DISABLE_MOUSE_SEQ + SHOW_CURSOR_SEQ + "\n")
            out.flush()
        except OSError:
            pass
        if prev_sigterm is not None:
            try:
                signal.signal(signal.SIGTERM, prev_sigterm)
            except (ValueError, OSError):
                pass
        if prev_sigwinch is not None and hasattr(signal, "SIGWINCH"):
            try:
                signal.signal(signal.SIGWINCH, prev_sigwinch)
            except (ValueError, OSError):
                pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.terminal_buttons",
        description="Interactive clickable and arrow-key terminal buttons.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pick = sub.add_parser("pick", help="pick one button from --item specs")
    p_pick.add_argument("--title", default="")
    p_pick.add_argument(
        "--hint",
        default="Click or ↑/↓/←/→ + Enter · or type choice + Enter",
    )
    p_pick.add_argument("--style", choices=("auto", "box", "pill"), default="auto")
    p_pick.add_argument("--max-cols", type=int, default=3)
    p_pick.add_argument("--no-color", action="store_true")
    p_pick.add_argument("--item", action="append", default=[], dest="items")

    p_opts = sub.add_parser("pick-options", help="pick from Options submenu items")
    p_opts.add_argument("--filter", dest="query", default="")
    p_opts.add_argument("--style", choices=("auto", "box", "pill"), default="pill")
    p_opts.add_argument("--max-cols", type=int, default=2)
    p_opts.add_argument("--no-color", action="store_true")

    args = parser.parse_args(list(argv) if argv is not None else None)
    use_color = False if args.no_color else None

    if args.cmd == "pick":
        try:
            buttons = [parse_item_arg(raw) for raw in args.items]
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        rc, value = pick_button_interactive(
            buttons,
            title=args.title,
            hint=args.hint,
            style=args.style,
            max_cols=args.max_cols,
            use_color=use_color,
        )
    elif args.cmd == "pick-options":
        title = (
            f'Options actions (filter "{args.query.strip()}")'
            if args.query.strip()
            else "Options actions"
        )
        hint = "Click or ↑/↓/←/→ + Enter · f <word> filter · a all · r <#> reset · ? <#> explain"
        rc, value = pick_button_interactive(
            options_buttons(args.query),
            title=title,
            hint=hint,
            style=args.style,
            max_cols=args.max_cols,
            use_color=use_color,
        )
    else:
        return 2

    if rc == 0 and value is not None:
        sys.stdout.write(value + "\n")
        sys.stdout.flush()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
