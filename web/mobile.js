"use strict";
// 휴대폰(폭 640px 이하) 전용 화면. 출퇴근길·짧은 틈에 1분 안에 읽을 것만 보여 준다.
//   오늘 = 브리핑(시장 온도·3줄) · 핵심 지수 4개 · 환율·금리 칩 · ETF 섹터(업종 칸) · 심리 3개 · 관심(종목·지표) · 꼭 볼 이슈 3개 · 다음 일정
//   시장 = 지수 · 주식시장 신용 · 외국인 · 심리만. '전체'는 칸마다 핵심만 짧게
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
// 시장 탭의 그 칩으로
const mToMarket = (chip, label = "자세히") => h("button", { type: "button", class: "m-more", onclick: () => { mChip.market = chip; mGo("market"); } }, t(label), icon("chevR"));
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
  return h("article", { class: "m-card" }, mHead("밤사이 미국에서 본 한국", n ? mToMarket("foreign", "전체") : null),
    h("small", { class: "m-sub", text: lead.status === "OPEN" ? t("미국 거래 중", "US market open") : t(`미국 ${md(lead.as_of)} 마감`, `US close ${md(lead.as_of)}`) }),
    h("div", { class: "m-list" }, rows.map((a) => mRow(a.ticker === "EWY" ? t("EWY · MSCI 한국 ETF", "EWY · MSCI Korea ETF") : nameOf(a), a.ticker === "EWY" ? "" : a.ticker,
      `$${fmt(a.price)}`, mChg(a.change_pct), a.url))),
    h("p", { class: "m-aicap", text: krHoursText(d.now.slice(0, 10)) }));
}
// 통화 고르기는 한 번만 만들어 다시 그릴 때마다 옮겨 붙인다(누른 버튼이 사라지지 않게)
const M_CCY = ccyToggle();
// n개만(시장 '전체'): 통화 고르기 없이 위아래 n종목씩
function mForeignCard(d, n) {
  const f = d.foreign;
  if (!f) return null;
  const by = sameDayRows(f).sort((a, b) => b.net - a.net);
  const row = (r) => mRow(nameOf(r), r.hold != null ? t(`외국인 보유 ${r.hold.toFixed(1)}%`, `foreign-owned ${r.hold.toFixed(1)}%`) : "", "", mChg(r.net, netText(r.net)), r.url);
  return h("article", { class: "m-card" }, mHead("외국인 순매수·순매도", n ? mToMarket("foreign") : null), dataTime(ymd8(f.date), "수급 기준"), n ? null : M_CCY,
    h("small", { class: "m-sub", text: t("순매수 상위", "Top foreign buying") }), h("div", { class: "m-list" }, by.filter((r) => r.net > 0).slice(0, n || 5).map(row)),
    h("small", { class: "m-sub", text: t("순매도 상위", "Top foreign selling") }), h("div", { class: "m-list" }, by.reverse().filter((r) => r.net < 0).slice(0, n || 5).map(row)),
    h("p", { class: "m-aicap", text: t("코스피 시가총액 상위 50종목", "Top 50 KOSPI stocks by market cap") }));
}

