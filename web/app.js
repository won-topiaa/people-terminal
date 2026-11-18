"use strict";
// 서버(/api/terminal)가 있으면 1분마다 다시 받고, 없으면(정적 호스팅) data/terminal.json 한 장을 보여 준다.

const $ = (s) => document.querySelector(s);
const DAYS = ["일", "월", "화", "수", "목", "금", "토"];
let DATA = null;
let LIVE = false;
let heatMarket = null;

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const tone = (v) => (v == null || v === 0 ? "flat" : v > 0 ? "up" : "down");
const pct = (v) => (v == null ? "-" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const fmt = (v, d = 2) => (v == null ? "-" : v.toLocaleString("ko-KR", { minimumFractionDigits: d, maximumFractionDigits: d }));
function hm(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Seoul" });
}
function eok(v) {
  if (v == null) return "-";
  const a = Math.abs(Math.round(v));
  const jo = Math.floor(a / 10000), rest = a % 10000;
  const s = jo ? `${jo}조${rest ? ` ${rest.toLocaleString("ko-KR")}억` : ""}` : `${a.toLocaleString("ko-KR")}억`;
  return (v < 0 ? "-" : "+") + s;
}
function link(href, attrs, ...kids) {
  const ok = typeof href === "string" && /^https?:\/\//.test(href);
  return ok ? h("a", { href, target: "_blank", rel: "noopener noreferrer", ...attrs }, ...kids) : h("span", attrs, ...kids);
}

// ---------- 스파크라인: 30일 흐름, 점선은 30일 전 값
function spark(values) {
  const box = h("div", { class: "spark" });
  const vs = (values || []).filter((v) => typeof v === "number");
  if (vs.length < 2) return box;
  const W = 100, H = 32, pad = 2;
  const lo = Math.min(...vs), hi = Math.max(...vs), span = hi - lo || 1;
  const x = (i) => (i / (vs.length - 1)) * W;
  const y = (v) => pad + (1 - (v - lo) / span) * (H - pad * 2);
  const pts = vs.map((v, i) => `${x(i).toFixed(2)},${y(v).toFixed(2)}`).join(" ");
  const cls = tone(vs[vs.length - 1] - vs[0]);
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  const mk = (name, a) => { const e = document.createElementNS(NS, name); for (const k in a) e.setAttribute(k, a[k]); svg.append(e); return e; };
  mk("line", { x1: 0, x2: W, y1: y(vs[0]), y2: y(vs[0]), stroke: "var(--line)", "stroke-width": 1, "stroke-dasharray": "2 2", "vector-effect": "non-scaling-stroke" });
  mk("polygon", { points: `0,${H} ${pts} ${W},${H}`, fill: `var(--${cls === "flat" ? "flat" : cls})`, "fill-opacity": 0.12 });
  mk("polyline", { points: pts, fill: "none", stroke: `var(--${cls})`, "stroke-width": 1.6, "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke" });
  box.append(svg, h("span", { class: `dot ${cls}`, style: `top:${(y(vs[vs.length - 1]) / H) * 100}%` }));
  return box;
}

// ---------- ① 시장 날씨
function renderWeather(d) {
  const b = d.briefing, t = b.temperature || {};
  $("#modeBadge").textContent = `${d.mode_label} · ${d.mode_sub}`;
  const urgent = b.reason && b.reason !== "정기";
  $("#urgent").hidden = !urgent;
  if (urgent) $("#urgent").textContent = b.reason;
  $("#tempScore").textContent = t.score ?? "--";
  $("#weatherLabel").textContent = b.label;
  $("#tempBand").textContent = `시장 온도 ${t.score ?? "-"} · ${t.label || ""}`;
  $("#thermoMark").style.left = `${t.score ?? 50}%`;
  $("#lines").replaceChildren(...b.lines.map((l) => h("li", null, h("span", { text: l }))));
  const by = b.by === "ai" ? `AI 요약(${b.model})` : "규칙 요약 · AI 키를 넣으면 AI가 씁니다";
  const kind = b.mode === "MORNING" ? "출근" : b.mode === "LIVE" ? "장중" : "퇴근";
  $("#byline").textContent = `${by} · ${hm(b.at)} ${urgent ? "긴급" : kind + " 정기"} 브리핑`;
  $("#tempComps").replaceChildren(...(t.components || []).map((c) =>
    h("li", null, h("span", null, c.name, h("br"), h("span", { class: "muted small", text: c.note })), h("span", { class: "num muted", text: c.value }), h("span", { class: "num", text: c.score }))));
  const order = ["MORNING", "LIVE", "EVENING"], at = order.indexOf(d.mode);
  document.querySelectorAll("#line li").forEach((li, i) => {
    li.classList.toggle("on", i === at);
    li.classList.toggle("done", i < at);
  });
}

// ---------- 지수
const GLOSS = { ".VIX": "시장 공포지수" };
function renderIndices(d) {
  $("#indices").replaceChildren(...d.indices.map((q) =>
    link(q.url, { class: "idx" },
      h("div", { class: "name" }, q.name, GLOSS[q.key] ? h("span", { class: "gloss", text: `= ${GLOSS[q.key]}` }) : null),
      h("div", { class: "val num", text: fmt(q.value) }),
      h("div", { class: `chg ${tone(q.change_pct)}` }, pct(q.change_pct), q.status === "OPEN" ? h("span", { class: "open", text: "거래 중" }) : null))));
}

// ---------- ② 매크로 카드
function renderMacro(d) {
  $("#macro").replaceChildren(...d.macro.map((q) => {
    const c = q.key === "us10y" ? tone(q.change) : tone(q.change_pct);
    return h("article", { class: "mc" },
      link(q.url, { class: "name" }, q.name),
      h("div", { class: "val", text: q.value_text }),
      h("div", { class: `chg ${c}`, text: q.change_text }),
      spark(q.spark),
      h("div", { class: "spark-cap" }, h("span", { text: "30일 전" }), h("span", { text: "지금" })),
      h("p", { class: "today", text: q.today }),
      h("details", null, h("summary", { text: "오르면 어떻게 되나요?" }), h("p", { text: q.tip })));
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
        h("div", { class: "fl-row" }, h("span"), h("span", { class: `fl-val ${tone(v)}`, text: `${eok(v)} 원` }))];
    };
    const tot = (f.rise + f.fall + f.steady) || 1;
    return h("div", { class: "fl" },
      h("h3", null, name, " ", h("span", { class: "muted", text: `${f.date || ""} 순매수` })),
      bar("외국인", f.foreign), bar("기관", f.institution), bar("개인", f.individual),
      h("div", { class: "breadth", role: "img", "aria-label": `오른 종목 ${f.rise}개, 보합 ${f.steady}개, 내린 종목 ${f.fall}개` },
        h("span", { class: "b-up", style: `width:${(f.rise / tot) * 100}%` }),
        h("span", { class: "b-flat", style: `width:${(f.steady / tot) * 100}%` }),
        h("span", { class: "b-down", style: `width:${(f.fall / tot) * 100}%` })),
      h("div", { class: "breadth-cap" }, h("span", { class: "up", text: `오름 ${f.rise}` }), h("span", { text: `보합 ${f.steady}` }), h("span", { class: "down", text: `내림 ${f.fall}` })));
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
      h("div", { class: "meta", text: `같은 이슈 기사 ${c.count}건 · ${(c.sources || []).slice(0, 3).join(", ")}${(c.sources || []).length > 3 ? " 외" : ""}` }));
  }));
}

