"use strict";
// worker's terminal 첫 화면. 서버(/api/terminal)가 있으면 1분마다 다시 받고, 없으면(정적 호스팅) data/terminal.json 한 장.
// 틀: PC = 위쪽 떠 있는 알약 막대 + 보드 머리줄(지수 칩) + 3열 블록 판, 휴대폰 = 한 줄로 쌓고 아래 탭.

const DAYS = ["일", "월", "화", "수", "목", "금", "토"];
let DATA = null, LIVE = false, heatMarket = null;

const pp = (v, d = 2) => (v == null ? "" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%p`);
const mon = (ym) => (ym ? `${Number(ym.slice(5, 7))}월` : "");
const md = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");
const TEMP_TONE = { "극단적 공포": "down", "공포": "down", "중립": "flat", "탐욕": "up", "극단적 탐욕": "up" };
const APT_TONE = { extreme_fear: "down", fear: "down", neutral: "flat", greed: "up", extreme_greed: "up" };

// ---------- 표 조각 (div 격자. 열 너비는 .tbl.q / .w / .kv / .s 가 정한다)
const cell = (cls, text) => h("span", { class: cls, text });
const band = (label, ...rest) => h("div", { class: "tr band" }, h("span", { text: label }), ...rest.map((t) => h("span", { text: t })));
function nameCell(name, sub, open) {
  return h("span", { class: "nm" }, open ? h("span", { class: "open-dot", title: "거래 중" }) : null,
    h("b", { text: name }), sub ? h("small", { text: sub }) : null);
}

// ---------- 브리핑: 시장 온도 + 3줄
function renderBrief(d) {
  const b = d.briefing, t = b.temperature || {};
  // 이름만 (2026-11-21 사용자: 시각은 따로 안 보여도 됨). 쓴 시각은 마우스를 올리면 나온다
  $("#boardTitle").textContent = d.mode_label;
  $("#boardTitle").title = [d.mode_sub, b.at ? `${hm(b.at)} 작성` : ""].filter(Boolean).join(" · ");
  const urgent = /^긴급/.test(b.reason || "");  // 주말 새 소식으로 다시 쓴 건 긴급이 아니다
  $("#urgent").hidden = !urgent;
  if (urgent) $("#urgent").textContent = b.reason;
  $("#aiChip").hidden = b.by !== "ai";
  $("#tempScore").textContent = t.score ?? "--";
  $("#tempBand").textContent = b.label || "-";
  $("#tempBand").className = `band-chip ${TEMP_TONE[b.label] || "flat"}`;
  $("#thermoMark").style.left = `${t.score ?? 50}%`;
  $("#lines").replaceChildren(...b.lines.map((l) => h("li", { text: l })));
  $("#tempComps").replaceChildren(...(t.components || []).map((c) => h("li", null,
    h("span", null, c.name, c.note ? h("small", { text: c.note }) : null),
    h("span", { class: "muted", text: c.value }), h("b", { text: c.score }))));
  renderUS(d);
  renderWeek(d);
  const order = ["MORNING", "LIVE", "EVENING"], at = order.indexOf(d.mode);
  $("#line").classList.toggle("off", d.mode === "WEEKEND");  // 주말엔 하루 노선이 쉰다
  document.querySelectorAll("#line li").forEach((li, i) => { li.classList.toggle("on", i === at); li.classList.toggle("done", i < at); });
}

// 주말 브리핑 안 '이번 주' 줄: 지난주 마지막 종가 → 이번 주 마지막 종가
function renderWeek(d) {
  const w = d.mode === "WEEKEND" && d.week, rows = (w && w.indices) || [];
  $("#weekBox").hidden = !rows.length;
  if (!rows.length) return;
  const first = (rows[0].daily || [])[0];
  $("#weekWhen").textContent = first ? `${md(first.date)}~${md(rows[0].to)}` : `${md(rows[0].to)}까지`;
  $("#weekIdx").replaceChildren(...rows.map((q) => link(q.url, null, h("b", { text: q.name }), h("span", { class: `c ${tone(q.change_pct)}`, text: pct(q.change_pct) }))));
}

// 브리핑 안 '미국장' 줄. 출근 모드는 3줄이 이미 미국장 이야기라 숨긴다. 주말엔 '이번 주' 줄이 대신한다.
function renderUS(d) {
  const us = d.us, off = !us || d.mode === "MORNING" || d.mode === "WEEKEND";
  $("#usBox").hidden = off;
  if (off) return;
  $("#usWhen").textContent = us.open ? "거래 중" : `${md(us.date)} 마감`;
  $("#usWhen").className = `chip ${us.open ? "accent" : ""}`;
  $("#usIdx").replaceChildren(...us.indices.map((q) => link(q.url, null, h("b", { text: q.name }), h("span", { class: `c ${tone(q.change_pct)}`, text: pct(q.change_pct) }))));
  const L = us.leaders || {}, parts = [];
  if (L.n) parts.push(`대형주 ${L.n}개 중 ${L.up}개 상승`);
  const mover = (label, r) => (r ? [" · ", `${label} `, link(r.url, { class: tone(r.change_pct) }, `${r.name} ${pct(r.change_pct)}`)] : []);
  $("#usLine").replaceChildren(...parts, ...mover("강세", L.best), ...mover("약세", L.worst));
  $("#usLine").hidden = !parts.length;
}

// ---------- 공포탐욕지수: 기존(CNN) · 실질(S&P 500 · 나스닥 100)
function renderFG(d) {
  const f = (d.life || {}).fear_greed;
  $("#fg").hidden = !f;
  if (!f) return;
  if (/^https:\/\//.test(f.url || "")) $("#fg").href = f.url;
  $("#fgWhen").textContent = `${md(f.as_of)} 마감`;
  const tile = (label, x) => h("div", { class: "fg-tile" },
    h("div", { class: "fg-l", text: label }),
    h("div", { class: "fg-s" }, h("span", { class: "num", text: x.score }), h("span", { class: `band-chip sm ${TEMP_TONE[x.band] || "flat"}`, text: x.band })),
    x.change == null ? null : h("div", { class: `c ${tone(x.change)}`, text: `전일 ${x.change > 0 ? "+" : ""}${x.change}` }),
    spark(x.spark));
  const [spx, ndx] = f.rfg;
  $("#fgGrid").replaceChildren(tile("기존 · CNN", f.cnn), tile("실질 · S&P 500", spx), tile("실질 · 나스닥 100", ndx));
  $("#fgFoot").textContent = f.cnn.stale_days > 0 ? `CNN 값은 ${md(f.cnn.fg_date)} 기준 · 자료: 실질 공포탐욕지수` : "자료: CNN · 실질 공포탐욕지수";
}

// ---------- 반도체 공포탐욕지수: 미국(SOX)·국내(KODEX 반도체) 점수의 평균
function renderSemi(d) {
  const s = (d.life || {}).semi;
  $("#semi").hidden = !s;
  if (!s) return;
  $("#semiWhen").textContent = md(`${s.as_of.slice(0, 4)}-${s.as_of.slice(4, 6)}-${s.as_of.slice(6, 8)}`);
  $("#semiBig").replaceChildren(...[h("span", { class: "num", text: s.score }),
    h("span", { class: `band-chip sm ${TEMP_TONE[s.band] || "flat"}`, text: s.band }),
    s.change == null ? null : h("span", { class: `c ${tone(s.change)}`, text: `전일 ${s.change > 0 ? "+" : ""}${s.change}` })].filter(Boolean));
  const sp = spark(s.spark);
  sp.classList.add("wide");
  $("#semiSpark").replaceChildren(sp);
  $("#semiTbl").replaceChildren(...s.markets.map((m) => h("div", { class: "tr" },
    link(m.url, { class: "nm" }, h("b", { text: m.name })),
    cell("v", String(m.score)), cell(`c ${TEMP_TONE[m.band] || "flat"}`, m.band))));
  const toneOf = (v) => (v < 45 ? "down" : v <= 55 ? "flat" : "up");
  $("#semiGroups").replaceChildren(...s.markets.map((m) => h("div", { class: "sg" },
    h("div", { class: "sg-h", text: m.key === "US" ? "미국 묶음" : "국내 묶음" }),
    ...m.groups.map((g) => h("div", { class: "sg-row", title: g.weight !== 1 ? `무게 ${g.weight}` : null },
      h("span", { text: g.name }),
      h("span", { class: "sg-bar" }, h("span", { class: toneOf(g.score), style: `width:${Math.max(2, g.score)}%` })),
      h("b", { text: g.score }))))));
  $("#semiComps").replaceChildren(...s.markets.flatMap((m) => [h("li", { class: "grp", text: m.name }),
    ...m.groups.flatMap((g) => [h("li", { class: "sub", text: `${g.name} ${g.score}${g.weight !== 1 ? ` (무게 ${g.weight})` : ""}` }),
      ...g.items.map((c) => h("li", null, h("span", { text: c.name }), h("span", { class: "muted", text: c.value }), h("b", { text: c.score ?? "-" })))])]));
}

// ---------- 시장 현황: 지수 · 환율 · 금리·유가·코인을 묶음 표 하나로
const GLOSS = { ".VIX": "공포지수" };
function qrow(r) {
  return link(r.url, { class: "tr" }, nameCell(r.name, r.sub, r.open), cell("v", r.value),
    cell(`c ${r.tone}`, r.chg), spark(r.spark));
}
function renderMarket(d) {
  const idx = d.indices.map((q) => ({ name: q.name, sub: GLOSS[q.key], open: q.status === "OPEN", url: q.url,
    value: fmt(q.value), chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark }));
  const fx = ((d.life || {}).fx || []).map((q) => ({ name: q.name, url: q.url, value: fmt(q.value, q.value < 300 ? 2 : 1),
    chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark }));
  const other = d.macro.filter((q) => q.key !== "usdkrw").map((q) => {
    const bond = q.key === "us10y";
    return { name: q.name, url: q.url, value: q.value_text, chg: bond ? q.change_text : pct(q.change_pct),
      tone: bond ? tone(q.change) : tone(q.change_pct), spark: q.spark };
  });
  $("#marketTbl").replaceChildren(
    h("div", { class: "tr head" }, h("span"), h("span", { text: "현재가" }), h("span", { text: "등락" }), h("span", { text: "30일" })),
    band("지수"), ...idx.map(qrow),
    ...(fx.length ? [band("환율 (원)"), ...fx.map(qrow)] : []),
    band("금리·유가·코인"), ...other.map(qrow));
}

// ---------- 보드 머리줄 지수 칩: 국내·미국 지수, 달러 환율, 비트코인. 누르면 시장 현황 칸으로
const TICKERS = [["indices", "KOSPI"], ["indices", "KOSDAQ"], ["indices", ".INX"], ["indices", ".IXIC"], ["macro", "usdkrw", "달러"], ["macro", "btc"]];
function renderTickers(d) {
  const chips = TICKERS.map(([from, key, label]) => {
    const q = (d[from] || []).find((x) => x.key === key);
    if (!q) return null;
    const v = from === "indices" ? fmt(q.value) : q.value_text;
    return h("button", { type: "button", class: "tk", title: `${q.name} ${v || ""} ${pct(q.change_pct)}`.trim(), onclick: () => pickPanel("market") },
      from === "indices" && q.status === "OPEN" ? h("span", { class: "open-dot", title: "거래 중" }) : null,  // 환율·코인은 늘 열려 있어 점을 안 붙인다
      h("b", { text: label || q.name }), h("span", { class: `c ${tone(q.change_pct)}`, text: pct(q.change_pct) }));
  }).filter(Boolean);
  $("#tickers").replaceChildren(...chips);
}

// ---------- 관심: 종목과 지표를 함께. 목록은 이 브라우저에만(localStorage). 종목 검색·시세는 서버가 있을 때만.
const WKEY = "pt.watch.v1", WMAX = 10;
// 관심에 넣을 수 있는 지표: [id, 이름, 묶음, 검색에 걸리는 말]. 값은 그때그때 DATA에서 꺼낸다(indView).
const IND = [
  ["KOSPI", "코스피", "지수", "kospi 국내 증시"], ["KOSDAQ", "코스닥", "지수", "kosdaq 국내 증시"],
  [".INX", "S&P 500", "지수", "s&p 미국 증시"], [".IXIC", "나스닥", "지수", "nasdaq 미국 증시"], [".DJI", "다우", "지수", "dow 미국 증시"],
  [".VIX", "VIX", "지수", "vix 공포 변동성"],
  ["usd", "달러 환율", "환율", "usd 원달러"], ["jpy", "엔 환율(100엔)", "환율", "jpy 엔화"], ["eur", "유로 환율", "환율", "eur 유로화"], ["cny", "위안 환율", "환율", "cny 위안화"],
  ["us10y", "미 국채 10년", "금리", "미국 금리 채권"], ["base", "기준금리", "금리", "한국은행 금통위"], ["deposit", "예금 금리", "금리", "정기예금"],
  ["mortgage", "주담대 금리", "금리", "주택담보대출 대출"], ["credit", "신용대출 금리", "금리", "대출"], ["ktb3y", "국고채 3년", "금리", "채권"],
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
function searchInd(q) {
  const s = q.trim().toLowerCase();
  if (!s) return [];
  return IND.filter(([, name, group, alias]) => `${name} ${group} ${alias}`.toLowerCase().includes(s)).slice(0, 6).map(([id]) => indItem(id));
}
function indView(id, d) {
  const none = { value: "-", chg: "", tone: "flat", spark: null, url: null };
  if (!d) return none;
  const L = d.life || {};
  const q = d.indices.find((x) => x.key === id);
  if (q) return { value: fmt(q.value), chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark, url: q.url };
  const fxKey = { usd: "usdkrw", jpy: "jpy", eur: "eur", cny: "cny" }[id];
  if (fxKey) {
    const x = (L.fx || []).find((f) => f.key === fxKey);
    return x ? { value: `${fmt(x.value, x.value < 300 ? 2 : 1)}원`, chg: pct(x.change_pct), tone: tone(x.change_pct), spark: x.spark, url: x.url } : none;
  }
  const m = d.macro.find((x) => x.key === id);
  if (m) return { value: m.value_text, chg: m.key === "us10y" ? m.change_text : pct(m.change_pct), tone: tone(m.key === "us10y" ? m.change : m.change_pct), spark: m.spark, url: m.url };
  const r = L.rates;
  if (id === "base") return r ? { value: `${r.base.value.toFixed(2)}%`, chg: r.next_mpc ? `금통위 D-${r.next_mpc.d_day}` : "", tone: "flat" } : none;
  const ri = r && r.items.find((x) => x.key === id);
  if (ri) { const dd = id === "ktb3y" ? 3 : 2; return { value: `${ri.value.toFixed(dd)}%`, chg: pp(ri.change, dd), tone: tone(ri.change) }; }
  const U = L.us_rates;
  if (id === "fed") return U ? { value: fedRange(U.policy), chg: "", tone: "flat" } : none;  // 범위가 길어 등락 칸까지 쓴다
  const ui = U && U.items.find((x) => x.key === id);
  if (ui) { const dd = id === "us2y" ? 3 : 2; return { value: `${ui.value.toFixed(dd)}%`, chg: pp(ui.change, dd), tone: tone(ui.change) }; }
  const P = L.prices, UP = L.us_prices;
  const pi = (P && { cpi: P.cpi, living: P.items[0], core: P.items[1] }[id]) || (UP && { us_cpi: UP.cpi, us_core: UP.items[0] }[id]);
  if (pi) return { value: `${pi.value.toFixed(1)}%`, chg: pp(pi.change, 1), tone: tone(pi.change), spark: pi.spark };
  const F = L.fear_greed, fi = F && { fg_cnn: F.cnn, fg_spx: F.rfg[0], fg_ndx: F.rfg[1] }[id];
  if (fi) return { value: String(fi.score), chg: fi.band, tone: TEMP_TONE[fi.band] || "flat", spark: fi.spark, url: F.url };
  const SM = L.semi, si = SM && { semi: SM, semi_us: SM.markets[0], semi_kr: SM.markets[1] }[id];
  if (si) return { value: String(si.score), chg: si.band, tone: TEMP_TONE[si.band] || "flat", spark: si.spark, url: si.url };
  if (id === "temp") { const b = d.briefing || {}, t = b.temperature || {}; return { value: String(t.score ?? "-"), chg: b.label || "", tone: TEMP_TONE[b.label] || "flat" }; }
  if (id === "apt" && L.house) { const s = L.house.seoul; return { value: String(Math.round(s.score)), chg: s.band, tone: APT_TONE[s.band_key] || "flat", url: L.house.url }; }
  return none;
}
// 종목이든 지표든 화면에 그릴 한 줄
function watchView(w) {
  if (w.kind === "ind") return { name: w.name, sub: w.market, ...indView(w.code.slice(4), DATA) };
  const q = watchQuotes[w.code] || {};
  return { name: q.name || w.name, sub: w.market || "", value: q.price_text || "-", chg: pct(q.change_pct), tone: tone(q.change_pct), spark: q.spark, url: q.url };
}
function loadWatch() {
  try {
    const v = JSON.parse(localStorage.getItem(WKEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => x && typeof x.code === "string" && typeof x.name === "string"
      && (x.kind !== "ind" || IND_BY[x.code.slice(4)])).slice(0, WMAX) : [];
  } catch (_) { return []; }
}
function saveWatch() { try { localStorage.setItem(WKEY, JSON.stringify(WATCH)); } catch (_) { /* 이번 화면에선 쓴다 */ } }
let WATCH = loadWatch(), watchQuotes = {}, msgTimer = null;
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
  if (typeof renderDisguise === "function") renderDisguise(DATA);
  if (typeof renderMobile === "function") renderMobile(DATA, auto);
}
// 자주 찾는 지표 칩(아직 안 넣은 것만)
function indChips(onAdd) {
  return IND_POPULAR.filter((id) => !isWatched(`ind:${id}`)).slice(0, 6)
    .map((id) => h("button", { type: "button", class: "ind-chip", onclick: () => onAdd(indItem(id)) }, `+ ${IND_BY[id].name}`));
}
function renderWatch() {
  $("#watchAdd").hidden = WATCH.length >= WMAX;
  if (!WATCH.length) toggleWatchSearch(true, false);
  $("#watchChips").replaceChildren(...indChips(addWatch));
  $("#watchTbl").replaceChildren(...(WATCH.length
    ? [h("div", { class: "tr head" }, h("span"), h("span", { text: "값" }), h("span", { text: "등락" }), h("span", { text: "30일" }), h("span")),
      ...WATCH.map((w) => {
        const v = watchView(w);
        // 등락·30일 그래프가 둘 다 없으면(미국 기준금리 '3.75~4.00%' 등) 값이 그 칸들까지 써서 이름이 안 잘리게
        const bare = !v.chg && (v.spark || []).filter((x) => typeof x === "number").length < 2;
        return h("div", { class: "tr hov" },
          link(v.url, { class: "nm" }, h("b", { text: v.name }), h("small", { text: v.sub })),
          ...(bare ? [cell("v span3", v.value)] : [cell("v", v.value), cell(`c ${v.tone}`, v.chg), spark(v.spark)]),
          h("button", { type: "button", class: "del", "aria-label": `${w.name} 빼기`, onclick: () => removeWatch(w.code) }, icon("x")));
      })]
    : [h("p", { class: "empty-note", text: "종목이나 지표를 찾아 넣으세요. 10개까지." })]));
}
function note(text) {
  $("#watchMsg").textContent = text;
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => { $("#watchMsg").textContent = ""; }, 3000);
}
function addWatch(it) {
  if (isWatched(it.code)) { note("이미 있습니다"); return; }
  if (WATCH.length >= WMAX) { note(`${WMAX}개까지 넣을 수 있습니다`); return; }
  WATCH.push(it.kind === "ind" ? { kind: "ind", code: it.code, name: it.name, market: it.market } : { code: it.code, name: it.name, market: it.market || "" });
  saveWatch();
  toggleWatchSearch(false);
  refreshWatch();
}
function removeWatch(code) {
  WATCH = WATCH.filter((x) => x.code !== code);
  saveWatch();
  renderWatch();
  if (typeof renderDisguise === "function") renderDisguise(DATA);
  if (typeof renderMobile === "function") renderMobile(DATA);
}
const toggleInd = (id) => (isWatched(`ind:${id}`) ? removeWatch(`ind:${id}`) : addWatch(indItem(id)));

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
const bShort = (id) => B_SHORT[id] || (IND_BY[id] || {}).name || id;
// 묶음 안 지표 하나: 이름·값·등락
function bMember(id, d) {
  if (id === "flow") {
    const f = (d.flows || []).find((x) => x.market === "KOSPI");
    return f ? { id, name: "외국인(코스피)", value: eok(f.foreign), chg: "", tone: tone(f.foreign) } : null;
  }
  const v = indView(id, d);
  return v.value === "-" ? null : { id, name: bShort(id), value: v.value, chg: v.chg, tone: v.tone };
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
  return { n, k, text: `${bShort(b.pair[0])} · ${bShort(b.pair[1])} 최근 ${n}거래일: ${parts.join(" · ")}` };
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
  if (!want.length) return "이미 모두 관심에 있습니다";
  const room = WMAX - WATCH.length;
  if (room <= 0) return `관심은 ${WMAX}개까지입니다`;
  const add = want.slice(0, room);
  add.forEach((id) => { const it = indItem(id); WATCH.push({ kind: "ind", code: it.code, name: it.name, market: it.market }); });
  saveWatch();
  refreshWatch();
  return add.length < want.length ? `${add.length}개만 넣었습니다(관심은 ${WMAX}개까지)` : `관심에 ${add.length}개 넣었습니다`;
}
function toggleWatchSearch(open, focus = true) {
  if (!open && !WATCH.length) return;  // 비어 있으면 검색 칸은 늘 연다
  $("#watchSearch").hidden = !open;
  $("#watchAdd").setAttribute("aria-expanded", String(open));
  if (open && focus) $("#watchInput").focus();
}

// ---------- 금리 · 물가 · 아파트 공포탐욕지수
function big(value, label, chg, cls) {
  return [h("span", { class: "num", text: value }), h("small", { text: label }), chg ? h("span", { class: `c ${cls || ""}`, text: chg }) : null].filter(Boolean);
}
function kv(name, when, value, chg, cls) {
  return h("div", { class: "tr" }, h("span", { class: "nm" }, h("b", { text: name }), when ? h("small", { text: when }) : null),
    cell("v", value), cell(`c ${cls || ""}`, chg || ""));
}
// 금리·물가 칸의 [국내·미국]. 둘 다 있을 때만 버튼을 보이고, 한쪽만 있으면 그쪽을 보인다
const lifeC = { rates: "KR", prices: "KR" };
const fedRange = (p) => `${p.low.toFixed(2)}~${p.high.toFixed(2)}%`;
const bondDd = (key) => (["ktb3y", "us2y", "us10y"].includes(key) ? 3 : 2);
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
function renderUsRates(u) {
  const p = u.policy;
  const since = p.changed_at ? `${md(p.changed_at)} ${Math.abs(p.delta).toFixed(2)}%p ${p.delta > 0 ? "인상" : "인하"}` : "";
  $("#ratesBig").replaceChildren(...big(fedRange(p), "미국 기준금리"), ...(since ? [h("span", { class: "c muted", text: since })] : []));
  $("#mpcChip").hidden = !u.next_fomc;
  if (u.next_fomc) $("#mpcChip").textContent = `FOMC ${md(u.next_fomc.date)} · D-${u.next_fomc.d_day}`;
  $("#ratesTbl").replaceChildren(...u.items.map((x) => {
    const dd = bondDd(x.key);
    return kv(x.name, x.key === "us_mortgage" ? `${md(x.as_of)} 주간` : md(x.as_of), `${x.value.toFixed(dd)}%`, pp(x.change, dd), tone(x.change));
  }), ...(u.gap != null ? [kv("한미 금리차", "한국 − 미국(상단)", `${u.gap > 0 ? "+" : ""}${u.gap.toFixed(2)}%p`, "", "")] : []));
}
function renderLife(d) {
  const L = d.life || {};
  const r = L.rates;
  $("#rates").hidden = !r && !L.us_rates;
  if (lifeSeg("rates", r, L.us_rates) === "US") renderUsRates(L.us_rates);
  else if (r) {
    const b = r.base;
    const since = b.changed_at ? `${md(b.changed_at)} ${Math.abs(b.delta).toFixed(2)}%p ${b.delta > 0 ? "인상" : "인하"}` : "";
    $("#ratesBig").replaceChildren(...big(`${b.value.toFixed(2)}%`, "기준금리"), ...(since ? [h("span", { class: "c muted", text: since })] : []));
    $("#mpcChip").hidden = !r.next_mpc;
    if (r.next_mpc) $("#mpcChip").textContent = `금통위 ${md(r.next_mpc.date)} · D-${r.next_mpc.d_day}`;
    $("#ratesTbl").replaceChildren(...r.items.map((x) => {
      const dd = bondDd(x.key);
      return kv(x.name, x.key === "ktb3y" ? md(x.as_of) : mon(x.as_of), `${x.value.toFixed(dd)}%`, pp(x.change, dd), tone(x.change));
    }));
  }
  $("#prices").hidden = !L.prices && !L.us_prices;
  const pus = lifeSeg("prices", L.prices, L.us_prices) === "US";
  const pr = pus ? L.us_prices : L.prices;
  if (pr) {
    const c = pr.cpi;
    $("#pricesBig").replaceChildren(...big(`${c.value.toFixed(1)}%`, `${pus ? "미국 " : ""}소비자물가 · ${mon(c.as_of)}`, pp(c.change, 1), tone(c.change)));
    const s = spark(c.spark);
    s.classList.add("wide");
    $("#pricesTbl").replaceChildren(s, ...pr.items.map((x) => kv(x.name, mon(x.as_of), `${x.value.toFixed(1)}%`, pp(x.change, 1), tone(x.change))));
  }
  const hs = L.house;
  $("#apt").hidden = !hs;
  if (hs) {
    const s = hs.seoul;
    if (/^https:\/\//.test(hs.url || "")) $("#apt").href = hs.url;
    $("#aptBig").replaceChildren(h("span", { class: "num", text: Math.round(s.score) }), h("small", { text: `서울 · ${mon(hs.month)}` }),
      h("span", { class: `band-chip sm ${APT_TONE[s.band_key] || "flat"}`, text: s.band }),
      h("span", { class: "c muted", text: `1개월 ${s.change_1m > 0 ? "+" : ""}${s.change_1m}` }));
    $("#aptTbl").replaceChildren(...hs.regions.slice(0, 4).map((x) => kv(x.name, "", String(Math.round(x.score)), x.band, APT_TONE[x.band_key])));
  }
}

// ---------- ETF 섹터: 오늘 가장 많이 오른·내린 섹터. 누르면 etf.html
function renderEtf(d) {
  const e = d.etf || {};
  const rows = (list) => (list.length ? list.map((s) => h("a", { class: "tr", href: `etf.html#${s.id}` },
    h("span", { class: "nm col" }, h("b", { text: s.name }), h("small", { text: s.lead.name })),
    cell(`c ${tone(s.today)}`, pct(s.today)))) : [h("p", { class: "empty-note", text: "없음" })]);
  $("#etfTbl").replaceChildren(band("오른 섹터"), ...rows(e.up || []), band("내린 섹터"), ...rows(e.down || []));
}

