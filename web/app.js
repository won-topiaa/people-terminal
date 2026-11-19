"use strict";
// 서버(/api/terminal)가 있으면 1분마다 다시 받고, 없으면(정적 호스팅) data/terminal.json 한 장을 보여 준다.

const DAYS = ["일", "월", "화", "수", "목", "금", "토"];
let DATA = null;
let LIVE = false;
let heatMarket = null;

// ---------- ① 시장 날씨
function renderWeather(d) {
  const b = d.briefing, t = b.temperature || {};
  $("#modeBadge").textContent = `${d.mode_label} ${hm(b.at)}`;
  const urgent = b.reason && b.reason !== "정기";
  $("#urgent").hidden = !urgent;
  if (urgent) $("#urgent").textContent = b.reason;
  $("#tempScore").textContent = t.score ?? "--";
  $("#weatherLabel").textContent = b.label;
  $("#tempBand").textContent = t.label && t.label !== b.label ? `시장 온도 · ${t.label}` : "시장 온도";
  $("#thermoMark").style.left = `${t.score ?? 50}%`;
  $("#lines").replaceChildren(...b.lines.map((l) => h("li", null, h("span", { text: l }))));
  $("#byline").hidden = b.by !== "ai";
  $("#byline").textContent = "AI 요약";
  $("#tempComps").replaceChildren(...(t.components || []).map((c) =>
    h("li", null, h("span", null, c.name, c.note ? [h("br"), h("span", { class: "muted small", text: c.note })] : null), h("span", { class: "num muted", text: c.value }), h("span", { class: "num", text: c.score }))));
  const order = ["MORNING", "LIVE", "EVENING"], at = order.indexOf(d.mode);
  document.querySelectorAll("#line li").forEach((li, i) => {
    li.classList.toggle("on", i === at);
    li.classList.toggle("done", i < at);
  });
}

// ---------- 지수
const GLOSS = { ".VIX": "공포지수" };
function renderIndices(d) {
  $("#indices").replaceChildren(...d.indices.map((q) =>
    link(q.url, { class: "idx" },
      h("div", { class: "name" }, q.name, GLOSS[q.key] ? h("span", { class: "gloss", text: GLOSS[q.key] }) : null),
      h("div", { class: "val num", text: fmt(q.value) }),
      h("div", { class: `chg ${tone(q.change_pct)}` }, pct(q.change_pct), q.status === "OPEN" ? h("span", { class: "open", text: "거래 중" }) : null))));
}

