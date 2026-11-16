"""Request schemas. They validate input and document the API at /docs.

All datetimes must include a UTC offset, e.g. 2026-07-18T08:00:00-04:00.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

# Limits on what a request may hold, well above any real hike, so no request can tie up the server:
# routes on the site have under 40 sections and a week of hourly forecast is about 170 hours.
MAX_SEGMENTS = 200
MAX_HOURS = 400
MAX_ITEMS = 100     # trail reports, alerts and forecast model names
ID_LENGTH, NAME_LENGTH, TEXT_LENGTH = 64, 200, 120
ShortText = Annotated[str, Field(max_length=TEXT_LENGTH)]
from risk_engine.models import (
    Activity,
    Facing,
    Sun,
    Surface,
    SwimProfile,
    Traction,
    Tread,
    WaterAdvisory,
    WaterKind,
)


class SegmentIn(BaseModel):
    id: str = Field(max_length=ID_LENGTH)
    name: str = Field(max_length=NAME_LENGTH)
    length_mi: float = Field(gt=0)
    gain_ft: float = Field(ge=0)
    elev_low_ft: float
    elev_high_ft: float
    surface: Surface
    above_treeline: bool
    sun: Sun | None = Field(default=None, description="Sun reaching the section; default: open above treeline, shade below")
    facing: Facing | None = Field(default=None, description="The way the section's hillside faces; none when flat or mixed")

    @model_validator(mode="after")
    def check_elevations(self) -> SegmentIn:
        if self.elev_high_ft < self.elev_low_ft:
            raise ValueError("elev_high_ft must be at least elev_low_ft")
        return self


class RouteIn(BaseModel):
    id: str = Field(max_length=ID_LENGTH)
    name: str = Field(max_length=NAME_LENGTH)
    segments: list[SegmentIn] = Field(min_length=1, max_length=MAX_SEGMENTS)
    closed: bool = False
    avalanche_terrain: bool = Field(default=False, description="The route crosses avalanche terrain")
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
    dewpoint_f: float | None = Field(default=None, description="At ref_elev_ft; needed for the heat rating")
    sky_cover: float | None = Field(default=None, ge=0, le=1)
    sun_elevation_deg: float | None = Field(default=None, ge=-90, le=90)
    uv_index: float | None = Field(default=None, ge=0)


class ForecastIn(BaseModel):
    issued_at: AwareDatetime
    hours: list[ForecastHourIn] = Field(max_length=MAX_HOURS)
    models: list[ShortText] = Field(default=[], max_length=MAX_ITEMS)
    temp_spread_f: float = Field(default=0.0, ge=0)
    precip_prob_spread: float = Field(default=0.0, ge=0, le=1)


class HistoryIn(BaseModel):
    precip_48h_in: float = Field(ge=0)
    min_temp_since_precip_f: float
    ref_elev_ft: float
    snow_on_ground_above_ft: float | None = None
    snow_depth_in: float | None = Field(default=None, ge=0, description="Snow on the ground at the route's highest point below treeline")
    min_temp_48h_f: float | None = Field(default=None, description="Lowest temperature in the last 48 hours, at ref_elev_ft")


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
    pace_factor: float = Field(default=1.0, gt=0, le=4)
    weight_lb: float | None = Field(default=None, ge=50, le=500, description="For the water estimate")
    heat_sensitive: bool = Field(default=False, description="Not used to heat, or heat affects them more")


class TripAssessRequest(BaseModel):
    route: RouteIn
    forecast: ForecastIn
    history: HistoryIn
    trip: TripIn
    reports: list[TrailReportIn] = Field(default=[], max_length=MAX_ITEMS)
    alerts: list[ShortText] = Field(default=[], max_length=MAX_ITEMS)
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
    advisories: list[WaterAdvisory] = Field(default=[], max_length=MAX_ITEMS)
    last_tested_at: AwareDatetime | None = None


class SwimPlanIn(BaseModel):
    arrive: AwareDatetime
    sunset: AwareDatetime
    profile: SwimProfile = SwimProfile.DIP
    alone: bool = True
    after_activity: bool = True
    duration_min: float = Field(default=45, gt=0, le=720)


class SwimAssessRequest(BaseModel):
    spot: SwimSpotIn
    conditions: WaterConditionsIn
    forecast: ForecastIn
    history: HistoryIn
    plan: SwimPlanIn
    travel_min: float | None = Field(default=None, ge=0, le=720)
    now: AwareDatetime | None = None   # defaults to the server's current time


class ReferralRequest(BaseModel):
    area: str = Field(max_length=64, description="Trailhead area key from data/food-picks.json")
    place: str = Field(max_length=120, description="Place name, exactly as it appears in data/food-picks.json")
    action: Literal["directions", "calendar"]


class TrailReportClickRequest(BaseModel):
    hike: str = Field(max_length=64, description="Hike id from data/trail-reports.json")
    action: Literal["read", "post"]


class VisitRequest(BaseModel):
    kind: Literal["new", "returning"]


class HikeViewRequest(BaseModel):
    hike: str = Field(max_length=64, description="Hike id from data/hikes/index.json")
