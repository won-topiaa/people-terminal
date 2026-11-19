"use strict";
// 휴대폰(폭 640px 이하) 전용 화면. 출퇴근길·짧은 틈에 1분 안에 읽을 것만 보여 준다.
//   오늘 = 브리핑(시장 온도·3줄) · 핵심 지수 4개 · 환율·금리 칩 · 심리 3개 · 관심 종목 · 이슈 3개 · 다음 일정
//   관심 · 시장 · 뉴스 탭은 떠 있는 알약 메뉴로. 전부 보고 싶으면 '전체 터미널 보기'(지금의 전체 판).
// 디자인은 designbookmark.com을 참고: 무채색 바탕, 큰 둥근 카드, 알약 칩, 화면 아래 떠 있는 알약 메뉴.
// app.js의 DATA · LIVE · WATCH · watchQuotes · addWatch · removeWatch · TEMP_TONE · md · mon · pp · when 을 같이 쓴다.

let mTab = "today";
const mChip = { market: "all", news: "kr" };
const M_TABS = [["today", "오늘", "thermo"], ["watch", "관심", "star"], ["market", "시장", "chart"], ["news", "뉴스", "news"]];
const M_HELLO = { MORNING: "출근길 브리핑", LIVE: "장중 브리핑", EVENING: "퇴근길 브리핑" };

const mChg = (v, text) => h("span", { class: `m-chg ${tone(v)}`, text: text ?? pct(v) });
const mBand = (label) => h("span", { class: `m-band ${TEMP_TONE[label] || "flat"}`, text: label || "-" });
const mHead = (title, more) => h("div", { class: "m-h" }, h("h2", { text: title }), more || null);
const mMore = (label, tab) => h("button", { type: "button", class: "m-more", onclick: () => mGo(tab) }, label, icon("chevR"));
function mRow(name, sub, value, chg, url) {
  const kids = [h("span", { class: "m-rn" }, h("b", { text: name }), sub ? h("small", { text: sub }) : null), h("span", { class: "m-rv", text: value }), chg || h("span")];
  return url ? link(url, { class: "m-row" }, ...kids) : h("div", { class: "m-row" }, ...kids);
}
function mChips(kind, items) {
  return h("div", { class: "m-chips", role: "tablist" }, items.map(([k, label]) => h("button", { type: "button", role: "tab",
    "aria-selected": String(mChip[kind] === k), onclick: () => { mChip[kind] = k; renderMobile(DATA); } }, label)));
}

// ---------------------------------------------------------------- 오늘

