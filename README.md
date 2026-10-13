# Mountain App

Hiking, trail running and swim conditions for people and AI agents.

## Layout

- `backend/risk_engine/` – the rating rules (see `backend/RULES.md`)
- `backend/app/` – FastAPI web API that serves the ratings
- `backend/tests/` – tests; `tests/fixtures/` holds example API requests
- `backend/importer/` – builds hike files from OpenStreetMap trails, elevations and ESA WorldCover land cover; hikes are defined in `hikes.json`
- `frontend/` – the peak page, served by the same server; `frontend/data/` holds sample peak data and built hikes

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

## Build hike data

From the backend folder, with the environment active (needs internet):

```
python -m importer build
```

`python -m importer names <hike-id>` lists the trail, summit and water names mapped near a hike,
which helps when a trail name in `hikes.json` doesn't match the map.

A hike without sections in `hikes.json` gets estimated ones: tree cover from the ESA WorldCover
satellite map decides woods (shade) or open ground (sun, exposed), except where OpenStreetMap has
bare rock mapped under or beside the trail (the satellite map can't see ledges among trees below
treeline); on open rock, the steepness decides slab or scramble. Run the build with `--refresh`
once so the saved map data includes the mapped rock. The page marks them as estimated. To confirm a hike's sections, write them
into `hikes.json`; `python -m importer compare <hike-id>` prints the estimate next to them.

Elevations come from Open-Meteo by default (fast, 90 m terrain data). Add `--elevation usgs` for
more detailed 10 m USGS data; it is much slower because USGS limits how fast it answers.
