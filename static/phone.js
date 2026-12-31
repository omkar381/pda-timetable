// The teachers' phone app: Today, Week, Inbox, Leave and "Take leave", drawn for a thumb on a phone.
// It shows only for a teacher's login on a phone (in the browser or installed); everybody else, and teachers at a computer, get the website.
// The data and the rules are the same as on the website: every screen reads and writes through the same server calls.
import { h, credits, entityGrid, printHeader, signatures } from "./grid.js";
import * as LV from "./leave.js";
import * as DK from "./desk.js";
import * as IN from "./inbox.js";

let U = null;
export const init = (ctx) => { U = ctx; };

/* ------------------------------------------------------------------ when this app is shown */
/** A phone by its own description and size, or the installed app in a window as narrow as a phone. */
const device = () => (U.isPhone() && Math.min(screen.width, screen.height) <= 700) || (U.isStandalone() && window.innerWidth <= 700);
export const on = () => U.me()?.role === "faculty" && device();
export const canOffline = (copy) => device() && !!copy?.days;
const BEFORE = "tt_phone"; // a teacher has used this app here: the login page then has the same look
const remember = (v) => { try { v ? localStorage.setItem(BEFORE, "1") : localStorage.removeItem(BEFORE); } catch { /* private window */ } };

let root = null, print = null;
const theme = document.querySelector('meta[name="theme-color"]'), view = document.querySelector('meta[name="viewport"]');
const WAS = { theme: theme?.content, view: view?.content };
function open() {
  if (!root) document.body.append(root = h("div", { id: "phone" }), print = h("div", { id: "tp-print" }));
  document.body.classList.add("tp");
  document.body.classList.remove("tp-login", "bare", "fac");
  if (theme) theme.content = "#2a2d2e";
  if (view) view.content = `${WAS.view}, viewport-fit=cover`;
}
/** The website takes over again: another account, or the login page. */
export function close() {
  if (!document.body.classList.contains("tp") && !document.body.classList.contains("tp-login")) return;
  GEN++;
  CUR = null;
  SHEET = null;
  TRAIL.length = 0;
  document.body.classList.remove("tp", "tp-login");
  root?.replaceChildren();
  print?.replaceChildren();
  if (theme) theme.content = WAS.theme;
  if (view) view.content = WAS.view;
}
export function loginLook() {
  close();
  let was = false;
  try { was = localStorage.getItem(BEFORE) === "1"; } catch { /* private window */ }
  if (!was || !device()) return;
  document.body.classList.add("tp-login");
  if (theme) theme.content = "#2a2d2e";
}
export const officeHere = () => remember(false);
/** Logged out, or somebody else: nothing of the last person stays. */
export function forget() { DATA.clear(); FORM = null; DESK = null; OFF = null; NET = true; USER = null; }

/* ------------------------------------------------------------------ small helpers */
const pad = (n) => String(n).padStart(2, "0");
const iso = LV.iso, num = LV.num;
const at = (s) => new Date(s + "T12:00");
const add = (s, n) => { const d = at(s); d.setDate(d.getDate() + n); return iso(d); };
const today = () => iso(new Date());
const monday = (s) => add(s, -((at(s).getDay() + 6) % 7));
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const dayName = (s) => DAYS[at(s).getDay()];
const dm = (s) => `${at(s).getDate()} ${MONTHS[at(s).getMonth()].slice(0, 3)}`;
const long = (s) => `${dayName(s)} ${at(s).getDate()} ${MONTHS[at(s).getMonth()]}`;
const short = (s) => `${dayName(s).slice(0, 3)} ${dm(s)}`;
const range = (a, b) => (a === b ? short(a) : `${dm(a)} to ${dm(b)}`);
const clock = (m) => `${Math.floor(m / 60) % 12 || 12}.${pad(m % 60)}`;
const span = (a, b) => `${clock(a)} to ${clock(b)}`;
const minute = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); };
const lasting = (m) => (m < 60 ? `${m} min` : m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : m === 60 ? "1 hour" : `${m / 60} hours`);
const count = (n, one, many = one + "s") => `${num(n)} ${n === 1 ? one : many}`;
/** "Casual Leave" becomes "Casual leave"; short forms such as VTU stay. */
const soft = (s) => String(s || "").replace(/ ([A-Z])(?=[a-z])/g, (_, c) => ` ${c.toLowerCase()}`);
const initials = (name) => String(name || "").replace(/^\s*(dr|prof|mr|mrs|ms|miss|smt|sri|shri)\.?\s+/i, "").split(/[\s.]+/).filter(Boolean).slice(0, 2).map((x) => x[0].toUpperCase()).join("") || "?";
const list = (xs) => (xs.length > 2 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs.join(" and "));
const uniq = (xs) => [...new Set(xs)];
const STAGE = { hod: "HOD", principal: "principal" };
const SENDER = { admin: "the HOD", principal: "the principal" };
const from = (x) => SENDER[x.author_role] || "the college office";
const when = (ts) => LV.whenText(ts).replace(/^Today/, "today");
const later = { get: (k) => { try { return +localStorage.getItem(k) || 0; } catch { return 0; } }, set: (k) => { try { localStorage.setItem(k, Date.now()); } catch { /* private window */ } } };

const NS = "http://www.w3.org/2000/svg";
const P = {
  left: ["M15 5l-7 7 7 7"], right: ["M9 5l7 7-7 7"], down: ["M5 9l7 7 7-7"], close: ["M6 6l12 12M18 6L6 18"], plus: ["M12 5v14M5 12h14"], tick: ["M5 12.5l4.500 4.500L19 7.500"],
  today: ["M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17z", "M12 7v5l3.400 2.200"],
  week: ["M6.500 4.500h11a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3h-11a3 3 0 0 1-3-3v-9a3 3 0 0 1 3-3z", "M9.200 4.500v15M14.800 4.500v15M3.500 9.500h17M3.500 14.500h17"],
  inbox: ["M3.500 13.500l2.700-7.600a2 2 0 0 1 1.900-1.400h7.800a2 2 0 0 1 1.900 1.400l2.700 7.600V17a2.500 2.500 0 0 1-2.500 2.500H6A2.500 2.500 0 0 1 3.500 17zM3.500 13.500H9a3 3 0 0 0 6 0h5.500"],
  leave: ["M6.500 5h11a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3h-11a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3z", "M3.500 9.800h17M8 3v4M16 3v4M9 14.800l2.100 2 3.900-3.900"],
  paper: ["M6 3.500h8l4.500 4.500v10a2.500 2.500 0 0 1-2.500 2.500H6zM13.500 3.500V8.500h5M9 12.500h6M9 16h4"], bell: ["M5 17h14l-1.600-2.400V10.500a5.400 5.400 0 0 0-10.800 0v4.100zM10 20h4"],
  tool: ["M14.500 6.500a4 4 0 0 1 5-1.500l-2.800 2.800.4 2 2 .4L21.500 7.500a4.200 4.200 0 0 1-5.800 5l-6.900 6.900a2.100 2.100 0 0 1-3-3l6.900-6.900a4.200 4.200 0 0 1 1.800-3z"],
  mail: ["M6 5.500h12a2.500 2.500 0 0 1 2.500 2.500v8a2.500 2.500 0 0 1-2.500 2.500H6A2.500 2.500 0 0 1 3.500 16V8A2.500 2.500 0 0 1 6 5.500z", "M4.500 7.500l7.500 6 7.500-6"],
  search: ["M10.800 4a6.800 6.800 0 1 0 0 13.600 6.800 6.800 0 0 0 0-13.600zM15.800 15.800l4.700 4.700"], key: ["M8 11.500a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM11 12.700L19.500 4.200M16 7.700l2.800 2.800"],
  print: ["M7 8.500V3.500h10v5M7 17H5.500a2 2 0 0 1-2-2v-4.500a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2V15a2 2 0 0 1-2 2H17M7 13.500h10v7H7z"], book: ["M12 6.500c-2-1.500-4.500-2-8-2v13c3.500 0 6 .5 8 2 2-1.500 4.500-2 8-2v-13c-3.500 0-6 .5-8 2zM12 6.500v13"],
  phone: ["M8.500 2.500h7a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2h-7a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2zM10.500 18.500h3"], question: ["M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17z", "M9.600 9.600a2.500 2.500 0 1 1 3.600 2.200c-.8.4-1.200.9-1.200 1.700M12 16.600v.1"],
};
function ic(name, size = 23, width = 1.8) {
  const s = document.createElementNS(NS, "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": width, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) s.setAttribute(k, v);
  for (const d of P[name]) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.append(p); }
  return s;
}
const chev = () => { const s = ic("right", 16, 2.4); s.style.color = "#7c8885"; return s; };

/** A button that does its work once, however often it is pressed. */
const act = (cls, kids, fn, extra = {}) => { const b = U.btn("", null, fn, cls, { type: "button", ...extra }); b.replaceChildren(...[kids].flat(9).filter((k) => k !== null && k !== undefined && k !== false)); return b; };
const card = (cls, ...kids) => h("section", { class: `p-card ${cls || ""}` }, kids);
const sec = (title, right) => h("div", { class: "p-sec" }, h("h2", { class: "p-h2" }, title), right);
const face = (name, i = 0) => h("span", { class: "p-face" + (i % 2 ? "" : " b"), "aria-hidden": "true" }, initials(name));
const pic = (name) => h("span", { class: "p-face pi", "aria-hidden": "true" }, ic(name));
const txt = (title, sub, cls = "") => h("span", { class: "p-txt" }, title, [sub].flat().filter(Boolean).map((x) => h("span", { class: cls }, x)));
const row = (left, title, sub, fn, right, cls) => act("p-row", [left, txt(title, sub, cls), right ?? null, chev()], fn);
const tag = (text, kind = "") => h("span", { class: `p-tag ${kind}` }, text);
const more = (text, fn) => act("p-more", text, fn);
const steps = (xs) => h("div", { class: "p-steps" }, xs.map((x) => h("div", { class: x.s }, h("div", { class: "r" }, h("b", null, x.s === "done" ? ic("tick", 12, 4) : x.s === "no" ? ic("close", 11, 4) : null), h("i", null)), h("p", null, x.t, x.d ? h("span", null, x.d) : null))));
const dl = (pairs) => h("dl", { class: "p-dl" }, pairs.filter((x) => x && x[1]).map(([k, v, wide]) => h("div", { class: wide ? "w" : "" }, h("dt", null, k), h("dd", null, v))));
const note = (kind, ...kids) => h("div", { class: `p-note ${kind}` }, kids);
const empty = (title, text, btn) => h("div", { class: "p-empty" }, h("h2", null, title), text ? h("p", null, text) : null, btn);

/* ------------------------------------------------------------------ moving between screens */
const TRAIL = []; // the screens of this visit, to know whether "back" stays inside the app
const TOPS = new Map(); // how far each of them was scrolled: "back" returns to the same place
const go = (to) => { if (location.hash === to) U.route(); else location.hash = to; };
const swap = (to) => { if (location.hash === to) return U.route(); TRAIL.pop(); location.replace(to); };
const back = (to) => (TRAIL.length > 1 ? history.back() : swap(to));
function step() {
  const now = location.hash || "#/", was = TRAIL[TRAIL.length - 1];
  if (was === now) { TOPS.set(now, root.querySelector(".p-scroll")?.scrollTop || 0); return false; }
  if (was) TOPS.set(was, root.querySelector(".p-scroll")?.scrollTop || 0);
  if (TRAIL[TRAIL.length - 2] === now) TRAIL.pop(); else { TRAIL.push(now); TOPS.delete(now); }
  return true;
}

/* ------------------------------------------------------------------ data: kept in memory, renewed behind the screen */
const SRC = { desk: "/api/requests/mine", my: "/api/my", leave: "/api/leave/me", reqs: "/api/leave/me/requests", done: "/api/leave/me/requests/answered", inbox: "/api/inbox", circ: "/api/circulars/mine", notes: "/api/notifications" };
const DATA = new Map();
let USER = null, NET = true, OFF = null; // OFF: {at, slow}: only the copy kept on this phone is there
const get = (k) => DATA.get(k)?.v ?? null;
const BLOCK = 35;
/** Days are read five weeks at a time, counted from this week. */
const block = (s) => { const m0 = monday(today()), n = Math.round((at(monday(s)) - at(m0)) / 86400000); return `days:${add(m0, Math.floor(n / BLOCK) * BLOCK)}`; };
const urlOf = (k) => (k.startsWith("days:") ? `/api/leave/me/days?start=${k.slice(5)}&end=${add(k.slice(5), BLOCK - 1)}` : SRC[k]);
/** A first-year duty is written in one line, "Subject · class · room": here it gets its parts like every other class. */
function tidy(x) {
  const e = String(x?.label || "").match(/^(.*): (.*) \((Invigilator|Concerned staff|Squad member)\)$/); // an exam duty that a colleague is asked to take
  if (e) { [x.test, x.label, x.role] = e.slice(1); return x; }
  const p = String(x?.label || "").split(" · ");
  if (p.length > 1) { x.label = x.name = p[0]; if ("sections_text" in x) { x.sections_text ||= p[1]; x.rooms_text ||= p[2] || ""; } else { x.sections ||= p[1]; if (x.info) x.info.rooms_text ||= p[2] || ""; else x.rooms ||= p[2] || ""; } }
  return x;
}
const TIDY = { reqs: (v) => [...v.received, ...v.sent].forEach(tidy), done: (v) => v.forEach(tidy), days: (v) => v.days.forEach((d) => d.items.forEach(tidy)) };
const NEEDED = ["my"]; // without these there is no screen; a missing other part is left out
async function fetchKeys(keys) {
  let changed = false;
  await Promise.all(keys.map(async (k) => {
    let v = null, err = null;
    try { v = await U.api("GET", urlOf(k)); } catch (e) { err = e; }
    if (err && (err.status === 0 || err.status === 401 || NEEDED.includes(k) || err.status >= 500)) throw err;
    if (v) TIDY[k.split(":")[0]]?.(v);
    const s = JSON.stringify(v);
    if (DATA.get(k)?.s !== s) { changed = true; DATA.set(k, { v, s, at: Date.now() }); } else DATA.get(k).at = Date.now();
  }));
  if (keys.some((k) => k === "my" || k.startsWith("days:"))) keep();
  if (!NET) { NET = true; changed = true; }
  return changed;
}
/** The copy for a day without internet: the timetable and the coming days, no balances and nothing that waits for an answer. */
function keep() {
  const my = get("my"), k = block(today()), days = get(k);
  if (my?.teacher && days) U.saveDay({ my, leave: null, covers: null, days: { start: k.slice(5), ...days } });
}
const reload = (...keys) => fetchKeys(keys.filter((k) => DATA.has(k)));

