"""Tree height along a route from Meta and the World Resources Institute's High Resolution
Canopy Height Maps: the height of the trees on every meter of the world's land, mapped from
satellite images. Open ledges in the woods, which the 10 m land cover map calls forest,
show up here as gaps. It's published as map files named by web-map grid square (quadkey),
read in pieces (see geotiff).
"""
from __future__ import annotations

import math
import struct
import zlib
from collections import defaultdict
from collections.abc import Callable
from functools import partial

from .geotiff import GeoTiff, MapFileError, MissingFile, read_range
from .route import Point

TILE_URL = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v1/alsgedi_global_v6_float/chm/{quadkey}.tif"
QUADKEY_ZOOM = 9
CREDIT = ("Tree height © Meta and World Resources Institute (WRI) 2024, High Resolution Canopy Height Maps, "
          "CC BY 4.0; source imagery © 2016 Maxar.")
TREE_M = 3          # taller than a person: a tree that shades the trail (starting value)
RADIUS_M = 10       # trees this close to the trail shade it and block the wind (starting value)
SAMPLE_M = 3        # tree height is sampled this far apart within that distance: enough to judge
                    # cover while reading a fraction of the data
MAX_HEIGHT_M = 100  # taller than any tree here: a no-data marker


def quadkey(point: Point, zoom: int = QUADKEY_ZOOM) -> str:
    """The web-map grid square containing a point, as a quadkey: one digit per zoom level."""
    lat, lon = point
    sin_lat = math.sin(math.radians(lat))
    n = 2 ** zoom
    x = min(int((lon + 180) / 360 * n), n - 1)
    y = min(int((0.5 - math.log((1 + sin_lat) / (1 - sin_lat)) / (4 * math.pi)) * n), n - 1)
    return "".join(str((x >> bit & 1) + 2 * (y >> bit & 1)) for bit in range(zoom - 1, -1, -1))


def tree_share(heights: list[float]) -> float | None:
    """Share of the area with trees overhead, or None when the map has no data there."""
    valid = [h for h in heights if 0 <= h < MAX_HEIGHT_M]   # NaN, a common no-data marker, fails both
    return sum(h >= TREE_M for h in valid) / len(valid) if valid else None


def fetch_tree_cover(points: list[Point],
                     read: Callable[[str, int, int], bytes] = read_range) -> list[float | None]:
    """Share of trees overhead within RADIUS_M of each point; None where the map has no data."""
    by_tile: dict[str, list[int]] = defaultdict(list)
    for i, point in enumerate(points):
        by_tile[quadkey(point)].append(i)
    shares: list[float | None] = [None] * len(points)
    for key, indexes in by_tile.items():
        url = TILE_URL.format(quadkey=key)
        try:
            image = GeoTiff(partial(read, url))
            for i in indexes:
                pixel_m = image.pixel_m(points[i][0])
                radius, step = max(1, round(RADIUS_M / pixel_m)), max(1, round(SAMPLE_M / pixel_m))
                shares[i] = tree_share(image.window(points[i], radius, step))
        except MissingFile:
            continue   # the map doesn't cover this square
        except (MapFileError, struct.error, zlib.error) as error:
            raise RuntimeError(f"Couldn't read the tree height map {key}: {error}") from error
    return shares
