"use strict";
// 휴대폰(폭 640px 이하) 전용 화면. 출퇴근길·짧은 틈에 1분 안에 읽을 것만 보여 준다.
//   오늘 = 브리핑(시장 온도·3줄) · 핵심 지수 4개 · 환율·금리 칩 · 심리 3개 · 관심(종목·지표) · 꼭 볼 이슈 3개 · 다음 일정
//   관심 · 시장 · 뉴스 탭은 떠 있는 알약 메뉴로. 전부 보고 싶으면 '전체 터미널 보기'(지금의 전체 판).
// 디자인은 designbookmark.com을 참고: 무채색 바탕, 큰 둥근 카드, 알약 칩, 화면 아래 떠 있는 알약 메뉴.
// app.js의 DATA · LIVE · WATCH · watchQuotes · addWatch · removeWatch · TEMP_TONE · md · mon · pp · when · calEvents · earnTag 를 같이 쓴다.
// 뉴스 탭의 '일정·실적' = 30일 안의 경제 일정 + 주요 기업 실적(토스 안에선 전체 터미널이 없어 여기서 다 본다).

let mTab = "today";
const mChip = { market: "all", news: "kr" };
const M_TABS = [["today", "오늘", "thermo"], ["watch", "관심", "star"], ["market", "시장", "chart"], ["news", "뉴스", "news"]];
const M_HELLO = { MORNING: "출근길 브리핑", LIVE: "장중 브리핑", EVENING: "퇴근길 브리핑", WEEKEND: "주말 브리핑" };
// 뉴스 이름은 시간대에 맞춰서
const M_MUST = { MORNING: "출근하면서 꼭 보자", LIVE: "장중에 꼭 보자", EVENING: "퇴근하면서 꼭 보자", WEEKEND: "주말에 꼭 보자" };
// 영어 화면인데 이슈 묶음에 영어판이 없으면(AI가 못 쓴 때) 한국어라고 알린다
const mustTitle = (d) => t((d && M_MUST[d.mode]) || "꼭 볼 뉴스")
  + (language !== "ko" && ((d?.briefing?.clusters || [])[0] || { headline_en: 1 }).headline_en ? "" : t("", " (Korean)"));

const mChg = (v, text) => h("span", { class: `m-chg ${tone(v)}`, text: text ?? pct(v) });
const mBand = (label) => h("span", { class: `m-band ${TEMP_TONE[label] || "flat"}`, text: t(label || "-") });
const mHead = (title, more, ai) => h("div", { class: "m-h" }, h("h2", null, t(title), ai ? mAi() : null), more || null);
const mAi = (text = "AI") => h("span", { class: "m-ai", title: t("생성형 AI가 쓴 글", "AI-generated content"), text: t(text) });
const mMore = (label, tab) => h("button", { type: "button", class: "m-more", onclick: () => mGo(tab) }, t(label), icon("chevR"));
// chg가 null이면 값이 등락 칸까지 쓴다(미국 기준금리 '3.75~4.00%'처럼 긴 값이 이름을 가리지 않게)
// at = 기준일(app.js rowAsOf 규칙으로 '지연'까지). fav 키에 PC 표와 같은 행이 있으면 data-row(노트 링크·#row-…가 찾는다)
function mRow(name, sub, value, chg, url, fav, at, asOfOpts) {
  const kids = [h("span", { class: "m-rn" }, h("b", { text: t(name) }), sub ? h("small", { text: t(sub) }) : null,
    asOfOpts ? asOfTag(at, { label: "", required: true, ...asOfOpts }) : dataTime(at)),
    h("span", { class: chg == null ? "m-rv m-rv-wide" : "m-rv", text: value }), chg];
  const row = url ? link(url, { class: "m-row" }, ...kids) : h("div", { class: "m-row" }, ...kids);
  if (fav && ROW_OF[fav]) row.dataset.row = ROW_OF[fav];
  if (!fav) return row;
  // ☆ 누르면 관심에 넣고 빼기(지표)
  const on = isWatched(`ind:${fav}`);
  const label = t(IND_BY[fav]?.name || name);
  return h("div", { class: "m-favrow" }, row, h("button", { type: "button", class: `m-star${on ? " on" : ""}`, "aria-pressed": String(on),
    "aria-label": t(`${label} 관심${on ? "에서 빼기" : "에 넣기"}`, on ? `Remove ${label} from watchlist` : `Add ${label} to watchlist`), onclick: () => toggleInd(fav) }, icon("star")));
}
const mWatchRow = (w) => { const v = watchView(w); return mRow(v.name, v.sub, v.value, v.chg ? h("span", { class: `m-chg ${v.tone}`, text: v.chg }) : null, v.url, null, v.at); };
// ---------- 같이 보기 묶음(app.js BUNDLES). 카드 하나 = 이름 · 지표 2~3개 · 왜 같이 보나 · 지난 30일 기록 · 관심에 넣기
let mBMsg = null, mBTimer = null;  // 묶음 넣기 결과 한 줄 {at: 어느 버튼, text}
function mSay(at, text) {
  mBMsg = { at, text };
  renderMobile(DATA);
  clearTimeout(mBTimer);
  // 3초 뒤 지운다. 입력 칸에 커서가 있으면 자동 다시 그리기를 건너뛰므로 글줄은 직접 뗀다
  mBTimer = setTimeout(() => { mBMsg = null; document.querySelectorAll("#m [data-bmsg]").forEach((e) => e.remove()); renderMobile(DATA, true); }, 3000);
}
const mGoPair = () => { mChip.market = "pair"; mGo("market"); };
function mBundle(b, d, title) {
  const ms = b.ids.map((id) => bMember(id, d)).filter(Boolean), co = coMove(b, d);
  const canAdd = b.ids.some((id) => IND_BY[id] && !isWatched(`ind:${id}`));
  return h("article", { class: "m-card m-bundle" },
    title ? mHead(title, h("button", { type: "button", class: "m-more", onclick: mGoPair }, t("전체"), icon("chevR"))) : null,
    h("h3", { text: t(b.name) }),
    h("div", { class: "m-bms" }, ms.map((m) => h("div", { class: "m-bm" }, h("small", { text: t(m.name) }),
      h("b", { class: m.chg ? null : `m-chg ${m.tone}`, text: m.value }), m.chg ? h("span", { class: `m-chg ${m.tone}`, text: t(m.chg) }) : null, dataTime(m.at)))),
    h("p", { class: "m-bwhy", text: t(b.why) }),
    co ? h("p", { class: "m-bstat", text: co.text }) : null,
    h("div", { class: "m-bact" },
      mBMsg && mBMsg.at === b.id ? h("small", { role: "status", "data-bmsg": true, text: mBMsg.text })
        : canAdd ? h("button", { type: "button", class: "m-more", onclick: () => mSay(b.id, addBundle(b)) }, icon("star"), t("관심에 묶음 넣기", "Add group to watchlist"))
          : h("small", { text: t("관심에 모두 있습니다", "All on your watchlist") })));
}

