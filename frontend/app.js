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
const SVG_NS = "http://www.w3.org/2000/svg";

let peak = null;
let allHikes = [];   // every built hike, from data/hikes/index.json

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
    alerts: alertsBetween(peak.alerts, trip.start, trip.sunset),
    trip,
  };
}

// The names of the weather service alerts in effect at any time from start to end (ISO times), each
// once; an alert without an end time counts until it's lifted (alerts_between in the server's weather.py).
function alertsBetween(alerts, start, end) {
  const from = Date.parse(start), to = Date.parse(end);
  const names = new Set();
  for (const a of alerts ?? []) {
    if ((!a.onset || Date.parse(a.onset) < to) && (!a.ends || Date.parse(a.ends) > from)) names.add(a.event);
  }
  return [...names];
}

// ---------- static sections

function renderHeader() {
  document.title = `${peak.peak.name} conditions today | Live Free or Hike`;
  document.getElementById("peak-name").textContent = peak.peak.name;
  document.getElementById("peak-elev").textContent = feet(peak.peak.elevation_ft);
  document.getElementById("peak-range").textContent = `${peak.peak.range}, ${peak.peak.state}`;
  renderOldNames();
  document.getElementById("sample-note").textContent = peak.notice;
  // a note from the weather service side: an older forecast, or recent rain that couldn't be checked
  const weatherNote = document.getElementById("weather-down");
  weatherNote.textContent = peak.weatherNotice ?? "";
  weatherNote.classList.toggle("shown", Boolean(peak.weatherNotice));
  document.getElementById("credit").textContent = peak.attribution ?? "";
}

// ---------- the mountains' Abenaki names (data/old-names.json)

// The cloud base rises about 227 ft for each degree F between the air and its dew point
// (rising air cools 5.4 F per 1,000 ft, its dew point about 1 F).
const CLOUD_BASE_FT_PER_F = 227;
const IN_CLOUD_COVER = 0.7;   // a sky at least this covered puts a summit above the cloud base in cloud

// Whether a summit at elevFt is in cloud in this forecast hour, or null when the forecast can't say.
function inCloud(hour, elevFt) {
  if (hour.visibility_mi < FOG_BELOW_MI) return true;
  if (hour.dewpoint_f == null || hour.sky_cover == null) return null;
  const cloudBaseFt = hour.ref_elev_ft + Math.max(0, hour.temp_f - hour.dewpoint_f) * CLOUD_BASE_FT_PER_F;
  return hour.sky_cover >= IN_CLOUD_COVER && cloudBaseFt <= elevFt;
}

// Whether the summit is in cloud through the rest of today's daylight (or tomorrow's, after
// sunset), in words: "In the clouds until about 2 PM today."
function cloudOutlook() {
  const daylight = (day) => peak.forecast.hours.filter((h) => h.start.slice(0, 10) === day && h.sun_elevation_deg > 0);
  const today = peak.now.slice(0, 10);
  let hours = daylight(today), when = "today";
  if (!hours.length) {
    hours = daylight(peak.forecast.hours.find((h) => h.start.slice(0, 10) > today)?.start.slice(0, 10));
    when = "tomorrow";
  }
  const states = hours.map((h) => inCloud(h, peak.peak.elevation_ft));
  if (!hours.length || states.includes(null)) return "";
  const change = states.findIndex((s) => s !== states[0]);
  if (change < 0) {
    return states[0] ? (when === "today" ? "In the clouds for the rest of today." : "In the clouds all day tomorrow.")
                     : `It shows itself ${when}.`;
  }
  const at = clock(hours[change].start).replace(":00", "");
  return states[0] ? `In the clouds until about ${at} ${when}.` : `Clear of the clouds until about ${at} ${when}.`;
}

// The hike's own Abenaki names, or else its region's, on the trail sign. A name marked clouds
// tells whether the mountain is hidden, from the forecast.
function renderOldNames() {
  const names = peak.oldNames?.hike ?? peak.oldNames?.region ?? [];
  document.getElementById("old-names").replaceChildren(...names.map((n, i) => {
    const outlook = n.clouds && peak.forecast ? cloudOutlook() : "";
    return el("p", { class: "sign-old" }, i ? "Also " : "To the Abenaki, ", el("span", { class: "sign-old-name", lang: "abe" }, n.name),
      `: \u201c${n.meaning}.\u201d`, outlook ? ` ${outlook}` : "", " ",
      el("a", { class: "sign-old-source", href: n.source, target: "_blank", rel: "noopener" }, "Source"));
  }));
}

// EPA UV index levels.
function uvLevel(uv) {
  return uv < 3 ? "Low" : uv < 6 ? "Moderate" : uv < 8 ? "High" : uv < 11 ? "Very high" : "Extreme";
}

// ---------- weather icons

const CLOUD = "M6.5 18h11a3.5 3.5 0 0 0 .4-6.98A5 5 0 0 0 8.2 10.2 4 4 0 0 0 6.5 18z";
const SUN_COLOR = "#f2b84b";

function sunShape(cx, cy, r, rays) {
  const parts = [svg("circle", { cx, cy, r, fill: SUN_COLOR })];
  for (let k = 0; k < 8; k++) {
    const a = (Math.PI / 4) * k;
    parts.push(svg("line", { x1: cx + Math.cos(a) * (r + 2), y1: cy + Math.sin(a) * (r + 2),
      x2: cx + Math.cos(a) * (r + 2 + rays), y2: cy + Math.sin(a) * (r + 2 + rays),
      stroke: SUN_COLOR, "stroke-width": 1.8, "stroke-linecap": "round" }));
  }
  return parts;
}

// A small drawn weather icon: sun, moon, partly, cloud, rain, snow, fog, thunder or sunset.
function weatherIcon(kind, label = kind) {
  const icon = svg("svg", { viewBox: "0 0 24 24", class: "stat-icon", role: "img", "aria-label": label });
  const cloud = (dy = 0, fill = "#d5dadd") => svg("path", { d: CLOUD, transform: `translate(0 ${dy})`, fill, stroke: "#8d979c", "stroke-width": 1.2 });
  const parts = {
    sun: () => sunShape(12, 12, 4.5, 3),
    moon: () => [svg("path", { d: "M15 3a8 8 0 1 0 6 13A7 7 0 0 1 15 3z", fill: "#c7a740" })],
    partly: () => [...sunShape(8.5, 8.5, 3.2, 2), cloud(1.5, "#eef1f2")],
    cloud: () => [cloud()],
    rain: () => [cloud(-3), ...[7, 12, 17].map((x) => svg("line", { x1: x, y1: 18, x2: x - 1.5, y2: 22, stroke: "#5b93b5", "stroke-width": 1.8, "stroke-linecap": "round" }))],
    snow: () => [cloud(-3), ...[7, 12, 17].map((x, k) => svg("circle", { cx: x, cy: 19.5 + (k % 2), r: 1.4, fill: "#8fb6cf" }))],
    fog: () => [5, 10, 15, 20].map((y, k) => svg("line", { x1: 3 + (k % 2) * 2, y1: y, x2: 21 - (k % 2) * 2, y2: y, stroke: "#9aa3a7", "stroke-width": 2, "stroke-linecap": "round" })),
    thunder: () => [cloud(-3, "#b9c0c4"), svg("path", { d: "M12 14l-3 5h3l-1 4 4-6h-3l1-3z", fill: SUN_COLOR })],
    sunset: () => [svg("path", { d: "M6 16a6 6 0 0 1 12 0z", fill: SUN_COLOR }),
      svg("line", { x1: 2, y1: 16.5, x2: 22, y2: 16.5, stroke: "#c98a3c", "stroke-width": 1.8, "stroke-linecap": "round" }),
      ...[[12, 6, 12, 8], [5.5, 9, 7, 10.5], [18.5, 9, 17, 10.5]].map(([x1, y1, x2, y2]) => svg("line", { x1, y1, x2, y2, stroke: SUN_COLOR, "stroke-width": 1.8, "stroke-linecap": "round" }))],
  };
  icon.append(...parts[kind]());
  return icon;
}

// Which icon fits a sky description, such as the weather service's "Chance Rain Showers".
function skyKind(text, isDay) {
  const t = text.toLowerCase();
  if (t.includes("thunder")) return "thunder";
  if (/snow|flurr|sleet|ice/.test(t)) return "snow";
  if (/rain|shower|drizzle/.test(t)) return "rain";
  if (/fog|haze|smoke|mist/.test(t)) return "fog";
  if (/partly|mostly sunny|mostly clear/.test(t)) return "partly";
  if (/cloud|overcast/.test(t)) return "cloud";
  return isDay ? "sun" : "moon";
}

// A thermometer filled to the temperature, from blue when cold through amber to red when hot.
const THERMO_STOPS = [[20, [79, 141, 179]], [60, [226, 168, 64]], [90, [178, 58, 38]]];
function thermometer(tempF) {
  const i = THERMO_STOPS.findIndex(([t]) => tempF < t);
  const color = i === 0 ? THERMO_STOPS[0][1] : i === -1 ? THERMO_STOPS.at(-1)[1]
    : mixColor(THERMO_STOPS[i - 1][1], THERMO_STOPS[i][1], (tempF - THERMO_STOPS[i - 1][0]) / (THERMO_STOPS[i][0] - THERMO_STOPS[i - 1][0]));
  const height = 27 * Math.min(Math.max((tempF + 10) / 110, 0.08), 1);
  const icon = svg("svg", { viewBox: "0 0 16 40", class: "stat-icon thermometer", "aria-hidden": "true" });
  icon.append(
    svg("rect", { x: 5, y: 2, width: 6, height: 30, rx: 3, fill: "#ffffff", stroke: "#8d979c", "stroke-width": 1.2 }),
    svg("rect", { x: 6.5, y: 31 - height, width: 3, height: height + 2, rx: 1.5, fill: `rgb(${color})` }),
    svg("circle", { cx: 8, cy: 33, r: 5.5, fill: `rgb(${color})`, stroke: "#8d979c", "stroke-width": 1.2 }));
  return icon;
}

function renderNow() {
  const c = peak.current;
  const hour = hourCovering(peak.forecast.hours, peak.now, (h) => h.start);
  const today = peak.days[0];
  const isDay = hour?.sun_elevation_deg != null ? hour.sun_elevation_deg > 0
    : today && Date.parse(today.sunrise) <= Date.parse(peak.now) && Date.parse(peak.now) < Date.parse(today.sunset);
  const stats = [
    [peak.kind === "water" ? "High point" : "Summit", [thermometer(c.temp_f), `${c.temp_f}°F`]],
    ["Feels like", [`${c.feels_f}°F`]],
    ["Wind", [`${c.wind_mph} mph ${c.wind_dir}`]],
    ["Sky", [weatherIcon(skyKind(c.sky, isDay), c.sky), c.sky]],
  ];
  if (hour?.uv_index != null) stats.push(["UV index", [`${Math.round(hour.uv_index)} ${uvLevel(hour.uv_index)}`]]);
  document.getElementById("now-stats").replaceChildren(
    ...stats.map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, ...value))),
  );
}

// Temperature now from the summit down to the trailhead, as rungs on a line shaded from cold to warm.
function renderBands() {
  const bands = peak.elevation_bands;
  const temps = bands.map((b) => b.temp_f);
  const low = Math.min(...temps), high = Math.max(...temps);
  document.getElementById("bands").replaceChildren(...bands.map((band) =>
    el("li", { class: "rung", style: `--warmth: ${high > low ? (band.temp_f - low) / (high - low) : 0.5}` },
      el("span", { class: "rung-dot", "aria-hidden": "true" }),
      el("span", { class: "rung-place" }, band.label, el("span", { class: "rung-elev" }, feet(band.elev_ft))),
      el("span", { class: "rung-temp" }, `${band.temp_f}°`))));
  const top = bands[0], bottom = bands.at(-1);
  document.getElementById("temps-summary").textContent = `${top.temp_f}°F up top · ${bottom.temp_f}°F at the trailhead`;
}

// The two drawers under the picture of the mountain: each opens and closes on its own, sliding.
function setUpDrawers() {
  for (const tab of document.querySelectorAll(".drawer-tab")) {
    tab.addEventListener("click", () => {
      const open = tab.getAttribute("aria-expanded") !== "true";
      tab.setAttribute("aria-expanded", String(open));
      document.getElementById(tab.getAttribute("aria-controls")).classList.toggle("open", open);
    });
  }
}

// ---------- trail reports

// New England Trail Conditions, where hikers post what they found on the trail. The site only links
// there, as its owner asked: it never reads the reports. One line under the plan points to the hike's
// reports, worded from our own forecast so it stands out when it matters most, with a second link
// asking hikers who've been up to post what they found. Visits sent there are counted, totals only.
const NETC = "https://www.newenglandtrailconditions.com/";
const NETC_POST_URL = `${NETC}nh/submitreport.php`;

// The hike's reports: its peak page, or a search for hikes without one.
function netcLink(where) {
  return where.page ? `${NETC}${where.page}`
    : `${NETC}inputsearchlist.php?${new URLSearchParams({ searchstate: "nh", searchstring: where.search })}`;
}

function countTrailReportClick(action) {
  sendCount("/v1/trail-report-clicks", { hike: peak.netc.hike, action });
}

function outbound(href, action, ...children) {
  const link = el("a", { href, target: "_blank", rel: "noopener" }, ...children);
  for (const type of ["click", "auxclick"]) link.addEventListener(type, () => countTrailReportClick(action));
  return link;
}

const GROUND_ORDER = ["DRY", "WET", "SNOW", "ICE"];

// What the line says, from the rated plan (or the typical outing before there's one): the worst
// footing we expect, or a bad rating, or nothing in particular.
function reportPrompt(result, name) {
  if (!result) return { text: `Recent hiker reports for ${name}`, warn: false };
  const worst = result.segments.reduce((w, s) => Math.max(w, GROUND_ORDER.indexOf(s.ground)), 0);
  const exposed = new Set(peak.route.segments.filter((s) => s.above_treeline).map((s) => s.id));
  const above = result.segments.some((s) => exposed.has(s.segment_id) && s.ground === GROUND_ORDER[worst]);
  if (GROUND_ORDER[worst] === "ICE") return { text: `Ice likely ${above ? "above treeline" : "on the trail"}. See if hikers found it this week`, warn: true };
  if (GROUND_ORDER[worst] === "SNOW") return { text: "Snow likely on the trail. See what hikers found this week", warn: true };
  if (["SERIOUS", "NOT_RECOMMENDED"].includes(result.level)) return { text: "Before you decide, see what hikers found up there this week", warn: true };
  if (GROUND_ORDER[worst] === "WET") return { text: "Wet, slippery footing likely. Check what hikers found this week", warn: true };
  return { text: `Recent hiker reports for ${name}`, warn: false };
}

function renderReportLine(result = null) {
  const line = document.getElementById("report-line");
  const where = peak.netc;
  line.hidden = !where;
  if (!where) return;
  const { text, warn } = reportPrompt(result, where.name);
  line.classList.toggle("warn", warn);
  line.replaceChildren(
    outbound(netcLink(where), "read", el("span", { class: "report-line-mark", "aria-hidden": "true" }, warn ? "!" : ""),
      el("span", {}, `${text} on New England Trail Conditions`), el("span", { "aria-hidden": "true" }, " →")),
    outbound(NETC_POST_URL, "post", "Hiked it lately? Post what you found"));
}

// A quiet link to the same stretch of map on AllTrails, for hikers who like its photos and reviews.
// Only the map area is passed (AllTrails' explore page takes a box, not a name); nothing is read back.
function renderAllTrailsLine() {
  const line = document.getElementById("alltrails-line");
  const path = peak.route?.path ?? [];
  line.hidden = !path.length;
  if (!path.length) return;
  const lats = path.map((p) => p[0]), lons = path.map((p) => p[1]);
  const pad = 0.01;
  const box = { b_tl_lat: Math.max(...lats) + pad, b_tl_lng: Math.min(...lons) - pad,
    b_br_lat: Math.min(...lats) - pad, b_br_lng: Math.max(...lons) + pad };
  const query = Object.entries(box).map(([k, v]) => `${k}=${v.toFixed(4)}`).join("&");
  line.replaceChildren(el("a", { href: `https://www.alltrails.com/explore?${query}`, target: "_blank", rel: "noopener" },
    "Photos and reviews of this area on AllTrails", el("span", { "aria-hidden": "true" }, " ↗")));
}

function renderTripAlerts(result) {
  renderAlerts(result.top_reasons.map((r) => ({ label: ALERT_LABELS[r.code] ?? "Heads up", text: alertText(r.message) })));
}

function renderForecast() {
  document.getElementById("forecast").replaceChildren(...peak.periods.map((p) =>
    el("li", { class: p.is_day ? "day" : "night" },
      el("h3", {}, p.name),
      weatherIcon(skyKind(p.sky, p.is_day), p.sky),
      el("span", { class: "temp" }, `${p.is_day ? "High" : "Low"} ${p.temp_f}°F`),
      el("span", { class: "sky" }, p.sky),
      el("span", {}, `Wind ${p.wind}`),
      el("span", {}, `Rain ${p.precip_pct}%`))));
}

