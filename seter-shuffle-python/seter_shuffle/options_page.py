"""Options page for SeTeR Shuffle: the same 19 settings as the
terminal Options submenu, as an HTML page with real buttons,
toggles, dropdowns and number inputs.

Served on 127.0.0.1 only, standard library only, no internet and
no extra dependencies. Entry point is ``./run.sh options-page``,
which starts this server and opens the page in the browser.

How it stays in agreement with the terminal menu: this module
never reads or writes a settings file itself. Every read goes
through ``run.sh options-state`` and every write through
``run.sh options-set``, which use the same getters, validators
and setters the menu uses, so the page and the menu can never
disagree about a value, a range, or an environment override.
The schema below is only presentation (labels, descriptions,
control kinds, ranges): the semantics stay in run.sh.

Environment overrides: run.sh exports the effective file values
into the environment of its children, so this server's own
environment carries file values that would look like user-set
overrides. Before calling run.sh, the server scrubs every
SETER_* option variable and re-adds only the ones the user
actually set in their shell, which ``run.sh options-page`` hands
over as JSON in SETER_OPTIONS_PAGE_OVERRIDES. That keeps the
env-wins rule exact: a setting locked by the environment shows
as locked on the page and refuses changes, exactly like the menu.
Run the server directly (not through run.sh) and there are no
overrides to re-add, so everything reads from the files.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Every SETER_* variable that carries one of the 19 options. The
# server scrubs these from the environment it hands to run.sh
# children (its own env carries the values run.sh exported from
# the files) and re-adds only the user-set overrides from
# SETER_OPTIONS_PAGE_OVERRIDES. Keep in sync with the marker
# table in options_page_overrides_json in run.sh: a var missing
# here would leak a file value into a child as a fake override,
# and a var missing there would hide a real override.
OPTION_ENV_VARS = (
    "SETER_AI",
    "SETER_AI_BLEND",
    "SETER_AI_MOOD_COST",
    "SETER_AI_OVERVIEWS",
    "SETER_FLOW_SIZE",
    "SETER_FLOW_POOL_MAX",
    "SETER_FLOW_SHAPE",
    "SETER_FLOW_SKIP_RECENT_DAYS",
    "SETER_FLOW_SOURCE",
    "SETER_FLOW_TARGET",
    "SETER_ARTIST_SPACING",
    "SETER_REDISCOVER_SIZE",
    "SETER_REDISCOVER_MAX_PER_ARTIST",
    "SETER_REDISCOVER_COOLDOWN_DAYS",
    "SETER_REDISCOVER_STALE_DAYS",
    "SETER_FEATURING_SAME_ARTIST",
    "SETER_SPLIT_COLLABS",
    "SETER_DEDUPE_MATCH",
    "SETER_PROBE_MAX_AGE_HOURS",
)

# Presentation schema for the 19 settings. key matches the key
# run.sh options-state emits and options-set accepts. kind is one
# of toggle (a button showing ON/OFF), number (a number input),
# enum (a dropdown), playlist (a dropdown of known playlists
# plus a free-text name). default/min/max/step/choices are what
# the page shows; run.sh remains the authority that clamps and
# validates. Descriptions are one plain line each, written for
# the page: the terminal menu never showed what a setting does.
SETTINGS_SCHEMA = (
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
)

SCHEMA_BY_KEY = {entry["key"]: entry for entry in SETTINGS_SCHEMA}

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SeTeR Shuffle — Options</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; max-width: 760px; margin: 0 auto; padding: 24px 16px 64px; background: #fff; color: #111; }
  @media (prefers-color-scheme: dark) { body { background: #111; color: #eee; } h2 { border-color: #444; } .row { border-color: #333; } .desc { color: #aaa; } input, select { background: #222; color: #eee; border-color: #555; } }
  h1 { font-size: 22px; margin: 0 0 4px; }
  .sub { color: #666; margin: 0 0 24px; }
  h2 { font-size: 16px; margin: 28px 0 4px; padding-bottom: 4px; border-bottom: 1px solid #ddd; }
  .row { display: flex; align-items: flex-start; gap: 12px; padding: 12px 0; border-bottom: 1px solid #eee; }
  .info { flex: 1; min-width: 0; }
  .label { font-weight: 600; }
  .desc { font-size: 13px; color: #555; margin-top: 2px; }
  .note { font-size: 12px; color: #a60; margin-top: 4px; }
  .ctl { flex: none; text-align: right; }
  .saved { font-size: 12px; color: #080; min-height: 16px; margin-top: 4px; }
  .saved.err { color: #c00; }
  button.toggle { min-width: 64px; padding: 8px 14px; font-size: 14px; border-radius: 20px; border: 1px solid #888; background: #eee; cursor: pointer; }
  button.toggle.on { background: #1a7f37; color: #fff; border-color: #1a7f37; }
  button.toggle:disabled { opacity: 0.45; cursor: not-allowed; }
  input[type=number], select, input[type=text] { font-size: 15px; padding: 7px 8px; border: 1px solid #999; border-radius: 6px; max-width: 220px; }
  input[type=number] { width: 90px; }
  .playlist-row { display: flex; gap: 8px; align-items: center; justify-content: flex-end; flex-wrap: wrap; }
  .playlist-row input[type=text] { width: 180px; }
  .apply { padding: 7px 12px; font-size: 14px; border-radius: 6px; border: 1px solid #888; background: #eee; cursor: pointer; }
  .apply:disabled { opacity: 0.45; cursor: not-allowed; }
  .foot { margin-top: 32px; font-size: 13px; color: #666; }
  #status { font-size: 14px; color: #c00; margin-bottom: 16px; }
</style>
</head>
<body>
<h1>SeTeR Shuffle — Options</h1>
<p class="sub">Changes save as you make them. The terminal menu (<code>./run.sh menu</code> → Options) shows the same values.</p>
<div id="status"></div>
<div id="groups"></div>
<p class="foot">This page runs on your Mac only (127.0.0.1). Nothing leaves the machine. Stop the server with Ctrl-C in the terminal.</p>
<script>
const groupsEl = document.getElementById('groups');
const statusEl = document.getElementById('status');
let playlists = [];
let settings = [];

function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function savedEl(row, msg, isErr) {
  const el = row.querySelector('.saved');
  el.textContent = msg;
  el.classList.toggle('err', !!isErr);
}

async function postChange(key, value, row) {
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({key: key, value: value}),
    });
    const data = await res.json();
    if (data.ok) {
      settings = data.settings;
      savedEl(row, 'Saved', false);
      refreshValues();
    } else {
      savedEl(row, data.error || 'Could not save', true);
      refreshValues();
    }
  } catch (e) {
    savedEl(row, 'Could not reach the server', true);
  }
}

function refreshValues() {
  for (const s of settings) {
    const row = document.querySelector('[data-key="' + s.key + '"]');
    if (!row) continue;
    if (s.kind === 'toggle') {
      const b = row.querySelector('button.toggle');
      b.textContent = s.value ? 'ON' : 'OFF';
      b.classList.toggle('on', !!s.value);
    } else if (s.kind === 'number') {
      const input = row.querySelector('input[type=number]');
      if (document.activeElement !== input) input.value = s.value;
    } else if (s.kind === 'enum') {
      row.querySelector('select').value = s.value;
    } else if (s.kind === 'playlist') {
      const sel = row.querySelector('select');
      const text = row.querySelector('input[type=text]');
      if (playlists.includes(s.value)) {
        sel.value = s.value;
        text.value = '';
      } else if (s.key === 'flow_source' && s.value === 'library') {
        sel.value = 'library';
        text.value = '';
      } else {
        sel.value = '__type__';
        text.value = s.value;
      }
    }
  }
}

function buildRow(s) {
  const row = document.createElement('div');
  row.className = 'row';
  row.dataset.key = s.key;
  const info = document.createElement('div');
  info.className = 'info';
  info.innerHTML = '<div class="label">' + esc(s.label) + '</div>' +
    '<div class="desc">' + esc(s.desc) + '</div>' +
    (s.env_locked ? '<div class="note">Set by ' + esc(s.env_var) + '=' + esc(s.env_value || '') + ' in this shell; unset it to change this here.</div>' : '');
  const ctl = document.createElement('div');
  ctl.className = 'ctl';
  if (s.kind === 'toggle') {
    const b = document.createElement('button');
    b.className = 'toggle' + (s.value ? ' on' : '');
    b.type = 'button';
    b.textContent = s.value ? 'ON' : 'OFF';
    b.disabled = !!s.env_locked;
    b.addEventListener('click', () => postChange(s.key, s.value ? 'off' : 'on', row));
    ctl.appendChild(b);
  } else if (s.kind === 'number') {
    const input = document.createElement('input');
    input.type = 'number';
    input.min = s.min;
    input.max = s.max;
    input.step = s.step;
    input.value = s.value;
    input.disabled = !!s.env_locked;
    input.addEventListener('change', () => postChange(s.key, input.value, row));
    ctl.appendChild(input);
  } else if (s.kind === 'enum') {
    const sel = document.createElement('select');
    for (const c of s.choices) {
      const opt = document.createElement('option');
      opt.value = c;
      opt.textContent = c;
      sel.appendChild(opt);
    }
    sel.value = s.value;
    sel.disabled = !!s.env_locked;
    sel.addEventListener('change', () => postChange(s.key, sel.value, row));
    ctl.appendChild(sel);
  } else if (s.kind === 'playlist') {
    const wrap = document.createElement('div');
    wrap.className = 'playlist-row';
    const sel = document.createElement('select');
    const addOpt = (value, text) => {
      const opt = document.createElement('option');
      opt.value = value;
      opt.textContent = text;
      sel.appendChild(opt);
    };
    if (s.key === 'flow_source') addOpt('library', 'Whole library');
    for (const p of playlists) addOpt(p, p);
    addOpt('__type__', 'Type a name…');
    if (playlists.includes(s.value)) sel.value = s.value;
    else if (s.key === 'flow_source' && s.value === 'library') sel.value = 'library';
    else sel.value = '__type__';
    sel.disabled = !!s.env_locked;
    const text = document.createElement('input');
    text.type = 'text';
    text.placeholder = 'Playlist name';
    text.value = (!playlists.includes(s.value) && !(s.key === 'flow_source' && s.value === 'library')) ? s.value : '';
    text.disabled = !!s.env_locked;
    const apply = document.createElement('button');
    apply.className = 'apply';
    apply.type = 'button';
    apply.textContent = 'Set';
    apply.disabled = !!s.env_locked;
    apply.addEventListener('click', () => {
      const name = sel.value === '__type__' ? text.value.trim() : sel.value;
      if (!name) { savedEl(row, 'Type a playlist name first', true); return; }
      postChange(s.key, name, row);
    });
    sel.addEventListener('change', () => {
      if (sel.value === '__type__') { text.focus(); return; }
      postChange(s.key, sel.value, row);
    });
    wrap.appendChild(sel);
    wrap.appendChild(text);
    wrap.appendChild(apply);
    ctl.appendChild(wrap);
  }
  const saved = document.createElement('div');
  saved.className = 'saved';
  ctl.appendChild(saved);
  row.appendChild(info);
  row.appendChild(ctl);
  return row;
}

async function load() {
  try {
    const [sRes, pRes] = await Promise.all([fetch('/api/settings'), fetch('/api/playlists')]);
    const sData = await sRes.json();
    const pData = await pRes.json();
    if (!sData.ok) throw new Error(sData.error || 'Could not load settings');
    settings = sData.settings;
    playlists = (pData.playlists || []);
    const order = [];
    for (const s of settings) if (!order.includes(s.group)) order.push(s.group);
    for (const g of order) {
      const h = document.createElement('h2');
      h.textContent = g;
      groupsEl.appendChild(h);
      for (const s of settings.filter(x => x.group === g)) groupsEl.appendChild(buildRow(s));
    }
    if (!pData.available) {
      statusEl.textContent = 'Music playlist list is not available right now, so the playlist rows take a typed name instead of a dropdown.';
    }
  } catch (e) {
    statusEl.textContent = 'Could not load settings: ' + e.message;
  }
}
load();
</script>
</body>
</html>
"""


