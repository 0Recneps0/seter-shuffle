"""Cloud-LLM Smart Vibe Playlists (Spotify-style, stdlib-only).

Supports two workflows:
1. User-supplied Gemini API key (`generate`): sends a bounded candidate table
   (default 250 eligible, deduplicated tracks) to Gemini's `generateContent`
   endpoint over stdlib `urllib.request`, validates every returned ID against
   the library, and outputs an order file + preview.
2. Zero-key prompt export & import (`export-prompt` / `import`): writes a
   self-contained prompt + candidate table to paste into any LLM, then imports
   and strictly validates the returned JSON back into a verified order file.

Strictly read-only on Music and caches:
- Never instantiates `FeatureStore`, `TagCache`, or `OverviewStore`.
- Never modifies Apple Music playlists (only writes `--out` / `--order-txt`).
- Never prints or logs the user's Gemini API key.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .ai_tags import default_ai_dir, track_signature
from .explain import load_ai_tags_readonly
from .features_store import (
    FusedFeatures,
    fuse_sources,
    load_feature_entries_readonly,
    sources_from_entry,
)
from .flow import MOODS, AiTag, flow_energy
from .runtime import runtime_summary
from .song_overviews import overview_slug, overview_vibe_line
from .tracks import Track, _same_length, dump_now, load_library, song_key, split_duplicates

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com"
DEFAULT_SIZE = 30
MIN_SIZE = 5
MAX_SIZE = 200
DEFAULT_MAX_CANDIDATES = 250

# (url, headers, body_bytes) -> (status, body_text)
HttpPost = Callable[[str, Mapping[str, str], bytes], "tuple[int, str]"]

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
_MAX_RESP_BYTES = 5_000_000

VIBE_THEMES: dict[str, dict[str, Any]] = {
    "hype": {
        "label": "Hype",
        "description": "High-energy bangers, driving beats, anthems, and peak-hour momentum.",
        "target_energy": 82,
        "preferred_moods": ("driving", "euphoric", "upbeat"),
        "keywords": ("hip-hop", "rap", "edm", "dance", "trap", "rock", "electronic", "club"),
    },
    "chill": {
        "label": "Chill",
        "description": "Calm, laid-back, warm, acoustic or downtempo tracks to unwind.",
        "target_energy": 32,
        "preferred_moods": ("calm", "mellow"),
        "keywords": ("chill", "acoustic", "lo-fi", "lofi", "folk", "soul", "r&b", "ambient", "jazz"),
    },
    "focus": {
        "label": "Focus",
        "description": "Steady, non-distracting groove; instrumental, ambient, lo-fi, or smooth.",
        "target_energy": 42,
        "preferred_moods": ("calm", "mellow", "dark"),
        "keywords": ("instrumental", "ambient", "classical", "score", "lo-fi", "lofi", "jazz", "electronic"),
    },
    "late-night": {
        "label": "Late Night",
        "description": "Moody, atmospheric, nocturnal, smooth R&B, electronic, and introspective cuts.",
        "target_energy": 38,
        "preferred_moods": ("dark", "mellow", "calm"),
        "keywords": ("r&b", "soul", "electronic", "ambient", "jazz", "alternative", "slowed"),
    },
    "feel-good": {
        "label": "Feel-Good",
        "description": "Bright, uplifting, soulful sing-alongs and warm positive grooves.",
        "target_energy": 68,
        "preferred_moods": ("upbeat", "euphoric"),
        "keywords": ("pop", "soul", "funk", "dance", "afrobeats", "latin", "disco", "indie"),
    },
    "workout": {
        "label": "Workout",
        "description": "Relentless tempo, high stamina, punchy drums, and motivational energy.",
        "target_energy": 86,
        "preferred_moods": ("driving", "upbeat", "euphoric"),
        "keywords": ("hip-hop", "rap", "rock", "metal", "edm", "dance", "electronic", "pop"),
    },
}


@dataclass(frozen=True)
class CandidateInfo:
    track: Track
    energy: int
    mood: str | None
    vibe_line: str
    affinity: float


def clamp_playlist_size(size: int | None) -> int:
    if size is None:
        return DEFAULT_SIZE
    return max(MIN_SIZE, min(MAX_SIZE, int(size)))


def theme_slug(theme: str | None, vibe_text: str | None = None) -> str:
    raw = (theme or vibe_text or "custom").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    return slug[:40] or "custom"


def default_playlist_name(theme: str | None, vibe_text: str | None = None) -> str:
    if theme and theme.strip().lower() in VIBE_THEMES:
        return f"SeTeR {VIBE_THEMES[theme.strip().lower()]['label']}"
    if vibe_text and vibe_text.strip():
        words = " ".join(vibe_text.strip().split())[:28]
        return f"SeTeR {words}"
    return "SeTeR Smart Vibe"


def _read_overview_vibe_readonly(ai_dir: Path, track: Track) -> tuple[str | None, str]:
    path = ai_dir / "song-overviews" / (overview_slug(track.artist, track.name) + ".txt")
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None, ""
    if not text:
        return None, ""
    return text, overview_vibe_line(text, max_chars=140)


def _eligible_deduped_tracks(tracks: Sequence[Track]) -> list[Track]:
    eligible = [t for t in tracks if t.enabled and not t.disliked]
    # Prefer favorited and higher-played copies when collapsing same-song duplicates.
    prioritized = sorted(
        eligible,
        key=lambda t: (not t.favorited, -int(t.played_count or 0), t.persistent_id),
    )
    kept, _removed = split_duplicates(prioritized, "song")
    return kept


def _affinity_score(
    track: Track,
    energy: int,
    mood: str | None,
    vibe_line: str,
    theme: str | None,
    vibe_text: str | None,
) -> float:
    score = 0.0
    tkey = (theme or "").strip().lower()
    spec = VIBE_THEMES.get(tkey)
    haystack = " ".join(
        [
            track.genre or "",
            track.name or "",
            track.album or "",
            vibe_line or "",
        ]
    ).lower()

    if spec is not None:
        target = float(spec["target_energy"])
        score += max(0.0, 60.0 - abs(energy - target))
        if mood and mood in spec["preferred_moods"]:
            score += 20.0
        kw_hits = sum(1 for kw in spec["keywords"] if kw in haystack)
        score += min(15.0, kw_hits * 5.0)
    else:
        score += 30.0

    if vibe_text:
        tokens = [
            tok for tok in re.findall(r"[a-z0-9]+", vibe_text.lower())
            if len(tok) >= 3
        ]
        if tokens:
            hits = sum(1 for tok in set(tokens) if tok in haystack)
            score += min(40.0, hits * 12.0)

    if track.favorited:
        score += 5.0
    if track.rating >= 80:
        score += 4.0
    elif 1 <= track.rating <= 40:
        score -= 6.0
    return score


def select_candidates(
    tracks: Sequence[Track],
    *,
    theme: str | None = None,
    vibe_text: str | None = None,
    ai_dir: str | Path | None = None,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    ai_blend: float = 0.6,
) -> list[CandidateInfo]:
    """Filter eligible tracks, dedupe by ID & song_key, enrich read-only, and bound."""
    deduped = _eligible_deduped_tracks(tracks)
    if not deduped:
        return []

    base = Path(ai_dir) if ai_dir is not None else default_ai_dir()
    feat_entries, feat_status = load_feature_entries_readonly(base / "song-features.json")
    tag_entries, tag_status = load_ai_tags_readonly(base / "ai-tags.json")
    now = dump_now()
    blend = max(0.0, min(1.0, float(ai_blend)))
    cap = max(1, int(max_candidates))

    scored: list[CandidateInfo] = []
    for track in deduped:
        fused: FusedFeatures | None = None
        if feat_status == "ok":
            entry = feat_entries.get(track.persistent_id)
            if entry is not None:
                fused = fuse_sources(sources_from_entry(entry))

        raw_ov, vibe_line = _read_overview_vibe_readonly(base, track)

        ai_tag: AiTag | None = None
        if tag_status == "ok":
            t_entry = tag_entries.get(track.persistent_id)
            if t_entry is not None:
                sig = t_entry.get("sig")
                f_hash = fused.feature_hash() if fused is not None else ""
                if sig is None or sig == track_signature(track, raw_ov, f_hash):
                    mood_val = t_entry.get("mood")
                    mood_clean = (
                        mood_val
                        if isinstance(mood_val, str) and mood_val in MOODS
                        else None
                    )
                    ai_tag = AiTag(energy=int(t_entry["energy"]), mood=mood_clean)

        heur = flow_energy(track, now=now)
        if fused is not None and fused.energy is not None:
            base_energy = int(round(0.7 * fused.energy + 0.3 * heur))
        else:
            base_energy = heur
        if ai_tag is not None:
            energy = max(
                5, min(100, int(round(blend * ai_tag.energy + (1.0 - blend) * base_energy)))
            )
            mood = ai_tag.mood
        else:
            energy = max(5, min(100, base_energy))
            mood = None

        affinity = _affinity_score(
            track, energy, mood, vibe_line, theme, vibe_text
        )
        scored.append(
            CandidateInfo(
                track=track,
                energy=energy,
                mood=mood,
                vibe_line=vibe_line,
                affinity=affinity,
            )
        )

    scored.sort(
        key=lambda c: (
            -c.affinity,
            -int(c.track.favorited),
            -int(c.track.played_count or 0),
            c.track.persistent_id,
        )
    )
    return scored[:cap]


def _cell(text: object, limit: int = 48) -> str:
    raw = str(text or "").replace("|", "/").replace("\r", " ").replace("\n", " ")
    return " ".join(raw.split())[:limit]


def describe_vibe(theme: str | None = None, vibe_text: str | None = None) -> str:
    tkey = (theme or "").strip().lower()
    spec = VIBE_THEMES.get(tkey)
    if spec is not None and vibe_text:
        return f"{spec['label']} ({spec['description']}) — extra direction: {vibe_text.strip()}"
    if spec is not None:
        return f"{spec['label']} — {spec['description']}"
    if vibe_text and vibe_text.strip():
        return vibe_text.strip()
    if theme and theme.strip():
        return theme.strip()
    return "Balanced, cohesive listening mix"


def build_smart_playlist_prompt(
    candidates: Sequence[CandidateInfo],
    *,
    theme: str | None = None,
    vibe_text: str | None = None,
    size: int = DEFAULT_SIZE,
) -> str:
    """Build a self-contained prompt + compact candidate table for any LLM."""
    target_size = min(clamp_playlist_size(size), max(1, len(candidates)))
    vibe_desc = describe_vibe(theme, vibe_text)
    lines = [
        "You are sequencing an Apple Music playlist from the candidate songs below.",
        f"Target vibe: {vibe_desc}",
        f"Pick up to {target_size} distinct songs (strictly from the IDs in the table below) "
        "and order them for smooth energy flow and artist variety (avoid back-to-back same artist).",
        "",
        "Respond with ONLY valid JSON matching this exact schema (no markdown commentary):",
        "{",
        '  "playlist_title": "short title",',
        '  "ids": ["PERSISTENT_ID_1", "PERSISTENT_ID_2"],',
        '  "reasons": {"PERSISTENT_ID_1": "brief 5-12 word reason"}',
        "}",
        "",
        "Rules:",
        "- Copy each persistent_id verbatim from column 1; never invent IDs.",
        "- Pick each song at most once.",
        f"- Return at most {target_size} IDs.",
        "",
        "Candidates (id|artist|title|genre|year|energy|mood|vibe):",
    ]
    for cand in candidates:
        t = cand.track
        lines.append(
            "|".join(
                (
                    _cell(t.persistent_id, 64),
                    _cell(t.artist or "unknown", 36),
                    _cell(t.name or "untitled", 48),
                    _cell(t.genre or "", 24),
                    str(t.year) if t.year else "",
                    str(cand.energy),
                    cand.mood or "",
                    _cell(cand.vibe_line, 90),
                )
            )
        )
    return "\n".join(lines) + "\n"


def resolve_gemini_api_key(
    api_key: str | None = None,
    *,
    ai_dir: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[str | None, str | None, list[str]]:
    """Resolve Gemini API key without logging or printing the secret.

    Precedence: explicit argument -> SETER_GEMINI_API_KEY -> GEMINI_API_KEY
    -> <ai_dir>/gemini-api-key. Emits a clear permission warning if the key
    file is readable by group/others (`mode & 0o077 != 0`).
    """
    warnings: list[str] = []
    if api_key and api_key.strip():
        return api_key.strip(), "arg", warnings

    source_env = os.environ if env is None else env
    for env_name in ("SETER_GEMINI_API_KEY", "GEMINI_API_KEY"):
        val = (source_env.get(env_name) or "").strip()
        if val:
            return val, env_name, warnings

    base = Path(ai_dir) if ai_dir is not None else default_ai_dir()
    key_file = base / "gemini-api-key"
    if key_file.is_file():
        try:
            mode = key_file.stat().st_mode
            if mode & 0o077:
                warnings.append(
                    f"WARNING: {key_file} has overly broad permissions "
                    f"({oct(mode & 0o777)}); run `chmod 600 {key_file}`."
                )
            val = key_file.read_text(encoding="utf-8").strip()
            if val:
                return val, str(key_file), warnings
        except OSError:
            pass
    return None, None, warnings


def save_gemini_api_key(key: str, ai_dir: str | Path | None = None) -> Path:
    """Atomically store a Gemini API key in <ai_dir>/gemini-api-key with 0600."""
    cleaned = (key or "").strip()
    if not cleaned:
        raise ValueError("API key cannot be empty")
    base = Path(ai_dir) if ai_dir is not None else default_ai_dir()
    base.mkdir(parents=True, exist_ok=True)
    target = base / "gemini-api-key"
    fd, tmp = tempfile.mkstemp(prefix=".gemini-api-key.", dir=str(base))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(cleaned + "\n")
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def default_http_post(
    url: str, headers: Mapping[str, str], body: bytes
) -> tuple[int, str]:
    req = urllib.request.Request(
        url, data=body, headers=dict(headers), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read(_MAX_RESP_BYTES + 1)
            if len(raw) > _MAX_RESP_BYTES:
                raise ValueError("Gemini response too large")
            return resp.status, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(_MAX_RESP_BYTES).decode("utf-8", errors="replace")


def _extract_gemini_text(response_json: Mapping[str, Any]) -> str:
    candidates = response_json.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("Gemini reply has no candidates")
    first = candidates[0]
    if not isinstance(first, Mapping):
        raise ValueError("invalid Gemini candidate entry")
    content = first.get("content")
    if not isinstance(content, Mapping):
        raise ValueError("Gemini candidate missing content")
    parts = content.get("parts")
    if not isinstance(parts, list) or not parts:
        raise ValueError("Gemini content missing parts")
    texts = [
        str(p.get("text"))
        for p in parts
        if isinstance(p, Mapping) and isinstance(p.get("text"), str)
    ]
    if not texts:
        raise ValueError("Gemini response contained no text parts")
    return "\n".join(texts)


def _decode_json_blob(text: str) -> Any:
    stripped = (text or "").strip()
    if not stripped:
        raise ValueError("empty LLM reply")
    for candidate in [stripped] + [m.group(1).strip() for m in _FENCE_RE.finditer(stripped)]:
        try:
            return json.loads(candidate)
        except ValueError:
            pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = stripped.find(open_c)
        end = stripped.rfind(close_c)
        if 0 <= start < end:
            try:
                return json.loads(stripped[start : end + 1])
            except ValueError:
                continue
    raise ValueError("could not find valid JSON in LLM response")


def parse_llm_selection(
    raw_text: str,
) -> tuple[list[str], dict[str, str], str | None]:
    """Parse IDs, optional reasons, and optional title from an LLM JSON reply."""
    data = _decode_json_blob(raw_text)
    playlist_title: str | None = None
    reasons: dict[str, str] = {}
    raw_items: Any = None

    if isinstance(data, dict):
        if isinstance(data.get("playlist_title"), str):
            playlist_title = data["playlist_title"].strip() or None
        if isinstance(data.get("reasons"), dict):
            for k, v in data["reasons"].items():
                if isinstance(k, str) and v is not None:
                    reasons[k.strip()] = str(v).strip()
        for key in ("ids", "tracks", "picks", "songs", "playlist"):
            if isinstance(data.get(key), list):
                raw_items = data[key]
                break
        if raw_items is None:
            list_vals = [v for v in data.values() if isinstance(v, list)]
            if len(list_vals) == 1:
                raw_items = list_vals[0]
    elif isinstance(data, list):
        raw_items = data

    if not isinstance(raw_items, list):
        raise ValueError("JSON response does not contain an ID or track list")

    ids: list[str] = []
    for item in raw_items:
        if isinstance(item, str):
            pid = item.strip()
            if pid:
                ids.append(pid)
        elif isinstance(item, dict):
            raw_pid = item.get("id") or item.get("persistent_id") or item.get("persistentId")
            if raw_pid is None:
                continue
            pid = str(raw_pid).strip()
            if not pid:
                continue
            ids.append(pid)
            reason = item.get("reason") or item.get("why") or item.get("note")
            if isinstance(reason, str) and reason.strip() and pid not in reasons:
                reasons[pid] = reason.strip()

    if not ids:
        raise ValueError("no track IDs found in LLM response")
    return ids, reasons, playlist_title


def validate_smart_picks(
    raw_ids: Sequence[str],
    reasons: Mapping[str, str],
    library_tracks: Sequence[Track],
    *,
    size: int = DEFAULT_SIZE,
) -> tuple[list[Track], dict[str, str], dict[str, int]]:
    """Validate LLM-selected IDs against eligible library tracks and dedupe.

    Drops unknown IDs, disabled/disliked tracks, duplicate persistent_ids,
    and same-song duplicates (`song_key` + 3s duration), then caps to `size`
    (5..200).
    """
    cap = clamp_playlist_size(size)
    by_id: dict[str, Track] = {t.persistent_id: t for t in library_tracks}
    selected: list[Track] = []
    kept_reasons: dict[str, str] = {}
    seen_ids: set[str] = set()
    seen_songs: dict[tuple[str, str], list[Track]] = {}

    stats = {
        "requested": len(raw_ids),
        "kept": 0,
        "dropped_unknown": 0,
        "dropped_ineligible": 0,
        "dropped_dup_id": 0,
        "dropped_dup_song": 0,
        "dropped_over_cap": 0,
    }

    for pid in raw_ids:
        track = by_id.get(pid)
        if track is None:
            stats["dropped_unknown"] += 1
            continue
        if not (track.enabled and not track.disliked):
            stats["dropped_ineligible"] += 1
            continue
        if pid in seen_ids:
            stats["dropped_dup_id"] += 1
            continue
        skey = song_key(track)
        if skey is not None and any(
            _same_length(prev.duration_seconds, track.duration_seconds)
            for prev in seen_songs.get(skey, ())
        ):
            stats["dropped_dup_song"] += 1
            continue
        if len(selected) >= cap:
            stats["dropped_over_cap"] += 1
            continue

        seen_ids.add(pid)
        if skey is not None:
            seen_songs.setdefault(skey, []).append(track)
        selected.append(track)
        if pid in reasons and reasons[pid]:
            kept_reasons[pid] = reasons[pid]

    stats["kept"] = len(selected)
    return selected, kept_reasons, stats


def generate_with_gemini(
    tracks: Sequence[Track],
    *,
    theme: str | None = None,
    vibe_text: str | None = None,
    size: int = DEFAULT_SIZE,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    ai_dir: str | Path | None = None,
    api_key: str | None = None,
    model: str | None = None,
    http_post: HttpPost | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Generate and validate a Smart Vibe Playlist via Gemini API (Mode 1)."""
    key, _key_source, warnings = resolve_gemini_api_key(
        api_key, ai_dir=ai_dir, env=env
    )
    if not key:
        raise ValueError(
            "no Gemini API key found (set SETER_GEMINI_API_KEY / GEMINI_API_KEY, "
            "save <ai_dir>/gemini-api-key, or use `export-prompt` + `import`)."
        )

    candidates = select_candidates(
        tracks,
        theme=theme,
        vibe_text=vibe_text,
        ai_dir=ai_dir,
        max_candidates=max_candidates,
    )
    if not candidates:
        raise ValueError("no eligible tracks in library")

    prompt = build_smart_playlist_prompt(
        candidates, theme=theme, vibe_text=vibe_text, size=size
    )
    source_env = os.environ if env is None else env
    base_url = (source_env.get("SETER_GEMINI_BASE") or DEFAULT_GEMINI_BASE).rstrip("/")
    model_name = (
        model or source_env.get("SETER_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    ).strip()
    url = (
        f"{base_url}/v1beta/models/"
        f"{urllib.parse.quote(model_name, safe='')}:generateContent"
    )
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": key,
    }
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.4,
            },
        }
    ).encode("utf-8")

    poster = http_post or default_http_post
    try:
        status, resp_body = poster(url, headers, body)
    except Exception as exc:
        msg = str(exc).replace(key, "[REDACTED]")
        raise RuntimeError(f"Gemini request failed: {msg}") from None

    if status != 200:
        snippet = resp_body.strip().replace(key, "[REDACTED]")[:240]
        raise RuntimeError(f"Gemini API returned HTTP {status}: {snippet}")

    try:
        payload = json.loads(resp_body)
    except ValueError as exc:
        raise ValueError(f"Gemini returned invalid JSON envelope: {exc}") from None

    text = _extract_gemini_text(payload)
    raw_ids, reasons, llm_title = parse_llm_selection(text)
    selected, kept_reasons, stats = validate_smart_picks(
        raw_ids, reasons, tracks, size=size
    )
    if not selected:
        raise ValueError("Gemini selection contained zero valid eligible tracks")

    return {
        "tracks": selected,
        "ids": [t.persistent_id for t in selected],
        "reasons": kept_reasons,
        "stats": stats,
        "warnings": warnings,
        "playlist_title": llm_title or default_playlist_name(theme, vibe_text),
        "candidates_sent": len(candidates),
        "model": model_name,
    }


