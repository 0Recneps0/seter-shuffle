"""Optional AI vibe tagging for Flow, via Apple's on-device `fm` CLI.

What this is: a small, defensive wrapper that asks the macOS 27
Foundation Models CLI (`fm respond`, on-device by default) to tag
songs with an energy score (0..100) and one mood bucket, caches every
tag on disk, and hands Flow a {persistent_id: AiTag} map. Flow blends
the AI energy with its own metadata heuristic (Settings.ai_blend) and
adds a small mood-continuity cost to its walk. The AI never orders
anything: it only scores songs. Ordering stays deterministic code.

Design rules (same spirit as the rest of the core):

- OPTIONAL AND FAIL-SOFT. No `fm`, a license that has not been
  accepted, a timeout, bad JSON, a refused batch: every failure ends
  with the affected songs simply keeping their heuristic energy. Flow
  never fails because of the AI, and a run with no tags is identical
  to a run without this module.
- NOTHING IS TRUSTED. Every model reply is validated: each input line
  number must come back exactly once, energy must be a number (clamped
  to 0..100), mood must be one of MOODS (anything else is dropped,
  the energy is kept). A reply that fails validation is not
  half-trusted: the missing songs are retried one at a time, and a
  song that still fails is left untagged.
- CACHED. Tags live in a JSON file keyed by persistent ID with a
  signature of the metadata they were made from, so a song is tagged
  once, and re-tagged only if its title, artist, genre, year or BPM
  changed, its song overview appeared or changed, or PROMPT_VERSION
  was bumped. The cache is written atomically after every batch, so
  a crash loses at most one batch.
- SONG OVERVIEWS (song_overviews.py). A track with a cached
  overview .txt gets its vibe notes in the tagging prompt, so the
  model judges energy and mood from what the song sounds like
  instead of guessing from a bare title. No overview means tagging
  works exactly as before.
- MEASURED FEATURES (song_features.py, 2026-12-22). A track with
  cached measured features (ReccoBeats panel and/or local preview
  analysis, confidence-fused) gets a Measured features line in the
  prompt and the instructions anchor energy to it. A full-file
  energy profile adds intro/peak/outro and slow-start/late-peak
  flags to that line; a preview snippet profile is labeled as
  snippet-only, never intro data. The feature hash
  is part of the tag signature, so a song retags when its measured
  data arrives or changes. Fetching is explicit (fetch-features);
  tagging only reads the cache and never touches the network.
  Deezer panel data (2026-12-23) rides the same line as deezer
  tempo / deezer_gain_db with its sign spelled out in the line
  (more negative = quieter) and no energy vote; a Deezer-only song
  reads "no measured energy (panel data only, no energy vote)".
  The line is self-describing, so PROMPT_VERSION stays 4 and the
  feature hash retags only songs whose panel actually changed.
- BOUNDED. A per-run time budget and a consecutive-failure limit stop
  a stuck model from hanging the daily run; whatever was tagged so
  far is kept.
- LIVE PROGRESS (2026-12-13, Spencer's request). Every song actually
  fetched is listed as its batch or single retry returns, with a
  running count and total, artist and title, and the fetched energy
  and mood when available; a song that was attempted and failed is
  listed as failed when it fails. Each line is flushed immediately,
  so it appears during the run in the terminal and in the daily log
  (which captures stderr) instead of the run staying silent until
  the final summary. Cached songs get no individual line, and songs
  never attempted because tagging stopped are covered by the stopped
  line, not listed one by one.
- ON-DEVICE BY DEFAULT. Uses `--model system` (the default). Songs'
  title/artist/genre/year/BPM leave the machine only if the caller
  passes a different --model in extra_args (for example `pcc`).

Standard library only. Subprocess calls go through an injectable
runner so tests never need a Mac or a real `fm`.

UNVERIFIED ON A REAL MAC (this was written on Linux against the
documented `fm` help text): the exact JSON shape `fm respond --schema`
prints, and whether `fm schema ... --array` takes the property before
or after `--schema`. The code tries both orders, accepts several reply
shapes, and falls back to one song per call. Run `ai-selftest` on the
Mac first: it prints the raw output and says what worked.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Mapping, Sequence

if TYPE_CHECKING:
    from .song_features import FeatureStore, FusedFeatures
    from .song_overviews import OverviewStore

from .flow import MOODS, AiTag
from .tracks import Track

PROMPT_VERSION = 4  # Deezer panel lines (2026-12-23) do not bump
# this: the panel line spells out its own sign/no-vote meaning and
# the feature hash retags affected songs. v4 (2026-12-22): measured
# feature panel is
# sent when cached (song_features.py) and the instructions anchor
# energy to it. Bumping retires v3 tags so songs retag with the
# measured data instead of keeping text-only guesses.
# v3 (2026-12-04): song overviews are sent as
# vibe context (see song_overviews.py), and the instructions say so.
# Bumping the version retires v2 tags: a tag made without the
# overview context is remade with it when an overview exists.
# v2 (2026-11-20): BPM 0 is sent as unknown. On Spencer's Mac the
# model copied the BPM number straight into energy (72 -> 72,
# 116 -> 116, no BPM -> 0), and his whole library dumps BPM 0, so
# every song came back energy 0. Bumping the version retires those
# cached zero tags: their sigs were made under v1.
CACHE_FORMAT = 1

# (argv, stdin_text) -> (returncode, stdout, stderr). Never raises.
Runner = Callable[[Sequence[str], str], "tuple[int, str, str]"]

INSTRUCTIONS = (
    "You tag songs for a playlist generator. Each input line is: "
    "n|title|artist|genre|year|bpm. Return exactly one tag for every line, "
    "copying n unchanged. energy is an integer from 0 (very calm, sparse, "
    "slow) to 100 (very intense, loud, fast, danceable). mood is exactly "
    "one of: " + ", ".join(MOODS) + ". If you do not recognise a song, "
    "judge it from its genre, year and bpm. Vibe notes, when present, "
    "describe a song's sound, mood and energy: use them to judge energy "
    "and mood, especially for songs you do not recognise, and to place "
    "each song on the energy curve. Facts like year are secondary. "
    "Measured features, when present, are real audio measurements: "
    "anchor energy to the measured energy, staying within about 10 "
    "points of it unless the vibe notes strongly contradict it, and "
    "use valence and danceability to judge mood. If measured sources "
    "disagree, trust the higher-confidence reading and the vibe notes "
    "over either number alone. A profile line means the energy moves "
    "inside the song: intro is how it starts, peak and its time are "
    "the loudest part, and slow-start/late-peak songs should not be "
    "judged by their intro or their scalar alone. A snippet profile "
    "only describes the preview clip, not the song's intro. "
    "Do not skip lines and do not add commentary."
)

# Property descriptions baked into the schemas (the CLI has no enums or
# min/max, so the limits live in the text and in validate_tags).
_DESC_N = "Input line number, copied exactly"
_DESC_ENERGY = "Energy from 0 (very calm) to 100 (very intense)"
_DESC_MOOD = "Exactly one of: " + ", ".join(MOODS)


class AiUnavailable(Exception):
    """The `fm` tool cannot be used for the rest of this run."""


def default_runner(timeout: float = 120.0) -> Runner:
    """Real subprocess runner. Never raises: failures become return codes."""

    def run(argv: Sequence[str], stdin: str) -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                list(argv),
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return 124, "", "timeout"
        except FileNotFoundError:
            return 127, "", "fm not found"
        except OSError as exc:
            return 126, "", str(exc)
        return proc.returncode, proc.stdout, proc.stderr

    return run


# ---------------------------------------------------------------------------
# Prompt and reply handling (pure functions, unit-tested)
# ---------------------------------------------------------------------------


def _field(value: object, limit: int = 80) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = (
        text.replace("\x00", " ")
        .replace("|", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    return " ".join(text.split())[:limit]


def _bpm_field(bpm: float | None) -> str:
    """BPM as sent to the model and hashed into the signature.

    0 means unknown, like a missing BPM: the dump writes 0 for songs
    with no BPM, and the model echoes the number into energy.
    """
    if (
        isinstance(bpm, bool)
        or not isinstance(bpm, (int, float))
        or not math.isfinite(bpm)
        or bpm <= 0
    ):
        return ""
    return f"{bpm:g}"


def track_signature(
    track: Track, overview: str | None = None, feature_hash: str = ""
) -> str:
    """Short hash of the metadata a tag was made from.

    The overview text is part of the signature when one was used:
    a song tagged before its overview existed is re-tagged once
    the overview is there, and re-tagged again if the overview
    changes. The measured-feature hash works the same way: a song
    tagged before its features were fetched retags once they land.
    """
    bpm = _bpm_field(track.bpm)
    overview_hash = (
        hashlib.sha1(overview.encode("utf-8")).hexdigest()[:12]
        if overview
        else ""
    )
    raw = "\x1f".join(
        (
            str(PROMPT_VERSION),
            _field(track.name), _field(track.artist), _field(track.genre),
            "" if track.year is None else str(track.year), bpm,
            overview_hash, feature_hash,
        )
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def build_prompt(
    tracks: Sequence[Track],
    overviews: Mapping[str, str] | None = None,
    features: "Mapping[str, FusedFeatures] | None" = None,
) -> str:
    """One `n|title|artist|genre|year|bpm` line per track, n from 1,
    plus a Vibe notes section for the tracks that have a song
    overview. The notes are vibe context for Flow sequencing: what
    the song sounds like, its mood and energy, so the model can
    place it on the energy curve. Tracks without an overview get
    no notes line, and a call with no overviews at all builds
    exactly the old prompt. Measured features add a parallel
    section the same way; no features, no section.
    """
    lines = []
    for n, t in enumerate(tracks, start=1):
        bpm = _bpm_field(t.bpm)
        year = "" if t.year is None else str(t.year)
        lines.append("|".join((str(n), _field(t.name), _field(t.artist), _field(t.genre), year, bpm)))
    if overviews:
        from .song_overviews import overview_vibe_line

        notes = []
        for n, t in enumerate(tracks, start=1):
            text = overviews.get(t.persistent_id)
            if text:
                notes.append(f"{n}: {overview_vibe_line(text)}")
        if notes:
            lines.append("")
            lines.append(
                "Vibe notes (sound, mood and energy — use these to place "
                "each song on the energy curve):"
            )
            lines.extend(notes)
    if features:
        measured = []
        for n, t in enumerate(tracks, start=1):
            fused = features.get(t.persistent_id)
            if fused is not None:
                measured.append(f"{n}: {fused.panel_line()}")
        if measured:
            lines.append("")
            lines.append(
                "Measured features (real audio measurements — anchor "
                "energy to these):"
            )
            lines.extend(measured)
    return "\n".join(lines)


_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\s*|\s*```\s*$")


def _extract_json(text: str) -> object:
    """Parse model output as JSON, tolerating code fences and stray prose."""
    cleaned = _FENCE.sub("", text.strip()).strip()
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    for open_c, close_c in (("[", "]"), ("{", "}")):
        start, end = cleaned.find(open_c), cleaned.rfind(close_c)
        if 0 <= start < end:
            try:
                return json.loads(cleaned[start : end + 1])
            except ValueError:
                continue
    raise ValueError("no JSON found in model output")


def _as_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        out = float(value)
        return out if math.isfinite(out) else None
    if isinstance(value, str):
        try:
            out = float(value.strip())
        except (ValueError, OverflowError):
            return None
        return out if math.isfinite(out) else None
    return None


def validate_tags(text: str, expected: Sequence[int]) -> dict[int, AiTag]:
    """Validate a model reply against the line numbers that were sent.

    Returns {n: AiTag} for every n that came back exactly once with a
    numeric energy. Anything else (unknown n, duplicate n, missing or
    non-numeric energy) is simply absent from the result, so the
    caller can retry those songs alone. Raises ValueError only when
    the reply is not JSON at all.
    """
    data = _extract_json(text)
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list)]
        if isinstance(data.get("tags"), list):
            data = data["tags"]
        elif len(lists) == 1 and "energy" not in data:
            data = lists[0]  # any single-list wrapper, whatever its key
        else:
            data = [data]
    if not isinstance(data, list):
        raise ValueError("model output is not a list of tags")
    wanted = set(expected)
    seen: dict[int, int] = {}
    found: dict[int, AiTag] = {}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        n_raw = entry.get("n")
        if n_raw is None and len(wanted) == 1:
            n = next(iter(wanted))  # one-song reply may omit n
        else:
            n_num = _as_number(n_raw)
            if n_num is None or n_num != int(n_num):
                continue
            n = int(n_num)
        if n not in wanted:
            continue
        seen[n] = seen.get(n, 0) + 1
        energy = _as_number(entry.get("energy"))
        if energy is None:
            continue
        mood_raw = entry.get("mood")
        mood = mood_raw.strip().casefold() if isinstance(mood_raw, str) else None
        if mood not in MOODS:
            mood = None
        found[n] = AiTag(energy=int(round(max(0.0, min(100.0, energy)))), mood=mood)
    return {n: tag for n, tag in found.items() if seen.get(n) == 1}


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


def _sanitize_cache_value(value: object) -> object:
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): _sanitize_cache_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_cache_value(v) for v in value]
    return value


class TagCache:
    """JSON file of tags keyed by persistent ID, with atomic saves."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.entries: dict[str, dict] = {}
        self.load()

    def load(self) -> None:
        self.entries = {}
        try:
            text = self.path.read_text(encoding="utf-8")
            if "\x00" in text:
                raise ValueError("null byte in tag cache")
            raw = json.loads(text)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            self._quarantine()
            return
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, dict) or raw.get("format") != CACHE_FORMAT:
            self._quarantine()
            return
        for pid, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            energy = entry.get("energy")
            if (
                isinstance(energy, int)
                and not isinstance(energy, bool)
                and 0 <= energy <= 100
            ):
                self.entries[str(pid)] = entry

    def _quarantine(self) -> None:
        """Keep an unreadable cache for inspection instead of deleting it."""
        try:
            self.path.replace(self.path.with_name(self.path.name + ".bad"))
        except OSError:
            pass

    def get(
        self, track: Track, overview: str | None = None,
        feature_hash: str = "",
    ) -> AiTag | None:
        entry = self.entries.get(track.persistent_id)
        if entry is None or entry.get("sig") != track_signature(
            track, overview, feature_hash
        ):
            return None
        mood = entry.get("mood")
        return AiTag(
            energy=entry["energy"],
            mood=mood if isinstance(mood, str) and mood in MOODS else None,
        )

    def put(
        self, track: Track, tag: AiTag, overview: str | None = None,
        feature_hash: str = "",
    ) -> None:
        self.entries[track.persistent_id] = {
            "energy": tag.energy,
            "mood": tag.mood,
            "sig": track_signature(track, overview, feature_hash),
            "at": date.today().isoformat(),
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = _sanitize_cache_value(
            {"format": CACHE_FORMAT, "entries": self.entries}
        )
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    payload, handle, indent=1, sort_keys=True, allow_nan=False
                )
                handle.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# ---------------------------------------------------------------------------
