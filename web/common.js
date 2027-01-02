"use strict";
// 첫 화면(app.js)과 ETF 섹터(etf.js)가 같이 쓰는 도우미. textContent로만 글을 넣는다.

const $ = (s) => document.querySelector(s);
// 토스 미니앱으로 묶으면 toss-config.js가 먼저 PT_TOSS·PT_API를 정한다(웹에선 둘 다 없음 → 같은 서버의 api/)
const TOSS = !!window.PT_TOSS;
const API = window.PT_API || "";
// 첫 데이터를 못 받았을 때 휴대폰 화면에 보일 안내(app.js가 정하고 mobile.js가 읽는다)
let LOAD_MSG = "";
// fetch엔 기본 시간 제한이 없어 서버·회선이 멈추면 '불러오는 중'에 갇힌다. 본문(JSON)까지 ms 안에 다 못 받으면
// 끊는다(→ 던짐 → 다시 시도). 머리만 오고 본문이 멈추는 경우도 잡으려고 본문을 다 읽은 뒤에 타이머를 푼다
async function getJSON(url, opts = {}, ms = 8000) {
  const c = new AbortController(), t = setTimeout(() => c.abort(), ms);
  try {
    const r = await fetch(url, { ...opts, signal: c.signal });
    return { ok: r.ok, status: r.status, data: r.ok ? await r.json() : null };
  } finally {
    clearTimeout(t);
  }
}
// 아래 메뉴로 페이지를 오갈 때 빈 '불러오는 중' 대신 바로 전에 받은 자료부터 보여 준다(이 탭 안, 기본 10분까지).
// 페이지는 받아 둔 것을 먼저 그리고, 늘 하던 대로 새로 받아 다시 그린다. 저장 칸이 차면 예전 것을 비우고 한 번 더 해 본다
const KEEP_PREFIX = "pt.keep:";
function keptJSON(key, maxAge = 600000) {
  try {
    const s = JSON.parse(sessionStorage.getItem(KEEP_PREFIX + key) || "null");
    if (s && typeof s.at === "number" && Date.now() - s.at >= 0 && Date.now() - s.at < maxAge) return s.data;
  } catch (_) { /* 저장본 없음 */ }
  return null;
}
function keepJSON(key, data) {
  if (data == null) return;
  const text = JSON.stringify({ at: Date.now(), data });
  try { sessionStorage.setItem(KEEP_PREFIX + key, text); }
  catch (_) {
    try {
      for (const k of Object.keys(sessionStorage)) if (k.startsWith(KEEP_PREFIX)) sessionStorage.removeItem(k);
      sessionStorage.setItem(KEEP_PREFIX + key, text);
    } catch (_) { /* 저장 불가(사생활 보호 모드 등): 이번만 */ }
  }
}
// 첫 화면 다시 시도 간격: 3초·5초·8초·12초 뒤부터 15초(토스 검수 '첫 접속 20초 안'에 들게 처음엔 짧게)
const retryIn = (n) => [3000, 5000, 8000, 12000][n] || 15000;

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
const fmt = (v, d = 2) => (v == null ? "-" : v.toLocaleString(t("ko-KR", "en-US"), { minimumFractionDigits: d, maximumFractionDigits: d }));
const localDay = (iso) => new Date(iso).toLocaleDateString(t("ko-KR", "en-US"), { month: "long", day: "numeric", weekday: "short", timeZone: "Asia/Seoul" });
function hm(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleTimeString(t("ko-KR", "en-US"), { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Seoul" });
}
const kstStamp = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit",
  day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const enMonth = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", year: "numeric" });
// 외국인 수급 표에서 기준일의 줄만. 거래가 멈춘 종목은 예전 날짜의 순매수가 남아 있어 오늘 상위로 섞이면 안 된다
const sameDayRows = (f) => (f?.rows || []).filter((r) => !r.date || r.date === f.date);
// 몇 분 전·몇 시간 전. nowIso는 서버 시각(없으면 이 기기 시각)
function ago(iso, nowIso) {
  if (!iso) return "";
  const m = Math.max(0, Math.round(((nowIso ? Date.parse(nowIso) : Date.now()) - Date.parse(iso)) / 60000));
  return m < 60 ? t(`${m}분 전`, `${m}m ago`) : t(`${Math.floor(m / 60)}시간 전`, `${Math.floor(m / 60)}h ago`);
}
function stampText(raw) {
  if (!raw || typeof raw !== "string") return "";
  const value = raw.replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
  if (/^\d{4}-(0[1-9]|1[0-2])$/.test(value)) return t(`${value.slice(0, 4)}년 ${Number(value.slice(5))}월`, enMonth.format(new Date(`${value}-01T00:00Z`)));
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  if (!/(Z|[+-]\d\d:\d\d)$/.test(value) || !Number.isFinite(Date.parse(value))) return "";
  return `${kstStamp.format(new Date(value))} KST`;
}
// ---------- 내 시간대: 브라우저 시간대가 한국이 아니면(해외에서 보는 사람) 중요한 시각 옆에 그 사람 시각도 적는다.
// 시험·확인용으로 localStorage pt.tz(예: America/New_York)로 바꿀 수 있다
const TZ = (() => {
  let z = "";
  try { z = localStorage.getItem("pt.tz") || ""; } catch (_) { /* 저장 공간이 막혀도 기기 시간대 */ }
  try { z = z || Intl.DateTimeFormat().resolvedOptions().timeZone || ""; new Intl.DateTimeFormat("en-US", { timeZone: z }); } catch (_) { z = ""; }
  return z || "Asia/Seoul";
})();
const AWAY = TZ !== "Asia/Seoul";
// 한국 시각(Date) → 내 시각 '2:00 PM EST' (날짜가 한국과 다르면 'Dec 9, 2:00 PM EST')
function localClock(dt, withDay = true, zone = true) {
  if (!AWAY || !(dt instanceof Date) || Number.isNaN(dt.getTime())) return "";
  const loc = t("ko-KR", "en-US");
  const day = (z) => dt.toLocaleDateString("sv-SE", { timeZone: z });
  const time = dt.toLocaleTimeString(loc, { hour: "numeric", minute: "2-digit", timeZone: TZ, ...(zone ? { timeZoneName: "short" } : {}) });
  return withDay && day(TZ) !== day("Asia/Seoul") ? `${dt.toLocaleDateString(loc, { month: "short", day: "numeric", timeZone: TZ })}, ${time}` : time;
}
// '2026-12-10' + '04:00'(한국 시각) → Date
const kstDate = (ymd, hm) => new Date(`${ymd}T${hm}:00+09:00`);
// 한국 장 시간(09:00~15:30 KST)을 내 시간대로 한 줄
function krHoursText(ymd) {
  const base = t("한국 증시 09:00~15:30 KST", "Korea market 09:00–15:30 KST");
  if (!AWAY) return base;
  return `${base} = ${localClock(kstDate(ymd, "09:00"), false, false)}–${localClock(kstDate(ymd, "15:30"), false)}`;
}
// ---------- 기준일(as-of) 공통 규칙. 표·카드·노트가 모두 이것으로 숫자 옆에 '이 숫자가 언제 값인지'를 단다.
// raw는 API가 준 실제 기준 필드(as_of·date·period·month·at) 그대로 — 없으면 '—'이지 지어내지 않는다.
// 짧은 글: 날짜 12/18 · 시각 12/18 20:15 · 월 2026년 11월 · 분기 2026년 3분기 (올해가 아니면 연도까지)
//          en: Dec 18 · Dec 18, 20:15 KST · Nov 2026 · Q3 2026 / FY2026 Q3
// opts.label  = 붙일 말(기준·수집·작성·수급 기준…). opts.close = 장 마감 값('12/18 종가', 그 시장 현지 날짜)
// opts.behind = 이 날짜(YYYY-MM-DD)보다 이르면 '지연'(같은 표의 최신 거래일보다 한 칸 밀린 행)
// opts.maxDays = 기준일이 지금(서버 시각 opts.now)보다 이만큼(일) 넘게 오래면 '지연'
const AS_OF_LABEL_EN = { "기준": "As of", "수집": "Fetched", "작성": "Written", "마감": "Close", "정리": "Compiled",
  "수급 기준": "Flows as of", "기준금리 기준": "Policy rate as of", "일정표 기준": "Calendar as of", "마지막 표본": "Last sample",
  "발표": "Announced", "주간": "Week of" };
const kstYmd = (iso) => { const ms = Date.parse(iso); return Number.isFinite(ms) ? new Date(ms + 9 * 3600e3).toISOString().slice(0, 10) : ""; };
const dayGap = (a, b) => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400e3);
function shortDay(ymd, year) {
  const [y, m, d] = ymd.split("-").map(Number);
  const en = new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  return y === year ? t(`${m}/${d}`, en) : t(ymd, `${en}, ${y}`);
}
function asOf(raw, opts = {}) {
  if (!raw || typeof raw !== "string") return null;
  const now = opts.now || new Date().toISOString(), today = kstYmd(now) || new Date().toISOString().slice(0, 10);
  const year = Number(today.slice(0, 4));
  let text = "", day = "", full = stampText(raw), m;
  const v = raw.trim().replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
  if ((m = /^(FY)?(\d{4})[- ]?Q([1-4])$/i.exec(v))) {
    text = t(`${m[2]}년 ${m[3]}분기`, m[1] ? `FY${m[2]} Q${m[3]}` : `Q${m[3]} ${m[2]}`);
    day = `${m[2]}-${String(m[3] * 3).padStart(2, "0")}-01`;
    full = text;
  } else if (/^\d{4}-(0[1-9]|1[0-2])$/.test(v)) {
    text = full; day = `${v}-01`;
  } else if (/^\d{4}-\d{2}-\d{2}$/.test(v)) {
    day = v; text = shortDay(v, year);
  } else if (/(Z|[+-]\d\d:\d\d)$/.test(v) && Number.isFinite(Date.parse(v))) {
    if (opts.close) { day = v.slice(0, 10); text = shortDay(day, year); }  // 마감 값은 그 시장 현지 날짜(미국장 = 뉴욕 날짜)
    else {
      day = kstYmd(v);
      const clock = new Date(Date.parse(v) + 9 * 3600e3).toISOString().slice(11, 16);
      text = t(`${shortDay(day, year)} ${clock}`, `${shortDay(day, year)}, ${clock} KST`);
    }
  } else return null;
  const label = opts.close ? "" : (opts.label ?? "기준");
  text = opts.close ? t(`${text} 종가`, `${text} close`)
    : label ? t(`${text} ${label}`, `${AS_OF_LABEL_EN[label] || t(label)} ${text}`) : text;
  let why = "";
  if (opts.behind && day && day < opts.behind) why = t(`최신 거래일(${shortDay(opts.behind, year)})보다 늦은 자료`, `Behind the latest session (${shortDay(opts.behind, year)})`);
  else if (opts.maxDays && day && dayGap(day, today) > opts.maxDays) {
    const n = dayGap(day, today);
    why = t(`${n}일 전 자료 · 갱신이 늦어지고 있습니다`, `${n} days old · update delayed`);
  }
  return { text: why ? t(`${text} · 지연`, `${text} · delayed`) : text, full: [full && t(`${full} ${opts.close ? "종가" : label || "기준"}`, `${opts.close ? "Close" : AS_OF_LABEL_EN[label] || "As of"} ${full}`), why].filter(Boolean).join(" · "),
    iso: v.length === 7 ? v : v.slice(0, Math.max(10, v.length)), day, stale: !!why };
}
// 숫자 옆에 다는 기준일 한 줄(<time>). raw가 없으면 null, opts.required면 '—'(기준일 없음)
function asOfTag(raw, opts = {}) {
  const a = asOf(raw, opts);
  if (!a) return opts.required ? h("span", { class: `data-time asof-none ${opts.cls || ""}`.trim(), title: t("기준일 없음", "No as-of date"), text: "—" }) : null;
  return h("time", { class: `data-time${a.stale ? " is-stale" : ""} ${opts.cls || ""}`.trim(), datetime: a.iso, title: a.full, text: a.text });
}
function dataTime(raw, label = "기준", opts = {}) {
  const el = asOfTag(raw, { ...opts, label });
  if (el && label === "수집" && /(Z|[+-]\d\d:\d\d)$/.test(raw)) {
    el.dataset.collected = raw;
    el.dataset.short = el.textContent;
    showAge(el);
  }
  return el;
}
function showAge(el) {
  const mins = Math.floor((Date.now() - Date.parse(el.dataset.collected)) / 60000);
  el.textContent = mins >= 0 && mins < 60
    ? (mins ? t(`${mins}분 전 수집`, `Fetched ${mins} min ago`) : t("방금 수집", "Just fetched")) : el.dataset.short || el.title;
}
const refreshAges = () => { if (!document.hidden) document.querySelectorAll("time[data-collected]").forEach(showAge); };
setInterval(refreshAges, 60000);
document.addEventListener("visibilitychange", refreshAges);
function eok(v) {
  if (v == null) return "-";
  const a = Math.abs(Math.round(v));
  if (language !== "ko") return `${v < 0 ? "−" : "+"}₩${fmt(a / 10, 1)}bn`;
  const jo = Math.floor(a / 10000), rest = a % 10000;
  const s = jo ? `${jo}조${rest ? ` ${rest.toLocaleString("ko-KR")}억` : ""}` : `${a.toLocaleString("ko-KR")}억`;
  return (v < 0 ? "-" : "+") + s;
}
// ---------- 통화(원·달러·홍콩달러·위안): 화면마다 따로 환산하지 않고 이 한 곳에서. 환율은 서버가 준 값(1통화 = N원)과 그 기준 시각만 쓴다.
// 환율이 없으면 어림값을 지어내지 않고 원화만 + '환율 미제공'. 고른 통화는 이 브라우저에 기억(?ccy=usd|hkd|cny 주소가 우선)
const CCY_KEY = "pt.ccy";
// label = 버튼 글자, sign = 금액 앞 기호, pair = 환율 이름(한국어, 영어), digits = 환율 소수 자리, note = 환율 줄의 풍선 설명
const CCYS = {
  krw: { label: "KRW ₩", sign: "₩" },
  usd: { label: "USD $", sign: "$", digits: 1, pair: ["원/달러", "USD/KRW"], note: ["달러 금액은 이 환율로 환산한 값입니다", "USD amounts are converted at this rate"] },
  hkd: { label: "HKD HK$", sign: "HK$", digits: 2, pair: ["원/홍콩달러", "HKD/KRW"], note: ["홍콩달러 금액은 이 환율로 환산한 값입니다", "HKD amounts are converted at this rate"] },
  cny: { label: "CNY ¥", sign: "¥", digits: 2, pair: ["원/위안", "CNY/KRW"], note: ["위안 금액은 이 환율로 환산한 값입니다", "CNY amounts are converted at this rate"] },
};
const isCcy = (v) => typeof v === "string" && Object.hasOwn(CCYS, v);
let CCY = (() => {
  const q = new URLSearchParams(location.search).get("ccy");
  if (isCcy(q)) return q;
  try { const v = localStorage.getItem(CCY_KEY); return isCcy(v) ? v : "krw"; } catch (_) { return "krw"; }
})();
const FX = { usd: { rate: null, as_of: null }, hkd: { rate: null, as_of: null }, cny: { rate: null, as_of: null } };  // 1통화 = rate원
const fxRate = (ccy = CCY) => FX[ccy]?.rate ?? null;  // 원화는 환산이 없어 null
const ccyPaints = [];  // 통화 고르기(ccyToggle)마다 버튼과 환율 줄을 다시 칠하는 함수
// rates = 서버의 fx_rates({usdkrw, hkdkrw, cnykrw}: 값·기준 시각·출처, 못 받은 통화는 null).
// 예전처럼 setFx(원/달러, 기준 시각)만 불러도 된다: 그때 홍콩달러·위안은 '환율 미제공'
function setFx(rate, asOf, rates) {
  const put = (ccy, q) => {
    const ok = typeof q?.value === "number" && Number.isFinite(q.value) && q.value > 0;
    FX[ccy] = ok ? { rate: q.value, as_of: q.as_of || null, source: q.source || null } : { rate: null, as_of: null };
  };
  put("usd", { value: rate, as_of: asOf, source: rates?.usdkrw?.source });
  put("hkd", rates?.hkdkrw);
  put("cny", rates?.cnykrw);
  ccyPaints.forEach((paint) => paint());
}
// 대시보드 자료(/api/terminal)의 환율: 원/달러는 '달러로 본 지수'와 같은 값(없으면 매크로 값), 홍콩달러·위안은 fx_rates
function setFxFrom(d) {
  const usd = d.usd_view?.fx?.value ? d.usd_view.fx : (d.macro || []).find((q) => q.key === "usdkrw");
  setFx(usd?.value, usd?.as_of, d.fx_rates);
}
function setCcy(ccy) {
  if (!isCcy(ccy)) return;
  CCY = ccy;
  try { localStorage.setItem(CCY_KEY, ccy); } catch (_) { /* 이번 화면만 */ }
  const u = new URL(location.href);
  if (u.searchParams.has("ccy")) { u.searchParams.set("ccy", ccy); history.replaceState(history.state, "", u); }
  ccyPaints.forEach((paint) => paint());
  document.dispatchEvent(new Event("pt:ccy"));
}
// 외화 금액($ · HK$ · ¥): 1조 이상 T, 10억 이상 B, 100만 이상 M, 1만 이상 K, 그 아래는 소수 둘째 자리까지.
// 한 주 가격(price)은 홍콩달러·위안으로 1만을 넘는 종목이 있어 K로 줄이지 않는다
function ccyText(v, ccy, { sign = false, price = false } = {}) {
  if (v == null || !Number.isFinite(v)) return "-";
  const a = Math.abs(v), pre = sign ? (v < 0 ? "−" : "+") : v < 0 ? "−" : "";
  const body = a >= 1e12 ? `${fmt(a / 1e12, 2)}T` : a >= 1e9 ? `${fmt(a / 1e9, a >= 1e11 ? 0 : 1)}B` : a >= 1e6 ? `${fmt(a / 1e6, 1)}M`
    : a >= 1e4 && !price ? `${fmt(a / 1e3, 1)}K` : fmt(a, 2);
  return `${pre}${CCYS[ccy].sign}${body}`;
}
// ₩ 금액(원 단위). 1조 이상 tn·10억 이상 bn(영어), 한국어는 원 그대로
function wonText(v, sign = false) {
  if (v == null || !Number.isFinite(v)) return "-";
  const a = Math.abs(v), pre = sign ? (v < 0 ? "−" : "+") : v < 0 ? "−" : "";
  if (language === "ko") return `${pre}${fmt(a, 0)}원`;
  return `${pre}₩${a >= 1e12 ? `${fmt(a / 1e12, 1)}tn` : a >= 1e9 ? `${fmt(a / 1e9, 1)}bn` : fmt(a, 0)}`;
}
// fxMoney(값, 단위): 단위 "won"(한 주 가격, 원) · "eok"(억 원). 돌려주는 {main, alt}: main은 고른 통화, alt는 작게 쓰는 보조 표기
// (외화 보기면 원화, 원화 보기면 달러). 외화를 골랐는데 그 환율이 없으면 main은 원화, alt는 '환율 미제공'.
// 한국어 + 원화 보기에선 표가 붐비지 않게 ≈ $는 opts.always(종목 화면의 가격·시총처럼 원래 달러를 같이 보이던 곳)일 때만
function fxMoney(v, unit = "won", opts = {}) {
  if (v == null || !Number.isFinite(v)) return { main: "-", alt: null };
  const sign = !!opts.sign, won = unit === "eok" ? v * 1e8 : v;
  const krw = unit === "eok" && !opts.plainWon ? (sign ? eok(v) : capWon(v)) : wonText(won, sign);
  const ccy = CCY === "krw" ? "usd" : CCY, rate = fxRate(ccy);
  if (!rate) return { main: krw, alt: CCY !== "krw" || opts.always ? t("환율 미제공", `${ccy.toUpperCase()} n/a`) : null };
  const text = ccyText(won / rate, ccy, { sign, price: unit !== "eok" });
  if (CCY !== "krw") return { main: text, alt: krw };
  return { main: krw, alt: language !== "ko" || opts.always ? `≈ ${text}` : null };
}
// 보조 표기 없이 한 줄만 쓰는 칸: netText는 부호가 붙는 억 원(eok와 같은 모양), ccyOr는 그 칸이 쓰던 원화 글(krw)을
// 외화를 골랐을 때만 환산한 글로 바꾼다
const netText = (v) => fxMoney(v, "eok", { sign: true }).main;
const ccyOr = (v, krw) => (v == null || !fxRate() ? krw : fxMoney(v, "eok").main);
// 억 원 → 영어 '₩1,039.5tn' · 한국어 '1,039조 4,683억'(부호 없이)
function capWon(eokV) {
  const a = Math.abs(eokV);
  if (language !== "ko") return `₩${a >= 10000 ? `${fmt(a / 10000, 1)}tn` : `${fmt(a / 10, 1)}bn`}`;
  const jo = Math.floor(a / 10000), rest = Math.round(a % 10000);
  return jo ? `${fmt(jo, 0)}조${rest ? ` ${fmt(rest, 0)}억` : ""}` : `${fmt(rest, 0)}억`;
}
// 화면에 넣는 금액: 큰 글자(main) + 아래 작은 보조 표기(alt). cls는 감싸는 칸에 붙일 클래스(색 등)
function moneyEl(v, unit = "won", opts = {}) {
  const m = fxMoney(v, unit, opts);
  return h("span", { class: `money ${opts.cls || ""}`.trim() }, h("span", { class: "money-main num", text: m.main }),
    m.alt && !opts.noAlt ? h("small", { class: "money-alt num", text: m.alt }) : null);
}
// 지금 쓰는 환율과 그 기준 시각(원화 보기에선 보조 표기에 쓰는 원/달러)
function paintFxNote(el) {
  const ccy = CCY === "krw" ? "usd" : CCY, { pair, note, digits } = CCYS[ccy], { rate, as_of } = FX[ccy], at = asOf(as_of);
  el.textContent = rate ? `${t(...pair)} ${fmt(rate, digits)} · ${at ? at.text : t("기준 시각 없음", "no timestamp")}`
    : t("환율 미제공 · 원화로만 표시", `${pair[1]} unavailable · showing KRW only`);
  el.title = rate ? t(...note) : "";
}
// KRW / USD / HKD / CNY 고르기 + 쓰는 환율과 기준 시각
function ccyToggle() {
  const note = h("small", { class: "ccy-fx muted" });
  const seg = h("div", { class: "seg", role: "group" }, Object.keys(CCYS).map((key) => h("button", { type: "button", "data-ccy": key, onclick: () => setCcy(key) })));
  const paint = () => {
    seg.setAttribute("aria-label", t("통화", "Currency"));
    for (const b of seg.children) {
      b.textContent = t(CCYS[b.dataset.ccy].label);
      b.setAttribute("aria-pressed", String(b.dataset.ccy === CCY));
    }
    paintFxNote(note);
  };
  paint();
  ccyPaints.push(paint);
  document.addEventListener("pt:language", paint);
  return h("div", { class: "ccy-toggle" }, seg, note);
}

// ---------- 짧은 알림(토스트): 화면 아래에 2초 남짓 보였다 사라진다. 읽기 프로그램에도 읽힌다
let toastTimer = null;
function toast(text) {
  let box = document.getElementById("ptToast");
  if (!box) document.body.append(box = h("div", { id: "ptToast", class: "share-toast", role: "status", "aria-live": "polite" }));
  box.textContent = text;
  box.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("on"), 2200);
}