// ---------- 관심 종목: 목록은 이 브라우저에만 둔다(localStorage). 서버가 있을 때만 검색·시세가 된다.
const WKEY = "pt.watch.v1", WMAX = 5;
function loadWatch() {
  try {
    const v = JSON.parse(localStorage.getItem(WKEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => x && typeof x.code === "string" && typeof x.name === "string").slice(0, WMAX) : [];
  } catch (_) { return []; }
}
function saveWatch() { try { localStorage.setItem(WKEY, JSON.stringify(WATCH)); } catch (_) { /* 저장이 막혀도 이번 화면에선 쓴다 */ } }
let WATCH = loadWatch(), watchQuotes = {}, searchTimer = null, searchSeq = 0;

async function refreshWatch() {
  $("#watchSec").hidden = !LIVE;
  if (!LIVE) return;
  if (WATCH.length) {
    try {
      const r = await fetch(`api/quotes?codes=${encodeURIComponent(WATCH.map((w) => w.code).join(","))}`, { cache: "no-store" });
      if (r.ok) for (const q of await r.json()) watchQuotes[q.code] = q;
    } catch (_) { /* 다음 갱신 때 다시 */ }
  }
  renderWatch();
}
function renderWatch() {
  $("#watchAdd").hidden = WATCH.length >= WMAX;
  if (!WATCH.length) openSearch(false);
  $("#watchList").replaceChildren(...WATCH.map((w) => {
    const q = watchQuotes[w.code] || {};
    return h("li", { class: "wr" },
      link(q.url, { class: "wr-main" },
        h("span", { class: "wr-name" }, h("b", { text: q.name || w.name }), h("small", { text: w.market || "" })),
        spark(q.spark),
        h("span", { class: "wr-px" }, h("span", { class: "num", text: q.price_text || "-" }),
          h("span", { class: `chg ${tone(q.change_pct)}`, text: pct(q.change_pct) }))),
      h("button", { type: "button", class: "wr-del", "aria-label": `${w.name} 빼기`, onclick: () => removeWatch(w.code) }, "×"));
  }));
}
function removeWatch(code) { WATCH = WATCH.filter((x) => x.code !== code); saveWatch(); renderWatch(); }
function addWatch(it) {
  if (!WATCH.some((w) => w.code === it.code) && WATCH.length < WMAX) {
    WATCH.push({ code: it.code, name: it.name, market: it.market || "" });
    saveWatch();
  }
  closeSearch();
  refreshWatch();
}
function openSearch(focus = true) {
  $("#watchSearch").hidden = false;
  $("#watchAdd").setAttribute("aria-expanded", "true");
  if (focus) $("#watchInput").focus();
}
function closeSearch() {
  if (!WATCH.length) return;  // 비어 있으면 검색 칸은 늘 열어 둔다
  $("#watchSearch").hidden = true;
  $("#watchAdd").setAttribute("aria-expanded", "false");
  $("#watchInput").value = "";
  $("#watchResults").replaceChildren();
}
async function doSearch(q) {
  const seq = ++searchSeq;
  if (!q) { $("#watchResults").replaceChildren(); return; }
  let items = [];
  try {
    const r = await fetch(`api/search?q=${encodeURIComponent(q)}`);
    if (r.ok) items = await r.json();
  } catch (_) { /* 아래에서 '결과 없음' */ }
  if (seq !== searchSeq) return;  // 늦게 온 옛 검색 결과는 버린다
  $("#watchResults").replaceChildren(...(items.length
    ? items.map((it) => h("li", null, h("button", { type: "button", onclick: () => addWatch(it) },
        h("b", { text: it.name }), h("small", { text: it.market || "" }))))
    : [h("li", { class: "muted small", text: "결과 없음" })]));
}

// ---------- 생활 경제: 금리 · 환율 · 집 · 물가
const pp = (v, d = 2) => (v == null ? "" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%p`);
const mon = (ym) => (ym ? `${Number(ym.slice(5, 7))}월` : "");
const md = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");
const BAND_TONE = { extreme_fear: "down", fear: "down", neutral: "flat", greed: "up", extreme_greed: "up" };
function lrow(name, when, value, chg, cls) {
  return h("div", { class: "lr" }, h("span", null, name, when ? h("small", { text: when }) : null),
    h("span", { class: "num", text: value }), h("span", { class: `chg ${cls || ""}`, text: chg || "" }));
}
function lcard(title, big, sub, rows, foot, href) {
  const kids = [h("h3", { class: "lc-t", text: title }), big, sub ? h("p", { class: "lc-sub", text: sub }) : null,
    rows && rows.length ? h("div", { class: "lc-rows" }, rows) : null, foot || null];
  return href ? link(href, { class: "lc lc-link" }, ...kids) : h("article", { class: "lc" }, ...kids);
}
function lbig(value, label, chg, cls) {
  return h("div", { class: "lc-big" }, h("span", { class: "num", text: value }), h("small", { text: label }),
    chg ? h("span", { class: `chg ${cls || ""}`, text: chg }) : null);
}
function renderLife(d) {
  const L = d.life || {}, cards = [];
  const r = L.rates;
  if (r) {
    const b = r.base;
    const since = b.changed_at ? `${md(b.changed_at)} ${Math.abs(b.delta).toFixed(2)}%p ${b.delta > 0 ? "인상" : "인하"}` : "";
    const next = r.next_mpc ? `다음 금통위 ${md(r.next_mpc.date)} (D-${r.next_mpc.d_day})` : "";
    cards.push(lcard("금리", lbig(`${b.value.toFixed(2)}%`, "기준금리"),
      [since, next].filter(Boolean).join(" · "),
      r.items.map((x) => { const dd = x.key === "ktb3y" ? 3 : 2; return lrow(x.name, x.key === "ktb3y" ? md(x.as_of) : mon(x.as_of), `${x.value.toFixed(dd)}%`, pp(x.change, dd), tone(x.change)); })));
  }
  const fx = L.fx || [];
  if (fx.length) {
    const [usd, ...rest] = fx;
    cards.push(lcard("환율", lbig(`${fmt(usd.value, 1)}원`, usd.name, pct(usd.change_pct), tone(usd.change_pct)), "",
      [spark(usd.spark), ...rest.map((q) => lrow(q.name, "", `${fmt(q.value, q.value < 300 ? 2 : 1)}원`, pct(q.change_pct), tone(q.change_pct)))]));
  }
  const hs = L.house;
  if (hs) {
    const s = hs.seoul;
    // 카드 전체를 누르면 아파트 공포탐욕지수 사이트로
    cards.push(lcard("아파트 공포탐욕지수", h("div", { class: "lc-big" }, h("span", { class: "num", text: Math.round(s.score) }),
        h("small", { text: "서울" }), h("span", { class: `band ${BAND_TONE[s.band_key] || "flat"}`, text: s.band })),
      `${mon(hs.month)} · 1개월 ${s.change_1m > 0 ? "+" : ""}${s.change_1m}`,
      hs.regions.slice(0, 4).map((x) => lrow(x.name, "", String(Math.round(x.score)), x.band, BAND_TONE[x.band_key])),
      h("span", { class: "lc-foot", text: "자료: 원토피아 ↗" }), hs.url));
  }
  const pr = L.prices;
  if (pr) {
    const c = pr.cpi;
    cards.push(lcard("물가", lbig(`${c.value.toFixed(1)}%`, "소비자물가", pp(c.change, 1), tone(c.change)),
      `${mon(c.as_of)} · 1년 전보다`,
      [spark(c.spark), ...pr.items.map((x) => lrow(x.name, "", `${x.value.toFixed(1)}%`, pp(x.change, 1), tone(x.change)))]));
  }
  $("#life").replaceChildren(...cards);
  $("#life").parentElement.hidden = !cards.length;
}

// ---------- ETF 섹터: 오늘 가장 많이 오른·내린 섹터. 누르면 etf.html에서 자세히
function renderEtf(d) {
  const e = d.etf || {};
  const col = (title, list, cls) => h("div", { class: "es-col" }, h("h3", { class: `es-t ${cls}`, text: title }),
    ...(list.length ? list.map((s) => h("a", { class: "es-row", href: `etf.html#${s.id}` },
      h("span", { class: "es-name" }, h("b", { text: s.name }), h("small", { text: s.lead.name })),
      h("span", { class: `chg ${tone(s.today)}`, text: pct(s.today) })))
      : [h("p", { class: "muted small", text: "없음" })]));
  $("#etfSum").replaceChildren(col("오른 섹터", e.up || [], "up"), col("내린 섹터", e.down || [], "down"));
}

