"""Places to eat and drink near a trailhead, from OpenStreetMap: breweries, pubs and bars,
restaurants, cafés, ice cream, bakeries, fast food, and convenience stores for snacks and water.
Downloaded when a hike is built and saved with it, since they change slowly.

OpenStreetMap has no ratings, so places are described by what it does know: whether a place
is local or part of a chain (chains carry a brand tag), whether it's a local landmark (notable
enough for a Wikipedia entry), and its opening hours, when volunteers have mapped them.
"""
from __future__ import annotations

import re

from .route import METERS_PER_MILE, Point, haversine_m

NEARBY_M = 15_000       # places this close are offered after any hike (starting value)
LANDMARK_M = 40_000     # local landmarks this close are offered as worth the drive (starting value)
NEARBY_LIMIT, LANDMARK_LIMIT = 30, 5
# Drive time from straight-line distance: mountain roads wind about 30% longer than a straight
# line, at about 35 mph (starting values).
ROAD_FACTOR, DRIVE_MPH = 1.3, 35
KINDS = {  # OpenStreetMap tag: (what to call it, which choice it belongs to); the first match wins
    ("craft", "brewery"): ("Brewery", "beer"),
    ("amenity", "pub"): ("Pub", "beer"),
    ("amenity", "bar"): ("Bar", "beer"),
    ("amenity", "biergarten"): ("Beer garden", "beer"),
    ("amenity", "ice_cream"): ("Ice cream", "sweet"),
    ("shop", "bakery"): ("Bakery", "sweet"),
    ("amenity", "cafe"): ("Café", "coffee"),
    ("amenity", "restaurant"): ("Restaurant", "meal"),
    ("amenity", "fast_food"): ("Fast food", "quick"),
    ("shop", "convenience"): ("Convenience store", "quick"),
}
BREWPUB = ("Brewpub", "beer")   # a restaurant or pub that brews its own beer (microbrewery=yes)
DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
HOLIDAYS = {"PH", "SH"}   # public and school holidays: not modeled, so rules for them are left out
TIME_RANGE = r"\d\d:\d\d-\d\d:\d\d"


def food_query(point: Point) -> str:
    """Overpass query for named places to eat and drink near point, and local landmarks a little further."""
    lat, lon = point
    near = f"(around:{NEARBY_M},{lat:.5f},{lon:.5f})"
    far = f"(around:{LANDMARK_M},{lat:.5f},{lon:.5f})"
    values: dict[str, list[str]] = {}
    for key, value in KINDS:
        values.setdefault(key, []).append(value)
    filters = [f'["{key}"~"^({"|".join(vs)})$"]["name"]' for key, vs in values.items()]
    parts = [f"nwr{f}{near};" for f in filters] + [f'nwr{f}["wikidata"]{far};' for f in filters]
    return "[out:json][timeout:90];(" + "".join(parts) + ");out center tags;"


def _days(spec: str) -> list[str] | None:
    """Weekdays from a day list such as 'Mo-Fr', 'Sa,Su' or 'Fr-Mo'; None if not understood."""
    days = []
    for token in (t.strip() for t in spec.split(",")):
        if token in HOLIDAYS:
            continue
        ends = token.split("-")
        if not all(e in DAYS for e in ends) or len(ends) > 2:
            return None
        first, last = DAYS.index(ends[0]), DAYS.index(ends[-1])
        days += [DAYS[(first + k) % 7] for k in range((last - first) % 7 + 1)]
    return days


def weekly_hours(text: str | None) -> dict[str, list[list[str]]] | None:
    """Open times by weekday from an OpenStreetMap opening_hours value, or None when unknown.

    Understands the common forms: '24/7'; 'Mo-Fr 07:00-15:00; Sa,Su 08:00-14:00'; several
    times in a day; 'off'; a rule without days (every day); hours past midnight. Later rules
    replace earlier ones for their days, as in OpenStreetMap. Anything else (months, sunset,
    comments) gives None.
    """
    if not text:
        return None
    if text.strip() == "24/7":
        return {d: [["00:00", "24:00"]] for d in DAYS}
    week: dict[str, list[list[str]]] = {d: [] for d in DAYS}
    for rule in (r.strip() for r in text.split(";") if r.strip()):
        match = re.fullmatch(rf"(?:([A-Za-z, -]+?)\s+)?(off|closed|{TIME_RANGE}(?:\s*,\s*{TIME_RANGE})*)", rule)
        if not match:
            return None
        days = _days(match.group(1)) if match.group(1) else DAYS
        if days is None:
            return None
        ranges = [] if match.group(2) in ("off", "closed") else [
            r.split("-") for r in re.split(r"\s*,\s*", match.group(2))]
        if any(not ("00:00" <= t <= "24:00" and int(t[3:]) < 60) for r in ranges for t in r):
            return None
        for day in days:
            week[day] = ranges
    hours: dict[str, list[list[str]]] = {d: [] for d in DAYS}
    for i, day in enumerate(DAYS):
        for start, end in week[day]:
            if end <= start and end != "00:00":   # past midnight: the rest goes on the next day
                hours[day].append([start, "24:00"])
                hours[DAYS[(i + 1) % 7]].append(["00:00", end])
            else:
                hours[day].append([start, "24:00" if end == "00:00" else end])
    return hours


def nearby_food(elements: list[dict], trailhead: Point) -> list[dict]:
    """Places nearby, nearest first, then local landmarks further out (marked far), nearest first."""
    places = []
    for el in elements:
        tags = el.get("tags", {})
        kind = (BREWPUB if tags.get("microbrewery") == "yes"
                else next((v for (key, value), v in KINDS.items() if tags.get(key) == value), None))
        spot = ((el["lat"], el["lon"]) if "lat" in el
                else (el["center"]["lat"], el["center"]["lon"]) if "center" in el else None)
        if kind is None or spot is None or not tags.get("name"):
            continue
        meters = haversine_m(trailhead, spot)
        local = "brand" not in tags and "brand:wikidata" not in tags
        places.append({
            "name": tags["name"],
            "kind": kind[0],
            "choice": kind[1],
            "local": local,
            "landmark": local and ("wikidata" in tags or "wikipedia" in tags),
            "distance_mi": round(meters / METERS_PER_MILE, 1),
            "drive_min": max(1, round(meters / METERS_PER_MILE * ROAD_FACTOR / DRIVE_MPH * 60)),
            "location": [round(spot[0], 5), round(spot[1], 5)],
            "hours_text": tags.get("opening_hours"),
            "hours": weekly_hours(tags.get("opening_hours")),
            "cuisine": tags.get("cuisine"),
            "website": tags.get("website") or tags.get("contact:website"),
        })
    places.sort(key=lambda p: p["distance_mi"])
    near = [{**p, "far": False} for p in places if p["distance_mi"] * METERS_PER_MILE <= NEARBY_M][:NEARBY_LIMIT]
    names = {p["name"] for p in near}
    far = [{**p, "far": True} for p in places if p["landmark"] and p["name"] not in names][:LANDMARK_LIMIT]
    return near + far
