"""Tunable thresholds for the Phase 1 risk engine.

Each value is labeled with its basis:
  (guidance)       taken from a published convention or formula
  (starting value) an initial setting, to be tuned against trail reports
                   and incident data; not yet validated
"""

RULES_VERSION = "1.2.0"

NOTICE = (
    "Informational only. Mountain conditions change quickly and forecasts can be "
    "wrong. Verify with official sources and turn back when in doubt."
)

# Timing: AMC White Mountain Guide book time (guidance)
BOOK_MIN_PER_MILE = 30
BOOK_MIN_PER_1000FT_GAIN = 30

# Temperature with elevation: standard atmosphere, 6.5 C/km (guidance)
LAPSE_RATE_F_PER_1000FT = 3.5

# Snow can reach about 1,000 ft below the freezing level (guidance, rule of thumb)
SNOW_LEVEL_BELOW_FREEZING_FT = 1000
FREEZING_F = 32.0

# Precipitation
PRECIP_PROB_EXPECTED = 0.30   # (starting value)
RECENT_PRECIP_WET_IN = 0.10   # 48-hour total that leaves rock wet (starting value)

# Trail reports
REPORT_MAX_AGE_H = 72             # (starting value)
REPORT_ELEV_TOLERANCE_FT = 500    # (starting value)

# Wind above treeline, mph (starting values)
WIND_CAUTION_MPH = 30
WIND_GUST_SERIOUS_MPH = 50
WIND_NOT_REC_MPH = 50
WIND_GUST_NOT_REC_MPH = 65

# Wind chill, F. NWS chart: frostbite in about 30 minutes at -18 F,
# about 10 minutes near -35 F (guidance). Caution level is a starting value.
WIND_CHILL_CAUTION_F = 0
WIND_CHILL_SERIOUS_F = -18
WIND_CHILL_NOT_REC_F = -35
WARM_LAYERS_BELOW_F = 40          # adds warm layers to the gear list (starting value)

# Thunderstorms, probability 0-1 (starting values)
THUNDER_SERIOUS_PROB = 0.30
THUNDER_NOT_REC_PROB = 0.60

# Visibility above treeline, miles (starting values)
VIS_CAUTION_MI = 1.0
VIS_SERIOUS_MI = 0.25

# Daylight margin at the estimated finish, minutes (starting value)
DAYLIGHT_BUFFER_MIN = 60

# Forecast freshness and model agreement (starting values)
FORECAST_AGING_H = 6
FORECAST_MAX_AGE_H = 12
MODEL_TEMP_SPREAD_F = 5.0
MODEL_PRECIP_SPREAD = 0.30

# Months when traction is on the gear list regardless of forecast
# (White Mountains shoulder and winter season practice)
TRACTION_MONTHS = frozenset({10, 11, 12, 1, 2, 3, 4, 5})

# NWS alerts that make a trip Not recommended; other Warnings are Serious,
# Watches and Advisories are Caution
ALERTS_NOT_RECOMMENDED = frozenset({
    "Blizzard Warning",
    "High Wind Warning",
    "Ice Storm Warning",
    "Winter Storm Warning",
})

# ---------------------------------------------------------------- Swimming

# Rain in the last 48 hours, inches. Runoff raises bacteria levels; health
# agencies commonly advise waiting a day or two after heavy rain (starting values)
SWIM_RAIN_CAUTION_IN = 0.5
SWIM_RAIN_SERIOUS_IN = 1.0

# River flow as a multiple of the gauge's seasonal median (starting values)
FLOW_CAUTION_RATIO = 1.5
FLOW_SERIOUS_RATIO = 2.0
FLOW_NOT_REC_RATIO = 3.0

# Water temperature, F. Cold shock risk rises below about 60 F (guidance);
# the Serious level is a starting value.
COLD_WATER_CAUTION_F = 60
COLD_WATER_SERIOUS_F = 50

# Freshness of water data (starting values)
WATER_OBS_MAX_AGE_H = 6      # gauge flow and temperature readings
WATER_TEST_MAX_AGE_D = 7     # official bacteria sample
