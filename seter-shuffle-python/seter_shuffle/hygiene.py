"""Read-only Duplicate & Metadata Hygiene Advisor.

Analyzes a library JSON dump without modifying Music, caches, or playlists:
- Exact same-song duplicate clusters (via `tracks.song_key` + 3s tolerance)
- Near-duplicate variant candidates (edition/version tags stripped)
- Metadata gaps hurting Flow & Rediscover (missing BPM, unknown/blank genre,
  missing year, missing album, missing duration, unchecked/disabled tracks)
- Whitespace anomalies and artist casing variants

CLI:
    python3 -m seter_shuffle.hygiene --library PATH [--out JSON] [--examples N]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence

from .flow import genre_group
from .tracks import DURATION_TOLERANCE_SECONDS, Track, load_library, song_key

_ANSI_RESET = "\033[0m"
_ANSI_BOLD = "\033[1m"
_ANSI_DIM = "\033[2m"
_ANSI_CYAN = "\033[36m"
_ANSI_YELLOW = "\033[33m"
_ANSI_GREEN = "\033[32m"

_EDITION_KEYWORDS = (
    r"explicit|clean|radio\s+edit|edited|deluxe(?:\s+edition|\s+version)?|"
    r"expanded(?:\s+edition)?|super\s+deluxe|anniversary(?:\s+edition)?|"
    r"collector'?s(?:\s+edition)?|special\s+edition|bonus\s+track(?:\s+version)?|"
    r"album\s+version|single\s+version|original\s+(?:mix|version)|"
    r"extended(?:\s+mix|\s+version)?|club\s+mix|dance\s+mix|remix|"
    r"(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?|"
    r"live(?:\s+(?:at|from|version|recording)\b[^)\]]*)?|"
    r"acoustic(?:\s+version)?|unplugged|stripped|piano\s+version|"
    r"orchestral\s+version|instrumental|karaoke|demo|rough\s+mix|"
    r"sped[\s-]+up|slowed(?:\s*(?:\+|and)\s*reverb)?|mono|stereo"
)

_TAIL_PAREN_RE = re.compile(
    rf"\s*[\(\[]\s*(?:{_EDITION_KEYWORDS})\s*[\)\]]\s*$",
    re.IGNORECASE,
)
_TAIL_DASH_RE = re.compile(
    rf"\s+-\s+(?:{_EDITION_KEYWORDS})\s*$",
    re.IGNORECASE,
)


def _paint(text: str, code: str, use_color: bool) -> str:
    if not use_color or not code:
        return text
    return f"{code}{text}{_ANSI_RESET}"


def _norm_ws(value: object) -> str:
    text = value if isinstance(value, str) else ""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(normalized.split())


def strip_edition_tags(title: object) -> str:
    """Strip common edition/version suffixes for near-duplicate clustering."""
    text = unicodedata.normalize("NFKC", title if isinstance(title, str) else "")
    cleaned = " ".join(text.split())
    while True:
        updated = _TAIL_PAREN_RE.sub("", cleaned).strip()
        if updated == cleaned:
            updated = _TAIL_DASH_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return " ".join(cleaned.casefold().split())


def _same_duration(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return True
    return abs(a - b) <= DURATION_TOLERANCE_SECONDS


def _valid_bpm(bpm: object) -> bool:
    return (
        isinstance(bpm, (int, float))
        and not isinstance(bpm, bool)
        and math.isfinite(bpm)
        and bpm > 0
    )


def _valid_duration(dur: object) -> bool:
    return (
        isinstance(dur, (int, float))
        and not isinstance(dur, bool)
        and math.isfinite(dur)
        and dur > 0
    )


def _track_summary(track: Track) -> dict[str, Any]:
    return {
        "persistent_id": track.persistent_id,
        "artist": track.artist,
        "title": track.name,
        "album": track.album,
        "duration_seconds": (
            round(track.duration_seconds, 1)
            if _valid_duration(track.duration_seconds)
            else None
        ),
        "played_count": int(track.played_count or 0),
    }


def _has_ws_anomaly(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return value != value.strip() or "  " in value or "\t" in value


def _pct(count: int, total: int) -> float:
    return round(100.0 * count / total, 1) if total else 0.0


def hygiene_report(
    tracks: Sequence[Track], max_examples: int = 10
) -> dict[str, Any]:
    """Build a strictly read-only library duplicate & metadata hygiene report."""
    cap = max(0, int(max_examples))
    total = len(tracks)

    # 1. Exact same-song duplicate clusters (song_key + 3s duration tolerance).
    by_song_key: dict[tuple[str, str], list[list[Track]]] = {}
    for track in tracks:
        key = song_key(track)
        if key is None:
            continue
        clusters = by_song_key.setdefault(key, [])
        placed = False
        for cluster in clusters:
            if _same_duration(cluster[0].duration_seconds, track.duration_seconds):
                cluster.append(track)
                placed = True
                break
        if not placed:
            clusters.append([track])

    exact_clusters: list[dict[str, Any]] = []
    exact_cluster_map: dict[int, int] = {}
    cluster_uid = 0
    for key, clusters in by_song_key.items():
        for cluster in clusters:
            cluster_uid += 1
            for member in cluster:
                exact_cluster_map[id(member)] = cluster_uid
            if len(cluster) >= 2:
                exact_clusters.append({
                    "artist": cluster[0].artist.strip() or key[0],
                    "title": cluster[0].name.strip() or key[1],
                    "count": len(cluster),
                    "extra": len(cluster) - 1,
                    "tracks": [_track_summary(t) for t in cluster],
                })
    exact_clusters.sort(
        key=lambda row: (-row["count"], row["artist"].casefold(), row["title"].casefold())
    )
    exact_extra = sum(row["extra"] for row in exact_clusters)

    # 2. Near-duplicate variant candidates (edition/version tags stripped).
    by_variant_key: dict[tuple[str, str], list[Track]] = {}
    for track in tracks:
        artist_norm = _norm_ws(track.artist)
        title_stripped = strip_edition_tags(track.name)
        if not artist_norm or not title_stripped:
            continue
        by_variant_key.setdefault((artist_norm, title_stripped), []).append(track)

    variant_clusters: list[dict[str, Any]] = []
    for (artist_norm, title_stripped), members in by_variant_key.items():
        if len(members) < 2:
            continue
        # Skip groups that are 100% covered by a single exact same-song cluster.
        distinct_exact = {exact_cluster_map.get(id(m), id(m)) for m in members}
        if len(distinct_exact) <= 1:
            continue
        variant_clusters.append({
            "kind": "variant candidates",
            "artist": members[0].artist.strip() or artist_norm,
            "base_title": title_stripped,
            "count": len(members),
            "distinct_titles": sorted({m.name.strip() for m in members}),
            "tracks": [_track_summary(t) for t in members],
        })
    variant_clusters.sort(
        key=lambda row: (-row["count"], row["artist"].casefold(), row["base_title"])
    )

    # 3. Metadata gaps hurting Flow & Rediscover.
    missing_bpm_tracks: list[Track] = []
    unknown_genre_tracks: list[Track] = []
    blank_genre_count = 0
    missing_year_count = 0
    missing_album_count = 0
    missing_duration_count = 0
    unchecked_tracks: list[Track] = []
    disliked_count = 0

    whitespace_examples: list[dict[str, Any]] = []
    whitespace_count = 0
    artist_forms: dict[str, dict[str, int]] = {}

    for track in tracks:
        if not _valid_bpm(track.bpm):
            missing_bpm_tracks.append(track)
        genre_str = track.genre if isinstance(track.genre, str) else ""
        if not genre_str.strip():
            blank_genre_count += 1
        if genre_group(genre_str) == 7:
            unknown_genre_tracks.append(track)
        if not track.year:
            missing_year_count += 1
        if not (track.album if isinstance(track.album, str) else "").strip():
            missing_album_count += 1
        if not _valid_duration(track.duration_seconds):
            missing_duration_count += 1
        if not track.enabled:
            unchecked_tracks.append(track)
        if track.disliked:
            disliked_count += 1

        bad_fields = [
            fname
            for fname, fval in (
                ("artist", track.artist),
                ("name", track.name),
                ("album", track.album),
                ("genre", track.genre),
            )
            if _has_ws_anomaly(fval)
        ]
        if bad_fields:
            whitespace_count += 1
            if len(whitespace_examples) < cap:
                row = _track_summary(track)
                row["fields"] = bad_fields
                whitespace_examples.append(row)

        raw_artist = (track.artist if isinstance(track.artist, str) else "").strip()
        if raw_artist:
            norm_artist = " ".join(
                unicodedata.normalize("NFKC", raw_artist).casefold().split()
            )
            forms = artist_forms.setdefault(norm_artist, {})
            forms[raw_artist] = forms.get(raw_artist, 0) + 1

    missing_bpm_tracks.sort(
        key=lambda t: (-int(t.played_count or 0), t.artist.casefold(), t.name.casefold())
    )
    unknown_genre_tracks.sort(
        key=lambda t: (-int(t.played_count or 0), t.artist.casefold(), t.name.casefold())
    )
    unchecked_tracks.sort(
        key=lambda t: (-int(t.played_count or 0), t.artist.casefold(), t.name.casefold())
    )

    artist_casing_variants = [
        {
            "normalized": norm,
            "variants": dict(sorted(forms.items(), key=lambda kv: (-kv[1], kv[0]))),
            "total_tracks": sum(forms.values()),
        }
        for norm, forms in artist_forms.items()
        if len(forms) >= 2
    ]
    artist_casing_variants.sort(
        key=lambda row: (-row["total_tracks"], row["normalized"])
    )

    return {
        "total": total,
        "exact_duplicate_clusters": len(exact_clusters),
        "exact_duplicate_extra": exact_extra,
        "exact_duplicates": exact_clusters[:cap],
        "variant_clusters": len(variant_clusters),
        "variant_tracks": sum(row["count"] for row in variant_clusters),
        "variants": variant_clusters[:cap],
        "metadata_gaps": {
            "missing_bpm": {
                "count": len(missing_bpm_tracks),
                "pct": _pct(len(missing_bpm_tracks), total),
                "top_played_examples": [
                    _track_summary(t) for t in missing_bpm_tracks[:cap]
                ],
            },
            "unknown_genre": {
                "count": len(unknown_genre_tracks),
                "blank_count": blank_genre_count,
                "pct": _pct(len(unknown_genre_tracks), total),
                "examples": [_track_summary(t) for t in unknown_genre_tracks[:cap]],
            },
            "missing_year": {
                "count": missing_year_count,
                "pct": _pct(missing_year_count, total),
            },
            "missing_album": {
                "count": missing_album_count,
                "pct": _pct(missing_album_count, total),
            },
            "missing_duration": {
                "count": missing_duration_count,
                "pct": _pct(missing_duration_count, total),
            },
            "unchecked": {
                "count": len(unchecked_tracks),
                "pct": _pct(len(unchecked_tracks), total),
                "examples": [_track_summary(t) for t in unchecked_tracks[:cap]],
            },
            "disliked": {
                "count": disliked_count,
                "pct": _pct(disliked_count, total),
            },
        },
        "whitespace": {
            "count": whitespace_count,
            "examples": whitespace_examples,
        },
        "artist_casing_variants_count": len(artist_casing_variants),
        "artist_casing_variants": artist_casing_variants[:cap],
    }


def format_hygiene_report(
    report: Mapping[str, Any], use_color: bool = False
) -> list[str]:
    """Render a hygiene report into plain or ANSI-colored terminal lines."""
    total = int(report.get("total") or 0)
    lines: list[str] = [
        _paint(
            f"Library Hygiene Advisor: {total} tracks inspected (read-only).",
            _ANSI_BOLD,
            use_color,
        )
    ]

    exact_cnt = int(report.get("exact_duplicate_clusters") or 0)
    exact_extra = int(report.get("exact_duplicate_extra") or 0)
    if exact_cnt:
        lines.append(
            _paint(
                f"Exact same-song duplicates: {exact_cnt} clusters "
                f"({exact_extra} extra copies).",
                _ANSI_YELLOW,
                use_color,
            )
        )
        for cluster in report.get("exact_duplicates") or []:
            ids = ", ".join(t["persistent_id"] for t in cluster.get("tracks") or [])
            lines.append(
                f"  {cluster['artist']} - {cluster['title']} "
                f"({cluster['count']} copies: {ids})"
            )
    else:
        lines.append(
            _paint("Exact same-song duplicates: none found.", _ANSI_GREEN, use_color)
        )

    var_cnt = int(report.get("variant_clusters") or 0)
    var_tracks = int(report.get("variant_tracks") or 0)
    if var_cnt:
        lines.append(
            _paint(
                f"Near-duplicate variant candidates: {var_cnt} clusters "
                f"({var_tracks} tracks; edition/version tags stripped).",
                _ANSI_CYAN,
                use_color,
            )
        )
        for cluster in report.get("variants") or []:
            titles = " | ".join(cluster.get("distinct_titles") or [])
            lines.append(
                f"  [variant candidates] {cluster['artist']}: {titles} "
                f"({cluster['count']} tracks)"
            )
    else:
        lines.append("Near-duplicate variant candidates: none found.")

    gaps = report.get("metadata_gaps") or {}
    bpm_gap = gaps.get("missing_bpm") or {}
    genre_gap = gaps.get("unknown_genre") or {}
    year_gap = gaps.get("missing_year") or {}
    album_gap = gaps.get("missing_album") or {}
    dur_gap = gaps.get("missing_duration") or {}
    unchk = gaps.get("unchecked") or {}
    disliked = gaps.get("disliked") or {}

    lines.append(_paint("Metadata gaps:", _ANSI_BOLD, use_color))
    lines.append(
        f"  Missing BPM: {bpm_gap.get('count', 0)}/{total} "
        f"({bpm_gap.get('pct', 0.0)}%)"
    )
    for row in bpm_gap.get("top_played_examples") or []:
        lines.append(
            f"    top played w/o BPM: {row['artist']} - {row['title']} "
            f"({row['played_count']} plays)"
        )
    lines.append(
        f"  Unknown/blank genre: {genre_gap.get('count', 0)}/{total} "
        f"({genre_gap.get('pct', 0.0)}%, {genre_gap.get('blank_count', 0)} blank)"
    )
    lines.append(
        f"  Missing year: {year_gap.get('count', 0)}/{total} ({year_gap.get('pct', 0.0)}%)"
    )
    lines.append(
        f"  Missing album: {album_gap.get('count', 0)}/{total} ({album_gap.get('pct', 0.0)}%)"
    )
    lines.append(
        f"  Missing duration: {dur_gap.get('count', 0)}/{total} ({dur_gap.get('pct', 0.0)}%)"
    )
    lines.append(
        f"  Unchecked (disabled): {unchk.get('count', 0)}/{total} "
        f"({unchk.get('pct', 0.0)}%); disliked: {disliked.get('count', 0)}"
    )

    ws = report.get("whitespace") or {}
    ws_cnt = int(ws.get("count") or 0)
    lines.append(f"Whitespace anomalies (leading/trailing/double spaces): {ws_cnt}")
    for row in ws.get("examples") or []:
        fields = ", ".join(row.get("fields") or [])
        lines.append(
            f"  {row['artist'].strip() or '?'} - {row['title'].strip() or '?'} "
            f"(fields: {fields})"
        )

    casing_cnt = int(report.get("artist_casing_variants_count") or 0)
    lines.append(f"Artist casing/spacing variants: {casing_cnt}")
    for row in report.get("artist_casing_variants") or []:
        forms = ", ".join(
            f"{name!r} ({cnt})" for name, cnt in (row.get("variants") or {}).items()
        )
        lines.append(f"  {forms}")

    lines.append(_paint("Nothing was changed.", _ANSI_DIM, use_color))
    return lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m seter_shuffle.hygiene",
        description="Read-only duplicate & metadata hygiene advisor.",
    )
    parser.add_argument("--library", required=True, help="library JSON dump")
    parser.add_argument("--out", default=None, help="write report JSON here")
    parser.add_argument(
        "--examples", type=int, default=10, help="max examples per section (default 10)"
    )
    parser.add_argument("--color", action="store_true", help="enable ANSI colors")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        tracks = load_library(args.library)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    report = hygiene_report(tracks, max_examples=args.examples)
    if args.out is not None:
        Path(args.out).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    use_color = bool(args.color) or (
        sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    )
    for line in format_hygiene_report(report, use_color=use_color):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
