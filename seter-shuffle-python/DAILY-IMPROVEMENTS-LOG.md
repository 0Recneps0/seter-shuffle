# Daily Improvements Log

Tracks automated improvements committed to `experimental` across the four rotating pillars: `[efficiency]`, `[reliability]`, `[ux]`, and `[feature]`.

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

## 2026-12-25 — `[efficiency]` Flow-eligible fetch-features prioritization, single-pass miss skipping, Spotify title index, and normalization memoization

- **Summary:**
  - Added shared `prioritize_tracks()` in `features_store.py` (deduplicating by `persistent_id` and ordering Flow-eligible tracks first, then favorited, then highest `played_count`, then input order) and wired it into `fetch_reccobeats`, `fetch_previews`, and `fetch_deezer` so `--limit` runs deliver the highest Flow impact first.
  - Collapsed redundant 2–3× full-library `has_source()` / `miss_active()` scans in `fetch_previews` and `fetch_deezer` into a single pass that skips cached hits and fresh 90-day misses before building any query or sleeping, and fixed 3-consecutive-failure circuit-breaker accounting so `stats["checked"]` is never double-counted.
  - Added `_build_spotify_title_index()` for per-run indexed fallback lookups inside `spotify_id_for()` (called by `fetch_reccobeats`), replacing $O(N \times M)$ cache scans with $O(1)$ average title-bucket lookups while preserving exact unique-title / ambiguous-refusal behavior.
  - Added bounded stdlib `functools.lru_cache(maxsize=4096)` memoization around `normalize_name()` (`features_store.py`), `_deezer_norm()`, and `_deezer_title()` (`features_deezer.py`), keeping non-string/unhashable inputs safe.
  - Added 7 focused tests in `tests/test_fetch_efficiency.py`.
  - Pushed to `experimental` (per `AGENTS.md` and the 2026-12-24 NotebookLM plan update; `main` untouched).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/features_store.py`
  - `seter-shuffle-python/seter_shuffle/features_deezer.py`
  - `seter-shuffle-python/seter_shuffle/song_features.py`
  - `seter-shuffle-python/tests/test_fetch_efficiency.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --select E9,F`, `bash -n` and `/bin/bash -n` passed; 139/139 targeted tests passed in 3.6s; full suite 1,147/1,147 passed under temporary fake `HOME` (1,133 in sandbox, plus 77/77 in `test_options_actions`, `test_options_page`, and `test_song_overviews` with localhost allowed).
- **Next idea (`[feature]`):** Add read-only Source Disagreement Inspector (`data-quality --disagreements` + terminal menu entry) comparing ReccoBeats / preview / full-file / Deezer BPM & gain side-by-side for >25pt gaps.

## 2026-12-26 — `[feature]` Read-only Source Disagreement Inspector (`data-quality --disagreements` + menu 14)

- **Summary:**
  - Added `sources_from_entry()` and strictly read-only `load_feature_entries_readonly()` in `features_store.py` (never calls `_quarantine()`, leaving corrupt `song-features.json` files untouched on disk) and reused `sources_from_entry()` in `FeatureStore.sources_for()`.
  - Added `INSPECTOR_SOURCES`, `disagreement_inspector_report()`, and `format_disagreements()` in `song_data.py` to list every track whose voting sources diverge by `>25` energy points (uncapped, sorted by `-max_gap`, artist, title, ID) with ReccoBeats / Apple or Deezer preview / full local file / panel-only Deezer BPM & loudness/gain side-by-side in ANSI-safe Unicode box cards. Marks replaced previews (`replaced by local_file`), surfaces `slow-start` / `late-peak` / `snippet` / `deezer-preview` / `dur-unverified` notes and `TEMPO DISAGREE` / `LOUDNESS DIVERGE` flags, documents Deezer gain sign (`more negative = quieter`), counts non-`>25pt` panel-flagged songs separately, and ignores malformed metadata (`NaN`/`Inf`/string/bool BPM or duration) safely.
  - Wired `--disagreements` into `cli.py data-quality` (plus `--out` JSON output, auto-color only on TTY without `NO_COLOR`), switched `_cmd_data_quality` to `load_feature_entries_readonly()` with explicit unreadable-cache warning, and wired `run.sh data-quality [--disagreements]` + main menu choice `14) Inspect source disagreements (>25pt)` (preserving `13) Song data quality report`, bash 3.2-safe).
  - Added 7 focused unit/integration tests in `tests/test_disagreement_inspector.py`.
  - Pushed to `experimental` (per `AGENTS.md` and the 2026-12-24 NotebookLM plan update; `main` untouched).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/features_store.py`
  - `seter-shuffle-python/seter_shuffle/song_data.py`
  - `seter-shuffle-python/seter_shuffle/cli.py`
  - `seter-shuffle-python/run.sh`
  - `seter-shuffle-python/tests/test_disagreement_inspector.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --select E9,F`, `bash -n`, and `/bin/bash -n` (bash 3.2) passed; 130/130 targeted tests passed in 4.4s; full suite 1,154/1,154 passed under temporary fake `HOME` (1,140 in sandbox, plus 77/77 in `test_options_actions`, `test_options_page`, and `test_song_overviews` with localhost allowed). Note: running the full suite again flipped 6 repo `*.sh` modes to `100755`; restored all 6 to `100644` before committing.
