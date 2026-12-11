"use strict";
// 종목 한 장(stock.html?code=005930): 외국인 눈으로 본 국내 종목. 서버 /api/stock이 원화·달러 가격과 시총,
// PER·PBR·배당, 외국인 보유·한도·20거래일 수급, 최근 공시·실적일을 모아 준다. 1분마다 다시 받는다.

const CODE = (new URLSearchParams(location.search).get("code") || "").trim();
let ST = null, LIVE = false;

const won = (v) => (v == null ? "-" : language === "en" ? `₩${fmt(v, 0)}` : `${fmt(v, 0)}원`);
// 억 원 → '1,128조 3,318억' / '₩1,128.3tn'
function capText(eok, usdBn) {
  if (eok == null) return "-";
  if (language === "en") return `₩${fmt(eok / 10000, 1)}tn${usdBn != null ? ` ($${fmt(usdBn, 1)}bn)` : ""}`;
  const jo = Math.floor(eok / 10000), rest = Math.round(eok % 10000);
  return `${jo ? `${fmt(jo, 0)}조 ` : ""}${fmt(rest, 0)}억${usdBn != null ? ` ($${fmt(usdBn, 1)}bn)` : ""}`;
}
const times = (v) => (v == null ? "-" : t(`${fmt(v, 2)}배`, `${fmt(v, 2)}x`));
// 한 줄: 이름(아래 작은 설명) · 값. 휴대폰 폭에서도 이름이 잘리지 않게 설명은 이름 밑에
const row = (label, value, sub) => h("div", { class: "tr" }, h("span", { class: "nm col" }, h("b", { text: label }), sub ? h("small", { text: sub }) : null),
  cell("v", value));
const cell = (cls, text) => h("span", { class: cls, text });

