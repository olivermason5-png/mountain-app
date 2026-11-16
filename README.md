# Mountain App

Hiking, trail running and swim conditions for people and AI agents.

## Layout

- `backend/risk_engine/`: the rating rules (see `backend/RULES.md`)
- `backend/app/`: FastAPI web API that serves the ratings
- `backend/tests/`: tests; `tests/fixtures/` holds example API requests
- `backend/importer/`: builds hike files from OpenStreetMap trails, elevations, land cover and tree height maps; hikes are defined in `hikes.json`
- `frontend/`: the peak page, served by the same server; `frontend/data/` holds sample peak data and built hikes
- `ship.ps1`: builds hikes and puts them live in one command (see Put it online)
- `tools/`: scripts that build the hand-made data files: the food picks (`make_picks.py`) and the
  topographic map behind the page (`make_topo.py`, which writes `frontend/img/topo.svg`)

## Setup (Windows, from the project folder)

```
cd backend
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -t . -v
```

## Run the API

```
cd backend
.venv\Scripts\activate
uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000 for the peak page, or http://127.0.0.1:8000/docs
for the API docs.

The page fetches the live National Weather Service forecast for each hike (cached for an hour),
so the server needs internet. Open-Meteo (recent rain, sunrise, sunset, UV, and snow on the ground) is optional: its free
service limits how often it's asked, and Render's servers share addresses with other apps, so it sometimes
says "too many requests". Then the server works out sunrise and sunset itself, takes recent rain from the
nearest weather station (or rates the rock as possibly wet, and says so), and leaves UV out. If the National
Weather Service stops answering, the last forecast is shown for up to six hours, with a note. Swim spots for each hike are listed in `frontend/data/swim-spots.json`
(see Swim spots below).

## Protections

Requests are checked before anything runs: an assessment can hold at most 200 sections, 400 forecast
hours and 100 reports or alerts, and bodies over 256 KB are refused (`backend/app/schemas.py`,
`MAX_BODY_BYTES` in `main.py`). The counters (visits, hike views, places and trail reports) count the same
thing once per connection per half hour (six hours for visits), so a script can't inflate what partners
are shown; the stats pages allow ten wrong keys per connection an hour, then refuse for the rest of it.
Connections are told apart by a scrambled address kept in memory only (`backend/app/guard.py`). Every
answer carries the usual browser protections (no type sniffing, framing only by the site itself except
for `/widget`, HTTPS only), and an outage at the weather service is logged, not shown to visitors.
Use a long random `STATS_KEY`.

## The typical outing

The home page, weekend and area guides, peak lists, newsletter and widget rate every hike for the same
outing, set for an everyday hiker rather than a seasoned one: hiking at an easygoing pace (a quarter
longer than AMC book time, which assumes a fit hiker who doesn't stop), in shoes with good tread, with
no microspikes or other traction (`TYPICAL_TRIP` in `backend/app/widget.py`, `TYPICAL_TRIP` in
`frontend/app.js`). So in the cold months a snowy or icy hike rates Serious, "Better another day", and its
reason says what gear would change that. Those hikes are rated a second time with microspikes, and the
ones that rate Caution with them are listed apart as "Only with microspikes", so a hiker who owns them
still has plenty to choose from. A visitor with more gear sets it in the hike page's plan.
Active National Weather Service alerts for each hike's high point count toward the rating on the days
they cover; frost, freeze and fire weather alerts are left out because they aren't about trails.

## Snow and ice

In the same request, Open-Meteo gives the weather models' snow depth at four points on each hike: the
high point, the trailhead and two points on the way up. The lowest of them with an inch or more is the
snow line, and the rating treats every section that reaches it as snowy; the depth at the highest point
checked below treeline decides snowshoes (8 in or more), since wind scours the open summits. The rating then says what to wear on your feet (`traction_needed`:
snowshoes, then crampons for ice on open rock, or microspikes), and the hike page shows it with the snow
line and depth, marked as a model estimate. Snow and ice from earlier storms linger up high after the
models stop counting them, and seeps freeze on bare rock, so from October through May open rock counts
as icy whenever it's freezing on it during the hike, a section reaching 3,000 ft counts as icy whenever it
has been freezing up there in the last two days or will be during the hike (from 2,000 ft on shaded
north-facing slopes from November through March, when the low sun never reaches them), and from November through
April a section reaching 4,000 ft counts as snowy whatever the weather. Hikes through avalanche terrain set `"avalanche_terrain": true`
in `hikes.json` (Mount Washington and Tuckerman Ravine, by the Tuckerman Ravine Trail): from November
through May they rate Serious at best and the page links the Mount Washington Avalanche Center forecast.
See RULES.md.

## Put it online

The site runs on [Render](https://render.com) from the settings in `render.yaml`. Push the project to
GitHub, including the hike files in `frontend/data/hikes`, then in Render choose New > Blueprint and
pick the repository. Each push to GitHub updates the site. `.python-version` sets Python 3.13.

`ship.ps1` builds hikes, adds their swim spots and pushes, in one command (from any folder by its full path, `C:\dev\mountain-app\ship.ps1`):
`.\ship.ps1 twins galehead`. It pushes only when every hike built and the tests pass. Add `-Unzip` to first unzip the
newest `mountain-app*.zip` in Downloads, or run `.\ship.ps1 -Unzip` alone for code changes with no
new hike. Add `-NoPlaces` to skip downloading places to eat near each trailhead, which is the slow part
when the map servers are busy; the hike page still shows its area's hand-picked places from
`tools/make_picks.py`. If Windows says running scripts is disabled, use
`powershell -ExecutionPolicy Bypass -File .\ship.ps1 twins` instead.

The free plan sleeps after 15 minutes without visitors (the next visit takes about a minute) and
forgets saved files on every update, so the hiker counts below start over. Before launch, change
`plan: free` to `plan: starter` and add a disk, then set `REFERRALS_DB` to a file on it.

## Hikers sent to each place

When someone uses Directions or a calendar link for one of the hand-picked places or Beer Trail
breweries, the page tells the server, and it adds one to that place's count for the month. Only
the month, place, trailhead area and link type are kept, as totals: nothing about the person.
Places that aren't on `frontend/data/food-picks.json` aren't counted. To print a month's report:

```
cd backend
python -m app.referrals 2026-11
```

The counts are kept in `backend/data/referrals.sqlite`. On a host that wipes its files on each
deploy, set `REFERRALS_DB` to a path on a disk that's kept, or the counts start over.

## Visits

The page also counts visits each week as new or returning, at most once a day per browser. The
browser keeps only the date of its last visit (no ID, no cookie), and the server keeps only weekly
totals, in the same database as the place counts. Open the site once with `?count=off` on each of
your own browsers so your visits aren't counted (`?count=on` undoes it). To print the last 8 weeks:

```
cd backend
python -m app.visits
```

## The home page and the hike page

The home page (`/`) answers one question: where to hike. It rates every hike for a day of the forecast
(Saturday on a Thursday or Friday, otherwise the next outing; the day buttons switch) and shows one good
hike of each size (something easy, a half day, a big day), a few more, what to skip, and the full list
folded underneath. Each hike opens its own page at `/?hike=<id>`, where the rating and plan come first and
everything else (be prepared, water, Plan B, swim spots, food, beer) sits in widgets: one line each,
opened with a tap, or opened for you when a link points inside one. `/index.html` is the hike page too,
and is what opens offline.

## Peak lists: My 48 and the 52 With a View, sharing and the home screen

`/my48` and `/my52` are checklists of New Hampshire's 48 four-thousand-footers (`frontend/data/nh48.json`)
and the 52 With a View (`frontend/data/nh52wav.json`, as revised in 2025), each peak with the hikes on the
site that climb it and the date the hiker climbed it, which they can change. A 52 With a View peak with no
hikes listed shows as coming soon; add its hike to hikes.json and its id to the peak. It's kept only in the browser, like saved hikes, and shows
which hikes would tick off the most peaks still to go and rate good to go on a chosen day, from
`/v1/outlook` (every hike's rating for each forecast day, in brief). Each hike page has a Peak lists widget
for its own peaks on either list, and a link to the same map area on AllTrails (its explore page, by map
box; nothing is read from AllTrails). A shared plan ends with the hike's link, so the person it's sent to can find the
site. From the second day someone visits, `install.js` offers to put the site on the home screen
(an Install button where the browser allows it, the two taps on an iPhone), until it's installed or
dismissed. On Render (where `RENDER` is set) the server redraws the ratings and town guides every 25
minutes, so the home page never waits for the forecasts.

## This weekend, area guides and the Friday email

`/weekend` rates every built hike for this Saturday and Sunday (a typical day hike starting at 8 AM),
grouped into good to go, go prepared and better another day. The weekend comes into the forecast on
Wednesday for Saturday and Thursday for Sunday; before that the page says so. The area guides ("Areas" in
the menu, at `/towns`) are one card per place to stay, with how many hikes start nearby and how many look
good. Each guide (`/towns/lincoln`, `/towns/franconia`, `/towns/twin-mountain`, `/towns/north-conway`,
`/towns/gorham`) opens with a "Staying near" row to switch places, then the day's best hikes within about
35 minutes as cards (one easy, one half day, one big day, with the drive), every other nearby hike folded
by rating, the area's food picks as cards (family-owned first) and swim spots. The same "Staying near" row
on the home page narrows it to one place (`/?near=lincoln`), keeping the day tabs. The places are in
`TOWNS` in `backend/app/guides.py`. The pages are drawn on the server, redrawn at most every half hour,
and listed in the sitemap so search engines find them.

Local festivals and events hosted by businesses and towns are in `frontend/data/events.json`, each with
its food-picks area, dates, hours, place and a line on why to go (`"partner": true` marks a Local partner).
On a day when no hike rates good to go, the home page lists that day's events under "Not a mountain day?",
near the place picked in "Staying near" or anywhere; each area guide lists the next two weeks' events
under "Coming up". Both link an events calendar for more: the area's own from `calendars`, or Visit NH's.
Add events as businesses send them; past ones simply stop showing.

The Friday email is written from the weekend page: open `/stats/email?key=YOUR-KEY` (linked from the
stats page) on Thursday or Friday and paste the subject and body into your newsletter tool. To show a
signup box on the home page, the weekend page and the area guides, set `NEWSLETTER_URL` in Render to
your newsletter's signup page (it must start with https://); without it, no box is shown.

## Your stats page

Everything above, plus how often each hike is opened (once a day per browser per hike), is on a private
page: `https://livefreeorhike.com/stats?key=YOUR-KEY`. In Render, open the service, then Environment, and
add `STATS_KEY` with a long password of your own as its value; the page uses whatever you set. Without
`STATS_KEY`, or with the wrong key, the page answers Not Found. Use the arrows at the top for earlier
months. Until `REFERRALS_DB` points at a kept disk (see above), the page says so, because the counts
start over on every update.

