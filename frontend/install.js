// A gentle offer to put the site on the home screen, from the second day someone visits: an Install
// button where the browser can install it, and the two taps to do it on an iPhone. Once installed or
// dismissed, it never shows again. Everything it remembers stays on the device.
(() => {
  const DAYS_KEY = "visit-days";          // the first two days this browser opened the site
  const DISMISSED_KEY = "install-dismissed";
  navigator.serviceWorker?.register("/sw.js").catch(() => {});
  let returning;
  try {
    if (matchMedia("(display-mode: standalone)").matches || navigator.standalone) return;
    if (localStorage.getItem(DISMISSED_KEY)) return;
    const now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    const days = JSON.parse(localStorage.getItem(DAYS_KEY) ?? "[]");
    if (!days.includes(today) && days.length < 2) localStorage.setItem(DAYS_KEY, JSON.stringify([...days, today]));
    returning = days.length >= 1 && (days.length >= 2 || !days.includes(today));
  } catch {
    return;   // storage blocked: don't nag every visit
  }
  if (!returning) return;

  const iphone = /iphone|ipad|ipod/i.test(navigator.userAgent) && !/crios|fxios|edgios/i.test(navigator.userAgent);
  function show(text, action) {
    const bar = document.createElement("aside");
    bar.className = "install-bar";
    bar.setAttribute("aria-label", "Add to home screen");
    const words = document.createElement("p");
    words.textContent = text;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "install-close";
    close.setAttribute("aria-label", "No thanks");
    close.textContent = "×";
    close.addEventListener("click", () => {
      try { localStorage.setItem(DISMISSED_KEY, "1"); } catch { /* storage is off */ }
      bar.remove();
    });
    bar.append(words, ...(action ? [action] : []), close);
    document.body.append(bar);
  }

  if (iphone) {
    const start = () => show("Keep Live Free or Hike on your home screen: tap Share, then Add to Home Screen.");
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
    return;
  }
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    const install = document.createElement("button");
    install.type = "button";
    install.className = "install-go";
    install.textContent = "Add to home screen";
    install.addEventListener("click", async () => {
      event.prompt();
      await event.userChoice.catch(() => null);
      document.querySelector(".install-bar")?.remove();
    });
    show("Check conditions in one tap: keep Live Free or Hike on your home screen.", install);
  });
})();
