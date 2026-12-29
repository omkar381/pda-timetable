// Teacher leave management: faculty "Take a leave" (PWA), HOD / principal approvals, office policy, balances, calendar, reports.
import { h } from "./grid.js";
import { icon } from "./icons.js";

let U = null; // helpers from app.js
let REAL_MAIN = null;
export function init(ctx) {
  U = ctx;
  REAL_MAIN = ctx.main;
}

/* ------------------------------------------------------------------ small helpers */
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const fmtD = (iso) => { if (!iso) return ""; const [y, m, d] = iso.split("-"); return `${+d} ${MONTHS[+m - 1]} ${y}`; };
const fmtRange = (a) => (a.start === a.end ? fmtD(a.start) + (a.half ? ` (${a.half === "FN" ? "forenoon" : "afternoon"})` : "") : `${fmtD(a.start)} – ${fmtD(a.end)}`);
export const num = (x) => n(x);
const n = (x) => (x === null || x === undefined ? "—" : (+x).toLocaleString("en-IN", { maximumFractionDigits: 2 }));
export const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const todayISO = () => iso(new Date());
const STAGE = { hod: "HOD", principal: "Principal" };
const ACTION = { submitted: "Applied", approved_stage: "Recommended", approved: "Approved", rejected: "Rejected", clarification: "Clarification asked",
  resubmitted: "Corrected & resubmitted", revised: "Dates changed", recounted: "Days recounted (calendar change)", recount_blocked: "Calendar change needs review", withdrawn: "Withdrawn", cancelled: "Cancelled", substitute: "Class arrangement", document: "Document" };
const isOffice = () => ["admin", "superadmin", "principal"].includes(U.me()?.role);
const canConfigure = () => ["admin", "superadmin"].includes(U.me()?.role);

/** Messages of the server in everyday writing: "2027-02-22 to 2027-02-22 · 1 day(s)" becomes "22 Feb 2027 · 1 day". */
export function plainText(s) {
  return String(s || "")
    .replace(/(\d{4}-\d\d-\d\d) to \1/g, "$1")
    .replace(/\b\d{4}-\d\d-\d\d\b/g, (d) => fmtD(d))
    .replace(/\b(\d\d)-(\d\d)-(\d{4}) ([A-Z][a-z]{2}) P[IVX\d]+(?:[–-][IVX\d]+)? \(([^)]+)\) - ([^;.]+)/g, (_, d, m, y, day, time, rest) => `${day}, ${fmtD(`${y}-${m}-${d}`)}, ${time}: ${rest.replace(/ - /g, " · ")}`)
    .replace(/\b(\d+(?:\.\d+)?) ([a-z]+?)(y\(ies\)|\(e?s\))/g, (_, k, word, end) => `${k} ${word}${end[0] === "y" ? (k === "1" ? "y" : "ies") : k === "1" ? "" : end.slice(1, -1)}`);
}
export const whenText = (ts) => {
  const d = new Date(ts * 1000);
  return d.toDateString() === new Date().toDateString() ? `Today, ${d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}` : U.fmtTime(ts);
};

function status(a) {
  const s = a.status;
  if (s === "pending") return U.badge(`Pending · ${STAGE[a.stage_name] || "HOD"}`, "warn", true);
  if (s === "clarification") return U.badge("Clarification needed", "info", true);
  if (s === "approved") return U.badge("Approved", "ok", true);
  if (s === "rejected") return U.badge("Rejected", "bad", true);
  if (s === "cancelled") return U.badge("Cancelled", "neutral", true);
  return U.badge("Withdrawn", "neutral", true);
}

function kpi(ic, num, label, bad = false) {
  return h("div", { class: "kpi" + (bad ? " bad" : "") }, h("span", { class: "ico" }, icon(ic, 22)), h("div", null, h("div", { class: "n" }, num), h("div", { class: "l" }, label)));
}

function table(cols, rows, empty = "Nothing to show.") {
  return h("div", { class: "tablewrap" }, h("table", { class: "data" }, h("thead", null, h("tr", null, cols.map((c) => h("th", null, c)))),
    h("tbody", null, rows.length ? rows : h("tr", null, h("td", { colspan: cols.length }, h("div", { class: "empty-state" }, icon("calendar", 26), h("div", null, empty)))))));
}

function kv(pairs) {
  return h("dl", { class: "kv lv-kv" }, pairs.filter(Boolean).map(([k, v]) => [h("dt", null, k), h("dd", null, v ?? "—")]));
}

async function fetchBlob(url) {
  const r = await fetch(U.apiBase + url, { headers: U.authHeaders(), credentials: U.apiBase ? "include" : "same-origin" });
  if (!r.ok) {
    let msg = `Could not open the file (${r.status})`;
    try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
    throw new Error(msg);
  }
  return r.blob();
}

// Preview (new tab with the browser's PDF / image viewer, which also prints), download, print.
export async function openFile(url, printIt = false) {
  try {
    const blob = await fetchBlob(url + (url.includes("?") ? "&" : "?") + "inline=1");
    const href = URL.createObjectURL(blob);
    if (printIt && blob.type === "application/pdf") {
      const f = h("iframe", { src: href, style: "position:fixed;right:0;bottom:0;width:1px;height:1px;border:0" });
      f.addEventListener("load", () => { try { f.contentWindow.focus(); f.contentWindow.print(); } catch { window.open(href, "_blank"); } });
      document.body.appendChild(f);
      setTimeout(() => f.remove(), 120000);
    } else {
      const w = window.open(href, "_blank");
      if (!w) U.toast("Allow pop-ups to preview the file, or use Download.", true);
    }
    setTimeout(() => URL.revokeObjectURL(href), 120000);
  } catch (e) {
    U.toast(e.message, true);
  }
}

/** `own`: the teacher's own page, where the file name and the version of a first order say nothing. */
function fileRows(files, base, own = false) {
  const orders = files.filter((f) => f.kind === "sanction");
  const att = files.filter((f) => f.kind === "attachment");
  const row = (f, label) => h("div", { class: "lv-file" + (f.superseded ? " old" : "") },
    icon(f.kind === "sanction" ? "file" : "clipboard", 18),
    h("div", { class: "grow" }, h("b", null, label), h("div", { class: "small muted" }, own && f.kind === "sanction" ? [f.ref_no, U.fmtTime(f.created_at)].filter(Boolean).join(" · ") : `${f.filename} · ${(f.size / 1024).toFixed(0)} KB · ${U.fmtTime(f.created_at)}${f.note ? " · " + f.note : ""}`)),
    h("div", { class: "row" },
      U.btn("Preview", "eye", () => openFile(`${base}/${f.id}`), "sm"),
      U.btn("Download", "download", () => U.download(`${base}/${f.id}`), "sm"),
      f.kind === "sanction" && !f.superseded ? U.btn("Print", "printer", () => openFile(`${base}/${f.id}`, true), "sm") : null));
  return h("div", { class: "stack", style: "gap:6px" },
    orders.length ? orders.map((f) => row(f, own && f.version === 1 && !f.superseded ? "Leave sanction order" : `Leave sanction order${f.ref_no ? " " + f.ref_no : ""} · version ${f.version}${f.superseded ? " (superseded)" : ""}`)) : null,
    att.map((f) => row(f, "Supporting document")),
    !files.length ? h("div", { class: "muted small" }, "No documents.") : null);
}

function timeline(hist, own = false) {
  if (own) return h("ol", { class: "lv-timeline" }, hist.map((x) => h("li", { class: "a-" + x.action },
    h("b", null, ACTION[x.action] || x.action), x.actor === U.me()?.username ? " by you" : x.stage ? ` by the ${STAGE[x.stage] || x.stage}` : "",
    h("div", { class: "small muted" }, U.fmtTime(x.ts)), x.comment ? h("div", { class: "small" }, plainText(x.comment)) : null)));
  return h("ol", { class: "lv-timeline" }, hist.map((x) => h("li", { class: "a-" + x.action },
    h("div", null, h("b", null, ACTION[x.action] || x.action), x.stage ? h("span", { class: "muted" }, ` · ${STAGE[x.stage] || x.stage}`) : null, h("span", { class: "muted small" }, ` — ${x.actor || ""}, ${U.fmtTime(x.ts)}`)),
    x.comment ? h("div", { class: "small" }, x.comment) : null)));
}

function balanceCards(accounts) {
  if (!accounts.length) return h("div", { class: "muted" }, "No leave types are open yet.");
  return h("div", { class: "lv-cards" }, accounts.map((a) => {
    const low = a.uses_balance && a.available !== null && a.allocated + a.carried + a.adjusted > 0 && a.available <= 2;
    return h("div", { class: "lv-card" + (low ? " low" : "") + (a.uses_balance ? "" : " nobal") },
      h("div", { class: "top" }, h("span", { class: "code" }, a.code), h("span", { class: "nm" }, a.name)),
      a.uses_balance
        ? [h("div", { class: "big" }, n(a.available), h("small", null, " available")),
          h("div", { class: "lines" },
            h("span", null, `Credited ${n(a.allocated + a.carried + a.adjusted)}`), a.carried ? h("span", null, `incl. carried ${n(a.carried)}`) : null,
            h("span", null, `Used ${n(a.used)}`), a.pending ? h("span", { class: "pend" }, `Pending ${n(a.pending)}`) : null,
            a.upcoming ? h("span", null, `Upcoming ${n(a.upcoming)}`) : null)]
        : [h("div", { class: "big" }, n(a.used), h("small", null, " taken")), h("div", { class: "lines" }, h("span", null, a.paid ? "Not deducted from any balance" : "Without pay"),
          a.pending ? h("span", { class: "pend" }, `Pending ${n(a.pending)}`) : null)],
      h("div", { class: "yr small muted" }, a.year));
  }));
}

/* ---- the teachers' own pages: the everyday leave types first, whole words instead of office codes */
const MAIN_TYPES = ["CL", "EL", "ML", "RH"];
const plural = (k, one, many = one + "s") => `${n(k)} ${k === 1 ? one : many}`;
const yearText = (y) => String(y || "").replace(/^CY/, "Year ").replace(/^AY/, "Academic year ").replace(/^FY/, "Financial year ");
const nameList = (xs) => (xs.length > 2 ? `${xs.slice(0, 2).join(", ")} and ${xs.length - 2} more` : xs.join(" and "));
const periodText = (t) => String(t || "").replace(/^P(?=[IVX0-9])/, "Period ");
/** The types a teacher uses most, and every other one in which something is waiting, used or credited by the office. */
export function splitTypes(accounts) {
  const now = accounts.filter((a) => !a.next);
  const main = (a) => MAIN_TYPES.includes(a.code) || a.pending > 0 || a.used > 0 || a.upcoming > 0 || (["CO", "SCL", "AL"].includes(a.code) && a.available > 0);
  const first = now.filter(main);
  return first.length ? [first, accounts.filter((a) => !first.includes(a))] : [accounts, []];
}
function balanceRows(accounts) {
  return h("div", { class: "fac-bal" }, accounts.map((a) => {
    const given = a.allocated + a.carried + a.adjusted;
    return h("div", null, h("div", { class: "nm" }, h("b", null, a.name), h("span", null, a.uses_balance
      ? [`${n(a.used)} used of ${n(given)}`, a.pending ? `${n(a.pending)} waiting for approval` : null, a.upcoming ? `${n(a.upcoming)} coming up` : null, yearText(a.year)].filter(Boolean).join(" · ")
      : `${a.paid ? "Not taken from any balance" : "Without pay"} · ${yearText(a.year)}`)),
    h("div", { class: "left" }, a.uses_balance ? [h("b", null, n(a.available)), a.available === 1 ? " day left" : " days left"] : [h("b", null, n(a.used)), a.used === 1 ? " day taken" : " days taken"]));
  }));
}
function balances(accounts) {
  if (!accounts.length) return h("div", { class: "card-b muted" }, "No leave types are open yet.");
  const [first, rest] = splitTypes(accounts);
  return h("div", null, balanceRows(first), rest.length ? h("details", { class: "fac-more" }, h("summary", null, `Other leave types (${rest.length})`), balanceRows(rest)) : null);
}
/** One line of a list: when, what, and what can be done about it. */
const facRow = (x, extra, right) => h("div", { class: "fac-row" },
  h("div", { class: "when" }, h("b", null, `${x.info.day ? x.info.day + ", " : ""}${fmtD(x.date)}`), h("span", null, [x.info.time, periodText(x.info.periods_text)].filter(Boolean).join(" · "))),
  h("div", { class: "what" }, h("b", null, x.label), h("span", null, [x.sections, x.info.rooms_text].filter(Boolean).join(" · ")), extra ? h("span", null, extra) : null), right);

/* ------------------------------------------------------------------ notifications bell */
let NOTE = { unread: 0, items: [], lastId: null };
let pollTimer = null;
const bellHolder = [];

export function bell() {
  const b = h("button", { class: "sm lv-bell", title: "Notifications", "aria-label": "Notifications" }, icon("bell", 16), h("span", { class: "cnt" }));
  const wrap = h("span", { class: "menu-wrap" }, b);
  bellHolder.length = 0;
  bellHolder.push(b);
  paintBell();
  let open = null;
  const close = () => { open?.remove(); open = null; document.removeEventListener("mousedown", outside); };
  const outside = (e) => !wrap.contains(e.target) && close();
  b.addEventListener("click", async () => {
    if (open) return close();
    await poll();
    open = h("div", { class: "menu lv-notes" },
      h("div", { class: "nh" }, h("b", null, "Notifications"),
        h("span", { class: "row" },
          NOTE.unread ? h("a", { href: "#", onclick: async (e) => { e.preventDefault(); await U.api("POST", "/api/notifications/read", {}); await poll(); close(); } }, "Mark all read") : null)),
      NOTE.items.length ? NOTE.items.slice(0, 20).map((x) => h("div", { class: "mi" + (x.read ? "" : " unread"), onclick: async () => {
        close();
        await U.api("POST", "/api/notifications/read", { id: x.id }).catch(() => {});
        poll();
        if (x.link) location.hash = x.link;
      } }, h("i", { class: "dot", title: x.read ? "" : "New" }), h("div", null, h("b", null, plainText(x.title)), x.body ? h("span", null, plainText(x.body)) : null, h("time", null, whenText(x.ts)))))
        : h("div", { class: "muted", style: "padding:10px" }, "No notifications."));
    wrap.appendChild(open);
    setTimeout(() => document.addEventListener("mousedown", outside), 0);
  });
  if (!pollTimer) {
    poll();
    pollTimer = setInterval(() => { if (U.me()) poll(); }, 60000);
  }
  return wrap;
}

