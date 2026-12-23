"""Settings for the Python experimental core.

Defaults mirror stable v2.6 (AppleScript properties) plus the experimental
Flow settings from the AppleScript experimental build, so the Python core
behaves like the scripts it is meant to replace, not like a new product
with new defaults.

All settings are plain data: the core never reads Music, the network, or
any file on its own. Callers pass a Settings object explicitly, which is
what makes the core unit-testable.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # Rediscover (v2.6)
    rediscover_percent: float = 1.0
    rediscover_min: int = 30
    rediscover_max: int = 500
    stale_days: int = 60
    rediscover_max_per_artist: int = 3  # 0 = no limit
    rediscover_cooldown_days: int = 14  # 0 = off
    # Shuffle / Flow artist spacing (v2.6, v2.5)
    artist_spacing: int = 2  # 1 = just not back-to-back; best effort
    # Flow album spacing shares this window (2026-11-27 experimental):
    # a repeated album within the last `artist_spacing` picks costs
    # the same as a repeated artist. No separate setting.
    featuring_is_same_artist: bool = True
    # "A & B" / "A, B" / "A x B" count as artist "A" for spacing and caps.
    # Off by default so existing orders keep v2.6 behaviour.
    split_collabs: bool = False
    # Flow (experimental AppleScript build)
    flow_size: int = 50
    flow_pool_max: int = 400  # 0 = no pool cap
    # Flow arc shape (2026-12-02 experimental): arc, rise, fall, wave.
    # arc is the original 45..90..40 rise-then-fall; rise climbs
    # steadily 40..90; fall winds down steadily 90..40; wave runs
    # two peaks. Anything unknown reads as arc (see normalize_flow_shape).
    flow_shape: str = "arc"
    # Flow skip-recent (2026-12-03 experimental): songs played
    # within this many days are left out of a Flow set, so a Flow
    # run does not replay what he just heard. 0 = off (the old
    # behaviour: every eligible song can be picked). A song with
    # no played date is never skipped; when the skip would leave
    # nothing eligible, prepare_flow falls back to the full
    # eligible set rather than failing the run.
    flow_skip_recent_days: int = 0
    # Preview display
    preview_show: int = 25
    # AI tagging for Flow (optional; see ai_tags.py). Off by default: the
    # core stays offline and deterministic unless the caller opts in.
    ai_enabled: bool = False
    ai_blend: float = 0.6  # weight of the AI energy vs the heuristic, 0..1
    ai_mood_cost: int = 4  # extra walk cost for an unrelated mood, 0 = off
    ai_batch_size: int = 20
    # Song overviews for AI tagging (2026-12-04 experimental): when
    # true, a track with a cached song-overviews/*.txt gets its vibe
    # notes in the tagging prompt, so the model judges energy and
    # mood from what the song sounds like. On by default: the
    # overviews only exist if Spencer ran fetch-overviews, and a
    # song without one tags exactly as before. Off means the tagger
    # never reads the .txt files at all.
    ai_overviews: bool = True
