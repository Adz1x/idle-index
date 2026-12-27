"""Idle Games Index — core module.

Data sources (all free, no API key):
  * https://itunes.apple.com/<cc>/rss/<chart>applications/limit=200/genre=6014/json
      Official iTunes Store top charts, filtered to Games (genre 6014).
      Chart names: topfree, toppaid, topgrossing.
  * https://itunes.apple.com/search?term=...&entity=software&country=us&limit=200
      App metadata + descriptions, used to discover and classify idle games.

Everything here is deliberately auditable: the revenue number is a MODEL,
the rank number is MEASURED. See MODEL below and /methodology on the site.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import requests

# --------------------------------------------------------------------------
# Tunables
# --------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "idle.db"
SITE_DIR = ROOT / "site"

CHARTS = ("topfree", "toppaid", "topgrossing")
CHART_LABEL = {"topfree": "Top Free", "toppaid": "Top Paid", "topgrossing": "Top Grossing"}

# Storefronts are cheap to add (3 requests each) but each one is a chart we must
# keep daily. Start with the English tier-1 set + the big EU/JP markets.
COUNTRIES = ("us", "gb", "ca", "au", "de", "fr", "jp", "kr", "br", "in")
COUNTRY_LABEL = {
    "us": "United States", "gb": "United Kingdom", "ca": "Canada",
    "au": "Australia", "de": "Germany", "fr": "France", "jp": "Japan",
    "kr": "South Korea", "br": "Brazil", "in": "India",
}

# Discovery terms. Deliberately broad — classification below is what filters.
SEARCH_TERMS = (
    "idle", "idle game", "idle tycoon", "clicker", "incremental game",
    "tycoon", "merge game", "idle simulator", "afk game", "idle rpg",
)

# --------------------------------------------------------------------------
# Revenue model (explicit, editable, honest)
# --------------------------------------------------------------------------
#
# Apple publishes no per-app revenue. Nobody's number is real. What is real is
# the chart position, which we measure daily. We convert a Games top-grossing
# rank into a daily gross *band* with a power law:
#
#     usd_per_day(rank) = ANCHOR_US * COUNTRY_MULT[cc] * rank ** -BETA
#
# Anchors are order-of-magnitude folklore from public teardowns, not truth.
# The published band is [x / BAND_FACTOR, x * BAND_FACTOR] precisely so nobody
# mistakes it for a measurement. If you have real data, edit these numbers.

ANCHOR_US = 1_500_000.0   # ~ daily GROSS revenue of the #1 top-grossing US game
BETA = 0.85               # how fast revenue decays with rank
BAND_FACTOR = 2.5         # honest uncertainty on a rank-derived estimate
CHART_DEPTH = 100         # Apple's RSS hard-caps at 100 entries/chart; also our "below threshold" line

COUNTRY_MULT = {
    "us": 1.00, "jp": 0.55, "gb": 0.30, "de": 0.24, "ca": 0.22, "au": 0.15,
    "fr": 0.18, "kr": 0.20, "br": 0.07, "in": 0.04,
}


def revenue_estimate(rank: int | None, country: str) -> dict[str, Any] | None:
    """Daily gross revenue band for a measured top-grossing rank."""
    if not rank or rank <= 0 or rank > CHART_DEPTH:
        return None
    mult = COUNTRY_MULT.get(country, 0.08)
    point = ANCHOR_US * mult * (rank ** -BETA)
    return {
        "point": point,
        "low": point / BAND_FACTOR,
        "high": point * BAND_FACTOR,
        "monthly_low": point / BAND_FACTOR * 30,
        "monthly_high": point * BAND_FACTOR * 30,
    }


def threshold_estimate(country: str) -> dict[str, float]:
    """What 'not in the top CHART_DEPTH' means: likely below this band."""
    band = revenue_estimate(CHART_DEPTH, country)
    assert band is not None
    return band


# --------------------------------------------------------------------------
# Idle-game classification — gameplay-loop phrases, not keywords
# --------------------------------------------------------------------------
#
# "Idle" is a genre of *mechanics*, and mechanics live in descriptions: the idle
# loop is offline income, the prestige reset, auto-battle, incremental upgrades.
# Counting the word "idle" caught "the idle manager" and the Portuguese phrase
# "jogos idle". Counting "tycoon" caught War Tycoon. So we match LOOPS, weight
# them by where they appear, and require evidence of an actual loop.
#
# Each rule: (regex, points, human label). Order = priority for reasons shown.

LOOP_RULES: list[tuple[str, float, str]] = [
    # --- explicit idle vocabulary, but only in genre position -----------------
    (r"\b(?:idle|clicker|incremental|afk)\b(?=[^.!?]{0,40}\b(?:game|rpg|arcade|simulator|tycoon|tapper)\b)", 2.5, "idle genre phrase"),
    # An idle game that says so plainly is the strongest single signal there is,
    # and survives SEO/damping rules: "a relaxing idle game where your coins ...".
    (r"\b(?:is|it'?s)\s+(?:a|an)\s+(?:[a-z]+\s+){0,3}idle\b|\bidle\s+(?:game|rpg|arcade|clicker)\b", 3.0, "described as an idle game"),
    (r"\b(idle|afk)\s+(progress|earnings|rewards|gameplay)\b", 2.5, "offline/idle progress loop"),
    (r"\bplay(s|ing)?\s+(even\s+)?(while|when)\s+(you'?re?\s+)?(away|offline|sleeping|closed)\b", 1.5, "progress while away"),
    (r"\boffline\s+(earnings|income|progress|rewards|production|gold|cash)\b", 2.0, "offline earnings"),
    (r"\bearn(s|ing)?\s+(even\s+)?(while|when)\b[^.]{0,30}\b(away|offline|closed|sleep\w*)\b", 1.5, "earn while away"),
    (r"\bnever\s+stop\s+working\b", 2.0, "works without you"),
    # --- prestige / reset meta-loop -----------------------------------------
    (r"\bprestige\s*(reset|system|loop|level|mechanic|shop|points|mode)?\b", 2.0, "prestige loop"),
    (r"\b(new\s+game\+|rebirth|ascend(?:sion)?)\b", 1.5, "reset-for-permanent-bonus loop"),
    # --- automation ----------------------------------------------------------
    (r"\bauto[- ]?(battle|battler|combat|tapper|clicker|clicking|tap|farming|collect)\b", 1.5, "auto-battle / auto-tap"),
    (r"\b(manager|foreman|helper|overseer)s?\b[^.]{0,40}\b(taps?|works?|earns?|collects?|runs?)\s+(for\s+you|automatically)\b", 1.5, "automation managers"),
    (r"\b(idle|passive)\s+(income|generation|production)\b", 1.5, "passive income"),
    (r"\bbuy\s+(the\s+)?(managers?|heroes|workers)\b", 1.0, "hire-to-automate"),
    # --- upgrade economy -----------------------------------------------------
    (r"\b(incremental|exponential)\s+(upgrade|growth|progress|scaling)\b", 1.5, "incremental upgrades"),
    (r"\bnumber\s+go(es)?\s+up\b|\bbigger\s+numbers\b|\bnumbers\s+go\s+up\b", 2.0, "numbers-go-up loop"),
]

# Title evidence. A genre word in the TITLE is strong *only with a loop to back
# it up* — "War Tycoon" and "Game Dev Tycoon" prove genre words alone are noise.
TITLE_STRONG = (r"\bidle\b", r"\bclicker\b", r"\bincremental\b", r"\bafk\b")
TITLE_MEDIUM = (r"\btycoon\b", r"\b(merge|simulator|sim|factory|miner|tapper|idler)\b")

# Negative evidence: phrases that describe a *different* genre sharing vocabulary.
NEGATIVE_RULES: list[tuple[str, float, str]] = [
    (r"\b(real[- ]?time|live)\s+(strategy|pvp|multiplayer)\b", 2.0, "live strategy, not idle"),
    (r"\b(real\s+)?world\s+map\b[^.]{0,80}\b(pvp|conquer|enemy)\b", 2.0, "conquest/strategy, not idle"),
    (r"\b(idle|afk)\s+(manager|staff|worker|employees?|driver)\b", 3.0, "“idle” used as an adjective"),
    # Store listings often dump SEO keywords: "Fans of idle and clicker games"
    # says nothing about THIS game. A genre phrase only counts in descriptive
    # position, not inside a "for fans of / similar to" comparison.
    (r"\b(fans?\s+of|similar\s+to|if\s+you\s+(like|love)|reminds?\s+you\s+of|like\s+other)\b"
     r"[^.!?]{0,80}\bfans?\s+of\b[^.!?]{0,40}\b(idle|clicker|incremental|tycoon)\b", 2.5, "SEO keyword dump, not a mechanic"),
    # Third-person singular ("the game features idle progress") is a mechanic;
    # first person ("you can play idle ... tycoon") is a feature list.
    (r"\byou\s+(can\s+|may\s+)?(play|enjoy|try|become)\b[^.!?]{0,40}\b(idle|afk)\b", 2.0, "“idle” in a feature list"),
    # Another language's genre list ("jogos de comida, idle, simulador e tycoon")
    # is a category menu, not a description of this game's loop.
    (r"\b(\w+,\s+){2,}(idle|clicker|incremental)\b", 2.5, "genre list, not a mechanic"),
    (r"\b(jogos?|jeux|spiele|giochi|juegos)\s+(de|des|di|del)\b[^.!?]{0,60}\b(idle|tycoon|clicker)\b", 2.5, "foreign genre list"),
]

# A game must show at least one real LOOP or an unmistakable title to get in,
# no matter how many genre words it sprinkles.
MIN_SCORE = 2.5
COMPILED_LOOPS = [(re.compile(p, re.I), pts, label) for p, pts, label in LOOP_RULES]
COMPILED_NEG = [(re.compile(p, re.I), pts, label) for p, pts, label in NEGATIVE_RULES]


def _pretty(pattern: str) -> str:
    """Readable label for a title pattern: `\\bidle\\b` -> 'idle'."""
    pattern = pattern.replace("\\b", "")
    return re.sub(r"[\\^$|()?*+]", "", pattern)


def classify(name: str, description: str) -> tuple[float, list[str]]:
    """Score how confidently this is an idle/incremental game.

    Returns (score, reasons). Score >= MIN_SCORE is included, and the reasons are
    printed on every app page — inclusion is never a black box.

    Scoring: a strong genre word in the title is 3.0; otherwise up to 1.0 for a
    medium genre word. Description loop phrases add up to 4.0 (diminishing:
    2.5, 1.5, 1.0, 0.75, 0.5...). Negative phrases subtract. Because the loops
    are what actually define the genre, MIN_SCORE needs a loop unless the title
    is unambiguous.
    """
    title = (name or "").lower()
    desc = (description or "").lower()
    score = 0.0
    reasons: list[str] = []

    title_strong = next((p for p in TITLE_STRONG if re.search(p, title)), None)
    m = None if title_strong else next((p for p in TITLE_MEDIUM if re.search(p, title)), None)
    if title_strong:
        score += 3.0
        reasons.append(f"title: {_pretty(title_strong)}")
    elif m:
        score += 1.0
        reasons.append(f"title: {_pretty(m)}")

    loop_points = 0.0
    loop_labels: list[str] = []
    for rx, pts, label in COMPILED_LOOPS:
        if rx.search(desc):
            # diminishing returns so keyword stuffing can't beat a real loop
            scaled = pts * (1.0, 0.6, 0.4, 0.3, 0.25)[min(len(loop_labels), 4)]
            loop_points += scaled
            if label not in loop_labels:
                loop_labels.append(label)
    if loop_points:
        score += min(4.0, loop_points)
        reasons.append("mechanics: " + ", ".join(loop_labels[:3]))

    for rx, penalty, label in COMPILED_NEG:
        if rx.search(desc):
            score -= penalty
            reasons.append(f"− {label}")

    # A genre word in the title is not self-sufficient evidence: "War Tycoon" and
    # "Game Dev Tycoon" are management sims. Titles only confirm a loop; "idle"
    # and "afk" are the two that are unambiguous enough to stand alone.
    if not loop_labels and not (title_strong in (r"\bidle\b", r"\bafk\b")):
        score = min(score, 1.0)
        if title_strong or m:
            reasons.append("no idle loop described in the listing")

    return round(max(0.0, score), 2), reasons


def has_loop(description: str) -> bool:
    return any(rx.search(description or "") for rx, _, _ in COMPILED_LOOPS)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "IdleGamesIndex/1.0 (open research index; contact: aram)",
    "Accept": "application/json",
})


def http_json(url: str, tries: int = 3) -> Any:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            resp = SESSION.get(url, timeout=25)
            if resp.status_code == 429:
                time.sleep(2 + attempt * 3)
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # noqa: BLE001 - retried below
            last = exc
            time.sleep(1 + attempt * 2)
    raise RuntimeError(f"GET failed after {tries} tries: {url}") from last


def _first_link(entry: dict[str, Any]) -> str:
    """RSS shape is inconsistent: link is sometimes a dict, sometimes a list."""
    link = entry.get("link")
    if isinstance(link, dict):
        return link.get("attributes", {}).get("href", "")
    if isinstance(link, list) and link:
        first = link[0]
        if isinstance(first, dict):
            if "attributes" in first:
                return first["attributes"].get("href", "")
            return first.get("href", "")
    return ""


def fetch_chart(country: str, chart: str, limit: int = CHART_DEPTH) -> list[dict[str, Any]]:
    """One storefront chart, Games only. Returns ranked rows."""
    url = (
        f"https://itunes.apple.com/{country}/rss/{chart}applications"
        f"/limit={limit}/genre=6014/json"
    )
    data = http_json(url)
    rows = []
    for idx, entry in enumerate(data.get("feed", {}).get("entry", []) or [], start=1):
        app_id = entry.get("id", {}).get("attributes", {}).get("im:id")
        if not app_id:
            continue
        images = entry.get("im:image") or []
        rows.append({
            "rank": idx,
            "app_id": str(app_id),
            "name": entry.get("im:name", {}).get("label", ""),
            "dev": entry.get("im:artist", {}).get("label", ""),
            "icon": images[-1]["label"] if images else "",
            "url": _first_link(entry),
            "description": entry.get("summary", {}).get("label", ""),
        })
    return rows


def fetch_search(term: str, country: str = "us", limit: int = 200) -> list[dict[str, Any]]:
    url = (
        "https://itunes.apple.com/search"
        f"?term={requests.utils.quote(term)}&country={country}"
        f"&entity=software&limit={limit}"
    )
    data = http_json(url)
    return data.get("results", []) or []


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
    id TEXT PRIMARY KEY,
    name TEXT, dev TEXT, bundle TEXT, icon TEXT, url TEXT,
    price REAL, rating_count INTEGER, rating_avg REAL,
    released TEXT, updated TEXT, genre TEXT,
    description TEXT, score REAL, reasons TEXT,
    first_seen TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS ranks (
    app_id TEXT NOT NULL, day TEXT NOT NULL, country TEXT NOT NULL,
    chart TEXT NOT NULL, rank INTEGER NOT NULL,
    PRIMARY KEY (app_id, day, country, chart)
);
CREATE INDEX IF NOT EXISTS idx_ranks_slice ON ranks (day, country, chart, rank);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def upsert_app(con: sqlite3.Connection, app: dict[str, Any], day: str) -> None:
    con.execute(
        """
        INSERT INTO apps (id, name, dev, bundle, icon, url, price, rating_count,
                          rating_avg, released, updated, genre, description,
                          score, reasons, first_seen, last_seen)
        VALUES (:id,:name,:dev,:bundle,:icon,:url,:price,:rating_count,
                :rating_avg,:released,:updated,:genre,:description,
                :score,:reasons,:day,:day)
        ON CONFLICT(id) DO UPDATE SET
            name=excluded.name,
            dev=excluded.dev,
            icon=COALESCE(NULLIF(excluded.icon,''), apps.icon),
            url=COALESCE(NULLIF(excluded.url,''), apps.url),
            price=COALESCE(excluded.price, apps.price),
            rating_count=COALESCE(excluded.rating_count, apps.rating_count),
            rating_avg=COALESCE(excluded.rating_avg, apps.rating_avg),
            released=COALESCE(NULLIF(excluded.released,''), apps.released),
            updated=COALESCE(NULLIF(excluded.updated,''), apps.updated),
            genre=COALESCE(NULLIF(excluded.genre,''), apps.genre),
            description=COALESCE(NULLIF(excluded.description,''), apps.description),
            score=MAX(COALESCE(excluded.score,0), COALESCE(apps.score,0)),
            reasons=COALESCE(NULLIF(excluded.reasons,''), apps.reasons),
            last_seen=excluded.last_seen
        """,
        {
            "id": app["id"], "name": app.get("name", ""), "dev": app.get("dev", ""),
            "bundle": app.get("bundle", ""), "icon": app.get("icon", ""),
            "url": app.get("url", ""), "price": app.get("price"),
            "rating_count": app.get("rating_count"), "rating_avg": app.get("rating_avg"),
            "released": app.get("released", ""), "updated": app.get("updated", ""),
            "genre": app.get("genre", ""), "description": app.get("description", ""),
            "score": app.get("score"), "reasons": app.get("reasons", ""),
            "day": day,
        },
    )


def upsert_rank(con: sqlite3.Connection, app_id: str, day: str,
                country: str, chart: str, rank: int) -> None:
    con.execute(
        "INSERT OR REPLACE INTO ranks (app_id, day, country, chart, rank) "
        "VALUES (?,?,?,?,?)",
        (app_id, day, country, chart, rank),
    )


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def meta_get(con: sqlite3.Connection, key: str) -> str | None:
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def meta_set(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))
