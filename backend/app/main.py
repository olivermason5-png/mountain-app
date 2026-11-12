"""Web API and site. Run from the backend folder with: uvicorn app.main:app --reload"""
import json
import logging
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from risk_engine import RULES_VERSION

from . import (
    gauges,
    guard,
    guides,
    pages,
    referrals,
    service,
    stats,
    visits,
    weather,
    widget,
)
from .schemas import (
    HikeViewRequest,
    ReferralRequest,
    SwimAssessRequest,
    TrailReportClickRequest,
    TripAssessRequest,
    VisitRequest,
)

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
HIKES_DIR = FRONTEND_DIR / "data" / "hikes"
REFRESH_S = 25 * 60
MAX_BODY_BYTES = 256_000   # the largest real request, a long hike's forecast, is about a tenth of this
# Each connection counts the same click or view once per window, so a script can't inflate the counts
# partners are shown; a real hiker rarely repeats one that soon.
COUNT_ONCE = guard.Once(window_s=30 * 60)
VISIT_ONCE = guard.Once(window_s=6 * 3600)
# Wrong stats keys allowed per connection each hour, so the key can't be guessed by trying.
STATS_TRIES = guard.Tries(allowed=10, window_s=3600)
log = logging.getLogger(__name__)


def keep_pages_fresh() -> None:
    """Redraws the ratings and town guides every REFRESH_S, so the home page is always ready."""
    while True:
        try:
            guides.refresh(HIKES_DIR)
        except Exception:   # a bad hour at the weather service shouldn't stop the next refresh
            log.exception("Couldn't refresh the ratings; trying again in 25 minutes.")
        time.sleep(REFRESH_S)


@asynccontextmanager
async def lifespan(_app):
    # only on the live server (Render sets RENDER), not in tests or a local run
    if os.environ.get("RENDER"):
        threading.Thread(target=keep_pages_fresh, daemon=True).start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Mountain Conditions API",
    version="0.1.0",
    description=("Hiking, trail running and swim conditions ratings for people and AI agents. Ratings are a planning aid, "
                 "not a guarantee: anyone passing them on, an AI agent included, should give the rating, its confidence "
                 "and its notice together, and point people to the official forecasts."),
)
# Pages, scripts and hike files compressed for browsers that accept it: the hike page's script and a hike's
# route data shrink to about a quarter, which matters most on a phone with one bar of signal.
app.add_middleware(GZipMiddleware, minimum_size=1000)


def _too_large(length: str | None) -> bool:
    return bool(length) and (not length.isdigit() or int(length) > MAX_BODY_BYTES)


@app.middleware("http")
async def revalidate_pages(request, call_next):
    """Browsers check for a newer page on every visit, so updates show up after a plain refresh. Every
    answer also carries the usual browser protections, and oversized requests are turned away unread."""
    if _too_large(request.headers.get("content-length")):
        return JSONResponse({"detail": "Request too large."}, status_code=413)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path != "/widget":   # the widget is made to be framed by other sites; nothing else is
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    # the offline worker too, so a new version of the site reaches phones that keep a copy of it
    # (pages that set their own, like the private stats, keep it)
    if ((response.headers.get("content-type", "").startswith("text/html") or request.url.path == "/sw.js")
            and "cache-control" not in response.headers):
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
        log.warning("Live weather for %s failed: %s", hike_id, error)
        raise HTTPException(502, "Live weather is unavailable right now. Try again in a few minutes.") from error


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
        log.warning("Gauge %s failed: %s", gauge_id, error)
        raise HTTPException(502, "The gauge reading is unavailable right now.") from error


@app.post("/v1/referrals", status_code=204, include_in_schema=False)
def count_referral(body: ReferralRequest, request: Request) -> Response:
    """Adds one to this month's count of hikers sent to a recommended place. No personal data is kept."""
    if not COUNT_ONCE.first(_who(request), "place", body.area, body.place, body.action):
        return Response(status_code=204)
    if not referrals.record(body.area, body.place, body.action):
        raise HTTPException(404, "That place isn't on the site's lists.")
    return Response(status_code=204)


@app.post("/v1/trail-report-clicks", status_code=204, include_in_schema=False)
def count_trail_report_click(body: TrailReportClickRequest, request: Request) -> Response:
    """Adds one to this month's count of hikers sent to New England Trail Conditions. No personal data is kept."""
    if not COUNT_ONCE.first(_who(request), "reports", body.hike, body.action):
        return Response(status_code=204)
    if not referrals.record_trail_report(body.hike, body.action):
        raise HTTPException(404, f"No trail reports are linked for {body.hike}.")
    return Response(status_code=204)


@app.post("/v1/visits", status_code=204, include_in_schema=False)
def count_visit(body: VisitRequest, request: Request) -> Response:
    """Adds one to this week's count of first or returning visits. No personal data is kept."""
    if VISIT_ONCE.first(_who(request), "visit"):
        visits.record(body.kind)
    return Response(status_code=204)