function paintBell() {
  for (const b of bellHolder) {
    const c = b.querySelector(".cnt");
    c.textContent = NOTE.unread ? String(NOTE.unread > 99 ? "99+" : NOTE.unread) : "";
    b.classList.toggle("has", NOTE.unread > 0);
  }
}

export async function poll() {
  try {
    const r = await U.api("GET", "/api/notifications");
    const newest = r.items[0]?.id || 0;
    const fresh = NOTE.lastId !== null && newest > NOTE.lastId;
    if (fresh && !U.pushed() && "Notification" in window && Notification.permission === "granted") {
      for (const x of r.items.filter((i) => i.id > NOTE.lastId && !i.read).slice(0, 3)) {
        try { new Notification(plainText(x.title), { body: plainText(x.body), icon: "/static/brand/pda-emblem.png", tag: "lv" + x.id }); } catch { /* not allowed here */ }
      }
    }
    NOTE = { unread: r.unread, items: r.items, lastId: newest };
    paintBell();
    if (fresh) document.dispatchEvent(new Event("tt-news")); // the open inbox follows
  } catch { /* offline or logged out */ }
}

/* ------------------------------------------------------------------ routing */
// A slow page must not overwrite the page the user has moved on to.
let GEN = 0;
function guardMain() {
  const g = ++GEN;
  return { replaceChildren: (...k) => { if (g === GEN) REAL_MAIN.replaceChildren(...k); } };
}
export function bump() {
  GEN++;
}
export async function route(parts) {
  U.main = guardMain();
  // parts: ["leave", ...]
  const p = parts.slice(1);
  if (U.me().role === "faculty") {
    if (p[0] === "new") return viewApply({ mode: "self", when: p[1] ? { start: p[1], end: p[2] || p[1], half: p[3] || "" } : null });
    if (p[0] === "requests") return viewRequests();
    if (p[0] === "my" && p[1]) return viewMyApp(+p[1]);
    return viewTeacher();
  }
  if (!isOffice()) {
    U.setNav("leave");
    U.renderSide();
    U.main.replaceChildren(U.pageHead("Leave management", null), U.callout("Leave management is open to the HOD, the principal and the super admin.", "warn", "lock"));
    return;
  }
  if (p[0] === "app" && p[1]) return viewApp(+p[1]);
  if (p[0] === "calendar") return viewCalendar(p[1]);
  if (p[0] === "balances" && p[1]) return viewBalanceOne(decodeURIComponent(p[1]));
  if (p[0] === "balances") return viewBalances();
  if (p[0] === "reports") return viewReports();
  if (p[0] === "arrangements") return viewArrangements(p[1]);
  if (p[0] === "policy") return viewPolicy(p[1] || "types");
  if (p[0] === "apply") return viewApply({ mode: "office" });
  return viewOffice();
}

export function menuItems(NAV) {
  const a = (k, href, label, ic) => h("a", { href, class: NAV === k ? "on" : "" }, icon(ic, 15), label);
  return [
    a("leave", "#/leave", "Approvals & applications", "check"),
    a("leave-cal", "#/leave/calendar", "Leave calendar", "calendar"),
    a("leave-arr", "#/leave/arrangements", "Class arrangements", "users"),
    a("leave-bal", "#/leave/balances", "Leave balances", "chart"),
    a("leave-rep", "#/leave/reports", "Reports", "file"),
    canConfigure() ? a("leave-apply", "#/leave/apply", "Enter an application (office)", "plus") : null,
    canConfigure() ? a("leave-pol", "#/leave/policy", "Leave rules, holidays & letterhead", "settings") : null,
  ];
}

/* ------------------------------------------------------------------ faculty: Take a leave */
async function viewTeacher() {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave");
  U.renderSide();
  U.setCrumbs([{ label: "Take a leave" }]);
  const [r, covers, reqs] = await Promise.all([U.api("GET", "/api/leave/me"), U.api("GET", "/api/leave/me/covers").catch(() => []), U.api("GET", "/api/leave/me/requests").catch(() => ({ received: [], sent: [] }))]);
  let filter = "open";
  const mail = h("input", { type: "email", value: r.email || "", placeholder: "name@example.com", class: "grow", "aria-label": "E-mail address" });
  const saveMail = () => U.guarded(async () => { await U.api("PUT", "/api/leave/me/email", { email: mail.value.trim() }); U.toast("E-mail address saved."); });
  const list = h("div");
  const drawList = () => {
    const apps = r.apps.filter((a) => filter === "all" || (filter === "open" ? ["pending", "clarification"].includes(a.status) || (a.status === "approved" && a.end >= todayISO())
      : filter === "approved" ? a.status === "approved" : !["pending", "clarification", "approved"].includes(a.status)));
    list.replaceChildren(apps.length ? h("div", { class: "lv-list" }, apps.map((a) => h("a", { class: "lv-item", href: `#/leave/my/${a.id}` },
      h("div", { class: "l1" }, h("b", null, a.type_name), status(a)),
      h("div", { class: "l2" }, icon("calendar", 14), fmtRange(a), h("span", { class: "muted" }, ` · ${plural(a.days, "day")}`)),
      a.status === "clarification" ? h("div", { class: "l3 warn-txt" }, "The HOD has a question — open to answer") : null,
      a.ref_no ? h("div", { class: "l3 muted small" }, `Order ${a.ref_no}`) : null)))
      : h("div", { class: "fac-none" }, icon("calendar", 18), filter === "open" ? "You have no leave waiting or coming up." : "Nothing here."));
  };
  const seg = h("div", { class: "seg" }, [["open", "Current"], ["approved", "Approved"], ["other", "Not approved"], ["all", "All"]].map(([k, l]) =>
    h("button", { class: k === filter ? "on" : "", onclick: (e) => { filter = k; seg.querySelectorAll("button").forEach((b) => b.classList.remove("on")); e.target.classList.add("on"); drawList(); } }, l)));
  drawList();
  M.replaceChildren(
    U.pageHead("Take a leave", null,
      r.types.length ? [U.btn("Apply for leave", "plus", () => (location.hash = "#/leave/new"), "primary")] : []),
    r.types.length ? null : U.callout("Leave applications are not open yet: the office has not verified the leave rules. Please apply on paper until then.", "warn", "alert"),
    ...requestCards(reqs, viewTeacher),
    covers.length ? U.card("Classes you are taking", "For colleagues who are on leave", h("div", null, covers.map((x) => facRow(x, `For ${x.absent_name}`)))) : null,
    h("div", { class: "grid2 fac-top" },
      U.card("My applications", null, h("div", { class: "card-b stack" }, seg, list)),
      U.card("My leave balance", "Days are deducted only after approval", balances(r.accounts))),
    h("div", { class: "grid2" },
      U.card("Holidays and exam periods", null, h("div", { class: "card-b" },
        r.holidays.length ? h("ul", { class: "lv-plain" }, r.holidays.map((x) => h("li", null, h("b", null, fmtD(x.date)), ` — ${x.name}`))) : h("span", { class: "muted" }, "No holidays entered."),
        r.blackouts.length ? h("div", { style: "margin-top:10px" }, h("b", null, "Leave is limited on these dates"), h("ul", { class: "lv-plain" }, r.blackouts.map((x) => h("li", null, h("b", null, `${fmtD(x.start)} – ${fmtD(x.end)}`), ` — ${x.name} `, U.badge(x.mode === "block" ? "No leave" : "HOD decides", x.mode === "block" ? "bad" : "warn"))))) : null)),
      U.card("My e-mail address", r.email ? "Leave messages are also sent here" : "Add it if you want leave messages by e-mail too", h("div", { class: "card-b row" }, mail, U.btn("Save", "check", saveMail)))),
  );
}

/** Requests from colleagues (answer) and my own requests (state). */
function requestCards({ received, sent }, reload) {
  let answering = false; // Accept and Decline of one list wait for each other
  const reply = (ids, accept) => answering ? null : U.guarded(async () => {
    answering = true;
    let note = "";
    if (!accept) {
      const box = h("input", { type: "text", maxlength: 300, style: "width:100%", placeholder: "Reason (optional)" });
      if ((await U.modal("Decline this request?", h("div", { class: "stack" }, box), [{ label: "Back", value: false }, { label: "Decline", value: true, primary: true }])) !== true) return;
      note = box.value.trim();
    }
    const r = await U.api("POST", "/api/leave/me/requests/answer", { ids, accept, note });
    U.toast((accept ? "Accepted. " : "Declined. ") + "Your colleague has been told." + (r.problems.length ? ` ${r.problems.join(" ")}` : ""), !!r.problems.length);
    await reload();
  }).finally(() => (answering = false));
  const asked = received.filter((x) => x.status === "asked"), promised = received.filter((x) => x.status === "accepted");
  const by = new Map();
  for (const x of asked) by.set(x.asker_name, [...(by.get(x.asker_name) || []), x]);
  const out = [];
  for (const [who, xs] of by) out.push(U.card(`${who} asks you to take ${xs.length === 1 ? "a class" : `${xs.length} classes`}`, xs[0].message || "You are free at this time. You may accept or decline.",
    h("div", null, xs.map((x) => facRow(x, null, h("div", { class: "row" }, U.btn("Accept", "check", () => reply([x.id], true), "primary"), U.btn("Decline", null, () => reply([x.id], false))))),
      xs.length > 1 ? h("div", { class: "card-b row end" }, U.btn(`Accept all ${xs.length}`, "check", () => reply(xs.map((x) => x.id), true), "primary"), U.btn("Decline all", null, () => reply(xs.map((x) => x.id), false))) : null)));
  if (promised.length) out.push(U.card("Classes you agreed to take", "The leave is not approved yet. You will be told when it is.",
    h("div", null, promised.map((x) => facRow(x, `For ${x.asker_name}`, U.btn("I cannot after all", null, () => reply([x.id], false), "sm"))))));
  if (sent.length) {
    const lab = { asked: "Waiting for", accepted: "Agreed:", declined: "Declined:" };
    const runs = []; // one line for each leave: dates that follow each other (a weekend may lie between)
    for (const x of [...sent].sort((a, b) => (a.date < b.date ? -1 : 1))) {
      const run = runs[runs.length - 1];
      if (run && (new Date(x.date) - new Date(run[run.length - 1].date)) / 86400000 <= 3) run.push(x); else runs.push([x]);
    }
    out.push(U.card("Leave you have started", "Not sent to the HOD yet", h("div", null, runs.map((xs) => {
      const from = xs[0].date, to = xs[xs.length - 1].date;
      return h("div", { class: "fac-row" },
        h("div", { class: "when" }, h("b", null, from === to ? `${xs[0].info.day ? xs[0].info.day + ", " : ""}${fmtD(from)}` : `${fmtD(from)} – ${fmtD(to)}`)),
        h("div", { class: "what" }, ["accepted", "asked", "declined"].map((k) => { const who = xs.filter((x) => x.status === k);
          return who.length ? h("div", null, h("span", { class: "st " + k }, `${lab[k]} `), who.map((x) => x.colleague_name + (x.reply ? ` (“${x.reply}”)` : "")).filter((x, i, all) => all.indexOf(x) === i).join(", ")) : null; })),
        U.btn("Continue", "chevronRight", () => (location.hash = `#/leave/new/${from}/${to}`)));
    }))));
  }
  return out;
}

async function viewRequests() {
  const M = U.main;
  U.setNav("leave");
  U.renderSide();
  U.setCrumbs([{ label: "Take a leave", href: "#/leave" }, { label: "Class requests" }]);
  const cards = requestCards(await U.api("GET", "/api/leave/me/requests"), viewRequests);
  M.replaceChildren(U.pageHead("Class requests", "Classes that colleagues ask you to take, and the ones you have asked for"),
    ...(cards.length ? cards : [U.card(null, null, h("div", { class: "empty-state" }, icon("users", 28), h("div", null, "No class requests at present.")))]));
}

// A small card for the faculty "My timetable" dashboard.
/** The teacher's own leave data, or null when it cannot be read (the timetable must open all the same). */
export const mine = () => U.api("GET", "/api/leave/me").catch(() => null);

/** Why a teacher has no classes on a day: a holiday, or a whole day of approved leave. Empty on a normal day. */
export function dayOff(r, iso) {
  const hol = r?.holidays.find((x) => x.date === iso);
  if (hol) return `Today is a holiday: ${hol.name}.`;
  const a = r?.apps.find((x) => x.status === "approved" && !x.half && x.start <= iso && iso <= x.end);
  return !a ? "" : a.type_code === "OD" ? "You are on official duty today." : `You are on leave today: ${a.type_name}.`;
}

export function summaryCard(r) {
  const box = h("div", null, h("div", { class: "card-b muted" }, "Leave details are not available."));
  const c = U.card("My leave", "Days left", box, U.btn("Take a leave", "chevronRight", () => (location.hash = "#/leave"), "primary"));
  if (r) {
    const pend = r.apps.filter((a) => ["pending", "clarification"].includes(a.status));
    const next = r.apps.filter((a) => a.status === "approved" && a.end >= todayISO()).sort((a, b) => (a.start < b.start ? -1 : 1));
    const line = (a, text) => h("div", null, h("a", { href: `#/leave/my/${a.id}` }, `${a.type_name}, ${fmtRange(a)}`), h("span", { class: "muted" }, ` — ${text}`));
    const news = [...pend.map((a) => line(a, a.status === "clarification" ? "the HOD has a question for you" : `waiting for the ${STAGE[a.stage_name] || "HOD"}`)), ...next.slice(0, 3).map((a) => line(a, "approved"))];
    const [first] = splitTypes(r.accounts);
    box.replaceChildren(news.length ? h("div", { class: "card-b", style: "display:grid;gap:4px" }, news) : null,
      h("div", { class: "fac-left" }, first.filter((a) => a.uses_balance).map((a) => h("div", null, h("b", null, n(a.available)), h("span", null, a.name)))));
  }
  return c;
}

