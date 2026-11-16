"""Estimated route sections, for hikes whose sections nobody has written down yet.

Each point along the route is classed from:
- the trees around it: woods mean shade and shelter from the wind, open ground means sun
  and exposure. The 1 m tree height map decides where it has data, since the 10 m land
  cover map can't see ledges among New England's trees below treeline; otherwise the land
  cover map does. Where OpenStreetMap volunteers have mapped bare rock under or beside
  the trail, that wins;
- on open, rocky ground, how steep the route is there: steep pitches are taken as ledges
  that need hands, gentler ones as open slab;
- OpenStreetMap's difficulty tag (sac_scale), where a trail is mapped as needing hands;
- the hike's open_rock entries in hikes.json, which win over all of the above: steep slabs,
  slides and scrambles known from the guidebooks that the maps draw as ordinary trail, such as
  Tripyramid's North Slide in the woods.
Runs of points classed alike become sections, split at the hike's stops (summits, ponds) so
each climb and descent is its own section, and named from the trail and the stops.
"""
from __future__ import annotations

import bisect
import math
from collections import Counter
from itertools import pairwise

from .route import SAME_MILE, Point

# Land cover classes (ESA WorldCover).
TREES, BARE_ROCK, WATER = 10, 60, 80
# Open ground that is rock or thin cover over rock in the mountains: shrubland, grassland,
# bare or sparse vegetation, snow and ice, moss and lichen. The other open classes
# (cropland, built-up, wetland, mangroves) are taken as ordinary walking ground.
ROCKY_OPEN = {20, 30, 60, 70, 100}
SHADE_TREES, OPEN_TREES = 2 / 3, 1 / 3   # share of tree pixels for shade, and at or below which it's open
GRADE_SPAN = 2           # grade is measured this many profile points either side (0.1 mi at the usual spacing)
# Grade on open, rocky ground at which ledges are taken to need hands. Set from Welch-Dickey on
# 90 m terrain data, where the confirmed summit cone averages 22% or more and the open slabs less.
SCRAMBLE_GRADE = 0.22
MAPPED_ROCK = ("bare_rock", "scree", "shingle")   # OpenStreetMap natural= values for open rock
NEAR_ROCK_M = 15         # a trail drawn this close to mapped rock is taken to be on it
METERS_PER_DEGREE = 111_320
HANDS_SAC_SCALES = {"alpine_hiking", "demanding_alpine_hiking", "difficult_alpine_hiking"}
MIN_SECTION_MI = 0.1
CLIMB_FT = 150           # a section rising or falling this much is named a climb or a descent
FEET_PER_MILE = 5280


def grades(profile: list[list[float]]) -> list[float]:
    """Steepness at each profile point, as rise over run."""
    last = len(profile) - 1
    out = []
    for i in range(len(profile)):
        a, b = max(0, i - GRADE_SPAN), min(last, i + GRADE_SPAN)
        run_ft = (profile[b][0] - profile[a][0]) * FEET_PER_MILE
        out.append(abs(profile[b][1] - profile[a][1]) / run_ft if run_ft else 0.0)
    return out


def classify(cover: list[int], tree_share: float | None, grade: float, sac_scale: str | None) -> tuple[str, str]:
    """(surface, sun) for one point, from its land cover classes and, where the tree height
    map has data, its share of trees overhead."""
    land = [c for c in cover if c != WATER]
    if tree_share is None:
        tree_share = land.count(TREES) / len(land) if land else 0.0
    sun = "shade" if tree_share >= SHADE_TREES else "open" if tree_share <= OPEN_TREES else "partial"
    if sac_scale in HANDS_SAC_SCALES:
        return "scramble", sun
    open_ground = [c for c in land if c != TREES]
    # An opening the land cover map calls forest is taken as rock: below treeline here, that's
    # usually a ledge (starting value; a clearing would be rated too cautiously, not too kindly).
    rocky = (2 * sum(c in ROCKY_OPEN for c in open_ground) >= len(open_ground) if open_ground
             else bool(land))
    if sun != "shade" and rocky:
        return ("scramble" if grade >= SCRAMBLE_GRADE else "slab"), sun
    return "trail", sun