function render() {
  const s = ST;
  document.title = `${language === "en" ? s.name_en || s.name : s.name} · worker's terminal`;
  $("#stName").textContent = language === "en" ? s.name_en || s.name : s.name;
  $("#stName").lang = language === "en" && !s.name_en ? "ko" : language;
  $("#stSub").textContent = [s.ticker, s.market].filter(Boolean).join(" · ");
  $("#stPrice").replaceChildren(
    h("b", { class: "num", text: won(s.price) }),
    s.price_usd != null ? h("span", { class: "muted", text: `$${fmt(s.price_usd, 2)}` }) : null,
    h("span", { class: `c ${tone(s.change_pct)}`, text: pct(s.change_pct) }));
  const sp = spark(s.spark);
  sp.classList.add("wide");
  $("#stDate").replaceChildren(...[dataTime(s.as_of)].filter(Boolean), sp);

  const range = s.low52 != null && s.high52 != null ? `${won(s.low52)} ~ ${won(s.high52)}` : "-";
  $("#stKey").replaceChildren(
    row(t("시가총액", "Market cap"), capText(s.cap, s.cap_usd_bn)),
    row(t("PER", "P/E (trailing)"), times(s.per), s.cns_per != null ? t(`추정 ${fmt(s.cns_per, 2)}배`, `Forward P/E ${fmt(s.cns_per, 2)}x (consensus)`) : ""),
    row(t("PBR", "P/B"), times(s.pbr), s.pbr != null && s.pbr < 1 ? t("장부가치보다 싸게 거래", "trades below book value") : ""),
    row(t("배당수익률", "Dividend yield"), s.div == null ? "-" : `${fmt(s.div, 2)}%`, s.dps != null ? t(`주당 ${fmt(s.dps, 0)}원`, `₩${fmt(s.dps, 0)} per share`) : ""),
    row(t("52주 범위", "52-week range"), range),
    ...(s.earnings ? [row(t("다음 실적 발표", "Next earnings"), when(s.earnings))] : []),
    ...(s.adr ? [row("ADR", `${s.adr.ticker}${s.overnight ? ` $${fmt(s.overnight.price, 2)} ${pct(s.overnight.change_pct)}` : ""}`,
      t("미국에 상장된 예탁증서", "US-listed depositary receipt"))] : []));

  $("#stFor").replaceChildren(
    row(t("외국인 보유", "Foreign ownership"), s.hold == null ? "-" : `${fmt(s.hold, 2)}%`,
      s.hold_chg20 == null ? "" : t(`20거래일 ${pp2(s.hold_chg20)}`, `${pp2(s.hold_chg20)} over 20 sessions`)),
    ...(s.limit_rate != null ? [row(t("외국인 한도 소진", "Foreign cap used"), `${fmt(s.limit_rate, 1)}%`,
      t("한도가 차면 외국인은 더 살 수 없습니다", "Foreigners can't buy more once the cap is full"))] : []),
    row(t("외국인 순매수(하루)", "Foreign net buy (1D)"), eok(s.net), s.flows?.length ? md(ymd8(s.flows[s.flows.length - 1].date)) : ""),
    row(t("외국인 순매수(5거래일)", "Foreign net buy (5D)"), eok(s.net5)));
  const flows = s.flows || [], max = Math.max(1, ...flows.map((f) => Math.abs(f.net)));
  // 가운데 선 위로 순매수, 아래로 순매도(초록 매수, 빨강 매도)
  const bar = (f) => h("span", { class: `bar ${tone(f.net)}`, style: `height:${Math.max(3, (Math.abs(f.net) / max) * 100)}%` });
  $("#stBars").replaceChildren(...flows.map((f) => h("span", { class: "bcol", title: `${md(ymd8(f.date))} ${eok(f.net)}` },
    h("span", { class: "btop" }, f.net > 0 ? bar(f) : null), h("span", { class: "bbot" }, f.net < 0 ? bar(f) : null))));
  $("#stBarsCap").textContent = t("최근 20거래일 외국인 순매수(위: 순매수 · 아래: 순매도)", "Foreign net buying, last 20 sessions (up: buy · down: sell)");
  const holdings = flows.filter((f) => Number.isFinite(f.hold));
  $("#stHoldHistory").replaceChildren(...(holdings.length >= 2 ? [
    h("h3", { text: t("외국인 보유 비율 추이", "Foreign ownership trend") }),
    h("p", { class: "muted small", text: `${ymd8(holdings[0].date)} ${fmt(holdings[0].hold, 2)}% → ${ymd8(holdings.at(-1).date)} ${fmt(holdings.at(-1).hold, 2)}%` }),
    spark(holdings.map((f) => f.hold)),
    h("p", { class: "muted small", text: t(`최근 20거래일 중 ${holdings.length}개 관측치 · 누락된 날짜는 제외합니다.`,
      `${holdings.length} observations in the last 20 sessions · missing dates are omitted.`) })
  ] : [h("p", { class: "muted small", text: t("보유 비율 추이를 표시할 자료가 부족합니다.", "Not enough ownership observations for a trend.") })]));

  renderRecent(s);

  // 위 '최근 변화'에 이미 보인 공시는 아래 목록에서 빼고(같은 공시가 두 번 나오지 않게) 그보다 이전 것만
  const above = new Set(recentFilings(s).map((x) => x.url));
  const fil = (s.filings || []).filter((x) => !above.has(x.url));
  $("#stFilT").textContent = above.size ? t("이전 공시", "Earlier filings") : t("최근 공시", "Recent filings");
  $("#stFil").closest("section").hidden = above.size > 0 && !fil.length;
  $("#stFil").replaceChildren(...(fil.length ? fil.slice(0, 10).map((x) => {
    const line = filingLine(x);
    return h("li", { class: "fi" }, h("div", { class: "fi-top" }, h("span", { class: "ci-tag", text: language === "en" ? x.kind_en : x.kind_ko }),
      h("span", { class: "fi-d", text: ymd8(x.date) })), link(x.url, { class: "fi-sum", lang: line.lang }, line.text));
  }) : [h("li", { class: "fi muted small", text: t("최근 큰 공시가 없거나 시가총액 상위 50종목 밖입니다. DART에서 볼 수 있습니다.",
    "No recent key filings, or the company is outside the top 50 we track. See DART for all filings.") })]));
  $("#stSrc").replaceChildren(`${t("출처")} `, link(s.naver, null, t("네이버 증권")), " · ",
    link(`https://dart.fss.or.kr/dsab007/main.do?textCrpNm=${encodeURIComponent(s.name)}`, null, t("DART 공시", "DART filings (Korean)")));
}

