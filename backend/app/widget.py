"""The conditions widget: a small page that inns, outfitters and guide services put on their own sites
in an iframe, showing today's rating for up to four nearby hikes, each linking to its full page here.

Each hike is rated for the typical outing the site starts everyone with (TYPICAL_TRIP), starting at
8 AM, or at the next quarter hour later in the morning, or tomorrow at 8 AM once it's past 11. Drawn
on the server, so the host page needs no script.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from . import pages, service, weather
from .schemas import TripAssessRequest

MAX_HIKES = 4
FIRST_START = "08:00"
LAST_START = "11:00"   # later than this, the widget rates tomorrow instead of a short day
# The typical outing every list, guide and widget rates, set for an everyday hiker, not a seasoned one:
# hiking at an easygoing pace (a quarter longer than book time, which assumes a fit hiker who doesn't
# stop), in shoes with good tread, with no microspikes or other traction. A hiker with more gear or a
# faster pace changes the plan on the hike's page.
TYPICAL_TRIP = {"activity": "hike", "tread": "good", "traction": "none", "pace_factor": 1.25}
TYPICAL_IN_WORDS = "an easygoing pace, shoes with good tread and no microspikes"
LEVEL_LABELS = {"FAVORABLE": "Favorable", "CAUTION": "Caution", "SERIOUS": "Serious",
                "NOT_RECOMMENDED": "Not recommended", "UNKNOWN": "Unknown"}


def hike_ids(text: str | None) -> list[str]:
    """The plain hike ids asked for, in order, without repeats, at most MAX_HIKES."""
    ids = []
    for part in (text or "").split(","):
        part = part.strip().lower()
        if re.fullmatch(r"[a-z0-9-]+", part) and part not in ids:
            ids.append(part)
    return ids[:MAX_HIKES]


def plan_start(days: list[dict], now: datetime) -> tuple[dict, str] | None:
    """The day and HH:MM start to rate, or None without a forecast day to rate."""
    next_quarter = now + timedelta(minutes=-now.minute % 15)
    soonest = f"{next_quarter.hour:02d}:{next_quarter.minute:02d}"
    today = next((d for d in days if d["date"] == now.date().isoformat()), None)
    if today and next_quarter.date() == now.date() and soonest <= LAST_START:
        return today, max(FIRST_START, soonest)
    later = [d for d in days if d["date"] > now.date().isoformat()]
    return (later[0], FIRST_START) if later else None


def clock(hhmm: str) -> str:
    """09:30 as 9:30 AM."""
    hours, minutes = int(hhmm[:2]), int(hhmm[3:5])
    return f"{hours % 12 or 12}:{minutes:02d} {'PM' if hours >= 12 else 'AM'}"


def rate(hike: dict, live: dict) -> dict | None:
    """The hike's rating for the typical outing, with the day and start it's for."""
    chosen = plan_start(live["days"], datetime.fromisoformat(live["now"]))
    return rate_on(hike, live, *chosen) if chosen else None


def rate_on(hike: dict, live: dict, day: dict, start: str) -> dict:
    """The hike's rating for the typical outing on a forecast day, starting at HH:MM. A hike that rates
    Serious or Not recommended is rated again as if the hiker had microspikes (with_spikes), so the lists
    can say which ones are only icy, not a bad day; None for the rest."""
    now = datetime.fromisoformat(live["now"])
    sunset = datetime.fromisoformat(day["sunset"])
    begin = sunset.replace(hour=int(start[:2]), minute=int(start[3:]), second=0, microsecond=0)

    def assess(traction: str) -> dict:
        request = TripAssessRequest(
            now=now, route=hike["route"], forecast=live["forecast"], history=live["history"],
            alerts=weather.alerts_between(live.get("alerts", []), begin, sunset),
            trip={"start": begin, "sunset": sunset, **TYPICAL_TRIP, "traction": traction})
        return service.assess_trip(request.model_dump())

    result = assess(TYPICAL_TRIP["traction"])
    return {"level": result["level"],
            "with_spikes": assess("microspikes")["level"] if result["level"] in ("SERIOUS", "NOT_RECOMMENDED") else None,
            "when": f"{day['label']}, starting {clock(start)}",
            "back_by": clock(result["est_finish"][11:16]),
            "reason": plain_reason(result["top_reasons"][0]) if result["top_reasons"] else None}


def icy_only(row: dict) -> bool:
    """Whether a hike that's better another day for the typical outing rates Caution or better with microspikes."""
    return row.get("with_spikes") in ("FAVORABLE", "CAUTION")


_WHERE = {"the trail": "the trail", "open rock": "the open rock up high"}