// ---------- 대장주 히트맵 (한국식 색: 빨강 상승, 파랑 하락)
function renderHeat() {
  const rows = (DATA.leaders || {})[heatMarket] || [];
  for (const m of ["KR", "US"]) $(`#tab${m}`).setAttribute("aria-selected", String(m === heatMarket));
  $("#heatGrid").replaceChildren(...rows.map((r, i) => {
    const p = r.change_pct ?? 0;
    const mix = p === 0 ? 0 : Math.round(18 + Math.min(Math.abs(p) / 4, 1) * 70);
    const bg = mix ? `color-mix(in srgb, var(--heat-${p > 0 ? "up" : "down"}) ${mix}%, var(--tile))` : "var(--tile)";
    const size = i < 2 ? "big" : i < 6 ? "wide" : "";
    return link(r.url, { class: `tile ${size} ${mix > 45 ? "light" : ""}`, style: `background:${bg}`, title: `${r.name} ${pct(r.change_pct)}` },
      h("span", { class: "t-name", text: r.name }), h("span", { class: "t-pct", text: pct(r.change_pct) }));
  }));
}

// ---------- 수급
function renderFlows(d) {
  const all = d.flows || [];
  const max = Math.max(1, ...all.flatMap((f) => [f.foreign, f.institution, f.individual].map((v) => Math.abs(v || 0))));
  $("#flowsDate").textContent = all[0] && all[0].date ? md(all[0].date) : "";
  $("#flowsBody").replaceChildren(...all.map((f) => {
    const row = (label, v) => {
      const w = (Math.abs(v || 0) / max) * 50;
      const side = v >= 0 ? `left:50%;width:${w}%` : `left:${50 - w}%;width:${w}%`;
      return h("div", { class: "fl-row" }, h("span", { text: label }),
        h("span", { class: "fl-bar" }, h("span", { class: tone(v), style: side })), cell(`fl-val ${tone(v)}`, eok(v)));
    };
    const tot = (f.rise + f.fall + f.steady) || 1;
    return h("div", { class: "fl" },
      h("div", { class: "fl-h", text: f.market === "KOSPI" ? "코스피" : "코스닥" }),
      row("외국인", f.foreign), row("기관", f.institution), row("개인", f.individual),
      h("div", { class: "breadth", role: "img", "aria-label": `상승 ${f.rise}개, 보합 ${f.steady}개, 하락 ${f.fall}개` },
        h("span", { class: "b-up", style: `width:${(f.rise / tot) * 100}%` }),
        h("span", { class: "b-flat", style: `width:${(f.steady / tot) * 100}%` }),
        h("span", { class: "b-down", style: `width:${(f.fall / tot) * 100}%` })),
      h("div", { class: "breadth-cap" }, h("span", { class: "up", text: `상승 ${f.rise}` }), h("span", { text: `보합 ${f.steady}` }), h("span", { class: "down", text: `하락 ${f.fall}` })));
  }));
}

