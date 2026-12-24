// Analysis of a timetable: free labs and halls, by hour, by class, day-wise, subjects, fair hours.
import { h } from "./grid.js";
import { icon } from "./icons.js";

let U = null;
export const init = (ctx) => (U = ctx);

export const TABS = [["rooms", "Free labs & halls"], ["hour", "By hour"], ["class", "By class"], ["day", "Day-wise"], ["subjects", "Subject allotment"], ["fair", "Fair hours"]];
const S = { tt: null, day: null, period: null, cls: null, sem: "", q: "", rooms: { type: "lab", date: "", start: "", end: "", seats: "" } };

const DAY3 = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const pad = (x) => String(x).padStart(2, "0");
const today = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const mins = (t) => { const m = /^(\d{1,2})[:.](\d{2})$/.exec(t || ""); if (!m) return null; const x = +m[1] < 8 ? +m[1] + 12 : +m[1]; return x * 60 + +m[2]; };
const hhmm = (m) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
const clock = (m) => `${Math.floor(m / 60) % 12 || 12}:${pad(m % 60)} ${m < 720 ? "AM" : "PM"}`;
const cols = (xs) => h("thead", null, h("tr", null, xs.map((x) => (Array.isArray(x) ? h("th", { class: x[1] }, x[0]) : h("th", null, x)))));
const tbl = (head, rows, empty = "Nothing to show.") => h("div", { class: "tablewrap" }, h("table", { class: "data" }, cols(head), h("tbody", null, rows.length ? rows : h("tr", null, h("td", { colspan: head.length, class: "muted" }, empty)))));
const field = (label, el) => h("label", { class: "field" }, label, el);
const pick = (opts, val, on) => h("select", { onchange: (e) => on(e.target.value) }, opts.map(([v, l]) => h("option", { value: v, selected: String(v) === String(val) }, l)));

export async function view(body, term, tab = "rooms") {
  if (!TABS.some(([k]) => k === tab)) tab = "rooms";
  const base = `#/term/${term.id}/analysis`;
  const nav = h("div", { class: "seg", role: "tablist" }, TABS.map(([k, l]) => h("button", { class: k === tab ? "on" : "", role: "tab", "aria-selected": k === tab ? "true" : "false", onclick: () => (location.hash = `${base}/${k}`) }, l)));
  const box = h("div", { class: "stack" }, h("div", { class: "row muted" }, h("span", { class: "spinner" }), "Loading…"));
  const right = h("div", { class: "row" });
  body.append(U.pageHead("Analysis", "What every class, teacher and room is doing, read from the timetable", [right]), h("div", { style: "margin-bottom:12px" }, nav), box);
  if (tab === "rooms") return drawRooms(box, term);
  const list = (await U.api("GET", `/api/terms/${term.id}/timetables`)).timetables;
  if (!list.length) { box.replaceChildren(U.callout("There is no timetable in this term yet. Generate or import one first.", "", "info")); return; }
  if (!list.some((t) => t.id === S.tt)) S.tt = (list.find((t) => t.status === "final") || list.find((t) => t.published) || list[0]).id;
  const load = async () => {
    const r = await U.api("GET", `/api/timetables/${S.tt}/analysis`);
    r.secs = Object.fromEntries(r.sections.map((s) => [s.id, s]));
    ({ hour: drawHour, class: drawClass, day: drawDay, subjects: drawSubjects, fair: drawFair })[tab](box, r);
  };
  right.append(field("Timetable", pick(list.map((t) => [t.id, `${t.name}${t.status === "final" ? " (Final)" : ""}`]), S.tt, (v) => { S.tt = +v; U.guarded(load); })),
    U.btn("Excel", "sheet", () => U.download(`/api/timetables/${S.tt}/analysis.xlsx`), "", { title: "All analyses as one workbook" }), U.btn("Print", "printer", () => window.print()));
  await load();
}

