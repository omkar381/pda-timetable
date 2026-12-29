// What waits for a person: the inbox of the HOD and the principal, the "Waiting for you" card of a teacher, circulars,
// and messages on this phone (Web Push).
import { h } from "./grid.js";
import { icon } from "./icons.js";
import * as LV from "./leave.js";
import * as DK from "./desk.js";

let U = null;
export const init = (ctx) => { U = ctx; };

const KINDS = { leave: "Leave", classes: "Classes", exam: "Exams", permission: "Permissions", problem: "Problems", circular: "Circulars" };
const office = () => ["admin", "superadmin", "principal"].includes(U.me()?.role);
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const FROM = { admin: "the HOD", principal: "the principal" };
const sender = (x) => FROM[x.author_role] || "the college office";
const left = (x) => {
  const n = x.days, begin = x.kind === "leave" ? "Starts" : x.kind === "exam" ? "Starts" : "First";
  return n === null ? LV.whenText(x.since) : n < 0 ? `Started ${plural(-n, "day")} ago` : n === 0 ? "Today" : n === 1 ? "Tomorrow" : ["classes", "request", "permission"].includes(x.kind) ? `In ${n} days` : `${begin} in ${n} days`;
};
const soon = (x) => x.days !== null && x.days <= 1;
const when = (ts) => LV.whenText(ts).replace(/^Today/, "today"); // inside a sentence
const kv = (pairs) => h("dl", { class: "ib-kv" }, pairs.filter(Boolean).map(([k, v]) => [h("dt", null, k), h("dd", null, v)]));
const paras = (text) => String(text || "").split(/\n+/).filter((x) => x.trim()).map((x) => h("p", null, x));

/* ------------------------------------------------------------------ the number in the menu */
let COUNT = null;
export const count = () => h("span", { class: "ib-count" }, COUNT || "");
const setCount = (n) => { COUNT = n; document.querySelectorAll(".ib-count").forEach((x) => (x.textContent = n || "")); };
export const forget = () => { COUNT = null; S.items = []; S.pick.clear(); S.sel = null; S.report = null; };

/* ------------------------------------------------------------------ inbox of the HOD / principal */
const S = { items: [], tab: "all", sel: null, pick: new Set(), report: null };
const narrow = () => window.matchMedia("(max-width: 860px)").matches;