/* one day, one item */
const dayOf = (s) => (OFF ? OFF.days : get(block(s))?.days || []).find((x) => x.date === s) || { date: s, off: at(s).getDay() ? "" : "Sunday", leave: null, items: [] };
/** Without a timetable in force the examination duties still count. */
function itemsOf(s) {
  const d = dayOf(s), my = get("my");
  if (my?.timetable || d.leave || !my?.duties) return d.items;
  const min = (t) => { const [a, b] = String(t || "").split(":"); return +a * 60 + +b; };
  return [...d.items, ...my.duties.filter((x) => x.date === s).map((x) => ({ kind: "exam", start: min(x.start), end: min(x.end || x.start) || min(x.start) + 90, label: x.subject, name: x.subject, sections: x.class, rooms: x.rooms.join(", "), role: x.role, test: x.test, for: "" }))].sort((a, b) => a.start - b.start);
}
const subjects = () => { for (const [k, v] of DATA) if (k.startsWith("days:") && v.v?.subjects) return v.v.subjects; return {}; };
const code = (x) => { if (x.role) return /squad/i.test(x.role) ? "Squad" : x.label; const c = String(x.label || "").replace(/-B\d+$/, ""); return c.includes(" ") ? Object.entries(subjects()).find(([, n]) => n.toLowerCase() === c.toLowerCase())?.[0] || c : c; };
const batch = (x) => (String(x.label || "").match(/-(B\d+)$/) || [])[1] || "";
/** Short enough for a small box: "Introduction to C lab" becomes "Intro. C lab", five sections become "1A +4". */
const brief = (x) => { const c = code(x); return !c.includes(" ") ? c : c.split(" ").filter((w) => !/^(to|of|and|in|the|for|with|a)$/i.test(w)).map((w) => (w.length > 7 ? w.slice(0, 5) + "." : w)).join(" "); };
const few = (t) => { const xs = String(t || "").replace(/ \([^)]*\)/g, "").split(/, ?/); return xs.length > 2 ? `${xs[0]} +${xs.length - 1}` : xs.join(", "); };
const duty = (x) => (x.role ? (/squad/i.test(x.role) ? "Examination squad" : `Exam duty: ${nameOf(x.label)}`) : nameOf(x.label));
const nameOf = (label) => subjects()[label] || subjects()[String(label).replace(/-B\d+$/, "")] || label;
const title = (x) => (x.role ? (/squad/i.test(x.role) ? "Examination squad" : `Exam duty: ${x.name}`) : x.name || x.label || "Class");
const group = (x) => (x.role ? [x.role, x.test, x.sections].filter(Boolean).join(", ") : [x.sections ? `${/,/.test(x.sections) || / /.test(x.sections) ? "" : "Section "}${x.sections}` : "", batch(x) ? `batch ${batch(x)}` : ""].filter(Boolean).join(", "));
const tone = (x) => (x.kind === "cover" ? "cover" : x.kind === "exam" ? "exam" : x.lab ? "lab" : "");
const periods = () => (get("my")?.settings.periods || []).map((p, i) => { const a = U.minutes(p.start), b = U.minutes(p.end); return { i, label: p.label, a: a ?? 540 + i * 60, b: b ?? 600 + i * 60, gap: p.break_after === "long" ? 2 : p.break_after === "short" ? 1 : 0 }; });
const weekdays = () => (get("my")?.settings.days || []).map((name, i) => ({ i, name: name.slice(0, 3), n: DAYS.findIndex((d) => d.slice(0, 3).toLowerCase() === name.trim().slice(0, 3).toLowerCase()) })).filter((d) => d.n >= 0);
const closed = (di, pi) => (get("my")?.settings.closed || []).some(([d, p]) => d === di && p === pi);
const dayIndex = (s) => weekdays().find((d) => d.n === at(s).getDay())?.i ?? -1;
const offText = (d) => (d.off ? (/day$/.test(d.off) && DAYS.includes(d.off) ? "" : d.off) : "");

/** What waits for this teacher's answer, one line each. */
function waiting() {
  const asked = (get("reqs")?.received || []).filter((x) => x.status === "asked");
  const box = get("inbox")?.items || [];
  return { asked, questions: box.filter((x) => x.kind === "question"), circulars: box.filter((x) => x.kind === "circular"), get n() { return this.asked.length + this.questions.length + this.circulars.length; } };
}

/* ------------------------------------------------------------------ drawing a screen */
let GEN = 0, CUR = null, SHEET = null;
const NAV = [["today", "#/", "Today"], ["week", "#/week", "Week"], null, ["inbox", "#/inbox", "Inbox"], ["leave", "#/leave", "Leave"]];
function navBar(cur) {
  const n = OFF ? 0 : waiting().n;
  return h("nav", { class: "p-nav", "aria-label": "Main" }, h("div", { class: "p-in" }, NAV.map((x) => (x ? act("tab", [h("span", null, ic(x[0]), x[0] === "inbox" && n ? h("b", null, n > 99 ? "99+" : n) : null), x[2]], () => go(x[1]), { "aria-current": cur === x[0] ? "page" : null, "aria-label": x[0] === "inbox" && n ? `Inbox, ${n} waiting` : null })
    : act("add", ic("plus", 24, 2.3), newRequest, { "aria-label": "New request" })))));
}
const strip = () => (NET && !OFF ? null : h("div", { class: "p-net", role: "status" }, h("div", { class: "p-in" }, h("span", null, OFF?.slow ? "The server is slow. " : "No internet. ", `Saved ${when((OFF?.at || DATA.get("my")?.at || Date.now()) / 1000)}.`), act("", "Try again", () => { if (OFF) OFF = null; U.route(); }))));

function paint({ head, body, foot = null, nav = "", white = false }) {
  const old = root.querySelector(".p-scroll"), top = CUR?.painted ? old?.scrollTop || 0 : TOPS.get(location.hash || "#/") || 0;
  const s = h("div", { class: "p-scroll" + (white ? " white" : "") }, body);
  root.replaceChildren(...[strip(), head, s, foot ? h("div", { class: "p-foot" }, h("div", { class: "p-in" }, foot)) : null, nav ? navBar(nav) : null].flat().filter(Boolean));
  s.scrollTop = top;
  if (CUR && !CUR.painted) { CUR.painted = true; const t = root.querySelector("h1"); if (t && CUR.moved) { t.tabIndex = -1; t.focus({ preventScroll: true }); } }
}
const headBack = (text, to) => h("header", { class: "p-head" }, h("div", { class: "p-back p-in" }, act("p-hb", ic("left"), () => back(to), { "aria-label": "Back" }), h("h1", null, text)));
const headTitle = (text, ...kids) => h("header", { class: "p-head" }, h("div", { class: "p-in" }, h("h1", { class: "p-h1", style: kids.length ? null : "margin-bottom:18px" }, text), kids));

/** Shows a screen from what is in memory at once, and draws it again when the server has something newer. */
function screen_(keys, draw, { nav = "", title: name = "", live = true, to = "#/" } = {}) {
  const gen = ++GEN, here = () => gen === GEN;
  CUR = { keys, draw, live, painted: false, moved: step(), gen, at: Date.now() };
  const have = keys.every((k) => DATA.has(k));
  if (have) draw();
  else paint({ head: nav ? headTitle(name) : headBack(name, to), body: [h("div", { class: "p-wait" }), h("div", { class: "p-wait" }), h("p", { class: "p-grey", role: "status", style: "text-align:center" }, "Loading")], nav });
  if (CUR) CUR.painted = have && CUR.painted;
  if (OFF) return;
  fetchKeys(keys).then((changed) => { if (here() && (!have || (changed && live && !SHEET))) draw(); }).catch((e) => {
    if (!here() || e.status === 401) return;
    if (e.status === 0) NET = false;
    if (have) return e.status === 0 && live && !SHEET ? draw() : undefined;
    paint({ head: nav ? headTitle(name) : headBack(name, to), nav, body: empty(e.status === 0 ? "No internet" : "This did not open", e.status === 0 ? "Check the connection of this phone." : e.message, act("p-b1", "Try again", () => U.route())) });
  });
}

let DAY_NOW = today();
function wake(force = false) {
  if (document.hidden || !CUR || !document.body.classList.contains("tp") || OFF) return;
  if (DAY_NOW !== today()) { DAY_NOW = today(); WEEK = null; return U.route(); }
  if (!CUR.live || SHEET) return;
  const c = CUR;
  if (force || Date.now() - c.at > 60000) {
    c.at = Date.now();
    fetchKeys(uniq([...c.keys, "reqs", "inbox"])).then((x) => { if (x && CUR === c && !SHEET) c.draw(); else c.tick?.(); }).catch((e) => { if (e.status === 0 && NET && CUR === c) { NET = false; c.draw(); } });
  } else c.tick?.();
}
setInterval(wake, 30000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && CUR && Date.now() - CUR.at > 20000) wake(true); });
window.addEventListener("online", () => { if (document.body.classList.contains("tp")) { OFF = null; U.route(); } });
window.addEventListener("resize", () => { if (U.me()?.role === "faculty" && on() !== document.body.classList.contains("tp") && !OFF) U.route(); });

/* ------------------------------------------------------------------ sheets from below; the phone's back button closes them */
function sheet(name, kids) {
  if (SHEET) return SHEET;
  document.getElementById("toast").replaceChildren(); // nothing lies over the sheet
  const s = { then: null, prev: document.activeElement };
  s.close = (then) => { if (SHEET !== s) return then?.(); s.then = then || null; history.back(); };
  const x = act("p-hb", ic("close"), () => s.close(), { "aria-label": "Close" });
  s.back = h("div", { class: "p-shade" }, h("div", { class: "out", onclick: () => s.close() }), h("div", { class: "p-sheet", role: "dialog", "aria-modal": "true", "aria-label": name }, h("div", { class: "h" }, h("h2", null, name), x), h("div", { class: "bd" }, typeof kids === "function" ? kids(s) : kids)));
  for (const k of root.children) k.inert = true;
  root.append(s.back);
  SHEET = s;
  history.pushState({ sheet: 1 }, "");
  x.focus({ preventScroll: true });
  return s;
}
window.addEventListener("popstate", () => {
  const s = SHEET;
  if (!s) return;
  SHEET = null;
  s.back.remove();
  for (const k of root.children) k.inert = false;
  if (s.prev?.isConnected) s.prev.focus({ preventScroll: true });
  s.then?.();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && SHEET && !document.querySelector(".modal-back")) SHEET.close(); });

function classSheet(s, x) {
  const mine = x.role ? (get("my")?.duties || []).find((d) => d.date === s && Math.abs((Number(d.start.split(":")[0]) * 60 + Number(d.start.split(":")[1])) - x.start) < 1) : null;
  sheet(title(x), (sh) => [
    h("p", { class: "p-grey" }, x.for ? `Taken for ${x.for}` : x.role ? [x.role, x.test].filter(Boolean).join(", ") : "Your own class"),
    dl([["Date", long(s), true], ["Time", span(x.start, x.end)], [x.role ? "Hall" : "Room", x.rooms || "Not given"], [x.role ? "Class" : "Students", x.role ? x.sections : group(x), true], ...(mine?.attenders || []).map((a) => ["Papers brought by", a.phone ? [a.name, " ", h("a", { href: `tel:${a.phone.replace(/[^+\d]/g, "")}` }, a.phone)] : a.name, true])]),
    s >= today() ? h("div", { class: "go" }, act("p-b2", "Take leave on this day", () => sh.close(() => startLeave({ a: s, b: s })))) : null]);
}

/* ------------------------------------------------------------------ one class as a line of plain words */
/** The time, the full name of the subject, the students, and the room. Today's lines also say which class is on now and which are over. */
function classRow(s, x) {
  const m = minute(), here = s === today(), now = here && x.start <= m && m < x.end, over = s < today() || (here && x.end <= m), wide = String(x.rooms || "").length > 8; // a long name of a room gets a line of its own
  return act(`p-row p-cls${now ? " now" : over ? " over" : ""}`, [h("span", { class: "p-date time" }, h("b", null, clock(x.start)), `to ${clock(x.end)}`),
    h("span", { class: "p-txt" }, title(x), h("span", null, group(x)), x.for ? h("span", null, `For ${x.for}`) : null, wide ? h("span", null, `${x.role ? "Hall" : "Room"}: `, h("b", null, x.rooms)) : null, now ? h("span", { class: "on" }, "Now") : null),
    x.rooms && !wide ? h("span", { class: "p-room" }, x.role ? "Hall" : "Room", h("b", null, x.rooms)) : null], () => classSheet(s, x));
}

/* ------------------------------------------------------------------ Today */
const nextDay = (s, n = 14) => { for (let i = 1; i <= n; i++) { const d = add(s, i); if (itemsOf(d).length) return d; } return null; };
function nowCard() {
  const s = today(), d = dayOf(s), my = get("my"), items = itemsOf(s), m = minute();
  const cur = items.find((x) => x.start <= m && m < x.end), next = items.find((x) => x.start > m);
  const say = (t, sub) => h("div", { class: "say" }, h("h2", null, t), sub ? h("p", null, sub) : null);
  const what = (x) => h("div", { class: "l2" }, h("div", null, h("h2", null, title(x)), h("p", null, [group(x), x.for ? `for ${x.for}` : ""].filter(Boolean).join(", "))), x.rooms ? h("p", { class: "room" }, x.role ? "Hall" : "Room", h("b", null, x.rooms)) : null);
  const coming = () => { const n = nextDay(s); if (!n) return null; const x = itemsOf(n)[0]; return `Next: ${title(x)}, ${n === add(s, 1) ? "tomorrow" : long(n)} at ${clock(x.start)}.`; };
  let top;
  if (cur) {
    const all = cur.end - cur.start, gone = m - cur.start;
    top = [h("div", { class: "l1" }, h("span", null, `Now, until ${clock(cur.end)}`), h("b", null, `${lasting(cur.end - m)} left`)), h("div", { class: "p-bar", role: "img", "aria-label": `${gone} of ${all} minutes are over` }, h("i", { style: `width:${(100 * gone) / all}%` })), what(cur)];
  } else if (next) top = [h("div", { class: "l1" }, h("span", null, `Next, at ${clock(next.start)}`), h("b", null, `in ${lasting(next.start - m)}`)), what(next)];
  else if (d.leave && !d.leave.half) top = say(d.leave.code === "OD" ? "You are on official duty today" : "You are on leave today", d.leave.code === "OD" ? coming() : soft(d.leave.name));
  else if (offText(d) || d.off) top = say(offText(d) ? "Today is a holiday" : "No classes on a Sunday", offText(d) || coming());
  else if (!my.timetable && !items.length) top = say("No timetable yet", "It appears here as soon as the HOD approves it.");
  else if (items.length) top = say("Your classes are over for today", coming());
  else top = say("You have no classes today", coming());
  return h("div", null, card("p-now p-in", h("div", { class: "in" }, top)),
    items.length > 1 ? [h("div", { class: "p-sec p-in" }, h("h2", { class: "p-h2" }, "Today's classes")), card("p-in", items.map((x) => classRow(s, x)))] : null);
}

function waitRows(w, max = 99) {
  const reqs = w.asked.map((x, i) => row(face(x.asker_name, i), x.asker_name, `${code(x)} for ${x.sections || "a class"}, ${short(x.date)} at ${clock(x.start_min)}`, () => go(`#/request/${x.id}`)));
  const qs = w.questions.map((x) => row(pic("question"), x.title, x.text, () => go(x.link)));
  const cs = w.circulars.map((x) => row(pic("paper"), x.title, `Circular from ${from(x.circular)}`, () => go(x.link)));
  return [...qs, ...reqs, ...cs].slice(0, max);
}

