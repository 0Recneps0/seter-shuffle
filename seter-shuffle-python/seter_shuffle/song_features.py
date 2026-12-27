"""Measured per-song audio features, fused with confidence.

Spencer's 2026-12-22 direction: the AI tagger guesses energy from
title/artist/genre text because it never hears the song and has no
measured numbers. He delegated the source pick ("pick the best two,
or use all three and average it"). The chosen architecture is NOT a
naive average:

1. RECCOBEATS lookup through existing Spotify matches. Key-free,
   Spotify-style panel (energy, valence, danceability, tempo,
   loudness, acousticness, instrumentalness, speechiness, liveness,
   key, mode). Live sample 2026-12-22: batch
   GET /v1/audio-features?ids=<spotify ids> returned 27/30 sampled
   library songs; the 3 misses return an empty content list, not an
   error. Calm sample mean energy 0.43, intense 0.64, with honest
   outliers (EVIL J0RDAN 0.36) that the second source exists to
   catch. Values are ReccoBeats estimates, not Spotify originals.
2. LOCAL ANALYSIS of Apple 30-second previews (iTunes Search API,
   key-free, about 20 calls/min, strict title/artist/duration
   match). Decoded with ffmpeg when present, else macOS afconvert,
   then measured with stdlib DSP: RMS loudness, crest, dynamic
   range, zero-crossing brightness, onset density, tempo by onset
   autocorrelation. Live sample 2026-12-22: 7/9 strict matches with
   previews (EVIL J0RDAN and On Sight correctly refused rather than
   matched to a wrong version); RMS ordered White Ferrari -20.0 dBFS
   up to SIRENS -8.0 dBFS. There is no Essentia/librosa/arousal-
   valence model in the core and none is faked: valence comes from
   ReccoBeats only, and the preview energy is a documented
   calibration of measured loudness/onset/brightness.
3. FULL FILES on Spencer's Mac use the same analyzer as previews.
   A decodable full file REPLACES the preview result in fusion at
   higher weight; it is not a third independent vote, because it is
   the same measurement of more audio.

ENERGY PROFILE (2026-12-22, Spencer's EVIL J0RDAN case: slow for
about 1:30, then high energy, ReccoBeats scalar 36, preview could
not strict-match). A single scalar hides slow-start/late-peak
songs, so local analysis also splits the decoded audio into 10s
windows and stores per-segment energies with timestamps. Only a
full file proves intro/outro/time-to-peak and earns slow_start /
late_peak flags. A 30s preview gets a labeled SNIPPET profile
(mean/peak inside the snippet, position in the song unknown) and
never claims intro energy. ReccoBeats stays scalar-only. The
full-file scalar Flow fuses is 65% duration-weighted mean segment
energy + 35% peak segment energy, so a slow intro cannot drag a
late-peak song down to its mean without the flag and the
intro/peak numbers showing in the prompt and data-quality.

Fusion rules:
- Every source is normalized to energy 0..100 and stored raw with
  provenance, fetched date and confidence. Per-source values are
  never thrown away.
- Fused energy is confidence-weighted (source base weight times
  confidence), never a plain average.
- Sources disagreeing by more than DISAGREE_GAP points are flagged
  and fused confidence is cut; the flag reaches the AI prompt and
  the data-quality report instead of being averaged into silence.
- Only measured sources can be stored. An AI/heuristic guess is
  refused as a source, and a lower-confidence re-fetch does not
  overwrite a higher-confidence stored measurement without force.

Fetching is explicit only (`fetch-features`, the fetch-overviews
pattern): a normal Flow run reads the on-disk cache and never
touches the network. Everything is fail-soft: a failed fetch leaves
the song with whatever it already had, which may be nothing, and
tagging then works exactly as before.

DEEZER PANEL SOURCE (adapted from Claude's 2026-12-23 patch,
reviewed before integration). Claude's parallel measured.py
blended Deezer bpm/gain into Flow energy with the gain sign
INVERTED: in the live sample gain correlates r=+0.83 with
ReccoBeats loudness (more negative = quieter, same direction as
loudness), while his measured energy correlated r=-0.41 with
ReccoBeats energy (White Ferrari read 81.6 against ReccoBeats
10). So Deezer here is PANEL-ONLY: strict-matched bpm and gain
are stored raw, shown in the prompt panel and data-quality, and
carry zero fusion weight and no energy vote, ever. Gain is shown
as deezer_gain_db, an integrated-loudness figure in the same
direction as ReccoBeats loudness (more negative = quieter); it
is not negated and not turned into energy. Deezer's
unauthenticated API is expected to end in January 2027, so
`fetch-features --source deezer` (explicit only, never part of
--source both) is a one-time backfill: cached data keeps
working after the API ends. A bulk run needs Spencer's approval
and should be chunked with --limit.

Standard library only. HTTP and subprocess decoding go through
injectable callables so tests never touch the network or a Mac.
"""


