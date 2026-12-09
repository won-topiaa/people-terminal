"use strict";

const pairs = [
  [{ code: "MU.O", name: "마이크론", name_en: "Micron" }, { code: "000660", name: "SK하이닉스", name_en: "SK hynix" }],
  [{ code: "NVDA.O", name: "엔비디아", name_en: "NVIDIA" }, { code: "005930", name: "삼성전자", name_en: "Samsung Electronics" }],
  [{ code: "TSLA.O", name: "테슬라", name_en: "Tesla" }, { code: "005380", name: "현대차", name_en: "Hyundai Motor" }]
];
const form = $("#btForm"), controls = $("#btControls"), statusLine = $("#btStatus");
const resultBox = $("#btResults"), output = $("#btOutput");
const explainer = $("#btExplainer"), explainerOpen = $("#btExplainerOpen");
let [us, kr] = pairs[0];
let result = null, message = "";

const pairName = (lead, follow) => `${nameOf(lead)} → ${nameOf(follow)}`;
const netLabel = () => t("전략 누적 수익률", "Strategy cumulative return");
const benchmarkLabel = () => t("매일 시가→종가", "Every session: open to close");
const messages = {
  loading: () => t("과거 시세를 불러와 계산 중입니다…", "Loading price history and running the backtest…"),
  noData: () => t("선택한 종목과 기간에 비교할 거래일이 부족합니다.", "Not enough matching sessions for this pair and period."),
  error: () => t("백테스트를 실행하지 못했습니다. 잠시 뒤 다시 시도해 주세요.", "Could not run the backtest. Try again shortly."),
  ready: () => t("백테스트 계산이 끝났습니다.", "Backtest complete.")
};

function renderSetup() {
  document.title = `${t("한미 주식 백테스트", "Korea–US stock backtest")} · worker's terminal`;
  for (const [id, stock] of [["btUs", us], ["btKr", kr]]) {
    $(`#${id}Picked`).replaceChildren(h("b", { text: nameOf(stock) }), h("small", { text: stock.code }));
  }
  for (const opt of $("#btDays").options) opt.textContent = t(`${opt.value}일`, `${opt.value} days`);
  $("#btDirection").options[0].textContent = t("상승", "Up");
  $("#btDirection").options[1].textContent = t("하락", "Down");
  for (const [i, button] of Array.from($("#btPresets").children).entries()) {
    button.textContent = pairName(...pairs[i]);
    button.setAttribute("aria-pressed", String(us.code === pairs[i][0].code && kr.code === pairs[i][1].code));
  }
}

function equityChart(curve) {
  const points = [{ strategy_pct: 0, benchmark_pct: 0 }, ...curve];
  const vals = points.flatMap((p) => [p.strategy_pct, p.benchmark_pct]);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const y = (v) => hi === lo ? 50 : 94 - (v - lo) / (hi - lo) * 88;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [key, value] of Object.entries({ viewBox: "0 0 1000 100", preserveAspectRatio: "none", "aria-hidden": "true", class: "bt-plot" })) {
    svg.setAttribute(key, value);
  }
  function line(values, cls) {
    const poly = document.createElementNS(svg.namespaceURI, "polyline");
    poly.setAttribute("class", cls);
    poly.setAttribute("points", values.map((v, i) => `${1 + i * 998 / (values.length - 1)},${y(v)}`).join(" "));
    poly.setAttribute("vector-effect", "non-scaling-stroke");
    svg.append(poly);
  }
  line([0, 0], "bt-zero-line");
  line(points.map((p) => p.benchmark_pct), "bt-benchmark-line");
  line(points.map((p) => p.strategy_pct), "bt-strategy-line");
  return h("figure", { class: "bt-chart" },
    h("figcaption", { class: "bt-legend" },
      h("span", { class: "bt-strategy-key", text: netLabel() }),
      h("span", { class: "bt-benchmark-key", text: benchmarkLabel() })),
    h("div", { class: "bt-graph" },
      h("div", { class: "bt-scale muted small", "aria-hidden": "true" },
        h("span", { text: `${fmt(hi, 1)}%` }), h("span", { text: hi === lo ? "" : `${fmt(lo, 1)}%` })), svg),
    h("div", { class: "bt-dates muted small" }, curve[0].date, h("span", { text: curve.at(-1).date })));
}

function metric(label, value, cls) {
  return h("div", { class: "oc-card" }, h("span", { class: "muted small", text: label }), h("b", { class: cls, text: value }));
}

function tradeTable(trades) {
  const title = t("최근 체결 가정", "Most recent simulated trades");
  const columns = [t("한국 거래일", "KR session"), t("미국 신호일", "US signal date"),
    t("미국 등락률", "US move"), t("한국 순수익률", "KR net return")];
  return h("div", null, h("h3", { text: title }),
    h("div", { class: "oc-wrap", tabindex: "0", role: "region", "aria-label": title },
      h("table", { class: "etf-t bt-trades" },
        h("thead", null, h("tr", null, ...columns.map((text) => h("th", { scope: "col", text })))),
        h("tbody", null, ...trades.map((r) => h("tr", null,
          h("td", { text: r.date }), h("td", { text: r.us_date }),
          h("td", { class: tone(r.signal_pct), text: pct(r.signal_pct) }),
          h("td", { class: tone(r.return_pct), text: pct(r.return_pct) })))))));
}

