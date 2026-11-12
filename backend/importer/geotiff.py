"""Reading single-band GeoTIFF map files in pieces over the web, with only the standard library.

Map files covering large areas are far too big to download for one hike, but a TIFF stores
its pixels in compressed blocks (tiles, or strips of rows) listed at the start of the file,
so this reads that list and then only the blocks under the route, with HTTP range requests.

Handles classic TIFF and BigTIFF; 8, 16 and 32-bit samples, whole numbers or decimals; no
compression, Deflate or LZW, with any of TIFF's three predictors; and map positions in
latitude and longitude (EPSG:4326) or web-map coordinates (EPSG:3857).
"""
from __future__ import annotations

import http.client
import math
import struct
import time
import urllib.error
import urllib.request
import zlib
from array import array
from collections import OrderedDict
from collections.abc import Callable

from .route import Point

USER_AGENT = "mountain-app-importer/0.1 (personal hiking conditions project)"
RETRYABLE = (OSError, http.client.HTTPException)
RETRY_WAITS_S = (5, 15, 30)
MAX_BLOCK_BYTES = 64 * 1024 * 1024   # refuse files whose blocks are too big to read in pieces
KEPT_BLOCKS = 64                     # decoded blocks kept in memory, most recently used first
EARTH_RADIUS_M = 6_378_137           # the sphere web-map coordinates are drawn on
METERS_PER_DEGREE = 111_320

# TIFF tags used here.
IMAGE_WIDTH, IMAGE_LENGTH, BITS_PER_SAMPLE, COMPRESSION = 256, 257, 258, 259
STRIP_OFFSETS, SAMPLES_PER_PIXEL, ROWS_PER_STRIP, STRIP_BYTE_COUNTS = 273, 277, 278, 279
PREDICTOR, TILE_WIDTH, TILE_LENGTH, TILE_OFFSETS, TILE_BYTE_COUNTS = 317, 322, 323, 324, 325
SAMPLE_FORMAT, PIXEL_SCALE, TIEPOINT, GEO_KEYS = 339, 33550, 33922, 34735
WANTED_TAGS = {IMAGE_WIDTH, IMAGE_LENGTH, BITS_PER_SAMPLE, COMPRESSION, STRIP_OFFSETS, SAMPLES_PER_PIXEL,
               ROWS_PER_STRIP, STRIP_BYTE_COUNTS, PREDICTOR, TILE_WIDTH, TILE_LENGTH, TILE_OFFSETS,
               TILE_BYTE_COUNTS, SAMPLE_FORMAT, PIXEL_SCALE, TIEPOINT, GEO_KEYS}
VALUE_FORMATS = {1: "B", 3: "H", 4: "I", 12: "d", 16: "Q"}   # byte, short, long, double, 8-byte long
NO_COMPRESSION, LZW, DEFLATE, OLD_DEFLATE = 1, 5, 8, 32946
NO_PREDICTOR, HORIZONTAL_DIFFERENCES, FLOAT_DIFFERENCES = 1, 2, 3
# Sample formats (1 unsigned, 2 signed, 3 decimal) by bytes per sample, as struct codes.
SAMPLE_CODES = {(1, 1): "B", (2, 1): "H", (4, 1): "I", (1, 2): "b", (2, 2): "h", (4, 2): "i", (4, 3): "f"}
# GeoTIFF keys saying how positions are given: geographic (latitude and longitude) or projected.
MODEL_TYPE, GEOGRAPHIC_CRS, PROJECTED_CRS = 1024, 2048, 3072
WEB_MERCATOR_CODES = (3857, 3785, 900913)


class MapFileError(Exception):
    """A map file couldn't be read."""


class MissingFile(MapFileError):
    """There's no map file at that address, as for places a map doesn't cover."""