from __future__ import annotations

import json
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .features_deezer import (
    _DEEZER_FEAT,
    DeezerApiDeprecated,
    LookupFailed,
    deezer_lookup,
    deezer_preview_lookup,
    fetch_deezer,
)
from .features_dsp import (
    DecodeRunner,
    analyze_audio_file,
    analyze_pcm,
    decode_audio,
    default_decode_runner,
    energy_profile,
    preview_energy_from_metrics,
    profile_scalar_energy,
)
from .features_store import (
    CACHE_FORMAT,
    DEEZER_BASE,
    DISAGREE_GAP,
    ITUNES_BASE,
    LATE_PEAK_MIN_FRACTION,
    LATE_PEAK_MIN_PEAK,
    LATE_PEAK_MIN_TIME_S,
    PANEL_ONLY_SOURCES,
    PROFILE_INTRO_S,
    PROFILE_MEAN_WEIGHT,
    PROFILE_OUTRO_S,
    PROFILE_PEAK_WEIGHT,
    PROFILE_WINDOW_S,
    RECCOBEATS_BASE,
    SLOW_START_MAX_INTRO,
    SLOW_START_MIN_DURATION_S,
    SLOW_START_MIN_GAP,
    SLOW_START_MIN_PEAK,
    SLOW_START_MIN_PEAK_TIME_S,
    SOURCES,
    VOTING_SOURCES,
    _ITUNES_DELAY,
    _RECCO_BATCH,
    _RECCO_DELAY,
    _USER_AGENT,
    FeatureStore,
    FusedFeatures,
    HttpGet,
    HttpGetBytes,
    SourceFeature,
    _build_spotify_title_index,
    _clamp,
    _num,
    _today,
    default_http_get,
    default_http_get_bytes,
    fuse_sources,
    load_feature_entries_readonly,
    load_spotify_cache,
    load_spotify_cache_indexed,
    normalize_name,
    prioritize_tracks,
    spotify_id_for,
    strict_itunes_match,
)
from .tracks import Track

__all__ = [
    "CACHE_FORMAT",
    "DEEZER_BASE",
    "DISAGREE_GAP",
    "ITUNES_BASE",
    "LATE_PEAK_MIN_FRACTION",
    "LATE_PEAK_MIN_PEAK",
    "LATE_PEAK_MIN_TIME_S",
    "PANEL_ONLY_SOURCES",
    "PROFILE_INTRO_S",
    "PROFILE_MEAN_WEIGHT",
    "PROFILE_OUTRO_S",
    "PROFILE_PEAK_WEIGHT",
    "PROFILE_WINDOW_S",
    "RECCOBEATS_BASE",
    "SLOW_START_MAX_INTRO",
    "SLOW_START_MIN_DURATION_S",
    "SLOW_START_MIN_GAP",
    "SLOW_START_MIN_PEAK",
    "SLOW_START_MIN_PEAK_TIME_S",
    "SOURCES",
    "VOTING_SOURCES",
    "DecodeRunner",
    "DeezerApiDeprecated",
    "FeatureStore",
    "FusedFeatures",
    "HttpGet",
    "HttpGetBytes",
    "LookupFailed",
    "SourceFeature",
    "analyze_audio_file",
    "analyze_pcm",
    "decode_audio",
    "deezer_lookup",
    "deezer_preview_lookup",
    "default_decode_runner",
    "default_http_get",
    "default_http_get_bytes",
    "energy_profile",
    "fetch_deezer",
    "fetch_previews",
    "fetch_reccobeats",
    "fuse_sources",
    "load_feature_entries_readonly",
    "load_spotify_cache",
    "load_spotify_cache_indexed",
    "normalize_name",
    "preview_energy_from_metrics",
    "prioritize_tracks",
    "profile_scalar_energy",
    "spotify_id_for",
    "strict_itunes_match",
]


