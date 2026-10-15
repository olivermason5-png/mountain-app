"""Tests for finding rail trails near a hike."""
import unittest

from importer import railtrails

TRAILHEAD = (44.30, -71.77)


def way(id_, name, lat0, lon0, lat1, lon1, **tags):
    steps = 10
    return {"type": "way", "id": id_, "tags": {"name": name, "highway": "path", **tags},
            "geometry": [{"lat": lat0 + (lat1 - lat0) * i / steps, "lon": lon0 + (lon1 - lon0) * i / steps} for i in range(steps + 1)]}


class RailTrailTests(unittest.TestCase):
    def test_pieces_with_one_name_are_one_trail(self):
        found = railtrails.trails_near([
            way(1, "Ammonoosuc Recreational Trail", 44.31, -71.80, 44.31, -71.85, surface="gravel", bicycle="yes"),
            way(2, "Ammonoosuc  Recreational Trail", 44.31, -71.85, 44.31, -71.90, surface="compacted", snowmobile="yes"),
        ], TRAILHEAD)
        self.assertEqual(len(found), 1)
        trail = found[0]
        self.assertEqual(trail["name"], "Ammonoosuc Recreational Trail")
        self.assertAlmostEqual(trail["length_mi"], 4.9, delta=0.1)   # 0.1 degree of longitude at 44.3 N is about 8 km
        self.assertEqual(trail["surface"], "gravel")
        self.assertTrue(trail["bicycles"])
        self.assertEqual(trail["shared_with"], ["snowmobiles"])
        self.assertEqual(trail["access"], [44.31, -71.8])
        self.assertTrue(trail["source"].endswith("/way/1"))

    def test_short_pieces_are_left_out_and_nearest_come_first(self):
        found = railtrails.trails_near([
            way(1, "Stub Rail Trail", 44.30, -71.78, 44.30, -71.79),                     # under 2 miles
            way(2, "Far Rail Trail", 44.60, -71.70, 44.60, -71.80, atv="yes"),
            way(3, "Near Rail Trail", 44.33, -71.70, 44.33, -71.80, bicycle="no"),
        ], TRAILHEAD)
        self.assertEqual([t["name"] for t in found], ["Near Rail Trail", "Far Rail Trail"])
        self.assertTrue(all(t["rail_trail"] for t in found))
        self.assertFalse(found[0]["bicycles"])
        self.assertIsNone(found[1]["bicycles"])
        self.assertEqual(found[1]["shared_with"], ["ATVs"])
        self.assertLess(found[0]["drive_min"], found[1]["drive_min"])

    def test_rail_trails_come_before_old_railroad_grades(self):
        found = railtrails.trails_near([
            way(1, "Ethan Pond Trail", 44.31, -71.78, 44.31, -71.83, railway="abandoned"),
            way(2, "Presidential Rail Trail", 44.45, -71.70, 44.45, -71.80),
        ], TRAILHEAD)
        self.assertEqual([(t["name"], t["rail_trail"]) for t in found],
                         [("Presidential Rail Trail", True), ("Ethan Pond Trail", False)])

    def test_query_finds_named_rail_trails_and_old_railways(self):
        query = railtrails.rail_query(TRAILHEAD)
        self.assertIn('"railway"="abandoned"', query)
        self.assertIn("recreational trail", query)
        self.assertIn("around:40000,44.30000,-71.77000", query)


if __name__ == "__main__":
    unittest.main()
