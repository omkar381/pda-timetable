// Service worker of the installable app (PWA). The app shell is kept so it opens without a network;
// data (/api/...) is never cached, so nobody sees stale leave balances or approvals.
const CACHE = "pda-shell-v2.8.0";
const SHELL = ["/", "/static/style.css", "/static/config.js", "/static/app.js", "/static/grid.js", "/static/icons.js", "/static/leave.js", "/static/insight.js", "/static/seating.js",
  "/static/brand/pda-emblem.png", "/static/brand/icon-192.png", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

// Network first (updates show at once); the cached copy only when offline.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  e.respondWith(
    fetch(e.request).then((r) => {
      if (r.ok && (SHELL.includes(url.pathname) || (url.pathname.startsWith("/static/") && !url.pathname.startsWith("/static/manual/")))) {
        const copy = r.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
      }
      return r;
    }).catch(() => caches.match(e.request).then((m) => m || (e.request.mode === "navigate" ? caches.match("/") : Response.error()))),
  );
});
