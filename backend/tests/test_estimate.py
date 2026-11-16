"""Tests for estimating route sections from land cover and steepness."""
import unittest

from importer.estimate import (
    NEAR_ROCK_M,
    SCRAMBLE_GRADE,
    classify,
    estimate_sections,
    grades,
    on_rock,
    rock_outlines,
)

TREES, GRASS, ROCK, WATER, WETLAND = 10, 30, 60, 80, 90
WOODS = [TREES] * 9
LEDGE = [ROCK] * 7 + [TREES] * 2


class ClassifyTests(unittest.TestCase):
    def test_woods_are_shaded_trail_even_when_steep(self):
        self.assertEqual(classify(WOODS, None, 0.4, None), ("trail", "shade"))

    def test_open_rock_is_slab_or_scramble_by_steepness(self):
        self.assertEqual(classify(LEDGE, None, SCRAMBLE_GRADE - 0.01, None), ("slab", "open"))
        self.assertEqual(classify(LEDGE, None, SCRAMBLE_GRADE, None), ("scramble", "open"))

    def test_half_wooded_rock_is_partial(self):
        self.assertEqual(classify([TREES] * 5 + [ROCK] * 4, None, 0.05, None), ("slab", "partial"))

    def test_open_wetland_is_ordinary_ground(self):
        self.assertEqual(classify([WETLAND] * 9, None, 0.0, None), ("trail", "open"))

    def test_water_beside_the_trail_is_ignored(self):
        self.assertEqual(classify([WATER] * 5 + [TREES] * 4, None, 0.0, None), ("trail", "shade"))

    def test_tree_height_decides_where_it_has_data(self):
        # an opening the land cover map calls forest: a ledge in the woods
        self.assertEqual(classify(WOODS, 0.1, 0.05, None), ("slab", "open"))
        # tall trees over what the land cover map calls grass
        self.assertEqual(classify([GRASS] * 9, 0.9, 0.05, None), ("trail", "shade"))
        # an opening in wetland stays ordinary ground
        self.assertEqual(classify([WETLAND] * 9, 0.0, 0.0, None), ("trail", "open"))

    def test_trail_mapped_as_needing_hands_is_a_scramble(self):
        self.assertEqual(classify(WOODS, None, 0.0, "alpine_hiking"), ("scramble", "shade"))
        self.assertEqual(classify(WOODS, None, 0.0, "mountain_hiking"), ("trail", "shade"))

    def test_grade_is_measured_over_neighbors(self):
        profile = [[0.0, 1000], [0.05, 1000], [0.1, 1000], [0.15, 1132], [0.2, 1264]]
        self.assertAlmostEqual(grades(profile)[2], 264 / (0.2 * 5280))   # 0.1 mi either side