function renderRoute() {
  const segments = peak.route.segments;
  const miles = segments.reduce((sum, s) => sum + s.length_mi, 0);
  const gain = segments.reduce((sum, s) => sum + s.gain_ft, 0);
  document.getElementById("route-summary").textContent = `${miles.toFixed(1)} mi · ${feet(gain)} climb`;
  document.getElementById("route").append(
    el("p", {}, el("strong", {}, peak.route.name)),
    el("p", { class: "route-hint" }, "Choose a section to see it on the mountain."),
    el("ol", { class: "route-sections" },
      segments.map((s, i) => {
        const button = el("button", { type: "button", class: "route-section", "aria-pressed": "false" },
          el("span", { class: "route-section-name" }, s.name), " ",
          el("span", { class: "route-level" }),
          el("span", { class: "route-section-meta" }, `${s.length_mi} mi, ${feet(s.elev_low_ft)} to ${feet(s.elev_high_ft)}` +
            `${s.facing ? `, faces ${s.facing}` : ""}${s.above_treeline ? ", exposed" : ""}${s.review ? " (estimated)" : ""}`));
        button.addEventListener("click", () => showSection(i));
        return el("li", {}, button);
      })),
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
const CLOUD_SLOTS = [70, 610, 250, 430, 160, 520, 340, 690];   // across the sky, spread out first
const CLOUD_ROWS = [38, 60, 82];   // heights a cloud may float at, all above the ridges
const CLOUD_SUN_GAP = 90;   // no cloud closer to the sun than this, across
const CLOUD_CLEARANCE = 22;   // open sky kept between a cloud and the boxes over the picture, past its 14 of drift

// The plan currently shown: its day, section times and where the summit falls.
let plan = null;
// Until the user changes the plan, the scene shows the summit right now.
// The day the slider moves through.
// Maps a (mile, feet) point onto the front ridge of the scene.
let frontRidge = null;
let sceneAt = null;   // the time and mile the picture shows, to draw it again when the page is resized
let sceneRedraw = 0;
// The boxes over the picture move as the page narrows or widens, and the clouds move to stay clear of them.
window.addEventListener("resize", () => {
  cancelAnimationFrame(sceneRedraw);
  sceneRedraw = requestAnimationFrame(() => { if (sceneAt) drawScene(...sceneAt); });
});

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
  const cover = hour.sky_cover;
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
  drawScene(plan ? plan.summitIso : nowIso());
}

// What the scene shows for a point on the route: the section, its rating,
// where and when the plan has you there, and the forecast conditions at that spot.
const SUN_TEXT = { shade: " · shaded", partial: " · partly shaded", open: " · full sun" };

// Before there's a plan, the same point with the conditions there right now.
function pointDetail(mi) {
  const i = sectionAt(plan ? plan.bounds : sectionBounds(peak.route.segments), mi);
  const level = plan?.assessments[i].level;
  const ft = elevationAt(peak.route.profile, mi);
  const iso = plan ? timeAtMile(plan.assessments, plan.bounds, mi) : nowIso();
  const conditions = conditionsAt(iso, ft);
  return [
    el("strong", { class: "detail-label" }, `${i + 1} – ${peak.route.segments[i].name}`),
    plan ? el("span", {}, el("span", { class: `badge badge-small level-${level}` }, LEVEL_LABELS[level])) : null,
    el("span", {}, `Mile ${mi.toFixed(1)} · ${feet(ft)} · ${plan ? `about ${clock(iso)}` : `now, ${clock(iso)}`}`),
    el("span", {}, conditions
      ? `${conditions.label}, ${Math.round(conditions.tempF)}°F${SUN_TEXT[peak.route.segments[i].sun] ?? ""}`
        + (peak.route.segments[i].facing ? `, faces ${peak.route.segments[i].facing}` : "")
      : "No forecast for this time"),
    plan ? null : el("span", { class: "detail-hint" }, "Fill in your plan to see each section's rating and time"),
  ].filter(Boolean);
}

// The route as a plain trail line until a plan rates it, so it can be traced from the start.
function drawRouteOutline() {
  markRouteLevels();
  document.getElementById("scene-route").replaceChildren(svg("polyline", {
    points: peak.route.profile.map((point) => frontRidge(point).map((v) => v.toFixed(1)).join(",")).join(" "),
    class: "scene-route-outline",
  }));
}

// Where the route is at a mile, and the time to show for it: the plan's time, or now without one.
function timeForMile(mi) {
  return plan ? timeAtMile(plan.assessments, plan.bounds, mi) : nowIso();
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

// Scenery colors. Each ridge takes on more of the sky's color the farther away it is (aerial
// perspective), so an overcast day greys the whole view and a clear one gives blue distance.
const RIDGE_COLORS = { far: [178, 196, 204], back: [154, 174, 176], mid: [111, 138, 120], front: [63, 90, 69], trees: [42, 66, 50],
                       water: [80, 156, 191] };
// (water takes on the sky's color too, as a reflection)
const RIDGE_HAZE = { far: 0.55, back: 0.35, mid: 0.15, front: 0, trees: 0, water: 0.3 };
const WARM_HORIZON = [250, 190, 132];   // the horizon near sunrise and sunset
const SUN_COLORS = [[251, 231, 161], [248, 172, 108]];   // midday, and low on the horizon
const DECK_TOP_PX = 46;   // a cloud deck's thickness in the scene, at least
// The front ridge is drawn to its real relief: a hike climbing this much or more fills the full
// height, and flatter walks (to a pond, along a river) are drawn lower and gentler, down to a floor.
const FULL_RELIEF_FT = 1200;
const FRONT_HEIGHT_PX = 150;
const MIN_RELIEF_SHARE = 0.18;

// A steady pseudo-random number in [0, 1) for n, so the scenery looks the same on every visit.
function seeded(n) {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function hashOf(text) {
  return [...text].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 100003, 7);
}

const rgb = (color) => `rgb(${color.join(",")})`;

// A distant range behind the hike, shaped from its name, so each hike has its own skyline.
function farRangePath(seed) {
  const points = [];
  for (let x = 0; x <= SCENE.width; x += 8) {
    const y = 172 - 46 * (0.5 + 0.28 * Math.sin(x / 97 + seed) + 0.14 * Math.sin(x / 41 + seed * 1.7)
                          + 0.08 * Math.sin(x / 17 + seed * 2.3));
    points.push(`${x},${y.toFixed(1)}`);
  }
  return `M0,${SCENE.height} L${points.join(" L")} L${SCENE.width},${SCENE.height} Z`;
}

// A ridge with a spruce fringe on its lower slopes and a bare crest, as in the Whites.
function forestedRidgePath(points, toXY) {
  const xy = points.map(toXY);
  const top = Math.min(...xy.map(([, y]) => y));
  const bottom = Math.max(...xy.map(([, y]) => y));
  const outline = [];
  for (let x = 0, k = 0; x <= SCENE.width; x += 4, k += 1) {
    const found = xy.findIndex(([px]) => px >= x);
    const j = found < 1 ? (found === 0 ? 1 : xy.length - 1) : found;
    const [x0, y0] = xy[j - 1];
    const [x1, y1] = xy[j];
    const y = y0 + (y1 - y0) * Math.min(Math.max((x - x0) / (x1 - x0 || 1), 0), 1);
    const wooded = (y - top) / (bottom - top || 1) > 0.3;
    outline.push(`${x},${(y - (wooded && k % 2 ? 2.5 + seeded(k) * 2.5 : 0)).toFixed(1)}`);
  }
  return `M0,${SCENE.height} L${outline.join(" L")} L${SCENE.width},${SCENE.height} Z`;
}

// One spruce, h tall, standing at (x, y): three tiers of boughs.
function sprucePath(x, y, h) {
  const p = (dx, dy) => `${(x + dx * h).toFixed(1)},${(y + dy * h).toFixed(1)}`;
  return `M${p(0, -1)} L${p(0.22, -0.58)} L${p(0.12, -0.58)} L${p(0.32, -0.2)} L${p(0.16, -0.2)} L${p(0.4, 0.25)}`
    + ` L${p(-0.4, 0.25)} L${p(-0.16, -0.2)} L${p(-0.32, -0.2)} L${p(-0.12, -0.58)} L${p(-0.22, -0.58)} Z`;
}

// Spruce along the front ridge where the hike is shaded, and granite where it crosses slab or
// scramble, from each section's mapped tree cover and surface.
function ridgeTexture(profile) {
  const bounds = sectionBounds(peak.route.segments);
  const totalMi = profile.at(-1)[0];
  let trees = "";
  const runs = [[]];
  for (let x = 2, k = 0; x <= SCENE.width - 2; x += 6, k += 1) {
    const mi = (x / SCENE.width) * totalMi;
    const segment = peak.route.segments[sectionAt(bounds, mi)];
    const [, y] = frontRidge([mi, elevationAt(profile, mi)]);
    if (segment.surface === "slab" || segment.surface === "scramble") {
      runs.at(-1).push([x, y]);
      continue;
    }
    if (runs.at(-1).length) runs.push([]);
    if (segment.sun === "shade" || (segment.sun === "partial" && k % 2)) {
      trees += sprucePath(x + seeded(k) * 3, y + 4, 9 + seeded(k + 99) * 7);
    }
  }
  const rock = runs.filter((run) => run.length > 1).map((run) => {
    const top = run.map(([x, y]) => `${x},${(y - 0.5).toFixed(1)}`);
    const under = run.map(([x, y], i) => `${x},${(y + 9 + seeded(i + x) * 6).toFixed(1)}`).reverse();
    const cracks = run.filter((_, i) => i % 3 === 1).map(([x, y]) => `M${x},${(y + 2).toFixed(1)} l3,7`).join(" ");
    return [svg("path", { d: `M${top.join(" L")} L${under.join(" L")} Z`, class: "scene-rock" }),
            svg("path", { d: cracks, class: "scene-crack" })];
  }).flat();
  return [svg("path", { d: trees, "data-ridge": "trees" }), ...rock];
}

// The hike's stops that aren't summits, drawn where the trail reaches them: a pond or lake just in
// front of the trail, or a waterfall dropping below it into its pool. Hikes built before stops
// were marked show a pond at each middle stop of a water hike.
function destinations(profile) {
  const stops = peak.route.waypoints ?? [];
  const marked = stops.some((w) => w.feature);
  const drawn = [];
  stops.forEach((w, i) => {
    const feature = marked ? w.feature : peak.kind === "water" && i > 0 && i < stops.length - 1 ? "water" : null;
    if (feature !== "water" && feature !== "falls") return;
    const [x, y] = frontRidge([w.mi, elevationAt(profile, w.mi)]);
    if (feature === "water") {
      drawn.push(svg("ellipse", { cx: x, cy: y + 15, rx: 74, ry: 10, class: "scene-shore" }),
                 svg("ellipse", { cx: x, cy: y + 14, rx: 70, ry: 8, "data-ridge": "water" }),
                 svg("path", { d: `M${x - 44},${y + 12} h30 M${x + 6},${y + 16} h34 M${x - 20},${y + 18} h18`, class: "scene-ripple" }));
    } else {
      const flow = [-7, -1, 5].map((dx, k) => svg("path", {
        d: `M${x + dx},${y + 1} q${k - 1},18 ${(k - 1) * 2},36`, class: "scene-falls" }));
      drawn.push(svg("path", { d: `M${x - 20},${y - 2} L${x + 17},${y - 4} L${x + 22},${y + 38} L${x - 24},${y + 40} Z`, class: "scene-rock" }),
                 ...flow,
                 svg("ellipse", { cx: x, cy: y + 41, rx: 28, ry: 5, "data-ridge": "water" }),
                 svg("path", { d: `M${x - 14},${y + 40} h9 M${x + 6},${y + 42} h10`, class: "scene-ripple" }));
    }
  });
  return drawn;
}

// A cumulus cloud centered at (x, y), about 3.3 sizes wide with a flat base.
// The sky the sign, alerts and weather boxes cover, in picture units. Clouds stay out of it, so none
// peeks out from behind a box as a stray white shape.
function coveredSky() {
  const toArt = document.getElementById("scene-svg")?.getScreenCTM()?.inverse();
  if (!toArt) return [];
  return [...document.querySelectorAll(".hero .sign, .hero .alerts, .hero .now-stats")]
    .map((box) => box.getBoundingClientRect()).filter((r) => r.width && r.height)
    .map((r) => {
      const a = new DOMPoint(r.left, r.top).matrixTransform(toArt);
      const b = new DOMPoint(r.right, r.bottom).matrixTransform(toArt);
      return { left: a.x, top: a.y, right: b.x, bottom: b.y };
    });
}

// Up to count clouds as [x, y, size], spread across the sky, clear of the sun (when it shows) and
// of every box over the picture: each tries its row, then the others.
function cloudSpots(count, sunX, sunShows) {
  const covered = coveredSky();
  const spots = [];
  CLOUD_SLOTS.forEach((x, i) => {
    if (spots.length >= count || (sunShows && Math.abs(x - sunX) <= CLOUD_SUN_GAP)) return;
    const size = 15 + seeded(i) * 7;
    const clear = (y) => covered.every((c) => x + 1.65 * size + CLOUD_CLEARANCE < c.left || x - 1.65 * size - CLOUD_CLEARANCE > c.right
      || y + 0.8 * size + CLOUD_CLEARANCE < c.top || y - 1.25 * size - CLOUD_CLEARANCE > c.bottom);
    const y = CLOUD_ROWS.map((_, k) => CLOUD_ROWS[(i + k) % CLOUD_ROWS.length]).find(clear);
    if (y !== undefined) spots.push([x, y, size]);
  });
  return spots;
}

function cumulus(x, y, size, fill) {
  const cloud = svg("g", { class: "cloud", fill, opacity: 0.9 });
  for (const [dx, dy, r] of [[-1.1, 0.25, 0.55], [-0.45, -0.2, 0.75], [0.35, -0.35, 0.9], [1.05, 0.15, 0.6]]) {
    cloud.append(svg("circle", { cx: x + dx * size, cy: y + dy * size, r: r * size }));
  }
  cloud.append(svg("rect", { x: x - 1.65 * size, y: y + 0.15 * size, width: 3.3 * size, height: 0.65 * size, rx: 0.3 * size }));
  return cloud;
}

// A grey sheet of cloud along the top of an overcast sky.
function overcastSheet(fill) {
  const sheet = svg("g", { fill, opacity: 0.6 });
  sheet.append(...Array.from({ length: 12 }, (_, k) => svg("ellipse", { cx: k * 66, cy: 8 + seeded(k + 20) * 14, rx: 64, ry: 30 })));
  return sheet;
}

// When the forecast puts the summit in cloud at iso, a cloud deck from the estimated cloud base
// up over the summit (the same test as the hidden-mountain line on the sign).
function cloudDeck(iso, fill) {
  const hour = hourCovering(peak.forecast.hours, iso, (h) => h.start);
  if (!hour || !inCloud(hour, peak.peak.elevation_ft)) return [];
  const baseFt = hour.visibility_mi < FOG_BELOW_MI ? -Infinity
    : hour.ref_elev_ft + Math.max(0, hour.temp_f - hour.dewpoint_f) * CLOUD_BASE_FT_PER_F;
  const base = Math.min(frontRidge([0, baseFt])[1], SCENE.height - 10);
  const summitY = Math.min(...peak.route.profile.map((point) => frontRidge(point)[1]));
  const top = Math.min(base - DECK_TOP_PX, summitY - 22);
  const deck = svg("g", { class: "scene-deck", fill, opacity: 0.86 });
  deck.append(svg("rect", { x: -20, y: top + 12, width: SCENE.width + 40, height: Math.max(base - top - 18, 0) }));
  for (let x = -20, k = 0; x <= SCENE.width + 20; x += 46, k += 1) {
    deck.append(svg("ellipse", { cx: x, cy: top + 14 + seeded(k) * 8, rx: 40 + seeded(k + 7) * 14, ry: 14 + seeded(k + 3) * 6 }),
                svg("ellipse", { cx: x + 23, cy: base - 8 + seeded(k + 5) * 4, rx: 36, ry: 9 }));
  }
  return [deck];
}

function buildScene() {
  const profile = peak.route.profile;
  const totalMi = profile.at(-1)[0];
  const mirrored = profile.map(([mi, ft]) => [totalMi - mi, ft]).reverse();
  const smooth = profile.map(([mi], i) => {
    const near = profile.slice(Math.max(i - 6, 0), i + 7);
    return [mi, near.reduce((sum, [, ft]) => sum + ft, 0) / near.length];
  });
  const fts = profile.map(([, ft]) => ft);
  const relief = Math.min(1, Math.max(MIN_RELIEF_SHARE, (Math.max(...fts) - Math.min(...fts)) / FULL_RELIEF_FT));
  const height = FRONT_HEIGHT_PX * relief;
  frontRidge = ridgeMapper(profile, 290 - (FRONT_HEIGHT_PX - height) * 0.55, height);
  // the ridges behind, shaped from the same profile, flatten with it (but less: hills remain around)
  const art = svg("svg", { viewBox: `0 0 ${SCENE.width} ${SCENE.height}`, preserveAspectRatio: "xMidYMax meet",
                           role: "img", id: "scene-svg" });
  // The sky's gradient reaches its horizon color behind the far ridges.
  const group = (tag, attrs, children) => {
    const node = svg(tag, attrs);
    node.append(...children);
    return node;
  };
  const gradient = (id, stops, attrs = { x1: 0, y1: 0, x2: 0, y2: 1 }) => group("linearGradient", { id, ...attrs },
    stops.map(([offset, cls]) => svg("stop", { offset, class: cls })));
  const glow = group("radialGradient", { id: "sun-glow" }, [
    svg("stop", { offset: 0, "stop-color": "#fff2c4", "stop-opacity": 0.75 }),
    svg("stop", { offset: 1, "stop-color": "#fff2c4", "stop-opacity": 0 })]);
  const stars = Array.from({ length: 36 }, (_, k) => svg("circle", {
    cx: (seeded(k) * SCENE.width).toFixed(1), cy: (seeded(k + 50) * 100).toFixed(1), r: 0.6 + seeded(k + 90) * 0.9 }));
  art.append(
    group("defs", {}, [gradient("sky-grad", [[0, "sky-top"], [1, "sky-horizon"]], { x1: 0, y1: 0, x2: 0, y2: 0.45 }),
      gradient("haze-grad", [[0, "haze-clear"], [1, "haze-thick"]]), glow,
      // light on the upper slopes, shadow toward the valley, over the front ridge
      group("linearGradient", { id: "slope-shade", x1: 0, y1: 0, x2: 0, y2: 1 }, [
        svg("stop", { offset: 0, "stop-color": "#ffffff", "stop-opacity": 0.1 }),
        svg("stop", { offset: 1, "stop-color": "#0c1a12", "stop-opacity": 0.3 })])]),
    svg("rect", { id: "scene-sky", width: SCENE.width, height: SCENE.height, fill: "url(#sky-grad)" }),
    svg("circle", { id: "scene-glow", r: 62, fill: "url(#sun-glow)" }),
    svg("circle", { id: "scene-sun", r: 16, fill: rgb(SUN_COLORS[0]) }),
    svg("g", { id: "scene-clouds" }),
    svg("path", { d: farRangePath(hashOf(peak.peak.name) % 628 / 100), "data-ridge": "far" }),
    svg("path", { d: ridgePath(smooth, ridgeMapper(smooth, 190, 70 * (0.5 + 0.5 * relief))), "data-ridge": "back" }),
    svg("rect", { y: 110, width: SCENE.width, height: SCENE.height - 110, fill: "url(#haze-grad)" }),
    svg("path", { d: forestedRidgePath(mirrored, ridgeMapper(mirrored, 235, 80 * (0.45 + 0.55 * relief))), "data-ridge": "mid" }),
    svg("path", { d: ridgePath(profile, frontRidge), "data-ridge": "front" }),
    svg("path", { d: ridgePath(profile, frontRidge), fill: "url(#slope-shade)" }),
    ...ridgeTexture(profile),
    ...destinations(profile),
    svg("g", { id: "scene-deck" }),
    svg("g", { id: "scene-focus" }),   // under the route line, so the section's own color shows
    svg("g", { id: "scene-route" }),
    svg("circle", { id: "scene-hiker-halo", r: 11, fill: "#ffffff", opacity: 0 }),
    svg("circle", { id: "scene-hiker", r: 6, fill: "#ffffff", stroke: "#1f2b24", "stroke-width": 2.5, opacity: 0 }),
    svg("rect", { id: "scene-fog", width: SCENE.width, height: SCENE.height, fill: "#e9ecea", opacity: 0 }),
    svg("g", { id: "scene-precip", "data-kind": "" }),
    svg("rect", { id: "scene-night", width: SCENE.width, height: SCENE.height, fill: "#1d2440", opacity: 0 }),
    // over the night shade, so they shine; they sit high enough to stay above every ridge
    group("g", { id: "scene-stars", fill: "#ffffff", opacity: 0 }, stars));
  document.getElementById("scene-art").replaceChildren(art);
  if (!plan) drawRouteOutline();
  // The slider walks the route from start (0%) to finish (100%) by distance, so its middle is
  // the middle of the map; the clock follows the plan's timing, across midnight if need be.
  document.getElementById("scene-time").addEventListener("input", (event) => {
    const mi = (Number(event.target.value) / 100) * totalMi;
    drawScene(timeForMile(mi), mi);
  });

  // Moving along the ridge pops out the details of the nearest point on the route.
  const tip = document.getElementById("scene-tip");
  const show = (event) => {
    const box = art.getBoundingClientRect();
    focusSection(null);
    showPointAt(Math.min(Math.max(((event.clientX - box.left) / box.width) * totalMi, 0), totalMi));
  };
  const hide = () => {
    tip.hidden = true;
    focusSection(null);
    showDefaultScene();
  };
  art.addEventListener("pointermove", show);
  art.addEventListener("pointerdown", show);
  // A mouse leaving the picture closes the details. A finger "leaves" as soon as it lifts, so on a
  // touch screen they stay up until you tap somewhere else.
  art.addEventListener("pointerleave", (event) => { if (event.pointerType !== "touch") hide(); });
  document.addEventListener("pointerdown", (event) => { if (!tip.hidden && !art.contains(event.target)) hide(); });
}

// The scene at a mile on the route, with its details in a popup at that point on the ridge.
function showPointAt(mi) {
  const art = document.getElementById("scene-svg");
  const tip = document.getElementById("scene-tip");
  drawScene(timeForMile(mi), mi);
  tip.replaceChildren(...pointDetail(mi));
  tip.hidden = false;
  const box = art.getBoundingClientRect();
  const scene = tip.parentElement.getBoundingClientRect();
  const scale = box.width / SCENE.width;
  const [x, y] = frontRidge([mi, elevationAt(peak.route.profile, mi)]);
  const top = box.top - scene.top + y * scale;
  const half = tip.offsetWidth / 2;
  tip.style.left = `${Math.min(Math.max(box.left - scene.left + x * scale, half + 8), scene.width - half - 8)}px`;
  tip.style.top = `${top}px`;
  // above the point, clear of the ridge you're tracing, unless that would run under the blaze bar
  const ceiling = document.getElementById("blazes").getBoundingClientRect().bottom;
  tip.classList.toggle("below", scene.top + top - tip.offsetHeight - 20 < ceiling);
}

// Lights up one section of the route on the picture (or none), and marks it in the Route drawer.
function focusSection(i) {
  const glow = document.getElementById("scene-focus");
  if (!glow) return;
  const b = i === null ? null : sectionBounds(peak.route.segments)[i];
  glow.replaceChildren(...(b ? [svg("polyline", {
    points: peak.route.profile.filter(([mi]) => mi >= b.start - 1e-6 && mi <= b.end + 1e-6)
      .map((point) => frontRidge(point).map((v) => v.toFixed(1)).join(",")).join(" "),
    class: "scene-focus-line",
  })] : []));
  document.querySelectorAll(".route-section").forEach((button, k) => button.setAttribute("aria-pressed", String(k === i)));
}

// Choosing a section in the Route drawer shows it on the picture: lit up, with the hiker at its
// middle and the details there (its rating and time once there's a plan).
function showSection(i) {
  const b = sectionBounds(peak.route.segments)[i];
  const scene = document.querySelector(".scene");
  const bar = document.getElementById("blazes").getBoundingClientRect().bottom;
  if (scene.getBoundingClientRect().top < bar) scene.scrollIntoView({ block: "center" });
  focusSection(i);
  showPointAt((b.start + b.end) / 2);
}

// Each section in the Route drawer carries its rating once there's a plan.
function markRouteLevels() {
  document.querySelectorAll(".route-section").forEach((button, i) => {
    const level = plan?.assessments[i]?.level;
    button.querySelector(".route-level").replaceChildren(...(level ? [badge(level)] : []));
    button.dataset.level = level ?? "";
  });
}

// Mile the plan reaches at a time, or null before the start, after the finish or with no plan yet.
function mileAtTime(iso) {
  if (!plan) return null;
  const t = Date.parse(iso);
  const i = plan.assessments.findIndex((a) => Date.parse(a.enter) <= t && t <= Date.parse(a.exit));
  if (i === -1) return null;
  const a = plan.assessments[i];
  const share = (t - Date.parse(a.enter)) / (Date.parse(a.exit) - Date.parse(a.enter));
  return plan.bounds[i].start + share * (plan.bounds[i].end - plan.bounds[i].start);
}

// The route along the front ridge, each section in its rating color.
function drawRoute() {
  markRouteLevels();
  const profile = peak.route.profile;
  document.getElementById("scene-route").replaceChildren(...plan.bounds.map((b, i) => svg("polyline", {
    points: profile.filter(([mi]) => mi >= b.start - 1e-6 && mi <= b.end + 1e-6)
      .map((point) => frontRidge(point).map((v) => v.toFixed(1)).join(",")).join(" "),
    fill: "none", stroke: LEVEL_STROKES[plan.assessments[i].level],
    "stroke-width": 4, "stroke-linejoin": "round", "stroke-linecap": "round",
  })));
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
  sceneAt = [iso, mi];
  const onTrail = mi !== null;
  const elevFt = onTrail ? elevationAt(peak.route.profile, mi) : peak.peak.elevation_ft;
  const conditions = conditionsAt(iso, elevFt);
  const sceneDay = dayOf(iso);
  const t = Date.parse(iso);
  const rise = Date.parse(sceneDay.sunrise);
  const share = (t - rise) / (Date.parse(sceneDay.sunset) - rise);
  const cover = conditions ? conditions.cover : 0.5;
  const daylight = share > 0 && share < 1;

  // The sky darkens overhead and pales (or warms, near sunrise and sunset) toward the horizon. The
  // whole ridge always fits the width; the sky's top color also fills the space above it.
  const sky = mixColor(skyColor(share), CLOUD_GREY, cover * 0.85);
  const warmth = daylight ? Math.max(0, 1 - Math.min(share, 1 - share) / 0.15) * (1 - cover) : 0;
  const zenith = daylight ? mixColor(sky, [92, 136, 196], 0.3 + warmth * 0.35) : mixColor(sky, [24, 30, 60], 0.4);
  const horizon = mixColor(mixColor(sky, [255, 255, 255], 0.3), WARM_HORIZON, warmth * 0.75);
  const svgRoot = document.getElementById("scene-svg");
  svgRoot.querySelectorAll(".sky-top").forEach((s) => s.setAttribute("stop-color", rgb(zenith)));
  svgRoot.querySelectorAll(".sky-horizon").forEach((s) => s.setAttribute("stop-color", rgb(horizon)));
  svgRoot.querySelectorAll(".haze-clear, .haze-thick").forEach((s) => {
    s.setAttribute("stop-color", rgb(horizon));
    s.setAttribute("stop-opacity", s.classList.contains("haze-thick") ? 0.3 + cover * 0.2 : 0);
  });
  svgRoot.querySelectorAll("[data-ridge]").forEach((ridge) => {
    const name = ridge.dataset.ridge;
    ridge.setAttribute("fill", rgb(mixColor(RIDGE_COLORS[name], horizon, RIDGE_HAZE[name] * (1 + cover * 0.3))));
  });
  const sun = document.getElementById("scene-sun");
  const glow = document.getElementById("scene-glow");
  const sunX = 40 + share * (SCENE.width - 80);
  const sunY = 200 - Math.sin(Math.PI * share) * 160;
  const sunShows = daylight && cover < 0.7 && !conditions?.precip && !conditions?.fog;
  for (const disc of [sun, glow]) {
    disc.setAttribute("cx", sunX);
    disc.setAttribute("cy", sunY);
    disc.setAttribute("opacity", sunShows ? 1 : 0);
  }
  sun.setAttribute("fill", rgb(mixColor(...SUN_COLORS, Math.max(0, 1 - Math.sin(Math.PI * share) * 2.5))));
  const night = daylight ? 0 : Math.min(1, Math.abs(share < 0 ? share : share - 1) * 8);
  document.getElementById("scene-stars").setAttribute("opacity", (night * (1 - cover) * 0.9).toFixed(2));
  // A few clouds hint at the cloud cover, kept clear of the sun so it stays in view; an overcast
  // sky adds a grey sheet up high.
  const cloudColor = mixColor(cover > 0.6 ? [213, 218, 221] : [247, 248, 248], WARM_HORIZON, warmth * 0.45);
  const cloudFill = rgb(cloudColor);
  // Above the picture (on narrow screens), the color at its top edge: the sky, or the overcast sheet.
  document.querySelector(".scene").style.background = rgb(cover >= 0.85 ? mixColor(zenith, cloudColor, 0.6) : zenith);
  document.getElementById("scene-clouds").replaceChildren(
    ...(cover >= 0.85 ? [overcastSheet(cloudFill)] : []),
    ...cloudSpots(Math.round(cover * CLOUD_SLOTS.length / 2), sunX, sunShows).map(([x, y, size]) => cumulus(x, y, size, cloudFill)));
  document.getElementById("scene-deck").replaceChildren(...cloudDeck(iso, rgb(mixColor([236, 239, 240], CLOUD_GREY, cover * 0.4))));
  document.getElementById("scene-fog").setAttribute("opacity", conditions?.fog ? 0.62 : 0);
  setPrecip(conditions?.precip === "snow" ? "snow" : conditions?.precip ? "rain" : "");
  document.getElementById("scene-night").setAttribute("opacity", daylight ? 0 : Math.min(0.5, Math.abs(share < 0 ? share : share - 1) * 6));

  const hiker = document.getElementById("scene-hiker");
  const halo = document.getElementById("scene-hiker-halo");
  hiker.setAttribute("opacity", onTrail ? 1 : 0);
  halo.setAttribute("opacity", onTrail ? 0.4 : 0);
  if (onTrail) {
    const [x, y] = frontRidge([mi, elevFt]);
    for (const dot of [hiker, halo]) {
      dot.setAttribute("cx", x);
      dot.setAttribute("cy", y);
    }
  }

  const top = peak.kind === "water" ? "high point" : "summit";
  const where = onTrail
    ? (plan && iso === plan.summitIso ? `At the ${top} around ${clock(iso)}`
      : `Mile ${mi.toFixed(1)}, ${feet(elevFt)}, ${plan ? "around" : "now,"} ${clock(iso)}`)
    : iso === nowIso() ? `At the ${top} now, ${clock(iso)}` : `At the ${top} at ${clock(iso)}`;
  const text = conditions
    ? `${where}: ${conditions.label}, ${Math.round(conditions.tempF)}°F`
    : `No forecast for ${clock(iso)}`;
  const caption = document.getElementById("scene-caption");
  caption.replaceChildren(...(conditions ? [weatherIcon(skyKind(conditions.label, daylight), conditions.label)] : []), text);
  caption.hidden = false;
  document.getElementById("scene-svg").setAttribute("aria-label", `${peak.peak.name} ridgeline. ${text}.`);
  const progress = onTrail ? Math.round((mi / peak.route.profile.at(-1)[0]) * 100) : 0;
  document.getElementById("scene-time").value = progress;
  document.getElementById("scene-time-out").textContent = onTrail ? `${progress}% · ${clock(iso)}` : `Now · ${clock(iso)}`;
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

// ---------- heat first aid

// Shown when the hiker says heat affects them more, or heat stress is forecast on the route.
function renderHeatAid(result) {
  const forecast = result.segments.some((s) => s.hazards.some((h) => h.code === "HEAT"));
  document.getElementById("heat-aid").hidden = !(document.getElementById("plan-form").elements.heat.checked || forecast);
}

// ---------- daylight

// When you'd be back and how that sits with sunset, right under the plan: an icon and a sentence.
// The answer at the top of the page: the plan's rating and when you'd be back, then a strip of the
// day from sunrise to sunset with your hike laid on it, all in a band edged in the rating's color.
// The plan itself sits under it as a sentence.
function renderVerdict(result, day) {
  const start = Date.parse(result.segments[0].enter);
  const finish = Date.parse(result.est_finish);
  const sunrise = Date.parse(day.sunrise);
  const sunset = Date.parse(day.sunset);
  const latest = Date.parse(result.latest_start);
  let kind, note;
  if (finish > sunset) {
    kind = "moon";
    note = latest < Date.parse(peak.now)
      ? "That's after dark, and it's too late today for a daylight finish; a morning start works better."
      : `That's after dark. Start by ${clock(result.latest_start)} to finish with an hour of daylight to spare, or pick a shorter hike.`;
  } else if (start > latest) {
    kind = "sunset";
    note = `That's close to sunset. Starting by ${clock(result.latest_start)} leaves an hour to spare.`;
  } else {
    const spare = Math.round((sunset - finish) / 60000);
    kind = "sun";
    note = `${Math.floor(spare / 60)} h ${spare % 60} min of daylight to spare.`;
  }
  const band = document.getElementById("verdict");
  band.dataset.level = result.level;
  band.dataset.light = kind;
  document.getElementById("verdict-head").replaceChildren(
    el("div", { class: "verdict-stat" },
      el("span", { class: "verdict-label" }, "Your plan"),
      badge(result.level, true)),
    el("div", { class: "verdict-stat verdict-back" },
      el("span", { class: "verdict-label" }, "Back by"),
      el("span", { class: "verdict-time" }, weatherIcon(kind, { sun: "Daylight", sunset: "Near sunset", moon: "After dark" }[kind]),
        clock(result.est_finish)),
      el("span", { class: "verdict-length" }, `A ${duration(finish - start)} hike, starting ${clock(result.segments[0].enter)}`),
      el("span", { class: "verdict-spare" }, note)),
    daylightStrip(start, finish, sunrise, sunset),
    el("div", { class: "verdict-notes" }, avalancheNote(result), winterNote(result), turnaround(finish, day), ankleWarning()),
    realityCheck(),
    nearbyHikes());
}

// What the hike asks of you, in plain terms, for anyone who thinks "it's only a 4,000-footer": the
// climb as flights of stairs, how much of it is on rock, and its steepest mile.
const FEET_PER_STORY = 10;
const ROCK = new Set(["slab", "scramble"]);

function routeFacts() {
  const segments = peak.route.segments;
  const profile = peak.route.profile;
  let steepest = 0;
  for (let i = 0, j = 0; i < profile.length; i += 1) {   // the biggest rise or drop over any mile
    while (j < profile.length - 1 && profile[j][0] - profile[i][0] < 1) j += 1;
    if (profile[j][0] - profile[i][0] >= 1) steepest = Math.max(steepest, Math.abs(profile[j][1] - profile[i][1]));
  }
  return {
    climb: segments.reduce((sum, s) => sum + s.gain_ft, 0),
    rock: segments.filter((s) => ROCK.has(s.surface)).reduce((sum, s) => sum + s.length_mi, 0),
    steepest,
  };
}

function realityCheck() {
  const { climb, rock, steepest } = routeFacts();
  const stories = Math.round(climb / FEET_PER_STORY / 10) * 10;
  const fact = (value, label) => el("div", { class: "reality-fact" },
    el("span", { class: "reality-value" }, value), el("span", { class: "reality-label" }, label));
  return el("div", { class: "reality" },
    el("p", { class: "reality-title" }, "How hard it really is"),
    el("div", { class: "reality-facts" },
      fact(`${feet(climb)} up`, stories >= 10 ? `like climbing the stairs of a ${stories}-story building` : "a gentle climb"),
      fact(rock >= 0.1 ? `${rock.toFixed(1)} mi on rock` : "Mostly dirt trail",
        rock >= 0.1 ? "open slabs, ledges and scrambles, slower and harder on the legs" : "roots and rocks, but little open ledge"),
      ...(steepest >= 300 ? [fact(feet(steepest), "up or down in its steepest mile")] : [])),
    el("p", { class: "reality-note" },
      "The way down is often the hardest part: tired legs on steep rock are where most falls and twisted ankles happen. "
      + "If you're feeling tired, slow down and take a break. Life's short, so stop and enjoy the view."));
}

// ---------- not feeling it? hikes nearby

// The other built hikes within a short drive, sorted against this one by AMC book time (30 minutes a
// mile plus 30 minutes per 1,000 ft of climbing) with half an hour more for each mile on rock. One can
// be kept as a backup, which goes in the plan left with someone and the hike saved for the trail.
const NEARBY_MAX_MIN = 35;
const NEARBY_PER_GROUP = 2;
const SAME_TRAILHEAD_MI = 0.3;
const EASIER_BELOW = 0.75;   // book time as a share of this hike's
const BIGGER_ABOVE = 1.33;
const BACKUPS_KEY = "backup-hikes";   // { hike id: the id of its backup }

function straightMiles([lat1, lon1], [lat2, lon2]) {
  const rad = Math.PI / 180;
  const h = Math.sin((lat2 - lat1) * rad / 2) ** 2
    + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin((lon2 - lon1) * rad / 2) ** 2;
  return 2 * 3958.8 * Math.asin(Math.sqrt(h));
}

// The straight line plus 30% for winding roads, at 35 mph, to the nearest 5 minutes, as for food picks.
function nearbyDriveMin(miles) {
  return miles < SAME_TRAILHEAD_MI ? 0 : Math.max(5, 5 * Math.round(miles * 1.3 / 35 * 60 / 5));
}

function bookHours(hike) {
  return hike.miles / 2 + hike.climb_ft / 2000 + hike.rock_mi / 2;
}

function readBackups() {
  try { return JSON.parse(localStorage.getItem(BACKUPS_KEY) ?? "{}"); } catch { return {}; }
}

// This hike's backup, if it was kept and is still built.
function backupHike() {
  const id = readBackups()[peak.id];
  return allHikes.find((h) => h.id === id && h.trailhead) ?? null;
}

function keepBackup(id) {
  const backups = readBackups();
  if (id) backups[peak.id] = id;
  else delete backups[peak.id];
  try { localStorage.setItem(BACKUPS_KEY, JSON.stringify(backups)); } catch { /* storage is off */ }
}

function nearbyGroups() {
  const here = allHikes.find((h) => h.id === peak.id);
  if (!here?.trailhead) return [];
  const hours = bookHours(here);
  const near = allHikes
    .filter((h) => h.id !== here.id && h.trailhead)
    .map((h) => ({ ...h, drive_min: nearbyDriveMin(straightMiles(here.trailhead, h.trailhead)), ratio: bookHours(h) / hours }))
    .filter((h) => h.drive_min <= NEARBY_MAX_MIN)
    .sort((a, b) => a.drive_min - b.drive_min || a.ratio - b.ratio);
  return [
    ["Easier", near.filter((h) => h.ratio < EASIER_BELOW)],
    ["Similar", near.filter((h) => h.ratio >= EASIER_BELOW && h.ratio <= BIGGER_ABOVE)],
    ["Bigger day", near.filter((h) => h.ratio > BIGGER_ABOVE)],
  ].map(([label, hikes]) => [label, hikes.slice(0, NEARBY_PER_GROUP)]).filter(([, hikes]) => hikes.length);
}

function nearbyHikes() {
  const groups = nearbyGroups();
  if (!groups.length) return null;
  const box = el("div", { class: "nearby" });
  const draw = () => {
    const kept = backupHike()?.id;
    const row = (h) => {
      const keep = el("button", { type: "button", class: `nearby-keep${h.id === kept ? " kept" : ""}`, "aria-pressed": String(h.id === kept) },
        h.id === kept ? "Backup saved" : "Keep as my backup");
      keep.addEventListener("click", () => { keepBackup(h.id === kept ? null : h.id); draw(); });
      return el("li", { class: "nearby-hike" },
        el("div", { class: "nearby-about" },
          el("strong", {}, h.name),
          h.drive_min === 0 ? el("span", { class: "nearby-tag" }, "same trailhead") : null,
          el("span", { class: "nearby-facts" }, [`${h.miles.toFixed(1)} mi`, `${feet(h.climb_ft)} up`,
            h.rock_mi >= 0.1 ? `${h.rock_mi.toFixed(1)} mi on rock` : "mostly dirt trail",
            h.drive_min ? `about ${h.drive_min} min away` : null].filter(Boolean).join(" · "))),
        el("a", { class: "nearby-switch", href: `?hike=${encodeURIComponent(h.id)}` }, "Switch to this hike"),
        keep);
    };
    box.replaceChildren(
      el("p", { class: "reality-title" }, "Not feeling it? Try one nearby"),
      el("p", { class: "nearby-intro" }, `Our other hikes within about ${NEARBY_MAX_MIN} minutes' drive, compared with this one. `
        + "Keep one as your backup and it goes in the plan you leave with someone."),
      ...groups.map(([label, hikes]) => el("div", { class: "nearby-group" },
        el("p", { class: "nearby-label" }, label), el("ul", {}, hikes.map(row)))));
  };
  draw();
  return box;
}

// Low-cut shoes on a hike with rock or steep ground: most twisted ankles happen on the way down.
function ankleWarning() {
  if (document.getElementById("plan-form").elements.ankle.value !== "low") return null;
  const { rock, steepest } = routeFacts();
  if (rock < 0.1 && steepest < 700) return null;
  return el("p", { class: "verdict-ankle" },
    el("strong", {}, "Ankle support: "),
    "on these trails, search and rescue officers see most ankle injuries on the way down, when hikers are tired, "
    + "and almost always in low-cut shoes. Boots that come up over the ankle are the safer pick.");
}

// On a summit hike, the latest time to leave the top and still be down by sunset at the plan's pace:
// the turnaround time to leave with someone, and to keep to on the mountain.
function turnaround(finish, day) {
  if (peak.kind !== "summit" || !plan) return null;
  const descentMin = Math.round((finish - Date.parse(plan.summitIso)) / 60000);
  if (descentMin <= 0) return null;
  return el("p", { class: "verdict-turnaround" },
    el("strong", {}, "Turnaround: "), `leave the summit by ${clock(addMinutes(day.sunset, -descentMin))} to be down by sunset, `
      + `and if you're not there by then, turn back anyway. The way down takes about ${duration(descentMin * 60000)}.`);
}

// Snow and ice: how far down the snow reaches and how deep it is up high, from the weather models'
// snow depth, and what to wear on your feet for what the rating expects on the route.
const TRACTION_WORDS = { snowshoes: "snowshoes", microspikes: "microspikes", crampons: "crampons for the icy open rock" };

// Routes through avalanche terrain, from November through May: always shown, first, with the forecast.
const AVALANCHE_FORECAST = "https://www.mountwashingtonavalanchecenter.org/";
function avalancheNote(result) {
  if (!result.route_hazards.some((h) => h.code === "AVALANCHE")) return null;
  return el("p", { class: "verdict-avalanche" }, el("strong", {}, "Avalanche terrain: "),
    "this route crosses slopes that can slide. Read today's ",
    el("a", { href: AVALANCHE_FORECAST }, "Mount Washington Avalanche Center forecast"),
    " before you go. Without avalanche training and gear, pick a route that stays out of the ravines.");
}

function winterNote(result) {
  const need = result.traction_needed ?? [];
  const { snow_on_ground_above_ft: line, snow_depth_in: depth } = peak.history ?? {};
  const snowy = line != null;
  if (!need.length && !snowy) return null;
  const words = need.map((t) => TRACTION_WORDS[t]);
  const trailhead = peak.route.profile[0][1];
  const where = line <= trailhead ? "from the trailhead up" : `from about ${feet(Math.round(line / 100) * 100)} up`;
  const open = peak.route.segments.some((s) => s.above_treeline);
  const parts = [snowy ? `Snow on the ground ${where}${depth ? `, about ${depth} in deep in the woods up high` : ""}.` : "Snow or ice likely on the way."];
  if (snowy && open) parts.push("Above treeline the wind scours and packs it, so expect ice, hard crust and drifts.");
  const shadedNorth = result.segments.some((a, i) => a.ground && a.ground !== "DRY" && a.ground !== "WET"
    && peak.route.segments[i].facing === "north");
  if (shadedNorth) parts.push("Expect the most ice on the north-facing stretches, which the winter sun barely reaches.");
  if (words.length) parts.push(`Bring ${words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words.at(-1)}` : words[0]}.`);
  if (snowy) parts.push("The depth is a weather-model estimate, so check recent trail reports too.");
  return el("p", { class: "verdict-winter" }, el("strong", {}, "Snow and ice: "), parts.join(" "));
}

// A length of time as "2 h 35 min", "3 h" or "45 min", to the nearest 5 minutes.
function duration(ms) {
  const minutes = Math.max(5, Math.round(ms / 300000) * 5);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}

const MISSING_WORDS = { activity: "activity", day: "day", time: "start time", half: "AM or PM", pace: "pace", tread: "shoes",
  ankle: "ankle support", traction: "traction" };

// Until every part of the plan is filled in, the band asks for what's missing and rates nothing, and
// the parts of the page that depend on the plan wait too.
function renderPending(form, missing) {
  ++tripSeq;   // an answer still on its way is for a plan that's no longer complete
  const band = document.getElementById("verdict");
  delete band.dataset.level;
  delete band.dataset.light;
  const day = peak.days.find((d) => d.date === form.elements.day.value) ?? peak.days[0];
  const list = missing.map((key) => MISSING_WORDS[key]);
  const words = list.length > 1 ? `${list.slice(0, -1).join(", ")} and ${list.at(-1)}` : list[0];
  document.getElementById("verdict-head").replaceChildren(
    el("div", { class: "verdict-stat" },
      el("span", { class: "verdict-label" }, "Your plan"),
      el("span", { class: "badge badge-large badge-pending" }, "Not rated yet")),
    el("div", { class: "verdict-stat verdict-back" },
      el("span", { class: "verdict-label" }, "Back by"),
      el("span", { class: "verdict-time verdict-empty" }, "--:--"),
      el("span", { class: "verdict-spare" }, `Add your ${words} to see your rating.`)),
    daylightStrip(null, null, Date.parse(day.sunrise), Date.parse(day.sunset)));
  clearPlanViews();
}

function clearPlanViews() {
  plan = null;
  renderAlerts([]);
  drawRouteOutline();
  drawScene(nowIso());
  document.querySelector(".water").hidden = true;
  document.getElementById("heat-aid").hidden = true;
  document.getElementById("plan-note").textContent = "";
  document.getElementById("scene-note").textContent = "Fill in your plan above and the route takes on the colors of how each section rates.";
  lastFinish = null;
  renderPlanB(null);
  renderReportLine();
  sharePlan = null;
  lastRated = null;
  document.getElementById("share-row").hidden = true;
  renderFood(null);
  renderBeer(null);
  renderSwims();
}

// The day as a strip: night at either end, daylight between sunrise and sunset, and the hike on top,
// so a finish that runs past sunset shows at a glance.
function daylightStrip(start, finish, sunrise, sunset) {
  const hike = start !== null;
  const from = Math.min(hike ? start : sunrise, sunrise) - 3600000;
  const to = Math.max(hike ? finish : sunset, sunset) + 3600000;
  const at = (t) => `${(100 * (t - from)) / (to - from)}%`;
  const width = (a, b) => `${(100 * (b - a)) / (to - from)}%`;
  const daylight = `daylight is ${clock(isoAt(sunrise))} to ${clock(isoAt(sunset))}`;
  return el("div", { class: "daylight", role: "img",
      "aria-label": hike ? `Your hike runs ${clock(isoAt(start))} to ${clock(isoAt(finish))}; ${daylight}.` : `On this day, ${daylight}.` },
    el("div", { class: "daylight-track" },
      el("span", { class: "daylight-day", style: `left:${at(sunrise)};width:${width(sunrise, sunset)}` }),
      hike ? el("span", { class: "daylight-hike", style: `left:${at(start)};width:${width(start, finish)}` }) : null),
    el("div", { class: "daylight-labels", "aria-hidden": "true" },
      el("span", { style: `left:${at(sunrise)}` }, `Sunrise ${clock(isoAt(sunrise))}`),
      el("span", { style: `left:${at(sunset)}` }, `Sunset ${clock(isoAt(sunset))}`)));
}

// A time in milliseconds as an ISO string in the page's own UTC offset, so clock() reads trail time.
function isoAt(ms) {
  const offset = peak.now.slice(-6);
  const minutes = (offset[0] === "-" ? -1 : 1) * (Number(offset.slice(1, 3)) * 60 + Number(offset.slice(4, 6)));
  return `${new Date(ms + minutes * 60000).toISOString().slice(0, 19)}${offset}`;
}

// Sizes each part of the plan sentence to the words in it (or its hint while empty).
const measure = document.createElement("canvas").getContext("2d");
function fitChoice(input) {
  const style = getComputedStyle(input);
  measure.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
  input.style.width = `${Math.ceil(measure.measureText(input.value || input.placeholder).width + padding + 4)}px`;
}

function fitPlanChoices() {
  for (const input of document.querySelectorAll(".plan-sentence .choice")) fitChoice(input);
}

// ---------- water

const WATER_DEFAULT_NOTE = "Hover over or tap a bottle to see when you'd finish it.";

// One drawn bottle, filled to the share of it you'll drink (0 to 1).
function bottleArt(fill, index) {
  const shape = "M12 8H24V14L29 20V82A6 6 0 0 1 23 88H13A6 6 0 0 1 7 82V20L12 14Z";
  const clipId = `bottle-water-${index}`;
  const art = svg("svg", { viewBox: "0 0 36 92", class: "bottle-art", "aria-hidden": "true" });
  const defs = svg("defs");
  const clip = svg("clipPath", { id: clipId });
  clip.append(svg("path", { d: shape }));
  defs.append(clip);
  const top = 20 + (1 - fill) * 68;   // the body holds water from y 20 down to 88
  art.append(defs,
    svg("path", { d: shape, class: "bottle-plastic" }),
    svg("rect", { x: 0, y: top, width: 36, height: 92 - top, class: "bottle-water", "clip-path": `url(#${clipId})` }),
    svg("rect", { x: 7, y: 46, width: 22, height: 13, class: "bottle-label" }),
    svg("path", { d: shape, class: "bottle-outline" }),
    svg("rect", { x: 11, y: 2, width: 14, height: 6, rx: 1.5, class: "bottle-cap" }));
  return art;
}

// When each bottle runs out, drinking each section's share steadily while you're on it.
function bottleFinishes(result) {
  const size = result.water.bottle_oz;
  const finishes = [];
  let drunk = 0;
  result.segments.forEach((s, i) => {
    const before = drunk;
    drunk += s.water_oz;
    while (s.water_oz > 0 && size * (finishes.length + 1) <= drunk) {
      const share = (size * (finishes.length + 1) - before) / s.water_oz;
      finishes.push({ iso: addMinutes(s.enter, share * (Date.parse(s.exit) - Date.parse(s.enter)) / 60000), section: i });
    }
  });
  return finishes;
}

function renderWater(result) {
  const card = document.querySelector(".water");
  card.hidden = !result.water;
  syncWidgets();
  if (!result.water) return;
  const { oz, bottles, bottle_oz: size, for_weight_lb: forLb, reserve_bottles: reserve } = result.water;
  setPeek("water", `Carry ${oz} oz: ${bottles} bottle${bottles === 1 ? "" : "s"} of ${size} oz${reserve ? `, plus ${reserve} in reserve` : ""}`);
  document.getElementById("water-amount").replaceChildren(
    el("strong", {}, `${oz} oz`), ` · ${bottles} bottle${bottles === 1 ? "" : "s"} of ${size} oz`,
    reserve ? ` + ${reserve} in reserve` : "");

  const note = document.getElementById("water-when");
  note.textContent = WATER_DEFAULT_NOTE;
  const finishes = bottleFinishes(result);
  const lastDrink = oz - size * (bottles - 1);   // what you'll drink from the last bottle
  const reserveDetail = "Reserve: carry it, don't force it down. In heat, a slower pace or a long rest in the shade can stretch the day.";
  const show = (cell, detail) => {
    for (const event of ["pointerenter", "focus", "click"]) cell.addEventListener(event, () => { note.textContent = detail; });
    for (const event of ["pointerleave", "blur"]) cell.addEventListener(event, () => { note.textContent = WATER_DEFAULT_NOTE; });
    return cell;
  };
  const reserves = Array.from({ length: reserve }, (_, i) => show(
    el("button", { type: "button", class: "bottle bottle-reserve", "aria-label": reserveDetail },
      bottleArt(1, bottles + i), el("span", { class: "bottle-caption" }, "reserve")), reserveDetail));
  document.getElementById("bottles").replaceChildren(...Array.from({ length: bottles }, (_, i) => {
    const finish = finishes[i];
    const fill = finish ? 1 : Math.max(lastDrink / size, 0);
    const spare = Math.round(size - lastDrink);
    const detail = finish
      ? `Bottle ${i + 1}: finish it around ${clock(finish.iso)}, on section ${finish.section + 1}, ${peak.route.segments[finish.section].name}.`
      : `Bottle ${i + 1}: you'll drink about ${Math.round(lastDrink)} oz of it by the end, with ${spare} oz to spare.`;
    return show(el("button", { type: "button", class: "bottle", "aria-label": detail },
      bottleArt(fill, i), el("span", { class: "bottle-caption" }, finish ? `by ${clock(finish.iso)}` : `${spare} oz spare`)), detail);
  }), ...reserves);
  document.getElementById("water-size-note").textContent = weightLb(document.getElementById("plan-form"))
    ? `Sized for you at ${forLb} lb. Your weight stays on this device.`
    : `Sized for a ${forLb} lb hiker until you add yours. Bigger bodies sweat more; your weight stays on this device.`;
}

// ---------- local lore (data/stories.json)

// The hike's local lore in a third drawer beside the mountain and route ones: a short,
// family-friendly blurb with its sources, titled on the tab.
function renderLore() {
  const stories = peak.stories ?? [];
  document.getElementById("lore-tab").hidden = !stories.length;
  document.getElementById("lore-drawer").hidden = !stories.length;
  document.getElementById("mountain-drawers").classList.toggle("has-lore", stories.length > 0);
  document.getElementById("lore-summary").textContent = stories[0]?.title ?? "";
  document.getElementById("lore-cards").replaceChildren(...stories.map((story) => el("article", { class: "lore-card" },
    el("p", { class: "story-kind" }, story.kind),
    el("h3", { class: "story-title" }, story.title),
    el("p", { class: "story-text" }, story.text),
    el("p", { class: "story-sources" }, story.sources.length > 1 ? "Sources: " : "Source: ",
      ...story.sources.flatMap((s, k) => [k ? ", " : "", el("a", { href: s.url, target: "_blank", rel: "noopener" }, s.name)])))));
}

// A small trail-sign tag in the Help section, for New Hampshire hikes: the Hike Safe card belongs in
// every pack there.
function renderHikeSafe() {
  const target = document.getElementById("hike-safe");
  target.hidden = peak.peak.state !== "NH";
  if (target.hidden) return;
  target.replaceChildren(
    el("div", { class: "hike-safe-text" },
      el("p", { class: "trail-tag-name" }, "Hike Safe card"),
      el("p", {}, "$25, or $35 for a family, good through Dec 31. It funds New Hampshire search and rescue, and "
        + "you won't be billed for a rescue unless you're found reckless or caused the emergency on purpose. "
        + "A NH hunting or fishing license covers you too.")),
    el("a", { class: "hike-safe-get", href: "https://www.wildnh.com/safe" }, "Get one from NH Fish and Game"));
}

// The ten essentials as trail patches, each with its own small drawing; a tap sews one on, and the
// count fills as the pack does. Nothing is kept: it's a checklist for packing today.
const PATCH_ICONS = {
  map: ["M3.5 6.5l5.5-2 6 2 5.5-2v13l-5.5 2-6-2-5.5 2z", "M9 4.5v13", "M15 6.5v13"],
  compass: ["M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18z", "M15.5 8.5l-2.2 4.8-4.8 2.2 2.2-4.8z"],
  warm: ["M8 4.5l4 2 4-2 4 3-2 3-2-1v10.5H8V9.5l-2 1-2-3z", "M10 6v1.5a2 2 0 0 0 4 0V6"],
  food: ["M10 3h4v2.5l2 2.5v12a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V8l2-2.5z", "M8 12h8", "M8 16h8"],
  light: ["M4 14a8 5 0 0 1 16 0", "M12 11a3 3 0 1 0 0 6a3 3 0 1 0 0-6z", "M12 6V3.5", "M17 8l1.6-1.6", "M7 8L5.4 6.4"],
  fire: ["M12 3c3.5 4 5.5 6.5 5.5 10.5a5.5 5.5 0 0 1-11 0c0-2.4 1.1-4 2.2-5 .2 2.2 1.1 3.3 2.3 3.3.2-3.3-1-5.3 1-8.8z"],
  aid: ["M4 7h16v12H4z", "M9 7V4.5h6V7", "M12 10v6", "M9 13h6"],
  whistle: ["M14 10h6v4h-4.5", "M9.5 9a5 5 0 1 0 0 10a5 5 0 1 0 0-10z", "M14 10V7.5"],
  rain: ["M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z", "M9.5 14.5a2.5 2.5 0 0 0 2.5 2.5"],
  knife: ["M4 17.5L16 5.5c2.3 2.3 2.3 5.2.3 7.2l-5.6 5.6", "M4 17.5l3 3 3.7-3.7"],
};

function setUpEssentials() {
  const items = [...document.querySelectorAll(".essentials label")];
  for (const label of items) {
    const patch = label.querySelector(".patch");
    const icon = svg("svg", { viewBox: "0 0 24 24", class: "patch-icon", focusable: "false" });
    for (const d of PATCH_ICONS[patch.dataset.icon]) icon.append(svg("path", { d }));
    patch.replaceChildren(icon);
  }
  const count = document.getElementById("pack-count");
  const meter = document.getElementById("pack-meter");
  const update = () => {
    const packed = items.filter((label) => label.querySelector("input").checked).length;
    count.textContent = packed === items.length ? "All 10 packed. Have a great hike!" : `${packed} of ${items.length} packed`;
    count.classList.toggle("done", packed === items.length);
    meter.style.width = `${(packed / items.length) * 100}%`;
  };
  document.querySelector(".essentials").addEventListener("change", update);
  update();
}

// For New Hampshire's high peaks, the Mount Washington Observatory's Higher Summits Forecast, written
// by its summit forecasters for the terrain above treeline. The site only links to it.
const HIGH_PEAK_FT = 4000;
function renderSummitForecast() {
  const target = document.getElementById("summit-forecast");
  target.hidden = !(peak.peak.state === "NH" && peak.peak.elevation_ft >= HIGH_PEAK_FT);
  if (target.hidden) return;
  target.replaceChildren("Going high? Read the Mount Washington Observatory's ",
    el("a", { href: "https://mountwashington.org/weather/higher-summits-forecast/" }, "Higher Summits Forecast"),
    " too: their summit forecasters write it for the peaks above treeline, at 5 AM and 3 PM each day.");
}

// ---------- trail alerts

const ALERT_LABELS = {
  FOOTING: "Slippery", WIND: "Wind", COLD: "Cold", HEAT: "Heat", THUNDER: "Thunderstorms",
  VISIBILITY: "Low visibility", ALERT: "Weather alert", DAYLIGHT: "Daylight", CLOSED: "Closed",
  LOW_CONFIDENCE: "Forecast", AVALANCHE: "Avalanche terrain",
};
const READ_MS_MIN = 6000, READ_MS_PER_CHAR = 70;   // time to read an alert: slower than average reading

// An alert's main point in one line: the warning without its details in brackets. The wind
// warning drops its first word, which the Wind label already says.
function alertText(message) {
  return message.replace(/\s*\([^)]*\)/g, "").replace(/^Wind /, "").replace(/\.$/, "");
}

let alerts = [];
let alertAt = 0;
let alertTimer = null;

function renderAlerts(items) {
  alerts = items;
  alertAt = 0;
  document.getElementById("now-alerts").hidden = !items.length;
  if (items.length) showAlert();
  else clearTimeout(alertTimer);
}

// Shows one alert; when there are several, the next follows once there's been time to read it.
function showAlert() {
  const { label, text } = alerts[alertAt];
  clearTimeout(alertTimer);
  document.getElementById("alerts-body").replaceChildren(el("p", { class: "alerts-text" }, el("strong", {}, label), text));
  document.getElementById("alerts-count").textContent = alerts.length > 1 ? `${alertAt + 1} of ${alerts.length}` : "";
  if (alerts.length > 1) {
    alertTimer = setTimeout(() => {
      alertAt = (alertAt + 1) % alerts.length;
      showAlert();
    }, Math.max(READ_MS_MIN, text.length * READ_MS_PER_CHAR));
  }
}

function renderTripResult(result, day) {
  const bounds = sectionBounds(peak.route.segments);
  const [summitMi] = peak.route.profile.reduce((best, p) => (p[1] > best[1] ? p : best));
  const atSummit = timeAtMile(result.segments, bounds, summitMi);
  plan = { day, assessments: result.segments, bounds,
           summitIso: withClock(atSummit, atSummit.slice(11, 16)) };   // whole minutes, like the slider
  drawRoute();
  showDefaultScene();
  renderTripAlerts(result);
  renderVerdict(result, day);
  renderReportLine(result);
  renderPlanB(result);
  rememberShare(result, day);
  lastRated = { result, day };
  document.getElementById("save-plan").textContent = "Save for the trail";
  const unknown = result.segments.find((s) => s.unknown_reason);
  document.getElementById("plan-note").replaceChildren(
    [unknown?.unknown_reason, result.notice].filter(Boolean).join(" "));
}

// ---------- calendar

const DIRECTIONS_URL = "https://www.google.com/maps/dir/?api=1&destination=";

// Directions by name and address for hand-picked places, by map position for the rest.
function directionsUrl(place) {
  return DIRECTIONS_URL + encodeURIComponent(place.address ? `${place.name}, ${place.address}` : place.location.join(","));
}
const STAY_MIN = 30;   // a place must stay open this long after you'd arrive

function utcStamp(iso) {
  return new Date(iso).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
}

// Calendar files wrap lines longer than 75 characters onto lines starting with a space.
function icsFold(line) {
  const parts = [];
  for (let i = 0; i < line.length; i += 60) parts.push(line.slice(i, i + 60));
  return parts.join("\r\n ");
}

function icsText(value) {
  return value.replace(/\\/g, "\\\\").replace(/([,;])/g, "\\$1").replace(/\n/g, "\\n");
}

// "Add to my calendar" (a calendar file phones and computers open) and a Google Calendar link,
// for an event at the end of the hike that reminds you where you planned to go.
function calendarLinks(title, startIso, minutes, place, details) {
  const endIso = addMinutes(startIso, minutes);
  const directions = directionsUrl(place);
  const where = place.address ? `${place.name}, ${place.address}` : place.location.join(",");
  const download = el("button", { type: "button", class: "link-button" }, "Add to my calendar");
  download.addEventListener("click", () => {
    const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//mountain-app//after-hike//EN", "BEGIN:VEVENT",
      `UID:${Date.now()}-${Math.random().toString(36).slice(2)}@mountain-app`, `DTSTAMP:${utcStamp(new Date().toISOString())}`,
      `DTSTART:${utcStamp(startIso)}`, `DTEND:${utcStamp(endIso)}`, `SUMMARY:${icsText(title)}`,
      `LOCATION:${icsText(where)}`, ...(place.location ? [`GEO:${place.location.join(";")}`] : []), `URL:${directions}`,
      `DESCRIPTION:${icsText(`${details}\nDirections: ${directions}`)}`,
      "BEGIN:VALARM", "ACTION:DISPLAY", `DESCRIPTION:${icsText(title)}`, "TRIGGER:PT0M", "END:VALARM",
      "END:VEVENT", "END:VCALENDAR"];
    const url = URL.createObjectURL(new Blob([lines.map(icsFold).join("\r\n") + "\r\n"], { type: "text/calendar" }));
    const a = el("a", { href: url, download: "after-your-hike.ics" });
    a.click();
    URL.revokeObjectURL(url);
  });
  const google = `https://calendar.google.com/calendar/render?${new URLSearchParams({
    action: "TEMPLATE", text: title, dates: `${utcStamp(startIso)}/${utcStamp(endIso)}`,
    details: `${details}\nDirections: ${directions}`, location: where,
  })}`;
  return [download, el("a", { href: google }, "Google Calendar")];
}

// ---------- food

const FOOD_CHOICES = [["any", "Hiker favorites"], ["carbs", "Carbs"], ["sweet", "Something sweet"],
  ["quick", "Grab and go"], ["mexican", "Mexican"], ["thai", "Thai"], ["sushi", "Sushi"], ["surprise", "Surprise me"]];
// Choices by cuisine, as OpenStreetMap writes it (several are separated by semicolons), or by
// name, since many places have no cuisine mapped.
const CUISINES = {
  carbs: ["pizza", "italian", "pasta", "burger", "sandwich", "bagel", "breakfast", "pancake", "diner", "noodle", "ramen"],
  mexican: ["mexican", "tex-mex", "tacos", "burrito"],
  thai: ["thai"],
  sushi: ["sushi", "japanese"],
};
const NAME_HINTS = {
  carbs: /pizz|pancake|bagel|pasta|noodle|ramen|bakery|bread|donut|doughnut|burger/i,
  mexican: /mexic|taco|taquer|cantina|burrito/i,
  thai: /\bthai\b/i,
  sushi: /sushi/i,
};
const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
let foodChoice = "any";
let lastFinish = null;   // the plan's finish time, for redrawing when the choice changes
let lastSurprise = null; // so pressing Surprise me again always lands somewhere new

function minutesOf(hhmm) {
  return Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
}

// When you'd get to a place from the trailhead, or null before there's a plan.
function arriveAt(place, finish) {
  return finish ? addMinutes(finish, place.drive_min) : null;
}

// Whether a place is open from iso until STAY_MIN later: true, false, or null when hours aren't mapped
// or there's no time yet.
function openAt(place, iso) {
  if (!iso) return null;
  // a hand pick with only its posted opening or closing time
  if (!place.hours && (place.opens || place.closes)) {
    const t = minutesOf(iso.slice(11, 16));
    return (!place.opens || minutesOf(place.opens) <= t) && (!place.closes || t + STAY_MIN <= minutesOf(place.closes));
  }
  if (!place.hours) return null;
  const day = WEEKDAYS[new Date(`${iso.slice(0, 10)}T12:00:00`).getDay()];
  const t = minutesOf(iso.slice(11, 16));
  return place.hours[day].some(([s, e]) => minutesOf(s) <= t && t + STAY_MIN <= minutesOf(e));
}

// Whether a seasonal pick (season: [first month, last month]) is open in the month of iso.
function inSeason(place, iso) {
  if (!place.season) return true;
  const month = Number(iso.slice(5, 7));
  return place.season[0] <= month && month <= place.season[1];
}

function placeLine(place, arrive, open) {
  const bits = [place.kind, place.beer_trail ? "on the NH Beer Trail" : place.member ? "NH Brewers Association member"
    : place.family_owned ? "family-owned" : place.landmark ? "a local landmark" : place.local ? "local" : null,
    `${place.pick ? "about " : ""}${place.drive_min} min drive`,
    place.pick || !arrive ? "check hours before you go"
      : open === null ? "hours not mapped, so check before you go" : `open when you'd get there, around ${clock(arrive)}`];
  return bits.filter(Boolean).join(" · ");
}

function fitsChoice(place, choice) {
  if (CUISINES[choice]) {
    return (place.cuisine ?? "").toLowerCase().split(/\s*;\s*/).some((c) => CUISINES[choice].includes(c))
      || NAME_HINTS[choice].test(place.name) || (choice === "carbs" && place.kind === "Bakery");
  }
  return choice === "any" ? place.choice !== "quick" : place.choice === choice;
}

// Lets the server count how many hikers the site sends to each recommended place, so we can tell the
// places. Only the place, its trailhead area and which link was used are sent, once per visit.
const counted = new Set();
function countReferral(place, action) {
  if (!place.pick || !peak.foodArea || counted.has(`${place.name}|${action}`)) return;
  counted.add(`${place.name}|${action}`);
  sendCount("/v1/referrals", { area: peak.foodArea, place: place.name, action });
}

function counting(link, place, action) {
  for (const type of ["click", "auxclick"]) link.addEventListener(type, () => countReferral(place, action));
  return link;
}

// A featured place. Before there's a plan it has no arrival time, so no calendar links either.
function placeCard(place, label, finish) {
  const arrive = arriveAt(place, finish);
  const open = openAt(place, arrive);
  const calendar = !finish ? [] : calendarLinks(`After your hike: ${place.name} (${place.drive_min} min drive)`, finish, place.drive_min + 45,
    place, `${place.kind}. ${open ? `Open when you'd get there, as mapped in OpenStreetMap; ` : ""}hours can change, so check before you go.`);
  return el("div", { class: "pick" },
    el("p", { class: "pick-label" }, label),
    el("h3", {}, place.name),
    el("p", { class: "pick-line" }, placeLine(place, arrive, open)),
    place.why ? el("p", { class: "pick-why" }, place.why) : null,
    el("p", { class: "pick-links" },
      counting(el("a", { href: directionsUrl(place) }, "Directions"), place, "directions"),
      ...calendar.map((link) => counting(link, place, "calendar")),
      place.website ? el("a", { href: place.website }, "Website") : null));
}

// A local business that supports the site (data/sponsors.json): always one of the area's own picks,
// shown with its offer for hikers and labeled as a partner.
function partnerCard(place, finish) {
  const card = placeCard({ ...place, why: peak.sponsor.offer ?? place.why, website: peak.sponsor.website ?? place.website },
    "Local partner", finish);
  card.classList.add("partner");
  card.append(el("p", { class: "partner-note" }, "Local partners help keep Live Free or Hike free. We only partner with places we'd send you to anyway."));
  return card;
}

// A line under the choices before the plan is filled in, saying what the plan adds.
function planNudge(adds) {
  return el("p", { class: "plan-nudge" }, `Fill in your plan above to see ${adds}.`);
}

// A row of choice chips; pressing one sets the choice and redraws.
function renderChips(container, options, current, choose) {
  container.hidden = options.length < 2;
  container.replaceChildren(...options.map(([value, label]) => {
    const chip = el("button", { type: "button", class: "chip", "aria-pressed": String(value === current) }, label);
    chip.addEventListener("click", () => choose(value));
    return chip;
  }));
}

// A hop cone, the mark for NH Beer Trail stops; drawn in the text color so it works on any background.
function hopIcon() {
  const icon = svg("svg", { class: "hop", viewBox: "0 0 12 16", "aria-hidden": "true", focusable: "false" });
  icon.append(svg("path", { d: "M6 .8v2.4M6 3.2C9.4 3.2 10.4 6.6 9.7 9.6 9.1 12.4 7.4 14.8 6 15.3 4.6 14.8 2.9 12.4 2.3 9.6 1.6 6.6 2.6 3.2 6 3.2Z" +
    "M2.4 6.9Q6 9.1 9.6 6.9M2.3 10.2Q6 12.4 9.7 10.2M6 3.2V8M4 9.5V12M8 9.5V12" }));
  return icon;
}

// Places as a flowing set of buttons. Pressing one shows it in the card above (swapped in place, so
// focus stays on the button) and marks it as chosen. Returns a function that makes each item.
function placeStops(chosen, showCard) {
  const buttons = [];
  return (place, meta, variant) => {
    const button = el("button", { type: "button", class: variant ? `stop ${variant}` : "stop", "aria-pressed": String(place === chosen) },
      el("span", { class: "stop-name" }, variant === "trail" ? hopIcon() : null, place.name),
      el("span", { class: "stop-meta" }, meta, variant === "member" ? el("span", { class: "visually-hidden" }, ", Brewers Association member") : null));
    button.addEventListener("click", () => {
      if (button.getAttribute("aria-pressed") === "true") return;
      for (const b of buttons) b.setAttribute("aria-pressed", String(b === button));
      showCard(place);
    });
    buttons.push(button);
    return el("li", {}, button);
  };
}

// Replaces a featured card with another, with a short fade so the change is easy to follow.
function swapCard(current, next) {
  next.classList.add("swap");
  current.replaceWith(next);
  return next;
}

// One pick for after the hike, chosen for you, with choices for other moods and a local landmark
// a little further away. Only places open when you'd arrive, or with unmapped hours, are offered.
function renderFood(finish = lastFinish) {
  lastFinish = finish;
  const target = document.getElementById("food");
  const choices = document.getElementById("food-choices");
  if (!peak.food?.length || !("choice" in peak.food[0])) {
    choices.hidden = true;
    target.replaceChildren(el("p", { class: "muted" }, peak.food
      ? "No places to eat are mapped near the trailhead." : "No places to eat are saved for this hike yet; they're added when the hike is built."));
    return;
  }
  renderChips(choices, FOOD_CHOICES, foodChoice, (value) => { foodChoice = value; renderFood(); });

  // Before there's a plan, every place shows; once there is, only ones not closed when you'd arrive.
  const notClosed = (p) => openAt(p, arriveAt(p, finish)) !== false;
  const best = (a, b) => (b.pick === true) - (a.pick === true) || (b.family_owned === true) - (a.family_owned === true)
    || (openAt(b, arriveAt(b, finish)) === true) - (openAt(a, arriveAt(a, finish)) === true)
    || b.local - a.local || a.drive_min - b.drive_min;
  const partner = peak.sponsor && peak.food.find((p) => p.pick && p.name === peak.sponsor.place);
  const near = peak.food.filter((p) => p !== partner && !p.far && notClosed(p) && inSeason(p, finish ?? peak.now));
  const pool = foodChoice === "surprise" ? near.filter((p) => p.local)
    : near.filter((p) => fitsChoice(p, foodChoice)).sort(best);
  const fresh = pool.filter((p) => p.name !== lastSurprise);
  const pick = foodChoice === "surprise" ? (fresh.length ? fresh : pool)[Math.floor(Math.random() * (fresh.length || pool.length))] : pool[0];
  if (foodChoice === "surprise") lastSurprise = pick?.name ?? null;
  if (pick) setPeek("food-section", `${foodChoice === "surprise" ? "Something different" : "Our pick"}: ${pick.name}, about ${pick.drive_min} min`);
  const far = peak.food.filter((p) => p.far && notClosed(p) && (foodChoice === "surprise" || fitsChoice(p, foodChoice)))
    .sort(best)[0];
  const others = foodChoice === "surprise" ? [] : pool.filter((p) => p !== pick).slice(0, 5);

  const label = foodChoice === "surprise" ? "Something different" : "Our pick for after your hike";
  let card = pick ? placeCard(pick, label, finish)
    : el("p", { class: "muted" }, finish ? "Nothing like that is open near the trailhead when you'd be back. Try another choice."
      : "Nothing like that is near the trailhead. Try another choice.");
  const stop = placeStops(pick, (p) => { card = swapCard(card, placeCard(p, p === pick ? label : "Your choice", finish)); });
  target.replaceChildren(...[
    finish ? null : planNudge("what's open when you're back"),
    card,
    partner ? partnerCard(partner, finish) : null,
    far ? placeCard(far, "Worth the drive", finish) : null,
    others.length ? el("div", { class: "stops" },
      el("h3", {}, "More nearby"),
      el("ul", { class: "stops-list" }, [pick, ...others].map((p) => stop(p, `${p.kind} · ${p.pick ? "about " : ""}${p.drive_min} min`))),
      el("p", { class: "stops-hint" }, "Choose a place to see directions.")) : null,
    el("p", { class: "data-note" }, peak.food.some((p) => p.pick)
      ? "Our picks are chosen by hand for this trailhead area; more places come from OpenStreetMap. Hours change, so check before you go."
      : "From OpenStreetMap, which has no ratings: local places come first, and landmarks are places notable enough for a Wikipedia entry. Hours change, so check before you go."),
    townGuideLink(),
  ].filter(Boolean));
}

// The town guide for the hike's food-pick area, as in TOWNS in backend/app/guides.py: more hikes nearby,
// all the picks and the swim spots in one place, for hikers staying the weekend.
const TOWN_GUIDES = {
  "kancamagus-west": ["lincoln", "Lincoln and North Woodstock"], "franconia-notch": ["franconia", "Franconia and Sugar Hill"],
  "twin-mountain": ["twin-mountain", "Twin Mountain and Bethlehem"], "north-conway": ["north-conway", "North Conway"],
  "gorham": ["gorham", "Gorham"],
};

function townGuideLink() {
  const town = TOWN_GUIDES[peak.foodArea];
  return town && el("p", { class: "town-guide-link" }, "Staying nearby? ",
    el("a", { href: `/towns/${town[0]}` }, `See the ${town[1]} guide`), ": every hike close by, rated, with food and swim spots.");
}

// A strip under the masthead from Wednesday, when Saturday comes into the forecast, through Sunday.
function renderWeekendStrip() {
  const day = new Date().getDay();
  const strip = document.getElementById("weekend-strip");
  if (!strip || ![0, 3, 4, 5, 6].includes(day)) return;
  strip.textContent = day === 0 ? "Today's ratings for every hike" : day === 6 ? "This weekend's ratings for every hike"
    : "Which hikes look good this weekend?";
  strip.hidden = false;
}

// ---------- beer

const BEER_CHOICES = [["near", "Closest"], ["way", "On the drive home"], ["surprise", "Surprise me"]];
const BEER_LABELS = { near: "Closest to the trailhead", way: "On your drive home", surprise: "Something different" };
let beerChoice = "near";
let lastBeerSurprise = null;
const BEER_SHORT_LIST = 4;   // breweries listed on a phone before "See all"
let beerExpanded = false;

// The NH Brewers Association breweries near the trailhead, grouped by drive time like the mileages on
// a trail sign: Beer Trail stops, and other members marked apart (they have no guidebook coupon). One
// is featured, with directions; pressing another features it instead. A brewery that's also one of our
// food picks keeps its one-line reason.
function renderBeer(finish = lastFinish) {
  const section = document.getElementById("beer");
  const nearby = peak.breweries ?? [];
  section.hidden = !nearby.length;
  refreshBlazes();
  if (section.hidden) return;
  const key = (name) => name.toLowerCase().replace(/[^a-z0-9]/g, "");
  const why = new Map(peak.food?.filter((p) => p.pick && p.why).map((p) => [key(p.name), p.why]));
  const all = nearby.map((b) => ({ ...b, kind: "Brewery", member: !b.beer_trail, pick: true, hours: null, why: why.get(key(b.name)) }));
  // "On the drive home" only when it narrows the list to something other than the closest alone.
  const way = all.filter((b) => b.on_the_way);
  const narrows = way.length && way.length < all.length && !(way.length === 1 && way[0] === all[0]);
  const options = BEER_CHOICES.filter(([value]) => value !== "way" || narrows);
  if (!options.some(([value]) => value === beerChoice)) beerChoice = "near";
  renderChips(document.getElementById("beer-choices"), all.length > 1 ? options : [], beerChoice,
    (value) => { beerChoice = value; renderBeer(); });

  const shown = beerChoice === "way" ? way : all;
  let featured = shown[0];
  if (beerChoice === "surprise") {
    const fresh = all.slice(1).filter((b) => b.name !== lastBeerSurprise);
    const from = fresh.length ? fresh : all.slice(1);
    featured = from[Math.floor(Math.random() * from.length)];
    lastBeerSurprise = featured.name;
  }
  const label = BEER_LABELS[beerChoice];
  setPeek("beer", `${featured.name}, about ${featured.drive_min} min`);
  // Beer Trail stops carry the guidebook stamp; other members are green.
  const breweryCard = (b, text) => {
    const made = placeCard(b, text, finish);
    made.classList.add(b.member ? "member" : "trail");
    if (!b.member) made.prepend(el("p", { class: "trail-stamp" }, hopIcon(), "NH Beer Trail stop"));
    return made;
  };
  let card = breweryCard(featured, label);
  const stop = placeStops(featured, (b) => { card = swapCard(card, breweryCard(b, b === featured ? label : "Your choice")); });
  // On a phone the list shows the nearest few, with a button for the rest.
  const extra = new Set(shown.slice(BEER_SHORT_LIST));
  const rows = [];
  for (const b of shown) {
    if (rows.at(-1)?.minutes === b.drive_min) rows.at(-1).breweries.push(b);
    else rows.push({ minutes: b.drive_min, breweries: [b] });
  }
  document.getElementById("beer-body").replaceChildren(...[finish ? null : planNudge("when you'd get there, with a calendar link"), card].filter(Boolean),
    el("div", { class: `stops stops-by-time${beerExpanded ? "" : " collapsed"}` },
      ...rows.map(({ minutes, breweries }) => el("div", { class: `stops-row${breweries.every((b) => extra.has(b)) ? " beer-more" : ""}` },
        el("p", { class: "stops-time", "aria-hidden": "true" }, `${minutes}`, el("span", {}, "min")),
        el("ul", { class: "stops-list", "aria-label": `About ${minutes} minutes away` },
          breweries.map((b) => {
            const item = stop(b, b.member ? b.address.split(", ").at(-2) : `${b.address.split(", ").at(-2)} · Beer Trail`,
              b.member ? "member" : "trail");
            if (extra.has(b)) item.classList.add("beer-more");
            return item;
          })))),
      extra.size ? beerToggle(shown.length) : null,
      el("p", { class: "stops-key" },
        el("span", { class: "key-trail" }, hopIcon(), "NH Beer Trail stop, with a guidebook coupon"),
        all.some((b) => b.member) ? el("span", { class: "key-member" }, "Brewers Association member, not in the guidebook") : null),
      el("p", { class: "stops-hint" }, "Choose a brewery to see directions.")));
}

function beerToggle(count) {
  const button = el("button", { type: "button", class: "beer-all", "aria-expanded": String(beerExpanded) },
    beerExpanded ? "Show the nearest few" : `See all ${count} breweries`);
  button.addEventListener("click", () => { beerExpanded = !beerExpanded; renderBeer(); });
  return button;
}

// ---------- trail blazes

// A bar of trail blazes that stays at the top while you scroll: one painted blaze per part of the
// page, in that part's color, to jump straight to it. Parts that are hidden (no Plan B today, no
// breweries near this hike) drop out. The part you're reading is the last one whose top has passed
// just under the bar; a marker slides along the bar to it, rather than jumping.
const BLAZES = [
  ["mountain", "Mountain", "mountain"], ["verdict", "Plan", "plan"], ["help", "Help", "help"],
  ["rail", "Plan B", "rail"], ["swim-section", "Swim", "swim"], ["food-section", "Eat", "food"],
  ["beer", "Pint", "beer"],
];

function setUpBlazes() {
  const nav = document.getElementById("blazes");
  const marker = el("span", { class: "blaze-marker", "aria-hidden": "true" });
  nav.replaceChildren(...BLAZES.map(([id, label, kind]) => el("a", { href: `#${id}`, class: `blaze blaze-${kind}`, "data-for": id },
    el("span", { class: "blaze-mark", "aria-hidden": "true" }), label)), marker);
  let current = null;
  let pending = false;
  const update = () => {
    pending = false;
    const line = nav.getBoundingClientRect().bottom + 24;
    const shown = [...nav.querySelectorAll(".blaze")].filter((link) => !link.hidden);
    let reading = shown[0];
    for (const link of shown) {
      if (document.getElementById(link.dataset.for).getBoundingClientRect().top <= line) reading = link;
    }
    if (reading === current) return;
    current?.removeAttribute("aria-current");
    current = reading;
    current.setAttribute("aria-current", "location");
    marker.style.transform = `translateX(${current.offsetLeft}px)`;
    marker.style.width = `${current.offsetWidth}px`;
    // on a narrow screen the bar scrolls sideways; keep the marked blaze in view
    const bar = nav.getBoundingClientRect();
    const at = current.getBoundingClientRect();
    if (at.left < bar.left || at.right > bar.right) nav.scrollBy({ left: at.left - bar.left - 16, behavior: "smooth" });
  };
  const soon = () => { if (!pending) { pending = true; requestAnimationFrame(update); } };
  // when the bar runs off the screen, its edges fade, so there's clearly more to scroll to
  const edges = () => {
    nav.classList.toggle("more-left", nav.scrollLeft > 2);
    nav.classList.toggle("more-right", nav.scrollLeft + nav.clientWidth < nav.scrollWidth - 2);
  };
  window.addEventListener("scroll", soon, { passive: true });
  window.addEventListener("resize", () => { current = null; soon(); edges(); });
  nav.addEventListener("scroll", edges, { passive: true });
  nav.addEventListener("refresh", () => { current = null; soon(); edges(); });
  refreshBlazes();
}

function refreshBlazes() {
  for (const link of document.querySelectorAll("#blazes .blaze")) link.hidden = document.getElementById(link.dataset.for).hidden;
  document.getElementById("blazes").dispatchEvent(new Event("refresh"));
  syncWidgets();
}

// ---------- Peak lists: tick off the NH 48 and 52 With a View peaks this hike climbs, with the date
// (the /my48 and /my52 pages show the whole lists)

const PEAK_LISTS = [   // shared with lists.js: the same storage keys
  { key: "my-48", data: "data/nh48.json", name: "the 48" },
  { key: "my-52wav", data: "data/nh52wav.json", name: "the 52 With a View" },
];

function readPeakList(key) {
  try { return JSON.parse(localStorage.getItem(key) ?? "{}"); } catch { return {}; }
}

async function renderPeakListsWidget() {
  const loaded = await Promise.all(PEAK_LISTS.map((l) => optionalJson(l.data)));
  const peaks = PEAK_LISTS.flatMap((l, i) => (loaded[i]?.peaks ?? []).filter((p) => p.hikes.includes(peak.id)).map((p) => ({ ...p, list: l })));
  document.getElementById("my48-widget").hidden = !peaks.length;
  syncWidgets();
  if (!peaks.length) return;
  const save = (p, date) => {
    const climbed = readPeakList(p.list.key);
    if (date) climbed[p.name] = date; else delete climbed[p.name];
    try { localStorage.setItem(p.list.key, JSON.stringify(climbed)); } catch { /* storage is off */ }
    draw();
  };
  const draw = () => {
    const done = peaks.filter((p) => readPeakList(p.list.key)[p.name]).length;
    const lists = [...new Set(peaks.map((p) => p.list.name))].join(" and ");
    setPeek("my48-widget", `${peaks.map((p) => p.name).join(", ")}: on ${lists}`
      + (done ? (done === peaks.length ? ". All climbed." : ` (${done} climbed)`) : ""));
    const today = localDate();
    document.getElementById("my48-tick").replaceChildren(...peaks.map((p, i) => {
      const climbed = readPeakList(p.list.key)[p.name];
      const box = el("input", { type: "checkbox", id: `tick-${i}` });
      box.checked = Boolean(climbed);
      box.addEventListener("change", () => save(p, box.checked ? today : null));
      const date = climbed ? el("input", { type: "date", class: "my48-date", value: climbed, max: today, "aria-label": `Date you climbed ${p.name}` }) : null;
      date?.addEventListener("change", () => { if (date.value) save(p, date.value); });
      return el("li", {}, box, el("label", { for: `tick-${i}` }, `${p.name}, ${p.ft.toLocaleString("en-US")} ft`,
        el("span", { class: "my48-ft" }, ` · ${p.list.name}`)), date);
    }));
  };
  draw();
}

// ---------- widgets: the parts below the plan, each folded to one line until it's opened

// A widget shows only when its part has something to show.
function syncWidgets() {
  for (const widget of document.querySelectorAll(".widget")) widget.hidden = document.getElementById(widget.dataset.for).hidden;
}

// The widget's one line: the most useful thing in it, for this hike and plan.
function setPeek(id, text) {
  const peek = document.getElementById(`${id}-peek`);
  if (peek) peek.textContent = text;
}

// A link to something inside a folded widget (the blazes, "Your ticket", the ten essentials) opens it first.
function openWidgetFor(hash) {
  const target = hash.length > 1 ? document.getElementById(decodeURIComponent(hash.slice(1))) : null;
  const widget = target?.closest(".widget");
  if (widget) widget.open = true;
}

function setUpWidgets() {
  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#"]');
    if (link) openWidgetFor(link.getAttribute("href"));
  });
  openWidgetFor(location.hash);
}

