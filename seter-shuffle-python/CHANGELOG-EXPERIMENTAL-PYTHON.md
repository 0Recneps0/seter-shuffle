# Experimental changelog, Python core

This file tracks the Python build. Version **4.0** (2026-12-23) is
the current stable Python release, promoted from `experimental` to
`main`. Version 3.5 (2026-11-21) was the first stable Python release,
promoted from experimental exp-2026-11-21.1 at Spencer's request
("push it to full release 3.5"). Earlier experimental builds were
prereleases only, never auto-installed, and never merged into main
as stable. The v2.6 AppleScript build is untouched by this tree.

## 2026-12-23 — Stable release v4.0

Promoted `experimental` to `main` as full release **v4.0**
(`seter-shuffle-python-v4.0.zip`, PR #7 + CI fix `93146e45`, merged
as `a2f7371e`). Includes everything from `exp-2026-12-22.3` plus:
- Cleanup and refactors (PR #1): extracted `seter_shuffle/options.py`
  (bash 3.2-safe), split `song_features.py` into `features_store.py`,
  `features_dsp.py`, and `features_deezer.py`, split `cli._run()`,
  cleared `dump-library.applescript` properties, fixed missing
  `datetime` import in `rediscover.py`, added incremental checkpoints
  and search-failure circuit breaker, added GitHub Actions CI.
- Colon-path fix in `run.sh` and pinned `ruff --select E9,F` (PR #2).
- Complete 25-option parity across `options.py`, `options_page.py`,
  `cli.py`, and `run.sh` (PR #3).
- Read-only **Data & Fetch** actions panel in Options UI and main menu
  choices 12 & 13 in `run.sh` (PR #4).
- Live flushed progress and ETA logging for `fetch-features` (PR #5).
- `deezer_preview_lookup()` fallback for Apple previews, `(feat. ...)`
  query stripping, and 90-day genuine-miss caching (PR #6).
- Version bump `3.5` -> `4.0` across scripts, UI, and tests (PR #7).

## 2026-12-22 — EXPERIMENTAL exp-2026-12-22.3: Flow speedup, genre fix, Deezer panel source (not a stable release)

Experimental only, prerelease, never auto-installed, never merged
into main as stable. Base is exp-2026-12-22.2. Spencer approved
publishing Dec 22 evening after review. Claude
supplied a two-commit patch (faster Flow, compound-genre fix,
faster library dump, plus a Deezer measured-tempo/loudness
energy blend). It was reviewed before integration; parts were
adopted, one part was adapted, and one part was rejected:

Adopted from Claude's patch:
- Flow ordering speedup in flow.py (stranded check by bisect +
  per-energy memo, polish current-cost cache, early-exit
  _flow_order_cost limit, micro-optimizations). Review found
  identical output on 430 randomized cases at 2.5-2.9x; this
  integration adds a genre/ordering regression pin
  (tests/test_deezer_panel.py) because the patch added none.
- Compound-genre overrides in genre_group only: Alternative
  Rap/Hip/R&B -> group 2, Alternative Folk/Country -> group 5,
  Dancehall -> group 10 (previously rock/rock/pop-dance by
  substring accident). The BPM-present legacy energy path is
  untouched and pinned invariant in tests; only the missing-BPM
  fallback and genre grouping move.
- bridge/dump-library.applescript reads its per-song lists
  through script properties ("item i of my x") to cut CPU on big
  libraries. Helper semantics are byte-identical, but this is
  UNTESTED ON A MAC: syntax and speed are unproven until a Mac
  run diffs its dump against the old script's and times both.
- The stale installer test fix (expects 3.5) was already in this
  tree; no-op. The patch zip's stale __version__ 3.0.11 and
  missing exec bits / SeTeR-Shuffle-Install.command were not
  copied over; this tree's files win.

Rejected from Claude's patch:
- measured.py, measured.json, the `measure` CLI, the
  measured_blend Flow wiring and its settings knob. The gain
  sign in that blend is inverted: in the live sample Deezer
  gain correlates r=+0.83 with ReccoBeats loudness (more
  negative = quieter, same direction as loudness), while the
  patch's measured energy correlated r=-0.41 with ReccoBeats
  energy (White Ferrari read 81.6 against ReccoBeats 10). No
  energy vote comes from Deezer.

Adapted instead, inside the existing song_features.py:
- Deezer as a panel-only source in song-features.json:
  `fetch-features --source deezer` (CLI) or
  `./run.sh fetch-features deezer [limit]`, explicit only and
  never part of --source both. --limit caps attempted songs,
  favorites/most-played first. Strict matching (normalized
  title with feat-parenthetical stripped and version markers
  required to match, artist exact or prefix-plus-joiner,
  duration within 3s), hardened from the patch: all strict
  candidates are collected, an album match is preferred when
  the library album is known, candidates with materially
  different bpm/gain are refused as ambiguous, duration-
  unknown matches are flagged at lower confidence, Deezer ids
  are validated int-like before URL use, and non-string fields
  are a miss/failure, never a crash. Requests use the capped
  default_http_get (5MB/25s), pace at least 0.2s apart, retry
  quota/busy with backoff, stop after 3 failures in a row, and
  a LookupFailed is never cached as a miss. Real misses are
  recorded with a retry date (90 days); bpm and gain both null
  is a miss, not a hit.
- Stored raw {bpm, gain, deezer_id, isrc, album, duration}
  with provenance {matched title/artist/album, query,
  duration_verified} and confidence 0.7 duration-verified /
  0.45 unverified. Zero fusion weight: fused energy,
  confidence and disagreement are unchanged by Deezer
  presence, a Deezer-only song fuses to no measured energy
  (no division by zero, no invented number), and a stored
  deezer "energy" in the cache is discarded on load.
- Panel: tempo precedence ReccoBeats > Deezer bpm > preview
  estimate; tempo disagreement over 3% is flagged (clean
  2:1/1:2 labeled octave); gain shows as deezer_gain_db,
  integrated loudness in the sign-corrected direction (more
  negative = quieter, not negated), with divergence from
  ReccoBeats loudness over 4 dB flagged. data-quality counts
  Deezer coverage separately and averages fused confidence
  over energy-covered songs only. The prompt panel line is
  self-describing, so PROMPT_VERSION stays 4; the feature
  hash retags only songs whose panel changed.
- Deezer's unauthenticated API is expected to end in January
  2027. This fetch is a one-time backfill; cached data keeps
  working after the API ends. A bulk run needs Spencer's
  approval and should be chunked with --limit (for example
  `./run.sh fetch-features deezer 50`); no bulk fetch has run.

Tests: 1102 pass (1069 baseline + 33 new in
tests/test_deezer_panel.py: genre overrides + BPM-energy
invariance, Flow ordering pin, Deezer matching/ambiguity/
crash-safety, fusion-no-vote, panel flags, CLI/run.sh wiring). Untested on a Mac: the
dump-library script-properties change (dump diff + timing
needed), the Deezer fetch on the Mac (run.sh wiring and live
Deezer answers), and everything already listed under
exp-2026-12-22.2 (afconvert decode path, real local-file
decode, fetch-features run.sh wiring, fm prompt with the
measured section).

## 2026-12-22 — EXPERIMENTAL exp-2026-12-22.2: measured song features (not a stable release)

Experimental only, prerelease, never auto-installed, never merged
into main as stable. Base is exp-2026-12-22.1. Spencer reviewed
the direction Dec 22 and said publish today when ready; an
independent review pass fixed: preview --limit now caps attempted
songs not just successes, the unique-title Spotify fallback now
requires an artist-token overlap (a unique title by a different
artist is a different song), ambiguous Spotify cache entries are
refused, unknown key (-1) is not printed, a corrupt feature-cache
entry cannot crash put_source, HTTP reads are size-capped, and
fetch-features no longer writes an empty cache claiming saved.
Spencer delegated the data-source pick 2026-12-22 ("pick the best
two, or use all three and average it"); chosen: ReccoBeats lookup
through existing Spotify matches + local Apple-preview analysis,
full Mac files replace preview at higher weight, confidence-
weighted fusion, never a naive average.

What changed:
- New `seter_shuffle/song_features.py`: per-source measured
  features with raw values, provenance, fetched date, confidence;
  normalized 0..100 energy; confidence-weighted fusion with
  >25-point disagreement flagging and confidence cut; local_file
  replaces apple_preview in fusion; guess sources refused and a
  low-confidence re-fetch cannot overwrite a measurement without
  force. On-disk cache `song-features.json` (atomic save,
  quarantine on corruption, same pattern as ai-tags.json).
- ReccoBeats fetcher: batch GET /v1/audio-features?ids= (40/call,
  key-free) keyed by Spotify IDs from the mirror track-cache.json
  (exact normalized title+artist, else unique-title with
  artist-token overlap, ambiguous refused). Live sample first, no bulk fetch: 27/30 sampled songs
  returned, 3 absent as empty content; calm mean energy 43,
  intense 64, EVIL J0RDAN 36 is the kind of outlier source two
  exists to catch.
- Apple preview fetcher + analyzer: iTunes Search strict match
  (title, artist token, duration within 3s, preview required),
  about 20 calls/min pacing, decode via ffmpeg else afconvert,
  stdlib DSP (RMS loudness, crest, dynamic range, zero-crossing
  brightness, onset density, tempo by onset autocorrelation
  folded to 70..180 for octave ambiguity). Live sample: 7/9
  strict matches, RMS White Ferrari -20.0 dBFS to SIRENS -8.0.
  No Essentia/librosa/arousal-valence model in core, none faked.
- New explicit `fetch-features` command (CLI + run.sh, read-only
  for Music, no lock): --limit, --source, --spotify-cache,
  --refresh. No network during a normal Flow run.
- AI tagger: PROMPT_VERSION 4, measured feature panel line in the
  prompt with instructions anchoring energy to it, feature hash
  in the tag signature so songs retag when features land.
- `data-quality` now reports measured-feature coverage by source,
  mean fused confidence, and disagreement examples when a feature
  cache exists; says so plainly when none does.
- Energy profile (Spencer 2026-12-22 22:03 PT: EVIL J0RDAN "starts
  out slow for a min 30 then is high energy"; ReccoBeats scalar 36,
  preview could not strict-match). Local analysis splits decoded
  audio into 10s windows, segment energy from the same
  loudness/onset/brightness calibration, stored raw with timestamps.
  Full file only: intro (first 30s), outro (last 30s), mean, peak,
  time-to-peak (peak segment start), slow_start (duration >=60s,
  intro <=45, peak >=65, gap >=25, peak at >=45s) and late_peak
  (peak >=65 at >=60s and >=1/3 through) flags. Full-file scalar is
  65% mean + 35% peak, documented and tested, so a slow intro
  cannot drag a late-peak song to an unflagged low scalar. Preview
  gets a labeled snippet profile only (mean/peak inside the clip,
  position unknown, flags not assessed, intro keys stripped even
  from a lying cache); ReccoBeats stays scalar-only. Prompt panel
  and data-quality carry intro/peak/flags and slow-start examples.
  Synthetic EVIL J0RDAN shape (quiet 90s, loud 90s): intro 18,
  mean 57, peak 97 at 1:30, outro 97, scalar 71, both flags set;
  fused with ReccoBeats 36 it reads 54 with SOURCES DISAGREE plus
  slow-start/late-peak, not a silent 36.
- Tests: 1069 pass (1035 baseline + 34 new in
  tests/test_song_features.py, including 7 energy-profile tests
  and 3 independent-review fix tests;
  prompt-version pin updated to 4, run.sh command-list pins updated
  for fetch-features).
- Known limits / untested on Mac: afconvert decode path, real
  local-file decode of Spencer's library (which Apple Music
  downloads decode at all, so full profiles exist only where a
  file does), fetch-features run.sh wiring, fm prompt with measured section,
  preview snippet bias (usually a loud section; low confidence and
  lower fusion weight by design), preview tempo octave errors
  (fallback only behind ReccoBeats tempo), ReccoBeats values are
  third-party estimates, Spotify match cache must reach the Mac
  (default <ai dir>/spotify-track-cache.json or --spotify-cache)
  before the ReccoBeats leg can run there.

## 2026-12-22 — EXPERIMENTAL: better song data + honest sync wording (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-21.1 (Rediscover pick reasons). Spencer's
2026-12-22 direction: focus on better per-song data, current
data is weak, plus ship the sync-status fix and honest wording.

What changed:
- New `seter_shuffle/song_data.py`: subgenre prior from the raw
  genre string (ordered map, nudges are deltas from the genre
  group nudge so ambient/worship/reggaeton are not
  double-counted; trap/drill/phonk previously matched no group),
  version markers from parentheticals and " - " suffixes only
  (acoustic -12, live +4, remix +8, sped up +10, slowed -10,
  interlude/skit -8, demo -4; explicit/clean recorded, nudge 0;
  remastered deliberately nothing; bare title words like "Live
  Your Life" are not markers), capped total nudge -15..+15.
- Flow's missing-BPM fallback adds the nudge; BPM-present path
  untouched (measured tempo outranks text prior, legacy formula
  byte-for-byte). No subgenre/marker = score exactly as before.
  Before/after: studio cut 57 -> acoustic 45; trap live 57 -> 66.
- New `data-quality` command (CLI + `./run.sh data-quality`,
  changes nothing): mean/banded per-song data confidence
  (coverage: BPM 35, known genre 20, subgenre 10, year 10,
  album 10, duration 15; missing pieces named; not an accuracy
  claim), subgenre/marker/explicit-clean coverage, nudged count,
  largest before/after examples. This is the worklist for the
  next data source (local audio analysis / overviews).
- Sync honesty (Dec 22 incident: upload queue empty, phone
  still showed old order): `bridge/sync-status.applescript`
  ships the string-compare form verified on Spencer's Mac Dec 22
  (reserved `st` variable, undefined enum names fixed; header
  updated from unverified to verified with the order-propagation
  limit stated). `sync_progress.py`, run.sh log/notify, and docs
  say "upload queue empty" + check playlist top on phone, never
  "library fully synced / safe to use your phone" from upload
  counts alone. Exit codes unchanged (0 = queue empty).
- Tests: 1035 pass (1023 baseline + 12 new in
  tests/test_song_data.py: marker parsing incl. bare-title and
  remaster negatives, cap, subgenre, BPM-path invariance,
  confidence, report + CLI; sync tests updated to assert the
  honest wording and forbid the old claim; run.sh command-list
  pins updated for data-quality).
- Known limits: subgenre/marker priors are text priors, not
  measurements; confidence is coverage, not accuracy; markers
  in odd placements (mid-title, feat. segments) are missed on
  purpose rather than guessed. No new network source or API key
  in this build; local audio analysis is the next step and needs
  Mac-side file access design. Bridge change is the Dec 22
  Mac-verified sync-status form; data-quality run.sh wiring is
  untested on a Mac. Mac spot check: `./run.sh data-quality`
  and `./run.sh sync-status`.

## 2026-12-21 — EXPERIMENTAL: Rediscover picks explain themselves (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-20.1 (Flow genre streak + share cost).

What changed, nothing else:
- A Rediscover preview printed each pick as bare
  "artist - title", so a surprising pick could not be checked
  against the scoring: never played, favorited, forgotten for
  years, or dragged down by skips and picked anyway all looked
  the same. Each printed pick now carries its reason
  (`rediscover_reason` in seter_shuffle/rediscover.py), in
  `rediscover-preview` and in the plain `rediscover` command's
  log alike, the same way the pick summary already printed for
  both: the forgotten gap from the same base date the weight
  multiplier used, plays with the 10-play cap named when it
  binds, favorited, only the rating tiers that move the weight
  (80+ up, 1..40 down; a middle rating changes nothing and gets
  no clause), and skips. The forgotten cap (5x stale_days) is
  named when it binds, so "added 900d ago" does not read as nine
  hundred days of extra weight.
- Honesty detail: a played song whose dump has no play date
  gets its forgotten multiplier from the date added
  (`_base_date`), so its reason says "no play date, added Nd
  ago" instead of dressing the add date up as a last-play gap.
  A never-played song dates from when it was added, and a song
  with no usable date says so.
- Bug fix paired with it, same preview lines: a blank artist or
  title printed as "1.  - ", a pick nobody could identify in
  the log. It now falls back to "unknown artist" and
  "(untitled, id ...)" with the persistent ID, the one handle a
  blank-tagged song still has. A negative preview count also
  sliced from the end and claimed more songs remained than
  exist; it now clamps to showing none.
- Print-only: no pick, order, cap, spacing, history, or file
  changes; `--quiet` still prints nothing. No new setting.
- Tests: 1023 pass (1012 + 11 new in
  tests/test_rediscover_reason.py: each clause, both caps
  including the forgotten cap following the stale_days setting,
  the no-play-date wording, the blank-tag fallback, the
  negative-count clamp, and a CLI rediscover-preview run
  printing a reason per pick). No older pinned output changed.
  Mutation check: dropping the annotations in cli.py fails the
  CLI test.
- Known limits: only the first `preview_show` picks print, so
  only those carry a visible reason; the full-list summary line
  still covers the rest in aggregate. The reason names the
  weight's factors, not the draw: picks are weighted random, so
  a lower-weight song can still land ahead of a higher one, and
  the reason does not claim otherwise. No bridge or run.sh
  change, so no new untested-on-Mac bridge code. Mac spot
  check if he wants it: `./run.sh rediscover-preview` and read
  the reason after each pick.

## 2026-12-20 — EXPERIMENTAL: Flow charges genre streaks and share so it cannot lock into one genre (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-19.1 (shuffle/Rediscover runtime lines).

What changed, nothing else:
- The genre term charged 0 for staying in the previous pick's
  genre group and 3 (related) / 8 (unrelated) for switching, so
  once the Flow walk landed in a group it never left while that
  group had arc-fitting songs. Measured here before the change
  (400-song pools, energies alike, 50 picked, 30 seeds): half
  hip-hop / half rock came back 50 of 50 one genre every seed,
  related groups 96% one genre, and a four-genre pool averaged
  a 30-song single-genre run. Genre continuity is a vibe term,
  not a lock-in.
- The walk now charges escalating extra for extending a
  same-group run past four in a row (`_genre_streak_cost` in
  seter_shuffle/flow.py: +6 for the fifth, +12 for the sixth,
  capped at a run of 12), plus a share cost
  (`_genre_share_cost`: 3 per pick a group is ahead of its
  share of the known-genre pool), so breaking a streak in a
  lopsided library does not hand half the set to a minority
  genre. Group 7 (anything else, blank genre tags included)
  never counts on either side, because two untagged or
  obscure-genre songs are not known to share a genre. No new
  setting. Soft, not a cap: a run that fits the arc clearly
  better than every switch still extends, and a one-genre pool
  ranks exactly as before (every candidate pays alike; the
  share excess of the only group is always 0).
- The polish pass charges the same streak term per position,
  so reordering cannot trade the walk's genre blocks back into
  one long run to save genre transitions, and its span rescore
  now reaches `_GENRE_STREAK_MAX_RUN + 1` past the moved span:
  without that reach, merging two genre blocks by moving the
  song between them looked free, because the extra streak
  charges landed after the rescored span (measured: 90/10 pool
  runs of 20+ and arc RMS 3.45 before the reach fix, runs
  around 7 and RMS 1.05 after). The share cost stays walk-only,
  like the repeat cost, because polish cannot change genre
  counts.
- Bug fix paired with it: the polish now also runs the
  swap+reverse path (no relocations) and keeps the lower full
  cost, re-polishing that winner with every move kind. Greedy
  paths are not interchangeable, and the streak term exposed
  pools where relocating early landed in a worse local optimum
  than swap+reverse alone (about 1 cost on a 566 pool, caught
  by the relocate polish tests), breaking the never-worse
  guarantee those tests assert. Both paths only accept strict
  improvements, so the kept result costs no more than either.
- The variety line now ends with the longest known-genre run
  (`flow_variety_summary`), left out when no pick has a known
  genre group, so `flowPreview` shows the block size directly.
- Measured here after the change (same synthetic pools, 30
  seeds): balanced two-genre 50/50 with runs of 5 and arc RMS
  0.65; four genres all present, max share 28%, runs of 5, RMS
  0.92; 90/10 pool 84% majority, runs around 7, RMS 1.05,
  against 58% majority for a streak cap alone and 100% with no
  cap. Synthetic pools, not his library.
- Tests: 1012 pass (1004 + 8 new in
  tests/test_flow_genre_streak.py: the streak ladder and cap,
  the share ladder, balanced/lopsided/four-genre pools over
  seeds, one-genre and unknown pools ranking identically, the
  variety clause present and omitted, and a CLI flowPreview
  run printing it). No older pinned orders changed; the two
  relocate-polish cost comparisons that first failed are the
  keep-the-better-path fix above, not test edits. Mutation
  checks: streak and share steps at 0 bring back 50 of 50 one
  genre; share step at 0 alone drops the 90/10 majority to
  about 30 of 50.
- Known limits: genre groups are coarse (hip-hop/R&B one
  group, pop/dance/electronic one group), so blocks are group
  blocks, not exact-genre blocks, and group 7 songs can still
  run long because their genre is unknown. In a lopsided
  library the majority genre still gives up roughly a sixth
  of the set to minority genres; that is the streak cap
  working, and the preview's longest-genre-run clause shows
  it. Polish runs two paths, roughly doubling polish time; the
  default 50-song set still polishes in well under a second
  here, a 200-song set took about 3s. No bridge or run.sh
  change, so no new untested-on-Mac bridge code. Mac spot
  check if he wants it: `./run.sh flowPreview` and read the
  longest genre run in the variety line.

## 2026-12-19 — EXPERIMENTAL: shuffle and Rediscover previews print a runtime line (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-18.1 (Flow repeat cost).

What changed, nothing else:
- Flow previews have printed "Flow runtime: about Xh YYm of
  music" since 2026-12-11, but shuffle and Rediscover previews
  only said how many songs they picked, so a sized shuffle
  (`--size 20`) or a Rediscover list hid how long it plays.
  Both now print the same line under their own label after
  their summary line. The estimate lives in one shared helper
  (`runtime_summary` in the new seter_shuffle/runtime.py) that
  `flow_runtime_summary` now delegates to, so the three
  commands cannot drift: a song with no usable duration counts
  at the median of the known ones, the line says how many
  durations were actually known, and below 80% coverage (the
  same gate Flow's time-aware arc trusts durations at) no line
  prints rather than guessing from a minority of the set.
  Flow's line is byte-identical to before.
- Bug fix paired with it: `shuffle_summary` and
  `rediscover_summary` ignored `split_collabs` while the
  spacing and caps they describe honored it. With split-collabs
  on, the shuffle summary reported same-artist clashes the
  spacing pass had already separated and counted one artist
  once per collab string in the distinct/max counts, and
  Rediscover's max-per-artist could read lower than the cap
  the picks were held to. Both summaries now take
  `split_collabs` and the CLI passes the setting through, the
  same way `flow_variety_summary` already did.
- Print-only: no order, pick, cap, spacing, or file changes;
  `--quiet` still prints nothing. No new setting.
- Tests: 1004 pass (994 + 10 new in
  tests/test_preview_runtime.py: the three labels sharing one
  estimate including Flow's exact old line, hour and second
  spans, median estimate with the known count, the 80%
  coverage gate at and below the line, unusable durations
  (NaN, infinity, zero, negative, boolean), both split-collabs
  summaries against their off behaviour, and CLI shuffle /
  rediscover preview runs printing the line after the summary
  plus no line when the dump carries no durations). No older
  pinned output changed (the fixture dump has no durations).
  Mutation check: coverage gate 0 fails 7 of the 10 new tests.
- Known limits: the runtime is an estimate whenever any
  duration is missing, and it says so via the known count;
  a list under 80% duration coverage gets no line at all.
  No bridge or run.sh change, so no new untested-on-Mac bridge
  code. Mac spot check if he wants it:
  `./run.sh shuffle-preview` (or `rediscover-preview`) and read
  the runtime line under the summary.

## 2026-12-18 — EXPERIMENTAL: Flow charges repeats so one artist cannot fill the set (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-17.1 (Rediscover album cap).

What changed, nothing else:
- Artist and album spacing in the Flow walk only keep repeats
  apart; neither stops one artist (or one soundtrack album,
  through different artists) from filling the set a few slots
  apart. Measured here before the change: a dominant artist with
  100 arc-fitting songs in a 400 pool took 17 of 50 picks on
  every seed, exactly the spacing limit, with 300 other artists
  available. The walk now charges escalating extra for a fourth
  and later pick by the same artist, and the same for a fourth
  and later pick from the same album (`_repeat_cost` in
  seter_shuffle/flow.py: +5, +10, +15, ...; three free picks
  matches the Rediscover per-artist cap's default, so there is no
  new setting; blank artist/album keys never count, and the two
  costs stack for a same-artist same-album repeat).
- Soft cost, not a cap: it sits far below spacing (1000) and the
  stranded rule (500), a repeat that fits the arc clearly better
  than every fresh alternative still lands, and a one-artist or
  one-album pool ranks as before because every candidate pays
  alike. The polish pass only reorders the picked set, so the
  repeat counts are walk-only and polish rules are unchanged.
- `flow` and `flowPreview` print a variety line under the chart
  (`flow_variety_summary`): distinct artists, max by one artist,
  max from one album, counted with the same keys the walk uses
  (featuring and split-collabs settings included). Clauses with
  nothing to count are left out.
- Measured here on synthetic pools (50 picked, 30 seeds): the
  dominant artist fell from 17.0 picks to 3.0, distinct artists
  rose 34.0 to 48.0, arc RMS 0.57 to 0.59; the soundtrack-album
  version (distinct artists, one album) fell 17.0 to 3.0 the
  same way. Synthetic pools, not his library.
- Tests: 994 pass (987 + 7 new in tests/test_flow_repeat_cost.py:
  the cost ladder, dominant artist and soundtrack album held to
  3 over 10 seeds each with the set still filling, one-artist
  pool still filling, blank keys never counting, variety line
  exact text including split collabs, and a CLI flowPreview run
  printing the line). Three older pinned-output tests updated
  for the new variety line; no pinned order changed. Mutation
  check: repeat step 0 fails 3 of the 7 new tests.
- Known limits: in a dense pool the soft cost acts like a cap at
  three per artist/album, because a fresh alternative is almost
  always within 5 energy; a beloved artist gets three Flow songs
  unless his songs fit the arc clearly better than the rest.
  Same-artist same-album repeats pay both costs, so one album by
  one artist is held tighter than either alone. No bridge or
  run.sh change, so no new untested-on-Mac bridge code. Mac spot
  check if he wants it: `./run.sh flowPreview` and read the
  variety line under the chart.

## 2026-12-17 — EXPERIMENTAL: Rediscover caps songs per album too (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-16.1 (Flow polish reverse moves).

What changed, nothing else:
- Rediscover capped songs per artist
  (`rediscover_max_per_artist`, default 3), but one soundtrack
  or compilation could still flood the picks: its tracks all
  name different artists, so every one passed the cap. Picks
  are now also capped per album at the same number
  (`_sample_picks` in seter_shuffle/rediscover.py), so there
  is no new setting to learn: 0 still means no limit, for
  artists and albums alike. Album names match through the
  existing `album_key` normalisation (case and extra spacing
  ignored), and blank album tags never count against each
  other, matching album spacing elsewhere.
- The staged relaxation is unchanged in shape: both rules,
  then cooldown only (caps relaxed), then caps only, then
  neither, then the weight-ordered fill. A pool too small to
  fill under the caps therefore breaks a cap before it
  repeats a song picked inside the cooldown window, exactly
  as the artist cap already behaved.
- The Rediscover summary line now ends with the max per album
  next to the max per artist (`rediscover_summary`), left out
  when no pick names an album, so `rediscover-preview` shows
  whether one album dominates the list.
- Measured here on a synthetic pool (20 heavy soundtrack
  songs, favorited and 5-star, in a 100-song pool, 30 picks,
  cap 3, 30 seeds): soundtrack picks fell from 16.8 on
  average (max 20, two thirds of the playlist) to exactly 3
  every run. Synthetic pool, not his library.
- Tests: 987 pass (981 + 6 new in
  tests/test_rediscover_album_cap.py: a 10-track soundtrack
  held to the cap over 30 seeds with the playlist still
  filling, case/spacing variants of one album counting as
  one, caps relaxing before a cooldown repeat, cap 0 meaning
  no album limit, and the summary clause present and omitted
  for blank albums). No older pinned orders changed.
  Mutation check: disabling the album cap fails 2 of the 6
  new tests.
- Known limits: the album cap is tied to the artist cap's
  number, so the two cannot be tuned separately; a beloved
  album he wants more of means raising both. Same-album songs
  by one artist were already capped by the artist rule, so
  this only changes multi-artist albums. No bridge or run.sh
  change, so no new untested-on-Mac bridge code. Mac spot
  check if he wants it: `./run.sh rediscover-preview` and read
  the max-per-album count in the summary line.

## 2026-12-16 — EXPERIMENTAL: Flow polish learns reverse moves (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-15.1 (time-aware arc, swap+relocate polish,
live AI-tag listing, rough-transition report).

What changed, nothing else:
- The Flow polish pass swapped pairs and relocated single songs,
  but a short run can sit backwards as a whole, descending where
  the arc climbs (or climbing where it falls), even when no
  single swap or relocation in it helps, because fixing one song
  at a time breaks its neighbours. The polish now also reverses
  interior runs of 3 to 7 songs (`reverse_pass` in
  seter_shuffle/flow.py), under exactly the swap rules: kept
  only when it strictly lowers the order's total cost (arc miss,
  directional, genre, year, flat repeat, mood, artist/album
  spacing, energy jumps past 15), opener and closer never move,
  no new back-to-back artist or album repeat.
- Reversal runs as its own phase after swaps and relocations
  converge, then the phases repeat until a full round improves
  nothing (a reversal can unlock a swap, and so on). Every move
  strictly lowers the cost, so the result never costs more than
  the swap+relocate polish.
- Measured here on synthetic pools (30 seeds each, 50 picked,
  reversal after the swap+relocate polish converged): a small
  60-song pool's cost fell a further 3.70 on average (15 of 30
  runs improved, 1.23 moves per run), a bimodal cold/hot pool
  fell 3.88 (18 of 30), a dense 200-song pool barely moved
  (0.15, 4 of 30). Synthetic pools, not his library. A 400-song
  set polishes in about 2.8s count-based and 3.4s time-aware
  here; the default 50-song set is unchanged in feel.
- Tests: 981 pass (976 + 5 new in
  tests/test_flow_reverse_polish.py: a pinned pool where
  swap+relocate converges at cost 200.75 and reversal reaches
  197.25, cost never rising vs no-reverse with ends fixed and
  no new back-to-back repeats over 20 pools, the final order
  brute-force checked as a local optimum under the full cost
  for every swap, relocation, and reversal in the window,
  time-aware orders valid and no worse under their own clock
  targets, small sets and determinism). No older pinned orders
  changed. Mutation check: reverse window 0 fails the pinned
  test.
- Known limits: reversal is still local (runs up to 7) and the
  cost is still a definition, not a listening test; a dense
  pool gains almost nothing. No bridge or run.sh change, so no
  new untested-on-Mac bridge code. Mac spot check if he wants
  it: `./run.sh flowPreview` and read the arc chart and
  transition report; the order itself is the change.

## 2026-12-15 — EXPERIMENTAL: Flow polish learns relocate moves (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-14.1 (time-aware arc, swap polish, live AI-tag
listing, rough-transition report).

What changed, nothing else:
- The Flow polish pass only swapped pairs of nearby songs, so
  every song between a swapped pair stayed put. Some orders no
  single swap can fix are one relocation away: a song a few slots
  from where it belongs, where moving it there (shifting the
  songs between by one) lowers the cost but trading it with the
  song at its home slot does not, because that song then lands in
  the wrong place. The polish now also relocates each interior
  song up to 6 positions either way (`relocate_pass` in
  seter_shuffle/flow.py), under exactly the swap rules: kept only
  when it strictly lowers the order's total cost (arc miss,
  directional, genre, year, flat repeat, mood, artist/album
  spacing, energy jumps past 15), opener and closer never move,
  no new back-to-back artist or album repeat.
- The two move kinds run in phases, not interleaved: swaps
  converge first (that phase is the old polish exactly), then
  relocations, then swaps again, alternating until a relocation
  phase improves nothing. Interleaving was tried first and the
  tests caught it ending worse than swap-only on some pools (an
  early relocation blocks a better swap sequence; greedy paths
  are not interchangeable). Phases guarantee the result never
  costs more than the swap-only polish.
- Measured here on synthetic pools (30 seeds each, 50 picked,
  relocation after the swap polish converged): a small 60-song
  pool's cost fell a further 5.96 on average (22 of 30 runs
  improved, 2.33 moves per run), a bimodal cold/hot pool fell
  7.67 (18 of 30, jumps over 20 fell 2.13 to 2.00), a dense
  200-song pool barely moved (0.28, 5 of 30). Relocation earns
  its keep where the pool is too thin for swaps to fix the order.
  Synthetic pools, not his library. A 400-song set polishes in
  about 3.2s count-based and 4.1s time-aware here (was about
  2.5s swap-only); the default 50-song set is unchanged in feel.
- Tests: 976 pass (971 + 5 new in
  tests/test_flow_relocate_polish.py: a pinned pool where swaps
  converge at cost 229.5 and relocation reaches 227.25, cost
  never rising vs swap-only with ends fixed and no new
  back-to-back repeats over 20 pools, the final order brute-force
  checked as a local optimum under the full cost for every swap
  and relocation in the window, time-aware orders valid and no
  worse under their own clock targets, small sets and
  determinism). No older pinned orders changed. Mutation check:
  relocate window 0 fails the pinned test.
- Known limits: relocation is still local (6 positions) and the
  cost is still a definition, not a listening test; a dense pool
  gains almost nothing. No bridge or run.sh change, so no new
  untested-on-Mac bridge code. Mac spot check if he wants it:
  `./run.sh flowPreview` and read the arc chart and transition
  report; the order itself is the change.

## 2026-12-14 — EXPERIMENTAL: Flow names its rough transitions (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus the 2026-12-11 time-aware arc, the 2026-12-12 polish pass,
and the unpublished 2026-12-13 live AI-tag listing, which ships
in this same build (its push did not complete on 2026-12-13).

What changed, nothing else:
- `flow` and `flowPreview` now print a rough-transition report
  under the arc chart and runtime line
  (`flow_transition_report` in seter_shuffle/flow.py, wired in
  cli.py): every neighbouring pair whose energies differ by more
  than 15, the jump size the polish pass already charges for,
  worst first, capped at five with the remainder counted. Each
  line names both positions and both songs with their energies
  and the jump size, so a lurch the chart bucketed away is
  findable in the playlist. A smooth order prints one line
  saying so with its biggest step, so silence never means the
  check did not run. Fewer than two songs, or energies that do
  not line up with the tracks, prints nothing.
- Print-only: ordering, files, and playlists are untouched, and
  `--quiet` still suppresses it with the rest of the preview.
- Tests: 971 pass (965 + 6 new in
  tests/test_flow_transition_report.py: exact worst-first lines,
  a jump of exactly 15 not counting as rough, the five-line cap
  with the rest counted and equal jumps in playlist order, the
  smooth-order line, no-pair cases, and a CLI flowPreview run
  proving the report prints after the chart). Four older
  pinned-output tests updated for the new tail lines (arc
  summary tail x2, chart rows, runtime line position), each
  noting the 2026-12-14 report. Mutation check: counting a jump
  of exactly 15 as rough fails 2 of the 6 new tests.
- Known limits: energy is the only signal in the report; a
  same-energy genre clash still will not show. No bridge or
  run.sh change, so no new untested-on-Mac bridge code, but the
  report (and the 2026-12-13 live AI-tag lines shipping with
  it) still want one real Mac Flow run to eyeball. Mac spot
  check if he wants it: `./run.sh flowPreview`, read the report
  under the chart, and with AI on and uncached songs in the
  pool, watch the AI tag lines land during the fetch.

## 2026-12-13 — EXPERIMENTAL: Flow lists each AI tag live as it is fetched (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus the 2026-12-11 time-aware arc and the 2026-12-12 polish pass.
Spencer asked for this 2026-12-13 for the next experimental build.

What changed, nothing else:
- While Flow fetches AI tags, each song is listed live as it is
  fetched instead of the run staying silent until the final
  "AI tags:" summary. One line per song that needed fetching,
  emitted the moment its batch or single retry returns
  (`FlowTagger._emit_progress` in seter_shuffle/ai_tags.py):
  `AI tag 3/45: Artist - Title (energy 72, mood driving)`, with
  the running count and total, artist and title, and the fetched
  energy and mood when available (energy alone when the model
  returned no usable mood). A song attempted and failed lists as
  `(failed, keeping heuristic energy)` when it fails. Lines go to
  stderr through `_stderr_log`, which flushes every line, so they
  appear during the run in the terminal and in the daily log
  (run.sh captures stderr into daily.log / run.log via tee). The
  final summary line in cli.py now flushes too.
- Cached songs get no individual line and are not in the total:
  the count is over songs that needed fetching this run, so a
  fully cached run lists nothing. Songs never attempted because
  tagging stopped (license not accepted, time budget, consecutive
  failures, `fm` missing) are not listed one by one; the existing
  "AI tagging stopped: ...; N songs keep heuristic energy" line
  covers them, so an early stop does not flood the log with the
  whole pool. Songs given up on inside a chunk when the time
  budget runs out mid-retry are listed as failed, matching how
  they were already counted.
- `--quiet` suppresses the progress lines and the summary (it
  prints nothing but errors); the stopped line still prints.
  Callers that pass a silent `log` get silent progress too, since
  progress defaults to the log sink.
- Fixed along the way: an AiUnavailable partway through a chunk
  (for example the license wall on a single-song retry after a
  partly successful batch) used to discard the whole chunk,
  including songs already fetched. Those songs now stay tagged
  and cached, the attempted song lists as failed, and only the
  never-attempted remainder counts as skipped.
- Tests: 965 pass (956 + 9 new in tests/test_ai_tag_progress.py,
  covering lines emitted during tagging proven by a fake-`fm`
  runner snapshotting the progress sink at each respond call
  (first batch's lines out before the second batch is called),
  exact line format with count/total/artist/title/energy/mood,
  cached songs getting no line and not counting in the total,
  failure lines, retry lines landing after batch lines, energy
  without mood, the mid-chunk-unavailable partial keep, a
  flush-per-line check on the default stderr sink, and CLI runs
  proving progress precedes the summary on stderr and --quiet
  suppresses both). Mutation check: buffering the lines instead
  of emitting them fails 8 of the 9 new tests.
- Known limits: a batch of 20 still returns all at once, so its
  20 lines land together when the batch returns; the liveness is
  per batch or per single retry, which is as fine as `fm` allows.
  No bridge or run.sh change, so no new untested-on-Mac bridge
  code, but the live lines still want one real Mac Flow run to
  eyeball. Mac spot check if he wants it: `./run.sh flowPreview`
  with AI on and uncached songs in the pool, watch the lines land
  during the fetch, then check they are in the daily log after a
  daily run.

## 2026-12-12 — EXPERIMENTAL: Flow polish pass, nearby swaps that strictly lower the order's cost (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-06.1 and the unpublished 2026-12-11 time-aware
arc, which ships in this same build.

What changed, nothing else:
- After the greedy Flow walk, interior pairs within 6 positions
  are tried as swaps (`_polish_flow_order` in
  seter_shuffle/flow.py) and a swap is kept only when it strictly
  lowers the order's total cost: arc miss, directional, genre,
  year, flat repeat, mood, artist/album spacing (1000 each), and
  energy jumps past 15 between neighbours at 2 per extra point.
  Passes repeat until no swap improves, capped at 8. The opener
  and closer never move, and no swap may create a back-to-back
  artist or album repeat the walk did not leave (the flat spacing
  charge cannot tell adjacent from two-apart, and measured here
  it traded the latter for the former to save jump cost).
- The jump term lives only in the polish pass, not the walk:
  measured 2026-12-12, charging it during the walk bought almost
  no smoothness and cost real arc accuracy (bimodal pool arc RMS
  8.8 to 10.6 at weight 0.5, 13.9 at weight 1.0), because the
  walk cannot see that a later song would have bridged the gap.
  The polish pass can, and strict-improvement-only means it can
  never make the order worse by its own cost.
- Measured here on synthetic pools (30 seeds each, 50 picked,
  energies 30..98 unless noted): small 60-song pool jumps over 20
  fell 1.27 to 0.43 per run, arc RMS 6.59 to 6.47, genre cost
  147.5 to 146.6; bimodal cold/hot pool jumps 2.40 to 2.07, RMS
  8.90 to 8.78; dense 200-song pool RMS 2.11 to 2.12, genre cost
  unchanged at 60.0, mean step 2.68 to 2.71. Synthetic pools, not
  his library.
- Scoring is span-local (only positions a swap can affect,
  including time-aware target shifts between the swapped songs),
  so a 400-song set polishes in about 2.5s instead of 13s; the
  default 50-song set takes about 0.1s.
- Tests: 956 pass (949 + 7 new in tests/test_flow_polish.py,
  covering a known arc-error improvement 55 to 49, cost never
  rising and ends never moving over 20 random pools, no new
  back-to-back artist, small sets, determinism, time-aware
  validity, and range targets matching full targets). Four older
  pinned orders updated where polish found a better interior
  order (relative arc, dense pool, spacing-vs-stranding, dense
  relative pool), each with the reason in the test. Mutation
  check: polish window 0 fails 2 of the new tests.
- Known limits: the polish cost is a definition, not a listening
  test; it can trade a little arc accuracy for fewer big jumps
  (the dense relative pool test pins one such trade). It only
  reorders songs the walk already picked, never changes the set.
  No bridge change. Mac spot check if he wants it:
  `./run.sh flowPreview` and read the arc chart and runtime line.

## 2026-12-11 — EXPERIMENTAL: the Flow arc follows listening time, not song count, plus a runtime line (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-06.1.

What changed, nothing else:
- The Flow walk used to advance the arc by song count, so the peak
  landed at two thirds of the songs no matter how long they run:
  long openers pushed the peak late in listening time, short
  openers pulled it early. When at least 80% of the pool carries a
  usable duration (the dump already writes duration_ms), each slot
  now aims at the shape's target for the fraction of the runtime
  already played (`flow_target_energy_fraction` in
  seter_shuffle/flow.py, the time-aware twin of
  flow_target_energy; all four shapes work by time). The runtime
  estimate is elapsed time plus one pool-median duration per
  remaining slot, so it corrects itself as picks land and the arc
  always completes on the last song. A first version estimated a
  fixed runtime (flow_size x median) and simulation caught it
  ending a long-opener set at energy 60 instead of falling to the
  tail; the remaining-slots estimate fixed that. A picked song's
  duration is capped to [median/3, 3x median] so one interlude or
  one 20-minute track cannot skew the clock, an unknown duration
  counts as the median, and below 80% coverage (or with junk,
  wrong-length, or no durations, or a set under 3 songs) the walk
  is the old count-based one exactly.
- `flow` and `flowPreview` print a "Flow runtime: about Xh YYm of
  music (N songs, durations known for K)." line under the arc
  chart when at least 80% of the ordered songs carry durations
  (`flow_runtime_summary`); a song without one is estimated at the
  median of the known ones, and the line says how many were known
  so the estimate never poses as exact. `--quiet` still prints
  nothing.
- Measured here on synthetic pools (energies spread 35..95, 50
  songs picked): calm-long/hot-short durations moved the peak
  from 0.64 to 0.67 of the runtime and roughly halved the
  time-weighted distance from the ideal arc (RMS 4.5 to 2.3);
  calm-short/hot-long improved 2.8 to 2.1, random durations 2.3
  to 1.2, equal durations 1.0 to 0.5. These are synthetic pools,
  not his library.
- Tests: 949 pass (929 + 20 new in tests/test_flow_time_arc.py,
  covering the fraction targets for all shapes, the peak landing
  at two thirds of runtime, time-vs-count RMS on long-opener and
  short-opener pools, equal durations, sparse/junk/wrong-length
  durations falling back to the count arc exactly, the two-song
  set, a 10-hour opener not hijacking the clock, prepare_flow
  end to end, the runtime summary formats and 80% floor, and the
  CLI line appearing only with durations). Mutation checks:
  disabling the clock fails 7 of the new tests; removing the
  duration cap fails the huge-track test.
- Known limits: the clock trusts the dump's durations, so a
  library whose duration_ms values are wrong gets a wrong clock
  (the 80% floor and the cap bound the damage, and the order is
  still a valid Flow order either way). The runtime line is an
  estimate whenever any duration is unknown. No bridge change:
  duration_ms was already in the dump. Mac spot check if he wants
  it: `./run.sh flowPreview` and read the runtime line under the
  chart.

## 2026-12-06 — EXPERIMENTAL: flowPreview draws the energy arc as a chart, not just its numbers (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-03.2.

What changed, nothing else:
- Both `flow` and `flowPreview` now print an ASCII energy-arc
  chart under the "Flow arc: ..." summary line: one marker per
  position bucket, top row highest energy, 40 columns wide and 8
  rows tall (`flow_arc_chart` in seter_shuffle/flow.py, wired in
  seter_shuffle/cli.py). The summary line gives the numbers; the
  chart shows the shape of the whole order at a glance. Songs
  sharing a column (a long order in a narrow chart) show their
  highest energy, so a peak is never hidden by bucketing, and a
  flat order draws one horizontal line on the middle row. It
  changes nothing: it only describes an order already computed,
  and `--quiet` still prints nothing.
- Tests: 929 pass (919 + 10 new in tests/test_flow_arc_chart.py,
  covering the rise-and-fall shape, flat and single-song orders,
  bucketed peaks staying visible, width/height dimensions, every
  song landing in exactly one row, the CLI output, and the chart
  drawn from prepare_flow's own energies). The two older
  flowPreview arc tests in tests/test_flow_preview_arc.py were
  updated to pin the chart as the tail of the output instead of
  the summary being the last line. A mutation check flipping the
  bucket peak to its lowest song fails both bucket tests.
  bash -n clean on run.sh (untouched).
- Known limits: the chart is print-only and terminal-width fixed
  at 40 columns; a pool whose energies cluster into a few bands
  leaves blank rows between them, which is the honest shape, not
  a missing row. Mac spot check if he wants it: `./run.sh
  flowPreview` and read the chart under the summary line.

## 2026-12-04 — EXPERIMENTAL: post-daily iCloud sync progress bar, so he knows when it is safe to open Music on his phone (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-03.1 and the 2026-12-04 song overviews (783486a9),
daily self-heal (4477122a) and HTML Options page (77c3c17a).

What changed, nothing else:
- After `run.sh daily` finishes applying changes, run.sh polls the
  Music app and shows a live terminal progress bar until the library
  is fully synced, then prints "library fully synced, safe to use
  your phone" and sends that as a notification. The bar counts
  tracks still in a waiting/uploading cloud state (new read-only
  AppleScript bridge/sync-status.applescript prints one JSON
  object: icloud_library, total, pending, waiting, uploading,
  unknown, synced) and reports synced/total in a 30-wide bar,
  polling every 10 seconds.
- Honest limit: Music exposes no "sync in progress" flag to
  scripting, so the pending count is the measurable part, and
  playlist-order sync has no direct signal. Once pending hits
  zero the bar waits one short settle window (default 90s, still
  polling, so a count that climbs again resumes the bar) before
  declaring synced.
- Edges: if iCloud Music Library looks off (every track unknown),
  it says so once and skips the bar; if sync stalls, it times out
  after 15 minutes and reports the partial state instead of hanging;
  if the daily run changed nothing, a single line is printed
  instead of a bar; Ctrl-C ends the wait as partial, never a crash.
  Fail-soft is mandatory: the lock is released before the bar
  (holding it up to 15 minutes would refuse a manual run started
  during the wait), the bar call is guarded under set -e, every
  outcome is logged, and on any error it logs and prints a plain
  status line instead. Dry runs exit before the bar (nothing
  applied). SETER_NO_SYNC_BAR=1 skips the bar after a daily run.
- `./run.sh sync-status` (main menu choice 11) prints the same
  one-shot status without waiting, returns early before the
  library dump (it never needs one, and a dump failure must never
  hide a sync answer), takes no lock, and always exits 0 like
  daily-status: a pending sync is not a failure of the command.
  The module's own exit codes (0 synced / 1 pending / 2 skipped /
  3 unavailable) are available with --once. Poll/timeout/settle
  are tunable with --poll-seconds/--timeout-seconds/--settle-seconds
  or SETER_SYNC_POLL_SECONDS/SETER_SYNC_TIMEOUT_SECONDS/
  SETER_SYNC_SETTLE_SECONDS (CLI wins over env wins over defaults).
- Fixed along the way: the printed menu list had 11 %s for 12
  args, so "0) Quit" printed on a second printf pass followed by
  ten blank lines. It now has 13 %s for 13 args (title + 11
  choices + quit), and choice 11 is listed.
- Tests: 919 pass (868 + 43 new in tests/test_sync_progress.py,
  covering parsing, rendering, the bridge query, the wait loop
  including settle/climb/timeout/iCloud-off/empty/Ctrl-C/tty vs
  non-tty, one-shot exit codes and main() end-to-end against a
  stub osascript, and 8 new in tests/test_sync_bar.py, covering
  the real run.sh sync-status command against a fake install tree
  with a stub osascript, the lock skip, menu choice 11, and the
  daily-block wiring). A mutation check flipping the pending==0
  gate fails 8 of the new tests plus 1 error. bash -n clean on
  run.sh.
- Known limits: the AppleScript is UNVERIFIED ON A MAC until
  Spencer runs it (the bridge cannot run on this Linux VM); the
  bar measures cloud-status counts, not playlist-order sync, and
  the settle window is the only guard for that. Mac spot check if
  he wants it: install the build, run `./run.sh sync-status`, run
  a daily, watch the bar, and confirm the "safe to use your phone"
  line appears.

## 2026-12-04 — EXPERIMENTAL: HTML Options page with real buttons, same 19 settings as the terminal Options submenu (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-03.1 and the 2026-12-04 song overviews (783486a9)
and daily self-heal (4477122a).

What changed, nothing else:
- `./run.sh options-page [port]` (main menu choice 10) serves the
  Options page on 127.0.0.1 only (default port 8901, next free
  port if busy), prints the URL and opens it in his browser;
  Ctrl-C stops it. A small standard-library-only server
  (seter_shuffle/options_page.py, ThreadingHTTPServer, no
  internet, no extra dependencies) serves one page with real
  toggles, dropdowns, number inputs and buttons for all 19
  settings, grouped AI + Flow / Shuffle / Rediscover / Dedupe +
  probes, each with a plain one-line description.
- The page never touches a settings file: it reads through
  `run.sh options-state` (one JSON object, all 19 settings with
  value and env_locked) and writes through `run.sh options-set
  <key> <value>` (one OK/ERROR line, exit 0/1), which use the same
  getters, validators and setters as the menu, so the page and the
  menu always agree. The terminal Options menu is untouched and
  still offers all 19 entries.
- Env overrides still win: a setting whose SETER_* var was set
  before the process started shows as locked on the page and a
  change is refused, exactly like the menu. The server scrubs
  every SETER_* option var from the environment it hands to run.sh
  children (run.sh exports file values into its children's env)
  and re-adds only the user's real overrides from
  SETER_OPTIONS_PAGE_OVERRIDES, built by run.sh from the
  OPTIONS_*_ENV_SET markers, so a file value never masquerades as
  an override. The playlist rows use the Music playlist list when
  available (SETER_MENU_LIST_FILE is the test hook) and fall back
  to typed names; options-page, options-state and options-set skip
  the single-run lock like the menu (they touch no playlist).
- Fixed along the way: the song-overviews toggle could never work
  in a real run.sh invocation. options_overviews_env_set checked
  the VALUE of SETER_AI_OVERVIEWS, and load_persisted_options
  always exports it (0/1) from the marker file when the env was
  not set, so the menu's choice 19 and options-set always
  reported "set by SETER_AI_OVERVIEWS=1 in the environment" and
  never toggled. It now checks the
  OPTIONS_AI_OVERVIEWS_ENV_SET marker, like the other 18
  settings. The existing overviews/menu tests never saw it
  because they call menu_options without load_persisted_options.
- Tests: 868 pass (830 + 38 new in tests/test_options_page.py, and
  two lock-list pins updated in tests/test_run_lock.py and
  tests/test_shuffle_preview.py): options-state reports all 19
  defaults with correct types and clean JSON stdout, options-set
  round-trips toggles/numbers/enums/playlists and rejects bad
  values, unknown keys and env-locked changes without touching
  the file, menu changes show up in options-state and vice versa,
  the server serves the page and all 19 settings, POSTs round-trip
  to the files on disk and reject bad/env-locked values, a
  file-exported SETER_* var is scrubbed and not treated as an
  override, playlists come from the fixture or report unavailable,
  and the real options-page command serves the page. A mutation
  check reverting the overviews fix fails the two overviews tests.

## 2026-12-04 — EXPERIMENTAL: daily self-heal, so a dropped launchd schedule repairs itself on the next manual run (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-03.1 and the 2026-12-04 song overviews (783486a9).

What changed, nothing else:
- The 8am job com.seter.python.daily fired Nov 2 08:08, Nov 4 08:52,
  Nov 7 08:51 2026 (all late, the Mac asleep at 8am, ran on wake),
  then never again; every run since is manual and works fine. The
  plist is correct (8am, daily.sh, 'My New Sandwich Recipe') and
  his Mac is still on stable v3.5, so the exp-2026-11-27.1 fix
  never reached it. Why the job got unloaded after Nov 7 is
  unknown, and a plist on disk is not a loaded job, so run.sh now
  checks on every interactive manual invocation: if the plist
  exists but `launchctl list` shows no com.seter.python.daily,
  run.sh reloads it (same bootout then bootstrap/load sequence
  setup-python.sh uses) and verifies, logging the repair to
  run.log. If the reload fails it logs the exact setup re-run /
  launchctl load command instead, and the run continues.
- Fail-soft by construction: the check runs before the lock and
  its call is guarded, every fallible step is guarded, it logs
  nothing when the job is loaded, and it logs to the file only,
  never to stdout (report commands print to stdout). It skips
  when stdin is not a terminal (launchd, scripts, pipes), when a
  locked parent holds the run (daily.sh children, self-probe
  children), when launchctl or the plist is missing, and for
  daily-status, which stays read-only; SETER_NO_DAILY_SELFHEAL=1
  opts out, SETER_DAILY_SELFHEAL_FORCE=1 is a test-only override
  for the terminal gate. It never touches the v2.6 job
  com.seter.daily or any other job, and never unloads anything
  except the known plist as part of the reload.
- Tests: 830 pass (818 + 12 new in tests/test_daily_selfheal.py):
  loaded means one list call and no log, unloaded is reloaded
  (bootout, bootstrap, verify list) and the repair is logged,
  bootstrap failure falls back to load, a failed reload is logged
  and the run still exits 0, no launchctl / missing plist / lock
  held / opt-out / no tty without the force override all skip
  silently, daily-status never repairs (its own list call only),
  the self-heal ships once in run.sh and touches no other job,
  and the repair logs to the file only, never stdout. A mutation
  check on a copy (self-heal returning early) fails 5 of the new
  tests. run.sh passes `bash -n`.
- Still unproven on a Mac: the repair has only been exercised
  here against a stub launchctl, not a real dropped job. Mac spot
  check: install the build, run `./run.sh daily-status`, boot the
  job out by hand, run anything in run.sh, and check daily-status
  again. The Dec 4 8am test still stands: something rewrote the
  install + plist on his Mac Dec 3 22:16 PT (looks like a setup
  re-run); if that re-loaded the job, Dec 4 8am fires on its own
  and this fix is the backstop for the next time it drops.

## 2026-12-04 — EXPERIMENTAL: song overviews for the AI tagger, vibe-first, so Flow places songs from what they sound like (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-03.1 (777 tests).

What changed, nothing else:
- The on-device model cannot search the web, so it tagged from
  title/artist/genre/year/BPM alone and guessed wrong on songs it
  did not know. There is now a fetcher (seter_shuffle/
  song_overviews.py) that writes one .txt per song into the AI
  state dir's song-overviews/, and the tagger reads it as vibe
  context. Sources are key-free only (Wikipedia REST summary API
  for the overview text, MusicBrainz for genre tags; the dump
  already knows album and year, so no release lookup is needed).
  No API key is ever required.
- Each file is vibe-first, per Spencer's 2026-12-03 clarification:
  "Sounds like" genre tags, then a Vibe section trimmed to the
  sentences that describe sound, mood, energy and tempo (chart
  trivia and recording history are dropped), then one brief Facts
  line (album, year) and the source URL. A song article is used
  when one exists, else the artist's article, marked as such; a
  page that is not the song (a colour, a film, a disambiguation
  page) is rejected and the song is skipped, never given a wrong
  overview.
- `./run.sh fetch-overviews [limit]` (menu choice 9) fetches only
  songs with no cached .txt, so a re-run is cheap and deleting a
  .txt is how a song gets re-fetched; `--limit N` backfills in
  chunks. Fetches are polite (descriptive User-Agent, 0.5s
  between Wikipedia requests, 1s before MusicBrainz) and
  fail-soft: offline, rate-limited, or article-less songs are
  skipped and counted, never crash the run, never block tagging.
  Fetching writes only .txt files; it never touches a playlist.
- When AI tagging runs, a track with an overview gets its vibe
  notes in the tagging prompt ("Vibe notes (sound, mood and
  energy — use these to place each song on the energy curve)"),
  and the instructions say to use them to judge energy and mood,
  with facts like year secondary. The tag signature covers the
  overview text, so a song is re-tagged when its overview appears
  or changes; a song without one tags exactly as before. The
  prompt version bumped to 3, retiring v2 tags on the next AI
  Flow run (a one-time re-tag, fail-soft and time-budgeted).
- Overviews are on by default and toggleable: Settings
  .ai_overviews, --ai-overviews / --no-ai-overviews,
  SETER_AI_OVERVIEWS, and menu Options choice 19, saved as the
  ai-overviews-off marker file (the default is on, so the marker
  only exists to turn them off). The Options page now shows all
  nineteen choices.
- Tests: 818 pass (777 + 41 new: 35 in tests/test_song_overviews.py,
  4 in tests/test_ai_tags.py, 2 in tests/test_menu_full_options.py):
  slug folding and capping, vibe sentences winning over chart
  trivia with a first-sentences fallback, the vibe-first file
  format with facts brief and the artist fallback marked, the
  store roundtrip and atomic writes, the fetch chain (song
  article, title fallbacks, disambiguation skipped, non-song page
  rejected, artist fallback, offline as None, MusicBrainz failure
  still building an overview, polite delays taken), the backfill
  (cached skipped, same song fetched once, limit caps, empty
  artist/title skipped, a fetcher bug counted not fatal), a CLI
  fetch-overviews run against a local HTTP server standing in for
  both APIs, the --ai-overviews flag / env / garbage-env rules,
  the tagger sending vibe notes to fm and re-tagging when an
  overview appears (and not when overviews are off), the prompt
  unchanged without overviews, and the Options 19 toggle plus its
  env override refusal. A mutation check on a copy (vibe picking
  returning the whole extract, the prompt ignoring overviews)
  fails 3 of the new tests. A live smoke test against the real
  Wikipedia + MusicBrainz APIs fetched Coldplay - Yellow correctly
  (alternative rock / britpop / rock, mood sentence kept) and
  skipped a fake song gracefully.
- Still unproven on a Mac: the fetch and a real AI Flow run with
  overviews have only been exercised here against fixture
  libraries and the live APIs, not a real library. Nothing about
  shuffle, Rediscover, dedupe, undo, restore, Flow ordering, the
  daily run, or the bridge changed.

## 2026-12-03 — EXPERIMENTAL: Flow skips songs played in the last N days, so a Flow set is fresh instead of a replay (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-02.1 (763 tests).

What changed, nothing else:
- Flow used to pick from every eligible song, so a run could replay
  songs he had just heard that morning. It now takes a skip-recent
  window: `flow_skip_recent_days` in Settings (default 0 = off, the
  old behaviour), `--flow-skip-recent-days` on the CLI,
  `SETER_FLOW_SKIP_RECENT_DAYS` in the environment, and menu Options
  choice 18, which sets 0-90 days and saves the pick in the
  `flow-skip-recent-days` file under the settings dir (run.sh
  `options_flow_skip_recent_days` /
  `options_set_flow_skip_recent_days`, loaded by
  `load_persisted_options` like the other settings, env wins
  over the file). With 7 set, a song played 0-6 days ago is left
  out of the pool, one played exactly 7 days ago is in, and a song
  with no played date is never skipped; a played date in the future
  counts as played today (the dump labels local wall-clock time as
  UTC, so a one-hour DST skew can push a just-played song past
  "now"). The skip is a filter in `prepare_flow`, not a score: the
  survivors keep their energies and their walk order, and the
  "eligible" count in the Flow header reflects the filtered pool.
  When the skip would leave nothing eligible, Flow falls back to
  the full eligible set with a stderr warning instead of failing
  the run, so a small library where everything was played yesterday
  still gets a Flow set; the fallback never resurrects disabled or
  disliked songs.
- Measured here on a 6-song pool (played 0, 1, 6, 7, 30 days ago,
  plus never played, all energy 63): skip 7 leaves exactly the
  7-day, 30-day, and never-played songs; skip 1 leaves everything
  but the song played today. The Options page now shows all
  eighteen choices with the Flow skip recent line.
- Tests: 777 pass (763 + 14 new: 12 in
  tests/test_flow_skip_recent.py, 2 in
  tests/test_menu_full_options.py): the window and its boundary,
  never-played songs never skipped, a future played date counting
  as today, the all-recent fallback with its warning (and disabled
  / disliked songs staying out), the survivors' energies and order
  unchanged, the CLI flag / env / flag-wins-over-env / garbage-env /
  clamp rules, the run.sh getter/setter/loader/menu cycle (choice
  18 sets 7, rejects "abc" and 999, and refuses when the env is
  set), and the Options page now showing all eighteen choices with
  the Flow skip recent line. A mutation check on a copy (the skip
  forced to 0 inside prepare_flow) fails 6 of the 12 new tests.
- Still unproven on a Mac: the skip is exercised here against
  fixture libraries, not a real library. Nothing about shuffle,
  Rediscover, dedupe, undo, restore, the daily run, or the bridge
  changed.

## 2026-12-02 — EXPERIMENTAL: Flow arc shapes, so Flow can climb, wind down, or peak twice instead of only rising then falling (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-12-01.1 (734 tests).

What changed, nothing else:
- Flow used to aim at one fixed arc (45..90..40, rising for the
  first two thirds, then falling). It now takes a shape:
  `flow_shape` in Settings (default "arc"), `--flow-shape` on the
  CLI, `SETER_FLOW_SHAPE` in the environment, and menu Options
  choice 17, which cycles arc, rise, fall, wave and saves the
  pick in the `flow-shape` file under the settings dir (run.sh
  `options_flow_shape` / `options_set_flow_shape`, loaded by
  `load_persisted_options` like the other settings, env wins
  over the file). The shapes: arc is the original 45..90..40;
  rise is a steady 40..90 climb; fall is a steady 90..40
  wind-down; wave runs two peaks, 45..90..55..90..40. The
  direction penalty, the stranded-song rule, the relative arc
  rescale, and the AI blending all follow the chosen shape's
  targets, because they all read the same `flow_target_energy`
  (now `flow_target_energy(position, total, shape)`; the new
  `normalize_flow_shape` maps anything unknown to arc, so a bad
  setting can never break Flow). The default arc is unchanged:
  the old pins (45 at slot 1 of 9, 90 at slot 6, 40 at slot 9)
  still hold, and a run with no shape set produces exactly the
  arc order.
- Measured here on a graded pool (energies 40..90 in steps of 5,
  one song per step, total 9): the rise order climbs
  40, 45, 50, 55, 65, 70, 75, 80, 90; the fall order descends
  90, 85, 80, 75, 65, 60, 55, 50, 40; the wave order peaks twice
  (45, 65, 90, 75, 55, 70, 85, 60, 40). End to end on a 30-track
  banded library (10 cold at energy 33, 10 mid at 63, 10 hot at
  93, flow_size 12): rise starts at 33 and ends at 93, fall
  starts at 93 and ends at 33, wave starts at 33, holds a 93,
  and ends at 33, and each shape tracks its own targets better
  than the other shapes' targets.
- Tests: 763 pass (734 + 29 new: 26 in
  tests/test_flow_shapes.py, 3 in tests/test_menu_full_options.py):
  the exact targets for all four shapes, the single-song 50.0
  for every shape, unknown shapes reading as arc (including
  case-insensitive " RISE "), the walk direction each shape
  implies, the rescaled targets following the shape, the graded
  pool orders above, the banded-library end-to-end runs, the
  CLI flag / env / flag-wins-over-env / garbage-env rules, the
  run.sh getter/setter/loader/menu cycle (choice 17 cycles
  arc, rise, fall, wave and back to arc, and refuses when the
  env is set), and the Options page now showing all seventeen
  choices with the Flow shape line. A mutation check on a copy
  (shape forced to arc inside flow_target_energy) fails 11 of
  the 26 new shape tests.
- Still unproven on a Mac: the shapes are exercised here
  against fixture libraries, not a real library. Nothing about
  shuffle, Rediscover, dedupe, undo, restore, the daily run, or
  the bridge changed.

## 2026-12-01 — EXPERIMENTAL: Rediscover's skip penalty is halved, so one skip no longer costs half a song's weight (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-11-30.1 (728 tests).

What changed, nothing else:
- Rediscover's weight used to divide by (1 + skips), so one skip
  halved a song's weight and two skips cut it to a third, on top
  of whatever favorited/rating boosts the song had earned. One
  skip is often an accidental tap or a mood skip, and genuinely
  skip-heavy songs are already excluded by eligibility (3+ skips
  AND more skips than plays), so the divisor only has to rank the
  songs that survive that cut. The divisor is now (1 + skips / 2):
  one skip costs a third of the weight instead of half, two skips
  cost half instead of two thirds, and the penalty still grows
  with every skip, so the ranking by skip count is unchanged.
  Measured here before the fix, in a 50/50 pool of never-skipped
  vs skipped songs (all played 5 times, equally forgotten, 30
  picks, 20 seeds): once-skipped songs took 207 of 600 picks
  (34.5%), twice-skipped 167 of 600 (27.8%). After the fix the
  same pools give 251 of 600 (41.8%, expected 40%) and 207 of
  600 (34.5%, expected 33.3%). Eligibility, history, the artist
  cap, the fill, and the final ordering are untouched, and a
  favorited 4-5-star song skipped once now keeps 70.0 of its
  weight instead of 52.5.
- Tests: 734 pass (728 + 6 new in tests/test_rediscover_skip_divisor.py):
  the exact divisor at 0/1/2/3/8 skips, the penalty still growing
  with every skip, skip-heavy songs still excluded at weight 0.0,
  the once- and twice-skipped pick shares, and the boosted-song
  weight after one skip. One existing pin updated:
  test_never_played_skips_still_divide now expects 1.0 / 2 x 5
  (was 1.0 / 3 x 5). A mutation check on a copy (divisor reverted
  to 1 + skips) fails 7 assertions in the new tests.
- Still unproven on a Mac: the divisor change is exercised here
  against fixture libraries, not a real library. Nothing about
  shuffle, Flow, dedupe, undo, restore, the daily run, or the
  bridge changed.

## 2026-11-30 — EXPERIMENTAL: Flow's pool draw is stratified by energy, so the arc rises and falls even when hot or cold songs are rare (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-11-29.1 (719 tests).

What changed, nothing else:
- When more songs are eligible than `flow_pool_max`, `prepare_flow`
  used to draw the pool uniform-random (`rng.sample` over the whole
  eligible list). In a library that is mostly mid-energy songs, the
  pool could hold too few hot or cold songs for the arc to work
  with: measured here before the fix, a 10,000-song library that is
  98% mid-energy (1% cold at energy 33, 1% hot at 93) came back
  with the arc peaking at 63 instead of 90 and ending at 63
  instead of 33 on the worst of 30 seeds (mean arc error 11.40,
  only ~4 cold and ~4 hot picks per run). The pool is now drawn by
  the new `draw_flow_pool` in flow.py, stratified across four fixed
  energy bands ([5,40), [40,60), [60,80), [80,101]) with an equal
  share each (pool_max // 4, the remainder to the lowest bands
  first). A band with fewer songs than its share contributes all of
  them, and the leftover slots are filled by a uniform draw over
  the songs not yet picked, so the pool still reaches pool_max
  whenever enough songs exist. With no cap (pool_max 0) or no more
  songs than the cap, the whole list is returned in order, exactly
  as before, and the draw stays rng-driven, so a seeded run replays
  it exactly. The walk, the arc, the relative arc, and the AI
  blending are untouched: only which songs reach the pool changes.
- Tests: 728 pass (719 + 9 new in tests/test_flow_stratified_pool.py):
  the draw's quotas on the skewed pool (all 100 cold and all 100 hot
  songs in a 400-song pool, where a uniform draw holds ~4 of each),
  shortfall redistribution (a band with 10 songs gives up 90 slots
  and the pool still reaches 400), an empty band filling without
  error, out-of-range energies landing in the edge bands, no-cap and
  under-cap pools returned whole and in order, same-seed determinism,
  and the end-to-end arc: the skewed library peaks at 93 and ends at
  33 on every one of 30 seeds (mean arc error 8.54), a balanced
  library is unchanged (same 8.54), and an all-mid library still
  completes a full 50-song order. Two mutation checks on copies fail
  the new tests (the prepare_flow call site reverted to `rng.sample`,
  1 failure on the skewed arc test; the helper neutered to a uniform
  draw, 4 failures).
- Still unproven on a Mac: the draw change is exercised here against
  fixture libraries, not a real library; the energies it bands on
  are the same scores Flow already computes. Nothing about shuffle,
  rediscover, dedupe, undo, restore, the daily run, or the bridge
  changed.

## 2026-11-29 — EXPERIMENTAL: Shuffle spreads albums apart, not just artists (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-11-28.1 (704 tests).

What changed, nothing else:
- Shuffle's repair pass now treats a repeated album within the
  spacing window as a clash, the same defect class Flow had
  before its 2026-11-27 fix: a soundtrack or compilation has a
  different artist on nearly every track, so the artist-only
  repair was blind to it. Measured here before the fix, a
  100-song shuffle with 30 tracks from one soundtrack left 14.05
  same-album clashes per run (worst 17), essentially the
  pure-random level (15.06), while artist clashes were 0. A swap
  partner is skipped only when swapping it cannot change either
  clash count (same artist AND same album), so two same-artist
  songs from different albums are still tried as partners. The
  local clash measure counts artist and album clashes separately,
  so a swap that fixes an album clash while an artist clash stays
  still counts as progress: with one artist on every track, a
  position count would never move and the album repair could not
  see its own progress (caught while writing the tests: the first
  version of the same-artist test left the order untouched, and
  the kind-counting fix brought it to 0.5 mean album clashes).
  `shuffle_tracks` and Rediscover's final ordering both pass album
  keys through, so both get the spacing; callers that pass no album
  keys get exactly the old artist-only repair. `album_key` moved
  from flow.py to artists.py so both Flow and shuffle use one
  definition (Flow imports it; `flow.album_key` still resolves).
  The shuffle summary line now reports both counts ("0
  same-artist clashes ... , 0 same-album clashes ...").
- Tests: 719 pass (704 + 15 new in tests/test_shuffle_album_spacing.py):
  the soundtrack pool separated (2.40 mean album clashes, worst 5,
  artist clashes 0), the harder 45/100 pool improved (18.75 mean vs
  ~31 random), spacing 1 back-to-back only (0), a single-album pool
  still completing, blank albums never spaced (identical order to
  the no-album-keys call), no album keys behaving as before,
  same-artist/different-album partners tried (1.0 mean, worst 2,
  vs ~4 random), artist spacing not regressed by album keys
  (dominant-artist mean 5.95 with album keys vs 6.05 without),
  the summary album-clash counts, and a Rediscover integration
  test (album clashes 5.00 to 1.55 per run on the same picks).
  Two test-design bugs were caught by the mutation checks and
  fixed: the clash-counting helpers first measured through
  `_clashes_at`, so a mutant that ignored albums made every count
  read 0 and the tests pass vacuously (helpers now count directly
  from the tracks), and the same-artist test first used distinct
  albums, which can never clash (now five songs from each of two
  albums). Four mutation checks on copies fail the new tests (the
  album check removed from `_clashes_at` plus kind-counting
  reverted, 6 failures; album keys dropped from `shuffle_tracks`,
  4 failures; album keys dropped from Rediscover's spread, 1
  failure; the kind-counting revert alone strands the
  same-artist pool, covered by the same 6).
- Still unproven on a Mac: the repair change is exercised here
  against fixture pools, not a real library; the album string
  comes from the existing dump field, which the bridge already
  writes. Nothing about undo, restore, the daily run, or the
  bridge changed.

## 2026-11-28 — EXPERIMENTAL: `shuffle-preview` prints the would-be shuffle order, changes nothing (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-11-27.1 (687 tests).

What changed, nothing else:
- New `run.sh shuffle-preview [playlist] [size]` and the matching
  CLI subcommand (`shuffle-preview`, alias `shufflePreview`):
  Flow and Rediscover both had preview commands, shuffle did not,
  so the only way to see what a shuffle looks like was to apply
  it and rebuild the playlist. The preview runs the same compute
  as shuffle (the same Fisher-Yates draw, the same artist
  spacing, the same 100/250/500/1000/all size cap, the same
  --allow-duplicates rule for one-playlist dumps) and prints the
  first 25 songs plus the full-list spacing summary, but it never
  probes a mapping, never takes the run lock (so it runs while a
  build holds the lock), and never applies. The order files are
  written to the temp work dir like the other previews and
  deleted with it on exit. A sized in-place preview is allowed
  (it only prints the first N), unlike a sized in-place shuffle,
  which still refuses because it would drop songs. The order is a
  fresh random draw, so a preview shows what a shuffle looks
  like, not the exact order a later shuffle will apply, the same
  convention as flowPreview and rediscover-preview; with the same
  --seed the preview and shuffle produce the identical order.
  The old README line saying there is no preview-only shuffle
  command is fixed to point at this one.
- Tests: 704 pass (687 + 17 new in tests/test_shuffle_preview.py):
  the CLI header ("Nothing was changed"), preview lines and
  spacing summary, the same order as shuffle for the same seed
  (order files identical apart from the command label), the
  `shufflePreview` alias, the --size cap, the 25-song truncation
  with "... and N more", a duplicate ID failing closed without
  --allow-duplicates and passing with it, the order files written
  with the preview label; run.sh wiring pins (command list and
  usage, the read-only no-lock list, shared size parsing with the
  sized in-place refusal staying shuffle-only, the playlist dump
  source, the dispatch branch calling `cli shuffle-preview` with
  no apply_order and no ensure_mapping_for anywhere); and live
  runs of the real run.sh against a fake install tree with a fake
  osascript dump (whole-library and playlist+size previews print
  the order and summary, no lock dir, no mapping file, no backup
  file; a preview runs while a build holds the lock and leaves
  the lock alone; a bogus size refuses before any dump). The
  read-only-list pin in tests/test_run_lock.py now includes
  shuffle-preview. Three mutation checks on copies fail the new
  tests (the "Nothing was changed" marker removed, 7 failures;
  shuffle-preview dropped from the no-lock list, 1 failure; the
  dispatch calling `cli shuffle` instead, 1 wiring + 3 live
  failures).
- Still unproven on a Mac: the preview is exercised here against
  fixture dumps and a stubbed dump call, not a real library; the
  dump path is the same one shuffle uses, and the compute is the
  same one shuffle runs. Nothing about shuffle, flow, rediscover,
  dedupe, undo, restore, the daily run, or the bridge changed.

## 2026-11-27 — EXPERIMENTAL: Flow spaces albums apart, not just artists (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus the unpublished 2026-11-26 staging (exp-2026-11-26.1 and
exp-2026-11-26.2: the daily.sh shortcut, AI always on for daily,
organized previous versions, daily-status, the installer launchd
check, and the run.sh backups command), neither of which reached
GitHub: the latest live release is still exp-2026-11-21.2. This
build folds both in whole, so this tag is the first published
build to carry them.

What changed, nothing else:
- Flow album spacing. Artist spacing could not see albums: a
  soundtrack or compilation has a different artist on nearly
  every track, so the walk could play three songs from the same
  album in a row (same genre, era, and energy, so they cluster
  even though no artist repeats). A track whose album appeared
  within the last `artist_spacing` picks now costs the same 1000
  as a repeated artist, so album spacing wins over vibe and over
  the stranded rule, best effort like artist spacing: when every
  remaining song shares the album, all of them pay the same
  penalty and the ranking is unchanged. New `album_key` in
  flow.py (NFKC + casefold + whitespace collapse; blank album
  maps to "", never a clash), a parallel `recent_albums` window
  in `flow_order`, and `prepare_flow` passes the pool's album
  keys through. The window is the same `artist_spacing` setting,
  so there is nothing new to configure; shuffle is unchanged.
- Tests: 687 pass (678 + 9 new in tests/test_flow_album_spacing.py):
  same-album/different-artist pair separated by the spacing
  window, single-album pool still completes (best effort),
  blank albums never spaced, artist spacing still holds with
  album keys supplied, spacing=1 is back-to-back only, album
  key case/whitespace folding and blank handling, no album keys
  behaves as before, and a prepare_flow integration test with
  two soundtrack songs separated. A mutation check on a scratch
  copy (album penalty removed) fails 3 of the 9 new tests.
- Still unproven on a Mac: the walk change is exercised here
  against synthetic pools, not a real library; the album string
  comes from the existing dump field, which the bridge already
  writes. Nothing about undo, restore, the daily run, or the
  bridge changed.

## 2026-11-26 — EXPERIMENTAL: run.sh backups lists restore points (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-11-26.1 (669 tests). This build folds exp-2026-11-26.1
in whole: the daily.sh shortcut, AI always on for daily, organized
previous versions, daily-status, and the installer launchd check are
all in this tree.

What changed, nothing else:
- New read-only command `./run.sh backups [playlist]`: lists the
  restore points run.sh keeps in $STATE, so a bad build can be
  undone without digging through the state dir by hand. With a
  playlist it lists that playlist's main backup, its `.prev`, its
  `.pre-undo` and `.fix-snapshot`, and its per-run snapshots
  (newest first, 10 shown, with a count of older ones); with no
  playlist it lists every `backup-*.txt` in $STATE, newest first
  (20 shown). Each line gives the song count (one persistent ID
  per line, "1 song" in the singular) and the modified time. A
  missing main backup is reported as "none", not an error: undo
  already refuses on a missing backup, and this is how the user
  finds which older file to feed `restore` instead. The
  per-playlist view resolves the file through `backup_path_for`,
  so a playlist name with spaces or slashes maps to the same
  sanitized file undo uses. The command takes no lock, dumps
  nothing, and never touches a playlist, a setting, or a backup
  file; it is registered alongside daily-status and organize in
  the read-only list.
- Tests: 678 pass (669 + 9 new in tests/test_backups_command.py):
  every backup kind listed with counts and newest-first run
  snapshots, the none-at-all case, the 10-snapshot and 20-file
  caps with older/more counts, a playlist name with a space and a
  slash mapping to the same sanitized file, read-only behaviour
  (no backup file changed, no lock dir created), and the command
  appearing in usage. Two mutation checks on copies fail the new
  tests (the .prev line removed, the snapshot cap changed to 1).
- Still unproven on a Mac: the command is exercised here against
  fake state dirs, not a real install; the `date -r` time display
  is the BSD/GNU-portable form daily-status already relies on.
  Nothing about undo, restore, or the daily run changed.

## 2026-11-26 — EXPERIMENTAL: daily.sh is a shortcut for run.sh daily, AI always on for daily, organized previous versions (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
plus exp-2026-11-21.2 (652 tests).

What changed, nothing else:
- `daily.sh` is now only a shortcut: it resolves its own directory
  and execs `./run.sh daily "$@"`. ALL of the daily logic moved
  into run.sh as a `daily` subcommand (same probes, mapping checks,
  manifest, dedupe, shuffle, flow, rediscover, lock, dry run, and
  log lines; the plist still calls daily.sh with the playlist arg,
  so the interface is unchanged). The daily run logs to
  `$STATE/daily.log`, not `run.log`, and run.sh now honors
  `SETER_STATE_DIR` for that. The lock is taken by the daily
  section itself (a dry run skips it, a refusal says DAILY SKIPPED
  with exit 3), and child run.sh calls inherit `SETER_LOCK_HELD=1`
  as before. The existing daily tests were migrated to the new
  shape (the stub harness now delegates `daily` to the shipped
  run.sh while still stubbing the child calls); no behavioral
  assertion was weakened.
- AI tagging is guaranteed on for the daily run: the daily path
  exports `SETER_AI=1` before the flow step and logs that AI
  tagging is on, so Flow tags with AI even if the `ai-enabled`
  marker file is gone. Manual runs are unchanged: they still
  follow the marker and `SETER_AI`.
- Previous versions are organized. `setup-python.sh install_file()`
  now keeps a replaced file under
  `previous-versions/<YYYYMMDD-HHMMSS>/`, preserving its path
  relative to the install dir, instead of a loose `.bak` file next
  to the live one. New `run.sh organize` sweeps existing loose
  `*.bak-YYYYMMDD-HHMMSS` files (top level, `bridge/`,
  `seter_shuffle/`) into the same buckets, skipping (never
  overwriting) on a destination collision and reporting the
  counts; it moves only, never deletes, never touches live files,
  `$STATE`, or the v2.6 install. setup-python.sh runs that sweep
  after every install, so installing this build organizes the mess
  left by older installs automatically. No pruning or deletion was
  added: every previous-version set is kept.
- New `run.sh daily-status` (read-only, no lock, no Music changes):
  prints whether the daily plist exists with its scheduled
  Hour/Minute and the daily.sh path it calls, whether the job is
  loaded per `launchctl list` ("cannot check on this system" where
  launchctl is missing or `launchctl list` fails), the last daily
  run from `daily.log` with its outcome (`done` vs `DAILY FAILED`
  with the reason), the AI state (marker present, `SETER_AI` set,
  effective on/off), and the newest library-manifest date in the
  install dir's `backups/`.
- Installer verification: after loading the daily schedule,
  setup-python.sh now verifies the job is actually loaded
  (`launchctl list | grep com.seter.python.daily`); if it is not
  loaded it exits non-zero and prints the exact `launchctl load`
  command. (The 8am job last fired Nov 7 2026 while the plist sat
  there looking fine; this is the check that would have caught it.)
- Tests: 669 pass (652 + 17 new in
  tests/test_daily_wrapper_organize.py and
  tests/test_setup_fixes.py): the daily.sh wrapper delegates to
  run.sh daily with args and hooks intact; the daily run exports
  `SETER_AI=1` for the flow step with no marker file, and the
  export exists only in the daily section; organize moves loose
  .baks into timestamp buckets, skips collisions without
  overwriting, reports zero on a clean tree, never touches state
  or sibling dirs, and setup organizes old .baks during install;
  daily-status reports plist/schedule/script/playlist, the
  cannot-check launchctl line, done and failed outcomes, AI state,
  newest manifest, and the nothing-installed case; the launchd
  verification wiring is pinned. Two mutation checks on copies fail
  the new tests (AI export commented out, organize destination
  changed).
- Still unproven on a Mac: the daily section is reviewed here and
  exercised through the stub harness, not executed against Music
  (no osascript or Music app on this machine), so the first real
  8am run through `run.sh daily` is unproven until it fires;
  `daily-status`'s launchctl check is Mac-only and untested here
  (it reports "cannot check on this system" on Linux by design);
  the organize sweep and the launchd verification are likewise
  unproven on a real Mac install until setup runs there. The daily
  job not firing Nov 8-25 is a launchd/scheduling issue, not a
  code issue: manual runs work, and this build changes no
  scheduling, only the code the scheduled job calls.

## 2026-11-21 — EXPERIMENTAL: a failed apply now names a flipped mapping (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the v3.5 stable tree
(641 tests).

What changed, nothing else:
- When a build fails verification, `buildAndVerifyMapping` in
  bridge/apply-order.applescript re-reads the playlist once and
  reports whether it landed in the exact reverse of the desired
  order. That pattern is the signature of a flipped recorded
  mapping: the 2026-11-20 18:40 Flow failure built under
  "forward", landed exactly reversed, and only a fresh self-probe
  afterwards measured "reversed". The error now says so plainly
  and names `./run.sh selfprobe '<target>'` as the next step.
- Nothing else changes: no retry, no flip, the playlist is still
  restored from backup before the error is raised, the run still
  exits non-zero, and a re-read that fails leaves the diagnosis
  off with the generic error standing. A scrambled or partial
  landing gets no diagnosis, only the generic error. The presence
  path is untouched (it ignores order, so a reversed landing
  verifies there); its result record carries the same field, always
  false, so callers can read it on either result.
- Tests: 652 pass (641 + 11 new in tests/test_apply_verify_diagnosis.py):
  the classification the diagnosis mirrors (exact reverse means the
  recorded mapping is flipped, anything else means no diagnosis),
  and static pins that the diagnosis comes from a try-guarded
  re-read, the restore precedes the diagnosis error, and no build
  is retried under the opposite mapping. Two mutation checks on
  copies fail the new tests (branch removed, field dropped).
- Tests: 652 pass, same count in a fresh extraction of the staging
  zip.
- Still unproven on a Mac: the bridge change is reviewed here, not
  executed (no osascript or Music app on this machine), so the new
  error text is unproven until a real failed apply shows it. The
  Mac check is in BRIDGE-SAFETY.md mode 39: build on a throwaway
  with a deliberately stale mapping and confirm the error names
  the exact reverse and the self-probe command, with the playlist
  restored from backup.

## 2026-11-21 — STABLE: v3.5 (promoted from exp-2026-11-21.1)

Stable release, published as v3.5 (not a prerelease) and marked
latest. Version bumped 3.0.11 to 3.5 everywhere it is stamped
(`__version__`, installer marker, banner, installer messages).
Contents are the exp-2026-11-21.1 tree: full 16-setting Options
page, colorful menu with Spencer's own SeTeR SHUFFLE banner art,
Flow source/target playlist config, menu playlist picker, run lock,
AI tagging with the BPM-zero fix (PROMPT_VERSION 2), time-skew fix,
Rediscover never-played weighting and weight-ordered fill, Flow
directional cost and stranded-song fix. 641 tests pass here. The
real-Mac proof items from the experimental line still stand: the
Flow apply failure on his Mac 2026-11-20 18:40 (self-probe then
recorded mapping reversed) has no confirmed re-run yet, and the
AI-tag fix has not been proven on a real Flow run.

## 2026-11-21 — EXPERIMENTAL: Spencer's own banner art, colorful (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-20.6 staging
(exp-2026-11-20.6, 641 tests). Spencer sent his own ASCII art for
the title and asked for it colorful: the run.sh menu banner now
prints his "SeTeR" block first, then his "SHUFFLE" block, exactly
as in his files, byte for byte.

What changed, nothing else:
- The banner art is Spencer's: his "SeTeR" block in bold cyan,
  his "SHUFFLE" block in bold italic magenta (new C_BOLD_MAGENTA,
  italic escape \033[3m closed with \033[23m), then the dim
  "v3.0.11 experimental" line. The printf lines were generated
  from his files, never retyped, and the render was diffed
  against them (piped and pty-stripped): exact match. Colors
  still appear only when stdout is a terminal; piped output
  stays plain with no escape bytes.
- Tests: the banner assertions in tests/test_menu_full_options.py
  now pin distinctive lines from both of his blocks, the italic
  and magenta escapes under a pty, and no escape bytes piped.
  Nothing else in the tree changes: no Options, settings, or
  daily.sh change. Still unproven on a Mac until a real menu run
  shows the colors in his Terminal.
- Tests: 641 pass, same count as .6 (banner assertions reworked,
  no tests added or removed).

## 2026-11-20 — EXPERIMENTAL: full Options page + colored menu banner (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-20.5 staging
(exp-2026-11-20.5, 610 tests, published as a prerelease the same
day). Spencer asked for the Options page to be fully fleshed out
with a list for anything he might want to change, and for run.sh
to be prettier, with colors and an ASCII "SeTeR SHUFFLE" title
with "shuffle" italicized.

What changed, nothing else:
- The Options submenu (menu choice 8) now lists all 16 settings,
  grouped with current values, 0 back: 1) AI tagging for Flow,
  2) AI blend 0.0-1.0 (default 0.6, SETER_AI_BLEND, ai-blend),
  3) AI mood cost 0-10 (default 4, SETER_AI_MOOD_COST,
  ai-mood-cost), 4) Flow size 10-200 songs (default 50,
  SETER_FLOW_SIZE, flow-size; this is Settings.flow_size, not
  the CLI --size output cap), 5) Flow pool 0-1000 (default 400,
  0 = no cap, SETER_FLOW_POOL_MAX, flow-pool-max), 6) Flow source
  playlist, 7) Flow target playlist (moved from entries 4 and 5
  by the renumbering), 8) artist spacing 1-5 (default 2,
  SETER_ARTIST_SPACING, artist-spacing), 9) split collabs,
  10) "feat." counts as same artist (toggle, default ON,
  SETER_FEATURING_SAME_ARTIST, featuring-same-artist holding
  "1" or "0", absent = 1), 11) Rediscover size 5-500 songs
  (default 30, SETER_REDISCOVER_SIZE, rediscover-size; maps to
  Settings.rediscover_min), 12) Rediscover max per artist 0-10
  (default 3, 0 = no limit, SETER_REDISCOVER_MAX_PER_ARTIST,
  rediscover-max-per-artist), 13) Rediscover cooldown 0-90 days
  (default 14, 0 = off, SETER_REDISCOVER_COOLDOWN_DAYS,
  rediscover-cooldown-days), 14) stale after 7-365 days (default
  60, SETER_REDISCOVER_STALE_DAYS, rediscover-stale-days),
  15) probe max age, 16) dedupe match (song/id toggle, default
  song, SETER_DEDUPE_MATCH, dedupe-match holding "song" or "id";
  song = same artist + title counts as a duplicate, id = same
  track ID only). All files live under the settings dir (same
  dir as ai-enabled). An env var already set wins over the file,
  and the menu says so instead of pretending a change took
  effect (same rule as before); the display adds a dim-yellow
  env note per setting. The loader exports the files into the
  env at startup, so direct commands, menu children, and the
  daily run all see the same settings; daily.sh needed no
  changes. Menu input validation mirrors probe max age: a
  non-number or out-of-range value prints a plain message,
  leaves the old value unchanged, and stays in the submenu.
  AI blend accepts decimals (0, 0.x, 1, 1.0).
