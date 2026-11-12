"""Rail trails near each hike, for frontend/data/rail-trails.json: the site's Plan B when the mountain rates badly.

Rail trails are old railroad beds turned into paths: flat, low and sheltered, so they're still a good
day out when it's icy, windy or stormy up high. They come from OpenStreetMap: paths and tracks named
as rail trails or recreational trails, or mapped on an abandoned railway. Pieces with the same name
are one trail. For each, it keeps how much of it is mapped within reach, the point on it closest to
the trailhead (where the directions go), its usual surface, and whether bikes, ATVs or snowmobiles
are allowed where the map says so. Trails named as rail trails come first; hiking trails that only follow
an old logging railroad grade for part of their way are offered after them, and described as such.

Run from the backend folder (needs internet):
  python -m importer.railtrails                 every hike in hikes.json
  python -m importer.railtrails welch-dickey    one hike
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path

from .route import METERS_PER_MILE, Point, haversine_m
from .sources import fetch_overpass
from .swims import drive_min

HERE = Path(__file__).resolve().parent
HIKES_FILE = HERE / "hikes.json"
TRAILS_FILE = HERE.parents[1] / "frontend" / "data" / "rail-trails.json"

SEARCH_M = 40_000      # rail trails this close to the trailhead are offered (starting value)
MIN_MILES = 2          # shorter pieces aren't worth the drive
TRAILS_PER_HIKE = 2
RAIL_NAME = r"rail[- ]?trail|recreational trail|rail[- ]?road (grade|trail|bed)|railroad (grade|trail|bed)"
PATHS = "path|cycleway|track|footway|bridleway"
SURFACES = {  # OpenStreetMap surface: how the card says it
    "gravel": "gravel", "fine_gravel": "gravel", "compacted": "gravel", "pebblestone": "gravel",
    "dirt": "dirt", "ground": "dirt", "earth": "dirt", "grass": "grass",
    "asphalt": "paved", "paved": "paved", "concrete": "paved", "sand": "sand",
}
YES = ("yes", "designated", "permissive")


def rail_query(point: Point, radius_m: int = SEARCH_M) -> str:
    """Overpass query for rail trails near point, with their shapes and tags."""
    lat, lon = point
    around = f"(around:{radius_m},{lat:.5f},{lon:.5f})"
    return ("[out:json][timeout:120];("
            f'way["highway"~"^({PATHS})$"]["name"~"{RAIL_NAME}",i]{around};'
            f'way["highway"~"^({PATHS})$"]["name"]["railway"="abandoned"]{around};'
            f'way["highway"~"^({PATHS})$"]["name"]["abandoned:railway"]{around};'
            ");out geom tags;")


def _length_m(geometry: list[Point]) -> float:
    return sum(haversine_m(a, b) for a, b in pairwise(geometry))


def trails_near(elements: list[dict], trailhead: Point, limit: int = TRAILS_PER_HIKE) -> list[dict]:
    """The nearest rail trails to the trailhead, as rail-trails.json entries."""
    groups: dict[str, list[dict]] = {}
    for way in elements:
        name = way.get("tags", {}).get("name", "").strip()
        if way.get("type") == "way" and name and len(way.get("geometry", [])) > 1:
            groups.setdefault(re.sub(r"\s+", " ", name).lower(), []).append(way)
    trails = []
    for ways in groups.values():
        shapes = [[(g["lat"], g["lon"]) for g in w["geometry"]] for w in ways]
        lengths = [_length_m(s) for s in shapes]
        miles = sum(lengths) / METERS_PER_MILE
        if miles < MIN_MILES:
            continue
        meters, access, nearest = min(((haversine_m(trailhead, p), p, w) for s, w in zip(shapes, ways) for p in s),
                                      key=lambda found: found[0])
        surface = Counter()
        for w, length in zip(ways, lengths):
            if w["tags"].get("surface") in SURFACES:
                surface[SURFACES[w["tags"]["surface"]]] += length
        tags = [w["tags"] for w in ways]
        shared = [label for label, keys in (("ATVs", ("atv", "ohv", "motor_vehicle")), ("snowmobiles", ("snowmobile",)))
                  if any(t.get(k) in YES for t in tags for k in keys)]
        bikes = (False if all(t.get("bicycle") == "no" for t in tags)
                 else True if any(t.get("bicycle") in YES or t.get("highway") == "cycleway" for t in tags) else None)
        name = ways[0]["tags"]["name"].strip()
        trails.append({
            "name": name,
            # A true rail trail (named as one) is a wide, flat path for anyone. Other paths on an old
            # railway are hiking trails that follow a logging railroad grade for part of their way.
            "rail_trail": bool(re.search(RAIL_NAME, name, re.I)),
            "drive_min": drive_min(meters),
            "length_mi": round(miles, 1),
            "surface": surface.most_common(1)[0][0] if surface else None,
            "bicycles": bikes,
            "shared_with": shared,
            "access": [round(access[0], 6), round(access[1], 6)],
            "source": f"https://www.openstreetmap.org/way/{nearest['id']}",
            "_m": meters,
        })
    # Rail trails first, then old railroad grades, nearest first within each.
    trails.sort(key=lambda t: (not t["rail_trail"], t.pop("_m")))
    return trails[:limit]


def main(argv: list[str]) -> None:
    hikes = json.loads(HIKES_FILE.read_text(encoding="utf-8"))["hikes"]
    chosen = [h for h in hikes if not argv or h["id"] in argv]
    if argv and len(chosen) != len(argv):
        sys.exit(f"No hike named {', '.join(set(argv) - {h['id'] for h in hikes})} in hikes.json.")
    saved = json.loads(TRAILS_FILE.read_text(encoding="utf-8")) if TRAILS_FILE.exists() else {"hikes": {}}
    failed = []
    for hike in chosen:
        trailhead = tuple(hike["waypoints"][0]["near"])
        # A busy map server skips this hike, keeping what it had, rather than stopping the run.
        try:
            found = trails_near(fetch_overpass(rail_query(trailhead))["elements"], trailhead)
        except (RuntimeError, OSError, ValueError) as error:
            failed.append(hike["id"])
            print(f"{hike['id']}: skipped, {str(error).split(' (')[0]}")
            continue
        saved["hikes"][hike["id"]] = found
        print(f"{hike['id']}: " + (", ".join(f"{t['name']} ({t['length_mi']} mi, {t['drive_min']} min)" for t in found)
                                   or "none found"))
        TRAILS_FILE.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if failed:
        print(f"\nTry these again in a few minutes: python -m importer.railtrails {' '.join(failed)}")


if __name__ == "__main__":
    main(sys.argv[1:])
