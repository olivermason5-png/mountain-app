"""Turns one hike definition plus downloaded map data into the hike file the site loads."""
from __future__ import annotations

import bisect
from collections.abc import Callable
from itertools import accumulate, pairwise

from . import aspect, canopy, landcover
from .estimate import estimate_sections, rock_outlines
from .food import nearby_food
from .route import (
    MAX_PIECE_GAP_M,
    METERS_PER_MILE,
    SAME_MILE,
    RouteError,
    build_graph,
    build_sections,
    cumulative_miles,
    haversine_m,
    resample,
    resolve_waypoint,
    route_nodes,
)

STEP_MI = 0.05
# Map lines cut across the small bends and switchbacks a measuring wheel follows, so trails
# measure shorter on the map than in guidebooks. Hikes with a published round-trip distance
# (book_mi in hikes.json) are scaled to match it; the rest by this factor, the typical gap
# across those that have one (starting value).
TRAIL_LENGTH_FACTOR = 1.08
TRAIL_CREDIT = "Trail data © OpenStreetMap contributors, available under the Open Database License."
SHORT_STRETCH_MI = 0.1   # a trail followed for less than this is only a link between two others


def trails_in_order(route: list[int], coords: dict, edge_tags: dict) -> list[str]:
    """The trails the route follows, in the order walked, for a trip plan left with someone: each
    stretch on one trail once, leaving out the short links between trails."""
    stretches: list[list] = []   # [name, miles]
    for a, b in pairwise(route):
        name = edge_tags[(a, b)].get("name")
        miles = haversine_m(coords[a], coords[b]) / METERS_PER_MILE
        if stretches and stretches[-1][0] == name:
            stretches[-1][1] += miles
        else:
            stretches.append([name, miles])
    names: list[str] = []
    for name, miles in stretches:
        if name and miles >= SHORT_STRETCH_MI and (not names or names[-1] != name):
            names.append(name)
    return names


def build_hike(hike: dict, osm: dict, elevations_ft: Callable[..., list[float]], elevation_credit: str,
               land_cover: Callable[..., list[list[int]]], tree_cover: Callable[..., list[float | None]],
               step_mi: float = STEP_MI, food: dict | None = None,
               progress: Callable[[str], Callable[[int, int], None]] | None = None) -> tuple[dict, list[str]]:
    """The hike file contents, plus notes about anything that needs a person to check.

    elevations_ft, land_cover and tree_cover take a list of points and a progress callback, and
    return for each point its elevation in feet, the land cover classes around it, or its share
    of trees overhead. Land cover and tree cover are only fetched when the hike has no sections
    written down in hikes.json. food is the Overpass answer for places to eat near the trailhead
    (see food.food_query), when it was downloaded. progress, given what is being fetched,
    returns that callback.
    """
    for r in hike.get("open_rock", []):
        if not (r.get("name") and r.get("trail") and r.get("surface") in ("slab", "scramble")):
            raise RouteError(f"Each open_rock entry needs a name, a trail, and a surface of slab or scramble: {r}")
    elements = osm["elements"]
    graph = build_graph(elements, hike["trails"], hike.get("join_gap_m", MAX_PIECE_GAP_M), hike.get("cross_join_m", 0))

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
    # feature: what the stop is (a summit, a pond or lake, or a waterfall), so the page can draw it
    waypoints = []
    for spec, i in zip(hike["waypoints"], indexes):
        feature = next((kind for kind in ("peak", "water", "falls") if kind in spec), None)
        waypoints.append({"label": spec["label"], "mi": round(miles[i], 2), **({"feature": feature} if feature else {})})

    estimated = not hike.get("sections")
    if estimated:
        covers = land_cover(sample_points, progress and progress("land cover"))
        tree_shares = tree_cover(sample_points, progress and progress("tree height"))
        # the trail each point is on: the route edge whose miles contain it
        edges = [min(bisect.bisect_right(miles, mi) - 1, len(route) - 2) for mi, _ in samples]
        tags = [graph.edge_tags[(route[j], route[j + 1])] for j in edges]
        definitions, unmatched = estimate_sections(profile, sample_points, covers, tree_shares, tags,
                                                   rock_outlines(elements), waypoints, hike.get("open_rock", []))
        notes.append("Sections are estimated from tree height, land cover, mapped bare rock and steepness. To confirm them, "
                     "write them into hikes.json; python -m importer compare shows the estimate next to yours.")
        notes += [f"Open rock {name!r} matched no part of the route: check its trail name, legs and elevations."
                  for name in unmatched]
    else:
        definitions = hike["sections"]
        if hike.get("open_rock"):
            notes.append("open_rock is only used for estimated sections; this hike's written sections set their own surfaces.")
    segments = build_sections(profile, definitions, review=estimated)
    # The way each section faces, from the terrain beside its points. It's an extra: when the terrain
    # can't be read now, the hike is built without it, and a later build adds it.
    try:
        faces = aspect.facings(sample_points, feet, elevations_ft, progress and progress("terrain around the trail"))
    except RuntimeError as error:
        faces = {}
        notes.append(f"Built without which way the slopes face: {error}. Build it again later to add them; "
                     "what's downloaded so far is kept.")
    ends = list(accumulate(seg["length_mi"] for seg in segments))
    on = {i: min(bisect.bisect_left(ends, profile[i][0] - SAME_MILE), len(segments) - 1) for i in faces}
    segments = [{**seg, "facing": aspect.section_facing([f for i, f in faces.items() if on[i] == k])}
                for k, seg in enumerate(segments)]

    # Sections are found on the map's own miles; every mile figure is then scaled together.
    scale = hike["book_mi"] / profile[-1][0] if hike.get("book_mi") else TRAIL_LENGTH_FACTOR
    profile = [[round(mi * scale, 2), ft] for mi, ft in profile]
    waypoints = [{**w, "mi": round(w["mi"] * scale, 2)} for w in waypoints]
    segments = [{**seg, "length_mi": round(seg["length_mi"] * scale, 2)} for seg in segments]

    data = {
        "id": hike["id"],
        "name": hike["name"],
        "kind": hike["kind"],
        "region": hike["region"],
        "state": hike["state"],
        "high_point_ft": max(ft for _, ft in profile),
        "draft": estimated,
        "attribution": " ".join([TRAIL_CREDIT, elevation_credit] + ([landcover.CREDIT, canopy.CREDIT] if estimated else [])),
        "route": {
            "id": hike["id"],
            "name": hike["name"],
            "closed": hike.get("closed", False),
            "avalanche_terrain": hike.get("avalanche_terrain", False),
            "radar_gap": False,
            "segments": segments,
            "waypoints": waypoints,
            "profile": profile,
            "path": [[round(lat, 5), round(lon, 5)] for _, (lat, lon) in samples],
            "trails": trails_in_order(route, graph.coords, graph.edge_tags),
        },
    }
    if food is not None:
        data["food"] = nearby_food(food["elements"], points[0])
    return data, notes
