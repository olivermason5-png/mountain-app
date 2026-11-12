"""Tree height tests, on small map files laid out like the Meta and WRI files."""
import math
import unittest
import urllib.error
from unittest import mock

from importer import canopy
from importer.canopy import fetch_tree_cover, quadkey, tree_share
from importer.geotiff import EARTH_RADIUS_M

from tests.test_geotiff import WEB_MERCATOR, tiled_tiff

LAT, LON = 43.91629, -71.57618   # on the Welch summit cone
PIXEL = 1.2                      # the real files' web-map pixel size, in map meters


class QuadkeyTests(unittest.TestCase):
    def test_digits_name_the_grid_square_at_each_zoom(self):
        self.assertEqual(quadkey((-0.5, 0.5), 1), "3")    # east and south of 0, 0
        self.assertEqual(quadkey((10, 10), 2), "12")
        # Bing Maps' tile system documentation: tile x 3, y 5 at level 3 is quadkey 213
        self.assertEqual(quadkey((-55.78, -22.5), 3), "213")
        self.assertEqual(len(quadkey((LAT, LON))), canopy.QUADKEY_ZOOM)


class TreeShareTests(unittest.TestCase):
    def test_share_of_trees_taller_than_a_person(self):
        self.assertEqual(tree_share([12.0, 15.5, 0.4, 1.0]), 0.5)

    def test_no_data_is_left_out(self):
        self.assertEqual(tree_share([12.0, math.nan, 255.0, 0.0]), 0.5)
        self.assertIsNone(tree_share([math.nan, 255.0]))


class FetchTests(unittest.TestCase):
    def woods_with_a_ledge(self):
        """Trees 20 m tall, with an open ledge (0.5 m) from the point's column east."""
        x = EARTH_RADIUS_M * math.radians(LON)
        y = EARTH_RADIUS_M * math.log(math.tan(math.pi / 4 + math.radians(LAT) / 2))
        heights = [0.5 if c >= 40 else 20.0 for r in range(80) for c in range(80)]
        return tiled_tiff(heights, 80, 80, code="f", block=32, geo_keys=WEB_MERCATOR,
                          corner=(x - 40.5 * PIXEL, y + 40.5 * PIXEL), step=PIXEL)

    def test_share_is_measured_around_each_point(self):
        data = self.woods_with_a_ledge()
        west = (LAT, LON - 25 * PIXEL / EARTH_RADIUS_M * 180 / math.pi)   # 25 pixels west: all woods
        shares = fetch_tree_cover([(LAT, LON), west], lambda url, offset, length: data[offset:offset + length])
        self.assertAlmostEqual(shares[0], 0.5, delta=0.1)    # the woods' edge, sampled every few meters
        self.assertEqual(shares[1], 1.0)

    def test_places_without_a_file_have_no_data(self):
        missing = urllib.error.HTTPError("url", 403, "Forbidden", None, None)
        with mock.patch("importer.geotiff.urllib.request.urlopen", side_effect=missing):
            self.assertEqual(fetch_tree_cover([(LAT, LON)]), [None])


if __name__ == "__main__":
    unittest.main()
