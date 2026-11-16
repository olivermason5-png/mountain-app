"""Live weather for a hike: the National Weather Service forecast at its high point, plus
its active alerts, the last two days of rain, sunrise and sunset, the UV index and snow on the ground
from Open-Meteo, and the sun's height worked out for every forecast hour.

Returned in the shapes the risk engine takes, so the page can send them straight
to /v1/trips/assess and /v1/swims/assess.
"""
from __future__ import annotations

import http.client
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from risk_engine.config import FREEZING_F, LAPSE_RATE_F_PER_1000FT, RECENT_PRECIP_WET_IN

TRAIL_TZ = ZoneInfo("America/New_York")
NWS_POINTS_URL = "https://api.weather.gov/points/{lat:.4f},{lon:.4f}"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "mountain-app/0.1 (personal hiking conditions project)"  # the weather service asks apps to identify themselves
CACHE_S = 3600          # the weather service updates about hourly
STALE_MAX_S = 6 * 3600  # if the weather service stops answering, the last forecast is shown this long, marked as such
OPEN_METEO_CACHE_S = 2 * 3600   # recent rain, sunrise and UV change slowly, and Open-Meteo limits how often it's asked
RATE_LIMIT_PAUSE_S = 1200       # after Open-Meteo says "too many requests", it isn't asked again for this long
NWS_OBSERVATIONS_URL = "https://api.weather.gov/stations/{station}/observations"
NWS_ALERTS_URL = "https://api.weather.gov/alerts/active?point={lat:.4f},{lon:.4f}"
SUNRISE_DEG = -0.833    # the sun's center is this far below the horizon at sunrise and sunset (refraction and its size)
FORECAST_DAYS = 4
RETRY_WAITS_S = (2, 5)
RETRYABLE = (OSError, http.client.HTTPException)
FT_PER_M = 3.28084
WET_HOUR_IN = 0.01      # an hour with at least this much rain counts as wet
FREEZING_RAIN = ("freezing_rain", "freezing_drizzle")
# Snow on the ground, from the weather models' snow depth at points up the route: the trailhead, the
# high point and two points between, so the snow line is known to about a third of the climb.
SNOW_SAMPLES = 4
SNOW_COVER_IN = 1.0     # this much on the ground counts as snow underfoot (starting value)
SNOW_DEPTH_TO_IN = {"m": 39.3701, "cm": 0.393701, "mm": 0.0393701, "ft": 12.0, "inch": 1.0, "in": 1.0}

UNIT_CONVERSIONS = {
    "wmoUnit:degC": lambda c: c * 9 / 5 + 32,      # to °F
    "wmoUnit:km_h-1": lambda k: k / 1.609344,      # to mph
    "wmoUnit:m": lambda m: m * FT_PER_M / 5280,    # visibility, to miles
    "wmoUnit:percent": lambda p: p,
}

_cache: dict[str, tuple[float, dict]] = {}
_open_meteo: dict[str, tuple[float, dict]] = {}
_open_meteo_paused_until = [0.0]


class RateLimited(RuntimeError):
    """A service said it's been asked too often; asking again straight away only makes it worse."""


def get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "application/geo+json, application/json"})
    error: Exception | None = None
    for wait in (*RETRY_WAITS_S, None):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as caught:
            if caught.code == 429:
                raise RateLimited(f"{urllib.parse.urlparse(url).netloc} asked us to slow down") from caught
            error = caught
            if wait is not None:
                time.sleep(wait)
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


def build_alerts(answer: dict) -> list[dict]:
    """The weather service's active alerts for a point, as {"event", "onset", "ends"} with ISO times
    (ends None when it has no set end), leaving out tests, drafts and cancellations."""
    alerts = []
    for feature in answer.get("features", []):
        p = feature.get("properties", {})
        if p.get("status") != "Actual" or p.get("messageType") == "Cancel" or not p.get("event"):
            continue
        alerts.append({"event": p["event"], "onset": p.get("onset") or p.get("effective"), "ends": p.get("ends")})
    return alerts