function mChips(kind, items) {
  return h("div", { class: "m-chips", role: "tablist" }, items.map(([k, label]) => h("button", { type: "button", role: "tab",
    "aria-selected": String(mChip[kind] === k), onclick: () => { mChip[kind] = k; renderMobile(DATA); } }, t(label))));
}

// ---------------------------------------------------------------- 외국인 눈으로(app.js renderForeign·renderOvernight와 같은 자료)

function mUsdCard(d) {
  const u = d.usd_view;
  if (!u) return null;
  return h("article", { class: "m-card" }, mHead("달러로 본 지수"),
    h("div", { class: "m-list" }, u.rows.map((r) => mRow(r.name, `${t("원화", "KRW")} ${pct(r.krw)} · ${t("환율 효과", "FX")} ${pp2(r.fx_effect)}`,
      t("달러 기준", "in USD"), mChg(r.usd), null, null, r.as_of))),
    h("p", { class: "m-aicap", text: t(`원/달러 ${fmt(u.fx.value, 1)}원 (${pct(u.fx.change_pct)}) · 원화가 강해지면 달러로 본 수익이 커집니다`,
      `USD/KRW ${fmt(u.fx.value, 1)} (${pct(u.fx.change_pct)}). A stronger won lifts returns in dollars.`) }));
}
// n개만(오늘 탭): EWY + 가장 크게 움직인 ADR. 머리줄의 '전체'는 시장 탭 '외국인'으로
function mOvernightCard(d, n) {
  const o = d.overnight;
  if (!o) return null;
  let rows = [o.ewy, ...(o.adrs || [])].filter(Boolean);
  if (n) rows = [rows[0], ...rows.slice(1).sort((a, b) => Math.abs(b.change_pct || 0) - Math.abs(a.change_pct || 0)).slice(0, n - 1)];
  const lead = rows[0];
  const more = n ? h("button", { type: "button", class: "m-more", onclick: () => { mChip.market = "foreign"; mGo("market"); } }, t("전체"), icon("chevR")) : null;
  return h("article", { class: "m-card" }, mHead("밤사이 미국에서 본 한국", more),
    h("small", { class: "m-sub", text: lead.status === "OPEN" ? t("미국 거래 중", "US market open") : t(`미국 ${md(lead.as_of)} 마감`, `US close ${md(lead.as_of)}`) }),
    h("div", { class: "m-list" }, rows.map((a) => mRow(a.ticker === "EWY" ? t("EWY · MSCI 한국 ETF", "EWY · MSCI Korea ETF") : nameOf(a), a.ticker === "EWY" ? "" : a.ticker,
      `$${fmt(a.price)}`, mChg(a.change_pct), a.url))),
    h("p", { class: "m-aicap", text: krHoursText(d.now.slice(0, 10)) }));
}
// 통화 고르기는 한 번만 만들어 다시 그릴 때마다 옮겨 붙인다(누른 버튼이 사라지지 않게)
const M_CCY = ccyToggle();
function mForeignCard(d) {
  const f = d.foreign;
  if (!f) return null;
  const by = [...f.rows].sort((a, b) => b.net - a.net);
  const row = (r) => mRow(nameOf(r), r.hold != null ? t(`외국인 보유 ${r.hold.toFixed(1)}%`, `foreign-owned ${r.hold.toFixed(1)}%`) : "", "", mChg(r.net, netText(r.net)), r.url);
  return h("article", { class: "m-card" }, mHead("외국인 순매수·순매도"), dataTime(ymd8(f.date), "수급 기준"), M_CCY,
    h("small", { class: "m-sub", text: t("순매수 상위", "Top foreign buying") }), h("div", { class: "m-list" }, by.filter((r) => r.net > 0).slice(0, 5).map(row)),
    h("small", { class: "m-sub", text: t("순매도 상위", "Top foreign selling") }), h("div", { class: "m-list" }, by.reverse().filter((r) => r.net < 0).slice(0, 5).map(row)),
    h("p", { class: "m-aicap", text: t("코스피 시가총액 상위 50종목", "Top 50 KOSPI stocks by market cap") }));
}

