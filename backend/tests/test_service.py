"""Service-layer tests. These need only the standard library.

The service receives the output of the schemas' model_dump(), in which
datetimes are already parsed, so as_model_dump() parses them the same way.
"""
import json
import unittest
from datetime import datetime
from pathlib import Path

from app import service

FIXTURES = Path(__file__).parent / "fixtures"
DATETIME_KEYS = {"now", "issued_at", "start", "sunset", "observed_at", "last_tested_at", "arrive"}


def as_model_dump(value):
    if isinstance(value, dict):
        return {k: (datetime.fromisoformat(v) if k in DATETIME_KEYS and isinstance(v, str)
                    else as_model_dump(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [as_model_dump(v) for v in value]
    return value


def load(name):
    return as_model_dump(json.loads((FIXTURES / name).read_text()))


class TripServiceTests(unittest.TestCase):
    def test_example_trip_is_favorable(self):
        result = service.assess_trip(load("trip_request.json"))
        self.assertEqual(result["level"], "FAVORABLE")
        self.assertEqual(result["confidence"], "HIGH")
        self.assertEqual([s["segment_id"] for s in result["segments"]], ["s1", "s2", "s3", "s4"])
        self.assertTrue(result["notice"])

    def test_wet_slabs_and_worn_tread(self):
        data = load("trip_request.json")
        data["history"]["precip_48h_in"] = 0.8
        data["reports"] = []
        data["trip"]["tread"] = "worn"
        self.assertEqual(service.assess_trip(data)["level"], "SERIOUS")

    def test_report_ground_names_are_mapped(self):
        data = load("trip_request.json")
        data["reports"][2]["ground"] = "ICE"
        ledges = next(s for s in service.assess_trip(data)["segments"] if s["segment_id"] == "s3")
        self.assertEqual(ledges["ground"], "ICE")

    def test_missing_now_uses_current_utc_time(self):
        self.assertIsNotNone(service._now({"now": None}).tzinfo)


class SwimServiceTests(unittest.TestCase):
    def test_example_swim_is_favorable(self):
        result = service.assess_swim(load("swim_request.json"))
        self.assertEqual(result["level"], "FAVORABLE")
        self.assertEqual(result["confidence"], "HIGH")
        self.assertEqual(result["travel_min"], 15)

    def test_advisory_names_are_mapped(self):
        data = load("swim_request.json")
        data["conditions"]["advisories"] = ["cyanobacteria"]
        self.assertEqual(service.assess_swim(data)["level"], "NOT_RECOMMENDED")


if __name__ == "__main__":
    unittest.main()
