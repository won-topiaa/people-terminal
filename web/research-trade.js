"use strict";

const tradeProduct = $("#tradeProduct");
const tradeDirection = $("#tradeDirection");
const tradeState = { flow: "X", partner: null, data: null };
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
const mapIsDark = () => document.documentElement.dataset.theme
  ? document.documentElement.dataset.theme === "dark"
  : matchMedia("(prefers-color-scheme: dark)").matches;
const syncTradeMapTheme = () => document.querySelectorAll(".trade-map image").forEach((image) => {
  image.setAttribute("href", mapIsDark() ? "trade-map.svg" : "trade-map-light.svg");
});
new MutationObserver(syncTradeMapTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncTradeMapTheme);
const productDescriptions = {
  "8542": {
    ko: "집적회로(HS 8542)는 메모리·프로세서 등 전자 집적회로와 그 부분품입니다. 반도체 전체나 HBM만을 집계한 수치는 아닙니다.",
    en: "Integrated circuits (HS 8542) covers electronic integrated circuits, including memory and processors, and their parts. It is not all semiconductors or HBM alone."
  },
  "8703": {
    ko: "승용차(HS 8703)는 주로 사람을 운송하도록 설계된 자동차로, 내연기관차·하이브리드차·전기차 등을 포함합니다. 버스·화물차는 별도 품목입니다.",
    en: "Passenger cars (HS 8703) covers vehicles principally designed to carry people, including combustion-engine, hybrid and electric cars. Buses and goods vehicles are separate categories."
  },
  "3304": {
    ko: "미용·화장품(HS 3304)은 메이크업·피부관리·자외선 차단·손발톱 관리 제품 등입니다. 향수·샴푸 등 모든 화장품을 포함하는 분류는 아닙니다.",
    en: "Beauty & cosmetics (HS 3304) covers makeup, skin care, sun protection and manicure/pedicure preparations. It does not cover every cosmetic product, such as perfume or shampoo."
  }
};

function flowMap(rows, countries, selectPartner) {
  const out = tradeState.flow === "X";
  const title = out ? t("한국에서 교역국으로 향하는 수출 화살표", "Arrows showing exports from Korea to trading partners")
    : t("교역국에서 한국으로 향하는 수입 화살표", "Arrows showing imports from trading partners into Korea");
  const marker = (id, width, height) => svg("marker", { id, viewBox: "0 0 24 20", markerWidth: width,
    markerHeight: height, markerUnits: "userSpaceOnUse", refX: 6, refY: 10, orient: "auto" },
  svg("path", { d: "M2 2 21 10 2 18 6 10Z", class: "trade-arrowhead" }));
  const routes = [], dots = [], used = [korea];
  const outside = tradeState.partner === "0";
  rows.forEach((row, i) => {
    const place = countries[row.code];
    if (!place?.at) return;
    const [x, y] = point(place.at), [kx, ky] = korea;
    const dx = x - kx, dy = y - ky;
    const length = Math.hypot(dx, dy);
    const ux = dx / length, uy = dy / length;
    const bend = Math.min(68, length * 0.23) * (x < kx ? 1 : -1);
    const control = [(x + kx) / 2 - uy * bend, (y + ky) / 2 + ux * bend];
    const trim = Math.min(length / 4, 24);
    const origin = [kx + ux * trim, ky + uy * trim], dest = [x - ux * trim, y - uy * trim];
    const active = row.code === tradeState.partner;
    const route = svg("path", {
      d: `M ${out ? origin : dest} Q ${control} ${out ? dest : origin}`,
      class: `trade-route${active ? " selected" : outside ? "" : " secondary"}`,
      "stroke-width": (1.6 + 7.4 * Math.sqrt(row.usd / rows[0].usd)).toFixed(2),
      "marker-end": length < 56 ? "url(#tradeArrowNear)" : "url(#tradeArrow)", "data-partner": row.code
    });
    if (active) routes.push(route);
    else routes.unshift(route);
    const offsets = [[0, 0], [-18, 0], [18, 0], [0, 19], [0, -19], [-20, 18], [20, 18], [-24, -22], [24, -22]];
    const [ox, oy] = offsets.find(([a, b]) => used.every(([px, py]) => Math.hypot(x + a - px, y + b - py) >= 18)) || [0, 0];
    used.push([x + ox, y + oy]);
    const dot = svg("g", { class: `trade-dot${active ? " selected" : ""}`, "data-partner": row.code },
      svg("title", {}, tradeLabel(place)),
      ...(ox || oy ? [svg("line", { x1: x, y1: y, x2: x + ox, y2: y + oy })] : []),
      svg("circle", { cx: x + ox, cy: y + oy, r: 8 }),
      svg("text", { class: "trade-dot-number", x: x + ox, y: y + oy, dy: ".34em" }, String(i + 1)),
      ...(active ? [svg("text", { class: "trade-place-label", x: x + ox, y: y + oy - 12,
        "text-anchor": x > mapWidth - 100 ? "end" : "middle" }, tradeLabel(place))] : []));
    dot.addEventListener("click", () => selectPartner(row.code));
    dots.push(dot);
  });
  return svg("svg", { class: `trade-map ${out ? "export" : "import"}`, viewBox: `0 0 ${mapWidth} ${mapHeight}`,
    role: "img", "aria-label": title },
  svg("defs", {}, marker("tradeArrow", 24, 20), marker("tradeArrowNear", 17, 14)),
  svg("image", { href: mapIsDark() ? "trade-map.svg" : "trade-map-light.svg", width: mapWidth, height: mapHeight }),
  ...routes, ...dots,
  svg("circle", { class: "trade-hub-ring", cx: korea[0], cy: korea[1], r: 10 }),
  svg("circle", { class: "trade-hub", cx: korea[0], cy: korea[1], r: 4 }),
  svg("text", { class: "trade-hub-label", x: korea[0] + 13, y: korea[1] - 11 }, t("한국", "KOREA")));
}

