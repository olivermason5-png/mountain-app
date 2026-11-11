"""Route building from downloaded map data. No network access, so all of it is testable offline.

Map data is the JSON that the Overpass API returns with `out geom`: ways carry a
`nodes` list of OpenStreetMap node ids and a matching `geometry` list of lat/lon.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

Point = tuple[float, float]  # (latitude, longitude)

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344
# Ways a hike can follow. Bike paths too, since some trails start from one (Franconia Notch's); a
# way is only on a hike's route when the hike lists it by name.
TRAIL_HIGHWAYS = ("bridleway", "cycleway", "footway", "path", "steps", "track")
MAX_SNAP_M = 500          # a summit or pond may sit this far from the trail at most
MAX_TRAIL_END_M = 3000    # the approximate trailhead point only has to pick the right trail end
MAX_PIECE_GAP_M = 60      # a trail's own pieces that stop this close to each other were drawn to meet
SAME_MILE = 1e-6
# Terrain data has small errors that look like tiny ups and downs; counted naively they
# inflate a hike's total climb. A rise counts only once it reaches this many feet
# (starting value, compared against published guidebook figures).
CLIMB_THRESHOLD_FT = 20
SURFACES = ("trail", "slab", "scramble")       # the risk engine's surface types
SUN_EXPOSURES = ("shade", "partial", "open")


class RouteError(Exception):
    """A problem with a hike definition or with the downloaded map data."""


def _norm(name: str) -> str:
    return name.strip().lower()


def way_key(way_id: int) -> str:
    """How a hike lists a stretch of path the map leaves unnamed, such as a short summit spur: "OSM way"
    and its id, which the names command shows."""
    return f"osm way {way_id}"


def haversine_m(a: Point, b: Point) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


@dataclass
class TrailGraph:
    coords: dict[int, Point]
    adjacency: dict[int, list[tuple[int, float]]]   # node -> [(neighbor, meters)]
    trail_nodes: dict[str, set[int]]                # normalized trail name -> node ids
    edge_tags: dict[tuple[int, int], dict]          # (node, next node) -> the trail's map tags


def build_graph(elements: list[dict], trail_names: list[str], max_gap_m: float = MAX_PIECE_GAP_M,
                cross_gap_m: float = 0) -> TrailGraph:
    """Network of the named trails only, so routes can't wander onto other paths. A trail's pieces that
    stop within max_gap_m of each other are joined (a hike can raise it where the map leaves a stretch out),
    and a trail's dead end within cross_gap_m of another listed trail is joined to it (a hike sets this
    where the map draws a junction with the two trails stopping just short of each other). A trail
    listed as "OSM way" and an id is that one stretch of path, for the paths the map leaves unnamed."""
    wanted = {_norm(n): n for n in trail_names}
    coords: dict[int, Point] = {}
    adjacency: dict[int, list[tuple[int, float]]] = {}
    trail_nodes: dict[str, set[int]] = {key: set() for key in wanted}
    edge_tags: dict[tuple[int, int], dict] = {}
    for el in elements:
        tags = el.get("tags", {})
        if el.get("type") != "way" or tags.get("highway") not in TRAIL_HIGHWAYS:
            continue
        name = _norm(tags.get("name", ""))
        if name not in wanted:
            name = way_key(el["id"])   # an unnamed stretch, listed by its map id
            if name not in wanted:
                continue
        for node_id, g in zip(el["nodes"], el["geometry"]):
            coords[node_id] = (g["lat"], g["lon"])
            trail_nodes[name].add(node_id)
        for a, b in zip(el["nodes"], el["nodes"][1:]):
            meters = haversine_m(coords[a], coords[b])
            adjacency.setdefault(a, []).append((b, meters))
            adjacency.setdefault(b, []).append((a, meters))
            edge_tags[(a, b)] = edge_tags[(b, a)] = tags
    missing = [original for key, original in wanted.items() if not trail_nodes[key]]
    if missing:
        raise RouteError(f"No trail found named {', '.join(missing)}. "
                         "Run the names command to see the trail names mapped in this area.")
    for nodes in trail_nodes.values():
        _join_pieces(nodes, nodes, coords, adjacency, edge_tags, max_gap_m)
    if cross_gap_m:
        for nodes in trail_nodes.values():
            _join_pieces(nodes, set(coords), coords, adjacency, edge_tags, cross_gap_m)
    return TrailGraph(coords, adjacency, trail_nodes, edge_tags)


def _join_pieces(nodes: set[int], targets: set[int], coords: dict[int, Point],
                 adjacency: dict[int, list[tuple[int, float]]], edge_tags: dict[tuple[int, int], dict],
                 max_gap_m: float) -> None:
    """Joins each dead end of one trail to the nearest of targets on a part of the network it isn't
    already linked to, within max_gap_m: mappers sometimes leave a hair of space where two pieces of
    a trail, or two trails, meet."""
    for end in [n for n in nodes if len(adjacency.get(n, [])) == 1]:
        reached, todo = {end}, [end]
        while todo:
            for n, _ in adjacency.get(todo.pop(), []):
                if n not in reached:
                    reached.add(n)
                    todo.append(n)
        other, meters = min(((n, haversine_m(coords[end], coords[n])) for n in targets if n not in reached),
                            key=lambda t: t[1], default=(None, math.inf))
        if meters <= max_gap_m:
            adjacency[end].append((other, meters))
            adjacency.setdefault(other, []).append((end, meters))
            edge_tags[(end, other)] = edge_tags[(other, end)] = edge_tags[(end, adjacency[end][0][0])]


def paths_near(elements: list[dict], point: Point, within_m: float) -> list[tuple[str, float]]:
    """The paths that pass within within_m of a point, nearest first, each with how close it comes: by
    name, or for an unnamed path as "OSM way" and its id, the way a hike lists it."""
    closest: dict[str, float] = {}
    for el in elements:
        tags = el.get("tags", {})
        if el.get("type") != "way" or tags.get("highway") not in TRAIL_HIGHWAYS:
            continue
        label = tags.get("name") or way_key(el["id"]).replace("osm way", "OSM way")
        meters = min(haversine_m(point, (g["lat"], g["lon"])) for g in el["geometry"])
        if meters <= within_m and meters < closest.get(label, math.inf):
            closest[label] = meters
    return sorted(closest.items(), key=lambda t: t[1])


def nearest_node(graph: TrailGraph, point: Point, candidates=None) -> tuple[int, float]:
    ids = graph.coords.keys() if candidates is None else candidates
    return min(((i, haversine_m(point, graph.coords[i])) for i in ids), key=lambda t: t[1])


def _feature_points(elements: list[dict], kind: str, names: list[str]) -> list[list[Point]]:
    """Point lists for mapped summits (kind 'peak'), ponds and lakes (kind 'water') or waterfalls
    (kind 'falls') with these names."""
    wanted = {_norm(n) for n in names}
    features = []
    for el in elements:
        tags = el.get("tags", {})
        if _norm(tags.get("name", "")) not in wanted:
            continue
        if kind == "peak" and el["type"] == "node" and tags.get("natural") == "peak":
            features.append([(el["lat"], el["lon"])])
        elif kind == "water" and tags.get("natural") == "water":
            if el["type"] == "way":
                features.append([(g["lat"], g["lon"]) for g in el["geometry"]])
            elif el["type"] == "relation":
                features.append([(g["lat"], g["lon"]) for m in el.get("members", [])
                                 for g in m.get("geometry", [])])
        elif kind == "falls" and el["type"] == "node" and tags.get("waterway") == "waterfall":
            features.append([(el["lat"], el["lon"])])
    return [f for f in features if f]


def resolve_waypoint(graph: TrailGraph, elements: list[dict], spec: dict) -> tuple[int, str | None]:
    """Trail node for one waypoint, plus a note when it had to fall back to approximate coordinates."""
    near = (spec["near"][0], spec["near"][1])
    label = spec["label"]

    if "trail_end" in spec:
        nodes = graph.trail_nodes.get(_norm(spec["trail_end"]))
        if not nodes:
            raise RouteError(f"{label}: {spec['trail_end']} is not one of this hike's trails.")
        ends = [n for n in nodes if len(graph.adjacency.get(n, [])) == 1]
        node, meters = nearest_node(graph, near, ends or nodes)
        if meters > MAX_TRAIL_END_M:
            raise RouteError(f"{label}: the nearest end of {spec['trail_end']} is {meters:.0f} m "
                             "from the approximate point. Check the point's coordinates.")
        return node, None

    kind = next(k for k in ("peak", "water", "falls") if k in spec)
    features = _feature_points(elements, kind, spec[kind])
    note = None
    if features:
        feature = min(features, key=lambda pts: min(haversine_m(near, p) for p in pts))
        (node, meters), point = min(((nearest_node(graph, p), p) for p in feature), key=lambda t: t[0][1])
        if meters <= spec.get("unmapped_m", 0):
            return _walk_off_map(graph, node, point), (f"the last {meters:.0f} m to {spec['label']} isn't on the map, "
                                                        "so it's drawn as a straight line from the trail")
    else:
        node, meters = nearest_node(graph, near)
        note = (f"no mapped {kind} named {' or '.join(spec[kind])}, "
                "so the approximate coordinates were used")
    if meters > MAX_SNAP_M:
        raise RouteError(f"{label}: the trail passes {meters:.0f} m away, more than {MAX_SNAP_M} m. "
                         "Check the trail names and the point's coordinates.")
    return node, note


def _walk_off_map(graph: TrailGraph, node: int, point: Point) -> int:
    """Adds a stop the map's trail doesn't reach, joined to the trail's nearest point by a straight line
    that counts as part of that trail. A hike sets unmapped_m on a stop where the map leaves out the last
    stretch, like Middle Sugarloaf's summit path; it's drawn the way join_gap_m draws a missing stretch."""
    stop = min(0, *graph.coords) - 1   # below every map id, so it can't clash with one
    meters = haversine_m(graph.coords[node], point)
    graph.coords[stop] = point
    graph.adjacency[stop] = [(node, meters)]
    graph.adjacency[node].append((stop, meters))
    graph.edge_tags[(node, stop)] = graph.edge_tags[(stop, node)] = graph.edge_tags[(node, graph.adjacency[node][0][0])]
    return stop


def shortest_path(graph: TrailGraph, start: int, goal: int) -> list[int]:
    dist = {start: 0.0}
    prev: dict[int, int] = {}
    heap = [(0.0, start)]
    while heap:
        d, node = heapq.heappop(heap)
        if node == goal:
            break
        if d > dist[node]:
            continue
        for neighbor, meters in graph.adjacency.get(node, []):
            nd = d + meters
            if nd < dist.get(neighbor, math.inf):
                dist[neighbor] = nd
                prev[neighbor] = node
                heapq.heappush(heap, (nd, neighbor))
    if goal not in dist:
        raise RouteError("Two waypoints aren't connected by the listed trails. "
                         "A connecting trail may be missing from the hike's trail list."
                         + _gap_note(graph, set(dist), goal))
    path = [goal]
    while path[-1] != start:
        path.append(prev[path[-1]])
    return path[::-1]


def _reachable(graph: TrailGraph, start: int) -> set[int]:
    reached, todo = {start}, [start]
    while todo:
        for n, _ in graph.adjacency.get(todo.pop(), []):
            if n not in reached:
                reached.add(n)
                todo.append(n)
    return reached


def _trail_at(graph: TrailGraph, node: int) -> str:
    neighbor = graph.adjacency[node][0][0]
    return graph.edge_tags[(node, neighbor)].get("name", "an unnamed trail")


def _gap_note(graph: TrailGraph, near_start: set[int], goal: int) -> str:
    """Where the part of the network reached from the start comes closest to the part around the
    goal, so a missing link can be found from the message alone. Gaps almost always start at a
    trail's dead end, so only dead ends are measured from."""
    near_goal = _reachable(graph, goal)
    pairs = [(end, other) for here, there in ((near_start, near_goal), (near_goal, near_start))
             for end in here if len(graph.adjacency.get(end, [])) == 1 for other in there]
    if not pairs:
        return ""
    end, other = min(pairs, key=lambda p: haversine_m(graph.coords[p[0]], graph.coords[p[1]]))
    lat, lon = graph.coords[end]
    return (f" The closest the two parts come is {haversine_m(graph.coords[end], graph.coords[other]):.0f} m: "
            f"{_trail_at(graph, end)} stops at {lat:.5f}, {lon:.5f}, near {_trail_at(graph, other)}.")