# fm client
# ---------------------------------------------------------------------------


class FmClient:
    """Thin wrapper over `fm schema` and `fm respond`."""

    def __init__(
        self,
        state_dir: str | Path,
        runner: Runner | None = None,
        fm: str = "fm",
        extra_args: Sequence[str] = (),
        require_binary: bool = True,
    ):
        self.state_dir = Path(state_dir)
        self.runner = runner or default_runner()
        self.fm = fm
        self.extra_args = list(extra_args)
        self.require_binary = require_binary and runner is None
        self.fatal: str | None = None
        self.batch_schema: Path | None = None
        self.item_schema: Path | None = None
        self._schemas_ready = False
        self.notes: list[str] = []

    # -- availability -------------------------------------------------
    def check(self) -> None:
        if self.fatal:
            raise AiUnavailable(self.fatal)
        if self.require_binary and shutil.which(self.fm) is None:
            self.fatal = "`fm` not found (it ships with macOS 27)"
            raise AiUnavailable(self.fatal)

    def _fail_fatal(self, stderr: str) -> None:
        low = stderr.lower()
        if "license" in low or "terms" in low:
            self.fatal = "run `sudo fm license` once to accept Apple's terms"
            raise AiUnavailable(self.fatal)
        if "apple intelligence" in low and ("not" in low or "disabled" in low or "unavailable" in low):
            self.fatal = "Apple Intelligence is not enabled or its models are not downloaded"
            raise AiUnavailable(self.fatal)

    # -- schemas ------------------------------------------------------
    def _schema_path(self, name: str) -> Path:
        return self.state_dir / "ai-schemas" / f"{name}-v{PROMPT_VERSION}.json"

    def _gen_item(self) -> str | None:
        for int_flag in ("--integer", "--int"):
            argv = [
                self.fm, "schema", "object", "--name", "TrackTag",
                int_flag, "n", "--description", _DESC_N,
                int_flag, "energy", "--description", _DESC_ENERGY,
                "--string", "mood", "--description", _DESC_MOOD,
            ]
            rc, out, _err = self.runner(argv, "")
            if rc == 0 and _is_json_object(out):
                return out.strip()
        return None

    def _gen_batch(self, item_json: str) -> str | None:
        orders = (
            ["--object", "tags", "--schema", item_json, "--array"],
            ["--object", "tags", "--array", "--schema", item_json],
        )
        for tail in orders:
            argv = [self.fm, "schema", "object", "--name", "BatchTags", *tail]
            rc, out, _err = self.runner(argv, "")
            if rc == 0 and _is_json_object(out) and '"array"' in out:
                return out.strip()
        return None

    def ensure_schemas(self) -> None:
        """Create the schema files once (reused from disk afterwards)."""
        if self._schemas_ready:
            return
        self.check()
        item_p, batch_p = self._schema_path("item"), self._schema_path("batch")
        if item_p.is_file():
            self.item_schema = item_p
        if batch_p.is_file():
            self.batch_schema = batch_p
        if self.item_schema is None:
            item = self._gen_item()
            if item is None:
                self.fatal = "could not generate a schema with `fm schema object`"
                raise AiUnavailable(self.fatal)
            item_p.parent.mkdir(parents=True, exist_ok=True)
            item_p.write_text(item + "\n", encoding="utf-8")
            self.item_schema = item_p
        if self.batch_schema is None:
            batch = self._gen_batch(self.item_schema.read_text(encoding="utf-8"))
            if batch is not None:
                batch_p.write_text(batch + "\n", encoding="utf-8")
                self.batch_schema = batch_p
            else:
                self.notes.append("array schema unavailable: tagging one song per call")
        self._schemas_ready = True

    # -- respond ------------------------------------------------------
    def respond(
        self,
        tracks: Sequence[Track],
        schema: Path,
        overviews: Mapping[str, str] | None = None,
        features: "Mapping[str, FusedFeatures] | None" = None,
    ) -> str | None:
        """One `fm respond` call; the raw stdout, or None on failure.

        `overviews` maps persistent_id -> overview .txt contents;
        tracks with an entry get a Vibe notes line in the prompt.
        `features` maps persistent_id -> fused measured features.
        """
        base = [
            self.fm, "respond", "--use-case", "content-tagging", "--greedy",
            "--no-stream", "--schema", str(schema), "--instructions", INSTRUCTIONS,
            *self.extra_args,
        ]
        prompt = build_prompt(tracks, overviews, features)
        rc, out, err = self.runner(base, prompt)
        if rc != 0 and "guardrail" in err.lower():
            rc, out, err = self.runner(
                base + ["--guardrails", "permissive-content-transformations"], prompt
            )
        if rc != 0:
            self._fail_fatal(err)
            return None
        return out


