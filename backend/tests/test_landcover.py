"""Land cover tests on small map files written here, laid out like the real WorldCover files."""
import math
import struct
import unittest
import urllib.error
import zlib
from unittest import mock

from importer import landcover
from importer.landcover import GeoTiff, LandCoverError, fetch_land_cover, lzw_decode, tile_name

WEST, NORTH, STEP = -72.0, 45.0, 1 / 12000   # the real files' corner and 10 m pixel size


def tiled_tiff(pixels: bytes, width: int, height: int, block: int = 16, compression: int = 8,
               predictor: int = 1, big: bool = False) -> bytes:
    """A tiled, single-band, 8-bit GeoTIFF; compression 1 (none) or 8 (Deflate)."""
    o = "<"
    blocks = []
    for top in range(0, height, block):
        for left in range(0, width, block):
            rows = bytearray()
            for r in range(top, top + block):
                row = bytearray(pixels[r * width + left:r * width + min(left + block, width)] if r < height else b"")
                row += bytes(block - len(row))
                if predictor == 2:
                    row = bytearray([row[0]] + [(row[i] - row[i - 1]) & 0xFF for i in range(1, block)])
                rows += row
            blocks.append(zlib.compress(bytes(rows)) if compression == 8 else bytes(rows))

    offset_format, header_size = ("Q", 16) if big else ("I", 8)
    offsets, data = [], b""
    for b in blocks:
        offsets.append(header_size + len(data))
        data += b
    tags = [(256, 4, [width]), (257, 4, [height]), (258, 3, [8]), (259, 3, [compression]),
            (262, 3, [1]), (277, 3, [1]), (317, 3, [predictor]), (322, 4, [block]), (323, 4, [block]),
            (324, 16 if big else 4, offsets), (325, 4, [len(b) for b in blocks]),
            (33550, 12, [STEP, STEP, 0.0]), (33922, 12, [0.0, 0.0, 0.0, WEST, NORTH, 0.0])]
    formats = {3: "H", 4: "I", 12: "d", 16: "Q"}
    count_format, entry_size, inline = ("Q", 20, 8) if big else ("H", 12, 4)
    ifd_at = header_size + len(data)
    extra_at = ifd_at + struct.calcsize(count_format) + len(tags) * entry_size + struct.calcsize(offset_format)
    entries, extra = b"", b""
    for tag, kind, values in tags:
        packed = struct.pack(f"{o}{len(values)}{formats[kind]}", *values)
        if len(packed) <= inline:
            stored = packed.ljust(inline, b"\0")
        else:
            stored = struct.pack(o + offset_format, extra_at + len(extra))
            extra += packed
        entries += struct.pack(o + "HH" + offset_format, tag, kind, len(values)) + stored
    header = (b"II" + struct.pack(o + "HHHQ", 43, 8, 0, ifd_at) if big
              else b"II" + struct.pack(o + "HI", 42, ifd_at))
    return (header + data + struct.pack(o + count_format, len(tags)) + entries
            + struct.pack(o + offset_format, 0) + extra)


