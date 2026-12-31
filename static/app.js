import { h, names, entityGrid, collegeGrid, printHeader, signatures } from "./grid.js";
import { icon } from "./icons.js";
import * as LV from "./leave.js";
import * as AN from "./insight.js";
import * as SEAT from "./seating.js";
import * as IN from "./inbox.js";
import * as PH from "./phone.js";
import * as GO from "./golive.js";
import * as DK from "./desk.js";

/* ====================================================================== basics */
const $main = document.getElementById("main");
const $top = document.getElementById("top");
const $brand = document.getElementById("brandbar");
const $menu = document.getElementById("menubar");
const $foot = document.getElementById("foot");
let ME = null;
let VERSION = "";
let T = null; // current term {id, name, revision, data, saved}
let CTX = null; // {termId, termName} for the sidebar
let NAV = "";

const COLLEGE = {
  short: "PDA College of Engineering",
  name: "Poojya Doddappa Appa College of Engineering, Kalaburagi",
  dept: "Department of Computer Science & Engineering",
};

class ApiError extends Error {
  constructor(status, body) {
    super(body?.detail || `Request failed (${status})`);
    this.status = status;
    this.errors = body?.errors || [];
  }
}

const API_BASE = ((window.TT_CONFIG && window.TT_CONFIG.apiBase) || "").replace(/\/+$/, "");
const TOKEN_KEY = "tt_token";
const getToken = () => sessionStorage.getItem(TOKEN_KEY);
const setToken = (t) => (t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY));

function authHeaders() {
  const h = { "X-TT": "1" };
  const t = getToken();
  if (t) h.Authorization = `Bearer ${t}`;
  return h;
}

async function api(method, url, body, isForm = false) {
  const opt = { method, headers: authHeaders(), credentials: API_BASE ? "include" : "same-origin" };
  url = API_BASE + url;
  if (body !== undefined) {
    if (isForm) opt.body = body;
    else {
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
  }
  let r;
  try {
    r = await fetch(url, opt);
  } catch {
    throw new ApiError(0, { detail: "Cannot reach the server. Check the network connection." });
  }
  let data = null;
  if ((r.headers.get("content-type") || "").includes("application/json")) data = await r.json();
  if (r.status === 401 && !url.endsWith("/api/login")) {
    ME = null;
    wanted();
    setToken(null);
    location.hash = "#/login";
    throw new ApiError(401, data);
  }
  if (!r.ok) {
    let detail = data?.detail;
    if (Array.isArray(detail)) detail = detail.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ");
    throw new ApiError(r.status, { ...(data || {}), detail });
  }
  return data;
}

function toast(msg, err = false) {
  const t = h("div", { class: "toast" + (err ? " err" : "") }, icon(err ? "alert" : "check", 16), h("div", null, msg));
  document.getElementById("toast").appendChild(t);
  setTimeout(() => t.remove(), err ? 9000 : 4200);
}

function showError(e) {
  if (e instanceof ApiError && e.status === 401) return;
  if (e.errors && e.errors.length) {
    modal("Please fix these problems", h("div", null, h("p", { class: "muted" }, e.message), h("ul", { class: "issues" }, e.errors.slice(0, 100).map((x) => h("li", { class: "error" }, icon("alert", 15), h("span", null, x))))));
  } else toast(e.message || String(e), true);
}

async function guarded(fn) {
  try {
    return await fn();
  } catch (e) {
    showError(e);
  }
}

function modal(title, content, buttons = [{ label: "Close" }], wide = false) {
  return new Promise((resolve) => {
    const back = h("div", { class: "modal-back" });
    const close = (v) => {
      back.remove();
      document.removeEventListener("keydown", esc);
      resolve(v);
    };
    const esc = (e) => e.key === "Escape" && close(null);
    document.addEventListener("keydown", esc);
    const box = h(
      "div",
      { class: "modal" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true" },
      h("div", { class: "mh" }, h("h3", null, title)),
      h("div", { class: "mb" }, content),
      h("div", { class: "mf" }, buttons.map((b) => h("button", { class: b.primary ? "primary" : b.danger ? "danger" : "", onclick: () => close(b.value ?? b.label) }, b.icon ? icon(b.icon, 15) : null, b.label))),
    );
    back.addEventListener("mousedown", (e) => e.target === back && close(null));
    back.appendChild(box);
    document.body.appendChild(back);
    const first = box.querySelector(".mb input, .mb select, .mb textarea");
    if (first) first.focus();
  });
}

async function confirmBox(text, label = "Confirm", danger = false) {
  const v = await modal("Please confirm", h("p", { style: "margin:0" }, text), [{ label: "Cancel", value: false }, { label, value: true, primary: !danger, danger }]);
  return v === true;
}

async function prompt(title, label, value = "") {
  const inp = h("input", { type: "text", value, style: "width:100%" });
  inp.addEventListener("keydown", (e) => e.key === "Enter" && inp.closest(".modal").querySelector("button.primary").click());
  const v = await modal(title, h("label", { class: "field" }, label, inp), [{ label: "Cancel", value: null }, { label: "Save", value: "ok", primary: true }]);
  return v === "ok" ? inp.value.trim() : null;
}

// Downloads go through fetch so the login token is sent (works on any host).
async function download(url, body = null) { // with a body: a POST whose answer is the file
  toast("Preparing your download…");
  try {
    const r = await fetch(API_BASE + url, { ...(body ? { method: "POST", body: JSON.stringify(body) } : {}), headers: { ...authHeaders(), ...(body ? { "Content-Type": "application/json", "X-TT": "1" } : {}) }, credentials: API_BASE ? "include" : "same-origin" });
    if (!r.ok) {
      let msg = `Download failed (${r.status})`;
      try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
      throw new Error(msg);
    }
    const blob = await r.blob();
    const cd = r.headers.get("content-disposition") || "";
    const m = cd.match(/filename="?([^";]+)"?/i);
    const name = m ? m[1] : url.split("/").pop().split("?")[0];
    const desk = window.pywebview && window.pywebview.api && window.pywebview.api.save_file;
    if (desk) {
      // installed desktop app: native "Save as" dialog, opens in the Downloads folder
      const b64 = await new Promise((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(String(fr.result).split(",")[1]);
        fr.onerror = rej;
        fr.readAsDataURL(blob);
      });
      const path = await window.pywebview.api.save_file(name, b64);
      if (!path) return;
      const v = await modal("File saved", h("div", null, h("p", { style: "margin:0 0 6px" }, "Saved to:"), h("code", { style: "word-break:break-all" }, path)),
        [{ label: "Close", value: null }, { label: "Show in folder", value: "folder" }, { label: "Open file", value: "open", primary: true }]);
      if (v === "open") window.pywebview.api.open_file(path);
      if (v === "folder") window.pywebview.api.show_in_folder(path);
      return true;
    }
    const href = URL.createObjectURL(blob);
    const a = h("a", { href, download: name });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 30000);
    return true;
  } catch (e) {
    toast(e.message, true);
  }
}

function pickFile(accept) {
  return new Promise((resolve) => {
    const inp = h("input", { type: "file", accept, style: "display:none" });
    inp.addEventListener("change", () => resolve(inp.files[0] || null));
    document.body.appendChild(inp);
    inp.click();
    setTimeout(() => inp.remove(), 60000);
  });
}

const uid = (p) => `${p}_${Math.random().toString(16).slice(2, 12)}`;
const canEdit = () => ME && ["editor", "admin", "superadmin"].includes(ME.role);
const isAdmin = () => ME && ["admin", "superadmin"].includes(ME.role);
const ROLE_LABEL = { superadmin: "Super admin", admin: "Admin (HOD)", principal: "Principal", editor: "Editor", viewer: "Viewer", faculty: "Faculty" };
const isLeaveOffice = () => ME && ["admin", "superadmin", "principal"].includes(ME.role);
const isFaculty = () => ME && ME.role === "faculty";
const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "");
const slotName = (st, d, p) => `${st.days[d] ?? "?"} · P${st.periods[p]?.label ?? p + 1}`;

/** A button. While its work is going on (a slow connection), further presses do nothing: a request is never sent twice. */
function btn(label, ic, onclick, cls = "", extra = {}) {
  const b = h("button", { class: cls, ...extra }, ic ? icon(ic, 16) : null, label);
  if (onclick) b.addEventListener("click", (e) => {
    if (b.getAttribute("aria-busy") === "true") return;
    const work = onclick(e);
    if (typeof work?.finally !== "function") return;
    b.setAttribute("aria-busy", "true");
    const done = () => b.removeAttribute("aria-busy");
    work.then(done, (err) => { done(); throw err; });
  });
  return b;
}

function pageHead(title, sub, actions = [], badges = []) {
  return h("div", { class: "pagehead" }, h("div", { class: "titles" }, h("h1", null, title, badges), sub ? h("p", null, sub) : null), h("div", { class: "actions" }, actions));
}

function card(title, sub, body, actions = null) {
  return h("div", { class: "card" }, title ? h("div", { class: "card-h" }, h("div", { class: "grow" }, h("h2", null, title), sub ? h("div", { class: "sub" }, sub) : null), actions) : null, body);
}

function callout(text, kind = "", ic = "info") {
  return h("div", { class: "callout " + kind }, icon(ic, 18), h("div", null, text));
}

function badge(text, kind = "neutral", withDot = false) {
  return h("span", { class: "badge " + kind }, withDot ? h("span", { class: "dot" }) : null, text);
}

function statusBadge(s) {
  return badge(s === "final" ? "Final" : s === "tentative" ? "Tentative" : "Draft", s === "final" ? "ok" : s === "tentative" ? "warn" : "neutral", true);
}

function menu(anchorBtn, items) {
  const wrap = h("span", { class: "menu-wrap" });
  let open = null;
  const close = () => {
    open?.remove();
    open = null;
    document.removeEventListener("mousedown", outside);
  };
  const outside = (e) => !wrap.contains(e.target) && close();
  anchorBtn.addEventListener("click", () => {
    if (open) return close();
    open = h("div", { class: "menu" }, items.map((it) =>
      it === "-" ? h("div", { class: "sep" }) : h("div", { class: "mi" + (it.danger ? " danger" : ""), onclick: () => { close(); it.run(); } }, icon(it.icon || "file", 16), h("div", null, h("b", null, it.label), it.sub ? h("span", null, it.sub) : null))));
    wrap.appendChild(open);
    setTimeout(() => document.addEventListener("mousedown", outside), 0);
  });
  wrap.appendChild(anchorBtn);
  return wrap;
}

LV.init({ api, toast, guarded, modal, confirmBox, prompt, download, btn, pageHead, card, callout, badge, menu, fmtTime, authHeaders,
  apiBase: API_BASE, me: () => ME, setNav: (k) => { NAV = k; }, renderSide: () => renderSide(), setCrumbs: (x) => setCrumbs(x), main: $main, pushed: () => IN.pushed() });

const desktop = () => !!window.pywebview;
IN.init({ api, toast, guarded, confirmBox, btn, pageHead, card, callout, badge, fmtTime, installApp: () => installApp(), isIOS: () => isIOS(), isStandalone: () => isStandalone(), desktop,
  me: () => ME, setNav: (k) => { NAV = k; }, renderSide: () => renderSide(), setCrumbs: (x) => setCrumbs(x), main: $main });
PH.init({ api, toast, guarded, btn, download, me: () => ME, version: () => VERSION, isPhone: () => isPhone(), isIOS: () => isIOS(), isStandalone: () => isStandalone(), canInstall: () => !!INSTALL_PROMPT || isPhone(), installApp: () => installApp(),
  route: () => route(), logout: () => logout(), setToken, minutes: (t) => periodMinutes(t), loadDay: () => DAY.load(), saveDay: (x) => DAY.save(x.my, x.leave, x.covers, x.days) });
AN.init({ api, guarded, btn, pageHead, card, callout, badge, download });
DK.init({ api, guarded, btn, pageHead, card, callout, badge, confirmBox, toast, setCrumbs, renderSide: () => renderSide(), setNav: (k) => (NAV = k), me: () => ME, isAdmin: () => isAdmin(), main: $main });
GO.init({ api, guarded, btn, pageHead, card, callout, confirmBox, toast, download, recount: () => { IN.forget(); renderSide(); LV.poll(); } });
SEAT.init({ api, toast, guarded, modal, confirmBox, btn, pageHead, card, callout, download, fmtTime, canEdit: () => canEdit() });

// Installable app (PWA): the faculty can add it to the phone's home screen.
if ("serviceWorker" in navigator && (location.protocol === "https:" || ["localhost", "127.0.0.1"].includes(location.hostname))) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}
// A pressed message opens its page in the window that is already there.
navigator.serviceWorker?.addEventListener("message", (e) => { const to = e.data?.open; if (typeof to === "string" && to.startsWith("#/")) { if (location.hash === to) route(); else location.hash = to; } });
// Phones do not always offer installation by themselves (iPhone never does), so the page shows its own button.
let INSTALL_PROMPT = window.TT_INSTALL || null; // caught by install.js before this file was ready
const isStandalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isPhone = () => /android|iphone|ipad|ipod|mobile/i.test(navigator.userAgent) || isIOS();
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  INSTALL_PROMPT = e;
});
window.addEventListener("appinstalled", () => {
  INSTALL_PROMPT = null;
  document.querySelectorAll(".install-app").forEach((b) => (b.hidden = true));
  toast("The app is installed. Open it from your home screen.");
});
async function installApp() {
  if (INSTALL_PROMPT) {
    const p = INSTALL_PROMPT;
    INSTALL_PROMPT = null;
    await p.prompt();
    await p.userChoice.catch(() => null);
    return;
  }
  const step = (n, t) => h("tr", null, h("td", { style: "width:28px;vertical-align:top" }, h("b", null, n + ".")), h("td", null, t));
  const steps = isIOS()
    ? [step(1, "Open this page in Safari."), step(2, h("span", null, "Tap the ", h("b", null, "Share"), " button (the square with an arrow) at the bottom.")),
      step(3, h("span", null, "Choose ", h("b", null, "Add to Home Screen"), ", then ", h("b", null, "Add"), "."))]
    : !isPhone() ? [step(1, "Open this page in Google Chrome or Microsoft Edge."),
      step(2, h("span", null, "Chrome: ", h("b", null, "⋮"), " at the top right, ", h("b", null, "Cast, save and share"), ", then ", h("b", null, "Install page as app"), ".")),
      step(3, h("span", null, "Edge: ", h("b", null, "…"), " at the top right, ", h("b", null, "Apps"), ", then ", h("b", null, "Install this site as an app"), ".")),
      step(4, h("span", null, "If the menu shows ", h("b", null, "Open in app"), " instead, it is installed already."))]
    : [step(1, "Open this page in Google Chrome."), step(2, h("span", null, "Tap the ", h("b", null, "⋮"), " menu at the top right.")),
      step(3, h("span", null, "Choose ", h("b", null, "Install app"), " (or ", h("b", null, "Add to Home screen"), "), then ", h("b", null, "Install"), "."))];
  await modal(isPhone() ? "Install the app on this phone" : "Install the app on this computer", h("div", { class: "stack" },
    h("p", { style: "margin:0" }, "The app opens full screen from its own icon, like any other app."),
    h("table", { class: "data" }, h("tbody", null, steps))));
}
function installButton(cls = "sm") {
  const b = h("button", { type: "button", class: cls + " install-app", onclick: installApp }, icon("download", 15), h("span", { class: "lbl" }, "Install app"));
  b.title = "Install the app on this device";
  b.hidden = isStandalone();
  return b;
}

/* ====================================================================== shell */
const isDirty = () => T && JSON.stringify(T.data) !== T.saved;
window.addEventListener("beforeunload", (e) => {
  if (isDirty()) {
    e.preventDefault();
    e.returnValue = "";
  }
});

let lastHash = location.hash;
window.addEventListener("hashchange", async () => {
  const leavingTerm = T && !location.hash.startsWith(`#/term/${T.id}/`);
  if (leavingTerm && isDirty() && !(await confirmBox("You have unsaved changes. Leave this page without saving?", "Leave without saving", true))) {
    history.replaceState(null, "", lastHash);
    return;
  }
  if (leavingTerm) T = null;
  lastHash = location.hash;
  route();
});

function setCrumbs(items) {
  $top.replaceChildren(
    h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("span", { class: "muted" }, "You are here:"), items.map((it, i) => [
      i ? icon("chevronRight", 13) : null,
      it.href && i < items.length - 1 ? h("a", { href: it.href }, it.label) : h("span", { class: i === items.length - 1 ? "cur" : "" }, it.label),
    ])),
  );
}

function renderBrand() {
  const today = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "2-digit", month: "long", year: "numeric" });
  const userMenu = ME ? menu(h("button", { class: "sm" }, icon("user", 15), ME.username, icon("chevronDown", 13)), [
    { label: "My account", sub: `Signed in as ${ME.role}`, icon: "user", run: () => (location.hash = "#/account") },
    { label: "User manual", sub: "How to use every screen", icon: "book", run: () => window.open("/static/manual/manual.html", "_blank", "noopener") },
    "-",
    { label: "Log out", icon: "logout", run: logout },
  ]) : null;
  $brand.replaceChildren(
    h("img", { class: "emb", src: "/static/brand/pda-emblem.png", alt: "PDA College emblem" }),
    h("div", { class: "inst" },
      h("span", { class: "soc" }, "Hyderabad Karnataka Education Society's"),
      h("span", { class: "name" }, "Poojya Doddappa Appa College of Engineering, Kalaburagi"),
      h("span", { class: "app" }, h("b", null, "Timetable Management System"), "  ·  Department of Computer Science & Engineering [CSE & CSD]")),
    h("div", { class: "right" }, h("div", { class: "meta" }, h("div", null, today), ME ? h("div", null, "User: ", h("b", null, ME.username), ` (${ME.role})`) : null), installButton(), ME && !ME.must_change ? LV.bell() : null, userMenu),
  );
}

// Classic ERP menu bar: top-level items with dropdowns.
function renderSide() {
  renderBrand();
  if (!ME) {
    $menu.replaceChildren();
    return;
  }
  const open = (wrap) => {
    document.querySelectorAll("#menubar .mitem.open").forEach((x) => x !== wrap && x.classList.remove("open"));
    wrap.classList.toggle("open");
  };
  const drop = (label, ic, keys, items) => {
    const wrap = h("div", { class: "mitem" + (keys.includes(NAV) ? " on" : "") });
    const b = h("button", { "aria-haspopup": "true", onclick: (e) => { e.stopPropagation(); open(wrap); } }, icon(ic, 15), label, icon("chevronDown", 12));
    const d = h("div", { class: "drop" }, items);
    wrap.append(b);
    const sync = () => { if (wrap.classList.contains("open")) { if (!d.isConnected) wrap.append(d); } else d.remove(); };
    new MutationObserver(sync).observe(wrap, { attributes: true, attributeFilter: ["class"] });
    return wrap;
  };
  const link = (label, ic, href, key) => h("div", { class: "mitem" + (NAV === key ? " on" : "") }, h("a", { href }, icon(ic, 15), label));
  const t = CTX ? (k) => `#/term/${CTX.termId}/${k}` : null;
  const di = (k, label, ic) => h("a", { href: t(k), class: NAV === k ? "on" : "" }, icon(ic, 15), label);
  document.body.classList.toggle("fac", isFaculty()); // larger text and buttons for the teachers' three pages
  if (isFaculty()) {
    $menu.replaceChildren(link("My timetable", "calendar", "#/", "my"), link("Take a leave", "calX", "#/leave", "leave"), link("Circulars", "file", "#/circulars", "circulars"), link("Requests", "clipboard", "#/requests", "requests"), link("My account", "user", "#/account", "account"), h("span", { class: "spacer" }), searchBox());
    return;
  }
  const items = isLeaveOffice() ? [link(["Inbox", IN.count()], "check", "#/", "inbox"), CTX ? null : link("Academic terms", "home", "#/terms", "home")] : // inside a term the path above the page leads there
    [link("Home", "home", "#/", "home")];
  if (CTX) {
    items.push(
      link("Overview", "layers", t("overview"), "overview"),
      drop("Master data", "database", ["settings", "rooms", "teachers", "sections", "subjects"], [
        di("settings", "Settings & letterhead", "settings"), di("rooms", "Rooms & laboratories", "door"), di("teachers", "Faculty", "users"),
        di("sections", "Sections", "layers"), di("subjects", "Subjects (22 / 25 Series)", "book")]),
      drop("Planning", "clipboard", ["allotments", "labs", "combined", "duties"], [
        di("allotments", "Class allotment", "clipboard"), di("labs", "Lab batches", "flask"), di("combined", "Shared & fixed activities", "share"),
        di("duties", "First-year duties (other depts)", "calendar")]),
      link("Timetables", "calendar", t("timetables"), "timetables"),
      drop("Analysis", "chart", ["analysis"], AN.TABS.map(([k, l]) => h("a", { href: `${t("analysis")}/${k}` }, l))),
      drop("Examinations", "clipboard", ["tests", "seating"], [di("tests", "Examination timetables, squad & attenders", "clipboard"), di("seating", "Seating & table stickers", "grid")]),
      link("Import & export", "transfer", t("excel"), "excel"),
    );
  }
  if (isLeaveOffice()) items.push(drop("Leave", "calX", ["leave", "leave-cal", "leave-bal", "leave-rep", "leave-apply", "leave-pol"], LV.menuItems(NAV)), link("Circulars", "file", "#/circulars", "circulars"), CTX ? null : link("Requests", "clipboard", "#/requests", "requests"));
  if (isAdmin()) items.push(drop("Administration", "shield", ["users", "golive"], [h("a", { href: "#/users", class: NAV === "users" ? "on" : "" }, icon("users", 15), "Users & activity log"),
    h("a", { href: "#/golive", class: NAV === "golive" ? "on" : "" }, icon("check", 15), "Demo and real use")]));
  items.push(h("span", { class: "spacer" }), searchBox());
  $menu.classList.toggle("long", !!CTX);
  $menu.replaceChildren(...items.filter(Boolean));
}
document.addEventListener("click", () => document.querySelectorAll("#menubar .mitem.open").forEach((x) => x.classList.remove("open")));