async function viewMyApp(id) {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave");
  U.renderSide();
  const a = await U.api("GET", `/api/leave/me/apps/${id}`);
  U.setCrumbs([{ label: "Take a leave", href: "#/leave" }, { label: `${a.type_code} · ${fmtRange(a)}` }]);
  const q = [...a.history].reverse().find((x) => x.action === "clarification");
  const rej = [...a.history].reverse().find((x) => x.action === "rejected" || x.action === "cancelled");
  const takers = a.substitutes.length && a.substitutes.every((x) => x.substitute_name) ? [...new Set(a.substitutes.map((x) => x.substitute_name))] : [];
  const classes = a.substitutes.length ? U.card("Classes during the leave", null, h("div", null, a.substitutes.map((x) => {
      let info = {};
      try { info = JSON.parse(x.info || "{}"); } catch { info = {}; }
      const i = (a.impact || []).find((y) => y.date === x.date && y.period === x.period) || {};
      return facRow({ date: x.date, label: x.label, sections: x.sections, info: { ...i, ...info } }, null,
        x.substitute_name ? h("div", { class: "by" }, h("b", null, x.substitute_name), h("span", null, x.status === "confirmed" ? "will take it" : x.source === "agreed" ? "has agreed" : "proposed")) : U.badge(x.status === "unfilled" ? "No free teacher" : "HOD will arrange", "warn", true));
    }))) : null;
  M.replaceChildren(
    U.pageHead(a.type_name, `${fmtRange(a)} · ${plural(a.days, "day")}`, [
      a.status === "clarification" ? U.btn("Correct & resubmit", "undo", () => viewApply({ mode: "self", existing: a }), "primary") : null,
      ["pending", "clarification"].includes(a.status) ? U.btn("Withdraw", "x", async () => {
        if (await U.confirmBox("Withdraw this leave application?", "Withdraw", true)) U.guarded(async () => { await U.api("POST", `/api/leave/me/apps/${id}/withdraw`); U.toast("Application withdrawn."); viewMyApp(id); });
      }, "danger") : null], [status(a)]),
    a.status === "clarification" && q ? U.callout(h("span", null, h("b", null, "The HOD asks: "), q.comment), "warn", "info") : null,
    a.status === "pending" ? U.callout(`Sent to the ${STAGE[a.stage_name] || "HOD"}. There is nothing more for you to do; you will see the decision here and under the bell.`, "", "clock") : null,
    ["rejected", "cancelled"].includes(a.status) && rej ? U.callout(h("span", null, h("b", null, a.status === "rejected" ? "Reason for rejection: " : "Reason for cancellation: "), rej.comment), "bad", "alert") : null,
    a.status === "approved" ? U.callout(["Approved. ", takers.length ? `Your classes are with ${nameList(takers)}. ` : "", a.files.some((f) => f.kind === "sanction") ? "Your sanction order is ready on this page." : ""].join(""), "ok", "check") : null,
    h("div", { class: "fac-home app" }, h("div", { class: "main" }, classes, U.card("Progress", null, h("div", { class: "card-b" }, timeline(a.history, true)))), h("div", { class: "side" },
      U.card("Application", a.ref_no ? `Order ${a.ref_no}` : `No. LA-${String(a.id).padStart(5, "0")}`, h("div", { class: "card-b" }, kv([
        ["Leave", `${a.type_name} (${a.type_code})${a.paid ? "" : " — without pay"}`], ["Dates", fmtRange(a)], ["Days", n(a.days)],
        ["Reason", a.reason], ["Contact", a.contact || "—"], ["Applied", U.fmtTime(a.created_at)],
        ["Approval", a.chain.map((s) => STAGE[s]).join(" → ")]]))),
      U.card("Documents", null, h("div", { class: "card-b" }, fileRows(a.files, "/api/leave/me/files", true))))),
  );
}

