"""Backfill a short rank history from free third-party archives (best-effort).

The only real source of truth for a rank at time T is a capture at time T. This
script scrapes what public archives kept, so day one of the index isn't an empty
chart. Render whatever it finds as APPROXIMATE — never mix it into measured data
without a label.

    python backfill.py --app 6757722046
"""

from __future__ import annotations

import argparse
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests

import idleindex as ix

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
})


def appfigures_history(app_id: str) -> list[tuple[str, int]]:
    """Appfigures keeps a public rank-history page per app. Best-effort scrape."""
    urls = [
        f"https://appfigures.com/app/{app_id}",
        f"https://appfigures.com/_next/data/{app_id}.json",
    ]
    out: list[tuple[str, int]] = []
    for url in urls:
        try:
            r = SESSION.get(url, timeout=25)
        except requests.RequestException:
            continue
        if r.status_code != 200:
            continue
        # Rank series show up as inline JSON: {"date":"2026-11-02","rank":41}
        for m in re.finditer(
            r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})[^"]*"\s*,\s*"ranks?"\s*:\s*(\d+)', r.text
        ):
            out.append((m.group(1), int(m.group(2))))
        if out:
            break
    return out


def seed_synthetic_not_allowed() -> None:
    raise SystemExit(
        "Refusing to fabricate history. Ranks must be measured — either wait for "
        "the daily harvester to accumulate days, or import a real archive below."
    )


def import_csv(path: str, app_id: str, country: str, chart: str = "topgrossing") -> int:
    """Import `day,rank` rows from a CSV you trust (e.g. exported archive)."""
    con = ix.connect()
    n = 0
    for line in open(path, encoding="utf-8").read().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        day, rank = line.split(",")[:2]
        date.fromisoformat(day.strip())
        ix.upsert_app(con, {"id": app_id, "name": app_id, "reasons": "imported archive"},
                      day.strip())
        ix.upsert_rank(con, app_id, day.strip(), country, chart, int(rank))
        n += 1
    con.commit()
    con.close()
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True, help="App Store id")
    ap.add_argument("--csv", help="path to day,rank CSV")
    ap.add_argument("--country", default="us")
    args = ap.parse_args()

    if args.csv:
        print(f"imported {import_csv(args.csv, args.app, args.country)} rows")
        return

    pts = appfigures_history(args.app)
    if not pts:
        print("Appfigures returned nothing usable for this app "
              "(they render charts client-side and rate-limit). Nothing imported.")
        print("Options: wait for the harvester, or import a CSV archive.")
        return
    con = ix.connect()
    for day, rank in pts:
        ix.upsert_rank(con, args.app, day, args.country, "topgrossing", rank)
    con.commit()
    con.close()
    print(f"imported {len(pts)} approximate points — label them as such on the site")


if __name__ == "__main__":
    main()
