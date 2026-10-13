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

// The UTC offset at the end of an ISO time, such as -04:00; times may carry fractions of a second.
function offsetOf(iso) {
  return iso.match(/[+-]\d\d:\d\d$/)[0];
}

function withClock(iso, hhmm) {
  return `${iso.slice(0, 11)}${hhmm}:00${offsetOf(iso)}`;
}

function addMinutes(iso, minutes) {
  const offset = offsetOf(iso);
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
    trip: { pace_factor: 1.0, ...trip },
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
      el("td", {}, `${band.temp_f}°F`)));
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
  const head = el("thead", {}, el("tr", {},
    el("th", { scope: "col" }, "When"),
    el("th", { scope: "col" }, "Sky"),
    el("th", { scope: "col" }, "Temperature"),
    el("th", { scope: "col" }, "Wind"),
    el("th", { scope: "col" }, "Chance of rain")));
  const rows = peak.periods.map((p) =>
    el("tr", {},
      el("td", { class: "day" }, p.name),
      el("td", {}, p.sky),
      el("td", {}, `${p.is_day ? "High" : "Low"} ${p.temp_f}°F`),
      el("td", {}, p.wind),
      el("td", {}, `${p.precip_pct}%`)));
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
        `${s.above_treeline ? ", exposed" : ""}${s.review ? " (estimated)" : ""}`))),
  );
}

// ---------- backdrop

const SCENE = { width: 720, height: 300 };
// Same thresholds as the engine (risk_engine/config.py), so the picture matches the rating.
const PRECIP_LIKELY = 0.3;
const SNOW_BELOW_FREEZING_FT = 1000;
const FOG_BELOW_MI = 1.0;
// Sky color through the day: 0 is sunrise, 1 is sunset.
const SKY_STOPS = [[-0.1, [48, 54, 88]], [0, [234, 166, 128]], [0.12, [160, 200, 228]], [0.5, [124, 180, 222]],
                   [0.86, [150, 194, 224]], [1, [236, 158, 104]], [1.1, [58, 54, 92]]];
const CLOUD_GREY = [170, 177, 182];

// The plan currently shown: its day, section times and where the summit falls.
let plan = null;
// Until the user changes the plan, the scene shows the summit right now.
let planChosen = false;
// The day the slider moves through.
let sceneDay = null;
// Maps a (mile, feet) point onto the front ridge of the scene.
let frontRidge = null;

function mixColor(a, b, t) {
  return a.map((v, i) => Math.round(v + (b[i] - v) * t));
}

function skyColor(share) {
  const s = Math.min(Math.max(share, SKY_STOPS[0][0]), SKY_STOPS.at(-1)[0]);
  const i = Math.max(SKY_STOPS.findIndex(([at]) => at >= s), 1);
  const [a0, c0] = SKY_STOPS[i - 1];
  const [a1, c1] = SKY_STOPS[i];
  return mixColor(c0, c1, (s - a0) / (a1 - a0));
}

function hourCovering(list, iso, startOf) {
  const t = Date.parse(iso);
  return list.find((item) => Date.parse(startOf(item)) <= t && t < Date.parse(startOf(item)) + 3600000);
}

// Conditions at an elevation for the forecast hour covering iso, or null outside the forecast.
function conditionsAt(iso, elevFt) {
  const hour = hourCovering(peak.forecast.hours, iso, (h) => h.start);
  if (!hour) return null;
  const cover = hourCovering(peak.sky_cover ?? [], iso, ([start]) => start)?.[1];
  const precip = hour.precip_prob < PRECIP_LIKELY ? null
    : hour.freezing_rain ? "freezing rain"
    : elevFt >= hour.freezing_level_ft - SNOW_BELOW_FREEZING_FT ? "snow" : "rain";
  const fog = hour.visibility_mi < FOG_BELOW_MI;
  const sky = cover ?? (precip ? 0.9 : 0.3);
  const label = precip ? precip[0].toUpperCase() + precip.slice(1)
    : fog ? "Fog" : sky >= 0.85 ? "Overcast" : sky >= 0.5 ? "Mostly cloudy" : sky >= 0.2 ? "Partly cloudy" : "Clear";
  const tempF = hour.temp_f - (LAPSE_F_PER_1000_FT * (elevFt - hour.ref_elev_ft)) / 1000;
  return { precip, fog, cover: sky, label, tempF };
}

