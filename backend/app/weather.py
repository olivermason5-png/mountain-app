"""Live weather for a hike: the National Weather Service forecast at its high point, plus
the last two days of rain, sunrise and sunset, and the UV index from Open-Meteo, and the
sun's height worked out for every forecast hour.

Returned in the shapes the risk engine takes, so the page can send them straight
to /v1/trips/assess and /v1/swims/assess.
"""
from __future__ import annotations

import http.client
import json
import math
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from risk_engine.config import FREEZING_F, LAPSE_RATE_F_PER_1000FT

TRAIL_TZ = ZoneInfo("America/New_York")
NWS_POINTS_URL = "https://api.weather.gov/points/{lat:.4f},{lon:.4f}"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "mountain-app/0.1 (personal hiking conditions project)"  # the weather service asks apps to identify themselves
CACHE_S = 3600          # the weather service updates about hourly
RETRY_WAITS_S = (2, 5)
RETRYABLE = (OSError, http.client.HTTPException)
FT_PER_M = 3.28084
WET_HOUR_IN = 0.01      # an hour with at least this much rain counts as wet
FREEZING_RAIN = ("freezing_rain", "freezing_drizzle")

UNIT_CONVERSIONS = {
    "wmoUnit:degC": lambda c: c * 9 / 5 + 32,      # to °F
    "wmoUnit:km_h-1": lambda k: k / 1.609344,      # to mph
    "wmoUnit:m": lambda m: m * FT_PER_M / 5280,    # visibility, to miles
    "wmoUnit:percent": lambda p: p,
}

_cache: dict[str, tuple[float, dict]] = {}


def get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "application/geo+json, application/json"})
    error: Exception | None = None
    for wait in (*RETRY_WAITS_S, None):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (*RETRYABLE, ValueError) as caught:
            error = caught
            if wait is not None:
                time.sleep(wait)
    raise RuntimeError(f"couldn't reach {urllib.parse.urlparse(url).netloc}: {error}")


def parse_duration(text: str) -> timedelta:
    """ISO 8601 durations as the weather service writes them, such as PT1H, PT6H or P1DT12H."""
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", text)
    if not match or text in ("P", "PT"):
        raise ValueError(f"unexpected duration {text!r}")
    days, hours, minutes = (int(g or 0) for g in match.groups())
    return timedelta(days=days, hours=hours, minutes=minutes)


def expand_hourly(layer: dict) -> dict[datetime, object]:
    """One value per hour from a forecast layer whose values each cover a span of hours."""
    unit = layer.get("uom")
    if unit is not None and unit not in UNIT_CONVERSIONS:
        raise ValueError(f"unexpected unit {unit}")
    convert = UNIT_CONVERSIONS.get(unit)
    hourly = {}
    for item in layer.get("values", []):
        start_text, span_text = item["validTime"].split("/")
        start = datetime.fromisoformat(start_text)
        value = item["value"]
        if convert and value is not None:
            value = convert(value)
        for h in range(max(1, round(parse_duration(span_text) / timedelta(hours=1)))):
            hourly[start + timedelta(hours=h)] = value
    return hourly


def freezing_level_ft(temp_f: float, ref_elev_ft: float) -> float:
    """Where the air reaches freezing, using the engine's lapse rate."""
    return ref_elev_ft + (temp_f - FREEZING_F) / LAPSE_RATE_F_PER_1000FT * 1000


def sun_elevation_deg(lat: float, lon: float, when: datetime) -> float:
    """The sun's height above the horizon (NOAA's general solar position equations)."""
    utc = when.astimezone(ZoneInfo("UTC"))
    hour = utc.hour + utc.minute / 60
    g = 2 * math.pi / 365 * (utc.timetuple().tm_yday - 1 + (hour - 12) / 24)   # the year so far, as an angle
    eq_time = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                        - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    hour_angle = math.radians((hour * 60 + eq_time + 4 * lon) / 4 - 180)
    lat_r = math.radians(lat)
    cos_zenith = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(hour_angle)
    return 90 - math.degrees(math.acos(min(max(cos_zenith, -1.0), 1.0)))


def build_uv(om: dict) -> dict[datetime, float]:
    """UV index by hour from Open-Meteo."""
    return {_local(t): uv for t, uv in zip(om["hourly"]["time"], om["hourly"]["uv_index"]) if uv is not None}


def build_forecast(grid: dict, now: datetime, point: tuple[float, float], uv: dict[datetime, float]) -> dict:
    """Hourly forecast from the weather service's grid data, from the current hour on, with
    the sun's height at point (latitude, longitude) and the UV index for each hour."""
    props = grid["properties"]
    if props["elevation"]["unitCode"] != "wmoUnit:m":
        raise ValueError(f"unexpected elevation unit {props['elevation']['unitCode']}")
    ref_elev_ft = props["elevation"]["value"] * FT_PER_M
    temps = expand_hourly(props["temperature"])
    winds = expand_hourly(props["windSpeed"])
    precip = expand_hourly(props["probabilityOfPrecipitation"])
    gusts = expand_hourly(props.get("windGust", {}))
    thunder = expand_hourly(props.get("probabilityOfThunder", {}))
    visibility = expand_hourly(props.get("visibility", {}))
    weather = expand_hourly(props.get("weather", {}))
    dewpoints = expand_hourly(props.get("dewpoint", {}))
    sky = expand_hourly(props.get("skyCover", {}))

    hours = []
    for start in sorted(temps):
        temp, wind = temps[start], winds.get(start)
        if start + timedelta(hours=1) <= now or temp is None or wind is None:
            continue
        hours.append({
            "start": start.astimezone(TRAIL_TZ).isoformat(),
            "temp_f": round(temp, 1),
            "ref_elev_ft": round(ref_elev_ft),
            "wind_mph": round(wind, 1),
            "gust_mph": round(max(gusts.get(start) or 0, wind), 1),
            "precip_prob": (precip.get(start) or 0) / 100,
            "freezing_level_ft": round(freezing_level_ft(temp, ref_elev_ft)),
            "thunder_prob": (thunder.get(start) or 0) / 100,
            "visibility_mi": round(visibility.get(start) or 10.0, 2),
            "freezing_rain": any(w.get("weather") in FREEZING_RAIN for w in weather.get(start) or []),
            "dewpoint_f": None if dewpoints.get(start) is None else round(dewpoints[start], 1),
            "sky_cover": None if sky.get(start) is None else sky[start] / 100,
            "sun_elevation_deg": round(sun_elevation_deg(*point, start + timedelta(minutes=30)), 1),
            "uv_index": uv.get(start),
        })
    if not hours:
        raise ValueError("the forecast has no hours from now on")
    return {
        "issued_at": datetime.fromisoformat(props["updateTime"]).astimezone(TRAIL_TZ).isoformat(),
        "hours": hours,
        "models": ["National Weather Service"],
        "temp_spread_f": 0.0,
        "precip_prob_spread": 0.0,
    }


