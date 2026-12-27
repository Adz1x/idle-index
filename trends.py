"""Rewrite detection: what changes between two rank snapshots.

An idle game's chart position is a noisy daily number. What matters is the trend:
who's climbing, who's sliding, who appeared. This module turns two days of
snapshots into those answers, and is reused by build.py (climbers board) and the
weekly email/digest.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any


@dataclass
class Move:
    app_id: str
    name: str
    dev: str
    icon: str
    country: str
    now: int | None        # top-grossing rank today (None = not on the chart)
    before: int | None     # top-grossing rank N days ago
    days: int

    @property
    def delta(self) -> int | None:
        """Positive = climbed (rank number decreased is bad... here: smaller is better)."""
        if self.now is None or self.before is None:
            return None
        return self.before - self.now

    @property
    def status(self) -> str:
        if self.before is None and self.now is not None:
            return "new"
        if self.before is not None and self.now is None:
            return "dropped"
        return "moved"


def ranks_for(con: sqlite3.Connection, country: str, day: str,
              chart: str = "topgrossing") -> dict[str, int]:
    rows = con.execute(
        "SELECT app_id, rank FROM ranks WHERE country=? AND chart=? AND day=?",
        (country, chart, day),
    )
    return {r["app_id"]: r["rank"] for r in rows}


def available_days(con: sqlite3.Connection, country: str = "us") -> list[str]:
    rows = con.execute(
        "SELECT DISTINCT day FROM ranks WHERE country=? ORDER BY day", (country,)
    )
    return [r["day"] for r in rows]


def movers(con: sqlite3.Connection, country: str, window: int = 7) -> dict[str, list[Move]]:
    """Compare the latest snapshot with the one `window` days earlier.

    Returns {"climbers": [...], "sliders": [...], "new": [...], "dropped": [...]}.
    Falls back to the oldest available snapshot when history is shorter than
    `window`, and reports the real gap in Move.days so the UI can't lie.
    """
    days = available_days(con, country)
    if len(days) < 2:
        return {"climbers": [], "sliders": [], "new": [], "dropped": [], "days": []}

    latest = days[-1]
    target = max(1, len(days) - 1 - window) if len(days) > window else 0
    baseline = days[target]
    gap = len(days) - 1 - target

    now = ranks_for(con, country, latest)
    before = ranks_for(con, country, baseline)
    meta = {
        r["id"]: r for r in con.execute("SELECT id, name, dev, icon FROM apps")
    }

    out: dict[str, Any] = {"climbers": [], "sliders": [], "new": [], "dropped": [],
                           "days": [baseline, latest], "window": gap}
    for app_id in set(now) | set(before):
        info = meta.get(app_id)
        if not info:
            continue
        mv = Move(app_id, info["name"], info["dev"] or "", info["icon"] or "",
                  country, now.get(app_id), before.get(app_id), gap)
        if mv.status == "new":
            out["new"].append(mv)
        elif mv.status == "dropped":
            out["dropped"].append(mv)
        elif mv.delta and mv.delta > 0:
            out["climbers"].append(mv)
        elif mv.delta and mv.delta < 0:
            out["sliders"].append(mv)

    out["climbers"].sort(key=lambda m: m.delta, reverse=True)
    out["sliders"].sort(key=lambda m: m.delta)
    out["new"].sort(key=lambda m: m.now or 9999)
    return out