/* ------------------------------------------------------------------ apply form (faculty, resubmit, office) */
async function viewApply({ mode, existing = null, when = null }) {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav(mode === "office" ? "leave-apply" : "leave");
  U.renderSide();
  U.setCrumbs(mode === "office" ? [{ label: "Leave", href: "#/leave" }, { label: "Enter an application" }] : [{ label: "Take a leave", href: "#/leave" }, { label: existing ? "Correct & resubmit" : "Apply" }]);
  let types = [], accounts = [];
  const teacherSel = h("select");
  if (mode === "office") {
    const [list, ts] = await Promise.all([U.api("GET", "/api/leave/staff"), U.api("GET", "/api/leave/types")]);
    teacherSel.append(h("option", { value: "" }, "— choose faculty —"), list.sort((a, b) => a.name.localeCompare(b.name)).map((s) => h("option", { value: s.key }, `${s.name} · ${s.department}`)));
    types = ts.filter((t) => t.active);
  } else {
    const r = await U.api("GET", "/api/leave/me");
    types = r.types;
    accounts = r.accounts;
  }
  if (!types.length) {
    M.replaceChildren(U.pageHead("Apply for leave", null), U.callout("No leave type is open for applications yet.", "warn", "alert"));
    return;
  }
  const e0 = existing || when || {};
  const self = mode === "self";
  const topt = (t) => h("option", { value: t.code, selected: t.code === e0.type_code }, `${t.name} (${t.code})`);
  const firstCodes = splitTypes(accounts)[0].map((a) => a.code);
  const often = self ? types.filter((t) => firstCodes.includes(t.code)) : types, seldom = types.filter((t) => !often.includes(t));
  const tsel = h("select", null, often.length && seldom.length ? [h("optgroup", { label: "Used most" }, often.map(topt)), h("optgroup", { label: "Other leave" }, seldom.map(topt))] : types.map(topt));
  const tomorrow = new Date(Date.now() + 86400000);
  const from = h("input", { type: "date", value: e0.start || iso(tomorrow) });
  const to = h("input", { type: "date", value: e0.end || iso(tomorrow) });
  let half = e0.half || "";
  const halfBox = h("div", { class: "seg lv-half" });
  const reason = h("textarea", { rows: 3, placeholder: "Reason for leave", maxlength: 1000 }, e0.reason || "");
  const contact = h("input", { type: "text", placeholder: "Phone / address during leave (optional)", value: e0.contact || "", maxlength: 200 });
  const files = h("input", { type: "file", multiple: true, accept: ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" });
  const hint = h("div", { class: "small muted" });
  const summary = h("div", { class: "lv-summary" }, h("span", { class: "muted" }, "Fill in the dates to see the number of days and your balance."));
  const subsBox = h("div");
  const askNote = h("input", { type: "text", maxlength: 300, placeholder: "Message to the colleagues (optional)", class: "grow" });
  const picks = {}; // class -> colleague chosen in the list
  let cov = null; // who was asked and who agreed (teachers only)
  const why = h("div", { class: "fac-why", role: "status" }); // what is still needed before the application can be sent
  const halfField = h("div", { class: "field" }, h("span", { class: "small", style: "font-weight:600" }, self ? "Full day or half day" : "Duration"), halfBox);
  const submit = U.btn(self ? (existing ? "Send again to the HOD" : "Send to the HOD") : existing ? "Resubmit application" : "Submit application", "check", () => send(), "primary");
  submit.disabled = true;
  const subs = {};
  for (const s of e0.substitutes || []) if (s.substitute_key) subs[`${s.date}|${s.period}`] = s.substitute_key;
  const existingFiles = (e0.files || []).filter((f) => f.kind === "attachment").length;

  const type = () => types.find((t) => t.code === tsel.value);
  let shown = "";
  const drawHalf = () => {
    const t = type();
    const single = from.value && from.value === to.value;
    if (!t?.config.half_day || !single) half = "";
    halfBox.replaceChildren(...[["", "Full day"], ["FN", self ? "Forenoon" : "Half day — forenoon"], ["AN", self ? "Afternoon" : "Half day — afternoon"]].map(([k, l]) =>
      h("button", { type: "button", class: half === k ? "on" : "", disabled: k && !(t?.config.half_day && single), onclick: () => { half = k; drawHalf(); refresh(); } }, l)));
    const w = JSON.stringify([from.value, to.value, half]);
    if (w !== shown) { shown = w; loadCover(); }
    const c = t?.config || {};
    const rules = [c.max_at_a_time ? `At most ${c.max_at_a_time} day(s) at a time` : null, c.min_notice_days ? `${self ? "apply at least " : ""}${c.min_notice_days} day(s) ${self ? "before" : "notice"}` : null,
        c.backdate_days ? `may be applied up to ${c.backdate_days} day(s) late` : null, c.half_day ? "half day allowed" : null,
        c.doc_after_days !== null && c.doc_after_days !== undefined ? `document: ${c.doc_label || "supporting document"}${c.doc_after_days ? ` (over ${c.doc_after_days} day(s))` : ""}` : null,
        { working: "holidays and weekly offs are not counted", sandwich: "holidays between leave days are counted", calendar: "every calendar day is counted" }[c.count],
        `approval: ${(c.chain || ["hod"]).map((s) => STAGE[s]).join(" → ")}`].filter(Boolean);
    if (!self) { hint.replaceChildren(t?.description || "", h("br"), rules.join(" · ")); return; }
    halfField.hidden = !(c.half_day && single);
    const wasOpen = hint.querySelector("details")?.open;
    hint.replaceChildren(h("div", null, t?.description || ""),
      h("details", { open: !!wasOpen }, h("summary", null, "Rules for this leave"), h("ul", { class: "lv-plain" }, rules.map((x) => h("li", null, x[0].toUpperCase() + x.slice(1).replace(/([0-9.]+) day\(s\)/g, (m, k) => plural(+k, "day")))))));
    const needsDoc = c.doc_after_days !== null && c.doc_after_days !== undefined;
    docLabel.textContent = needsDoc ? c.doc_label || "Supporting document" : "Supporting documents (optional)";
    if (needsDoc) more.open = true;
  };
  const docLabel = h("span", null, "Supporting documents");
  const contactField = h("label", { class: "field" }, "Contact during leave", contact);
  const filesField = h("label", { class: "field" }, docLabel, files, h("small", null, `PDF, JPG or PNG, up to 5 MB each.${existingFiles ? ` ${existingFiles} already attached.` : ""}`));
  const more = h("details", { class: "fac-opt", open: !!(e0.contact || existingFiles) }, h("summary", null, "Contact number and documents"), h("div", { class: "stack" }, contactField, filesField));
  const body = () => ({ type_code: tsel.value, start: from.value, end: to.value || from.value, half, reason: reason.value, contact: contact.value, substitutes: subs });
  let timer = null, seq = 0, last = null;
  const refresh = () => { clearTimeout(timer); timer = setTimeout(doPreview, 300); };
  const doPreview = async () => {
    if (mode === "office" && !teacherSel.value) { summary.replaceChildren(h("span", { class: "muted" }, "Choose the faculty member first.")); submit.disabled = true; return; }
    if (!from.value) return;
    const my = ++seq;
    const nfiles = files.files.length + existingFiles;
    const url = mode === "office" ? `/api/leave/preview?teacher=${encodeURIComponent(teacherSel.value)}&attachments=${nfiles}` : `/api/leave/me/preview?attachments=${nfiles}${existing ? "&skip=" + existing.id : ""}`;
    try {
      const r = await U.api("POST", url, body());
      if (my !== seq) return;
      last = r;
      drawSummary(r);
    } catch (e) {
      if (my !== seq) return;
      summary.replaceChildren(U.callout(e.message, "bad", "alert"));
      submit.disabled = true;
    }
  };
  const drawSummary = (r) => {
    const acc = r.account;
    if (self) {
      const have = acc ? acc.available + (existing && existing.type_code === r.type.code ? existing.days : 0) : 0;
      const errs = r.errors.filter((x) => !needReason(x)); // an empty reason is not a mistake yet; the line beside the button asks for it
      summary.replaceChildren(
        !r.days ? null : h("p", { class: "fac-sum" }, h("b", null, `${plural(r.days, "day")} of ${r.type.name}`), h("span", null, r.type.uses_balance && acc && r.after !== null
          ? `You have ${plural(have, "day")} now and ${n(r.after)} after approval.` : r.type.paid ? "Not taken from any balance." : "This leave is without pay.")),
        r.breakdown.length > 1 ? h("div", { class: "lv-days" }, r.breakdown.slice(0, 62).map((d) => h("span", { class: "lv-day" + (d.counted ? " on" : "") + (d.off ? " off" : ""), title: d.off || "" },
          `${+d.date.slice(8)} ${MONTHS[+d.date.slice(5, 7) - 1]}`, d.off ? h("small", null, ` ${d.off}`) : null))) : null,
        errs.length ? h("ul", { class: "issues" }, errs.map((x) => h("li", { class: "error" }, icon("alert", 15), h("span", null, plainText(x))))) : null,
        r.warnings.length ? h("ul", { class: "issues" }, r.warnings.map((x) => h("li", { class: "warning" }, icon("info", 15), h("span", null, plainText(x))))) : null);
      paintSubmit();
      return;
    }
    summary.replaceChildren(
      h("div", { class: "lv-sum-grid" },
        h("div", null, h("div", { class: "l" }, "Requested"), h("div", { class: "v" }, `${n(r.days)} day${r.days === 1 ? "" : "s"}`)),
        r.type.uses_balance && acc ? h("div", null, h("div", { class: "l" }, "Available now"), h("div", { class: "v" }, n(acc.available + (existing && existing.type_code === r.type.code ? existing.days : 0)))) : h("div", null, h("div", { class: "l" }, "Balance"), h("div", { class: "v small" }, r.type.paid ? "Not deducted" : "Without pay")),
        r.type.uses_balance && r.after !== null ? h("div", { class: r.after < 0 ? "bad-txt" : "" }, h("div", { class: "l" }, "After approval"), h("div", { class: "v" }, n(r.after))) : null,
        h("div", null, h("div", { class: "l" }, "Leave year"), h("div", { class: "v small" }, r.year))),
      h("div", { class: "lv-days" }, r.breakdown.slice(0, 62).map((d) => h("span", { class: "lv-day" + (d.counted ? " on" : "") + (d.off ? " off" : ""), title: d.off || "" },
        `${+d.date.slice(8)} ${MONTHS[+d.date.slice(5, 7) - 1]}`, d.off ? h("small", null, ` ${d.off}`) : null))),
      r.errors.length ? h("ul", { class: "issues" }, r.errors.map((x) => h("li", { class: "error" }, icon("alert", 15), h("span", null, plainText(x))))) : null,
      r.warnings.length ? h("ul", { class: "issues" }, r.warnings.map((x) => h("li", { class: "warning" }, icon("info", 15), h("span", null, x)))) : null,
      r.ok ? h("div", { class: "ok-txt small" }, icon("check", 14), " No policy problems. The leave is deducted only after approval.") : null,
    );
    submit.disabled = !r.ok;
    if (mode === "office") drawSubs(r.impact || [], r.timetable);
  };
  const needReason = (x) => !reason.value.trim() && x.startsWith("Write the reason");
  const paintSubmit = () => {
    submit.disabled = !last?.ok || !(cov && (cov.ready || !cov.required));
    const ready = !submit.disabled;
    const bad = (last?.errors || []).filter((x) => !needReason(x));
    const names = cov ? [...new Set(cov.slots.filter((x) => x.state === "waiting").flatMap((x) => x.requests.filter((q) => q.status === "asked").map((q) => q.colleague_name)))] : [];
    const todo = cov ? cov.slots.filter((x) => x.state === "todo").length : 0;
    const text = !last || !cov ? "" : ready ? "Everything is ready."
      : bad.length ? "Please check the point marked in red above."
      : cov.required && todo ? `Next: ask a colleague for ${todo === 1 ? "one class" : `${todo} classes`}.`
      : cov.required && !cov.ready && names.length ? `Waiting for ${nameList(names)} to accept. You may close this page; your requests stay.`
      : (last.errors || []).some(needReason) ? "Next: write the reason." : "";
    why.replaceChildren(ready ? icon("check", 15) : null, text);
    why.classList.toggle("ok", ready);
  };
  let cseq = 0, sig = "";
  const range = () => ({ start: from.value, end: to.value || from.value, half });
  const loadCover = async (quiet = false) => {
    if (mode !== "self" || !from.value) return;
    const my = ++cseq;
    const q = new URLSearchParams({ ...range(), ...(existing ? { app_id: existing.id } : {}) }).toString();
    if (!quiet) { cov = null; paintSubmit(); }
    try {
      const c = await U.api("GET", `/api/leave/me/cover?${q}`);
      if (my !== cseq) return;
      const now = JSON.stringify(c);
      cov = c;
      if (!quiet || now !== sig) { sig = now; drawCover(); }
    } catch (e) {
      if (my !== cseq || quiet) return;
      cov = null;
      subsBox.replaceChildren(U.callout(e.message, "warn", "alert"));
    }
    paintSubmit();
  };
  let asking = false; // "Ask" of one class and "Ask for all" wait for each other
  const ask = (items) => asking ? null : U.guarded(async () => {
    asking = true;
    const r = await U.api("POST", "/api/leave/me/cover/ask", { ...range(), items, message: askNote.value, app_id: existing?.id ?? null });
    U.toast(`${plural(r.asked, "request")} sent.` + (r.skipped.length ? ` Not sent: ${r.skipped.join("; ")}.` : ""), !!r.skipped.length);
    cov = r.cover;
    sig = JSON.stringify(cov);
    drawCover();
    paintSubmit();
  }).finally(() => (asking = false));
  const drawCover = () => {
    if (!cov) return;
    if (!cov.total) { subsBox.replaceChildren(h("div", { class: "muted small" }, "You have no classes or exam duties in these dates.")); return; }
    const todo = cov.slots.filter((x) => x.state === "todo" && x.free.length);
    const load = {}; // spread the suggestions over the colleagues
    for (const x of cov.slots) {
      const k = `${x.date}|${x.period}`;
      const live = x.requests.filter((q) => q.status === "asked").map((q) => q.colleague_key);
      const open = x.free.filter((f) => !live.includes(f.key));
      if (!open.some((f) => f.key === picks[k])) picks[k] = open.slice(0, 5).sort((a, b) => (load[a.key] || 0) - (load[b.key] || 0))[0]?.key || "";
      if (picks[k] && x.state === "todo") load[picks[k]] = (load[picks[k]] || 0) + 1;
    }
    const rows = cov.slots.map((x) => {
      const k = `${x.date}|${x.period}`;
      const yes = x.requests.find((q) => q.status === "accepted" && x.state === "agreed");
      const live = x.requests.filter((q) => q.status === "asked");
      const no = x.requests.filter((q) => q.status === "declined");
      const open = x.free.filter((f) => !live.some((q) => q.colleague_key === f.key));
      const sel = h("select", { "aria-label": `Colleague for ${x.day} ${x.periods_text}`, onchange: (e) => (picks[k] = e.target.value) }, open.map((f) =>
        h("option", { value: f.key, selected: picks[k] === f.key }, `${f.name} — ${f.load ? `${plural(f.load, "period")} that day` : "no classes that day"}${f.basis && f.basis !== "Free teacher" ? `, ${f.basis.toLowerCase()}` : ""}`)));
      return h("div", { class: "lv-cov" + (x.state === "agreed" ? " done" : "") },
        h("div", null, h("b", null, `${x.day}, ${fmtD(x.date)} · ${x.time}`), h("div", { class: "small muted" }, `${periodText(x.periods_text)} · ${x.label}${x.sections_text ? " · " + x.sections_text : ""}${x.rooms_text ? " · " + x.rooms_text : ""}`)),
        h("div", { class: "stack", style: "gap:6px" },
          x.state === "agreed" ? h("div", null, U.badge("Agreed", "ok", true), " ", h("b", null, yes?.colleague_name || "")) : null,
          x.state === "past" ? h("span", { class: "small muted" }, "This date is over; the HOD records who took the class.") : null,
          x.state === "nobody" ? h("span", null, U.badge("HOD will arrange", "warn", true), h("span", { class: "small muted" }, " No free colleague is left to ask.")) : null,
          x.lost ? h("div", { class: "small bad-txt" }, `${x.lost} had agreed but is not free any more.`) : null,
          live.map((q) => h("div", { class: "row small" }, U.badge("Waiting for an answer", "info", true), h("span", null, q.colleague_name),
            h("button", { class: "sm", type: "button", onclick: () => U.guarded(async () => { await U.api("POST", `/api/leave/me/cover/${q.id}/cancel`); await loadCover(); }) }, "Take back"))),
          no.length ? h("div", { class: "small muted" }, `Declined: ${no.map((q) => q.colleague_name + (q.reply ? ` (“${q.reply}”)` : "")).join(", ")}`) : null,
          ["todo", "waiting"].includes(x.state) && open.length ? h("div", { class: "row", style: "flex-wrap:nowrap" }, sel,
            U.btn(live.length ? "Ask another" : "Ask", null, () => ask([{ date: x.date, period: x.period, key: picks[k] }]), "sm")) : null));
    });
    subsBox.replaceChildren(
      h("div", { class: "row", style: "margin-bottom:8px" }, h("b", null, cov.agreed === cov.total ? (cov.total === 1 ? "A colleague has agreed" : `All ${cov.total} classes are taken care of`) : cov.ready ? "The HOD will arrange the classes that are left" : cov.agreed ? `${cov.agreed} of ${cov.total} classes agreed` : plural(cov.total, "class", "classes")),
        cov.ready && cov.agreed === cov.total ? U.badge("Done", "ok", true) : null),
      cov.ready ? null : h("p", { class: "small muted", style: "margin:0 0 8px" }, cov.required
        ? "Choose a colleague and press Ask. Only teachers who are free at that time are shown. When they accept, you can send the application."
        : "You may ask a colleague who is free at that time. The HOD arranges the rest."),
      todo.length > 1 ? h("div", { class: "row", style: "margin-bottom:8px" }, askNote, U.btn(`Ask for all ${todo.length} classes`, null, () => ask(todo.map((x) => ({ date: x.date, period: x.period, key: picks[`${x.date}|${x.period}`] }))), "sm primary"))
        : todo.length ? h("div", { class: "row", style: "margin-bottom:8px" }, askNote) : null,
      h("div", { class: "lv-subs" }, rows));
  };
  if (mode === "self") { // answers arrive while the page is open
    const tick = setInterval(() => { if (!subsBox.isConnected) return clearInterval(tick); if (!document.hidden && !subsBox.contains(document.activeElement)) loadCover(true); }, 15000);
  }
  const drawSubs = (imp, ttname) => {
    if (!imp.length) { subsBox.replaceChildren(ttname ? h("div", { class: "muted small" }, "No classes in these dates.") : null); return; }
    subsBox.replaceChildren(h("div", { class: "small muted", style: "margin-bottom:6px" }, `Your classes in these dates (from “${ttname}”). Propose a colleague who is free; the HOD confirms.`),
      h("div", { class: "lv-subs" }, imp.map((i) => {
        const k = `${i.date}|${i.period}`;
        const sel = h("select", { onchange: (e) => { if (e.target.value) subs[k] = e.target.value; else delete subs[k]; } },
          h("option", { value: "" }, "— leave to the HOD —"), i.free.map((f) => h("option", { value: f.key, selected: subs[k] === f.key }, `${f.name}${f.load ? ` (${f.load} h that day)` : " (free all day)"}`)));
        return h("div", { class: "lv-sub" }, h("div", null, h("b", null, `${i.day} ${fmtD(i.date)} · ${i.periods_text}`), h("div", { class: "small muted" }, `${i.label} · ${i.sections_text}${i.rooms_text ? " · " + i.rooms_text : ""}`)), sel);
      })));
  };
  const send = () => U.guarded(async () => {
    if (!last?.ok) return;
    const fd = new FormData();
    fd.append("data", JSON.stringify(body()));
    for (const f of files.files) fd.append("files", f);
    submit.disabled = true;
    try {
      if (existing) {
        await U.api("POST", `/api/leave/me/apps/${existing.id}/resubmit?revision=${existing.revision}`, fd, true);
        U.toast("Corrected application sent to the HOD.");
        await viewMyApp(existing.id); // the form was opened on the page of this application, so its address does not change
      } else if (mode === "office") {
        fd.append("teacher", teacherSel.value);
        const r = await U.api("POST", "/api/leave/apply", fd, true);
        U.toast("Application entered.");
        location.hash = `#/leave/app/${r.id}`;
      } else {
        const r = await U.api("POST", "/api/leave/me/apply", fd, true);
        U.toast("Leave application sent to the HOD.");
        location.hash = `#/leave/my/${r.id}`;
      }
    } catch (e) {
      submit.disabled = false;
      loadCover();
      throw e;
    }
  });
  for (const el of [tsel, from, to, reason, contact, files, teacherSel]) el.addEventListener(el.tagName === "TEXTAREA" || el.type === "text" ? "input" : "change", () => {
    if (el === from && (!to.value || to.value < from.value)) to.value = from.value;
    drawHalf();
    refresh();
  });
  M.replaceChildren(...(self ? [
    U.pageHead(existing ? "Correct and send again" : "Apply for leave", null),
    h("div", { class: "lv-apply" },
      U.card("Your leave", null, h("div", { class: "card-b stack" },
        h("label", { class: "field" }, "Leave type", tsel), hint,
        h("div", { class: "lv-2" }, h("label", { class: "field" }, "From", from), h("label", { class: "field" }, "To", to)),
        halfField, h("label", { class: "field" }, "Reason", reason), more)),
      h("div", { class: "stack" },
        U.card("Classes you will miss", null, h("div", { class: "card-b" }, subsBox)),
        U.card("Check and send", null, h("div", { class: "card-b stack" }, summary, why, h("div", { class: "row end" }, U.btn("Cancel", null, () => history.back()), submit))))),
  ] : [
    U.pageHead(existing ? "Correct & resubmit" : "Apply for leave", "Entered by the office for a faculty member (e.g. from a paper application)."),
    h("div", { class: "lv-apply" },
      U.card("Leave details", null, h("div", { class: "card-b stack" },
        h("label", { class: "field" }, "Faculty member", teacherSel),
        h("label", { class: "field" }, "Leave type", tsel, hint),
        h("div", { class: "lv-2" }, h("label", { class: "field" }, "From", from), h("label", { class: "field" }, "To", to)),
        halfField, h("label", { class: "field" }, "Reason", reason), contactField, filesField)),
      h("div", { class: "stack" },
        U.card("Classes you will miss", null, h("div", { class: "card-b" }, subsBox)),
        U.card("Before you submit", null, h("div", { class: "card-b" }, summary)),
        h("div", { class: "row end" }, U.btn("Cancel", null, () => history.back()), submit))),
  ]));
  drawHalf();
  refresh();
}

/* ------------------------------------------------------------------ office: dashboard */
const reqClass = (x) => [h("td", null, h("b", null, fmtD(x.date)), h("div", { class: "small muted" }, x.info.day || "")),
  h("td", null, x.info.periods_text || "", h("div", { class: "small muted" }, x.info.time || "")),
  h("td", null, x.label, h("div", { class: "small muted" }, [x.sections, x.info.rooms_text].filter(Boolean).join(" · ")))];
async function viewOffice() {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave");
  U.renderSide();
  U.setCrumbs([{ label: "Leave" }, { label: "Approvals & applications" }]);
  const o = await U.api("GET", "/api/leave/overview");
  const quickApprove = (a) => U.guarded(async () => {
    const r = await U.api("POST", `/api/leave/apps/${a.id}/approve`, { revision: a.revision, comment: "" });
    U.toast(r.final ? `Approved. Sanction order ${r.app.ref_no || ""} made.` : "Recommended and forwarded to the principal.");
    if (r.pdf_error) U.toast(r.pdf_error, true);
    viewOffice();
  });
  const todo = o.to_act.map((a) => h("tr", null,
    h("td", null, h("b", null, a.teacher_name), h("div", { class: "small muted" }, a.department)),
    h("td", null, `${a.type_code}`, a.paid ? null : h("div", { class: "small bad-txt" }, "without pay")), h("td", null, fmtRange(a)), h("td", { class: "num" }, n(a.days)),
    h("td", null, !a.cover_total ? h("span", { class: "small muted" }, "no classes") : U.badge(`${a.cover_set} of ${a.cover_total}`, a.cover_set === a.cover_total ? "ok" : "warn"),
      a.cover_agreed ? h("div", { class: "small muted" }, `${a.cover_agreed} agreed by colleagues`) : null),
    h("td", null, a.warnings.length ? U.badge(`${a.warnings.length} note(s)`, "warn") : U.badge("No issues", "ok")),
    h("td", null, U.fmtTime(a.created_at)),
    h("td", null, h("div", { class: "row end" }, U.btn("Open", "chevronRight", () => (location.hash = `#/leave/app/${a.id}`), "sm"), U.btn(a.stage_name === a.chain[a.chain.length - 1] ? "Approve" : "Recommend", "check", () => quickApprove(a), "sm primary")))));
  const filt = { status: "", dept: "", type: "", start: "", end: "", q: "" };
  const listBox = h("div");
  const types = await U.api("GET", "/api/leave/types");
  const loadList = async () => {
    const qs = new URLSearchParams(Object.entries(filt).filter(([, v]) => v)).toString();
    const rows = await U.api("GET", `/api/leave/apps?${qs}`);
    listBox.replaceChildren(table(["No.", "Faculty", "Leave", "Dates", "Days", "Status", "Applied", ""], rows.slice(0, 300).map((a) => h("tr", null,
      h("td", { class: "small" }, a.ref_no || `LA-${String(a.id).padStart(5, "0")}`), h("td", null, h("b", null, a.teacher_name), h("div", { class: "small muted" }, a.department)),
      h("td", null, a.type_code), h("td", null, fmtRange(a)), h("td", { class: "num" }, n(a.days)), h("td", null, status(a)), h("td", { class: "small" }, U.fmtTime(a.created_at)),
      h("td", null, U.btn("Open", "chevronRight", () => (location.hash = `#/leave/app/${a.id}`), "sm")))), "No applications match."),
    rows.length > 300 ? h("div", { class: "small muted" }, `Showing 300 of ${rows.length}. Narrow the filters or use Reports.`) : null);
  };
  const sel = (k, opts) => h("select", { onchange: (e) => { filt[k] = e.target.value; loadList(); } }, opts.map(([v, l]) => h("option", { value: v }, l)));
  const inp = (k, type, ph) => h("input", { type, placeholder: ph, onchange: (e) => { filt[k] = e.target.value; loadList(); } });
  const filters = h("div", { class: "toolbar lv-filters" },
    sel("status", [["", "All statuses"], ["pending,clarification", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["cancelled", "Cancelled"], ["withdrawn", "Withdrawn"]]),
    o.departments.length > 1 ? sel("dept", [["", "All departments"], ...(o.scope ? o.departments.filter((d) => o.scope.includes(d)) : o.departments).map((d) => [d, d])]) : null,
    sel("type", [["", "All leave types"], ...types.map((t) => [t.code, `${t.code} · ${t.name}`])]),
    inp("start", "date", "From"), inp("end", "date", "To"), inp("q", "search", "Name, reason or order no."));
  M.replaceChildren(
    U.pageHead("Leave approvals", o.scope ? `Your departments: ${o.scope.filter(Boolean).join(", ")}` : o.role === "principal" ? "Applications that need the principal's approval, and every department's leave" : "All departments",
      [canConfigure() ? U.btn("Enter an application", "plus", () => (location.hash = "#/leave/apply")) : null, U.btn("Leave calendar", "calendar", () => (location.hash = "#/leave/calendar"))]),
    o.unverified_types.length && canConfigure() ? U.callout(h("span", null, h("b", null, `${o.unverified_types.length} leave rule(s) not verified yet (${o.unverified_types.join(", ")}). `),
      "The college's own leave rules (HKE Society service rules) could not be found online, so the defaults are placeholders. Check each rule against the office circular, then press “Verify & enable”. ",
      h("a", { href: "#/leave/policy" }, "Open leave rules")), "warn", "alert") : null,
    h("div", { class: "kpis" }, kpi("check", o.to_act.length, "Waiting for you", o.to_act.length > 0), kpi("clock", o.pending_total, "Pending in all"),
      kpi("user", o.on_leave_today.length, "On leave today"), kpi("calendar", o.upcoming.length, "Approved, upcoming"), kpi("book", o.active_types, "Leave types open")),
    U.card("Waiting for your approval", o.to_act.length ? `${o.to_act.length} application(s)` : "Nothing waiting", table(["Faculty", "Leave", "Dates", "Days", "Classes covered", "Checks", "Applied", ""], todo, "No application is waiting for you.")),
    o.cover_requests.length ? U.card("Class requests between teachers", "Asked before the leave is approved", table(["Date", "Time", "Class / duty", "Teacher going on leave", "Colleague asked", "Answer"], o.cover_requests.slice(0, 200).map((x) => h("tr", null, reqClass(x),
      h("td", null, x.asker_name, x.app_id ? h("div", { class: "small" }, h("a", { href: `#/leave/app/${x.app_id}` }, "applied")) : h("div", { class: "small muted" }, "not applied yet")), h("td", null, x.colleague_name),
      h("td", null, x.status === "accepted" ? U.badge("Agreed", "ok", true) : x.status === "declined" ? U.badge("Declined", "bad", true) : U.badge("Waiting", "info", true), x.reply ? h("div", { class: "small muted" }, x.reply) : null))))) : null,
    h("div", { class: "grid2" },
      U.card("On leave today", null, table(["Faculty", "Leave", "Until"], o.on_leave_today.map((a) => h("tr", { class: "click", onclick: () => (location.hash = `#/leave/app/${a.id}`) },
        h("td", null, h("b", null, a.teacher_name), h("div", { class: "small muted" }, a.department)), h("td", null, a.type_code + (a.half ? ` (${a.half})` : "")), h("td", null, fmtD(a.end)))), "Nobody is on leave today.")),
      U.card("Approved, coming up", null, table(["Faculty", "Leave", "Dates"], o.upcoming.map((a) => h("tr", { class: "click", onclick: () => (location.hash = `#/leave/app/${a.id}`) },
        h("td", null, h("b", null, a.teacher_name)), h("td", null, a.type_code), h("td", null, fmtRange(a)))), "No approved leave ahead."))),
    U.card("All applications", "Search and filter", h("div", { class: "card-b stack" }, filters, listBox)),
  );
  loadList();
}

/* ------------------------------------------------------------------ office: one application */
function subsTable(a, editable, reload) {
  const live = Object.fromEntries((a.impact_live || a.impact || []).map((i) => [`${i.date}|${i.period}`, i]));
  const rows = a.substitutes.map((s) => {
    const i = live[`${s.date}|${s.period}`];
    let info = {};
    try { info = JSON.parse(s.info || "{}"); } catch { info = {}; }
    let cell;
    if (editable) {
      const opts = [...(i?.free || [])];
      if (s.substitute_key && !opts.some((f) => f.key.toLowerCase() === s.substitute_key.toLowerCase())) opts.unshift({ key: s.substitute_key, name: `${s.substitute_name} (no longer free)`, basis: "" });
      cell = h("select", { onchange: (e) => U.guarded(async () => { await U.api("POST", `/api/leave/apps/${a.id}/substitute`, { date: s.date, period: s.period, key: e.target.value || null }); U.toast("Class arrangement saved."); reload?.(); }) },
        h("option", { value: "" }, "— not arranged —"), opts.map((f) => h("option", { value: f.key, selected: (s.substitute_key || "").toLowerCase() === f.key.toLowerCase() },
          `${f.name}${f.basis ? ` · ${f.basis.replace("Teaches the ", "").replace("Free teacher", "free")}` : ""}${f.load !== undefined ? ` · ${f.load} period(s) that day` : ""}`)));
    } else cell = s.substitute_name || h("span", { class: "muted" }, "to be arranged");
    const how = s.status === "unfilled" ? U.badge("No free teacher", "bad", true)
      : s.substitute_key ? h("span", { class: "small" }, s.source === "agreed" ? U.badge("Agreed by the teacher", "ok", true) : s.source === "auto" ? "Automatic" : "By hand", s.locked && s.source !== "agreed" ? " · kept" : "") : null;
    return h("tr", { class: s.status === "unfilled" ? "bad-row" : "" },
      h("td", null, h("b", null, fmtD(s.date)), h("div", { class: "small muted" }, info.day || i?.day || "")),
      h("td", null, info.periods_text || i?.periods_text || `P${s.period + 1}`, h("div", { class: "small muted" }, info.time || i?.time || "")),
      h("td", null, s.kind === "exam" ? U.badge("Exam", "info") : null, " ", s.label), h("td", null, s.sections), h("td", null, info.rooms_text || i?.rooms_text || ""),
      h("td", null, cell, s.status === "confirmed" ? h("div", { class: "small ok-txt" }, "confirmed") : null),
      h("td", null, how, s.reason ? h("div", { class: "small muted" }, s.reason) : null));
  });
  return table(["Date", "Period", "Class / duty", "Section(s)", "Room", "Substitute", "How chosen"], rows, "No classes fall in these dates.");
}

function arrangementSummary(a) {
  const n = a.substitutes.length, un = a.substitutes.filter((s) => !s.substitute_key).length;
  if (!n) return null;
  return h("div", { class: "row", style: "padding:8px 12px;border-bottom:1px solid var(--line)" },
    h("b", null, `${n - un} of ${n} covered`), un ? U.badge(`${un} need a teacher`, "bad", true) : U.badge("All covered", "ok", true),
    h("span", { class: "muted small" }, a.status === "approved" ? "Teachers who are free are given the classes automatically when the leave is approved." : "These are proposals; the classes are given automatically when the leave is approved."));
}

async function viewApp(id) {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave");
  U.renderSide();
  const a = await U.api("GET", `/api/leave/apps/${id}`);
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: `${a.teacher_name} · ${a.type_code} · ${fmtRange(a)}` }]);
  const comment = h("textarea", { rows: 2, placeholder: "Remarks (required to reject or ask for clarification)", maxlength: 1000, style: "width:100%" });
  const act = (what) => U.guarded(async () => {
    if (what !== "approve" && comment.value.trim().length < 5) { U.toast("Write the reason / question in the remarks box (at least 5 characters).", true); comment.focus(); return; }
    if (what === "reject" && !(await U.confirmBox(`Reject the leave of ${a.teacher_name}? Nothing is deducted.`, "Reject", true))) return;
    const r = await U.api("POST", `/api/leave/apps/${id}/${what}`, { revision: a.revision, comment: comment.value.trim() });
    if (what === "approve") {
      U.toast(r.final ? `Approved. Sanction order ${r.app.ref_no || ""} made and the teacher notified.` : "Recommended and forwarded to the principal.");
      if (r.pdf_error) U.toast(r.pdf_error, true);
    } else U.toast(what === "reject" ? "Rejected. The teacher is notified." : "Sent back to the teacher for clarification.");
    viewApp(id);
  });
  const cancel = async () => {
    const why = await U.prompt("Cancel approved leave", "Reason for cancellation (the days go back to the balance)");
    if (!why) return;
    U.guarded(async () => { await U.api("POST", `/api/leave/apps/${id}/cancel`, { revision: a.revision, comment: why }); U.toast("Leave cancelled; days restored; order marked CANCELLED."); viewApp(id); });
  };
  const revise = async () => {
    const from = h("input", { type: "date", value: a.start }), to = h("input", { type: "date", value: a.end });
    const why = h("input", { type: "text", style: "width:100%", placeholder: "At least 5 characters" });
    const ok = await U.modal("Change the dates of this approved leave", h("div", { class: "stack" },
      h("label", { class: "field" }, "From", from), h("label", { class: "field" }, "To", to),
      h("label", { class: "field" }, "Reason (kept in the history; the balance is adjusted by the difference)", why)),
      [{ label: "Cancel", value: false }, { label: "Save", value: true, primary: true }]);
    if (ok !== true) return;
    U.guarded(async () => {
      await U.api("POST", `/api/leave/apps/${id}/revise`, { revision: a.revision, start: from.value, end: to.value, half: from.value === to.value ? a.half : "", comment: why.value.trim() });
      U.toast("Dates changed; balance adjusted; class arrangements and the order updated.");
      viewApp(id);
    });
  };
  const regen = async () => {
    const note = await U.prompt("Regenerate the sanction order", "What was corrected? (kept in the history; the old version is preserved)");
    if (!note) return;
    U.guarded(async () => { await U.api("POST", `/api/leave/apps/${id}/regenerate`, { note }); U.toast("New version of the order made."); viewApp(id); });
  };
  const allot = () => U.guarded(async () => {
    const r = await U.api("POST", `/api/leave/apps/${id}/allot`);
    const m = r.summary;
    U.toast(m.note || `${m.assigned} of ${m.slots} class(es) arranged${m.unfilled ? `; ${m.unfilled} still need a teacher` : ""}.`, !!m.unfilled);
    viewApp(id);
  });
  const acc = a.account;
  const after = acc && a.type_config?.uses_balance ? (a.status === "approved" ? acc.balance : acc.balance - a.days) : null;
  M.replaceChildren(
    U.pageHead(`${a.teacher_name} — ${a.type_name}`, `${a.designation || ""} · ${a.department || ""}${a.emp_id ? " · " + a.emp_id : ""}`, [
      ["pending", "clarification", "approved"].includes(a.status) && canConfigure() ? U.btn("Allot automatically", "wand", allot) : null,
      a.status === "approved" && isOffice() ? U.btn("Change dates", "calendar", revise) : null,
      a.status === "approved" && isOffice() ? U.btn("Cancel leave", "x", cancel, "danger") : null,
      ["approved", "cancelled"].includes(a.status) && canConfigure() ? U.btn("Regenerate order", "refresh", regen) : null], [status(a)]),
    a.can_act ? h("div", { class: "card lv-actbar" }, h("div", { class: "card-b stack" },
      h("div", { class: "row" }, h("b", null, `Your decision as ${STAGE[a.stage_name]}`), a.chain.length > 1 ? h("span", { class: "muted small" }, `Route: ${a.chain.map((s) => STAGE[s]).join(" → ")}`) : null),
      comment,
      h("div", { class: "row" }, U.btn(a.stage + 1 >= a.chain.length ? "Approve" : "Recommend & forward", "check", () => act("approve"), "primary"),
        U.btn("Ask for clarification", "info", () => act("clarify")), U.btn("Reject", "x", () => act("reject"), "danger")))) : null,
    a.warnings.length ? U.callout(h("ul", { class: "lv-plain" }, a.warnings.map((w) => h("li", null, w))), "warn", "alert") : null,
    a.overlapping.length ? U.callout(h("span", null, h("b", null, "Others away in these dates: "), a.overlapping.map((o) => `${o.teacher_name} (${o.type_code} ${fmtD(o.start)}–${fmtD(o.end)}, ${o.status})`).join("; ")), "info", "users") : null,
    h("div", { class: "grid2" },
      U.card("Application", a.ref_no ? `Order ${a.ref_no}` : `No. LA-${String(a.id).padStart(5, "0")}`, h("div", { class: "card-b" }, kv([
        ["Leave", `${a.type_name} (${a.type_code})${a.paid ? "" : " — without pay"}`], ["Dates", fmtRange(a)], ["Days", n(a.days)], ["Leave year", a.year_key],
        ["Reason", a.reason], ["Contact", a.contact || "—"], ["Applied", `${U.fmtTime(a.created_at)} by ${a.created_by}`]]))),
      U.card("Leave balance", acc ? `${a.type_code} · ${acc.year}` : null, h("div", { class: "card-b" }, acc && a.type_config?.uses_balance ? kv([
        ["Credited", n(acc.allocated + acc.carried + acc.adjusted)], ["Used", n(acc.used)], ["Pending (all)", n(acc.pending)], ["Balance", n(acc.balance)],
        [a.status === "approved" ? "Left now" : "After approval", h("b", { class: after < 0 ? "bad-txt" : "" }, n(after))]])
        : h("div", { class: "muted" }, a.type_config?.paid === false ? "Leave without pay — no balance." : "Not deducted from a balance.")))),
    U.card("Affected timetable & substitutes", a.timetable ? `From “${a.timetable}” and the exam duties` : "No approved timetable found for this teacher",
      h("div", null, arrangementSummary(a), (a.cover || []).some((x) => x.status === "declined") ? h("div", { class: "small muted", style: "padding:8px 12px" }, "Colleagues who declined: " + a.cover.filter((x) => x.status === "declined").map((x) => `${x.colleague_name} (${fmtD(x.date)}, ${x.info.periods_text || ""}${x.reply ? `: “${x.reply}”` : ""})`).join("; ")) : null, subsTable(a, ["pending", "clarification", "approved"].includes(a.status), () => viewApp(id)))),
    h("div", { class: "grid2" },
      U.card("Documents", null, h("div", { class: "card-b" }, fileRows(a.files, "/api/leave/files"))),
      U.card("Approval history", null, h("div", { class: "card-b" }, timeline(a.history)))),
  );
}