// ---------- ④ 체크포인트
function when(e) {
  const [y, m, d] = e.date.split("-").map(Number);
  const day = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${m}월 ${d}일(${day}) ${e.time_kst || ""}`.trim();
}
function renderCheckpoints(d) {
  const cps = d.checkpoints || [];
  $("#cpList").replaceChildren(...(cps.length ? cps.map((e) =>
    h("li", { class: "cp-item" },
      h("div", { class: `dday ${e.d_day <= 3 ? "soon" : ""}`, text: e.d_day === 0 ? "D-day" : `D-${e.d_day}` }),
      h("div", null,
        h("div", { class: "when" }, when(e), " ", h("span", { class: "stars", "aria-label": "중요도 별 3개", text: "★★★" })),
        h("h3", { text: e.title }),
        h("p", { text: e.why }),
        link(e.source, null, "출처")))) : [h("li", { class: "muted small", text: "30일 안에 별 3개 일정이 없습니다." })]));
  const next = cps[0], pill = $("#nextCp");
  pill.hidden = !next;
  if (next) pill.replaceChildren(h("span", { class: `dday ${next.d_day <= 3 ? "soon" : ""}`, text: next.d_day === 0 ? "D-day" : `D-${next.d_day}` }), h("span", { text: `${next.title} · ${when(next)}` }));
}

function renderFoot(d) {
  const u = d.updated || {};
  $("#updated").textContent = `시세 ${hm(u.quotes)} · 뉴스 ${hm(u.news)} · 브리핑 ${hm(u.briefing)} 기준`;
  $("#sources").replaceChildren("출처: ", ...d.sources.flatMap((s, i) => [i ? " · " : "", link(s.url, null, s.name), ` (${s.what})`]));
  $("#errors").hidden = !(d.errors && d.errors.length);
  $("#errors").textContent = (d.errors || []).length ? `일부 출처를 못 읽었습니다: ${d.errors.join(" / ")}` : "";
  const now = new Date(d.now);
  const md = now.toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short", timeZone: "Asia/Seoul" });
  $("#stamp").replaceChildren(`${md} ${hm(d.now)} 기준 · `, LIVE ? h("span", { class: "live", text: "시세 1분마다 갱신" }) : "저장된 스냅샷");
}

function render(d) {
  DATA = d;
  if (!heatMarket) heatMarket = d.heatmap_default || "KR";
  renderWeather(d); renderIndices(d); renderMacro(d); renderHeat(); renderFlows(d); renderNews(d); renderCheckpoints(d); renderFoot(d);
}

async function load() {
  try {
    const r = await fetch("api/terminal", { cache: "no-store" });
    if (r.ok) { LIVE = true; return render(await r.json()); }
    if (r.status === 503) { $("#stamp").textContent = "첫 데이터를 모으는 중입니다"; setTimeout(load, 10000); return; }
  } catch (_) { /* 정적 호스팅이면 아래로 */ }
  try {
    const r = await fetch("data/terminal.json", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    LIVE = false;
    render(await r.json());
  } catch (e) {
    $("#stamp").textContent = "데이터를 불러오지 못했습니다. 서버를 켜거나 python -m terminal.build 로 스냅샷을 만들어 주세요.";
  }
}

for (const m of ["KR", "US"]) $(`#tab${m}`).addEventListener("click", () => { heatMarket = m; if (DATA) renderHeat(); });
load();
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(); }, 60000);
