import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from risk_engine import evaluate, to_dict
from risk_engine.engine import (
    book_minutes,
    sun_load_f,
    water_rate_oz_per_h,
    wbgt_f,
    wet_bulb_c,
    wind_chill_f,
)
from risk_engine.models import (
    Activity,
    Confidence,
    Facing,
    Forecast,
    ForecastHour,
    Ground,
    Level,
    RecentHistory,
    Route,
    Segment,
    Sun,
    Surface,
    Traction,
    TrailReport,
    Tread,
    Trip,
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

    def test_snow_on_the_ground_up_high_calls_for_traction_and_deep_snow_for_snowshoes(self):
        snowy = replace(DRY_HISTORY, snow_on_ground_above_ft=2000, snow_depth_in=4)
        result = run(history=snowy, reports=(), trip=replace(TRIP, traction=Traction.MICROSPIKES))
        self.assertEqual(segment(result, "s1").ground, Ground.DRY)     # tops out below the snow line
        self.assertEqual(segment(result, "s2").ground, Ground.SNOW)
        self.assertEqual(segment(result, "s2").level, Level.CAUTION)   # with microspikes
        self.assertEqual(result.traction_needed, ("microspikes",))
        self.assertNotIn("Snowshoes", result.gear)
        deep = run(history=replace(snowy, snow_depth_in=14), reports=())
        self.assertEqual(deep.traction_needed, ("snowshoes", "microspikes"))
        self.assertIn("Snowshoes", deep.gear)
        self.assertEqual(to_dict(deep)["traction_needed"], ["snowshoes", "microspikes"])
        self.assertEqual(run().traction_needed, ())                    # no snow or ice: nothing needed

    def test_avalanche_terrain_is_serious_at_best_in_the_snow_months(self):
        ravine = replace(ROUTE, avalanche_terrain=True)
        result = run(route=ravine, trip=replace(TRIP, start=START.replace(month=12), sunset=SUNSET.replace(month=12)),
                     forecast=make_forecast())
        codes = {h.code: h for h in result.route_hazards}
        self.assertIn("AVALANCHE", codes)
        self.assertEqual(codes["AVALANCHE"].level, Level.SERIOUS)
        self.assertIn("mountwashingtonavalanchecenter.org", codes["AVALANCHE"].message)
        summer = run(route=ravine, trip=replace(TRIP, start=START.replace(month=7), sunset=SUNSET.replace(month=7)))
        self.assertNotIn("AVALANCHE", {h.code for h in summer.route_hazards})
        self.assertNotIn("AVALANCHE", {h.code for h in run().route_hazards})   # not avalanche terrain

    def test_refreeze_makes_ice_and_suggests_crampons(self):
        refreeze = replace(DRY_HISTORY, precip_48h_in=0.5, min_temp_since_precip_f=34)
        trip = replace(TRIP, traction=Traction.MICROSPIKES)
        result = run(history=refreeze, reports=(), trip=trip)
        ledges = segment(result, "s3")
        self.assertEqual(ledges.ground, Ground.ICE)
        self.assertEqual(ledges.level, Level.SERIOUS)
        self.assertIn("crampons", ledges.hazards[0].change_if)
        self.assertEqual(result.traction_needed, ("crampons",))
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
        self.assertEqual(run(alerts=("Flood Watch",)).level, Level.CAUTION)
        self.assertEqual(run(alerts=("Frost Advisory", "Red Flag Warning")).level, Level.FAVORABLE)   # not about trails


class LingeringIceTests(unittest.TestCase):
    """Snow and ice left up high by earlier weather, in the cold months, without any recent rain."""
    # A summit route: woods to 3,500 ft, then a short climb to 4,200 ft. Dry for two days.
    HIGH = Route("high", "High peak", (
        Segment("s1", "Woods", 2.0, 1500, 2000, 3500, Surface.TRAIL, False),
        Segment("s2", "Summit", 0.5, 700, 3500, 4200, Surface.TRAIL, False),
        Segment("s3", "Descent", 2.5, 0, 2000, 4200, Surface.TRAIL, False),
    ))

    def rate(self, month, temp_f, low_48h_f, traction=Traction.NONE, reports=(), route=HIGH):
        now = NOW.replace(month=month)
        hours = tuple(ForecastHour(start=now.replace(hour=h), temp_f=temp_f, ref_elev_ft=1100, wind_mph=5, gust_mph=10,
                                   precip_prob=0.0, freezing_level_ft=12000) for h in range(6, 21))
        forecast = Forecast(issued_at=now - timedelta(hours=1), hours=hours, models=("NWS",))
        history = replace(DRY_HISTORY, min_temp_since_precip_f=low_48h_f, min_temp_48h_f=low_48h_f)
        trip = Trip(now.replace(hour=8), now.replace(hour=17), tread=Tread.GOOD, traction=traction)
        return evaluate(route, forecast, history, reports, trip, now)

    def test_a_cold_night_leaves_ice_above_3000_ft_without_any_rain(self):
        # 40°F at 1,100 ft overnight is about 31°F at 3,500 ft
        result = self.rate(11, temp_f=50, low_48h_f=40)
        woods = segment(result, "s1")
        self.assertEqual(woods.ground, Ground.ICE)
        self.assertEqual(woods.level, Level.SERIOUS)        # no traction
        self.assertIn("ice lingers there this time of year", woods.hazards[0].message)
        self.assertIn("microspikes", woods.hazards[0].change_if)
        self.assertEqual(self.rate(11, temp_f=50, low_48h_f=40, traction=Traction.MICROSPIKES).level, Level.CAUTION)

    def test_freezing_ahead_counts_too(self):
        # a mild two days, but 38°F at the trailhead while you're out is freezing at 3,500 ft
        self.assertEqual(segment(self.rate(10, temp_f=38, low_48h_f=45), "s1").ground, Ground.ICE)

    def test_above_4000_ft_snow_is_assumed_all_winter_even_in_a_thaw(self):
        result = self.rate(1, temp_f=55, low_48h_f=55)
        self.assertEqual(segment(result, "s1").ground, Ground.DRY)      # tops out at 3,500 ft
        summit = segment(result, "s2")
        self.assertEqual(summit.ground, Ground.SNOW)
        self.assertIn("snow and ice linger above 4,000 ft", summit.hazards[0].message)
        self.assertEqual(result.level, Level.SERIOUS)

    def test_not_in_summer_low_down_or_with_a_fresh_report(self):
        self.assertEqual(self.rate(7, temp_f=40, low_48h_f=20).level, Level.FAVORABLE)   # no lingering ice in July
        low = Route("low", "Low hill", (Segment("s1", "Woods", 2.0, 1500, 1000, 2900, Surface.TRAIL, False),))
        self.assertEqual(self.rate(11, temp_f=50, low_48h_f=30, route=low).level, Level.FAVORABLE)
        bare = tuple(TrailReport(NOW.replace(month=11) - timedelta(hours=12), elev, Ground.DRY) for elev in (2500, 3500, 4200))
        self.assertEqual(self.rate(11, temp_f=50, low_48h_f=30, reports=bare).level, Level.FAVORABLE)

    def test_shaded_north_slopes_hold_ice_from_2000_ft_in_the_low_sun_months(self):
        def slope(facing, sun=Sun.SHADE):
            return Route("slope", "Slope", (Segment("s1", "Woods", 1.5, 1000, 1500, 2600, Surface.TRAIL, False, sun, facing),))
        # a 36°F night at 1,100 ft is about 31°F at 2,600 ft; a 40°F night stays above freezing up there
        north = segment(self.rate(12, temp_f=45, low_48h_f=36, route=slope(Facing.NORTH)), "s1")
        self.assertEqual(north.ground, Ground.ICE)
        self.assertIn("north-facing slope gets little winter sun", north.hazards[0].message)
        self.assertEqual(self.rate(12, temp_f=45, low_48h_f=36, route=slope(Facing.SOUTH)).level, Level.FAVORABLE)
        self.assertEqual(self.rate(12, temp_f=45, low_48h_f=36, route=slope(Facing.NORTH, Sun.OPEN)).level,
                         Level.FAVORABLE)    # open to the sky: no different from a sunny slope
        self.assertEqual(self.rate(4, temp_f=45, low_48h_f=36, route=slope(Facing.NORTH)).level,
                         Level.FAVORABLE)    # by April the sun is high enough to reach it
        self.assertEqual(self.rate(12, temp_f=45, low_48h_f=40, route=slope(Facing.NORTH)).level,
                         Level.FAVORABLE)    # no freezing up there: no ice

    def test_bare_rock_at_any_height_is_icy_while_its_freezing_on_it(self):
        slabs = Route("slabs", "Low slabs", (Segment("s1", "Slabs", 1.0, 900, 1500, 2400, Surface.SLAB, True),))
        cold = segment(self.rate(11, temp_f=35, low_48h_f=25, route=slabs), "s1")   # about 30°F on the slabs
        self.assertEqual(cold.ground, Ground.ICE)
        self.assertEqual(cold.level, Level.NOT_RECOMMENDED)                         # no traction on icy rock
        self.assertIn("seeping over bare rock", cold.hazards[0].message)
        self.assertEqual(self.rate(11, temp_f=40, low_48h_f=25, route=slabs).level, Level.FAVORABLE)   # thawed by day

    def test_the_season_gives_the_reason_only_when_the_forecast_doesnt(self):
        def stormy(**weather):
            now = NOW.replace(month=12)
            hours = tuple(ForecastHour(start=now.replace(hour=h), temp_f=30, ref_elev_ft=1100, wind_mph=5, gust_mph=10,
                                       precip_prob=0.9, freezing_level_ft=500, **weather) for h in range(6, 21))
            trip = Trip(now.replace(hour=8), now.replace(hour=17), tread=Tread.GOOD, traction=Traction.NONE)
            result = evaluate(self.HIGH, Forecast(now - timedelta(hours=1), hours, ("NWS",)),
                              replace(DRY_HISTORY, min_temp_48h_f=20), (), trip, now)
            return segment(result, "s1")
        snow = stormy()              # new snow on top of old ice: the ice is the worse, and the season explains it
        self.assertEqual(snow.ground, Ground.ICE)
        self.assertIn("lingers", snow.hazards[0].message)
        glaze = stormy(freezing_rain=True)   # freezing rain makes the ice itself
        self.assertEqual(glaze.ground, Ground.ICE)
        self.assertNotIn("lingers", glaze.hazards[0].message)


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


class WaterTests(unittest.TestCase):
    TRIP_HOURS = 183 / 60   # book time for the sample loop

    def test_mild_day_is_half_a_liter_an_hour(self):
        result = run()   # 50°F at the trailhead, cooler higher up
        self.assertAlmostEqual(result.water_oz, 17 * self.TRIP_HOURS)
        self.assertEqual(to_dict(result)["water"], {"oz": 52, "bottles": 4, "bottle_oz": 16.9, "for_weight_lb": 154,
                                                    "reserve_bottles": 0})
        # each section's share follows its book time
        self.assertEqual([s["water_oz"] for s in to_dict(result)["segments"]],
                         [round(17 * book_minutes(seg) / 60, 1) for seg in ROUTE.segments])

    def test_rate_rises_with_heat_and_weight(self):
        self.assertAlmostEqual(water_rate_oz_per_h(80, TRIP), 24.5)   # halfway from 70 to 90°F
        self.assertAlmostEqual(water_rate_oz_per_h(60, replace(TRIP, weight_lb=231)), 25.5)
        self.assertAlmostEqual(run(forecast=make_forecast(temp_f=95)).water_oz, 32 * self.TRIP_HOURS)

    def test_running_needs_more_but_never_past_the_hourly_limit(self):
        runner = replace(TRIP, activity=Activity.TRAIL_RUN)
        self.assertAlmostEqual(water_rate_oz_per_h(60, runner), 17 * 4 / 3)
        self.assertEqual(water_rate_oz_per_h(95, replace(runner, weight_lb=220)), 32)

    def test_no_estimate_without_forecast_for_the_whole_trip(self):
        result = run(forecast=make_forecast(last_hour=9))
        self.assertIsNone(result.water_oz)
        self.assertIsNone(to_dict(result)["water"])
        self.assertIsNone(to_dict(result)["segments"][0]["water_oz"])


def summer_day(**overrides):
    """A humid summer day: 84°F at the trailhead, dew point 68°F, clear, sun high."""
    values = dict(temp_f=84.0, dewpoint_f=68.0, sky_cover=0.0, sun_elevation_deg=65.0, uv_index=8.0)
    values.update(overrides)
    return make_forecast(**values)


class HeatTests(unittest.TestCase):
    def test_wet_bulb_matches_stull(self):
        self.assertAlmostEqual(wet_bulb_c(20, 50), 13.7, places=1)   # the paper's worked example

    def test_sun_adds_to_wbgt_by_exposure_cloud_and_sun_height(self):
        hour = summer_day().hours[6]
        self.assertAlmostEqual(sun_load_f("open", hour), 11.0)
        self.assertAlmostEqual(sun_load_f("partial", hour), 5.5)
        self.assertEqual(sun_load_f("shade", hour), 0.0)
        self.assertEqual(sun_load_f("open", replace(hour, sky_cover=1.0)), 0.0)
        self.assertEqual(sun_load_f("open", replace(hour, sun_elevation_deg=-5)), 0.0)
        self.assertAlmostEqual(sun_load_f("open", replace(hour, sun_elevation_deg=30)), 11 * 0.5 / 0.866, places=2)

    def test_open_ledges_in_the_sun_rate_worse_than_shaded_woods(self):
        result = run(forecast=summer_day())
        self.assertEqual(segment(result, "s2").level, Level.SERIOUS)   # open slabs, about 86°F WBGT
        heat = next(h for h in segment(result, "s2").hazards if h.code == "HEAT")
        self.assertIn("in full sun", heat.message)
        self.assertEqual(segment(result, "s1").level, Level.CAUTION)   # woods: about 76°F WBGT

    def test_heat_affects_me_more_uses_the_stricter_limits(self):
        result = run(forecast=summer_day(), trip=replace(TRIP, heat_sensitive=True))
        self.assertEqual(segment(result, "s2").level, Level.NOT_RECOMMENDED)
        self.assertEqual(segment(result, "s1").level, Level.NOT_RECOMMENDED)   # 76°F is past 75
        cooler = run(forecast=summer_day(temp_f=80.0, dewpoint_f=62.0), trip=replace(TRIP, heat_sensitive=True))
        self.assertEqual(segment(cooler, "s1").level, Level.SERIOUS)   # woods about 72°F

    def test_section_sun_overrides_the_treeline_default(self):
        shaded = Route("r", "R", (replace(ROUTE.segments[1], sun=Sun.SHADE),))
        hazards = segment(run(forecast=summer_day(), route=shaded), "s2").hazards
        self.assertIn("in the shade", next(h for h in hazards if h.code == "HEAT").message)

    def test_no_heat_rating_without_humidity(self):
        result = run(forecast=make_forecast(temp_f=95))
        self.assertFalse(any(h.code == "HEAT" for s in result.segments for h in s.hazards))

    def test_sun_protection_on_the_gear_list(self):
        self.assertIn("Sunscreen, sunglasses, and a hat (UV index up to 8 on open sections)",
                      run(forecast=summer_day()).gear)
        self.assertFalse(any("Sunscreen" in g for g in run(forecast=summer_day(uv_index=2.0)).gear))

    def test_reserve_bottle_when_heat_is_a_factor(self):
        self.assertEqual(run(forecast=summer_day()).water_reserve_bottles, 1)            # heat stress forecast
        cool = make_forecast(dewpoint_f=40.0)
        self.assertEqual(run(forecast=cool).water_reserve_bottles, 0)
        self.assertEqual(run(forecast=cool, trip=replace(TRIP, heat_sensitive=True)).water_reserve_bottles, 1)

    def test_water_follows_wbgt_when_humidity_is_known(self):
        self.assertAlmostEqual(water_rate_oz_per_h(60, TRIP, wbgt=88), 32)
        self.assertAlmostEqual(water_rate_oz_per_h(95, TRIP, wbgt=65), 17)
        humid, dry = run(forecast=summer_day()), run(forecast=summer_day(dewpoint_f=40.0))
        self.assertGreater(humid.water_oz, dry.water_oz)
        self.assertGreater(wbgt_f(84, 68, 11), wbgt_f(84, 68))


if __name__ == "__main__":
    unittest.main()
