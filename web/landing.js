"use strict";
// 첫 화면(index.html 위에 덮는 소개 화면). 이 브라우저 세션에서 처음 들어올 때만 보이고(head의 작은 스크립트가 정한다),
// '터미널 열기'를 누르면 걷힌다. 시세 띠·대장주 칸·아래 숫자는 app.js가 받은 /api/terminal 자료를 그대로 쓴다(지어낸 숫자 없음).

const LANDING = $("#landing");
const landingOn = () => document.documentElement.classList.contains("landing-on");

function openTerminal(e) {
  if (e) e.preventDefault();
  try { sessionStorage.setItem("pt.terminal", "1"); } catch (_) { /* 이번 화면만 */ }
  document.documentElement.classList.remove("landing-on");
  $(".app").inert = false;
  window.scrollTo(0, 0);
  $(".brand")?.focus({ preventScroll: true });
}

function paintLanding() {
  $("#lpTitle").textContent = t("한국 주식, 한눈에.", "Korean stocks, decoded.");
  $("#lpSub").textContent = t("외국인 수급 · 공시 · 반도체 지표를 원문 출처와 함께.",
    "Foreign flows, filings and chip data — with the original sources.");
  for (const b of document.querySelectorAll("#lpOpen, #lpOpenTop")) b.textContent = t("터미널 열기", "Open terminal");
  $("#lpStocks").textContent = t("종목", "Stocks");
  $("#lpResearch").textContent = t("리서치", "Research");
  $("#lpOnchain").textContent = t("온체인", "On-chain");
  $(".lp-nav").setAttribute("aria-label", t("메뉴", "Menu"));
  $("#lpTicker").setAttribute("aria-label", t("주요 시세", "Key quotes"));
  const lang = $("#lpLang");
  lang.textContent = t("EN", "한");
  lang.lang = t("en", "ko");
  lang.setAttribute("aria-label", t("Switch to English", "한국어로 전환"));
}

const tickItem = (label, value, change) => h("span", { class: "lp-tick" }, h("b", { text: label }),
  h("span", { class: "num", text: value }), h("span", { class: `num c ${tone(change)}`, text: pct(change) }));

function renderLanding(d) {
  if (!LANDING || !d) return;
  const idx = (d.indices || []).filter((q) => ["KOSPI", "KOSDAQ", ".INX", ".IXIC"].includes(q.key))
    .map((q) => tickItem(t(q.name), fmt(q.value), q.change_pct));
  const fx = (d.macro || []).filter((q) => q.key === "usdkrw").map((q) => tickItem(t("원/달러", "USD/KRW"), fmt(q.value, 1), q.change_pct));
  const leaders = ((d.leaders || {}).KR || []);
  const stocks = leaders.slice(0, 10).map((r) => tickItem(nameOf(r), fmt(r.price, 0), r.change_pct));
  const items = [...idx, ...fx, ...stocks];
  // 끊김 없이 흐르게 같은 줄을 두 번(두 번째는 읽기 프로그램에서 숨김)
  $("#lpTrack").replaceChildren(h("span", { class: "lp-run" }, ...items),
    h("span", { class: "lp-run", "aria-hidden": "true" }, ...items.map((x) => x.cloneNode(true))));

  $("#lpGrid").replaceChildren(...leaders.map((r) => {
    const p = r.change_pct ?? 0, mix = p === 0 ? 0 : Math.round(22 + Math.min(Math.abs(p) / 4, 1) * 66);
    const bg = mix ? `color-mix(in srgb, var(--heat-${p > 0 ? "up" : "down"}) ${mix}%, var(--tile))` : "var(--tile)";
    return h("span", { class: `lp-cell ${mix > 45 ? "light" : ""}`, style: `background:${bg}`, title: `${nameOf(r)} ${pct(r.change_pct)}` },
      h("i", { text: nameOf(r) }), h("b", { text: pct(r.change_pct) }));
  }));
  const up = leaders.filter((r) => r.change_pct > 0).length, down = leaders.filter((r) => r.change_pct < 0).length;
  const quoted = stampText(d.updated?.quotes);
  $("#lpCap").replaceChildren(
    h("b", { text: t(`코스피 시가총액 상위 ${leaders.length}종목`, `Top ${leaders.length} Korean stocks by market cap`) }),
    h("span", { text: [t(`상승 ${up} · 하락 ${down}`, `${up} up · ${down} down`), quoted && t(`${quoted} 수집`, `as of ${quoted}`)].filter(Boolean).join(" · ") }));

  const kospi = (d.flows || []).find((f) => f.market === "KOSPI");
  const filings = (d.filings?.items || []).length;
  $("#lpFoot").replaceChildren(...[
    filings ? h("span", { text: t(`최근 7일 주요 공시 ${filings}${filings >= 30 ? "+" : ""}건, 원문 링크 포함`,
      `${filings}${filings >= 30 ? "+" : ""} key filings in the last 7 days, linked to the source`) }) : null,
    kospi ? h("span", { text: t(`${kospi.date} 코스피 외국인 ${eok(kospi.foreign)} · 상승 ${kospi.rise} · 하락 ${kospi.fall}종목`,
      `${kospi.date} KOSPI foreign ${eok(kospi.foreign)} · ${kospi.rise} up · ${kospi.fall} down`) }) : null,
  ].filter(Boolean));
}

if (LANDING) {
  if (window.PT_TOSS) document.documentElement.classList.remove("landing-on");
  if (landingOn()) $(".app").inert = true;
  for (const el of document.querySelectorAll("[data-lp-open]")) el.addEventListener("click", openTerminal);
  for (const a of LANDING.querySelectorAll(".lp-nav a")) a.addEventListener("click", () => {
    try { sessionStorage.setItem("pt.terminal", "1"); } catch (_) { /* 이번 화면만 */ }
  });
  $("#lpLang").addEventListener("click", () => $("#languageBtn").click());
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && landingOn()) openTerminal(); });
  document.addEventListener("pt:language", () => { paintLanding(); if (typeof DATA !== "undefined" && DATA) renderLanding(DATA); });
  paintLanding();
  if (typeof DATA !== "undefined" && DATA) renderLanding(DATA);
}