## Trail reports

Each hike links to its reports on New England Trail Conditions (`frontend/data/trail-reports.json`),
with the site owner's OK. The site only links there: it doesn't read, copy or summarize the reports,
as the owner asked.
The link sits under the plan and is worded from our own forecast (ice, snow, wet rock or a bad rating
make it stand out), with a second link asking hikers to post what they found. Clicks on both are counted
by hike, totals only, and shown at the end of `python -m app.referrals 2026-11`.

## Leaving a plan with someone

Under a rated plan, "Leave my plan with someone" sends the person who'll call for help if you're late
what searchers ask for: the hike, its trails in the order walked, a map link to the trailhead, the start
and back-by times, when to call 911, and, if filled in, who's going, the car and a cell number (kept on
the device only). Phones share it with the plan's postcard; elsewhere it's copied to paste into a text
or email. The trails come from each hike's built file (`route.trails`), so hikes built before it was
added list them after their next build. The plan card also gives a turnaround time on summit hikes, a "how hard it really is"
summary (the climb as flights of stairs, miles on open rock, the steepest mile), a warning when the plan
says low-cut shoes on a rocky or steep hike (most ankle injuries happen on the way down),
and the Help section lists the hikeSafe ten essentials. High New Hampshire peaks link to the Mount
Washington Observatory's Higher Summits Forecast.

