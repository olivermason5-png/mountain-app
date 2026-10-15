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


class SamplePeakDataTests(unittest.TestCase):
    """The site's sample data must be valid input, built the way app.js builds it."""

    def setUp(self):
        path = Path(__file__).parents[2] / "frontend" / "data" / "sample-peak.json"
        self.peak = as_model_dump(json.loads(path.read_text()))

    def test_typical_summer_hike_flags_only_the_sun_on_open_ledges(self):
        p = self.peak
        result = service.assess_trip({
            "now": p["now"], "route": p["route"], "forecast": p["forecast"],
            "history": p["history"], "reports": p["reports"], "alerts": [],
            "trip": {"start": p["now"].replace(hour=8), "sunset": p["days"][0]["sunset"],
                     "activity": "hike", "tread": "good", "traction": "none", "pace_factor": 1.0},
        })
        # a clear July day at 70°F: about 71°F WBGT in full sun by mid-morning, just past the caution line
        self.assertEqual(result["level"], "CAUTION")
        self.assertEqual(result["confidence"], "HIGH")
        self.assertEqual({h["code"] for h in result["top_reasons"]}, {"HEAT"})
        self.assertEqual([s["level"] for s in result["segments"]], ["FAVORABLE", "CAUTION", "CAUTION", "FAVORABLE"])

    def test_profile_matches_route_sections(self):
        segments = self.peak["route"]["segments"]
        profile = self.peak["route"]["profile"]
        miles = [mi for mi, _ in profile]
        self.assertEqual(miles[0], 0)
        self.assertTrue(all(a < b for a, b in zip(miles, miles[1:])), "miles must increase")
        start = 0.0
        for seg in segments:
            end = start + seg["length_mi"]
            points = [ft for mi, ft in profile if start - 1e-6 <= mi <= end + 1e-6]
            self.assertGreater(len(points), 2, seg["id"])
            self.assertGreaterEqual(min(points), seg["elev_low_ft"], seg["id"])
            self.assertLessEqual(max(points), seg["elev_high_ft"], seg["id"])
            gain = sum(max(b - a, 0) for a, b in zip(points, points[1:]))
            self.assertAlmostEqual(gain, seg["gain_ft"], delta=5, msg=seg["id"])
            start = end
        self.assertAlmostEqual(miles[-1], start, places=6)

    def test_swim_after_hike_flags_swimming_alone(self):
        p = self.peak
        result = service.assess_swim({
            "now": p["now"], "spot": p["swims"][0]["spot"], "conditions": p["swims"][0]["conditions"],
            "forecast": p["forecast"], "history": p["history"], "travel_min": p["swims"][0]["drive_min"],
            "plan": {"arrive": p["now"].replace(hour=11, minute=18), "sunset": p["days"][0]["sunset"],
                     "profile": "dip", "alone": True, "after_activity": True, "duration_min": 45},
        })
        self.assertEqual(result["level"], "CAUTION")
        self.assertEqual([h["code"] for h in result["hazards"]], ["ALONE"])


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
