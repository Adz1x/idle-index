"""Daily job for Windows Task Scheduler (task "IdleIndexDaily"): harvest, build, deploy.

Appends everything to data/daily.log. Exits non-zero if any step fails.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import idleindex as ix

ROOT = Path(__file__).resolve().parent
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def main() -> int:
    with open(ROOT / "data" / "daily.log", "a", encoding="utf-8") as log:

        def say(msg: str) -> None:
            log.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
            log.flush()

        def run(cmd: list[str], cwd: Path = ROOT) -> bool:
            say("$ " + " ".join(Path(c).name if os.path.isabs(c) else c for c in cmd))
            try:
                rc = subprocess.run(
                    cmd, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, timeout=900,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).returncode
            except (OSError, subprocess.TimeoutExpired) as exc:
                say(f"FAIL {exc}")
                return False
            if rc:
                say(f"FAIL exit code {rc}")
            return rc == 0

        day = ix.today_utc()
        say(f"=== start, capture day {day} (UTC) ===")

        if not run([sys.executable, "harvest.py"]):
            return 1

        # harvest.py exits 0 even when every fetch fails, so check what was stored.
        con = ix.connect()
        stored = con.execute(
            "SELECT COUNT(DISTINCT country) c FROM ranks WHERE day=?", (day,)
        ).fetchone()["c"]
        con.close()
        say(f"storefronts captured for {day}: {stored}/{len(ix.COUNTRIES)}")
        if not stored:
            say("FAIL nothing captured, not deploying")
            return 1

        if not run([sys.executable, "build.py"]):
            return 1

        # Only ever deploy to the "idleindex" project (see README).
        link = ROOT / "site" / ".vercel" / "project.json"
        vercel = shutil.which("vercel")
        if not vercel or not link.exists() or \
                json.loads(link.read_text(encoding="utf-8")).get("projectName") != "idleindex":
            say("FAIL vercel CLI missing or site/ not linked to idleindex, not deploying")
            return 1
        # Deploy a copy from outside any git repo. From inside one, the CLI attaches the
        # latest commit and Vercel blocks the deploy when its author is not on the team.
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "site"
            shutil.copytree(ROOT / "site", stage, ignore=shutil.ignore_patterns(".env*"))
            if not run([vercel, "deploy", "--prod", "--yes"], cwd=stage):
                return 1

        ok = stored == len(ix.COUNTRIES)
        say("=== done ===" if ok else "=== deployed, but some storefronts are missing ===")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
