// Small requests of a teacher to the HOD (a problem in a room, permission to leave for an hour or two), and the page with deleted work.
import { h } from "./grid.js";
import { icon } from "./icons.js";
import * as LV from "./leave.js";

let U = null;
export const init = (x) => { U = x; };

const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const when = (ts) => LV.whenText(ts);
const KIND = { permission: "Short permission", problem: "Problem" };
export const ABOUT = [["room", "A room"], ["lab", "A laboratory or its computers"], ["timetable", "My timetable"], ["other", "Something else"]];
const STATE = { open: ["With the HOD", "warn"], solved: ["Solved", "ok"], declined: ["Not possible", "neutral"], approved: ["Given", "ok"], rejected: ["Not given", "bad"], withdrawn: ["Withdrawn", "neutral"] };
export const state = (x) => (x.over ? ["Not answered in time", "neutral"] : STATE[x.status] || [x.status, "neutral"]);
export const STEP = { sent: "Sent", message: "Message", solve: "Solved", decline: "Not possible", approve: "Permission given", reject: "Permission not given", withdrawn: "Withdrawn by the teacher" };
const badge = (x) => U.badge(...(x.status === "open" && !x.over && U.me()?.role !== "faculty" ? ["Open", "warn"] : state(x)));
export const classText = (c) => [c.label, c.sections].filter(Boolean).join(", ");
const clock = (m) => `${Math.floor(m / 60) % 12 || 12}.${String(m % 60).padStart(2, "0")}`;

const history = (x) => h("ol", { class: "desk-log" }, x.log.map((e) => h("li", null, h("b", null, STEP[e.what] || e.what), h("span", null, `${e.by}, ${when(e.ts)}`), e.text ? h("p", null, e.text) : null)));
const facts = (x) => h("dl", { class: "ib-kv" }, [x.kind === "permission" ? ["When", x.when] : x.place ? ["Where", x.place] : null, [x.kind === "permission" ? "Reason" : "What is wrong", x.text],
  x.kind === "permission" ? ["Classes", x.classes.length ? x.classes.map((c) => h("div", null, `${classText(c)}, ${clock(c.start)} to ${clock(c.end)}`)) : "No class in this time"] : null, x.month ? ["This month", `${plural(x.month, "permission")} given before`] : null].filter(Boolean).map(([k, v]) => [h("dt", null, k), h("dd", null, v)]));

/** The answer of the HOD: used in the inbox and on the request's own page. */
export function answerBox(x, settled) {
  const word = h("textarea", { rows: 2, maxlength: 1000, "aria-label": "Message to the teacher", placeholder: x.kind === "permission" ? "Message to the teacher (needed to say no)" : "Message to the teacher, for example: the technician comes at 2" });
  const act = (action, done) => U.guarded(async () => {
    const text = word.value.trim();
    if (["decline", "reject", "message"].includes(action) && text.length < 3) { U.toast("Write a few words first; the teacher reads them.", true); word.focus(); return; }
    await U.api("POST", `/api/requests/${x.id}/answer`, { revision: x.revision, action, text });
    await settled(`${done} ${x.teacher_name} has been told.`);
  });
  return h("div", { class: "ib-act" }, word, h("div", { class: "row" }, ...(x.kind === "permission"
    ? [U.btn("Give permission", "check", () => act("approve", "Permission given."), "primary"), U.btn("Send message only", null, () => act("message", "Sent.")), U.btn("Do not give", null, () => act("reject", "Not given."), "danger")]
    : [U.btn("Solved", "check", () => act("solve", "Marked as solved."), "primary"), U.btn("Send message only", null, () => act("message", "Sent.")), U.btn("Not possible", null, () => act("decline", "Closed."), "danger")])));
}
export const detail = (x, settled) => [facts(x), x.log.length > 1 ? history(x) : null, answerBox(x, settled)].filter(Boolean);

/* ------------------------------------------------------------------ the pages */
export async function page(parts, alive) {
  U.setNav("requests");
  U.renderSide();
  const teacher = U.me().role === "faculty", id = +parts[1] || 0;
  U.setCrumbs(id || ["problem", "permission"].includes(parts[1]) ? [{ label: "Requests", href: "#/requests" }, { label: id ? "Request" : KIND[parts[1]] }] : [{ label: "Requests" }]);
  const r = await U.api("GET", teacher ? "/api/requests/mine" : "/api/requests");
  if (!alive()) return;
  if (id) return one(r.items.find((x) => x.id === id), teacher, r.can_act, () => page(parts, alive));
  if (teacher && parts[1] === "problem") return problemForm(r.places);
  if (teacher && parts[1] === "permission") return permissionForm();
  return teacher ? mine(r.items) : office(r.items, r.can_act);
}
const row = (x, who) => h("a", { class: "circ-row", href: `#/requests/${x.id}` },
  h("div", null, h("b", null, who ? `${x.teacher_name}: ${x.kind === "permission" ? "short permission" : x.place || x.title.toLowerCase()}` : x.title), h("span", null, [x.when, x.text, when(x.created_at)].filter(Boolean).join(" · "))), h("div", null, badge(x)));