def alerts_between(alerts: list[dict], start: datetime, end: datetime) -> list[str]:
    """The names of the alerts in effect at any time from start to end, each once. An alert without
    an end time counts until the weather service lifts it."""
    names = []
    for alert in alerts:
        onset = datetime.fromisoformat(alert["onset"]) if alert.get("onset") else None
        ends = datetime.fromisoformat(alert["ends"]) if alert.get("ends") else None
        if (onset is None or onset < end) and (ends is None or ends > start) and alert["event"] not in names:
            names.append(alert["event"])
    return names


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
    """Rain over the last 48 hours, the coldest it has been since the last wet hour, and the coldest in all 48."""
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
        "min_temp_48h_f": round(min(temps[i] for i in window if temps[i] is not None), 1),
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


def sun_times(lat: float, lon: float, day: date) -> tuple[datetime, datetime]:
    """Sunrise and sunset on a day, to within a minute, from the sun's position (no service needed)."""
    def above(when: datetime) -> bool:
        return sun_elevation_deg(lat, lon, when) > SUNRISE_DEG

    def crossing(lo: datetime, hi: datetime) -> datetime:
        rising = not above(lo)
        while hi - lo > timedelta(seconds=30):
            mid = lo + (hi - lo) / 2
            if above(mid) == rising:
                hi = mid
            else:
                lo = mid
        return (lo + (hi - lo) / 2).replace(second=0, microsecond=0)

    midnight = datetime(day.year, day.month, day.day, tzinfo=TRAIL_TZ)
    noon = midnight + timedelta(hours=12)
    return crossing(midnight, noon), crossing(noon, midnight + timedelta(hours=23, minutes=59))


def days_from_sun(point: tuple[float, float], now: datetime, count: int = FORECAST_DAYS) -> list[dict]:
    """Today and the next few days, with sunrise and sunset worked out from the sun's position."""
    days = []
    for offset in range(count):
        day = now.date() + timedelta(days=offset)
        sunrise, sunset = sun_times(*point, day)
        label = "Today" if offset == 0 else "Tomorrow" if offset == 1 else day.strftime("%A")
        days.append({"date": day.isoformat(), "label": label, "sunrise": sunrise.isoformat(), "sunset": sunset.isoformat()})
    return days


def history_from_observations(observations: dict, station_elev_m: float, now: datetime) -> dict:
    """Rain over the last 48 hours from a weather station's hourly observations, as build_history does."""
    rows = []
    for feature in observations.get("features", []):
        p = feature["properties"]
        when = datetime.fromisoformat(p["timestamp"]).astimezone(TRAIL_TZ)
        if not now - timedelta(hours=48) <= when <= now:
            continue
        rain_mm = (p.get("precipitationLastHour") or {}).get("value")
        temp_c = (p.get("temperature") or {}).get("value")
        rows.append((when, None if rain_mm is None else rain_mm / 25.4, None if temp_c is None else temp_c * 9 / 5 + 32))
    rows.sort()
    if not any(rain is not None for _, rain, _ in rows) or not any(t is not None for _, _, t in rows):
        raise ValueError("the station hasn't reported rain and temperature lately")
    wet = [i for i, (_, rain, _) in enumerate(rows) if (rain or 0) >= WET_HOUR_IN]
    since = rows[wet[-1]:] if wet else rows
    return {
        "precip_48h_in": round(sum(rain or 0 for _, rain, _ in rows), 2),
        "min_temp_since_precip_f": round(min(t for _, _, t in since if t is not None), 1),
        "min_temp_48h_f": round(min(t for _, _, t in rows if t is not None), 1),
        "ref_elev_ft": round(station_elev_m * FT_PER_M),
        "snow_on_ground_above_ft": None,
    }


def assumed_history(forecast: dict) -> dict:
    """When no recent rain can be found: assume the rock could be wet, so the rating errs on the safe side."""
    first = forecast["hours"][0]
    return {"precip_48h_in": RECENT_PRECIP_WET_IN, "min_temp_since_precip_f": first["temp_f"],
            "ref_elev_ft": first["ref_elev_ft"], "snow_on_ground_above_ft": None}


