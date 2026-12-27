# SeTeR Shuffle, Python core (v4.0)

This tree is the **v4.0 tree** on `experimental`, built on top of the
v3.5 stable baseline. It provides measured audio features (ReccoBeats,
Apple/Deezer 30s preview analysis, Deezer panel-only metadata with
graceful sunset handling), a consolidated terminal UI (`run.sh menu`
choices `1`–`17` with `options_page.py` retired, `? <#>` explanations,
and `p` sort-mapping `selfprobe` green/yellow/red status), unified
`fetch-data` with live inline progress bars, two-phase iCloud sync
progress, Flow arc visualization and `--why` explainers, custom Flow
presets, read-only duplicate/metadata `hygiene` advisor, read-only
`snapshots` browser, Cloud-LLM `smart-playlist` (Gemini API key or
zero-key prompt export/import), the signed `SeTeR Shuffle Daily.app`
launchd wrapper, and `daily-status` missed/blocked alerts.
The v2.6 AppleScript build on `main` is not edited by this tree; it is
only disabled, by an explicit migration step, when the user runs the
one-click installer below.

## One-click install or update (v4.0)

Download the stable zip, unzip it, double-click
`SeTeR-Shuffle-Install.command` (or run `bash install-or-update.sh`),
and answer yes once. That one confirmation installs or updates
`~/Documents/SeTeRShufflePython` to v4.0, writes and loads the
8:00 AM `com.seter.python.daily` plist, and switches the daily
job from v2.6 to Python (migration), unless v2.6 is already
disabled. Backups, logs, and Rediscover history are kept; the
v2.6 script and backups are never deleted or edited; rollback
is `bash ~/Documents/SeTeRShufflePython/migrate-to-python.sh --rollback`.

EXPERIMENTAL 2026-12-22 (exp-2026-12-22.3, prerelease, NOT
stable, never auto-installed, on top of exp-2026-12-22.2):
Claude's 2026-12-22 patch, reviewed and partly integrated. Adopted:
the Flow ordering speedup (identical output in review,
regression-pinned here), compound-genre overrides in
genre_group only (Alternative Rap/Hip/R&B -> 2, Alternative
Folk/Country -> 5, Dancehall -> 10; the BPM-present legacy
energy path is untouched), and the dump-library.applescript
script-properties change (UNTESTED ON A MAC: needs a dump
diff + timing run there). Rejected: Claude's measured.py
Deezer energy blend, because its gain sign is inverted (live
sample: gain correlates r=+0.83 with ReccoBeats loudness,
more negative = quieter; his measured energy correlated
r=-0.41 with ReccoBeats energy, White Ferrari 81.6 vs 10).
Adapted instead: Deezer as a panel-only source inside
song_features.py. `./run.sh fetch-features deezer [limit]`
(or CLI `fetch-features --source deezer`) is explicit only,
never part of the default fetch, caps attempted songs with
the limit, goes favorites/most-played first, strict-matches
(title/version, artist, duration within 3s; album match
preferred, ambiguous bpm/gain refused, duration-unknown
flagged at lower confidence), and stores raw bpm/gain in
song-features.json with provenance. It carries zero fusion
weight and no energy vote: the prompt panel and data-quality
show deezer tempo and deezer_gain_db (integrated loudness,
more negative = quieter) with tempo/loudness divergence
flags, and fused energy is unchanged by its presence.
Deezer's unauthenticated API is expected to end in January
2027, so this is a one-time backfill and cached data keeps
working; a bulk run needs Spencer's approval, chunked with
a limit, and none has run. Untested on a Mac: the
dump-library change, the Deezer fetch there, plus the
exp-2026-12-22.2 list below (afconvert, local-file decode,
fetch-features wiring, fm measured prompt). Tests:
1102 pass here (1069 baseline + 33 new in
tests/test_deezer_panel.py).

EXPERIMENTAL 2026-12-22 (exp-2026-12-22.2, prerelease, NOT
stable, never auto-installed): measured song features, Spencer's 2026-12-22 "pick the best two,
or use all three and average it" delegated pick. The two sources
are (1) ReccoBeats audio-features lookup through existing Spotify
matches (key-free; energy, valence, danceability, tempo, loudness,
acousticness, key/mode panel) and (2) local analysis of Apple
30-second previews (iTunes Search, key-free, strict title/artist/
duration match; ffmpeg or macOS afconvert decode, then stdlib DSP
for loudness, crest, dynamic range, brightness, onset density,
tempo). Full files on the Mac use the same analyzer and replace
the preview result at higher weight when decodable; they are not a
third vote. Fusion is confidence-weighted, never a naive average:
per-source raw values, provenance, fetched date and confidence are
kept in song-features.json, sources disagreeing by over 25 energy
points are flagged in the AI prompt and in data-quality, and a
guess can never overwrite a measurement. Local analysis also stores
an energy profile (10s segment energies with timestamps): a full
file proves intro/outro/mean/peak/time-to-peak and earns
slow-start/late-peak flags (Spencer's EVIL J0RDAN case, slow about
1:30 then high energy, ReccoBeats scalar 36), its fused scalar is
65% mean + 35% peak so a slow intro cannot silently drag a
late-peak song to its average, and the AI prompt plus data-quality
show intro/peak/flags. A 30s preview only gets a labeled snippet
profile (mean/peak inside the clip, position unknown) and never
claims intro energy; ReccoBeats stays scalar-only. `./run.sh fetch-features
[limit]` is the explicit fetch (no network during a Flow run;
--source reccobeats|preview, --spotify-cache for the mirror
track-cache.json, --refresh to re-fetch); the AI tagger prompt
(PROMPT_VERSION 4) anchors energy to the measured panel, and the
feature hash in the tag signature retags a song when its measured
data lands. Live sample 2026-12-22 before any bulk fetch:
ReccoBeats returned 27/30 sampled library songs in one batch call
(calm mean energy 43, intense 64; Passing Out Pieces, Die For You
and m.A.A.d city absent, empty content list not an error), preview
analysis strict-matched 7/9 (EVIL J0RDAN and On Sight refused
rather than matched to a wrong version) with RMS ordering White
Ferrari -20.0 dBFS to SIRENS -8.0 dBFS. No Essentia/librosa or
arousal/valence model exists in the core and none is faked;
valence comes from ReccoBeats only. Untested on a Mac: afconvert
decode path, fetch-features run.sh wiring, fm prompt with the
measured section. Mac test if you want it: `./run.sh
fetch-features 10`, then `./run.sh data-quality`. Tests: 1069 pass
here (1035 baseline + 34 new in tests/test_song_features.py).

EXPERIMENTAL 2026-12-22: better song data (subgenre + version
markers + confidence) and honest sync wording (not stable, on top
of exp-2026-12-21.1). Spencer's direction: the song data is weak,
AI tags guess from text, BPM is usually missing. Two signals
already in every dump were thrown away: the subgenre inside the
raw genre string (trap matched no genre group at all, shoegaze
scored as plain rock) and version markers in titles (an acoustic
cut scored exactly like the studio version). New
seter_shuffle/song_data.py reads both: an ordered subgenre map
whose nudges are deltas from the group nudge (no double-counting
ambient/worship/reggaeton, which the groups already price), and
markers read only from parentheticals and " - " suffixes, so
"Live Your Life" is not a live recording and "(Remastered)"
changes nothing. The capped (-15..+15) nudge feeds Flow's
missing-BPM fallback only; the BPM path is byte-for-byte legacy,
and a song with no subgenre match and no marker scores exactly as
before. Examples: studio 57 -> acoustic 45, trap (Live) 57 -> 66.
New `./run.sh data-quality` (changes nothing) prints per-song
data confidence (coverage score with missing pieces named, not
an accuracy claim), subgenre/marker/explicit coverage, and
before/after examples, so the next data source can work the
lowest-confidence songs first. Also the Dec 22 sync fix ships:
sync-status.applescript string-compare form (reserved `st`,
undefined enum names) verified on Spencer's Mac that day, and
sync wording everywhere (Python, run.sh log/notify, bridge
header) now says "upload queue empty" plus the phone
playlist-top check, never "fully synced / safe to use your
phone" from upload counts alone, because playlist-order
propagation has no measurable signal (queue empty Dec 22, phone
still on the old order). Mac test if he wants it:
`./run.sh data-quality`, then `./run.sh sync-status`. Tests:
1035 pass here (1023 baseline + 12 new in
tests/test_song_data.py; sync tests updated to pin the honest
wording and forbid the old claim).