def build_periods(forecast: dict, count: int = 6) -> list[dict]:
    """The weather service's plain-language periods: Today, Tonight, Wednesday and so on."""
    periods = []
    for p in forecast["properties"]["periods"][:count]:
        temp = p["temperature"] if p.get("temperatureUnit", "F") == "F" else p["temperature"] * 9 / 5 + 32
        periods.append({
            "name": p["name"],
            "sky": p["shortForecast"],
            "temp_f": round(temp),
            "wind": f"{p['windSpeed']} {p.get('windDirection', '')}".strip(),
            "precip_pct": round((p.get("probabilityOfPrecipitation") or {}).get("value") or 0),
            "is_day": p["isDaytime"],
        })
    return periods


def _local(text: str) -> datetime:
    """Open-Meteo writes local times without an offset when asked for the trail's time zone."""
    return datetime.fromisoformat(text).replace(tzinfo=TRAIL_TZ)


def build_history(om: dict, now: datetime) -> dict:
    """Rain over the last 48 hours, and the coldest it has been since the last wet hour."""
    times = [_local(t) for t in om["hourly"]["time"]]
    rain = om["hourly"]["precipitation"]
    temps = om["hourly"]["temperature_2m"]
    window = [i for i, t in enumerate(times) if now - timedelta(hours=48) <= t <= now]
    if not window:
        raise ValueError("no recent hours in the rain history")
    wet = [i for i in window if (rain[i] or 0) >= WET_HOUR_IN]
    since = [i for i in window if i >= wet[-1]] if wet else window
    return {
        "precip_48h_in": round(sum(rain[i] or 0 for i in window), 2),
        "min_temp_since_precip_f": round(min(temps[i] for i in since if temps[i] is not None), 1),
        "ref_elev_ft": round(om["elevation"] * FT_PER_M),
        "snow_on_ground_above_ft": None,
    }


def build_days(om: dict, now: datetime) -> list[dict]:
    """Each forecast day with a friendly label, its sunrise and its sunset."""
    days = []
    daily = om["daily"]
    for date_text, sunrise_text, sunset_text in zip(daily["time"], daily["sunrise"], daily["sunset"]):
        day = datetime.fromisoformat(date_text).date()
        offset = (day - now.date()).days
        if offset < 0:
            continue
        label = "Today" if offset == 0 else "Tomorrow" if offset == 1 else day.strftime("%A")
        days.append({"date": date_text, "label": label, "sunrise": _local(sunrise_text).isoformat(),
                     "sunset": _local(sunset_text).isoformat()})
    return days


def high_point(hike: dict) -> tuple[float, float]:
    route = hike["route"]
    i = max(range(len(route["profile"])), key=lambda k: route["profile"][k][1])
    lat, lon = route["path"][i]
    return lat, lon


def open_meteo_url(lat: float, lon: float) -> str:
    query = urllib.parse.urlencode({
        "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
        "hourly": "precipitation,temperature_2m,uv_index", "daily": "sunrise,sunset",
        "past_days": 2, "forecast_days": 4, "timezone": "America/New_York",
        "temperature_unit": "fahrenheit", "precipitation_unit": "inch",
    })
    return f"{OPEN_METEO_FORECAST_URL}?{query}"


def hike_weather(hike: dict, now: datetime | None = None) -> dict:
    """Live weather for a hike, reused for up to an hour."""
    now = now or datetime.now(TRAIL_TZ)
    cached = _cache.get(hike["id"])
    if cached and time.monotonic() - cached[0] < CACHE_S:
        return {**cached[1], "now": now.isoformat()}

    lat, lon = high_point(hike)
    point = get_json(NWS_POINTS_URL.format(lat=lat, lon=lon))["properties"]
    grid = get_json(point["forecastGridData"])
    forecast = get_json(point["forecast"])
    om = get_json(open_meteo_url(lat, lon))
    periods = build_periods(forecast)
    data = {
        "now": now.isoformat(),
        "forecast": build_forecast(grid, now, (lat, lon), build_uv(om)),
        "history": build_history(om, now),
        "days": build_days(om, now),
        "periods": periods,
        "sky": periods[0]["sky"],
        "wind_dir": forecast["properties"]["periods"][0].get("windDirection", ""),
        "sources": "Forecast from the National Weather Service. Recent rain, sunrise, sunset and UV index from Open-Meteo.",
    }
    _cache[hike["id"]] = (time.monotonic(), data)
    return data
