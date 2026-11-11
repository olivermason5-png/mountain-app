import json
import tempfile
import unittest
from datetime import date, datetime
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


class PlainReasonTests(unittest.TestCase):
    def reason(self, code, message):
        return widget.plain_reason({"code": code, "message": message})

    def test_the_typical_outing_carries_microspikes_from_october_through_may(self):
        self.assertEqual(widget.typical_traction(date(2026, 11, 14)), "microspikes")
        self.assertEqual(widget.typical_traction(date(2026, 5, 30)), "microspikes")
        self.assertEqual(widget.typical_traction(date(2026, 7, 4)), "none")

    def test_reasons_read_like_advice(self):
        self.assertEqual(self.reason("FOOTING", "Wet surfaces likely on open rock (tread: good, traction: none)."),
                         "Wet rock up high: wear boots with good tread and take the slabs slow.")
        self.assertEqual(self.reason("FOOTING", "Ice likely on the trail (tread: good, traction: none)."),
                         "Ice likely on the trail: bring microspikes and take it slow.")
        self.assertEqual(self.reason("FOOTING", "Snow likely on open rock (tread: good, traction: none)."),
                         "Snow on the open rock up high: bring microspikes and warm layers.")
        self.assertEqual(self.reason("DAYLIGHT", "Estimated finish 3:33 PM is less than 60 minutes before sunset (4:28 PM)."),
                         "You'd finish within an hour of sunset (4:28 PM): start earlier, and pack a headlamp.")
        self.assertEqual(self.reason("DAYLIGHT", "Estimated finish 5:10 PM is after sunset (4:28 PM)."),
                         "You'd finish after dark (sunset 4:28 PM): start earlier or pick a shorter hike.")
        self.assertEqual(self.reason("COLD", "Feels-like temperature near -4°F at 4,170 ft."),
                         "Feels like -4°F up high: warm layers, a hat and mittens.")
        self.assertEqual(self.reason("WIND", "Wind 28 mph, gusts 47 mph above treeline around 1:00 PM."),
                         "Gusts to 47 mph above treeline around 1:00 PM: dress for the wind, or turn back at treeline.")
        self.assertEqual(self.reason("CLOSED", "This route is officially closed."), "The trail is closed for now.")
        self.assertEqual(self.reason("ALERT", "National Weather Service Wind Advisory in effect."),
                         "National Weather Service Wind Advisory in effect.")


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
        self.assertEqual(rating["when"], "Today, starting 9:30 AM, with microspikes")   # October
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