Below that, "Not feeling it? Try one nearby" lists the other built hikes within about 35 minutes'
drive, sorted into easier, similar and bigger by book time (30 minutes a mile, 30 minutes per 1,000 ft
of climbing, and 30 more per mile on rock). It reads each hike's trailhead, miles, climbing and rock
from `data/hikes/index.json`, which any build writes for every built hike, so it appears after the
next build. One hike can be kept as a backup: it's added to the plan left with someone and to the hike
saved for the trail, so searchers know where else to look.

## Conditions widget, local partners and terms

`/widget?hikes=welch-dickey,cannon` is a small page that inns, outfitters and guide services put on
their own sites, showing today's rating for up to four hikes, each linking to its page here:

```
<iframe src="https://livefreeorhike.com/widget?hikes=welch-dickey,cannon" title="Hiking conditions"
        width="100%" height="300" style="border:0" loading="lazy"></iframe>
```

It rates the typical outing (see below) starting at 8 AM, or the
next quarter hour until 11, then tomorrow at 8. Allow about 90 px of height per hike plus 70.
The server draws it (`backend/app/widget.py`), so the host page needs no script.

`frontend/data/sponsors.json` names a local partner for a food area: one of that area's hand-picked
places, with an optional offer for hikers and website. The Eat section shows it as a "Local partner"
card under our pick. It's empty until a business signs on.

