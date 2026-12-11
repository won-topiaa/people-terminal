"use strict";

// 한국 교역 지도: 홈 카드와 리서치 산업 탭이 같이 쓴다
const mapWidth = 800, mapHeight = 350;
const noValue = "—";
const tradeLabel = (entry) => t(entry.ko, entry.en);
const money = (usd) => language === "en"
  ? (usd >= 1e9 ? `$${fmt(usd / 1e9, 2)}B` : `$${fmt(usd / 1e6, 1)}M`)
  : `${fmt(usd / 1e8, 1)}억 달러`;
const change = (current, prior) => prior > 0 && current != null ? (current / prior - 1) * 100 : null;
const svg = (name, attrs, ...children) => {
  const el = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  el.append(...children);
  return el;
};
const point = ([lon, lat]) => [((lon + 70 + 360) % 360) / 360 * mapWidth, (83 - lat) / 143 * mapHeight];
const korea = point([127.8, 36.4]);
function fitTradeMap(rows, countries) {
  const locations = [korea, ...rows.flatMap((row) => countries[row.code]?.at ? [point(countries[row.code].at)] : [])];
  const xs = locations.map(([x]) => x), ys = locations.map(([, y]) => y);
  const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
  // 화면 좌표 기준 여백으로 화살표의 곡선과 가까운 나라의 분리 표시까지 포함한다.
  const w = Math.min(mapWidth, Math.max(mapWidth / 4,
    (right - left) / (1 - 144 / mapWidth),
    (bottom - top) * mapWidth / mapHeight / (1 - 96 / mapHeight)));
  const height = w * mapHeight / mapWidth;
  return {
    x: Math.max(0, Math.min(mapWidth - w, (left + right - w) / 2)),
    y: Math.max(0, Math.min(mapHeight - height, (top + bottom - height) / 2)),
    w
  };
}
const mapIsDark = () => document.documentElement.dataset.theme
  ? document.documentElement.dataset.theme === "dark"
  : matchMedia("(prefers-color-scheme: dark)").matches;
