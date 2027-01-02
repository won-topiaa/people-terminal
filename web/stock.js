"use strict";
// 종목 한 장(stock.html?code=005930): 외국인 눈으로 본 국내 종목. 서버 /api/stock이 원화·달러 가격과 시총,
// PER·PBR·배당, 외국인 보유·한도·20거래일 수급, 최근 공시·실적일을 모아 준다. 1분마다 다시 받는다.

const CODE = (new URLSearchParams(location.search).get("code") || "").trim();
let ST = null, LIVE = false;

// 금액은 모두 common.js fxMoney()로: 고른 통화(KRW·USD·HKD·CNY)가 큰 글자, 다른 통화는 작게. 환율은 서버가 준 값(ST.fx·ST.fx_rates)과 그 기준 시각뿐
const won = (v) => fxMoney(v, "won").main;
const alt = (v, unit = "won", opts = {}) => fxMoney(v, unit, opts).alt;
// 두 금액의 보조 표기를 한 줄로('≈ $78.96 ~ $282.53'). 보조 표기가 없으면(한국어 원화 보기) null, 둘이 같으면('환율 미제공') 한 번만
const altPair = (a, b, sep) => { const x = alt(a), y = alt(b); return x && y && x !== y ? `${x}${sep}${y.replace(/^≈ /, "")}` : x || null; };
const times = (v) => (v == null ? "-" : t(`${fmt(v, 2)}배`, `${fmt(v, 2)}x`));
// 한 줄: 이름(아래 작은 설명) · 값. 휴대폰 폭에서도 이름이 잘리지 않게 설명은 이름 밑에
const row = (label, value, sub) => h("div", { class: "tr" }, h("span", { class: "nm col" }, h("b", { text: label }), sub ? h("small", { text: sub }) : null),
  value instanceof Node ? h("span", { class: "v" }, value) : cell("v", value));
// 값 + 그 아래 작은 다른 통화(≈ $…)
const moneyCell = (v, unit = "won", opts = {}) => (v == null ? "-" : moneyEl(v, unit, opts));
const cell = (cls, text) => h("span", { class: cls, text });