// 시장 '전체'의 신용 카드: 네 줄만. 등락은 5거래일 전보다, 공매도는 평소(20거래일 평균)보다
function mCreditCard(d) {
  const { credit, deposit } = d.retail || {}, { trades, lending } = d.shorts || {}, short = trades?.KOSPI;
  const week = (v) => mChg(v, v == null ? "-" : `${v > 0 ? "+" : ""}${fmt(v, 1)}%`);
  const row = (name, x) => x && mRow(name, t("5거래일 전보다", "vs 5 sessions ago"), trillion(x.value), week(x.w1), null, null, x.date);
  const rows = [row(t("신용거래융자 잔고", "Margin loan balance"), credit), row(t("투자자예탁금", "Investor deposits"), deposit),
    short && mRow(t("코스피 공매도 비중", "KOSPI short selling share"), short.avg20 == null ? "" : t(`평소 ${fmt(short.avg20, 1)}%`, `usually ${fmt(short.avg20, 1)}%`),
      `${fmt(short.share, 1)}%`, mChg(short.avg20 == null ? null : short.share - short.avg20, short.avg20 == null ? "-" : pp(short.share - short.avg20)), null, null, short.date),
    row(t("대차잔고", "Stock lending balance"), lending)].filter(Boolean);
  return rows.length ? h("article", { class: "m-card" }, mHead("주식시장 신용", mToMarket("credit")), h("div", { class: "m-list" }, rows)) : null;
}
// 투자 심리 세 칸(오늘 탭 · 시장 '전체')
function mMoodCard(d) {
  const { fear_greed: fg, semi: sm } = d.life || {};
  const gauges = [fg && ["공포탐욕", "CNN", fg.cnn, fg.cnn.fg_date], fg && ["실질 공포탐욕", "나스닥 100", fg.rfg[1], fg.as_of], sm && ["반도체", "공포탐욕", sm, sm.as_of]].filter(Boolean);
  return gauges.length ? h("article", { class: "m-card" }, mHead("투자 심리", mToMarket("mood")),
    h("div", { class: "m-gauges" }, gauges.map(([a, s, x, at]) => h("div", { class: "m-g" },
      h("span", { class: "m-gn", text: x.score }), mBand(x.band), h("small", null, h("b", { text: t(a) }), ` ${t(s)}`), dataTime(at))))) : null;
}
// ETF 섹터: 업종마다 같은 크기의 칸을 많이 오른 순서로. 칸 색이 하루 등락, 누르면 그 업종의 ETF(etf.html).
// 지수·나라·채권·금처럼 업종이 아닌 묶음은 '전체'(etf.html)에만
function mSectorCard(d) {
  const rows = d.etf?.industries || [];
  return rows.length ? h("article", { class: "m-card" }, mHead("ETF 섹터", h("a", { class: "m-more", href: "etf.html" }, t("전체"), icon("chevR"))),
    h("p", { class: "m-sub" }, t("하루 등락", "1-day change"), " · ", dataTime(d.updated?.etf, "수집")),
    h("div", { class: "m-sectors" }, rows.map((s) => h("a", { href: `etf.html#${s.id}`, style: `background:${heatColor(s.today)}` },
      h("b", { text: t(s.name) }), h("span", { text: pct(s.today) }))))) : null;
}

// ---------------------------------------------------------------- 오늘

