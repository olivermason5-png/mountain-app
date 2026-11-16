"""Importer tests on a small simulated trail network, so they run without internet access.

Network: a trailhead (1) with a short stem to a fork (2), and a loop over Peak A (near 4)
and Peak B (near 6). A spur leaves Peak B toward Test Pond, and a road at the trailhead
must be ignored because it isn't a trail.
"""
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app import service
from importer import __main__ as cli
from importer.build import build_hike, trails_in_order
from importer.route import (
    MAX_SNAP_M,
    RouteError,
    build_graph,
    climb_ft,
    cumulative_miles,
    haversine_m,
    paths_near,
    resample,
    resolve_waypoint,
    route_nodes,
)
from importer.sources import (
    OPEN_METEO_BATCH,
    OPEN_METEO_INTERVAL_S,
    OPEN_METEO_URL,
    PointCache,
    RateLimited,
    fetch_elevation_ft,
    fetch_open_meteo_ft,
    fetch_osm,
    overpass_query,
    parse_epqs,
    parse_open_meteo,
)

from tests.test_service import as_model_dump

NODES = {
    1: (44.0000, -71.5000), 2: (44.0010, -71.5000), 3: (44.0030, -71.4990),
    4: (44.0050, -71.4980), 5: (44.0060, -71.4995), 6: (44.0065, -71.5010),
    7: (44.0035, -71.5015), 8: (43.9990, -71.5010), 10: (44.0080, -71.5020),
    11: (44.0095, -71.5030),
}
POND = [(44.0098, -71.5040), (44.0102, -71.5045), (44.0105, -71.5038), (44.0098, -71.5040)]


def way(way_id, name, node_ids, highway="path"):
    return {"type": "way", "id": way_id, "nodes": node_ids,
            "geometry": [{"lat": NODES[n][0], "lon": NODES[n][1]} for n in node_ids],
            "tags": {"highway": highway, "name": name}}


OSM = {"elements": [
    way(100, "Loop Trail", [1, 2, 3, 4]),
    way(101, "Loop Trail", [4, 5, 6]),
    way(102, "Loop Trail", [6, 7, 2]),
    way(103, "Some Road", [1, 8], highway="residential"),
    way(104, "Spur Trail", [6, 10, 11]),
    {"type": "node", "id": 900, "lat": 44.0051, "lon": -71.4981, "tags": {"natural": "peak", "name": "Peak A"}},
    {"type": "node", "id": 901, "lat": 44.0066, "lon": -71.5011, "tags": {"natural": "peak", "name": "Peak B"}},
    {"type": "way", "id": 950, "nodes": [], "tags": {"natural": "water", "name": "Test Pond"},
     "geometry": [{"lat": lat, "lon": lon} for lat, lon in POND]},
]}

LOOP_HIKE = {
    "id": "test-loop", "name": "Test Loop", "kind": "summit", "region": "Test Range", "state": "NH",
    "bbox": [43.99, -71.51, 44.02, -71.49],
    "trails": ["Loop Trail"],
    "waypoints": [
        {"label": "Trailhead", "trail_end": "Loop Trail", "near": [44.0001, -71.5001]},
        {"label": "Peak A", "peak": ["Peak A"], "near": [44.0050, -71.4980]},
        {"label": "Peak B", "peak": ["Peak B"], "near": [44.0065, -71.5010]},
        {"label": "Trailhead", "trail_end": "Loop Trail", "near": [44.0001, -71.5001]},
    ],
}


def elevation(point):
    """Simulated terrain: rises 200 ft for every 0.001 degree north of the trailhead."""
    return 1000 + (point[0] - 44.0) * 200_000


def elevations(points, progress=None):
    """Simulated terrain for a list of points, in the shape build_hike expects."""
    return [elevation(p) for p in points]


def land_cover(points, progress=None):
    """Simulated land cover: woods below 44.004 degrees north, open rock above it."""
    return [[60] * 9 if lat > 44.004 else [10] * 9 for lat, _ in points]


def no_tree_data(points, progress=None):
    """Simulated tree height map with no data here, so the land cover decides."""
    return [None] * len(points)