function mToday(d) {
  const b = d.briefing || {}, t = b.temperature || {}, L = d.life || {};
  const order = d.mode === "MORNING" ? [".INX", ".IXIC", "KOSPI", "KOSDAQ"] : ["KOSPI", "KOSDAQ", ".INX", ".IXIC"];
  const idx = order.map((k) => d.indices.find((q) => q.key === k)).filter(Boolean);
  const usd = (L.fx || [])[0];
  const chips = [usd && { name: "달러", value: `${fmt(usd.value, 1)}원`, v: usd.change_pct, url: usd.url },
    ...d.macro.filter((q) => q.key !== "usdkrw").map((q) => ({ name: q.name, value: q.value_text, v: q.key === "us10y" ? q.change : q.change_pct,
      text: q.key === "us10y" ? q.change_text : null, url: q.url }))].filter(Boolean);
  const fg = L.fear_greed, sm = L.semi, us = d.us;
  const out = [];

  out.push(h("article", { class: "m-card m-hero" },
    h("div", { class: "m-temp" }, h("span", { class: "m-num", text: t.score ?? "--" }),
      h("div", null, mBand(b.label), h("small", { text: "시장 온도 · 100점 만점" }))),
    h("div", { class: "m-bar", "aria-hidden": "true" }, h("span", { style: `left:${t.score ?? 50}%` })),
    h("ol", { class: "m-lines" }, (b.lines || []).map((l) => h("li", { text: l }))),
    us && d.mode !== "MORNING" ? h("p", { class: "m-us" }, h("b", { text: us.open ? "미국장 거래 중" : `미국장 ${md(us.date)} 마감` }),
      ...us.indices.slice(0, 2).flatMap((q) => [" · ", `${q.name} `, mChg(q.change_pct)])) : null));

  out.push(h("div", { class: "m-tiles" }, idx.map((q) => link(q.url, { class: "m-tile" },
    h("span", { class: "m-tn" }, q.name, q.status === "OPEN" ? h("i", { class: "m-live", title: "거래 중" }) : null),
    h("b", { class: "m-tv", text: fmt(q.value) }), mChg(q.change_pct), spark(q.spark)))));
  if (chips.length) out.push(h("div", { class: "m-pills" }, chips.map((c) => link(c.url, { class: "m-pill" },
    h("span", { text: c.name }), h("b", { text: c.value }), mChg(c.v, c.text)))));

  const gauges = [fg && ["공포탐욕", "CNN", fg.cnn], fg && ["실질 공포탐욕", "S&P 500", fg.rfg[0]], sm && ["반도체", "공포탐욕", sm]].filter(Boolean);
  if (gauges.length) out.push(h("article", { class: "m-card" }, mHead("투자 심리", mMore("자세히", "market")),
    h("div", { class: "m-gauges" }, gauges.map(([a, s, x]) => h("div", { class: "m-g" },
      h("span", { class: "m-gn", text: x.score }), mBand(x.band), h("small", null, h("b", { text: a }), ` ${s}`))))));

  if (LIVE) {
    out.push(h("article", { class: "m-card" }, mHead("관심 종목", mMore(WATCH.length ? "편집" : "추가", "watch")),
      WATCH.length ? h("div", { class: "m-list" }, WATCH.map((w) => {
        const q = watchQuotes[w.code] || {};
        return mRow(q.name || w.name, w.market, q.price_text || "-", mChg(q.change_pct), q.url);
      })) : h("button", { type: "button", class: "m-cta", onclick: () => mGo("watch") }, icon("star"), "관심 종목 추가하기")));
  }

  const issues = (b.clusters || []).slice(0, 3);
  if (issues.length) out.push(h("article", { class: "m-card" }, mHead("오늘의 이슈", mMore("뉴스", "news")),
    h("ol", { class: "m-issues" }, issues.map((c) => h("li", null, link(((c.articles || [])[0] || {}).link, null, c.headline))))));

  const next = (d.checkpoints || [])[0];
  if (next) out.push(link(next.source, { class: "m-card m-next" },
    h("span", { class: `m-dday ${next.d_day <= 3 ? "soon" : ""}`, text: next.d_day === 0 ? "D-day" : `D-${next.d_day}` }),
    h("span", { class: "m-nt" }, h("b", { text: next.title }), h("small", { text: when(next) }))));

  out.push(h("button", { type: "button", class: "m-full", onclick: () => mFull(true) }, "전체 터미널 보기", icon("chevR")));
  return out;
}

// ---------------------------------------------------------------- 관심

function mWatch() {
  if (!LIVE) return [h("p", { class: "m-empty", text: "관심 종목은 서버에서 열었을 때만 쓸 수 있습니다." })];
  const input = h("input", { type: "search", placeholder: "종목 검색 (예: 삼성전자, 엔비디아)", autocomplete: "off", "aria-label": "종목 검색" });
  const results = h("ul", { class: "m-results", hidden: true });
  bindSearch(input, results, (it) => { input.blur(); addWatch(it); });
  return [
    h("div", { class: "m-search" }, icon("search"), input),
    results,
    WATCH.length ? h("article", { class: "m-card" }, h("div", { class: "m-list" }, WATCH.map((w) => {
      const q = watchQuotes[w.code] || {};
      return h("div", { class: "m-wrow" },
        link(q.url, { class: "m-rn" }, h("b", { text: q.name || w.name }), h("small", { text: w.market || "" })),
        spark(q.spark),
        h("span", { class: "m-wv" }, h("b", { text: q.price_text || "-" }), mChg(q.change_pct)),
        h("button", { type: "button", class: "m-del", "aria-label": `${w.name} 빼기`, onclick: () => removeWatch(w.code) }, icon("x")));
    }))) : h("p", { class: "m-empty", text: "위에서 종목을 찾아 넣으세요. 5개까지 이 기기에 저장됩니다." }),
  ];
}

