"""Swim spots near each hike, found from the map and paired with a river gauge, for frontend/data/swim-spots.json.

Spots come from OpenStreetMap: places volunteers have mapped as swimming areas, bathing places or named
beaches near the trailhead, without private or no-access tags. Each is checked against the rivers and
streams mapped around it, so a spot beside moving water is rated as a river (where current matters)
and any other as a lake or pond.

A river spot is paired with a USGS stream gauge on the same named river, when there is one close
enough, so the site can show its live flow and water temperature. The gauge's usual flow for each
month (the median of its daily flows over the past ten years) is saved with it, so a live reading can
be compared with normal. A river with no gauge on it gets none, rather than a nearby river's.

Spots found this way are marked as not checked by us. Spots already in the file that aren't marked
that way were added by hand, and are kept as they are; found spots close to one are left out. Spots
researched by hand for a hike are kept in swim-picks.json and added the first time it runs, even when
the map server is busy.

Run from the backend folder (needs internet):
  python -m importer.swims                 every hike in hikes.json
  python -m importer.swims welch-dickey    one hike
USGS answers a few requests an hour without a key. With more hikes, get a free key at
https://api.waterdata.usgs.gov/signup and set USGS_API_KEY before running.
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from .food import DRIVE_MPH, ROAD_FACTOR
from .route import METERS_PER_MILE, Point, haversine_m
from .sources import USER_AGENT, fetch_overpass

SWIM_TIMEOUT_S = 60

HERE = Path(__file__).resolve().parent
HIKES_FILE = HERE / "hikes.json"
SPOTS_FILE = HERE.parents[1] / "frontend" / "data" / "swim-spots.json"
PICKS_FILE = HERE / "swim-picks.json"   # spots researched by hand, by hike
USGS_API = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/"

SEARCH_M = 25_000         # spots this close to the trailhead are offered (starting value)
SPOTS_PER_HIKE = 4
RIVER_NEAR_M = 120        # a spot this close to a mapped river or stream is on moving water
SAME_SPOT_M = 400         # a found spot this close to one already listed is the same place
LAKE_NEAR_M = 2_000       # a spot this close to the middle of a named lake is on it
# Names that only say what a place is ("Beach Area #1", "Swimming Area"), not which one it is.
GENERIC_NAME = re.compile(r"^(public |town )?(beach|swimming|swim|bathing)( area| beach| place| spot| hole)?( ?#? ?\d+)?$", re.I)
GAUGE_MAX_M = 40_000      # a gauge further along the river than this says little about the spot
MEDIAN_YEARS = 10
MIN_DAYS_PER_MONTH = 60   # fewer daily flows than this for a month and its median isn't saved
CELSIUS_PARAMETER, FLOW_PARAMETER, DAILY_MEAN = "00010", "00060", "00003"


# ---------- finding spots

def swim_query(point: Point, radius_m: int = SEARCH_M) -> str:
    """Overpass query for mapped swim spots near point, and the named rivers and streams around them."""
    lat, lon = point
    around = f"(around:{radius_m},{lat:.5f},{lon:.5f})"
    return ("[out:json][timeout:120];("
            f'nwr["leisure"~"^(swimming_area|bathing_place)$"]{around};'
            f'nwr["natural"="beach"]["name"]{around};'
            f'nwr["natural"="water"]["water"~"^(lake|pond|reservoir)$"]["name"]{around};'
            ");out center tags;("
            f'way["waterway"~"^(river|stream)$"]["name"]{around};'
            ");out geom;")


def _center(element: dict) -> Point | None:
    if "lat" in element:
        return (element["lat"], element["lon"])
    if "center" in element:
        return (element["center"]["lat"], element["center"]["lon"])
    return None


def _to_segment_m(p: Point, a: Point, b: Point) -> float:
    """Distance from p to the segment a-b, on a flat local map (fine at these distances)."""
    scale = max(0.1, math.cos(math.radians(p[0])))
    ax, ay = (a[1] - p[1]) * scale, a[0] - p[0]
    bx, by = (b[1] - p[1]) * scale, b[0] - p[0]
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
    x, y = ax + t * dx, ay + t * dy
    return (x * x + y * y) ** 0.5 * 111_195


def nearest_river(point: Point, rivers: list[dict]) -> tuple[str, float] | None:
    """The name of the closest mapped river or stream and how far it is, in meters."""
    best = None
    for way in rivers:
        geometry = [(g["lat"], g["lon"]) for g in way.get("geometry", [])]
        for a, b in pairwise(geometry):
            meters = _to_segment_m(point, a, b)
            if best is None or meters < best[1]:
                best = (way["tags"]["name"], meters)
    return best


def drive_min(meters: float) -> int:
    """Rough drive time from straight-line distance, rounded to 5 minutes (as for places to eat)."""
    minutes = meters / METERS_PER_MILE * ROAD_FACTOR / DRIVE_MPH * 60
    return max(5, 5 * round(minutes / 5))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def nearest_lake(point: Point, lakes: list[dict]) -> str | None:
    """The name of the closest named lake or pond whose middle is within LAKE_NEAR_M."""
    near = [(haversine_m(point, _center(e)), e["tags"]["name"]) for e in lakes if _center(e)]
    near = [pair for pair in near if pair[0] <= LAKE_NEAR_M]
    return min(near)[1] if near else None


def found_spots(elements: list[dict], trailhead: Point, limit: int = SPOTS_PER_HIKE) -> list[dict]:
    """The closest mapped swim spots to the trailhead, as swim-spots.json entries without gauges.

    A spot with no name, or a name that only says what it is ("Beach Area #1"), is named for its river
    ("Beach on the Saco River"); one that can't be is left out. Spots that share a name, or sit within
    SAME_SPOT_M of a closer one, are the same place listed twice, so only the closest is kept.
    """
    rivers = [e for e in elements if e.get("tags", {}).get("waterway") in ("river", "stream")]
    lakes = [e for e in elements if e.get("tags", {}).get("natural") == "water"]
    candidates = []
    for element in elements:
        tags = element.get("tags", {})
        if (tags.get("waterway") or tags.get("natural") == "water" or tags.get("access") in ("private", "no")
                or tags.get("indoor") == "yes"):
            continue
        where = _center(element)
        if where is None:
            continue
        river = nearest_river(where, rivers)
        river = river[0] if river is not None and river[1] <= RIVER_NEAR_M else None
        lake = None if river else nearest_lake(where, lakes)
        name = tags.get("name", "").strip()
        if not name or GENERIC_NAME.match(name):
            if not river:
                continue
            name = f"{'Beach' if 'beach' in name.lower() or tags.get('natural') == 'beach' else 'Swimming hole'} on the {river}"
        candidates.append((haversine_m(trailhead, where), name, where, river, lake, element))

    spots, kept = [], []
    for meters, name, where, river, lake, element in sorted(candidates, key=lambda c: c[0]):
        if name.lower() in {s["spot"]["name"].lower() for s in spots} or any(haversine_m(where, k) <= SAME_SPOT_M for k in kept):
            continue
        kept.append(where)
        about = f"on the {river}" if river else f"on {lake}" if lake else "on a lake or pond"
        spots.append({
            "spot": {"id": slug(name), "name": name, "kind": "river" if river else "lake", "swimming_allowed": True,
                     "median_flow_cfs": None, "depth_verified": False},
            "conditions": {"advisories": []},
            "drive_min": drive_min(meters),
            "details": f"Mapped in OpenStreetMap as a place to swim, {about}. "
                       f"{'Has a fee. ' if element.get('tags', {}).get('fee') == 'yes' else ''}"
                       "Not checked by us: look at the current, the depth and any posted rules before you go in.",
            "location": [round(where[0], 6), round(where[1], 6)],
            "source": f"https://www.openstreetmap.org/{element['type']}/{element['id']}",
            "checked": False,
            "river": river,
            "lake": lake,
        })
    return spots[:limit]


# ---------- gauges

def same_river(river: str, gauge_name: str) -> bool:
    """Whether a gauge's name ("MAD RIVER NEAR CAMPTON, NH") is on this river ("Mad River")."""
    return re.match(rf"^{re.escape(river.upper())}\b", gauge_name.upper().replace("  ", " ")) is not None


