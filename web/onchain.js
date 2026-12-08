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
  if (!onchain) return;
  const at = $("#onchainAt");
  at.replaceChildren(...[dataTime(onchain.at, "수집")].filter(Boolean));
  at.hidden = !onchain.at;
  renderCards(onchain);
  renderKorea(onchain.korea);
  renderUs(onchain.us);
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