/* ------------------------------------------------------------------ office: calendar */
async function viewCalendar(month) {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave-cal");
  U.renderSide();
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: "Leave calendar" }]);
  const m = month || todayISO().slice(0, 7);
  const deps = await U.api("GET", "/api/leave/departments");
  let dept = sessionStorage.getItem("lv_dept") || "";
  const box = h("div");
  const load = async () => {
    const c = await U.api("GET", `/api/leave/calendar?month=${m}&dept=${encodeURIComponent(dept)}`);
    const cells = [];
    for (let i = 0; i < c.first_weekday; i++) cells.push(h("div", { class: "lv-cell blank" }));
    for (const d of c.days) {
      cells.push(h("div", { class: "lv-cell" + (d.off ? " off" : "") + (d.clash ? " clash" : "") + (d.date === todayISO() ? " today" : "") },
        h("div", { class: "dn" }, +d.date.slice(8), d.off ? h("span", { class: "offn" }, d.off) : null),
        d.people.slice(0, 6).map((p) => h("a", { class: "lv-chip " + p.status, href: `#/leave/app/${p.id}`, title: `${p.name} · ${p.dept} · ${p.type} (${p.status})` }, `${p.name.split(" ").slice(0, 2).join(" ")} · ${p.type}${p.half ? " ½" : ""}`)),
        d.people.length > 6 ? h("div", { class: "small muted" }, `+${d.people.length - 6} more`) : null));
    }
    const [y, mm] = m.split("-").map(Number);
    const prev = new Date(y, mm - 2, 1), next = new Date(y, mm, 1);
    box.replaceChildren(
      h("div", { class: "toolbar" }, U.btn("", "chevronLeft", () => (location.hash = `#/leave/calendar/${iso(prev).slice(0, 7)}`), "sm", { title: "Previous month" }),
        h("b", { style: "min-width:140px;text-align:center" }, `${MONTHS[mm - 1]} ${y}`), U.btn("", "chevronRight", () => (location.hash = `#/leave/calendar/${iso(next).slice(0, 7)}`), "sm", { title: "Next month" }),
        U.btn("This month", null, () => (location.hash = "#/leave/calendar"), "sm"),
        deps.length > 1 ? h("select", { onchange: (e) => { dept = e.target.value; sessionStorage.setItem("lv_dept", dept); load(); } }, h("option", { value: "" }, "All departments"), deps.map((d) => h("option", { value: d, selected: d === dept }, d))) : null,
        h("span", { class: "grow" }),
        h("span", { class: "lv-legend" }, h("span", { class: "lv-chip approved" }, "Approved"), h("span", { class: "lv-chip pending" }, "Pending"), h("span", { class: "lv-cell-key clash" }, "2+ from a department"), h("span", { class: "lv-cell-key off" }, "Holiday / off"))),
      c.blackouts.length ? U.callout(c.blackouts.map((b) => `${b.name}: ${fmtD(b.start)} – ${fmtD(b.end)} (${b.mode === "block" ? "no leave" : "HOD decides"})`).join(" · "), "warn", "alert") : null,
      h("div", { class: "lv-cal" }, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => h("div", { class: "lv-head" }, d)), cells));
  };
  M.replaceChildren(U.pageHead("Leave calendar", "Who is away, on which days, with holidays and restricted periods."), U.card(null, null, h("div", { class: "card-b" }, box)));
  await load();
}

