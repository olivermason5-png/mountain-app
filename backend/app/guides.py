"""Planning pages drawn on the server from the same forecasts and ratings as each hike's page, so they
read without scripts and show up in search: this weekend's hikes (/weekend) and a guide to each base
town (/towns/<town>). Every hike is rated for the site's typical outing (widget.TYPICAL_TRIP: an everyday
hiker at an easygoing pace, in good shoes, with no microspikes), starting at 8 AM.

The weekend page also gives the owner a ready-to-send Friday email (email_draft).
"""
from __future__ import annotations

import html
import json
import math
import os
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from . import pages, weather, widget

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
CACHE_S = 30 * 60        # pages are redrawn every half hour; the forecasts behind them change hourly
STALE_MAX_S = 3 * CACHE_S  # an older page is shown while a new one is drawn, up to this age
WORKERS = 8              # forecasts fetched at once when a page needs many hikes
TOWN_DRIVE_MAX_MIN = 35  # hikes listed for a town: trailheads within about this drive
EVENT_DAYS_AHEAD = 14    # an area guide lists the local events in the next two weeks
WEEKEND = (5, 6)         # Saturday, Sunday
EMAIL_PICKS = 5
NEWSLETTER_NAME = "The Weekend 48"   # the Friday email: the NH 48 and the weekend's 48 hours

TOWNS = {
    "lincoln": {"name": "Lincoln and North Woodstock", "short": "Lincoln", "center": (44.0459, -71.6705), "area": "kancamagus-west",
                "intro": "Lincoln and North Woodstock sit where I-93 meets the Kancamagus Highway, minutes from "
                         "Franconia Notch, the Pemigewasset Wilderness and Waterville Valley."},
    "franconia": {"name": "Franconia and Sugar Hill", "short": "Franconia", "center": (44.2270, -71.7476), "area": "franconia-notch",
                  "intro": "Franconia and Sugar Hill sit just north of Franconia Notch State Park: Franconia Ridge, "
                           "Cannon Mountain and Lonesome Lake are a short drive south."},
    "twin-mountain": {"name": "Twin Mountain and Bethlehem", "short": "Twin Mountain", "center": (44.2731, -71.5426), "area": "twin-mountain",
                      "intro": "Twin Mountain is the crossroads between Franconia Notch and Crawford Notch, close to the "
                               "Twins, the Willey Range and the west side of the Presidentials."},
    "north-conway": {"name": "North Conway", "short": "North Conway", "center": (44.0537, -71.1284), "area": "north-conway",
                     "intro": "North Conway is the Mount Washington Valley's main town, with the Moats, Kearsarge North "
                              "and the east end of the Kancamagus close by, and Pinkham Notch up Route 16."},
    "gorham": {"name": "Gorham", "short": "Gorham", "center": (44.3879, -71.1731), "area": "gorham",
               "intro": "Gorham is the gateway to the northern Presidentials, the Carter-Moriah range and the "
                        "north end of Pinkham Notch."},
}
LEVEL_ORDER = ("FAVORABLE", "CAUTION", "SERIOUS", "NOT_RECOMMENDED")
PATHS = ("/weekend", "/my48", "/my52", "/towns", *(f"/towns/{slug}" for slug in TOWNS))   # for the sitemap

_memo: dict[tuple, tuple[float, object]] = {}
_refreshing: set[tuple] = set()
_lock = threading.Lock()


def _remember(key: tuple, make, now: datetime, fresh: bool = False):
    """make(now), reused for CACHE_S. A page up to STALE_MAX_S old is still shown while a new one is drawn
    in the background, so only a visitor who comes after a long quiet spell waits for every forecast.
    fresh draws it now whatever its age."""
    if fresh:
        _memo[key] = (time.monotonic(), make(now))
        return _memo[key][1]
    with _lock:
        hit = _memo.get(key)
        age = time.monotonic() - hit[0] if hit else math.inf
        refresh = CACHE_S <= age < STALE_MAX_S and key not in _refreshing
        if refresh:
            _refreshing.add(key)
    if age < CACHE_S:
        return hit[1]
    if age < STALE_MAX_S:
        if refresh:
            threading.Thread(target=_redraw, args=(key, make), daemon=True).start()
        return hit[1]
    value = make(now)
    _memo[key] = (time.monotonic(), value)
    return value


def _redraw(key: tuple, make) -> None:
    try:
        _memo[key] = (time.monotonic(), make(datetime.now(weather.TRAIL_TZ)))
    finally:
        _refreshing.discard(key)


def drive_min(a, b) -> int:
    """The straight line plus 30% for winding roads, at 35 mph, to the nearest 5 minutes, as for food picks."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    miles = 2 * 3958.8 * math.asin(math.sqrt(h))
    return max(5, 5 * round(miles * 1.3 / 35 * 60 / 5))


def read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def built_hikes(hikes_dir: Path) -> list[dict]:
    """The index entries of every built hike."""
    return [h for h in read_json(hikes_dir / "index.json", {"hikes": []})["hikes"] if (hikes_dir / f"{h['id']}.json").is_file()]


def area_of(frontend_dir: Path = FRONTEND_DIR) -> tuple[dict[str, str], dict[str, dict]]:
    """{hike id: food-pick area key} and {area key: area}."""
    picks = read_json(frontend_dir / "data" / "food-picks.json", {"hikes": {}, "areas": {}})
    return picks.get("hikes", {}), picks.get("areas", {})


def events_between(first: str, last: str, areas: set[str] | None, frontend_dir: Path = FRONTEND_DIR) -> tuple[list[dict], dict | None]:
    """The local events in data/events.json on any day from first to last (ISO dates), in areas (None: in
    every area), soonest first, and the events calendar to find more: the areas' own, or the state's."""
    data = read_json(frontend_dir / "data" / "events.json", {})
    found = sorted((ev for ev in data.get("events", [])
                    if ev["start"] <= last and ev["end"] >= first and (areas is None or ev["area"] in areas)),
                   key=lambda ev: (ev["start"], ev["name"]))
    calendars = data.get("calendars", {})
    own = [calendars[a] for a in sorted(areas or ()) if a in calendars]
    return found, own[0] if own else data.get("default_calendar")


def forecasts(hikes_dir: Path, entries: list[dict], now: datetime) -> dict[str, tuple[dict, dict] | None]:
    """{hike id: (built hike, live weather)}, or None where the weather service didn't answer."""
    def one(entry):
        hike = read_json(hikes_dir / f"{entry['id']}.json", None)
        try:
            return entry["id"], (hike, weather.hike_weather(hike, now)) if hike else None
        except (RuntimeError, ValueError, KeyError):
            return entry["id"], None
    with ThreadPoolExecutor(WORKERS) as pool:
        return dict(pool.map(one, entries))


