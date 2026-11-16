"""Checks on the hand-kept data files the page reads."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class TrailReportLinkTests(unittest.TestCase):
    def test_every_hike_links_to_its_trail_reports(self):
        hikes = {h["id"] for h in json.loads((ROOT / "backend/importer/hikes.json").read_text(encoding="utf-8"))["hikes"]}
        links = json.loads((ROOT / "frontend/data/trail-reports.json").read_text(encoding="utf-8"))["hikes"]
        self.assertEqual(set(links), hikes)
        for hike, where in links.items():
            self.assertTrue(where["name"], hike)
            self.assertEqual(("page" in where) + ("search" in where), 1, hike)
            if "page" in where:
                self.assertRegex(where["page"], r"^peaks/[a-z0-9]+\.php$", hike)



class OpenRockTests(unittest.TestCase):
    def test_hand_marked_rock_names_the_hikes_own_trails_and_stops(self):
        for hike in json.loads((ROOT / "backend/importer/hikes.json").read_text(encoding="utf-8"))["hikes"]:
            stops = {w["label"] for w in hike["waypoints"][1:]}
            for rock in hike.get("open_rock", []):
                with self.subTest(hike=hike["id"], rock=rock["name"]):
                    self.assertIn(rock["trail"], hike["trails"])
                    self.assertIn(rock["surface"], ("slab", "scramble"))
                    legs = rock.get("to", [])
                    self.assertLessEqual(set([legs] if isinstance(legs, str) else legs), stops)
                    self.assertLess(rock.get("from_ft", 0), rock.get("to_ft", 7000))


class EventTests(unittest.TestCase):
    def test_events_are_in_known_areas_with_real_dates(self):
        from datetime import date
        areas = json.loads((ROOT / "frontend/data/food-picks.json").read_text(encoding="utf-8"))["areas"]
        data = json.loads((ROOT / "frontend/data/events.json").read_text(encoding="utf-8"))
        self.assertTrue(set(data["calendars"]) <= set(areas))
        self.assertTrue(data["default_calendar"]["url"].startswith("https://"))
        for ev in data["events"]:
            self.assertIn(ev["area"], areas, ev["name"])
            self.assertLessEqual(date.fromisoformat(ev["start"]), date.fromisoformat(ev["end"]), ev["name"])
            for key in ("hours", "where", "why"):
                self.assertTrue(ev[key], f"{ev['name']}: {key}")


class SponsorTests(unittest.TestCase):
    def test_partners_are_hand_picked_places_in_their_area(self):
        picks = json.loads((ROOT / "frontend/data/food-picks.json").read_text(encoding="utf-8"))["areas"]
        sponsors = json.loads((ROOT / "frontend/data/sponsors.json").read_text(encoding="utf-8"))["areas"]
        for area, sponsor in sponsors.items():
            self.assertIn(area, picks)
            self.assertIn(sponsor["place"], {p["name"] for p in picks[area]["picks"]}, area)
            self.assertLessEqual(set(sponsor), {"place", "offer", "website"}, area)


class My48Tests(unittest.TestCase):
    def test_the_48_are_all_there_and_each_has_a_hike_on_the_site(self):
        hikes = {h["id"] for h in json.loads((ROOT / "backend/importer/hikes.json").read_text(encoding="utf-8"))["hikes"]}
        peaks = json.loads((ROOT / "frontend/data/nh48.json").read_text(encoding="utf-8"))["peaks"]
        self.assertEqual(len(peaks), 48)
        self.assertEqual(len({p["name"] for p in peaks}), 48)
        self.assertEqual([p["ft"] for p in peaks], sorted((p["ft"] for p in peaks), reverse=True))
        for p in peaks:
            self.assertTrue(p["hikes"] and set(p["hikes"]) <= hikes, p["name"])


    def test_the_52_with_a_view_are_all_there_and_their_hikes_exist(self):
        hikes = {h["id"] for h in json.loads((ROOT / "backend/importer/hikes.json").read_text(encoding="utf-8"))["hikes"]}
        peaks = json.loads((ROOT / "frontend/data/nh52wav.json").read_text(encoding="utf-8"))["peaks"]
        self.assertEqual(len(peaks), 52)
        self.assertEqual(len({p["name"] for p in peaks}), 52)
        self.assertEqual([p["ft"] for p in peaks], sorted((p["ft"] for p in peaks), reverse=True))
        for p in peaks:
            self.assertLessEqual(set(p["hikes"]), hikes, p["name"])
            self.assertLess(p["ft"], 4000, p["name"])

if __name__ == "__main__":
    unittest.main()
