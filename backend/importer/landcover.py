"""Land cover along a route from ESA WorldCover: a 10 m map of the whole world made from
satellite images, with each pixel classed as tree cover, grassland, bare rock and so on.

The map is published as 3 by 3 degree Cloud Optimized GeoTIFF files. A file is far too
big to download for one hike, but its pixels are stored in small compressed blocks
listed at the start of the file, so this reads the block list and then only the blocks
under the route, with HTTP range requests and the standard library.
"""
from __future__ import annotations

import http.client
import math
import struct
import time
import urllib.error
import urllib.request
import zlib
from collections import defaultdict
from typing import Callable

from .route import Point

TILE_URL = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
            "ESA_WorldCover_10m_2021_v200_{name}_Map.tif")
TILE_DEG = 3
CREDIT = ("Land cover © ESA WorldCover project 2021, contains modified Copernicus Sentinel data (2021) "
          "processed by the ESA WorldCover consortium, CC BY 4.0.")
USER_AGENT = "mountain-app-importer/0.1 (personal hiking conditions project)"
RETRYABLE = (OSError, http.client.HTTPException)
RETRY_WAITS_S = (5, 15, 30)

# TIFF tags used here, and how the format stores their values.
IMAGE_WIDTH, IMAGE_LENGTH, BITS_PER_SAMPLE, COMPRESSION = 256, 257, 258, 259
SAMPLES_PER_PIXEL, PREDICTOR = 277, 317
TILE_WIDTH, TILE_LENGTH, TILE_OFFSETS, TILE_BYTE_COUNTS = 322, 323, 324, 325
PIXEL_SCALE, TIEPOINT = 33550, 33922
WANTED_TAGS = {IMAGE_WIDTH, IMAGE_LENGTH, BITS_PER_SAMPLE, COMPRESSION, SAMPLES_PER_PIXEL, PREDICTOR,
               TILE_WIDTH, TILE_LENGTH, TILE_OFFSETS, TILE_BYTE_COUNTS, PIXEL_SCALE, TIEPOINT}
VALUE_FORMATS = {1: "B", 3: "H", 4: "I", 12: "d", 16: "Q"}   # byte, short, long, double, 8-byte long
NO_COMPRESSION, LZW, DEFLATE, OLD_DEFLATE = 1, 5, 8, 32946
HORIZONTAL_DIFFERENCES = 2


class LandCoverError(Exception):
    """The land cover map couldn't be read."""


def tile_name(point: Point) -> str:
    """The map file covering a point, named for its southwest corner, such as N42W072."""
    south = math.floor(point[0] / TILE_DEG) * TILE_DEG
    west = math.floor(point[1] / TILE_DEG) * TILE_DEG
    return f"{'N' if south >= 0 else 'S'}{abs(south):02d}{'E' if west >= 0 else 'W'}{abs(west):03d}"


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
            raise LandCoverError("the map data is damaged (bad LZW code)")
        out += entry
        previous = entry
        if len(table) >= (1 << width) - 1 and width < 12:
            width += 1
    return bytes(out)