def not_needed(points, progress=None):
    raise AssertionError("land cover and tree height are only needed for estimated sections")


CREDIT = "Simulated elevation."


class RouteTests(unittest.TestCase):
    def test_graph_uses_only_listed_trails(self):
        graph = build_graph(OSM["elements"], ["Loop Trail"])
        self.assertNotIn(8, graph.coords)    # the road
        self.assertNotIn(10, graph.coords)   # the spur
        self.assertEqual(len(graph.adjacency[1]), 1)

    def test_missing_trail_name_is_reported(self):
        with self.assertRaisesRegex(RouteError, "No trail found named Nonexistent Trail"):
            build_graph(OSM["elements"], ["Loop Trail", "Nonexistent Trail"])

    def test_loop_goes_out_one_side_and_back_the_other(self):
        graph = build_graph(OSM["elements"], ["Loop Trail"])
        nodes = [resolve_waypoint(graph, OSM["elements"], w)[0] for w in LOOP_HIKE["waypoints"]]
        self.assertEqual(nodes, [1, 4, 6, 1])
        route, indexes = route_nodes(graph, nodes)
        self.assertEqual(route, [1, 2, 3, 4, 5, 6, 7, 2, 1])
        self.assertEqual(indexes, [0, 3, 5, 8])
        self.assertEqual(graph.edge_tags[(2, 3)]["name"], "Loop Trail")

    def test_trail_end_picks_the_end_nearest_the_point(self):
        graph = build_graph(OSM["elements"], ["Loop Trail", "Spur Trail"])
        spec = {"label": "Far end", "trail_end": "Spur Trail", "near": [44.0094, -71.5029]}
        self.assertEqual(resolve_waypoint(graph, OSM["elements"], spec), (11, None))

    def test_water_snaps_to_the_closest_trail_point(self):
        graph = build_graph(OSM["elements"], ["Loop Trail", "Spur Trail"])
        spec = {"label": "Test Pond", "water": ["Test Pond"], "near": [44.0100, -71.5040]}
        self.assertEqual(resolve_waypoint(graph, OSM["elements"], spec), (11, None))

    def test_waterfall_snaps_to_the_mapped_falls(self):
        falls = {"type": "node", "id": 960, "lat": 44.0081, "lon": -71.5021,
                 "tags": {"waterway": "waterfall", "name": "Test Falls"}}
        elements = OSM["elements"] + [falls]
        graph = build_graph(elements, ["Loop Trail", "Spur Trail"])
        # the approximate point is off near node 5; the mapped falls by node 10 decide
        spec = {"label": "Test Falls", "falls": ["Test Falls"], "near": [44.0060, -71.4995]}
        self.assertEqual(resolve_waypoint(graph, elements, spec), (10, None))

    def test_unmapped_summit_falls_back_to_coordinates_with_a_note(self):
        graph = build_graph(OSM["elements"], ["Loop Trail"])
        spec = {"label": "Peak C", "peak": ["Peak C"], "near": [44.0059, -71.4996]}
        node, note = resolve_waypoint(graph, OSM["elements"], spec)
        self.assertEqual(node, 5)
        self.assertIn("approximate coordinates", note)

    def test_far_from_trail_is_rejected(self):
        graph = build_graph(OSM["elements"], ["Loop Trail"])
        far = {"label": "Elsewhere", "peak": ["Peak Z"], "near": [44.05, -71.5]}
        self.assertGreater(haversine_m((44.05, -71.5), NODES[6]), MAX_SNAP_M)
        with self.assertRaisesRegex(RouteError, "Elsewhere"):
            resolve_waypoint(graph, OSM["elements"], far)

    def test_disconnected_waypoints_are_reported(self):
        graph = build_graph(OSM["elements"], ["Loop Trail", "Spur Trail"])
        graph.adjacency[6] = [(n, m) for n, m in graph.adjacency[6] if n != 10]
        graph.adjacency[10] = [(n, m) for n, m in graph.adjacency[10] if n != 6]
        with self.assertRaisesRegex(RouteError, "aren't connected") as caught:
            route_nodes(graph, [1, 11])
        gap = round(haversine_m(NODES[6], NODES[10]))
        self.assertIn(f"closest the two parts come is {gap} m", str(caught.exception))

    def test_a_trails_pieces_left_a_few_meters_apart_are_joined(self):
        def way(i, name, points):
            return {"type": "way", "id": i, "nodes": [i * 10 + k for k in range(len(points))],
                    "geometry": [{"lat": lat, "lon": lon} for lat, lon in points],
                    "tags": {"highway": "path", "name": name}}
        elements = [way(1, "Ridge", [(44.0, -71.0), (44.0, -71.001)]),
                    way(2, "Ridge", [(44.0, -71.0014), (44.0, -71.002)]),     # starts about 30 m on
                    way(3, "Other", [(44.0003, -71.001), (44.001, -71.001)])]  # another trail, also close
        graph = build_graph(elements, ["Ridge", "Other"])
        self.assertEqual(route_nodes(graph, [10, 21])[0], [10, 11, 20, 21])
        self.assertNotIn(30, [n for n, _ in graph.adjacency[11]])

    def test_a_hike_can_join_two_trails_that_stop_just_short_of_each_other(self):
        def way(i, name, points):
            return {"type": "way", "id": i, "nodes": [i * 10 + k for k in range(len(points))],
                    "geometry": [{"lat": lat, "lon": lon} for lat, lon in points],
                    "tags": {"highway": "path", "name": name}}
        elements = [way(1, "Valley", [(44.0, -71.0), (44.0, -71.001)]),
                    way(2, "Ridge", [(44.0, -71.0017), (44.0, -71.003)])]     # about 55 m on
        with self.assertRaises(RouteError):
            route_nodes(build_graph(elements, ["Valley", "Ridge"]), [10, 21])
        self.assertEqual(route_nodes(build_graph(elements, ["Valley", "Ridge"], cross_gap_m=60), [10, 21])[0], [10, 11, 20, 21])

    def test_an_unnamed_summit_spur_can_be_listed_by_its_map_id(self):
        spur = {"type": "way", "id": 555, "nodes": [11, 12], "tags": {"highway": "path"},
                "geometry": [{"lat": 44.0, "lon": -71.001}, {"lat": 44.001, "lon": -71.001}]}
        elements = [{"type": "way", "id": 1, "nodes": [10, 11], "tags": {"highway": "path", "name": "Ridge"},
                     "geometry": [{"lat": 44.0, "lon": -71.0}, {"lat": 44.0, "lon": -71.001}]}, spur]
        self.assertNotIn(12, build_graph(elements, ["Ridge"]).coords)
        self.assertEqual(route_nodes(build_graph(elements, ["Ridge", "OSM way 555"]), [10, 12])[0], [10, 11, 12])
        near = paths_near(elements, (44.001, -71.001), MAX_SNAP_M)
        self.assertEqual([label for label, _ in near], ["OSM way 555", "Ridge"])
        self.assertLess(near[0][1], 1)

    def test_a_summit_the_map_leaves_unconnected_can_be_reached_by_a_straight_line(self):
        elements = [{"type": "way", "id": 1, "nodes": [10, 11], "tags": {"highway": "path", "name": "Ridge"},
                     "geometry": [{"lat": 44.0, "lon": -71.0}, {"lat": 44.0, "lon": -71.001}]},
                    {"type": "node", "id": 900, "lat": 44.003, "lon": -71.001, "tags": {"natural": "peak", "name": "Knob"}}]
        spec = {"label": "Knob", "peak": ["Knob"], "near": [44.003, -71.001]}
        graph = build_graph(elements, ["Ridge"])
        self.assertEqual(resolve_waypoint(graph, elements, spec), (11, None))   # 334 m off: stops on the trail
        node, note = resolve_waypoint(graph, elements, {**spec, "unmapped_m": 400})
        self.assertEqual(graph.coords[node], (44.003, -71.001))
        self.assertIn("isn't on the map", note)
        path, _ = route_nodes(graph, [10, node, 10])
        self.assertEqual(path, [10, 11, node, 11, 10])
        self.assertEqual(graph.edge_tags[(11, node)]["name"], "Ridge")

    def test_a_hike_can_be_marked_closed(self):
        data, _ = build_hike({**LOOP_HIKE, "closed": True}, OSM, elevations, "Simulated.", land_cover, no_tree_data)
        self.assertTrue(data["route"]["closed"])
        data, _ = build_hike(LOOP_HIKE, OSM, elevations, "Simulated.", land_cover, no_tree_data)
        self.assertFalse(data["route"]["closed"])

    def test_a_hike_can_bridge_a_longer_gap_the_map_left_out(self):
        def way(i, points):
            return {"type": "way", "id": i, "nodes": [i * 10 + k for k in range(len(points))],
                    "geometry": [{"lat": lat, "lon": lon} for lat, lon in points],
                    "tags": {"highway": "path", "name": "Ridge"}}
        elements = [way(1, [(44.0, -71.0), (44.0, -71.001)]),
                    way(2, [(44.0, -71.003), (44.0, -71.004)])]           # about 160 m on
        with self.assertRaises(RouteError):
            route_nodes(build_graph(elements, ["Ridge"]), [10, 21])
        self.assertEqual(route_nodes(build_graph(elements, ["Ridge"], max_gap_m=200), [10, 21])[0], [10, 11, 20, 21])

    def test_trails_are_listed_in_the_order_walked_without_short_links(self):
        coords = {1: (44.0, -71.0), 2: (44.01, -71.0), 3: (44.0101, -71.0), 4: (44.02, -71.0), 5: (44.03, -71.0)}
        names = {(1, 2): "Lower Trail", (2, 3): "Link", (3, 4): "Ridge Trail", (4, 5): "Ridge Trail"}
        edge_tags = {k: {"name": v} for k, v in names.items()}
        edge_tags.update({(b, a): t for (a, b), t in edge_tags.items()})
        self.assertEqual(trails_in_order([1, 2, 3, 4, 5, 4, 3, 2, 1], coords, edge_tags),
                         ["Lower Trail", "Ridge Trail", "Lower Trail"])

    def test_waypoints_on_one_spot_are_reported(self):
        graph = build_graph(OSM["elements"], ["Loop Trail", "Spur Trail"])
        with self.assertRaisesRegex(RouteError, "same spot"):
            route_nodes(graph, [1, 1, 1])

    def test_resample_spacing_and_ends(self):
        points = [NODES[n] for n in [1, 2, 3, 4, 5, 6]]
        samples = resample(points, 0.05)
        total = cumulative_miles(points)[-1]
        miles = [mi for mi, _ in samples]
        self.assertEqual(miles[0], 0)
        self.assertAlmostEqual(miles[-1], total)
        self.assertEqual(samples[0][1], points[0])
        self.assertAlmostEqual(samples[-1][1][0], points[-1][0])
        self.assertTrue(all(0 < b - a <= 0.05 * 1.25 for a, b in zip(miles, miles[1:])))


