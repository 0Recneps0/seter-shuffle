# SeTeR Shuffle

True-random (Fisher-Yates) shuffle, **Flow** energy-arc sequencing, **Rediscover**, duplicate removal, measured audio features, and automatic daily runs for Apple Music — built around one rule: **never lose songs.**

**Current release: `v4.0` (Python core)** — active development lives in [`seter-shuffle-python/`](seter-shuffle-python/). See [`seter-shuffle-python/README-PYTHON.md`](seter-shuffle-python/README-PYTHON.md) for the deep-dive guide and [`seter-shuffle-python/CHANGELOG-EXPERIMENTAL-PYTHON.md`](seter-shuffle-python/CHANGELOG-EXPERIMENTAL-PYTHON.md) for full release history.

---

## Why SeTeR Shuffle?

Apple Music's built-in shuffle only changes playback order locally. SeTeR Shuffle **rewrites a playlist's actual order** so it stays truly random on every synced device, keeps artists spaced out, builds energy-arc **Flow** sets using measured audio features (and optional local AI tagging), revives forgotten favorites with **Rediscover**, and can run automatically every morning via `launchd`.

The Python core uses **only the Python standard library** and never talks to Music directly. All Music.app access goes through the sandboxed AppleScript bridge in [`seter-shuffle-python/bridge/`](seter-shuffle-python/bridge/), and every preview/fetch/audit command is strictly read-only for Music.

## Quick start (v4.0)

### Option A — Release zip (recommended)

