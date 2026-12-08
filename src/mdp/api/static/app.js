/* MedSecure: web interface.
   Everything is built with textContent / DOM nodes (never innerHTML), so document-derived
   strings cannot inject markup. No external scripts, fonts or requests. */
"use strict";

const root = document.getElementById("app");
const SVG_NS = "http://www.w3.org/2000/svg";
let me = null;

// ---------------------------------------------------------------- helpers
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, kids);
  return el;
}
function append(el, kids) {
  for (const k of kids.flat()) {
    if (k == null || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
// replaceChildren would print null/false as text, so go through append()
function put(el, ...kids) { el.replaceChildren(); append(el, kids); }
function svg(tag, attrs, ...kids) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  append(el, kids);
  return el;
}
const fmt = (n) => (typeof n === "number" ? n.toLocaleString("en-US", { maximumFractionDigits: 2 }) : n);
const isHidden = (v) => typeof v === "string" && v.startsWith("<");
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

async function api(path, opts = {}) {
  const init = { credentials: "same-origin", headers: { "X-Requested-With": "mdp-web" }, ...opts };
  if (opts.json) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.json);
  }
  const res = await fetch(path, init);
  if (res.status === 401 && path !== "/api/login") { me = null; renderSignIn(); throw new Error("signed-out"); }
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch (_) { /* keep status text */ }
    throw new Error(msg);
  }
  return res;
}
const getJSON = async (p) => (await api(p)).json();
const can = (c) => me && me.capabilities.includes(c);

// ---------------------------------------------------------------- brand
function logo(size = 36, onDark = true) {
  const g = svg("svg", { class: "logo", width: size, height: Math.round(size * 1.1), viewBox: "0 0 40 44", role: "img", "aria-label": "MedSecure logo" },
    svg("path", { d: "M20 2 L36 8 V22 C36 32 29 39 20 42 C11 39 4 32 4 22 V8 Z", fill: onDark ? "#ffffff" : "#0f2a4a" }),
    svg("path", { d: "M17 12h6v7h7v6h-7v7h-6v-7h-7v-6h7z", fill: onDark ? "#0f2a4a" : "#ffffff" }),
    svg("circle", { cx: 20, cy: 22, r: 2.2, fill: "#d9a21b" }));
  return g;
}
function wordmark(cls = "") {
  return h("span", { class: "wordmark " + cls }, h("b", {}, "Med"), "Secure");
}

// ---------------------------------------------------------------- sign in
function renderSignIn(message) {
  const err = h("p", { class: "err", role: "alert" }, message || "");
  const user = h("input", { type: "text", id: "u", autocomplete: "username", required: true, autocapitalize: "none" });
  const pass = h("input", { type: "password", id: "p", autocomplete: "current-password", required: true });
  const btn = h("button", { class: "btn primary", type: "submit" }, "Sign in");
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    btn.disabled = true;
    try {
      me = await (await api("/api/login", { json: { username: user.value, password: pass.value } })).json();
      location.hash = "#/overview";
      route();
    } catch (ex) {
      err.textContent = ex.message;
      btn.disabled = false;
      pass.value = "";
    }
  } },
  h("h2", {}, "Sign in"),
  h("p", { class: "sub" }, "Use the account your administrator created for you."),
  h("div", {}, h("label", { for: "u" }, "Username"), user),
  h("div", {}, h("label", { for: "p" }, "Password"), pass),
  err, btn);
  const point = (t, d) => h("li", {}, h("b", {}, t), h("span", {}, d));
  const side = h("section", { class: "signin-brand" },
    h("div", { class: "lockup" }, logo(54), h("div", {}, wordmark("big"), h("small", {}, "Protected clinical document analytics"))),
    h("ul", { class: "points" },
      point("Identifiers removed", "Names, contacts and IDs are stripped before anything is analysed."),
      point("Role-based access", "Analysts see aggregates; clinicians see pseudonymous records."),
      point("Every access logged", "A tamper-evident audit trail records who viewed what.")),
    h("p", { class: "demo-note" }, "Demonstration environment: synthetic patient data only."));
  put(root, h("div", { class: "signin" }, side, h("div", { class: "signin-form" }, form)));
  user.focus();
}

// ---------------------------------------------------------------- shell
const NAV = [
  { hash: "#/overview", label: "Cohort overview", need: "analytics" },
  { hash: "#/patients", label: "Patient records", need: "patients" },
  { hash: "#/progress", label: "Patient progress", need: "progress" },
  { hash: "#/upload", label: "Upload and processing", need: "upload" },
  { hash: "#/radiology", label: "Report explainer", need: "radiology" },
  { hash: "#/audit", label: "Audit log", need: "audit" },
];
const ROLE_NAME = { admin: "Administrator", clinician: "Clinician", analyst: "Analyst" };

function shell(active, content) {
  const tabs = h("nav", { class: "tabs", "aria-label": "Main" },
    NAV.filter((n) => can(n.need)).map((n) =>
      h("a", { href: n.hash, "aria-current": n.hash === active ? "page" : false }, n.label)));
  const top = h("header", { class: "topbar" },
    h("div", { class: "topbar-in" },
      h("a", { class: "brand", href: "#/overview", "aria-label": "MedSecure home" }, logo(34),
        h("span", { class: "brandtext" }, wordmark(), h("small", {}, "Protected clinical document analytics"))),
      h("div", { class: "badges", "aria-label": "Protections in force" },
        h("span", {}, "Identifiers removed"), h("span", {}, "Small groups hidden"), h("span", {}, "Access audited")),
      h("div", { class: "who" },
        h("span", { class: "avatar", "aria-hidden": "true" }, me.username.charAt(0).toUpperCase()),
        h("div", { class: "whotext" }, h("strong", {}, me.username), h("small", {}, ROLE_NAME[me.role])),
        h("button", { type: "button", onclick: async () => {
          try { await api("/api/logout", { method: "POST" }); } catch (_) { /* already signed out */ }
          me = null; renderSignIn();
        } }, "Sign out"))),
    h("div", { class: "tabsbar" }, h("div", { class: "tabs-in" }, tabs)));
  const foot = h("footer", { class: "foot" },
    "MedSecure · demonstration with synthetic data · descriptive statistics only, not diagnostic or clinical advice");
  put(root, h("div", { class: "shell" }, top, h("main", { class: "main", id: "main", tabindex: "-1" }, content), foot));
}

function pageHead(title, sub, actions) {
  return h("div", { class: "pagehead" }, h("div", {}, h("h1", {}, title), sub && h("p", {}, sub)),
    actions && h("div", { class: "actions" }, actions));
}

function download(name, label, primary) {
  return h("a", { class: "btn" + (primary ? " primary" : ""), href: "/api/export/" + name, download: name }, label);
}

// ---------------------------------------------------------------- charts
function hbars(rows, { nameKey = "name", valueKey = "patients", limit = 10, suffix = "", max: fixedMax = null, text = null } = {}) {
  const shown = rows.slice(0, limit);
  const max = fixedMax || Math.max(1, ...shown.map((r) => (typeof r[valueKey] === "number" ? r[valueKey] : 0)));
  if (!shown.length) return h("p", { class: "empty" }, "Nothing to show yet.");
  return h("div", { class: "hbars" }, shown.map((r) => {
    const v = r[valueKey];
    const fill = h("div", { class: "fill" + (isHidden(v) ? " hidden" : "") });
    if (!isHidden(v)) fill.style.width = (100 * v / max) + "%";
    return h("div", { class: "hbar" },
      h("span", { class: "name", title: r[nameKey] }, r[nameKey]),
      h("div", { class: "track" }, fill),
      h("span", { class: "val" + (isHidden(v) ? " hid" : "") }, isHidden(v) ? v : (text ? text(r) : fmt(v) + suffix)));
  }));
}