def plain_reason(reason: dict) -> str:
    """The rating's main reason in everyday words, with what to do about it, for the widget, the guide
    pages and the newsletter. The hike page shows the full detail."""
    code, message = reason["code"], reason["message"]
    if code == "FOOTING" and (m := re.match(r"(Wet surfaces|Snow|Ice) likely on (the trail|open rock)", message)):
        ground, where = m.groups()
        if ground == "Wet surfaces":
            return ("Wet rock up high: wear boots with good tread and take the slabs slow." if where == "open rock"
                    else "Wet, slick trail: wear boots with good tread.")
        if ground == "Ice" and where == "open rock":
            return "Ice likely on the open rock up high: better another day unless you have crampons and know how to use them."
        return f"{ground} {'likely ' if ground == 'Ice' else ''}on {_WHERE[where]}: better another day unless you have microspikes."
    if code == "DAYLIGHT":
        if m := re.search(r"after sunset \(([^)]+)\)", message):
            return f"You'd finish after dark (sunset {m.group(1)}): start earlier or pick a shorter hike."
        if m := re.search(r"less than (\d+) minutes before sunset \(([^)]+)\)", message):
            within = "an hour" if m.group(1) == "60" else f"{m.group(1)} minutes"
            return f"You'd finish within {within} of sunset ({m.group(2)}): start earlier, and pack a headlamp."
    if code == "COLD" and (m := re.match(r"Feels-like temperature near (-?\d+)°F", message)):
        return f"Feels like {m.group(1)}°F up high: warm layers, a hat and mittens."
    if code == "WIND" and (m := re.match(r"Wind \d+ mph, gusts (\d+) mph above treeline around (.+)\.$", message)):
        return f"Gusts to {m.group(1)} mph above treeline around {m.group(2)}: dress for the wind, or turn back at treeline."
    if code == "CLOSED":
        return "The trail is closed for now."
    if code == "AVALANCHE":
        return "Crosses avalanche terrain: read the Mount Washington Avalanche Center forecast first."
    if code == "ALERT" and (m := re.match(r"National Weather Service (.+) in effect\.$", message)):
        return f"{m.group(1)} from the National Weather Service: read it before you go."
    return message


def rated_hikes(hikes_dir: Path, ids: list[str], now: datetime | None = None) -> list[dict]:
    """Each built hike asked for, with its rating, or with rating None when live weather is down."""
    rows = []
    for hike_id in ids:
        path = hikes_dir / f"{hike_id}.json"
        if not path.is_file():
            continue
        hike = json.loads(path.read_text(encoding="utf-8"))
        try:
            rating = rate(hike, weather.hike_weather(hike, now))
        except (RuntimeError, ValueError, KeyError):
            rating = None
        rows.append({"id": hike_id, "name": hike["name"], "rating": rating})
    return rows


STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.45 "Public Sans", system-ui, -apple-system, "Segoe UI", sans-serif; color: #16211b; background: #fdfcf8; }
.box { max-width: 520px; border: 1px solid #e4dfd2; border-radius: 4px; overflow: hidden; background: #fdfcf8; }
.head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 8px 12px; background: #1c3a2e; color: #e8dcb8; border-bottom: 2px solid #a07c43; }
.head strong { font: 600 11px/1.2 "Public Sans", system-ui, sans-serif; letter-spacing: .14em; text-transform: uppercase; }
.head span { font-size: 12px; color: #e8dcb8; opacity: .8; }
.hike { display: block; padding: 10px 12px; border-top: 1px solid #e4dfd2; color: inherit; text-decoration: none; }
.hike:first-of-type { border-top: 0; }
.hike:hover { background: #f5f2ea; }
.row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.name { font: 600 15px/1.25 Georgia, "Times New Roman", serif; }
.badge { flex: none; font-size: 11px; font-weight: 600; letter-spacing: .04em; padding: 2px 8px; border-radius: 3px; }
.FAVORABLE { background: #e3f2e8; color: #174028; }
.CAUTION { background: #fbefd6; color: #6b4508; }
.SERIOUS { background: #fbe3dd; color: #8a2b1b; }
.NOT_RECOMMENDED { background: #8c2318; color: #fff; }
.UNKNOWN { background: #e9ecef; color: #333d36; }
.meta, .reason { margin-top: 2px; font-size: 12.5px; color: #3d4740; }
.foot { padding: 7px 12px; font-size: 11.5px; color: #3d4740; border-top: 1px solid #e4dfd2; }
.foot a { color: #173f59; }
"""


def page(rows: list[dict]) -> str:
    """The widget's HTML, or a short note when none of the hikes asked for is built."""
    def row(r: dict) -> str:
        url = html.escape(f"{pages.SITE_URL}/?hike={r['id']}")
        rating = r["rating"]
        if rating is None:
            body = '<div class="meta">Live conditions are unavailable right now. Tap for the forecast.</div>'
            badge = '<span class="badge UNKNOWN">Unknown</span>'
        else:
            badge = f'<span class="badge {rating["level"]}">{LEVEL_LABELS[rating["level"]]}</span>'
            body = (f'<div class="meta">{html.escape(rating["when"])} · back by {rating["back_by"]}</div>'
                    + (f'<div class="reason">{html.escape(rating["reason"])}</div>' if rating["reason"] else ""))
        return (f'<a class="hike" href="{url}" target="_blank" rel="noopener">'
                f'<div class="row"><span class="name">{html.escape(r["name"])}</span>{badge}</div>{body}</a>')

    hikes = "".join(row(r) for r in rows) or \
        '<div class="hike">No hikes to show. Check the hike names in the widget code.</div>'
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta name="robots" content="noindex"><title>Hiking conditions | {pages.SITE_NAME}</title>'
            f'<style>{STYLE}</style></head><body><div class="box">'
            f'<div class="head"><strong>Hiking conditions</strong><span>for a typical day hike</span></div>'
            f'{hikes}'
            f'<div class="foot">Rated for {TYPICAL_IN_WORDS}. Ratings by <a href="{html.escape(pages.SITE_URL)}/" target="_blank" rel="noopener">'
            f'{pages.SITE_NAME}</a>. Conditions change; check before you go.</div>'
            f'</div></body></html>')