// ---------- 관심(왓치리스트) 저장 칸: 대시보드·종목 화면·검색 제안이 같이 쓴다(pt.watch.v1 · 이 브라우저 · 10개까지)
const WATCH_STORE = "pt.watch.v1", WATCH_LIMIT = 10;
function savedWatch() {
  try { const v = JSON.parse(localStorage.getItem(WATCH_STORE) || "[]"); return Array.isArray(v) ? v.filter((x) => x && typeof x.code === "string") : []; }
  catch (_) { return []; }
}
const watchItem = (it) => (it.kind === "ind" ? { kind: "ind", code: it.code, name: it.name, market: it.market }
  : { code: it.code, name: it.name, ...(it.name_en ? { name_en: it.name_en } : {}), market: it.market || "" });
// 넣거나 뺀다. 돌려주는 값: "added" · "removed" · "full" · "failed"
function toggleSavedWatch(it) {
  let list = savedWatch(), out;
  if (list.some((w) => w.code === it.code)) { list = list.filter((w) => w.code !== it.code); out = "removed"; }
  else if (list.length >= WATCH_LIMIT) return "full";
  else { list.push(watchItem(it)); out = "added"; }
  try { localStorage.setItem(WATCH_STORE, JSON.stringify(list)); } catch (_) { return "failed"; }
  return out;
}
function watchToast(result, name) {
  toast({ added: t(`${name} · 관심에 넣었습니다`, `${name} added to your watchlist`),
    removed: t(`${name} · 관심에서 뺐습니다`, `${name} removed from your watchlist`),
    full: t(`관심은 ${WATCH_LIMIT}개까지입니다`, `Watchlist limit: ${WATCH_LIMIT}`),
    failed: t("브라우저에 저장하지 못했습니다", "Could not save in this browser") }[result] || "");
}

