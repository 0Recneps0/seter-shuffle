"""Deezer panel-only bpm/gain lookup and fetcher (zero energy vote).

Extracted from song_features.py; import from song_features for the
public facade.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.parse
from functools import lru_cache
from typing import Callable, Mapping, Sequence

from .features_store import (
    DEEZER_BASE,
    SOURCES,
    _DEEZER_DELAY,
    _DEEZER_UNVERIFIED_CONFIDENCE,
    _USER_AGENT,
    FeatureStore,
    HttpGet,
    SourceFeature,
    _num,
    _num_in_range,
    _today,
    artists_punctuated_match,
    default_http_get,
    normalize_name,
    prioritize_tracks,
    strip_benign_edition_tags,
)
from .tracks import Track

# ---------------------------------------------------------------------------
# Deezer panel source (explicit fetch only; panel-only, no energy vote)
# ---------------------------------------------------------------------------

_DEEZER_FEAT = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.|featuring)\s[^\)\]]*[\)\]]", re.I
)
_DEEZER_JOIN = re.compile(
    r"^\s*(?:,|&|x\s|feat\.?\s|ft\.\s|featuring\s|with\s)"
)
_DEEZER_BRACKET_RE = re.compile(r"\[([^\[\]]+)\]")
_DEEZER_TRAILING_DASH_RE = re.compile(r"\s+-\s+(.+)$")
_DEEZER_DEPRECATED_CODES = frozenset({100, 200, 300, 403, 410})
_DEEZER_DEPRECATED_MARKERS = (
    "deprecat",
    "sunset",
    "discontinu",
    "no longer",
    "oauth",
    "access token",
    "permission",
    "unauthenticated",
    "app_id",
)


class LookupFailed(Exception):
    """Network, quota or server trouble: NOT a miss, never cached."""


class DeezerApiDeprecated(LookupFailed):
    """Permanent API sunset / auth block (HTTP 403/410 or permanent error)."""


@lru_cache(maxsize=4096)
def _deezer_norm_cached(value: str) -> str:
    folded = (
        unicodedata.normalize("NFKC", value)
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .casefold()
    )
    return " ".join(folded.split())


def _deezer_norm(value: object) -> str | None:
    """Casefolded, whitespace-collapsed text, or None for non-strings.

    Punctuation is kept on purpose: this is the strict match, so
    "Song (Live)" and "Song" stay different titles and version
    markers must match exactly.
    """
    if not isinstance(value, str):
        return None
    return _deezer_norm_cached(value)


@lru_cache(maxsize=4096)
def _deezer_title_cached(value: str) -> str:
    norm = _DEEZER_FEAT.sub("", _deezer_norm_cached(value))
    norm = _DEEZER_BRACKET_RE.sub(r"(\1)", norm)
    norm = _DEEZER_TRAILING_DASH_RE.sub(r" (\1)", norm)
    return " ".join(norm.split())


def _deezer_title(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return _deezer_title_cached(value)


def _deezer_title_benign(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = strip_benign_edition_tags(value)
    return _deezer_title_cached(stripped)


def _deezer_artist_matches(mine: str, theirs: object) -> bool:
    mine_norm = _deezer_norm(mine)
    theirs_norm = _deezer_norm(theirs)
    if not mine_norm or not theirs_norm:
        return False
    # Deezer names the primary artist only: "A & B" may match "A",
    # but only when a joiner follows the prefix ("Band" must not
    # match "Bandcamp" or the reverse).
    return mine_norm == theirs_norm or (
        mine_norm.startswith(theirs_norm)
        and bool(_DEEZER_JOIN.match(mine_norm[len(theirs_norm):]))
    )


def _deezer_id(value: object) -> int | None:
    """A Deezer track id safe to put in a URL, or None.

    Only int-like values pass (int, integral float, digit string);
    anything else (path fragments, query strings, bools, null) is
    refused before it can reach a URL.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 < value < 10**19 else None
    if isinstance(value, float):
        return (
            int(value)
            if 0 < value < 10**19 and value.is_integer() else None
        )
    if isinstance(value, str):
        digits = value.strip()
        if digits.isdigit() and len(digits) <= 19:
            number = int(digits)
            return number if number > 0 else None
    return None


