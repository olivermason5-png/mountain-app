"""Tests for counting hikers sent to recommended places."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import referrals

PICKS = {"areas": {
    "notch": {"picks": [{"name": "Trail Diner", "beer_trail": False}, {"name": "Notch Brewing", "beer_trail": True}],
              "breweries": [{"name": "Notch Brewing", "beer_trail": True}, {"name": "Valley Taproom", "beer_trail": False}]},
    "lake": {"picks": [{"name": "Lake Grill", "beer_trail": False}], "breweries": []},
}, "hikes": {}}


class ReferralTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.picks = Path(self.folder.name) / "food-picks.json"
        self.picks.write_text(json.dumps(PICKS))
        self.db = Path(self.folder.name) / "referrals.sqlite"
        referrals._places.update(version=None, known={})

    def tearDown(self):
        self.folder.cleanup()

    def click(self, area, place, action="directions", today=date(2026, 11, 3)):
        return referrals.record(area, place, action, db_path=self.db, picks_file=self.picks, today=today)

    def test_counts_add_up_by_month_place_and_action(self):
        for _ in range(3):
            self.assertTrue(self.click("notch", "Valley Taproom"))
        self.assertTrue(self.click("notch", "Valley Taproom", "calendar"))
        self.assertTrue(self.click("notch", "Trail Diner"))
        self.assertTrue(self.click("notch", "Trail Diner", today=date(2026, 12, 1)))
        rows = referrals.report("2026-11", db_path=self.db, picks_file=self.picks)
        self.assertEqual(rows, [
            {"place": "Valley Taproom", "kind": "beer", "area": "notch", "directions": 3, "calendar": 1, "total": 4},
            {"place": "Trail Diner", "kind": "food", "area": "notch", "directions": 1, "calendar": 0, "total": 1},
        ])
        self.assertEqual(referrals.report("2026-12", db_path=self.db, picks_file=self.picks)[0]["total"], 1)

    def test_breweries_count_as_beer(self):
        self.click("notch", "Notch Brewing")
        self.assertEqual(referrals.report("2026-11", db_path=self.db, picks_file=self.picks)[0]["kind"], "beer")

    def test_unknown_places_areas_and_actions_are_not_counted(self):
        self.assertFalse(self.click("notch", "Made Up Bar"))
        self.assertFalse(self.click("lake", "Valley Taproom"))  # a real place, but not listed for that area
        self.assertFalse(self.click("notch", "Valley Taproom", "share"))
        self.assertEqual(referrals.report("2026-11", db_path=self.db, picks_file=self.picks), [])

    def test_only_totals_are_stored(self):
        self.click("notch", "Valley Taproom")
        db = referrals.connect(self.db)
        columns = [row[1] for row in db.execute("PRAGMA table_info(clicks)")]
        db.close()
        self.assertEqual(columns, ["month", "area", "place", "action", "count"])

    def test_list_changes_are_picked_up_without_a_restart(self):
        self.assertFalse(self.click("lake", "New Pub"))
        changed = json.loads(json.dumps(PICKS))
        changed["areas"]["lake"]["picks"].append({"name": "New Pub", "beer_trail": False})
        self.picks.write_text(json.dumps(changed))
        referrals._places["version"] = None  # some file systems keep times to the second
        self.assertTrue(self.click("lake", "New Pub"))

    def test_every_place_on_the_real_lists_can_be_counted(self):
        known = referrals.known_places()
        data = json.loads(referrals.PICKS_FILE.read_text(encoding="utf-8"))
        for area, info in data["areas"].items():
            for place in info["picks"] + info["breweries"]:
                self.assertIn((area, place["name"]), known)


class TrailReportClickTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = Path(self.folder.name) / "counts.sqlite"
        self.links = Path(self.folder.name) / "trail-reports.json"
        self.links.write_text(json.dumps({"hikes": {"washington": {}, "cannon": {}}}))

    def tearDown(self):
        self.folder.cleanup()

    def click(self, hike, action, day=date(2026, 10, 20)):
        return referrals.record_trail_report(hike, action, db_path=self.db, links_file=self.links, today=day)

    def test_counts_by_month_hike_and_action(self):
        for _ in range(3):
            self.assertTrue(self.click("washington", "read"))
        self.click("washington", "post")
        self.click("cannon", "read")
        self.click("cannon", "read", day=date(2026, 11, 2))
        self.assertEqual(referrals.trail_report_totals("2026-10", db_path=self.db), [
            {"hike": "washington", "read": 3, "post": 1, "total": 4},
            {"hike": "cannon", "read": 1, "post": 0, "total": 1}])

    def test_unknown_hike_or_action_isnt_counted(self):
        self.assertFalse(self.click("made-up", "read"))
        self.assertFalse(self.click("washington", "share"))
        self.assertEqual(referrals.trail_report_totals("2026-10", db_path=self.db), [])


if __name__ == "__main__":
    unittest.main()