// 바깥 주소(http·https)는 새 창, 이 사이트 안의 쪽(etf.html#semi 같은)은 같은 창. 그 밖(javascript: 등)은 글자만.
const isWeb = (u) => typeof u === "string" && /^https?:\/\//.test(u);
const isPage = (u) => typeof u === "string" && /^[\w-]+\.html(\?[\w=&-]*)?(#[\w-]*)?$/.test(u);
// 국내 종목 한 장(stock.html). 코드가 이상하면 null(→ 링크 없이 글자만)
const stockUrl = (code) => (typeof code === "string" && /^[0-9][0-9A-Z]{5}$/.test(code) ? `stock.html?code=${code}` : null);
function link(href, attrs, ...kids) {
  if (isWeb(href)) return h("a", { href, target: "_blank", rel: "noopener noreferrer", ...attrs }, ...kids);
  if (isPage(href)) return h("a", { href, ...attrs }, ...kids);
  return h("span", attrs, ...kids);
}
// 한국어 기사 링크(title·title_en·link): 영어 화면은 서버가 번역해 둔 제목, 아직 없으면 '한국어 기사'(원문 제목은 안 보인다)
function articleLink(a) {
  if (language === "ko") return link(a.link, { lang: "ko" }, a.title || "");
  return link(a.link, { lang: "en", title: "Opens the Korean-language original" }, a.title_en || "Korean-language article");
}
// 토스 안에선 바깥 사이트를 토스 방식(openURL)으로 연다(웹뷰에선 새 창 링크가 막히거나 미니앱을 덮어쓴다)
if (TOSS) document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("a[href]");
  if (!a || !isWeb(a.getAttribute("href"))) return;
  e.preventDefault();
  const url = a.getAttribute("href"), open = window.TossBridge && window.TossBridge.openURL;
  Promise.resolve(open ? open(url) : window.open(url, "_blank", "noopener")).catch(() => {});
}, true);

