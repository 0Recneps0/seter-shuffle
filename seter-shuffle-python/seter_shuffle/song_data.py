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
from typing import TYPE_CHECKING, Callable, Mapping, Sequence

from .tracks import Track

if TYPE_CHECKING:
    from .song_features import FusedFeatures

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
    segments = [m.group(1).lower() for m in _PAREN.finditer(track.name or "")]
    segments += [m.group(1).lower() for m in _PAREN.finditer(track.album or "")]
    if " - " in (track.name or ""):
        segments.append(track.name.rsplit(" - ", 1)[1].lower())
    # A live album often writes it without parentheses.
    album = (track.album or "").lower()
    if album.startswith("live at ") or album.startswith("live from "):
        segments.append("live")
    return segments


def song_data(track: Track) -> SongData:
    """Subgenre prior + version markers for one track. Pure."""
    genre = (track.genre or "").lower()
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
    if track.bpm is not None and track.bpm > 0:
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
    if track.year:
        score += 10
    else:
        missing.append("year")
    if (track.album or "").strip():
        score += 10
    else:
        missing.append("album")
    if track.duration_seconds:
        score += 15
    else:
        missing.append("duration")
    return score, tuple(missing)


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
        source_counts: Counter[str] = Counter()
        disagreements = []
        profile_rows = []
        full_profiles = snippet_profiles = 0
        confidence_sum = 0.0
        covered = 0
        energy_covered = 0
        deezer_covered = 0
        for track in tracks:
            fused = features.get(track.persistent_id)
            if fused is None:
                continue
            covered += 1
            if fused.energy is not None:
                energy_covered += 1
                confidence_sum += fused.confidence
            source_counts.update(s.source for s in fused.sources)
            source_counts.update(s.source for s in fused.panel_sources)
            if any(s.source == "deezer" for s in fused.panel_sources):
                deezer_covered += 1
            if fused.disagreement:
                disagreements.append({
                    "artist": track.artist, "title": track.name,
                    "fused_energy": (
                        round(fused.energy, 1)
                        if fused.energy is not None else None
                    ),
                    "confidence": round(fused.confidence, 2),
                    "max_gap": round(fused.max_gap, 1),
                    "sources": {
                        s.source: round(s.energy, 1)
                        for s in fused.sources if s.energy is not None
                    },
                })
            profile = fused.profile
            if profile is not None:
                if profile.get("kind") == "snippet":
                    snippet_profiles += 1
                elif profile.get("kind") == "full":
                    full_profiles += 1
                    if profile.get("slow_start") or profile.get("late_peak"):
                        profile_rows.append({
                            "artist": track.artist, "title": track.name,
                            "fused_energy": (
                                round(fused.energy, 1)
                                if fused.energy is not None else None
                            ),
                            "intro_energy": round(
                                float(profile["intro_energy"]), 1),
                            "peak_energy": round(
                                float(profile["peak_energy"]), 1),
                            "outro_energy": round(
                                float(profile["outro_energy"]), 1),
                            "time_to_peak_s": float(
                                profile["time_to_peak_s"]),
                            "slow_start": bool(profile.get("slow_start")),
                            "late_peak": bool(profile.get("late_peak")),
                            "gap": round(
                                float(profile["peak_energy"])
                                - float(profile["intro_energy"]), 1),
                        })
        disagreements.sort(key=lambda row: -row["max_gap"])
        profile_rows.sort(key=lambda row: -row["gap"])
        feature_report = {
            "covered": covered,
            "energy_covered": energy_covered,
            "deezer_covered": deezer_covered,
            "sources": dict(sorted(source_counts.items())),
            "mean_confidence": (
                round(confidence_sum / energy_covered, 3)
                if energy_covered else 0.0
            ),
            "disagreements": disagreements[: max(0, examples)],
            "disagreement_count": len(disagreements),
            "full_profiles": full_profiles,
            "snippet_profiles": snippet_profiles,
            "slow_start_count": sum(
                1 for row in profile_rows if row["slow_start"]),
            "late_peak_count": sum(
                1 for row in profile_rows if row["late_peak"]),
            "profile_examples": profile_rows[: max(0, examples)],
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