function tradeStats(row, title, year, comparison) {
  const old = row.previous;
  const unitValue = row.kg > 0 ? row.usd / row.kg : null;
  const oldUnitValue = old?.kg > 0 ? old.usd / old.kg : null;
  const values = [
    [t("교역금액", "Trade value"), money(row.usd), change(row.usd, old?.usd)],
    [t("순중량", "Net weight"), row.kg > 0 ? `${fmt(row.kg / 1000, 1)} t` : null, change(row.kg, old?.kg)],
    [t("평균 단가", "Unit value"), unitValue == null ? null : `$${fmt(unitValue)}/kg`, change(unitValue, oldUnitValue)]
  ];
  return h("section", { class: "trade-details", id: "tradeDetails", "aria-live": "polite" },
    h("div", { class: "trade-subhead" }, h("h3", { text: title }),
      h("span", { class: "muted small", text: t(`${year}년 · ${comparison}년 대비`, `${year} vs ${comparison}`) })),
    h("dl", { class: "trade-metrics" }, ...values.map(([label, val, delta]) =>
      h("div", null, h("dt", { text: label }), h("dd", null, h("b", { text: val ?? noValue }),
        h("small", { class: delta == null ? "muted" : tone(delta), text: delta == null
          ? t("비교값 없음", "No comparison") : pct(delta) }))))),
    row.estimated || old?.estimated ? h("p", { class: "muted small", text: t("출처의 추정 중량을 포함합니다.", "Includes source-estimated weights.") }) : null);
}

function renderTrade(data) {
  tradeState.data = data;
  $("#tradeControls").hidden = $("#tradePeriod").hidden = !data;
  tradeDirection.setAttribute("aria-label", t("교역 방향", "Trade direction"));
  const body = $("#tradeBody");
  if (!data) {
    body.replaceChildren(note(t("품목·국가별 수출입 자료를 사용할 수 없습니다.", "Product-by-partner trade data is unavailable.")));
    return;
  }
  const productCode = Object.hasOwn(data.products, tradeProduct.value) ? tradeProduct.value : Object.keys(data.products)[0];
  tradeProduct.replaceChildren(...Object.entries(data.products).map(([code, product]) =>
    h("option", { value: code, text: `${tradeLabel(product)} · HS ${code}` })));
  tradeProduct.value = productCode;
  const flow = data.products[productCode].flows[tradeState.flow];
  $("#tradePeriod").textContent = t(`${data.year}년 연간 통계`, `${data.year} annual data`);
  for (const button of tradeDirection.querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.value === tradeState.flow));
  const rows = flow.partners;
  const row = tradeState.partner === "0" ? flow.world
    : rows.find(({ code }) => code === tradeState.partner) || rows.find(({ code }) => data.countries[code]?.at) || flow.world;
  tradeState.partner = row.code;
  const selectPartner = (code, keyboard = false) => {
    tradeState.partner = code;
    renderTrade(data);
    if (keyboard) [...body.querySelectorAll("button[data-partner]")].find((el) => el.dataset.partner === code)?.focus({ preventScroll: true });
  };
  const partnerButton = (item, rank) => h("button", {
    class: "trade-market", type: "button", "data-partner": item.code,
    "aria-pressed": String(item.code === row.code), "aria-controls": "tradeDetails",
    onclick: (event) => selectPartner(item.code, event.detail === 0)
  }, rank ? h("span", { class: "trade-rank", text: data.countries[item.code]?.at ? rank : "·" }) : null,
  h("span", { text: item.code === "0" ? t("전 세계", "World") : tradeLabel(data.countries[item.code]) }),
  h("b", { text: money(item.usd) }));
  const description = productDescriptions[productCode];
  body.replaceChildren(
    description ? h("p", { id: "tradeProductDescription", class: "muted small", text: tradeLabel(description) }) : null,
    flowMap(rows, data.countries, selectPartner),
    h("div", { class: "trade-legend small muted" },
      h("span", { class: "trade-key", "aria-hidden": "true", text: "➝" }),
      t("굵을수록 교역금액이 큽니다. 실제 운송 항로가 아닙니다.",
        "Thicker arrows indicate higher trade value. These are not shipping routes.")),
    h("div", { class: "trade-subhead" },
      h("h3", { text: t(`상위 ${rows.length}개 교역 상대`, `Top ${rows.length} trading partners`) }), partnerButton(flow.world)),
    h("div", { class: "trade-markets" }, ...rows.map((item, i) => partnerButton(item, i + 1))),
    tradeStats(row, row.code === "0" ? t("전 세계", "World") : tradeLabel(data.countries[row.code]), data.year, data.previous_year),
    note(t("단가는 금액을 순중량으로 나눈 평균으로, 제품 구성에 따라 달라집니다. 통계상 위치가 특정되지 않는 상대는 목록에만 표시합니다.",
      "Unit value is trade value divided by net weight and can change with the product mix. Partners without a specific location appear only in the list.")),
    h("div", { class: "research-sources" },
      link(data.source, { class: "ki-source" }, t("교역: UN Comtrade", "Trade: UN Comtrade")),
      link("https://www.naturalearthdata.com/about/terms-of-use/", { class: "ki-source" }, t("지도: Natural Earth", "Map: Natural Earth"))));
}