// ---------- 내 포트폴리오(포트폴리오 화면과 대시보드 카드가 같이 쓴다). 거래 목록은 이 브라우저에만 두고, 계산할 때만 서버로 보낸다
const PF_KEY = "pt.portfolio";
function myPortfolio() {
  try {
    const v = JSON.parse(localStorage.getItem(PF_KEY) || "null");
    return v && Array.isArray(v.lots) && v.lots.length ? v : null;
  } catch (_) { return null; }
}
const lotsBody = (p) => JSON.stringify({ lots: p.lots.map(({ code, shares, price, date }) => ({ code, shares, price, date })) });
const PF_TINT = { SEC: "#1428a0", SKH: "#ea002c", HMC: "#002c5f", NAVER: "#03a94e", KB: "#8a6d00", AAPL: "#1d1d1f",
  NVDA: "#5f9600", MSFT: "#0078d4", GOOGL: "#4285f4", JPM: "#5a4636" };
const PF_PALETTE = ["#4f7cff", "#2fb3a3", "#e0a43a", "#9c6ade", "#e05d7b", "#4bb3e6", "#8bbf4a", "#d9783d", "#6f7fa3", "#c4a0e8",
  "#3e9c6e", "#b5525e", "#7a6cd6", "#d6b24a", "#5aa0c8", "#a3763c", "#5f6b7a", "#d47fb0", "#64b0a0", "#9aa83c"];