function dayOf(iso) {
  return peak.days.find((d) => d.date === iso.slice(0, 10)) ?? plan.day;
}

function nowIso() {
  return withClock(peak.now, peak.now.slice(11, 16));
}

function showDefaultScene() {
  drawScene(planChosen ? plan.summitIso : nowIso());
}

// What the scene shows for a point on the route: the section, its rating,
// where and when the plan has you there, and the forecast conditions at that spot.
function pointDetail(mi) {
  const i = sectionAt(plan.bounds, mi);
  const level = plan.assessments[i].level;
  const ft = elevationAt(peak.route.profile, mi);
  const iso = timeAtMile(plan.assessments, plan.bounds, mi);
  const conditions = conditionsAt(iso, ft);
  return [
    el("strong", { class: "detail-label" }, `${i + 1} – ${peak.route.segments[i].name}`),
    el("span", {}, el("span", { class: `badge badge-small level-${level}` }, LEVEL_LABELS[level])),
    el("span", {}, `Mile ${mi.toFixed(1)} · ${feet(ft)} · about ${clock(iso)}`),
    el("span", {}, conditions ? `${conditions.label}, ${Math.round(conditions.tempF)}°F` : "No forecast for this time"),
  ];
}

// Maps (mile, feet) points across the scene width, with the lowest point at base.
function ridgeMapper(points, base, amplitude) {
  const totalMi = points.at(-1)[0];
  const fts = points.map(([, ft]) => ft);
  const lo = Math.min(...fts);
  const span = Math.max(...fts) - lo || 1;
  return ([mi, ft]) => [(mi / totalMi) * SCENE.width, base - ((ft - lo) / span) * amplitude];
}

function ridgePath(points, toXY) {
  const xy = points.map((point) => toXY(point).map((v) => v.toFixed(1)).join(","));
  return `M0,${SCENE.height} L${xy.join(" L")} L${SCENE.width},${SCENE.height} Z`;
}

