"""Tests for the weekend page, the town guides and the Friday email."""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from app import guides, weather, widget
from importer.__main__ import hike_summary
from importer.build import build_hike

from tests.test_importer import LOOP_HIKE, OSM, elevations, land_cover, no_tree_data
from tests.test_weather import GRID, NOW, NWS_FORECAST, OPEN_METEO

DAYS = [{"date": d, "label": d, "sunset": f"{d}T18:00:00-04:00"} for d in ("2026-10-16", "2026-10-17", "2026-10-18")]


class StartTests(unittest.TestCase):
    def test_saturday_and_sunday_start_at_8(self):
        friday = datetime(2026, 10, 16, 7, 0, tzinfo=weather.TRAIL_TZ)
        self.assertEqual(guides.day_starts(DAYS, friday, guides.WEEKEND), [(DAYS[1], "08:00"), (DAYS[2], "08:00")])

    def test_today_starts_at_the_next_quarter_hour_or_is_left_out_after_11(self):
        saturday = datetime(2026, 10, 17, 9, 5, tzinfo=weather.TRAIL_TZ)
        self.assertEqual(guides.day_starts(DAYS[1:], saturday, guides.WEEKEND), [(DAYS[1], "09:15"), (DAYS[2], "08:00")])
        self.assertEqual(guides.day_starts(DAYS[1:], saturday.replace(hour=12), guides.WEEKEND), [(DAYS[2], "08:00")])

    def test_drive_minutes_match_the_food_picks(self):
        self.assertEqual(guides.drive_min((44.0, -71.5), (44.0, -71.5)), 5)
        self.assertEqual(guides.drive_min((44.0, -71.5), (44.1, -71.5)), 15)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.hikes, self.site = root / "hikes", root / "site"
        self.hikes.mkdir()
        (self.site / "data").mkdir(parents=True)
        data, _ = build_hike(LOOP_HIKE, OSM, elevations, "Simulated elevation.", land_cover, no_tree_data)
        (self.hikes / "test-loop.json").write_text(json.dumps(data))
        self.entry = {"id": "test-loop", "name": "Test Loop", "kind": "summit", **hike_summary(data)}
        (self.hikes / "index.json").write_text(json.dumps({"hikes": [self.entry]}))
        (self.site / "data" / "food-picks.json").write_text(json.dumps({
            "hikes": {"test-loop": "test-area"},
            "areas": {"test-area": {"name": "Test Valley", "picks": [
                {"name": "Chain Diner", "kind": "Diner", "address": "1 Main St", "why": "Fast.", "drive_min": 5},
                {"name": "Mom's Kitchen", "kind": "Restaurant", "address": "2 Main St", "why": "Homemade.", "drive_min": 10,
                 "family_owned": True}]}}}))
        (self.site / "data" / "swim-spots.json").write_text(json.dumps({"test-loop": [
            {"spot": {"id": "deep-pool", "name": "Deep Pool", "swimming_allowed": True}, "location": self.entry["trailhead"],
             "details": "A clear pool.", "river": "Test River"},
            {"spot": {"id": "no-swim", "name": "Reservoir", "swimming_allowed": False}, "location": self.entry["trailhead"]}]}))
        weather._cache.clear()
        weather._open_meteo.clear()
        guides._memo.clear()

    def tearDown(self):
        self.folder.cleanup()
        weather._cache.clear()
        guides._memo.clear()

    def fake_get(self, url):
        if "open-meteo" in url:
            return OPEN_METEO
        if "alerts" in url:
            return {"features": []}
        if "points" in url:
            return {"properties": {"forecastGridData": "grid", "forecast": "periods"}}
        return {"grid": GRID, "periods": NWS_FORECAST}[url]

    def test_weekend_rates_every_hike_and_writes_the_email(self):
        # the fixture's forecast starts on a Tuesday, so count Tuesday as the weekend
        with mock.patch.object(weather, "get_json", side_effect=self.fake_get), mock.patch.object(guides, "WEEKEND", (1,)):
            data = guides.weekend(self.hikes, NOW, self.site)
        self.assertEqual([d["name"] for d in data["days"]], ["Tuesday, October 13"])
        row = data["days"][0]["hikes"][0]
        self.assertEqual((row["name"], row["area"]), ("Test Loop", "Test Valley"))
        self.assertIn(row["level"], widget.LEVEL_LABELS)
        page = guides.weekend_page(data, "https://example.com/subscribe", self.site)
        self.assertIn("Every day we check the mountain forecast for every hike on the site", page)
        self.assertIn("for an everyday hiker with an 8 AM start: an easygoing pace, shoes with good tread and no microspikes. "
                      "Pick your peak over coffee", page)
        self.assertIn('class="guide-headline"', page)
        self.assertIn("Before you go", page)
        self.assertIn('href="/?hike=test-loop"', page)
        self.assertIn("Tuesday, October 13", page)
        self.assertIn("https://example.com/subscribe", page)
        self.assertNotIn("Get it free", guides.weekend_page(data, None))
        email = guides.email_draft(data, self.site)
        self.assertIn("TUESDAY, OCTOBER 13", email["body"])
        self.assertIn("/weekend", email["body"])
        self.assertTrue(email["subject"])

    def test_email_features_the_biggest_good_hike_a_place_to_eat_and_lore(self):
        (self.site / "data" / "stories.json").write_text(json.dumps({"hikes": {"test-loop": [
            {"title": "Rock on", "text": "A big rock.", "sources": [{"name": "Rock Society", "url": "https://example.com/rock"}]}]}}))
        good = {"id": "test-loop", "name": "Test Loop", "miles": 5.0, "climb_ft": 2000, "area": "Test Valley",
                "level": "FAVORABLE", "back_by": "2:00 PM", "reason": None}
        windy = {**good, "id": "y", "name": "Windy Peak", "level": "CAUTION", "reason": "Gusts near 50 mph."}
        saturday = {"date": "2026-10-17", "name": "Saturday, October 17",
                    "hikes": [good, {**good, "id": "x", "name": "Small Hill", "climb_ft": 300}, windy,
                              {**good, "id": "z", "name": "Closed Hollow", "level": "NOT_RECOMMENDED"}]}
        body = guides.email_draft({"days": [saturday]}, self.site)["body"]
        self.assertEqual(guides.email_draft({"days": [saturday]}, self.site)["subject"], "Saturday looks good for Test Loop")
        self.assertIn("SATURDAY, OCTOBER 17: 2 HIKES LOOK GOOD", body)
        self.assertIn("The pick: Test Loop. 5.0 mi · 2,000 ft climb, back by 2:00 PM.", body)
        self.assertIn("- Small Hill:", body)
        self.assertIn("- Windy Peak: Gusts near 50 mph.", body)
        self.assertIn("Better another day: Closed Hollow.", body)
        self.assertIn("Mom's Kitchen, near Test Valley. Homemade.", body)
        self.assertIn("TRAIL LORE: Rock on\nA big rock.\n(Source: Rock Society, https://example.com/rock)", body)
        self.assertIn("headlamp", body)          # October's tip
        self.assertTrue(body.endswith("Oliver\nLive Free or Hike"))

    def test_email_subject_waits_for_the_better_day(self):
        hike = {"id": "a", "name": "Big Peak", "miles": 8.0, "climb_ft": 3000, "area": None, "back_by": "3:00 PM", "reason": "Wet rock."}
        days = [{"date": "2026-10-17", "name": "Saturday, October 17", "hikes": [{**hike, "level": "CAUTION"}]},
                {"date": "2026-10-18", "name": "Sunday, October 18", "hikes": [{**hike, "level": "FAVORABLE"}]}]
        self.assertEqual(guides.email_draft({"days": days}, self.site)["subject"], "Hold out for Sunday: Big Peak looks good")
        self.assertEqual(guides.email_draft({"days": days[:1]}, self.site)["subject"], "A stay-low weekend in the mountains")

    def test_each_month_has_a_tip(self):
        for month in range(1, 13):
            self.assertTrue(guides.season_tip(date(2026, month, 15)))

    def test_home_picks_one_hike_of_each_size(self):
        def row(i, miles, climb, level="FAVORABLE"):
            return {"id": i, "name": i.title(), "miles": miles, "climb_ft": climb, "area": "Test Valley",
                    "level": level, "back_by": "1:00 PM", "reason": None}
        day = {"date": "2026-10-31", "name": "Saturday, October 31", "label": "Saturday", "start": "8:00 AM",
               "hikes": [row("pond", 2.0, 300), row("knob", 3.5, 1100), row("ridge", 6.0, 2500),
                         row("dome", 10.0, 4000), row("hill", 5.0, 1800), row("peak", 9.0, 3500, "SERIOUS")]}
        picks, more = guides.home_picks(day)
        self.assertEqual([(label, r["id"]) for label, _, r in picks],
                         [("Something easy", "knob"), ("A half day", "ridge"), ("A big day", "dome")])
        self.assertEqual([r["id"] for r in more], ["hill", "pond"])
        friday = datetime(2026, 10, 30, 9, 0, tzinfo=weather.TRAIL_TZ)
        days = [{**day, "date": "2026-10-30", "label": "Today"}, day]
        self.assertIs(guides.home_day(days, friday), day)                         # Thursday and Friday plan Saturday
        self.assertIs(guides.home_day(days, friday.replace(day=27)), days[0])     # other days, the next outing
        page = guides.home_page({"days": days, "missing": 0, "total": 6}, None, [{"id": "pond", "name": "Pond"}], friday)
        self.assertIn("Where to hike on Saturday", page)
        self.assertIn("A few hikes look good for Saturday, 5 by our count, based on the mountain forecast for an 8:00 AM start. "
                      "Rated for an easygoing pace, shoes with good tread and no microspikes.", page)
        self.assertIn("Conditions look good</h3>", page)
        self.assertEqual([guides.how_many(n) for n in (1, 3, 9, 30)], ["One hike", "A few hikes", "Several hikes", "Plenty of hikes"])
        self.assertEqual((guides.an("8:00 AM"), guides.an("11:15 AM"), guides.an("9:30 AM")), ("an", "an", "a"))
        self.assertIn('href="/?hike=dome"', page)
        self.assertIn("Better another day: Peak.", page)
        self.assertIn("Every hike on Saturday", page)
        self.assertIn('aria-current="page">Saturday', page)
        self.assertIn('<option value="pond">Pond</option>', page)
        nameless = guides.home_page({"days": [], "missing": 0, "total": 0}, None, [{"id": "no-name"}], friday)
        self.assertIn('<option value="no-name">no-name</option>', nameless)
        self.assertIn("Where to hike today", guides.home_page({"days": days, "missing": 0, "total": 6}, "2026-10-30", [], friday))
        self.assertIn("isn't answering", guides.home_page({"days": [], "missing": 6, "total": 6}, None, [], friday))

    def test_hikes_only_too_icy_for_shoes_are_listed_with_microspikes(self):
        def row(i, level, with_spikes=None):
            return {"id": i, "name": i.title(), "miles": 4.0, "climb_ft": 2000, "area": "Test Valley", "level": level,
                    "with_spikes": with_spikes, "back_by": "1:00 PM", "reason": None}
        day = {"date": "2026-11-14", "name": "Saturday, November 14", "label": "Saturday", "start": "8:00 AM",
               "hikes": [row("knob", "FAVORABLE"), row("dome", "SERIOUS", "CAUTION"), row("crag", "NOT_RECOMMENDED", "SERIOUS")]}
        section = guides.day_section(day, "Saturday", open_=True)
        self.assertIn("1 look good, 0 need care, 1 needs microspikes, 1 to skip", section)
        self.assertIn('Only with microspikes</h3><p class="guide-note">Too icy for shoes alone.', section)
        self.assertLess(section.index('href="/?hike=dome"'), section.index("Better another day"))
        self.assertGreater(section.index('href="/?hike=crag"'), section.index("Better another day"))
        friday = datetime(2026, 11, 13, 9, 0, tzinfo=weather.TRAIL_TZ)
        page = guides.home_page({"days": [day], "missing": 0, "total": 3}, None, [], friday)
        self.assertIn("Better another day: Dome and Crag. With microspikes, 1 of them rates Caution.", page)
        email = guides.email_draft({"days": [day]}, self.site)["body"]
        self.assertIn("Only with microspikes (too icy for shoes alone): Dome.", email)
        self.assertIn("Better another day: Crag.", email)

    def test_a_day_with_nothing_good_shows_the_best_to_go_prepared_for_and_a_better_day(self):
        def row(i, miles, climb, level):
            return {"id": i, "name": i.title(), "miles": miles, "climb_ft": climb, "area": "Test Valley", "level": level,
                    "back_by": "1:00 PM", "reason": None if level == "FAVORABLE" else "Wet rock up high: wear boots with good tread and take the slabs slow."}
        def day(date, name, label, *rows):
            return {"date": date, "name": name, "label": label, "start": "8:00 AM", "hikes": list(rows)}
        friday = day("2026-11-13", "Friday, November 13", "Tomorrow", row("knob", 3.5, 1100, "CAUTION"), row("dome", 10.0, 4000, "SERIOUS"))
        saturday = day("2026-11-14", "Saturday, November 14", "Saturday", row("dome", 10.0, 4000, "NOT_RECOMMENDED"))
        sunday = day("2026-11-15", "Sunday, November 15", "Sunday", row("knob", 3.5, 1100, "FAVORABLE"))
        unrated = day("2026-11-16", "Monday, November 16", "Monday", {**row("knob", 3.5, 1100, "UNKNOWN"), "back_by": None})
        thursday = datetime(2026, 11, 12, 9, 0, tzinfo=weather.TRAIL_TZ)
        rated = {"days": [friday, saturday, sunday, unrated]}
        page = guides.home_page(rated, "2026-11-13", [], thursday)
        self.assertIn("Nothing rates Favorable tomorrow with an 8:00 AM start, but 1 hike rates Caution, for hikers who come prepared.", page)
        self.assertIn('class="home-pick careful" href="/?hike=knob"', page)
        self.assertIn("Something easy · go prepared", page)
        self.assertIn("Wet rock up high: wear boots with good tread and take the slabs slow.", page)
        self.assertIn('<a href="/?day=2026-11-15">Sunday</a> has 1 hike that looks good.', page)
        tough = guides.home_page(rated, "2026-11-14", [], thursday)
        self.assertIn("It's a tough day up high on Saturday", tough)
        self.assertIn("Sunday</a> has 1 hike", tough)
        self.assertNotIn("home-better", guides.home_page(rated, "2026-11-15", [], thursday))   # Sunday is good itself
        self.assertIn("aren't ready yet", guides.home_page(rated, "2026-11-16", [], thursday))

    def test_local_events_fill_a_day_that_isnt_for_the_mountains(self):
        events = {"calendars": {"test-area": {"name": "the Test Chamber's calendar", "url": "https://example.com/events"}},
                  "default_calendar": {"name": "Visit NH", "url": "https://example.com/nh"},
                  "events": [{"name": "Craft Market", "area": "test-area", "start": "2026-11-27", "end": "2026-11-29",
                              "hours": "10 AM to 3 PM", "where": "Opera House, Testville, NH", "why": "Local artisans.", "partner": True},
                             {"name": "Tree Lighting", "area": "other-area", "start": "2026-12-05", "end": "2026-12-05",
                              "hours": "4 PM", "where": "Elsewhere, NH", "why": "Lights."}]}
        (self.site / "data" / "events.json").write_text(json.dumps(events))
        found, calendar = guides.events_between("2026-11-28", "2026-11-28", {"test-area"}, self.site)
        self.assertEqual([ev["name"] for ev in found], ["Craft Market"])
        self.assertEqual(calendar["url"], "https://example.com/events")
        found, calendar = guides.events_between("2026-11-20", "2026-12-10", None, self.site)
        self.assertEqual([ev["name"] for ev in found], ["Craft Market", "Tree Lighting"])
        self.assertEqual(calendar["name"], "Visit NH")                                   # no area: the state's calendar
        self.assertEqual(guides.events_between("2026-11-30", "2026-12-04", None, self.site)[0], [])
        self.assertEqual(guides._event_dates(found[0]), "November 27 to 29")
        self.assertEqual(guides._event_dates(found[1]), "Saturday, December 5")
        self.assertEqual(guides._event_dates({"start": "2026-11-30", "end": "2026-12-02"}), "November 30 to December 2")
        section = guides.things_to_do("Coming up", found[:1], calendar, "Nothing yet.")
        self.assertIn('<div class="pick partner"><p class="pick-label">Local partner</p><h3>Craft Market</h3>', section)
        self.assertIn("November 27 to 29 · 10 AM to 3 PM · Opera House, Testville, NH", section)
        self.assertIn("dates=20261127%2F20261130", section)                     # the calendar's end day is the day after
        self.assertIn("destination=Craft+Market%2C+Opera+House%2C+Testville%2C+NH", section)
        self.assertIn('href="https://example.com/nh"', section)
        both = guides.things_to_do("Coming up", found, calendar, "Nothing yet.")
        self.assertIn('<span class="stop-name">Tree Lighting</span><span class="stop-meta">Saturday, December 5 · Elsewhere</span>', both)
        self.assertIn("Nothing yet.", guides.things_to_do("Coming up", [], None, "Nothing yet."))

    def test_home_can_narrow_to_where_you_are_staying(self):
        def row(i, miles, climb):
            return {"id": i, "name": i.title(), "miles": miles, "climb_ft": climb, "area": "Test Valley",
                    "level": "FAVORABLE", "back_by": "1:00 PM", "reason": None}
        town = {"name": "Testville", "short": "Testville", "center": (44.0, -71.5), "area": "test-area", "intro": "A test town."}
        day = {"date": "2026-10-31", "name": "Saturday, October 31", "label": "Saturday", "start": "8:00 AM",
               "hikes": [row("close", 3.0, 900), row("far", 3.5, 1000)]}
        hikes = [{"id": "close", "trailhead": [44.01, -71.5]}, {"id": "far", "trailhead": [45.0, -71.5]}]
        friday = datetime(2026, 10, 30, 9, 0, tzinfo=weather.TRAIL_TZ)
        with mock.patch.dict(guides.TOWNS, {"testville": town}):
            near = guides.home_page({"days": [day]}, None, hikes, friday, near="testville")
            anywhere = guides.home_page({"days": [day]}, None, hikes, friday, near="nowhere")   # unknown: everywhere
        self.assertIn("Where to hike near Testville on Saturday", near)
        self.assertIn('href="/?hike=close"', near)
        self.assertNotIn('href="/?hike=far"', near)
        self.assertIn("5 min drive", near)
        self.assertIn('href="/towns/testville"', near)
        self.assertIn('href="/?day=2026-10-31&amp;near=testville"', near)                  # the day tabs keep the place
        self.assertIn('href="/?hike=far"', anywhere)
        self.assertIn('aria-current="page">Anywhere</a>', anywhere)

    def test_outlook_and_refresh(self):
        with mock.patch.object(weather, "get_json", side_effect=self.fake_get):
            rated = guides.ratings(self.hikes, NOW, self.site)
            brief = guides.outlook(rated)
            self.assertEqual(brief["days"][0]["label"], "Today")
            self.assertIn(brief["days"][0]["hikes"]["test-loop"]["level"], widget.LEVEL_LABELS)
            with mock.patch.object(guides, "ratings", wraps=guides.ratings) as ratings, \
                    mock.patch.object(guides, "town", wraps=guides.town) as town:
                guides.refresh(self.hikes)
            self.assertTrue(ratings.call_args.kwargs["fresh"])
            self.assertEqual(town.call_count, len(guides.TOWNS))
        page = guides.lists_page("52")
        self.assertIn('src="/lists.js', page)
        self.assertIn('data-list="52"', page)
        self.assertIn("<h1 class=\"trail-title\">My 52 With a View</h1>", page)

    def test_after_hike_pick_is_family_owned_first(self):
        self.assertEqual(guides.after_hike_pick("test-loop", frontend_dir=self.site)["name"], "Mom's Kitchen")
        self.assertIsNone(guides.after_hike_pick("no-area", frontend_dir=self.site))

    def test_after_hike_pick_is_open_when_you_get_there(self):
        picks = json.loads((self.site / "data" / "food-picks.json").read_text())
        picks["areas"]["test-area"]["picks"][1]["closes"] = "14:00"     # Mom's Kitchen: breakfast and lunch only
        (self.site / "data" / "food-picks.json").write_text(json.dumps(picks))
        self.assertEqual(guides.after_hike_pick("test-loop", "12:30 PM", self.site)["name"], "Mom's Kitchen")
        self.assertEqual(guides.after_hike_pick("test-loop", "2:45 PM", self.site)["name"], "Chain Diner")
        self.assertEqual(guides._minutes("12:05 AM"), 5)
        self.assertEqual(guides._minutes("12:30 PM"), 750)

    def test_an_old_page_is_shown_while_a_new_one_is_drawn(self):
        made = []
        def make(now):
            made.append(now)
            return len(made)
        with mock.patch.object(guides.time, "monotonic", return_value=1000.0):
            self.assertEqual(guides._remember(("t",), make, NOW), 1)
        with mock.patch.object(guides.time, "monotonic", return_value=1000.0 + guides.CACHE_S - 1):
            self.assertEqual(guides._remember(("t",), make, NOW), 1)          # fresh: reused
        with mock.patch.object(guides.time, "monotonic", return_value=1000.0 + guides.CACHE_S + 1), \
                mock.patch.object(guides.threading, "Thread") as thread:
            self.assertEqual(guides._remember(("t",), make, NOW), 1)          # stale: shown, redrawn behind
            thread.assert_called_once()
        with mock.patch.object(guides.time, "monotonic", return_value=1000.0 + guides.STALE_MAX_S + 1):
            self.assertEqual(guides._remember(("t2",), make, NOW), 2)
            guides._refreshing.clear()
            self.assertEqual(guides._remember(("t",), make, NOW), 3)          # too old: drawn now

    def test_no_weekend_in_the_forecast_says_when_it_opens(self):
        with mock.patch.object(weather, "get_json", side_effect=self.fake_get), mock.patch.object(guides, "WEEKEND", ()):
            data = guides.weekend(self.hikes, NOW, self.site)
        self.assertEqual(data["days"], [])
        self.assertIn("open on Wednesday", guides.weekend_page(data))
        self.assertIn("from Thursday on", guides.email_draft(data)["body"])

    def test_weather_outage_is_noted_not_fatal(self):
        with mock.patch.object(weather, "get_json", side_effect=RuntimeError("down")):
            data = guides.weekend(self.hikes, NOW, self.site)
        self.assertEqual((data["days"], data["missing"]), ([], 1))
        self.assertIn("couldn't be rated", guides.weekend_page(data))

    def test_town_lists_nearby_hikes_food_family_first_and_swimmable_spots(self):
        town = {"name": "Testville", "short": "Testville", "center": tuple(self.entry["trailhead"]), "area": "test-area",
                "intro": "A test town."}
        with mock.patch.object(weather, "get_json", side_effect=self.fake_get), mock.patch.dict(guides.TOWNS, {"testville": town}):
            data = guides.town(self.hikes, "testville", NOW, self.site)
            page = guides.town_page(data)
        self.assertEqual([(h["id"], h["drive_min"], h["rated"]) for h in data["hikes"]], [("test-loop", 5, True)])
        self.assertEqual([p["name"] for p in data["food"]], ["Mom's Kitchen", "Chain Diner"])
        self.assertEqual([s["name"] for s in data["swims"]], ["Deep Pool"])
        self.assertIn("rated for today, starting 9:30 AM", page)
        self.assertIn("Family-owned", page)
        self.assertIn('aria-current="page">Testville</a>', page)                 # where you're staying, marked
        self.assertIn("Every hike near Testville", page)
        entries = [{**self.entry}]
        with mock.patch.dict(guides.TOWNS, {"testville": town}):
            index = guides.towns_page(None, {"days": [{"label": "Today", "name": "Tuesday, October 13", "date": "2026-10-13",
                                                       "hikes": [{"id": "test-loop", "level": "FAVORABLE"}]}]}, entries)
        self.assertIn("1 hike within 35 min · 1 looks good today", index)
        self.assertIn('href="/towns/testville"', index)
        self.assertIsNone(guides.town(self.hikes, "nowhere", NOW, self.site))


if __name__ == "__main__":
    unittest.main()
