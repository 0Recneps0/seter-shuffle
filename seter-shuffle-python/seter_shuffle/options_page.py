"""Options page for SeTeR Shuffle: the same 25 settings as the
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
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .options import OPTION_ENV_VARS, SCHEMA_BY_KEY, SETTINGS_SCHEMA  # noqa: F401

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
  .actions-bar { display: flex; align-items: center; gap: 10px; margin: 10px 0 12px; flex-wrap: wrap; font-size: 14px; }
  .actions-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
  .action-card { border: 1px solid #ddd; border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 6px; }
  .action-card .desc { margin-top: 0; flex: 1; }
  @media (prefers-color-scheme: dark) { .action-card { border-color: #333; } #action-out { background: #1a1a1a; border-color: #333; color: #ddd; } }
  #action-out { margin-top: 12px; padding: 12px; background: #f6f6f6; border: 1px solid #ddd; border-radius: 8px; font-size: 12px; white-space: pre-wrap; max-height: 320px; overflow: auto; display: none; }
  .foot { margin-top: 32px; font-size: 13px; color: #666; }
  #status { font-size: 14px; color: #c00; margin-bottom: 16px; }
</style>
</head>
<body>
<h1>SeTeR Shuffle — Options</h1>
<p class="sub">Changes save as you make them. The terminal menu (<code>./run.sh menu</code> → Options) shows the same values.</p>
<div id="status"></div>
<div id="groups"></div>
<h2>Data &amp; Fetch (read-only for Music)</h2>
<p class="desc">Update your cached Flow sources or inspect library coverage without running terminal commands. None of these buttons change any Music playlist.</p>
<div class="actions-bar">
  <label for="action-limit">Limit per fetch run (blank = all):</label>
  <input id="action-limit" type="number" min="1" max="10000" step="1" value="50">
  <span id="action-status" class="saved"></span>
</div>
<div class="actions-grid" id="actions-grid"></div>
<pre id="action-out"></pre>
<p class="foot">This page runs on your Mac only (127.0.0.1). Nothing leaves the machine. Stop the server with Ctrl-C in the terminal.</p>
<script>
const groupsEl = document.getElementById('groups');
const statusEl = document.getElementById('status');
const actionsGridEl = document.getElementById('actions-grid');
const actionLimitEl = document.getElementById('action-limit');
const actionStatusEl = document.getElementById('action-status');
const actionOutEl = document.getElementById('action-out');
const ACTIONS = [
  {id: 'fetch_reccobeats', label: 'Fetch ReccoBeats', desc: 'Fast batch energy + valence/tempo/loudness via your Spotify cache.', uses_limit: true},
  {id: 'fetch_preview', label: 'Fetch Apple Previews', desc: '30s iTunes previews + stdlib DSP energy (~20 calls/min).', uses_limit: true},
  {id: 'fetch_deezer', label: 'Fetch Deezer Panel', desc: 'Panel-only bpm/gain (zero energy vote; before Jan 2027 deprecation).', uses_limit: true},
  {id: 'fetch_overviews', label: 'Fetch Song Overviews', desc: 'Wikipedia summaries + MusicBrainz genres for the AI tagger.', uses_limit: true},
  {id: 'data_quality', label: 'Data Quality Report', desc: 'Coverage, missing fields, Deezer/preview counts, and nudge examples.', uses_limit: false},
  {id: 'audit', label: 'Library Audit', desc: 'BPM, genre, plays, ratings, and duplicate summary.', uses_limit: false},
];
let playlists = [];
let settings = [];
let actionRunning = false;

function buildActions() {
  actionsGridEl.innerHTML = '';
  for (const a of ACTIONS) {
    const card = document.createElement('div');
    card.className = 'action-card';
    card.innerHTML = '<div class="label">' + esc(a.label) + '</div><div class="desc">' + esc(a.desc) + '</div>';
    const b = document.createElement('button');
    b.className = 'apply';
    b.textContent = a.label;
    b.onclick = () => runAction(a, b);
    card.appendChild(b);
    actionsGridEl.appendChild(card);
  }
}

function setActionButtonsDisabled(disabled) {
  for (const b of actionsGridEl.querySelectorAll('button')) b.disabled = disabled;
}

async function runAction(a) {
  if (actionRunning) return;
  const payload = {action: a.id};
  if (a.uses_limit) {
    const raw = actionLimitEl.value.trim();
    if (raw !== '') payload.limit = Number(raw);
  }
  actionRunning = true;
  setActionButtonsDisabled(true);
  actionStatusEl.className = 'saved';
  actionStatusEl.textContent = 'Running ' + a.label + '... (safe for Music; large fetches can take a minute)';
  actionOutEl.style.display = 'block';
  actionOutEl.textContent = 'Working...';
  try {
    const res = await fetch('/api/action', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    actionStatusEl.classList.toggle('err', !data.ok);
    actionStatusEl.textContent = data.ok ? a.label + ' finished.' : (data.error || a.label + ' failed.');
    actionOutEl.textContent = (data.output || data.error || '').trim() || '(no output)';
  } catch (e) {
    actionStatusEl.className = 'saved err';
    actionStatusEl.textContent = 'Could not reach the server';
    actionOutEl.textContent = String(e);
  } finally {
    actionRunning = false;
    setActionButtonsDisabled(false);
  }
}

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
buildActions();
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


def _run_options(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    """Run run.sh with a machine-readable subcommand, capturing
    stdout. The caller checks the return code and stdout."""
    return subprocess.run(
        ["bash", str(run_sh_path())] + args,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=child_env(),
    )


# Allow-listed read-only-for-Music actions runnable from the Options page.
ACTIONS: dict[str, dict[str, object]] = {
    "fetch_reccobeats": {
        "args": ["fetch-features", "--source", "reccobeats"],
        "uses_limit": True,
        "timeout": 600,
    },
    "fetch_preview": {
        "args": ["fetch-features", "--source", "preview"],
        "uses_limit": True,
        "timeout": 600,
    },
    "fetch_deezer": {
        "args": ["fetch-features", "--source", "deezer"],
        "uses_limit": True,
        "timeout": 600,
    },
    "fetch_overviews": {
        "args": ["fetch-overviews"],
        "uses_limit": True,
        "timeout": 600,
    },
    "data_quality": {
        "args": ["data-quality"],
        "uses_limit": False,
        "timeout": 120,
    },
    "audit": {
        "args": ["audit"],
        "uses_limit": False,
        "timeout": 120,
    },
}


def run_action(action_id: str, limit: object = None) -> dict:
    """Run one allow-listed data/report action through run.sh.

    Every action is read-only for Music playlists. Returns
    {"ok": bool, "action": str, "output": str} (plus "error" on failure).
    """
    spec = ACTIONS.get(action_id)
    if spec is None:
        return {"ok": False, "error": f"unknown action: {action_id}"}
    run_sh = run_sh_path()
    if not run_sh.is_file():
        return {"ok": False, "error": f"run.sh not found next to this module ({run_sh})"}
    cmd = list(spec["args"])  # type: ignore[arg-type]
    if spec["uses_limit"] and limit is not None and limit != "":
        try:
            if isinstance(limit, bool):
                raise ValueError("bool is not a limit")
            parsed = int(limit)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return {"ok": False, "error": "limit must be a positive integer (1-10000)"}
        if parsed < 1 or parsed > 10000:
            return {"ok": False, "error": "limit must be between 1 and 10000"}
        if action_id == "fetch_overviews":
            cmd.append(str(parsed))
        else:
            cmd.extend(["--limit", str(parsed)])
    try:
        proc = _run_options(cmd, timeout=int(spec["timeout"]))  # type: ignore[arg-type]
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"{action_id} timed out"}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": f"could not run {action_id}: {exc}"}
    output = ((proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")).strip()
    if proc.returncode != 0:
        return {
            "ok": False,
            "action": action_id,
            "error": f"{action_id} failed (exit {proc.returncode})",
            "output": output,
        }
    return {"ok": True, "action": action_id, "output": output}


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


_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _parse_host_header(raw: str) -> str | None:
    """Return normalized hostname from an HTTP Host header, or None if invalid."""
    value = raw.strip()
    if not value:
        return None
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return None
        rest = value[end + 1 :]
        if rest and not (rest.startswith(":") and rest[1:].isdigit()):
            return None
        return value[1:end].lower()
    if value.count(":") > 1:
        return None
    if ":" in value:
        host, port = value.rsplit(":", 1)
        if not port.isdigit():
            return None
        return host.lower()
    return value.lower()


def _check_local_post_origin(headers, server_port: int) -> str | None:
    """Reject cross-site POSTs and DNS-rebinding Host headers.

    Returns an error message string if rejected, or None when allowed.
    """
    host_header = headers.get("Host")
    if host_header is not None:
        hostname = _parse_host_header(host_header)
        if hostname not in _LOCAL_HOSTS:
            return "forbidden host"
    sec_fetch_site = (headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        return "cross-site request blocked"
    origin = headers.get("Origin")
    if origin is not None:
        origin_clean = origin.strip()
        if not origin_clean or origin_clean.lower() == "null":
            return "forbidden origin"
        parsed = urllib.parse.urlsplit(origin_clean)
        if parsed.scheme not in ("http", "https"):
            return "forbidden origin"
        origin_host = (parsed.hostname or "").lower()
        if origin_host not in _LOCAL_HOSTS:
            return "forbidden origin"
        origin_port = parsed.port
        if origin_port is None:
            origin_port = 443 if parsed.scheme == "https" else 80
        if origin_port != server_port:
            return "forbidden origin"
    return None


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
        if path not in ("/api/settings", "/api/action"):
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        reason = _check_local_post_origin(self.headers, self.server.server_address[1])
        if reason is not None:
            self._send_json({"ok": False, "error": reason}, status=403)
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
        if path == "/api/action":
            action_id = payload.get("action")
            if not isinstance(action_id, str) or not action_id:
                self._send_json({"ok": False, "error": "an action id is required"}, status=400)
                return
            result = run_action(action_id, payload.get("limit"))
            self._send_json(result, status=200 if result.get("ok") else 422)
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
