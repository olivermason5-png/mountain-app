// My 48: New Hampshire's 48 four-thousand-footers as a checklist kept on this device, with the day's
// ratings for the hikes that climb the ones still to go. The peaks come from data/nh48.json and the
// ratings from /v1/outlook; which peaks you've climbed never leaves the browser.
const MY48_KEY = "my-48";   // {peak name: "YYYY-MM-DD" climbed}; the hike page reads and writes it too
const LEVELS = { FAVORABLE: "Good to go", CAUTION: "Caution", SERIOUS: "Serious", NOT_RECOMMENDED: "Not recommended" };

function readClimbed() {
  try { return JSON.parse(localStorage.getItem(MY48_KEY) ?? "{}"); } catch { return {}; }
}

function writeClimbed(climbed) {
  try { localStorage.setItem(MY48_KEY, JSON.stringify(climbed)); return true; } catch { return false; }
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

// "Oct 29", or "Oct 29, 2025" for an earlier year.
function climbedOn(isoDate) {
  const date = new Date(`${isoDate}T12:00:00`);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

function when(day) {
  return day.label === "Today" ? "today" : day.label === "Tomorrow" ? "tomorrow" : `on ${day.label}`;
}

async function startMy48() {
  const target = document.getElementById("my48");
  const [list, outlook, index] = await Promise.all([
    fetch("/data/nh48.json").then((r) => r.json()),
    fetch("/v1/outlook").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    fetch("/data/hikes/index.json").then((r) => (r.ok ? r.json() : { hikes: [] })).catch(() => ({ hikes: [] })),
  ]).catch(() => [null]);
  if (!list) {
    target.replaceChildren(make("p", { class: "guide-note" }, "The list didn't load. Check your connection and try again."));
    return;
  }
  const hikeNames = Object.fromEntries(index.hikes.map((h) => [h.id, h.name]));
  const days = outlook?.days ?? [];
  let day = days.length ? defaultDay(days) : null;
  let climbed = readClimbed();
  let saved = true;

  function rating(hikeId) {
    return day?.hikes[hikeId] ?? null;
  }

  // The hikes that would tick off the most peaks still to go, good to go on the chosen day.
  function nextUp() {
    const left = list.peaks.filter((p) => !climbed[p.name]);
    const byHike = new Map();
    for (const p of left) {
      for (const id of p.hikes) {
        if (rating(id)?.level !== "FAVORABLE") continue;
        byHike.set(id, [...(byHike.get(id) ?? []), p]);
      }
    }
    return [...byHike.entries()].sort((a, b) => b[1].length - a[1].length || b[1][0].ft - a[1][0].ft).slice(0, 4);
  }

  function toggle(peak) {
    if (climbed[peak.name]) delete climbed[peak.name];
    else climbed[peak.name] = localDate();
    saved = writeClimbed(climbed);
    render();
  }

  function share(count) {
    const text = `I've climbed ${count} of New Hampshire's 48 four-thousand-footers. Tracking them on Live Free or Hike: ${location.origin}/my48`;
    if (navigator.share) {
      navigator.share({ title: "My 48", text }).catch(() => {});
      return;
    }
    navigator.clipboard?.writeText(text).then(() => {
      const note = document.getElementById("my48-shared");
      if (note) note.hidden = false;
    }, () => {});
  }

  function render() {
    const count = list.peaks.filter((p) => climbed[p.name]).length;
    const progress = make("div", { class: "my48-progress" },
      make("p", { class: "my48-count" }, make("strong", {}, String(count)), " of 48 climbed"),
      make("div", { class: "my48-meter", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "48", "aria-valuenow": String(count),
        "aria-label": "Peaks climbed" }, make("span", { style: `width:${(count / 48) * 100}%` })),
      count === 48 ? make("p", { class: "my48-done" }, "All 48. Congratulations! The AMC Four Thousand Footer Club recognizes hikers who finish the list.") : null,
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

    const picks = day ? nextUp() : [];
    const next = make("section", { class: "my48-next" },
      make("h2", {}, day ? `Next up, good to go ${when(day)}` : "Next up"),
      !day ? make("p", { class: "guide-note" }, "Today's ratings aren't available right now; your list still works.")
        : count === 48 ? make("p", {}, "You've done them all. Any of them looks good for a second round.")
        : picks.length ? make("ul", { class: "guide-list" }, picks.map(([id, peaks]) => {
          const r = rating(id);
          return make("li", {},
            make("a", { href: `/?hike=${encodeURIComponent(id)}` }, hikeNames[id] ?? id),
            make("span", { class: "guide-meta" },
              `${peaks.length === 1 ? "1 new peak" : `${peaks.length} new peaks`}: ${peaks.map((p) => p.name).join(", ")}`
              + (r.back_by ? `. Back by ${r.back_by}.` : ".")));
        }))
        : make("p", {}, `None of the peaks you have left rate good to go ${when(day)}. Try another day.`));

    const rows = list.peaks.map((p, i) => {
      const done = climbed[p.name];
      const r = p.hikes.map(rating).find(Boolean);
      const box = make("input", { type: "checkbox", id: `peak-${i}`, checked: Boolean(done) });
      box.addEventListener("change", () => toggle(p));
      return make("li", { class: done ? "climbed" : null },
        box,
        make("label", { for: `peak-${i}` }, make("span", { class: "my48-name" }, p.name),
          make("span", { class: "my48-ft" }, `${p.ft.toLocaleString("en-US")} ft`)),
        make("span", { class: "my48-side" },
          done ? make("span", { class: "my48-when" }, `Climbed ${climbedOn(done)}`)
            : r ? make("span", { class: `badge badge-small level-${r.level}` }, LEVELS[r.level] ?? r.level) : null,
          make("a", { href: `/?hike=${encodeURIComponent(p.hikes[0])}`, class: "my48-hike" }, "Hike")));
    });
    const all = make("section", { class: "my48-all" },
      make("h2", {}, "All 48, highest first"),
      make("p", { class: "guide-sub" }, day ? `Ratings are for ${when(day).replace(/^on /, "")}, for a regular day hike starting at ${day.start}.` : null),
      make("ol", { class: "my48-list" }, rows),
      make("p", { class: "guide-note" }, "The official list of the AMC Four Thousand Footer Club. Elevations from ",
        make("a", { href: list.source }, "Wikipedia's list"), "."));

    target.replaceChildren(progress, ...(tabs ? [tabs] : []), next, all);
  }
  render();
}

startMy48();
