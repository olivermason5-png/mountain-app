"""Tests for the New England Trail Conditions report previews."""
import os
import unittest
from unittest import mock

from app import netc

REPORT = """<html><body><table>
<tr><td><img src="peak.gif"></td><td><b>Peaks</b></td><td><b>Welch, Dickey, NH</b></td></tr>
<tr><td><img src="hiker.gif"></td><td><b>Trails:</b></td><td><b>Welch-Dickey loop</b></td></tr>
<tr><td><img src="cal.gif"></td><td><b>Date of Hike:</b></td><td><b>Wednesday, October 14, 2026</b></td></tr>
<tr><td><img src="list.gif"></td><td>Surface Conditions:</td><td>Dry Trail, Wet/Slippery Rock</td></tr>
<tr><td><img src="gear.gif"></td><td>Recommended Equipment:</td><td></td></tr>
<tr><td><img src="talk.gif"></td><td>Comments:</td><td>The ascent up Welch includes long slabs &amp; great views.<br>Traction would be essential if there is any ice.</td></tr>
<tr><td><img src="user.gif"></td><td>Name:</td><td>johni</td></tr>
</table></body></html>"""

LISTING = """<table>
<tr><td><a href="viewreport.php?entryid=83363">Mt. Washington</a></td><td><a href="viewreport.php?entryid=83363">more</a></td></tr>
<tr><td><a href="https://www.newenglandtrailconditions.com/nh/viewreport.php?entryid=83350">Welch</a></td></tr>
<tr><td><a href="../vt/viewreport.php?entryid=90001">Camel's Hump</a></td></tr>
</table>"""


class ParseTests(unittest.TestCase):
    def test_report_fields_are_read_from_their_labels(self):
        fields = netc.parse_report(REPORT)
        self.assertEqual(fields["peaks"], "Welch, Dickey, NH")
        self.assertEqual(fields["trails"], "Welch-Dickey loop")
        self.assertEqual(fields["hiked"], "Wednesday, October 14, 2026")
        self.assertEqual(fields["surface"], "Dry Trail, Wet/Slippery Rock")
        self.assertEqual(fields["comments"],
                         "The ascent up Welch includes long slabs & great views.\nTraction would be essential if there is any ice.")
        self.assertEqual(fields["name"], "johni")

    def test_preview_has_our_summary_not_the_hikers_words(self):
        card = netc.preview("u", netc.parse_report(REPORT))
        self.assertEqual(card["hiked_on"], "2026-10-14")
        self.assertEqual(netc.hiked_date("sometime last week"), None)
        self.assertNotIn("comments", card)
        self.assertNotIn("slabs & great views", card["summary"])
        self.assertLess(len(card["summary"]), 100)
        self.assertEqual((card["ground_best"], card["ground_worst"]), ("DRY", "WET"))

    def test_report_links_keep_page_order_without_repeats(self):
        self.assertEqual(netc.report_urls(LISTING), [
            "https://www.newenglandtrailconditions.com/nh/viewreport.php?entryid=83363",
            "https://www.newenglandtrailconditions.com/nh/viewreport.php?entryid=83350",
            "https://www.newenglandtrailconditions.com/vt/viewreport.php?entryid=90001",
        ])

    def test_list_urls(self):
        self.assertEqual(netc.list_url({"page": "peaks/nhmtwashington.php"}),
                         "https://www.newenglandtrailconditions.com/peaks/nhmtwashington.php")
        self.assertEqual(netc.list_url({"search": "mt chocorua"}),
                         "https://www.newenglandtrailconditions.com/inputsearchlist.php?searchstate=nh&searchstring=mt+chocorua")


class AboutTests(unittest.TestCase):
    def test_only_reports_about_the_hike_count(self):
        monadnock = {"match": ["Monadnock"], "exclude": ["Pack Monadnock", "Little Monadnock"]}
        self.assertTrue(netc.about("Mt. Monadnock, NH", monadnock))
        self.assertFalse(netc.about("North Pack Monadnock, NH", monadnock))
        self.assertFalse(netc.about("Mt. Watatic, MA", monadnock))
        self.assertTrue(netc.about("Welch, Dickey, NH", {"match": ["Welch", "Dickey"]}))


class LatestTests(unittest.TestCase):
    def setUp(self):
        netc._lists.clear()
        netc._reports.clear()

    def test_reads_at_most_five_and_caches_for_an_hour(self):
        listing = "".join(f'<a href="viewreport.php?entryid={n}">r</a>' for n in range(1, 9))
        pages = mock.Mock(side_effect=lambda url: listing if "peaks/" in url else REPORT)
        clock = mock.Mock(return_value=1000.0)
        with mock.patch.object(netc, "fetch", pages):
            first = netc.latest("washington", now=clock)
            self.assertEqual(len(first["reports"]), 5)
            self.assertEqual(pages.call_count, 6)  # the list, then five reports
            clock.return_value = 1000.0 + 1800
            netc.latest("washington", now=clock)
            self.assertEqual(pages.call_count, 6)  # within the hour: nothing fetched
            clock.return_value = 1000.0 + 3601
            netc.latest("washington", now=clock)
            self.assertEqual(pages.call_count, 7)  # the list again; known reports aren't re-read
        self.assertEqual(first["source"], "New England Trail Conditions")
        self.assertFalse(first["reports"][0]["about_hike"])  # the sample report is about Welch, not Washington
        self.assertTrue(first["link"].endswith("peaks/nhmtwashington.php"))

    def test_unknown_hike(self):
        with self.assertRaises(KeyError):
            netc.latest("no-such-hike")

    def test_off_unless_turned_on(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(netc.enabled())
        with mock.patch.dict(os.environ, {"NETC_REPORTS": "on"}):
            self.assertTrue(netc.enabled())


if __name__ == "__main__":
    unittest.main()
