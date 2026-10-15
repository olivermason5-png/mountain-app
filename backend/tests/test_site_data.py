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
            self.assertTrue(where["match"], hike)
            if "page" in where:
                self.assertRegex(where["page"], r"^peaks/[a-z0-9]+\.php$", hike)


if __name__ == "__main__":
    unittest.main()