def repo_root() -> Path:
    """The checkout this module lives in: <root>/seter_shuffle/."""
    return Path(__file__).resolve().parents[1]


def run_sh_path() -> Path:
    """run.sh next to this module; SETER_OPTIONS_RUN_SH overrides it.

    The override exists for tests that point the server at a
    scratch copy; the real entry point always uses the sibling
    run.sh, so the page and the installed scripts can never
    drift apart.
    """
    override = os.environ.get("SETER_OPTIONS_RUN_SH")
    if override:
        return Path(override)
    return repo_root() / "run.sh"


def _user_overrides() -> dict:
    """Option env vars the user set in their shell, as JSON handed
    over by ``run.sh options-page`` in SETER_OPTIONS_PAGE_OVERRIDES.

    Anything else in this process's environment is either a file
    value run.sh exported at startup (not a real override) or
    unrelated, so it must not reach a run.sh child.
    """
    raw = os.environ.get("SETER_OPTIONS_PAGE_OVERRIDES", "")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {k: v for k, v in parsed.items() if k in OPTION_ENV_VARS}


def child_env() -> dict:
    """Environment for a run.sh child: this process's env with
    every option variable scrubbed, then only the user's real
    overrides re-added, so options-state and options-set see
    exactly what the user's shell had."""
    env = dict(os.environ)
    for var in OPTION_ENV_VARS:
        env.pop(var, None)
    env.pop("SETER_OPTIONS_PAGE_OVERRIDES", None)
    for var, value in _user_overrides().items():
        env[var] = str(value)
    return env