// ---------------------------------------------------------------- 시장

function mMarket(d) {
  const L = d.life || {}, c = mChip.market, show = (k) => c === "all" || c === k, out = [];
  out.push(mChips("market", [["all", "전체"], ["idx", "지수"], ["fx", "환율·금리"], ["mood", "심리"], ["sector", "섹터"], ["life", "생활"]]));
  if (show("idx")) out.push(h("article", { class: "m-card" }, mHead("지수"),
    h("div", { class: "m-list" }, d.indices.map((q) => mRow(q.name, q.key === ".VIX" ? "공포지수" : "", fmt(q.value), mChg(q.change_pct), q.url)))));
  if (show("fx")) out.push(h("article", { class: "m-card" }, mHead("환율 · 금리 · 유가 · 코인"),
    h("div", { class: "m-list" },
      ...(L.fx || []).map((q) => mRow(q.name, "원", fmt(q.value, q.value < 300 ? 2 : 1), mChg(q.change_pct), q.url)),
      ...d.macro.filter((q) => q.key !== "usdkrw").map((q) => mRow(q.name, "", q.value_text,
        mChg(q.key === "us10y" ? q.change : q.change_pct, q.key === "us10y" ? q.change_text : null), q.url)))));
  if (show("mood")) {
    const fg = L.fear_greed, sm = L.semi, rows = [];
    if (fg) rows.push(mRow("공포탐욕지수", "CNN", String(fg.cnn.score), mBand(fg.cnn.band)), ...fg.rfg.map((x) => mRow("실질 공포탐욕", x.name, String(x.score), mBand(x.band))));
    if (sm) rows.push(mRow("반도체 공포탐욕", "합계", String(sm.score), mBand(sm.band)), ...sm.markets.map((m) => mRow("반도체 공포탐욕", m.key === "US" ? "미국" : "국내", String(m.score), mBand(m.band))));
    const t = (d.briefing || {}).temperature || {};
    rows.push(mRow("시장 온도", "이 터미널", String(t.score ?? "-"), mBand(d.briefing.label)));
    out.push(h("article", { class: "m-card" }, mHead("투자 심리"), h("div", { class: "m-list" }, rows)));
  }
  if (show("sector")) {
    const e = d.etf || {};
    out.push(h("article", { class: "m-card" }, mHead("ETF 섹터", h("a", { class: "m-more", href: "etf.html" }, "전체", icon("chevR"))),
      h("div", { class: "m-list" },
        ...(e.up || []).map((s) => mRow(s.name, s.lead.name, "", mChg(s.today), `etf.html#${s.id}`)),
        ...(e.down || []).map((s) => mRow(s.name, s.lead.name, "", mChg(s.today), `etf.html#${s.id}`)))));
  }
  if (show("life")) {
    const rows = [];
    if (L.rates) {
      const r = L.rates;
      rows.push(mRow("기준금리", r.next_mpc ? `다음 금통위 ${md(r.next_mpc.date)}` : "", `${r.base.value.toFixed(2)}%`, h("span")));
      r.items.filter((x) => ["deposit", "mortgage"].includes(x.key)).forEach((x) => rows.push(mRow(x.name, mon(x.as_of), `${x.value.toFixed(2)}%`, mChg(x.change, pp(x.change)))));
    }
    if (L.prices) rows.push(mRow("소비자물가", `${mon(L.prices.cpi.as_of)} · 1년 전보다`, `${L.prices.cpi.value.toFixed(1)}%`, mChg(L.prices.cpi.change, pp(L.prices.cpi.change, 1))));
    if (L.house) rows.push(mRow("서울 아파트 공포탐욕", mon(L.house.month), String(Math.round(L.house.seoul.score)), mBand(L.house.seoul.band), L.house.url));
    out.push(h("article", { class: "m-card" }, mHead("생활 경제"), h("div", { class: "m-list" }, rows)));
  }
  out.push(h("button", { type: "button", class: "m-full", onclick: () => mFull(true) }, "전체 터미널 보기", icon("chevR")));
  return out;
}

