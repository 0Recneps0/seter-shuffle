"""Song overviews: short vibe-first .txt files for the AI tagger.

Spencer (2026-12-03): the on-device model cannot search the web, so
it tags from title/artist/genre/year/BPM alone and guesses wrong on
songs it does not know. These overviews give it something to read:
one .txt per song, fetched from free sources that need no API key,
describing what the song SOUNDS like — mood, energy, feel, tempo
character — so the tagger can place it on Flow's energy curve.
Facts (album, year) are secondary and kept to one short line.

Sources (key-free only; Spencer scrapped BPM enrichment in
2026-10-28 because it needed a key, and this must never need one):
- Wikipedia's REST summary API for the overview text: the song's
  article when one exists, falling back to the artist's article.
- MusicBrainz for genre tags only (the dump already knows the
  album and year, so no release lookup is needed).

Design rules (same spirit as ai_tags.py):

- READ-ONLY ENRICHMENT. Fetching writes .txt files under the AI
  state dir and nothing else; it never touches a playlist, a tag,
  or the library. Tagging with an overview is still fail-soft:
  a missing overview means tagging works exactly as before.
- VIBE FIRST. The file leads with how the song sounds; the
  extract is trimmed to the sentences that describe sound, mood,
  energy or tempo, not the chart positions or the recording
  trivia. The tagger prompt presents the overview as vibe context
  for Flow sequencing, and facts like year stay secondary there too.
- POLITE AND BOUNDED. Wikipedia gets a descriptive User-Agent
  and a short pause between requests; MusicBrainz gets its
  one-request-per-second rule. A fetch that fails (offline, no
  article, rate-limited) skips that song and moves on: it never
  crashes, never blocks tagging, and never retries in a loop.
- CACHED BY SONG. One file per artist - title slug. The fetcher
  only fetches songs with no cached .txt, so a re-run is cheap,
  and deleting a .txt is how a song gets re-fetched.

Standard library only. HTTP goes through an injectable getter so
tests never touch the network.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .tracks import Track

# Test hooks only (never set by a real run): point the fetcher at a
# local server instead of the public APIs.
WIKIPEDIA_BASE = os.environ.get(
    "SETER_OVERVIEW_WIKIPEDIA_BASE",
    "https://en.wikipedia.org/api/rest_v1/page/summary/",
)
MUSICBRAINZ_BASE = os.environ.get(
    "SETER_OVERVIEW_MUSICBRAINZ_BASE", "https://musicbrainz.org/ws/2/"
)

_USER_AGENT = "SeTeRShuffle/4.0 (local Apple Music helper)"
_WIKI_DELAY = 0.5   # polite pause between Wikipedia requests
_MB_DELAY = 1.0     # MusicBrainz asks for at most one request per second
_VIBE_MAX_CHARS = 700
_PROMPT_MAX_CHARS = 300

# Words that mark a sentence as describing what a song sounds like:
# tempo, texture, mood, energy, instruments, production. A sentence
# with none of these is usually chart trivia or recording history,
# which the tagger does not need.
_VIBE_WORDS = frozenset(
    """
    tempo beat rhythm rhythmic melody melodic mood moods energy energetic
    calm mellow aggressive dark bright dance danceable slow fast driving
    atmospheric haunting uplifting melancholic melancholy dreamy raw
    polished heavy soft loud sparse lush groove groovy hook chorus verse
    vocal vocals guitar synth synthesizer piano drums drum bass
    production anthemic epic intimate brooding euphoric somber joyful
    tense relaxed hypnotic soaring stripped acoustic electric distorted
    reverb falsetto harmony harmonies ballad upbeat downtempo funky
    soulful gritty shimmering sweeping pounding gentle fierce tender
    wild smooth punchy ethereal cinematic nostalgic defiant yearning
    pulsing throbbing crashing whisper whispered scream chant anthem
    riff riffing bassline beat-driven mid-tempo up-tempo laid-back
    high-energy low-key minimal maximalist orchestral choral gospel
    bluesy jazzy rocky poppy catchy infectious sultry sensual
    melancholia euphoria introspective anthemic
    """.split()
)

# (url, headers) -> (status, body). Raises on network failure.
HttpGet = Callable[[str, Mapping[str, str]], "tuple[int, str]"]


def default_http_get(url: str, headers: Mapping[str, str]) -> tuple[int, str]:
    """Real urllib GET. Raises on network failure; the caller treats
    any raise as a miss, never as a fatal error."""
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def overview_slug(artist: str, title: str) -> str:
    """Filesystem-safe file stem for "artist - title".

    Lowercased, accents folded, runs of non-alphanumerics become one
    hyphen, capped so the filename stays short. Two spellings of the
    same song slug the same way, so a re-fetch finds the same file.
    """
    raw = f"{artist} - {title}"
    folded = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
    return slug[:100] or "unknown-song"


def list_overview_filenames(root: str | Path) -> frozenset[str]:
    """Return existing `.txt` filenames under `root` in one `scandir` pass.

    Strictly read-only and fail-soft: returns an empty frozenset if `root`
    is missing or unreadable. Checking `entry.is_file()` via `os.scandir()`
    avoids extra `stat()` syscalls per regular file on macOS and Linux.
    """
    names: set[str] = set()
    try:
        with os.scandir(root) as it:
            for entry in it:
                if not entry.name.endswith(".txt"):
                    continue
                try:
                    if entry.is_file():
                        names.add(entry.name)
                except OSError:
                    continue
    except OSError:
        return frozenset()
    return frozenset(names)


class OverviewStore:
    """One .txt per song under a root directory (the AI state dir)."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def path_for(self, track: Track) -> Path:
        return self.root / (overview_slug(track.artist, track.name) + ".txt")

    def get(self, track: Track) -> str | None:
        try:
            text = self.path_for(track).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            return None
        return text or None

    def exists(self, track: Track) -> bool:
        return self.get(track) is not None

    def put(self, track: Track, text: str) -> None:
        """Atomic write, same pattern as TagCache.save: a crash never
        leaves a half-written overview behind."""
        path = self.path_for(track)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text.rstrip("\n") + "\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# ---------------------------------------------------------------------------
