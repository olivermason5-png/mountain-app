"""Phase 1 risk engine for hiking and trail running.

Rates each route segment for the hours the user is expected to be on it,
then rates the trip as a whole. RULES.md describes the rules in plain English.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable

from . import config as C
from .models import (
    Activity, Confidence, Forecast, ForecastHour, Ground, Hazard, Level,
    RecentHistory, Route, Segment, SegmentAssessment, Surface, TrailReport,
    Traction, Tread, Trip, TripAssessment,
)

_GROUND_TEXT = {Ground.WET: "Wet surfaces", Ground.SNOW: "Snow", Ground.ICE: "Ice"}
_SURFACE_TEXT = {Surface.TRAIL: "the trail", Surface.SLAB: "open slabs",
                 Surface.SCRAMBLE: "steep ledges"}
_GEAR_UPGRADES = (
    ("shoes that have good tread", Tread.GOOD, None),
    ("microspikes", None, Traction.MICROSPIKES),
    ("crampons", None, Traction.CRAMPONS),
)


def clock(dt: datetime) -> str:
    """12-hour clock time for messages, e.g. 9:03 PM."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def label(level: Level | None) -> str:
    return "Unknown" if level is None else level.name.replace("_", " ").capitalize()


def book_minutes(segment: Segment, pace_factor: float = 1.0) -> float:
    base = (C.BOOK_MIN_PER_MILE * segment.length_mi
            + C.BOOK_MIN_PER_1000FT_GAIN * segment.gain_ft / 1000)
    return base * pace_factor


def temp_at_elev(temp_f: float, ref_elev_ft: float, elev_ft: float) -> float:
    return temp_f - C.LAPSE_RATE_F_PER_1000FT * (elev_ft - ref_elev_ft) / 1000


def wind_chill_f(temp_f: float, wind_mph: float) -> float:
    """NWS (2001) wind chill. Returns temp_f outside the formula's valid range."""
    if temp_f > 50 or wind_mph <= 3:
        return temp_f
    v = wind_mph ** 0.16
    return 35.74 + 0.6215 * temp_f - 35.75 * v + 0.4275 * temp_f * v


def hours_overlapping(hours: Iterable[ForecastHour], enter: datetime,
                      exit_: datetime) -> list[ForecastHour]:
    return [h for h in hours if h.start < exit_ and h.start + timedelta(hours=1) > enter]


def _precip_expected(hour: ForecastHour) -> bool:
    return hour.precip_prob >= C.PRECIP_PROB_EXPECTED


def _reports_for(seg: Segment, reports: Iterable[TrailReport], now: datetime) -> list[TrailReport]:
    max_age = timedelta(hours=C.REPORT_MAX_AGE_H)
    tol = C.REPORT_ELEV_TOLERANCE_FT
    return [r for r in reports
            if timedelta(0) <= now - r.observed_at <= max_age
            and seg.elev_low_ft - tol <= r.elev_ft <= seg.elev_high_ft + tol]


def _precip_ground(seg: Segment, hour: ForecastHour) -> Ground:
    if hour.freezing_rain:
        return Ground.ICE
    if seg.elev_high_ft >= hour.freezing_level_ft - C.SNOW_LEVEL_BELOW_FREEZING_FT:
        return Ground.SNOW
    return Ground.WET


def _ground(seg: Segment, lead_in: list[ForecastHour], window: list[ForecastHour],
            history: RecentHistory, reports: list[TrailReport]) -> Ground:
    """Surface state while the user is on the segment.

    lead_in holds the forecast hours between now and the user's arrival, so rain
    forecast for tonight counts toward tomorrow morning's surface.
    """
    # Existing surface: recent reports win; otherwise infer from the last 48 hours.
    if reports:
        ground = max(r.ground for r in reports)
    else:
        ground = Ground.DRY
        snowline = history.snow_on_ground_above_ft
        if snowline is not None and seg.elev_high_ft >= snowline:
            ground = Ground.SNOW
        if history.precip_48h_in >= C.RECENT_PRECIP_WET_IN:
            low = temp_at_elev(history.min_temp_since_precip_f, history.ref_elev_ft,
                               seg.elev_high_ft)
            ground = max(ground, Ground.ICE if low <= C.FREEZING_F else Ground.WET)

    # Precipitation forecast before arrival or while on the segment can only make it worse.
    wet_hours = [h for h in lead_in + window if _precip_expected(h)]
    for h in wet_hours:
        ground = max(ground, _precip_ground(seg, h))

    # Wet surfaces refreeze if the segment reaches freezing after the last wet hour.
    since = wet_hours[-1].start if wet_hours else None
    if ground is Ground.WET and any(
            temp_at_elev(h.temp_f, h.ref_elev_ft, seg.elev_high_ft) <= C.FREEZING_F
            for h in lead_in + window if since is None or h.start >= since):
        ground = Ground.ICE
    return ground