- Wiring: cli.py _settings_from reads the new env vars
  (_env_int / _env_float: garbage reads as the default, out of
  range clamps into range); explicit CLI flags still win over
  env; --featuring-same-artist is a new BooleanOptionalAction
  flag (Settings.featuring_is_same_artist defaults True). With
  no flags and no env, Settings defaults are unchanged, and no
  Python behavior changes except the new featuring flag.
- The main menu got a banner (run.sh only, menu only): the
  figlet-style "SeTeR" art in bold cyan, "S H U F F L E"
  letter-spaced in bold italic cyan (italic escape \033[3m,
  closed with \033[23m), then a dim "v3.0.11 experimental" line,
  printed at the top of the menu loop each time it redraws.
  Colors exist only when stdout is a terminal ([ -t 1 ]); piped
  or redirected output stays byte-identical, with no escape
  bytes anywhere. Choice lines are bold cyan, section headers
  bold, current values cyan, ON green bold, OFF dim, env-wins
  notes dim yellow, confirmations green, errors red.
  Subcommand and log output is never colorized, and the bare-run
  non-TTY path still prints usage to stderr and exits 2.
- Deliberately NOT included: rediscover percent (not a size,
  confusing), rediscover max cap (500, a safety cap), AI batch
  size, AI time budget, preview count (display-only internals).
- Tests: 641 pass (610 + 31 new in tests/test_menu_full_options.py;
  test_menu_options.py and test_flow_playlists.py updated for the
  renumbering — Flow source/target moved from entries 4/5 to 6/7,
  split collabs from 2 to 9, probe max age from 3 to 15 — and
  their function-extraction lists now include the new helpers).
  Mutation-checked: neutering the env read fails the CLI env
  test, removing the loader's flow-size block fails the loader
  test, removing the italic escape fails both banner italic
  tests. Still unproven on a Mac: the banner and colors on a real
  terminal, and a real Options change landing in a Flow run.

## 2026-11-20 — EXPERIMENTAL: Flow source pool and target playlist are configurable (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-20.4 staging
(exp-2026-11-20.4, 557 tests, published as a prerelease the same
day). Spencer asked for Flow to be configurable about which
playlists it uses, probably in the script options.

What changed, nothing else:
- Flow's source pool is configurable: the whole library (the
  default, unchanged) or one named playlist, e.g. his main
  playlist "My New Sandwich Recipe". SETER_FLOW_SOURCE names the
  pool; unset or empty means the whole library, and the literal
  word "library" (any case) means it too. The menu Options
  submenu (choice 8, entry 6) picks it from the numbered
  playlist list, with whole Library as an explicit choice, and
  typing "library" selects it. The choice is persisted in the
  flow-source-playlist file under the SeTeRShuffle settings dir
  (same dir as ai-enabled / probe-max-age-hours); absent file =
  library, and a bad file (empty, or only whitespace) reads as
  library.
- Flow's target playlist is configurable: SETER_FLOW_TARGET,
  default "SeTeR Flow". The menu Options submenu (entry 7)
  picks it from the numbered playlist list and persists it in
  the flow-target-playlist file; absent file = "SeTeR Flow", and
  a bad file reads as "SeTeR Flow". Playlist names keep their
  spaces in both files.
- An env var already set wins over the file, and the menu says
  so instead of pretending a change took effect (same rule as
  probe max age / split collabs). The loader exports the file
  values into the env at startup, so direct commands, menu
  children, and the daily run all see the same settings.
- Wiring: run.sh's flow branch probes and applies the configured
  target, dumps the configured source playlist when one is set
  (the source needs no probe; a dump is a read), and passes
  --playlist "$TARGET" to the CLI so the order payload label
  matches the real target. flowPreview follows the same source
  and label and changes nothing. The daily run resolves the same
  settings from the same files (load_flow_settings, mirroring
  load_probe_max_age): it probes and checks the configured
  target, and its dry-run log line names the configured source
  and target. The flow step stays `run.sh flow`.
- Safety is unchanged: a flow order is unique by construction
  (the CLI loads the pool with duplicates refused and emits each
  song once), so a doubled source playlist fails the compute
  closed before any apply, and apply_order now forces
  allow_dupes "0" for flow the same way dedupe already forces
  it, so the doubled-source path cannot loosen the bridge's
  second check. validate.py needed no change: its flow rule is
  eligibility plus multiplicity against the dump, and the CLI
  guarantees uniqueness.
- Tests: new tests/test_flow_playlists.py (35 new tests: settings
  defaults/env/file/library/bad-file/spaces, loader and setters,
  the submenu entries and picker wiring, the CLI --playlist
  label, run.sh/daily.sh wiring, and daily dry-run lines),
  plus three pre-existing structural expectations updated to the
  new contract (the menu and pre-dump Flow pre-checks now pin
  `ensure_mapping_for "$(options_flow_target)"` instead of the
  hardcoded "SeTeR Flow"). Full suite 610 tests, all passing.
  Mutation-checked: neutering either picker call, dropping
  --playlist from the flow compute, reverting the allow_dupes
  force, and removing the daily loader call each fail the tests
  that pin them.

## 2026-11-20 — EXPERIMENTAL: AI tagger no longer sends BPM 0 (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-20.3 staging
(exp-2026-11-20.3, 553 tests, published as a prerelease the same
day). Spencer ran `ai-selftest` on his Mac and pasted the raw
reply: BPM 72 -> energy 72, BPM 116 -> energy 116, no BPM ->
energy 0. The model copies the BPM number straight into energy,
and his whole library dumps BPM 0, so every song came back energy
0 and got cached that way in ai-tags.json. Moods did vary
(calm/dark), so the model reads the song lines; only energy is
echoed.

What changed, nothing else:
- `build_prompt` in seter_shuffle/ai_tags.py now treats BPM 0
  the same as a missing BPM: an empty BPM field. Real non-zero
  BPM values are still sent. The same rule is used in
  `track_signature`, so prompt and signature agree.
- PROMPT_VERSION bumped 1 -> 2. The cache freshness check
  compares the stored sig against the current one, and the sig
  includes the prompt version, so every v1 tag (including the
  2026-11-20 zero tags) is treated as stale and re-tagged on
  the next AI Flow run. No manual cache deletion is needed;
  deleting ai-tags.json by hand is still a safe fallback.
- No INSTRUCTIONS change: with no BPM number in the prompt
  there is nothing left to echo. No schema, cache-format, or
  tagger redesign.

## 2026-11-20 — EXPERIMENTAL: bare run.sh opens the menu, plus an Options submenu (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-20.2 staging
(exp-2026-11-20.2, 518 tests, published as a prerelease the same
day). Spencer asked for two things: run.sh should go straight to
the menu when run with no arguments, and the menu should have an
Options section for the new features. Both are in this build.

What changed, nothing else:
- Bare `./run.sh` opens the interactive menu when stdin is a
  terminal (same as `./run.sh menu`). With piped or redirected
  stdin it keeps the old behaviour (usage to stderr, exit 2),
  so a bare run in a script or launchd job can never hang
  waiting for input nobody will type. Every named subcommand
  works exactly as before.
- Menu choice 8) Options opens a submenu showing the current
  values and letting him toggle: AI tagging for Flow, split
  collabs, and probe max age (0-40 hours, 0 = probe every day).
  It confirms each change, rejects a bad probe number with a
  clear message, and 0 returns to the main menu without
  quitting it. The submenu reminds him that AI tagging needs
  `sudo fm license` once plus `ai-selftest` before Flow uses it.