// ---------- ② 매크로 카드
function renderMacro(d) {
  // 달러 환율은 생활 경제의 환율 칸에 있다
  $("#macro").replaceChildren(...d.macro.filter((q) => q.key !== "usdkrw").map((q) => {
    const c = q.key === "us10y" ? tone(q.change) : tone(q.change_pct);
    return h("article", { class: "mc" },
      link(q.url, { class: "name" }, q.name),
      h("div", { class: "val", text: q.value_text }),
      h("div", { class: `chg ${c}`, text: q.change_text }),
      spark(q.spark),
      q.today ? h("p", { class: "today", text: q.today }) : null,
      h("details", null, h("summary", { text: "오르면?" }), h("p", { text: q.tip })));
  }));
}

// ---------- 히트맵(한국식 색: 빨강 상승, 파랑 하락)
function renderHeat() {
  const rows = (DATA.leaders || {})[heatMarket] || [];
  for (const m of ["KR", "US"]) $(`#tab${m}`).setAttribute("aria-selected", String(m === heatMarket));
  $("#heat").replaceChildren(...rows.map((r, i) => {
    const p = r.change_pct ?? 0;
    const mix = p === 0 ? 0 : Math.round(15 + Math.min(Math.abs(p) / 4, 1) * 70);
    const bg = mix ? `color-mix(in srgb, var(--${p > 0 ? "up" : "down"}) ${mix}%, var(--tile))` : "var(--tile)";
    const size = i < 2 ? "big" : i < 6 ? "wide" : "";
    return link(r.url, { class: `tile ${size} ${mix > 45 ? "light" : ""}`, style: `background:${bg}`, title: `${r.name} ${pct(r.change_pct)}` },
      h("span", { class: "t-name", text: r.name }), h("span", { class: "t-pct", text: pct(r.change_pct) }));
  }));
}

