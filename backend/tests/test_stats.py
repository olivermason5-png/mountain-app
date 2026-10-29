"""Tests for the owner's private stats page."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import referrals, stats, visits


class StatsTests(unittest.TestCase):
    def test_key_must_be_set_and_match(self):
        self.assertFalse(stats.allowed("anything", key=""))
        self.assertFalse(stats.allowed(None, key="s3cret"))
        self.assertFalse(stats.allowed("wrong", key="s3cret"))
        self.assertTrue(stats.allowed("s3cret", key="s3cret"))

    def test_months_roll_over_years(self):
        self.assertEqual(stats.month_before("2026-01"), "2025-12")
        self.assertEqual(stats.month_after("2026-12"), "2027-01")
        self.assertEqual(stats.month_label("2026-10"), "October 2026")

    def test_page_shows_the_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db, hikes = root / "counts.sqlite", root / "hikes"
            hikes.mkdir()
            (hikes / "cannon.json").write_text("{}")
            (hikes / "index.json").write_text('{"hikes": [{"id": "cannon", "name": "Cannon Mountain"}]}')
            day = date(2026, 10, 14)
            for kind in ("new", "new", "returning"):
                visits.record(kind, db_path=db, day=day)
            visits.record_hike("cannon", hikes, db_path=db, day=day)
            area, place = next(iter(referrals.known_places()))
            referrals.record(area, place, "directions", db_path=db, today=day)
            data = stats.numbers("2026-10", hikes, db_path=db, day=day)
            page = stats.page(data, "k<1>", "2026-10", kept=False)
        self.assertEqual(data["weeks"][0]["total"], 3)
        self.assertIn("Cannon Mountain", page)
        self.assertIn(place.replace("&", "&amp;").replace("'", "&#x27;"), page)
        self.assertIn("start over every time", page)
        self.assertIn("key=k&lt;1&gt;", page)
        self.assertIn("noindex", page)
        self.assertNotIn("November 2026", page)   # no link to a month that hasn't happened
        self.assertNotIn("start over", stats.page(data, "k", "2026-10", kept=True))


if __name__ == "__main__":
    unittest.main()
