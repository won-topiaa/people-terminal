"use strict";
// 회사용 위장 화면: 같은 데이터를 스프레드시트 · 슬라이드 · 메일 모양으로 보여 준다.
// - 위쪽 막대의 '회사용 화면 엑셀 · PPT · 메일'로 고르고, ` 키(숫자 1 왼쪽)로 터미널 ↔ 마지막으로 고른 위장 화면을 바로 오간다.
// - 고른 화면은 이 브라우저에 기억해, 다음에 열면 처음부터 그 모양으로 뜬다. 탭 제목·아이콘도 바뀐다.
// - 특정 회사 제품을 흉내 내지 않고 흔한 사무용 프로그램의 일반적인 모양만 따른다(상표·로고 없음).
// app.js의 DATA · WATCH · watchQuotes · pct · fmt · tone · hm · pp · mon · md · when 을 같이 쓴다.

const D_KEY = "pt.disguise", D_LAST = "pt.disguise.last";
const D_ORIG_TITLE = "worker's terminal", D_ORIG_FAV = "favicon.svg";
// 영어 화면이면 위장 화면도 영어(파일 이름·메뉴·표 머리글·메일 제목까지). t(한국어, 영어)는 i18n.js
const monthTag = () => t(`${new Date().getMonth() + 1}월`, new Date().toLocaleDateString("en-US", { month: "short" }));
const svgUri = (inner) => "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">${inner}</svg>`);
const D_MODES = {
  sheet: { title: () => t(`업무현황_${monthTag()}.xlsx`, `Status_Report_${monthTag()}.xlsx`),
    fav: svgUri('<rect width="32" height="32" rx="6" fill="#217346"/><path d="M8 11h16M8 16.5h16M8 22h16M14 8v17" stroke="#fff" stroke-width="2"/>') },
  slides: { title: () => t(`${monthTag()} 업무보고.pptx`, `${monthTag()} Work Report.pptx`),
    fav: svgUri('<rect width="32" height="32" rx="6" fill="#c4502b"/><rect x="7.5" y="8.5" width="17" height="11.5" rx="1.5" fill="#fff"/><path d="M16 20v4M12 25h8" stroke="#fff" stroke-width="2" stroke-linecap="round"/>') },
  mail: { title: () => t("받은편지함 - 메일", "Inbox - Mail"),
    fav: svgUri('<rect width="32" height="32" rx="6" fill="#1d5fae"/><rect x="6.5" y="9.5" width="19" height="13" rx="2" fill="#fff"/><path d="m7.5 10.5 8.5 6.5 8.5-6.5" stroke="#1d5fae" stroke-width="2" fill="none"/>') },
};
const dRead = (k) => { try { return localStorage.getItem(k) || ""; } catch (_) { return ""; } };
const dWrite = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch (_) { /* 기억만 못 함 */ } };
let dMode = !["watchlist", "about"].includes(new URLSearchParams(location.search).get("view"))
  && D_MODES[dRead(D_KEY)] ? dRead(D_KEY) : "";
let dLast = D_MODES[dRead(D_LAST)] ? dRead(D_LAST) : "sheet";
const dState = { sheet: null, cell: [3, 0], slide: 0, mail: 0, mailOpen: false, read: new Set() };

// ---------------------------------------------------------------- 켜고 끄기

function setDisguise(mode) {
  dMode = D_MODES[mode] ? mode : "";
  if (dMode) { dLast = dMode; dWrite(D_LAST, dMode); }
  dWrite(D_KEY, dMode);
  applyDisguise();
}
function applyDisguise() {
  document.documentElement.classList.toggle("disguise-on", !!dMode);
  if (!watchOnly) document.title = dMode ? D_MODES[dMode].title() : D_ORIG_TITLE;
  const fav = document.querySelector('link[rel="icon"]');
  if (fav) { fav.href = dMode ? D_MODES[dMode].fav : D_ORIG_FAV; fav.type = "image/svg+xml"; }
  closeDMenus();
  renderDisguise(typeof DATA !== "undefined" ? DATA : null);
}
function closeDMenus() {
  document.querySelectorAll(".dz-drop").forEach((m) => m.remove());
}

// 위장 화면 안의 '보기' 메뉴: 여기서 다른 모양이나 터미널로 돌아간다
function viewMenu(anchor) {
  const open = document.querySelector(".dz-drop");
  closeDMenus();
  if (open) return;
  const r = anchor.getBoundingClientRect();
  const items = [["", t("기본 보기", "Default view")], ["sheet", t("표 보기", "Sheet view")], ["slides", t("슬라이드 보기", "Slide view")], ["mail", t("메일 보기", "Mail view")]];
  const drop = h("div", { class: "dz-drop", role: "menu", style: `left:${Math.min(r.left, innerWidth - 190)}px;top:${r.bottom + 2}px` },
    ...items.map(([m, label]) => h("button", { type: "button", role: "menuitem", class: m === dMode ? "on" : "", onclick: () => setDisguise(m) }, label)));
  document.body.append(drop);
}

// ---------------------------------------------------------------- 데이터 → 표 묶음

const cellOf = (v, tone = "", link = "") => ({ v: v == null ? "" : String(v), tone, link });
const sgn = (v) => (v == null ? "" : `${v > 0 ? "+" : ""}${v}`);

function sections(d) {
  if (!d) return [];
  const L = d.life || {}, b = d.briefing || {}, temp = b.temperature || {};
  const day = when({ date: d.now.slice(0, 10), time_kst: "" });  // 11/19(목) · Thu, Nov 19 — 서버 시각은 한국 시간
  const out = [];
  const c = cellOf;

  const sum = [[c(t("기준")), c(`${day} ${hm(d.now)}`)], [c(t("시장 온도")), c(temp.score == null ? pendingText() : `${temp.score} / 100 (${t(b.label || "-")})`)],
    ...briefLines(b).list.map((l, i) => [c(t(`요약 ${i + 1}`, `Summary ${i + 1}`)), c(l)])];
  const week = d.mode === "WEEKEND" ? ((d.week || {}).indices || []) : [];
  if (week.length) sum.push([c(t("이번 주")), c(week.map((q) => `${t(q.name)} ${pct(q.change_pct)}`).join(" · "))]);
  else if (d.us && d.mode !== "MORNING") sum.push([c(t("미국장")), c(d.us.indices.map((q) => `${t(q.name)} ${pct(q.change_pct)}`).join(" · "))]);
  out.push({ id: "sum", name: t("요약", "Summary"), sender: t("일일 리포트", "Daily Report"), subject: t(`[일일] ${day} 현황 요약`, `[Daily] Status summary · ${day}`),
    title: t(`일일 현황 (${day})`, `Daily status (${day})`), head: [t("항목", "Item"), t("내용", "Details")], widths: [110, 620], rows: sum });

  const mk = [];
  d.indices.forEach((q) => mk.push([c(t("지수", "Index")), c(t(q.name)), c(fmt(q.value)), c(pct(q.change_pct), tone(q.change_pct))]));
  (L.fx || []).forEach((q) => mk.push([c(t("환율")), c(t(q.name)), c(fmt(q.value, q.value < 300 ? 2 : 1)), c(pct(q.change_pct), tone(q.change_pct))]));
  macroOf(d).filter((q) => q.key !== "usdkrw").forEach((q) => mk.push([c(t("금리·유가·코인")), c(t(q.name)), c(quoteValue(q)),
    c(q.change_text, q.key === "us10y" ? tone(q.change) : tone(q.change_pct))]));
  out.push({ id: "market", name: t("시장", "Markets"), sender: t("시장 데이터", "Market Data"), subject: t(`${day} 시장 데이터`, `Market data · ${day}`),
    title: t("시장 현황"), head: [t("구분", "Category"), t("항목", "Item"), t("현재가"), t("등락")], widths: [110, 140, 120, 90], rows: mk });

  const gz = [], fg = L.fear_greed, sm = L.semi;
  if (fg) {
    gz.push([c(t("공포탐욕지수")), c(t("기존 · CNN")), c(fg.cnn.score), c(t(fg.cnn.band)), c(sgn(fg.cnn.change), tone(fg.cnn.change))]);
    fg.rfg.forEach((x) => gz.push([c(t("공포탐욕지수")), c(t(`실질 · ${x.name}`, `Real · ${t(x.name)}`)), c(x.score), c(t(x.band)), c(sgn(x.change), tone(x.change))]));
  }
  if (sm) {
    gz.push([c(t("반도체 공포탐욕")), c(t("합계")), c(sm.score), c(t(sm.band)), c(sgn(sm.change), tone(sm.change))]);
    sm.markets.forEach((m) => gz.push([c(t("반도체 공포탐욕")), c(t(m.key === "US" ? "미국" : "국내")), c(m.score), c(t(m.band)), c(sgn(m.change), tone(m.change))]));
  }
  gz.push([c(t("시장 온도")), c(t("종합", "Overall")), c(temp.score ?? pendingText()), c(t(b.label || "-")), c("")]);
  out.push({ id: "mood", name: t("지표", "Indicators"), sender: t("지표 모니터링", "Indicator Monitoring"), subject: t("지표 점검 결과 공유", "Indicator check results"),
    title: t("심리 지표", "Sentiment indicators"), head: [t("구분", "Category"), t("항목", "Item"), t("점수", "Score"), t("구간", "Zone"), t("전일", "1D")],
    widths: [130, 140, 70, 100, 70], rows: gz });

  const lf = [], changed = (at) => (at ? t(`${md(at)} 변경`, `Changed ${md(at)}`) : "");
  if (L.rates) {
    const r = L.rates;
    lf.push([c(t("금리")), c(t("기준금리")), c(`${r.base.value.toFixed(2)}%`), c(changed(r.base.changed_at)), c("")]);
    r.items.forEach((x) => { const dd = bondDd(x.key); lf.push([c(t("금리")), c(t(x.name)), c(rateText(x, dd)), c(pp(x.change, dd), tone(x.change)), c(DAILY_RATE.has(x.key) ? md(x.as_of) : mon(x.as_of))]); });
  }
  const u = L.us_rates;
  if (u) {
    if (u.policy) lf.push([c(t("금리(미국)", "Rates (US)")), c(t("미국 기준금리")), c(fedRange(u.policy)), c(changed(u.policy.changed_at)), c("")]);
    u.items.forEach((x) => { const dd = bondDd(x.key); lf.push([c(t("금리(미국)", "Rates (US)")), c(t(x.name)), c(`${x.value.toFixed(dd)}%`), c(pp(x.change, dd), tone(x.change)), c(md(x.as_of))]); });
  }
  if (L.prices) [L.prices.cpi, ...L.prices.items].forEach((x) => lf.push([c(t("물가")), c(t(x.name)), c(`${x.value.toFixed(1)}%`), c(pp(x.change, 1), tone(x.change)), c(mon(x.as_of))]));
  if (L.us_prices) [L.us_prices.cpi, ...L.us_prices.items].forEach((x) => lf.push([c(t("물가(미국)", "Inflation (US)")), c(t(x.name)), c(`${x.value.toFixed(1)}%`), c(pp(x.change, 1), tone(x.change)), c(mon(x.as_of))]));
  if (L.house) [L.house.seoul, ...L.house.regions.slice(0, 4)].forEach((x) => lf.push([c(t("아파트 공포탐욕", "Apartment sentiment")), c(t(x.name)), c(Math.round(x.score)), c(t(x.band)), c(mon(L.house.month))]));
  out.push({ id: "life", name: t("생활", "Economy"), sender: t("경영지원팀", "Business Support"), subject: t("금리·물가 동향", "Rates & inflation update"),
    title: t("금리 · 물가 · 부동산", "Rates · Inflation · Housing"), head: [t("구분", "Category"), t("항목", "Item"), t("값"), t("변화", "Change"), t("기준", "As of")],
    widths: [130, 120, 80, 100, 70], rows: lf });

  const wl = [];
  (typeof WATCH !== "undefined" ? WATCH : []).forEach((w) => {
    const v = watchView(w);
    wl.push([c(w.kind === "ind" ? t("관심 지표", "Indicator") : t("관심 종목", "Stock")), c(v.name, "", v.url || ""), c(v.value), c(v.chg, v.tone)]);
  });
  const e = d.etf || {};
  (e.up || []).forEach((s) => wl.push([c(t("오른 섹터", "Gaining sector")), c(`${t(s.name)} (${nameOf(s.lead)})`), c(""), c(pct(s.today), tone(s.today))]));
  (e.down || []).forEach((s) => wl.push([c(t("내린 섹터", "Declining sector")), c(`${t(s.name)} (${nameOf(s.lead)})`), c(""), c(pct(s.today), tone(s.today))]));
  out.push({ id: "watch", name: t("관심"), sender: t("관심 항목 알림", "Watchlist Alerts"), subject: t("관심 항목 현황", "Watchlist status"),
    title: t("관심 항목", "Watchlist"), head: [t("구분", "Type"), t("이름", "Name"), t("현재가"), t("등락")], widths: [100, 300, 120, 90], rows: wl });

  const nw = [];
  (b.clusters || []).forEach((cl) => nw.push([c(t("국내", "Korea")), c(enOr(cl.headline, cl.headline_en), "", ((cl.articles || [])[0] || {}).link || ""),
    c(t(`기사 ${cl.count}건`, `${cl.count} articles`))]));
  ((d.world || {}).articles || []).forEach((a) => nw.push([c(t("해외", "World")), c(language === "en" ? a.title || a.title_ko : a.title_ko || a.title, "", a.link), c(a.source)]));
  out.push({ id: "news", name: t("뉴스"), sender: t("뉴스 클리핑", "News Clipping"), subject: t(`뉴스 클리핑 (${nw.length}건)`, `News clipping (${nw.length})`),
    title: t("뉴스 클리핑", "News clipping"), head: [t("구분", "Type"), t("제목", "Headline"), t("출처", "Source")], widths: [60, 620, 130], rows: nw });

  const cl = calEvents(d).slice(0, 10).map((ev) => [c(ev.d_day === 0 ? "D-day" : `D-${ev.d_day}`), c(when(ev)), c(eventTitle(ev), "", ev.source), c(enOr(ev.why, ev.why_en))]);
  out.push({ id: "cal", name: t("일정"), sender: t("일정 알림", "Calendar"), subject: t("다가오는 주요 일정 안내", "Upcoming key events"),
    title: t("주요 일정"), head: ["D-day", t("일시", "When"), t("일정", "Event"), t("내용", "Details")], widths: [70, 140, 170, 420], rows: cl });
  return out;
}

const plain = (row) => row.map((x) => x.v).filter(Boolean).join(" · ");
function cellNode(tag, x, attrs = {}) {
  const cls = [x.tone && x.tone !== "flat" ? `dz-${x.tone}` : "", x.link ? "dz-link" : "", attrs.class || ""].filter(Boolean).join(" ");
  return h(tag, { ...attrs, class: cls || null, title: x.link ? t("두 번 누르면 원문", "Double-click to open the source") : null,
    ondblclick: x.link && isWeb(x.link) ? () => window.open(x.link, "_blank", "noopener") : null }, x.v);  // 기사 주소는 바깥 RSS라 http(s)만
}
function dTable(sec, max) {
  const rows = max ? sec.rows.slice(0, max) : sec.rows;
  return h("table", { class: "dz-table" },
    max && sec.rows.length > max ? h("caption", { text: t(`외 ${sec.rows.length - max}건`, `+${sec.rows.length - max} more`) }) : null,
    h("thead", null, h("tr", null, sec.head.map((x) => h("th", { text: x })))),
    h("tbody", null, rows.length ? rows.map((r) => h("tr", null, r.map((x) => cellNode("td", x))))
      : [h("tr", null, h("td", { colspan: sec.head.length, text: t("내용 없음", "No data") }))]));
}
// ---------------------------------------------------------------- 사무용 프로그램 틀(제목 줄 · 탭 줄 · 리본)
// 데스크톱 스프레드시트·프레젠테이션 프로그램의 흔한 모양. 상표·로고·제품 이름은 넣지 않는다.
Object.assign(ICONS, {
  clip: '<rect width="8" height="4" x="8" y="2" rx="1" ry="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>',
  scissors: '<circle cx="6" cy="6" r="3"/><path d="M8.12 8.12 12 12"/><path d="M20 4 8.12 15.88"/><circle cx="6" cy="18" r="3"/><path d="M14.8 14.8 20 20"/>',
  copy: '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  brush: '<path d="m14.622 17.897-10.68-2.913"/><path d="M18.376 2.622a1 1 0 1 1 3.002 3.002L17.36 9.643a.5.5 0 0 0 0 .707l.944.944a2.41 2.41 0 0 1 0 3.408l-.944.944a.5.5 0 0 1-.707 0L8.354 7.348a.5.5 0 0 1 0-.707l.944-.944a2.41 2.41 0 0 1 3.408 0l.944.944a.5.5 0 0 0 .707 0z"/><path d="M9 8c-1.804 2.71-3.97 3.46-6.583 3.948a.507.507 0 0 0-.302.819l7.32 8.883a1 1 0 0 0 1.185.204C12.735 20.405 16 16.792 16 15"/>',
  bucket: '<path d="m19 11-8-8-8.6 8.6a2 2 0 0 0 0 2.8l5.2 5.2c.8.8 2 .8 2.8 0L19 11Z"/><path d="m5 2 5 5"/><path d="M2 13h15"/><path d="M22 20a2 2 0 1 1-4 0c0-1.6 1.7-2.4 2-4 .3 1.6 2 2.4 2 4Z"/>',
  borders: '<rect width="18" height="18" x="3" y="3" stroke-dasharray="2 2.5"/><path d="M3 21h18"/>',
  alignL: '<line x1="21" x2="3" y1="6" y2="6"/><line x1="15" x2="3" y1="12" y2="12"/><line x1="17" x2="3" y1="18" y2="18"/>',
  alignC: '<line x1="21" x2="3" y1="6" y2="6"/><line x1="17" x2="7" y1="12" y2="12"/><line x1="19" x2="5" y1="18" y2="18"/>',
  alignR: '<line x1="21" x2="3" y1="6" y2="6"/><line x1="21" x2="9" y1="12" y2="12"/><line x1="21" x2="7" y1="18" y2="18"/>',
  alignJ: '<line x1="3" x2="21" y1="6" y2="6"/><line x1="3" x2="21" y1="12" y2="12"/><line x1="3" x2="21" y1="18" y2="18"/>',
  vTop: '<path d="M3 3h18"/><rect width="4" height="11" x="6" y="7" rx="1"/><rect width="4" height="7" x="14" y="7" rx="1"/>',
  vMid: '<path d="M3 12h3M10 12h4M18 12h3"/><rect width="4" height="14" x="6" y="5" rx="1"/><rect width="4" height="8" x="14" y="8" rx="1"/>',
  vBot: '<path d="M3 21h18"/><rect width="4" height="11" x="6" y="6" rx="1"/><rect width="4" height="7" x="14" y="10" rx="1"/>',
  orient: '<path d="M4 20 18 6"/><path d="M12 6h6v6"/><path d="M4 12h5M4 16h3"/>',
  indDec: '<polyline points="7 8 3 12 7 16"/><line x1="21" x2="11" y1="12" y2="12"/><line x1="21" x2="11" y1="6" y2="6"/><line x1="21" x2="11" y1="18" y2="18"/>',
  indInc: '<polyline points="3 8 7 12 3 16"/><line x1="21" x2="11" y1="12" y2="12"/><line x1="21" x2="11" y1="6" y2="6"/><line x1="21" x2="11" y1="18" y2="18"/>',
  wrap: '<line x1="3" x2="21" y1="6" y2="6"/><path d="M3 12h15a3 3 0 1 1 0 6h-4"/><polyline points="16 16 14 18 16 20"/><line x1="3" x2="10" y1="18" y2="18"/>',
  merge: '<rect width="18" height="18" x="3" y="3" rx="1"/><path d="M12 3v5M12 16v5M7 12h10"/><path d="m14 10 2 2-2 2M10 10l-2 2 2 2"/>',
  tbl: '<path d="M12 3v18"/><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M3 15h18"/>',
  cond: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M7 8h4M7 12h7M7 16h10"/>',
  palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
  plusSq: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M8 12h8"/><path d="M12 8v8"/>',
  minusSq: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M8 12h8"/>',
  sigma: '<path d="M18 7V5a1 1 0 0 0-1-1H6.5a.5.5 0 0 0-.4.8l4.5 6a2 2 0 0 1 0 2.4l-4.5 6a.5.5 0 0 0 .4.8H17a1 1 0 0 0 1-1v-2"/>',
  down: '<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>',
  eraser: '<path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21"/><path d="M22 21H7"/><path d="m5 11 9 9"/>',
  sortf: '<path d="m3 16 4 4 4-4"/><path d="M7 20V4"/><path d="M20 8h-5"/><path d="M15 10V6.5a2.5 2.5 0 0 1 5 0V10"/><path d="M15 14h5l-5 6h5"/>',
  save: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
  undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>',
  redo: '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3l3 2.7"/>',
  bulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
  share: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><line x1="19" x2="19" y1="8" y2="14"/><line x1="22" x2="16" y1="11" y2="11"/>',
  listB: '<line x1="8" x2="21" y1="6" y2="6"/><line x1="8" x2="21" y1="12" y2="12"/><line x1="8" x2="21" y1="18" y2="18"/><line x1="3" x2="3.01" y1="6" y2="6"/><line x1="3" x2="3.01" y1="12" y2="12"/><line x1="3" x2="3.01" y1="18" y2="18"/>',
  listN: '<line x1="10" x2="21" y1="6" y2="6"/><line x1="10" x2="21" y1="12" y2="12"/><line x1="10" x2="21" y1="18" y2="18"/><path d="M4 6h1v4"/><path d="M4 10h2"/><path d="M6 18H4c0-1 2-2 2-3s-1-1.5-2-1"/>',
  spacing: '<path d="m3 8 3-3 3 3"/><path d="m3 16 3 3 3-3"/><path d="M6 5v14"/><path d="M12 7h9M12 12h9M12 17h9"/>',
  cols: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 3v18"/>',
  textdir: '<path d="M4 4h10M9 4v12"/><path d="m16 14 3 3 3-3"/><path d="M19 4v13"/>',
  shapes: '<path d="M8.3 10a.7.7 0 0 1-.626-1.079L11.4 3a.7.7 0 0 1 1.198-.043L16.3 8.9a.7.7 0 0 1-.572 1.1Z"/><rect x="3" y="14" width="7" height="7" rx="1"/><circle cx="17.5" cy="17.5" r="3.5"/>',
  pointer: '<path d="M12.586 12.586 19 19"/><path d="M3.688 3.037a.497.497 0 0 0-.651.651l6.5 15.999a.501.501 0 0 0 .947-.062l1.569-6.083a2 2 0 0 1 1.448-1.479l6.124-1.579a.5.5 0 0 0 .063-.947z"/>',
  replace: '<path d="M14 4a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1z"/><path d="M14 15a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1z"/><path d="m3 7 3 3 3-3"/><path d="M6 10V5a2 2 0 0 1 2-2h2"/>',
  layout: '<rect width="18" height="7" x="3" y="3" rx="1"/><rect width="9" height="7" x="3" y="14" rx="1"/><rect width="5" height="7" x="16" y="14" rx="1"/>',
  rotate: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  slideNew: '<rect width="18" height="13" x="3" y="4" rx="1"/><path d="M12 8v5M9.5 10.5h5"/><path d="M8 21h8"/>',
  vNormal: '<rect width="18" height="18" x="3" y="3"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>',
  vPage: '<rect width="14" height="18" x="5" y="3"/><path d="M8 7h8M8 11h8"/>',
  vBreak: '<rect width="18" height="18" x="3" y="3"/><path d="M12 3v18" stroke-dasharray="2 2"/>',
  vSorter: '<rect width="7" height="5" x="3" y="5"/><rect width="7" height="5" x="14" y="5"/><rect width="7" height="5" x="3" y="14"/><rect width="7" height="5" x="14" y="14"/>',
  vRead: '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>',
  vShow: '<rect width="18" height="13" x="3" y="4" rx="1"/><path d="m10 8 5 2.5-5 2.5z"/>',
  notes: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M8 13h8M8 17h5"/>',
  comment: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
  wMin: '<path d="M5 12h14"/>',
  wMax: '<rect width="14" height="14" x="5" y="5"/>',
  rOpts: '<rect width="18" height="14" x="3" y="5"/><path d="M3 9h18"/><path d="m10 13 2 2 2-2"/>',
});

// 리본 부품
const rb = {
  big: (ic, label, drop = true) => h("span", { class: "rb-big" }, icon(ic), h("span", { text: label + (drop ? " ▾" : "") })),
  sm: (ic, label, drop) => h("span", { class: "rb-sm" }, icon(ic), label ? h("span", { text: label }) : null, drop ? h("i", { text: "▾" }) : null),
  txt: (t, cls, drop) => h("span", { class: `rb-sm rb-txt ${cls || ""}` }, h("b", { text: t }), drop ? h("i", { text: "▾" }) : null),
  color: (ic, bar) => h("span", { class: "rb-sm rb-color" }, icon(ic), h("u", { style: `background:${bar}` }), h("i", { text: "▾" })),
  box: (text, w) => h("span", { class: "rb-box", style: `width:${w}px` }, h("span", { text }), h("i", { text: "▾" })),
  stack: (...k) => h("div", { class: "rb-stack" }, k),
  row: (...k) => h("div", { class: "rb-row" }, k),
  col: (...k) => h("div", { class: "rb-col" }, k),
  group: (label, ...k) => h("div", { class: "rb-group" }, h("div", { class: "rb-items" }, k),
    h("div", { class: "rb-label" }, h("span", { text: label }), h("i", { class: "rb-launch", text: "↘" }))),
};

const OF_TAB = { 파일: "File", 홈: "Home", 삽입: "Insert", "페이지 레이아웃": "Page Layout", 수식: "Formulas", 데이터: "Data", 검토: "Review",
  보기: "View", 도움말: "Help", 디자인: "Design", 전환: "Transitions", 애니메이션: "Animations", "슬라이드 쇼": "Slide Show" };
function officeTop(app, file, tabs) {
  return [
    h("div", { class: "of-title" },
      h("span", { class: "of-qa" }, icon("save"), icon("undo"), icon("redo"), h("i", { text: "▾" })),
      h("span", { class: "of-file", text: `${file}  -  ${t("저장됨", "Saved")}` }),
      h("span", { class: "of-win" }, h("span", { class: "of-user", text: t("나", "Me") }), icon("rOpts"), icon("wMin"), icon("wMax"), icon("x"))),
    h("div", { class: "of-tabs" },
      tabs.map((k) => k === "보기"
        ? h("button", { type: "button", class: "dz-menu of-tab", onclick: (e) => viewMenu(e.currentTarget) }, t(k, OF_TAB[k]))
        : h("span", { class: `of-tab${k === "홈" ? " on" : ""}`, text: t(k, OF_TAB[k] || k) })),
      h("span", { class: "of-tell" }, icon("bulb"), h("span", { text: t("수행할 작업을 알려 주세요", "Tell me what you want to do") })),
      h("span", { class: "of-share" }, icon("share"), h("span", { text: t("공유", "Share") }))),
  ];
}
const zoomBar = (views) => h("span", { class: "of-zoom" }, views.map((v, k) => h("span", { class: `of-view${k === 0 ? " on" : ""}` }, icon(v))),
  h("span", { class: "of-zbtn", text: "−" }), h("span", { class: "of-ztrack" }, h("span")), h("span", { class: "of-zbtn", text: "+" }), h("span", { text: "100%" }));

// ---------------------------------------------------------------- 스프레드시트

const COLS = "ABCDEFGHIJKLMN".split("");
const NUMLIKE = /^[+\-−]?[$₩]?[\d,]+(\.\d+)?(%p?|원|만 원|bn)?$|^[+\-]?\d+(\.\d+)?$/;
function renderSheet(S) {
  const sec = S.find((s) => s.id === dState.sheet) || S[0] || { id: "", name: "Sheet1", title: "", head: [], rows: [], widths: [] };
  dState.sheet = sec.id;
  // 칸 배치: 1행 제목, 3행 표 머리글(필터 단추), 4행부터 줄무늬 표
  const grid = [];
  grid[0] = [cellOf(sec.title)];
  grid[2] = sec.head.map((t) => cellOf(t));
  sec.rows.forEach((r, i) => { grid[3 + i] = r; });
  const tableEnd = 3 + sec.rows.length, tableCols = sec.head.length;
  const nRows = Math.max(42, grid.length + 10);
  const [cr, cc] = dState.cell;
  const sel = ((grid[cr] || [])[cc]) || cellOf("");
  const widths = COLS.map((_, i) => sec.widths[i] || 72);
  const pick = (r, c) => { dState.cell = [r, c]; renderDisguise(DATA); };
  const table = h("table", { class: "xl-grid" },
    h("colgroup", null, h("col", { style: "width:46px" }), widths.map((w) => h("col", { style: `width:${w}px` }))),
    h("thead", null, h("tr", null, h("th", { class: "xl-corner" }, h("span")), COLS.map((l, i) => h("th", { class: i === cc ? "on" : null, text: l })))),
    h("tbody", null, Array.from({ length: nRows }, (_, r) => h("tr", null,
      h("th", { class: r === cr ? "on" : null, text: r + 1 }),
      COLS.map((_, c) => {
        const x = (grid[r] || [])[c] || cellOf("");
        const inTable = c < tableCols && r >= 3 && r < tableEnd;
        const cls = [r === 0 && c === 0 ? "xl-title" : "", r === 2 && c < tableCols ? "xl-head" : "",
          inTable ? (r % 2 ? "xl-band" : "xl-row") : "", NUMLIKE.test(x.v.trim()) && r > 2 ? "xl-num" : "",
          r === cr && c === cc ? "xl-sel" : ""].filter(Boolean).join(" ");
        return cellNode("td", x, { class: cls, onclick: () => pick(r, c) });
      })))));
  const numSel = NUMLIKE.test(sel.v.trim()) && cr > 2 ? parseFloat(sel.v.replace(/[^\d.\-]/g, "")) : null;
  const A = t("가", "A"), font = t("맑은 고딕", "Arial");
  const ribbon = h("div", { class: "of-ribbon xl" },
    rb.group(t("클립보드", "Clipboard"), rb.big("clip", t("붙여넣기", "Paste")), rb.stack(rb.sm("scissors", t("잘라내기", "Cut")), rb.sm("copy", t("복사", "Copy"), true), rb.sm("brush", t("서식 복사", "Format Painter")))),
    rb.group(t("글꼴", "Font"), rb.col(rb.row(rb.box(font, 128), rb.box("11", 44), rb.txt(`${A}↑`), rb.txt(`${A}↓`)),
      rb.row(rb.txt(t("가", "B"), "b"), rb.txt(t("가", "I"), "i"), rb.txt(t("가", "U"), "u", true), rb.sm("borders", "", true), rb.color("bucket", "#ffff00"), rb.color("alignJ", "#ff0000"), rb.txt(t("내천", "abc"), "s", true)))),
    rb.group(t("맞춤", "Alignment"), rb.col(rb.row(rb.sm("vTop"), rb.sm("vMid"), rb.sm("vBot"), rb.sm("orient", "", true), rb.sm("wrap", t("텍스트 줄 바꿈", "Wrap Text"))),
      rb.row(rb.sm("alignL"), rb.sm("alignC"), rb.sm("alignR"), rb.sm("indDec"), rb.sm("indInc"), rb.sm("merge", t("병합하고 가운데 맞춤", "Merge & Center"), true)))),
    rb.group(t("표시 형식", "Number"), rb.col(rb.row(rb.box(t("일반", "General"), 132)), rb.row(rb.txt(t("₩", "$"), "", true), rb.txt("%"), rb.txt(","), rb.txt(".0→.00"), rb.txt(".00→.0")))),
    rb.group(t("스타일", "Styles"), rb.big("cond", t("조건부 서식", "Conditional Formatting")), rb.big("tbl", t("표 서식", "Format as Table")), rb.big("palette", t("셀 스타일", "Cell Styles"))),
    rb.group(t("셀", "Cells"), rb.big("plusSq", t("삽입", "Insert")), rb.big("minusSq", t("삭제", "Delete")), rb.big("gear", t("서식", "Format"))),
    rb.group(t("편집", "Editing"), rb.stack(rb.sm("sigma", t("자동 합계", "AutoSum"), true), rb.sm("down", t("채우기", "Fill"), true), rb.sm("eraser", t("지우기", "Clear"), true)),
      rb.big("sortf", t("정렬 및 필터", "Sort & Filter")), rb.big("search", t("찾기 및 선택", "Find & Select"))));
  return h("div", { class: "dz-app of xl-app" },
    ...officeTop("sheet", D_MODES.sheet.title(), ["파일", "홈", "삽입", "페이지 레이아웃", "수식", "데이터", "검토", "보기", "도움말"]),
    ribbon,
    h("div", { class: "xl-fbar" },
      h("span", { class: "xl-name" }, h("span", { text: `${COLS[cc]}${cr + 1}` }), h("i", { text: "▾" })),
      h("span", { class: "xl-fbtn" }, h("span", { text: "⋮" }), h("span", { text: "✕" }), h("span", { text: "✓" }), h("i", { text: "fx" })),
      h("span", { class: "xl-formula", text: sel.v })),
    h("div", { class: "dz-gridwrap" }, table),
    h("div", { class: "xl-tabs" },
      h("span", { class: "xl-tabnav" }, h("span", { text: "◀" }), h("span", { text: "▶" })),
      S.map((s) => h("button", { type: "button", class: s.id === sec.id ? "on" : null, onclick: () => { dState.sheet = s.id; dState.cell = [3, 0]; renderDisguise(DATA); } }, s.name)),
      h("span", { class: "xl-plus", text: "⊕" })),
    h("div", { class: "of-status" },
      h("span", { text: t("준비", "Ready") }),
      h("span", { class: "of-sum", text: numSel != null && Number.isFinite(numSel) ? t(`평균: ${sel.v}    개수: 1    합계: ${sel.v}`, `Average: ${sel.v}    Count: 1    Sum: ${sel.v}`) : (sel.v ? t("개수: 1", "Count: 1") : "") }),
      zoomBar(["vNormal", "vPage", "vBreak"])));
}

// ---------------------------------------------------------------- 슬라이드

function slideContent(sec, i) {
  if (i === 0) {
    const d = DATA || {}, day = d.now ? new Date(d.now).toLocaleDateString(t("ko-KR", "en-US"), { year: "numeric", month: "long", day: "numeric", timeZone: "Asia/Seoul" }) : "";
    return [h("div", { class: "pp-cover" }, h("h1", { text: t("시장 동향 보고", "Market Update") }), h("p", { text: day }))];
  }
  if (sec.id === "sum") {
    return [h("h2", { text: sec.title }), h("ul", { class: "pp-bullets" }, sec.rows.slice(1).map((r) => h("li", null, h("b", { text: `${r[0].v}: ` }), r[1].v)))];
  }
  return [h("h2", { text: sec.title }), dTable(sec, 8)];
}
function renderSlides(S) {
  const slides = [{ id: "cover", name: t("표지", "Cover"), title: t("시장 동향 보고", "Market Update") }, ...S];
  const i = Math.min(dState.slide, slides.length - 1);
  dState.slide = i;
  const go = (k) => { dState.slide = k; renderDisguise(DATA); };
  const notes = i === 0 || slides[i].id === "sum" ? briefLines((DATA || {}).briefing || {}).list : [];
  const A = t("가", "A");
  const ribbon = h("div", { class: "of-ribbon pp" },
    rb.group(t("클립보드", "Clipboard"), rb.big("clip", t("붙여넣기", "Paste")), rb.stack(rb.sm("scissors", t("잘라내기", "Cut")), rb.sm("copy", t("복사", "Copy"), true), rb.sm("brush", t("서식 복사", "Format Painter")))),
    rb.group(t("슬라이드", "Slides"), rb.big("slideNew", t("새 슬라이드", "New Slide")), rb.stack(rb.sm("layout", t("레이아웃", "Layout"), true), rb.sm("rotate", t("다시 설정", "Reset")), rb.sm("folder", t("구역", "Section"), true))),
    rb.group(t("글꼴", "Font"), rb.col(rb.row(rb.box(t("맑은 고딕 (본문)", "Arial (Body)"), 150), rb.box("18", 44), rb.txt(`${A}↑`), rb.txt(`${A}↓`), rb.sm("eraser")),
      rb.row(rb.txt(t("가", "B"), "b"), rb.txt(t("가", "I"), "i"), rb.txt(t("가", "U"), "u"), rb.txt("abc", "st"), rb.txt("S", "sh"), rb.txt(`${A}↔`, "", true), rb.txt("Aa", "", true), rb.color("alignJ", "#c00000")))),
    rb.group(t("단락", "Paragraph"), rb.col(rb.row(rb.sm("listB", "", true), rb.sm("listN", "", true), rb.sm("indDec"), rb.sm("indInc"), rb.sm("spacing", "", true)),
      rb.row(rb.sm("alignL"), rb.sm("alignC"), rb.sm("alignR"), rb.sm("alignJ"), rb.sm("cols", "", true), rb.sm("textdir", "", true)))),
    rb.group(t("그리기", "Drawing"), h("span", { class: "pp-shapes" }, ["▭", "○", "△", "⬠", "▷", "☆", "⬭", "◇", "⎔", "{ }", "↗", "⌒"].map((g) => h("i", { text: g }))),
      rb.big("layers", t("정렬", "Arrange")), rb.big("palette", t("빠른 스타일", "Quick Styles")), rb.stack(rb.color("bucket", "#4472c4"), rb.color("brush", "#2f528f"), rb.sm("shapes", "", true))),
    rb.group(t("편집", "Editing"), rb.stack(rb.sm("search", t("찾기", "Find")), rb.sm("replace", t("바꾸기", "Replace"), true), rb.sm("pointer", t("선택", "Select"), true))));
  return h("div", { class: "dz-app of pp-app" },
    ...officeTop("slides", D_MODES.slides.title(), ["파일", "홈", "삽입", "디자인", "전환", "애니메이션", "슬라이드 쇼", "검토", "보기", "도움말"]),
    ribbon,
    h("div", { class: "pp-body" },
      // 썸네일은 큰 슬라이드와 같은 1000px 크기로 그려 줄여 보인다(격자 칸 너비에 맞추면 글자 크기가 0으로 계산됐다)
      h("div", { class: "pp-thumbs" }, slides.map((s, k) => h("div", { role: "button", tabindex: 0, class: `pp-thumb${k === i ? " on" : ""}`,
        onclick: () => go(k), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(k); } }, "aria-label": t(`슬라이드 ${k + 1}`, `Slide ${k + 1}`) },
        h("span", { class: "pp-num", text: k + 1 }),
        h("div", { class: "pp-frame" }, h("div", { class: "pp-canvas pp-mini" }, ...slideContent(s, k)))))),
      h("div", { class: "dz-stage pp-stage" },
        h("div", { class: "pp-canvas" }, ...slideContent(slides[i], i)),
        h("div", { class: `pp-notes${notes.length ? "" : " empty"}`, text: notes.length ? notes.join("\n") : t("슬라이드 노트를 추가하려면 클릭하십시오", "Click to add notes") }))),
    h("div", { class: "of-status" },
      h("span", null, h("span", { text: t(`슬라이드 ${i + 1}/${slides.length}`, `Slide ${i + 1} of ${slides.length}`) }), h("span", { class: "of-sep", text: t("한국어", "English (United States)") })),
      h("span", { class: "of-mid" }, h("span", null, icon("notes"), ` ${t("슬라이드 노트", "Notes")}`), h("span", null, icon("comment"), ` ${t("메모", "Comments")}`)),
      zoomBar(["vNormal", "vSorter", "vRead", "vShow"])));
}

// 웹 메일(지메일과 비슷한 배치·색, 로고·이름은 없음): 목록을 누르면 그 자리에 메일이 열린다
Object.assign(ICONS, {
  menu: '<line x1="4" x2="20" y1="12" y2="12"/><line x1="4" x2="20" y1="6" y2="6"/><line x1="4" x2="20" y1="18" y2="18"/>',
  sliders: '<line x1="21" x2="14" y1="4" y2="4"/><line x1="10" x2="3" y1="4" y2="4"/><line x1="21" x2="12" y1="12" y2="12"/><line x1="8" x2="3" y1="12" y2="12"/><line x1="21" x2="16" y1="20" y2="20"/><line x1="12" x2="3" y1="20" y2="20"/><line x1="14" x2="14" y1="2" y2="6"/><line x1="8" x2="8" y1="10" y2="14"/><line x1="16" x2="16" y1="18" y2="22"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  gear: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  apps: '<circle cx="5" cy="5" r="1.6" fill="currentColor"/><circle cx="12" cy="5" r="1.6" fill="currentColor"/><circle cx="19" cy="5" r="1.6" fill="currentColor"/><circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/><circle cx="5" cy="19" r="1.6" fill="currentColor"/><circle cx="12" cy="19" r="1.6" fill="currentColor"/><circle cx="19" cy="19" r="1.6" fill="currentColor"/>',
  pencil: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/>',
  inbox: '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  send: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
  file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
  chevD: '<path d="m6 9 6 6 6-6"/>',
  tag: '<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z"/><circle cx="7.5" cy="7.5" r=".5" fill="currentColor"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="12" cy="5" r="1"/><circle cx="12" cy="19" r="1"/>',
  arrowL: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
  archive: '<rect width="20" height="5" x="2" y="3" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
  reply: '<polyline points="9 17 4 12 9 7"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/>',
  forward: '<polyline points="15 17 20 12 15 7"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/>',
  square: '<rect width="18" height="18" x="3" y="3" rx="2"/>',
  envelope: '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
});
const AVATAR = ["#1a73e8", "#e8710a", "#188038", "#a142f4", "#d93025", "#12b5cb", "#9334e6"];
const ampm = (iso) => {
  if (!iso) return "";
  const [hh, mm] = hm(iso).split(":").map(Number);
  const clock = `${hh % 12 || 12}:${String(mm).padStart(2, "0")}`;
  return t(`${hh < 12 ? "오전" : "오후"} ${clock}`, `${clock} ${hh < 12 ? "AM" : "PM"}`);
};
const gIcon = (name, label, onclick) => h("button", { type: "button", class: "gm-ib", "aria-label": label, title: label, onclick }, icon(name));

function renderMail(S) {
  const i = Math.min(dState.mail, Math.max(0, S.length - 1));
  dState.mail = i;
  const d = DATA || {}, time = ampm(d.now);
  const unread = S.filter((_, k) => !dState.read.has(k)).length;
  const open = (k) => { dState.mail = k; dState.mailOpen = true; dState.read.add(k); renderDisguise(DATA); };
  const back = () => { dState.mailOpen = false; renderDisguise(DATA); };
  const avatar = (name, k) => h("span", { class: "gm-av", style: `background:${AVATAR[k % AVATAR.length]}`, text: (name || "?").slice(0, 1) });

  const top = h("div", { class: "gm-top" },
    gIcon("menu", t("기본 메뉴", "Main menu")),
    h("span", { class: "gm-brand" }, h("img", { src: D_MODES.mail.fav, alt: "", width: 26, height: 26 }), h("span", { text: t("메일", "Mail") })),
    h("div", { class: "gm-search" }, icon("search"), h("span", { text: t("메일 검색", "Search mail") }), icon("sliders")),
    h("div", { class: "gm-right" }, gIcon("help", t("지원", "Support")),
      gIcon("gear", t("보기 설정", "Settings"), (e) => viewMenu(e.currentTarget)), gIcon("apps", t("앱", "Apps")), h("span", { class: "gm-me", text: t("나", "Me") })));

  const nav = h("nav", { class: "gm-nav" },
    h("span", { class: "gm-compose" }, icon("pencil"), h("span", { text: t("편지쓰기", "Compose") })),
    ...[["inbox", t("받은편지함", "Inbox"), unread || ""], ["star", t("별표편지함", "Starred"), ""], ["clock", t("다시 알림 항목", "Snoozed"), ""], ["send", t("보낸편지함", "Sent"), ""],
      ["file", t("임시보관함", "Drafts"), ""], ["chevD", t("더보기", "More"), ""]].map(([ic, n, k], j) =>
      h("div", { class: `gm-folder${j === 0 ? " on" : ""}` }, icon(ic), h("span", { text: n }), h("b", { text: k }))),
    h("div", { class: "gm-labels" }, h("span", { text: t("라벨", "Labels") }), h("span", { class: "gm-plus", text: "+" })),
    ...[t("업무", "Work"), t("보고", "Reports")].map((n) => h("div", { class: "gm-folder" }, icon("tag"), h("span", { text: n }), h("b"))));

  let main;
  if (dState.mailOpen && S[i]) {
    const sec = S[i];
    main = h("div", { class: "gm-main" },
      h("div", { class: "gm-tools" }, gIcon("arrowL", t("받은편지함으로 돌아가기", "Back to Inbox"), back), gIcon("archive", t("보관처리", "Archive"), back),
        gIcon("trash", t("삭제", "Delete"), back), gIcon("envelope", t("읽지 않음으로 표시", "Mark as unread"), back), gIcon("clock", t("다시 알림", "Snooze")), gIcon("more", t("더보기", "More")),
        h("span", { class: "gm-count", text: `${i + 1} / ${S.length}` })),
      h("div", { class: "gm-read" },
        h("div", { class: "gm-subj" }, h("h1", { text: sec.subject }), h("span", { class: "gm-chip", text: t("받은편지함", "Inbox") })),
        h("div", { class: "gm-from" }, avatar(sec.sender, i),
          h("div", null, h("b", { text: sec.sender }), h("small", { text: t("나에게 ▾", "to me ▾") })),
          h("span", { class: "gm-when", text: time }), gIcon("star", t("별표", "Star")), gIcon("reply", t("답장", "Reply")), gIcon("more", t("더보기", "More"))),
        h("div", { class: "gm-body" }, h("p", { text: t("공유드립니다.", "Sharing this for your reference.") }), dTable(sec)),
        h("div", { class: "gm-replies" }, h("span", { class: "gm-pill" }, icon("reply"), t("답장", "Reply")), h("span", { class: "gm-pill" }, icon("forward"), t("전달", "Forward")))));
  } else {
    main = h("div", { class: "gm-main" },
      h("div", { class: "gm-tools" }, h("span", { class: "gm-check" }, icon("square"), icon("chevD")), gIcon("refresh", t("새로고침", "Refresh")), gIcon("more", t("더보기", "More")),
        h("span", { class: "gm-count", text: S.length ? `1–${S.length}/${S.length}` : "" })),
      h("div", { class: "gm-cats" }, [["inbox", t("기본", "Primary")], ["tag", t("프로모션", "Promotions")], ["users", t("소셜", "Social")]].map(([ic, n], j) =>
        h("span", { class: j === 0 ? "on" : null }, icon(ic), n))),
      h("div", { class: "gm-list" }, S.map((s, k) => h("button", { type: "button",
        class: ["gm-row", dState.read.has(k) ? "read" : "", k === i ? "focus" : ""].filter(Boolean).join(" "), onclick: () => open(k) },
        icon("square"), icon("star"),
        h("span", { class: "gm-sender", text: s.sender }),
        h("span", { class: "gm-line" }, h("b", { text: s.subject }), h("span", { text: ` - ${s.rows.length ? plain(s.rows[0]) : ""}` })),
        h("span", { class: "gm-time", text: time })))));
  }
  return h("div", { class: "dz-app gm" }, top, h("div", { class: "gm-body-wrap" }, nav, main));
}

// ---------------------------------------------------------------- 그리기 · 키

function renderDisguise(d) {
  const root = $("#disguise");
  if (!root || !dMode) return;
  const S = sections(d);
  const scroller = root.querySelector(".dz-gridwrap, .gm-list, .gm-read, .dz-stage");
  const keep = scroller ? [scroller.className, scroller.scrollTop, scroller.scrollLeft] : null;
  root.replaceChildren(dMode === "sheet" ? renderSheet(S) : dMode === "slides" ? renderSlides(S) : renderMail(S));
  if (keep) {  // 1분마다 다시 그려도 보던 자리 그대로
    const again = root.querySelector(`.${keep[0].split(" ")[0]}`);
    if (again) { again.scrollTop = keep[1]; again.scrollLeft = keep[2]; }
  }
}

document.addEventListener("keydown", (e) => {
  if (watchOnly || document.documentElement.classList.contains("landing-on")) return;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (e.key === "`" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) {
    e.preventDefault();
    setDisguise(dMode ? "" : dLast);
    return;
  }
  if (!dMode || typing) return;
  if (e.key === "Escape") {
    if (document.querySelector(".dz-drop")) closeDMenus();
    else if (dMode === "mail" && dState.mailOpen) { dState.mailOpen = false; renderDisguise(DATA); }
    return;
  }
  if (dMode === "slides" && /^(ArrowDown|ArrowRight|PageDown|ArrowUp|ArrowLeft|PageUp)$/.test(e.key)) {
    e.preventDefault();
    dState.slide = Math.max(0, dState.slide + (/Down|Right/.test(e.key) ? 1 : -1));
    renderDisguise(DATA);
  } else if (dMode === "sheet" && /^Arrow/.test(e.key)) {
    e.preventDefault();
    const [r, c] = dState.cell;
    dState.cell = [Math.max(0, r + (e.key === "ArrowDown") - (e.key === "ArrowUp")), Math.min(COLS.length - 1, Math.max(0, c + (e.key === "ArrowRight") - (e.key === "ArrowLeft")))];
    renderDisguise(DATA);
  } else if (dMode === "mail" && /^(ArrowDown|ArrowUp)$/.test(e.key)) {
    e.preventDefault();
    dState.mail = Math.max(0, dState.mail + (e.key === "ArrowDown" ? 1 : -1));
    if (dState.mailOpen) dState.read.add(dState.mail);
    renderDisguise(DATA);
  } else if (dMode === "mail" && e.key === "Enter" && !dState.mailOpen) {
    dState.mailOpen = true;
    dState.read.add(dState.mail);
    renderDisguise(DATA);
  }
});
document.addEventListener("click", (e) => {
  if (!e.target.closest(".dz-drop, .dz-menu, .gm-ib")) closeDMenus();
});

// 언어를 바꾸면 탭 제목(파일 이름)도 그 말로. 표·메일은 app.js render()가 다시 그린다
document.addEventListener("pt:language", () => { if (dMode) document.title = D_MODES[dMode].title(); });

// 터미널 위쪽 막대의 '회사용 화면 엑셀 · PPT · 메일': 누르면 바로 그 모양으로
document.querySelectorAll(".dz-pick [data-dz]").forEach((b) => b.addEventListener("click", () => setDisguise(b.dataset.dz)));
applyDisguise();