/* ------------------------------------------------------------------ office: balances */
async function viewBalances() {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave-bal");
  U.renderSide();
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: "Leave balances" }]);
  const r = await U.api("GET", "/api/leave/balances");
  let q = "";
  const body = h("div");
  const used = {};
  for (const row of r.rows) for (const a of row.accounts) {
    used[a.code] = used[a.code] || { used: 0, credited: 0, people: 0 };
    used[a.code].used += a.used;
    if (a.uses_balance) used[a.code].credited += a.allocated + a.carried + a.adjusted;
    if (a.used) used[a.code].people++;
  }
  const maxUsed = Math.max(1, ...Object.values(used).map((x) => x.used));
  const draw = () => {
    const rows = r.rows.filter((s) => !q || `${s.name} ${s.key} ${s.department}`.toLowerCase().includes(q));
    body.replaceChildren(table(["Faculty", "Department", ...r.types.map((t) => t.code), ""], rows.map((s) => h("tr", null,
      h("td", null, h("b", null, s.name), h("div", { class: "small muted" }, `${s.designation || ""}${s.emp_id ? " · " + s.emp_id : ""}`)), h("td", { class: "small" }, s.department),
      s.accounts.map((a) => h("td", { class: "num" + (a.uses_balance && a.eligible && a.allocated + a.carried + a.adjusted > 0 && a.available <= r.low ? " bad-txt" : ""), title: a.uses_balance ? `credited ${n(a.allocated + a.carried + a.adjusted)}, used ${n(a.used)}, pending ${n(a.pending)}` : `taken ${n(a.used)}` },
        !a.eligible ? h("span", { class: "muted" }, "n/a") : a.uses_balance ? [h("b", null, n(a.available)), h("span", { class: "muted small" }, ` / ${n(a.allocated + a.carried + a.adjusted)}`)] : h("span", { class: "muted" }, n(a.used)))),
      h("td", null, U.btn("Open", "chevronRight", () => (location.hash = `#/leave/balances/${encodeURIComponent(s.key)}`), "sm")))), "No faculty found."));
  };
  draw();
  M.replaceChildren(
    U.pageHead("Leave balances", "Available / credited for the current leave year of each type. Red = at or below the low-balance limit."),
    r.types.length ? null : U.callout("No leave type is enabled yet. Verify the leave rules first.", "warn", "alert"),
    U.card("Leave utilisation", "This leave year, across your departments", h("div", { class: "card-b lv-bars" }, r.types.map((t) => {
      const u = used[t.code] || { used: 0, credited: 0, people: 0 };
      return h("div", { class: "lv-bar" }, h("span", { class: "k" }, h("b", null, t.code), ` ${t.name}`), h("span", { class: "track" }, h("span", { class: "fill", style: `width:${(u.used / maxUsed) * 100}%` })),
        h("span", { class: "v" }, `${n(u.used)} day(s) · ${u.people} faculty${t.uses_balance && u.credited ? ` · ${Math.round((u.used / u.credited) * 100)}% of credit` : ""}`));
    }))),
    U.card("Faculty leave accounts", `${r.rows.length} faculty`, h("div", { class: "card-b stack" }, h("input", { type: "search", placeholder: "Search faculty", oninput: (e) => { q = e.target.value.toLowerCase(); draw(); } }), body)),
  );
}

async function viewBalanceOne(key) {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave-bal");
  U.renderSide();
  const r = await U.api("GET", `/api/leave/balances/${encodeURIComponent(key)}`);
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: "Leave balances", href: "#/leave/balances" }, { label: r.staff.name }]);
  const tsel = h("select", null, r.accounts.filter((a) => a.uses_balance && a.eligible && !a.next).map((a) => h("option", { value: a.code }, `${a.code} · ${a.name} (${a.year})`)));
  const days = h("input", { type: "number", step: "0.5", placeholder: "+2 or -1.5" });
  const reason = h("input", { type: "text", placeholder: "Reason (kept in the audit log)", maxlength: 300 });
  const adjust = () => U.guarded(async () => {
    const d = parseFloat(days.value);
    if (!d) return U.toast("Enter the number of days (negative to deduct).", true);
    if (!(await U.confirmBox(`${d > 0 ? "Add" : "Deduct"} ${Math.abs(d)} day(s) of ${tsel.value} for ${r.staff.name}? Reason: ${reason.value}`, "Save adjustment"))) return;
    await U.api("POST", `/api/leave/balances/${encodeURIComponent(key)}/adjust`, { type_code: tsel.value, days: d, reason: reason.value });
    U.toast("Balance adjusted.");
    viewBalanceOne(key);
  });
  const KIND = { credit: "Credit", accrual: "Monthly credit", carry: "Carried forward", carry_out: "Carried out", debit: "Leave taken", reversal: "Leave cancelled", adjust: "Manual adjustment", lapse: "Lapsed", recount: "Calendar change", revise: "Dates changed" };
  M.replaceChildren(
    U.pageHead(r.staff.name, `${r.staff.designation || ""} · ${r.staff.department}${r.staff.emp_id ? " · " + r.staff.emp_id : ""} · ${r.staff.cadre}`,
      [U.btn("Leave history (PDF)", "file", () => U.download(`/api/leave/reports/individual?teacher=${encodeURIComponent(key)}&start=2000-01-01&end=2100-12-31&format=pdf`))]),
    U.card("Leave accounts", "Current leave year of each type", h("div", { class: "card-b" }, balanceCards(r.accounts.filter((a) => a.eligible)))),
    canConfigure() ? U.card("Manual adjustment", "For opening balances, comp-off credits and corrections. A reason is required; every change is logged.", h("div", { class: "card-b row" },
      h("label", { class: "field" }, "Leave", tsel), h("label", { class: "field" }, "Days (+ / −)", days), h("label", { class: "field grow" }, "Reason", reason), U.btn("Save", "check", adjust, "primary"))) : null,
    U.card("Applications", null, table(["No.", "Leave", "Dates", "Days", "Status"], r.apps.map((a) => h("tr", { class: "click", onclick: () => (location.hash = `#/leave/app/${a.id}`) },
      h("td", { class: "small" }, a.ref_no || `LA-${String(a.id).padStart(5, "0")}`), h("td", null, a.type_code), h("td", null, fmtRange(a)), h("td", { class: "num" }, n(a.days)), h("td", null, status(a)))), "No applications.")),
    U.card("Ledger", "Every credit and debit", table(["When", "Leave", "Year", "Entry", "Days", "Reason", "By"], r.ledger.map((x) => h("tr", null,
      h("td", { class: "small" }, U.fmtTime(x.ts)), h("td", null, x.type_code), h("td", { class: "small" }, x.year_key), h("td", null, KIND[x.kind] || x.kind),
      h("td", { class: "num " + (x.days < 0 ? "bad-txt" : "ok-txt") }, (x.days > 0 ? "+" : "") + n(x.days)), h("td", { class: "small" }, x.reason), h("td", { class: "small" }, x.actor || "system"))), "No entries yet.")),
  );
}

/* ------------------------------------------------------------------ office: reports */
async function viewReports() {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave-rep");
  U.renderSide();
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: "Reports" }]);
  const [deps, staff, types] = await Promise.all([U.api("GET", "/api/leave/departments"), U.api("GET", "/api/leave/staff"), U.api("GET", "/api/leave/types")]);
  const y = new Date().getFullYear();
  const f = { kind: "applications", dept: "", teacher: "", type: "", start: `${y}-01-01`, end: `${y}-12-31`, status: "" };
  const KINDS = [["applications", "All applications"], ["individual", "Individual leave history"], ["department", "Department-wise utilisation"], ["type", "Leave type-wise utilisation"],
    ["monthly", "Monthly report"], ["annual", "Annual report (faculty × leave)"], ["pending", "Pending applications"], ["rejected", "Rejected applications"], ["lwp", "Leave without pay"], ["low_balance", "Low remaining balance"],
    ["arrangements", "Class arrangements (who covered whom)"], ["substitutes", "Substitution duty by teacher"]];
  const out = h("div");
  const qs = (fmt) => new URLSearchParams({ ...Object.fromEntries(Object.entries(f).filter(([k, v]) => v && k !== "kind")), format: fmt }).toString();
  const run = () => U.guarded(async () => {
    const r = await U.api("GET", `/api/leave/reports/${f.kind}?${qs("json")}`);
    out.replaceChildren(h("div", { class: "row", style: "justify-content:space-between;margin-bottom:8px" }, h("div", null, h("b", null, r.title), h("div", { class: "small muted" }, r.subtitle)),
      h("div", { class: "row" }, U.btn("Excel", "sheet", () => U.download(`/api/leave/reports/${f.kind}?${qs("xlsx")}`), "sm"), U.btn("PDF", "file", () => U.download(`/api/leave/reports/${f.kind}?${qs("pdf")}`), "sm"))),
    table(r.columns, r.rows.map((row) => h("tr", null, row.map((v) => h("td", { class: typeof v === "number" ? "num" : "" }, typeof v === "number" ? n(v) : v)))), "No records for these filters."));
  });
  const fld = (label, el) => h("label", { class: "field" }, label, el);
  const set = (k) => (e) => { f[k] = e.target.value; };
  M.replaceChildren(
    U.pageHead("Leave reports", "Filter, view, then export to Excel or PDF."),
    U.card(null, null, h("div", { class: "card-b lv-repf" },
      fld("Report", h("select", { onchange: set("kind") }, KINDS.map(([k, l]) => h("option", { value: k }, l)))),
      fld("Department", h("select", { onchange: set("dept") }, h("option", { value: "" }, "All"), deps.map((d) => h("option", { value: d }, d)))),
      fld("Faculty", h("select", { onchange: set("teacher") }, h("option", { value: "" }, "All"), staff.sort((a, b) => a.name.localeCompare(b.name)).map((s) => h("option", { value: s.key }, s.name)))),
      fld("Leave type", h("select", { onchange: set("type") }, h("option", { value: "" }, "All"), types.map((t) => h("option", { value: t.code }, `${t.code} · ${t.name}`)))),
      fld("Status", h("select", { onchange: set("status") }, [["", "Any"], ["approved", "Approved"], ["pending,clarification", "Pending"], ["rejected", "Rejected"], ["cancelled", "Cancelled"], ["withdrawn", "Withdrawn"]].map(([v, l]) => h("option", { value: v }, l)))),
      fld("From", h("input", { type: "date", value: f.start, onchange: set("start") })), fld("To", h("input", { type: "date", value: f.end, onchange: set("end") })),
      h("div", { style: "align-self:end" }, U.btn("Show report", "chart", run, "primary")))),
    U.card(null, null, h("div", { class: "card-b" }, out)),
  );
  run();
}