class ClimbTests(unittest.TestCase):
    def test_steady_climb_counts_in_full(self):
        self.assertEqual(climb_ft([1000, 1010, 1020, 1030, 1040, 1050]), 50)

    def test_small_wiggles_are_ignored(self):
        self.assertEqual(climb_ft([1000, 1008, 1001, 1009, 1002, 1007, 1000]), 0)

    def test_real_dip_and_climb_both_count(self):
        # up 300, down into a col 100 ft, up 200 to the higher summit
        self.assertEqual(climb_ft([1000, 1150, 1300, 1250, 1200, 1300, 1400]), 500)

    def test_wiggles_on_a_climb_do_not_add_extra(self):
        self.assertEqual(climb_ft([1000, 1030, 1025, 1060, 1055, 1090, 1085, 1120]), 120)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.data, self.notes = build_hike(LOOP_HIKE, OSM, elevations, CREDIT, land_cover, no_tree_data)

    def test_sections_are_estimated_without_definitions(self):
        segments = self.data["route"]["segments"]
        # woods up from the trailhead, steep open rock over the peaks, woods back down; the
        # sections split at each summit
        self.assertEqual([(s["surface"], s["sun"]) for s in segments],
                         [("trail", "shade")] + [("scramble", "open")] * 3 + [("trail", "shade")])
        self.assertEqual([s["name"] for s in segments[1:4]],
                         ["Steep ledges on Loop Trail, climbing to Peak A",
                          "Steep ledges on Loop Trail, climbing to Peak B",
                          "Steep ledges on Loop Trail, descending from Peak B"])
        self.assertTrue(self.data["draft"])
        self.assertTrue(all(s["review"] for s in segments))
        self.assertTrue(any("estimated" in n for n in self.notes))
        self.assertIn("ESA WorldCover", self.data["attribution"])
        self.assertIn("Canopy Height Maps", self.data["attribution"])

    def test_miles_are_scaled_to_the_published_distance_or_by_the_usual_gap(self):
        from importer import build
        with mock.patch.object(build, "TRAIL_LENGTH_FACTOR", 1.0):
            map_mi = build_hike(LOOP_HIKE, OSM, elevations, CREDIT, land_cover, no_tree_data)[0]["route"]["profile"][-1][0]
        self.assertAlmostEqual(self.data["route"]["profile"][-1][0], map_mi * build.TRAIL_LENGTH_FACTOR, delta=0.01)
        booked = build_hike({**LOOP_HIKE, "book_mi": 3.0}, OSM, elevations, CREDIT, land_cover, no_tree_data)[0]["route"]
        self.assertEqual(booked["profile"][-1][0], 3.0)
        self.assertEqual(booked["waypoints"][-1]["mi"], 3.0)
        self.assertEqual([w.get("feature") for w in booked["waypoints"]], [None, "peak", "peak", None])
        self.assertAlmostEqual(sum(s["length_mi"] for s in booked["segments"]), 3.0, delta=0.02)
        self.assertEqual([ft for _, ft in booked["profile"]], [ft for _, ft in self.data["route"]["profile"]])

    def test_sections_match_the_profile(self):
        route = self.data["route"]
        profile = route["profile"]
        self.assertAlmostEqual(sum(s["length_mi"] for s in route["segments"]), profile[-1][0], places=2)
        start = 0.0
        for s in route["segments"]:
            end = start + s["length_mi"]
            fts = [ft for mi, ft in profile if start - 1e-6 <= mi <= end + 1e-6]
            self.assertEqual(s["elev_low_ft"], min(fts))
            self.assertEqual(s["elev_high_ft"], max(fts))
            self.assertEqual(s["gain_ft"], round(climb_ft(fts)))
            start = end
        self.assertEqual(self.data["high_point_ft"], max(ft for _, ft in profile))
        self.assertEqual(len(route["path"]), len(profile))

    def test_defined_sections_replace_the_drafts(self):
        hike = {**LOOP_HIKE, "sections": [
            {"name": "Approach", "until_mi": 0.15, "surface": "trail", "above_treeline": False, "sun": "shade"},
            {"name": "Ledges", "until_mi": 0.35, "surface": "slab", "above_treeline": True, "sun": "open"},
            {"name": "Descent", "surface": "trail", "above_treeline": False, "sun": "shade"},
        ]}
        data, notes = build_hike(hike, OSM, elevations, CREDIT, not_needed, not_needed)
        segments = data["route"]["segments"]
        self.assertEqual([s["surface"] for s in segments], ["trail", "slab", "trail"])
        self.assertEqual([s["sun"] for s in segments], ["shade", "open", "shade"])
        self.assertFalse(data["draft"])
        self.assertFalse(any(s["review"] for s in segments))
        self.assertFalse(notes)
        self.assertNotIn("WorldCover", data["attribution"])

    def test_misspelled_surface_or_sun_is_rejected(self):
        for typo in ({"surface": "slabs"}, {"sun": "sunny"}):
            hike = {**LOOP_HIKE, "sections": [
                {"name": "A", "until_mi": 0.3, "surface": "trail", "above_treeline": False, "sun": "shade"},
                {"name": "B", "surface": "trail", "above_treeline": False, "sun": "shade", **typo}]}
            with self.assertRaisesRegex(RouteError, "B: surface must be one of"):
                build_hike(hike, OSM, elevations, CREDIT, not_needed, not_needed)

    def test_sections_out_of_order_are_rejected(self):
        hike = {**LOOP_HIKE, "sections": [
            {"name": "A", "until_mi": 0.3, "surface": "trail", "above_treeline": False, "sun": "shade"},
            {"name": "B", "until_mi": 0.1, "surface": "trail", "above_treeline": False, "sun": "shade"},
            {"name": "C", "surface": "trail", "above_treeline": False, "sun": "shade"},
        ]}
        with self.assertRaisesRegex(RouteError, "Section ends"):
            build_hike(hike, OSM, elevations, CREDIT, not_needed, not_needed)

    def test_built_route_is_valid_engine_input(self):
        peak_file = Path(__file__).parents[2] / "frontend" / "data" / "sample-peak.json"
        sample = as_model_dump(json.loads(peak_file.read_text()))
        result = service.assess_trip({
            "now": sample["now"], "route": self.data["route"], "forecast": sample["forecast"],
            "history": sample["history"], "reports": [], "alerts": [],
            "trip": {"start": sample["now"].replace(hour=8), "sunset": sample["days"][0]["sunset"],
                     "activity": "hike", "tread": "good", "traction": "none", "pace_factor": 1.0},
        })
        self.assertEqual(len(result["segments"]), len(self.data["route"]["segments"]))
        self.assertNotEqual(result["level"], "UNKNOWN")


