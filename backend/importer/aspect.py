"""Which way the ground faces along a route, from the same terrain data the build reads elevations from.

The sun stays low in the south from November through March, so a north-facing slope in the woods gets
little or no direct sun all winter, and ice on it lasts weeks longer than on a south-facing one. At every
other point on the route (each tenth of a mile), the terrain is read a short way north and east of the
trail; with the trail's own elevation, that gives the way the hillside falls away, which is the way it
faces. A section faces the way most of its points do.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable

from .route import Point

# How far from the trail the hillside is read: past the trail's own cut and across about two cells of the
# default 90 m terrain data, so the slope is the mountainside's, not the path's.
SPAN_M = 150
READ_EVERY = 2           # every other route point, a tenth of a mile apart: half the requests of reading every one
METERS_PER_DEGREE = 111_320
METERS_PER_FOOT = 0.3048
# Ground gentler than this (rise over run) faces no way in particular: a ridge top, a col or a valley floor
# (starting value).
FLAT_GRADE = 0.08
FACINGS = ("north", "east", "south", "west")


def around(point: Point) -> list[Point]:
    """The points SPAN_M north and east of a point."""
    lat, lon = point
    return [(lat + SPAN_M / METERS_PER_DEGREE, lon),
            (lat, lon + SPAN_M / (METERS_PER_DEGREE * math.cos(math.radians(lat))))]


def facing(here_ft: float, north_ft: float, east_ft: float) -> str | None:
    """north, east, south or west: the way the ground falls away, from the elevation at a point and SPAN_M
    north and east of it; None where it's nearly flat."""
    rise_north = (north_ft - here_ft) * METERS_PER_FOOT / SPAN_M
    rise_east = (east_ft - here_ft) * METERS_PER_FOOT / SPAN_M
    if math.hypot(rise_north, rise_east) < FLAT_GRADE:
        return None
    downhill = math.degrees(math.atan2(-rise_east, -rise_north)) % 360   # compass bearing
    return FACINGS[int((downhill + 45) % 360 // 90)]


def facings(points: list[Point], feet: list[float], elevations_ft: Callable[..., list[float]],
            progress: Callable[[int, int], None] | None = None) -> dict[int, str | None]:
    """The way the ground faces at every READ_EVERY-th point, by its index; feet holds each point's elevation."""
    read = range(0, len(points), READ_EVERY)
    near = elevations_ft([p for i in read for p in around(points[i])], progress)
    return {i: facing(feet[i], near[2 * k], near[2 * k + 1]) for k, i in enumerate(read)}


def section_facing(labels: list[str | None]) -> str | None:
    """The way a section faces: the facing shared by at least half its points read, or None when it's
    mixed, flat or has no point read."""
    counts = Counter(label for label in labels if label)
    if not counts:
        return None
    label, count = counts.most_common(1)[0]
    return label if 2 * count >= len(labels) else None
