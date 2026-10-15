# Mountain App

Hiking, trail running and swim conditions for people and AI agents.

## Layout

- `backend/risk_engine/`: the rating rules (see `backend/RULES.md`)
- `backend/app/`: FastAPI web API that serves the ratings
- `backend/tests/`: tests; `tests/fixtures/` holds example API requests
- `backend/importer/`: builds hike files from OpenStreetMap trails, elevations, land cover and tree height maps; hikes are defined in `hikes.json`
- `frontend/`: the peak page, served by the same server; `frontend/data/` holds sample peak data and built hikes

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
so the server needs internet. Swim spots for each hike are listed in `frontend/data/swim-spots.json`.

## Put it online

The site runs on [Render](https://render.com) from the settings in `render.yaml`. Push the project to
GitHub, including the hike files in `frontend/data/hikes`, then in Render choose New > Blueprint and
pick the repository. Each push to GitHub updates the site. `.python-version` sets Python 3.13.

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

## Trail reports

Each hike links to its reports on New England Trail Conditions (`frontend/data/trail-reports.json`),
with the site owner's OK. The page can also show the 5 latest reports as cards, but that is off until
he agrees to it. To turn it on, set the environment variable `NETC_REPORTS=on` (in Render: the
service's Environment page). Report lists are read at most once an hour and each report only once.
When on, reports from the last 72 hours whose Peaks match the hike (`match` and `exclude` in
`trail-reports.json`) also feed the ratings: their surface conditions become the engine's trail
reports, the worst ground near the top and the best near the trailhead, and those cards are marked
"In your rating".

To preview it on your computer first:

```
cd backend
.venv\Scripts\activate
python -m app.netc washington
$env:NETC_REPORTS="on"; uvicorn app.main:app --reload
```

The first command prints what the reader finds for a hike, to check it reads the reports correctly.

## Build hike data

From the backend folder, with the environment active (needs internet):

```
python -m importer build
```

`python -m importer names <hike-id>` lists the trail, summit and water names mapped near a hike,
which helps when a trail name in `hikes.json` doesn't match the map.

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
more detailed 10 m USGS data; it is much slower because USGS limits how fast it answers.
