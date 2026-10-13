import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from risk_engine import evaluate, to_dict
from risk_engine.engine import book_minutes, wind_chill_f
from risk_engine.models import (
    Activity, Confidence, Forecast, ForecastHour, Ground, Level, RecentHistory,
    Route, Segment, Surface, TrailReport, Traction, Tread, Trip,
)

TZ = timezone(timedelta(hours=-4))  # Eastern Daylight Time
NOW = datetime(2026, 10, 3, 6, 0, tzinfo=TZ)
START = NOW.replace(hour=8)
SUNSET = NOW.replace(hour=18, minute=20)

# Illustrative loop for testing; not survey data for a real trail.
ROUTE = Route("sample-loop", "Sample loop", (
    Segment("s1", "Lower trail", 1.2, 600, 1100, 1700, Surface.TRAIL, False),
    Segment("s2", "Open slabs", 0.8, 700, 1700, 2400, Surface.SLAB, True),
    Segment("s3", "Summit ledges", 0.6, 400, 2300, 2700, Surface.SCRAMBLE, True),
    Segment("s4", "Descent", 1.8, 0, 1100, 2700, Surface.TRAIL, False),
))
DRY_HISTORY = RecentHistory(precip_48h_in=0.0, min_temp_since_precip_f=45, ref_elev_ft=1100)
DRY_REPORTS = tuple(TrailReport(NOW - timedelta(hours=24), elev, Ground.DRY)
                    for elev in (1400, 2000, 2500))
TRIP = Trip(START, SUNSET, tread=Tread.GOOD, traction=Traction.NONE)


def make_forecast(age_h=1, first_hour=6, last_hour=20, temp_spread_f=0.0, **overrides):
    values = dict(temp_f=50.0, ref_elev_ft=1100, wind_mph=10, gust_mph=15,
                  precip_prob=0.05, freezing_level_ft=12000)
    values.update(overrides)
    hours = tuple(ForecastHour(start=NOW.replace(hour=h), **values)
                  for h in range(first_hour, last_hour + 1))
    return Forecast(issued_at=NOW - timedelta(hours=age_h), hours=hours,
                    models=("NBM", "HRRR"), temp_spread_f=temp_spread_f)


def run(forecast=None, history=DRY_HISTORY, reports=DRY_REPORTS, trip=TRIP,
        route=ROUTE, alerts=()):
    return evaluate(route, forecast or make_forecast(), history, reports, trip, NOW, alerts)


def segment(result, segment_id):
    return next(s for s in result.segments if s.segment_id == segment_id)


class HelperTests(unittest.TestCase):
    def test_wind_chill_matches_nws_chart(self):
        self.assertEqual(round(wind_chill_f(0, 15)), -19)
        self.assertEqual(wind_chill_f(55, 20), 55)   # above valid temperature range
        self.assertEqual(wind_chill_f(20, 2), 20)    # below valid wind range

    def test_book_time(self):
        seg = Segment("x", "x", 4.0, 1800, 0, 1800, Surface.TRAIL, False)
        self.assertAlmostEqual(book_minutes(seg), 174)
        self.assertAlmostEqual(book_minutes(seg, pace_factor=0.5), 87)


class RatingTests(unittest.TestCase):
    def test_fair_day_is_favorable_with_high_confidence(self):
        result = run()
        self.assertEqual(result.level, Level.FAVORABLE)
        self.assertEqual(result.confidence, Confidence.HIGH)
        self.assertIn("Microspikes", result.gear)  # October is a traction month

    def test_wet_slabs_with_worn_tread_are_serious(self):
        wet = replace(DRY_HISTORY, precip_48h_in=0.8)
        result = run(history=wet, reports=(), trip=replace(TRIP, tread=Tread.WORN))
        slabs = segment(result, "s2")
        self.assertEqual(slabs.ground, Ground.WET)
        self.assertEqual(slabs.level, Level.SERIOUS)
        self.assertIn("good tread", slabs.hazards[0].change_if)
        self.assertEqual(segment(result, "s1").level, Level.FAVORABLE)
        self.assertEqual(result.level, Level.SERIOUS)

    def test_wet_slabs_with_good_tread_are_caution(self):
        wet = replace(DRY_HISTORY, precip_48h_in=0.8)
        result = run(history=wet, reports=())
        self.assertEqual(segment(result, "s2").level, Level.CAUTION)

    def test_trail_runner_is_rated_stricter(self):
        wet = replace(DRY_HISTORY, precip_48h_in=0.8)
        result = run(history=wet, reports=(), trip=replace(TRIP, activity=Activity.TRAIL_RUN))
        self.assertEqual(segment(result, "s2").level, Level.SERIOUS)

    def test_summit_snow_without_traction(self):
        forecast = make_forecast(temp_f=38, precip_prob=0.7, freezing_level_ft=3000)
        result = run(forecast=forecast)
        self.assertEqual(segment(result, "s1").ground, Ground.WET)    # below snow level
        self.assertEqual(segment(result, "s1").level, Level.FAVORABLE)
        slabs = segment(result, "s2")
        self.assertEqual(slabs.ground, Ground.SNOW)
        self.assertEqual(slabs.level, Level.NOT_RECOMMENDED)
        self.assertIn("microspikes", slabs.hazards[0].change_if)
        self.assertEqual(segment(result, "s4").level, Level.SERIOUS)  # snowy trail
        self.assertEqual(result.level, Level.NOT_RECOMMENDED)
        self.assertIn("Rain shell", result.gear)

    def test_refreeze_makes_ice_and_suggests_crampons(self):
        refreeze = replace(DRY_HISTORY, precip_48h_in=0.5, min_temp_since_precip_f=34)
        trip = replace(TRIP, traction=Traction.MICROSPIKES)
        result = run(history=refreeze, reports=(), trip=trip)
        ledges = segment(result, "s3")
        self.assertEqual(ledges.ground, Ground.ICE)
        self.assertEqual(ledges.level, Level.SERIOUS)
        self.assertIn("crampons", ledges.hazards[0].change_if)
        self.assertIn("Crampons", result.gear)

    def test_high_gusts_above_treeline(self):
        result = run(forecast=make_forecast(wind_mph=40, gust_mph=70))
        slabs = segment(result, "s2")
        self.assertEqual(slabs.level, Level.NOT_RECOMMENDED)
        self.assertEqual(slabs.hazards[0].code, "WIND")
        self.assertEqual(segment(result, "s1").level, Level.FAVORABLE)  # below treeline

    def test_nws_warning(self):
        result = run(alerts=("High Wind Warning",))
        self.assertEqual(result.level, Level.NOT_RECOMMENDED)