def _is_json_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Flow tagger
# ---------------------------------------------------------------------------


def _stderr_log(msg: str) -> None:
    """Default log/progress sink: stderr, flushed per line.

    The flush is the point (2026-12-13): run.sh pipes stderr through
    tee into the daily log, and a buffered line would sit invisible
    until the process ends, which is exactly the silence the live
    per-song lines exist to break.
    """
    print(msg, file=sys.stderr, flush=True)


class FlowTagger:
    """Callable for prepare_flow(tagger=...): tags pool tracks, cached.

    `overviews` is an OverviewStore (song_overviews.py) or None.
    When it is set and `overviews_enabled` is true, a track with a
    cached overview .txt gets its vibe notes in the tagging prompt
    and its tag signature covers the overview text, so a song is
    re-tagged when its overview appears or changes. A track with
    no overview tags exactly as before.

    `progress` receives one live line per fetched or failed song
    (see the module docstring); it defaults to `log`, so a caller
    that silences `log` silences progress too, and the CLI passes a
    no-op progress sink under --quiet while keeping `log` for the
    stopped line, which is an error.
    """

    def __init__(
        self,
        cache: TagCache,
        client: FmClient,
        batch_size: int = 20,
        time_budget: float = 600.0,
        max_consecutive_failures: int = 3,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] | None = None,
        overviews: "OverviewStore | None" = None,
        overviews_enabled: bool = True,
        features: "FeatureStore | None" = None,
        progress: Callable[[str], None] | None = None,
    ):
        self.cache = cache
        self.client = client
        self.batch_size = max(1, batch_size)
        self.time_budget = time_budget
        self.max_failures = max(1, max_consecutive_failures)
        self.clock = clock
        self.log = log or _stderr_log
        self.progress = progress if progress is not None else self.log
        self.overviews = overviews
        self.overviews_enabled = overviews_enabled
        self.features = features
        self.stats = {"cached": 0, "tagged": 0, "failed": 0, "skipped": 0}
        self.stopped: str | None = None
        self._started = 0.0
        self._progress_done = 0
        self._progress_total = 0
        self._pending_stop: str | None = None

    def _emit_progress(self, track: Track, tag: AiTag | None) -> None:
        """One live line for a song whose fetch just resolved.

        Called the moment a batch or single retry returns, never
        batched up for the summary. The count is over songs that
        needed fetching this run, so cached songs are not in the
        total and get no line.
        """
        self._progress_done += 1
        artist = _field(track.artist, 200) or "unknown artist"
        name = _field(track.name, 200) or "unknown title"
        if tag is None:
            detail = "failed, keeping heuristic energy"
        elif tag.mood:
            detail = f"energy {tag.energy}, mood {tag.mood}"
        else:
            detail = f"energy {tag.energy}"
        self.progress(
            f"AI tag {self._progress_done}/{self._progress_total}: "
            f"{artist} - {name} ({detail})"
        )

    def _overview_for(self, track: Track) -> str | None:
        """The track's overview .txt, or None when overviews are
        off, the store is absent, or no file exists. A read error
        is a missing overview, never a tagging failure."""
        if not self.overviews_enabled or self.overviews is None:
            return None
        try:
            return self.overviews.get(track)
        except OSError:
            return None

    def _features_for(self, track: Track) -> "FusedFeatures | None":
        """The track's fused measured features, or None when no
        store is wired or nothing measured is cached. A read error
        is missing data, never a tagging failure."""
        if self.features is None:
            return None
        cache = getattr(self, "_run_features", None)
        if cache is not None and track.persistent_id in cache:
            return cache[track.persistent_id]
        try:
            fused = self.features.fused_for(track)
        except Exception:
            fused = None
        if cache is not None:
            cache[track.persistent_id] = fused
        return fused

    def _feature_hash(self, track: Track) -> str:
        fused = self._features_for(track)
        return fused.feature_hash() if fused is not None else ""

    def summary(self) -> str:
        s = self.stats
        text = (
            f"AI tags: {s['cached']} cached, {s['tagged']} new, "
            f"{s['failed']} failed, {s['skipped']} skipped"
        )
        return text + (f" (stopped: {self.stopped})" if self.stopped else "")

    def __call__(self, tracks: Sequence[Track]) -> Mapping[str, AiTag]:
        unique: dict[str, Track] = {}
        for t in tracks:
            unique.setdefault(t.persistent_id, t)
        result: dict[str, AiTag] = {}
        need: list[Track] = []
        self._run_features: dict[str, FusedFeatures | None] | None = {}
        try:
            for pid, t in unique.items():
                tag = self.cache.get(
                    t, self._overview_for(t), self._feature_hash(t)
                )
                if tag is not None:
                    result[pid] = tag
                    self.stats["cached"] += 1
                else:
                    need.append(t)
            if need:
                self._tag_missing(need, result)
            return result
        finally:
            self._run_features = None

    def _tag_missing(self, need: list[Track], result: dict[str, AiTag]) -> None:
        self._started = self.clock()
        started = self._started
        self._progress_done = 0
        self._progress_total = len(need)
        self._pending_stop = None
        try:
            self.client.ensure_schemas()
        except AiUnavailable as exc:
            self._stop(str(exc), len(need))
            return
        batch_schema = self.client.batch_schema
        failures = 0
        i = 0
        while i < len(need):
            if self.clock() - started > self.time_budget:
                self._stop("time budget reached", len(need) - i)
                break
            if failures >= self.max_failures:
                self._stop(f"{failures} failures in a row", len(need) - i)
                break
            size = self.batch_size if batch_schema is not None else 1
            chunk = need[i : i + size]
            chunk_start = i
            i += size
            got, resolved = self._tag_chunk(chunk, batch_schema)
            if got:
                failures = 0
            else:
                failures += 1
            for t, tag in got:
                self.cache.put(
                    t, tag, self._overview_for(t), self._feature_hash(t)
                )
                result[t.persistent_id] = tag
            self.stats["tagged"] += len(got)
            self.stats["failed"] += resolved - len(got)
            if got:
                self.cache.save()
            if self._pending_stop is not None:
                # Songs already fetched in this chunk stay tagged
                # (their progress lines already went out); only the
                # never-attempted remainder counts as skipped.
                self._stop(
                    self._pending_stop,
                    len(need) - chunk_start - resolved,
                )
                break

    def _tag_chunk(
        self, chunk: list[Track], batch_schema: Path | None
    ) -> tuple[list[tuple[Track, AiTag]], int]:
        """Tag one batch; retry songs the batch missed one at a time.

        Returns (tagged, resolved): resolved counts every song whose
        outcome was listed live, tagged or failed. Progress lines go
        out as each call returns: batch successes right after the
        batch, then each single retry as it lands. An AiUnavailable
        partway through sets _pending_stop instead of raising, so
        songs already fetched in the chunk are kept.
        """
        done: dict[int, AiTag] = {}
        resolved = 0
        chunk_overviews = {
            t.persistent_id: ov
            for t in chunk
            if (ov := self._overview_for(t)) is not None
        }
        chunk_features = {
            t.persistent_id: fused
            for t in chunk
            if (fused := self._features_for(t)) is not None
        }
        if batch_schema is not None and len(chunk) > 1:
            try:
                out = self.client.respond(
                    chunk, batch_schema, chunk_overviews, chunk_features
                )
            except AiUnavailable as exc:
                self._pending_stop = str(exc)
                return [], 0
            if out is not None:
                try:
                    done = validate_tags(out, list(range(1, len(chunk) + 1)))
                except ValueError:
                    done = {}
            for n in sorted(done):
                self._emit_progress(chunk[n - 1], done[n])
                resolved += 1
        for n, t in enumerate(chunk, start=1):
            if n in done:
                continue
            if self.clock() - self._started > self.time_budget:
                # A stuck model must not run a 20-call retry past the
                # budget. The rest of this chunk was counted failed
                # before live lines existed; list each one as it is
                # given up on, then the outer loop stops the run.
                for m in range(n, len(chunk) + 1):
                    if m not in done:
                        self._emit_progress(chunk[m - 1], None)
                        resolved += 1
                break
            try:
                out = self.client.respond(
                    [t], self.client.item_schema,  # type: ignore[arg-type]
                    {t.persistent_id: ov}
                    if (ov := self._overview_for(t)) is not None
                    else None,
                    {t.persistent_id: fused}
                    if (fused := self._features_for(t)) is not None
                    else None,
                )
            except AiUnavailable as exc:
                self._emit_progress(t, None)
                resolved += 1
                self._pending_stop = str(exc)
                break
            tag = None
            if out is not None:
                try:
                    tag = validate_tags(out, [1]).get(1)
                except ValueError:
                    tag = None
            if tag is not None:
                done[n] = tag
            self._emit_progress(t, tag)
            resolved += 1
        return [(chunk[n - 1], tag) for n, tag in sorted(done.items())], resolved

    def _stop(self, reason: str, remaining: int) -> None:
        self.stopped = reason
        self.stats["skipped"] += remaining
        self.log(f"AI tagging stopped: {reason}; {remaining} songs keep heuristic energy")


