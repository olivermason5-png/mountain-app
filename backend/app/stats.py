"""The owner's private stats page: visits, hikes opened and hikers sent to places, from the counts the
site already keeps (see visits.py and referrals.py). Open it at /stats?key=... where the key is the
STATS_KEY setting on the server; without that setting, or with the wrong key, the page doesn't exist.
"""
from __future__ import annotations

import hmac
import html
import os
from datetime import date
from pathlib import Path

from . import guides, pages, referrals, visits


def allowed(given: str | None, key: str | None = None) -> bool:
    """Whether the key in the address matches STATS_KEY. Always False when STATS_KEY isn't set."""
    key = os.environ.get("STATS_KEY", "") if key is None else key
    return bool(key) and hmac.compare_digest((given or "").encode(), key.encode())


def month_before(month: str) -> str:
    year, number = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if number == 1 else f"{year}-{number - 1:02d}"


def month_after(month: str) -> str:
    year, number = int(month[:4]), int(month[5:7])
    return f"{year + 1}-01" if number == 12 else f"{year}-{number + 1:02d}"


def month_label(month: str) -> str:
    return date(int(month[:4]), int(month[5:7]), 1).strftime("%B %Y")


def numbers(month: str, hikes_dir: Path, db_path=None, day: date | None = None) -> dict:
    """Everything the page shows for a month, as plain data."""
    before = month_before(month)
    places = referrals.report(month, db_path)
    return {
        "month": month,
        "weeks": visits.report(8, db_path, day),
        "hikes": visits.hike_report(month, hikes_dir, db_path),
        "hikes_before": sum(r["count"] for r in visits.hike_report(before, hikes_dir, db_path)),
        "places": places,
        "places_before": sum(r["total"] for r in referrals.report(before, db_path)),
        "reports": referrals.trail_report_totals(month, db_path),
        "names": visits.hike_names(hikes_dir),
    }


STYLE = """
:root { color-scheme: light; --paper: #f5f2ea; --card: #fdfcf8; --ink: #16211b; --muted: #4f5a53; --line: #e4dfd2;
  --sign: #1c3a2e; --sign-text: #e8dcb8; --brass: #a07c43; --bar: #3f6b55; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink); font: 15px/1.5 "Public Sans", system-ui, -apple-system, "Segoe UI", sans-serif; }
header { background: var(--sign); color: var(--sign-text); border-bottom: 3px solid var(--brass); padding: 14px 16px; }
header p { margin: 0; font-size: 11px; letter-spacing: .14em; text-transform: uppercase; opacity: .85; }
header h1 { margin: 2px 0 0; font: 600 24px/1.2 "Source Serif 4", Georgia, serif; }
main { max-width: 760px; margin: 0 auto; padding: 16px; }
nav { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 16px; }
nav a { color: var(--sign); font-weight: 600; text-decoration: none; }
nav strong { font: 600 18px/1.2 "Source Serif 4", Georgia, serif; }
.note { background: #fbefd6; color: #6b4508; border: 1px solid #ecd6a4; border-radius: 4px; padding: 10px 12px; margin-bottom: 16px; font-size: 14px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 20px; }
.tile { background: var(--card); border: 1px solid var(--line); border-radius: 4px; padding: 12px; }
.tile b { display: block; font: 600 28px/1.1 "Source Serif 4", Georgia, serif; }
.tile span { font-size: 13px; color: var(--muted); }
section { background: var(--card); border: 1px solid var(--line); border-radius: 4px; padding: 14px 16px; margin-bottom: 16px; }
h2 { margin: 0 0 4px; font: 600 19px/1.25 "Source Serif 4", Georgia, serif; }
.sub { margin: 0 0 10px; color: var(--muted); font-size: 13.5px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th { text-align: left; font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); font-weight: 600; padding: 4px 6px; border-bottom: 1px solid var(--line); }
td { padding: 6px; border-bottom: 1px solid var(--line); vertical-align: middle; }
tr:last-child td { border-bottom: 0; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.bar { display: block; height: 8px; border-radius: 2px; background: var(--bar); min-width: 2px; }
.barcell { width: 38%; }
.empty { color: var(--muted); margin: 4px 0; }
.email-link { margin: 0 0 16px; font-weight: 600; }
.email-link a { color: var(--sign); }
label { display: block; font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); font-weight: 600; margin: 0 0 4px; }
input, textarea { width: 100%; font: 14px/1.5 "Public Sans", system-ui, sans-serif; color: var(--ink); background: #fff; border: 1px solid var(--line); border-radius: 4px; padding: 8px 10px; margin-bottom: 14px; }
textarea { min-height: 420px; resize: vertical; }
.nowrap { white-space: nowrap; }
td small { display: block; color: var(--muted); font-size: 12.5px; }
code { font-size: 12.5px; white-space: nowrap; }
@media (max-width: 560px) { .weeks .barcell, .weeks th:last-child { display: none; } td, th { padding: 6px 4px; } }
footer { color: var(--muted); font-size: 12.5px; margin: 8px 0 24px; }
"""