const TERM_NAV = [
  { g: "Term" },
  { k: "overview", l: "Overview", i: "home" },
  { k: "timetables", l: "Timetables", i: "calendar" },
  { k: "analysis", l: "Analysis", i: "chart" },
  { k: "tests", l: "Examinations", i: "clipboard" },
  { k: "seating", l: "Seating & table stickers", i: "clipboard" },
  { g: "Master data" },
  { k: "settings", l: "Settings", i: "settings" },
  { k: "rooms", l: "Rooms & labs", i: "door" },
  { k: "teachers", l: "Faculty", i: "users" },
  { k: "sections", l: "Sections", i: "layers" },
  { k: "subjects", l: "Subjects", i: "book" },
  { g: "Planning" },
  { k: "allotments", l: "Class allotment", i: "clipboard" },
  { k: "labs", l: "Lab batches", i: "flask" },
  { k: "combined", l: "Shared & fixed", i: "share" },
  { k: "duties", l: "First-year duties", i: "calendar" },
  { g: "Data exchange" },
  { k: "excel", l: "Import & export", i: "transfer" },
];

function renderFoot() {
  const year = new Date().getFullYear();
  $foot.replaceChildren(
    h("span", null, `© ${year} `, h("b", null, COLLEGE.name), ` · ${COLLEGE.dept}`),
    h("span", { class: "dev" }, `Timetable Management System ${VERSION ? "v" + VERSION : ""} · Designed & developed by `, h("b", null, "Omkar Padashetty"), ", B.E. CSE, 5th Semester, Section B"),
  );
}

/** Names for screen readers: a field in a table is called after its column, a button with only a picture after its tooltip. */
function nameFields() {
  for (const x of $main.querySelectorAll("td input:not([type=hidden]):not([aria-label]), td select:not([aria-label]), td textarea:not([aria-label])")) {
    if (x.labels?.length) continue;
    const td = x.closest("td"), tr = td.parentElement, head = td.closest("table")?.tHead?.rows;
    const col = head?.length ? head[head.length - 1].cells[td.cellIndex]?.innerText.trim() : "", who = tr.querySelector("input[type=text], input:not([type])")?.value || tr.cells[0]?.innerText.trim() || "";
    if (col) x.setAttribute("aria-label", who && who !== x.value ? `${col}, ${who}`.slice(0, 120) : col);
  }
  for (const x of $main.querySelectorAll("select:not([aria-label]), input[type=date]:not([aria-label]), input[type=time]:not([aria-label]), input[type=number]:not([aria-label])")) {
    if (x.labels?.length || x.title) continue;
    const near = x.closest("tr")?.cells[0]?.innerText || x.parentElement.innerText || x.parentElement.parentElement?.innerText || "";
    x.setAttribute("aria-label", x.tagName === "SELECT" ? x.options[0]?.text || "Choose" : near.trim().split("\n")[0].slice(0, 60) || { date: "Date", time: "Time" }[x.type] || "Number");
  }
}
let naming = 0;
new MutationObserver(() => { cancelAnimationFrame(naming); naming = requestAnimationFrame(nameFields); }).observe($main, { childList: true, subtree: true });

let ROUTE_NO = 0;
let ROUTING = Promise.resolve();
// One page at a time: a slow page can never paint over the page opened after it. Pages clicked past in the meantime are skipped.
function route() {
  const turn = (ROUTE_NO += 1);
  document.body.classList.add("busy"); // the old page is greyed until the new one is there
  const before = Promise.race([ROUTING, new Promise((done) => setTimeout(done, 8000))]);
  ROUTING = before.then(() => (turn === ROUTE_NO ? showPage() : null)).catch((e) => showError(e)).finally(() => {
    if (turn === ROUTE_NO) document.body.classList.remove("busy");
  });
  return ROUTING;
}
async function showPage() {
  if (!ME && $main.querySelector(".login")) return wanted(); // the sign-in form is there already: drawing it again would wipe what is being typed
  if (!ME) {
    const copy = DAY.load();
    const asked = api("GET", "/api/me").then((me) => { ME = me; VERSION = me.version || ""; return "in"; }, (e) => (e.status === 0 ? "offline" : "out"));
    // a sleeping server or a weak signal: after a few seconds the saved day is shown, and the real page follows as soon as the server answers
    const now = await (copy ? Promise.race([asked, new Promise((done) => setTimeout(() => done("slow"), PH.resting() ? 0 : 5000))]) : asked);
    if (now === "slow") asked.then((x) => x !== "offline" && route());
    if (now === "slow" || now === "offline") return viewOffline(copy, PH.resting() ? PH.resting().slow : now === "slow");
    if (now === "in") IN.syncPush();
  }
  document.body.classList.remove("nonet");
  const parts = (location.hash || "#/").slice(2).split("/");
  LV.bump(); // a slow leave page never paints over the page opened after it
  document.body.classList.toggle("bare", !ME);
  renderFoot();
  if (!ME) { wanted(); return viewLogin(); }
  const page = ROUTE_NO, alive = () => page === ROUTE_NO;
  if (PH.on()) { CTX = null; return PH.show(parts, ME.must_change); } // a teacher on a phone: the phone app (static/phone.js)
  PH.close();
  if (!isFaculty()) PH.officeHere();
  try {
    if (ME.must_change) return viewAccount(true);
    if (isFaculty()) {
      CTX = null;
      if (parts[0] === "account") return viewAccount();
      if (parts[0] === "leave") return await LV.route(parts);
      if (parts[0] === "circulars") return await IN.circulars(parts, alive);
      if (parts[0] === "requests") return await DK.page(parts, alive);
      return await viewMy();
    }
    if (parts[0] === "test") return await viewTest(+parts[1]);
    if (parts[0] === "term") return await viewTerm(+parts[1], parts[2] || "overview", parts[3]);
    if (parts[0] === "tt") return await viewTT(+parts[1]);
    CTX = null;
    if (parts[0] === "leave") return await LV.route(parts);
    if (parts[0] === "circulars" && isLeaveOffice()) return await IN.circulars(parts, alive);
    if (parts[0] === "requests" && isLeaveOffice()) return await DK.page(parts, alive);
    if (parts[0] === "deleted" && canEdit()) return await DK.deleted(alive);
    if (parts[0] === "users") return await viewUsers();
    if (parts[0] === "golive" && isAdmin()) {
      NAV = "golive";
      renderSide();
      setCrumbs([{ label: "Administration" }, { label: "Demo and real use" }]);
      return await GO.view($main, alive);
    }
    if (parts[0] === "account") return viewAccount();
    if (parts[0] === "login") {
      location.hash = "#/";
      return;
    }
    return isLeaveOffice() && parts[0] !== "terms" ? await IN.viewInbox(alive) : await viewHome();
  } catch (e) {
    showError(e);
    NAV = "";
    renderSide();
    setCrumbs([{ label: "Error" }]);
    $main.replaceChildren(card("Something went wrong", null, h("div", { class: "card-b" }, h("p", null, e.message), h("a", { href: "#/" }, "Back to the first page"))));
  } finally {
    window.scrollTo({ top: 0 });
  }
}

/** The page somebody wanted (from a message on the phone, say) while the login had run out: it opens after the login. */
let WANTED = "";
const wanted = () => { const x = location.hash; if (x.length > 2 && x !== "#/login") WANTED = x; };

async function logout() {
  if (isDirty() && !(await confirmBox("You have unsaved changes. Log out anyway?", "Log out", true))) return;
  await Promise.race([IN.turnOff().catch(() => {}), new Promise((done) => setTimeout(done, 4000))]); // the next person on this device must not get these messages
  DAY.clear();
  await api("POST", "/api/logout").catch(() => {});
  setToken(null);
  IN.forget();
  PH.forget();
  ME = null;
  WANTED = "";
  T = null;
  CTX = null;
  location.hash = "#/login";
  route();
}

/* ====================================================================== login */
/** A password field with a Show button; `label` is the text above it. */
function passwordField(label, input) {
  const b = h("button", { type: "button", class: "ghost sm", "aria-pressed": "false", onclick: () => {
    const hidden = input.type === "password";
    input.type = hidden ? "text" : "password";
    b.textContent = hidden ? "Hide" : "Show";
    b.setAttribute("aria-pressed", String(hidden));
    input.focus();
  } }, "Show");
  return h("div", { class: "pwfield" }, h("label", { class: "field" }, label, input), b);
}

function viewLogin() {
  PH.loginLook();
  renderBrand();
  document.body.classList.remove("fac");
  $menu.replaceChildren();
  $top.replaceChildren();
  const u = h("input", { type: "text", name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false" });
  const p = h("input", { type: "password", name: "password", autocomplete: "current-password" });
  const err = h("p", { class: "login-err", role: "alert", hidden: true });
  const send = h("button", { type: "submit", class: "primary" }, "Login");
  const go = async (ev) => {
    ev.preventDefault();
    const missing = !u.value.trim() ? u : !p.value ? p : null;
    err.hidden = true;
    if (missing) { err.textContent = missing === u ? "Type your username." : "Type your password."; err.hidden = false; missing.focus(); return; }
    send.disabled = true;
    send.textContent = "Please wait…";
    try {
      const lr = await api("POST", "/api/login", { username: u.value, password: p.value });
      setToken(lr.token);
      ME = await api("GET", "/api/me");
      VERSION = ME.version || "";
      if (DAY.load()?.user !== ME.username) DAY.clear();
      IN.forget();
      IN.syncPush();
      const go = WANTED || "#/";
      WANTED = "";
      if (location.hash === go) route();
      else location.hash = go;
    } catch (e) {
      err.textContent = e.message;
      err.hidden = false;
      send.disabled = false;
      send.textContent = "Login";
      p.select();
    }
  };
  const now = new Date(), hr = now.getHours();
  $main.replaceChildren(
    h("div", { class: "login" },
      h("section", { class: "login-about" },
        h("p", { class: "date" }, now.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })),
        h("h1", null, hr < 12 ? "Good morning" : hr < 17 ? "Good afternoon" : "Good evening"),
        h("p", { class: "lead" }, "The timetable, leave and examination duties of the Department of Computer Science & Engineering, CSE & CSD.")),
      h("form", { class: "login-form", novalidate: true, onsubmit: go },
        h("h2", null, "Login"),
        err,
        h("label", { class: "field" }, "Username", u),
        passwordField("Password", p),
        send,
        h("p", { class: "note" }, "Use the username and password given by the department. If you have forgotten them, ask the HOD's office."),
        installButton(""))),
  );
  renderFoot();
  u.focus();
}

/* ====================================================================== home */
async function viewHome() {
  NAV = "home";
  renderSide();
  const first = isLeaveOffice() ? "Academic terms" : "Home";
  setCrumbs([{ label: first }]);
  const res = await api("GET", "/api/terms");
  const rows = res.terms.map((t) =>
    h("tr", null,
      h("td", null, h("a", { href: `#/term/${t.id}/overview`, style: "font-weight:600" }, t.name),
        t.effective_from || t.effective_to ? h("div", { class: "muted small" }, `In force: ${t.effective_from || "…"} to ${t.effective_to || "…"}`) : null),
      h("td", { class: "num" }, t.timetables),
      h("td", null, fmtTime(t.updated_at)),
      h("td", null, h("div", { class: "row end" },
        btn("Open", "chevronRight", () => (location.hash = `#/term/${t.id}/overview`), "sm primary"),
        canEdit() ? btn("Copy", "copy", () => copyTerm(t), "sm", { title: "Copy as a new term (next semester)" }) : null,
        canEdit() ? btn("Rename", null, () => renameTerm(t), "sm") : null,
        isAdmin() ? btn("Dates", "calendar", async () => {
          const from = h("input", { type: "date", value: t.effective_from || "" }), to = h("input", { type: "date", value: t.effective_to || "" });
          const ok = await modal("Dates this term is in force", h("div", { class: "stack" },
            h("label", { class: "field" }, "From (leave empty for no start date)", from), h("label", { class: "field" }, "To (leave empty for no end date)", to)),
            [{ label: "Cancel", value: false }, { label: "Save", value: true, primary: true }]);
          if (ok !== true) return;
          guarded(async () => { await api("PUT", `/api/terms/${t.id}/effective`, { start: from.value || null, end: to.value || null }); toast("Dates saved. Leave arrangements follow the term in force on each date."); route(); });
        }, "sm", { title: "Dates the term's timetable is in force (leave arrangements use the term in force on each date)" }) : null,
        isAdmin() ? btn("", "trash", () => deleteTerm(t), "sm danger", { title: "Delete term" }) : null))));
  const latest = res.terms[0];
  const modules = [
    ["calendar", "Timetable generation", "Generate clash-free timetables with lab rotation and half days", latest ? `#/term/${latest.id}/timetables` : null],
    ["users", "Faculty", "Faculty, designations, workload limits and availability", latest ? `#/term/${latest.id}/teachers` : null],
    ["clipboard", "Class allotment", "Subject–faculty allotment per section", latest ? `#/term/${latest.id}/allotments` : null],
    ["flask", "Lab batches", "Batch-wise laboratory rotation", latest ? `#/term/${latest.id}/labs` : null],
    ["book", "Subjects", "22 Series and 25 Series schemes of teaching", latest ? `#/term/${latest.id}/subjects` : null],
    ["transfer", "Import & export", "Excel, backup and hand-made timetable check", latest ? `#/term/${latest.id}/excel` : null],
  ];
  const modTable = h("table", { class: "data" }, h("thead", null, h("tr", null, h("th", { style: "width:34px" }, ""), h("th", null, "Module"), h("th", null, "Purpose"))),
    h("tbody", null, modules.map(([ic, name, desc, href]) => h("tr", null, h("td", { style: "text-align:center;color:var(--blue)" }, icon(ic, 16)),
      h("td", null, href ? h("a", { href, style: "font-weight:600" }, name) : h("b", null, name)), h("td", { class: "muted" }, desc)))));
  const sys = h("dl", { class: "kv" },
    h("dt", null, "User"), h("dd", null, `${ME.username} — ${ROLE_LABEL[ME.role] || ME.role}`),
    h("dt", null, "Version"), h("dd", null, VERSION || "—"),
    h("dt", null, "Mode"), h("dd", null, ME.offline ? "Desktop (offline) — data stored on this computer" : "Server"),
    ME.offline && ME.data_dir ? [h("dt", null, "Data folder"), h("dd", { class: "small" }, ME.data_dir)] : null,
    h("dt", null, "Terms"), h("dd", null, String(res.terms.length)));
  $main.replaceChildren(
    pageHead(first, `Welcome, ${ME.username}. Timetable Management System of the Department of Computer Science & Engineering.`,
      canEdit() ? [btn("Recently deleted", "trash", () => (location.hash = "#/deleted")), btn("Restore backup", "upload", restoreTerm), res.real ? null : btn("Load PDA demo term", "database", demoTerm), btn("New term", "plus", newTerm, "primary")] : []),
    h("div", { class: "grid2", style: "grid-template-columns:minmax(0,1.7fr) minmax(0,1fr)" },
      card("Academic terms", `${res.terms.length} term(s) — each term holds one semester's master data and timetables`,
        res.terms.length
          ? h("div", { class: "tablewrap" }, h("table", { class: "data" },
            h("thead", null, h("tr", null, h("th", null, "Term"), h("th", { class: "num" }, "Timetables"), h("th", null, "Last updated"), h("th", null, "Actions"))),
            h("tbody", null, rows)))
          : h("div", { class: "empty-state" }, icon("calendar", 32), h("div", { style: "font-weight:600;color:var(--ink)" }, "No terms yet"),
            h("div", null, "Create a new term, or load the PDA demo term to explore the system with real department data."))),
      h("div", { class: "stack" },
        card("System information", null, h("div", { class: "card-b" }, sys)),
        card("Modules", latest ? `Opens in: ${latest.name}` : "Create a term first", h("div", { class: "tablewrap" }, modTable)))),
  );
}

async function newTerm() {
  const name = await prompt("New term", "Term name, for example “Even Semester 2026-27”");
  if (!name) return;
  await guarded(async () => {
    const r = await api("POST", "/api/terms", { name });
    location.hash = `#/term/${r.id}/settings`;
  });
}
async function copyTerm(t) {
  const name = await prompt("Copy term", "Name of the new term", `${t.name} (copy)`);
  if (!name) return;
  await guarded(async () => {
    const r = await api("POST", "/api/terms", { name, copy_from: t.id });
    location.hash = `#/term/${r.id}/overview`;
  });
}
async function renameTerm(t) {
  const name = await prompt("Rename term", "New name", t.name);
  if (!name) return;
  await guarded(async () => {
    await api("POST", `/api/terms/${t.id}/rename`, { name });
    route();
  });
}
async function deleteTerm(t) {
  if (!(await confirmBox(`Delete “${t.name}” and all of its timetables, examinations and seating plans? You can bring it back for 30 days under “Recently deleted”.`, "Delete term", true))) return;
  await guarded(async () => {
    await api("DELETE", `/api/terms/${t.id}`);
    toast("Term deleted.");
    route();
  });
}
async function demoTerm() {
  await guarded(async () => {
    const r = await api("POST", "/api/terms/demo");
    toast("Demo term created with the department's real data.");
    location.hash = `#/term/${r.id}/overview`;
  });
}
async function restoreTerm() {
  const f = await pickFile(".json,application/json");
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  await guarded(async () => {
    const r = await api("POST", "/api/terms/restore", fd, true);
    toast("Backup restored as a new term.");
    location.hash = `#/term/${r.id}/overview`;
  });
}

/* ====================================================================== term */
const TAB_TITLES = Object.fromEntries(TERM_NAV.filter((x) => x.k).map((x) => [x.k, x.l]));

async function loadTerm(id, force = false) {
  if (T && T.id === id && !force) return;
  const r = await api("GET", `/api/terms/${id}`);
  r.data.duties ||= [];
  T = { id: r.id, name: r.name, revision: r.revision, data: r.data, saved: JSON.stringify(r.data) };
}

async function viewTerm(id, tab, sub) {
  await loadTerm(id);
  CTX = { termId: T.id, termName: T.name };
  NAV = tab;
  renderSide();
  setCrumbs([{ label: "Academic terms", href: "#/terms" }, { label: T.name, href: `#/term/${id}/overview` }, { label: TAB_TITLES[tab] || tab }]);
  const body = h("div");
  $main.replaceChildren(body, saveBar());
  const views = { overview: tabOverview, settings: tabSettings, excel: tabExcel, timetables: tabTimetables, tests: tabTests, analysis: (b) => AN.view(b, T, sub), seating: (b) => (sub ? SEAT.planView(b, T, sub) : SEAT.listView(b, T)) };
  if (views[tab]) await views[tab](body);
  else if (COLS[tab]) tabTable(body, tab);
  else body.append(callout("This page does not exist."));
  updateSaveBar();
}

let $savebar = null;
function saveBar() {
  $savebar = h("div", { class: "savebar", style: "display:none" });
  return $savebar;
}
function updateSaveBar() {
  if (!$savebar) return;
  $savebar.style.display = isDirty() ? "flex" : "none";
  $savebar.replaceChildren(
    icon("alert", 18),
    h("b", null, "You have unsaved changes"),
    h("span", { class: "grow" }),
    h("button", { class: "ghost", onclick: discard }, "Discard"),
    h("button", { class: "primary", onclick: saveTerm, disabled: !canEdit() }, icon("check", 16), "Save changes"),
  );
}
const markDirty = () => updateSaveBar();

async function discard() {
  if (!(await confirmBox("Throw away all unsaved changes on this term?", "Discard changes", true))) return;
  T.data = JSON.parse(T.saved);
  route();
}

async function saveTerm() {
  await guarded(async () => {
    const r = await api("PUT", `/api/terms/${T.id}/data`, { revision: T.revision, data: T.data });
    T.revision = r.revision;
    T.saved = JSON.stringify(T.data);
    updateSaveBar();
    const c = r.counts;
    toast(c.error ? `Saved. The data check found ${c.error} error(s) — see Overview.` : `Saved. Data check passed${c.warning ? ` with ${c.warning} warning(s)` : ""}.`, c.error > 0);
  });
}

function needSaved() {
  if (isDirty()) {
    toast("Please save your changes first.", true);
    return false;
  }
  return true;
}

function issueList(issues, onClick) {
  if (!issues.length) return h("div", { class: "callout", style: "border-color:var(--ok-line);background:var(--ok-bg);color:#054f31;margin:0" }, icon("check", 18), "No problems found.");
  return h("ul", { class: "issues" }, issues.map((i) =>
    h("li", { class: i.severity + (onClick ? " clickable" : ""), onclick: onClick ? () => onClick(i) : null }, icon(i.severity === "error" ? "alert" : "info", 16), h("span", null, i.message))));
}

function countBadges(c) {
  return [
    badge(`${c.error} error${c.error === 1 ? "" : "s"}`, c.error ? "bad" : "ok", true),
    badge(`${c.warning} warning${c.warning === 1 ? "" : "s"}`, c.warning ? "warn" : "ok", true),
  ];
}