export async function viewInbox(alive) {
  U.setNav("inbox");
  U.renderSide();
  U.setCrumbs([{ label: "Inbox" }]);
  S.report = null;
  const bar = h("div", { class: "ib-bar" }), tabs = h("div", { class: "ib-tabs", role: "group", "aria-label": "Kind" });
  const list = h("div", { class: "ib-list" }), bulk = h("div", { class: "ib-bulk" }), det = h("section", { class: "ib-det", "aria-label": "Details" });
  const report = h("div", { role: "status" });
  const win = h("div", { class: "ib" }, bar, tabs, h("div", { class: "ib-in" }, h("div", { class: "ib-left" }, list, bulk), det));

  const shown = () => S.items.filter((x) => S.tab === "all" || x.kind === S.tab);
  const load = async (keep = true) => {
    const r = await U.api("GET", "/api/inbox");
    if (!alive()) return;
    S.items = r.items;
    S.pick = new Set([...S.pick].filter((id) => S.items.some((x) => x.id === id && x.bulk)));
    if (S.tab !== "all" && !S.items.some((x) => x.kind === S.tab)) S.tab = "all";
    if (!keep || !shown().some((x) => x.id === S.sel)) S.sel = narrow() ? null : shown()[0]?.id || null;
    setCount(S.items.length);
    draw();
    detail();
  };
  /** After a decision: say it, take the line away at once, and ask the server again. */
  const settled = async (text, bad = false) => {
    U.toast(text, bad);
    if (win.classList.contains("one")) back();
    S.sel = null;
    await load();
  };

  const row = (x) => {
    const tick = x.bulk ? h("input", { type: "checkbox", checked: S.pick.has(x.id), "aria-label": `Select ${x.title}`, onchange: (e) => { e.target.checked ? S.pick.add(x.id) : S.pick.delete(x.id); drawBulk(); } }) : null;
    return h("div", { class: "ib-row" + (x.id === S.sel ? " on" : "") }, h("label", { class: "tick" }, tick),
      h("button", { type: "button", "aria-current": x.id === S.sel ? "true" : null, onclick: () => open(x.id) },
        h("span", { class: "l1" }, h("b", null, x.title), h("span", { class: "due" + (soon(x) ? " soon" : "") }, left(x))),
        h("span", { class: "l2" }, x.text),
        x.note ? h("span", { class: "tag" + (x.bulk || x.kind === "circular" || (x.kind === "permission" && !x.problems.length) ? "" : " w") }, LV.plainText(x.note)) : null));
  };
  const drawBulk = () => {
    const easy = S.items.filter((x) => x.bulk), n = S.pick.size;
    bulk.hidden = !easy.length;
    if (!easy.length) return;
    bulk.replaceChildren(
      U.btn(n ? `Approve ${n} selected` : "Approve selected", "check", approveMany, "primary", { disabled: !n }),
      easy.length > 1 ? h("button", { type: "button", class: "ghost", onclick: () => { if (n === easy.length) S.pick.clear(); else easy.forEach((x) => S.pick.add(x.id)); draw(); } }, n === easy.length ? "Select none" : `Select all ${easy.length} without problems`) : null,
      h("p", null, "Only requests without a problem can be ticked."));
  };
  const draw = () => {
    const n = S.items.length;
    bar.replaceChildren(h("h2", null, n ? `${n} waiting for you` : "Nothing is waiting for you"), h("span", null, new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })));
    const kinds = Object.keys(KINDS).filter((k) => S.items.some((x) => x.kind === k));
    tabs.hidden = kinds.length < 2;
    tabs.replaceChildren(...[["all", "All", n], ...kinds.map((k) => [k, KINDS[k], S.items.filter((x) => x.kind === k).length])].map(([k, l, c]) =>
      h("button", { type: "button", "aria-pressed": String(S.tab === k), onclick: () => { S.tab = k; if (!shown().some((x) => x.id === S.sel)) S.sel = narrow() ? null : shown()[0]?.id || null; draw(); detail(); } }, l, h("span", null, c))));
    list.replaceChildren(...(n ? shown().map(row) : [h("div", { class: "ib-none" }, h("b", null, "All done"), "New leave applications, requests of the teachers, classes without a teacher and problems in the examinations appear here.")]));
    drawBulk();
  };
  const approveMany = async () => {
    const xs = S.items.filter((x) => S.pick.has(x.id)), who = xs.map((x) => x.title);
    const say = `Approve ${xs.length === 1 ? "the leave" : `${xs.length} leaves`} of ${who.length > 4 ? `${who.slice(0, 3).join(", ")} and ${who.length - 3} more` : who.join(", ")}? The teachers are told at once.`;
    if (!(await U.confirmBox(say, `Approve ${xs.length}`))) return;
    await U.guarded(async () => {
      const done = [], stay = [];
      try {
        for (let i = 0; i < xs.length; i += 4) { // a few at a time: each one makes the order and the class arrangements
          bulk.replaceChildren(h("p", { class: "busy" }, `Approving ${Math.min(i + 4, xs.length)} of ${xs.length} …`));
          const r = await U.api("POST", "/api/inbox/approve", { items: xs.slice(i, i + 4).map((x) => ({ id: x.app.id, revision: x.app.revision })) });
          done.push(...r.done);
          stay.push(...r.left);
        }
      } finally {
        S.pick.clear();
        S.report = { done, stay };
        drawReport();
        S.sel = null;
        await load();
      }
    });
  };
  const drawReport = () => {
    const r = S.report;
    if (!r || !(r.done.length + r.stay.length)) return report.replaceChildren();
    const final = r.done.filter((x) => x.final).length, fwd = r.done.length - final, notes = r.done.filter((x) => x.note);
    report.replaceChildren(h("div", { class: "callout " + (r.stay.length || notes.length ? "warn" : "ok") }, h("div", { class: "grow" },
      r.done.length ? h("div", null, h("b", null, [final ? `${final} approved` : "", fwd ? `${fwd} recommended and sent to the principal` : ""].filter(Boolean).join(", ") + ". "), r.done.map((x) => x.name).join(", ") + ".") : null,
      notes.map((x) => h("div", null, `${x.name}: ${x.note}.`)),
      r.stay.map((x) => h("div", null, h("b", null, `${x.name} was not approved. `), LV.plainText(x.why)))),
    U.btn("Close", null, () => { S.report = null; drawReport(); }, "sm")));
  };

  // on a phone the details open over the list; the phone's Back button returns to the list
  const back = () => { win.classList.remove("one"); if (history.state?.inbox) history.back(); };
  const popped = () => { if (!win.isConnected) return window.removeEventListener("popstate", popped); if (win.classList.contains("one")) { win.classList.remove("one"); S.sel = null; draw(); } };
  window.addEventListener("popstate", popped);
  const open = (id) => {
    S.sel = id;
    draw();
    detail();
    if (narrow()) { win.classList.add("one"); history.pushState({ inbox: 1 }, ""); win.scrollIntoView({ block: "start" }); }
  };
  const detail = async () => {
    const x = S.items.find((i) => i.id === S.sel);
    if (!x || !["leave", "classes"].includes(x.kind)) det.dataset.id = "";
    if (!x) return det.replaceChildren(h("div", { class: "ib-none" }, S.items.length ? "Choose a line on the left." : ""));
    const top = h("button", { type: "button", class: "ib-back", onclick: back }, icon("chevronLeft", 16), "Back to the list");
    const head = [top, h("h3", null, x.title), h("p", { class: "sub" }, x.text)];
    if (x.kind === "circular") return det.replaceChildren(...head, ...paras(x.circular.body), fileButton(x.circular, true),
      h("div", { class: "row" }, U.btn("I have read this", "check", () => U.guarded(async () => { await U.api("POST", `/api/circulars/mine/${x.circular.id}/read`); await settled("Thank you. The sender can see that you have read it."); }), "primary")));
    if (x.request) return det.replaceChildren(...head, ...DK.detail(x.request, settled));
    if (x.kind === "exam") return det.replaceChildren(...head, h("ul", { class: "ib-points" }, x.problems.map((p) => h("li", null, p)), x.more ? h("li", null, `and ${x.more} more`) : null),
      h("div", { class: "row" }, U.btn("Open the examination", "chevronRight", () => (location.hash = x.link), "primary")));
    if (det.dataset.id !== x.id) det.replaceChildren(...head, h("p", { class: "muted" }, "Loading …")); // the same request read again: it stays on the page meanwhile
    det.dataset.id = x.id;
    const id = +x.link.split("/").pop();
    let a;
    try {
      a = await U.api("GET", `/api/leave/apps/${id}`);
    } catch (e) {
      if (S.sel === x.id) det.replaceChildren(...head, U.callout(e.message, "warn", "alert"));
      return;
    }
    if (S.sel !== x.id || !alive()) return;
    det.replaceChildren(...head, ...leaveDetail(x, a, settled, async () => { await load(); }));
  };

  U.main.replaceChildren(
    U.pageHead("Inbox", null, [U.btn("New circular", "plus", () => (location.hash = "#/circulars/new"))]),
    offer(), report, win);
  drawReport();
  draw();
  if (!S.items.length) bar.replaceChildren(h("h2", null, "Loading …"));
  await load();
  // something new arrived while the page is open: the list follows, but never under the hands of somebody who is typing
  const news = () => { if (!win.isConnected) return document.removeEventListener("tt-news", news); if (!det.contains(document.activeElement) && !document.querySelector(".modal-back")) load().catch(() => {}); };
  document.addEventListener("tt-news", news);
}