function mine(xs) {
  U.main.replaceChildren(U.pageHead("Requests", null, [U.btn("Report a problem", "alert", () => (location.hash = "#/requests/problem")), U.btn("Ask for short permission", "clock", () => (location.hash = "#/requests/permission"), "primary")]),
    U.card(null, null, xs.length ? h("div", { class: "circ-list" }, xs.map((x) => row(x))) : h("div", { class: "fac-none" }, icon("clipboard", 18), "Nothing sent yet. Tell the HOD about a broken projector, or ask to leave for an hour.")));
}

let SHOW = "open";
function office(xs, acts) {
  const list = h("div", { class: "circ-list" }), tabs = h("div", { class: "ib-tabs", role: "group", "aria-label": "Show" });
  const open = (x) => x.status === "open" && !x.over;
  const sets = { open: ["Open", xs.filter(open)], permission: ["Permissions", xs.filter((x) => x.kind === "permission")], problem: ["Problems", xs.filter((x) => x.kind === "problem")] };
  const draw = () => {
    tabs.replaceChildren(...Object.entries(sets).map(([k, [l, ys]]) => h("button", { type: "button", "aria-pressed": String(SHOW === k), onclick: () => { SHOW = k; draw(); } }, l, h("span", null, ys.length))));
    const ys = sets[SHOW][1];
    list.replaceChildren(...(ys.length ? ys.map((x) => row(x, true)) : [h("div", { class: "ib-none" }, h("b", null, SHOW === "open" ? "Nothing is open" : "Nothing here yet"), "Teachers send these from their phone or from “Requests” in the menu.")]));
  };
  draw();
  U.main.replaceChildren(U.pageHead("Requests", acts ? "Problems and short permissions sent by the teachers" : "Problems and short permissions; the HOD answers them"), h("div", { class: "card" }, tabs, list));
}

function one(x, teacher, acts, again) {
  if (!x) return U.main.replaceChildren(U.pageHead("Requests", null), U.callout("This request is not here.", "", "info"), U.btn("All requests", "chevronLeft", () => (location.hash = "#/requests")));
  const canBack = teacher && !x.over && (x.status === "open" || (x.status === "approved" && x.date >= LV.iso(new Date())));
  const back = async () => { if (await U.confirmBox(x.status === "approved" ? "Give the permission back? The HOD is told that you stay." : "Withdraw this request?", x.status === "approved" ? "Give it back" : "Withdraw", true)) await U.guarded(async () => { await U.api("POST", `/api/requests/mine/${x.id}/withdraw`); U.toast("Withdrawn."); await again(); }); };
  U.main.replaceChildren(U.pageHead(teacher ? x.title : `${x.title}: ${x.teacher_name}`, null, [], [badge(x)]),
    h("div", { class: "card" }, h("div", { class: "card-b desk-one" }, facts(x), h("h3", null, "What happened"), history(x), !teacher && acts && x.status === "open" && !x.over ? answerBox(x, async (t) => { U.toast(t); await again(); }) : null,
      h("div", { class: "row" }, canBack ? U.btn(x.status === "approved" ? "I do not need it" : "Withdraw", null, back, "danger") : null, U.btn("All requests", null, () => (location.hash = "#/requests"))))));
}

const sent = (id, text) => { U.toast(text); location.hash = `#/requests/${id}`; };
function problemForm(places) {
  const about = h("select", null, ABOUT.map(([v, l]) => h("option", { value: v }, l)));
  const place = h("input", { type: "text", maxlength: 60, list: "desk-places", placeholder: "For example LH21" }), text = h("textarea", { rows: 5, maxlength: 1000, placeholder: "For example: the projector does not start since Monday." });
  const where = h("label", { class: "field" }, "Which one", place, h("datalist", { id: "desk-places" }, places.map((p) => h("option", { value: p }))));
  about.addEventListener("change", () => { where.hidden = about.value === "timetable"; where.firstChild.textContent = about.value === "other" ? "Where (if it has a place)" : "Which one"; });
  const send = () => U.guarded(async () => {
    if (["room", "lab"].includes(about.value) && !place.value.trim()) { place.focus(); return U.toast("Say which room it is.", true); }
    if (text.value.trim().length < 5) { text.focus(); return U.toast("Write what is wrong.", true); }
    sent((await U.api("POST", "/api/requests/mine/problem", { about: about.value, place: place.value, text: text.value })).id, "Sent to the HOD. You get a message when it is answered.");
  });
  U.main.replaceChildren(U.pageHead("Report a problem", null), h("div", { class: "card desk-form" }, h("div", { class: "card-b stack" }, h("label", { class: "field" }, "What is it about", about), where, h("label", { class: "field" }, "What is wrong", text), h("div", { class: "row" }, U.btn("Send to the HOD", "check", send, "primary"), U.btn("Cancel", null, () => (location.hash = "#/requests"))))));
}

