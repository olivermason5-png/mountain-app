# Risk Engine Rules (v1.6.0)

Scope: hiking, trail running, and swimming in the White Mountains. The engine rates a planned trip section by section, for the hours the user is expected to be on each section, then rates the trip as a whole. The website and the public API both call this one engine, so people and AI agents always get the same answer.

All thresholds live in `risk_engine/config.py`. Each is labeled either **guidance** (from a published convention or formula) or **starting value** (an initial setting that has not been validated and should be tuned against trail reports and incident data).

## Rating scale

| Rating | Meaning |
|---|---|
| Favorable | No hazard found in the data available |
| Caution | Manageable with care or the right gear |
| Serious | Real chance of injury; experienced hikers with the right gear only |
| Not recommended | Conditions or gear make the trip, or a section of it, a poor choice |
| Unknown | Not enough current data to rate; never displayed as Favorable |

The engine never outputs the word "safe."

## Inputs

| Input | Contents |
|---|---|
| Route | Ordered segments, each with length, elevation gain, low and high elevation, surface (trail, slab, scramble), whether it is above treeline, how much sun reaches it (shade, partial, open; by default open above treeline and shade below), and which way its hillside faces (north, east, south, west, or none when flat or mixed). Route-level flags for official closure and radar coverage gaps. |
| Forecast | Hourly temperature (at a reference elevation), wind and gusts at the route's high point, precipitation probability, freezing level, thunder probability, visibility, freezing rain flag; and, when available, dew point, cloud cover, the sun's height and the UV index. Issue time, source models, and how much the models disagree. |
| Recent history | Precipitation in the last 48 hours, lowest temperature since it fell, lowest temperature in the 48 hours, and, when known, the snow line (the lowest elevation with snow on the ground) and the snow depth at the route's highest point below treeline (wind scours open summits, so the depth there says little). The website estimates both from the weather models' snow depth at the trailhead, the high point and two points between. |
| Trail reports | Time, elevation, and observed surface: dry, wet, snow, or ice. |
| Trip | Start time, sunset, activity, shoe tread (good, worn, unknown), traction (none, microspikes, crampons, unknown), pace factor, body weight (optional, for water), and whether heat affects the hiker more. |
| Alerts | Active National Weather Service alerts for the area. |

## Timing

Each segment's duration is AMC book time (30 minutes per mile plus 30 minutes per 1,000 ft of gain) multiplied by the user's pace factor. A segment is rated against every forecast hour that overlaps the time the user would be on it.

## Surface state

Worked out per segment, taking the worst result:

1. **Existing surface.** Trail reports from the last 72 hours within 500 ft of the segment's elevation range take priority. Without one, the engine infers: snow if the segment reaches the observed snow line; if 0.10 in or more of precipitation fell in the last 48 hours, ice if the segment has been at or below 32°F since, otherwise wet.
2. **Lingering snow and ice** (no trail report). Snow and ice from earlier storms stay on the upper trails after the last 48 hours of weather and the models' snow depth stop showing them, and seeps freeze overnight. From October through May, a slab or scramble at any height is icy if it is at or below 32°F while the user is on it, since water seeping over bare rock freezes; and a segment reaching 3,000 ft is icy if it has been at or below 32°F up there in the last 48 hours, or will be from now until the user leaves it. From November through March the sun stays low in the south, so a north-facing segment that isn't open to the sky gets the same test from 2,000 ft. From November through April, a segment reaching 4,000 ft has at least snow, whatever the temperature. The footing reason says when the season, not the forecast, is the cause.
3. **Precipitation before arrival and during the trip.** Any forecast hour with at least a 30% chance, from up to 48 hours before the user reaches the segment through the time they leave it: freezing rain means ice; if the segment reaches within 1,000 ft of the freezing level, snow; otherwise wet. Rain forecast overnight therefore counts toward a dry morning.
4. **Refreeze.** A wet segment becomes ice if its temperature reaches 32°F after the last wet hour and before the user leaves it.

Temperatures are adjusted to each segment's highest point at 3.5°F per 1,000 ft.

## Segment hazards

**Footing** (surface state, surface type, and gear):

| Surface state | Trail | Slab or scramble |
|---|---|---|
| Dry | Favorable | Favorable |
| Wet | Favorable | Caution with good tread; Serious with worn or unknown tread |
| Snow | Caution with traction; Serious without | Caution with traction; Not recommended without |
| Ice | Caution with microspikes or crampons; Serious without | Caution with crampons; Serious with microspikes; Not recommended without |

