"""Tests for which way the ground faces along a route."""
import unittest

from importer.aspect import around, facing, facings, section_facing
from importer.build import build_hike

from tests.test_importer import LOOP_HIKE, OSM, elevations, land_cover, no_tree_data


class FacingTests(unittest.TestCase):
    def test_the_ground_faces_the_way_it_falls_away(self):
        # elevations at the trail, then 150 m north and east of it: 50 ft over 150 m is a 10% grade
        self.assertEqual(facing(2050, 2000, 2050), "north")
        self.assertEqual(facing(2050, 2100, 2050), "south")
        self.assertEqual(facing(2050, 2050, 2000), "east")
        self.assertEqual(facing(2050, 2050, 2100), "west")
        self.assertEqual(facing(2050, 2000, 2060), "north")   # mostly north, a little west

    def test_nearly_flat_ground_faces_no_way(self):
        self.assertIsNone(facing(2000, 2010, 2005))            # about a 2% grade

    def test_the_points_around_are_150_m_north_and_east(self):
        north, east = around((44.0, -71.5))
        self.assertAlmostEqual((north[0] - 44.0) * 111_320, 150, places=0)
        self.assertAlmostEqual((east[1] + 71.5) * 111_320 * 0.71934, 150, places=0)   # cos(44°)
        self.assertEqual((north[1], east[0]), (-71.5, 44.0))

    def test_every_other_point_is_read(self):
        points = [(44.0 + i / 1000, -71.5) for i in range(5)]
        asked = []

        def terrain(pts, progress=None):
            asked.extend(pts)
            return [2100.0, 2000.0] * (len(pts) // 2)   # higher to the north, level to the east

        faces = facings(points, [2000.0] * 5, terrain)
        self.assertEqual(faces, {0: "south", 2: "south", 4: "south"})
        self.assertEqual(len(asked), 6)   # north and east of three points

    def test_a_section_faces_the_way_most_of_it_does(self):
        self.assertEqual(section_facing(["north", "north", None, "east"]), "north")
        self.assertIsNone(section_facing(["north", "east", "south", None]))
        self.assertIsNone(section_facing([None, None]))
        self.assertIsNone(section_facing([]))

    def test_built_sections_say_which_way_they_face(self):
        # the simulated terrain rises to the north, so every slope falls away to the south
        data, _ = build_hike(LOOP_HIKE, OSM, elevations, "Simulated elevation.", land_cover, no_tree_data)
        self.assertEqual({s["facing"] for s in data["route"]["segments"]}, {"south"})

    def test_terrain_that_cant_be_read_doesnt_stop_the_build(self):
        calls = []

        def route_only(points, progress=None):
            calls.append(len(points))
            if len(calls) > 1:   # the first call is the route itself; the next is the terrain beside it
                raise RuntimeError("Open-Meteo has had enough requests from this computer for now")
            return elevations(points)

        data, notes = build_hike(LOOP_HIKE, OSM, route_only, "Simulated elevation.", land_cover, no_tree_data)
        self.assertEqual({s["facing"] for s in data["route"]["segments"]}, {None})
        self.assertTrue(any(n.startswith("Built without which way the slopes face: Open-Meteo") for n in notes))


if __name__ == "__main__":
    unittest.main()