def pick_gauge(spot: dict, gauges: list[dict]) -> dict | None:
    """The closest gauge on the spot's own river, within GAUGE_MAX_M."""
    if not spot.get("river"):
        return None
    where = tuple(spot["location"])
    same = [(haversine_m(where, tuple(g["location"])), g) for g in gauges if same_river(spot["river"], g["name"])]
    same = [(m, g) for m, g in same if m <= GAUGE_MAX_M]
    return min(same, key=lambda pair: pair[0])[1] if same else None


def monthly_medians(daily: list[tuple[str, float]]) -> dict[str, float]:
    """Median daily flow for each calendar month ("1" to "12"), when there are enough days of it."""
    by_month: dict[str, list[float]] = {}
    for day, value in daily:
        by_month.setdefault(str(int(day[5:7])), []).append(value)
    medians = {}
    for month in sorted(by_month, key=int):
        if len(by_month[month]) >= MIN_DAYS_PER_MONTH and statistics.median(by_month[month]) > 0:
            medians[month] = round(statistics.median(by_month[month]), 1)
    return medians


def usgs_get(collection: str, params: dict, wait_s: float = 2) -> list[dict]:
    """Every feature a USGS Water Data query returns, following its next links."""
    key = os.environ.get("USGS_API_KEY")
    url = USGS_API + collection + "/items?" + urllib.parse.urlencode({**params, "f": "json"})
    features = []
    while url:
        headers = {"User-Agent": USER_AGENT, **({"X-Api-Key": key} if key else {})}
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
            page = json.load(response)
        features += page.get("features", [])
        url = next((link["href"] for link in page.get("links", []) if link.get("rel") == "next"), None)
        if url:
            time.sleep(wait_s)
    return features


