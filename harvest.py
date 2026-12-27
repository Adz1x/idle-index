"""Harvest daily idle-games rank snapshots into SQLite.

Usage:
    python harvest.py                     # discover + snapshot default storefronts
    python harvest.py --countries us,gb    # fewer storefronts
    python harvest.py --skip-discovery     # charts only (fast, no search quota)
    python harvest.py --no-snapshot        # rebuild the idle universe only
"""

from __future__ import annotations

import argparse
import time
from typing import Any

import idleindex as ix


def discover(con, country: str = "us", limit: int = 200) -> tuple[int, int]:
    """Find idle games via the free search API; classify and store."""
    seen: dict[str, dict[str, Any]] = {}
    for term in ix.SEARCH_TERMS:
        try:
            results = ix.fetch_search(term, country=country, limit=limit)
        except RuntimeError as exc:
            print(f"  ! search '{term}' failed: {exc}")
            continue
        for app in results:
            # search results expose primaryGenreName but not genreId
            if app.get("primaryGenreName") != "Games":
                continue
            seen[str(app["trackId"])] = app
        time.sleep(0.3)

    kept = 0
    for app_id, app in seen.items():
        score, reasons = ix.classify(app.get("trackName", ""), app.get("description", ""))
        if score < ix.MIN_SCORE:
            continue
        kept += 1
        ix.upsert_app(con, {
            "id": app_id,
            "name": app.get("trackName", ""),
            "dev": app.get("sellerName") or app.get("artistName", ""),
            "bundle": app.get("bundleId", ""),
            "icon": app.get("artworkUrl100", ""),
            "url": app.get("trackViewUrl", ""),
            "price": app.get("price"),
            "rating_count": app.get("userRatingCount"),
            "rating_avg": app.get("averageUserRating"),
            "released": (app.get("releaseDate") or "")[:10],
            "updated": (app.get("currentVersionReleaseDate") or "")[:10],
            "genre": app.get("primaryGenreName", ""),
            "description": (app.get("description") or "")[:1200],
            "score": score,
            "reasons": "; ".join(reasons),
        }, ix.today_utc())
    con.commit()
    return len(seen), kept


def snapshot(con, countries: list[str], limit: int, day: str) -> dict[str, int]:
    """Pull every chart for every storefront and store ranks."""
    counts = {"charts": 0, "rows": 0, "new_apps": 0}
    for cc in countries:
        for chart in ix.CHARTS:
            try:
                rows = ix.fetch_chart(cc, chart, limit=limit)
            except RuntimeError as exc:
                print(f"  ! {cc}/{chart} failed: {exc}")
                continue
            counts["charts"] += 1
            for row in rows:
                known = con.execute(
                    "SELECT 1 FROM apps WHERE id=?", (row["app_id"],)
                ).fetchone()
                if not known:
                    # A charting app we've never classified: score it now so the
                    # index stays complete, and keep it only if it looks idle.
                    score, reasons = ix.classify(row["name"], row["description"])
                    if score < ix.MIN_SCORE:
                        continue
                    counts["new_apps"] += 1
                    ix.upsert_app(con, {
                        "id": row["app_id"], "name": row["name"], "dev": row["dev"],
                        "icon": row["icon"], "url": row["url"],
                        "description": row["description"][:1200],
                        "score": score, "reasons": "; ".join(reasons),
                    }, day)
                ix.upsert_rank(con, row["app_id"], day, cc, chart, row["rank"])
                counts["rows"] += 1
            con.commit()
            time.sleep(0.3)
        print(f"  {cc}: ok")
    return counts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--countries", default=",".join(ix.COUNTRIES))
    ap.add_argument("--limit", type=int, default=ix.CHART_DEPTH)
    ap.add_argument("--skip-discovery", action="store_true")
    ap.add_argument("--no-snapshot", action="store_true")
    ap.add_argument("--db", default=str(ix.DB_PATH))
    args = ap.parse_args()

    countries = [c.strip().lower() for c in args.countries.split(",") if c.strip()]
    day = ix.today_utc()
    con = ix.connect(args.db)

    if not args.skip_discovery:
        print(f"[discover] search terms on us storefront")
        found, kept = discover(con)
        print(f"[discover] {found} games scanned, {kept} classified as idle")

    if not args.no_snapshot:
        print(f"[snapshot] {day} — {len(countries)} storefronts × {len(ix.CHARTS)} charts")
        counts = snapshot(con, countries, args.limit, day)
        print(f"[snapshot] {counts['charts']} charts, {counts['rows']} rank rows, "
              f"{counts['new_apps']} new apps discovered from charts")

    ix.meta_set(con, "last_harvest", day)
    total = con.execute("SELECT COUNT(*) c FROM apps").fetchone()["c"]
    ranks = con.execute("SELECT COUNT(*) c FROM ranks").fetchone()["c"]
    print(f"[db] {total} apps, {ranks} rank rows")
    con.close()


if __name__ == "__main__":
    main()
