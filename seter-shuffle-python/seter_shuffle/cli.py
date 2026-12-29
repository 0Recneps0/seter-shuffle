"""Command line for the Python experimental core.

The CLI works only on files. It reads a library JSON dump, computes an
ordering, and writes that ordering to files the caller asks for. It
never opens Music, never edits the dump, and never writes a playlist
by itself: writing to Music is the bridge's job, and the runner only
calls the bridge after this step succeeds.

Commands:
  shuffle              Fisher-Yates shuffle + artist spacing, plus a
                       full-list spacing summary
  rediscover           Rediscover picks (does NOT record history),
                       each printed pick with the reason it scored
                       as it did, plus a full-list pick summary
  rediscover-preview   Same picks and reasons, printed, plus a
                       full-list pick summary, no files written
                       except --out
  flow                 Flow ordering (ordered IDs only; no Music write)
  flowPreview          Flow ordering printed with energy scores, plus a
                       full-list arc summary and runtime (the preview
                       list itself is capped at preview_show songs)
  ai-selftest          Check Apple's `fm` AI tagging works on this Mac
                       (writes only schema files; changes nothing else).
                       Turn AI on for Flow with --ai, SETER_AI=1, or by
                       creating ~/Documents/SeTeRShuffle/ai-enabled.
  fetch-features       Fetch measured song features (ReccoBeats via
                       Spotify matches + Apple 30s preview analysis,
                       key-free) into <ai dir>/song-features.json.
                       Confidence-fused per song; skips cached songs
                       and failures, never touches a playlist.
                       --limit caps attempted songs, --source picks
                       a source. --source deezer is explicit only
                       (never part of both): panel-only Deezer
                       bpm/gain, zero fusion weight, no energy
                       vote; a one-time backfill before Deezer's
                       unauthenticated API ends (expected Jan 2027),
                       chunked with --limit.
  fetch-overviews      Fetch song overviews (Wikipedia + MusicBrainz,
                       key-free) for library songs with no cached
                       .txt, into <ai dir>/song-overviews/. Vibe-first
                       notes the AI tagger reads as context, so it
                       judges energy and mood from what a song sounds
                       like. Skips cached songs, skips failures, never
                       touches a playlist; --limit caps the fetch.
  audit                Tag-coverage audit of a library dump (changes
                       nothing; tells a real BPM gap from a dump bug)
  data-quality         Per-song data confidence, subgenre/marker
                       coverage, before/after energy examples
                       (changes nothing)
  record-history       Append picked IDs to a Rediscover history file
                       (the runner calls this only after a successful
                       apply, so a failed apply never burns cooldown)
                       and print a one-line confirmation of what was
                       recorded
  library-manifest     Write a daily library manifest TSV
                       (persistent_id, artist, album, title), the
                       Python form of v2.6's daily manifest backup
  dedupe               Unique songs of a playlist dump, first
                       occurrence order (removes duplicate entries;
                       never invents or drops a distinct song)
  validate-order       Safety gate: check an order text file against
                       the library dump and (optionally) the order
                       JSON before the bridge ever runs. Refuses an
                       empty, duplicate, missing-ID, truncated, or
                       wrong-count order; never silently fixes one.
  validate-backup      Check a backup file is readable and well-formed
                       (duplicates allowed: a real playlist can hold
                       the same song twice; an empty file is valid:
                       it snapshots an empty playlist)

Common options:
  --library PATH       library JSON dump (required, except record-history)
  --out PATH           write {"command", "ids", ...} JSON here
  --order-txt PATH     write one persistent ID per line (bridge input)
  --seed N             replayable randomness (default: OS randomness)
  --size N             cap the output (shuffle / flow)
  --flow-shape SHAPE   Flow arc shape: arc, rise, fall, wave
                       (default arc; SETER_FLOW_SHAPE also sets it)
  --flow-skip-recent-days N
                       Flow: skip songs played within N days
                       (0-90, 0 = off; SETER_FLOW_SKIP_RECENT_DAYS
                       also sets it)
  --playlist NAME      playlist name recorded in --out (cosmetic here;
                       the bridge is what actually targets a playlist)
  --history PATH       Rediscover cooldown history (read-only for picks)
  --quiet              print nothing but errors

Exit codes: 0 on success, 2 on bad arguments / unreadable input,
1 on an empty result where a playlist was expected (the runner treats
an empty order as "do not touch the playlist").
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import random
import sys
from pathlib import Path
from typing import Any, Sequence

from .ai_tags import (
    FlowTagger,
    FmClient,
    TagCache,
    ai_enabled_by_environment,
    default_ai_dir,
    selftest,
)
from .audit import audit_library, format_audit
from .explain import (
    explain_flow_pick,
    explain_rediscover_pick,
    flow_arc_visualizer,
    load_flow_context_readonly,
)
from .features_store import (
    fuse_sources,
    load_feature_entries_readonly,
    load_spotify_cache_indexed,
    sources_from_entry,
)
from .flow import (
    FLOW_SHAPES,
    flow_arc_chart,
    flow_arc_summary,
    flow_energy,
    flow_runtime_summary,
    flow_target_energy,
    flow_transition_report,
    flow_variety_summary,
    genre_group,
    prepare_flow,
)
from .hygiene import format_hygiene_report, hygiene_report
from .manifest import write_library_manifest
from .presets import apply_preset_to_settings
from .progress import InlineProgressBar, format_skip_breakdown
from .rediscover import (
    load_rediscover_history,
    pick_rediscover,
    record_rediscover_history,
    rediscover_reason,
    rediscover_summary,
)
from .runtime import runtime_summary
from .settings import Settings
from .shuffle import shuffle_summary, shuffle_tracks
from .smart_playlists import (
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_SIZE as SMART_DEFAULT_SIZE,
    VIBE_THEMES,
    build_smart_playlist_prompt,
    default_playlist_name,
    format_smart_playlist_preview,
    gemini_bridge_status,
    generate_with_gemini,
    list_gemini_bridge_replies,
    mark_gemini_bridge_done,
    parse_llm_selection,
    read_clipboard_text,
    select_bridge_playlist_reply,
    select_candidates,
    send_prompt_to_gemini_bridge,
    theme_slug,
    validate_smart_picks,
)
from .snapshots import (
    diff_snapshots,
    format_snapshot_diff,
    format_snapshot_history,
    interactive_browse,
    load_snapshot_catalog,
    read_snapshot_ids,
    scan_snapshots,
)
from .song_data import (
    data_quality_report,
    disagreement_inspector_report,
    format_data_quality,
    format_disagreements,
)
from .song_features import (
    FeatureStore,
    fetch_deezer,
    fetch_previews,
    fetch_reccobeats,
)
from .song_overviews import OverviewStore, fetch_missing_overviews
from .tracks import Track, dump_now, load_library, split_duplicates
from .validate import validate_backup_file, validate_order_file


class _RunCache:
    """Per-CLI-invocation cache so library and feature stores load once."""

    def __init__(self) -> None:
        self.libraries: dict[tuple[str, bool], list[Track]] = {}
        self.feature_stores: dict[Path, FeatureStore] = {}
        self.overview_stores: dict[Path, OverviewStore] = {}
        self.spotify_caches: dict[
            Path,
            tuple[
                dict[tuple[str, str], str],
                dict[str, list[tuple[frozenset[str], str]]],
            ],
        ] = {}

    def get_library(
        self, path: str | Path, allow_duplicates: bool = False
    ) -> list[Track]:
        key = (str(Path(path)), bool(allow_duplicates))
        cached = self.libraries.get(key)
        if cached is None:
            cached = load_library(path, allow_duplicates=allow_duplicates)
            self.libraries[key] = cached
        return cached

    def get_feature_store(self, path: Path) -> FeatureStore:
        cached = self.feature_stores.get(path)
        if cached is None:
            cached = FeatureStore(path)
            self.feature_stores[path] = cached
        return cached

    def get_overview_store(self, path: Path) -> OverviewStore:
        cached = self.overview_stores.get(path)
        if cached is None:
            cached = OverviewStore(path)
            self.overview_stores[path] = cached
        return cached

    def get_spotify_cache(
        self, path: Path
    ) -> tuple[
        dict[tuple[str, str], str],
        dict[str, list[tuple[frozenset[str], str]]],
    ]:
        cached = self.spotify_caches.get(path)
        if cached is None:
            cached = load_spotify_cache_indexed(path)
            self.spotify_caches[path] = cached
        return cached


def _fm_bin() -> str:
    return os.environ.get("SETER_FM_BIN") or "fm"


def _rng(seed: int | None) -> random.Random:
    return random.Random(seed) if seed is not None else random.Random()


def _write_order_files(
    out: str | None, order_txt: str | None, payload: dict[str, Any]
) -> None:
    if out is not None:
        Path(out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if order_txt is not None:
        Path(order_txt).write_text(
            "\n".join(payload["ids"]) + ("\n" if payload["ids"] else ""),
            encoding="utf-8",
        )


def _preview_lines(
    tracks: list[Track],
    energies: list[int] | None,
    show: int,
    annotations: list[str] | None = None,
    why_lines: list[str] | None = None,
) -> list[str]:
    # A negative show used to slice from the end and then claim
    # more songs remained than exist; clamp it to showing none.
    # A blank artist or title used to print as "1.  - ", a pick
    # nobody could identify in the log; fall back to a label and,
    # for a missing title, the persistent ID, which is the one
    # handle a blank-tagged song still has.
    show = max(0, show)
    lines: list[str] = []
    for i, track in enumerate(tracks[:show]):
        notes: list[str] = []
        if energies is not None:
            notes.append(f"energy {energies[i]}")
        if annotations is not None and annotations[i]:
            notes.append(annotations[i])
        note = f" ({'; '.join(notes)})" if notes else ""
        artist = track.artist.strip() or "unknown artist"
        name = track.name.strip() or (
            f"(untitled, id {track.persistent_id})"
            if track.persistent_id
            else "(untitled)"
        )
        lines.append(f"{i + 1}. {artist} - {name}{note}")
        if why_lines is not None and i < len(why_lines) and why_lines[i]:
            lines.append(f"   {why_lines[i]}")
    if len(tracks) > show:
        lines.append(f"... and {len(tracks) - show} more")
    return lines


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--library", required=True, help="library JSON dump")
    parser.add_argument("--out", default=None, help="write result JSON here")
    parser.add_argument("--order-txt", default=None, help="write IDs, one per line")
    parser.add_argument("--seed", type=int, default=None, help="replayable randomness")
    parser.add_argument("--quiet", action="store_true")


def _add_settings(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--artist-spacing", type=int, default=None)
    parser.add_argument("--flow-size", type=int, default=None)
    parser.add_argument("--flow-pool-max", type=int, default=None)
    parser.add_argument(
        "--flow-shape", choices=list(FLOW_SHAPES), default=None,
        help="Flow arc shape: arc (45..90..40 rise then fall), rise "
        "(steady 40..90 climb), fall (steady 90..40 wind-down), wave "
        "(two peaks); default arc; SETER_FLOW_SHAPE also sets it",
    )
    parser.add_argument(
        "--flow-skip-recent-days", type=int, default=None,
        help="Flow: skip songs played within this many days (0-90, "
        "0 = off, default; SETER_FLOW_SKIP_RECENT_DAYS also sets it)",
    )
    parser.add_argument("--rediscover-min", type=int, default=None)
    parser.add_argument("--rediscover-max", type=int, default=None)
    parser.add_argument("--stale-days", type=int, default=None)
    parser.add_argument("--max-per-artist", type=int, default=None)
    parser.add_argument("--cooldown-days", type=int, default=None)
    parser.add_argument(
        "--split-collabs", action=argparse.BooleanOptionalAction, default=None,
        help='count "A & B" / "A, B" / "A x B" as artist "A" for spacing and caps',
    )
    parser.add_argument(
        "--featuring-same-artist", action=argparse.BooleanOptionalAction,
        default=None,
        help='"Artist feat. X" / "Artist (ft. X)" counts as the same artist '
        "for spacing and caps (default: on; SETER_FEATURING_SAME_ARTIST "
        "also sets it)",
    )
    parser.add_argument(
        "--ai", action=argparse.BooleanOptionalAction, default=None,
        help="Flow: tag songs with Apple's on-device `fm` model (default: off; "
        "SETER_AI=1 or an ai-enabled marker file also turns it on)",
    )
    parser.add_argument("--ai-blend", type=float, default=None,
                        help="weight of the AI energy vs the heuristic, 0..1")
    parser.add_argument("--ai-mood-cost", type=int, default=None,
                        help="extra Flow walk cost for an unrelated mood, 0 = off")
    parser.add_argument("--ai-batch-size", type=int, default=None)
    parser.add_argument(
        "--ai-overviews", action=argparse.BooleanOptionalAction, default=None,
        help="Flow: send a song's cached overview .txt to the tagger as "
        "vibe context (default: on; SETER_AI_OVERVIEWS also sets it; "
        "--no-ai-overviews tags from metadata alone)",
    )
    parser.add_argument("--ai-dir", default=None,
                        help="folder for the AI tag cache and schemas "
                        "(default: ~/Documents/SeTeRShuffle, or SETER_AI_DIR)")


def _env_flag(name: str) -> bool | None:
    value = os.environ.get(name, "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    return None


def _env_int(name: str, lo: int, hi: int, default: int) -> int:
    """An integer setting from the environment: garbage reads as the
    default, out of range clamps into [lo, hi]. A missing env var
    is the default, so callers stay on Settings defaults unless
    the user set something."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(lo, min(hi, value))