/* ---- overview */
async function tabOverview(body) {
  const d = T.data;
  const kp = [
    ["Sections", d.sections.length, "layers"],
    ["Faculty", d.teachers.length, "users"],
    ["Lecture halls", d.rooms.filter((r) => r.type === "lecture").length, "door"],
    ["Laboratories", d.rooms.filter((r) => r.type === "lab").length, "flask"],
    ["Subjects", d.subjects.length, "book"],
    ["Class allotments", d.allotments.length, "clipboard"],
    ["Lab rotation rows", d.labs.length, "flask"],
    ["Shared & fixed", d.combined.length, "share"],
    ["First-year duties", (d.duties || []).length, "calendar"],
  ];
  const steps = [
    ["Settings", "Days, periods, breaks, half days", d.settings.days.length > 0, "settings"],
    ["Rooms & labs", "Halls and laboratories", d.rooms.length > 0, "rooms"],
    ["Faculty", "Import from the college list", d.teachers.length > 0, "teachers"],
    ["Sections & subjects", "Import 22 / 25 Series schemes", d.sections.length > 0 && d.subjects.length > 0, "subjects"],
    ["Class allotment", "Who teaches what", d.allotments.length > 0, "allotments"],
    ["Generate", "Clash-free timetable", false, "timetables"],
  ];
  body.append(
    pageHead(T.name, "Overview of this term's master data and the automatic data check.", [btn("Open timetables", "calendar", () => (location.hash = `#/term/${T.id}/timetables`), "primary")]),
    h("div", { class: "kpis" }, kp.map(([l, n, i]) => h("div", { class: "kpi" }, h("div", { class: "ico" }, icon(i, 19)), h("div", null, h("div", { class: "n" }, n), h("div", { class: "l" }, l))))),
    card("Setup checklist", "Follow these steps once per term", h("div", { class: "card-b" }, h("div", { class: "steps" }, steps.map(([t, s, done, k], i) =>
      h("a", { href: `#/term/${T.id}/${k}`, class: "step" + (done ? " done" : ""), style: "text-decoration:none;color:inherit" }, h("div", { class: "num" }, done ? icon("check", 13) : i + 1), h("div", null, h("b", null, t), h("span", null, s))))))),
  );
  const chk = h("div", { class: "card-b" }, h("div", { class: "row" }, h("span", { class: "spinner" }), "Checking the data…"));
  const loadBox = h("div");
  body.append(h("div", { class: "grid2", style: "margin-top:16px" }, card("Data check", isDirty() ? "Showing the last saved data — save to re-check" : "Errors must be fixed before generating; warnings are advice", chk), card("Faculty teaching load", "Hours per week from the class allotment (lab hours counted per batch)", loadBox)));
  const r = await api("GET", `/api/terms/${T.id}/check`);
  chk.replaceChildren(h("div", { class: "row", style: "margin-bottom:12px" }, countBadges(r.counts)), issueList(r.issues));
  const limitOf = (tid) => {
    const t = d.teachers.find((x) => x.id === tid);
    return t ? t.max_hours ?? d.settings.cadre_max_hours[t.cadre] ?? 99 : 99;
  };
  const loads = r.loads.filter((l) => l.total > 0).sort((a, b) => b.total - a.total);
  loadBox.replaceChildren(loads.length ? h("div", { class: "tablewrap", style: "max-height:520px" }, h("table", { class: "data" },
    h("thead", null, h("tr", null, ["Faculty", "Lecture", "Lab", "Shared", "1st yr other depts", "Total", "Limit", ""].map((x, i) => h("th", { class: i && i < 7 ? "num" : "" }, x)))),
    h("tbody", null, loads.map((l) => {
      const lim = limitOf(l.id);
      return h("tr", null, h("td", null, l.name), h("td", { class: "num" }, l.lecture), h("td", { class: "num" }, l.lab), h("td", { class: "num" }, l.other), h("td", { class: "num" }, l.outside || 0),
        h("td", { class: "num" }, h("b", { class: l.total > lim ? "bad-txt" : "" }, l.total)), h("td", { class: "num" }, lim),
        h("td", null, h("div", { class: "bar" + (l.total > lim ? " over" : "") }, h("div", { style: `width:${Math.min(100, (100 * l.total) / Math.max(1, lim))}%` }))));
    })))) : h("div", { class: "empty-state" }, "No class allotment yet."));
}

/* ---- settings */
function tabSettings(body) {
  const st = T.data.settings;
  const ro = !canEdit();
  const fld = (label, input, help) => h("label", { class: "field" }, label, input, help ? h("small", null, help) : null);
  const text = (obj, key, ph = "") => h("input", { type: "text", value: obj[key] ?? "", placeholder: ph, disabled: ro, oninput: (e) => { obj[key] = e.target.value; markDirty(); } });
  const num = (obj, key, min = 0, max = 100) => h("input", { type: "number", min, max, value: obj[key], disabled: ro, oninput: (e) => { const v = parseInt(e.target.value, 10); if (!Number.isNaN(v)) { obj[key] = v; markDirty(); } } });
  const bool = (obj, key, label) => h("label", { class: "row", style: "gap:8px;font-weight:500" }, h("input", { type: "checkbox", checked: obj[key], disabled: ro, onchange: (e) => { obj[key] = e.target.checked; markDirty(); } }), label);
  const grid = (...kids) => h("div", { class: "card-b", style: "display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px 18px" }, kids);

  const perBody = h("tbody");
  const drawPeriods = () => perBody.replaceChildren(...st.periods.map((p, i) => h("tr", null,
    h("td", { class: "num" }, i + 1),
    h("td", null, text(p, "label")), h("td", null, text(p, "start", "9.00")), h("td", null, text(p, "end", "10.00")),
    h("td", null, h("select", { disabled: ro, onchange: (e) => { p.break_after = e.target.value; markDirty(); } },
      [["none", "No break"], ["short", "Short break (tea)"], ["long", "Long break (lunch)"]].map(([v, l]) => h("option", { value: v, selected: p.break_after === v }, l)))),
    h("td", null, ro ? null : btn("", "trash", () => { st.periods.splice(i, 1); drawPeriods(); markDirty(); }, "sm ghost danger", { title: "Remove period" })))));
  drawPeriods();

  const cadreBody = h("tbody");
  const drawCadres = () => cadreBody.replaceChildren(...Object.entries(st.cadre_max_hours).map(([k, v]) => h("tr", null, h("td", null, k),
    h("td", null, h("input", { type: "number", value: v, min: 0, max: 60, disabled: ro, oninput: (e) => { st.cadre_max_hours[k] = parseInt(e.target.value || "0", 10); markDirty(); } })),
    h("td", null, ro ? null : btn("", "trash", () => { delete st.cadre_max_hours[k]; drawCadres(); markDirty(); }, "sm ghost danger", { title: `Remove ${k}` })))));
  drawCadres();

  const closedBox = h("div");
  const drawClosed = () => closedBox.replaceChildren(
    h("div", { class: "chips", style: "cursor:default" }, st.closed.length ? summarizeSlots(st, st.closed).map((s) => h("span", { class: "chip" }, s)) : h("span", { class: "chip empty" }, "No half days — all periods are working periods")),
    ro ? null : h("div", { class: "row", style: "margin-top:10px" },
      btn("Choose periods…", "calendar", async () => { const got = await pickSlots("No-class periods (half days / holidays)", st.closed); if (got) { st.closed = got; drawClosed(); markDirty(); } }),
      st.days.length >= 6 ? btn("Saturday afternoon off", null, () => { const d = st.days.length - 1; const lunch = st.periods.findIndex((p) => p.break_after === "long"); const from = lunch >= 0 ? lunch + 1 : Math.ceil(st.periods.length / 2); const add = st.periods.map((_, p) => [d, p]).filter(([, p]) => p >= from); st.closed = dedupeSlots([...st.closed, ...add]); drawClosed(); markDirty(); }, "ghost") : null,
      st.closed.length ? btn("Make all days full days", null, () => { st.closed = []; drawClosed(); markDirty(); }, "ghost") : null));
  drawClosed();

  const W = st.weights;
  body.append(
    pageHead("Settings", "College letterhead, working week, half days and the rules the generator follows."),
    card("College letterhead", "Printed at the top of every PDF and Excel timetable", grid(
      fld("Society", text(st, "society", "Hyderabad Karnataka Education Society's")),
      fld("Institution", text(st, "institution", "Poojya Doddappa Appa College of Engineering, Kalaburagi")),
      fld("Affiliation line", text(st, "affiliation", "(An Autonomous Institution affiliated to VTU)")),
      fld("Department", text(st, "department", "Department of Computer Science and Engineering")),
      fld("Term label", text(st, "term_label", "Odd Semester 2026-27"), "Printed as “Final Time Table Odd Semester 2026-27”"),
      fld("Signature lines", h("input", { type: "text", value: st.signatures.join(", "), disabled: ro, onchange: (e) => { st.signatures = e.target.value.split(",").map((x) => x.trim()).filter(Boolean); markDirty(); } }), "Comma separated, e.g. Time Table Coordinator, HOD, Principal"),
      fld("First-year signature lines", h("input", { type: "text", value: (st.first_year_signatures || []).join(", "), disabled: ro, onchange: (e) => { st.first_year_signatures = e.target.value.split(",").map((x) => x.trim()).filter(Boolean); markDirty(); } }), "Used on I and II sem section timetables, e.g. Vice Principal (Academics), Principal"))),
    card("Working week", "Days and periods of the college day", h("div", { class: "card-b" },
      h("div", { style: "max-width:520px;margin-bottom:14px" }, fld("Working days", h("input", { type: "text", value: st.days.join(", "), disabled: ro, onchange: (e) => { st.days = e.target.value.split(",").map((x) => x.trim()).filter(Boolean); markDirty(); route(); } }), "Comma separated. Changing days or periods can invalidate existing timetables.")),
      h("div", { class: "tablewrap" }, h("table", { class: "data edit", style: "max-width:820px" }, h("thead", null, h("tr", null, ["#", "Label", "Starts", "Ends", "After this period", ""].map((x) => h("th", null, x)))), perBody)),
      ro ? null : h("div", { style: "margin-top:10px" }, btn("Add period", "plus", () => { st.periods.push({ label: String(st.periods.length + 1), start: "", end: "", break_after: "none" }); drawPeriods(); markDirty(); }, "sm")))),
    card("Half days & no-class periods", "No class is scheduled in these periods for anyone (e.g. Saturday afternoon, college events). Per-section blocks are set on the Sections page.", h("div", { class: "card-b" }, closedBox)),
    h("div", { class: "grid2" },
      card("Scheduling rules", "Hard limits — never broken", grid(
        fld("Max periods a day — section", num(st, "max_section_periods_per_day", 1, 20)),
        fld("Max periods a day — faculty", num(st, "max_teacher_periods_per_day", 1, 20)),
        fld("Aim: max continuous periods — faculty", num(st, "max_teacher_consecutive", 1, 20)),
        bool(st, "lab_blocks_on_different_days", "Lab blocks of one group on different days"),
        bool(st, "blocks_may_cross_short_break", "Labs may run across the tea break"),
        bool(st, "last_period_labs_only", "Last period only for labs (no single lecture in the last period)"))),
      card("Weekly teaching limit by cadre", "UGC 2018: Assistant Professor 16 h, Associate Professor & Professor 14 h", h("div", { class: "card-b" },
        h("table", { class: "data edit" }, cadreBody),
        ro ? null : h("div", { style: "margin-top:10px" }, btn("Add cadre", "plus", async () => { const k = await prompt("Add cadre", "Cadre name"); if (k) { st.cadre_max_hours[k] = 16; drawCadres(); markDirty(); } }, "sm"))))),
    card("Timetable quality preferences", "Soft goals — higher number means more important, 0 switches a goal off", grid(
      fld("Fill morning periods first (college style)", num(W, "morning", 0, 100)),
      fld("Avoid free periods between a section's classes", num(W, "section_gap", 0, 100)),
      fld("Avoid free periods between a faculty member's classes", num(W, "teacher_gap", 0, 100)),
      fld("Avoid the last period of the day", num(W, "last_period", 0, 100)),
      fld("Avoid long continuous teaching", num(W, "teacher_consecutive", 0, 100)),
      fld("Share the hours fairly between faculty", num(W, "hour_spread", 0, 100), "Nobody always gets the same hour of the day"),
      fld("Respect faculty “prefer not” periods", num(W, "teacher_avoid", 0, 100)),
      fld("Keep sections in their home hall", num(W, "home_room", 0, 100)),
      fld("“Fix after changes”: cost of moving a class", num(W, "change", 1, 1000), "Higher = fewer classes move"))),
  );
}

function dedupeSlots(arr) {
  const seen = new Set();
  return arr.filter(([d, p]) => { const k = `${d},${p}`; if (seen.has(k)) return false; seen.add(k); return true; }).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
}

function summarizeSlots(st, slots) {
  const by = {};
  for (const [d, p] of slots) (by[d] ||= []).push(p);
  const out = [];
  for (const d of Object.keys(by).map(Number).sort((a, b) => a - b)) {
    const ps = by[d].sort((a, b) => a - b);
    if (ps.length === st.periods.length) { out.push(`${st.days[d]} (whole day)`); continue; }
    let run = [ps[0]];
    for (const p of [...ps.slice(1), null]) {
      if (p !== null && p === run[run.length - 1] + 1) { run.push(p); continue; }
      const a = st.periods[run[0]]?.label, b = st.periods[run[run.length - 1]]?.label;
      out.push(`${st.days[d]} P${a}${run.length > 1 ? "–" + b : ""}`);
      if (p !== null) run = [p];
    }
  }
  return out;
}

/* ---- generic data tables */
const opt = {
  sections: () => T.data.sections.map((s) => [s.id, s.name]),
  subjects: () => T.data.subjects.map((s) => [s.id, `${s.code}${s.short ? " · " + s.short : ""}`]),
  teachers: () => T.data.teachers.map((t) => [t.id, t.name + (t.short && t.short !== t.name ? ` (${t.short})` : "")]),
  rooms: () => T.data.rooms.map((r) => [r.id, `${r.name} (${r.type === "lab" ? "lab" : "hall"}, ${r.capacity})`]),
  halls: () => T.data.rooms.filter((r) => r.type === "lecture").map((r) => [r.id, `${r.name} (${r.capacity})`]),
  labs: () => T.data.rooms.filter((r) => r.type === "lab").map((r) => [r.id, `${r.name} (${r.capacity})`]),
  cadres: () => Object.keys(T.data.settings.cadre_max_hours).map((k) => [k, k]),
};

const COLS = {
  rooms: {
    title: "Rooms & labs", prefix: "r", sub: "Lecture halls and laboratories with seating capacity. A “shareable” lab can hold more than one batch at a time while the total fits. Untick “Common” for rooms only some classes may use (e.g. the First-year Block): they are used only where a class names them.",
    make: () => ({ name: "", type: "lecture", capacity: 60, shareable: false, common: true, notes: "" }),
    cols: [
      { k: "name", l: "Name", t: "text", req: true, w: "110px" },
      { k: "type", l: "Type", t: "select", o: () => [["lecture", "Lecture hall"], ["lab", "Laboratory"]] },
      { k: "capacity", l: "Seats", t: "int", min: 1 },
      { k: "shareable", l: "Shareable lab", t: "bool" },
      { k: "common", l: "Common", t: "bool" },
      { k: "notes", l: "Description (printed in the lab note)", t: "text" },
    ],
  },
  teachers: {
    title: "Faculty", prefix: "t", sub: "Teaching faculty and lab staff. The short name is what appears in the timetable grid. “Unavailable” is a hard rule; “Prefer not” is a wish.",
    make: () => ({ name: "", short: "", cadre: "Assistant Professor", designation: "", department: "CSE", emp_id: "", email: "", max_hours: null, unavailable: [], avoid: [], notes: "" }),
    cols: [
      { k: "name", l: "Full name", t: "text", req: true, w: "190px" },
      { k: "short", l: "Short name", t: "text", w: "110px" },
      { k: "designation", l: "Designation", t: "text", w: "150px" },
      { k: "department", l: "Department", t: "text", w: "110px" },
      { k: "emp_id", l: "Employee ID", t: "text", w: "90px" },
      { k: "email", l: "E-mail (for leave mails)", t: "text", w: "190px" },
      { k: "cadre", l: "Workload cadre", t: "select", o: opt.cadres },
      { k: "max_hours", l: "Max h/week", t: "int", optional: true, min: 0 },
      { k: "unavailable", l: "Unavailable", t: "slots" },
      { k: "avoid", l: "Prefer not", t: "slots" },
    ],
  },
  sections: {
    title: "Sections", prefix: "s", sub: "Each class section with its strength and lab batches (60 students, 2 batches = 30 + 30). “Blocked” periods are never used for that section.",
    make: () => ({ name: "", semester: "", branch: "CSE", strength: 60, batches: 2, home_room: null, blocked: [], test_rooms: [], usns: [] }),
    cols: [
      { k: "name", l: "Section", t: "text", req: true, w: "80px" },
      { k: "semester", l: "Semester", t: "text", w: "70px" },
      { k: "branch", l: "Branch", t: "text", w: "80px" },
      { k: "strength", l: "Students", t: "int", min: 1 },
      { k: "batches", l: "Lab batches", t: "int", min: 1 },
      { k: "home_room", l: "Home hall", t: "select", o: opt.halls, none: "Any hall" },
      { k: "blocked", l: "Blocked periods", t: "slots" },
      { k: "test_rooms", l: "IA test halls", t: "multi", o: opt.halls, emptyText: "Automatic" },
      { k: "usns", l: "USNs (for seating)", t: "usns" },
    ],
  },
  subjects: {
    title: "Subjects", prefix: "sub", sub: "Courses with L-T-P hours from the scheme of teaching. Import whole semesters of the 22 Series and 25 Series schemes from the college website.",
    make: () => ({ code: "", name: "", short: "", L: 3, T: 0, P: 0 }),
    cols: [
      { k: "code", l: "Code", t: "text", req: true, w: "110px" },
      { k: "name", l: "Course title", t: "text", w: "320px" },
      { k: "short", l: "Short", t: "text", w: "90px" },
      { k: "L", l: "L", t: "int", min: 0 },
      { k: "T", l: "T", t: "int", min: 0 },
      { k: "P", l: "P", t: "int", min: 0 },
    ],
  },
  allotments: {
    title: "Class allotment", prefix: "a", bySection: true, sub: "Who teaches which subject to which section, and how many times a week. Leave “Room options” empty to use any free lecture hall. Lab batches are set on the Lab batches page.",
    make: (sec) => ({ section: sec || T.data.sections[0]?.id || "", subject: T.data.subjects[0]?.id || "", teachers: [], kind: "lecture", sessions: 3, duration: 1, rooms: [], max_per_day: 1, fixed: [] }),
    cols: [
      { k: "section", l: "Section", t: "select", o: opt.sections },
      { k: "subject", l: "Subject", t: "select", o: opt.subjects },
      { k: "teachers", l: "Faculty", t: "multi", o: opt.teachers },
      { k: "kind", l: "Type", t: "select", o: () => [["lecture", "Lecture"], ["tutorial", "Tutorial"], ["practical", "Practical (whole class)"]] },
      { k: "sessions", l: "Times/week", t: "int", min: 1 },
      { k: "duration", l: "Periods each", t: "int", min: 1 },
      { k: "rooms", l: "Room options", t: "multi", o: opt.rooms, emptyText: "Any hall" },
      { k: "max_per_day", l: "Max/day", t: "int", min: 1 },
      { k: "fixed", l: "Fixed start", t: "slots" },
    ],
  },
  labs: {
    title: "Lab batches", prefix: "l", bySection: true, sub: "Rows with the same section and group rotate: in each block batch 1 does one lab while batch 2 does the other, then they swap — every batch does every lab once a week. Example: VA group A = CN lab + AIML lab.",
    make: (sec) => ({ section: sec || T.data.sections[0]?.id || "", group: "A", subject: T.data.subjects[0]?.id || "", teachers: [], rooms: [], duration: 2 }),
    cols: [
      { k: "section", l: "Section", t: "select", o: opt.sections },
      { k: "group", l: "Group", t: "text", w: "56px" },
      { k: "subject", l: "Lab subject", t: "select", o: opt.subjects },
      { k: "teachers", l: "Faculty / lab staff", t: "multi", o: opt.teachers },
      { k: "rooms", l: "Lab options", t: "multi", o: opt.labs, emptyText: "Any lab" },
      { k: "duration", l: "Periods", t: "int", min: 1 },
    ],
  },
  combined: {
    title: "Shared & fixed activities", prefix: "c", sub: "Activities several sections attend together (professional / open electives) and blocks such as Major Project, COE or NSS. “Rooms” are all used; “Extra halls” adds free halls. “Fixed start” pins a slot.",
    make: () => ({ name: "", subject: null, sections: [], teachers: [], rooms: [], halls: 0, seats_per_room: null, duration: 1, sessions: 1, max_per_day: 1, fixed: [], allow_closed: false }),
    cols: [
      { k: "name", l: "Name", t: "text", req: true, w: "170px" },
      { k: "subject", l: "Subject", t: "select", o: opt.subjects, none: "—" },
      { k: "sections", l: "Sections", t: "multi", o: opt.sections },
      { k: "teachers", l: "Faculty", t: "multi", o: opt.teachers },
      { k: "rooms", l: "Rooms (all used)", t: "multi", o: opt.rooms, emptyText: "None" },
      { k: "halls", l: "Extra halls", t: "int", min: 0 },
      { k: "seats_per_room", l: "Seats/room", t: "int", optional: true, min: 1 },
      { k: "duration", l: "Periods", t: "int", min: 1 },
      { k: "sessions", l: "Times/week", t: "int", min: 1 },
      { k: "fixed", l: "Fixed start", t: "slots" },
      { k: "allow_closed", l: "May use half day", t: "bool" },
    ],
  },
  duties: {
    title: "First-year duties (other departments)", prefix: "d",
    sub: "Classes our faculty take outside this timetable at times fixed by someone else, e.g. Introduction to C for a first-year section of another department, as set by the Vice Principal (Academics). They are never moved: the timetable is planned around them, so the teacher is never given a class at the same time here, and they show in the faculty timetable, workload, “My timetable” and search.",
    make: () => ({ teachers: [], subject: "", group: "", where: "", kind: "lecture", duration: 1, slots: [], notes: "" }),
    cols: [
      { k: "teachers", l: "Faculty", t: "multi", o: opt.teachers },
      { k: "subject", l: "Subject", t: "text", req: true, w: "170px" },
      { k: "group", l: "Class (section, branch)", t: "text", w: "170px" },
      { k: "where", l: "Room", t: "text", w: "110px" },
      { k: "kind", l: "Type", t: "select", o: () => [["lecture", "Lecture"], ["lab", "Lab"]] },
      { k: "duration", l: "Periods", t: "int", min: 1 },
      { k: "slots", l: "Day & period (start)", t: "slots" },
      { k: "notes", l: "Note", t: "text", w: "150px" },
    ],
  },
};

