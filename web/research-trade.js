"use strict";

const tradeProduct = $("#tradeProduct");
const tradeDirection = $("#tradeDirection");
const tradeMapView = { x: 0, y: 0, w: 800 };
const tradeState = { flow: new URLSearchParams(location.search).get("flow") === "M" ? "M" : "X", partner: null, data: null };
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

function concentrationBar(label, value, tone) {
  const width = Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0;
  return h("div", { class: "trade-concentration-measure" },
    h("span", { class: "muted small", text: label }),
    h("div", { class: "trade-concentration-track", "aria-hidden": "true" },
      h("span", { class: `trade-concentration-fill ${tone}`, style: `width:${width}%` })),
    h("b", { text: `${fmt(value, 1)}%` }));
}

function renderConcentration(data, productCode) {
  const body = $("#tradeConcentration");
  const series = data?.products?.[productCode]?.flows?.X?.concentration;
  if (!Array.isArray(series) || series.length !== 2 ||
      series.some((row) => !Number.isFinite(row.top1_share_pct) || !Number.isFinite(row.top3_share_pct))) {
    body.replaceChildren(note(t("교역 상대국 집중도 자료를 갱신 중입니다.", "Destination concentration is waiting for a refreshed Comtrade snapshot.")));
    return;
  }
  const [previous, latest] = [...series].sort((a, b) => a.year - b.year);
  const delta = (key) => latest[key] - previous[key];
  const changeText = (value) => `${value > 0 ? "+" : ""}${fmt(value, 1)}${t("%p", " pp")}`;
  const leaderRow = data.countries?.[latest.top1_code];
  const leader = leaderRow ? tradeLabel(leaderRow) : latest.top1_code;
  body.replaceChildren(
    h("p", { class: "muted small", text: t("수출 기준 · 선택한 HS 품목의 전 세계 교역 상대국 비중", "Exports · shares of worldwide trade partners for the selected HS product") }),
    h("div", { class: "trade-concentration-summary" },
      ...[["상위 1개국", latest.top1_share_pct, delta("top1_share_pct"), leader],
        ["상위 3개국", latest.top3_share_pct, delta("top3_share_pct"), ""]].map(([label, value, changeValue, detail]) =>
        h("div", { class: "trade-concentration-card" },
          h("span", { class: "muted small", text: t(label, label === "상위 1개국" ? "Top destination" : "Top 3 destinations") }),
          h("b", { text: `${fmt(value, 1)}%` }),
          h("small", { class: tone(changeValue), text: `${changeText(changeValue)} ${t("전년 대비", "vs prior year")}` }),
          detail ? h("small", { class: "muted", text: detail }) : null))),
    h("div", { class: "trade-concentration-years", role: "group",
      "aria-label": t("연도별 수출 상대국 점유율", "Export partner shares by year") },
      ...[previous, latest].map((row) => h("div", { class: "trade-concentration-year" },
        h("b", { class: "trade-concentration-year-label", text: row.year }),
        concentrationBar(t("상위 1개국", "Top destination"), row.top1_share_pct, "top-one"),
        concentrationBar(t("상위 3개국", "Top 3 destinations"), row.top3_share_pct, "top-three")))),
    note(t("상위 3개국 비중에는 상위 1개국이 포함됩니다. 점유율 변화는 %p이며, UN Comtrade 연간 자료입니다.",
      "Top 3 includes the top destination. Changes are percentage points (pp); UN Comtrade annual data.")),
    link(data.source, { class: "ki-source" }, t("출처: UN Comtrade", "Source: UN Comtrade")));
}

function renderTrade(data) {
  tradeState.data = data;
  $("#tradeControls").hidden = $("#tradePeriod").hidden = !data;
  tradeDirection.setAttribute("aria-label", t("교역 방향", "Trade direction"));
  const body = $("#tradeBody");
  if (!data) {
    body.replaceChildren(note(t("품목·국가별 수출입 자료를 사용할 수 없습니다.", "Product-by-partner trade data is unavailable.")));
    renderConcentration(null, null);
    return;
  }
  const productCode = Object.hasOwn(data.products, tradeProduct.value) ? tradeProduct.value : Object.keys(data.products)[0];
  tradeProduct.replaceChildren(...Object.entries(data.products).map(([code, product]) =>
    h("option", { value: code, text: `${tradeLabel(product)} · HS ${code}` })));
  tradeProduct.value = productCode;
  const flow = data.products[productCode].flows[tradeState.flow];
  renderConcentration(data, productCode);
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
    zoomableMap(flowMap(rows, data.countries, { flow: tradeState.flow, partner: tradeState.partner, onSelect: selectPartner, view: { ...tradeMapView } }), tradeMapView),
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