const pfColor = (x, i) => PF_TINT[x.label] || PF_PALETTE[i % PF_PALETTE.length];
const pfTicker = (x) => x.label || x.code.replace(/\.[A-Z]$/, "");
// 한국 종목은 코드 대신 영문 이름 머리글자(Samsung Electronics → SE)를 로고 자리에 쓴다
function pfMark(x) {
  if (x.label || x.nation !== "KOR" || !x.name_en) return pfTicker(x).slice(0, 5);
  const words = x.name_en.replace(/[^A-Za-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words.slice(0, 3).map((w) => w[0]).join("") : words[0] || x.code).slice(0, 4).toUpperCase();
}

// ---------- 스파크라인: 30일 흐름, 점선은 30일 전 값(기준값 from을 주면 그 값: 색도 그 값보다 높은지로 정한다)
function spark(values, from) {
  const box = h("div", { class: "spark" });
  const vs = (values || []).filter((v) => typeof v === "number");
  if (vs.length < 2) return box;
  const W = 100, H = 32, pad = 2, base = from ?? vs[0];
  const lo = Math.min(base, ...vs), hi = Math.max(base, ...vs), span = hi - lo || 1;
  const x = (i) => (i / (vs.length - 1)) * W;
  const y = (v) => pad + (1 - (v - lo) / span) * (H - pad * 2);
  const pts = vs.map((v, i) => `${x(i).toFixed(2)},${y(v).toFixed(2)}`).join(" ");
  const cls = tone(vs[vs.length - 1] - base);
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  const mk = (name, a) => { const e = document.createElementNS(NS, name); for (const k in a) e.setAttribute(k, a[k]); svg.append(e); return e; };
  mk("line", { x1: 0, x2: W, y1: y(base), y2: y(base), stroke: "var(--line)", "stroke-width": 1, "stroke-dasharray": "2 2", "vector-effect": "non-scaling-stroke" });
  mk("polygon", { points: `0,${H} ${pts} ${W},${H}`, fill: `var(--${cls === "flat" ? "flat" : cls})`, "fill-opacity": 0.12 });
  mk("polyline", { points: pts, fill: "none", stroke: `var(--${cls})`, "stroke-width": 1.6, "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke" });
  box.append(svg, h("span", { class: `dot ${cls}`, style: `top:${(y(vs[vs.length - 1]) / H) * 100}%` }));
  return box;
}

// ---------- 아이콘: Lucide(ISC 라이선스)의 24px 선 아이콘 경로. 고정 문자열만 넣는다.
const ICONS = {
  thermo: '<path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/>',
  star: '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
  chart: '<path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/>',
  candles: '<path d="M9 5v4"/><rect width="4" height="6" x="7" y="9" rx="1"/><path d="M9 15v2"/><path d="M17 3v2"/><rect width="4" height="8" x="15" y="5" rx="1"/><path d="M17 13v3"/><path d="M3 3v16a2 2 0 0 0 2 2h16"/>',
  gauge: '<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
  chip: '<rect width="16" height="16" x="4" y="4" rx="2"/><rect width="6" height="6" x="9" y="9" rx="1"/><path d="M15 2v2"/><path d="M15 20v2"/><path d="M2 15h2"/><path d="M2 9h2"/><path d="M20 15h2"/><path d="M20 9h2"/><path d="M9 2v2"/><path d="M9 20v2"/>',
  percent: '<line x1="19" x2="5" y1="5" y2="19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
  cart: '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
  building: '<path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/><path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/><path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/><path d="M10 6h4"/><path d="M10 10h4"/><path d="M10 14h4"/><path d="M10 18h4"/>',
  layers: '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>',
  grid: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
  news: '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8"/><path d="M15 18h-5"/><path d="M10 6h8v4h-8V6Z"/>',
  calendar: '<rect width="18" height="18" x="3" y="4" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
  external: '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
  chevL: '<path d="m15 18-6-6 6-6"/>',
  chevR: '<path d="m9 18 6-6-6-6"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  pencil: '<path d="M21.17 6.81a1 1 0 0 0-3.98-3.98L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 0 0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z"/><path d="m15 5 4 4"/>',
  image: '<rect width="18" height="18" x="3" y="3" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.09-3.09a2 2 0 0 0-2.83 0L6 21"/>',
  download: '<path d="M12 15V3"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/>',
  grip: '<circle cx="9" cy="6" r="1"/><circle cx="15" cy="6" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="9" cy="18" r="1"/><circle cx="15" cy="18" r="1"/>',
  share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" x2="15.42" y1="13.51" y2="17.49"/><line x1="15.41" x2="8.59" y1="6.51" y2="10.49"/>',
  briefcase: '<path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/><rect width="20" height="14" x="2" y="6" rx="2"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  landmark: '<path d="M3 22h18"/><path d="M6 18v-7"/><path d="M10 18v-7"/><path d="M14 18v-7"/><path d="M18 18v-7"/><path d="m12 2 8 5H4Z"/>',
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "2",
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", class: "ic" })) svg.setAttribute(k, v);
  svg.innerHTML = ICONS[name] || "";
  return svg;
}
function mountIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((el) => { if (!el.querySelector(":scope > svg.ic")) el.prepend(icon(el.dataset.icon)); });
}