const tableFilter = {};

function tabTable(body, kind) {
  const spec = COLS[kind];
  const rows = T.data[kind];
  const ro = !canEdit();
  const f = (tableFilter[kind] ||= { text: "", section: "" });
  const tbody = h("tbody");
  const search = h("input", { type: "text", placeholder: "Search…", value: f.text, oninput: (e) => { f.text = e.target.value; draw(); } });
  const secSel = spec.bySection
    ? h("select", { onchange: (e) => { f.section = e.target.value; draw(); } }, h("option", { value: "" }, "All sections"), opt.sections().map(([v, l]) => h("option", { value: v, selected: f.section === v }, l)))
    : null;
  const counter = h("span", { class: "muted small" });

  const rowText = (r) => spec.cols.map((c) => {
    const v = r[c.k];
    if (c.t === "select" || c.t === "multi") {
      const m = Object.fromEntries(c.o());
      return (Array.isArray(v) ? v : [v]).map((x) => m[x] || "").join(" ");
    }
    return Array.isArray(v) ? "" : String(v ?? "");
  }).join(" ").toLowerCase();

  function cell(r, c) {
    if (c.t === "text")
      return h("input", { type: "text", value: r[c.k] ?? "", disabled: ro, style: c.w ? `min-width:${c.w}` : null, class: c.req && !String(r[c.k] || "").trim() ? "invalid" : null,
        oninput: (e) => { r[c.k] = e.target.value; e.target.classList.toggle("invalid", !!c.req && !e.target.value.trim()); markDirty(); } });
    if (c.t === "int")
      return h("input", { type: "number", min: c.min ?? 0, value: r[c.k] ?? "", disabled: ro, placeholder: c.optional ? "—" : "",
        oninput: (e) => {
          const raw = e.target.value.trim();
          if (raw === "" && c.optional) r[c.k] = null;
          else {
            const v = parseInt(raw, 10);
            const bad = Number.isNaN(v) || v < (c.min ?? 0);
            e.target.classList.toggle("invalid", bad);
            if (!bad) r[c.k] = v;
          }
          markDirty();
        } });
    if (c.t === "bool") return h("input", { type: "checkbox", checked: !!r[c.k], disabled: ro, onchange: (e) => { r[c.k] = e.target.checked; markDirty(); } });
    if (c.t === "select") {
      const options = c.o();
      const missing = r[c.k] && !options.some(([v]) => v === r[c.k]);
      return h("select", { disabled: ro, class: missing ? "invalid" : null, onchange: (e) => { r[c.k] = e.target.value || null; markDirty(); } },
        c.none !== undefined ? h("option", { value: "" }, c.none) : null,
        missing ? h("option", { value: r[c.k], selected: true }, "(deleted)") : null,
        options.map(([v, l]) => h("option", { value: v, selected: r[c.k] === v }, l)));
    }
    if (c.t === "multi") {
      const m = Object.fromEntries(c.o());
      const vals = r[c.k] || [];
      const box = h("div", { class: "chips", title: ro ? "" : "Click to change" },
        vals.length ? vals.map((v) => h("span", { class: "chip" + (m[v] ? "" : " bad") }, m[v] ? m[v].split(" (")[0] : "(deleted)")) : h("span", { class: "chip empty" }, c.emptyText || "None"));
      if (!ro) box.addEventListener("click", async () => {
        const got = await pickMany(c.l, c.o(), vals);
        if (got) { r[c.k] = got; markDirty(); draw(); }
      });
      return box;
    }
    if (c.t === "usns") {
      const vals = r[c.k] || [];
      const box = h("div", { class: "chips", title: ro ? "" : "Click to paste the class list" }, h("span", { class: "chip" + (vals.length ? "" : " empty") }, vals.length ? `${vals.length} USNs · ${vals[0]}…` : "None"));
      if (!ro) box.addEventListener("click", async () => {
        const ta = h("textarea", { rows: 12, style: "width:100%;font-family:monospace", placeholder: "3PD24CS001\n3PD24CS002\n…" });
        ta.value = vals.join("\n");
        const v = await modal(`USNs of ${r.name || "this section"}`, h("div", { class: "stack" },
          h("p", { class: "muted small", style: "margin:0" }, "Paste the class list in roll order (one per line, or separated by commas). For IA tests the list is split between the section's halls, e.g. 001-036 in LH20 and 037-070 in LH21."), ta),
          [{ label: "Cancel", value: null }, { label: "Save", value: "ok", primary: true }]);
        if (v === "ok") { r[c.k] = [...new Set(ta.value.split(/[\s,;]+/).map((x) => x.trim().toUpperCase()).filter(Boolean))]; markDirty(); draw(); }
      });
      return box;
    }
    if (c.t === "slots") {
      const vals = r[c.k] || [];
      const st = T.data.settings;
      const txt = summarizeSlots(st, vals);
      const box = h("div", { class: "chips" }, txt.length ? [txt.slice(0, 3).map((s) => h("span", { class: "chip" }, s)), txt.length > 3 ? h("span", { class: "chip" }, `+${txt.length - 3}`) : null] : h("span", { class: "chip empty" }, "None"));
      if (!ro) box.addEventListener("click", async () => {
        const got = await pickSlots(c.l, vals);
        if (got) { r[c.k] = got; markDirty(); draw(); }
      });
      return box;
    }
    return "";
  }

  function draw() {
    const q = f.text.toLowerCase();
    const shown = rows.filter((r) => (!f.section || r.section === f.section) && (!q || rowText(r).includes(q)));
    counter.textContent = `${shown.length} of ${rows.length}`;
    tbody.replaceChildren(...shown.map((r) =>
      h("tr", null, spec.cols.map((c) => h("td", { class: c.t === "int" ? "num" : null }, cell(r, c))),
        h("td", null, ro ? null : h("div", { class: "row", style: "flex-wrap:nowrap;gap:2px" },
          h("button", { class: "sm ghost icon-only", title: "Duplicate row", onclick: () => { const copy = JSON.parse(JSON.stringify(r)); copy.id = uid(spec.prefix); if ("name" in copy && copy.name) copy.name += " (copy)"; rows.splice(rows.indexOf(r) + 1, 0, copy); markDirty(); draw(); } }, icon("copy", 15)),
          h("button", { class: "sm ghost icon-only danger", title: "Delete row", onclick: () => removeRow(kind, r).then(draw) }, icon("trash", 15)))))));
    if (!shown.length) tbody.append(h("tr", null, h("td", { colspan: spec.cols.length + 1 }, h("div", { class: "empty-state" }, rows.length ? "Nothing matches the filter." : "Nothing here yet — click “Add row”."))));
  }

  const extra = [];
  if (!ro && kind === "subjects") extra.push(btn("Import from college schemes", "download", () => importCatalog({ subjects: true })));
  if (!ro && kind === "teachers") extra.push(btn("Import department faculty", "download", () => importCatalog({ faculty: true })));
  if (!ro && kind === "allotments") extra.push(btn("Add a section from the scheme", "wand", () => addFromScheme().then(draw)));
  body.append(
    pageHead(spec.title, spec.sub, [...extra, ro ? null : btn("Add row", "plus", () => { const n = { id: uid(spec.prefix), ...spec.make(f.section) }; rows.push(n); markDirty(); f.text = ""; search.value = ""; draw(); setTimeout(() => tbody.lastChild?.scrollIntoView({ block: "center" }), 0); }, "primary")]),
    h("div", { class: "card" },
      h("div", { class: "card-h" }, h("div", { class: "searchbox" }, icon("search", 15), search), secSel, h("span", { class: "grow" }), counter),
      h("div", { class: "tablewrap" }, h("table", { class: "data edit" }, h("thead", null, h("tr", null, spec.cols.map((c) => h("th", { class: c.t === "int" ? "num" : "" }, c.l)), h("th", null, ""))), tbody))),
  );
  draw();
}

async function removeRow(kind, r) {
  const d = T.data;
  const id = r.id;
  let uses = [];
  if (kind === "teachers") uses = [...d.allotments, ...d.labs, ...d.combined, ...d.duties].filter((x) => x.teachers.includes(id));
  if (kind === "rooms") uses = [...d.allotments, ...d.labs, ...d.combined].filter((x) => x.rooms.includes(id)).concat(d.sections.filter((s) => s.home_room === id));
  if (kind === "sections") uses = [...d.allotments, ...d.labs].filter((x) => x.section === id).concat(d.combined.filter((c) => c.sections.includes(id)));
  if (kind === "subjects") uses = [...d.allotments, ...d.labs].filter((x) => x.subject === id).concat(d.combined.filter((c) => c.subject === id));
  if (uses.length) {
    const what = kind === "sections" || kind === "subjects" ? "Its class allotments and lab rows will also be deleted." : "It will be removed from those rows.";
    if (!(await confirmBox(`This is used in ${uses.length} place(s). ${what} Continue?`, "Delete", true))) return;
  }
  const strip = (arr) => arr.filter((x) => x !== id);
  if (kind === "teachers") [...d.allotments, ...d.labs, ...d.combined, ...d.duties].forEach((x) => (x.teachers = strip(x.teachers)));
  if (kind === "rooms") {
    [...d.allotments, ...d.labs, ...d.combined].forEach((x) => (x.rooms = strip(x.rooms)));
    d.sections.forEach((s) => s.home_room === id && (s.home_room = null));
  }
  if (kind === "sections") {
    d.allotments = d.allotments.filter((x) => x.section !== id);
    d.labs = d.labs.filter((x) => x.section !== id);
    d.combined.forEach((c) => (c.sections = strip(c.sections)));
  }
  if (kind === "subjects") {
    d.allotments = d.allotments.filter((x) => x.subject !== id);
    d.labs = d.labs.filter((x) => x.subject !== id);
    d.combined.forEach((c) => c.subject === id && (c.subject = null));
  }
  const arr = d[kind];
  const i = arr.indexOf(r);
  if (i >= 0) arr.splice(i, 1);
  markDirty();
  if (!["allotments", "labs", "combined", "duties"].includes(kind)) route();
}

async function importCatalog({ subjects = false, faculty = false }) {
  if (!needSaved()) return;
  const cat = await api("GET", "/api/catalog");
  const checks = [];
  const groups = {};
  for (const s of cat.schemes) (groups[s.series] ||= []).push(s);
  const roman = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII"];
  const list = h("div", { class: "checklist" });
  for (const series of Object.keys(groups).sort().reverse()) {
    list.append(h("div", { class: "grp" }, `${series} Series`));
    for (const s of groups[series]) {
      const cb = h("input", { type: "checkbox", checked: subjects && s.series === "25" });
      checks.push([s, cb]);
      list.append(h("label", null, cb, h("div", null,
        h("div", { class: "row", style: "gap:6px" }, h("b", null, `${s.branch} · Semester ${roman[s.sem] || s.sem}`), badge(`${s.subjects.length} subjects`, "brand"), s.verify ? badge("verify with department", "warn") : badge("official scheme", "ok")),
        h("small", null, s.subjects.map((x) => x.code).join(", ")),
        h("small", null, "Source: ", s.source))));
    }
  }
  const fac = h("input", { type: "checkbox", checked: faculty });
  const content = h("div", { class: "stack" },
    subjects ? null : callout("Adds the department's faculty and lab staff. Existing names are matched and kept.", "brand", "users"),
    h("label", { class: "row", style: "gap:10px;font-weight:600" }, fac, `Import department faculty & lab staff (${cat.faculty.length} people)`),
    h("small", { class: "muted" }, `Source: ${cat.faculty_source}`),
    h("div", { style: "font-weight:600;margin-top:6px" }, "Subjects by scheme"),
    list);
  const v = await modal("Import from PDA College data", content, [{ label: "Cancel", value: null }, { label: "Import", value: "ok", primary: true, icon: "download" }], true);
  if (v !== "ok") return;
  const schemes = checks.filter(([, cb]) => cb.checked).map(([s]) => s.id);
  if (!schemes.length && !fac.checked) return toast("Nothing selected.", true);
  await guarded(async () => {
    const r = await api("POST", `/api/terms/${T.id}/import-catalog`, { revision: T.revision, schemes, faculty: fac.checked });
    await loadTerm(T.id, true);
    toast(`Imported ${r.subjects_added} subject(s)${r.subjects_skipped ? ` (${r.subjects_skipped} already present)` : ""} and ${r.teachers_added} faculty member(s).`);
    route();
  });
}

async function addFromScheme() {
  const d = T.data;
  if (!d.sections.length || !d.subjects.length) return toast("Add sections and subjects first.", true);
  const sec = h("select", null, opt.sections().map(([v, l]) => h("option", { value: v }, l)));
  const checks = d.subjects.filter((s) => s.L > 0 || s.T > 0).map((s) => ({ s, cb: h("input", { type: "checkbox" }) }));
  const v = await modal("Add a section's classes from the scheme",
    h("div", { class: "stack" },
      h("p", { class: "muted", style: "margin:0" }, "Creates a lecture row (L times a week) and a tutorial row (one block of T periods) for each ticked subject. Choose the faculty afterwards."),
      h("label", { class: "field" }, "Section", sec),
      h("div", { class: "checklist" }, checks.map(({ s, cb }) => h("label", null, cb, h("div", null, h("b", null, `${s.code} · ${s.short || ""}`), h("small", null, `${s.name} — L${s.L} T${s.T} P${s.P}`)))))),
    [{ label: "Cancel", value: null }, { label: "Add classes", value: "ok", primary: true }], true);
  if (v !== "ok") return;
  let n = 0;
  for (const { s, cb } of checks) {
    if (!cb.checked) continue;
    if (s.L > 0) { d.allotments.push({ id: uid("a"), section: sec.value, subject: s.id, teachers: [], kind: "lecture", sessions: s.L, duration: 1, rooms: [], max_per_day: 1, fixed: [] }); n++; }
    if (s.T > 0) { d.allotments.push({ id: uid("a"), section: sec.value, subject: s.id, teachers: [], kind: "tutorial", sessions: 1, duration: Math.min(s.T, 3), rooms: [], max_per_day: 1, fixed: [] }); n++; }
  }
  markDirty();
  toast(`Added ${n} row(s). Now choose the faculty and save.`);
}

function pickMany(title, options, current) {
  const sel = new Set(current);
  const search = h("input", { type: "text", placeholder: "Search…", style: "width:100%;margin-bottom:8px" });
  const list = h("div", { class: "checklist" });
  const draw = () => {
    const q = search.value.toLowerCase();
    list.replaceChildren(...options.filter(([, l]) => !q || l.toLowerCase().includes(q)).map(([v, l]) =>
      h("label", null, h("input", { type: "checkbox", checked: sel.has(v), onchange: (e) => (e.target.checked ? sel.add(v) : sel.delete(v)) }), l)));
  };
  search.addEventListener("input", draw);
  draw();
  return modal(title, h("div", null, search, list), [{ label: "Cancel", value: null }, { label: "Clear", value: "clear" }, { label: "Apply", value: "ok", primary: true }]).then((v) => {
    if (v === "clear") return [];
    if (v !== "ok") return null;
    return [...current.filter((x) => sel.has(x)), ...options.map(([v2]) => v2).filter((x) => sel.has(x) && !current.includes(x))];
  });
}

function pickSlots(title, current) {
  const st = T.data.settings;
  const on = new Set(current.map(([d, p]) => `${d},${p}`));
  const table = h("table", { class: "slots" },
    h("tr", null, h("th"), st.periods.map((p) => h("th", null, p.label, p.start ? h("div", { style: "font-weight:400;font-size:10px" }, p.start) : null))),
    st.days.map((d, di) => h("tr", null, h("th", { style: "cursor:pointer;text-align:right", title: "Toggle whole day", onclick: (e) => {
      const all = st.periods.every((_, pi) => on.has(`${di},${pi}`));
      st.periods.forEach((_, pi) => (all ? on.delete(`${di},${pi}`) : on.add(`${di},${pi}`)));
      e.target.closest("tr").querySelectorAll("td").forEach((td, pi) => td.classList.toggle("on", on.has(`${di},${pi}`)));
    } }, d),
      st.periods.map((_, pi) => h("td", { class: on.has(`${di},${pi}`) ? "on" : "", onclick: (e) => {
        const k = `${di},${pi}`;
        on.has(k) ? on.delete(k) : on.add(k);
        e.target.classList.toggle("on", on.has(k));
      } })))));
  return modal(title, h("div", null, h("p", { class: "muted small", style: "margin-top:0" }, "Click periods to switch them on or off. Click a day name to toggle the whole day."), table),
    [{ label: "Cancel", value: null }, { label: "Clear", value: "clear" }, { label: "Apply", value: "ok", primary: true }]).then((v) => {
    if (v === "clear") return [];
    if (v !== "ok") return null;
    return [...on].map((k) => k.split(",").map(Number)).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  });
}

/* ---- import & export */
function tabExcel(body) {
  const ro = !canEdit();
  body.append(
    pageHead("Import & export", "Work in Excel, check a hand-made timetable, and keep backups."),
    h("div", { class: "grid3" },
      card("Master data in Excel", "Rooms, faculty, sections, subjects, allotment, labs", h("div", { class: "card-b stack" },
        h("p", { class: "muted", style: "margin:0" }, "Download all data as a workbook, edit it in Excel and upload it again. Rows are matched by name, so existing timetables stay linked. Settings are kept."),
        h("div", { class: "row" }, btn("Download workbook", "download", () => download(`/api/terms/${T.id}/data.xlsx`)), ro ? null : btn("Upload workbook", "upload", importExcel)))),
      card("Check a hand-made timetable", "Find every clash in an existing timetable", h("div", { class: "card-b stack" },
        h("p", { class: "muted", style: "margin:0" }, "Fill the template (one row per class) and upload it. Every rule is checked: faculty, room, lab and batch clashes, missing rooms, weekly hours and lab rotation."),
        h("div", { class: "row" }, btn("Template", "download", () => download(`/api/terms/${T.id}/handmade-template.xlsx`)), ro ? null : btn("Upload & check", "upload", checkHandmade, "primary")))),
      card("Backup", "Data and all timetables of this term", h("div", { class: "card-b stack" },
        h("p", { class: "muted", style: "margin:0" }, "Keep a backup after every important change. Restore it from the Academic terms page."),
        h("div", { class: "row" }, btn("Download backup", "database", () => download(`/api/terms/${T.id}/backup.json`)))))),
  );
}

async function importExcel() {
  if (!needSaved()) return;
  if (!(await confirmBox("Replace this term's master data with the uploaded workbook?", "Choose file"))) return;
  const f = await pickFile(".xlsx");
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  await guarded(async () => {
    const r = await api("POST", `/api/terms/${T.id}/import?revision=${T.revision}`, fd, true);
    toast(`Imported. Data check: ${r.counts.error} error(s), ${r.counts.warning} warning(s).`, r.counts.error > 0);
    await loadTerm(T.id, true);
    location.hash = `#/term/${T.id}/overview`;
  });
}

async function checkHandmade() {
  if (!needSaved()) return;
  const f = await pickFile(".xlsx");
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  await guarded(async () => {
    const r = await api("POST", `/api/terms/${T.id}/check-handmade`, fd, true);
    location.hash = `#/tt/${r.id}`;
  });
}