/** One question at a time on the first screen: first the icon on the home screen, then messages. */
const LATER = "tt_install_later";
function offers() {
  if (OFF) return null;
  if (!U.isStandalone() && U.canInstall() && Date.now() - later.get(LATER) > 30 * 86400000) {
    const c = card("p-ask", h("div", null, h("h2", { class: "p-h2" }, "Put this app on your home screen"), h("p", null, "It then opens from its own icon, full screen, like any other app.")), h("div", { class: "p-two" }, act("p-b2 p-small", "Not now", () => { later.set(LATER); c.remove(); }), act("p-b1 p-small", "Install", U.installApp)));
    return c;
  }
  if (!IN.canPush() || IN.pushed() || IN.askedLater() || Notification.permission === "denied") return null;
  const box = h("div");
  U.api("GET", "/api/push").then((r) => r.available && box.replaceChildren(card("p-ask", h("div", null, h("h2", { class: "p-h2" }, "Get messages on this phone"), h("p", null, "Class requests, leave decisions and circulars reach you even when the app is closed.")),
    h("div", { class: "p-two" }, act("p-b2 p-small", "Not now", () => { IN.notNow(); box.replaceChildren(); }), act("p-b1 p-small", "Turn on", () => U.guarded(async () => { await IN.turnOn(); U.toast("Messages are on. A test message is on its way."); box.replaceChildren(); })))))).catch(() => {});
  return box;
}

let OFFER = null;
function drawToday() {
  const my = get("my"), s = today(), w = waiting();
  const head = (t) => h("header", { class: "p-head p-today-head" }, h("div", { class: "p-in" }, h("div", { class: "txt" }, h("p", null, long(s)), h("h1", { class: "p-h1" }, t)),
    OFF ? null : act("p-hb", ic("search"), () => go("#/find"), { "aria-label": "Find a class, a room or a teacher" }), OFF ? null : act("p-me", initials(my?.teacher?.name || U.me()?.username), () => go("#/account"), { "aria-label": `My account, ${my?.teacher?.name || U.me()?.username || ""}` })));
  if (!my?.teacher) return paint({ head: head("Welcome"), nav: "today", body: card("p-now p-in", h("div", { class: "say" }, h("h2", null, "Nothing to show yet"), h("p", null, my?.message || ""))) });
  const d = dayOf(s), items = itemsOf(s), duties = items.filter((x) => x.role).length, n = items.length - duties;
  const t = d.leave && !d.leave.half && !items.length ? (d.leave.code === "OD" ? "On official duty" : "On leave today") : !items.length && offText(d) ? "Holiday" : duties ? [n ? count(n, "class", "classes") : "", count(duties, "exam duty", "exam duties")].filter(Boolean).join(", ") : n ? `${count(n, "class", "classes")} today` : "No classes today";
  let c = nowCard();
  const nd = nextDay(s), rows = waitRows(w, 3);
  if (!OFFER || OFFER.gen !== CUR.gen) OFFER = { gen: CUR.gen, el: offers() };
  paint({ nav: "today", body: [head(t), c,
    OFF ? null : [sec("Waiting for you", w.n > 3 ? act("p-link", `See all ${w.n}`, () => go("#/inbox")) : null), card("", rows.length ? rows : h("p", { class: "p-pad p-grey" }, "Nothing. You have answered everything."))],
    OFFER.el ? h("div", { style: "margin-top:12px" }, OFFER.el) : null,
    nd ? [sec(nd === add(s, 1) ? "Tomorrow" : long(nd), dayOf(nd).leave ? tag("Half a day of leave") : null), card("", itemsOf(nd).map((x) => classRow(nd, x)))] : null] });
  CUR.tick = () => { if (!c.contains(document.activeElement) || document.activeElement === document.body) { const f = nowCard(); c.replaceWith(f); c = f; } };
}

/* ------------------------------------------------------------------ Week and Day */
let WEEK = null; // the Monday that is shown
const LIMIT = [-8, 26];
const weekNo = (m) => Math.round((at(m) - at(monday(today()))) / (7 * 86400000));
function weekHead(mode, sel) {
  const ds = weekdays().map((d) => add(WEEK, (d.n + 6) % 7)), a = ds[0] || WEEK, b = ds[ds.length - 1] || add(WEEK, 5), n = weekNo(WEEK);
  const same = at(a).getMonth() === at(b).getMonth();
  const all = ds.flatMap((s) => itemsOf(s)), mins = all.reduce((t, x) => t + x.end - x.start, 0), hrs = Math.round(mins / 60);
  const label = n === 0 ? "This week" : n === 1 ? "Next week" : n === -1 ? "Last week" : n > 0 ? `In ${n} weeks` : `${-n} weeks ago`;
  const move = (k) => { const w = add(WEEK, 7 * k); swap(mode === "week" ? `#/week/${w}` : `#/day/${add(sel, 7 * k)}`); };
  return h("header", { class: "p-head" }, h("div", { class: "p-in" }, h("div", { class: "p-week-head" }, h("div", null, h("h1", { class: "p-h1" }, same ? `${at(a).getDate()} to ${at(b).getDate()} ${MONTHS[at(b).getMonth()]}` : `${dm(a)} to ${dm(b)}`), h("p", null, `${label}: ${all.length ? `${count(all.length, "class", "classes")}, ${count(hrs, "hour")}` : "no classes"}`)),
    h("div", { class: "arr" }, act("p-hb", ic("left"), () => move(-1), { "aria-label": "Week before", disabled: n <= LIMIT[0] || (OFF && add(WEEK, -7) < OFF.start) }), act("p-hb", ic("right"), () => move(1), { "aria-label": "Next week", disabled: n >= LIMIT[1] || (OFF && add(WEEK, 7) > OFF.end) }))),
  h("div", { class: "p-seg", role: "group", "aria-label": "How to show it" }, [["day", "Day", () => swap(`#/day/${sel || (n === 0 && dayIndex(today()) >= 0 ? today() : a)}`)], ["week", "Week", () => swap(`#/week/${WEEK}`)]].map(([k, t, fn]) => act("", t, () => (k === mode ? null : fn()), { "aria-pressed": String(k === mode) })))));
}
const noClasses = () => { const my = get("my"); return !my?.teacher ? my?.message : !my.timetable && !(my.duties || []).length ? "The timetable appears here as soon as the HOD approves it." : ""; };

/** The week as a list or as the table of the notice board; the phone remembers the choice. */
const ASTABLE = "tt_phone_table";
const asTable = () => { try { return localStorage.getItem(ASTABLE) === "1"; } catch { return false; } };
const lookButton = (text, on) => h("div", { class: "p-look p-in" }, act("p-b2 p-small p-wide", text, () => { try { on ? localStorage.setItem(ASTABLE, "1") : localStorage.removeItem(ASTABLE); } catch { /* private window */ } TOPS.delete(location.hash); if (CUR) CUR.painted = false; drawWeek(); }));
const dutyCard = () => { const xs = (get("my").duties || []).filter((x) => x.date >= today()); return xs.length ? [sec("Exam duties"), card("p-in", xs.map(dutyRow))] : null; };

function drawWeek() {
  if (noClasses()) return paint({ head: headTitle("Week"), nav: "week", body: empty("No timetable yet", noClasses()) });
  if (asTable()) return drawTable();
  const fresh = !CUR?.painted && !TOPS.get(location.hash);
  const days = weekdays().map((d) => add(WEEK, (d.n + 6) % 7)).map((s) => {
    const d = dayOf(s), items = itemsOf(s), now = s === today(), free = d.leave ? null : offText(d) ? `Holiday: ${offText(d)}` : "No classes";
    return h("section", { class: `p-dayset${now ? " p-td" : s < today() ? " p-old" : ""}` }, h("div", { class: "p-sec p-in" }, h("h2", { class: "p-h2" }, long(s)), now ? tag("Today", "now") : null),
      card("p-in", d.leave ? act("p-row", [h("span", { class: "p-txt" }, soft(d.leave.name), h("span", null, d.leave.half ? `Approved for the ${d.leave.half === "FN" ? "forenoon" : "afternoon"}` : "Approved for the whole day")), chev()], () => go(`#/leave/my/${d.leave.id}`)) : null,
        items.length ? items.map((x) => classRow(s, x)) : free ? h("p", { class: "p-pad p-grey" }, free) : null));
  });
  paint({ head: weekHead("week"), nav: "week", body: [days, dutyCard(), lookButton("Show as a table", true)] });
  const box = root.querySelector(".p-scroll"), t = fresh && box?.querySelector(".p-dayset.p-td");
  if (t) box.scrollTop = t.offsetTop - box.offsetTop;
  if (WEEK === monday(today())) CUR.tick = () => { if (!SHEET) drawWeek(); };
}

function drawTable() {
  if (noClasses()) return paint({ head: headTitle("Week"), nav: "week", body: empty("No timetable yet", noClasses()) });
  const ps = periods(), H = 60, TOP = 58, GAP = [0, 10, 24];
  let y = TOP;
  const ys = ps.map((p) => { const t = y; y += H; const e = y; y += p.i === ps.length - 1 ? 0 : GAP[p.gap]; return { ...p, t, e }; });
  const total = y;
  const pos = (m) => { if (m <= ys[0].a) return ys[0].t; for (let i = 0; i < ys.length; i++) { const p = ys[i], q = ys[i + 1]; if (m <= p.b) return p.t + ((m - p.a) / (p.b - p.a)) * H; if (q && m < q.a) return p.e + ((m - p.b) / (q.a - p.b)) * (q.t - p.e); } return total; };
  const cols = weekdays().map((d) => ({ ...d, s: add(WEEK, (d.n + 6) % 7) })), seen = new Set();
  const cell = (s, x, lane, lanes) => {
    seen.add(tone(x));
    const t = pos(x.start) + 3, hgt = Math.max(40, pos(x.end) - pos(x.start) - 6);
    return act(`p-cell ${tone(x)}${code(x).includes(" ") ? " words" : ""}`, [h("b", null, brief(x)), h("span", null, [x.role ? "Exam duty" : few(x.sections), batch(x)].filter(Boolean).join(" ")), h("span", null, x.rooms)], () => classSheet(s, x),
      { style: `top:${t}px;height:${hgt}px;left:calc(${(100 * lane) / lanes}% + 2px);width:calc(${100 / lanes}% - 4px)`, "aria-label": `${long(s)}, ${span(x.start, x.end)}: ${title(x)}, ${group(x)}${x.rooms ? `, ${x.rooms}` : ""}${x.for ? `, for ${x.for}` : ""}` });
  };
  const column = (c, i) => {
    const d = dayOf(c.s), items = itemsOf(c.s), now = c.s === today(), half = d.leave?.half, kids = [];
    const laneOf = (x) => { const g = items.filter((q) => q.start < x.end && x.start < q.end); return [g.indexOf(x), g.length]; };
    const lunch = ps.find((p) => p.gap === 2), split = lunch ? ys[lunch.i].e : total;
    if (d.leave || (offText(d) && d.off)) {
      const a = half === "AN" ? split + GAP[2] : TOP, b = half === "FN" ? split : total;
      kids.push(d.leave ? act("p-away", soft(d.leave.name), () => go(`#/leave/my/${d.leave.id}`), { style: `top:${a + 3}px;height:${b - a - 6}px`, "aria-label": `${long(c.s)}: ${soft(d.leave.name)}` }) : h("div", { class: "p-away", style: `top:${a + 3}px;height:${b - a - 6}px` }, d.off));
    }
    return h("div", { class: "col" + (now ? " now" : ""), style: `height:${total}px;grid-column:${i + 2}` }, act("dh", [c.name, h("b", null, at(c.s).getDate())], () => swap(`#/day/${c.s}`), { "aria-label": `${long(c.s)}, ${items.length ? count(items.length, "class", "classes") : "no classes"}` }), kids, items.map((x) => cell(c.s, x, ...laneOf(x))));
  };
  const body = h("div", { class: "p-grid", style: `grid-template-columns:36px repeat(${cols.length}, minmax(0, 1fr));height:${total}px` },
    ys.map((p) => h("div", { class: "hour", style: `top:${p.t}px` }, h("b", null, p.label), clock(p.a))), ys.filter((p) => p.gap === 2 && p.i < ys.length - 1).map((p) => h("div", { class: "lunch", style: `top:${p.e}px;height:${GAP[2]}px` }, `Lunch, ${span(p.b, ys[p.i + 1].a)}`)),
    cols.map(column));
  const key = [["", "Class"], ["lab", "Lab"], ["cover", "For a colleague"], ["exam", "Exam duty"]].filter(([k]) => seen.has(k));
  paint({ head: weekHead("week"), nav: "week", white: true, body: [h("div", { class: "p-in" }, body, key.length ? h("div", { class: "p-key" }, key.map(([k, t]) => h("span", null, h("i", { class: k }), t))) : null),
    h("div", { class: "p-below" }, lookButton("Show as a list", false), dutyCard())] });
}
const dutyRow = (x) => row(h("span", { class: "p-date" }, h("b", null, at(x.date).getDate()), MONTHS[at(x.date).getMonth()].slice(0, 3)), [x.subject, x.class].filter(Boolean).join(", ") || x.test, [`${x.test}, ${x.time_text}`, x.rooms.length ? `${x.role}, hall ${x.rooms.join(" and ")}` : x.role], () => {
  const [a, b] = x.start.split(":").map(Number), it = itemsOf(x.date).find((i) => i.role && i.start === a * 60 + b);
  classSheet(x.date, it || { role: x.role, test: x.test, name: x.subject, label: x.subject, sections: x.class, rooms: x.rooms.join(", "), start: a * 60 + b, end: a * 60 + b + 90 });
});