tradeProduct.addEventListener("change", () => { tradeState.partner = null; renderTrade(tradeState.data); });
tradeDirection.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button || tradeState.flow === button.value) return;
  tradeState.flow = button.value;
  tradeState.partner = null;
  renderTrade(tradeState.data);
});

function logisticsTable(headers, rows) {
  return h("table", { class: "etf-t logistics-table" },
    h("thead", null, h("tr", null, ...headers.map((text) => h("th", { scope: "col", text })))),
    h("tbody", null, ...rows.map(([name, ...cells]) => h("tr", null, h("th", { scope: "row", text: name }),
      ...cells.map((text) => h("td", { text }))))));
}

function renderLogistics(data) {
  const ports = data?.ports, freight = data?.freight;
  const portsRows = ports?.rows.map((row) => [tradeLabel(row), ...[row.total, row.trade, row.transshipment]
    .map((n) => n == null ? noValue : `${row.rounded ? "≈" : ""}${fmt(n, 0)}`)]);
  $("#logisticsBody").replaceChildren(
    h("div", { class: "trade-subhead" }, h("h3", { text: t("컨테이너 물동량", "Container throughput") }),
      ports ? h("span", { class: "chip", text: tradeLabel(ports.period) }) : null),
    ports ? logisticsTable([t("항만", "Port"), t("전체", "Total"), t("수출입 합계", "Import/export"), t("환적", "Transshipment")], portsRows)
      : note(t("항만 물동량 자료를 사용할 수 없습니다.", "Port throughput data is unavailable.")),
    ports ? h("p", { class: "muted small" }, t("단위: 천 TEU. ≈는 원문 반올림 수치입니다. 전체에는 연안 물량도 포함될 수 있습니다.", "In thousands of TEU. ≈ indicates figures rounded by the source. Totals may include coastal traffic."), " ",
      link(ports.source, { class: "ki-source" }, t("해양수산부", "Ministry of Oceans and Fisheries"))) : null,
    h("div", { class: "trade-subhead" }, h("h3", { text: t("한국발 해상 운송비용", "Ocean freight from Korea") }),
      freight ? dataTime(freight.month) : null),
    freight ? logisticsTable([t("도착 지역", "Destination"), t("원 / 40피트 컨테이너", "KRW / 40-ft container"), t("전월 대비", "MoM")],
      freight.rows.map((row) => [tradeLabel(row), fmt(row.krw, 0), pct(row.mom)]))
      : note(t("해상 운송비용 자료를 사용할 수 없습니다.", "Ocean freight cost data is unavailable.")),
    freight ? h("p", { class: "muted small" },
      t("40피트 일반화물 수출 컨테이너 평균 운송비용(할증료·수수료 포함)이며 실시간 견적이 아닙니다.",
        "Reported average for a standard 40-ft export container, including surcharges and fees. Not a live quote."), " ",
      link(freight.source, { class: "ki-source" }, t("관세청", "Korea Customs Service"))) : null);
}
