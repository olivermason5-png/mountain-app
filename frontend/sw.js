// Keeps the site's own files on the phone, so saved hikes, the trail page and the first-aid guide open
// with no signal. Online, every file comes fresh from the server (so updates show up at once) and the
// copy kept here is refreshed; offline, the kept copy is used. Live weather and ratings (/v1/) are
// never kept: offline, the hike page says so and points to saved hikes. Nor are the pages drawn with
// ratings in them (this weekend, the town guides) or the owner's stats, which would be stale or private.
const NOT_KEPT = /^\/(v1|weekend|towns|stats)(\/|$)/;
const CACHE = "live-free-or-hike-1";
const SHELL = ["./", "index.html", "app.js", "styles.css", "trail.html", "trail.js", "first-aid.html", "manifest.json",
  "img/logo.svg", "img/icon-192.png", "img/topo.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || NOT_KEPT.test(url.pathname)) return;
  event.respondWith(fetch(event.request)
    .then((response) => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy));
      }
      return response;
    })
    .catch(async () => {
      // ?v= and ?hike= don't change the file itself, so any kept copy of the page or file will do
      const kept = await caches.match(event.request, { ignoreSearch: true });
      if (kept) return kept;
      if (event.request.mode === "navigate") return caches.match("./");
      return Response.error();
    }));
});