def _deezer_get(
    path: str, get: HttpGet, doze: Callable[[float], None]
) -> dict:
    """One Deezer API GET through the capped default_http_get path.

    Paces at least _DEEZER_DELAY before every request, retries
    quota (code 4) / busy (code 700) with backoff, treats code 800
    (no such data) as an empty answer, and raises LookupFailed for
    everything else that is not a usable answer. A LookupFailed is
    never a miss and is never cached as one.
    """
    for attempt in range(3):
        doze(_DEEZER_DELAY)
        try:
            status, body = get(
                f"{DEEZER_BASE}{path}",
                {"User-Agent": _USER_AGENT, "Accept": "application/json"},
            )
        except Exception as exc:
            raise LookupFailed(str(exc)) from exc
        if status in (403, 410):
            raise DeezerApiDeprecated(
                f"Deezer API deprecated/blocked (HTTP {status})"
            )
        if status != 200 or not isinstance(body, str):
            raise LookupFailed(f"HTTP {status}")
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise LookupFailed("unreadable Deezer response") from exc
        if not isinstance(data, dict):
            raise LookupFailed("unreadable Deezer response")
        error = data.get("error")
        if not error:
            return data
        if isinstance(error, dict):
            code = error.get("code")
            if isinstance(code, bool):
                code = None
            elif isinstance(code, str) and code.strip().isdigit():
                code = int(code.strip())
            if code == 800:  # no such data
                return {}
            if code in _DEEZER_DEPRECATED_CODES:
                raise DeezerApiDeprecated(
                    f"Deezer API deprecated/blocked (error {code})"
                )
            err_text = (
                f"{error.get('type') or ''} {error.get('message') or ''}"
            ).lower()
            if any(marker in err_text for marker in _DEEZER_DEPRECATED_MARKERS):
                raise DeezerApiDeprecated(
                    f"Deezer API deprecated/blocked ({error.get('message') or error.get('type') or code})"
                )
            if code not in (4, 700):  # 4 quota, 700 busy (sent with HTTP 200)
                raise LookupFailed(f"Deezer error {code}")
        else:
            err_text = str(error).lower()
            if any(marker in err_text for marker in _DEEZER_DEPRECATED_MARKERS):
                raise DeezerApiDeprecated(
                    f"Deezer API deprecated/blocked ({error})"
                )
            raise LookupFailed("Deezer error")
        doze(5.0 * (attempt + 1))
    raise LookupFailed("Deezer quota or busy")


def _deezer_candidates(
    track: Track, results: Sequence[object]
) -> list[dict]:
    """All strict matches in one search result list.

    Primary pass: normalized title equal after stripping a
    feat-parenthetical (with `[...]` and trailing ` - ...` aligned
    with `(...)`), artist exact or prefix-plus-joiner, and duration
    within 3s when both lengths are known.

    Fallback pass (only when primary finds nothing AND both
    durations are known within 3.0s): strips strictly benign
    edition/content tags and allows secondary punctuated artist
    matching. Non-string fields skip the item; they never crash.
    """
    wanted_title = _deezer_title(track.name)
    track_dur = _num(track.duration_seconds)
    candidates: list[dict] = []
    seen_ids: set[int] = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        deezer_id = _deezer_id(item.get("id"))
        if deezer_id is None or deezer_id in seen_ids:
            continue
        title = item.get("title")
        if not wanted_title or _deezer_title(title) != wanted_title:
            continue
        artist_obj = item.get("artist")
        artist = artist_obj.get("name") if isinstance(artist_obj, dict) else None
        if not _deezer_artist_matches(track.artist, artist):
            continue
        duration = _num_in_range(item.get("duration"), 0.1, 36000)
        if (
            track_dur
            and track_dur > 0
            and duration is not None
            and abs(duration - track_dur) > 3.0
        ):
            continue
        album_obj = item.get("album")
        album = album_obj.get("title") if isinstance(album_obj, dict) else None
        seen_ids.add(deezer_id)
        candidates.append({
            "deezer_id": deezer_id,
            "title": title,
            "artist": artist,
            "album": album if isinstance(album, str) and album.strip() else None,
            "duration": duration,
            "duration_verified": bool(track_dur and track_dur > 0 and duration),
            "matched_via_fallback": False,
        })
    if candidates or not track_dur or track_dur <= 0:
        return candidates

    wanted_benign = _deezer_title_benign(track.name)
    if not wanted_benign:
        return []
    for item in results:
        if not isinstance(item, dict):
            continue
        deezer_id = _deezer_id(item.get("id"))
        if deezer_id is None or deezer_id in seen_ids:
            continue
        title = item.get("title")
        if not isinstance(title, str) or _deezer_title_benign(title) != wanted_benign:
            continue
        artist_obj = item.get("artist")
        artist = artist_obj.get("name") if isinstance(artist_obj, dict) else None
        if not isinstance(artist, str):
            continue
        if not (
            _deezer_artist_matches(track.artist, artist)
            or artists_punctuated_match(track.artist, artist)
        ):
            continue
        duration = _num_in_range(item.get("duration"), 0.1, 36000)
        if duration is None or abs(duration - track_dur) > 3.0:
            continue
        album_obj = item.get("album")
        album = album_obj.get("title") if isinstance(album_obj, dict) else None
        seen_ids.add(deezer_id)
        candidates.append({
            "deezer_id": deezer_id,
            "title": title,
            "artist": artist,
            "album": album if isinstance(album, str) and album.strip() else None,
            "duration": duration,
            "duration_verified": True,
            "matched_via_fallback": True,
        })
    return candidates


