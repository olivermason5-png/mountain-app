"""Land cover tests, on small map files laid out like the real WorldCover files."""
import unittest
import urllib.error
from unittest import mock

from importer import landcover
from importer.landcover import fetch_land_cover, tile_name

from tests.test_geotiff import point_at, sample_classes, tiled_tiff


class LandCoverTests(unittest.TestCase):
    def test_tile_names_follow_the_southwest_corner(self):
        self.assertEqual(tile_name((43.88, -71.60)), "N42W072")
        self.assertEqual(tile_name((-0.5, 0.5)), "S03E000")

    def test_points_are_read_from_their_file(self):
        values = sample_classes(60, 60)
        data = tiled_tiff(values, 60, 60)
        urls = set()

        def read(url, offset, length):
            urls.add(url)
            return data[offset:offset + length]

        windows = fetch_land_cover([point_at(10.5, 10.5), point_at(40.5, 50.5)], read)
        self.assertEqual(windows[0][4], values[10 * 60 + 10])
        self.assertEqual(windows[1][4], values[40 * 60 + 50])
        self.assertEqual(urls, {landcover.TILE_URL.format(name="N42W072")})

    def test_missing_file_gives_a_clear_error(self):
        missing = urllib.error.HTTPError("url", 404, "Not Found", None, None)
        with mock.patch("importer.geotiff.urllib.request.urlopen", side_effect=missing):
            with self.assertRaisesRegex(RuntimeError, "no map file"):
                fetch_land_cover([(43.88, -71.60)])


if __name__ == "__main__":
    unittest.main()