def _footing_level(ground: Ground, surface: Surface, tread: Tread,
                   traction: Traction, activity: Activity) -> Level:
    exposed = surface is not Surface.TRAIL
    has_traction = traction in (Traction.MICROSPIKES, Traction.CRAMPONS)
    if ground is Ground.DRY:
        level = Level.FAVORABLE
    elif ground is Ground.WET:
        if not exposed:
            level = Level.FAVORABLE
        else:
            level = Level.CAUTION if tread is Tread.GOOD else Level.SERIOUS
    elif ground is Ground.SNOW:
        if has_traction:
            level = Level.CAUTION
        else:
            level = Level.NOT_RECOMMENDED if exposed else Level.SERIOUS
    elif traction is Traction.CRAMPONS:
        level = Level.CAUTION
    elif traction is Traction.MICROSPIKES:
        level = Level.SERIOUS if exposed else Level.CAUTION
    else:
        level = Level.NOT_RECOMMENDED if exposed else Level.SERIOUS

    # Running raises the consequence of a slip on any surface that needs care.
    if activity is Activity.TRAIL_RUN and level is Level.CAUTION:
        level = Level.SERIOUS
    return level


def _footing_hazard(seg: Segment, ground: Ground, trip: Trip) -> Hazard | None:
    level = _footing_level(ground, seg.surface, trip.tread, trip.traction, trip.activity)
    if level is Level.FAVORABLE:
        return None
    change_if = None
    for text, tread, traction in _GEAR_UPGRADES:
        alt = _footing_level(ground, seg.surface, tread or trip.tread,
                             traction or trip.traction, trip.activity)
        if alt < level:
            change_if = f"Drops to {label(alt)} with {text}."
            break
    message = (f"{_GROUND_TEXT[ground]} likely on {_SURFACE_TEXT[seg.surface]} "
               f"(tread: {trip.tread.value}, traction: {trip.traction.value}).")
    return Hazard("FOOTING", level, message, change_if)


def _wind_hazard(seg: Segment, window: list[ForecastHour]) -> Hazard | None:
    if not seg.above_treeline:
        return None
    worst, worst_hour = Level.FAVORABLE, None
    for h in window:
        if h.wind_mph >= C.WIND_NOT_REC_MPH or h.gust_mph >= C.WIND_GUST_NOT_REC_MPH:
            level = Level.NOT_RECOMMENDED
        elif h.gust_mph >= C.WIND_GUST_SERIOUS_MPH:
            level = Level.SERIOUS
        elif h.wind_mph >= C.WIND_CAUTION_MPH:
            level = Level.CAUTION
        else:
            level = Level.FAVORABLE
        if level > worst:
            worst, worst_hour = level, h
    if worst_hour is None:
        return None
    return Hazard("WIND", worst,
                  f"Wind {worst_hour.wind_mph:.0f} mph, gusts {worst_hour.gust_mph:.0f} mph "
                  f"above treeline around {clock(worst_hour.start)}.")


def _cold_hazard(seg: Segment, window: list[ForecastHour]) -> tuple[Hazard | None, float | None]:
    coldest = None
    for h in window:
        temp = temp_at_elev(h.temp_f, h.ref_elev_ft, seg.elev_high_ft)
        feels = wind_chill_f(temp, h.wind_mph if seg.above_treeline else 0.0)
        if coldest is None or feels < coldest:
            coldest = feels
    if coldest is None or coldest > C.WIND_CHILL_CAUTION_F:
        return None, coldest
    if coldest <= C.WIND_CHILL_NOT_REC_F:
        level = Level.NOT_RECOMMENDED
    elif coldest <= C.WIND_CHILL_SERIOUS_F:
        level = Level.SERIOUS
    else:
        level = Level.CAUTION
    return Hazard("COLD", level,
                  f"Feels-like temperature near {coldest:.0f}°F at "
                  f"{seg.elev_high_ft:,.0f} ft."), coldest


def _thunder_hazard(seg: Segment, window: list[ForecastHour]) -> Hazard | None:
    prob = max((h.thunder_prob for h in window), default=0.0)
    if prob < C.THUNDER_SERIOUS_PROB:
        return None
    if not seg.above_treeline:
        return Hazard("THUNDER", Level.CAUTION,
                      f"{prob:.0%} chance of thunderstorms on this section.")
    level = Level.NOT_RECOMMENDED if prob >= C.THUNDER_NOT_REC_PROB else Level.SERIOUS
    return Hazard("THUNDER", level, f"{prob:.0%} chance of thunderstorms above treeline.",
                  "Be below treeline before storms are forecast to start.")


