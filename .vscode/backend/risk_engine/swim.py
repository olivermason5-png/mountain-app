"""Swim module: rates a lake or river spot for a planned swim.

Uses the same rating scale, confidence rules and output shape as the trip
engine. RULES.md describes the rules in plain English.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import config as C
from .engine import clock, hazard_dict, hours_overlapping, level_name
from .models import (
    Confidence, Forecast, Hazard, Level, RecentHistory, SwimAssessment, SwimPlan,
    SwimProfile, SwimSpot, WaterConditions, WaterKind,
)


def _fresh_obs(conditions: WaterConditions, now: datetime) -> bool:
    return (conditions.observed_at is not None
            and timedelta(0) <= now - conditions.observed_at
            <= timedelta(hours=C.WATER_OBS_MAX_AGE_H))


def _flow_ratio(spot: SwimSpot, conditions: WaterConditions, now: datetime) -> float | None:
    if (spot.kind is not WaterKind.RIVER or not _fresh_obs(conditions, now)
            or conditions.flow_cfs is None or not spot.median_flow_cfs):
        return None
    return conditions.flow_cfs / spot.median_flow_cfs


def _water_temp(conditions: WaterConditions, now: datetime) -> float | None:
    return conditions.water_temp_f if _fresh_obs(conditions, now) else None


def _hazards(spot: SwimSpot, conditions: WaterConditions, forecast: Forecast,
             history: RecentHistory, plan: SwimPlan, now: datetime) -> list[Hazard]:
    hazards = []
    end = plan.arrive + timedelta(minutes=plan.duration_min)

    if not spot.swimming_allowed:
        hazards.append(Hazard("NOT_PERMITTED", Level.NOT_RECOMMENDED,
                              "Swimming is not permitted here."))
    for advisory in conditions.advisories:
        hazards.append(Hazard("ADVISORY", Level.NOT_RECOMMENDED,
                              f"Active {advisory.value} advisory for this water.",
                              "Wait until the state lifts the advisory."))

    rain = history.precip_48h_in
    if rain >= C.SWIM_RAIN_CAUTION_IN:
        level = Level.SERIOUS if rain >= C.SWIM_RAIN_SERIOUS_IN else Level.CAUTION
        hazards.append(Hazard("RAIN_RUNOFF", level,
                              f'{rain:.1f}" of rain in the last 48 hours; runoff raises '
                              "bacteria levels.",
                              "Usually improves a day or two after the rain ends."))

    ratio = _flow_ratio(spot, conditions, now)
    if ratio is not None and ratio >= C.FLOW_CAUTION_RATIO:
        if ratio >= C.FLOW_NOT_REC_RATIO:
            level = Level.NOT_RECOMMENDED
        elif ratio >= C.FLOW_SERIOUS_RATIO:
            level = Level.SERIOUS
        else:
            level = Level.CAUTION
        hazards.append(Hazard("HIGH_FLOW", level,
                              f"River running {ratio:.1f} times its normal flow for the season; "
                              "currents are stronger than they look."))

    water_temp = _water_temp(conditions, now)
    if water_temp is not None and water_temp < C.COLD_WATER_CAUTION_F:
        level = Level.SERIOUS if water_temp < C.COLD_WATER_SERIOUS_F else Level.CAUTION
        hazards.append(Hazard("COLD_WATER", level,
                              f"Water near {water_temp:.0f}°F; cold shock can cause gasping "
                              "and loss of breath control. Enter slowly."))

    window = hours_overlapping(forecast.hours, plan.arrive, end)
    thunder = max((h.thunder_prob for h in window), default=0.0)
    if thunder >= C.THUNDER_SERIOUS_PROB:
        level = (Level.NOT_RECOMMENDED if thunder >= C.THUNDER_NOT_REC_PROB
                 else Level.SERIOUS)
        hazards.append(Hazard("THUNDER", level,
                              f"{thunder:.0%} chance of thunderstorms during your swim.",
                              "Leave the water at the first sound of thunder."))

    latest_arrival = plan.sunset - timedelta(minutes=plan.duration_min)
    if plan.arrive >= plan.sunset:
        hazards.append(Hazard("DAYLIGHT", Level.NOT_RECOMMENDED,
                              f"Arrival is after sunset ({clock(plan.sunset)})."))
    elif end > plan.sunset:
        hazards.append(Hazard("DAYLIGHT", Level.SERIOUS,
                              f"Swim would end after sunset ({clock(plan.sunset)}).",
                              f"Arrive by {clock(latest_arrival)}."))

    if plan.alone:
        open_water = plan.profile is SwimProfile.OPEN_WATER
        message = "Swimming alone"
        if open_water:
            message += " away from shore"
        if plan.after_activity:
            message += " after a hike or run, when fatigue is higher"
        hazards.append(Hazard("ALONE", Level.SERIOUS if open_water else Level.CAUTION,
                              message + ".", "Swim with a partner."))

    if not spot.depth_verified:
        hazards.append(Hazard("DEPTH_UNVERIFIED", Level.CAUTION,
                              "Depth not verified; enter feet first and do not jump or dive."))
    return hazards


def _confidence(spot: SwimSpot, conditions: WaterConditions, forecast: Forecast,
                now: datetime) -> Confidence:
    score = int(Confidence.HIGH)
    if now - forecast.issued_at > timedelta(hours=C.FORECAST_AGING_H):
        score -= 1
    if spot.kind is WaterKind.RIVER and _flow_ratio(spot, conditions, now) is None:
        score -= 1
    tested = conditions.last_tested_at
    if tested is None or now - tested > timedelta(days=C.WATER_TEST_MAX_AGE_D):
        score -= 1
    return Confidence(max(score, int(Confidence.LOW)))


def _gear(spot: SwimSpot, conditions: WaterConditions, plan: SwimPlan,
          now: datetime) -> list[str]:
    gear = []
    if spot.kind is WaterKind.RIVER:
        gear.append("Water shoes with grip for slick rocks")
    water_temp = _water_temp(conditions, now)
    if water_temp is None or water_temp < C.COLD_WATER_CAUTION_F:
        gear.append("Dry, warm layer for after")
    if plan.profile is SwimProfile.OPEN_WATER:
        gear.append("Bright swim cap and tow float")
    return gear


def evaluate_swim(spot: SwimSpot, conditions: WaterConditions, forecast: Forecast,
                  history: RecentHistory, plan: SwimPlan, now: datetime,
                  travel_min: float | None = None) -> SwimAssessment:
    """Rate a planned swim. All datetimes must be timezone-aware."""
    hazards = _hazards(spot, conditions, forecast, history, plan, now)
    end = plan.arrive + timedelta(minutes=plan.duration_min)
    forecast_age = now - forecast.issued_at

    unknown_reason = None
    if forecast_age > timedelta(hours=C.FORECAST_MAX_AGE_H):
        unknown_reason = (f"Forecast is {forecast_age.total_seconds() / 3600:.0f} hours old; "
                          f"ratings need one under {C.FORECAST_MAX_AGE_H} hours.")
    elif not hours_overlapping(forecast.hours, plan.arrive, end):
        unknown_reason = "No forecast covers the time of your swim."

    confidence = Confidence.LOW if unknown_reason else _confidence(spot, conditions, forecast, now)
    worst = max((h.level for h in hazards), default=Level.FAVORABLE)

    if unknown_reason:
        # Without a forecast, only a known Not recommended can be reported.
        level = worst if worst is Level.NOT_RECOMMENDED else None
    elif worst is Level.FAVORABLE and confidence is Confidence.LOW:
        hazards.append(Hazard("LOW_CONFIDENCE", Level.CAUTION,
                              "Not enough recent water data to rate this spot Favorable.",
                              "A current gauge reading or recent water test could raise confidence."))
        level = Level.CAUTION
    else:
        level = worst

    hazards.sort(key=lambda h: h.level, reverse=True)
    return SwimAssessment(
        spot_id=spot.id, level=level, confidence=confidence, hazards=hazards,
        gear=_gear(spot, conditions, plan, now), travel_min=travel_min,
        unknown_reason=unknown_reason, rules_version=C.RULES_VERSION)


def rank_swims(assessments: list[SwimAssessment]) -> list[SwimAssessment]:
    """Best rating first, then shortest travel. Unknown sorts after Serious."""
    def key(a: SwimAssessment) -> tuple[float, float]:
        order = 2.5 if a.level is None else float(a.level)
        travel = a.travel_min if a.travel_min is not None else float("inf")
        return order, travel
    return sorted(assessments, key=key)


def swim_to_dict(assessment: SwimAssessment) -> dict:
    """JSON-ready output shared by the website, public API and MCP server."""
    return {
        "rules_version": assessment.rules_version,
        "spot_id": assessment.spot_id,
        "level": level_name(assessment.level),
        "confidence": assessment.confidence.name,
        "travel_min": assessment.travel_min,
        "hazards": [hazard_dict(h) for h in assessment.hazards],
        "gear": assessment.gear,
        "unknown_reason": assessment.unknown_reason,
        "notice": C.NOTICE,
    }