function periodResults(r) {
  const rows = r.annual || [];
  const holdout = r.holdout;
  if (!rows.length) return null;
  const periodRow = (item) => h("li", null, h("b", { text: `${item.from} – ${item.to}` }),
    ` · ${t("전략", "Strategy")} ${pct(item.return_pct)} · ${t("매일 거래", "Every session")} ${pct(item.benchmark_pct)} · ${t("거래", "Trades")} ${fmt(item.trades, 0)}`);
  return h("div", null, h("h3", { text: t("연도별 성과", "Annual performance") }),
    h("ul", null, ...rows.map(periodRow)),
    ...(holdout ? [h("h3", { text: t("시간순 구간 비교", "Chronological split") }),
      h("p", { class: "muted small", text: t("앞 70% · 설정 구간", "First 70% · development period") }),
      h("ul", null, periodRow(r.training)),
      h("p", { class: "muted small", text: t("뒤 30% · 검증 구간", "Final 30% · evaluation period") }),
      h("ul", null, periodRow(holdout)),
      h("p", { class: "muted small", text: t("동일 설정을 사후에 나눈 결과입니다. 검증 구간을 보고 설정을 고르거나 반복 변경했다면 독립적인 표본 외 검증이 아닙니다.",
        "This is a retrospective split using the same settings. It is not independent out-of-sample validation if settings were chosen or repeatedly changed after viewing the evaluation period.") })] : []));
}

function renderResult() {
  statusLine.hidden = !message;
  statusLine.textContent = messages[message]?.() || "";
  resultBox.hidden = !result;
  if (!result) {
    output.replaceChildren();
    return;
  }
  const r = result;
  output.replaceChildren(...[
    h("h3", { class: "bt-pair-title", text: pairName(us, kr) }),
    h("p", { class: "muted small", text: t(`한국 거래일 ${r.sessions}일 · 새 미국 신호 ${r.matched}일`,
      `${r.sessions} Korean sessions · ${r.matched} with a new US signal`) }),
    r.requested_from ? h("p", { class: "muted small", text: t(
      `요청 시작 ${r.requested_from} · 실제 한국 거래 자료 ${r.curve[0].date}부터 ${r.curve.at(-1).date}까지`,
      `Requested from ${r.requested_from} · observed Korean sessions ${r.curve[0].date} to ${r.curve.at(-1).date}`) }) : null,
    h("div", { class: "oc-cards" },
      metric(netLabel(), pct(r.return_pct), tone(r.return_pct)),
      metric(benchmarkLabel(), pct(r.benchmark_pct), tone(r.benchmark_pct)),
      metric(t("거래 횟수", "Trades"), fmt(r.trades, 0)),
      metric(t("승률", "Win rate"), r.win_pct == null ? "–" : `${fmt(r.win_pct, 1)}%`),
      metric(t("평균 거래 수익률", "Avg. trade return"), pct(r.avg_pct), tone(r.avg_pct)),
      metric(t("최대 낙폭 (종가 기준)", "Max drawdown (close)"), r.trades ? pct(r.drawdown_pct) : "–", tone(r.drawdown_pct))),
    r.trades < 20 ? h("p", { class: "bt-sample muted small", text: r.trades
      ? t("거래가 20회 미만입니다. 소수의 거래가 전체 성과를 크게 바꿀 수 있습니다.", "Fewer than 20 trades. A handful of trades can dominate the result.")
      : t("조건에 맞는 거래가 없습니다. 수익률은 현금 보유 기준입니다.", "No trades met the condition. The strategy stayed in cash.") }) : null,
    equityChart(r.curve),
    periodResults(r),
    r.recent.length ? tradeTable(r.recent) : null].filter(Boolean));
}

function clearResult() {
  result = null;
  message = "";
  renderResult();
}

function selectStocks(nextUs, nextKr) {
  us = nextUs;
  kr = nextKr;
  clearResult();
  renderSetup();
}

$("#btPresets").replaceChildren(...pairs.map((pair) => h("button", {
  type: "button", class: "text-btn", onclick: () => selectStocks(...pair)
})));
bindSearch($("#btUs"), $("#btUsList"), (stock) => selectStocks(stock, kr), null, "USA");
bindSearch($("#btKr"), $("#btKrList"), (stock) => selectStocks(us, stock), null, "KOR");
form.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.type === "search") event.preventDefault();
});
form.addEventListener("input", (event) => { if (event.target.type !== "search") clearResult(); });
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (controls.disabled) return;
  const query = new URLSearchParams({
    kr: kr.code, us: us.code, days: $("#btDays").value, direction: $("#btDirection").value,
    threshold_bps: Math.round($("#btThreshold").valueAsNumber * 100), cost_bps: Math.round($("#btCost").valueAsNumber * 100)
  });
  result = null;
  message = "loading";
  controls.disabled = true;
  renderResult();
  try {
    const r = await getJSON(`${API}api/backtest?${query}`, { cache: "no-store" }, 45000);
    if (r.status === 422) message = "noData";
    else if (!r.ok || !r.data?.curve?.length) message = "error";
    else {
      result = r.data;
      message = "ready";
    }
  } catch (_) {
    message = "error";
  } finally {
    controls.disabled = false;
    renderResult();
  }
});
document.addEventListener("pt:language", () => { renderSetup(); renderResult(); });
const openExplainer = () => { if (!explainer.open) explainer.showModal(); };
const closeExplainer = () => { if (explainer.open) explainer.close(); };
explainerOpen.addEventListener("click", openExplainer);
$("#btExplainerClose").addEventListener("click", closeExplainer);
$("#btExplainerDone").addEventListener("click", closeExplainer);
explainer.addEventListener("click", (event) => {
  if (event.target === explainer) closeExplainer();
});
explainer.addEventListener("close", () => {
  try { localStorage.setItem("pt.backtest.explainer.seen", "1"); } catch (_) {}
  explainerOpen.focus({ preventScroll: true });
});
renderSetup();
try {
  if (localStorage.getItem("pt.backtest.explainer.seen") !== "1") openExplainer();
} catch (_) {
  openExplainer();
}