EXPERIMENTAL 2026-12-21: Rediscover picks explain themselves
(not stable, not installed anywhere, on top of exp-2026-12-20.1).
A Rediscover preview printed each pick as bare "artist - title",
so a surprising pick could not be checked against the scoring.
Each printed pick now carries the exact factors its weight was
built from, in the preview and in the plain command's log alike:
"1. Luna - Recent Hit (forgotten 62d, 50 plays [capped at 10],
favorited, 4-5 stars)", "never played, added 92d ago", skips and
the 1-2 star drag named when they apply, and the forgotten cap
(5x the stale window) named when it binds so a years-old song
does not read as years of extra weight. A middle rating moves no
weight and gets no clause. A played song with no play date in the
dump says "no play date, added Nd ago", because the add date is
what its forgotten multiplier actually used; calling that
"forgotten" would claim a last-play gap the dump does not know.
Fixed alongside, in the same preview lines: a blank artist or
title printed as "1.  - ", a pick nobody could identify in the
log; it now reads "unknown artist" and "(untitled, id ...)", and
a negative preview count clamps to showing none instead of
slicing from the end and overclaiming the remainder. Print-only:
no pick, order, cap, or file changes, and --quiet still prints
nothing. Mac test if he wants it: `./run.sh rediscover-preview`
and read the reason after each pick. Tests: 1023 pass here
(1012 baseline + 11 new in tests/test_rediscover_reason.py,
covering each clause, both caps, the no-play-date wording, the
blank-tag fallback, and a CLI preview run). A mutation check
(dropping the annotations) fails the CLI test. Only
rediscover.py, cli.py, the new test, and the docs changed; no
bridge or run.sh file, so no new untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-20: Flow stops locking into one genre
(not stable, not installed anywhere, on top of exp-2026-12-19.1).
The genre term charged 0 for staying in the previous pick's
genre group and 3/8 for switching, so once Flow landed in a
group it never left while that group had arc-fitting songs:
measured here, a pool half hip-hop and half rock came back 50
of 50 one genre on every seed, and a four-genre pool averaged a
30-song single-genre run. The walk now charges escalating
extra for extending a same-group run past four in a row (+6
for the fifth, +12 for the sixth, capped), plus a share cost
for a group already picked ahead of its share of the pool, so
breaking a streak in a lopsided library does not hand half the
set to a minority genre (a 90/10 pool keeps about 84% majority
genre, runs around 7, where a streak cap alone gave 58% and no
cap gave 100% in a run of 50; a balanced pool lands near half
and half in runs of about 5, and a four-genre pool uses all
four). Group 7 (anything else, blank genre tags included)
never counts, and a one-genre pool ranks exactly as before.
The polish pass charges the same streak term (its span rescore
now reaches far enough to see the charges a merged run creates
after the moved span), and it runs a second swap+reverse path
keeping the better result, because the streak term exposed
pools where relocating early landed in a worse local optimum
than swap+reverse alone. The variety line now ends with the
longest known-genre run. Mac test if he wants it:
`./run.sh flowPreview` and read the longest genre run in the
variety line. Tests: 1012 pass here (1004 baseline + 8 new in
tests/test_flow_genre_streak.py, covering the streak and share
ladders, balanced/lopsided/four-genre pools, one-genre and
unknown pools ranking alike, the variety clause, and a CLI
preview run). Mutation checks: streak and share steps at 0
bring back 50 of 50 one genre; share step at 0 alone drops the
90/10 majority to about 30 of 50. Only flow.py, the new test,
and the docs changed; no bridge or run.sh file, so no new
untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-19: shuffle and Rediscover previews say how
long the list plays (not stable, not installed anywhere, on top
of exp-2026-12-18.1). Flow previews have printed a runtime line
since 2026-12-11, but shuffle and Rediscover only said how many
songs they picked, so a sized shuffle or a Rediscover list hid
whether it fits a drive or a workout. Both now print the same
line under their own label ("Shuffle runtime: about 1h 05m of
music (20 songs, durations known for 19).") after their summary
line, computed by one shared helper (seter_shuffle/runtime.py)
that Flow now delegates to, so the three estimates cannot drift:
a song with no usable duration counts at the median of the
known ones, the line says how many durations were known, and
below 80% coverage no line prints rather than guessing. Fixed
alongside: the shuffle and Rediscover summary lines ignored the
split-collabs artist rule while the spacing and caps they
describe honored it, so with split-collabs on the shuffle
summary reported clashes the spacing pass had separated and
split one artist across collab strings, and Rediscover's
max-per-artist could read lower than the cap the picks were
held to. Both summaries now count with the same keys the picks
used. Print-only: no order, pick, or file changes, and --quiet
still prints nothing. Mac test if he wants it:
`./run.sh shuffle-preview` or `./run.sh rediscover-preview` and
read the runtime line under the summary. Tests: 1004 pass here
(994 baseline + 10 new in tests/test_preview_runtime.py,
covering the three labels sharing one estimate, hour/second
spans, the median estimate and known count, the 80% coverage
gate, unusable durations, both split-collabs summaries, and
CLI runs printing each line). A mutation check (coverage gate
0) fails 7 of the 10. Only runtime.py (new), flow.py, cli.py,
shuffle.py, rediscover.py, tests, and the docs changed; no
bridge or run.sh file, so no new untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-18: Flow charges repeats so one artist
cannot fill the set (not stable, not installed anywhere, on top
of exp-2026-12-17.1). Artist/album spacing only kept repeats
apart: a dominant artist whose songs fit the arc could still take
17 of a 50-song Flow set, a few slots apart, and one soundtrack
album could do the same through different artists. The walk now
charges escalating extra for a fourth and later pick by the same
artist or from the same album (+5, +10, ...; three free picks
matches the Rediscover per-artist cap's default, blank tags never
count). Soft, not a cap: a repeat that fits the arc clearly
better than every fresh alternative still lands, and a one-artist
pool fills exactly as before. `flow` and `flowPreview` also print
a variety line (distinct artists, max by one artist, max from one
album) under the chart. On a synthetic pool (100 arc-fitting songs
by one artist plus 300 by distinct artists, 50 picked, 30 seeds)
the dominant artist fell from 17.0 picks to 3.0, distinct artists
rose 34.0 to 48.0, and arc RMS barely moved (0.57 to 0.59); the
soundtrack-album version fell 17.0 to 3.0 the same way. Mac test
if he wants it: `./run.sh flowPreview` and read the variety line
under the chart. Tests: 994 pass here (987 baseline + 7 new in
tests/test_flow_repeat_cost.py; 3 older pinned-output tests
updated for the variety line, no pinned order changed). A
mutation check (repeat step 0) fails 3 of the 7. Only flow.py,
cli.py, tests, and the docs changed; no bridge or run.sh file,
so no new untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-17: Rediscover caps songs per album too
(not stable, not installed anywhere, on top of exp-2026-12-16.1).
Rediscover capped songs per artist, but one soundtrack or
compilation could still flood the picks, because its tracks all
name different artists and every one passed the cap. The album
cap shares the artist cap's number (default 3, 0 = no limit for
both), so there is no new setting; blank album tags never count
against each other, and album names match ignoring case and
extra spacing. The caps still relax before the cooldown does,
so a small pool fills instead of repeating a recent pick, and
the summary line now ends with the max per album next to the
max per artist. On a synthetic pool (20 heavy soundtrack songs
in 100, 30 picks, cap 3, 30 seeds) soundtrack picks fell from
16.8 on average (max 20) to exactly 3. Mac test if he wants
it: `./run.sh rediscover-preview` and read the max-per-album
count in the summary line. Tests: 987 pass here (981 baseline
+ 6 new in tests/test_rediscover_album_cap.py). A mutation
check (album cap disabled) fails 2 of the 6. Only
rediscover.py, tests, and the docs changed; no bridge or
run.sh file, so no new untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-16: Flow polish learns reverse moves
(not stable, not installed anywhere, on top of exp-2026-12-15.1).
The polish pass swapped pairs and relocated single songs, but a
short run can sit backwards as a whole, descending where the arc
climbs, even when no single swap or relocation in it helps,
because fixing one song at a time breaks its neighbours. The
polish now also reverses interior runs of 3 to 7 songs, under
the same rules: strict cost improvement only, opener and closer
never move, no new back-to-back artist or album repeat. It runs
as its own phase after swaps and relocations converge, then the
phases repeat until none improves, so the result never costs
more than the swap+relocate polish. On synthetic pools (30
seeds, 50 picked) a small 60-song pool's cost fell a further
3.70 on average and a bimodal pool 3.88, while a dense 200-song
pool barely moved (0.15). Nothing new to configure. Mac test if
he wants it: `./run.sh flowPreview` and read the arc chart and
transition report; the order itself is the change. Tests: 981
pass here (976 baseline + 5 new in
tests/test_flow_reverse_polish.py, including a pinned pool where
swap+relocate converges at cost 200.75 and reversal reaches
197.25, and a brute-force local-optimum check under the full
cost). A mutation check (reverse window 0) fails the pinned
test. Only flow.py, tests, and the docs changed; no bridge or
run.sh file, so no new untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-15: Flow polish learns relocate moves
(not stable, not installed anywhere, on top of exp-2026-12-14.1).
The polish pass after the greedy walk only swapped pairs of nearby
songs, so every song between a swapped pair stayed put. Some
orders no single swap can fix are one relocation away: a song a
few slots from where it belongs, where moving it there (shifting
the songs between by one) lowers the cost but trading it with the
song at its home slot does not. The polish now also relocates each
interior song up to 6 positions either way, under the swap rules:
strict cost improvement only, opener and closer never move, no new
back-to-back artist or album repeat. The move kinds run in phases
(swaps converge, then relocations, then swaps again), because
interleaving them measured worse than swap-only on some pools;
phases guarantee the result never costs more than the old polish.
On synthetic pools (30 seeds, 50 picked) a small 60-song pool's
cost fell a further 5.96 on average and a bimodal pool 7.67,
while a dense 200-song pool barely moved. Nothing new to
configure. Mac test if he wants it: `./run.sh flowPreview` and
read the arc chart and transition report; the order itself is the
change. Tests: 976 pass here (971 baseline + 5 new in
tests/test_flow_relocate_polish.py, including a pinned pool where
swaps converge at cost 229.5 and relocation reaches 227.25, and a
brute-force local-optimum check under the full cost). A mutation
check (relocate window 0) fails the pinned test. Only flow.py,
tests, and the docs changed; no bridge or run.sh file, so no new
untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-14: Flow names its rough transitions
(not stable, not installed anywhere, on top of the v3.5 stable
tree plus the 2026-12-11 time-aware arc, the 2026-12-12 polish
pass, and the unpublished 2026-12-13 live AI-tag listing, which
ships in this same build). The arc summary and chart show the
whole shape but never say where the order actually lurches, and
one big cliff can hide inside a smooth-looking chart bucket. Now
`flow` and `flowPreview` print a transition report under the
chart and runtime line: every neighbouring pair whose energies
differ by more than 15 (the jump size the polish pass already
charges for), worst first, capped at five with the rest counted,
each naming its positions and both songs so the spot is findable
in the playlist, like `#12 A - Song (energy 38) -> #13 B - Other
(energy 81), jump 43`. A smooth order prints one line saying so
with its biggest step instead of silence. Print-only: the order
itself does not change. Mac test if he wants it:
`./run.sh flowPreview` and read the report under the chart.
Tests: 971 pass here (965 baseline + 6 new in
tests/test_flow_transition_report.py, covering worst-first
ordering with exact lines, the at-threshold step not counting,
the five-line cap with the remainder counted, the smooth-order
line, no-pair cases, and a CLI preview run proving the report
prints after the chart; four older pinned-output tests updated
for the new tail lines). Mutation check: counting a jump of
exactly 15 as rough fails 2 of the new tests. Only flow.py,
cli.py, tests, and the docs changed; no bridge or run.sh file,
so no new untested-on-Mac bridge code.

EXPERIMENTAL 2026-12-13: Flow lists each AI tag live as it is
fetched (not stable, not installed anywhere, on top of the v3.5
stable tree plus the 2026-12-11 time-aware arc and the 2026-12-12
polish pass). Spencer asked for it 2026-12-13: while Flow was
fetching AI tags the run stayed silent until the final "AI tags:"
summary, so a long fetch looked stuck. Now every song that needs
fetching gets one line the moment its batch or single retry
returns, on stderr, flushed immediately so it shows during the run
in the terminal and in the daily log (run.sh captures stderr
there): `AI tag 3/45: Artist - Title (energy 72, mood driving)`,
energy alone when the model returned no usable mood, and
`(failed, keeping heuristic energy)` for a song that was attempted
and failed, listed when it fails. The count is over songs that
needed fetching this run; cached songs get no individual line and
are not in the total, and songs never attempted because tagging
stopped (license, time budget, failure limit) are covered by the
existing stopped line instead of listed one by one. `--quiet`
suppresses the progress lines and the summary, errors still print.
Fixed along the way: if `fm` becomes unavailable partway through a
chunk, songs already fetched in that chunk now stay tagged and
cached instead of being discarded with the chunk. Mac test if he
wants it: `./run.sh flowPreview` with AI on and uncached songs in
the pool, and watch the lines land during the fetch. Tests: 965
pass here (956 baseline + 9 new in tests/test_ai_tag_progress.py,
including a fake-`fm` snapshot proving the first batch's lines are
out before the second batch is even called, and a flush-per-line
check on the default stderr sink). A mutation check buffering the
lines instead of emitting them fails 8 of the 9 new tests. Only
ai_tags.py, cli.py, the new test file, and the docs changed; no
bridge, run.sh, flow, or installer file, so nothing here is
untested-on-Mac bridge code, though the live lines themselves
still want one real Mac Flow run to eyeball.

EXPERIMENTAL 2026-12-12: Flow gets a polish pass after the greedy
walk (not stable, not installed anywhere, on top of the v3.5 stable
tree plus exp-2026-12-06.1 and the unpublished 2026-12-11
time-aware arc). The walk picks each slot without knowing what
later slots need, so a finished order can hold a nearby swap that
is plainly better. After the walk, interior pairs within 6
positions are tried as swaps and kept only when they strictly
lower the order's total cost: arc miss, directional, genre, year,
flat repeat, mood, artist/album spacing, and energy jumps past 15
between neighbours (2 per extra point). The opener and closer
never move, and no swap may create a back-to-back artist or album
repeat the walk did not leave. Charging the jump term during the
walk instead was measured and rejected: on a bimodal pool it
bought almost no smoothness and cost real arc accuracy (RMS 8.8
to 10.6). The polish pass on synthetic pools (30 seeds, 50
picked): a small 60-song pool's jumps over 20 fell 1.27 to 0.43
per run and arc RMS 6.59 to 6.47; bimodal jumps 2.40 to 2.07,
RMS 8.90 to 8.78; a dense pool's RMS moved 2.11 to 2.12 with
genre cost unchanged. Nothing new to configure. Mac test if he
wants it: `./run.sh flowPreview` and read the arc chart; the
order itself is the change. Tests: 956 pass here (949 baseline +
7 new in tests/test_flow_polish.py, plus 4 older pinned orders
updated where polish found a better interior order). A mutation
check (polish window 0) fails 2 of the new tests. Only flow.py
and tests changed in this build; no bridge, run.sh, daily.sh, or
installer file.

EXPERIMENTAL 2026-12-11: the Flow arc follows listening time, not
song count (not stable, not installed anywhere, on top of the v3.5
stable tree plus exp-2026-12-06.1). The arc used to peak at song
33 of 50 no matter how long the songs run, so a set with long
openers peaked late in listening time and a set of short openers
peaked early. When at least 80% of the Flow pool carries a usable
duration (the dump already writes duration_ms), the walk now aims
each slot at the shape's target for the fraction of the runtime
already played, estimating the runtime as elapsed time plus one
pool-median duration per remaining slot so the estimate corrects
itself as picks land and the arc always completes on the last
song. A picked song's duration is capped to [median/3, 3x median]
so one interlude or one 20-minute track cannot skew the clock, and
an unknown duration counts as the median. Below 80% coverage the
walk is the old count-based one exactly, and every shape (arc,
rise, fall, wave) works by time the same way. `flow` and
`flowPreview` also print a "Flow runtime: about Xh YYm of music"
line under the arc chart when at least 80% of the ordered songs
carry durations, saying how many were known; a song without one
is estimated at the median. Measured here on a synthetic pool
where calm songs run 6 minutes and hot songs 2: the peak moved
from 0.64 to 0.67 of the runtime and the time-weighted distance
from the ideal arc roughly halved; short openers and random
durations improved the same way. Mac test if he wants it:
`./run.sh flowPreview` and read the runtime line under the chart.
Tests: 949 pass here (929 baseline + 20 new in
tests/test_flow_time_arc.py). Mutation checks: disabling the
clock fails 7 of the new tests, removing the duration cap fails
the huge-track test. Nothing else in this build changes: only
flow.py, cli.py, and the tests were touched, no bridge, run.sh,
daily.sh, or installer file.