def day_starts(days: list[dict], now: datetime, weekdays: tuple[int, ...] | None = None) -> list[tuple[dict, str]]:
    """Each forecast day (or each one on weekdays) with its start: 8 AM, or for today the widget's start,
    leaving today out once it's too late in the morning."""
    starts = []
    for day in days:
        if weekdays is not None and date.fromisoformat(day["date"]).weekday() not in weekdays:
            continue
        if day["date"] == now.date().isoformat():
            today = widget.plan_start([day], now)
            if today:
                starts.append(today)
        else:
            starts.append((day, widget.FIRST_START))
    return starts


def day_name(day: dict) -> str:
    d = date.fromisoformat(day["date"])
    return f"{d.strftime('%A')}, {d.strftime('%B')} {d.day}"


def _row(entry: dict, rating: dict, areas_by_hike: dict, areas: dict) -> dict:
    area = areas.get(areas_by_hike.get(entry["id"], ""), {}).get("name")
    return {"id": entry["id"], "name": entry.get("name") or entry["id"], "kind": entry.get("kind"), "miles": entry.get("miles"),
            "climb_ft": entry.get("climb_ft"), "area": area, **rating}


def ratings(hikes_dir: Path, now: datetime | None = None, frontend_dir: Path = FRONTEND_DIR, fresh: bool = False) -> dict:
    """Every forecast day from the next outing on, each with every built hike's rating, best first."""
    def make(now: datetime) -> dict:
        entries = built_hikes(hikes_dir)
        live = forecasts(hikes_dir, entries, now)
        areas_by_hike, areas = area_of(frontend_dir)
        sample = next((v[1] for v in live.values() if v), None)
        days = []
        for day, start in day_starts(sample["days"], now) if sample else []:
            rows = []
            for entry in entries:
                if live.get(entry["id"]):
                    hike, forecast = live[entry["id"]]
                    rows.append(_row(entry, widget.rate_on(hike, forecast, day, start), areas_by_hike, areas))
            rows.sort(key=lambda r: (LEVEL_ORDER.index(r["level"]) if r["level"] in LEVEL_ORDER else 9,
                                     r["area"] or "~", r["name"]))
            days.append({"date": day["date"], "name": day_name(day), "label": day["label"], "start": widget.clock(start),
                         "hikes": rows})
        return {"now": now.isoformat(), "days": days, "missing": sum(1 for v in live.values() if not v),
                "total": len(entries)}
    return _remember(("ratings", str(hikes_dir)), make, now or datetime.now(weather.TRAIL_TZ), fresh)


def outlook(rated: dict) -> dict:
    """The ratings in brief, for pages that draw them in the browser (My 48): each day with each hike's
    level, back-by time and top reason."""
    return {"days": [{"date": d["date"], "label": d["label"], "name": d["name"], "start": d["start"],
                      "hikes": {r["id"]: {"level": r["level"], "back_by": r["back_by"], "reason": r["reason"]} for r in d["hikes"]}}
                     for d in rated["days"]]}


def refresh(hikes_dir: Path) -> None:
    """Draws the ratings and every town guide afresh, so visitors never wait for the forecasts."""
    ratings(hikes_dir, fresh=True)
    for slug in TOWNS:
        town(hikes_dir, slug, fresh=True)


def weekend(hikes_dir: Path, now: datetime | None = None, frontend_dir: Path = FRONTEND_DIR) -> dict:
    """This weekend's days, each with every built hike's rating, best first."""
    rated = ratings(hikes_dir, now, frontend_dir)
    return {**rated, "days": [d for d in rated["days"] if date.fromisoformat(d["date"]).weekday() in WEEKEND]}


def town(hikes_dir: Path, slug: str, now: datetime | None = None, frontend_dir: Path = FRONTEND_DIR,
         fresh: bool = False) -> dict | None:
    """A town's nearby hikes rated for the next outing, its food picks and its swim spots; None for an unknown town."""
    info = TOWNS.get(slug)
    if not info:
        return None
    def make(now: datetime) -> dict:
        near = [(drive_min(info["center"], h["trailhead"]), h) for h in built_hikes(hikes_dir) if h.get("trailhead")]
        near = sorted([(m, h) for m, h in near if m <= TOWN_DRIVE_MAX_MIN], key=lambda t: (t[0], t[1].get("name") or t[1]["id"]))
        live = forecasts(hikes_dir, [h for _, h in near], now)
        areas_by_hike, areas = area_of(frontend_dir)
        hikes = []
        for minutes, entry in near:
            got = live.get(entry["id"])
            rating = widget.rate(*got) if got else None
            hikes.append({**_row(entry, rating or {}, areas_by_hike, areas), "drive_min": minutes, "rated": bool(rating)})
        when = next((h["when"] for h in hikes if h["rated"]), None)
        swims, seen = [], set()
        spots = read_json(frontend_dir / "data" / "swim-spots.json", {})
        for _, entry in near:
            for found in spots.get(entry["id"], []):
                spot = found["spot"]
                if spot["id"] in seen or not spot.get("swimming_allowed", True) or not found.get("location"):
                    continue
                seen.add(spot["id"])
                swims.append({"name": spot["name"], "details": found.get("details"), "river": found.get("river"),
                              "drive_min": drive_min(info["center"], found["location"]), "hike": entry["id"]})
        swims.sort(key=lambda s: (s["drive_min"], s["name"]))
        area = areas.get(info["area"], {})
        food = sorted(area.get("picks", []), key=lambda p: (not p.get("family_owned"), p["drive_min"]))
        nearby_areas = {info["area"]} | {areas_by_hike[h["id"]] for _, h in near if h["id"] in areas_by_hike}
        events, calendar = events_between(now.date().isoformat(), (now.date() + timedelta(days=EVENT_DAYS_AHEAD)).isoformat(),
                                          nearby_areas, frontend_dir)
        return {"slug": slug, **info, "hikes": hikes, "when": when, "food": food, "swims": swims[:6],
                "events": events, "calendar": calendar}
    return _remember(("town", slug, str(hikes_dir)), make, now or datetime.now(weather.TRAIL_TZ), fresh)


# ---------- pages

def signup_url() -> str | None:
    url = os.environ.get("NEWSLETTER_URL", "").strip()
    return url if url.startswith("https://") else None


def _styles_version(frontend_dir: Path = FRONTEND_DIR) -> str:
    try:
        found = re.search(r"styles\.css\?v=(\d+)", (frontend_dir / "index.html").read_text(encoding="utf-8"))
    except OSError:
        found = None
    return found.group(1) if found else "1"


def _feet(n) -> str:
    return f"{n:,} ft" if isinstance(n, (int, float)) else ""


def _meta(row: dict, *extra: str) -> str:
    bits = [f"{row['miles']:.1f} mi" if isinstance(row.get("miles"), (int, float)) else "",
            f"{_feet(row.get('climb_ft'))} climb" if row.get("climb_ft") else "", *extra]
    return " · ".join(b for b in bits if b)


