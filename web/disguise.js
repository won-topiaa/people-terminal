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
const dState = { sheet: null, cell: [3, 0], slide: 0, mail: 0, read: new Set([0]) };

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
  if (d.us && d.mode !== "MORNING") sum.push([c("미국장"), c(d.us.indices.map((q) => `${q.name} ${pct(q.change_pct)}`).join(" · "))]);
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
    const q = (typeof watchQuotes !== "undefined" ? watchQuotes : {})[w.code] || {};
    wl.push([c("관심 종목"), c(q.name || w.name, "", q.url || ""), c(q.price_text || "-"), c(pct(q.change_pct), tone(q.change_pct))]);
  });
  const e = d.etf || {};
  (e.up || []).forEach((s) => wl.push([c("오른 섹터"), c(`${s.name} (${s.lead.name})`), c(""), c(pct(s.today), tone(s.today))]));
  (e.down || []).forEach((s) => wl.push([c("내린 섹터"), c(`${s.name} (${s.lead.name})`), c(""), c(pct(s.today), tone(s.today))]));
  out.push({ name: "관심", sender: "관심 항목 알림", subject: "관심 항목 현황", title: "관심 항목", head: ["구분", "이름", "현재가", "등락"], widths: [100, 300, 120, 90], rows: wl });

  const nw = [];
  (b.clusters || []).forEach((cl) => nw.push([c("국내"), c(cl.headline, "", ((cl.articles || [])[0] || {}).link || ""), c(`기사 ${cl.count}건`)]));
  ((d.world || {}).articles || []).forEach((a) => nw.push([c("해외"), c(a.title_ko || a.title, "", a.link), c(a.source)]));
  out.push({ name: "뉴스", sender: "뉴스 클리핑", subject: `뉴스 클리핑 (${nw.length}건)`, title: "뉴스 클리핑", head: ["구분", "제목", "출처"], widths: [60, 620, 130], rows: nw });

  const cl = (d.checkpoints || []).map((ev) => [c(ev.d_day === 0 ? "D-day" : `D-${ev.d_day}`), c(when(ev)), c(ev.title, "", ev.source), c(ev.why)]);
  out.push({ name: "일정", sender: "일정 알림", subject: "다가오는 주요 일정 안내", title: "주요 일정", head: ["D-day", "일시", "일정", "내용"], widths: [70, 140, 170, 420], rows: cl });
  return out;
}

const plain = (row) => row.map((x) => x.v).filter(Boolean).join(" · ");
function cellNode(tag, x, attrs = {}) {
  const cls = [x.tone && x.tone !== "flat" ? `dz-${x.tone}` : "", x.link ? "dz-link" : "", attrs.class || ""].filter(Boolean).join(" ");
  return h(tag, { ...attrs, class: cls || null, title: x.link ? "두 번 누르면 원문" : null,
    ondblclick: x.link ? () => window.open(x.link, "_blank", "noopener") : null }, x.v);
}
function dTable(sec, max) {
  const rows = max ? sec.rows.slice(0, max) : sec.rows;
  return h("table", { class: "dz-table" },
    max && sec.rows.length > max ? h("caption", { text: `외 ${sec.rows.length - max}건` }) : null,
    h("thead", null, h("tr", null, sec.head.map((t) => h("th", { text: t })))),
    h("tbody", null, rows.length ? rows.map((r) => h("tr", null, r.map((x) => cellNode("td", x))))
      : [h("tr", null, h("td", { colspan: sec.head.length, text: "내용 없음" }))]));
}
const menuBar = (names) => h("div", { class: "dz-menus" }, names.map((n) => n === "보기"
  ? h("button", { type: "button", class: "dz-menu", onclick: (e) => viewMenu(e.currentTarget) }, n)
  : h("span", { class: "dz-menu", text: n })));
const titleBar = (mode, name, right) => h("div", { class: "dz-titlebar" },
  h("img", { src: D_MODES[mode].fav, alt: "", width: 16, height: 16 }), h("span", { class: "dz-file", text: name }),
  h("span", { class: "dz-saved", text: right || "저장됨" }));

// ---------------------------------------------------------------- 스프레드시트

