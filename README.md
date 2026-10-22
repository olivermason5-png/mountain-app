# Mountain App

Hiking, trail running and swim conditions for people and AI agents.

## Layout

- `backend/risk_engine/` – the rating rules (see `backend/RULES.md`)
- `backend/app/` – FastAPI web API that serves the ratings
- `backend/tests/` – tests; `tests/fixtures/` holds example API requests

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

Then open http://127.0.0.1:8000/docs to try the endpoints. Paste the contents of
`tests/fixtures/trip_request.json` or `swim_request.json` as the request body.