function drawDay(s) {
  if (noClasses()) return paint({ head: headTitle("Week"), nav: "week", body: empty("No timetable yet", noClasses()) });
  const cols = weekdays().map((d) => ({ ...d, s: add(WEEK, (d.n + 6) % 7) })), d = dayOf(s), items = itemsOf(s), m = minute(), now = s === today(), di = dayIndex(s), out = [], used = new Set();
  const chips = h("div", { class: "p-chips" }, h("div", { class: "p-in" }, cols.map((c) => { const n = itemsOf(c.s).length; return act(c.s === today() ? "tday" : "", [h("span", null, c.name), h("b", null, at(c.s).getDate()), h("span", { class: "p-ticks" }, Array.from({ length: Math.min(n, 5) }, () => h("i", null)))], () => (c.s === s ? null : swap(`#/day/${c.s}`)), { "aria-pressed": String(c.s === s), "aria-label": `${long(c.s)}, ${n ? count(n, "class", "classes") : "no classes"}` }); })));
  const ps = periods();
  const block = (x) => {
    used.add(x);
    const cur = now && x.start <= m && m < x.end;
    return h("div", { class: "p-slot" }, h("p", null, h("b", null, clock(x.start)), x.role ? "Exam" : null), act(`p-block ${cur ? "now" : tone(x)}`, [h("span", { class: "n" }, title(x), h("span", null, [group(x), x.for ? `for ${x.for}` : ""].filter(Boolean).join(", "))), h("span", { class: "e" }, h("span", null, x.rooms), h("span", null, cur ? `${lasting(x.end - m)} left` : `to ${clock(x.end)}`))], () => classSheet(s, x), { style: `min-height:${Math.min(160, 64 + (x.end - x.start) * 0.5)}px` }));
  };
  if (d.leave) out.push(h("div", { style: "margin-bottom:12px" }, act("p-block p-wide", [h("span", { class: "n" }, soft(d.leave.name), h("span", null, d.leave.half ? `Approved for the ${d.leave.half === "FN" ? "forenoon" : "afternoon"}` : "Approved for the whole day")), null], () => go(`#/leave/my/${d.leave.id}`))));
  if (offText(d)) out.push(h("p", { class: "p-say", style: "margin:0 0 12px" }, `Holiday: ${offText(d)}. There are no classes.`));
  const whole = (d.leave && !d.leave.half) || d.off;
  ps.forEach((p, i) => {
    const xs = items.filter((x) => !used.has(x) && x.start < p.b && p.a < x.end), busy = items.some((x) => x.start < p.b && p.a < x.end);
    const mine = d.leave?.half && !busy ? (p.a >= (ps.find((q) => q.gap === 2)?.b ?? 780) ? "AN" : "FN") === d.leave.half : false;
    out.push(...xs.map(block));
    if (!busy && !whole && !closed(di, p.i)) out.push(h("div", { class: "p-slot free" }, h("p", null, h("b", null, clock(p.a))), h("div", null, mine ? "On leave" : "Free")));
    const q = ps[i + 1];
    if (p.gap && q && !whole && !closed(di, q.i) && !items.some((x) => x.start < q.a && p.b < x.end)) out.push(h("p", { class: "p-gap" }, `${p.gap === 2 ? "Lunch" : "Break"}, ${span(p.b, q.a)}`));
  });
  out.push(...items.filter((x) => !used.has(x)).map(block));
  if (!items.length && !whole) out.push(h("p", { class: "p-gap" }, "You have no classes on this day."));
  paint({ head: [weekHead("day", s), chips], nav: "week", white: true, body: h("div", { class: "p-day p-in" }, out) });
  if (now) CUR.tick = () => drawDay(s);
}

/* ------------------------------------------------------------------ Inbox */
let TAB = "open";
const stateTag = (x) => (x.status === "accepted" ? tag("You agreed", "ok") : x.status === "declined" ? tag("Declined") : tag("Not needed"));
/** What taking this class means for the day. */
function effect(x) {
  const d = dayOf(x.date), items = itemsOf(x.date).filter((i) => !(i.kind === "cover" && i.start === x.start_min && i.for === x.asker_name));
  if (d.leave && !d.leave.half) return "You are on leave that day.";
  const hit = items.find((i) => i.start < x.end_min && x.start_min < i.end);
  if (hit) return `You have ${code(hit)}${hit.sections ? `, ${hit.sections}` : ""} at this time.`;
  const next = items.find((i) => i.start >= x.end_min && i.start - x.end_min <= 15), prev = items.find((i) => i.end <= x.start_min && x.start_min - i.end <= 15);
  if (next && prev) return `You are free, between your classes at ${clock(prev.start)} and ${clock(next.start)}.`;
  if (next) return `You are free. Your own class follows at ${clock(next.start)}.`;
  if (prev) return `You are free. It comes right after your class at ${clock(prev.start)}.`;
  return items.length ? "You are free at this time." : "You have no other class that day.";
}
const soonText = (s) => { const n = Math.round((at(s) - at(today())) / 86400000); return n <= 0 ? "The class is today" : n === 1 ? "The class is tomorrow" : ""; };
const KEYS_REQ = () => ["my", "reqs", "inbox", "done", block(today())];

async function answer(ids, yes, after) {
  const xs = [...(get("reqs")?.received || [])].filter((x) => ids.includes(x.id));
  const who = xs[0]?.asker_name || "Your colleague", what = xs.length === 1 ? "this class" : `these ${xs.length} classes`;
  const send = (text) => U.guarded(async () => {
    try {
      const r = await U.api("POST", "/api/leave/me/requests/answer", { ids, accept: yes, note: text });
      U.toast(r.problems.length ? r.problems.map(LV.plainText).join(" ") : yes ? `You take ${what}. ${who} has been told.` : `Declined. ${who} has been told.`, !!r.problems.length);
    } finally {
      await reload("reqs", "inbox", "done", block(today())).catch(() => {});
    }
    after ? after() : CUR?.draw();
  });
  if (yes) return send("");
  const was = xs.some((x) => x.status === "accepted");
  const t = h("textarea", { rows: 2, maxlength: 300, placeholder: "For example: I have a meeting then" });
  sheet(was ? "You cannot take it after all?" : `Decline ${what}?`, (sh) => [h("p", { class: "p-grey", style: "margin-bottom:14px" }, was ? `${who} is told at once and has to find somebody else.` : `${who} can then ask somebody else.`), h("label", { class: "p-field" }, "Reason ", h("small", null, "(if you like)"), t),
    h("div", { class: "go" }, act("p-b1", was ? "Tell them I cannot" : "Decline", () => sh.close(() => send(t.value.trim()))), act("p-b2", "Back", () => sh.close()))]);
}

function drawInbox() {
  const w = waiting(), notes = get("notes"), unread = notes?.unread || 0;
  const head = headTitle("Inbox", h("div", { class: "p-tabs", role: "group", "aria-label": "Show" }, [["open", w.n ? `To answer, ${w.n}` : "To answer"], ["news", "Messages"], ["done", "Answered"]].map(([k, t]) => act("", [t, k === "news" && unread ? h("i", { role: "img", "aria-label": "new" }) : null], () => { if (TAB !== k) swap(k === "open" ? "#/inbox" : `#/inbox/${k}`); }, { "aria-pressed": String(TAB === k) }))));
  let body;
  if (TAB === "news") {
    const xs = notes?.items || [];
    body = xs.length ? card("p-in", xs.slice(0, 60).map((x) => act("p-row", [h("span", { class: "p-txt" }, LV.plainText(x.title), x.body ? h("span", { class: "p-clip" }, LV.plainText(x.body)) : null, h("span", null, LV.whenText(x.ts))), !x.read || FRESH.has(x.id) ? h("span", { class: "p-new", role: "img", "aria-label": "New" }) : null, x.link ? chev() : null], () => go(/^class arrangement/i.test(x.title) ? "#/week" : x.link || "#/")))) : empty("No messages yet", "Decisions on your leave, answers of colleagues and changes appear here.");
    if (unread) { xs.filter((x) => !x.read).forEach((x) => FRESH.add(x.id)); U.api("POST", "/api/notifications/read", {}).then(() => reload("notes")).catch(() => {}); }
  } else if (TAB === "done") {
    const reqs = (get("done") || []).map((x, i) => ({ at: x.answered_at || x.created_at, el: act("p-row", [face(x.asker_name, i), txt(x.asker_name, `${code(x)} for ${x.sections || "a class"}, ${short(x.date)}`), stateTag(x)], () => go(`#/request/${x.id}`)) }));
    const cs = (get("circ") || []).filter((x) => x.read_at).map((x) => ({ at: x.read_at, el: act("p-row", [pic("paper"), txt(x.title, `Circular from ${from(x)}`), tag("Read", "ok")], () => go(`#/circulars/${x.id}`)) }));
    const all = [...reqs, ...cs].sort((a, b) => b.at - a.at);
    body = all.length ? card("p-in", all.map((x) => x.el)) : empty("Nothing here yet", "What you have answered or read is kept here.");
  } else {
    const by = new Map();
    for (const x of w.asked) by.set(x.asker_key, [...(by.get(x.asker_key) || []), x]);
    const one = (x, i) => card("p-in", act("p-req", [h("span", { class: "who" }, face(x.asker_name, i), txt(x.asker_name, soonText(x.date) || `Asked ${when(x.created_at)}`, soonText(x.date) ? "warn" : ""), chev()), h("b", null, `${duty(x)}${x.sections ? `, ${x.sections}` : ""}`), h("span", null, [short(x.date), span(x.start_min, x.end_min), x.info.rooms_text].filter(Boolean).join(", ")), h("span", { class: "p-grey" }, effect(x))], () => go(`#/request/${x.id}`)),
      h("div", { class: "p-acts p-two" }, act("p-b2 p-small", "Decline", () => answer([x.id], false)), act("p-b1 p-small", "Take this class", () => answer([x.id], true))));
    let i = 0;
    body = !w.n ? empty("Nothing to answer", "New class requests and circulars appear here.") : [
      w.questions.length ? [sec("Questions about your leave"), card("p-in", w.questions.map((x) => row(pic("question"), x.title, [x.text, x.note], () => go(x.link), null, "p-clip")))] : null,
      w.asked.length ? [sec("Take a class"), [...by.values()].map((xs) => [xs.map((x) => one(x, i++)), xs.length > 1 ? h("div", { class: "p-in", style: "padding:12px 16px 14px" }, act("p-b2 p-wide", xs.length === 2 ? "Take both classes" : `Take all ${xs.length} classes`, () => answer(xs.map((x) => x.id), true))) : null])] : null,
      w.circulars.length ? [sec("Circulars to read"), card("p-in", w.circulars.map((x) => row(pic("paper"), x.title, `From ${from(x.circular)}, ${when(x.since)}`, () => go(x.link))))] : null];
  }
  paint({ head, nav: "inbox", body: TAB === "open" ? body : h("div", { style: "padding-top:16px" }, body) });
}
const FRESH = new Set(); // messages that were new in this visit keep their mark until the app is opened again

function drawRequest(id) {
  const x = (get("reqs")?.received || []).find((q) => q.id === id) || (get("done") || []).find((q) => q.id === id);
  const head = headBack("Class request", "#/inbox");
  if (!x) return paint({ head, body: empty("This request is closed", "A teacher has been found, or it is not needed any more.", act("p-b1", "Open the inbox", () => swap("#/inbox"))) });
  const live = (get("reqs")?.received || []).some((q) => q.id === id), open = live && x.status === "asked", promised = live && x.status === "accepted", past = x.date < today();
  const day = dayOf(x.date), own = itemsOf(x.date).filter((i) => !(i.kind === "cover" && i.start === x.start_min)), it = { start: x.start_min, end: x.end_min, label: x.label, sections: x.sections, name: nameOf(x.label), role: x.role || (x.kind === "exam" ? "Exam" : "") };
  const shown = [it, ...own.filter((i) => !(i.start < x.end_min && x.start_min < i.end))].sort((a, b) => a.start - b.start);
  const yes = x.status === "accepted", no = x.status === "declined", app = x.app_status;
  const path = [{ s: "done", t: `${x.asker_name} asked you`, d: LV.whenText(x.created_at) },
    open ? { s: "now", t: "You answer", d: `${x.asker_name} is told at once` } : { s: yes ? "done" : "no", t: yes ? "You agreed" : no ? "You declined" : "Not needed any more", d: [x.answered_at ? LV.whenText(x.answered_at) : "", x.reply].filter(Boolean).join(". ") },
    ...(open || yes ? [{ s: app === "approved" ? "done" : yes ? "now" : "", t: app === "approved" ? "The leave is approved" : "The leave is decided", d: app === "approved" ? "" : "The HOD decides after all classes are covered" }, { s: app === "approved" ? "done" : "", t: app === "approved" ? "The class is in your week" : "The class goes into your week", d: app === "approved" ? "" : "Only when the leave is approved" }] : [])];
  paint({ head, body: h("div", { class: "p-in", style: "padding-top:16px" },
    card("p-pad", h("div", { style: "display:flex;align-items:center;gap:12px" }, face(x.asker_name), txt(x.asker_name, open ? "asks you to take this class" : "asked you to take this class")), h("h2", { class: "p-title", style: "margin-top:16px" }, duty(x)),
      dl([["Date", long(x.date), true], ["Time", span(x.start_min, x.end_min)], ["Section and room", [x.sections, x.info.rooms_text].filter(Boolean).join(" in ")]]), x.message ? h("p", { class: "p-say" }, x.message) : null),
    (open || promised) && !past ? card("p-pad", h("h3", { class: "p-h3" }, `Your ${dayName(x.date)} with this class`), day.off ? null : dayStrip(x.date, shown, (i) => i === it), h("p", { style: "margin-top:14px;font-size:15px;color:#44514e" }, effect(x))) : null,
    card("p-pad", h("h3", { class: "p-h3" }, open ? "What happens next" : "Where it stands"), steps(path))),
  foot: open && !past ? [act("p-b2 g1", "Decline", () => answer([id], false, () => swap("#/inbox"))), act("p-b1 g2", "Take this class", () => answer([id], true, () => swap("#/inbox")))]
    : promised && !past ? [h("p", { style: "flex:1" }, h("b", null, "You agreed"), "The leave is not decided yet"), act("p-b2", "I cannot after all", () => answer([id], false, () => U.route()))] : null });
}

function drawCircular(id) {
  const x = (get("circ") || []).find((c) => c.id === id), head = headBack("Circular", "#/inbox");
  if (!x) return paint({ head, body: empty("This circular was withdrawn", "It is not needed any more.", act("p-b1", "Open the inbox", () => swap("#/inbox"))) });
  const read = () => U.guarded(async () => { await U.api("POST", `/api/circulars/mine/${id}/read`); await reload("inbox", "circ"); if (DATA.has("circ")) CUR?.draw(); });
  paint({ head, body: h("div", { class: "p-in", style: "padding-top:16px" }, card("p-letter", h("p", { class: "p-grey", style: "font-size:15px" }, `From ${from(x)}, ${when(x.created_at)}`), h("h2", { class: "p-title" }, x.title), h("div", { class: "t" }, String(x.body || "").split(/\n+/).filter((t) => t.trim()).map((t) => h("p", null, t))),
    x.file_name ? act("p-b2 p-wide", [ic("paper", 20), h("span", { style: "min-width:0;overflow-wrap:anywhere" }, x.file_name)], () => LV.openFile(`/api/circulars/mine/${id}/file`)) : null,
    x.file_name ? act("p-link", "Save the file on this phone", () => U.download(`/api/circulars/mine/${id}/file`), { style: "margin:8px 0 -8px;padding:0" }) : null)),
  foot: x.read_at ? h("p", { style: "font-size:16px;font-weight:600;color:var(--ok)" }, `You have read this. ${from(x)[0].toUpperCase()}${from(x).slice(1)} can see it.`) : act("p-b1 p-wide", "I have read this", read) });
}