/** One class of a leave: who takes it, or a list of the free teachers to choose from. */
function classRow(s, live, a, changed) {
  let info = {};
  try { info = JSON.parse(s.info || "{}"); } catch { /* old rows */ }
  const free = live[`${s.date}|${s.period}`]?.free || [];
  const sel = h("select", { "aria-label": "Teacher for this class" }, h("option", { value: "" }, "Choose a teacher …"),
    free.map((f) => h("option", { value: f.key }, `${f.name}${f.load !== undefined ? ` (${plural(f.load, "class", "classes")} that day)` : ""}`)));
  const give = () => U.guarded(async () => {
    if (!sel.value) { U.toast("Choose a teacher first.", true); return; }
    const name = free.find((f) => f.key === sel.value)?.name;
    await U.api("POST", `/api/leave/apps/${a.id}/substitute`, { date: s.date, period: s.period, key: sel.value });
    U.toast(a.status === "approved" ? `Given to ${name}. They have been told.` : `${name} is noted for this class and is told when you approve.`);
    await changed();
  });
  return h("li", { class: s.substitute_key ? "" : "open" },
    h("div", null, h("b", null, [s.label, s.sections].filter(Boolean).join(", ")), h("span", null, [`${info.day ? info.day + ", " : ""}${LV.fmtD(s.date)}`, info.time, info.rooms_text].filter(Boolean).join(" · "))),
    s.substitute_key ? h("div", { class: "who" }, s.substitute_name) : free.length ? h("div", { class: "give" }, sel, U.btn("Assign", null, give, "sm primary")) : h("div", { class: "who bad-txt" }, "Nobody is free"));
}

