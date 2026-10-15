"""Weather tests on data shaped like the National Weather Service and Open-Meteo responses."""
import unittest
from datetime import datetime, timedelta
from unittest import mock

from app import service, weather
from app.weather import (
    TRAIL_TZ, build_days, build_forecast, build_history, build_periods, build_uv, expand_hourly,
    freezing_level_ft, high_point, parse_duration, sun_elevation_deg,
)

NOW = datetime(2026, 10, 13, 9, 30, tzinfo=TRAIL_TZ)


def layer(unit, *values):
    """A grid layer: each value is (UTC start hour on Oct 13, hours covered, value)."""
    out = {"values": [{"validTime": f"2026-10-13T{h:02d}:00:00+00:00/PT{span}H", "value": v}
                      for h, span, v in values]}
    if unit:
        out["uom"] = unit
    return out


GRID = {"properties": {
    "updateTime": "2026-10-13T12:05:00+00:00",
    "elevation": {"unitCode": "wmoUnit:m", "value": 762.0},          # 2,500 ft
    "temperature": layer("wmoUnit:degC", (12, 2, 5.0), (14, 3, 10.0)),
    "windSpeed": layer("wmoUnit:km_h-1", (12, 5, 16.09344)),         # 10 mph
    "windGust": layer("wmoUnit:km_h-1", (12, 5, 32.18688)),          # 20 mph
    "probabilityOfPrecipitation": layer("wmoUnit:percent", (12, 2, 10), (14, 3, 60)),
    "probabilityOfThunder": layer("wmoUnit:percent", (12, 5, 0)),
    "skyCover": layer("wmoUnit:percent", (12, 2, 40), (14, 3, 100)),
    "dewpoint": layer("wmoUnit:degC", (12, 5, 10.0)),                  # 50°F
    "visibility": layer("wmoUnit:m", (12, 5, 16093.44)),             # 10 miles
    "weather": layer(None, (12, 2, [{"weather": "rain_showers"}]), (14, 3, [{"weather": "freezing_rain"}])),
}}