// ring: share of a whole (used for the identifier-check figure)
function ring(part, whole, label) {
  const r = 26, c = 2 * Math.PI * r, frac = whole ? Math.min(1, part / whole) : 0;
  return svg("svg", { class: "ring", viewBox: "0 0 64 64", width: 64, height: 64, role: "img", "aria-label": label },
    svg("circle", { cx: 32, cy: 32, r, fill: "none", stroke: "#e3e9f0", "stroke-width": 8 }),
    svg("circle", { cx: 32, cy: 32, r, fill: "none", stroke: frac === 1 ? "#1d7a52" : "#b9770e", "stroke-width": 8,
      "stroke-dasharray": `${c * frac} ${c}`, "stroke-linecap": "butt", transform: "rotate(-90 32 32)" }));
}

// CSP forbids style attributes, so colours are applied through the style object
function swatch(color) { const el = h("i", {}); el.style.background = color; return el; }
const DONUT_COLORS = ["#0f2a4a", "#2f7fb0", "#8cb8d6", "#a9b4be"];
function donut(rows, centerLabel) {
  const shown = rows.filter((r) => typeof r.patients === "number");
  const hiddenRows = rows.filter((r) => isHidden(r.patients));
  const total = shown.reduce((t, r) => t + r.patients, 0) || 1;
  const R = 44, C = 2 * Math.PI * R;
  const g = svg("svg", { class: "donut", viewBox: "0 0 120 120", role: "img", "aria-label": centerLabel + ": " + shown.map((r) => `${r.name} ${r.patients}`).join(", ") });
  g.append(svg("circle", { cx: 60, cy: 60, r: R, fill: "none", stroke: "#e3e9f0", "stroke-width": 16 }));
  let off = 0;
  shown.forEach((r, i) => {
    const len = C * r.patients / total;
    g.append(svg("circle", { cx: 60, cy: 60, r: R, fill: "none", stroke: DONUT_COLORS[i % DONUT_COLORS.length], "stroke-width": 16,
      "stroke-dasharray": `${len} ${C - len}`, "stroke-dashoffset": -off, transform: "rotate(-90 60 60)" }));
    off += len;
  });
  g.append(svg("text", { x: 60, y: 58, "text-anchor": "middle", class: "dn" }, fmt(total)));
  g.append(svg("text", { x: 60, y: 73, "text-anchor": "middle", class: "dl" }, "patients"));
  const legend = h("ul", { class: "dlegend" }, shown.map((r, i) =>
    h("li", {}, swatch(DONUT_COLORS[i % DONUT_COLORS.length]), h("span", {}, r.name),
      h("b", {}, `${fmt(r.patients)} (${Math.round(100 * r.patients / total)}%)`))),
    hiddenRows.map((r) => h("li", {}, h("i", { class: "hatch" }), h("span", {}, r.name), h("b", { class: "hid" }, r.patients))));
  return h("div", { class: "donutwrap" }, g, legend);
}

// heatmap: rows x columns of patient counts, darker = more patients; "<5" cells are hatched
function heatmap(colLabels, rows, { first = "Diagnosis", unit = "" } = {}) {
  const nums = rows.flatMap((r) => r.cells).filter((v) => typeof v === "number");
  const max = Math.max(1, ...nums);
  const body = rows.map((r) => h("tr", {},
    h("th", { scope: "row", class: "rowlab" }, r.name, h("small", {}, `${fmt(r.total)} patients`)),
    r.cells.map((v) => {
      if (isHidden(v)) return h("td", { class: "hm hid", title: "Fewer than 5 patients: hidden" }, v);
      const t = v / max;
      const td = h("td", { class: "hm" + (t > 0.55 ? " dark" : "") }, v === 0 ? "–" : fmt(v));
      td.style.background = `rgba(15,42,74,${(0.06 + 0.78 * t).toFixed(2)})`;
      return td;
    })));
  return h("div", { class: "tablewrap" }, h("table", { class: "heat" },
    h("thead", {}, h("tr", {}, h("th", {}, first), colLabels.map((c) => h("th", { class: "num" }, c + unit)))),
    h("tbody", {}, body)));
}

// 100% bar per row split in two groups (counts shown; hidden group hatched)
function splitBars(groups, rows) {
  const color = ["#0f2a4a", "#6aa6cb"];
  return h("div", { class: "splits" },
    h("div", { class: "splitkey" }, groups.map((g, i) => h("span", {}, swatch(color[i]), cap(g)))),
    rows.map((r) => {
      const nums = r.cells.map((v) => (typeof v === "number" ? v : 2.5));
      const tot = nums.reduce((a, b) => a + b, 0) || 1;
      const bar = h("div", { class: "splitbar" }, r.cells.map((v, i) => {
        const seg = h("div", { class: isHidden(v) ? "hidden" : "", title: `${cap(groups[i])}: ${v}` });
        seg.style.width = (100 * nums[i] / tot) + "%";
        if (!isHidden(v)) seg.style.background = color[i];
        return seg;
      }));
      return h("div", { class: "splitrow" }, h("span", { class: "name", title: r.name }, r.name), bar,
        h("span", { class: "splitnums" }, r.cells.map((v) => (isHidden(v) ? v : fmt(v))).join(" / ")));
    }));
}

function columns(rows, { nameKey = "group", valueKey = "patients" } = {}) {
  const max = Math.max(1, ...rows.map((r) => (typeof r[valueKey] === "number" ? r[valueKey] : 0)));
  const bars = h("div", { class: "columns" }, rows.map((r) => {
    const v = r[valueKey];
    const bar = h("div", { class: "bar" + (isHidden(v) ? " hidden" : "") });
    if (!isHidden(v)) bar.style.height = Math.max(2, 118 * v / max) + "px";
    return h("div", { class: "col" }, h("span", { class: "n" + (isHidden(v) ? " hid" : "") }, isHidden(v) ? v : fmt(v)), bar);
  }));
  const labels = h("div", { class: "collabels" }, rows.map((r) => h("span", {}, r[nameKey])));
  return h("div", {}, bars, labels);
}

function band(title, sub, ...body) {
  return h("section", { class: "band" }, h("header", {}, h("h2", {}, title), sub && h("span", {}, sub)), ...body);
}

function losBlock(l) {
  if (l.median == null) return h("p", { class: "empty" }, cap(l.note || "Not available."));
  const row = (label, v) => h("div", { class: "kv" }, h("span", {}, label), h("b", {}, fmt(v) + (v === 1 ? " day" : " days")));
  return h("div", { class: "kvs" }, row("Median", l.median), row("Shortest", l.min), row("Longest", l.max),
    h("p", { class: "muted" }, `${fmt(l.encounters_with_value)} of ${fmt(l.encounters)} encounters state both dates.`));
}

// ---------------------------------------------------------------- overview
function treatmentBlock(rows) {
  if (!rows.length) return h("p", { class: "empty" }, "No diagnosis reaches the minimum group size yet.");
  return h("div", { class: "treat" }, rows.map((r) => h("div", { class: "treatrow" },
    h("div", { class: "tdx" }, r.diagnosis, h("small", {}, `${fmt(r.patients)} patients`)),
    r.medications.length ? hbars(r.medications, { valueKey: "percent", suffix: "%", max: 100, text: (m) => `${Math.round(m.percent)}%` }) :
      h("p", { class: "muted" }, "No medicine reaches the minimum group size."))));
}

