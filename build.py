"""Build the static Idle Games Index site from SQLite.

    python build.py            -> ./site/*.html + ./site/api/*.json

No server, no JS framework, no npm. Deploy ./site to Vercel/Netlify/Cloudflare
Pages and point a daily cron at `harvest.py`.
"""

from __future__ import annotations

import html
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import idleindex as ix

CSS = """
:root{--bg:#0d1117;--panel:#151b23;--line:#243040;--fg:#e6edf3;--dim:#8b98a9;
--accent:#4ade80;--hot:#f97316;--cold:#60a5fa;--link:#7dd3fc}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.55 ui-sans-serif,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}
header{border-bottom:1px solid var(--line);padding:18px 22px;display:flex;
gap:18px;align-items:center;flex-wrap:wrap}
header h1{font-size:17px;margin:0;letter-spacing:-.2px;font-weight:700}
header .sub{color:var(--dim);font-size:13px}
main{max-width:1080px;margin:0 auto;padding:24px 22px 60px}
nav.cc{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 22px}
nav.cc a{padding:5px 10px;border:1px solid var(--line);border-radius:7px;
font-size:13px;color:var(--dim)}
nav.cc a.on{background:var(--accent);color:#04120a;border-color:var(--accent);
font-weight:600}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.08em;color:var(--dim);
margin:34px 0 12px;font-weight:600}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th{font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--dim);
text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);font-weight:600}
td{padding:8px;border-bottom:1px solid var(--line);vertical-align:middle}
tr:hover td{background:#111823}
td.rk{width:52px;color:var(--dim);font-weight:600}
td.est{width:132px;font-size:13.5px}
td.chg{width:64px;font-size:13px}
.up{color:var(--accent)}.down{color:var(--hot)}.flat{color:var(--dim)}
.name{display:flex;gap:10px;align-items:center}
.name img{width:30px;height:30px;border-radius:7px;flex:none;background:#222b36}
.name .t{display:flex;flex-direction:column;line-height:1.3}
.name .t small{color:var(--dim);font-size:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:11px;
padding:20px 22px;margin:18px 0}
.card h3{margin:0 0 10px;font-size:14px}
.caveat{border-left:3px solid var(--hot)}
.kv{display:grid;grid-template-columns:150px 1fr;gap:6px 14px;font-size:13.5px}
.kv dt{color:var(--dim)}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px}
footer{border-top:1px solid var(--line);padding:20px 22px;color:var(--dim);
font-size:12.5px;max-width:1080px;margin:0 auto}
.pill{display:inline-block;padding:2px 8px;border-radius:20px;font-size:11.5px;
border:1px solid var(--line);color:var(--dim)}
"""


def money(v: float) -> str:
    if v >= 1_000_000:
        return f"${v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}k"
    return f"${v:.0f}"


def band(rank: int | None, cc: str) -> str:
    est = ix.revenue_estimate(rank, cc)
    if not est:
        return "—"
    return f"{money(est['low'])}–{money(est['high'])}/day"


def icon_tag(url: str) -> str:
    if not url:
        return '<img src="data:," alt="">'
    return f'<img src="{html.escape(url)}" alt="" loading="lazy">'