def _badge(level: str) -> str:
    return f'<span class="badge badge-small level-{level}">{widget.LEVEL_LABELS.get(level, level)}</span>'


def signup_box(url: str | None) -> str:
    if not url:
        return ""
    return (f'<aside class="signup"><div><h2 class="signup-title">{NEWSLETTER_NAME}</h2>'
            "<p>Every Friday morning: where the mountains look good this weekend, what to skip and where to eat after. Free.</p></div>"
            f'<a class="signup-button" href="{html.escape(url)}" target="_blank" rel="noopener">Get it free</a></aside>')


def area_chips(current: str | None, link, anywhere: str | None = None) -> str:
    """The row of areas to pick where you're staying from, the current one marked: link(slug) is each
    chip's address, and anywhere, if given, the address of an "Anywhere" chip that clears the choice."""
    marked = ' aria-current="page"'
    chips = ([f'<a href="{html.escape(anywhere)}"{marked if current is None else ""}>Anywhere</a>'] if anywhere else []) + [
        f'<a href="{html.escape(link(slug))}"{marked if slug == current else ""}>{html.escape(t["short"])}</a>'
        for slug, t in TOWNS.items()]
    return f'<nav class="area-chips" aria-label="Where you\'re staying"><span>Staying near</span>{"".join(chips)}</nav>'


def near_town(slug: str, hikes: list[dict]) -> dict[str, int]:
    """{hike id: drive minutes} for the built hikes whose trailheads are within a short drive of a town."""
    center = TOWNS[slug]["center"]
    minutes = {h["id"]: drive_min(center, h["trailhead"]) for h in hikes if h.get("trailhead")}
    return {hike_id: m for hike_id, m in minutes.items() if m <= TOWN_DRIVE_MAX_MIN}


def _event_dates(ev: dict) -> str:
    """When an event is on, in words: "Saturday, December 5", "November 27 to 29" or "November 30 to December 2"."""
    start, end = date.fromisoformat(ev["start"]), date.fromisoformat(ev["end"])
    if start == end:
        return f"{start:%A}, {start:%B} {start.day}"
    return f"{start:%B} {start.day} to {'' if start.month == end.month else f'{end:%B} '}{end.day}"


def _directions(ev: dict) -> str:
    return "https://www.google.com/maps/dir/?api=1&" + urllib.parse.urlencode({"destination": f'{ev["name"]}, {ev["where"]}'})


def _event_town(ev: dict) -> str:
    """The town in an event's address ("2 Union St, Littleton, NH": Littleton)."""
    parts = ev["where"].split(", ")
    return parts[-2] if len(parts) >= 2 else ev["where"]


def _event_links(ev: dict) -> str:
    """Directions to an event and a link to add it to Google Calendar, on its dates (its hours vary)."""
    e = html.escape
    last = date.fromisoformat(ev["end"]) + timedelta(days=1)
    calendar = "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode({
        "action": "TEMPLATE", "text": ev["name"], "dates": f'{ev["start"].replace("-", "")}/{last:%Y%m%d}',
        "details": f'{ev["hours"]}. {ev["why"]} Check with the host before you go.', "location": ev["where"]})
    return (f'<p class="pick-links"><a href="{e(_directions(ev))}" target="_blank" rel="noopener">Directions</a>'
            f'<a href="{e(calendar)}" target="_blank" rel="noopener">Add to Google Calendar</a></p>')


def things_to_do(title: str, events: list[dict], calendar: dict | None, empty: str) -> str:
    """Local festivals and events hosted by businesses and towns nearby, in the style of the hike page's
    places to eat: the first as a forest-green sign with directions and a calendar link, the rest as trail
    markers, then where to find more. empty is what to say when none are listed."""
    e = html.escape
    if events:
        first, rest = events[0], events[1:]
        partner = first.get("partner")
        peek = f'Our pick: {first["name"]}, {_event_dates(first)}'
        card = (f'<div class="pick{" partner" if partner else ""}">'
                f'<p class="pick-label">{"Local partner" if partner else "Our pick for a day off the mountain"}</p>'
                f'<h3>{e(first["name"])}</h3>'
                f'<p class="pick-line">{e(_event_dates(first))} · {e(first["hours"])} · {e(first["where"])}</p>'
                f'<p class="pick-why">{e(first["why"])}</p>{_event_links(first)}</div>')
    else:
        rest, peek = [], empty.split(". ")[0].rstrip(".") + "."
        card = f'<p class="muted">{e(empty)}</p>'
    markers = "".join(
        f'<li><a class="stop" href="{e(_directions(ev))}" target="_blank" rel="noopener"><span class="stop-name">{e(ev["name"])}</span>'
        f'<span class="stop-meta">{e(_event_dates(ev))} · {e(_event_town(ev))}</span></a></li>' for ev in rest)
    more = (f'<div class="stops"><h3>More coming up</h3><ul class="stops-list">{markers}</ul>'
            '<p class="stops-hint">Choose one for directions.</p></div>' if markers else "")
    note = ("Events are listed from their hosts' public announcements; details can change, so check with the host before you go."
            + (f' For more, see <a href="{e(calendar["url"])}" target="_blank" rel="noopener">{e(calendar["name"])}</a>.' if calendar else ""))
    return (f'    <details class="widget events-widget" data-for="events" open><summary><span class="widget-name">{e(title)}</span>'
            f'<span class="widget-peek">{e(peek)}</span></summary><section>{card}{more}<p class="data-note">{note}</p></section></details>')


def pick_cards(picks: list[tuple[str, str, dict]], careful: bool = False) -> str:
    """The home page's cards, one good hike of each size: its size, name, miles, climb and back-by time,
    with the drive when there's a town to drive from, or else its area. careful marks cards for a day
    with nothing Favorable: each is a Caution hike, with what to watch for in place of the blurb."""
    e = html.escape
    nbsp = "\u00a0"   # keeps "2:45 PM" on one line
    cards = []
    for label, blurb, r in picks:
        where = (f'{r["drive_min"]} min drive' if "drive_min" in r else f'Near {r["area"]}' if r.get("area") else "")
        if careful:
            label, blurb = f"{label} · go prepared", r.get("reason") or blurb
        cards.append(
            f'<a class="home-pick{" careful" if careful else ""}" href="/?hike={e(r["id"])}"><span class="home-pick-size">{e(label)}</span>'
            f'<span class="home-pick-name">{e(r["name"])}</span>'
            f'<span class="home-pick-meta">{e(_meta(r))}</span>'
            f'<span class="home-pick-back">Back by {e(r["back_by"].replace(" ", nbsp))}</span>'
            + (f'<span class="home-pick-area">{e(where)}</span>' if where else "")
            + f'<span class="home-pick-blurb">{e(blurb)}</span><span class="home-pick-go">See the plan</span></a>')
    return f'    <div class="home-picks">{"".join(cards)}</div>'


