"use strict";

const LEVEL_LABELS = {
  FAVORABLE: "Favorable",
  CAUTION: "Caution",
  SERIOUS: "Serious",
  NOT_RECOMMENDED: "Not recommended",
  UNKNOWN: "Unknown",
};
const LEVEL_STROKES = {
  FAVORABLE: "#2e7d4f",
  CAUTION: "#c98a1a",
  SERIOUS: "#b23a26",
  NOT_RECOMMENDED: "#8c2318",
  UNKNOWN: "#8a949e",
};
const GROUND_LABELS = { DRY: "Dry", WET: "Wet", SNOW: "Snow", ICE: "Ice" };
const SVG_NS = "http://www.w3.org/2000/svg";

let peak = null;

// Builds an element; strings become text nodes, so API text is never parsed as HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined) {
      node.append(child instanceof Node ? child : String(child));
    }
  }
  return node;
}

function svg(tag, attrs = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function badge(level, large = false) {
  return el("span", { class: `badge level-${level}${large ? " badge-large" : ""}` }, LEVEL_LABELS[level]);
}

// Reads the clock time written in an ISO string, so times show in the trail's time zone.
function clock(iso) {
  const [hours, minutes] = iso.slice(11, 16).split(":").map(Number);
  const suffix = hours >= 12 ? "PM" : "AM";
  return `${hours % 12 || 12}:${String(minutes).padStart(2, "0")} ${suffix}`;
}

function withClock(iso, hhmm) {
  return `${iso.slice(0, 11)}${hhmm}:00${iso.slice(19)}`;
}

function addMinutes(iso, minutes) {
  const offset = iso.slice(19);
  const sign = offset.startsWith("-") ? -1 : 1;
  const offsetMin = sign * (Number(offset.slice(1, 3)) * 60 + Number(offset.slice(4, 6)));
  const shifted = new Date(Date.parse(iso) + (minutes + offsetMin) * 60000);
  return `${shifted.toISOString().slice(0, 19)}${offset}`;
}

function feet(value) {
  return `${Math.round(value).toLocaleString("en-US")} ft`;
}

async function postJson(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`The service answered ${response.status}.`);
  return response.json();
}

function tripRequest(trip) {
  return {
    now: peak.now,
    route: peak.route,
    forecast: peak.forecast,
    history: peak.history,
    reports: peak.reports,
    alerts: [],
    trip: { sunset: peak.sunset, pace_factor: 1.0, ...trip },
  };
}

// ---------- static sections

function renderHeader() {
  document.title = `${peak.peak.name} conditions`;
  document.getElementById("peak-name").textContent = peak.peak.name;
  document.getElementById("peak-elev").textContent = feet(peak.peak.elevation_ft);
  document.getElementById("peak-range").textContent = `${peak.peak.range}, ${peak.peak.state}`;
  document.getElementById("sample-note").textContent = peak.notice;
  document.getElementById("credit").textContent = peak.attribution ?? "";
}

function renderNow() {
  const c = peak.current;
  const stats = [
    [peak.kind === "water" ? "High point" : "Summit", `${c.temp_f}°F`],
    ["Feels like", `${c.feels_f}°F`],
    ["Wind", `${c.wind_mph} mph ${c.wind_dir}`],
    ["Sky", c.sky],
  ];
  document.getElementById("now-stats").replaceChildren(
    ...stats.map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value))),
  );
}

function renderBands() {
  const rows = peak.elevation_bands.map((band) =>
    el("tr", {},
      el("th", { scope: "row" }, `${band.label}, ${feet(band.elev_ft)}`),
      el("td", {}, `${band.temp_f}°F`),
      el("td", {}, `${band.wind_mph} mph`)));
  document.querySelector("#bands tbody").replaceChildren(...rows);
}

function renderReports() {
  const items = peak.reports.map((report) =>
    el("li", {},
      el("div", { class: "report-head" },
        el("strong", {}, report.trail),
        el("span", { class: "when" }, `${report.observed_at.slice(5, 10).replace("-", "/")}, ${clock(report.observed_at)}`),
        el("span", { class: "when" }, GROUND_LABELS[report.ground])),
      el("p", {}, report.note)));
  document.getElementById("reports").replaceChildren(
    ...(items.length ? items : [el("li", { class: "muted" }, "No trail reports yet for this hike.")]));
}

