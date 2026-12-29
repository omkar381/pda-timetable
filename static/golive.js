// Administration > Demo and real use: fresh invented records for showing the system, and the one step that starts real use.
import { h } from "./grid.js";
import { icon } from "./icons.js";

let U = null;
export const init = (x) => { U = x; };

const date = (s) => new Date(s * 1000).toLocaleString("en-GB", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
const many = (n, one, more = one + "s") => `${n} ${n === 1 ? one : more}`;
const list = (items) => h("ul", { style: "margin:0;padding-left:20px;line-height:1.7" }, items.map((x) => h("li", null, x)));

/** The first passwords, shown once: the server does not keep them. */
function slips(people, back) {
  let saved = false;
  const leave = (e) => { if (!saved) { e.preventDefault(); e.returnValue = ""; } };
  window.addEventListener("beforeunload", leave);
  window.addEventListener("hashchange", () => window.removeEventListener("beforeunload", leave), { once: true });
  const save = U.btn("Save the slips (PDF)", "download", () => U.guarded(async () => { if (await U.download("/api/golive/slips", { people })) saved = true; }), "primary");
  return U.card("First passwords", "Print the slips, cut them and give each person their own. The passwords are shown only now.", h("div", { class: "card-b stack" },
    U.callout("Save the PDF before you leave this page. It holds everybody's first password, so delete the file after printing.", "warn", "alert"),
    h("div", { class: "row", style: "gap:10px" }, save, U.btn("Back", null, back)),
    h("div", { class: "tablewrap", style: "max-height:520px" }, h("table", { class: "data" }, h("thead", null, h("tr", null, h("th", null, "Name"), h("th", null, "Username"), h("th", null, "First password"))),
      h("tbody", null, people.map((p) => h("tr", null, h("td", null, p.name), h("td", null, p.username), h("td", null, h("b", null, p.password)))))))));
}

export async function view($main, alive) {
  const s = await U.api("GET", "/api/golive");
  if (!alive()) return;
  const again = () => view($main, alive);
  const n = s.counts;
  const head = (sub) => U.pageHead("Demo and real use", sub);

  if (s.since) {
    const renew = U.btn("Make new slips", "key", async () => {
      if (!(await U.confirmBox(`Make new first passwords for ${many(n.waiting, "person", "people")}? The slips given to them earlier stop working. People who have already logged in are not affected.`, "Make new slips"))) return;
      await U.guarded(async () => { const r = await U.api("POST", "/api/golive/passwords"); $main.replaceChildren(head("In real use"), slips(r.people, again)); });
    }, "primary");
    $main.replaceChildren(head(`In real use since ${date(s.since)}`),
      U.callout("The demo is over. Demo records can no longer be created, and nothing here can remove leave records.", "ok", "check"),
      U.card("People who have not logged in yet", null, h("div", { class: "card-b stack" },
        h("p", { style: "margin:0" }, n.waiting ? `${many(n.waiting, "person has", "people have")} not chosen a password yet.` : "Everybody has chosen a password."),
        n.waiting ? h("div", null, renew) : null)));
    return;
  }

  if (!s.owner) {
    $main.replaceChildren(head("The super admin starts real use"), U.callout(s.demo ? "The leave records in the system are invented, for showing it. The super admin removes them when the college begins." : "Real use has not been started yet. The super admin does this once.", "", "info"));
    return;
  }

  const running = s.refresh?.state === "running";
  if (running) setTimeout(() => { if (alive()) U.guarded(again); }, 3000);
  const demo = !s.demo ? null : U.card("Show the system", "Invented leave applications, class requests and circulars", h("div", { class: "card-b stack" },
    h("p", { style: "margin:0" }, `There are ${many(n.leave, "leave application")} and ${many(n.circulars, "circular")} now${n.last_leave ? `, made on ${date(n.last_leave)}` : ""}. With fresh records the dates count from today, so the inbox of the HOD and the principal has something to decide.`),
    s.refresh?.state === "done" ? U.callout("The demo has fresh records.", "ok", "check") : s.refresh?.state === "failed" ? U.callout("The records could not all be made. Press the button again.", "warn", "alert") : null,
    running ? h("div", { class: "row", role: "status", style: "gap:10px" }, h("span", { class: "spinner" }), "Making fresh records. This takes up to a few minutes on a small server; you can leave this page.")
      : h("div", null, U.btn("Make fresh demo records", "refresh", async () => {
        if (!(await U.confirmBox("All leave applications, class requests, circulars and notifications in the system are removed and invented ones are made again. The timetable and the logins stay.", "Make fresh records"))) return;
        await U.guarded(async () => { await U.api("POST", "/api/golive/demo"); await again(); });
      }))));

  const word = h("input", { type: "text", autocomplete: "off", "aria-label": "Type START to confirm", placeholder: "START", style: "width:160px" });
  const pick = (value, title, text) => h("label", { class: "row", style: "gap:10px;align-items:flex-start;flex-wrap:nowrap" }, h("input", { type: "radio", name: "golive-leave", value, style: "margin-top:3px" }), h("span", null, h("b", null, title), h("br"), text));
  const choice = h("div", { class: "stack", role: "radiogroup", "aria-label": "Leave" },
    pick("open", "Teachers can apply for leave now", "with the days and rules as they are in the system. The college office has not confirmed them yet; they can be corrected later under Leave rules."),
    pick("closed", "Leave stays closed for now", "Timetable, inbox, circulars and examinations work. The HOD opens each leave type after checking its rule."));
  const start = U.btn("Start real use", "check", () => U.guarded(async () => {
    const leave = choice.querySelector("input:checked")?.value;
    if (!leave) return U.toast("Choose whether teachers can apply for leave now.", true);
    if (word.value.trim().toUpperCase() !== "START") { word.focus(); return U.toast("Type START to confirm.", true); }
    U.toast("Starting. This takes about a minute; keep the page open.");
    const r = await U.api("POST", "/api/golive/start", { confirm: word.value, leave });
    $main.replaceChildren(head("Real use has started"), U.callout("The records from the demo are gone. The system is ready for the college.", "ok", "check"), slips(r.people, again));
    U.recount();
    window.scrollTo(0, 0);
  }), "primary", running ? { disabled: true } : {});
  $main.replaceChildren(head(s.demo ? "The system shows invented leave records now" : "Real use has not been started yet"),
    demo || "",
    U.card("Start real use", "Do this once, when the college begins to work with the system", h("div", { class: "card-b stack" },
      h("div", { class: "grid2" },
        h("div", null, h("h3", { style: "margin:0 0 4px" }, "Removed"), list([many(n.leave, "leave application") + " with documents and balances", many(n.requests, "class request"), many(n.circulars, "circular"), "All notifications", "The present passwords of the teachers and the principal"])),
        h("div", null, h("h3", { style: "margin:0 0 4px" }, "Kept"), list([many(n.timetables, "timetable") + " with all master data", many(n.exams, "examination timetable"), "Holidays, leave rules and letterhead", "The accounts of the super admin and the HOD", "A login for every teacher, with a new first password on a slip"]))),
      h("h3", { style: "margin:6px 0 0" }, "Leave"), choice,
      h("h3", { style: "margin:6px 0 0" }, "Confirm"),
      h("p", { style: "margin:0" }, "This cannot be undone. Save a copy of the data first if you want to keep the demo."),
      h("div", { class: "row", style: "gap:10px;align-items:flex-end" },
        U.btn("Save a copy", "download", () => U.guarded(() => U.download("/api/golive/copy"))),
        h("label", { class: "field" }, "Type START", word), start))));
}