def shell(title: str, description: str, path: str, heading: str, tag: str, body: str, script: str | None = None) -> str:
    """A guide page in the site's look: the masthead, the page heading and the footer links, with the
    home-screen prompt and, if given, the page's own script."""
    v = _styles_version()
    return (f'<!doctype html>\n<html lang="en">\n<head>\n  <meta charset="utf-8">\n'
            f'  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"  {pages.head_tags(title, description, pages.SITE_URL + path)}\n"
            f'  <link rel="icon" href="/img/logo.svg" type="image/svg+xml">\n  <meta name="theme-color" content="#1c3a2e">\n'
            f'  <link rel="preconnect" href="https://fonts.googleapis.com">\n'
            f'  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
            f'  <link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@500;600;700&family=Public+Sans:wght@400;500;600&display=swap" rel="stylesheet">\n'
            f'  <link rel="stylesheet" href="/styles.css?v={v}">\n  <link rel="manifest" href="/manifest.json">\n'
            f'  <script src="/install.js?v={v}" defer></script>\n'
            + (f'  <script src="/{script}?v={v}" defer></script>\n' if script else "")
            + '</head>\n<body>\n'
            f'  <main class="page guide-page">\n    <header class="masthead">\n'
            f'      <a class="brand" href="/" aria-label="{pages.SITE_NAME}, home">\n'
            f'        <img class="brand-logo" src="/img/logo.svg" alt="" width="58" height="58">\n'
            f'        <span class="brand-text"><span class="brand-name">{pages.SITE_NAME}</span>\n'
            f'          <span class="brand-tag">{html.escape(tag)}</span></span>\n      </a>\n'
            f'      <nav class="guide-nav" aria-label="Plan a trip"><a href="/weekend">This weekend</a><a href="/my48">My lists</a><a href="/towns">Areas</a></nav>\n'
            f"    </header>\n    <h1 class=\"trail-title\">{html.escape(heading)}</h1>\n{body}\n"
            f'    <p class="footer-links"><a href="/weekend">This weekend</a> · <a href="/towns">Areas</a> · <a href="/about.html">About</a> · <a href="/terms.html">Terms, safety and privacy</a></p>\n    <p class="footer-legal">Ratings are a planning aid, not a guarantee: mountain conditions change quickly and forecasts can be wrong. In an emergency, call 911. © Live Free or Hike.</p>\n'
            f"  </main>\n</body>\n</html>\n")


def _hike_link(row: dict) -> str:
    return f'<a href="/?hike={html.escape(row["id"])}">{html.escape(row["name"])}</a>'


def weekend_page(data: dict, signup: str | None = None, frontend_dir: Path = FRONTEND_DIR) -> str:
    e = html.escape
    top = highlights(data, frontend_dir)
    parts = ['    <p class="guide-lede">Every day we check the mountain forecast for every hike on the site, so you know what '
             "to expect before you go. Here's each one rated for Saturday and Sunday, for an everyday hiker with an 8 AM "
             f"start: {widget.TYPICAL_IN_WORDS}. Pick your peak over coffee, then tap a hike to change the start time, pace or gear.</p>"]
    if top:
        parts.append(f'    <p class="guide-headline">{e(top["headline"])}</p>')
    parts.append('    <div class="weekend-body">')   # on a phone, the cards move below the ratings
    if top:
        cards = []
        if top["food"]:
            near = f' near {e(top["featured"]["area"])}' if top["featured"].get("area") else ""
            cards.append(f'<div class="guide-card"><h3>After your hike</h3><p><strong>{e(top["food"]["name"])}</strong>{near}. '
                         f'{e(top["food"]["why"])}</p></div>')
        if top["fact"]:
            fact = top["fact"]
            source = fact["sources"][0] if fact.get("sources") else None
            cite = f' <a class="guide-source" href="{e(source["url"])}">{e(source["name"])}</a>' if source else ""
            cards.append(f'<div class="guide-card"><h3>Trail lore: {e(fact["title"])}</h3><p>{e(fact["text"])}{cite}</p></div>')
        cards.append(f'<div class="guide-card"><h3>Before you go</h3><p>{e(top["tip"])} Leave your plan with someone.</p></div>')
        parts.append(f'    <div class="guide-cards">{"".join(cards)}</div>')
    if not data["days"]:
        parts.append('    <p class="guide-empty">The weekend isn\'t in the forecast yet: ratings for Saturday open on Wednesday, '
                     "and for Sunday on Thursday. Until then, each hike's page rates today and the next few days.</p>")
    parts += [day_section(day, title=day["name"], open_=i == 0) for i, day in enumerate(data["days"])]
    parts.append("    </div>")
    if data["missing"]:
        parts.append(f'    <p class="guide-note">{data["missing"]} of {data["total"]} hikes couldn\'t be rated just now because the '
                     "weather service didn't answer; they'll be back on the next refresh.</p>")
    parts += [area_chips(None, lambda slug: f"/towns/{slug}"), signup_box(signup)]
    return shell(f"Hiking this weekend in New Hampshire | {pages.SITE_NAME}",
                 "Which New Hampshire hikes look good this Saturday and Sunday, rated from the mountain forecast for a typical day hike.",
                 "/weekend", "This weekend in the mountains", "This weekend's conditions", "\n".join(p for p in parts if p))


def day_section(day: dict, title: str, open_: bool, pick: bool = True) -> str:
    """One day's ratings for every hike, folded under its title: the pick, then Favorable by area, go
    prepared with the reason, and better another day."""
    e = html.escape
    groups = {level: [r for r in day["hikes"] if r["level"] == level] for level in LEVEL_ORDER}
    good, careful = groups["FAVORABLE"], groups["CAUTION"]
    icy, skip = _split_icy(groups["SERIOUS"] + groups["NOT_RECOMMENDED"])
    parts = [f'    <details class="guide-day guide-fold"{" open" if open_ else ""}><summary><h2>{e(title)}</h2>'
             f'<p class="guide-sub">{_counts(len(good), len(careful), len(icy), len(skip))}, '
             f'starting at {e(day["start"])} with {e(widget.TYPICAL_IN_WORDS)}.</p></summary>']
    best = day_pick(day) if pick else None
    if best:
        parts.append(f'<p class="guide-pick"><span class="guide-pick-label">Our pick</span> {_hike_link(best)}'
                     f'<span class="guide-meta">{e(_meta(best, "back by " + best["back_by"]))}</span></p>')
    if good:
        by_area: dict[str, list] = {}
        for r in good:
            by_area.setdefault(r["area"] or "Elsewhere in New Hampshire", []).append(r)
        parts.append(f'<h3 class="guide-group">{_badge("FAVORABLE")} Conditions look good</h3>')
        for area in sorted(by_area, key=lambda a: (a.startswith("Elsewhere"), a)):
            items = "".join(f'<li>{_hike_link(r)}<span class="guide-meta">{e(_meta(r, "back by " + r["back_by"]))}</span></li>'
                            for r in by_area[area])
            parts.append(f'<p class="guide-area">{e(area)}</p><ul class="guide-list cols">{items}</ul>')
    if careful:
        items = "".join(f'<li>{_hike_link(r)}<span class="guide-meta">{e(r["reason"] or _meta(r))}</span></li>' for r in careful)
        parts.append(f'<h3 class="guide-group">{_badge("CAUTION")} Go prepared</h3><ul class="guide-list cols">{items}</ul>')
    if icy:
        parts.append(_icy_group(icy, lambda r: _meta(r, "back by " + r["back_by"])))
    if skip:
        items = " · ".join(_hike_link(r) for r in skip)
        parts.append(f'<h3 class="guide-group">{_badge("SERIOUS")} Better another day</h3><p class="guide-skip">{items}</p>')
    parts.append("</details>")
    return "".join(parts)


