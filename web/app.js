"use strict";
// worker's terminal 첫 화면. 서버(/api/terminal)가 있으면 1분마다 다시 받고, 없으면(정적 호스팅) data/terminal.json 한 장.
// 틀: PC = 위쪽 떠 있는 알약 막대 + 보드 머리줄(지수 칩) + 3열 블록 판, 휴대폰 = 한 줄로 쌓고 아래 탭.

const DAYS = ["일", "월", "화", "수", "목", "금", "토"];
let DATA = null, LIVE = false, heatMarket = null;

const pp = (v, d = 2) => (v == null ? "" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%p`);
function mon(ym) {
  if (!ym) return "";
  if (language === "ko") return `${Number(ym.slice(5, 7))}월`;
  return new Date(`${ym.slice(0, 7)}-01T00:00:00Z`).toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
}
const md = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");
const TEMP_TONE = { "극단적 공포": "sentiment-down", "공포": "sentiment-down", "중립": "flat", "탐욕": "sentiment-up", "극단적 탐욕": "sentiment-up" };
const APT_TONE = { extreme_fear: "sentiment-down", fear: "sentiment-down", neutral: "flat", greed: "sentiment-up", extreme_greed: "sentiment-up" };

// ---------- 기준일 규칙(common.js asOf). 같은 표의 최신 거래일보다 밀린 행·너무 오래된 값은 '지연'으로 단다.
// kr/us = 자료가 말하는 최신 거래일(코스피 기준 시각의 날짜 · 미국장 날짜), now = 서버 시각(기기 시계가 아니라)
function freshRef(d) {
  const k = (d.indices || []).find((q) => q.key === "KOSPI");
  const kr = k?.as_of ? k.as_of.slice(0, 10) : "";
  // kr1 = 그 전 한국 거래일(코스피 일별 날짜에서). 전 거래일 값이 정상인 자료(국고채 ECOS·외국인 보유 KRX)는 이것과 비교
  const kr1 = [...(k?.days || [])].reverse().find((x) => x < kr) || "";
  return { now: d.now, kr, kr1, us: d.us?.date || "" };
}
// 행 종류마다 '지연'으로 볼 나이(일). 장이 길게 쉬는 때(설·추석)도 일간 값이 지연으로 나오지 않을 만큼
const STALE_DAYS = { daily: 10, weekly: 16, monthly: 130 };
function rowAsOf(d, kind, extra = {}) {
  const r = freshRef(d);
  const behind = kind === "kr" ? r.kr : kind === "kr1" ? r.kr1 : kind === "us" ? r.us : "";
  return { now: r.now, behind, maxDays: STALE_DAYS[kind] || STALE_DAYS.daily, ...extra };
}

// ---------- 표 조각 (div 격자. 열 너비는 .tbl.q / .w / .kv / .s 가 정한다)
const cell = (cls, text) => h("span", { class: cls, text });
const band = (label, ...rest) => h("div", { class: "tr band" }, h("span", { text: t(label) }), ...rest.map((s) => h("span", { text: t(s) })));
function nameCell(name, sub, open) {
  return h("span", { class: "nm" }, open ? h("span", { class: "open-dot", title: t("거래 중") }) : null,
    h("b", { text: t(name) }), sub ? h("small", { text: t(sub) }) : null);
}

// ---------- 브리핑: 시장 온도 + 3줄
function panelTime(id, raw, label) {
  const el = dataTime(raw, label);
  $(id).replaceChildren(...(el ? [el] : []));
}
function briefChange(b) {
  const prev = b.previous, score = b.temperature?.score, at = stampText(prev?.at);
  if (!at || !Number.isFinite(prev.score) || !Number.isFinite(score)) return "";
  const delta = score - prev.score, points = Math.abs(delta);
  const move = delta > 0 ? t(`${points}점 상승`, `up ${points} ${points === 1 ? "point" : "points"}`)
    : delta < 0 ? t(`${points}점 하락`, `down ${points} ${points === 1 ? "point" : "points"}`) : t("변동 없음", "unchanged");
  return t(`시장 온도 ${move} · 직전 브리핑(${at}) 대비`, `Market temperature ${move} since the previous briefing (${at})`);
}
// 3줄: 영어 화면이면 서버의 영어 3줄(lines_en), 없으면(예전 저장 브리핑) 한국어 원문
const briefLines = (b) => (language !== "ko" && (b.lines_en || []).length ? { list: b.lines_en, lang: "en" } : { list: b.lines || [], lang: "ko" });
// 'AI 요약' 표시: 지금 보이는 3줄을 AI가 썼을 때만(영어 3줄이 규칙으로 만든 것이면 표시 안 함)
const briefAi = (b) => (briefLines(b).lang === "en" && language !== "ko" ? b.lines_en_by === "ai" : b.by === "ai");
function valueHighlights() {
  return [
    h("strong", { text: t("한국 시장을 3분 안에", "Korea's market in three minutes") }),
    h("b", { class: "free-badge", text: t("100% 무료 · 가입 없이 이용", "100% free · No sign-up") }),
    ...[t("달러 기준 한국 증시", "Korean stocks in USD"),
      t("외국인 투자자 수급", "Foreign investor flows"),
      t("한·영 시장 브리핑", "English market briefing")].map((text) => h("span", { text })),
  ];
}

// ---------- 대시보드 보기: 칸이 스무 개가 넘어 처음 온 사람은 어디부터 볼지 헤맨다 → 기본은 핵심 칸(.core)만.
// '모든 칸'을 고르면 이 브라우저에 기억한다. 핵심 밖 칸으로 바로 가면(#주소·왼쪽 메뉴·검색) 그때만 모든 칸을 편다.
// 폰·좁은 태블릿(819px 이하)은 탭으로 나뉘어 있어 그대로 다 보인다(style.css)
const DASH_VIEW = "pt.dashView";
let dashAll = (() => { try { return localStorage.getItem(DASH_VIEW) === "all"; } catch (_) { return false; } })();
function setDashView(all, remember) {
  dashAll = all;
  document.documentElement.classList.toggle("dash-core", !all && !TOSS);
  if (remember) try { localStorage.setItem(DASH_VIEW, all ? "all" : "core"); } catch (_) { /* 저장 못 해도 이번 화면은 바뀐다 */ }
  for (const b of document.querySelectorAll(".dash-view button")) b.setAttribute("aria-selected", String((b.dataset.dv === "all") === all));
  for (const s of document.querySelectorAll(".dash-view small")) s.hidden = all;
}
setDashView(dashAll, false);
const allPanelsText = () => { const n = document.querySelectorAll("#board .panel:not([hidden])").length; return t(`모든 칸(${n})`, `All panels (${n})`); };
function dashViewControl() {
  const btn = (key, text) => h("button", { type: "button", role: "tab", "data-dv": key, "aria-selected": String((key === "all") === dashAll),
    onclick: () => setDashView(key === "all", true) }, text);
  return h("div", { class: "dash-view" },
    h("small", { hidden: dashAll, text: t("처음이라면 핵심 칸부터 보세요", "New here? Start with the essentials") }),
    h("div", { class: "seg", role: "tablist", "aria-label": t("대시보드 보기", "Dashboard view") },
      btn("core", t("핵심만", "Essentials")), btn("all", allPanelsText())));
}
// 자료가 늦게 와서 칸이 나중에 켜져도(관심·교역 지도 등) 칸 수를 맞춘다
new MutationObserver(() => { const b = $('.dash-view button[data-dv="all"]'); if (b) b.textContent = allPanelsText(); })
  .observe($("#board"), { subtree: true, attributes: true, attributeFilter: ["hidden"] });

let briefBasisOpen = false, kiHistoryOpen = false;
function briefBasis(b) {
  const basis = b.basis;
  const contents = [];
  if (!basis) {
    contents.push(h("p", { text: t("이전 브리핑의 입력 자료는 저장되지 않았습니다. 다음 브리핑부터 표시됩니다.",
      "Inputs were not saved for this older briefing. They will appear with the next briefing.") }));
  } else {
    const quotesAt = stampText(basis.quotes_at), newsAt = stampText(basis.news_at);
    const q = basis.kospi || {}, flow = basis.flow || {}, qAt = stampText(q.as_of);
    contents.push(h("p", { text: t("아래는 브리핑 작성 당시의 일부 입력 자료입니다. 입력된 기사가 각 문장의 원인을 입증하지는 않습니다.",
      "These are selected inputs captured for this briefing. Headline inputs do not establish the cause of each statement.") }));
    if (quotesAt) contents.push(h("p", { text: t(`시세·수급 수집: ${quotesAt}`, `Quotes and flows fetched: ${quotesAt}`) }));
    if (q.change_pct != null) contents.push(h("p", null,
      link("https://m.stock.naver.com/domestic/index/KOSPI/total", null, t("코스피", "KOSPI")), ` ${pct(q.change_pct)}${qAt ? ` · ${qAt}` : ""}`));
    if (flow.foreign != null || flow.institution != null) contents.push(h("p", null,
      t("코스피 수급", "KOSPI flows"), flow.date ? ` · ${flow.date}` : "",
      flow.foreign != null ? ` · ${t("외국인", "Foreign")} ${eok(flow.foreign)}` : "",
      flow.institution != null ? ` · ${t("기관", "Institutional")} ${eok(flow.institution)}` : ""));
    if (newsAt) contents.push(h("p", { text: t(`뉴스 수집: ${newsAt}`, `News fetched: ${newsAt}`) }));
    if (basis.headlines?.length) contents.push(
      h("p", { text: t("입력된 뉴스 제목 (원문)", "Input headlines (Korean-language articles; titles machine-translated)") }),
      h("ul", null, basis.headlines.map((it) => {
        const source = language !== "ko" ? it.source_en : it.source;
        return h("li", null, articleLink(it), source ? ` · ${source}` : "",
          stampText(it.published) ? ` · ${stampText(it.published)}` : "");
      })));
  }
  return h("div", { class: "brief-context" },
    h("p", { text: t("브리핑은 작성 당시 자료 기준입니다. 현재 시세·수급과 다를 수 있습니다.",
      "Briefing uses data from when it was written; current quotes and flows may differ.") }),
    h("details", { class: "brief-basis", open: briefBasisOpen },
      h("summary", { text: t("브리핑 근거·시점", "Briefing inputs & timing"),
        onclick: (event) => { briefBasisOpen = !event.currentTarget.parentElement.open; } }), ...contents));
}
function renderMacroNote(d) {
  const box = $("#macroNote");
  if (box) box.replaceChildren(...[macroNote(d)].filter(Boolean));
}
function renderBrief(d) {
  const b = d.briefing, temp = b.temperature || {};
  $("#boardTitle").textContent = t(d.mode_label);
  $("#boardTitle").title = [t(d.mode_sub), b.at ? t(`${hm(b.at)} 작성`, `Written at ${hm(b.at)} KST`) : ""].filter(Boolean).join(" · ");
  const urgent = /^긴급/.test(b.reason || "");  // 주말 새 소식으로 다시 쓴 건 긴급이 아니다
  $("#urgent").hidden = !urgent;
  if (urgent) $("#urgent").textContent = language === "ko" ? b.reason : b.reason_en || "Alert";
  $("#aiChip").hidden = !briefAi(b);
  // 점수가 아직 없으면 '-- /100' 대신 '업데이트 예정'(style.css .score[data-state])
  $("#tempScore").parentElement.dataset.state = temp.score == null ? "pending" : "ready";
  $("#tempScore").textContent = temp.score ?? pendingText();
  $("#tempBand").textContent = t(b.label || "-");
  $("#tempBand").className = `band-chip ${TEMP_TONE[b.label] || "flat"}`;
  panelTime("#briefDate", b.at, "작성");
  const change = briefChange(b);
  $("#briefChange").textContent = change;
  $("#briefChange").hidden = !change;
  $("#thermoMark").style.left = `${temp.score ?? 50}%`;
  const lines = briefLines(b);
  $("#lines").lang = lines.lang;
  $("#lines").replaceChildren(...lines.list.map((l) => h("li", { text: l })));
  $("#briefBasis").replaceChildren(briefBasis(b));
  $("#valueProp").replaceChildren(...valueHighlights());
  $(".source-language").hidden = !(language !== "ko" && lines.lang === "ko" && lines.list.length);  // 영어판이 없을 때만 'Briefing in Korean'
  $("#tempComps").replaceChildren(...(temp.components || []).map((c) => h("li", null,
    h("span", null, t(c.name), c.note ? h("small", { text: t(c.note) }) : null),
    h("span", { class: "muted", text: tv(c.value) }), h("b", { text: c.score }))));
  renderUS(d);
  renderWeek(d);
  const order = ["MORNING", "LIVE", "EVENING"], at = order.indexOf(d.mode);
  $("#line").classList.toggle("off", d.mode === "WEEKEND");  // 주말엔 하루 노선이 쉰다
  document.querySelectorAll("#line li").forEach((li, i) => { li.classList.toggle("on", i === at); li.classList.toggle("done", i < at); });
}

function koreaInsights(d) {
  const info = d.korea_insight || {}, ret = info.usd_return;
  const ex = (d.life || {}).semiconductor_exports;
  const history = info.foreign_flow || [], events = info.events || [];
  const block = (title, ...children) => h("section", { class: "ki-block" }, h("h3", { text: title }), ...children);
  const row = (label, value, change) => h("div", { class: "ki-row" }, h("span", { text: label }), h("b", { class: tone(change), text: value }));
  const note = (text) => h("p", { class: "ki-note", text });
  const blocks = [];
  blocks.push(block(t("달러 기준 코스피", "KOSPI in US dollars"),
    ret ? h("div", null, row(t("달러 기준", "USD return"), pct(ret.usd_pct), ret.usd_pct), row(t("원화 기준", "KRW return"), pct(ret.krw_pct), ret.krw_pct),
      note(`${ret.from} – ${ret.to} · ${t("동일 날짜 지수와 원/달러 일별 값 기준. 배당 제외, 장중 값은 잠정치.", "Matched daily index and USD/KRW observations. Price return excludes dividends; intraday data is provisional.")}`),
      link("https://m.stock.naver.com/domestic/index/KOSPI/total", { class: "ki-source" }, t("출처: 네이버 증권", "Source: Naver Finance")))
      : note(t("같은 날짜의 지수와 환율 기록이 부족합니다.", "Not enough matching index and exchange-rate observations."))));
  const entries = history.slice().reverse();
  const flowRow = (x) => h("div", null, row(x.date, netText(x.foreign), x.foreign),
    x.observed_at ? dataTime(x.observed_at, "수집") : null);
  blocks.push(block(t("외국인 코스피 수급 추이", "Foreign flows into KOSPI"),
    history.length ? h("div", null, flowRow(entries[0]),
      entries.length > 1 ? h("details", { class: "ki-history", open: kiHistoryOpen },
        h("summary", { text: t(`이전 기록 ${entries.length - 1}개 더 보기`, `Show ${entries.length - 1} earlier observations`),
          onclick: (event) => { kiHistoryOpen = !event.currentTarget.parentElement.open; } }),
        ...entries.slice(1).map(flowRow)) : null,
      note(t("서버가 수집한 날짜의 마지막 관측값입니다. 지난 날짜도 최종 마감값이 아닐 수 있습니다.",
        "Last observation collected for each date. Even past dates may not be final closing figures.")),
      link("https://m.stock.naver.com/domestic/index/KOSPI/total", { class: "ki-source" }, t("출처: 네이버 증권", "Source: Naver Finance")))
      : note(t("수급 기록을 모으는 중입니다.", "Collecting flow history."))));
  blocks.push(block(t("한국 반도체 수출", "Korean semiconductor exports"),
    ex ? h("div", null, row(t("수출금액지수 · 전년 대비", "Export value index · year over year"), pct(ex.change_pct), ex.change_pct),
      note(`${ex.as_of} · ${t("한국은행 ECOS · 수출액 자체가 아닌 지수", "Bank of Korea ECOS · index, not export value")}`),
      link(ex.url, { class: "ki-source" }, t("출처 보기", "Source")))
      : note(t("수출 지수 자료를 사용할 수 없습니다.", "Export index data is unavailable."))));
  blocks.push(block(t("한국 주요 일정", "Korea events to watch"),
    events.length ? h("div", null, ...events.slice(0, 3).map((e) => h("div", { class: "ki-event" },
      link(e.source, null, eventTitle(e)), language !== "ko" && /[가-힣]/.test(eventTitle(e)) ? " (Korean)" : null,
      h("small", { text: `${when(e)} · ${t("일정표 기준", "Calendar as of")} ${e.calendar_as_of || "—"}` }))),
      note(t("일정은 출처에서 다시 확인하세요.", "Check the source for updates.")))
      : note(t("등록된 한국 경제 일정이 없습니다.", "No Korean economic events are currently listed."))));
  return blocks;
}

function renderKorea(d) {
  const blocks = koreaInsights(d);
  $("#koreaT").textContent = t("한국 시장 핵심", "Korea market essentials");
  $("#koreaMoreT").textContent = t("한국 수출·일정", "Korea exports & events");
  $("#koreaBody").replaceChildren(...blocks.slice(0, 2));
  $("#koreaMoreBody").replaceChildren(...blocks.slice(2));
}

// 홈 '한국 교역 지도': 대표 품목(집적회로)의 수출·수입 핵심만. 누르면 리서치 산업 탭으로 간다
const TRADE_HOME = { flow: "X", data: null, asked: false };
const TRADE_HOME_HS = "8542";

function useTradeHome(data) {
  const trade = data?.trade;
  if (trade?.products?.[TRADE_HOME_HS]?.flows?.X && trade.products[TRADE_HOME_HS].flows.M) TRADE_HOME.data = trade;
}
async function loadTradeHome() {
  TRADE_HOME.asked = true;
  const kept = keptJSON("research");  // 리서치·발견에서 막 받아 둔 것이 있으면 먼저
  if (kept) { useTradeHome(kept); renderTradeHome(); }
  try {
    let r = await getJSON(`${API}api/research`, { cache: "no-store" });
    if (!API && r.status === 404) r = await getJSON("data/research.json", { cache: "no-store" });
    if (r.ok) { keepJSON("research", r.data); useTradeHome(r.data); }
  } catch (error) {
    console.warn("Could not load trade map:", error.message);
  }
  renderTradeHome();
  if (typeof DATA !== "undefined" && typeof renderMobile === "function") renderMobile(DATA);
}

function tradeHomeView(onFlow) {
  const data = TRADE_HOME.data;
  if (!data || typeof flowMap !== "function") return null;
  const product = data.products[TRADE_HOME_HS], flow = product.flows[TRADE_HOME.flow];
  const href = `research.html?tab=industry&flow=${TRADE_HOME.flow}`;
  const world = flow.world, yoy = change(world.usd, world.previous?.usd);
  const seg = h("div", { class: "seg trade-home-flow", role: "group", "aria-label": t("교역 방향", "Trade direction") },
    ...[["X", "수출", "Exports"], ["M", "수입", "Imports"]].map(([key, ko, en]) => h("button", {
      type: "button", "aria-pressed": String(key === TRADE_HOME.flow),
      onclick: () => { if (TRADE_HOME.flow !== key) { TRADE_HOME.flow = key; onFlow(); } }
    }, t(ko, en))));
  return h("div", { class: "trade-home" },
    h("div", { class: "trade-home-top" },
      h("span", { class: "muted small", text: t(`${tradeLabel(product)}(HS ${TRADE_HOME_HS}) · ${data.year}년`, `${tradeLabel(product)} (HS ${TRADE_HOME_HS}) · ${data.year}`) }), seg),
    h("a", { class: "trade-home-map", href, "aria-label": t("리서치에서 교역 지도 자세히 보기", "Open the full trade map in Research") },
      flowMap(flow.partners, data.countries, { flow: TRADE_HOME.flow, view: fitTradeMap(flow.partners, data.countries) })),
    h("a", { class: "trade-home-stats", href },
      h("div", { class: "trade-home-total" },
        h("small", { text: TRADE_HOME.flow === "X" ? t("전 세계 수출", "Exports to world") : t("전 세계 수입", "Imports from world") }),
        h("b", { text: money(world.usd) }),
        h("small", { class: yoy == null ? "muted" : tone(yoy), text: yoy == null ? "" : `${t("전년 대비", "YoY")} ${pct(yoy)}` })),
      h("ol", { class: "trade-home-top3" }, ...flow.partners.slice(0, 3).map((row) => h("li", null,
        h("span", { text: tradeLabel(data.countries[row.code]) }),
        h("b", { text: money(row.usd) }),
        h("small", { class: "muted", text: world.usd > 0 ? `${fmt(row.usd / world.usd * 100, 0)}%` : "" }))))),
    h("p", { class: "muted small", text: t("굵은 화살표일수록 교역금액이 큽니다. UN Comtrade 연간 자료.", "Thicker arrows mean higher trade value. UN Comtrade annual data.") }));
}

function renderTradeHome() {
  const view = tradeHomeView(renderTradeHome);
  $("#tradeHome").hidden = !view;
  $("#tradeHomeT").textContent = t("한국 교역 지도", "Korea trade map");
  $("#tradeHomeMore").href = `research.html?tab=industry&flow=${TRADE_HOME.flow}`;
  $("#tradeHomeBody").replaceChildren(...(view ? [view] : []));
}

// 주말 브리핑 안 '이번 주' 줄: 지난주 마지막 종가 → 이번 주 마지막 종가
function renderWeek(d) {
  const w = d.mode === "WEEKEND" && d.week, rows = (w && w.indices) || [];
  $("#weekBox").hidden = !rows.length;
  if (!rows.length) return;
  const first = (rows[0].daily || [])[0];
  $("#weekWhen").textContent = first ? `${md(first.date)}~${md(rows[0].to)}` : t(`${md(rows[0].to)}까지`, `Through ${md(rows[0].to)}`);
  $("#weekIdx").replaceChildren(...rows.map((q) => link(q.url, null, h("b", { text: t(q.name) }), h("span", { class: `c ${tone(q.change_pct)}`, text: pct(q.change_pct) }))));
}

// 브리핑 안 '미국장' 줄. 출근 모드는 3줄이 이미 미국장 이야기라 숨긴다. 주말엔 '이번 주' 줄이 대신한다.
function renderUS(d) {
  const us = d.us, off = !us || d.mode === "MORNING" || d.mode === "WEEKEND";
  $("#usBox").hidden = off;
  if (off) return;
  $("#usWhen").textContent = us.open ? t("거래 중") : t(`${md(us.date)} 마감`, `Close: ${md(us.date)}`);
  $("#usWhen").className = `chip ${us.open ? "accent" : ""}`;
  $("#usIdx").replaceChildren(...us.indices.map((q) => link(q.url, null, h("b", { text: t(q.name) }), h("span", { class: `c ${tone(q.change_pct)}`, text: pct(q.change_pct) }))));
  const L = us.leaders || {}, parts = [];
  if (L.n) parts.push(t(`대형주 ${L.n}개 중 ${L.up}개 상승`, `${L.up} of ${L.n} large caps rose`));
  const mover = (label, r) => (r ? [" · ", `${label} `, link(r.url, { class: tone(r.change_pct) }, `${nameOf(r)} ${pct(r.change_pct)}`)] : []);
  $("#usLine").replaceChildren(...parts, ...mover(t("강세", "Strongest"), L.best), ...mover(t("약세", "Weakest"), L.worst));
  $("#usLine").hidden = !parts.length;
}

// ---------- 공포탐욕지수: 기존(CNN) · 실질(S&P 500 · 나스닥 100)
function renderFG(d) {
  const f = (d.life || {}).fear_greed;
  $("#fg").hidden = !f;
  if (!f) return;
  if (/^https:\/\//.test(f.url || "")) $("#fg").href = f.url;
  panelTime("#fgWhen", f.as_of, "마감");
  const tile = (label, x) => h("div", { class: "fg-tile" },
    h("div", { class: "fg-l", text: t(label) }),
    h("div", { class: "fg-s" }, h("span", { class: "num", text: x.score }), h("span", { class: `band-chip sm ${TEMP_TONE[x.band] || "flat"}`, text: t(x.band) })),
    x.change == null ? null : h("div", { class: `c ${tone(x.change)}`, text: `${t("전일", "1D")} ${x.change > 0 ? "+" : ""}${x.change}` }),
    spark(x.spark));
  const [spx, ndx] = f.rfg;
  $("#fgGrid").replaceChildren(tile("기존 · CNN", f.cnn), tile("실질 · S&P 500", spx), tile("실질 · 나스닥 100", ndx));
  $("#fgFoot").textContent = f.cnn.stale_days > 0 ? t(`CNN 값은 ${md(f.cnn.fg_date)} 기준 · 자료: 실질 공포탐욕지수`, `CNN as of ${md(f.cnn.fg_date)} · Source: Real Fear & Greed Index`) : t("자료: CNN · 실질 공포탐욕지수");
}

// ---------- 반도체 공포탐욕지수: 미국(SOX)·국내(KODEX 반도체) 점수의 평균
function renderSemi(d) {
  const s = (d.life || {}).semi;
  $("#semi").hidden = !s;
  if (!s) return;
  panelTime("#semiWhen", s.as_of);
  $("#semiBig").replaceChildren(...[h("span", { class: "num", text: s.score }),
    h("span", { class: `band-chip sm ${TEMP_TONE[s.band] || "flat"}`, text: t(s.band) }),
    s.change == null ? null : h("span", { class: `c ${tone(s.change)}`, text: `${t("전일", "1D")} ${s.change > 0 ? "+" : ""}${s.change}` })].filter(Boolean));
  const sp = spark(s.spark);
  sp.classList.add("wide");
  $("#semiSpark").replaceChildren(sp);
  $("#semiTbl").replaceChildren(...s.markets.map((m) => h("div", { class: "tr" },
    link(m.url, { class: "nm" }, h("b", { text: t(m.name) })),
    cell("v", String(m.score)), cell(`c ${TEMP_TONE[m.band] || "flat"}`, t(m.band)))));
  const toneOf = (v) => (v < 45 ? "sentiment-down" : v <= 55 ? "flat" : "sentiment-up");
  $("#semiGroups").replaceChildren(...s.markets.map((m) => h("div", { class: "sg" },
    h("div", { class: "sg-h", text: t(m.key === "US" ? "미국 묶음" : "국내 묶음") }),
    ...m.groups.map((g) => h("div", { class: "sg-row", title: g.weight !== 1 ? `${t("무게", "Weight")} ${g.weight}` : null },
      h("span", { text: t(g.name) }),
      h("span", { class: "sg-bar" }, h("span", { class: toneOf(g.score), style: `width:${Math.max(2, g.score)}%` })),
      h("b", { text: g.score }))))));
  $("#semiComps").replaceChildren(...s.markets.flatMap((m) => [h("li", { class: "grp", text: t(m.name) }),
    ...m.groups.flatMap((g) => [h("li", { class: "sub", text: `${t(g.name)} ${g.score}${g.weight !== 1 ? ` (${t("무게", "weight")} ${g.weight})` : ""}` }),
      ...g.items.map((c) => h("li", null, h("span", { text: t(c.name) }), h("span", { class: "muted", text: tv(c.value) }), h("b", { text: c.score ?? "-" })))])]));
}

// ---------- 시장 현황: 지수 · 환율 · 금리·유가·코인을 묶음 표 하나로
const GLOSS = { ".VIX": "공포지수" };
// 영어 화면의 비트코인은 업비트 원화 대신 코인베이스 달러 시세(값·등락·추세·시각·링크를 통째로 바꾼다)
function localQuote(q) {
  return language !== "ko" && q.key === "btc" && q.usd?.value != null ? { ...q, ...q.usd, change_text: pct(q.usd.change_pct) } : q;
}
const macroOf = (d) => (d.macro || []).map(localQuote);
function quoteValue(q) {
  if (q.currency === "USD" && q.value != null) return `$${fmt(q.value, 0)}`;
  if (language !== "ko" && q.value != null && (q.key === "btc" || q.key === "usdkrw")) return `₩${fmt(q.value, q.key === "btc" ? 0 : 1)}`;
  return q.value_text;
}
function qrow(r) {
  const name = nameCell(r.name, r.sub, r.open);
  name.append(asOfTag(r.at, { label: "", required: true, ...(r.asOf || {}) }));
  const row = link(r.url, { class: "tr" }, name, cell("v", r.value),
    cell(`c ${r.tone}`, r.chg), spark(r.spark));
  if (r.id) { row.id = r.id; row.dataset.row = r.id; }
  return row;
}
// 표 행 id(노트·주소 #row-…로 바로 가는 곳). 서버 macro_note.AUTO의 row와 같아야 한다
const ROW_OF = { KOSPI: "row-kospi", KOSDAQ: "row-kosdaq", ".INX": "row-sp500", ".IXIC": "row-nasdaq", ".DJI": "row-dow", ".VIX": "row-vix",
  usdkrw: "row-usdkrw", usd: "row-usdkrw", jpy: "row-jpykrw", eur: "row-eurkrw", cny: "row-cnykrw", usd_broad: "row-usd-broad",
  us10y: "row-us10y", wti: "row-wti", btc: "row-btc", base: "row-rate-base", fed: "row-rate-us-policy", us10y2y: "row-rate-us-us10y2y",
  deposit: "row-rate-deposit", mortgage: "row-rate-mortgage" };
function renderMarket(d) {
  panelTime("#marketDate", d.updated?.quotes, "수집");
  // 지수는 장이 닫혔으면 '12/18 종가', 한국은 코스피 날짜·미국은 미국장 날짜보다 밀리면 지연
  const idx = d.indices.map((q) => ({ name: q.name, sub: GLOSS[q.key], open: q.status === "OPEN", url: q.url, at: q.as_of, id: ROW_OF[q.key],
    asOf: rowAsOf(d, q.key.startsWith(".") ? "us" : "kr", { close: q.status !== "OPEN" }),
    value: fmt(q.value), chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark }));
  const fx = ((d.life || {}).fx || []).map((q) => ({ name: q.name, url: q.url, at: q.as_of, id: ROW_OF[q.key], asOf: rowAsOf(d, "daily"),
    value: fmt(q.value, q.value < 300 ? 2 : 1), chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark }));
  const other = macroOf(d).filter((q) => q.key !== "usdkrw").map((q) => {
    const bond = q.key === "us10y";
    return { name: q.name, url: q.url, at: q.as_of, id: ROW_OF[q.key], asOf: rowAsOf(d, "daily"), value: quoteValue(q),
      chg: bond ? q.change_text : pct(q.change_pct), tone: bond ? tone(q.change) : tone(q.change_pct), spark: q.spark };
  });
  const broad = (d.life || {}).usd_broad;
  // 광의 달러지수는 연준이 주 1회(월요일) 지난주 값을 낸다: 1~2주 늦은 게 정상
  if (broad) fx.push({ name: broad.name, url: broad.url, at: broad.as_of, id: ROW_OF.usd_broad, asOf: rowAsOf(d, "weekly"),
    value: fmt(broad.value, 1), chg: pct(broad.change_pct), tone: tone(broad.change_pct), spark: broad.spark });
  $("#marketTbl").replaceChildren(
    h("div", { class: "tr head" }, h("span"), h("span", { text: t("현재가") }), h("span", { text: t("등락") }), h("span", { text: t("30일") })),
    band("지수"), ...idx.map(qrow),
    ...(fx.length ? [band("환율 · 달러 지수"), ...fx.map(qrow)] : []),
    band("금리·유가·코인"), ...other.map(qrow));
}

// ---------- 코스피 전망: 증권사(국내·미국 대표)가 밝힌 코스피 목표치·전망 밴드. 언론 보도 제목에서 AI가 뽑고 숫자를 제목과 맞춰 본 것
const HORIZON_EN = [[/(\d{4})\s*년\s*말/, "end-$1"], [/(\d{4})\s*년/, "$1"], [/(\d+)\s*개월/, "$1 months"], [/내년\s*상반기/, "1H next year"], [/내년\s*하반기/, "2H next year"],
  [/상반기/, "1H"], [/하반기/, "2H"], [/내년/, "next year"], [/연말/, "year-end"], [/올해/, "this year"]];
function horizonText(s) {
  if (!s || language === "ko") return s || "";
  for (const [rx, en] of HORIZON_EN) { const m = s.match(rx); if (m) return en.replace("$1", m[1] || ""); }
  return "";
}
function kospiTargetNodes(d) {
  const items = d.kospi_targets?.items || [], k = (d.indices || []).find((q) => q.key === "KOSPI");
  if (!items.length || !Number.isFinite(k?.value)) return null;
  const level = k.value, vals = items.map((x) => x.target).sort((a, b) => a - b), n = vals.length;
  const med = n % 2 ? vals[n >> 1] : (vals[n / 2 - 1] + vals[n / 2]) / 2, hi = vals[n - 1], lo = vals[0];
  const up = (v) => (v / level - 1) * 100, pct1 = (v) => `${v > 0 ? "+" : ""}${fmt(v, 1)}%`;
  const name = (x) => (language !== "ko" ? x.broker_en : x.broker);
  const min = Math.min(level, ...items.map((x) => x.low || x.target)), max = Math.max(level, hi), pad = (max - min) * 0.06 || max * 0.05;
  const pos = (v) => `${((v - (min - pad)) / (max - min + 2 * pad)) * 100}%`;
  const scen = { bull: ["강세 시나리오", "Bull case"], bear: ["약세 시나리오", "Bear case"] };
  const stat = (label, value, cls = "", sub = "") => h("div", null, h("dt", { text: label }), h("dd", { class: cls, text: value }, sub ? h("small", { class: "muted", text: sub }) : null));
  const row = (x) => h("li", null,
    h("span", { class: "tg-who" }, h("span", { class: `tg-flag ${x.region}`, text: x.region }), h("b", { text: name(x) }),
      scen[x.scenario] ? h("span", { class: "ci-tag", text: t(...scen[x.scenario]) }) : null),
    h("span", { class: "tg-val" }, h("b", { class: "num", text: x.low ? `${fmt(x.low, 0)}–${fmt(x.target, 0)}` : fmt(x.target, 0) }),
      h("span", { class: `num ${tone(up(x.target))}`, text: pct1(up(x.target)) })),
    h("small", { class: "muted tg-meta" }, [horizonText(x.horizon), x.date].filter(Boolean).join(" · "), " · ",
      link(x.link, { title: language !== "ko" ? x.title_en || "Korean-language article" : x.title }, language !== "ko" ? x.source_en || "Article" : x.source)));
  const kr = items.filter((x) => x.region === "KR"), us = items.filter((x) => x.region === "US");
  return [
    h("dl", { class: "tg-stats" },
      stat(t("목표치 중간값", "Median target"), fmt(med, 0)),
      stat(t("지금 코스피 대비", "vs. KOSPI now"), pct1(up(med)), tone(up(med))),
      stat(t("증권사", "Brokers"), t(`${n}곳`, `${n}`), "", t(` 한국 ${kr.length} · 미국 ${us.length}`, ` KR ${kr.length} · US ${us.length}`))),
    h("div", { class: "tg-bar", role: "img", "aria-label": t(`목표치 ${fmt(lo, 0)}~${fmt(hi, 0)}, 중간값 ${fmt(med, 0)}, 지금 ${fmt(level)}`,
      `Targets ${fmt(lo, 0)}–${fmt(hi, 0)}, median ${fmt(med, 0)}, now ${fmt(level)}`) },
      h("span", { class: "tg-range", style: `left:${pos(lo)};width:calc(${pos(hi)} - ${pos(lo)})` }),
      ...items.filter((x) => x.low).map((x) => h("span", { class: `tg-band ${x.region}`, style: `left:${pos(x.low)};width:calc(${pos(x.target)} - ${pos(x.low)})` })),
      ...items.map((x) => h("i", { class: `tg-dot ${x.region === "US" ? "tg-us" : "tg-kr"}`, style: `left:${pos(x.target)}`, title: `${name(x)} ${fmt(x.target, 0)}` })),
      h("b", { class: "tg-avg", style: `left:${pos(med)}` }, h("small", { text: t("중간값", "Median") })),
      h("b", { class: "tg-now", style: `left:${pos(level)}` }, h("small", { text: t(`지금 ${fmt(level, 0)}`, `Now ${fmt(level, 0)}`) }))),
    h("p", { class: "tg-legend muted small" }, h("i", { class: "tg-dot tg-kr" }), t(" 한국 증권사 ", " Korean brokers "), h("i", { class: "tg-dot tg-us" }), t(" 미국 증권사", " US brokers")),
    h("ul", { class: "tg-list" }, [...kr, ...us].map(row)),
    h("p", { class: "tg-note muted small", text: t(`증권사가 밝힌 코스피 목표치(밴드면 하단–상단)입니다. 최근 ${d.kospi_targets.days}일 언론 보도 제목에 적힌 숫자이며 전망일 뿐 투자 권유가 아닙니다.`,
      `KOSPI targets (or forecast ranges) published by brokers, as quoted in Korean press headlines over the last ${d.kospi_targets.days} days. Forecasts, not advice.`) })];
}
function renderKospiTargets(d) {
  const nodes = kospiTargetNodes(d);
  $("#kospiTgt").hidden = !nodes;
  if (!nodes) return;
  $("#kospiTgtT").textContent = t("코스피 전망", "KOSPI outlook");
  panelTime("#kospiTgtDate", d.kospi_targets.at, "정리");
  $("#kospiTgtBody").replaceChildren(...nodes);
}

// ---------- 보드 머리줄 지수 칩: 국내·미국 지수, 달러 환율, 비트코인. 누르면 시장 현황 칸으로
const TICKERS = [["indices", "KOSPI"], ["indices", "KOSDAQ"], ["indices", ".INX"], ["indices", ".IXIC"], ["macro", "usdkrw", "달러"], ["macro", "btc"]];
function renderTickers(d) {
  const chips = TICKERS.map(([from, key, label]) => {
    const q = (from === "macro" ? macroOf(d) : d[from] || []).find((x) => x.key === key);
    if (!q) return null;
    const v = from === "indices" ? fmt(q.value) : quoteValue(q);
    const asOf = stampText(q.as_of);
    return h("button", {type: "button", class: "tk", title: [`${t(q.name)} ${v || ""} ${pct(q.change_pct)}`.trim(),
      asOf && t(`${asOf} 기준`, `As of ${asOf}`)].filter(Boolean).join(" · "),
      onclick: () => !TOSS && matchMedia("(max-width: 640px)").matches && !document.documentElement.classList.contains("m-full")
        ? mGo("market") : pickPanel("market")},
      h("b", null, key === "usdkrw" ? t("원/달러", "USD/KRW") : t(label || q.name),
        from === "indices" && q.status === "OPEN" ? h("span", {class: "open-dot", role: "img", "aria-label": t("거래 중")}) : null),
      h("strong", {class: "tk-value", text: v}), h("span", {class: `c ${tone(q.change_pct)}`, text: pct(q.change_pct)}),
      spark(q.spark), asOfTag(q.as_of, { label: "", required: true, cls: "tk-asof",
        ...rowAsOf(d, from === "indices" ? (key.startsWith(".") ? "us" : "kr") : "daily", { close: from === "indices" && q.status !== "OPEN" }) }));
  }).filter(Boolean);
  $("#tickers").replaceChildren(...chips);
  if (!TOSS) {
    $("#deskStatus").textContent = chips.length ? "" : t("표시할 시세가 없습니다.", "No market quotes available.");
    const stamp = stampText(d.updated?.quotes || d.now);
    $("#deskStamp").textContent = [(!LIVE || d.stale) && t("저장된 자료", "Saved snapshot"), stamp && t(`${stamp} 갱신`, `Updated ${stamp}`)].filter(Boolean).join(" · ");
  }
}

// ---------- 대시보드 포트폴리오 카드: 내 포트폴리오를 만들었으면 그것을, 아니면 데모 계좌를 보인다(둘 다 서버가 계산한다).
// 내 거래 목록은 이 브라우저에만 있다(common.js myPortfolio). 데모 계좌는 2025-01-02에 한국·미국 대형주 10종목을 1만 달러어치씩 산
// 가상 계좌다(5분마다 다시 계산). 서버가 없거나(정적 호스팅) 못 받으면 바로가기 문구를 둔다
const DESK_SKEL = $("#deskDemo")?.cloneNode(true);  // 계산을 기다리는 동안의 빈 카드(index.html)
let DEMO = null, MINE = null, demoKey = null, demoFailed = false, demoTries = 0;
const demoArrow = (v) => (v > 0 ? "↗" : v < 0 ? "↘" : "→");
const demoUsd = (v) => `US$${fmt(Math.abs(v), v && Math.abs(v) < 100 ? 2 : 0)}`;  // 작은 계좌의 몇 달러짜리 변동이 US$0으로 보이지 않게
const demoMove = (label, m) => h("span", { class: "demo-move" }, h("b", { text: label }),
  h("span", { class: tone(m.change), text: `${demoArrow(m.change)} ${demoUsd(m.change)} (${fmt(Math.abs(m.change_pct), 1)}%)` }));
function renderDemo() {
  const card = $("#deskDemo");
  if (!card || demoKey == null) return;
  const name = MINE ? t("내 포트폴리오", "My portfolio") : t("데모 포트폴리오", "Demo portfolio");
  const count = MINE && new Set(MINE.lots.map((x) => x.code)).size, held = count === 1 ? "holding" : "holdings";
  card.href = MINE ? "portfolio.html?p=mine" : "portfolio.html";
  if (!DEMO && !demoFailed) {
    if (!card.classList.contains("demo-skel")) card.replaceChildren(...DESK_SKEL.cloneNode(true).childNodes);
    card.classList.add("demo-on", "demo-skel");
    card.setAttribute("aria-busy", "true");
    card.removeAttribute("title");
    card.querySelector(".demo-title").textContent = name;
    return;
  }
  card.classList.remove("demo-skel");
  card.removeAttribute("aria-busy");
  card.classList.toggle("demo-on", !!DEMO);
  if (!DEMO) {
    card.removeAttribute("title");
    card.replaceChildren(h("span", { class: "desk-symbol" }, icon("briefcase")), h("span", null, h("b", { text: name }),
      h("small", { text: MINE ? t(`${count}종목 · 지금은 평가액을 계산하지 못했습니다`, `${count} ${held} · value unavailable right now`)
        : t("한국·미국 종목으로 과거 수익률 비교", "Backtest a basket of Korean and US stocks") })), h("i", { "aria-hidden": "true", text: "→" }));
    return;
  }
  const top = DEMO.holdings.slice(0, 2), more = DEMO.holdings.length - top.length;
  const start = new Date(`${DEMO.start}T00:00:00`).toLocaleDateString(t("ko-KR", "en-US"), { year: "numeric", month: "short", day: "numeric" });
  card.title = DEMO.holdings.map((x) => `${nameOf(x)} ${fmt(x.weight_pct, 1)}%`).join(" · ");
  // 넓은 화면: 왼쪽에 이름·평가액·1일/3개월, 오른쪽에 추세선(카드 높이를 낮게). 폰은 위아래로(style.css)
  card.replaceChildren(
    h("span", { class: "demo-head" },
      h("span", { class: "demo-logos", "aria-hidden": "true" },
        top.map((x, i) => h("span", { class: "demo-logo", style: `background:${pfColor(x, i)}`, text: pfMark(x) })),
        more > 0 ? h("span", { class: "demo-more", text: `+${more}` }) : null),
      h("b", { class: "demo-title", text: name })),
    h("span", { class: "demo-value" }, h("strong", { text: demoUsd(DEMO.value) }),
      h("span", { class: tone(DEMO.return_pct), text: `${demoArrow(DEMO.return_pct)} ${fmt(Math.abs(DEMO.return_pct), 1)}%` })),
    // 산 지 3개월이 안 된 내 포트폴리오는 3개월 대신 산 뒤 전체 손익
    h("span", { class: "demo-moves" }, demoMove(t("1일", "1D"), DEMO.day),
      DEMO.m3 ? demoMove(t("3개월", "3M"), DEMO.m3) : demoMove(t("전체", "All"), { change: DEMO.gain, change_pct: DEMO.gain_pct })),
    spark(DEMO.curve),
    h("small", { class: "demo-note", text: MINE ? t(`${count}종목 · 이 브라우저에만 저장돼 있습니다`, `${count} ${held} · saved only in this browser`)
      : t(`${start}에 한국·미국 10종목을 1만 달러씩 샀다면`, `10 Korean & US stocks, US$10k each since ${start}`) }));
}
async function loadDemo() {
  const mine = myPortfolio(), body = mine && lotsBody(mine), key = mine ? `pf-card:${body}` : "demo";
  if (key !== demoKey) {  // 처음이거나 그사이 내 포트폴리오를 만들고 고치고 지웠다: 이 탭에서 막 계산해 둔 것, 없으면 빈 카드부터
    demoKey = key; MINE = mine; DEMO = keptJSON(key); demoFailed = false; demoTries = 0;
    renderDemo();
  }
  let r = null;
  try {
    r = mine ? await getJSON(`${API}api/portfolio/track?card=1`, { method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store", body }, 30000)
      : await getJSON(`${API}api/portfolio/demo`, { cache: "no-store" }, 20000);
  } catch (_) { /* 아래에서 바로가기로 */ }
  if (key !== demoKey) return;  // 받는 사이 바뀌었으면 새로 부른 쪽이 그린다
  if (r?.ok && r.data?.holdings?.length) { DEMO = r.data; keepJSON(key, r.data); }
  else if (!DEMO && r?.status === 429 && demoTries < 4) { setTimeout(loadDemo, retryIn(demoTries++)); return; }  // 계산이 몰렸다: 조금 뒤 다시
  demoFailed = !DEMO;
  renderDemo();
}

// ---------- 관심: 종목과 지표를 함께. 목록은 이 브라우저에만(localStorage). 종목 검색·시세는 서버가 있을 때만.
const WKEY = "pt.watch.v1", WMAX = 10;
// 관심에 넣을 수 있는 지표: [id, 이름, 묶음, 검색에 걸리는 말]. 값은 그때그때 DATA에서 꺼낸다(indView).
const IND = [
  ["KOSPI", "코스피", "지수", "kospi 국내 증시"], ["KOSDAQ", "코스닥", "지수", "kosdaq 국내 증시"],
  [".INX", "S&P 500", "지수", "s&p 미국 증시"], [".IXIC", "나스닥", "지수", "nasdaq 미국 증시"], [".DJI", "다우", "지수", "dow 미국 증시"],
  [".VIX", "VIX", "지수", "vix 공포 변동성"],
  ["usd", "달러 환율", "환율", "usd 원달러"], ["jpy", "엔 환율(100엔)", "환율", "jpy 엔화"], ["eur", "유로 환율", "환율", "eur 유로화"], ["cny", "위안 환율", "환율", "cny 위안화"],
  ["us10y", "미 국채 10년", "금리", "미국 금리 채권"], ["us10y2y", "미 국채 장단기 금리차 (10Y-2Y)", "금리", "미국 장단기 금리 역전 채권"],
  ["usd_broad", "미 연준 광의 달러지수", "환율", "미국 달러 지수 broad fred dtwexbgs"],
  ["base", "기준금리", "금리", "한국은행 금통위"], ["deposit", "예금 금리", "금리", "정기예금"],
  ["mortgage", "주담대 금리", "금리", "주택담보대출 대출"], ["credit", "신용대출 금리", "금리", "대출"], ["ktb3y", "국고채 3년", "금리", "채권"], ["ktb10y", "국고채 10년", "금리", "채권 장기"],
  ["krus10y", "한미 10년 금리차", "금리", "한국 미국 금리차 환율 원달러"],
  ["cpi", "소비자물가", "물가", "cpi 인플레이션"], ["living", "생활물가", "물가", "인플레이션"], ["core", "근원물가", "물가", "인플레이션"],
  ["fed", "미국 기준금리", "금리", "연준 fomc 미국 금리"], ["us2y", "미 국채 2년", "금리", "미국 금리 채권"],
  ["us_mortgage", "미국 30년 주담대", "금리", "미국 모기지 주택담보대출"],
  ["us_cpi", "미국 소비자물가", "물가", "미국 cpi 인플레이션"], ["us_core", "미국 근원물가", "물가", "미국 인플레이션"],
  ["wti", "유가(WTI)", "원자재", "기름 원유"], ["btc", "비트코인", "코인", "btc 암호화폐 가상자산"],
  ["fg_cnn", "공포탐욕지수(CNN)", "심리", "공포 탐욕 cnn"], ["fg_spx", "실질 공포탐욕 S&P 500", "심리", "공포 탐욕 실질"],
  ["fg_ndx", "실질 공포탐욕 나스닥 100", "심리", "공포 탐욕 실질"], ["semi", "반도체 공포탐욕지수", "심리", "공포 탐욕 반도체"],
  ["semi_us", "반도체 공포탐욕(미국)", "심리", "공포 탐욕 반도체 sox"], ["semi_kr", "반도체 공포탐욕(국내)", "심리", "공포 탐욕 반도체"],
  ["temp", "시장 온도", "심리", "온도 브리핑"], ["apt", "서울 아파트 공포탐욕", "심리", "공포 탐욕 아파트 부동산 집"],
].filter(([id]) => !(TOSS && id === "apt"));  // 토스는 부동산 앱 입점 제한이라 아파트 지표를 뺀다
const IND_BY = Object.fromEntries(IND.map(([id, name, group, alias]) => [id, { id, name, group, alias }]));
const IND_POPULAR = ["usd", "fg_cnn", "semi", "base", "btc", "us10y", "cpi", "apt"].filter((id) => IND_BY[id]);
const indItem = (id) => ({ kind: "ind", code: `ind:${id}`, name: IND_BY[id].name, market: `지표 · ${IND_BY[id].group}` });
const indicatorGroup = (w) => `${t("지표", "Indicator")} · ${t(IND_BY[w.code.slice(4)].group)}`;
function searchInd(q) {
  const s = q.trim().toLowerCase();
  if (!s) return [];
  return IND.filter(([id, name, group, alias]) => `${id} ${name} ${group} ${alias} ${englishCopy(name)} ${englishCopy(group)}`.toLowerCase().includes(s)).slice(0, 6).map(([id]) => indItem(id));
}
function indView(id, d) {
  const none = { value: "-", chg: "", tone: "flat", spark: null, url: null };
  if (!d) return none;
  const L = d.life || {};
  const q = d.indices.find((x) => x.key === id);
  if (q) return { value: fmt(q.value), chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark, url: q.url, at: q.as_of };
  const fxKey = { usd: "usdkrw", jpy: "jpy", eur: "eur", cny: "cny" }[id];
  if (fxKey) {
    const x = (L.fx || []).find((f) => f.key === fxKey);
    return x ? { value: `${fmt(x.value, x.value < 300 ? 2 : 1)}${t("원", " KRW")}`, chg: pct(x.change_pct), tone: tone(x.change_pct), spark: x.spark, url: x.url, at: x.as_of } : none;
  }
  if (id === "usd_broad") {
    const x = L.usd_broad;
    return x ? { value: fmt(x.value, 1), chg: pct(x.change_pct), tone: tone(x.change_pct), spark: x.spark, url: x.url, at: x.as_of } : none;
  }
  const m = macroOf(d).find((x) => x.key === id);
  if (m) return { value: quoteValue(m), chg: m.key === "us10y" ? m.change_text : pct(m.change_pct), tone: tone(m.key === "us10y" ? m.change : m.change_pct), spark: m.spark, url: m.url, at: m.as_of };
  const r = L.rates;
  if (id === "base") return r ? { value: `${r.base.value.toFixed(2)}%`, chg: r.next_mpc ? `${t("금통위", "BOK")} D-${r.next_mpc.d_day}` : "", tone: "flat", at: r.base.as_of } : none;
  const ri = r && r.items.find((x) => x.key === id);
  if (ri) { const dd = bondDd(id); return { value: rateText(ri, dd), chg: pp(ri.change, dd), tone: tone(ri.change), at: ri.as_of }; }
  const U = L.us_rates;
  if (id === "fed") return U?.policy ? { value: fedRange(U.policy), chg: "", tone: "flat", at: U.policy.as_of } : none;  // 범위가 길어 등락 칸까지 쓴다
  const ui = U && U.items.find((x) => x.key === id);
  if (ui) {
    const dd = id === "us2y" || id === "us10y2y" ? 3 : 2;
    return { value: `${ui.value.toFixed(dd)}${id === "us10y2y" ? "%p" : "%"}`, chg: pp(ui.change, dd), tone: tone(ui.change), at: ui.as_of };
  }
  const P = L.prices, UP = L.us_prices;
  const pi = (P && { cpi: P.cpi, living: P.items[0], core: P.items[1] }[id]) || (UP && { us_cpi: UP.cpi, us_core: UP.items[0] }[id]);
  if (pi) return { value: `${pi.value.toFixed(1)}%`, chg: pp(pi.change, 1), tone: tone(pi.change), spark: pi.spark, at: pi.as_of };
  const F = L.fear_greed, fi = F && { fg_cnn: F.cnn, fg_spx: F.rfg[0], fg_ndx: F.rfg[1] }[id];
  if (fi) return { value: String(fi.score), chg: fi.band, tone: TEMP_TONE[fi.band] || "flat", spark: fi.spark, url: F.url, at: id === "fg_cnn" ? fi.fg_date : F.as_of };
  const SM = L.semi, si = SM && { semi: SM, semi_us: SM.markets[0], semi_kr: SM.markets[1] }[id];
  if (si) return { value: String(si.score), chg: si.band, tone: TEMP_TONE[si.band] || "flat", spark: si.spark, url: si.url, at: si.date || si.as_of };
  if (id === "temp") { const b = d.briefing || {}, t = b.temperature || {}; return { value: t.score == null ? pendingText() : String(t.score), chg: b.label || "", tone: TEMP_TONE[b.label] || "flat", at: b.at }; }
  if (id === "apt" && L.house) { const s = L.house.seoul; return { value: String(Math.round(s.score)), chg: s.band, tone: APT_TONE[s.band_key] || "flat", url: L.house.url, at: L.house.month }; }
  return none;
}
// 종목이든 지표든 화면에 그릴 한 줄
function watchView(w) {
  if (w.kind === "ind") {
    const id = w.code.slice(4), v = indView(id, DATA);
    return { ...v, name: t(IND_BY[id].name), sub: indicatorGroup(w), chg: t(v.chg) };
  }
  const q = watchQuotes[w.code] || {};
  const value = language !== "ko" && q.nation === "KOR" && q.price != null ? `₩${fmt(q.price, 0)}` : q.price_text || "-";
  const name = language !== "ko" ? q.name_en || w.name_en || q.name || w.name : q.name || w.name;
  return { name, sub: t(w.market || ""), value, chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark, url: q.url, at: q.as_of };
}
function loadWatch() {
  try {
    const v = JSON.parse(localStorage.getItem(WKEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => x && typeof x.code === "string" && typeof x.name === "string"
      && (x.kind !== "ind" || IND_BY[x.code.slice(4)])).slice(0, WMAX) : [];
  } catch (_) { return []; }
}
function saveWatch() {
  try { localStorage.setItem(WKEY, JSON.stringify(WATCH)); return true; }
  catch (e) {
    console.warn("Could not save watchlist", e);
    note(t("브라우저에 저장하지 못했습니다. 새로고침하면 변경이 사라질 수 있습니다.",
      "Could not save in this browser. Changes may be lost on reload."));
    return false;
  }
}
let WATCH = loadWatch(), watchQuotes = {}, msgTimer = null, watchEditing = false, watchDragging = null, watchTouch = null;
const isWatched = (code) => WATCH.some((w) => w.code === code);

async function refreshWatch(auto = false) {
  // 지표는 서버 없이도 되니 관심 칸·검색창은 늘 보인다(종목 검색·시세만 서버가 있을 때)
  $("#watch").hidden = false;
  $("#topSearch").hidden = false;
  const stocks = WATCH.filter((w) => w.kind !== "ind");
  if (LIVE && stocks.length) {
    try {
      const r = await fetch(`${API}api/quotes?codes=${encodeURIComponent(stocks.map((w) => w.code).join(","))}`, { cache: "no-store" });
      if (r.ok) for (const q of await r.json()) watchQuotes[q.code] = q;
    } catch (_) { /* 다음 갱신 때 다시 */ }
  }
  renderWatch();
  if (watchOnly) return;
  if (typeof renderDisguise === "function") renderDisguise(DATA);
  if (typeof renderMobile === "function") renderMobile(DATA, auto);
}
// Ask AI 예시 질문: 왓치리스트 화면이면 담은 종목(이름·코드). 대시보드는 기본 질문
window.ptAskSamples = () => {
  const stocks = WATCH.filter((w) => w.kind !== "ind");
  if (!watchOnly || !stocks.length) return [];
  const names = stocks.map((w) => `${nameOf(w)} (${w.code})`).join(", ");
  return [t(`내 관심 종목(${names})의 오늘 움직임과 이유를 요약해 줘`, `Summarize today's moves for my watchlist (${names}) and what drove them`),
    t(`내 관심 종목(${names}) 중 외국인 수급이 가장 좋은 곳은?`, `Which of my watchlist stocks (${names}) has the strongest foreign investor flows?`)];
};
// 자주 찾는 지표 칩(아직 안 넣은 것만)
function indChips(onAdd) {
  return IND_POPULAR.filter((id) => !isWatched(`ind:${id}`)).slice(0, 6)
    .map((id) => h("button", { type: "button", class: "ind-chip", onclick: () => onAdd(indItem(id)) }, `+ ${t(IND_BY[id].name)}`));
}
function moveWatch(code, target) {
  const from = WATCH.findIndex((w) => w.code === code), to = WATCH.findIndex((w) => w.code === target);
  if (from < 0 || to < 0 || from === to) return;
  const focused = document.activeElement?.dataset.watchMove;
  WATCH.splice(to, 0, WATCH.splice(from, 1)[0]);
  const saved = saveWatch();
  renderWatch();
  if (saved) note(t("배치를 저장했습니다", "Layout saved"));
  const card = $(`#watchTbl [data-watch-code="${CSS.escape(code)}"]`);
  const control = focused && card?.querySelector(`[data-watch-move="${focused}"]`);
  (control && !control.disabled ? control : card)?.focus({ preventScroll: true });
  if (!watchOnly && typeof renderDisguise === "function") renderDisguise(DATA);
  if (!watchOnly && typeof renderMobile === "function") renderMobile(DATA);
}
function setWatchEditing(editing) {
  watchEditing = editing;
  renderWatch();
}
function clearWatchDrag() {
  watchDragging = null;
  document.querySelectorAll("#watchTbl .watch-card").forEach((el) => el.classList.remove("dragging", "drop-target"));
}
function bindWatchTouch() {
  const grid = $("#watchTbl");
  let frame = null, blockClickUntil = 0;
  const bounds = () => {
    const top = $(".ws-nav").getBoundingClientRect().bottom;
    const menu = $(".ws-links").getBoundingClientRect();
    return { top, bottom: menu.top > top && menu.top < innerHeight ? menu.top : innerHeight };
  };
  const finish = (drop = false) => {
    const touch = watchTouch;
    if (!touch) return;
    clearTimeout(touch.timer);
    cancelAnimationFrame(frame);
    frame = null;
    watchTouch = null;
    if (!touch.active) return;
    touch.preview.remove();
    clearWatchDrag();
    blockClickUntil = Date.now() + 500;
    if (drop && touch.target) moveWatch(touch.code, touch.target.dataset.watchCode);
    else renderWatch();
  };
  const track = () => {
    const touch = watchTouch;
    if (!touch?.active) return;
    touch.preview.style.transform = `translate3d(${touch.x - touch.dx}px, ${touch.y - touch.dy - 8}px, 0)`;
    const { top, bottom } = bounds();
    const hit = document.elementFromPoint(touch.x, Math.max(top + 1, Math.min(touch.y, bottom - 1)));
    const card = hit?.closest("#watchTbl .watch-card");
    const target = card && card.dataset.watchCode !== touch.code ? card : null;
    if (touch.target !== target) {
      touch.target?.classList.remove("drop-target");
      touch.target = target;
      target?.classList.add("drop-target");
    }
  };
  const scroll = () => {
    const touch = watchTouch;
    if (!touch?.active) return;
    const { top, bottom } = bounds();
    if (touch.y < top + 40) window.scrollBy(0, -8);
    else if (touch.y > bottom - 40) window.scrollBy(0, 8);
    track();
    frame = requestAnimationFrame(scroll);
  };
  grid.addEventListener("touchstart", (e) => {
    if (e.touches.length !== 1 || watchDragging) { finish(); return; }
    finish();
    blockClickUntil = 0;
    const card = e.target.closest(".watch-card");
    if (!card || (e.target.closest("button") && !e.target.closest(".watch-handle"))) return;
    const point = e.touches[0];
    const touch = watchTouch = { code: card.dataset.watchCode, id: point.identifier, card,
      x: point.clientX, y: point.clientY, startX: point.clientX, startY: point.clientY, active: false, target: null };
    touch.timer = setTimeout(() => {
      if (watchTouch !== touch || !card.isConnected) { finish(); return; }
      const box = card.getBoundingClientRect();
      touch.dx = touch.x - box.left;
      touch.dy = touch.y - box.top;
      touch.preview = card.cloneNode(true);
      touch.preview.classList.add("watch-drag-preview");
      touch.preview.removeAttribute("data-watch-code");
      touch.preview.setAttribute("aria-hidden", "true");
      touch.preview.inert = true;
      touch.preview.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
      touch.preview.style.width = `${box.width}px`;
      touch.preview.style.height = `${box.height}px`;
      document.body.append(touch.preview);
      touch.active = true;
      watchDragging = touch.code;
      card.classList.add("dragging");
      track();
      frame = requestAnimationFrame(scroll);
    }, 350);
  }, { passive: true });
  grid.addEventListener("touchmove", (e) => {
    const touch = watchTouch;
    if (!touch) return;
    const point = [...e.touches].find((p) => p.identifier === touch.id);
    if (!point || e.touches.length !== 1) { finish(); return; }
    touch.x = point.clientX;
    touch.y = point.clientY;
    if (!touch.active) {
      if (Math.hypot(touch.x - touch.startX, touch.y - touch.startY) > 10) finish();
      return;
    }
    if (!e.cancelable) { finish(); return; }
    e.preventDefault();
    track();
  }, { passive: false });
  grid.addEventListener("touchend", (e) => {
    if (!watchTouch) return;
    const point = [...e.changedTouches].find((p) => p.identifier === watchTouch.id);
    if (!point) return;
    if (watchTouch.active) {
      watchTouch.x = point.clientX;
      watchTouch.y = point.clientY;
      track();
      e.preventDefault();
    }
    finish(true);
  }, { passive: false });
  grid.addEventListener("touchcancel", () => finish(), { passive: true });
  grid.addEventListener("contextmenu", (e) => { if (watchTouch) e.preventDefault(); });
  grid.addEventListener("click", (e) => {
    if (Date.now() >= blockClickUntil) return;
    blockClickUntil = 0;
    e.preventDefault();
    e.stopPropagation();
  }, true);
  window.addEventListener("blur", () => finish());
  document.addEventListener("visibilitychange", () => { if (document.hidden) finish(); });
}
function watchCard(w, index) {
  const v = watchView(w), values = (v.spark || []).filter(Number.isFinite), chart = values.length >= 2;
  const wide = chart || w.kind !== "ind" || v.name.length > 24 || String(v.value).length > 12;
  const title = `watch-name-${index}`;
  const move = (step) => {
    const target = WATCH[index + step];
    if (target) moveWatch(w.code, target.code);
  };
  const card = h("article", { class: `watch-card${wide ? " wide" : ""}${chart ? " with-chart" : ""}`,
    role: "listitem", tabindex: "-1", draggable: "true", "data-watch-code": w.code, "aria-labelledby": title,
    ondragstart: (e) => {
      if (watchTouch || (e.target.closest("button") && !e.target.closest(".watch-handle"))) { e.preventDefault(); return; }
      watchDragging = w.code;
      e.dataTransfer.setData("text/plain", w.code);
      e.dataTransfer.effectAllowed = "move";
      card.classList.add("dragging");
    },
    ondragend: () => { clearWatchDrag(); renderWatch(); },
    ondragover: (e) => {
      if (!watchDragging || watchDragging === w.code) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      card.classList.add("drop-target");
    },
    ondragleave: (e) => { if (!card.contains(e.relatedTarget)) card.classList.remove("drop-target"); },
    ondrop: (e) => {
      if (!watchDragging) return;
      e.preventDefault();
      const code = watchDragging;
      clearWatchDrag();
      moveWatch(code, w.code);
    },
  },
    h("div", { class: "watch-card-head" },
      h("div", null, h("small", { class: "watch-category", text: v.sub }),
        h("h3", { id: title }, link(v.url, null, v.name))),
      h("button", { type: "button", class: "del watch-delete", "aria-label": t(`${v.name} 빼기`, `Remove ${v.name}`),
        onclick: () => removeWatch(w.code) }, icon("x"))),
    h("div", { class: "watch-reading" }, h("b", { class: "watch-value", text: v.value }),
      v.chg ? h("span", { class: `watch-change ${v.tone}`, text: v.chg }) : null),
    chart ? h("figure", { class: "watch-trend" }, spark(values),
      h("figcaption", { text: t("최근 흐름", "Recent trend") })) : null,
    dataTime(v.at) || (v.value === "-" ? h("small", { class: "watch-await muted", text: t("자료 대기 중", "Waiting for data") }) : null),
    h("div", { class: "watch-card-controls", hidden: !watchEditing },
      h("button", { type: "button", class: "watch-move watch-handle", draggable: "true", "data-watch-move": "drag",
        "aria-label": t(`${v.name} 카드 끌어서 이동`, `Drag ${v.name} card to move`),
      }, icon("grip")),
      h("button", { type: "button", class: "watch-move", "data-watch-move": "-1", disabled: index === 0,
        "aria-label": t(`${v.name} 이전 칸으로 이동`, `Move ${v.name} to the previous position`),
        onclick: () => move(-1) }, icon("chevL")),
      h("button", { type: "button", class: "watch-move", "data-watch-move": "1", disabled: index === WATCH.length - 1,
        "aria-label": t(`${v.name} 다음 칸으로 이동`, `Move ${v.name} to the next position`),
        onclick: () => move(1) }, icon("chevR"))));
  return card;
}
function renderWatch() {
  if (watchDragging) return;
  if (!TOSS) $("#deskWatch").textContent = WATCH.length
    ? t(`저장한 종목·지표 ${WATCH.length}개`, `${WATCH.length} saved ${WATCH.length === 1 ? "item" : "items"}`)
    : t("관심 종목과 지표를 추가하세요", "Add stocks and indicators to follow");
  $("#watchAdd").hidden = WATCH.length >= WMAX || !WATCH.length;  // 비면 검색 칸이 늘 열려 있어 '+ 추가'는 겹친다
  if (!WATCH.length) watchEditing = false;
  if (!WATCH.length) toggleWatchSearch(true, false);
  $("#watchChips").replaceChildren(...indChips(addWatch));
  renderIndicatorPopularity();
  document.dispatchEvent(new Event("pt:ask-context"));
  if (watchOnly) {
    const edit = $("#watchEdit");
    edit.hidden = !WATCH.length;
    edit.replaceChildren(icon(watchEditing ? "check" : "pencil"), watchEditing ? t("완료", "Done") : t("편집", "Edit"));
    edit.setAttribute("aria-pressed", String(watchEditing));
    $("#watchHint").hidden = !watchEditing;
    $("#watchHint").textContent = t("손잡이를 끌거나 이전·다음 버튼으로 순서를 바꾸세요. 배치는 바로 저장됩니다.",
      "Drag a handle or use the previous/next buttons to reorder. Your layout saves automatically.");
    $("#watchTbl").className = `watch-grid${watchEditing ? " editing" : ""}`;
    $("#watchTbl").setAttribute("role", "list");
    $("#watchTbl").replaceChildren(...(WATCH.length ? WATCH.map(watchCard)
      : [h("p", { class: "empty-note", text: t("종목이나 지표를 추가해 나만의 대시보드를 만드세요.",
        "Add stocks or indicators to build your dashboard.") })]));
    return;
  }
  $("#watchTbl").replaceChildren(...(WATCH.length
    ? [h("div", { class: "tr head" }, h("span"), h("span", { text: t("값") }), h("span", { text: t("등락") }), h("span", { text: t("30일") }), h("span")),
      ...WATCH.map((w) => {
        const v = watchView(w);
        // 등락·30일 그래프가 둘 다 없으면(미국 기준금리 '3.75~4.00%' 등) 값이 그 칸들까지 써서 이름이 안 잘리게
        const bare = !v.chg && (v.spark || []).filter((x) => typeof x === "number").length < 2;
        return h("div", { class: "tr hov" },
          link(v.url, { class: "nm" }, h("b", { text: v.name }), h("small", { text: v.sub }), dataTime(v.at)),
          ...(bare ? [cell("v span3", v.value)] : [cell("v", v.value), cell(`c ${v.tone}`, v.chg), spark(v.spark)]),
          h("button", { type: "button", class: "del", "aria-label": t(`${v.name} 빼기`, `Remove ${v.name}`), onclick: () => removeWatch(w.code) }, icon("x")));
      })]
    : [h("p", { class: "empty-note", text: t("종목이나 지표를 찾아 넣으세요. 10개까지.", "Find and add up to 10 stocks or indicators.") })]));
}
function note(text) {
  $("#watchMsg").textContent = text;
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => { $("#watchMsg").textContent = ""; }, 3000);
}
function addWatch(it) {
  if (isWatched(it.code)) { note(t("이미 있습니다", "Already on your watchlist")); return; }
  if (WATCH.length >= WMAX) { note(t(`${WMAX}개까지 넣을 수 있습니다`, `Watchlist limit: ${WMAX}`)); return; }
  WATCH.push(it.kind === "ind" ? { kind: "ind", code: it.code, name: it.name, market: it.market }
    : { code: it.code, name: it.name, ...(it.name_en ? { name_en: it.name_en } : {}), market: it.market || "" });
  saveWatch();
  syncIndicatorPopularity();
  toggleWatchSearch(false);
  refreshWatch();
}
function removeWatch(code) {
  WATCH = WATCH.filter((x) => x.code !== code);
  saveWatch();
  syncIndicatorPopularity();
  renderWatch();
  if (typeof renderDisguise === "function") renderDisguise(DATA);
  if (typeof renderMobile === "function") renderMobile(DATA);
}
const toggleInd = (id) => (isWatched(`ind:${id}`) ? removeWatch(`ind:${id}`) : addWatch(indItem(id)));