class SourceTests(unittest.TestCase):
    def test_epqs_value_is_parsed(self):
        self.assertEqual(parse_epqs({"value": "1234.5"}), 1234.5)

    def test_epqs_no_data_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_epqs({"value": -1000000})

    def test_overpass_query_covers_the_box(self):
        query = overpass_query([43.9, -71.6, 44.0, -71.5])
        self.assertIn("(43.9,-71.6,44.0,-71.5)", query)
        self.assertIn('"natural"="peak"', query)
        self.assertIn('node["waterway"="waterfall"]["name"]', query)
        self.assertIn('way["natural"~"^(bare_rock|scree|shingle)$"]', query)
        self.assertTrue(query.endswith("out geom;"))

    def test_busy_map_server_is_retried_then_mirror_used(self):
        busy = urllib.error.HTTPError("url", 504, "Gateway Timeout", None, None)
        answer = io.BytesIO(json.dumps(OSM).encode())
        with mock.patch("importer.sources.urllib.request.urlopen", side_effect=[busy, busy, answer]) as urlopen, \
                mock.patch("importer.sources.time.sleep"):
            self.assertEqual(fetch_osm([43.9, -71.6, 44.0, -71.5]), OSM)
        urls = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertEqual(urls[0], urls[1])
        self.assertNotEqual(urls[1], urls[2])

    def test_all_map_servers_busy_gives_a_clear_error(self):
        busy = urllib.error.HTTPError("url", 504, "Gateway Timeout", None, None)
        with mock.patch("importer.sources.urllib.request.urlopen", side_effect=busy), \
                mock.patch("importer.sources.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "busy or unreachable"):
                fetch_osm([43.9, -71.6, 44.0, -71.5])

    def test_dropped_usgs_connection_is_retried(self):
        reset = ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
        answer = io.BytesIO(json.dumps({"value": "2605.3"}).encode())
        with mock.patch("importer.sources.urllib.request.urlopen", side_effect=[reset, answer]), \
                mock.patch("importer.sources.time.sleep"), mock.patch("builtins.print"):
            self.assertEqual(fetch_elevation_ft((43.9193, -71.5759)), 2605.3)

    def test_usgs_down_gives_a_clear_error(self):
        reset = ConnectionResetError(10054, "forcibly closed")
        with mock.patch("importer.sources.urllib.request.urlopen", side_effect=reset) as urlopen, \
                mock.patch("importer.sources.time.sleep"), mock.patch("builtins.print"):
            with self.assertRaisesRegex(RuntimeError, "Couldn't get the elevation"):
                fetch_elevation_ft((43.9193, -71.5759))
        self.assertEqual(urlopen.call_count, 6)   # the first try plus one per wait

    def test_open_meteo_meters_become_feet(self):
        self.assertEqual([round(ft) for ft in parse_open_meteo({"elevation": [794.0, 833.3]}, 2)], [2605, 2734])

    def test_open_meteo_wrong_count_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "1 elevations for 2 points"):
            parse_open_meteo({"elevation": [794.0]}, 2)

    def test_open_meteo_sends_all_points_in_one_request(self):
        points = [(43.9193, -71.5759), (43.9255, -71.5835)]
        answer = io.BytesIO(json.dumps({"elevation": [794.0, 833.3]}).encode())
        with mock.patch("importer.sources.urllib.request.urlopen", return_value=answer) as urlopen:
            self.assertEqual(len(fetch_open_meteo_ft(points)), 2)
        url = urlopen.call_args.args[0].full_url
        self.assertIn("latitude=43.919300%2C43.925500", url)
        self.assertIn("longitude=-71.575900%2C-71.583500", url)

    def test_open_meteo_saying_too_many_stops_at_once(self):
        error = urllib.error.HTTPError(OPEN_METEO_URL, 429, "Too Many Requests", {}, None)
        with mock.patch("importer.sources.urllib.request.urlopen", side_effect=error) as urlopen, \
                mock.patch("importer.sources.time.sleep") as sleep, mock.patch("importer.sources._open_meteo_last", [0.0]):
            with self.assertRaisesRegex(RateLimited, "10,000 a day"):
                fetch_open_meteo_ft([(44.0, -71.5)])
        self.assertEqual(urlopen.call_count, 1)                 # no retries, which would only count against us
        self.assertTrue(all(c.args[0] <= OPEN_METEO_INTERVAL_S for c in sleep.call_args_list))

    def test_cache_asks_only_for_missing_points_in_batches(self):
        batches = []

        def fetch(points):
            batches.append(len(points))
            return [2000.0] * len(points)

        points = [(44.0 + i / 10_000, -71.5) for i in range(250)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "elevations.json"
            cache = PointCache(path, fetch, batch_size=OPEN_METEO_BATCH)
            reports = []
            self.assertEqual(cache(points + points[:5], lambda done, total: reports.append((done, total))),
                             [2000.0] * 255)
            self.assertEqual(batches, [100, 100, 50])
            self.assertEqual(reports, [(0, 250), (100, 250), (200, 250), (250, 250)])
            self.assertEqual(PointCache(path, fetch)(points[:3]), [2000.0] * 3)   # read back from disk
        self.assertEqual(batches, [100, 100, 50])


class CommandTests(unittest.TestCase):
    def test_progress_and_credit_pass_through(self):
        asked = []

        def progress(what):
            asked.append(what)
            return what

        def recording(fetch):
            def call(points, progress=None):
                received.append(progress)
                return fetch(points)
            return call

        received = []
        data, _ = build_hike(LOOP_HIKE, OSM, recording(elevations), "Elevation from a test source.",
                             recording(land_cover), recording(no_tree_data), progress=progress)
        self.assertEqual(asked, ["elevations", "land cover", "tree height", "terrain around the trail"])
        self.assertEqual(received, ["elevations", "land cover", "tree height", "terrain around the trail"])
        self.assertIn("Elevation from a test source.", data["attribution"])

    def test_hike_list_is_written_even_when_nothing_was_built(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(cli, "OUTPUT_DIR", Path(folder) / "not-yet-made"):
            cli.write_index({"test-loop": LOOP_HIKE})
            self.assertEqual(json.loads((cli.OUTPUT_DIR / "index.json").read_text()), {"hikes": []})

    def test_hike_list_carries_what_the_page_compares_nearby_hikes_by(self):
        built = {"route": {"path": [[44.12341, -71.54321], [44.2, -71.5]], "profile": [[0, 1500], [4.36, 1500]],
                           "trails": ["Loop Trail"],
                           "segments": [{"gain_ft": 900, "length_mi": 2.0, "surface": "dirt"},
                                        {"gain_ft": 400, "length_mi": 0.34, "surface": "slab"},
                                        {"gain_ft": 0, "length_mi": 2.02, "surface": "scramble"}]}}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cli, "OUTPUT_DIR", Path(folder)):
            (Path(folder) / "test-loop.json").write_text(json.dumps(built))
            cli.write_index({"test-loop": LOOP_HIKE})
            entry = json.loads((Path(folder) / "index.json").read_text())["hikes"][0]
        self.assertEqual({k: entry[k] for k in ("trailhead", "miles", "climb_ft", "rock_mi", "first_trail")},
                         {"trailhead": [44.1234, -71.5432], "miles": 4.4, "climb_ft": 1300, "rock_mi": 2.4,
                          "first_trail": "Loop Trail"})

    def test_places_are_downloaded_once_with_a_short_try_or_skipped(self):
        hike = {**LOOP_HIKE, "waypoints": [{"near": [44.0, -71.5]}]}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cli, "CACHE_DIR", Path(folder)), \
                mock.patch.object(cli.sources, "fetch_overpass", return_value={"elements": []}) as fetch, \
                mock.patch("sys.stdout", io.StringIO()):
            self.assertIsNone(cli.load_food(hike, refresh=False, download=False))
            fetch.assert_not_called()
            self.assertEqual(cli.load_food(hike, refresh=False), {"elements": []})
            self.assertEqual(fetch.call_args.kwargs, {"attempts_per_server": 1, "timeout_s": cli.PLACES_TIMEOUT_S})
            self.assertEqual(cli.load_food(hike, refresh=True, download=False), {"elements": []})   # saved copy kept
            self.assertEqual(fetch.call_count, 1)

    def test_a_build_without_places_keeps_the_last_ones(self):
        hike = {**LOOP_HIKE, "sections": [{"name": "All", "surface": "trail", "above_treeline": False, "sun": "shade"}]}
        fetch = cli.Fetchers(mock.Mock(credit="Elevation from a test source."), mock.Mock(side_effect=elevations),
                             mock.Mock(side_effect=land_cover), mock.Mock(side_effect=no_tree_data))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cli, "OUTPUT_DIR", Path(folder)), \
                mock.patch.object(cli, "load_osm", return_value=OSM), mock.patch("sys.stdout", io.StringIO()):
            earlier = [{"name": "Near Café"}]
            (Path(folder) / f"{hike['id']}.json").write_text(json.dumps({"food": earlier}))
            with mock.patch.object(cli, "load_food", return_value=None):
                self.assertTrue(cli.build(hike, refresh=False, fetch=fetch))
            self.assertEqual(json.loads((Path(folder) / f"{hike['id']}.json").read_text())["food"], earlier)