function mValueCard(d) {
  const v = d.valuation;
  const rows = [...v.rows].filter((r) => r.pbr != null).sort((a, b) => a.pbr - b.pbr).slice(0, 5);
  const ret = v.rows.filter((r) => r.returns.length).sort((a, b) => b.returns[0].date.localeCompare(a.returns[0].date)).slice(0, 5);
  const row = (r) => mRow(nameOf(r), `PER ${xTimes(r.per)} · ${t("배당", "yield")} ${r.div == null ? "-" : `${fmt(r.div, 2)}%`}`, `PBR ${xTimes(r.pbr)}`, null, stockUrl(r.code));
  return h("article", { class: "m-card" }, mHead("밸류업·주주환원"),
    h("p", { class: "m-aicap", text: t(`상위 50 PBR ${xTimes(v.pbr)} · PER ${xTimes(v.per)} · 배당 ${v.div == null ? "-" : `${fmt(v.div, 2)}%`} · PBR 1배 미만 ${v.below_book}종목`,
      `Top-50 P/B ${xTimes(v.pbr)} · P/E ${xTimes(v.per)} · yield ${v.div == null ? "-" : `${fmt(v.div, 2)}%`} · ${v.below_book} below book`) }),
    h("small", { class: "m-sub", text: t("PBR 낮은 순", "Lowest P/B") }), h("div", { class: "m-list" }, rows.map(row)),
    ret.length ? h("small", { class: "m-sub", text: t("최근 주주환원 공시", "Recent shareholder-return filings") }) : null,
    ret.length ? h("div", { class: "m-list" }, ret.map((r) => mRow(nameOf(r), r.returns.map((x) => `${enOr(x.kind_ko, x.kind_en)} ${md(ymd8(x.date))}`).join(" · "),
      "", null, stockUrl(r.code)))) : null);
}
function mExportsCard(d) {
  const rel = d.exports.releases.slice(0, 3), top = rel[0], note = language !== "ko" ? top.summary_en : top.summary_ko;
  return h("article", { class: "m-card" }, mHead(t("수출(관세청 잠정치)", "Exports (customs, preliminary)"), null, !!note && top.by === "ai"),
    h("div", { class: "m-list" }, rel.map((e) => mRow(exportPeriod(e), t(`일평균 ${pct(e.daily_avg_yoy)}`, `per day ${pct(e.daily_avg_yoy)}`), usdBn(e.exports), mChg(e.exports_yoy), e.url))),
    note ? h("p", { class: "m-aicap", text: note }) : null);
}

// ---------------------------------------------------------------- 오늘