- **Next idea (`[reliability]`, time-sensitive before Jan 2027):** Graceful Deezer API sunset handling in `features_deezer.py` + CLI/terminal hint (handle `403`/`410`/permanent deprecation responses without polluting retry queues or misreporting healthy songs).

## 2026-12-27 — `[reliability]` Pin Python 3.9 CI job to `ubuntu-24.04` and disable `fail-fast`

- **Summary:**
  - Prior commit `43596eae` completed all remaining v4.0+ Improvement Plan items across `[efficiency]`, `[reliability]`, `[ux]`, and `[feature]` (including retiring `options_page.py`, adding `DeezerApiDeprecated` handling, and expanding CI to Python `3.9` + `3.12`).
  - GitHub Actions run `52137659619` on `experimental` failed in `check (3.9)` because `ubuntu-latest` moved to Ubuntu 26.04.1 LTS, where `actions/python-versions` does not provide prebuilt Python `3.9` (`x64`), cancelling `check (3.12)` mid-test-run.
  - Updated `.github/workflows/ci.yml` (`fe93d401`) to run Python `3.9` on `ubuntu-24.04`, keep Python `3.12` on `ubuntu-latest`, and set `fail-fast: false` so both matrix legs always finish reporting.
  - Run `52143658731` passed `check (3.12, ubuntu-latest)` (1,224/1,224) and passed 1,223/1,224 on `check (3.9, ubuntu-24.04)`, catching a real Python 3.9 bug: `typing.get_type_hints()` in `RediscoverTypeHintsTests.test_type_hints_resolve` failed on PEP 604 `X | Y` annotations in `rediscover.py` (fixed on 2026-12-28).
  - Note: automated prompt still referenced `daily-improvements`; pushed to `experimental` per `AGENTS.md` and the 2026-12-24 NotebookLM plan update (`main` untouched).
- **Files changed:**
  - `.github/workflows/ci.yml`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on package; `E9,F,FA` on tests), `bash -n` and `/bin/bash -n` (bash 3.2), YAML parse check, and GitHub Actions matrix verification on `experimental`.
- **Next idea (`[ux]` / housekeeping):** Review and set the blank GitHub repository description and topics (requires user confirmation), and confirm the pending manual macOS cache check (`./run.sh fetch-features 10 && ./run.sh fetch-features deezer 10 && ./run.sh data-quality`).

## 2026-12-28 — `[reliability]` Fix Python 3.9 `rediscover.py` type hints and upgrade CI actions to Node 24