def _split_icy(skip: list[dict]) -> tuple[list[dict], list[dict]]:
    """Hikes that are better another day, split into the ones only too icy for shoes alone, which rate
    Caution with microspikes, and the rest."""
    return [r for r in skip if widget.icy_only(r)], [r for r in skip if not widget.icy_only(r)]


def _counts(good: int, careful: int, icy: int, skip: int) -> str:
    """How a day's hikes divide up, e.g. 12 look good, 3 need care, 20 need microspikes, 4 to skip."""
    return (f"{good} look good, {careful} need care, "
            + (f"{icy} {'needs' if icy == 1 else 'need'} microspikes, " if icy else "") + f"{skip} to skip")


def _icy_group(icy: list[dict], meta) -> str:
    """The hikes too icy for shoes alone, with what it takes to go: microspikes and the know-how to use them."""
    items = "".join(f'<li>{_hike_link(r)}<span class="guide-meta">{html.escape(meta(r))}</span></li>' for r in icy)
    return (f'<h3 class="guide-group">{_badge("CAUTION")} Only with microspikes</h3>'
            '<p class="guide-note">Too icy for shoes alone. With microspikes, and the know-how to use them, these rate Caution.</p>'
            f'<ul class="guide-list cols">{items}</ul>')


# ---------- the home page: one question, where to hike, answered quietly

SIZES = (("easy", "Something easy", "Short and gentle: a good first hike or a slow morning."),
         ("half", "A half day", "A real climb that still leaves the afternoon."),
         ("big", "A big day", "Long miles and a big climb, for fit hikers who start early."))


def size_of(row: dict) -> str:
    """easy, half or big, from the hike's miles and climb."""
    miles, climb = row.get("miles") or 0, row.get("climb_ft") or 0
    if miles <= 4 and climb < 1200:
        return "easy"
    return "big" if miles >= 8 or climb >= 3000 else "half"


def home_day(days: list[dict], now: datetime) -> dict:
    """The day the home page answers for first: Saturday on a Thursday or Friday, otherwise the next outing."""
    if now.weekday() in (3, 4):
        saturday = next((d for d in days if date.fromisoformat(d["date"]).weekday() == 5), None)
        if saturday:
            return saturday
    return days[0]


def _when(day: dict) -> str:
    return {"Today": "today", "Tomorrow": "tomorrow"}.get(day.get("label"), f"on {_weekday(day)}")


def home_picks(day: dict, level: str = "FAVORABLE") -> tuple[list[tuple[str, str, dict]], list[dict]]:
    """One hike of each size rated level (Favorable, unless asked for another), with its label and blurb,
    then up to five more."""
    good = sorted((r for r in day["hikes"] if r["level"] == level), key=lambda r: -(r.get("climb_ft") or 0))
    picks = [(label, blurb, next(r for r in good if size_of(r) == size))
             for size, label, blurb in SIZES if any(size_of(r) == size for r in good)]
    chosen = {r["id"] for _, _, r in picks}
    return picks, [r for r in good if r["id"] not in chosen][:5]