// ---------- 수급
function renderFlows(d) {
  const all = d.flows || [];
  const max = Math.max(1, ...all.flatMap((f) => [f.foreign, f.institution, f.individual].map((v) => Math.abs(v || 0))));
  $("#flows").replaceChildren(...all.map((f) => {
    const name = f.market === "KOSPI" ? "코스피" : "코스닥";
    const bar = (label, v) => {
      const w = (Math.abs(v || 0) / max) * 50;
      const side = v >= 0 ? `left:50%;width:${w}%` : `left:${50 - w}%;width:${w}%`;
      return [h("div", { class: "fl-row" }, h("span", { text: label }), h("div", { class: "fl-bar" }, h("span", { class: tone(v), style: side }))),
        h("div", { class: "fl-row" }, h("span"), h("span", { class: `fl-val ${tone(v)}`, text: eok(v) }))];
    };
    const tot = (f.rise + f.fall + f.steady) || 1;
    return h("div", { class: "fl" },
      h("h3", null, name, " ", h("span", { class: "muted", text: (f.date || "").slice(5).replace("-", "/") })),
      bar("외국인", f.foreign), bar("기관", f.institution), bar("개인", f.individual),
      h("div", { class: "breadth", role: "img", "aria-label": `오른 종목 ${f.rise}개, 보합 ${f.steady}개, 내린 종목 ${f.fall}개` },
        h("span", { class: "b-up", style: `width:${(f.rise / tot) * 100}%` }),
        h("span", { class: "b-flat", style: `width:${(f.steady / tot) * 100}%` }),
        h("span", { class: "b-down", style: `width:${(f.fall / tot) * 100}%` })),
      h("div", { class: "breadth-cap" }, h("span", { class: "up", text: `상승 ${f.rise}` }), h("span", { text: `보합 ${f.steady}` }), h("span", { class: "down", text: `하락 ${f.fall}` })));
  }));
}

// ---------- ③ 뉴스 묶음
function renderNews(d) {
  const cs = d.briefing.clusters || [];
  $("#news").replaceChildren(...cs.map((c) => {
    const [lead, ...rest] = c.articles || [];
    return h("article", { class: "nc" },
      h("h3", null, link(lead && lead.link, null, c.headline)),
      c.summary ? h("p", { class: "sum", text: c.summary }) : null,
      !c.summary && rest.length ? h("ul", { class: "rel" }, rest.map((a) => h("li", null, "· ", link(a.link, null, a.title), ` (${a.source})`))) : null,
      c.tags && c.tags.length ? h("div", { class: "tags" }, c.tags.map((t) => h("span", { class: "tag", text: t }))) : null,
      h("div", { class: "meta", text: `기사 ${c.count}건` }));
  }));
}

