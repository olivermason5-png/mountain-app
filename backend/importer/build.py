"""Turns one hike definition plus downloaded map data into the hike file the site loads."""
from __future__ import annotations

import bisect
from typing import Callable

from . import landcover
from .estimate import estimate_sections, rock_outlines
from .route import (
    build_graph, build_sections, cumulative_miles, resample, resolve_waypoint, route_nodes,
)

STEP_MI = 0.05
TRAIL_CREDIT = "Trail data © OpenStreetMap contributors, available under the Open Database License."


def build_hike(hike: dict, osm: dict, elevations_ft: Callable[..., list[float]], elevation_credit: str,
               land_cover: Callable[..., list[list[int]]], step_mi: float = STEP_MI,
               progress: Callable[[str], Callable[[int, int], None]] | None = None) -> tuple[dict, list[str]]:
    """The hike file contents, plus notes about anything that needs a person to check.

    elevations_ft and land_cover take a list of points and a progress callback, and return
    feet, or the land cover classes around it, for each point. Land cover is only fetched
    when the hike has no sections written down in hikes.json. progress, given what is being
    fetched, returns that callback.
    """
    elements = osm["elements"]
    graph = build_graph(elements, hike["trails"])

    nodes, notes = [], []
    for spec in hike["waypoints"]:
        node, note = resolve_waypoint(graph, elements, spec)
        nodes.append(node)
        if note:
            notes.append(f"{spec['label']}: {note}")

    route, indexes = route_nodes(graph, nodes)
    points = [graph.coords[n] for n in route]
    miles = cumulative_miles(points)
    samples = resample(points, step_mi)
    sample_points = [point for _, point in samples]
    feet = elevations_ft(sample_points, progress and progress("elevations"))
    profile = [[round(mi, 2), round(ft)] for (mi, _), ft in zip(samples, feet)]
    waypoints = [{"label": spec["label"], "mi": round(miles[i], 2)}
                 for spec, i in zip(hike["waypoints"], indexes)]

    estimated = not hike.get("sections")
    if estimated:
        covers = land_cover(sample_points, progress and progress("land cover"))
        # the trail each point is on: the route edge whose miles contain it
        edges = [min(bisect.bisect_right(miles, mi) - 1, len(route) - 2) for mi, _ in samples]
        tags = [graph.edge_tags[(route[j], route[j + 1])] for j in edges]
        peaks = [(el["tags"]["name"], (el["lat"], el["lon"])) for el in elements
                 if el["type"] == "node" and el.get("tags", {}).get("natural") == "peak" and "name" in el["tags"]]
        definitions = estimate_sections(profile, sample_points, covers, tags, peaks, rock_outlines(elements))
        notes.append("Sections are estimated from tree cover, mapped bare rock and steepness. To confirm them, "
                     "write them into hikes.json; python -m importer compare shows the estimate next to yours.")
    else:
        definitions = hike["sections"]
    segments = build_sections(profile, definitions, review=estimated)

    data = {
        "id": hike["id"],
        "name": hike["name"],
        "kind": hike["kind"],
        "region": hike["region"],
        "state": hike["state"],
        "high_point_ft": max(ft for _, ft in profile),
        "draft": estimated,
        "attribution": " ".join([TRAIL_CREDIT, elevation_credit] + ([landcover.CREDIT] if estimated else [])),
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