EXPERIMENTAL 2026-12-06: flowPreview draws the energy arc, not just
its numbers (not stable, not installed anywhere, on top of the v3.5
stable tree plus exp-2026-12-03.2). The one-line "Flow arc: N songs,
energies lo..hi, starts X, peaks Y at #P, ends Z." summary tells him
the numbers, but a flat first page still hid the shape of the whole
order. Both `flow` and `flowPreview` now print an ASCII chart under
that line: one marker per position bucket, top row highest energy,
40 columns wide and 8 rows tall, so the rise and fall is visible at
a glance. Songs sharing a column (a long order in a narrow chart)
show their highest energy, so a peak is never hidden by bucketing,
and a flat order draws one horizontal line on the middle row. It
changes nothing: it only describes an order already computed, and
`--quiet` still prints nothing. Mac test if he wants it:
`./run.sh flowPreview` and read the chart under the summary line.
Tests: 929 pass here (919 baseline + 10 new in
tests/test_flow_arc_chart.py, covering the shape, flat and single
song orders, bucketed peaks, dimensions, the CLI output, and the
chart drawn from prepare_flow's own energies; the two older
flowPreview arc tests now pin the chart as the tail of the output).
A mutation check flipping the bucket peak to its lowest song fails
both bucket tests. Nothing else in this build changes: only flow.py,
cli.py, and the tests were touched, no bridge, run.sh, daily.sh, or
installer file.

EXPERIMENTAL 2026-12-04: the post-daily iCloud sync progress bar
(not stable, not installed anywhere, on top of the v3.5 stable tree
plus exp-2026-12-03.1 and the 2026-12-04 song overviews, daily
self-heal and HTML Options page). Spencer asked for it 2026-12-03:
after the daily run finishes, show when the library is fully
synced, because iCloud sync takes a while and using Apple Music on
his phone meanwhile dupes everything. When the daily run finishes
applying changes, run.sh now polls the Music app and shows a live
terminal progress bar until every track has left the
waiting/uploading cloud states, then prints "library fully synced,
safe to use your phone" and sends that as a notification. A new
read-only AppleScript (bridge/sync-status.applescript) counts the
tracks still waiting/uploading and prints one JSON object; the
Python side (seter_shuffle/sync_progress.py) polls it every 10
seconds, caps the wait at 15 minutes, and then waits one short
settle window (90 seconds, still polling) before declaring the
library synced, because Music exposes no "sync in progress" flag
and playlist order has no direct sync signal. If iCloud Music
Library looks off, it says so once and skips the bar; if sync
stalls past the cap, it reports the partial state instead of
hanging; if the daily run changed nothing, a single line is
printed instead of a bar. The bar can never break the daily run:
the lock is released first, the bar call is guarded, and on any
error it logs and prints a plain status line. `./run.sh
sync-status` (main menu choice 11) prints the same one-shot
status without waiting, and SETER_NO_SYNC_BAR=1 skips the bar
after a daily run. Nothing else in this build changes: only
bridge/sync-status.applescript (new), seter_shuffle/sync_progress.py
(new), run.sh, tests/test_sync_progress.py (new),
tests/test_sync_bar.py (new), tests/test_run_lock.py and
tests/test_shuffle_preview.py (lock-list pins updated), and the docs
were touched. Mac spot check if he wants it: install the build,
run `./run.sh sync-status`, run a daily, watch the bar, and confirm
the "safe to use your phone" line appears. The AppleScript is
UNVERIFIED ON A MAC until he runs it; the Python polling and bar
logic has real unit tests with a mocked bridge, 929 tests pass here.

EXPERIMENTAL 2026-12-04: the Options page, the same 19 settings as
the terminal Options submenu as an HTML page with real buttons,
toggles, dropdowns and number inputs (not stable, not installed
anywhere, on top of the v3.5 stable tree plus exp-2026-12-03.1 and
the 2026-12-04 song overviews and daily self-heal). Spencer asked
for it 2026-12-03: the numbered terminal menu is hard to read, so
make the Options section clearer, maybe with actual buttons.
`./run.sh options-page [port]` (main menu choice 10) starts a small
standard-library-only server on 127.0.0.1 (default port 8901, next
free port if busy), prints the URL and opens it in his browser; the
server stops with Ctrl-C. The page groups the settings (AI + Flow /
Shuffle / Rediscover / Dedupe + probes) with a plain one-line
description next to every control, and changes save as they are
made. The page never reads or writes a settings file itself: it
reads through `./run.sh options-state` (all 19 settings as one JSON
object) and writes through `./run.sh options-set <key> <value>`,
which use the same getters, validators and setters as the menu, so
the page and the menu always agree and nothing changes semantics;
the terminal Options menu is untouched. An env var set before the
process started still wins: the setting shows as locked on the page
and a change is refused, exactly like the menu. The server scrubs
every SETER_* option var from the environment it hands to run.sh
children (run.sh exports file values into its children's env) and
re-adds only the user's real overrides, so a file value never
masquerades as an override. The playlist rows use the Music playlist
list when available and fall back to typed names. No internet, no
extra dependencies. Mac spot check if he wants it: open the page,
flip a toggle, confirm the menu shows the same value, and confirm
an env-locked setting shows locked when a SETER_* var is set.
Fixed along the way: the song-overviews toggle (menu choice 19 and
options-set) could never work in a real run.sh invocation, because
options_overviews_env_set checked the VALUE of SETER_AI_OVERVIEWS
and load_persisted_options always exports it (0/1) from the marker
file; it now checks the OPTIONS_AI_OVERVIEWS_ENV_SET marker, like
the other 18 settings. Nothing else in this build changes: only
seter_shuffle/options_page.py (new), run.sh,
tests/test_options_page.py (new), tests/test_run_lock.py and
tests/test_shuffle_preview.py (lock-list pins updated), and the docs
were touched.

EXPERIMENTAL 2026-12-04: song overviews for the AI tagger, so it
judges energy and mood from what a song sounds like instead of
guessing from a bare title (not stable, not installed anywhere,
on top of the v3.5 stable tree plus exp-2026-12-03.1). Spencer
asked for it 2026-12-03: the on-device model cannot search the
web, so give it a .txt per song with a brief overview from an
online source. `./run.sh fetch-overviews [limit]` (menu choice 9)
fetches them from Wikipedia's REST summary API plus MusicBrainz
genre tags, both key-free, into the AI state dir's song-overviews/,
one file per artist - title slug, only for songs with no cached
.txt; `--limit N` backfills in chunks. Each file is vibe-first:
Sounds like (genre tags), then a Vibe section trimmed to the
sentences that describe sound, mood, energy and tempo, then one
brief Facts line (album, year) and the source URL. A song article
is used when one exists, else the artist's article (marked as
such); a page that is not the song (a colour, a film) is rejected
and the song is skipped, never given a wrong overview. When AI
tagging runs, a track with an overview gets its vibe notes in the
tagging prompt as Flow-sequencing context, and its tag signature
covers the overview text, so a song is re-tagged when its overview
appears or changes; a song without one tags exactly as before, and
the prompt version bumped to 3, retiring v2 tags. Overviews are on
by default and toggleable: Settings.ai_overviews, --ai-overviews /
--no-ai-overviews, SETER_AI_OVERVIEWS, and menu Options choice 19
(saved as the ai-overviews-off marker file). Offline, rate-limited,
or article-less fetches skip that song and move on; fetching never
touches a playlist. Mac spot check if he wants it: `./run.sh
fetch-overviews 5`, read one .txt, then `./run.sh flowPreview`
with AI on and check the tags land. Still unproven on a Mac until
a real fetch and a real Flow run through it. Nothing else in this
build changes: only song_overviews.py (new), ai_tags.py,
settings.py, cli.py, run.sh, three test files (one new, two
updated), and the docs were touched, no bridge, rediscover,
shuffle, flow, or installer file.

EXPERIMENTAL 2026-12-04: the daily run heals its own schedule, so
a dropped launchd job repairs itself instead of silently never
firing again (not stable, not installed anywhere, on top of the
v3.5 stable tree plus exp-2026-12-03.1 and the 2026-12-04 song
overviews). The 8am job fired Nov 2, 4 and 7 2026, then never
again, while the plist sat there looking fine; Spencer said he
always runs it manually. Now every interactive manual run.sh
invocation checks `launchctl list` for com.seter.python.daily,
and if the plist exists but the job is not loaded, run.sh reloads
it (same bootout then bootstrap/load sequence setup-python.sh
uses) and verifies, logging the repair to run.log. Fail-soft: the
check logs nothing when the job is loaded, logs to the file only
(never stdout), and can never break the run that follows. It
skips when stdin is not a terminal (launchd, scripts, pipes), when
a locked parent holds the run, when launchctl or the plist is
missing, and for daily-status, which stays read-only;
SETER_NO_DAILY_SELFHEAL=1 opts out. It never touches the v2.6 job
com.seter.daily or any other job. Mac spot check if he wants it:
install the build, run `./run.sh daily-status`, boot the job out
by hand, run anything in run.sh, and check daily-status again.
Still unproven on a Mac until a real dropped job is repaired by a
manual run. Nothing else in this build changes: only run.sh, one
new test file, and the docs were touched.

EXPERIMENTAL 2026-12-03.1: Flow skips songs played in the last N days,
so a Flow set is fresh instead of a replay of what he just heard
(not stable, not installed anywhere, on top of the v3.5 stable
tree plus exp-2026-12-02.1). Flow used to pick from every eligible
song, so a run could replay songs played that morning. It now takes
a skip-recent window: `flow_skip_recent_days` in Settings (default
0 = off, the old behaviour), `--flow-skip-recent-days` on the CLI,
SETER_FLOW_SKIP_RECENT_DAYS in the environment, and menu Options
choice 18 (0-90 days, 0 = off), saved in the flow-skip-recent-days
file under the settings dir. With 7 set, a song played 0-6 days ago
is left out, one played exactly 7 days ago is in, and a song with no
played date is never skipped; a played date in the future counts as
played today. When the skip would leave nothing eligible, Flow falls
back to the full eligible set with a warning instead of failing the
run, so a small library where everything was played yesterday still
gets a Flow set. Measured here on a 6-song pool (played 0, 1, 6, 7,
30 days ago, plus never played): skip 7 leaves exactly the 7-day,
30-day, and never-played songs. The skip is a filter, not a score:
the survivors keep their energies and walk order. Mac spot check if
he wants it: Options 18 to 7, then `./run.sh flowPreview` and check
nothing played this week shows up; the preview changes nothing.
Still unproven on a Mac until a real Flow runs through it. Nothing
else in this build changes: only flow.py, settings.py, cli.py,
run.sh, two test files (one new, one updated), and the docs were
touched, no bridge, rediscover, shuffle, or installer file.

EXPERIMENTAL 2026-12-02.1: Flow arc shapes, so Flow can climb,
wind down, or peak twice instead of only rising then falling
(not stable, not installed anywhere, on top of the v3.5 stable
tree plus exp-2026-12-01.1). Flow used to aim at one fixed arc
(45..90..40, rising for the first two thirds, then falling). It
now takes a shape: arc (the original, still the default), rise (a
steady 40..90 climb, for getting going), fall (a steady 90..40
wind-down, for evenings), or wave (two peaks, 45..90..55..90..40).
Pick it in the menu (Options choice 17 cycles arc, rise, fall,
wave and saves it in the flow-shape file), with `--flow-shape
rise`, or with SETER_FLOW_SHAPE=rise; the flag wins over env,
env wins over the file, and anything unknown reads as arc, so a
bad setting can never break Flow. The direction penalty, the
stranded-song rule, the relative arc rescale, the stratified
pool, and the AI blending all follow the chosen shape's targets,
because they all read the same target function. Measured here on
a graded pool (energies 40..90 in steps of 5): the rise order
climbs 40, 45, 50, 55, 65, 70, 75, 80, 90, the fall order
descends 90, 85, 80, 75, 65, 60, 55, 50, 40, and the wave order
peaks twice (45, 65, 90, 75, 55, 70, 85, 60, 40). End to end on a
30-track banded library (10 cold at 33, 10 mid at 63, 10 hot at
93): rise starts at 33 and ends at 93, fall starts at 93 and
ends at 33, and each shape tracks its own targets better than
the other shapes' targets. The default arc is unchanged: the old
arc pins (45 at slot 1 of 9, 90 at slot 6, 40 at slot 9) still
hold, and a run with no shape set is identical to an arc run.
Mac spot check if he wants it: Options 17 to rise, then
`./run.sh flowPreview` and watch the energies climb instead of
rise-then-fall; nothing is applied by the preview. Still
unproven on a Mac until a real Flow runs through it. Nothing
else in this build changes: only flow.py, settings.py, cli.py,
run.sh, three test files (one new, two updated), and the docs
were touched, no bridge, rediscover, shuffle, or installer file.

