// Service worker of the installable app (PWA). The app shell is kept so it opens without a network;
// data (/api/...) is never cached, so nobody sees stale leave balances or approvals.
const CACHE = "pda-shell-v2.11.4";
const SHELL = ["/", "/static/style.css", "/static/config.js", "/static/install.js", "/static/app.js", "/static/grid.js", "/static/icons.js", "/static/leave.js", "/static/inbox.js", "/static/phone.js", "/static/phone.css", "/static/fonts/mona-sans.woff2", "/static/insight.js", "/static/seating.js", "/static/golive.js", "/static/desk.js",
  "/static/brand/pda-emblem.png", "/static/brand/icon-192.png", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

// Network first (updates show at once); the kept copy when there is no network. When the server does not answer the page itself within a few
// seconds (a sleeping server, a weak signal), the whole page comes from the copy, so that old and new files are never mixed.
const WAIT = 4000;
let slowUntil = 0;
// ignoreVary: the server marks its files "Vary: Origin" when other websites may use it, and a script asks with an Origin that the kept copy was not asked with
const kept = (req) => caches.match(req, { ignoreSearch: true, ignoreVary: true }).then((m) => m || (req.mode === "navigate" ? caches.match("/") : undefined));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  const inShell = SHELL.includes(url.pathname), page = e.request.mode === "navigate" && url.pathname === "/";
  const net = fetch(e.request).then((r) => {
    if (r.ok && (inShell || (url.pathname.startsWith("/static/") && !url.pathname.startsWith("/static/manual/")))) {
      const copy = r.clone();
      e.waitUntil(caches.open(CACHE).then((c) => c.put(e.request, copy)));
    }
    return r;
  });
  const offline = () => kept(e.request).then((m) => m || Response.error());
  if (inShell && !page && Date.now() < slowUntil) {
    net.catch(() => {});
    e.respondWith(kept(e.request).then((m) => m || net));
    return;
  }
  if (!page) return e.respondWith(net.catch(offline));
  e.respondWith(Promise.race([net.then((r) => { slowUntil = 0; return r; }), new Promise((done) => setTimeout(done, WAIT))]).catch(offline).then(async (r) => {
    if (r) return r;
    slowUntil = Date.now() + 60000;
    net.catch(() => {});
    return (await kept(e.request)) || net;
  }));
});

// A message from the server (app/push.py), shown also while the app is closed.
self.addEventListener("push", (e) => {
  let m = {};
  try { m = e.data.json(); } catch { /* an empty message still has to show something */ }
  e.waitUntil(self.registration.showNotification(m.title || "PDA Timetable", { body: m.body || "Open the app to see what is new.", icon: "/static/brand/icon-192.png", badge: "/static/brand/badge-96.png", data: { link: m.link || "#/" } }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const link = String(e.notification.data?.link || "#/"), to = "/" + (link.startsWith("#/") ? link : "#/"); // only pages of this app
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (open) => {
    const c = open.find((x) => new URL(x.url).pathname === "/");
    if (!c) return self.clients.openWindow(to);
    await c.focus().catch(() => {});
    c.postMessage({ open: to.slice(1) });
  }));
});