def gauges_near(point: Point, radius_m: int = SEARCH_M + GAUGE_MAX_M) -> list[dict]:
    """Stream gauges reporting flow now around point: [{id, name, location}]."""
    lat, lon = point
    dlat = radius_m / 111_195
    dlon = dlat / max(0.1, math.cos(math.radians(lat)))
    bbox = f"{lon - dlon:.4f},{lat - dlat:.4f},{lon + dlon:.4f},{lat + dlat:.4f}"
    flowing = {f["properties"]["monitoring_location_id"] for f in
               usgs_get("latest-continuous", {"bbox": bbox, "parameter_code": FLOW_PARAMETER, "limit": 500})}
    gauges = []
    for f in usgs_get("monitoring-locations", {"bbox": bbox, "site_type_code": "ST", "limit": 500}):
        if f["id"] in flowing:
            lon_, lat_ = f["geometry"]["coordinates"][:2]
            gauges.append({"id": f["id"], "name": f["properties"]["monitoring_location_name"],
                           "location": [round(lat_, 6), round(lon_, 6)]})
    return gauges


def daily_flows(gauge_id: str, years: int = MEDIAN_YEARS, today: date | None = None) -> list[tuple[str, float]]:
    """A gauge's daily mean flows over the past few years, in cubic feet per second."""
    end = today or date.today()
    start = end - timedelta(days=365 * years)
    features = usgs_get("daily", {"monitoring_location_id": gauge_id, "parameter_code": FLOW_PARAMETER,
                                  "statistic_id": DAILY_MEAN, "datetime": f"{start}/{end}", "limit": 10000})
    flows = []
    for f in features:
        value = f["properties"].get("value")
        try:
            flows.append((f["properties"]["time"][:10], float(value)))
        except (TypeError, ValueError):
            continue
    return flows