class SectionTests(unittest.TestCase):
    TAGS = {"name": "Ridge Trail", "highway": "path"}

    def estimate(self, covers, rise_ft=0, rock=(), summit_at=None, tree_shares=None, open_rock=()):
        """Sections for a route of 0.05 mi steps; summit_at puts a summit stop at that point, where
        the route turns from climbing to descending."""
        return self.estimate_with_notes(covers, rise_ft, rock, summit_at, tree_shares, open_rock)[0]

    def estimate_with_notes(self, covers, rise_ft=0, rock=(), summit_at=None, tree_shares=None, open_rock=()):
        n = len(covers)
        top = summit_at if summit_at is not None else n - 1
        profile = [[round(i * 0.05, 2), 1000 + rise_ft * min(i, 2 * top - i) / top] for i in range(n)]
        points = [(44.0 + i * 0.0007, -71.5) for i in range(n)]
        stops = [{"label": "Trailhead", "mi": 0.0}]
        if summit_at is not None:
            stops.append({"label": "Test Peak", "mi": profile[summit_at][0]})
        stops.append({"label": "Trailhead", "mi": profile[-1][0]})
        shares = list(tree_shares) if tree_shares is not None else [None] * n
        return estimate_sections(profile, points, covers, shares, [self.TAGS] * n, list(rock), stops, list(open_rock))

    def test_one_point_flicker_is_smoothed_away(self):
        sections = self.estimate([WOODS] * 6 + [LEDGE] + [WOODS] * 6)
        self.assertEqual([(s["surface"], s["sun"]) for s in sections], [("trail", "shade")])
        self.assertEqual(sections[0]["name"], "Woods on Ridge Trail")

    def test_runs_become_sections_that_cover_the_route(self):
        sections = self.estimate([WOODS] * 8 + [LEDGE] * 5 + [WOODS] * 8)
        self.assertEqual([s["surface"] for s in sections], ["trail", "slab", "trail"])
        self.assertEqual([s["until_mi"] for s in sections[:2]], [0.4, 0.65])
        self.assertEqual([s["above_treeline"] for s in sections], [False, True, False])

    def test_short_run_joins_its_longer_neighbor(self):
        half = [TREES] * 5 + [ROCK] * 4   # partial
        sections = self.estimate([WOODS] * 10 + [half] + [LEDGE] * 4)
        self.assertEqual([s["sun"] for s in sections], ["shade", "open"])

    def test_runs_of_a_tenth_of_a_mile_are_kept(self):
        sections = self.estimate([WOODS] * 8 + [LEDGE] * 2 + [WOODS] * 8)
        self.assertEqual([s["surface"] for s in sections], ["trail", "slab", "trail"])

    def test_names_mention_climbs(self):
        sections = self.estimate([WOODS] * 10 + [LEDGE] * 6, rise_ft=600)
        self.assertEqual([s["name"] for s in sections],
                         ["Woods on Ridge Trail, climbing", "Open ledges on Ridge Trail, climbing to Trailhead"])

    def test_sections_split_at_a_summit_even_in_unbroken_woods(self):
        sections = self.estimate([WOODS] * 21, rise_ft=500, summit_at=12)
        self.assertEqual([s["name"] for s in sections],
                         ["Woods on Ridge Trail, climbing to Test Peak", "Woods on Ridge Trail, descending from Test Peak"])
        self.assertEqual(sections[0]["until_mi"], 0.6)

    def test_short_pieces_never_join_across_a_summit(self):
        # a ledge point either side of the summit: each is too short alone, and they may not join up
        sections = self.estimate([WOODS] * 11 + [LEDGE] * 2 + [WOODS] * 8, rise_ft=500, summit_at=12)
        self.assertEqual([(s["surface"], s["until_mi"]) for s in sections], [("trail", 0.6), ("trail", 1.0)])


    def test_mapped_rock_overrides_the_satellite_trees(self):
        # a ledge the satellite sees as forest, mapped as bare rock around points 8 to 12
        ledge = [(44.0 + 7.5 * 0.0007, -71.501), (44.0 + 7.5 * 0.0007, -71.499),
                 (44.0 + 12.5 * 0.0007, -71.499), (44.0 + 12.5 * 0.0007, -71.501), (44.0 + 7.5 * 0.0007, -71.501)]
        sections = self.estimate([WOODS] * 21, rock=[ledge])
        self.assertEqual([(s["surface"], s["sun"]) for s in sections],
                         [("trail", "shade"), ("slab", "open"), ("trail", "shade")])

    def test_tree_height_finds_ledges_the_land_cover_map_misses(self):
        shares = [1.0] * 8 + [0.1] * 5 + [1.0] * 8
        sections = self.estimate([WOODS] * 21, tree_shares=shares)
        self.assertEqual([(s["surface"], s["sun"]) for s in sections],
                         [("trail", "shade"), ("slab", "open"), ("trail", "shade")])


    def test_open_rock_marked_by_hand_wins_in_the_woods(self):
        # a slide the maps draw as wooded trail, from 1,200 ft up to the summit, on the way up only
        slide = {"name": "North Slide", "trail": "Ridge Trail", "surface": "slab", "to": "Test Peak", "from_ft": 1200}
        sections = self.estimate([WOODS] * 21, rise_ft=500, summit_at=12, open_rock=[slide])
        self.assertEqual([(s["surface"], s["sun"]) for s in sections],
                         [("trail", "shade"), ("slab", "shade"), ("trail", "shade")])
        self.assertEqual(sections[1]["name"], "North Slide on Ridge Trail, climbing to Test Peak")

    def test_a_short_pitch_marked_by_hand_is_kept(self):
        # one point is too short for a section of its own and would be smoothed away; marked rock stays
        chimney = {"name": "The chimney", "trail": "Ridge Trail", "surface": "scramble", "to": "Test Peak",
                   "from_ft": 1120, "to_ft": 1130}   # the fourth point only, at 1,125 ft
        sections = self.estimate([WOODS] * 21, rise_ft=500, summit_at=12, open_rock=[chimney])
        self.assertEqual([s["surface"] for s in sections], ["trail", "scramble", "trail", "trail"])
        self.assertEqual(sections[1]["name"], "The chimney on Ridge Trail")

    def test_open_rock_on_another_trail_or_leg_matches_nothing_and_says_so(self):
        elsewhere = {"name": "Elsewhere", "trail": "Other Trail", "surface": "slab"}
        wrong_leg = {"name": "Wrong leg", "trail": "Ridge Trail", "surface": "slab", "to": "Nowhere"}
        sections, unmatched = self.estimate_with_notes([WOODS] * 21, open_rock=[elsewhere, wrong_leg])
        self.assertEqual([s["surface"] for s in sections], ["trail"])
        self.assertEqual(unmatched, ["Elsewhere", "Wrong leg"])


class MappedRockTests(unittest.TestCase):
    SQUARE = [(44.0, -71.5), (44.0, -71.499), (44.001, -71.499), (44.001, -71.5), (44.0, -71.5)]

    def test_inside_and_beside_count_but_not_farther(self):
        self.assertTrue(on_rock((44.0005, -71.4995), self.SQUARE))
        meters_per_degree_lon = 111_320 * 0.7193   # cos(44°)
        beside = -71.5 - (NEAR_ROCK_M - 3) / meters_per_degree_lon
        farther = -71.5 - (NEAR_ROCK_M + 10) / meters_per_degree_lon
        self.assertTrue(on_rock((44.0005, beside), self.SQUARE))
        self.assertFalse(on_rock((44.0005, farther), self.SQUARE))

    def test_unclosed_piece_counts_only_near_its_edge(self):
        piece = self.SQUARE[:3]
        self.assertFalse(on_rock((44.0005, -71.4995), piece[:2]))
        self.assertTrue(on_rock((44.0, -71.4995), piece))

    def test_outlines_come_from_ways_and_outer_members(self):
        ring = [{"lat": lat, "lon": lon} for lat, lon in self.SQUARE]
        elements = [
            {"type": "way", "tags": {"natural": "bare_rock"}, "geometry": ring},
            {"type": "relation", "tags": {"natural": "scree"}, "members": [
                {"role": "outer", "geometry": ring}, {"role": "inner", "geometry": ring[:3]}]},
            {"type": "way", "tags": {"natural": "wood"}, "geometry": ring},
        ]
        self.assertEqual(rock_outlines(elements), [self.SQUARE, self.SQUARE])


if __name__ == "__main__":
    unittest.main()