def _visibility_hazard(seg: Segment, window: list[ForecastHour]) -> Hazard | None:
    if not seg.above_treeline or not window:
        return None
    vis = min(h.visibility_mi for h in window)
    if vis < C.VIS_SERIOUS_MI:
        level = Level.SERIOUS
    elif vis < C.VIS_CAUTION_MI:
        level = Level.CAUTION
    else:
        return None
    return Hazard("VISIBILITY", level,
                  f"Visibility down to {vis:g} mi above treeline; "
                  "cairns and blazes may be hard to follow.")


def _confidence(forecast_age: timedelta, forecast: Forecast, route: Route,
                window: list[ForecastHour], has_report: bool) -> Confidence:
    score = int(Confidence.HIGH)
    if forecast_age > timedelta(hours=C.FORECAST_AGING_H):
        score -= 1
    if (forecast.temp_spread_f > C.MODEL_TEMP_SPREAD_F
            or forecast.precip_prob_spread > C.MODEL_PRECIP_SPREAD):
        score -= 1
    if route.radar_gap and any(_precip_expected(h) for h in window):
        score -= 1
    if not has_report:
        score = min(score, int(Confidence.MEDIUM))
    return Confidence(max(score, int(Confidence.LOW)))


def _route_hazards(route: Route, alerts: Iterable[str], trip: Trip,
                   finish: datetime, latest_start: datetime) -> list[Hazard]:
    hazards = []
    if route.closed:
        hazards.append(Hazard("CLOSED", Level.NOT_RECOMMENDED, "This route is officially closed."))
    for event in alerts:
        if event in C.ALERTS_NOT_RECOMMENDED:
            level = Level.NOT_RECOMMENDED
        elif event.endswith("Warning"):
            level = Level.SERIOUS
        elif event.endswith(("Watch", "Advisory")):
            level = Level.CAUTION
        else:
            continue
        hazards.append(Hazard("ALERT", level, f"National Weather Service {event} in effect."))

    fix = (f"Start by {clock(latest_start)} to finish with "
           f"{C.DAYLIGHT_BUFFER_MIN} minutes of daylight to spare.")
    if finish > trip.sunset:
        hazards.append(Hazard("DAYLIGHT", Level.SERIOUS,
                              f"Estimated finish {clock(finish)} is after sunset "
                              f"({clock(trip.sunset)}).", fix))
    elif trip.sunset - finish < timedelta(minutes=C.DAYLIGHT_BUFFER_MIN):
        hazards.append(Hazard("DAYLIGHT", Level.CAUTION,
                              f"Estimated finish {clock(finish)} is less than "
                              f"{C.DAYLIGHT_BUFFER_MIN} minutes before sunset "
                              f"({clock(trip.sunset)}).", fix))
    return hazards


def _gear(route: Route, segments: list[SegmentAssessment], any_precip: bool,
          trip: Trip) -> list[str]:
    by_id = {s.id: s for s in route.segments}
    rated = [(by_id[a.segment_id], a) for a in segments if a.ground is not None]
    exposed_ground = [a.ground for seg, a in rated if seg.surface is not Surface.TRAIL]

    gear = ["Headlamp with spare batteries"]
    if any_precip:
        gear.append("Rain shell")
    if any(seg.above_treeline for seg in route.segments) or any(
            a.min_wind_chill_f is not None and a.min_wind_chill_f <= C.WARM_LAYERS_BELOW_F
            for _, a in rated):
        gear.append("Insulating layer, hat, and gloves")
    if any(g >= Ground.WET for g in exposed_ground):
        gear.append("Footwear with good tread")
    if trip.start.month in C.TRACTION_MONTHS or any(a.ground >= Ground.SNOW for _, a in rated):
        gear.append("Microspikes")
    if any(g is Ground.ICE for g in exposed_ground):
        gear.append("Crampons")
    return gear