function buildScene() {
  const profile = peak.route.profile;
  const totalMi = profile.at(-1)[0];
  const mirrored = profile.map(([mi, ft]) => [totalMi - mi, ft]).reverse();
  const smooth = profile.map(([mi], i) => {
    const near = profile.slice(Math.max(i - 6, 0), i + 7);
    return [mi, near.reduce((sum, [, ft]) => sum + ft, 0) / near.length];
  });
  frontRidge = ridgeMapper(profile, 290, 150);
  const art = svg("svg", { viewBox: `0 0 ${SCENE.width} ${SCENE.height}`, preserveAspectRatio: "xMidYMax meet",
                           role: "img", id: "scene-svg" });
  art.append(
    svg("rect", { id: "scene-sky", width: SCENE.width, height: SCENE.height }),
    svg("circle", { id: "scene-sun", r: 16, fill: "#fbe7a1" }),
    svg("g", { id: "scene-clouds" }),
    svg("path", { d: ridgePath(smooth, ridgeMapper(smooth, 190, 70)), fill: "#9aaeb0" }),
    svg("path", { d: ridgePath(mirrored, ridgeMapper(mirrored, 235, 80)), fill: "#6f8a78" }),
    svg("path", { d: ridgePath(profile, frontRidge), fill: "#3f5a45" }),
    svg("g", { id: "scene-route" }),
    svg("circle", { id: "scene-hiker", r: 6, fill: "#ffffff", stroke: "#1f2b24", "stroke-width": 2.5, opacity: 0 }),
    svg("rect", { id: "scene-fog", width: SCENE.width, height: SCENE.height, fill: "#e9ecea", opacity: 0 }),
    svg("g", { id: "scene-precip", "data-kind": "" }),
    svg("rect", { id: "scene-night", width: SCENE.width, height: SCENE.height, fill: "#1d2440", opacity: 0 }));
  document.getElementById("scene-art").replaceChildren(art);
  document.getElementById("scene-time").addEventListener("input", (event) => {
    const minutes = Number(event.target.value);
    const hhmm = `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
    drawScene(withClock(sceneDay.sunset, hhmm));
  });

  // Moving along the ridge pops out the details of the nearest point on the route.
  const tip = document.getElementById("scene-tip");
  const show = (event) => {
    if (!plan) return;
    const box = art.getBoundingClientRect();
    const mi = Math.min(Math.max(((event.clientX - box.left) / box.width) * totalMi, 0), totalMi);
    drawScene(timeAtMile(plan.assessments, plan.bounds, mi), mi);
    tip.replaceChildren(...pointDetail(mi));
    tip.hidden = false;
    const scene = tip.parentElement.getBoundingClientRect();
    const scale = box.width / SCENE.width;
    const [x, y] = frontRidge([mi, elevationAt(profile, mi)]);
    const top = box.top - scene.top + y * scale;
    const half = tip.offsetWidth / 2;
    tip.style.left = `${Math.min(Math.max(box.left - scene.left + x * scale, half + 8), scene.width - half - 8)}px`;
    tip.style.top = `${top}px`;
    tip.classList.toggle("below", top < tip.offsetHeight + 20);
  };
  art.addEventListener("pointermove", show);
  art.addEventListener("pointerdown", show);
  art.addEventListener("pointerleave", () => {
    tip.hidden = true;
    showDefaultScene();
  });
}

// Mile the plan reaches at a time, or null before the start or after the finish.
function mileAtTime(iso) {
  const t = Date.parse(iso);
  const i = plan.assessments.findIndex((a) => Date.parse(a.enter) <= t && t <= Date.parse(a.exit));
  if (i === -1) return null;
  const a = plan.assessments[i];
  const share = (t - Date.parse(a.enter)) / (Date.parse(a.exit) - Date.parse(a.enter));
  return plan.bounds[i].start + share * (plan.bounds[i].end - plan.bounds[i].start);
}

// The route along the front ridge in rating colors, with numbered section markers matching the strip.
function drawRoute() {
  const profile = peak.route.profile;
  const lines = plan.bounds.map((b, i) => svg("polyline", {
    points: profile.filter(([mi]) => mi >= b.start - 1e-6 && mi <= b.end + 1e-6)
      .map((point) => frontRidge(point).map((v) => v.toFixed(1)).join(",")).join(" "),
    fill: "none", stroke: LEVEL_STROKES[plan.assessments[i].level],
    "stroke-width": 4, "stroke-linejoin": "round", "stroke-linecap": "round",
  }));
  const markers = plan.bounds.map((b, i) => {
    const mid = (b.start + b.end) / 2;
    const [x, y] = frontRidge([mid, elevationAt(profile, mid)]);
    const marker = svg("g", { transform: `translate(${x.toFixed(1)},${(y + 18).toFixed(1)})` });
    marker.append(
      svg("circle", { r: 9, fill: LEVEL_STROKES[plan.assessments[i].level], stroke: "#ffffff", "stroke-width": 1.5 }),
      svg("text", { y: 4, "text-anchor": "middle", "font-size": 11, "font-weight": 600, fill: "#ffffff" }, i + 1));
    return marker;
  });
  document.getElementById("scene-route").replaceChildren(...lines, ...markers);
}

function setPrecip(kind) {
  const group = document.getElementById("scene-precip");
  if (group.dataset.kind === kind) return;
  group.dataset.kind = kind;
  group.replaceChildren(...(kind ? Array.from({ length: 70 }, (_, i) => {
    const x = (i * 97) % SCENE.width;
    const y = (i * 53) % SCENE.height;
    const drop = kind === "snow"
      ? svg("circle", { cx: x, cy: y, r: 2, fill: "#ffffff", opacity: 0.9 })
      : svg("line", { x1: x, y1: y, x2: x - 3, y2: y + 12, stroke: "#dfe8ee", "stroke-width": 1.2, opacity: 0.75 });
    drop.setAttribute("class", "drop");
    drop.style.animationDuration = `${(kind === "snow" ? 4 : 0.9) + (i % 5) * 0.3}s`;
    drop.style.animationDelay = `${-(i % 7) * 0.4}s`;
    return drop;
  }) : []));
}

// Weather for a time, seen from where the plan has the hiker then (mi), or from the top if off the trail.
function drawScene(iso, mi = mileAtTime(iso)) {
  const onTrail = mi !== null;
  const elevFt = onTrail ? elevationAt(peak.route.profile, mi) : peak.peak.elevation_ft;
  const conditions = conditionsAt(iso, elevFt);
  sceneDay = dayOf(iso);
  const t = Date.parse(iso);
  const rise = Date.parse(sceneDay.sunrise);
  const share = (t - rise) / (Date.parse(sceneDay.sunset) - rise);
  const cover = conditions ? conditions.cover : 0.5;
  const daylight = share > 0 && share < 1;

  // The whole ridge always fits the width; the sky color also fills the space above it.
  const sky = `rgb(${mixColor(skyColor(share), CLOUD_GREY, cover * 0.85)})`;
  document.getElementById("scene-sky").setAttribute("fill", sky);
  document.querySelector(".scene").style.background = sky;
  const sun = document.getElementById("scene-sun");
  sun.setAttribute("cx", 40 + share * (SCENE.width - 80));
  sun.setAttribute("cy", 200 - Math.sin(Math.PI * share) * 160);
  sun.setAttribute("opacity", daylight && cover < 0.7 && !conditions?.precip && !conditions?.fog ? 1 : 0);
  document.getElementById("scene-clouds").replaceChildren(...Array.from({ length: Math.round(cover * 8) }, (_, i) =>
    svg("ellipse", { cx: 50 + i * 88, cy: 40 + (i % 3) * 26, rx: 72, ry: 20,
                     fill: cover > 0.6 ? "#c9cfd3" : "#f4f6f7", opacity: 0.9 })));
  document.getElementById("scene-fog").setAttribute("opacity", conditions?.fog ? 0.62 : 0);
  setPrecip(conditions?.precip === "snow" ? "snow" : conditions?.precip ? "rain" : "");
  document.getElementById("scene-night").setAttribute("opacity", daylight ? 0 : Math.min(0.5, Math.abs(share < 0 ? share : share - 1) * 6));

  const hiker = document.getElementById("scene-hiker");
  hiker.setAttribute("opacity", onTrail ? 1 : 0);
  if (onTrail) {
    const [x, y] = frontRidge([mi, elevFt]);
    hiker.setAttribute("cx", x);
    hiker.setAttribute("cy", y);
  }

  const top = peak.kind === "water" ? "high point" : "summit";
  const where = iso === nowIso() ? `At the ${top} now, ${clock(iso)}`
    : iso === plan.summitIso ? `At the ${top} around ${clock(iso)}`
    : onTrail ? `Mile ${mi.toFixed(1)}, ${feet(elevFt)}, around ${clock(iso)}`
    : `At the ${top} at ${clock(iso)}`;
  const text = conditions
    ? `${where}: ${conditions.label}, ${Math.round(conditions.tempF)}°F`
    : `No forecast for ${clock(iso)}`;
  const caption = document.getElementById("scene-caption");
  caption.textContent = text;
  caption.hidden = false;
  document.getElementById("scene-svg").setAttribute("aria-label", `${peak.peak.name} ridgeline. ${text}.`);
  document.getElementById("scene-time-out").textContent = clock(iso);
  const [hh, mm] = iso.slice(11, 16).split(":").map(Number);
  document.getElementById("scene-time").value = hh * 60 + mm;
}

// ---------- trip result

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

// Clock time at a mile, assuming a steady pace through each section.
function timeAtMile(assessments, bounds, mi) {
  const i = sectionAt(bounds, mi);
  const a = assessments[i];
  const share = (mi - bounds[i].start) / (bounds[i].end - bounds[i].start);
  return addMinutes(a.enter, (share * (Date.parse(a.exit) - Date.parse(a.enter))) / 60000);
}

function elevationAt(profile, mi) {
  const i = profile.findIndex(([m]) => m >= mi);
  if (i === -1) return profile.at(-1)[1];
  if (i === 0) return profile[0][1];
  const [m0, f0] = profile[i - 1];
  const [m1, f1] = profile[i];
  return f0 + ((mi - m0) / (m1 - m0)) * (f1 - f0);
}

function dateLabel(day) {
  return new Date(`${day.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
}

function renderTripResult(result, activity, day) {
  const bounds = sectionBounds(peak.route.segments);
  document.getElementById("result-title").textContent = `Your ${activity === "trail_run" ? "run" : "hike"}`;
  document.getElementById("result-when").textContent =
    `${dateLabel(day)}, ${clock(result.segments[0].enter)} to ${clock(result.est_finish)}`;
  document.getElementById("result-rating").replaceChildren(
    badge(result.level, true),
    el("p", { class: "result-meta" }, `${result.confidence.toLowerCase()} confidence, forecast ${result.forecast_age_min} min old`));
  const [summitMi] = peak.route.profile.reduce((best, p) => (p[1] > best[1] ? p : best));
  const atSummit = timeAtMile(result.segments, bounds, summitMi);
  plan = { day, assessments: result.segments, bounds,
           summitIso: withClock(atSummit, atSummit.slice(11, 16)) };   // whole minutes, like the slider
  drawRoute();
  showDefaultScene();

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
        el("li", {}, `Sunset ${clock(day.sunset)}`),
        el("li", {}, `Latest start for an hour of daylight to spare: ${clock(result.latest_start)}`)))),
    unknown ? el("p", { class: "data-note" }, unknown.unknown_reason) : null,
    el("p", { class: "data-note" }, result.notice),
  ];
  document.getElementById("result-details").replaceChildren(...parts.filter(Boolean));
}

