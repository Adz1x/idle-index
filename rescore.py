"""Re-score every stored app with the current classifier. Run after editing rules.

    python rescore.py            # dry run: show what would be evicted
    python rescore.py --apply    # drop newly-disqualified apps (rows + rank history)
"""

import argparse

import idleindex as ix


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--save-descriptions", action="store_true",
                    help="re-fetch each app's full description before scoring "
                         "(slower; fixes entries stored with a truncated listing)")
    args = ap.parse_args()

    con = ix.connect()
    if args.save_descriptions:
        # Only apps that actually appear on a chart need an accurate verdict, and
        # only entries stored from a truncated chart listing need re-fetching.
        print("re-fetching full descriptions for charted apps...")
        targets = con.execute(
            "SELECT DISTINCT a.id, a.name FROM apps a JOIN ranks r ON r.app_id = a.id"
        ).fetchall()
        for i, app in enumerate(targets, 1):
            try:
                res = ix.fetch_search(app["name"], limit=5)
            except RuntimeError:
                continue
            match = next((a for a in res if str(a.get("trackId")) == app["id"]), None)
            if match and match.get("description"):
                con.execute("UPDATE apps SET description=? WHERE id=?",
                            (match["description"][:4000], app["id"]))
                con.commit()
            if i % 20 == 0:
                print(f"  {i}/{len(targets)}")
        con.commit()

    evicted, changed = [], []
    for app in con.execute("SELECT id, name, description, score, reasons FROM apps"):
        new_score, new_reasons = ix.classify(app["name"], app["description"] or "")
        old = app["score"] or 0.0
        row = (app["name"], old, new_score, "; ".join(new_reasons))
        if new_score < ix.MIN_SCORE <= old:
            evicted.append(row)
        elif abs(new_score - old) >= 0.5:
            changed.append(row)
        if args.apply:
            con.execute("UPDATE apps SET score=?, reasons=? WHERE id=?",
                        (new_score, "; ".join(new_reasons), app["id"]))

    print(f"evicted ({len(evicted)}):")
    for name, old, new, why in sorted(evicted):
        print(f"  {old:.1f} -> {new:.1f}  {name[:50]:<50} {why[:60]}")
    print(f"re-scored but kept ({len(changed)}):")
    for name, old, new, why in sorted(changed)[:15]:
        print(f"  {old:.1f} -> {new:.1f}  {name[:50]:<50} {why[:50]}")

    if args.apply and evicted:
        doomed = [r["id"] for r in con.execute("SELECT id, name FROM apps").fetchall()
                  if r["name"] in {e[0] for e in evicted}]
        con.executemany("DELETE FROM ranks WHERE app_id=?", [(i,) for i in doomed])
        con.executemany("DELETE FROM apps WHERE id=?", [(i,) for i in doomed])
        print(f"deleted {len(doomed)} apps and their rank rows")

    con.commit()
    con.close()
    if not args.apply:
        print("\n(dry run — pass --apply to write)")


if __name__ == "__main__":
    main()