def evaluate(route: Route, forecast: Forecast, history: RecentHistory,
             reports: Iterable[TrailReport], trip: Trip, now: datetime,
             alerts: Iterable[str] = ()) -> TripAssessment:
    """Rate a planned trip. All datetimes must be timezone-aware."""
    if not route.segments:
        raise ValueError("route has no segments")
    reports = tuple(reports)
    forecast_age = now - forecast.issued_at
    stale = forecast_age > timedelta(hours=C.FORECAST_MAX_AGE_H)

    assessments: list[SegmentAssessment] = []
    any_precip = False
    clock = trip.start
    for seg in route.segments:
        enter = clock
        clock = enter + timedelta(minutes=book_minutes(seg, trip.pace_factor))
        window = hours_overlapping(forecast.hours, enter, clock)

        if stale or not window:
            reason = (f"Forecast is {forecast_age.total_seconds() / 3600:.0f} hours old; "
                      f"ratings need one under {C.FORECAST_MAX_AGE_H} hours."
                      if stale else "No forecast covers the time you would be on this section.")
            assessments.append(SegmentAssessment(
                segment_id=seg.id, enter=enter, exit=clock, level=None,
                confidence=Confidence.LOW, ground=None, unknown_reason=reason))
            continue

        any_precip = any_precip or any(_precip_expected(h) for h in window)
        seg_reports = _reports_for(seg, reports, now)
        lead_in = [h for h in forecast.hours
                   if enter - timedelta(hours=48) <= h.start and h.start + timedelta(hours=1) <= enter]
        ground = _ground(seg, lead_in, window, history, seg_reports)
        cold, coldest = _cold_hazard(seg, window)
        hazards = [h for h in (_footing_hazard(seg, ground, trip), _wind_hazard(seg, window),
                               cold, _thunder_hazard(seg, window),
                               _visibility_hazard(seg, window)) if h]
        confidence = _confidence(forecast_age, forecast, route, window, bool(seg_reports))
        level = max((h.level for h in hazards), default=Level.FAVORABLE)

        # A section is never rated Favorable on low-confidence data.
        if level is Level.FAVORABLE and confidence is Confidence.LOW:
            hazards.append(Hazard("LOW_CONFIDENCE", Level.CAUTION,
                                  "Not enough recent, consistent data to rate this section Favorable.",
                                  "A trail report from the last 72 hours could raise confidence."))
            level = Level.CAUTION

        hazards.sort(key=lambda h: h.level, reverse=True)
        assessments.append(SegmentAssessment(
            segment_id=seg.id, enter=enter, exit=clock, level=level, confidence=confidence,
            ground=ground, hazards=hazards, min_wind_chill_f=coldest))

    finish = clock
    latest_start = trip.sunset - (finish - trip.start) - timedelta(minutes=C.DAYLIGHT_BUFFER_MIN)
    route_hazards = _route_hazards(route, alerts, trip, finish, latest_start)

    # Unknown sections block any overall rating except Not recommended.
    known = [a.level for a in assessments if a.level is not None]
    known += [h.level for h in route_hazards]
    worst = max(known, default=None)
    has_unknown = any(a.level is None for a in assessments)
    overall = None if has_unknown and worst is not Level.NOT_RECOMMENDED else worst

    return TripAssessment(
        level=overall,
        confidence=min(a.confidence for a in assessments),
        segments=assessments,
        route_hazards=route_hazards,
        est_finish=finish,
        latest_start=latest_start,
        gear=_gear(route, assessments, any_precip, trip),
        forecast_age_min=int(forecast_age.total_seconds() // 60),
        rules_version=C.RULES_VERSION,
    )


def level_name(level: Level | None) -> str:
    return "UNKNOWN" if level is None else level.name


def hazard_dict(h: Hazard) -> dict:
    return {"code": h.code, "level": h.level.name, "message": h.message,
            "change_if": h.change_if}


def to_dict(assessment: TripAssessment) -> dict:
    """JSON-ready output shared by the website, public API and MCP server."""
    all_hazards = assessment.route_hazards + [h for s in assessment.segments for h in s.hazards]
    top, seen = [], set()
    for h in sorted(all_hazards, key=lambda h: h.level, reverse=True):
        if h.message not in seen:
            seen.add(h.message)
            top.append(hazard_dict(h))
        if len(top) == 3:
            break

    return {
        "rules_version": assessment.rules_version,
        "level": level_name(assessment.level),
        "confidence": assessment.confidence.name,
        "forecast_age_min": assessment.forecast_age_min,
        "est_finish": assessment.est_finish.isoformat(),
        "latest_start": assessment.latest_start.isoformat(),
        "top_reasons": top,
        "route_hazards": [hazard_dict(h) for h in assessment.route_hazards],
        "segments": [{
            "segment_id": s.segment_id,
            "enter": s.enter.isoformat(),
            "exit": s.exit.isoformat(),
            "level": level_name(s.level),
            "confidence": s.confidence.name,
            "ground": None if s.ground is None else s.ground.name,
            "hazards": [hazard_dict(h) for h in s.hazards],
            "unknown_reason": s.unknown_reason,
        } for s in assessment.segments],
        "gear": assessment.gear,
        "notice": C.NOTICE,
    }