function mToday(d) {
  const b = d.briefing || {}, temp = b.temperature || {}, L = d.life || {};
  const order = d.mode === "MORNING" ? [".INX", ".IXIC", "KOSPI", "KOSDAQ"] : ["KOSPI", "KOSDAQ", ".INX", ".IXIC"];
  const idx = order.map((k) => d.indices.find((q) => q.key === k)).filter(Boolean);
  const usd = (L.fx || []).find((q) => q.key === "usdkrw");  // 달러를 못 받은 날엔 첫 줄이 엔이라 키로 찾는다
  const broadUsd = L.usd_broad;
  const chips = [usd && { name: "달러", value: `${fmt(usd.value, 1)}${t("원", " KRW")}`, v: usd.change_pct, url: usd.url, at: usd.as_of },
    broadUsd && { name: "미 연준 광의 달러지수", value: fmt(broadUsd.value, 1), v: broadUsd.change_pct, url: broadUsd.url, at: broadUsd.as_of },
    ...macroOf(d).filter((q) => q.key !== "usdkrw").map((q) => ({ name: q.name, value: quoteValue(q), v: q.key === "us10y" ? q.change : q.change_pct,
      text: q.key === "us10y" ? q.change_text : null, url: q.url, at: q.as_of }))].filter(Boolean);
  const fg = L.fear_greed, sm = L.semi, us = d.us;
  const week = d.mode === "WEEKEND" ? ((d.week || {}).indices || []) : [];  // 주말엔 미국장 줄 대신 한 주 등락
  const out = [], change = briefChange(b), lines = briefLines(b);

  out.push(h("div", { class: "value-prop" }, ...valueHighlights()));
  out.push(h("article", { class: "m-card m-hero" },
    h("div", { class: "m-temp" }, h("span", { class: `m-num${temp.score == null ? " pending" : ""}`, text: temp.score ?? pendingText() }),
      h("div", null, h("div", { class: "m-tags" }, mBand(b.label), briefAi(b) ? mAi("AI 요약") : null), h("small", { text: t("시장 온도 · 100점 만점") }), dataTime(b.at, "작성"))),
    temp.score == null ? null : h("div", { class: "m-bar", "aria-hidden": "true" }, h("span", { style: `left:${temp.score}%` })),
    change ? h("p", { class: "brief-change", text: change }) : null,
    language !== "ko" && lines.lang === "ko" && lines.list.length ? h("small", { text: "Briefing in Korean" }) : null,
    h("ol", { class: "m-lines", lang: lines.lang }, lines.list.map((l) => h("li", { text: l }))),
    briefBasis(b),
    week.length ? h("p", { class: "m-us" }, h("b", { text: t("이번 주") }), ...week.flatMap((q) => [" · ", `${t(q.name)} `, mChg(q.change_pct)]))
      : us && d.mode !== "MORNING" && d.mode !== "WEEKEND" ? h("p", { class: "m-us" }, h("b", { text: us.open ? t("미국장 거래 중", "US market open") : t(`미국장 ${md(us.date)} 마감`, `US close: ${md(us.date)}`) }),
        ...us.indices.slice(0, 2).flatMap((q) => [" · ", `${t(q.name)} `, mChg(q.change_pct)])) : null));

  const note = macroNote(d, "m-card");  // Macro → Korea(접고 펴기, 이름을 누르면 시장 탭의 그 행으로)
  if (note) out.push(note);
  // 영어 화면: 코스피·코스닥 칸에 달러 기준 등락도(외국인은 달러로 수익을 센다)
  const usdRow = (key) => language !== "ko" && (d.usd_view?.rows || []).find((r) => r.key === key);
  out.push(h("div", { class: "m-tiles" }, idx.map((q) => link(q.url, { class: "m-tile" },
    h("span", { class: "m-tn" }, t(q.name), q.status === "OPEN" ? h("i", { class: "m-live", title: t("거래 중") }) : null),
    h("b", { class: "m-tv", text: fmt(q.value) }), mChg(q.change_pct),
    usdRow(q.key) ? h("small", { class: "m-usd" }, "in USD ", h("span", { class: tone(usdRow(q.key).usd), text: pct(usdRow(q.key).usd) })) : null,
    spark(q.spark), dataTime(q.as_of)))));
  // 아침(간밤 미국장 뒤)·영어 화면: 밤사이 미국에서 거래된 한국(EWY·ADR)
  if (d.overnight && (d.mode === "MORNING" || language !== "ko")) out.push(mOvernightCard(d, 4));
  if (chips.length) out.push(h("div", { class: "m-pills" }, chips.map((c) => link(c.url, { class: "m-pill" },
    h("span", null, t(c.name), dataTime(c.at)), h("b", { text: c.value }), mChg(c.v, c.text)))));

  const gauges = [fg && ["공포탐욕", "CNN", fg.cnn, fg.cnn.fg_date], fg && ["실질 공포탐욕", "나스닥 100", fg.rfg[1], fg.as_of], sm && ["반도체", "공포탐욕", sm, sm.as_of]].filter(Boolean);
  if (gauges.length) out.push(h("article", { class: "m-card" }, mHead("투자 심리", mMore("자세히", "market")),
    h("div", { class: "m-gauges" }, gauges.map(([a, s, x, at]) => h("div", { class: "m-g" },
      h("span", { class: "m-gn", text: x.score }), mBand(x.band), h("small", null, h("b", { text: t(a) }), ` ${t(s)}`), dataTime(at))))));

  const tb = todayBundle(d);  // 오늘 가장 크게 같이 움직인 묶음 하나(날마다 바뀐다)
  if (tb) out.push(mBundle(tb, d, "같이 보면 좋은 지표"));

  out.push(h("article", { class: "m-card" }, mHead("관심", mMore(WATCH.length ? "편집" : "추가", "watch")),
    WATCH.length ? h("div", { class: "m-list" }, WATCH.map(mWatchRow))
      : h("button", { type: "button", class: "m-cta", onclick: () => mGo("watch") }, icon("star"), t("종목·지표를 관심에 넣기", "Add a stock or indicator"))));

  const issues = (b.clusters || []).slice(0, 3);
  // '뉴스'는 늘 국내 이슈로(뉴스 탭에서 일정·실적을 보고 왔어도)
  const toNews = h("button", { type: "button", class: "m-more", onclick: () => { mChip.news = "kr"; mGo("news"); } }, t("뉴스"), icon("chevR"));
  if (issues.length) out.push(h("article", { class: "m-card" }, mHead(mustTitle(d), toNews, b.clusters_by === "ai"),
    dataTime(b.at, "작성"),
    h("ol", { class: "m-issues" }, issues.map((c) => h("li", { lang: langOf(c.headline, c.headline_en) },
      link(((c.articles || [])[0] || {}).link, null, enOr(c.headline, c.headline_en)))))));

  // 주말·미국장이 쉰 출근 시간엔 다음 주(이번 주) 일정을 모두(실적 포함). 평소엔 가장 가까운 경제 일정과
  // 가장 가까운 큰 실적(별 3개) 하나씩
  const we = d.week_events && (d.week_events.events || []).length ? d.week_events : null;
  const nextRow = (e) => [h("span", { class: `m-dday ${e.d_day <= 3 ? "soon" : ""}`, text: e.d_day === 0 ? "D-day" : `D-${e.d_day}` }),
    h("span", { class: "m-nt" }, h("b", { text: eventTitle(e) }), h("small", { text: [when(e), earnTag(e)].filter(Boolean).join(" · ") }), dataTime(e.calendar_as_of, "일정표 기준"))];
  const allCal = h("button", { type: "button", class: "m-more", onclick: () => { mChip.news = "cal"; mGo("news"); } }, t("전체"), icon("chevR"));
  const evCard = (title, evs) => h("article", { class: "m-card" }, mHead(title, allCal),
    h("div", { class: "m-evs" }, evs.map((e) => link(e.source, { class: "m-next" }, ...nextRow(e)))));
  const cal = calEvents(d);
  const near = [cal.find((e) => e.kind === "macro"), cal.find((e) => e.kind === "earnings" && e.stars >= 3)].filter(Boolean)
    .sort((a, b) => a.d_day - b.d_day);
  // 늘 머리줄의 '전체'로 뉴스 탭 '일정·실적'에 갈 수 있게(토스 안에선 전체 일정을 보는 유일한 길)
  if (we) out.push(evCard(t(`${we.label} 일정`, { "다음 주": "Next week's events", "이번 주": "This week's events" }[we.label] || "Next big event"), we.events.slice(0, 4)));
  else if (near.length) out.push(evCard("다음 일정", near));

  out.push(fullTerminalButton());
  return out;
}

// ---------------------------------------------------------------- 관심