/* ------------------------------------------------------------------ Leave */
const accounts = () => { const all = get("leave")?.accounts || []; const [first, rest] = LV.splitTypes(all); return { first, rest, main: first.find((a) => a.code === "CL" && !a.next) || first.find((a) => a.uses_balance && !a.next) || null }; };
const status = (a) => (a.status === "pending" ? ["due", `With the ${STAGE[a.stage_name] || "HOD"}`] : a.status === "clarification" ? ["due", "Your answer"] : a.status === "approved" ? ["ok", "Approved"] : a.status === "rejected" ? ["bad", "Not approved"] : a.status === "cancelled" ? ["", "Cancelled"] : ["", "Withdrawn"]);
const dates = (a) => (a.start === a.end ? `${long(a.start)}${a.half ? `, ${a.half === "FN" ? "forenoon" : "afternoon"}` : ""}` : `${short(a.start)} to ${short(a.end)}`);
const daysText = (n) => (n === 0.5 ? "half a day" : count(n, "day"));
const leaveRow = (a) => { const [k, t] = status(a); return act("p-row", [h("span", { class: "p-date" }, h("b", null, at(a.start).getDate()), MONTHS[at(a.start).getMonth()].slice(0, 3)), txt(soft(a.type_name), `${daysText(a.days)}${a.reason ? `, ${a.reason}` : ""}`, "p-clip"), tag(t, k)], () => go(`#/leave/my/${a.id}`)); };
const yearOf = (a) => String(a.year || "").replace(/^CY/, "").replace(/^AY/, "academic year ").replace(/^FY/, "financial year ");
function balance(a) {
  const given = a.allocated + a.carried + a.adjusted;
  if (!a.uses_balance) return h("div", { class: "p-bal" }, h("div", null, h("span", null, soft(a.name)), h("span", null, h("b", null, num(a.used)), a.used === 1 ? " day taken" : " days taken")));
  return h("div", { class: "p-bal" }, h("div", null, h("span", null, soft(a.name) + (a.next ? `, ${yearOf(a)}` : "")), h("span", null, h("b", null, num(a.available)), ` of ${num(given)}`)), h("div", { class: "m" }, h("i", { style: `width:${given > 0 ? Math.max(0, Math.min(100, (100 * a.available) / given)) : 0}%` })),
    a.pending ? h("p", { style: "margin-top:6px;font-size:14px;color:var(--wait)" }, `${count(a.pending, "day")} waiting for approval`) : null);
}
let ALL_BAL = false, ALL_APPS = false;
function drawLeave() {
  const r = get("leave");
  if (!r) return paint({ head: headTitle("Leave"), nav: "leave", body: empty("Leave is not open for you yet", "Your name is not in any term. Ask the HOD.") });
  const { first, rest, main } = accounts(), given = main ? main.allocated + main.carried + main.adjusted : 0;
  const boxes = main && given > 0 && given <= 31 ? Array.from({ length: Math.ceil(given) }, (_, i) => { const l = main.available, w = main.available + main.pending; const kind = (p) => (p < l ? "#fff" : p < w ? "var(--a)" : "var(--dim)"); const a = kind(i + 0.25), b = kind(i + 0.75); return h("i", { class: a === b ? (a === "#fff" ? "l" : a === "var(--a)" ? "w" : "") : "", style: a === b ? null : `background:linear-gradient(90deg,${a} 50%,${b} 50%)` }); }) : null;
  const short_ = main ? soft(main.name).replace(/ leave$/i, "").toLowerCase() : "";
  const head = h("header", { class: "p-head" }, h("div", { class: "p-in", style: main ? "" : "padding-bottom:18px" }, h("h1", { class: "p-h1" }, "Leave"), main ? [h("div", { class: "p-big" }, h("p", null, h("b", null, num(main.available)), h("span", null, `${short_} ${main.available === 1 ? "day" : "days"}`, h("br"), `left in ${yearOf(main)}`)), h("p", null, main.pending ? h("span", null, `${num(main.pending)} waiting`) : null, `${num(main.used)} taken`)),
    h("div", { class: "p-boxes", role: "img", "aria-label": `${num(main.available)} left, ${num(main.pending)} waiting for approval, ${num(main.used)} taken, of ${num(given)}`, style: boxes ? null : "margin-bottom:12px" }, boxes)] : null));
  const others = first.filter((a) => a !== main), apps = r.apps, cur = apps.filter((a) => ["pending", "clarification"].includes(a.status) || (a.status === "approved" && a.end >= today())), shown = ALL_APPS ? apps : (cur.length ? cur : apps.slice(0, 3));
  const sent = (get("reqs")?.sent || []), runs = [];
  for (const x of [...sent].sort((a, b) => (a.date < b.date ? -1 : 1))) { const run = runs[runs.length - 1]; if (run && (at(x.date) - at(run[run.length - 1].date)) / 86400000 <= 3) run.push(x); else runs.push([x]); }
  paint({ nav: "leave", body: [head, h("div", { class: "p-in", style: "padding-top:16px" },
    !r.types.length ? note("due", "Leave is not open in the app yet: the office has not confirmed the leave rules. Please apply on paper until then.") : h("div", { style: "margin:0 16px" }, act("p-b1 p-wide", "Take leave", () => startLeave({}))),
    runs.length ? [sec("Not sent yet"), card("", runs.map((xs) => { const a = xs[0].date, b = xs[xs.length - 1].date, n = (k) => uniq(xs.filter((x) => x.status === k).map((x) => x.colleague_name)); const s = n("asked").length ? `Waiting for ${list(n("asked"))}` : n("declined").length && !n("accepted").length ? `${list(n("declined"))} said no` : n("declined").length ? `${list(n("accepted"))} agreed, ${list(n("declined"))} said no` : `${list(n("accepted"))} agreed`; return row(h("span", { class: "p-date" }, h("b", null, at(a).getDate()), MONTHS[at(a).getMonth()].slice(0, 3)), `Leave ${range(a, b)}`, s, () => startLeave({ a, b }), null, "warn"); }))] : null,
    (get("desk")?.items || []).length ? [sec("Permissions and problems", get("desk").items.length > 2 ? act("p-link", "Show all", () => go("#/requests")) : null), card("", get("desk").items.slice(0, 2).map(deskRow))] : null,
    sec("Your leave"), card("", shown.length ? shown.map(leaveRow) : h("p", { class: "p-pad p-grey" }, "You have not taken any leave yet."), !ALL_APPS && apps.length > shown.length ? more(`Show all ${apps.length}`, () => { ALL_APPS = true; drawLeave(); }) : null),
    others.length || rest.length ? [sec("Days left"), card("", others.map(balance), ALL_BAL ? rest.map(balance) : null, rest.length ? more(ALL_BAL ? "Show fewer" : `Other leave (${rest.length})`, () => { ALL_BAL = !ALL_BAL; drawLeave(); }) : null)] : null,
    r.blackouts.length ? [sec("Leave is limited on these dates"), card("", r.blackouts.map((x) => h("div", { class: "p-row" }, txt(x.name, range(x.start, x.end)), tag(x.mode === "block" ? "No leave" : "HOD decides", x.mode === "block" ? "bad" : "due"))))] : null,
    r.holidays.length ? [sec("Holidays"), card("", r.holidays.slice(0, 6).map((x) => h("div", { class: "p-row" }, h("span", { class: "p-date" }, h("b", null, at(x.date).getDate()), MONTHS[at(x.date).getMonth()].slice(0, 3)), txt(x.name, dayName(x.date) + (at(x.date).getFullYear() !== new Date().getFullYear() ? ` ${at(x.date).getFullYear()}` : "")))))] : null)] });
}

const PAST = { submitted: "You applied", approved_stage: "The HOD recommended it", approved: "Approved", rejected: "Not approved", clarification: "You were asked a question", resubmitted: "You sent it again", revised: "The dates were changed", recounted: "The days were counted again", recount_blocked: "The calendar changed; the office is checking it", withdrawn: "You withdrew it", cancelled: "Cancelled" };
async function viewApp(id) {
  let a = null;
  const name = "Your leave", load = async () => { a = await U.api("GET", `/api/leave/me/apps/${id}`); };
  const gen = ++GEN;
  CUR = { keys: ["my", block(today())], draw: () => draw(), live: false, painted: false, moved: step(), gen, at: Date.now() };
  const draw = () => {
    if (gen !== GEN) return;
    const open = ["pending", "clarification"].includes(a.status), ask = [...a.history].reverse().find((x) => x.action === "clarification"), why = [...a.history].reverse().find((x) => ["rejected", "cancelled"].includes(x.action)), [k, t] = status(a);
    const path = a.history.filter((x) => PAST[x.action]).map((x) => ({ s: ["rejected", "cancelled"].includes(x.action) ? "no" : "done", t: x.action === "submitted" && x.actor !== U.me()?.username ? "The office entered it" : PAST[x.action] + (["approved", "rejected"].includes(x.action) && x.stage ? ` by the ${STAGE[x.stage] || x.stage}` : ""), d: [LV.whenText(x.ts), x.comment ? LV.plainText(x.comment) : ""].filter(Boolean).join(". ") }));
    if (a.status === "clarification") path.push({ s: "now", t: "You answer", d: "Correct the application and send it again" });
    if (a.status === "pending") { path.push({ s: "now", t: `With the ${STAGE[a.stage_name] || "HOD"}`, d: "You get a message when it is decided" }); a.chain.slice(a.stage + 1).forEach((s) => path.push({ s: "", t: `Then the ${STAGE[s] || s} decides` })); }
    const subs = a.substitutes.map((x) => { let i = {}; try { i = JSON.parse(x.info || "{}"); } catch { i = {}; } const im = (a.impact || []).find((y) => y.date === x.date && y.period === x.period) || {}; return { ...x, i: { ...im, ...i } }; });
    const orders = a.files.filter((f) => f.kind === "sanction" && !f.superseded), papers = a.files.filter((f) => f.kind === "attachment");
    const file = (f, n) => h("div", { class: "p-row" }, pic("paper"), txt(n, f.kind === "sanction" ? f.ref_no : f.filename, "p-clip"), act("p-link", "Open", () => LV.openFile(`/api/leave/me/files/${f.id}`), { style: "margin:0" }), act("p-link", "Save", () => U.download(`/api/leave/me/files/${f.id}`), { style: "margin:0" }));
    paint({ head: headBack(name, "#/leave"), body: h("div", { class: "p-in", style: "padding-top:16px" },
      card("p-pad", h("div", { style: "display:flex;justify-content:space-between;align-items:flex-start;gap:12px" }, h("h2", { class: "p-title" }, soft(a.type_name)), tag(t, k)), dl([["Dates", dates(a), true], ["Days", num(a.days)], ["Paid", a.paid ? "Yes" : "Without pay"], ["Reason", a.reason, true], a.contact ? ["Contact during leave", a.contact, true] : null])),
      a.status === "clarification" && ask ? note("due", h("b", null, `The ${STAGE[ask.stage] || "HOD"} asks: `), ask.comment) : null, why && ["rejected", "cancelled"].includes(a.status) ? note("bad", h("b", null, a.status === "rejected" ? "Why it was not approved: " : "Why it was cancelled: "), why.comment) : null,
      h("div", { style: "height:12px" }), card("p-pad", h("h3", { class: "p-h3" }, "Where it is"), steps(path)),
      orders.length || papers.length ? [sec("Documents"), card("", orders.map((f) => file(f, "Leave sanction order")), papers.map((f) => file(f, "Your document")))] : null,
      subs.length ? [sec("Your classes"), card("", subs.map((x) => h("div", { class: "p-row" }, h("span", { class: "p-date" }, h("b", null, at(x.date).getDate()), MONTHS[at(x.date).getMonth()].slice(0, 3)), txt(`${code(x)}${x.sections ? `, ${x.sections}` : ""}`, [x.i.time ? x.i.time.replace(/–/, " to ") : "", x.substitute_name ? `${x.substitute_name} ${x.status === "confirmed" ? "takes it" : x.source === "agreed" ? "has agreed" : "is proposed"}` : x.status === "unfilled" ? "No free teacher yet" : "The HOD will arrange it"].filter(Boolean)))))] : null),
    foot: open ? [act("p-b2 bad g1", "Withdraw", () => sheet("Withdraw this leave?", (sh) => [h("p", { class: "p-grey" }, "The HOD no longer sees it, and the colleagues who agreed are told that they are not needed."), h("div", { class: "go" }, act("p-b1", "Withdraw", () => sh.close(() => U.guarded(async () => { await U.api("POST", `/api/leave/me/apps/${id}/withdraw`); U.toast("Your leave application is withdrawn."); await load(); draw(); }))), act("p-b2", "Keep it", () => sh.close()))])),
      a.status === "clarification" ? act("p-b1 g2", "Correct it", () => { FORM = formOf({ existing: a }); go("#/leave/new"); }) : null] : null });
  };
  paint({ head: headBack(name, "#/leave"), body: [h("div", { class: "p-wait" }), h("div", { class: "p-wait" })] });
  CUR.painted = false;
  try { await load(); } catch (e) { if (gen === GEN && e.status !== 401) paint({ head: headBack(name, "#/leave"), body: empty(e.status === 0 ? "No internet" : "This did not open", e.status === 0 ? "Check the connection of this phone." : e.message, act("p-b1", "Try again", () => U.route())) }); return; }
  draw();
}

/* ------------------------------------------------------------------ the plus button */
const tiles = () => { const r = get("leave"); if (!r) return { often: [], other: [] }; const codes = LV.splitTypes(r.accounts)[0].map((a) => a.code), rank = (t) => { const i = ["CL", "EL", "OD", "ML", "RH"].indexOf(t.code); return i < 0 ? 9 : i; }; const often = r.types.filter((t) => codes.includes(t.code) || t.code === "OD").sort((a, b) => rank(a) - rank(b)).slice(0, 5); return { often, other: r.types.filter((t) => !often.includes(t)) }; };
const left = (code) => { const a = (get("leave")?.accounts || []).find((x) => x.code === code && !x.next); return !a ? "" : a.uses_balance ? `${num(a.available)} left` : a.paid ? "Not counted" : "Without pay"; };
async function newRequest() {
  if (OFF || !NET) return U.toast("This needs internet. Your timetable is still here.", true);
  if (!get("leave")) await U.guarded(() => fetchKeys(["leave"]));
  const r = get("leave");
  if (!r) return;
  const { often, other } = tiles(), half = often.find((t) => t.config.half_day);
  const line = (name, text, l, fn) => act("p-row", [txt(name, text, "p-clip"), h("span", { style: "font-size:15px;color:#44514e;white-space:nowrap" }, l), chev()], fn);
  sheet("New request", (sh) => { const start = (x) => () => sh.close(() => startLeave({ ...x, fresh: true })); const xs = often.map((t) => line(soft(t.name), t.description, left(t.code), start({ type: t.code }))); if (half) xs.splice(1, 0, line("Half a day", `Forenoon or afternoon, ${soft(half.name).toLowerCase()}`, "", start({ type: half.code, half: minute() < 720 ? "AN" : "FN" }))); if (other.length) xs.push(line("Other leave", other.slice(0, 3).map((t) => soft(t.name)).join(", ") + (other.length > 3 ? " and more" : ""), "", () => sh.close(() => { startLeave({ fresh: true }); OPEN_TYPES = true; })));
    if (!r.types.length) xs.push(h("p", { class: "p-grey", style: "padding:0 0 12px" }, "Leave is not open in the app yet. Please apply on paper until then."));
    return [...xs, h("h3", { class: "p-h3 p-also" }, "Also"), line("Short permission", "Leave the college for an hour or two", "", () => sh.close(() => { DESK = null; go("#/requests/permission"); })), line("Report a problem", "A room, a computer, your timetable", "", () => sh.close(() => { DESK = null; go("#/requests/problem"); }))]; });
}

