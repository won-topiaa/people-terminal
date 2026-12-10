"use strict";

const REFRESH_MS = 60 * 1000;
let onchain = null, failed = false, timer = null;

const usd = (v) => {
  if (v == null) return "-";
  const a = Math.abs(v);
  const [n, unit] = a >= 1e9 ? [v / 1e9, "B"] : a >= 1e6 ? [v / 1e6, "M"] : a >= 1e3 ? [v / 1e3, "K"] : [v, ""];
  return `$${fmt(n, unit ? 1 : 2)}${unit}`;
};
const price = (v) => (v == null ? "-" : `$${fmt(v, v >= 1000 ? 1 : 2)}`);
const won = (v) => (v == null ? "-" : t(`${fmt(v, 0)}원`, `₩${fmt(v, 0)}`));
const signed = (v, d = 1) => (v == null ? "-" : `${v > 0 ? "+" : ""}${fmt(v, d)}%`);
const BIAS = {
  long: () => t("롱 쏠림", "Long tilt"),
  short: () => t("숏 쏠림", "Short tilt"),
  neutral: () => t("중립", "Neutral")
};
const biasTone = { long: "up", short: "down", neutral: "flat" };

function nameCell(row) {
  const name = h("b", { text: t(row.name, row.name_en) });
  const page = stockUrl(row.code);
  return h("td", null, page ? link(page, null, name) : name, h("small", { class: "muted", text: ` ${row.symbol}` }));
}

function fundingCell(row) {
  return h("td", null, h("span", { class: `oc-bias ${biasTone[row.bias] || "flat"}`, text: row.bias ? BIAS[row.bias]() : "-" }),
    h("small", { class: "muted", text: ` ${signed(row.funding_apr)}` }));
}

function table(headers, rows, cells) {
  return h("table", { class: "etf-t oc-t" },
    h("thead", null, h("tr", null, ...headers.map((text) => h("th", { scope: "col", text })))),
    h("tbody", null, ...rows.map((row) => h("tr", null, ...cells(row).map((cell, i) => {
      if (i) cell.dataset.label = headers[i];
      return cell;
    })))));
}

function sparkCell(row) {
  return h("td", { class: "oc-spark" }, spark(row.spark));
}

function renderKorea(rows) {
  const closed = rows.some((row) => row.krx_status && row.krx_status !== "OPEN");
  $("#onchainKoreaRows").replaceChildren(table(
    [t("종목", "Stock"), t("온체인 가격", "On-chain price"), closed ? t("국내 종가 대비", "Vs KRX close") : t("국내 현재가 대비", "Vs KRX price"),
      t("24시간", "24h"), t("미결제약정", "Open interest"), t("펀딩(연)·쏠림", "Funding (yr) · tilt"), t("48시간", "48h")],
    rows,
    (row) => [nameCell(row),
      h("td", null, h("div", { text: row.krw ? won(row.krw) : price(row.price) }),
        row.krw ? h("small", { class: "muted", text: price(row.price) }) : null),
      h("td", { class: tone(row.gap_pct), title: row.krx_close ? t(`국내 ${won(row.krx_close)}`, `KRX ${won(row.krx_close)}`) : "" ,
        text: row.gap_pct == null ? "-" : signed(row.gap_pct, 2) }),
      h("td", { class: tone(row.change_pct), text: signed(row.change_pct, 2) }),
      h("td", { text: usd(row.oi_usd) }),
      fundingCell(row),
      sparkCell(row)]));
}

function renderUs(rows) {
  $("#onchainUsRows").replaceChildren(table(
    [t("종목", "Stock"), t("온체인 가격", "On-chain price"), t("24시간", "24h"), t("미결제약정", "Open interest"),
      t("펀딩(연)·쏠림", "Funding (yr) · tilt"), t("48시간", "48h")],
    rows,
    (row) => [nameCell(row), h("td", { text: price(row.price) }),
      h("td", { class: tone(row.change_pct), text: signed(row.change_pct, 2) }),
      h("td", { text: usd(row.oi_usd) }), fundingCell(row), sparkCell(row)]));
}

function card(label, value, sub, cls = "") {
  return h("div", { class: "oc-card" }, h("span", { class: "muted small", text: label }),
    h("b", { class: cls, text: value }), sub ? h("small", { class: "muted", text: sub }) : null);
}