`frontend/terms.html` covers the safety disclaimer, terms of use and privacy; it's linked in the
footer of every page. Have a lawyer review it before charging partners.

## Search and link previews

Each hike has its own address, `/?hike=<hike-id>`. The server fills in that page's title and summary
(from the built hike file), so Google and text-message or social-media previews show the hike's name
and distance. `/sitemap.xml` lists every built hike for search engines, and `/robots.txt` points to it.
Links use `https://livefreeorhike.com`, or `SITE_URL` when it's set (Render, the service's Environment
page). The domain is registered at Porkbun: an A record for the root to 216.24.57.1 and a CNAME for `www`
to `live-free-or-hike.onrender.com`.

## Swim spots

`frontend/data/swim-spots.json` lists the swim spots for each hike. Spots added by hand are kept as they
are. More are found from OpenStreetMap: places mapped as swimming areas, bathing places or named beaches
near the trailhead. A spot beside a mapped river or stream is rated as a river, and is paired with a
USGS stream gauge on the same named river when there is one. The page shows the gauge's live flow
against its usual flow for the month, and the water temperature where it's measured, and the swim
rating uses them. Found spots are marked "Mapped swim spot, not checked by us". To name the river for a
hand-added spot, so it gets a gauge too, give it `"river": "Mad River"`.

Spots researched by hand for a hike go in `backend/importer/swim-picks.json`. The command below adds
them the first time it runs for that hike, with a drive time, even if the map server is busy. A spot
with `"operator": "usace"` is a U.S. Army Corps of Engineers flood-control lake (Surry Mountain Lake,
Elm Brook Park at Hopkinton-Everett), and its card adds the Corps' water-safety message.

To find spots (needs internet; it can take a few minutes):

```
cd backend
.venv\Scripts\activate
python -m importer.swims
python -m app.gauges GAUGE_ID
```

