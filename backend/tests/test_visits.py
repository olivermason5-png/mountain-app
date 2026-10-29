"""Tests for the weekly count of new and returning visits."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import visits


class VisitTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = Path(self.folder.name) / "counts.sqlite"

    def tearDown(self):
        self.folder.cleanup()

    def visit(self, kind, day):
        return visits.record(kind, db_path=self.db, day=day)

    def test_weeks_start_on_monday(self):
        self.assertEqual(visits.week_of(date(2026, 10, 15)), "2026-10-12")  # a Thursday
        self.assertEqual(visits.week_of(date(2026, 10, 12)), "2026-10-12")
        self.assertEqual(visits.week_of(date(2026, 10, 18)), "2026-10-12")  # Sunday ends the week

    def test_counts_by_week_and_kind(self):
        for _ in range(3):
            self.visit("new", date(2026, 10, 13))
        self.visit("returning", date(2026, 10, 17))
        self.visit("new", date(2026, 10, 6))
        rows = visits.report(3, db_path=self.db, day=date(2026, 10, 15))
        self.assertEqual(rows, [
            {"week": "2026-10-12", "new": 3, "returning": 1, "total": 4, "returning_pct": 25},
            {"week": "2026-10-05", "new": 1, "returning": 0, "total": 1, "returning_pct": 0},
            {"week": "2026-09-28", "new": 0, "returning": 0, "total": 0, "returning_pct": 0},
        ])

    def test_unknown_kinds_are_not_counted(self):
        self.assertFalse(self.visit("bot", date(2026, 10, 13)))
        self.assertEqual(visits.report(1, db_path=self.db, day=date(2026, 10, 13))[0]["total"], 0)

    def test_only_weekly_totals_are_stored(self):
        self.visit("new", date(2026, 10, 13))
        db = visits.connect(self.db)
        columns = [row[1] for row in db.execute("PRAGMA table_info(visits)")]
        db.close()
        self.assertEqual(columns, ["week", "kind", "count"])


class HikeViewTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.db, self.hikes = root / "counts.sqlite", root / "hikes"
        self.hikes.mkdir()
        for hike in ("cannon", "welch-dickey"):
            (self.hikes / f"{hike}.json").write_text("{}")
        (self.hikes / "index.json").write_text(
            '{"hikes": [{"id": "cannon", "name": "Cannon Mountain"}, {"id": "welch-dickey", "name": "Welch-Dickey Loop"}]}')

    def tearDown(self):
        self.folder.cleanup()

    def open(self, hike, day=date(2026, 10, 13)):
        return visits.record_hike(hike, self.hikes, db_path=self.db, day=day)

    def test_counts_by_month_with_names_most_first(self):
        self.open("welch-dickey")
        self.open("cannon")
        self.open("cannon")
        self.open("cannon", date(2026, 9, 30))
        self.assertEqual(visits.hike_report("2026-10", self.hikes, self.db), [
            {"hike": "cannon", "name": "Cannon Mountain", "count": 2},
            {"hike": "welch-dickey", "name": "Welch-Dickey Loop", "count": 1}])
        self.assertEqual(visits.hike_report("2026-09", self.hikes, self.db)[0]["count"], 1)

    def test_only_built_hikes_are_counted(self):
        self.assertFalse(self.open("not-built"))
        self.assertFalse(self.open("../index"))
        self.assertFalse(self.open(""))
        self.assertEqual(visits.hike_report("2026-10", self.hikes, self.db), [])


if __name__ == "__main__":
    unittest.main()
