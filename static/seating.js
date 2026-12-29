// Seating plans: sequence number + USN for every student, stickers for the tables (CIE and SEE).
import { h } from "./grid.js";
import { icon } from "./icons.js";

let U = null;
export const init = (ctx) => (U = ctx);
const dmy = (d) => (d ? d.split("-").reverse().join("-") : "");

export async function listView(body, term) {
  const list = await U.api("GET", `/api/terms/${term.id}/seatings`);
  body.append(
    U.pageHead("Seating & table stickers", "Every student gets a sequence number at a table and a sticker with that number and the USN. For CIE tests and semester end examinations.",
      [U.canEdit() ? U.btn("New seating plan", "plus", () => (location.hash = `#/term/${term.id}/seating/new`), "primary") : null]),
    U.card("Seating plans of this term", null, h("div", { class: "tablewrap" }, h("table", { class: "data" }, h("thead", null, h("tr", null, ["Examination", "Type", "Date", "Classes", "Halls", "Last changed", ""].map((x) => h("th", null, x)))),
      h("tbody", null, list.length ? list.map((s) => h("tr", null, h("td", null, h("a", { href: `#/term/${term.id}/seating/${s.id}`, style: "font-weight:600" }, s.title)), h("td", null, s.kind), h("td", null, [dmy(s.date), s.session].filter(Boolean).join(", ") || "—"),
        h("td", null, s.classes.join(", ")), h("td", null, s.halls.join(", ")), h("td", null, U.fmtTime(s.updated_at)), h("td", null, U.btn("Open", "chevronRight", () => (location.hash = `#/term/${term.id}/seating/${s.id}`), "sm"))))
        : h("tr", null, h("td", { colspan: 7 }, h("div", { class: "empty-state" }, icon("clipboard", 30), h("div", null, "No seating plan yet."))))))))
  );
}

export async function planView(body, term, id) {
  const box = h("div");
  body.append(box);
  if (id === "new") return edit(box, term, null);
  show(box, term, await U.api("GET", `/api/seatings/${id}`));
}

/* ---------------------------------------------------------------- the finished plan */
function show(box, term, s) {
  const p = s.plan, r = s.result;
  const base = `/api/seatings/${s.id}`;
  let hall = r.halls.find((x) => x.count)?.name;
  const chart = h("div");
  const drawHall = () => {
    const x = r.halls.find((y) => y.name === hall);
    if (!x) return;
    chart.replaceChildren(
      h("div", { class: "row", style: "margin-bottom:8px" }, h("label", { class: "field" }, "Hall", h("select", { onchange: (e) => { hall = e.target.value; drawHall(); } }, r.halls.filter((y) => y.count).map((y) => h("option", { value: y.name, selected: y.name === hall }, `${y.name} (${y.count} students)`)))),
        U.btn("Stickers of this hall", "download", () => stickers(hall), "sm")),
      h("div", { class: "tablewrap" }, h("table", { class: "seats" }, h("caption", null, "Blackboard side"), h("tbody", null, x.grid.map((row) => h("tr", null, row.map((c) => (c ? h("td", { class: `g${c.g % 4}` }, h("b", null, c.no), h("span", null, c.usn), h("small", null, p.groups[c.g].name)) : h("td", { class: "none" })))))))));
  };
  const stickers = async (only = "") => {
    const sel = h("select", null, [["24", "24 on a sheet (70 × 37 mm)"], ["14", "14 on a sheet (105 × 42 mm)"], ["40", "40 on a sheet (52 × 30 mm)"]].map(([v, l]) => h("option", { value: v }, l)));
    const ok = await U.modal(only ? `Stickers of hall ${only}` : "Stickers for all halls", h("div", { class: "stack" }, h("label", { class: "field" }, "Size", sel),
      h("p", { class: "muted small", style: "margin:0" }, "Print on A4 sticker sheets at 100 % (“Actual size”), or on plain paper and cut along the lines.")), [{ label: "Cancel", value: false }, { label: "Download PDF", value: true, primary: true }]);
    if (ok === true) U.download(`${base}/stickers.pdf?${new URLSearchParams({ layout: sel.value, hall: only })}`);
  };
  box.replaceChildren(
    U.pageHead(p.title, [p.kind, dmy(p.date), p.session, `${r.total} students`, `${r.halls.filter((x) => x.count).length} halls`].filter(Boolean).join(" · "), [
      U.btn("Stickers", "download", () => stickers(), "primary"), U.btn("Hall lists & charts (PDF)", "file", () => U.download(`${base}/charts.pdf`)), U.btn("Excel", "sheet", () => U.download(`${base}/list.xlsx`)),
      U.canEdit() ? U.btn("Change", "settings", () => edit(box, term, s)) : null,
      U.canEdit() ? U.btn("Delete", "trash", async () => { if (await U.confirmBox(`Delete the seating plan “${p.title}”? You can bring it back for 30 days under “Recently deleted”.`, "Delete", true)) U.guarded(async () => { await U.api("DELETE", base); location.hash = `#/term/${term.id}/seating`; }); }, "danger") : null]),
    ...r.notes.map((n) => U.callout(n, "", "info")),
    U.card("Which class sits in which hall", `${r.total} students, ${r.capacity} seats`, h("div", { class: "tablewrap" }, h("table", { class: "data" }, h("thead", null, h("tr", null, ["Hall", "Class", "Subject", "USN", "Sequence no.", "Students"].map((x, i) => h("th", { class: i === 5 ? "num" : "" }, x)))),
      h("tbody", null, r.halls.filter((x) => x.count).flatMap((x) => x.summary.map((y, i) => h("tr", null, i ? null : h("td", { rowspan: x.summary.length }, h("b", null, x.name)), h("td", null, y.class), h("td", null, y.subject), h("td", null, y.ranges), h("td", null, y.numbers), h("td", { class: "num" }, y.count)))))))),
    U.card("Tables in the hall", "Sequence numbers run down each column, from the front to the back", h("div", { class: "card-b" }, chart)));
  drawHall();
}