const pname = (r, q) => `Period ${r.periods[q].label}${r.periods[q].start ? ` (${r.periods[q].start}–${r.periods[q].end})` : ""}`;
function defaults(r) {
  const now = new Date();
  if (S.day === null || S.day >= r.days.length) { const i = r.days.findIndex((d) => d.toLowerCase().startsWith(DAY3[now.getDay()])); S.day = i < 0 ? 0 : i; }
  if (S.period === null || S.period >= r.periods.length) {
    const m = now.getHours() * 60 + now.getMinutes();
    const i = r.periods.findIndex((p) => mins(p.start) !== null && m >= mins(p.start) && m < mins(p.end));
    S.period = i < 0 ? 0 : i;
  }
  if (!r.secs[S.cls]) S.cls = r.sections[0]?.id;
}
const at = (r, d, q, s) => r.cells.filter((c) => c.day === d && q >= c.period && q < c.period + c.duration && (s === undefined || c.sections.includes(s)));
const closed = (r, d, q, s) => r.closed.some(([a, b]) => a === d && b === q) || (s && r.secs[s].blocked.some(([a, b]) => a === d && b === q));
const dayPick = (r, redraw) => field("Day", pick(r.days.map((d, i) => [i, d]), S.day, (v) => { S.day = +v; redraw(); }));
const semPick = (r, redraw) => field("Semester", pick([["", "All semesters"], ...[...new Set(r.sections.map((s) => s.semester).filter(Boolean))].sort((a, b) => +a - +b).map((s) => [s, `Semester ${s}`])], S.sem, (v) => { S.sem = v; redraw(); }));

/* ---------------------------------------------------------------- free labs & halls */
async function drawRooms(box, term) {
  const st = term.data.settings;
  const f = S.rooms;
  if (!f.date) f.date = today();
  if (!f.start) { f.start = hhmm(mins(st.periods[0]?.start) ?? 540); f.end = hhmm(mins(st.periods[Math.min(1, st.periods.length - 1)]?.end) ?? 660); }
  const out = h("div", { class: "stack" });
  const date = h("input", { type: "date", value: f.date }), a = h("input", { type: "time", value: f.start }), b = h("input", { type: "time", value: f.end });
  const seats = h("input", { type: "number", min: 0, value: f.seats, placeholder: "any", style: "width:90px" });
  const go = () => U.guarded(async () => {
    Object.assign(f, { date: date.value, start: a.value, end: b.value, seats: seats.value });
    if (!f.date || !f.start || !f.end) return;
    const r = await U.api("GET", `/api/terms/${term.id}/free-rooms?${new URLSearchParams({ date: f.date, start: f.start, end: f.end })}`);
    const rooms = r.rooms.filter((x) => (f.type === "all" || (f.type === "lab" ? x.type === "lab" : x.type !== "lab")) && (!+f.seats || x.capacity >= +f.seats));
    const free = rooms.filter((x) => x.free);
    const what = f.type === "lab" ? "laboratories" : f.type === "all" ? "rooms" : "halls";
    const text = (w) => w.map((x) => `${clock(x[0])} – ${clock(x[1])}`).join(", ");
    out.replaceChildren(
      r.holiday ? U.callout(`${r.weekday}, ${date.value.split("-").reverse().join("-")} is not a working day (${r.holiday}). No classes are held, so every room is free.`, "", "info")
        : !r.working ? U.callout(`${r.weekday} is not in the working week of this term, so no classes are held.`, "", "info") : null,
      !r.timetable ? U.callout("There is no timetable in this term yet, so only examinations are taken into account.", "warn", "alert") : r.timetable.status !== "final" ? U.callout(`Taken from “${r.timetable.name}”, which is not approved as Final yet.`, "warn", "alert") : null,
      U.card(`${free.length} of ${rooms.length} ${what} free`, `${r.weekday} ${f.date.split("-").reverse().join("-")}, ${clock(mins24(f.start))} to ${clock(mins24(f.end))}`, tbl(["Room", "Type", ["Seats", "num"], "At this time", "Free on this day"],
        rooms.map((x) => h("tr", null, h("td", null, h("b", null, x.name)), h("td", null, x.type === "lab" ? "Laboratory" : "Lecture hall"), h("td", { class: "num" }, x.capacity),
          h("td", null, x.free ? U.badge("Free", "ok", true) : [U.badge("In use", "bad", true), h("div", { class: "small muted" }, x.busy_with.map((w) => `${clock(w.start)} – ${clock(w.end)}: ${w.what}`).join("; "))]),
          h("td", { class: "small" }, text(x.free_windows) || "not free"))), "No room matches.")),
      U.card("The whole day", "Shaded = in use", h("div", { class: "tablewrap" }, h("table", { class: "data matrix" }, cols(["Room", ...r.periods.map((p) => h("span", null, p.label, h("div", { class: "small", style: "font-weight:400" }, `${p.start}–${p.end}`)))]),
        h("tbody", null, rooms.map((x) => h("tr", null, h("th", null, x.name), x.periods.map((w) => h("td", { class: w ? "used" : "" }, w || h("span", { class: "ok-txt" }, "free"))))))))));
  });
  for (const el of [date, a, b, seats]) el.addEventListener("change", go);
  const type = pick([["lab", "Laboratories"], ["lecture", "Lecture halls"], ["all", "Labs and halls"]], f.type, (v) => { f.type = v; go(); });
  const quick = pick([["", "choose…"], ...st.periods.map((p, i) => [i, `Period ${p.label} (${p.start}–${p.end})`]), ["am", "Whole forenoon"], ["pm", "Whole afternoon"], ["all", "Whole day"]], "", (v) => {
    if (v === "") return;
    const P = st.periods, L = Math.max(0, P.findIndex((p) => p.break_after === "long"));
    const [i, j] = v === "all" ? [0, P.length - 1] : v === "am" ? [0, L] : v === "pm" ? [Math.min(L + 1, P.length - 1), P.length - 1] : [+v, +v];
    a.value = hhmm(mins(P[i].start) ?? 540); b.value = hhmm(mins(P[j].end) ?? 600);
    go();
  });
  box.replaceChildren(U.card("Find a free lab or hall", "For an event, an extra class or a workshop. Classes and examinations on that date are taken into account.", h("div", { class: "card-b row", style: "align-items:flex-end" },
    field("Date", date), field("From", a), field("To", b), field("or by period", quick), field("Show", type), field("Seats at least", seats))), out);
  await go();
}
const mins24 = (t) => +t.slice(0, 2) * 60 + +t.slice(3, 5);