function leaveDetail(x, a, settled, changed) {
  const live = Object.fromEntries((a.impact_live || []).map((i) => [`${i.date}|${i.period}`, i]));
  const today = LV.iso(new Date());
  const subs = x.kind === "classes" ? a.substitutes.filter((s) => !s.substitute_key && s.date >= today) : a.substitutes;
  const classes = subs.length ? [h("h4", null, x.kind === "classes" ? subs.length === 1 ? "Choose who takes it" : "Choose who takes them" : "Classes in these days"), h("ul", { class: "ib-classes" }, subs.map((s) => classRow(s, live, a, changed)))] : [];
  const full = h("a", { href: x.link }, "Open the full application");
  if (x.kind === "classes") return [...classes, h("p", { class: "more" }, full)];
  const acc = a.account, uses = acc && a.type_config?.uses_balance;
  const last = a.stage + 1 >= a.chain.length;
  const word = h("textarea", { rows: 2, maxlength: 1000, "aria-label": "Message to the teacher", placeholder: "Message to the teacher (needed to ask or to reject)" });
  const act = (what) => U.guarded(async () => {
    const text = word.value.trim();
    if (what !== "approve" && text.length < 5) { U.toast(what === "reject" ? "Write the reason first; the teacher reads it." : "Write your question first; the teacher reads it.", true); word.focus(); return; }
    if (what === "reject" && !(await U.confirmBox(`Reject the leave of ${a.teacher_name}? Nothing is taken from the balance.`, "Reject", true))) return;
    const r = await U.api("POST", `/api/leave/apps/${a.id}/${what}`, { revision: a.revision, comment: text });
    if (r.pdf_error) U.toast(r.pdf_error, true);
    await settled(what === "approve" ? (r.final ? `Approved. ${a.teacher_name} has been told.` : "Recommended and sent to the principal.") : what === "reject" ? `Rejected. ${a.teacher_name} has been told.` : `Your question was sent to ${a.teacher_name}.`);
  });
  const problems = x.problems.slice(0, 6);
  return [
    problems.length ? h("ul", { class: "ib-points" }, problems.map((p) => h("li", null, LV.plainText(p)))) : null,
    kv([["Leave", `${a.type_name}, ${plural(+a.days, "day")}${a.half ? ` (${a.half === "FN" ? "forenoon" : "afternoon"})` : ""}`], ["Reason", a.reason || "Not given"],
      uses ? ["Balance", `${LV.num(acc.balance)} now, ${LV.num(acc.balance - a.days)} after this leave`] : null, a.contact ? ["Contact", a.contact] : null,
      a.overlapping.length ? ["Also away", a.overlapping.slice(0, 4).map((o) => o.teacher_name).join(", ") + (a.overlapping.length > 4 ? ` and ${a.overlapping.length - 4} more` : "")] : null,
      a.files.length ? ["Document", h("a", { href: x.link }, plural(a.files.length, "file"))] : null].filter(Boolean)),
    ...classes,
    a.can_act ? h("div", { class: "ib-act" }, word, h("div", { class: "row" }, U.btn(last ? "Approve" : "Recommend", "check", () => act("approve"), "primary"), U.btn("Ask a question", null, () => act("clarify")), U.btn("Reject", null, () => act("reject"), "danger"))) : null,
    h("p", { class: "more" }, full)].filter(Boolean);
}

/* ------------------------------------------------------------------ teacher: waiting for you */
const LONG = 260;
export function waiting() {
  const box = h("div", { hidden: true });
  const load = () => U.api("GET", "/api/inbox").then((r) => {
    box.hidden = !r.items.length;
    const line = (x) => {
      const c = x.circular, long = c && (c.body.length > LONG || c.file_name);
      const go = x.kind === "request" ? U.btn("See and answer", "chevronRight", () => (location.hash = x.link), "primary") : x.kind === "question" ? U.btn("Answer", "chevronRight", () => (location.hash = x.link), "primary")
        : long ? U.btn("Read it", "chevronRight", () => (location.hash = x.link), "primary")
          : U.btn("I have read this", "check", () => U.guarded(async () => { await U.api("POST", `/api/circulars/mine/${c.id}/read`); U.toast("Thank you. The sender can see that you have read it."); await load(); }), "primary");
      return h("div", { class: "wait-row" }, h("div", null, h("b", null, x.title), h("span", { class: "from" }, c ? `${x.text}, ${when(x.since)}` : [x.text, x.days !== null && x.days <= 3 ? left(x) : ""].filter(Boolean).join(" · ")),
        c ? h("p", null, (c.body.length > LONG ? c.body.slice(0, LONG).replace(/\s+\S*$/, "") + " …" : c.body).replace(/\n\s*\n/g, "\n")) : x.note ? h("p", null, x.note) : null), go);
    };
    box.replaceChildren(h("section", { class: "wait" }, h("h2", null, r.items.length === 1 ? "Waiting for you" : `Waiting for you: ${r.items.length}`), r.items.map(line)));
  }).catch(() => {});
  load();
  const news = () => (box.isConnected ? load() : document.removeEventListener("tt-news", news));
  document.addEventListener("tt-news", news);
  return box;
}