// ---------- share my plan

// A postcard of the plan, in the site's own look, to text to whoever you leave your plan with: the
// hike, the day, when you start and expect to be back, the rating, the day's light, and when to call
// for help.
let sharePlan = null;
const CALL_AFTER_MIN = 60;   // when to call for help: an hour past the expected finish

function rememberShare(result, day) {
  const value = (key) => choiceInput(key).value;
  sharePlan = {
    hike: peak.peak.name, date: day.date, sunrise: day.sunrise, sunset: day.sunset,
    start: result.segments[0].enter, finish: result.est_finish, level: result.level,
    trails: peak.route.trails ?? [], trailhead: peak.route.path?.[0] ?? null,
    details: [value("activity"), `${value("pace")} pace`, value("traction")].join("  ·  "),
  };
  document.getElementById("share-row").hidden = false;
}

// The logo (img/logo.svg), for drawing on the postcard.
function logoImage() {
  const image = new Image(400, 400);
  image.src = "img/logo.svg";
  return image.decode().then(() => image);
}

// Lines of text no wider than width, breaking between words.
function wrapLines(c, text, width) {
  const lines = [""];
  for (const word of text.split(" ")) {
    const next = lines.at(-1) ? `${lines.at(-1)} ${word}` : word;
    if (c.measureText(next).width > width && lines.at(-1)) lines.push(word);
    else lines[lines.length - 1] = next;
  }
  return lines;
}