def _run_options(args: list[str]) -> subprocess.CompletedProcess:
    """Run run.sh with a machine-readable subcommand, capturing
    stdout. The caller checks the return code and stdout."""
    return subprocess.run(
        ["bash", str(run_sh_path())] + args,
        capture_output=True,
        text=True,
        timeout=60,
        env=child_env(),
    )


def read_state() -> dict:
    """Current settings merged with the schema, or an error dict.

    Returns {"ok": True, "settings": [...]} on success, where
    each entry carries the schema fields plus value, env_locked
    and (when locked) env_value from run.sh. Anything else is
    {"ok": False, "error": ...}.
    """
    run_sh = run_sh_path()
    if not run_sh.is_file():
        return {"ok": False, "error": f"run.sh not found next to this module ({run_sh})"}
    try:
        proc = _run_options(["options-state"])
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": f"could not run run.sh options-state: {exc}"}
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return {
            "ok": False,
            "error": "run.sh options-state failed" + (f": {detail}" if detail else ""),
        }
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": "run.sh options-state did not print JSON"}
    by_key = {}
    for entry in payload.get("settings", []):
        if isinstance(entry, dict) and entry.get("key") in SCHEMA_BY_KEY:
            by_key[entry["key"]] = entry
    settings = []
    for schema in SETTINGS_SCHEMA:
        entry = by_key.get(schema["key"])
        if entry is None:
            return {
                "ok": False,
                "error": f"run.sh options-state did not report {schema['key']}",
            }
        merged = dict(schema)
        merged["value"] = entry.get("value", schema["default"])
        merged["env_locked"] = bool(entry.get("env_locked", False))
        if entry.get("env_value") is not None:
            merged["env_value"] = entry["env_value"]
        settings.append(merged)
    return {"ok": True, "settings": settings}


