"""Custom Flow preset profiles stored in <ai_dir>/flow-presets.json.

Supports built-in presets ("Morning Walk", "Late Night", "Workout") and
user-saved custom presets restricted strictly to Flow-tuning keys:
  flow_shape, flow_size, flow_pool, ai_mood_cost, ai_blend,
  flow_skip_recent, artist_spacing

Non-destructive baseline guarantee:
- Saving current settings as a preset reads option files and never alters them.
- Activating a preset snapshots the pre-preset baseline once (if no preset
  is currently active) and applies preset values via `options.set_option(...)`
  (respecting environment variable locks).
- `restore_baseline()` restores the saved baseline via `options.set_option(...)`
  and clears `active`.
- `resolve_preset_overrides(name, ai_dir)` resolves a preset purely in memory
  for `--preset <name>` runs without touching any disk option file.

CLI:
    python3 -m seter_shuffle.presets list
    python3 -m seter_shuffle.presets show <name>
    python3 -m seter_shuffle.presets save <name>
    python3 -m seter_shuffle.presets activate <name>
    python3 -m seter_shuffle.presets baseline
    python3 -m seter_shuffle.presets delete <name>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from .options import (
    SCHEMA_BY_KEY,
    get_option_value,
    options_dir,
    set_option,
    validate_blend,
    validate_number,
)
from .settings import Settings

PRESETS_FORMAT = 1
PRESETS_FILENAME = "flow-presets.json"

PRESET_KEYS: tuple[str, ...] = (
    "flow_shape",
    "flow_size",
    "flow_pool",
    "ai_mood_cost",
    "ai_blend",
    "flow_skip_recent",
    "artist_spacing",
)
ALLOWED_PRESET_KEYS: frozenset[str] = frozenset(PRESET_KEYS)

# Option key -> Settings dataclass attribute name.
_OPTION_TO_SETTINGS_KEY: Mapping[str, str] = {
    "flow_shape": "flow_shape",
    "flow_size": "flow_size",
    "flow_pool": "flow_pool_max",
    "ai_mood_cost": "ai_mood_cost",
    "ai_blend": "ai_blend",
    "flow_skip_recent": "flow_skip_recent_days",
    "artist_spacing": "artist_spacing",
}

BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "Morning Walk": {
        "flow_shape": "rise",
        "flow_size": 35,
        "ai_mood_cost": 4,
        "flow_skip_recent": 7,
        "artist_spacing": 2,
    },
    "Late Night": {
        "flow_shape": "fall",
        "flow_size": 40,
        "ai_mood_cost": 6,
        "flow_skip_recent": 14,
        "artist_spacing": 2,
    },
    "Workout": {
        "flow_shape": "wave",
        "flow_size": 50,
        "ai_mood_cost": 3,
        "flow_skip_recent": 3,
        "artist_spacing": 3,
    },
}


def presets_path(
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    base = options_dir(env) if ai_dir is None else Path(ai_dir)
    return base / PRESETS_FILENAME


def _resolve_dir(
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    return options_dir(env) if ai_dir is None else Path(ai_dir)


def _validate_preset_value(key: str, value: Any) -> Any:
    if key not in ALLOWED_PRESET_KEYS:
        raise ValueError(
            f"preset key {key!r} is not allowed; allowed keys: "
            + ", ".join(PRESET_KEYS)
        )
    spec = SCHEMA_BY_KEY[key]
    kind = spec["kind"]
    if kind == "enum":
        cleaned = str(value).strip().lower()
        if cleaned not in spec["choices"]:
            raise ValueError(
                f"invalid {key}: {value!r} (expected one of {spec['choices']})"
            )
        return cleaned
    if key == "ai_blend":
        if isinstance(value, bool):
            raise ValueError(f"invalid ai_blend: {value!r}")
        rc, cleaned_str = validate_blend(str(value).strip())
        if rc != 0:
            raise ValueError(f"invalid ai_blend: {value!r} (expected 0..1)")
        return float(cleaned_str) if "." in cleaned_str else int(cleaned_str)
    if kind == "number":
        if isinstance(value, bool):
            raise ValueError(f"invalid {key}: {value!r}")
        rc, cleaned_str = validate_number(
            str(value).strip(), spec["min"], spec["max"]
        )
        if rc != 0:
            raise ValueError(
                f"invalid {key}: {value!r} (expected {spec['min']}..{spec['max']})"
            )
        return int(cleaned_str)
    raise ValueError(f"unsupported preset key kind: {kind}")


def validate_preset_mapping(values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize a preset dict, rejecting disallowed keys."""
    if not isinstance(values, Mapping) or not values:
        raise ValueError("preset must be a non-empty mapping")
    cleaned: dict[str, Any] = {}
    for key, val in values.items():
        if key not in ALLOWED_PRESET_KEYS:
            raise ValueError(
                f"disallowed preset key {key!r} (only Flow-tuning keys are allowed)"
            )
        cleaned[key] = _validate_preset_value(key, val)
    return cleaned