/* ---------------------------------------------------------------- by hour */
function drawHour(box, r) {
  defaults(r);
  const redraw = () => drawHour(box, r);
  const d = S.day, q = S.period;
  const secs = r.sections.filter((s) => !S.sem || s.semester === S.sem);
  const here = at(r, d, q);
  const busyT = new Set(here.flatMap((c) => c.teachers.map((t) => t.id))), busyR = new Set(here.flatMap((c) => c.rooms));
  const freeT = r.teachers.filter((t) => !busyT.has(t.id) && !t.unavailable.some(([x, y]) => x === d && y === q));
  const rows = secs.flatMap((s) => {
    const cs = at(r, d, q, s.id);
    if (!cs.length) return [h("tr", null, h("td", null, h("b", null, s.name)), h("td", { colspan: 4, class: "muted" }, closed(r, d, q, s.id) ? "No-class period" : "Free"))];
    return cs.map((c, i) => h("tr", null, i ? null : h("td", { rowspan: cs.length }, h("a", { href: "#", onclick: (e) => { e.preventDefault(); S.cls = s.id; location.hash = location.hash.replace(/analysis.*$/, "analysis/class"); } }, h("b", null, s.name))),
      h("td", null, h("b", null, c.label), c.subject ? h("div", { class: "small muted" }, `${c.code} ${c.subject}`) : null), h("td", null, c.batch !== null ? `Lab, batch ${c.batch + 1}` : c.lab ? "Lab" : c.sections.length > 1 ? "Shared class" : "Class", c.duration > 1 ? h("div", { class: "small muted" }, `${r.periods[c.period].label} to ${r.periods[c.period + c.duration - 1]?.label}`) : null),
      h("td", null, c.teachers.map((t) => t.name).join(", ") || h("span", { class: "muted" }, "—")), h("td", null, c.rooms.join(", ") || h("span", { class: "muted" }, "—"))));
  });
  const names = (xs) => (xs.length ? xs.join(", ") : "none");
  box.replaceChildren(
    h("div", { class: "toolbar" }, dayPick(r, redraw), field("Hour", pick(r.periods.map((_, i) => [i, pname(r, i)]), q, (v) => { S.period = +v; redraw(); })), semPick(r, redraw),
      U.btn("Previous hour", "chevronLeft", () => { if (S.period > 0) S.period--; else { S.period = r.periods.length - 1; S.day = (S.day + r.days.length - 1) % r.days.length; } redraw(); }, "sm"),
      U.btn("Next hour", "chevronRight", () => { if (S.period < r.periods.length - 1) S.period++; else { S.period = 0; S.day = (S.day + 1) % r.days.length; } redraw(); }, "sm")),
    U.card(`${r.days[d]}, ${pname(r, q)}`, `${secs.filter((s) => at(r, d, q, s.id).length).length} of ${secs.length} classes engaged`, tbl(["Class", "Subject", "Type", "Faculty", "Room"], rows)),
    h("div", { class: "grid2" }, U.card(`Free faculty (${freeT.length})`, null, h("div", { class: "card-b small" }, names(freeT.map((t) => t.name)))),
      U.card("Free rooms", null, h("div", { class: "card-b small" }, h("div", null, h("b", null, "Laboratories: "), names(r.rooms.filter((x) => x.type === "lab" && !busyR.has(x.name)).map((x) => x.name))),
        h("div", { style: "margin-top:6px" }, h("b", null, "Lecture halls: "), names(r.rooms.filter((x) => x.type !== "lab" && !busyR.has(x.name)).map((x) => x.name)))))),
  );
}

