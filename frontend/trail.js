// Saved hikes, for the trail: each plan saved from the hike page (see "take it on the trail" in
// app.js), with the first-aid guide. Everything here comes from this phone, so it works with no signal.
const SAVED_KEY = "saved-hikes";

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

function readSaved() {
  try {
    return JSON.parse(localStorage.getItem(SAVED_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function forget(id) {
  try {
    localStorage.setItem(SAVED_KEY, JSON.stringify(readSaved().filter((s) => s.id !== id)));
  } catch {
    // nothing more to do: the list stays as it was
  }
  render();
}

function savedWhen(iso) {
  return new Date(iso).toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function badge(level, text) {
  return el("span", { class: `badge level-${level}` }, text);
}

function hikeCard(s) {
  const remove = el("button", { type: "button", class: "link-button" }, "Remove");
  remove.addEventListener("click", () => forget(s.id));
  return el("article", { class: "saved-hike" },
    el("header", { class: "saved-head" },
      el("div", {},
        el("h2", {}, s.hike),
        el("p", { class: "saved-when" }, `${s.date} · saved ${savedWhen(s.saved_at)}. Conditions may have changed since.`)),
      badge(s.level, s.rating)),
    el("dl", { class: "saved-times" },
      ...[["Start", s.start], ["Back by", s.back_by], ["Sunset", s.sunset], ["Latest safe start", s.latest_start]]
        .map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value)))),
    el("p", { class: "saved-call" }, `If you're not back by ${s.call_by}, whoever has your plan should call 911.`),
    el("p", { class: "saved-plan" }, s.plan),
    s.reasons.length ? el("ul", { class: "saved-reasons" }, s.reasons.map((r) => el("li", {}, r))) : null,
    el("h3", {}, "Section by section"),
    el("ol", { class: "saved-sections" }, s.sections.map((x) =>
      el("li", {},
        el("div", { class: "saved-section-head" },
          el("strong", {}, x.name), badge(x.level, x.rating)),
        el("p", {}, [`Reach it about ${x.reach}`, x.miles ? `${x.miles.toFixed(1)} mi` : null, x.footing].filter(Boolean).join(" · ")),
        x.note ? el("p", { class: "saved-note" }, x.note) : null))),
    s.water ? el("p", { class: "saved-water" }, el("strong", {}, "Water: "), s.water) : null,
    s.backup ? el("p", { class: "saved-planb" }, el("strong", {}, "Backup hike: "),
      `${s.backup.name}${s.backup.first_trail ? `, starting on the ${s.backup.first_trail}` : ""}. `,
      el("a", { href: s.backup.directions }, "Directions")) : null,
    s.plan_b ? el("p", { class: "saved-planb" }, el("strong", {}, "Plan B: "), `${s.plan_b.name}, ${s.plan_b.drive_min} min from the trailhead. `,
      el("a", { href: s.plan_b.directions }, "Directions")) : null,
    el("p", { class: "saved-links" },
      el("a", { href: s.url }, "Open the live forecast"),
      s.reports ? el("a", { href: s.reports, target: "_blank", rel: "noopener" }, "Hiker reports") : null,
      remove));
}

function render() {
  const saved = readSaved();
  document.getElementById("saved").replaceChildren(...(saved.length ? saved.map(hikeCard)
    : [el("p", { class: "saved-empty" }, "No saved hikes yet. Plan a hike, then tap ", el("strong", {}, "Save for the trail"),
      " to keep it on this phone for when there's no signal. ", el("a", { href: "/" }, "Plan a hike"))]));
}

function showSignal() {
  document.getElementById("trail-offline").hidden = navigator.onLine;
}

async function loadKit() {
  try {
    const response = await fetch("first-aid.html");
    if (response.ok) document.getElementById("kit").innerHTML = await response.text();
  } catch {
    // the short line already on the page stays
  }
}

navigator.serviceWorker?.register("sw.js").catch(() => {});
render();
showSignal();
loadKit();
window.addEventListener("online", showSignal);
window.addEventListener("offline", showSignal);
