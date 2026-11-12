import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from risk_engine import evaluate, evaluate_swim, rank_swims, swim_to_dict
from risk_engine.models import (
    Confidence,
    Forecast,
    ForecastHour,
    Level,
    RecentHistory,
    Route,
    Segment,
    Surface,
    SwimPlan,
    SwimProfile,
    SwimSpot,
    Traction,
    Tread,
    Trip,
    WaterAdvisory,
    WaterConditions,
    WaterKind,
)

TZ = timezone(timedelta(hours=-4))  # Eastern Daylight Time
NOW = datetime(2026, 7, 18, 12, 0, tzinfo=TZ)
SUNSET = NOW.replace(hour=20, minute=20)

# Illustrative spot for testing; not data for a real swimming hole.
RIVER = SwimSpot("pool-1", "Sample river pool", WaterKind.RIVER,
                 median_flow_cfs=100, depth_verified=True)
LAKE = SwimSpot("lake-1", "Sample pond", WaterKind.LAKE, depth_verified=True)
CALM = WaterConditions(observed_at=NOW - timedelta(hours=1), flow_cfs=90, water_temp_f=68,
                       last_tested_at=NOW - timedelta(days=2))
DRY = RecentHistory(precip_48h_in=0.0, min_temp_since_precip_f=60, ref_elev_ft=1000)
PLAN = SwimPlan(arrive=NOW.replace(hour=15), sunset=SUNSET, alone=False)


def make_forecast(age_h=1, first_hour=12, last_hour=21, thunder_prob=0.0):
    hours = tuple(ForecastHour(start=NOW.replace(hour=h), temp_f=80, ref_elev_ft=1000,
                               wind_mph=5, gust_mph=10, precip_prob=0.1,
                               freezing_level_ft=14000, thunder_prob=thunder_prob)
                  for h in range(first_hour, last_hour + 1))
    return Forecast(issued_at=NOW - timedelta(hours=age_h), hours=hours, models=("NBM",))


def run(spot=RIVER, conditions=CALM, forecast=None, history=DRY, plan=PLAN, travel_min=None):
    return evaluate_swim(spot, conditions, forecast or make_forecast(), history, plan, NOW,
                         travel_min)


def codes(result):
    return [h.code for h in result.hazards]


class SwimRatingTests(unittest.TestCase):
    def test_calm_tested_river_with_partner_is_favorable(self):
        result = run()
        self.assertEqual(result.level, Level.FAVORABLE)
        self.assertEqual(result.confidence, Confidence.HIGH)
        self.assertIn("Water shoes with grip for slick rocks", result.gear)

    def test_advisory_is_not_recommended(self):
        result = run(conditions=replace(CALM, advisories=(WaterAdvisory.CYANOBACTERIA,)))
        self.assertEqual(result.level, Level.NOT_RECOMMENDED)

    def test_swimming_not_permitted(self):
        result = run(spot=replace(RIVER, swimming_allowed=False))
        self.assertEqual(result.level, Level.NOT_RECOMMENDED)

    def test_rain_runoff(self):
        self.assertEqual(run(history=replace(DRY, precip_48h_in=0.6)).level, Level.CAUTION)
        self.assertEqual(run(history=replace(DRY, precip_48h_in=1.2)).level, Level.SERIOUS)

    def test_high_flow(self):
        self.assertEqual(run(conditions=replace(CALM, flow_cfs=160)).level, Level.CAUTION)
        self.assertEqual(run(conditions=replace(CALM, flow_cfs=250)).level, Level.SERIOUS)
        self.assertEqual(run(conditions=replace(CALM, flow_cfs=320)).level,
                         Level.NOT_RECOMMENDED)

    def test_flow_rules_skip_lakes(self):
        self.assertEqual(run(spot=LAKE, conditions=replace(CALM, flow_cfs=900)).level,
                         Level.FAVORABLE)

    def test_cold_water(self):
        self.assertEqual(run(conditions=replace(CALM, water_temp_f=55)).level, Level.CAUTION)
        self.assertEqual(run(conditions=replace(CALM, water_temp_f=45)).level, Level.SERIOUS)

    def test_thunder(self):
        self.assertEqual(run(forecast=make_forecast(thunder_prob=0.4)).level, Level.SERIOUS)
        self.assertEqual(run(forecast=make_forecast(thunder_prob=0.7)).level,
                         Level.NOT_RECOMMENDED)

    def test_daylight(self):
        late = replace(PLAN, arrive=NOW.replace(hour=19, minute=50))
        self.assertEqual(run(plan=late).level, Level.SERIOUS)
        dark = replace(PLAN, arrive=NOW.replace(hour=20, minute=30))
        self.assertEqual(run(plan=dark).level, Level.NOT_RECOMMENDED)

    def test_swimming_alone(self):
        self.assertEqual(run(plan=replace(PLAN, alone=True)).level, Level.CAUTION)
        open_water = replace(PLAN, alone=True, profile=SwimProfile.OPEN_WATER)
        result = run(spot=LAKE, plan=open_water)
        self.assertEqual(result.level, Level.SERIOUS)
        self.assertIn("Bright swim cap and tow float", result.gear)

    def test_unverified_depth(self):
        result = run(spot=replace(RIVER, depth_verified=False))
        self.assertEqual(result.level, Level.CAUTION)
        self.assertIn("DEPTH_UNVERIFIED", codes(result))