// ---------- 꼭 볼 뉴스 (국내 뉴스 묶음). 칸 이름은 시간대에 맞춰: 출근하면서 · 장중에 · 퇴근하면서 꼭 보자
const MUST = { MORNING: "출근하면서 꼭 보자", LIVE: "장중에 꼭 보자", EVENING: "퇴근하면서 꼭 보자", WEEKEND: "주말에 꼭 보자" };
function renderNews(d) {
  $("#newsT").lastChild.textContent = MUST[d.mode] || "꼭 볼 뉴스";
  const cs = d.briefing.clusters || [];
  $("#newsAi").hidden = d.briefing.clusters_by !== "ai";
  $("#newsList").replaceChildren(...cs.map((c) => {
    const [lead, ...rest] = c.articles || [];
    return h("article", { class: "ni" },
      link(lead && lead.link, { class: "ni-h" }, c.headline),
      c.summary ? h("p", { class: "ni-sum", text: c.summary }) : null,
      !c.summary && rest.length ? h("ul", { class: "ni-rel" }, rest.slice(0, 2).map((a) => h("li", null, link(a.link, null, a.title), h("small", { text: a.source })))) : null,
      h("div", { class: "ni-meta" }, (c.tags || []).map((t) => h("span", { class: "tag", text: t })), h("span", { text: `기사 ${c.count}건` })));
  }));
}