def format_smart_playlist_preview(
    tracks: Sequence[Track],
    reasons: Mapping[str, str],
    playlist_title: str,
    stats: Mapping[str, int] | None = None,
    *,
    show: int = 30,
) -> list[str]:
    lines = [
        f"Smart Vibe Playlist: {playlist_title} ({len(tracks)} songs; read-only preview)"
    ]
    cap = max(0, int(show))
    for idx, track in enumerate(tracks[:cap], start=1):
        artist = track.artist.strip() or "unknown artist"
        title = track.name.strip() or f"(untitled, id {track.persistent_id})"
        reason = reasons.get(track.persistent_id)
        suffix = f" — {reason}" if reason else ""
        lines.append(f"  {idx:>2}. {artist} - {title}{suffix}")
    if len(tracks) > cap:
        lines.append(f"  ... and {len(tracks) - cap} more")
    rt = runtime_summary(tracks, "Smart playlist")
    if rt is not None:
        lines.append(rt)
    if stats:
        dropped = []
        for key, label in (
            ("dropped_unknown", "unknown ID"),
            ("dropped_ineligible", "ineligible"),
            ("dropped_dup_id", "duplicate ID"),
            ("dropped_dup_song", "same-song dup"),
            ("dropped_over_cap", "over size cap"),
        ):
            val = int(stats.get(key) or 0)
            if val > 0:
                dropped.append(f"{val} {label}")
        if dropped:
            lines.append("Validation filtered: " + ", ".join(dropped) + ".")
    return lines