OPEN_METEO = {
    "elevation": 762.0,
    "hourly": {
        "time": [(NOW.replace(minute=0) - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(50, -1, -1)],
        "precipitation": [0.0] * 51,
        "temperature_2m": [50.0] * 51,
        "uv_index": [0.0] * 48 + [1.5, 3.0, 4.5],
    },
    "daily": {
        "time": ["2026-10-11", "2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15"],
        "sunrise": ["2026-10-11T07:00", "2026-10-12T07:01", "2026-10-13T07:02", "2026-10-14T07:03", "2026-10-15T07:04"],
        "sunset": ["2026-10-11T18:12", "2026-10-12T18:10", "2026-10-13T18:09", "2026-10-14T18:07", "2026-10-15T18:05"],
    },
}

NWS_FORECAST = {"properties": {"periods": [
    {"name": "Today", "isDaytime": True, "temperature": 52, "temperatureUnit": "F", "windSpeed": "5 to 10 mph",
     "windDirection": "NW", "shortForecast": "Mostly Sunny", "probabilityOfPrecipitation": {"value": 10}},
    {"name": "Tonight", "isDaytime": False, "temperature": 31, "temperatureUnit": "F", "windSpeed": "5 mph",
     "windDirection": "W", "shortForecast": "Clear", "probabilityOfPrecipitation": {"value": None}},
]}}


class ParsingTests(unittest.TestCase):
    def test_durations(self):
        self.assertEqual(parse_duration("PT1H"), timedelta(hours=1))
        self.assertEqual(parse_duration("P1DT6H"), timedelta(hours=30))
        with self.assertRaises(ValueError):
            parse_duration("PT")

    def test_spans_expand_to_hours_with_unit_conversion(self):
        temps = expand_hourly(GRID["properties"]["temperature"])
        self.assertEqual(len(temps), 5)
        self.assertAlmostEqual(temps[datetime.fromisoformat("2026-10-13T13:00:00+00:00")], 41.0)
        self.assertAlmostEqual(temps[datetime.fromisoformat("2026-10-13T16:00:00+00:00")], 50.0)

    def test_unknown_unit_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unexpected unit"):
            expand_hourly(layer("wmoUnit:furlongs", (12, 1, 1)))

    def test_freezing_level_uses_engine_lapse_rate(self):
        self.assertEqual(freezing_level_ft(39.0, 2500), 4500)   # 7°F above freezing, 3.5°F per 1,000 ft


POINT = (44.0, -71.5)


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.forecast = build_forecast(GRID, NOW, POINT, build_uv(OPEN_METEO))

    def test_hours_start_at_the_current_hour_in_trail_time(self):
        starts = [h["start"] for h in self.forecast["hours"]]
        self.assertEqual(starts[0], "2026-10-13T09:00:00-04:00")   # 13:00 UTC
        self.assertEqual(len(starts), 4)                            # 12:00 UTC already over
        self.assertEqual(self.forecast["issued_at"], "2026-10-13T08:05:00-04:00")

    def test_values_are_converted(self):
        first, later = self.forecast["hours"][0], self.forecast["hours"][1]
        self.assertEqual((first["temp_f"], first["wind_mph"], first["gust_mph"]), (41.0, 10.0, 20.0))
        self.assertEqual((first["ref_elev_ft"], first["visibility_mi"]), (2500, 10.0))
        self.assertEqual(first["precip_prob"], 0.1)
        self.assertFalse(first["freezing_rain"])
        self.assertEqual(later["precip_prob"], 0.6)
        self.assertTrue(later["freezing_rain"])

    def test_heat_and_sun_values_for_each_hour(self):
        first, later = self.forecast["hours"][0], self.forecast["hours"][1]
        self.assertEqual((first["dewpoint_f"], first["sky_cover"], later["sky_cover"]), (50.0, 0.4, 1.0))
        self.assertEqual(first["uv_index"], 4.5)        # Open-Meteo's 9:00 hour
        self.assertIsNone(later["uv_index"])            # past the end of Open-Meteo's data here
        self.assertAlmostEqual(first["sun_elevation_deg"],
                               sun_elevation_deg(*POINT, NOW.replace(minute=30)), places=1)

    def test_sun_elevation(self):
        # equinox noon on the equator at Greenwich: sun nearly overhead
        self.assertGreater(sun_elevation_deg(0, 0, datetime.fromisoformat("2026-03-20T12:07:00+00:00")), 89)
        # summer solstice, solar noon in Boston: 90 - 42.36 + 23.44 = 71.1
        self.assertAlmostEqual(sun_elevation_deg(42.36, -71.06, datetime.fromisoformat("2026-06-21T12:42:00-04:00")),
                               71.1, delta=0.3)
        self.assertLess(sun_elevation_deg(42.36, -71.06, datetime.fromisoformat("2026-06-21T00:00:00-04:00")), 0)

    def test_wrong_elevation_unit_is_rejected(self):
        grid = {"properties": {**GRID["properties"], "elevation": {"unitCode": "wmoUnit:ft", "value": 2500}}}
        with self.assertRaisesRegex(ValueError, "elevation unit"):
            build_forecast(grid, NOW, POINT, {})

    def test_forecast_is_valid_engine_input(self):
        hike = {"id": "x", "name": "X", "closed": False, "radar_gap": False, "segments": [
            {"id": "s1", "name": "Up", "length_mi": 1.0, "gain_ft": 500, "elev_low_ft": 2000,
             "elev_high_ft": 2500, "surface": "slab", "above_treeline": True}]}
        history = build_history(OPEN_METEO, NOW)
        result = service.assess_trip({
            "now": NOW, "route": hike, "history": history, "reports": [], "alerts": [],
            "forecast": {**self.forecast, "issued_at": datetime.fromisoformat(self.forecast["issued_at"]),
                         "hours": [{**h, "start": datetime.fromisoformat(h["start"])} for h in self.forecast["hours"]]},
            "trip": {"start": NOW.replace(hour=10, minute=0), "sunset": NOW.replace(hour=18, minute=9),
                     "activity": "hike", "tread": "good", "traction": "none", "pace_factor": 1.0},
        })
        self.assertEqual(result["level"], "NOT_RECOMMENDED")   # freezing rain on open slabs, no traction
        self.assertEqual(result["segments"][0]["ground"], "ICE")


class HistoryAndDaysTests(unittest.TestCase):
    def test_dry_history(self):
        history = build_history(OPEN_METEO, NOW)
        self.assertEqual((history["precip_48h_in"], history["min_temp_since_precip_f"]), (0.0, 50.0))
        self.assertEqual(history["ref_elev_ft"], 2500)

    def test_coldest_since_the_last_wet_hour(self):
        om = {**OPEN_METEO, "hourly": {**OPEN_METEO["hourly"],
                                       "precipitation": [0.0] * 40 + [0.3] + [0.0] * 10,
                                       "temperature_2m": [20.0] * 40 + [40.0] + [33.0] * 10}}
        history = build_history(om, NOW)
        self.assertEqual(history["precip_48h_in"], 0.3)
        self.assertEqual(history["min_temp_since_precip_f"], 33.0)   # the 20°F hours came before the rain

    def test_day_labels_and_sunsets(self):
        days = build_days(OPEN_METEO, NOW)
        self.assertEqual([d["label"] for d in days], ["Today", "Tomorrow", "Thursday"])
        self.assertEqual(days[0]["sunset"], "2026-10-13T18:09:00-04:00")
        self.assertEqual(days[0]["sunrise"], "2026-10-13T07:02:00-04:00")

    def test_daylight_saving_offset_follows_the_date(self):
        om = {**OPEN_METEO, "daily": {"time": ["2026-11-02"], "sunrise": ["2026-11-02T06:28"], "sunset": ["2026-11-02T16:37"]}}
        self.assertEqual(build_days(om, datetime(2026, 11, 2, 8, tzinfo=TRAIL_TZ))[0]["sunset"],
                         "2026-11-02T16:37:00-05:00")

    def test_periods(self):
        periods = build_periods(NWS_FORECAST)
        self.assertEqual([p["name"] for p in periods], ["Today", "Tonight"])
        self.assertEqual(periods[0]["wind"], "5 to 10 mph NW")
        self.assertEqual(periods[1]["precip_pct"], 0)


class HikeWeatherTests(unittest.TestCase):
    HIKE = {"id": "test-hike", "route": {"profile": [[0, 1000], [0.5, 2500], [1.0, 1000]],
                                         "path": [[44.0, -71.5], [44.01, -71.51], [44.0, -71.5]]}}

    def test_queries_the_high_point(self):
        self.assertEqual(high_point(self.HIKE), (44.01, -71.51))

    def test_fetches_once_then_reuses_for_an_hour(self):
        answers = {"points": {"properties": {"forecastGridData": "grid", "forecast": "periods"}},
                   "grid": GRID, "periods": NWS_FORECAST}

        def fake_get(url):
            return OPEN_METEO if "open-meteo" in url else answers["points" if "points" in url else url]

        weather._cache.clear()
        with mock.patch.object(weather, "get_json", side_effect=fake_get) as get:
            first = weather.hike_weather(self.HIKE, NOW)
            second = weather.hike_weather(self.HIKE, NOW + timedelta(minutes=5))
        self.assertEqual(get.call_count, 4)
        self.assertEqual(first["forecast"], second["forecast"])
        self.assertEqual(second["now"], "2026-10-13T09:35:00-04:00")
        self.assertEqual((first["sky"], first["wind_dir"]), ("Mostly Sunny", "NW"))
        weather._cache.clear()


if __name__ == "__main__":
    unittest.main()