function renderNowRating(result, day) {
  const when = ["Today", "Tomorrow"].includes(day.label) ? day.label.toLowerCase() : day.label;
  document.getElementById("now-rating").replaceChildren(
    badge(result.level, true),
    el("p", {}, "For a hiker with good shoes", el("br"), `starting ${when} at ${clock(result.segments[0].enter)}`));
}

// ---------- swim

async function checkSwims(finishIso, day) {
  const target = document.getElementById("swim");
  if (!peak.swims.length) {
    target.replaceChildren(el("p", { class: "muted" }, "No swim spot has been added for this hike yet."));
    return;
  }
  try {
    const cards = await Promise.all(peak.swims.map(async (swim) => {
      const arrive = addMinutes(finishIso, swim.drive_min);
      const result = await postJson("/v1/swims/assess", {
        now: peak.now,
        spot: swim.spot,
        conditions: swim.conditions,
        forecast: peak.forecast,
        history: peak.history,
        plan: { arrive, sunset: day.sunset, profile: "dip", alone: true, after_activity: true, duration_min: 45 },
        travel_min: swim.drive_min,
      });
      return el("div", { class: "swim-card" },
        el("div", {},
          el("h3", {}, swim.spot.name),
          el("p", { class: "muted" },
            `About ${swim.drive_min} min drive, arriving around ${clock(arrive)}. ` +
            `${result.confidence[0]}${result.confidence.slice(1).toLowerCase()} confidence.`),
          el("p", {}, swim.details, " ", swim.source ? el("a", { href: swim.source }, "Source") : null),
          el("ul", {}, result.hazards.map((h) => el("li", {}, h.message, h.change_if ? ` ${h.change_if}` : "")))),
        badge(result.level, true));
    }));
    target.replaceChildren(...cards);
  } catch (error) {
    target.replaceChildren(el("p", { class: "error" }, `Couldn't rate swim spots. ${error.message}`));
  }
}