async function postcard(plan) {
  const W = 1080, H = 1350, X = 80;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const c = canvas.getContext("2d");
  const css = getComputedStyle(document.documentElement);
  const token = (name) => css.getPropertyValue(name).trim();
  await Promise.all(['600 120px "Source Serif 4"', '400 40px "Public Sans"', '600 40px "Public Sans"']
    .map((font) => document.fonts.load(font).catch(() => null)));
  const sign = '"Source Serif 4", Georgia, serif';
  const body = '"Public Sans", "Segoe UI", sans-serif';
  const text = (words, x, y, font, color, { align = "left", spacing = 0 } = {}) => {
    c.font = font;
    c.fillStyle = color;
    c.textAlign = align;
    c.letterSpacing = `${spacing}px`;
    c.fillText(words, x, y);
    c.letterSpacing = "0px";
  };
  const card = (x, y, w, h, fill, r = 10) => {
    c.fillStyle = fill;
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    c.fill();
  };
  const level = plan.level.toLowerCase().replace("_", "-");
  const tone = token(`--${level === "not-recommended" ? "not-recommended-bg" : level}`);

  // ivory, with faint contour lines in the corner like the page
  c.fillStyle = token("--paper");
  c.fillRect(0, 0, W, H);
  c.strokeStyle = "rgba(31, 43, 36, 0.09)";
  c.lineWidth = 3;
  for (let i = 0; i < 7; i++) {
    c.beginPath();
    c.moveTo(W, 40 + i * 70);
    c.bezierCurveTo(W - 160 - i * 30, 70 + i * 70, W - 260 - i * 40, 230 + i * 60, W - 520 - i * 50, 260 + i * 80);
    c.stroke();
  }

  text("LIVE FREE OR HIKE", X, 118, `600 34px ${sign}`, token("--ink"), { spacing: 5 });
  c.drawImage(await logoImage(), W - X - 130, 52, 130, 130);
  text("MY HIKE PLAN", X, 262, `600 24px ${body}`, token("--ink-soft"), { spacing: 4 });
  let size = 124;
  let lines;
  do {
    c.font = `600 ${size}px ${sign}`;
    lines = wrapLines(c, plan.hike, W - 2 * X);
    size -= 6;
  } while (lines.length > 2 && size > 60);
  size += 6;
  lines.forEach((line, i) => text(line, X, 370 + i * size * 0.95, `600 ${size}px ${sign}`, token("--ink")));
  let y = 370 + (lines.length - 1) * size * 0.95 + 66;
  const date = new Date(`${plan.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  text(date, X, y, `500 40px ${body}`, token("--ink"));

  // the times, on a white card edged in the rating's color
  y += 50;
  card(X, y, W - 2 * X, 400, "#ffffff");
  card(X, y, 14, 400, tone, 7);
  const col = (W - 2 * X) / 2;
  // both times the same size, the largest at which the longer one fits its half
  let px = 114;
  do { px -= 4; c.font = `600 ${px}px ${sign}`; }
  while (Math.max(c.measureText(clock(plan.start)).width, c.measureText(clock(plan.finish)).width) > col - 100);
  for (const [i, label, iso] of [[0, "START", plan.start], [1, "BACK BY", plan.finish]]) {
    const cx = X + 60 + i * col;
    text(label, cx, y + 80, `600 24px ${body}`, token("--ink-soft"), { spacing: 4 });
    text(clock(iso), cx, y + 190, `600 ${px}px ${sign}`, token("--ink"));
  }
  c.fillStyle = token("--line");
  c.fillRect(X + col, y + 50, 2, 150);
  // the day's light, with the hike on it, as on the plan card
  const from = Date.parse(plan.sunrise) - 3600000, to = Date.parse(plan.sunset) + 3600000;
  const at = (iso) => X + 60 + ((W - 2 * X - 120) * (Date.parse(iso) - from)) / (to - from);
  const sky = c.createLinearGradient(X + 60, 0, W - X - 60, 0);
  sky.addColorStop(0, "#3b4a6a"); sky.addColorStop(0.07, "#f2c27b"); sky.addColorStop(0.2, "#f6dfa0");
  sky.addColorStop(0.8, "#f6dfa0"); sky.addColorStop(0.93, "#eea36f"); sky.addColorStop(1, "#3b4a6a");
  card(X + 60, y + 245, W - 2 * X - 120, 18, sky, 9);
  card(at(plan.start), y + 241, Math.max(14, at(plan.finish) - at(plan.start)), 26, tone, 13);
  c.font = `700 28px ${body}`;
  const rated = `Rated ${LEVEL_LABELS[plan.level]}`;
  const pill = c.measureText(rated).width + 48;
  card(X + 60, y + 300, pill, 60, token(`--${level}-bg`), 30);
  text(rated, X + 84, y + 341, `700 28px ${body}`, token(`--${level}`));
  text(plan.details, X + 60 + pill + 28, y + 341, `400 28px ${body}`, token("--ink-soft"));

  // when to call for help, on a trail-sign card
  y += 440;
  card(X, y, W - 2 * X, 170, token("--sign"));
  text(`If you haven't heard from me by ${clock(addMinutes(plan.finish, CALL_AFTER_MIN))},`, X + 50, y + 74,
    `600 36px ${body}`, token("--sign-text"));
  text("call 911 and say where I was hiking.", X + 50, y + 124, `400 36px ${body}`, "#f6efdc");

  text(window.location.host, X, H - 70, `600 26px ${body}`, token("--ink-soft"));
  // a row of trail blazes, the site's colors
  ["--sign-text", "#ffffff", "--stream", "#8b5a3c", "--amber"].forEach((color, i) => {
    c.save();
    c.translate(W - X - 22 - i * 34, H - 96);
    c.rotate(-0.05);
    card(-9, 0, 18, 32, color.startsWith("--") ? token(color) : color, 3);
    c.restore();
  });
  return new Promise((done) => canvas.toBlob(done, "image/png"));
}

