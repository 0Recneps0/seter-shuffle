"""Flow ordering: a curated playlist that flows with the songs' vibes.

Ported from the experimental AppleScript Flow build (2026-10-28), with
one later change: the missing-BPM fallback (2026-10-28, see below).
Songs that DO have BPM score exactly as in the AppleScript build.

- ENERGY 5..100. With BPM, the BPM bands set the base and the old
  genre nudges, the single >=20 plays step, rating, and favorited
  nudges apply unchanged. Without BPM, the base is 50 and a fallback
  model applies instead (see `flow_energy`): an expanded genre map,
  tiered plays, rating, favorited, and a small skip-ratio penalty.
  The fallback spread is deliberately narrower than the BPM range:
  without a tempo, plays and genre are weak signals, and inventing a
  wide spread would be guessing a tempo, not measuring one.
- BPM IS NOT GUARANTEED. Apple Music does not analyse tempo for you:
  the BPM field comes from the track's own metadata, and it is often
  blank (rips, older files, sources that never wrote a tempo tag).
  A library full of missing BPM is normal metadata, not proof the
  dump failed; the `audit` command is how a Mac run tells the two
  apart (some BPM present = dump works, rest truly missing).
- GENRE GROUPS by substring matching, in this order: 1 rock/metal/punk/
  alternative, 2 hip-hop/rap/R&B, 3 pop/dance/electronic, 4 jazz/soul/
  funk/blues, 5 country/folk/americana, 6 classical/ambient/instrumental/
  lo-fi, 7 anything else, 8 gospel/christian/worship/praise/
  choir/choral,
  9 latin/reggaeton/salsa, 10 afrobeats/reggae, 11 soundtrack/score.
  Group 7 stays "anything else" (it predates groups 8-11). Related
  pairs: 1-3, 2-3, 4-6, 5-6, 8-4 (gospel-soul), 9-3 (latin-dance),
  10-3 (afrobeats-dance), 11-6 (soundtrack-instrumental). Genre is a
  weak energy signal, so every nudge is small and documented in
  `flow_energy`; no genre is treated as a tempo.
- WAVE ARC target: 45 at the start, 90 at the two-thirds peak, 40 at
  the end. (A 2-song Flow ends at the peak: the arc needs at least
  3 songs to rise and fall. That quirk is preserved, not fixed here,
  so the Python output matches the AppleScript output.)
- RELATIVE ARC, all-fallback pools only (2026-10-29 experimental):
  Spencer's 2026-10-29 audit showed a real library with BPM missing
  on 100% of tracks and fallback energies spanning only 47..68, so
  the fixed 45..90..40 arc aims at a peak the pool cannot reach and
  a tail below its floor. When every pool track is BPM-missing and
  the pool's energy range is at least 10, prepare_flow rescales the
  fixed arc into the pool's own [min, max] range instead: the start
  maps near the pool floor, the peak maps to the pool max, the end
  maps to the pool floor, so the wave rises and falls relative to
  what the pool can actually do. A pool with any BPM track keeps
  the fixed arc exactly, so BPM scoring stays byte-for-byte the
  AppleScript behaviour, and a narrow fallback range (<10) keeps
  the fixed arc rather than amplifying noise.
- GREEDY WALK, arc-first (2026-10-29 flow fix): each step picks the
  unused song with the lowest cost: |energy - arc target| + genre
  cost (0 same, 3 related, 8 otherwise) + year cost (0 same decade,
  2 adjacent decade, 4 otherwise) + 4 if its energy equals the
  previous pick's energy + 1000 if the artist appeared within the
  last `artist_spacing` picks, so spacing wins over vibe, best
  effort. The old genre cost (0/8/20) was the main flat-block cause:
  it outweighed the whole energy distance, so the walk stayed in
  one genre cluster at one energy for the first half and then
  jumped to a different cluster at the peak, a cliff instead of a
  wave. The smaller genre cost lets the arc target drive the walk
  while still preferring genre continuity on near-ties. On an exact
  cost tie, the walk prefers movement over library order: a genre
  group different from the previous pick first, then higher
  familiarity (plays, favorited, rating), then the earliest pool
  song, so the order is deterministic and flat-energy pools stop
  coming out in raw library order.
- DIRECTIONAL COST, arc-tracking (2026-11-05 experimental): the
  distance term alone is symmetric, so on a near-tie the walk could
  jump ahead of the arc on the rise (a hotter song than the target)
  or drop below it on the fall (a colder song than the target),
  making the actual sequence zigzag around the arc instead of
  tracking it. Each step now also adds a small +5 when the candidate
  sits on the wrong side of the target for the arc's direction at
  that position: above the target while the arc is rising, below it
  while the arc is falling. The direction comes from the arc targets
  themselves (next target vs current, previous target at the last
  slot), so the peak slot counts as falling and prefers not to
  undershoot the peak. +5 only breaks near-ties: a candidate 6+
  closer to the target still wins, and the 1000 artist-spacing
  penalty still wins over everything. A flat pool is unaffected:
  equal energies are penalised equally, so the ranking does not
  change.
- STRANDED-SONG RULE, arc-tracking (2026-11-17 experimental): the
  greedy walk is short-sighted about the tail. On the fall it can
  spend a slot on a cold song that fits a later target perfectly,
  leaving a hot song with no target left to land on, so the
  playlist ends on that hot song after the cold tail: a 7-song pool
  [40, 44, 56, 69, 72, 87, 91] came back [44, 56, 72, 91, 69, 40,
  87], ending on the 87. At each slot the walk now checks whether
  an unused song fits this slot clearly better than any later slot
  and fits no later slot well (best later fit >= 20 off, and >= 10
  worse than its fit now); such a stranded song is picked now, so
  the fall keeps falling. The thresholds keep the rule narrow:
  dense pools never trigger it, a pool with no cold tail at all is
  unchanged (the rule cannot invent one), and artist spacing (1000)
  still beats it (500), so a stranded song by a recently used
  artist still waits. The rescaled targets are used when arc_lo /
  arc_hi are set, so the rule fires under the relative arc too.
- ALBUM SPACING (2026-11-27 experimental): artist spacing cannot
  see albums. A soundtrack or compilation has a different artist
  on nearly every track, so the walk could play three songs from
  the same album in a row: they share genre, era, and energy, so
  they cluster even though no artist repeats. A track whose album
  appeared within the last `artist_spacing` picks costs the same
  1000 as a repeated artist, so album spacing wins over vibe and
  over the stranded rule, best effort like artist spacing: when
  every remaining song shares the album, all of them pay the same
  penalty and the ranking is unchanged. The album key is the raw
  album string NFKC-normalised, casefolded, with internal
  whitespace collapsed, so "Greatest Hits" and "greatest  hits"
  count as one album; a blank album never counts, so untagged
  tracks are never spaced against each other. The window is the
  same `artist_spacing` setting, so there is nothing new to
  configure; shuffle is unchanged.
- REPEAT-ARTIST / REPEAT-ALBUM COST (2026-12-18 experimental):
  spacing only keeps repeats apart, it does not stop one artist
  (or one soundtrack album) from filling the set a few slots
  apart: measured here, a dominant artist whose songs fit the
  arc took 17 of 50 picks, exactly the spacing limit, while 300
  other artists sat in the pool. The walk now charges an
  escalating cost for a fourth and later pick by the same artist,
  and the same for a fourth and later pick from the same album
  (blank keys never count; three free picks matches the
  Rediscover per-artist cap's default): +5 for the fourth, +10
  for the fifth, and so on. It is a soft cost, not a cap: a repeat that
  fits the arc clearly better than every alternative still wins,
  and a pool made of one artist ranks exactly as before because
  every candidate pays alike. The preview prints a variety line
  (distinct artists, max by one artist, max from one album) so
  the balance is visible without counting the list by hand.
- GENRE STREAK COST (2026-12-20 experimental): the genre term
  charges 0 for staying in the previous pick's group and 3/8 for
  switching, so once the walk lands in a group it never leaves
  while that group has arc-fitting songs: measured here, a pool
  half hip-hop and half rock (energies alike) came back 50 of 50
  one genre on every seed, and a four-genre pool still averaged a
  30-song single-genre run. Genre continuity is a vibe term, not
  a lock-in. The walk now charges escalating extra for extending
  a same-group run past four in a row (+6 for the fifth, +12 for
  the sixth, capped; see _genre_streak_cost), plus a share cost
  for a group already picked ahead of its share of the pool
  (see _genre_share_cost), so breaking a streak in a lopsided
  library does not hand half the set to a minority genre: a
  90/10 pool keeps about 84% majority genre with runs around 7,
  where a streak cap alone gave 58% and no cap gave 100% in a
  run of 50. The polish pass charges the same streak term per
  position (and its span rescore reaches far enough to see the
  charges a merged run creates after the moved span), so it
  cannot trade the blocks back into one long run to save genre
  transitions. Soft, not a cap: a run that fits the arc clearly
  better than every switch still extends, a one-genre pool
  ranks exactly as before (every candidate pays alike), and
  group 7 (anything else, including blank genre tags) never
  counts, because two untagged or obscure-genre songs are not
  known to share a genre. The variety line now ends with the
  longest known-genre run.
- VIBE SCORE, NOT A TEMPO (2026-10-29 flow fix): the fallback energy
  is renamed in spirit, not in code: it is a vibe/arc score built
  only from fields already in the library dump. It never claims to
  be BPM, and the BPM-present path is untouched. The fallback now
  also uses, in addition to the old genre group, tiered plays,
  rating, favorited, and skip penalty: genre raw-string subgroups
  inside group 8 (choir/choral calmer, worship/praise calmer,
  contemporary brighter), finer play-count tiers, finer skip-ratio
  bands plus a never-skipped bonus, a release-year era band, and,
  when the caller supplies a reference time, played-date recency
  and date-added newness. No field is invented, no network call is
  made, and no API key is involved.
- ELIGIBLE: checked (enabled) and not disliked. Unlike Rediscover,
  skip-heavy songs are NOT excluded: a Flow set is about vibe, and a
  skipped song can still fit the arc. This is deliberate and matches
  the AppleScript build. (The fallback energy model does give
  heavily-skipped songs a small penalty; that is a score, not an
  exclusion.)
- SKIP-RECENT (2026-12-03 experimental): with
  Settings.flow_skip_recent_days > 0, a song played within that many
  days of the run is left out of the pool, so Flow does not replay
  what he just heard. A song with no played date is never skipped,
  and a played date in the future counts as played today (the dump
  labels local wall-clock time as UTC, so a one-hour DST skew can
  push a just-played song an hour past "now"). When the skip would
  leave nothing eligible, prepare_flow falls back to the full
  eligible set with a stderr warning instead of failing the run:
  a small library where everything was played yesterday still
  gets a Flow set.
- TIME-AWARE ARC (2026-12-11 experimental): the arc used to advance
  by song count, so a set whose opening songs run long peaked late
  in listening time (song 33 of 50 can be 80% of the runtime) and a
  set of short openers peaked early. When at least 80% of the pool
  carries a usable duration, the walk now advances the arc by
  elapsed listening time instead: each slot aims at the shape's
  target for the fraction of the runtime already played, where the
  runtime is estimated as elapsed time plus one pool-median
  duration per remaining slot, so the estimate corrects itself as
  long or short picks land and the arc always completes on the
  last song (a picked song's duration is capped to
  [median/3, 3x median] so one interlude or one 20-minute track
  cannot skew the clock, and an unknown duration counts as the
  median). Below 80% coverage, or
  with no durations at all, the walk is the old count-based one
  exactly. The preview also prints the set's runtime when the
  ordered songs carry enough durations to estimate it honestly.
- SONG DATA NUDGE (2026-12-22 experimental, better-data direction):
  the fallback also adds song_data.data_nudge: a capped (-15..+15)
  subgenre prior from the raw genre string ("trap", "indie rock",
  "shoegaze" no longer score as their whole group) plus version
  markers read only from parentheticals and " - " suffixes
  ("(Acoustic)" -12, "(Live)" +4, remix +8, sped up +10, slowed
  -10, interlude -8), so an acoustic cut no longer scores like the
  studio version. No marker and no known subgenre scores exactly
  as before; the BPM-present path is untouched (a measured tempo
  outranks a text prior). `data-quality` reports coverage,
  confidence, and before/after examples for a dump.
- POOL: when more songs are eligible than `flow_pool_max`, the pool
  is drawn stratified by energy (see `draw_flow_pool`), not uniform
  random: a uniform draw over a library where hot or cold songs are
  rare can leave the pool with too few of them for the arc to rise
  or fall. Measured here before the fix, a 10,000-song library that
  is 98% mid-energy came back with the arc peaking at 63 instead of
  90 and ending at 63 instead of 33 on the worst of 30 seeds, while
  the stratified draw peaks at 93 and ends at 33 on every seed and
  changes nothing on a balanced library. Two Flow runs can therefore
  pick different songs from a big library.

An explicit rng makes the pool draw replayable in tests.
"""