class GeoTiff:
    """The full-size image in a tiled, single-band, 8-bit GeoTIFF, read a block at a time.

    read(offset, length) returns that many bytes of the file starting at offset.
    """

    def __init__(self, read: Callable[[int, int], bytes]):
        self.read = read
        head = read(0, 16)
        self.order = {b"II": "<", b"MM": ">"}.get(head[:2])
        if self.order is None:
            raise LandCoverError("the map file isn't a TIFF image")
        version = struct.unpack(self.order + "H", head[2:4])[0]
        if version not in (42, 43):
            raise LandCoverError("the map file isn't a TIFF image")
        self.big = version == 43   # BigTIFF, the variant for files over 4 GB, uses 8-byte offsets
        first = struct.unpack(self.order + ("Q" if self.big else "I"), head[8:16] if self.big else head[4:8])[0]
        tags = self._tags(first)

        if (TILE_OFFSETS not in tags or tags.get(BITS_PER_SAMPLE, (8,))[0] != 8
                or tags.get(SAMPLES_PER_PIXEL, (1,))[0] != 1):
            raise LandCoverError("expected a tiled, single-band, 8-bit map")
        self.compression = tags.get(COMPRESSION, (NO_COMPRESSION,))[0]
        if self.compression not in (NO_COMPRESSION, LZW, DEFLATE, OLD_DEFLATE):
            raise LandCoverError(f"the map uses TIFF compression {self.compression}, which this reader doesn't support")
        self.predictor = tags.get(PREDICTOR, (1,))[0]
        if self.predictor not in (1, HORIZONTAL_DIFFERENCES):
            raise LandCoverError(f"the map uses TIFF predictor {self.predictor}, which this reader doesn't support")
        self.width, self.height = tags[IMAGE_WIDTH][0], tags[IMAGE_LENGTH][0]
        self.block_width, self.block_height = tags[TILE_WIDTH][0], tags[TILE_LENGTH][0]
        self.offsets, self.byte_counts = tags[TILE_OFFSETS], tags[TILE_BYTE_COUNTS]
        self.scale_x, self.scale_y = tags[PIXEL_SCALE][:2]
        self.tie_col, self.tie_row, _, self.tie_x, self.tie_y = tags[TIEPOINT][:5]
        self.blocks: dict[int, bytes] = {}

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

    def _block(self, index: int) -> bytes:
        if index not in self.blocks:
            raw = self.read(self.offsets[index], self.byte_counts[index])
            data = (zlib.decompress(raw) if self.compression in (DEFLATE, OLD_DEFLATE)
                    else lzw_decode(raw) if self.compression == LZW else raw)
            if self.predictor == HORIZONTAL_DIFFERENCES:   # each pixel was stored as the change from its left neighbor
                rows = bytearray(data)
                for start in range(0, len(rows), self.block_width):
                    for i in range(start + 1, start + self.block_width):
                        rows[i] = (rows[i] + rows[i - 1]) & 0xFF
                data = bytes(rows)
            self.blocks[index] = data
        return self.blocks[index]

    def pixel(self, row: int, col: int) -> int:
        across = math.ceil(self.width / self.block_width)
        block = self._block(row // self.block_height * across + col // self.block_width)
        return block[row % self.block_height * self.block_width + col % self.block_width]

    def window(self, point: Point) -> list[int]:
        """Classes of the pixel under a point and the eight around it (about 30 m across)."""
        lat, lon = point
        col = math.floor((lon - self.tie_x) / self.scale_x + self.tie_col)
        row = math.floor((self.tie_y - lat) / self.scale_y + self.tie_row)
        return [self.pixel(r, c) for r in range(row - 1, row + 2) for c in range(col - 1, col + 2)
                if 0 <= r < self.height and 0 <= c < self.width]


def read_range(url: str, offset: int, length: int, waits_s: tuple[float, ...] = RETRY_WAITS_S) -> bytes:
    """length bytes of a file on the web, starting at offset."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Range": f"bytes={offset}-{offset + length - 1}"})
    error: Exception | None = None
    for wait in (*waits_s, None):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 206:
                    raise LandCoverError("the map server ignored a partial download request")
                data = response.read()
                if len(data) != length:
                    raise http.client.IncompleteRead(data, length - len(data))
                return data
        except urllib.error.HTTPError as caught:
            if caught.code == 404:
                raise LandCoverError(f"there's no land cover file at {url}") from caught
            error = caught
        except RETRYABLE as caught:
            error = caught
        if wait is not None:
            print(f"\n  The land cover server didn't answer; trying again in {wait} seconds", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"Couldn't download land cover: {error}")


def fetch_land_cover(points: list[Point],
                     read: Callable[[str, int, int], bytes] = read_range) -> list[list[int]]:
    """Land cover classes around each point (see GeoTiff.window)."""
    by_tile: dict[str, list[int]] = defaultdict(list)
    for i, point in enumerate(points):
        by_tile[tile_name(point)].append(i)
    windows: list[list[int]] = [[] for _ in points]
    for name, indexes in by_tile.items():
        url = TILE_URL.format(name=name)
        try:
            image = GeoTiff(lambda offset, length: read(url, offset, length))
            for i in indexes:
                windows[i] = image.window(points[i])
        except (LandCoverError, struct.error, zlib.error) as error:
            raise RuntimeError(f"Couldn't read the land cover map {name}: {error}") from error
    return windows