The first command finds spots for every hike (or name hikes, like `python -m importer.swims
welch-dickey`) and saves them, listing each spot's gauge. The second checks one gauge's live reading:
put in an ID from that list. USGS answers a few requests an hour without a key, which may not be enough
for every hike at once: get a free key at https://api.waterdata.usgs.gov/signup and set it first with
`$env:USGS_API_KEY="your key"`. Set `USGS_API_KEY` in Render too (the service's Environment page), so
live readings keep working as visits grow.

## Rail trails (Plan B)

When a hike rates Serious or Not recommended, the page offers the nearest rail trail instead: an old
railroad bed, flat, low and sheltered. They're listed in `frontend/data/rail-trails.json`, found from
OpenStreetMap (paths named as rail trails or recreational trails, or mapped on an abandoned railway).
To find them (needs internet):

```
cd backend
.venv\Scripts\activate
python -m importer.railtrails
```

Name hikes to do only those (`python -m importer.railtrails cannon washington`). If the map servers are
busy, it skips those hikes and prints the line to run again for them.

## Abenaki names

`frontend/data/old-names.json` holds the Abenaki names for the mountains, each with its meaning and
source, shown on the hike's sign (a region can carry names too, shown on its hikes that have none
of their own). A name marked `clouds` (Kodaak Wadjo, "the hidden mountain", on Mount Washington)
also says whether the summit is forecast to be in cloud for the rest of the day: in cloud when the
sky is at least 70% covered and the cloud base, estimated from the temperature and dew point,
is below the summit, or when the forecast has fog. Spellings vary between sources, so check new
names with Abenaki partners before adding them.

## The plan sentence

The hike page opens with a typical plan filled in (the first day offered, 8 AM or the next start
ahead today, and the typical outing below), so the hike is rated right away. Once a
visitor changes the plan, their usual way of going (activity, start time, pace, shoes and traction,
not the day) is remembered in their browser and filled in on their next visit instead. Weight and
"heat affects me more" are remembered too. Nothing is sent to the server.

## Local lore

`frontend/data/stories.json` holds a short, family-friendly blurb of local lore for each hike
(Abenaki history, legend, or local history, with a play-on-words title), each with its sources. It
is written so a kid can read it: no violence or tragedy. The page shows it in a "Local lore" drawer
beside "On the mountain now" and "Route", under the mountain picture; hikes without lore don't show it.

## Take it on the trail (works with no signal)

"Save for the trail", under a rated plan, keeps that plan on the phone: start, back-by and call-911
times, sunset, each section with its footing, water, and Plan B when there is one. Saved hikes
(up to 6) open from "Saved hikes" at the top of the page, or at `/trail.html`, along with the
emergency steps and the first-aid guide (`frontend/first-aid.html`, shared by both pages).

The site is an installable web app (`frontend/manifest.json`, icons in `frontend/img/`). The
offline worker (`frontend/sw.js`) loads everything fresh when there's signal and keeps a copy
for when there isn't; forecasts (`/v1/`) are never kept, so an old forecast is never shown as a
live one. Saved hikes live only in that phone's browser; nothing is sent to the server. After
changing the list of files in `sw.js`, raise the number in `CACHE` so phones drop the old copy.

## Build hike data

From the backend folder, with the environment active (needs internet):

```
python -m importer build
```

`python -m importer names <hike-id>` lists the trail, summit, water and waterfall names mapped near a hike,
which helps when a trail name in `hikes.json` doesn't match the map. It also lists the paths within 500 m
of each summit; the map often leaves a short spur to the top unnamed, and a hike lists such a path in
`trails` by its id, as `"OSM way 123456789"`.
When two stops aren't connected, the build says where the trails come closest. Pieces of one trail
that stop within 60 m of each other are joined; where the map leaves a longer stretch of a trail out,
a hike can set `join_gap_m` (the Twins use 900 for an unmapped stretch of North Twin Trail).
Where two listed trails stop just short of each other at a junction, `cross_join_m` joins a dead end to
the nearest other listed trail within that distance (Isolation uses 80 where the Davis Path meets the
Isolation Trail).
A hike with `"closed": true` is rated Not recommended with "This route is officially closed." The
Bonds and Owl's Head are marked closed because the Lincoln Woods Trail is closed for restoration from
June through November 2026; when the Forest Service reopens it, remove the flag and rebuild them.

