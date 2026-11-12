"""Builds frontend/img/topo.svg, the faint topographic map behind the page.

The contour lines trace a made-up landscape of rounded hills and ridges. The terrain repeats exactly
every TILE pixels in both directions, so the tile meets itself seamlessly when the page repeats it.
Every fifth line is an index contour, drawn a little heavier, as on a USGS quad.
Run from the tools folder: python make_topo.py (needs numpy and matplotlib).
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

TILE = 900          # pixels; one full repeat of the terrain
GRID = 360          # terrain samples across the tile
LEVELS = 26         # contour lines from the lowest point to the highest
INDEX_EVERY = 5     # every fifth line is an index contour
SIMPLIFY_PX = 0.9   # points closer than this to the line through their neighbors are dropped
EDGE_PX = 8         # lines run this far past the tile's edges, so they meet the next tile cleanly
INK = "#1f2b24"
SEED = 7

def terrain() -> np.ndarray:
    """Heights on a GRID x GRID lattice covering one tile. Every wave fits a whole number of times
    across the tile, so the heights wrap around at the edges."""
    rng = np.random.default_rng(SEED)
    t = np.linspace(0, 2 * np.pi, GRID, endpoint=False)
    x, y = np.meshgrid(t, t)
    height = np.zeros_like(x)
    for _ in range(26):
        kx, ky = rng.integers(-4, 5, size=2)
        if kx == 0 and ky == 0:
            continue
        amplitude = 1.0 / (kx * kx + ky * ky) ** 0.9
        height += amplitude * np.cos(kx * x + ky * y + rng.uniform(0, 2 * np.pi))
    # sharpen the high ground into ridges and leave the valleys broad, as real hills are
    height = (height - height.min()) / (height.max() - height.min())
    return height ** 1.6

def simplify(points: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas-Peucker: the fewest points that keep the line within tolerance of its shape."""
    if len(points) < 3:
        return points
    start, end = points[0], points[-1]
    span = end - start
    length = np.hypot(*span)
    if length == 0:
        distances = np.hypot(*(points - start).T)
    else:
        distances = np.abs(span[0] * (points[:, 1] - start[1]) - span[1] * (points[:, 0] - start[0])) / length
    i = int(np.argmax(distances))
    if distances[i] <= tolerance:
        return np.array([start, end])
    return np.vstack([simplify(points[: i + 1], tolerance)[:-1], simplify(points[i:], tolerance)])

def path_data(points: np.ndarray) -> str:
    """A compact SVG path: the first point, then each step relative to the one before."""
    rounded = np.round(points, 1)
    steps = np.diff(rounded, axis=0)
    first = f"M{rounded[0][0]:g} {rounded[0][1]:g}"
    return first + "l" + " ".join(f"{dx:g} {dy:g}" for dx, dy in steps)

def main() -> None:
    height = terrain()
    # three tiles' worth around the middle one, so lines leaving its edge carry on unbroken;
    # only what falls inside the middle tile is kept
    wrapped = np.tile(height, (3, 3))
    coords = np.linspace(-TILE, 2 * TILE, 3 * GRID, endpoint=False)
    levels = np.linspace(height.min(), height.max(), LEVELS + 2)[1:-1]
    contours = plt.contour(coords, coords, wrapped, levels=levels)
    normal, index = [], []
    for number, segments in enumerate(contours.allsegs):
        for line in segments:
            # the runs of each line over the tile, a little past its edges, which the picture clips
            inside = ((line > -EDGE_PX) & (line < TILE + EDGE_PX)).all(axis=1)
            breaks = np.flatnonzero(np.diff(inside.astype(int))) + 1
            for run, keep in zip(np.split(line, breaks), np.split(inside, breaks)):
                if keep[0] and len(run) >= 4:
                    (index if number % INDEX_EVERY == INDEX_EVERY - 1 else normal).append(path_data(simplify(run, SIMPLIFY_PX)))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{TILE}" height="{TILE}" viewBox="0 0 {TILE} {TILE}" '
           f'fill="none" stroke="{INK}" stroke-linejoin="round" stroke-linecap="round">'
           f'<path stroke-opacity="0.045" stroke-width="1" d="{"".join(normal)}"/>'
           f'<path stroke-opacity="0.075" stroke-width="1.6" d="{"".join(index)}"/></svg>\n')
    out = Path(__file__).resolve().parent.parent / "frontend" / "img" / "topo.svg"
    out.write_text(svg, encoding="utf-8")
    print(f"{out.name}: {len(normal)} contours, {len(index)} index contours, {len(svg) / 1024:.0f} KB")

if __name__ == "__main__":
    main()
