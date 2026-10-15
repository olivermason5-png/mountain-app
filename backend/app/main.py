"""Web API and site. Run from the backend folder with: uvicorn app.main:app --reload"""
import json
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles

from risk_engine import RULES_VERSION

from . import gauges, netc, referrals, service, visits, weather
from .schemas import ReferralRequest, SwimAssessRequest, TripAssessRequest, VisitRequest

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
HIKES_DIR = FRONTEND_DIR / "data" / "hikes"

app = FastAPI(
    title="Mountain Conditions API",
    version="0.1.0",
    description="Hiking, trail running and swim conditions ratings for people and AI agents.",
)


@app.middleware("http")
async def revalidate_pages(request, call_next):
    """Browsers check for a newer page on every visit, so updates show up after a plain refresh."""
    response = await call_next(request)
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "rules_version": RULES_VERSION}


@app.post("/v1/trips/assess")
def assess_trip(request: TripAssessRequest) -> dict:
    """Rate a planned hike or trail run, section by section."""
    return service.assess_trip(request.model_dump())


@app.post("/v1/swims/assess")
def assess_swim(request: SwimAssessRequest) -> dict:
    """Rate a planned swim at one lake or river spot."""
    return service.assess_swim(request.model_dump())


@app.get("/v1/hikes/{hike_id}/weather")
def hike_weather(hike_id: str) -> dict:
    """Live forecast, recent rain and sunsets for a built hike, ready to pass to the assess endpoints."""
    path = HIKES_DIR / f"{hike_id}.json"
    if not re.fullmatch(r"[a-z0-9-]+", hike_id) or not path.is_file():
        raise HTTPException(404, f"No hike named {hike_id}.")
    try:
        return weather.hike_weather(json.loads(path.read_text()))
    except (RuntimeError, ValueError, KeyError) as error:
        raise HTTPException(502, f"Live weather is unavailable: {error}") from error


@app.get("/v1/gauges/{gauge_id}")
def gauge_reading(gauge_id: str) -> dict:
    """The latest flow and water temperature at a USGS stream gauge paired with a swim spot."""
    if not re.fullmatch(r"[A-Z]+-[0-9A-Za-z]+", gauge_id):
        raise HTTPException(404, f"No gauge named {gauge_id}.")
    try:
        return gauges.latest(gauge_id)
    except KeyError as error:
        raise HTTPException(404, f"No swim spot uses gauge {gauge_id}.") from error
    except (OSError, ValueError) as error:
        raise HTTPException(502, f"The gauge reading is unavailable: {error}") from error


@app.get("/v1/hikes/{hike_id}/reports")
def hike_reports(hike_id: str) -> dict:
    """Previews of the latest New England Trail Conditions reports for a hike, when turned on."""
    if not netc.enabled():
        raise HTTPException(404, "Trail report previews are turned off.")
    if not re.fullmatch(r"[a-z0-9-]+", hike_id):
        raise HTTPException(404, f"No hike named {hike_id}.")
    try:
        return netc.latest(hike_id)
    except KeyError as error:
        raise HTTPException(404, f"No trail reports are linked for {hike_id}.") from error
    except OSError as error:
        raise HTTPException(502, f"New England Trail Conditions is unavailable: {error}") from error


@app.post("/v1/referrals", status_code=204, include_in_schema=False)
def count_referral(request: ReferralRequest) -> Response:
    """Adds one to this month's count of hikers sent to a recommended place. No personal data is kept."""
    if not referrals.record(request.area, request.place, request.action):
        raise HTTPException(404, "That place isn't on the site's lists.")
    return Response(status_code=204)


@app.post("/v1/visits", status_code=204, include_in_schema=False)
def count_visit(request: VisitRequest) -> Response:
    """Adds one to this week's count of first or returning visits. No personal data is kept."""
    visits.record(request.kind)
    return Response(status_code=204)


# Mounted last so the API routes above take priority over the site's files.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="site")