Map trails measure shorter than guidebooks, because map lines cut across small bends and
switchbacks. A hike with `book_mi` (its published round-trip distance, with `book_source`) is
scaled to match it; the rest are scaled by 8%, the typical gap. Sections, times, "Back by" and
water all follow from the scaled miles.

A hike without sections in `hikes.json` gets estimated ones. Trees decide woods (shade) or open
ground (sun, exposed): Meta and WRI's 1 m tree height map where it has data, otherwise the 10 m
ESA WorldCover land cover map, and bare rock mapped in OpenStreetMap under or beside the trail
always counts as open rock. On open rock, the steepness decides slab or scramble. Run the build
with `--refresh` once so the saved map data includes the mapped rock. The page marks them as estimated. To confirm a hike's sections, write them
into `hikes.json`; `python -m importer compare <hike-id>` prints the estimate next to them.

Some steep slabs, slides and scrambles sit in the woods, where the maps draw them as ordinary trail
(Tripyramid's North Slide, the Osceola chimney, the Ammonoosuc Ravine slabs). A hike's `open_rock`
list in `hikes.json` marks them by hand, and wins over the estimate:

```
"open_rock": [
  {"name": "North Slide", "trail": "Mt. Tripyramid Trail", "surface": "slab", "to": "North Tripyramid", "from_ft": 2950}
]
```

`trail` is the map's name for the trail, `surface` is `slab` or `scramble`, and the optional `to` (the
stop or stops the leg leads to), `from_ft` and `to_ft` narrow it to part of the trail. The section is
named after it ("North Slide on Mt. Tripyramid Trail, climbing to North Tripyramid"). The build says
when an entry matches no part of the route. Rebuild the hike after changing it.

Each build also works out which way every section faces (`facing`): the terrain is read 150 m north,
south, east and west of each point on the route, the way the ground falls away is the way it faces, and
a section faces the way at least half its points do (`backend/importer/aspect.py`). The hike page lists
it with each section, and the rating uses it for ice on shaded north-facing slopes.

Each build also saves places to eat from OpenStreetMap for the page's "Eat after" card: those
within about 15 km of the trailhead (breweries, pubs and bars, restaurants, cafés, ice cream,
bakeries, fast food, convenience stores), and local landmarks up to about 40 km away. `--refresh`
downloads them again, along with the trail maps; to download only the places again, delete
`importer/cache/places` and build. The map servers are often busy, so each places download gets
one short try per server; `--no-places` builds without them, and a later build fills them in.

Hand-picked places come first on the page. They live in `frontend/data/food-picks.json`, grouped by
trailhead area: each area lists its picks (name, kind, choice, cuisine, address, rough drive time
and a one-line reason), and `hikes` maps each hike to its area. A new hike near an existing area
only needs one line in `hikes`; a new area needs about four picks. The file is built by `python
tools/make_picks.py`, from the picks in that script and the brewery list in `tools/beer_trail.py`;
edit those and run it again rather than editing the JSON. Each area also has `breweries`: the NH
Brewers Association (nhbrewers.org) member breweries within about 45 minutes, nearest first, which
the page shows in its own "Post-hike pint" section, grouped by drive time. `beer_trail` marks the
ones in the NH Beer Trail program; other members are shown in green and keyed as not in the
guidebook. `on_the_way` marks the ones in towns on the usual drive home from that area (`ON_THE_WAY`
in `tools/make_picks.py`). Picks on the Beer Trail have `beer_trail: true`.

Elevations come from Open-Meteo by default (fast, 90 m terrain data). Add `--elevation usgs` for
more detailed 10 m USGS data; it is much slower because USGS limits how fast it answers. Open-Meteo's
free service counts every point and allows 5,000 an hour and 10,000 a day, so the build sends one
request of up to 100 points every 10 seconds, and stops asking as soon as Open-Meteo says it's had
enough. Every point downloaded is saved, so the next build picks up where the last one stopped. Which
way the slopes face is an extra: a hike whose terrain can't be read is built without it, with a note,
and a later build adds it.
