"""Downloads: trails and places to eat from OpenStreetMap (Overpass API); elevations from Open-Meteo or USGS (EPQS);
and a disk cache for elevations and land cover."""
from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .estimate import MAPPED_ROCK
from .route import TRAIL_HIGHWAYS, Point

# The main public Overpass server and two community mirrors, tried in order.
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
# Network failures worth retrying: refused, reset or dropped connections, timeouts,
# HTTP errors such as 504, and cut-off responses. URLError is a kind of OSError.
RETRYABLE = (OSError, http.client.HTTPException)
# USGS limits how fast one user can ask: it answers 20-30 quick requests, then drops
# connections for a while. Asking once a second and waiting out a drop keeps it working.
ELEVATION_PAUSE_S = 1.0
ELEVATION_RETRY_WAITS_S = (5, 15, 30, 60, 120)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/elevation"
OPEN_METEO_BATCH = 100                    # the most points Open-Meteo accepts in one request
OPEN_METEO_RETRY_WAITS_S = (5, 15, 30)
# Open-Meteo's free service counts each point as a call, and allows 600 a minute, 5,000 an hour and
# 10,000 a day: a full request of 100 points every 10 seconds stays inside the minute's share.
OPEN_METEO_INTERVAL_S = 10
_open_meteo_last = [0.0]   # when the last request went out
FEET_PER_METER = 3.28084
EPQS_URL = "https://epqs.nationalmap.gov/v1/json"
USER_AGENT = "mountain-app-importer/0.1 (personal hiking conditions project)"
NO_DATA_FT = -1000   # USGS reports missing elevation as a large negative number


class RateLimited(RuntimeError):
    """A service said it's been asked too often; asking again straight away only makes it worse."""


def overpass_query(bbox: list[float]) -> str:
    """Named trails, mapped summits, named water and waterfalls, and mapped bare rock inside bbox
    (south, west, north, east)."""
    south, west, north, east = bbox
    area = f"({south},{west},{north},{east})"
    highways = "|".join(TRAIL_HIGHWAYS)
    rock = "|".join(MAPPED_ROCK)
    return ("[out:json][timeout:90];("
            f'way["highway"~"^({highways})$"]["name"]{area};'
            f'node["natural"="peak"]{area};'
            f'way["natural"="water"]["name"]{area};'
            f'relation["natural"="water"]["name"]{area};'
            f'node["waterway"="waterfall"]["name"]{area};'
            f'way["natural"~"^({rock})$"]{area};'
            f'relation["natural"~"^({rock})$"]{area};'
            ");out geom;")


def fetch_osm(bbox: list[float]) -> dict:
    """The map data a hike's route is built from (see overpass_query)."""
    return fetch_overpass(overpass_query(bbox))


def fetch_overpass(query: str, attempts_per_server: int = 2, wait_s: float = 10, timeout_s: float = 180) -> dict:
    """Answer to an Overpass query from the first server that answers; busy servers are retried after a wait."""
    body = urllib.parse.urlencode({"data": query}).encode()
    errors = []
    for url in OVERPASS_URLS:
        for attempt in range(attempts_per_server):
            request = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:
                    return json.load(response)
            except (*RETRYABLE, ValueError) as error:
                errors.append(f"{urllib.parse.urlparse(url).netloc}: {error}")
                time.sleep(wait_s * (attempt + 1))
    raise RuntimeError("The map servers are busy or unreachable. Try again in a few minutes. "
                       f"({'; '.join(errors)})")


def parse_epqs(payload: dict) -> float:
    """Elevation in feet from a USGS Elevation Point Query Service response."""
    value = float(payload["value"])
    if value <= NO_DATA_FT:
        raise ValueError("USGS has no elevation for this point")
    return value


def fetch_elevation_ft(point: Point, waits_s: tuple[float, ...] = ELEVATION_RETRY_WAITS_S) -> float:
    """Elevation from USGS. When the service drops the connection, waits and tries again."""
    lat, lon = point
    query = urllib.parse.urlencode({"x": lon, "y": lat, "wkid": 4326, "units": "Feet",
                                    "includeDate": "false"})
    request = urllib.request.Request(f"{EPQS_URL}?{query}", headers={"User-Agent": USER_AGENT})
    error: Exception | None = None
    for wait in (*waits_s, None):
        time.sleep(ELEVATION_PAUSE_S)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return parse_epqs(json.load(response))
        except (*RETRYABLE, KeyError, ValueError) as caught:
            error = caught
            if wait is not None:
                print(f"\n  USGS paused the connection; trying again in {wait} seconds", flush=True)
                time.sleep(wait)
    raise RuntimeError(f"Couldn't get the elevation at {lat:.5f}, {lon:.5f} from USGS: {error}")


