"""Single source of truth for SeTeR Shuffle's 25 persisted options.

Centralizes schema metadata, env-var names, validation, atomic file
writes, env-override locking, and JSON serialization for the
terminal UI (`terminal_ui.py`) and `run.sh` (`options-state`,
`options-set`, and `options_page_overrides_json`).

Standard library only. CLI entry point:
    python3 -m seter_shuffle.options state
    python3 -m seter_shuffle.options set <key> <value>
    python3 -m seter_shuffle.options overrides
    python3 -m seter_shuffle.options validate-number <value> <lo> <hi>
    python3 -m seter_shuffle.options validate-blend <value>
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})

# Presentation + authority schema for all 25 settings.
SETTINGS_SCHEMA: tuple[dict[str, Any], ...] = (
    {
        "key": "ai",
        "group": "AI + Flow",
        "label": "AI tagging for Flow",
        "desc": "Let the AI tag songs with energy and mood so Flow can sequence by vibe. Needs sudo fm license once + ai-selftest before Flow uses it.",
        "kind": "toggle",
        "default": False,
        "env_var": "SETER_AI",
    },
    {
        "key": "ai_overviews",
        "group": "AI + Flow",
        "label": "Song overviews for AI",
        "desc": "Send each song's cached vibe notes (.txt) to the tagger so it judges energy from what the song sounds like. Only songs with a fetched overview are affected.",
        "kind": "toggle",
        "default": True,
        "env_var": "SETER_AI_OVERVIEWS",
    },
    {
        "key": "ai_blend",
        "group": "AI + Flow",
        "label": "AI blend",
        "desc": "How much the AI energy counts vs the built-in guess. 0 = ignore the AI, 1 = trust it fully.",
        "kind": "number",
        "default": 0.6,
        "min": 0,
        "max": 1,
        "step": 0.1,
        "env_var": "SETER_AI_BLEND",
    },
    {
        "key": "ai_mood_cost",
        "group": "AI + Flow",
        "label": "AI mood cost",
        "desc": "How hard Flow avoids jumping between unrelated moods. 0 = moods don't steer Flow.",
        "kind": "number",
        "default": 4,
        "min": 0,
        "max": 10,
        "step": 1,
        "env_var": "SETER_AI_MOOD_COST",
    },
    {
        "key": "ai_batch_size",
        "group": "AI + Flow",
        "label": "AI batch size",
        "desc": "How many songs AI tagging sends in one call to `fm`.",
        "kind": "number",
        "default": 20,
        "min": 1,
        "max": 50,
        "step": 1,
        "env_var": "SETER_AI_BATCH_SIZE",
    },
    {
        "key": "flow_size",
        "group": "AI + Flow",
        "label": "Flow size",
        "desc": "How many songs a Flow set holds.",
        "kind": "number",
        "default": 50,
        "min": 10,
        "max": 200,
        "step": 1,
        "env_var": "SETER_FLOW_SIZE",
    },
    {
        "key": "flow_pool",
        "group": "AI + Flow",
        "label": "Flow pool",
        "desc": "How many songs Flow may pick from. 0 = no cap, the whole source.",
        "kind": "number",
        "default": 400,
        "min": 0,
        "max": 1000,
        "step": 1,
        "env_var": "SETER_FLOW_POOL_MAX",
    },
    {
        "key": "flow_shape",
        "group": "AI + Flow",
        "label": "Flow shape",
        "desc": "The energy curve of a Flow set: arc rises then falls, rise climbs, fall winds down, wave has two peaks.",
        "kind": "enum",
        "default": "arc",
        "choices": ["arc", "rise", "fall", "wave"],
        "env_var": "SETER_FLOW_SHAPE",
    },
    {
        "key": "flow_skip_recent",
        "group": "AI + Flow",
        "label": "Flow skip recent",
        "desc": "Leave out songs played in the last N days, so Flow doesn't replay what you just heard. 0 = off.",
        "kind": "number",
        "default": 0,
        "min": 0,
        "max": 90,
        "step": 1,
        "env_var": "SETER_FLOW_SKIP_RECENT_DAYS",
    },
    {
        "key": "flow_source",
        "group": "AI + Flow",
        "label": "Flow source",
        "desc": "Where Flow picks songs from: the whole library or one playlist.",
        "kind": "playlist",
        "default": "library",
        "env_var": "SETER_FLOW_SOURCE",
    },
    {
        "key": "flow_target",
        "group": "AI + Flow",
        "label": "Flow target",
        "desc": "The playlist Flow writes its set into.",
        "kind": "playlist",
        "default": "SeTeR Flow",
        "env_var": "SETER_FLOW_TARGET",
    },
    {
        "key": "artist_spacing",
        "group": "Shuffle",
        "label": "Artist spacing",
        "desc": "How many songs apart the same artist must stay. 1 = just not back-to-back.",
        "kind": "number",
        "default": 2,
        "min": 1,
        "max": 5,
        "step": 1,
        "env_var": "SETER_ARTIST_SPACING",
    },
    {
        "key": "shuffle_size",
        "group": "Shuffle",
        "label": "Shuffle size",
        "desc": "Default song cap when shuffling the whole library. 0 = all songs.",
        "kind": "number",
        "default": 0,
        "min": 0,
        "max": 10000,
        "step": 50,
        "env_var": "SETER_SHUFFLE_SIZE",
    },
    {
        "key": "split_collabs",
        "group": "Shuffle",
        "label": "Split collabs",
        "desc": "Count 'A & B' as artist A for spacing and caps, so collabs don't dodge the spacing rule.",
        "kind": "toggle",
        "default": False,
        "env_var": "SETER_SPLIT_COLLABS",
    },
    {
        "key": "featuring",
        "group": "Shuffle",
        "label": "Feat. counts as same artist",
        "desc": "Treat 'Song (feat. B)' as artist A, so features don't dodge spacing either.",
        "kind": "toggle",
        "default": True,
        "env_var": "SETER_FEATURING_SAME_ARTIST",
    },
    {
        "key": "rediscover_size",
        "group": "Rediscover",
        "label": "Rediscover size",
        "desc": "How many forgotten songs a Rediscover set holds.",
        "kind": "number",
        "default": 30,
        "min": 5,
        "max": 500,
        "step": 1,
        "env_var": "SETER_REDISCOVER_SIZE",
    },
    {
        "key": "rediscover_max",
        "group": "Rediscover",
        "label": "Rediscover max",
        "desc": "Upper cap on how many songs Rediscover can pick (for very large libraries).",
        "kind": "number",
        "default": 500,
        "min": 5,
        "max": 1000,
        "step": 10,
        "env_var": "SETER_REDISCOVER_MAX",
    },
    {
        "key": "rediscover_max_per_artist",
        "group": "Rediscover",
        "label": "Max per artist",
        "desc": "Most songs by one artist in a Rediscover set. 0 = no limit.",
        "kind": "number",
        "default": 3,
        "min": 0,
        "max": 10,
        "step": 1,
        "env_var": "SETER_REDISCOVER_MAX_PER_ARTIST",
    },
    {
        "key": "rediscover_cooldown",
        "group": "Rediscover",
        "label": "Rediscover cooldown",
        "desc": "Days before a Rediscovered song can be picked again. 0 = off.",
        "kind": "number",
        "default": 14,
        "min": 0,
        "max": 90,
        "step": 1,
        "env_var": "SETER_REDISCOVER_COOLDOWN_DAYS",
    },
    {
        "key": "rediscover_stale",
        "group": "Rediscover",
        "label": "Stale after",
        "desc": "How long unplayed before a song counts as forgotten.",
        "kind": "number",
        "default": 60,
        "min": 7,
        "max": 365,
        "step": 1,
        "env_var": "SETER_REDISCOVER_STALE_DAYS",
    },
    {
        "key": "dedupe_match",
        "group": "Dedupe + probes",
        "label": "Dedupe match",
        "desc": "What counts as a duplicate: same artist + title (song), or same track ID only (id).",
        "kind": "enum",
        "default": "song",
        "choices": ["song", "id"],
        "env_var": "SETER_DEDUPE_MATCH",
    },
    {
        "key": "probe_max_age",
        "group": "Dedupe + probes",
        "label": "Probe max age",
        "desc": "Hours a recorded mapping stays fresh before the daily run re-probes. 0 = probe every day.",
        "kind": "number",
        "default": 0,
        "min": 0,
        "max": 40,
        "step": 1,
        "env_var": "SETER_PROBE_MAX_AGE_HOURS",
    },
    {
        "key": "sync_bar",
        "group": "Daily + sync",
        "label": "Post-daily sync bar",
        "desc": "Watch the iCloud upload queue after a daily run finishes.",
        "kind": "toggle",
        "default": True,
        "env_var": "SETER_NO_SYNC_BAR",
    },
    {
        "key": "daily_selfheal",
        "group": "Daily + sync",
        "label": "Daily job self-heal",
        "desc": "Reload the daily launchd job automatically on interactive runs if it is unloaded.",
        "kind": "toggle",
        "default": True,
        "env_var": "SETER_NO_DAILY_SELFHEAL",
    },
    {
        "key": "sync_timeout",
        "group": "Daily + sync",
        "label": "Sync bar timeout",
        "desc": "Maximum seconds the post-daily sync bar waits before stopping.",
        "kind": "number",
        "default": 900,
        "min": 60,
        "max": 7200,
        "step": 60,
        "env_var": "SETER_SYNC_TIMEOUT_SECONDS",
    },
)

SCHEMA_BY_KEY: dict[str, dict[str, Any]] = {
    entry["key"]: entry for entry in SETTINGS_SCHEMA
}

# Exact order matches options_page_overrides_json and options_page.py.
OPTION_ENV_VARS: tuple[str, ...] = (
    "SETER_AI",
    "SETER_AI_BLEND",
    "SETER_AI_MOOD_COST",
    "SETER_AI_BATCH_SIZE",
    "SETER_AI_OVERVIEWS",
    "SETER_FLOW_SIZE",
    "SETER_FLOW_POOL_MAX",
    "SETER_FLOW_SHAPE",
    "SETER_FLOW_SKIP_RECENT_DAYS",
    "SETER_FLOW_SOURCE",
    "SETER_FLOW_TARGET",
    "SETER_ARTIST_SPACING",
    "SETER_SHUFFLE_SIZE",
    "SETER_REDISCOVER_SIZE",
    "SETER_REDISCOVER_MAX",
    "SETER_REDISCOVER_MAX_PER_ARTIST",
    "SETER_REDISCOVER_COOLDOWN_DAYS",
    "SETER_REDISCOVER_STALE_DAYS",
    "SETER_FEATURING_SAME_ARTIST",
    "SETER_SPLIT_COLLABS",
    "SETER_DEDUPE_MATCH",
    "SETER_PROBE_MAX_AGE_HOURS",
    "SETER_NO_SYNC_BAR",
    "SETER_NO_DAILY_SELFHEAL",
    "SETER_SYNC_TIMEOUT_SECONDS",
)

# Storage & message metadata keyed by setting key.
_META: dict[str, dict[str, Any]] = {
    "ai": {
        "file": "ai-enabled",
        "storage": "presence_on",
        "marker": None,
        "name": "AI tagging",
        "on_msg": "AI tagging is now ON.",
        "off_msg": "AI tagging is now OFF.",
    },
    "ai_overviews": {
        "file": "ai-overviews-off",
        "storage": "presence_off",
        "marker": "OPTIONS_AI_OVERVIEWS_ENV_SET",
        "name": "Song overviews",
        "on_msg": "Song overviews for AI tagging are now ON.",
        "off_msg": "Song overviews for AI tagging are now OFF.",
    },
    "ai_blend": {
        "file": "ai-blend",
        "storage": "blend",
        "marker": "OPTIONS_AI_BLEND_ENV_SET",
        "name": "AI blend",
        "unit": "",
    },
    "ai_mood_cost": {
        "file": "ai-mood-cost",
        "storage": "int",
        "marker": "OPTIONS_AI_MOOD_COST_ENV_SET",
        "name": "AI mood cost",
        "unit": "",
    },
    "ai_batch_size": {
        "file": "ai-batch-size",
        "storage": "int",
        "marker": "OPTIONS_AI_BATCH_SIZE_ENV_SET",
        "name": "AI batch size",
        "unit": "songs",
    },
    "flow_size": {
        "file": "flow-size",
        "storage": "int",
        "marker": "OPTIONS_FLOW_SIZE_ENV_SET",
        "name": "Flow size",
        "unit": "songs",
    },
    "flow_pool": {
        "file": "flow-pool-max",
        "storage": "int",
        "marker": "OPTIONS_FLOW_POOL_MAX_ENV_SET",
        "name": "Flow pool",
        "unit": "songs",
    },
    "flow_shape": {
        "file": "flow-shape",
        "storage": "enum",
        "marker": "OPTIONS_FLOW_SHAPE_ENV_SET",
        "name": "Flow shape",
        "err": "Flow shape must be one of arc, rise, fall, wave.",
    },
    "flow_skip_recent": {
        "file": "flow-skip-recent-days",
        "storage": "int",
        "marker": "OPTIONS_FLOW_SKIP_RECENT_DAYS_ENV_SET",
        "name": "Flow skip recent",
        "unit": "days",
    },
    "flow_source": {
        "file": "flow-source-playlist",
        "storage": "playlist",
        "marker": "OPTIONS_FLOW_SOURCE_ENV_SET",
        "name": "Flow source",
    },
    "flow_target": {
        "file": "flow-target-playlist",
        "storage": "playlist",
        "marker": "OPTIONS_FLOW_TARGET_ENV_SET",
        "name": "Flow target",
    },
    "artist_spacing": {
        "file": "artist-spacing",
        "storage": "int",
        "marker": "OPTIONS_ARTIST_SPACING_ENV_SET",
        "name": "Artist spacing",
        "unit": "",
    },
    "shuffle_size": {
        "file": "shuffle-size",
        "storage": "int",
        "marker": "OPTIONS_SHUFFLE_SIZE_ENV_SET",
        "name": "Shuffle size",
        "unit": "songs",
    },
    "split_collabs": {
        "file": "split-collabs-enabled",
        "storage": "presence_on",
        "marker": "OPTIONS_SPLIT_ENV_SET",
        "name": "Split collabs",
        "on_msg": "Split collabs is now ON.",
        "off_msg": "Split collabs is now OFF.",
    },
    "featuring": {
        "file": "featuring-same-artist",
        "storage": "flag_default_on",
        "marker": "OPTIONS_FEATURING_ENV_SET",
        "name": '"Feat." counts as same artist',
        "on_msg": '"Feat." counts as same artist is now ON.',
        "off_msg": '"Feat." counts as same artist is now OFF.',
    },
    "rediscover_size": {
        "file": "rediscover-size",
        "storage": "int",
        "marker": "OPTIONS_REDISCOVER_SIZE_ENV_SET",
        "name": "Rediscover size",
        "unit": "songs",
    },
    "rediscover_max": {
        "file": "rediscover-max",
        "storage": "int",
        "marker": "OPTIONS_REDISCOVER_MAX_ENV_SET",
        "name": "Rediscover max",
        "unit": "songs",
    },
    "rediscover_max_per_artist": {
        "file": "rediscover-max-per-artist",
        "storage": "int",
        "marker": "OPTIONS_REDISCOVER_MAX_PER_ARTIST_ENV_SET",
        "name": "Max per artist",
        "unit": "",
    },
    "rediscover_cooldown": {
        "file": "rediscover-cooldown-days",
        "storage": "int",
        "marker": "OPTIONS_REDISCOVER_COOLDOWN_DAYS_ENV_SET",
        "name": "Rediscover cooldown",
        "unit": "days",
    },
    "rediscover_stale": {
        "file": "rediscover-stale-days",
        "storage": "int",
        "marker": "OPTIONS_REDISCOVER_STALE_DAYS_ENV_SET",
        "name": "Stale after",
        "unit": "days",
    },
    "dedupe_match": {
        "file": "dedupe-match",
        "storage": "enum",
        "marker": "OPTIONS_DEDUPE_ENV_SET",
        "name": "Dedupe match",
        "err": "Dedupe match must be song or id.",
    },
    "probe_max_age": {
        "file": "probe-max-age-hours",
        "storage": "int",
        "marker": None,
        "name": "Probe max age",
        "unit": "hours",
    },
    "sync_bar": {
        "file": "sync-bar-off",
        "storage": "presence_off_inverted_env",
        "marker": "OPTIONS_NO_SYNC_BAR_ENV_SET",
        "name": "Post-daily sync bar",
        "on_msg": "Post-daily sync bar is now ON.",
        "off_msg": "Post-daily sync bar is now OFF.",
    },
    "daily_selfheal": {
        "file": "daily-selfheal-off",
        "storage": "presence_off_inverted_env",
        "marker": "OPTIONS_NO_DAILY_SELFHEAL_ENV_SET",
        "name": "Daily job self-heal",
        "on_msg": "Daily job self-heal is now ON.",
        "off_msg": "Daily job self-heal is now OFF.",
    },
    "sync_timeout": {
        "file": "sync-timeout-seconds",
        "storage": "int",
        "marker": "OPTIONS_SYNC_TIMEOUT_ENV_SET",
        "name": "Sync bar timeout",
        "unit": "seconds",
    },
}

_MARKER_BY_ENV: dict[str, str | None] = {
    SCHEMA_BY_KEY[k]["env_var"]: _META[k]["marker"] for k in _META
}


def options_dir(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    raw = source.get("SETER_AI_DIR")
    if raw:
        return Path(raw)
    home = source.get("HOME") or str(Path.home())
    return Path(home) / "Documents" / "SeTeRShuffle"


def _read_first_line(path: Path, strip_all: bool = True) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            line = handle.readline()
    except OSError:
        return ""
    if strip_all:
        return "".join(ch for ch in line if ch not in " \t\r\n")
    return line.rstrip("\r\n").rstrip(" \t")


def write_option_file(directory: Path, filename: str, value: str) -> None:
    """Atomically write a single-line option file."""
    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{filename}.", dir=str(directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{value}\n")
        os.replace(tmp, directory / filename)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def validate_number(value: str, lo: int, hi: int) -> tuple[int, str]:
    """Validate an integer option: (0, cleaned), (1, '') out-of-range, (2, '') NaN."""
    if not value or not value.isascii() or not value.isdigit():
        return 2, ""
    cleaned = value.lstrip("0") or "0"
    if len(cleaned) >= 6:
        return 1, ""
    num = int(cleaned)
    if num < lo or num > hi:
        return 1, ""
    return 0, cleaned


def validate_blend(value: str) -> tuple[int, str]:
    """Validate AI blend (0..1): (0, cleaned), (1, '') out-of-range, (2, '') NaN."""
    if not value or value.endswith(".") or value.count(".") > 1:
        return 2, ""
    if any(ch not in "0123456789." for ch in value):
        return 2, ""
    if "." in value:
        int_part, frac_part = value.split(".", 1)
    else:
        int_part, frac_part = value, ""
    if not int_part or not int_part.isascii() or not int_part.isdigit():
        return 2, ""
    if frac_part and (not frac_part.isascii() or not frac_part.isdigit()):
        return 2, ""
    int_clean = int_part.lstrip("0") or "0"
    if len(int_clean) > 1 or int(int_clean) > 1:
        return 1, ""
    if int(int_clean) == 1:
        if frac_part and any(ch != "0" for ch in frac_part):
            return 1, ""
        return 0, "1"
    return (0, f"0.{frac_part}") if frac_part else (0, "0")


def _read_int_file(directory: Path, filename: str, default: int, lo: int, hi: int) -> int:
    raw = _read_first_line(directory / filename)
    if not raw or not raw.isascii() or not raw.isdigit():
        return default
    cleaned = raw.lstrip("0") or "0"
    if len(cleaned) >= 6:
        return hi
    num = int(cleaned)
    if num > hi:
        return hi
    if num < lo:
        return lo
    return num


def _read_blend_file(directory: Path, filename: str, default: float = 0.6) -> float:
    raw = _read_first_line(directory / filename)
    rc, cleaned = validate_blend(raw)
    if rc == 0:
        return float(cleaned) if "." in cleaned else int(cleaned)
    if rc == 1:
        return 1
    return default


def is_env_locked(key: str, env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    spec = SCHEMA_BY_KEY[key]
    meta = _META[key]
    env_var = spec["env_var"]
    marker = meta["marker"]
    if key == "ai":
        return source.get(env_var, "").lower() in (_TRUTHY | _FALSY)
    if key == "probe_max_age":
        return bool(source.get(env_var, ""))
    return bool(marker and source.get(marker, ""))


def get_option_value(
    key: str,
    directory: Path,
    env: Mapping[str, str] | None = None,
) -> Any:
    source = os.environ if env is None else env
    spec = SCHEMA_BY_KEY[key]
    meta = _META[key]
    storage = meta["storage"]
    env_var = spec["env_var"]
    locked = is_env_locked(key, source)

    if key == "ai":
        flag = source.get(env_var, "").lower()
        if flag in _TRUTHY:
            return True
        if flag in _FALSY:
            return False
        return (directory / meta["file"]).is_file()

    if key == "ai_overviews":
        flag = source.get(env_var, "").lower()
        if flag in _TRUTHY:
            return True
        if flag in _FALSY:
            return False
        return not (directory / meta["file"]).is_file()

    if storage == "presence_off_inverted_env":
        if locked:
            flag = source.get(env_var, "").lower()
            return flag not in _TRUTHY
        return not (directory / meta["file"]).is_file()

    if storage == "presence_on":
        if locked:
            return source.get(env_var, "").lower() in _TRUTHY
        return (directory / meta["file"]).is_file()

    if storage == "flag_default_on":
        if locked:
            return source.get(env_var, "").lower() in _TRUTHY
        path = directory / meta["file"]
        if path.is_file():
            return _read_first_line(path).lower() not in _FALSY
        return True

    if storage == "blend":
        return _read_blend_file(directory, meta["file"], spec["default"])

    if storage == "int":
        return _read_int_file(
            directory, meta["file"], spec["default"], spec["min"], spec["max"]
        )

    if storage == "enum":
        if key == "dedupe_match":
            env_val = source.get(env_var, "")
            if env_val:
                return env_val
        elif key == "flow_shape":
            env_val = source.get(env_var, "").strip().lower()
            if env_val:
                if env_val in spec["choices"]:
                    return env_val
                return spec["default"]
        raw = _read_first_line(directory / meta["file"]).lower()
        if raw in spec["choices"]:
            return raw
        return spec["default"]

    if storage == "playlist":
        env_val = source.get(env_var, "")
        if env_val:
            val = env_val
        else:
            path = directory / meta["file"]
            if not path.is_file():
                return spec["default"]
            val = _read_first_line(path, strip_all=False)
        compact = val.lower().replace(" ", "").replace("\t", "").replace("\r", "")
        if not compact:
            return spec["default"]
        if key == "flow_source" and compact == "library":
            return "library"
        return val

    raise ValueError(f"unknown storage kind: {storage}")


def state_dict(
    directory: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    source = os.environ if env is None else env
    base = options_dir(source) if directory is None else directory
    entries: list[dict[str, Any]] = []
    for spec in SETTINGS_SCHEMA:
        key = spec["key"]
        env_var = spec["env_var"]
        locked = is_env_locked(key, source)
        entry: dict[str, Any] = {
            "key": key,
            "value": get_option_value(key, base, source),
            "env_locked": locked,
            "env_var": env_var,
        }
        if locked:
            entry["env_value"] = source.get(env_var, "")
        entries.append(entry)
    return {"settings": entries}


def overrides_dict(env: Mapping[str, str] | None = None) -> dict[str, str]:
    source = os.environ if env is None else env
    out: dict[str, str] = {}
    for env_var in OPTION_ENV_VARS:
        marker = _MARKER_BY_ENV[env_var]
        if env_var == "SETER_AI":
            locked = source.get(env_var, "").lower() in (_TRUTHY | _FALSY)
        elif env_var == "SETER_PROBE_MAX_AGE_HOURS":
            locked = bool(source.get(env_var, ""))
        else:
            locked = bool(marker and source.get(marker, ""))
        if locked:
            out[env_var] = source.get(env_var, "")
    return out


def set_option(
    key: str,
    value: str,
    directory: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Validate and save one option. Returns (exit_code, 'OK ...' | 'ERROR ...')."""
    source = os.environ if env is None else env
    base = options_dir(source) if directory is None else directory
    spec = SCHEMA_BY_KEY.get(key)
    meta = _META.get(key)
    if spec is None or meta is None:
        return 1, f"ERROR unknown setting: {key}."

    name = meta["name"]
    env_var = spec["env_var"]
    if is_env_locked(key, source):
        return (
            1,
            f"ERROR {name} is set by {env_var}={source.get(env_var, '')} "
            "in the environment; unset it to use the menu setting.",
        )

    storage = meta["storage"]
    filename = meta["file"]

    try:
        if storage in (
            "presence_on",
            "presence_off",
            "presence_off_inverted_env",
            "flag_default_on",
        ):
            lowered = value.lower()
            if lowered in _TRUTHY:
                turn_on = True
            elif lowered in _FALSY:
                turn_on = False
            else:
                return 1, f"ERROR {name} must be on or off."
            if storage == "presence_on":
                if turn_on:
                    base.mkdir(parents=True, exist_ok=True)
                    (base / filename).touch()
                else:
                    try:
                        (base / filename).unlink()
                    except FileNotFoundError:
                        pass
            elif storage in ("presence_off", "presence_off_inverted_env"):
                base.mkdir(parents=True, exist_ok=True)
                if turn_on:
                    try:
                        (base / filename).unlink()
                    except FileNotFoundError:
                        pass
                else:
                    (base / filename).touch()
            else:
                write_option_file(base, filename, "1" if turn_on else "0")
            return 0, f"OK {meta['on_msg'] if turn_on else meta['off_msg']}"

        if storage == "blend":
            rc, cleaned = validate_blend(value)
            if rc == 2:
                return 1, f"ERROR not a number 0.0-1.0; {name} unchanged."
            if rc == 1:
                return 1, f"ERROR {name} must be 0.0-1.0; {name} unchanged."
            write_option_file(base, filename, cleaned)
            return 0, f"OK {name} is now {cleaned}."

        if storage == "int":
            lo, hi = spec["min"], spec["max"]
            rc, cleaned = validate_number(value, lo, hi)
            if rc == 2:
                return 1, f"ERROR not a number {lo}-{hi}; {name} unchanged."
            if rc == 1:
                return 1, f"ERROR {name} must be {lo}-{hi}; {name} unchanged."
            write_option_file(base, filename, cleaned)
            unit = meta["unit"]
            suffix = f" {unit}" if unit else ""
            return 0, f"OK {name} is now {cleaned}{suffix}."

        if storage == "enum":
            lowered = value.lower().replace(" ", "").replace("\t", "").replace("\r", "")
            if lowered not in spec["choices"]:
                return 1, f"ERROR {meta['err']}"
            write_option_file(base, filename, lowered)
            return 0, f"OK {name} is now {lowered}."

        if storage == "playlist":
            trimmed = value.rstrip(" \t\r\n")
            compact = trimmed.lower().replace(" ", "").replace("\t", "").replace("\r", "")
            if not compact:
                return 1, f"ERROR {name} needs a playlist name."
            if key == "flow_source" and compact == "library":
                write_option_file(base, filename, "library")
                return 0, "OK Flow source is now the whole library."
            write_option_file(base, filename, trimmed)
            return 0, f'OK {name} is now "{trimmed}".'
    except OSError:
        return 1, f"ERROR could not save {name}; unchanged."

    return 1, f"ERROR unknown setting: {key}."


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("usage: seter_shuffle.options {state|set <key> <value>|overrides}", file=sys.stderr)
        return 2
    cmd = args[0]
    if cmd == "state":
        print(json.dumps(state_dict(), separators=(",", ":")))
        return 0
    if cmd == "overrides":
        print(json.dumps(overrides_dict(), separators=(",", ":")), end="")
        return 0
    if cmd == "set":
        key = args[1] if len(args) > 1 else ""
        value = args[2] if len(args) > 2 else ""
        rc, message = set_option(key, value)
        print(message)
        return rc
    if cmd == "validate-number" and len(args) == 4:
        rc, cleaned = validate_number(args[1], int(args[2]), int(args[3]))
        if rc == 0:
            print(cleaned, end="")
        return rc
    if cmd == "validate-blend" and len(args) == 2:
        rc, cleaned = validate_blend(args[1])
        if rc == 0:
            print(cleaned, end="")
        return rc
    print(f"usage: unknown options subcommand: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