/* ---- timetables */
async function tabTimetables(body) {
  const r = await api("GET", `/api/terms/${T.id}/timetables`);
  const ro = !canEdit();
  const gen = r.timetables.filter((t) => t.kind === "generated");
  const name = h("input", { type: "text", value: `Timetable ${new Date().toLocaleDateString("en-IN")}`, style: "width:240px" });
  const limit = h("select", null, [[30, "30 seconds"], [60, "1 minute"], [120, "2 minutes"], [300, "5 minutes"], [600, "10 minutes"]].map(([v, l]) => h("option", { value: v, selected: v === 60 }, l)));
  const seed = h("input", { type: "number", value: 0, min: 0 });
  const locks = h("select", null, h("option", { value: "" }, "None"), gen.map((t) => h("option", { value: t.id }, t.name)));
  const progress = h("div");
  const listBody = h("tbody");

  const kindOf = (t) => (t.kind === "imported" ? badge("Hand-made (checked)", "info") : t.meta?.source === "repair" ? badge("Fixed after changes", "brand") : badge("Generated", "brand"));
  const drawList = (rows) => listBody.replaceChildren(...(rows.length ? rows.map((t) => h("tr", null,
    h("td", null, h("a", { href: `#/tt/${t.id}`, style: "font-weight:600" }, t.name)),
    h("td", null, kindOf(t)),
    h("td", null, statusBadge(t.status)),
    h("td", null, t.meta?.solver ? `${t.meta.solver.status}${t.meta.solver.unplaced?.length ? ` · ${t.meta.solver.unplaced.length} missing` : ""} · ${t.meta.solver.seconds}s` : "—"),
    h("td", null, fmtTime(t.created_at)),
    h("td", null, t.published ? badge("Published", "ok") : ""),
    h("td", null, btn("Open", "chevronRight", () => (location.hash = `#/tt/${t.id}`), "sm")))) : [h("tr", null, h("td", { colspan: 7 }, h("div", { class: "empty-state" }, icon("calendar", 32), h("div", null, "No timetables yet. Generate one above."))))]));
  drawList(r.timetables);
  const refresh = async () => drawList((await api("GET", `/api/terms/${T.id}/timetables`)).timetables);

  const start = async () => {
    if (!needSaved()) return;
    await guarded(async () => {
      const j = await api("POST", `/api/terms/${T.id}/generate`, { name: name.value || "Generated timetable", time_limit: +limit.value, seed: +seed.value || 0, keep_locked_from: locks.value ? +locks.value : null });
      await followJob(j.job, progress);
      await refresh();
    });
  };

  body.append(
    pageHead("Timetables", "Generate clash-free timetables, check hand-made ones, and compare versions.", ro ? [] : [btn("Generate timetable", "wand", start, "primary")]),
    ro ? null : card("Generate a new timetable", "Every hard rule is guaranteed. If some classes cannot fit, everything else is placed and the missing classes are listed.", h("div", { class: "card-b stack" },
      h("div", { class: "row", style: "gap:16px;align-items:flex-end" },
        h("label", { class: "field" }, "Name", name),
        h("label", { class: "field" }, "Search time", limit),
        h("label", { class: "field" }, h("span", null, "Variation ", h("small", null, "(try 1, 2, 3 for alternatives)")), seed),
        gen.length ? h("label", { class: "field" }, "Keep locked classes from", locks) : null,
        btn("Generate", "wand", start, "primary")),
      progress)),
    card("Timetables of this term", `${r.timetables.length} timetable(s)`, h("div", { class: "tablewrap" }, h("table", { class: "data" },
      h("thead", null, h("tr", null, ["Name", "Type", "Status", "Result", "Created", "Public link", ""].map((x) => h("th", null, x)))), listBody))),
  );
  if (r.job) followJob(r.job.id, progress).then(refresh);
}

async function followJob(jid, box) {
  let cancelled = false;
  const cancelBtn = btn("Stop and keep the best", "x", async () => { cancelled = true; await api("POST", `/api/jobs/${jid}/cancel`).catch(() => {}); }, "sm");
  for (;;) {
    let j;
    try {
      j = await api("GET", `/api/jobs/${jid}`);
    } catch (e) {
      box.replaceChildren(h("div", { class: "progress fail" }, icon("alert", 18), e.message));
      return null;
    }
    if (j.state === "queued" || j.state === "running") {
      const p = j.progress || {};
      box.replaceChildren(h("div", { class: "progress" }, h("span", { class: "spinner" }),
        h("div", { class: "grow" }, h("b", null, `Working… ${j.elapsed}s`), h("div", { class: "small" }, p.solutions ? `${p.solutions} timetable(s) found so far · best quality score ${Math.round(p.objective)} (lower is better)` : "Looking for the first clash-free timetable…")), cancelBtn));
      await new Promise((r) => setTimeout(r, 1000));
      continue;
    }
    if (j.state === "failed") {
      box.replaceChildren(h("div", { class: "progress fail" }, icon("alert", 18), h("div", null, h("b", null, "Failed: "), j.error)));
      return j;
    }
    const res = j.result || {};
    const kids = [];
    if (res.timetable_id) {
      const good = res.status === "optimal" || res.status === "feasible";
      kids.push(h("div", { class: "progress " + (good ? "done" : "") }, icon(good ? "check" : "alert", 18), h("div", { class: "grow" },
        h("b", null, good ? `Timetable ready in ${res.seconds}s` : `Partly done in ${res.seconds}s`),
        res.moved !== null && res.moved !== undefined ? h("div", { class: "small" }, `${res.moved} class(es) moved compared with the previous version.`) : null,
        res.unplaced?.length ? h("div", { class: "small bad-txt" }, "Could not place: " + res.unplaced.map((u) => `${u.label} ×${u.missing}`).join("; ")) : null,
        (res.messages || []).map((m) => h("div", { class: "small muted" }, m))),
        btn("Open timetable", "chevronRight", () => (location.hash = `#/tt/${res.timetable_id}`), "primary")));
    } else {
      kids.push(h("div", { class: "progress fail" }, icon("alert", 18), h("div", null, h("b", null, cancelled ? "Stopped before a timetable was found." : `No timetable produced (${res.status}).`), (res.messages || []).map((m) => h("div", { class: "small" }, m)))));
    }
    box.replaceChildren(...kids);
    return j;
  }
}

/* ====================================================================== timetable view */
let TV = null;

async function viewTT(id, keep = false) {
  const r = await api("GET", `/api/timetables/${id}`);
  const prev = TV && TV.tt.id === id ? TV : null;
  TV = {
    ...r,
    tt: r.timetable,
    nm: names(r.data),
    mode: prev?.mode || "college",
    who: prev?.who || r.data.sections[0]?.id || "",
    sel: keep && prev ? prev.sel : null,
    compare: prev?.compare || null,
    showTeachers: prev?.showTeachers ?? false,
  };
  TV.bad = new Set();
  TV.warn = new Set();
  for (const i of r.issues) for (const f of i.flats) (i.severity === "error" ? TV.bad : TV.warn).add(f);
  if (TV.sel) {
    const ids = new Set(TV.sel.ids);
    const parts = TV.flats.filter((f) => ids.has(f.id) || (TV.sel.entry !== null && TV.sel.entry !== undefined && f.entry === TV.sel.entry));
    TV.sel = parts.length ? selFromParts(parts) : null;
  }
  CTX = { termId: r.term.id, termName: r.term.name };
  NAV = "timetables";
  renderSide();
  setCrumbs([{ label: "Academic terms", href: "#/terms" }, { label: r.term.name, href: `#/term/${r.term.id}/overview` }, { label: "Timetables", href: `#/term/${r.term.id}/timetables` }, { label: r.timetable.name }]);
  drawTT();
}

function selFromParts(parts) {
  const p0 = parts[0];
  return { ids: parts.map((p) => p.id), entry: p0.entry, day: p0.day, period: p0.period, duration: p0.duration, parts };
}

function drawTT() {
  const { tt, data } = TV;
  const ro = !canEdit();
  const gen = tt.kind === "generated";
  const st = data.settings;

  const dl = menu(btn("Download", "download", null, "", { "aria-haspopup": "true" }), [
    { label: "Master timetable — PDF", sub: "College format with letterhead, allotment and signatures", icon: "file", run: () => download(`/api/timetables/${tt.id}/export.pdf?kind=master`) },
    { label: "Section-wise — PDF", sub: "One page per section, for notice boards", icon: "file", run: () => download(`/api/timetables/${tt.id}/export.pdf?kind=section`) },
    { label: "Faculty-wise — PDF", sub: "One page per faculty member", icon: "file", run: () => download(`/api/timetables/${tt.id}/export.pdf?kind=teacher`) },
    { label: "Room & lab-wise — PDF", sub: "One page per room / laboratory", icon: "file", run: () => download(`/api/timetables/${tt.id}/export.pdf?kind=room`) },
    "-",
    { label: "Excel workbook", sub: "Master in college format + every section, faculty and room", icon: "sheet", run: () => download(`/api/timetables/${tt.id}/export.xlsx`) },
    { label: "CSV for the ERP", sub: "One row per class (e.g. Contineo upload)", icon: "sheet", run: () => download(`/api/timetables/${tt.id}/export.csv`) },
    "-",
    { label: "Print this view", sub: "Uses the browser's print dialog", icon: "printer", run: () => window.print() },
  ]);
  const more = ro ? null : menu(btn("", "more", null, "", { title: "More actions" }), [
    { label: tt.published ? "Unpublish public link" : "Publish public link", sub: "A read-only page for students and faculty", icon: "link", run: () => ttMore("pub") },
    { label: "Rename", icon: "file", run: () => ttMore("ren") },
    { label: "Duplicate", icon: "copy", run: () => ttMore("dup") },
    ...(gen ? [{ label: "Lock every class", sub: "Locked classes never move", icon: "lock", run: () => ttMore("lock") }, { label: "Unlock every class", icon: "unlock", run: () => ttMore("unlock") }] : []),
    "-",
    { label: "Delete timetable", icon: "trash", danger: true, run: () => ttMore("del") },
  ]);
  const finalLocked = tt.status === "final";
  const status = h("select", { disabled: ro || (finalLocked && !isAdmin()), title: "Workflow status",
    onchange: (e) => guarded(async () => {
      const v = e.target.value;
      if (v === "final" && !(await confirmBox("Approve this timetable as FINAL? Editing will be locked until the HOD sets it back to Tentative.", "Approve as Final"))) { e.target.value = tt.status; return; }
      await api("PATCH", `/api/timetables/${tt.id}`, { revision: tt.revision, status: v });
      toast(v === "final" ? "Approved as Final." : "Status updated.");
      viewTT(tt.id, true);
    }) },
    [["draft", "Status: Draft"], ["tentative", "Status: Tentative"], ["final", "Status: Final (HOD approved)"]].map(([s, l]) => h("option", { value: s, selected: tt.status === s, disabled: s === "final" && !isAdmin() && tt.status !== "final" }, l)));

  const solver = tt.meta?.solver;
  const sub = [
    gen ? (tt.meta?.source === "repair" ? "Fixed after changes" : "Generated") : "Hand-made timetable imported for checking",
    st.term_label,
    `created ${fmtTime(tt.created_at)}`,
    solver ? `solver: ${solver.status}, ${solver.seconds}s` : null,
  ].filter(Boolean).join(" · ");

  const head = pageHead(tt.name, sub, [
    gen && !ro && !finalLocked ? btn("Undo", "undo", () => ttAction("undo"), "", { disabled: !tt.undo, title: "Undo the last edit" }) : null,
    gen && !ro ? btn("Fix after changes", "refresh", repairTT, "", { title: "Remove every error while moving as few classes as possible" }) : null,
    status, dl, more,
  ], [statusBadge(tt.status), ...countBadges(TV.counts)]);

  const notes = [];
  if (tt.meta?.note) notes.push(callout(tt.meta.note, "warn", "alert"));
  if (finalLocked) notes.push(h("div", { class: "callout brand" }, icon("shield", 18), h("div", null, h("b", null, "Approved as FINAL"), tt.meta?.approved_by ? ` by ${tt.meta.approved_by} on ${fmtTime(tt.meta.approved_at)}` : "", ". Editing is locked; the HOD can set the status back to Tentative to make changes, or use More → Duplicate.")));
  if (!gen) notes.push(callout("This timetable was made by hand and imported for checking. It can be viewed, printed, exported and compared; to edit, generate a new timetable.", "", "info"));
  if (tt.published) {
    const url = `${location.origin}/p/${tt.public_token}`;
    notes.push(h("div", { class: "callout brand" }, icon("link", 18), h("div", { class: "grow" }, "Published for students and faculty: ", h("a", { href: url, target: "_blank", rel: "noopener" }, url),
      h("div", { class: "small" }, "The public page shows the timetable as it was when last published. Publish again after edits.")),
      btn("Copy link", "copy", () => navigator.clipboard?.writeText(url).then(() => toast("Link copied.")), "sm")));
  }

  const sc = TV.scorecard || [];
  const val = (label) => sc.find((x) => x.label === label)?.value ?? 0;
  const kpis = h("div", { class: "kpis" },
    [["Rules broken", TV.counts.error, TV.counts.error ? "alert" : "check"],
      ["Classes placed", new Set(TV.flats.map((f) => f.entry ?? f.id)).size, "calendar"],
      ["Student free gaps", val("Student free periods between classes"), "clock"],
      ["Faculty over limit", val("Teachers over weekly limit"), "users"],
      ["Average lab use", `${val("Average lab use %")}%`, "flask"]].map(([l, n, i]) =>
      h("div", { class: "kpi" + (l === "Rules broken" && TV.counts.error ? " bad" : "") }, h("div", { class: "ico" }, icon(i, 19)), h("div", null, h("div", { class: "n" }, n), h("div", { class: "l" }, l)))));

  const modes = [["college", "College format"], ["section", "Section"], ["teacher", "Faculty"], ["room", "Room / lab"], ["problems", `Issues (${TV.counts.error + TV.counts.warning})`], ["workload", "Workload"], ["rooms", "Room utilisation"], ["free", "Substitutes"], ["compare", "Compare"]];
  const seg = h("div", { class: "seg" }, modes.map(([k, l]) => h("button", { class: TV.mode === k ? "on" : "", onclick: () => { TV.mode = k; drawTT(); } }, l)));
  const extra = [];
  if (["section", "teacher", "room"].includes(TV.mode)) extra.push(entitySelect());
  if (TV.mode === "college") extra.push(h("label", { class: "row", style: "gap:6px;font-weight:500" }, h("input", { type: "checkbox", checked: TV.showTeachers, onchange: (e) => { TV.showTeachers = e.target.checked; drawTT(); } }), "Show faculty"));

  const content = h("div");
  const panel = TV.sel ? selectionPanel() : null;
  $main.replaceChildren(head, ...notes, kpis,
    h("div", { style: "margin-bottom:10px" }, seg),
    extra.length ? h("div", { class: "toolbar sub" }, ...extra) : null,
    h("div", { class: "ttlayout" + (panel ? "" : " nopanel") }, content, panel ? h("div", { class: "card panel" }, h("div", { class: "card-b" }, panel)) : null));
  drawContent(content);
}

function entitySelect() {
  const { data } = TV;
  const list = TV.mode === "section" ? data.sections.map((s) => [s.id, s.name]) : TV.mode === "teacher" ? data.teachers.map((t) => [t.id, t.name]) : data.rooms.map((r) => [r.id, r.name]);
  if (!list.some(([v]) => v === TV.who)) TV.who = list[0]?.[0] || "";
  const idx = list.findIndex(([v]) => v === TV.who);
  const go = (d) => { const n = list[(idx + d + list.length) % list.length]; if (n) { TV.who = n[0]; drawTT(); } };
  return h("span", { class: "row", style: "gap:4px" },
    h("button", { class: "sm icon-only", title: "Previous", onclick: () => go(-1) }, icon("chevronLeft", 16)),
    h("select", { onchange: (e) => { TV.who = e.target.value; drawTT(); } }, list.map(([v, l]) => h("option", { value: v, selected: v === TV.who }, l))),
    h("button", { class: "sm icon-only", title: "Next", onclick: () => go(1) }, icon("chevronRight", 16)));
}

function gridOpts() {
  return {
    bad: TV.bad,
    warn: TV.warn,
    selectedIds: TV.sel ? new Set(TV.sel.ids) : null,
    onClick: (g) => { TV.sel = selFromParts(g.parts); drawTT(); },
  };
}

function drawContent(box) {
  const { data, flats } = TV;
  const st = data.settings;
  const title = `${TV.tt.status === "final" ? "Final" : TV.tt.status === "tentative" ? "Tentative" : "Draft"} Time Table ${st.term_label || ""}`;
  if (TV.mode === "college") {
    box.append(
      h("div", { class: "ttwrap" }, printHeader(st, title), collegeGrid(TV.college, {
        teachers: TV.showTeachers,
        selectedIds: TV.sel ? new Set(TV.sel.ids) : null,
        onClick: (c) => { const ids = new Set(c.ids || []); const parts = TV.flats.filter((f) => ids.has(f.id)); if (parts.length) { TV.sel = selFromParts(parts); drawTT(); } },
      }), signatures(st)),
      h("div", { class: "legend", style: "margin-top:10px" },
        h("span", null, h("i", { style: "background:#e9eaee" }), "Lab (batches rotate)"),
        h("span", null, h("i", { style: "background:#f1f2f5" }), "Shared / fixed activity"),
        h("span", null, h("i", { style: "background:#fde4e1;border-color:#f97066" }), "Rule broken"),
        h("span", null, h("i", { style: "background:repeating-linear-gradient(135deg,#f7f7f9,#f7f7f9 3px,#eceef2 3px,#eceef2 6px)" }), "No-class period"),
        h("span", null, "Click any class for details", TV.tt.kind === "generated" && canEdit() ? " and to move it" : "", ".")),
    );
  } else if (["section", "teacher", "room"].includes(TV.mode)) {
    const label = TV.mode === "section" ? `Section ${TV.nm.section[TV.who]}` : TV.mode === "teacher" ? TV.nm.teacherFull[TV.who] : `Room ${TV.nm.room[TV.who]}`;
    box.append(h("div", { class: "ttwrap" }, printHeader(st, `${title} — ${label}`), entityGrid(st, flats, TV.mode, TV.who, TV.nm, gridOpts()), signatures(st, TV.mode === "section" ? data.sections.find((s) => s.id === TV.who)?.semester : "")));
    const mine = TV.issues.filter((i) => i[TV.mode] === TV.who || i.flats.some((f) => flats.find((x) => x.id === f && (x.sections.includes(TV.who) || x.teachers.includes(TV.who) || x.rooms.includes(TV.who)))));
    if (mine.length) box.append(h("div", { style: "margin-top:16px" }, card("Issues here", null, h("div", { class: "card-b" }, issueList(mine, gotoIssue)))));
  } else if (TV.mode === "problems") {
    box.append(card("All issues", "Click an issue to see it in the timetable", h("div", { class: "card-b" }, issueList(TV.issues, gotoIssue))));
  } else if (TV.mode === "workload") {
    box.append(workloadTable());
  } else if (TV.mode === "rooms") {
    box.append(roomUse());
  } else if (TV.mode === "free") {
    box.append(freeTeachers());
  } else if (TV.mode === "compare") {
    box.append(compareView());
  }
}

function gotoIssue(i) {
  const f = TV.flats.find((x) => i.flats.includes(x.id));
  if (i.teacher) { TV.mode = "teacher"; TV.who = i.teacher; }
  else if (i.room) { TV.mode = "room"; TV.who = i.room; }
  else if (f) { TV.mode = "section"; TV.who = f.sections[0]; }
  else if (i.section) { TV.mode = "section"; TV.who = i.section; }
  if (f) TV.sel = selFromParts(TV.flats.filter((x) => i.flats.includes(x.id)));
  drawTT();
}

function workloadTable() {
  const s = TV.summary;
  const st = TV.data.settings;
  return card("Faculty workload", "Periods per week from this timetable (lab hours counted per batch)", h("div", { class: "tablewrap" }, h("table", { class: "data" },
    h("thead", null, h("tr", null, ["Faculty", "Cadre", "Lecture", "Lab", "Shared", "1st yr other depts", "Total", "Limit", "", ...st.days].map((x, i) => h("th", { class: i >= 2 && i !== 8 ? "num" : "" }, x)))),
    h("tbody", null, s.teachers.filter((t) => t.total > 0).sort((a, b) => b.total - a.total).map((t) => h("tr", null,
      h("td", null, h("a", { href: "#", onclick: (e) => { e.preventDefault(); TV.mode = "teacher"; TV.who = t.id; drawTT(); } }, t.name)),
      h("td", null, t.cadre), h("td", { class: "num" }, t.lecture), h("td", { class: "num" }, t.lab), h("td", { class: "num" }, t.other), h("td", { class: "num" }, t.outside || 0),
      h("td", { class: "num" }, h("b", { class: t.total > t.limit ? "bad-txt" : "" }, t.total)), h("td", { class: "num" }, t.limit),
      h("td", null, h("div", { class: "bar" + (t.total > t.limit ? " over" : "") }, h("div", { style: `width:${Math.min(100, (100 * t.total) / Math.max(1, t.limit))}%` }))),
      t.days.map((x) => h("td", { class: "num " + (x > st.max_teacher_periods_per_day ? "bad-txt" : "") }, x))))))));
}

function roomUse() {
  const s = TV.summary;
  const st = TV.data.settings;
  const halls = TV.data.rooms.filter((r) => r.type === "lecture").length;
  const labs = TV.data.rooms.filter((r) => r.type === "lab").length;
  return h("div", { class: "grid2" },
    card("Room & lab utilisation", "Periods used out of all periods in the week", h("div", { class: "tablewrap" }, h("table", { class: "data" },
      h("thead", null, h("tr", null, ["Room", "Type", "Used", "Utilisation"].map((x) => h("th", null, x)))),
      h("tbody", null, s.rooms.map((r) => h("tr", null,
        h("td", null, h("a", { href: "#", onclick: (e) => { e.preventDefault(); TV.mode = "room"; TV.who = r.id; drawTT(); } }, r.name)),
        h("td", null, r.type === "lab" ? "Laboratory" : "Lecture hall"), h("td", null, `${r.used} / ${r.slots}`),
        h("td", null, h("div", { class: "row", style: "flex-wrap:nowrap" }, h("div", { class: "bar grow" }, h("div", { style: `width:${r.percent}%` })), h("span", { class: "mono small" }, `${r.percent}%`))))))))),
    card("Rooms in use each period", `Halls / labs in use. The department has ${halls} halls and ${labs} labs; red means completely full.`, h("div", { class: "tablewrap" }, h("table", { class: "data" },
      h("thead", null, h("tr", null, h("th", null, ""), st.periods.map((p) => h("th", { class: "num" }, p.label)))),
      h("tbody", null, st.days.map((d, di) => h("tr", null, h("th", null, d), (s.peak[di] || []).map((c) => h("td", { class: "num " + (c.halls >= halls || c.labs >= labs ? "bad-txt" : "") }, `${c.halls} / ${c.labs}`)))))))));
}

