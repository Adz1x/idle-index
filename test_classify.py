"""Tests for the idle classifier.

Every name that ever slipped into the index is a case here, so the same mistake
cannot come back silently. Run:  python test_classify.py
"""

from __future__ import annotations

import sys

import idleindex as ix

# App Store titles include non-Latin characters; never crash on a cp1252 console.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# Taken from real App Store listings that were (wrongly) indexed at some point.
TYCOON_SIMS = [  # (title, snippet) — management/strategy, NOT idle
    ("War Tycoon", "Build your army, raid enemy bases, research technology."),
    ("Vending Tycoon", "Run your own vending machine business. Restock, expand, profit."),
    ("Super Hotel Tycoon", "Manage rooms, set prices, hire staff and grow your hotel empire."),
    ("Bid Wars 2 – Pawn Shop Tycoon", "Bid on storage lockers and resell the goods for profit."),
    ("Sim Companies: MMO Tycoon", "A real-time economy simulation with live multiplayer markets."),
    ("MILLIONAIRE TYCOON™", "Buy real estate, collect rent, become rich. Fans of idle and clicker games will enjoy it."),
    ("RollerCoaster Tycoon® Classic", "A new RCT experience, combining the best features from two of the classics."),
    ("Game Dev Tycoon", "Game Dev Tycoon is a casual business simulation game where your success depends on your choices."),
    ("Cursed Game Dev Simulator", "A startup tycoon and roguelite life sim with a psychological horror story."),
    ("Top Tycoon: Coin Theme Empire", "Collect coins, build your theme park empire."),
    ("Car Dealership Tycoon Sim", "Buy cars at auction, fix them up and sell for profit."),
]

ADJECTIVE_IDLE = [
    ("Flop House: Homeless Shelter", "In Flop House, you're the idle manager of the most chaotic home away from home."),
    ("Pizza Ready", "Se você adora jogos de comida, idle, simulador e tycoon, este jogo é para você."),
    ("Shop Master", "An idle staff of workers handles the boring parts."),
]

DIFFERENT_SENSE = [
    ("Sword x Staff", "Strategy, massive world exploration, idle—why pick one when you can have it all?"),
]

MERGE_DECOR = [
    ("Merge Gnomes - Level Up", "Merge gnomes, decorate your garden, complete orders."),
    ("Cats Mansion - Cute Merge Game", "Merge items to restore the mansion."),
]

REAL_IDLE = [  # (title, snippet) — should stay
    ("Idle Miner Tycoon", "Hire managers and let your mines earn money while you are offline!"),
    ("AdVenture Capitalist", "The world's greatest money making clicker game. Earn income while you sleep."),
    ("CookieRun: Crumble - Idle RPG", "An idle RPG with offline earnings and auto-battle."),
    ("Champion Forge: Idle RPG", "Idle progress, offline earnings, prestige and AFK rewards."),
    ("Coin Bounce!", "A relaxing idle arcade game, perfect for fans of clicker and incremental games."),
    ("Egg, Inc.", "A chicken farm idle game. Prestige to reset your farm with permanent bonuses."),
    ("Realm Grinder", "An idle game about ascending to a new realm for permanent upgrades."),
    ("AFK Journey", "An AFK RPG where your heroes auto-battle while you're away."),
    ("#FEED: Idle Clicker", "Idle clicker with prestige loop and incremental upgrades."),
    ("Tap Titans 2", "A clicker RPG: tap to attack and prestige for permanent power."),
    ("Butcher Hero: Monster Idle RPG", "An idle RPG with offline earnings."),
]


def check(title: str, desc: str, should_include: bool) -> tuple[bool, str]:
    score, reasons = ix.classify(title, desc)
    included = score >= ix.MIN_SCORE
    ok = included == should_include
    verdict = "PASS" if ok else "FAIL"
    want = "include" if should_include else "exclude"
    return ok, f"{verdict}  [{score:>4}] {want:<8} {title[:38]:<38} {'; '.join(reasons)[:60]}"


def main() -> int:
    cases = (
        [(t, d, False) for t, d in
         TYCOON_SIMS + ADJECTIVE_IDLE + DIFFERENT_SENSE + MERGE_DECOR]
        + [(t, d, True) for t, d in REAL_IDLE]
    )
    failures = 0
    for title, desc, should in cases:
        ok, line = check(title, desc, should)
        failures += 0 if ok else 1
        print(line)

    total = len(cases)
    print(f"\n{total - failures}/{total} passed")
    if failures:
        print("Classifier regressions above — fix before deploying.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