from __future__ import annotations

import math
import random
import statistics
import sys
from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Callable, Mapping, Sequence

from .artists import album_key, artist_compare_key
from .runtime import (
    DURATION_COVERAGE_MIN as _DURATION_COVERAGE_MIN,
)
from .runtime import runtime_summary
from .runtime import usable_duration as _usable_duration
from .runtime import usable_durations as _usable_durations
from .settings import Settings
from .song_data import data_nudge
from .tracks import Track, dump_now


@dataclass(frozen=True)
class AiTag:
    """One AI-assigned vibe tag: energy 0..100 and an optional mood bucket."""

    energy: int
    mood: str | None = None


# Moods an AI tagger may return (ai_tags.MOODS mirrors this tuple) and
# which pairs sit next to each other on the vibe map. Same mood costs 0
# in the walk, a related mood costs half of Settings.ai_mood_cost, any
# other pair the full cost. Moods only matter when both neighbours have one.
MOODS: tuple[str, ...] = ("calm", "mellow", "upbeat", "driving", "dark", "euphoric")
_MOOD_RELATED: frozenset[frozenset[str]] = frozenset(
    frozenset(pair)
    for pair in (
        ("calm", "mellow"), ("mellow", "upbeat"), ("upbeat", "driving"),
        ("upbeat", "euphoric"), ("driving", "euphoric"), ("driving", "dark"),
        ("mellow", "dark"),
    )
)
_MOOD_NEIGHBORS: dict[str, frozenset[str]] = {
    mood: frozenset(
        other
        for pair in _MOOD_RELATED
        if mood in pair
        for other in pair
        if other != mood
    )
    for mood in MOODS
}


def mood_cost(a: str | None, b: str | None, full: int) -> float:
    """Walk cost between two moods: 0 same/unknown, full/2 related, else full."""
    if full <= 0 or a is None or b is None or a == b:
        return 0.0
    neighbors = _MOOD_NEIGHBORS.get(a)
    if neighbors is not None and b in neighbors:
        return full / 2.0
    return float(full)

# Substring groups, checked in this order (first match wins).
# Groups 1-6 are the original AppleScript groups; groups 8-11 were
# added for the missing-BPM fallback (2026-10-28) after Spencer's
# preview came back heavy on gospel/Christian tracks that matched
# nothing. Group 7 stays "anything else".
_GENRE_GROUPS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, ("metal", "punk", "rock", "alternative")),
    (2, ("hip-hop", "hip hop", "rap", "r&b", "rhythm")),
    (3, ("dance", "electronic", "edm", "pop")),
    (4, ("jazz", "soul", "funk", "blues")),
    (5, ("country", "folk", "americana")),
    (6, ("classical", "ambient", "instrumental", "lo-fi", "lofi", "chill")),
    (8, ("gospel", "christian", "worship", "praise", "ccm", "contemporary christian",
         "choir", "choral")),
    (9, ("latin", "reggaeton", "salsa", "bachata", "regional mexican", "corrido")),
    (10, ("afrobeats", "afrobeat", "amapiano", "reggae", "dancehall")),
    (11, ("soundtrack", "score", "musical", "broadway")),
)

# Groups 1-6 only, for the BPM-present path, which must score exactly
# as the AppleScript build did (a gospel BPM track previously scored
# with no genre nudge, and still does on that path).
_LEGACY_GENRE_GROUPS: tuple[tuple[int, tuple[str, ...]], ...] = _GENRE_GROUPS[:6]

_RELATED: frozenset[tuple[int, int]] = frozenset(
    {
        (1, 3), (3, 1), (2, 3), (3, 2), (4, 6), (6, 4), (5, 6), (6, 5),
        (8, 4), (4, 8), (9, 3), (3, 9), (10, 3), (3, 10), (11, 6), (6, 11),
    }
)

# Genre nudges. Legacy nudges are the AppleScript values, used
# unchanged on the BPM-present path. Fallback nudges reuse them for
# groups 1-6 and add small values for the new groups: gospel is
# near-mid (slow worship and energetic choir pull opposite ways, so
# the nudge stays tiny), latin and afrobeats are dance-adjacent but
# not as strong as EDM, soundtrack is a little below mid.
_LEGACY_GENRE_NUDGE: dict[int, int] = {1: 8, 2: 5, 3: 8, 4: -5, 5: -3, 6: -12}
_FALLBACK_GENRE_NUDGE: dict[int, int] = {
    **_LEGACY_GENRE_NUDGE, 7: 0, 8: -2, 9: 6, 10: 4, 11: -3,
}


_GENRE_OVERRIDES: tuple[tuple[str, int], ...] = (
    ("alternative rap", 2), ("alternative hip", 2), ("alternative r&b", 2),
    ("alternative folk", 5), ("alternative country", 5), ("dancehall", 10),
    ("alternative dance", 3), ("alternative electronic", 3),
    ("alternative soul", 4), ("alternative jazz", 4),
    ("lo-fi hip-hop", 6), ("lo-fi hip hop", 6),
    ("lofi hip-hop", 6), ("lofi hip hop", 6),
    ("pop country", 5),
)


def _group_with(groups: tuple[tuple[int, tuple[str, ...]], ...], genre: str | None) -> int:
    if not genre:
        return 7
    lowered = genre.lower() if isinstance(genre, str) else str(genre).lower()
    for group, needles in groups:
        if any(needle in lowered for needle in needles):
            return group
    return 7


@lru_cache(maxsize=1024)
def _genre_group_cached(lowered: str) -> int:
    for needle, group in _GENRE_OVERRIDES:
        if needle in lowered:
            return group
    return _group_with(_GENRE_GROUPS, lowered)


def genre_group(genre: str | None) -> int:
    """Genre group by substring matching (case-insensitive).

    Compound catalog genres are checked first: "Alternative Rap" and
    friends contain "alternative" and used to score as rock, and
    "Dancehall" contains "dance" and used to score as pop/dance.
    """
    if not genre:
        return 7
    lowered = genre.lower() if isinstance(genre, str) else str(genre).lower()
    return _genre_group_cached(lowered)


def genres_related(group_a: int, group_b: int) -> bool:
    """Same group, or one of the related pairs."""
    return group_a == group_b or (group_a, group_b) in _RELATED


# Precomputed 12x12 genre transition cost table for groups 0..11:
# 0 same, 3 related, 8 unrelated.
_GENRE_TRANS_COST: tuple[tuple[int, ...], ...] = tuple(
    tuple(
        0 if a == b else (3 if genres_related(a, b) else 8)
        for b in range(12)
    )
    for a in range(12)
)


def _played_tier(played_count: int) -> int:
    """Missing-BPM familiarity tier: small steps, not a tempo claim.

    Finer than the 2026-10-28 tiers (0/2/4/6/9): the old tiers gave
    every low-play gospel track the same tier, which is half of why
    the real list clumped at 48. The steps stay small so plays never
    masquerade as tempo.
    """
    if played_count <= 0:
        return 0
    if played_count == 1:
        return 1
    if played_count <= 3:
        return 2
    if played_count <= 7:
        return 3
    if played_count <= 14:
        return 4
    if played_count <= 24:
        return 6
    if played_count <= 39:
        return 8
    if played_count <= 69:
        return 10
    return 12


@lru_cache(maxsize=512)
def _gospel_subgroup_nudge_cached(lowered: str) -> int:
    if _genre_group_cached(lowered) != 8:
        return 0
    if "choir" in lowered or "choral" in lowered:
        return -4
    if "worship" in lowered or "praise" in lowered:
        return -2
    if "contemporary" in lowered:
        return 3
    return 0


def _gospel_subgroup_nudge(genre: str | None) -> int:
    """Vibe subgroup inside genre group 8, fallback path only.

    The old model gave every gospel/Christian track the same -2,
    which flattened a whole subculture into one energy. The raw
    genre string already distinguishes them, and the distinction is
    a vibe distinction (choir and worship read calmer, contemporary
    reads brighter), not a tempo measurement. Non-group-8 genres
    get 0 here; the group nudge already covers them.
    """
    if not genre:
        return 0
    lowered = genre.lower() if isinstance(genre, str) else str(genre).lower()
    return _gospel_subgroup_nudge_cached(lowered)


def _year_band(year: int | None) -> int:
    """Release-era band: recent eras read brighter, older read calmer.

    Calendar-year bands only, so the result never drifts with the
    clock. This is an era/vibe signal, not a tempo claim.
    """
    if year is None:
        return 0
    if year >= 2020:
        return 2
    if year >= 2010:
        return 1
    if year >= 2000:
        return 0
    if year >= 1990:
        return -1
    return -2


def _recency_nudge(track: Track, now: datetime | None) -> int:
    """Played-date / date-added nudge, only when `now` is supplied.

    Direct flow_energy calls without `now` stay deterministic (no
    recency contribution); prepare_flow supplies the real clock, and
    tests supply a fixed clock. Recently played reads as current,
    long-unplayed reads as stale, recently added reads as new.
    """
    if now is None:
        return 0
    nudge = 0
    if track.played_date is not None:
        days = (now - track.played_date).days
        if days < 0:
            days = 0
        if days <= 30:
            nudge += 3
        elif days <= 180:
            nudge += 1
        elif days > 730:
            nudge -= 2
    if track.date_added is not None:
        added_days = (now - track.date_added).days
        if 0 <= added_days <= 90:
            nudge += 2
    return nudge


