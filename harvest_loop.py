"""Harvest scheduler: keeps a rolling history instead of one lonely data point.

    python harvest.py --loop            # harvest, then sleep until next 06:00 UTC
    python harvest.py --loop --interval 21600   # every 6h

Designed to be the only process you run (systemd/Supervisor/Task Scheduler).
Every run appends a new day snapshot; build.py then redraws the site.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import idleindex as ix


def seconds_until_next_utc(hour: int = 6) -> float:
    now = datetime.now(timezone.utc)
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def run_once(extra: list[str]) -> int:
    day = ix.today_utc()
    con = ix.connect()
    done = con.execute(
        "SELECT COUNT(*) c FROM ranks WHERE day=? AND country='us'", (day,)
    ).fetchone()["c"]
    con.close()
    if done:
        # Charts are a snapshot, not a stream: re-running the same day is wasted work.
        print(f"[skip] {day} already captured ({done} US rows)")
        return 0

    print(f"[run] {datetime.now(timezone.utc).isoformat(timespec='seconds')} — {day}")
    for step in (["harvest.py", *extra], ["build.py"]):
        rc = subprocess.call([sys.executable, step])
        if rc != 0:
            print(f"[fail] {step[0]} exited {rc}")
            return rc
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=0,
                    help="seconds between runs; 0 = daily at 06:00 UTC")
    ap.add_argument("--countries", default=",".join(ix.COUNTRIES))
    args = ap.parse_args()
    extra = ["--countries", args.countries]

    if not args.loop:
        sys.exit(run_once(extra))

    while True:
        try:
            run_once(extra)
        except Exception as exc:  # noqa: BLE001 - never let the loop die
            print(f"[error] {exc!r}")
        wait = args.interval or seconds_until_next_utc()
        print(f"[sleep] {wait/3600:.1f}h")
        time.sleep(wait)


if __name__ == "__main__":
    main()