/* ------------------------------------------------------------------ office: policy */
async function viewPolicy(tab) {
  const M = U.main; // this page\'s own handle (see guardMain)
  U.setNav("leave-pol");
  U.renderSide();
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: "Leave rules, holidays & letterhead" }]);
  const tabs = [["types", "Leave types & rules"], ["holidays", "Holidays"], ["blackouts", "Restricted periods"], ["settings", "Working days & letterhead"], ["mail", "E-mail"]];
  const body = h("div");
  M.replaceChildren(
    U.pageHead("Leave rules", "Every rule is configurable. Changes are written to the activity log."),
    h("div", { class: "seg", style: "margin-bottom:12px" }, tabs.map(([k, l]) => h("button", { class: k === tab ? "on" : "", onclick: () => (location.hash = `#/leave/policy/${k}`) }, l))),
    body);
  if (tab === "holidays") return policyHolidays(body);
  if (tab === "blackouts") return policyBlackouts(body);
  if (tab === "settings") return policySettings(body);
  if (tab === "mail") return policyMail(body);
  return policyTypes(body);
}

const ACCRUAL = { yearly: "Credited yearly", monthly: "Credited monthly (1/12)", manual: "Manual credit only", none: "No balance" };
const COUNT = { working: "Working days only", sandwich: "Holidays between leave days count", calendar: "All calendar days" };

async function policyTypes(body) {
  const types = await U.api("GET", "/api/leave/types");
  const act = (t, what) => U.guarded(async () => {
    if (what === "verify" && !(await U.confirmBox(`Confirm that the ${t.name} rule matches the college's service rules / office circular. Teachers can then apply for it.`, "Verify & enable"))) return;
    await U.api("POST", `/api/leave/types/${t.code}/${what}`);
    U.toast("Saved.");
    policyTypes(body);
  });
  body.replaceChildren(
    U.callout(h("div", null, h("b", null, "Research result: "), "the leave rules of PDA College of Engineering / HKE Society are not published online (5 Dec 2026). The rules below are ",
      h("b", null, "placeholders"), " based on common practice, not the college's verified policy, and Karnataka government (KCSR) entitlements are not applied automatically. ",
      "Edit each rule to match the office circular, then press “Verify & enable”. Editing a verified rule disables it until it is verified again."), "warn", "alert"),
    U.card("Leave types", `${types.filter((t) => t.active).length} of ${types.length} open for applications`, table(["Code", "Leave", "Rule", "Approval", "Status", ""], types.map((t) => {
      const c = t.config;
      return h("tr", null, h("td", null, h("b", null, t.code)), h("td", null, h("b", null, t.name), h("div", { class: "small muted" }, t.description)),
        h("td", { class: "small" }, c.uses_balance ? `${c.annual ? c.annual + " day(s)/yr · " : ""}${ACCRUAL[c.accrual]}` : "Not deducted", h("br"),
          `${COUNT[c.count]}${c.max_at_a_time ? ` · max ${c.max_at_a_time} at a time` : ""}${c.half_day ? " · half day" : ""}${c.carry_forward ? ` · carry ≤ ${c.max_carry_forward}` : ""}${c.paid ? "" : " · unpaid"}`),
        h("td", { class: "small" }, c.chain.map((s) => STAGE[s]).join(" → ")),
        h("td", null, t.verified ? U.badge("Verified", "ok") : U.badge("Unverified", "warn"), " ", t.active ? U.badge("Open", "info") : U.badge("Closed", "neutral"),
          t.verified_by ? h("div", { class: "small muted" }, `by ${t.verified_by}, ${U.fmtTime(t.verified_at)}`) : null),
        h("td", null, h("div", { class: "row end" }, U.btn("Edit", "settings", () => editType(t, () => policyTypes(body)), "sm"),
          !t.verified ? U.btn("Verify & enable", "check", () => act(t, "verify"), "sm primary") : t.active ? U.btn("Close", "lock", () => act(t, "disable"), "sm") : U.btn("Open", "unlock", () => act(t, "enable"), "sm"))));
    }), "No leave types."), U.btn("New leave type", "plus", () => editType(null, () => policyTypes(body)), "sm")),
  );
}

async function editType(t, done) {
  const c = t ? { ...t.config } : { annual: 0, accrual: "yearly", year_basis: "calendar", count: "working", max_at_a_time: null, min_notice_days: 0, backdate_days: 0, carry_forward: false,
    max_carry_forward: 0, max_accumulation: null, encashable: false, half_day: false, doc_after_days: null, doc_label: "", paid: true, uses_balance: true, allow_negative: false, cadres: [], chain: ["hod"], source: "" };
  const v = { code: t?.code || "", name: t?.name || "", description: t?.description || "", sort: t?.sort || 50 };
  const txt = (o, k, ph = "") => h("input", { type: "text", value: o[k] ?? "", placeholder: ph, oninput: (e) => (o[k] = e.target.value) });
  const num = (k, opt = false, step = "0.5") => h("input", { type: "number", step, value: c[k] ?? "", placeholder: opt ? "no limit" : "", oninput: (e) => (c[k] = e.target.value === "" ? (opt ? null : 0) : +e.target.value) });
  const chk = (k, label) => h("label", { class: "row small" }, h("input", { type: "checkbox", checked: c[k], onchange: (e) => (c[k] = e.target.checked) }), label);
  const sel = (k, opts) => h("select", { onchange: (e) => (c[k] = e.target.value) }, Object.entries(opts).map(([a, b]) => h("option", { value: a, selected: c[k] === a }, b)));
  const f = (l, el, hint) => h("label", { class: "field" }, l, el, hint ? h("small", null, hint) : null);
  const chain = h("div", { class: "row" }, ["hod", "principal"].map((s) => h("label", { class: "row small" }, h("input", { type: "checkbox", checked: c.chain.includes(s), onchange: (e) => {
    c.chain = ["hod", "principal"].filter((x) => (x === s ? e.target.checked : c.chain.includes(x)));
  } }), STAGE[s])));
  const cadres = h("input", { type: "text", value: c.cadres.join(", "), placeholder: "empty = everyone", oninput: (e) => (c.cadres = e.target.value.split(",").map((x) => x.trim()).filter(Boolean)) });
  const docAfter = h("input", { type: "number", step: "0.5", value: c.doc_after_days ?? "", placeholder: "never", oninput: (e) => (c.doc_after_days = e.target.value === "" ? null : +e.target.value) });
  const content = h("div", { class: "lv-typeform" },
    h("div", { class: "lv-3" }, f("Code", t ? h("input", { type: "text", value: v.code, disabled: true }) : txt(v, "code", "e.g. CL")), f("Name", txt(v, "name")), f("Order in lists", h("input", { type: "number", value: v.sort, oninput: (e) => (v.sort = +e.target.value) }))),
    f("Description", txt(v, "description")),
    h("h4", null, "Entitlement"),
    h("div", { class: "lv-3" }, f("Days per leave year", num("annual")), f("Credit", sel("accrual", ACCRUAL)), f("Leave year", sel("year_basis", { calendar: "Calendar (Jan–Dec)", academic: "Academic year", financial: "Financial (Apr–Mar)" }))),
    h("div", { class: "lv-3" }, f("Carry forward up to", num("max_carry_forward"), "used only when carry forward is ticked"), f("Maximum accumulation", num("max_accumulation", true)), f("Applicable categories (cadres)", cadres, "comma separated")),
    h("div", { class: "row" }, chk("uses_balance", "Deducted from a balance"), chk("carry_forward", "Carry forward"), chk("encashable", "Encashable"), chk("paid", "Paid leave"), chk("allow_negative", "Allow negative balance")),
    h("h4", null, "Application rules"),
    h("div", { class: "lv-3" }, f("Counting of days", sel("count", COUNT)), f("Maximum at a time", num("max_at_a_time", true)), f("Notice needed (days)", num("min_notice_days", false, "1"))),
    h("div", { class: "lv-3" }, f("May apply late by (days)", num("backdate_days", false, "1"), "e.g. medical leave"), f("Document needed when days exceed", docAfter, "0 = always; blank = never"), f("Document description", txt(c, "doc_label", "e.g. Medical certificate"))),
    h("div", { class: "row" }, chk("half_day", "Half day allowed")),
    h("h4", null, "Approval"), chain,
    f("Source of this rule", txt(c, "source", "e.g. HKE Society service rules, rule 12 / circular no. ... dated ..."), "Write where the rule comes from when you verify it."),
  );
  const ok = await U.modal(t ? `Edit ${t.name}` : "New leave type", content, [{ label: "Cancel", value: null }, { label: "Save", value: "ok", primary: true }], true);
  if (ok !== "ok") return;
  U.guarded(async () => {
    if (!c.chain.length) c.chain = ["hod"];
    if (t) await U.api("PUT", `/api/leave/types/${t.code}`, { ...v, config: c, revision: t.revision });
    else await U.api("POST", "/api/leave/types", { ...v, config: c });
    U.toast(t ? "Saved. Verify the rule again to open it." : "Leave type created (closed until verified).");
    done();
  });
}

async function policyHolidays(body) {
  const y = new Date().getFullYear();
  const list = await U.api("GET", "/api/leave/holidays");
  const d = h("input", { type: "date" });
  const nm = h("input", { type: "text", placeholder: "e.g. Kannada Rajyotsava" });
  const bulk = h("textarea", { rows: 5, placeholder: "One per line, e.g.\n2027-01-26 Republic Day\n15-08-2027, Independence Day" });
  const reload = () => policyHolidays(body);
  body.replaceChildren(h("div", { class: "grid2" },
    U.card("Add holidays", "Holidays are never counted as working days", h("div", { class: "card-b stack" },
      h("div", { class: "row" }, h("label", { class: "field" }, "Date", d), h("label", { class: "field grow" }, "Name", nm),
        U.btn("Add", "plus", () => U.guarded(async () => { await U.api("POST", "/api/leave/holidays", { date: d.value, name: nm.value }); U.toast("Holiday saved."); reload(); }), "primary")),
      h("label", { class: "field" }, "Paste the holiday list", bulk),
      h("div", null, U.btn("Add all", "upload", () => U.guarded(async () => { const r = await U.api("POST", "/api/leave/holidays/bulk", { text: bulk.value }); U.toast(`${r.added} holiday(s) saved.`); if (r.bad.length) U.toast(`Not understood: ${r.bad.join(" | ")}`, true); reload(); }))))),
    U.card("Holiday list", `${list.filter((x) => x.date.startsWith(String(y))).length} in ${y}`, table(["Date", "Day", "Holiday", ""], list.map((x) => h("tr", { class: x.date < todayISO() ? "muted" : "" },
      h("td", null, fmtD(x.date)), h("td", null, new Date(x.date + "T00:00").toLocaleDateString("en-IN", { weekday: "short" })), h("td", null, x.name),
      h("td", null, U.btn("", "trash", () => U.guarded(async () => { await U.api("DELETE", `/api/leave/holidays/${x.id}`); reload(); }), "sm danger", { title: "Delete" })))), "No holidays entered."))));
}

async function policyBlackouts(body) {
  const [list, types] = await Promise.all([U.api("GET", "/api/leave/blackouts"), U.api("GET", "/api/leave/types")]);
  const a = h("input", { type: "date" }), b = h("input", { type: "date" });
  const nm = h("input", { type: "text", placeholder: "e.g. SEE examinations" });
  const mode = h("select", null, h("option", { value: "warn" }, "Warn — HOD decides"), h("option", { value: "block" }, "Block — no applications"));
  const chosen = new Set();
  const tbox = h("div", { class: "row" }, types.map((t) => h("label", { class: "row small" }, h("input", { type: "checkbox", onchange: (e) => (e.target.checked ? chosen.add(t.code) : chosen.delete(t.code)) }), t.code)));
  const reload = () => policyBlackouts(body);
  body.replaceChildren(
    U.card("Add a restricted period", "Examinations, admissions, NAAC/NBA visits… Leave in these dates is blocked or flagged for the HOD.", h("div", { class: "card-b stack" },
      h("div", { class: "row" }, h("label", { class: "field" }, "From", a), h("label", { class: "field" }, "To", b), h("label", { class: "field grow" }, "Name", nm), h("label", { class: "field" }, "Mode", mode)),
      h("div", { class: "field" }, h("span", { class: "small", style: "font-weight:600" }, "Applies to (none ticked = every leave type)"), tbox),
      h("div", null, U.btn("Add", "plus", () => U.guarded(async () => { await U.api("POST", "/api/leave/blackouts", { start: a.value, end: b.value || a.value, name: nm.value, mode: mode.value, types: [...chosen] }); U.toast("Saved."); reload(); }), "primary")))),
    U.card("Restricted periods", null, table(["From", "To", "Name", "Mode", "Leave types", ""], list.map((x) => h("tr", null, h("td", null, fmtD(x.start)), h("td", null, fmtD(x.end)), h("td", null, x.name),
      h("td", null, x.mode === "block" ? U.badge("Blocked", "bad") : U.badge("Warn", "warn")), h("td", { class: "small" }, x.types.length ? x.types.join(", ") : "All"),
      h("td", null, U.btn("", "trash", () => U.guarded(async () => { await U.api("DELETE", `/api/leave/blackouts/${x.id}`); reload(); }), "sm danger", { title: "Delete" })))), "None.")));
}

