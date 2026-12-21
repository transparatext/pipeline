// Browse and search (S8 Browse mockup; advanced search brought back 2026-12-21): the set list from
// /data/sets/index.json, facets with counts, a quick filter, advanced conditions (field + words, all applying
// together), a year range, sorting, and full-text search through Pagefind (which reads the set pages).
// Everything is in the address, so a search can be linked to.
const LABEL = {
  may_continue: "? May continue", title_page_probable: "? Title page probable",
  title_page_not_found: "– Title page not found", incomplete: "– Incomplete",
};
const LANG = { fre: "French", lat: "Latin", eng: "English", ita: "Italian", dut: "Dutch", spa: "Spanish", gre: "Greek",
  grc: "Greek", heb: "Hebrew", und: "not determined", mul: "several", zxx: "no language", dan: "Danish", swe: "Swedish", por: "Portuguese", pol: "Polish", rus: "Russian",
  ger: "German", ara: "Arabic", tur: "Turkish", per: "Persian", cze: "Czech", hun: "Hungarian", chi: "Chinese" };
let PLACES = {}, MOVES = {};
const placeOf = (r) => (r.pl_how === "place" || r.pl_how === "real_place") && PLACES[r.pl?.[0]] ? PLACES[r.pl[0]].name : "not on the map";
const FACETS = [
  ["mv", "Movement", (r) => (r.mv || []).length ? r.mv.map((m) => MOVES[m] || m) : ["none"]],
  ["catalogue", "Catalogue", (r) => [r.catalogue]],
  ["period", "Period", (r) => [r.year ? `${Math.floor(r.year / 25) * 25}–${Math.floor(r.year / 25) * 25 + 24}` : "no year"]],
  ["orig", "Translated from", (r) => r.orig_lang ? r.orig_lang.split("|").map((c) => LANG[c.trim()] || c.trim()) : ["not given"]],
  ["place", "Place of printing", (r) => [placeOf(r)]],
  ["named", "Translator", (r) => [r.translators.length ? "named in the record" : "not named"]],
  ["types", "Parts", (r) => r.types.length ? r.types : ["–"]],
  ["flags", "How sure", (r) => r.flags.length ? r.flags.map((f) => LABEL[f.split(":")[0]] || f) : ["no flag"]],
  ["library", "Scan from", (r) => [r.library]],
];
const FIELDS = { any: "Anywhere", title: "Title", translator: "Translator", place: "Place", publisher: "Publisher",
  id: "ID", text: "The prefaces' text" };
const state = { q: "", full: false, sel: {}, conds: [], from: "", to: "", sort: "year", shown: 50, hits: null };
let rows = [];

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fold = (s) => String(s || "").toLowerCase().replace(/ſ/g, "s").replace(/ae/g, "ä").replace(/oe/g, "ö").replace(/ue/g, "ü")
  .normalize("NFD").replace(/[̀-ͯ]/g, "");
const hay = {
  title: (r) => r.title, translator: (r) => r.translators.join(" "), place: (r) => r.place + " " + placeOf(r),
  publisher: (r) => r.publisher || "", id: (r) => r.id,
  any: (r) => [r.title, r.translators.join(" "), r.place, placeOf(r), r.publisher, r.id].join(" "),
};

function readUrl() {
  const p = new URLSearchParams(location.search);
  state.q = p.get("q") || ""; state.full = p.get("full") === "1";
  state.from = p.get("from") || ""; state.to = p.get("to") || ""; state.sort = p.get("sort") || "year";
  state.conds = p.getAll("c").map((c) => { const i = c.indexOf(":"); return { f: c.slice(0, i), v: c.slice(i + 1) }; })
    .filter((c) => FIELDS[c.f]);
  for (const [k] of FACETS) { const v = p.getAll(k); if (v.length) state.sel[k] = new Set(v); }
}
function writeUrl() {
  const p = new URLSearchParams();
  if (state.q) p.set("q", state.q);
  if (state.full) p.set("full", "1");
  for (const c of state.conds) if (c.v) p.append("c", `${c.f}:${c.v}`);
  if (state.from) p.set("from", state.from);
  if (state.to) p.set("to", state.to);
  if (state.sort !== "year") p.set("sort", state.sort);
  for (const [k, s] of Object.entries(state.sel)) for (const v of s) p.append(k, v);
  history.replaceState(null, "", "?" + p.toString());
}

