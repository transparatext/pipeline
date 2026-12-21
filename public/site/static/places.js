// "Where they were printed" (S8 movement mockup, brought back 2026-12-21): the sets' places of printing as circles
// sized by the number of sets printed there in the years chosen; a click lists a place's sets. Places come from the
// catalogue's place field matched to our gazetteer (data/places.csv: drafted by hand, coordinates approximate,
// unchecked). A book with several places counts at the first; "Frankfurt und Leipzig", a formula often used for
// books printed elsewhere, and false imprints are kept off the map and counted below it.
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const OFF = { none: "with no place in the record", unknown: "whose place we have not identified yet",
    fictitious: "with a false imprint", frankfurt_leipzig: "with the formula “Frankfurt und Leipzig”, often used for books printed elsewhere",
    country: "with a country only", nocoord: "at places we have no coordinates for yet" };

  addEventListener("DOMContentLoaded", async () => {
    const box = $("#de-map");
    if (!box) return;
    const mv = box.dataset.movement;
    const [all, places] = await Promise.all([fetch("/data/sets/index.json").then((r) => r.json()),
      fetch("/data/places.json").then((r) => r.json()).catch(() => ({}))]);
    const rows = mv ? all.filter((r) => (r.mv || []).includes(mv)) : all;
    const years = rows.map((r) => r.year).filter(Boolean);
    const y0 = Math.min(...years), y1 = Math.max(...years);
    const from = $("#pl-from"), to = $("#pl-to");
    from.min = to.min = y0; from.max = to.max = y1;
    const p = new URLSearchParams(location.search);
    from.value = p.get("from") || y0; to.value = p.get("to") || y1;
    let sel = p.get("place") || null, k = 1;
    const [ax, ay] = TTMap.xy(2, 57.5), [bx, by] = TTMap.xy(26, 44);
    const map = TTMap.make(box, { view: [ax, ay, bx - ax, by - ay], label: "Map of Europe with the places where the sets were printed",
      onview: (kk) => { k = kk; size(); } });
    let counts = new Map(), circles = [];

    function inRange(r) { return r.year && r.year >= +from.value && r.year <= +to.value; }
    function tally() {
      counts = new Map(); const off = {}; let n = 0;
      for (const r of rows) {
        if (!inRange(r)) continue;
        n++;
        let why = r.pl_how === "place" || r.pl_how === "real_place" ? "" : (r.pl_how || "none");
        const id = (r.pl || [])[0];
        if (!why && !places[id]) why = "nocoord";
        if (why) { off[why] = (off[why] || 0) + 1; continue; }
        counts.set(id, (counts.get(id) || 0) + 1);
      }
      const noyear = rows.filter((r) => !r.year).length;
      return { off, n, noyear };
    }
    const rad = (n) => (2.5 + Math.sqrt(n) * 0.85) * Math.max(0.5, Math.min(1, box.clientWidth / 800));   // screen px; smaller on phones
    function size() {
      // names where they fit: biggest places first, a name is left out where it would cover one already placed
      const placed = [];
      for (const c of [...circles].sort((x, y) => (y.id === sel) - (x.id === sel) || y.n - x.n)) {
        const r = rad(c.n) * k;
        c.circle.setAttribute("r", r.toFixed(2));
        c.circle.setAttribute("stroke-width", (1 * k).toFixed(2));
        c.text.setAttribute("font-size", (12.5 * k).toFixed(2));
        const x = c.x + r + 3 * k, y = c.y + 4 * k, w = c.text.textContent.length * 6.6 * k, h = 14 * k;
        c.text.setAttribute("x", x.toFixed(2)); c.text.setAttribute("y", y.toFixed(2));
        const box = [x, y - h + 2 * k, x + w, y + 3 * k];
        const free = !placed.some((q) => box[0] < q[2] && q[0] < box[2] && box[1] < q[3] && q[1] < box[3]);
        c.text.style.display = free ? "" : "none";
        if (free) placed.push(box);
      }
    }
    function draw() {
      const { off, n, noyear } = tally();
      map.marks.replaceChildren();
      circles = [];
      const order = [...counts.entries()].sort((a, b) => b[1] - a[1]);
      const gC = map.el("g"), gT = map.el("g", { class: "pl-labels" });
      for (const [id, c] of order) {
        const pl = places[id], [x, y] = TTMap.xy(pl.lon, pl.lat);
        const a = map.el("a", { href: `?place=${id}`, "data-id": id, class: "pl" + (id === sel ? " on" : "") });
        const circle = map.el("circle", { cx: x, cy: y, r: 3 });
        const t = map.el("title"); t.textContent = `${pl.name}: ${c.toLocaleString("en")} set${c > 1 ? "s" : ""}`;
        circle.append(t); a.append(circle); gC.prepend(a);       // big circles below small ones
        const text = map.el("text", { x, y }); text.textContent = `${pl.name} ${c.toLocaleString("en")}`;
        gT.append(text);
        circles.push({ id, n: c, x, y, circle, text });
      }
      map.marks.append(gC, gT);
      size();
      const onMap = [...counts.values()].reduce((s, v) => s + v, 0);
      const offT = Object.entries(off).sort((a, b) => b[1] - a[1]).map(([w, v]) => `${v.toLocaleString("en")} ${OFF[w] || w}`);
      $("#pl-off").innerHTML = `${onMap.toLocaleString("en")} of the ${n.toLocaleString("en")} sets printed ${from.value}–${to.value} are on the map, at ${counts.size} places. `
        + (offT.length ? `Not on the map: ${offT.join("; ")}. ` : "") + (noyear ? `${noyear} sets have no year and are left out. ` : "")
        + `<a href="/methods/#places">How places are read</a>`;
      panel();
      const q = new URLSearchParams();
      if (+from.value !== y0) q.set("from", from.value);
      if (+to.value !== y1) q.set("to", to.value);
      if (sel) q.set("place", sel);
      history.replaceState(null, "", (q.toString() ? "?" + q : location.pathname) + "#map");
    }
    function panel() {
      const out = $("#pl-panel");
      if (!sel || !places[sel]) {
        const order = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
        out.innerHTML = `<div class="pl-h">The busiest places</div><ol class="pl-top">${order.map(([id, c]) =>
          `<li><a href="?place=${id}" data-id="${id}">${esc(places[id].name)}</a> <span class="n">${c.toLocaleString("en")}</span></li>`).join("")}</ol>
          <p class="small">Click a place to list its sets. Circles are sized by the number of sets printed there in the years chosen.</p>`;
        return;
      }
      const mine = rows.filter((r) => inRange(r) && (r.pl || [])[0] === sel && (r.pl_how === "place" || r.pl_how === "real_place"))
        .sort((a, b) => a.year - b.year);
      const name = places[sel].name;
      out.innerHTML = `<div class="pl-h">${esc(name)} · ${mine.length.toLocaleString("en")} set${mine.length === 1 ? "" : "s"}</div>
        <p class="small">${from.value}–${to.value}. <a href="/browse/?place=${encodeURIComponent(name)}&from=${from.value}&to=${to.value}${mv ? "&mv=" + mv : ""}">Open in Browse</a> · <a href="#" id="pl-clear">all places</a></p>
        <ol class="pl-list">${mine.slice(0, 60).map((r) => `<li><span class="y">${r.year}</span> <a href="/set/${r.id}/">${esc(r.title || "(no title)")}</a></li>`).join("")}</ol>
        ${mine.length > 60 ? `<p class="small"><a href="/browse/?place=${encodeURIComponent(name)}&from=${from.value}&to=${to.value}${mv ? "&mv=" + mv : ""}">All ${mine.length.toLocaleString("en")} in Browse</a></p>` : ""}
        <p class="small">Coordinates approximate (city centre) <span class="sign">○ ${esc(places[sel].source.split(";")[0])}</span></p>`;
    }
    function pick(id) { sel = id; draw(); }
    box.addEventListener("click", (e) => {
      const a = e.target.closest("a.pl"); if (!a) return;
      e.preventDefault(); pick(a.dataset.id);
    });
    $("#pl-panel").addEventListener("click", (e) => {
      if (e.target.id === "pl-clear") { e.preventDefault(); pick(null); return; }
      const id = e.target.dataset?.id; if (id) { e.preventDefault(); pick(id); }
    });
    let t;
    for (const inp of [from, to]) inp.addEventListener("input", () => { clearTimeout(t); t = setTimeout(draw, 200); });
    $("#pl-all").addEventListener("click", () => { from.value = y0; to.value = y1; draw(); });
    draw();
  });
})();