/* ------------------------------------------------------------------ circulars */
const fileButton = (x, mine) => (x.file_name ? h("div", { class: "row circ-file" }, U.btn(x.file_name, "file", () => LV.openFile(`/api/circulars/${mine ? "mine/" : ""}${x.id}/file`)), h("span", { class: "muted small" }, `${Math.max(1, Math.round(x.file_size / 1024))} KB`)) : null);
const meter = (x) => h("div", { class: "circ-read" }, h("div", { class: "meter", role: "img", "aria-label": `${x.read_count} of ${x.total} have read it` }, h("i", { style: `width:${x.total ? (100 * x.read_count) / x.total : 0}%` })), h("span", null, `${x.read_count} of ${x.total}`));

export async function circulars(parts, alive) {
  U.setNav("circulars");
  U.renderSide();
  if (!office()) return parts[1] ? myCircular(+parts[1], alive) : myCirculars(alive);
  if (parts[1] === "new") return compose(alive);
  if (parts[1]) return oneCircular(+parts[1], alive);
  U.setCrumbs([{ label: "Circulars" }]);
  const [sent, got] = await Promise.all([U.api("GET", "/api/circulars"), U.api("GET", "/api/circulars/mine")]);
  if (!alive()) return;
  U.main.replaceChildren(
    U.pageHead("Circulars", "Sent to the teachers, with who has read them", [U.btn("New circular", "plus", () => (location.hash = "#/circulars/new"), "primary")]),
    got.length ? U.card("For you", null, h("div", { class: "circ-list" }, got.map(gotRow))) : null,
    U.card("Sent", null, sent.length ? h("div", { class: "circ-list" }, sent.map((x) => h("a", { class: "circ-row", href: `#/circulars/${x.id}` },
      h("div", null, h("b", null, x.title), h("span", null, `${LV.whenText(x.created_at)} · ${x.audience}${U.me().username !== x.author ? ` · by ${x.author}` : ""}`)),
      x.withdrawn_at ? U.badge("Withdrawn", "neutral") : meter(x)))) : h("div", { class: "ib-none" }, h("b", null, "No circular yet"), "Write the first one with “New circular”. The teachers get it in the app, on their phones and by e-mail, and confirm that they have read it.")));
}

const gotRow = (x) => h("a", { class: "circ-row" + (x.read_at ? "" : " new"), href: `#/circulars/${x.id}` },
  h("div", null, h("b", null, x.title), h("span", null, `From ${sender(x)}, ${when(x.created_at)}`)), x.read_at ? U.badge("Read", "ok") : U.badge("Not read yet", "warn"));

async function myCirculars(alive) {
  U.setCrumbs([{ label: "Circulars" }]);
  const xs = await U.api("GET", "/api/circulars/mine");
  if (!alive()) return;
  U.main.replaceChildren(U.pageHead("Circulars", null), U.card(null, null, xs.length ? h("div", { class: "circ-list" }, xs.map(gotRow)) : h("div", { class: "fac-none" }, icon("file", 18), "No circulars yet.")));
}

function letter(x, mine) {
  return h("article", { class: "circ-text" }, h("p", { class: "from" }, `From ${sender(x)}, ${new Date(x.created_at * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}`), h("h2", null, x.title), ...paras(x.body), fileButton(x, mine));
}

async function myCircular(id, alive) {
  U.setCrumbs([{ label: "Circulars", href: "#/circulars" }, { label: "Circular" }]);
  const x = (await U.api("GET", "/api/circulars/mine")).find((c) => c.id === id);
  if (!alive()) return;
  if (!x) return U.main.replaceChildren(U.pageHead("Circulars", null), U.callout("This circular was withdrawn.", "", "info"), U.btn("All circulars", "chevronLeft", () => (location.hash = "#/circulars")));
  const foot = x.read_at ? h("p", { class: "circ-done" }, icon("check", 16), `You read this on ${U.fmtTime(x.read_at)}.`)
    : U.btn("I have read this", "check", () => U.guarded(async () => { await U.api("POST", `/api/circulars/mine/${id}/read`); U.toast("Thank you. The sender can see that you have read it."); await myCircular(id, alive); }), "primary");
  U.main.replaceChildren(h("div", { class: "card circ-one" }, letter(x, true), h("div", { class: "circ-foot" }, foot, U.btn("All circulars", null, () => (location.hash = "#/circulars")))));
}

