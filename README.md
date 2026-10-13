# Mountain App

Hiking, trail running and swim conditions for people and AI agents.

## Layout

- `backend/risk_engine/` – the rating rules (see `backend/RULES.md`)
- `backend/app/` – FastAPI web API that serves the ratings
- `backend/tests/` – tests; `tests/fixtures/` holds example API requests
- `backend/importer/` – builds hike files from OpenStreetMap trails and USGS elevations; hikes are defined in `hikes.json`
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

Elevations come from Open-Meteo by default (fast, 90 m terrain data). Add `--elevation usgs` for
more detailed 10 m USGS data; it is much slower because USGS limits how fast it answers.
