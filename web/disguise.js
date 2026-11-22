"use strict";
// 회사용 위장 화면: 같은 데이터를 스프레드시트 · 슬라이드 · 메일 모양으로 보여 준다.
// - 위쪽 막대의 가방 버튼으로 고르고, ` 키(숫자 1 왼쪽)로 터미널 ↔ 마지막으로 고른 위장 화면을 바로 오간다.
// - 고른 화면은 이 브라우저에 기억해, 다음에 열면 처음부터 그 모양으로 뜬다. 탭 제목·아이콘도 바뀐다.
// - 특정 회사 제품을 흉내 내지 않고 흔한 사무용 프로그램의 일반적인 모양만 따른다(상표·로고 없음).
// app.js의 DATA · WATCH · watchQuotes · pct · fmt · tone · hm · pp · mon · md · when 을 같이 쓴다.

const D_KEY = "pt.disguise", D_LAST = "pt.disguise.last";
const D_ORIG_TITLE = "worker's terminal", D_ORIG_FAV = "favicon.svg";
const monthTag = () => `${new Date().getMonth() + 1}월`;
const svgUri = (inner) => "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">${inner}</svg>`);
const D_MODES = {
  sheet: { label: "스프레드시트", desc: "칸과 시트 탭", title: () => `업무현황_${monthTag()}.xlsx`,
    fav: svgUri('<rect width="32" height="32" rx="6" fill="#217346"/><path d="M8 11h16M8 16.5h16M8 22h16M14 8v17" stroke="#fff" stroke-width="2"/>') },
  slides: { label: "슬라이드", desc: "업무 보고 자료", title: () => `${monthTag()} 업무보고.pptx`,
    fav: svgUri('<rect width="32" height="32" rx="6" fill="#c4502b"/><rect x="7.5" y="8.5" width="17" height="11.5" rx="1.5" fill="#fff"/><path d="M16 20v4M12 25h8" stroke="#fff" stroke-width="2" stroke-linecap="round"/>') },
  mail: { label: "메일", desc: "받은편지함", title: () => "받은편지함 - 메일",
    fav: svgUri('<rect width="32" height="32" rx="6" fill="#1d5fae"/><rect x="6.5" y="9.5" width="19" height="13" rx="2" fill="#fff"/><path d="m7.5 10.5 8.5 6.5 8.5-6.5" stroke="#1d5fae" stroke-width="2" fill="none"/>') },
};
const dRead = (k) => { try { return localStorage.getItem(k) || ""; } catch (_) { return ""; } };
const dWrite = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch (_) { /* 기억만 못 함 */ } };
let dMode = D_MODES[dRead(D_KEY)] ? dRead(D_KEY) : "";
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
  document.title = dMode ? D_MODES[dMode].title() : D_ORIG_TITLE;
  const fav = document.querySelector('link[rel="icon"]');
  if (fav) { fav.href = dMode ? D_MODES[dMode].fav : D_ORIG_FAV; fav.type = "image/svg+xml"; }
  closeDMenus();
  renderDisguise(typeof DATA !== "undefined" ? DATA : null);
}
function closeDMenus() {
  document.querySelectorAll(".dz-drop").forEach((m) => m.remove());
  const menu = $("#disguiseMenu");
  if (menu) { menu.hidden = true; $("#disguiseBtn").setAttribute("aria-expanded", "false"); }
}

// 위장 화면 안의 '보기' 메뉴: 여기서 다른 모양이나 터미널로 돌아간다
function viewMenu(anchor) {
  const open = document.querySelector(".dz-drop");
  closeDMenus();
  if (open) return;
  const r = anchor.getBoundingClientRect();
  const items = [["", "기본 보기"], ["sheet", "표 보기"], ["slides", "슬라이드 보기"], ["mail", "메일 보기"]];
  const drop = h("div", { class: "dz-drop", role: "menu", style: `left:${Math.min(r.left, innerWidth - 190)}px;top:${r.bottom + 2}px` },
    ...items.map(([m, label]) => h("button", { type: "button", role: "menuitem", class: m === dMode ? "on" : "", onclick: () => setDisguise(m) }, label)));
  document.body.append(drop);
}

// ---------------------------------------------------------------- 데이터 → 표 묶음

const cellOf = (v, tone = "", link = "") => ({ v: v == null ? "" : String(v), tone, link });
const sgn = (v) => (v == null ? "" : `${v > 0 ? "+" : ""}${v}`);

function sections(d) {
  if (!d) return [];
  const L = d.life || {}, b = d.briefing || {}, t = b.temperature || {};
  const day = when({ date: d.now.slice(0, 10), time_kst: "" });  // 11/19(목) — 서버 시각은 한국 시간
  const out = [];
  const c = cellOf;

  const sum = [[c("기준"), c(`${day} ${hm(d.now)}`)], [c("시장 온도"), c(`${t.score ?? "-"} / 100 (${b.label || "-"})`)],
    ...(b.lines || []).map((l, i) => [c(`요약 ${i + 1}`), c(l)])];
  const week = d.mode === "WEEKEND" ? ((d.week || {}).indices || []) : [];
  if (week.length) sum.push([c("이번 주"), c(week.map((q) => `${q.name} ${pct(q.change_pct)}`).join(" · "))]);
  else if (d.us && d.mode !== "MORNING") sum.push([c("미국장"), c(d.us.indices.map((q) => `${q.name} ${pct(q.change_pct)}`).join(" · "))]);
  out.push({ name: "요약", sender: "일일 리포트", subject: `[일일] ${day} 현황 요약`, title: `일일 현황 (${day})`, head: ["항목", "내용"], widths: [110, 620], rows: sum });

  const mk = [];
  d.indices.forEach((q) => mk.push([c("지수"), c(q.name), c(fmt(q.value)), c(pct(q.change_pct), tone(q.change_pct))]));
  (L.fx || []).forEach((q) => mk.push([c("환율"), c(q.name), c(fmt(q.value, q.value < 300 ? 2 : 1)), c(pct(q.change_pct), tone(q.change_pct))]));
  d.macro.filter((q) => q.key !== "usdkrw").forEach((q) => mk.push([c("금리·유가·코인"), c(q.name), c(q.value_text),
    c(q.change_text, q.key === "us10y" ? tone(q.change) : tone(q.change_pct))]));
  out.push({ name: "시장", sender: "시장 데이터", subject: `${day} 시장 데이터`, title: "시장 현황", head: ["구분", "항목", "현재가", "등락"], widths: [110, 140, 120, 90], rows: mk });

  const gz = [], fg = L.fear_greed, sm = L.semi;
  if (fg) {
    gz.push([c("공포탐욕지수"), c("기존 · CNN"), c(fg.cnn.score), c(fg.cnn.band), c(sgn(fg.cnn.change), tone(fg.cnn.change))]);
    fg.rfg.forEach((x) => gz.push([c("공포탐욕지수"), c(`실질 · ${x.name}`), c(x.score), c(x.band), c(sgn(x.change), tone(x.change))]));
  }
  if (sm) {
    gz.push([c("반도체 공포탐욕"), c("합계"), c(sm.score), c(sm.band), c(sgn(sm.change), tone(sm.change))]);
    sm.markets.forEach((m) => gz.push([c("반도체 공포탐욕"), c(m.key === "US" ? "미국" : "국내"), c(m.score), c(m.band), c(sgn(m.change), tone(m.change))]));
  }
  gz.push([c("시장 온도"), c("종합"), c(t.score ?? "-"), c(b.label || "-"), c("")]);
  out.push({ name: "지표", sender: "지표 모니터링", subject: "지표 점검 결과 공유", title: "심리 지표", head: ["구분", "항목", "점수", "구간", "전일"], widths: [130, 140, 70, 100, 70], rows: gz });

  const lf = [];
  if (L.rates) {
    const r = L.rates;
    lf.push([c("금리"), c("기준금리"), c(`${r.base.value.toFixed(2)}%`), c(r.base.changed_at ? `${md(r.base.changed_at)} 변경` : ""), c("")]);
    r.items.forEach((x) => { const dd = x.key === "ktb3y" ? 3 : 2; lf.push([c("금리"), c(x.name), c(`${x.value.toFixed(dd)}%`), c(pp(x.change, dd), tone(x.change)), c(x.key === "ktb3y" ? md(x.as_of) : mon(x.as_of))]); });
  }
  if (L.prices) [L.prices.cpi, ...L.prices.items].forEach((x) => lf.push([c("물가"), c(x.name), c(`${x.value.toFixed(1)}%`), c(pp(x.change, 1), tone(x.change)), c(mon(x.as_of))]));
  if (L.house) [L.house.seoul, ...L.house.regions.slice(0, 4)].forEach((x) => lf.push([c("아파트 공포탐욕"), c(x.name), c(Math.round(x.score)), c(x.band), c(mon(L.house.month))]));
  out.push({ name: "생활", sender: "경영지원팀", subject: "금리·물가 동향", title: "금리 · 물가 · 부동산", head: ["구분", "항목", "값", "변화", "기준"], widths: [130, 120, 80, 100, 70], rows: lf });

  const wl = [];
  (typeof WATCH !== "undefined" ? WATCH : []).forEach((w) => {
    const v = watchView(w);
    wl.push([c(w.kind === "ind" ? "관심 지표" : "관심 종목"), c(v.name, "", v.url || ""), c(v.value), c(v.chg, v.tone)]);
  });
  const e = d.etf || {};
  (e.up || []).forEach((s) => wl.push([c("오른 섹터"), c(`${s.name} (${s.lead.name})`), c(""), c(pct(s.today), tone(s.today))]));
  (e.down || []).forEach((s) => wl.push([c("내린 섹터"), c(`${s.name} (${s.lead.name})`), c(""), c(pct(s.today), tone(s.today))]));
  out.push({ name: "관심", sender: "관심 항목 알림", subject: "관심 항목 현황", title: "관심 항목", head: ["구분", "이름", "현재가", "등락"], widths: [100, 300, 120, 90], rows: wl });

  const nw = [];
  (b.clusters || []).forEach((cl) => nw.push([c("국내"), c(cl.headline, "", ((cl.articles || [])[0] || {}).link || ""), c(`기사 ${cl.count}건`)]));
  ((d.world || {}).articles || []).forEach((a) => nw.push([c("해외"), c(a.title_ko || a.title, "", a.link), c(a.source)]));
  out.push({ name: "뉴스", sender: "뉴스 클리핑", subject: `뉴스 클리핑 (${nw.length}건)`, title: "뉴스 클리핑", head: ["구분", "제목", "출처"], widths: [60, 620, 130], rows: nw });

  const cl = calEvents(d).slice(0, 10).map((ev) => [c(ev.d_day === 0 ? "D-day" : `D-${ev.d_day}`), c(when(ev)), c(ev.title, "", ev.source), c(ev.why)]);
  out.push({ name: "일정", sender: "일정 알림", subject: "다가오는 주요 일정 안내", title: "주요 일정", head: ["D-day", "일시", "일정", "내용"], widths: [70, 140, 170, 420], rows: cl });
  return out;
}

const plain = (row) => row.map((x) => x.v).filter(Boolean).join(" · ");
function cellNode(tag, x, attrs = {}) {
  const cls = [x.tone && x.tone !== "flat" ? `dz-${x.tone}` : "", x.link ? "dz-link" : "", attrs.class || ""].filter(Boolean).join(" ");
  return h(tag, { ...attrs, class: cls || null, title: x.link ? "두 번 누르면 원문" : null,
    ondblclick: x.link && isWeb(x.link) ? () => window.open(x.link, "_blank", "noopener") : null }, x.v);  // 기사 주소는 바깥 RSS라 http(s)만
}
function dTable(sec, max) {
  const rows = max ? sec.rows.slice(0, max) : sec.rows;
  return h("table", { class: "dz-table" },
    max && sec.rows.length > max ? h("caption", { text: `외 ${sec.rows.length - max}건` }) : null,
    h("thead", null, h("tr", null, sec.head.map((t) => h("th", { text: t })))),
    h("tbody", null, rows.length ? rows.map((r) => h("tr", null, r.map((x) => cellNode("td", x))))
      : [h("tr", null, h("td", { colspan: sec.head.length, text: "내용 없음" }))]));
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

function officeTop(app, file, tabs) {
  return [
    h("div", { class: "of-title" },
      h("span", { class: "of-qa" }, icon("save"), icon("undo"), icon("redo"), h("i", { text: "▾" })),
      h("span", { class: "of-file", text: `${file}  -  저장됨` }),
      h("span", { class: "of-win" }, h("span", { class: "of-user", text: "나" }), icon("rOpts"), icon("wMin"), icon("wMax"), icon("x"))),
    h("div", { class: "of-tabs" },
      tabs.map((t) => t === "보기"
        ? h("button", { type: "button", class: "dz-menu of-tab", onclick: (e) => viewMenu(e.currentTarget) }, t)
        : h("span", { class: `of-tab${t === "홈" ? " on" : ""}`, text: t })),
      h("span", { class: "of-tell" }, icon("bulb"), h("span", { text: "수행할 작업을 알려 주세요" })),
      h("span", { class: "of-share" }, icon("share"), h("span", { text: "공유" }))),
  ];
}
const zoomBar = (views) => h("span", { class: "of-zoom" }, views.map((v, k) => h("span", { class: `of-view${k === 0 ? " on" : ""}` }, icon(v))),
  h("span", { class: "of-zbtn", text: "−" }), h("span", { class: "of-ztrack" }, h("span")), h("span", { class: "of-zbtn", text: "+" }), h("span", { text: "100%" }));

// ---------------------------------------------------------------- 스프레드시트

const COLS = "ABCDEFGHIJKLMN".split("");
const NUMLIKE = /^[+\-−]?[$₩]?[\d,]+(\.\d+)?(%p?|원|만 원)?$|^[+\-]?\d+(\.\d+)?$/;
function renderSheet(S) {
  const sec = S.find((s) => s.name === dState.sheet) || S[0] || { name: "Sheet1", title: "", head: [], rows: [], widths: [] };
  dState.sheet = sec.name;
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
  const ribbon = h("div", { class: "of-ribbon xl" },
    rb.group("클립보드", rb.big("clip", "붙여넣기"), rb.stack(rb.sm("scissors", "잘라내기"), rb.sm("copy", "복사", true), rb.sm("brush", "서식 복사"))),
    rb.group("글꼴", rb.col(rb.row(rb.box("맑은 고딕", 128), rb.box("11", 44), rb.txt("가↑"), rb.txt("가↓")),
      rb.row(rb.txt("가", "b"), rb.txt("가", "i"), rb.txt("가", "u", true), rb.sm("borders", "", true), rb.color("bucket", "#ffff00"), rb.color("alignJ", "#ff0000"), rb.txt("내천", "s", true)))),
    rb.group("맞춤", rb.col(rb.row(rb.sm("vTop"), rb.sm("vMid"), rb.sm("vBot"), rb.sm("orient", "", true), rb.sm("wrap", "텍스트 줄 바꿈")),
      rb.row(rb.sm("alignL"), rb.sm("alignC"), rb.sm("alignR"), rb.sm("indDec"), rb.sm("indInc"), rb.sm("merge", "병합하고 가운데 맞춤", true)))),
    rb.group("표시 형식", rb.col(rb.row(rb.box("일반", 132)), rb.row(rb.txt("₩", "", true), rb.txt("%"), rb.txt(","), rb.txt(".0→.00"), rb.txt(".00→.0")))),
    rb.group("스타일", rb.big("cond", "조건부 서식"), rb.big("tbl", "표 서식"), rb.big("palette", "셀 스타일")),
    rb.group("셀", rb.big("plusSq", "삽입"), rb.big("minusSq", "삭제"), rb.big("gear", "서식")),
    rb.group("편집", rb.stack(rb.sm("sigma", "자동 합계", true), rb.sm("down", "채우기", true), rb.sm("eraser", "지우기", true)),
      rb.big("sortf", "정렬 및 필터"), rb.big("search", "찾기 및 선택")));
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
      S.map((s) => h("button", { type: "button", class: s.name === sec.name ? "on" : null, onclick: () => { dState.sheet = s.name; dState.cell = [3, 0]; renderDisguise(DATA); } }, s.name)),
      h("span", { class: "xl-plus", text: "⊕" })),
    h("div", { class: "of-status" },
      h("span", { text: "준비" }),
      h("span", { class: "of-sum", text: numSel != null && Number.isFinite(numSel) ? `평균: ${sel.v}    개수: 1    합계: ${sel.v}` : (sel.v ? "개수: 1" : "") }),
      zoomBar(["vNormal", "vPage", "vBreak"])));
}

// ---------------------------------------------------------------- 슬라이드

function slideContent(sec, i) {
  if (i === 0) {
    const d = DATA || {}, day = d.now ? new Date(d.now).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", timeZone: "Asia/Seoul" }) : "";
    return [h("div", { class: "pp-cover" }, h("h1", { text: "시장 동향 보고" }), h("p", { text: day }))];
  }
  if (sec.name === "요약") {
    return [h("h2", { text: sec.title }), h("ul", { class: "pp-bullets" }, sec.rows.slice(1).map((r) => h("li", null, h("b", { text: `${r[0].v}: ` }), r[1].v)))];
  }
  return [h("h2", { text: sec.title }), dTable(sec, 8)];
}
function renderSlides(S) {
  const slides = [{ name: "표지", title: "시장 동향 보고" }, ...S];
  const i = Math.min(dState.slide, slides.length - 1);
  dState.slide = i;
  const go = (k) => { dState.slide = k; renderDisguise(DATA); };
  const notes = i === 0 || slides[i].name === "요약" ? ((DATA || {}).briefing || {}).lines || [] : [];
  const ribbon = h("div", { class: "of-ribbon pp" },
    rb.group("클립보드", rb.big("clip", "붙여넣기"), rb.stack(rb.sm("scissors", "잘라내기"), rb.sm("copy", "복사", true), rb.sm("brush", "서식 복사"))),
    rb.group("슬라이드", rb.big("slideNew", "새 슬라이드"), rb.stack(rb.sm("layout", "레이아웃", true), rb.sm("rotate", "다시 설정"), rb.sm("folder", "구역", true))),
    rb.group("글꼴", rb.col(rb.row(rb.box("맑은 고딕 (본문)", 150), rb.box("18", 44), rb.txt("가↑"), rb.txt("가↓"), rb.sm("eraser")),
      rb.row(rb.txt("가", "b"), rb.txt("가", "i"), rb.txt("가", "u"), rb.txt("abc", "st"), rb.txt("S", "sh"), rb.txt("가↔", "", true), rb.txt("Aa", "", true), rb.color("alignJ", "#c00000")))),
    rb.group("단락", rb.col(rb.row(rb.sm("listB", "", true), rb.sm("listN", "", true), rb.sm("indDec"), rb.sm("indInc"), rb.sm("spacing", "", true)),
      rb.row(rb.sm("alignL"), rb.sm("alignC"), rb.sm("alignR"), rb.sm("alignJ"), rb.sm("cols", "", true), rb.sm("textdir", "", true)))),
    rb.group("그리기", h("span", { class: "pp-shapes" }, ["▭", "○", "△", "⬠", "▷", "☆", "⬭", "◇", "⎔", "{ }", "↗", "⌒"].map((g) => h("i", { text: g }))),
      rb.big("layers", "정렬"), rb.big("palette", "빠른 스타일"), rb.stack(rb.color("bucket", "#4472c4"), rb.color("brush", "#2f528f"), rb.sm("shapes", "", true))),
    rb.group("편집", rb.stack(rb.sm("search", "찾기"), rb.sm("replace", "바꾸기", true), rb.sm("pointer", "선택", true))));
  return h("div", { class: "dz-app of pp-app" },
    ...officeTop("slides", D_MODES.slides.title(), ["파일", "홈", "삽입", "디자인", "전환", "애니메이션", "슬라이드 쇼", "검토", "보기", "도움말"]),
    ribbon,
    h("div", { class: "pp-body" },
      // 썸네일은 큰 슬라이드와 같은 1000px 크기로 그려 줄여 보인다(격자 칸 너비에 맞추면 글자 크기가 0으로 계산됐다)
      h("div", { class: "pp-thumbs" }, slides.map((s, k) => h("div", { role: "button", tabindex: 0, class: `pp-thumb${k === i ? " on" : ""}`,
        onclick: () => go(k), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(k); } }, "aria-label": `슬라이드 ${k + 1}` },
        h("span", { class: "pp-num", text: k + 1 }),
        h("div", { class: "pp-frame" }, h("div", { class: "pp-canvas pp-mini" }, ...slideContent(s, k)))))),
      h("div", { class: "dz-stage pp-stage" },
        h("div", { class: "pp-canvas" }, ...slideContent(slides[i], i)),
        h("div", { class: `pp-notes${notes.length ? "" : " empty"}`, text: notes.length ? notes.join("\n") : "슬라이드 노트를 추가하려면 클릭하십시오" }))),
    h("div", { class: "of-status" },
      h("span", null, h("span", { text: `슬라이드 ${i + 1}/${slides.length}` }), h("span", { class: "of-sep", text: "한국어" })),
      h("span", { class: "of-mid" }, h("span", null, icon("notes"), " 슬라이드 노트"), h("span", null, icon("comment"), " 메모")),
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
  return `${hh < 12 ? "오전" : "오후"} ${hh % 12 || 12}:${String(mm).padStart(2, "0")}`;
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
    gIcon("menu", "기본 메뉴"),
    h("span", { class: "gm-brand" }, h("img", { src: D_MODES.mail.fav, alt: "", width: 26, height: 26 }), h("span", { text: "메일" })),
    h("div", { class: "gm-search" }, icon("search"), h("span", { text: "메일 검색" }), icon("sliders")),
    h("div", { class: "gm-right" }, gIcon("help", "지원"),
      gIcon("gear", "보기 설정", (e) => viewMenu(e.currentTarget)), gIcon("apps", "앱"), h("span", { class: "gm-me", text: "나" })));

  const nav = h("nav", { class: "gm-nav" },
    h("span", { class: "gm-compose" }, icon("pencil"), h("span", { text: "편지쓰기" })),
    ...[["inbox", "받은편지함", unread || ""], ["star", "별표편지함", ""], ["clock", "다시 알림 항목", ""], ["send", "보낸편지함", ""],
      ["file", "임시보관함", ""], ["chevD", "더보기", ""]].map(([ic, n, k], j) =>
      h("div", { class: `gm-folder${j === 0 ? " on" : ""}` }, icon(ic), h("span", { text: n }), h("b", { text: k }))),
    h("div", { class: "gm-labels" }, h("span", { text: "라벨" }), h("span", { class: "gm-plus", text: "+" })),
    ...["업무", "보고"].map((n) => h("div", { class: "gm-folder" }, icon("tag"), h("span", { text: n }), h("b"))));

  let main;
  if (dState.mailOpen && S[i]) {
    const sec = S[i];
    main = h("div", { class: "gm-main" },
      h("div", { class: "gm-tools" }, gIcon("arrowL", "받은편지함으로 돌아가기", back), gIcon("archive", "보관처리", back),
        gIcon("trash", "삭제", back), gIcon("envelope", "읽지 않음으로 표시", back), gIcon("clock", "다시 알림"), gIcon("more", "더보기"),
        h("span", { class: "gm-count", text: `${i + 1} / ${S.length}` })),
      h("div", { class: "gm-read" },
        h("div", { class: "gm-subj" }, h("h1", { text: sec.subject }), h("span", { class: "gm-chip", text: "받은편지함" })),
        h("div", { class: "gm-from" }, avatar(sec.sender, i),
          h("div", null, h("b", { text: sec.sender }), h("small", { text: "나에게 ▾" })),
          h("span", { class: "gm-when", text: time }), gIcon("star", "별표"), gIcon("reply", "답장"), gIcon("more", "더보기")),
        h("div", { class: "gm-body" }, h("p", { text: "공유드립니다." }), dTable(sec)),
        h("div", { class: "gm-replies" }, h("span", { class: "gm-pill" }, icon("reply"), "답장"), h("span", { class: "gm-pill" }, icon("forward"), "전달"))));
  } else {
    main = h("div", { class: "gm-main" },
      h("div", { class: "gm-tools" }, h("span", { class: "gm-check" }, icon("square"), icon("chevD")), gIcon("refresh", "새로고침"), gIcon("more", "더보기"),
        h("span", { class: "gm-count", text: S.length ? `1–${S.length}/${S.length}` : "" })),
      h("div", { class: "gm-cats" }, [["inbox", "기본"], ["tag", "프로모션"], ["users", "소셜"]].map(([ic, n], j) =>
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
  if (!e.target.closest(".dz-drop, .dz-menu, .gm-ib, #disguiseMenu, #disguiseBtn")) closeDMenus();
});

// 터미널 위쪽 막대의 가방 버튼 → 고르는 메뉴
(function initDisguiseMenu() {
  const btn = $("#disguiseBtn"), menu = $("#disguiseMenu");
  if (!btn || !menu) return;
  menu.replaceChildren(
    h("p", { class: "dmenu-t", text: "회사용 화면" }),
    ...Object.entries(D_MODES).map(([k, m]) => h("button", { type: "button", role: "menuitem", onclick: () => setDisguise(k) },
      h("img", { src: m.fav, alt: "", width: 18, height: 18 }), h("span", null, h("b", { text: m.label }), h("small", { text: m.desc })))),
    h("p", { class: "dmenu-k" }, h("kbd", { text: "`" }), " 키로 터미널 ↔ 마지막 화면"));
  btn.addEventListener("click", () => {
    menu.hidden = !menu.hidden;
    btn.setAttribute("aria-expanded", String(!menu.hidden));
  });
})();
applyDisguise();