function mWatch() {
  const input = h("input", { type: "search", placeholder: LIVE ? t("종목·지표 검색 (예: 삼성전자, 환율)", "Search stocks or indicators (e.g. USD)") : t("지표 검색 (예: 환율, 공포탐욕)", "Search indicators (e.g. fear, USD)"), autocomplete: "off", "aria-label": t("종목·지표 검색") });
  const results = h("ul", { class: "m-results", hidden: true });
  bindSearch(input, results, (it) => { input.blur(); addWatch(it); }, searchInd);
  const chips = indChips((it) => addWatch(it));
  return [
    h("div", { class: "m-search" }, icon("search"), input),
    results,
    chips.length ? h("div", { class: "m-indchips" }, h("small", { text: t("자주 찾는 지표") }), h("div", null, chips)) : null,
    TOSS ? null : h("div", { id: "mIndicatorPopularity", class: "m-card indicator-popularity" }),
    (() => {
      const bs = BUNDLES.filter((b) => b.ids.some((id) => IND_BY[id] && !isWatched(`ind:${id}`)));
      return bs.length ? h("div", { class: "m-indchips" }, h("small", { text: t("같이 보면 좋은 지표 묶음으로 넣기", "Add related indicators as a group") }),
        h("div", null, bs.map((b) => h("button", { type: "button", class: "ind-chip", onclick: () => mSay("watch", addBundle(b)) }, `+ ${t(b.name)}`))),
        mBMsg && mBMsg.at === "watch" ? h("small", { role: "status", "data-bmsg": true, text: mBMsg.text }) : null) : null;
    })(),
    WATCH.length ? h("article", { class: "m-card" }, h("div", { class: "m-list" }, WATCH.map((w) => {
      const v = watchView(w);
      // 작은 그래프가 없는 지표(기준금리 등)는 그 칸을 이름이 쓴다('3.75~4.00%'처럼 긴 값에도 이름이 안 잘리게)
      const sp = (v.spark || []).filter((x) => typeof x === "number").length >= 2;
      return h("div", { class: "m-wrow" },
        link(v.url, { class: sp ? "m-rn" : "m-rn m-rn-wide" }, h("b", { text: v.name }), h("small", { text: v.sub }), dataTime(v.at)),
        sp ? spark(v.spark) : null,
        h("span", { class: "m-wv" }, h("b", { text: v.value }), h("span", { class: `m-chg ${v.tone}`, text: v.chg })),
        h("button", { type: "button", class: "m-del", "aria-label": t(`${v.name} 빼기`, `Remove ${v.name}`), onclick: () => removeWatch(w.code) }, icon("x")));
    }))) : h("p", { class: "m-empty", text: t(`종목이나 지표를 찾아 넣으세요. ${WMAX}개까지 이 기기에 저장됩니다. 시장 탭의 ☆로도 넣을 수 있습니다.`, `Save up to ${WMAX} stocks or indicators on this device. You can also use ☆ on the Market tab.`) }),
  ];
}

// ---------------------------------------------------------------- 시장

