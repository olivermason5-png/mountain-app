"""Estimated route sections, for hikes whose sections nobody has written down yet.

Each point along the route is classed from:
- tree cover in the 30 m around it, from the land cover map: woods mean shade and
  shelter from the wind, open ground means sun and exposure;
- on open, rocky ground, how steep the route is there: steep pitches are taken as ledges
  that need hands, gentler ones as open slab;
- OpenStreetMap's difficulty tag (sac_scale), where a trail is mapped as needing hands.
Runs of points classed alike become sections, named from the trail and any summit nearby.
"""
from __future__ import annotations

from collections import Counter

from .route import SAME_MILE, Point, haversine_m

# Land cover classes (ESA WorldCover).
TREES, WATER = 10, 80
# Open ground that is rock or thin cover over rock in the mountains: shrubland, grassland,
# bare or sparse vegetation, snow and ice, moss and lichen. The other open classes
# (cropland, built-up, wetland, mangroves) are taken as ordinary walking ground.
ROCKY_OPEN = {20, 30, 60, 70, 100}
SHADE_TREES, OPEN_TREES = 2 / 3, 1 / 3   # share of tree pixels for shade, and at or below which it's open
GRADE_SPAN = 2           # grade is measured this many profile points either side (0.1 mi at the usual spacing)
# Grade on open, rocky ground at which ledges are taken to need hands. Set from Welch-Dickey on
# 90 m terrain data, where the confirmed summit cone averages 22% or more and the open slabs less.
SCRAMBLE_GRADE = 0.22
HANDS_SAC_SCALES = {"alpine_hiking", "demanding_alpine_hiking", "difficult_alpine_hiking"}
MIN_SECTION_MI = 0.1
NEAR_SUMMIT_M = 250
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


def classify(cover: list[int], grade: float, sac_scale: str | None) -> tuple[str, str]:
    """(surface, sun) for one point."""
    land = [c for c in cover if c != WATER]
    trees = land.count(TREES) / len(land) if land else 0.0
    sun = "shade" if trees >= SHADE_TREES else "open" if trees <= OPEN_TREES else "partial"
    if sac_scale in HANDS_SAC_SCALES:
        return "scramble", sun
    open_ground = [c for c in land if c != TREES]
    rocky = bool(open_ground) and 2 * sum(c in ROCKY_OPEN for c in open_ground) >= len(open_ground)
    if sun != "shade" and rocky:
        return ("scramble" if grade >= SCRAMBLE_GRADE else "slab"), sun
    return "trail", sun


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


def _runs(labels: list, miles: list[float]) -> list[list]:
    """Runs of equal labels, with any shorter than MIN_SECTION_MI folded into their longer neighbor."""
    runs = _join([[i, i + 1, label] for i, label in enumerate(labels)])
    span = lambda run: miles[min(run[1], len(miles) - 1)] - miles[run[0]]
    while len(runs) > 1:
        short = min(range(len(runs)), key=lambda k: span(runs[k]))
        if span(runs[short]) >= MIN_SECTION_MI - SAME_MILE:
            break
        neighbor = max((k for k in (short - 1, short + 1) if 0 <= k < len(runs)), key=lambda k: span(runs[k]))
        lo, hi = sorted((short, neighbor))
        runs[lo:hi + 1] = [[runs[lo][0], runs[hi][1], runs[neighbor][2]]]
        runs = _join(runs)
    return runs


def _kind(surface: str, sun: str) -> str:
    if surface == "scramble":
        return "Steep ledges"
    if surface == "slab":
        return "Open ledges" if sun == "open" else "Ledges in thin woods"
    return {"shade": "Woods", "partial": "Partly open woods", "open": "Open ground"}[sun]


def estimate_sections(profile: list[list[float]], points: list[Point], covers: list[list[int]],
                      tags: list[dict], peaks: list[tuple[str, Point]]) -> list[dict]:
    """Section definitions (as written in hikes.json) for the route's profile points.

    points, covers and tags line up with the profile: each point's position, the land cover
    classes around it, and the map tags of the trail it's on. peaks are named summits nearby.
    """
    miles = [mi for mi, _ in profile]
    labels = [classify(cover, grade, t.get("sac_scale"))
              for cover, grade, t in zip(covers, grades(profile), tags)]
    sections = []
    for start, end, (surface, sun) in _runs(_smooth(labels), miles):
        last = min(end, len(miles) - 1)
        trail = Counter(t.get("name") for t in tags[start:end]).most_common(1)[0][0]
        summit = next((name for name, peak in peaks
                       if any(haversine_m(peak, p) <= NEAR_SUMMIT_M for p in points[start:end])), None)
        name = f"{_kind(surface, sun)} {f'near {summit}' if summit else f'on {trail}'}"
        rise = profile[last][1] - profile[start][1]
        if abs(rise) >= CLIMB_FT:
            name += ", climbing" if rise > 0 else ", descending"
        sections.append({"name": name, "until_mi": miles[last], "surface": surface,
                         "above_treeline": sun == "open", "sun": sun})
    return sections