function renderForecast() {
  const periods = peak.three_day[0].periods.map((p) => p.name);
  const head = el("thead", {}, el("tr", {},
    el("th", { scope: "col" }, "Day"),
    el("th", { scope: "col" }, "Time"),
    el("th", { scope: "col" }, "Sky"),
    el("th", { scope: "col" }, "Temperature"),
    el("th", { scope: "col" }, "Wind"),
    el("th", { scope: "col" }, "Chance of rain")));
  const rows = peak.three_day.flatMap((day) => day.periods.map((p, i) =>
    el("tr", {},
      i === 0 ? el("td", { class: "day", rowspan: periods.length }, day.day) : null,
      el("td", {}, p.name),
      el("td", {}, p.sky),
      el("td", {}, `${p.temp_f}°F`),
      el("td", {}, `${p.wind_mph} mph`),
      el("td", {}, `${p.precip_pct}%`))));
  document.getElementById("forecast").append(head, el("tbody", {}, rows));
}

function renderRoute() {
  const segments = peak.route.segments;
  const miles = segments.reduce((sum, s) => sum + s.length_mi, 0);
  const gain = segments.reduce((sum, s) => sum + s.gain_ft, 0);
  document.getElementById("route").append(
    el("p", {}, el("strong", {}, peak.route.name)),
    el("dl", { class: "route-stats" },
      el("div", {}, el("dt", {}, "Distance"), el("dd", {}, `${miles.toFixed(1)} mi`)),
      el("div", {}, el("dt", {}, "Elevation gain"), el("dd", {}, feet(gain))),
      el("div", {}, el("dt", {}, "Sections"), el("dd", {}, segments.length))),
    el("ol", { class: "route-sections" },
      segments.map((s) => el("li", {},
        `${s.name}: ${s.length_mi} mi, ${feet(s.elev_low_ft)} to ${feet(s.elev_high_ft)}` +
        `${s.above_treeline ? ", exposed" : ""}${s.review ? " (draft)" : ""}`))),
  );
}

// ---------- trip result

const GRID_FT = 500;

// Chart drawing size matched to the space available, so labels keep a readable size.
function chartBox(available) {
  const width = Math.round(Math.min(Math.max(available, 300), 720));
  const height = Math.max(230, Math.round(width * 0.375));
  return { width, height, left: 58, right: 12, top: 22, bottom: height - 34 };
}

// Start and end mile of each route section.
function sectionBounds(segments) {
  let mile = 0;
  return segments.map((s) => {
    const bounds = { start: mile, end: mile + s.length_mi };
    mile = bounds.end;
    return bounds;
  });
}

function sectionAt(bounds, mi) {
  const i = bounds.findIndex((b) => mi <= b.end + 1e-6);
  return i === -1 ? bounds.length - 1 : i;
}

function elevationAt(profile, mi) {
  const i = profile.findIndex(([m]) => m >= mi);
  if (i === -1) return profile.at(-1)[1];
  if (i === 0) return profile[0][1];
  const [m0, f0] = profile[i - 1];
  const [m1, f1] = profile[i];
  return f0 + ((mi - m0) / (m1 - m0)) * (f1 - f0);
}