function render() {
  const s = ST;
  setFx(s.fx, s.fx_as_of, s.fx_rates);
  document.title = `${nameOf(s)} · worker's terminal`;
  $("#stName").textContent = nameOf(s);
  $("#stName").lang = langOf(s.name, s.name_en);
  $("#stSub").textContent = [s.ticker, s.market].filter(Boolean).join(" · ");
  $("#stPrice").replaceChildren(
    h("b", { class: "num", text: won(s.price) }),
    alt(s.price, "won", { always: true }) ? h("span", { class: "muted num", text: alt(s.price, "won", { always: true }).replace(/^≈ /, "") }) : null,
    h("span", { class: `c ${tone(s.change_pct)}`, text: pct(s.change_pct) }));
  const sp = spark(s.spark);
  sp.classList.add("wide");
  $("#stDate").replaceChildren(...[dataTime(s.as_of)].filter(Boolean), sp);

  const range = s.low52 != null && s.high52 != null ? h("span", { class: "money" }, h("span", { class: "money-main num", text: `${won(s.low52)} ~ ${won(s.high52)}` }),
    altPair(s.low52, s.high52, " ~ ") ? h("small", { class: "money-alt num", text: altPair(s.low52, s.high52, " ~ ") }) : null) : "-";
  $("#stKey").replaceChildren(
    row(t("시가총액", "Market cap"), moneyCell(s.cap, "eok", { always: true })),
    row(t("PER", "P/E (trailing)"), times(s.per), s.cns_per != null ? t(`추정 ${fmt(s.cns_per, 2)}배`, `Forward P/E ${fmt(s.cns_per, 2)}x (consensus)`) : ""),
    row(t("PBR", "P/B"), times(s.pbr), s.pbr != null && s.pbr < 1 ? t("장부가치보다 싸게 거래", "trades below book value") : ""),
    row(t("배당수익률", "Dividend yield"), s.div == null ? "-" : `${fmt(s.div, 2)}%`, s.dps != null ? t(`주당 ${won(s.dps)}`, `${won(s.dps)} per share`) : ""),
    row(t("52주 범위", "52-week range"), range),
    ...(s.earnings ? [row(t("다음 실적 발표", "Next earnings"), when(s.earnings))] : []),
    ...(s.adr ? [row("ADR", `${s.adr.ticker}${s.overnight ? ` $${fmt(s.overnight.price, 2)} ${pct(s.overnight.change_pct)}` : ""}`,
      t("미국에 상장된 예탁증서", "US-listed depositary receipt"))] : []));

  $("#stFor").replaceChildren(
    row(t("외국인 보유", "Foreign ownership"), s.hold == null ? "-" : `${fmt(s.hold, 2)}%`,
      s.hold_chg20 == null ? "" : t(`20거래일 ${pp2(s.hold_chg20)}`, `${pp2(s.hold_chg20)} over 20 sessions`)),
    ...(s.limit_rate != null ? [row(t("외국인 한도 소진", "Foreign cap used"), `${fmt(s.limit_rate, 1)}%`,
      t("한도가 차면 외국인은 더 살 수 없습니다", "Foreigners can't buy more once the cap is full"))] : []),
    row(t("외국인 순매수(하루)", "Foreign net buy (1D)"), moneyCell(s.net, "eok", { sign: true, cls: tone(s.net) }), s.flows?.length ? md(ymd8(s.flows[s.flows.length - 1].date)) : ""),
    row(t("외국인 순매수(5거래일)", "Foreign net buy (5D)"), moneyCell(s.net5, "eok", { sign: true, cls: tone(s.net5) })));
  const flows = s.flows || [], max = Math.max(1, ...flows.map((f) => Math.abs(f.net)));
  // 가운데 선 위로 순매수, 아래로 순매도(초록 매수, 빨강 매도)
  const bar = (f) => h("span", { class: `bar ${tone(f.net)}`, style: `height:${Math.max(3, (Math.abs(f.net) / max) * 100)}%` });
  $("#stBars").replaceChildren(...flows.map((f) => h("span", { class: "bcol", title: `${md(ymd8(f.date))} ${fxMoney(f.net, "eok", { sign: true }).main}` },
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
    return h("li", { class: "fi" }, h("div", { class: "fi-top" }, h("span", { class: "ci-tag", text: enOr(x.kind_ko, x.kind_en) }),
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
  const card = (label, value, sub, cls = "", extra = null) => h("div", { class: "rc" }, h("span", { class: "rc-l", text: label }),
    h("b", { class: `rc-v num ${cls}`, text: value }), extra ? h("small", { class: "money-alt num", text: extra }) : null, sub ? h("small", { class: "muted", text: sub }) : null);
  const net = (v) => fxMoney(v, "eok", { sign: true });
  const cards = [
    card(t("외국인 순매수(하루)", "Foreign net buy (1D)"), net(s.net).main,
      last ? t(`${ymd8(last.date)} 기준 · 5거래일 ${net(s.net5).main}`, `${ymd8(last.date)} · 5 sessions ${net(s.net5).main}`) : t("기준일 없음", "No reference date"), tone(s.net), net(s.net).alt),
    card(t("외국인 보유 비율", "Foreign ownership"), s.hold == null ? "-" : `${fmt(s.hold, 2)}%`,
      s.hold_chg20 == null ? t("20거래일 변화 자료 없음", "No 20-session change") : t(`20거래일 ${pp2(s.hold_chg20)}`, `${pp2(s.hold_chg20)} over 20 sessions`), tone(s.hold_chg20)),
    card(t("다음 실적 발표", "Next earnings"), s.earnings ? when(s.earnings) : t("확정 일정 없음", "Not scheduled"),
      s.earnings ? t("회사가 알린 일정", "Company-announced date") : t("확정된 날짜가 나오면 표시합니다", "Shown once a date is confirmed")),
  ];
  const fil = recentFilings(s);
  const filBox = h("div", { class: "rc rc-fil" }, h("span", { class: "rc-l", text: t(`최근 ${RECENT_DAYS}일 주요 공시`, `Key filings, last ${RECENT_DAYS} days`) }),
    fil.length ? h("ul", null, ...fil.map((x) => {
      const line = filingLine(x);
      return h("li", null, h("span", { class: "ci-tag", text: enOr(x.kind_ko, x.kind_en) }), h("span", { class: "fi-d", text: ymd8(x.date) }),
        link(x.url, { class: "rc-fl", lang: line.lang }, line.text));
    })) : h("small", { class: "muted", text: t("추적하는 주요 공시가 없습니다. 전체 공시는 DART에서 볼 수 있습니다.",
      "No tracked key filings. All filings are on DART (Korean).") }));
  $("#stRecent").replaceChildren(...cards, filBox);
  $("#stRecentT").textContent = t("최근 변화", "Recent changes");
  $("#stRecentNote").textContent = t("자료마다 가장 최근 관측치와 그 기준일입니다. 공시는 결정과 결과를 구분해 적습니다.",
    "Latest observation for each item, with its reference date. Filings distinguish decisions from completed results.");
}

// 증권사 목표주가: 국내 증권사(네이버에 공개된 리포트) + 미국 대표 증권사(언론 보도 제목). 현재가와 함께 한 막대에
let TG = null;
const TG_SHOW = 6;  // 증권사가 많으면 처음엔 6곳(휴대폰에서 칸이 너무 길지 않게)
async function loadTargets() {
  try {
    const r = await getJSON(`${API}api/stock/targets?code=${encodeURIComponent(CODE)}`, { cache: "no-store" }, 20000);
    if (r.ok && r.data) { TG = r.data; renderTargets(); }
  } catch (_) { /* 목표가 칸은 없이 */ }
}
function renderTargets() {
  const box = $("#stTargets");
  const all = TG ? [...(TG.kr || []), ...(TG.us || [])] : [];
  box.hidden = !TG || !ST || !all.length;
  if (box.hidden) return;
  $("#stTgtT").textContent = t("증권사 목표주가", "Analyst price targets");
  const price = ST.price, vals = all.map((x) => x.target);
  const avg = vals.reduce((a, b) => a + b, 0) / vals.length, hi = Math.max(...vals), lo = Math.min(...vals);
  const up = (v) => (price ? (v / price - 1) * 100 : null);
  const pct1 = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${fmt(v, 1)}%`);
  const name = (x) => (language !== "ko" ? x.broker_en || x.broker : x.broker);
  const opinion = (x) => (language !== "ko" ? x.opinion_en || x.opinion : x.opinion);
  const stat = (label, value, cls = "", sub = null) => h("div", null, h("dt", { text: label }), h("dd", { class: cls }, value, sub ? h("small", { class: "money-alt num", text: sub }) : null));
  // 막대: 최저~최고 목표가와 현재가를 모두 담는 범위
  const min = Math.min(lo, price || lo), max = Math.max(hi, price || hi), pad = (max - min) * 0.06 || max * 0.05;
  const pos = (v) => `${((v - (min - pad)) / (max - min + 2 * pad)) * 100}%`;
  const bar = h("div", { class: "tg-bar", role: "img", "aria-label": t(`목표가 ${won(lo)}~${won(hi)}, 평균 ${won(Math.round(avg))}, 현재가 ${won(price)}`,
    `Targets ${won(lo)}–${won(hi)}, average ${won(Math.round(avg))}, price ${won(price)}`) },
    h("span", { class: "tg-range", style: `left:${pos(lo)};width:calc(${pos(hi)} - ${pos(lo)})` }),
    ...all.map((x) => h("i", { class: `tg-dot ${x.region === "US" ? "tg-us" : "tg-kr"}`, style: `left:${pos(x.target)}`, title: `${name(x)} ${won(x.target)}` })),
    h("b", { class: "tg-avg", style: `left:${pos(avg)}` }, h("small", { text: t("평균", "Avg") })),
    price ? h("b", { class: "tg-now", style: `left:${pos(price)}` }, h("small", { text: t("현재가", "Price") })) : null);
  const row = (x) => {
    const d = up(x.target), sub = x.region === "US"
      ? (x.previous ? t(`이전 ${won(x.previous)}`, `from ${won(x.previous)}`) : "")
      : (x.price_then ? t(`작성일 주가 ${won(x.price_then)}`, `price then ${won(x.price_then)}`) : "");
    const src = x.region === "US"
      ? link(x.link, { title: language !== "ko" ? x.title_en || "Korean-language article" : x.title }, language !== "ko" ? x.source_en || "Article" : x.source)
      : link(x.url, { title: language !== "ko" ? "Korean-language report" : x.title }, t("리포트", "Report"));
    return h("li", null,
      h("span", { class: "tg-who" }, h("b", { text: name(x) }), opinion(x) ? h("span", { class: "ci-tag", text: opinion(x) }) : null),
      h("span", { class: "tg-val" }, h("b", { class: "num", text: won(x.target) }), d == null ? null : h("span", { class: `num ${tone(d)}`, text: pct1(d) }),
        alt(x.target) ? h("small", { class: "money-alt num", text: alt(x.target) }) : null),
      h("small", { class: "muted tg-meta" }, [x.date, sub].filter(Boolean).join(" · "), " · ", src));
  };
  const group = (region, list, title, empty) => h("div", { class: "tg-group" },
    h("h3", null, h("span", { class: `tg-flag ${region}`, text: region === "US" ? "US" : "KR" }), title, h("small", { class: "muted", text: ` ${list.length}` })),
    list.length ? h("ul", { class: "tg-list" }, list.map(row)) : h("p", { class: "muted small", text: empty }),
    list.length > TG_SHOW ? h("button", { type: "button", class: "text-btn tg-more", onclick: (e) => {
      e.currentTarget.parentElement.classList.add("open"); e.currentTarget.remove(); } }, t(`모두 보기 (${list.length})`, `Show all ${list.length}`)) : null);
  $("#stTgt").replaceChildren(
    h("dl", { class: "tg-stats" },
      stat(t("평균 목표가", "Average target"), won(Math.round(avg)), "", alt(Math.round(avg))),
      stat(t("현재가 대비", "vs. price"), pct1(up(avg)), tone(up(avg))),
      stat(t("최고 · 최저", "High · low"), `${won(hi)} · ${won(lo)}`, "", altPair(hi, lo, " · ")),
      stat(t("증권사", "Brokers"), t(`${all.length}곳`, `${all.length}`))),
    bar,
    h("p", { class: "tg-legend muted small" }, h("i", { class: "tg-dot tg-kr" }), t(" 한국 증권사 ", " Korean brokers "), h("i", { class: "tg-dot tg-us" }), t(" 미국 증권사", " US brokers")),
    h("div", { class: "tg-groups" },
      group("KR", TG.kr || [], t("한국 증권사", "Korean brokers"), t("최근 180일에 공개된 리포트가 없습니다.", "No public reports in the last 180 days.")),
      group("US", TG.us || [], t("미국 증권사", "US brokers"), t("최근 180일 언론 보도에서 확인된 목표가가 없습니다.", "No targets reported in the press in the last 180 days."))),
    h("p", { class: "pfoot", text: t("목표주가는 증권사의 의견이며 투자 권유가 아닙니다. 한국 증권사는 네이버 증권에 공개된 최근 리포트(증권사마다 1건, 삼성·KB·NH·한국투자처럼 리포트를 공개하지 않는 곳은 빠짐), 미국 증권사(골드만삭스·모건스탠리·JP모건·씨티·BofA·제프리스·번스타인)는 언론 보도 제목에 적힌 숫자입니다.",
      "Targets are broker opinions, not advice. Korean brokers: the latest public report per broker on Naver Finance (firms that don't publish publicly, such as Samsung, KB, NH and Korea Investment, are missing). US brokers (Goldman Sachs, Morgan Stanley, JPMorgan, Citi, BofA, Jefferies, Bernstein): figures quoted in Korean press headlines.") }));
}

// app.js에 있는 작은 도우미(이 쪽엔 app.js를 싣지 않는다)
const pp2 = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%p`);
const ymd8 = (s) => (s && /^\d{8}$/.test(s) ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : s || "");
const md = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");
function filingLine(x) {
  const sum = language !== "ko" ? x.summary_en : x.summary_ko;
  if (sum) return { text: sum, lang: dataLang() };
  return language !== "ko" ? { text: `${x.kind_en} filing · details in Korean on DART`, lang: "en" } : { text: x.title, lang: "ko" };
}
function when(e) {
  const [y, m, d] = e.date.split("-").map(Number);
  if (language !== "ko") {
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
  const name = nameOf(ST);
  const at = (ST.as_of || "").slice(0, 16).replace("T", " ");
  return { title: `${name} · worker's terminal`, url: shareUrl(`stock.html?code=${CODE}`, ""),
    text: `${name} (${CODE}) ${won(ST.price)} ${pct(ST.change_pct)}${at ? t(` · ${at} KST 기준`, ` · as of ${at} KST`) : ""}` };
};
// Ask AI 예시 질문: 지금 보는 종목(이름 + 코드: 서버 stock_lookup이 코드로 바로 찾는다)
window.ptAskSamples = () => {
  if (!ST) return [];
  const name = nameOf(ST);
  return [t(`${name}(${CODE}) 외국인 수급과 최근 공시를 요약해 줘`, `Summarize foreign investor flows and recent filings for ${name} (${CODE})`),
    t(`${name}(${CODE}) 밸류에이션은 업종 대비 어떤가요?`, `How is ${name} (${CODE}) valued versus its sector peers?`)];
};
// 관심(왓치리스트)에 바로 담기: 대시보드와 같은 저장 칸(common.js savedWatch · 이 브라우저 · 10개까지)
const watchList = savedWatch;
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
  const result = toggleSavedWatch({ code: CODE, name: ST.name, name_en: ST.name_en, market: ST.market || "" });
  watchToast(result, nameOf(ST));
  watchMsg.replaceChildren(...(result === "added" ? [h("a", { href: "./?view=watchlist", text: t("왓치리스트 보기", "View watchlist") })] : []));
  paintWatch();
});
addEventListener("storage", (e) => { if (e.key === WATCH_STORE) paintWatch(); });  // 다른 탭에서 바꾸면
// 이 종목의 외국인 수급 공유 카드(share-card.js). 토스 안에서는 그림을 내려받을 수 없어 두지 않는다
const cardBtn = TOSS ? null : h("button", { type: "button", class: "text-btn sc-make", disabled: true,
  onclick: () => ptShareCard.open(async () => ptShareCard.stock(ST)) });
function paintCardBtn() {
  if (!cardBtn) return;
  cardBtn.disabled = !ST;
  cardBtn.replaceChildren(icon("image"), t("공유 카드 만들기", "Create share card"));
}
$(".page-head > div").append(ccyToggle(), h("div", { class: "st-actions" }, watchBtn, cardBtn,
  shareButton(() => window.ptShareInfo(), { label: "이 종목 공유", labelEn: "Share this stock", cls: "icon-btn sm st-share" }), watchMsg));
paintWatch();
paintCardBtn();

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
      paintCardBtn();
      if (first) { document.dispatchEvent(new Event("pt:ask-context")); loadTargets(); } else renderTargets();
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
document.addEventListener("pt:language", () => { paintWatch(); paintCardBtn(); watchMsg.textContent = ""; if (ST) { render(); renderTargets(); } else if (errorMsg) showError(errorMsg); });
document.addEventListener("pt:ccy", () => { if (ST) { render(); renderTargets(); } });
load();
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(); }, 60000);
