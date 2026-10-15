"""Live readings from the USGS stream gauges paired with swim spots: flow now, and water temperature
where the gauge measures it. Each gauge is read at most every half hour.

Only gauges listed in frontend/data/swim-spots.json can be asked for, so the server can't be used to
fetch anything else. USGS answers a few requests an hour without a key; set USGS_API_KEY (free, from
https://api.waterdata.usgs.gov/signup) for more.

Check one from the backend folder with: python -m app.gauges USGS-01076000
"""
import json
import os
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from .weather import USER_AGENT

SPOTS_FILE = Path(__file__).resolve().parents[2] / "frontend" / "data" / "swim-spots.json"
LATEST_URL = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/latest-continuous/items"
CACHE_S = 1800
FLOW, CELSIUS = "00060", "00010"

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def known_gauges(spots_file: Path = SPOTS_FILE) -> set[str]:
    spots = json.loads(spots_file.read_text(encoding="utf-8"))
    return {s["gauge"]["id"] for hike in spots.values() for s in hike if s.get("gauge")}


def fetch(gauge_id: str) -> dict:
    key = os.environ.get("USGS_API_KEY")
    url = f"{LATEST_URL}?{urlencode({'monitoring_location_id': gauge_id, 'f': 'json'})}"
    headers = {"User-Agent": USER_AGENT, **({"X-Api-Key": key} if key else {})}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as response:
        return json.load(response)


def reading(payload: dict) -> dict:
    """Flow in cubic feet per second and water temperature in °F, each with the time it was measured."""
    found = {}
    for feature in payload.get("features", []):
        p = feature["properties"]
        if p.get("parameter_code") not in (FLOW, CELSIUS) or p["parameter_code"] in found:
            continue
        try:
            value = float(p["value"])
            when = datetime.fromisoformat(p["time"].replace("Z", "+00:00"))
        except (KeyError, TypeError, ValueError):
            continue
        if when.tzinfo is not None:
            found[p["parameter_code"]] = (value, when)
    flow, temp = found.get(FLOW), found.get(CELSIUS)
    times = [t for _, t in filter(None, (flow, temp))]
    return {
        "observed_at": min(times).isoformat() if times else None,
        "flow_cfs": flow[0] if flow else None,
        "water_temp_f": round(temp[0] * 9 / 5 + 32, 1) if temp else None,
    }


def latest(gauge_id: str, now=time.time, get=fetch, spots_file: Path = SPOTS_FILE) -> dict:
    """The gauge's latest reading. KeyError for a gauge no swim spot uses."""
    if gauge_id not in known_gauges(spots_file):
        raise KeyError(gauge_id)
    with _lock:
        cached = _cache.get(gauge_id)
        if cached and now() - cached[0] < CACHE_S:
            return cached[1]
    result = {"gauge": gauge_id, **reading(get(gauge_id))}
    with _lock:
        _cache[gauge_id] = (now(), result)
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.gauges GAUGE_ID   (a gauge listed in swim-spots.json)")
    print(json.dumps(latest(sys.argv[1]), indent=1))