// ---------- form

const ACTIVITY_TEXT = { hike: "a hike", trail_run: "a trail run" };
const TREAD_TEXT = { good: "shoes with good tread", worn: "worn shoes", unknown: "shoes of unknown tread" };
const TRACTION_TEXT = { none: "no traction", microspikes: "microspikes", crampons: "crampons", unknown: "unknown traction" };

// Says what the route colors are rating.
function renderSceneNote(values, day) {
  const when = ["Today", "Tomorrow"].includes(day.label) ? day.label.toLowerCase() : day.label;
  const described = `${ACTIVITY_TEXT[values.get("activity")]} ${when} at ${clock(withClock(day.sunset, values.get("start")))}, ` +
    `in ${TREAD_TEXT[values.get("tread")]}, with ${TRACTION_TEXT[values.get("traction")]}`;
  document.getElementById("scene-note").textContent = planChosen
    ? `The route colors rate your plan: ${described}.`
    : `The route colors rate a sample plan until you choose yours below: ${described}.`;
}

// Rates the plan in the form and redraws the route; returns the result and day, or null on failure.
async function checkTrip(form) {
  const values = new FormData(form);
  const activity = values.get("activity");
  const day = peak.days.find((d) => d.date === values.get("day"));
  const trip = {
    start: withClock(day.sunset, values.get("start")),
    sunset: day.sunset,
    activity,
    tread: values.get("tread"),
    traction: values.get("traction"),
  };
  try {
    const result = await postJson("/v1/trips/assess", tripRequest(trip));
    renderTripResult(result, activity, day);
    renderSceneNote(values, day);
    await checkSwims(result.est_finish, day);
    return { result, day };
  } catch (error) {
    document.getElementById("result-details").replaceChildren(el("p", { class: "error" },
      `Couldn't check your hike. ${error.message} Make sure the server is running.`));
    return null;
  }
}

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `${path} answered ${response.status}.`);
  }
  return response.json();
}