- The options persist in three small files under the
  SeTeRShuffle settings dir (the same dir the AI marker and tag
  cache already use): `ai-enabled` (marker, as before),
  `split-collabs-enabled` (marker), and `probe-max-age-hours`
  (one number). The Python CLI already reads the AI marker
  itself and SETER_SPLIT_COLLABS, so run.sh only turns the
  split-collabs marker into that env var at startup, and
  daily.sh only reads the probe-age file. An env var already
  set wins over the file, and the menu says so instead of
  pretending a toggle took effect. A persisted value is honored
  by menu commands, direct commands, and the daily run: menu
  children are fresh run.sh processes that re-read the files,
  and the toggle keeps the in-process env in step with the
  marker so a stale value can never leak into a child.
- tests/test_menu_options.py (35 tests): bare-run TTY gating
  (pty test plus piped-stdin usage test), options read/write
  and probe-number validation, the submenu end to end, the
  env-override notices, and daily.sh honouring the probe-age
  file in the stub-run harness (skip, zero, env-wins, and the
  over-40 clamp).

Version stays 3.0.11 throughout. The Options submenu touches
nothing in Music and authorizes nothing.

## 2026-11-20 — EXPERIMENTAL: v3.0.10 menu playlist picker grafted in (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-20.1 staging
(exp-2026-11-20.1, 503 tests). Spencer approved adding the picker
because the experimental line never had it: publishing without it
would regress the menu from a numbered playlist list back to typed
names. This closes that one known divergence from stable v3.0.10.