def apply_change(key: str, value) -> dict:
    """Validate one change against the schema, apply it through
    run.sh options-set, and return the fresh state (or an error
    dict with the unchanged state when one could be read)."""
    schema = SCHEMA_BY_KEY.get(key)
    if schema is None:
        return {"ok": False, "error": f"unknown setting: {key}"}
    error = _validate(schema, value)
    if error is not None:
        state = read_state()
        result = {"ok": False, "error": error}
        if state.get("ok"):
            result["settings"] = state["settings"]
        return result
    if schema["kind"] == "toggle":
        value = "on" if _is_on(value) else "off"
    elif schema["kind"] == "number":
        value = _normalize_number(schema, value)
    else:
        value = str(value)
    try:
        proc = _run_options(["options-set", key, value])
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": f"could not run run.sh options-set: {exc}"}
    out = (proc.stdout or "").strip()
    if proc.returncode != 0 or not out.startswith("OK"):
        detail = out[6:].strip() if out.startswith("ERROR") else (proc.stderr or "").strip()
        state = read_state()
        result = {"ok": False, "error": detail or "could not save the setting"}
        if state.get("ok"):
            result["settings"] = state["settings"]
        return result
    state = read_state()
    if not state.get("ok"):
        return state
    return {"ok": True, "settings": state["settings"]}