# Vibe-first trimming
# ---------------------------------------------------------------------------


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _sentences(text: str) -> list[str]:
    parts = _SENTENCE_END.split(" ".join(text.split()))
    return [p.strip() for p in parts if p.strip()]


def _vibe_score(sentence: str) -> int:
    words = set(re.findall(r"[a-z][a-z-]+", sentence.lower()))
    return len(words & _VIBE_WORDS)


def pick_vibe_sentences(extract: str, max_chars: int = _VIBE_MAX_CHARS) -> str:
    """Keep the extract's sentences that describe sound, mood, energy
    or tempo, in their original order, up to max_chars.

    Always keeps at least one sentence: if nothing scores (a stub
    article, or an extract written entirely as chart trivia), the
    first two sentences stand, so the file still says what the song
    is instead of standing empty.
    """
    sentences = _sentences(extract)
    if not sentences:
        return ""
    scored = [(s, _vibe_score(s)) for s in sentences]
    kept = [s for s, score in scored if score > 0]
    if not kept:
        kept = sentences[:2]
    out: list[str] = []
    total = 0
    for sentence in kept:
        add = len(sentence) + (1 if out else 0)
        if out and total + add > max_chars:
            break
        out.append(sentence)
        total += add
    return " ".join(out)


def overview_vibe_line(text: str, max_chars: int = _PROMPT_MAX_CHARS) -> str:
    """The one line of an overview .txt that goes into a tagging
    prompt: the Vibe section, flattened and capped. Falls back to
    the first lines of the file when it has no Vibe section (an
    older or hand-written file)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    vibe = ""
    for i, line in enumerate(lines):
        if line.lower().startswith("vibe:"):
            vibe = line[5:].strip()
            # A Vibe section can wrap: keep following lines until
            # the next labeled section.
            for nxt in lines[i + 1 :]:
                if re.match(r"^[A-Za-z ]+:", nxt):
                    break
                vibe += " " + nxt
            break
    if not vibe:
        vibe = " ".join(lines[1:]) if len(lines) > 1 else (lines[0] if lines else "")
    return " ".join(vibe.split())[:max_chars]


def build_overview_text(
    artist: str,
    title: str,
    album: str | None,
    year: int | None,
    genres: Sequence[str],
    extract: str,
    source_url: str,
    about_artist: bool = False,
) -> str:
    """Format one overview file: vibe first, facts brief.

    `extract` is the Wikipedia summary text; `about_artist` marks
    the artist-page fallback, so the file never pretends an artist
    bio is a description of the song itself.
    """
    lines = [f"{artist} - {title}", ""]
    if genres:
        lines.append("Sounds like: " + ", ".join(genres[:3]))
    vibe = pick_vibe_sentences(extract)
    if vibe:
        if about_artist:
            lines.append("Vibe (about the artist, no song article exists): " + vibe)
        else:
            lines.append("Vibe: " + vibe)
    facts = []
    if album:
        facts.append(album)
    if year:
        facts.append(str(year))
    if facts:
        lines.append("Facts: " + ", ".join(facts))
    lines.append("Source: " + source_url)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Fetching (Wikipedia + MusicBrainz, key-free)
# ---------------------------------------------------------------------------


def _wiki_title(title: str) -> str:
    return urllib.parse.quote(title.replace(" ", "_"))


def _fetch_wikipedia_summary(
    title: str, http_get: HttpGet
) -> dict | None:
    """One Wikipedia summary lookup. Returns the parsed JSON on a
    real article, None on a miss, a disambiguation page, or any
    HTTP/network failure (the caller tries the next title)."""
    url = WIKIPEDIA_BASE + _wiki_title(title)
    try:
        status, body = http_get(url, {"User-Agent": _USER_AGENT})
    except Exception:
        return None
    if status != 200:
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("type") == "disambiguation":
        return None
    if not data.get("extract"):
        return None
    return data


def _is_song_page(data: dict, artist: str, title: str) -> bool:
    """A Wikipedia page is the song's article when its description
    calls it a song, or its extract names the artist. A bare title
    like "Yellow" can be a colour, a film, or an album: those pages
    fail this check and the fetcher moves on instead of filing a
    wrong overview."""
    description = str(data.get("description") or "").lower()
    if "song" in description:
        return True
    extract = str(data.get("extract") or "")
    if artist and artist.lower() in extract.lower():
        return True
    return False


def _page_url(data: dict, title: str) -> str:
    try:
        return str(data["content_urls"]["desktop"]["page"])
    except (KeyError, TypeError):
        return "https://en.wikipedia.org/wiki/" + _wiki_title(title)


def _fetch_genres(
    artist: str, title: str, http_get: HttpGet
) -> list[str]:
    """MusicBrainz genre tags for a recording, best 3 by vote.
    Any failure (offline, no match, rate-limited) is an empty
    list: genres enrich the file, they never gate it."""
    query = (
        'recording:"' + title.replace('"', "") + '"'
        ' AND artist:"' + artist.replace('"', "") + '"'
    )
    url = (
        MUSICBRAINZ_BASE
        + "recording/?query="
        + urllib.parse.quote(query)
        + "&fmt=json&limit=5"
    )
    try:
        status, body = http_get(url, {"User-Agent": _USER_AGENT})
    except Exception:
        return []
    if status != 200:
        return []
    try:
        data = json.loads(body)
    except ValueError:
        return []
    tags: dict[str, int] = {}
    for recording in data.get("recordings", []) if isinstance(data, dict) else []:
        if not isinstance(recording, dict):
            continue
        for tag in recording.get("tags", []) or []:
            if isinstance(tag, dict) and tag.get("name"):
                tags[str(tag["name"])] = max(
                    tags.get(str(tag["name"]), 0), int(tag.get("count") or 0)
                )
        if tags:
            break  # the first recording with tags is the best match
    ranked = sorted(tags.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _count in ranked[:3]]


def fetch_overview(
    track: Track,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
) -> str | None:
    """Fetch one song's overview text, or None when no usable
    article exists or the network fails. Never raises for a bad
    article or a failed request: a song with no overview simply
    keeps tagging as before."""
    if not track.artist.strip() or not track.name.strip():
        return None
    get = http_get or default_http_get
    doze = sleep or _default_sleep
    artist, title = track.artist.strip(), track.name.strip()
    page: dict | None = None
    about_artist = False
    for candidate in (
        f"{title} ({artist} song)",
        f"{title} (song)",
        title,
    ):
        page = _fetch_wikipedia_summary(candidate, get)
        if page is not None and _is_song_page(page, artist, title):
            break
        page = None
        doze(_WIKI_DELAY)
    if page is None:
        # No song article: the artist's article still says what
        # their music sounds like, which is what the tagger needs.
        page = _fetch_wikipedia_summary(artist, get)
        if page is None:
            return None
        about_artist = True
    doze(_MB_DELAY)
    genres = _fetch_genres(artist, title, get)
    return build_overview_text(
        artist=artist,
        title=title,
        album=track.album or None,
        year=track.year,
        genres=genres,
        extract=str(page.get("extract") or ""),
        source_url=_page_url(page, title),
        about_artist=about_artist,
    )


def _default_sleep(seconds: float) -> None:
    import time

    time.sleep(seconds)


# ---------------------------------------------------------------------------
# Backfill
# ---------------------------------------------------------------------------


def fetch_missing_overviews(
    tracks: Sequence[Track],
    store: OverviewStore,
    http_get: HttpGet | None = None,
    sleep: Callable[[float], None] | None = None,
    limit: int | None = None,
    log: Callable[[str], None] | None = None,
    progress: Callable[[int, int, str, str], None] | None = None,
) -> dict[str, int]:
    """Fetch overviews only for songs with no cached .txt.

    Returns {"checked", "cached", "fetched", "failed", "skipped"}.
    Same song twice in the dump (two library copies) is fetched
    once. A song with no artist or title is skipped, never
    fetched. `limit` caps how many songs are fetched this run, so
    a big library can be backfilled in chunks. Never raises for a
    per-song failure: the song is counted failed and the run moves
    on.
    """
    stats = {"checked": 0, "cached": 0, "fetched": 0, "failed": 0, "skipped": 0}
    available = list_overview_filenames(store.root)
    seen: set[tuple[str, str]] = set()
    missing: list[Track] = []
    for track in tracks:
        key = (track.artist.strip().casefold(), track.name.strip().casefold())
        if key in seen:
            continue
        seen.add(key)
        stats["checked"] += 1
        if not track.artist.strip() or not track.name.strip():
            stats["skipped"] += 1
            continue
        if (
            available
            and (overview_slug(track.artist, track.name) + ".txt") in available
            and store.exists(track)
        ):
            stats["cached"] += 1
            continue
        missing.append(track)
    total = len(missing)
    fetched = 0
    for idx, track in enumerate(missing, start=1):
        if limit is not None and fetched >= limit:
            break
        label = f"{track.artist} - {track.name}"
        try:
            text = fetch_overview(track, http_get=http_get, sleep=sleep)
        except Exception as exc:  # a fetcher bug must not kill the run
            if log is not None:
                log(f"overview fetch failed for {track.artist} - {track.name}: {exc}")
            text = None
        if text is None:
            stats["failed"] += 1
            if progress is not None:
                progress(idx, total, label, "failed")
            continue
        try:
            store.put(track, text)
        except OSError as exc:
            if log is not None:
                log(f"overview save failed for {track.artist} - {track.name}: {exc}")
            stats["failed"] += 1
            if progress is not None:
                progress(idx, total, label, "failed")
            continue
        fetched += 1
        stats["fetched"] += 1
        if progress is not None:
            progress(idx, total, label, "fetched")
    return stats
