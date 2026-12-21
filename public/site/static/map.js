// Maps that zoom and move freely north–south and east–west (David, 2026-12-21). One frame for every map: the land
// (Natural Earth 1:50m, /static/land.svg) in an equirectangular grid, x = (lon + 180) * 10, y = (84 − lat) * 10, so
// marks are placed with TTMap.xy(lon, lat). Wheel or pinch to zoom, drag to move, keys: arrows move, + and − zoom,
// 0 shows the starting view. Marks keep their size on screen: `onview(k)` gets the map units per screen pixel.
(function () {
  const W = 3600, H = 1440, NS = "http://www.w3.org/2000/svg";
  let landPath = null;
  const xy = (lon, lat) => [(lon + 180) * 10, (84 - lat) * 10];

  async function land() {
    if (!landPath) {
      landPath = fetch("/static/land.svg").then((r) => r.text())
        .then((t) => (t.match(/ d="([^"]+)"/) || [, ""])[1]).catch(() => "");
    }
    return landPath;
  }

  function make(box, opt) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", opt.label || "Map");
    svg.setAttribute("tabindex", "0");
    svg.classList.add("pmap-svg");
    const sea = document.createElementNS(NS, "rect");
    Object.entries({ x: -W, y: -H, width: 3 * W, height: 3 * H, fill: "#e6ebea" }).forEach(([k, v]) => sea.setAttribute(k, v));
    const g = document.createElementNS(NS, "path");
    g.setAttribute("fill", "#efe9dc"); g.setAttribute("stroke", "#c9c0ae"); g.setAttribute("vector-effect", "non-scaling-stroke");
    g.setAttribute("stroke-width", "0.8");
    const marks = document.createElementNS(NS, "g");
    svg.append(sea, g, marks);
    const ctl = document.createElement("div");
    ctl.className = "pmap-ctl";
    ctl.innerHTML = `<button type="button" data-z="in" aria-label="Zoom in">+</button><button type="button" data-z="out" aria-label="Zoom out">−</button><button type="button" data-z="home" aria-label="Back to the starting view">⌂</button>`;
    const hint = document.createElement("div");
    hint.className = "pmap-hint";
    hint.textContent = "Drag to move · wheel, pinch or + − to zoom · arrow keys";
    box.classList.add("pmap");
    box.append(svg, ctl, hint);
    land().then((d) => g.setAttribute("d", d));

    const home = opt.view.slice();          // [x, y, w, h] in map units
    let v = home.slice();
    const aspect = () => (box.clientHeight || 1) / (box.clientWidth || 1);
    function clamp() {
      v[2] = Math.min(Math.max(v[2], 30), W * 1.2);
      v[3] = v[2] * aspect();
      v[0] = Math.min(Math.max(v[0], -v[2] / 2), W - v[2] / 2);
      v[1] = Math.min(Math.max(v[1], -v[3] / 2), H - v[3] / 2);
    }
    function draw() {
      clamp();
      svg.setAttribute("viewBox", v.map((n) => n.toFixed(2)).join(" "));
      opt.onview && opt.onview(v[2] / (box.clientWidth || 1), v);
    }
    function zoom(f, cx, cy) {             // f < 1 zooms in; (cx, cy) the fixed point in map units
      cx ??= v[0] + v[2] / 2; cy ??= v[1] + v[3] / 2;
      const w = Math.min(Math.max(v[2] * f, 30), W * 1.2), s = w / v[2];
      v = [cx - (cx - v[0]) * s, cy - (cy - v[1]) * s, w, v[3] * s];
      draw();
    }
    const toMap = (ex, ey) => {
      const r = svg.getBoundingClientRect();
      return [v[0] + (ex - r.left) / r.width * v[2], v[1] + (ey - r.top) / r.height * v[3]];
    };
    ctl.addEventListener("click", (e) => {
      const z = e.target.dataset.z;
      if (z === "in") zoom(1 / 1.6); else if (z === "out") zoom(1.6); else if (z === "home") { v = home.slice(); draw(); }
    });
    svg.addEventListener("wheel", (e) => {
      e.preventDefault();
      const [cx, cy] = toMap(e.clientX, e.clientY);
      zoom(Math.exp(e.deltaY * (e.deltaMode ? 0.05 : 0.0015)), cx, cy);
    }, { passive: false });
    const ptrs = new Map();
    let last = null, moved = 0, pinch = null;
    svg.addEventListener("pointerdown", (e) => {
      ptrs.set(e.pointerId, [e.clientX, e.clientY]);
      if (ptrs.size === 1) { last = [e.clientX, e.clientY]; moved = 0; }
      if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; pinch = Math.hypot(a[0] - b[0], a[1] - b[1]); }
    });
    svg.addEventListener("pointermove", (e) => {
      if (!ptrs.has(e.pointerId)) return;
      ptrs.set(e.pointerId, [e.clientX, e.clientY]);
      if (ptrs.size === 2 && pinch) {
        const [a, b] = [...ptrs.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        const [cx, cy] = toMap((a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
        zoom(pinch / d, cx, cy); pinch = d; return;
      }
      if (!last) return;
      const r = svg.getBoundingClientRect(), dx = e.clientX - last[0], dy = e.clientY - last[1];
      moved += Math.abs(dx) + Math.abs(dy);
      if (moved > 4) { svg.setPointerCapture(e.pointerId); svg.classList.add("dragging"); }
      v[0] -= dx / r.width * v[2]; v[1] -= dy / r.height * v[3];
      last = [e.clientX, e.clientY];
      draw();
    });
    const up = (e) => {
      ptrs.delete(e.pointerId);
      if (ptrs.size < 2) pinch = null;
      if (!ptrs.size) { last = null; svg.classList.remove("dragging"); }
    };
    svg.addEventListener("pointerup", up);
    svg.addEventListener("pointercancel", up);
    // a drag that ends on a mark is not a click on it
    svg.addEventListener("click", (e) => { if (moved > 4) { e.preventDefault(); e.stopPropagation(); } }, true);
    svg.addEventListener("keydown", (e) => {
      moved = 0;
      const step = 0.15, k = e.key;
      if (k === "ArrowLeft") v[0] -= v[2] * step; else if (k === "ArrowRight") v[0] += v[2] * step;
      else if (k === "ArrowUp") v[1] -= v[3] * step; else if (k === "ArrowDown") v[1] += v[3] * step;
      else if (k === "+" || k === "=") return zoom(1 / 1.4), e.preventDefault();
      else if (k === "-" || k === "_") return zoom(1.4), e.preventDefault();
      else if (k === "0") { v = home.slice(); } else return;
      e.preventDefault(); draw();
    });
    addEventListener("resize", draw);
    requestAnimationFrame(draw);
    return { svg, marks, redraw: draw, zoom, view: () => v.slice(), el: (n, a) => {
      const x = document.createElementNS(NS, n);
      for (const [k, val] of Object.entries(a || {})) x.setAttribute(k, val);
      return x;
    } };
  }

  window.TTMap = { make, xy, W, H };
})();