/* ---------------------------------------------------------------- by class */
function drawClass(box, r) {
  defaults(r);
  const redraw = () => drawClass(box, r);
  const s = r.secs[S.cls];
  if (!s) return box.replaceChildren(U.callout("There are no sections in this term."));
  const subs = r.subjects.flatMap((x) => x.rows.filter((y) => y.section_id === s.id).map((y) => [x, y]));
  const cell = (d, q) => {
    const cs = at(r, d, q, s.id);
    if (!cs.length) return h("td", { class: closed(r, d, q, s.id) ? "shut" : "" }, h("span", { class: "muted small" }, closed(r, d, q, s.id) ? "no class" : "free"));
    if (cs.every((c) => c.period < q)) return null;
    return h("td", { colspan: cs[0].duration, class: cs[0].lab ? "used" : "" }, cs.map((c) => h("div", { class: "acell" }, h("b", null, c.label), h("div", { class: "small muted" }, [c.teachers.map((t) => t.name).join(", "), c.rooms.join(", ")].filter(Boolean).join(" · ")))));
  };
  box.replaceChildren(
    h("div", { class: "toolbar" }, field("Class", pick(r.sections.map((x) => [x.id, `${x.name}${x.semester ? ` (semester ${x.semester})` : ""}`]), S.cls, (v) => { S.cls = v; redraw(); }))),
    U.card(`${s.name}: all classes of the week`, `${s.strength} students`, h("div", { class: "tablewrap" }, h("table", { class: "data matrix" }, cols(["Day", ...r.periods.map((p) => h("span", null, p.label, h("div", { class: "small", style: "font-weight:400" }, p.start ? `${p.start}–${p.end}` : "")))]),
      h("tbody", null, r.days.map((d, i) => h("tr", null, h("th", null, d), r.periods.map((_, q) => cell(i, q)))))))),
    U.card("Subjects of this class", `${subs.reduce((n, [, y]) => n + y.placed, 0)} hours a week`, tbl(["Code", "Subject", "Type", "Faculty", ["Hours", "num"], "Days"], subs.map(([x, y]) => h("tr", null, h("td", null, x.code), h("td", null, x.name), h("td", null, y.kind), h("td", null, y.teachers.join(", ")), h("td", { class: "num" }, hours(y)), h("td", null, y.days.join(", ")))))),
  );
}
const hours = (y) => (y.state === "ok" ? y.placed : h("span", { class: "bad-txt" }, `${y.placed} of ${y.need}`));