def sample_pixels(width: int, height: int) -> bytes:
    """Patches of land cover classes, so every block differs."""
    classes = (10, 20, 30, 60, 80, 100)
    return bytes(classes[(r // 5 + 2 * (c // 7) + r * c) % len(classes)] for r in range(height) for c in range(width))


def point_at(row: float, col: float) -> tuple[float, float]:
    return NORTH - row * STEP, WEST + col * STEP


class GeoTiffTests(unittest.TestCase):
    WIDTH, HEIGHT = 50, 37   # not whole blocks, as at the real files' edges

    def check(self, **layout):
        pixels = sample_pixels(self.WIDTH, self.HEIGHT)
        data = tiled_tiff(pixels, self.WIDTH, self.HEIGHT, **layout)
        image = GeoTiff(lambda offset, length: data[offset:offset + length])
        for r, c in [(0, 0), (self.HEIGHT - 1, self.WIDTH - 1), (17, 33), (36, 2)]:
            self.assertEqual(image.pixel(r, c), pixels[r * self.WIDTH + c], (r, c, layout))
        expected = [pixels[r * self.WIDTH + c] for r in (19, 20, 21) for c in (29, 30, 31)]
        self.assertEqual(image.window(point_at(20.5, 30.5)), expected)

    def test_layouts(self):
        for layout in ({}, {"compression": 1}, {"predictor": 2}, {"big": True}, {"big": True, "predictor": 2}):
            self.check(**layout)

    def test_window_is_cut_off_at_the_file_edge(self):
        data = tiled_tiff(sample_pixels(20, 20), 20, 20)
        image = GeoTiff(lambda offset, length: data[offset:offset + length])
        self.assertEqual(len(image.window(point_at(0.5, 0.5))), 4)

    def test_only_needed_blocks_are_downloaded_once(self):
        data = tiled_tiff(sample_pixels(self.WIDTH, self.HEIGHT), self.WIDTH, self.HEIGHT)
        reads = []
        image = GeoTiff(lambda offset, length: reads.append(length) or data[offset:offset + length])
        before = len(reads)
        image.window(point_at(5.5, 5.5))
        image.window(point_at(6.5, 6.5))
        self.assertEqual(len(reads) - before, 1)

    def test_other_files_are_refused_clearly(self):
        with self.assertRaisesRegex(LandCoverError, "isn't a TIFF"):
            GeoTiff(lambda offset, length: b"<html>not found</html>"[offset:offset + length])
        data = bytearray(tiled_tiff(sample_pixels(20, 20), 20, 20))
        at = data.index(struct.pack("<HHI", 259, 3, 1)) + 8
        data[at:at + 2] = struct.pack("<H", 50000)   # Zstandard, which this reader doesn't handle
        with self.assertRaisesRegex(LandCoverError, "compression 50000"):
            GeoTiff(lambda offset, length: bytes(data[offset:offset + length]))


class LzwTests(unittest.TestCase):
    def test_libtiff_sample(self):
        # "TOBEORNOTTOBEORTOBEORNOT", encoded by libtiff (through Pillow)
        encoded = bytes.fromhex("801509e422293ca44e2795205048342e0b0784c040")
        self.assertEqual(lzw_decode(encoded), b"TOBEORNOTTOBEORTOBEORNOT")

    def test_damaged_data_is_refused(self):
        with self.assertRaisesRegex(LandCoverError, "damaged"):
            lzw_decode(bytes.fromhex("80 3f ff ff"))


class FetchTests(unittest.TestCase):
    def test_tile_names_follow_the_southwest_corner(self):
        self.assertEqual(tile_name((43.88, -71.60)), "N42W072")
        self.assertEqual(tile_name((-0.5, 0.5)), "S03E000")

    def test_points_are_read_from_their_file(self):
        pixels = sample_pixels(60, 60)
        data = tiled_tiff(pixels, 60, 60)
        urls = set()

        def read(url, offset, length):
            urls.add(url)
            return data[offset:offset + length]

        windows = fetch_land_cover([point_at(10.5, 10.5), point_at(40.5, 50.5)], read)
        self.assertEqual(windows[0][4], pixels[10 * 60 + 10])
        self.assertEqual(windows[1][4], pixels[40 * 60 + 50])
        self.assertEqual(urls, {landcover.TILE_URL.format(name="N42W072")})

    def test_missing_file_gives_a_clear_error(self):
        missing = urllib.error.HTTPError("url", 404, "Not Found", None, None)
        with mock.patch("importer.landcover.urllib.request.urlopen", side_effect=missing):
            with self.assertRaisesRegex(RuntimeError, "no land cover file"):
                fetch_land_cover([(43.88, -71.60)])

    def test_server_ignoring_ranges_is_refused(self):
        whole_file = mock.MagicMock(status=200)
        whole_file.__enter__.return_value = whole_file
        with mock.patch("importer.landcover.urllib.request.urlopen", return_value=whole_file):
            with self.assertRaisesRegex(RuntimeError, "ignored a partial download"):
                fetch_land_cover([(43.88, -71.60)])


if __name__ == "__main__":
    unittest.main()