function freeTeachers() {
  const st = TV.data.settings;
  const day = h("select", null, st.days.map((d, i) => h("option", { value: i }, d)));
  const per = h("select", null, st.periods.map((p, i) => h("option", { value: i }, `Period ${p.label}${p.start ? ` (${p.start}–${p.end})` : ""}`)));
  const out = h("div");
  const go = () => guarded(async () => {
    const r = await api("GET", `/api/timetables/${TV.tt.id}/free-teachers?day=${day.value}&period=${per.value}`);
    out.replaceChildren(h("div", { class: "tablewrap" }, h("table", { class: "data" }, h("thead", null, h("tr", null, ["Available faculty", "Cadre", "Periods that day", "Periods that week"].map((x, i) => h("th", { class: i > 1 ? "num" : "" }, x)))),
      h("tbody", null, r.free.map((t) => h("tr", null, h("td", null, t.name), h("td", null, t.cadre), h("td", { class: "num" }, t.today), h("td", { class: "num" }, t.week)))))));
  });
  day.addEventListener("change", go);
  per.addEventListener("change", go);
  go();
  return card("Find a substitute", "Faculty free at the chosen time, least loaded first", h("div", { class: "card-b stack" }, h("div", { class: "row" }, h("label", { class: "field" }, "Day", day), h("label", { class: "field" }, "Period", per)), out));
}

function compareView() {
  const box = h("div", { class: "stack" }, card(null, null, h("div", { class: "card-b row" }, h("span", { class: "spinner" }), "Loading…")));
  guarded(async () => {
    const r = await api("GET", `/api/terms/${TV.term.id}/timetables`);
    const others = r.timetables.filter((t) => t.id !== TV.tt.id);
    if (!others.length) return box.replaceChildren(callout("There is no other timetable in this term to compare with. Import the hand-made timetable (Import & export) or generate another one."));
    if (!others.some((t) => t.id === TV.compare)) TV.compare = (others.find((t) => t.kind !== TV.tt.kind) || others[0]).id;
    const sel = h("select", { onchange: (e) => { TV.compare = +e.target.value; drawTT(); } }, others.map((t) => h("option", { value: t.id, selected: TV.compare === t.id }, `${t.name} (${t.kind === "imported" ? "hand-made" : "generated"})`)));
    const d = await api("GET", `/api/timetables/${TV.tt.id}/compare/${TV.compare}`);
    const A = d.a, B = d.b;
    const rows = A.scorecard.map((m, i) => {
      const b = B.scorecard[i];
      let ca = "", cb = "";
      if (m.better === "low" && m.value !== b.value) { ca = m.value < b.value ? "better" : "worse"; cb = m.value < b.value ? "worse" : "better"; }
      return h("tr", null, h("td", null, m.label), h("td", { class: "num " + ca }, m.value), h("td", { class: "num " + cb }, b.value));
    });
    const verdict = A.counts.error === B.counts.error
      ? `Both timetables break ${A.counts.error} rule(s).`
      : `“${A.counts.error < B.counts.error ? A.name : B.name}” breaks ${Math.min(A.counts.error, B.counts.error)} rule(s); “${A.counts.error < B.counts.error ? B.name : A.name}” breaks ${Math.max(A.counts.error, B.counts.error)}.`;
    const secs = TV.data.sections;
    if (!secs.some((s) => s.id === TV.who)) TV.who = secs[0]?.id;
    const secSel = h("select", { onchange: (e) => { TV.who = e.target.value; drawTT(); } }, secs.map((s) => h("option", { value: s.id, selected: s.id === TV.who }, `Section ${s.name}`)));
    const side = (X) => card(X.name, X.kind === "imported" ? "Hand-made" : "Generated", h("div", { class: "ttwrap", style: "border:none;box-shadow:none;border-radius:0" },
      entityGrid(TV.data.settings, X.flats, "section", TV.who, TV.nm, { bad: new Set(X.bad) })), h("div", { class: "row" }, ...countBadges(X.counts)));
    box.replaceChildren(
      h("div", { class: "toolbar" }, h("b", null, "Compare with"), sel),
      h("div", { class: "callout " + (A.counts.error === B.counts.error ? "" : "brand") }, icon("compare", 18), h("div", null, h("b", null, verdict), h("div", { class: "small" }, "Green = better, red = worse. Every number is computed with the same rules for both timetables."))),
      card("Scorecard", null, h("div", { class: "tablewrap" }, h("table", { class: "data score" },
        h("thead", null, h("tr", null, h("th", null, "Measure"), h("th", { class: "num" }, A.name), h("th", { class: "num" }, B.name))), h("tbody", null, rows)))),
      h("div", { class: "toolbar", style: "margin-top:8px" }, h("b", null, "Side by side"), secSel),
      h("div", { class: "vs" }, side(A), side(B)),
    );
  });
  return box;
}

function selectionPanel() {
  const g = TV.sel;
  const { data, tt } = TV;
  const st = data.settings;
  const nm = TV.nm;
  const gen = tt.kind === "generated";
  const ro = !canEdit();
  const end = Math.min(st.periods.length - 1, g.period + g.duration - 1);
  const related = TV.issues.filter((i) => i.flats.some((f) => g.ids.includes(f)));
  const kids = [
    h("div", { class: "row", style: "flex-wrap:nowrap" }, h("b", { class: "grow", style: "font-size:15px" }, g.parts.map((p) => p.label).join(" / ")), h("button", { class: "sm ghost icon-only", title: "Close", onclick: () => { TV.sel = null; drawTT(); } }, icon("x", 16))),
    h("dl", { class: "kv" },
      h("dt", null, "When"), h("dd", null, `${st.days[g.day]}, period ${st.periods[g.period]?.label}${g.duration > 1 ? "–" + st.periods[end]?.label : ""}`, h("div", { class: "muted small" }, `${st.periods[g.period]?.start}–${st.periods[end]?.end}`)),
      h("dt", null, "Section"), h("dd", null, g.parts[0].sections.map((s) => nm.section[s]).join(", ")),
      ...g.parts.flatMap((p) => [
        h("dt", null, p.batch !== null && p.batch !== undefined ? `Batch ${p.batch + 1}` : "Faculty"),
        h("dd", null, p.batch !== null && p.batch !== undefined ? h("div", null, p.label) : null, p.teachers.map((t) => nm.teacherFull[t]).join(", ") || h("span", { class: "muted" }, "No faculty"),
          h("div", { class: "muted small" }, p.rooms.filter(Boolean).map((r) => nm.room[r]).join(", ") || (p.rooms.length ? "No room" : "No room needed"), p.row ? ` · Excel row ${p.row}` : "")),
      ])),
  ];
  if (related.length) kids.push(h("div", null, h("div", { style: "font-weight:600;margin-bottom:6px" }, "Issues"), issueList(related)));
  if (gen && !ro && TV.tt.status !== "final" && g.entry !== null && g.entry !== undefined) {
    const e = TV.entries[g.entry];
    const u = TV.units[e.key];
    if (u) {
      const roomsBox = [];
      u.reqs.forEach((req, i) => {
        if (!req.active) return;
        roomsBox.push(h("label", { class: "field" }, req.label || "Room",
          h("select", { onchange: (ev) => { const rooms = e.rooms.slice(); while (rooms.length < u.reqs.length) rooms.push(null); rooms[i] = ev.target.value || null; patchEntry(g.entry, { rooms }); } },
            h("option", { value: "" }, "— none —"), req.options.map((rid) => h("option", { value: rid, selected: e.rooms[i] === rid }, nm.room[rid])))));
      });
      if (roomsBox.length) kids.push(h("div", { class: "stack", style: "gap:8px" }, roomsBox));
      kids.push(h("label", { class: "row", style: "gap:8px;flex-wrap:nowrap;align-items:flex-start;font-weight:500" },
        h("input", { type: "checkbox", checked: e.locked, onchange: (ev) => patchEntry(g.entry, { locked: ev.target.checked }) }),
        h("span", null, "Lock this class", h("div", { class: "muted small" }, "Generation and “Fix after changes” keep it here"))));
      const opts = h("div", null, h("div", { class: "row muted small" }, h("span", { class: "spinner" }), "Finding the best slots…"));
      kids.push(h("div", null, h("div", { style: "font-weight:600;margin-bottom:6px" }, "Move to"), opts));
      guarded(async () => {
        const r = await api("GET", `/api/timetables/${tt.id}/entries/${g.entry}/options`);
        opts.replaceChildren(h("div", { class: "muted small", style: "margin-bottom:6px" }, "Green slots cause no new problem. A free room is chosen automatically."),
          ...r.options.slice(0, 24).map((o) => h("div", { class: "opt " + (o.new_errors ? "meh" : "good"), onclick: () => patchEntry(g.entry, { day: o.day, period: o.period }) },
            icon(o.new_errors ? "alert" : "check", 15),
            h("div", { class: "grow" }, h("b", null, slotName(st, o.day, o.period)), o.rooms.filter(Boolean).length ? h("span", { class: "muted small" }, "  " + o.rooms.filter(Boolean).map((x) => nm.room[x]).join(", ")) : null,
              o.new_errors ? h("div", { class: "small bad-txt" }, `${o.new_errors} new problem(s): ${o.problems.join("; ")}`) : null),
            o.fixed_errors ? badge(`fixes ${o.fixed_errors}`, "ok") : null)));
      });
    } else {
      kids.push(callout("This class no longer exists in the master data."), btn("Remove from timetable", "trash", () => ttEntryDelete(g.entry), "danger"));
    }
  }
  return kids;
}

async function patchEntry(idx, body) {
  await guarded(async () => {
    await api("PATCH", `/api/timetables/${TV.tt.id}/entries/${idx}`, { revision: TV.tt.revision, ...body });
    TV.sel = { ids: [], entry: idx };
    await viewTT(TV.tt.id, true);
    toast(body.day !== undefined ? "Class moved." : "Saved.");
  });
}

async function ttEntryDelete(idx) {
  if (!(await confirmBox("Remove this class from the timetable?", "Remove", true))) return;
  await guarded(async () => {
    await api("DELETE", `/api/timetables/${TV.tt.id}/entries/${idx}?revision=${TV.tt.revision}`);
    TV.sel = null;
    viewTT(TV.tt.id, true);
  });
}

async function ttAction(what) {
  await guarded(async () => {
    if (what === "undo") await api("POST", `/api/timetables/${TV.tt.id}/undo`, { revision: TV.tt.revision });
    TV.sel = null;
    await viewTT(TV.tt.id, true);
    toast("Last edit undone.");
  });
}

async function repairTT() {
  const limit = h("select", null, [[30, "30 seconds"], [60, "1 minute"], [120, "2 minutes"], [300, "5 minutes"]].map(([v, l]) => h("option", { value: v, selected: v === 60 }, l)));
  const v = await modal("Fix after changes", h("div", { class: "stack" },
    h("p", { style: "margin:0" }, "Use this after changing the master data — for example a new faculty allotment. This timetable is kept unchanged; a new version is created that removes every error while moving as few classes as possible. Locked classes never move."),
    h("label", { class: "field" }, "Search time", limit)), [{ label: "Cancel", value: null }, { label: "Start", value: "go", primary: true, icon: "refresh" }]);
  if (v !== "go") return;
  await guarded(async () => {
    const j = await api("POST", `/api/timetables/${TV.tt.id}/repair`, { time_limit: +limit.value });
    const box = h("div", { class: "stack" });
    const back = h("div", { class: "modal-back" }, h("div", { class: "modal wide" }, h("div", { class: "mh" }, h("h3", null, "Fixing the timetable")), h("div", { class: "mb" }, box)));
    document.body.appendChild(back);
    const res = await followJob(j.job, box);
    const r = res?.result;
    const diff = r?.diff;
    box.append(
      diff ? card(`${diff.changes.length} change(s)`, `${diff.unchanged} class(es) unchanged`, h("div", { class: "tablewrap", style: "max-height:300px" }, h("table", { class: "data" },
        h("thead", null, h("tr", null, ["Change", "Class", "Section", "Was", "Now"].map((x) => h("th", null, x)))),
        h("tbody", null, diff.changes.slice(0, 80).map((c) => h("tr", null, h("td", null, badge(c.type, c.type === "moved" ? "brand" : "neutral")), h("td", null, c.label), h("td", null, c.sections), h("td", null, c.from), h("td", null, c.to))))))) : null,
      h("div", { class: "row end" }, btn("Close", null, () => back.remove()),
        r?.timetable_id ? btn("Open the fixed version", "chevronRight", () => { back.remove(); location.hash = `#/tt/${r.timetable_id}`; }, "primary") : null));
  });
}

async function ttMore(v) {
  const tt = TV.tt;
  await guarded(async () => {
    if (v === "pub") {
      if (!tt.published && TV.counts.error && !(await confirmBox(`This timetable still breaks ${TV.counts.error} rule(s). Publish it anyway?`, "Publish"))) return;
      await api("POST", `/api/timetables/${tt.id}/publish`, { revision: tt.revision, published: !tt.published });
      toast(tt.published ? "Public link switched off." : "Published. The link is shown at the top of the page.");
    } else if (v === "ren") {
      const name = await prompt("Rename timetable", "Name", tt.name);
      if (!name) return;
      await api("PATCH", `/api/timetables/${tt.id}`, { revision: tt.revision, name });
    } else if (v === "dup") {
      const name = await prompt("Duplicate timetable", "Name of the copy", `${tt.name} (copy)`);
      if (!name) return;
      const r = await api("POST", `/api/timetables/${tt.id}/copy`, { name });
      location.hash = `#/tt/${r.id}`;
      return;
    } else if (v === "lock" || v === "unlock") {
      await api("POST", `/api/timetables/${tt.id}/lock-all`, { revision: tt.revision, locked: v === "lock" });
      toast(v === "lock" ? "Every class is locked." : "Every class is unlocked.");
    } else if (v === "del") {
      if (!(await confirmBox(`Delete “${tt.name}”? You can bring it back for 30 days under “Recently deleted”.`, "Delete timetable", true))) return;
      await api("DELETE", `/api/timetables/${tt.id}`);
      location.hash = `#/term/${TV.term.id}/timetables`;
      return;
    }
    viewTT(tt.id, true);
  });
}

/* ====================================================================== users / account */
async function viewUsers() {
  NAV = "users";
  renderSide();
  setCrumbs([{ label: "Administration" }, { label: "Users & activity log" }]);
  const users = await api("GET", "/api/users");
  const su = ME.role === "superadmin";
  const assignable = su ? ["viewer", "editor", "principal", "admin", "superadmin"] : ["viewer", "editor"];
  const uname = h("input", { type: "text", placeholder: "username" });
  const pw = h("input", { type: "password", placeholder: "at least 8 characters" });
  const role = h("select", null, assignable.map((r) => h("option", { value: r, selected: r === "editor" }, ROLE_LABEL[r])));
  const add = () => guarded(async () => { await api("POST", "/api/users", { username: uname.value.trim(), password: pw.value, role: role.value }); toast("User account created."); viewUsers(); });
  const audit = h("div", { class: "card-b" }, h("span", { class: "spinner" }));
  const rows = users.map((u) => {
    const self = u.username === ME.username;
    const manage = u.can_manage;
    const roleCell = manage && u.role !== "faculty"
      ? h("select", { onchange: (e) => guarded(async () => { await api("PATCH", `/api/users/${u.id}`, { role: e.target.value }); toast("Role changed."); viewUsers(); }) },
        assignable.map((r) => h("option", { value: r, selected: r === u.role }, ROLE_LABEL[r])))
      : badge(ROLE_LABEL[u.role] || u.role, u.role === "superadmin" ? "brand" : u.role === "admin" ? "info" : "neutral");
    return h("tr", null,
      h("td", null, h("b", null, u.username), self ? h("span", { class: "muted small" }, "  (you)") : null, u.active === 0 ? h("span", { class: "muted small" }, "  (deactivated)") : null, u.must_change ? h("div", { class: "muted small" }, "first password not changed yet") : null),
      h("td", null, roleCell, u.teacher ? h("div", { class: "muted small" }, u.teacher) : null, LV.hodDepartmentsCell(u, viewUsers)),
      h("td", null, fmtTime(u.created_at)),
      h("td", null, h("div", { class: "row end" },
        manage ? btn("Change username", null, async () => { const n = await prompt("Change username", `New username for ${u.username}`, u.username); if (n && n !== u.username) guarded(async () => { await api("PATCH", `/api/users/${u.id}`, { username: n }); toast("Username changed."); viewUsers(); }); }, "sm") : null,
        manage ? btn("Reset password", "key", async () => { const p = await prompt("Reset password", `New password for ${u.username}`); if (p) guarded(async () => { await api("PATCH", `/api/users/${u.id}`, { password: p }); toast(`Password of ${u.username} changed.`); }); }, "sm") : null,
        manage ? btn(u.active === 0 ? "Activate" : "Deactivate", null, () => guarded(async () => { await api("PATCH", `/api/users/${u.id}`, { active: u.active === 0 }); toast(u.active === 0 ? "Account activated." : "Account deactivated: the person can no longer log in; their records are kept."); viewUsers(); }), "sm") : null,
        manage ? btn("", "trash", async () => { if (await confirmBox(`Delete the account ${u.username}?`, "Delete account", true)) guarded(async () => { await api("DELETE", `/api/users/${u.id}`); viewUsers(); }); }, "sm danger", { title: "Delete account" }) : null,
        !manage && !self ? h("span", { class: "muted small" }, "Managed by the super admin") : null,
        self ? h("a", { href: "#/account", class: "small" }, "Change my password") : null)));
  });
  $main.replaceChildren(
    pageHead("Users & activity log", su
      ? "As super admin you manage every account, including the HOD (admin) account."
      : "As HOD (admin) you manage editor and viewer accounts. The super admin manages admin accounts."),
    h("div", { class: "grid2", style: "grid-template-columns:minmax(0,1fr) minmax(0,1.6fr)" },
      card("Create user account", null, h("div", { class: "card-b stack" },
        h("label", { class: "field" }, "Username", uname), h("label", { class: "field" }, "Password", pw), h("label", { class: "field" }, "Role", role),
        h("div", null, btn("Create account", "plus", add, "primary")),
        h("table", { class: "data" }, h("tbody", null,
          h("tr", null, h("td", null, h("b", null, "Super admin")), h("td", { class: "small" }, "Everything, including HOD account and password")),
          h("tr", null, h("td", null, h("b", null, "Admin (HOD)")), h("td", { class: "small" }, "Approves Final timetables, manages editors and viewers, deletes terms")),
          h("tr", null, h("td", null, h("b", null, "Principal")), h("td", { class: "small" }, "Approves leave that needs the principal; leave reports; views timetables")),
          h("tr", null, h("td", null, h("b", null, "Editor")), h("td", { class: "small" }, "Prepares master data and timetables")),
          h("tr", null, h("td", null, h("b", null, "Viewer")), h("td", { class: "small" }, "Views, prints and downloads")),
          h("tr", null, h("td", null, h("b", null, "Faculty")), h("td", { class: "small" }, "Sees only their own timetable, IA test duties and leave")))))),
      card("User accounts", `${users.length} account(s)`, h("div", { class: "tablewrap" }, h("table", { class: "data" },
        h("thead", null, h("tr", null, ["Username", "Role", "Created", "Actions"].map((x) => h("th", null, x)))), h("tbody", null, rows))))),
    card("Faculty logins", "Every faculty member gets a view-only login to see their own timetable and IA test duties", facultyLogins()),
    card("Activity log", "Latest 100 actions", audit),
  );
  const log = await api("GET", "/api/audit");
  audit.replaceChildren(h("div", { class: "tablewrap", style: "max-height:460px" }, h("table", { class: "data" }, h("thead", null, h("tr", null, ["When", "User", "Action", "Details"].map((x) => h("th", null, x)))),
    h("tbody", null, log.slice(0, 100).map((a) => h("tr", null, h("td", null, fmtTime(a.ts)), h("td", null, a.username || ""), h("td", null, a.action.replaceAll("_", " ")), h("td", { class: "small muted" }, a.detail || "")))))));
  audit.className = "";
}