const POP_TOKEN = "pt.indicatorPopularity.token";
let popularity = null, popularityMessage = "", popularityBusy = false, popularityLeaving = false, popularityQueue = Promise.resolve();
let popularityToken = (() => { try { return localStorage.getItem(POP_TOKEN) || ""; } catch (_) { return ""; } })();
function syncIndicatorPopularity(remove = false) {
  if (!popularityToken || popularityLeaving) return Promise.resolve(false);
  if (remove) popularityLeaving = true;
  const token = popularityToken;
  const indicators = WATCH.filter((w) => w.kind === "ind").map((w) => w.code.slice(4));
  popularityQueue = popularityQueue.then(() => sendIndicatorPopularity(token, indicators, remove));
  return popularityQueue;
}
async function sendIndicatorPopularity(token, indicators, remove) {
  popularityBusy = true;
  renderIndicatorPopularity();
  try {
    const r = await getJSON(`${API}api/indicator-popularity`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, indicators, remove })
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    popularityMessage = "";
    if (remove) {
      localStorage.removeItem(POP_TOKEN);
      popularityToken = "";
    }
    await loadIndicatorPopularity();
    return true;
  } catch (e) {
    popularityMessage = t("집계 설정을 저장하지 못했습니다. 다시 시도해 주세요.", "Could not save your sharing preference. Please retry.");
    return false;
  } finally { popularityBusy = false; if (remove) popularityLeaving = false; renderIndicatorPopularity(); }
}
async function loadIndicatorPopularity() {
  try {
    const r = await getJSON(`${API}api/indicator-popularity`, { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    popularity = r.data;
  } catch (e) { popularity = null; }
  renderIndicatorPopularity();
}
function renderIndicatorPopularity() {
  if (TOSS) return;
  let box = $("#indicatorPopularity");
  if (!box) {
    box = h("div", { id: "indicatorPopularity", class: "indicator-popularity" });
    $("#watchChips").after(box);
  }
  const items = (popularity?.items || []).filter((item) => IND_BY[item.id]);
  // 글씨는 꼭 필요한 것만: 순위가 있을 때만 기준 한 줄, 참여 버튼 옆엔 무엇을 얼마나 보관하는지 한 줄
  const status = popularity === null ? t("인기 지표를 불러오지 못했습니다.", "Popularity is unavailable.")
    : popularity.ready && items.length ? t("최근 90일 참여 브라우저 기준", "Participating browsers, last 90 days") : "";
  for (const target of [box, $("#mIndicatorPopularity")].filter(Boolean)) target.replaceChildren(...[h("h3", { text: t("인기 관심 지표", "Popular indicators") }),
    status ? h("p", { class: "muted small", text: status }) : null,
    ...items.map((item, i) => h("button", { class: "ind-chip", type: "button", onclick: () => addWatch(indItem(item.id)),
      text: `${i + 1}. ${t(IND_BY[item.id].name)} · ${item.count}` })),
    h("button", { class: "text-btn", type: "button", disabled: popularityBusy,
      text: popularityToken ? t("집계 참여 취소 및 삭제", "Stop sharing and delete") : t("지표 집계에 참여", "Share my indicators for the ranking"),
      onclick: async () => {
        if (popularityToken) { await syncIndicatorPopularity(true); return; }
        try {
          const bytes = crypto.getRandomValues(new Uint8Array(32));
          popularityToken = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
          localStorage.setItem(POP_TOKEN, popularityToken);
          await syncIndicatorPopularity();
        } catch (e) {
          popularityToken = "";
          popularityMessage = t("브라우저 저장 공간을 사용할 수 없습니다.", "Browser storage is unavailable.");
          renderIndicatorPopularity();
        }
      } }),
    h("p", { class: "muted small", text: t("선택 참여 · 지표 목록만 익명으로 90일 보관(종목 제외)", "Optional · indicator list only, anonymous, kept 90 days (no stocks)") }),
    popularityMessage ? h("p", { class: "muted small", role: "status", text: popularityMessage }) : null].filter(Boolean));
}
if (!TOSS) { loadIndicatorPopularity(); if (popularityToken) syncIndicatorPopularity(); }

// ---------- 같이 보기 묶음: 따로 보면 헷갈리고 같이 보면 이해가 쉬운 지표들(휴대폰 오늘·시장·관심 탭이 쓴다)
// 경향만 말하고 사라·팔라는 신호는 주지 않는다. pair = 날짜를 맞춰 '같이/반대로 움직인 날'을 셀 두 지표
// (30일 흐름에 날짜가 있는 지수·환율·금리만), rel = 1 같은 방향 · -1 반대 방향. "flow"는 오늘 외국인 순매수(코스피, 관심엔 못 넣음)
const BUNDLES = [
  { id: "fx", name: "달러와 외국인", ids: ["usd", "flow", "KOSPI"], pair: ["usd", "KOSPI"], rel: -1,
    why: "달러 값, 외국인 매매, 코스피는 서로 영향을 주고받습니다. 같이 보면 오늘 코스피가 왜 움직였는지 보입니다." },
  { id: "rate", name: "미국 금리와 기술주", ids: ["us10y", ".IXIC"], pair: ["us10y", ".IXIC"], rel: -1,
    why: "금리가 오르면 기술주에 부담이 될 수 있습니다. 경기가 좋아 둘이 함께 오르는 때도 있어 같이 봐야 합니다." },
  { id: "fear", name: "공포를 재는 세 잣대", ids: [".VIX", "fg_cnn", "fg_ndx"], pair: [".VIX", ".INX"], rel: -1,
    why: "VIX가 오르면 공포탐욕지수는 공포 쪽으로 가는 경우가 많습니다. 셋이 엇갈리면 한쪽이 과한 것일 수 있습니다." },
  { id: "semi", name: "미국과 한국 반도체", ids: ["semi_us", "semi_kr", "KOSPI"],
    why: "미국 반도체 분위기가 다음 날 국내 반도체와 코스피로 이어지기도 합니다." },
  { id: "oil", name: "유가 · 물가 · 금리", ids: ["wti", "cpi", "base"],
    why: "기름값이 물가를, 물가가 기준금리를 움직이는 길입니다. 물가는 한 달에 한 번 나옵니다." },
  { id: "mine", name: "기준금리와 내 금리", ids: ["base", "deposit", "mortgage"],
    why: "기준금리가 바뀌면 예금·주담대 금리가 뒤따라 움직이는 경우가 많습니다." },
];
const B_SHORT = { usd: "달러", flow: "외국인", KOSPI: "코스피", us10y: "미 10년 금리", ".IXIC": "나스닥", ".INX": "S&P 500", ".VIX": "VIX",
  fg_cnn: "CNN 공포탐욕", fg_ndx: "실질 공포탐욕", semi_us: "미국 반도체", semi_kr: "국내 반도체", wti: "유가", cpi: "물가",
  base: "기준금리", deposit: "예금 금리", mortgage: "주담대 금리" };
const bShort = (id) => t(B_SHORT[id] || (IND_BY[id] || {}).name || id);
// 묶음 안 지표 하나: 이름·값·등락
function bMember(id, d) {
  if (id === "flow") {
    const f = (d.flows || []).find((x) => x.market === "KOSPI");
    return f ? { id, name: "외국인(코스피)", value: netText(f.foreign), chg: "", tone: tone(f.foreign), at: f.date } : null;
  }
  const v = indView(id, d);
  return v.value === "-" ? null : { id, name: bShort(id), value: v.value, chg: v.chg, tone: v.tone, at: v.at };
}
// 날짜가 붙은 30일 흐름(지수·환율·금리). 없으면 null
function bSeries(id, d) {
  const key = id === "usd" ? "usdkrw" : id;
  const q = d.indices.find((x) => x.key === key) || d.macro.find((x) => x.key === key);
  return q && q.days && q.spark && q.days.length === q.spark.length ? q.days.map((day, i) => [day, q.spark[i]]) : null;
}
// 두 지표가 날짜를 맞춰 하루 사이 같은/반대 방향으로 움직인 날 수(둘 중 하나라도 그대로인 날은 뺀다).
// 설명과 다르게 나와도 양쪽 날 수를 그대로 보여 준다(최근 30일은 늘 바뀐다 — 설명을 숫자에 맞춰 단정하지 않는다)
function coMove(b, d) {
  if (!b.pair) return null;
  const A = bSeries(b.pair[0], d), Bs = bSeries(b.pair[1], d);
  if (!A || !Bs) return null;
  const bm = new Map(Bs), common = A.filter(([day]) => bm.has(day));
  let n = 0, k = 0;
  for (let i = 1; i < common.length; i++) {
    const da = common[i][1] - common[i - 1][1], db = bm.get(common[i][0]) - bm.get(common[i - 1][0]);
    if (!da || !db) continue;
    n++;
    if (Math.sign(da) * Math.sign(db) === b.rel) k++;
  }
  if (n < 10) return null;
  const parts = [`반대로 ${b.rel < 0 ? k : n - k}일`, `같은 방향 ${b.rel < 0 ? n - k : k}일`];
  if (b.rel > 0) parts.reverse();
  return { n, k, text: `${bShort(b.pair[0])} · ${bShort(b.pair[1])} ${t(`최근 ${n}거래일: ${parts.join(" · ")}`, `over ${n} sessions: ${b.rel < 0 ? k : n - k} opposite, ${b.rel < 0 ? n - k : k} same direction`)}` };
}
// 오늘 얼마나 크게 움직였나(평소 하루 움직임 대비 배수). '오늘의 묶음'을 고를 때만 쓴다.
// 단위가 같아야 견줄 수 있어 30일 흐름이 날마다 있는 지표만 센다(외국인 수급·달마다 나오는 물가·금리는 0)
const B_DAILY = new Set(["usd", "KOSPI", "us10y", ".IXIC", ".INX", ".VIX", "fg_cnn", "fg_ndx", "semi_us", "semi_kr", "wti"]);
function bMove(id, d) {
  if (!B_DAILY.has(id)) return 0;
  const s = (bSeries(id, d) || []).map(([, v]) => v);
  const sp = s.length ? s : (indView(id, d).spark || []);
  if (sp.length < 6) return 0;
  const ch = sp.slice(1).map((v, i) => v - sp[i]), last = ch.pop();
  const sd = Math.sqrt(ch.reduce((a, x) => a + x * x, 0) / ch.length) || 0;
  return sd ? Math.abs(last) / sd : 0;
}
function todayBundle(d) {
  let best = null, top = -1;
  for (const b of BUNDLES) {
    const ms = b.ids.filter((id) => bMember(id, d)), daily = ms.filter((id) => B_DAILY.has(id));
    if (ms.length < 2 || !daily.length) continue;
    const score = daily.map((id) => bMove(id, d)).reduce((a, x) => a + x, 0) / daily.length;
    if (score > top) { top = score; best = b; }
  }
  return best;
}
// 묶음의 지표를 관심에 한꺼번에(이미 있는 건 건너뛰고 10개까지). 결과 한 줄
function addBundle(b) {
  const want = b.ids.filter((id) => IND_BY[id] && !isWatched(`ind:${id}`));
  if (!want.length) return t("이미 모두 관심에 있습니다", "All already on your watchlist");
  const room = WMAX - WATCH.length;
  if (room <= 0) return t(`관심은 ${WMAX}개까지입니다`, `Watchlist limit: ${WMAX}`);
  const add = want.slice(0, room);
  add.forEach((id) => { const it = indItem(id); WATCH.push({ kind: "ind", code: it.code, name: it.name, market: it.market }); });
  saveWatch();
  syncIndicatorPopularity();
  refreshWatch();
  return add.length < want.length ? t(`${add.length}개만 넣었습니다(관심은 ${WMAX}개까지)`, `Added ${add.length} (limit: ${WMAX})`) : t(`관심에 ${add.length}개 넣었습니다`, `Added ${add.length} to your watchlist`);
}
function toggleWatchSearch(open, focus = true) {
  if (!open && !WATCH.length) return;  // 비어 있으면 검색 칸은 늘 연다
  $("#watchSearch").hidden = !open;
  $("#watchAdd").setAttribute("aria-expanded", String(open));
  if (open && focus) $("#watchInput").focus();
}

// ---------- 금리 · 물가 · 아파트 공포탐욕지수
function big(value, label, chg, cls) {
  return [h("span", { class: "num", text: value }), h("small", { text: t(label) }), chg ? h("span", { class: `c ${cls || ""}`, text: chg }) : null].filter(Boolean);
}
function kv(name, when, value, chg, cls, id) {
  const row = h("div", { class: "tr" }, h("span", { class: "nm" }, h("b", { text: t(name) }),
    when instanceof Node ? when : when ? h("small", { text: t(when) }) : null),
    cell("v", value), cell(`c ${cls || ""}`, t(chg || "")));
  if (id) { row.id = id; row.dataset.row = id; }
  return row;
}
// 금리·물가 칸의 [국내·미국]. 둘 다 있을 때만 버튼을 보이고, 한쪽만 있으면 그쪽을 보인다
const lifeC = { rates: "KR", prices: "KR" };
const fedRange = (p) => `${p.low.toFixed(2)}~${p.high.toFixed(2)}%`;
const bondDd = (key) => (["ktb3y", "ktb10y", "krus10y", "us2y", "us10y", "us10y2y"].includes(key) ? 3 : 2);
const DAILY_RATE = new Set(["ktb3y", "ktb10y", "krus10y"]);
// 한미 금리차는 %p(부호 붙여), 나머지 금리는 %
const rateText = (x, dd) => (x.key === "krus10y" ? `${x.value > 0 ? "+" : ""}${x.value.toFixed(dd)}%p` : `${x.value.toFixed(dd)}%`);
function lifeSeg(id, kr, us) {
  const s = $(`#${id}Seg`);
  s.hidden = !(kr && us);
  const c = us && (lifeC[id] === "US" || !kr) ? "US" : "KR";
  for (const b of s.querySelectorAll("button")) b.setAttribute("aria-selected", String(b.dataset.c === c));
  return c;
}
document.querySelectorAll("#ratesSeg button, #pricesSeg button").forEach((b) => b.addEventListener("click", () => {
  lifeC[b.closest(".seg").id.replace("Seg", "")] = b.dataset.c;
  if (DATA) renderLife(DATA);
}));
function renderUsRates(u, market) {
  const p = u.policy;
  $("#ratesBig").hidden = !p;
  if (p) {
    const since = rateChange(p);
    $("#ratesBig").replaceChildren(...big(fedRange(p), "미국 기준금리"), ...(since ? [h("span", { class: "c muted", text: since })] : []));
    $("#ratesBig").dataset.row = "row-rate-us-policy";
  } else $("#ratesBig").replaceChildren();
  $("#mpcChip").hidden = !u.next_fomc;
  if (u.next_fomc) $("#mpcChip").textContent = `FOMC ${md(u.next_fomc.date)} · D-${u.next_fomc.d_day}`;
  $("#ratesTbl").replaceChildren(...u.items.map((x) => {
    const dd = bondDd(x.key);
    const value = `${x.value.toFixed(dd)}${x.key === "us10y2y" ? "%p" : "%"}`;
    return kv(x.name, asOfTag(x.as_of, rowAsOf(DATA, x.key === "us_mortgage" ? "weekly" : "us", { label: x.key === "us_mortgage" ? "주간" : "", required: true })),
      value, pp(x.change, dd), tone(x.change), `row-rate-us-${x.key}`);
  }), ...(u.gap != null ? [kv("한미 금리차", "한국 − 미국(상단)", `${u.gap > 0 ? "+" : ""}${u.gap.toFixed(2)}%p`, "", "")] : []),
  ...fomcMarket(market));
}
// 예측시장(Kalshi): 시장 가격이 매긴 확률. 연준·노동통계국 전망이 아니다
const kstMd = (iso) => (iso ? md(new Date(Date.parse(iso) + 9 * 3600e3).toISOString()) : "");
const probText = (p) => (p == null ? t("거래 부족", "Thin market") : p < 0.01 ? "<1%" : p > 0.99 ? ">99%" : `${Math.round(p * 100)}%`);
const probChg = (c) => (c == null || Math.abs(c) < 1 ? "" : `${c > 0 ? "+" : ""}${Math.round(c)}%p`);
const mktNote = (m, chg) => h("p", { class: "mkt-note" }, h("span", { text: `${t("시장 가격 기반 확률 · 공식 전망 아님", "Market-implied odds · not an official forecast")}${chg ? t(" · 등락은 24시간 변화", " · change over 24h") : ""} · ` }),
  h("a", { href: m.url, target: "_blank", rel: "noopener noreferrer", text: m.source }));
function fomcMarket(m) {
  if (!m?.outcomes?.length) return [];
  const rows = m.outcomes.filter((o) => o.prob == null || o.prob >= 0.02 || o.key === m.top || o.key === "H0");
  return [band(`${t("FOMC 시장 예상", "FOMC market odds")} · ${kstMd(m.meeting)}`),
    ...rows.map((o) => kv(t(o.name, o.name_en), "", probText(o.prob), probChg(o.change), tone(o.change))),
    mktNote(m, true)];
}
function cpiMarket(m) {
  if (!m?.buckets?.length) return [];
  const head = `${t("다음 CPI 시장 예상", "Next CPI market odds")}${m.month ? ` · ${mon(m.month)}` : ""} · ${t("발표", "out")} ${kstMd(m.close)}`;
  return [band(head),
    ...(m.median != null ? [kv(t("시장 중앙값", "Market median"), t("전년 대비", "YoY"), `${m.median.toFixed(1)}%`, "", "")] : []),
    ...m.buckets.map((b) => kv(`${b.value.toFixed(1)}%`, "", probText(b.prob), "", "")),
    mktNote(m)];
}
const rateChange = (p) => p.changed_at ? `${md(p.changed_at)} ${Math.abs(p.delta).toFixed(2)}%p ${p.delta > 0 ? t("인상", "hike") : t("인하", "cut")}` : "";
function renderLife(d) {
  const L = d.life || {};
  const r = L.rates;
  $("#rates").hidden = !r && !L.us_rates;
  const usRates = lifeSeg("rates", r, L.us_rates) === "US";
  panelTime("#ratesDate", usRates ? L.us_rates.policy?.as_of : r?.base.as_of, "기준금리 기준");
  if (usRates) renderUsRates(L.us_rates, L.us_fomc_market);
  else if (r) {
    $("#ratesBig").hidden = false;
    const b = r.base;
    const since = rateChange(b);
    $("#ratesBig").replaceChildren(...big(`${b.value.toFixed(2)}%`, "기준금리"), ...(since ? [h("span", { class: "c muted", text: since })] : []));
    $("#ratesBig").dataset.row = "row-rate-base";
    $("#mpcChip").hidden = !r.next_mpc;
    if (r.next_mpc) $("#mpcChip").textContent = `${t("금통위", "BOK")} ${md(r.next_mpc.date)} · D-${r.next_mpc.d_day}`;
    $("#ratesTbl").replaceChildren(...r.items.map((x) => {
      const dd = bondDd(x.key);
      return kv(x.name, asOfTag(x.as_of, rowAsOf(d, DAILY_RATE.has(x.key) ? "kr1" : "monthly", { label: "", required: true })),
        rateText(x, dd), pp(x.change, dd), tone(x.change), `row-rate-${x.key}`);
    }));
  }
  $("#prices").hidden = !L.prices && !L.us_prices;
  const pus = lifeSeg("prices", L.prices, L.us_prices) === "US";
  const pr = pus ? L.us_prices : L.prices;
  $("#pricesDate").replaceChildren(...[asOfTag(pr?.cpi.as_of, rowAsOf(d, "monthly"))].filter(Boolean));
  if (pr) {
    const c = pr.cpi;
    $("#pricesBig").replaceChildren(...big(`${c.value.toFixed(1)}%`, t(pus ? "미국 소비자물가" : "소비자물가"), pp(c.change, 1), tone(c.change)));
    const s = spark(c.spark);
    s.classList.add("wide");
    $("#pricesTbl").replaceChildren(s, ...pr.items.map((x) => kv(x.name, asOfTag(x.as_of, rowAsOf(d, "monthly", { label: "", required: true })),
      `${x.value.toFixed(1)}%`, pp(x.change, 1), tone(x.change))),
      ...(pr.source ? [h("small", { class: "muted", text: t(pr.source) })] : []),
      ...(pus ? cpiMarket(L.us_cpi_market) : []));
  }
  const hs = L.house;
  panelTime("#aptDate", hs?.month);
  $("#apt").hidden = !hs;
  if (hs) {
    const s = hs.seoul;
    if (/^https:\/\//.test(hs.url || "")) $("#apt").href = hs.url;
    $("#aptBig").replaceChildren(h("span", { class: "num", text: Math.round(s.score) }), h("small", { text: t("서울", "Seoul") }),
      h("span", { class: `band-chip sm ${APT_TONE[s.band_key] || "flat"}`, text: t(s.band) }),
      h("span", { class: "c muted", text: `${t("1개월")} ${s.change_1m > 0 ? "+" : ""}${s.change_1m}` }));
    $("#aptTbl").replaceChildren(...hs.regions.slice(0, 4).map((x) => kv(x.name, "", String(Math.round(x.score)), x.band, APT_TONE[x.band_key])));
  }
}

// ---------- ETF 섹터: 오늘 가장 많이 오른·내린 섹터. 누르면 etf.html
function renderEtf(d) {
  const e = d.etf || {};
  panelTime("#etfDate", d.updated?.etf, "수집");
  const rows = (list) => (list.length ? list.map((s) => h("a", { class: "tr", href: `etf.html#${s.id}` },
    h("span", { class: "nm col" }, h("b", { text: t(s.name) }), h("small", { text: nameOf(s.lead) })),
    cell(`c ${tone(s.today)}`, pct(s.today)))) : [h("p", { class: "empty-note", text: t("없음") })]);
  $("#etfTbl").replaceChildren(band("오른 섹터"), ...rows(e.up || []), band("내린 섹터"), ...rows(e.down || []));
}

// ---------- 대장주 히트맵 (상승 초록, 하락 빨강)
// 원화 등락 r% · 원/달러 변화 fx% → 달러 기준 등락%(서버 terminal/foreign.py usd_view와 같은 식)
const usdPct = (r, fx) => (r == null || fx == null ? r : ((1 + r / 100) / (1 + fx / 100) - 1) * 100);
let heatCur = "KRW";
function renderHeat() {
  const rows = (DATA.leaders || {})[heatMarket] || [];
  panelTime("#heatDate", rows.length ? DATA.updated?.quotes : null, "수집");
  for (const m of ["KR", "US"]) $(`#tab${m}`).setAttribute("aria-selected", String(m === heatMarket));
  const fx = DATA.usd_view?.fx?.change_pct;
  $("#heatCur").hidden = heatMarket !== "KR" || fx == null;  // 국내 종목만: 원화 ↔ 달러 기준
  const inUsd = !$("#heatCur").hidden && heatCur === "USD";
  for (const b of document.querySelectorAll("#heatCur button")) b.setAttribute("aria-selected", String(b.dataset.cur === (inUsd ? "USD" : "KRW")));
  $("#heatGrid").replaceChildren(...rows.map((r, i) => {
    const raw = inUsd ? usdPct(r.change_pct, fx) : r.change_pct, p = raw ?? 0;  // 색 계산만 0으로, 글자는 '-'로
    const mix = p === 0 ? 0 : Math.round(18 + Math.min(Math.abs(p) / 4, 1) * 70);
    const bg = mix ? `color-mix(in srgb, var(--heat-${p > 0 ? "up" : "down"}) ${mix}%, var(--tile))` : "var(--tile)";
    const size = i < 2 ? "big" : i < 6 ? "wide" : "";
    return link((heatMarket === "KR" && stockUrl(r.code)) || r.url, { class: `tile ${size} ${mix > 45 ? "light" : ""}`, style: `background:${bg}`, title: `${nameOf(r)} ${pct(raw)}${inUsd ? t(" (달러 기준)", " (in USD)") : ""}` },
      h("span", { class: "t-name", text: nameOf(r) }), h("span", { class: "t-pct", text: pct(raw) }));
  }));
}

// ---------- 수급
function renderFlows(d) {
  const all = d.flows || [];
  const max = Math.max(1, ...all.flatMap((f) => [f.foreign, f.institution, f.individual].map((v) => Math.abs(v || 0))));
  $("#flowsBody").replaceChildren(...all.map((f) => {
    const m = f.market === "KOSPI" ? "kospi" : "kosdaq";
    const row = (label, v, who) => {
      const w = (Math.abs(v || 0) / max) * 50;
      const side = v >= 0 ? `left:50%;width:${w}%` : `left:${50 - w}%;width:${w}%`;
      return h("div", { class: "fl-row", id: `row-${m}-${who}-flow`, "data-row": `row-${m}-${who}-flow` }, h("span", { text: t(label) }),
        h("span", { class: "fl-bar" }, h("span", { class: tone(v), style: side })), cell(`fl-val ${tone(v)}`, v == null ? "—" : netText(v)));
    };
    const tot = (f.rise + f.fall + f.steady) || 1;
    return h("div", { class: "fl", id: `row-${m}-flow`, "data-row": `row-${m}-flow` },
      h("div", { class: "fl-h" }, t(f.market === "KOSPI" ? "코스피" : "코스닥"), asOfTag(f.date, rowAsOf(d, "kr", { required: true }))),
      row("외국인", f.foreign, "foreign"), row("기관", f.institution, "institution"), row("개인", f.individual, "individual"),
      // 예비 경로(네이버 투자자 동향)로 받은 날엔 종목 수가 없다(null): 막대를 0개로 그리지 않고 뺀다
      f.rise == null ? null : h("div", { class: "breadth", role: "img", "aria-label": t(`상승 ${f.rise}개, 보합 ${f.steady}개, 하락 ${f.fall}개`, `${f.rise} up, ${f.steady} flat, ${f.fall} down`) },
        h("span", { class: "b-up", style: `width:${(f.rise / tot) * 100}%` }),
        h("span", { class: "b-flat", style: `width:${(f.steady / tot) * 100}%` }),
        h("span", { class: "b-down", style: `width:${(f.fall / tot) * 100}%` })),
      f.rise == null ? null : h("div", { class: "breadth-cap" }, h("span", { class: "up", text: `${t("상승", "Up")} ${f.rise}` }), h("span", { text: `${t("보합", "Flat")} ${f.steady}` }), h("span", { class: "down", text: `${t("하락", "Down")} ${f.fall}` })));
  }));
}

// ---------- 외국인 투자자: 달러로 본 지수 · 종목별 외국인 순매수·순매도(코스피 시총 상위 50) · 외국인 한도 소진율
let foreignPeriod = "1";
const ymd8 = (s) => (s && /^\d{8}$/.test(s) ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : s || "");
const pp2 = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%p`);
const sinceText = (iso) => t(`${md(iso)}부터`, `Since ${new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })}`);
// 종목 행: 이름 · (보유 비율) · 순매수 금액 · 비고
function foreignRows(rows, key, n) {
  return rows.slice(0, n).map((r) => link(stockUrl(r.code) || r.url, { class: "tr", id: `row-foreign-${r.code}`, "data-row": `row-foreign-${r.code}` },
    h("span", { class: "nm" }, h("b", { text: nameOf(r) }), r.hold != null ? h("small", { text: t(`보유 ${r.hold.toFixed(1)}%`, `owns ${r.hold.toFixed(1)}%`) }) : null),
    h("span", { class: `c ${tone(r[key])}` }, moneyEl(r[key], "eok", { sign: true })),
    cell(`c muted`, r.hold_chg20 == null ? "" : pp2(r.hold_chg20))));
}
function renderForeign(d) {
  const u = d.usd_view, f = d.foreign;
  $("#foreign").hidden = !u && !f;
  if (!u && !f) return;
  $("#foreignDate").replaceChildren(...[f?.date ? asOfTag(ymd8(f.date), rowAsOf(d, "kr1", { label: "수급 기준" })) : null].filter(Boolean));
  // 통화 고르기(환율은 render가 넣는다). 고른 통화는 사이트 전체에 기억된다
  if (!$("#foreign .ccy-toggle")) $("#foreignDate").after(ccyToggle());
  const usd = [];
  if (u) {
    const fx = u.fx;
    usd.push(h("div", { class: "tr band" }, h("span", { text: t("달러로 본 지수", "Indices in US dollars") }),
      h("span", { text: t("원화", "KRW") }), h("span", { text: t("달러", "USD") }), h("span", { text: t("환율 효과", "FX effect") })));
    for (const r of u.rows) {
      usd.push(h("div", { class: "tr" }, h("span", { class: "nm" }, h("b", { text: t(r.name) }), h("small", { text: t("오늘") })),
        cell(`c ${tone(r.krw)}`, pct(r.krw)), cell(`c ${tone(r.usd)}`, pct(r.usd)), cell("c muted", pp2(r.fx_effect))));
      if (r.month) usd.push(h("div", { class: "tr sub" }, h("span", { class: "nm" }, h("small", { text: sinceText(r.month.from) })),
        cell(`c ${tone(r.month.krw)}`, pct(r.month.krw)), cell(`c ${tone(r.month.usd)}`, pct(r.month.usd)), cell("c muted", pp2(r.month.usd - r.month.krw))));
    }
    usd.push(h("p", { class: "fx-note" }, t(`원/달러 ${fmt(fx.value, 1)}원 (${pct(fx.change_pct)}) · 원화가 강해지면 달러로 본 수익이 커집니다`,
      `USD/KRW ${fmt(fx.value, 1)} (${pct(fx.change_pct)}). A stronger won lifts returns in dollars.`)));
  }
  $("#usdTbl").replaceChildren(...usd);
  for (const b of document.querySelectorAll("#foreignSeg button")) b.setAttribute("aria-selected", String(b.dataset.fp === foreignPeriod));
  $("#foreignSeg").hidden = !f;
  const out = [];
  if (f) {
    const key = foreignPeriod === "5" ? "net5" : "net";
    const head = (ko, en) => h("div", { class: "tr band" }, h("span", { text: t(ko, en) }), h("span", { text: t("순매수", "Net buy") }), h("span", { text: t("20일 보유", "20D own") }));
    const by = [...f.rows].sort((a, b) => b[key] - a[key]);
    out.push(head(foreignPeriod === "5" ? "외국인 순매수 상위 · 5거래일" : "외국인 순매수 상위", foreignPeriod === "5" ? "Top foreign buying · 5 days" : "Top foreign buying"),
      ...foreignRows(by.filter((r) => r[key] > 0), key, 5),
      head(foreignPeriod === "5" ? "외국인 순매도 상위 · 5거래일" : "외국인 순매도 상위", foreignPeriod === "5" ? "Top foreign selling · 5 days" : "Top foreign selling"),
      ...foreignRows(by.reverse().filter((r) => r[key] < 0), key, 5));
    const lim = f.rows.filter((r) => r.limit_rate != null).sort((a, b) => b.limit_rate - a.limit_rate);
    if (lim.length) {
      out.push(h("div", { class: "tr band" }, h("span", { text: t("외국인 한도가 있는 종목", "Stocks with a foreign ownership cap") }), h("span", { text: t("보유", "Owned") }), h("span", { text: t("한도 소진", "Cap used") })),
        ...lim.map((r) => link(stockUrl(r.code) || r.url, { class: "tr" }, h("span", { class: "nm" }, h("b", { text: nameOf(r) })),
          cell("v", `${r.hold.toFixed(1)}%`), cell(`c ${r.limit_rate >= 90 ? "down" : "muted"}`, `${r.limit_rate.toFixed(1)}%`))));
    }
  }
  $("#foreignTbl").replaceChildren(...out);
  $("#foreignFoot").textContent = t("코스피 시가총액 상위 50종목 · 네이버 증권 · 20일 보유 = 외국인 보유 비율 20거래일 변화",
    "Top 50 KOSPI stocks by market cap · Naver Finance · 20D own = change in foreign ownership over 20 sessions");
}

// ---------- 밤사이 미국에서 본 한국: EWY(아이셰어즈 MSCI 한국 ETF) · 한국 기업 ADR. 한국장이 닫힌 사이의 신호
function renderOvernight(d) {
  const o = d.overnight, rows = o ? [o.ewy, ...(o.adrs || [])].filter(Boolean) : [];
  $("#overnight").hidden = !rows.length;
  if (!rows.length) return;
  const lead = rows[0];
  $("#overnightDate").textContent = lead.status === "OPEN" ? t("미국 거래 중", "US market open")
    : t(`미국 ${md(lead.as_of)} 마감`, `US close ${md(lead.as_of)}`);
  const e = o.ewy;
  $("#ewyBig").replaceChildren(...(e ? [h("span", { class: `num ${tone(e.change_pct)}`, text: pct(e.change_pct) }),
    h("small", { text: t("EWY · MSCI 한국 ETF", "EWY · MSCI Korea ETF") }), h("span", { class: "c muted", text: `$${fmt(e.price)}` })] : []));
  $("#adrTbl").replaceChildren(h("div", { class: "tr head" }, h("span", { text: t("한국 기업 ADR", "Korean ADRs") }), h("span", { text: t("미국 종가", "US close") }), h("span", { text: t("등락") }), h("span", { text: t("30일") })),
    ...(o.adrs || []).map((a) => link(a.url, { class: "tr" }, h("span", { class: "nm" }, h("b", { text: nameOf(a) }), h("small", { text: a.ticker })),
      cell("v", `$${fmt(a.price)}`), cell(`c ${tone(a.change_pct)}`, pct(a.change_pct)), spark(a.spark))));
  $("#krHours").textContent = `${krHoursText(d.now.slice(0, 10))} · ${t("ADR은 1주가 국내 몇 주인지 회사마다 달라 등락만 봅니다", "ADR share ratios differ, so compare moves, not prices")}`;
}

// ---------- 주요 공시(DART): 시가총액 상위 회사의 실적·자사주·배당·계약 등. AI가 한 줄로(없으면 공시 제목)
function filingLine(x) {
  const sum = language !== "ko" ? x.summary_en : x.summary_ko;
  if (sum) return { text: sum, lang: dataLang() };
  return language !== "ko" ? { text: `${x.kind_en} filing · details in Korean on DART`, lang: "en" } : { text: x.title, lang: "ko" };
}
function renderFilings(d) {
  const items = d.filings?.items || [];
  $("#filings").hidden = !items.length;
  if (!items.length) return;
  panelTime("#filingsDate", d.filings.at, "수집");
  $("#filingsAi").hidden = !items.some((x) => x.by === "ai" && (language !== "ko" ? x.summary_en : x.summary_ko));
  $("#filingsList").replaceChildren(...items.slice(0, 8).map((x) => {
    const line = filingLine(x);
    return h("li", { class: "fi" },
      h("div", { class: "fi-top" }, link(stockUrl(x.code), { class: "fi-co" }, h("b", { text: language !== "ko" ? x.corp_en || x.corp : x.corp })),
        h("span", { class: `ci-tag k-${x.kind}`, text: enOr(x.kind_ko, x.kind_en) }), h("span", { class: "fi-d", text: md(ymd8(x.date)) })),
      link(x.url, { class: "fi-sum", lang: line.lang }, line.text));
  }));
}

// ---------- 밸류업·코리아 디스카운트: 상위 50 PER·PBR·배당 + 최근 주주환원 공시
let valueSort = "pbr";
const trillion = (eok) => (eok == null ? "-" : ccyOr(eok, t(`${fmt(eok / 10000, 1)}조 원`, `₩${fmt(eok / 10000, 1)}tn`)));
const xTimes = (v) => (v == null ? "-" : `${fmt(v, 2)}${t("배", "x")}`);
const retTag = (r) => h("span", { class: "rtag", title: `${md(ymd8(r.date))} ${language !== "ko" ? r.kind_en : r.title}`, text: enOr(r.kind_ko, r.kind_en) });
function renderValueup(d) {
  const v = d.valuation;
  $("#valueup").hidden = !v;
  if (!v) return;
  panelTime("#valueDate", v.date, "기준");
  const pair = (label, value) => h("span", null, `${label} `, h("b", { text: value }));
  $("#valueSum").replaceChildren(pair(t("상위 50 PBR", "Top-50 P/B"), xTimes(v.pbr)), pair(t("PER", "P/E"), xTimes(v.per)),
    v.cns_per ? pair(t("추정 PER", "Fwd P/E"), xTimes(v.cns_per)) : "", pair(t("배당", "Yield"), v.div == null ? "-" : `${fmt(v.div, 2)}%`),
    pair(t("PBR 1배 미만", "Below book"), t(`${v.below_book}종목`, `${v.below_book} stocks`)));
  for (const b of document.querySelectorAll("#valueSeg button")) b.setAttribute("aria-selected", String(b.dataset.vs === valueSort));
  const has = (x) => x != null;
  const rows = [...v.rows].filter((r) => (valueSort === "pbr" ? has(r.pbr) : valueSort === "div" ? has(r.div) : r.returns.length));
  rows.sort((a, b) => (valueSort === "pbr" ? a.pbr - b.pbr : valueSort === "div" ? b.div - a.div : b.returns[0].date.localeCompare(a.returns[0].date)));
  $("#valueTbl").replaceChildren(h("div", { class: "tr head" }, h("span"), h("span", { text: t("PBR", "P/B") }), h("span", { text: t("PER", "P/E") }), h("span", { text: t("배당", "Yield") })),
    ...(rows.length ? rows.slice(0, 10).map((r) => link(stockUrl(r.code) || r.url, { class: "tr" },
      h("span", { class: "nm" }, h("b", { text: nameOf(r) }), ...r.returns.slice(0, 2).map(retTag)),
      cell(`v ${r.pbr != null && r.pbr < 1 ? "down" : ""}`, xTimes(r.pbr)), cell("v", xTimes(r.per)), cell("v", r.div == null ? "-" : `${fmt(r.div, 2)}%`)))
      : [h("p", { class: "empty-note", text: t("최근 90일 주주환원 공시가 없습니다.", "No shareholder-return filings in the last 90 days.") })]));
  $("#valueFoot").textContent = t("코스피 시가총액 상위 50종목 · PBR 1배 미만 = 장부가치보다 싸게 거래 · 이름표 = 최근 90일 자사주·배당·밸류업 공시 · 네이버 증권·DART",
    "Top 50 KOSPI stocks · P/B below 1 = trades under book value · Value-up = Korea's 2024 program urging listed companies to raise shareholder returns and valuations · tags = buyback, dividend or value-up filings in the last 90 days · Naver Finance, DART");
}

// ---------- 한국 경제 신호: 수출 잠정치(관세청)
function exportPeriod(x) {
  const s = new Date(`${x.start}T00:00:00Z`), e = new Date(`${x.end}T00:00:00Z`);
  if (x.kind === "month") return language !== "ko" ? s.toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }) : `${s.getUTCFullYear()}년 ${s.getUTCMonth() + 1}월`;
  return language !== "ko" ? `${s.toLocaleDateString("en-US", { month: "short", timeZone: "UTC" })} 1–${e.getUTCDate()}` : `${s.getUTCMonth() + 1}월 1~${e.getUTCDate()}일`;
}
const usdBn = (v) => (v == null ? "-" : language !== "ko" ? `$${fmt(v / 10, 1)}bn` : `${fmt(v, 0)}억$`);
function renderSignals(d) {
  const x = d.exports;
  $("#signals").hidden = !x;
  if (!x) return;
  const rel = (x && x.releases) || [];
  $("#exportsTbl").replaceChildren(...(rel.length ? [h("div", { class: "tr band" }, h("span", { text: t("수출(관세청 잠정치)", "Exports (customs, preliminary)") }),
    h("span", { text: t("수출", "Exports") }), h("span", { text: t("전년 대비", "YoY") }), h("span", { text: t("일평균", "Per day") })),
  ...rel.slice(0, 3).map((e) => link(e.url, { class: "tr" }, h("span", { class: "nm" }, h("b", { text: exportPeriod(e) }),
    e.semis_yoy != null ? h("small", { text: t(`반도체 ${pct(e.semis_yoy)}`, `chips ${pct(e.semis_yoy)}`) }) : null),
  cell("v", usdBn(e.exports)), cell(`c ${tone(e.exports_yoy)}`, pct(e.exports_yoy)), cell(`c ${tone(e.daily_avg_yoy)}`, pct(e.daily_avg_yoy))))] : []));
  const top = rel[0], note = top && (language !== "ko" ? top.summary_en : top.summary_ko);
  $("#exportsNote").hidden = !note;
  $("#exportsNote").textContent = note || "";
  $("#exportsAi").hidden = !note || top.by !== "ai";
  $("#signalsFoot").textContent = t("출처: 관세청 수출입 현황(잠정치, 매달 1~10일·1~20일·한 달)",
    "Source: Korea Customs Service preliminary data (days 1–10, 1–20 and full month)");
}

const CREDIT_SOURCE = "https://freesis.kofia.or.kr/stat/FreeSIS.do?parentDivId=MSIS10000000000000&serviceId=";
function marketCreditContent(r) {
  if (!r) return [h("p", { class: "muted", text: t("신용 자료를 아직 불러오지 못했습니다.", "Market credit data is not available yet.") })];
  const { credit: c, deposit: d, settlement: s } = r;
  const rate = (v, signed = false) => v == null ? "—" : `${signed && v > 0 ? "+" : ""}${fmt(v, 1)}%`;
  const amount = (v) => v == null ? "—" : ccyOr(v, t(`${fmt(v, 0)}억 원`, `₩${fmt(v / 10, 1)}bn`));
  const field = (label, text, cls) => h("div", null, h("dt", { text: label }), h("dd", { class: cls, text }));
  const balance = (label, b) => h("div", { class: "credit-balance" },
    h("div", { class: "credit-line" }, h("b", { text: label }),
      h("span", { class: "num", text: b.value == null ? "—" : ccyOr(b.value, t(`${fmt(b.value / 10000, 2)}조 원`, `₩${fmt(b.value / 10000, 2)}tn`)) })),
    h("dl", { class: "credit-stats" },
      field(t("전 거래일 대비", "Vs. prior session"), b.d1 == null ? "—" : netText(b.d1), tone(b.d1)),
      field(t("5거래일", "5 sessions"), rate(b.w1, true), tone(b.w1)),
      field(t("20거래일", "20 sessions"), rate(b.m1, true), tone(b.m1))),
    b.spark?.length > 1 ? spark(b.spark) : null);
  const source = (id, name) => link(`${CREDIT_SOURCE}${id}`, null, name);
  return [
    c ? h("div", null, h("div", { class: "credit-line" }, h("b", { text: t("신용거래융자 잔고", "Margin loan balance") }), dataTime(c.date)),
      h("small", { class: "muted credit-help", text: t("증권사에서 돈을 빌려 산 주식의 잔고입니다. 늘어나면 빚을 낸 매수가 늘었다는 뜻입니다.",
        "Money investors borrowed from brokers to buy stocks. A rising balance means more leveraged buying.") }),
      balance(t("전체", "Total"), c),
      balance("KOSPI", c.segments?.kospi || { value: c.kospi }),
      balance("KOSDAQ", c.segments?.kosdaq || { value: c.kosdaq }),
      h("small", { class: "muted", text: t("추세선: 최근 최대 60거래일 · 시장별 세로축은 서로 다름",
        "Trends: up to 60 sessions · charts use separate scales") })) : null,
    d ? h("div", { class: "credit-side" },
      h("div", { class: "credit-line" }, h("b", { text: t("투자자예탁금", "Investor deposits") }), dataTime(d.date)),
      h("dl", { class: "credit-stats" }, field(t("잔액", "Balance"), trillion(d.value)),
        field(t("5거래일", "5 sessions"), rate(d.w1, true), tone(d.w1)),
        field(t("20거래일", "20 sessions"), rate(d.m1, true), tone(d.m1))),
      d.spark?.length > 1 ? spark(d.spark) : null,
      r.credit_to_deposit != null ? h("small", { class: "muted", text: t(`예탁금 대비 신용융자 ${rate(r.credit_to_deposit)}`,
        `Margin loans as a share of deposits: ${rate(r.credit_to_deposit)}`) }) : null) : null,
    h("div", { class: "credit-side" },
      h("div", { class: "credit-line" }, h("b", { text: t("위탁매매 미수금·반대매매", "Unsettled balances & forced sales") }), dataTime(s?.date)),
      s ? h("dl", { class: "credit-stats" },
        field(t("미수금", "Unsettled balance"), amount(s.receivables)),
        field(t("실제 반대매매", "Actual forced sales"), amount(s.forced_sales)),
        field(t("미수금 대비", "Share of unsettled"), rate(s.forced_sales_pct))) :
        h("small", { class: "muted", text: t("아직 확인된 미수금 자료가 없습니다.", "Unsettled-balance data is not available yet.") }),
      h("small", { class: "muted", text: t("미수금은 결제일(T+2)까지 대금을 내지 못한 매수입니다. 끝내 못 내면 증권사가 주식을 강제로 팝니다(반대매매). 이 미수금에 대한 반대매매만 집계하며, 전체 강제매도를 뜻하지 않습니다.",
        "Unsettled balance: shares bought but not paid for by settlement (T+2). If still unpaid, the broker force-sells them. Counts only these forced sales, not all forced liquidations.") })),
    h("p", { class: "credit-sources muted" }, t("출처: 금융투자협회", "Source: KOFIA"), " · ",
      source("STATSCU0100000070", t("신용공여 잔고", "Credit balances")), " · ",
      source("STATSCU0100000060", t("증시자금추이", "Market funding")))
  ];
}

function renderMarketCredit(d) {
  $("#marketCredit").hidden = false;
  $("#marketCreditBody").replaceChildren(...marketCreditContent(d.retail).filter(Boolean));
  $("#shorts").hidden = !d.shorts;
  if (d.shorts) $("#shortsBody").replaceChildren(...shortsContent(d.shorts).filter(Boolean));
}

// ---------- 공매도·대차: 시장별 공매도 금액·거래대금 대비 비중(평소 = 직전 20거래일 평균) · 공매도 순보유잔고(T+2) · 대차잔고
const SHORT_SOURCE = "https://data.krx.co.kr/comm/srt/srtLoader/index.cmd?screenId=";
function shortsContent(s) {
  const rate = (v, signed = false) => v == null ? "—" : `${signed && v > 0 ? "+" : ""}${fmt(v, 1)}%`;
  const ppt = (v) => v == null ? "—" : `${v > 0 ? "+" : ""}${fmt(v, 2)}%p`;
  const money = (v) => v == null ? "—" : ccyOr(v, v >= 10000 ? t(`${fmt(v / 10000, 2)}조 원`, `₩${fmt(v / 10000, 2)}tn`) : t(`${fmt(v, 0)}억 원`, `₩${fmt(v / 10, 1)}bn`));
  const field = (label, text, cls) => h("div", null, h("dt", { text: label }), h("dd", { class: cls, text }));
  const line = (label, value) => h("div", { class: "credit-line" }, h("b", { text: label }), h("span", { class: "num", text: value }));
  const markets = (o) => ["KOSPI", "KOSDAQ"].filter((m) => o?.[m]);
  const tr = s.trades || {}, bal = s.balance || {}, lend = s.lending;
  const first = (o) => o[markets(o)[0]];
  const trade = (m) => {
    const x = tr[m], gap = x.avg20 == null ? null : x.share - x.avg20;
    return h("div", { class: "credit-balance" }, line(m, money(x.value)),
      h("dl", { class: "credit-stats" },
        field(t("거래대금 대비", "Share of turnover"), rate(x.share)),
        field(t("평소(20거래일)", "20-session avg"), rate(x.avg20)),
        field(t("평소보다", "Vs. average"), ppt(gap), tone(gap))),
      x.spark?.length > 1 ? spark(x.spark) : null);
  };
  const balance = (m) => {
    const x = bal[m];
    return h("div", { class: "credit-balance" }, line(m, money(x.value)),
      h("dl", { class: "credit-stats" },
        field(t("시가총액 대비", "Of market cap"), `${fmt(x.ratio, 2)}%`),
        field(t("5거래일", "5 sessions"), rate(x.w1, true), tone(x.w1)),
        field(t("20거래일", "20 sessions"), rate(x.m1, true), tone(x.m1))));
  };
  return [
    s.errors?.length ? h("p", { class: "muted small", role: "status", text: t(
      "일부 자료 갱신이 지연되어 마지막 정상 자료를 표시합니다. 각 기준일을 확인하세요. 30분 간격으로 재시도합니다.",
      "Some updates are delayed. Showing last available data; check each date. Retrying every 30 minutes.") }) : null,
    markets(tr).length ? h("div", null, h("div", { class: "credit-line" }, h("b", { text: t("공매도 거래", "Short selling") }), dataTime(first(tr).date)),
      h("small", { class: "muted credit-help", text: t("빌린 주식을 먼저 파는 거래입니다. 거래대금에서 차지하는 비중이 평소보다 높으면 하락에 거는 매도가 몰렸다는 뜻입니다.",
        "Selling borrowed shares to bet on a fall. A share of turnover above its recent average means bearish selling is crowding in.") }),
      ...markets(tr).map(trade),
      h("small", { class: "muted", text: t("추세선: 거래대금 대비 공매도 비중, 최근 최대 60거래일", "Trend: short selling as a share of turnover, up to 60 sessions") })) : null,
    markets(bal).length ? h("div", { class: "credit-side" },
      h("div", { class: "credit-line" }, h("b", { text: t("공매도 순보유잔고", "Net short positions") }), dataTime(first(bal).date)),
      h("small", { class: "muted credit-help", text: t("아직 갚지 않은 공매도 규모입니다. 보고 의무 때문에 거래일보다 이틀 늦게 나옵니다.",
        "Short positions still open. Reported with a two-session lag.") }),
      ...markets(bal).map(balance)) : null,
    lend ? h("div", { class: "credit-side" },
      h("div", { class: "credit-line" }, h("b", { text: t("대차잔고", "Stock lending balance") }), dataTime(lend.date)),
      h("small", { class: "muted credit-help", text: t("기관·외국인이 빌려 간 주식입니다. 공매도에 쓰일 수 있는 대기 물량으로 읽으며, 늘면 공매도 압력이 커질 수 있습니다.",
        "Shares borrowed by institutions and foreign investors — often read as ammunition for short selling. A rising balance can mean more short pressure ahead.") }),
      line(t("전체 종목", "All listed stocks"), money(lend.value)),
      h("dl", { class: "credit-stats" },
        field(t("전 거래일 대비", "Vs. prior session"), lend.d1 == null ? "—" : netText(lend.d1), tone(lend.d1)),
        field(t("5거래일", "5 sessions"), rate(lend.w1, true), tone(lend.w1)),
        field(t("20거래일", "20 sessions"), rate(lend.m1, true), tone(lend.m1))),
      lend.spark?.length > 1 ? spark(lend.spark) : null) : null,
    h("p", { class: "credit-sources muted" }, t("출처: ", "Sources: "),
      link(`${SHORT_SOURCE}MDCSTAT302`, null, t("한국거래소 공매도 종합포털", "KRX short-selling portal")), " · ",
      link(`${CREDIT_SOURCE}STATSCU0100000140`, null, t("금융투자협회 대차거래추이", "KOFIA stock lending")))
  ];
}

// ---------- 테마 지도: 테마별 대표 종목(평균 등락) · 오늘/1주/1개월
let themePeriod = "today";
function themeCard(th) {
  const key = themePeriod === "today" ? "change_pct" : themePeriod;
  const v = th[themePeriod];
  const stocks = [...th.stocks].filter((s) => s[key] != null).sort((a, b) => Math.abs(b[key]) - Math.abs(a[key])).slice(0, 3);
  return h("div", { class: "th" },
    h("div", { class: "th-h" }, h("b", { text: enOr(th.name, th.name_en) }), h("span", { class: `th-v ${tone(v)}`, text: pct(v) })),
    h("p", { class: "th-why", text: enOr(th.why, th.why_en) }),
    ...stocks.map((s) => link(stockUrl(s.code), { class: "th-s" }, h("span", { text: nameOf(s) }), h("span", { class: tone(s[key]), text: pct(s[key]) }))));
}
function renderThemes(d) {
  const th = d.themes || [];
  $("#themes").hidden = !th.length;
  if (!th.length) return;
  for (const b of document.querySelectorAll("#themeSeg button")) b.setAttribute("aria-selected", String(b.dataset.tp === themePeriod));
  $("#themeGrid").replaceChildren(...[...th].sort((a, b) => (b[themePeriod] ?? -99) - (a[themePeriod] ?? -99)).map(themeCard));
}

// ---------- 영어로 읽는 한국 뉴스(영어 화면에서만): 한국 언론 영문판 원문
function renderKrNews(d) {
  const items = (d.kr_en || {}).items || [];
  $("#krnews").hidden = language === "ko" || !items.length;
  if ($("#krnews").hidden) return;
  panelTime("#krnewsDate", d.kr_en.at, "수집");
  $("#krnewsList").replaceChildren(...items.slice(0, 10).map((x) => h("li", { class: "fi" },
    h("div", { class: "fi-top" }, h("span", { class: "ci-tag", text: x.source }), h("span", { class: "fi-d", text: ago(x.published, d.now) })),
    link(x.link, { class: "fi-sum" }, x.title))));
}

// ---------- 꼭 볼 뉴스 (국내 뉴스 묶음). 칸 이름은 시간대에 맞춰: 출근하면서 · 장중에 · 퇴근하면서 꼭 보자
const MUST = { MORNING: "출근하면서 꼭 보자", LIVE: "장중에 꼭 보자", EVENING: "퇴근하면서 꼭 보자", WEEKEND: "주말에 꼭 보자" };
function renderNews(d) {
  panelTime("#newsDate", d.briefing.clusters?.length ? d.briefing.at : null, "작성");
  const cs = d.briefing.clusters || [];
  $("#newsT").lastChild.textContent = t(MUST[d.mode] || "꼭 볼 뉴스") + (language !== "ko" && cs.length && !cs[0].headline_en ? " (Korean)" : "");
  $("#newsAi").hidden = d.briefing.clusters_by !== "ai";
  $("#newsList").replaceChildren(...cs.map((c) => {
    const [lead, ...rest] = c.articles || [];
    const tags = language !== "ko" && (c.tags_en || []).length ? c.tags_en : language !== "ko" && c.headline_en ? [] : c.tags || [];
    return h("article", { class: "ni" },
      link(lead && lead.link, { class: "ni-h", lang: langOf(c.headline, c.headline_en) }, enOr(c.headline, c.headline_en)),
      c.summary ? h("p", { class: "ni-sum", lang: langOf(c.summary, c.summary_en), text: enOr(c.summary, c.summary_en) }) : null,
      !c.summary && rest.length ? h("ul", { class: "ni-rel", lang: "ko" }, rest.slice(0, 2).map((a) => h("li", null, link(a.link, null, a.title), h("small", { text: a.source })))) : null,
      h("div", { class: "ni-meta" }, tags.map((tag) => h("span", { class: "tag", text: tag })), h("span", { lang: language, text: t(`기사 ${c.count}건`, `Articles: ${c.count}`) })));
  }));
}

// ---------- 해외 핵심 기사: 옆으로 넘겨 읽기 (같은 목록이면 다시 그리지 않아 읽던 자리 유지)
let worldSig = "";
function ago(iso, nowIso) {
  if (!iso) return "";
  const m = Math.max(0, Math.round((new Date(nowIso) - new Date(iso)) / 60000));
  return m < 60 ? t(`${m}분 전`, `${m}m ago`) : t(`${Math.floor(m / 60)}시간 전`, `${Math.floor(m / 60)}h ago`);
}
function storyCopy(a) {
  const koTitle = a.title_ko && (language === "ko" || !a.title);
  const koSummary = a.summary_ko && (language === "ko" || (!a.summary && !a.title));
  return { title: koTitle ? a.title_ko : a.title, titleLang: koTitle ? "ko" : "en",
    summary: koSummary ? a.summary_ko : a.summary, summaryLang: koSummary ? "ko" : "en" };
}
function renderWorld(d) {
  panelTime("#worldDate", d.updated?.world, "수집");
  const arts = (d.world || {}).articles || [];
  $("#world").hidden = !arts.length;
  $("#worldAi").hidden = language !== "ko" || (d.world || {}).by !== "ai";
  const sig = language + arts.map((a) => a.link + (a.title_ko || "")).join("|");
  if (sig === worldSig) {
    document.querySelectorAll("#stories .st-time").forEach((el) => { el.textContent = ago(el.dataset.at, d.now); });
    return;
  }
  worldSig = sig;
  const track = $("#stories");
  track.replaceChildren(...arts.map((a) => {
    const copy = storyCopy(a);
    return link(a.link, { class: "story" },
    h("div", { class: "st-top" },
      h("span", { class: "st-src", text: a.source }),
      h("span", { class: "st-time", "data-at": a.published || "", text: ago(a.published, d.now) }),
      a.also && a.also.length ? h("span", { class: "st-also", title: t(`${a.also.join(", ")}도 보도`, `Also covered by ${a.also.join(", ")}`), text: t(`${a.also.length + 1}곳 보도`, `${a.also.length + 1} sources`) }) : null),
    h("h3", { lang: copy.titleLang, text: copy.title }),
    copy.titleLang === "ko" && a.title ? h("p", { class: "st-orig", lang: "en", text: a.title }) : null,
    copy.summary ? h("p", { class: "st-sum", lang: copy.summaryLang, text: copy.summary }) : null,
    language === "ko" && a.why_ko ? h("p", { class: "st-why", text: a.why_ko }) : null,
    h("span", { class: "st-go", text: t("원문 ↗", "Read original ↗") }));
  }));
  track.scrollLeft = 0;
  syncStories();
}
function storyStep() {
  const track = $("#stories"), c = track.firstElementChild;
  return c ? c.getBoundingClientRect().width + (parseFloat(getComputedStyle(track).columnGap) || 0) : track.clientWidth;
}
function syncStories() {
  const track = $("#stories"), n = track.children.length;
  const end = track.scrollLeft + track.clientWidth >= track.scrollWidth - 2;
  const i = end ? n : Math.min(n, Math.round(track.scrollLeft / storyStep()) + 1);
  $("#stCount").textContent = n ? `${i}/${n}` : "";
  $("#stPrev").disabled = track.scrollLeft <= 2;
  $("#stNext").disabled = end;
}
function goStory(dir) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  $("#stories").scrollBy({ left: dir * storyStep(), behavior: still ? "auto" : "smooth" });
}

// ---------- 주요 일정
function when(e) {
  const [y, m, d] = e.date.split("-").map(Number);
  // 시각이 정해진 일정은 해외에서 보는 사람에게 그 사람 시각도('새벽'·'밤'처럼 말로 된 시각은 그대로)
  const local = /^\d{2}:\d{2}$/.test(e.time_kst || "") ? localClock(kstDate(e.date, e.time_kst)) : "";
  if (language !== "ko") {
    const date = new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
    return e.time_kst ? `${date} · ${t(e.time_kst)} KST${local ? ` (${local})` : ""}` : date;
  }
  const day = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${m}/${d}(${day}) ${e.time_kst || ""}${local ? ` (${local})` : ""}`.trim();
}
// 경제 일정(별 3개)과 주요 기업 실적을 한 줄로(서버가 날짜·시각 순으로 묶어 준다). 예전 서버면 경제 일정만
const calEvents = (d) => d.schedule || (d.checkpoints || []).map((e) => ({ ...e, kind: "macro" }));
const earnTag = (e) => (e.kind === "earnings" ? (e.country === "KR" ? t("국내 실적", "Korean earnings") : t("미국 실적", "US earnings"))
  : e.kind === "index" ? (e.tag === "holiday" ? t("휴장", "Market closed") : t("지수 이벤트", "Index event")) : "");