function mMarket(d) {
  const L = d.life || {}, c = mChip.market, show = (k) => c === "all" || c === k, out = [];
  out.push(mChips("market", [["all", "전체"], ["idx", "지수"], ["credit", "주식시장 신용"], ["foreign", "외국인"], ["value", "밸류업"], ["fx", "환율·금리"], ["mood", "심리"], ["pair", "같이 보기"], ["sector", "섹터"], ["life", "생활"]]));
  if (c === "pair") {
    out.push(h("p", { class: "m-aicap", text: t("따로 보면 헷갈리고, 같이 보면 이해가 쉬운 지표들입니다. 지난 기록일 뿐 앞일을 알려 주진 않습니다.", "Read these indicators together for context. Historical relationships do not predict future moves.") }),
      ...BUNDLES.map((b) => mBundle(b, d)));
    out.push(fullTerminalButton());
    return out;
  }
  if (c === "all") out.push(h("button", { type: "button", class: "m-card m-bnav", onclick: mGoPair },
    h("span", null, h("b", { text: t("같이 보면 좋은 지표") }), h("small", { text: `${BUNDLES.slice(0, 3).map((b) => t(b.name)).join(" · ")} ${t(`외 ${BUNDLES.length - 3}개`, `and ${BUNDLES.length - 3} more`)}` })), icon("chevR")));
  if (show("idx")) out.push(h("article", { class: "m-card" }, mHead("지수"),
    h("div", { class: "m-list" }, d.indices.map((q) => mRow(q.name, q.key === ".VIX" ? "공포지수" : "", fmt(q.value), mChg(q.change_pct), q.url, q.key, q.as_of,
      rowAsOf(d, q.key.startsWith(".") ? "us" : "kr", { close: q.status !== "OPEN" }))))));
  const kospiTgt = show("idx") && kospiTargetNodes(d);
  if (kospiTgt) out.push(h("article", { class: "m-card" }, mHead("코스피 전망"), h("div", { class: "tg m-tg" }, ...kospiTgt)));
  if (show("foreign")) out.push(...[mUsdCard(d), mOvernightCard(d), mForeignCard(d)].filter(Boolean),
    h("div", { class: "m-pills" }, link("guide.html", { class: "m-pill" }, h("b", { text: t("한국 시장 101") })), link("groups.html", { class: "m-pill" }, h("b", { text: t("그룹 지도") }))));
  if (show("value") && d.valuation) out.push(mValueCard(d));
  if (show("fx")) out.push(h("article", { class: "m-card" }, mHead("환율 · 금리 · 유가 · 코인"),
    h("div", { class: "m-list" },
      ...(L.fx || []).map((q) => mRow(q.name, "원", fmt(q.value, q.value < 300 ? 2 : 1), mChg(q.change_pct), q.url, q.key === "usdkrw" ? "usd" : q.key, q.as_of, rowAsOf(d, "daily"))),
      L.usd_broad ? mRow(L.usd_broad.name, "", fmt(L.usd_broad.value, 1), mChg(L.usd_broad.change_pct), L.usd_broad.url, "usd_broad", L.usd_broad.as_of, rowAsOf(d, "weekly")) : null,
      ...macroOf(d).filter((q) => q.key !== "usdkrw").map((q) => mRow(q.name, "", quoteValue(q),
        mChg(q.key === "us10y" ? q.change : q.change_pct, q.key === "us10y" ? q.change_text : null), q.url, q.key, q.as_of, rowAsOf(d, "daily"))))));
  if (show("mood")) {
    const fg = L.fear_greed, sm = L.semi, rows = [];
    if (fg) rows.push(mRow("공포탐욕지수", "CNN", String(fg.cnn.score), mBand(fg.cnn.band), null, "fg_cnn", fg.cnn.fg_date),
      ...fg.rfg.map((x, k) => mRow("실질 공포탐욕", x.name, String(x.score), mBand(x.band), null, k ? "fg_ndx" : "fg_spx", fg.as_of)));
    if (sm) rows.push(mRow("반도체 공포탐욕", "합계", String(sm.score), mBand(sm.band), null, "semi", sm.as_of),
      ...sm.markets.map((m) => mRow("반도체 공포탐욕", m.key === "US" ? "미국" : "국내", String(m.score), mBand(m.band), null, m.key === "US" ? "semi_us" : "semi_kr", m.date)));
    const t = (d.briefing || {}).temperature || {};
    rows.push(mRow("시장 온도", "이 터미널", t.score == null ? pendingText() : String(t.score), mBand(d.briefing.label), null, "temp", d.briefing.at));
    out.push(h("article", { class: "m-card" }, mHead("투자 심리"), h("div", { class: "m-list" }, rows)));
  }
  if (show("credit") && (d.retail || c === "credit")) out.push(h("article", { class: "m-card" }, mHead("주식시장 신용"),
    h("div", { class: "market-credit" }, ...marketCreditContent(d.retail))));
  if (show("credit") && d.shorts) out.push(h("article", { class: "m-card" }, mHead("공매도·대차"),
    h("div", { class: "market-credit" }, ...shortsContent(d.shorts).filter(Boolean))));
  if (show("sector") && (d.themes || []).length) {
    out.push(h("article", { class: "m-card" }, mHead("테마 지도"),
      h("div", { class: "m-list" }, [...d.themes].sort((a, b) => (b.today ?? -99) - (a.today ?? -99)).map((th) => {
        const top = [...th.stocks].filter((s) => s.change_pct != null).sort((a, b) => Math.abs(b.change_pct) - Math.abs(a.change_pct))[0];
        return mRow(enOr(th.name, th.name_en), top ? `${nameOf(top)} ${pct(top.change_pct)} · ${t("1주", "1W")} ${pct(th.w1)}` : "",
          "", mChg(th.today), top ? stockUrl(top.code) : null);
      }))));
  }
  if (show("sector")) {
    const e = d.etf || {};
    out.push(h("article", { class: "m-card" }, mHead("ETF 섹터", h("a", { class: "m-more", href: "etf.html" }, t("전체"), icon("chevR"))),
      dataTime(d.updated?.etf, "수집"),
      h("div", { class: "m-list" },
        ...(e.up || []).map((s) => mRow(s.name, nameOf(s.lead), "", mChg(s.today), `etf.html#${s.id}`)),
        ...(e.down || []).map((s) => mRow(s.name, nameOf(s.lead), "", mChg(s.today), `etf.html#${s.id}`)))));
  }
  if (show("life")) {
    const rows = [];
    if (L.rates) {
      const r = L.rates;
      rows.push(mRow("기준금리", r.next_mpc ? `${t("다음 금통위", "Next BOK meeting")} ${md(r.next_mpc.date)}` : "", `${r.base.value.toFixed(2)}%`, null, null, "base", r.base.as_of, rowAsOf(d, "daily")));
    }
    // 미국은 한국 바로 아래에(나란히 견주게)
    const u = L.us_rates;
    if (u?.policy) rows.push(mRow("미국 기준금리", u.next_fomc ? `${t("다음 FOMC", "Next FOMC")} ${md(u.next_fomc.date)}` : "", fedRange(u.policy), null, null, "fed", u.policy.as_of, rowAsOf(d, "daily")));
    const spread = u?.items.find((x) => x.key === "us10y2y");
    if (spread) rows.push(mRow(spread.name, "", `${spread.value.toFixed(3)}%p`, mChg(spread.change, pp(spread.change, 3)), null, "us10y2y", spread.as_of, rowAsOf(d, "us")));
    if (L.rates) L.rates.items.filter((x) => ["deposit", "mortgage"].includes(x.key)).forEach((x) => rows.push(mRow(x.name, "", `${x.value.toFixed(2)}%`, mChg(x.change, pp(x.change)), null, x.key, x.as_of, rowAsOf(d, "monthly"))));
    const cpiRow = (P, name, fav) => mRow(name, "1년 전보다", `${P.cpi.value.toFixed(1)}%`, mChg(P.cpi.change, pp(P.cpi.change, 1)), null, fav, P.cpi.as_of);
    if (L.prices) rows.push(cpiRow(L.prices, "소비자물가", "cpi"));
    if (L.us_prices) rows.push(cpiRow(L.us_prices, "미국 소비자물가", "us_cpi"));
    if (L.house && !TOSS) rows.push(mRow("서울 아파트 공포탐욕", "", String(Math.round(L.house.seoul.score)), mBand(L.house.seoul.band), L.house.url, "apt", L.house.month));
    out.push(h("article", { class: "m-card" }, mHead("생활 경제"), h("div", { class: "m-list" }, rows)));
    if (d.exports) out.push(mExportsCard(d));
  }
  out.push(fullTerminalButton());
  return out;
}

// ---------------------------------------------------------------- 뉴스