What was ported, nothing else: bridge/list-playlists.applescript
as-is from v3.0.10 (read-only, verified: it only reads the name
of every user playlist and prints one per line), the
menu_pick_playlist function plus its header comment, and the
menu call sites for shuffle, dedupe, and undo in run.sh
(numbered list, 0 to type a name, L for whole-library shuffle,
falls back to typing if the listing fails or is empty).
run.sh was NOT copied wholesale: the experimental run.sh keeps
its own single-run lock and everything else, only the picker
was grafted in. The picker changes nothing in Music and
authorizes nothing: every caller still runs its own gates
afterwards (shuffle's and undo's ensure_mapping_for, dedupe's
own no-precheck path). Version stays 3.0.11. Tests: 518 total
(503 + the 15 picker tests from v3.0.10), all passing here.
Mutation-checked: neutering the numbered pick fails the pick
test, removing the call sites fails the wiring test. The
playlist-listing script itself is still unproven end to end on
a real Mac (already true for v3.0.10): if it fails, the menu
falls back to typing a name.

## 2026-11-20 — EXPERIMENTAL: Claude's v3.0.11 candidate merged into the experimental line (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-19
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command + the 2026-11-14 rediscover pick summary in the real
`rediscover` command + the 2026-11-15 record-history
confirmation + the 2026-11-16 Rediscover weight-ordered fill +
the 2026-11-17 Flow stranded-song rule + the 2026-11-18
Rediscover never-played base + the 2026-11-19 shuffle repair
scan fallback), plus everything in Claude's v3.0.11 candidate
zip (sha256 23fdf5d8c01ebe5eb1bf700092d944383550b24631846c3c9ceb4c673c41fcf4,
reviewed 2026-11-20, 385 tests passing on its own v3.0.10 base).

What the candidate brings in, nothing dropped:
- Time-skew fix: `tracks.dump_now()` measures "now" in the same
  frame as the dump's dates. The bug is real, verified in the
  bridge: dump-library.applescript `jsonDate` writes local
  wall-clock components with a trailing Z, and `parse_date`
  reads it as UTC, so every age was off by the Mac's UTC offset
  (7-8 hours in Seattle). Flow, the audit, and Rediscover's
  forgottenness math now use dump_now().
- Single-run lock in run.sh and daily.sh: one lock directory per
  state folder (mkdir is atomic; macOS has no flock(1)), pid +
  start time recorded, stale takeover when the owner is dead or
  the lock is older than 12 hours, refusal exits 3, trap
  releases on exit, read-only commands (audit, previews, menu)
  and dry runs skip it, child run.sh calls inherit
  SETER_LOCK_HELD=1.
- Probe cadence in daily.sh: SETER_PROBE_MAX_AGE_HOURS=N (1..40,
  default 0 = probe every target every day, as before) skips a
  target's self-probe while its recorded mapping is younger than
  N hours. The 48-hour mapping check still applies.
- Optional AI tagging for Flow (`seter_shuffle/ai_tags.py`, off
  by default): Apple's on-device `fm` CLI tags pool songs with
  energy 0..100 and a mood bucket, cached by persistent ID with
  a metadata signature, blended into Flow at Settings.ai_blend
  with a mood-continuity walk cost. Fail-soft throughout: no
  `fm`, unaccepted license, timeout, or bad JSON leaves songs
  on heuristic energy and Flow runs as before. Turned on with
  --ai, SETER_AI=1, or the ~/Documents/SeTeRShuffle/ai-enabled
  marker file (the marker also covers the daily run). The
  `ai-selftest` subcommand checks the `fm` CLI on the Mac
  before anything is turned on.
- Optional --split-collabs (off by default): "A & B", "A, B",
  "A x B" and similar count as artist "A" for spacing and caps.
- Rediscover history dates now use the local date instead of UTC.

Overlaps, reconciled (one implementation each, no test deleted):
- Artist case-insensitive keys (exp 2026-11-03) and whitespace
  trim (exp 2026-11-11) vs Claude's artist_compare_key: kept
  the experimental line's normalized artist_key and built
  Claude's artist_compare_key on top of it (NFKC + casefold +
  internal-whitespace collapse + split_collabs). All core call
  sites now use artist_compare_key. One assertion in Claude's
  test_v3011_fixes.py was updated to the merged contract:
  artist_key("ABBA") is "abba" in this line (the experimental
  test_core pins the normalized key; Claude's "keeps case" claim
  was true only of v3.0.10's test_core). The test itself stays.
- Rediscover weight-ordered fill (exp 2026-11-16) vs Claude's:
  identical ordering (heaviest first, ties keep library order);
  kept the experimental implementation. Ordering is pinned by
  the experimental test_rediscover_fill_weight.py: reverting
  the fill to library order fails 2 of its 4 tests (verified
  on a copy this run). Claude's own fill test does not pin
  ordering and is kept as a reach-the-target guard only.
- The experimental never-played base 1.0 (2026-11-18) is kept;
  Claude's tree still had the old 0.4 and was not carried over.

Version is 3.0.11 throughout: seter_shuffle/__init__.py,
setup-python.sh VERSION_MARKER, install-or-update.sh and
SeTeR-Shuffle-Install.command banners, so an install stamps
installed-version.txt as 3.0.11. The six installer tests that
pinned "3.0.9" now pin "3.0.11". Historical "v3.0.9"
attributions in comments are untouched. README test counts
fixed (141 / 161 were stale) to the new total, 503.

Note for the publish-time merge: stable has since moved to
v3.0.10, which includes the daily fallback and the menu picker.
This build still does NOT include the v3.0.10 menu picker
(no bridge/list-playlists.applescript, no picker in run.sh, no
test_menu_picker.py): the experimental line forked from v3.0.9
and the picker was never carried over. That gap predates this
merge and is left open deliberately; the stable-promotion merge
must close it, or a later experimental build must. Everything
else in this build is a delta on the experimental line, not on
stable. Tests: 503 passed here (443 baseline + 60 new).

## 2026-11-19 — EXPERIMENTAL: Shuffle repair scans for a fixing swap when random tries miss it (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-18
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command + the 2026-11-14 rediscover pick summary in the real
`rediscover` command + the 2026-11-15 record-history
confirmation + the 2026-11-16 Rediscover weight-ordered fill +
the 2026-11-17 Flow stranded-song rule + the 2026-11-18
Rediscover never-played base). Note for the publish-time merge:
stable has since moved to v3.0.10, which includes the daily
fallback and the menu picker but not the relative arc, the audit
change, the preview changes, the artist-key changes, the
staged-relaxation fix, the directional-cost fix, the repair fix,
the rediscover-preview summary, the audit clock fix, the
genre-case fix, the kept-set fix, the whitespace fix, the shuffle
summary, the flow summary, the rediscover summary, the
record-history confirmation, the weight-ordered fill, the
stranded-song rule, or the never-played base, so this build is
still a delta on the experimental line, not on stable.

**Why, from a real measured gap, not a guess.** The repair pass
fixes a same-artist clash by swapping the clashing song with a
random partner, keeping the swap only when it strictly reduces
the local clash count. Random draws can miss a reducing partner
that exists: with 30 tries over a big list, a rare good partner
is usually never drawn, so the pass gave up on a clash a single
swap would have fixed. Verified live here before the fix: in a
100-song pool with one artist on 45 songs, spacing 1, the pass
left 1.60 clashes on average over 40 seeds (only 9 runs
clash-free), and in a 846-song pool with one artist on 300 songs,
spacing 2, it left 77.1 on average over 10 seeds.

**What changed.** When the random tries fail on a clash,
`spread_artists` now scans the partners in order and takes the
first swap that strictly reduces the local clash count. The scan
has its own budget (5,000 swap evaluations per call), separate
from the 20,000 random-try budget, so a long scan on one clash
cannot starve the random tries for later clashes: a prototype
sharing the 20,000 budget made the 846-song pool worse (77.1 to
91.0 average clashes), while the separate budget makes it better
(77.1 to 74.8). Same-artist partners are still skipped, the same
local-clash measure decides, and the pass is still best effort:
a list one artist dominates cannot be fully separated, and the
pass still gives up rather than looping. Only
seter_shuffle/shuffle.py changed, plus one new test file and one
updated expectation in tests/test_spread_same_key_skip.py (the
pinned order there is now clash-free, [1, 2, 0, 3] instead of
[2, 1, 0, 3], because the scan also fixes the later clash the
old code left); no bridge, run.sh, daily.sh, cli.py, rediscover,
flow, installer, or other file was touched.
Tests here: full suite 443 passed, 0 failed (438 baseline + 5
new in tests/test_spread_scan_fallback.py: the scan fixes a clash
a stuck random stream cannot, same-artist partners are still
skipped, the dominated-pool improvement, the large-pool
no-starvation check, and the guards; the 3 behaviour tests were
run against the unmodified code first and failed, confirming they
test the new behaviour, while the 2 guards passed on the old code
too, as designed).
Measured live here after the change, same pools and seeds: 45
of 100, spacing 1, 1.60 to 1.12 average clashes left (zero-clash
runs 9 to 15 of 40); 40 of 100, spacing 1, 0.05 to 0.00 (38 to
40 zero); 30 of 100, spacing 2, 2.83 to 2.35; 300 of 846,
spacing 2, 77.1 to 74.8; 380 of 846, spacing 1, 18.9 to 17.0.
UNPROVEN ON A MAC: the scan on a real library; it only changes
which swaps the repair pass tries, the output is still a
permutation of the same songs, and `./run.sh shuffle` on a real
playlist must not be used as the spot check, since that rebuilds
the playlist (the unit tests are the safe check).

## 2026-11-18 — EXPERIMENTAL: Rediscover's never-played songs start at the played-song base (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-17
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command + the 2026-11-14 rediscover pick summary in the real
`rediscover` command + the 2026-11-15 record-history
confirmation + the 2026-11-16 Rediscover weight-ordered fill +
the 2026-11-17 Flow stranded-song rule). Note for the
publish-time merge: stable has since moved to v3.0.10, which
includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview changes, the
artist-key changes, the staged-relaxation fix, the
directional-cost fix, the repair fix, the rediscover-preview
summary, the audit clock fix, the genre-case fix, the kept-set
fix, the whitespace fix, the shuffle summary, the flow summary,
the rediscover summary, the record-history confirmation, the
weight-ordered fill, or the stranded-song rule, so this build is
still a delta on the experimental line, not on stable.

**Why, from a real measured skew, not a guess.** A never-played
song added long ago is the most forgotten song possible, but the
old 0.4 base capped it at 2.0 against a 10-play song's 30.0, a
15:1 ratio no amount of forgottenness could close: the forgotten
multiplier caps at 5x for everyone, so the base ratio is the
final ratio. Verified live here before the fix: in an even 50/50
pool (50 never-played, 50 played-10, all added/played 3 years
ago, distinct artists, target 30) never-played songs took 47 of
600 picks (7.8%) over 20 seeds, and a never-played song's weight
was 2.0 against a once-played song's 7.5 at the same
forgottenness.

**What changed.** The never-played base in `rediscover_weight`
is now 1.0, the same base every played song starts from, so the
plays tier (not a 60% unplayed discount) is what separates
played from unplayed. A never-played song tops out at 5.0, still
below a once-played song's 7.5 at the same forgottenness, so
played songs still win at equal forgottenness and unplayed songs
just stop being nearly invisible. The favorited (x3), rating
(x2 / x0.25), and skip (divided by 1 + skips) terms multiply the
new base exactly as they multiplied the old one. No eligibility,
history, artist-cap, staged-relaxation, fill, or ordering rule
changed: the same weights feed the same sampler, and the fill
(2026-11-16) already takes the highest-weight songs left, so it
picks up the new base with no further change. Only
seter_shuffle/rediscover.py changed, plus one new test file and
one updated expectation in tests/test_core.py (the pinned
never-played weight, 0.4 x 5 to 1.0 x 5); no bridge, run.sh,
daily.sh, cli.py, installer, or other file was touched.
Tests here: full suite 438 passed, 0 failed (430 baseline + 8
new in tests/test_rediscover_never_played_weight.py: the weight
value, never-played still below once-played at the same
forgottenness, favorited and rated boosts on the new base, skips
still dividing, recently-added still weight 0, the two even-pool
distributions, and an all-never-played pool still filling the
target; the 6 behaviour tests were run against the unmodified
code first and failed, confirming they test the new behaviour,
while the 2 guards passed on the old code too, as designed).
Measured live here after the change, same pools and seeds: 105
of 600 picks (17.5%, expected 14.3%) against 10-play songs and
251 of 600 (41.8%, expected 40%) against once-played songs.
UNPROVEN ON A MAC: the new base on a real library; it only
changes pick probabilities, and `./run.sh rediscover` on a real
playlist must not be used as the spot check, since that rebuilds
the Rediscover playlist and records history (the unit tests are
the safe check).

## 2026-11-17 — EXPERIMENTAL: Flow's greedy walk stops stranding hot songs at the end (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-16
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command + the 2026-11-14 rediscover pick summary in the real
`rediscover` command + the 2026-11-15 record-history
confirmation + the 2026-11-16 Rediscover weight-ordered fill).
Note for the publish-time merge: stable has since moved to
v3.0.10, which includes the daily fallback and the menu picker
but not the relative arc, the audit change, the preview
changes, the artist-key changes, the staged-relaxation fix,
the directional-cost fix, the repair fix, the rediscover-preview
summary, the audit clock fix, the genre-case fix, the kept-set
fix, the whitespace fix, the shuffle summary, the flow summary,
the rediscover summary, the record-history confirmation, or
the weight-ordered fill, so this build is still a delta on the
experimental line, not on stable.

**Why, from a real stranded ending, not a guess.** The greedy
walk is short-sighted about the tail: on the fall it can spend
a slot on a cold song that fits a later target perfectly,
leaving a hot song with no target left to land on, so the
playlist ends on that hot song after the cold tail. Verified
live here: a 7-song pool [40, 44, 56, 69, 72, 87, 91] came
back [44, 56, 72, 91, 69, 40, 87], ending on the 87, hotter
than everything except the 91 at the peak. Over 2,000 random
pools the old walk ended 811 of them 20+ hotter than they
started, even though the pools had a cold tail to end on.

**What changed.** At each slot `flow_order` now checks the
unused songs against the later arc targets (rescaled ones
when arc_lo/arc_hi are set): a song is stranded when its best
fit among the later targets is bad (at least 20 off) and
clearly worse than its fit at this slot (at least 10 worse),
and any other candidate costs an extra 500 while a stranded
song exists, so the stranded song is picked now. The 500 sits
between the vibe terms (at most ~21 combined) and artist
spacing (1000): it forces the stranded pick over any vibe
consideration, but spacing still beats it, so a stranded song
by a recently used artist still waits. The rule only fires
when a song genuinely has no good home later: a dense pool
never triggers it, a pool with no cold tail at all is
unchanged (the rule cannot invent one), and with no later
slots the set is empty, so the last slot is untouched. Only
seter_shuffle/flow.py changed, plus one new test file and one
updated expectation in tests/test_flow_relative_arc.py (the
rescaled walk now lands the 80 at the peak slot instead of one
slot late; total arc distance unchanged at 33, peak placement
fixed). No bridge, run.sh, daily.sh, cli.py, installer, or
other file was touched, and no pick, weight, eligibility, or
ordering rule changed except the walk itself.
Tests here: full suite 430 passed, 0 failed (421 baseline + 9
new in tests/test_flow_stranded_songs.py: the pinned 7-song
stranding, a minimal 5-song fall case, a dense pool with lower
arc error and a colder end, spacing still beating stranding,
the rule under the relative arc, a dense relative pool
unchanged, an all-hot pool unchanged, the last slot inert, and
a prepare_flow end-to-end check; the 5 behaviour tests were
run against the unmodified code first and failed, confirming
they test the new behaviour, while the 4 guards passed on the
old code too, as designed). The random-pool probe on the real
implementation: over 2,000 pools the rule improves the total
arc error in 445 pools, worsens it in none, total arc error
139,748 to 129,904, playlists ending 20+ hotter than they
start 811 to 488; a 400-track pool builds a 50-song Flow in
0.07s, so the per-slot scan costs nothing measurable.
UNPROVEN ON A MAC: the walk change on a real library; it
changes only the order Flow picks, and `./run.sh flow` on a
real playlist must not be used as the spot check, since that
rebuilds the Flow playlist (the unit tests are the safe check).

## 2026-11-16 — EXPERIMENTAL: Rediscover's last-resort fill takes the highest-weight songs left (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-15
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command + the 2026-11-14 rediscover pick summary in the real
`rediscover` command + the 2026-11-15 record-history
confirmation). Note for the publish-time merge: stable has since
moved to v3.0.10, which includes the daily fallback and the menu
picker but not the relative arc, the audit change, the preview
changes, the artist-key changes, the staged-relaxation fix, the
directional-cost fix, the repair fix, the rediscover-preview
summary, the audit clock fix, the genre-case fix, the kept-set
fix, the whitespace fix, the shuffle summary, the flow summary,
the rediscover summary, or the record-history confirmation, so
this build is still a delta on the experimental line, not on
stable.

**Why, from the fill's own job.** The staged sampling passes
(2026-11-04) pick by weight, but when even the neither-rules pass
cannot fill the target, the fill took the front of the candidate
list in library order: the weights that ranked every sampled pick
were ignored for the last slots, so a weak song sitting early in
the dump could take a slot over a stronger song sitting later.
The fill only fires when sampling is starved, which is exactly
when the pool is skewed, so the songs it reaches for are the
ones the weights already ranked lowest. Verified live here with
a rigged draw stream that always lands on candidate 0, so
sampling picks only the first song and the fill supplies the
rest: a 6-song pool with weights 2.0, 180, 7.5, 10, 15, 20 in
library order came back with the 7.5-weight song instead of the
20-weight one.