1. Download **`seter-shuffle-python-v4.0.zip`** from the [Releases page](https://github.com/0Recneps0/seter-shuffle/releases).
2. Unzip it and double-click **`SeTeR-Shuffle-Install.command`** (or run `bash install-or-update.sh` inside the folder).
3. Answer `yes` once.

### Option B — From a git clone

```bash
git clone https://github.com/0Recneps0/seter-shuffle.git
cd seter-shuffle
bash install-or-update.sh
```

The installer verifies Python 3.9+, installs or updates `~/Documents/SeTeRShufflePython` (backing up every differing file into `previous-versions/<timestamp>/`), builds the signed `~/Applications/SeTeR Shuffle Daily.app` launcher so `launchd` can execute `daily.sh` cleanly under macOS TCC, configures the 8:00 AM `com.seter.python.daily` schedule, and keeps all backups, logs, and Rediscover history untouched. If the legacy v2.6 daily job is still enabled, it runs a dry run before migrating it (rollback: `bash ~/Documents/SeTeRShufflePython/migrate-to-python.sh --rollback`).

## What's new in v4.0

- **Single-place terminal UI** — consolidated main menu (`1`–`17`) with live status dashboard, grouped/searchable 25-option table, inline `? <#>` option descriptions, and `p` sort-mapping (`selfprobe`) green/yellow/red health & probe actions (legacy `options_page.py` browser server retired).
- **Unified `fetch-data` & live progress** — one workflow combining ReccoBeats, local Apple 30s preview DSP (with Deezer 30s preview fallback), and Wikipedia/MusicBrainz song overviews, with inline TTY progress bars, ETA, skip-reason breakdown, and graceful Deezer API sunset handling.
- **Explainable Flow & Smart Vibe Playlists** — terminal Flow arc visualizer (`flowPreview --why`), per-pick `--why` explanations (`flowPreview --why`, `rediscover-preview --why`), custom Flow presets (`flow-presets`, `flow --preset`), read-only duplicate & metadata `hygiene` advisor, read-only `snapshots` browser, and Cloud-LLM `smart-playlist` (Gemini API key or zero-key prompt export/import).
- **Measured audio features & iCloud propagation** — ReccoBeats, Apple 30s previews, full-file energy profiles, panel-only Deezer `bpm`/`gain`, honest two-phase iCloud sync progress bar with macOS daemon/DB probes, and `daily-status` missed/blocked alerts.
- **Modular architecture & CI** — stdlib-only core (`options.py`, `state_reports.py`, `progress.py`, `explain.py`, `hygiene.py`, `presets.py`, `snapshots.py`, `smart_playlists.py`, `features_*.py`), colon-safe `run_py`, bash 3.2-safe scripts, and automated GitHub Actions CI (Python 3.9 & 3.12, `ruff`, `bash -n`, and unit tests).

## Features

- **Shuffle** — rewrite any regular playlist in place (preserving name, artwork, and description) or build a whole-library `SeTeR Shuffle` playlist (`100 / 250 / 500 / 1000 / all` or custom size). Configurable artist spacing (`1–5`), collab splitting, and `feat.` handling.
- **Flow** — build a sequenced energy-arc playlist (`arc`, `rise`, `fall`, or `wave`) from your whole library or a chosen source playlist, using measured energy, optional AI mood/energy tags, and recent-play skipping.
- **Rediscover** — forgotten favorites weighted by plays, favorites, ratings, skips, and time forgotten, with per-artist caps, cooldown history, and configurable size limits.
- **Remove duplicates (dedupe)** — remove repeats by Music persistent ID or by matching song metadata, keeping original order.
- **Undo** — restore the most recent in-place change from the automatic pre-change snapshot.
- **Daily automation** — `launchd` job (`com.seter.python.daily`, default 8:00 AM, launched via signed `~/Applications/SeTeR Shuffle Daily.app`) that self-probes targets, dedupes, shuffles, refreshes Flow and Rediscover, saves a daily library manifest, and logs to `~/Library/Logs/seter-shuffle-python/daily.log`.
- **Smart Vibe Playlists** — generate Spotify-style vibe playlists (`hype`, `chill`, `focus`, `late-night`, `feel-good`, `workout`, or custom prompts) using a user-supplied Gemini API key or zero-key `export-prompt` / `import`, strictly previewed and validated before applying.

## Measured audio features & source weights

`seter_shuffle/features_store.py` fuses sources by `base_weight × confidence` (never a naive average):

| Source | Base weight | Default confidence | Effective weight | Role |
|---|---:|---:|---:|---|
| `local_file` | `1.0` | `0.85` | `0.85` | Full local audio file DSP (replaces preview when decodable) |
| `reccobeats` | `1.0` | `0.80` | `0.80` | Audio features via cached Spotify matches |
| `apple_preview` | `0.7` | `0.55` | `0.385` | 30s preview DSP (iTunes Search, with Deezer 30s fallback) |
| `deezer` | `0.0` | `0.70` (`0.45` unverified) | `0.0` | Panel-only `bpm` / `gain` metadata (never votes on energy) |

- Agreement within **25 energy points** adds `+0.03` confidence (capped at `0.95`).
- Disagreement over **25 energy points** multiplies confidence by `0.75` and flags `SOURCES DISAGREE` in AI prompts and the data quality report.
- Genuine misses are cached for **90 days**; transient lookup errors are never cached as misses, and searches stop after 3 consecutive failures.
- Full-file profiles score scalar energy as `65% mean + 35% peak` so slow intros don't silently drag down late-peak tracks.

## Menu & CLI usage

Launch the interactive terminal menu from your install directory:

```bash
cd ~/Documents/SeTeRShufflePython
./run.sh
```

| Menu # | Action | Notes |
|---:|---|---|
| `1` | Shuffle a playlist | In place, or whole library into `SeTeR Shuffle` |
| `2` | Rediscover | Refresh `SeTeR Rediscover` |
| `3` | Remove duplicates (dedupe) | Match by song or persistent ID |
| `4` | Undo last shuffle | Restore from latest backup |
| `5` | Flow | Build/refresh the Flow playlist |
| `6` | Flow preview | Read-only order preview |
| `7` | Audit | Read-only tag-coverage audit |
| `8` | Options | All 25 persisted settings |
| `9` | Fetch song data (features & overviews) | Unified submenu: recommended, features, ReccoBeats, previews, Deezer panel, or overviews |
| `10` | Check iCloud sync status | Read-only sync check |
| `11` | Song data quality report | Read-only audit of BPM, genres, duplicates, and feature gaps |
| `12` | Inspect source disagreements (>25pt) | Side-by-side comparison across ReccoBeats, preview, local file, and Deezer |
| `13` | Duplicate & metadata hygiene advisor | Read-only exact/variant duplicate clusters and metadata gap report |
| `14` | Flow presets | Built-in (`Morning Walk`, `Late Night`, `Workout`) & custom Flow presets |
| `15` | Browse snapshot history | Read-only backup & manifest diff browser |
| `16` | Smart vibe playlist (LLM) | Gemini API key or zero-key prompt export/import (preview before apply) |
| `17` | Daily health status | Read-only plist, launcher, missed/blocked alerts, AI, and manifest report |

Common direct commands:

```bash
./run.sh audit
./run.sh flowPreview --why
./run.sh flow --preset "Morning Walk"
./run.sh shuffle-preview "My Playlist"
./run.sh rediscover-preview --why
./run.sh fetch-data recommended 50
./run.sh fetch-data deezer 50
./run.sh data-quality
./run.sh data-quality --disagreements
./run.sh hygiene
./run.sh flow-presets list
./run.sh snapshots list
./run.sh smart-playlist export-prompt --theme chill
./run.sh daily-status
./run.sh sync-status
```

## Safety guarantees

- **Regular playlists only** — refuses to operate on the Library itself or smart playlists.
- **Backup before modify** — snapshots every playlist before rewriting and verifies library and playlist counts afterward, rolling back on failure.
- **Daily library manifests** — saved once per day under `~/Documents/SeTeRShuffle/backups/`.
- **Strict read-only separation** — `audit`, `*-preview`, `fetch-data`, `fetch-features`, `fetch-overviews`, `data-quality`, `hygiene`, `snapshots`, and `sync-status` never modify playlists or quarantine cache files.
- **Explicit target probing** — daily runs auto self-probe each target playlist under its own sort order and refuse to apply without a fresh mapping.
- **No silent overwrites** — installer copies replaced files into `previous-versions/<timestamp>/` and keeps logs and Rediscover history intact.

## Requirements

- **macOS** with the **Music** app (`osascript`, `osacompile`, `launchctl`, `afconvert`).
- **Python 3.9+** (standard library only; no `pip install` needed).
- **Optional:** Apple `fm` CLI for local AI mood/energy tagging (`sudo fm license` once).
- **Optional:** `ffmpeg` for audio decoding (falls back automatically to built-in macOS `afconvert`).
- Allow Terminal / script Automation access to Music on first run (**System Settings → Privacy & Security → Automation**).

## Repository layout

| Path | Description |
|---|---|
| `install-or-update.sh` | One-click installer wrapper (delegates to `seter-shuffle-python/` in a clone) |
| `SeTeR-Shuffle-Install.command` | Double-click Finder launcher for `install-or-update.sh` |
| `seter-shuffle-python/run.sh` | Main entry point, interactive menu, safety gates, and daily orchestrator |
| `seter-shuffle-python/seter_shuffle/` | Stdlib-only Python core (`options.py`, `terminal_ui.py`, `state_reports.py`, `flow.py`, `rediscover.py`, `song_features.py`, `features_*.py`, `explain.py`, `hygiene.py`, `presets.py`, `snapshots.py`, `smart_playlists.py`, `cli.py`, ...) |
| `seter-shuffle-python/bridge/` | AppleScript bridge scripts for Music.app (the only code that touches Music) |
| `seter-shuffle-python/tests/` | Automated unit test suite |
| `seter-shuffle-python/README-PYTHON.md` | Full Python technical documentation |
| `seter-shuffle-python/CHANGELOG-EXPERIMENTAL-PYTHON.md` | Detailed changelog |
| `SeTeR-shuffle.applescript`, `setup.sh`, `com.seter.daily.plist` | Legacy v2.6 AppleScript-only build |

## Development & testing

All scripts are verified bash 3.2-safe and run in GitHub Actions CI. Run checks locally with a temporary `HOME` so tests never touch your real state or Music:

```bash
ruff check --target-version py39 --select E4,E7,E9,F,B,FA seter-shuffle-python/seter_shuffle
ruff check --target-version py39 --select E9,F,FA seter-shuffle-python/tests
bash -n seter-shuffle-python/*.sh *.sh
cd seter-shuffle-python
HOME=/tmp/seter-fake-home python3 -m unittest discover -s tests
```

## Logs, state & uninstall

- **Installed Python build:** `~/Documents/SeTeRShufflePython`
- **Previous versions:** `~/Documents/SeTeRShufflePython/previous-versions/`
- **Backups & Rediscover history:** `~/Documents/SeTeRShuffle/`
- **Daily log:** `~/Library/Logs/seter-shuffle-python/daily.log`
- **Schedule:** `~/Library/LaunchAgents/com.seter.python.daily.plist`

To uninstall the Python build (backups, logs, and Rediscover history are preserved):

```bash
bash ~/Documents/SeTeRShufflePython/setup-python.sh --uninstall
```

---

<details>
<summary><strong>Legacy v2.6 AppleScript-only build</strong> (kept in repo root)</summary>

Before the Python core, SeTeR Shuffle shipped as a standalone AppleScript (`SeTeR-shuffle.applescript` + `SeTeR-sandwich-shuffle.applescript` + `com.seter.daily.plist`). It is no longer actively developed and is left untouched by the v4.0 installer unless you explicitly confirm migration.

```bash
# Legacy install (not recommended for new users)
bash setup.sh
```

Legacy commands:
- Preview Rediscover: `/usr/bin/osascript ~/Documents/SeTeRShuffle/SeTeR-shuffle.applescript rediscover-preview`
- Daily run: `/usr/bin/osascript ~/Documents/SeTeRShuffle/SeTeR-shuffle.applescript daily "Playlist Name"`
- Logs & backup: `~/Library/Logs/seter-shuffle.log`, `~/Library/Logs/seter-shuffle-backup.txt`
- Uninstall: `bash setup.sh --uninstall`

</details>

## Disclaimer & license

Provided as-is under the [GPLv3 license](LICENSE). SeTeR Shuffle is designed with layered backups, verification, and rollback safeguards, but because it automates playlist updates, keep a library backup (Time Machine or the daily manifests) and test on a small playlist first.
