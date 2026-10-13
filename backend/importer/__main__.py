"""Build hike files from OpenStreetMap trails and USGS elevations.

Run from the backend folder:
  python -m importer build                 build every hike in hikes.json
  python -m importer build welch-dickey    build one hike
  python -m importer names welch-dickey    list the trail, summit and water names mapped near a hike
Add --refresh to download fresh map data instead of using the saved copy, and
--elevation usgs for more detailed (but much slower) USGS elevations.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from . import sources
from .build import build_hike
from .route import TRAIL_HIGHWAYS, RouteError

HERE = Path(__file__).resolve().parent
HIKES_FILE = HERE / "hikes.json"
CACHE_DIR = HERE / "cache"
OUTPUT_DIR = HERE.parents[1] / "frontend" / "data" / "hikes"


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


def show_progress(done: int, total: int) -> None:
    print(f"\r  elevations {done} of {total}", end="", flush=True)


def build(hike: dict, refresh: bool, elevations: sources.ElevationCache,
          source: sources.ElevationSource) -> bool:
    print(f"\n{hike['name']}")
    try:
        osm = load_osm(hike, refresh)
        data, notes = build_hike(hike, osm, elevations, source.credit, progress=show_progress)
        print()
    except (RouteError, RuntimeError, OSError) as error:
        print(f"\n  Not built: {error}")
        return False
    finally:
        elevations.save()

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


def write_index(hikes: dict[str, dict]) -> None:
    built = [{"id": h["id"], "name": h["name"], "kind": h["kind"]}
             for h in hikes.values() if (OUTPUT_DIR / f"{h['id']}.json").exists()]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "index.json").write_text(json.dumps({"hikes": built}, indent=1))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m importer", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["build", "names"])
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
    elevations = sources.ElevationCache(CACHE_DIR / source.cache_file, source.fetch, source.batch_size)
    print(source.timing)
    results = [build(hike, args.refresh, elevations, source) for hike in chosen]
    write_index(hikes)
    print(f"\nBuilt {sum(results)} of {len(results)} hikes into {OUTPUT_DIR}")
    if not all(results):
        print("Elevations already fetched are saved, so running the build again picks up where it stopped.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