EXPERIMENTAL 2026-12-01.1: Rediscover's skip penalty is halved, so one
skip no longer costs half a song's weight (not stable, not installed
anywhere, on top of the v3.5 stable tree plus exp-2026-11-30.1).
Rediscover's weight used to divide by (1 + skips), so one skip halved a
song's weight and two skips cut it to a third, on top of whatever
favorited/rating boosts the song had earned. One skip is often an
accidental tap or a mood skip, and genuinely skip-heavy songs are
already excluded by eligibility (3+ skips AND more skips than plays),
so the divisor only has to rank the songs that survive that cut. The
divisor is now (1 + skips / 2): one skip costs a third of the weight
instead of half, two skips cost half instead of two thirds, and the
penalty still grows with every skip. Measured here before the fix, in a
50/50 pool of never-skipped vs skipped songs (all played 5 times,
equally forgotten, 30 picks, 20 seeds): once-skipped songs took 207 of
600 picks (34.5%), twice-skipped 167 of 600 (27.8%). After the fix the
same pools give 251 of 600 (41.8%) and 207 of 600 (34.5%). There is
nothing new to configure: the divisor is fixed, eligibility is
unchanged, and skip-heavy songs are still excluded. Mac spot check if
he wants it: run the tests inside the unzipped experimental tree
(`python3 -m unittest discover -s tests -q`), which prints only and
changes nothing; do not run `./run.sh rediscover` on a real playlist to
see it, that rebuilds the playlist. Still unproven on a Mac until a
real Rediscover runs through it. Nothing else in this build changes:
only rediscover.py, two test files (one new, one updated pin), and the
docs were touched, no bridge, run.sh, cli.py, shuffle, flow, or
installer file.

EXPERIMENTAL 2026-11-30.1: Flow's pool draw is stratified by energy,
so the arc rises and falls even when hot or cold songs are rare
(not stable, not installed anywhere, on top of the v3.5 stable tree
plus exp-2026-11-29.1). When a library holds more songs than the
Flow pool cap (default 400), the pool used to be a uniform random
draw, so in a library that is mostly mid-energy songs the pool could
hold too few hot or cold songs for the arc to work with. Measured
here before the fix, a 10,000-song library that is 98% mid-energy
came back peaking at 63 instead of 90 and ending at 63 instead of
33 on the worst of 30 seeds. The pool is now drawn with an equal
share from each of four energy bands (cold, low, mid, hot); a band
with fewer songs than its share gives up the leftover slots, which
are filled by a uniform draw over the rest, so the pool still
reaches its size. After the fix the same library peaks at 93 and
ends at 33 on every seed, and a balanced library is unchanged (same
arc fit). There is nothing new to configure: the bands are fixed,
the pool cap setting is unchanged, and a pool under the cap is
still taken whole. Mac spot check if he wants it: run the tests
inside the unzipped experimental tree (`python3 -m unittest
discover -s tests -q`), which prints only and changes nothing; do
not run `./run.sh flow` on a real playlist to see it, that rebuilds
the playlist. Still unproven on a Mac until a real Flow runs
through it. Nothing else in this build changes: only flow.py, one
new test file, and the docs were touched, no bridge, run.sh,
cli.py, rediscover, shuffle, or installer file.

EXPERIMENTAL 2026-11-29.1: Shuffle spreads albums apart, not just artists
(not stable, not installed anywhere, on top of the v3.5 stable tree
plus exp-2026-11-28.1). Flow got album spacing on 2026-11-27, but
shuffle's repair pass was still artist-only: a soundtrack or
compilation has a different artist on nearly every track, so three
songs from the same album could land adjacent even though no artist
repeated. Measured here before the fix, a 100-song shuffle with 30
tracks from one soundtrack left 14.05 same-album clashes per run,
essentially the pure-random level (15.06), while artist clashes
were 0. The repair pass now treats a repeated album within the
spacing window as a clash too, repaired by the same swaps: a swap
partner is skipped only when swapping it cannot change either clash
count (same artist AND same album), and the local clash measure
counts artist and album clashes separately, so a swap that fixes an
album clash while an artist clash stays still counts as progress.
After the fix the same pool leaves 2.40 album clashes per run
(worst 5), and Rediscover picks improve the same way (5.00 to 1.55
per run). The leftovers are true local minima: no single swap
strictly reduces the clash count, verified by an exhaustive check,
so the pass stays best effort exactly like the artist repair.
Rediscover's final ordering gets the same spacing, since it uses
the same repair pass. The shuffle summary line now reports both
counts ("0 same-artist clashes ... , 0 same-album clashes ...").
The album key folds case and whitespace, so "Greatest Hits" and
"greatest  hits" count as one album, and a blank album never
counts, so untagged tracks are never spaced apart. There is nothing
new to configure: album spacing shares the artist-spacing window
(default 2). Mac spot check if he wants it: run the tests inside
the unzipped experimental tree (`python3 -m unittest discover -s
tests -q`), which prints only and changes nothing; do not run
`./run.sh shuffle` on a real playlist to see it, that rebuilds
the playlist. Still unproven on a Mac until a real shuffle runs
through it. Nothing else in this build changes: only shuffle.py,
artists.py (album_key moved there so both Flow and shuffle use
one definition), flow.py (same import), rediscover.py, two updated
test pins, one new test file, and the docs were touched, no bridge,
run.sh, cli.py, or installer file.