async function fullText(q) {
  try {
    const pf = await import("/pagefind/pagefind.js");
    const s = await pf.search(q);
    const ids = new Set();
    const data = await Promise.all(s.results.map((r) => r.data()));
    for (const d of data) { const m = d.url.match(/\/set\/([^/]+)\//); if (m) ids.add(m[1]); }
    return ids;
  } catch (e) {
    $("#status").textContent = "Full-text search is not available in this build.";
    return new Set();
  }
}

function words(s) { return fold(s).split(/\s+/).filter(Boolean); }
function has(text, q) { const t = fold(text); return words(q).every((w) => t.includes(w)); }

function matches(r, skip) {
  if (state.q && !state.full && !has(hay.any(r), state.q)) return false;
  if (state.hits && !state.hits.has(r.id)) return false;
  for (const c of state.conds) if (c.v && c.f !== "text" && !has(hay[c.f](r), c.v)) return false;
  if (state.from && !(r.year && r.year >= +state.from)) return false;
  if (state.to && !(r.year && r.year <= +state.to)) return false;
  for (const [k, , get] of FACETS) {
    if (k === skip || !state.sel[k] || !state.sel[k].size) continue;
    if (!get(r).some((v) => state.sel[k].has(v))) return false;
  }
  return true;
}

const SORT = {
  year: (a, b) => (a.year || 9999) - (b.year || 9999) || a.id.localeCompare(b.id),
  "-year": (a, b) => (b.year || 0) - (a.year || 0) || a.id.localeCompare(b.id),
  title: (a, b) => fold(a.title).localeCompare(fold(b.title)), "-words": (a, b) => b.words - a.words,
  id: (a, b) => a.id.localeCompare(b.id),
};

function render() {
  const list = rows.filter((r) => matches(r)).sort(SORT[state.sort] || SORT.year);
  $("#count").textContent = `${list.length.toLocaleString("en")} paratext-sets`;
  $("#results").innerHTML = list.slice(0, state.shown).map((r) => `<li>
    <a class="tt" href="/set/${r.id}/">${esc(r.title || "(no title)")}</a>
    <div class="small">${r.year || "no year"}${r.place ? " · " + esc(r.place) : ""} · ${esc(r.catalogue)}${r.translators.length ? " · translated by " + esc(r.translators.join("; ")) : ""}
      · ${r.words.toLocaleString("en")} words · <span class="sign">${r.id}</span></div>
    <div>${r.flags.map((f) => `<span class="flag">${esc(LABEL[f.split(":")[0]] || f)}</span>`).join("")}</div></li>`).join("");
  $("#more").hidden = list.length <= state.shown;
  const box = $("#facets");
  box.innerHTML = FACETS.map(([k, name, get]) => {
    const c = new Map();
    for (const r of rows) if (matches(r, k)) for (const v of new Set(get(r))) c.set(v, (c.get(v) || 0) + 1);
    for (const v of state.sel[k] || []) if (!c.has(v)) c.set(v, 0);
    const vals = [...c.entries()].sort((a, b) => k === "period" ? a[0].localeCompare(b[0]) : b[1] - a[1]);
    const top = vals.filter(([v], i) => i < 12 || state.sel[k]?.has(v));
    return `<fieldset><legend>${name}</legend>${top.map(([v, n]) => `<label><input type="checkbox" data-k="${k}" value="${esc(v)}"
      ${state.sel[k]?.has(v) ? "checked" : ""}> ${esc(v)} <span class="n">${n.toLocaleString("en")}</span></label>`).join("")}
      ${vals.length > top.length ? `<span class="note">and ${vals.length - top.length} more: use the search</span>` : ""}</fieldset>`;
  }).join("");
  writeUrl();
}

function drawConds() {
  if (!state.conds.length) state.conds.push({ f: "any", v: "" });
  $("#conds").innerHTML = state.conds.map((c, i) => `<div class="cond" data-i="${i}">
    <label class="vh" for="cf${i}">Field</label><select id="cf${i}" data-i="${i}" class="cf">${Object.entries(FIELDS).map(([k, n]) =>
      `<option value="${k}"${k === c.f ? " selected" : ""}>${n}</option>`).join("")}</select>
    <label class="vh" for="cv${i}">Words</label><input id="cv${i}" data-i="${i}" class="cv" type="search" value="${esc(c.v)}" placeholder="words">
    ${state.conds.length > 1 ? `<button type="button" class="cx" data-i="${i}" aria-label="Remove this condition">×</button>` : ""}</div>`).join("");
}

async function run() {
  const texts = [state.full && state.q ? state.q : "", ...state.conds.filter((c) => c.f === "text" && c.v).map((c) => c.v)]
    .filter(Boolean);
  if (texts.length) {
    $("#status").textContent = "Searching the texts…";
    let hits = null;
    for (const q of texts) { const h = await fullText(q); hits = hits ? new Set([...hits].filter((x) => h.has(x))) : h; }
    state.hits = hits;
    $("#status").textContent = "";
  } else state.hits = null;
  state.shown = 50;
  render();
}

addEventListener("DOMContentLoaded", async () => {
  readUrl();
  $("#q").value = state.q; $("#full").checked = state.full;
  $("#yfrom").value = state.from; $("#yto").value = state.to; $("#sort").value = state.sort;
  if (state.conds.length || state.from || state.to || state.sort !== "year") $("#adv").open = true;
  drawConds();
  let mvs;
  [rows, PLACES, mvs] = await Promise.all([fetch("/data/sets/index.json").then((r) => r.json()),
    fetch("/data/places.json").then((r) => r.json()).catch(() => ({})),
    fetch("/data/movements.json").then((r) => r.json()).catch(() => [])]);
  for (const m of mvs) MOVES[m.alias] = m.name;
  if (state.sel.mv) state.sel.mv = new Set([...state.sel.mv].map((v) => MOVES[v] || v));   // ?mv=de from the map
  if (state.sel.place) {       // a link from the map names the place; match the gazetteer's name
    const names = new Set(Object.values(PLACES).map((p) => p.name));
    state.sel.place = new Set([...state.sel.place].filter((v) => names.has(v) || v === "not on the map"));
  }
  let t;
  const later = () => { clearTimeout(t); t = setTimeout(run, 300); };
  $("#sform").addEventListener("submit", (e) => { e.preventDefault(); run(); });
  $("#q").addEventListener("input", (e) => { state.q = e.target.value.trim(); later(); });
  $("#full").addEventListener("change", (e) => { state.full = e.target.checked; run(); });
  $("#conds").addEventListener("input", (e) => {
    const i = +e.target.dataset.i; if (Number.isNaN(i)) return;
    if (e.target.classList.contains("cv")) state.conds[i].v = e.target.value.trim();
    if (e.target.classList.contains("cf")) state.conds[i].f = e.target.value;
    later();
  });
  $("#conds").addEventListener("click", (e) => {
    if (!e.target.classList.contains("cx")) return;
    state.conds.splice(+e.target.dataset.i, 1); drawConds(); run();
  });
  $("#addc").addEventListener("click", () => { state.conds.push({ f: "title", v: "" }); drawConds(); $(`#cv${state.conds.length - 1}`).focus(); });
  $("#yfrom").addEventListener("input", (e) => { state.from = e.target.value; later(); });
  $("#yto").addEventListener("input", (e) => { state.to = e.target.value; later(); });
  $("#sort").addEventListener("change", (e) => { state.sort = e.target.value; render(); });
  $("#reset").addEventListener("click", () => {
    Object.assign(state, { q: "", full: false, sel: {}, conds: [], from: "", to: "", sort: "year" });
    $("#q").value = ""; $("#full").checked = false; $("#yfrom").value = ""; $("#yto").value = ""; $("#sort").value = "year";
    drawConds(); run();
  });
  $("#facets").addEventListener("change", (e) => {
    const k = e.target.dataset.k; if (!k) return;
    state.sel[k] = state.sel[k] || new Set();
    e.target.checked ? state.sel[k].add(e.target.value) : state.sel[k].delete(e.target.value);
    state.shown = 50; render();
  });
  $("#more").addEventListener("click", () => { state.shown += 100; render(); });
  run();
});
