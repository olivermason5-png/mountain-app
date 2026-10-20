"""Counts how many times the site sends hikers to each recommended place, by month.

Only totals are kept: the month, the place, the trailhead area and what was clicked (directions or a
calendar link). Nothing about the person is stored: no time of day, address, browser or cookie.
Only places on the site's own lists (data/food-picks.json) are counted, so the totals can't fill up
with made-up names.

Hikers sent to New England Trail Conditions are counted the same way, by hike: to read its reports, or
to post one of their own.

Print a month's report from the backend folder with: python -m app.referrals 2026-11
"""
import csv
import json
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
PICKS_FILE = FRONTEND_DIR / "data" / "food-picks.json"
# Set REFERRALS_DB to keep the counts on a disk that survives redeploys.
DB_PATH = Path(os.environ.get("REFERRALS_DB", Path(__file__).resolve().parents[1] / "data" / "referrals.sqlite"))
ACTIONS = ("directions", "calendar")
TRAIL_REPORTS_FILE = FRONTEND_DIR / "data" / "trail-reports.json"
TRAIL_REPORT_ACTIONS = ("read", "post")

_places = {"version": None, "known": {}}


def known_places(picks_file=PICKS_FILE):
    """{(area, place name): "beer" or "food"} for every place the site recommends, reloaded when the file changes."""
    version = (str(picks_file), picks_file.stat().st_mtime_ns)
    if _places["version"] != version:
        areas = json.loads(picks_file.read_text(encoding="utf-8"))["areas"]
        known = {}
        for area, data in areas.items():
            for pick in data["picks"]:
                known[(area, pick["name"])] = "beer" if pick.get("beer_trail") else "food"
            for brewery in data.get("breweries", []):
                known[(area, brewery["name"])] = "beer"
        _places.update(version=version, known=known)
    return _places["known"]


def connect(db_path=None):
    path = Path(db_path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS clicks (
        month TEXT NOT NULL, area TEXT NOT NULL, place TEXT NOT NULL, action TEXT NOT NULL,
        count INTEGER NOT NULL, PRIMARY KEY (month, area, place, action))""")
    db.execute("""CREATE TABLE IF NOT EXISTS trail_report_clicks (
        month TEXT NOT NULL, hike TEXT NOT NULL, action TEXT NOT NULL,
        count INTEGER NOT NULL, PRIMARY KEY (month, hike, action))""")
    return db


def record(area, place, action, db_path=None, picks_file=PICKS_FILE, today=None):
    """Adds one click to this month's total. Returns False, and counts nothing, for an unknown place or action."""
    if action not in ACTIONS or (area, place) not in known_places(picks_file):
        return False
    month = (today or date.today()).strftime("%Y-%m")
    with connect(db_path) as db:
        db.execute("""INSERT INTO clicks VALUES (?, ?, ?, ?, 1)
            ON CONFLICT (month, area, place, action) DO UPDATE SET count = count + 1""", (month, area, place, action))
    db.close()
    return True


def record_trail_report(hike, action, db_path=None, links_file=TRAIL_REPORTS_FILE, today=None):
    """Adds one hiker sent to New England Trail Conditions for a hike. False for an unknown hike or action."""
    hikes = json.loads(Path(links_file).read_text(encoding="utf-8"))["hikes"]
    if action not in TRAIL_REPORT_ACTIONS or hike not in hikes:
        return False
    month = (today or date.today()).strftime("%Y-%m")
    with connect(db_path) as db:
        db.execute("""INSERT INTO trail_report_clicks VALUES (?, ?, ?, 1)
            ON CONFLICT (month, hike, action) DO UPDATE SET count = count + 1""", (month, hike, action))
    db.close()
    return True


def trail_report_totals(month, db_path=None):
    """Hikers sent to New England Trail Conditions in a month, by hike, most first: hike, read, post, total."""
    totals = {}
    db = connect(db_path)
    for hike, action, count in db.execute(
            "SELECT hike, action, count FROM trail_report_clicks WHERE month = ?", (month,)):
        totals.setdefault(hike, {"read": 0, "post": 0})[action] += count
    db.close()
    rows = [{"hike": hike, **c, "total": c["read"] + c["post"]} for hike, c in totals.items()]
    return sorted(rows, key=lambda r: (-r["total"], r["hike"]))


def report(month, db_path=None, picks_file=PICKS_FILE):
    """One row per place for the month, most clicks first: place, kind, area, directions, calendar, total."""
    kinds = known_places(picks_file)
    totals = {}
    db = connect(db_path)
    for area, place, action, count in db.execute(
            "SELECT area, place, action, count FROM clicks WHERE month = ?", (month,)):
        row = totals.setdefault((place, area), {"directions": 0, "calendar": 0})
        row[action] += count
    db.close()
    rows = [{"place": place, "kind": kinds.get((area, place), "removed"), "area": area, **counts,
             "total": counts["directions"] + counts["calendar"]} for (place, area), counts in totals.items()]
    return sorted(rows, key=lambda r: (-r["total"], r["place"], r["area"]))


def main(argv):
    if len(argv) != 1 or len(argv[0]) != 7 or argv[0][4] != "-":
        sys.exit("Usage: python -m app.referrals YYYY-MM")
    rows = report(argv[0])
    out = csv.DictWriter(sys.stdout, ["place", "kind", "area", "directions", "calendar", "total"])
    out.writeheader()
    out.writerows(rows)
    beer = [r for r in rows if r["kind"] == "beer"]
    print(f"\n{sum(r['total'] for r in beer)} clicks to {len(beer)} breweries; "
          f"{sum(r['total'] for r in rows)} to {len(rows)} places in all.", file=sys.stderr)
    netc = trail_report_totals(argv[0])
    print(f"\nHikers sent to New England Trail Conditions: {sum(r['read'] for r in netc)} to read reports, "
          f"{sum(r['post'] for r in netc)} to post one.", file=sys.stderr)
    for r in netc:
        print(f"  {r['hike']}: {r['read']} read, {r['post']} post", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