// Elevation profile drawn from the route's elevation points, each section
// colored by its rating, with a cursor readout of mile, elevation and time.
function climbChart(profile, bounds, assessments) {
  const { width, height, left, right, top, bottom } = chartBox(document.getElementById("profile").clientWidth);
  const segments = peak.route.segments;
  const totalMi = profile.at(-1)[0];
  const elevations = profile.map(([, ft]) => ft);
  const lo = Math.floor(Math.min(...elevations) / GRID_FT) * GRID_FT;
  const hi = Math.ceil(Math.max(...elevations) / GRID_FT) * GRID_FT;
  const x = (mi) => left + (mi / totalMi) * (width - left - right);
  const y = (ft) => bottom - ((ft - lo) / (hi - lo)) * (bottom - top);
  const toPoints = (pts) => pts.map(([mi, ft]) => `${x(mi)},${y(ft)}`).join(" ");

  const chart = svg("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": `Elevation profile from ${feet(Math.min(...elevations))} to ${feet(Math.max(...elevations))} over ${totalMi.toFixed(1)} miles, colored by rating`,
  });
  for (let ft = lo; ft <= hi; ft += GRID_FT) {
    chart.append(svg("line", { x1: left, x2: width - right, y1: y(ft), y2: y(ft), stroke: "#e3e8e2" }));
    chart.append(svg("text", { x: left - 8, y: y(ft) + 5, "text-anchor": "end", class: "axis" }, feet(ft)));
  }
  for (let mi = 0; mi <= totalMi + 1e-6; mi += 1) {
    chart.append(svg("text", { x: x(mi), y: height - 8, "text-anchor": "middle", class: "axis" }, `${mi} mi`));
  }
  chart.append(svg("polygon", { points: `${x(0)},${bottom} ${toPoints(profile)} ${x(totalMi)},${bottom}`, fill: "#e8eee6" }));
  bounds.forEach((b, i) => {
    if (i > 0) {
      chart.append(svg("line", { x1: x(b.start), x2: x(b.start), y1: top, y2: bottom, stroke: "#c3ccc2", "stroke-dasharray": "3 4" }));
    }
    const pts = profile.filter(([mi]) => mi >= b.start - 1e-6 && mi <= b.end + 1e-6);
    chart.append(svg("polyline", {
      points: toPoints(pts), fill: "none", stroke: LEVEL_STROKES[assessments[i].level],
      "stroke-width": 4, "stroke-linejoin": "round", "stroke-linecap": "round",
    }));
  });
  const [summitMi, summitFt] = profile.reduce((best, p) => (p[1] > best[1] ? p : best));
  chart.append(svg("text", { x: x(summitMi), y: y(summitFt) - 10, "text-anchor": "middle", class: "axis" }, feet(summitFt)));

  const guide = svg("line", { y1: top, y2: bottom, stroke: "#1f2b24", visibility: "hidden" });
  const dot = svg("circle", { r: 6, fill: "#ffffff", "stroke-width": 3, visibility: "hidden" });
  chart.append(guide, dot);

  const tip = document.getElementById("profile-tip");
  const show = (event) => {
    const box = chart.getBoundingClientRect();
    const vx = ((event.clientX - box.left) / box.width) * width;
    const mi = Math.min(Math.max(((vx - left) / (width - left - right)) * totalMi, 0), totalMi);
    const ft = elevationAt(profile, mi);
    const i = sectionAt(bounds, mi);
    const a = assessments[i];
    const share = (mi - bounds[i].start) / (bounds[i].end - bounds[i].start);
    const when = clock(addMinutes(a.enter, (share * (Date.parse(a.exit) - Date.parse(a.enter))) / 60000));

    guide.setAttribute("x1", x(mi));
    guide.setAttribute("x2", x(mi));
    dot.setAttribute("cx", x(mi));
    dot.setAttribute("cy", y(ft));
    dot.setAttribute("stroke", LEVEL_STROKES[a.level]);
    guide.setAttribute("visibility", "visible");
    dot.setAttribute("visibility", "visible");

    tip.replaceChildren(
      el("strong", {}, `${mi.toFixed(1)} mi, ${feet(ft)}`),
      el("span", {}, `${segments[i].name}, ${LEVEL_LABELS[a.level]}`),
      el("span", {}, `About ${when}`));
    tip.hidden = false;
    const wrap = tip.parentElement.getBoundingClientRect();
    const half = tip.offsetWidth / 2;
    tip.style.left = `${Math.min(Math.max(event.clientX - wrap.left, half), wrap.width - half)}px`;
  };
  const hide = () => {
    guide.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
    tip.hidden = true;
  };
  chart.addEventListener("pointermove", show);
  chart.addEventListener("pointerdown", show);
  chart.addEventListener("pointerleave", hide);
  return chart;
}