def fetch_usgs_ft(points: list[Point]) -> list[float]:
    return [fetch_elevation_ft(point) for point in points]


def parse_open_meteo(payload: dict, count: int) -> list[float]:
    """Elevations in feet from an Open-Meteo elevation response, which gives meters."""
    meters = payload["elevation"]
    if len(meters) != count:
        raise ValueError(f"Open-Meteo returned {len(meters)} elevations for {count} points")
    return [m * FEET_PER_METER for m in meters]


def fetch_open_meteo_ft(points: list[Point],
                        waits_s: tuple[float, ...] = OPEN_METEO_RETRY_WAITS_S) -> list[float]:
    """Elevations for up to OPEN_METEO_BATCH points in a single request."""
    query = urllib.parse.urlencode({
        "latitude": ",".join(f"{lat:.6f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.6f}" for _, lon in points),
    })
    request = urllib.request.Request(f"{OPEN_METEO_URL}?{query}", headers={"User-Agent": USER_AGENT})
    error: Exception | None = None
    for wait in (*waits_s, None):
        time.sleep(max(0.0, _open_meteo_last[0] + OPEN_METEO_INTERVAL_S - time.monotonic()))
        _open_meteo_last[0] = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return parse_open_meteo(json.load(response), len(points))
        except (*RETRYABLE, KeyError, ValueError) as caught:
            if isinstance(caught, urllib.error.HTTPError) and caught.code == 429:   # waiting seconds won't help
                raise RateLimited("Open-Meteo has had enough requests from this computer for now "
                                  "(its free service allows 5,000 points an hour and 10,000 a day)") from caught
            error = caught
            if wait is not None:
                print(f"\n  Open-Meteo didn't answer; trying again in {wait} seconds", flush=True)
                time.sleep(wait)
    raise RuntimeError(f"Couldn't get elevations from Open-Meteo: {error}")


@dataclass(frozen=True)
class ElevationSource:
    fetch: Callable[[list[Point]], list[float]]
    batch_size: int
    cache_file: str
    credit: str
    timing: str


ELEVATION_SOURCES = {
    "open-meteo": ElevationSource(
        fetch_open_meteo_ft, OPEN_METEO_BATCH, "elevations-open-meteo.json",
        "Elevation from Copernicus DEM GLO-90 (90 m) via Open-Meteo, CC BY 4.0.",
        "Elevations come from Open-Meteo, 100 points per request; a full build takes a minute or two."),
    "usgs": ElevationSource(
        fetch_usgs_ft, 1, "elevations.json",
        "Elevation from the USGS 3D Elevation Program (10 m).",
        "Elevations come from USGS about one point a second, with pauses when USGS asks us to slow down.\n"
        "A full build can take an hour or more; finished points are saved as it goes."),
}


class PointCache:
    """Remembers a value per point (an elevation, or land cover) on disk, so a rebuild only
    asks for points it doesn't have yet, and works offline once everything is saved."""

    def __init__(self, path: Path, fetch: Callable[[list[Point]], list], batch_size: int = 1):
        self.path = path
        self.fetch = fetch
        self.batch_size = batch_size
        self.values: dict[str, object] = json.loads(path.read_text()) if path.exists() else {}

    @staticmethod
    def _key(point: Point) -> str:
        return f"{point[0]:.6f},{point[1]:.6f}"

    def __call__(self, points: list[Point], progress: Callable[[int, int], None] | None = None) -> list:
        """The value for each point; progress gets (points ready, total points)."""
        unique = list(dict.fromkeys(points))
        missing = [p for p in unique if self._key(p) not in self.values]
        ready = len(unique) - len(missing)
        if progress:
            progress(ready, len(unique))
        for start in range(0, len(missing), self.batch_size):
            batch = missing[start:start + self.batch_size]
            for point, value in zip(batch, self.fetch(batch)):
                self.values[self._key(point)] = value
            self.save()
            ready += len(batch)
            if progress:
                progress(ready, len(unique))
        return [self.values[self._key(p)] for p in points]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.values))