const syncTradeMapTheme = () => document.querySelectorAll(".trade-map image").forEach((image) => {
  image.setAttribute("href", mapIsDark() ? "trade-map.svg" : "trade-map-light.svg");
});
new MutationObserver(syncTradeMapTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncTradeMapTheme);
// view({x, y, w}) = 지도에서 보이는 칸. 점·화살표·이름은 화면 좌표로 다시 그려서 확대해도 크기가 그대로다
let flowMapSeq = 0;
function flowMap(rows, countries, { flow = "X", partner = null, onSelect = null, view = { x: 0, y: 0, w: mapWidth } } = {}) {
  const out = flow === "X";
  const uid = `${flow}-${++flowMapSeq}`;
  const title = out ? t("한국에서 교역국으로 향하는 수출 화살표", "Arrows showing exports from Korea to trading partners")
    : t("교역국에서 한국으로 향하는 수입 화살표", "Arrows showing imports from trading partners into Korea");
  const marker = (id, width, height) => svg("marker", { id, viewBox: "0 0 24 20", markerWidth: width,
    markerHeight: height, markerUnits: "userSpaceOnUse", refX: 6, refY: 10, orient: "auto" },
  svg("path", { d: "M2 2 21 10 2 18 6 10Z", class: "trade-arrowhead" }));
  const outside = partner === "0";
  const image = svg("image", { href: mapIsDark() ? "trade-map.svg" : "trade-map-light.svg", width: mapWidth, height: mapHeight });
  const layer = svg("g", { class: "trade-layer" });
  const map = svg("svg", { class: `trade-map ${out ? "export" : "import"}`, viewBox: `0 0 ${mapWidth} ${mapHeight}`,
    role: "img", "aria-label": title },
  svg("defs", {}, marker(`tradeArrow${uid}`, 24, 20), marker(`tradeArrowNear${uid}`, 17, 14)), image, layer);
  map.setView = (next) => { view = next; draw(); };
  draw();
  return map;

  function draw() {
    const z = mapWidth / view.w;
    const project = ([x, y]) => [(x - view.x) * z, (y - view.y) * z];
    const inView = ([x, y]) => x >= 0 && x <= mapWidth && y >= 0 && y <= mapHeight;
    image.setAttribute("transform", `translate(${-view.x * z} ${-view.y * z}) scale(${z})`);
    const routes = [], dots = [], placed = [];
    const [kx, ky] = project(korea);
    const textWidth = (text, size) => [...text].reduce((sum, ch) => sum + (ch.charCodeAt(0) > 0x2e80 ? size : size * .62), 0);
    const hubText = t("한국", "KOREA");
    // 한국 점·이름 자리. 교역국 점과 이름은 이 상자와 서로를 피해서 놓는다.
    const blocked = [[kx - 14, ky - 14, kx + 14, ky + 14], [kx + 9, ky - 30, kx + 17 + textWidth(hubText, 18), ky - 4]];
    const hitsBox = (cx, cy, r, [x1, y1, x2, y2]) =>
      Math.hypot(cx - Math.max(x1, Math.min(cx, x2)), cy - Math.max(y1, Math.min(cy, y2))) < r;
    const spots = [[0, 0]];
    for (const r of [20, 28, 36, 46, 58, 72]) {
      for (let k = 0; k < 16; k++) spots.push([r * Math.cos(k * Math.PI / 8), r * Math.sin(k * Math.PI / 8)]);
    }
    const free = (cx, cy, x, y) => (!inView([x, y]) || (cx > 10 && cx < mapWidth - 10 && cy > 10 && cy < mapHeight - 10))
      && Math.hypot(cx - kx, cy - ky) >= 36 && !blocked.some((box) => hitsBox(cx, cy, 11, box))
      && placed.every((p) => Math.hypot(cx - p.cx, cy - p.cy) >= 21);
    rows.forEach((row, i) => {
      const place = countries[row.code];
      if (!place?.at) return;
      const [x, y] = project(point(place.at));
      const [ox, oy] = spots.find(([a, b]) => free(x + a, y + b, x, y)) || [0, 0];
      placed.push({ row, i, place, x, y, cx: x + ox, cy: y + oy });
    });
    const boxes = [...blocked, ...placed.map((p) => [p.cx - 10, p.cy - 10, p.cx + 10, p.cy + 10])];
    const overlaps = ([a1, b1, a2, b2], [c1, d1, c2, d2]) => a1 < c2 && c1 < a2 && b1 < d2 && d1 < b2;
    placed.forEach(({ row, i, place, x, y, cx, cy }) => {
      const dx = cx - kx, dy = cy - ky;
      const length = Math.hypot(dx, dy);
      const ux = dx / length, uy = dy / length;
      const bend = Math.min(68, length * 0.23) * (cx < kx ? 1 : -1);
      const control = [(cx + kx) / 2 - uy * bend, (cy + ky) / 2 + ux * bend];
      const trim = Math.min(length / 3, 16);
      const origin = [kx + ux * trim, ky + uy * trim], dest = [cx - ux * trim, cy - uy * trim];
      const active = row.code === partner;
      const route = svg("path", {
        d: `M ${out ? origin : dest} Q ${control} ${out ? dest : origin}`,
        class: `trade-route${active ? " selected" : outside ? "" : " secondary"}`,
        "stroke-width": (1.6 + 7.4 * Math.sqrt(row.usd / rows[0].usd)).toFixed(2),
        "marker-end": length < 56 ? `url(#tradeArrowNear${uid})` : `url(#tradeArrow${uid})`, "data-partner": row.code
      });
      if (active) routes.push(route);
      else routes.unshift(route);
      let label = null;
      if (active) {
        const name = tradeLabel(place), w = textWidth(name, 18) + 6;
        const options = [[cx, cy - 13, "middle"], [cx, cy + 27, "middle"], [cx + 13, cy + 6, "start"], [cx - 13, cy + 6, "end"]];
        const box = ([lx, ly, anchor]) => {
          const left = anchor === "middle" ? lx - w / 2 : anchor === "end" ? lx - w : lx;
          return [left, ly - 17, left + w, ly + 4];
        };
        const others = boxes.filter((b) => !(b[0] === cx - 10 && b[1] === cy - 10));
        const [lx, ly, anchor] = options.find((o) => {
          const b = box(o);
          return !inView([cx, cy]) || b[0] >= 0 && b[2] <= mapWidth && b[1] >= 0 && b[3] <= mapHeight && !others.some((x) => overlaps(b, x));
        }) || options[0];
        label = svg("text", { class: "trade-place-label", x: lx, y: ly, "text-anchor": anchor }, name);
      }
      const dot = svg("g", { class: `trade-dot${active ? " selected" : ""}`, "data-partner": row.code },
        svg("title", {}, tradeLabel(place)),
        ...(cx !== x || cy !== y ? [svg("line", { x1: x, y1: y, x2: cx, y2: cy })] : []),
        svg("circle", { cx, cy, r: 8 }),
        svg("text", { class: "trade-dot-number", x: cx, y: cy, dy: ".34em" }, String(i + 1)),
        ...(label ? [label] : []));
      if (onSelect) dot.addEventListener("click", () => onSelect(row.code));
      if (active) dots.push(dot);
      else dots.unshift(dot);
    });
    layer.replaceChildren(...routes,
      svg("circle", { class: "trade-hub-ring", cx: kx, cy: ky, r: 10 }),
      svg("circle", { class: "trade-hub", cx: kx, cy: ky, r: 4 }),
      svg("text", { class: "trade-hub-label", x: kx + 13, y: ky - 11 }, hubText),
    ...dots);
  }
}