/* ------------------------------------------------------------------ short permission, report of a problem */
let DESK = null; // what is written so far
const deskKind = { ok: "ok", warn: "due", bad: "bad", neutral: "" };
const deskTag = (x) => { const [t, k] = DK.state(x); return tag(t, deskKind[k]); };
const deskRow = (x) => act("p-row", [pic(x.kind === "permission" ? "today" : "tool"), txt(x.title, x.kind === "permission" ? `${short(x.date)}, ${span(x.start_min, x.end_min)}` : x.text, "p-clip"), deskTag(x)], () => go(`#/requests/${x.id}`));

function drawRequests() {
  const xs = get("desk")?.items || [];
  paint({ head: headBack("Your requests", "#/leave"), body: h("div", { class: "p-in", style: "padding-top:16px" }, xs.length ? card("", xs.map(deskRow)) : empty("Nothing sent yet", "Ask for short permission, or report a problem in a room.", act("p-b1", "New request", newRequest))) });
}

function drawDesk(id) {
  const x = (get("desk")?.items || []).find((i) => i.id === id), head = headBack(x?.kind === "problem" ? "Problem report" : "Short permission", "#/requests");
  if (!x) return paint({ head, body: empty("This request is not here", "", act("p-b1", "Your requests", () => swap("#/requests"))) });
  const open = x.status === "open" && !x.over, given = x.status === "approved" && x.date >= today();
  const path = x.log.map((e) => ({ s: ["reject", "decline", "withdrawn"].includes(e.what) ? "no" : "done", t: e.what === "sent" ? "You sent it" : e.what === "withdrawn" ? "You withdrew it" : e.what === "message" ? `${e.by} writes` : DK.STEP[e.what], d: [LV.whenText(e.ts), e.text].filter(Boolean).join(". ") }));
  if (open) path.push({ s: "now", t: "With the HOD", d: "You get a message when it is answered" });
  if (x.over) path.push({ s: "no", t: "Not answered in time", d: "" });
  const back_ = () => sheet(given ? "Give the permission back?" : "Withdraw this request?", (sh) => [h("p", { class: "p-grey" }, given ? "The HOD is told that you stay." : "The HOD no longer sees it."), h("div", { class: "go" }, act("p-b1", given ? "Give it back" : "Withdraw", () => sh.close(() => U.guarded(async () => { await U.api("POST", `/api/requests/mine/${id}/withdraw`); await reload("desk"); U.toast("Withdrawn."); CUR?.draw(); }))), act("p-b2", "Keep it", () => sh.close()))]);
  paint({ head, body: h("div", { class: "p-in", style: "padding-top:16px" },
    card("p-pad", h("div", { style: "display:flex;justify-content:space-between;align-items:flex-start;gap:12px" }, h("h2", { class: "p-title" }, x.kind === "permission" ? long(x.date) : x.place || x.title), deskTag(x)), dl([x.kind === "permission" ? ["Time", span(x.start_min, x.end_min), true] : null, [x.kind === "permission" ? "Reason" : "What is wrong", x.text, true], x.classes.length ? ["Classes in this time", x.classes.map((c) => `${nameOf(c.label)}${c.sections ? `, ${c.sections}` : ""}`).join("; "), true] : null])),
    h("div", { style: "height:12px" }), card("p-pad", h("h3", { class: "p-h3" }, "Where it is"), steps(path))),
  foot: open || given ? act("p-b2 bad p-wide", given ? "I do not need it" : "Withdraw", back_) : null });
}

function deskSend(path, body, F) {
  return U.guarded(async () => {
    const r = await U.api("POST", `/api/requests/mine/${path}`, body);
    if (DESK === F) DESK = null;
    U.toast("Sent to the HOD. You get a message when it is answered.");
    await fetchKeys(["desk"]).catch(() => {});
    swap(`#/requests/${r.id}`);
  });
}

function drawProblem() {
  const F = (DESK = DESK?.kind === "problem" ? DESK : { kind: "problem", about: "room", place: "", text: "" }), places = get("desk")?.places || [];
  const eAbout = h("div", { class: "p-types two", role: "group", "aria-label": "What is it about" }), eWhere = h("div"), eFoot = h("div", { class: "p-in" });
  const text = h("textarea", { rows: 4, maxlength: 1000, value: F.text, placeholder: "For example: the projector does not start since Monday", oninput: (e) => { F.text = e.target.value; foot(); } });
  const place = h("input", { type: "text", maxlength: 60, value: F.place, list: "p-places", autocomplete: "off", placeholder: "For example LH21", oninput: (e) => { F.place = e.target.value; foot(); } });
  const kinds = [["room", "Room", "Projector, fan, lights"], ["lab", "Laboratory", "Computers, network"], ["timetable", "Timetable", "A wrong class or room"], ["other", "Something else", "Anything in the college"]];
  const draw = () => {
    eAbout.replaceChildren(...kinds.map(([k, a, b]) => act("", [h("b", null, a), b], () => { F.about = k; draw(); }, { "aria-pressed": String(F.about === k) })));
    eWhere.replaceChildren(F.about === "timetable" ? "" : h("label", { class: "p-field", style: "margin-bottom:14px" }, "Where ", F.about === "other" ? h("small", null, "(if it has a place)") : null, place, h("datalist", { id: "p-places" }, places.map((p) => h("option", { value: p })))));
    foot();
  };
  const foot = () => {
    const miss = ["room", "lab"].includes(F.about) && !F.place.trim() ? ["Say which room it is", place] : F.text.trim().length < 5 ? ["Write what is wrong", text] : null;
    eFoot.replaceChildren(h("p", { role: "status", style: "flex:1" }, h("b", null, "To the HOD"), miss ? miss[0] : "Ready to send"), act("p-b1", "Send", () => (miss ? miss[1].focus() : deskSend("problem", { about: F.about, place: F.place, text: F.text }, F)), { style: "min-width:132px" }));
  };
  paint({ head: headBack("Report a problem", "#/requests"), body: h("div", { class: "p-in" }, eAbout, card("p-pad", eWhere, h("label", { class: "p-field" }, "What is wrong", text))) });
  root.append(h("div", { class: "p-foot" }, eFoot));
  draw();
}

function drawPermission() {
  const F = (DESK = DESK?.kind === "permission" ? DESK : { kind: "permission", ...DK.proposal(), text: "" }), gen = CUR.gen;
  const eSay = h("div"), eFoot = h("div", { class: "p-in" });
  let info = null, seq = 0, t = null;
  const text = h("textarea", { rows: 2, maxlength: 500, value: F.text, placeholder: "For example: work at the bank", oninput: (e) => { F.text = e.target.value; foot(); } });
  const field = (k, name, type, extra = {}) => h("label", { class: "p-field" }, name, h("input", { type, value: F[k], ...extra, oninput: (e) => { F[k] = e.target.value; info = null; foot(); clearTimeout(t); t = setTimeout(look, 300); } }));
  const foot = () => {
    const miss = F.text.trim().length < 3, bad = !info || !info.ok;
    eFoot.replaceChildren(h("p", { role: "status", style: "flex:1" }, h("b", null, "To the HOD"), info && !info.ok ? "See the note in red" : !info ? "Looking at your classes" : miss ? "Write the reason" : "Ready to send"), act("p-b1", "Send", () => (miss ? text.focus() : deskSend("permission", { date: F.date, start: F.start, end: F.end, text: F.text }, F)), { disabled: bad, style: "min-width:132px" }));
  };
  const look = async () => {
    const my = ++seq;
    if (!F.date || !F.start || !F.end) return;
    let r;
    try { r = await U.api("GET", DK.timeQuery({ date: F.date, start: F.start, end: F.end })); } catch (e) { r = { ok: false, why: e.message, classes: [] }; }
    if (my !== seq || gen !== GEN) return;
    info = r;
    eSay.replaceChildren(!r.ok ? note("bad", r.why) : r.classes.length ? note("due", h("b", null, r.classes.length === 1 ? "You have a class in this time. " : `You have ${r.classes.length} classes in this time. `), `${r.classes.map((c) => `${nameOf(c.label)}${c.sections ? `, ${c.sections}` : ""}, ${span(c.start, c.end)}`).join("; ")}. The HOD sees this.`) : h("p", { class: "p-grey", style: "margin:10px 20px 0;font-size:15px" }, "You have no class in this time."));
    foot();
  };
  paint({ head: headBack("Short permission", "#/requests"), body: h("div", { class: "p-in", style: "padding-top:16px" }, card("p-pad", field("date", "Date", "date", { min: today(), max: add(today(), 60) }), h("div", { class: "p-times" }, field("start", "From", "time"), field("end", "To", "time"))), eSay,
    h("div", { style: "margin-top:12px" }, card("p-pad", h("label", { class: "p-field" }, "Reason", text))), h("p", { class: "p-grey", style: "margin:12px 20px 0;font-size:15px" }, "For an hour or two. Nothing is taken from your leave.")) });
  root.append(h("div", { class: "p-foot" }, eFoot));
  foot();
  look();
}

/* ------------------------------------------------------------------ Take leave */
let FORM = null, OPEN_TYPES = false;
const freeDay = () => { for (let i = 1; i < 21; i++) { const s = add(today(), i), d = dayOf(s); if (!d.off && !d.leave) return s; } return add(today(), 1); };
function formOf({ type = "", a = "", b = "", half = "", existing = null }) {
  const e = existing || {}, first = tiles().often[0] || get("leave")?.types[0];
  return { type: e.type_code || type || first?.code || "", a: e.start || a || freeDay(), b: e.end || b || a || "", half: e.half || half, reason: e.reason || "", contact: e.contact || "", msg: "", files: [], had: (e.files || []).filter((f) => f.kind === "attachment").length, existing, picks: {}, again: {}, page: null, cov: null, pv: null, err: "", extra: !!e.contact, set: !!(e.start || a) };
}
/** A new form, or the one begun earlier in this visit (a reason is not lost by looking at the week). */
function startLeave({ type, a, b, half, fresh }) {
  if (FORM && !FORM.existing && !fresh && (!a || (FORM.a === a && (FORM.b || FORM.a) === (b || a)))) return go("#/leave/new");
  const old = FORM && !FORM.existing ? FORM : null;
  FORM = null;
  START = { type, a, b, half, reason: old?.reason || "" };
  go("#/leave/new");
}
let START = null;