const COLS = "ABCDEFGHIJKL".split("");
function renderSheet(S) {
  const sec = S.find((s) => s.name === dState.sheet) || S[0] || { name: "Sheet1", title: "", head: [], rows: [], widths: [] };
  dState.sheet = sec.name;
  // 칸 배치: 1행 제목, 3행 머리글, 4행부터 내용
  const grid = [];
  grid[0] = [cellOf(sec.title)];
  grid[2] = sec.head.map((t) => cellOf(t));
  sec.rows.forEach((r, i) => { grid[3 + i] = r; });
  const nRows = Math.max(40, grid.length + 8);
  const [cr, cc] = dState.cell;
  const sel = ((grid[cr] || [])[cc]) || cellOf("");
  const widths = COLS.map((_, i) => sec.widths[i] || 84);
  const pick = (r, c) => { dState.cell = [r, c]; renderDisguise(DATA); };
  const table = h("table", { class: "dz-grid" },
    h("colgroup", null, h("col", { style: "width:42px" }), widths.map((w) => h("col", { style: `width:${w}px` }))),
    h("thead", null, h("tr", null, h("th", { class: "dz-corner" }), COLS.map((l, i) => h("th", { class: i === cc ? "on" : null, text: l })))),
    h("tbody", null, Array.from({ length: nRows }, (_, r) => h("tr", null,
      h("th", { class: r === cr ? "on" : null, text: r + 1 }),
      COLS.map((_, c) => {
        const x = (grid[r] || [])[c] || cellOf("");
        const cls = [r === 0 && c === 0 ? "dz-title" : "", r === 2 && x.v ? "dz-head" : "", r === cr && c === cc ? "dz-sel" : ""].filter(Boolean).join(" ");
        return cellNode("td", x, { class: cls, onclick: () => pick(r, c) });
      })))));
  const tabs = h("div", { class: "dz-tabs" },
    h("span", { class: "dz-tabnav", text: "◀ ▶" }),
    S.map((s) => h("button", { type: "button", class: s.name === sec.name ? "on" : null, onclick: () => { dState.sheet = s.name; dState.cell = [3, 0]; renderDisguise(DATA); } }, s.name)),
    h("span", { class: "dz-plus", text: "+" }));
  const nums = sec.rows.flatMap((r) => r.map((x) => parseFloat(x.v.replace(/[,%원$p+]/g, "")))).filter((v) => Number.isFinite(v));
  return h("div", { class: "dz-app dz-sheet" },
    titleBar("sheet", D_MODES.sheet.title()),
    menuBar(["파일", "홈", "삽입", "페이지 레이아웃", "수식", "데이터", "검토", "보기"]),
    h("div", { class: "dz-tools" }, ["맑은 고딕 ▾", "11 ▾", "가", "가", "가", "|", "≡", "≡", "≡", "|", "₩", "%", ",", "|", "Σ ▾", "정렬 ▾"].map((t) => h("span", { text: t }))),
    h("div", { class: "dz-fbar" }, h("span", { class: "dz-name", text: `${COLS[cc]}${cr + 1}` }), h("span", { class: "dz-fx", text: "fx" }), h("span", { class: "dz-formula", text: sel.v })),
    h("div", { class: "dz-gridwrap" }, table),
    tabs,
    h("div", { class: "dz-status" }, h("span", { text: "준비" }), h("span", { text: nums.length ? `개수: ${nums.length}` : "" }), h("span", { text: "100%" })));
}

// ---------------------------------------------------------------- 슬라이드

