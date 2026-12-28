# Idle Games Index

Free, open, auditable **rank tracker + modelled revenue bands for idle, incremental
and tycoon games on the iOS App Store**. Built for one niche, done properly.

Ranks are **measured** daily from Apple's public iTunes chart feeds.
Revenue is a **model**, published with an honest ±2.5× band and the formula in the
open. No API key. No account. No paywall.

---

## Run it

```bash
pip install -r requirements.txt
python harvest.py                 # discover idle games + snapshot all 10 storefronts
python build.py                   # write ./site/*.html + ./site/api/index.json
python -m http.server -d site 8000 # look at it
```

Keep it alive (the whole point is daily history):

```bash
python harvest_loop.py --loop      # harvest at 06:00 UTC daily, then rebuild
```

On a VPS: `systemd` unit running `harvest_loop.py --loop`, then serve `./site`
(statically) or point Vercel/Netlify/Cloudflare Pages at the `site/` directory
after each build.

**Deploy is static.** `site/` is plain HTML + one JSON file. No server, no JS
framework, no npm.

**Live:** https://idleindex.vercel.app

`run_daily.py` is the scheduled job: harvest, build, then deploy with the Vercel CLI.
It refuses to deploy if nothing was captured that day.

## Files

| file | what it does |
|---|---|
| `idleindex.py` | sources, **the revenue model constants**, idle classifier, SQLite storage |
| `harvest.py` | discovery (search API) + daily chart snapshots for every storefront |
| `harvest_loop.py` | the supervisor: run once per day, never die, skip duplicate days |
| `build.py` | renders `site/` (leaderboards, app pages, methodology, API) |
| `backfill.py` | best-effort import of external rank history; refuses to fabricate |

## The model — read this before trusting a number

```
usd_per_day = ANCHOR_US × country_mult × rank ** -BETA
```

`ANCHOR_US = 1_500_000`, `BETA = 0.85`, band = ±`2.5×`.
US rank 10 ≈ $212k/day · rank 50 ≈ $54k/day · rank 100 ≈ $30k/day (model, not truth).
`ANCHOR_US` is an order-of-magnitude assumption, not a sourced figure. Edit it if you have real data.

Apple publishes no per-app revenue. Sensor Tower and Appfigures don't know it
either — they model it from the same kind of inputs. The difference here is that
the model is three constants in a public file, and every page shows its band
instead of a fake precise figure.

**Known weaknesses, stated up front:** rank ≠ revenue within a category; gross ≠ net
(Apple's cut isn't deducted); nothing below the top 100 is visible, so nothing is
guessed there; regional ARPU is one multiplier.

## Data sources (all free, no key)

- `itunes.apple.com/<cc>/rss/<chart>applications/limit=100/genre=6014/json`
  — official top charts, Games only. Hard cap: 100 entries per chart.
- `itunes.apple.com/search` — discovery + descriptions for classification.

Storefronts: US, GB, CA, AU, DE, FR, JP, KR, BR, IN (edit `COUNTRIES`).

## What "idle" means here

There is no idle category on the App Store, so inclusion is a **scored judgement**
and every app page prints its own reason string. A strong title word
(idle / clicker / incremental / afk) = 3 points; a medium one (tycoon / merge /
simulator / factory / miner) = 1. Gameplay loops found in the description
(offline earnings, prestige, auto-battle) add up to 4, and signs of another genre
subtract. Without a loop in the description, only "idle" or "afk" in the title
gets a game in. Threshold = 2.5. `python test_classify.py` checks 28 real cases.

Want it stricter? Raise `MIN_SCORE` in `idleindex.py` and wipe `data/idle.db`.

## API

`site/api/index.json` — every indexed app with its latest measured rank per
storefront and the modelled band. Public domain.

## License

Code is MIT, see `LICENSE`.