function timeline(segments, assessments) {
  return el("div", { class: "timeline" }, assessments.map((a, i) => {
    const minutes = (Date.parse(a.exit) - Date.parse(a.enter)) / 60000;
    const cell = el("div", { class: `level-${a.level}` },
      el("strong", {}, segments[i].name),
      `${clock(a.enter)}, ${LEVEL_LABELS[a.level]}`);
    cell.style.flex = `${minutes} 1 0`;
    return cell;
  }));
}

function renderTripResult(result, activity) {
  const segments = peak.route.segments;
  document.getElementById("profile-tip").hidden = true;
  document.getElementById("result-head").replaceChildren(
    el("div", {},
      el("h3", {}, `Your ${activity === "trail_run" ? "run" : "hike"}`),
      el("p", { class: "result-meta" },
        `${peak.date_label}, ${clock(result.segments[0].enter)} to ${clock(result.est_finish)}`)),
    el("div", {},
      badge(result.level, true),
      el("p", { class: "result-meta" }, `${result.confidence.toLowerCase()} confidence, forecast ${result.forecast_age_min} min old`)));
  document.getElementById("profile").replaceChildren(
    climbChart(peak.route.profile, sectionBounds(segments), result.segments));
  document.getElementById("timeline").replaceChildren(timeline(segments, result.segments));

  const reasons = result.top_reasons.length
    ? el("ul", { class: "reasons" }, result.top_reasons.map((r) =>
        el("li", {}, r.message, r.change_if ? el("span", { class: "fix" }, r.change_if) : null)))
    : el("p", { class: "reasons-none" }, "No hazards found for your plan in the data available.");
  const unknown = result.segments.find((s) => s.unknown_reason);
  const parts = [
    reasons,
    el("div", { class: "result-grid" },
      el("div", {}, el("h4", {}, "Bring"), el("ul", {}, result.gear.map((g) => el("li", {}, g)))),
      el("div", {}, el("h4", {}, "Timing"), el("ul", {},
        el("li", {}, `Back by ${clock(result.est_finish)}`),
        el("li", {}, `Sunset ${clock(peak.sunset)}`),
        el("li", {}, `Latest start for an hour of daylight to spare: ${clock(result.latest_start)}`)))),
    unknown ? el("p", { class: "data-note" }, unknown.unknown_reason) : null,
    el("p", { class: "data-note" }, result.notice),
  ];
  document.getElementById("result-details").replaceChildren(...parts.filter(Boolean));
}

function renderNowRating(result) {
  document.getElementById("now-rating").replaceChildren(
    badge(result.level, true),
    el("p", {}, "For a hiker with good shoes", el("br"), `starting at ${clock(result.segments[0].enter)}`));
}

// ---------- swim

async function checkSwim(finishIso) {
  const target = document.getElementById("swim");
  const arrive = addMinutes(finishIso, peak.swim.drive_min);
  try {
    const result = await postJson("/v1/swims/assess", {
      now: peak.now,
      spot: peak.swim.spot,
      conditions: peak.swim.conditions,
      forecast: peak.forecast,
      history: peak.history,
      plan: { arrive, sunset: peak.sunset, profile: "dip", alone: true, after_activity: true, duration_min: 45 },
      travel_min: peak.swim.drive_min,
    });
    target.replaceChildren(el("div", { class: "swim-card" },
      el("div", {},
        el("h3", {}, peak.swim.spot.name),
        el("p", { class: "muted" }, `${peak.swim.drive_min} min drive, arriving about ${clock(arrive)}`),
        el("ul", {}, result.hazards.map((h) => el("li", {}, h.message, h.change_if ? ` ${h.change_if}` : "")))),
      badge(result.level, true)));
  } catch (error) {
    target.replaceChildren(el("p", { class: "error" }, `Couldn't rate swim spots. ${error.message}`));
  }
}

// ---------- form