async function oneCircular(id, alive) {
  U.setCrumbs([{ label: "Circulars", href: "#/circulars" }, { label: "Circular" }]);
  let x;
  try {
    x = await U.api("GET", `/api/circulars/${id}`);
  } catch (e) {
    if (e.status === 404) return myCircular(id, alive); // one that this HOD received
    throw e;
  }
  if (!alive()) return;
  const not = x.people.filter((p) => !p.read_at), yes = x.people.filter((p) => p.read_at).sort((a, b) => b.read_at - a.read_at);
  const again = () => oneCircular(id, alive);
  const remind = () => U.guarded(async () => { const r = await U.api("POST", `/api/circulars/${id}/remind`); U.toast(`Reminder sent to ${plural(r.told, "person", "people")}.`); await again(); });
  const pull = async () => { if (await U.confirmBox("Withdraw this circular? The teachers no longer see it. It stays in your list, with the record of who had read it.", "Withdraw", true)) await U.guarded(async () => { await U.api("POST", `/api/circulars/${id}/withdraw`); U.toast("The circular is withdrawn."); await again(); }); };
  U.main.replaceChildren(
    x.withdrawn_at ? U.callout(`Withdrawn on ${U.fmtTime(x.withdrawn_at)}. The teachers no longer see it.`, "warn", "info") : null,
    h("div", { class: "circ-cols" },
      h("div", { class: "card" }, letter(x, false), x.withdrawn_at ? null : h("div", { class: "circ-foot" }, U.btn("Withdraw", null, pull, "danger"))),
      h("div", { class: "card circ-record" }, h("div", { class: "card-b" }, h("h3", null, not.length ? `${x.read_count} of ${x.total} have read it` : `All ${x.total} have read it`), h("div", { class: "meter" }, h("i", { style: `width:${(100 * x.read_count) / (x.total || 1)}%` })),
        h("p", { class: "muted" }, `Sent to: ${x.audience}`),
        not.length && !x.withdrawn_at ? h("div", { class: "row" }, U.btn(not.length === 1 ? "Remind 1 person" : `Remind these ${not.length}`, "bell", remind, "primary"), x.reminded_at ? h("span", { class: "muted" }, `Last reminder: ${when(x.reminded_at)}`) : null) : null),
      not.length ? [h("h4", null, "Not yet"), h("ul", null, not.map((p) => h("li", null, h("b", null, p.name), h("span", null, p.department))))] : null,
      yes.length ? h("details", { open: !not.length }, h("summary", null, `Read by ${yes.length}`), h("ul", null, yes.map((p) => h("li", null, h("b", null, p.name), h("span", null, LV.whenText(p.read_at)))))) : null,
      x.no_login.length ? h("p", { class: "nologin" }, h("b", null, "No login, so not reached: "), x.no_login.join(", ")) : null)));
}

