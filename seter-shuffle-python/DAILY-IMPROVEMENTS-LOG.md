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