async function viewOverview() {
  shell("#/overview", h("p", { class: "empty" }, "Loading…"));
  const a = await getJSON("/api/analytics");
  const t = a.totals, p = a.processing || {};
  const flagged = p.documents_flagged_for_review ?? 0;
  const clean = p.documents_residual_clean ?? (t.documents - flagged);

  const figures = h("div", { class: "figures" },
    h("div", { class: "figure" }, h("b", {}, fmt(t.patients)), h("span", {}, "Patients")),
    h("div", { class: "figure" }, h("b", {}, fmt(t.documents)), h("span", {}, "Documents processed")),
    h("div", { class: "figure" }, h("b", {}, isHidden(t.patients_with_multiple_documents) ? t.patients_with_multiple_documents : fmt(t.patients_with_multiple_documents)),
      h("span", {}, "Patients with several documents")),
    h("div", { class: "figure" + (flagged ? " alert" : "") },
      h("b", {}, fmt(flagged)), h("span", {}, "Documents flagged for manual review")));

  const privacy = h("section", { class: "assure" },
    h("div", { class: "assure-ring" }, ring(clean, t.documents, `${clean} of ${t.documents} documents passed the identifier check`),
      h("div", {}, h("b", {}, `${fmt(clean)} of ${fmt(t.documents)}`), h("span", {}, "documents passed the identifier check"))),
    h("ul", { class: "assure-list" },
      h("li", {}, h("b", {}, "Identifiers removed"), h("span", {}, "Names, contacts, IDs and addresses are replaced by placeholders.")),
      h("li", {}, h("b", {}, `Groups under ${a.min_cell_size} hidden`), h("span", {}, "Small counts show as “<" + a.min_cell_size + "” so no one can be singled out.")),
      h("li", {}, h("b", {}, "Pseudonymous patients"), h("span", {}, "Records are linked by an exact record number, never by name."))));

  const labs = a.lab_summary.filter((l) => !isHidden(l.patients));
  const labTable = labs.length ? h("div", { class: "tablewrap" }, h("table", {},
    h("thead", {}, h("tr", {}, ["Test", "Patients", "Results", "Min", "Median", "Mean", "Max", "Unit", "Outside printed range"].map((c, i) =>
      h("th", { class: i > 0 && i < 7 ? "num" : "" }, c)))),
    h("tbody", {}, labs.map((l) => h("tr", {},
      h("td", {}, l.test),
      h("td", { class: "num" }, fmt(l.patients)), h("td", { class: "num" }, fmt(l.numeric_results)),
      h("td", { class: "num" }, l.min == null ? "–" : fmt(l.min)), h("td", { class: "num" }, l.median == null ? "–" : fmt(l.median)),
      h("td", { class: "num" }, l.mean == null ? "–" : fmt(l.mean)), h("td", { class: "num" }, l.max == null ? "–" : fmt(l.max)),
      h("td", {}, l.units.join(", ") || "–"),
      h("td", {}, l.with_stated_range ? `${l.outside_stated_range} of ${l.with_stated_range}` : (l.note || "No range printed"))))))) :
    h("p", { class: "empty" }, "No lab test reaches the minimum group size yet.");

  const abnormal = labs.filter((l) => l.with_stated_range).map((l) => ({
    name: l.test, patients: Math.round(100 * l.outside_stated_range / l.with_stated_range),
    outside: l.outside_stated_range, of: l.with_stated_range }))
    .sort((x, y) => y.patients - x.patients);

  const completeness = a.missing_fields.map((m) => ({ name: cap(m.field.replace(/_/g, " ")), patients: m.patients_missing }));

  shell("#/overview", [
    pageHead("Cohort overview", "Aggregates across all patient records. Groups smaller than " + a.min_cell_size + " are hidden.",
      [download("analytics.xlsx", "Download Excel", true), download("cohort_summary.pdf", "Download PDF summary"), download("analytics.json", "Download JSON"),
       can("export_patient_level") && download("patients_master.csv", "Download patient table (CSV)")]),
    figures,
    privacy,
    h("div", { class: "cols" },
      band("Most common diagnoses", "Patients with the diagnosis stated", hbars(a.diagnoses, { limit: 10 })),
      band("Most prescribed medications", "Patients, any document", hbars(a.medications, { limit: 10 }))),
    h("div", { class: "gap" }),
    h("div", { class: "cols" },
      band("Age groups", "Age as stated in the record", columns(a.age_groups)),
      band("Gender", "As stated in the record", donut(a.gender.map((g) => ({ name: cap(g.group), patients: g.patients })), "Gender")),
      band("Data completeness", "Patients with the field missing in every document", hbars(completeness, { limit: 8 }))),
    h("div", { class: "gap" }),
    h("h2", { class: "sectitle" }, "Deeper analysis"),
    h("div", { class: "cols wide" },
      band("Diagnosis by age group", "Patients per cell; darker means more patients, hatched cells hold fewer than " + a.min_cell_size,
        heatmap(a.dx_by_age.age_groups, a.dx_by_age.rows)),
      band("Diagnosis by gender", "Female / male patients with the diagnosis", splitBars(a.dx_by_gender.groups, a.dx_by_gender.rows))),
    h("div", { class: "gap" }),
    band("Medicines taken with each diagnosis", "Share of patients with the diagnosis whose documents list the medicine (top four)", treatmentBlock(a.treatment_patterns)),
    h("div", { class: "gap" }),
    h("div", { class: "cols" },
      band("Most common symptoms", "Patients with the symptom stated", hbars(a.symptoms, { limit: 8 })),
      band("Procedures and tests", "Patients, any document", hbars(a.procedures, { limit: 8 })),
      band("Length of stay", "Admission to discharge, from documents that state both", losBlock(a.length_of_stay))),
    h("div", { class: "gap" }),
    band("Laboratory results", "Only tests with enough patients to report", labTable),
    band("Results outside the printed range", "Share of results outside the range printed in the document",
      abnormal.length ? h("div", { class: "wideval" }, hbars(abnormal, { limit: 8, max: 100, text: (r) => `${r.patients}% (${r.outside}/${r.of})` })) :
        h("p", { class: "empty" }, "No test has a printed reference range yet.")),
    h("p", { class: "notes" }, a.notes.join(" ")),
  ]);
}

