"""Map file reading tests on small GeoTIFFs written here.

The writer below lays files out like the real map files: in tiles, classic TIFF or BigTIFF.
Strips of rows, LZW and every predictor were also checked against files written by libtiff,
the reference TIFF library, which isn't available to these tests.
"""
import math
import struct
import unittest
import urllib.error
import zlib
from unittest import mock

from importer.geotiff import (
    EARTH_RADIUS_M,
    GeoTiff,
    MapFileError,
    MissingFile,
    lzw_decode,
    read_range,
)

GEOGRAPHIC = (1, 1, 0, 2, 1024, 0, 1, 2, 2048, 0, 1, 4326)
WEB_MERCATOR = (1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, 3857)
WEST, NORTH, STEP = -72.0, 45.0, 1 / 12000   # the land cover files' corner and 10 m pixel size


def tiled_tiff(values: list, width: int, height: int, *, code: str = "B", block: int = 16,
               compression: int = 8, predictor: int = 1, big: bool = False, geo_keys: tuple = GEOGRAPHIC,
               corner: tuple = (WEST, NORTH), step: float = STEP) -> bytes:
    """A tiled, single-band GeoTIFF of 8-bit whole numbers (code "B") or 32-bit decimals ("f"),
    with compression 1 (none) or 8 (Deflate) and predictor 1, 2 (whole numbers) or 3 (decimals)."""
    o, size = "<", struct.calcsize(code)
    blocks = []
    for top in range(0, height, block):
        for left in range(0, width, block):
            rows = bytearray()
            for r in range(top, top + block):
                row = [values[r * width + c] if r < height and c < width else 0 for c in range(left, left + block)]
                if predictor == 2:
                    row = [row[0]] + [(row[i] - row[i - 1]) & 0xFF for i in range(1, block)]
                if predictor == 3:   # byte planes, most significant first, then byte differences
                    whole = struct.pack(f">{block}{code}", *row)
                    planes = bytes(whole[k * size + p] for p in range(size) for k in range(block))
                    rows += bytes([planes[0]] + [(planes[i] - planes[i - 1]) & 0xFF for i in range(1, len(planes))])
                else:
                    rows += struct.pack(f"{o}{block}{code}", *row)
            blocks.append(zlib.compress(bytes(rows)) if compression == 8 else bytes(rows))

    offset_format, header_size = ("Q", 16) if big else ("I", 8)
    offsets, data = [], b""
    for b in blocks:
        offsets.append(header_size + len(data))
        data += b
    tags = [(256, 4, [width]), (257, 4, [height]), (258, 3, [8 * size]), (259, 3, [compression]),
            (262, 3, [1]), (277, 3, [1]), (317, 3, [predictor]), (322, 4, [block]), (323, 4, [block]),
            (324, 16 if big else 4, offsets), (325, 4, [len(b) for b in blocks]), (339, 3, [3 if code == "f" else 1]),
            (33550, 12, [step, step, 0.0]), (33922, 12, [0.0, 0.0, 0.0, *corner, 0.0]), (34735, 3, list(geo_keys))]
    formats = {3: "H", 4: "I", 12: "d", 16: "Q"}
    count_format, entry_size, inline = ("Q", 20, 8) if big else ("H", 12, 4)
    ifd_at = header_size + len(data)
    extra_at = ifd_at + struct.calcsize(count_format) + len(tags) * entry_size + struct.calcsize(offset_format)
    entries, extra = b"", b""
    for tag, kind, vals in tags:
        packed = struct.pack(f"{o}{len(vals)}{formats[kind]}", *vals)
        if len(packed) <= inline:
            stored = packed.ljust(inline, b"\0")
        else:
            stored = struct.pack(o + offset_format, extra_at + len(extra))
            extra += packed
        entries += struct.pack(o + "HH" + offset_format, tag, kind, len(vals)) + stored
    header = (b"II" + struct.pack(o + "HHHQ", 43, 8, 0, ifd_at) if big
              else b"II" + struct.pack(o + "HI", 42, ifd_at))
    return (header + data + struct.pack(o + count_format, len(tags)) + entries
            + struct.pack(o + offset_format, 0) + extra)