function renderCards(data) {
  const all = [...data.korea, ...data.us];
  const sum = (rows) => rows.reduce((total, row) => total + (row.oi_usd || 0), 0);
  const count = (kind) => all.filter((row) => row.bias === kind).length;
  const gaps = data.korea.filter((row) => row.gap_pct != null);
  const widest = gaps.sort((a, b) => Math.abs(b.gap_pct) - Math.abs(a.gap_pct))[0];
  $("#onchainCards").replaceChildren(...[
    card(t("한국 종목 미결제약정", "Korea open interest"), usd(sum(data.korea)), t(`${data.korea.length}개 시장`, `${data.korea.length} markets`)),
    card(t("미국 종목 미결제약정", "US open interest"), usd(sum(data.us)), t(`${data.us.length}개 시장`, `${data.us.length} markets`)),
    card(t("쏠림", "Tilt"), t(`롱 ${count("long")} · 숏 ${count("short")}`, `Long ${count("long")} · Short ${count("short")}`),
      t(`중립 ${count("neutral")}개`, `${count("neutral")} neutral`)),
    widest ? card(t("국내가 대비 가장 큰 차이", "Largest gap vs KRX"), signed(widest.gap_pct, 2),
      t(widest.name, widest.name_en), tone(widest.gap_pct)) : null].filter(Boolean));
}

function observationChart(entries, key) {
  const rows = entries.filter((row) => Number.isFinite(row.value) && Number.isFinite(Date.parse(row.at)));
  if (rows.length < 2) return null;
  const first = Date.parse(rows[0].at), last = Date.parse(rows.at(-1).at);
  if (first >= last) return null;
  const values = rows.map((row) => row.value), lo = Math.min(...values), hi = Math.max(...values);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 1000 100"); svg.setAttribute("class", "bt-plot");
  svg.setAttribute("role", "img"); svg.setAttribute("aria-label", key);
  const line = document.createElementNS(svg.namespaceURI, "polyline");
  line.setAttribute("points", rows.map((row) => `${(Date.parse(row.at) - first) * 1000 / (last - first)},${95 - (row.value - lo) / (hi - lo || 1) * 90}`).join(" "));
  line.setAttribute("fill", "none"); line.setAttribute("stroke", "#2386c8");
  line.setAttribute("vector-effect", "non-scaling-stroke"); svg.append(line);
  return svg;
}