// 이슈 태그: 영어 화면이면 영어 태그(영어 제목은 있는데 영어 태그가 없으면 한국어 태그는 빼고)
const mTags = (c) => (language !== "ko" ? c.tags_en || [] : c.tags || []);
function mNews(d) {
  const chips = [["kr", "국내 이슈"], ["world", "해외 기사"], ["filings", "공시"], ["cal", "일정·실적"]];
  if (language !== "ko" && (d.kr_en || {}).items) chips.splice(1, 0, ["kren", "Korea (EN)"]);  // 한국 언론 영문판(영어 화면만)
  if (mChip.news === "kren" && (language === "ko" || !((d.kr_en || {}).items || []).length)) mChip.news = "kr";
  const out = [mChips("news", chips)];
  if (mChip.news === "kren") {
    out.push(dataTime(d.kr_en.at, "수집"), ...d.kr_en.items.map((x) => link(x.link, { class: "m-card m-story" },
      h("span", { class: "m-meta" }, h("i", { text: x.source }), ago(x.published, d.now)), h("b", { text: x.title }))));
    return out;
  }
  if (mChip.news === "filings") {
    const items = d.filings?.items || [];
    if (items.length) out.push(dataTime(d.filings.at, "수집"));
    out.push(...(items.length ? items.map((x) => {
      const line = filingLine(x);
      return link(x.url, { class: "m-card m-story m-fil" },
        h("span", { class: "m-meta" }, h("i", { text: enOr(x.kind_ko, x.kind_en) }), md(ymd8(x.date))),
        h("b", { text: language !== "ko" ? x.corp_en || x.corp : x.corp }),
        h("p", { lang: line.lang, text: line.text }));
    }) : [h("p", { class: "m-empty", text: t("최근 7일 주요 공시가 없습니다.", "No key filings in the last 7 days.") })]));
    return out;
  }
  if (mChip.news === "cal") {
    // 30일 안의 경제 일정과 주요 기업 실적(토스 안에선 전체 터미널이 없어 여기서 다 본다)
    const evs = calEvents(d);
    if (beaCalendarNote(d)) out.push(h("p", { class: "m-empty" }, beaCalendarNote(d), " ",
      link("https://www.bea.gov/news/schedule", null, t("원문", "Source"))));
    out.push(...(evs.length ? evs.map((e) => link(e.source, { class: "m-card m-next" },
      h("span", { class: `m-dday ${e.d_day <= 3 ? "soon" : ""}`, text: e.d_day === 0 ? "D-day" : `D-${e.d_day}` }),
      h("span", { class: "m-nt" }, h("b", { text: eventTitle(e) }), h("small", { text: [when(e), earnTag(e)].filter(Boolean).join(" · ") }),
        dataTime(e.calendar_as_of, "일정표 기준"),
        e.why ? h("span", { class: "m-why", lang: langOf(e.why, e.why_en), text: enOr(e.why, e.why_en) }) : null)))
      : [h("p", { class: "m-empty", text: t("30일 안에 정해진 일정이 없습니다.", "No confirmed events in the next 30 days.") })]));
    const economic = economicCalendar(d);
    if (economic) out.push(economic);
    return out;
  }
  if (mChip.news === "kr") {
    if (d.briefing?.clusters?.length) out.push(dataTime(d.briefing.at, "작성"));
    out.push(...((d.briefing || {}).clusters || []).map((c) => link(((c.articles || [])[0] || {}).link, { class: "m-card m-story" },
      h("b", { lang: langOf(c.headline, c.headline_en), text: enOr(c.headline, c.headline_en) }),
      h("span", { class: "m-meta" }, ...mTags(c).slice(0, 2).map((tag) => h("i", { text: tag })), t(`기사 ${c.count}건`, `Articles: ${c.count}`)))));
  } else {
    if (d.world?.articles?.length) out.push(dataTime(d.updated?.world, "수집"));
    out.push(...(((d.world || {}).articles) || []).map((a) => {
      const copy = storyCopy(a);
      return link(a.link, { class: "m-card m-story" },
        h("span", { class: "m-meta" }, h("i", { text: a.source }), ago(a.published, d.now)),
        h("b", { lang: copy.titleLang, text: copy.title }),
        copy.summary ? h("p", { lang: copy.summaryLang, text: copy.summary }) : null);
    }));
  }
  return out;
}

// 뉴스 탭(국내 이슈·해외 기사)을 AI가 묶고 옮겼으면 제목 옆에 AI 표시만(2026-11-22 사용자: 설명 문장은 빼고 표시만)
const newsAi = (d) => mChip.news === "kr" ? (d.briefing || {}).clusters_by === "ai"
  : mChip.news === "filings" ? (d.filings?.items || []).some((x) => x.by === "ai" && (language !== "ko" ? x.summary_en : x.summary_ko))
    : language === "ko" && mChip.news === "world" && (d.world || {}).by === "ai";

// ---------------------------------------------------------------- 틀 · 그리기

const M_NOTE = "정보 제공용이며 투자 권유가 아닙니다. 시세는 늦을 수 있습니다.";
const SITE_URL = "https://workersterminal.com/";
// 문의 양식은 한 번만 만들어 다시 그릴 때마다 옮겨 붙인다(1분 갱신·탭 이동에도 적던 글이 남게)
const M_CONTACT = contactBox();
const fullTerminalButton = () => h("button", { type: "button", class: "m-fullbtn", onclick: () => mFull(true) }, t("전체 터미널 보기"), icon("chevR"));

function mGo(tab) {
  mTab = tab;
  document.documentElement.classList.toggle("desk-subview", tab !== "today");
  renderMobile(DATA);
  if (!TOSS) $('#mTabs .m-nav [aria-current="page"]')?.focus({preventScroll: true});
  window.scrollTo({ top: 0, behavior: "instant" });  // 천천히 미끄러지면 탭이 안 바뀐 것처럼 보인다
}
function mFull(on) {
  document.documentElement.classList.toggle("m-full", on);
  if (on && typeof showPc === "function") showPc();  // 간단 화면에선 PC 칸을 미뤄 두었다(app.js renderPc)
  // 전체 보기는 '브리핑' 탭부터(showTab이 맨 위로 올린다)
  if (on && typeof showTab === "function") showTab(document.querySelector(".tabbar a"));
  else {
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    window.scrollTo({top: 0, behavior: "instant"});
  }
}

