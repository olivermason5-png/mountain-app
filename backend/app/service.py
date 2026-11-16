"""Maps validated request data onto the risk engine and back.

Takes the plain dicts produced by the request schemas' model_dump(), so it
has no web-framework dependency and can be tested on its own.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from risk_engine import evaluate, evaluate_swim, swim_to_dict, to_dict
from risk_engine.models import (
    Activity,
    Facing,
    Forecast,
    ForecastHour,
    Ground,
    RecentHistory,
    Route,
    Segment,
    Sun,
    Surface,
    SwimPlan,
    SwimProfile,
    SwimSpot,
    Traction,
    TrailReport,
    Tread,
    Trip,
    WaterAdvisory,
    WaterConditions,
    WaterKind,
)

Data = dict[str, Any]


def build_segment(s: Data) -> Segment:
    return Segment(id=s["id"], name=s["name"], length_mi=s["length_mi"], gain_ft=s["gain_ft"],
                   elev_low_ft=s["elev_low_ft"], elev_high_ft=s["elev_high_ft"],
                   surface=Surface(s["surface"]), above_treeline=s["above_treeline"],
                   sun=Sun(s["sun"]) if s.get("sun") else None,
                   facing=Facing(s["facing"]) if s.get("facing") else None)


def build_route(d: Data) -> Route:
    segments = tuple(build_segment(s) for s in d["segments"])
    return Route(id=d["id"], name=d["name"], segments=segments,
                 closed=d["closed"], avalanche_terrain=d.get("avalanche_terrain", False), radar_gap=d["radar_gap"])


def build_forecast(d: Data) -> Forecast:
    return Forecast(issued_at=d["issued_at"],
                    hours=tuple(ForecastHour(**h) for h in d["hours"]),
                    models=tuple(d["models"]),
                    temp_spread_f=d["temp_spread_f"],
                    precip_prob_spread=d["precip_prob_spread"])


def build_history(d: Data) -> RecentHistory:
    return RecentHistory(**d)


def build_reports(items: list[Data]) -> tuple[TrailReport, ...]:
    return tuple(TrailReport(observed_at=r["observed_at"], elev_ft=r["elev_ft"],
                             ground=Ground[r["ground"]]) for r in items)


def build_trip(d: Data) -> Trip:
    return Trip(start=d["start"], sunset=d["sunset"],
                activity=Activity(d["activity"]), tread=Tread(d["tread"]),
                traction=Traction(d["traction"]), pace_factor=d["pace_factor"],
                weight_lb=d.get("weight_lb"), heat_sensitive=d.get("heat_sensitive", False))


def build_swim_spot(d: Data) -> SwimSpot:
    return SwimSpot(**{**d, "kind": WaterKind(d["kind"])})


def build_water_conditions(d: Data) -> WaterConditions:
    return WaterConditions(**{**d, "advisories": tuple(WaterAdvisory(a) for a in d["advisories"])})


def build_swim_plan(d: Data) -> SwimPlan:
    return SwimPlan(**{**d, "profile": SwimProfile(d["profile"])})


def _now(d: Data) -> datetime:
    return d["now"] or datetime.now(UTC)


def assess_trip(d: Data) -> Data:
    result = evaluate(build_route(d["route"]), build_forecast(d["forecast"]),
                      build_history(d["history"]), build_reports(d["reports"]),
                      build_trip(d["trip"]), _now(d), tuple(d["alerts"]))
    return to_dict(result)


def assess_swim(d: Data) -> Data:
    result = evaluate_swim(build_swim_spot(d["spot"]), build_water_conditions(d["conditions"]),
                           build_forecast(d["forecast"]), build_history(d["history"]),
                           build_swim_plan(d["plan"]), _now(d), d["travel_min"])
    return swim_to_dict(result)