Unknown tread is treated as worn, and unknown traction as none. For trail runners, any footing rating of Caution becomes Serious, because a slip at running speed has greater consequences. Every footing hazard states the gear change that would lower it, when one exists.

**Weather:**

| Hazard | Applies to | Caution | Serious | Not recommended |
|---|---|---|---|---|
| Wind | Above treeline | Sustained 30 mph+ | Gusts 50 mph+ | Sustained 50 mph+ or gusts 65 mph+ |
| Cold (wind chill; air temperature below treeline) | All | 0°F or below | −18°F or below | −35°F or below |
| Thunderstorms | Above treeline | | 30%+ chance | 60%+ chance |
| Thunderstorms | Below treeline | 30%+ chance | | |
| Visibility | Above treeline | Under 1 mi | Under 0.25 mi | |

Wind chill uses the National Weather Service formula (2001), which applies at 50°F or below with wind above 3 mph.

**Heat** is rated as wet bulb globe temperature (WBGT), at each section's low end, whenever the forecast has a dew point:

| | Caution | Serious | Not recommended |
|---|---|---|---|
| Typical hiker | Above 70°F | Above 80°F | Above 88°F |
| Heat affects me more | | Above 70°F | Above 75°F |

WBGT in shade is 0.7 × wet-bulb temperature + 0.3 × air temperature, with the wet bulb from Stull's formula (2011) and humidity from the dew point. Sun adds up to 11°F in full sun, half that in partial sun, scaled down for cloud and for a sun lower than 60° above the horizon.

## Route hazards

| Hazard | Rating |
|---|---|
| Official closure | Not recommended |
| Route through avalanche terrain (such as Tuckerman Ravine), November through May | Serious, with a link to the Mount Washington Avalanche Center forecast |
| NWS Blizzard, High Wind, Ice Storm, or Winter Storm Warning | Not recommended |
| Any other NWS Warning | Serious |
| NWS Watch or Advisory | Caution |
| NWS Frost Advisory, Freeze Watch or Warning, Hard Freeze Watch or Warning, Fire Weather Watch, Red Flag Warning | Not rated: they are about crops and burning, not trails |
| Estimated finish after sunset | Serious |
| Estimated finish within 60 minutes of sunset | Caution |

The engine also reports the latest start time that leaves 60 minutes of daylight at the finish.

## Confidence

Each segment starts at High and drops one level for each of these: forecast older than 6 hours; models disagree by more than 5°F or 30 percentage points of precipitation chance; precipitation expected on a route with a radar coverage gap. A segment with no trail report in the last 72 hours can be at most Medium.

## Combining ratings

- A segment's rating is its worst hazard.
- A segment that would be Favorable at Low confidence is rated Caution instead.
- A segment is Unknown when the forecast is more than 12 hours old or no forecast hour covers its time window.
- The trip's rating is the worst of its segments and route hazards. If any segment is Unknown, the trip is Unknown, unless something else already makes it Not recommended.
- The trip's confidence is its lowest segment confidence.

## Traction

The output names what to wear on your feet for the snow and ice it expects on the route, most needed first. With no snow or ice expected on any segment, nothing. Otherwise, snowshoes when the snow on the ground at the highest point below treeline is 8 in or deeper; then crampons when ice is expected on slabs or ledges, or else microspikes.

## Gear list

Always a headlamp with spare batteries. Then, when the condition applies: a rain shell (precipitation expected); an insulating layer, hat, and gloves (any section above treeline, or wind chill of 40°F or below); footwear with good tread (wet, snow, or ice on slabs or ledges); microspikes (October through May, or snow or ice anywhere); crampons (ice on slabs or ledges); snowshoes (when the traction above calls for them); sunscreen, sunglasses, and a hat (UV index 3 or more while on a section open to the sun).

## Drinking water

Each hour on each section, a hiker of 154 lb drinks 17 oz in mild conditions, rising steadily to 32 oz in the heat: from WBGT 65°F to 88°F when the forecast has a dew point, otherwise from air temperature 70°F to 90°F. The amount scales with body weight, is a third more for trail runners, and never goes past 32 oz an hour. The output gives the total in ounces, the number of 16.9 oz bottles (rounded up), and the amount for each section. When heat stress is forecast on the route, or heat affects the hiker more, it adds one reserve bottle: water to carry, not to drink, since heat can slow the day down.

## Output

Every response includes the rules version, rating, confidence, forecast age, estimated finish, latest start, the top three reasons with what would change them, per-segment detail, the traction needed, the gear list, and a notice that the rating is informational. API terms should require agents to pass on the rating, confidence, and notice together.