// 최근 변화: 이미 받은 자료(외국인 수급·보유, 최근 공시, 실적일)에서 가장 최근 관측치만 모아 한 줄 카드로.
// '지난 방문 이후'가 아니라 자료별 최신 값과 그 기준일이다. 공시는 결정·결과를 서버 이름표 그대로 적고 완료로 넘겨짚지 않는다.
const RECENT_DAYS = 14;
function recentFilings(s) {
  const ref = (s.as_of || "").slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(ref)) return [];
  const d = new Date(`${ref}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - RECENT_DAYS);
  const cut = d.toISOString().slice(0, 10).replace(/-/g, "");
  return (s.filings || []).filter((x) => (x.date || "") >= cut).slice(0, 3);
}
function renderRecent(s) {
  const flows = s.flows || [], last = flows.at(-1);
  const card = (label, value, sub, cls = "") => h("div", { class: "rc" }, h("span", { class: "rc-l", text: label }),
    h("b", { class: `rc-v num ${cls}`, text: value }), sub ? h("small", { class: "muted", text: sub }) : null);
  const cards = [
    card(t("외국인 순매수(하루)", "Foreign net buy (1D)"), eok(s.net),
      last ? t(`${ymd8(last.date)} 기준 · 5거래일 ${eok(s.net5)}`, `${ymd8(last.date)} · 5 sessions ${eok(s.net5)}`) : t("기준일 없음", "No reference date"), tone(s.net)),
    card(t("외국인 보유 비율", "Foreign ownership"), s.hold == null ? "-" : `${fmt(s.hold, 2)}%`,
      s.hold_chg20 == null ? t("20거래일 변화 자료 없음", "No 20-session change") : t(`20거래일 ${pp2(s.hold_chg20)}`, `${pp2(s.hold_chg20)} over 20 sessions`), tone(s.hold_chg20)),
    card(t("다음 실적 발표", "Next earnings"), s.earnings ? when(s.earnings) : t("확정 일정 없음", "Not scheduled"),
      s.earnings ? t("회사가 알린 일정", "Company-announced date") : t("확정된 날짜가 나오면 표시합니다", "Shown once a date is confirmed")),
  ];
  const fil = recentFilings(s);
  const filBox = h("div", { class: "rc rc-fil" }, h("span", { class: "rc-l", text: t(`최근 ${RECENT_DAYS}일 주요 공시`, `Key filings, last ${RECENT_DAYS} days`) }),
    fil.length ? h("ul", null, ...fil.map((x) => {
      const line = filingLine(x);
      return h("li", null, h("span", { class: "ci-tag", text: language === "en" ? x.kind_en : x.kind_ko }), h("span", { class: "fi-d", text: ymd8(x.date) }),
        link(x.url, { class: "rc-fl", lang: line.lang }, line.text));
    })) : h("small", { class: "muted", text: t("추적하는 주요 공시가 없습니다. 전체 공시는 DART에서 볼 수 있습니다.",
      "No tracked key filings. All filings are on DART (Korean).") }));
  $("#stRecent").replaceChildren(...cards, filBox);
  $("#stRecentT").textContent = t("최근 변화", "Recent changes");
  $("#stRecentNote").textContent = t("자료마다 가장 최근 관측치와 그 기준일입니다. 공시는 결정과 결과를 구분해 적습니다.",
    "Latest observation for each item, with its reference date. Filings distinguish decisions from completed results.");
}

// app.js에 있는 작은 도우미(이 쪽엔 app.js를 싣지 않는다)
const pp2 = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%p`);
const ymd8 = (s) => (s && /^\d{8}$/.test(s) ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : s || "");
const md = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");
function filingLine(x) {
  const sum = language === "en" ? x.summary_en : x.summary_ko;
  if (sum) return { text: sum, lang: language };
  return language === "en" ? { text: `${x.kind_en} filing · details in Korean on DART`, lang: "en" } : { text: x.title, lang: "ko" };
}
function when(e) {
  const [y, m, d] = e.date.split("-").map(Number);
  if (language === "en") {
    const date = new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
    return e.time_kst ? `${date} · ${t(e.time_kst)} KST` : date;
  }
  return `${m}/${d} ${e.time_kst || ""}`.trim();
}