def _deezer_materially_different(a: Mapping, b: Mapping) -> bool:
    """True when two candidate records disagree enough that picking
    either would be a guess: bpm more than 3% apart, or gain more
    than 1 dB apart. A null against a value is missing data, not a
    disagreement."""
    bpm_a, bpm_b = a.get("bpm"), b.get("bpm")
    if bpm_a is not None and bpm_b is not None:
        if abs(bpm_a - bpm_b) / min(bpm_a, bpm_b) > 0.03:
            return True
    gain_a, gain_b = a.get("gain"), b.get("gain")
    if gain_a is not None and gain_b is not None:
        if abs(gain_a - gain_b) > 1.0:
            return True
    return False


def deezer_lookup(
    track: Track,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    today: str | None = None,
) -> tuple[SourceFeature | None, str]:
    """Strict-match one track on Deezer. Returns (feature, reason).

    Reason is "hit", "no_match", "ambiguous" (strict candidates
    with materially different bpm/gain: refused rather than
    guessed) or "empty" (matched, but bpm and gain both null,
    which is a miss, not a hit). Raises LookupFailed on network,
    quota or malformed-response trouble.
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    artist_query = " ".join(track.artist.replace('"', " ").split())
    name_query = " ".join(
        _DEEZER_FEAT.sub("", track.name.replace('"', " ")).split()
    )
    queries = (
        f'artist:"{artist_query}" track:"{name_query}"',
        f"{artist_query} {name_query}",
    )
    candidates: list[dict] = []
    query_used = queries[-1]
    for query in queries:
        data = _deezer_get(
            f"/search?limit=10&q={urllib.parse.quote(query)}", get, doze
        )
        results = data.get("data", [])
        if not isinstance(results, list):
            raise LookupFailed("unreadable Deezer search results")
        candidates = _deezer_candidates(track, results)
        query_used = query
        if candidates:
            break
    if not candidates:
        return None, "no_match"
    # Prefer an album match when the library album is known, then
    # duration-verified candidates over unverified ones.
    if track.album and track.album.strip():
        wanted_album = normalize_name(track.album)
        album_matches = [
            c for c in candidates
            if c["album"] and normalize_name(c["album"]) == wanted_album
            and wanted_album
        ]
        if album_matches:
            candidates = album_matches
    verified = [c for c in candidates if c["duration_verified"]]
    if verified:
        candidates = verified
    records: list[dict] = []
    for candidate in candidates:
        full = _deezer_get(f"/track/{candidate['deezer_id']}", get, doze)
        # A full record naming a different title/artist is a
        # different recording; non-string fields are a miss for
        # this candidate, never a crash.
        full_title = full.get("title")
        via_fallback = bool(candidate.get("matched_via_fallback"))
        if full_title is not None:
            if via_fallback:
                if _deezer_title_benign(full_title) != _deezer_title_benign(track.name):
                    continue
            elif _deezer_title(full_title) != _deezer_title(track.name):
                continue
        full_artist_obj = full.get("artist")
        full_artist = (
            full_artist_obj.get("name")
            if isinstance(full_artist_obj, dict) else None
        )
        if full_artist is not None:
            artist_ok = _deezer_artist_matches(track.artist, full_artist) or (
                via_fallback
                and isinstance(full_artist, str)
                and artists_punctuated_match(track.artist, full_artist)
            )
            if not artist_ok:
                continue
        album_obj = full.get("album")
        album = album_obj.get("title") if isinstance(album_obj, dict) else None
        isrc = full.get("isrc")
        record = {
            **candidate,
            "bpm": _num_in_range(full.get("bpm"), 40, 250),
            "gain": _num_in_range(full.get("gain"), -40, 20),
            "isrc": isrc if isinstance(isrc, str) and isrc.strip() else None,
            "album": (
                album if isinstance(album, str) and album.strip()
                else candidate["album"]
            ),
            "duration": (
                _num_in_range(full.get("duration"), 0.1, 36000)
                or candidate["duration"]
            ),
        }
        if any(
            _deezer_materially_different(record, other) for other in records
        ):
            return None, "ambiguous"
        records.append(record)
    usable = [r for r in records if r["bpm"] is not None or r["gain"] is not None]
    if not usable:
        return None, "empty" if records else "no_match"
    # Candidates agree; prefer the most complete record, then the
    # closest duration, then search order.
    def preference(record: dict) -> tuple:
        completeness = (record["bpm"] is not None) + (record["gain"] is not None)
        duration_gap = (
            abs(record["duration"] - track.duration_seconds)
            if record["duration"] and track.duration_seconds else 9999.0
        )
        return (-completeness, duration_gap)

    chosen = min(usable, key=preference)
    verified_match = bool(chosen["duration_verified"])
    feature = SourceFeature(
        source="deezer",
        energy=None,  # panel-only: no energy vote, ever
        confidence=(
            SOURCES["deezer"][1] if verified_match
            else _DEEZER_UNVERIFIED_CONFIDENCE
        ),
        fetched_at=_today(today),
        provenance={
            "matched_title": chosen["title"],
            "matched_artist": chosen["artist"],
            "matched_album": chosen["album"],
            "query": query_used,
            "duration_verified": verified_match,
        },
        raw={
            "bpm": chosen["bpm"],
            "gain": chosen["gain"],
            "deezer_id": chosen["deezer_id"],
            "isrc": chosen["isrc"],
            "album": chosen["album"],
            "duration": chosen["duration"],
        },
    )
    return feature, "hit"


def deezer_preview_lookup(
    track: Track,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
) -> tuple[str | None, dict[str, object]]:
    """Strict-match a track on Deezer and return its HTTPS 30s preview URL.

    Reuses the exact same strict matching rules as `deezer_lookup`
    (title/version markers, artist prefix+joiner, duration within 3s,
    album match preferred). Returns (preview_url, provenance) on hit,
    or (None, {}) on no strict match / no preview. Raises LookupFailed
    on network, quota, or server errors (never cached as a miss).
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    artist_query = " ".join(track.artist.replace('"', " ").split())
    name_query = " ".join(
        _DEEZER_FEAT.sub("", track.name.replace('"', " ")).split()
    )
    queries = (
        f'artist:"{artist_query}" track:"{name_query}"',
        f"{artist_query} {name_query}",
    )
    candidates: list[dict] = []
    query_used = queries[-1]
    for query in queries:
        data = _deezer_get(
            f"/search?limit=10&q={urllib.parse.quote(query)}", get, doze
        )
        results = data.get("data", [])
        if not isinstance(results, list):
            raise LookupFailed("unreadable Deezer search results")
        candidates = _deezer_candidates(track, results)
        query_used = query
        if candidates:
            break
    if not candidates:
        return None, {}
    if track.album and track.album.strip():
        wanted_album = normalize_name(track.album)
        album_matches = [
            c for c in candidates
            if c["album"] and normalize_name(c["album"]) == wanted_album
            and wanted_album
        ]
        if album_matches:
            candidates = album_matches
    verified = [c for c in candidates if c["duration_verified"]]
    if verified:
        candidates = verified
    chosen = candidates[0]
    full = _deezer_get(f"/track/{chosen['deezer_id']}", get, doze)
    preview = full.get("preview")
    if not isinstance(preview, str) or not preview.startswith("https://"):
        return None, {}
    full_title = full.get("title")
    via_fallback = bool(chosen.get("matched_via_fallback"))
    if full_title is not None:
        if via_fallback:
            if _deezer_title_benign(full_title) != _deezer_title_benign(track.name):
                return None, {}
        elif _deezer_title(full_title) != _deezer_title(track.name):
            return None, {}
    full_artist_obj = full.get("artist")
    full_artist = (
        full_artist_obj.get("name")
        if isinstance(full_artist_obj, dict) else None
    )
    if full_artist is not None:
        artist_ok = _deezer_artist_matches(track.artist, full_artist) or (
            via_fallback
            and isinstance(full_artist, str)
            and artists_punctuated_match(track.artist, full_artist)
        )
        if not artist_ok:
            return None, {}
    return preview, {
        "preview_provider": "deezer",
        "deezer_id": chosen["deezer_id"],
        "album": chosen["album"],
        "query": query_used,
        "duration_verified": bool(chosen["duration_verified"]),
    }


