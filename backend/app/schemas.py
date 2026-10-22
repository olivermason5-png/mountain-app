"""Request schemas. They validate input and document the API at /docs.

All datetimes must include a UTC offset, e.g. 2026-07-18T08:00:00-04:00.
"""
from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from risk_engine.models import (
    Activity, Surface, SwimProfile, Traction, Tread, WaterAdvisory, WaterKind,
)


class SegmentIn(BaseModel):
    id: str
    name: str
    length_mi: float = Field(gt=0)
    gain_ft: float = Field(ge=0)
    elev_low_ft: float
    elev_high_ft: float
    surface: Surface
    above_treeline: bool

    @model_validator(mode="after")
    def check_elevations(self) -> SegmentIn:
        if self.elev_high_ft < self.elev_low_ft:
            raise ValueError("elev_high_ft must be at least elev_low_ft")
        return self


class RouteIn(BaseModel):
    id: str
    name: str
    segments: list[SegmentIn] = Field(min_length=1)
    closed: bool = False
    radar_gap: bool = False


class ForecastHourIn(BaseModel):
    start: AwareDatetime
    temp_f: float
    ref_elev_ft: float
    wind_mph: float = Field(ge=0)
    gust_mph: float = Field(ge=0)
    precip_prob: float = Field(ge=0, le=1)
    freezing_level_ft: float
    thunder_prob: float = Field(default=0.0, ge=0, le=1)
    visibility_mi: float = Field(default=10.0, ge=0)
    freezing_rain: bool = False


class ForecastIn(BaseModel):
    issued_at: AwareDatetime
    hours: list[ForecastHourIn]
    models: list[str] = []
    temp_spread_f: float = Field(default=0.0, ge=0)
    precip_prob_spread: float = Field(default=0.0, ge=0, le=1)


class HistoryIn(BaseModel):
    precip_48h_in: float = Field(ge=0)
    min_temp_since_precip_f: float
    ref_elev_ft: float
    snow_on_ground_above_ft: float | None = None


class TrailReportIn(BaseModel):
    observed_at: AwareDatetime
    elev_ft: float
    ground: Literal["DRY", "WET", "SNOW", "ICE"]


class TripIn(BaseModel):
    start: AwareDatetime
    sunset: AwareDatetime
    activity: Activity = Activity.HIKE
    tread: Tread = Tread.UNKNOWN
    traction: Traction = Traction.UNKNOWN
    pace_factor: float = Field(default=1.0, gt=0)


class TripAssessRequest(BaseModel):
    route: RouteIn
    forecast: ForecastIn
    history: HistoryIn
    trip: TripIn
    reports: list[TrailReportIn] = []
    alerts: list[str] = []
    now: AwareDatetime | None = None   # defaults to the server's current time


class SwimSpotIn(BaseModel):
    id: str
    name: str
    kind: WaterKind
    swimming_allowed: bool = True
    median_flow_cfs: float | None = Field(default=None, gt=0)
    depth_verified: bool = False


class WaterConditionsIn(BaseModel):
    observed_at: AwareDatetime | None = None
    flow_cfs: float | None = Field(default=None, ge=0)
    water_temp_f: float | None = None
    advisories: list[WaterAdvisory] = []
    last_tested_at: AwareDatetime | None = None


class SwimPlanIn(BaseModel):
    arrive: AwareDatetime
    sunset: AwareDatetime
    profile: SwimProfile = SwimProfile.DIP
    alone: bool = True
    after_activity: bool = True
    duration_min: float = Field(default=45, gt=0)


class SwimAssessRequest(BaseModel):
    spot: SwimSpotIn
    conditions: WaterConditionsIn
    forecast: ForecastIn
    history: HistoryIn
    plan: SwimPlanIn
    travel_min: float | None = Field(default=None, ge=0)
    now: AwareDatetime | None = None   # defaults to the server's current time