## Swimming

The swim module rates one spot for one planned swim, using the same rating scale, Unknown rules, and output shape as trips. Arrival time for a post-hike swim is the trip's estimated finish plus drive time.

**Profiles:** *Dip* (cooling off near shore) and *Open water* (laps or distance away from shore).

**Inputs:** the spot (river or lake, whether swimming is permitted, the linked USGS gauge's seasonal median flow, whether depth has been verified); current water conditions (gauge flow and water temperature with reading time, active state advisories, date of the last official bacteria sample); the forecast; rain in the last 48 hours; and the plan (arrival, sunset, profile, alone or not, after an activity or not, duration, default 45 minutes).

| Hazard | Caution | Serious | Not recommended |
|---|---|---|---|
| Swimming not permitted | | | Always |
| State bacteria or cyanobacteria advisory | | | Always |
| Rain in last 48 hours | 0.5 in+ | 1.0 in+ | |
| River flow vs. seasonal median (rivers only) | 1.5× | 2× | 3× |
| Water temperature | Below 60°F | Below 50°F | |
| Thunderstorms during the swim | | 30%+ chance | 60%+ chance |
| Daylight | | Swim ends after sunset | Arrival after sunset |
| Swimming alone | Dip | Open water | |
| Depth not verified | Always | | |

Gauge readings older than 6 hours are ignored, so flow and water-temperature rules only use current data.

**Confidence** starts at High and drops one level for each of these: forecast older than 6 hours; a river with no current gauge reading or no seasonal median; no official water test in the last 7 days. A spot that would be Favorable at Low confidence is rated Caution. The spot is Unknown when the forecast is more than 12 hours old or doesn't cover the swim, unless something already makes it Not recommended.

**Gear:** water shoes with grip (rivers); a dry, warm layer for after (water below 60°F or temperature unknown); a bright swim cap and tow float (open water).

**Ranking:** spots sort by rating (Unknown after Serious), then by travel time.

Water quality at most wild spots is estimated from rain, not measured, so those spots will usually carry Medium or Low confidence. The interface should show "tested" and "estimated" differently.

## Threshold basis

| Value | Basis |
|---|---|
| Book time | AMC White Mountain Guide convention |
| 3.5°F per 1,000 ft | Standard atmosphere (6.5°C per km). Real mountain lapse rates vary, and temperature inversions can reverse them. |
| Snow reaching 1,000 ft below the freezing level | Forecasting rule of thumb |
| Wind chill formula and the −18°F and −35°F levels | National Weather Service: frostbite in about 30 minutes and about 10 minutes of exposed skin |
| Waiting a day or two after heavy rain before swimming | Common public-health guidance; the 0.5 in and 1.0 in levels are starting values |
| Cold shock risk below about 60°F water | Cold-water safety guidance; the 50°F level is a starting value |
| Heat limits by WBGT | WBGT activity table, MSD Manual: caution above 70°F for people used to heat, brief activity only if fit above 80°F, avoid above 88°F; for people not used to heat, avoid hiking above 70°F, stop above 75°F |
| Sun adding up to 11°F (6°C) of WBGT | Shade lowers WBGT about 0.7°C per 10% of sun blocked ("Broad Scale Spatial Modelling of Wet Bulb Globe Temperature...", IJERPH 2023); the scaling for cloud and sun height is a starting value |
| Sun protection from UV index 3 | EPA UV index scale |
| Water: half a liter an hour, up to a quart in the heat; not past what you sweat | REI hydration guidance; heat work/rest tables (3/4 quart from WBGT 78°F, 1 quart from 88°F); sweat follows heat production, not sex (Gagnon and Kenny) |
| Lingering ice on freezing bare rock and above 3,000 ft (October through May), on shaded north-facing slopes above 2,000 ft (November through March), and snow above 4,000 ft (November through April) | Starting values, set on the cautious side from White Mountain practice: traction is carried from late fall to spring, and ice and snow hang on near the summits |
| All other thresholds | Starting values, not yet validated |

## Not covered yet

Stream crossings on hiking routes, avalanche danger itself (the engine flags avalanche terrain and sends hikers to the avalanche forecast, but doesn't rate the snowpack), user fitness or medical conditions, hunting seasons, closures missing from the input feed, and wildlife.

## Running the tests

```
python3 -m unittest discover -s tests -v
```

Requires Python 3.10 or newer; no third-party packages.