# ---------------------------------------------------------------------------
# Self-test (run on the Mac before turning AI on)
# ---------------------------------------------------------------------------

_SAMPLE = (
    ("Bohemian Rhapsody", "Queen", "Rock", 1975, 72.0),
    ("Get Lucky", "Daft Punk", "Electronic", 2013, 116.0),
    ("Clair de Lune", "Claude Debussy", "Classical", 1905, None),
)


def selftest(client: FmClient, out: Callable[[str], None] = print) -> bool:
    """Exercise schemas and one batch; print what happened. True if usable."""
    tracks = [
        Track(persistent_id=f"T{i}", name=n, artist=a, genre=g, year=y, bpm=b)
        for i, (n, a, g, y, b) in enumerate(_SAMPLE, start=1)
    ]
    try:
        client.ensure_schemas()
    except AiUnavailable as exc:
        out(f"FAIL: {exc}")
        return False
    out(f"item schema:  {client.item_schema}")
    out(f"batch schema: {client.batch_schema or '(none: will tag one song per call)'}")
    for note in client.notes:
        out(f"note: {note}")
    schema = client.batch_schema or client.item_schema
    subject = tracks if client.batch_schema else tracks[:1]
    first = client.respond(subject, schema)  # type: ignore[arg-type]
    if first is None:
        out(f"FAIL: `fm respond` failed ({client.fatal or 'see stderr above'})")
        return False
    out("raw reply:\n" + first.strip())
    try:
        parsed = validate_tags(first, list(range(1, len(subject) + 1)))
    except ValueError as exc:
        out(f"FAIL: reply is not usable JSON ({exc})")
        return False
    for n, t in enumerate(subject, start=1):
        tag = parsed.get(n)
        out(f"  {t.artist} - {t.name}: " + (f"energy {tag.energy}, mood {tag.mood}" if tag else "MISSING"))
    if len(parsed) != len(subject):
        out("FAIL: not every song came back exactly once")
        return False
    second = client.respond(subject, schema)  # type: ignore[arg-type]
    out("determinism (--greedy): " + ("same reply twice" if second == first else "replies differ (tags may drift between runs)"))
    out("OK: AI tagging is usable.")
    return True


def default_ai_dir() -> Path:
    override = os.environ.get("SETER_AI_DIR")
    return Path(override) if override else Path.home() / "Documents" / "SeTeRShuffle"


def ai_enabled_by_environment() -> bool:
    """SETER_AI=1/true/yes, or the marker file <ai dir>/ai-enabled exists."""
    flag = os.environ.get("SETER_AI", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return (default_ai_dir() / "ai-enabled").exists()
