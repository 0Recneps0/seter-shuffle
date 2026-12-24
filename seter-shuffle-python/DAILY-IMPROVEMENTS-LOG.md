# Daily Improvements Log

Tracks daily automated improvements committed to `daily-improvements` across the four rotating pillars: `[efficiency]`, `[reliability]`, `[ux]`, and `[feature]`.

Plan & steering notes live in the **SeTeR Shuffle** NotebookLM notebook (`076df60f-7923-41a7-a272-bf58ff6e01f7`).

---

## 2026-12-23 — `[reliability]` Local Options API origin/host guard, macOS test fix, and stale 19-settings docs

- **Summary:**
  - Added `_parse_host_header()` and `_check_local_post_origin()` to `options_page.py` POST routes (`/api/settings`, `/api/action`) to reject foreign `Host` headers (DNS rebinding), foreign/`null`/wrong-port `Origin` headers, and `Sec-Fetch-Site: cross-site` requests with HTTP `403`.
  - Fixed `test_api_playlists_unavailable_without_music` in `tests/test_options_page.py` by clearing `SETER_MENU_LIST_FILE` and mocking `options_page.subprocess.run` to raise `FileNotFoundError`, making the test deterministic on macOS with Music.app installed.
  - Updated stale `"19 settings"` / `"19 persisted options"` docstrings and comments to `25` in `options.py`, `options_page.py`, and `run.sh` (historical changelog/README notes preserved).
  - Added unit tests for `Host`, `Origin`, and `Sec-Fetch-Site` enforcement across `/api/settings` and `/api/action`.
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/options_page.py`
  - `seter-shuffle-python/seter_shuffle/options.py`
  - `seter-shuffle-python/run.sh`
  - `seter-shuffle-python/tests/test_options_page.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --select E9,F`, `bash -n`, and 53/53 tests passed (`tests/test_options_page.py`, `tests/test_options_actions.py`, `tests/test_options_module.py`, `tests/test_options_parity.py`) in 13.3s under temporary fake `HOME`.
- **Next idea (`[ux]`, single-place terminal-first):** Build a compact unified terminal menu status header + grouped/searchable 25-option view in `run.sh` / stdlib Python so every workflow shines in one place.

## 2026-12-24 — `[ux]` Unified terminal status header and grouped, searchable 25-option view

- **Summary:**
  - Added stdlib-only `seter_shuffle/terminal_ui.py` (Python 3.9+, strictly read-only, zero `Music.app` or network calls, never quarantines `song-features.json`).
  - Renders a compact Unicode box status card below the main menu banner showing: last daily run status/timestamp (including `Operation not permitted` / TCC hints), measured feature coverage (with Unicode mini bar when a library manifest is present, plus Deezer and overview counts), last logged sync note (never claims "safe on phone"), and a time-aware Deezer unauthenticated API sunset reminder (expected Jan 2027).
  - Renders a grouped, ANSI-alignment-safe 25-option box table mapping each setting to its existing choice number (`1`–`25`), `* (default ...)` modified markers, `[ENV: VAR=val]` locked badges, live modified/env-locked counts, and a compact action key preserving all existing menu labels.
  - Wired `print_menu_status_header`, keyword filtering (`f <word>`, `/<word>`, `a` to clear), one-key reset-to-default (`r <#>` using existing `options_set_*` shell helpers to prevent stale-env drift), and actionable next-step error hints into `run.sh` (bash 3.2-safe, zero new `[@]` expansions, ANSI color enabled only when stdout is a TTY, plain fallback preserved when extracted standalone).
  - Added 12 unit/integration tests in `tests/test_terminal_ui.py` (including PTY color verification and corrupt-cache non-quarantine check).
  - Discovered follow-up: `options.py`'s `get_option_value()` reads env overrides for `dedupe_match` but not `flow_shape` (so `[ENV: SETER_FLOW_SHAPE=wave]` displays alongside the file value `arc`).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/terminal_ui.py`
  - `seter-shuffle-python/run.sh`
  - `seter-shuffle-python/tests/test_terminal_ui.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --select E9,F`, `bash -n` and `/bin/bash -n` (bash 3.2), and 191/191 affected tests passed under temporary fake `HOME` (`test_terminal_ui.py`, `test_menu_options.py`, `test_menu_full_options.py`, `test_options_module.py`, `test_options_parity.py`, `test_flow_playlists.py` sandboxed; `test_options_page.py` and `test_options_actions.py` with localhost allowed: 43/43).
- **Next idea (`[efficiency]`):** Prioritize Flow-eligible/favorite/high-play songs in `fetch-features`, skip 90-day misses before building queries, and memoize artist/title normalization within a run.