def route_nodes(graph: TrailGraph, waypoint_nodes: list[int]) -> tuple[list[int], list[int]]:
    """Trail nodes along the route through every waypoint in order, and each waypoint's index in them."""
    nodes = [waypoint_nodes[0]]
    indexes = [0]
    for a, b in zip(waypoint_nodes, waypoint_nodes[1:]):
        nodes.extend(shortest_path(graph, a, b)[1:])
        indexes.append(len(nodes) - 1)
    if len(nodes) < 2:
        raise RouteError("Every waypoint landed on the same spot, so the route has no length. "
                         "A trail or summit name may not match the map.")
    return nodes, indexes


def cumulative_miles(points: list[Point]) -> list[float]:
    miles = [0.0]
    for a, b in zip(points, points[1:]):
        miles.append(miles[-1] + haversine_m(a, b) / METERS_PER_MILE)
    return miles


def resample(points: list[Point], step_mi: float) -> list[tuple[float, Point]]:
    """Evenly spaced points (about step_mi apart) along the route, as (mile, point)."""
    miles = cumulative_miles(points)
    total = miles[-1]
    count = max(1, round(total / step_mi))
    samples = []
    j = 0
    for k in range(count + 1):
        target = total * k / count
        while j < len(miles) - 2 and miles[j + 1] < target:
            j += 1
        span = miles[j + 1] - miles[j]
        t = 0.0 if span == 0 else min(max((target - miles[j]) / span, 0.0), 1.0)
        a, b = points[j], points[j + 1]
        samples.append((target, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))))
    return samples