def _table(head: list[str], rows: list[list], numeric_from: int, bar: list[float] | None = None, cls: str = "") -> str:
    cells = "".join(f'<th class="n">{h}</th>' if i >= numeric_from else f"<th>{h}</th>" for i, h in enumerate(head))
    if bar is not None:
        cells += "<th></th>"
    body = []
    top = max(bar or [0]) or 1
    for i, row in enumerate(rows):
        tds = "".join(f'<td class="n">{v}</td>' if j >= numeric_from else f"<td>{v}</td>" for j, v in enumerate(row))
        if bar is not None:
            tds += f'<td class="barcell"><span class="bar" style="width:{100 * bar[i] / top:.0f}%"></span></td>' if bar[i] else "<td></td>"
        body.append(f"<tr>{tds}</tr>")
    return f'<table class="{cls}"><thead><tr>{cells}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def page(data: dict, key: str, today_month: str, kept: bool) -> str:
    """The stats page for one month. kept says whether the counts are on a disk that survives updates."""
    e = html.escape
    month, weeks = data["month"], data["weeks"]
    this_week = weeks[0]
    opened = sum(r["count"] for r in data["hikes"])
    sent = sum(r["total"] for r in data["places"])
    link = lambda m, text: f'<a href="/stats?key={e(key)}&amp;month={m}">{text}</a>'
    newer = link(month_after(month), f"{e(month_label(month_after(month)))} &rarr;") if month < today_month else "<span></span>"

    note = "" if kept else (
        '<p class="note"><strong>These counts start over every time you push an update.</strong> The server keeps them '
        "on temporary storage. To keep them, switch the Render service to the Starter plan, add a disk, and set "
        "REFERRALS_DB to a file on it (see the README).</p>")

    tiles = (f'<div class="tiles">'
             f'<div class="tile"><b>{this_week["total"]}</b><span>visits this week</span></div>'
             f'<div class="tile"><b>{this_week["new"]}</b><span>first-time visitors this week</span></div>'
             f'<div class="tile"><b>{opened}</b><span>hikes opened in {e(month_label(month))}</span></div>'
             f'<div class="tile"><b>{sent}</b><span>hikers sent to places in {e(month_label(month))}</span></div>'
             f"</div>")

    week_rows = [[f'<span class="nowrap">{e(date.fromisoformat(w["week"]).strftime("%b %d").replace(" 0", " "))}</span>', w["new"], w["returning"], w["total"],
                  f'{w["returning_pct"]}%' if w["total"] else "&ndash;"] for w in weeks]
    visits_html = (f"<section><h2>Visits by week</h2>"
                   f'<p class="sub">Each browser counts once a day. Weeks start on Monday.</p>'
                   f'{_table(["Week of", "New", "Returning", "Total", "% back"], week_rows, 1, [w["total"] for w in weeks], "weeks")}</section>')

    def before(count: int) -> str:
        return f"{count} in {e(month_label(month_before(month)))}"

    hikes = data["hikes"]
    hikes_html = (f"<section><h2>Hikes opened</h2>"
                  f'<p class="sub">{opened} in {e(month_label(month))}; {before(data["hikes_before"])}. '
                  f"Each browser counts once a day per hike.</p>"
                  + (_table(["Hike", "Opened"], [[e(r["name"]), r["count"]] for r in hikes], 1, [r["count"] for r in hikes])
                     if hikes else '<p class="empty">No hikes opened yet this month.</p>') + "</section>")

    areas = {key: area["name"] for key, area in guides.area_of()[1].items()}
    places = data["places"]
    places_html = (f"<section><h2>Hikers sent to places</h2>"
                   f'<p class="sub">Taps on Directions or Add to calendar for the food picks and breweries: {sent} in '
                   f'{e(month_label(month))}; {before(data["places_before"])}. These are the numbers to show partners.</p>'
                   + (_table(["Place", "Directions", "Calendar", "Total"],
                             [[f'{e(r["place"])}<small>{e(areas.get(r["area"], r["area"]))}</small>', r["directions"], r["calendar"], r["total"]]
                              for r in places], 1)
                      if places else '<p class="empty">No one has used a place link yet this month.</p>') + "</section>")

    reports = data["reports"]
    reports_html = (f"<section><h2>Sent to New England Trail Conditions</h2>"
                    f'<p class="sub">Hikers who followed a hike&rsquo;s link to read trail reports, or to post one.</p>'
                    + (_table(["Hike", "Read", "Post", "Total"], [[e(data["names"].get(r["hike"], r["hike"])), r["read"], r["post"], r["total"]] for r in reports], 1)
                       if reports else '<p class="empty">None yet this month.</p>') + "</section>")

    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">'
            f'<meta name="referrer" content="no-referrer">'
            f"<title>Site stats | {pages.SITE_NAME}</title>"
            f'<link rel="icon" href="/img/logo.svg" type="image/svg+xml">'
            f'<link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@600&amp;family=Public+Sans:wght@400;600&amp;display=swap" rel="stylesheet">'
            f"<style>{STYLE}</style></head><body>"
            f"<header><p>{pages.SITE_NAME}</p><h1>Site stats</h1></header><main>"
            f'<nav>{link(month_before(month), f"&larr; {e(month_label(month_before(month)))}")}'
            f"<strong>{e(month_label(month))}</strong>{newer}</nav>"
            f'{note}<p class="email-link"><a href="/stats/email?key={e(key)}">This weekend&rsquo;s newsletter, ready to paste &rarr;</a></p>'
            f"{tiles}{visits_html}{hikes_html}{places_html}{reports_html}"
            f"<footer>Totals only: the site keeps nothing about who visited. Your own browsers aren&rsquo;t counted "
            f"once you&rsquo;ve opened the site with <code>?count=off</code> on each.</footer>"
            f"</main></body></html>")


