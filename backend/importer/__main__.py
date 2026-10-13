"""Build hike files from OpenStreetMap trails, elevations and satellite land cover.

Run from the backend folder:
  python -m importer build                 build every hike in hikes.json
  python -m importer build welch-dickey    build one hike
  python -m importer names welch-dickey    list the trail, summit and water names mapped near a hike
  python -m importer compare welch-dickey  show the estimated sections next to the ones in hikes.json
Add --refresh to download fresh map data instead of using the saved copy, and
--elevation usgs for more detailed (but much slower) USGS elevations.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import landcover, sources
from .build import build_hike
from .route import TRAIL_HIGHWAYS, RouteError

HERE = Path(__file__).resolve().parent
HIKES_FILE = HERE / "hikes.json"
CACHE_DIR = HERE / "cache"
OUTPUT_DIR = HERE.parents[1] / "frontend" / "data" / "hikes"
LAND_COVER_BATCH = 10_000   # a whole hike at once, so each map file's block list is read only once


@dataclass
class Fetchers:
    source: sources.ElevationSource
    elevations: sources.PointCache
    land_cover: sources.PointCache


def load_hikes() -> dict[str, dict]:
    return {h["id"]: h for h in json.loads(HIKES_FILE.read_text())["hikes"]}


def load_osm(hike: dict, refresh: bool) -> dict:
    path = CACHE_DIR / "osm" / f"{hike['id']}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    print(f"  downloading map data for {hike['name']}")
    osm = sources.fetch_osm(hike["bbox"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(osm))
    return osm


def show_names(hike: dict, refresh: bool) -> None:
    elements = load_osm(hike, refresh)["elements"]
    trails = Counter(el["tags"]["name"] for el in elements
                     if el["type"] == "way" and el.get("tags", {}).get("highway") in TRAIL_HIGHWAYS)
    peaks = sorted({el["tags"]["name"] for el in elements
                    if el.get("tags", {}).get("natural") == "peak" and "name" in el["tags"]})
    water = sorted({el["tags"]["name"] for el in elements
                    if el.get("tags", {}).get("natural") == "water"})
    print(f"\n{hike['name']}")
    print("  Trails:  " + ", ".join(f"{name} ({n} piece{'s' if n > 1 else ''})"
                                    for name, n in sorted(trails.items())))
    print("  Summits: " + (", ".join(peaks) or "none"))
    print("  Water:   " + (", ".join(water) or "none"))


def show_progress(what: str):
    return lambda done, total: print(f"\r  {what} {done} of {total}", end="", flush=True)


def make(hike: dict, refresh: bool, fetch: Fetchers) -> tuple[dict, list[str]] | None:
    """Builds one hike, printing progress; None, with the reason printed, if it couldn't be built."""
    try:
        data, notes = build_hike(hike, load_osm(hike, refresh), fetch.elevations, fetch.source.credit,
                                 fetch.land_cover, progress=show_progress)
        print()
        return data, notes
    except (RouteError, RuntimeError, OSError) as error:
        print(f"\n  Not built: {error}")
        return None
    finally:
        fetch.elevations.save()
        fetch.land_cover.save()


def build(hike: dict, refresh: bool, fetch: Fetchers) -> bool:
    print(f"\n{hike['name']}")
    made = make(hike, refresh, fetch)
    if made is None:
        return False
    data, notes = made
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / f"{hike['id']}.json").write_text(json.dumps(data, indent=1))
    segments = data["route"]["segments"]
    print(f"  {data['route']['profile'][-1][0]:.1f} mi, "
          f"{sum(s['gain_ft'] for s in segments):,} ft of climbing, "
          f"high point {data['high_point_ft']:,} ft")
    for w in data["route"]["waypoints"]:
        print(f"    {w['mi']:5.2f} mi  {w['label']}")
    for note in notes:
        print(f"  Check: {note}")
    return True


def compare(hike: dict, refresh: bool, fetch: Fetchers) -> bool:
    """Prints the estimated sections, and the ones written in hikes.json if there are any."""
    print(f"\n{hike['name']}")
    made = make({**hike, "sections": None}, refresh, fetch)
    if made is None:
        return False
    segments = made[0]["route"]["segments"]
    total = sum(s["length_mi"] for s in segments)
    print("  Estimated:")
    start = 0.0
    for s in segments:
        print(f"    {start:4.2f} to {start + s['length_mi']:4.2f} mi  {s['surface']:8} {s['sun']:7}  {s['name']}")
        start += s["length_mi"]
    print("  In hikes.json:")
    start = 0.0
    for d in hike.get("sections") or []:
        end = d.get("until_mi", total)
        print(f"    {start:4.2f} to {end:4.2f} mi  {d['surface']:8} {d['sun']:7}  {d['name']}")
        start = end
    if not hike.get("sections"):
        print("    none yet")
    return True


def write_index(hikes: dict[str, dict]) -> None:
    built = [{"id": h["id"], "name": h["name"], "kind": h["kind"]}
             for h in hikes.values() if (OUTPUT_DIR / f"{h['id']}.json").exists()]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "index.json").write_text(json.dumps({"hikes": built}, indent=1))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m importer", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["build", "names", "compare"])
    parser.add_argument("hike_ids", nargs="*", help="hike ids from hikes.json; default is all")
    parser.add_argument("--refresh", action="store_true", help="download map data again")
    parser.add_argument("--elevation", choices=sorted(sources.ELEVATION_SOURCES), default="open-meteo",
                        help="open-meteo (default): fast, 90 m terrain data; usgs: slower, more detailed 10 m data")
    args = parser.parse_args()

    hikes = load_hikes()
    unknown = [h for h in args.hike_ids if h not in hikes]
    if unknown:
        print(f"Unknown hike: {', '.join(unknown)}. Choose from: {', '.join(hikes)}")
        return 1
    chosen = [hikes[h] for h in args.hike_ids] or list(hikes.values())

    if args.command == "names":
        for hike in chosen:
            show_names(hike, args.refresh)
        return 0

    source = sources.ELEVATION_SOURCES[args.elevation]
    fetch = Fetchers(
        source,
        sources.PointCache(CACHE_DIR / source.cache_file, source.fetch, source.batch_size),
        sources.PointCache(CACHE_DIR / "landcover.json", landcover.fetch_land_cover, LAND_COVER_BATCH),
    )
    print(source.timing)
    if args.command == "compare":
        return 0 if all([compare(hike, args.refresh, fetch) for hike in chosen]) else 1

    results = [build(hike, args.refresh, fetch) for hike in chosen]
    write_index(hikes)
    print(f"\nBuilt {sum(results)} of {len(results)} hikes into {OUTPUT_DIR}")
    if not all(results):
        print("Downloads already finished are saved, so running the build again picks up where it stopped.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