def home_page(rated: dict, day_date: str | None, hikes: list[dict], now: datetime, signup: str | None = None,
              near: str | None = None) -> str:
    """Where to hike on a day, anywhere or, with near, within a short drive of the town you're staying in."""
    e = html.escape
    days = rated["days"]
    town = TOWNS.get(near) if near else None
    if town:
        close = near_town(near, hikes)
        days = [{**d, "hikes": [{**r, "drive_min": close[r["id"]]} for r in d["hikes"] if r["id"] in close]} for d in days]
    else:
        near = None
    place = f" near {town['short']}" if town else ""
    finder = ('<form class="home-find" action="/" method="get"><label for="home-hike">Know where you\'re going?</label>'
              '<select id="home-hike" name="hike">'
              + "".join(f'<option value="{e(h["id"])}">{e(h.get("name") or h["id"])}</option>'
                        for h in sorted(hikes, key=lambda h: h.get("name") or h["id"]))
              + '</select><button type="submit">See the hike</button></form>') if hikes else ""
    if not days:
        body = ['    <p class="guide-lede">Live weather isn\'t answering right now, so today\'s ratings will be back shortly. '
                "You can still open any hike for its trail, food and swim spots.</p>", finder, signup_box(signup)]
        return shell(pages.HOME_TITLE, pages.HOME_DESCRIPTION, "/", "Where to hike", "New Hampshire hiking conditions",
                     "\n".join(b for b in body if b))
    day = next((d for d in days if d["date"] == day_date), None) or home_day(days, now)
    when = _when(day)
    picks, more = home_picks(day)
    def day_link(d: dict) -> str:
        return f'/?day={d["date"]}' + (f"&near={near}" if near else "")
    good = [r for r in day["hikes"] if r["level"] == "FAVORABLE"]
    careful = [r for r in day["hikes"] if r["level"] == "CAUTION"]
    skip = [r for r in day["hikes"] if r["level"] in ("SERIOUS", "NOT_RECOMMENDED")]
    icy = _split_icy(skip)[0]
    careful_picks = [] if good else home_picks(day, "CAUTION")[0]
    better = None if good else next((d for d in days if d["date"] > day["date"]
                                     and any(r["level"] == "FAVORABLE" for r in d["hikes"])), None)

    current = ' aria-current="page"'
    tabs = "".join(f'<a href="{e(day_link(d))}"{current if d is day else ""}>{e(d["label"])}</a>' for d in days)
    chips = area_chips(near, lambda slug: f'/?day={day["date"]}&near={slug}', anywhere=f'/?day={day["date"]}')
    body = [f'    <nav class="home-days" aria-label="Day">{tabs}</nav>', chips,
            f'    <p class="guide-lede">{e(how_many(len(good)))}{e(place)} {"looks" if len(good) == 1 else "look"} good '
            f'for {e(when.removeprefix("on "))}{f", {len(good)} by our count," if len(good) > 1 else ""} based on the mountain forecast for {e(an(day["start"]))} {e(day["start"])} start'
            f'. Rated for {e(widget.TYPICAL_IN_WORDS)}.</p>' if good else
            f'    <p class="guide-lede">Nothing{e(place)} rates Favorable {e(when)} with {e(an(day["start"]))} {e(day["start"])} start, '
            f'but {len(careful)} {"hike rates" if len(careful) == 1 else "hikes rate"} Caution, for hikers who come prepared. '
            f'{"Here it is" if len(careful) == 1 else "Here are the best of them"}, with what to watch for.</p>' if careful else
            f'    <p class="guide-lede">It\'s a tough day up high{e(place)} {e(when)}: nothing rates Favorable with {e(an(day["start"]))} '
            f'{e(day["start"])} start. Open a hike to try a later start, or look at another day.</p>' if skip else
            f'    <p class="guide-lede">The ratings{e(place)} for {e(when.removeprefix("on "))} aren\'t ready yet: the weather service '
            "hasn't answered for every hike. Check back shortly, or open a hike to see its forecast.</p>"]
    if better:
        count = sum(r["level"] == "FAVORABLE" for r in better["hikes"])
        body.append(f'    <p class="home-better">Looking for an easier day? <a href="{e(day_link(better))}">{e(_weekday(better))}</a> '
                    f'has {count} {"hike that looks" if count == 1 else "hikes that look"} good.</p>')
    if picks:
        body.append(pick_cards(picks))
    elif careful_picks:
        body.append(pick_cards(careful_picks, careful=True))
    if town:
        body.append(f'    <p class="guide-more"><a href="/towns/{e(near)}">The {e(town["short"])} guide: where to eat after and swim spots</a></p>')
    if more:
        items = "".join(f'<li>{_hike_link(r)}<span class="guide-meta">{e(_meta(r, *_drive(r)))}</span></li>' for r in more)
        body.append(f'    <section class="home-more"><h2>More good hikes{e(place)} {e(when)}</h2><ul class="guide-list cols">{items}</ul></section>')
    if skip:
        names = [r["name"] for r in skip[:2]] + ([f"{len(skip) - 2} more"] if len(skip) > 2 else [])
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        spikes = ("" if not icy else " With microspikes, it rates Caution." if len(skip) == 1
                  else f' With microspikes, {len(icy)} of them {"rates" if len(icy) == 1 else "rate"} Caution.')
        body.append(f'    <p class="home-skip">Better another day: {e(listed)}.{e(spikes)}</p>')
    if not good:
        areas_by_hike, _ = area_of()
        areas = ({town["area"]} | {areas_by_hike[h] for h in near_town(near, hikes) if h in areas_by_hike}) if town else None
        events, calendar = events_between(day["date"], day["date"], areas)
        body.append(things_to_do(f"Not a mountain day? Things to do{place} instead", events, calendar,
                                 f"Nothing on our list {when} yet. Each hike's page lists family-owned places to eat nearby, "
                                 "a good way to spend a stormy day."))
    body.append(day_section(day, title=f"Every hike{place} {when}", open_=False, pick=False))
    body.append(f'    <p class="home-tip"><strong>Before you go:</strong> {e(season_tip(date.fromisoformat(day["date"])))}</p>')
    body += [finder, signup_box(signup)]
    return shell(pages.HOME_TITLE, pages.HOME_DESCRIPTION, "/", f"Where to hike{place} {when}", "New Hampshire hiking conditions",
                 "\n".join(b for b in body if b))


def how_many(count: int) -> str:
    """The home page's count of good hikes in words: one hike, a few, several or plenty."""
    return "One hike" if count == 1 else "A few hikes" if count <= 5 else "Several hikes" if count <= 12 else "Plenty of hikes"


def an(clock_text: str) -> str:
    """The article for a start time read aloud: an 8:00 AM or 11:00 AM start, a 9:30 AM one."""
    return "an" if clock_text.startswith(("8", "11")) else "a"


def _drive(row: dict) -> list[str]:
    return [f'{row["drive_min"]} min drive'] if "drive_min" in row else []


PEAK_LISTS = {   # as in lists.js: the heading, the page's tag line and what it tracks
    "48": ("/my48", "My 48", "The NH 4,000-footers", "New Hampshire's 48 four-thousand-footers"),
    "52": ("/my52", "My 52 With a View", "The NH 52 With a View", "New Hampshire's 52 With a View"),
}


def lists_page(which: str = "48", signup: str | None = None) -> str:
    """The peak-list checklists, the 48 or the 52 With a View first. The peaks and the day's ratings are
    drawn in the browser (lists.js), because which peaks you've climbed is kept only on your own device."""
    path, heading, tag, what = PEAK_LISTS[which]
    body = [f'    <p class="guide-lede">Tick off {what} as you climb them, with the date you did each one, and see which '
            "of the ones you have left look good. Your lists are saved on this device only: no account, nothing sent anywhere.</p>",
            f'    <div id="my-lists" class="my48" data-list="{which}" aria-live="polite"><p class="guide-note">Loading your list…</p></div>',
            '    <noscript><p class="guide-note">Your lists need JavaScript to be kept on this device.</p></noscript>',
            signup_box(signup)]
    return shell(f"{heading}: track {what} | {pages.SITE_NAME}",
                 f"Check off {what}, with the date you climbed each, and see which peaks you have left look good this weekend.",
                 path, heading, tag, "\n".join(b for b in body if b), script="lists.js")


