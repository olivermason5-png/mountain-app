// My lists: New Hampshire's 48 four-thousand-footers and the 52 With a View as checklists kept on this
// device, each peak with the date it was climbed, and the day's ratings for the hikes that climb the
// ones still to go. The peaks come from data/nh48.json and data/nh52wav.json, the ratings from
// /v1/outlook; which peaks you've climbed never leaves the browser.
const PEAK_LISTS = {
  "48": { key: "my-48", data: "/data/nh48.json", path: "/my48", title: "My 48", tab: "The 48", total: 48,
    what: "New Hampshire's 48 four-thousand-footers",
    done: "All 48. Congratulations! The AMC Four Thousand Footer Club recognizes hikers who finish the list.",
    note: "The official list of the AMC Four Thousand Footer Club. Elevations from ", sourceName: "Wikipedia's list" },
  "52": { key: "my-52wav", data: "/data/nh52wav.json", path: "/my52", title: "My 52 With a View", tab: "52 With a View", total: 52,
    what: "New Hampshire's 52 With a View",
    done: "All 52. That's a lot of views. Congratulations!",
    note: "The 52 With a View as revised in 2025. Peaks marked coming soon aren't on the site yet; they're being added. List from ",
    sourceName: "New England Waterfalls" },
};
// The months the site's ratings assume microspikes, as hikers here carry them (TRACTION_MONTHS in the
// risk engine's config).
const WINTER_MONTHS = new Set([10, 11, 12, 1, 2, 3, 4, 5]);
const LEVELS = { FAVORABLE: "Good to go", CAUTION: "Caution", SERIOUS: "Serious", NOT_RECOMMENDED: "Not recommended" };

function readClimbed(key) {
  try { return JSON.parse(localStorage.getItem(key) ?? "{}"); } catch { return {}; }
}

function writeClimbed(key, climbed) {
  try { localStorage.setItem(key, JSON.stringify(climbed)); return true; } catch { return false; }
}

function make(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === false || value == null) continue;
    node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