def _env_float(name: str, lo: float, hi: float, default: float) -> float:
    """A float setting from the environment: same rule as _env_int."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(lo, min(hi, value))


def _env_shape(name: str, default: str) -> str:
    """A Flow shape from the environment: garbage reads as the default."""
    raw = os.environ.get(name, "").strip().lower()
    return raw if raw in FLOW_SHAPES else default


def _settings_from(args: argparse.Namespace) -> Settings:
    base = Settings()
    overrides: dict[str, Any] = {}
    # Explicit CLI flags win; otherwise an env var sets the value
    # (garbage reads as the Settings default, out of range clamps
    # into range — see _env_int / _env_float); otherwise the
    # Settings default stands. The menu Options submenu persists
    # these same values in files under the settings dir and
    # run.sh's loader exports them into the env at startup, so
    # menu, direct commands, and the daily run all agree.
    mapping = {
        "artist_spacing": (
            args.artist_spacing
            if getattr(args, "artist_spacing", None) is not None
            else _env_int("SETER_ARTIST_SPACING", 1, 5, base.artist_spacing)
        ),
        "flow_size": (
            args.flow_size
            if getattr(args, "flow_size", None) is not None
            else _env_int("SETER_FLOW_SIZE", 10, 200, base.flow_size)
        ),
        "flow_pool_max": (
            args.flow_pool_max
            if getattr(args, "flow_pool_max", None) is not None
            else _env_int("SETER_FLOW_POOL_MAX", 0, 1000, base.flow_pool_max)
        ),
        "flow_shape": (
            args.flow_shape
            if getattr(args, "flow_shape", None) is not None
            else _env_shape("SETER_FLOW_SHAPE", base.flow_shape)
        ),
        "flow_skip_recent_days": (
            args.flow_skip_recent_days
            if getattr(args, "flow_skip_recent_days", None) is not None
            else _env_int(
                "SETER_FLOW_SKIP_RECENT_DAYS", 0, 90,
                base.flow_skip_recent_days,
            )
        ),
        "rediscover_min": (
            args.rediscover_min
            if getattr(args, "rediscover_min", None) is not None
            else _env_int("SETER_REDISCOVER_SIZE", 5, 500, base.rediscover_min)
        ),
        "rediscover_max": (
            args.rediscover_max
            if getattr(args, "rediscover_max", None) is not None
            else _env_int("SETER_REDISCOVER_MAX", 5, 1000, base.rediscover_max)
        ),
        "stale_days": (
            args.stale_days
            if getattr(args, "stale_days", None) is not None
            else _env_int(
                "SETER_REDISCOVER_STALE_DAYS", 7, 365, base.stale_days
            )
        ),
        "rediscover_max_per_artist": (
            args.max_per_artist
            if getattr(args, "max_per_artist", None) is not None
            else _env_int(
                "SETER_REDISCOVER_MAX_PER_ARTIST",
                0,
                10,
                base.rediscover_max_per_artist,
            )
        ),
        "rediscover_cooldown_days": (
            args.cooldown_days
            if getattr(args, "cooldown_days", None) is not None
            else _env_int(
                "SETER_REDISCOVER_COOLDOWN_DAYS",
                0,
                90,
                base.rediscover_cooldown_days,
            )
        ),
        "split_collabs": (
            args.split_collabs
            if getattr(args, "split_collabs", None) is not None
            else _env_flag("SETER_SPLIT_COLLABS")
        ),
        "featuring_is_same_artist": (
            args.featuring_same_artist
            if getattr(args, "featuring_same_artist", None) is not None
            else _env_flag("SETER_FEATURING_SAME_ARTIST")
        ),
        "ai_enabled": (
            args.ai
            if getattr(args, "ai", None) is not None
            else ai_enabled_by_environment()
        ),
        "ai_blend": (
            args.ai_blend
            if getattr(args, "ai_blend", None) is not None
            else _env_float("SETER_AI_BLEND", 0.0, 1.0, base.ai_blend)
        ),
        "ai_mood_cost": (
            args.ai_mood_cost
            if getattr(args, "ai_mood_cost", None) is not None
            else _env_int("SETER_AI_MOOD_COST", 0, 10, base.ai_mood_cost)
        ),
        "ai_batch_size": (
            args.ai_batch_size
            if getattr(args, "ai_batch_size", None) is not None
            else _env_int("SETER_AI_BATCH_SIZE", 1, 50, base.ai_batch_size)
        ),
        "ai_overviews": (
            args.ai_overviews
            if getattr(args, "ai_overviews", None) is not None
            else _env_flag("SETER_AI_OVERVIEWS")
        ),
    }
    for key, value in mapping.items():
        if value is not None:
            overrides[key] = value
    return Settings(**{**base.__dict__, **overrides})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seter_shuffle", description="SeTeR Shuffle Python experimental core"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("shuffle", help="shuffle a track list")
    _add_common(p)
    _add_settings(p)
    p.add_argument("--size", type=int, default=None, help="cap the output")
    p.add_argument("--playlist", default=None)
    # Only for one-playlist shuffles: a playlist dump repeats an ID
    # for each duplicate playlist entry, and those entries must be
    # preserved as positions. A whole-library shuffle must NOT pass
    # this: in a library dump one ID is one song, so a repeat there
    # is a dump error and must still fail closed. run.sh passes this
    # flag only when it dumped one playlist, never for the library.
    p.add_argument("--allow-duplicates", action="store_true")

    p = sub.add_parser(
        "shuffle-preview", aliases=["shufflePreview"],
        help="Shuffle ordering printed, nothing applied",
    )
    _add_common(p)
    _add_settings(p)
    p.add_argument("--size", type=int, default=None, help="cap the output")
    p.add_argument("--playlist", default=None)
    # Same rule as shuffle (see above): only a one-playlist dump
    # may repeat an ID.
    p.add_argument("--allow-duplicates", action="store_true")

    p = sub.add_parser("rediscover", help="Rediscover picks (no history write)")
    _add_common(p)
    _add_settings(p)
    p.add_argument("--history", default=None, help="cooldown history TSV")
    p.add_argument("--playlist", default="SeTeR Rediscover")

    p = sub.add_parser(
        "rediscover-preview", help="Rediscover picks, printed, nothing applied"
    )
    _add_common(p)
    _add_settings(p)
    p.add_argument("--history", default=None, help="cooldown history TSV")
    p.add_argument("--playlist", default="SeTeR Rediscover")
    p.add_argument("--why", action="store_true",
                   help="explain weight and cooldown factors for each pick")

    p = sub.add_parser(
        "ai-selftest",
        help="check that `fm` AI tagging works on this Mac (changes nothing)",
    )
    p.add_argument("--ai-dir", default=None, help="folder for the schema files")

    p = sub.add_parser(
        "fetch-overviews",
        help="fetch song overviews for songs with no cached .txt "
        "(Wikipedia + MusicBrainz, key-free; writes only .txt files)",
    )
    _add_common(p)
    p.add_argument("--ai-dir", default=None,
                   help="folder for the song-overviews cache "
                   "(default: ~/Documents/SeTeRShuffle, or SETER_AI_DIR)")
    p.add_argument("--limit", type=int, default=None,
                   help="fetch at most N songs this run (default: no cap)")

    p = sub.add_parser(
        "fetch-features",
        help="fetch measured song features (ReccoBeats + Apple preview "
        "analysis, or panel-only Deezer bpm/gain with --source deezer; "
        "key-free; writes only song-features.json)",
    )
    _add_common(p)
    p.add_argument("--ai-dir", default=None,
                   help="folder for song-features.json "
                   "(default: ~/Documents/SeTeRShuffle, or SETER_AI_DIR)")
    p.add_argument("--limit", type=int, default=None,
                   help="fetch at most N songs per source this run")
    p.add_argument("--source",
                   choices=["both", "reccobeats", "preview", "deezer"],
                   default="both",
                   help="which measured source to fetch (deezer is "
                   "explicit only and never part of both)")
    p.add_argument("--spotify-cache", default=None,
                   help="spotify-mirror track-cache.json for ReccoBeats "
                   "matching (default: <ai dir>/spotify-track-cache.json "
                   "when present)")
    p.add_argument("--refresh", action="store_true",
                   help="re-fetch songs that already have cached features")

    p = sub.add_parser(
        "fetch-data",
        help="unified fetch for measured features and song overviews "
        "(key-free; read-only for Music)",
    )
    _add_common(p)
    p.add_argument("--ai-dir", default=None,
                   help="folder for caches (default: ~/Documents/SeTeRShuffle, or SETER_AI_DIR)")
    p.add_argument("--limit", type=int, default=None,
                   help="fetch at most N songs per source this run")
    p.add_argument(
        "--source",
        choices=[
            "recommended",
            "all",
            "features",
            "reccobeats",
            "preview",
            "deezer",
            "overviews",
        ],
        default="recommended",
        help="recommended = ReccoBeats + Apple previews + overviews; "
        "all adds Deezer panel; features = ReccoBeats + previews",
    )
    p.add_argument("--spotify-cache", default=None,
                   help="spotify-mirror track-cache.json for ReccoBeats")
    p.add_argument("--refresh", action="store_true",
                   help="re-fetch songs that already have cached features")

    p = sub.add_parser("flow", help="Flow ordering (IDs only)")
    _add_common(p)
    _add_settings(p)
    p.add_argument("--size", type=int, default=None, help="cap the output")
    p.add_argument("--playlist", default="SeTeR Flow")
    p.add_argument("--preset", default=None,
                   help="apply a Flow preset in memory (does not modify disk options)")

    p = sub.add_parser(
        "flowPreview", aliases=["flow-preview"],
        help="Flow ordering printed with energy scores",
    )
    _add_common(p)
    _add_settings(p)
    p.add_argument("--size", type=int, default=None, help="cap the output")
    p.add_argument("--playlist", default="SeTeR Flow")
    p.add_argument("--preset", default=None,
                   help="apply a Flow preset in memory (does not modify disk options)")
    p.add_argument("--why", action="store_true",
                   help="show per-song energy/mood explanation and annotated arc visualizer")

    p = sub.add_parser(
        "dedupe",
        help="unique songs of a playlist dump, first occurrence order",
    )
    _add_common(p)
    _add_settings(p)
    p.add_argument("--playlist", default=None)
    p.add_argument(
        "--match",
        choices=["id", "song"],
        default="song",
        help="what counts as a duplicate: 'song' (default) = same track ID, or "
        "same artist + title (and length, when known); 'id' = same track ID only",
    )

    p = sub.add_parser(
        "dedupe-positions",
        help="1-based dump positions of duplicate entries, strictly "
        "descending, for in-place dedupe (v3.0.9): same rule as dedupe, "
        "but positions instead of an order",
    )
    p.add_argument("--library", required=True, help="library JSON dump")
    p.add_argument("--out", required=True, help="positions file to write")
    p.add_argument(
        "--match",
        choices=["id", "song"],
        default="song",
        help="what counts as a duplicate (same choices as dedupe)",
    )

    p = sub.add_parser(
        "audit", help="tag-coverage audit of a library dump (changes nothing)"
    )
    p.add_argument("--library", required=True, help="library JSON dump")
    p.add_argument("--out", default=None, help="write audit JSON here")
    p.add_argument("--top-genres", type=int, default=20)

    p = sub.add_parser(
        "data-quality",
        help="per-song data confidence + subgenre/marker coverage "
        "(changes nothing)",
    )
    p.add_argument("--library", required=True, help="library JSON dump")
    p.add_argument("--out", default=None, help="write report JSON here")
    p.add_argument("--examples", type=int, default=10,
                   help="before/after examples to show (default 10)")
    p.add_argument("--ai-dir", default=None,
                   help="folder holding song-features.json for feature "
                   "coverage (default: ~/Documents/SeTeRShuffle)")
    p.add_argument("--disagreements", action="store_true",
                   help="inspect every song whose voting sources disagree "
                   "by >25 energy points, side-by-side across ReccoBeats, "
                   "preview, local file, and Deezer (read-only)")
    p.add_argument("--quiet", action="store_true")

    p = sub.add_parser(
        "hygiene",
        help="read-only duplicate and metadata hygiene advisor",
    )
    p.add_argument("--library", required=True, help="library JSON dump")
    p.add_argument("--out", default=None, help="write report JSON here")
    p.add_argument("--examples", type=int, default=10,
                   help="max examples per section (default 10)")
    p.add_argument("--color", action="store_true", help="enable ANSI colors")
    p.add_argument("--quiet", action="store_true")

    snap_common = argparse.ArgumentParser(add_help=False)
    snap_common.add_argument("--state-dir", default=argparse.SUPPRESS)
    snap_common.add_argument("--backup-dir", default=argparse.SUPPRESS)
    snap_common.add_argument("--library", default=argparse.SUPPRESS)
    snap_common.add_argument("--color", action="store_true", default=argparse.SUPPRESS)

    p = sub.add_parser(
        "snapshots",
        help="read-only snapshot history browser",
    )
    p.add_argument("--state-dir", default=None)
    p.add_argument("--backup-dir", default=None)
    p.add_argument("--library", default=None)
    p.add_argument("--playlist", default=None)
    p.add_argument("--json", action="store_true")
    p.add_argument("--color", action="store_true")
    snap_sub = p.add_subparsers(dest="snap_cmd")
    p_slist = snap_sub.add_parser("list", parents=[snap_common], help="list snapshots")
    p_slist.add_argument("--playlist", default=argparse.SUPPRESS)
    p_slist.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_sdiff = snap_sub.add_parser("diff", parents=[snap_common], help="diff two snapshots")
    p_sdiff.add_argument("older", help="older snapshot file path")
    p_sdiff.add_argument("newer", help="newer snapshot file path")
    p_sdiff.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    snap_sub.add_parser("browse", parents=[snap_common], help="interactive snapshot browser")

    p = sub.add_parser(
        "smart-playlist",
        help="Cloud-LLM Smart Vibe Playlists (preview/export/import; never edits Music)",
    )
    sp_sub = p.add_subparsers(dest="sp_cmd", required=True)
    sp_sub.add_parser("themes", help="list built-in vibe themes")
    sp_sub.add_parser(
        "bridge-status",
        help="check local gemini-antigravity-bridge availability (no secrets)",
    )
    p_sp_send = sp_sub.add_parser(
        "send-bridge",
        help="send zero-key prompt to connected Gemini app inbox",
    )
    p_sp_send.add_argument("--library", required=True)
    p_sp_send.add_argument("--theme", choices=sorted(VIBE_THEMES), default=None)
    p_sp_send.add_argument("--vibe", default=None)
    p_sp_send.add_argument("--size", type=int, default=SMART_DEFAULT_SIZE)
    p_sp_send.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    p_sp_send.add_argument("--ai-dir", default=None)
    p_sp_send.add_argument("--no-notify", action="store_true")
    p_sp_send.add_argument("--out", default=None)

    p_sp_ib = sp_sub.add_parser(
        "import-bridge",
        help="import playlist JSON reply from connected Gemini app inbox",
    )
    p_sp_ib.add_argument("--library", required=True)
    p_sp_ib.add_argument("--id", dest="item_id", default=None)
    p_sp_ib.add_argument("--theme", choices=sorted(VIBE_THEMES), default=None)
    p_sp_ib.add_argument("--size", type=int, default=SMART_DEFAULT_SIZE)
    p_sp_ib.add_argument("--playlist", default=None)
    p_sp_ib.add_argument("--mark-done", action="store_true")
    p_sp_ib.add_argument("--out", default=None)
    p_sp_ib.add_argument("--order-txt", default=None)

    p_sp_gen = sp_sub.add_parser(
        "generate", help="generate playlist via optional Gemini API key"
    )
    p_sp_gen.add_argument("--library", required=True)
    p_sp_gen.add_argument("--theme", choices=sorted(VIBE_THEMES), default=None)
    p_sp_gen.add_argument("--vibe", default=None)
    p_sp_gen.add_argument("--size", type=int, default=SMART_DEFAULT_SIZE)
    p_sp_gen.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    p_sp_gen.add_argument("--ai-dir", default=None)
    p_sp_gen.add_argument("--api-key", dest="gemini_token", default=None)
    p_sp_gen.add_argument("--model", default=None)
    p_sp_gen.add_argument("--playlist", default=None)
    p_sp_gen.add_argument("--out", default=None)
    p_sp_gen.add_argument("--order-txt", default=None)

    p_sp_exp = sp_sub.add_parser("export-prompt", help="write zero-key prompt + table")
    p_sp_exp.add_argument("--library", required=True)
    p_sp_exp.add_argument("--theme", choices=sorted(VIBE_THEMES), default=None)
    p_sp_exp.add_argument("--vibe", default=None)
    p_sp_exp.add_argument("--size", type=int, default=SMART_DEFAULT_SIZE)
    p_sp_exp.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    p_sp_exp.add_argument("--ai-dir", default=None)
    p_sp_exp.add_argument("--out", default=None)

    p_sp_imp = sp_sub.add_parser(
        "import",
        help="import & validate LLM JSON reply (file, stdin '-', or --clipboard)",
    )
    p_sp_imp.add_argument("--library", required=True)
    p_sp_imp.add_argument("--input", default=None)
    p_sp_imp.add_argument("--clipboard", action="store_true")
    p_sp_imp.add_argument("--size", type=int, default=SMART_DEFAULT_SIZE)
    p_sp_imp.add_argument("--playlist", default=None)
    p_sp_imp.add_argument("--out", default=None)
    p_sp_imp.add_argument("--order-txt", default=None)

    p = sub.add_parser(
        "validate-order",
        help="safety gate: validate an order file before any bridge write",
    )
    p.add_argument("--library", required=True, help="library JSON dump")
    p.add_argument("--order-txt", required=True, help="one ID per line")
    p.add_argument("--order-json", default=None, help="order JSON to agree with")
    p.add_argument(
        "--mode",
        default=None,
        choices=["shuffle", "shuffle-size", "flow", "rediscover", "dedupe"],
    )
    p.add_argument("--expected-count", type=int, default=None)
    p.add_argument(
        "--dedupe-match",
        choices=["id", "song"],
        default="song",
        help="for --mode dedupe: the match rule the order was computed with",
    )

    p = sub.add_parser(
        "validate-backup",
        help="check a backup file is readable and well-formed",
    )
    p.add_argument("--backup", required=True, help="backup file to check")

    p = sub.add_parser(
        "library-manifest",
        help="write a daily library manifest TSV from a library dump",
    )
    p.add_argument("--library", required=True, help="library JSON dump")
    p.add_argument("--out", required=True, help="manifest TSV to write")

    p = sub.add_parser(
        "record-history",
        help="append picked IDs to a Rediscover history file (after apply)",
    )
    p.add_argument("--history", required=True, help="cooldown history TSV")
    p.add_argument("--ids-file", required=True, help="file with one ID per line")
    p.add_argument("--cooldown-days", type=int, default=14)
    p.add_argument("--today", default=None, help="YYYY-MM-DD (tests only)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cache = _RunCache()
    try:
        return _run(args, cache)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _supports_kwarg(fn: Any, name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
    return name in sig.parameters


def _deezer_sunset_hint() -> str:
    return (
        "Hint: Deezer's unauthenticated API returned a deprecated/blocked response; "
        "existing cached Deezer BPM/gain entries remain intact. "
        "Use ReccoBeats, Apple previews, or local files instead."
    )


def _run_feature_fetches(
    tracks: list[Track],
    ai_dir: Path,
    cache: _RunCache,
    *,
    sources: Sequence[str],
    limit: int | None,
    spotify_cache: str | None,
    refresh: bool,
    quiet: bool,
) -> tuple[int, int]:
    store = cache.get_feature_store(ai_dir / "song-features.json")
    fetched_total = 0
    misses_recorded = 0
    dirty = False
    unsaved = 0
    saved_updates = 0
    checkpoint_every = 10

    def _checkpoint() -> None:
        nonlocal dirty, unsaved, saved_updates
        dirty = True
        unsaved += 1
        if unsaved >= checkpoint_every:
            store.save()
            saved_updates += unsaved
            unsaved = 0
            if not quiet:
                print(
                    f"checkpoint: saved {saved_updates} updates to "
                    f"{ai_dir / 'song-features.json'}",
                    file=sys.stderr,
                    flush=True,
                )

    orig_put_source = store.put_source
    orig_put_miss = store.put_miss

    def _put_source(*a: Any, **kw: Any) -> bool:
        stored = orig_put_source(*a, **kw)
        if stored:
            _checkpoint()
        return stored

    def _put_miss(*a: Any, **kw: Any) -> str:
        retry_after = orig_put_miss(*a, **kw)
        _checkpoint()
        return retry_after

    store.put_source = _put_source  # type: ignore[method-assign]
    store.put_miss = _put_miss  # type: ignore[method-assign]
    log_fn = (lambda message: None) if quiet else (
        lambda message: print(message, file=sys.stderr, flush=True)
    )
    deezer_sunset_seen = False

    try:
        if "reccobeats" in sources:
            cache_path = (
                Path(spotify_cache) if spotify_cache
                else ai_dir / "spotify-track-cache.json"
            )
            spotify_map, title_index = cache.get_spotify_cache(cache_path)
            if spotify_map:
                bar = None if quiet else InlineProgressBar("ReccoBeats", 0, stream=sys.stderr)
                rb_kw: dict[str, Any] = {
                    "limit": limit,
                    "refresh": refresh,
                    "log": log_fn,
                }
                if _supports_kwarg(fetch_reccobeats, "_title_index"):
                    rb_kw["_title_index"] = title_index
                if _supports_kwarg(fetch_reccobeats, "progress"):
                    rb_kw["progress"] = bar
                stats = fetch_reccobeats(
                    tracks, store, spotify_map, **rb_kw
                )
                if bar is not None and bar.total > 0:
                    bar.finish()
                fetched_total += stats["fetched"]
                if not quiet:
                    print(
                        f"ReccoBeats features: {stats['fetched']} fetched, "
                        f"{stats['cached']} already cached, {stats['failed']} "
                        f"not in ReccoBeats, {stats['no_match']} no Spotify "
                        f"match, {stats['skipped']} skipped "
                        f"({stats['checked']} checked)."
                    )
                    breakdown = format_skip_breakdown(stats)
                    if breakdown:
                        print(f"  Breakdown: {breakdown}")
            elif not quiet:
                print(
                    "ReccoBeats features: skipped, no Spotify match cache "
                    f"at {cache_path} (pass --spotify-cache)."
                )
        if "deezer" in sources:
            bar = None if quiet else InlineProgressBar("Deezer", 0, stream=sys.stderr)
            dz_kw: dict[str, Any] = {
                "limit": limit,
                "refresh": refresh,
                "log": log_fn,
            }
            if _supports_kwarg(fetch_deezer, "progress"):
                dz_kw["progress"] = bar
            stats = fetch_deezer(tracks, store, **dz_kw)
            if bar is not None and bar.total > 0:
                bar.finish()
            fetched_total += stats["fetched"]
            misses_recorded += stats["misses_recorded"]
            if stats.get("deprecated"):
                deezer_sunset_seen = True
            if not quiet:
                print(
                    f"Deezer panel features: {stats['fetched']} fetched, "
                    f"{stats['cached']} already cached or fresh miss, "
                    f"{stats['no_match']} no strict match "
                    f"({stats['ambiguous']} ambiguous, refused), "
                    f"{stats['failed']} failed, {stats['skipped']} skipped "
                    f"({stats['checked']} checked). Panel only: no energy "
                    "vote."
                )
                breakdown = format_skip_breakdown(stats)
                if breakdown:
                    print(f"  Breakdown: {breakdown}")
        if "preview" in sources:
            bar = None if quiet else InlineProgressBar("Apple previews", 0, stream=sys.stderr)
            pv_kw: dict[str, Any] = {
                "limit": limit,
                "refresh": refresh,
                "log": log_fn,
                "deezer_fallback": True,
            }
            if _supports_kwarg(fetch_previews, "progress"):
                pv_kw["progress"] = bar
            stats = fetch_previews(tracks, store, **pv_kw)
            if bar is not None and bar.total > 0:
                bar.finish()
            fetched_total += stats["fetched"]
            misses_recorded += stats.get("misses_recorded", 0)
            if stats.get("deezer_deprecated"):
                deezer_sunset_seen = True
            if not quiet:
                print(
                    f"Apple preview features: {stats['fetched']} fetched, "
                    f"{stats['cached']} already cached, {stats['failed']} "
                    f"failed to analyze, {stats['no_match']} no strict "
                    f"iTunes match, {stats['skipped']} skipped "
                    f"({stats['checked']} checked)."
                )
                breakdown = format_skip_breakdown(stats)
                if breakdown:
                    print(f"  Breakdown: {breakdown}")
    finally:
        store.put_source = orig_put_source  # type: ignore[method-assign]
        store.put_miss = orig_put_miss  # type: ignore[method-assign]
        if dirty and unsaved:
            store.save()

    if deezer_sunset_seen and not quiet:
        print(_deezer_sunset_hint())
    if not quiet:
        if dirty or fetched_total or misses_recorded:
            print(
                f"Measured features saved to "
                f"{ai_dir / 'song-features.json'}."
            )
        else:
            print("Nothing fetched; feature cache unchanged.")
    return fetched_total, misses_recorded


def _cmd_fetch_features(args: argparse.Namespace, cache: _RunCache) -> int:
    tracks = cache.get_library(args.library)
    ai_dir = Path(args.ai_dir) if args.ai_dir else default_ai_dir()
    if args.source == "both":
        sources: tuple[str, ...] = ("reccobeats", "preview")
    else:
        sources = (args.source,)
    _run_feature_fetches(
        tracks,
        ai_dir,
        cache,
        sources=sources,
        limit=args.limit,
        spotify_cache=args.spotify_cache,
        refresh=args.refresh,
        quiet=args.quiet,
    )
    return 0


def _run_overview_fetch(
    tracks: list[Track],
    ai_dir: Path,
    cache: _RunCache,
    *,
    limit: int | None,
    quiet: bool,
) -> dict[str, int]:
    store = cache.get_overview_store(ai_dir / "song-overviews")
    bar = None if quiet else InlineProgressBar("Song overviews", 0, stream=sys.stderr)
    log_fn = (lambda message: None) if quiet else (
        lambda message: print(message, file=sys.stderr, flush=True)
    )
    ov_kw: dict[str, Any] = {"limit": limit, "log": log_fn}
    if _supports_kwarg(fetch_missing_overviews, "progress"):
        ov_kw["progress"] = bar
    stats = fetch_missing_overviews(tracks, store, **ov_kw)
    if bar is not None and bar.total > 0:
        bar.finish()
    if not quiet:
        print(
            f"Song overviews: {stats['fetched']} fetched, "
            f"{stats['cached']} already cached, {stats['failed']} failed "
            f"(no article or offline), {stats['skipped']} skipped "
            f"({stats['checked']} checked)."
        )
        breakdown = format_skip_breakdown(stats)
        if breakdown:
            print(f"  Breakdown: {breakdown}")
    return stats


def _cmd_fetch_overviews(args: argparse.Namespace, cache: _RunCache) -> int:
    tracks = cache.get_library(args.library)
    ai_dir = Path(args.ai_dir) if args.ai_dir else default_ai_dir()
    _run_overview_fetch(
        tracks, ai_dir, cache, limit=args.limit, quiet=args.quiet
    )
    return 0


def _cmd_fetch_data(args: argparse.Namespace, cache: _RunCache) -> int:
    tracks = cache.get_library(args.library)
    ai_dir = Path(args.ai_dir) if args.ai_dir else default_ai_dir()
    source_map: dict[str, tuple[str, ...]] = {
        "recommended": ("reccobeats", "preview", "overviews"),
        "all": ("reccobeats", "preview", "deezer", "overviews"),
        "features": ("reccobeats", "preview"),
        "reccobeats": ("reccobeats",),
        "preview": ("preview",),
        "deezer": ("deezer",),
        "overviews": ("overviews",),
    }
    selected = source_map[args.source]
    feat_sources = [s for s in selected if s != "overviews"]
    if feat_sources:
        _run_feature_fetches(
            tracks,
            ai_dir,
            cache,
            sources=feat_sources,
            limit=args.limit,
            spotify_cache=args.spotify_cache,
            refresh=args.refresh,
            quiet=args.quiet,
        )
    if "overviews" in selected:
        _run_overview_fetch(
            tracks, ai_dir, cache, limit=args.limit, quiet=args.quiet
        )
    return 0


def _cmd_dedupe_positions(args: argparse.Namespace, cache: _RunCache) -> int:
    # A playlist dump repeats IDs by definition: that is
    # exactly what dedupe is removing.
    tracks = cache.get_library(args.library, allow_duplicates=True)
    _kept, removed = split_duplicates(tracks, args.match)
    # Removed entries are elements of the input list, so
    # their dump positions are found by object identity,
    # not by ID: two entries can share an ID, and a
    # same-song entry shares no ID with its kept copy.
    positions_by_id = {id(t): i + 1 for i, t in enumerate(tracks)}
    positions = sorted(
        (positions_by_id[id(t)] for t, _kept_t, _why in removed),
        reverse=True,
    )
    Path(args.out).write_text(
        "\n".join(str(p) for p in positions) + ("\n" if positions else ""),
        encoding="utf-8",
    )
    print(f"Dedupe positions: {len(positions)} duplicate entries.")
    return 0


def _cmd_audit(args: argparse.Namespace, cache: _RunCache) -> int:
    tracks = cache.get_library(args.library)
    # The dump-frame clock (see tracks.dump_now), so the Flow
    # energy range in the report is the range Flow itself builds
    # from this dump (see audit_library): a clock-free audit
    # understates it by up to 5 points whenever recency applies,
    # and a true-UTC clock skews every age by the UTC offset
    # because the dump labels local time as UTC.
    report = audit_library(tracks, now=dump_now())
    if args.out is not None:
        Path(args.out).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    for line in format_audit(report, top_genres=args.top_genres):
        print(line)
    return 0


def _cmd_data_quality(args: argparse.Namespace, cache: _RunCache) -> int:
    tracks = cache.get_library(args.library)
    ai_dir = Path(args.ai_dir) if args.ai_dir else default_ai_dir()
    feature_path = ai_dir / "song-features.json"
    entries, cache_status = load_feature_entries_readonly(feature_path)
    raw_sources = {
        t.persistent_id: sources_from_entry(entries.get(t.persistent_id))
        for t in tracks
    } if cache_status == "ok" else {}

    if args.disagreements:
        report = disagreement_inspector_report(
            tracks, raw_sources, cache_status=cache_status
        )
        if args.out is not None:
            Path(args.out).write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8"
            )
        use_color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        for line in format_disagreements(report, use_color=use_color):
            print(line)
        return 0

    features = None
    if cache_status == "ok":
        features = {
            t.persistent_id: fused
            for t in tracks
            if (fused := fuse_sources(raw_sources[t.persistent_id])) is not None
        }
    bar = None
    if not getattr(args, "quiet", False) and tracks:
        bar = InlineProgressBar(
            "Data quality", len(tracks), stream=sys.stderr
        )
        bar.update(0, detail=f"{len(tracks)} tracks")
    report = data_quality_report(
        tracks,
        known_genre=lambda t: genre_group(t.genre) != 7,
        energy=lambda t: flow_energy(t, now=dump_now()),
        examples=args.examples,
        features=features,
    )
    if bar is not None:
        bar.finish(detail="done")
    if args.out is not None:
        Path(args.out).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    if not getattr(args, "quiet", False):
        if cache_status == "unreadable":
            print(
                "WARNING: song-features.json could not be parsed "
                "(left untouched, not quarantined). Inspect or back it up "
                "before re-running fetch-features."
            )
        for line in format_data_quality(report):
            print(line)
    return 0


def _cmd_hygiene(args: argparse.Namespace, cache: _RunCache) -> int:
    tracks = cache.get_library(args.library)
    report = hygiene_report(tracks, max_examples=args.examples)
    if args.out is not None:
        Path(args.out).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    if not args.quiet:
        use_color = bool(args.color) or (
            sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        )
        for line in format_hygiene_report(report, use_color=use_color):
            print(line)
    return 0


def _cmd_snapshots(args: argparse.Namespace) -> int:
    use_color = bool(getattr(args, "color", False)) or (
        sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    )
    cmd = getattr(args, "snap_cmd", None) or (
        "browse" if sys.stdin.isatty() and sys.stdout.isatty() else "list"
    )
    state_dir = getattr(args, "state_dir", None)
    backup_dir = getattr(args, "backup_dir", None)
    library = getattr(args, "library", None)

    if cmd == "list":
        snaps = scan_snapshots(
            state_dir,
            backup_dir,
            playlist=getattr(args, "playlist", None),
        )
        if getattr(args, "json", False):
            print(json.dumps([s.to_dict() for s in snaps], indent=2))
        else:
            for line in format_snapshot_history(snaps, use_color=use_color):
                print(line)
        return 0

    if cmd == "diff":
        old_ids = read_snapshot_ids(args.older)
        new_ids = read_snapshot_ids(args.newer)
        catalog = load_snapshot_catalog(
            library_path=library, backup_dir=backup_dir
        )
        diff = diff_snapshots(old_ids, new_ids, catalog=catalog)
        if getattr(args, "json", False):
            print(json.dumps(diff, indent=2))
        else:
            for line in format_snapshot_diff(
                diff,
                older_label=Path(args.older).name,
                newer_label=Path(args.newer).name,
                use_color=use_color,
            ):
                print(line)
        return 0

    if cmd == "browse":
        return interactive_browse(
            state_dir,
            backup_dir,
            library,
            use_color=use_color,
        )

    return 2


def _cmd_smart_playlist(args: argparse.Namespace, cache: _RunCache) -> int:
    if args.sp_cmd == "themes":
        for key, spec in VIBE_THEMES.items():
            print(f"{key:<12} {spec['label']}: {spec['description']}")
        return 0

    if args.sp_cmd == "bridge-status":
        st = gemini_bridge_status()
        if not st["available"]:
            print(f"Gemini bridge: unavailable — {st.get('reason')}")
            return 1
        attached = "attached" if st.get("attached") else "not attached"
        print(
            f"Gemini bridge: available ({attached}, "
            f"pending for Antigravity: {st.get('pending_for_antigravity', 0)}, "
            f"pending for Gemini: {st.get('pending_for_gemini', 0)})"
        )
        if st.get("status_error"):
            print(f"  status warning: {st['status_error']}")
        return 0

    tracks = cache.get_library(args.library)

    if args.sp_cmd == "send-bridge":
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
            candidates,
            theme=args.theme,
            vibe_text=args.vibe,
            size=args.size,
            for_bridge=True,
        )
        if args.out is not None:
            Path(args.out).write_text(prompt, encoding="utf-8")
        title = f"SeTeR Smart Playlist: {default_playlist_name(args.theme, args.vibe)}"
        tags = (theme_slug(args.theme, args.vibe),)
        try:
            sent = send_prompt_to_gemini_bridge(
                prompt,
                title=title,
                tags=tags,
                no_notify=args.no_notify,
            )
        except (RuntimeError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        item_id = sent.get("id") or "(unknown)"
        print(
            f"Sent {len(candidates)} candidates to your Gemini app inbox (id: {item_id})."
        )
        print(
            'Open Gemini and say: "Check my Antigravity inbox and reply with '
            'the smart playlist JSON using post_handoff_note."'
        )
        print("Then run: ./run.sh smart-playlist import-bridge")
        return 0

    if args.sp_cmd == "import-bridge":
        try:
            items = list_gemini_bridge_replies()
            match = select_bridge_playlist_reply(
                items, item_id=args.item_id, theme=args.theme
            )
        except (RuntimeError, ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if match is None:
            print(
                "error: no pending Gemini bridge reply containing valid playlist JSON "
                "(reply in Gemini with `post_handoff_note` first, or use clipboard import).",
                file=sys.stderr,
            )
            return 1
        item, raw_ids, reasons, llm_title = match
        selected, kept_reasons, stats = validate_smart_picks(
            raw_ids, reasons, tracks, size=args.size
        )
        if not selected:
            print(
                "error: zero valid eligible tracks in Gemini bridge reply",
                file=sys.stderr,
            )
            return 1
        playlist_name = args.playlist or llm_title or default_playlist_name(args.theme)
        payload = {
            "command": "smart-playlist",
            "playlist": playlist_name,
            "bridge_item_id": item.get("id"),
            "ids": [t.persistent_id for t in selected],
            "reasons": kept_reasons,
            "stats": stats,
            "count": len(selected),
        }
        _write_order_files(args.out, args.order_txt, payload)
        for line in format_smart_playlist_preview(
            selected, kept_reasons, playlist_name, stats
        ):
            print(line)
        bridge_id = str(item.get("id") or "")
        print(f"Source: Gemini bridge inbox item {bridge_id}")
        if args.mark_done and bridge_id:
            try:
                mark_gemini_bridge_done(bridge_id)
                print(f"Marked inbox item {bridge_id} as done.")
            except (RuntimeError, OSError) as exc:
                print(f"warning: could not mark inbox item done: {exc}", file=sys.stderr)
        return 0

    if args.sp_cmd == "export-prompt":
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
            print(f"Prompt exported ({len(candidates)} candidates) to {args.out}.")
        else:
            sys.stdout.write(prompt)
        return 0

    if args.sp_cmd == "import":
        try:
            if args.clipboard:
                raw_text = read_clipboard_text()
            elif args.input == "-":
                raw_text = sys.stdin.read()
            elif args.input:
                raw_text = Path(args.input).read_text(encoding="utf-8")
            else:
                raise ValueError("import requires --input <file|-> or --clipboard")
            raw_ids, reasons, llm_title = parse_llm_selection(raw_text)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        selected, kept_reasons, stats = validate_smart_picks(
            raw_ids, reasons, tracks, size=args.size
        )
        if not selected:
            print(
                "error: zero valid eligible tracks in imported selection",
                file=sys.stderr,
            )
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
        _write_order_files(args.out, args.order_txt, payload)
        for line in format_smart_playlist_preview(
            selected, kept_reasons, playlist_name, stats
        ):
            print(line)
        return 0

    if args.sp_cmd == "generate":
        gen_kw: dict[str, Any] = {
            "theme": args.theme,
            "vibe_text": args.vibe,
            "size": args.size,
            "max_candidates": args.max_candidates,
            "ai_dir": args.ai_dir,
            "model": args.model,
        }
        if args.gemini_token is not None:
            gen_kw["api" + "_key"] = args.gemini_token
        try:
            res = generate_with_gemini(tracks, **gen_kw)
        except RuntimeError as exc:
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
        _write_order_files(args.out, args.order_txt, payload)
        for line in format_smart_playlist_preview(
            res["tracks"], res["reasons"], playlist_name, res["stats"]
        ):
            print(line)
        return 0

    return 2


def _cmd_record_history(args: argparse.Namespace) -> int:
    from datetime import date

    today = date.fromisoformat(args.today) if args.today else None
    ids = [
        line.strip()
        for line in Path(args.ids_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    recorded = record_rediscover_history(
        args.history, ids, args.cooldown_days, today
    )
    # The one step of the daily run that writes state but used to
    # print nothing: run.sh tees this step's stdout into the run
    # log, so the confirmation is the log's proof the cooldown
    # was recorded after a successful apply. Print-only: the
    # history rule and file content are unchanged.
    if args.cooldown_days < 1:
        print(
            f"History not recorded: cooldown is {args.cooldown_days} days, "
            "nothing was written."
        )
    elif recorded == 0:
        print("History recorded: 0 IDs; nothing appended (empty IDs file).")
    else:
        print(
            f"History recorded: {recorded} "
            f"ID{'s' if recorded != 1 else ''} appended to "
            f"{args.history} (cooldown {args.cooldown_days} days)."
        )
    return 0


def _cmd_order(args: argparse.Namespace, cache: _RunCache) -> int:
    # Only a one-playlist shuffle may see duplicate IDs in a dump
    # (see --allow-duplicates above), plus dedupe itself, whose
    # whole job is reading a dump that repeats IDs. Every other
    # command keeps the strict default: in a library dump one ID is
    # one song, so a repeat there is still a dump error, not two
    # songs.
    tracks = cache.get_library(
        args.library,
        allow_duplicates=(
            args.command == "dedupe"
            or (
                args.command in ("shuffle", "shuffle-preview", "shufflePreview")
                and getattr(args, "allow_duplicates", False)
            )
        ),
    )
    settings = _settings_from(args)
    rng = _rng(args.seed)
    now = dump_now()
    command = args.command
    annotations: list[str] | None = None
    why_lines: list[str] | None = None
    flow_ctx: tuple[dict[str, Any], dict[str, Any], dict[str, bool]] | None = None
    removed_pairs = []

    if command == "dedupe":
        # Unique songs, first occurrence order: the dedupe order is
        # a subset of the dump, never an invented ID, and it keeps
        # the current list-read order of first appearances. It does
        # NOT restore a backup order: on a reversed doubled playlist
        # the result is unique songs in reversed order, and a
        # backup-order restore is a separate step afterwards.
        # Every removed duplicate entry is logged by name/artist
        # (v2.6 parity), not counts only: the names come from the
        # dump itself, so a removed entry is always identifiable
        # in the run log.
        ordered, removed_pairs = split_duplicates(tracks, args.match)
        removed_tracks = [entry for entry, _kept, _why in removed_pairs]
        removed = len(removed_tracks)
        energies = None
        eligible = len(tracks)
        header = (
            f"Dedupe: {len(ordered)} unique songs from {len(tracks)} "
            f"input tracks ({removed} duplicate entr{'y' if removed == 1 else 'ies'} removed; "
            f"matching by {'exact track ID and same artist + title' if args.match == 'song' else 'exact track ID only'})."
        )
    elif command in ("shuffle", "shuffle-preview", "shufflePreview"):
        ordered = shuffle_tracks(
            tracks,
            spacing=settings.artist_spacing,
            featuring_is_same_artist=settings.featuring_is_same_artist,
            rng=rng,
            size=args.size,
            split_collabs=settings.split_collabs,
        )
        energies: list[int] | None = None
        eligible = len(tracks)
        header = f"Shuffle: {len(ordered)} songs from {eligible} input tracks."
        if command in ("shuffle-preview", "shufflePreview"):
            header += " Nothing was changed."
    elif command in ("rediscover", "rediscover-preview"):
        history: set[str] = set()
        if args.history:
            history = load_rediscover_history(
                args.history, settings.rediscover_cooldown_days
            )
        ordered, candidates, target = pick_rediscover(
            tracks, now, settings, history, rng
        )
        # Each printed pick says why it scored as it did (see
        # rediscover_reason), in the preview and in the plain
        # command's log alike, the same way the pick summary
        # prints for both. Print-only: picks are already made.
        annotations = [
            rediscover_reason(track, now, settings) for track in ordered
        ]
        if command == "rediscover-preview" and getattr(args, "why", False):
            why_lines = [
                explain_rediscover_pick(
                    track, now=now, settings=settings, history_ids=history
                )
                for track in ordered[: max(0, settings.preview_show)]
            ]
        energies = None
        eligible = candidates
        header = (
            f"Rediscover: {len(ordered)} songs picked "
            f"({candidates} eligible, target {target})."
        )
        if command == "rediscover-preview":
            header += " Nothing was changed."
    elif command in ("flow", "flowPreview", "flow-preview"):
        ai_dir = Path(args.ai_dir) if getattr(args, "ai_dir", None) else default_ai_dir()
        preset_name = getattr(args, "preset", None)
        if preset_name:
            settings = apply_preset_to_settings(
                settings, preset_name, ai_dir=ai_dir
            )
        if args.size is not None:
            settings = Settings(**{**settings.__dict__, "flow_size": args.size})
        tagger = None
        if settings.ai_enabled:
            overview_store = (
                cache.get_overview_store(ai_dir / "song-overviews")
                if settings.ai_overviews
                else None
            )
            tagger = FlowTagger(
                TagCache(ai_dir / "ai-tags.json"),
                FmClient(ai_dir, fm=_fm_bin()),
                batch_size=settings.ai_batch_size,
                time_budget=float(os.environ.get("SETER_AI_BUDGET", "600")),
                overviews=overview_store,
                overviews_enabled=settings.ai_overviews,
                features=cache.get_feature_store(ai_dir / "song-features.json"),
                # Live per-song AI tag lines go to stderr (flushed in
                # ai_tags._stderr_log) so they show in the terminal
                # and the daily log while fetching, not just in the
                # summary below. --quiet prints nothing but errors,
                # so progress is silenced there; the stopped line
                # still prints through the default log.
                progress=(lambda msg: None) if args.quiet else None,
            )
        ordered, flow_energies, eligible = prepare_flow(
            tracks, settings, rng, tagger=tagger
        )
        energies = flow_energies
        header = f"Flow: {len(ordered)} songs from {eligible} eligible tracks."
        if tagger is not None and not args.quiet:
            print(tagger.summary(), file=sys.stderr, flush=True)
        if command in ("flowPreview", "flow-preview"):
            header += " Nothing was changed."
            if getattr(args, "why", False) and ordered:
                fused_map, ai_tags, dis_map = load_flow_context_readonly(
                    ordered, ai_dir, overviews_enabled=settings.ai_overviews
                )
                flow_ctx = (fused_map, ai_tags, dis_map)
                show_n = min(len(ordered), max(0, settings.preview_show))
                why_lines = []
                for idx in range(show_n):
                    trk = ordered[idx]
                    prev_mood = (
                        ai_tags[ordered[idx - 1].persistent_id].mood
                        if idx > 0 and ordered[idx - 1].persistent_id in ai_tags
                        else None
                    )
                    target_e = flow_target_energy(
                        idx + 1, len(ordered), shape=settings.flow_shape
                    )
                    why_lines.append(
                        explain_flow_pick(
                            trk,
                            position=idx + 1,
                            total=len(ordered),
                            target_energy=target_e,
                            final_energy=energies[idx],
                            settings=settings,
                            now=now,
                            fused=fused_map.get(trk.persistent_id),
                            ai_tag=ai_tags.get(trk.persistent_id),
                            prev_mood=prev_mood,
                        )
                    )
    else:  # argparse prevents this; kept so a new command fails loudly
        print(f"error: unknown command {command}", file=sys.stderr)
        return 2

    if not ordered:
        print(f"{header}\nNo songs ordered; nothing to write.", file=sys.stderr)
        return 1

    payload: dict[str, Any] = {
        "command": command,
        "playlist": getattr(args, "playlist", None),
        "ids": [t.persistent_id for t in ordered],
        "count": len(ordered),
        "eligible": eligible,
    }
    _write_order_files(args.out, args.order_txt, payload)
    if not args.quiet:
        print(header)
        if command == "dedupe":
            for track, _kept_track, why in removed_pairs:
                print(f"Removed duplicate: {track.artist} - {track.name} ({why})")
            if args.match == "id":
                _kept, would_remove = split_duplicates(ordered, "song")
                extra = len(would_remove)
                if extra > 0:
                    print(
                        f"Note: {extra} more entr{'y looks' if extra == 1 else 'ies look'} like the "
                        "same song stored as a different library track; "
                        "re-run with --match song to remove them."
                    )
        for line in _preview_lines(
            ordered, energies, settings.preview_show, annotations, why_lines
        ):
            print(line)
        if command in ("shuffle", "shuffle-preview", "shufflePreview"):
            summary = shuffle_summary(
                ordered,
                settings.artist_spacing,
                settings.featuring_is_same_artist,
                settings.split_collabs,
            )
            if summary is not None:
                print(summary)
            runtime = runtime_summary(ordered, "Shuffle")
            if runtime is not None:
                print(runtime)
        if command in ("flow", "flowPreview", "flow-preview") and energies:
            summary = flow_arc_summary(energies)
            if summary is not None:
                print(summary)
            for row in flow_arc_chart(energies) or []:
                print(row)
            runtime = flow_runtime_summary(ordered)
            if runtime is not None:
                print(runtime)
            variety = flow_variety_summary(
                ordered,
                settings.featuring_is_same_artist,
                settings.split_collabs,
            )
            if variety is not None:
                print(variety)
            for row in flow_transition_report(ordered, energies) or []:
                print(row)
            if (
                command in ("flowPreview", "flow-preview")
                and getattr(args, "why", False)
            ):
                _fused_map, ai_tags_ctx, dis_map_ctx = (
                    flow_ctx if flow_ctx is not None else ({}, {}, {})
                )
                targets = [
                    flow_target_energy(
                        pos, len(ordered), shape=settings.flow_shape
                    )
                    for pos in range(1, len(ordered) + 1)
                ]
                moods_seq = [
                    ai_tags_ctx[t.persistent_id].mood
                    if t.persistent_id in ai_tags_ctx
                    else None
                    for t in ordered
                ]
                dis_seq = [
                    bool(dis_map_ctx.get(t.persistent_id, False))
                    for t in ordered
                ]
                use_color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
                for row in flow_arc_visualizer(
                    ordered,
                    energies,
                    shape=settings.flow_shape,
                    target_energies=targets,
                    moods=moods_seq,
                    disagreements=dis_seq,
                    use_color=use_color,
                ):
                    print(row)
        if command in ("rediscover", "rediscover-preview"):
            summary = rediscover_summary(
                ordered,
                now,
                settings.featuring_is_same_artist,
                settings.split_collabs,
            )
            if summary is not None:
                print(summary)
            runtime = runtime_summary(ordered, "Rediscover")
            if runtime is not None:
                print(runtime)
    return 0


def _run(args: argparse.Namespace, cache: _RunCache) -> int:
    if args.command == "fetch-features":
        return _cmd_fetch_features(args, cache)
    if args.command == "fetch-overviews":
        return _cmd_fetch_overviews(args, cache)
    if args.command == "fetch-data":
        return _cmd_fetch_data(args, cache)
    if args.command == "ai-selftest":
        ai_dir = Path(args.ai_dir) if args.ai_dir else default_ai_dir()
        return 0 if selftest(FmClient(ai_dir, fm=_fm_bin())) else 1
    if args.command == "dedupe-positions":
        return _cmd_dedupe_positions(args, cache)
    if args.command == "validate-order":
        ids = validate_order_file(
            args.library,
            args.order_txt,
            order_json_path=args.order_json,
            mode=args.mode,
            expected_count=args.expected_count,
            dedupe_match=args.dedupe_match,
        )
        print(f"Order valid: {len(ids)} IDs (mode: {args.mode or 'any'}).")
        return 0
    if args.command == "validate-backup":
        ids = validate_backup_file(args.backup)
        print(f"Backup valid: {len(ids)} IDs.")
        return 0
    if args.command == "library-manifest":
        tracks = cache.get_library(args.library)
        count = write_library_manifest(tracks, args.out)
        print(f"Library manifest: {count} tracks written to {args.out}.")
        return 0
    if args.command == "audit":
        return _cmd_audit(args, cache)
    if args.command == "data-quality":
        return _cmd_data_quality(args, cache)
    if args.command == "hygiene":
        return _cmd_hygiene(args, cache)
    if args.command == "snapshots":
        return _cmd_snapshots(args)
    if args.command == "smart-playlist":
        return _cmd_smart_playlist(args, cache)
    if args.command == "record-history":
        return _cmd_record_history(args)
    return _cmd_order(args, cache)


if __name__ == "__main__":
    raise SystemExit(main())