class SwimDataQualityTests(unittest.TestCase):
    def test_untested_river_without_gauge_is_never_favorable(self):
        result = run(conditions=WaterConditions())
        self.assertEqual(result.confidence, Confidence.LOW)
        self.assertEqual(result.level, Level.CAUTION)
        self.assertIn("LOW_CONFIDENCE", codes(result))
        self.assertIn("Dry, warm layer for after", result.gear)  # water temp unknown

    def test_stale_gauge_reading_is_ignored(self):
        stale = replace(CALM, observed_at=NOW - timedelta(hours=8), flow_cfs=400)
        result = run(conditions=stale)
        self.assertNotIn("HIGH_FLOW", codes(result))
        self.assertEqual(result.confidence, Confidence.MEDIUM)

    def test_stale_forecast_is_unknown(self):
        result = run(forecast=make_forecast(age_h=13))
        self.assertIsNone(result.level)
        self.assertEqual(swim_to_dict(result)["level"], "UNKNOWN")

    def test_known_not_recommended_outranks_unknown(self):
        result = run(forecast=make_forecast(age_h=13),
                     conditions=replace(CALM, advisories=(WaterAdvisory.BACTERIA,)))
        self.assertEqual(result.level, Level.NOT_RECOMMENDED)


class SwimRankingTests(unittest.TestCase):
    def test_rank_by_rating_then_travel(self):
        near_caution = run(plan=replace(PLAN, alone=True), travel_min=5)
        far_favorable = run(travel_min=25)
        near_favorable = run(travel_min=10)
        unknown = run(forecast=make_forecast(age_h=13), travel_min=1)
        ranked = rank_swims([unknown, near_caution, far_favorable, near_favorable])
        self.assertEqual(ranked, [near_favorable, far_favorable, near_caution, unknown])

    def test_cool_off_after_a_hike(self):
        """Swim arrival is the hike's estimated finish plus drive time."""
        route = Route("r", "Sample", (
            Segment("s1", "Trail", 2.0, 1000, 1000, 2000, Surface.TRAIL, False),
            Segment("s2", "Trail down", 2.0, 0, 1000, 2000, Surface.TRAIL, False),
        ))
        trip = Trip(NOW.replace(hour=9), SUNSET, tread=Tread.GOOD, traction=Traction.NONE)
        hike = evaluate(route, make_forecast(first_hour=9), DRY, (), trip, NOW)
        drive_min = 15
        plan = replace(PLAN, arrive=hike.est_finish + timedelta(minutes=drive_min))
        self.assertEqual(plan.arrive.strftime("%H:%M"), "11:45")  # 150 min hike + 15
        self.assertEqual(run(plan=plan, forecast=make_forecast(first_hour=9)).level,
                         Level.FAVORABLE)


if __name__ == "__main__":
    unittest.main()