def _skip_nudge(track: Track) -> int:
    """Skip-ratio band, fallback path only (BPM path has no skip term).

    Mostly-skipped tracks score lower, never-skipped well-played
    tracks score a little higher. Skip-heavy songs stay eligible;
    this is a score, not an exclusion.
    """
    total = track.played_count + track.skipped_count
    if total >= 3:
        ratio = track.skipped_count / total
        if ratio > 0.9:
            return -8
        if ratio > 0.5:
            return -5
        if ratio >= 0.25:
            return -2
    if track.played_count >= 10 and track.skipped_count == 0:
        return 2
    return 0


def familiarity(track: Track) -> int:
    """Tie-break familiarity: plays (capped) + favorited + rating stars."""
    return min(track.played_count, 100) + (25 if track.favorited else 0) + track.rating // 20


def _has_valid_bpm(bpm: object) -> bool:
    return (
        isinstance(bpm, (int, float))
        and not isinstance(bpm, bool)
        and math.isfinite(bpm)
        and bpm > 0
    )


def flow_energy(track: Track, now: datetime | None = None) -> int:
    """Vibe/energy score 5..100. Never a tempo claim when BPM is missing.

    With BPM: exactly the AppleScript formula (BPM bands, legacy
    genre nudges, single >=20 plays step, rating, favorited), and
    nothing else: no subgroup, year, recency, or skip term touches
    this path, so BPM-present scores are byte-for-byte unchanged.
    Without BPM: base 50, expanded genre nudge plus the group-8
    subgroup nudge, finer tiered plays, rating (3 stars +2,
    4-5 stars +5, 1-2 stars -10), favorited +5, finer skip bands
    plus a never-skipped bonus, a release-year era band, and, when
    `now` is supplied, played-date recency and date-added newness.
    Skip-heavy songs are still eligible; they just do not score
    like never-skipped ones.
    """
    if _has_valid_bpm(track.bpm):
        bpm = float(track.bpm)  # type: ignore[arg-type]
        if bpm < 80:
            energy = 25
        elif bpm < 100:
            energy = 40
        elif bpm < 120:
            energy = 55
        elif bpm < 140:
            energy = 75
        elif bpm < 160:
            energy = 85
        else:
            energy = 95
        energy += _LEGACY_GENRE_NUDGE.get(
            _group_with(_LEGACY_GENRE_GROUPS, track.genre), 0
        )
        if track.played_count >= 20:
            energy += 5
        if track.rating >= 80:
            energy += 5
        elif 1 <= track.rating <= 40:
            energy -= 10
        if track.favorited:
            energy += 5
        return max(5, min(100, energy))
    energy = 50
    energy += _FALLBACK_GENRE_NUDGE.get(genre_group(track.genre), 0)
    energy += _gospel_subgroup_nudge(track.genre)
    energy += _played_tier(track.played_count)
    if track.rating >= 80:
        energy += 5
    elif track.rating >= 60:
        energy += 2
    elif 1 <= track.rating <= 40:
        energy -= 10
    if track.favorited:
        energy += 5
    energy += _skip_nudge(track)
    energy += data_nudge(track)
    energy += _year_band(track.year)
    energy += _recency_nudge(track, now)
    return max(5, min(100, energy))


# Flow arc shapes (2026-12-02 experimental): the energy path the
# walk aims at. arc is the original fixed 45..90..40 rise-then-fall;
# rise climbs steadily 40..90, fall winds down steadily 90..40, and
# wave runs two peaks (45..90..55..90..40). Anything unknown reads
# as arc, so a bad setting can never break Flow.
FLOW_SHAPES: tuple[str, ...] = ("arc", "rise", "fall", "wave")


def normalize_flow_shape(shape: str | None) -> str:
    """A Flow shape name, lowercased; anything unknown reads as arc."""
    if shape in FLOW_SHAPES:
        return shape
    if shape is None:
        return "arc"
    cleaned = str(shape).strip().lower()
    return cleaned if cleaned in FLOW_SHAPES else "arc"


# Keyframes for the wave shape: (fraction through the list, target).
_WAVE_KEYFRAMES: tuple[tuple[float, float], ...] = (
    (0.0, 45.0),
    (0.25, 90.0),
    (0.5, 55.0),
    (0.75, 90.0),
    (1.0, 40.0),
)


def flow_target_energy(position: int, total: int, shape: str = "arc") -> float:
    """Arc target at 1-based `position` of `total`, for a shape.

    arc (the default, unchanged): 45..90..40, rising for the first
    two thirds, then falling. rise: a steady 40..90 climb. fall: a
    steady 90..40 wind-down. wave: two peaks, 45..90..55..90..40.
    """
    if total <= 1:
        return 50.0
    shape = normalize_flow_shape(shape)
    if shape == "rise":
        return 40.0 + 50.0 * (position - 1) / (total - 1)
    if shape == "fall":
        return 90.0 - 50.0 * (position - 1) / (total - 1)
    if shape == "wave":
        frac = (position - 1) / (total - 1)
        for (f0, e0), (f1, e1) in zip(_WAVE_KEYFRAMES, _WAVE_KEYFRAMES[1:]):
            if f0 <= frac <= f1:
                if f1 == f0:
                    return e1
                return e0 + (e1 - e0) * (frac - f0) / (f1 - f0)
        return 40.0
    rise_end = (total * 2) // 3
    rise_end = max(2, min(total, rise_end))
    if position <= rise_end:
        if rise_end == 1:  # unreachable given the clamp; kept for parity
            return 90.0
        return 45.0 + 45.0 * (position - 1) / (rise_end - 1)
    if total == rise_end:
        return 90.0
    return 90.0 - 50.0 * (position - rise_end) / (total - rise_end)


def flow_target_energy_fraction(frac: float, shape: str = "arc") -> float:
    """Arc target at a fraction (0..1) through the set, for a shape.

    The time-aware twin of flow_target_energy: the same shapes read
    by elapsed fraction instead of song position, so the peak lands
    at two thirds of the listening time rather than two thirds of
    the song count. arc peaks at frac 2/3 (45..90..40), rise climbs
    40..90, fall winds down 90..40, wave runs its keyframes.
    Fractions outside 0..1 clamp to the ends.
    """
    frac = max(0.0, min(1.0, frac))
    shape = normalize_flow_shape(shape)
    if shape == "rise":
        return 40.0 + 50.0 * frac
    if shape == "fall":
        return 90.0 - 50.0 * frac
    if shape == "wave":
        for (f0, e0), (f1, e1) in zip(_WAVE_KEYFRAMES, _WAVE_KEYFRAMES[1:]):
            if f0 <= frac <= f1:
                if f1 == f0:
                    return e1
                return e0 + (e1 - e0) * (frac - f0) / (f1 - f0)
        return 40.0
    peak_frac = 2.0 / 3.0
    if frac <= peak_frac:
        return 45.0 + 45.0 * frac / peak_frac
    return 90.0 - 50.0 * (frac - peak_frac) / (1.0 - peak_frac)


def flow_arc_summary(energies: Sequence[int]) -> str | None:
    """One-line summary of a Flow order's energy arc, for previews only.

    The preview prints only the first `preview_show` songs, so a flat
    first page used to hide whether the full order actually rises and
    falls. This line covers the whole ordered list: its size, its
    energy range, its first and last energies, and where the peak
    lands (the first position at the maximum, 1-based). It changes
    nothing: it only describes an order already computed.
    """
    if not energies:
        return None
    peak = max(energies)
    peak_pos = list(energies).index(peak) + 1
    noun = "song" if len(energies) == 1 else "songs"
    return (
        f"Flow arc: {len(energies)} {noun}, energies "
        f"{min(energies)}..{peak}, starts {energies[0]}, "
        f"peaks {peak} at #{peak_pos}, ends {energies[-1]}."
    )