def lzw_decode(data: bytes) -> bytes:
    """TIFF's LZW: codes start 9 bits wide, read most significant bit first, and widen one code early."""
    clear, end = 256, 257
    out = bytearray()
    table: list[bytes] = []
    width, bit, previous = 9, 0, b""
    while bit + width <= len(data) * 8:
        window = int.from_bytes(data[bit // 8:bit // 8 + 3].ljust(3, b"\0"), "big")
        code = (window >> (24 - bit % 8 - width)) & ((1 << width) - 1)
        bit += width
        if code == clear:
            table = [bytes([i]) for i in range(256)] + [b"", b""]
            width, previous = 9, b""
            continue
        if code == end:
            break
        if code < len(table):
            entry = table[code]
            if previous:
                table.append(previous + entry[:1])
        elif code == len(table) and previous:
            entry = previous + previous[:1]
            table.append(entry)
        else:
            raise MapFileError("the map data is damaged (bad LZW code)")
        out += entry
        previous = entry
        if len(table) >= (1 << width) - 1 and width < 12:
            width += 1
    return bytes(out)


class GeoTiff:
    """The full-size image in a single-band GeoTIFF, read a block at a time.

    read(offset, length) returns that many bytes of the file starting at offset.
    """

    def __init__(self, read: Callable[[int, int], bytes]):
        self.read = read
        head = read(0, 16)
        self.order = {b"II": "<", b"MM": ">"}.get(head[:2])
        if self.order is None or self._unpack("H", head[2:4])[0] not in (42, 43):
            raise MapFileError("the map file isn't a TIFF image")
        self.big = self._unpack("H", head[2:4])[0] == 43   # BigTIFF, for files over 4 GB, has 8-byte offsets
        first = self._unpack("Q", head[8:16])[0] if self.big else self._unpack("I", head[4:8])[0]
        tags = self._tags(first)

        if tags.get(SAMPLES_PER_PIXEL, (1,))[0] != 1:
            raise MapFileError("expected a single-band map")
        self.bytes_per_sample = tags.get(BITS_PER_SAMPLE, (8,))[0] // 8
        self.code = SAMPLE_CODES.get((self.bytes_per_sample, tags.get(SAMPLE_FORMAT, (1,))[0]))
        if self.code is None:
            raise MapFileError("the map stores its values in a way this reader doesn't support")
        self.compression = tags.get(COMPRESSION, (NO_COMPRESSION,))[0]
        if self.compression not in (NO_COMPRESSION, LZW, DEFLATE, OLD_DEFLATE):
            raise MapFileError(f"the map uses TIFF compression {self.compression}, which this reader doesn't support")
        self.predictor = tags.get(PREDICTOR, (NO_PREDICTOR,))[0]
        if self.predictor not in (NO_PREDICTOR, HORIZONTAL_DIFFERENCES, FLOAT_DIFFERENCES):
            raise MapFileError(f"the map uses TIFF predictor {self.predictor}, which this reader doesn't support")

        self.width, self.height = tags[IMAGE_WIDTH][0], tags[IMAGE_LENGTH][0]
        if TILE_OFFSETS in tags:
            self.block_width, self.block_height = tags[TILE_WIDTH][0], tags[TILE_LENGTH][0]
            self.offsets, self.byte_counts = tags[TILE_OFFSETS], tags[TILE_BYTE_COUNTS]
        else:   # strips: blocks of whole rows
            self.block_width, self.block_height = self.width, tags.get(ROWS_PER_STRIP, (self.height,))[0]
            self.offsets, self.byte_counts = tags[STRIP_OFFSETS], tags[STRIP_BYTE_COUNTS]
        self.scale_x, self.scale_y = tags[PIXEL_SCALE][:2]
        self.tie_col, self.tie_row, _, self.tie_x, self.tie_y = tags[TIEPOINT][:5]
        self.web_mercator = self._is_web_mercator(tags.get(GEO_KEYS, ()))
        self.blocks: OrderedDict[int, array] = OrderedDict()

    def _unpack(self, fmt: str, data: bytes) -> tuple:
        return struct.unpack(self.order + fmt, data)

    def _tags(self, offset: int) -> dict[int, tuple]:
        """The wanted tags of the image directory at offset (the first one is the full-size image)."""
        count_format, entry_size, inline = ("Q", 20, 8) if self.big else ("H", 12, 4)
        count_size = struct.calcsize(count_format)
        count = self._unpack(count_format, self.read(offset, count_size))[0]
        entries = self.read(offset + count_size, count * entry_size)
        tags = {}
        for k in range(count):
            entry = entries[k * entry_size:(k + 1) * entry_size]
            tag, kind = self._unpack("HH", entry[:4])
            n = self._unpack("Q" if self.big else "I", entry[4:entry_size - inline])[0]
            if tag not in WANTED_TAGS or kind not in VALUE_FORMATS:
                continue
            size = struct.calcsize(VALUE_FORMATS[kind]) * n
            stored = entry[entry_size - inline:]
            data = stored[:size] if size <= inline else self.read(
                self._unpack("Q" if self.big else "I", stored)[0], size)
            tags[tag] = self._unpack(f"{n}{VALUE_FORMATS[kind]}", data)
        return tags

    @staticmethod
    def _is_web_mercator(keys: tuple) -> bool:
        """Whether positions are web-map coordinates (True) or latitude and longitude (False)."""
        # a header of four numbers, then four per key: key id, where its value is (0: right here), count, value
        values = {keys[i]: keys[i + 3] for i in range(4, len(keys) - 3, 4) if keys[i + 1] == 0}
        if values.get(MODEL_TYPE) == 2 and values.get(GEOGRAPHIC_CRS, 4326) == 4326:
            return False
        if values.get(MODEL_TYPE) == 1 and values.get(PROJECTED_CRS) in WEB_MERCATOR_CODES:
            return True
        raise MapFileError("the map's positions aren't in latitude and longitude or web-map coordinates")

    def _block(self, index: int) -> array:
        """The values in one block, row by row. Blocks can be big, so only the most recently
        used ones are kept, as compact arrays."""
        if index in self.blocks:
            self.blocks.move_to_end(index)
            return self.blocks[index]
        if self.byte_counts[index] > MAX_BLOCK_BYTES:
            raise MapFileError("the map is stored in blocks too big to read in pieces")
        raw = self.read(self.offsets[index], self.byte_counts[index])
        data = (zlib.decompress(raw) if self.compression in (DEFLATE, OLD_DEFLATE)
                else lzw_decode(raw) if self.compression == LZW else raw)
        self.blocks[index] = array(self.code, self._values(data))
        if len(self.blocks) > KEPT_BLOCKS:
            self.blocks.popitem(last=False)
        return self.blocks[index]

    def _values(self, data: bytes) -> list:
        size, width = self.bytes_per_sample, self.block_width
        if self.predictor == FLOAT_DIFFERENCES:
            # Each row's bytes were split into planes, most significant byte first, then stored
            # as the change from the byte before; undo both.
            values = []
            for start in range(0, len(data) - len(data) % (width * size), width * size):
                row = bytearray(data[start:start + width * size])
                for i in range(1, len(row)):
                    row[i] = (row[i] + row[i - 1]) & 0xFF
                joined = bytes(row[plane * width + k] for k in range(width) for plane in range(size))
                values.extend(struct.unpack(f">{width}{self.code}", joined))
            return values
        unsigned = SAMPLE_CODES[(size, 1)]
        values = list(self._unpack(f"{len(data) // size}{unsigned}", data[:len(data) - len(data) % size]))
        if self.predictor == HORIZONTAL_DIFFERENCES:   # each value was stored as the change from its left neighbor
            mask = (1 << (8 * size)) - 1
            for start in range(0, len(values), width):
                for i in range(start + 1, min(start + width, len(values))):
                    values[i] = (values[i] + values[i - 1]) & mask
        if self.code != unsigned:   # read the same bytes as signed numbers or decimals
            packed = struct.pack(f"{self.order}{len(values)}{unsigned}", *values)
            values = list(self._unpack(f"{len(values)}{self.code}", packed))
        return values

    def pixel(self, row: int, col: int):
        across = math.ceil(self.width / self.block_width)
        block = self._block(row // self.block_height * across + col // self.block_width)
        return block[row % self.block_height * self.block_width + col % self.block_width]

    def pixel_m(self, lat: float) -> float:
        """The width on the ground of one pixel at this latitude, in meters."""
        degrees_or_map_m = self.scale_x * (1 if self.web_mercator else METERS_PER_DEGREE)
        return degrees_or_map_m * math.cos(math.radians(lat))

    def window(self, point: Point, radius: int = 1, step: int = 1) -> list:
        """Values of the pixel under a point and those within radius pixels of it, inside the
        image; with a step over 1, only every step-th row and column of that square."""
        lat, lon = point
        if self.web_mercator:
            x = EARTH_RADIUS_M * math.radians(lon)
            y = EARTH_RADIUS_M * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
        else:
            x, y = lon, lat
        col = math.floor((x - self.tie_x) / self.scale_x + self.tie_col)
        row = math.floor((self.tie_y - y) / self.scale_y + self.tie_row)
        offsets = range(-(radius // step) * step, radius + 1, step)
        return [self.pixel(row + dr, col + dc) for dr in offsets for dc in offsets
                if 0 <= row + dr < self.height and 0 <= col + dc < self.width]


def read_range(url: str, offset: int, length: int, waits_s: tuple[float, ...] = RETRY_WAITS_S) -> bytes:
    """length bytes of a file on the web, starting at offset."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Range": f"bytes={offset}-{offset + length - 1}"})
    error: Exception | None = None
    for wait in (*waits_s, None):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 206:
                    raise MapFileError("the map server ignored a partial download request")
                data = response.read()
                if len(data) != length:
                    raise http.client.IncompleteRead(data, length - len(data))
                return data
        except urllib.error.HTTPError as caught:
            if caught.code in (403, 404):   # cloud storage answers 403 for files that don't exist
                raise MissingFile(f"there's no map file at {url}") from caught
            error = caught
        except RETRYABLE as caught:
            error = caught
        if wait is not None:
            print(f"\n  The map server didn't answer; trying again in {wait} seconds", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"Couldn't download map data: {error}")