def rock_outlines(elements: list[dict]) -> list[list[Point]]:
    """Outlines of the bare rock, scree and shingle mapped in OpenStreetMap: closed ways, and
    the outer edges of multipolygons (an outer edge split across several ways still counts
    near its edge, though not deep inside)."""
    outlines = []
    for el in elements:
        if el.get("tags", {}).get("natural") not in MAPPED_ROCK:
            continue
        if el["type"] == "way":
            rings = [el["geometry"]]
        else:
            rings = [m["geometry"] for m in el.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
        outlines += [[(g["lat"], g["lon"]) for g in ring] for ring in rings]
    return outlines


def on_rock(point: Point, outline: list[Point]) -> bool:
    """Whether a point is inside an outline or within NEAR_ROCK_M of its edge."""
    lat0, lon0 = point
    across = METERS_PER_DEGREE * math.cos(math.radians(lat0))
    xy = [((lon - lon0) * across, (lat - lat0) * METERS_PER_DEGREE) for lat, lon in outline]
    inside = False
    for (x1, y1), (x2, y2) in pairwise(xy):
        if (y1 > 0) != (y2 > 0) and x1 + (0 - y1) * (x2 - x1) / (y2 - y1) > 0:
            inside = not inside   # each edge crossed by a ray from the point flips inside and outside
        length2 = (x2 - x1) ** 2 + (y2 - y1) ** 2
        t = 0.0 if length2 == 0 else min(max(-(x1 * (x2 - x1) + y1 * (y2 - y1)) / length2, 0.0), 1.0)
        if math.hypot(x1 + t * (x2 - x1), y1 + t * (y2 - y1)) <= NEAR_ROCK_M:
            return True
    return inside and outline[0] == outline[-1]


def _smooth(labels: list) -> list:
    """Each point takes the label shared by at least two of it and its neighbors, removing one-point flickers."""
    out = labels[:]
    for i in range(1, len(labels) - 1):
        label, count = Counter(labels[i - 1:i + 2]).most_common(1)[0]
        if count >= 2:
            out[i] = label
    return out


def _join(runs: list[list]) -> list[list]:
    """Merges neighboring runs with the same label; a run is [first point, point after the last, label]."""
    joined: list[list] = []
    for run in runs:
        if joined and joined[-1][2] == run[2]:
            joined[-1][1] = run[1]
        else:
            joined.append(run)
    return joined


def _same_leg_neighbors(runs: list[list], k: int) -> list[int]:
    return [j for j in (k - 1, k + 1) if 0 <= j < len(runs) and runs[j][2][0] == runs[k][2][0]]


def _runs(labels: list, miles: list[float]) -> list[list]:
    """Runs of equal labels (leg, surface, sun, open_rock name), with any shorter than MIN_SECTION_MI
    folded into their longer neighbor on the same leg, except open rock marked by hand, which is kept
    however short."""
    runs = _join([[i, i + 1, label] for i, label in enumerate(labels)])
    span = lambda run: miles[min(run[1], len(miles) - 1)] - miles[run[0]]
    while True:
        short = [k for k in range(len(runs))
                 if span(runs[k]) < MIN_SECTION_MI - SAME_MILE and runs[k][2][3] is None and _same_leg_neighbors(runs, k)]
        if not short:
            return runs
        k = min(short, key=lambda k: span(runs[k]))
        neighbor = max(_same_leg_neighbors(runs, k), key=lambda j: span(runs[j]))
        lo, hi = sorted((k, neighbor))
        runs[lo:hi + 1] = [[runs[lo][0], runs[hi][1], runs[neighbor][2]]]
        runs = _join(runs)


def _kind(surface: str, sun: str) -> str:
    if surface == "scramble":
        return "Steep ledges"
    if surface == "slab":
        return "Open ledges" if sun == "open" else "Ledges in thin woods"
    return {"shade": "Woods", "partial": "Partly open woods", "open": "Open ground"}[sun]


def marked_rock(entry: dict, trail: str | None, leg_to: str, elev_ft: float) -> bool:
    """Whether a point on trail, on the leg to the stop leg_to, at elev_ft, is in an open_rock entry: the
    entry's trail, on its legs ("to": the stop or stops they lead to; all legs without one), between its
    from_ft and to_ft (either end open when left out)."""
    legs = entry.get("to")
    return (trail == entry["trail"]
            and (legs is None or leg_to in ([legs] if isinstance(legs, str) else legs))
            and entry.get("from_ft", -math.inf) <= elev_ft <= entry.get("to_ft", math.inf))


def estimate_sections(profile: list[list[float]], points: list[Point], covers: list[list[int]],
                      tree_shares: list[float | None], tags: list[dict], rock: list[list[Point]],
                      waypoints: list[dict], open_rock: list[dict] = ()) -> tuple[list[dict], list[str]]:
    """Section definitions (as written in hikes.json) for the route's profile points, and the names of
    the open_rock entries that matched no point of the route.

    points, covers, tree_shares and tags line up with the profile: each point's position, the
    land cover classes around it, its share of trees overhead (None without tree height data),
    and the map tags of the trail it's on. rock holds the outlines of mapped bare rock, waypoints
    the hike's stops in order ({"label", "mi"}), and open_rock the hike's hand-marked open rock
    ({"name", "trail", "surface", and optionally "to", "from_ft", "to_ft"}).
    """
    miles = [mi for mi, _ in profile]
    stops = [w["mi"] for w in waypoints[1:-1]]
    legs = [bisect.bisect_right(stops, mi) for mi in miles]   # leg k runs from waypoint k to k + 1
    mapped = [any(on_rock(p, outline) for outline in rock) for p in points]
    labels = [classify([BARE_ROCK] * 9 if on else cover, 0.0 if on else share, grade, t.get("sac_scale"))
              for on, cover, share, grade, t in zip(mapped, covers, tree_shares, grades(profile), tags)]
    # Hand-marked rock goes on after smoothing, so a short pitch isn't smoothed away.
    labels, used = [(*label, None) for label in _smooth(labels)], set()
    for i, ((_, ft), t, leg) in enumerate(zip(profile, tags, legs)):
        entry = next((r for r in open_rock if marked_rock(r, t.get("name"), waypoints[leg + 1]["label"], ft)), None)
        if entry:
            labels[i] = (entry["surface"], labels[i][1], entry["name"])
            used.add(entry["name"])
    sections = []
    for start, end, (leg, surface, sun, marked) in _runs([(leg, *label) for leg, label in zip(legs, labels)], miles):
        last = min(end, len(miles) - 1)
        from_stop = start == 0 or legs[start - 1] != leg
        to_stop = end == len(miles) or legs[end] != leg
        here, there = waypoints[leg]["label"], waypoints[leg + 1]["label"]
        trail = Counter(t.get("name") for t in tags[start:end]).most_common(1)[0][0]
        name = f"{marked or _kind(surface, sun)} on {trail}"
        rise = profile[last][1] - profile[start][1]
        if rise >= CLIMB_FT:
            name += f", climbing to {there}" if to_stop else ", climbing"
        elif rise <= -CLIMB_FT:
            name += f", descending from {here}" if from_stop else ", descending"
        elif from_stop and to_stop and here != there:
            name += f", {here} to {there}"
        sections.append({"name": name, "until_mi": miles[last], "surface": surface,
                         "above_treeline": sun == "open", "sun": sun})
    return sections, [r["name"] for r in open_rock if r["name"] not in used]