function drawApply(link) {
  const r = get("leave"), head = headBack(FORM?.existing ? "Correct and send again" : "Take leave", "#/leave");
  if (!r?.types.length) return paint({ head, body: empty("Leave is not open yet", "The office has not confirmed the leave rules. Please apply on paper until then.") });
  if (link && !(FORM && FORM.a === link.a && (FORM.b || FORM.a) === link.b)) { FORM = formOf(link); }
  if (!FORM) { FORM = formOf(START || {}); FORM.reason = START?.reason || FORM.reason; }
  START = null;
  const F = FORM, gen = CUR.gen, here = () => gen === GEN && FORM === F, end = () => F.b || F.a;
  if (!r.types.some((t) => t.code === F.type)) F.type = r.types[0].code;
  F.page ??= monday(F.a);
  const type = () => r.types.find((t) => t.code === F.type), cfg = () => type().config;
  const eTypes = h("div", { class: "p-types", role: "group", "aria-label": "Type of leave" }), eCal = card("p-cal"), eSay = h("div"), eCov = h("div"), eMore = h("div"), eFoot = h("div", { class: "p-in" });
  const reason = h("textarea", { rows: 2, maxlength: 1000, value: F.reason, placeholder: "For example: family function in Bidar" });
  const plain = (xs) => xs.map(LV.plainText);
  const range_ = () => ({ start: F.a, end: end(), half: F.half });

  const drawTypes = () => {
    const { often, other } = tiles(), mine = other.find((t) => t.code === F.type), pick = (t) => { F.type = t.code; if (!t.config.half_day) F.half = ""; changed(); };
    const one = (t) => act("", [h("b", null, soft(t.name).replace(/ leave$/i, "")), left(t.code)], () => pick(t), { "aria-pressed": String(t.code === F.type) });
    eTypes.replaceChildren(...often.map(one), ...(other.length ? [act("", [h("b", null, mine ? soft(mine.name).replace(/ leave$/i, "") : "Other"), mine ? left(mine.code) : `${other.length} more`], () => pickOther(), { "aria-pressed": String(!!mine) })] : []));
  };
  const pickOther = () => sheet("Other leave", (sh) => tiles().other.map((t) => act("p-row", [txt(soft(t.name), t.description, "p-clip"), h("span", { style: "font-size:15px;color:#44514e;white-space:nowrap" }, left(t.code))], () => sh.close(() => { F.type = t.code; if (!t.config.half_day) F.half = ""; changed(); }))));
  const rules = () => { const c = cfg(), d = (n) => count(n, "day"); return [c.max_at_a_time ? `At most ${d(c.max_at_a_time)} at a time.` : null, c.min_notice_days ? `Apply at least ${d(c.min_notice_days)} before.` : null, c.backdate_days ? `You may apply up to ${d(c.backdate_days)} late.` : null, c.half_day ? "Half a day is possible." : null, c.doc_after_days !== null && c.doc_after_days !== undefined ? `Needs a document: ${c.doc_label || "supporting document"}${c.doc_after_days ? `, when it is longer than ${d(c.doc_after_days)}` : ""}.` : null,
    { working: "Holidays and weekly offs are not counted.", sandwich: "Holidays between leave days are counted.", calendar: "Every calendar day is counted." }[c.count], `Decided by: ${(c.chain || ["hod"]).map((s) => STAGE[s] || s).join(", then the ")}.`].filter(Boolean); };

  const drawCal = async () => {
    const page = F.page, keys = uniq([block(page), block(add(page, 34))]), missing = keys.filter((k) => !DATA.has(k)), c = cfg(), first = c.backdate_days ? add(today(), -c.backdate_days) : today(), m0 = monday(first);
    const cells = Array.from({ length: 35 }, (_, i) => {
      const s = add(page, i), d = dayOf(s), n = itemsOf(s).length, off = !!d.off, dis = s < first || (off && c.count === "working") , isS = s === F.a, isE = s === end(), inn = s >= F.a && s <= end();
      return act(`${off ? "off " : ""}${inn && !(isS && isE) ? "in " : ""}${isS ? "s " : ""}${isE ? "e" : ""}`, [h("span", null, i === 0 || at(s).getDate() === 1 ? dm(s) : at(s).getDate()), h("span", { class: "p-ticks" }, Array.from({ length: Math.min(n, 4) }, () => h("i", null)))], () => {
        if (F.b === "" && s > F.a && F.set) F.b = s; else { F.a = s; F.b = ""; }
        F.set = true; // before the first tap the day is only a proposal: the tap chooses, it does not make it longer
        if (F.b) F.half = "";
        changed();
      }, { disabled: dis, "aria-pressed": String(isS || isE), "aria-label": `${long(s)}${d.off ? `, ${d.off}` : `, ${n ? count(n, "class", "classes") : "no classes"}`}` });
    });
    const one = F.a === end(), move = (k) => () => { F.page = add(F.page, k * 28); drawCal(); };
    const skip = (F.pv?.breakdown || []).filter((x) => x.off && !x.counted);
    eCal.replaceChildren(h("div", { class: "top" }, h("h2", { class: "p-h2" }, one ? long(F.a) : `${short(F.a)} to ${short(F.b)}`), h("div", null, act("p-hb", ic("left", 21), move(-1), { "aria-label": "Earlier", disabled: page <= m0 }), act("p-hb", ic("right", 21), move(1), { "aria-label": "Later", disabled: weekNo(page) > 52 }))),
      h("div", { class: "g" }, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((x) => h("span", null, x)), cells), h("p", { class: "why" }, !F.set ? "Tap the first day of your leave. The marks show your classes." : F.b ? (skip.length ? `Not counted: ${uniq(skip.map((x) => (DAYS.includes(x.off) ? x.off : `${x.off}, ${dm(x.date)}`))).join("; ")}.` : "Tap a day to choose again.") : "Tap a later day if you need more than one."),
      c.half_day && one ? h("div", { class: "p-seg", role: "group", "aria-label": "Full day or half a day" }, [["", "Full day"], ["FN", "Forenoon"], ["AN", "Afternoon"]].map(([k, t]) => act("", t, () => { F.half = k; changed(); }, { "aria-pressed": String(F.half === k) }))) : null);
    if (missing.length) { await fetchKeys(missing).catch(() => {}); if (here() && F.page === page && missing.some((k) => DATA.has(k))) drawCal(); }
  };

  const drawSay = () => {
    const p = F.pv, bad = F.err ? [F.err] : plain((p?.errors || []).filter((x) => !/^Write the reason|^Attach a supporting/.test(x)));
    const warn = plain((p?.warnings || []).filter((x) => !/class\(es\)/.test(x))), acc = p?.account;
    const have = acc ? acc.available + (F.existing && F.existing.type_code === p.type.code ? F.existing.days : 0) : 0;
    eSay.replaceChildren(bad.length ? note("bad", h("ul", { role: "alert" }, bad.map((x) => h("li", null, x)))) : "", warn.length ? note("due", h("ul", null, warn.map((x) => h("li", null, x)))) : "",
      !bad.length && p && p.type.uses_balance && acc && p.after !== null ? h("div", { class: "p-grey", style: "margin:10px 20px 0;font-size:15px;display:flex;justify-content:space-between;gap:12px;align-items:center" }, `You have ${count(have, "day")} now, and ${num(p.after)} after approval.`, act("p-link", "Rules", () => sheet(soft(type().name), [h("p", { class: "p-grey", style: "margin-bottom:14px" }, type().description), h("ul", { class: "p-rules" }, rules().map((x) => h("li", null, x)))]), { style: "margin:-10px 0" }))
        : h("p", { style: "margin:4px 20px 0" }, act("p-link", "Rules for this leave", () => sheet(soft(type().name), [h("p", { class: "p-grey", style: "margin-bottom:14px" }, type().description), h("ul", { class: "p-rules" }, rules().map((x) => h("li", null, x)))]), { style: "margin:0;padding:0" })));
  };

  const key = (x) => `${x.date}|${x.period}`;
  const openFor = (x) => { const live = x.requests.filter((q) => q.status === "asked").map((q) => q.colleague_key); return x.free.filter((f) => !live.includes(f.key)); };
  const todo = () => (F.cov?.slots || []).filter((x) => x.state === "todo" && openFor(x).length);
  let asking = false;
  const ask = (xs) => (asking ? null : U.guarded(async () => {
    asking = true;
    const q = await U.api("POST", "/api/leave/me/cover/ask", { ...range_(), items: xs.map((x) => ({ date: x.date, period: x.period, key: F.picks[key(x)] })), message: F.msg, app_id: F.existing?.id ?? null });
    U.toast(`${count(q.asked, "request")} sent. You get a message when they answer.` + (q.skipped.length ? ` Not sent: ${q.skipped.join("; ")}.` : ""), !!q.skipped.length);
    F.again = {};
    q.cover.slots.forEach(tidy);
    F.cov = q.cover;
    drawCov();
    drawFoot();
  }).finally(() => (asking = false)));
  const drawCov = () => {
    const c = F.cov;
    if (F.covErr) return eCov.replaceChildren(note("bad", F.covErr));
    if (!c) return eCov.replaceChildren(h("div", { class: "p-wait" }));
    if (!c.total) return eCov.replaceChildren(note("", "You have no classes in these dates."));
    const load = {};
    for (const x of c.slots) {
      const k = key(x), xs = openFor(x);
      if (!xs.some((f) => f.key === F.picks[k])) F.picks[k] = xs.slice(0, 5).sort((p, q) => (load[p.key] || 0) - (load[q.key] || 0))[0]?.key || "";
      if (F.picks[k] && x.state === "todo") load[F.picks[k]] = (load[F.picks[k]] || 0) + 1;
    }
    const chooser = (x) => { const k = key(x), xs = openFor(x), who = xs.find((f) => f.key === F.picks[k]); return h("div", { class: "ln" }, face(who?.name || "?"), h("span", { class: "p-sel" }, h("select", { "aria-label": `Colleague for ${x.label}, ${short(x.date)}`, onchange: (e) => { F.picks[k] = e.target.value; drawCov(); } }, xs.map((f) => h("option", { value: f.key, selected: f.key === F.picks[k] }, `${f.name}, ${f.load ? count(f.load, "period") : "free all day"}`))), ic("down", 18, 2.2)),
      c.required && x.state === "todo" ? null : act("p-link", "Ask", () => ask([x]), { style: "margin:0;padding:0 8px" })); };
    const one = (x) => {
      const k = key(x), yes = x.requests.find((q) => q.status === "accepted"), live = x.requests.filter((q) => q.status === "asked"), no = x.requests.filter((q) => q.status === "declined");
      return h("div", { class: "p-cov" }, h("b", null, `${duty(x)}${x.sections_text ? `, ${x.sections_text}` : ""}`), h("p", null, [short(x.date), span(x.start, x.end), x.rooms_text].filter(Boolean).join(", ")),
        x.lost ? h("p", { class: "fine", style: "color:var(--bad)" }, `${x.lost} had agreed but is not free any more.`) : null, no.length ? h("p", { class: "fine" }, `${list(no.map((q) => q.colleague_name + (q.reply ? ` (${q.reply})` : "")))} said no.`) : null,
        x.state === "agreed" ? h("div", { class: "ln" }, face(yes?.colleague_name), h("span", { class: "nm" }, yes?.colleague_name), tag("Agreed", "ok")) : null, x.state === "past" ? h("p", { class: "fine" }, "This date is over. The HOD records who took the class.") : null, x.state === "nobody" ? h("p", { class: "fine" }, "Nobody else is free at this time. The HOD arranges it.") : null,
        live.map((q) => h("div", { class: "ln" }, face(q.colleague_name, 1), h("span", { class: "nm" }, q.colleague_name, h("span", { style: "display:block;font-size:14px;color:var(--wait)" }, "Has not answered yet")), act("p-link", "Take back", () => U.guarded(async () => { await U.api("POST", `/api/leave/me/cover/${q.id}/cancel`); U.toast(`${q.colleague_name} is told that it is not needed.`); await cover(); }), { style: "margin:0" }))),
        x.state === "todo" && openFor(x).length ? chooser(x) : null, x.state === "waiting" && openFor(x).length ? (F.again[k] ? h("div", { style: "margin-top:8px" }, chooser(x)) : act("p-link", "Ask somebody else too", () => { F.again[k] = true; drawCov(); }, { style: "margin:0;padding:0" })) : null);
    };
    const n = todo().length, msg = h("textarea", { rows: 2, maxlength: 300, value: F.msg, placeholder: "For example: the class is on pointers, my slides are ready", oninput: (e) => { F.msg = e.target.value; } });
    eCov.replaceChildren(sec(c.agreed === c.total ? (c.total === 1 ? "Your class is covered" : `All ${c.total} classes are covered`) : `Who takes your ${c.total === 1 ? "class" : `${c.total} classes`}`, c.agreed && c.agreed < c.total ? h("span", { class: "p-grey", style: "font-size:15px" }, `${c.agreed} of ${c.total} agreed`) : null),
      card("", c.slots.map(one), n ? h("div", { class: "p-cov" }, h("label", { class: "p-field" }, "Message to them ", h("small", null, "(if you like)"), msg)) : null, !c.required && n > 1 ? more("Ask these colleagues", () => ask(todo())) : null),
      !c.required && c.open ? h("p", { class: "p-grey", style: "margin:10px 20px 0;font-size:15px" }, "You need not ask anybody. The HOD arranges the classes that are left.") : "");
  };

  const needDoc = () => { const c = cfg(); return c.doc_after_days !== null && c.doc_after_days !== undefined && (F.pv?.days ?? 0) > c.doc_after_days; };
  const drawMore = () => {
    const need = needDoc(), c = cfg(), input = h("input", { type: "file", multiple: true, accept: ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png", hidden: true, onchange: async (e) => { for (const f of e.target.files) F.files.push(await shrink(f)); F.files = F.files.slice(0, 5); drawMore(); refresh(); } });
    const files = h("div", { class: "p-files" }, F.had ? h("p", { class: "p-grey", style: "font-size:15px" }, `${count(F.had, "document")} already attached.`) : null, F.files.map((f, i) => h("div", { class: "p-file" }, ic("paper", 20), h("span", null, f.name), act("p-hb", ic("close", 18), () => { F.files.splice(i, 1); drawMore(); refresh(); }, { "aria-label": `Remove ${f.name}` }))), F.files.length < 5 ? act("p-b2 p-small p-wide", F.files.length ? "Add another" : "Add a photo or PDF", () => input.click()) : null, input);
    const contact = h("input", { type: "text", maxlength: 200, value: F.contact, placeholder: "Phone number or address", autocomplete: "tel", oninput: (e) => { F.contact = e.target.value; } });
    eMore.replaceChildren(need || F.files.length || F.had ? h("div", { style: "margin-top:12px" }, card("p-pad", h("h3", { class: "p-h3", style: "margin-bottom:4px" }, need ? c.doc_label || "Supporting document" : "Documents"), h("p", { class: "p-grey", style: "font-size:15px;margin-bottom:12px" }, need ? "This leave needs it. A clear photo is enough." : "A clear photo or a PDF."), files)) : "",
      h("div", { style: "margin-top:12px" }, F.extra ? card("p-pad", h("label", { class: "p-field" }, "Contact during leave ", h("small", null, "(if you like)"), contact), need || F.files.length || F.had ? null : h("div", { style: "margin-top:14px" }, files)) : card("", act("p-row", [txt("Contact and documents", "Only if you want to add them"), ic("down", 18, 2.2)], () => { F.extra = true; drawMore(); }))));
  };

  const drawFoot = () => {
    const p = F.pv, c = F.cov, hard = !!F.err || (p?.errors || []).some((x) => !/^Write the reason|^Attach a supporting/.test(x)), noDoc = needDoc() && !F.files.length && !F.had, text = reason.value.trim().length >= 5;
    const wait = uniq((c?.slots || []).filter((x) => x.state === "waiting").flatMap((x) => x.requests.filter((q) => q.status === "asked").map((q) => q.colleague_name))), n = todo().length;
    let line, label = F.existing ? "Send it again" : "Send to the HOD", fn = null;
    if (!p && !F.err) line = "Checking the dates";
    else if (hard) line = "See the note in red";
    else if (!c) line = "Looking at your classes";
    else if (c.required && n) { line = n === 1 ? "A colleague agrees first" : "Your colleagues agree first"; label = n === 1 ? "Ask this colleague" : "Ask these colleagues"; fn = () => ask(todo()); }
    else if (c.required && !c.ready) { line = `${wait.length === 1 ? wait[0] : `${wait.length} colleagues`} did not answer yet`; label = "Waiting"; }
    else if (!text) { line = "Write the reason"; fn = () => { reason.scrollIntoView({ block: "center" }); reason.focus(); }; }
    else if (noDoc) { line = "Add the document"; fn = () => eMore.scrollIntoView({ block: "center" }); }
    else if (!p.ok) line = "Checking again";
    else { line = c.total ? (c.agreed === c.total ? "Your classes are covered" : "The HOD arranges the rest") : "No class is missed"; fn = send; }
    eFoot.replaceChildren(h("p", { role: "status", style: "flex:1" }, h("b", null, p?.days ? (p.days === 0.5 ? "Half a day" : count(p.days, "day")) : "Leave"), line), act("p-b1", label, fn, { disabled: !fn, style: "min-width:min(206px, 54vw)" }));
  };

  let t1 = null, seq = 0, cseq = 0;
  const body = () => ({ type_code: F.type, ...range_(), reason: reason.value, contact: F.contact, substitutes: {} });
  const refresh = (ms = 250) => { clearTimeout(t1); t1 = setTimeout(preview, ms); };
  async function preview() {
    const my = ++seq;
    try { const v = await U.api("POST", `/api/leave/me/preview?attachments=${F.files.length + F.had}${F.existing ? `&skip=${F.existing.id}` : ""}`, body()); if (my !== seq || !here()) return; F.pv = v; F.err = ""; } catch (e) { if (my !== seq || !here()) return; F.pv = null; F.err = LV.plainText(e.message); }
    drawSay();
    drawMore_();
    drawFoot();
    if (F.b) drawCal();
  }
  let needed = null;
  const drawMore_ = () => { if (needed !== needDoc()) { needed = needDoc(); drawMore(); } }; // typing in the contact field is not disturbed
  async function cover(quiet = false) {
    const my = ++cseq;
    if (!quiet) { F.cov = null; F.covErr = ""; drawCov(); drawFoot(); }
    try {
      const v = await U.api("GET", `/api/leave/me/cover?${new URLSearchParams({ ...range_(), ...(F.existing ? { app_id: F.existing.id } : {}) })}`);
      if (my !== cseq || !here()) return;
      v.slots.forEach(tidy);
      if (quiet && JSON.stringify(v) === JSON.stringify(F.cov)) return;
      F.cov = v;
      F.covErr = "";
    } catch (e) { if (my !== cseq || !here() || quiet) return; F.covErr = LV.plainText(e.message); }
    drawCov();
    drawFoot();
  }
  const changed = () => { F.pv = null; F.err = ""; needed = null; drawTypes(); drawCal(); refresh(0); const w = JSON.stringify(range_()); if (w !== shown) { shown = w; F.again = {}; cover(); } drawFoot(); };
  let shown = JSON.stringify(range_());

  const send = () => U.guarded(async () => {
    const fd = new FormData();
    fd.append("data", JSON.stringify(body()));
    for (const f of F.files) fd.append("files", f, f.name);
    try {
      const v = F.existing ? await U.api("POST", `/api/leave/me/apps/${F.existing.id}/resubmit?revision=${F.existing.revision}`, fd, true) : await U.api("POST", "/api/leave/me/apply", fd, true);
      const id = F.existing?.id || v.id;
      FORM = null;
      U.toast(F.existing ? "Sent again to the HOD." : "Sent. You get a message when it is decided.");
      reload("leave", "reqs", "inbox").catch(() => {});
      if (F.existing) back(`#/leave/my/${id}`); else swap(`#/leave/my/${id}`);
    } catch (e) { cover(); refresh(0); throw e; }
  });

  reason.addEventListener("input", () => { F.reason = reason.value; drawFoot(); refresh(500); });
  paint({ head, body: h("div", { class: "p-in" }, eTypes, eCal, eSay, eCov, h("div", { style: "margin-top:12px" }, card("p-pad", h("label", { class: "p-field" }, "Reason", reason))), eMore) });
  root.append(h("div", { class: "p-foot" }, eFoot));
  drawTypes(); drawCal(); drawSay(); drawCov(); drawMore(); drawFoot();
  refresh(0);
  cover(!!F.cov);
  const tick = setInterval(() => { if (!here() || !eCov.isConnected) return clearInterval(tick); if (!document.hidden && !SHEET && !eCov.contains(document.activeElement)) cover(true); }, 15000); // answers arrive while the form is open
  if (OPEN_TYPES) { OPEN_TYPES = false; pickOther(); }
}
/** Photos of a phone are often larger than the 5 MB that the server takes. */
async function shrink(f) {
  if (!/^image\/(jpeg|png)$/.test(f.type) || f.size < 3e6) return f;
  try {
    const b = await createImageBitmap(f), k = Math.min(1, 2400 / Math.max(b.width, b.height)), c = h("canvas", { width: Math.round(b.width * k), height: Math.round(b.height * k) });
    c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
    const x = await new Promise((done) => c.toBlob(done, "image/jpeg", 0.85));
    return x && x.size < f.size ? new File([x], f.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : f;
  } catch { return f; }
}

/* ------------------------------------------------------------------ My account */
function drawAccount() {
  const my = get("my"), r = get("leave"), t = my?.teacher, mail = r?.email || "", on_ = IN.pushed(), can = IN.canPush(), blocked = can && Notification.permission === "denied", ios = U.isIOS() && !U.isStandalone();
  const flip = () => U.guarded(async () => {
    if (ios) return U.installApp();
    if (!can) return U.toast("This browser cannot receive messages. Google Chrome can.", true);
    try { if (on_) { await IN.turnOff(); U.toast("Messages are off on this phone."); } else { await IN.turnOn(); U.toast("Messages are on. A test message is on its way."); } } finally { CUR?.draw(); }
  });
  const msg = act("p-row", [pic("bell"), txt("Messages on this phone", on_ ? "They come even when the app is closed" : ios ? "First put the app on the home screen" : blocked ? "Blocked in the settings of the browser" : "Off"), h("span", { class: "p-switch" }, h("i", null))], flip, { role: "switch", "aria-checked": String(on_) });
  const email = () => sheet("Your e-mail", (sh) => { const i = h("input", { type: "email", value: mail, autocomplete: "email", placeholder: "name@example.com" }); const save = () => U.guarded(async () => { await U.api("PUT", "/api/leave/me/email", { email: i.value.trim() }); await reload("leave"); sh.close(() => { U.toast(i.value.trim() ? "E-mail address saved." : "E-mail address removed."); CUR?.draw(); }); }); return [h("p", { class: "p-grey", style: "margin-bottom:14px" }, "Leave decisions and class requests are also sent there."), h("label", { class: "p-field" }, "E-mail address", i), h("div", { class: "go" }, act("p-b1", "Save", save))]; });
  const saved = U.loadDay(), link = (i, a, b, fn) => row(pic(i), a, b, fn);
  paint({ head: headBack("My account", "#/"), body: h("div", { class: "p-in", style: "padding-top:16px" },
    card("p-who", h("span", { class: "p-face big", "aria-hidden": "true" }, initials(t?.name || U.me().username)), h("div", null, h("h2", null, t?.name || U.me().username), h("p", null, t?.designation || "Faculty", r?.staff?.department ? [h("br"), r.staff.department] : null))),
    card("", msg, h("div", { class: "p-row" }, pic("week"), txt("Timetable without internet", saved?.days ? `Saved on this phone ${when(saved.at / 1000)}` : "Not saved yet")), r ? link("mail", "E-mail", mail || "Add it to get decisions by e-mail too", email) : null),
    card("", !U.isStandalone() && U.canInstall() ? link("phone", "Put the app on the home screen", "It opens full screen from its own icon", U.installApp) : null, link("search", "Find a class, a room or a teacher", null, () => go("#/find")), my?.timetable ? link("print", "Print my timetable", "The sheet with the college heading", () => printWeek(my)) : null, link("key", "Change password", null, () => go("#/account/password")), link("book", "User manual", null, () => window.open("/static/manual/manual.html", "_blank", "noopener"))),
    h("div", { class: "p-end" }, `Username ${U.me().username}. Version ${U.version()}.`, credits())),
  foot: act("p-b2 p-wide", "Log out", () => sheet("Log out?", (sh) => [h("p", { class: "p-grey" }, "Messages to this phone stop, and the saved timetable is removed from it."), h("div", { class: "go" }, act("p-b1", "Log out", () => sh.close(() => U.logout())), act("p-b2", "Stay", () => sh.close()))])) });
}
function printWeek(my) {
  const nm = { section: my.names.section, teacher: my.names.teacher, teacherFull: my.names.teacher, room: my.names.room, subject: my.names.subject };
  print.replaceChildren(printHeader(my.settings, `Faculty time table — ${my.teacher.name}`), entityGrid(my.settings, my.flats, "teacher", my.teacher.id, nm), signatures(my.settings));
  window.print();
}

function drawPassword(forced) {
  const field = (label, auto) => { const i = h("input", { type: "password", autocomplete: auto }), b = act("", "Show", () => { const x = i.type === "password"; i.type = x ? "text" : "password"; b.textContent = x ? "Hide" : "Show"; b.setAttribute("aria-label", `${x ? "Hide" : "Show"} the ${label.toLowerCase()}`); i.focus(); }, { "aria-label": `Show the ${label.toLowerCase()}` }); return { i, el: h("div", { class: "p-field" }, h("label", null, label, h("div", { class: "p-pw" }, i)), b) }; };
  const old = field(forced ? "The password you were given" : "Current password", "current-password"), n1 = field("New password", "new-password"), n2 = field("New password once more", "new-password"), hint = h("p", { class: "p-grey", role: "status", style: "margin-top:14px;font-size:15px" });
  for (const f of [old, n1, n2]) f.i.parentElement.append(f.el.lastChild);
  const ok = () => old.i.value && n1.i.value.length >= 8 && n1.i.value === n2.i.value;
  const save = act("p-b1 p-wide", "Save the new password", () => U.guarded(async () => { if (!ok()) return; const r = await U.api("POST", "/api/me/password", { old: old.i.value, new: n1.i.value }); if (r.token) U.setToken(r.token); U.toast("Your password is changed."); if (forced) { U.me().must_change = false; if (location.hash === "#/") U.route(); else swap("#/"); } else back("#/account"); }));
  const check = () => { const a = n1.i.value, b = n2.i.value; hint.textContent = !a ? "Use at least 8 characters." : a.length < 8 ? `${count(8 - a.length, "more character")} needed.` : !b ? "Now type it once more." : a !== b ? "The two new passwords are different." : "Both are the same."; save.disabled = !ok(); };
  [old, n1, n2].forEach((f) => f.i.addEventListener("input", check));
  const form = h("form", { onsubmit: (e) => { e.preventDefault(); if (ok()) save.click(); } }, h("input", { type: "text", autocomplete: "username", value: U.me().username, hidden: true }), old.el, n1.el, n2.el, hint, h("button", { type: "submit", hidden: true, tabindex: "-1" }, "Save"));
  check();
  paint({ head: forced ? headTitle("Choose your password", h("p", { style: "margin:6px 0 18px;color:var(--on)" }, "The first one was given by the department. Yours should be known only to you.")) : headBack("Change password", "#/account"), body: h("div", { class: "p-in", style: "padding-top:16px" }, card("p-pad", form)), foot: save });
}

/* ------------------------------------------------------------------ Find */
let ASKED = "";
function drawFind() {
  const input = h("input", { type: "search", value: ASKED, placeholder: "Room, class, subject or teacher", "aria-label": "What are you looking for", autocomplete: "off", enterkeyhint: "search" }), out = h("div", { class: "p-in", style: "padding-top:16px", "aria-live": "polite" });
  let t = null, n = 0;
  const samples = () => out.replaceChildren(card("", ["Free halls now", "Free labs now", `Who is in ${Object.values(get("my")?.names?.room || {})[0] || "LH20"} now`, `${Object.values(get("my")?.names?.section || {})[0] || "3A"} timetable today`].map((q) => act("p-row", [ic("search", 20), txt(q), chev()], () => { input.value = q; run(); }))));
  const run = async () => {
    const q = input.value.trim(), my = ++n;
    ASKED = q;
    if (!q) return samples();
    const d = new Date();
    try {
      const r = await U.api("GET", `/api/search?${new URLSearchParams({ q, day: String((d.getDay() + 6) % 7), minute: String(minute()) })}`);
      if (my !== n) return;
      out.replaceChildren(...(r.answers.length ? r.answers.map((a) => card("p-ans", h("h2", { class: "p-h2" }, a.title), a.lines.map((l) => h("p", { class: /^[A-Z][a-z]{2}:$/.test(l) ? "d" : "", style: l.startsWith("  ") ? "padding-left:12px" : null }, l.trim())))) : [empty("Nothing found", "Try the name of a room, a section, a subject or a teacher.")]));
    } catch (e) { if (my === n && e.status !== 401) out.replaceChildren(empty(e.status === 0 ? "No internet" : "Nothing found", e.message)); }
  };
  input.addEventListener("input", () => { clearTimeout(t); t = setTimeout(run, 350); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(t); run(); input.blur(); } });
  const head = headBack("Find", "#/");
  head.append(h("div", { class: "p-find p-in" }, ic("search", 21), input));
  paint({ head, body: out });
  ASKED ? run() : samples();
  if (!ASKED) input.focus({ preventScroll: true });
}

/* ------------------------------------------------------------------ which screen */
export function show(parts, forced = false) {
  if (USER !== U.me().username) { forget(); USER = U.me().username; TAB = "open"; }
  OFF = null;
  SHEET = null;
  remember(true);
  open();
  const days = block(today()), [p, q, r2, r3] = parts;
  const base = ["my", "reqs", "inbox", days];
  if (forced) { GEN++; CUR = { live: false, painted: false, moved: step(), gen: GEN, keys: [], draw: () => {} }; return drawPassword(true); }
  if (p === "week" || p === "day") {
    const s = /^\d{4}-\d\d-\d\d$/.test(q || "") && !isNaN(at(q)) && Math.abs(weekNo(monday(q))) <= 60 ? q : null;
    const sel = p === "day" ? s || (dayIndex(today()) >= 0 || !get("my") ? today() : add(monday(today()), 7)) : null;
    WEEK = monday(sel || s || (at(today()).getDay() ? today() : add(today(), 1)));
    return screen_(uniq([...base, block(WEEK)]), () => (p === "day" ? drawDay(sel) : drawWeek()), { nav: "week", title: "Week" });
  }
  if (p === "request" && +q) return screen_(KEYS_REQ(), () => drawRequest(+q), { title: "Class request", to: "#/inbox" });
  if (p === "circulars" && +q) return screen_(["circ", "inbox"], () => drawCircular(+q), { title: "Circular", to: "#/inbox" });
  if (p === "inbox" || p === "circulars" || (p === "leave" && q === "requests")) { TAB = p === "inbox" && ["news", "done"].includes(q) ? q : "open"; return screen_([...KEYS_REQ(), "circ", "notes"], drawInbox, { nav: "inbox", title: "Inbox" }); }
  if (p === "leave" && q === "my" && +r2) return viewApp(+r2);
  if (p === "leave" && q === "new") return screen_(["my", "leave", days], () => drawApply(r2 ? { a: r2, b: r3 || r2, half: parts[4] || "" } : null), { title: "Take leave", live: false, to: "#/leave" });
  if (p === "leave") return screen_([...base, "leave", "desk"], drawLeave, { nav: "leave", title: "Leave" });
  if (p === "requests" && q === "problem") return screen_(["my", "desk"], drawProblem, { title: "Report a problem", live: false, to: "#/requests" });
  if (p === "requests" && q === "permission") return screen_(["my", days], drawPermission, { title: "Short permission", live: false, to: "#/requests" });
  if (p === "requests") return screen_(["my", "desk", days], () => (+q ? drawDesk(+q) : drawRequests()), { title: +q ? "Request" : "Your requests", to: +q ? "#/requests" : "#/leave" });
  if (p === "account" && q === "password") return screen_(["my"], () => drawPassword(false), { title: "Change password", live: false, to: "#/account" });
  if (p === "account") return screen_(["my", "leave", days], drawAccount, { title: "My account" });
  if (p === "find") return screen_(["my"], drawFind, { title: "Find", live: false });
  return screen_(base, drawToday, { nav: "today", title: "Today" });
}

/** The saved copy is on the screen already: moving about in it does not wait for the server again. */
export const resting = () => OFF;

/** No internet, or a server that is slow to wake: the timetable from the copy on this phone; everything else says that it needs the connection. */
export function offline(copy, slow, parts) {
  if (copy.user !== USER) { forget(); USER = copy.user; }
  SHEET = null;
  open();
  DATA.set("my", { v: copy.my, s: "", at: copy.at });
  DATA.set(`days:${copy.days.start}`, { v: copy.days, s: "", at: copy.at });
  for (const k of ["reqs", "inbox"]) if (!DATA.has(k)) DATA.set(k, { v: null, s: "", at: 0 });
  OFF = { at: copy.at, slow, days: copy.days.days, start: copy.days.start, end: add(copy.days.start, BLOCK - 1) };
  const [p, q] = parts;
  GEN++;
  CUR = { live: false, painted: false, moved: step(), gen: GEN, keys: [], at: Date.now(), draw: () => {} };
  if (p === "week" || p === "day") { const s = /^\d{4}-\d\d-\d\d$/.test(q || "") && q >= OFF.start && q <= OFF.end ? q : today(); WEEK = monday(s); return p === "day" ? drawDay(s) : drawWeek(); }
  if (["inbox", "leave", "circulars", "request", "requests", "account", "find"].includes(p)) return paint({ head: headTitle({ leave: "Leave", account: "My account", find: "Find" }[p] || "Inbox", h("div", { style: "height:16px" })), nav: p === "leave" ? "leave" : p === "account" || p === "find" ? "today" : "inbox", body: empty(slow ? "One moment" : "This needs internet", slow ? "The server is starting. This page opens by itself." : "Today and Week work without it.") });
  drawToday();
}