function viewAccount(forced = false) {
  NAV = "account";
  renderSide();
  setCrumbs([{ label: "My account" }]);
  const old = h("input", { type: "password", autocomplete: "current-password" });
  const n1 = h("input", { type: "password", autocomplete: "new-password" });
  const n2 = h("input", { type: "password", autocomplete: "new-password" });
  const hint = h("p", { class: "pwhint", role: "status" });
  const save = h("button", { type: "submit", class: "primary" }, icon("key", 15), "Change password");
  const check = () => {
    const a = n1.value, b = n2.value;
    hint.textContent = !a ? "Use at least 8 characters." : a.length < 8 ? `${8 - a.length} more character${a.length === 7 ? "" : "s"} needed.` : !b ? "Now type it once more." : a !== b ? "The two new passwords are different." : "Both are the same.";
    hint.classList.toggle("ok", a.length >= 8 && a === b);
    save.disabled = !(old.value && a.length >= 8 && a === b);
  };
  for (const x of [old, n1, n2]) x.addEventListener("input", check);
  const go = (ev) => {
    ev.preventDefault();
    if (save.disabled) return;
    guarded(async () => {
      const r = await api("POST", "/api/me/password", { old: old.value, new: n1.value });
      if (r.token) setToken(r.token);
      toast("Password changed.");
      old.value = n1.value = n2.value = "";
      check();
      if (ME.must_change) { ME.must_change = false; location.hash = "#/"; route(); }
    });
  };
  check();
  const details = h("dl", { class: "kv lv-kv" });
  const fill = (pairs) => details.replaceChildren(...pairs.filter(([, v]) => v).flatMap(([k, v]) => [h("dt", null, k), h("dd", null, v)]));
  const role = ROLE_LABEL[ME.role] || ME.role;
  fill([["Username", ME.username], ["Account", role]]);
  if (isFaculty() && !forced)
    Promise.all([api("GET", "/api/my"), LV.mine()]).then(([r, leave]) => fill([
      ["Name", r.teacher?.name], ["Designation", r.teacher?.designation], ["Username", ME.username], ["Account", role],
      ["E-mail", leave ? leave.email || h("a", { href: "#/leave" }, "Add it on the page Take a leave") : null]])).catch(() => {});
  $main.replaceChildren(
    pageHead("My account", null),
    forced ? callout("Please choose your own password before you continue. The first password was given by the department.", "warn", "key") : null,
    h("div", { class: "account" },
      card("Change password", null, h("form", { class: "card-b stack", onsubmit: go },
        h("input", { type: "text", autocomplete: "username", value: ME.username, hidden: true }),
        passwordField("Current password", old), passwordField("New password", n1), passwordField("Repeat new password", n2), hint, h("div", null, save))),
      forced ? null : h("div", { class: "stack" }, card("Your details", null, h("div", null, h("div", { class: "card-b" }, details),
        h("div", { class: "card-b row account-links" }, btn("User manual", "book", () => window.open("/static/manual/manual.html", "_blank", "noopener")), btn("Log out", "logout", logout)))), isFaculty() || isLeaveOffice() ? IN.pushCard() : null)),
  );
}

/* ====================================================================== faculty logins (admin) */
function facultyLogins() {
  const box = h("div", { class: "card-b stack" });
  const termSel = h("select");
  const pw = h("input", { type: "text", placeholder: "first password, at least 8 characters", style: "width:260px" });
  const lab = h("input", { type: "checkbox", checked: true });
  const result = h("div");
  api("GET", "/api/terms").then((r) => termSel.replaceChildren(...r.terms.map((t) => h("option", { value: t.id }, t.name)))).catch(() => {});
  const go = () => guarded(async () => {
    if (!termSel.value) return toast("Create a term with the faculty list first.", true);
    const r = await api("POST", `/api/terms/${termSel.value}/faculty-accounts`, { password: pw.value, include_lab_staff: lab.checked });
    result.replaceChildren(
      callout(`${r.created.length} login(s) created${r.skipped.length ? `, ${r.skipped.length} already had one` : ""}. Each person must change the first password when they log in.`, "", "check"),
      r.created.length ? h("div", { class: "tablewrap", style: "max-height:320px" }, h("table", { class: "data" }, h("thead", null, h("tr", null, h("th", null, "Faculty"), h("th", null, "Username"))),
        h("tbody", null, r.created.map((x) => h("tr", null, h("td", null, x.name), h("td", null, h("code", null, x.username))))))) : null);
    toast("Faculty logins created.");
  });
  box.append(
    h("p", { class: "muted small", style: "margin:0" }, "Creates one login per faculty member of the chosen term. Username = short name in small letters (e.g. “Radha B” → radha_b). Give everyone the same first password; each one is asked to change it at the first login. People who already have a login are skipped."),
    h("div", { class: "row", style: "gap:14px;align-items:flex-end" },
      h("label", { class: "field" }, "Faculty list from term", termSel),
      h("label", { class: "field" }, "First password", pw),
      h("label", { class: "row", style: "gap:6px" }, lab, "Include lab staff"),
      btn("Create faculty logins", "users", go, "primary")),
    result,
  );
  return box;
}