// auto = 1분 자동 갱신. 그때만 검색 칸에 입력 중이면 건너뛴다(칸이 사라지지 않게).
// 사람이 누른 것(탭·칩·☆·✕·관심 넣기)은 늘 다시 그린다 — 아이폰은 버튼을 눌러도 검색 칸에 커서가 남아서,
// 예전처럼 늘 건너뛰면 눌러도 화면이 안 바뀌었다.
// 휴대폰 공유: 지금 탭의 주소 + 오늘 지수 한 줄(시장 칸 요약과 같은 글)
function mShareInfo(d) {
  const at = d?.now ? `${d.now.slice(0, 16).replace("T", " ")} KST` : "";
  let summary = "";
  try { summary = d ? PANEL_SUMMARY.market(d) : ""; } catch (_) { /* 주소만 */ }
  return { title: "worker's terminal", url: shareUrl(),
    text: [`worker's terminal${at ? t(` (${at} 기준)`, ` (as of ${at})`) : ""}`, summary].filter(Boolean).join("\n") };
}
const mNav = () => h("nav", { class: "m-nav", "aria-label": t("탭") }, M_TABS.map(([k, label, ic]) => h("button", { type: "button",
  class: k === mTab ? "on" : null, "aria-current": k === mTab ? "page" : null, onclick: () => mGo(k) }, icon(ic), h("span", { text: t(label) }))));
function mTabs() {
  let bar = $("#mTabs");
  if (!bar) {
    bar = h("div", { id: "mTabs" });
    const desk = $("#deskOverview");
    if (desk) desk.before(bar); else $("#m").before(bar);
  }
  return bar;
}
function renderMobile(d, auto = false) {
  const root = $("#m");
  if (!root) return;
  if (auto && document.activeElement && root.contains(document.activeElement) && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) return;
  const day = d ? when({ date: d.now.slice(0, 10), time_kst: "" }) : "";
  const newsTitle = mChip.news === "cal" ? t("주요 일정") : mChip.news === "filings" ? t("주요 공시") : mChip.news === "kren" ? "Korea news in English"
    : mChip.news === "world" && language !== "ko" ? t("해외 기사") : mustTitle(d);
  const title = mTab === "today"
    ? h("div", { class: "m-hello" }, h("h1", { text: t(d ? (M_HELLO[d.mode] || "브리핑") : "불러오는 중") }), h("p", { text: day }))
    : h("div", { class: "m-hello" }, h("h1", null, { watch: t("관심"), market: t("시장"), news: newsTitle }[mTab],
      mTab === "news" && d && newsAi(d) ? mAi() : null));
  const body = !d ? [h("p", { class: "m-empty", text: t(LOAD_MSG || "데이터를 모으는 중입니다.") })]
    : mTab === "watch" ? mWatch() : mTab === "market" ? mMarket(d) : mTab === "news" ? mNews(d) : mToday(d);
  root.replaceChildren(...[title, h("div", { class: "m-settings" },
      h("nav", { class: "m-pages", "aria-label": t("페이지", "Pages") },
        TOSS ? null : h("a", { class: "m-page", href: "investors.html", text: t("투자자") }),
        TOSS ? null : h("a", { class: "m-page", href: "research.html", text: t("리서치") }),
        TOSS ? null : h("a", { class: "m-page", href: "onchain.html", text: t("온체인") }),
        TOSS ? null : h("a", { class: "m-page", href: "liquidity.html", text: t("세계 유동성") }),
        h("a", { class: "m-page", href: "groups.html", text: t("그룹 지도") }),
        h("a", { class: "m-page", href: "etf.html", text: t("ETF 섹터") }),
        TOSS ? null : h("a", { class: "m-page m-backtest", href: "backtest.html", text: t("백테스트") }))),
    h("main", { class: "m-body" }, ...body, h("p", { class: "m-note", text: aiUsed(d) ? `${t(M_NOTE)} ${t(AI_NOTE)}` : t(M_NOTE) }),
      h("div", { class: "m-foot" }, h("p", { "data-visits": true, hidden: !visitsText(VISITS), text: visitsText(VISITS) }),
        // 토스 안에선 PC·웹의 전체 터미널로 가는 길(웹에선 이미 그 사이트라 안 보임). 바깥 링크라 openURL로 열린다
        TOSS ? h("p", { class: "m-site" }, link(SITE_URL, null, t("더 자세히 보기 · workersterminal.com", "More on workersterminal.com"))) : null, M_CONTACT)),
    TOSS ? mNav() : null].filter(Boolean));
  // 웹: 탭 줄은 '대시보드' 묶음보다 위, 머리 막대 바로 밑에 붙여 둔다. 예전엔 '오늘'에서만 보이는 대시보드 묶음(약 560px)
  // 아래에 있어서, 탭을 바꿀 때마다 탭 줄이 화면 아래쪽 ↔ 위쪽으로 크게 튀었다
  if (!TOSS) mTabs().replaceChildren(mNav());
  if (!TOSS && mTab === "watch") renderIndicatorPopularity();
}

// 통화를 바꾸면 이 화면의 금액도 바로(누른 버튼에 초점을 그대로 둔다)
document.addEventListener("pt:ccy", () => {
  if (typeof DATA === "undefined" || !DATA || watchOnly) return;
  const at = document.activeElement;
  renderMobile(DATA);
  if (M_CCY.contains(at)) at.focus({ preventScroll: true });
});

// 전체 터미널을 보다가 간단한 화면으로 돌아오는 버튼
if (!TOSS && !watchOnly) window.ptShareInfo = () => matchMedia("(max-width: 640px)").matches ? mShareInfo(DATA) : null;
(function () {
  const back = h("button", { type: "button", class: "m-back", onclick: () => mFull(false) }, icon("chevL"), "간단히 보기");
  bindStaticCopy(back);
  document.body.append(back);
  renderMobile(typeof DATA !== "undefined" ? DATA : null);
})();