let errorMsg = null;
function showError(msg) {
  errorMsg = msg;
  document.title = `${t("종목", "Stock")} · worker's terminal`;
  $("#stName").textContent = t(msg);
  $("#stamp").textContent = "";
}
// 공유: 종목 이름·가격·등락·기준 시각 한 줄 + 이 종목 주소
window.ptShareInfo = () => {
  if (!ST) return {};
  const name = language === "en" ? ST.name_en || ST.name : ST.name;
  const at = (ST.as_of || "").slice(0, 16).replace("T", " ");
  return { title: `${name} · worker's terminal`, url: shareUrl(`stock.html?code=${CODE}`, ""),
    text: `${name} (${CODE}) ${won(ST.price)} ${pct(ST.change_pct)}${at ? t(` · ${at} KST 기준`, ` · as of ${at} KST`) : ""}` };
};
// Ask AI 예시 질문: 지금 보는 종목(이름 + 코드: 서버 stock_lookup이 코드로 바로 찾는다)
window.ptAskSamples = () => {
  if (!ST) return [];
  const name = language === "en" ? ST.name_en || ST.name : ST.name;
  return [t(`${name}(${CODE}) 외국인 수급과 최근 공시를 요약해 줘`, `Summarize foreign investor flows and recent filings for ${name} (${CODE})`),
    t(`${name}(${CODE}) 밸류에이션은 업종 대비 어떤가요?`, `How is ${name} (${CODE}) valued versus its sector peers?`)];
};
// 관심(왓치리스트)에 바로 담기: 대시보드와 같은 저장 칸(pt.watch.v1 · 이 브라우저 · 10개까지)
const WATCH_KEY = "pt.watch.v1", WATCH_MAX = 10;
function watchList() {
  try { const v = JSON.parse(localStorage.getItem(WATCH_KEY) || "[]"); return Array.isArray(v) ? v : []; } catch (_) { return []; }
}
const watchBtn = h("button", { type: "button", class: "text-btn st-watch", disabled: true });
const watchMsg = h("small", { class: "muted st-watch-msg", role: "status" });
function paintWatch() {
  const on = watchList().some((w) => w.code === CODE);
  watchBtn.disabled = !ST;
  watchBtn.setAttribute("aria-pressed", String(on));
  watchBtn.replaceChildren(icon(on ? "check" : "plus"), on ? t("관심에 있음", "On watchlist") : t("관심에 추가", "Add to watchlist"));
  watchBtn.title = on ? t("누르면 관심에서 뺍니다", "Click to remove from your watchlist") : "";
}
watchBtn.addEventListener("click", () => {
  if (!ST) return;
  let list = watchList();
  if (list.some((w) => w.code === CODE)) {
    list = list.filter((w) => w.code !== CODE);
    watchMsg.textContent = t("관심에서 뺐습니다", "Removed from watchlist");
  } else if (list.length >= WATCH_MAX) {
    watchMsg.textContent = t(`관심은 ${WATCH_MAX}개까지입니다`, `Watchlist limit: ${WATCH_MAX}`);
    return;
  } else {
    list.push({ code: CODE, name: ST.name, ...(ST.name_en ? { name_en: ST.name_en } : {}), market: ST.market || "" });
    watchMsg.replaceChildren(t("관심에 넣었습니다 · ", "Added · "), h("a", { href: "./?view=watchlist", text: t("왓치리스트 보기", "View watchlist") }));
  }
  try { localStorage.setItem(WATCH_KEY, JSON.stringify(list)); } catch (_) { /* 이번 화면만 */ }
  paintWatch();
});
addEventListener("storage", (e) => { if (e.key === WATCH_KEY) paintWatch(); });  // 다른 탭에서 바꾸면
$(".page-head > div").append(h("div", { class: "st-actions" }, watchBtn,
  shareButton(() => window.ptShareInfo(), { label: "이 종목 공유", labelEn: "Share this stock", cls: "icon-btn sm st-share" }), watchMsg));
paintWatch();

let retryTimer = null, loadFails = 0;
async function load() {
  clearTimeout(retryTimer);
  if (!/^[0-9][0-9A-Z]{5}$/.test(CODE)) { showError("종목 코드가 없습니다."); return; }
  try {
    const r = await getJSON(`${API}api/stock?code=${encodeURIComponent(CODE)}`, { cache: "no-store" });
    if (r.ok) {
      const first = !LIVE;
      ST = r.data; LIVE = true; loadFails = 0; errorMsg = null;
      render();
      paintWatch();
      if (first) document.dispatchEvent(new Event("pt:ask-context"));
      const live = t("1분마다 갱신", "Updates every minute");
      $("#stamp").replaceChildren(stampText(ST.as_of), h("span", { class: "live", title: live, "aria-label": live }));
      return;
    }
    if (r.status === 400 || r.status === 404) { showError("종목을 찾지 못했습니다."); return; }
  } catch (_) { /* 잠깐 끊김 */ }
  if (!ST) showError("데이터를 불러오지 못했습니다.");
  retryTimer = setTimeout(load, ST ? 15000 : retryIn(loadFails++));
}

mountIcons();
document.addEventListener("pt:language", () => { paintWatch(); watchMsg.textContent = ""; if (ST) render(); else if (errorMsg) showError(errorMsg); });
load();
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(); }, 60000);
