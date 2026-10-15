"""Tests for finding swim spots near a hike and pairing them with river gauges."""
import unittest

from importer import swims

TRAILHEAD = (43.9042, -71.5888)
MAD_RIVER = {"type": "way", "id": 1, "tags": {"waterway": "river", "name": "Mad River"},
             "geometry": [{"lat": 43.87, "lon": -71.61}, {"lat": 43.89, "lon": -71.59}]}


def spot(id_, lat, lon, **tags):
    return {"type": "node", "id": id_, "lat": lat, "lon": lon, "tags": tags}


class FindTests(unittest.TestCase):
    def test_river_and_lake_spots(self):
        found = swims.found_spots([
            MAD_RIVER,
            spot(2, 43.8801, -71.5998, leisure="swimming_area"),                 # on the river, unnamed
            spot(3, 43.95, -71.55, leisure="bathing_place", name="Pond Beach"),  # away from rivers
        ], TRAILHEAD)
        by_name = {s["spot"]["name"]: s for s in found}
        self.assertEqual(by_name["Swimming hole on the Mad River"]["spot"]["kind"], "river")
        self.assertEqual(by_name["Swimming hole on the Mad River"]["river"], "Mad River")
        self.assertEqual(by_name["Pond Beach"]["spot"]["kind"], "lake")
        self.assertIsNone(by_name["Pond Beach"]["river"])
        self.assertTrue(all(s["checked"] is False and "Not checked by us" in s["details"] for s in found))

    def test_private_unnamed_and_repeated_spots_are_left_out(self):
        found = swims.found_spots([
            spot(2, 43.95, -71.55, leisure="swimming_area"),                        # unnamed, not on a river
            spot(3, 43.95, -71.55, leisure="swimming_area", name="Club", access="private"),
            spot(4, 43.91, -71.58, leisure="swimming_area", name="Town Beach"),
            spot(5, 43.92, -71.58, natural="beach", name="Town Beach"),
        ], TRAILHEAD)
        self.assertEqual([s["spot"]["name"] for s in found], ["Town Beach"])

    def test_closest_first_and_limited(self):
        found = swims.found_spots([spot(i, 43.9 + i / 100, -71.59, leisure="swimming_area", name=f"Spot {i}")
                                   for i in range(1, 7)], TRAILHEAD, limit=3)
        self.assertEqual([s["spot"]["name"] for s in found], ["Spot 1", "Spot 2", "Spot 3"])


class GaugeTests(unittest.TestCase):
    GAUGES = [{"id": "USGS-A", "name": "MAD RIVER NEAR CAMPTON, NH", "location": [43.86, -71.64]},
              {"id": "USGS-B", "name": "PEMIGEWASSET RIVER AT WOODSTOCK, NH", "location": [43.88, -71.61]},
              {"id": "USGS-C", "name": "MAD RIVER AT FAR AWAY, NH", "location": [44.9, -71.6]}]

    def test_pairs_the_closest_gauge_on_the_same_river(self):
        river_spot = {"river": "Mad River", "location": [43.88, -71.61]}
        self.assertEqual(swims.pick_gauge(river_spot, self.GAUGES)["id"], "USGS-A")

    def test_no_gauge_rather_than_another_rivers(self):
        self.assertIsNone(swims.pick_gauge({"river": "Swift River", "location": [43.88, -71.61]}, self.GAUGES))
        self.assertIsNone(swims.pick_gauge({"river": None, "location": [43.88, -71.61]}, self.GAUGES))

    def test_same_river_needs_the_whole_name(self):
        self.assertTrue(swims.same_river("Mad River", "MAD RIVER NEAR CAMPTON, NH"))
        self.assertFalse(swims.same_river("Mad River", "MADISON BROOK AT X, NH"))
        self.assertFalse(swims.same_river("Swift River", "SWIFT RIVERLET NEAR Y"))

    def test_monthly_medians_need_enough_days(self):
        daily = [(f"2020-07-{d:02d}", float(d)) for d in range(1, 32)] * 3 + [("2020-08-01", 50.0)]
        self.assertEqual(swims.monthly_medians(daily), {"7": 16.0})


class MergeTests(unittest.TestCase):
    def test_hand_added_spots_stay_and_nearby_found_ones_are_dropped(self):
        by_hand = {"spot": {"name": "The Eddy"}, "location": [43.8804, -71.6002]}
        old_found = {"spot": {"name": "Old"}, "location": [44.0, -71.0], "checked": False}
        near = {"spot": {"name": "Near"}, "location": [43.8806, -71.6004], "checked": False}
        far = {"spot": {"name": "Far"}, "location": [43.95, -71.55], "checked": False}
        merged = swims.merge([by_hand, old_found], [near, far])
        self.assertEqual([s["spot"]["name"] for s in merged], ["The Eddy", "Far"])
        self.assertTrue(merged[0]["checked"])


if __name__ == "__main__":
    unittest.main()