/* ---------------------------------------------------------------- day-wise */
function drawDay(box, r) {
  defaults(r);
  const x = r.by_day[S.day];
  const max = Math.max(1, ...r.by_day.map((d) => d.class_periods));
  const halls = r.rooms.filter((y) => y.type !== "lab").length, labs = r.rooms.filter((y) => y.type === "lab").length;
  box.replaceChildren(
    U.card("The week, day by day", "Hours taught to all classes together", tbl(["Day", "Class hours", ["Faculty without a class", "num"], "Classes with a free hour in between", "Faculty over the daily limit"], r.by_day.map((d) => h("tr", { class: "click" + (d.day === S.day ? " sel" : ""), onclick: () => { S.day = d.day; drawDay(box, r); } },
      h("td", null, h("b", null, d.name)), h("td", null, h("div", { class: "row", style: "flex-wrap:nowrap" }, h("div", { class: "bar grow" }, h("div", { style: `width:${Math.round((100 * d.class_periods) / max)}%` })), h("span", { class: "small", style: "min-width:32px;text-align:right" }, d.class_periods))),
      h("td", { class: "num" }, d.teachers_free), h("td", { class: "small" }, d.gaps.map((g) => `${g.section} (${g.periods.map((q) => r.periods[q].label).join(", ")})`).join(", ") || "none"), h("td", { class: "small" }, d.over.join(", ") || "none"))))),
    U.card(`${x.name}, hour by hour`, null, tbl(["Hour", ["Classes engaged", "num"], ["Faculty engaged", "num"], ["Halls in use", "num"], ["Labs in use", "num"], "Classes that are free"], x.periods.map((p) => h("tr", null, h("td", null, h("a", { href: "#", onclick: (e) => { e.preventDefault(); S.period = p.period; location.hash = location.hash.replace(/analysis.*$/, "analysis/hour"); } }, pname(r, p.period))),
      h("td", { class: "num" }, `${p.sections} / ${r.sections.length}`), h("td", { class: "num" }, `${p.teachers} / ${r.teachers.length}`), h("td", { class: "num" }, `${p.halls} / ${halls}`), h("td", { class: "num" }, `${p.labs} / ${labs}`),
      h("td", { class: "small" }, p.closed ? "No-class period" : p.free_sections.join(", ") || "none"))))),
    U.card("Hours of each class on each day", null, tbl(["Class", ...r.days.map((d) => [d, "num"]), ["Week", "num"]], r.sections.map((s) => { const v = r.by_day.map((d) => d.sections[s.id] || 0); return h("tr", null, h("td", null, h("b", null, s.name)), v.map((n) => h("td", { class: "num" + (n ? "" : " muted") }, n)), h("td", { class: "num" }, h("b", null, v.reduce((a, b) => a + b, 0)))); }))),
  );
}