def sample_classes(width: int, height: int) -> list[int]:
    """Patches of land cover classes, so every block differs."""
    classes = (10, 20, 30, 60, 80, 100)
    return [classes[(r // 5 + 2 * (c // 7) + r * c) % len(classes)] for r in range(height) for c in range(width)]


def opened(data: bytes, reads: list | None = None) -> GeoTiff:
    def read(offset, length):
        if reads is not None:
            reads.append(length)
        return data[offset:offset + length]
    return GeoTiff(read)


def point_at(row: float, col: float) -> tuple[float, float]:
    """The latitude and longitude of a spot in the geographic test files, in pixels from the corner."""
    return NORTH - row * STEP, WEST + col * STEP


class GeoTiffTests(unittest.TestCase):
    WIDTH, HEIGHT = 50, 37   # not whole blocks, as at the real files' edges

    def test_whole_number_layouts(self):
        values = sample_classes(self.WIDTH, self.HEIGHT)
        for layout in ({}, {"compression": 1}, {"predictor": 2}, {"big": True}, {"big": True, "predictor": 2}):
            image = opened(tiled_tiff(values, self.WIDTH, self.HEIGHT, **layout))
            for r, c in [(0, 0), (self.HEIGHT - 1, self.WIDTH - 1), (17, 33), (36, 2)]:
                self.assertEqual(image.pixel(r, c), values[r * self.WIDTH + c], (r, c, layout))
            expected = [values[r * self.WIDTH + c] for r in (19, 20, 21) for c in (29, 30, 31)]
            self.assertEqual(image.window(point_at(20.5, 30.5)), expected)

    def test_decimals_with_each_predictor(self):
        values = [math.nan if (r, c) == (3, 4) else (r * 7 + c) / 8 for r in range(20) for c in range(20)]
        for predictor in (1, 3):
            image = opened(tiled_tiff(values, 20, 20, code="f", predictor=predictor))
            self.assertEqual(image.pixel(9, 13), (9 * 7 + 13) / 8)
            self.assertTrue(math.isnan(image.pixel(3, 4)))

    def test_web_map_positions(self):
        lat, lon = 43.91629, -71.57618
        x = EARTH_RADIUS_M * math.radians(lon)
        y = EARTH_RADIUS_M * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
        values = [r * 100 + c for r in range(40) for c in range(40)]
        image = opened(tiled_tiff(values, 40, 40, code="f", geo_keys=WEB_MERCATOR,
                                  corner=(x - 10.5 * 1.2, y + 20.5 * 1.2), step=1.2))
        self.assertEqual(image.window((lat, lon), radius=0), [20 * 100 + 10])
        self.assertAlmostEqual(image.pixel_m(lat), 1.2 * math.cos(math.radians(lat)))

    def test_window_is_cut_off_at_the_file_edge(self):
        image = opened(tiled_tiff(sample_classes(20, 20), 20, 20))
        self.assertEqual(len(image.window(point_at(0.5, 0.5))), 4)
        self.assertEqual(len(image.window(point_at(10.5, 10.5), radius=2)), 25)
        # every third row and column of a 7 by 7 square, centered on the point
        values = sample_classes(20, 20)
        sampled = image.window(point_at(10.5, 10.5), radius=3, step=3)
        self.assertEqual(sampled, [values[r * 20 + c] for r in (7, 10, 13) for c in (7, 10, 13)])

    def test_only_needed_blocks_are_downloaded_once(self):
        reads = []
        image = opened(tiled_tiff(sample_classes(self.WIDTH, self.HEIGHT), self.WIDTH, self.HEIGHT), reads)
        before = len(reads)
        image.window(point_at(5.5, 5.5))
        image.window(point_at(6.5, 6.5))
        self.assertEqual(len(reads) - before, 1)

    def test_other_files_are_refused_clearly(self):
        with self.assertRaisesRegex(MapFileError, "isn't a TIFF"):
            opened(b"<html>not found</html>")
        data = bytearray(tiled_tiff(sample_classes(20, 20), 20, 20))
        at = data.index(struct.pack("<HHI", 259, 3, 1)) + 8
        data[at:at + 2] = struct.pack("<H", 50000)   # Zstandard, which this reader doesn't handle
        with self.assertRaisesRegex(MapFileError, "compression 50000"):
            opened(bytes(data))
        utm = (1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, 26919)   # UTM zone 19N
        with self.assertRaisesRegex(MapFileError, "positions"):
            opened(tiled_tiff(sample_classes(20, 20), 20, 20, geo_keys=utm))


class LzwTests(unittest.TestCase):
    def test_libtiff_sample(self):
        # "TOBEORNOTTOBEORTOBEORNOT", encoded by libtiff (through Pillow)
        encoded = bytes.fromhex("801509e422293ca44e2795205048342e0b0784c040")
        self.assertEqual(lzw_decode(encoded), b"TOBEORNOTTOBEORTOBEORNOT")

    def test_damaged_data_is_refused(self):
        with self.assertRaisesRegex(MapFileError, "damaged"):
            lzw_decode(bytes.fromhex("80 3f ff ff"))


class DownloadTests(unittest.TestCase):
    def test_missing_files_are_reported_as_missing(self):
        for code in (403, 404):   # cloud storage answers 403 for files that don't exist
            missing = urllib.error.HTTPError("url", code, "No", None, None)
            with mock.patch("importer.geotiff.urllib.request.urlopen", side_effect=missing):
                with self.assertRaises(MissingFile):
                    read_range("https://example.org/map.tif", 0, 16)

    def test_server_ignoring_ranges_is_refused(self):
        whole_file = mock.MagicMock(status=200)
        whole_file.__enter__.return_value = whole_file
        with mock.patch("importer.geotiff.urllib.request.urlopen", return_value=whole_file):
            with self.assertRaisesRegex(MapFileError, "ignored a partial download"):
                read_range("https://example.org/map.tif", 0, 16)


if __name__ == "__main__":
    unittest.main()