// Rates the plan in the form and redraws the climb; returns the result, or null on failure.
async function checkTrip(form) {
  const values = new FormData(form);
  const activity = values.get("activity");
  const trip = {
    start: withClock(peak.now, values.get("start")),
    activity,
    tread: values.get("tread"),
    traction: values.get("traction"),
  };
  try {
    const result = await postJson("/v1/trips/assess", tripRequest(trip));
    renderTripResult(result, activity);
    await checkSwim(result.est_finish);
    return result;
  } catch (error) {
    document.getElementById("result-head").replaceChildren(el("p", { class: "error" },
      `Couldn't check your hike. ${error.message} Make sure the server is running.`));
    return null;
  }
}

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} answered ${response.status}.`);
  return response.json();
}

// Same lapse rate as the engine (risk_engine/config.py): about 3.5°F cooler per 1,000 ft.
const LAPSE_F_PER_1000_FT = 3.5;

// A real hike under the sample weather, with sample temperatures shifted to the hike's elevations,
// until live forecasts replace the sample.
function hikeWithSampleWeather(hike, sample) {
  const trailhead = hike.route.profile[0][1];
  const high = hike.high_point_ft;
  const mid = Math.round((trailhead + high) / 200) * 100;
  const [summitBand, midBand, baseBand] = sample.elevation_bands;
  const tempAt = (ft) => Math.round(baseBand.temp_f - (LAPSE_F_PER_1000_FT * (ft - baseBand.elev_ft)) / 1000);
  return {
    ...sample,
    kind: hike.kind,
    peak: { name: hike.name, elevation_ft: high, range: hike.region, state: hike.state },
    notice: `Real route${hike.draft ? " with draft sections still under review" : ""}. ` +
      "Weather on this page is sample data until live forecasts arrive.",
    current: { ...sample.current, temp_f: tempAt(high), feels_f: tempAt(high) },
    elevation_bands: [
      { label: hike.kind === "water" ? "High point" : "Summit", elev_ft: high, temp_f: tempAt(high), wind_mph: summitBand.wind_mph },
      { label: "Mid-route", elev_ft: mid, temp_f: tempAt(mid), wind_mph: midBand.wind_mph },
      { label: "Trailhead", elev_ft: trailhead, temp_f: tempAt(trailhead), wind_mph: baseBand.wind_mph },
    ],
    route: hike.route,
    reports: [],
    attribution: hike.attribution,
  };
}

// The hike named in the address (?hike=id), or the first built hike, or the sample peak if none are built.
async function loadPeak() {
  const sample = await getJson("data/sample-peak.json");
  let hikes = [];
  try {
    hikes = (await getJson("data/hikes/index.json")).hikes;
  } catch {
    return { data: sample, hikes, current: null };
  }
  if (!hikes.length) return { data: sample, hikes, current: null };
  const wanted = new URLSearchParams(window.location.search).get("hike");
  const chosen = hikes.find((h) => h.id === wanted) ?? hikes[0];
  const hike = await getJson(`data/hikes/${chosen.id}.json`);
  return { data: hikeWithSampleWeather(hike, sample), hikes, current: chosen.id };
}

function renderPicker(hikes, current) {
  const nav = document.getElementById("hike-picker");
  nav.hidden = hikes.length === 0;
  nav.replaceChildren(...hikes.map((h) => el("a",
    { href: `?hike=${encodeURIComponent(h.id)}`, ...(h.id === current ? { "aria-current": "page" } : {}) },
    h.name)));
}

async function start() {
  let loaded;
  try {
    loaded = await loadPeak();
  } catch (error) {
    document.getElementById("peak-name").textContent = "Hike data didn't load";
    document.getElementById("sample-note").textContent = error.message;
    return;
  }
  peak = loaded.data;
  renderPicker(loaded.hikes, loaded.current);
  renderHeader();
  renderNow();
  renderBands();
  renderReports();
  renderForecast();
  renderRoute();

  const form = document.getElementById("plan-form");
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    checkTrip(form);
  });

  // The form opens on the typical plan, so its first result also rates the summit bar.
  const typical = await checkTrip(form);
  if (typical) {
    renderNowRating(typical);
  } else {
    document.getElementById("now-rating").replaceChildren(
      el("p", { class: "error" }, "Ratings are unavailable right now."));
  }
}

start();
