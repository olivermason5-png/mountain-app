"""Tests for the live stream gauge readings paired with swim spots."""
import json
import tempfile
import unittest
from pathlib import Path

from app import gauges


def feature(code, value, when):
    return {"properties": {"parameter_code": code, "value": value, "time": when, "monitoring_location_id": "USGS-01"}}


class GaugeTests(unittest.TestCase):
    def setUp(self):
        gauges._cache.clear()
        self.folder = tempfile.TemporaryDirectory()
        self.spots = Path(self.folder.name) / "swim-spots.json"
        self.spots.write_text(json.dumps({"hike": [{"spot": {}}, {"spot": {}, "gauge": {"id": "USGS-01"}}]}))

    def tearDown(self):
        self.folder.cleanup()

    def test_reads_flow_and_converts_temperature(self):
        result = gauges.reading({"features": [
            feature("00065", "3.1", "2026-10-15T14:00:00Z"),          # gage height: not used
            feature("00060", "412", "2026-10-15T14:00:00+00:00"),
            feature("00010", "11.5", "2026-10-15T13:45:00Z")]})
        self.assertEqual(result["flow_cfs"], 412.0)
        self.assertEqual(result["water_temp_f"], 52.7)
        self.assertEqual(result["observed_at"], "2026-10-15T13:45:00+00:00")   # the older of the two

    def test_missing_or_bad_values_are_left_out(self):
        result = gauges.reading({"features": [feature("00060", None, "2026-10-15T14:00:00Z"),
                                              feature("00010", "8", "not a time")]})
        self.assertEqual(result, {"observed_at": None, "flow_cfs": None, "water_temp_f": None})

    def test_only_gauges_used_by_a_swim_spot(self):
        with self.assertRaises(KeyError):
            gauges.latest("USGS-99", get=lambda _: {}, spots_file=self.spots)

    def test_readings_are_cached_for_half_an_hour(self):
        calls = []
        def get(gauge_id):
            calls.append(gauge_id)
            return {"features": [feature("00060", "100", "2026-10-15T14:00:00Z")]}
        clock = [1000.0]
        for t in (1000.0, 2000.0, 1000.0 + gauges.CACHE_S + 1):
            clock[0] = t
            self.assertEqual(gauges.latest("USGS-01", now=lambda: clock[0], get=get, spots_file=self.spots)["flow_cfs"], 100.0)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