**What changed.** The fill in `pick_rediscover` now takes the
highest-weight unpicked candidates, ties keeping library order,
so a pool of equal-weight songs fills exactly as before (the
2026-11-04 staged-relaxation pools all weigh the same, and
their tests pass unchanged). The sampling passes, the staged
relaxation order, the weights, the eligibility, and the history
rules are untouched, and the fill still guarantees a full
playlist when sampling alone cannot reach the target. Only
seter_shuffle/rediscover.py changed, plus one new test file and
one docstring line in the staged-relaxation test (its "front-of-
list fill" line now says "weight-ordered fill"); no bridge,
run.sh, daily.sh, cli.py, installer, or other file was touched.
Tests here: full suite 421 passed, 0 failed (417 baseline + 4
new in tests/test_rediscover_fill_weight.py: the rigged-stream
fill takes the strongest remaining songs, a single fill slot
goes to the heaviest song, equal weights keep library order,
and a pool that fills under both rules still respects the cap
and the cooldown across seeds; the two fill-behaviour tests
were run against the unmodified code first and failed,
confirming they test the new behaviour). UNPROVEN ON A MAC: the
fill change on a real library; it only fires when sampling
cannot fill the target, so a normal-size library preview will
likely never reach it, and `./run.sh rediscover` on a real
playlist must not be used as the spot check, since that rebuilds
the Rediscover playlist and records history (the unit tests are
the safe check).

## 2026-11-15 — EXPERIMENTAL: `record-history` prints a confirmation (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-14
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command + the 2026-11-14 rediscover pick summary in the real
`rediscover` command). Note for the publish-time merge: stable has
since moved to v3.0.10, which includes the daily fallback and the
menu picker but not the relative arc, the audit change, the
preview changes, the artist-key changes, the staged-relaxation
fix, the directional-cost fix, the repair fix, the rediscover-preview
summary, the audit clock fix, the genre-case fix, the kept-set
fix, the whitespace fix, the shuffle summary, the flow summary,
or the rediscover summary, so this build is still a delta on the
experimental line, not on stable.

**Why, from the run log's own job.** Every other step of the daily
run leaves a trace in the run log: shuffle, flow, and rediscover
print a header plus a full-list summary, dedupe prints each removed
duplicate, validate-order and validate-backup print their verdict,
library-manifest prints its count. `record-history` was the
exception: it appended the picked IDs to the cooldown history file
and printed nothing, so the log had no visible proof the cooldown
was actually recorded after a successful Rediscover apply, and an
empty IDs file would have passed through just as silently. Verified
live here: 3 IDs came back with "History recorded: 3 IDs appended
to /tmp/hist-2026-11-15.tsv (cooldown 14 days)." and the file holds
the three dated lines, while an empty IDs file prints "History
recorded: 0 IDs; nothing appended (empty IDs file)." and writes no
file.

**What changed.** `record_rediscover_history` now returns the
number of IDs appended (0 when nothing was written: no picks, or a
cooldown under 1 day), and the `record-history` CLI prints one
confirmation line from that return: "History recorded: N IDs
appended to <history file> (cooldown D days).", singular "1 ID"
when one, "History recorded: 0 IDs; nothing appended (empty IDs
file)." when the IDs file is empty, and "History not recorded:
cooldown is 0 days, nothing was written." when the cooldown is
under 1 day. It is print-only: the history rule, the pruned
entries, and the file content are unchanged, and run.sh already
tees this step's stdout into the run log, so the line lands there
with no runner change. Only cli.py, rediscover.py, and one new
test file were touched; no bridge, run.sh, daily.sh, installer,
or other file was touched. Tests here: full suite 417 passed,
0 failed (410 baseline + 7 new; the new tests were run against
the unmodified code first and all 7 failed, confirming they test
the new behaviour). UNPROVEN ON A MAC: the confirmation is pure
Python and was tested here; no Mac run has exercised it, and the
unit tests are the safe check (the line also lands in the run log
whenever a real Rediscover runs).

## 2026-11-14 — EXPERIMENTAL: the real `rediscover` command prints the pick summary (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-13
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary + the 2026-11-13 flow arc summary in the real `flow`
command). Note for the publish-time merge: stable has since moved
to v3.0.10, which includes the daily fallback and the menu picker
but not the relative arc, the audit change, the preview changes,
the artist-key changes, the staged-relaxation fix, the
directional-cost fix, the repair fix, the rediscover-preview
summary, the audit clock fix, the genre-case fix, the kept-set
fix, the whitespace fix, the shuffle summary, or the flow summary,
so this build is still a delta on the experimental line, not on
stable.

**Why, from the preview's own job.** rediscover-preview has
printed the "Rediscover picks: N songs, X never played, Y
favorited, Z rated 4-5 stars, forgotten A..B days, max C per
artist." line since 2026-11-07, because printing only the first
25 picks hides what the full pick list is actually made of. The
real `rediscover` command printed no such line: run.sh logs the
CLI's stdout, so the daily run log showed only the first 25 picks
of the applied order and hid how much of it was never played,
how much was favorited or highly rated, how long the picks were
forgotten, and whether one artist dominates the list. Verified
live here on the sample fixture: a 4-song Rediscover came back
with 1 never played, 1 favorited, 2 rated 4-5 stars, forgotten
532..2510 days, max 2 per artist, and the old output showed
nothing about that beyond the four listed songs.

**What changed.** One condition in seter_shuffle/cli.py: the pick
summary now prints for `rediscover` as well as
`rediscover-preview`, after the preview list, inside the existing
non-quiet output, and it is the last line printed. It reuses
`rediscover_summary` unchanged, describes picks already computed,
and no pick, weight, eligibility, or ordering rule changed and no
playlist is touched. `--quiet` still prints nothing. The
`rediscover_summary` docstring no longer says "for previews
only", and the CLI help text now mentions the summary. Only
cli.py and rediscover.py (docstring) changed, plus the existing
rediscover summary test file (the old test asserted the real
`rediscover` command printed no summary; it now asserts it prints
the same line rediscover-preview prints, plus a --quiet test). No
bridge, run.sh, daily.sh, installer, or other file was touched.
Tests here: full suite 410 passed, 0 failed (409 baseline + 1
net new test; the new rediscover-prints-summary test was run
against the unmodified code first and failed, confirming it
tests the new behaviour). UNPROVEN ON A MAC: the summary is pure
Python and was tested here; no Mac run has exercised it, and
`./run.sh rediscover` on a real playlist must not be used as the
spot check, since that rebuilds the Rediscover playlist and
records history (the unit tests are the safe check).

## 2026-11-13 — EXPERIMENTAL: the real `flow` command prints the arc summary (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-12
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix + the 2026-11-12 shuffle spacing
summary). Note for the publish-time merge: stable has since moved
to v3.0.10, which includes the daily fallback and the menu picker
but not the relative arc, the audit change, the preview changes,
the artist-key changes, the staged-relaxation fix, the
directional-cost fix, the repair fix, the rediscover-preview
summary, the audit clock fix, the genre-case fix, the kept-set
fix, the whitespace fix, the shuffle summary, or this fix, so this
build is still a delta on the experimental line, not on stable.

**Why, from the preview's own job.** flowPreview has printed the
"Flow arc: N songs, energies lo..hi, starts A, peaks P at #K,
ends B." line since 2026-11-02, because printing only the first
25 songs hides what the full order actually is. The real `flow`
command printed no such line: run.sh logs the CLI's stdout, so
the daily run log showed only the first 25 songs of the applied
order and hid whether it actually rose and fell. Verified live
here on the sample fixture: a 6-song Flow came back ending at
energy 88 after peaking at 98, the pool could not fall further,
and the old output showed nothing about that beyond the six
listed songs.

**What changed.** One condition in seter_shuffle/cli.py: the arc
summary now prints for `flow` as well as `flowPreview` /
`flow-preview`, after the preview list, inside the existing
non-quiet output, and it is the last line printed. It is
print-only: it reuses `flow_arc_summary` unchanged, describes an
order already computed, and no pick, weight, eligibility, or
ordering rule changed and no playlist is touched. `--quiet`
still prints nothing. Only cli.py changed, plus the existing
flow arc test file (the old test asserted the real `flow`
command printed no summary; it now asserts it prints the same
line flowPreview prints, plus a --quiet test). No bridge, run.sh,
daily.sh, installer, or other file was touched. Tests here: full
suite 409 passed, 0 failed (408 baseline + 1 net new test; the
new flow-prints-summary test was run against the unmodified code
first and failed, confirming it tests the new behaviour).
UNPROVEN ON A MAC: the summary is pure Python and was tested
here; no Mac run has exercised it, and `./run.sh flow` on a real
playlist must not be used as the spot check, since that rebuilds
the Flow playlist (the unit tests are the safe check).

## 2026-11-12 — EXPERIMENTAL: shuffle prints a full-list spacing summary (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-11
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix + the 2026-11-11
artist-key whitespace fix). Note for the publish-time merge:
stable has since moved to v3.0.10, which includes the daily
fallback and the menu picker but not the relative arc, the audit
change, the preview change, the artist-key changes, the
staged-relaxation fix, the directional-cost fix, the repair fix,
the rediscover-preview summary, the audit clock fix, the
genre-case fix, the kept-set fix, the whitespace fix, or this
fix, so this build is still a delta on the experimental line,
not on stable.

**Why, from the preview's own job.** flowPreview and
rediscover-preview each print a one-line summary of the whole list
they computed (2026-11-02, 2026-11-07), because printing only the
first 25 songs hides what the full order actually is. shuffle
printed no such line: the first page hid whether the full order
held its artist spacing, and the repair pass is best effort, so
when one artist dominates the list clashes remain with nothing in
the output saying so. Verified live here on the sample fixture:
an 8-song shuffle with one artist on 3 of the songs came back
with 1 same-artist clash still in it after the repair pass, and
the old output showed nothing about that.

**What changed.** New `shuffle_summary` in seter_shuffle/shuffle.py
takes the ordered tracks and the spacing and returns one line:
"Shuffle: N songs, X artists, C same-artist clashes within spacing
S, max M by one artist." The clash count reuses the repair pass's
own `_clashes_at` rule, artist keys come from `artist_key` (so the
case and whitespace fixes apply here too), tracks with no artist
string never clash and do not count toward the per-artist max, and
the max clause is left out when no track names an artist at all.
The CLI prints the line after the preview list for the `shuffle`
command only, inside the existing non-quiet output, and it is
print-only: it is not added to the --out JSON, and it describes an
order already computed, so no pick, weight, eligibility, or
ordering rule changed and no playlist is touched. Only
seter_shuffle/shuffle.py, seter_shuffle/cli.py, and one new test
file were touched; no bridge, run.sh, daily.sh, installer, or
other file was touched. Tests here: 14 new tests in
tests/test_shuffle_summary.py (no clashes when well spread,
back-to-back counts one clash position, spacing-2 clash not
counted at spacing 1, three in a row counts two positions,
empty artist never clashes and drops the max clause, max per
artist, singular forms, case-insensitive and whitespace-variant
keys count as one artist, summary does not change the order,
end-to-end shuffle over 10 seeds reports 0 clashes, CLI prints
the line, --quiet suppresses it), full suite 408 passed,
0 failed (394 baseline + 14 new). The new test file was run
against the unmodified code first and failed to import, confirming
it tests the new code. UNPROVEN ON A MAC: the summary is pure
Python and was tested here; no Mac run has exercised it, and
`./run.sh shuffle` on a real playlist must not be used as the
spot check, since that shuffles the playlist (the unit tests are
the safe check).

## 2026-11-11 — EXPERIMENTAL: artist keys ignore leading/trailing whitespace (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-10
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix +
the 2026-11-10 in-memory dedupe kept-set fix). Note for
the publish-time merge: stable has since moved to v3.0.10, which
includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview change, the artist-key
change, the staged-relaxation fix, the directional-cost fix, the
repair fix, the rediscover-preview summary, the audit clock fix,
the genre-case fix, the kept-set fix, or this fix, so this build
is still a delta on the experimental line, not on stable.

**Why, from the artist key's own job.** The key exists only for
equality comparisons (shuffle/Flow spacing, Rediscover
max-per-artist), and the 2026-11-03 case fix made "Drake" and
"drake" one artist. But rips and taggers also leave stray spaces,
and the key did not strip them: "Drake " and " Drake" were different
keys from "Drake", so those tracks could land back-to-back in a
shuffle or Flow and count separately toward Rediscover's
max-per-artist. The featuring truncation only stripped the tail,
so " Drake feat. X" kept its leading space even after the marker
was cut, and a whitespace-only artist string ("   ") returned a
non-empty key, so it counted as a real artist instead of never
clashing like "" and None. Verified live here before the fix:
artist_key returned 'drake', 'drake ', ' drake', ' drake', and
'   ' for "Drake", "Drake ", " Drake", " Drake feat. X", and
"   " respectively.

**What changed.** `artist_key` in seter_shuffle/artists.py now
strips the raw artist string up front and maps a whitespace-only
string to "". That covers both paths (featuring on and off), since
both return from the stripped name; the marker truncation and its
rstrip are unchanged, and internal spacing is untouched. Only
seter_shuffle/artists.py changed, plus one new test file; no
bridge, run.sh, daily.sh, cli.py, installer, or other file was
touched, and no pick, weight, eligibility, or ordering rule
changed. Tests here: 8 new tests in
tests/test_artist_key_whitespace.py (trailing space is one key,
leading space is one key, featuring truncation strips the leading
space too, featuring-off strips too, whitespace-only is empty,
empty/None still empty, shuffle separates whitespace variants over
20 seeds, Flow separates whitespace variants), full suite 394
passed, 0 failed (386 baseline + 8 new). The 8 new tests were
run against the unmodified code first: 7 failed, confirming they
test the fix and not the old behaviour. UNPROVEN ON A MAC: the
artist-key change is pure Python and was tested here; no Mac run
is needed to prove it, but no Mac run has exercised it either.

## 2026-11-10 — EXPERIMENTAL: in-memory dedupe validation accepts a same-song order when given the kept set (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-09
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix + the 2026-11-09 audit genre-case fix). Note for
the publish-time merge: stable has since moved to v3.0.10, which
includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview change, the artist-key
change, the staged-relaxation fix, the directional-cost fix, the
repair fix, the rediscover-preview summary, the audit clock fix,
the genre-case fix, or this fix, so this build is still a delta
on the experimental line, not on stable.

**Why, from the validator's own job.** The safety gate has two
forms of the same dedupe rule: the file form
(`validate_order_file`, the one run.sh and the CLI use) recomputes
the kept set from the dump, and the in-memory form
(`validate_order_text`, for tests and callers that already hold
the IDs). Two different library IDs can be the same song (a
single plus the album version), and dedupe keeps only one of
them, so a correct dedupe order drops the second ID. The file
form accepted that order; the in-memory form only saw IDs, so it
demanded every unique ID exactly once and refused it. Verified
live here before the fix: for a library of A + B (same song as A)
+ C, the file form accepted the dedupe order ["A", "C"] while the
in-memory form refused it with "dedupe order must be exactly the
library's unique songs (each once)". A safety gate that refuses a
correct order is fail-closed, not dangerous, but the two forms
are documented as the same rules, and they were not.

**What changed.** `validate_order_text` in
seter_shuffle/validate.py takes an optional `dedupe_kept_ids`
(the kept set `split_duplicates` computes); in dedupe mode the
check becomes "the order is exactly those kept IDs, each once,
in any order", matching the file form's set rule. Without it the
old ID-level behaviour is preserved and documented, not silently
changed: an ID-only caller cannot know two IDs are the same song.
Dropping a kept song, repeating one, inventing one, or using the
parameter outside dedupe mode still fails exactly as before.
Only seter_shuffle/validate.py changed, plus one new test file;
no bridge, run.sh, daily.sh, cli.py, installer, or other file
was touched, and no pick, weight, eligibility, or ordering rule
changed. Tests here: 8 new tests in
tests/test_validate_dedupe_kept.py (same-song order passes with
the kept set, is refused without it, dropping/repeating/inventing
still refused with it, kept set may reorder, parameter ignored
outside dedupe mode, and the two forms agree on the same
library), full suite 386 passed, 0 failed (378 baseline + 8
new). UNPROVEN ON A MAC: the validator change is pure Python and
was tested here; no Mac run is needed to prove it, but no Mac
run has exercised it either.

## 2026-11-09 — EXPERIMENTAL: audit counts genre strings case-insensitively (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-08
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary + the 2026-11-08
audit clock fix). Note for the publish-time merge: stable has
since moved to v3.0.10, which includes the daily fallback and
the menu picker but not the relative arc, the audit change, the
preview change, the artist-key change, the staged-relaxation
fix, the directional-cost fix, the repair fix, the
rediscover-preview summary, the audit clock fix, or this fix, so
this build is still a delta on the experimental line, not on
stable.

**Why, from the audit's own job.** The audit's top-genres list
exists so the next genre-map edit is driven by real data, but it
counted raw genre strings: "Rock", "rock", and "ROCK" were three
genres, so genre_distinct was inflated and one genre split across
three lines in the list. Flow itself matches genres
case-insensitively (a lowered substring check), so the audit's
counting contradicted how genres are actually used. Verified live
here before the fix: five tracks in two real genres reported
genre_distinct 5, with counts split as Pop 1, ROCK 1, Rock 1,
pop 1, rock 1.

**What changed.** `audit_library` in seter_shuffle/audit.py now
groups genre strings by their lowercased form; the displayed label
keeps the first-seen casing, so the list still reads as the library
wrote it ("Rock", not "rock"). genre_present / genre_missing are
unchanged (presence is still any non-blank string), and the sort
stays count-descending, then label. Only seter_shuffle/audit.py
changed, plus one new test file; no bridge, run.sh, daily.sh,
cli.py, installer, or other file was touched, and no pick, weight,
eligibility, or ordering rule changed. Tests here: 6 new tests in
tests/test_audit_genre_case.py (case variants are one genre with
the first-seen label, mixed case keeps genres separate,
whitespace plus case merges, present/missing counts unchanged,
format_audit lists the merged genre once, CLI audit end-to-end
lists it once), full suite 378 passed, 0 failed (372 baseline + 6
new). UNPROVEN ON A MAC: the merged top-genres list on a real
library dump; it only reads a dump and prints, and the Mac spot
check below is read-only and safe, not proof.

## 2026-11-08 — EXPERIMENTAL: audit's Flow energy range uses the real clock (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-07
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip +
the 2026-11-07 rediscover-preview summary). Note for the
publish-time merge: stable has since moved to v3.0.10, which
includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview change, the artist-key
change, the staged-relaxation fix, the directional-cost fix, the
repair fix, the rediscover-preview summary, or this fix, so this
build is still a delta on the experimental line, not on stable.

**Why, from the audit's own job.** The audit exists to explain
Flow behaviour, but its "Flow energies (eligible)" line scored
every track clock-free (`flow_energy` with no reference time),
while Flow itself scores with the real clock (played-date recency
and date-added newness). For a library with recently played or
recently added songs the audit's range was wrong by up to 5 points
against what flowPreview actually builds: a song played 5 days
ago scores 56 in Flow but 53 in a clock-free audit, and a song
added a week ago scores 52 in Flow but 50 in the audit. The
audit's range is the one Spencer reads when deciding whether his
library can actually shape a wave, so it should be the range
Flow builds.

**What changed.** `audit_library` in seter_shuffle/audit.py now
takes an optional `now`; when given, the Flow energies use it
(recency/newness nudges apply), and the CLI `audit` command passes
the real clock. With no `now` the old deterministic behaviour is
unchanged (what the existing tests rely on), and the BPM path
never uses the clock either way, so BPM energies are identical
with or without it. Only seter_shuffle/audit.py and
seter_shuffle/cli.py changed, plus one new test file; no bridge,
run.sh, daily.sh, installer, or other file was touched, and no
pick, weight, eligibility, or ordering rule changed. Tests here:
5 new tests in tests/test_audit_now.py (clock-free audit ignores
recency: 50..53; with a fixed clock the range is 51..56 and
matches prepare_flow's energies exactly at the same reference
time; a BPM track scores the same with or without the clock;
format_audit prints the clock-based range; the CLI audit prints
the clock-based range on a clock-stable fixture), full suite 372
passed, 0 failed (367 baseline + 5 new). UNPROVEN ON A MAC: the
audit line on a real library dump; it only reads a dump and
prints, and the Mac spot check below is read-only and safe, not
proof.

## 2026-11-07 — EXPERIMENTAL: rediscover-preview prints a full-list pick summary (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-06
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost + the 2026-11-06 shuffle repair same-artist skip). Note for
the publish-time merge: stable has since moved to v3.0.10, which
includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview change, the artist-key
change, the staged-relaxation fix, the directional-cost fix, the
repair fix, or this fix, so this build is still a delta on the
experimental line, not on stable.

**Why, from the same gap the flowPreview summary fixed.** The
2026-11-02 flowPreview arc summary fixed this for Flow, but
rediscover-preview had the same blind spot: it prints only the
first 25 picks, so the first page hid what the full pick list is
actually made of, how much of it was never played at all, how
much is favorited or highly rated, how long the picks were
forgotten, and whether one artist dominates the list.

**What changed.** New `rediscover_summary` in
seter_shuffle/rediscover.py, printed by the CLI for
`rediscover-preview` only, as the last line after the capped
preview list: "Rediscover picks: N songs, X never played, Y
favorited, Z rated 4-5 stars, forgotten A..B days, max C per
artist." The forgotten range uses each pick's last-play (or
added) date and is left out when no pick has a usable date or no
reference time is given; future dates clamp to 0 days rather than
going negative. Picks with no artist string do not count toward
the per-artist max, and the max clause is left out when no pick
names an artist. Featuring counts as the main artist, matching
the 2026-11-03 artist-key rule. The plain `rediscover` command
is unchanged and prints no summary. Only
seter_shuffle/rediscover.py and seter_shuffle/cli.py changed,
plus one new test file; no bridge, run.sh, daily.sh, installer,
or other file was touched, and no pick, weight, eligibility, or
ordering rule changed. Tests here: 11 new tests in
tests/test_rediscover_preview_summary.py (empty returns None,
single song, mixed counts with a hand-checked forgotten range of
184..731 days, no-dates and no-now omit the forgotten clause,
future date clamps to 0, empty artist does not inflate the max,
no named artist omits the max clause, featuring counts as the
main artist, CLI rediscover-preview prints the summary as the
last line over the full 30-song list while showing only 25, plain
rediscover prints none), full suite 367 passed, 0 failed (356
baseline + 11 new). UNPROVEN ON A MAC: the summary line on a real
library dump; it only describes picks already computed, and the
Mac spot check below is preview-only and safe, not proof.

## 2026-11-06 — EXPERIMENTAL: shuffle repair stops wasting tries on same-artist swaps (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-05
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation + the 2026-11-05 Flow directional
cost). Note for the publish-time merge: stable has since moved to
v3.0.10, which includes the daily fallback and the menu picker but
not the relative arc, the audit change, the preview change, the
artist-key change, the staged-relaxation fix, the directional-cost
fix, or this fix, so this build is still a delta on the
experimental line, not on stable.

**Why, from the repair loop itself, not a guess.** The artist
spacing repair pass tries up to 30 random swap partners per clash
and keeps a swap only if it strictly reduces the local clash
count. But swapping two songs by the same artist leaves every
position's key unchanged, so the before/after check always ties
and the swap is always reverted, while the loop still burned a
try and one of the 20,000 global attempts on it. That waste lands
exactly where the pass is already weakest: when one artist
dominates the list, most random partners share that artist, so a
clash could spend all 30 tries on swaps that could never fix it.

**What changed.** `spread_artists` now skips a swap partner by
the same artist as the clashing song (and the trivial j == p
case) without counting it as a try or an attempt, so the 30 tries
go to partners that could actually change the order. Draws per
clash are capped at 300 (10x the try budget) so a degenerate draw
stream cannot spin the loop; an artist owning ~90% of the list
still gets its full 30 effective tries on average. Only
seter_shuffle/shuffle.py changed, plus one new test file; no
bridge, run.sh, daily.sh, installer, or other file was touched,
and Rediscover uses the same repair pass so it gets the fix too.
Tests here: 3 new tests in
tests/test_spread_same_key_skip.py (a scripted draw stream
burying the one useful partner behind 30 same-key draws now
fixes the clash in pass 1 instead of never reaching it, an
always-same-key stream still terminates promptly under the draw
cap, a dominant-artist list never gets worse), full suite 356
passed, 0 failed (353 baseline + 3 new). One hand-verified
trace: with partners [1]*30 + [2] on keys A,A,B,B, the new code
returns [2, 1, 0, 3] in 631 draws, where the old 30-try loop
returned [0, 2, 1, 3]. UNPROVEN ON A MAC: the repair change on
a real library shuffle; it changes only which swaps the pass
tries, and the Mac spot check below runs tests only, not a
playlist.

## 2026-11-05 — EXPERIMENTAL: Flow walk stops jumping ahead of its own arc (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-04
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys + the 2026-11-04
Rediscover staged relaxation). Note for the publish-time merge:
stable has since moved to v3.0.10, which includes the daily
fallback and the menu picker but not the relative arc, the audit
change, the preview change, the artist-key change, the
staged-relaxation fix, or this fix, so this build is still a delta
on the experimental line, not on stable.

**Why, from a real zigzag, not a guess.** The greedy walk's
distance term is symmetric, so on a near-tie it could jump ahead
of the arc on the rise (a hotter song than the target) or drop
below it on the fall (a colder song than the target), making the
actual sequence zigzag around the arc instead of tracking it. The
relative-arc test pinned a case: a rescaled walk ended its
playlist on 80, the hottest song, against a falling tail, because
40 and 80 tied at the second-to-last slot and the tie-break took
the earlier song. The sequence tracked the arc on distance but
not on direction.

**What changed.** Each walk step now adds a small +5 when a
candidate sits on the wrong side of the arc target for the arc's
direction at that position: above the target while the arc is
rising, below it while the arc is falling. The direction comes
from the arc targets themselves (next target vs current, previous
target at the last slot), so the peak slot counts as falling and
prefers not to undershoot the peak. +5 only breaks near-ties: a
candidate 6+ closer to the target still wins, artist spacing
(1000) still wins over everything, and a flat pool is unaffected
because equal energies are penalised equally. Only
seter_shuffle/flow.py changed (the new `_arc_direction` helper
and the cost term), plus one new test file and one updated
expectation in test_flow_relative_arc.py; no bridge, run.sh,
daily.sh, installer, or other file was touched. Tests here: 10
new tests in tests/test_flow_directional_cost.py (direction
helper including the rescaled arc and last-slot arrival
direction, rise/fall/peak near-ties, closer match still wins,
flat pool unchanged, spacing still beats the penalty,
prepare_flow end-to-end), full suite 353 passed, 0 failed (343
baseline + 10 new). One existing expectation changed by hand
after verifying the new order tracks the arc better (total arc
distance 33 vs 53, and the walk now ends on the coldest song
instead of the hottest). UNPROVEN ON A MAC: the walk change on
a real library dump; it changes only the order Flow picks, and
the Mac spot check below is preview-only and safe, not proof.

## 2026-11-04 — EXPERIMENTAL: Rediscover relaxes its variety rules one at a time (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-03
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary +
the 2026-11-03 case-insensitive artist keys). Note for the
publish-time merge: stable has since moved to v3.0.10, which
includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview change, the
artist-key change, or this fix, so this build is still a delta
on the experimental line, not on stable.

**Why, from a real small-pool case, not a guess.** Rediscover
picks under two variety rules: at most N songs per artist, and
no song picked within the cooldown window. When the pool was
too small to fill the target under both rules, the picker fell
straight to a pass enforcing neither rule, so a slot could be
filled by a song picked two weeks ago even when an extra song
by an already-picked artist would have filled it, and a slot
could break the artist cap even when a cooldown repeat would
have. The cooldown is the point of Rediscover (do not repeat
recent picks), so it should be the last rule broken, not the
first one broken alongside the cap.

**What changed.** `pick_rediscover` now relaxes one rule at a
time, in this order: (1) both rules enforced, (2) cooldown
enforced, artist cap relaxed, (3) artist cap enforced,
cooldown relaxed, (4) neither enforced, and only then the
existing front-of-list fill. The sampler's single
`enforce_rules` flag became two independent flags
(`enforce_history`, `enforce_artist`); no weight, eligibility,
target, ordering, or history-recording rule changed, and a pool
that can fill under both rules behaves exactly as before.
This refines v2.6's single relaxed pass (both rules dropped at
once) by keeping that pass as the last resort only. Only
seter_shuffle/rediscover.py changed, plus one new test file;
no bridge, run.sh, daily.sh, installer, or other file was
touched. Tests here: 4 new tests in
tests/test_rediscover_staged_relaxation.py (cap relaxes before
any cooldown repeat, cooldown relaxes before the cap breaks
twice, both relax only as a last resort to fill the playlist,
strict pool still respects both rules), full suite 343 passed,
0 failed (339 baseline + 4 new). UNPROVEN ON A MAC: the staged
passes on a real library; they only fire when a pool cannot
fill under both rules, so a normal-size library preview will
likely never reach them, and the Mac spot check below is
preview-only and safe, not proof.