def town_page(data: dict, signup: str | None = None) -> str:
    """A town's guide: where you're staying picked at the top, the day's best nearby hikes as cards, the
    rest by rating with the drive, then where to eat after and where to swim."""
    e = html.escape
    rated = [r for r in data["hikes"] if r["rated"]]
    picks, _ = home_picks({"hikes": rated})
    chosen = {r["id"] for _, _, r in picks}
    good = [r for r in rated if r["level"] == "FAVORABLE" and r["id"] not in chosen]
    careful = [r for r in rated if r["level"] == "CAUTION"]
    icy, skip = _split_icy([r for r in rated if r["level"] in ("SERIOUS", "NOT_RECOMMENDED")])
    unrated = [r for r in data["hikes"] if not r["rated"]]
    when = data["when"] or ""
    when = when[0].lower() + when[1:] if when.startswith(("Today", "Tomorrow")) else when

    body = [area_chips(data["slug"], lambda slug: f"/towns/{slug}"),
            f'    <p class="guide-lede">{e(data["intro"])}</p>']
    if data["hikes"]:
        count = f'{len(data["hikes"])} hikes start within about {TOWN_DRIVE_MAX_MIN} minutes'
        body.append(f'    <p class="guide-sub">{count}' + (f', rated for {e(when)}. Drive times are rough.' if when else ".") + "</p>")
    else:
        body.append('    <p class="guide-empty">No hikes on the site start near here yet.</p>')
    if picks:
        body += ['    <h2 class="area-heading">Our picks nearby</h2>', pick_cards(picks)]
    elif rated:
        body.append('    <p class="home-skip">Nothing nearby rates Favorable for a typical start. Open a hike to try a later '
                    'start, or see <a href="/weekend">the weekend</a>.</p>')
    groups = []
    if good:
        items = "".join(f'<li>{_hike_link(r)}<span class="guide-meta">{e(_meta(r, *_drive(r), "back by " + r["back_by"]))}</span></li>'
                        for r in good)
        groups.append(f'<h3 class="guide-group">{_badge("FAVORABLE")} More with good conditions</h3><ul class="guide-list cols">{items}</ul>')
    if careful:
        items = "".join(f'<li>{_hike_link(r)}<span class="guide-meta">{e(" · ".join([*_drive(r), r["reason"] or _meta(r)]))}</span></li>'
                        for r in careful)
        groups.append(f'<h3 class="guide-group">{_badge("CAUTION")} Go prepared</h3><ul class="guide-list cols">{items}</ul>')
    if icy:
        groups.append(_icy_group(icy, lambda r: " · ".join([*_drive(r), _meta(r)])))
    if skip:
        groups.append(f'<h3 class="guide-group">{_badge("SERIOUS")} Better another day</h3>'
                      f'<p class="guide-skip">{" · ".join(_hike_link(r) for r in skip)}</p>')
    if unrated:
        groups.append('<h3 class="guide-group">Not rated right now</h3>'
                      f'<p class="guide-skip">{" · ".join(_hike_link(r) for r in unrated)}</p>')
    if groups:
        body.append(f'    <details class="guide-day guide-fold"><summary><h2>Every hike near {e(data["short"])}</h2>'
                    f'<p class="guide-sub">{_counts(len(good) + len(chosen), len(careful), len(icy), len(skip))}.</p>'
                    f'</summary>{"".join(groups)}</details>')
    if data.get("events") or data.get("calendar"):
        body.append(things_to_do(f"Coming up near {data['short']}", data.get("events", []), data.get("calendar"),
                                 "Nothing on our list for the next two weeks yet."))
    if data["food"]:
        cards = "".join(
            f'<div class="area-food"><p class="area-food-kind">{e(p["kind"])}'
            + ('<span class="area-food-tag">Family-owned</span>' if p.get("family_owned") else "") + "</p>"
            f'<p class="area-food-name">{e(p["name"])}</p><p class="area-food-why">{e(p["why"])}</p>'
            f'<p class="area-food-where">{e(p["address"])}</p></div>' for p in data["food"])
        body.append(f'    <h2 class="area-heading">After your hike</h2><p class="guide-sub">Our picks, family-owned first. '
                    f'Hours change, so check before you go.</p><div class="area-foods">{cards}</div>')
    if data["swims"]:
        swims = "".join(
            f'<li><a href="/?hike={e(s["hike"])}">{e(s["name"])}</a> <span class="guide-kind">{s["drive_min"]} min drive</span>'
            f'<span class="guide-meta">{e(s["details"] or (s["river"] or ""))}</span></li>' for s in data["swims"])
        body.append(f'    <h2 class="area-heading">Swim spots</h2><p class="guide-sub">Tap one for its hike\'s page, which '
                    f'checks the water against the nearest river gauge. Swim where it\'s allowed, never alone.</p>'
                    f'<ul class="guide-list area-swims">{swims}</ul>')
    body += ['    <p class="guide-more"><a href="/weekend">See this weekend\'s ratings for every hike</a></p>', signup_box(signup)]
    return shell(f"Hiking near {data['short']}, NH: today's conditions | {pages.SITE_NAME}",
                 f"Hikes near {data['name']}, NH rated for today's mountain forecast, with places to eat after and swim spots.",
                 f"/towns/{data['slug']}", f"Hiking near {data['name']}", "Area guide", "\n".join(b for b in body if b))


def towns_page(signup: str | None = None, rated: dict | None = None, hikes: list[dict] | None = None) -> str:
    """The area guides as cards, each with how many hikes start nearby and, when the ratings are in, how
    many look good on the next outing."""
    e = html.escape
    day = rated["days"][0] if rated and rated.get("days") else None
    levels = {r["id"]: r["level"] for r in day["hikes"]} if day else {}
    cards = []
    for slug, t in TOWNS.items():
        close = near_town(slug, hikes or [])
        good = sum(1 for hike_id in close if levels.get(hike_id) == "FAVORABLE")
        counts = []
        if close:
            counts.append(f'{len(close)} {"hike" if len(close) == 1 else "hikes"} within {TOWN_DRIVE_MAX_MIN} min')
        if day and close:
            counts.append(f'{good} {"looks" if good == 1 else "look"} good {_when(day)}')
        cards.append(f'<a class="area-card" href="/towns/{slug}"><span class="area-card-name">{e(t["short"])}</span>'
                     + (f'<span class="area-card-full">{e(t["name"])}</span>' if t["name"] != t["short"] else "")
                     + (f'<span class="area-card-count">{e(" · ".join(counts))}</span>' if counts else "")
                     + f'<span class="area-card-intro">{e(t["intro"])}</span><span class="home-pick-go">Open the guide</span></a>')
    body = ['    <p class="guide-lede">Pick where you\'re staying. Each guide rates the hikes within a short drive for the next '
            "outing, with where to eat after and where to swim.</p>",
            f'    <div class="area-cards">{"".join(cards)}</div>', signup_box(signup)]
    return shell(f"White Mountains area guides for hikers | {pages.SITE_NAME}",
                 "Hikes rated for today, places to eat after and swim spots near Lincoln, Franconia, Twin Mountain, North Conway and Gorham.",
                 "/towns", "Area guides", "Area guides", "\n".join(b for b in body if b))


STAY_MIN = 45   # time at the table, as on the hike page: a place has to be open this long after you arrive


def _minutes(clock_text: str) -> int:
    """'2:45 PM' or '14:45' as minutes after midnight."""
    hours, minutes = map(int, clock_text.split()[0].split(":"))
    if clock_text.endswith("PM") and hours != 12:
        hours += 12
    elif clock_text.endswith("AM") and hours == 12:
        hours = 0
    return hours * 60 + minutes


def after_hike_pick(hike_id: str, back_by: str | None = None, frontend_dir: Path = FRONTEND_DIR) -> dict | None:
    """The food pick for a hike's area that the site would suggest first: family-owned, then nearest. With
    back_by, only places still open for a meal when you'd get there, by their posted hours."""
    areas_by_hike, areas = area_of(frontend_dir)
    picks = [p for p in areas.get(areas_by_hike.get(hike_id, ""), {}).get("picks", []) if p.get("choice") != "quick"]
    if back_by:
        arrive = _minutes(back_by)
        picks = [p for p in picks
                 if (not p.get("closes") or arrive + p["drive_min"] + STAY_MIN <= _minutes(p["closes"]))
                 and (not p.get("opens") or _minutes(p["opens"]) <= arrive + p["drive_min"])]
    return min(picks, key=lambda p: (not p.get("family_owned"), p["drive_min"]), default=None)