// ---------------------------------------------------------------- 뉴스

function mNews(d) {
  const out = [mChips("news", [["kr", "국내 이슈"], ["world", "해외 기사"]])];
  if (mChip.news === "kr") {
    out.push(...((d.briefing || {}).clusters || []).map((c) => link(((c.articles || [])[0] || {}).link, { class: "m-card m-story" },
      h("b", { text: c.headline }),
      h("span", { class: "m-meta" }, ...(c.tags || []).slice(0, 2).map((t) => h("i", { text: t })), `기사 ${c.count}건`))));
  } else {
    out.push(...(((d.world || {}).articles) || []).map((a) => link(a.link, { class: "m-card m-story" },
      h("span", { class: "m-meta" }, h("i", { text: a.source }), ago(a.published, d.now)),
      h("b", { lang: a.title_ko ? null : "en", text: a.title_ko || a.title }),
      a.summary_ko || a.summary ? h("p", { lang: a.summary_ko ? null : "en", text: a.summary_ko || a.summary }) : null)));
  }
  return out;
}

// ---------------------------------------------------------------- 틀 · 그리기

function mGo(tab) {
  mTab = tab;
  renderMobile(DATA);
  window.scrollTo(0, 0);
}
function mFull(on) {
  document.documentElement.classList.toggle("m-full", on);
  window.scrollTo(0, 0);
}

function renderMobile(d) {
  const root = $("#m");
  if (!root) return;
  // 검색 칸에 입력 중이면 1분 갱신으로 칸이 사라지지 않게 이번엔 건너뛴다
  if (document.activeElement && root.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
  const day = d ? when({ date: d.now.slice(0, 10), time_kst: "" }) : "";
  const theme = h("button", { type: "button", class: "m-icon" });
  const head = h("header", { class: "m-top" },
    h("a", { class: "m-brand", href: "./" }, $(".logo") ? $(".logo").cloneNode(true) : null, h("span", { text: "worker's terminal" })),
    h("span", { class: "m-clock" }, d ? hm(d.now) : "", LIVE ? h("i", { class: "m-live", title: "1분마다 갱신" }) : null),
    theme);
  const title = mTab === "today"
    ? h("div", { class: "m-hello" }, h("h1", { text: d ? (M_HELLO[d.mode] || "브리핑") : "불러오는 중" }), h("p", { text: day }))
    : h("div", { class: "m-hello" }, h("h1", { text: { watch: "관심 종목", market: "시장", news: "뉴스" }[mTab] }));
  const body = !d ? [h("p", { class: "m-empty", text: "데이터를 모으는 중입니다." })]
    : mTab === "watch" ? mWatch() : mTab === "market" ? mMarket(d) : mTab === "news" ? mNews(d) : mToday(d);
  root.replaceChildren(head, title, h("main", { class: "m-body" }, ...body),
    h("nav", { class: "m-nav", "aria-label": "탭" }, M_TABS.map(([k, label, ic]) => h("button", { type: "button",
      class: k === mTab ? "on" : null, "aria-current": k === mTab ? "page" : null, onclick: () => mGo(k) }, icon(ic), h("span", { text: label })))));
  initTheme(theme);
}

// 전체 터미널을 보다가 간단한 화면으로 돌아오는 버튼
(function () {
  const back = h("button", { type: "button", class: "m-back", onclick: () => mFull(false) }, icon("chevL"), "간단히 보기");
  document.body.append(back);
  renderMobile(typeof DATA !== "undefined" ? DATA : null);
})();
