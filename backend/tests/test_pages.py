"""Tests for what search engines and link previews see: hike titles and summaries, sitemap and robots.txt."""
import json
import tempfile
import unittest
from pathlib import Path

from app import pages

INDEX = '<html><head>\n  <title>Peak conditions</title>\n</head><body>Your plan</body></html>'
HIKE = {"id": "welch-dickey", "name": "Welch-Dickey Loop", "kind": "summit", "region": "White Mountains",
        "high_point_ft": 2734, "route": {"profile": [[0, 1000], [4.36, 1100]]}}


class PageTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "welch-dickey.json").write_text(json.dumps(HIKE))
        (self.dir / "index.json").write_text(json.dumps({"hikes": [{"id": "welch-dickey"}, {"id": "not-built"}]}))

    def test_a_hike_page_gets_its_own_title_summary_and_address(self):
        html = pages.page(INDEX, pages.load_hike(self.dir, "welch-dickey"))
        self.assertIn("<title>Welch-Dickey Loop conditions today | Live Free or Hike</title>", html)
        self.assertIn("a 4.4 mi hike in the White Mountains, topping out at 2,734 ft", html)
        self.assertIn(f'<link rel="canonical" href="{pages.SITE_URL}/?hike=welch-dickey">', html)
        self.assertIn('<meta property="og:title" content="Welch-Dickey Loop conditions today', html)
        self.assertNotIn("Peak conditions", html)
        self.assertIn("Your plan", html)

    def test_water_hikes_are_walks_without_a_high_point(self):
        pond = {**HIKE, "name": "Lonesome Lake", "kind": "water"}
        summary = pages.hike_summary(pond)
        self.assertIn("a 4.4 mi walk in the White Mountains.", summary)
        self.assertNotIn("topping out", summary)

    def test_home_unknown_and_odd_ids_get_the_site_title(self):
        for hike_id in (None, "", "no-such-hike", "../welch-dickey", "welch dickey"):
            self.assertIsNone(pages.load_hike(self.dir, hike_id), hike_id)
        html = pages.page(INDEX, None)
        self.assertIn(f"<title>{pages.HOME_TITLE}</title>", html)
        self.assertIn(f'<link rel="canonical" href="{pages.SITE_URL}/">', html)

    def test_names_are_escaped(self):
        html = pages.page(INDEX, {**HIKE, "name": 'Artist\'s Bluff & "Bald"'})
        self.assertIn("Artist&#x27;s Bluff &amp; &quot;Bald&quot;", html)

    def test_sitemap_lists_home_and_each_built_hike(self):
        xml = pages.sitemap(self.dir)
        self.assertIn(f"<loc>{pages.SITE_URL}/</loc>", xml)
        self.assertIn(f"<loc>{pages.SITE_URL}/?hike=welch-dickey</loc><lastmod>", xml)
        self.assertNotIn("not-built", xml)
        self.assertIn(f"<loc>{pages.SITE_URL}/weekend</loc>", pages.sitemap(self.dir, ("/weekend",)))

    def test_the_real_page_has_the_title_that_gets_filled_in(self):
        index = Path(__file__).resolve().parents[2] / "frontend" / "index.html"
        self.assertEqual(index.read_text(encoding="utf-8").count(pages.TITLE_TAG), 1)
        self.assertEqual(index.read_text(encoding="utf-8").count(pages.SIGNUP_MARK), 1)

    def test_the_signup_box_goes_where_the_page_marks_it(self):
        page = pages.page(f"{pages.TITLE_TAG}<main>{pages.SIGNUP_MARK}</main>", None, "<aside>Sign up</aside>")
        self.assertIn("<main><aside>Sign up</aside></main>", page)

    def test_robots_points_to_the_sitemap(self):
        self.assertIn(f"Sitemap: {pages.SITE_URL}/sitemap.xml", pages.robots())
        self.assertIn("Disallow: /stats", pages.robots())


if __name__ == "__main__":
    unittest.main()