const eventTitle = (e) => language !== "ko" ? enOr(e.title, e.title_en || (e.kind === "earnings" && e.ticker ? `${e.ticker} earnings` : t(e.title))) : e.title;
const beaCalendarNote = (d) => d.bea_calendar_status?.state === "unavailable"
  ? t("BEA GDP·PCE 일정 확인 불가. 원문에서 확인하세요.", "BEA GDP/PCE calendar unavailable. Check the source.")
  : d.bea_calendar_status?.state === "stale"
    ? t("BEA GDP·PCE 일정 갱신 지연. 변경 여부를 확인하세요.", "BEA GDP/PCE calendar refresh delayed. Check for changes.") : "";
function economicCalendar(d) {
  const c = d.economic_calendar;
  if (!c || c.state === "disabled") return null;
  const warnings = {
    missing_key: t("경제지표 API 키가 설정되지 않았습니다.", "Economic calendar API key is not configured."),
    unavailable: t("경제지표를 가져오지 못했습니다.", "Economic calendar data is unavailable."),
    stale: t("경제지표 갱신이 지연되어 이전 자료를 표시합니다.", "Economic calendar refresh is delayed; showing previous data."),
  };
  const row = (e) => {
    const reference = e.reference || (e.reference_date || "").slice(0, 10) || "—";
    const forecast = e.forecast ?? "—", actual = e.actual ?? "—";
    const stamp = (value) => value ? stampText(value) : "—";
    return h("li", { class: "econ-row" },
      h("b", { text: `${e.country} · ${e.title}` }),
      h("small", { text: `${when(e)} · ${t("대상", "Period")}: ${reference}${e.unit ? ` · ${t("단위", "Unit")}: ${e.unit}` : ""}` }),
      h("span", { text: `${t("예상", "Consensus")}: ${forecast} · ${t("실제", "Actual")}: ${actual}` }),
      h("small", { text: `${t("예상 수집", "Forecast captured")}: ${stamp(e.forecast_at)} · ${t("실제 수집", "Actual captured")}: ${stamp(e.actual_at)}` }),
      e.source_name ? h("small", { text: `${t("발표처", "Release source")}: ${e.source_name}` }) : null);
  };
  const group = (title, items) => h("div", null, h("h4", { text: title }),
    ...(items.length ? [h("ol", null, ...items.slice(0, 6).map(row))]
      : [h("p", { class: "empty-note", text: t("자료 없음", "No data") })]));
  return h("section", { class: "econ-calendar", "aria-label": t("경제지표 예상과 실제", "Economic releases and consensus") },
    h("h3", { text: t("경제지표 예상과 실제", "Economic releases and consensus") }),
    h("p", { class: "ci-why" }, link("https://tradingeconomics.com/calendar", null, "Trading Economics"),
      ` · ${t("중요 지표·미 PCE · 미국·한국 · 시각 확정 일정만", "Key indicators and US PCE · US and Korea · confirmed times only")}`),
    warnings[c.state] ? h("p", { class: "empty-note", text: warnings[c.state] }) : null,
    c.at ? h("p", { class: "ci-why", text: `${t("마지막 수집", "Last fetched")}: ${stampText(c.at)}` }) : null,
    h("p", { class: "ci-why", text: t("예상은 발표 전 수집한 경제학자 합의치입니다. 실제는 최신값으로 수정될 수 있습니다.",
      "Consensus is captured before release. Actual is the latest value and may be revised.") }),
    group(t("예정", "Upcoming"), c.upcoming || []), group(t("최근 발표", "Recent releases"), c.recent || []));
}
let calKind = "all";
function renderCal(d) {
  for (const b of document.querySelectorAll("#calSeg button")) b.setAttribute("aria-selected", String(b.dataset.cal === calKind));
  const cps = calEvents(d).filter((e) => calKind === "all" || e.kind === calKind).slice(0, 8);
  const none = calKind === "earnings" ? t("30일 안에 날짜가 정해진 실적 발표가 없습니다", "No confirmed earnings dates in the next 30 days")
    : calKind === "index" ? t("30일 안에 지수 이벤트·휴장이 없습니다", "No index events or market holidays in the next 30 days") : t("일정 없음", "No events");
  $("#calList").replaceChildren(...(cps.length ? cps.map((e) => h("li", { class: "ci" },
    h("span", { class: `dday ${e.d_day <= 3 ? "soon" : ""}`, text: e.d_day === 0 ? "D-day" : `D-${e.d_day}` }),
    h("div", null,
      h("div", { class: "ci-when" }, when(e), earnTag(e) && h("span", { class: "ci-tag", text: earnTag(e) })),
      h("div", { class: "ci-t" }, link(e.source, null, eventTitle(e))), dataTime(e.calendar_as_of, "일정표 기준"),
      h("p", { class: "ci-why", lang: langOf(e.why, e.why_en), text: enOr(e.why, e.why_en) })))) : [h("li", { class: "empty-note", text: none })]));
  const note = beaCalendarNote(d);
  $("#calStatus").replaceChildren(...(note ? [note + " ", link("https://www.bea.gov/news/schedule", null, t("원문", "Source"))] : []));
  $("#calStatus").hidden = !note || (calKind !== "all" && calKind !== "macro");
  $("#economicCalendar").replaceChildren(...(calKind === "all" || calKind === "macro" ? [economicCalendar(d)].filter(Boolean) : []));
}
document.querySelectorAll("#calSeg button").forEach((b) => b.addEventListener("click", () => { calKind = b.dataset.cal; if (DATA) renderCal(DATA); }));