// ---------- 다크·라이트: 처음엔 기기 설정을 따르고, 버튼으로 바꾸면 이 브라우저에 기억한다.
function initTheme(btn) {
  const root = document.documentElement;
  const cur = () => root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const paint = () => {
    const dark = cur() === "dark";
    btn.replaceChildren(icon(dark ? "sun" : "moon"));
    btn.setAttribute("aria-label", dark ? t("밝은 화면으로", "Switch to light theme") : t("어두운 화면으로", "Switch to dark theme"));
    btn.title = btn.getAttribute("aria-label");
  };
  btn.addEventListener("click", () => {
    root.dataset.theme = cur() === "dark" ? "light" : "dark";
    try { localStorage.setItem("pt.theme", root.dataset.theme); } catch (_) { /* 기억은 못 해도 바꾸기는 된다 */ }
    paint();
  });
  paint();
  return paint;
}
initLanguage($("#languageBtn"));
document.addEventListener("pt:language", initTheme($("#themeBtn")));

// ---------- 검색 칸 하나를 살린다(위쪽 검색창, 관심 칸). local(q)가 주는 지표를 먼저, 그 아래 서버 종목 검색. 고르면 onPick(항목)
// opts.watch = { has(항목), toggle(항목) }: 제안 줄마다 오른쪽에 작은 '+ 관심 / 관심 중' 버튼(누르면 고르기와 따로 넣고 뺀다)
function bindSearch(input, list, onPick, local, nation = "", opts = {}) {
  let timer = null, seq = 0, items = [];
  const clear = () => { ++seq; clearTimeout(timer); items = []; list.replaceChildren(); list.hidden = true; };
  const pick = (it) => { onPick(it); input.value = ""; clear(); };
  const show = (arr, empty = t("결과 없음", "No results")) => {
    items = arr;
    list.hidden = false;
    list.replaceChildren(...(arr.length
      ? arr.map((it) => h("li", { class: opts.watch ? "has-watch" : null },
          h("button", { type: "button", class: "pick", onmousedown: (e) => e.preventDefault(), onclick: () => pick(it) },
            h("b", { text: nameOf(it) }), h("small", { text: it.kind === "ind" ? indicatorGroup(it) : t(it.market || "") })),
          opts.watch ? watchToggle(it) : null))
      : [h("li", { class: "empty", text: empty })]));
  };
  function watchToggle(it) {
    const btn = h("button", { type: "button", class: "watch-toggle", onmousedown: (e) => e.preventDefault() });
    const paint = () => {
      const on = opts.watch.has(it);
      btn.setAttribute("aria-pressed", String(on));
      btn.textContent = on ? t("관심 중", "Watching") : t("+ 관심", "+ Watch");
      btn.setAttribute("aria-label", on ? t(`${nameOf(it)} 관심에서 빼기`, `Remove ${nameOf(it)} from watchlist`) : t(`${nameOf(it)} 관심에 넣기`, `Add ${nameOf(it)} to watchlist`));
    };
    btn.addEventListener("click", (e) => {
      e.preventDefault(); e.stopPropagation();  // 줄 고르기(페이지 이동)와 따로
      watchToast(opts.watch.toggle(it), nameOf(it));
      paint();
    });
    paint();
    return btn;
  }
  input.addEventListener("input", () => {
    clear();
    const q = input.value.trim();
    if (!q) return;
    const loc = local ? local(q) : [];
    if (loc.length) show(loc);
    const my = seq;
    timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ q });
        if (nation) params.set("nation", nation);
        const r = await getJSON(`${API}api/search?${params}`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        if (my === seq) show([...loc, ...r.data].slice(0, 12));
      } catch (_) {
        if (my === seq) show(loc, t("검색을 불러오지 못했습니다.", "Search unavailable."));
      }
    }, 200);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && items[0]) { e.preventDefault(); pick(items[0]); }
    if (e.key === "Escape") { input.value = ""; clear(); input.blur(); }
  });
  const leave = (e) => {
    const outside = (el) => el !== input && !list.contains(el);
    if (outside(e.relatedTarget)) setTimeout(() => { if (outside(document.activeElement)) clear(); }, 120);
  };
  input.addEventListener("blur", leave);
  list.addEventListener("focusout", leave);
  return { clear };
}