def climb_ft(elevations: list[float], threshold: float = CLIMB_THRESHOLD_FT) -> float:
    """Total climb, ignoring wiggles smaller than threshold.

    Follows the profile from a reference point: a rise counts once it reaches the
    threshold, and a drop of the threshold resets the reference to the new low. Any
    rise still pending when the profile ends is real climbing, so it counts too.
    """
    total = 0.0
    reference = elevations[0]
    for ft in elevations[1:]:
        if ft - reference >= threshold:
            total += ft - reference
            reference = ft
        elif reference - ft >= threshold:
            reference = ft
    return total + max(elevations[-1] - reference, 0)


def section_stats(profile: list[list[float]], start_mi: float, end_mi: float) -> dict:
    elevations = [ft for mi, ft in profile if start_mi - SAME_MILE <= mi <= end_mi + SAME_MILE]
    return {
        "length_mi": round(end_mi - start_mi, 2),
        "gain_ft": round(climb_ft(elevations)),
        "elev_low_ft": round(min(elevations)),
        "elev_high_ft": round(max(elevations)),
    }


def _snap_mile(profile: list[list[float]], mile: float) -> float:
    return min((mi for mi, _ in profile), key=lambda mi: abs(mi - mile))


def build_sections(profile: list[list[float]], definitions: list[dict], review: bool) -> list[dict]:
    """Route sections with stats computed from the profile.

    Each definition gives a section's name, surface, above_treeline (open to the weather)
    and sun exposure, and an until_mi for every section but the last, which runs to the end.
    review marks estimated sections that nobody has checked yet.
    """
    for d in definitions:
        if d["surface"] not in SURFACES or d["sun"] not in SUN_EXPOSURES:
            raise RouteError(f"{d['name']}: surface must be one of {', '.join(SURFACES)} "
                             f"and sun one of {', '.join(SUN_EXPOSURES)}.")
    ends = [_snap_mile(profile, d["until_mi"]) for d in definitions[:-1]] + [profile[-1][0]]
    starts = [0.0] + ends[:-1]
    if any(end <= start for start, end in zip(starts, ends)):
        raise RouteError("Section ends must increase along the route and stay inside it.")
    return [{"id": f"s{i + 1}", "name": d["name"], "surface": d["surface"],
             "above_treeline": d["above_treeline"], "sun": d["sun"], "review": review,
             **section_stats(profile, start, end)}
            for i, (d, start, end) in enumerate(zip(definitions, starts, ends))]