def open_meteo(points: list[tuple[float, float]]) -> list[dict] | None:
    """Open-Meteo's recent rain, sunrise, sunset, UV and snow depth at each point, the high point first,
    in one request, reused for two hours; None when it can't be had. After it says it's been asked too
    often (its free service is shared, and busy), it's left alone a while."""
    key = ";".join(f"{lat:.4f},{lon:.4f}" for lat, lon in points)
    cached = _open_meteo.get(key)
    if cached and time.monotonic() - cached[0] < OPEN_METEO_CACHE_S:
        return cached[1]
    if time.monotonic() < _open_meteo_paused_until[0]:
        return cached[1] if cached else None
    try:
        answer = get_json(open_meteo_url(points))
    except RateLimited:
        _open_meteo_paused_until[0] = time.monotonic() + RATE_LIMIT_PAUSE_S
        return cached[1] if cached else None
    except RuntimeError:
        return cached[1] if cached else None
    places = answer if isinstance(answer, list) else [answer]   # one place comes back on its own, several as a list
    _open_meteo[key] = (time.monotonic(), places)
    return places


def high_point(hike: dict) -> tuple[float, float]:
    route = hike["route"]
    i = max(range(len(route["profile"])), key=lambda k: route["profile"][k][1])
    lat, lon = route["path"][i]
    return lat, lon


def _above_treeline(route: dict, mi: float) -> bool:
    """Whether the route is above treeline at a mile, from its sections in order."""
    end = 0.0
    for segment in route.get("segments", []):
        end += segment["length_mi"]
        if mi <= end + 1e-6:
            return segment["above_treeline"]
    return False


def snow_points(hike: dict) -> list[tuple[float, float, float, bool]]:
    """Where to check for snow on the ground, as (latitude, longitude, elevation in feet, above treeline):
    the high point first, then the trailhead and the points on the way up nearest to a third and two
    thirds of the climb."""
    profile, path = hike["route"]["profile"], hike["route"]["path"]
    top = max(range(len(profile)), key=lambda k: profile[k][1])
    low, high = profile[0][1], profile[top][1]
    picks = [top, 0]
    for share in (1 / 3, 2 / 3)[:SNOW_SAMPLES - 2]:
        target = low + share * (high - low)
        picks.append(min(range(top + 1), key=lambda k: abs(profile[k][1] - target)))
    unique = list(dict.fromkeys(picks))
    return [(path[i][0], path[i][1], profile[i][1], _above_treeline(hike["route"], profile[i][0])) for i in unique]


def snow_cover(places: list[dict], points: list[tuple[float, float, float, bool]], now: datetime) -> dict | None:
    """Snow on the ground up the route: the lowest checked elevation with snow (the snow line, or None
    with no snow found) and the depth in inches at the highest point checked below treeline, since wind
    scours the open summits and the models' depth up there says little about the snow underfoot.
    None if the depths didn't come back."""
    if len(places) != len(points):
        return None
    depths = []
    for place in places:
        hourly = place.get("hourly", {})
        values, unit = hourly.get("snow_depth"), place.get("hourly_units", {}).get("snow_depth")
        if not values or unit not in SNOW_DEPTH_TO_IN:
            return None
        hours = [(t, v) for t, v in zip(hourly["time"], values) if v is not None and _local(t) <= now]
        if not hours:
            return None
        depths.append(max(hours[-1][1], 0.0) * SNOW_DEPTH_TO_IN[unit])
    snowy = [elev for (_, _, elev, _), depth in zip(points, depths) if depth >= SNOW_COVER_IN]
    wooded = [(elev, depth) for (_, _, elev, open_), depth in zip(points, depths) if not open_]
    return {"snow_on_ground_above_ft": round(min(snowy)) if snowy else None,
            "snow_depth_in": round(max(wooded)[1] if wooded else depths[0])}


