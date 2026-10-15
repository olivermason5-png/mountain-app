"""Previews of the latest New England Trail Conditions reports for each hike.

Off unless NETC_REPORTS=on, so it only runs once the site's owner has agreed. When on, a hike's
report list is read at most once an hour, and each report page only once, since reports don't change.
Each preview keeps the date, peaks, trails, surface conditions, the first lines of the comments and
the reporter's name, and links to the full report on NETC. It also sorts the surface conditions into
the rating engine's ground types (dry, wet, snow, ice) and says whether the report is about this
hike's peaks, so the page can rate the trail from what hikers found there in the last 72 hours.

Check what the reader finds for a hike, from the backend folder: python -m app.netc washington
"""
import json
import os
import re
import sys
import threading
import time
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode

from .weather import USER_AGENT

SITE = "https://www.newenglandtrailconditions.com/"
LINKS_FILE = Path(__file__).resolve().parents[2] / "frontend" / "data" / "trail-reports.json"
LATEST = 5
LIST_CACHE_S = 3600
EXCERPT_CHARS = 280
MAX_CACHED_REPORTS = 500
FIELDS = {"peaks": "Peaks", "trails": "Trails", "hiked": "Date of Hike", "surface": "Surface Conditions",
          "comments": "Comments", "name": "Name"}

# Surface conditions as NETC hikers pick them, sorted into the rating engine's ground types. Checked
# in order, so "Snow - Ice Crust" counts as ice. Words like "Leaves" or "Rock" say nothing either way.
GROUNDS = (
    ("ICE", re.compile(r"\bice\b|\bicy\b|verglas|rime", re.I)),
    ("SNOW", re.compile(r"snow|posthol|monorail|slush", re.I)),
    ("WET", re.compile(r"wet|mud|slipp|flood|high water|water", re.I)),
    ("DRY", re.compile(r"\bdry\b", re.I)),
)
GROUND_ORDER = ("DRY", "WET", "SNOW", "ICE")

_lists: dict[str, tuple[float, list[str]]] = {}
_reports: dict[str, dict] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return os.environ.get("NETC_REPORTS", "").lower() in ("on", "1", "true", "yes")


def list_url(where: dict) -> str:
    if "page" in where:
        return SITE + where["page"]
    return SITE + "inputsearchlist.php?" + urlencode({"searchstate": "nh", "searchstring": where["search"]})


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def report_urls(html: str, state: str = "nh") -> list[str]:
    """Report links in page order, without repeats (each listing row links to its report several times)."""
    seen = []
    for folder, entry in re.findall(r"(?:\b([a-z]{2}(?:-[a-z]{2})?)/)?viewreport\.php\?entryid=(\d+)", html):
        url = f"{SITE}{folder or state}/viewreport.php?entryid={entry}"
        if url not in seen:
            seen.append(url)
    return seen


class _Rows(HTMLParser):
    """Collects each table row's cell texts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._row, self._cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append(re.sub(r"[ \t\r\f\v]+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_report(html: str) -> dict:
    """The labelled fields of one report: the cell after each label (an icon cell may come before it)."""
    parser = _Rows()
    parser.feed(html)
    labels = {label.lower(): key for key, label in FIELDS.items()}
    found = {}
    for cells in parser.rows:
        for i, cell in enumerate(cells):
            key = labels.get(cell.rstrip(":").strip().lower())
            if key and key not in found:
                value = next((c for c in cells[i + 1:] if c), "")
                found[key] = "\n".join(line.strip() for line in value.splitlines()).strip()
    return found


def ground(term: str) -> str | None:
    return next((kind for kind, pattern in GROUNDS if pattern.search(term)), None)


def ground_range(surface: list[str]) -> tuple[str | None, str | None]:
    """The best and worst ground a report describes, or (None, None) when it names none."""
    kinds = sorted({k for k in map(ground, surface) if k}, key=GROUND_ORDER.index)
    return (kinds[0], kinds[-1]) if kinds else (None, None)


def about(peaks: str, where: dict) -> bool:
    """Whether a report's peaks are this hike's: any of its match words, none of its exclude words."""
    text = peaks.lower()
    return (any(w.lower() in text for w in where.get("match", []))
            and not any(w.lower() in text for w in where.get("exclude", [])))


def excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


def hiked_date(text: str) -> str | None:
    """"Wednesday, October 14, 2026" as 2026-10-14, or None if it reads differently."""
    try:
        return datetime.strptime(text.strip(), "%A, %B %d, %Y").date().isoformat()
    except ValueError:
        return None


def preview(url: str, fields: dict) -> dict:
    surface = [s.strip() for s in fields.get("surface", "").split(",") if s.strip()]
    best, worst = ground_range(surface)
    return {
        "url": url,
        "peaks": fields.get("peaks", ""),
        "trails": fields.get("trails", ""),
        "hiked": fields.get("hiked", ""),
        "hiked_on": hiked_date(fields.get("hiked", "")),
        "surface": surface,
        "ground_best": best,
        "ground_worst": worst,
        "excerpt": excerpt(fields.get("comments", "")),
        "name": fields.get("name", ""),
    }


def links() -> dict:
    return json.loads(LINKS_FILE.read_text(encoding="utf-8"))["hikes"]


def latest(hike_id: str, now=time.time) -> dict:
    """The newest report previews for a hike, read from NETC at most once an hour."""
    where = links().get(hike_id)
    if where is None:
        raise KeyError(hike_id)
    source = list_url(where)
    with _lock:
        cached = _lists.get(hike_id)
        if cached and now() - cached[0] < LIST_CACHE_S:
            urls = cached[1]
        else:
            urls = report_urls(fetch(source))[:LATEST]
            _lists[hike_id] = (now(), urls)
        reports = []
        for url in urls:
            if url not in _reports:
                if len(_reports) >= MAX_CACHED_REPORTS:
                    _reports.pop(next(iter(_reports)))
                _reports[url] = preview(url, parse_report(fetch(url)))
            reports.append({**_reports[url], "about_hike": about(_reports[url]["peaks"], where)})
    return {"source": "New England Trail Conditions", "link": source, "reports": reports}


def main(argv):
    if len(argv) != 1:
        sys.exit("Usage: python -m app.netc HIKE_ID   (for example: python -m app.netc washington)")
    result = latest(argv[0])
    print(f"From {result['link']}\n")
    if not result["reports"]:
        print("No reports found on that page.")
    for r in result["reports"]:
        print(f"{r['hiked'] or '(no date)'} · {r['peaks']} · by {r['name'] or '(no name)'}")
        print(f"  Trails: {r['trails']}")
        print(f"  Surface: {', '.join(r['surface']) or '(none)'}")
        print(f"  {r['excerpt'] or '(no comments)'}")
        print(f"  {r['url']}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
