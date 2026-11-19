"use strict";
// 첫 화면(app.js)과 ETF 섹터(etf.js)가 같이 쓰는 도우미. textContent로만 글을 넣는다.

const $ = (s) => document.querySelector(s);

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
