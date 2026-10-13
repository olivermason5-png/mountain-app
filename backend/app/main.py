"""Web API and site. Run from the backend folder with: uvicorn app.main:app --reload"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from risk_engine import RULES_VERSION

from . import service
from .schemas import SwimAssessRequest, TripAssessRequest

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"

app = FastAPI(
    title="Mountain Conditions API",
    version="0.1.0",
    description="Hiking, trail running and swim conditions ratings for people and AI agents.",
)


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


# Mounted last so the API routes above take priority over the site's files.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="site")
