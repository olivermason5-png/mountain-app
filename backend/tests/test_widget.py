import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from app import weather, widget
from importer.build import build_hike
from tests.test_importer import LOOP_HIKE, OSM, elevations, land_cover, no_tree_data
from tests.test_weather import GRID, NOW, NWS_FORECAST, OPEN_METEO

DAYS = [{"date": "2026-10-13", "label": "Today", "sunset": "2026-10-13T18:09:00-04:00"},
        {"date": "2026-10-14", "label": "Tomorrow", "sunset": "2026-10-14T18:07:00-04:00"}]


def at(hhmm):
    return NOW.replace(hour=int(hhmm[:2]), minute=int(hhmm[3:]))


class PlanTests(unittest.TestCase):
    def test_hike_ids_are_plain_unique_and_at_most_four(self):
        self.assertEqual(widget.hike_ids(" Cannon, cannon,../x,welch-dickey,a,b,c"), ["cannon", "welch-dickey", "a", "b"])
        self.assertEqual(widget.hike_ids(None), [])

    def test_start_is_8_am_or_the_next_quarter_hour_then_tomorrow(self):
        self.assertEqual(widget.plan_start(DAYS, at("06:40")), (DAYS[0], "08:00"))
        self.assertEqual(widget.plan_start(DAYS, at("09:07")), (DAYS[0], "09:15"))
        self.assertEqual(widget.plan_start(DAYS, at("11:00")), (DAYS[0], "11:00"))
        self.assertEqual(widget.plan_start(DAYS, at("11:20")), (DAYS[1], "08:00"))
        self.assertIsNone(widget.plan_start(DAYS[:1], at("15:00")))


class PageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.dir = Path(self.folder.name)
        data, _ = build_hike(LOOP_HIKE, OSM, elevations, "Simulated elevation.", land_cover, no_tree_data)
        (self.dir / "test-loop.json").write_text(json.dumps(data))
        weather._cache.clear()
        weather._open_meteo.clear()

    def tearDown(self):
        self.folder.cleanup()
        weather._cache.clear()

    def fake_get(self, url):
        if "open-meteo" in url:
            return OPEN_METEO
        if "points" in url:
            return {"properties": {"forecastGridData": "grid", "forecast": "periods"}}
        return {"grid": GRID, "periods": NWS_FORECAST}[url]

    def test_built_hikes_are_rated_and_link_to_their_pages(self):
        with mock.patch.object(weather, "get_json", side_effect=self.fake_get):
            rows = widget.rated_hikes(self.dir, ["test-loop", "not-built"], NOW)
        self.assertEqual([r["id"] for r in rows], ["test-loop"])
        rating = rows[0]["rating"]
        self.assertIn(rating["level"], widget.LEVEL_LABELS)
        self.assertEqual(rating["when"], "Today, starting 9:30 AM")
        html = widget.page(rows)
        self.assertIn("/?hike=test-loop", html)
        self.assertIn(widget.LEVEL_LABELS[rating["level"]], html)

    def test_a_hike_without_live_weather_still_shows_and_links(self):
        with mock.patch.object(weather, "get_json", side_effect=RuntimeError("weather service down")):
            rows = widget.rated_hikes(self.dir, ["test-loop"], NOW)
        self.assertIsNone(rows[0]["rating"])
        self.assertIn("unavailable right now", widget.page(rows))

    def test_names_are_escaped(self):
        html = widget.page([{"id": "x", "name": "<b>Peak</b>", "rating": None}])
        self.assertIn("&lt;b&gt;Peak&lt;/b&gt;", html)
        self.assertNotIn("<b>Peak", html)

    def test_nothing_built_says_so(self):
        self.assertIn("No hikes to show", widget.page([]))


if __name__ == "__main__":
    unittest.main()
