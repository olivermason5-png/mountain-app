"""Data types for the risk engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum


class Level(IntEnum):
    """Risk levels, ordered from least to most severe. Unknown is represented as None."""
    FAVORABLE = 0
    CAUTION = 1
    SERIOUS = 2
    NOT_RECOMMENDED = 3


class Confidence(IntEnum):
    LOW = 0
    MEDIUM = 1
    HIGH = 2


class Ground(IntEnum):
    """Walking-surface state, ordered by footing hazard."""
    DRY = 0
    WET = 1
    SNOW = 2
    ICE = 3


class Surface(Enum):
    TRAIL = "trail"        # dirt, roots and rocks
    SLAB = "slab"          # open, angled bedrock
    SCRAMBLE = "scramble"  # steep ledges that need hands


class Sun(Enum):
    """How much sun reaches a section, from the trees around it."""
    SHADE = "shade"
    PARTIAL = "partial"
    OPEN = "open"


class Facing(Enum):
    """The way a section's hillside faces: the way the ground falls away."""
    NORTH = "north"
    EAST = "east"
    SOUTH = "south"
    WEST = "west"


class Activity(Enum):
    HIKE = "hike"
    TRAIL_RUN = "trail_run"


class Tread(Enum):
    GOOD = "good"
    WORN = "worn"
    UNKNOWN = "unknown"


class Traction(Enum):
    NONE = "none"
    MICROSPIKES = "microspikes"
    CRAMPONS = "crampons"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Segment:
    id: str
    name: str
    length_mi: float
    gain_ft: float
    elev_low_ft: float
    elev_high_ft: float
    surface: Surface
    above_treeline: bool
    sun: Sun | None = None           # None: open above treeline, shaded below
    facing: Facing | None = None     # None: flat, mixed or not known


@dataclass(frozen=True)
class Route:
    id: str
    name: str
    segments: tuple[Segment, ...]  # in the order they are hiked
    closed: bool = False
    avalanche_terrain: bool = False   # crosses slopes that can slide in winter, such as Tuckerman Ravine
    radar_gap: bool = False        # radar beam blocked or overshooting at route elevations


@dataclass(frozen=True)
class ForecastHour:
    """One forecast hour starting at `start`.

    Temperature is at ref_elev_ft; wind is at the route's high point.
    """
    start: datetime
    temp_f: float
    ref_elev_ft: float
    wind_mph: float
    gust_mph: float
    precip_prob: float             # 0-1
    freezing_level_ft: float
    thunder_prob: float = 0.0      # 0-1
    visibility_mi: float = 10.0
    freezing_rain: bool = False
    dewpoint_f: float | None = None        # at ref_elev_ft; without it, heat isn't rated
    sky_cover: float | None = None         # 0-1
    sun_elevation_deg: float | None = None # above the horizon, at the middle of the hour
    uv_index: float | None = None


@dataclass(frozen=True)
class Forecast:
    issued_at: datetime
    hours: tuple[ForecastHour, ...]
    models: tuple[str, ...]
    temp_spread_f: float = 0.0       # largest disagreement between models
    precip_prob_spread: float = 0.0


@dataclass(frozen=True)
class RecentHistory:
    precip_48h_in: float
    min_temp_since_precip_f: float   # at ref_elev_ft
    ref_elev_ft: float
    snow_on_ground_above_ft: float | None = None
    snow_depth_in: float | None = None    # on the ground at the highest point checked below treeline
    min_temp_48h_f: float | None = None   # lowest in the last 48 hours, at ref_elev_ft


@dataclass(frozen=True)
class TrailReport:
    observed_at: datetime
    elev_ft: float
    ground: Ground


@dataclass(frozen=True)
class Trip:
    start: datetime
    sunset: datetime
    activity: Activity = Activity.HIKE
    tread: Tread = Tread.UNKNOWN
    traction: Traction = Traction.UNKNOWN
    pace_factor: float = 1.0         # multiplier on book time; 1.0 = book time
    weight_lb: float | None = None   # for the water estimate; None uses the reference weight
    heat_sensitive: bool = False     # not used to heat, or heat affects them more: stricter heat limits


@dataclass(frozen=True)
class Hazard:
    code: str
    level: Level
    message: str
    change_if: str | None = None


@dataclass
class SegmentAssessment:
    segment_id: str
    enter: datetime
    exit: datetime
    level: Level | None              # None = Unknown
    confidence: Confidence
    ground: Ground | None
    hazards: list[Hazard] = field(default_factory=list)
    min_wind_chill_f: float | None = None
    unknown_reason: str | None = None


@dataclass
class TripAssessment:
    level: Level | None              # None = Unknown
    confidence: Confidence
    segments: list[SegmentAssessment]
    route_hazards: list[Hazard]
    est_finish: datetime
    latest_start: datetime
    gear: list[str]
    water_by_segment: list[float] | None   # ounces to drink on each section; None when the
                                           # forecast doesn't cover the whole trip
    water_for_lb: float              # the body weight the water estimate is for
    water_reserve_bottles: int       # extra bottles to carry, beyond what to drink
    forecast_age_min: int
    rules_version: str
    traction_needed: tuple[str, ...] = ()   # what to wear on your feet for snow and ice, most needed first

    @property
    def water_oz(self) -> float | None:
        return None if self.water_by_segment is None else sum(self.water_by_segment)


# ---------------------------------------------------------------- Swimming

class WaterKind(Enum):
    RIVER = "river"   # moving water; flow rules apply
    LAKE = "lake"     # lakes and ponds


class SwimProfile(Enum):
    DIP = "dip"                 # cooling off near shore
    OPEN_WATER = "open_water"   # laps or distance away from shore


class WaterAdvisory(Enum):
    BACTERIA = "bacteria"
    CYANOBACTERIA = "cyanobacteria"


@dataclass(frozen=True)
class SwimSpot:
    id: str
    name: str
    kind: WaterKind
    swimming_allowed: bool = True
    median_flow_cfs: float | None = None   # seasonal median at the linked USGS gauge
    depth_verified: bool = False


@dataclass(frozen=True)
class WaterConditions:
    observed_at: datetime | None = None     # time of the gauge reading
    flow_cfs: float | None = None
    water_temp_f: float | None = None
    advisories: tuple[WaterAdvisory, ...] = ()
    last_tested_at: datetime | None = None  # latest official bacteria sample


@dataclass(frozen=True)
class SwimPlan:
    arrive: datetime
    sunset: datetime
    profile: SwimProfile = SwimProfile.DIP
    alone: bool = True
    after_activity: bool = True
    duration_min: float = 45


@dataclass
class SwimAssessment:
    spot_id: str
    level: Level | None              # None = Unknown
    confidence: Confidence
    hazards: list[Hazard]
    gear: list[str]
    travel_min: float | None
    unknown_reason: str | None
    rules_version: str