def _write_outputs(
    out: str | None,
    order_txt: str | None,
    payload: Mapping[str, Any],
) -> None:
    if out is not None:
        Path(out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if order_txt is not None:
        ids = payload.get("ids") or []
        Path(order_txt).write_text(
            "\n".join(ids) + ("\n" if ids else ""), encoding="utf-8"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.smart_playlists",
        description="Cloud-LLM Smart Vibe Playlists (Gemini API key or prompt export/import).",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("themes", help="list built-in vibe themes")

    p_gen = sub.add_parser("generate", help="generate playlist via Gemini API key")
    p_gen.add_argument("--library", required=True)
    p_gen.add_argument("--theme", choices=sorted(VIBE_THEMES), default=None)
    p_gen.add_argument("--vibe", default=None)
    p_gen.add_argument("--size", type=int, default=DEFAULT_SIZE)
    p_gen.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    p_gen.add_argument("--ai-dir", default=None)
    p_gen.add_argument("--api-key", default=None)
    p_gen.add_argument("--model", default=None)
    p_gen.add_argument("--playlist", default=None)
    p_gen.add_argument("--out", default=None)
    p_gen.add_argument("--order-txt", default=None)

    p_exp = sub.add_parser(
        "export-prompt", help="write zero-key prompt + candidate table"
    )
    p_exp.add_argument("--library", required=True)
    p_exp.add_argument("--theme", choices=sorted(VIBE_THEMES), default=None)
    p_exp.add_argument("--vibe", default=None)
    p_exp.add_argument("--size", type=int, default=DEFAULT_SIZE)
    p_exp.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    p_exp.add_argument("--ai-dir", default=None)
    p_exp.add_argument("--out", default=None)

    p_imp = sub.add_parser(
        "import", help="import and validate an LLM JSON reply into an order"
    )
    p_imp.add_argument("--library", required=True)
    p_imp.add_argument("--input", required=True, help="JSON reply file (or - for stdin)")
    p_imp.add_argument("--size", type=int, default=DEFAULT_SIZE)
    p_imp.add_argument("--playlist", default=None)
    p_imp.add_argument("--out", default=None)
    p_imp.add_argument("--order-txt", default=None)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)

    if args.cmd == "themes":
        for key, spec in VIBE_THEMES.items():
            print(f"{key:<12} {spec['label']}: {spec['description']}")
        return 0

    try:
        tracks = load_library(args.library)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.cmd == "export-prompt":
        candidates = select_candidates(
            tracks,
            theme=args.theme,
            vibe_text=args.vibe,
            ai_dir=args.ai_dir,
            max_candidates=args.max_candidates,
        )
        if not candidates:
            print("error: no eligible tracks in library", file=sys.stderr)
            return 1
        prompt = build_smart_playlist_prompt(
            candidates, theme=args.theme, vibe_text=args.vibe, size=args.size
        )
        if args.out is not None:
            Path(args.out).write_text(prompt, encoding="utf-8")
            print(
                f"Prompt exported ({len(candidates)} candidates) to {args.out}."
            )
        else:
            sys.stdout.write(prompt)
        return 0

    if args.cmd == "import":
        try:
            raw_text = (
                sys.stdin.read()
                if args.input == "-"
                else Path(args.input).read_text(encoding="utf-8")
            )
            raw_ids, reasons, llm_title = parse_llm_selection(raw_text)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        selected, kept_reasons, stats = validate_smart_picks(
            raw_ids, reasons, tracks, size=args.size
        )
        if not selected:
            print("error: zero valid eligible tracks in imported selection", file=sys.stderr)
            return 1
        playlist_name = args.playlist or llm_title or "SeTeR Smart Vibe"
        payload = {
            "command": "smart-playlist",
            "playlist": playlist_name,
            "ids": [t.persistent_id for t in selected],
            "reasons": kept_reasons,
            "stats": stats,
            "count": len(selected),
        }
        _write_outputs(args.out, args.order_txt, payload)
        for line in format_smart_playlist_preview(
            selected, kept_reasons, playlist_name, stats
        ):
            print(line)
        return 0

    if args.cmd == "generate":
        try:
            res = generate_with_gemini(
                tracks,
                theme=args.theme,
                vibe_text=args.vibe,
                size=args.size,
                max_candidates=args.max_candidates,
                ai_dir=args.ai_dir,
                api_key=args.api_key,
                model=args.model,
            )
        except (ValueError, RuntimeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        for warn in res["warnings"]:
            print(warn, file=sys.stderr)

        playlist_name = args.playlist or res["playlist_title"]
        payload = {
            "command": "smart-playlist",
            "playlist": playlist_name,
            "theme": args.theme,
            "vibe": args.vibe,
            "ids": res["ids"],
            "reasons": res["reasons"],
            "stats": res["stats"],
            "count": len(res["ids"]),
        }
        _write_outputs(args.out, args.order_txt, payload)
        for line in format_smart_playlist_preview(
            res["tracks"], res["reasons"], playlist_name, res["stats"]
        ):
            print(line)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