def flow_arc_chart(energies: Sequence[int], width: int = 40, height: int = 8) -> list[str] | None:
    """ASCII chart of a Flow order's energy arc, for previews only.

    One marker per position bucket, top row highest energy, so the
    shape of the whole order is visible at a glance instead of only
    in the summary line's numbers. Songs sharing a column (a long
    order in a narrow chart) show their highest energy, so a peak is
    never hidden by bucketing. A flat order draws one horizontal
    line on the middle row. It changes nothing: it only describes
    an order already computed. Returns None for an empty order.
    """
    if not energies:
        return None
    width = max(1, int(width))
    height = max(1, int(height))
    n = len(energies)
    columns: list[int | None] = [None] * width
    for i, energy in enumerate(energies):
        col = min(width - 1, i * width // n)
        if columns[col] is None or energy > columns[col]:
            columns[col] = energy
    lo = min(energies)
    hi = max(energies)
    if lo == hi:
        mid = height // 2
        return [
            "".join(
                "█" if (energy is not None and row == mid) else " "
                for energy in columns
            ).rstrip()
            for row in range(height)
        ]
    rows = []
    for row in range(height):
        band_lo = lo + (height - 1 - row) * (hi - lo) / height
        band_hi = lo + (height - row) * (hi - lo) / height
        line = []
        for energy in columns:
            if energy is None:
                line.append(" ")
            elif row == 0:
                line.append("█" if band_lo <= energy <= band_hi else " ")
            else:
                line.append("█" if band_lo <= energy < band_hi else " ")
        rows.append("".join(line).rstrip())
    return rows


# Time-aware arc (see the TIME-AWARE ARC docstring above): the walk
# only trusts durations when most of the pool carries one. Below
# this coverage the missing durations could be exactly the long or
# short songs that move the clock, so the old count-based arc wins.
# The coverage rule and the usable-duration filter live in
# runtime.py, shared with the shuffle/Rediscover runtime lines
# (2026-12-19 experimental), and are imported above under their
# old private names.


def flow_runtime_summary(tracks: Sequence[Track]) -> str | None:
    """One-line runtime of a Flow order, for previews only.

    The shared runtime_summary (runtime.py) under the Flow label,
    so Flow, shuffle, and Rediscover previews all estimate
    listening time the same way. It changes nothing.
    """
    return runtime_summary(tracks, "Flow")


# Rough-transition threshold: the same energy jump the polish pass
# starts charging for (jumps past 15 between neighbours). A jump at
# or under it is a normal step along the arc, not a cliff.
ROUGH_TRANSITION_JUMP = 15


def flow_transition_report(
    tracks: Sequence[Track],
    energies: Sequence[int],
    threshold: int = ROUGH_TRANSITION_JUMP,
    limit: int = 5,
) -> list[str] | None:
    """The roughest song-to-song energy jumps in a Flow order.

    The arc summary and chart describe the whole shape, but neither
    names where the order actually lurches: one 40-point cliff hides
    inside a smooth-looking chart bucket. This report lists every
    neighbouring pair whose energies differ by more than `threshold`
    (the jump size the polish pass already treats as rough), worst
    first, capped at `limit`, each with its positions and both songs
    so the spot can be found in the playlist. A smooth order gets
    one line saying so, with its biggest jump, instead of silence
    that could mean the check never ran. Print-only: it describes an
    order already computed and changes nothing. Returns None when
    there is no pair to judge (fewer than two songs, or energies
    that do not line up with the tracks).
    """
    if len(tracks) < 2 or len(energies) != len(tracks):
        return None
    jumps = [
        (abs(energies[i + 1] - energies[i]), i)
        for i in range(len(tracks) - 1)
    ]
    rough = sorted(
        (jump for jump in jumps if jump[0] > threshold),
        key=lambda jump: (-jump[0], jump[1]),
    )
    if not rough:
        biggest = max(jump for jump, _ in jumps)
        return [
            f"Flow transitions: no rough jumps "
            f"(biggest step {biggest} energy, rough is over {threshold})."
        ]
    noun = "jump" if len(rough) == 1 else "jumps"
    lines = [
        f"Flow transitions: {len(rough)} rough {noun} "
        f"(over {threshold} energy), worst first:"
    ]
    for jump, i in rough[: max(1, int(limit))]:
        before, after = tracks[i], tracks[i + 1]
        lines.append(
            f"  #{i + 1} {before.artist} - {before.name} "
            f"(energy {energies[i]}) -> #{i + 2} {after.artist} - "
            f"{after.name} (energy {energies[i + 1]}), jump {jump}"
        )
    hidden = len(rough) - (len(lines) - 1)
    if hidden > 0:
        lines.append(f"  ... and {hidden} more rough "
                     f"{'jump' if hidden == 1 else 'jumps'}")
    return lines


def flow_variety_summary(
    tracks: Sequence[Track],
    featuring_is_same_artist: bool = True,
    split_collabs: bool = False,
) -> str | None:
    """One-line variety summary of a Flow order, for previews only.

    The arc summary, chart, and transition report describe the
    energy shape, but none of them say whether one artist filled
    the set: spacing keeps repeats apart, so a dominant artist is
    spread through the list and easy to miss in the first
    `preview_show` songs. This line covers the whole ordered
    list: distinct artists, the most songs by one artist, the
    most from one album, and the longest run of one known genre
    group in a row, counted with the same artist/album/genre keys
    the walk spaces and charges repeats and streaks by. Blank
    artist/album tags never count, and neither does genre group
    7 (anything else, blank tags included); a clause with nothing
    to count is left out, and an order with nothing named returns
    None rather than a line of zeroes. It changes nothing.
    """
    if not tracks:
        return None
    per_artist: dict[str, int] = {}
    per_album: dict[str, int] = {}
    longest_genre_run = 0
    genre_run = 0
    prev_genre_group: int | None = None
    for track in tracks:
        key = artist_compare_key(
            track.artist, featuring_is_same_artist, split_collabs
        )
        if key != "":
            per_artist[key] = per_artist.get(key, 0) + 1
        album = album_key(track.album)
        if album != "":
            per_album[album] = per_album.get(album, 0) + 1
        group = genre_group(track.genre)
        if group == _UNKNOWN_GENRE_GROUP:
            genre_run = 0
            prev_genre_group = None
        elif group == prev_genre_group:
            genre_run += 1
        else:
            genre_run = 1
            prev_genre_group = group
        longest_genre_run = max(longest_genre_run, genre_run)
    parts = []
    if per_artist:
        noun = "artist" if len(per_artist) == 1 else "artists"
        parts.append(f"{len(per_artist)} {noun}")
        parts.append(f"max {max(per_artist.values())} by one artist")
    if per_album:
        parts.append(f"max {max(per_album.values())} from one album")
    if longest_genre_run:
        parts.append(f"longest genre run {longest_genre_run}")
    if not parts:
        return None
    return "Flow variety: " + ", ".join(parts) + "."


def _rescale_arc_target(
    fixed: float, arc_lo: int | None, arc_hi: int | None
) -> float:
    if arc_lo is None or arc_hi is None or arc_hi - arc_lo < 10:
        return fixed
    return arc_lo + (fixed - 40.0) / 50.0 * (arc_hi - arc_lo)


def _arc_target(
    position: int, total: int, arc_lo: int | None, arc_hi: int | None,
    shape: str = "arc",
) -> float:
    """Arc target at a position, optionally rescaled to [arc_lo, arc_hi].

    Every shape's fixed targets run inside 40..90, so the rescale
    is lo + (fixed - 40) / 50 * (hi - lo) for any shape: the fixed
    start lands near the pool floor, the fixed peak lands on the
    pool max, and the fixed end lands on the pool floor. A missing
    bound or a range under 10 keeps the fixed target unchanged.
    """
    return _rescale_arc_target(
        flow_target_energy(position, total, shape), arc_lo, arc_hi
    )


def _arc_direction(
    position: int, total: int, arc_lo: int | None, arc_hi: int | None,
    shape: str = "arc",
) -> int:
    """Arc direction at a 1-based position: +1 rising, -1 falling, 0 flat.

    Compares the arc target at this position with the next one (with
    the previous one at the last slot, where there is no next). The
    peak slot therefore counts as falling, since the target after it
    is lower. A single-song Flow has no direction. The rescaled
    targets are used when arc_lo/arc_hi are set, so the direction
    matches what the walk actually aims at.
    """
    if total <= 1:
        return 0
    current = _arc_target(position, total, arc_lo, arc_hi, shape)
    if position < total:
        # Direction of travel out of this slot: toward the next target.
        nxt = _arc_target(position + 1, total, arc_lo, arc_hi, shape)
        if nxt > current:
            return 1
        if nxt < current:
            return -1
        return 0
    # Last slot: no next target, so the direction is the direction of
    # arrival: the current target compared with the previous one.
    prev = _arc_target(position - 1, total, arc_lo, arc_hi, shape)
    if current > prev:
        return 1
    if current < prev:
        return -1
    return 0


def _arc_target_fraction(
    frac: float, arc_lo: int | None, arc_hi: int | None,
    shape: str = "arc",
) -> float:
    """Arc target at an elapsed fraction, optionally rescaled.

    The time-aware twin of _arc_target: same rescale rule, read by
    fraction of expected runtime instead of song position.
    """
    return _rescale_arc_target(
        flow_target_energy_fraction(frac, shape), arc_lo, arc_hi
    )


def _arc_direction_fraction(
    frac: float, step: float, arc_lo: int | None, arc_hi: int | None,
    shape: str = "arc", last: bool = False,
) -> int:
    """Arc direction at an elapsed fraction: +1 rising, -1 falling.

    Compares the target at `frac` with the target one typical song
    later (`frac + step`), or one typical song earlier at the last
    slot, mirroring _arc_direction so the peak still counts as
    falling.
    """
    current = _arc_target_fraction(frac, arc_lo, arc_hi, shape)
    other = _arc_target_fraction(
        frac - step if last else frac + step, arc_lo, arc_hi, shape
    )
    if last:
        if current > other:
            return 1
        if current < other:
            return -1
        return 0
    if other > current:
        return 1
    if other < current:
        return -1
    return 0


class _FlowClock:
    """Elapsed-listening-time model for the time-aware arc.

    Built from the pool's durations when at least 80% of the pool
    carries a usable one and the set has at least 3 songs; otherwise
    `active` is False and the walk stays count-based, exactly as
    before. The runtime estimate is self-correcting: elapsed time
    plus one pool-median duration per remaining slot. A fixed
    estimate (total x median) fails when the songs the arc actually
    picks run systematically long or short, ending the set still
    near the peak or flat long before the end; the remaining-slots
    estimate shrinks as picks land, so the fraction always reaches
    the end of the shape on the last song. A picked song advances
    the clock by its duration capped to [median/3, 3x median] (an
    unknown duration counts as the median), so one interlude or one
    very long track moves the arc without hijacking it.
    """

    def __init__(
        self,
        durations: Sequence[float | None] | None,
        pool_size: int,
        total: int,
    ) -> None:
        self.active = False
        self.median = 0.0
        self.elapsed = 0.0
        self._capped: list[float] = []
        if durations is None or len(durations) != pool_size or total < 3:
            return
        known = _usable_durations(durations)
        if len(known) < _DURATION_COVERAGE_MIN * pool_size:
            return
        self.median = statistics.median(known)
        if self.median <= 0:
            return
        lo, hi = self.median / 3.0, self.median * 3.0
        self._capped = [
            min(hi, max(lo, usable))
            if (usable := _usable_duration(d)) is not None
            else self.median
            for d in durations
        ]
        self.active = True

    def _estimated_runtime(self, remaining: int) -> float:
        return self.elapsed + remaining * self.median

    def slot_fraction(self, remaining: int) -> float:
        """Fraction of the estimated runtime at this slot's midpoint.

        `remaining` counts this slot. The midpoint of a typical song
        starting now, so the first slot aims just past the shape's
        start and the last just short of its end, the way a song
        occupies an interval rather than a point.
        """
        return (self.elapsed + self.median / 2.0) / self._estimated_runtime(
            remaining
        )

    def step_fraction(self, remaining: int) -> float:
        """One typical song as a fraction of the estimated runtime."""
        return self.median / self._estimated_runtime(remaining)

    def advance(self, pool_index: int) -> None:
        self.elapsed += self._capped[pool_index]

    def fraction_targets(
        self,
        order: Sequence[int],
        arc_lo: int | None,
        arc_hi: int | None,
        shape: str,
    ) -> list[float]:
        """Arc target for each position of a finished order, by time.

        Replays the clock over `order` from zero elapsed, so the
        polish pass can score a candidate order against the same
        time-aware targets the walk aimed at. Only meaningful when
        `active`; the caller checks that first.
        """
        elapsed = 0.0
        targets = []
        total = len(order)
        for position, pool_index in enumerate(order, start=1):
            remaining = total - position + 1
            runtime = elapsed + remaining * self.median
            frac = (elapsed + self.median / 2.0) / runtime
            targets.append(
                _arc_target_fraction(frac, arc_lo, arc_hi, shape)
            )
            elapsed += self._capped[pool_index]
        return targets

    def fraction_targets_range(
        self,
        order: Sequence[int],
        lo: int,
        hi: int,
        elapsed_at_lo: float,
        arc_lo: int | None,
        arc_hi: int | None,
        shape: str,
    ) -> dict[int, float]:
        """Arc targets for positions lo..hi of an order, by time.

        `elapsed_at_lo` is the capped listening time before
        position lo. The polish pass scores only the span a swap
        can affect; recomputing every target for every candidate
        made a 400-song time-aware set take ~10s.
        """
        elapsed = elapsed_at_lo
        total = len(order)
        targets = {}
        for position in range(lo, hi + 1):
            remaining = total - position
            runtime = elapsed + remaining * self.median
            frac = (elapsed + self.median / 2.0) / runtime
            targets[position] = _arc_target_fraction(
                frac, arc_lo, arc_hi, shape
            )
            elapsed += self._capped[order[position]]
        return targets

    def capped_duration(self, pool_index: int) -> float:
        return self._capped[pool_index]


# Wrong-side-of-the-arc cost (see the DIRECTIONAL COST docstring
# above). Small on purpose: it breaks near-ties toward a smoother
# climb and fall, never overruling a clearly closer arc match (a
# candidate 6+ closer still wins) or artist spacing (1000).
_DIRECTION_PENALTY = 5

# Stranded-song rule (see the STRANDED-SONG RULE docstring above).
# A song is stranded at a slot when its best fit among the later
# targets is bad (>= _STRANDED_MIN_LATER_MISS off) and clearly
# worse than its fit at this slot (>= _STRANDED_IMPROVEMENT worse),
# so picking anything else now wastes the song's last good home.
# _STRANDED_PENALTY sits between the vibe terms (at most ~21
# combined) and artist spacing (1000): it forces the stranded pick
# over any vibe consideration, but spacing still wins over it.
_STRANDED_MIN_LATER_MISS = 20
_STRANDED_IMPROVEMENT = 10
_STRANDED_PENALTY = 500


# Album spacing (see the ALBUM SPACING docstring above). Same value
# as the artist-spacing penalty on purpose: a repeated album wins
# over vibe and over the stranded rule, exactly like a repeated
# artist, and both are best effort.
_ALBUM_SPACING_PENALTY = 1000


# Repeat-artist / repeat-album cost (see the REPEAT cost docstring
# above). The first _REPEAT_FREE_PICKS picks by one artist (or from
# one album) are free; each further pick costs _REPEAT_STEP more
# than the last (+5, +10, +15, ...; three free picks matches the
# Rediscover per-artist cap's default), so variety wins near-ties and
# keeps winning by more as one name fills the set, while a repeat
# that fits the arc clearly better than any alternative still
# lands. Far below spacing (1000) and the stranded rule (500) on
# purpose: those still win over variety.
_REPEAT_FREE_PICKS = 3
_REPEAT_STEP = 5


def _repeat_cost(already_picked: int) -> int:
    """Walk cost for one more pick by an artist/album already in the set."""
    if already_picked < _REPEAT_FREE_PICKS:
        return 0
    return (already_picked - _REPEAT_FREE_PICKS + 1) * _REPEAT_STEP


# Genre streak cost (see the GENRE STREAK docstring above). The
# first _GENRE_STREAK_FREE picks of one genre group in a row are
# free; extending the run costs _GENRE_STREAK_STEP more each time
# (+6 for the fifth, +12 for the sixth, ...), so the fifth song
# already costs about a genre switch (3 related, 8 unrelated) and
# the sixth clearly more, while a run whose songs fit the arc
# clearly better than every switch can still extend. The charge
# caps at _GENRE_STREAK_MAX_RUN so a very long run (a one-genre
# pool, where every candidate pays alike and the ranking must not
# change) cannot grow into spacing/stranded territory. Group 7
# never counts: it is the anything-else bucket, blank tags
# included, so its songs are not known to share a genre.
_GENRE_STREAK_FREE = 4
_GENRE_STREAK_STEP = 6
_GENRE_STREAK_MAX_RUN = _GENRE_STREAK_FREE + 8
_UNKNOWN_GENRE_GROUP = 7


def _genre_streak_cost(run_before: int) -> int:
    """Cost of extending a same-genre run of `run_before` picks by one.

    The walk charges this for a candidate in the previous pick's
    group; the polish pass charges the same value at each position
    whose immediately preceding run is `run_before` long, so the
    two agree on what a run of any length costs in total.
    """
    if run_before < _GENRE_STREAK_FREE:
        return 0
    capped = min(run_before, _GENRE_STREAK_MAX_RUN)
    return (capped - _GENRE_STREAK_FREE + 1) * _GENRE_STREAK_STEP


# Genre share cost (same build): a streak cap alone equalises
# block sizes, so a library that is 90% one genre would still
# come back near half minority genre, because once the walk
# switches, staying in the minority group is free for a whole
# block. The walk therefore also charges a candidate whose
# genre group is already picked ahead of its share of the pool:
# excess picks over share x known-genre picks, times the step.
# In a balanced pool a run's excess grows half a pick per song
# and the cost passes a genre switch around the fifth song; in a
# 90/10 pool the majority genre's excess grows a tenth of a pick
# per song (the streak cap is what eventually breaks its run)
# and the minority genre is charged back after a song or two, so
# the set roughly keeps the pool's proportions. Walk-only, like
# the repeat cost: polish reorders the picked set and cannot
# change genre counts. Group 7 never counts, on either side.
_GENRE_SHARE_STEP = 3.0


def _genre_share_cost(
    picked_count: int, known_picked: int, pool_share: float
) -> float:
    """Walk cost for one more pick from a genre ahead of its pool share."""
    excess = (picked_count + 1) - pool_share * (known_picked + 1)
    return _GENRE_SHARE_STEP * excess if excess > 0 else 0.0


# Polish pass (2026-12-12): the greedy walk picks each slot without
# knowing what the next slots will need, so a finished order can
# hold a swap that is plainly better: two nearby songs traded places
# would sit closer to the arc, or remove a jarring energy jump the
# walk accepted because each pick looked right on its own. After
# the walk, nearby pairs (within _POLISH_WINDOW positions) are tried
# as swaps and a swap is kept only when it strictly lowers the
# order's total cost: arc miss per song, plus the same transition
# terms the walk charges (genre, year, flat repeat, mood), plus
# _POLISH_JUMP_WEIGHT per point of energy jump past
# _POLISH_JUMP_FREE between neighbours, plus the spacing penalties
# for an artist or album repeated inside the spacing window. The
# jump term lives only here, not in the walk: measured 2026-12-12,
# charging it during the walk bought almost no smoothness and cost
# real arc accuracy (bimodal pool arc RMS 8.8 -> 10.6), because the
# walk cannot see that a later song would have bridged the gap.
# The polish pass can see it, and because it only accepts strict
# improvements it can never make the order worse by this cost, and
# spacing clashes (1000 each) can only stay or fall. Passes repeat
# until a full pass finds no improving swap, capped at
# _POLISH_MAX_PASSES so a huge set stays fast.
#
# Relocate moves (2026-12-15): a swap trades two songs' places, so
# every song between them stays put. Some orders no single swap can
# fix are one relocation away: a song sitting a few slots from where
# it belongs, where moving it there (and shifting the songs between
# by one) lowers the cost but trading it with the song at its home
# slot does not, because that song then lands in the wrong place.
# The polish therefore also tries relocating each interior song up
# to _POLISH_RELOCATE_WINDOW positions either way, under exactly
# the swap rules: strict cost improvement only, opener and closer
# never move, no new back-to-back artist or album repeat. The two
# move kinds run in phases, not interleaved: swaps converge first,
# then relocations, then swaps again, alternating until neither
# improves. Interleaving measured worse than swap-only on some
# pools (an early relocation can block a better swap sequence, and
# greedy paths are not interchangeable); phases guarantee the
# result never costs more than the swap-only polish, because the
# first phase is that polish exactly and every later move strictly
# lowers the cost.
# Measured 2026-12-15 on synthetic pools (30 seeds each, 50 picked,
# relocation applied after the swap polish had converged): a small
# 60-song pool's cost fell a further 5.96 on average (22 of 30 runs
# improved, 2.33 moves per run), a bimodal cold/hot pool fell 7.67
# (18 of 30), a dense 200-song pool barely moved (0.28, 5 of 30),
# which is the honest shape: relocation earns its keep exactly
# where the pool is too thin for swaps to fix the order.
#
# Reverse moves (2026-12-16): a short run can sit backwards as a
# whole, descending where the arc climbs (or climbing where it
# falls), even when no single swap or relocation of one song in
# it helps, because fixing one song at a time breaks its
# neighbours. Reversing an interior run of 3 to 7 songs flips the
# whole run at once. Same rules as the other moves: strict cost
# improvement only, opener and closer never move, no new
# back-to-back artist or album repeat, and it runs as its own
# phase after swaps and relocations have converged, then the
# phases repeat until none improves, so the result can never cost
# more than the swap+relocate polish. Measured 2026-12-16 on
# synthetic pools (30 seeds each, 50 picked, reversal applied
# after the swap+relocate polish had converged): a small 60-song
# pool's cost fell a further 3.70 on average (15 of 30 runs
# improved, 1.23 moves per run), a bimodal cold/hot pool fell
# 3.88 (18 of 30), a dense 200-song pool barely moved (0.15,
# 4 of 30). Same honest shape as relocation: thin pools gain,
# dense pools were already fine.
_POLISH_WINDOW = 6
_POLISH_RELOCATE_WINDOW = 6
_POLISH_REVERSE_WINDOW = 6
_POLISH_MAX_PASSES = 8
_POLISH_JUMP_FREE = 15
_POLISH_JUMP_WEIGHT = 2.0


def _flow_order_cost(
    order: Sequence[int],
    energies: list[int],
    groups: list[int],
    years: list[int | None],
    artist_keys: list[str],
    album_keys: list[str],
    spacing: int,
    targets: Sequence[float],
    moods: list[str | None] | None,
    mood_weight: int,
    lo: int = 0,
    hi: int | None = None,
    limit: float = float("inf"),
    dirs: Sequence[int] | None = None,
    decades: Sequence[int | None] | None = None,
    std_groups: bool | None = None,
) -> float:
    """Total cost of a finished Flow order, for the polish pass.

    Mirrors the walk's per-slot terms (arc miss, directional,
    genre, genre streak, year, flat repeat, mood, artist/album
    spacing) and adds the neighbour energy-jump term described
    above. The stranded term is walk-only: it steers a pick
    before the rest of the order exists, and the arc miss already
    scores the result. The repeat-artist/album cost is likewise
    walk-only: polish only reorders the picked set, so the repeat
    counts cannot change. The genre streak term is not walk-only,
    because reordering is exactly how a run grows: without it the
    polish would trade the walk's genre blocks back into one long
    run to save genre-transition cost.
    """
    n_order = len(order)
    if hi is None:
        hi = n_order - 1
    if decades is None:
        decades = [(y // 10) * 10 if y is not None else None for y in years]
    if std_groups is None:
        std_groups = all(
            isinstance(g, int) and not isinstance(g, bool) and 0 <= g < 12
            for g in groups
        )
    total_cost = 0.0
    for position in range(lo, hi + 1):
        # Every term below is >= 0, so once the running total reaches
        # `limit` the final one must too: stop scoring a losing move.
        if total_cost >= limit:
            return total_cost
        i = order[position]
        target_p = targets[position]
        energy_i = energies[i]
        total_cost += abs(energy_i - target_p)
        # Directional term, same as the walk: above target while
        # the arc rises (or below it while it falls) zigzags around
        # the arc. Without it the polish pass happily traded the
        # opener for the closer, ending the set hot, because the
        # jump saving outweighed the arc miss at the two ends.
        if dirs is not None:
            d = dirs[position]
            if (d > 0 and energy_i > target_p) or (
                d < 0 and energy_i < target_p
            ):
                total_cost += _DIRECTION_PENALTY
        else:
            if position + 1 < n_order:
                rising = targets[position + 1] > target_p
                falling = targets[position + 1] < target_p
            elif position > 0:
                rising = target_p > targets[position - 1]
                falling = target_p < targets[position - 1]
            else:
                rising = falling = False
            if (rising and energy_i > target_p) or (
                falling and energy_i < target_p
            ):
                total_cost += _DIRECTION_PENALTY
        if spacing > 0 and position > 0:
            win_start = position - spacing if position > spacing else 0
            key = artist_keys[i]
            if key != "":
                for idx in range(win_start, position):
                    if artist_keys[order[idx]] == key:
                        total_cost += 1000
                        break
            album = album_keys[i]
            if album != "":
                for idx in range(win_start, position):
                    if album_keys[order[idx]] == album:
                        total_cost += _ALBUM_SPACING_PENALTY
                        break
        if position == 0:
            continue
        prev = order[position - 1]
        g_cur = groups[i]
        g_prev = groups[prev]
        if g_cur != g_prev:
            if std_groups:
                total_cost += _GENRE_TRANS_COST[g_prev][g_cur]
            else:
                total_cost += 3 if genres_related(g_cur, g_prev) else 8
        elif g_cur != _UNKNOWN_GENRE_GROUP:
            # Genre streak, same charge the walk paid to extend
            # this run: count the same-group run immediately
            # before this position (bounded by the cap, so a span
            # rescore never scans the whole order; positions
            # before `lo` are read but not charged here, exactly
            # like the spacing window above).
            run_before = 0
            back = position - 1
            while (
                back >= 0
                and run_before < _GENRE_STREAK_MAX_RUN
                and groups[order[back]] == g_cur
            ):
                run_before += 1
                back -= 1
            total_cost += _genre_streak_cost(run_before)
        d_prev = decades[prev]
        d_cur = decades[i]
        if d_prev is not None and d_cur is not None:
            decade_diff = abs(d_prev - d_cur)
            if decade_diff == 10:
                total_cost += 2
            elif decade_diff > 10:
                total_cost += 4
        if energy_i == energies[prev]:
            total_cost += 4
        jump = abs(energy_i - energies[prev])
        if jump > _POLISH_JUMP_FREE:
            total_cost += (jump - _POLISH_JUMP_FREE) * _POLISH_JUMP_WEIGHT
        if moods is not None and mood_weight > 0:
            total_cost += mood_cost(moods[prev], moods[i], mood_weight)
    return total_cost


def _polish_flow_order(
    order: list[int],
    energies: list[int],
    groups: list[int],
    years: list[int | None],
    artist_keys: list[str],
    album_keys: list[str],
    spacing: int,
    arc_lo: int | None,
    arc_hi: int | None,
    shape: str,
    moods: list[str | None] | None,
    mood_weight: int,
    clock: _FlowClock,
    decades: list[int | None] | None = None,
    std_groups: bool | None = None,
) -> list[int]:
    """Swap or relocate nearby songs while a move lowers the cost.

    Two move kinds, same rules (see the polish comment above): a
    swap trades two interior songs' places, a relocation pulls one
    interior song out and drops it a few slots away, shifting the
    songs between by one. Targets are recomputed for every
    candidate when the time-aware clock is active, because trading
    a long song for a short one moves every later slot's target;
    count-based targets are fixed per position and computed once.
    """
    total = len(order)
    if total < 3:
        return order

    if decades is None:
        decades = [(y // 10) * 10 if y is not None else None for y in years]
    if std_groups is None:
        std_groups = all(
            isinstance(g, int) and not isinstance(g, bool) and 0 <= g < 12
            for g in groups
        )

    fixed_targets = None
    fixed_dirs: list[int] | None = None
    if not clock.active:
        fixed_targets = [
            _arc_target(p, total, arc_lo, arc_hi, shape)
            for p in range(1, total + 1)
        ]
        fixed_dirs = []
        for pos in range(total):
            if pos + 1 < total:
                if fixed_targets[pos + 1] > fixed_targets[pos]:
                    fixed_dirs.append(1)
                elif fixed_targets[pos + 1] < fixed_targets[pos]:
                    fixed_dirs.append(-1)
                else:
                    fixed_dirs.append(0)
            elif pos > 0:
                if fixed_targets[pos] > fixed_targets[pos - 1]:
                    fixed_dirs.append(1)
                elif fixed_targets[pos] < fixed_targets[pos - 1]:
                    fixed_dirs.append(-1)
                else:
                    fixed_dirs.append(0)
            else:
                fixed_dirs.append(0)

    # Capped-duration prefix sums for the current order, so a
    # candidate span's time-aware targets start from the elapsed
    # time at the span instead of replaying the whole order. The
    # span starts before the earlier swapped song, where candidate
    # and current order still agree, so one prefix serves both.
    prefix: list[float] = []
    if clock.active:
        running = 0.0
        for pool_index in order:
            prefix.append(running)
            running += clock.capped_duration(pool_index)

    def range_cost(
        candidate: list[int], lo: int, hi: int, limit: float = float("inf")
    ) -> float:
        # Only the span a swap can affect is rescored: the two
        # positions, their transitions, and spacing windows that
        # reach back to them. With the time-aware clock, targets
        # after the later swapped song are unchanged (both songs
        # are in the elapsed time either way), so the same span
        # covers the target shifts too. Full-order rescoring made
        # a 400-song set take ~13s; the span keeps it near the
        # walk's own cost.
        if clock.active:
            targets = clock.fraction_targets_range(
                candidate, lo, min(hi + 1, total - 1), prefix[lo],
                arc_lo, arc_hi, shape,
            )
        else:
            targets = fixed_targets
        return _flow_order_cost(
            candidate, energies, groups, years, artist_keys,
            album_keys, spacing, targets, moods, mood_weight,
            lo=lo, hi=hi, limit=limit, dirs=fixed_dirs, decades=decades,
            std_groups=std_groups,
        )

    # Cost of the CURRENT order per span, reused until a move lands.
    current_costs: dict[tuple[int, int], float] = {}

    def adjacent_repeats(candidate: list[int]) -> set[tuple[str, str]]:
        repeats = set()
        for k in range(total - 1):
            a = candidate[k]
            b = candidate[k + 1]
            if artist_keys[a] != "" and artist_keys[a] == artist_keys[b]:
                repeats.add(("artist", artist_keys[a]))
            if album_keys[a] != "" and album_keys[a] == album_keys[b]:
                repeats.add(("album", album_keys[a]))
        return repeats

    # A move may never create a back-to-back artist or album repeat
    # the walk did not already leave: the flat spacing charge
    # cannot tell adjacent from two-apart, and measured here it
    # traded the latter for the former to save jump cost.
    allowed_repeats = adjacent_repeats(order)

    def try_move(candidate: list[int], first: int, last: int) -> bool:
        """Keep `candidate` iff it strictly lowers the span cost.

        `first`..`last` are the positions the move rearranged. Only
        adjacencies touching that span can change, and only the
        span (plus spacing windows reaching back into it) needs
        rescoring: positions before it are identical, and after it
        the same songs have played either way, so the time-aware
        targets there are unchanged too.
        """
        nonlocal order
        k_lo = first - 1 if first > 0 else 0
        k_hi = last + 1 if last + 1 < total - 1 else total - 1
        for k in range(k_lo, k_hi):
            a = candidate[k]
            b = candidate[k + 1]
            ka = artist_keys[a]
            if (
                ka != ""
                and ka == artist_keys[b]
                and ("artist", ka) not in allowed_repeats
            ):
                return False
            aa = album_keys[a]
            if (
                aa != ""
                and aa == album_keys[b]
                and ("album", aa) not in allowed_repeats
            ):
                return False
        lo = k_lo
        # The span must reach past the spacing window and past
        # where a genre run the move merges or breaks stops
        # changing streak charges: a position further than
        # _GENRE_STREAK_MAX_RUN past the span has a capped
        # run_before either way, so its streak charge cannot
        # differ. Without the streak reach, merging two genre
        # blocks by moving the song between them looked free:
        # the extra streak charges landed after the span.
        hi = min(
            total - 1,
            max(last + 1, last + spacing, last + _GENRE_STREAK_MAX_RUN + 1),
        )
        current = current_costs.get((lo, hi))
        if current is None:
            current = current_costs[lo, hi] = range_cost(order, lo, hi)
        if range_cost(candidate, lo, hi, current - 1e-9) >= current - 1e-9:
            return False
        order = candidate
        current_costs.clear()
        if clock.active:
            running = 0.0
            for pos, pool_index in enumerate(order):
                prefix[pos] = running
                running += clock.capped_duration(pool_index)
        return True

    # The opener and closer never move: they are the walk's
    # deliberate arc start and end (the stranded rule exists to
    # protect the closer), and in a small set the window would
    # otherwise reach from one end to the other and trade them.
    # Relocations only ever rearrange interior positions too, so
    # the shifted songs between the old and new slot are interior
    # as well and the ends stay exactly where the walk put them.
    def swap_pass() -> bool:
        improved = False
        for i in range(1, total - 1):
            for j in range(i + 1, min(total - 1, i + 1 + _POLISH_WINDOW)):
                candidate = list(order)
                candidate[i], candidate[j] = candidate[j], candidate[i]
                if try_move(candidate, i, j):
                    improved = True
        return improved

    def relocate_pass() -> bool:
        # Pull the song at i out and drop it at j. A one-slot
        # relocation is the adjacent swap, already tried, so only
        # distances of 2+ are new moves.
        improved = False
        for i in range(1, total - 1):
            lo_j = max(1, i - _POLISH_RELOCATE_WINDOW)
            hi_j = min(total - 2, i + _POLISH_RELOCATE_WINDOW)
            for j in range(lo_j, hi_j + 1):
                if abs(j - i) < 2:
                    continue
                candidate = list(order)
                song = candidate.pop(i)
                candidate.insert(j, song)
                if try_move(candidate, min(i, j), max(i, j)):
                    improved = True
        return improved

    def reverse_pass() -> bool:
        # Flip an interior run of 3+ songs end to end. A 2-song
        # reversal is the adjacent swap, already tried, so only
        # runs of 3 to _POLISH_REVERSE_WINDOW+1 are new moves.
        improved = False
        for i in range(1, total - 1):
            hi_j = min(total - 2, i + _POLISH_REVERSE_WINDOW)
            for j in range(i + 2, hi_j + 1):
                candidate = (
                    list(order[:i])
                    + list(reversed(order[i:j + 1]))
                    + list(order[j + 1:])
                )
                if try_move(candidate, i, j):
                    improved = True
        return improved

    # Phases, not interleaving (see the relocate comment above):
    # the swap phase is the old polish exactly, then each other
    # move kind converges in its own phase, and the phases repeat
    # until a full round improves nothing (a reversal can unlock
    # a swap, and so on). Every move strictly lowers the cost, so
    # the result never costs more than the swap-only polish. Each
    # phase is capped like the old polish, and the rounds are
    # capped too, so a huge set stays fast.
    def converge(pass_fn) -> bool:
        moved = False
        for _ in range(_POLISH_MAX_PASSES):
            if not pass_fn():
                break
            moved = True
        return moved

    def run_phases(start: list[int], use_relocate: bool) -> list[int]:
        nonlocal order
        order = list(start)
        current_costs.clear()
        if clock.active:
            running = 0.0
            for pos, pool_index in enumerate(order):
                prefix[pos] = running
                running += clock.capped_duration(pool_index)
        for _ in range(_POLISH_MAX_PASSES):
            moved = converge(swap_pass)
            if use_relocate:
                moved = converge(relocate_pass) or moved
            moved = converge(reverse_pass) or moved
            if not moved:
                break
        return order

    def full_cost(candidate: list[int]) -> float:
        if clock.active:
            targets = clock.fraction_targets(
                candidate, arc_lo, arc_hi, shape
            )
            dirs = None
        else:
            targets = fixed_targets
            dirs = fixed_dirs
        return _flow_order_cost(
            candidate, energies, groups, years, artist_keys,
            album_keys, spacing, targets, moods, mood_weight,
            dirs=dirs, decades=decades, std_groups=std_groups,
        )

    # Two greedy paths, keep the better (2026-12-20): phases
    # guarantee the full path never costs more than swap-only,
    # but greedy paths are not interchangeable, and the genre
    # streak term exposed pools where relocating early landed in
    # a worse local optimum than swap+reverse alone (by ~1 cost
    # on a ~566 pool). Running the swap+reverse path as well and
    # keeping the lower full cost restores the never-worse
    # guarantee against that path too, at roughly double the
    # polish time (the default 50-song set polishes in well
    # under a second either way here).
    start = list(order)
    polished = run_phases(start, use_relocate=True)
    alternate = run_phases(start, use_relocate=False)
    if full_cost(alternate) < full_cost(polished) - 1e-9:
        # The alternate never tried relocations, so it may not
        # be a local optimum under them; polish it with every
        # move kind before returning. Every move strictly
        # lowers the cost, so the result still costs no more
        # than either path.
        return run_phases(alternate, use_relocate=True)
    return polished


def flow_order(
    energies: list[int],
    groups: list[int],
    years: list[int | None],
    artist_keys: list[str],
    total: int,
    spacing: int,
    familiarity: list[int] | None = None,
    arc_lo: int | None = None,
    arc_hi: int | None = None,
    moods: list[str | None] | None = None,
    mood_weight: int = 0,
    album_keys: list[str] | None = None,
    shape: str = "arc",
    durations: Sequence[float | None] | None = None,
) -> list[int]:
    """Greedy Flow order as pool indices.

    On an exact cost tie, prefer a genre group different from the
    previous pick (movement over library order), then higher
    familiarity, then the earliest pool song, so ties are
    deterministic instead of silently returning library order.
    With arc_lo/arc_hi, the arc targets are rescaled into that
    range (see _arc_target); without them, the fixed 45..90..40
    arc is used exactly as before. `shape` picks the energy path
    the walk aims at (arc, rise, fall, wave; see
    flow_target_energy); anything unknown reads as arc. A candidate on the wrong side
    of the target for the arc's direction at that position (above
    it while rising, below it while falling) costs an extra
    _DIRECTION_PENALTY, so near-ties resolve toward a smoother
    climb and fall instead of a zigzag around the arc. A stranded
    song (one that fits this slot clearly better than any later
    slot and fits no later slot well) is picked now: any other
    candidate costs an extra _STRANDED_PENALTY, so the walk does
    not waste a slot on a song with a good home later and leave a
    hot song with nowhere to land at the end. A candidate whose
    album appeared within the last `spacing` picks costs an extra
    _ALBUM_SPACING_PENALTY (same 1000 as artist spacing), so a
    soundtrack or compilation cannot cluster even though its
    artists differ; when album_keys is None the walk behaves
    exactly as before. A blank album key never counts. A fourth and
    later pick by the same artist, or from the same album, also
    costs escalating extra (+5, +10, ...; see _repeat_cost), so one
    name cannot fill the set a few slots apart unless it keeps
    fitting the arc clearly better than every fresh alternative.
    Extending a same-genre-group run past four in a row likewise
    costs escalating extra (+6, +12, ..., capped; group 7, the
    anything-else bucket, never counts), and a group picked ahead
    of its share of the pool costs extra per excess pick, so the
    walk cannot lock into the first genre group it lands in for
    the whole set and a lopsided pool keeps roughly its
    proportions; the polish pass charges the same streak term
    so reordering cannot trade the blocks back into one long
    run.
    When
    `durations` covers at least 80% of the pool with usable values
    (and the set has at least 3 songs), the arc advances by elapsed
    listening time instead of song count (see _FlowClock): long
    openers bring the peak earlier in the count so it still lands
    near two thirds of the runtime. With durations missing, sparse,
    or the wrong length, the walk is the count-based one exactly.
    After the walk, a polish pass trades nearby interior songs
    and relocates interior songs a few slots either way while a
    move strictly lowers the order's total cost (arc miss,
    directional, genre, year, flat repeat, mood, spacing, and
    energy jumps past 15 between neighbours); the opener and
    closer never move and no move may create a back-to-back
    artist or album repeat the walk did not leave.
    """
    n = len(energies)
    total = min(total, n)
    if total <= 0:
        return []
    shape = normalize_flow_shape(shape)
    familiarity = familiarity if familiarity is not None else [0] * n
    album_keys = album_keys if album_keys is not None else [""] * n
    decades = [(y // 10) * 10 if y is not None else None for y in years]
    all_std_groups = all(
        isinstance(g, int) and not isinstance(g, bool) and 0 <= g < 12
        for g in groups
    )
    unused_indices: list[int] = list(range(n))
    order: list[int] = []
    recent: deque[str] = deque()
    recent_albums: deque[str] = deque()
    recent_artist_counts: dict[str, int] = {}
    recent_album_counts: dict[str, int] = {}
    picked_artists: dict[str, int] = {}
    picked_albums: dict[str, int] = {}
    artist_repeat_cost_map: dict[str, int] = {}
    album_repeat_cost_map: dict[str, int] = {}
    # Genre share cost state: each known group's share of the
    # known-genre pool, and how many known-genre picks each group
    # has taken so far (see _genre_share_cost).
    pool_genre_counts: dict[int, int] = {}
    for group in groups:
        if group != _UNKNOWN_GENRE_GROUP:
            pool_genre_counts[group] = pool_genre_counts.get(group, 0) + 1
    known_pool = sum(pool_genre_counts.values())
    pool_genre_shares: dict[int, float] = (
        {g: cnt / known_pool for g, cnt in pool_genre_counts.items()}
        if known_pool
        else {}
    )
    picked_genres: dict[int, int] = {}
    known_picked = 0
    mood_keys: set[str] = set(MOODS)
    if moods is not None:
        for m in moods:
            if m is not None:
                mood_keys.add(m)
    prev_group: int | None = None
    prev_group_run = 0
    prev_decade: int | None = None
    prev_energy: int | None = None
    prev_mood: str | None = None
    clock = _FlowClock(durations, n, total)
    for position in range(1, total + 1):
        if clock.active:
            remaining = total - position + 1
            frac = clock.slot_fraction(remaining)
            step = clock.step_fraction(remaining)
            target = _arc_target_fraction(frac, arc_lo, arc_hi, shape)
            direction = _arc_direction_fraction(
                frac, step, arc_lo, arc_hi, shape,
                last=position == total,
            )
            # Later slots aim one typical song further along the
            # clock each; the actual picks will move the clock by
            # their own capped durations when their turn comes.
            later_targets = [
                _arc_target_fraction(
                    frac + step * j, arc_lo, arc_hi, shape
                )
                for j in range(1, total - position + 1)
            ]
        else:
            target = _arc_target(position, total, arc_lo, arc_hi, shape)
            direction = _arc_direction(position, total, arc_lo, arc_hi, shape)
            later_targets = [
                _arc_target(p, total, arc_lo, arc_hi, shape)
                for p in range(position + 1, total + 1)
            ]
        # Stranded songs for this slot: unused songs whose best fit
        # among the later targets is bad and clearly worse than
        # their fit here. With no later slots there is nothing to
        # strand against, so the set stays empty at the last slot.
        stranded: set[int] = set()
        if later_targets:
            later_sorted = sorted(later_targets)
            # Energies are small integers, so each distinct value is
            # judged once, against its two nearest later targets.
            verdicts: dict[int, bool] = {}
            for i in unused_indices:
                energy = energies[i]
                verdict = verdicts.get(energy)
                if verdict is None:
                    fit_now = abs(energy - target)
                    k = bisect_left(later_sorted, energy)
                    fit_later = min(
                        abs(energy - t)
                        for t in later_sorted[max(0, k - 1):k + 1]
                    )
                    verdict = verdicts[energy] = (
                        fit_later >= _STRANDED_MIN_LATER_MISS
                        and fit_later - fit_now >= _STRANDED_IMPROVEMENT
                    )
                if verdict:
                    stranded.add(i)
        # Precompute per-group and per-mood tables once per outer
        # position so the inner candidate loop does pure indexing.
        if all_std_groups:
            if prev_group is None:
                genre_trans_by_group = [0] * 12
                moves_by_group = [1] * 12
            else:
                trans_row = _GENRE_TRANS_COST[prev_group]
                streak_val = _genre_streak_cost(prev_group_run)
                genre_trans_by_group = [
                    (streak_val if g != _UNKNOWN_GENRE_GROUP else 0)
                    if g == prev_group else trans_row[g]
                    for g in range(12)
                ]
                moves_by_group = [0 if g != prev_group else 1 for g in range(12)]
            if known_pool:
                genre_share_by_group = [
                    _genre_share_cost(
                        picked_genres.get(g, 0),
                        known_picked,
                        pool_genre_shares[g],
                    )
                    if (g != _UNKNOWN_GENRE_GROUP and g in pool_genre_shares)
                    else 0.0
                    for g in range(12)
                ]
            else:
                genre_share_by_group = [0.0] * 12
        mood_cost_by_mood: dict[str | None, float] | None = None
        if moods is not None and mood_weight > 0:
            mood_cost_by_mood = {None: 0.0}
            for m in mood_keys:
                mood_cost_by_mood[m] = mood_cost(prev_mood, m, mood_weight)
        best_idx = -1
        best_unused_pos = -1
        best_key: tuple[float, int, int, int] | None = None
        for pos_u, i in enumerate(unused_indices):
            energy_i = energies[i]
            cost = abs(energy_i - target)
            # Directional cost: on the rise, a song hotter than the
            # target jumps ahead of the arc; on the fall, a song
            # colder than the target drops below it early. Either
            # way the sequence zigzags around the arc instead of
            # tracking it, so the wrong side costs a little extra.
            if direction > 0 and energy_i > target:
                cost += _DIRECTION_PENALTY
            elif direction < 0 and energy_i < target:
                cost += _DIRECTION_PENALTY
            g_i = groups[i]
            if all_std_groups:
                cost += genre_trans_by_group[g_i]
                moves = moves_by_group[g_i]
                share_cost = genre_share_by_group[g_i]
            else:
                if prev_group is not None:
                    if g_i == prev_group:
                        if g_i != _UNKNOWN_GENRE_GROUP:
                            cost += _genre_streak_cost(prev_group_run)
                    elif genres_related(g_i, prev_group):
                        cost += 3
                    else:
                        cost += 8
                moves = 0 if prev_group is not None and g_i != prev_group else 1
                share_cost = (
                    _genre_share_cost(
                        picked_genres.get(g_i, 0),
                        known_picked,
                        pool_genre_shares[g_i],
                    )
                    if (g_i != _UNKNOWN_GENRE_GROUP and g_i in pool_genre_shares)
                    else 0.0
                )
            d_i = decades[i]
            if prev_decade is not None and d_i is not None:
                decade_diff = abs(prev_decade - d_i)
                if decade_diff == 10:
                    cost += 2
                elif decade_diff > 10:
                    cost += 4
            # Break flat blocks: repeating the exact previous energy
            # costs a little, so a pool of identical scores cannot
            # fill half the playlist before the arc moves.
            if prev_energy is not None and energy_i == prev_energy:
                cost += 4
            if mood_cost_by_mood is not None:
                cost += mood_cost_by_mood[moods[i]]
            # Stranded-song rule: when a stranded song exists, any
            # other pick wastes this slot on a song with a good home
            # later and strands the hot song at the end. The 500
            # penalty beats every vibe term but not artist spacing.
            if stranded and i not in stranded:
                cost += _STRANDED_PENALTY
            key = artist_keys[i]
            if key in recent_artist_counts:
                cost += 1000
            # Album spacing: a soundtrack or compilation track whose
            # album appeared within the last `spacing` picks costs
            # the same as a repeated artist. A blank album key never
            # counts, so untagged tracks are never spaced apart.
            album = album_keys[i]
            if album in recent_album_counts:
                cost += _ALBUM_SPACING_PENALTY
            # Repeat cost: spacing keeps repeats apart but cannot
            # stop one artist (or album) filling the set a few
            # slots apart. A fourth and later pick by the same
            # artist, or from the same album, costs escalating
            # extra (see _repeat_cost), so a near-tie goes to a
            # fresh name and only a clearly better arc fit repeats.
            # Blank keys never count. The polish pass only reorders
            # the picked set, so these counts are walk-only.
            if key != "":
                cost += artist_repeat_cost_map.get(key, 0)
            if album != "":
                cost += album_repeat_cost_map.get(album, 0)
            # Genre share: a group picked ahead of its share of
            # the pool costs extra (see _genre_share_cost), so
            # breaking a majority-genre streak does not hand half
            # the set to a minority genre. Group 7 never counts.
            if share_cost:
                cost += share_cost
            candidate_key = (cost, moves, -familiarity[i], i)
            if best_key is None or candidate_key < best_key:
                best_key = candidate_key
                best_idx = i
                best_unused_pos = pos_u
        if best_idx < 0:
            break
        unused_indices.pop(best_unused_pos)
        order.append(best_idx)
        if clock.active:
            clock.advance(best_idx)
        if groups[best_idx] == prev_group:
            prev_group_run += 1
        else:
            prev_group_run = 1
        prev_group = groups[best_idx]
        prev_decade = decades[best_idx]
        prev_energy = energies[best_idx]
        prev_mood = moods[best_idx] if moods is not None else None
        key = artist_keys[best_idx]
        if key != "":
            if spacing > 0:
                recent.append(key)
                recent_artist_counts[key] = recent_artist_counts.get(key, 0) + 1
                if len(recent) > spacing:
                    old_key = recent.popleft()
                    cnt = recent_artist_counts[old_key] - 1
                    if cnt <= 0:
                        del recent_artist_counts[old_key]
                    else:
                        recent_artist_counts[old_key] = cnt
            new_artist_cnt = picked_artists.get(key, 0) + 1
            picked_artists[key] = new_artist_cnt
            if new_artist_cnt >= _REPEAT_FREE_PICKS:
                artist_repeat_cost_map[key] = _repeat_cost(new_artist_cnt)
        album = album_keys[best_idx]
        if album != "":
            if spacing > 0:
                recent_albums.append(album)
                recent_album_counts[album] = recent_album_counts.get(album, 0) + 1
                if len(recent_albums) > spacing:
                    old_album = recent_albums.popleft()
                    cnt = recent_album_counts[old_album] - 1
                    if cnt <= 0:
                        del recent_album_counts[old_album]
                    else:
                        recent_album_counts[old_album] = cnt
            new_album_cnt = picked_albums.get(album, 0) + 1
            picked_albums[album] = new_album_cnt
            if new_album_cnt >= _REPEAT_FREE_PICKS:
                album_repeat_cost_map[album] = _repeat_cost(new_album_cnt)
        if groups[best_idx] != _UNKNOWN_GENRE_GROUP:
            picked_genres[groups[best_idx]] = (
                picked_genres.get(groups[best_idx], 0) + 1
            )
            known_picked += 1
    return _polish_flow_order(
        order, energies, groups, years, artist_keys, album_keys,
        spacing, arc_lo, arc_hi, shape, moods, mood_weight, clock,
        decades=decades, std_groups=all_std_groups,
    )


# Energy bands for the stratified pool draw (see draw_flow_pool):
# cold, low, mid, hot. The walk needs songs near the arc's start
# (~45), peak (~90) and end (~40), so each band gets an equal share
# of the pool. flow_energy clamps to 5..100, so every real energy
# lands in a band; out-of-range values fall to the nearest edge band.
_FLOW_POOL_BANDS: tuple[tuple[int, int], ...] = ((5, 40), (40, 60), (60, 80), (80, 101))


def draw_flow_pool(
    energies: Sequence[int], pool_max: int, rng: random.Random
) -> list[int]:
    """Draw the Flow pool, stratified by energy band.

    When more songs are eligible than `pool_max`, a uniform random
    draw over-represents whatever the library is mostly made of: in
    a library that is 98% mid-energy, a 400-song pool holds about 4
    hot and 4 cold songs, too few for the arc to rise to its peak
    or fall to its tail, so the walk peaks and ends in the middle
    instead of following the wave. Each energy band instead gets an
    equal share of the pool (pool_max // 4 each, the remainder to
    the lowest bands first), so the pool always holds hot and cold
    material for the arc to work with. A band with fewer songs than
    its share contributes all of them, and the leftover slots are
    filled by a uniform draw over the songs not yet picked, so the
    pool still reaches pool_max whenever enough songs exist and a
    balanced library is unaffected (its bands all fill their
    shares). With no cap (pool_max <= 0) or no more songs than the
    cap, the whole list is returned in order, exactly as before.
    The draw is rng-driven, so a seeded run replays it exactly.
    """
    n = len(energies)
    if pool_max <= 0 or n <= pool_max:
        return list(range(n))
    by_band: list[list[int]] = [[] for _ in _FLOW_POOL_BANDS]
    for i, energy in enumerate(energies):
        if energy < _FLOW_POOL_BANDS[0][0]:
            by_band[0].append(i)
        elif energy >= _FLOW_POOL_BANDS[-1][1]:
            by_band[-1].append(i)
        else:
            for b, (lo, hi) in enumerate(_FLOW_POOL_BANDS):
                if lo <= energy < hi:
                    by_band[b].append(i)
                    break
    bands = len(_FLOW_POOL_BANDS)
    base = pool_max // bands
    extra = pool_max % bands
    pool: list[int] = []
    picked: set[int] = set()
    shortfall = 0
    for b, members in enumerate(by_band):
        quota = base + (1 if b < extra else 0)
        take = min(quota, len(members))
        if take:
            chosen = rng.sample(members, take)
            pool.extend(chosen)
            picked.update(chosen)
        shortfall += quota - take
    if shortfall:
        rest = [i for i in range(n) if i not in picked]
        pool.extend(rng.sample(rest, min(shortfall, len(rest))))
    return pool


def prepare_flow(
    tracks: Sequence[Track],
    settings: Settings,
    rng: random.Random | None = None,
    now: datetime | None = None,
    tagger: Callable[[list[Track]], Mapping[str, AiTag]] | None = None,
) -> tuple[list[Track], list[int], int]:
    """Order eligible tracks for a Flow playlist.

    Returns (ordered tracks, their energy scores in order, eligible
    count). The ordered list is capped at flow_size (minimum 1, matching
    the AppleScript build) and at the pool size. `now` is the reference
    time for the played-date / date-added recency nudge; when omitted
    the dump-frame clock is used (see tracks.dump_now), and tests pass
    a fixed clock. `now` is also the reference for the skip-recent
    filter (Settings.flow_skip_recent_days): songs played within
    that many days of `now` are left out, unless that would leave
    nothing eligible, in which case the full eligible set is used
    with a stderr warning.

    `tagger` is optional AI tagging (ai_tags.FlowTagger): it receives
    only the pool tracks (never the whole library) and returns
    {persistent_id: AiTag} for the ones it could tag. A tagged track's
    energy becomes a blend of the AI energy and the heuristic energy
    (Settings.ai_blend) and its mood joins the walk cost; an untagged
    track keeps its heuristic energy exactly, so a tagger that fails or
    knows nothing leaves Flow identical to a run without one. The
    tagger is only called when Settings.ai_enabled is true, and an
    exception from it never fails Flow.
    """
    rng = rng or random.Random()
    if now is None:
        now = dump_now()
    eligible = [t for t in tracks if t.enabled and not t.disliked]
    if not eligible:
        return [], [], 0
    # Skip-recent: leave out songs played within
    # settings.flow_skip_recent_days of `now`, so Flow does not
    # replay what he just heard. A song with no played date is
    # never skipped; a future played date counts as played today.
    # When the skip would leave nothing eligible, fall back to
    # the full eligible set with a warning instead of failing
    # the run (a small library where everything was played
    # yesterday still gets a Flow set).
    skip_days = settings.flow_skip_recent_days
    if skip_days > 0:
        kept = []
        for t in eligible:
            if t.played_date is None:
                kept.append(t)
                continue
            days = (now - t.played_date).days
            if days < 0:
                days = 0
            if days >= skip_days:
                kept.append(t)
        if kept:
            eligible = kept
        else:
            print(
                "warning: Flow skip-recent "
                f"({skip_days} days) left no songs; using the full "
                "eligible set",
                file=sys.stderr,
            )
    energies = [flow_energy(t, now=now) for t in eligible]
    groups = [genre_group(t.genre) for t in eligible]
    years = [t.year for t in eligible]
    keys = [
        artist_compare_key(t.artist, settings.featuring_is_same_artist, settings.split_collabs)
        for t in eligible
    ]
    fams = [familiarity(t) for t in eligible]
    pool = draw_flow_pool(energies, settings.flow_pool_max, rng)
    pool_energies = [energies[i] for i in pool]
    pool_groups = [groups[i] for i in pool]
    pool_years = [years[i] for i in pool]
    pool_keys = [keys[i] for i in pool]
    pool_fams = [fams[i] for i in pool]
    pool_albums = [album_key(eligible[i].album) for i in pool]
    pool_moods: list[str | None] | None = None
    if tagger is not None and settings.ai_enabled:
        tags: Mapping[str, AiTag] = {}
        try:
            tags = tagger([eligible[i] for i in pool]) or {}
        except Exception as exc:  # AI is optional: it must never fail Flow
            print(f"warning: AI tagging failed, using heuristic energy ({exc})", file=sys.stderr)
        blend = max(0.0, min(1.0, settings.ai_blend))
        pool_moods = []
        for k, i in enumerate(pool):
            tag = tags.get(eligible[i].persistent_id)
            if tag is None:
                pool_moods.append(None)
                continue
            mixed = round(blend * tag.energy + (1.0 - blend) * pool_energies[k])
            pool_energies[k] = max(5, min(100, mixed))
            pool_moods.append(tag.mood)
    want = max(1, settings.flow_size)
    # Relative arc only for an all-fallback pool: every pool track
    # BPM-missing, with enough spread to rescale meaningfully. Any
    # BPM track in the pool keeps the fixed arc (BPM parity).
    pool_tracks = [eligible[i] for i in pool]
    arc_lo = arc_hi = None
    if pool_energies and all(
        not _has_valid_bpm(t.bpm) for t in pool_tracks
    ):
        lo, hi = min(pool_energies), max(pool_energies)
        if hi - lo >= 10:
            arc_lo, arc_hi = lo, hi
    order = flow_order(
        pool_energies,
        pool_groups,
        pool_years,
        pool_keys,
        want,
        settings.artist_spacing,
        familiarity=pool_fams,
        arc_lo=arc_lo,
        arc_hi=arc_hi,
        moods=pool_moods,
        mood_weight=settings.ai_mood_cost,
        album_keys=pool_albums,
        shape=settings.flow_shape,
        durations=[t.duration_seconds for t in pool_tracks],
    )
    ordered = [eligible[pool[i]] for i in order]
    ordered_energies = [pool_energies[i] for i in order]
    return ordered, ordered_energies, len(eligible)
