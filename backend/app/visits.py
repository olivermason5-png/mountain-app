"""Counts visits each week, split into first visits and returning ones.

The browser remembers only the last day it opened the site (no ID, no cookie) and tells the server
"new" or "returning" at most once a day. Only weekly totals are kept, in the same database file as
the place counts (see referrals.py). A reload or a second visit the same day isn't counted again.

Hikes opened are counted the same way, by month: at most once a day per browser for each hike.

Print the last 8 weeks from the backend folder with: python -m app.visits
"""
import json
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import referrals
from .weather import TRAIL_TZ

KINDS = ("new", "returning")


def connect(db_path=None):
    path = Path(db_path or referrals.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS visits (
        week TEXT NOT NULL, kind TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (week, kind))""")
    db.execute("""CREATE TABLE IF NOT EXISTS hike_views (
        month TEXT NOT NULL, hike TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (month, hike))""")
    return db


def week_of(day: date) -> str:
    """The Monday that starts the day's week, as YYYY-MM-DD."""
    return (day - timedelta(days=day.weekday())).isoformat()


def today() -> date:
    return datetime.now(TRAIL_TZ).date()


def record(kind, db_path=None, day=None):
    """Adds one visit to this week's total. Returns False, and counts nothing, for an unknown kind."""
    if kind not in KINDS:
        return False
    with connect(db_path) as db:
        db.execute("""INSERT INTO visits VALUES (?, ?, 1)
            ON CONFLICT (week, kind) DO UPDATE SET count = count + 1""", (week_of(day or today()), kind))
    db.close()
    return True


def record_hike(hike, hikes_dir, db_path=None, day=None):
    """Adds one to this month's count of a hike being opened. False, and nothing counted, for a hike that isn't built."""
    if not re.fullmatch(r"[a-z0-9-]{1,64}", hike) or not (Path(hikes_dir) / f"{hike}.json").is_file():
        return False
    month = (day or today()).strftime("%Y-%m")
    with connect(db_path) as db:
        db.execute("""INSERT INTO hike_views VALUES (?, ?, 1)
            ON CONFLICT (month, hike) DO UPDATE SET count = count + 1""", (month, hike))
    db.close()
    return True


def hike_names(hikes_dir):
    """{hike id: name} for the built hikes, from their index."""
    try:
        return {h["id"]: h["name"] for h in json.loads((Path(hikes_dir) / "index.json").read_text(encoding="utf-8"))["hikes"]}
    except (OSError, ValueError, KeyError):
        return {}


def hike_report(month, hikes_dir, db_path=None):
    """How often each hike was opened in a month, most first: hike id, name and count."""
    names = hike_names(hikes_dir)
    db = connect(db_path)
    rows = [{"hike": hike, "name": names.get(hike, hike), "count": count}
            for hike, count in db.execute("SELECT hike, count FROM hike_views WHERE month = ?", (month,))]
    db.close()
    return sorted(rows, key=lambda r: (-r["count"], r["name"]))


def report(weeks=8, db_path=None, day=None):
    """The last few weeks, newest first: week, new, returning, total and the returning share in percent."""
    start = week_of(day or today())
    wanted = [(date.fromisoformat(start) - timedelta(weeks=n)).isoformat() for n in range(weeks)]
    counts = {w: {"new": 0, "returning": 0} for w in wanted}
    db = connect(db_path)
    for week, kind, count in db.execute(
            f"SELECT week, kind, count FROM visits WHERE week IN ({','.join('?' * len(wanted))})", wanted):
        counts[week][kind] = count
    db.close()
    rows = []
    for week in wanted:
        total = counts[week]["new"] + counts[week]["returning"]
        share = round(100 * counts[week]["returning"] / total) if total else 0
        rows.append({"week": week, **counts[week], "total": total, "returning_pct": share})
    return rows


def main(argv):
    weeks = int(argv[0]) if argv else 8
    print(f"{'Week of':<12}{'New':>6}{'Returning':>11}{'Total':>7}{'Returning %':>13}")
    for r in report(weeks):
        print(f"{r['week']:<12}{r['new']:>6}{r['returning']:>11}{r['total']:>7}{r['returning_pct']:>12}%")


if __name__ == "__main__":
    main(sys.argv[1:])
