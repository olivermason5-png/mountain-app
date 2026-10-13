"""Turns one hike definition plus downloaded map data into the hike file the site loads."""
from __future__ import annotations

from typing import Callable

from .route import (
    build_graph, build_sections, cumulative_miles, resample, resolve_waypoint, route_points,
)

STEP_MI = 0.05
TRAIL_CREDIT = "Trail data © OpenStreetMap contributors, available under the Open Database License."


def build_hike(hike: dict, osm: dict, elevations_ft: Callable[..., list[float]], elevation_credit: str,
               step_mi: float = STEP_MI,
               progress: Callable[[int, int], None] | None = None) -> tuple[dict, list[str]]:
    """The hike file contents, plus notes about anything that needs a person to check.

    elevations_ft takes a list of points and the progress callback, and returns feet for each point.
    """
    elements = osm["elements"]
    graph = build_graph(elements, hike["trails"])

    nodes, notes = [], []
    for spec in hike["waypoints"]:
        node, note = resolve_waypoint(graph, elements, spec)
        nodes.append(node)
        if note:
            notes.append(f"{spec['label']}: {note}")

    points, indexes = route_points(graph, nodes)
    miles = cumulative_miles(points)
    samples = resample(points, step_mi)
    feet = elevations_ft([point for _, point in samples], progress)
    profile = [[round(mi, 2), round(ft)] for (mi, _), ft in zip(samples, feet)]
    waypoints = [{"label": spec["label"], "mi": round(miles[i], 2)}
                 for spec, i in zip(hike["waypoints"], indexes)]
    segments = build_sections(profile, waypoints, hike.get("sections"))
    if any(s["review"] for s in segments):
        notes.append("Sections are drafts: set each one's surface and above_treeline in hikes.json.")

    data = {
        "id": hike["id"],
        "name": hike["name"],
        "kind": hike["kind"],
        "region": hike["region"],
        "state": hike["state"],
        "high_point_ft": max(ft for _, ft in profile),
        "draft": any(s["review"] for s in segments),
        "attribution": f"{TRAIL_CREDIT} {elevation_credit}",
        "route": {
            "id": hike["id"],
            "name": hike["name"],
            "closed": False,
            "radar_gap": False,
            "segments": segments,
            "waypoints": waypoints,
            "profile": profile,
            "path": [[round(lat, 5), round(lon, 5)] for _, (lat, lon) in samples],
        },
    }
    return data, notes
