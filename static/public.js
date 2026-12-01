import { h, entityGrid, collegeGrid, printHeader, signatures } from "./grid.js";
import { icon } from "./icons.js";

const $main = document.getElementById("main");
const $top = document.getElementById("brandbar");
const $foot = document.getElementById("foot");
const token = location.pathname.split("/").pop();

async function start() {
  let snap;
  try {
    const base = ((window.TT_CONFIG && window.TT_CONFIG.apiBase) || "").replace(/\/+$/, "");
    const r = await fetch(`${base}/api/public/${encodeURIComponent(token)}`);
    if (!r.ok) throw new Error("This timetable is not published, or the link is incorrect.");
    snap = await r.json();
  } catch (e) {
    $main.replaceChildren(h("div", { class: "callout warn" }, icon("alert", 18), e.message));
    return;
  }
  const st = snap.settings;
  $top.replaceChildren(
    h("img", { class: "emb", src: "/static/brand/pda-emblem.png", alt: "" }),
    h("div", { class: "inst" },
      st.society ? h("span", { class: "soc" }, st.society) : null,
      h("span", { class: "name" }, st.institution || "Time Table"),
      h("span", { class: "app" }, h("b", null, "Time Table"), st.department ? "  ·  " + st.department : "")),
  );
  $foot.replaceChildren(h("span", null, `© ${new Date().getFullYear()} `, h("b", null, st.institution || "")), h("span", { class: "dev" }, "Timetable Management System · Designed & developed by ", h("b", null, "Omkar Padashetty"), ", B.E. CSE, 5th Semester, Section B"));
  const nm = {
    section: Object.fromEntries(snap.sections.map((s) => [s.id, s.name])),
    teacher: Object.fromEntries(snap.teachers.map((t) => [t.id, t.short || t.name])),
    teacherFull: Object.fromEntries(snap.teachers.map((t) => [t.id, t.name])),
    room: Object.fromEntries(snap.rooms.map((r) => [r.id, r.name])),
    subject: Object.fromEntries(snap.subjects.map((s) => [s.id, s.short || s.code])),
  };
  const saved = new URLSearchParams(location.hash.slice(1));
  let mode = saved.get("m") || (snap.college ? "college" : "section");
  let who = saved.get("w") || "";
  const lists = {
    section: snap.sections.map((s) => [s.id, s.name]),
    teacher: snap.teachers.map((t) => [t.id, t.name]),
    room: snap.rooms.map((r) => [r.id, r.name]),
  };
  const status = { final: "Final", tentative: "Tentative", draft: "Draft" }[snap.status] || "";
  const title = `${status} Time Table ${st.term_label || ""}`.trim();

  function draw() {
    if (mode !== "college" && !lists[mode].some(([v]) => v === who)) who = lists[mode][0]?.[0] || "";
    history.replaceState(null, "", `#m=${mode}&w=${encodeURIComponent(who)}`);
    const seg = h("div", { class: "seg" }, [["college", "All sections"], ["section", "Section"], ["teacher", "Faculty"], ["room", "Room / lab"]].map(([k, l]) =>
      h("button", { class: mode === k ? "on" : "", onclick: () => { mode = k; draw(); } }, l)));
    const sel = mode === "college" ? null : h("select", { onchange: (e) => { who = e.target.value; draw(); } }, lists[mode].map(([v, l]) => h("option", { value: v, selected: v === who }, l)));
    const label = mode === "college" ? "" : mode === "section" ? ` — Section ${nm.section[who]}` : mode === "teacher" ? ` — ${nm.teacherFull[who]}` : ` — Room ${nm.room[who]}`;
    const grid = mode === "college" ? collegeGrid(snap.college, { teachers: false }) : entityGrid(st, snap.flats, mode, who, nm, {});
    $main.replaceChildren(
      h("div", { class: "pagehead" }, h("div", { class: "titles" }, h("h1", null, title), h("p", null, `Published ${new Date(snap.published_at * 1000).toLocaleString("en-IN")}`))),
      h("div", { class: "toolbar" }, seg, sel, h("span", { class: "grow" }), h("button", { onclick: () => window.print() }, icon("printer", 16), "Print")),
      h("div", { class: "ttwrap" }, printHeader(st, title + label), grid, signatures(st)),
    );
  }
  draw();
}

start();