// ---------- 해외 핵심 기사: 옆으로 넘겨 읽기 (같은 목록이면 다시 그리지 않아 읽던 자리 유지)
let worldSig = "";
function ago(iso, nowIso) {
  if (!iso) return "";
  const m = Math.max(0, Math.round((new Date(nowIso) - new Date(iso)) / 60000));
  return m < 60 ? `${m}분 전` : `${Math.floor(m / 60)}시간 전`;
}
function renderWorld(d) {
  const arts = (d.world || {}).articles || [];
  $("#world").hidden = !arts.length;
  $("#worldAi").hidden = (d.world || {}).by !== "ai";
  const sig = arts.map((a) => a.link + (a.title_ko || "")).join("|");
  if (sig === worldSig) {
    document.querySelectorAll("#stories .st-time").forEach((el) => { el.textContent = ago(el.dataset.at, d.now); });
    return;
  }
  worldSig = sig;
  const track = $("#stories");
  track.replaceChildren(...arts.map((a) => link(a.link, { class: "story" },
    h("div", { class: "st-top" },
      h("span", { class: "st-src", text: a.source }),
      h("span", { class: "st-time", "data-at": a.published || "", text: ago(a.published, d.now) }),
      a.also && a.also.length ? h("span", { class: "st-also", title: `${a.also.join(", ")}도 보도`, text: `${a.also.length + 1}곳 보도` }) : null),
    h("h3", { lang: a.title_ko ? null : "en", text: a.title_ko || a.title }),
    a.title_ko ? h("p", { class: "st-orig", lang: "en", text: a.title }) : null,
    a.summary_ko || a.summary ? h("p", { class: "st-sum", lang: a.summary_ko ? null : "en", text: a.summary_ko || a.summary }) : null,
    a.why_ko ? h("p", { class: "st-why", text: a.why_ko }) : null,
    h("span", { class: "st-go", text: "원문 ↗" }))));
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
  const day = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${m}/${d}(${day}) ${e.time_kst || ""}`.trim();
}
// 경제 일정(별 3개)과 주요 기업 실적을 한 줄로(서버가 날짜·시각 순으로 묶어 준다). 예전 서버면 경제 일정만
const calEvents = (d) => d.schedule || (d.checkpoints || []).map((e) => ({ ...e, kind: "macro" }));
const earnTag = (e) => (e.kind === "earnings" ? `${e.country === "KR" ? "국내" : "미국"} 실적` : "");
let calKind = "all";
function renderCal(d) {
  for (const b of document.querySelectorAll("#calSeg button")) b.setAttribute("aria-selected", String(b.dataset.cal === calKind));
  const cps = calEvents(d).filter((e) => calKind === "all" || e.kind === calKind).slice(0, 8);
  const none = calKind === "earnings" ? "30일 안에 날짜가 정해진 실적 발표가 없습니다" : "일정 없음";
  $("#calList").replaceChildren(...(cps.length ? cps.map((e) => h("li", { class: "ci" },
    h("span", { class: `dday ${e.d_day <= 3 ? "soon" : ""}`, text: e.d_day === 0 ? "D-day" : `D-${e.d_day}` }),
    h("div", null,
      h("div", { class: "ci-when" }, when(e), earnTag(e) && h("span", { class: "ci-tag", text: earnTag(e) })),
      h("div", { class: "ci-t" }, link(e.source, null, e.title)),
      h("p", { class: "ci-why", text: e.why })))) : [h("li", { class: "empty-note", text: none })]));
}
document.querySelectorAll("#calSeg button").forEach((b) => b.addEventListener("click", () => { calKind = b.dataset.cal; if (DATA) renderCal(DATA); }));

function renderFoot(d) {
  const u = d.updated || {};
  $("#updated").textContent = `시세 ${hm(u.quotes)} · 뉴스 ${hm(u.news)} · 브리핑 ${hm(u.briefing)}`;
  $("#sources").replaceChildren("출처 ", ...d.sources.flatMap((s, i) => [i ? " · " : "", link(s.url, null, s.name)]));
  $("#aiNote").hidden = !aiUsed(d);
  $("#aiNote").textContent = AI_NOTE;
  $("#errors").hidden = !(d.errors && d.errors.length);
  $("#errors").textContent = (d.errors || []).length ? `못 읽은 출처: ${d.errors.join(" / ")}` : "";
  if (d.visits) { VISITS = d.visits; showVisits(); }
  const day = new Date(d.now).toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short", timeZone: "Asia/Seoul" });
  $("#stamp").replaceChildren(`${day} ${hm(d.now)}`, LIVE && !d.stale ? h("span", { class: "live", title: "1분마다 갱신", "aria-label": "1분마다 갱신" }) : "");
}

function render(d) {
  DATA = d;
  if (!heatMarket) heatMarket = d.heatmap_default || "KR";
  renderBrief(d); renderTickers(d); renderFG(d); renderSemi(d); renderMarket(d); refreshWatch(true); renderLife(d); renderEtf(d); renderHeat(); renderFlows(d);
  renderWorld(d); renderNews(d); renderCal(d); renderFoot(d);
  if (typeof renderDisguise === "function") renderDisguise(d);  // 회사용 위장 화면(disguise.js)
  if (typeof renderMobile === "function") renderMobile(d, true); // 휴대폰 화면(mobile.js). true = 자동 갱신(입력 중이면 건너뜀)
  tabEmpty();
  if (!render.done) {  // 첫 화면: 주소의 #칸 이름이 있으면 그 칸, 없으면 브리핑을 고른 상태로
    render.done = true;
    if (!pickPanel(location.hash.slice(1), true)) navOn("brief");
  }
}

let retryTimer = null, loadFails = 0;
async function load() {
  clearTimeout(retryTimer);  // 다시 시도 타이머는 하나만(503이 이어질 때 1분 갱신과 겹쳐 쌓이지 않게)
  try {
    const r = await getJSON(`${API}api/terminal`, { cache: "no-store" });
    if (r.ok) {
      LIVE = true; loadFails = 0;
      render(r.data);
      if (r.data.stale) retryTimer = setTimeout(load, 10000);  // 서버가 막 켜져 저장본을 줬다: 곧 새 자료로
      return;
    }
    if (r.status === 503) { if (!DATA) $("#stamp").textContent = "데이터 모으는 중"; retryTimer = setTimeout(load, DATA ? 10000 : retryIn(loadFails++)); return; }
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
  if (!DATA) {
    $("#stamp").textContent = "데이터를 불러오지 못했습니다.";
    LOAD_MSG = "연결이 안 됩니다. 잠시 뒤 다시 시도합니다.";
    if (typeof renderMobile === "function") renderMobile(null);
  }
  retryTimer = setTimeout(load, DATA ? 15000 : retryIn(loadFails++));
}

// ---------- 메뉴: 누른 칸으로 가고 그 칸 테두리만 강조. 위쪽 메뉴는 그 칸이 든 묶음이 켜진 채로 남는다.
// (3열 화면에선 칸 대부분이 첫 화면 안이라, 스크롤 위치로 메뉴를 켜면 누른 것과 다른 메뉴가 켜졌다)
function pickPanel(id, scroll = true) {
  const panel = document.getElementById(id);
  if (!panel || panel.hidden || !panel.classList.contains("panel")) return false;
  // 아래 탭이 있는 폭에선 그 칸이 든 탭으로 먼저 바꾼다(안 그러면 숨은 칸이라 아무 일도 안 일어난다)
  if (NARROW.matches) { const t = tabFor(id); if (t && !t.classList.contains("on")) showTab(t, { top: false, url: false }); }
  document.querySelectorAll(".panel.picked").forEach((p) => p.classList.remove("picked"));
  panel.classList.add("picked");
  navOn(id);
  if (scroll) {
    const r = panel.getBoundingClientRect(), top = $(".topbar").getBoundingClientRect().bottom;
    const still = NARROW.matches || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (r.top < top + 4 || r.bottom > innerHeight - 8) panel.scrollIntoView({ block: "start", behavior: still ? "instant" : "smooth" });
  }
  history.replaceState(null, "", `#${id}`);
  return true;
}
// 위쪽 메뉴 하나가 여러 칸을 맡는다(메뉴 = 묶음의 첫 칸). 지수 칩·관심 검색으로 고른 칸도 그 묶음 메뉴가 켜진다
const NAV_GROUP = { brief: ["brief"], watch: ["watch"], market: ["market", "etf", "flows"], fg: ["fg", "semi", "apt"],
  rates: ["rates", "prices"], heat: ["heat"], news: ["news", "world"], cal: ["cal"] };