def open_meteo_url(points: list[tuple[float, float]]) -> str:
    query = urllib.parse.urlencode({
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.4f}" for _, lon in points),
        "hourly": "precipitation,temperature_2m,uv_index,snow_depth", "daily": "sunrise,sunset",
        "past_days": 2, "forecast_days": 4, "timezone": "America/New_York",
        "temperature_unit": "fahrenheit", "precipitation_unit": "inch",
    })
    return f"{OPEN_METEO_FORECAST_URL}?{query}"


def hike_weather(hike: dict, now: datetime | None = None) -> dict:
    """Live weather for a hike, reused for up to an hour. The National Weather Service forecast is needed;
    Open-Meteo's extras aren't: without them, sunrise and sunset are worked out here, recent rain comes
    from the nearest weather station (or, failing that, the rock is assumed to be wet), and UV is left out.
    If the weather service stops answering, the last forecast is shown for a few hours, marked as such."""
    now = now or datetime.now(TRAIL_TZ)
    cached = _cache.get(hike["id"])
    if cached and time.monotonic() - cached[0] < CACHE_S:
        return {**cached[1], "now": now.isoformat()}
    try:
        data = _fetch_weather(hike, now)
    except (RuntimeError, ValueError, KeyError):
        if cached and time.monotonic() - cached[0] < STALE_MAX_S:
            issued = datetime.fromisoformat(cached[1]["forecast"]["issued_at"])
            at = f"{issued.hour % 12 or 12}:{issued.minute:02d} {'AM' if issued.hour < 12 else 'PM'}"
            return {**cached[1], "now": now.isoformat(), "notice": (
                f"The weather service isn't answering right now, so this uses its forecast from {at}. "
                "Check again before you go.")}
        raise
    _cache[hike["id"]] = (time.monotonic(), data)
    return data


def _fetch_weather(hike: dict, now: datetime) -> dict:
    lat, lon = high_point(hike)
    point = get_json(NWS_POINTS_URL.format(lat=lat, lon=lon))["properties"]
    grid = get_json(point["forecastGridData"])
    forecast = get_json(point["forecast"])
    checks = snow_points(hike)
    places = open_meteo([(p_lat, p_lon) for p_lat, p_lon, _, _ in checks])
    om = places[0] if places else None
    periods = build_periods(forecast)
    built = build_forecast(grid, now, (lat, lon), build_uv(om) if om else {})
    notices = []
    try:
        alerts = build_alerts(get_json(NWS_ALERTS_URL.format(lat=lat, lon=lon)))
    except (RuntimeError, ValueError, KeyError, TypeError):
        alerts = []
        notices.append("Weather alerts couldn't be checked, so look for any at weather.gov before you go.")
    history = None
    if om:
        try:
            history = build_history(om, now)
        except ValueError:
            history = None
    if history is None:
        try:
            stations = get_json(point["observationStations"])["features"][0]
            observations = get_json(NWS_OBSERVATIONS_URL.format(station=stations["properties"]["stationIdentifier"]) + "?"
                                    + urllib.parse.urlencode({"start": (now - timedelta(hours=48)).isoformat()}))
            history = history_from_observations(observations, stations["properties"]["elevation"]["value"], now)
        except (RuntimeError, ValueError, KeyError, IndexError, TypeError):
            history = assumed_history(built)
            notices.append("Recent rain couldn't be checked, so the rating assumes the rock may be wet.")
    snow = snow_cover(places, checks, now) if places else None
    if snow:
        history = {**history, **snow}
    return {
        "now": now.isoformat(),
        "forecast": built,
        "history": history,
        "alerts": alerts,
        "days": build_days(om, now) if om else days_from_sun((lat, lon), now),
        "periods": periods,
        "sky": periods[0]["sky"],
        "wind_dir": forecast["properties"]["periods"][0].get("windDirection", ""),
        "notice": " ".join(notices),
        "sources": "Forecast and recent weather from the National Weather Service."
                   + (" Recent rain, sunrise, sunset and UV index from Open-Meteo." if om else "")
                   + (" Snow on the ground estimated from weather models, through Open-Meteo." if snow else ""),
    }
