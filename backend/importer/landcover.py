"""Land cover along a route from ESA WorldCover: a 10 m map of the whole world made from
satellite images, with each pixel classed as tree cover, grassland, bare rock and so on.
It's published as 3 by 3 degree map files, read in pieces (see geotiff).
"""
from __future__ import annotations

import math
import struct
import zlib
from collections import defaultdict
from collections.abc import Callable
from functools import partial

from .geotiff import GeoTiff, MapFileError, read_range
from .route import Point

TILE_URL = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
            "ESA_WorldCover_10m_2021_v200_{name}_Map.tif")
TILE_DEG = 3
CREDIT = ("Land cover © ESA WorldCover project 2021, contains modified Copernicus Sentinel data (2021) "
          "processed by the ESA WorldCover consortium, CC BY 4.0.")


def tile_name(point: Point) -> str:
    """The map file covering a point, named for its southwest corner, such as N42W072."""
    south = math.floor(point[0] / TILE_DEG) * TILE_DEG
    west = math.floor(point[1] / TILE_DEG) * TILE_DEG
    return f"{'N' if south >= 0 else 'S'}{abs(south):02d}{'E' if west >= 0 else 'W'}{abs(west):03d}"


def fetch_land_cover(points: list[Point],
                     read: Callable[[str, int, int], bytes] = read_range) -> list[list[int]]:
    """Land cover classes of the pixel under each point and the eight around it (about 30 m across)."""
    by_tile: dict[str, list[int]] = defaultdict(list)
    for i, point in enumerate(points):
        by_tile[tile_name(point)].append(i)
    windows: list[list[int]] = [[] for _ in points]
    for name, indexes in by_tile.items():
        url = TILE_URL.format(name=name)
        try:
            image = GeoTiff(partial(read, url))
            for i in indexes:
                windows[i] = image.window(points[i])
        except (MapFileError, struct.error, zlib.error) as error:
            raise RuntimeError(f"Couldn't read the land cover map {name}: {error}") from error
    return windows