def email_page(draft: dict, key: str) -> str:
    """This weekend's Friday email in boxes to copy from, with a link back to the stats."""
    e = html.escape
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow">'
            f'<meta name="referrer" content="no-referrer"><title>Friday email | {pages.SITE_NAME}</title>'
            f'<link rel="icon" href="/img/logo.svg" type="image/svg+xml">'
            f"<style>{STYLE}</style></head><body>"
            f"<header><p>{pages.SITE_NAME}</p><h1>Friday email</h1></header><main>"
            f'<nav><a href="/stats?key={e(key)}">&larr; Stats</a><span></span></nav>'
            f"<section><h2>Ready to paste</h2>"
            f'<p class="sub">Written from this weekend&rsquo;s ratings, refreshed every half hour. To send it: in Beehiiv, '
            f"open Posts, then Start writing. Paste the subject as the title and the body below it, add a line of your own "
            f"if you like, then Continue and schedule it for Friday at 7 AM. Publishing emails it to every subscriber "
            f"and puts it on your newsletter&rsquo;s web page.</p>"
            f'<label for="subject">Subject</label><input id="subject" readonly value="{e(draft["subject"])}" onclick="this.select()">'
            f'<label for="body">Body</label><textarea id="body" readonly onclick="this.select()">{e(draft["body"])}</textarea>'
            f"</section></main></body></html>")