## 2026-11-03 — EXPERIMENTAL: artist keys are case-insensitive (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-02
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts + the 2026-11-02 flowPreview arc summary). Note
for the publish-time merge: stable has since moved to v3.0.10,
which includes the daily fallback and the menu picker but not the
relative arc, the audit change, the preview change, or this fix,
so this build is still a delta on the experimental line, not on
stable.

**Why, from a real mismatch, not a guess.** The artists module
always documented case-insensitive matching (the AppleScript
behaviour), but the Python port compared keys with ==, so the
same artist spelled differently across rips ("Drake" vs "drake")
counted as two different artists. That defeated artist spacing in
shuffle and Flow and the max-per-artist count in Rediscover, all
three of which go through artist_key.

**What changed.** artist_key now returns a lowercased key. The key
is used only for equality comparisons, never displayed, so no
output text changes; only which tracks count as the same artist.
Three existing test expectations in test_core.py were updated to
the lowercased keys (they asserted the old case-preserving return).
No bridge, run.sh, daily.sh, installer, or other file was touched.
Tests here: 6 new tests in tests/test_artist_key_case.py (same
artist in three cases is one key, featuring markers still
case-insensitive, featuring-off still lowercases, empty/None
still empty, shuffle separates case variants across 20 seeds,
Flow greedy walk separates a case-variant repeat), full suite
339 passed, 0 failed (333 baseline + 6 new). UNPROVEN ON A MAC: the spacing change on a
real library dump; it changes no playlist by itself, and the Mac
spot check is `./run.sh rediscover-preview`, which prints picks
and writes nothing.

## 2026-11-02 — EXPERIMENTAL: flowPreview prints a full-list arc summary (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-11-01
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback + the 2026-11-01 audit
same-song counts). Note for the publish-time merge: stable has
since moved to v3.0.10, which includes the daily fallback and
the menu picker but not the relative arc, the audit change, or
this preview change, so this build is still a delta on the
experimental line, not on stable.

**Why, from a real preview limit, not a guess.** flowPreview
prints only the first 25 songs (preview_show), so a flat first
page used to hide whether the full 50-song Flow order actually
rises and falls. Spencer's 2026-10-28 preview came back flat
for exactly that reason, and the fix then was judged on the
first 25 energies alone.

**What changed.** `./run.sh flowPreview` now prints one extra
line after the preview list, covering the whole ordered list:
"Flow arc: N songs, energies lo..hi, starts X, peaks Y at
#P, ends Z." The peak position is the first position at the
maximum energy. The plain `flow` command does not print it,
so its JSON output is unchanged, and `--quiet` still prints
nothing. Only seter_shuffle/flow.py (the new
`flow_arc_summary` helper) and seter_shuffle/cli.py (print it
for flowPreview only) changed, plus one new test file.
Tests here: 7 new tests in
tests/test_flow_preview_arc.py (empty, single song, rise and
fall, flat list, tied peak, CLI flowPreview end-to-end with
the summary as the last line, plain flow with no summary),
full suite 333 passed, 0 failed. UNPROVEN ON A MAC: the
summary line on a real library dump; it describes an order
already computed and changes no playlist, so the Mac test is
preview-only and safe.

## 2026-11-01 — EXPERIMENTAL: audit counts same-song library copies (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. Base is the 2026-10-31
experimental staging (v3.0.9 + the 2026-10-30 Flow relative arc +
the 2026-10-31 daily dedupe fallback). Note for the publish-time
merge: stable has since moved to v3.0.10, which includes the
daily fallback and the menu picker but not the relative arc and
not this audit change, so this build is still a delta on the
experimental line, not on stable. Only seter_shuffle/audit.py
changed, plus one new test file; no bridge, run.sh, daily.sh,
installer, or other file was touched.

**Why, from a real confusion, not a guess.** On 2026-10-29 a
Mac run log showed the main playlist at 806 unique songs where
Spencer expected 798: 12 entries were the same song stored as a
different library track, and only the dedupe log explained the
gap. The audit command is the tool for "is my data what I
think it is", but it counted library tracks only, so a library
holding the same recording twice (single + album, matched +
uploaded) looked like more distinct songs than it holds, and a
dedupe total landing below the library size looked like songs
going missing.

**What changed.** `audit_library` now reports two extra
counts, computed with the exact same conservative rule dedupe
uses (same artist + title after normalisation, lengths within
3 seconds when both are known; titles never trimmed of
"(Live)" or "- Remastered"; no-artist tracks never matched by
name): `same_song_groups` (how many songs have 2+ library
copies) and `same_song_extra` (extra copies beyond the first).
A repeated persistent ID is a dump error, not a library copy,
and is never counted here. `format_audit` prints one line
with both numbers, so `./run.sh audit` (via the CLI audit
command) answers the question directly. Tests here: 10 new
tests in tests/test_audit_same_song.py (three-copy group,
two groups, different artist, different lengths, live suffix,
case/whitespace normalisation, missing artist, same-ID repeat
excluded, zero case, and a CLI end-to-end run), full suite
326 passed, 0 failed. UNPROVEN ON A MAC: the audit line on a
real library dump; the counts use only fields already in the
dump, so no bridge change was needed.

## 2026-10-31 — EXPERIMENTAL: daily dedupe fallback for all three targets, on top of v3.0.9 + the 2026-10-30 Flow relative arc (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. This build INCLUDES the
2026-10-30 Flow relative arc (which was prepared but never
published, so no exp-2026-10-30.* tag exists to supersede on
GitHub; this build supersedes that unpublished staging copy
only). The base is the published v3.0.9 stable tree; against
that base, the code changed is daily.sh plus tests, plus the
2026-10-30 flow.py change. No bridge script, run.sh,
installer, or other stable file was touched.