def _is_on(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _validate(schema: dict, value) -> str | None:
    """Schema-side validation; run.sh re-validates, so this only
    catches obvious mistakes before shelling out. Returns an
    error string or None."""
    kind = schema["kind"]
    if kind == "toggle":
        if isinstance(value, bool):
            return None
        if str(value).strip().lower() in ("1", "true", "yes", "on", "0", "false", "no", "off"):
            return None
        return f"{schema['label']} must be on or off"
    if kind == "number":
        try:
            number = float(value)
        except (TypeError, ValueError):
            return f"{schema['label']} must be a number {schema['min']}-{schema['max']}"
        if number < schema["min"] or number > schema["max"]:
            return f"{schema['label']} must be {schema['min']}-{schema['max']}"
        return None
    if kind == "enum":
        if str(value) in schema["choices"]:
            return None
        return f"{schema['label']} must be one of {', '.join(schema['choices'])}"
    if kind == "playlist":
        if str(value).strip():
            return None
        return f"{schema['label']} needs a playlist name"
    return f"unknown setting kind: {kind}"


def _normalize_number(schema: dict, value) -> str:
    """Render a validated number the way the menu's setters
    store it: integers as integers, the blend as a plain
    decimal (1.0 becomes 1, matching options_validate_blend)."""
    number = float(value)
    if schema["key"] == "ai_blend":
        if number >= 1:
            return "1"
        if number <= 0:
            return "0"
        return repr(number)
    return str(int(number))


def list_playlists() -> dict:
    """Playlist names for the page's dropdowns, or available False.

    Uses the same list-playlists AppleScript the terminal menu
    uses, or the SETER_MENU_LIST_FILE test hook. A missing
    osascript, a failed script, or an empty list means the page
    falls back to typed names; it never blocks the settings.
    """
    fixture = os.environ.get("SETER_MENU_LIST_FILE", "")
    if fixture and Path(fixture).is_file():
        names = [
            line.rstrip("\r\n")
            for line in Path(fixture).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        return {"ok": True, "available": True, "playlists": names}
    script = repo_root() / "bridge" / "list-playlists.applescript"
    if not script.is_file():
        return {"ok": True, "available": False, "playlists": []}
    try:
        proc = subprocess.run(
            ["osascript", str(script)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return {"ok": True, "available": False, "playlists": []}
    if proc.returncode != 0:
        return {"ok": True, "available": False, "playlists": []}
    names = [line for line in proc.stdout.splitlines() if line.strip()]
    if not names:
        return {"ok": True, "available": False, "playlists": []}
    return {"ok": True, "available": True, "playlists": names}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep the terminal quiet
        pass

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self) -> None:
        body = HTML_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler name
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send_html()
        elif path == "/api/settings":
            self._send_json(read_state())
        elif path == "/api/playlists":
            self._send_json(list_playlists())
        elif path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send_json({"ok": False, "error": "not found"}, status=404)

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler name
        path = self.path.split("?", 1)[0]
        if path != "/api/settings":
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        try:
            payload = json.loads(self.rfile.read(length) if length > 0 else b"{}")
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "request body is not JSON"}, status=400)
            return
        if not isinstance(payload, dict):
            self._send_json({"ok": False, "error": "request body must be an object"}, status=400)
            return
        key = payload.get("key")
        if not isinstance(key, str) or not key:
            self._send_json({"ok": False, "error": "a setting key is required"}, status=400)
            return
        result = apply_change(key, payload.get("value"))
        self._send_json(result, status=200 if result.get("ok") else 422)


def make_server(port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="SeTeR Shuffle options page (127.0.0.1 only)."
    )
    parser.add_argument("--port", type=int, default=8901)
    parser.add_argument("--run-sh", type=str, default=None)
    args = parser.parse_args(argv)
    if args.run_sh:
        os.environ["SETER_OPTIONS_RUN_SH"] = args.run_sh
    if not run_sh_path().is_file():
        print(f"run.sh not found next to this module ({run_sh_path()})", file=sys.stderr)
        return 2
    try:
        server = make_server(args.port)
    except OSError as exc:
        print(f"could not bind 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 2
    print(f"Options page: http://127.0.0.1:{server.server_address[1]}/")
    print("Stop the server with Ctrl-C.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