window.ptEconomicAdd = (id) => {
  if (!IND_BY[id]) return false;
  if (!isWatched(`ind:${id}`)) addWatch(indItem(id));
  return isWatched(`ind:${id}`);
};

// 못 읽은 출처 한 줄('코스피 수급: HTTPError', '해외 The Guardian: HTTPError')의 이름 부분만 옮긴다
const errText = (e) => language === "ko" ? e : String(e).replace("요청 제한 · 자동 재시도", "rate limited; retrying automatically").replace(/^영문 한국 뉴스 /, "Korean news in English: ").replace(/^해외 /, "World news: ").replace(/^실적\((국내|미국)\)/, (_, c) => `Earnings (${c === "국내" ? "Korea" : "US"})`).replace(/ (\d+)일 못 읽음/, " $1 days unavailable")
  .replace(/^([^:]+)(?=:)/, (label) => (/[가-힣]/.test(t(label)) ? "Data source" : t(label)));
function renderFoot(d) {
  const u = d.updated || {};
  $("#updated").textContent = `${t("시세", "Quotes")} ${hm(u.quotes)} · ${t("뉴스")} ${hm(u.news)} · ${t("브리핑")} ${hm(u.briefing)}${t("", " KST")}`;
  $("#sources").replaceChildren(`${t("출처")} `, ...d.sources.flatMap((s, i) => [i ? " · " : "", link(s.url, null, t(s.name))]));
  $("#aiNote").hidden = !aiUsed(d);
  $("#aiNote").textContent = t(AI_NOTE);
  const errorCount = (d.errors || []).length;
  $("#sourceStatus").hidden = !errorCount;
  if (!errorCount) $("#sourceStatus").open = false;
  $("#sourceStatusLabel").textContent = t(`데이터 수집 상태 (${errorCount})`, `Data collection status (${errorCount})`);
  $("#errors").textContent = (d.errors || []).length ? `${t("못 읽은 출처", "Unavailable sources")}: ${d.errors.map(errText).join(" / ")}` : "";
  const live = t("1분마다 갱신", "Updates every minute");
  // 해외에서 보면 한국 시각 옆에 내 시각도(머리줄이 길어져 날짜는 짧게)
  const day = AWAY ? new Date(d.now).toLocaleDateString(t("ko-KR", "en-US"), { month: "short", day: "numeric", timeZone: "Asia/Seoul" }) : localDay(d.now);
  $("#stamp").replaceChildren(`${day} ${hm(d.now)}${AWAY ? ` KST · ${localClock(new Date(d.now), false)}` : ""}`,
    LIVE && !d.stale ? h("span", { class: "live", title: live, "aria-label": live }) : "");
}