function renderTrends(data) {
  const section = $("#onchainTrends"), body = $("#onchainTrendBody"), trends = data.trends;
  section.hidden = !trends;
  if (!trends) return;
  const labels = { BTC: "BTC", ETH: "ETH", "xyz:SKHX": t("SK하이닉스", "SK hynix"), "xyz:SMSN": t("삼성전자", "Samsung Electronics") };
  const colors = { BTC: "#d69117", ETH: "#8c78d8", "xyz:SKHX": "#2386c8", "xyz:SMSN": "#20a67e" };
  const points = trends.prices || [], keys = Object.keys(labels);
  const children = [];
  if (points.length >= 2 && points.every((point) => keys.every((key) => Number.isFinite(point.values?.[key])))) {
    const values = points.flatMap((point) => keys.map((key) => point.values[key]));
    const min = Math.min(0, ...values), max = Math.max(0, ...values), range = max - min || 1;
    const start = Date.parse(points[0].at), end = Date.parse(points.at(-1).at);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 1000 180"); svg.setAttribute("class", "bt-plot");
    svg.setAttribute("role", "img"); svg.setAttribute("aria-label", t("동일 시점 대비 가격 변화 그래프", "Price change from the same starting hour"));
    for (const key of keys) {
      const line = document.createElementNS(svg.namespaceURI, "polyline");
      line.setAttribute("points", points.map((point) => `${(Date.parse(point.at) - start) * 1000 / (end - start)},${170 - (point.values[key] - min) / range * 160}`).join(" "));
      line.setAttribute("fill", "none"); line.setAttribute("stroke", colors[key]); line.setAttribute("stroke-width", "2");
      line.setAttribute("vector-effect", "non-scaling-stroke"); svg.append(line);
    }
    children.push(h("p", { class: "muted small", text: t(`공통 시작 시각을 0%로 맞춘 1시간 종가 · 최대 48시간 · ${points.length}개 공통 시각. 누락 구간은 연결됩니다.`,
      `Hourly closes rebased to 0% at the same starting hour · up to 48 hours · ${points.length} shared times. Gaps are connected.`) }),
      h("p", { class: "muted small", text: `${signed(max, 1)} / ${signed(min, 1)}` }),
      h("div", { class: "oc-wrap" }, svg),
      h("div", { class: "oc-cards" }, ...keys.map((key) => h("div", { class: "oc-card" },
        h("span", { class: "muted small" }, h("span", { style: `color:${colors[key]}`, text: "● " }), labels[key]),
        h("b", { text: signed(points.at(-1).values[key], 2) })))),
      h("p", { class: "muted small", text: `${points[0].at} – ${points.at(-1).at} · UTC` }));
  } else children.push(h("p", { class: "muted small", text: t("동일 시각 가격 자료가 부족합니다.", "Not enough matching hourly prices.") }));
  const history = trends.market_history || [];
  for (const key of ["SKHX", "SMSN"]) {
    const entries = history.filter((row) => row.markets?.[key]);
    if (entries.length < 2) continue;
    const first = entries[0], last = entries.at(-1), a = first.markets[key], b = last.markets[key];
    children.push(h("p", { class: "muted small", text: t(
      `${labels[`xyz:${key}`]} · 미결제약정 ${usd(a.oi_usd)} → ${usd(b.oi_usd)} · 연환산 펀딩 ${signed(a.funding_apr)} → ${signed(b.funding_apr)}`,
      `${labels[`xyz:${key}`]} · Open interest ${usd(a.oi_usd)} → ${usd(b.oi_usd)} · Annualized funding ${signed(a.funding_apr)} → ${signed(b.funding_apr)}`) }));
    for (const [field, title, format] of [["oi_usd", t("미결제약정", "Open interest"), usd],
      ["funding_apr", t("연환산 펀딩", "Annualized funding"), signed]]) {
      const values = entries.map((row) => ({ at: row.at, value: row.markets[key][field] })).filter((row) => Number.isFinite(row.value));
      const chart = observationChart(values, `${labels[`xyz:${key}`]} · ${title}`);
      if (chart) {
        const first = values[0].value, last = values.at(-1).value;
        const change = field === "oi_usd"
          ? (first ? signed((last - first) / Math.abs(first) * 100) : t("계산 불가", "N/A"))
          : `${last - first > 0 ? "+" : ""}${fmt(last - first, 1)} ${t("퍼센트포인트", "percentage points")}`;
        children.push(h("div", { class: "oc-trend-chart" },
          h("p", { class: "muted small", text: `${title} · ${format(Math.min(...values.map((row) => row.value)))} – ${format(Math.max(...values.map((row) => row.value)))}` }),
          h("div", { class: "oc-trend-move" },
            h("span", { class: "muted small", text: t("첫 관측 → 최근 관측", "First → latest") }),
            h("b", { text: `${format(first)} → ${format(last)}` }),
            h("strong", { text: change })),
          chart));
      }
    }
  }
  children.push(h("p", { class: "muted small", text: history.length >= 2
    ? t(`포지션 지표는 xyz 시장의 서버 관측값 ${history.length}개 · ${history[0].at}부터 ${history.at(-1).at}까지. 누락 구간은 연결됩니다. 미결제약정 달러값은 가격에도 영향을 받습니다.`,
      `${history.length} server observations from xyz · ${history[0].at} to ${history.at(-1).at}. Gaps are connected. USD open interest also changes with price.`)
    : t("미결제약정·펀딩 변화를 수집 중입니다.", "Collecting open interest and funding observations.") }),
    h("p", { class: "muted small", text: t("동행은 인과관계나 매매 신호가 아닙니다. 가격은 각 시장의 달러 기준 무기한선물입니다.",
      "Co-movement does not establish causation or a trading signal. Prices are USD perpetual futures.") }));
  body.replaceChildren(...children);
}

function spilloverPct(summary) {
  if (!summary?.ready) return t("표본 부족", "Insufficient sample");
  return `${signed(summary.median_change_pct)} · ${fmt(summary.accounts, 0)}${t("개", "")}`;
}