SEASON_TIPS = {   # by month: the one thing a New England hiker should pack or plan for
    (12, 1, 2, 3): "Winter rules up high: microspikes or snowshoes, a puffy and spare mittens, and a headlamp. "
                   "Daylight's short, so pick a turnaround time and stick to it.",
    (4, 5): "It's mud season: high trails are soft and easy to damage, and ice hangs on near the summits. "
            "Lower, drier routes are the kind choice this time of year.",
    (6, 7, 8): "Afternoon storms build fast in the summer. Start early and be off the ridges by early afternoon "
               "if the clouds start stacking up.",
    (9,): "Fall days are crisp and getting shorter. Toss a warm layer and a headlamp in the pack, even if it's "
          "shorts weather at the trailhead.",
    (10, 11): "The sun's setting early now, around half past four by November, and ice forms up high on cold nights. "
              "Carry a headlamp, a hat, gloves and microspikes, even when it feels mild in the parking lot.",
}


def season_tip(day: date) -> str:
    return next(tip for months, tip in SEASON_TIPS.items() if day.month in months)


def fun_fact(hike_ids: list[str], day: date, frontend_dir: Path = FRONTEND_DIR) -> dict | None:
    """A piece of local lore for the email: from the first of hike_ids that has one, otherwise from any hike,
    turning over week to week."""
    stories = read_json(frontend_dir / "data" / "stories.json", {"hikes": {}}).get("hikes", {})
    pool = next((stories[h] for h in hike_ids if stories.get(h)), None) or [s for h in sorted(stories) for s in stories[h]]
    return pool[day.toordinal() // 7 % len(pool)] if pool else None


def _weekday(day: dict) -> str:
    return day["name"].split(",")[0]


def day_pick(day: dict) -> dict | None:
    """A day's pick: the biggest climb among its Favorable hikes."""
    return max((r for r in day["hikes"] if r["level"] == "FAVORABLE"), key=lambda r: r.get("climb_ft") or 0, default=None)


def highlights(data: dict, frontend_dir: Path = FRONTEND_DIR) -> dict | None:
    """What the weekend page and the email lead with: the headline, the weekend's featured hike, a place to
    eat after it, a piece of trail lore and the season's tip. None before the weekend is in the forecast."""
    if not data["days"]:
        return None
    first = date.fromisoformat(data["days"][0]["date"])
    picks = [day_pick(d) for d in data["days"]]
    best_day = next((i for i, p in enumerate(picks) if p), None)
    featured = picks[best_day] if best_day is not None else None
    if featured is None:
        headline = "A stay-low weekend in the mountains"
    elif best_day == 0:
        headline = f"{_weekday(data['days'][0])} looks good for {featured['name']}"
    else:
        headline = f"Hold out for {_weekday(data['days'][best_day])}: {featured['name']} looks good"
    return {"headline": headline, "featured": featured,
            "food": after_hike_pick(featured["id"], featured["back_by"], frontend_dir) if featured else None,
            "fact": fun_fact([featured["id"]] if featured else [], first, frontend_dir), "tip": season_tip(first)}


def email_draft(data: dict, frontend_dir: Path = FRONTEND_DIR) -> dict:
    """This weekend as a plain-text email the owner can paste into the newsletter tool: subject and body,
    written like one New England hiker telling another where to go."""
    url = f"{pages.SITE_URL}/weekend"
    top = highlights(data, frontend_dir)
    if top is None:
        return {"subject": "This weekend in the mountains",
                "body": "The weekend isn't in the forecast yet. Open this page again from Thursday on to get the email."}
    subject, featured = top["headline"], top["featured"]
    good_by_day = [[r for r in d["hikes"] if r["level"] == "FAVORABLE"] for d in data["days"]]

    lines = ["Morning, hikers.", "",
             "Here's how the weekend is shaping up in the mountains. Every hike on the site is rated for an everyday "
             f"hiker with an 8 AM start: {widget.TYPICAL_IN_WORDS}. Pick your peak over coffee.", ""]
    for day, good in zip(data["days"], good_by_day):
        careful = [r for r in day["hikes"] if r["level"] == "CAUTION"]
        icy, skip = _split_icy([r for r in day["hikes"] if r["level"] in ("SERIOUS", "NOT_RECOMMENDED")])
        count = f"{len(good)} {'hike looks' if len(good) == 1 else 'hikes look'} good" if good else "a tough day up high"
        lines.append(f"{day['name'].upper()}: {count.upper()}")
        if good:
            ranked = sorted(good, key=lambda r: -(r.get("climb_ft") or 0))
            pick, rest = ranked[0], ranked[1:EMAIL_PICKS]
            lines.append(f"The pick: {pick['name']}. {_meta(pick)}, back by {pick['back_by']}.")
            if rest:
                lines.append("Also good:")
                lines += [f"- {r['name']}: {_meta(r)}" for r in rest]
        else:
            lines.append("Nothing rates Favorable with an 8 AM start. A short walk to a waterfall or a later start might still work.")
        if careful:
            lines.append("Go prepared:")
            lines += [f"- {r['name']}: {r['reason'] or _meta(r)}" for r in careful[:3]]
            if len(careful) > 3:
                lines.append(f"- and {len(careful) - 3} more on the site")
        if icy:
            more = f" and {len(icy) - 6} more" if len(icy) > 6 else ""
            lines.append(f"Only with microspikes (too icy for shoes alone): {'; '.join(r['name'] for r in icy[:6])}{more}.")
        if skip:
            more = f" and {len(skip) - 6} more" if len(skip) > 6 else ""
            lines.append(f"Better another day: {'; '.join(r['name'] for r in skip[:6])}{more}.")
        lines.append("")

    pick, fact = top["food"], top["fact"]
    if pick:
        near = f", near {featured['area']}" if featured.get("area") else ""
        lines += ["AFTER YOUR HIKE", f"{pick['name']}{near}. {pick['why']}", ""]
    if fact:
        source = fact["sources"][0] if fact.get("sources") else None
        lines += [f"TRAIL LORE: {fact['title']}", fact["text"]] + ([f"(Source: {source['name']}, {source['url']})"] if source else []) + [""]
    lines += ["BEFORE YOU GO", top["tip"],
              f"Forecasts change, so check the morning you go and leave your plan with someone: {url}", "",
              "See you on the trail,", "Oliver", "Live Free or Hike"]
    return {"subject": subject, "body": "\n".join(lines)}