// ---------------------------------------------------------------- patients list
let listState = { q: "" };
async function viewPatients() {
  const input = h("input", { type: "search", id: "q", placeholder: "Search by patient ID, diagnosis or medication", value: listState.q, "aria-label": "Search patients" });
  const body = h("div", {}, h("p", { class: "empty" }, "Loading…"));
  shell("#/patients", [
    pageHead("Patient records", can("identities")
      ? "Records are pseudonymous. As an administrator you also see the patient and doctor names; each view is recorded in the audit log."
      : "Each record is pseudonymous: a stable ID derived from the medical record number, with no names or contact details."),
    h("div", { class: "band" }, h("div", { class: "maxw" }, input), h("div", { class: "gap-s" }), body)]);
  let timer;
  const care = can("identities");   // administrators also see patient name and doctor
  let who = {};
  if (care) { try { who = (await getJSON("/api/identities")).patients; } catch (_) { who = {}; } }
  let files = {};
  if (can("documents")) { try { files = (await getJSON("/api/documents-overview")).patients; } catch (_) { files = {}; } }
  const load = async () => {
    const r = await getJSON("/api/patients?limit=200&q=" + encodeURIComponent(listState.q));
    put(body, r.items.length ? h("div", { class: "tablewrap" }, h("table", {},
      h("thead", {}, h("tr", {}, [...(care ? ["Name", "Doctor"] : []), "Patient", "Age", "Gender", can("documents") ? "Files" : "Documents", "Diagnoses", "Medications", "Labs outside range", "Warnings"].map((c) => h("th", {}, c)))),
      h("tbody", {}, r.items.map((s) => {
        const go = () => { location.hash = "#/patients/" + s.patient_id; };
        const w = who[s.patient_id] || {};
        return h("tr", { class: "link", tabindex: "0", onclick: go, onkeydown: (e) => { if (e.key === "Enter") go(); } },
          care && h("td", {}, w.patient_name || "–"), care && h("td", {}, (w.doctors || []).join(", ") || "–"),
          h("td", { class: "mono" }, s.patient_id), h("td", {}, s.age_years ?? (s.age_group !== "unknown" ? s.age_group : "–")), h("td", {}, s.gender ? cap(s.gender) : "–"),
          h("td", {}, can("documents") && files[s.patient_id]
            ? [String(files[s.patient_id].count), h("div", { class: "muted small" }, files[s.patient_id].categories.join(", ") + " · " + files[s.patient_id].latest_upload.slice(0, 10))]
            : s.document_count),
          h("td", {}, s.diagnoses.join(", ") || "–"), h("td", {}, s.medication_count),
          h("td", {}, s.abnormal_labs ? h("span", { class: "chip bad" }, s.abnormal_labs) : "0"),
          h("td", {}, s.warning_count ? h("span", { class: "chip warn" }, s.warning_count) : "–"));
      })))) : h("p", { class: "empty" }, listState.q ? "No patient matches that search." : "No patient records yet. An administrator can upload documents."),
    r.total > r.items.length && h("p", { class: "muted" }, `Showing ${r.items.length} of ${r.total}. Narrow the search to see others.`));
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { listState.q = input.value; load(); }, 250); });
  await load();
}

// ---------------------------------------------------------------- patient dashboard
function labStrip(items) {
  const ref = items.find((i) => i.reference_range && i.reference_range.low != null && i.reference_range.high != null)?.reference_range;
  const vals = items.map((i) => i.value).filter((v) => typeof v === "number");
  let lo = Math.min(...vals, ref ? ref.low : Infinity), hi = Math.max(...vals, ref ? ref.high : -Infinity);
  const span = hi - lo || Math.abs(hi) * 0.2 || 1;
  lo -= span * 0.25; hi += span * 0.25;
  const W = 400, x = (v) => 8 + ((v - lo) / (hi - lo)) * (W - 16);
  const g = svg("svg", { class: "strip", viewBox: `0 0 ${W} 56`, preserveAspectRatio: "xMinYMid meet", role: "img",
    "aria-label": "Result positions" + (ref ? ` against stated range ${ref.low} to ${ref.high}` : "") });
  g.append(svg("line", { class: "axis", x1: 8, x2: W - 8, y1: 32, y2: 32 }));
  if (ref) {
    g.append(svg("rect", { class: "band-ref", x: x(ref.low), y: 22, width: Math.max(2, x(ref.high) - x(ref.low)), height: 20, rx: 2 }));
    g.append(svg("text", { class: "small", x: x(ref.low), y: 54, "text-anchor": "middle" }, fmt(ref.low)));
    g.append(svg("text", { class: "small", x: x(ref.high), y: 54, "text-anchor": "middle" }, fmt(ref.high)));
  }
  items.forEach((i, n) => {
    if (typeof i.value !== "number") return;
    const cls = i.within_stated_range === false ? "dot-bad" : i.within_stated_range === true ? "dot-ok" : "dot-na";
    g.append(svg("circle", { class: cls, cx: x(i.value), cy: 32, r: 6 }));
    g.append(svg("text", { x: x(i.value), y: n % 2 ? 12 : 16, "text-anchor": "middle" }, fmt(i.value)));
  });
  return g;
}

function labSection(rec) {
  const by = new Map();
  rec.lab_results.forEach((l) => { if (!by.has(l.test)) by.set(l.test, []); by.get(l.test).push(l); });
  if (!by.size) return h("p", { class: "empty" }, "No laboratory results were found in this patient's documents.");
  const rows = [...by.entries()].map(([test, items]) => {
    const numeric = items.filter((i) => typeof i.value === "number");
    const unit = items.find((i) => i.unit)?.unit;
    const ref = items.find((i) => i.reference_range)?.reference_range;
    const chips = items.map((i) => {
      const txt = typeof i.value === "number" ? `${i.comparator || ""}${fmt(i.value)} ${i.unit || ""}`.trim() : (i.value_text || "–");
      const cls = i.within_stated_range === false ? "bad" : i.within_stated_range === true ? "ok" : "";
      return h("span", { class: "chip " + (i.check ? "warn" : cls), title: i.check ? "Read by OCR, check against the original: " + i.check : i.document_id },
        txt + (i.check ? " (check original)" : i.within_stated_range === false ? " (outside range)" : ""));
    });
    return h("div", { class: "labrow" },
      h("div", { class: "lname" }, test, h("small", {}, ref ? `Stated range ${ref.text}${unit ? " " + unit : ""}` : "No range printed")),
      h("div", {}, numeric.length ? labStrip(numeric) : null, h("div", {}, chips)));
  });
  return h("div", {}, h("div", { class: "lablist" }, rows),
    h("p", { class: "legend" }, "Green band: the reference range printed in the document. Red marker: value outside that range. Grey marker: the document printed no range, so no judgement is made."));
}

function termList(items, empty) {
  if (!items.length) return h("p", { class: "empty" }, empty);
  return h("div", {}, items.map((d) => h("span", { class: "chip " + (d.certainty === "uncertain" ? "warn" : "info"),
    title: "Found in " + d.document_ids.join(", ") }, d.name + (d.certainty === "uncertain" ? " (uncertain)" : ""))));
}