/** Times that make sense now: from the next quarter of an hour, one hour long. */
export function proposal() {
  const now = new Date(), m = now.getHours() * 60 + now.getMinutes(), late = m > 15 * 60 || !now.getDay(), day = new Date(now);
  if (late) do day.setDate(day.getDate() + 1); while (!day.getDay());
  const a = late ? 14 * 60 : Math.max(9 * 60, Math.ceil((m + 5) / 15) * 15), hm = (x) => `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`;
  return { date: LV.iso(day), start: hm(a), end: hm(a + 60) };
}
export const timeQuery = (f) => `/api/requests/mine/time?${new URLSearchParams(f)}`;

function permissionForm() {
  const p = proposal(), date = h("input", { type: "date", value: p.date, min: LV.iso(new Date()) }), a = h("input", { type: "time", value: p.start }), b = h("input", { type: "time", value: p.end });
  const text = h("textarea", { rows: 3, maxlength: 500, placeholder: "For example: work at the bank" }), say = h("div", { role: "status" });
  let seq = 0, t = null, ok = false;
  const val = () => ({ date: date.value, start: a.value, end: b.value });
  const look = async () => {
    const my = ++seq, f = val();
    ok = false;
    if (!f.date || !f.start || !f.end) return say.replaceChildren();
    try {
      const r = await U.api("GET", timeQuery(f));
      if (my !== seq) return;
      ok = r.ok;
      say.replaceChildren(!r.ok ? U.callout(r.why, "bad", "alert") : r.classes.length ? U.callout(`You have ${plural(r.classes.length, "class", "classes")} in this time: ${r.classes.map(classText).join("; ")}. The HOD sees this.`, "warn", "alert") : U.callout("You have no class in this time.", "ok", "check"));
    } catch (e) { if (my === seq) say.replaceChildren(U.callout(e.message, "bad", "alert")); }
  };
  for (const i of [date, a, b]) i.addEventListener("input", () => { clearTimeout(t); t = setTimeout(look, 300); });
  const send = () => U.guarded(async () => {
    if (text.value.trim().length < 3) { text.focus(); return U.toast("Write the reason.", true); }
    sent((await U.api("POST", "/api/requests/mine/permission", { ...val(), text: text.value })).id, "Sent to the HOD. You get a message when it is decided.");
  });
  U.main.replaceChildren(U.pageHead("Ask for short permission", "To leave the college for an hour or two. No leave is taken from your balance."), h("div", { class: "card desk-form" }, h("div", { class: "card-b stack" },
    h("div", { class: "desk-time" }, h("label", { class: "field" }, "Date", date), h("label", { class: "field" }, "From", a), h("label", { class: "field" }, "To", b)), say, h("label", { class: "field" }, "Reason", text), h("div", { class: "row" }, U.btn("Send to the HOD", "check", send, "primary"), U.btn("Cancel", null, () => (location.hash = "#/requests"))))));
  look();
}

/* ------------------------------------------------------------------ deleted work */
const WORD = { term: "Term", timetable: "Timetable", test: "Examination", seating: "Seating plan" };
const OPEN = { term: (x) => `#/term/${x.id}/overview`, timetable: (x) => `#/tt/${x.id}`, test: (x) => `#/test/${x.id}`, seating: (x) => `#/term/${x.term_id}/seating/${x.id}` };
export async function deleted(alive) {
  U.setNav("home");
  U.renderSide();
  U.setCrumbs([{ label: "Academic terms", href: "#/terms" }, { label: "Recently deleted" }]);
  const r = await U.api("GET", "/api/trash");
  if (!alive()) return;
  const back = (x) => U.guarded(async () => {
    const y = await U.api("POST", `/api/trash/${x.id}/restore`);
    if (y.note) await U.confirmBox(y.note, "Understood");
    U.toast(`${WORD[x.kind]} “${x.name}” is back.`);
    location.hash = OPEN[x.kind](y);
  });
  U.main.replaceChildren(U.pageHead("Recently deleted", `Deleted terms, timetables, examinations and seating plans stay here for ${r.days} days`), U.card(null, null, r.items.length
    ? h("div", { class: "tablewrap" }, h("table", { class: "data" }, h("thead", null, h("tr", null, ["What", "Name", "Term", "Deleted", "Kept for", ""].map((t) => h("th", null, t)))), h("tbody", null, r.items.map((x) => h("tr", null,
      h("td", null, WORD[x.kind]), h("td", null, h("b", null, x.name)), h("td", null, x.kind === "term" ? "" : x.term_name || "Deleted too"), h("td", null, `${when(x.deleted_at)}, by ${x.deleted_by}`), h("td", null, plural(x.days_left, "more day")),
      h("td", null, h("div", { class: "row end" }, x.kind === "term" && !U.isAdmin() ? h("span", { class: "muted" }, "The HOD can bring it back") : U.btn("Bring back", "undo", () => back(x), "sm primary"))))))))
    : h("div", { class: "ib-none" }, h("b", null, "Nothing was deleted"), "What is deleted by mistake can be brought back here.")));
}