// 휴대폰(폭 640px 이하)의 간단 화면에선 PC 터미널(.app)이 숨어 있다(토스는 늘). 그때는 25개쯤 되는 PC 칸을 그리지 않고
// 미뤄 두었다가(pcStale) '전체 터미널 보기'·칸 주소(#)·화면이 넓어질 때 showPc()로 한 번에 그린다. 교역 지도 자료(약 150KB)도 그때 받는다
const PHONE = matchMedia("(max-width: 640px)");
let pcStale = false;
const pcShown = () => !TOSS && !(PHONE.matches && !document.documentElement.classList.contains("m-full"));
function renderPc(d) {
  pcStale = false;
  renderBrief(d); renderMacroNote(d); renderKorea(d); renderTickers(d); renderFG(d); renderSemi(d); renderMarket(d); renderKospiTargets(d);
  renderLife(d); renderEtf(d); renderHeat(); renderFlows(d);
  renderForeign(d); renderOvernight(d); renderFilings(d); renderValueup(d); renderSignals(d); renderMarketCredit(d); renderThemes(d); renderKrNews(d);
  renderWorld(d); renderNews(d); renderCal(d); renderFoot(d);
  if (!TOSS) $("#valueProp").append(dashViewControl());  // 칸 수는 모든 칸을 그린 뒤에 센다
  tabEmpty();
  $("#board").classList.add("board-ready");  // 자리 잡던 칸 높이(style.css)를 푼다
  if (!watchOnly && !TRADE_HOME.asked) loadTradeHome();
}
function showPc() {
  if (pcStale && DATA) renderPc(DATA);
}
PHONE.addEventListener("change", () => { if (pcShown()) showPc(); });
// saved = 다른 페이지에서 막 받아 둔 시세(keptJSON)로 먼저 그리는 것: 관심 시세는 새로 묻지 않는다(곧 load()가 다시 그린다)
function render(d, languageChange = false, saved = false) {
  // 연준 금리를 못 읽은 때 서버는 국채만 us_rates_partial로 보낸다(예전 화면 호환). 새 화면은 같은 칸으로 쓴다
  if (d.life && !d.life.us_rates && d.life.us_rates_partial) d = { ...d, life: { ...d.life, us_rates: d.life.us_rates_partial } };
  DATA = d;
  setFxFrom(d);  // 금액이 든 칸을 그리기 전에(수급·신용 칸은 외국인 칸보다 먼저 그린다)
  if (watchOnly) {
    $("#watchLoad").textContent = d.stale || !LIVE ? t("저장된 시세입니다.", "Showing a saved market snapshot.") : "";
    if (languageChange || saved) renderWatch(); else refreshWatch(true);
    return;
  }
  if (!heatMarket) heatMarket = d.heatmap_default || "KR";
  // 휴대폰 간단 화면에선 PC 칸이 숨어 있으니 그리지 않는다(대시보드 묶음의 시세 칸만). 주소에 칸 이름(#)이 있으면 그 칸을 열어야 해서 그린다
  if (pcShown() || (!render.done && !TOSS && location.hash.length > 1)) renderPc(d);
  else { renderTickers(d); pcStale = true; }
  if (languageChange || saved) renderWatch(); else refreshWatch(true);
  // 누적 방문자: PC 바닥글과 휴대폰·토스 화면이 같이 쓴다(PC 칸을 미룬 때도 1분마다 갱신)
  if (d.visits) { VISITS = d.visits; showVisits(); }
  document.dispatchEvent(new CustomEvent("pt:economic-data", { detail: d }));
  if (typeof renderDisguise === "function") renderDisguise(d);  // 회사용 위장 화면(disguise.js)
  if (typeof renderMobile === "function") renderMobile(d, !languageChange);
  if (typeof renderLanding === "function") renderLanding(d);  // 첫 화면 시세 띠·대장주 칸(landing.js)
  if (!render.done) {  // 첫 화면: 주소의 #칸 이름이 있으면 그 칸, 없으면 브리핑을 고른 상태로
    render.done = true;
    if (!wantedRow() && !pickPanel(location.hash.slice(1), true)) navOn("brief");
  }
  // 주소의 행(#row-… · ?focus=…)은 저장본이 아니라 새로 받은 자료로 그린 뒤 한 번(곧 다시 그려져 하이라이트가 사라지지 않게)
  if (!saved && !render.focused && wantedRow()) {
    render.focused = true;
    requestAnimationFrame(() => { if (!focusRow(wantedRow())) navOn("brief"); });
  }
}

