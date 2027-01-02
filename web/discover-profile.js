"use strict";
// 묶음 성격 그림(5축): 묶음 종목이 코스피·코스닥 전 종목 가운데 어디쯤인지(백분위)의 중앙값.
// 가치(낮은 P/B·P/E), 수익성(ROE), 배당(무배당은 0), 외국인 보유율, 외국인 매수세(20거래일 보유율 변화).
// 투자 점수가 아니라 묶음의 생김새를 한눈에 보려는 그림이다.

const PROFILE_AXES = [
  ["value", "가치", "Value", "P/B·P/E가 낮을수록", "Lower P/B and P/E"],
  ["profit", "수익성", "Profit", "ROE가 높을수록", "Higher return on equity"],
  ["dividend", "배당", "Dividend", "배당수익률이 높을수록(무배당 0)", "Higher yield (non-payers score 0)"],
  ["foreign", "외국인", "Foreign", "외국인 보유율이 높을수록", "Higher foreign ownership"],
  ["buying", "매수세", "Buying", "20거래일 외국인 보유율이 늘수록", "Rising foreign ownership over 20 sessions"],
];
const PROFILE_MIN_ROWS = 500;  // 전 종목 목록일 때만(부분 목록이면 백분위가 흔들린다)

// 값 → 0~1 백분위(같은 값은 평균 순위). higher=false면 낮을수록 높은 점수
function percentiles(entries, higher = true) {
  const sorted = [...entries].sort((a, b) => (higher ? a[1] - b[1] : b[1] - a[1]));
  const out = new Map(), n = sorted.length;
  for (let i = 0; i < n;) {
    let j = i;
    while (j + 1 < n && sorted[j + 1][1] === sorted[i][1]) j++;
    const p = n > 1 ? (i + j) / 2 / (n - 1) : 1;
    for (let k = i; k <= j; k++) out.set(sorted[k][0], p);
    i = j + 1;
  }
  return out;
}

function collectionRanks(rows) {
  const list = (rows || []).filter((r) => r && typeof r.code === "string");
  if (list.length < PROFILE_MIN_ROWS) return null;
  const fin = Number.isFinite;
  const of = (key, keep = () => true) => list.filter((r) => fin(r[key]) && keep(r[key])).map((r) => [r.code, r[key]]);
  const pb = percentiles(of("pbr", (v) => v > 0), false), pe = percentiles(of("per", (v) => v > 0), false);
  const value = new Map();
  for (const r of list) {
    const parts = [];
    if (fin(r.pbr)) parts.push(r.pbr > 0 ? pb.get(r.code) : 0);
    if (fin(r.per)) parts.push(r.per > 0 ? pe.get(r.code) : 0);  // 적자(음수 PER)는 가치 0
    if (parts.length) value.set(r.code, parts.reduce((a, b) => a + b, 0) / parts.length);
  }
  const payers = percentiles(of("div", (v) => v > 0));
  const dividend = new Map(list.map((r) => [r.code, payers.get(r.code) ?? 0]));
  return { value, profit: percentiles(of("roe")), dividend, foreign: percentiles(of("hold")), buying: percentiles(of("hold_chg20")) };
}

// 묶음 → {axis: 0~1 또는 null}. 종목의 30% 넘게 자료가 없으면 그 축은 null(그림에선 '자료 없음')
function collectionProfile(ranks, rows) {
  if (!ranks || !rows?.length) return null;
  const median = (xs) => {
    const s = [...xs].sort((a, b) => a - b), m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  };
  const profile = {};
  let known = 0;
  for (const [key] of PROFILE_AXES) {
    const xs = rows.map((r) => ranks[key].get(r.code)).filter(Number.isFinite);
    profile[key] = xs.length && xs.length >= rows.length * 0.7 ? median(xs) : null;
    if (profile[key] != null) known++;
  }
  return known >= 3 ? profile : null;
}