class HikeDefinitionTests(unittest.TestCase):
    """Checks the real hike definitions for mistakes before anything is downloaded."""

    def test_definitions_are_consistent(self):
        path = Path(__file__).parents[1] / "importer" / "hikes.json"
        hikes = json.loads(path.read_text())["hikes"]
        self.assertEqual(len({h["id"] for h in hikes}), len(hikes))
        for hike in hikes:
            with self.subTest(hike=hike["id"]):
                south, west, north, east = hike["bbox"]
                self.assertLess(south, north)
                self.assertLess(west, east)
                self.assertIn(hike["kind"], ("summit", "water"))
                first, last = hike["waypoints"][0], hike["waypoints"][-1]
                self.assertIn("trail_end", first)
                # back to the trailhead it started from, on the same trail or another leaving the same lot
                self.assertIn("trail_end", last)
                self.assertEqual((first["label"], first["near"]), (last["label"], last["near"]))
                for w in hike["waypoints"]:
                    lat, lon = w["near"]
                    self.assertTrue(south <= lat <= north and west <= lon <= east, w["label"])
                    self.assertEqual(sum(k in w for k in ("trail_end", "peak", "water", "falls")), 1, w["label"])
                    if "trail_end" in w:
                        self.assertIn(w["trail_end"], hike["trails"])


if __name__ == "__main__":
    unittest.main()