# ---------- the file

def merge(existing: list[dict], found: list[dict]) -> list[dict]:
    """Spots added by hand stay, first; found ones replace those found before, minus any near a hand-added spot."""
    by_hand = [s for s in existing if s.get("checked", True)]
    for s in by_hand:
        s["checked"] = True
    fresh = [s for s in found
             if all(haversine_m(tuple(s["location"]), tuple(h["location"])) > SAME_SPOT_M for h in by_hand if h.get("location"))]
    return by_hand + fresh


def with_picks(hike: dict, existing: list[dict], picks: list[dict]) -> list[dict]:
    """The hike's hand-picked spots that aren't listed yet, first, with their drive time; then what it had."""
    listed = {s["spot"]["id"] for s in existing if "id" in s["spot"]}
    trailhead = tuple(hike["waypoints"][0]["near"])
    added = [{**p, "drive_min": drive_min(haversine_m(trailhead, tuple(p["location"]))), "checked": True}
             for p in picks if p["spot"]["id"] not in listed]
    return added + existing


def build(hike: dict, existing: list[dict]) -> list[dict]:
    trailhead = tuple(hike["waypoints"][0]["near"])
    # Swim spots are optional, so a busy map server gets one short try per server instead of holding
    # up a push; ship.ps1 still puts the hikes live, and the next run tries again.
    elements = fetch_overpass(swim_query(trailhead), attempts_per_server=1, timeout_s=SWIM_TIMEOUT_S)["elements"]
    spots = merge(existing, found_spots(elements, trailhead))
    # Every river spot without a gauge gets one, if its river has one: hand-added spots too, once
    # they name their river.
    needing = [s for s in spots if s.get("river") and not s.get("gauge")]
    if needing:
        gauges, medians = gauges_near(trailhead), {}
        for spot in needing:
            gauge = pick_gauge(spot, gauges)
            if gauge:
                if gauge["id"] not in medians:   # spots on the same river share one download
                    medians[gauge["id"]] = monthly_medians(daily_flows(gauge["id"]))
                spot["gauge"] = {**gauge, "median_flow_cfs": medians[gauge["id"]]}
    return spots


def main(argv: list[str]) -> None:
    hikes = json.loads(HIKES_FILE.read_text(encoding="utf-8"))["hikes"]
    chosen = [h for h in hikes if not argv or h["id"] in argv]
    if argv and len(chosen) != len(argv):
        sys.exit(f"No hike named {', '.join(set(argv) - {h['id'] for h in hikes})} in hikes.json.")
    spots = json.loads(SPOTS_FILE.read_text(encoding="utf-8")) if SPOTS_FILE.exists() else {}
    picks = json.loads(PICKS_FILE.read_text(encoding="utf-8"))["hikes"]
    failed = []
    for hike in chosen:
        spots[hike["id"]] = with_picks(hike, spots.get(hike["id"], []), picks.get(hike["id"], []))
        # A busy map or gauge server skips this hike, keeping what it had, rather than stopping the run.
        try:
            spots[hike["id"]] = build(hike, spots.get(hike["id"], []))
        except (RuntimeError, OSError, ValueError) as error:
            failed.append(hike["id"])
            print(f"{hike['id']}: skipped, {str(error).split(' (')[0]}")
            SPOTS_FILE.write_text(json.dumps(spots, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            continue
        names = [f"{s['spot']['name']} ({s['drive_min']} min{', gauge ' + s['gauge']['id'] if s.get('gauge') else ''})"
                 for s in spots[hike["id"]]]
        print(f"{hike['id']}: {', '.join(names) or 'none found'}")
        SPOTS_FILE.write_text(json.dumps(spots, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if failed:
        print(f"\nTry these again in a few minutes: python -m importer.swims {' '.join(failed)}")


if __name__ == "__main__":
    main(sys.argv[1:])