// 리서치 지도 확대·축소: 버튼, 끌어서 이동, 두 손가락 핀치, Ctrl/⌘+휠(그냥 휠은 페이지 스크롤).
// view({x, y, w})는 바깥에서 들고 있어서 나라를 눌러 지도를 다시 그려도 보던 자리가 유지된다
const MAP_MAX_ZOOM = 6;
function zoomableMap(map, view) {
  const clamp = () => {
    view.w = Math.min(mapWidth, Math.max(mapWidth / MAP_MAX_ZOOM, view.w));
    const vh = view.w * mapHeight / mapWidth;
    view.x = Math.min(mapWidth - view.w, Math.max(0, view.x));
    view.y = Math.min(mapHeight - vh, Math.max(0, view.y));
  };
  const zoomed = () => view.w < mapWidth - .5;
  const apply = () => {
    clamp();
    map.setView({ ...view });
    map.classList.toggle("zoomed", zoomed());
    zoomOut.disabled = reset.disabled = !zoomed();
    zoomIn.disabled = view.w <= mapWidth / MAP_MAX_ZOOM + .5;
  };
  const toMap = (clientX, clientY) => {
    const r = map.getBoundingClientRect();
    return [view.x + (clientX - r.left) / r.width * view.w, view.y + (clientY - r.top) / r.height * view.w * mapHeight / mapWidth];
  };
  // (px, py) 지도 위 한 점을 화면에서 그 자리에 둔 채 factor배로 확대
  const zoomAt = (factor, px = view.x + view.w / 2, py = view.y + view.w * mapHeight / mapWidth / 2) => {
    const w = Math.min(mapWidth, Math.max(mapWidth / MAP_MAX_ZOOM, view.w / factor)), k = w / view.w;
    view.x = px - (px - view.x) * k;
    view.y = py - (py - view.y) * k;
    view.w = w;
    apply();
  };
  const button = (label, text, onclick) => h("button", { type: "button", class: "trade-zoom-btn", "aria-label": label, title: label, text, onclick });
  const zoomIn = button(t("지도 확대", "Zoom in"), "+", () => {
    if (zoomed()) return zoomAt(1.6);
    view.w = mapWidth / 1.6;
    view.x = korea[0] - view.w / 2;
    view.y = korea[1] - view.w * mapHeight / mapWidth / 2;
    apply();
  });
  const zoomOut = button(t("지도 축소", "Zoom out"), "−", () => zoomAt(1 / 1.6));
  const reset = button(t("지도 원래 크기", "Reset map"), "⟲", () => { view.x = view.y = 0; view.w = mapWidth; apply(); });

  map.addEventListener("wheel", (event) => {
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    zoomAt(Math.exp(-event.deltaY * .01), ...toMap(event.clientX, event.clientY));
  }, { passive: false });
  map.addEventListener("dblclick", (event) => { event.preventDefault(); zoomAt(1.6, ...toMap(event.clientX, event.clientY)); });

  const pointers = new Map();
  let moved = 0, pinch = null;
  map.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    pointers.set(event.pointerId, [event.clientX, event.clientY]);
    if (pointers.size === 1) moved = 0;
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { dist: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1 };
    }
  });
  map.addEventListener("pointermove", (event) => {
    const last = pointers.get(event.pointerId);
    if (!last) return;
    const r = map.getBoundingClientRect();
    if (pointers.size === 1) {
      const dx = event.clientX - last[0], dy = event.clientY - last[1];
      moved += Math.abs(dx) + Math.abs(dy);
      if (zoomed()) {
        if (moved > 4 && !map.hasPointerCapture(event.pointerId)) map.setPointerCapture(event.pointerId);
        view.x -= dx / r.width * view.w;
        view.y -= dy / r.height * view.w * mapHeight / mapWidth;
        apply();
      }
    }
    pointers.set(event.pointerId, [event.clientX, event.clientY]);
    if (pointers.size === 2 && pinch) {
      const [a, b] = [...pointers.values()], dist = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1;
      moved += 10;
      zoomAt(dist / pinch.dist, ...toMap((a[0] + b[0]) / 2, (a[1] + b[1]) / 2));
      pinch.dist = dist;
    }
  });
  const release = (event) => {
    pointers.delete(event.pointerId);
    if (pointers.size < 2) pinch = null;
  };
  map.addEventListener("pointerup", release);
  map.addEventListener("pointercancel", release);
  // 끌어서 옮긴 뒤 손을 뗀 자리의 나라가 눌린 것으로 치지 않는다
  map.addEventListener("click", (event) => { if (moved > 6) { event.stopPropagation(); event.preventDefault(); } }, true);

  apply();
  return h("div", { class: "trade-map-zoom" }, map,
    h("div", { class: "trade-zoom-controls", role: "group", "aria-label": t("지도 확대·축소", "Map zoom") }, zoomIn, zoomOut, reset),
    h("small", { class: "trade-zoom-hint muted", text: t("두 손가락 또는 Ctrl/⌘+휠로 확대, 끌어서 이동", "Pinch or Ctrl/⌘ + scroll to zoom, drag to pan") }));
}