# ---------------------------------------------------------------------------
# Fetchers (explicit command only; never during a Flow run)
# ---------------------------------------------------------------------------

def fetch_reccobeats(
    tracks: Sequence[Track],
    store: FeatureStore,
    spotify_map: Mapping[tuple[str, str], str],
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    today: str | None = None,
    log: Callable[[str], None] | None = None,
    _title_index: Mapping[str, Sequence[tuple[frozenset[str], str]]] | None = None,
    progress: Callable[[int, int, str, str], None] | None = None,
) -> dict[str, int]:
    """Batch-fetch ReccoBeats features for tracks with a Spotify match.

    Flow-eligible, favorited, and most-played songs go first so capped
    runs maximize Flow impact. Skips songs already cached (unless
    refresh), songs with no Spotify match, and songs ReccoBeats does
    not know (empty content list, counted failed, retried next run).
    Never raises per song.
    """
    get = http_get or default_http_get
    doze = sleep or time.sleep
    stats = {
        "checked": 0, "cached": 0, "cached_hit": 0, "miss_cached": 0,
        "fetched": 0, "failed": 0, "no_match": 0, "skipped": 0,
    }
    title_index = (
        _title_index
        if _title_index is not None
        else (_build_spotify_title_index(spotify_map) if spotify_map else None)
    )
    id_memo: dict[tuple[str, str], str | None] = {}
    pending: list[tuple[Track, str]] = []
    for track in prioritize_tracks(tracks):
        stats["checked"] += 1
        if not refresh and store.has_source(track, "reccobeats"):
            stats["cached"] += 1
            stats["cached_hit"] += 1
            continue
        memo_key = (normalize_name(track.name), normalize_name(track.artist))
        if memo_key in id_memo:
            spotify_id = id_memo[memo_key]
        else:
            spotify_id = spotify_id_for(
                track, spotify_map, _title_index=title_index
            )
            id_memo[memo_key] = spotify_id
        if spotify_id is None:
            stats["no_match"] += 1
            continue
        if limit is not None and len(pending) >= limit:
            stats["skipped"] += 1
            continue
        pending.append((track, spotify_id))
    total_pending = len(pending)
    if log is not None:
        log(
            f"reccobeats: {total_pending} songs to fetch "
            f"({stats['cached']} cached, {stats['no_match']} no Spotify match; "
            "Flow-eligible/favorites/most-played first)"
        )
    done_count = 0
    for i in range(0, total_pending, _RECCO_BATCH):
        batch = pending[i : i + _RECCO_BATCH]
        ids = ",".join(sid for _t, sid in batch)
        url = f"{RECCOBEATS_BASE}/v1/audio-features?ids={ids}"
        try:
            status, body = get(url, {"User-Agent": _USER_AGENT,
                                     "Accept": "application/json"})
            content = json.loads(body).get("content", []) if status == 200 else []
        except Exception as exc:  # offline / bad JSON: whole batch misses
            if log is not None:
                log(f"reccobeats fetch failed for {len(batch)} songs: {exc}")
            content = []
        by_spotify: dict[str, Mapping] = {}
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict):
                href = str(item.get("href") or "")
                by_spotify[href.rstrip("/").rsplit("/", 1)[-1]] = item
        batch_fetched = 0
        batch_failed = 0
        for track, spotify_id in batch:
            done_count += 1
            raw = by_spotify.get(spotify_id)
            energy = _num(raw.get("energy")) if raw else None
            if raw is None or energy is None:
                stats["failed"] += 1
                batch_failed += 1
                if progress is not None:
                    progress(
                        done_count, total_pending,
                        f"{track.artist} - {track.name}", "missing",
                    )
                continue
            feature = SourceFeature(
                source="reccobeats",
                energy=_clamp(energy * 100),
                confidence=SOURCES["reccobeats"][1],
                fetched_at=_today(today),
                provenance={"spotify_id": spotify_id,
                            "reccobeats_id": raw.get("id"),
                            "isrc": raw.get("isrc")},
                raw={k: v for k, v in raw.items()
                     if k not in ("href", "id", "isrc")},
            )
            if store.put_source(track, feature, force=refresh):
                stats["fetched"] += 1
                batch_fetched += 1
                outcome = "fetched"
            else:
                stats["skipped"] += 1
                outcome = "skipped"
            if progress is not None:
                progress(
                    done_count, total_pending,
                    f"{track.artist} - {track.name}", outcome,
                )
        if log is not None:
            done = min(i + _RECCO_BATCH, total_pending)
            log(
                f"reccobeats [{done}/{total_pending}]: "
                f"+{batch_fetched} fetched, {batch_failed} missing "
                f"(total {stats['fetched']} fetched)"
            )
        if i + _RECCO_BATCH < total_pending:
            doze(_RECCO_DELAY)
    return stats


