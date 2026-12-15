"use strict";
// ETF 섹터 자세히 보기. 서버(/api/etf)가 있으면 1분마다 다시 받고, 없으면 data/etf.json 한 장.
// 섹터를 누르면 그 섹터 ETF(시가총액 상위 10개)의 오늘·1개월·3개월 수익률과 변동성이 펼쳐진다.

let ETF = null, LIVE = false, period = "today";
const opened = new Set();

function bar(v, max) {
  const w = max ? Math.min(Math.abs(v || 0) / max, 1) * 50 : 0;
  const side = (v || 0) >= 0 ? `left:50%;width:${w}%` : `left:${50 - w}%;width:${w}%`;
  return h("span", { class: "sx-bar", "aria-hidden": "true" }, h("span", { class: tone(v), style: side }));
}

function table(s, vmax) {
  return h("div", { class: "sx-body" }, h("table", { class: "etf-t" },
    // 기간 칸(per)은 휴대폰 폭에선 위에서 고른 기간 하나만 보인다(style.css) — 변동성까지 한 화면에
    h("thead", null, h("tr", null, h("th", { scope: "col", text: "ETF" }),
      [["today", "오늘"], ["m1", "1개월"], ["m3", "3개월"]].map(([k, label]) => h("th", { scope: "col", class: `per${k === period ? " on" : ""}`, text: t(label) })),
      h("th", { scope: "col", text: t("변동성") }))),
    h("tbody", null, s.etfs.map((e) => h("tr", null,
      h("td", { lang: language === "en" && !e.name_en ? "ko" : null }, link(e.url, null, nameOf(e))),
      ["today", "m1", "m3"].map((k) => h("td", { class: `num per ${tone(e[k])}${k === period ? " on" : ""}`, text: pct(e[k]) })),
      h("td", { class: "num vol" }, e.vol == null ? "-" : [`±${e.vol.toFixed(2)}%`,
        h("span", { class: "vbar", "aria-hidden": "true" }, h("span", { style: `width:${Math.min(e.vol / vmax, 1) * 100}%` }))]))))));
}

function render() {
  const val = (s) => (s[period] == null ? -Infinity : s[period]);
  const ss = [...ETF.sectors].sort((a, b) => val(b) - val(a));
  const max = Math.max(0.5, ...ss.map((s) => Math.abs(s[period] || 0)));
  const vmax = Math.max(0.5, ...ss.flatMap((s) => s.etfs.map((e) => e.vol || 0)));
  $("#sectors").replaceChildren(...ss.map((s) => {
    const isOpen = opened.has(s.id);
    return h("li", { class: "sx", id: s.id },
      h("button", { type: "button", class: "sx-head", "aria-expanded": String(isOpen), onclick: () => toggle(s.id) },
        h("span", { class: "sx-name" }, h("b", { text: t(s.name) }),
          h("small", { text: `${t(`ETF ${s.count}개 · 변동성`, `${s.count} ETFs · volatility`)} ${s.vol == null ? "-" : `±${s.vol.toFixed(2)}%`}` })),
        bar(s[period], max),
        h("span", { class: `sx-val ${tone(s[period])}`, text: pct(s[period]) })),
      isOpen ? table(s, vmax) : null);
  }));
}

function toggle(id) {
  if (opened.has(id)) opened.delete(id); else opened.add(id);
  render();
}

function setPeriod(p) {
  period = p;
  document.querySelectorAll("[data-p]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.p === p)));
  render();
}

let retryTimer = null, loadFails = 0;
async function load(first) {
  clearTimeout(retryTimer);
  let data = null;
  try {
    const r = await getJSON(`${API}api/etf`, { cache: "no-store" });
    if (r.ok) { data = r.data; LIVE = true; }
  } catch (_) { /* 연결이 잠깐 끊겼거나 정적 호스팅 */ }
  // 서버에서 받은 적이 있으면 잠깐 끊긴 것: 보던 화면을 두고 다음 1분 갱신에 다시(예전 파일로 넘어가 갱신이 멈추지 않게)
  if (!data && LIVE) return;
  // 정적 호스팅이면 data/etf.json 한 장. 토스 묶음엔 그 파일이 없다
  if (!data && !TOSS) {
    try {
      const r = await fetch("data/etf.json", { cache: "no-store" });
      if (r.ok) { data = await r.json(); LIVE = false; }
    } catch (_) { /* 아래에서 알림 */ }
  }
  if (!data || !data.sectors) {
    // 첫 연결부터 실패: 15초 뒤 다시. 토스에선 #stamp(머리줄)가 숨어 있어 목록 자리에 알린다
    if (!ETF) {
      showLoadError();
    }
    retryTimer = setTimeout(() => load(first), ETF ? 15000 : retryIn(loadFails++));
    return;
  }
  ETF = data; loadFails = 0;
  renderStamp();
  const target = first && location.hash.slice(1);
  if (target && data.sectors.some((s) => s.id === target)) opened.add(target);
  render();
  if (target) document.getElementById(target)?.scrollIntoView({ block: "start" });
}

mountIcons();
function renderStamp() {
  const live = t("1분마다 갱신", "Updates every minute");
  const stamp = dataTime(ETF.at, "수집");
  $("#etfDate").replaceChildren(...(stamp ? [stamp] : []));
  $("#stamp").replaceChildren(stampText(ETF.at), LIVE ? h("span", { class: "live", title: live, "aria-label": live }) : "");
}
function showLoadError() {
  $("#stamp").textContent = t("데이터를 불러오지 못했습니다.");
  $("#sectors").replaceChildren(h("li", { class: "muted small", style: "list-style:none;padding:16px 4px", text: t("연결이 안 됩니다. 잠시 뒤 다시 시도합니다.") }));
}
function localizeEtf() {
  document.title = t("ETF 섹터 · worker's terminal", "Korean Sector ETFs — Returns & Volatility · Worker's Terminal");
  if (ETF) { renderStamp(); render(); }
  else if (loadFails) showLoadError();
}
localizeEtf();
document.addEventListener("pt:language", localizeEtf);
document.querySelectorAll("[data-p]").forEach((b) => b.addEventListener("click", () => setPeriod(b.dataset.p)));
load(true);
setInterval(() => { if (LIVE && document.visibilityState === "visible") load(false); }, 60000);