async function policySettings(body) {
  const s = await U.api("GET", "/api/leave/settings");
  const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const lh = s.letterhead;
  const t = (o, k) => h("input", { type: "text", value: o[k] || "", oninput: (e) => (o[k] = e.target.value) });
  s.restricted_holidays = s.restricted_holidays || [];
  const rhBox = h("div", { class: "stack" });
  const rhDate = h("input", { type: "date" }), rhName = h("input", { type: "text", maxlength: 80, placeholder: "Name of the holiday", class: "grow" });
  const drawRh = () => rhBox.replaceChildren(s.restricted_holidays.length ? table(["Date", "Holiday", ""], [...s.restricted_holidays].sort((a, b) => (a.date < b.date ? -1 : 1)).map((x) => h("tr", null, h("td", null, fmtD(x.date)), h("td", null, x.name),
    h("td", null, h("div", { class: "row end" }, U.btn("Remove", null, () => { s.restricted_holidays = s.restricted_holidays.filter((y) => y !== x); drawRh(); }, "sm")))))) : h("div", { class: "muted small" }, "No list entered: a Restricted Holiday may be taken on any working day."));
  drawRh();
  body.replaceChildren(h("div", { class: "grid2" },
    U.card("Applying for leave", "What a teacher must do first", h("div", { class: "card-b stack" },
      h("label", { class: "row" }, h("input", { type: "checkbox", checked: s.cover_consent, onchange: (e) => (s.cover_consent = e.target.checked) }), "A colleague must agree to take each class before a teacher can apply"),
      h("div", { class: "small muted" }, "The teacher sees the classes that would be missed and asks free colleagues. If nobody is free, or everybody has declined, the class goes to the HOD. For an emergency the office can enter the application (Leave > Enter an application) without asking colleagues."))),
    U.card("Restricted holidays (RH)", "The days on which RH may be taken", h("div", { class: "card-b stack" }, rhBox, h("div", { class: "row" }, rhDate, rhName, U.btn("Add", "plus", () => {
      if (!rhDate.value || !rhName.value.trim()) return U.toast("Give the date and the name.", true);
      s.restricted_holidays = [...s.restricted_holidays.filter((x) => x.date !== rhDate.value), { date: rhDate.value, name: rhName.value.trim() }];
      rhName.value = "";
      drawRh();
    })), h("div", { class: "small muted" }, "Press “Save settings” below when the list is complete."))),
    U.card("Working days", "Used to count leave days", h("div", { class: "card-b stack" },
      h("div", { class: "field" }, h("span", { class: "small", style: "font-weight:600" }, "Weekly off"), h("div", { class: "row" }, DAYS.map((d, i) => h("label", { class: "row small" },
        h("input", { type: "checkbox", checked: s.weekly_offs.includes(i), onchange: (e) => { s.weekly_offs = e.target.checked ? [...s.weekly_offs, i] : s.weekly_offs.filter((x) => x !== i); } }), d)))),
      h("div", { class: "field" }, h("span", { class: "small", style: "font-weight:600" }, "Saturdays that are off (e.g. 2nd and 4th)"), h("div", { class: "row" }, [1, 2, 3, 4, 5].map((i) => h("label", { class: "row small" },
        h("input", { type: "checkbox", checked: s.off_saturdays.includes(i), onchange: (e) => { s.off_saturdays = e.target.checked ? [...s.off_saturdays, i] : s.off_saturdays.filter((x) => x !== i); } }), `${i}${["st", "nd", "rd", "th", "th"][i - 1]}`)))),
      h("label", { class: "field" }, "Academic leave year starts in", h("select", { onchange: (e) => (s.academic_start_month = +e.target.value) }, MONTHS.map((m, i) => h("option", { value: i + 1, selected: s.academic_start_month === i + 1 }, m)))),
      h("label", { class: "field" }, "Low-balance warning at (days)", h("input", { type: "number", step: "0.5", value: s.low_balance, oninput: (e) => (s.low_balance = +e.target.value) })))),
    U.card("Sanction order letterhead", "Printed on every leave sanction order", h("div", { class: "card-b stack" },
      h("label", { class: "field" }, "Society", t(lh, "society")), h("label", { class: "field" }, "Institution", t(lh, "institution")), h("label", { class: "field" }, "Affiliation", t(lh, "affiliation")),
      h("label", { class: "field" }, "Address", t(lh, "address")), h("label", { class: "field" }, "Website / phone", t(lh, "contact")),
      h("div", { class: "lv-3" }, h("label", { class: "field" }, "Reference number prefix", t(lh, "ref_prefix")), h("label", { class: "field" }, "HOD title", t(lh, "hod_title")), h("label", { class: "field" }, "Principal title", t(lh, "principal_title")))))),
  h("div", { class: "row end", style: "margin-top:10px" }, U.btn("Save settings", "check", () => U.guarded(async () => { await U.api("PUT", "/api/leave/settings", s); U.toast("Leave settings saved."); }), "primary")));
}

/* ------------------------------------------------------------------ users page: HOD departments */
export function hodDepartmentsCell(u, reload) {
  if (u.role !== "admin" || U.me().role !== "superadmin") return null;
  let deps = [];
  try { deps = JSON.parse(u.departments || "[]"); } catch { deps = []; }
  return h("div", { class: "small" }, h("span", { class: "muted" }, `Leave approvals: ${deps.length ? deps.join(", ") : "all departments"} `),
    h("a", { href: "#", onclick: async (e) => {
      e.preventDefault();
      const all = await U.api("GET", "/api/leave/departments");
      const chosen = new Set(deps);
      const ok = await U.modal(`Departments of ${u.username}`, h("div", { class: "stack" }, h("p", { class: "muted", style: "margin:0" }, "This HOD sees and approves leave of these departments only. None ticked = all departments."),
        all.map((d) => h("label", { class: "row" }, h("input", { type: "checkbox", checked: chosen.has(d), onchange: (ev) => (ev.target.checked ? chosen.add(d) : chosen.delete(d)) }), d))),
      [{ label: "Cancel", value: null }, { label: "Save", value: "ok", primary: true }]);
      if (ok === "ok") U.guarded(async () => { await U.api("PUT", `/api/users/${u.id}/departments`, { departments: [...chosen] }); U.toast("Saved."); reload(); });
    } }, "change"));
}


/* ------------------------------------------------------------------ office: class arrangements of a day */
async function viewArrangements(date) {
  const M = U.main; // this page's own handle (see guardMain)
  U.setNav("leave-arr");
  U.renderSide();
  const day = /^\d{4}-\d{2}-\d{2}$/.test(date || "") ? date : todayISO();
  U.setCrumbs([{ label: "Leave", href: "#/leave" }, { label: "Class arrangements" }]);
  const r = await U.api("GET", `/api/leave/arrangements?date=${day}`);
  const go = (delta) => { const d = new Date(day + "T00:00:00"); d.setDate(d.getDate() + delta); location.hash = `#/leave/arrangements/${iso(d)}`; };
  const rows = r.rows.map((x) => h("tr", { class: x.substitute_key ? "" : "bad-row" },
    h("td", null, x.info.periods_text || "", h("div", { class: "small muted" }, x.info.time || "")),
    h("td", null, x.kind === "exam" ? U.badge("Exam", "info") : null, " ", x.label), h("td", null, x.sections), h("td", null, x.info.rooms_text || ""),
    h("td", null, h("a", { href: `#/leave/app/${x.app_no}` }, x.absent_name), h("div", { class: "small muted" }, x.type_code)),
    h("td", null, x.substitute_name ? h("b", null, x.substitute_name) : U.badge("Not arranged", "bad", true)),
    h("td", { class: "print-sign" }, "")));
  M.replaceChildren(
    h("div", { class: "print-head" }, h("img", { src: "/static/brand/pda-emblem.png", alt: "" }), h("div", { class: "ph" }, h("div", { class: "ph1" }, r.institution || ""),
      h("div", { class: "ph2" }, "Class arrangement for teachers on leave"), h("div", { class: "ph3" }, `${r.weekday}, ${fmtD(day)}`))),
    U.pageHead("Class arrangements", `${r.weekday}, ${fmtD(day)}`, [U.btn("", "chevronLeft", () => go(-1), "sm", { title: "Previous day" }), U.btn("Today", null, () => (location.hash = "#/leave/arrangements"), "sm"),
      U.btn("", "chevronRight", () => go(1), "sm", { title: "Next day" }), h("input", { type: "date", value: day, onchange: (e) => e.target.value && (location.hash = `#/leave/arrangements/${e.target.value}`) }),
      U.btn("Print slip", "printer", () => window.print(), "primary")]),
    r.unfilled ? U.callout(`${r.unfilled} class(es) have no substitute. Open the leave application and choose a teacher, or press “Allot automatically”.`, "warn", "alert") : null,
    U.card("On leave today", null, h("div", { class: "card-b row" }, r.on_leave.length ? r.on_leave.map((x) => h("span", { class: "chip" }, `${x.teacher_name} · ${x.type_code}${x.half ? " " + x.half : ""}`)) : h("span", { class: "muted" }, "Nobody is on approved leave."))),
    U.card("Who takes which class", null, table(["Period", "Class / duty", "Section(s)", "Room", "Absent teacher", "Substitute", "Signature"], rows, "No classes need a substitute on this day.")),
    h("div", { class: "sigs print-only" }, h("div", null, h("div", { class: "line" }), "Time Table Coordinator"), h("div", null, h("div", { class: "line" }), "HOD")),
  );
}

/* ------------------------------------------------------------------ office: e-mail settings */
async function policyMail(body) {
  const r = await U.api("GET", "/api/leave/mail");
  const s = { ...r.settings, password: "" };
  const t = (k, ph = "") => h("input", { type: "text", value: s[k] ?? "", placeholder: ph, oninput: (e) => (s[k] = e.target.value) });
  const to = h("input", { type: "email", placeholder: "your address, for a test mail" });
  const save = () => U.guarded(async () => {
    const { has_password, configured, ...cfg } = s;
    await U.api("PUT", "/api/leave/mail", { ...cfg, port: +cfg.port || 587 });
    U.toast("Mail settings saved.");
    policyMail(body);
  });
  const test = () => U.guarded(async () => {
    const x = await U.api("POST", "/api/leave/mail/test", { to: to.value.trim() });
    U.toast(x.message, !x.ok);
    policyMail(body);
  });
  const mine = U.me().username;
  const acct = r.accounts.map((a) => h("tr", null, h("td", null, h("b", null, a.username)), h("td", null, a.role === "admin" ? "HOD" : a.role === "principal" ? "Principal" : "Super admin"),
    h("td", null, a.email || h("span", { class: "muted" }, "no address — no mail")),
    h("td", null, a.username === mine || U.me().role === "superadmin" ? U.btn("Set address", null, async () => {
      const v = await U.prompt("E-mail address", `Address of ${a.username} (leave applications are sent here)`, a.email || "");
      if (v !== null && v !== undefined) U.guarded(async () => { await U.api("PUT", `/api/users/${a.id}/email`, { email: v.trim() }); U.toast("Saved."); policyMail(body); });
    }, "sm") : null)));
  const dg = await U.api("GET", "/api/digest");
  const dgOn = h("input", { type: "checkbox", checked: dg.on }), dgAt = h("input", { type: "time", value: dg.time, min: "04:00", max: "11:59" });
  const morning = U.card("Morning e-mail", "One mail a day with everything that waits for a person; nobody gets a mail when nothing waits", h("div", { class: "card-b row" },
    h("label", { class: "row small" }, dgOn, "Send it on working days at"), dgAt,
    U.btn("Save", "check", () => U.guarded(async () => { await U.api("PUT", "/api/digest", { on: dgOn.checked, time: dgAt.value }); U.toast("Saved."); }), "primary"),
    U.btn("Send me mine now", null, () => U.guarded(async () => { const x = await U.api("POST", "/api/digest/me"); U.toast(x.sent ? "It is on its way to your address." : "Nothing is waiting for you, so there is no mail."); })),
    h("span", { class: "muted small" }, !dg.mail ? "Works when mail is switched on below." : dg.last ? `Last done on ${fmtD(dg.last)}.` : "Not done yet.")));
  const ST = { sent: "ok", failed: "bad", queued: "warn", "not configured": "neutral" };
  body.replaceChildren(
    U.callout(r.settings.configured ? "Mail is on. Leave applications go to the HOD, decisions to teachers, class arrangements to substitutes." : "Mail is off. Everything works inside the system; switch it on to also send e-mail.", r.settings.configured ? "ok" : "info", "info"),
    morning,
    h("div", { class: "grid2" },
      U.card("Outgoing mail (SMTP)", "For Gmail: smtp.gmail.com, port 587, STARTTLS, the Gmail address as user name and a 16-letter App Password", h("div", { class: "card-b stack" },
        h("label", { class: "row small" }, h("input", { type: "checkbox", checked: s.enabled, onchange: (e) => (s.enabled = e.target.checked) }), "Send e-mail"),
        h("div", { class: "lv-3" }, h("label", { class: "field" }, "Server", t("host", "smtp.gmail.com")), h("label", { class: "field" }, "Port", t("port", "587")),
          h("label", { class: "field" }, "Security", h("select", { onchange: (e) => (s.security = e.target.value) }, [["starttls", "STARTTLS (587)"], ["ssl", "SSL (465)"], ["none", "None"]].map(([v, l]) => h("option", { value: v, selected: s.security === v }, l))))),
        h("label", { class: "field" }, "User name (the Gmail address)", t("username")),
        h("label", { class: "field" }, r.settings.has_password ? "Password (saved; type only to change it)" : "Password / App Password", h("input", { type: "password", autocomplete: "new-password", oninput: (e) => (s.password = e.target.value) })),
        h("label", { class: "field" }, "Send from (when different from the user name)", t("sender")), h("label", { class: "field" }, "Sender name", t("sender_name")),
        h("label", { class: "field" }, "Address of this website (used in the Approve / Reject links)", t("public_url", "https://your-site.example")),
        h("div", { class: "muted small" }, "The password is kept on the server only, outside the database and the cloud backup."),
        h("div", { class: "row" }, U.btn("Save", "check", save, "primary"), to, U.btn("Send test mail", "share", test)))),
      U.card("Who receives leave mail", "HOD and principal need an address; teachers set theirs on Take a leave, or the Faculty page", table(["Account", "Role", "E-mail", ""], acct, "No accounts."))),
    U.card("Recent mail", "Every attempt is listed, also when mail is off or fails", table(["Time", "To", "Subject", "Result"], r.log.map((m) => h("tr", null,
      h("td", { class: "small" }, U.fmtTime(m.ts)), h("td", null, m.to_addr), h("td", null, m.subject), h("td", null, U.badge(m.status, ST[m.status] || "neutral", true), m.error ? h("div", { class: "small bad-txt" }, m.error) : null))), "Nothing sent yet.")));
}