// ---------- 해외 핵심 기사: 옆으로 넘겨 읽기
let worldSig = "";
function ago(iso, nowIso) {
  if (!iso) return "";
  const m = Math.max(0, Math.round((new Date(nowIso) - new Date(iso)) / 60000));
  return m < 60 ? `${m}분 전` : `${Math.floor(m / 60)}시간 전`;
}
function renderWorld(d) {
  const arts = (d.world || {}).articles || [];
  $("#worldSec").hidden = !arts.length;
  const sig = arts.map((a) => a.link + (a.title_ko || "")).join("|");
  if (sig === worldSig) {  // 같은 목록이면 다시 그리지 않는다(읽던 자리 그대로). 'N분 전'만 고친다.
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

// ---------- ④ 체크포인트
function when(e) {
  const [y, m, d] = e.date.split("-").map(Number);
  const day = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${m}/${d}(${day}) ${e.time_kst || ""}`.trim();
}
function renderCheckpoints(d) {
  const cps = d.checkpoints || [];
  $("#cpList").replaceChildren(...(cps.length ? cps.map((e) =>
    h("li", { class: "cp-item" },
      h("div", { class: `dday ${e.d_day <= 3 ? "soon" : ""}`, text: e.d_day === 0 ? "D-day" : `D-${e.d_day}` }),
      h("div", null,
        h("div", { class: "when", text: when(e) }),
        h("h3", null, link(e.source, null, e.title)),
        h("p", { text: e.why })))) : [h("li", { class: "muted small", text: "일정 없음" })]));
  const next = cps[0], pill = $("#nextCp");
  pill.hidden = !next;
  if (next) pill.replaceChildren(h("span", { class: `dday ${next.d_day <= 3 ? "soon" : ""}`, text: next.d_day === 0 ? "D-day" : `D-${next.d_day}` }), h("span", { text: `${next.title} · ${when(next)}` }));
}

function renderFoot(d) {
  const u = d.updated || {};
  $("#updated").textContent = `시세 ${hm(u.quotes)} · 뉴스 ${hm(u.news)} · 브리핑 ${hm(u.briefing)}`;
  $("#sources").replaceChildren("출처 ", ...d.sources.flatMap((s, i) => [i ? " · " : "", link(s.url, null, s.name)]));
  $("#errors").hidden = !(d.errors && d.errors.length);
  $("#errors").textContent = (d.errors || []).length ? `못 읽은 출처: ${d.errors.join(" / ")}` : "";
  const now = new Date(d.now);
  const md = now.toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short", timeZone: "Asia/Seoul" });
  $("#stamp").replaceChildren(`${md} ${hm(d.now)}`, LIVE ? h("span", { class: "live", title: "1분마다 갱신", "aria-label": "1분마다 갱신" }) : "");
}

function render(d) {
  DATA = d;
  if (!heatMarket) heatMarket = d.heatmap_default || "KR";
  renderWeather(d); renderIndices(d); refreshWatch(); renderLife(d); renderEtf(d); renderMacro(d); renderHeat(); renderFlows(d); renderWorld(d); renderNews(d); renderCheckpoints(d); renderFoot(d);
}

async function load() {
  try {
    const r = await fetch("api/terminal", { cache: "no-store" });
    if (r.ok) { LIVE = true; return render(await r.json()); }
    if (r.status === 503) { $("#stamp").textContent = "데이터 모으는 중"; setTimeout(load, 10000); return; }
  } catch (_) { /* 정적 호스팅이면 아래로 */ }
  try {
    const r = await fetch("data/terminal.json", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    LIVE = false;
    render(await r.json());
  } catch (e) {
    $("#stamp").textContent = "데이터를 불러오지 못했습니다.";
  }
}

$("#watchAdd").addEventListener("click", () => ($("#watchSearch").hidden ? openSearch() : closeSearch()));
$("#watchInput").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  const q = e.target.value.trim();
  searchTimer = setTimeout(() => doSearch(q), 200);
});
$("#watchInput").addEventListener("keydown", (e) => { if (e.key === "Escape") closeSearch(); });
$("#stPrev").addEventListener("click", () => goStory(-1));
$("#stNext").addEventListener("click", () => goStory(1));
$("#stories").addEventListener("scroll", () => requestAnimationFrame(syncStories), { passive: true });
$("#stories").addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); goStory(e.key === "ArrowRight" ? 1 : -1); }
});
window.addEventListener("resize", syncStories);
for (const m of ["KR", "US"]) $(`#tab${m}`).addEventListener("click", () => { heatMarket = m; if (DATA) renderHeat(); });
load();
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(); }, 60000);
