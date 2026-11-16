"""Tunable thresholds for the risk engine.

Each value is labeled with its basis:
  (guidance)       taken from a published convention or formula
  (starting value) an initial setting, to be tuned against trail reports
                   and incident data; not yet validated
"""

RULES_VERSION = "1.6.0"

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

# Ice and snow the cold months leave behind (starting values, set on the cautious side). Snow and ice from
# earlier storms stay on the upper trails long after the last 48 hours of weather stop showing them, and
# water seeping across the trail freezes. From October through May, open rock at any height is taken to
# have ice in places whenever it's at or below freezing while you're on it, and a section that climbs to
# 3,000 ft whenever it has been at or below freezing up there in the last two days or will be before you're
# off it; from November through April, a section reaching 4,000 ft is taken to have snow underfoot whatever
# the temperature. A trail report from the last 72 hours overrides all three.
LINGERING_ICE_MONTHS = TRACTION_MONTHS
LINGERING_ICE_FT = 3000
WINTER_SNOW_MONTHS = frozenset({11, 12, 1, 2, 3, 4})
WINTER_SNOW_FT = 4000
# North-facing slopes in the low-sun months (starting value): from November through March the sun stays
# low in the south, so a north-facing section in the woods gets little or no direct sun and its ice lasts
# weeks longer than on a sunny slope. Such a section is taken to have ice from 2,000 ft instead of 3,000,
# on the same test of freezing temperatures.
NORTH_FACING_MONTHS = frozenset({11, 12, 1, 2, 3})
NORTH_FACING_ICE_FT = 2000

# Months a route through avalanche terrain is rated Serious at best and sends hikers to the avalanche
# forecast: snow can load the ravines from November, and the Mount Washington Avalanche Center forecasts
# into spring (starting value, on the cautious side)
AVALANCHE_MONTHS = frozenset({11, 12, 1, 2, 3, 4, 5})
AVALANCHE_FORECAST_URL = "https://www.mountwashingtonavalanchecenter.org/"

# Snowshoes once the snow on the ground up high is deeper than about boot top, where hikers on foot
# sink in and leave postholes (starting value)
SNOWSHOE_DEPTH_IN = 8

# Heat stress, as wet bulb globe temperature (WBGT, F): the measure used for exercise in heat,
# combining air temperature, humidity and sun. Limits from the WBGT activity table in the MSD
# Manual (guidance): for people used to the heat, caution above 70, brief activity "only if
# fit" above 80, avoid activity above 88; for people not used to it, avoid hiking above 70 and
# stop exercise above 75. Acclimatizing to heat takes 10 to 14 days (NWS).
HEAT_LIMITS_F = {"caution": 70, "serious": 80, "not_recommended": 88}
HEAT_SENSITIVE_LIMITS_F = {"serious": 70, "not_recommended": 75}
# Full sun raises WBGT over full shade by about 6 C (11 F) at a high summer sun: shade lowers
# it about 0.7 C per 10% of sun blocked (guidance: "Broad Scale Spatial Modelling of Wet Bulb
# Globe Temperature to Investigate Impact of Shade and Airflow", IJERPH 2023).
# Scaled down for partial shade, cloud, and a lower sun (starting values).
SUN_LOAD_MAX_F = 11.0
SUN_LOAD_FULL_ELEVATION_DEG = 60  # sun at least this high counts as full strength
SUN_SHARE = {"shade": 0.0, "partial": 0.5, "open": 1.0}
# Sun protection from UV index 3 (guidance: EPA UV index scale, "moderate").
UV_PROTECT_INDEX = 3

# Drinking water. REI: "about one half-liter of water per hour of moderate activity in
# moderate temperatures", a liter or more in high heat; heat work/rest tables: 3/4 quart
# per hour for moderate work and 1 quart for hard work in the heat, 1 quart the most they
# list (guidance). Sweat comes from the heat the body makes, which follows body weight and
# effort; sex makes no difference once heat production is accounted for (guidance:
# Gagnon & Kenny). Rates are for the reference weight and scale with it.
WATER_REFERENCE_LB = 154          # 70 kg (starting value)
WATER_MILD_OZ_PER_H = 17          # half a liter in mild conditions (guidance)
WATER_HOT_OZ_PER_H = 32           # one quart in the heat (guidance)
# Mild and hot, as WBGT: the heat tables give 3/4 quart for moderate work from WBGT 78 and
# 1 quart from 88 (guidance); 65 is mild (starting value). Without humidity data, air
# temperature is used instead, mild at 70 and hot at 90 (starting values).
WATER_MILD_WBGT_F, WATER_HOT_WBGT_F = 65, 88
WATER_MILD_F, WATER_HOT_F = 70, 90
WATER_RUN_FACTOR = 4 / 3          # hard work against moderate work: 1 quart against 3/4 (guidance)
WATER_MAX_OZ_PER_H = 32           # drinking more than you sweat risks hyponatremia (guidance)
BOTTLE_OZ = 16.9                  # the half-liter bottle sold at gas stations
# One bottle more to carry, not to drink, when heat stress is forecast on the route or heat
# affects the hiker more: in heat, a slower pace or a long rest in the shade can stretch the
# day (starting value).
WATER_RESERVE_BOTTLES = 1

# NWS alerts that make a trip Not recommended; other Warnings are Serious,
# Watches and Advisories are Caution
ALERTS_NOT_RECOMMENDED = frozenset({
    "Blizzard Warning",
    "High Wind Warning",
    "Ice Storm Warning",
    "Winter Storm Warning",
})
# NWS alerts that say nothing about conditions on a trail: frost and freeze alerts are for crops and
# gardens (the forecast's own temperatures are rated instead), and fire weather alerts are about
# burning, not walking.
ALERTS_IGNORED = frozenset({
    "Fire Weather Watch",
    "Freeze Warning",
    "Freeze Watch",
    "Frost Advisory",
    "Hard Freeze Warning",
    "Hard Freeze Watch",
    "Red Flag Warning",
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