/* ====================================================================== CIE / IA tests */
const IA_NAMES = ["1st IA Test", "2nd IA Test", "3rd IA Test", "Improvement Test"];
const romanSem = (s) => ({ 1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII" })[+s] || s;
const ddmmyy = (iso) => { const [y, m, d] = iso.split("-"); return `${d}-${m}-${y.slice(2)}`; };

// The settings form used to create a test timetable and to change it later.
const SEE_TIMES = [{ start: "09:30", end: "12:30" }, { start: "14:00", end: "17:00" }];
function testForm(meta, plan) {
  const name = h("input", { type: "text", value: plan?.name || IA_NAMES[0], list: "ia-names", style: "width:200px" });
  const names = h("datalist", { id: "ia-names" }, IA_NAMES.map((n) => h("option", { value: n })));
  const dates = (plan?.dates?.length ? plan.dates : ["", "", ""]).slice();
  const dateBox = h("div", { class: "row", style: "gap:8px" });
  const drawDates = () => dateBox.replaceChildren(
    ...dates.map((d, i) => h("span", { class: "row", style: "gap:2px" },
      h("input", { type: "date", value: d, oninput: (e) => { dates[i] = e.target.value; } }),
      dates.length > 1 ? h("button", { class: "sm ghost icon-only", title: "Remove date", onclick: () => { dates.splice(i, 1); drawDates(); } }, icon("x", 14)) : null)),
    btn("Add date", "plus", () => { dates.push(""); drawDates(); }, "sm"));
  drawDates();
  const chosen = new Set(plan?.semesters || []);
  const times = JSON.parse(JSON.stringify(plan?.times || {}));
  const semBox = h("div", { class: "stack" });
  const drawSems = () => semBox.replaceChildren(...meta.semesters.map((s) => {
    const on = chosen.has(s);
    const t = (times[s] ||= JSON.parse(JSON.stringify(meta.default_times[s] || [{ start: "10:00", end: "11:15" }, { start: "14:30", end: "15:45" }])));
    return h("div", { class: "row", style: "gap:10px;align-items:center" },
      h("label", { class: "row", style: "gap:6px;min-width:110px" }, h("input", { type: "checkbox", checked: on, onchange: (e) => { if (e.target.checked) chosen.add(s); else chosen.delete(s); drawSems(); } }), h("b", null, `${romanSem(s)} sem`)),
      on ? t.map((x, i) => h("span", { class: "row", style: "gap:4px" }, h("span", { class: "muted small" }, `Session ${i + 1}`),
        h("input", { type: "time", value: x.start, oninput: (e) => { x.start = e.target.value; } }), "–",
        h("input", { type: "time", value: x.end, oninput: (e) => { x.end = e.target.value; } }))) : h("span", { class: "muted small" }, "not in this test"));
  }));
  drawSems();
  let exclude = (plan?.exclude || []).slice();
  const exBox = h("div", { class: "chips", title: "Click to change" });
  const teacherOpts = () => meta.teachers.filter((t) => !t.lab).map((t) => [t.id, t.name]);
  const drawEx = () => {
    const m = Object.fromEntries(meta.teachers.map((t) => [t.id, t.name]));
    exBox.replaceChildren(...(exclude.length ? exclude.map((x) => h("span", { class: "chip" }, m[x] || "?")) : [h("span", { class: "chip empty" }, "Nobody")]));
  };
  exBox.addEventListener("click", async () => { const got = await pickMany("Faculty on leave / not available for invigilation", teacherOpts(), exclude); if (got) { exclude = got; drawEx(); } });
  drawEx();
  const perDay = h("input", { type: "number", min: 1, max: 6, value: plan?.max_per_day || 2, style: "width:70px" });
  const squad = h("input", { type: "number", min: 0, max: 10, value: plan ? plan.squad_size ?? 0 : 2, style: "width:70px" });
  const kind = h("select", { onchange: () => {
    const see = kind.value === "SEE";
    name.value = see ? "Semester End Examination" : IA_NAMES[0];
    perDay.value = see ? 1 : 2;
    for (const s of meta.semesters) times[s] = JSON.parse(JSON.stringify(see ? meta.see_times || SEE_TIMES : meta.default_times[s] || times[s]));
    drawSems();
  } }, [["CIE", "CIE (IA test)"], ["SEE", "SEE (semester end)"]].map(([v, l]) => h("option", { value: v, selected: (plan?.kind || "CIE") === v }, l)));
  const el = h("div", { class: "stack" },
    h("div", { class: "row", style: "gap:16px;align-items:flex-end" }, h("label", { class: "field" }, "Type", kind), h("label", { class: "field" }, "Name", name, names), h("label", { class: "field" }, "Papers per day (max)", perDay),
      h("label", { class: "field" }, "Squad members per half day", squad, h("small", null, "0 = no squad"))),
    h("div", { class: "field" }, h("span", null, "Test dates ", h("small", null, "(from the calendar of events — change them if the test is moved)")), dateBox),
    h("div", { class: "field" }, h("span", null, "Semesters and session times ", h("small", null, "(each semester at its own time, so the same halls serve all)")), semBox),
    h("div", { class: "field" }, h("span", null, "Faculty on leave ", h("small", null, "(never given invigilation)")), exBox),
  );
  const value = () => ({
    name: name.value.trim() || IA_NAMES[0],
    dates: dates.filter(Boolean),
    semesters: meta.semesters.filter((s) => chosen.has(s)),
    times: Object.fromEntries([...chosen].map((s) => [s, times[s]])),
    exclude,
    max_per_day: +perDay.value || 2,
    kind: kind.value,
    squad_size: Math.max(0, +squad.value || 0),
  });
  return { el, value };
}

async function tabTests(body) {
  const meta = await api("GET", `/api/terms/${T.id}/tests`);
  const ro = !canEdit();
  const form = testForm(meta, null);
  const busy = h("div");
  const make = () => {
    if (!needSaved()) return;
    guarded(async () => {
      busy.replaceChildren(h("div", { class: "progress" }, h("span", { class: "spinner" }), h("b", null, "Preparing the test timetable…")));
      try {
        const r = await api("POST", `/api/terms/${T.id}/tests`, form.value());
        location.hash = `#/test/${r.test.id}`;
      } finally { busy.replaceChildren(); }
    });
  };
  body.append(
    pageHead("Examinations", "CIE (IA test) and SEE timetables in the department format, with invigilators, squad and the attenders who bring the papers.",
      [btn("Seating & table stickers", "clipboard", () => (location.hash = `#/term/${T.id}/seating`))]),
    ro ? null : card("New examination timetable", "Theory subjects only — labs are left out automatically.", h("div", { class: "card-b stack" },
      form.el,
      callout("Semesters that use the same halls at overlapping times cannot write on the same date (for example V sem at 11:30 and VII sem at 12:00). Make a separate test timetable for them, as the department does for VII sem."),
      h("div", { class: "row" }, btn("Prepare the timetable", "wand", make, "primary")), busy)),
    card("Examination timetables of this term", `${meta.tests.length} timetable(s)`, h("div", { class: "tablewrap" }, h("table", { class: "data" },
      h("thead", null, h("tr", null, ["Test", "Semesters", "Dates", "Last changed", ""].map((x) => h("th", null, x)))),
      h("tbody", null, meta.tests.length ? meta.tests.map((t) => h("tr", null,
        h("td", null, h("a", { href: `#/test/${t.id}`, style: "font-weight:600" }, t.name)),
        h("td", null, t.semesters.map((s) => romanSem(s) + " sem").join(", ")),
        h("td", null, t.dates.map(ddmmyy).join(", ")),
        h("td", null, fmtTime(t.updated_at)),
        h("td", null, btn("Open", "chevronRight", () => (location.hash = `#/test/${t.id}`), "sm")))) : h("tr", null, h("td", { colspan: 5 }, h("div", { class: "empty-state" }, icon("clipboard", 32), h("div", null, "No test timetables yet.")))))))),
  );
}

let TS = null; // current test view

async function viewTest(id, data = null) {
  const r = data || (await api("GET", `/api/tests/${id}`));
  TS = r;
  if (!T || T.id !== r.test.term_id) await loadTerm(r.test.term_id);
  CTX = { termId: T.id, termName: T.name };
  NAV = "tests";
  renderSide();
  setCrumbs([{ label: "Academic terms", href: "#/terms" }, { label: T.name, href: `#/term/${T.id}/overview` }, { label: "Examinations", href: `#/term/${T.id}/tests` }, { label: r.test.name }]);
  drawTest();
}

function drawTest() {
  const r = TS;
  const ro = !canEdit();
  const tid = r.test.id;
  const tname = Object.fromEntries(r.teachers.map((t) => [t.id, t.name]));
  const post = (url, body) => guarded(async () => {
    document.body.classList.add("busy"); // no second change before the first one is saved
    try {
      const x = await api("POST", url, { revision: TS.test.revision, ...body });
      await viewTest(tid, x);
    } finally { document.body.classList.remove("busy"); }
  });

  const edit = async () => {
    const meta = { semesters: r.semesters, default_times: {}, teachers: r.teachers };
    const f = testForm(meta, r.plan);
    const v = await modal("Change dates, semesters or times", f.el, [{ label: "Cancel", value: null }, { label: "Save and prepare again", value: "ok", primary: true }], true);
    if (v !== "ok") return;
    guarded(async () => { const x = await api("PUT", `/api/tests/${tid}`, { revision: TS.test.revision, regenerate: true, ...f.value() }); viewTest(tid, x); toast("Test timetable prepared again."); });
  };
  const again = async () => {
    if (!(await confirmBox("Prepare the whole test timetable again? Your manual changes to sessions and invigilators will be replaced.", "Prepare again"))) return;
    guarded(async () => { const x = await api("PUT", `/api/tests/${tid}`, { revision: TS.test.revision, regenerate: true, ...r.plan }); viewTest(tid, x); toast("Prepared again."); });
  };
  const del = async () => {
    if (!(await confirmBox(`Delete “${r.test.name}”? You can bring it back for 30 days under “Recently deleted”.`, "Delete", true))) return;
    guarded(async () => { await api("DELETE", `/api/tests/${tid}`); location.hash = `#/term/${r.test.term_id}/tests`; });
  };
  const movePaper = async (row) => {
    const paper = r.papers.find((p) => p.key === row.paper);
    const sel = h("select", null, r.dates.flatMap((d, di) => Array.from({ length: paper.sessions }, (_, si) => {
      const t = r.sessions[row.sem]?.[si]?.text || `Session ${si + 1}`;
      return h("option", { value: `${di},${si}`, selected: paper.slot && paper.slot[0] === di && paper.slot[1] === si }, `${d.text} (${d.weekday}) · ${t}`);
    })));
    const v = await modal(`Move ${row.subject}`, h("div", { class: "stack" }, h("p", { class: "muted small", style: "margin:0" }, "All sections writing this paper move together. Invigilators for it are chosen again; the check shows any clash."), h("label", { class: "field" }, "Session", sel)),
      [{ label: "Cancel", value: null }, { label: "Move", value: "ok", primary: true }]);
    if (v === "ok") post(`/api/tests/${tid}/move`, { paper: row.paper, slot: sel.value.split(",").map(Number) });
  };
  const people = async (row) => {
    const staff = h("select", null, h("option", { value: "" }, "— none —"), r.teachers.filter((t) => !t.lab).map((t) => h("option", { value: t.id, selected: t.id === row.staff }, t.name)));
    let inv = row.invig.slice();
    const invBox = h("div", { class: "chips", title: "Click to change" });
    const drawInv = () => invBox.replaceChildren(...(inv.length ? inv.map((x) => h("span", { class: "chip" }, tname[x] || "?")) : [h("span", { class: "chip empty" }, "Nobody")]));
    invBox.addEventListener("click", async () => { const got = await pickMany("Invigilators", r.teachers.filter((t) => !t.lab).map((t) => [t.id, t.name]), inv); if (got) { inv = got; drawInv(); } });
    drawInv();
    const v = await modal(`${row.class} · ${row.subject} · ${row.date_text || ""}`, h("div", { class: "stack" },
      h("label", { class: "field" }, "Concerned staff", staff), h("div", { class: "field" }, h("span", null, "Faculty (invigilators)"), invBox),
      h("p", { class: "muted small", style: "margin:0" }, `Subject teacher(s): ${row.subject_teachers.join(", ") || "—"}. Halls: ${row.room_names.join(" & ")}.`)),
      [{ label: "Cancel", value: null }, { label: "Save", value: "ok", primary: true }]);
    if (v === "ok") post(`/api/tests/${tid}/people`, { row: row.key, staff: staff.value || null, invig: inv });
  };

  const editSquad = (b) => guarded(async () => {
    const { free } = await api("GET", `/api/tests/${tid}/squad-free?key=${encodeURIComponent(b.key)}`);
    const got = await pickMany(`Squad, ${b.date_text} ${b.half === "FN" ? "forenoon" : "afternoon"} (only free faculty are listed)`, free.map((x) => [x, tname[x] || "?"]), b.members);
    if (got) post(`/api/tests/${tid}/squad`, { key: b.key, members: got });
  });
  const putAtt = (attenders, again = false) => guarded(async () => { const x = await api("PUT", `/api/tests/${tid}/attenders`, { revision: TS.test.revision, attenders, again }); viewTest(tid, x); });
  const editAtt = async () => {
    const list = r.plan.attenders.map((a) => ({ ...a }));
    const box = h("div", { class: "stack" });
    const draw = () => box.replaceChildren(...list.map((a, i) => h("div", { class: "row", style: "flex-wrap:nowrap" }, h("input", { type: "text", maxlength: 80, placeholder: "Name", value: a.name, class: "grow", oninput: (e) => (a.name = e.target.value) }),
      h("input", { type: "tel", maxlength: 30, placeholder: "Phone", value: a.phone, style: "width:160px", oninput: (e) => (a.phone = e.target.value) }), btn("Remove", null, () => { list.splice(i, 1); draw(); }, "sm"))),
    btn("Add an attender", "plus", () => { list.push({ id: `a${Date.now().toString(36)}${list.length}`, name: "", phone: "" }); draw(); box.querySelectorAll('input[type="text"]')[list.length - 1]?.focus(); }, "sm"));
    if (!list.length) list.push({ id: `a${Date.now().toString(36)}`, name: "", phone: "" });
    draw();
    const v = await modal("Attenders for distributing the papers", h("div", { class: "stack" }, h("p", { class: "muted small", style: "margin:0" }, "The halls are shared out evenly. Faculty see the name and phone number of the attender next to their duty."), box),
      [{ label: "Cancel", value: null }, { label: "Save", value: "ok", primary: true }], true);
    if (v === "ok") putAtt(list.filter((a) => a.name.trim()));
  };
  const sendDuties = async () => {
    if (!(await confirmBox(`Send every faculty member their duties of “${r.test.name}”? They get a notification in the app and an e-mail (if an address is known).`, "Send"))) return;
    guarded(async () => { const x = await api("POST", `/api/tests/${tid}/notify`); toast(`Duties sent to ${x.told} faculty.${x.no_login.length ? ` No login yet: ${x.no_login.join(", ")}.` : ""}`, !!x.no_login.length); });
  };
  const squadCard = r.plan.squad_size ? card("Squad", `${r.plan.squad_size} member(s) for each half day; nobody in the squad has a hall duty, a class or leave at that time`, h("div", { class: "tablewrap" }, h("table", { class: "data" },
    h("thead", null, h("tr", null, ["Date", "Session", "Time", "Squad members", ""].map((x) => h("th", null, x)))),
    h("tbody", null, r.squad.map((b) => h("tr", { class: b.members.length < b.need ? "warn-row" : "" }, h("td", null, h("b", null, b.date_text), h("div", { class: "small muted" }, b.weekday)), h("td", null, b.half === "FN" ? "Forenoon" : "Afternoon"), h("td", null, b.time_text),
      h("td", null, b.names.join(", ") || h("span", { class: "muted" }, "nobody")), h("td", null, ro ? null : btn("Change", null, () => editSquad(b), "sm"))))))), btn("Squad list (PDF)", "download", () => download(`/api/tests/${tid}/duty.pdf?kind=squad`), "sm"))
    : ro ? null : callout("This examination has no squad. To appoint one, choose “Change dates & times” and set the number of squad members.", "", "info");
  const attCard = card("Attenders for distributing the papers", r.plan.attenders.length ? r.plan.attenders.map((a) => a.name + (a.phone ? ` (${a.phone})` : "")).join(", ") : "Nobody entered yet", r.plan.attenders.length ? h("div", { class: "tablewrap", style: "max-height:520px" }, h("table", { class: "data" },
    h("thead", null, h("tr", null, ["Date", "Papers at", "Hall", "Class", "Attender in charge"].map((x) => h("th", null, x)))),
    h("tbody", null, r.attend.map((x) => h("tr", null, h("td", null, x.date_text), h("td", null, x.time_text), h("td", null, h("b", null, x.room_name)), h("td", null, x.classes.join(", ")),
      h("td", null, ro ? x.attender_name : h("select", { "aria-label": `Attender for ${x.room_name} on ${x.date_text}`, onchange: (e) => post(`/api/tests/${tid}/attend`, { key: x.key, attender: e.target.value }) }, x.attender ? null : h("option", { value: "" }, "choose…"), r.plan.attenders.map((a) => h("option", { value: a.id, selected: a.id === x.attender }, a.name)))))))))
    : h("div", { class: "card-b muted" }, "Enter the attenders; the halls of every session are shared out between them, and the faculty on duty see who brings the papers."),
  h("div", { class: "row" }, ro ? null : btn(r.plan.attenders.length ? "Change the attenders" : "Enter the attenders", "users", editAtt, "sm"), !ro && r.plan.attenders.length > 1 ? btn("Share out again", "refresh", () => putAtt(r.plan.attenders, true), "sm") : null,
    r.plan.attenders.length ? btn("List (PDF)", "download", () => download(`/api/tests/${tid}/duty.pdf?kind=attenders`), "sm") : null));

  const bad = new Set(r.issues.filter((i) => i.severity === "error").flatMap((i) => i.rows));
  const warn = new Set(r.issues.filter((i) => i.severity === "warning").flatMap((i) => i.rows));
  const bySem = {};
  for (const row of r.rows) (bySem[row.sem] ||= []).push(row);
  const semCards = Object.keys(bySem).sort((a, b) => +a - +b).map((sem) => {
    const rows = bySem[sem];
    const trs = [];
    let last = null;
    for (const row of rows) {
      const k = row.slot ? row.slot.join(",") : "none";
      if (last !== null && k !== last) trs.push(h("tr", { class: "sep" }, h("td", { colspan: 8 })));
      last = k;
      trs.push(h("tr", { class: bad.has(row.key) ? "bad-row" : warn.has(row.key) ? "warn-row" : "" },
        h("td", null, h("b", null, row.class)),
        h("td", null, row.date_text || h("span", { class: "bad-txt" }, "not placed")),
        h("td", null, row.time_text || ""),
        h("td", null, ro ? h("b", null, row.subject) : h("a", { href: "javascript:void 0", title: "Move this paper to another session", onclick: () => movePaper(row) }, h("b", null, row.subject))),
        h("td", null, row.code),
        h("td", { class: ro ? "" : "clickable", onclick: ro ? null : () => people(row), title: ro ? null : "Change concerned staff / invigilator" }, row.staff_name || h("span", { class: "muted" }, "—")),
        h("td", { class: ro ? "" : "clickable", onclick: ro ? null : () => people(row) }, row.invig_names.length ? row.invig_names.map((n) => h("div", null, n)) : h("span", { class: "muted" }, "—")),
        h("td", null, row.room_names.join(" & "))));
    }
    const seen = new Set();
    const seat = [];
    for (const row of rows) {
      if (seen.has(row.section)) continue;
      seen.add(row.section);
      for (const s of row.seating) seat.push(h("tr", null, h("td", null, h("b", null, s.room)), h("td", null, row.class), h("td", null, s.usns || h("span", { class: "muted" }, "add USNs on the Sections page")), h("td", { class: "num" }, s.count || "")));
    }
    return card(`${romanSem(sem)} semester`, `Sessions: ${(r.sessions[sem] || []).map((x) => x.text).join(" · ")}`, h("div", { class: "card-b stack" },
      h("div", { class: "tablewrap" }, h("table", { class: "data cie" },
        h("thead", null, h("tr", null, ["Class", "Date", "Time", "Subject", "Subject code", "Concerned Staff", "Faculty", "Classrooms"].map((x) => h("th", null, x)))), h("tbody", null, trs))),
      h("h3", { style: "margin:6px 0 0;font-size:14px" }, "Seating arrangements"),
      h("div", { class: "tablewrap" }, h("table", { class: "data" }, h("thead", null, h("tr", null, ["Room", "Class", "USN range", "Students"].map((x, i) => h("th", { class: i === 3 ? "num" : "" }, x)))), h("tbody", null, seat)))));
  });

  const dl = menu(btn("Download", "download", null, "", { "aria-haspopup": "true" }), [
    { label: "Test timetable — PDF", sub: "One page per semester in the department format, with seating and duty chart", icon: "file", run: () => download(`/api/tests/${tid}/export.pdf`) },
    ...(r.plan.squad_size ? [{ label: "Squad list — PDF", sub: "Members for each half day, with space for signatures", icon: "file", run: () => download(`/api/tests/${tid}/duty.pdf?kind=squad`) }] : []),
    ...(r.plan.attenders.length ? [{ label: "Distribution of papers — PDF", sub: "Which attender goes to which hall", icon: "file", run: () => download(`/api/tests/${tid}/duty.pdf?kind=attenders`) }] : []),
    { label: "Test timetable — Excel", sub: "Same content, editable", icon: "sheet", run: () => download(`/api/tests/${tid}/export.xlsx`) },
  ]);
  $main.replaceChildren(
    pageHead(r.test.name, `${r.plan.semesters.map((s) => romanSem(s) + " sem").join(", ")} · ${r.dates.map((d) => `${d.text} (${d.weekday.slice(0, 3)})`).join(", ")}`,
      [ro ? null : btn("Send duties to faculty", "bell", sendDuties, "primary"), dl, ro ? null : btn("Change dates & times", "settings", edit), ro ? null : btn("Prepare again", "refresh", again), ro ? null : btn("", "trash", del, "danger", { title: "Delete" })], countBadges(r.counts)),
    r.messages.length ? callout(r.messages.join(" "), "warn", "alert") : null,
    card("Check", r.counts.error ? "Fix the errors before printing" : "Rooms, people and sessions are clash-free", h("div", { class: "card-b" }, issueList(r.issues))),
    ro ? null : callout("Click a subject to move that paper to another session. Click the staff / faculty cells to change who sits in the halls."),
    squadCard, attCard,
    ...semCards,
    card("Invigilation duties", `${r.duties.length} faculty member(s) on duty`, h("div", { class: "tablewrap", style: "max-height:520px" }, h("table", { class: "data" },
      h("thead", null, h("tr", null, ["Faculty", "Duties", "Details"].map((x, i) => h("th", { class: i === 1 ? "num" : "" }, x)))),
      h("tbody", null, r.duties.map((d) => h("tr", null, h("td", null, h("b", null, d.name)), h("td", { class: "num" }, d.count),
        h("td", { class: "small" }, d.items.map((x) => h("div", null, `${x.date_text} · ${x.time_text} · ${[`${x.class} ${x.subject}`.trim(), x.rooms.join(" & "), x.role].filter(Boolean).join(" · ")}`))))))))),
  );
}

/* ====================================================================== faculty: my timetable */
function periodMinutes(t) {
  const m = String(t || "").match(/(\d{1,2})[.:](\d{2})/);
  if (!m) return null;
  let hh = +m[1];
  if (hh < 8) hh += 12; // college times are written 12-hour without AM/PM (2.15 = 2:15 PM)
  return hh * 60 + +m[2];
}

/* The teacher's own timetable, kept on the device after each visit so that it opens without internet. It holds the timetable, the exam duties,
   the classes taken for colleagues, the holidays and the dates of approved leave: no balances and nothing that waits for a decision. */
const DAY = {
  key: "tt_day",
  load() { try { const x = JSON.parse(localStorage.getItem(this.key)); return x?.v === 1 && x.my?.teacher ? x : null; } catch { return null; } },
  save(my, leave, covers, days = null) {
    const off = leave ? { holidays: leave.holidays, apps: leave.apps.filter((a) => a.status === "approved").map(({ status, half, start, end, type_code, type_name }) => ({ status, half, start, end, type_code, type_name })) } : null;
    try { localStorage.setItem(this.key, JSON.stringify({ v: 1, user: ME.username, at: Date.now(), my, leave: off, covers, days })); } catch { /* storage full or switched off: only the copy is missing */ }
  },
  clear() { try { localStorage.removeItem(this.key); } catch { /* nothing kept */ } },
};
window.addEventListener("online", () => { if (document.body.classList.contains("nonet")) route(); });

/** No connection: the saved timetable, or a plain word when this device has none. */
async function viewOffline(copy, slow) {
  if (PH.canOffline(copy)) return PH.offline(copy, slow, (location.hash || "#/").slice(2).split("/"));
  PH.close();
  document.body.classList.toggle("nonet", true);
  document.body.classList.toggle("bare", !ME);
  renderBrand();
  $menu.replaceChildren();
  $top.replaceChildren();
  renderFoot();
  if (copy) return viewMy(copy, slow);
  document.body.classList.remove("fac");
  $main.replaceChildren(h("div", { class: "nonet-page" }, h("h1", null, "No internet"), h("p", null, "The app cannot reach the college server. Check the connection of this device."), btn("Try again", "refresh", () => route(), "primary")));
}

async function viewMy(saved = null, slow = false) {
  let r, leave, covers;
  if (saved) {
    document.body.classList.add("fac");
    ({ my: r, leave, covers } = saved);
  } else {
    NAV = "my";
    renderSide();
    setCrumbs([{ label: "My timetable" }]);
    try {
      [r, leave, covers] = await Promise.all([api("GET", "/api/my"), LV.mine(), api("GET", "/api/leave/me/covers?days=14").catch(() => [])]);
    } catch (e) {
      const copy = e.status === 0 && DAY.load();
      if (copy && copy.user === ME?.username) return viewOffline(copy, false);
      throw e;
    }
    document.body.classList.remove("nonet");
    if (r.teacher) DAY.save(r, leave, covers);
  }
  if (!r.teacher) {
    $main.replaceChildren(pageHead("My timetable", null), callout(r.message || "Nothing to show yet."));
    return;
  }
  const st = r.settings;
  const nm = { section: r.names.section, teacher: r.names.teacher, teacherFull: r.names.teacher, room: r.names.room, subject: r.names.subject };
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const todayISO = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const wd = now.toLocaleDateString("en-US", { weekday: "short" }).toLowerCase();
  const di = st.days.findIndex((d) => d.toLowerCase().startsWith(wd.slice(0, 3)));
  const minuteNow = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); };
  /** The classes of one day, in order; for today each one also tells whether it is over, going on or next. */
  const dayItems = (day, live) => {
    const seen = new Set();
    const rows = [];
    for (const f of r.flats.filter((x) => x.day === day).sort((x, y) => x.period - y.period)) {
      const k = `${f.period}|${f.label}`;
      if (seen.has(k)) continue;
      seen.add(k);
      const p0 = st.periods[f.period], p1 = st.periods[Math.min(st.periods.length - 1, f.period + f.duration - 1)];
      const a = periodMinutes(p0?.start), b = periodMinutes(p1?.end);
      rows.push({ f, p0, p1, a, b, state: "", section: f.sections.map((x) => r.names.section[x] || "?").join(", "), room: f.rooms.filter(Boolean).map((x) => r.names.room[x] || "?").join(", ") });
    }
    if (!live) return rows;
    const clock = (m) => `${Math.floor(m / 60) % 12 || 12}:${pad(m % 60)}`;
    for (const x of (covers || []).filter((c) => c.date === todayISO)) // classes taken today for a colleague on leave
      rows.push({ f: { label: x.label, period: x.period, duration: 1 }, p0: { start: clock(x.start_min), label: String(x.info.periods_text || "").replace(/^P/, "") }, p1: { end: clock(x.end_min) }, a: x.start_min, b: x.end_min, state: "",
        section: x.sections, room: x.info.rooms_text || "", for: x.absent_name });
    rows.sort((x, y) => (x.a ?? 0) - (y.a ?? 0));
    const mins = minuteNow();
    for (const x of rows) if (x.a !== null && x.b !== null) x.state = mins >= x.b ? "done" : mins >= x.a ? "now" : rows.some((y) => y.state === "next") ? "" : "next";
    return rows;
  };
  const dayList = (items) => items.map(({ f, p0, p1, state, section, room, for: who }) => h("div", { class: "fac-row" + (state ? " " + state : "") },
    h("div", { class: "when" }, h("b", null, `${p0?.start || ""}–${p1?.end || ""}`), h("span", null, `Period ${p0?.label}${f.duration > 1 ? "–" + p1?.label : ""}`)),
    h("div", { class: "what" }, h("b", null, f.label), h("span", null, [section, room, who ? `for ${who}` : ""].filter(Boolean).join(" · "))),
    state === "now" ? badge("Now", "ok", true) : state === "next" ? badge("Next", "info", true) : state === "done" ? badge("Over", "neutral") : null));

  /** The college day drawn to scale, from the first bell to the last: own classes in their place, a gold line at the present time. */
  const t0 = periodMinutes(st.periods[0]?.start), t1 = periodMinutes(st.periods[st.periods.length - 1]?.end);
  const dayBand = (items) => {
    const at = (m) => `${((m - t0) / (t1 - t0)) * 100}%`, wide = (m) => `${(m / (t1 - t0)) * 100}%`;
    const mins = minuteNow();
    return h("div", { class: "band", "aria-hidden": "true" },
      st.periods.map((q) => { const a = periodMinutes(q.start), b = periodMinutes(q.end);
        return h("div", { class: "slot", style: `left:${at(a)};width:${wide(b - a)}` }, h("b", null, q.label), h("span", null, `${q.start}–${q.end}`)); }),
      items.map(({ f, a, b, state, section, room, for: who }) => h("div", { class: "cls " + state, style: `left:${at(a)};width:${wide(b - a)}` }, h("b", null, f.label), h("span", null, section), h("span", null, room), who ? h("span", null, `for ${who}`) : null)),
      mins > t0 && mins < t1 ? h("div", { class: "line", style: `left:${at(mins)}` }) : null);
  };
  const place = (x) => `${x.f.label}${x.section ? `, ${x.section}` : ""}${x.room ? `, in ${x.room}` : ""}`;
  const todayBox = h("section", { class: "today" });
  const drawToday = () => {
    const off = LV.dayOff(leave, todayISO);
    const items = off ? [] : dayItems(di, true);
    const cur = items.find((x) => x.state === "now"), next = items.find((x) => x.state === "next");
    const say = off || (!r.timetable ? "The timetable is not approved yet." : !items.length ? "You have no classes today."
      : cur ? `Now: ${place(cur)}, until ${cur.p1.end}` : next ? `Next: ${place(next)}, at ${next.p0.start}` : "Your classes are over for today.");
    const then = cur && next ? `Then ${place(next)}, at ${next.p0.start}` : items.length ? `${items.length} class${items.length === 1 ? "" : "es"} today` : "";
    todayBox.replaceChildren(
      h("div", { class: "head" }, h("div", { class: "date" }, now.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })), h("h2", null, say), then ? h("p", null, then) : null),
      items.length && t0 !== null && t1 > t0 && items.every((x) => x.a !== null && x.b !== null) ? dayBand(items) : "",
      items.length ? h("div", { class: "today-list" }, dayList(items)) : "");
  };
  drawToday();
  const tick = setInterval(() => (todayBox.isConnected ? drawToday() : clearInterval(tick)), 60000);
  const none = (ic, text) => h("div", { class: "fac-none" }, icon(ic, 18), text);
  const upcoming = r.duties.filter((d) => d.date >= todayISO);
  const past = r.duties.filter((d) => d.date < todayISO).reverse();
  const dutyRow = (d) => h("div", { class: "fac-row" + (d.date < todayISO ? " done" : "") },
    h("div", { class: "when" }, h("b", null, new Date(d.date + "T00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" })), h("span", null, d.time_text)),
    h("div", { class: "what" }, h("b", null, [d.rooms.length ? `Hall ${d.rooms.join(" & ")}` : null, d.class, d.subject].filter(Boolean).join(" · ") || d.test), h("span", null, d.test),
      (d.attenders || []).map((a) => h("span", null, `Papers brought by ${a.name}`, a.phone ? [" · ", h("a", { href: `tel:${a.phone.replace(/[^+\d]/g, "")}` }, a.phone)] : null))),
    d.date < todayISO ? badge("Over", "neutral") : badge(d.role, d.role === "Invigilator" ? "info" : "brand"));

  // the week: one day at a time on a phone, the full table on a computer and on paper
  const week = h("div");
  const tabs = h("div", { class: "seg fac-days", role: "group", "aria-label": "Day" });
  const showDay = (d) => {
    tabs.replaceChildren(...st.days.map((name, i) => h("button", { type: "button", class: i === d ? "on" : "", "aria-pressed": i === d ? "true" : "false", onclick: () => showDay(i) }, name.slice(0, 3))));
    const rows = dayList(dayItems(d, false));
    week.replaceChildren(...(rows.length ? rows : [none("calendar", `No classes on ${st.days[d]}.`)]));
  };
  showDay((di + 1) % st.days.length); // today is already at the top of the page, so the next day is opened

  const grid = entityGrid(st, r.flats, "teacher", r.teacher.id, nm);
  if (di >= 0) grid.querySelectorAll("tbody > tr")[di]?.classList.add("is-today");

  const old = saved ? Math.floor((Date.now() - saved.at) / 86400000) : 0;
  $main.replaceChildren(
    pageHead(saved ? r.teacher.name : `Welcome, ${r.teacher.name}`, r.teacher.designation || "Faculty"),
    saved ? h("div", { class: "callout offline" + (old >= 3 ? " warn" : "") }, h("div", { class: "grow" }, h("b", null, slow ? "The server is slow to answer. " : "No internet. "),
      `This is your timetable as saved on ${new Date(saved.at).toLocaleString("en-IN", { weekday: "long", day: "numeric", month: "long", hour: "numeric", minute: "2-digit" })}. ${slow ? "The page renews itself as soon as the server answers." : old >= 3 ? "It may have changed since then." : "Later changes are not in it."}`),
    slow ? null : btn("Try again", "refresh", () => route())) : IN.waiting(),
    todayBox,
    saved ? null : IN.offer(),
    h("div", { class: "fac-home" },
      card("My week", r.timetable ? `${r.term.name} · ${r.timetable.status === "final" ? "approved by the HOD" : "published"}` : "Shown when the HOD approves the timetable",
        h("div", null,
          h("div", { class: "fac-week" }, tabs, week),
          h("div", { class: "card-b print-area" }, printHeader(st, `Faculty time table — ${r.teacher.name}`), h("div", { class: "tablewrap" }, grid), signatures(st))),
        btn("Print", "printer", () => { document.body.classList.add("faculty-print"); window.print(); document.body.classList.remove("faculty-print"); }, "sm")),
      h("div", { class: "side" },
        saved ? null : LV.summaryCard(leave),
        card("Exam duties", upcoming.length ? `${upcoming.length} coming up` : null,
          h("div", null, upcoming.length ? upcoming.slice(0, 3).map(dutyRow) : none("clipboard", "You have no exam duties at present."),
            upcoming.length > 3 ? h("details", { class: "fac-more" }, h("summary", null, `${upcoming.length - 3} more`), upcoming.slice(3).map(dutyRow)) : null,
            past.length ? h("details", { class: "fac-more" }, h("summary", null, `Earlier duties (${past.length})`), past.map(dutyRow)) : null)))),
  );
}

/* ====================================================================== ask the timetable (search) */
let SEARCH_LAST = "";

function searchBox() {
  const wrap = h("div", { class: "qsearch" });
  const input = h("input", { type: "search", placeholder: "Ask the timetable…", value: SEARCH_LAST, "aria-label": "Ask the timetable", autocomplete: "off" });
  const panel = h("div", { class: "qpanel" });
  let timer = null;
  let seq = 0;
  const close = () => { panel.remove(); document.removeEventListener("mousedown", outside); };
  const outside = (e) => { if (!wrap.contains(e.target)) close(); };
  const open = () => { if (!panel.isConnected) { wrap.append(panel); setTimeout(() => document.addEventListener("mousedown", outside), 0); } };
  const examples = () => close();
  const show = (r) => {
    const kids = [];
    kids.push(h("div", { class: "qhead" },
      r.understood?.length ? [h("span", { class: "muted" }, "Understood: "), r.understood.map((u) => h("span", { class: "qtag" }, u))] : null,
      r.timetable ? h("span", { class: "muted small qsrc" }, `from “${r.timetable.name}”${r.timetable.status === "final" ? " (Final)" : ""}`) : null));
    for (const a of r.answers) {
      kids.push(h("div", { class: "qcard " + a.kind },
        h("div", { class: "qt" }, icon(a.kind === "now" ? "clock" : a.kind === "free" ? "check" : a.kind === "info" ? "info" : "calendar", 15), a.title),
        h("div", { class: "ql" }, a.lines.map((l) => h("div", { class: l.startsWith("  ") ? "ind" : /^[A-Z][a-z]{2}:$/.test(l) ? "dayh" : "" }, l.trim())))));
    }
    panel.replaceChildren(...kids);
    open();
  };
  const run = async () => {
    const q = input.value.trim();
    SEARCH_LAST = q;
    if (!q) return examples();
    const my = ++seq;
    const now = new Date();
    const params = new URLSearchParams({ q, day: String((now.getDay() + 6) % 7), minute: String(now.getHours() * 60 + now.getMinutes()) });
    if (CTX?.termId) params.set("term", CTX.termId);
    try {
      const r = await api("GET", `/api/search?${params}`);
      if (my === seq) show(r);
    } catch (e) {
      if (my === seq) { panel.replaceChildren(h("div", { class: "qcard info" }, h("div", { class: "qt" }, icon("alert", 15), e.message))); open(); }
    }
  };
  input.addEventListener("focus", () => (input.value.trim() ? run() : examples()));
  input.addEventListener("click", (e) => e.stopPropagation());
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 350); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { clearTimeout(timer); run(); }
    if (e.key === "Escape") { close(); input.blur(); }
  });
  wrap.append(icon("search", 15), input);
  return wrap;
}
// press "/" anywhere to jump to the search box
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
  const inp = document.querySelector(".qsearch input");
  if (inp) { e.preventDefault(); inp.focus(); }
});

route();