// 생성형 AI 표시(앱인토스 운영 정책): AI가 쓴 글엔 'AI' 표시를 붙이고, 그런 글이 있으면 아래 안내를 띄운다
const AI_NOTE = "AI 표시 글은 생성형 AI(Google Gemini)가 공개 시세·기사로 쓴 것이라 틀릴 수 있습니다.";
const aiUsed = (d) => !!d && ((d.briefing || {}).by === "ai" || (d.world || {}).by === "ai");

// ---------- 누적 방문자: 이 기기에서 오늘 처음 열 때만 서버에 한 번 알린다(서버엔 날짜별 숫자만 쌓임, 기기 정보는 안 보냄)
let VISITS = null;  // {total, today} — /api/terminal(1분마다)과 방문 알림 응답이 채운다
const visitsText = (v) => (v && v.total ? t(`누적 방문자 ${fmt(v.total, 0)}명 · 오늘 ${fmt(v.today || 0, 0)}명`, `Total visits: ${fmt(v.total, 0)} · Today: ${fmt(v.today || 0, 0)}`) : "");
function showVisits() {
  document.querySelectorAll("[data-visits]").forEach((el) => { el.textContent = visitsText(VISITS); el.hidden = !VISITS || !VISITS.total; });
}
async function countVisit() {
  if (navigator.webdriver) return;  // 자동 브라우저(시험·수집)는 세지 않는다
  const today = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });  // 2026-11-20
  let seen = null;
  try { seen = localStorage.getItem("pt.visit"); } catch (_) { /* 저장 공간이 막혀 있으면 열 때마다 */ }
  if (seen === today) return;
  try {
    const r = await fetch(`${API}api/visit`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ via: TOSS ? "toss" : "web" }) });
    if (!r.ok) return;  // 정적 호스팅·서버 쉬는 중이면 다음에 열 때 다시
    try { localStorage.setItem("pt.visit", today); } catch (_) { /* 위와 같음 */ }
    VISITS = await r.json();
    showVisits();
  } catch (_) { /* 위와 같음 */ }
}
// 모든 화면에서 센다(공유 링크로 종목 화면에 바로 온 사람도 방문자). 운영자 통계 화면(data-no-visit)은 빼고
if (!document.body || !document.body.hasAttribute("data-no-visit")) countVisit();

// ---------- 문의하기: 누르면 펼쳐지는 작은 양식. 서버(/api/contact)에 저장되고 운영자가 읽는다(terminal/contact.py)
// 토스 묶음엔 개인정보처리방침이 없어 서버 주소로 연다(바깥 링크라 토스에선 openURL)
// 방침은 한국어·영어 두 판: 지금 화면 언어로 연다(토스에서 연 바깥 창엔 이 사이트에 기억한 언어가 없다)
const privacyUrl = () => `${TOSS ? `${API}privacy.html` : "privacy.html"}?lang=${language}`;
function contactBox() {
  const msg = h("textarea", { rows: 4, maxlength: 1000, placeholder: "궁금한 점이나 고쳤으면 하는 점을 적어 주세요", "aria-label": "문의 내용" });
  const mail = h("input", { type: "email", maxlength: 100, autocomplete: "email", inputmode: "email", placeholder: "답장 받을 이메일 (안 적어도 됩니다)", "aria-label": "답장 받을 이메일" });
  const agree = h("input", { type: "checkbox" });
  const agreeRow = h("label", { class: "ct-agree", hidden: true }, agree, "답장용 이메일 수집·이용에 동의합니다(받은 날부터 1년 뒤 삭제)");
  // 로봇 덫: 사람에겐 안 보이는 칸. 자동 채우기가 건드리지 않게 흔한 이름(website·url)은 피한다
  const trap = h("input", { type: "text", name: "pt_hp_x", tabindex: "-1", autocomplete: "off", class: "ct-trap", "aria-hidden": "true" });
  const status = h("p", { class: "ct-status", role: "status" });
  const send = h("button", { type: "submit", class: "ct-send", text: "보내기" });
  const privacy = link(privacyUrl(), { class: "ct-privacy" }, "개인정보처리방침");
  document.addEventListener("pt:language", () => privacy.setAttribute("href", privacyUrl()));
  const form = h("form", { class: "ct-form", hidden: true },
    msg, mail, agreeRow, trap,
    h("div", { class: "ct-row" }, privacy, send), status);
  const open = h("button", { type: "button", class: "ct-open", "aria-expanded": "false", text: "문의하기" });
  open.addEventListener("click", () => {
    form.hidden = !form.hidden;
    open.setAttribute("aria-expanded", String(!form.hidden));
    if (!form.hidden) msg.focus();
  });
  mail.addEventListener("input", () => { agreeRow.hidden = !mail.value.trim(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const say = (message, bad) => { status.dataset.message = message; status.textContent = t(message); status.classList.toggle("bad", !!bad); };
    if (msg.value.trim().length < 2) { say("문의 내용을 적어 주세요.", true); msg.focus(); return; }
    if (mail.value.trim() && !agree.checked) { say("이메일을 적으면 수집·이용 동의가 필요합니다.", true); return; }
    send.disabled = true; say("보내는 중…");
    try {
      const r = await fetch(`${API}api/contact`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msg.value, email: mail.value, agree: agree.checked, hp: trap.value, via: TOSS ? "toss" : "web" }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) {
        msg.value = ""; mail.value = ""; agree.checked = false; agreeRow.hidden = true;
        say("보냈습니다. 고맙습니다.");
      } else say(j.error || "보내지 못했습니다. 잠시 뒤 다시 시도해 주세요.", true);
    } catch (_) {
      say("보내지 못했습니다. 연결을 확인해 주세요.", true);
    }
    send.disabled = false;
  });
  const box = h("div", { class: "ct" }, open, " · ",
    h("a", { href: "mailto:wontopiaaa@gmail.com", text: "wontopiaaa@gmail.com" }), form);
  bindStaticCopy(box);
  document.addEventListener("pt:language", () => { status.textContent = t(status.dataset.message || ""); });
  return box;
}