// Same lapse rate as the engine (risk_engine/config.py): about 3.5°F cooler per 1,000 ft.
const LAPSE_F_PER_1000_FT = 3.5;

// National Weather Service wind chill, as in the engine.
function windChill(tempF, windMph) {
  if (tempF > 50 || windMph <= 3) return tempF;
  const v = windMph ** 0.16;
  return 35.74 + 0.6215 * tempF - 35.75 * v + 0.4275 * tempF * v;
}

function elevationBands(hike, tempAt) {
  const trailhead = hike.route.profile[0][1];
  const high = hike.high_point_ft;
  const mid = Math.round((trailhead + high) / 200) * 100;
  return [
    { label: hike.kind === "water" ? "High point" : "Summit", elev_ft: high, temp_f: tempAt(high) },
    { label: "Mid-route", elev_ft: mid, temp_f: tempAt(mid) },
    { label: "Trailhead", elev_ft: trailhead, temp_f: tempAt(trailhead) },
  ];
}

function hikeBasics(hike, swims) {
  return {
    kind: hike.kind,
    peak: { name: hike.name, elevation_ft: hike.high_point_ft, range: hike.region, state: hike.state },
    route: hike.route,
    reports: [],
    swims,
  };
}

function withLiveWeather(hike, live, swims) {
  const now = live.forecast.hours[0];
  const exact = (ft) => now.temp_f - (LAPSE_F_PER_1000_FT * (ft - now.ref_elev_ft)) / 1000;
  const summit = exact(hike.high_point_ft);
  return {
    ...hikeBasics(hike, swims),
    notice: hike.draft ? "Sections on this hike are estimated from tree cover, mapped rock and steepness, and haven't been checked on the trail yet." : "",
    now: live.now,
    days: live.days,
    current: { temp_f: Math.round(summit), feels_f: Math.round(windChill(summit, now.wind_mph)),
               wind_mph: Math.round(now.wind_mph), wind_dir: live.wind_dir, sky: live.sky },
    elevation_bands: elevationBands(hike, (ft) => Math.round(exact(ft))),
    periods: live.periods,
    forecast: live.forecast,
    sky_cover: live.sky_cover,
    history: live.history,
    attribution: `${hike.attribution} ${live.sources}`,
  };
}