async function viewPatient(id) {
  shell("#/patients", h("p", { class: "empty" }, "Loading…"));
  let rec;
  try { rec = await getJSON("/api/patients/" + encodeURIComponent(id)); }
  catch (ex) { shell("#/patients", [h("a", { class: "backlink", href: "#/patients" }, "← All patients"), h("div", { class: "notice bad" }, ex.message)]); return; }
  const s = rec.summary;
  const dates = rec.encounters.some((e) => e.dates_shifted);
  const maxLos = Math.max(1, ...rec.encounters.map((e) => e.length_of_stay_days || 0));

  const visits = rec.encounters.map((e, i) => {
    const bar = h("div", { class: "vbar" });
    bar.style.width = e.length_of_stay_days ? Math.max(4, 100 * e.length_of_stay_days / maxLos) + "%" : "6px";
    const label = e.admission_date ? `${e.admission_date} → ${e.discharge_date || "?"}` : "Dates not available";
    const stay = e.length_of_stay_days != null ? `${e.length_of_stay_days} day${e.length_of_stay_days === 1 ? "" : "s"}` : "Length of stay unknown";
    return h("div", { class: "visit" }, h("div", { class: "vlabel" }, "Document " + (i + 1)),
      h("div", {}, bar, h("div", { class: "vtext" }, label, " · ", stay, " · ", h("span", { class: "mono muted" }, e.document_id))));
  });

  const meds = rec.medications.length ? h("div", { class: "tablewrap" }, h("table", {},
    h("thead", {}, h("tr", {}, ["Medication", "Dose", "Frequency", "Route", "Duration", "Status", "Documents"].map((c) => h("th", {}, c)))),
    h("tbody", {}, rec.medications.flatMap((m) => m.entries.map((e) => h("tr", {},
      h("td", {}, m.name), h("td", {}, e.dose ? e.dose.text || `${e.dose.value} ${e.dose.unit}` : "–"),
      h("td", {}, e.frequency ? e.frequency.text : "–"), h("td", {}, e.route || "–"),
      h("td", {}, e.duration ? `${e.duration.value} ${e.duration.unit}${e.duration.value === 1 ? "" : "s"}` : "–"),
      h("td", {}, e.status || "–"), h("td", { class: "mono muted" }, e.document_id))))))) :
    h("p", { class: "empty" }, "No medications were found.");

  const quality = [];
  rec.warnings.forEach((w) => quality.push(h("div", { class: "notice warn" }, w.replace(/_/g, " "))));
  const missing = rec.missing_in_all_documents.map((f) => cap(f.replace(/_/g, " ")));

  const docsBox = h("div", {});
  const kb = (n) => (n < 1024 ? n + " B" : (n / 1024).toFixed(0) + " KB");
  const fillDocs = async () => {
    try {
      const d = (await getJSON("/api/patients/" + encodeURIComponent(id) + "/documents")).documents;
      const pane = h("div", { class: "previewpane" });
      const show = async (m) => {
        const url = "/api/documents/" + m.document_id + "/original";
        if (m.source_type === "pdf") put(pane, h("iframe", { src: url, title: "Original document", class: "pdfframe" }));
        else { put(pane, h("p", { class: "empty" }, "Loading…")); put(pane, h("pre", { class: "origtext" }, await (await api(url)).text())); }
        pane.scrollIntoView({ behavior: "smooth", block: "nearest" });
      };
      put(docsBox, band("Original documents", "Real reports with identifiers. Every open and download is recorded in the audit log.", d.length ? [
        h("div", { class: "tablewrap" }, h("table", {},
          h("thead", {}, h("tr", {}, ["Document", "Category", "File name", "Uploaded", "Size", ""].map((x) => h("th", {}, x)))),
          h("tbody", {}, d.map((m) => h("tr", {}, h("td", { class: "mono muted" }, m.document_id), h("td", {}, m.category),
            h("td", {}, m.filename), h("td", {}, m.uploaded_at.replace("T", " ").slice(0, 16)), h("td", {}, kb(m.size_bytes)),
            h("td", {}, h("button", { class: "btn", type: "button", onclick: () => show(m) }, "Preview"), " ",
              h("a", { class: "btn", href: "/api/documents/" + m.document_id + "/original?download=1" }, "Download"))))))),
        pane] : h("p", { class: "empty" }, "No original files are stored for this patient. Documents processed before this feature need the records step run again.")));
    } catch (ex) { if (ex.message !== "signed-out") put(docsBox, h("div", { class: "notice bad" }, ex.message)); }
  };
  const careBox = h("div", {});
  const names = (a) => (a && a.length ? a.join(", ") : "Not stated");
  const fillCare = async () => {
    try {
      const c = await getJSON("/api/patients/" + encodeURIComponent(id) + "/identity");
      put(careBox, band("Care team (administrators only)", "Identifiable. Every view is recorded in the audit log.", c.available ? [
        h("dl", { class: "facts" },
          h("div", {}, h("dt", {}, "Patient name"), h("dd", {}, c.patient_name || "Not stated")),
          h("div", {}, h("dt", {}, "Doctor"), h("dd", {}, names(c.doctors))),
          h("div", {}, h("dt", {}, "Nurse"), h("dd", {}, names(c.nurses))),
          h("div", {}, h("dt", {}, "Lab staff"), h("dd", {}, names(c.lab_staff)))),
        h("div", { class: "tablewrap" }, h("table", {},
          h("thead", {}, h("tr", {}, ["Document", "Doctor", "Nurse", "Lab staff"].map((x) => h("th", {}, x)))),
          h("tbody", {}, c.documents.map((d) => h("tr", {}, h("td", { class: "mono muted" }, d.document_id),
            h("td", {}, names(d.doctors)), h("td", {}, names(d.nurses)), h("td", {}, names(d.lab_staff)))))))
      ] : h("p", { class: "empty" }, "No names are stored for this patient. Documents processed before this feature need the records step run again.")));
    } catch (ex) { if (ex.message !== "signed-out") put(careBox, h("div", { class: "notice bad" }, ex.message)); }
  };
  const askBox = h("div", {});
  const fillAsk = () => {
    const box = h("input", { type: "text", maxlength: "300", class: "askinput", "aria-label": "Question about this patient's records",
      placeholder: "e.g. What was the HbA1c at the visit on 2026-03-02?" });
    const go = h("button", { class: "btn primary", type: "button" }, "Ask");
    const out = h("div", { "aria-live": "polite" });
    const run = async () => {
      const q = box.value.trim();
      if (q.length < 3) return;
      go.disabled = true; go.textContent = "Searching…";
      try {
        const r = await (await api("/api/ask", { json: { patient_id: id, question: q } })).json();
        put(out, h("div", { class: "notice " + (r.abstained ? "warn" : "") }, r.answer),
          ...(r.citations || []).map((c) => h("details", { class: "cite" },
            h("summary", {}, `[${c.source}] ${c.doc_id} · ${c.section}${c.date ? " · " + c.date : ""}`), h("pre", { class: "origtext" }, c.quote))),
          r.abstained && r.reason ? h("p", { class: "muted small" }, "Why: " + r.reason) : null);
      } catch (ex) { if (ex.message !== "signed-out") put(out, h("div", { class: "notice bad" }, ex.message)); }
      go.disabled = false; go.textContent = "Ask";
    };
    go.addEventListener("click", run);
    box.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
    put(askBox, band("Ask these records", "Answers are copied from this patient's de-identified notes and show their source. If the notes don't say, it says so.",
      h("div", { class: "askrow" }, box, go), out,
      h("p", { class: "muted small" }, "Not medical advice. Don't type names or identifiers.")));
  };
  if (can("ask")) fillAsk();
  shell("#/patients", [
    h("a", { class: "backlink", href: "#/patients" }, "← All patients"),
    h("div", { class: "pagehead" },
      h("div", { class: "ptitle" }, h("h1", { class: "mono" }, rec.patient_id),
        h("div", {}, s.gender && h("span", { class: "chip" }, cap(s.gender)), (s.age_years != null ? h("span", { class: "chip" }, s.age_years + " years") : (s.age_group && s.age_group !== "unknown" && h("span", { class: "chip" }, s.age_group + " years"))),
          h("span", { class: "chip" }, `${rec.document_count} document${rec.document_count === 1 ? "" : "s"}`),
          h("span", { class: "chip " + (rec.linked_by === "mrn_exact" ? "ok" : "warn") },
            rec.linked_by === "mrn_exact" ? "Linked by exact record number" : "Not linked to other documents")))),
    h("div", { class: "notice" }, "Statements below are extracted from the documents as written. They are not a diagnosis or clinical advice. Anything not written in a document is shown as missing."),
    ...quality,
    can("identities") && careBox,
    can("documents") && docsBox,
    can("ask") && askBox,
    band("Summary", null, h("dl", { class: "facts" },
      h("div", {}, h("dt", {}, "Diagnoses stated"), h("dd", {}, s.diagnoses.length)),
      h("div", {}, h("dt", {}, "Medications"), h("dd", {}, s.medication_count)),
      h("div", {}, h("dt", {}, "Lab results"), h("dd", {}, s.lab_result_count)),
      h("div", {}, h("dt", {}, "Labs outside printed range"), h("dd", {}, s.abnormal_labs)))),
    band("Encounters", dates ? "Dates are shifted for privacy; the time between visits is preserved." : "Dates were removed for privacy.", h("div", { class: "visits" }, visits)),
    h("div", { class: "cols" },
      band("Diagnoses", "Hover a term to see its documents", termList(rec.diagnoses, "No diagnosis found.")),
      band("Symptoms", "As written in the complaint sections", termList(rec.symptoms, "No symptoms found.")),
      band("Procedures and tests", null, termList(rec.procedures, "None found.")),
      band("Past history", "Not counted as current diagnoses", termList(rec.past_history, "None found."))),
    h("div", { class: "gap" }),
    band("Medications", null, meds),
    band("Laboratory results", "Each marker is one document's value", labSection(rec)),
    band("Data quality", null,
      h("dl", { class: "facts" },
        h("div", {}, h("dt", {}, "Missing in every document"), h("dd", {}, missing.join(", ") || "Nothing")),
        h("div", {}, h("dt", {}, "Identifier check"), h("dd", {}, rec.privacy.residual_check_all_clean ? "No leftover identifiers found" : "Needs manual review")),
        h("div", {}, h("dt", {}, "Date handling"), h("dd", {}, rec.privacy.date_policy === "shift" ? "Shifted" : "Removed")))),
  ]);
  if (can("identities")) fillCare();
  if (can("documents")) fillDocs();
}