/* ---------------------------------------------------------------- subjects */
function drawSubjects(box, r) {
  const redraw = () => drawSubjects(box, r);
  const list = r.subjects.filter((s) => (!S.sem || s.semesters.includes(S.sem)) && (!S.q || JSON.stringify([s.code, s.name, s.short, s.rows.map((y) => [y.section, y.teachers])]).toLowerCase().includes(S.q.toLowerCase())));
  const bad = r.subjects.flatMap((s) => s.rows.filter((y) => y.state !== "ok").map((y) => `${s.short || s.name} ${y.section}: ${y.placed} of ${y.need} hours`));
  const none = r.subjects.flatMap((s) => s.rows.filter((y) => !y.teachers.length && !s.activity).map((y) => `${s.short || s.name} ${y.section}`));
  const q = h("input", { type: "search", placeholder: "Subject, code, class or faculty", value: S.q, onchange: (e) => { S.q = e.target.value; redraw(); } });
  box.replaceChildren(
    h("div", { class: "toolbar" }, semPick(r, redraw), field("Search", q)),
    bad.length ? U.callout(h("span", null, h("b", null, `${bad.length} class(es) without the full hours: `), bad.slice(0, 12).join("; "), bad.length > 12 ? " …" : ""), "warn", "alert") : U.callout("Every subject has all of its hours in this timetable.", "ok", "check"),
    none.length ? U.callout(h("span", null, h("b", null, "No teacher allotted: "), none.join("; ")), "warn", "alert") : null,
    U.card("Allotment of subjects", `${list.length} subject(s)`, tbl(["Code", "Subject", "L-T-P", "Class", "Type", "Faculty", ["Hours a week", "num"], "Days"], list.flatMap((s) => s.rows.map((y, i) => h("tr", null,
      i ? null : [h("td", { rowspan: s.rows.length }, s.code), h("td", { rowspan: s.rows.length }, h("b", null, s.name), h("div", { class: "small muted" }, `${s.sections} class(es), ${s.teachers} faculty`)), h("td", { rowspan: s.rows.length }, s.ltp)],
      h("td", null, y.section), h("td", null, y.kind), h("td", null, y.teachers.join(", ") || (s.activity ? "—" : h("span", { class: "bad-txt" }, "not allotted"))), h("td", { class: "num" }, hours(y)), h("td", null, y.days.join(", "))))), "No subject matches.")),
    U.card("Subjects handled by each teacher", null, tbl(["Faculty", "Cadre", "Subjects", ["Number of subjects", "num"], ["Hours a week", "num"]], r.fairness.filter((t) => t.load).map((t) => h("tr", null, h("td", null, h("b", null, t.name)), h("td", null, t.cadre), h("td", null, t.subjects.join(", ")), h("td", { class: "num" }, t.subjects.length), h("td", { class: "num" }, t.load))))),
  );
}

/* ---------------------------------------------------------------- fair hours */
function drawFair(box, r) {
  const lab = { ok: ["Balanced", "ok"], uneven: ["Uneven", "warn"], only: ["Always the same hour", "bad"], none: ["No classes", "neutral"] };
  const rows = [...r.fairness].sort((a, b) => ["only", "uneven", "ok", "none"].indexOf(a.state) - ["only", "uneven", "ok", "none"].indexOf(b.state) || b.load - a.load);
  const n = (k) => rows.filter((x) => x.state === k).length;
  box.replaceChildren(
    n("only") ? U.callout(h("span", null, h("b", null, `${n("only")} teacher(s) always get the same hour. `), "Use “Fix after changes” or generate again; the goal “Share the hours fairly” is in Settings, under quality preferences."), "warn", "alert")
      : U.callout(`No teacher always gets the same hour of the day.${n("uneven") ? ` ${n("uneven")} teacher(s) get one hour much more often than the others.` : ""}`, n("uneven") ? "" : "ok", n("uneven") ? "info" : "check"),
    U.card("How often each hour comes to each teacher in a week", "Shaded = more often than an even share of the teacher's hours", h("div", { class: "tablewrap" }, h("table", { class: "data" }, cols(["Faculty", ...r.periods.map((p) => [h("span", null, p.label, h("div", { class: "small", style: "font-weight:400" }, p.start || "")), "num"]), ["Hours a week", "num"], ["Different hours", "num"], "Result"]),
      h("tbody", null, rows.map((t) => h("tr", null, h("td", null, h("b", null, t.name), h("div", { class: "small muted" }, t.cadre)), t.counts.map((c) => h("td", { class: "num" + (c > t.share ? " heat" : c ? "" : " muted") }, c || "–")), h("td", { class: "num" }, t.load), h("td", { class: "num" }, t.hours_used), h("td", null, U.badge(...lab[t.state], true)))))))),
  );
}