EXPERIMENTAL 2026-11-28.1: `shuffle-preview` prints the would-be
shuffle order, changes nothing (not stable, not installed
anywhere, on top of the v3.5 stable tree plus exp-2026-11-27.1).
Flow and Rediscover both had preview commands; shuffle did not,
so the only way to see what a shuffle looks like was to apply it
and rebuild the playlist (the README even said so: "there is no
preview-only shuffle command"). `./run.sh shuffle-preview
[playlist] [size]` runs the same compute as shuffle (same
Fisher-Yates draw, same artist spacing, same 100/250/500/1000/all
size cap) and prints the first 25 songs plus the full-list
spacing summary, but it never probes a mapping, never takes the
run lock (so it runs while a build holds the lock), and never
applies. A sized in-place preview is allowed (it only prints the
first N), unlike a sized in-place shuffle, which still refuses
because it would drop songs. The order is a fresh random draw, so
a preview shows what a shuffle looks like, not the exact order a
later shuffle will apply, the same convention as flowPreview and
rediscover-preview; with the same --seed the preview and shuffle
produce the identical order. Mac spot check if he wants it:
`./run.sh shuffle-preview` prints the order and the spacing
summary and changes nothing; do not run `./run.sh shuffle` on a
real playlist to see it, that rebuilds the playlist. Still
unproven on a Mac until a real preview runs through it. Nothing
else in this build changes: only cli.py, run.sh, one new test
file, one updated test pin, and the docs were touched, no bridge,
flow, rediscover, dedupe, or installer file.

EXPERIMENTAL 2026-11-27.1: Flow spaces albums apart, not just artists
(not stable, not installed anywhere, on top of the v3.5 stable
tree plus the unpublished 2026-11-26 staging: the daily.sh
shortcut with AI always on for daily, organized previous
versions, daily-status, the installer launchd check, and the
run.sh backups list). Artist spacing could not see albums: a
soundtrack or compilation has a different artist on nearly every
track, so Flow could play three songs from the same album in a
row, they share genre, era, and energy, so they cluster even
though no artist repeats. A track whose album appeared within
the last artist-spacing picks now costs the same 1000 as a
repeated artist, so album spacing wins over vibe and over the
stranded rule, best effort like artist spacing: when every song
left shares the album, all of them pay the same penalty and the
order is unchanged. The album key folds case and whitespace, so
"Greatest Hits" and "greatest  hits" count as one album, and a
blank album never counts, so untagged tracks are never spaced
apart. There is nothing new to configure: album spacing shares
the artist-spacing window (default 2). Shuffle is unchanged.
Mac spot check if he wants it: run the tests inside the unzipped
experimental tree (`python3 -m unittest discover -s tests -q`),
which prints only and changes nothing; do not run `./run.sh flow`
on a real playlist to see it, that rebuilds the Flow playlist.
Still unproven on a Mac until a real Flow runs through it.
Nothing else in this build changes: only flow.py, settings.py
(one comment), one new test file, and the docs were touched, no
bridge, run.sh, cli.py, or installer file.

EXPERIMENTAL 2026-11-21.2: a failed apply now names a flipped mapping
(not stable, not installed anywhere, on top of the v3.5 stable
tree). When a build fails verification and the playlist landed in
the exact reverse of the desired order, the error now says so and
names ./run.sh selfprobe for the target: that pattern is the
signature of a flipped recorded mapping (the 2026-11-20 18:40 Flow
failure, built under "forward", landed exactly reversed). Nothing
else changes: no retry, no flip, the playlist is still restored
from backup and the run still exits non-zero, and a read that
fails leaves the diagnosis off with the generic error standing.
The bridge change is reviewed here, not executed: this machine
has no osascript or Music app, so it stays unproven on a Mac
until a real failed apply shows the new message. Nothing else in
this build changes: only bridge/apply-order.applescript, one test
file, and the docs were touched. Version stays 3.5.

EXPERIMENTAL 2026-11-20.5: Flow source pool and target playlist are configurable
(not stable, not installed anywhere, on top of the 2026-11-20.4
experimental staging). Flow used to always read the whole library
and write "SeTeR Flow". Now the pool and the target are settings:
menu Options (choice 8) entries 6) Set Flow source playlist and
7) Set Flow target playlist, backed by the flow-source-playlist
and flow-target-playlist files under ~/Documents/SeTeRShuffle
(the same settings dir as ai-enabled and probe-max-age-hours),
or the SETER_FLOW_SOURCE / SETER_FLOW_TARGET env vars, which win
over the files. Defaults are unchanged: whole library into
"SeTeR Flow". The source is picked from the numbered playlist
list, with whole Library as an explicit choice (typing "library"
does the same); the target is picked the same way. An empty name
is rejected and the old value kept. The daily run reads the same
files, so daily and menu agree, and its dry-run line names the
configured source and target. Safety is unchanged: a flow order
is unique by construction, the CLI refuses a doubled pool dump
before any apply, and the bridge's duplicate allowance is forced
to 0 for flow, so a doubled source playlist cannot loosen the
check. Still unproven on a Mac until a real Flow runs through it.
Nothing else in this build changes: only run.sh, daily.sh, three
test files, and the docs were touched, no bridge, cli.py, or
installer file.

EXPERIMENTAL 2026-11-20.6: full Options page + colored menu banner
(not stable, not installed anywhere, on top of the 2026-11-20.5
experimental staging). The Options submenu (menu choice 8) now
lists everything he might want to change, grouped with current
values, 19 entries, 0 back: AI tagging, song overviews for AI
(default on, entry 19 toggles them), AI blend (0.0-1.0,
default 0.6), AI mood cost (0-10, default 4), Flow size (10-200
songs, default 50), Flow pool (0-1000, default 400, 0 = no cap),
Flow shape (arc/rise/fall/wave, default arc, entry 17 cycles
them), Flow skip recent (0-90 days, default 0 = off, entry 18),
Flow source and target playlists (now entries 6 and 7), artist
spacing (1-5, default 2), split collabs, "feat." counts as same
artist (default on), Rediscover size (5-500, default 30), max per
artist (0-10, default 3, 0 = no limit), cooldown (0-90 days,
default 14, 0 = off), stale after (7-365 days, default 60),
probe max age, dedupe match (song/id, default song). Every
setting is a small file under ~/Documents/SeTeRShuffle (same dir
as ai-enabled) or its SETER_* env var, which wins over the file;
the menu says so instead of pretending a change took effect.
The CLI reads the same env vars itself, so menu, direct
commands, and the daily run agree; explicit CLI flags still win
over env. Bad menu input prints a plain message and keeps the
old value. The main menu got a banner: Spencer's own ASCII art,
his "SeTeR" block in bold cyan and his "SHUFFLE" block in bold
italic magenta, then a dim "v3.5" line; colors
appear only when stdout is a terminal, so piped output stays
byte-identical.
Deliberately left out: rediscover percent, the 500-song
Rediscover max cap, AI batch size, AI time budget, preview count.
Nothing else in this build changes: only run.sh, cli.py, three
test files, and the docs were touched, no bridge or installer
file. Still unproven on a Mac until a real menu run shows the
banner and a real Options change lands.

EXPERIMENTAL 2026-11-20: Claude's v3.0.11 candidate merged into the experimental line
(not stable, not installed anywhere, on top of the 2026-11-19
experimental staging). What it adds: a real time-skew fix (the
dump writes local wall-clock time labelled Z, so every age was off
by 7-8 hours; "now" is now measured in the same frame), a
single-run lock for run.sh and daily.sh (a second run is refused
with exit 3 instead of interleaving with the first), an optional
probe cadence (SETER_PROBE_MAX_AGE_HOURS skips a self-probe while
the mapping is fresh), optional AI tagging for Flow through macOS
`fm` (off by default; on-device, fail-soft, cached), an optional
--split-collabs artist rule (off by default), and local-date
Rediscover history. Three of its fixes already existed in the
experimental line (artist case keys, artist-key whitespace trim,
Rediscover weight-ordered fill); the merge keeps the stricter
implementation of each (NFKC + casefold comparison keys, the
weight-ordered fill pinned by the experimental fill test). Version
is 3.5 throughout, so an install stamps itself 3.5, not
3.0.10. Nothing here has run on a Mac yet: the lock, the probe
cadence, and the `fm` self-test are all unproven on real hardware,
and the AI path needs `sudo fm license` once before first use.

EXPERIMENTAL 2026-11-19: Shuffle repair scans for a fixing swap when random tries miss it
(not stable, not installed anywhere, on top of the 2026-11-18
experimental staging). The repair pass fixes a same-artist clash by
swapping the clashing song with a random partner, but with 30 tries
over a big list a rare good partner is usually never drawn, so the
pass gave up on clashes a single swap would have fixed: one artist
on 45 of 100 songs left 1.60 clashes on average. When the random
tries fail now, the pass scans partners in order and takes the first
swap that reduces the local clash count, on its own 5,000-evaluation
budget so it cannot starve later clashes: that pool comes back 1.12
average (zero-clash runs 9 to 15 of 40), and a 846-song pool with one
artist on 300 comes back 77.1 to 74.8. Same-artist partners are still
skipped, the output is still a permutation of the same songs, and the
pass is still best effort. Mac spot check if he wants it: run the
tests inside the unzipped experimental tree (`python3 -m unittest
discover -s tests -q`), which prints only and changes nothing; do not
run `./run.sh shuffle` on a real playlist to see it, that rebuilds
the playlist. Still unproven on a Mac until a real shuffle runs
through it. Nothing else in this build changes: only shuffle.py, one
new test file, and one updated expectation in
test_spread_same_key_skip.py were touched, no bridge, run.sh,
daily.sh, cli.py, or installer file.

EXPERIMENTAL 2026-11-18: Rediscover's never-played songs start at the played-song base
(not stable, not installed anywhere, on top of the 2026-11-17
experimental staging). A never-played song added long ago is the most
forgotten song possible, but the old 0.4 base capped it at 2.0 against
a 10-play song's 30.0, a 15:1 ratio no amount of forgottenness could
close: in an even 50/50 pool never-played songs took 47 of 600 picks
(7.8%) over 20 seeds. The base is now 1.0, the same base every played
song starts from, so the plays tier (not a 60% unplayed discount) is
what separates played from unplayed: a never-played song tops out at
5.0, still below a once-played song's 7.5 at the same forgottenness.
Measured live here after the change: the same even pools come back
105 of 600 (17.5%) against 10-play songs and 251 of 600 (41.8%)
against once-played songs. No eligibility, history, cap, or ordering
rule changes, and favorited/rated/skip boosts still multiply the base
exactly as before. Mac spot check if he wants it: run the tests
inside the unzipped experimental tree (`python3 -m unittest discover
-s tests -q`), which prints only and changes nothing; do not run
`./run.sh rediscover` on a real playlist to see it, that rebuilds the
Rediscover playlist and records history. Still unproven on a Mac until
a real Rediscover runs through it. Nothing else in this build changes:
only rediscover.py, one new test file, and one updated expectation in
test_core.py were touched, no bridge, run.sh, daily.sh, cli.py, or
installer file.

EXPERIMENTAL 2026-11-17: Flow's greedy walk stops stranding hot songs at the end
(not stable, not installed anywhere, on top of the 2026-11-16
experimental staging). On the fall the walk could spend a slot on a
cold song that fits a later target perfectly, leaving a hot song with
no target left to land on, so the playlist ended on that hot song
after the cold tail: a 7-song pool [40, 44, 56, 69, 72, 87, 91] came
back [44, 56, 72, 91, 69, 40, 87], ending on the 87. The walk now
checks each slot for a stranded song, one that fits this slot clearly
better than any later slot and fits no later slot well (best later
fit at least 20 off, and at least 10 worse than its fit now), and
picks it now, so the fall keeps falling. Over 2,000 random pools the
rule improves the total arc error in 445 pools, worsens it in none,
and cuts playlists ending 20+ hotter than they start from 811 to
488 (the rest have no cold tail at all). Dense pools are untouched,
artist spacing still beats it, and it uses the rescaled targets under
the relative arc too. Mac spot check if he wants it: run the tests
inside the unzipped experimental tree (`python3 -m unittest discover
-s tests -q`), which prints only and changes nothing; do not run
`./run.sh flow` on a real playlist to see it, that rebuilds the Flow
playlist. Still unproven on a Mac until a real Flow runs through it.
Nothing else in this build changes: only flow.py, one new test file,
and one updated expectation in the relative-arc test were touched, no
bridge, run.sh, daily.sh, cli.py, or installer file.

EXPERIMENTAL 2026-11-16: Rediscover's last-resort fill takes the highest-weight songs left
(not stable, not installed anywhere, on top of the 2026-11-15
experimental staging). When the staged sampling passes cannot fill the
Rediscover target, the fill took the front of the candidate list in
library order, so a weak song sitting early in the dump could take a
slot over a stronger song sitting later. Verified live here with a
rigged draw stream that starves sampling: a 6-song pool with weights
rising down the library order came back with the 7.5-weight song
instead of the 20-weight one. The fill now takes the highest-weight
unpicked candidates, ties keeping library order, so an equal-weight
pool fills exactly as before; the sampling passes are untouched. Mac
spot check if he wants it: run the tests inside the unzipped
experimental tree (`python3 -m unittest discover -s tests -q`), which
prints only and changes nothing; do not run `./run.sh rediscover` on a
real playlist to see it, that rebuilds the Rediscover playlist and
records history. Still unproven on a Mac until a real Rediscover runs
through it. Nothing else in this build changes: only rediscover.py,
one new test file, and one docstring line in the staged-relaxation
test were touched, no bridge, run.sh, daily.sh, cli.py, or installer
file.

EXPERIMENTAL 2026-11-15: `record-history` prints a confirmation
(not stable, not installed anywhere, on top of the 2026-11-14
experimental staging). Every other daily step leaves a trace in the
run log, but record-history appended the picked IDs to the cooldown
history file and printed nothing, so the log had no visible proof the
cooldown was recorded after a successful Rediscover apply, and an empty
IDs file passed through just as silently. It now prints one line:
"History recorded: N IDs appended to <history file> (cooldown 14
days).", with honest variants for an empty IDs file and for a cooldown
under 1 day. It is print-only, the history rule and file content are
unchanged, and run.sh already tees this step's stdout into the run log.
Mac spot check if he wants it: run the tests inside the unzipped
experimental tree (`python3 -m unittest discover -s tests -q`), which
prints only and changes nothing; do not run `./run.sh rediscover` on a
real playlist to see it, that rebuilds the Rediscover playlist and
records history. Still unproven on a Mac until a real Rediscover runs
through it. Nothing else in this build changes: only cli.py,
rediscover.py (now returns the appended count), and one new test file
were touched, no bridge, run.sh, daily.sh, or installer file.

EXPERIMENTAL 2026-11-14: the real `rediscover` command prints the pick summary
(not stable, not installed anywhere, on top of the 2026-11-13
experimental staging). rediscover-preview has printed the "Rediscover picks:
N songs, X never played, Y favorited, Z rated 4-5 stars, forgotten A..B days,
max C per artist." line since 2026-11-07, but the real `rediscover` command
printed only the first 25 picks, so the daily run log hid what the applied
picks were actually made of: how much was never played, how much was
favorited or highly rated, how long the picks were forgotten, and whether one
artist dominates the list. It now prints the same line after the preview list,
inside the existing non-quiet output. It is print-only, describes picks
already computed, and changes no playlist and no file; --quiet still prints
nothing. Mac spot check if he wants it: run the tests inside the unzipped
experimental tree (`python3 -m unittest discover -s tests -q`), which prints
only and changes nothing; do not run `./run.sh rediscover` on a real playlist
to see it, that rebuilds the Rediscover playlist and records history. Still
unproven on a Mac until a real Rediscover runs through it. Nothing else in
this build changes: only cli.py, rediscover.py (docstring), and one existing
test file were touched, no bridge, run.sh, daily.sh, or installer file.

EXPERIMENTAL 2026-11-13: the real `flow` command prints the arc summary
(not stable, not installed anywhere, on top of the 2026-11-12
experimental staging). flowPreview has printed the "Flow arc: N songs,
energies lo..hi, starts A, peaks P at #K, ends B." line since 2026-11-02,
but the real `flow` command printed only the first 25 songs, so the daily
run log hid whether the applied order actually rose and fell: a flat first
page, or a pool that cannot fall after the peak, showed nothing about the
full order. It now prints the same line after the preview list, inside the
existing non-quiet output. It is print-only, describes an order already
computed, and changes no playlist and no file; --quiet still prints
nothing. Mac spot check if he wants it: run the tests inside the unzipped
experimental tree (`python3 -m unittest discover -s tests -q`), which
prints only and changes nothing; do not run `./run.sh flow` on a real
playlist to see it, that rebuilds the Flow playlist. Still unproven on a
Mac until a real Flow runs through it. Nothing else in this build changes:
only cli.py and one existing test file were touched, no bridge, run.sh,
daily.sh, or installer file.

EXPERIMENTAL 2026-11-12: shuffle prints a full-list spacing summary
(not stable, not installed anywhere, on top of the 2026-11-11
experimental staging). shuffle used to print only the first 25 songs,
so the first page hid whether the full order actually held its artist
spacing: the repair pass is best effort, and when one artist dominates
the list clashes remain with nothing in the output saying so. It now
prints one extra line after the preview list covering the whole order:
"Shuffle: N songs, X artists, C same-artist clashes within spacing S,
max M by one artist." The clash count uses the same rule the repair
pass uses, and the summary describes an order already computed, so it
changes no playlist and no file. Mac spot check if he wants it: run
the tests inside the unzipped experimental tree (`python3 -m unittest
discover -s tests -q`), which prints only and changes nothing; do not
run `./run.sh shuffle` on a real playlist to see it, that shuffles the
playlist. Still unproven on a Mac until a real shuffle runs through
it. Nothing else in this build changes: only shuffle.py, cli.py, and
one new test file were touched, no bridge, run.sh, daily.sh, or
installer file.

EXPERIMENTAL 2026-11-11: artist keys ignore leading/trailing
whitespace (not stable, not installed anywhere, on top of the
2026-11-10 experimental staging). Rips and taggers leave stray
spaces in artist metadata, and the 2026-11-03 case fix did not cover
them: "Drake" and "Drake " counted as different artists, so they
could land back-to-back in a shuffle or Flow and count separately
toward Rediscover's max-per-artist. The featuring truncation only
stripped the tail, so " Drake feat. X" kept its leading space, and a
whitespace-only artist ("   ") counted as a real artist instead of
never clashing like "" and None. artist_key now strips the raw
string up front and maps whitespace-only to "". Mac spot check if
he wants it: none needed, this is pure Python tested here, no Mac
run proves anything extra. Nothing else in this build changes: only
artists.py and one new test file were touched, no bridge, run.sh,
daily.sh, cli.py, or installer file.

EXPERIMENTAL 2026-11-10: in-memory dedupe validation accepts a
same-song order when given the kept set (not stable, not installed
anywhere, on top of the 2026-11-09 experimental staging). The safety
gate has two forms of the same dedupe rule, and they disagreed: the
file form recomputes the kept set from the dump, but the in-memory
form only saw IDs, so it demanded every unique ID exactly once and
refused a correct dedupe order whenever two IDs were the same song
stored twice. validate_order_text now takes an optional
dedupe_kept_ids (the kept set split_duplicates computes); with it,
the check matches the file form, and without it the old ID-level
rule stays and is documented. Mac spot check if he wants it: none
needed, this is pure Python tested here, no Mac run proves anything
extra. Nothing else in this build changes: only validate.py and one
new test file were touched, no bridge, run.sh, daily.sh, cli.py, or
installer file.

EXPERIMENTAL 2026-11-09: audit counts genre strings
case-insensitively (not stable, not installed anywhere, on top of
the 2026-11-08 experimental staging). The audit's top-genres list
exists so the next genre-map edit is driven by real data, but it
counted raw genre strings, so "Rock", "rock", and "ROCK" were three
genres: genre_distinct was inflated and one genre split across
three lines. Flow itself matches genres case-insensitively, so the
audit's counting contradicted how genres are actually used. Genre
strings are now grouped by their lowercased form, and the displayed
label keeps the first-seen casing so the list still reads as the
library wrote it. Mac spot check if he wants it: `./run.sh audit`
prints the report and changes nothing. Still unproven on a Mac
until he runs it on a real library dump. Nothing else in this build
changes: only audit.py and one new test file were touched, no
bridge, run.sh, daily.sh, cli.py, or installer file.

EXPERIMENTAL 2026-11-08: audit's Flow energy range now uses the real
clock (not stable, not installed anywhere, on top of the 2026-11-07
experimental staging). The audit's "Flow energies (eligible)" line
used to score every track clock-free, while Flow itself scores with
the real clock, so for a library with recently played or recently
added songs the audit's range was wrong by up to 5 points against
what flowPreview actually builds (a song played 5 days ago scores
56 in Flow but 53 in a clock-free audit). audit_library now takes
an optional reference time and the CLI passes the real clock, so
the audit's range is the range Flow builds; without a reference
time the old deterministic behaviour is unchanged, and the BPM
path never uses the clock either way. Mac spot check if he wants
it: `./run.sh audit` prints the report and changes nothing. Still
unproven on a Mac until he runs it on a real library dump. Nothing
else in this build changes: only audit.py, cli.py, and one new test
file were touched, no bridge, run.sh, daily.sh, or installer file.

EXPERIMENTAL 2026-11-07: rediscover-preview prints a full-list pick
summary (not stable, not installed anywhere, on top of the
2026-11-06 experimental staging). rediscover-preview used to print
only the first 25 picks, so the first page hid what the full list is
actually made of. It now prints one extra line after the preview list
covering the whole pick list: "Rediscover picks: N songs, X never
played, Y favorited, Z rated 4-5 stars, forgotten A..B days, max C
per artist." The forgotten range is left out when no pick has a usable
date. The plain rediscover command is unchanged, and the summary
describes picks already computed, so it changes no playlist. Mac spot
check if he wants it: `./run.sh rediscover-preview` prints picks and
the summary line and writes nothing. Still unproven on a Mac until he
runs it on a real library dump. Nothing else in this build changes:
only rediscover.py, cli.py, and one new test file were touched, no
bridge, run.sh, daily.sh, or installer file.

EXPERIMENTAL 2026-11-06: shuffle repair stops wasting tries on
same-artist swaps (not stable, not installed anywhere, on top of
the 2026-11-05 experimental staging). The spacing repair pass
tried up to 30 random swap partners per clash, but swapping two
songs by the same artist can never change the clash count, so
those tries were always wasted, worst when one artist dominates
the list. Same-artist partners are now skipped without burning a
try, and draws per clash are capped at 300 so the loop cannot
spin. Mac spot check if he wants it: `python3 -m unittest
discover -s tests -q` inside the unzipped experimental tree
prints only and changes nothing; do not run a shuffle on a real
playlist to test this (since exp-2026-11-28.1 there is a
preview-only shuffle command: `./run.sh shuffle-preview`).
Still unproven on a Mac until a real library shuffle runs
through it. Nothing else in this build changes: only shuffle.py
and one new test file were touched, no bridge, run.sh, daily.sh,
or installer file.

EXPERIMENTAL 2026-11-05: Flow stops jumping ahead of its own arc
(not stable, not installed anywhere, on top of the 2026-11-04
experimental staging). The walk's distance term is symmetric, so on
a near-tie it could pick a song hotter than the target on the rise
or colder than the target on the fall, zigzagging around the arc
instead of tracking it; one pinned case ended a playlist on its
hottest song against a falling tail. Each step now adds a small +5
when a candidate sits on the wrong side of the target for the arc's
direction at that slot: above it while rising, below it while
falling. The +5 only breaks near-ties, a candidate 6+ closer still
wins, artist spacing still wins over everything, and a flat pool is
unaffected. Mac spot check if he wants it: `./run.sh flowPreview`
prints the order and the arc summary line and writes nothing.
Still unproven on a Mac until he runs it on a real library dump.
Nothing else in this build changes: only flow.py, one new test
file, and one updated test expectation were touched, no bridge,
run.sh, daily.sh, or installer file.

EXPERIMENTAL 2026-11-04: Rediscover relaxes its variety rules one
at a time (not stable, not installed anywhere, on top of the
2026-11-03 experimental staging). When a Rediscover pool was too
small to fill under both the per-artist cap and the cooldown, the
picker dropped both rules at once, so it could repeat a recently
picked song even when an extra song by an already-picked artist
would have filled the slot. Now it relaxes one rule at a time:
both rules, then cooldown only, then artist cap only, then
neither, then the usual front-of-list fill. A pool that fills
under both rules behaves exactly as before. Mac spot check if he
wants it: `./run.sh rediscover-preview` prints picks and writes
nothing; on a normal-size library it will likely never reach the
new passes, so that check is safe, not proof. Still unproven on
a Mac until a small pool actually hits the staged passes. Nothing
else in this build changes: only rediscover.py and one new test
file were touched, no bridge, run.sh, daily.sh, or installer file.

EXPERIMENTAL 2026-11-03: artist keys are case-insensitive
(not stable, not installed anywhere, on top of the 2026-11-02
experimental staging). The artists module always documented
case-insensitive matching, but the Python port compared keys with
==, so the same artist spelled differently across rips ("Drake"
vs "drake") counted as two artists and defeated spacing in shuffle
and Flow and the max-per-artist count in Rediscover. artist_key
now returns a lowercased key; keys are only compared, never
displayed, so no output text changes. Mac spot check if he wants
it: `./run.sh rediscover-preview` prints picks and writes nothing.
Still unproven on a Mac until he runs it on a real library dump.
Nothing else in this build changes: only artists.py, test_core.py
expectations, and one new test file were touched, no bridge, run.sh,
daily.sh, or installer file.

EXPERIMENTAL 2026-11-02: flowPreview prints a full-list arc summary
(not stable, not installed anywhere, on top of the 2026-11-01
experimental staging). flowPreview used to print only the first 25
songs, so a flat first page hid whether the full Flow order actually
rises and falls. It now prints one extra line after the preview list
covering the whole order: "Flow arc: N songs, energies lo..hi, starts
X, peaks Y at #P, ends Z." The plain flow command is unchanged, and
the summary describes an order already computed, so it changes no
playlist. Mac test if he wants it: `./run.sh flowPreview` and read
the last line. Still unproven on a Mac until he runs it on a real
library dump. Nothing else in this build changes: only flow.py,
cli.py, and one new test file were touched, no bridge, run.sh,
daily.sh, or installer file.

EXPERIMENTAL 2026-11-01: audit counts same-song library copies
(not stable, not installed anywhere, on top of the 2026-10-31
experimental staging). The audit command now reports how many
library tracks are extra copies of the same song (same artist +
title stored as different library tracks, same rule dedupe uses),
as two numbers: extra copies and how many songs have them. That
explains a dedupe total that lands below the library size instead
of looking like songs went missing. Mac test if he wants it:
`./run.sh audit` on his library dump prints one new line,
"Same-song duplicates: N extra copies across M songs". Audit
changes nothing, so it is safe to try without touching any
playlist. Nothing else in this build changes: only audit.py and
one new test file were touched, no bridge, run.sh, daily.sh, or
installer file.

EXPERIMENTAL 2026-10-31: daily dedupe fallback for all three
targets (not stable, not installed anywhere, on top of v3.0.9
plus the 2026-10-30 Flow relative arc). On 2026-10-31 the
v3.0.9 daily run cleaned the main playlist, then exited at
the SeTeR Rediscover probe's duplicate refusal before shuffle,
flow, or rediscover ran, because only the main playlist had
a fallback. Now a duplicate-only probe refusal for the main
playlist, SeTeR Rediscover, or SeTeR Flow triggers one
in-place dedupe for that target (snapshot before, verified
after, 0 rebuilds, no mapping recorded) plus one re-probe of
the clean target for a fresh mapping, and the daily run then
continues. Any other probe failure, a failed dedupe, or a
re-probe that still refuses stops the run with no second
dedupe attempt. Mac test if he wants it: dedupe "SeTeR
Rediscover" by hand, then re-run daily.sh, is no longer the
only way past a doubled generated playlist; the next daily
run should clean it and finish on its own. Still unproven on
a Mac until a real daily run hits a doubled Rediscover or
Flow playlist and completes.

EXPERIMENTAL 2026-10-30: Flow relative arc (not stable, not
installed anywhere, on top of v3.0.9). This is the 2026-10-29
held build, ported unchanged onto v3.0.9; it is not in stable
v3.0.9. On Spencer's 2026-10-29 audit his library had BPM
missing on 100% of tracks and fallback energies spanning only
47..68, so the fixed 45..90..40 arc aimed at a peak the pool
cannot reach. When every Flow pool track is BPM-missing and
the pool energy range is at least 10, the arc is now rescaled
into the pool's own [min, max] range: start near the pool
floor, peak at the pool max, end at the pool floor. A pool
with any BPM track keeps the fixed arc exactly, and a narrow
fallback range keeps it too. Mac test if he wants it:
`./run.sh flowPreview` on a BPM-less library should show a
rise and fall inside the pool's own energy range, not a climb
toward 90 that never arrives. Preview changes nothing, so it
is safe to try without touching any playlist. Nothing else in
this build changes: no bridge, run.sh, daily.sh, or installer
file was touched for this change.

NEW IN v3.0.2: the 8am daily run AUTO SELF-PROBES. Before it
builds anything, it runs `./run.sh selfprobe` on the daily
playlist and on "SeTeR Rediscover", measuring each mapping on
the target itself under its own sort (Music remembers each
playlist's own sort, so no throwaway sort needs matching and
no mapping can transfer between targets). The 48-hour manual
probe chore is gone; the mapping gate stays: a failed
self-probe fails the whole daily run closed before any build,
and an "other" mapping still aborts. A self-probe on a
playlist with duplicate entries refuses and changes nothing,
so a doubled playlist cannot be auto-probed; since v3.0.4
it is cleaned by trial-dedupe instead (see NEW IN v3.0.4
below), which verifies its own mapping without probing.
You can also self-probe by hand any time:
`./run.sh selfprobe "My New Sandwich Recipe"`.

NEW IN v3.0.3: menu and direct builds AUTO SELF-PROBE too.
v3.0.2 only auto-probed the daily run, so the menu still
refused on a missing mapping. Now every build path (menu,
direct shuffle, rediscover, dedupe, flow, undo, restore)
self-probes the target itself first when no fresh mapping
is recorded, and reuses a fresh mapping with no re-probe.
A failed probe aborts before any dump or apply, with the
probe error named. A doubled playlist still fails closed
at the probe (duplicate refusal unchanged) until deduped.

NEW IN v3.0.4: trial-dedupe breaks that deadlock. Dedupe
no longer probes first: a clean playlist applies nothing
and needs no mapping, a fresh mapping is used directly,
and otherwise dedupe tries its known deduped order
(first occurrence of each song) under mapping forward,
verifies the list read against it, and on failure
restores from the per-run snapshot and tries reversed.
The first mapping that verifies wins and is recorded, so
the next build reuses it; if neither verifies, the
playlist is restored to its pre-dedupe order and no
mapping is recorded. The probe itself is untouched by
this: sortprobe/selfprobe on a doubled playlist still
refuse, because the probe's oracle is a rotation
classification, while dedupe's oracle is verify-after on
the actual desired order. The daily run attempts
trial-dedupe only when the daily playlist's probe refused
on duplicate entries specifically.

NEW IN v3.0.5: restores try BOTH mappings before declaring
CRITICAL. On 2026-10-29 18:59 PT trial-dedupe tried forward
first on the real main playlist (1612 entries, 806 unique);
its true mapping is reversed, so the forward build
verified-failed, as it should, and then the restore inside
that same apply rebuilt the snapshot with the SAME forward
mapping, so it verified-failed too, and the undo restore
failed the same way. No songs were lost: the pre-undo file
proved all 1612 entries were present, in the exact reverse
of the snapshot, and a read-only diagnostic afterwards
proved the current list-read order is exactly the
pre-dedupe snapshot order, so the playlist needs no
restore. The trap was that a restore under a wrong mapping
cannot verify, by the same mechanism as the build failure.
Now every restore (apply-order, undo's pre-undo restore,
and restore-original's snapshot put-back) tries the given
mapping first, then the opposite, each verified against
the snapshot it is returning to, and only declares
CRITICAL if neither verifies. This is NOT a build flip:
a failed build still exits non-zero and records nothing;
a restore retries only to return to a known snapshot.
A trial-dedupe attempt whose restore fails under both
mappings stops critical with the snapshot named and does
not try the other trial mapping on top of a possibly
partial state.

NEW IN v3.0.6: same-song dedupe, plus setup fixes. Dedupe now
removes a song stored as a different library track, not just an
exact-ID repeat: same artist + title after case/accent/space
normalisation, and within 3 seconds of length when both lengths
are known (the dump now carries duration). Titles are never
trimmed, so a live or remastered version is a different song,
and a track with no artist or no title is matched by ID only.
The first copy in the playlist stays. To go back to exact-ID
matching only: `SETER_DEDUPE_MATCH=id ./run.sh dedupe
"Playlist"`. The Rediscover picker also gives one slot to a
song that exists twice in the library. Tradeoff, stated
plainly: same artist + title within 3 seconds merges, first
copy stays, and a dump with unknown durations merges on
names alone. Setup fixes: warn() actually prints its
message, re-running setup from the installed copy no longer
hits a same-file copy error, uninstall refuses a directory
that is not a SeTeR install, and the installer note now
states the daily self-probe behaviour instead of the stale
manual sortprobe instruction.

NEW IN v3.0.7: no more redundant undo restore. When an apply
fails but apply-order's own error says it already restored the
playlist from its per-run snapshot, run.sh now skips the undo
restore and returns to the caller, so a trial-dedupe moves
straight to the other mapping instead of rebuilding the same
snapshot 3 more times and then stopping on undo's "restored to
pre-undo state" exit. A CRITICAL apply, where the internal
restore failed under both mappings, still runs undo as before.
This fixes the 2026-10-29 21:01 trial-dedupe, which rebuilt
the playlist 5 times and stopped at 1612 without ever trying
reversed, even though both restores had succeeded.

NEW IN v3.0.9: dedupe in place, plus a fuller daily run. Daily now refreshes three playlists in order: dedupe + shuffle the main playlist, refresh SeTeR Flow, then refresh SeTeR Rediscover, each with its own self-probe and mapping check first, and a failure stops the run before the next refresh. Shuffle, Flow, and Rediscover each stamp their description "Last reshuffled: <Mac local date/time at the verified apply>", so the daily run leaves that morning's time on all three, not a stale manual-run time; dedupe does not stamp.

NEW IN v3.0.9: dedupe in place. Spencer set a 1-2 rebuild cap for dedupe on 2026-10-30, and a rebuild is the wrong tool for it: dedupe now deletes only the duplicate entries, in descending position order, and leaves every other song exactly where it was. That is 0 rebuilds on success, no mapping, no probe, no trial, and no mapping recorded; a rebuild happens only if a failed run needs its snapshot restore. Presence dedupe (v3.0.8) was built but never published and is superseded by this; its presence verify code remains in apply-order, unused by dedupe.

NEW IN v3.0.8 (built, never published, superseded by v3.0.9): dedupe verifies presence only. Per Spencer
2026-10-30, dedupe need not keep the original order, so a
dedupe apply now checks the landed song set, same count and
every desired song present, in any order. That makes dedupe
need no mapping, no probe, and no trial: one build lands
the unique songs and passes, under either mapping. A
presence success proves nothing about the sort, so dedupe
records no mapping; the next shuffle or flow self-probes
the now-clean playlist for its true mapping. Shuffle,
flow, and every restore still verify exact order.

## Stable preparation (v3.0.9)

Stable name: v3.0.9. Daily time: 8:00 AM, matching v2.6. The
installer records `3.0.9`. No tag or release is created by
this tree itself; publishing is a separate, explicit step.

```bash
bash setup-python.sh                     # install + 8:00 AM daily run
bash setup-python.sh --no-daily          # install only, no schedule
bash setup-python.sh --hour 9            # install + daily run at 9:00 AM
bash setup-python.sh --uninstall         # remove Python schedule + install dir
bash migrate-to-python.sh --dry-run      # print the migration plan, change nothing
bash migrate-to-python.sh --confirm      # disable v2.6 daily job, enable Python job
bash migrate-to-python.sh --rollback     # restore the v2.6 daily job
```

Installer facts: local files only, nothing downloaded; new install
dir `~/Documents/SeTeRShufflePython`; new plist label
`com.seter.python.daily`; the daily hour lives in exactly one place
(`DAILY_HOUR`/`DAILY_MINUTE` at the top of `setup-python.sh`).
Daily facts: `daily.sh` writes a daily library manifest (kept 14
days), auto self-probes both targets, then dedupes, shuffles,
and refreshes "SeTeR Rediscover"; it still REFUSES without a
fresh (<48h) per-target mapping for each target after the
self-probes, and a failed self-probe fails the run closed
before any build. The former stable-prep gaps are closed in
the drop-in package: `./run.sh menu` (Terminal menu; it
pre-checks the target's mapping and refuses before any dump
when none is recorded, and a blank size no longer crashes on
macOS bash 3.2), a
"Last reshuffled" playlist description stamp after verified
shuffle/flow applies (best-effort, never fails the apply),
macOS notifications on success and failure, `./run.sh shuffle
[size]` (100/250/500/1000/all, whole-library only), and dedupe
lines naming every removed duplicate. Flow energy flatness for
gospel-heavy libraries was fixed on the synthetic profile in
the 2026-10-29 flow-fix entry (arc-first walk, finer vibe
score); it is not claimed fixed against Spencer's real library
until the Step 10d flowPreview run on a Mac shows a rising
arc.
Migration facts: v2.6 script, backups, apps, and history are never
deleted or edited; only the v2.6 plist is renamed to
`.disabled-<timestamp>` on `--confirm`, and `--rollback`
restores it. Rediscover history carries over as-is because the
Python run reads the same file.

## Architecture: what each part does

```
Music app
  │  dump-library.applescript  (read-only: library/playlist -> JSON)
  ▼
Python core (seter_shuffle/)   (decides an ordering, nothing else)
  │  --order-txt: one persistent ID per line
  ▼
apply-order.applescript        (snapshot -> build -> verify -> restore)
```

- **Python core** (`seter_shuffle/`, standard library only, no pip
  dependencies): Fisher-Yates shuffle with v2.6 artist spacing,
  Rediscover scoring/picking from v2.6, and Flow ordering from the
  experimental AppleScript build. It works only on a JSON dump. It
  never opens Music, never edits the dump, and never writes a playlist.
  This is the part that is fully testable on any machine.
- **Bridge** (`bridge/`, AppleScript files): the only code
  that talks to Music. `dump-library.applescript` dumps a library or
  playlist to JSON. `sort-probe.applescript` measures the
  end-to-end build-to-list mapping on a throwaway the user sets to
  the target playlist's sort (Playlist Order descending for the
  2026-10-28 failure), reporting forward, reversed, or other
  (which aborts everything); run.sh records that mapping
  PER-TARGET, with the throwaway name and a user-declared sort
  label, and requires a fresh one (48 hours) before every apply
  and undo. A mapping measured on one playlist's sort NEVER
  transfers to a playlist with a different sort: the 2026-10-29
  15:38 PT Flow runs proved it, using the main playlist's
  reversed (descending) mapping for the new, default-sorted
  SeTeR Flow playlist and failing verification, correctly.
  Flow needs its own sortprobe on a throwaway set to SeTeR
  Flow's sort (see BRIDGE-SAFETY.md modes 35 and 36).
  The old `probe-order.applescript` (fresh 3-song probe) is a
  standalone sanity check only and is consulted by no build: a
  fresh playlist does not share a real playlist's sort, and the
  track `index` channel it used is not a manual-order reference
  (2026-10-29 diagnostic; see BRIDGE-SAFETY.md mode 30).
  `apply-order.applescript` snapshots a playlist's IDs to a backup
  file BEFORE changing anything, rebuilds it under the recorded
  mapping, verifies exactly against the desired list-read order,
  and restores from the backup on any failure; it refuses the
  Library itself, smart playlists, and anything that is not a
  regular user playlist, refuses ambiguous playlist names instead
  of guessing, and fails if the library shrank during the run.
  Every rebuild first proves its delete took effect: it deletes,
  re-reads, and confirms 0 song entries, retrying up to 5 times
  with a 5-second settle delay, and duplicates nothing if entries
  remain (2026-10-29 doubling failure: a real playlist doubled to
  1612 entries, consistent with a lagging delete; the guard does
  not depend on that mechanism being proven). `undo.applescript`
  replays a backup file with the same strictness, and snapshots
  the current playlist first so a failed undo is recoverable.
  `restore-original.applescript` is a one-off recovery script that
  also takes a recorded mapping (no probe, no flip), runnable
  through `./run.sh restore` with the same freshness-checked
  mapping gate as undo. Backups are per-run: the apply writes to
  a fresh per-run snapshot file, installed as the main backup only
  after a verified successful apply, so a failed run can never
  overwrite the only good backup (the 00:41 run did exactly that
  under the old scheme). The bridge never decides an order, and
  never flips on failure: a failed verify restores and exits
  non-zero. When a build fails verification and the playlist landed
  in the exact reverse of the desired order, the error now says so
  and names `./run.sh selfprobe` for the target, so a flipped
  recorded mapping is diagnosed instead of leaving a generic
  failure (2026-11-21 experimental; the diagnosis never retries
  or flips, and a failed re-read leaves the generic error
  standing). Full failure-mode table, the one case AppleScript
  cannot cover (power loss / force-quit mid-write), and the Mac
  verification procedure: see `BRIDGE-SAFETY.md`. The bridge has
  been reviewed line by line but never executed: this machine has
  no Music app or osascript, so until the Mac procedure in
  `BRIDGE-SAFETY.md` has been run, treat it as reviewed, not
  tested.
- **Validation** (`seter_shuffle/validate.py`, plus `validate-order`
  and `validate-backup` CLI commands): the same refuse rules as the
  bridge, applied in Python before osascript ever runs, so a bad
  order is caught while the playlist is still untouched. Empty
  orders, IDs missing from the dump, shuffle orders that are not
  exactly the dump's songs (same songs, same multiplicities),
  orders repeating an ID more times than the dump does, truncated
  orders (the text file must agree exactly with the order JSON),
  and malformed files are all refused. Backups are validated too,
  with one deliberate difference: duplicates are allowed in a
  backup (a real playlist can hold the same song twice) and an empty
  backup is valid (it snapshots an empty playlist).
- **Runner** (`run.sh`): wires bridge -> core -> bridge, logs to
  `~/Library/Logs/seter-shuffle-python/run.log` (the daily run logs
  to `daily.log` in the same directory instead), and keeps backups
  under the same directory. `check-python.sh` verifies a real python3
  before Music is touched (see below).

The interchange between core and bridge is deliberately split in two:
JSON for humans and the Python core, and a plain one-ID-per-line text
file for the bridge, because AppleScript has no JSON parser and
parsing JSON by hand in AppleScript would be a new bug factory.

## Commands on a Mac

From this directory:

```bash
./run.sh audit                  # tag-coverage audit, change nothing (run this first)
./run.sh flowPreview            # print the would-be Flow order, change nothing
./run.sh flow                   # build or refresh "SeTeR Flow"
./run.sh shuffle                # shuffle the whole library into "SeTeR Shuffle"
./run.sh shuffle "My Playlist"  # shuffle one playlist in place
./run.sh shuffle-preview        # print the would-be shuffle order
                                # (first 25 songs plus the full-list
                                # spacing summary), change nothing:
                                # no mapping probe, no lock, no apply
./run.sh shuffle-preview "My Playlist" 100
                                # same preview for one playlist, first
                                # 100 songs; a sized preview drops
                                # nothing, so it is allowed where a
                                # sized in-place shuffle refuses
./run.sh rediscover-preview     # print Rediscover picks, change nothing
./run.sh rediscover             # refresh "SeTeR Rediscover" (history is
                                # recorded only after a successful apply)
./run.sh undo "SeTeR Flow"      # restore a playlist from its last backup
./run.sh dedupe "My Playlist"   # remove duplicate entries (unique songs,
                                # first-occurrence order); applies nothing
                                # if the playlist has no duplicates.
                                # NOTE: dedupe preserves the current
                                # list-read order, not a backup order,
                                # so on a reversed doubled playlist
                                # it yields unique songs in reversed
                                # order; a backup-order restore is a
                                # separate step afterwards.
./run.sh restore "My Playlist" backup.txt
                                # restore a playlist from a given backup
                                # file (freshness-checked mapping, same
                                # gate as undo)
./run.sh daily "My Playlist"    # the daily run (see below); daily.sh
                                # is a shortcut for this
./run.sh daily-status           # read-only daily health report: plist,
                                # loaded job, last run, AI state,
                                # newest manifest; changes nothing
./run.sh organize               # move loose *.bak-YYYYMMDD-HHMMSS
                                # files into previous-versions/<stamp>/
                                # buckets; moves only, never deletes
./run.sh backups "My Playlist"  # read-only list of restore points for
                                # a playlist: main backup, .prev,
                                # .pre-undo / .fix-snapshot, and
                                # per-run snapshots, each with song
                                # count and time; with no playlist,
                                # every backup-*.txt in $STATE
./run.sh backups                # list every backup file in $STATE,
                                # newest first; changes nothing
```

Direct core commands (no Music involved, useful for testing):

```bash
python3 -m seter_shuffle.cli audit --library dump.json
python3 -m seter_shuffle.cli flowPreview --library dump.json --seed 42
python3 -m seter_shuffle.cli flow --library dump.json --out order.json --order-txt order.txt
python3 -m seter_shuffle.cli shuffle --library dump.json --out order.json --order-txt order.txt
python3 -m seter_shuffle.cli shuffle-preview --library dump.json --seed 42
python3 -m seter_shuffle.cli dedupe --library dump.json --out order.json --order-txt order.txt
python3 -m seter_shuffle.cli rediscover-preview --library dump.json --history rediscover-history.tsv
python3 -m seter_shuffle.cli record-history --history rediscover-history.tsv --ids-file order.txt
python3 -m seter_shuffle.cli validate-order --library dump.json --order-txt order.txt --order-json order.json --mode shuffle
python3 -m seter_shuffle.cli validate-order --library dump.json --order-txt order.txt --order-json order.json --mode dedupe
python3 -m seter_shuffle.cli validate-backup --backup backup.txt
```

`flowPreview`, `rediscover-preview`, and `shuffle-preview` never
call the apply script and never write history. `rediscover` (the
core command) also does not write history; the runner records it
only after the apply succeeds, so a failed apply never burns a
song's cooldown. `audit` never touches Music at all: it only
counts what is in a dump file.

## The daily run

The 8:00 AM launchd job (`com.seter.python.daily`) calls `daily.sh`
with the playlist name, and `daily.sh` is only a shortcut for
`./run.sh daily` (exp-2026-11-26.1): all of the daily logic lives in
run.sh, so there is one daily implementation instead of two that can
drift apart. The daily run auto self-probes each target (the daily
playlist, "SeTeR Flow", "SeTeR Rediscover"), dedupes, shuffles, refreshes
Flow and Rediscover, and writes a once-a-day library manifest under
the install directory's `backups/`. It logs to
`~/Library/Logs/seter-shuffle-python/daily.log` (not `run.log`), takes
the single-run lock (a dry run with `SETER_DAILY_DRY_RUN=1` skips the
lock and changes nothing), and never touches the v2.6 install or its
job. The hard rules (auto self-probe per target, duplicate-only
in-place dedupe fallback with exactly one re-probe, fail closed on a
probe failure, never a throwaway probe) are in the daily section of
run.sh.

Two things changed in exp-2026-11-26.1:

- **AI tagging is always on for the daily run.** The daily path
  exports `SETER_AI=1` before the flow step, so Flow tags with AI
  even if the `ai-enabled` marker file is gone. Manual runs are
  unchanged: they still follow the marker and `SETER_AI`.
- **Previous versions are organized, not scattered.** Installing
  keeps a replaced file under
  `previous-versions/<YYYYMMDD-HHMMSS>/`, preserving its path
  relative to the install dir (e.g.
  `previous-versions/20261126-003000/seter_shuffle/cli.py`), instead
  of a loose `.bak` file next to the live one. `./run.sh organize`
  sweeps any loose `*.bak-YYYYMMDD-HHMMSS` files left by older
  installs into the same buckets (moves only, never deletes, never
  touches live files, `$STATE`, or the v2.6 install), and the
  installer runs that sweep after every install. Nothing is ever
  pruned or deleted: every previous-version set is kept.
- **The installer verifies the job actually loaded.** After writing
  and loading the plist, setup checks `launchctl list` for
  `com.seter.python.daily`; if it is not loaded it fails loudly and
  prints the exact `launchctl load` command, instead of leaving a
  plist that looks fine while the job never fires (the 8am job last
  fired Nov 7 2026 for exactly that reason). `./run.sh daily-status`
  reports the same thing on demand, plus the last daily run and its
  outcome from `daily.log`, the AI state, and the newest library
  manifest date.
- **The daily schedule heals itself on manual runs.** Every
  interactive run.sh invocation checks `launchctl list` for
  `com.seter.python.daily`; if the plist exists but the job is not
  loaded, run.sh reloads it (same sequence as the installer) and
  logs the repair to run.log, so a dropped schedule repairs itself
  the next time he runs anything by hand. It never breaks the run,
  never prints to stdout, and never touches the v2.6 job.

## BPM is not attached to every song, and Flow now handles that

No, not every song in Apple Music has a BPM. Music does not analyse
tempo for you: the BPM field comes from the track's own metadata, and
it is often blank, especially for rips, older files, and tracks whose
source never wrote a tempo tag. A library with most BPM missing is
normal metadata, not proof the dump failed.

That is exactly what Spencer's 2026-10-28 preview showed: 940 songs
dumped, 938 eligible, but almost every energy at exactly 50, because
missing BPM defaulted to 50 and his gospel/Christian genres matched
no genre group. Two causes look identical in a preview, and `audit`
separates them: if BPM is present for *some* songs, the dump works
(a dump bug would lose BPM for the whole list at once) and the rest
truly lack BPM metadata. If BPM is present for *zero* songs, suspect
the dump script first.

The missing-BPM fallback model (songs WITH BPM score exactly as
before) is a vibe score, not a tempo: base 50, an expanded genre
map (gospel/christian/worship -2, latin/reggaeton +6,
afrobeats/reggae +4, soundtrack -3, old groups unchanged), plus
group-8 genre subgroups (choir/choral -4, worship/praise -2,
contemporary +3), finer tiered plays (0/1/2/3/4/6/8/10/12 across
0/1/2-3/4-7/8-14/15-24/25-39/40-69/70+ plays), rating (3 stars +2,
4-5 stars +5, 1-2 stars -10), favorited +5, finer skip bands
(>90% skips -8, >50% -5, 25-50% -2, never-skipped well-played
+2), a release-year era band (2020+ +2, 2010s +1, 2000s 0,
1990s -1, older -2), and played-date recency plus date-added
newness when a clock is supplied. Skip-heavy songs stay eligible;
they just do not score like never-skipped ones. The fallback
spread is deliberately narrower than the BPM range: without a
tempo, these are weak signals, and a wide spread would be
guessing a tempo, not measuring one. The walk is arc-first:
genre cost 0/3/8 and year cost 0/2/4, plus +4 for repeating the
exact previous energy, so the arc target drives the walk and
genre continuity only breaks near-ties (the old 0/8/20 genre
cost outweighed the whole energy distance and flattened the
first half into one cluster). On a gospel-heavy synthetic
profile mirroring Spencer's library, the old walk gave a
16-long run of exactly 50 then a cliff to 72-77; the fixed
walk rises gradually and falls, with 16 distinct energies in
the first 25. That synthetic result is not proof against his
real library: the Mac flowPreview step in
STABLE-PROMOTION-TESTS.md must show a rising arc before this
is claimed fixed.

Tie-breaking also changed: on an exact cost tie the walk now prefers
a genre group different from the previous pick, then higher
familiarity (plays, favorited, rating), then the earliest pool song,
so flat-energy pools stop coming out in raw library order. The order
stays deterministic.

## The python3 check

macOS ships a python3 stub that just prompts to install developer
tools. `check-python.sh` requires a real interpreter (3.9+) and fails
loudly otherwise, instead of letting a scheduled run break silently:

```bash
./check-python.sh
# -> /usr/bin/python3 (Python 3.12.3)   on success
```

If it fails, install real Python (Xcode Command Line Tools with
`xcode-select --install`, python.org, or Homebrew) or point
`SETER_PYTHON` at a real interpreter, for example:

```bash
SETER_PYTHON=/opt/homebrew/bin/python3 ./run.sh flowPreview
```

## Settings

Defaults match v2.6 plus the experimental Flow settings. Override them
on the core command line, for example `--flow-size 30`,
`--flow-shape rise`, `--flow-skip-recent-days 7`,
`--artist-spacing 1`, `--rediscover-min 30`,
`--cooldown-days 14`, `--stale-days 60`. The runner uses defaults;
edit `run.sh` if you want different ones baked in.

## What was actually tested, and what was not

Tested here, for real (830 tests, all passing):

```bash
python3 -m unittest discover -s tests -v
```

Shuffle set preservation and replayable seeds, artist spacing
(including the featuring rule and the best-effort limit), Flow energy
(missing BPM/genre defaults, bands, nudges, clamps), the wave arc,
Flow with 0/1/2 songs, Flow eligibility (disliked/unchecked out,
skip-heavy kept, unlike Rediscover), Flow artist spacing winning over
vibe, Rediscover eligibility/weights/target clamps, max-per-artist and
cooldown enforcement, history load/record roundtrips, duplicate-ID
rejection, CLI previews proving they leave the input file
byte-identical and write nothing to any library, plus the new work:
audit counts matching a known fixture (including BPM zero vs
missing), the missing-BPM spread, gospel/Christian/latin/afrobeats/
soundtrack genre mapping, BPM-present songs scoring exactly as
before, the skip penalty applying only without BPM, and the
movement/familiarity tie-break being deterministic, plus the new
work: dedupe first-occurrence order (including the reversed-doubled
shape), dedupe validation refusing repeats, drops, and invented
IDs, the CLI dedupe command on dump files, and structural guards
for the delete-empty handler in all four bridge scripts, the
per-run backup chain, the sort-probe mapping deletion on
failure, and the restore command, plus the .3 mapping-gate
error visibility, plus the .5 per-target mapping guard and
the undo/restore -1728 empty fallback (557 tests total):
failures in `mapping_for_build` and
`probe_mode` (both called inside `$(...)`) now go to the log
file AND stderr via `logerr()`, never to stdout, so a refused
build shows its `GATE FAILED` line on the terminal instead of
stopping silently after "compute shuffle order" (the .2
behavior) or polluting the captured mapping (the .1 bug).
The Mac checklist that gates any stable promotion is
`STABLE-PROMOTION-TESTS.md`: sortprobe, sort controls,
title-sorted abort with a visible refusal, dedupe, failure
safety, negatives, flow, rediscover-preview, and restore, all
on throwaways first, real playlist only with explicit approval.

NOT tested, and not claimed to work until a Mac run proves it (the
full list is in CHANGELOG-EXPERIMENTAL-PYTHON.md). This warning is
stronger than it was for .4, because .4 was also "reviewed, not
tested" and then failed on a real 806-song playlist (its pre-undo
snapshot came back the exact reverse of the original backup; see
BRIDGE-SAFETY.md mode 29):

- All bridge scripts: every Music interaction, including bulk
  property reads for bpm/year/dates, `month as integer` and the
  date-component ISO formatting in the dump script, `first track ...
  whose persistent ID is ...`, duplicate-to-playlist ordering, the
  verify/restore paths, and now the probe itself (including whether
  the track `index` property is exposed on playlist tracks at all).
- `run.sh` end to end: it needs osascript and Music, neither of which
  exists on the Linux machine this was built on. Its shell syntax was
  checked (`bash -n`), and its python-path parsing was fixed during
  review, but no Mac run has happened.
- The macOS python3 stub behaviour: the check script is written to
  fail loudly, but the stub's exact behaviour on a given Mac has not
  been observed from here.

Suggested Mac verification order: `./check-python.sh` first, then
the BRIDGE-SAFETY.md Stage 0 sequence: the read-only diagnostic on
the target, the UI sort check in Music, then
`./run.sh selfprobe "<target>"` (v3.0.2, preferred: the target
itself, under its own sort), or `./run.sh sortprobe
"<throwaway>" "<target>" "<sort-label>"` on a throwaway set to
the target's sort (Playlist Order descending for the 2026-10-28
failure), which must return a forward or reversed mapping and
restore the probed playlist; an "other" mapping aborts
everything by design. The mapping is recorded for that target
only; a build for any other target refuses until that target
has its own probe. The old `./run.sh probe` (fresh 3-song probe) is a
standalone sanity check only and does not substitute for the
sort-matched probe. Then `./run.sh audit` (changes nothing, and
answers whether BPM is truly missing or the dump is failing), then
`./run.sh flowPreview` (changes nothing), then the full throwaway
procedure in BRIDGE-SAFETY.md (Stage 0 controls, Stage 1 happy
path, Stage 2 negative tests, Stage 3 a real playlist you can
afford to have rewritten, with explicit approval). Nothing in
this procedure runs on a real playlist first, and nothing runs on
"My New Sandwich Recipe" until Stage 3 at the earliest.

## Known differences and quirks, kept on purpose

- Flow's 2-song arc ends at the peak instead of easing down, exactly
  as in the AppleScript experimental build. Fixing it would make the
  two builds disagree; it is flagged, not silently changed.
- Genre grouping is substring matching, so "K-Pop" lands in the pop
  group, exactly as in the AppleScript build.
- Rediscover picks are shuffled and artist-spread after picking, as
  in v2.6; the playlist does not play best-songs-first. The spread
  also separates albums now (2026-11-29 experimental), same as
  shuffle, so a soundtrack's picks do not cluster together.
- Artist spacing is best effort. With spacing=2, at least 2 songs must
  sit between repeats, so a library dominated by one or two artists
  cannot be fully separated, and the pass gives up rather than looping.
  Album spacing is best effort the same way.


## What counts as a duplicate (dedupe)

`./run.sh dedupe <playlist>` and the daily dedupe step remove a playlist
entry when it is

- the same Music track as an earlier entry (same persistent ID), or
- the same song stored as a different library track: same artist and
  title after ignoring case, accents-as-written and extra spaces, and,
  when the dump knows both lengths, within 3 seconds of each other.

The first copy in the playlist stays. Titles are never trimmed, so
"Song (Live)" or "Song - Remastered" are different songs, and a live or
radio-edit version with a clearly different length is kept. Tracks with
no artist or no title are matched by ID only. Only playlist entries are
removed; nothing leaves your library, and the usual backup / verify /
restore gates apply.

To go back to exact-ID matching only: `SETER_DEDUPE_MATCH=id ./run.sh dedupe "Playlist"`
(for the daily run, add `SETER_DEDUPE_MATCH=id` to the launchd plist's
`EnvironmentVariables`). The Rediscover picker also gives one slot to a
song that exists twice in the library.