def page(title: str, body: str, cc: str, prefix: str = "") -> str:
    nav = "".join(
        f'<a class="{"on" if c == cc else ""}" href="{prefix}'
        f'{"index.html" if c == "us" else c + ".html"}">'
        f"{ix.COUNTRY_LABEL.get(c, c.upper())}</a>"
        for c in ix.COUNTRIES
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="Free, open, auditable rankings and modeled revenue bands for idle, incremental and tycoon games on the App Store. Apple's own chart data, published daily.">
<style>{CSS}</style></head>
<body>
<header>
  <h1><a href="{prefix}index.html" style="color:var(--fg)">Idle Games Index</a></h1>
  <span class="sub">App Store top charts for idle / incremental / tycoon games — free, measured daily</span>
  <span style="flex:1"></span>
  <a href="{prefix}methodology.html">methodology</a>
  <a href="{prefix}api/index.json">api</a>
</header>
<main>
<nav class="cc">{nav}</nav>
{body}
</main>
<footer>
  Source: Apple's public iTunes top-chart feeds (Games, genre 6014), captured daily.
  Ranks are measured. Revenue is a model — see <a href="{prefix}methodology.html">methodology</a>.
  Not affiliated with Apple. Built in the open.
</footer>
</body></html>"""


def sparkline(series: list[tuple[str, int]], w: int = 190, h: int = 46) -> str:
    if not series:
        return ""
    if len(series) == 1:
        return (f'<svg width="{w}" height="{h}" aria-hidden="true">'
                f'<circle cx="{w / 2}" cy="{h / 2}" r="3" fill="#4ade80"/></svg>')
    ranks = [r for _, r in series]
    lo, hi = 1, max(ranks + [ix.CHART_DEPTH])
    pts = []
    for i, (_, r) in enumerate(series):
        x = 3 + i * (w - 6) / (len(series) - 1)
        y = 3 + (r - lo) / max(1, hi - lo) * (h - 6)
        pts.append(f"{x:.1f},{y:.1f}")
    return (f'<svg width="{w}" height="{h}" aria-hidden="true" viewBox="0 0 {w} {h}">'
            f'<polyline fill="none" stroke="#4ade80" stroke-width="1.6" '
            f'points="{" ".join(pts)}"/></svg>')


def delta(cur: int | None, old: int | None) -> str:
    if not cur or not old:
        return '<span class="flat">—</span>'
    d = old - cur
    if d == 0:
        return '<span class="flat">±0</span>'
    cls = "up" if d > 0 else "down"
    return f'<span class="{cls}">{"▲" if d > 0 else "▼"}{abs(d)}</span>'


def leaderboard(con, cc: str) -> tuple[list[dict[str, Any]], str | None]:
    day_row = con.execute(
        "SELECT MAX(day) d FROM ranks WHERE country=?", (cc,)
    ).fetchone()
    day = day_row["d"] if day_row else None
    if not day:
        return [], None

    rows = con.execute(
        """
        SELECT a.*,
               MAX(CASE WHEN r.chart='topgrossing' THEN r.rank END) AS gross,
               MAX(CASE WHEN r.chart='topfree'     THEN r.rank END) AS free,
               MAX(CASE WHEN r.chart='toppaid'     THEN r.rank END) AS paid
        FROM ranks r JOIN apps a ON a.id = r.app_id
        WHERE r.country = ? AND r.day = ?
        GROUP BY a.id
        ORDER BY COALESCE(gross, 99999), COALESCE(free, 99999)
        """,
        (cc, day),
    ).fetchall()

    # history for sparklines + 7d deltas, one query
    since = (date.fromisoformat(day) - timedelta(days=13)).isoformat()
    hist: dict[str, list[tuple[str, int]]] = {}
    for h in con.execute(
        "SELECT app_id, day, rank FROM ranks WHERE country=? AND chart='topgrossing' "
        "AND day>=? ORDER BY day",
        (cc, since),
    ):
        hist.setdefault(h["app_id"], []).append((h["day"], h["rank"]))

    out = []
    for r in rows:
        d = dict(r)
        series = hist.get(d["id"], [])
        d["series"] = series
        d["prev"] = series[-2][1] if len(series) > 1 else None
        out.append(d)
    return out, day


def build_country(con, cc: str, day: str | None, rows: list[dict[str, Any]]) -> str:
    label = ix.COUNTRY_LABEL.get(cc, cc)
    if not rows:
        body = ('<div class="card"><h3>No data yet for this storefront</h3>'
                '<p class="sub">Run <span class="mono">python harvest.py --countries '
                f'{cc}</span> to populate it.</p></div>')
        return page(f"Idle Games Index — {label}", body, cc)

    trs = []
    for i, r in enumerate(rows, start=1):
        est = band(r["gross"], cc)
        extra = []
        if r["free"]:
            extra.append(f"free #{r['free']}")
        if r["paid"]:
            extra.append(f"paid #{r['paid']}")
        sub = html.escape(r["dev"] or "")
        if extra:
            sub += ' · <span class="pill">' + ", ".join(extra) + "</span>"
        trs.append(f"""<tr>
  <td class="rk">{i}</td>
  <td><div class="name">{icon_tag(r['icon'])}<div class="t">
    <a href="app/{r['id']}.html">{html.escape(r['name'])}</a>
    <small>{sub}</small></div></div></td>
  <td class="est">{est}</td>
  <td class="chg">{delta(r['gross'], r['prev'])}</td>
  <td>{sparkline(r['series'])}</td>
  <td style="color:var(--dim);font-size:13px">{r['rating_count'] or '—'}</td>
</tr>""")

    body = f"""
<div class="card caveat">
  <h3>What you're looking at</h3>
  <p style="margin:0;color:var(--dim);font-size:13.5px">
  Every game in the table was measured in Apple's <b>Games</b> top-grossing, top-free or
  top-paid chart for {label} on <b>{day}</b>.
  The <b>revenue band</b> is a model, not a report — honest to about ±{ix.BAND_FACTOR}×.
  Games that never reach the top {ix.CHART_DEPTH} get no band, because the model
  can't say anything useful about them — they're in the list below without a rank.
  <a href="methodology.html">How the numbers are made →</a></p>
</div>
<h2>{len(rows)} idle games in the {label} charts</h2>
<table>
<thead><tr><th>#</th><th>Game</th><th>Est. gross (model)</th><th>7d</th>
<th>Top-grossing rank history</th><th>Ratings</th></tr></thead>
<tbody>{''.join(trs)}</tbody></table>
{catalogue(con, cc, rows)}"""
    return page(f"Idle Games Index — {label} top grossing idle games", body, cc)


def catalogue(con, cc: str, charted: list[dict[str, Any]]) -> str:
    """Every game in the index, charted ones first, then the long tail."""
    charted_ids = {r["id"] for r in charted}
    rest = con.execute(
        "SELECT id, name, dev, score FROM apps ORDER BY score DESC, name"
    ).fetchall()
    items, hidden = [], 0
    for r in charted:
        est = band(r["gross"], cc)
        items.append(
            f'<li data-name="{html.escape((r["name"] or "").lower())}">'
            f'<span class="rank">#{r["gross"]}</span>'
            f'<a href="app/{r["id"]}.html">{html.escape(r["name"] or "")}</a>'
            f'<span class="meta">{html.escape(r["dev"] or "")} · {est}</span></li>')
    for r in rest:
        if r["id"] in charted_ids:
            continue
        hidden += 1
        items.append(
            f'<li class="tail" data-name="{html.escape((r["name"] or "").lower())}">'
            f'<span class="rank">·</span>'
            f'<a href="app/{r["id"]}.html">{html.escape(r["name"] or "")}</a>'
            f'<span class="meta">{html.escape(r["dev"] or "")} · '
            f'idle score {r["score"]:.1f}</span></li>')
    return f"""
<h2 style="margin-top:34px">Browse all {len(items)} indexed idle games
  <small style="text-transform:none;letter-spacing:0;font-weight:400">—
  {len(charted)} currently in a {ix.COUNTRY_LABEL.get(cc, cc)} chart, {hidden} more indexed</small></h2>
<input id="q" placeholder="Filter by name…" autocomplete="off"
  style="width:100%;max-width:380px;margin:0 0 14px;padding:9px 12px;border-radius:8px;
  border:1px solid var(--line);background:var(--panel);color:var(--fg);font-size:14px">
<ul id="cat" style="list-style:none;padding:0;margin:0;display:grid;gap:2px">
{''.join(items)}</ul>
<p class="sub" style="margin-top:12px">Games marked · have no current chart placement in this
storefront, so no revenue band is shown — only their idle-genre score.
<script>
(function(){{
  var q=document.getElementById('q'),li=document.querySelectorAll('#cat li');
  q.addEventListener('input',function(){{
    var v=q.value.toLowerCase();
    li.forEach(function(n){{n.style.display=n.dataset.name.indexOf(v)>-1?'':'none';}});
  }});
}})();
</script>"""


def build_app(con, app: dict[str, Any]) -> str:
    series: dict[str, list[tuple[str, int]]] = {}
    for row in con.execute(
        "SELECT country, day, rank FROM ranks WHERE app_id=? AND chart='topgrossing' "
        "ORDER BY day", (app["id"],)
    ):
        series.setdefault(row["country"], []).append((row["day"], row["rank"]))

    blocks = []
    for cc, pts in sorted(series.items(), key=lambda kv: kv[1][-1][1]):
        est = ix.revenue_estimate(pts[-1][1], cc)
        label = ix.COUNTRY_LABEL.get(cc, cc.upper())
        if est:
            est_txt = (f"{money(est['low'])}–{money(est['high'])}/day "
                       f"· {money(est['monthly_low'])}–{money(est['monthly_high'])}/mo")
        else:
            est_txt = "—"
        best = min(r for _, r in pts)
        blocks.append(f"""<tr>
  <td><a href="../{"index.html" if cc == "us" else cc + ".html"}">{label}</a></td>
  <td class="mono">#{pts[-1][1]}</td>
  <td class="mono" style="color:var(--dim)">best #{best}</td>
  <td class="est">{est_txt}</td>
  <td>{sparkline(pts)}</td>
</tr>""")

    reasons = html.escape(app["reasons"] or "discovered in Apple's Games charts")
    play = ""
    if app["bundle"]:
        play = (f'<a href="https://play.google.com/store/apps/details?id='
                f'{html.escape(app["bundle"])}">Google Play</a>')
    rating = "—"
    if app["rating_count"]:
        rating = f"{app['rating_avg']:.2f}★ ({app['rating_count']:,})" if app["rating_avg"] else f"{app['rating_count']:,}"

    body = f"""
<div class="card">
  <div class="name" style="gap:14px">{icon_tag(app['icon'])}
    <div class="t"><h2 style="margin:0;font-size:20px;color:var(--fg);text-transform:none;letter-spacing:0">
      {html.escape(app['name'])}</h2>
      <small style="color:var(--dim)">{html.escape(app['dev'] or '')} ·
      {html.escape(app['genre'] or 'Games')} · released {app['released'] or '—'}</small></div>
  </div>
</div>
<div class="card">
  <h3>Rank by storefront (latest day measured)</h3>
  <table><thead><tr><th>Storefront</th><th>Top-grossing</th><th>All-time best</th>
  <th>Est. gross (model)</th><th>History</th></tr></thead>
  <tbody>{''.join(blocks) or '<tr><td colspan="5" style="color:var(--dim)">No chart appearances recorded yet.</td></tr>'}</tbody></table>
</div>
<div class="card">
  <h3>Facts</h3>
  <div class="kv">
    <dt>Ratings</dt><dd>{rating}</dd>
    <dt>Price</dt><dd>{"Free" if not app['price'] else f"${app['price']:.2f}"}</dd>
    <dt>Last update</dt><dd>{app['updated'] or '—'}</dd>
    <dt>Bundle id</dt><dd class="mono">{html.escape(app['bundle'] or '—')}</dd>
    <dt>Why it's indexed</dt><dd>{reasons}</dd>
    <dt>Links</dt><dd><a href="{html.escape(app['url'] or '#')}">App Store</a>
      {" · " + play if play else ""}</dd>
  </div>
</div>"""
    return page(f"{app['name']} — idle game rank & revenue estimate | Idle Games Index",
                body, "", prefix="../")


def methodology(con, day: str | None) -> str:
    countries = ", ".join(f"{c.upper()} ({m:g}×)" for c, m in ix.COUNTRY_MULT.items())
    body = f"""
<div class="card">
  <h3>The honest version</h3>
  <p>Apple does not publish per-app revenue. Neither Sensor Tower nor Appfigures knows
  the true number for a given app — they model it, from chart position, panels and
  developers who volunteer their App Store Connect data. This site does the same thing,
  except it tells you exactly how, and gives you the measured number for free.</p>
</div>

<div class="card">
  <h3>Step 1 — measurement (exact)</h3>
  <p>Daily, for each storefront, we pull Apple's public iTunes top-chart feeds for
  <b>Games (genre 6014)</b>: top free, top paid, and <b>top grossing</b>, {ix.CHART_DEPTH} deep (Apple's cap).
  A row is written only when an app actually appears. No interpolation, no filler.
  Latest capture: <b>{day or 'none yet'}</b>.</p>
  <pre class="mono" style="overflow:auto">https://itunes.apple.com/&lt;cc&gt;/rss/topgrossingapplications/limit={ix.CHART_DEPTH}/genre=6014/json</pre>
</div>

<div class="card">
  <h3>Step 2 — revenue model (estimated, ±{ix.BAND_FACTOR}×)</h3>
  <p>A Games top-grossing rank converts to daily gross revenue with a power law:</p>
  <pre class="mono" style="overflow:auto">usd_per_day = {ix.ANCHOR_US:,.0f}  ×  country_mult  ×  rank^{{-{ix.BETA}}}</pre>
  <p>That is: the #1 game in the US Games chart is assumed to gross about
  {money(ix.ANCHOR_US)}/day, decaying as rank<sup>-{ix.BETA}</sup>. Country multipliers:
  {countries}. Anything else gets 0.08×.</p>
  <p>We then print the band <b>[x ÷ {ix.BAND_FACTOR}, x × {ix.BAND_FACTOR}]</b>.
  That band is the point: a rank-derived estimate is a direction, not a measurement.
  Sanity check — US rank 10 ≈ {money((ix.revenue_estimate(10, 'us') or {'point': 0})['point'])}/day,
  rank 100 ≈ {money((ix.revenue_estimate(100, 'us') or {'point': 0})['point'])}/day.</p>
</div>

<div class="card">
  <h3>Step 3 — which games count as "idle"</h3>
  <p>There is no idle category on the App Store, so inclusion is a scored judgement
  and every app page shows its own reasoning string. A strong title word
  (idle, clicker, incremental, afk) scores 3; a medium one (tycoon, merge, simulator,
  factory, miner) scores 1. Gameplay loops found in the description (offline earnings,
  prestige, auto-battle…) add up to 4, and signs of another genre subtract. Without a
  loop, only "idle" or "afk" in the title gets a game in. Threshold: {ix.MIN_SCORE}. Discovery also scans the free iTunes
  search API for {len(ix.SEARCH_TERMS)} terms across the US storefront.</p>
</div>

<div class="card caveat">
  <h3>Where this is wrong</h3>
  <ul>
    <li><b>Rank ≠ revenue.</b> Two apps at #80 can differ 10× if one is subscription-heavy.</li>
    <li><b>Gross ≠ net.</b> Apple's ~15–30% cut and refunds are not deducted.</li>
    <li><b>Long tail is invisible.</b> Below the top {ix.CHART_DEPTH} we know nothing —
    the site says so instead of guessing a number.</li>
    <li><b>Regional price and ARPU differences</b> are collapsed into one multiplier.</li>
    <li>App uses in-app purchases the store doesn't expose? The band gets wider, not better.</li>
  </ul>
  <p class="sub">If you have real revenue data for one of these games and want to correct
  the record, that's the whole point of the project — the model lives in one public
  constant block in <span class="mono">idleindex.py</span>.</p>
</div>

<div class="card">
  <h3>Data</h3>
  <p><a href="api/index.json">api/index.json</a> — every app with its latest measured
  rank per storefront and the modelled band. Public domain, no key, no account.</p>
</div>"""
    return page("Methodology — how the Idle Games Index estimates revenue", body, "")


def api_payload(con, day: str | None) -> dict[str, Any]:
    apps: dict[str, dict[str, Any]] = {}
    for row in con.execute(
        "SELECT app_id, country, MAX(day) fday FROM ranks GROUP BY app_id, country"
    ):
        r = con.execute(
            "SELECT chart, rank FROM ranks WHERE app_id=? AND country=? AND day=?",
            (row["app_id"], row["country"], row["fday"]),
        ).fetchall()
        charts = {x["chart"]: x["rank"] for x in r}
        gross = charts.get("topgrossing")
        est = ix.revenue_estimate(gross, row["country"])
        apps.setdefault(row["app_id"], {})["ranks"] = apps.get(row["app_id"], {}).get("ranks", {})
        apps[row["app_id"]]["ranks"][row["country"]] = {
            "day": row["fday"],
            "topgrossing": gross,
            "topfree": charts.get("topfree"),
            "toppaid": charts.get("toppaid"),
            "modelled_gross_usd_per_day": (
                {"low": round(est["low"]), "high": round(est["high"])} if est else None
            ),
        }

    for row in con.execute("SELECT * FROM apps"):
        a = apps.setdefault(row["id"], {"ranks": {}})
        a.update({
            "name": row["name"], "developer": row["dev"], "bundle": row["bundle"],
            "url": row["url"], "released": row["released"],
            "ratings": row["rating_count"], "rating": row["rating_avg"],
            "idle_score": row["score"], "why": row["reasons"],
        })
    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "latest_capture": day,
        "model": {
            "anchor_usd_per_day": ix.ANCHOR_US, "beta": ix.BETA,
            "band_factor": ix.BAND_FACTOR, "chart_depth": ix.CHART_DEPTH,
            "country_multipliers": ix.COUNTRY_MULT,
            "note": "Ranks are measured from Apple's public charts. Revenue is modelled.",
        },
        "apps": apps,
    }


def main() -> None:
    ix.SITE_DIR.mkdir(parents=True, exist_ok=True)
    (ix.SITE_DIR / "app").mkdir(exist_ok=True)
    (ix.SITE_DIR / "api").mkdir(exist_ok=True)
    con = ix.connect()
    day = con.execute("SELECT MAX(day) d FROM ranks").fetchone()["d"]

    for cc in ix.COUNTRIES:
        rows, cc_day = leaderboard(con, cc)
        out = ix.SITE_DIR / ("index.html" if cc == "us" else f"{cc}.html")
        out.write_text(build_country(con, cc, cc_day, rows), encoding="utf-8")
        print(f"  {out.name}: {len(rows)} apps")

    n = 0
    for app in con.execute("SELECT * FROM apps"):
        (ix.SITE_DIR / "app" / f"{app['id']}.html").write_text(
            build_app(con, dict(app)), encoding="utf-8")
        n += 1
    print(f"  app/*.html: {n} pages")

    (ix.SITE_DIR / "methodology.html").write_text(methodology(con, day), encoding="utf-8")
    payload = api_payload(con, day)
    (ix.SITE_DIR / "api" / "index.json").write_text(
        json.dumps(payload, indent=1), encoding="utf-8")
    (ix.SITE_DIR / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n", encoding="utf-8")
    print(f"  api/index.json: {len(payload['apps'])} apps")
    con.close()


if __name__ == "__main__":
    main()