def overnight_rain_forecast(morning_temp_f=50.0):
    """Rain from 6 to 7 AM, then dry from 7 AM on; the hike starts at 8 AM."""
    base = make_forecast(temp_f=morning_temp_f)
    hours = tuple(replace(h, precip_prob=0.8) if h.start.hour == 6 else h for h in base.hours)
    return replace(base, hours=hours)


class RainBeforeArrivalTests(unittest.TestCase):
    """Rain forecast between now and the start counts, even with a dry morning and dry reports."""

    def test_rain_before_the_start_wets_the_slabs(self):
        result = run(forecast=overnight_rain_forecast())
        slabs = segment(result, "s2")
        self.assertEqual(slabs.ground, Ground.WET)
        self.assertEqual(slabs.level, Level.CAUTION)            # good tread on wet slabs

    def test_rain_then_freezing_makes_ice(self):
        # 33°F at the trailhead is below freezing at the slabs' 2,400 ft
        result = run(forecast=overnight_rain_forecast(morning_temp_f=33.0))
        self.assertEqual(segment(result, "s2").ground, Ground.ICE)

    def test_cold_before_the_rain_does_not_make_ice(self):
        base = make_forecast()
        hours = tuple(replace(h, temp_f=30.0) if h.start.hour == 6 else
                      replace(h, precip_prob=0.8) if h.start.hour == 7 else h for h in base.hours)
        result = run(forecast=replace(base, hours=hours))
        self.assertEqual(segment(result, "s2").ground, Ground.WET)

    def test_rain_after_the_section_is_passed_does_not_count(self):
        base = make_forecast()
        hours = tuple(replace(h, precip_prob=0.8) if h.start.hour == 15 else h for h in base.hours)
        result = run(forecast=replace(base, hours=hours))
        self.assertEqual(segment(result, "s2").ground, Ground.DRY)


class DataQualityTests(unittest.TestCase):
    def test_stale_forecast_is_unknown(self):
        result = run(forecast=make_forecast(age_h=13))
        self.assertIsNone(result.level)
        self.assertTrue(all(s.unknown_reason for s in result.segments))
        self.assertEqual(to_dict(result)["level"], "UNKNOWN")

    def test_low_confidence_is_never_favorable(self):
        result = run(forecast=make_forecast(age_h=7, temp_spread_f=8), reports=())
        self.assertEqual(result.confidence, Confidence.LOW)
        self.assertEqual(result.level, Level.CAUTION)
        self.assertEqual(segment(result, "s1").hazards[0].code, "LOW_CONFIDENCE")

    def test_missing_forecast_hours_make_trip_unknown(self):
        result = run(forecast=make_forecast(last_hour=9))
        self.assertIsNone(segment(result, "s4").level)
        self.assertIsNone(result.level)

    def test_known_not_recommended_outranks_unknown(self):
        result = run(forecast=make_forecast(last_hour=9), route=replace(ROUTE, closed=True))
        self.assertIsNone(segment(result, "s4").level)
        self.assertEqual(result.level, Level.NOT_RECOMMENDED)


class DaylightAndOutputTests(unittest.TestCase):
    def test_late_start_finishes_after_sunset(self):
        result = run(trip=replace(TRIP, start=NOW.replace(hour=16)))
        daylight = next(h for h in result.route_hazards if h.code == "DAYLIGHT")
        self.assertEqual(daylight.level, Level.SERIOUS)
        # 183 minutes of book time plus a 60-minute buffer before 18:20
        self.assertEqual(result.latest_start.strftime("%H:%M"), "14:17")

    def test_output_carries_required_fields(self):
        data = to_dict(run(forecast=make_forecast(temp_f=38, precip_prob=0.7,
                                                  freezing_level_ft=3000)))
        for key in ("rules_version", "level", "confidence", "forecast_age_min",
                    "top_reasons", "notice"):
            self.assertIn(key, data)
        self.assertLessEqual(len(data["top_reasons"]), 3)
        self.assertEqual(data["top_reasons"][0]["level"], "NOT_RECOMMENDED")


if __name__ == "__main__":
    unittest.main()