let retryTimer = null, loadFails = 0;
let loadStamp = "불러오는 중";
function showLoadState(stamp, message) {
  loadStamp = stamp;
  LOAD_MSG = message;
  $("#stamp").textContent = t(stamp);
  if (!TOSS) { $("#deskStatus").textContent = t(message); $("#deskStatus").removeAttribute("data-pending"); }
  if (watchOnly) { $("#watchLoad").textContent = t(message); return; }
  if (typeof renderMobile === "function") renderMobile(null);
}
async function load() {
  clearTimeout(retryTimer);  // 다시 시도 타이머는 하나만(503이 이어질 때 1분 갱신과 겹쳐 쌓이지 않게)
  try {
    const r = await getJSON(`${API}api/terminal`, { cache: "no-store" });
    if (r.ok) {
      LIVE = true; loadFails = 0;
      keepJSON("terminal", r.data);
      render(r.data);
      if (r.data.stale) retryTimer = setTimeout(load, 10000);  // 서버가 막 켜져 저장본을 줬다: 곧 새 자료로
      return;
    }
    if (r.status === 503) {
      if (!DATA) showLoadState("데이터 모으는 중", "데이터를 모으는 중입니다.");
      retryTimer = setTimeout(load, DATA ? 10000 : retryIn(loadFails++));
      return;
    }
  } catch (_) { /* 연결이 잠깐 끊겼거나(8초 넘게 답이 없으면 끊음) 정적 호스팅 */ }
  // 서버에서 한 번이라도 받았다면 잠깐 끊긴 것: 보던 화면을 두고 다음 1분 갱신에 다시 묻는다(예전 파일로 넘어가 갱신이 멈추지 않게)
  if (LIVE) return;
  // 정적 호스팅이면 data/terminal.json 한 장. 토스 묶음엔 그 파일이 없어 바로 아래로
  if (!TOSS) {
    try {
      const r = await fetch("data/terminal.json", { cache: "no-store" });
      if (r.ok) { LIVE = false; return render(await r.json()); }
    } catch (_) { /* 아래에서 알림 */ }
  }
  // 첫 연결부터 실패(배포·터널 재시작 중, 휴대폰이 잠깐 오프라인): 멈춘 화면으로 두지 않고 15초 뒤 다시 묻는다.
  // 토스에선 #stamp가 숨어 있어 휴대폰 화면에도 알린다
  if (!DATA) showLoadState("데이터를 불러오지 못했습니다.", "연결이 안 됩니다. 잠시 뒤 다시 시도합니다.");
  retryTimer = setTimeout(load, DATA ? 15000 : retryIn(loadFails++));
}

