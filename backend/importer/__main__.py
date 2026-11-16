"""Build hike files from OpenStreetMap trails, elevations, satellite land cover and tree height.

Run from the backend folder:
  python -m importer build                  build every hike in hikes.json
  python -m importer build welch-dickey     build one hike
  python -m importer build --no-places      build without downloading places to eat; saved ones are kept
  python -m importer names welch-dickey     list the trail, summit, water and waterfall names mapped near a hike,
                                            and the paths near each summit (unnamed ones by OSM way id)
  python -m importer compare welch-dickey   show the estimated sections next to the ones in hikes.json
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

from . import canopy, food, landcover, sources
from .build import build_hike
from .route import MAX_SNAP_M, TRAIL_HIGHWAYS, RouteError, paths_near

HERE = Path(__file__).resolve().parent
HIKES_FILE = HERE / "hikes.json"
CACHE_DIR = HERE / "cache"
OUTPUT_DIR = HERE.parents[1] / "frontend" / "data" / "hikes"
# Places to eat are optional, so a busy map server gets one short try per server instead of
# holding up the build; the next build tries again for any hike still without them.
PLACES_TIMEOUT_S = 60
MAP_BATCH = 10_000   # a whole hike at once, so each map file's block list is read only once
# Tree height is slower to read, so it reports progress and saves every few points, and a
# stopped build picks up where it left off. Each batch reads the files' block lists again.
TREE_BATCH = 25


@dataclass
class Fetchers:
    source: sources.ElevationSource
    elevations: sources.PointCache
    land_cover: sources.PointCache
    tree_cover: sources.PointCache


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


def load_food(hike: dict, refresh: bool, download: bool = True) -> dict | None:
    """Places to eat near the trailhead, saved like the map data; None if not saved and not
    downloaded, or if the servers are busy."""
    path = CACHE_DIR / "places" / f"{hike['id']}.json"
    if path.exists() and (not refresh or not download):
        return json.loads(path.read_text())
    if not download:
        return None
    print("  downloading places to eat near the trailhead")
    try:
        places = sources.fetch_overpass(food.food_query(tuple(hike["waypoints"][0]["near"])),
                                        attempts_per_server=1, timeout_s=PLACES_TIMEOUT_S)
    except RuntimeError as error:
        print(f"  Places to eat skipped: {error}")
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(places))
    return places


def show_names(hike: dict, refresh: bool) -> None:
    elements = load_osm(hike, refresh)["elements"]
    trails = Counter(el["tags"]["name"] for el in elements
                     if el["type"] == "way" and el.get("tags", {}).get("highway") in TRAIL_HIGHWAYS)
    peaks = sorted({el["tags"]["name"] for el in elements
                    if el.get("tags", {}).get("natural") == "peak" and "name" in el["tags"]})
    water = sorted({el["tags"]["name"] for el in elements
                    if el.get("tags", {}).get("natural") == "water"})
    falls = sorted({el["tags"]["name"] for el in elements
                    if el.get("tags", {}).get("waterway") == "waterfall" and "name" in el["tags"]})
    print(f"\n{hike['name']}")
    print("  Trails:  " + ", ".join(f"{name} ({n} piece{'s' if n > 1 else ''})"
                                    for name, n in sorted(trails.items())))
    print("  Summits: " + (", ".join(peaks) or "none"))
    print("  Water:   " + (", ".join(water) or "none"))
    print("  Falls:   " + (", ".join(falls) or "none"))
    # The paths up each summit, unnamed ones too: a short spur to the top is often left unnamed, and
    # a hike can list it by its OSM way id.
    for el in elements:
        tags = el.get("tags", {})
        if el["type"] == "node" and tags.get("natural") == "peak" and "name" in tags:
            near = paths_near(elements, (el["lat"], el["lon"]), MAX_SNAP_M)
            print(f"  Paths near {tags['name']}: "
                  + (", ".join(f"{label} {meters:.0f} m" for label, meters in near) or f"none within {MAX_SNAP_M} m"))


def show_progress(what: str):
    return lambda done, total: print(f"\r  {what} {done} of {total}", end="", flush=True)


def make(hike: dict, refresh: bool, fetch: Fetchers, places: dict | None = None) -> tuple[dict, list[str]] | None:
    """Builds one hike, printing progress; None, with the reason printed, if it couldn't be built."""
    try:
        data, notes = build_hike(hike, load_osm(hike, refresh), fetch.elevations, fetch.source.credit,
                                 fetch.land_cover, fetch.tree_cover, food=places, progress=show_progress)
        print()
        return data, notes
    except (RouteError, RuntimeError, OSError) as error:
        print(f"\n  Not built: {error}")
        return None
    finally:
        fetch.elevations.save()
        fetch.land_cover.save()
        fetch.tree_cover.save()


def build(hike: dict, refresh: bool, fetch: Fetchers, places: bool = True) -> bool:
    print(f"\n{hike['name']}")
    made = make(hike, refresh, fetch, load_food(hike, refresh, download=places))
    if made is None:
        return False
    data, notes = made
    path = OUTPUT_DIR / f"{hike['id']}.json"
    if "food" not in data and path.exists():
        # No places this time (skipped or the servers were busy): keep the ones from the last build.
        earlier = json.loads(path.read_text()).get("food")
        if earlier is not None:
            data["food"] = earlier
            print("  Kept the places to eat from the last build")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1))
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
        print(f"    {start:4.2f} to {start + s['length_mi']:4.2f} mi  {s['surface']:8} {s['sun']:7} "
              f"{s.get('facing') or 'mixed':5}  {s['name']}")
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


ROCK_SURFACES = ("slab", "scramble")   # as the page counts miles on rock


def hike_summary(data: dict) -> dict:
    """What the page needs to compare a hike with the others near it, without loading each one."""
    route = data["route"]
    return {
        "trailhead": [round(x, 4) for x in route["path"][0]],
        "miles": round(route["profile"][-1][0], 1),
        "climb_ft": sum(s["gain_ft"] for s in route["segments"]),
        "rock_mi": round(sum(s["length_mi"] for s in route["segments"] if s["surface"] in ROCK_SURFACES), 1),
        "first_trail": (route.get("trails") or [None])[0],
    }


def write_index(hikes: dict[str, dict]) -> None:
    built = [{"id": h["id"], "name": h["name"], "kind": h["kind"],
              **hike_summary(json.loads((OUTPUT_DIR / f"{h['id']}.json").read_text()))}
             for h in hikes.values() if (OUTPUT_DIR / f"{h['id']}.json").exists()]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "index.json").write_text(json.dumps({"hikes": built}, indent=1))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m importer", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["build", "names", "compare"])
    parser.add_argument("hike_ids", nargs="*", help="hike ids from hikes.json; default is all")
    parser.add_argument("--refresh", action="store_true", help="download map data again")
    parser.add_argument("--no-places", action="store_true",
                        help="don't download places to eat; hikes keep any already saved")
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
        sources.PointCache(CACHE_DIR / "landcover.json", landcover.fetch_land_cover, MAP_BATCH),
        sources.PointCache(CACHE_DIR / "treecover.json", canopy.fetch_tree_cover, TREE_BATCH),
    )
    print(source.timing)
    if args.command == "compare":
        return 0 if all([compare(hike, args.refresh, fetch) for hike in chosen]) else 1

    results = [build(hike, args.refresh, fetch, places=not args.no_places) for hike in chosen]
    write_index(hikes)
    print(f"\nBuilt {sum(results)} of {len(results)} hikes into {OUTPUT_DIR}")
    if not all(results):
        print("Downloads already finished are saved, so running the build again picks up where it stopped.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
