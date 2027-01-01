// Shared helpers: DOM building and timetable grids (used by the app and the public page).

// Never print "null"/"undefined" when an optional piece of the page is left out.
for (const m of ["append", "replaceChildren"]) {
  const orig = Element.prototype[m];
  Element.prototype[m] = function (...kids) {
    return orig.apply(this, kids.filter((k) => k !== null && k !== undefined && k !== false));
  };
}

export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "style") el.setAttribute("style", v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (k === "selected") el.selected = !!v;
      else if (k === "disabled") el.disabled = !!v;
      else if (k === "html") throw new Error("html not allowed");
      else el.setAttribute(k, v === true ? "" : String(v));
    }
  }
  const add = (k) => {
    if (k === null || k === undefined || k === false) return;
    if (Array.isArray(k)) return k.forEach(add);
    el.appendChild(k instanceof Node ? k : document.createTextNode(String(k)));
  };
  kids.forEach(add);
  return el;
}

/** Who made this software: the same words in the footer, on the public timetable and in the phone app. */
export const credits = () => h("p", { class: "credits" }, "Developed by ", h("b", null, "Kaotilya Business Technologies"), " and ", h("b", null, "Omkar Padashetty"), h("small", null, "With ", h("b", null, "Pruthviraj")));

export function names(data) {
  const m = (arr, f) => Object.fromEntries(arr.map((x) => [x.id, f(x)]));
  return {
    section: m(data.sections, (s) => s.name),
    teacher: m(data.teachers, (t) => t.short || t.name),
    teacherFull: m(data.teachers, (t) => t.name),
    room: m(data.rooms, (r) => r.name),
    subject: m(data.subjects, (s) => s.short || s.code),
  };
}

const HUES = new Map();
export function hue(key) {
  if (!HUES.has(key)) {
    let x = 0;
    for (const c of String(key)) x = (x * 31 + c.charCodeAt(0)) >>> 0;
    HUES.set(key, x % 360);
  }
  return HUES.get(key);
}

// Group flats into cell items for one entity ("section" | "teacher" | "room" | "all").
export function groupItems(flats, who, id) {
  const groups = new Map();
  for (const f of flats) {
    if (who === "section" && !f.sections.includes(id)) continue;
    if (who === "teacher" && !f.teachers.includes(id)) continue;
    if (who === "room" && !f.rooms.includes(id)) continue;
    let k;
    if (f.entry !== null && f.entry !== undefined) k = `e${f.entry}`;
    else if (f.batch !== null && f.batch !== undefined) k = `r|${f.day}|${f.period}|${f.duration}|${f.sections.join(",")}`;
    else k = `f${f.id}`;
    if (!groups.has(k)) groups.set(k, { key: k, day: f.day, period: f.period, duration: f.duration, parts: [] });
    groups.get(k).parts.push(f);
  }
  const byDay = {};
  for (const g of groups.values()) {
    g.parts.sort((a, b) => (a.batch ?? -1) - (b.batch ?? -1));
    g.lab = g.parts.some((p) => p.batch !== null && p.batch !== undefined);
    g.entry = g.parts[0].entry;
    g.color = hue(g.parts[0].unit || g.parts[0].subject || g.parts[0].label);
    (byDay[g.day] ||= []).push(g);
  }
  return byDay;
}

function partView(p, who, nm) {
  const rooms = p.rooms.filter(Boolean).map((r) => nm.room[r] || "?");
  const missingRoom = p.rooms.length && !p.rooms.some(Boolean);
  const lines = [h("b", null, p.label)];
  if (who !== "room") {
    if (rooms.length) lines.push(h("span", { class: "rm" }, ` (${rooms.join(",")})`));
    else if (missingRoom) lines.push(h("span", { class: "rm bad-txt" }, " (no room)"));
  }
  if (who === "teacher" || who === "room") lines.push(h("span", { class: "sc" }, " " + p.sections.map((s) => nm.section[s] || "?").join(",")));
  const out = [h("div", { class: "ln" }, lines)];
  if ((who === "section" || who === "room") && p.teachers.length)
    out.push(h("div", { class: "tc" }, p.teachers.map((t) => nm.teacher[t] || "?").join(", ")));
  return out;
}

function itemCell(g, who, nm, opts, extraClass = "") {
  const ids = g.parts.map((p) => p.id);
  let cls = "it" + (g.lab ? " lab" : "") + extraClass;
  if (ids.some((i) => opts.bad?.has(i))) cls += " bad";
  else if (ids.some((i) => opts.warn?.has(i))) cls += " warn";
  if (opts.selectedIds && ids.some((i) => opts.selectedIds.has(i))) cls += " sel";
  if (g.parts.some((p) => p.locked)) cls += " locked";
  const div = h(
    "div",
    {
      class: cls,
      style: `--h:${g.color}`,
      title: g.parts.map((p) => p.label).join(" / "),
      onclick: opts.onClick ? (ev) => { ev.stopPropagation(); opts.onClick(g); } : null,
    },
    g.parts.map((p) => partView(p, who, nm)),
  );
  return div;
}