// ---------- 메뉴: 누른 칸으로 가고 그 칸 테두리와 왼쪽 메뉴의 해당 묶음을 강조한다.
// (3열 화면에선 칸 대부분이 첫 화면 안이라, 스크롤 위치로 메뉴를 켜면 누른 것과 다른 메뉴가 켜졌다)
function pickPanel(id, scroll = true) {
  const panel = id ? document.getElementById(id) : null;
  if (panel?.classList.contains("panel")) showPc();  // 휴대폰에서 칸 주소로 오면 미뤄 둔 PC 칸부터
  if (!panel || panel.hidden || !panel.classList.contains("panel")) return false;
  if (!dashAll && !panel.classList.contains("core")) setDashView(true, false);  // 핵심 밖 칸으로 가면 이번만 모든 칸
  if (!TOSS && !watchOnly && matchMedia("(max-width: 640px)").matches) document.documentElement.classList.add("m-full");
  // 아래 탭이 있는 폭에선 그 칸이 든 탭으로 먼저 바꾼다(안 그러면 숨은 칸이라 아무 일도 안 일어난다)
  if (NARROW.matches) { const t = tabFor(id); if (t && !t.classList.contains("on")) showTab(t, { top: false, url: false }); }
  document.querySelectorAll(".panel.picked").forEach((p) => p.classList.remove("picked"));
  panel.classList.add("picked");
  navOn(id);
  if (scroll) {
    const r = panel.getBoundingClientRect(), top = ($(".ws-nav") || $(".topbar")).getBoundingClientRect().bottom;
    const still = NARROW.matches || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (r.top < top + 4 || r.bottom > innerHeight - 8) panel.scrollIntoView({ block: "start", behavior: still ? "instant" : "smooth" });
  }
  history.replaceState(null, "", `#${id}`);
  return true;
}
// ---------- 표 행으로 바로 가기: 주소 #row-kospi · ?focus=row-kospi(또는 ?focus=kospi), 노트의 인용 링크.
// 그 행이 든 칸을 먼저 열고(휴대폰 간단 화면이면 그 탭, 없으면 전체 터미널) 부드럽게 가운데로 옮긴 뒤 1.8초 은은하게 밝힌다
const ROW_FLASH_MS = 1800;
function rowPanel(id) {
  if (/-flow$/.test(id)) return "flows";
  if (id.startsWith("row-rate-")) return "rates";
  if (id.startsWith("row-foreign-")) return "foreign";
  return "market";
}
function flashRow(el) {
  el.classList.remove("row-flash");
  void el.offsetWidth;  // 같은 행을 다시 눌러도 처음부터
  el.classList.add("row-flash");
  clearTimeout(el._flash);
  el._flash = setTimeout(() => el.classList.remove("row-flash"), ROW_FLASH_MS);
}
function scrollToRow(el) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({ block: "center", behavior: still ? "instant" : "smooth" });
  flashRow(el);
}
// 휴대폰 간단 화면(#m): 시장 탭(전체)에 같은 행이 있으면 거기로. 없으면(수급·외국인 종목) 전체 터미널로
function focusPhoneRow(id) {
  if (typeof mGo !== "function" || !$("#m")) return false;
  let el = $(`#m [data-row="${id}"]`);
  if (!el) {
    mChip.market = "all";
    mGo("market");
    el = $(`#m [data-row="${id}"]`);
  }
  if (!el) return false;
  scrollToRow(el);
  return true;
}
// 주요 공시 칸으로(소개 화면의 'N건 주요 공시' 링크 · #filings 주소): 칸을 열고(핵심만 보기여도 핵심 칸이라 그대로,
// 좁은 폭이면 그 칸이 든 탭) 부드럽게 옮긴 뒤 잠깐 밝힌다. 휴대폰 간단 화면이면 뉴스 탭의 '공시' 칩으로
function openFilings() {
  if (!DATA) return false;
  const phone = !TOSS && PHONE.matches && !document.documentElement.classList.contains("m-full");
  if (phone && typeof mGo === "function" && $("#m")) {
    mChip.news = "filings";
    mGo("news");
    const el = $("#m .m-fil") || $("#m .m-empty");
    if (el) { history.replaceState(null, "", "#filings"); scrollToRow(el); return true; }
  }
  if (!pickPanel("filings", true)) return false;
  flashRow($("#filings"));
  return true;
}
document.addEventListener("pt:open-filings", openFilings);
// 통화를 바꾸면 금액이 든 칸을 모두 바로 다시 그린다. 아직 안 그린 PC 칸(휴대폰 간단 화면)은 showPc()가 그때의 통화로 그린다
document.addEventListener("pt:ccy", () => {
  if (!DATA || watchOnly || pcStale) return;
  renderMacroNote(DATA); renderKorea(DATA); renderFlows(DATA); renderForeign(DATA); renderMarketCredit(DATA);
});
function focusRow(id) {
  if (!/^row-[\w-]+$/.test(id || "") || !DATA) return false;
  const phone = !TOSS && PHONE.matches && !document.documentElement.classList.contains("m-full");
  if (phone && focusPhoneRow(id)) return true;
  const find = () => document.getElementById(id) || $(`#board [data-row="${id}"]`);
  // 금리 칸은 국내·미국을 버튼으로 바꿔 본다: 지금 안 보이는 쪽 행이면 그쪽으로
  if (id.startsWith("row-rate-")) {
    const side = id.startsWith("row-rate-us-") ? "US" : "KR";
    if (lifeC.rates !== side) { lifeC.rates = side; renderLife(DATA); }
  }
  if (!pickPanel(rowPanel(id), false)) return false;  // 칸 열기(휴대폰이면 전체 터미널·그 탭, 핵심만 보기면 모든 칸)
  const el = find();
  if (!el) return false;
  history.replaceState(null, "", `#${id}`);
  requestAnimationFrame(() => scrollToRow(el));
  return true;
}
function wantedRow() {
  if (location.hash.startsWith("#row-")) return location.hash.slice(1);
  const f = new URLSearchParams(location.search).get("focus") || "";
  return f ? (f.startsWith("row-") ? f : `row-${f}`) : "";
}
// 노트의 인용 링크(a[data-focus]): 주소만 바꾸고(새로 고쳐도 같은 행) 그 행으로
document.addEventListener("click", (e) => {
  const a = e.target.closest?.("a[data-focus]");
  if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return;
  e.preventDefault();
  focusRow(a.dataset.focus);
});