/* ---------------------------------------------------------------- the form */
async function edit(box, term, s) {
  const d = term.data;
  const p = s ? JSON.parse(JSON.stringify(s.plan)) : { title: "1st IA Test", kind: "CIE", date: "", session: "", groups: [], halls: [], mixed: true, numbering: "all" };
  const tests = await U.api("GET", `/api/terms/${term.id}/tests`).then((x) => x.tests).catch(() => []);
  const secs = d.sections, rooms = d.rooms;
  const short = (us) => { // 001, 002, 003 -> 001-003
    const out = [];
    for (const u of us) {
      const m = /^(.*?)(\d+)$/.exec(u);
      const l = out[out.length - 1];
      if (m && l && l.pre === m[1] && l.len === m[2].length && l.to + 1 === +m[2]) { l.to = +m[2]; l.last = m[2]; } else out.push(m ? { pre: m[1], len: m[2].length, from: m[2], to: +m[2], last: m[2] } : { raw: u });
    }
    return out.map((x) => x.raw || (x.from === x.last ? x.pre + x.from : `${x.pre}${x.from}-${x.last}`)).join(", ");
  };
  const addSection = (sec) => p.groups.push({ name: sec.name, subject: "", usns: short(sec.usns || []) });
  const addRoom = (r) => { const cols = r.capacity <= 24 ? 4 : r.capacity <= 45 ? 5 : 6; p.halls.push({ name: r.name, rows: Math.max(1, Math.floor(r.capacity / cols)), cols }); };
  const num = (o, k, max, after) => h("input", { type: "number", min: 1, max, value: o[k], style: "width:80px", oninput: (e) => { o[k] = +e.target.value || 1; after(); } });
  const text = (o, k, attrs = {}) => h("input", { type: "text", value: o[k] || "", oninput: (e) => (o[k] = e.target.value), ...attrs });
  const groups = h("div"), halls = h("div"), sums = h("div", { class: "muted small" });
  const total = () => {
    const seats = p.halls.reduce((n, x) => n + x.rows * x.cols, 0);
    sums.replaceChildren(`${p.halls.length} hall(s) with ${seats} seats in all`);
  };
  const drawGroups = () => {
    const free = secs.filter((x) => !p.groups.some((g) => g.name === x.name));
    groups.replaceChildren(
      p.groups.length ? h("div", { class: "tablewrap" }, h("table", { class: "data edit" }, h("thead", null, h("tr", null, ["Class", "Subject (optional)", "USNs", ""].map((x) => h("th", null, x)))), h("tbody", null, p.groups.map((g, i) => h("tr", null,
        h("td", { style: "width:110px" }, text(g, "name", { maxlength: 40, "aria-label": "Class" })), h("td", { style: "width:170px" }, text(g, "subject", { maxlength: 60, "aria-label": "Subject" })),
        h("td", null, h("textarea", { rows: 2, style: "width:100%", "aria-label": `USNs of ${g.name}`, placeholder: "3PD23CS001-065, 3PD24CS400", oninput: (e) => (g.usns = e.target.value) }, g.usns)),
        h("td", { style: "width:90px" }, U.btn("Remove", null, () => { p.groups.splice(i, 1); drawGroups(); }, "sm"))))))) : h("div", { class: "muted" }, "Choose the classes that write this paper."),
      h("div", { class: "row", style: "margin-top:8px" }, free.length ? h("select", { onchange: (e) => { const x = secs.find((y) => y.id === e.target.value); if (x) { addSection(x); drawGroups(); } } }, h("option", { value: "" }, "Add a class of this term…"), free.map((x) => h("option", { value: x.id }, `${x.name} (${(x.usns || []).length ? `${x.usns.length} USNs` : "no USNs entered"})`))) : null,
        U.btn("Add another class", "plus", () => { p.groups.push({ name: "", subject: "", usns: "" }); drawGroups(); }, "sm")));
  };
  const drawHalls = () => {
    const free = rooms.filter((x) => !p.halls.some((g) => g.name === x.name));
    halls.replaceChildren(
      p.halls.length ? h("div", { class: "tablewrap" }, h("table", { class: "data edit", style: "max-width:720px" }, h("thead", null, h("tr", null, ["Hall", "Rows (front to back)", "Columns (left to right)", "Seats", ""].map((x) => h("th", null, x)))), h("tbody", null, p.halls.map((x, i) => {
        const seats = h("td", { class: "num" }, x.rows * x.cols);
        const after = () => { seats.textContent = x.rows * x.cols; total(); };
        return h("tr", null, h("td", null, text(x, "name", { maxlength: 40, "aria-label": "Hall" })), h("td", null, num(x, "rows", 40, after)), h("td", null, num(x, "cols", 30, after)), seats, h("td", null, U.btn("Remove", null, () => { p.halls.splice(i, 1); drawHalls(); }, "sm")));
      })))) : h("div", { class: "muted" }, "Choose the halls, in the order in which they are filled."),
      h("div", { class: "row", style: "margin-top:8px" }, free.length ? h("select", { onchange: (e) => { const x = rooms.find((y) => y.id === e.target.value); if (x) { addRoom(x); drawHalls(); } } }, h("option", { value: "" }, "Add a hall of this term…"), free.map((x) => h("option", { value: x.id }, `${x.name} (${x.capacity} seats)`))) : null,
        U.btn("Add another hall", "plus", () => { p.halls.push({ name: "", rows: 6, cols: 5 }); drawHalls(); }, "sm"), sums));
    total();
  };
  const date = h("input", { type: "date", value: p.date, oninput: (e) => (p.date = e.target.value) });
  const title = text(p, "title", { maxlength: 80 });
  const kind = h("select", { onchange: (e) => (p.kind = e.target.value) }, [["CIE", "CIE (internal test)"], ["SEE", "SEE (semester end examination)"]].map(([v, l]) => h("option", { value: v, selected: p.kind === v }, l)));
  const session = text(p, "session", { maxlength: 60, placeholder: "e.g. 10:00 to 11:15 AM" });
  const from = tests.length ? h("select", { onchange: (e) => U.guarded(async () => {
    const [tid, k] = e.target.value.split("|");
    if (!tid) return;
    const t = await U.api("GET", `/api/tests/${tid}`);
    const rows = t.rows.filter((r) => r.date && `${r.date} ${r.start}` === k);
    p.title = title.value = t.test.name; p.kind = kind.value = t.plan.kind; p.date = date.value = k.slice(0, 10); p.session = session.value = rows[0]?.time_text || "";
    p.groups = []; p.halls = [];
    for (const r of rows) {
      const sec = secs.find((x) => x.id === r.section);
      if (sec && !p.groups.some((g) => g.name === sec.name)) { addSection(sec); p.groups[p.groups.length - 1].subject = r.code; }
      for (const id of r.rooms) { const x = rooms.find((y) => y.id === id); if (x && !p.halls.some((y) => y.name === x.name)) addRoom(x); }
    }
    // every hall of the examination has its own staff on duty: share the students over all of them, as far as the seats allow
    const per = Math.ceil(rows.reduce((n, r) => n + (secs.find((x) => x.id === r.section)?.usns?.length || 0), 0) / Math.max(1, p.halls.length));
    for (const x of p.halls) if (per && x.rows * x.cols > per) { x.cols = Math.min(x.cols, 5); x.rows = Math.min(x.rows, Math.ceil(per / x.cols)); }
    drawGroups(); drawHalls();
    U.toast("Classes and halls taken over from the examination timetable. Check the rows and columns.");
  }) }, h("option", { value: "" }, "choose a session…")) : null;
  if (from) for (const t of tests) U.api("GET", `/api/tests/${t.id}`).then((v) => {
    const ks = [...new Set(v.rows.filter((r) => r.date).map((r) => `${r.date} ${r.start}`))].sort();
    if (ks.length) from.append(h("optgroup", { label: t.name }, ks.map((k) => h("option", { value: `${t.id}|${k}` }, `${dmy(k.slice(0, 10))}, ${k.slice(11)}`))));
  }).catch(() => {});
  const save = () => U.guarded(async () => {
    const r = s ? await U.api("PUT", `/api/seatings/${s.id}?revision=${s.revision}`, p) : await U.api("POST", `/api/terms/${term.id}/seatings`, p);
    U.toast("Seating plan saved.");
    if (s) show(box, term, r); else location.hash = `#/term/${term.id}/seating/${r.id}`;
  });
  const radio = (k, v, l, small) => h("label", { class: "row", style: "align-items:flex-start;flex-wrap:nowrap" }, h("input", { type: "radio", name: k, checked: p[k] === v, onchange: () => (p[k] = v) }), h("span", null, l, h("div", { class: "small muted" }, small)));
  drawGroups();
  drawHalls();
  box.replaceChildren(
    U.pageHead(s ? `Change ${s.plan.title}` : "New seating plan", "Choose the classes and the halls; the seats are worked out when you save."),
    U.card("Examination", null, h("div", { class: "card-b row", style: "align-items:flex-end" }, from ? h("label", { class: "field" }, "Take over from the examination timetable", from) : null,
      h("label", { class: "field" }, "Name", title), h("label", { class: "field" }, "Type", kind), h("label", { class: "field" }, "Date", date), h("label", { class: "field" }, "Session", session))),
    U.card("Classes and USNs", "Single numbers and ranges, separated by commas", h("div", { class: "card-b" }, groups)),
    U.card("Halls", null, h("div", { class: "card-b" }, halls)),
    U.card("Arrangement", null, h("div", { class: "card-b grid2" },
      h("div", { class: "stack" }, radio("mixed", true, "Mix the classes", "Students of the same class do not sit side by side"), radio("mixed", false, "Class after class", "In the order of the USNs")),
      h("div", { class: "stack" }, radio("numbering", "all", "One sequence through all halls", "Every number is used once in the examination"), radio("numbering", "hall", "Start from 1 in every hall", "")))),
    h("div", { class: "row end", style: "margin-top:14px" }, U.btn("Cancel", null, () => (s ? show(box, term, s) : (location.hash = `#/term/${term.id}/seating`))), U.btn("Save and arrange the seats", "check", save, "primary")));
}