function localDate(date = new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

// Saturday on a Thursday or Friday, otherwise the next outing, as on the home page.
function defaultDay(days) {
  const weekday = new Date().getDay();
  if (weekday === 4 || weekday === 5) {
    const saturday = days.find((d) => new Date(`${d.date}T12:00:00`).getDay() === 6);
    if (saturday) return saturday;
  }
  return days[0];
}

function when(day) {
  return day.label === "Today" ? "today" : day.label === "Tomorrow" ? "tomorrow" : `on ${day.label}`;
}

async function startLists() {
  const target = document.getElementById("my-lists");
  const heading = document.querySelector("h1");
  const [lists48, lists52, outlook, index] = await Promise.all([
    fetch(PEAK_LISTS["48"].data).then((r) => r.json()),
    fetch(PEAK_LISTS["52"].data).then((r) => r.json()),
    fetch("/v1/outlook").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    fetch("/data/hikes/index.json").then((r) => (r.ok ? r.json() : { hikes: [] })).catch(() => ({ hikes: [] })),
  ]).catch(() => [null]);
  if (!lists48 || !lists52) {
    target.replaceChildren(make("p", { class: "guide-note" }, "The lists didn't load. Check your connection and try again."));
    return;
  }
  const peaksOf = { "48": lists48, "52": lists52 };
  const hikeNames = Object.fromEntries(index.hikes.map((h) => [h.id, h.name]));
  // Only hikes that are built and live get a link; the rest of a list shows "Coming soon".
  const hikesOf = (peak) => (index.hikes.length ? peak.hikes.filter((id) => id in hikeNames) : peak.hikes);
  const days = outlook?.days ?? [];
  let which = target.dataset.list === "52" ? "52" : "48";
  let day = days.length ? defaultDay(days) : null;
  let saved = true;

  const rating = (hikeId) => day?.hikes[hikeId] ?? null;

  // The hikes that would tick off the most peaks still to go, good to go on the chosen day.
  function nextUp(list, climbed) {
    const byHike = new Map();
    for (const p of list.peaks.filter((p) => !climbed[p.name])) {
      for (const id of hikesOf(p)) {
        if (rating(id)?.level === "FAVORABLE") byHike.set(id, [...(byHike.get(id) ?? []), p]);
      }
    }
    return [...byHike.entries()].sort((a, b) => b[1].length - a[1].length || b[1][0].ft - a[1][0].ft).slice(0, 4);
  }

  function update(peak, date) {
    const config = PEAK_LISTS[which];
    const climbed = readClimbed(config.key);
    if (date) climbed[peak.name] = date; else delete climbed[peak.name];
    saved = writeClimbed(config.key, climbed);
    render();
  }

  function share(count) {
    const config = PEAK_LISTS[which];
    const text = `I've climbed ${count} of ${config.what}. Tracking them on Live Free or Hike: ${location.origin}${config.path}`;
    if (navigator.share) {
      navigator.share({ title: config.title, text }).catch(() => {});
      return;
    }
    navigator.clipboard?.writeText(text).then(() => {
      const note = document.getElementById("my48-shared");
      if (note) note.hidden = false;
    }, () => {});
  }

  function render() {
    const config = PEAK_LISTS[which];
    const list = peaksOf[which];
    const climbed = readClimbed(config.key);
    const count = list.peaks.filter((p) => climbed[p.name]).length;
    heading.textContent = config.title;
    document.title = `${config.title} | Live Free or Hike`;

    const switcher = make("nav", { class: "list-tabs", "aria-label": "Peak list" },
      Object.entries(PEAK_LISTS).map(([id, c]) => {
        const done = peaksOf[id].peaks.filter((p) => readClimbed(c.key)[p.name]).length;
        const tab = make("a", { href: c.path, "aria-current": id === which ? "page" : false }, c.tab,
          make("span", { class: "list-tab-count" }, `${done}/${c.total}`));
        tab.addEventListener("click", (event) => {
          event.preventDefault();
          which = id;
          history.replaceState(null, "", c.path);
          render();
        });
        return tab;
      }));

    const progress = make("div", { class: "my48-progress" },
      make("p", { class: "my48-count" }, make("strong", {}, String(count)), ` of ${config.total} climbed`),
      make("div", { class: "my48-meter", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(config.total),
        "aria-valuenow": String(count), "aria-label": "Peaks climbed" }, make("span", { style: `width:${(count / config.total) * 100}%` })),
      count === config.total ? make("p", { class: "my48-done" }, config.done) : null,
      count ? make("p", {}, make("button", { type: "button", class: "my48-share" }, "Share my progress"),
        make("span", { id: "my48-shared", class: "my48-shared", hidden: true }, " Copied: paste it anywhere.")) : null,
      saved ? null : make("p", { class: "guide-note" }, "This browser isn't letting the site save your list, so it will be gone when you leave."));
    progress.querySelector(".my48-share")?.addEventListener("click", () => share(count));

    const tabs = days.length ? make("nav", { class: "home-days", "aria-label": "Day" },
      days.map((d) => {
        const tab = make("a", { href: "#", "aria-current": d === day ? "page" : false }, d.label);
        tab.addEventListener("click", (event) => { event.preventDefault(); day = d; render(); });
        return tab;
      })) : null;

    const picks = day ? nextUp(list, climbed) : [];
    const next = make("section", { class: "my48-next" },
      make("h2", {}, day ? `Next up, good to go ${when(day)}` : "Next up"),
      !day ? make("p", { class: "guide-note" }, "Today's ratings aren't available right now; your list still works.")
        : count === config.total ? make("p", {}, "You've done them all. Any of them looks good for a second round.")
        : picks.length ? make("ul", { class: "guide-list" }, picks.map(([id, peaks]) => {
          const r = rating(id);
          return make("li", {},
            make("a", { href: `/?hike=${encodeURIComponent(id)}` }, hikeNames[id] ?? id),
            make("span", { class: "guide-meta" },
              `${peaks.length === 1 ? "1 new peak" : `${peaks.length} new peaks`}: ${peaks.map((p) => p.name).join(", ")}`
              + (r.back_by ? `. Back by ${r.back_by}.` : ".")));
        }))
        : make("p", {}, `None of the peaks you have left on the site rate good to go ${when(day)}. Try another day.`));

    const today = localDate();
    const rows = list.peaks.map((p, i) => {
      const done = climbed[p.name];
      const live = hikesOf(p);
      const r = live.map(rating).find(Boolean);
      const box = make("input", { type: "checkbox", id: `peak-${i}`, checked: Boolean(done), "aria-label": `Climbed ${p.name}` });
      box.addEventListener("change", () => update(p, box.checked ? today : null));
      let side;
      if (done) {
        // The day it was climbed, today unless changed: most lists are years in the making.
        const date = make("input", { type: "date", class: "my48-date", value: done, max: today, "aria-label": `Date you climbed ${p.name}` });
        date.addEventListener("change", () => { if (date.value) update(p, date.value); });
        side = make("label", { class: "my48-when" }, "Climbed ", date);
      } else {
        side = r ? make("span", { class: `badge badge-small level-${r.level}` }, LEVELS[r.level] ?? r.level) : null;
      }
      return make("li", { class: done ? "climbed" : null },
        box,
        // The peak's name opens its hike; a peak not on the site yet is plain text, marked coming soon.
        make("span", { class: "my48-peak" },
          live.length ? make("a", { href: `/?hike=${encodeURIComponent(live[0])}`, class: "my48-name" }, p.name)
            : make("span", { class: "my48-name" }, p.name),
          make("span", { class: "my48-ft" }, `${p.ft.toLocaleString("en-US")} ft`),
          live.length ? null : make("span", { class: "my48-soon" }, "Coming soon")),
        make("span", { class: "my48-side" }, side));
    });
    const all = make("section", { class: "my48-all" },
      make("h2", {}, `All ${config.total}, highest first`),
      make("p", { class: "guide-sub" }, day ? `Ratings are for ${when(day).replace(/^on /, "")}, for a regular day hike starting at ${day.start}`
        + `${WINTER_MONTHS.has(Number(day.date.slice(5, 7))) ? ", with microspikes" : ""}. `
        + "Tick a peak and set the date you climbed it." : "Tick a peak and set the date you climbed it."),
      make("ol", { class: "my48-list" }, rows),
      make("p", { class: "guide-note" }, config.note, make("a", { href: list.source }, config.sourceName), "."));

    target.replaceChildren(switcher, progress, ...(tabs ? [tabs] : []), next, all);
  }
  render();
}

startLists();