// The optional details searchers ask for first, kept on this device for the next plan.
const TRIP_DETAILS_KEY = "trip-details";
const TRIP_FIELDS = ["party", "car", "cell"];

function tripDetails() {
  const form = document.getElementById("trip-details");
  return Object.fromEntries(TRIP_FIELDS.map((name) => [name, form.querySelector(`[name=${name}]`).value.trim()]));
}

function setUpTripDetails() {
  const form = document.getElementById("trip-details");
  try {
    const saved = JSON.parse(localStorage.getItem(TRIP_DETAILS_KEY) ?? "{}");
    for (const name of TRIP_FIELDS) form.querySelector(`[name=${name}]`).value = saved[name] ?? "";
    form.open = TRIP_FIELDS.some((name) => saved[name]);
  } catch { /* nothing saved, or storage is off */ }
  form.addEventListener("input", () => {
    try { localStorage.setItem(TRIP_DETAILS_KEY, JSON.stringify(tripDetails())); } catch { /* storage is off */ }
  });
}

// Where to look if the hiker changed their mind at the trailhead.
function backupLine() {
  const backup = backupHike();
  if (!backup) return null;
  const [lat, lon] = backup.trailhead;
  return `If I change my mind, I'll hike ${backup.name} instead`
    + (backup.first_trail ? `, starting on the ${backup.first_trail}` : "")
    + `: https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
}

// The plan in words, for the person it's left with: what searchers need if the hiker is overdue.
function tripPlanText(plan, details) {
  const day = new Date(`${plan.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  const [lat, lon] = plan.trailhead ?? [];
  return [
    `My hike plan for ${day}: ${plan.hike}, ${peak.peak.range}, ${peak.peak.state}.`,
    plan.trails.length ? `Route: ${plan.trails.join(", then ")}.` : null,
    plan.trailhead ? `Trailhead: https://www.google.com/maps/search/?api=1&query=${lat},${lon}` : null,
    `Starting ${clock(plan.start)}, back by ${clock(plan.finish)}.`,
    `If you haven't heard from me by ${clock(addMinutes(plan.finish, CALL_AFTER_MIN))}, call 911 and read them this plan.`,
    details.party ? `Who's going: ${details.party}` : null,
    details.car ? `Car at the trailhead: ${details.car}` : null,
    details.cell ? `My cell: ${details.cell}` : null,
    backupLine(),
    `Conditions for this hike: ${location.origin}/${peak.id === "sample" ? "" : `?hike=${encodeURIComponent(peak.id)}`}`,
    "Planned with Live Free or Hike: free go or no-go calls for New Hampshire hikes.",
  ].filter(Boolean).join("\n");
}

// Sends the plan with its postcard where the phone can share both; elsewhere copies the words and
// saves the postcard, or shows the words to copy by hand.
async function shareMyPlan() {
  if (!sharePlan) return;
  const button = document.getElementById("share-plan");
  const done = document.getElementById("share-done");
  button.disabled = true;
  done.hidden = true;
  try {
    const text = tripPlanText(sharePlan, tripDetails());
    const blob = await postcard(sharePlan);
    const name = `${sharePlan.hike.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}-plan.png`;
    const file = new File([blob], name, { type: "image/png" });
    if (navigator.canShare?.({ files: [file] })) {
      await navigator.share({ files: [file], title: `${sharePlan.hike} plan`, text }).catch(() => null);
      return;
    }
    if (navigator.share) {
      await navigator.share({ title: `${sharePlan.hike} plan`, text }).catch(() => null);
      return;
    }
    const url = URL.createObjectURL(blob);
    el("a", { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    const copied = await navigator.clipboard?.writeText(text).then(() => true, () => false);
    done.replaceChildren(...(copied
      ? ["Plan copied, and its postcard saved. Paste the plan into a text or email to whoever you leave it with."]
      : ["Copy this into a text or email to whoever you leave it with:", el("pre", { class: "trip-text" }, text)]));
    done.hidden = false;
  } finally {
    button.disabled = false;
  }
}

// ---------- take it on the trail

// Most of the mountains have no signal past the trailhead, so a rated plan can be saved on the phone:
// its times, each section with what to expect, water, Plan B and the hike's report links. The saved
// hikes page (trail.html) shows them with the first-aid guide, and the site's files are kept by the
// service worker (sw.js) so both open with no signal. Saved hikes stay in this browser only.
const SAVED_KEY = "saved-hikes";
const SAVED_MAX = 6;
const GROUND_WORDS = { DRY: "Dry", WET: "Wet, slippery footing", SNOW: "Snow", ICE: "Ice" };
let lastRated = null;   // the plan just rated, ready to save

function readSaved() {
  try {
    return JSON.parse(localStorage.getItem(SAVED_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function renderSavedLink() {
  const count = readSaved().length;
  const link = document.getElementById("saved-link");
  link.hidden = !count;
  link.textContent = `Saved hikes (${count})`;
}

function backupSnapshot() {
  const backup = backupHike();
  return backup ? { name: backup.name, first_trail: backup.first_trail, url: `/?hike=${encodeURIComponent(backup.id)}`,
    directions: DIRECTIONS_URL + encodeURIComponent(backup.trailhead.join(",")) } : null;
}

// Everything the trail page shows, already in words, so it needs nothing else to draw it.
function trailSnapshot({ result, day }) {
  const segments = new Map(peak.route.segments.map((s) => [s.id, s]));
  const date = new Date(`${day.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  const trail = PLAN_B_LEVELS.includes(result.level) ? planBTrails()[0] : null;
  const water = result.water;
  return {
    id: peak.id,
    hike: peak.peak.name,
    url: window.location.href,
    saved_at: new Date().toISOString(),
    date,
    level: result.level,
    rating: LEVEL_LABELS[result.level],
    reasons: result.top_reasons.map((r) => alertText(r.message)),
    start: clock(result.segments[0].enter),
    back_by: clock(result.est_finish),
    call_by: clock(addMinutes(result.est_finish, CALL_AFTER_MIN)),
    latest_start: clock(result.latest_start),
    sunset: clock(day.sunset),
    plan: [choiceInput("activity").value, `${choiceInput("pace").value} pace`, `${choiceInput("tread").value} ${choiceInput("ankle").value}`,
      choiceInput("traction").value].join(" · "),
    sections: result.segments.map((s) => ({
      name: segments.get(s.segment_id)?.name ?? s.segment_id,
      miles: segments.get(s.segment_id)?.length_mi ?? null,
      reach: clock(s.enter),
      rating: s.level ? LEVEL_LABELS[s.level] : "Unknown",
      level: s.level ?? "UNKNOWN",
      footing: GROUND_WORDS[s.ground] ?? null,
      note: s.hazards[0] ? alertText(s.hazards[0].message) : null,
    })),
    water: water ? `${water.oz} oz: ${water.bottles} bottle${water.bottles === 1 ? "" : "s"} of ${water.bottle_oz} oz`
      + (water.reserve_bottles ? `, plus ${water.reserve_bottles} in reserve` : "") : null,
    backup: backupSnapshot(),
    plan_b: trail ? { name: trail.name, drive_min: trail.drive_min, directions: directionsUrl({ name: trail.name, location: trail.access }) } : null,
    reports: peak.netc ? netcLink(peak.netc) : null,
  };
}

function saveForTrail() {
  if (!lastRated) return;
  const snapshot = trailSnapshot(lastRated);
  const saved = [snapshot, ...readSaved().filter((s) => s.id !== snapshot.id)].slice(0, SAVED_MAX);
  try {
    localStorage.setItem(SAVED_KEY, JSON.stringify(saved));
  } catch {
    document.getElementById("share-note").textContent = "This browser won't keep saved hikes (private browsing can block it).";
    return;
  }
  renderSavedLink();
  const button = document.getElementById("save-plan");
  button.textContent = "Saved ✓";
  document.getElementById("share-note").replaceChildren("Saved on this phone. Open it with no signal from ",
    el("a", { href: "trail.html" }, "Saved hikes"), ".");
}

// The what-to-do and first-aid guide, shared with the trail page.
async function loadKit() {
  try {
    const response = await fetch("first-aid.html");
    if (response.ok) document.getElementById("kit").innerHTML = await response.text();
  } catch {
    // the short line already on the page stays
  }
}

function registerOffline() {
  navigator.serviceWorker?.register("sw.js").catch(() => {});
}

// ---------- plan B

// When the hike rates Serious or Not recommended, the nearest rail trail is offered instead: an old
// railroad bed, flat, low and sheltered. It's shown as a small ticket in the plan card and a full
// railroad ticket below, in the style of an 1800s New England line.
const PLAN_B_LEVELS = ["SERIOUS", "NOT_RECOMMENDED"];
const PLAN_B_REASONS = {
  FOOTING: "Slick footing up high today", WIND: "Too windy up high today", COLD: "Bitter cold up high today",
  HEAT: "Too hot for the climb today", VISIBILITY: "Socked in up high today", DAYLIGHT: "Not enough daylight for the climb",
  CLOSED: "The trail is closed", ALERT: "A weather alert is out for the mountains",
};
// Miles out before turning around, offered on the ticket's timetable.
const TURNAROUNDS = [1, 1.5, 2, 3, 4, 5, 6, 8, 10];
const WALK_MPH = { hike: 2.5, trail_run: 5.5 };
let railChoice = 0;

// Inline drawings, drawn once: they're fixed artwork, with no data in them.
function drawing(markup, attrs) {
  const art = svg("svg", { "aria-hidden": "true", focusable: "false", ...attrs });
  art.innerHTML = markup;
  return art;
}

// A 19th-century locomotive in engraved line work: balloon stack, cowcatcher and big driving wheels.
const LOCOMOTIVE = `<g fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">
  <path d="M24 44h96v-14h-8V12h30v32h6" fill="var(--ticket)"/><path d="M34 30h70a10 10 0 0 1 0 14H34z" fill="var(--ticket-dark)"/>
  <path d="M40 30v-6h-4l-3-12h18l-3 12h-4v6" fill="var(--ticket-dark)"/><path d="M62 30v-5a6 6 0 0 1 12 0v5" fill="var(--ticket-dark)"/>
  <path d="M114 16h26M120 22h8v8h-8z"/><path d="M24 44l-14 12h24" fill="var(--ticket-dark)"/><path d="M14 52l8-8M19 56l8-10"/>
  <circle cx="48" cy="54" r="9" fill="var(--ticket)"/><circle cx="82" cy="50" r="14" fill="var(--ticket)"/>
  <circle cx="118" cy="50" r="14" fill="var(--ticket)"/><path d="M82 50h36" stroke-width="3"/>
  <circle cx="82" cy="50" r="2" fill="currentColor"/><circle cx="118" cy="50" r="2" fill="currentColor"/>
  <circle cx="28" cy="40" r="3" fill="var(--oxblood)" stroke="none"/></g>`;

// The Old Man of the Mountain, as he looked from Profile Lake: his outline is traced from a photograph
// of the profile, then drawn the way granite breaks, along joints, so every edge is straight. The
// seams between the five ledges are one joint set dipping gently to the left; behind them the cliff is
// broken into blocks by steep joints. Seen from far below, the undersides of the ledges are in shadow.
// The steel rods and turnbuckles across the forehead held the split ledge from 1916 until he fell on
// May 3, 2003. Drawn in a round seal, with words around the rim when there's room.
const OLD_MAN = `<defs>
 <pattern id="F" width="9" height="8" patternUnits="userSpaceOnUse">
  <rect x="1" y="1.2" width=".5" height=".4" fill="#211f1d" opacity=".6"/><rect x="5" y=".8" width=".45" height=".35" fill="#f4f1ea" opacity=".7"/>
  <rect x="7.2" y="4.2" width=".5" height=".4" fill="#211f1d" opacity=".5"/><rect x="2.6" y="5" width=".55" height=".4" fill="#c79f92" opacity=".7"/>
  <rect x="6" y="7" width=".45" height=".35" fill="#211f1d" opacity=".45"/></pattern>
 <clipPath id="R"><circle cx="50" cy="50" r="40"/></clipPath>
 <clipPath id="R-face"><polygon points="73.12,14.0 69.88,17.6 62.32,20.48 47.2,21.92 44.32,24.8 42.52,26.24 36.76,27.68 31.36,30.2 31.0,33.44 32.8,36.32 34.96,40.64 33.88,42.08 31.72,46.4 31.0,49.28 34.6,50.72 34.24,55.04 34.96,57.92 33.52,60.8 32.44,65.12 31.72,69.44 32.8,70.52 43.96,70.88 43.6,76.64 44.68,86.72 44.68,95.36 42.16,99.68 41.08,102.56 38.56,114.8 110,110 110,-10 73.12,14.0"/></clipPath>
</defs>
<g clip-path="url(#R)">
 <rect width="100" height="100" fill="#8fb0c8"/>
 <path d="M0 58 L8 55 L20 57 L30 53 L40 57 L40 74 L26 78 L10 75 L0 77Z" fill="#dfe6ea" opacity=".75"/>
 <g clip-path="url(#R-face)">
  <polygon points="-10,-40 60.64,-40 60.64,32.0 26.64,36.08" fill="#a0948d"/><polygon points="26.64,36.08 60.64,32.0 60.64,38.12 26.64,42.199999999999996" fill="#8c8079"/><polygon points="26.64,42.199999999999996 60.64,38.12 60.64,46.4 26.64,50.48" fill="#9b8f88"/><polygon points="26.64,50.48 60.64,46.4 60.64,56.48 26.64,60.559999999999995" fill="#857a74"/><polygon points="26.64,60.559999999999995 60.64,56.48 60.64,66.92 26.64,71.0" fill="#968a83"/><polygon points="26.64,71.0 60.64,66.92 60.64,140 -10,140" fill="#ad9b90"/>
  <rect width="110" height="120" y="-10" fill="url(#F)"/>
  <polygon points="26.64,36.08 60.64,32.0 60.64,33.6 26.64,38.28" fill="#2b2826" opacity=".55"/><polygon points="26.64,42.199999999999996 60.64,38.12 60.64,39.72 26.64,44.4" fill="#2b2826" opacity=".55"/><polygon points="26.64,50.48 60.64,46.4 60.64,48.0 26.64,52.68" fill="#2b2826" opacity=".55"/><polygon points="26.64,60.559999999999995 60.64,56.48 60.64,58.08 26.64,62.76" fill="#2b2826" opacity=".55"/><polygon points="26.64,71.0 60.64,66.92 60.64,68.52 26.64,73.2" fill="#2b2826" opacity=".55"/>
  <path d="M26.64,36.08 L60.64,32.0M26.64,42.199999999999996 L60.64,38.12M26.64,50.48 L60.64,46.4M26.64,60.559999999999995 L60.64,56.48M26.64,71.0 L60.64,66.92" fill="none" stroke="#2b2826" stroke-width=".7"/>
  <path d="M40 30 L39.4 37M44 46 L43.6 53M41 63 L40.6 70M37 76 L36.4 90" fill="none" stroke="#2b2826" stroke-width=".55" opacity=".75"/>
  <polygon points="51.64,-10 110,-10 110,110 54.64,110 53.64,69.52 50.64,60.08 54.14,50.0 51.64,41.72 53.64,35.6" fill="#83776f"/>
  <polygon points="51.64,-10 110,-10 110,110 54.64,110 53.64,69.52 50.64,60.08 54.14,50.0 51.64,41.72 53.64,35.6" fill="url(#F)"/>
  <path d="M56 14 L66 12.8M54 30 L70 28M58 46 L74 44M55 62 L70 60.2M57 76 L76 73.8M58 88 L78 86M61 13 L60 29M67 28 L65.6 45M62 45 L61 61M69 60 L67.6 74M64 74 L62.6 88M74 12 L72.6 28M78 44 L76.6 60M80 72 L78.6 90" fill="none" stroke="#2b2826" stroke-width=".55" opacity=".6"/>
 </g>
 <polyline points="47.2,21.92 44.32,24.8 42.52,26.24 36.76,27.68 31.36,30.2 31.0,33.44 32.8,36.32 34.96,40.64 33.88,42.08 31.72,46.4 31.0,49.28 34.6,50.72 34.24,55.04 34.96,57.92 33.52,60.8 32.44,65.12 31.72,69.44 32.8,70.52" fill="none" stroke="#e2dcd2" stroke-width=".8" stroke-linejoin="miter" opacity=".85"/>
 <!-- the steel rods and turnbuckles across the forehead block (1916, 1957) -->
 <g stroke="#34312e" stroke-width=".6" fill="none"><path d="M33.52 31.28 L56.56 24.8"/>
  <path d="M41.44 29.12 l2.2 -.66" stroke-width="1.5"/></g>
</g>`;
let sealCount = 0;
function oldManSeal(words) {
  const n = ++sealCount;
  const art = OLD_MAN.replaceAll('id="F"', `id="fleck-${n}"`).replaceAll("url(#F)", `url(#fleck-${n})`)
    .replaceAll('id="R-face"', `id="face-${n}"`).replaceAll("url(#R-face)", `url(#face-${n})`)
    .replaceAll('id="R"', `id="ring-${n}"`).replaceAll("url(#R)", `url(#ring-${n})`);
  return drawing(`<circle cx="50" cy="50" r="47" fill="#ebe7da" stroke="#3a3d38" stroke-width="2"/>${art}
    <circle cx="50" cy="50" r="40" fill="none" stroke="#3a3d38" stroke-width="1.2"/>
    ${words ? `<path id="arc-${n}" d="M50 50m-41.7 0a41.7 41.7 0 1 1 83.4 0a41.7 41.7 0 1 1-83.4 0" fill="none"/>
      <text font-size="5" font-weight="700" fill="#3a3d38"><textPath href="#arc-${n}" textLength="258"
        lengthAdjust="spacing">${words}</textPath></text>` : ""}`,
    { viewBox: "0 0 100 100", class: "seal" });
}

// The turnarounds to offer: the one nearest half your hike's distance, and one either side of it.
function turnarounds(trail, hikeMiles) {
  const fits = TURNAROUNDS.filter((mi) => mi <= Math.min(trail.length_mi, 10));
  if (!fits.length) return { rows: [], pick: null };
  const pick = fits.reduce((best, mi) => (Math.abs(mi - hikeMiles / 2) < Math.abs(best - hikeMiles / 2) ? mi : best));
  const from = Math.max(0, Math.min(fits.indexOf(pick) - 1, fits.length - 3));
  return { rows: fits.slice(from, from + 3), pick };
}

function hours(minutes) {
  const h = Math.floor(minutes / 60);
  const m = Math.round((minutes % 60) / 5) * 5;
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}

// True rail trails first; hiking trails that only follow an old railroad grade for part of the way after.
function isRailTrail(trail) {
  return trail.rail_trail ?? /rail[- ]?trail|recreational trail/i.test(trail.name);
}

function planBTrails() {
  return [...(peak.railTrails ?? [])].sort((a, b) => isRailTrail(b) - isRailTrail(a));
}

function renderPlanB(result) {
  const chit = document.getElementById("plan-b-chit");
  const section = document.getElementById("rail");
  const trails = planBTrails();
  const show = PLAN_B_LEVELS.includes(result?.level) && trails.length > 0;
  chit.hidden = section.hidden = !show;
  refreshBlazes();
  if (!show) return;
  railChoice = Math.min(railChoice, trails.length - 1);
  setPeek("rail", `${trails[0].name}: a flat walk nearby if the mountain is a no.`);
  const trail = trails[0];
  const code = result.top_reasons?.[0]?.code;
  const why = code === "THUNDER"
    ? "Storms are likely, down low too, so keep any outing short and head back at the first thunder"
    : PLAN_B_REASONS[code] ?? "Not a day for the summit";
  const ticketLink = el("a", { href: "#rail" }, "Your ticket ↓");
  chit.replaceChildren(
    el("div", { class: "chit-stub" }, drawing(LOCOMOTIVE, { viewBox: "0 0 150 66", class: "locomotive" })),
    el("p", {}, el("span", { class: "chit-kicker" }, "Plan B · All aboard"), el("br"),
      `${why}. The `, el("strong", {}, trail.name),
      isRailTrail(trail) ? ` is flat, low and ${trail.drive_min} min away. ` : ` follows an old railroad grade below treeline, ${trail.drive_min} min away. `,
      ticketLink));
  renderTicket(result);
}

function renderTicket(result) {
  const trails = planBTrails();
  const trail = trails[railChoice];
  const activity = document.querySelector("input[name=activity]").value || "hike";
  const pace = Number(document.querySelector("input[name=pace]").value) || 1;
  const hikeMiles = peak.route.profile.at(-1)[0];
  const { rows, pick } = turnarounds(trail, hikeMiles);
  const longest = rows.at(-1) ?? 1;
  const minutesFor = (mi) => ((2 * mi) / WALK_MPH[activity]) * 60 * pace;

  // Mileposts along the track for each turnaround, the locomotive setting out from the trailhead.
  const width = 760;
  const post = (mi) => 150 + ((width - 190) * mi) / longest;
  const posts = rows.map((mi) => `<g class="milepost${mi === pick ? " picked" : ""}"><path d="M${post(mi)} 100V80"/>
    <rect x="${post(mi) - 15}" y="68" width="30" height="13"/><text x="${post(mi)}" y="78.5">${mi}</text></g>`).join("");
  const ties = Array.from({ length: 32 }, (_, i) => `M${10 + i * 24} 97v12`).join("");
  const scene = drawing(`
    <g fill="none" stroke="var(--rule)" stroke-width="1.2"><path d="M0 78C80 40 150 52 220 70S360 30 440 62 600 40 760 70"/>
      <path d="M0 86C120 66 200 76 300 82S520 64 760 82" opacity=".6"/></g>
    <g fill="var(--rule)" opacity=".7"><path d="M640 90l9-24 9 24zM656 90l7-18 7 18zM680 90l10-28 10 28zM706 90l7-19 7 19z
      M40 90l8-20 8 20zM58 90l10-26 10 26z"/></g>
    <g class="smoke" fill="none" stroke="var(--rule)" stroke-width="1.3">
      <circle cx="96" cy="40" r="7"/><circle cx="110" cy="28" r="9"/><circle cx="130" cy="17" r="11"/></g>
    <g stroke="currentColor"><path d="M0 100H760M0 106H760" stroke-width="2"/><path d="${ties}" stroke-width="3" opacity=".5"/></g>
    <g transform="translate(70 34)">${LOCOMOTIVE}</g>${posts}`, { viewBox: `0 0 ${width} 120`, class: "ticket-scene" });

  const rail = isRailTrail(trail);
  const notes = [trail.surface, rail ? "gentle grade" : "old railroad grade", "below treeline",
    trail.bicycles === true ? "bikes welcome" : trail.bicycles === false ? "no bikes" : null].filter(Boolean);
  const shared = trail.shared_with.map((w) => (w === "snowmobiles" ? "snowmobiles in winter" : w));
  const start = result.segments[0].enter;
  const place = { name: trail.name, location: trail.access };
  const verb = activity === "trail_run" ? "Running" : "Walking";
  document.getElementById("rail-ticket").replaceChildren(el("div", { class: "ticket" },
    el("div", { class: "ticket-stub" }, oldManSeal(null), el("span", {}, "Plan B · Admit one"),
      el("i", { class: "ticket-punch", "aria-hidden": "true" })),
    el("div", { class: "ticket-body" }, el("div", { class: "ticket-frame" },
      el("p", { class: "ticket-top" }, el("span", {}, rail ? "Rail trail · good for this day" : "Railroad grade · good for this day"),
        el("span", { class: "ticket-drive" }, `${trail.drive_min} min from the trailhead`)),
      el("p", { class: "ticket-ornament", "aria-hidden": "true" }, "✦"),
      el("h3", { class: "ticket-name" }, trail.name),
      el("p", { class: "ticket-sub" }, rail
        ? `On an old railroad bed, with about ${Math.round(trail.length_mi)} miles of it mapped near here.`
        : `A hiking trail that follows an old logging railroad grade for about ${Math.round(trail.length_mi)} miles, through the woods.`),
      scene,
      rows.length ? el("table", { class: "timetable" },
        el("caption", { class: "visually-hidden" }, `Where to turn around, and how long it takes ${verb.toLowerCase()}`),
        el("thead", {}, el("tr", {}, ["Turn around at", "Out", "Round trip", `${verb}, roughly`].map((h) => el("th", { scope: "col" }, h)))),
        el("tbody", {}, rows.map((mi) => el("tr", { class: mi === pick ? "picked" : "" },
          el("td", {}, `Milepost ${mi}`, mi === pick ? el("em", {}, " · about your hike's distance") : null),
          el("td", {}, `${mi} mi`), el("td", {}, `${mi * 2} mi`), el("td", {}, hours(minutesFor(mi))))))) : null,
      el("p", { class: "ticket-notes" }, notes.join(" · ")),
      shared.length ? el("p", { class: "ticket-shared" }, `Shared with ${shared.join(" and ")}, so keep to the side.`) : null,
      el("p", { class: "ticket-links" },
        el("a", { href: directionsUrl(place) }, "Directions"),
        ...calendarLinks(`Plan B: ${trail.name} (${trail.drive_min} min from the trailhead)`, start,
          Math.round(minutesFor(pick ?? 2)) + 30, place, `Rail trail, ${notes.join(", ")}.`),
        el("a", { href: trail.source }, "Map")),
      trails.length > 1 ? el("p", { class: "ticket-other" }, "Or take the ",
        (() => {
          const other = trails[(railChoice + 1) % trails.length];
          const swap = el("button", { type: "button", class: "link-button" }, other.name);
          swap.addEventListener("click", () => { railChoice = (railChoice + 1) % trails.length; renderTicket(result); });
          return swap;
        })(), `, ${trails[(railChoice + 1) % trails.length].drive_min} min away.`) : null))));
}

// ---------- swim

// "MAD RIVER NEAR CAMPTON, NH" as "Mad River near Campton, NH".
function gaugeName(name) {
  return name.toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase())
    .replace(/\b(Near|At|Above|Below|In|Of|And)\b/g, (w) => w.toLowerCase()).replace(/\b([A-Z][a-z])$/, (s) => s.toUpperCase());
}

// Live gauge readings, one request per gauge while the page is open; null when a gauge can't be read.
const gaugeReadings = new Map();
function readGauge(gauge) {
  if (!gaugeReadings.has(gauge.id)) {
    gaugeReadings.set(gauge.id, getJson(`/v1/gauges/${encodeURIComponent(gauge.id)}`).catch(() => null));
  }
  return gaugeReadings.get(gauge.id);
}

// How a spot's water looks now, for its label and the stream's ripples: high, low, normal, still
// (a lake or pond), or unknown (a river with no gauge, or no reading).
function waterState(swim, reading, usual) {
  if (swim.spot.kind === "lake") return "still";
  if (!reading || reading.flow_cfs === null || !usual) return "unknown";
  const ratio = reading.flow_cfs / usual;
  return ratio >= 1.5 ? "high" : ratio <= 0.5 ? "low" : "normal";
}
const WATER_LABELS = { high: "Running high", low: "Low and gentle", normal: "Calm", still: "Still water", unknown: "No gauge" };
const WATER_NOTES = {
  high: "Running high, with stronger current than it looks. Swim it another day, or stay in the shallows.",
  low: "Running low and gentle for the season.",
  normal: "Flowing about as usual for the season.",
  still: "Still water, so no current to speak of.",
  unknown: "There's no gauge on this water, so look at the current yourself before you go in.",
};

// Water temperature as a shade of the stream's blue: paler is colder.
function tempShade(f) {
  if (f === null || f === undefined) return null;
  return f < 55 ? "cold" : f < 65 ? "cool" : "mild";
}

// What the gauge says now: flow against the usual for the month, and the water temperature.
function gaugeLine(gauge, reading, usual, when) {
  const month = new Date(`${when.slice(0, 10)}T12:00:00`).toLocaleDateString("en-US", { month: "long" });
  const ratio = reading.flow_cfs !== null && usual ? reading.flow_cfs / usual : null;
  const flow = ratio === null ? (reading.flow_cfs !== null ? `flowing ${Math.round(reading.flow_cfs)} cubic feet a second` : null)
    : ratio >= 1.5 ? `${ratio.toFixed(1)} times its usual ${month} flow`
    : ratio <= 0.5 ? `low for ${month}` : `about normal for ${month}`;
  const temp = reading.water_temp_f !== null ? `water ${Math.round(reading.water_temp_f)}°F` : null;
  const ago = reading.observed_at ? Math.round((Date.parse(peak.now) - Date.parse(reading.observed_at)) / 60000) : null;
  const measured = ago === null ? "" : ago < 90 ? `, ${Math.max(ago, 1)} min ago` : `, ${Math.round(ago / 60)} h ago`;
  const said = [flow, temp].filter(Boolean).join(", ");
  return said ? el("p", { class: "swim-gauge" }, el("strong", {}, "Live: "), `${said}, at the USGS gauge on the ${gaugeName(gauge.name)}${measured}.`)
    : null;
}

// The swim spots as pools along a stream, nearest first: you follow the water down from the trail.
// Each pool is a river spot, or a wider pond for a lake; a dotted edge means we haven't checked it,
// and its shade of blue is the water temperature where a gauge measures it. The stream ripples
// faster when a river is running high. Choosing a spot opens it out beside the stream. Spots show
// before there's a plan; once there is, each is rated for when you'd get there.
let swimRun = 0;
let openSwim = 0;

async function renderSwims(finish = null, day = null) {
  const run = ++swimRun;
  const target = document.getElementById("swim");
  if (!peak.swims.length) {
    target.replaceChildren(el("p", { class: "muted" }, "No swim spot is listed near this hike yet."));
    setPeek("swim-section", "No swim spot is listed near this hike yet.");
    return;
  }
  const swims = [...peak.swims].sort((a, b) => a.drive_min - b.drive_min || (b.checked !== false) - (a.checked !== false));
  const when = (swim) => (finish ? addMinutes(finish, swim.drive_min) : peak.now);
  const spots = await Promise.all(swims.map(async (swim) => {
    const reading = swim.gauge ? await readGauge(swim.gauge) : null;
    const usual = swim.gauge?.median_flow_cfs?.[Number(when(swim).slice(5, 7))] ?? swim.spot.median_flow_cfs;
    let result = null;
    if (finish) {
      result = await postJson("/v1/swims/assess", {
        now: peak.now,
        spot: { ...swim.spot, median_flow_cfs: usual },
        conditions: reading ? { ...swim.conditions, observed_at: reading.observed_at, flow_cfs: reading.flow_cfs,
          water_temp_f: reading.water_temp_f } : swim.conditions,
        forecast: peak.forecast,
        history: peak.history,
        plan: { arrive: when(swim), sunset: day.sunset, profile: "dip", alone: true, after_activity: true, duration_min: 45 },
        travel_min: swim.drive_min,
      }).catch((error) => ({ error: error.message }));
    }
    return { swim, reading, usual, result, state: waterState(swim, reading, usual) };
  }));
  if (run !== swimRun) return;
  openSwim = Math.min(openSwim, spots.length - 1);
  setPeek("swim-section", `Nearest: ${spots[0].swim.spot.name}, about ${spots[0].swim.drive_min} min`);

  const rows = spots.map((spot, i) => swimRow(spot, i, finish, when(spot.swim)));
  const list = el("ol", { class: "stream", "data-flow": spots.some((s) => s.state === "high") ? "high"
    : spots.some((s) => s.state === "normal" || s.state === "low") ? "normal" : "calm" }, streamSvg(), ...rows);
  const live = spots.find((s) => s.reading && s.state !== "unknown");
  target.replaceChildren(...[
    live ? el("p", { class: "stream-headline" }, `The ${gaugeName(live.swim.gauge.name).split(" near ")[0].split(" at ")[0]} is `,
      el("strong", {}, WATER_LABELS[live.state].toLowerCase()), live.reading.water_temp_f !== null
        ? ` today, and ${Math.round(live.reading.water_temp_f)}°F at the gauge.` : " today.") : null,
    finish ? null : planNudge("each spot rated for when you'd get there"),
    list,
    el("p", { class: "stream-key" },
      el("span", { class: "key-river" }, "River spot"), el("span", { class: "key-lake" }, "Lake or pond"),
      spots.some((s) => s.swim.checked === false) ? el("span", { class: "key-unchecked" }, "Faint edge: not checked by us") : null,
      spots.some((s) => s.reading?.water_temp_f != null) ? el("span", { class: "key-temp" }, "Paler is colder") : null),
  ].filter(Boolean));
  const redraw = () => drawStream(list);
  new ResizeObserver(redraw).observe(list);
  redraw();
}

function streamSvg() {
  const bed = svg("svg", { class: "stream-river", "aria-hidden": "true", focusable: "false" });
  for (const part of ["bank", "water", "ripple"]) bed.append(svg("path", { class: `stream-${part}` }));
  return bed;
}

// Runs the river through the middle of each pool as one smooth curve, swinging gently to one side
// and back along any long stretch (beside an open spot) so it never runs straight.
function drawStream(list) {
  const river = list.querySelector(".stream-river");
  const box = list.getBoundingClientRect();
  const pools = [...list.querySelectorAll(".pool")].map((p) => {
    const r = p.getBoundingClientRect();
    return [r.left + r.width / 2 - box.left, r.top + r.height / 2 - box.top];
  });
  if (!pools.length || !box.height) return;
  const x = pools[0][0];
  const bend = Math.min(18, x - 12);
  const points = [];
  let side = 1;
  for (const [px, py] of [[x, -8], ...pools, [x, box.height + 8]]) {
    const oy = points.at(-1)?.[1] ?? py;
    const bends = Math.floor((py - oy) / 170);
    for (let i = 1; i <= bends; i++) {
      points.push([x + side * bend, oy + ((py - oy) * i) / (bends + 1)]);
      side = -side;
    }
    points.push([px, py]);
  }
  // A Catmull-Rom curve through the points, as cubic Béziers.
  let d = `M${points[0][0]},${points[0][1]}`;
  for (let i = 0; i < points.length - 1; i++) {
    const [p0, p1, p2, p3] = [points[i - 1] ?? points[i], points[i], points[i + 1], points[i + 2] ?? points[i + 1]];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C${c1[0]},${c1[1]} ${c2[0]},${c2[1]} ${p2[0]},${p2[1]}`;
  }
  river.setAttribute("viewBox", `0 0 ${x * 2} ${box.height}`);
  river.setAttribute("width", x * 2);
  river.setAttribute("height", box.height);
  for (const path of river.querySelectorAll("path")) path.setAttribute("d", d);
}

// Lakes the U.S. Army Corps of Engineers runs for flood control, with its own water-safety message.
function corpsNote() {
  return el("p", { class: "swim-corps" },
    el("strong", {}, "A U.S. Army Corps of Engineers lake. "),
    "At Corps lakes over the last five years, 91% of the people who drowned weren't wearing a life jacket, "
    + "and nearly half were swimming outside a designated area. Swim at the beach, never alone, and keep kids within arm's reach. ",
    el("a", { href: "https://www.pleasewearit.com/" }, "Please Wear It"), " · ",
    el("a", { href: "https://www.nashuatelegraph.com/news/2026/05/22/u-s-army-corps-of-engineers-promotes-water-safety/" }, "Source"));
}

function swimRow({ swim, reading, usual, result, state }, index, finish, arrive) {
  const id = `swim-spot-${index}`;
  const open = index === openSwim;
  const temp = reading?.water_temp_f ?? null;
  const head = el("button", { type: "button", class: "pool-head", "aria-expanded": String(open), "aria-controls": id },
    el("span", { class: "pool-name" }, swim.spot.name),
    el("span", { class: "pool-meta" },
      el("span", {}, `${swim.drive_min} min`),
      el("span", { class: `water-tag water-${state}` }, WATER_LABELS[state]),
      temp !== null ? el("span", { class: "water-tag water-temp" }, `${Math.round(temp)}°F`) : null,
      result?.level ? badge(result.level) : null));
  const detail = el("div", { class: "pool-detail", id, ...(open ? {} : { hidden: "" }) },
    swim.checked === false ? el("p", { class: "swim-unchecked" }, "Mapped swim spot, not checked by us") : null,
    el("p", { class: "pool-note" }, WATER_NOTES[state]),
    reading ? gaugeLine(swim.gauge, reading, usual, arrive) : null,
    el("p", {}, finish ? `About ${swim.drive_min} min drive, arriving around ${clock(arrive)}.` : `About ${swim.drive_min} min drive from the trailhead.`,
      result?.confidence ? ` ${result.confidence[0]}${result.confidence.slice(1).toLowerCase()} confidence.` : ""),
    el("p", {}, swim.details, " ", swim.source ? el("a", { href: swim.source }, "Source") : null),
    swim.operator === "usace" ? corpsNote() : null,
    el("p", { class: "pick-links" },
      el("a", { href: directionsUrl(swim) }, "Directions"),
      ...(finish ? calendarLinks(`After your hike: swim at ${swim.spot.name} (${swim.drive_min} min drive)`, finish,
        swim.drive_min + 45, swim, swim.details) : [])),
    result?.error ? el("p", { class: "error" }, `Couldn't rate this spot. ${result.error}`) : null,
    result?.hazards?.length ? el("ul", { class: "pool-hazards" },
      result.hazards.map((h) => el("li", {}, h.message, h.change_if ? ` ${h.change_if}` : ""))) : null);
  head.addEventListener("click", () => {
    const list = head.closest(".stream");
    const opening = head.getAttribute("aria-expanded") !== "true";
    for (const other of list.querySelectorAll(".pool-head")) {
      other.setAttribute("aria-expanded", "false");
      document.getElementById(other.getAttribute("aria-controls")).hidden = true;
      other.closest(".pool-row").classList.remove("open");
    }
    if (opening) {
      head.setAttribute("aria-expanded", "true");
      detail.hidden = false;
      head.closest(".pool-row").classList.add("open");
      openSwim = index;
    }
  });
  return el("li", { class: `pool-row${open ? " open" : ""}` },
    el("span", { class: `pool pool-${swim.spot.kind === "lake" ? "lake" : "river"}${swim.checked === false ? " unchecked" : ""}`,
      ...(tempShade(temp) ? { "data-temp": tempShade(temp) } : {}), "aria-hidden": "true" }),
    el("div", { class: "pool-body" }, head, detail));
}

// ---------- form

const ACTIVITY_TEXT = { hike: "a hike", trail_run: "a trail run" };
const TREAD_TEXT = { good: "shoes with good tread", worn: "worn shoes", unknown: "shoes of unknown tread" };
const ANKLE_TEXT = { low: "that are low-cut", high: "with ankle support" };
const TRACTION_TEXT = { none: "no traction", microspikes: "microspikes", crampons: "crampons", unknown: "unknown traction" };

// Says what the route colors are rating.
function renderSceneNote(values, day) {
  const when = ["Today", "Tomorrow"].includes(day.label) ? day.label.toLowerCase() : day.label;
  const described = `${ACTIVITY_TEXT[values.get("activity")]} ${when} at ${clock(withClock(day.sunset, values.get("start")))}, ` +
    `in ${TREAD_TEXT[values.get("tread")]} ${ANKLE_TEXT[values.get("ankle")]}, with ${TRACTION_TEXT[values.get("traction")]}`;
  document.getElementById("scene-note").textContent = `The route colors rate your plan: ${described}.`;
}

// Rates the plan in the form and redraws the route; returns the result and day, or null on failure.
// The (i) buttons in the plan each open an explanation under the form, one at a time.
function setUpInfoButtons() {
  const buttons = [...document.querySelectorAll(".info")];
  for (const button of buttons) {
    button.addEventListener("click", () => {
      const opening = button.getAttribute("aria-expanded") !== "true";
      for (const other of buttons) {
        const open = other === button && opening;
        other.setAttribute("aria-expanded", String(open));
        document.getElementById(other.getAttribute("aria-controls")).hidden = !open;
      }
    });
  }
}

// Remembered in this browser so they're filled in next visit: facts about the hiker, kept whenever
// they change, and the hiker's usual way of going (activity, start time, pace, shoes, traction), kept
// once they've changed the plan to make it theirs. The day isn't kept: it's always a new one.
const REMEMBERED = ["weight", "heat"];
const USUAL_PLAN = ["activity", "time", "half", "pace", "tread", "ankle", "traction"];

// The weight typed in, or null when it's blank or out of range.
function weightLb(form) {
  const input = form.elements.weight;
  return input.value && input.checkValidity() ? Number(input.value) : null;
}

// Storage can be blocked (private windows, some settings); the page works the same without it.
function rememberFields(form, names = REMEMBERED, prefix = "plan-") {
  try {
    for (const name of names) {
      const field = form.elements[name];
      if (names === USUAL_PLAN && !field.value) continue;   // a part left empty keeps what was saved
      localStorage.setItem(`${prefix}${name}`, field.type === "checkbox" ? String(field.checked) : field.value);
    }
  } catch {}
}

// A saved plan part, if it's still one of that part's choices (or, for the start, a clock time).
function usableSaved(name, saved) {
  if (name === "time") return /^(1[0-2]|[1-9]):[0-5]\d$/.test(saved);
  return PLAN_CHOICES[name].options.some(([value]) => value === saved);
}

// Until November 2026 the typical outing carried microspikes from October through May and went at book
// time, and a plan saved then kept them whether or not the hiker chose them; those two parts are dropped
// once, so the hiker's next plan starts from the current typical outing.
const USUAL_VERSION = "2";

// Puts back what this browser remembers; says whether the hiker's usual plan was among it.
function restoreFields(form) {
  let usual = false;
  try {
    if (localStorage.getItem("usual-version") !== USUAL_VERSION) {
      localStorage.removeItem("usual-traction");
      localStorage.removeItem("usual-pace");
      localStorage.setItem("usual-version", USUAL_VERSION);
    }
    for (const name of REMEMBERED) {
      const field = form.elements[name];
      const saved = localStorage.getItem(`plan-${name}`);
      if (saved === null) continue;
      if (field.type === "checkbox") field.checked = saved === "true";
      else field.value = saved;
    }
    for (const name of USUAL_PLAN) {
      const saved = localStorage.getItem(`usual-${name}`);
      if (saved !== null && usableSaved(name, saved)) {
        form.elements[name].value = saved;
        usual = true;
      }
    }
  } catch {}
  return usual;
}

// Each rating request gets a number, so an older answer that arrives late doesn't overwrite a newer one.
let tripSeq = 0;

// Before a plan is filled in, the alert line still warns about today's conditions: it rates the typical
// outing (the first day offered, starting at 8 AM or the next start ahead) and shows only its alerts,
// with no rating. A plan, once complete, takes over the line.
// The typical outing, the same one the home page, guides, lists and widget rate (TYPICAL_TRIP in the
// server's widget.py): an everyday hiker at an easygoing pace, in good shoes, with no microspikes.
const TYPICAL_TRIP = { activity: "hike", pace: "1.25", tread: "good", ankle: "low", traction: "none" };

// The typical outing's first day and start: 8 AM, or the next start still ahead today.
function typicalStart() {
  const [date] = PLAN_CHOICES.day.options[0] ?? [];
  return { date, start: isToday(date) && earliestToday() > "08:00" ? earliestToday() : "08:00" };
}

// Fills every empty part of the plan with the typical outing (the first day offered, its typical start,
// and TYPICAL_TRIP), so the page rates the hike as soon as it opens. A plan remembered from an earlier
// visit is kept. The note says it's a starting point, until the plan is changed.
function fillTypicalPlan(form, usual = false) {
  const { date, start } = typicalStart();
  if (!date) return;
  const [h, m] = start.split(":").map(Number);
  const typical = { ...TYPICAL_TRIP, day: date, time: `${h % 12 || 12}:${String(m).padStart(2, "0")}`, half: h >= 12 ? "pm" : "am" };
  for (const key of PLAN_ORDER) {
    if (!form.elements[key].value) form.elements[key].value = typical[key];
    showChoice(form, key);
  }
  setStart(form);
  const note = document.getElementById("plan-typical");
  note.textContent = usual
    ? "Filled in with your plan from last time. Change any underlined part to fit today."
    : "We started you with a plan for an everyday hiker: an easygoing pace, good shoes and no microspikes. Change any underlined part to fit yours.";
  note.hidden = false;
}

async function conditionAlerts(form) {
  const seq = tripSeq;
  const { date, start } = typicalStart();
  const day = peak.days.find((d) => d.date === date);
  if (!day) return;
  try {
    const result = await postJson("/v1/trips/assess", tripRequest({
      start: withClock(day.sunset, start), sunset: day.sunset, activity: TYPICAL_TRIP.activity, tread: TYPICAL_TRIP.tread,
      traction: TYPICAL_TRIP.traction, weight_lb: null, pace_factor: Number(TYPICAL_TRIP.pace), heat_sensitive: false,
    }));
    if (seq === tripSeq && missingChoices(form).length) {
      renderTripAlerts(result);
      renderReportLine(result);
    }
  } catch {
    // the alerts are a courtesy before there's a plan; without them the page is unchanged
  }
}

async function checkTrip(form) {
  const seq = ++tripSeq;
  const values = new FormData(form);
  const activity = values.get("activity");
  const day = peak.days.find((d) => d.date === values.get("day"));
  const trip = {
    start: withClock(day.sunset, values.get("start")),
    sunset: day.sunset,
    activity,
    tread: values.get("tread"),
    traction: values.get("traction"),
    weight_lb: weightLb(form),
    pace_factor: Number(values.get("pace")),
    heat_sensitive: form.elements.heat.checked,
  };
  try {
    const result = await postJson("/v1/trips/assess", tripRequest(trip));
    if (seq !== tripSeq) return null;
    renderTripResult(result, day);
    renderHeatAid(result);
    renderWater(result);
    renderSceneNote(values, day);
    renderFood(result.est_finish);
    renderBeer(result.est_finish);
    await renderSwims(result.est_finish, day);
    return { result, day };
  } catch (error) {
    if (seq !== tripSeq) return null;
    renderAlerts([]);
    delete document.getElementById("verdict").dataset.level;
    document.getElementById("verdict-head").replaceChildren(el("p", { class: "error" },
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

// Hand-picked places for the hike's trailhead area, which go ahead of the mapped ones (without
// repeats), and the NH Brewers Association breweries within a short drive, nearest first.
async function foodPicks(hikeId) {
  const [data, sponsors] = await Promise.all([optionalJson("data/food-picks.json"), optionalJson("data/sponsors.json")]);
  const area = data?.areas[data.hikes[hikeId]];
  return {
    area: area ? data.hikes[hikeId] : null,
    sponsor: area ? sponsors?.areas[data.hikes[hikeId]] ?? null : null,
    picks: (area?.picks ?? []).map((p) => ({ ...p, pick: true, local: true, landmark: false, far: false, hours: null })),
    breweries: area?.breweries ?? [],
  };
}

function withPicks(picks, mapped) {
  if (!picks.length) return mapped;
  const key = (name) => name.toLowerCase().replace(/[^a-z0-9]/g, "");
  const chosen = new Set(picks.map((p) => key(p.name)));
  return [...picks, ...(mapped ?? []).filter((p) => !chosen.has(key(p.name)))];
}

function hikeBasics(hike, swims, picks, netc) {
  return {
    kind: hike.kind,
    peak: { name: hike.name, elevation_ft: hike.high_point_ft, range: hike.region, state: hike.state },
    route: hike.route,
    reports: [],
    swims,
    food: withPicks(picks.picks, hike.food),
    breweries: picks.breweries,
    foodArea: picks.area,
    sponsor: picks.sponsor,
    netc,
  };
}

function withLiveWeather(hike, live, swims, picks, netc) {
  const now = live.forecast.hours[0];
  const exact = (ft) => now.temp_f - (LAPSE_F_PER_1000_FT * (ft - now.ref_elev_ft)) / 1000;
  const summit = exact(hike.high_point_ft);
  return {
    ...hikeBasics(hike, swims, picks, netc),
    notice: hike.draft ? "Sections on this hike are estimated from tree cover, mapped rock and steepness, and haven't been checked on the trail yet." : "",
    now: live.now,
    days: live.days,
    current: { temp_f: Math.round(summit), feels_f: Math.round(windChill(summit, now.wind_mph)),
               wind_mph: Math.round(now.wind_mph), wind_dir: live.wind_dir, sky: live.sky },
    elevation_bands: elevationBands(hike, (ft) => Math.round(exact(ft))),
    periods: live.periods,
    forecast: live.forecast,
    history: live.history,
    alerts: live.alerts ?? [],
    attribution: `${hike.attribution} ${live.sources}`,
    weatherNotice: live.notice || "",
  };
}

// Without live weather the page can't rate anything, so it shows only the hike's sign and a note
// (never sample weather, which could look like real conditions).
function showWeatherDown(hike) {
  document.title = `${hike.name} conditions today | Live Free or Hike`;
  document.getElementById("peak-name").textContent = hike.name;
  document.getElementById("peak-elev").textContent = feet(hike.high_point_ft);
  document.getElementById("peak-range").textContent = `${hike.region}, ${hike.state}`;
  const [lat, lon] = hike.route.path[0];
  document.getElementById("weather-down").replaceChildren(
    "Live weather isn't available right now, so this hike can't be rated. Please try again in a few minutes, and check the ",
    el("a", { href: `https://forecast.weather.gov/MapClick.php?lat=${lat}&lon=${lon}` }, "National Weather Service forecast"),
    " before you go.",
    ...(readSaved().length ? [el("br"), "Your saved hikes open without signal: ", el("a", { href: "trail.html" }, "Saved hikes"), "."] : []));
  document.body.classList.add("weather-down");
}

// A data file the page can do without: null if it's missing or doesn't load.
function optionalJson(path) {
  return getJson(path).catch(() => null);
}

// The hike named in the address (?hike=id), or the first built hike, or the sample peak if none are built.
// Everything the hike's page needs is fetched at once, so the page waits for the slowest file, not the sum.
async function loadPeak() {
  const hikes = (await optionalJson("data/hikes/index.json"))?.hikes ?? [];
  if (!hikes.length) return { data: await getJson("data/sample-peak.json"), hikes, current: null };
  const wanted = new URLSearchParams(window.location.search).get("hike");
  const chosen = hikes.find((h) => h.id === wanted) ?? hikes[0];
  const [hike, swimSpots, reports, picks, oldNames, storyFile, railFile, live] = await Promise.all([
    getJson(`data/hikes/${chosen.id}.json`),
    optionalJson("data/swim-spots.json"),
    optionalJson("data/trail-reports.json"),
    foodPicks(chosen.id),
    optionalJson("data/old-names.json"),
    optionalJson("data/stories.json"),
    optionalJson("data/rail-trails.json"),
    getJson(`/v1/hikes/${encodeURIComponent(chosen.id)}/weather`).catch(() => null),   // null: live weather is down
  ]);
  if (!live) return { down: hike, hikes, current: chosen.id };
  const reportsAt = reports?.hikes[chosen.id];
  const netc = reportsAt ? { ...reportsAt, hike: chosen.id } : null;
  const names = oldNames && { hike: oldNames.hikes[chosen.id], region: oldNames.regions[hike.region] };
  try {
    const data = withLiveWeather(hike, live, swimSpots?.[chosen.id] ?? [], picks, netc);
    return { data: { ...data, railTrails: railFile?.hikes[chosen.id] ?? [], oldNames: names, stories: storyFile?.hikes[chosen.id] ?? [] },
             hikes, current: chosen.id };
  } catch {
    return { down: hike, hikes, current: chosen.id };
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

// ---------- the plan sentence

// Each part of the plan sentence is a dropdown you can also type in (see setUpPlanSentence). Typed words are matched
// to a choice: its own words first, then common ways of saying it, then the start of its words
// ("eas" for easygoing). Each part's value lives in a hidden field of the same name, which is what
// the rating reads, so a part that isn't recognized stays empty instead of guessing.
const NOT_SURE = /not sure|unsure|unknown|don.?t know|\bidk\b|no idea/;
const PLAN_CHOICES = {
  activity: { what: "activity", options: [["hike", "hiking"], ["trail_run", "trail running"]],
    synonyms: [["trail_run", /run|jog/], ["hike", /hik|walk|trek/]] },
  pace: { what: "pace", options: [["0.8", "tenacious"], ["1", "standard"], ["1.25", "easygoing"]],
    synonyms: [["0.8", /fast|quick|speed|brisk|tenac|strong/], ["1.25", /slow|easy|relax|leisur|casual|chill/],
      ["1", /stand|normal|average|book|regular|moderate|medium/]] },
  tread: { what: "shoes", options: [["good", "shoes with good tread"], ["worn", "worn shoes"], ["unknown", "shoes of unknown tread"]],
    synonyms: [["unknown", NOT_SURE], ["worn", /worn|old|bald|smooth|sneaker|bad|flat/], ["good", /good|new|boot|grip|lug|trail/]] },
  ankle: { what: "ankle support", options: [["low", "that are low-cut"], ["high", "with ankle support"]],
    synonyms: [["high", /boot|ankle|high|mid|support|over/], ["low", /low|runner|sneaker|shoe|trail run|approach/]] },
  traction: { what: "traction", options: [["none", "no traction"], ["microspikes", "microspikes"], ["crampons", "crampons"],
    ["unknown", "unknown traction"]],
    synonyms: [["unknown", NOT_SURE], ["crampons", /crampon/], ["microspikes", /micro|spike|chain|yak|kahtoola|cleat/],
      ["none", /^no\b|none|nothing|without|^nah/]] },
  day: { what: "day", options: [], synonyms: [] },        // filled in from the forecast's days
  time: { what: "start time", options: [], synonyms: [] },  // like 8:30, with AM or PM chosen beside it
  half: { what: "AM or PM", options: [["am", "AM"], ["pm", "PM"]], synonyms: [["pm", /^p|after|even|noon|night/], ["am", /^a|morn/]] },
};
const PLAN_ORDER = ["activity", "day", "time", "half", "pace", "tread", "ankle", "traction"];

// Days to choose from: today only while a start before the latest start time is still ahead.
function renderDays() {
  const lastStart = document.querySelector("input[name=start]").max;
  const days = peak.days.filter((d) => !isToday(d.date) || earliestToday() <= lastStart);
  const choice = PLAN_CHOICES.day;
  choice.options = days.map((d) => [d.date, ["Today", "Tomorrow"].includes(d.label) ? d.label.toLowerCase() : `on ${d.label}`]);
  choice.synonyms = days.flatMap((d) => {
    const when = new Date(`${d.date}T12:00:00`);
    const weekday = when.toLocaleDateString("en-US", { weekday: "long" }).toLowerCase();
    const numeric = `${when.getMonth() + 1}/${when.getDate()}`;
    return [[d.date, new RegExp(`^(on )?(${weekday.slice(0, 3)}|${numeric.replace("/", "\\/")}\\b)`)],
      ...(d.label === "Today" ? [[d.date, /^(tod|now|this morning)/]] : []),
      ...(d.label === "Tomorrow" ? [[d.date, /^(tom|tmr|tmrw)/]] : [])];
  });
  const times = [];
  for (const hour of [6, 7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5]) times.push(`${hour}:00`, `${hour}:30`);
  PLAN_CHOICES.time.options = times.map((t) => [t, t]);
}

// A typed start time, like "8", "830", "8:30", "8.30 pm", "13:15" or "noon", as the time on a 12-hour
// clock ("8:30") and AM or PM when the words say which ("pm"), or null when it can't be read.
function parseClock(text) {
  if (/^(noon|midday)/.test(text)) return { time: "12:00", half: "pm" };
  const match = text.replace(/\s+/g, "").replace(/\.?([ap])\.?m?\.?$/, "$1m").match(/^(\d{1,2})(?:[:.h]?(\d{2}))?([ap]m)?$/);
  if (!match) return null;
  let hours = Number(match[1]);
  const minutes = Number(match[2] ?? 0);
  let half = match[3] ?? null;
  if (hours > 23 || minutes > 59 || hours === 0 || (half && hours > 12)) return null;
  if (hours > 12) [hours, half] = [hours - 12, "pm"];
  return { time: `${hours}:${String(minutes).padStart(2, "0")}`, half };
}

// The 24-hour start ("14:30") from the 12-hour time and AM or PM.
function startFrom(time, half) {
  const [h, m] = time.split(":").map(Number);
  const hours = (h % 12) + (half === "pm" ? 12 : 0);
  return `${String(hours).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

// The value typed words stand for, "" when nothing is typed, or null when they aren't recognized.
function matchChoice(key, text) {
  const words = text.trim().toLowerCase();
  if (!words) return "";
  if (key === "time") return parseClock(words)?.time ?? null;
  const { options, synonyms } = PLAN_CHOICES[key];
  const exact = options.find(([, label]) => label === words);
  if (exact) return exact[0];
  const similar = synonyms.find(([, pattern]) => pattern.test(words));
  if (similar) return similar[0];
  const start = words.length >= 2 && options.filter(([, label]) => label.split(" ").some((w) => w.startsWith(words)));
  return start?.length === 1 ? start[0][0] : null;
}

function choiceLabel(key, value) {
  if (key === "time") return value;
  return PLAN_CHOICES[key].options.find(([v]) => v === value)?.[1] ?? "";
}

function choiceInput(key) {
  return document.querySelector(`.choice[data-choice="${key}"]`);
}

// Shows a value in its part of the sentence, sized to its words.
function showChoice(form, key) {
  const input = choiceInput(key);
  input.value = choiceLabel(key, form.elements[key].value);
  input.removeAttribute("aria-invalid");
  fitChoice(input);
}

function showProblem(text) {
  const problem = document.getElementById("plan-problem");
  problem.textContent = text;
  problem.hidden = !text;
}

// Reads what was typed or picked into a part; says so when it isn't one of the choices. A typed time
// that says AM or PM ("2 pm") fills in that part too.
function readChoice(form, key) {
  const input = choiceInput(key);
  const value = matchChoice(key, input.value);
  showProblem("");
  if (value === null) {
    form.elements[key].value = "";
    input.setAttribute("aria-invalid", "true");
    showProblem(key === "time"
      ? `"${input.value.trim()}" isn't a time we can read. Try 8:30 or 2:15.`
      : `"${input.value.trim()}" isn't one of the ${PLAN_CHOICES[key].what} choices. Try ${PLAN_CHOICES[key].options.map(([, w]) => w).join(", ").replace(/, ([^,]*)$/, " or $1")}.`);
    fitChoice(input);
  } else {
    form.elements[key].value = value;
    showChoice(form, key);
    const half = key === "time" && value ? parseClock(input.dataset.typed ?? "")?.half : null;
    if (half) {
      form.elements.half.value = half;
      showChoice(form, "half");
    }
  }
  setStart(form);
}

// The start the rating uses, once both the time and AM or PM are in, kept to daylight hours.
function setStart(form) {
  const { time, half, start } = form.elements;
  start.value = "";
  if (!time.value || !half.value) return;
  const value = startFrom(time.value, half.value);
  if (value < FIRST_START || value > start.max) {
    choiceInput("time").setAttribute("aria-invalid", "true");
    showProblem("Start between 6:00 AM and 6:00 PM, so there's daylight for the hike.");
    return;
  }
  choiceInput("time").removeAttribute("aria-invalid");
  start.value = value;
}

// For today, moves the start time up to the next quarter hour if it has already passed, and says so.
function limitStart(form) {
  const input = form.elements.start;
  input.min = isToday(form.elements.day.value) && earliestToday() > FIRST_START ? earliestToday() : FIRST_START;
  if (input.value && input.value < input.min) {
    input.value = input.min;
    const [h, m] = input.min.split(":").map(Number);
    form.elements.time.value = `${h % 12 || 12}:${String(m).padStart(2, "0")}`;
    form.elements.half.value = h >= 12 ? "pm" : "am";
    showChoice(form, "time");
    showChoice(form, "half");
    showProblem(`That time has passed today, so the start is the next one ahead: ${clock(`2000-01-01T${input.min}`)}.`);
  }
}

function missingChoices(form) {
  const missing = PLAN_ORDER.filter((key) => !form.elements[key].value);
  // A time and AM or PM that are both in but outside daylight hours still leave the start missing.
  return missing.length || form.elements.start.value ? missing : ["time"];
}

// Each part opens a list of its choices under it, drawn in the plan card's own colors, so it reads
// as a dropdown whether or not someone thinks to type. Typing narrows the list and finishes the
// first matching choice in place ("hi" shows "hiking"), so Enter or Tab takes it; a start time can be
// any time typed, the list being only a shortcut. Picking or pressing Enter moves on to the next part
// still empty. Arrow keys move through the list and Escape closes it, putting the part back as it was.
function setUpPlanSentence(form, replan) {
  const menu = el("ul", { class: "plan-menu", id: "plan-menu", role: "listbox", hidden: "" });
  form.append(menu);
  let open = null;      // the part whose list is showing
  let active = -1;      // the highlighted item in it
  let moved = false;    // whether the arrow keys chose that item, rather than typing

  const items = () => [...menu.querySelectorAll("[role=option]")];
  const highlight = (index) => {
    const all = items();
    active = index < 0 || !all.length ? -1 : Math.min(index, all.length - 1);
    all.forEach((item, i) => item.classList.toggle("active", i === active));
    const input = choiceInput(open);
    if (active >= 0) {
      input.setAttribute("aria-activedescendant", all[active].id);
      all[active].scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  };

  // The choices whose words start with what's typed, or all of them when nothing new is typed.
  const listFor = (key, typed) => {
    const options = PLAN_CHOICES[key].options;
    const words = typed.trim().toLowerCase();
    if (!words || words === choiceLabel(key, form.elements[key].value).toLowerCase()) return options;
    if (key === "time") return options.filter(([, label]) => label.startsWith(words.replace(/[^\d:]/g, "")));
    return options.filter(([, label]) => label.split(" ").some((w) => w.startsWith(words)) || label.startsWith(words));
  };

  const fill = (key, typed) => {
    const current = form.elements[key].value;
    const shown = listFor(key, typed);
    menu.className = key === "time" ? "plan-menu plan-menu-times" : "plan-menu";
    menu.replaceChildren(...[
      key === "time" ? el("li", { class: "plan-menu-note", role: "presentation" }, "Type any time, like 8:45, or pick one") : null,
      ...shown.map(([value, label], i) => {
        const item = el("li", { id: `plan-option-${i}`, role: "option", "aria-selected": String(value === current) }, label);
        item.addEventListener("mousedown", (event) => event.preventDefault());   // keeps focus in the box
        item.addEventListener("click", () => choose(key, label));
        return item;
      }),
      !shown.length && key !== "time" ? el("li", { class: "plan-menu-note", role: "presentation" }, "No choice starts like that") : null,
    ].filter(Boolean));
    const selected = shown.findIndex(([value]) => value === current);
    highlight(typed.trim() && shown.length ? 0 : selected);
  };

  const place = (input) => {
    menu.hidden = false;
    const box = form.getBoundingClientRect();
    const at = input.getBoundingClientRect();
    menu.style.minWidth = `${Math.max(at.width, 160)}px`;
    menu.style.top = `${at.bottom - box.top + 4}px`;
    menu.style.left = `${Math.max(0, Math.min(at.left - box.left, box.width - menu.offsetWidth))}px`;
  };

  const show = (key) => {
    const input = choiceInput(key);
    open = key;
    moved = false;
    input.setAttribute("aria-expanded", "true");
    fill(key, "");
    place(input);
  };

  const hide = () => {
    if (!open) return;
    const input = choiceInput(open);
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    menu.hidden = true;
    open = null;
    active = -1;
  };

  // Reads the part's text as its choice, unless it already shows that choice, and re-rates.
  const commit = (key) => {
    const input = choiceInput(key);
    if (input.value === choiceLabel(key, form.elements[key].value) && input.getAttribute("aria-invalid") !== "true") return;
    input.dataset.typed = input.value.trim().toLowerCase();   // before it's rewritten as the choice's words
    readChoice(form, key);
    replan();
  };

  // After a pick, on to the next part that's still empty, or out of the sentence when all are in.
  const next = (key) => {
    const after = [...PLAN_ORDER.slice(PLAN_ORDER.indexOf(key) + 1), ...PLAN_ORDER.slice(0, PLAN_ORDER.indexOf(key))];
    const empty = after.find((k) => !form.elements[k].value);
    if (empty && form.elements[key].value) choiceInput(empty).focus();
    else choiceInput(key).blur();
  };

  const choose = (key, label) => {
    const input = choiceInput(key);
    input.value = label;
    hide();
    commit(key);
    next(key);
  };

  for (const key of PLAN_ORDER) {
    const input = choiceInput(key);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-controls", "plan-menu");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-autocomplete", key === "time" ? "list" : "both");
    input.addEventListener("focus", () => { input.dataset.was = input.value; input.select(); show(key); });
    input.addEventListener("click", () => { if (open !== key) show(key); });
    input.addEventListener("blur", () => { hide(); commit(key); });
    input.addEventListener("change", () => commit(key));
    input.addEventListener("input", (event) => {
      moved = false;
      if (open !== key) show(key);
      const typed = input.value;
      // Finish the first choice that starts with what's typed, selected so more typing replaces it.
      if (key !== "time" && event.inputType?.startsWith("insert") && typed.trim()) {
        const match = PLAN_CHOICES[key].options.find(([, label]) => label.startsWith(typed.toLowerCase()));
        if (match) {
          input.value = match[1];
          input.setSelectionRange(typed.length, match[1].length);
        }
      }
      fill(key, typed);
      fitChoice(input);
      place(input);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (open !== key) show(key);
        else highlight(event.key === "ArrowDown" ? active + 1 : Math.max(0, active - 1));
        moved = true;
      } else if (event.key === "Enter") {
        event.preventDefault();
        const item = items()[active];
        // A typed time is taken as typed ("8:45"), unless an arrow key picked from the list.
        const ownTime = key === "time" && !moved && input.value.trim() && matchChoice("time", input.value) !== null;
        if (item && !ownTime) choose(key, item.textContent);
        else { hide(); commit(key); next(key); }
      } else if (event.key === "Escape" && open === key) {
        event.preventDefault();
        input.value = input.dataset.was ?? "";
        fitChoice(input);
        hide();
      } else if (event.key === "Tab" && open === key) {
        hide();   // the blur that follows reads what's in the box, completion included
      }
    });
  }
  window.addEventListener("resize", () => { if (open) place(choiceInput(open)); });
  form.addEventListener("submit", (event) => event.preventDefault());
}

// One dropdown for every built hike, summits first, then ponds and lakes, each in A to Z order by the
// mountain's own name, so Mount Washington sorts under W.
const sortName = (name) => name.replace(/^(Mount|Mt\.?)\s+/i, "");

function renderPicker(hikes, current) {
  const nav = document.getElementById("hike-picker");
  nav.hidden = hikes.length === 0;
  const group = (kind, label) => {
    const list = hikes.filter((h) => h.kind === kind)
      .sort((a, b) => sortName(a.name).localeCompare(sortName(b.name), "en", { sensitivity: "base" }));
    return list.length ? el("optgroup", { label }, list.map((h) =>
      el("option", { value: h.id, ...(h.id === current ? { selected: "" } : {}) }, h.name))) : null;
  };
  const select = el("select", { id: "hike-select" }, group("summit", "Summits"), group("water", "Ponds, lakes and waterfalls"));
  select.addEventListener("change", () => { location.search = `?hike=${encodeURIComponent(select.value)}`; });
  nav.replaceChildren(el("label", { for: "hike-select" }, "Hike"), select);
}

// Counts this visit as new or returning, at most once a day per browser. The browser keeps only the
// date of its last visit: no ID and no cookie. Opening the site once with ?count=off stops counting
// that browser (for your own visits); ?count=on starts again.
const LAST_VISIT_KEY = "last-visit";
const NO_COUNT_KEY = "no-count";
const HIKES_OPENED_KEY = "hikes-opened";   // today's date and the hikes opened on it

function localDate() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function sendCount(path, data) {
  const body = JSON.stringify(data);
  if (!navigator.sendBeacon?.(path, new Blob([body], { type: "application/json" }))) {
    fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true })
      .catch(() => {});
  }
}

function countVisit() {
  try {
    const choice = new URLSearchParams(location.search).get("count");
    if (choice === "off") localStorage.setItem(NO_COUNT_KEY, "1");
    if (choice === "on") localStorage.removeItem(NO_COUNT_KEY);
    if (localStorage.getItem(NO_COUNT_KEY)) return;
    const today = localDate();
    const last = localStorage.getItem(LAST_VISIT_KEY);
    if (last === today) return;
    localStorage.setItem(LAST_VISIT_KEY, today);
    sendCount("/v1/visits", { kind: last ? "returning" : "new" });
  } catch {}  // storage blocked (private mode, strict settings): don't count rather than guess
}

// Counts a hike being opened, at most once a day per browser for each hike, the same way.
function countHikeView(hikeId) {
  try {
    if (localStorage.getItem(NO_COUNT_KEY)) return;
    const today = localDate();
    const saved = JSON.parse(localStorage.getItem(HIKES_OPENED_KEY) ?? "null");
    const opened = saved?.date === today ? saved.hikes : [];
    if (opened.includes(hikeId)) return;
    localStorage.setItem(HIKES_OPENED_KEY, JSON.stringify({ date: today, hikes: [...opened, hikeId] }));
    sendCount("/v1/hike-views", { hike: hikeId });
  } catch {}
}

async function start() {
  registerOffline();
  renderSavedLink();
  loadKit();
  countVisit();
  renderWeekendStrip();
  let loaded;
  try {
    loaded = await loadPeak();
  } catch (error) {
    document.getElementById("peak-name").textContent = "Hike data didn't load";
    document.getElementById("sample-note").textContent = error.message;
    return;
  }
  allHikes = loaded.hikes;
  renderPicker(loaded.hikes, loaded.current);
  if (loaded.current) countHikeView(loaded.current);
  if (loaded.down) {
    showWeatherDown(loaded.down);
    return;
  }
  peak = { ...loaded.data, id: loaded.current ?? "sample" };
  renderHeader();
  renderNow();
  renderBands();
  renderReportLine();
  renderAllTrailsLine();
  renderForecast();
  renderRoute();
  renderHikeSafe();
  renderSummitForecast();
  renderLore();
  renderDays();
  buildScene();

  setUpBlazes();
  setUpWidgets();
  renderPeakListsWidget();
  setUpDrawers();
  document.getElementById("share-plan").addEventListener("click", shareMyPlan);
  setUpTripDetails();
  setUpEssentials();
  document.getElementById("save-plan").addEventListener("click", saveForTrail);
  document.getElementById("tribute-seal").replaceChildren(oldManSeal("LIVE FREE OR HIKE · NEW HAMPSHIRE ·"));
  const form = document.getElementById("plan-form");
  const usual = restoreFields(form);
  for (const key of PLAN_ORDER) showChoice(form, key);
  document.fonts?.ready.then(fitPlanChoices);   // widths change once the web fonts arrive
  setUpInfoButtons();
  // Any change to the plan re-rates it once every part is filled in; until then nothing is rated.
  // Weight and heat sit in the water card, outside the sentence, so their changes are caught separately.
  let theirs = usual;   // the plan is the hiker's own once restored from last time or changed
  const replan = () => {
    limitStart(form);
    rememberFields(form);
    if (theirs) rememberFields(form, USUAL_PLAN, "usual-");
    const missing = missingChoices(form);
    if (missing.length) {
      renderPending(form, missing);
      conditionAlerts(form);
    } else checkTrip(form);
  };
  // once someone changes a part of the sentence, it's their plan rather than our starting point
  setUpPlanSentence(form, () => {
    theirs = true;
    document.getElementById("plan-typical").hidden = true;
    replan();
  });
  fillTypicalPlan(form, usual);
  form.elements.weight.addEventListener("change", replan);
  form.elements.heat.addEventListener("change", replan);
  replan();
}

start();