function navOn(id) {
  document.querySelectorAll('.tb-nav a[href^="#"]').forEach((a) => {
    const on = (NAV_GROUP[a.getAttribute("href").slice(1)] || []).includes(id);
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
  });
}
document.querySelectorAll('.tb-nav a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {
  e.preventDefault();  // 묶음의 첫 칸이 자료가 없어 숨었으면 다음 칸으로
  (NAV_GROUP[a.getAttribute("href").slice(1)] || []).some((id) => pickPanel(id));
}));

// 아래 탭(휴대폰 '전체 보기'·좁은 태블릿): 진짜 탭처럼 누른 탭의 칸들만 보이고 맨 위부터.
// (예전엔 긴 페이지에서 스크롤만 해서, 눌러도 화면이 안 바뀐 것 같고 스크롤 위치에 따라 다른 탭이 켜졌다)
// 폭 경계 819px은 style.css의 .tabbar·.tab-off와 같은 값이어야 한다
const NARROW = matchMedia("(max-width: 819px)");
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
  if (top) window.scrollTo({ top: 0, behavior: "instant" });
  if (url) history.replaceState(null, "", a.getAttribute("href"));  // 새로 고쳐도 같은 탭
}
// 고른 탭의 칸이 자료가 없어 모두 숨었으면 빈 화면 대신 한 줄 안내
function tabEmpty() {
  const a = document.querySelector(".tabbar a.on");
  $("#tabEmpty").hidden = !DATA || !a || a.dataset.for.split(" ").some((id) => { const p = document.getElementById(id); return p && !p.hidden; });
}
// 처음 열 때·폭이 좁아질 때: 주소의 칸이 든 탭(없으면 브리핑). 주소는 그대로 둔다(render가 읽는다)
function syncTabs() {
  if (NARROW.matches) showTab(tabFor(location.hash.slice(1)) || document.querySelector(".tabbar a"), { top: false, url: false });
}
NARROW.addEventListener("change", syncTabs);
document.querySelectorAll(".tabbar a").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); showTab(a); }));

mountIcons();
initTheme($("#themeBtn"));
bindSearch($("#q"), $("#qResults"), (it) => { addWatch(it); pickPanel("watch"); }, searchInd);
bindSearch($("#watchInput"), $("#watchResults"), addWatch, searchInd);
$("#watchAdd").addEventListener("click", () => toggleWatchSearch($("#watchSearch").hidden));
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
syncTabs();
$("#footContact").replaceWith(contactBox());
load();
countVisit();
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(); }, 60000);