def load_presets_store(
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Load flow-presets.json read-only; returns normalized empty store if absent."""
    path = presets_path(ai_dir, env)
    empty: dict[str, Any] = {
        "format": PRESETS_FORMAT,
        "active": None,
        "baseline": None,
        "presets": {},
    }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        return empty
    if not isinstance(raw, dict) or raw.get("format") != PRESETS_FORMAT:
        return empty

    raw_presets = raw.get("presets")
    clean_presets: dict[str, dict[str, Any]] = {}
    if isinstance(raw_presets, dict):
        for name, vals in raw_presets.items():
            if not isinstance(name, str) or not name.strip():
                continue
            try:
                clean_presets[name.strip()] = validate_preset_mapping(vals)
            except ValueError:
                continue

    baseline = None
    raw_baseline = raw.get("baseline")
    if isinstance(raw_baseline, dict):
        try:
            baseline = validate_preset_mapping(raw_baseline)
        except ValueError:
            baseline = None

    active = raw.get("active")
    if not isinstance(active, str) or not active.strip():
        active = None
    else:
        active = active.strip()

    return {
        "format": PRESETS_FORMAT,
        "active": active,
        "baseline": baseline,
        "presets": clean_presets,
    }


def save_presets_store(
    store: Mapping[str, Any],
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Atomically write flow-presets.json using mktemp + os.replace."""
    path = presets_path(ai_dir, env)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": PRESETS_FORMAT,
        "active": store.get("active"),
        "baseline": store.get("baseline"),
        "presets": store.get("presets") or {},
    }
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def _lookup_preset(
    name: str, store: Mapping[str, Any]
) -> tuple[str, dict[str, Any], bool]:
    """Return (canonical_name, values, is_builtin) or raise ValueError."""
    needle = (name or "").strip().casefold()
    if not needle:
        raise ValueError("preset name cannot be empty")
    for bname, bvals in BUILTIN_PRESETS.items():
        if bname.casefold() == needle:
            return bname, dict(bvals), True
    for cname, cvals in (store.get("presets") or {}).items():
        if cname.casefold() == needle:
            return cname, dict(cvals), False
    raise ValueError(f"unknown preset: {name!r}")