// ---------------------------------------------------------------- patient progress (longitudinal, de-identified)
const STATUS_CLASS = { improving: "ok", worsening: "bad", mixed: "warn", stable: "", unclear: "" };
function statusChip(x) { return h("span", { class: "chip " + (STATUS_CLASS[x] || "") }, cap(x)); }

// Line chart: points are {x (day), y (value), label}; the shaded band is the range printed in the document.
function lineChart(points, ref, unit, xLabel) {
  const W = 460, H = 210, L = 46, R = 14, T = 14, B = 36;
  const ys = points.map((p) => p.y).concat(ref ? [ref.low, ref.high] : []);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  const allPos = Math.min(...ys) >= 0;
  const pad = (hi - lo || Math.abs(hi) * 0.2 || 1) * 0.12; lo -= pad; hi += pad;
  if (allPos && lo < 0) lo = 0;
  const xs = points.map((p) => p.x), x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = (v) => L + (x1 === x0 ? (W - L - R) / 2 : ((v - x0) / (x1 - x0)) * (W - L - R));
  const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const g = svg("svg", { class: "linechart", viewBox: `0 0 ${W} ${H}`, role: "img", preserveAspectRatio: "xMidYMid meet",
    "aria-label": "Trend across visits" + (ref ? `; shaded band is the printed range ${ref.low} to ${ref.high} ${unit || ""}` : "") });
  for (let i = 0; i <= 3; i++) {
    const v = lo + ((hi - lo) * i) / 3;
    g.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#e3e8ef", "stroke-width": 1 }));
    g.append(svg("text", { x: L - 6, y: Y(v) + 4, "text-anchor": "end", "font-size": 10, fill: "#5a6b7a" }, fmt(+v.toFixed(1))));
  }
  if (ref) g.append(svg("rect", { x: L, y: Y(ref.high), width: W - L - R, height: Math.max(2, Y(ref.low) - Y(ref.high)), fill: "#2e7d32", "fill-opacity": 0.12 }));
  g.append(svg("polyline", { points: points.map((p) => `${X(p.x)},${Y(p.y)}`).join(" "), fill: "none", stroke: "#0f2a4a", "stroke-width": 2 }));
  points.forEach((p, i) => {
    const out = ref && (p.y < ref.low || p.y > ref.high);
    g.append(svg("circle", { cx: X(p.x), cy: Y(p.y), r: 4, fill: out ? "#b3382c" : "#0f2a4a", stroke: "#fff", "stroke-width": 1.5 }, svg("title", {}, p.label)));
    if (points.length <= 12 || i % 2 === 0) g.append(svg("text", { x: X(p.x), y: H - 18, "text-anchor": "middle", "font-size": 10, fill: "#5a6b7a" }, p.tick));
  });
  g.append(svg("text", { x: (L + W - R) / 2, y: H - 3, "text-anchor": "middle", "font-size": 10, fill: "#5a6b7a" }, xLabel));
  return g;
}

async function viewProgressList() {
  shell("#/progress", [pageHead("Patient progress", "Patients seen on several visits, shown as days since the first visit. Identities and calendar dates are not available here."), h("p", { class: "empty" }, "Loading…")]);
  const p = await getJSON("/api/progress");
  const trend = (t) => h("div", { class: "card" }, h("h3", {}, t.test), h("p", { class: "muted small" }, `Average by visit number${t.unit ? " · " + t.unit : ""} · only visits with ${p.min_cell_size}+ patients`),
    lineChart(t.points.map((q) => ({ x: q.visit, y: q.mean, tick: "V" + q.visit, label: `Visit ${q.visit}: average ${q.mean} (${q.patients} patients)` })),
      t.ref_low != null ? { low: t.ref_low, high: t.ref_high } : null, t.unit, "Visit number"));
  const counts = Object.entries(p.overall_counts).map(([k, v]) => h("div", { class: "kv" }, h("span", {}, cap(k)), h("b", {}, v)));
  shell("#/progress", [
    pageHead("Patient progress", "Patients seen on several visits, shown as days since the first visit. Identities and calendar dates are not available here."),
    h("div", { class: "notice" }, p.notes.join(" ")),
    h("div", { class: "cols" }, band("Overall direction", `${p.patients.length} patients with 2+ visits`, h("div", {}, counts))),
    p.cohort_trends.length ? band("Cohort trends", "Mean result at each visit across patients", h("div", { class: "cols" }, p.cohort_trends.map(trend))) : null,
    band("Patients", "Open one to see every visit", p.patients.length ? h("div", { class: "tablewrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Patient", "Gender", "Age group", "Condition", "Visits", "Days covered", "Direction"].map((c) => h("th", {}, c)))),
      h("tbody", {}, p.patients.map((r) => {
        const go = () => { location.hash = "#/progress/" + r.analyst_id; };
        return h("tr", { class: "link", tabindex: "0", onclick: go, onkeydown: (e) => { if (e.key === "Enter") go(); } },
          h("td", { class: "mono" }, r.analyst_id), h("td", {}, r.gender ? cap(r.gender) : "–"), h("td", {}, r.age_group || "–"),
          h("td", {}, r.condition), h("td", {}, r.visits), h("td", {}, r.span_days), h("td", {}, statusChip(r.overall)));
      })))) : h("p", { class: "empty" }, "No patient has two or more dated visits yet."))]);
}