const profileStrongest = (profile, axes = PROFILE_AXES) => axes.map(([k]) => k).filter((k) => profile[k] != null)
  .sort((a, b) => profile[b] - profile[a])[0];
const profileLabel = (key) => { const a = PROFILE_AXES.find((x) => x[0] === key); return a ? t(a[1], a[2]) : ""; };
const profileSummary = (profile, axes = PROFILE_AXES) => axes.map(([k, ko, en]) => `${t(ko, en)} ${profile[k] == null ? "—" : Math.round(profile[k] * 100)}`).join(" · ");

// 부드러운 닫힌 곡선(Catmull-Rom → 베지에)
function blobPath(points) {
  const n = points.length, p = (i) => points[(i + n) % n], f = (v) => v.toFixed(1);
  let d = `M${f(p(0)[0])},${f(p(0)[1])}`;
  for (let i = 0; i < n; i++) {
    const [p0, p1, p2, p3] = [p(i - 1), p(i), p(i + 1), p(i + 2)];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C${f(c1[0])},${f(c1[1])} ${f(c2[0])},${f(c2[1])} ${f(p2[0])},${f(p2[1])}`;
  }
  return `${d} Z`;
}

let profileId = 0;
// 투자자 화면(investors.js)도 쓴다: axes = 그 화면의 축, max = 원 끝에 닿는 값
function profileChart(profile, { size = 140, axes = PROFILE_AXES, max = 1 } = {}) {
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, text) => {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text != null) node.textContent = text;
    return node;
  };
  const c = size / 2, R = size * 0.37, floor = 0.12, font = Math.max(7.5, size * 0.055), id = `pf${++profileId}`;
  const angle = (i) => -Math.PI / 2 + (i * 2 * Math.PI) / axes.length;
  const at = (a, r) => [c + r * Math.cos(a), c + r * Math.sin(a)];
  const f = (v) => v.toFixed(1);
  const svg = el("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, class: "profile-svg", "aria-hidden": "true", focusable: "false" });
  svg.append(el("circle", { cx: c, cy: c, r: R, class: "profile-disc" }));
  for (const k of [2 / 3, 1 / 3]) svg.append(el("circle", { cx: c, cy: c, r: R * k, class: "profile-ring" }));
  axes.forEach((_, i) => { const [x, y] = at(angle(i), R); svg.append(el("line", { x1: c, y1: c, x2: f(x), y2: f(y), class: "profile-spoke" })); });
  const pts = axes.map(([k], i) => at(angle(i), R * (floor + (1 - floor) * (profile[k] ?? 0) / max)));
  svg.append(el("path", { d: blobPath(pts), class: "profile-blob" }));
  // 축 이름은 원을 따라 휘게(아래쪽은 거꾸로 서지 않게 반대 방향 호)
  const defs = el("defs", {});
  svg.prepend(defs);
  axes.forEach(([k, ko, en], i) => {
    const a = angle(i), span = 0.9, bottom = Math.sin(a) > 0.2;
    const r = bottom ? R + 3 + font * 0.8 : R + 3;
    const [x1, y1] = at(bottom ? a + span : a - span, r), [x2, y2] = at(bottom ? a - span : a + span, r);
    defs.append(el("path", { id: `${id}-${k}`, d: `M${f(x1)},${f(y1)} A${f(r)},${f(r)} 0 0 ${bottom ? 0 : 1} ${f(x2)},${f(y2)}` }));
    const text = el("text", { class: `profile-axis${profile[k] == null ? " absent" : ""}`, "font-size": f(font) });
    const path = el("textPath", { href: `#${id}-${k}`, startOffset: "50%", "text-anchor": "middle" }, t(ko, en).toUpperCase());
    text.append(path);
    svg.append(text);
  });
  return h("figure", { class: "profile", "data-strong": profileStrongest(profile, axes) || "", title: profileSummary(profile, axes) }, svg);
}