**Why, from a real run, not a guess.** On 2026-10-31 the
v3.0.9 daily run (10:21-10:24 PT) deduped the tripled main
playlist in place (2386 entries to 798), then hit the
SeTeR Rediscover probe's duplicate refusal at 10:24:05 and
exited, because daily.sh only had the duplicate-fallback
dedupe path for the main playlist probe and did
`auto_self_probe || exit 1` for Rediscover and Flow. So
shuffle, flow, and rediscover never ran that morning, and
neither did their description stamps. The v3.0.9 header
even stated the gap plainly ("a doubled generated playlist
is a manual dedupe, not a daily-run repair"); the Oct 31
run proved that manual-repair rule costs a whole daily run.

**What changed.** daily.sh gained one helper,
`probe_target`, used for all three targets in the same
order as before (daily playlist, Rediscover, Flow). On a
probe that refuses ONLY on duplicate entries (wording
checked, never the exit code alone), it runs one in-place
dedupe for that target (the v3.0.9 repair: snapshot
before, verified after, deletes only duplicate entries in
descending position order, 0 rebuilds on success, no
mapping recorded), then re-probes the clean target ONCE
for a fresh mapping. The re-probe is safe against the
shared-snapshot rule: the refused probe changed nothing
and wrote no snapshot, and the re-probe is on the same
target, never a different target while a restore is
pending. The main playlist gets the re-probe too now,
instead of relying on a mapping that survived the refused
probe for the later mapping check. Any other probe
failure, a failed dedupe, or a re-probe that still
refuses or fails stops the whole daily run before the
next target is probed and before any build, with exactly
one dedupe attempt per target and no second attempt. No
cross-target mapping, no throwaway probe, no other
fail-closed rule was weakened.

**Tests here:** full suite in this staging copy, 316 tests
passed, 0 failed (309 in the 2026-10-30 staging + 7 new in
tests/test_daily_dedupe_fallback.py: Rediscover and Flow
duplicate probes each dedupe, re-probe, and complete the
daily run; main now re-probes after its dedupe; a failed
dedupe stops before the Flow probe and before any build;
a failed re-probe and a still-duplicate re-probe each stop
with exactly one dedupe attempt; plus a structural test
that probe_target is the only probe path). Two existing
tests were updated for the intentional behavior change,
not weakened: the main-duplicate daily test in
tests/test_trial_dedupe.py now pins the re-probe call,
and the probe-before-check structural test in
tests/test_selfprobe.py now pins probe_target. Shell
syntax and py_compile pass; no Python core or bridge file
changed for this improvement.

**Known limits, plainly.** UNPROVEN ON A MAC: the fallback
for Rediscover and Flow, and the re-probe after any
fallback dedupe, are proven only with stubbed run.sh calls
here. They are not proven until a real daily run on his
Mac hits a doubled Rediscover or Flow playlist and
completes shuffle, flow, and rediscover with that
morning's stamps. If a re-probe ever measures a different
mapping than the pre-doubling one (it should not: in-place
dedupe does not change a playlist's sort), verify-after
still fails closed on the build, never a corrupted order.

## 2026-10-30 — EXPERIMENTAL: Flow relative arc, on top of stable v3.0.9 (not a stable release)

Experimental only, prerelease if published, never auto-installed,
never merged into main as stable. This is the 2026-10-29 held
build, finally ported: it was prepared 2026-10-29 evening in a
separate staging copy and never published (tag conflict that
night), and it is NOT in stable v3.0.9. The base for this build
is the published v3.0.9 stable tree; the only code changed
against that base is seter_shuffle/flow.py, plus one new test
file. No bridge script, run.sh, daily.sh, installer, or other
stable file was touched for it.

**Why.** Spencer's 2026-10-29 audit showed a real library with
BPM missing on 100% of tracks and Flow fallback energies
spanning only 47..68. The fixed 45..90..40 arc therefore aims
at a peak (90) the pool cannot reach and a tail (40) below
its floor: the walk climbs toward 90 and stops at the closest
available song each step, instead of shaping a wave inside
the range the pool actually has.

**What changed.** `flow_order` takes optional `arc_lo` /
`arc_hi`; when both are given and the range is at least 10,
each fixed arc target is rescaled as
lo + (fixed - 40) / 50 * (hi - lo), so the fixed start (45)
lands near the pool floor, the fixed peak (90) lands on the
pool max, and the fixed end (40) lands on the pool floor.
`prepare_flow` passes the pool's own min/max only when every
pool track is BPM-missing and the range is at least 10. A
pool with any BPM track keeps the fixed arc exactly, so BPM
scoring stays byte-for-byte the AppleScript behaviour, and
a narrow fallback range (<10) keeps the fixed arc rather
than amplifying noise. Existing `flow_order` callers without
the new arguments behave exactly as before.

**Tests here:** full suite in this staging copy, 309 tests
passed, 0 failed (303 in the v3.0.9 base + 6 new in
tests/test_flow_relative_arc.py: arc scaling math, fixed-arc
behaviour without bounds or with a narrow range, rescaled
vs fixed walk on the same pool, a fallback pool rising and
falling inside its own range with its peak near the pool
top, a BPM pool keeping the fixed arc, and a narrow
fallback pool keeping the fixed arc). Shell syntax and
py_compile also pass; no shell or bridge file changed.

**Known limits, plainly.** UNPROVEN ON A MAC: the relative
arc is proven only on synthetic pools here. It is not proven
against Spencer's real library until he runs flowPreview on
a Mac and the first 25 show a rise and fall inside the
pool's own energy range. A library with only calm songs
will still sound calm overall; the wave is relative, not
louder. Flow preview changes nothing, so that Mac step is
safe to try without touching any playlist.

## 2026-10-29 — v3.0.6: same-song dedupe by default, plus setup fixes

Dedupe now removes a song stored as a different library
track, not just an exact-ID repeat: same artist + title
after case/accent/space normalisation, and within 3 seconds
of length when both lengths are known. The bridge dump now
carries duration in integer milliseconds, so the length
check has data. Titles are never trimmed, so "Song (Live)"
or "Song - Remastered" are different songs, and a track
with no artist or no title is matched by ID only. The
first copy in the playlist stays, and only playlist
entries are removed; nothing leaves the library. To go
back to exact-ID matching only:
`SETER_DEDUPE_MATCH=id ./run.sh dedupe "Playlist"` (for
the daily run, add it to the launchd plist's
EnvironmentVariables). The Rediscover picker also gives
one slot to a song that exists twice in the library.
Tradeoff, stated plainly: same artist + title within 3
seconds merges, first copy stays, and a dump with unknown
durations merges on names alone.

Also in v3.0.6: setup fixes (warn() prints its message;
re-running setup from the installed copy no longer hits a
same-file copy error; uninstall refuses a directory that
is not a SeTeR install); the installer final note now
states the daily self-probe behaviour instead of the stale
manual sortprobe instruction; daily.sh drops an unused
history variable.

Version marker bumped to `3.0.6`; no v2.6 file was changed.
UNPROVEN ON A MAC: the v3.0.6 one-click run, same-song
dedupe on a real playlist, trial-dedupe completing on the
real doubled playlist, the mapping recorded by a
successful trial, and a subsequent shuffle after
trial-dedupe.

## 2026-10-29 — v3.0.5: restores try both mappings before declaring CRITICAL (NOT yet a published release)

On 2026-10-29 18:59-19:05 PT Spencer ran trial-dedupe
(v3.0.4) on the real main playlist from the menu: 1612
entries, 806 unique songs, first-occurrence order
computed and logged, then the forward trial apply
verified-failed. That part was correct: the playlist's
true mapping is reversed, so a forward build cannot land
the deduped order. The trap was the restore: apply-order
rebuilt the pre-dedupe snapshot with the SAME forward
mapping, so it verified-failed too and declared CRITICAL,
and the run.sh undo restore failed the same way. The
pre-undo snapshot file proved the playlist held all 1612
entries at undo start, in the exact reverse of the
snapshot, and a read-only diagnostic at 19:08 PT proved
the current list-read order is exactly the pre-dedupe
snapshot order (1612, first EC60833070C7D0B1, last
6471F2089E4E7F7D). No songs were lost, and the playlist
is back at doubled order and needs no restore. Do NOT
re-run trial-dedupe on v3.0.4: it would repeat the same
forward-then-restore trap.

**What changed.** Every restore now tries BOTH mappings
before declaring CRITICAL: bridge/apply-order.applescript
(its internal restore after a failed build, a
delete-empty failure, and a library shrink), bridge/
undo.applescript (its pre-undo restore), and
bridge/restore-original.applescript (its snapshot
put-back, the same trap in the run.sh restore path).
Each attempt is verified against the snapshot it is
returning to; the first verified attempt wins, and only
if neither verifies does the script declare CRITICAL
with the snapshot named. This is NOT a build flip and
must not be misread as one: a failed build still exits
non-zero and records nothing, and the opposite mapping
is never used to land a desired order. A restore retries
only to return to a known snapshot that already existed.
In run.sh, a trial-dedupe attempt whose restore fails
now means neither mapping restored, so the trial stops
critical with the snapshot named and does not try the
other trial mapping on top of a possibly partial state;
if the restore succeeds under either mapping, the trial
proceeds to the next mapping as before.

Version marker bumped to `3.0.5`; no v2.6 file was changed.
UNPROVEN ON A MAC: the v3.0.5 one-click run, trial-dedupe
completing on the real doubled playlist, the mapping
recorded by a successful trial, and a subsequent shuffle
after trial-dedupe.

## 2026-10-29 — v3.0.4: trial-dedupe breaks the doubled-playlist deadlock (NOT yet a published release)

On 2026-10-29 18:44 PT Spencer ran the v3.0.3 menu on the
real main playlist and the auto self-probe refused on
duplicate entries (1612 entries, 806 unique), target
untouched, no dump or apply. Dedupe needs a mapping, and
the probe cannot measure one on a doubled playlist. That
deadlock is what this release breaks, without weakening
the probe.

**What changed.** `./run.sh dedupe` (menu choice 3 and
direct) no longer probes first. A clean playlist applies
nothing and needs no mapping. A fresh mapping, when one
exists, is used directly with no trial. Otherwise dedupe
trial-applies its known desired order (first occurrence
of each song in list-read order, with one "Removed
duplicate" line per removed entry as before): forward
first, verify the list read against the deduped order,
and on failure restore from the per-run snapshot and try
reversed. The first mapping that verifies wins and is
recorded as a trial-dedupe mapping, so the next build
reuses it directly. If neither verifies, the playlist is
restored to its pre-dedupe order, no mapping is recorded,
and dedupe exits non-zero. If an attempt's restore itself
fails critically (playlist possibly partial), the trial
stops immediately and does not try the other mapping on
top of a partial state; the per-run snapshot is named in
the log. The daily run attempts trial-dedupe only when
the daily playlist's probe refused on duplicate entries
specifically (the probe output wording is checked, not
just the exit code); any other probe failure still stops
the daily run immediately, and a failed trial-dedupe stops
it before shuffle/rediscover.

**Snapshot/undo guarantee.** Every trial attempt writes
its own per-run snapshot before any change (the filename
now also carries $RANDOM, so two attempts in the same
second cannot share a snapshot file), and the main backup
is installed only after a verified successful dedupe, with
the previous main backup preserved as .prev. Undo after a
successful trial-dedupe therefore returns to the doubled
pre-dedupe order.

**Probe refusal, unchanged.** sortprobe/selfprobe on a
doubled playlist still refuse and change nothing. The
mapping oracle in trial-dedupe is verify-after on the
actual desired deduped order, not a rotation
classification, and this path must never be borrowed back
into the probe.

Version marker bumped to `3.0.4`; no v2.6 file was changed.
UNPROVEN ON A MAC: the v3.0.4 one-click run, trial-dedupe
on the real doubled playlist, the mapping recorded by a
successful trial, and a subsequent shuffle after
trial-dedupe.

## 2026-10-29 — v3.0.3: automatic self-probing for menu and direct builds (NOT yet a published release)

v3.0.2 only auto-probed the daily run. Spencer then ran the
menu on 3.0.2 and still got the gate failure, correctly,
because the menu code explicitly said it "never probes" and
called mapping_ready_for || continue. That is the gap this
release closes: probing is now automatic for menu and direct
builds too, not just the daily run.

**What changed.** `run.sh` gained ensure_mapping_for, called
before any dump or apply by menu choices and by direct
shuffle, rediscover, dedupe, flow, undo, and restore. A
fresh (<48h), correctly-targeted, forward/reversed mapping
is reused as-is, with NO re-probe, so a normal run costs no
extra rebuild. A missing, stale, or otherwise unusable
mapping triggers `./run.sh selfprobe` on the target itself,
then a re-check; if it is still not ready after the probe,
the run aborts with the probe error named, before any dump
or apply, and the menu loops back. Gate-failure messages no
longer tell the user to run a manual sortprobe first when
the automatic self-probe just failed; they name the
self-probe that was attempted. Manual sortprobe and
selfprobe commands keep working exactly as before.

**Safety, unchanged.** The probe snapshots first, rotates,
restores under the measured mapping, and verifies the
restore; "other" aborts and deletes the mapping; the
duplicate-entry refusal is unchanged, so a doubled playlist
still fails closed at the probe, documented plainly;
verify-after still fails closed; no other target's mapping
is ever borrowed; no fresh throwaway probe is ever used.
The v3.0.2 restore-failed exception still applies inside
the probe itself (mapping recorded so restore can run,
probe exits non-zero, no build follows).

Version marker bumped to `3.0.3`; no v2.6 file was changed.
UNPROVEN ON A MAC: the v3.0.3 one-click run, a menu
auto-probe on a real playlist, a direct-build auto-probe,
and the doubled-playlist dedupe deadlock path.

## 2026-10-29 — v3.0.2: automatic self-probing (NOT yet a published release)

Spencer's correction, which supersedes the throwaway-only
rule for sortprobe: Apple Music remembers each playlist's
own sort, so probe the actual target playlist itself, not a
different throwaway. He is right, and the earlier ban was
over-cautious for sortprobe specifically (it still holds for
test shuffles: never shuffle a real playlist as a test). A
mapping measured on the target under its own sort is, by
construction, the mapping for that target and sort, so no
throwaway sort needs matching and no mapping transfer is
possible.

**What changed.** `./run.sh selfprobe <playlist>` (and
`sortprobe` with throwaway == target, which is the same
self-probe) snapshots the target, builds a rotation, restores
the snapshot under the measured mapping, and verifies the
restore before returning OK; it records THROWAWAY as the
target name and SORT as "self-probe: target's own sort".
`daily.sh` now auto self-probes the daily playlist AND
"SeTeR Rediscover" before the mapping check, so the 48-hour
manual-probe chore is gone; the mapping gate is NOT dropped
(a failed self-probe fails the whole daily run closed before
any build, before probing the other target, because the two
probes share one snapshot file; an "other" mapping still
aborts). One deliberate exception to "a failed probe deletes
the mapping": a probe that measured forward/reversed but
could not verify its own restore RECORDS that mapping, so
`./run.sh restore <target> <snapshot>` can run, while the
probe still exits non-zero and no build follows until the
target is restored and a clean probe passes. Every other
probe failure still deletes the mapping.

**Deadlock, stated plainly.** The duplicate-entry refusal is
unchanged: a self-probe on a playlist with duplicate entries
refuses and changes nothing. A currently doubled playlist
(the main playlist was 1612 entries / 806 unique on
2026-10-29) therefore cannot be auto-probed until it is
deduped by hand, or under a mapping obtained another way.
The refusal is NOT weakened to work around this. Version
marker bumped to `3.0.2`; no v2.6 file was changed. UNPROVEN
ON A MAC: the v3.0.2 one-click run, a self-probe on a real
playlist, the daily auto-probe on a Mac, and the
doubled-playlist dedupe deadlock path.

## 2026-10-29 — v3.0.1: one-click installer fix (NOT yet a published release)

Proven on Spencer's Mac at ~17:32 PT, running the v3.0 one-click
installer with no extra arguments: after "ok python3 check
passed" and "Step 1 of 3: installing/updating…", it died with
"install-or-update.sh: line 147: SETUP_ARGS[@]: unbound
variable". Same bash 3.2 empty-array class as the .7 menu bug:
macOS ships bash 3.2, where expanding an empty array under
set -u is an error, unlike bash 5 on Linux, so the bug was
invisible here. The installer stopped at Step 1, before any
migration, so v2.6 and the existing install were untouched.

**Fix.** `install-or-update.sh` contains no array at all now:
setup arguments are rebuilt with `set --` / `"$@"`, which is
safe when empty even on bash 3.2, and `--force` is always
passed through (the user already confirmed once in the
one-click script), so an update from a `3.0-proposed` or `3.0`
install is allowed. A tree-wide audit found only one other
`[@]` expansion, `apply_args` in `run.sh`, which is assigned
all 7 elements in both branches before use and is provably
non-empty, so it was left alone. The installer also chmods +x
its own helpers at the start of every run, because the v3.0 zip
shipped them mode 660 and double-clicking gave "permission
denied". Installer marker bumped to `3.0.1`; no v2.6 file was
changed. UNPROVEN ON A MAC: the v3.0.1 one-click run itself,
including the no-argument path and the stripped-modes path.

## 2026-10-29 — v3.0 stable-prep: one-click install-or-update (NOT a published release)

Spencer approved publishing v3.0 stable and asked for almost a
one-button click to install or update everything. This entry is
the code preparation for that publish, not the publish itself:
no v3.0 tag or release is created by this tree, and the parent
publishes after verifying the main-branch push.

**What was added.** `install-or-update.sh` (also shipped at the
repository root, plus a double-clickable
`SeTeR-Shuffle-Install.command` wrapper in both places): one
confirmation prompt, then, in order, a real-python3 check,
install or update of `~/Documents/SeTeRShufflePython` to v3.0
(differing files get a timestamped `.bak` first; setup is run
with `--force` so an update from a `3.0-proposed` experimental
install is allowed), the 8:00 AM `com.seter.python.daily`
plist written and loaded, `migrate-to-python.sh --dry-run`
then `--confirm` only if the v2.6 daily job is still enabled,
and a final verification (install dir present, Python plist
present, v2.6 plist gone). Any failure stops before migration
and prints the rollback command. Update mode re-runs migration
only if v2.6 is still enabled. The installer marker is now
`3.0` (was `3.0-proposed`); `setup-python.sh` also copies
`install-or-update.sh` into the install dir.

**What it deliberately does not do.** It does not auto-probe:
the 8am daily run still refuses without a fresh (<48h)
per-target mapping for the main playlist and Rediscover, so
the tool prints the exact sortprobe reminder at the end, and
the user must probe each target on a clean throwaway (never
the main playlist itself) before the first scheduled run. It
never deletes or edits the v2.6 script, backups, apps, or
Rediscover history.

**Still unproven on a Mac.** The one-click run itself,
migration via one-click, the first scheduled daily run, and
the still-open items from earlier entries (throwaway
checklist, flow undo, the library-drop investigation).

## 2026-10-29 — Menu bug fix (bash 3.2 empty-array crash, pre-dump mapping gate)

Spencer's Mac paste, 17:01 PT, from the .6 folder: `./run.sh
menu`, choice 1 Shuffle, playlist "My New Sandwich Recipe",
size blank (all). Dump playlist succeeded (1612 songs), then
run.sh died with an unbound-variable error at the shuffle
compute step, before any compute or apply. No playlist change
happened; the run aborted cleanly but uselessly, after a
wasted dump.

**Root cause, proven not guessed.** macOS ships bash 3.2,
where expanding an empty array under `set -u` is an
unbound-variable error, unlike bash 5 on Linux where it
expands to nothing. The shuffle path built an empty size
array for a blank size and then expanded it, and the menu
path had the same shape (a blank playlist plus a blank size
also meant an empty menu argument array). The bug was
invisible here because this machine runs bash 5.

**What changed.** Both arrays are gone. The shuffle compute
block now spells out its full argument list branch by branch
(blank/all passes no size flag; a set size passes exactly
one), and the menu shuffle dispatch does the same for its
four playlist/size combinations. The only array expansion
left in run.sh is apply_args, which is always assigned
exactly seven elements before use. Daily, setup, and
migration scripts were audited for the same pattern and
have no array expansions. An existing drop-in test
assertion that named the old array variable was updated to
the new branch spelling; nothing was weakened.

**Related menu gap, fixed in the same build.** The same
paste showed the menu printing "mapping status: none
recorded" and then dumping anyway, because the mapping gate
only fired at apply time. The menu now pre-checks with
mapping_ready_for before invoking any build: a missing,
stale (>48h), non-forward/reversed, or sort-label-less
mapping refuses with the exact sortprobe command and the
menu loops back, before any dump. Flow preview and audit
need no mapping and are unchanged. The non-interactive
dedupe refusal in the same paste (1612 entries / 806
unique, then GATE FAILED on the missing mapping, no change
applied) was correct and is unchanged; non-interactive
paths still dump first and refuse at apply time.

**Still unproven on a Mac, plainly.** This build has never
run on a Mac: the bash 3.2 fix is reasoned from the macOS
bash version and the exact pasted error, not observed on
bash 3.2 here, and the menu pre-check needs a Mac run
(menu shuffle with a blank size, and menu shuffle with no
mapping must refuse before any dump).

## 2026-10-29 — Flow energy fix (arc-first walk, finer vibe score)

Spencer authorized fixing Flow flatness by any offline means, on
branch experimental only: no merge to main, no stable release, no
tag created for this work, nothing ran on his Mac, no API key, no
network code, no invented tempo.

**Root cause, proven from his runs, not guessed.** Two causes
stacked. (1) The fallback score gave nearly every low-play gospel
track the same inputs: same genre group (-2), same coarse play
tier, unrated, not favorited, BPM missing, so they all scored
47-50. (2) The walk's genre cost (0 same / 8 related / 20
otherwise) outweighed the whole energy distance, so the walk
stayed inside the gospel cluster at one energy for the first
half and then jumped to a different cluster at the peak: a
16-long run of exactly 50 on a gospel-heavy synthetic profile
mirroring his library, then a cliff to 72-77. A flat block plus
a jump is not a wave.

**What changed, in plain words.** The score is now explicitly a
vibe/arc score, never a tempo, when BPM is missing. The
BPM-present path is untouched (same bands, same legacy nudges,
same plays step, same rating/favorited terms, and no new term
touches it, so BPM scores are byte-for-byte unchanged). The
fallback now uses only fields already in the library dump:
finer play tiers (0/1/2/3/4/6/8/10/12 instead of 0/2/4/6/9);
genre raw-string subgroups inside group 8 (choir/choral -4,
worship/praise -2, contemporary +3, on top of the -2 group
nudge; "Choir"/"Choral" are now also mapped to group 8, where
before they fell through to "anything else"); finer skip bands
(>90% skips -8, >50% -5, 25-50% -2, never-skipped well-played
+2); a release-year era band (2020+ +2, 2010s +1, 2000s 0,
1990s -1, older -2); and, when the caller supplies a clock
(prepare_flow uses the real clock, tests use a fixed clock),
played-date recency (last 30 days +3, 31-180 days +1, over
730 days -2) and date-added newness (last 90 days +2). No new
dump field was added: duration is not in the dump and was not
invented. The walk is now arc-first: genre cost 0/3/8, year
cost 0/2/4, plus +4 for repeating the exact previous energy,
so the arc target drives the walk and genre continuity only
breaks near-ties. Artist spacing still wins over vibe.

**Synthetic gospel-heavy before/after (same 260-track profile,
200 low-play gospel/Christian + 60 higher-play hip-hop/pop,
all BPM missing, flow_size 50, seed 42).** Before: first 25
energies 45-50 for the first 19 positions, 6 distinct values,
a 16-long run of exactly 50, then a cliff to 72-77. After:
first 25 energies rise 45, 46, 48, 49, 51, 52, 53 ... 78, 16
distinct values, longest run of any one energy 1, peak band
(positions 20-33) mean 76.8 vs first-10 mean 50.1, tail
falling to 42. The step from the gospel cluster to the
higher-energy cluster is still visible (gospel tracks top
out around the mid-50s, so the arc must leave the cluster to
reach the peak); it is now a climb through the 60s and 70s,
not a single jump.

**Pinned fallback values changed by design.** The year band
moves four old pinned values: blank song 50 -> 52, gospel-never
48 -> 50, ambient-never 38 -> 40, mostly-skipped rock 55 -> 57.
BPM pinned values are unchanged. Four old tests were updated
to the new arithmetic; nothing else in the suite was weakened.

**Still unproven on a Mac:** this fix is proven only on a
synthetic gospel-heavy library here. It is NOT proven against
Spencer's real library until he runs flowPreview on a Mac and
the first 25 show a rising arc instead of a flat 47-50 block.
That Mac step is now Step 10d in STABLE-PROMOTION-TESTS.md.
Flow energy tuning is no longer an open gap in the drop-in
list, but it stays open until that Mac run.

## 2026-10-29 — Drop-in replacement package (48h mappings, menu, stamp, notifications, size, dedupe names)

Spencer ordered the stable-prep gaps closed, on branch experimental
only: no merge to main, no stable release, no tag created for this
work, nothing ran on his Mac. Each gap from the stable-prep audit
is closed below, except Flow energy tuning, which is left open
deliberately (see below).

**1. Mapping validity 24h -> 48h, everywhere.** `run.sh`
`mapping_for_build`, `daily.sh` `check_mapping`, sortprobe's
recorded validity, and every doc error message now use 172800
seconds. Rationale, documented in `daily.sh`: an evening
sortprobe now covers the next TWO mornings' 8am daily runs, and
verify-after still fails closed if the sort actually changed in
the window, so a stale mapping costs a refused run, never a
corrupted playlist. Nothing else weakened: per-target files,
TARGET field, sort label, forward/reversed only, no auto-probe,
no cross-target fallback.

**2. Interactive menu.** `./run.sh menu` is a Terminal menu
matching v2.6's interactive options: shuffle a playlist,
rediscover, dedupe, undo, flow, flowPreview, audit. It prompts
for the playlist name (and size for shuffle), prints the
recorded mapping status for the chosen target before building,
and re-invokes run.sh as a fresh process for every choice, so
every gate applies unchanged. It never probes and never
overrides a refusal. No .app bundle is required or built; the
menu is Terminal-based, and that is stated, not hidden.

**3. Last-reshuffled stamp.** After a verified successful
shuffle or flow apply, `apply-order.applescript` sets the
target playlist's description to "Last reshuffled: <local
date/time>". The stamp runs only after verification and the
library-shrink check pass, only when run.sh passes the stamp
flag (shuffle/flow only), and never for undo, restore, dedupe,
or rediscover. It is best-effort: if Music's scripting does
not expose a settable playlist description, the stamp step
logs skipped and the already-verified apply still succeeds.
Whether Music exposes a settable description is unproven on a
Mac (like every bridge change here).

**4. Notifications.** `run.sh` and `daily.sh` send a macOS
`display notification` on success and on failure (playlist
name, or the gate reason), in addition to logs. Notifications
are best-effort: a missing osascript or denied Notification
Center permission logs "notification unavailable" and never
fails the run.

**5. Library size wiring.** `./run.sh shuffle [playlist]
[size]` and `SETER_SHUFFLE_SIZE` now pass `--size` to the CLI
(100/250/500/1000/all; blank/all = whole library, the daily
default). Size applies ONLY to a whole-library shuffle into
the generated "SeTeR Shuffle" playlist: a sized in-place
shuffle would drop songs, so run.sh refuses it before any
dump, and a size-capped order validates under a new
"shuffle-size" mode (presence/multiplicity only) instead of
the exact-multiset "shuffle" mode it would rightly fail.

**6. Dedupe name logging.** The CLI `dedupe` command now
prints one "Removed duplicate: <artist> - <name>" line per
removed entry (names from the dump itself), so the run log
identifies every removed entry. Dedupe still applies nothing
when clean and still preserves first-occurrence order.

**7. Flow energy: NOT changed, deliberately.** A gospel-heavy
synthetic library (BPM missing, varied plays/ratings) already
spreads 47-67 across 9 distinct values in the current model;
Spencer's real first-25 flatness (47-50) comes from most of
those tracks sharing the same signals (same genre group, low
plays, unrated, not favorited). No discriminator already in
the dump (year, date added, album) is a tempo or a vibe
signal, so widening the spread on one of those would be
inventing a tempo, not measuring one. The tuning weakness
stays documented as-is; do not claim a fix here.

**Still unproven on a Mac:** the stamp (including whether
`description` is settable on a user playlist), menu runs,
notifications, size-capped shuffle applies, dedupe name lines
in a real run log, and the 48h daily precondition (an evening
probe covering two mornings). The remaining throwaway
checklist items from the stable-prep package are unchanged.

## 2026-10-29 — Stable-preparation package (installer, daily run, migration, functionality audit)

**What this build adds, on branch experimental only:** a macOS
installer (`setup-python.sh`), a daily runner (`daily.sh`), a
migration/rollback script (`migrate-to-python.sh`), a daily
library-manifest writer (`seter_shuffle/manifest.py` plus the
`library-manifest` CLI command), and a full v2.6 functionality
audit (below). No merge to main, no stable release, no tag was
created for this work, and nothing ran on Spencer's Mac.

**Installer usage (from the unzipped build folder, macOS only):**

```bash
bash setup-python.sh                     # install + 8:00 AM daily run
bash setup-python.sh --no-daily          # install only, no schedule
bash setup-python.sh --hour 9            # install + daily run at 9:00 AM
bash setup-python.sh --uninstall         # remove Python schedule + install dir
```

The installer copies local files only (nothing is downloaded),
installs to a NEW directory (`~/Documents/SeTeRShufflePython`),
writes a NEW launchd plist (`com.seter.python.daily`), records
the version marker `3.0-proposed`, is idempotent for the same
version, and REFUSES a different installed version unless
`--force` is given. It never touches the v2.6 install, its
backups, its history, or its `com.seter.daily` job.

**Daily run (proposed: 8:00 AM, matching v2.6):** the time lives
in exactly one place, `DAILY_HOUR`/`DAILY_MINUTE` at the top of
`setup-python.sh`; the plist is generated from those variables.
`daily.sh` saves a once-a-day library manifest (kept 14 days),
dedupes the daily playlist (no-op when clean), shuffles it in
place, then refreshes "SeTeR Rediscover". It NEVER auto-probes
and NEVER borrows another target's mapping: it refuses before
touching Music unless BOTH the daily playlist and "SeTeR
Rediscover" have fresh (<24h) per-target mappings. That is a
known stable gap (see below): a scheduled daily run fails closed
on any day without a manual sortprobe in the previous 24 hours.

**Migration and rollback (explicit only):**

```bash
bash migrate-to-python.sh --dry-run   # default: print the plan, change nothing
bash migrate-to-python.sh --confirm   # disable v2.6 daily job, enable Python job
bash migrate-to-python.sh --rollback  # restore the v2.6 daily job
```

`--confirm` unloads `com.seter.daily` and renames its plist to
`com.seter.daily.plist.disabled-<timestamp>`; it never deletes,
moves, or edits the v2.6 script, backups, apps, or history.
Rediscover history (`~/Documents/SeTeRShuffle/rediscover-history.tsv`)
is read as-is by the Python run, so it carries over with no copy.
Rollback restores the newest disabled v2.6 plist and leaves the
Python install in place.

**Version naming:** the proposed stable name is v3.0 (major
bump: the implementation language changed from AppleScript to
Python, and the mapping model changed to per-target sort-matched
mappings). The installer marks installs `3.0-proposed` to make
clear this is not yet a stable release. No v3.0 tag or release
exists, and none is created until Spencer approves the exact
change list.

**Full functionality audit — v2.6 daily behavior vs Python:**

| v2.6 behavior | Python equivalent | Status |
|---|---|---|
| True-random Fisher-Yates shuffle, artist spacing | `shuffle` core, spacing 2, featuring = same artist | Parity (unit-tested) |
| Rediscover scored picks, preview, 14-day cooldown, max 3/artist, stale 60d, disliked/unchecked/skip-heavy exclusions | `rediscover` / `rediscover-preview`, same settings, history only after successful apply | Parity (unit-tested) |
| Remove duplicates (daily, and menu) | `dedupe`, first-occurrence order, no-op when clean | Parity, except: v2.6 logs each duplicate removed by name; Python logs counts only |
| Undo last shuffle/dedupe | `undo` / `restore` from per-run main backup + `.prev` chain | Parity, stronger backups; extra gate: undo requires a fresh per-target mapping |
| Backup snapshots before any change, restore on failure | Per-run snapshots, installed as main backup only after verified apply | Stronger than v2.6 (v2.6 overwrote one backup file per run) |
| Daily library manifest, kept 14 days | `library-manifest` TSV (persistent_id, artist, album, title), written by `daily.sh`, pruned at 14 days | Parity, new in this build |
| Daily run at 8:00 AM: dedupe + shuffle + Rediscover, no dialogs | `daily.sh` + `com.seter.python.daily` plist at 8:00 AM | Built, UNPROVEN on a Mac; plus the mapping-freshness gap below |
| Flow and flowPreview | `flow` / `flowPreview`, 50 songs, energy arc | New functionality (Flow was experimental, not v2.6 stable); proven once on a Mac for SeTeR Flow (2026-10-29, .5); energy still flat (47-50) for gospel-heavy libraries, a tuning weakness, not a parity gap |
| Interactive menu app and one-click sandwich app | None | GAP, plainly: Python runs from Terminal only; no .app bundles, no menu, no dialogs |
| Playlist description stamp ("Last reshuffled:") | None | GAP: Python does not stamp playlist descriptions |
| macOS notifications/dialogs on success/failure | Logs only (`run.log`, `daily.log`) | GAP by design: logs replace dialogs; no notification is sent |
| Library shuffle with size choice (100/250/500/1000/all into "SeTeR Shuffle") | CLI `--size` exists, but `run.sh shuffle` (no playlist) always uses the whole library | PARTIAL GAP: size choice is CLI-only, not wired into run.sh |
| Daily run with no manual step | None | GAP, the important one: v2.6 daily needed no probe; the Python daily run refuses without fresh (<24h) per-target mappings for both targets, and `daily.sh` never auto-probes. Until that rule changes, a scheduled daily run is not a drop-in replacement for v2.6's daily run |

NOTE: this table is the stable-prep snapshot. The drop-in
entry above it supersedes it: mappings are now 48h, the menu,
stamp, notifications, size wiring, and dedupe name logging are
all built, and only Flow energy tuning (and the no-.app-bundle
fact) remain open.

**Tests here:** full suite re-run after the final code state
(175 tests passed, 0 failed); shell syntax checked
for `setup-python.sh`, `daily.sh`, `migrate-to-python.sh`,
`run.sh`, and `check-python.sh`. New tests
(`tests/test_stable_prep.py`) cover installer idempotency,
version refusal/force, plist generation and hour override,
migration dry-run/confirm/rollback file effects, daily mapping
pre-checks (missing and stale), daily dry-run, and the manifest
writer (columns, rows, CLI).

**Still unproven on a Mac, plainly:** the installer run, the
launchd daily run, migration and rollback, and the remaining
throwaway checklist items (throwaway shuffle+undo, dedupe on a
doubled throwaway, negatives, flow undo). The installer,
daily.sh, and migration script have never executed on a Mac;
their tests here prove shell logic with override directories,
not macOS launchd, osascript, or Music behavior.

## 2026-10-29 — Per-target mapping guard and undo -1728 fallback (.5, focused fix for the two 15:38 PT Flow failures)

**Why, plainly:** after .4 was published, Spencer ran
`./run.sh flow "SeTeR Flow"` twice from the .4 folder, and both
runs failed in two separate places. First, flow compute and
validation passed, then apply failed verification ("final song
order does not match the desired order under mapping
reversed"), apply restored from the per-run snapshot, and then
run.sh's restore via undo failed with the same AppleScript
-1728 bulk-read error ("Can't get persistent ID of every
track of user playlist id 78940 whose media kind = song").
State files on his Mac prove: both SeTeR Flow per-run
snapshots are 0 bytes (the playlist was empty at apply
start), no main SeTeR Flow backup was ever installed, and the
recorded mapping was "reversed", measured on throwaway "My New
Sandwich Recipe" at 13:13 PT.

Failure 1, mapping transfer: the .4 runs used the reversed
mapping measured on the main playlist (sorted Playlist Order
descending) for a NEW target playlist, SeTeR Flow, whose sort
is the default/manual sort. A reversed build on a
forward-sorted playlist lands backwards, so verify correctly
refused. The .4 create-then-read fix worked for the snapshot
(the empty fallback let the snapshot step succeed); this
failure is the mapping being applied to a target with a
different sort. It is not a -1728 failure and not a snapshot
failure.

Failure 2, undo -1728: the .4 empty fallback went into
apply-order and the retired probe script, but NOT into
undo.applescript (and restore-original was the same). Undo's
first step is a bulk playlistIDs read on the target, which
fails with -1728 on the empty SeTeR Flow playlist, so undo
died before changing anything, and run.sh reported it as
"playlist may be partial" when nothing had changed.

**What changed:**

- `run.sh`: mappings are now PER-TARGET. `mapping_file_for`
  builds a mapping filename from the target name plus a hash,
  the same scheme as backups. `mapping_for_build` takes a
  target argument and reads ONLY that target's file; it
  validates the file's TARGET field matches, requires a
  non-empty SORT field, and requires a fresh (<24h)
  timestamp. The pre-.5 shared `sort-mapping.txt` is IGNORED:
  if only it exists, the build refuses with a message saying
  so. `mapping_info_for` logs the mapping, throwaway, sort
  label, and target (via log(), never captured) so the
  provenance is visible in GATE lines before any build.
  `sortprobe` now requires three arguments:
  `./run.sh sortprobe <throwaway> <target> <sort-label>`,
  and records MAPPING, THROWAWAY, TARGET, SORT, and TIMESTAMP
  in the per-target file; a failed probe deletes ONLY that
  target's file. Undo, restore, and apply_order call sites
  pass the target and print the provenance. The post-apply
  restore branch greps the log from the restore STEP line for
  the PLAYLIST_UNTOUCHED marker and logs "untouched, NOT
  partial" in that case, keeping the CRITICAL "may be
  partial" message for all other restore failures.
- `bridge/undo.applescript` and
  `bridge/restore-original.applescript`: `playlistIDs` now
  has the .4-style empty fallback (bulk-read error plus an
  unfiltered track count of 0 returns {}, anything else
  rethrows), `deletePlaylistSongs` falls back to the
  unfiltered count the same way, and the pre-change snapshot
  read/write is wrapped so a failure there rethrows with a
  PLAYLIST_UNTOUCHED marker ("playlist untouched").
  `bridge/sort-probe.applescript` got the same fallback pair.
  `bridge/diagnose-playlist.applescript` (read-only) now
  guards its bulk song-ID read the same way: count 0 reports
  empty, anything else errors as unreadable rather than
  guessing. Audit of every `playlistIDs` handler: apply-order,
  undo, restore-original, sort-probe, and the retired
  probe-order all now carry an empty fallback. The one
  deliberate exception is `bridge/dump-library.applescript`,
  which has no playlistIDs handler and whose bulk filtered
  reads on the library (940 songs, proven working) were left
  alone; a dump of an empty playlist could theoretically hit
  the same -1728, but it fails before any change and is not
  a build path that modifies anything.
- `tests/test_per_target_mapping.py` (new, 20 tests):
  behavioral bash-extraction tests for mapping_for_build
  (valid per-target capture exactly; missing file refuses;
  legacy shared file ignored with an "ignored" stderr
  message; TARGET-field mismatch refuses; missing SORT
  refuses; stale timestamp refuses; different targets get
  different mapping files; mapping_info_for prints
  target/throwaway/sort/mapping) and structural tests
  (sortprobe requires target + sort label and records
  TARGET/SORT lines; sortprobe failure deletes only the
  per-target file; build callers pass target and print
  provenance; mapping_for_build never reads the legacy
  file's MAPPING; restore path distinguishes untouched from
  partial; undo/restore/sort-probe playlistIDs + delete
  fallbacks present; undo/restore PLAYLIST_UNTOUCHED markers
  present; every playlistIDs handler across apply-order,
  undo, restore-original, sort-probe, and probe-order has an
  empty fallback). Two older test files were updated for the
  API change, not weakened: test_mapping_stderr.py now
  extracts mapping_file_for, writes fixtures to the
  per-target file, and passes a target; the sortprobe
  failure and restore assertions in
  test_delete_empty_and_dedupe.py now name the per-target
  file and the target-argument call.
- `BRIDGE-SAFETY.md`: new failure modes 35 (mapping
  transfer) and 36 (undo -1728), failure-mode table rows,
  and procedure updates: a mapping measured on one
  playlist's sort NEVER transfers to a playlist with a
  different sort, with Flow as the worked example (main
  descending reversed vs new SeTeR Flow default forward).
- `STABLE-PROMOTION-TESTS.md`: Flow now needs its OWN
  sortprobe on a throwaway matching SeTeR Flow's sort
  (new step 10c and record row); a build for any other
  target must refuse without its own per-target mapping.
- `README-PYTHON.md`: per-target mapping, new sortprobe
  usage, and the .5 test count.

**Still unproven on a Mac:** everything in .5, like every
bridge change before it. In particular the mapping-transfer
fix cannot be proven without a Mac run on a new-sort target:
a Flow build must refuse under the main playlist's reversed
mapping (or rather, must refuse for lack of a SeTeR Flow
mapping) and must succeed only after its own sortprobe on a
throwaway set to SeTeR Flow's sort. The undo -1728 fallback
likewise needs a Mac run against an empty playlist. Full
suite here: 161 tests passed (141 existing + 20 new).

## 2026-10-29 — Create-then-read fix for flow into a missing playlist (.4, small focused release on the road to stable)

**Why:** after .3 was published, Spencer ran `./run.sh flow
"SeTeR Flow"` and the apply failed with AppleScript error
-1728 at the first bulk ID read, before any snapshot existed.
Safety held (nothing changed, no snapshot written), but the
cause is now diagnosed, not guessed: Spencer confirmed the
target playlist did not exist yet in Music. So the failing
path is `resolvePlaylist(allowCreate=true)` creating the
playlist via `make new user playlist`, followed by a bulk
filtered read on the freshly created empty playlist. Whether
the make-new reference went stale under Music / iCloud sync
or the filtered bulk read itself fails on a brand-new empty
playlist cannot be distinguished from the Mac evidence, and
the fix covers both rather than depending on either one.

**What changed:**

- `bridge/apply-order.applescript`: after creating a
  playlist, the script re-resolves it by id with a fresh
  lookup (`first user playlist whose id is newID`) and
  builds only from that reference; a failed fresh lookup
  aborts before anything changes. `playlistIDs` falls back
  on a bulk-read error to an unfiltered track count: count
  0 proves the snapshot is empty and returns {}, anything
  else rethrows, because a snapshot for a non-empty
  playlist must never be guessed. `deletePlaylistSongs`
  applies the same fallback to its empty re-read, so a
  fresh empty playlist passes the delete-empty gate it
  already satisfies; a filtered error with tracks present
  still fails, since song vs non-song entries cannot be
  told apart in that case. The snapshot comment in `run`
  now states that a created playlist's snapshot is
  legitimately empty, and nothing is duplicated until the
  delete-empty verification passes.
- `bridge/probe-order.applescript` (retired from builds,
  standalone sanity check only): its `playlistIDs` carries
  the same empty fallback for consistency. Audit result:
  no build-path script besides apply-order creates a
  playlist; undo, restore-original, and sort-probe resolve
  existing playlists and refuse when missing.
- `tests/test_create_then_read.py` (new, 7 tests):
  structural tests on the AppleScript text: only
  apply-order (build path) and the retired probe-order
  create playlists; the create branch re-resolves by id
  after the make-new; the empty fallback and the
  delete-empty fallback are present; snapshot precedes any
  build in `run`; nothing duplicates before the
  delete-empty gate.
- `BRIDGE-SAFETY.md`: new failure mode 34 with the
  diagnosis, the fix, and the Mac test (flow into a
  missing playlist must create and apply exactly, then
  flow again on the existing playlist must refresh it);
  failure-mode table row 33 added; test count updated to
  141.
- `STABLE-PROMOTION-TESTS.md`: Step 10 gains the
  missing-playlist flow test (delete "SeTeR Flow", flow
  must create + APPLY OK with no -1728, flow again must
  refresh), plus record row 10b.
- `README-PYTHON.md`: test count updated to 141.

NOT PUBLISHED YET: this tree is unreviewed by the parent
and unproven on a Mac; the -1728 fix itself has never run
against Music, and the Mac test in mode 34 is still owed.
Nothing here has been pushed by this build (the parent
creates the release).

## 2026-10-29 — Visible mapping-gate errors, plus the stable-promotion test checklist (.3, small focused release on the road to stable)

**Why:** after .2 was published, Spencer ran a shuffle that stopped
after "compute shuffle order" with no visible error. Cause: in .2,
a missing or stale sort mapping makes `mapping_for_build` fail, but
that failure went through `logfile()` only, so it reached the run
log file and never reached the terminal. The .1 bug was the mirror
image (log() teeing to stdout polluted the captured mapping). .3
fixes the reporting without reintroducing .1: failures in
`mapping_for_build` go through a new `logerr()` helper (log file
AND stderr, never stdout, since stderr is never captured by
$(...)). The same audit found one more function with the same
shape: `probe_mode` (also called inside $(...)) hid its failure
the same way, so its failure branch uses `logerr()` too.
`check-python.sh` was audited and already routes its errors to
stderr; `backup_path_for` emits only a path and has no logging
to pollute anything. NOT PUBLISHED YET: this tree is unreviewed
by the parent and unproven on a Mac; nothing here has been
pushed by this build (the parent creates the release).

**What changed:**

- `run.sh`: new `logerr()` helper; all four `mapping_for_build`
  failure branches (no mapping file, non-forward/reversed mapping,
  bad timestamp, mapping older than 24h) and the `probe_mode`
  failure branch now use it. Success info in both functions stays
  logfile-only (it is not an error, and terminal noise there
  buys nothing). Comments in both functions now state the .3
  rule explicitly so the next edit does not regress it either way.
- `tests/test_mapping_stderr.py` (new, 6 tests): executes the
  real `mapping_for_build` extracted from `run.sh` under bash for
  all four failure cases (exit non-zero, GATE FAILED on stderr,
  stdout empty) and for a valid mapping (captures to exactly the
  mapping word, stderr empty), plus structural guards (no `log()`
  call inside `mapping_for_build` or `probe_mode`, failure
  branches use `logerr()`, `logerr()` routes to stderr and the
  log file).
- `STABLE-PROMOTION-TESTS.md` (new): the Mac checklist Spencer
  runs himself, in order, with exact commands and pass criteria:
  Stage 0 sortprobe on a descending throwaway; Stage 1 sort
  controls (descending, ascending, manual shuffle + undo exact
  both ways; title-sorted throwaway aborts untouched and the
  follow-up build refuses with a VISIBLE terminal error, the new
  .3 behavior tested explicitly); Stage 2 dedupe on a doubled
  throwaway, dedupe no-op on a clean throwaway, failed-apply
  backup intactness, the negative suite, flowPreview/flow/undo,
  rediscover-preview, restore from a backup file; Stage 3 real
  playlist only with explicit approval, starting with a
  backup-order restore check, not a shuffle. It also lists the
  stable-promotion gaps this release does NOT resolve: no
  installer, no launchd schedule, undecided version naming, and
  undesigned migration from the v2.6 AppleScript daily run, with
  stable v2.6 left intact as fallback.

**Still unproven on a Mac (unchanged from .2, plus .3 itself):**
every AppleScript change, the delete-lag mechanism itself, the
sort-matched mapping end to end on throwaways, the per-run backup
chain under a real failing apply, and now the .3 stderr routing
on a real terminal (proven here under bash, not in Terminal).
The one Mac success that does exist is the 2026-10-29 12:44 PT
real-playlist shuffle under .2 (sortprobe measured reversed,
806 songs applied in exact order, APPLY OK); it does not replace
the throwaway checklist above.

## 2026-10-29 — Delete-empty verification, dedupe, and a full runner sweep (sixth Python change, after a third real failure)

**Why:** on 2026-10-29 at 00:41 PT Spencer ran the OLD .5 code
again (a second download folder, not the sort-aware .1 build) on
the real playlist, and the dump counted 1612 songs: the playlist
had doubled between the 00:21 diagnostic (806 songs) and the
00:41 run to exactly two copies of each song, backup =
reverse(original) twice, pre-undo snapshot = original twice. The
.5 apply and undo then failed verification in the same loop. The
`.prev` backup (13701 bytes) still equals the original 806-song
order, and Spencer says he has his own backup playlist, so
recovery is not urgent — but the script must be fixed, and this
build also sweeps every other open issue in BRIDGE-SAFETY.md and
INVESTIGATION-2026-10-28.md instead of only the two named items.
Published as exp-2026-10-29.2 (prerelease, asset verified live).
Unproven on a Mac at publish time; nothing in this entry was
pushed by the build itself (the parent created the release).

**What changed (all in `seter-shuffle-python/`, nothing else):**

- Delete-empty verification, in apply-order, undo,
  restore-original, and sort-probe (new `deletePlaylistSongs`
  handler in each): delete, re-read, confirm 0 song entries,
  retry up to 5 times with a 5-second settle delay; if entries
  remain, return the `delete-not-empty` sentinel and duplicate
  NOTHING. Callers restore from the verified backup (apply) or
  the pre-undo snapshot (undo) only if the playlist was actually
  changed (a partial delete), and report "playlist unchanged" if
  it still matches the backup/snapshot exactly. The doubling
  mechanism itself (delete lagging at 806-song scale) is
  UNPROVEN: the guard does not depend on it, and if no throwaway
  reproduces the lag, the guard stands as prevention, not as a
  proven root cause. Bulk reads (`playlistIDs`, `librarySize`)
  are now inside 3600-second timeout blocks like the build loops.
- Dedupe command: `./run.sh dedupe <playlist>` dumps one
  playlist, computes unique songs in first-occurrence order
  (`seter_shuffle/order_direction.py::dedupe_ids`, plus the CLI
  `dedupe` command), validates it with a new `dedupe` mode
  (exactly the dump's unique set, each ID once; a repeat, a drop,
  or an invented ID refuses), then applies it through the SAME
  safe rebuild path (snapshot backup, delete-empty verification,
  sort-aware duplicate, exact verify, restore on failure).
  Dedupe forces the bridge duplicate allowance to "0" (its order
  is unique by construction). If the playlist holds no
  duplicates, run.sh applies NOTHING (no rebuild of a clean
  playlist). Documented everywhere it matters: dedupe preserves
  first-occurrence order in the current list-read order, NOT the
  original backup order, so on a reversed doubled playlist it
  yields unique songs in reversed order and a backup-order
  restore is still a separate step afterwards.
- Runner bug fix, found by code review (BRIDGE-SAFETY.md mode
  31): the .1 runner's `mapping_for_build` logged with `log()`
  (tee to stdout) while every caller captures it with `$(...)`,
  so every captured mapping carried a log line and the bridge
  refused it. **No .1 build through run.sh could have run at
  all** (direct osascript calls with a clean mapping word would
  have worked, but run.sh is the documented path). Fixed by
  logging with `logfile()` only inside `mapping_for_build`, and
  guarded by a structural test that extracts the function body
  and refuses any `log ` call in it. The fix was verified by
  extracting the .2 function verbatim and capturing it to
  exactly `[reversed]` (the .1 function captured to a polluted
  two-line string in the same harness).
- Backup chain (BRIDGE-SAFETY.md mode 32): the 00:41 run
  overwrote the main backup with the doubled state, and only
  `.prev` saved the original; one more failed run would have
  overwritten `.prev` too. `apply_order` now writes the
  pre-change snapshot to a fresh per-run file
  (`<backup>.run-<timestamp>-<pid>.txt`), installs it as the
  main backup ONLY after a verified successful apply (previous
  main backup preserved as `.prev`), and keeps the newest 10
  per-run snapshots. On apply failure the restore attempt uses
  the per-run snapshot and the log states the main backup was
  NOT overwritten. Undo never writes to the main backup path.
- Stale-mapping and restore gaps (mode 33): a sort-probe failure
  now DELETES the recorded mapping file (and writes it atomically
  on success), so a failed re-probe cannot leave an old mapping
  in place for a build under an unknown sort. New
  `./run.sh restore <playlist> <backup-txt>` gives
  restore-original the same freshness-checked gate as undo;
  direct osascript calls remain possible and remain ungated on
  freshness by construction, and the docs now say so plainly:
  use run.sh, never call a bridge script directly for a build.
  `run.sh undo` refuses before anything is deleted when the main
  backup file is missing, listing recent backups instead.
- Sort-probe "other" aborts now report the throwaway's state in
  words (restored to snapshot vs left holding the rotation
  order), not just a boolean, and run.sh's sort-probe failure
  path names the throwaway snapshot file to check.
- Undo, apply, and restore parity, checked by re-reading all
  three: every run.sh path reads the recorded mapping fresh
  (<24h), forward/reversed only, passes it identically, and the
  bridge scripts each refuse any other mapping string before
  resolving anything. No run.sh path builds without a mapping,
  and no bridge script builds with an "other" mapping. The one
  remaining bypass is direct osascript invocation (freshness
  only, not mapping presence), documented as expert-only above.
- Mac procedure updates (BRIDGE-SAFETY.md Stage 2): dedupe on a
  doubled throwaway, dedupe again on the clean throwaway (must
  apply nothing), a failing apply must leave the main backup
  byte-identical, and a failed sort-probe must make the next
  build refuse for lack of a mapping.
- Tests: 128 passed, 0 failed here (101 previous + 27 new in
  `tests/test_delete_empty_and_dedupe.py`: dedupe order
  computation including the reversed-doubled shape, dedupe
  validation file and in-memory, CLI dedupe on dump files
  including the empty-playlist nonzero exit, and structural
  guards for the delete-empty handler in all four scripts, the
  logfile-only mapping reader, the per-run backup chain, the
  sort-probe mapping deletion, and the restore command). Shell
  syntax of run.sh checked with `bash -n`.

**Still unproven on a Mac (honest list, with the test that would
prove each):** every AppleScript change above, as before; the
delete-lag mechanism itself (a throwaway whose delete can be
shown to lag, or a doubled throwaway deduped cleanly, proves the
guard, not the mechanism); the sort-matched mapping end to end
(sortprobe on a descending throwaway, then descending/ascending/
title controls, then negatives, then dedupe on a doubled
throwaway, real playlist only at Stage 3 with Spencer's explicit
approval); the per-run backup chain under a real failing apply;
the size-ladder and selection-context and duplicate-copy tests
from INVESTIGATION-2026-10-28.md step 5, which no throwaway run
has yet performed and which could still implicate a property
beyond sort; and whether the current doubled real playlist's
state matches the last snapshots (a fresh read-only diagnostic
is still owed before any real-playlist step). Nothing here
claims any of that is proven.

## 2026-10-29 — Sort-matched build mapping replaces the fresh probe (fifth Python change, after a second real failure)

**Why:** on 2026-10-28 at 23:46 PT the .5 bridge was run on the
real playlist "My New Sandwich Recipe" (806 songs) again, skipping
the throwaway stages. Its fresh 3-song probe reported "forward" on
all channels, yet apply failed verification and restore failed,
and undo failed the same way, exactly as in .4. The backup taken
at the start of the .5 run equals the original backup exactly, and
the pre-undo snapshot is again the EXACT REVERSE of the original
backup, 806/806, same set. No song left the library. The user
then confirmed the missing property: the real playlist is sorted
in Music by playlist order DESCENDING, which no fresh probe
playlist shares. A read-only diagnostic on 2026-10-29 then killed
the draft sort design (classify by comparing the every-track list
against the track-index order): the current list read is the exact
reverse of the original backup by its ends, positional first/last
agree with the list, and the list's first track carries index 1,
which no "list is reverse of manual index order" story predicts.
So index is not a manual-order reference on this Music version,
and both the fresh probe and any index classification are dead.
NOT PUBLISHED: this tree is unreviewed by the parent and unproven
on a Mac; nothing here has been pushed.

**What changed (all in `seter-shuffle-python/`, nothing else):**

- New `bridge/sort-probe.applescript`: the only direction
  authority for builds. It takes a throwaway the user has set to
  the target's sort, snapshots it atomically, builds a rotation
  of its order (items 2..n plus item 1; for 5+ distinct songs
  neither the snapshot order nor its reverse), reads it back,
  and classifies the end-to-end mapping: "forward" (read ==
  build), "reversed" (read == exact reverse of build), or
  "other" (anything else: another column sort, a partial build,
  or unpredictable behaviour). It then restores the throwaway
  under the measured mapping and verifies that restore; a failed
  restore is a hard error naming the snapshot file. It requires
  at least 5 distinct song IDs, refuses ambiguous names and
  non-user playlists, and never touches any other playlist.
- `run.sh`: new `./run.sh sortprobe <throwaway>` command that
  runs the sort-probe, parses its `MAPPING:` line, and records
  the mapping with the throwaway name and a timestamp in the
  state dir (valid 24 hours). Apply and undo now read that
  recorded mapping and refuse without a fresh one; they pass the
  mapping (not a probe mode) to the bridge scripts. The old
  `probe` / `probe-keep` commands stay as standalone sanity
  checks only and are consulted by no build.
- `bridge/apply-order.applescript`, `bridge/undo.applescript`,
  and `bridge/restore-original.applescript`: all converted to
  mapping-only. The mapping argument is required (old probe-mode
  strings fail loudly). Build/verify formulas: to land list-read
  order D, duplicate D under "forward" and reverse(D) under
  "reversed"; verification always compares the list read
  against D. Restore uses the same formulas with D = the backup
  order. An "other" mapping refuses before any change. There is
  no flip on a failed verify anywhere: restore from backup and
  exit non-zero. The retired 2026-10-28 one-off fix script on
  the user's Mac (`~/Downloads/seter-fix-playlist.applescript`)
  must still never be run; the rewritten tree file is a
  different, mapping-based script and is itself unproven.
- `bridge/diagnose-playlist.applescript`: header only. It now
  states explicitly that track index is NOT a manual-order
  reference and must never be used as a classification input.
  Its printed lines are unchanged.
- `bridge/probe-order.applescript`: header only. It is now
  marked retired from builds; no build may wire it back in.
- `seter_shuffle/order_direction.py`: legacy probe-mode
  functions kept and marked legacy; the mapping section
  (`parse_mapping`, `mapping_from_build_result`,
  `build_for_mapping`, `expected_for_mapping`) is the single
  source of truth for the formulas, mirrored by the AppleScript
  handlers `buildForMapping` / `verifyAgainst`. The
  Python sort-classification functions from the discarded first
  design were removed, and their test file deleted.
- `tests/test_sort_mapping.py`: 14 tests covering mapping
  classification (including the rotate probe-order unambiguity
  point), the forward/reversed build formulas, the
  verify-expectation-is-desired invariant, a reversed round-trip,
  and the restore formula with the real backup ends (first
  `B49A108A0E5553DB`, last `54BC5E32EB0D0F8E`).
- `BRIDGE-SAFETY.md`: new failure mode 30 at the top (sort
  mechanism, exact-reverse evidence, why the .5 probe missed it,
  why index classification was discarded, the abort behaviour,
  and the falsifiers), audit item A1 updated to the confirmed
  model, the .5 probe section marked superseded, and the Mac
  procedure rewritten: Stage 0 is now the read-only diagnostic
  plus a full-dump comparison, the UI sort check, the
  sort-matched sort-probe gate, and the throwaway sort controls
  (descending must fail on old code and pass on new code,
  ascending/manual must pass, title-sorted must abort
  untouched); Stage 3 is a real playlist only with explicit
  user approval after seeing Stage 0-2, plus a display eyeball
  after any restore. Nothing touches "My New Sandwich Recipe"
  before Stage 3.
- `README-PYTHON.md`: bridge description and suggested Mac
  verification order rewritten around sort-probe and the
  mapping gate.

**Still unproven on a Mac:** every AppleScript change above.
The Mac procedure in BRIDGE-SAFETY.md is the proof plan, in
order, throwaways first. The restore goal the bridge can
measure is list-read order == backup order; whether the
display follows it is a Stage 3 eyeball check, not something
any script proves.

## 2026-10-28 — Probe-driven order direction (fourth Python change, after a real failure)

**Why:** on 2026-10-28 the .4 bridge was run straight on a real
playlist, "My New Sandwich Recipe" (806 songs), skipping the
throwaway stage. Apply, its restore, and undo all failed exact-order
verification in a loop. No song left the library. The two backup files
pulled off that Mac prove the inside of the loop: the pre-undo
snapshot is the EXACT REVERSE of the original backup (806/806 same
unique IDs, reversed; re-verified from the files, not taken on
faith). Either duplicating inserts at the top of a playlist, or the
every-track read returns tracks reversed; the backup files alone
cannot tell which. The user later said the playlist "looks normal",
which is consistent with both mechanisms ending back at the original
display after the full chain, and proves nothing about exact order
for 806 songs. This change replaces guessing with a probe. NOT
PUBLISHED YET: this tree is unreviewed by the parent and unproven
on a Mac; nothing here has been pushed.

**What changed (all in `seter-shuffle-python/`, nothing else):**

- New `bridge/probe-order.applescript`: creates a 3-song probe
  playlist, duplicates in a known order, and reads it back by the
  every-track list, by each entry's `index` property (sorted
  ascending), and by positional first/last tracks. Verdict is
  "forward", "insert-reversed", or "read-reversed" only when the
  channels agree on one model; anything else is "ambiguous". The
  probe deletes its own playlist (and on error paths too) unless
  run with "keep" for the manual eyeball check. The positional read
  travels through the same scripting bridge as the list read, so it
  is a contradiction check only, never the sole basis for a
  direction; the manual eyeball step in BRIDGE-SAFETY.md is the only
  truly independent read. If the `index` property is unavailable,
  the probe reports ambiguous (fail-closed), never a guessed mode.
- New `seter_shuffle/order_direction.py`: the testable mirror of the
  bridge's mode formulas. An apply build wants a display order O
  (duplicate O, except insert-reversed duplicates reverse(O);
  verify against O, except read-reversed verifies against
  reverse(O)). Every restore build wants to return to a list-read
  snapshot T (duplicate T under "forward", reverse(T) under either
  reversed mode; verify against T in all modes). Apply, undo, and
  restore-original carry handlers with the same names and the same
  formulas; if they ever drift from this module, the bridge is
  wrong even though the Python tests pass.
- `bridge/apply-order.applescript` and `bridge/undo.applescript`
  rewritten around the mode: the mode argument is REQUIRED (an old
  unprobed call fails loudly before anything changes); every build,
  verify, and restore uses the mode formulas; there is NO
  flip-on-failure fallback in either script. Build and restore loops
  run inside `with timeout of 3600 seconds` blocks (the .4 build
  took ~2 minutes for 806 songs). Apply's argument order changed:
  mode, then duplicate flag, then optional whole-library song count
  (run.sh no longer passes a playlist dump's count as a library
  count; see below).
- `bridge/restore-original.applescript` rewritten: its default path
  now probes (mode "auto") or takes an explicit probed mode, and
  builds/verifies with the mode formulas. The old flip logic
  survives ONLY as explicit "flip" mode, documented as
  throwaway-only, because under read-reversed it rebuilds an
  already-correct playlist in reverse order and calls that a
  success. Never run the 2026-10-28 version of that script again,
  and never run "flip" on a real playlist.
- `run.sh` probes before every apply and undo (probe_mode, fresh
  timestamped probe playlist per run); an ambiguous or failed probe
  aborts with the real playlist untouched. New `./run.sh probe`
  (measure and report) and `./run.sh probe-keep` (leave the probe
  playlist for the eyeball check, then delete it by hand). Undo and
  apply-failure restores pass the same probed mode to undo.
  Backup filenames now also neutralize newlines/carriage returns.
  One-playlist shuffles pass --allow-duplicates to the CLI and the
  duplicate allowance flag to apply (see below); whole-library
  dumps pass the library count as before.
- Duplicate-entry playlist shuffles now work instead of failing
  closed (audit item A14): load_library gains allow_duplicates
  (CLI --allow-duplicates, passed by run.sh only for one-playlist
  shuffles); validate-order's shuffle check is now multiset
  equality and its duplicate rule is "no more copies than the
  dump"; apply-order's duplicate check is skipped only under the
  allowance flag. Whole-library orders still refuse any repeat.
- `bridge/dump-library.applescript`: jsonEscape rewritten as a
  character loop that escapes every control character as \u00XX
  (audit item A16); the old version left non-standard control
  characters raw, which made the JSON unparseable and stopped the
  run fail-closed.
- `BRIDGE-SAFETY.md`: failure mode 29 (the reversal, with the
  evidence and both mechanisms), the probe and its honest limits,
  a full further-audit table (A1-A20: UI sort settings, iCloud
  sync, now-playing track, cloud-only tracks, ID changes, non-song
  entries, timeouts, mid-run duplicate names, the .4 library-count
  argument bug, backup filename characters, stale dumps, order
  JSON/text gaps, dump order vs display order, the .4 duplicate
  refusal, .4 hardening re-check, dump escaping, CLI --size,
  validate-backup inconsistency, the old flip script, probe
  parsing), and a rewritten Mac procedure starting with Stage 0
  (probe, then eyeball the kept probe playlist) and forbidding any
  real playlist before Stage 3.
- Tests: 86 passed, 0 failed here (67 previous + 19 new in
  tests/test_probe_mode.py: mode formulas in all modes including
  empty/single/duplicate inputs and input immutability, multiset
  shuffle validation, load_library duplicate modes, CLI playlist
  shuffle with and without --allow-duplicates, probe verdict
  parsing, and structural presence checks for the probe script and
  mode handlers). Shell syntax of run.sh and check-python.sh
  checked with `bash -n`.

**What the Mac run must prove now (bridge constructs, all unverified):**

- The probe itself, first: `./run.sh probe` reports one of the three
  modes with PROBE_CLEANUP_OK, and `./run.sh probe-keep`'s on-screen
  probe playlist order in Music matches that verdict. If the verdict
  is ambiguous, or the eyeball disagrees with it, STOP and report
  both: no build should proceed on that verdict.
- Whether the track `index` property is exposed on playlist tracks
  in this Music version (if not, every probe is ambiguous by design).
- Then the full throwaway procedure in BRIDGE-SAFETY.md (Stage 1
  happy path including a duplicate-entry playlist, Stage 2 negative
  tests, Stage 3 a real playlist you can afford to have rewritten,
  Stage 4 the force-quit case on a throwaway only). Nothing in this
  build has run on a Mac, including the probe, the mode formulas in
  AppleScript, the new jsonEscape loop, and the timeout wrappers.

**Known limits (honest list):**

- The bridge cannot be executed here (no osascript, no Music), so
  nothing in `bridge/` has run at all. Treat it as reviewed, not tested.
- The probe's positional read is not independent of its list read
  (same scripting bridge); the manual eyeball step is the only
  truly independent check, and it is required, not optional.
- Direct apply/undo calls without a mode argument now fail loudly
  by design; only run.sh (or an explicit probed mode) can drive them.
- The old one-off fix script's flip behaviour is preserved only
  behind explicit "flip" mode for throwaways; the 2026-10-28 version
  must not be run again.

## 2026-10-28 — AppleScript bridge hardening (third Python change)

**Why:** Spencer asked for the bridge to be made extremely
bulletproof: no way for songs to be deleted or duplicated, make it
perfect, take your time. This change is the bridge only; the core
ordering logic is untouched.

**What changed (all in `seter-shuffle-python/`, nothing else):**

- New `seter_shuffle/validate.py` plus `validate-order` and
  `validate-backup` CLI commands: the same refuse rules as the
  bridge, applied in Python before osascript ever runs. Empty
  orders, duplicate IDs, IDs missing from the dump, shuffle orders
  that are not exactly the dump's song set, truncated orders (the
  text file must agree exactly with the order JSON, including its
  count), malformed/non-UTF-8 files, and expected-count mismatches
  are all refused with the problem listed. Backups are validated
  too, with duplicates allowed and an empty backup valid (it
  snapshots an empty playlist).
- `bridge/apply-order.applescript` rewritten with a safety header:
  target resolved by filtered lookup (0 = create, >1 = refuse as
  ambiguous, 1 = use that object); `assertUserPlaylist` refuses the
  Library, smart playlists, and anything that is not a regular user
  playlist, failing closed if any check cannot be performed; order
  validated before any change (strict read, empty refusal,
  duplicate check via `sort | uniq -d`); backup written atomically
  (temp file, `mv -f`, re-read and compared exactly) before any
  delete, never truncated in place; build collects lookup failures
  instead of silently skipping; any build, verify, or library-shrink
  failure restores from backup and exits non-zero; verify-after is
  an exact ID-list comparison, not a count check; verification
  itself is wrapped so Music quitting during verify also restores;
  the restore handler never throws from its own verify step.
- `bridge/undo.applescript` rewritten with a safety header: backup
  validated before anything is deleted; target resolved by filtered
  lookup and never created; current playlist snapshotted first to
  `<backup>.pre-undo` (atomically written and verified) so a failed
  undo is recoverable; rebuild collects failures; any rebuild,
  missing-song, or verification failure restores the pre-undo
  snapshot and exits non-zero; empty backup restores an empty
  playlist; backup duplicates reproduced exactly; non-song entries
  never deleted.
- `bridge/dump-library.applescript` hardened: filtered playlist
  resolution (ambiguous names refused); required lists must all
  have exactly n entries or the dump aborts unwritten, so a mid-read
  library change cannot misalign values onto the wrong tracks;
  the bulk-read helper no longer pads to full length (that bug had
  made its count check dead code and blocked the `favorited` to
  `loved` fallback, which now actually runs); output written
  atomically (temp file, `mv -f`, non-empty check), so a failed
  write never leaves a half-written dump.
- `run.sh` rewired: a `step()` helper logs GATE OK / GATE FAILED
  for every step and sends both stdout and stderr to the log, so
  the log proves which gate fired; `validate-order` runs after the
  core computes an order and before any apply; the dump's song
  count is passed to apply as its library-shrink argument; any
  previous backup is preserved as `<backup>.prev` and the backup
  path cleared before an apply, so a stale backup can never be
  mistaken for a fresh one; on apply failure with a fresh backup,
  the runner attempts a restore via undo before exiting non-zero,
  and with no fresh backup it logs that the playlist was not
  changed; history is still recorded only after a successful apply.
  Backup filenames now include a hash of the playlist name, so two
  names differing only by spaces and slashes no longer share a
  backup file (old backup files remain usable by direct osascript
  call).
- `check-python.sh` now refuses loudly if the interpreter path
  contains a space, since run.sh splits its output on the first
  space.
- New `BRIDGE-SAFETY.md`: the full failure-mode table (mode, old
  behaviour, new guard, how to test it on a Mac), the uncovered
  case and its recovery, and the exact Mac verification procedure
  (throwaway playlist first, then a real one, then undo, checking
  counts and exact order at each step).

**What was actually tested here (Linux VM, Python 3.12.3):**

```bash
python3 -m unittest discover -s tests
# Ran 67 tests in 0.577s — OK
bash -n run.sh check-python.sh && echo shell-ok
# shell-ok
```

67 passed, 0 failed (41 pre-existing, all still passing, plus 26
new in `tests/test_bridge_safety.py` covering every validation
rule: empty, duplicate, missing ID, shuffle count/set mismatch,
blank middle line, whitespace ID, order-JSON disagreement
including a truncated text file, expected-count mismatch, flow and
rediscover ineligible IDs, non-UTF-8 and malformed files, backup
missing/corrupt/empty/duplicates, and both CLI commands' return
codes).

**What was NOT tested here, and is not claimed:** every Music
interaction in the bridge scripts. This machine has no Music app
and no osascript, so no bridge script has been executed. Proof
here is line-by-line review (including a grep confirming the only
Music deletes target asserted user playlists, never
`library playlist 1`) plus the Python tests above. The Mac
verification procedure in `BRIDGE-SAFETY.md` is still required,
and no bridge script should be called proven until it has been
run. The one case AppleScript cannot fully cover is also stated
without softening in that document: power loss or force-quit
mid-write cannot run a restore; recovery is re-running undo from
the verified backup file in the state directory.

**Not published:** nothing in this change has been pushed or
released. That decision is for the parent agent.

## 2026-10-28 — Missing-BPM fallback and tag audit (second Python change)

**Why:** Spencer ran `./run.sh flowPreview` on his Mac on 2026-10-28:
940 songs dumped, 938 eligible, 50-song preview, nothing changed,
but almost every energy was exactly 50 (one at 55). The old model
defaulted missing BPM to 50 and his gospel/Christian genres matched
no genre group, so the walk had nothing to climb with.

**What changed (all in `seter-shuffle-python/`, nothing else):**

- New `audit` command (`python3 -m seter_shuffle.cli audit --library
  dump.json`, and `./run.sh audit` on a Mac): counts and percentages
  for BPM present vs missing vs zero, genre present vs missing, the
  most common raw genre strings with counts, played-count bands,
  rating bands, favorited, disliked, enabled, Flow eligibility, and
  the Flow energy spread. It changes nothing in Music. It is the
  diagnostic that separates "library truly lacks BPM" from "dump
  script fails to read BPM": some BPM present means the dump works
  (a dump bug loses BPM for the whole list at once, via the bulk-read
  fallback); zero BPM present means suspect the dump first.
- Missing-BPM energy fallback, with BPM-present songs scoring
  exactly as before (same BPM bands, same legacy genre nudges, same
  single >=20 plays step, same rating/favorited): base 50, expanded
  genre map (gospel/christian/worship/praise -2, latin/reggaeton +6,
  afrobeats/reggae +4, soundtrack -3, old groups unchanged), tiered
  plays (1-4 +2, 5-19 +4, 20-49 +6, 50+ +9), rating (3 stars +2,
  4-5 stars +5, 1-2 stars -10), favorited +5, and a -5 skip penalty
  only when at least 3 plays+skips exist and more than half were
  skips. Skip-heavy songs stay Flow-eligible; the penalty is a
  score, not an exclusion. Clamp stays 5..100.
- Tie-breaking in the greedy walk: on an exact cost tie, prefer a
  genre group different from the previous pick, then higher
  familiarity (plays capped at 100, +25 favorited, +rating stars),
  then the earliest pool song. Deterministic; flat-energy pools no
  longer come out in raw library order.
- `run.sh` gains `./run.sh audit` (dump, then audit, no apply, no
  history write). `README-PYTHON.md` gains the audit commands, a
  section explaining why BPM is not attached to every song, and the
  fallback model in plain words.

**Answer to the question behind this change:** no, not every song in
Apple Music has a BPM attached. Music does not analyse tempo: the BPM
field comes from the track's own metadata and is often blank,
especially for rips, older files, and sources that never wrote a
tempo tag. That is a metadata gap, not a bug in the shuffle, and the
fallback above is built for exactly that case.

**Before/after, on a varied 10-song missing-BPM fixture (run here):**

- Before: 50, 65, 63, 58, 58, 38, 55, 50, 65, 50 — 6 distinct
  values, three songs stuck at exactly 50.
- After: 48, 64, 64, 58, 55, 38, 57, 50, 69, 60 — 9 distinct
  values over 38-69, with only the truly blank song (unknown genre,
  no plays, no rating, not favorited) still at 50.
- The fallback spread is deliberately narrower than the BPM range:
  without a tempo, plays and genre are weak signals, and a wide
  spread would be guessing a tempo, not measuring one.

**What was actually tested here (Linux VM, Python 3.12.3):**

```bash
python3 -m unittest discover -s tests -v
# Ran 41 tests in 0.541s — OK
```

41 passed, 0 failed (31 pre-existing, all still passing, plus 10
new). New coverage: audit counts matching the sample fixture
(including BPM zero vs missing), audit CLI leaving the fixture
untouched, the missing-BPM spread, gospel/Christian/worship/praise/
latin/afrobeats/soundtrack mapping, BPM-present parity (including a
gospel BPM track scoring exactly as before), the skip penalty
applying only without BPM, skip-heavy songs staying Flow-eligible,
and the tie-break being deterministic. Shell syntax of `run.sh` and
`check-python.sh` checked with `bash -n`.

**What the Mac run must prove (still unverified):**

- `./run.sh audit` on Spencer's real library: the BPM present
  percentage and the top raw genres. If BPM present is 0%, the dump
  script is the prime suspect, not the library. If it is a small
  non-zero share, the library really lacks BPM and the fallback is
  the right fix. The top genres list also tells whether the new
  genre map covers what he actually has, or needs another pass.
- `./run.sh flowPreview` after the fallback: energies should spread
  instead of clumping at 50, and the arc should visibly rise and
  fall. If they still clump, the audit's genre/plays data will show
  why (for example, if his plays and ratings are also mostly blank).
- Everything from the first build's unverified list (bridge scripts,
  runner end to end, undo) remains unverified: no Mac run of those
  has happened from here.

## 2026-10-28 — Python core, first build (based on v2.6 + Flow)

**What it is:** the shuffle, Rediscover, and Flow logic rewritten in
Python (standard library only) as a testable core, plus a thin
AppleScript bridge that is the only part talking to Music. Same
defaults, same safety idea, same models as the AppleScript builds;
the difference is that the logic can actually be executed and tested
on a machine without Music.

**What was built:**

- `seter_shuffle/` — settings (v2.6 + Flow defaults), track model and
  library-JSON loading (duplicate persistent IDs rejected, unparseable
  dates treated as missing), artist keys (featuring counts as the main
  artist), Fisher-Yates shuffle with the v2.6 artist-spacing repair
  pass, Rediscover eligibility/weights/sampling (liked x forgotten,
  favorited x3, 4-5 stars x2, 1-2 stars x0.25, divided by 1+skips,
  forgotten multiplier capped at 5x, max 3 per artist, 14-day cooldown
  with relax-then-fill passes, picks shuffled and artist-spread),
  Flow energy (BPM bands, genre nudges, plays/rating/favorited, clamped
  5..100), Flow genre groups and related pairs, the wave arc (45 start,
  90 peak at two-thirds, 40 end), and the greedy nearest-neighbour
  walk (energy distance + genre cost + year cost + 1000 spacing
  penalty, ties keep the earliest song).
- CLI (`python3 -m seter_shuffle.cli`): `shuffle`,
  `rediscover`, `rediscover-preview`, `flow`, `flowPreview`
  (plus `flow-preview` alias), and `record-history`. The core reads a
  library JSON dump and writes an ordered-ID JSON and/or a
  one-ID-per-line text file. Preview commands never touch Music and
  never write history; `rediscover` does not write history either.
- Bridge (`bridge/`): `dump-library.applescript` (read-only dump of a
  library or playlist to JSON, dates as ISO from date components),
  `apply-order.applescript` (backup file written BEFORE any change,
  build from library by persistent ID, verify count + every expected
  ID, restore on any failure, regular user playlists only, library
  shrink check), `undo.applescript` (replay a backup file, loud on
  partial restores).
- Runner (`run.sh`) and `check-python.sh`: the runner wires
  bridge -> core -> bridge, logs under
  `~/Library/Logs/seter-shuffle-python/`, records Rediscover history
  only after a successful apply, and fails before touching Music if
  no real python3 (3.9+) is found. `run.sh` never touches the stable
  install or its launchd job.
- Tests (`tests/test_core.py`, fixture `tests/fixtures/sample-library.json`).

**What was actually tested here (Linux VM, Python 3.12.3):**

```bash
python3 -m unittest discover -s tests -v
# Ran 31 tests in 0.542s — OK
```

31 passed, 0 failed. Coverage includes: missing BPM, missing genre,
0/1/2-song Flow, artist spacing, featuring handling, disliked and
unchecked exclusion (both modes), skip-heavy exclusion (Rediscover
only) versus inclusion (Flow), Rediscover max-per-artist and cooldown,
history roundtrips, Flow arc targets and tie handling, energy clamps,
and CLI previews proving the input file is left byte-identical.
Shell syntax of both scripts was checked with `bash -n`. Two genuine
bugs were found and fixed during this build: the CLI `__main__`
guard was placed before `main()` was defined, and the runner parsed
the check script's "path (version)" output as the interpreter path.
One test expectation was also corrected during review: with
spacing=2, at least 2 songs must sit between repeats, so two artists
alone can never satisfy it; the test now uses three artists and
asserts the best-effort contract (never increases clash count) instead
of an impossible separation.

**What the Mac run must prove (bridge constructs, all unverified):**

- Dump script: bulk reads of `bpm`, `year`, `played date`, and
  `date added` over a playlist reference; `favorited` with the `loved`
  fallback; `month as integer` and the date-component ISO formatting;
  JSON escaping of unusual metadata (quotes, backslashes, newlines).
- Apply script: `first track of library playlist 1 whose persistent
  ID is ...` lookup; that duplicating tracks in order actually yields
  that order in the playlist; the verify step (count + presence);
  restore from backup after a forced failure; refusal of smart
  playlists; behaviour when a wanted ID is missing from the library.
- Undo script: restoring a real playlist from a real backup file,
  including the empty-backup (first-run playlist) case.
- Runner end to end: `check-python.sh` against the Mac's actual
  python3 (including what the stub does on that machine),
  `flowPreview` output, a real `flow` apply, the run log, and undo.
- Cross-check: a Python Flow order and an AppleScript Flow order from
  the same library should agree closely (identical, given the same
  pool draw and seed handling, is not expected: the AppleScript pool
  draw and the Python pool draw use different random sources).

**Known limits (honest list):**

- The bridge cannot be executed here (no osascript, no Music), so
  nothing in `bridge/` has run at all. Treat it as reviewed, not tested.
- Python Flow and AppleScript Flow will not produce byte-identical
  orders from the same library unless the pool draws coincide; the
  models match, the random sources do not.
- The dump script's JSON escaping handles backslash, quote, newline,
  carriage return, and tab; exotic control characters in metadata are
  not specially escaped.
- Rediscover weights for songs dated in the future would go negative
  in theory; the core drops non-positive weights rather than feeding a
  negative weight into the cumulative sampler (v2.6's sampler would
  misbehave there too, and no real library should have future dates).
- The runner's backup filenames are derived from playlist names by
  replacing spaces and slashes with underscores; two playlists whose
  names differ only by those characters would share a backup file.
  Playlist names with newlines would also break the line-based
  interchange files. Both are edge cases, flagged here rather than
  hidden.
