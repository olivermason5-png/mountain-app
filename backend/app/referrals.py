"""Counts how many times the site sends hikers to each recommended place, by month.

Only totals are kept: the month, the place, the trailhead area and what was clicked (directions or a
calendar link). Nothing about the person is stored: no time of day, address, browser or cookie.
Only places on the site's own lists (data/food-picks.json) are counted, so the totals can't fill up
with made-up names.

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


if __name__ == "__main__":
    main(sys.argv[1:])