function slideBody(sec, i, S) {
  if (i === 0) {
    const d = DATA || {}, day = d.now ? new Date(d.now).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", timeZone: "Asia/Seoul" }) : "";
    return [h("div", { class: "dz-cover" }, h("h1", { text: "시장 동향 보고" }), h("p", { text: day }), h("p", { class: "dz-muted", text: "업무 보고 자료" }))];
  }
  if (sec.name === "요약") {
    return [h("h2", { text: sec.title }), h("ul", { class: "dz-bullets" }, sec.rows.slice(1).map((r) => h("li", null, h("b", { text: `${r[0].v}  ` }), r[1].v)))];
  }
  return [h("h2", { text: sec.title }), dTable(sec, 9)];
}
function renderSlides(S) {
  const slides = [{ name: "표지", title: "시장 동향 보고" }, ...S];
  const i = Math.min(dState.slide, slides.length - 1);
  dState.slide = i;
  const go = (k) => { dState.slide = k; renderDisguise(DATA); };
  const notes = i === 0 || slides[i].name === "요약" ? ((DATA || {}).briefing || {}).lines || [] : [];
  return h("div", { class: "dz-app dz-slides" },
    titleBar("slides", D_MODES.slides.title()),
    menuBar(["파일", "홈", "삽입", "디자인", "전환", "애니메이션", "슬라이드 쇼", "검토", "보기"]),
    h("div", { class: "dz-body" },
      h("div", { class: "dz-thumbs" }, slides.map((s, k) => h("button", { type: "button", class: k === i ? "on" : null, onclick: () => go(k), "aria-label": `슬라이드 ${k + 1}` },
        h("span", { class: "dz-num", text: k + 1 }),
        h("span", { class: "dz-mini" }, h("b", { text: s.title }), h("i"), h("i"), h("i"))))),
      h("div", { class: "dz-stage" },
        h("div", { class: "dz-canvas" }, ...slideBody(slides[i], i, S)),
        h("div", { class: "dz-notes", text: notes.length ? notes.join("\n") : "클릭하여 슬라이드 노트 추가" }))),
    h("div", { class: "dz-status" }, h("span", { text: `슬라이드 ${i + 1}/${slides.length}` }), h("span", { text: "한국어" }), h("span", { text: "100%" })));
}

// ---------------------------------------------------------------- 메일

function renderMail(S) {
  const i = Math.min(dState.mail, Math.max(0, S.length - 1));
  dState.mail = i;
  dState.read.add(i);
  const d = DATA || {}, time = d.now ? hm(d.now) : "";
  const unread = S.filter((_, k) => !dState.read.has(k)).length;
  const sec = S[i];
  const open = (k) => { dState.mail = k; renderDisguise(DATA); };
  return h("div", { class: "dz-app dz-mail" },
    h("div", { class: "dz-mailbar" },
      h("img", { src: D_MODES.mail.fav, alt: "", width: 18, height: 18 }), h("b", { text: "메일" }),
      h("span", { class: "dz-search", text: "메일 검색" }),
      h("button", { type: "button", class: "dz-menu", onclick: (e) => viewMenu(e.currentTarget) }, "보기"),
      h("span", { class: "dz-newmail", text: "새 메일" })),
    h("div", { class: "dz-body" },
      h("div", { class: "dz-folders" }, [["받은편지함", unread || ""], ["중요 편지함", ""], ["보낸편지함", ""], ["임시 보관함", ""], ["보관함", ""], ["지운 편지함", ""]]
        .map(([n, k], j) => h("div", { class: j === 0 ? "on" : null }, h("span", { text: n }), h("b", { text: k })))),
      h("div", { class: "dz-list" }, S.map((s, k) => h("button", { type: "button", class: [k === i ? "on" : "", dState.read.has(k) ? "" : "unread"].join(" "), onclick: () => open(k) },
        h("span", { class: "dz-from" }, h("b", { text: s.sender }), h("small", { text: time })),
        h("span", { class: "dz-subj", text: s.subject }),
        h("span", { class: "dz-prev", text: s.rows.length ? plain(s.rows[0]) : "" })))),
      h("div", { class: "dz-reader" }, sec ? [
        h("h1", { text: sec.subject }),
        h("div", { class: "dz-meta" }, h("b", { text: sec.sender }), h("span", { text: `받는 사람: 나 · ${time}` })),
        h("p", { text: "공유드립니다." }),
        dTable(sec),
      ] : h("p", { class: "dz-muted", text: "메일을 불러오는 중" }))));
}

// ---------------------------------------------------------------- 그리기 · 키

function renderDisguise(d) {
  const root = $("#disguise");
  if (!root || !dMode) return;
  const S = sections(d);
  const scroller = root.querySelector(".dz-gridwrap, .dz-reader, .dz-stage");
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
  if (e.key === "Escape") { closeDMenus(); return; }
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
    renderDisguise(DATA);
  }
});
document.addEventListener("click", (e) => {
  if (!e.target.closest(".dz-drop, .dz-menu, #disguiseMenu, #disguiseBtn")) closeDMenus();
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