function mToday(d) {
  const b = d.briefing || {}, temp = b.temperature || {}, L = d.life || {};
  const order = d.mode === "MORNING" ? [".INX", ".IXIC", "KOSPI", "KOSDAQ"] : ["KOSPI", "KOSDAQ", ".INX", ".IXIC"];
  const idx = order.map((k) => d.indices.find((q) => q.key === k)).filter(Boolean);
  const usd = (L.fx || []).find((q) => q.key === "usdkrw");  // 달러를 못 받은 날엔 첫 줄이 엔이라 키로 찾는다
  const broadUsd = L.usd_broad;
  const chips = [usd && { key: "usd", name: "달러", value: `${fmt(usd.value, 1)}${t("원", " KRW")}`, v: usd.change_pct, url: usd.url, at: usd.as_of },
    broadUsd && { key: "usd_broad", name: "미 연준 광의 달러지수", value: fmt(broadUsd.value, 1), v: broadUsd.change_pct, url: broadUsd.url, at: broadUsd.as_of },
    ...macroOf(d).filter((q) => q.key !== "usdkrw").map((q) => ({ key: q.key, name: q.name, value: quoteValue(q), v: q.key === "us10y" ? q.change : q.change_pct,
      text: q.key === "us10y" ? q.change_text : null, url: q.url, at: q.as_of }))].filter(Boolean);
  const us = d.us;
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
  if (chips.length) out.push(h("div", { class: "m-pills" }, chips.map((c) => link(c.url, { class: "m-pill", "data-row": ROW_OF[c.key] },
    h("span", null, t(c.name), dataTime(c.at)), h("b", { text: c.value }), mChg(c.v, c.text)))));

  out.push(mSectorCard(d), mMoodCard(d));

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
  return out.filter(Boolean);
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

// 휴대폰에선 네 가지만(2027-01-03 사용자: 정보가 너무 많다). '전체'는 칸마다 핵심만 짧게, 칩이나 '자세히'를 누르면 그 칸을 모두.
// 환율·금리 표, 밸류업, 테마, 생활 경제, 수출은 전체 터미널에서 본다
function mMarket(d) {
  const c = mChip.market, all = c === "all";
  const out = [mChips("market", [["all", "전체"], ["idx", "지수"], ["credit", "주식시장 신용"], ["foreign", "외국인"], ["mood", "심리"]])];
  if (all || c === "idx") out.push(h("article", { class: "m-card" }, mHead("지수"),
    h("div", { class: "m-list" }, d.indices.map((q) => mRow(q.name, q.key === ".VIX" ? "공포지수" : "", fmt(q.value), mChg(q.change_pct), q.url, q.key, q.as_of,
      rowAsOf(d, q.key.startsWith(".") ? "us" : "kr", { close: q.status !== "OPEN" }))))));
  if (all) out.push(mCreditCard(d), mForeignCard(d, 3), mMoodCard(d));
  const kospiTgt = c === "idx" && kospiTargetNodes(d);
  if (kospiTgt) out.push(h("article", { class: "m-card" }, mHead("코스피 전망"), h("div", { class: "tg m-tg" }, ...kospiTgt)));
  if (c === "credit") out.push(h("article", { class: "m-card" }, mHead("주식시장 신용"), h("div", { class: "market-credit" }, ...marketCreditContent(d.retail))),
    d.shorts && h("article", { class: "m-card" }, mHead("공매도·대차"), h("div", { class: "market-credit" }, ...shortsContent(d.shorts).filter(Boolean))));
  if (c === "foreign") out.push(mUsdCard(d), mOvernightCard(d), mForeignCard(d),
    h("div", { class: "m-pills" }, link("guide.html", { class: "m-pill" }, h("b", { text: t("한국 시장 101") })), link("groups.html", { class: "m-pill" }, h("b", { text: t("그룹 지도") }))));
  if (c === "mood") {
    const { fear_greed: fg, semi: sm } = d.life || {}, temp = d.briefing?.temperature || {}, rows = [];
    if (fg) rows.push(mRow("공포탐욕지수", "CNN", String(fg.cnn.score), mBand(fg.cnn.band), null, "fg_cnn", fg.cnn.fg_date),
      ...fg.rfg.map((x, k) => mRow("실질 공포탐욕", x.name, String(x.score), mBand(x.band), null, k ? "fg_ndx" : "fg_spx", fg.as_of)));
    if (sm) rows.push(mRow("반도체 공포탐욕", "합계", String(sm.score), mBand(sm.band), null, "semi", sm.as_of),
      ...sm.markets.map((m) => mRow("반도체 공포탐욕", m.key === "US" ? "미국" : "국내", String(m.score), mBand(m.band), null, m.key === "US" ? "semi_us" : "semi_kr", m.date)));
    rows.push(mRow("시장 온도", "이 터미널", temp.score == null ? pendingText() : String(temp.score), mBand(d.briefing.label), null, "temp", d.briefing.at));
    out.push(h("article", { class: "m-card" }, mHead("투자 심리"), h("div", { class: "m-list" }, rows)));
  }
  out.push(fullTerminalButton());
  return out.filter(Boolean);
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
  // 시장 탭은 칩 다섯 개만 보이게 다른 화면으로 가는 단추 줄을 뺀다(오늘·관심·뉴스 탭에는 있다)
  root.replaceChildren(...[title, mTab === "market" ? null : h("div", { class: "m-settings" },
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