- **Summary:**
  - Finished and pushed the Python 3.9 compatibility fix for `seter_shuffle/rediscover.py` (replacing PEP 604 `X | Y` annotations with `typing.Optional` / `typing.Union` so `typing.get_type_hints()` succeeds under Python 3.9, resolving the single failure in CI run `52143658731`).
  - Extended `RediscoverTypeHintsTests.test_type_hints_resolve` in `tests/test_cleanup_fixes.py` to cover `load_rediscover_history` and `record_rediscover_history` as well (all 8 annotated helpers with optional/union types).
  - Upgraded `.github/workflows/ci.yml` from `actions/checkout@v4` and `actions/setup-python@v5` to `actions/checkout@v7` and `actions/setup-python@v7` (both `using: node24`), clearing the GitHub Actions Node.js 20 deprecation warnings.
  - Note: automated prompt still referenced `daily-improvements`; pushed to `experimental` per `AGENTS.md` and the 2026-12-24 NotebookLM plan update (`main` and `daily-improvements` untouched).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/rediscover.py`
  - `seter-shuffle-python/tests/test_cleanup_fixes.py`
  - `.github/workflows/ci.yml`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on package; `E9,F,FA` on tests), `bash -n` and `/bin/bash -n` (bash 3.2), targeted tests + `test_cleanup_fixes.py` and `test_rediscover*` under temporary fake `HOME`, and live GitHub Actions Python 3.9 + 3.12 matrix verification on `experimental`.
- **Next idea (`[reliability]` / `[ux]`):** Confirm the `ResourceWarning: unclosed file` seen in Python 3.9 CI logs (isolate and close the handle cleanly), review the blank GitHub repo description/topics with the user, and update the scheduled automation prompt branch from `daily-improvements` to `experimental`.

## 2026-12-28 — `[feature]` Zero-API-key Gemini subscription integration (`gemini-antigravity-bridge` + clipboard web flow)

- **Summary:**
  - Enhanced `seter_shuffle/smart_playlists.py` with zero-API-key Gemini subscription paths:
    - Local `~/gemini-antigravity-bridge` integration (`resolve_gemini_bridge_cli`, `gemini_bridge_status`, `send_prompt_to_gemini_bridge`, `list_gemini_bridge_replies`, `mark_gemini_bridge_done`, `select_bridge_playlist_reply`) plus `for_bridge=True` prompt reply instructions (`post_handoff_note` + `seter-playlist,<theme>` tags). Never reads bridge tokens or secrets.
    - macOS clipboard import helper (`read_clipboard_text()` via `pbpaste`) and `--clipboard` option on `smart-playlist import`.
    - New subcommands: `bridge-status`, `send-bridge`, `import-bridge` (`--id`, `--theme`, `--mark-done`).
  - Wired all new subcommands and `--clipboard` into `seter_shuffle/cli.py` and `run.sh`, skipping the Music lock unless `--apply` is passed and putting the zero-key Gemini web clipboard & bridge inbox workflows first in menu `16) Smart Vibe Playlists` (leaving optional API key `generate` at choice `6)`). Fixed `import-bridge` menu flow to run `--mark-done` only on `--apply` so previewing never consumes the reply before apply.
  - Cleaned up the 2 stale `options_page.py` comments in `seter_shuffle/options.py` (`L6`, `L308`).
  - Added unit & mocked CLI tests in `tests/test_smart_playlists.py` covering `for_bridge=True`, bridge resolve/status/send/list/select/done, and clipboard import.
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/smart_playlists.py`
  - `seter-shuffle-python/seter_shuffle/cli.py`
  - `seter-shuffle-python/seter_shuffle/options.py`
  - `seter-shuffle-python/run.sh`
  - `seter-shuffle-python/tests/test_smart_playlists.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on modified package files; `E9,F,FA` on test), `bash -n` and `/bin/bash -n` (bash 3.2), `38/38` unit tests (`test_smart_playlists.py`, `test_options_*.py`), mocked CLI subcommand round-trip checks under temp `HOME`, and read-only live `smart-playlist bridge-status` check (`available, attached`).

## 2026-12-29 — `[ux]` Interactive clickable and arrow-key terminal buttons in `run.sh`

- **Summary:**
  - Added stdlib-only `seter_shuffle/terminal_buttons.py` (Python 3.9+, zero third-party deps, normal screen buffer so banners, status headers, and history stay in scrollback) rendering responsive multi-column Unicode box buttons (`╭─╮││╰─╯` for compact submenus) and sleek 1-line pill buttons (`[▸ ...]` for dense menus).
  - Supports SGR mouse reporting (`\x1b[?1000h\x1b[?1006h`) with DSR cursor-position query (`\x1b[6n`) for accurate normal-buffer left-click activation and wheel highlight scrolling, arrow keys (`↑/↓/←/→`, CSI and SS3 forms) plus `Tab`/`Shift-Tab` + `Enter`/`Space` navigation, and direct live typing (`0`–`25`, `p`, `a`, `q`, `f <word>`, `/<word>`, `r <#>`, `? <#>`) echoed on the `Choice:` line.
  - Uses `termios` `TCSADRAIN` (preserving type-ahead input), single-byte PTY reads (preserving buffered input across consecutive prompts), non-zero terminal size fallback for PTYs reporting `0x0`, `NO_COLOR`-safe reverse-video highlighting, and guaranteed cleanup (`\x1b[?1006l\x1b[?1000l\x1b[?25h` + `termios` & signal restoration) on every exit path (selection, `Ctrl+D`, `Ctrl+C`, `SIGTERM`).
  - Wired into `run.sh` (bash 3.2-safe, zero new `[@]` expansions) across the main menu (`1`–`17` + `0`), Options submenu (filtered buttons via `pick-options` paired with `terminal_ui options --no-actions`), Fetch song data (`1`–`6` + `0`), Flow presets (`1`–`5` + `0`), and Smart Vibe Playlist (`1`–`7` + `0`), keeping exact plain `printf` + `read -r` fallback whenever stdin/stdout/stderr is not a TTY, `TERM=dumb`, or `SETER_NO_BUTTONS=1`.
  - Added 13 unit and real-PTY tests in `tests/test_terminal_buttons.py` (including arrow nav, SGR mouse click hit-testing via DSR, typed Options filter command, `Ctrl+D`/`Ctrl+C` cleanup, non-TTY/`SETER_NO_BUTTONS`/`TERM=dumb` fallback, `script` PTY integration, and end-to-end `pty.openpty()` menu -> Options -> filter -> back -> quit).
  - Note: automated prompt referenced `daily-improvements`; pushed to `experimental` per `AGENTS.md` and the NotebookLM plan note (`main` and `daily-improvements` untouched).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/terminal_buttons.py`
  - `seter-shuffle-python/run.sh`
  - `seter-shuffle-python/tests/test_terminal_buttons.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on `seter_shuffle`; `E9,F,FA` on `tests/test_terminal_buttons.py`), `bash -n` and `/bin/bash -n` (bash 3.2) passed; 140/140 targeted tests passed under temporary fake `HOME` (`test_terminal_buttons.py` 13/13 plus 127/127 across `test_terminal_ui.py`, `test_menu_options.py`, `test_menu_full_options.py`, `test_menu_picker.py`, `test_menu_bug.py`, `test_smart_playlists.py`, and `test_flow_presets.py`).
- **Next idea (`[reliability]`):** Isolate and close the `ResourceWarning: unclosed file <_io.TextIOWrapper name=3 encoding='UTF-8'>` seen in Python 3.9 and 3.12 CI test logs (`run 52412193839`), and ask the user whether to update the scheduled automation prompt branch from `daily-improvements` to `experimental` and fill in the blank GitHub repository description/topics.

## 2026-12-30 — `[reliability]` Close leaked `holder.stdout` pipe in `test_run_lock.py`

- **Summary:**
  - Reproduced the exact `ResourceWarning: unclosed file <_io.TextIOWrapper name=3 encoding='utf-8'>` flagged in Python 3.9 and 3.12 CI logs (`run 52412193839`) using `python3 -X tracemalloc=5 -W always::ResourceWarning`: it originated in `tests/test_run_lock.py` line 59 (`test_second_run_is_refused_while_owner_alive`), where `holder = subprocess.Popen(..., stdout=subprocess.PIPE, text=True)` never closed `holder.stdout` on cleanup. (Earlier macOS checks skipped it because they only scanned `test_[f-p]*.py`.)
  - Updated `test_second_run_is_refused_while_owner_alive` to assert `holder.stdout is not None` and close `holder.stdout` inside a nested `finally:` block after `holder.kill()` / `holder.wait()`.
  - Confirmed zero `ResourceWarning`s across the entire 1,240-test suite (`python3 -W always::ResourceWarning -m unittest discover -s tests`).
  - Note: automated prompt referenced `daily-improvements`; pushed to `experimental` per `AGENTS.md` and the 2026-12-24 NotebookLM plan update (`main` and `daily-improvements` untouched).
- **Files changed:**
  - `seter-shuffle-python/tests/test_run_lock.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on `seter_shuffle`; `E9,F,FA` on `tests`), `bash -n` and `/bin/bash -n` (bash 3.2) passed; `test_run_lock.py` 9/9 passed under `-W error::ResourceWarning`; full suite `1,240/1,240` passed under `-W always::ResourceWarning` with zero `ResourceWarning`s in 159.7s under temporary fake `HOME`.
- **Next idea (`[ux]` / housekeeping):** Complete the manual macOS Terminal / iTerm2 click check of `terminal_buttons.py` (and optionally extend interactive buttons to `menu_pick_playlist` and the `selfprobe` target picker), and ask the user whether to update the scheduled automation prompt branch from `daily-improvements` to `experimental` and fill in the blank GitHub repository description/topics.

## 2026-12-31 — `[efficiency]` Single-pass `song-overviews` directory indexing across overview readers

- **Summary:**
  - Added strictly read-only, fail-soft `list_overview_filenames()` in `song_overviews.py` using `os.scandir()` (checking `.txt` suffix before `entry.is_file()` and catching per-entry `OSError` for broken symlinks) to avoid per-file `stat()` calls and repeated `open()`/`ENOENT` syscalls.
  - Updated `fetch_missing_overviews()` (`song_overviews.py`) to index `store.root` once before scanning tracks: skips `overview_slug()` when the folder is empty/missing and skips `store.exists()` for uncached tracks, while still checking `store.exists()` on matching `.txt` files so empty/whitespace-only files are still re-fetched.
  - Updated `_read_overview_vibe_readonly()` / `select_candidates()` (`smart_playlists.py`) to index `song-overviews/` once per run and skip `overview_slug()` (when empty/missing) and `read_text()` for uncached tracks. Benchmark on 5,000 tracks with empty `song-overviews/`: `0.0690s` -> `0.0311s` (**2.2x faster**, eliminating 5,000 `ENOENT` opens); with 200/5,000 cached overviews: `0.0411s` (eliminating 4,800 `ENOENT` opens).
  - Updated `_read_overview_readonly()` / `load_flow_context_readonly()` (`explain.py`) to index `song-overviews/` lazily on the first track needing `sig` verification (0 scans when `overviews_enabled=False` or no track carries a `sig`) and skip `read_text()` for uncached tracks.
  - Updated `read_feature_coverage()` (`terminal_ui.py`) to count overview `.txt` files via `os.scandir()` directly (zero new imports to keep menu startup light; avoids per-file `stat()` calls).
  - Added 7 focused tests in `tests/test_overview_lookup_efficiency.py` (Python 3.9-compatible).
  - Note: automated prompt referenced `daily-improvements`; pushing to `experimental` per `AGENTS.md` and the 2026-12-24 NotebookLM plan update (`main` and `daily-improvements` untouched).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/song_overviews.py`
  - `seter-shuffle-python/seter_shuffle/smart_playlists.py`
  - `seter-shuffle-python/seter_shuffle/explain.py`
  - `seter-shuffle-python/seter_shuffle/terminal_ui.py`
  - `seter-shuffle-python/tests/test_overview_lookup_efficiency.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on package; `E9,F,FA` on tests), `bash -n` and `/bin/bash -n` (bash 3.2) passed; 130/130 targeted tests passed in 8.1s; full suite `1,247/1,247` passed in 155.0s under `-W always::ResourceWarning` with zero `ResourceWarning`s under temporary fake `HOME`.
- **Next idea (`[feature]` / `[ux]`):** Check whether `rediscover.py` (`_sample_picks` precomputed artist/album keys + $O(1)$ count dicts) or extending `terminal_buttons.py` to `menu_pick_playlist` and the `selfprobe` target picker fits best next; confirm pending manual macOS Terminal click check, updating the scheduled automation prompt from `daily-improvements` to `experimental`, and filling in the blank GitHub repo description/topics.

## 2027-01-01 — `[feature]` Post-Deezer source resilience breakdown in `data-quality`

- **Summary:**
  - Added strictly read-only `features.source_resilience` accounting inside `data_quality_report()` (`seter_shuffle/song_data.py`), partitioning every library track into one mutually exclusive resilience tier summing to `total`: `resilient` (`local_file` and/or `reccobeats`, with `resilient_local_file`, `resilient_reccobeats`, and `resilient_both` subcounts), `preview_only_itunes`, `preview_only_deezer` (active `apple_preview` vote with `provenance.preview_provider == "deezer"`, case-insensitive), `deezer_panel_only` (Deezer panel BPM/gain with zero energy vote), and `uncovered`.
  - Also counts `deezer_preview_total` (any active `apple_preview` vote sourced from Deezer fallback — excluding previews replaced by `local_file`, since `fuse_sources()` drops them) and collects up to `examples` highest-played tracks for `preview_only_deezer_examples` and `deezer_panel_only_examples` (malformed non-string/bool metadata handled safely).
  - Rendered the `Source resilience (post-Deezer sunset):` section in `format_data_quality()` with percentages, active Deezer-fallback preview notice, top-played at-risk track lines (`DEEZER-FALLBACK PREVIEW` / `DEEZER-ONLY PANEL`), and an actionable tip while staying backwards-compatible with legacy feature report dicts lacking `source_resilience`.
  - Added 4 focused unit/CLI tests in `tests/test_post_deezer_coverage.py` (Python 3.9-compatible), including end-to-end `cli_main(["data-quality", ...])` verification that `song-features.json` stays untouched on disk.
  - Note: automated prompt referenced `daily-improvements`; pushing to `experimental` per `AGENTS.md` and the 2026-12-24 NotebookLM plan update (`main` and `daily-improvements` untouched).
- **Files changed:**
  - `seter-shuffle-python/seter_shuffle/song_data.py`
  - `seter-shuffle-python/tests/test_post_deezer_coverage.py`
  - `seter-shuffle-python/DAILY-IMPROVEMENTS-LOG.md`
- **Verification:** `ruff check --target-version py39` (`E4,E7,E9,F,B,FA` on package; `E9,F,FA` on new test), `bash -n` and `/bin/bash -n` (bash 3.2) passed; targeted 8-file suite 117/118 before fixture key fix (`"tracks"` -> `"entries"`); after fix, `test_post_deezer_coverage.py` 4/4 and full suite `1,251/1,251` passed in 152.7s under `-W always::ResourceWarning` with zero `ResourceWarning`s under temporary fake `HOME`.
- **Next idea (`[ux]` / `[efficiency]`):** Extend interactive terminal buttons (`terminal_buttons.py`) to `menu_pick_playlist` and the `selfprobe` target picker (or evaluate `rediscover.py` `_sample_picks()` precomputed keys + `O(1)` count dicts); confirm pending manual macOS Terminal click check, updating the scheduled automation prompt from `daily-improvements` to `experimental`, and filling in the blank GitHub repo description/topics.