async function viewProgress(id) {
  shell("#/progress", h("p", { class: "empty" }, "Loading…"));
  let d;
  try { d = await getJSON("/api/progress/" + encodeURIComponent(id)); }
  catch (ex) { shell("#/progress", [h("a", { class: "backlink", href: "#/progress" }, "← All patients"), h("div", { class: "notice bad" }, ex.message)]); return; }
  const arrow = (c) => (c == null ? "" : c === 0 ? " (no change)" : ` (${c > 0 ? "up" : "down"} ${fmt(Math.abs(c))})`);
  const charts = d.markers.map((m) => h("div", { class: "card" }, h("h3", {}, m.test), h("div", { class: "muted small" }, `${fmt(m.first)} → ${fmt(m.latest)} ${m.unit || ""} `, statusChip(m.assessment)),
    lineChart(m.points.map((q) => ({ x: q.day, y: q.value, tick: "V" + q.n, label: `Visit ${q.n} · day ${q.day}: ${q.value} ${m.unit || ""}` })),
      m.ref_low != null ? { low: m.ref_low, high: m.ref_high } : null, m.unit, "Visits, spaced by days since the first visit")));
  const when = (v) => v.days_before_latest === 0 ? "Latest visit" : `${v.days_before_latest} days before the latest visit`;
  const rows = d.visits.map((v) => h("tr", {},
    h("td", {}, h("b", {}, "Visit " + v.n), h("div", { class: "muted small" }, `Day ${v.day} · ${when(v)}`)),
    h("td", {}, v.symptoms.length ? v.symptoms.map((x) => h("span", { class: "chip" }, x)) : h("span", { class: "muted" }, "None recorded")),
    h("td", {}, v.medications.length ? v.medications.map((m) => h("div", {}, `${m.name} ${m.dose || ""} ${m.frequency || ""} `.trim() + " ",
      (m.change === "started" || m.change === "changed") && h("span", { class: "chip warn" }, m.change))) : h("span", { class: "muted" }, "None listed")),
    h("td", {}, v.labs.length ? v.labs.map((l) => h("div", {}, `${l.test}: ${fmt(l.value)} ${l.unit || ""}`, arrow(l.change), " ",
      l.within_range === false && h("span", { class: "chip bad" }, "outside printed range"))) : h("span", { class: "muted" }, "None"),
      v.labs_left_out ? h("div", { class: "muted small" }, `${v.labs_left_out} result(s) not shown: not clearly read from a scan.`) : null)));
  shell("#/progress", [
    h("a", { class: "backlink", href: "#/progress" }, "← All patients"),
    h("div", { class: "pagehead" }, h("div", { class: "ptitle" }, h("h1", { class: "mono" }, d.analyst_id),
      h("div", {}, d.gender && h("span", { class: "chip" }, cap(d.gender)), d.age_group && h("span", { class: "chip" }, d.age_group + " years"),
        h("span", { class: "chip" }, d.condition || "Condition not stated"), h("span", { class: "chip" }, `${d.visits.length} visits over ${d.span_days} days`), statusChip(d.overall)))),
    h("div", { class: "notice" }, "Direction compares the first and latest value with the reference range printed in the document. It is descriptive, not a clinical judgement. Visits are shown as days since the first visit; no names or calendar dates are available."),
    band("Marker trends", "Shaded band: reference range printed in the document · red dot: outside it", h("div", { class: "cols" }, charts)),
    band("Visit-by-visit timeline", "What was recorded at each visit and how results moved", h("div", { class: "tablewrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Visit", "Symptoms", "Medicines", "Laboratory results"].map((c) => h("th", {}, c)))), h("tbody", {}, rows)))),
  ]);
}

// ---------------------------------------------------------------- upload + processing (admin)
async function viewUpload() {
  const out = h("div", {});
  const file = h("input", { type: "file", id: "f", multiple: true, accept: ".txt,.pdf", "aria-label": "Choose documents" });
  const btn = h("button", { class: "btn primary", type: "button" }, "Process documents");
  const zone = h("div", { class: "dropzone" }, h("p", {}, "Choose .txt or .pdf files (up to 20, 10 MB each). Scanned or phone-photographed PDFs are read with OCR; each scanned page takes several seconds."), h("div", { class: "gap-s" }), file, h("div", { class: "gap-s" }), btn);
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); file.files = e.dataTransfer.files; });
  const stats = h("div", {});
  const renderStats = async () => {
    const p = await getJSON("/api/processing");
    const miss = Object.entries(p.documents_missing_field).map(([k, v]) => ({ name: cap(k.replace(/_/g, " ")), patients: v }));
    put(stats, 
      h("div", { class: "figures" },
        h("div", { class: "figure" }, h("b", {}, fmt(p.documents_processed)), h("span", {}, "Documents processed")),
        h("div", { class: "figure" }, h("b", {}, fmt(p.patient_records)), h("span", {}, "Patient records")),
        h("div", { class: "figure" }, h("b", {}, fmt(p.documents_linked_by_mrn)), h("span", {}, "Linked by record number")),
        h("div", { class: "figure" + (p.documents_flagged_for_review ? " alert" : "") }, h("b", {}, fmt(p.documents_flagged_for_review)), h("span", {}, "Flagged for review")),
        h("div", { class: "figure" }, h("b", {}, fmt(p.documents_read_by_ocr)), h("span", {}, "Read by OCR")),
        h("div", { class: "figure" + (p.documents_ocr_needs_check ? " alert" : "") }, h("b", {}, fmt(p.documents_ocr_needs_check)), h("span", {}, "OCR needs checking"))),
      p.ocr_engine ? null : h("div", { class: "notice warn" }, "No OCR engine is installed on this server, so scanned PDFs are rejected with NEEDS_OCR. Install one with: pip install rapidocr-onnxruntime"),
      p.ocr_documents.length ? band("Scanned documents", "OCR confidence is how sure the engine is about its characters, not that a number is right. Compare flagged values with the original.",
        h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Document", "Pages", "Confidence", "Rotated pages", "Status", "What to check"].map((c) => h("th", {}, c)))),
          h("tbody", {}, p.ocr_documents.map((d) => h("tr", {}, h("td", { class: "mono" }, d.document_id), h("td", {}, d.pages),
            h("td", {}, Math.round((d.mean_confidence || 0) * 100) + "%"), h("td", {}, d.rotated_pages.length ? d.rotated_pages.join(", ") : "–"),
            h("td", {}, h("span", { class: "chip " + (d.needs_check ? "bad" : "ok") }, d.needs_check ? "Needs checking" : "Read")),
            h("td", {}, d.flags.length ? d.flags.map((f) => h("div", {}, (f.test ? f.test + ": " : "") + f.reason)) : (d.reasons.join("; ") || "–")))))))) : null,
      p.flagged_document_ids.length ? h("div", { class: "notice warn" }, "Check these documents by hand before using them: ", h("span", { class: "mono" }, p.flagged_document_ids.join(", "))) : null,
      band("Documents with a missing field", "Count of documents where the field was not found", hbars(miss, { limit: 10 })));
  };
  btn.addEventListener("click", async () => {
    if (!file.files.length) { put(out, h("div", { class: "notice bad" }, "Choose at least one file first.")); return; }
    const fd = new FormData();
    [...file.files].forEach((f) => fd.append("files", f));
    btn.disabled = true; btn.textContent = "Processing…";
    try {
      const r = await (await api("/api/documents", { method: "POST", body: fd })).json();
      put(out, 
        h("div", { class: "notice" }, `${r.processed.length} processed, ${r.failed.length} could not be processed.`),
        r.processed.length ? h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Document", "Patient", "Linked", "Identifier check", "Missing"].map((c) => h("th", {}, c)))),
          h("tbody", {}, r.processed.map((p) => h("tr", {}, h("td", { class: "mono" }, p.document_id),
            h("td", {}, h("a", { class: "mono", href: "#/patients/" + p.patient_id }, p.patient_id)),
            h("td", {}, p.linked_by === "mrn_exact" ? "Yes" : "No"),
            h("td", {}, h("span", { class: "chip " + (p.residual_check === "clean" ? "ok" : "bad") }, p.residual_check === "clean" ? "Clean" : "Review")),
            h("td", {}, p.missing_fields.join(", ") || "–")))))) : null,
        r.failed.length ? h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["File", "Problem"].map((c) => h("th", {}, c)))),
          h("tbody", {}, r.failed.map((f) => h("tr", {}, h("td", { class: "mono" }, f.file_ref), h("td", {}, `${f.code}: ${f.message}`)))))) : null);
      file.value = "";
      await renderStats();
    } catch (ex) { put(out, h("div", { class: "notice bad" }, ex.message)); }
    btn.disabled = false; btn.textContent = "Process documents";
  });
  shell("#/upload", [
    pageHead("Upload and processing", "Documents are cleaned, de-identified, analysed and added to patient records. The original file is kept encrypted for administrators and clinicians."),
    band("Add documents", null, zone, h("div", { class: "gap-s" }), out),
    stats]);
  await renderStats();
}


