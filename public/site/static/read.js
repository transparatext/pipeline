// Reading view (D79): one page for every /set/<P id>/p<page>[/l<line>] address, reached through one rewrite rule.
// Loads the set and its text from the export's shards, the scan from the library's IIIF server (D59), and the line
// positions of the copy (/data/layout/<C id>.json) where the export has them; a line in the text and its box on the
// scan light up together.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function parse() {
  const m = location.pathname.match(/\/set\/([^/]+)\/p(\d+)(?:\/l(\d+))?/);
  return m ? { id: m[1], page: +m[2], line: m[3] ? +m[3] : null } : null;
}

async function json(u) { const r = await fetch(u); if (!r.ok) throw new Error(u + " " + r.status); return r.json(); }

const txt = (v) => {   // a IIIF label/value in any of its shapes, as plain text
  if (Array.isArray(v)) { const d = v.find((x) => ["en", "de"].includes(x?.["@language"])) || v[0]; return txt(d); }
  if (v && typeof v === "object") return txt(v["@value"] ?? (v.en || v.de || v.none || Object.values(v)[0]));
  const d = document.createElement("div"); d.innerHTML = String(v ?? ""); return d.textContent.replace(/\s+/g, " ").trim();
};
function credit(m) {  // who scanned it and on what terms, as the library's manifest says
  const attr = txt(m.attribution ?? m.requiredStatement?.value);
  let lic = m.license ?? m.rights ?? ""; if (Array.isArray(lic)) lic = lic[0] || "";
  return (attr ? `“${esc(attr)}”. ` : "") + (lic ? `Terms: <a href="${esc(lic)}">${esc(lic.replace(/^https?:\/\//, ""))}</a>. ` : "");
}

async function canvasImage(manifest, page) {
  // IIIF Presentation 2 or 3: the image of canvas number `page` (0-based, as the pipeline counts pages). The image is
  // loaded from the library's server and never copied to this site.
  const m = await json(manifest);
  canvasImage.credit = credit(m);
  const canvases = m.sequences ? m.sequences[0].canvases : m.items;
  const c = canvases[page];
  if (!c) return null;
  if (m.sequences) {
    const res = c.images[0].resource;
    const svc = res.service && (res.service["@id"] || res.service.id);
    return { url: svc ? `${svc}/full/1000,/0/default.jpg` : res["@id"], w: c.width, h: c.height };
  }
  const body = c.items[0].items[0].body;
  const svc = body.service && (body.service[0]?.id || body.service[0]?.["@id"]);
  return { url: svc ? `${svc}/full/1000,/0/default.jpg` : body.id, w: c.width, h: c.height };
}

addEventListener("DOMContentLoaded", async () => {
  const at = parse();
  if (!at) { $("#title").textContent = "No page given."; return; }
  const index = await json("/data/sets/index.json");
  const row = index.find((r) => r.id === at.id);
  if (!row) { $("#title").textContent = `No paratext-set ${at.id}.`; return; }
  const [sets, texts] = await Promise.all([json(`/data/sets/${row.shard}.json`), json(`/data/texts/${row.tshard}.json`)]);
  const s = sets.find((x) => x.id === at.id), t = texts[at.id];
  document.title = `${s.title} · p. ${at.page} · Transparatext`;
  $("#title").innerHTML = `<a href="/set/${s.id}/">${esc(s.title)}</a>`;
  const PART = { preface: "Preface", dedication: "Dedication", postface: "Postface", notes: "Notes",
    introduction: "Introduction", other: "Other paratext" };
  const groups = t.blocks.map((b) => [PART[b.type] || b.type || "Paratext", b.pages.map((p) => p.page)]);
  if (t.title_page?.page != null && t.title_page.found_by !== "catalogue") groups.unshift(["Title page", [t.title_page.page]]);
  const pages = groups.flatMap((g) => g[1]);
  const i = pages.indexOf(at.page);
  const go = (j) => `/set/${s.id}/p${pages[j]}`;
  const nav = (j, label, key) => (j >= 0 && j < pages.length) ? `<a href="${go(j)}" rel="${key}">${label}</a>` : `<span class="note">${label}</span>`;
  $("#nav").innerHTML = `${nav(i - 1, "← previous page", "prev")} · page ${at.page} (${i + 1} of ${pages.length}) · ${nav(i + 1, "next page →", "next")}`;
  $("#strip").innerHTML = groups.map(([name, ps]) => `<span class="pgrp"><span class="plab">${esc(name)}</span>${ps.map((n) =>
    `<a href="/set/${s.id}/p${n}"${n === at.page ? ' aria-current="page"' : ""}>${n}</a>`).join("")}</span>`).join("");
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select") || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "ArrowLeft" && i > 0) location.href = go(i - 1);
    if (e.key === "ArrowRight" && i >= 0 && i < pages.length - 1) location.href = go(i + 1);
  });
  const page = t.blocks.flatMap((b) => b.pages).find((p) => p.page === at.page)
    || (t.title_page?.page === at.page ? { text: t.title_page.text } : { text: "" });
  let layout = null;
  const rel = await json("/data/release.json");
  if (s.copy.id && rel.counts.layout_files) { try { layout = (await json(`/data/layout/${s.copy.id}.json`)).pages[String(at.page)] || null; } catch (e) { layout = null; } }
  const lines = layout ? layout.lines.map((l) => l[4]) : page.text.split("\n").filter((x) => x.trim());
  $("#text").innerHTML = lines.map((l, k) => `<span class="ln" id="l${k + 1}" data-k="${k}">${esc(l)}</span>`).join("");
  const ocr = (s.who_did_what || []).find((x) => x.step === "The text of the pages");
  $("#src").innerHTML = `Scan by ${esc(s.copy.library)}, shown from the library's server (<a href="${esc(s.copy.manifest)}">IIIF manifest</a>). <span id="credit"></span>`
    + (ocr ? `Text: ${esc(ocr.what)}. ` : "")
    + (layout ? "Lines link to their place on the scan." : "No line positions for this page yet: text and scan are not linked line by line.");
  try {
    const img = await canvasImage(s.copy.manifest, at.page);
    if (canvasImage.credit) $("#credit").innerHTML = canvasImage.credit;
    if (img) {
      $("#scan").innerHTML = `<img alt="Scan of page ${at.page}" src="${esc(img.url)}">` + (layout ? layout.lines.map((l, k) =>
        `<div class="box" data-k="${k}" style="inset-inline-start:${(l[0] / layout.w * 100).toFixed(2)}%;inset-block-start:${(l[1] / layout.h * 100).toFixed(2)}%;inline-size:${(l[2] / layout.w * 100).toFixed(2)}%;block-size:${(l[3] / layout.h * 100).toFixed(2)}%"></div>`).join("") : "");
    }
  } catch (e) { $("#scan").innerHTML = `<p class="note">The library's scan could not be loaded here (${esc(e.message)}).</p>`; }
  const on = (k) => {
    document.querySelectorAll(".on").forEach((x) => x.classList.remove("on"));
    document.querySelectorAll(`[data-k="${k}"]`).forEach((x) => x.classList.add("on"));
  };
  document.addEventListener("mouseover", (e) => { const k = e.target.dataset?.k; if (k !== undefined) on(k); });
  document.addEventListener("click", (e) => {
    const k = e.target.dataset?.k;
    if (k !== undefined) history.replaceState(null, "", `/set/${s.id}/p${at.page}/l${+k + 1}`);
  });
  if (at.line) { on(at.line - 1); document.getElementById(`l${at.line}`)?.scrollIntoView({ block: "center" }); }
});
