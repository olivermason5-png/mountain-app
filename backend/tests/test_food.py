"""Places to eat near a trailhead, from OpenStreetMap data shaped like Overpass's answers."""
import unittest

from importer.build import build_hike
from importer.food import food_query, nearby_food, weekly_hours

from tests.test_importer import CREDIT, LOOP_HIKE, NODES, OSM, elevations, not_needed

TRAILHEAD = NODES[1]
PLACES = [
    {"type": "node", "lat": 44.03, "lon": -71.5, "tags": {"amenity": "restaurant", "name": "Far Diner"}},
    {"type": "way", "center": {"lat": 44.01, "lon": -71.5},
     "tags": {"amenity": "cafe", "name": "Near Café", "opening_hours": "Mo-Su 07:00-15:00",
              "website": "https://example.org"}},
    {"type": "node", "lat": 44.02, "lon": -71.5,
     "tags": {"shop": "convenience", "name": "Big Chain Mart", "brand": "Big Chain", "brand:wikidata": "Q1"}},
    {"type": "node", "lat": 44.015, "lon": -71.5, "tags": {"amenity": "ice_cream", "name": "Creemee Stand"}},
    {"type": "node", "lat": 44.25, "lon": -71.5,
     "tags": {"amenity": "restaurant", "name": "Famous Pancakes", "wikidata": "Q2"}},
    {"type": "node", "lat": 44.26, "lon": -71.5,
     "tags": {"amenity": "fast_food", "name": "Famous Chain", "wikidata": "Q3", "brand": "Famous Chain"}},
    {"type": "node", "lat": 44.005, "lon": -71.5, "tags": {"amenity": "fast_food"}},          # no name
    {"type": "node", "lat": 44.004, "lon": -71.5, "tags": {"amenity": "bench", "name": "Bench"}},
    {"type": "node", "lat": 44.04, "lon": -71.5, "tags": {"craft": "brewery", "name": "Notch Brewing"}},
    {"type": "node", "lat": 44.045, "lon": -71.5,
     "tags": {"amenity": "restaurant", "microbrewery": "yes", "name": "Brewpub", "cuisine": "american"}},
    {"type": "node", "lat": 44.05, "lon": -71.5, "tags": {"amenity": "bar", "name": "Trail Bar"}},
]


class PlacesTests(unittest.TestCase):
    def setUp(self):
        self.places = {p["name"]: p for p in nearby_food(PLACES, TRAILHEAD)}

    def test_nearby_first_then_local_landmarks_further_out(self):
        self.assertEqual(list(self.places),
                         ["Near Café", "Creemee Stand", "Big Chain Mart", "Far Diner", "Notch Brewing", "Brewpub",
                          "Trail Bar", "Famous Pancakes"])

    def test_kind_choice_local_and_landmark(self):
        cafe, mart, pancakes = self.places["Near Café"], self.places["Big Chain Mart"], self.places["Famous Pancakes"]
        self.assertEqual((cafe["kind"], cafe["choice"], cafe["local"]), ("Café", "coffee", True))
        self.assertEqual((self.places["Creemee Stand"]["kind"], self.places["Creemee Stand"]["choice"]),
                         ("Ice cream", "sweet"))
        self.assertFalse(mart["local"])
        self.assertTrue(pancakes["landmark"] and pancakes["far"])
        self.assertFalse(cafe["far"])
        self.assertFalse(cafe["landmark"])

    def test_breweries_brewpubs_and_bars_are_for_a_beer(self):
        for name, kind in (("Notch Brewing", "Brewery"), ("Brewpub", "Brewpub"), ("Trail Bar", "Bar")):
            self.assertEqual((self.places[name]["kind"], self.places[name]["choice"]), (kind, "beer"), name)
        self.assertEqual(self.places["Brewpub"]["cuisine"], "american")

    def test_distance_drive_time_and_hours(self):
        cafe = self.places["Near Café"]
        self.assertEqual(cafe["distance_mi"], 0.7)                        # 0.01° of latitude
        self.assertEqual(cafe["drive_min"], round(0.691 * 1.3 / 35 * 60))
        self.assertEqual(cafe["hours"]["Sa"], [["07:00", "15:00"]])
        self.assertEqual((cafe["hours_text"], cafe["website"]), ("Mo-Su 07:00-15:00", "https://example.org"))
        self.assertIsNone(self.places["Far Diner"]["hours"])

    def test_query_looks_nearby_and_further_for_landmarks(self):
        query = food_query((44.0, -71.5))
        self.assertIn("(around:15000,44.00000,-71.50000)", query)
        self.assertIn('["wikidata"](around:40000,44.00000,-71.50000)', query)
        self.assertIn('["craft"~"^(brewery)$"]', query)
        self.assertIn("pub|bar|biergarten|ice_cream|cafe|restaurant|fast_food", query)
        self.assertIn("bakery|convenience", query)
        self.assertTrue(query.endswith("out center tags;"))

    def test_built_hike_carries_the_places(self):
        hike = {**LOOP_HIKE, "sections": [{"name": "All", "surface": "trail", "above_treeline": False, "sun": "shade"}]}
        data, _ = build_hike(hike, OSM, elevations, CREDIT, not_needed, not_needed, food={"elements": PLACES})
        self.assertEqual(data["food"][0]["name"], "Near Café")
        without, _ = build_hike(hike, OSM, elevations, CREDIT, not_needed, not_needed)
        self.assertNotIn("food", without)


class OpeningHoursTests(unittest.TestCase):
    def test_common_forms(self):
        hours = weekly_hours("Mo-Fr 07:00-15:00; Sa,Su 08:00-14:00")
        self.assertEqual((hours["We"], hours["Su"]), ([["07:00", "15:00"]], [["08:00", "14:00"]]))
        self.assertEqual(weekly_hours("24/7")["Tu"], [["00:00", "24:00"]])
        self.assertEqual(weekly_hours("11:00-14:00, 17:00-21:00")["Fr"], [["11:00", "14:00"], ["17:00", "21:00"]])

    def test_later_rules_replace_earlier_days(self):
        hours = weekly_hours("Mo-Su 06:00-21:00; Tu off")
        self.assertEqual((hours["Tu"], hours["We"]), ([], [["06:00", "21:00"]]))

    def test_wrapping_days_and_hours_past_midnight(self):
        hours = weekly_hours("Fr-Su 17:00-01:00")
        self.assertEqual(hours["Fr"], [["17:00", "24:00"]])
        self.assertEqual(hours["Mo"], [["00:00", "01:00"]])   # Sunday night runs into Monday
        self.assertEqual(hours["Th"], [])
        self.assertEqual(weekly_hours("Mo 08:00-00:00")["Mo"], [["08:00", "24:00"]])

    def test_holiday_rules_are_left_out(self):
        self.assertEqual(weekly_hours("Mo-Su 08:00-20:00; PH off")["Mo"], [["08:00", "20:00"]])

    def test_anything_else_is_unknown(self):
        for text in (None, "", "Jun-Sep: Mo-Su 10:00-20:00", "sunrise-sunset", "Mo-Fr 7am-3pm",
                     'Mo-Fr 08:00-17:00 "call ahead"', "Mo-Fr 25:00-26:00"):
            self.assertIsNone(weekly_hours(text), text)


if __name__ == "__main__":
    unittest.main()