def list_presets(
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return structured summary of built-in and custom presets."""
    store = load_presets_store(ai_dir, env)
    entries: list[dict[str, Any]] = []
    active = store.get("active")
    for name, vals in BUILTIN_PRESETS.items():
        entries.append({
            "name": name,
            "builtin": True,
            "active": active is not None and active.casefold() == name.casefold(),
            "settings": dict(vals),
        })
    for name, vals in sorted(
        (store.get("presets") or {}).items(), key=lambda kv: kv[0].casefold()
    ):
        entries.append({
            "name": name,
            "builtin": False,
            "active": active is not None and active.casefold() == name.casefold(),
            "settings": dict(vals),
        })
    return {
        "active": active,
        "has_baseline": store.get("baseline") is not None,
        "baseline": store.get("baseline"),
        "presets": entries,
    }


def show_preset(
    name: str,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    store = load_presets_store(ai_dir, env)
    canonical, vals, is_builtin = _lookup_preset(name, store)
    active = store.get("active")
    return {
        "name": canonical,
        "builtin": is_builtin,
        "active": active is not None and active.casefold() == canonical.casefold(),
        "settings": vals,
    }


def save_preset(
    name: str,
    values: Mapping[str, Any] | None = None,
    *,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Save current Flow options (or explicit values) as a custom preset.

    Reading current options never alters any disk option files.
    """
    clean_name = (name or "").strip()
    if not clean_name:
        return 1, "ERROR preset name cannot be empty."
    for bname in BUILTIN_PRESETS:
        if bname.casefold() == clean_name.casefold():
            return 1, f"ERROR cannot overwrite built-in preset {bname!r}."

    base = _resolve_dir(ai_dir, env)
    source_env = os.environ if env is None else env
    if values is None:
        captured = {
            key: get_option_value(key, base, source_env)
            for key in PRESET_KEYS
        }
    else:
        try:
            captured = validate_preset_mapping(values)
        except ValueError as exc:
            return 1, f"ERROR {exc}."

    store = load_presets_store(base, source_env)
    store.setdefault("presets", {})[clean_name] = captured
    save_presets_store(store, base, source_env)
    return 0, f"OK saved preset {clean_name!r} ({len(captured)} Flow settings)."


def activate_preset(
    name: str,
    *,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Activate a preset via options.set_option(), saving baseline once."""
    base = _resolve_dir(ai_dir, env)
    source_env = os.environ if env is None else env
    store = load_presets_store(base, source_env)
    try:
        canonical, vals, _is_builtin = _lookup_preset(name, store)
    except ValueError as exc:
        return 1, f"ERROR {exc}."

    # Snapshot disk baseline only when transitioning from no active preset.
    if store.get("active") is None or store.get("baseline") is None:
        store["baseline"] = {
            key: get_option_value(key, base, {})
            for key in PRESET_KEYS
        }

    locked_warnings: list[str] = []
    applied: list[str] = []
    for key, val in vals.items():
        rc, msg = set_option(key, str(val), base, source_env)
        if rc == 0:
            applied.append(f"{key}={val}")
        else:
            locked_warnings.append(msg)

    if not applied and locked_warnings:
        return 1, locked_warnings[0]

    store["active"] = canonical
    save_presets_store(store, base, source_env)

    summary = f"OK activated preset {canonical!r} ({', '.join(applied)})."
    if locked_warnings:
        summary += " Skipped env-locked: " + " | ".join(locked_warnings)
    return 0, summary


def restore_baseline(
    *,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Restore the pre-preset baseline via options.set_option() and clear active."""
    base = _resolve_dir(ai_dir, env)
    source_env = os.environ if env is None else env
    store = load_presets_store(base, source_env)
    baseline = store.get("baseline")
    if not isinstance(baseline, dict) or not baseline:
        if store.get("active") is not None:
            store["active"] = None
            save_presets_store(store, base, source_env)
        return 1, "ERROR no saved baseline to restore."

    warnings: list[str] = []
    restored: list[str] = []
    for key, val in baseline.items():
        if key not in ALLOWED_PRESET_KEYS:
            continue
        rc, msg = set_option(key, str(val), base, source_env)
        if rc == 0:
            restored.append(f"{key}={val}")
        else:
            warnings.append(msg)

    prev_active = store.get("active")
    store["active"] = None
    store["baseline"] = None
    save_presets_store(store, base, source_env)

    label = f" from {prev_active!r}" if prev_active else ""
    msg = f"OK restored baseline{label} ({len(restored)} settings)."
    if warnings:
        msg += " Skipped env-locked: " + " | ".join(warnings)
    return 0, msg


def delete_preset(
    name: str,
    *,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Delete a custom preset (built-in presets are protected)."""
    base = _resolve_dir(ai_dir, env)
    source_env = os.environ if env is None else env
    store = load_presets_store(base, source_env)
    try:
        canonical, _vals, is_builtin = _lookup_preset(name, store)
    except ValueError as exc:
        return 1, f"ERROR {exc}."
    if is_builtin:
        return 1, f"ERROR cannot delete built-in preset {canonical!r}."

    presets_map = store.get("presets") or {}
    presets_map.pop(canonical, None)
    if store.get("active") and store["active"].casefold() == canonical.casefold():
        store["active"] = None
    save_presets_store(store, base, source_env)
    return 0, f"OK deleted preset {canonical!r}."


def resolve_preset_overrides(
    name: str,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve a preset into Settings-field overrides without touching disk."""
    store = load_presets_store(ai_dir, env)
    _canonical, vals, _is_builtin = _lookup_preset(name, store)
    return {
        _OPTION_TO_SETTINGS_KEY[k]: v
        for k, v in vals.items()
        if k in _OPTION_TO_SETTINGS_KEY
    }


def apply_preset_to_settings(
    settings: Settings,
    name: str,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    """Return a new Settings instance with preset overrides applied in memory."""
    overrides = resolve_preset_overrides(name, ai_dir=ai_dir, env=env)
    return Settings(**{**settings.__dict__, **overrides})


def format_presets_list(summary: Mapping[str, Any]) -> list[str]:
    active = summary.get("active")
    lines = [
        f"Flow presets (active: {active or 'none'}, "
        f"baseline saved: {'yes' if summary.get('has_baseline') else 'no'}):"
    ]
    for entry in summary.get("presets") or []:
        tag = "built-in" if entry.get("builtin") else "custom"
        marker = " *ACTIVE*" if entry.get("active") else ""
        vals = ", ".join(
            f"{k}={v}" for k, v in sorted((entry.get("settings") or {}).items())
        )
        lines.append(f"  {entry['name']} [{tag}]{marker}: {vals}")
    return lines


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--ai-dir", default=argparse.SUPPRESS, help="AI/options directory"
    )
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="emit JSON output",
    )

    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.presets",
        description="Manage Flow presets without overwriting unrelated options.",
    )
    parser.add_argument("--ai-dir", default=None, help="AI/options directory")
    parser.add_argument(
        "--json", action="store_true", default=False, help="emit JSON output"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser(
        "list", parents=[common], help="list built-in and custom presets"
    )

    p_show = sub.add_parser("show", parents=[common], help="show one preset")
    p_show.add_argument("name", help="preset name")

    p_save = sub.add_parser(
        "save", parents=[common], help="save current Flow options as a preset"
    )
    p_save.add_argument("name", help="preset name")

    p_act = sub.add_parser(
        "activate",
        parents=[common],
        help="activate a preset (saves baseline)",
    )
    p_act.add_argument("name", help="preset name")

    sub.add_parser(
        "baseline", parents=[common], help="restore saved baseline Flow options"
    )

    p_del = sub.add_parser(
        "delete", parents=[common], help="delete a custom preset"
    )
    p_del.add_argument("name", help="preset name")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    ai_dir = Path(args.ai_dir) if args.ai_dir else None

    if args.cmd == "list":
        summary = list_presets(ai_dir=ai_dir)
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            for line in format_presets_list(summary):
                print(line)
        return 0

    if args.cmd == "show":
        try:
            info = show_preset(args.name, ai_dir=ai_dir)
        except ValueError as exc:
            print(f"ERROR {exc}.", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            tag = "built-in" if info["builtin"] else "custom"
            print(f"{info['name']} [{tag}]" + (" (active)" if info["active"] else ""))
            for k, v in sorted(info["settings"].items()):
                print(f"  {k}: {v}")
        return 0

    if args.cmd == "save":
        rc, msg = save_preset(args.name, ai_dir=ai_dir)
    elif args.cmd == "activate":
        rc, msg = activate_preset(args.name, ai_dir=ai_dir)
    elif args.cmd == "baseline":
        rc, msg = restore_baseline(ai_dir=ai_dir)
    elif args.cmd == "delete":
        rc, msg = delete_preset(args.name, ai_dir=ai_dir)
    else:
        return 2

    if args.json:
        print(json.dumps({"ok": rc == 0, "message": msg}))
    else:
        print(msg)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