// ---------- 공유: 지금 보는 화면 주소(+언어)를 휴대폰은 공유 시트로, PC는 클립보드로.
// 받은 사람도 같은 언어·같은 칸(#id)·같은 종목(?code)으로 열린다. 토스 안에선 주소가 서버가 아니라 쓰지 않는다
function shareUrl(path = location.pathname + location.search, hash = location.hash) {
  const u = new URL(path, location.href);
  u.hash = hash || "";
  u.searchParams.set("lang", language);
  return u.href;
}
let shareToastTimer = null;
function shareToast(text) {
  let box = document.getElementById("shareToast");
  if (!box) document.body.append(box = h("div", { id: "shareToast", class: "share-toast", role: "status" }));
  box.textContent = text;
  box.classList.add("on");
  clearTimeout(shareToastTimer);
  shareToastTimer = setTimeout(() => box.classList.remove("on"), 2200);
}
// opts: { title, text, url } 또는 그걸 돌려주는 함수(누르는 순간의 값을 담게)
async function sharePage(opts = {}) {
  const { title = document.title, text = "", url = shareUrl() } = typeof opts === "function" ? opts() : opts;
  if (navigator.share && matchMedia("(pointer: coarse)").matches) {
    try { await navigator.share({ title, text, url }); return; } catch (e) { if (e && e.name === "AbortError") return; }
  }
  const body = text ? `${text}\n${url}` : url;
  try {
    await navigator.clipboard.writeText(body);
    shareToast(t("링크를 복사했습니다", "Link copied"));
  } catch (_) {
    window.prompt(t("아래 링크를 복사하세요", "Copy this link"), body);
  }
}
// relabel=false: 언어가 바뀔 때마다 통째로 다시 그리는 곳(휴대폰 화면)이라 언어 이벤트를 따로 걸지 않는다
function shareButton(opts, { label = "이 화면 공유", labelEn = "Share this view", cls = "icon-btn", relabel = true } = {}) {
  const btn = h("button", { type: "button", class: `${cls} share-btn` }, icon("share"));
  const paint = () => { btn.setAttribute("aria-label", t(label, labelEn)); btn.title = btn.getAttribute("aria-label"); };
  btn.addEventListener("click", (e) => { e.stopPropagation(); sharePage(opts); });
  if (relabel) document.addEventListener("pt:language", paint);
  paint();
  return btn;
}
// 페이지마다 공유 글을 바꾸고 싶으면 window.ptShareInfo = () => ({ title, text, url }) 를 둔다(stock.js)
(() => {
  const right = document.querySelector(".topbar .tb-right");
  if (TOSS || !right) return;
  const btn = shareButton(() => (typeof window.ptShareInfo === "function" && window.ptShareInfo()) || {},
    { label: "이 페이지 링크 공유", labelEn: "Share this page" });
  btn.id = "shareBtn";
  right.insertBefore(btn, right.querySelector("#themeBtn"));
})();

// ---------- '불러오는 중' 표시: 글자만 있으면 멈춘 화면처럼 보여, 그 글이 있는 동안만 data-loading을 붙인다
// (style.css의 도는 표시 + aria-busy). 각 쪽 js가 글을 바꾸면 저절로 빠진다. 바뀐 곳만 보므로 1분 갱신에도 가볍다
const LOADING_TEXT = /^(?:불러오는 중|Loading|데이터 모으는 중|Collecting data|Collecting market data)(?:…|\.\.\.)?$/;
function markLoading(el) {
  if (!el || el.nodeType !== 1) return;
  const busy = !el.childElementCount && LOADING_TEXT.test(el.textContent.trim());
  if (busy === el.hasAttribute("data-loading")) return;
  el.toggleAttribute("data-loading", busy);
  if (busy) el.setAttribute("aria-busy", "true"); else el.removeAttribute("aria-busy");
}
function markLoadingIn(root) {
  if (root.nodeType === 3) return markLoading(root.parentElement);
  if (root.nodeType !== 1) return;
  markLoading(root);
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) if (walk.currentNode.length < 40) markLoading(walk.currentNode.parentElement);
}
markLoadingIn(document.body);
new MutationObserver((records) => {
  for (const r of records) {
    if (r.type === "characterData") markLoading(r.target.parentElement);
    else { markLoading(r.target); r.addedNodes.forEach(markLoadingIn); }
  }
}).observe(document.body, { childList: true, subtree: true, characterData: true });