// ---------------------------------------------------------------- radiology report explainer (admin, clinician)
const STATUS_TEXT = { "reported": "Reported", "reported absent": "Reported as not present", "reported normal": "Reported as normal", "reported as possible": "Reported as possible", "reported as previous": "Reported as previous" };
const STATUS_CHIP = { "reported": "warn", "reported absent": "ok", "reported normal": "ok", "reported as possible": "", "reported as previous": "" };

async function viewRadiology() {
  const out = h("div", {});
  const file = h("input", { type: "file", accept: ".pdf,.txt", "aria-label": "Choose a radiology report" });
  const btn = h("button", { class: "btn primary", type: "button" }, "Explain report");
  const zone = h("div", { class: "dropzone" }, h("p", {}, "Choose the written report of an X-ray, MRI, CT or ultrasound (.pdf or .txt, one file). Scanned paper reports are read with OCR."),
    h("div", { class: "gap-s" }), file, h("div", { class: "gap-s" }), btn);
  btn.addEventListener("click", async () => {
    if (!file.files.length) { put(out, h("div", { class: "notice bad" }, "Choose a file first.")); return; }
    const fd = new FormData(); fd.append("file", file.files[0]);
    btn.disabled = true; btn.textContent = "Reading…";
    try {
      const r = await (await api("/api/radiology/explain", { method: "POST", body: fd })).json();
      put(out, ...renderExplanation(r));
    } catch (ex) { put(out, h("div", { class: "notice bad" }, ex.message)); }
    btn.disabled = false; btn.textContent = "Explain report";
  });
  shell("#/radiology", [
    pageHead("Report explainer", "Upload a written radiology report and get its medical words explained in plain language. Nothing is stored."),
    h("div", { class: "notice" }, "This explains the words in a report. It does not look at scan images and is not a diagnosis."),
    band("Choose a report", null, zone, h("div", { class: "gap-s" }), out)]);
}

function renderExplanation(r) {
  const limits = h("div", { class: "notice" }, r.limits.map((x) => h("div", {}, x)));
  if (!r.is_radiology_report) return [h("div", { class: "notice warn" }, r.message), limits];
  const parts = [];
  parts.push(h("div", { class: "pagehead" }, h("div", { class: "ptitle" }, h("h2", {}, "Report summary"),
    h("div", {}, (r.modality.length ? r.modality : ["Scan type not stated"]).map((x) => h("span", { class: "chip" }, x)),
      r.body_region.map((x) => h("span", { class: "chip" }, cap(x)))))));
  if (r.source.read_by_ocr) parts.push(h("div", { class: "notice warn" }, r.source.note));
  if (r.urgent_words.length) parts.push(h("div", { class: "notice bad" }, `The report itself uses urgent wording (${r.urgent_words.join(", ")}). Speak to the treating doctor promptly.`));
  if (r.sections.impression) parts.push(band("Impression, as written", "The radiologist's own conclusion, with identifiers removed", h("p", {}, r.sections.impression)));
  parts.push(band("Medical words explained", "What each word means in general. Whether it applies to this patient is the doctor's decision.",
    r.findings_explained.length ? h("div", { class: "tablewrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Word in the report", "What the report says", "What the word means", "In the report"].map((c) => h("th", {}, c)))),
      h("tbody", {}, r.findings_explained.map((f) => h("tr", {}, h("td", {}, h("b", {}, f.term)),
        h("td", {}, h("span", { class: "chip " + (STATUS_CHIP[f.status] || "") }, STATUS_TEXT[f.status] || f.status)),
        h("td", {}, f.meaning), h("td", { class: "muted small" }, f.sentence)))))) : h("p", { class: "empty" }, "No words from the glossary were found, so nothing is explained. This does not mean the report is normal; read it with the doctor.")));
  if (r.normal_statements.length) parts.push(band("Statements of normal findings", "Written in the report", h("ul", {}, r.normal_statements.map((x) => h("li", {}, x)))));
  if (r.report_advice.length) parts.push(band("What the report recommends", "Repeated from the report, not added by this tool", h("ul", {}, r.report_advice.map((x) => h("li", {}, x)))));
  parts.push(limits);
  return parts;
}

// ---------------------------------------------------------------- audit (admin)
async function viewAudit() {
  const [{ entries }, chain] = await Promise.all([getJSON("/api/audit?limit=500"), getJSON("/api/audit/verify")]);
  const actions = [...new Set(entries.map((e) => e.action))].sort();
  const sel = h("select", { "aria-label": "Filter by action" }, h("option", { value: "" }, "All actions"), actions.map((a) => h("option", { value: a }, a.replace(/_/g, " "))));
  const body = h("tbody", {});
  const draw = () => put(body, ...entries.filter((e) => !sel.value || e.action === sel.value).map((e) =>
    h("tr", {}, h("td", { class: "mono" }, e.time.replace("T", " ").replace("+00:00", " UTC")), h("td", {}, e.user), h("td", {}, e.role),
      h("td", {}, e.action.replace(/_/g, " ")), h("td", { class: "mono" }, e.target || "–"),
      h("td", {}, h("span", { class: "chip " + (e.outcome === "ok" ? "ok" : "bad") }, e.outcome)), h("td", { class: "muted" }, e.detail || ""))));
  sel.addEventListener("change", draw);
  draw();
  shell("#/audit", [
    pageHead("Audit log", "Every sign-in, patient record view, export and upload. It records who and what, never document text.", sel),
    h("p", { class: "chain " + (chain.ok ? "ok" : "bad"), role: "status" }, chain.ok
      ? `Log integrity verified: ${fmt(chain.checked)} chained entries are intact.`
      : `Log integrity check failed at line ${chain.first_bad_line}. The log may have been edited.`),
    h("div", { class: "band" }, h("div", { class: "tablewrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Time", "User", "Role", "Action", "Target", "Outcome", "Detail"].map((c) => h("th", {}, c)))), body)))]);
}

// ---------------------------------------------------------------- router
async function route() {
  if (!me) {
    try { me = await getJSON("/api/me"); } catch (_) { renderSignIn(); return; }
  }
  const hash = location.hash || "#/overview";
  try {
    if (hash.startsWith("#/patients/") && can("patients")) await viewPatient(decodeURIComponent(hash.slice(11)));
    else if (hash === "#/patients" && can("patients")) await viewPatients();
    else if (hash.startsWith("#/progress/") && can("progress")) await viewProgress(decodeURIComponent(hash.slice(11)));
    else if (hash === "#/progress" && can("progress")) await viewProgressList();
    else if (hash === "#/upload" && can("upload")) await viewUpload();
    else if (hash === "#/radiology" && can("radiology")) await viewRadiology();
    else if (hash === "#/audit" && can("audit")) await viewAudit();
    else if (hash === "#/overview" || !NAV.some((n) => n.hash === hash)) await viewOverview();
    else { location.hash = "#/overview"; return; }
    document.getElementById("main")?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (ex) {
    if (ex.message !== "signed-out") shell(hash, h("div", { class: "notice bad" }, "Something went wrong: " + ex.message));
  }
}
window.addEventListener("hashchange", route);
route();