def fetch_deezer(
    tracks: Sequence[Track],
    store: FeatureStore,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    today: str | None = None,
    log: Callable[[str], None] | None = None,
    progress: Callable[[int, int, str, str], None] | None = None,
) -> dict[str, int]:
    """Fetch Deezer bpm/gain panel data, explicit command only.

    Flow-eligible, favorited, and most-played songs go first, so a
    --limit chunk covers the songs Flow actually reaches. The limit
    caps attempted lookups (not just successes). Cached hits and
    fresh recorded misses are skipped in a single pass before any
    query is built unless refresh. A real miss (no strict match,
    ambiguous candidates, or bpm+gain both null) is recorded with a
    retry date; a LookupFailed is never recorded and three failures
    in a row stop the run. A DeezerApiDeprecated response (HTTP
    403/410 or permanent deprecation/auth code) stops immediately
    without recording misses or touching cached entries. Nothing
    here votes on energy: see the module docstring.
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    checked_on = _today(today)
    stats = {
        "checked": 0, "cached": 0, "cached_hit": 0, "miss_cached": 0,
        "fetched": 0, "failed": 0, "no_match": 0, "skipped": 0,
        "ambiguous": 0, "misses_recorded": 0, "deprecated": 0,
    }
    ordered = prioritize_tracks(tracks)
    pending: list[Track] = []
    for track in ordered:
        stats["checked"] += 1
        if not track.artist.strip() or not track.name.strip():
            stats["skipped"] += 1
            continue
        if not refresh:
            if store.has_source(track, "deezer"):
                stats["cached"] += 1
                stats["cached_hit"] += 1
                continue
            if store.miss_active(track, "deezer", checked_on):
                stats["cached"] += 1
                stats["miss_cached"] += 1
                continue
        if limit is not None and len(pending) >= limit:
            stats["skipped"] += 1
            continue
        pending.append(track)
    to_try = len(pending)
    if log is not None:
        log(
            f"deezer: {to_try} songs to check "
            "(panel-only, Flow-eligible/favorites/most-played first)"
        )
    attempted = 0
    failures_in_a_row = 0
    for position, track in enumerate(pending):
        attempted += 1
        label = f"{track.artist} - {track.name}"
        try:
            feature, reason = deezer_lookup(
                track, http_get=get, sleep=doze, today=checked_on
            )
        except DeezerApiDeprecated as exc:
            stats["deprecated"] = 1
            stats["failed"] += 1
            stats["skipped"] += len(pending) - position - 1
            if log is not None:
                log(
                    f"deezer API unavailable/deprecated ({exc}); "
                    "stopping Deezer lookups (cached entries preserved)"
                )
            if progress is not None:
                progress(position + 1, to_try, label, "deprecated")
            break
        except LookupFailed as exc:
            stats["failed"] += 1
            failures_in_a_row += 1
            if log is not None:
                log(
                    f"deezer lookup failed for {track.artist} - "
                    f"{track.name}: {exc}"
                )
            if progress is not None:
                progress(position + 1, to_try, label, "failed")
            if failures_in_a_row >= 3:
                stats["skipped"] += len(pending) - position - 1
                if log is not None:
                    log("deezer fetch stopped after 3 failures in a row")
                break
            continue
        failures_in_a_row = 0
        if feature is None:
            stats["no_match"] += 1
            if reason == "ambiguous":
                stats["ambiguous"] += 1
                if log is not None:
                    log(
                        f"deezer [{attempted}/{to_try}]: {track.artist} - "
                        f"{track.name} -> ambiguous (strict candidates "
                        "disagree on bpm/gain, refused)"
                    )
            elif log is not None:
                log(
                    f"deezer [{attempted}/{to_try}]: "
                    f"{track.artist} - {track.name} -> {reason}"
                )
            store.put_miss(track, "deezer", checked_on, reason=reason)
            stats["misses_recorded"] += 1
            if progress is not None:
                progress(position + 1, to_try, label, reason)
            continue
        if store.put_source(track, feature, force=refresh):
            stats["fetched"] += 1
            if log is not None:
                bpm = feature.raw.get("bpm")
                gain = feature.raw.get("gain")
                bpm_txt = f"{bpm:.0f}" if isinstance(bpm, (int, float)) else "n/a"
                gain_txt = f"{gain:.1f}" if isinstance(gain, (int, float)) else "n/a"
                log(
                    f"deezer [{attempted}/{to_try}]: {track.artist} - "
                    f"{track.name} -> bpm {bpm_txt}, gain {gain_txt} dB"
                )
            if progress is not None:
                progress(position + 1, to_try, label, "fetched")
        else:
            stats["skipped"] += 1
            if progress is not None:
                progress(position + 1, to_try, label, "skipped")
    return stats
