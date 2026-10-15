"""Tests for reading conditions from trail reports, using reports written the way hikers write them."""
import unittest

from app import conditions

WELCH = {
    "surface": "Dry Trail, Wet/Slippery Rock",
    "water": "One trivial stream crossing near trailhead",
    "parking": "Only a few cars in a big lot at 10am on a Wednesday",
    "comments": ("The ascent up Welch includes a number of moderately steep long slabs, making the counter-clockwise "
                 "route a good AMC guidebook recommendation to follow. This was a perfect leaf season day with vibrant "
                 "full foliage. We lost the trail somehow after we hit the col's nadir and ending up with a bit of a "
                 "traverse through the woods on a pseudo-trail and then short bushwhack to the Dickey summit.\n"
                 "Traction would be essential if there is any ice on the slabs whatsoever. Great hike!"),
}


def labels(fields):
    return [t["label"] for t in conditions.read(fields)["tags"]]


class ReadTests(unittest.TestCase):
    def test_advice_about_ice_is_not_ice(self):
        found = conditions.read(WELCH)
        self.assertNotIn("Ice", labels(WELCH))
        self.assertEqual((found["ground_best"], found["ground_worst"]), ("DRY", "WET"))
        self.assertIn("Bring traction", labels(WELCH))
        self.assertIn("Easy crossings", labels(WELCH))
        self.assertIn("Hard to follow", labels(WELCH))

    def test_ticked_boxes_always_count(self):
        found = conditions.read({"surface": "Dry Trail, Ice - Black, Mud - Minor/Avoidable"})
        self.assertEqual(labels({"surface": "Dry Trail, Ice - Black, Mud - Minor/Avoidable"}), ["Ice", "Mud", "Dry trail"])
        self.assertEqual(found["ground_worst"], "ICE")

    def test_denials_and_ice_free_dont_count(self):
        text = {"comments": "No ice yet on the ledges, and the trail was snow-free. Not icy at all."}
        self.assertEqual(labels(text), [])

    def test_what_hikers_did_counts(self):
        text = {"comments": "We wore microspikes on the summit cone. Lots of mud near the bottom though. "
                            "Trees down across the trail after the storm."}
        self.assertEqual(labels(text), ["Traction used", "Mud", "Blowdowns"])
        self.assertEqual(conditions.read(text)["ground_worst"], "SNOW")

    def test_packing_gear_just_in_case_isnt_advice(self):
        text = {"comments": "We weren't sure what conditions would be up top, so we packed spikes and puffers. "
                            "The trails were jam packed as expected."}
        self.assertEqual(labels(text), ["Busy"])

    def test_wet_trail_is_dropped_beside_slippery_rock(self):
        self.assertEqual(labels({"surface": "Wet Trail, Wet/Slippery Rock"}), ["Slippery rock"])

    def test_summaries_are_short_and_ours(self):
        long_report = {"surface": "Dry Trail, Ice - Black, Snow - Packed, Mud, Wet/Slippery Rock",
                       "comments": "Blowdowns everywhere. Lost the trail twice. Crowded lot. Bugs were bad. Very windy."}
        for fields in (WELCH, long_report, {"comments": "Lovely day."}):
            text = conditions.read(fields)["summary"]
            self.assertLessEqual(len(text), conditions.SUMMARY_MAX, text)
            self.assertTrue(text.endswith("."), text)
        self.assertEqual(conditions.read({"comments": "Lovely day."})["summary"], "No conditions noted.")
        self.assertEqual(conditions.read(WELCH)["summary"].split(".")[0],
                         "Dry in places, with slippery rock and trail hard to follow in spots")


if __name__ == "__main__":
    unittest.main()