// ---------- Macro → Korea 노트(서버 macro_note.view): 이벤트·기준일 / 핵심 숫자 / 발표 뒤 한국 / 인용 행 링크
const cite = (row, ...kids) => (row ? h("a", { class: "mn-cite", href: `#${row}`, "data-focus": row }, ...kids) : h("span", null, ...kids));
function noteValue(f) {
  const v = f.value;
  if (v == null) return "—";
  if (f.unit === "range") return fedRange(v);
  if (f.unit === "krw") return t(`${fmt(v, 1)}원`, `₩${fmt(v, 1)}`);
  if (f.unit === "pct") return `${fmt(v, f.key === "us10y" ? 3 : 2)}%`;
  if (f.unit === "eok") return netText(v);
  return fmt(v);
}
function noteChange(f) {
  const c = f.change;
  if (c == null) return "";
  if (f.change_unit === "pct") return pct(c);
  if (f.change_unit === "pctp") return c === 0 ? t("동결", "unchanged") : pp(c, Math.abs(c) < 0.1 ? 3 : 2);
  return "";
}
function noteSince(sn) {
  if (!sn) return null;
  const parts = [cite(sn.kospi.row, t("코스피", "KOSPI"), " ", h("b", { class: tone(sn.kospi.change_pct), text: pct(sn.kospi.change_pct) }))];
  if (sn.usdkrw) parts.push(cite(sn.usdkrw.row, t("원/달러", "USD/KRW"), " ",
    h("b", { text: t(`${sn.usdkrw.change > 0 ? "+" : ""}${fmt(sn.usdkrw.change, 1)}원`, `${sn.usdkrw.change > 0 ? "+" : ""}${fmt(sn.usdkrw.change, 1)} won`) })));
  if (sn.foreign) parts.push(cite(sn.foreign.row, t("외국인 누적", "Foreign net, total"), " ", h("b", { class: tone(sn.foreign.sum), text: netText(sn.foreign.sum) })));
  const year = Number((DATA?.now || "").slice(0, 4));
  const span = t(`${shortDay(sn.from, year)} 종가 → ${shortDay(sn.to, year)} 종가 · ${sn.sessions}거래일`,
    `${shortDay(sn.from, year)} close → ${shortDay(sn.to, year)} close · ${sn.sessions} sessions`);
  return h("p", { class: "mn-since" }, h("b", { text: t("발표 뒤 한국", "Korea since") }), " ", h("small", { text: `(${span})` }), " ",
    ...parts.flatMap((x, i) => (i ? [" · ", x] : [x])));
}
let mNoteOpen = false;  // 휴대폰 노트를 이 페이지에서 펼쳤는지
function macroNote(d, cls = "") {
  const n = d.macro_note;
  if (!n) return null;
  const sn = n.since;
  const headline = sn ? `${t("코스피", "KOSPI")} ${pct(sn.kospi.change_pct)}${sn.usdkrw ? ` · ${t("원/달러", "USD/KRW")} ${sn.usdkrw.change > 0 ? "+" : ""}${fmt(sn.usdkrw.change, 1)}` : ""}` : "";
  const box = h("details", { class: `macro-note ${cls}`.trim(), "data-note": n.id },
    h("summary", null, h("span", { class: "mn-kicker", text: "Macro → Korea" }), h("b", { text: t(n.title, n.title_en) }),
      asOfTag(n.event_at, { label: "발표", cls: "mn-when" }), headline ? h("span", { class: "mn-head", text: headline }) : null),
    h("ul", { class: "mn-facts" }, n.facts.map((f) => h("li", null,
      cite(f.row, t(f.label, f.label_en)),
      f.by === "manual" ? null : h("span", { class: "mn-v" }, h("b", { text: noteValue(f) }),
        noteChange(f) ? h("span", { class: `c ${tone(f.change)}`, text: ` ${noteChange(f)}` }) : null),
      f.by === "manual"
        ? asOfTag(f.as_of, { label: "", required: true, cls: "mn-asof" })
        : asOfTag(f.as_of, { ...rowAsOf(d, f.key === "kospi" || f.key === "kospi_foreign_flow" ? "kr" : f.key === "usd_broad" ? "weekly" : "daily",
          { label: "", close: f.close }), required: true, cls: "mn-asof" })))),
    noteSince(sn),
    t(n.korea, n.korea_en) ? h("p", { class: "mn-korea", text: t(n.korea, n.korea_en) }) : null,
    h("p", { class: "mn-foot" }, t("숫자·기준일은 터미널 자료로 자동 · 이름을 누르면 그 행으로 · ", "Figures and dates come from the terminal's own data. Tap a name to jump to its row. "),
      link(n.source, null, t("발표 일정 출처", "Event source"))));
  // PC: 펴 둔 채로 시작(접으면 기억). 휴대폰 카드: 늘 접힌 채로 시작하고 제목 줄을 눌러야 펼친다.
  // 휴대폰 화면은 1분마다 다시 그리므로, 이번에 펼친 것은 이 페이지 안에서만 기억한다(새로 열면 다시 접힘)
  const phone = cls.includes("m-card");
  if (phone) box.open = mNoteOpen;
  else try { box.open = localStorage.getItem("pt.macroNote") !== "closed"; } catch (_) { box.open = true; }
  box.addEventListener("toggle", () => {
    if (phone) { mNoteOpen = box.open; return; }
    try { localStorage.setItem("pt.macroNote", box.open ? "open" : "closed"); } catch (_) { /* 저장 못 해도 지금은 바뀐다 */ }
  });
  return box;
}

// ---------- 칸 공유: 각 칸 머리의 공유 버튼 = 그 칸으로 바로 열리는 주소(#id) + 칸 이름·기준 시각·핵심 숫자 몇 개
const PANEL_SUMMARY = {
  market: (d) => (d.indices || []).filter((q) => ["KOSPI", "KOSDAQ", ".INX", ".IXIC"].includes(q.key))
    .map((q) => `${t(q.name)} ${fmt(q.value)} (${pct(q.change_pct)})`).join(" · "),
  flows: (d) => (d.flows || []).map((f) => `${t(f.market === "KOSPI" ? "코스피" : "코스닥")} ${t("외국인")} ${netText(f.foreign)} · ${t("기관")} ${netText(f.institution)} · ${t("개인")} ${netText(f.individual)}`).join("\n"),
  marketCredit: (d) => {
    const c = d.retail?.credit;
    return c?.value == null ? "" : t(`신용거래융자 잔고 ${ccyOr(c.value, `${fmt(c.value / 10000, 2)}조 원`)} (전 거래일 대비 ${netText(c.d1)}, ${c.date})`,
      `Margin loan balance ${ccyOr(c.value, `₩${fmt(c.value / 10000, 2)}tn`)} (vs. prior session ${netText(c.d1)}, ${c.date})`);
  },
  shorts: (d) => ["KOSPI", "KOSDAQ"].filter((m) => d.shorts?.trades?.[m]).map((m) => {
    const x = d.shorts.trades[m];
    return t(`${m} 공매도 ${ccyOr(x.value, `${fmt(x.value, 0)}억 원`)} · 거래대금의 ${fmt(x.share, 1)}% (평소 ${fmt(x.avg20, 1)}%, ${x.date})`,
      `${m} short selling ${ccyOr(x.value, `₩${fmt(x.value / 10, 1)}bn`)} · ${fmt(x.share, 1)}% of turnover (avg ${fmt(x.avg20, 1)}%, ${x.date})`);
  }).join("\n"),
};
function panelShareInfo(panel) {
  const title = (panel.querySelector(".ph :is(h1, h2)")?.textContent || "").trim();
  const at = DATA?.now ? `${DATA.now.slice(0, 16).replace("T", " ")} KST` : "";
  let summary = "";
  try { summary = DATA && PANEL_SUMMARY[panel.id] ? PANEL_SUMMARY[panel.id](DATA) : ""; } catch (_) { /* 숫자 없이 주소만 */ }
  return { title: `${title} · worker's terminal`, url: watchOnly ? shareUrl("./?view=watchlist", "") : shareUrl("/", `#${panel.id}`),
    text: [`${title}${at ? t(` (${at} 기준)`, ` (as of ${at})`) : ""}`, summary].filter(Boolean).join("\n") };
}
function mountPanelShare() {
  if (TOSS) return;
  document.querySelectorAll(".col .panel[id] > .ph").forEach((ph) => {
    if (ph.querySelector(".share-btn")) return;
    let act = ph.querySelector(":scope > .act");
    if (!act) ph.append(act = h("div", { class: "act" }));
    act.append(shareButton(() => panelShareInfo(ph.parentElement), { label: "이 칸 공유", labelEn: "Share this panel", cls: "icon-btn sm panel-share" }));
  });
}
// 메뉴 하나가 여러 칸을 맡는다(메뉴 = 묶음의 첫 칸). 지수 칩·관심 검색으로 고른 칸도 그 묶음 메뉴가 켜진다
const NAV_GROUP = { brief: ["brief", "korea", "koreaMore"], watch: ["watch"], market: ["market", "kospiTgt", "etf", "flows"], marketCredit: ["marketCredit", "shorts"], foreign: ["foreign", "filings", "overnight", "valueup"],
  fg: ["fg", "semi", "apt"], rates: ["rates", "prices", "signals"], heat: ["heat", "themes"], news: ["news", "world", "krnews", "filings"], cal: ["cal"] };
const homeSectionLinks = document.querySelectorAll('.home-nav a[href^="#"]');
function navOn(id) {
  homeSectionLinks.forEach((a) => {
    const on = (NAV_GROUP[a.getAttribute("href").slice(1)] || []).includes(id);
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current");
  });
}
homeSectionLinks.forEach((a) => a.addEventListener("click", (e) => {
  e.preventDefault();  // 묶음의 첫 칸이 자료가 없어 숨었으면 다음 칸으로
  (NAV_GROUP[a.getAttribute("href").slice(1)] || []).some((id) => pickPanel(id));
}));

// 아래 탭(휴대폰 '전체 보기'·좁은 태블릿): 진짜 탭처럼 누른 탭의 칸들만 보이고 맨 위부터.
// (예전엔 긴 페이지에서 스크롤만 해서, 눌러도 화면이 안 바뀐 것 같고 스크롤 위치에 따라 다른 탭이 켜졌다)
// 폭 경계 819px은 style.css의 .tabbar·.tab-off와 같은 값이어야 한다
const NARROW = matchMedia("(max-width: 819px)");
const watchOnly = document.documentElement.classList.contains("watch-only");
const tabFor = (id) => [...document.querySelectorAll(".tabbar a")].find((a) => a.dataset.for.split(" ").includes(id));
function showTab(a, { top = true, url = true } = {}) {
  if (!a) return;
  const ids = a.dataset.for.split(" ");
  document.querySelectorAll(".panel[id]").forEach((p) => p.classList.toggle("tab-off", !ids.includes(p.id)));
  document.querySelectorAll(".tabbar a").forEach((x) => {
    x.classList.toggle("on", x === a);
    if (x === a) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current");
  });
  tabEmpty();
  if (top) {
    if (!TOSS && NARROW.matches) a.closest(".tabbar").scrollIntoView({block: "start", behavior: "instant"});
    else window.scrollTo({top: 0, behavior: "instant"});
  }
  if (url) history.replaceState(null, "", a.getAttribute("href"));  // 새로 고쳐도 같은 탭
}
// 고른 탭의 칸이 자료가 없어 모두 숨었으면 빈 화면 대신 한 줄 안내
function tabEmpty() {
  const a = document.querySelector(".tabbar a.on");
  $("#tabEmpty").hidden = !DATA || !a || a.dataset.for.split(" ").some((id) => { const p = document.getElementById(id); return p && !p.hidden; });
}
// 처음 열 때·폭이 좁아질 때: 주소의 칸이 든 탭(없으면 브리핑). 주소는 그대로 둔다(render가 읽는다)
function syncTabs() {
  if (NARROW.matches) showTab(tabFor(watchOnly ? "watch" : location.hash.slice(1))
    || document.querySelector(".tabbar a"), { top: false, url: false });
}
NARROW.addEventListener("change", syncTabs);
if (!TOSS && !watchOnly) window.addEventListener("hashchange", () => {
  if (location.hash.startsWith("#row-")) { focusRow(location.hash.slice(1)); return; }
  if (location.hash) { pickPanel(location.hash.slice(1)); return; }
  document.documentElement.classList.remove("m-full");
  document.querySelector(".panel.picked")?.classList.remove("picked");
  syncTabs();
  navOn("brief");
});
document.querySelectorAll(".tabbar a").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); showTab(a); }));

mountIcons();
mountPanelShare();
document.addEventListener("pt:language", () => {
  renderTradeHome();
  renderDemo();
  if (DATA) render(DATA, true);
  else showLoadState(loadStamp, LOAD_MSG);
});
// 위쪽 검색: 고르면(누르기·Enter) 그 종목 화면으로. 관심 넣기는 줄 오른쪽 '+ 관심' 버튼이 따로 한다.
// 지표는 대시보드의 그 줄로, 종목 화면이 없는 해외 종목·줄이 없는 지표는 예전처럼 관심에 넣고 관심 칸으로
function openFromSearch(it) {
  const url = stockUrl(it.code);
  if (url) { location.href = url; return; }
  const row = it.kind === "ind" && ROW_OF[it.code.slice(4)];
  if (row && focusRow(row)) return;
  if (!isWatched(it.code)) watchToast(watchFromSearch(it), nameOf(it));
  pickPanel("watch");
}
// 검색 줄의 '+ 관심' 버튼: 넣거나 뺀다(결과 → 토스트)
function watchFromSearch(it) {
  if (isWatched(it.code)) { removeWatch(it.code); return "removed"; }
  if (WATCH.length >= WMAX) return "full";
  addWatch(it);
  return isWatched(it.code) ? "added" : "failed";
}
bindSearch($("#q"), $("#qResults"), openFromSearch, searchInd, "", { watch: { has: (it) => isWatched(it.code), toggle: watchFromSearch } });
bindSearch($("#watchInput"), $("#watchResults"), addWatch, searchInd);
$("#watchAdd").addEventListener("click", () => toggleWatchSearch($("#watchSearch").hidden));
$("#watchEdit").addEventListener("click", () => setWatchEditing(!watchEditing));
if (watchOnly) bindWatchTouch();
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) && !$("#topSearch").hidden
      && getComputedStyle($("#topSearch")).display !== "none") { e.preventDefault(); $("#q").focus(); }
});
$("#stPrev").addEventListener("click", () => goStory(-1));
$("#stNext").addEventListener("click", () => goStory(1));
$("#stories").addEventListener("scroll", () => requestAnimationFrame(syncStories), { passive: true });
$("#stories").addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); goStory(e.key === "ArrowRight" ? 1 : -1); }
});
window.addEventListener("resize", syncStories);
for (const m of ["KR", "US"]) $(`#tab${m}`).addEventListener("click", () => { heatMarket = m; if (DATA) renderHeat(); });
document.querySelectorAll("#heatCur button").forEach((b) => b.addEventListener("click", () => { heatCur = b.dataset.cur; if (DATA) renderHeat(); }));
document.querySelectorAll("#foreignSeg button").forEach((b) => b.addEventListener("click", () => { foreignPeriod = b.dataset.fp; if (DATA) renderForeign(DATA); }));
document.querySelectorAll("#valueSeg button").forEach((b) => b.addEventListener("click", () => { valueSort = b.dataset.vs; if (DATA) renderValueup(DATA); }));
document.querySelectorAll("#themeSeg button").forEach((b) => b.addEventListener("click", () => { themePeriod = b.dataset.tp; if (DATA) renderThemes(DATA); }));
syncTabs();
$("#footContact").replaceWith(contactBox());
if (watchOnly) refreshWatch();
else if (!TOSS) renderWatch();
// 아래 메뉴로 다른 페이지에 갔다 돌아왔으면, 그때 받아 둔 시세부터 바로 그린다('저장된 자료'로 표시,
// 실시간 점은 안 켠다). 새 자료는 늘 하던 대로 load()가 받아 다시 그린다. 이 뒤에 불리는 mobile.js·landing.js도 DATA로 그린다
// 소개 줄(한국 시장을 3분 안에 · 무료 · 핵심만/모든 칸)은 자료와 상관없어 먼저 채운다(자료가 오며 줄이 생겨 판이 밀리지 않게)
if (!TOSS && !watchOnly) $("#valueProp").replaceChildren(...valueHighlights(), dashViewControl());
{
  const kept = keptJSON("terminal");
  if (kept && !DATA) render({ ...kept, stale: true }, false, true);
}
load();
if (!watchOnly && !TRADE_HOME.asked && pcShown()) loadTradeHome();  // 휴대폰 간단 화면이면 renderPc가 부를 때 받는다
if (!TOSS && !watchOnly) {
  loadDemo();
  setInterval(() => { if (document.visibilityState === "visible") loadDemo(); }, 300000);
  addEventListener("pageshow", (e) => { if (e.persisted) loadDemo(); });           // 만든 뒤 '뒤로'로 돌아왔을 때
  addEventListener("storage", (e) => { if (e.key === PF_KEY) loadDemo(); });       // 다른 탭에서 만들거나 고쳤을 때
}
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(); }, 60000);
