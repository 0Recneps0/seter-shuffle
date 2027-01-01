"""Per-song data quality: subgenre, version markers, confidence.

Spencer's 2026-12-22 direction: the song data behind Flow is weak.
AI tags guess energy/mood from title/artist/genre/year/BPM text,
BPM is usually missing, and the raw genre string is collapsed to
one of eleven groups. Two real signals already sitting in every
library dump were being thrown away:

- SUBGENRE. Apple catalog genres are finer than the eleven groups
  ("Alternative Rap", "Contemporary R&B", "Indie Rock" all collapse
  into a group with a single nudge). A small ordered map of known
  subgenre substrings gives each a modest energy prior and names
  it, so the prior is inspectable instead of hidden in a group.
- VERSION MARKERS. "(Acoustic)", "(Live)", "- Remix", "Sped Up",
  "(Interlude)" in a title or album say how THIS recording differs
  from the plain song, and they were ignored entirely: an acoustic
  version scored exactly like the studio cut. Markers are only
  read from parenthetical/bracketed text or a " - ..." suffix, so
  a song merely titled "Live Your Life" is not a live recording,
  and "Remastered" deliberately changes nothing (same recording,
  new master is not a vibe change).

Both feed one capped nudge (`data_nudge`, -15..+15) that Flow's
missing-BPM fallback adds. The BPM-present path is untouched: a
measured tempo outranks a text prior, and that path stays
byte-for-byte the legacy formula. Nothing here overwrites a field:
the nudge is derived at scoring time, the dump is never edited,
and a track with no subgenre match and no marker scores exactly
as before.

CONFIDENCE. `data_confidence` scores how much Flow actually knows
about a song (0..100) from fields present in the dump, with the
missing pieces named. It is a coverage score, not an accuracy
claim: a song can score high and still be mis-tagged, but a song
scoring low is one Flow is mostly guessing about, which is the
list better data sources (local audio analysis, overviews) should
work through first. `data_quality_report` aggregates coverage,
confidence bands, marker/subgenre counts, and before/after
examples (energy without the nudge vs with it) for a whole dump.
The `data-quality` CLI command prints it; nothing is changed.

MEASURED FEATURES (song_features.py, 2026-12-22). When the caller
passes fused measured features per track, the report also carries
feature coverage by source, mean fused confidence, and the songs
whose sources disagree, so the worklist is visible instead of
averaged away. Without them the report is exactly as before.
Deezer panel data (2026-12-23, panel-only, no energy vote) counts
in coverage by source and in its own deezer_covered count, but a
Deezer-only song has no fused energy, so mean fused confidence is
averaged over energy-covered songs only and energy_covered says
how many those are.
Energy profiles ride along: full-file profiles count slow-start /
late-peak songs with intro/peak examples (the EVIL J0RDAN shape),
snippet profiles are counted separately and never presented as
intro data.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

from .features_store import (
    DISAGREE_GAP,
    FusedFeatures,
    SourceFeature,
    _clean_profile,
    _fmt_time,
    _num,
    _num_in_range,
    fuse_sources,
)
from .runtime import usable_duration
from .tracks import Track

# Ordered: first match wins, so specific subgenres sit above the
# broader ones they contain ("lo-fi hip-hop" before "hip-hop"
# would matter if hip-hop had an entry; it does not, because the
# group nudge already covers plain genre names. Only subgenres
# whose energy clearly differs from their group's average belong
# here, and every nudge is small: this is a prior, not a tempo.)
_SUBGENRES: tuple[tuple[str, int], ...] = (
    # Nudges are DELTAS from the genre-group nudge flow.py already
    # applies, not absolute energies: shoegaze sits in the rock
    # group (+8) but reads far calmer, so -8. "trap" matches group 2
    # (+5) via the "rap" substring in flow.py, so its +3 brings it
    # to +8 total (matching high-energy hip-hop/rock without
    # double-counting to +10). Subgenres
    # the group already prices correctly (ambient, worship,
    # reggaeton, punk) are deliberately absent: listing them
    # would double-count.
    ("shoegaze", -8), ("dream pop", -6), ("slowcore", -10),
    ("new age", -8), ("meditation", -10),
    ("neo-soul", -3), ("contemporary r&b", -4), ("quiet storm", -6),
    ("indie folk", -4), ("singer-songwriter", -5), ("acoustic", -8),
    ("jazz rap", -4), ("cloud rap", -3), ("emo rap", -2),
    ("boom bap", 2), ("trap", 3), ("drill", 6), ("phonk", 7),
    ("crunk", 3), ("hyphy", 3), ("bounce", 3),
    ("hyperpop", 4), ("synth-pop", 3), ("synthpop", 3),
    ("dance-pop", 2), ("teen pop", 2), ("k-pop", 2), ("j-pop", 2),
    ("metalcore", 4), ("death metal", 5), ("black metal", 4),
    ("thrash", 5), ("hardcore", 5), ("emo", 2),
    ("indie rock", -4), ("hard rock", 2),
    ("soft rock", -8), ("yacht rock", -8),
    ("dubstep", 4), ("drum & bass", 4), ("drum and bass", 4),
    ("techno", 3), ("trance", 3), ("house", 2), ("hardstyle", 6),
    ("downtempo", -7), ("trip-hop", -5), ("trip hop", -5),
    ("smooth jazz", -4), ("bebop", 4), ("swing", 4),
    ("bluegrass", 5), ("outlaw country", 3),
    ("dembow", 6), ("amapiano", 2),
    ("hymn", -6), ("film score", -2),
)

# Version markers: (label, nudge). Searched only inside
# parenthetical/bracketed segments and " - " suffixes of the
# title, plus parentheticals in the album (a live album marks
# every track on it). Order matters only for the label list;
# nudges stack but the total is capped in data_nudge.
_MARKERS: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("sped up", 10, ("sped up", "sped-up")),
    ("slowed", -10, ("slowed", "slowed + reverb", "slowed and reverb")),
    ("acoustic", -12, ("acoustic", "unplugged", "piano version",
                       "stripped", "orchestral version")),
    ("instrumental", -6, ("instrumental", "karaoke")),
    ("remix", 8, ("remix", "club mix", "dance mix", "extended mix")),
    ("live", 4, ("live", "live at", "live from", "live version",
                 "live recording")),
    ("interlude", -8, ("interlude", "skit", "intro", "outro")),
    ("demo", -4, ("demo", "rough mix", "voice memo")),
    ("explicit", 0, ("explicit",)),
    ("clean", 0, ("clean", "radio edit", "edited")),
)

_PAREN = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_NUDGE_CAP = 15


@dataclass(frozen=True)
class SongData:
    """What the dump itself says about one song, beyond the group."""

    subgenre: str | None
    subgenre_nudge: int
    markers: tuple[str, ...]
    marker_nudge: int
    explicit: bool | None  # True/False from a marker, None unknown

    @property
    def nudge(self) -> int:
        return max(-_NUDGE_CAP, min(_NUDGE_CAP,
                                    self.subgenre_nudge + self.marker_nudge))


def _marker_segments(track: Track) -> list[str]:
    """Text where a version marker can honestly live.

    Parenthetical/bracketed parts of title and album, and the
    title's " - " suffix (Apple's "Song - Live" style). The bare
    title body is excluded on purpose: "Live Your Life" and
    "Clean Bandit" style titles are not version markers.
    """
    name = track.name if isinstance(track.name, str) else ""
    album = track.album if isinstance(track.album, str) else ""
    segments = [m.group(1).lower() for m in _PAREN.finditer(name)]
    segments += [m.group(1).lower() for m in _PAREN.finditer(album)]
    if " - " in name:
        segments.append(name.rsplit(" - ", 1)[1].lower())
    # A live album often writes it without parentheses.
    album_low = album.lower()
    if album_low.startswith("live at ") or album_low.startswith("live from "):
        segments.append("live")
    return segments


def song_data(track: Track) -> SongData:
    """Subgenre prior + version markers for one track. Pure."""
    genre = track.genre.lower() if isinstance(track.genre, str) else ""
    subgenre, sub_nudge = None, 0
    for needle, nudge in _SUBGENRES:
        if needle in genre:
            subgenre, sub_nudge = needle, nudge
            break
    segments = _marker_segments(track)
    markers: list[str] = []
    marker_nudge = 0
    explicit: bool | None = None
    for label, nudge, needles in _MARKERS:
        hit = any(
            seg.strip() == needle or seg.strip().startswith(needle + " ")
            or seg.strip().endswith(" " + needle)
            for seg in segments for needle in needles
        )
        if hit:
            markers.append(label)
            marker_nudge += nudge
            if label == "explicit":
                explicit = True
            elif label == "clean":
                explicit = False
    return SongData(subgenre, sub_nudge, tuple(markers),
                    marker_nudge, explicit)


def data_nudge(track: Track) -> int:
    """Capped subgenre+marker energy nudge for the fallback path."""
    return song_data(track).nudge


def data_confidence(
    track: Track, known_genre: bool, data: SongData | None = None
) -> tuple[int, tuple[str, ...]]:
    """Coverage confidence 0..100 and the missing pieces, named.

    Weights: BPM 35 (the only measured tempo signal), known genre
    group 20, recognised subgenre 10, year 10, album 10, duration
    15. `known_genre` is injected (Flow's genre_group != 7) so
    this module does not import flow and create a cycle.
    """
    if data is None:
        data = song_data(track)
    score, missing = 0, []
    if _num_in_range(track.bpm, 1, 500) is not None:
        score += 35
    else:
        missing.append("bpm")
    if known_genre:
        score += 20
    else:
        missing.append("genre")
    if data.subgenre is not None:
        score += 10
    else:
        missing.append("subgenre")
    if isinstance(track.year, int) and not isinstance(track.year, bool) and track.year:
        score += 10
    else:
        missing.append("year")
    if isinstance(track.album, str) and track.album.strip():
        score += 10
    else:
        missing.append("album")
    if usable_duration(track.duration_seconds) is not None:
        score += 15
    else:
        missing.append("duration")
    return score, tuple(missing)


def _pct_text(count: int, total: int) -> str:
    return f"{(100.0 * count / total):.1f}%" if total else "0.0%"


def _is_deezer_preview_source(source: SourceFeature) -> bool:
    if source.source != "apple_preview":
        return False
    prov = source.provenance
    if not isinstance(prov, Mapping):
        return False
    return str(prov.get("preview_provider") or "").strip().lower() == "deezer"


def _resilience_plays(track: Track) -> int:
    raw = track.played_count
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return int(raw)
    return 0


def _resilience_example(track: Track) -> dict:
    return {
        "persistent_id": track.persistent_id,
        "artist": track.artist if isinstance(track.artist, str) else "",
        "title": track.name if isinstance(track.name, str) else "",
        "played_count": _resilience_plays(track),
    }


def _resilience_sort_key(track: Track) -> tuple[int, str, str, str]:
    artist = track.artist if isinstance(track.artist, str) else ""
    title = track.name if isinstance(track.name, str) else ""
    return (
        -_resilience_plays(track),
        artist.casefold(),
        title.casefold(),
        str(track.persistent_id),
    )


def _band(score: int) -> str:
    if score >= 80:
        return "80-100"
    if score >= 60:
        return "60-79"
    if score >= 40:
        return "40-59"
    return "0-39"


def data_quality_report(
    tracks: Sequence[Track],
    known_genre: Callable[[Track], bool],
    energy: Callable[[Track], int],
    examples: int = 10,
    features: "Mapping[str, FusedFeatures] | None" = None,
) -> dict:
    """Coverage + confidence + before/after examples for a dump.

    `energy` is Flow's flow_energy (injected, same cycle reason):
    an example's before is its energy minus the nudge, clamped to
    Flow's 5..100, which is exact except when the clamp binds, in
    which case before/after still bracket the real change.
    Examples are the largest absolute nudges first, so the report
    shows where the new data actually moves a song.
    """
    total = len(tracks)
    bands: Counter[str] = Counter()
    marker_counts: Counter[str] = Counter()
    subgenre_counts: Counter[str] = Counter()
    missing_counts: Counter[str] = Counter()
    nudged: list[tuple[int, Track, SongData]] = []
    explicit_known = 0
    score_sum = 0
    for track in tracks:
        data = song_data(track)
        score, missing = data_confidence(track, known_genre(track), data)
        score_sum += score
        bands[_band(score)] += 1
        missing_counts.update(missing)
        marker_counts.update(data.markers)
        if data.subgenre is not None:
            subgenre_counts[data.subgenre] += 1
        if data.explicit is not None:
            explicit_known += 1
        if data.nudge:
            nudged.append((abs(data.nudge), track, data))
    nudged.sort(key=lambda item: -item[0])
    example_rows = []
    for _abs, track, data in nudged[: max(0, examples)]:
        after = energy(track)
        before = max(5, min(100, after - data.nudge))
        example_rows.append({
            "artist": track.artist, "title": track.name,
            "genre": track.genre, "subgenre": data.subgenre,
            "markers": list(data.markers), "nudge": data.nudge,
            "energy_before": before, "energy_after": after,
        })
    feature_report = None
    if features is not None:
        ex_cap = max(0, examples)
        source_counts: Counter[str] = Counter()
        disagreements = []
        profile_rows = []
        full_profiles = snippet_profiles = 0
        confidence_sum = 0.0
        covered = 0
        energy_covered = 0
        deezer_covered = 0
        resilient = 0
        resilient_local_file = 0
        resilient_reccobeats = 0
        resilient_both = 0
        preview_only_itunes = 0
        preview_only_deezer = 0
        deezer_panel_only = 0
        uncovered = 0
        deezer_preview_total = 0
        preview_deezer_tracks: list[Track] = []
        panel_only_tracks: list[Track] = []
        for track in tracks:
            fused = features.get(track.persistent_id)
            if fused is None:
                uncovered += 1
                continue
            covered += 1
            if fused.energy is not None and _num(fused.energy) is not None:
                energy_covered += 1
                conf_val = _num(fused.confidence)
                if conf_val is not None:
                    confidence_sum += conf_val
            voting_by_name = {
                s.source: s
                for s in fused.sources
                if s.energy is not None and _num(s.energy) is not None
            }
            has_deezer_panel = any(
                s.source == "deezer" for s in fused.panel_sources
            )
            preview_src = voting_by_name.get("apple_preview")
            is_deezer_preview = (
                preview_src is not None
                and _is_deezer_preview_source(preview_src)
            )
            if is_deezer_preview:
                deezer_preview_total += 1
            has_local = "local_file" in voting_by_name
            has_recco = "reccobeats" in voting_by_name
            if has_local or has_recco:
                resilient += 1
                if has_local:
                    resilient_local_file += 1
                if has_recco:
                    resilient_reccobeats += 1
                if has_local and has_recco:
                    resilient_both += 1
            elif preview_src is not None:
                if is_deezer_preview:
                    preview_only_deezer += 1
                    preview_deezer_tracks.append(track)
                else:
                    preview_only_itunes += 1
            elif has_deezer_panel:
                deezer_panel_only += 1
                panel_only_tracks.append(track)
            else:
                uncovered += 1
            source_counts.update(s.source for s in fused.sources)
            source_counts.update(s.source for s in fused.panel_sources)
            if has_deezer_panel:
                deezer_covered += 1
            if fused.disagreement:
                fused_e = _num(fused.energy)
                fused_c = _num(fused.confidence)
                max_g = _num(fused.max_gap)
                disagreements.append({
                    "artist": track.artist, "title": track.name,
                    "fused_energy": (
                        round(fused_e, 1) if fused_e is not None else None
                    ),
                    "confidence": round(fused_c, 2) if fused_c is not None else 0.0,
                    "max_gap": round(max_g, 1) if max_g is not None else 0.0,
                    "sources": {
                        s.source: round(se, 1)
                        for s in fused.sources
                        if (se := _num(s.energy)) is not None
                    },
                })
            profile = fused.profile
            if profile is not None:
                if profile.get("kind") == "snippet":
                    snippet_profiles += 1
                elif profile.get("kind") == "full":
                    full_profiles += 1
                    if profile.get("slow_start") or profile.get("late_peak"):
                        intro_e = _num(profile.get("intro_energy"))
                        peak_e = _num(profile.get("peak_energy"))
                        outro_e = _num(profile.get("outro_energy"))
                        peak_t = _num(profile.get("time_to_peak_s"))
                        fused_e = _num(fused.energy)
                        if (
                            intro_e is not None
                            and peak_e is not None
                            and outro_e is not None
                            and peak_t is not None
                        ):
                            profile_rows.append({
                                "artist": track.artist, "title": track.name,
                                "fused_energy": (
                                    round(fused_e, 1)
                                    if fused_e is not None else None
                                ),
                                "intro_energy": round(intro_e, 1),
                                "peak_energy": round(peak_e, 1),
                                "outro_energy": round(outro_e, 1),
                                "time_to_peak_s": peak_t,
                                "slow_start": bool(profile.get("slow_start")),
                                "late_peak": bool(profile.get("late_peak")),
                                "gap": round(peak_e - intro_e, 1),
                            })
        disagreements.sort(key=lambda row: -row["max_gap"])
        profile_rows.sort(key=lambda row: -row["gap"])
        preview_deezer_tracks.sort(key=_resilience_sort_key)
        panel_only_tracks.sort(key=_resilience_sort_key)
        feature_report = {
            "covered": covered,
            "energy_covered": energy_covered,
            "deezer_covered": deezer_covered,
            "sources": dict(sorted(source_counts.items())),
            "mean_confidence": (
                round(confidence_sum / energy_covered, 3)
                if energy_covered else 0.0
            ),
            "disagreements": disagreements[:ex_cap],
            "disagreement_count": len(disagreements),
            "full_profiles": full_profiles,
            "snippet_profiles": snippet_profiles,
            "slow_start_count": sum(
                1 for row in profile_rows if row["slow_start"]),
            "late_peak_count": sum(
                1 for row in profile_rows if row["late_peak"]),
            "profile_examples": profile_rows[:ex_cap],
            "source_resilience": {
                "resilient": resilient,
                "resilient_local_file": resilient_local_file,
                "resilient_reccobeats": resilient_reccobeats,
                "resilient_both": resilient_both,
                "preview_only_itunes": preview_only_itunes,
                "preview_only_deezer": preview_only_deezer,
                "deezer_panel_only": deezer_panel_only,
                "uncovered": uncovered,
                "deezer_preview_total": deezer_preview_total,
                "preview_only_deezer_examples": [
                    _resilience_example(t)
                    for t in preview_deezer_tracks[:ex_cap]
                ],
                "deezer_panel_only_examples": [
                    _resilience_example(t)
                    for t in panel_only_tracks[:ex_cap]
                ],
            },
        }
    return {
        "features": feature_report,
        "total": total,
        "confidence_mean": round(score_sum / total, 1) if total else 0.0,
        "confidence_bands": {b: bands.get(b, 0)
                             for b in ("80-100", "60-79", "40-59", "0-39")},
        "missing": dict(missing_counts),
        "subgenre_known": sum(subgenre_counts.values()),
        "subgenres": sorted(subgenre_counts.items(),
                            key=lambda kv: (-kv[1], kv[0])),
        "markers": sorted(marker_counts.items(),
                          key=lambda kv: (-kv[1], kv[0])),
        "explicit_known": explicit_known,
        "nudged": len(nudged),
        "examples": example_rows,
    }


def format_data_quality(report: dict) -> list[str]:
    total = report["total"]
    lines = [
        f"Song data quality: {total} songs, mean confidence "
        f"{report['confidence_mean']}/100.",
        "Confidence bands: " + ", ".join(
            f"{band}: {count}"
            for band, count in report["confidence_bands"].items()),
    ]
    if report["missing"]:
        lines.append("Missing: " + ", ".join(
            f"{name} {count}" for name, count in
            sorted(report["missing"].items(), key=lambda kv: -kv[1])))
    lines.append(
        f"Subgenre recognised: {report['subgenre_known']}/{total}; "
        f"version markers on {sum(c for _m, c in report['markers'])} "
        f"marker hits; explicit/clean known: {report['explicit_known']}.")
    if report["markers"]:
        lines.append("Markers: " + ", ".join(
            f"{name} {count}" for name, count in report["markers"]))
    if report["subgenres"]:
        lines.append("Subgenres: " + ", ".join(
            f"{name} {count}" for name, count in report["subgenres"][:15]))
    lines.append(
        f"Energy nudge applies to {report['nudged']} songs "
        "(missing-BPM fallback only; BPM songs unchanged).")
    for ex in report["examples"]:
        why = ", ".join(([ex["subgenre"]] if ex["subgenre"] else [])
                        + ex["markers"])
        lines.append(
            f"  {ex['artist']} - {ex['title']}: "
            f"{ex['energy_before']} -> {ex['energy_after']} ({why})")
    feature_report = report.get("features")
    if feature_report is None:
        lines.append(
            "Measured features: no feature cache found "
            "(run fetch-features to build one).")
    else:
        sources = ", ".join(
            f"{name} {count}"
            for name, count in feature_report["sources"].items())
        lines.append(
            f"Measured features: {feature_report['covered']}/{total} songs "
            f"covered ({sources or 'no sources'}), mean fused confidence "
            f"{feature_report['mean_confidence']:.2f}, "
            f"{feature_report['disagreement_count']} source disagreements.")
        if feature_report.get("deezer_covered"):
            lines.append(
                f"Deezer panel data: {feature_report['deezer_covered']}/"
                f"{total} songs (bpm/gain only, no energy vote; "
                f"{feature_report.get('energy_covered', 0)} songs have "
                "a fused measured energy).")
        resilience = feature_report.get("source_resilience")
        if isinstance(resilience, Mapping):
            res_count = int(resilience.get("resilient", 0))
            res_local = int(resilience.get("resilient_local_file", 0))
            res_recco = int(resilience.get("resilient_reccobeats", 0))
            res_both = int(resilience.get("resilient_both", 0))
            pv_itunes = int(resilience.get("preview_only_itunes", 0))
            pv_deezer = int(resilience.get("preview_only_deezer", 0))
            dz_panel = int(resilience.get("deezer_panel_only", 0))
            uncov = int(resilience.get("uncovered", 0))
            dz_pv_total = int(resilience.get("deezer_preview_total", 0))
            lines.append("Source resilience (post-Deezer sunset):")
            lines.append(
                f"  Resilient (local_file/reccobeats): {res_count}/{total} "
                f"({_pct_text(res_count, total)}) "
                f"[local_file {res_local}, reccobeats {res_recco}, "
                f"both {res_both}]"
            )
            lines.append(
                f"  Preview-only (iTunes): {pv_itunes}/{total} "
                f"({_pct_text(pv_itunes, total)})"
            )
            lines.append(
                f"  Preview-only (Deezer fallback, cached): "
                f"{pv_deezer}/{total} ({_pct_text(pv_deezer, total)})"
            )
            lines.append(
                f"  Deezer panel-only (no energy vote): {dz_panel}/{total} "
                f"({_pct_text(dz_panel, total)})"
            )
            lines.append(
                f"  Uncovered (no measured features): {uncov}/{total} "
                f"({_pct_text(uncov, total)})"
            )
            if dz_pv_total:
                lines.append(
                    f"  Active Deezer-fallback previews: {dz_pv_total} "
                    "(cached; cannot re-fetch after Deezer API ends)."
                )
            for row in resilience.get("preview_only_deezer_examples") or ():
                lines.append(
                    f"  DEEZER-FALLBACK PREVIEW {row['artist']} - "
                    f"{row['title']} ({row['played_count']} plays)"
                )
            for row in resilience.get("deezer_panel_only_examples") or ():
                lines.append(
                    f"  DEEZER-ONLY PANEL {row['artist']} - {row['title']} "
                    f"({row['played_count']} plays)"
                )
            at_risk = pv_deezer + dz_panel
            if at_risk:
                noun = "song" if at_risk == 1 else "songs"
                lines.append(
                    f"  Tip: run local-file DSP or ReccoBeats to strengthen "
                    f"{at_risk} Deezer-dependent {noun} "
                    "(existing cached data stays usable)."
                )
        for row in feature_report["disagreements"]:
            votes = ", ".join(
                f"{name} {value:.0f}"
                for name, value in row["sources"].items())
            fused_text = (
                f"fused {row['fused_energy']:.0f} "
                if row["fused_energy"] is not None else ""
            )
            lines.append(
                f"  DISAGREE {row['artist']} - {row['title']}: "
                f"{fused_text}({votes})")
        if feature_report.get("full_profiles") or feature_report.get(
            "snippet_profiles"
        ):
            lines.append(
                f"Energy profiles: {feature_report['full_profiles']} full, "
                f"{feature_report['snippet_profiles']} snippet "
                f"(preview only, not intro data), "
                f"{feature_report['slow_start_count']} slow-start, "
                f"{feature_report['late_peak_count']} late-peak.")
            for row in feature_report["profile_examples"]:
                flags = ", ".join(
                    name for name, on in (
                        ("slow-start", row["slow_start"]),
                        ("late-peak", row["late_peak"]),
                    ) if on)
                peak_at = int(round(row["time_to_peak_s"]))
                lines.append(
                    f"  PROFILE {row['artist']} - {row['title']}: "
                    f"intro {row['intro_energy']:.0f}, "
                    f"peak {row['peak_energy']:.0f} at "
                    f"{peak_at // 60}:{peak_at % 60:02d}, "
                    f"outro {row['outro_energy']:.0f}, "
                    + (
                        f"fused {row['fused_energy']:.0f} "
                        if row["fused_energy"] is not None else ""
                    )
                    + f"({flags})")
    lines.append("Nothing was changed.")
    return lines


# ---------------------------------------------------------------------------
# Source Disagreement Inspector (read-only)
# ---------------------------------------------------------------------------

INSPECTOR_SOURCES: tuple[str, ...] = (
    "reccobeats",
    "apple_preview",
    "local_file",
    "deezer",
)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class _InspectorPalette:
    """Minimal ANSI palette that collapses to empty strings when disabled."""

    def __init__(self, enabled: bool) -> None:
        self.reset = "\033[0m" if enabled else ""
        self.bold = "\033[1m" if enabled else ""
        self.dim = "\033[2m" if enabled else ""
        self.cyan = "\033[36m" if enabled else ""
        self.yellow = "\033[33m" if enabled else ""
        self.red = "\033[31m" if enabled else ""
        self.bold_red = "\033[1;31m" if enabled else ""
        self.bold_yellow = "\033[1;33m" if enabled else ""

    def wrap(self, style: str, text: str) -> str:
        if not style:
            return text
        return f"{style}{text}{self.reset}"


def _visible_len(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def _box_card(title: str, rows: Sequence[str], pal: _InspectorPalette) -> list[str]:
    """Wrap rows in a Unicode box card with ANSI-safe alignment."""
    title_plain = f" {title} " if title else ""
    max_row = max((_visible_len(r) for r in rows), default=0)
    inner = max(68, max_row + 2, _visible_len(title_plain) + 2)
    if title_plain:
        dashes = max(1, inner - 1 - _visible_len(title_plain))
        top = (
            pal.wrap(pal.cyan, "╭─")
            + pal.wrap(pal.bold, title_plain)
            + pal.wrap(pal.cyan, "─" * dashes + "╮")
        )
    else:
        top = pal.wrap(pal.cyan, "╭" + "─" * inner + "╮")
    out = [top]
    for row in rows:
        pad = max(0, inner - 2 - _visible_len(row))
        out.append(
            pal.wrap(pal.cyan, "│")
            + " "
            + row
            + " " * pad
            + " "
            + pal.wrap(pal.cyan, "│")
        )
    out.append(pal.wrap(pal.cyan, "╰" + "─" * inner + "╯"))
    return out


def _bounded_loudness(value: object, lo: float = -90.0, hi: float = 20.0) -> float | None:
    parsed = _num(value)
    if parsed is None or not lo <= parsed <= hi:
        return None
    return parsed


def _extract_source_snapshot(
    source_name: str, feature: SourceFeature | None, *, role: str
) -> dict:
    if feature is None:
        return {
            "role": "missing",
            "energy": None,
            "confidence": None,
            "bpm": None,
            "loudness_db": None,
            "loudness_kind": None,
            "fetched_at": "",
            "note": "",
        }
    raw = feature.raw if isinstance(feature.raw, Mapping) else {}
    prov = feature.provenance if isinstance(feature.provenance, Mapping) else {}
    bpm: float | None = None
    loudness_db: float | None = None
    loudness_kind: str | None = None
    notes: list[str] = []

    if source_name == "reccobeats":
        bpm = _num_in_range(raw.get("tempo"), 20, 300)
        loudness_db = _bounded_loudness(raw.get("loudness"))
        loudness_kind = "dB" if loudness_db is not None else None
    elif source_name in ("apple_preview", "local_file"):
        bpm = _num_in_range(raw.get("tempo_bpm"), 20, 300)
        loudness_db = _bounded_loudness(raw.get("rms_dbfs"))
        loudness_kind = "dBFS" if loudness_db is not None else None
        if source_name == "apple_preview":
            if prov.get("preview_provider") == "deezer":
                notes.append("deezer-preview")
            if role == "replaced":
                notes.append("replaced by local_file")
        profile = _clean_profile(source_name, raw.get("profile"))
        if profile is not None:
            if profile.get("kind") == "full":
                if profile.get("slow_start"):
                    notes.append("slow-start")
                if profile.get("late_peak"):
                    notes.append("late-peak")
            elif profile.get("kind") == "snippet":
                notes.append("snippet")
    elif source_name == "deezer":
        bpm = _num_in_range(raw.get("bpm"), 40, 250)
        loudness_db = _num_in_range(raw.get("gain"), -40, 20)
        loudness_kind = "dB" if loudness_db is not None else None
        if prov.get("duration_verified") is False:
            notes.append("dur-unverified")

    return {
        "role": role,
        "energy": round(feature.energy, 1) if feature.energy is not None else None,
        "confidence": round(feature.confidence, 2),
        "bpm": round(bpm, 1) if bpm is not None else None,
        "loudness_db": round(loudness_db, 1) if loudness_db is not None else None,
        "loudness_kind": loudness_kind,
        "fetched_at": feature.fetched_at,
        "note": ", ".join(notes),
    }


def disagreement_inspector_report(
    tracks: Sequence[Track],
    raw_sources: Mapping[str, Sequence[SourceFeature]],
    *,
    cache_status: str = "ok",
    threshold: float = DISAGREE_GAP,
) -> dict:
    """Build a read-only side-by-side report for >threshold energy gaps.

    Unlike `data_quality_report`'s capped summary list, this returns
    every disagreeing track with ReccoBeats, Apple/Deezer preview,
    full local file (marking any replaced preview explicitly), and
    panel-only Deezer BPM/gain side-by-side.
    """
    rows: list[dict] = []
    covered = 0
    energy_covered = 0
    panel_flag_only_count = 0

    for track in tracks:
        sources = raw_sources.get(track.persistent_id) or ()
        fused = fuse_sources(sources)
        if fused is None:
            continue
        covered += 1
        if fused.energy is not None:
            energy_covered += 1
        is_disagreement = len(fused.sources) > 1 and fused.max_gap > threshold
        if not is_disagreement:
            if fused.panel_flags:
                panel_flag_only_count += 1
            continue

        by_source = {
            s.source: s for s in sources if s.source in INSPECTOR_SOURCES
        }
        voting_names = {s.source for s in fused.sources}
        panel_names = {s.source for s in fused.panel_sources}
        has_local = "local_file" in by_source

        snapshots: dict[str, dict] = {}
        for name in INSPECTOR_SOURCES:
            feature = by_source.get(name)
            if feature is None:
                role = "missing"
            elif name in voting_names:
                role = "vote"
            elif name in panel_names:
                role = "panel"
            elif name == "apple_preview" and has_local:
                role = "replaced"
            else:
                role = "unused"
            snapshots[name] = _extract_source_snapshot(
                name, feature, role=role
            )

        duration = _num(track.duration_seconds)
        lib_bpm = _num_in_range(track.bpm, 1, 400)
        rows.append({
            "persistent_id": track.persistent_id,
            "artist": track.artist,
            "title": track.name,
            "duration_seconds": (
                round(duration, 1) if duration is not None and duration > 0 else None
            ),
            "library_bpm": round(lib_bpm, 1) if lib_bpm is not None else None,
            "fused_energy": (
                round(fused.energy, 1) if fused.energy is not None else None
            ),
            "confidence": round(fused.confidence, 2),
            "max_gap": round(fused.max_gap, 1),
            "panel_flags": list(fused.panel_flags),
            "sources": snapshots,
        })

    rows.sort(
        key=lambda row: (
            -row["max_gap"],
            str(row["artist"]).lower(),
            str(row["title"]).lower(),
            str(row["persistent_id"]),
        )
    )
    return {
        "cache_status": cache_status,
        "threshold": threshold,
        "total": len(tracks),
        "covered": covered,
        "energy_covered": energy_covered,
        "disagreement_count": len(rows),
        "panel_flag_only_count": panel_flag_only_count,
        "rows": rows,
    }


def _fmt_num(value: object, fmt: str = "{:.0f}") -> str:
    parsed = _num(value)
    return fmt.format(parsed) if parsed is not None else "—"


def _fmt_bpm(value: object) -> str:
    parsed = _num(value)
    if parsed is None:
        return "—"
    if abs(parsed - round(parsed)) < 0.05:
        return f"{parsed:.0f}"
    return f"{parsed:.1f}"


def _fmt_loud(snap: Mapping) -> str:
    parsed = _num(snap.get("loudness_db"))
    if parsed is None:
        return "—"
    unit = snap.get("loudness_kind") or "dB"
    return f"{parsed:.1f} {unit}"


def format_disagreements(report: dict, use_color: bool = False) -> list[str]:
    """Render the read-only Source Disagreement Inspector report."""
    pal = _InspectorPalette(use_color)
    threshold = report.get("threshold", DISAGREE_GAP)
    cache_status = report.get("cache_status", "ok")
    count = report["disagreement_count"]
    total = report["total"]
    covered = report["covered"]
    energy_covered = report["energy_covered"]

    lines = [
        pal.wrap(
            pal.bold,
            f"Source Disagreement Inspector (>{threshold:g} energy pts): "
            f"{count} flagged across {energy_covered}/{total} energy-covered "
            f"songs ({covered} total cached).",
        ),
        pal.wrap(
            pal.dim,
            "Loud/Gain: dB/dBFS (more negative = quieter; "
            "Deezer gain is integrated loudness, panel-only).",
        ),
    ]
    if cache_status == "missing":
        lines.append(
            pal.wrap(
                pal.yellow,
                "No song-features.json cache found. Run "
                "`./run.sh fetch-features` to populate measured features.",
            )
        )
        lines.append("Nothing was changed.")
        return lines
    if cache_status == "unreadable":
        lines.append(
            pal.wrap(
                pal.bold_red,
                "WARNING: song-features.json could not be parsed "
                "(left untouched, not quarantined). Inspect or back it up "
                "before re-running fetch-features.",
            )
        )
        lines.append("Nothing was changed.")
        return lines

    if count == 0:
        lines.append(
            f"No source disagreements over {threshold:g} energy points found."
        )
    else:
        header = (
            f"{'Source':<13}  {'Role':<8}  {'Energy':>6}  "
            f"{'Conf':>5}  {'BPM':>6}  {'Loud/Gain':>11}  Note"
        )
        divider = (
            f"{'-' * 13}  {'-' * 8}  {'-' * 6}  "
            f"{'-' * 5}  {'-' * 6}  {'-' * 11}  {'-' * 12}"
        )
        for idx, row in enumerate(report["rows"], start=1):
            dur_val = _num(row.get("duration_seconds"))
            dur_text = _fmt_time(dur_val) if dur_val is not None and dur_val > 0 else "—"
            lib_bpm = _fmt_bpm(row.get("library_bpm"))
            fused_text = _fmt_num(row.get("fused_energy"), "{:.0f}")
            conf_text = _fmt_num(row.get("confidence"), "{:.2f}")
            gap_text = _fmt_num(row.get("max_gap"), "{:.1f}")
            title = (
                f"[{idx}/{count}] {row['artist']} - {row['title']} "
                f"({dur_text}, lib BPM {lib_bpm})"
            )
            card_rows = [
                pal.wrap(
                    pal.bold_red if float(row["max_gap"]) >= 40 else pal.bold_yellow,
                    f"Gap: {gap_text} pt  |  Fused energy: {fused_text}  "
                    f"|  Confidence: {conf_text}",
                ),
                pal.wrap(pal.dim, header),
                pal.wrap(pal.dim, divider),
            ]
            sources = row["sources"]
            for name in INSPECTOR_SOURCES:
                snap = sources[name]
                role = snap["role"]
                energy_cell = _fmt_num(snap.get("energy"), "{:.0f}")
                conf_cell = _fmt_num(snap.get("confidence"), "{:.2f}")
                bpm_cell = _fmt_bpm(snap.get("bpm"))
                loud_cell = _fmt_loud(snap)
                note_cell = snap.get("note") or "—"
                text = (
                    f"{name:<13}  {role:<8}  {energy_cell:>6}  "
                    f"{conf_cell:>5}  {bpm_cell:>6}  {loud_cell:>11}  {note_cell}"
                )
                if role in ("missing", "replaced"):
                    text = pal.wrap(pal.dim, text)
                elif role == "panel":
                    text = pal.wrap(pal.yellow, text)
                card_rows.append(text)
            if row.get("panel_flags"):
                card_rows.append(
                    pal.wrap(pal.yellow, "Flags: " + "; ".join(row["panel_flags"]))
                )
            lines.append("")
            lines.extend(_box_card(title, card_rows, pal))

    panel_only = int(report.get("panel_flag_only_count", 0))
    if panel_only > 0:
        lines.append("")
        lines.append(
            f"Note: {panel_only} other covered songs have tempo/loudness/"
            f"duration panel flags without a >{threshold:g}pt energy gap."
        )
    lines.append("Nothing was changed.")
    return lines