def fetch_previews(
    tracks: Sequence[Track],
    store: FeatureStore,
    http_get: HttpGet | None = None,
    http_get_bytes: HttpGetBytes | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    today: str | None = None,
    log: Callable[[str], None] | None = None,
    analyzer: Callable[[str | Path], "SourceFeature | None"] | None = None,
    deezer_fallback: bool = False,
    progress: Callable[[int, int, str, str], None] | None = None,
) -> dict[str, int]:
    """Fetch + analyze 30s previews (iTunes Search, optional Deezer fallback).

    One iTunes Search call per song at about 20/min, so this is the
    slow source: --limit caps attempted songs (not just successes,
    so a run of misses cannot turn a small cap into a marathon)
    for chunked backfills. Flow-eligible, favorited, and most-played
    songs go first so capped runs deliver the highest Flow impact. Strips `(feat. ...)`
    from the search query (strict matching still checks the full
    track title). Cached hits and fresh recorded 90-day misses are
    skipped in a single pass before any query is built (unless
    refresh); real misses are recorded for 90 days (never
    network/API errors). Stops after 3 consecutive search/HTTP
    failures so an offline or rate-limited run fails fast instead of
    hammering iTunes. Never raises per song.
    """
    get = http_get or default_http_get
    get_bytes = http_get_bytes or default_http_get_bytes
    doze = sleep or time.sleep
    checked_on = _today(today)
    stats = {
        "checked": 0, "cached": 0, "cached_hit": 0, "miss_cached": 0,
        "fetched": 0, "failed": 0, "no_match": 0, "skipped": 0,
        "misses_recorded": 0, "deezer_deprecated": 0,
    }
    ordered = prioritize_tracks(tracks)
    pending: list[Track] = []
    for track in ordered:
        stats["checked"] += 1
        if not track.artist.strip() or not track.name.strip():
            stats["skipped"] += 1
            continue
        if not refresh:
            if store.has_source(track, "apple_preview"):
                stats["cached"] += 1
                stats["cached_hit"] += 1
                continue
            if store.miss_active(track, "apple_preview", checked_on):
                stats["cached"] += 1
                stats["miss_cached"] += 1
                continue
        if limit is not None and len(pending) >= limit:
            stats["skipped"] += 1
            continue
        pending.append(track)
    to_try = len(pending)
    if log is not None:
        cached_now = stats["cached"]
        eta_min = max(1, round(to_try * _ITUNES_DELAY / 60)) if to_try else 0
        eta_note = f"~{eta_min} min at ~20/min; " if to_try else ""
        log(
            f"apple preview: {to_try} songs to check "
            f"({eta_note}{cached_now} already cached or fresh miss; "
            "Flow-eligible/favorites/most-played first)"
        )
    attempted = 0
    failures_in_a_row = 0
    first = True
    deezer_sunset = False
    for position, track in enumerate(pending):
        attempted += 1
        label = f"{track.artist} - {track.name}"
        if not first:
            doze(_ITUNES_DELAY)
        first = False
        search_failed = False
        search_name = " ".join(_DEEZER_FEAT.sub("", track.name).split()) or track.name
        try:
            query = urllib.parse.urlencode({
                "term": f"{track.artist} {search_name}",
                "media": "music", "entity": "song",
                "limit": 10, "country": "US",
            })
            status, body = get(
                f"{ITUNES_BASE}/search?{query}",
                {"User-Agent": _USER_AGENT, "Accept": "application/json"},
            )
            if status != 200:
                search_failed = True
                if log is not None:
                    log(f"preview search failed for {track.artist} - {track.name}: HTTP {status}")
                results = []
            else:
                parsed = json.loads(body)
                results = parsed.get("results", []) if isinstance(parsed, dict) else []
        except Exception as exc:
            search_failed = True
            if log is not None:
                log(f"preview search failed for {track.artist} - {track.name}: {exc}")
            results = []
        if search_failed:
            stats["failed"] += 1
            failures_in_a_row += 1
            if progress is not None:
                progress(position + 1, to_try, label, "failed")
            if failures_in_a_row >= 3:
                remaining = len(pending) - position - 1
                stats["skipped"] += remaining
                if log is not None:
                    log("preview fetch stopped after 3 failures in a row")
                break
            continue
        failures_in_a_row = 0
        match = strict_itunes_match(track, results if isinstance(results, list) else [])
        preview_url: str | None = None
        preview_ext = ".m4a"
        provenance: dict[str, object] = {}
        deezer_error = False
        if match is not None:
            preview_url = str(match["previewUrl"])
            provenance = {
                "preview_provider": "itunes",
                "itunes_track_id": match.get("trackId"),
                "collection": match.get("collectionName"),
                "genre": match.get("primaryGenreName"),
            }
        elif deezer_fallback and not deezer_sunset:
            try:
                dz_url, dz_prov = deezer_preview_lookup(
                    track, http_get=get, sleep=doze
                )
            except DeezerApiDeprecated as exc:
                deezer_sunset = True
                stats["deezer_deprecated"] = 1
                deezer_error = True
                dz_url, dz_prov = None, {}
                if log is not None:
                    log(
                        f"deezer preview fallback disabled for remainder of run "
                        f"({exc}); continuing with iTunes previews"
                    )
            except LookupFailed as exc:
                deezer_error = True
                dz_url, dz_prov = None, {}
                if log is not None:
                    log(
                        f"deezer preview fallback failed for "
                        f"{track.artist} - {track.name}: {exc}"
                    )
            if dz_url is not None:
                preview_url = dz_url
                preview_ext = ".mp3"
                provenance = dz_prov
        if preview_url is None:
            stats["no_match"] += 1
            if not deezer_error:
                store.put_miss(track, "apple_preview", checked_on, reason="no_match")
                stats["misses_recorded"] += 1
            if log is not None:
                log(
                    f"preview [{attempted}/{to_try}]: "
                    f"{track.artist} - {track.name} -> no strict match"
                )
            if progress is not None:
                progress(position + 1, to_try, label, "no_match")
            continue
        feature = None
        try:
            status, audio = get_bytes(preview_url, {"User-Agent": _USER_AGENT})
            if status == 200 and audio:
                with tempfile.TemporaryDirectory() as tmp:
                    preview_path = Path(tmp) / f"preview{preview_ext}"
                    preview_path.write_bytes(audio)
                    if analyzer is not None:
                        feature = analyzer(preview_path)
                    else:
                        feature = analyze_audio_file(
                            preview_path,
                            source="apple_preview",
                            provenance=provenance,
                            today=checked_on,
                        )
        except Exception as exc:
            if log is not None:
                log(f"preview fetch failed for {track.artist} - {track.name}: {exc}")
            feature = None
        if feature is None:
            stats["failed"] += 1
            if log is not None:
                log(
                    f"preview [{attempted}/{to_try}]: "
                    f"{track.artist} - {track.name} -> preview failed"
                )
            if progress is not None:
                progress(position + 1, to_try, label, "failed")
            continue
        if store.put_source(track, feature, force=refresh):
            stats["fetched"] += 1
            if log is not None:
                provider = str(provenance.get("preview_provider") or "itunes")
                energy_txt = (
                    f"{feature.energy:.0f}"
                    if feature.energy is not None
                    else "n/a"
                )
                log(
                    f"preview [{attempted}/{to_try}]: "
                    f"{track.artist} - {track.name} -> energy {energy_txt} "
                    f"({provider})"
                )
            if progress is not None:
                progress(position + 1, to_try, label, "fetched")
        else:
            stats["skipped"] += 1
            if progress is not None:
                progress(position + 1, to_try, label, "skipped")
    return stats