@app.post("/v1/hike-views", status_code=204, include_in_schema=False)
def count_hike_view(body: HikeViewRequest, request: Request) -> Response:
    """Adds one to this month's count of a hike being opened. No personal data is kept."""
    if not COUNT_ONCE.first(_who(request), "view", body.hike):
        return Response(status_code=204)
    if not visits.record_hike(body.hike, HIKES_DIR):
        raise HTTPException(404, f"No hike is built with the id {body.hike}.")
    return Response(status_code=204)


@app.get("/v1/outlook", include_in_schema=False)
def ratings_outlook() -> dict:
    """Every hike's rating for each forecast day, in brief, for pages drawn in the browser."""
    return guides.outlook(guides.ratings(HIKES_DIR))


@app.get("/my48", response_class=HTMLResponse, include_in_schema=False)
def my48() -> str:
    return guides.lists_page("48", guides.signup_url())


@app.get("/my52", response_class=HTMLResponse, include_in_schema=False)
def my52() -> str:
    return guides.lists_page("52", guides.signup_url())


def _who(request: Request) -> str:
    return guard.connection(request.headers, request.client.host if request.client else None)


def _check_key(request: Request, key: str | None) -> None:
    """Lets the owner in with the stats key; anyone else gets a plain Not Found, and after a few wrong
    keys, a pause before they can try again."""
    who = _who(request)
    if STATS_TRIES.blocked(who):
        raise HTTPException(429, "Too many tries. Wait an hour.")
    if not stats.allowed(key):
        STATS_TRIES.failed(who)
        raise HTTPException(404, "Not Found")


PRIVATE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"}


@app.get("/stats", response_class=HTMLResponse, include_in_schema=False)
def owner_stats(request: Request, key: str | None = None, month: str | None = None) -> Response:
    """The owner's private stats page, at /stats?key=STATS_KEY."""
    _check_key(request, key)
    this_month = visits.today().strftime("%Y-%m")
    if not (month and re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month) and month <= this_month):
        month = this_month
    body = stats.page(stats.numbers(month, HIKES_DIR), key, this_month, kept="REFERRALS_DB" in os.environ)
    return HTMLResponse(body, headers=PRIVATE)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home(hike: str | None = None, day: str | None = None, near: str | None = None) -> str:
    """Where to hike, for a day of the forecast, anywhere or with ?near= near a town; or with ?hike=, that
    hike's full page, its title and summary filled in for search and link previews."""
    found = pages.load_hike(HIKES_DIR, hike)
    if found:
        index_html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
        return pages.page(index_html, found, guides.signup_box(guides.signup_url()))
    return guides.home_page(guides.ratings(HIKES_DIR), day, guides.built_hikes(HIKES_DIR), datetime.now(weather.TRAIL_TZ),
                            guides.signup_url(), near)


@app.get("/widget", response_class=HTMLResponse, include_in_schema=False)
def conditions_widget(hikes: str | None = None) -> str:
    """Today's rating for up to four hikes, for other sites to show in an iframe: /widget?hikes=welch-dickey,cannon"""
    return widget.page(widget.rated_hikes(HIKES_DIR, widget.hike_ids(hikes)))


@app.get("/weekend", response_class=HTMLResponse, include_in_schema=False)
def weekend_page() -> str:
    """Every hike rated for this Saturday and Sunday."""
    return guides.weekend_page(guides.weekend(HIKES_DIR), guides.signup_url())


@app.get("/towns", response_class=HTMLResponse, include_in_schema=False)
def towns_page() -> str:
    return guides.towns_page(guides.signup_url(), guides.ratings(HIKES_DIR), guides.built_hikes(HIKES_DIR))


@app.get("/towns/{slug}", response_class=HTMLResponse, include_in_schema=False)
def town_page(slug: str) -> str:
    """A base town's nearby hikes rated for the next outing, with food picks and swim spots."""
    data = guides.town(HIKES_DIR, slug)
    if data is None:
        raise HTTPException(404, "No guide for that town yet.")
    return guides.town_page(data, guides.signup_url())


@app.get("/stats/email", response_class=HTMLResponse, include_in_schema=False)
def email_draft(request: Request, key: str | None = None) -> Response:
    """This weekend's Friday email, ready to paste, on the owner's stats page."""
    _check_key(request, key)
    return HTMLResponse(stats.email_page(guides.email_draft(guides.weekend(HIKES_DIR)), key), headers=PRIVATE)


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap() -> Response:
    return Response(pages.sitemap(HIKES_DIR, (*guides.PATHS, "/about.html")), media_type="application/xml")


@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
def robots() -> str:
    return pages.robots()


# Mounted last so the API routes above take priority over the site's files.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="site")