// A real hike under the sample weather, shifted to the hike's elevations, for when live weather is down.
function withSampleWeather(hike, sample, swims, reason) {
  const base = sample.elevation_bands.at(-1);
  const tempAt = (ft) => Math.round(base.temp_f - (LAPSE_F_PER_1000_FT * (ft - base.elev_ft)) / 1000);
  return {
    ...sample,
    ...hikeBasics(hike, swims),
    notice: `${reason.replace(/\.?$/, ".")} This page is showing sample weather instead, so ratings are not for today.`,
    current: { ...sample.current, temp_f: tempAt(hike.high_point_ft), feels_f: tempAt(hike.high_point_ft) },
    elevation_bands: elevationBands(hike, tempAt),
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
  const swims = (await getJson("data/swim-spots.json").catch(() => ({})))[chosen.id] ?? [];
  try {
    const live = await getJson(`/v1/hikes/${encodeURIComponent(chosen.id)}/weather`);
    return { data: withLiveWeather(hike, live, swims), hikes, current: chosen.id };
  } catch (error) {
    return { data: withSampleWeather(hike, sample, swims, error.message), hikes, current: chosen.id };
  }
}

// The first day an 8 AM start is still ahead.
const FIRST_START = "06:00";

// The next quarter hour from now, as HH:MM. The forecast starts at the current hour,
// so a start earlier than this today couldn't be rated.
function earliestToday() {
  const [h, m] = peak.now.slice(11, 16).split(":").map(Number);
  const minutes = Math.ceil((h * 60 + m) / 15) * 15;
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

function isToday(date) {
  return date === peak.now.slice(0, 10);
}

// Today is offered only while a start before the latest start time is still ahead.
function renderDays() {
  const select = document.querySelector("select[name=day]");
  const lastStart = document.querySelector("input[name=start]").max;
  const days = peak.days.filter((d) => !isToday(d.date) || earliestToday() <= lastStart);
  select.replaceChildren(...days.map((d) => el("option", { value: d.date }, d.label)));
  const next = days.find((d) => Date.parse(withClock(d.sunset, "08:00")) > Date.parse(peak.now));
  select.value = (next ?? days.at(-1)).date;
}

// For today, moves the start time up to the next quarter hour if it has already passed.
function limitStart(form) {
  const input = form.elements.start;
  input.min = isToday(form.elements.day.value) && earliestToday() > FIRST_START ? earliestToday() : FIRST_START;
  if (input.value < input.min) input.value = input.min;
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
  renderDays();
  buildScene();

  const form = document.getElementById("plan-form");
  // Any change to the plan re-rates it, and from then on the scene follows the plan.
  form.addEventListener("change", () => {
    planChosen = true;
    limitStart(form);
    checkTrip(form);
  });

  // The form opens on the typical plan, so its first result also rates the summit bar.
  limitStart(form);
  const typical = await checkTrip(form);
  if (typical) {
    renderNowRating(typical.result, typical.day);
  } else {
    document.getElementById("now-rating").replaceChildren(
      el("p", { class: "error" }, "Ratings are unavailable right now."));
  }
}

start();