function rowCells(settings, items, who, nm, opts, day) {
  const P = settings.periods.length;
  const cover = Array.from({ length: P }, () => []);
  items.forEach((g, i) => {
    for (let q = g.period; q < Math.min(P, g.period + g.duration); q++) cover[q].push(i);
  });
  const tds = [];
  let q = 0;
  while (q < P) {
    const brk = settings.periods[q].break_after !== "none" ? " brk" : "";
    const starting = items.map((g, i) => [g, i]).filter(([g]) => g.period === q);
    const clean = starting.length === 1 && (() => {
      const [g, i] = starting[0];
      for (let x = g.period; x < Math.min(P, g.period + g.duration); x++) if (cover[x].length !== 1) return false;
      return true;
    })();
    if (clean) {
      const [g] = starting[0];
      const span = Math.min(P - q, g.duration);
      const endBrk = settings.periods[q + span - 1].break_after !== "none" ? " brk" : "";
      tds.push(h("td", { colspan: span, class: "cell" + endBrk }, itemCell(g, who, nm, opts)));
      q += span;
      continue;
    }
    const here = cover[q].map((i) => items[i]);
    tds.push(
      h(
        "td",
        {
          class: "cell" + brk + (here.length > 1 ? " clash" : "") + (here.length === 0 ? " empty" : ""),
          onclick: here.length === 0 && opts.onEmpty ? () => opts.onEmpty(day, q) : null,
        },
        here.map((g) => itemCell(g, who, nm, opts, g.period !== q ? " cont" : "")),
      ),
    );
    q++;
  }
  return tds;
}

function headRow(settings, first) {
  return h(
    "tr",
    null,
    first.map((f) => h("th", { class: "rh" }, f)),
    settings.periods.map((p) =>
      h("th", { class: p.break_after !== "none" ? "brk" : "" }, h("div", null, p.label), p.start ? h("small", null, `${p.start}-${p.end}`) : null),
    ),
  );
}

export function entityGrid(settings, flats, who, id, nm, opts = {}) {
  const byDay = groupItems(flats, who, id);
  return h(
    "table",
    { class: "tt" },
    h("thead", null, headRow(settings, ["Day"])),
    h(
      "tbody",
      null,
      settings.days.map((d, di) => h("tr", null, h("th", { class: "rh" }, d), rowCells(settings, byDay[di] || [], who, nm, opts, di))),
    ),
  );
}

export function masterGrid(settings, sections, flats, nm, opts = {}) {
  const per = Object.fromEntries(sections.map((s) => [s.id, groupItems(flats, "section", s.id)]));
  const body = [];
  settings.days.forEach((d, di) => {
    sections.forEach((s, si) => {
      body.push(
        h(
          "tr",
          { class: si === 0 ? "daystart" : "" },
          si === 0 ? h("th", { class: "rh day", rowspan: sections.length }, d) : null,
          h("th", { class: "rh sec" }, s.name),
          rowCells(settings, (per[s.id][di] || []), "master", nm, opts, di),
        ),
      );
    });
  });
  return h("table", { class: "tt master" }, h("thead", null, headRow(settings, ["Day", "Section"])), h("tbody", null, body));
}

export function printHeader(settings, title) {
  return h(
    "div",
    { class: "print-head" },
    h("img", { src: "/static/brand/pda-emblem.png", alt: "" }),
    h(
      "div",
      { class: "ph" },
      settings.society ? h("div", { class: "ph0" }, settings.society.toUpperCase()) : null,
      settings.institution ? h("div", { class: "ph1" }, settings.institution.toUpperCase()) : null,
      settings.department ? h("div", { class: "ph2" }, settings.department.toUpperCase()) : null,
      h("div", { class: "ph3" }, title.toUpperCase()),
    ),
  );
}

export function signatures(settings, semester = "") {
  const first = ["1", "2"].includes(String(semester || "").trim()) && (settings.first_year_signatures || []).length;
  const list = first ? settings.first_year_signatures : settings.signatures || [];
  return h("div", { class: "sigs" }, list.map((s) => h("div", null, h("div", { class: "line" }), "Signature of " + s)));
}

// The department's own printed layout: day blocks, sections grouped by semester, lunch column.
export function collegeGrid(m, opts = {}) {
  const head = h(
    "tr",
    null,
    h("th", { class: "day" }, "Day"),
    h("th", { class: "sec" }, "Sem / Period"),
    m.columns.map((c) =>
      c.kind === "lunch"
        ? h("th", { class: "lunch" }, h("small", null, c.time || ""))
        : h("th", { class: c.brk === "short" ? "brk" : "" }, c.label, c.time ? h("small", null, c.time) : null),
    ),
  );
  const brkCols = new Set(m.columns.map((c, i) => (c.brk === "short" ? i : -1)).filter((i) => i >= 0));
  const body = [];
  m.days.forEach((d) => {
    d.rows.forEach((row, ri) => {
      const tds = row.cells.map((c) => {
        if (c.kind === "lunch") return h("td", { class: "lunch", rowspan: c.rowspan }, h("span", null, "LUNCH BREAK"));
        let cls = c.kind === "empty" ? "" : c.kind;
        if (c.text) cls += " c";
        if (c.bad) cls += " bad";
        else if (c.warn) cls += " warn";
        if (c.locked) cls += " locked";
        if (opts.selectedIds && (c.ids || []).some((i) => opts.selectedIds.has(i))) cls += " sel";
        if (brkCols.has(c.col + c.colspan - 1)) cls += " brk";
        return h(
          "td",
          {
            class: cls.trim(),
            colspan: c.colspan > 1 ? c.colspan : null,
            rowspan: c.rowspan > 1 ? c.rowspan : null,
            title: c.text ? c.text + (c.teachers ? `\n${c.teachers}` : "") : null,
            onclick: c.text && opts.onClick ? () => opts.onClick(c) : null,
          },
          c.text || "",
          c.text && opts.teachers && c.teachers ? h("span", { class: "tch" }, c.teachers) : null,
        );
      });
      body.push(
        h(
          "tr",
          { class: (ri === 0 ? "daystart" : "") + (row.group_start ? " semstart" : "") },
          ri === 0 ? h("th", { class: "day", rowspan: d.rows.length }, h("span", null, d.name.toUpperCase())) : null,
          h("th", { class: "sec", title: row.name }, row.label),
          tds,
        ),
      );
    });
  });
  return h("table", { class: "college" }, h("thead", null, head), h("tbody", null, body));
}
