"""What search engines and link previews see: each hike's own title and summary in the page head, a
sitemap of every built hike, and robots.txt pointing to it.

The page itself is unchanged: the head of index.html is filled in for the hike in the address
(?hike=id), so a shared or searched link shows that hike's name and summary even where scripts don't
run, as in text-message and social-media previews. SITE_URL is the site's public address, for links.
"""
from __future__ import annotations

import html
import json
import os
from datetime import date
from pathlib import Path

SITE_URL = os.environ.get("SITE_URL", "https://livefreeorhike.com").rstrip("/")
SITE_NAME = "Live Free or Hike"
HOME_TITLE = f"{SITE_NAME}: New Hampshire hiking conditions"
HOME_DESCRIPTION = ("Should you go today? Hike-by-hike conditions for New Hampshire's mountains: a go or no-go call "
                    "for your start time, a Plan B, swim spots, and family-owned food and local beer near the trailhead.")
TITLE_TAG = "<title>Peak conditions</title>"
SIGNUP_MARK = "<!-- signup -->"


def hike_summary(hike: dict) -> str:
    """One or two sentences about the hike, from its built file."""
    miles = hike["route"]["profile"][-1][0]
    walk = "hike" if hike["kind"] == "summit" else "walk"
    top = f", topping out at {hike['high_point_ft']:,} ft" if hike["kind"] == "summit" else ""
    return (f"Today's conditions for {hike['name']}: a {miles:.1f} mi {walk} in the {hike['region']}{top}. "
            "A go or no-go call for your start time, a Plan B, swim spots and food near the trailhead.")


def head_tags(title: str, description: str, url: str) -> str:
    title, description, url = (html.escape(v, quote=True) for v in (title, description, url))
    image = html.escape(f"{SITE_URL}/img/icon-512.png", quote=True)
    return "\n  ".join([
        f"<title>{title}</title>",
        f'<meta name="description" content="{description}">',
        f'<link rel="canonical" href="{url}">',
        f'<meta property="og:site_name" content="{SITE_NAME}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:title" content="{title}">',
        f'<meta property="og:description" content="{description}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:image" content="{image}">',
        '<meta name="twitter:card" content="summary">',
    ])


def load_hike(hikes_dir: Path, hike_id: str | None) -> dict | None:
    """The built hike with this id, or None for no id, an unknown one, or one that isn't a plain name."""
    if not hike_id or not hike_id.replace("-", "").isalnum():
        return None
    path = hikes_dir / f"{hike_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def page(index_html: str, hike: dict | None, signup: str = "") -> str:
    """index.html with its head filled in for the hike, or for the home page, and the email signup box if there is one."""
    if hike:
        tags = head_tags(f"{hike['name']} conditions today | {SITE_NAME}", hike_summary(hike),
                         f"{SITE_URL}/?hike={hike['id']}")
    else:
        tags = head_tags(HOME_TITLE, HOME_DESCRIPTION, f"{SITE_URL}/")
    return index_html.replace(TITLE_TAG, tags, 1).replace(SIGNUP_MARK, signup, 1)


def sitemap(hikes_dir: Path, paths: tuple[str, ...] = ()) -> str:
    """The home page, the other pages at paths, and every built hike's page with the day its file was last built."""
    index = hikes_dir / "index.json"
    built = json.loads(index.read_text(encoding="utf-8"))["hikes"] if index.exists() else []
    entries = [(f"{SITE_URL}/", None)] + [(f"{SITE_URL}{path}", None) for path in paths] + [
        (f"{SITE_URL}/?hike={h['id']}", date.fromtimestamp((hikes_dir / f"{h['id']}.json").stat().st_mtime))
        for h in built if (hikes_dir / f"{h['id']}.json").exists()]
    urls = "".join(f"<url><loc>{html.escape(loc)}</loc>{f'<lastmod>{day.isoformat()}</lastmod>' if day else ''}</url>"
                   for loc, day in entries)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'


def robots() -> str:
    return f"User-agent: *\nAllow: /\nDisallow: /v1/\nDisallow: /stats\nSitemap: {SITE_URL}/sitemap.xml\n"