function renderSpillover(data) {
  const section = $("#onchainSpillover");
  const spill = data.spillover;
  section.hidden = !spill;
  if (!spill) return;
  const sampled = spill.sampled_at ? dataTime(spill.sampled_at, "마지막 표본") : "";
  const at = $("#spilloverAt");
  at.replaceChildren(...(sampled ? [sampled] : []));
  at.hidden = !sampled;
  const status = spill.status === "ready"
    ? t(`BTC·ETH 15분 내 -3% 급락 기준 · 표본 간격 ${spill.interval_minutes}분 · 관측 지표`,
      `BTC/ETH -3% in 15 minutes · ${spill.interval_minutes}-minute samples · observational only`)
    : t("표본 수집 중입니다. 비교 가능한 급락 이벤트가 쌓이면 표시합니다.",
      "Collecting samples. Comparable shock events will appear here when available.");
  $("#spilloverStatus").textContent = status;
  const names = { BTC: "BTC", ETH: "ETH" };
  const cards = (spill.events || []).slice(0, 5).map((event) => {
    const when = new Date(event.at).toLocaleString(t("ko-KR", "en-US"), {
      timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit"
    });
    const drops = (event.drivers || []).map((coin) => `${names[coin] || coin} ${signed(event.moves_pct?.[coin])}`).join(" · ");
    const rows = event.status === "pending"
      ? [h("p", { class: "muted small", text: t("급락 뒤 30분 동안 계정 포지션을 관측 중입니다.", "Observing account positions for 30 minutes after the drop.") })]
      : event.status !== "complete"
        ? [h("p", { class: "muted small", text: t("전후 표본이 부족해 비교할 수 없습니다.", "Not enough before/after samples to compare.") })]
        : (event.results || []).map((result) => {
          const label = result.symbol === "xyz:SKHX" ? t("SK하이닉스", "SK hynix") : t("삼성전자", "Samsung Electronics");
          const a = result.crypto_long, b = result.no_crypto_long;
          if (!a?.ready || !b?.ready) {
            return h("div", { class: "spill-row" }, h("b", { text: label }),
              h("span", { class: "muted", text: t("집단별 표본 5개 미만 · 결과 비공개", "Fewer than 5 per cohort · suppressed") }));
          }
          return h("div", { class: "spill-row" },
            h("b", { text: label }),
            h("span", null, h("small", { class: "muted", text: t("BTC·ETH 롱 보유", "BTC/ETH long") }),
              h("strong", { class: tone(a.median_change_pct), text: spilloverPct(a) })),
            h("span", null, h("small", { class: "muted", text: t("롱 미보유", "No BTC/ETH long") }),
              h("strong", { class: tone(b.median_change_pct), text: spilloverPct(b) })));
        });
    return h("article", { class: "spill-event" },
      h("div", { class: "spill-head" }, h("b", { text: `${drops} · ${when}` }),
        h("small", { class: "muted", text: event.status === "complete"
          ? t("15분 누적", "15-minute move") : t("관측 중", "Observing") })),
      h("div", { class: "spill-rows" }, ...rows));
  });
  $("#spilloverEvents").replaceChildren(...(cards.length ? cards : [
    h("p", { class: "muted small", text: t("아직 비교 가능한 급락 이벤트가 없습니다.", "No comparable shock events yet.") })
  ]));
}

function renderOnchain() {
  document.title = `${t("온체인 주식", "Stocks on-chain")} · worker's terminal`;
  const status = $("#onchainStatus");
  status.hidden = !!onchain && !failed;
  status.textContent = failed && onchain
    ? t("최신 자료를 불러오지 못해 마지막 값을 보여 줍니다.", "Could not refresh. Showing the last loaded data.")
    : failed ? t("온체인 자료를 불러오지 못했습니다.", "Could not load on-chain data.") : t("불러오는 중", "Loading");
  if (failed && onchain) status.hidden = false;
  $("#onchainRetry").hidden = !failed;
  for (const id of ["#onchainSummary", "#onchainKorea", "#onchainUs"]) $(id).hidden = !onchain;
  $("#onchainSpillover").hidden = !onchain;
  if (!onchain) return;
  const at = $("#onchainAt");
  at.replaceChildren(...[dataTime(onchain.at, "수집")].filter(Boolean));
  at.hidden = !onchain.at;
  renderCards(onchain);
  renderTrends(onchain);
  renderKorea(onchain.korea);
  renderUs(onchain.us);
  renderSpillover(onchain);
}

async function loadOnchain() {
  clearTimeout(timer);
  try {
    const r = await getJSON(`${API}api/onchain`, { cache: "no-store" });
    if (!r.ok || !Array.isArray(r.data?.korea) || !Array.isArray(r.data?.us)) throw new Error(`HTTP ${r.status}`);
    onchain = r.data;
    failed = false;
  } catch (error) {
    console.warn("Could not load on-chain data:", error.message);
    failed = true;
  }
  renderOnchain();
  timer = setTimeout(loadOnchain, REFRESH_MS);
}

$("#onchainRetry").addEventListener("click", loadOnchain);
document.addEventListener("pt:language", renderOnchain);
renderOnchain();
loadOnchain();