async function compose(alive) {
  U.setCrumbs([{ label: "Circulars", href: "#/circulars" }, { label: "New circular" }]);
  const c = await U.api("GET", "/api/circulars/people");
  if (!alive()) return;
  const title = h("input", { type: "text", maxlength: 150, placeholder: "For example: Question papers of the 1st IA test" });
  const body = h("textarea", { rows: 10, maxlength: 8000, placeholder: "Write what the teachers should know or do, and by when." });
  const file = h("input", { type: "file", accept: ".pdf,.jpg,.jpeg,.png" });
  const deps = new Set(), keys = new Set();
  let to = "all";
  const who = h("div"), sum = h("p", { class: "circ-sum" });
  const picked = () => c.staff.filter((s) => (to === "all" ? true : to === "departments" ? deps.has(s.department) : to === "people" ? keys.has(s.key) : false));
  const drawSum = () => {
    const xs = picked(), ok = xs.filter((s) => s.login).length;
    sum.textContent = to === "hods" ? "Goes to every HOD." : !xs.length ? "Nobody is chosen yet." : `Goes to ${plural(ok, "teacher")}.` + (xs.length > ok ? ` ${xs.length - ok} more ${xs.length - ok === 1 ? "has" : "have"} no login and will not get it.` : "");
  };
  const check = (set, value, label, sub) => h("label", { class: "pick" }, h("input", { type: "checkbox", checked: set.has(value), onchange: (e) => { e.target.checked ? set.add(value) : set.delete(value); drawSum(); } }), h("span", null, label, sub ? h("small", null, sub) : null));
  const drawWho = () => {
    if (to === "departments") who.replaceChildren(h("div", { class: "picks" }, c.departments.map((d) => check(deps, d, d))));
    else if (to === "people") {
      const box = h("div", { class: "picks tall" }), find = h("input", { type: "search", placeholder: "Find a teacher", "aria-label": "Find a teacher" });
      const fill = () => { const q = find.value.trim().toLowerCase(); box.replaceChildren(...c.staff.filter((s) => !q || s.name.toLowerCase().includes(q) || s.key.toLowerCase().includes(q)).map((s) => check(keys, s.key, s.name, s.login ? "" : "no login"))); };
      find.addEventListener("input", fill);
      fill();
      who.replaceChildren(find, box);
    } else who.replaceChildren();
    drawSum();
  };
  const sel = h("select", { onchange: (e) => { to = e.target.value; drawWho(); } }, [["all", "All teachers"], c.departments.length > 1 ? ["departments", "Chosen departments"] : null, ["people", "Chosen teachers"], c.hods ? ["hods", "All HODs"] : null].filter(Boolean).map(([v, l]) => h("option", { value: v }, l)));
  const send = () => U.guarded(async () => {
    if (title.value.trim().length < 3) { U.toast("Give the circular a title.", true); title.focus(); return; }
    if (body.value.trim().length < 5) { U.toast("Write the text of the circular.", true); body.focus(); return; }
    if (to !== "hods" && !picked().length) { U.toast("Choose who should get it.", true); return; }
    if (!(await U.confirmBox(`Send “${title.value.trim()}”? ${sum.textContent} They are told at once, and it cannot be changed afterwards.`, "Send"))) return;
    const fd = new FormData();
    fd.append("title", title.value);
    fd.append("body", body.value);
    fd.append("to", to);
    fd.append("departments", JSON.stringify([...deps]));
    fd.append("people", JSON.stringify([...keys]));
    if (file.files[0]) fd.append("file", file.files[0]);
    const x = await U.api("POST", "/api/circulars", fd, true);
    U.toast(`Sent to ${plural(x.total, "person", "people")}.`);
    location.hash = `#/circulars/${x.id}`;
  });
  U.main.replaceChildren(U.pageHead("New circular", "The teachers get it in the app, on their phones and by e-mail, and confirm that they have read it."),
    h("div", { class: "circ-cols" },
      h("div", { class: "card" }, h("div", { class: "card-b stack" }, h("label", { class: "field" }, "Title", title), h("label", { class: "field" }, "Text", body), h("label", { class: "field" }, "Signed copy or other document (optional; PDF, JPG or PNG up to 5 MB)", file))),
      h("div", { class: "card" }, h("div", { class: "card-b stack circ-to" }, h("label", { class: "field" }, "Who should get it", sel), who, sum, h("div", { class: "row" }, U.btn("Send", "check", send, "primary"), U.btn("Cancel", null, () => (location.hash = "#/circulars")))))));
  drawWho();
}

/* ------------------------------------------------------------------ messages on this phone */
const KEY = "tt_push"; // {user, at}: who turned messages on in this browser
const LATER = "tt_push_later";
const store = { get: (k) => { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } }, set: (k, v) => { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } } };
const phone = () => /android|iphone|ipad|ipod|mobile/i.test(navigator.userAgent);
const here = () => (phone() ? "this phone" : "this computer");
export const canPush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext && !U.desktop();
const bytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const worker = () => Promise.race([navigator.serviceWorker.ready, new Promise((_, no) => setTimeout(() => no(new Error("The app is still being set up on this device. Reload the page and try again.")), 10000))]);
const subscription = async () => (canPush() ? (await navigator.serviceWorker.getRegistration("/"))?.pushManager.getSubscription() || null : null);
const register = (sub) => U.api("POST", "/api/push", { endpoint: sub.endpoint, p256dh: b64(sub.getKey("p256dh")), auth: b64(sub.getKey("auth")), label: `${/iphone|ipad/i.test(navigator.userAgent) ? "iPhone" : /android/i.test(navigator.userAgent) ? "Android phone" : "Computer"}` });
/** True when this browser gets the messages by push, so the open page need not show them a second time. */
export const pushed = () => canPush() && Notification.permission === "granted" && store.get(KEY)?.user === U.me()?.username;

export async function turnOn() {
  const say = await Notification.requestPermission();
  if (say !== "granted") throw new Error(say === "denied" ? `Messages are blocked in the settings of this browser. Allow notifications for this site there, then try again.` : "You did not allow messages, so they stay off.");
  const st = await U.api("GET", "/api/push");
  if (!st.available) throw new Error("This server cannot send phone messages.");
  const reg = await worker();
  const old = await reg.pushManager.getSubscription();
  if (old && (!old.options?.applicationServerKey || b64(old.options.applicationServerKey) !== st.key)) await old.unsubscribe(); // made with an earlier key of the server
  let sub;
  try {
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(st.key) });
  } catch {
    throw new Error("This browser could not turn messages on. Check the network, or try Google Chrome (Safari on an iPhone).");
  }
  await register(sub);
  store.set(KEY, { user: U.me().username, at: Date.now() });
  store.set(LATER, null);
  await U.api("POST", "/api/push/test", { endpoint: sub.endpoint });
}
/** Also before logging out: messages for one person must not stay on a device that somebody else uses next. */
export async function turnOff() {
  store.set(KEY, null);
  const sub = await subscription().catch(() => null);
  if (!sub) return;
  await U.api("POST", "/api/push/off", { endpoint: sub.endpoint }).catch(() => {});
  await sub.unsubscribe().catch(() => {});
}
/** On each start: the address of a device can change, and somebody else may have logged in here. */
export async function syncPush() {
  try {
    const sub = await subscription(), me = U.me()?.username, was = store.get(KEY);
    if (!me) return;
    if (sub && was?.user !== me) return await turnOff();
    if (sub && Date.now() - (was.at || 0) > 86400000) { await register(sub); store.set(KEY, { user: me, at: Date.now() }); }
    if (!sub && was?.user === me) store.set(KEY, null);
  } catch { /* offline */ }
}

const iosHint = () => U.isIOS() && !U.isStandalone();
export const askedLater = () => Date.now() - (store.get(LATER) || 0) < 30 * 86400000;
export const notNow = () => store.set(LATER, Date.now());
/** The question on the first page: asked until it is answered; "Not now" keeps it quiet for a month. */
function offer() {
  const box = h("div");
  if (pushed() || askedLater()) return box;
  if (!iosHint() && (!canPush() || Notification.permission === "denied")) return box;
  const no = U.btn("Not now", null, () => { notNow(); box.replaceChildren(); });
  const yes = iosHint() ? U.btn("How to do it", null, U.installApp, "primary")
    : U.btn("Turn on", "bell", () => U.guarded(async () => { await turnOn(); U.toast(`Messages are on. A test message is on its way to ${here()}.`); box.replaceChildren(); }), "primary");
  const show = () => box.replaceChildren(h("div", { class: "push-ask" }, h("div", null, h("b", null, `Get messages on ${here()}`), h("span", null, iosHint() ? "On an iPhone, first add this app to the Home Screen. Then turn messages on here."
    : office() ? "New leave applications and problems reach you even when the app is closed." : "Class requests, leave decisions and circulars reach you even when the app is closed.")), h("div", { class: "row" }, yes, no)));
  if (iosHint()) show();
  else U.api("GET", "/api/push").then((r) => r.available && show()).catch(() => {});
  return box;
}
export { offer };

/** The card on "My account". */
export function pushCard() {
  const box = h("div", { class: "card-b stack" });
  const draw = () => {
    const on = pushed();
    const text = !canPush() ? (iosHint() ? "On an iPhone, first add this app to the Home Screen and open it from there. Then come back to this page." : U.desktop() ? "Available in the website version, on a phone or in a browser." : "This browser cannot receive messages. Google Chrome can; on an iPhone, Safari.")
      : Notification.permission === "denied" ? "Blocked in the settings of this browser. Allow notifications for this site there, then reload this page."
        : on ? `On. Messages reach ${here()} even when the app is closed.` : `Off. Turn them on to get messages on ${here()} even when the app is closed.`;
    const test = () => U.guarded(async () => { const s = await subscription(); if (!s) { await syncPush(); draw(); return; } await U.api("POST", "/api/push/test", { endpoint: s.endpoint }); U.toast("A test message is on its way."); });
    box.replaceChildren(h("p", { style: "margin:0" }, text), h("div", { class: "row" },
      iosHint() ? U.btn("How to add it", null, U.installApp) : null,
      canPush() && Notification.permission !== "denied" && !on ? U.btn("Turn on", "bell", () => U.guarded(async () => { try { await turnOn(); U.toast("Messages are on. A test message is on its way."); } finally { draw(); } }), "primary") : null,
      on ? [U.btn("Send a test message", null, test), U.btn("Turn off", null, async () => { await turnOff(); U.toast("Messages are off on this device."); draw(); })] : null));
  };
  draw();
  return U.card("Messages on this device", null, box);
}
