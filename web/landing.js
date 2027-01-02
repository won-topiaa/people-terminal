"use strict";
// 사이트 소개. 세션의 첫 방문과 ?view=about에서 열리며, 시세 띠와 대장주 칸은 대시보드의 데이터를 재사용한다.

const LANDING = $("#landing");
const landingOn = () => document.documentElement.classList.contains("landing-on");

function openTerminal(e) {
  if (e) e.preventDefault();
  document.documentElement.classList.remove("landing-on");
  try { sessionStorage.setItem("pt.terminal", "1"); } catch (_) { /* 저장 불가 */ }
  const view = new URLSearchParams(location.search).get("view");
  if (!view || view === "about") {
    const url = new URL(location.href);
    url.searchParams.set("view", "terminal");
    history.replaceState(null, "", url);
  }
  $(".app").inert = false;
  document.dispatchEvent(new Event("pt:open-dashboard"));
  window.scrollTo(0, 0);
  const current = $('.ws-links a[aria-current="page"]');
  current?.focus({ preventScroll: true });
}

function openFilingsFromLanding(e) {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;  // 새 탭으로 열기는 주소(#filings)대로
  openTerminal(e);
  requestAnimationFrame(() => document.dispatchEvent(new Event("pt:open-filings")));
}

function paintLanding() {
  if (!document.documentElement.classList.contains("disguise-on")) {
    document.title = t("worker's terminal — 달러로 보는 한국 주식, 외국인 수급·DART 공시",
      "Worker's Terminal — Korean Stocks in USD, Foreign Flows & DART Filings");
  }
  $("#lpTitle").textContent = t("한국·미국 주식, 한눈에.", "Korean & US stocks, at a glance.");
  $("#lpSub").textContent = t("외국인 수급 · 공시 · 반도체 지표를 원문 출처와 함께.",
    "Foreign flows, filings and chip data — with the original sources.");
  $("#lpOpen").textContent = t("대시보드 열기", "Open dashboard");
  $("#lpTicker").setAttribute("aria-label", t("주요 시세", "Key quotes"));
}

const tickItem = (label, value, change) => h("span", { class: "lp-tick" }, h("b", { text: label }),
  h("span", { class: "num", text: value }), h("span", { class: `num c ${tone(change)}`, text: pct(change) }));

function renderLanding(d) {
  if (!LANDING || !d) return;
  const idx = (d.indices || []).filter((q) => ["KOSPI", "KOSDAQ", ".INX", ".IXIC"].includes(q.key))
    .map((q) => tickItem(t(q.name), fmt(q.value), q.change_pct));
  const fx = (d.macro || []).filter((q) => q.key === "usdkrw").map((q) => tickItem(t("원/달러", "USD/KRW"), fmt(q.value, 1), q.change_pct));
  const leaders = ((d.leaders || {}).KR || []), us = ((d.leaders || {}).US || []);
  const stocks = [...leaders.slice(0, 8).map((r) => tickItem(nameOf(r), fmt(r.price, 0), r.change_pct)),
    ...us.slice(0, 6).map((r) => tickItem(nameOf(r), `$${fmt(r.price, 2)}`, r.change_pct))];
  const items = [...idx, ...fx, ...stocks];
  // 끊김 없이 흐르게 같은 줄을 두 번(두 번째는 읽기 프로그램에서 숨김)
  $("#lpTrack").replaceChildren(h("span", { class: "lp-run" }, ...items),
    h("span", { class: "lp-run", "aria-hidden": "true" }, ...items.map((x) => x.cloneNode(true))));

  const quoted = stampText(d.updated?.quotes);
  const board = (rows, grid, cap, ko, en) => {
    $(grid).replaceChildren(...rows.map((r) => {
      const p = r.change_pct ?? 0, mix = p === 0 ? 0 : Math.round(22 + Math.min(Math.abs(p) / 4, 1) * 66);
      const bg = mix ? `color-mix(in srgb, var(--heat-${p > 0 ? "up" : "down"}) ${mix}%, var(--tile))` : "var(--tile)";
      return h("span", { class: `lp-cell ${mix > 45 ? "light" : ""}`, style: `background:${bg}`, title: `${nameOf(r)} ${pct(r.change_pct)}` },
        h("i", { text: nameOf(r) }), h("b", { text: pct(r.change_pct) }));
    }));
    const up = rows.filter((r) => r.change_pct > 0).length, down = rows.filter((r) => r.change_pct < 0).length;
    const flat = rows.filter((r) => r.change_pct === 0).length;  // 보합(0.00%)도 세어야 합계가 맞는다
    $(cap).replaceChildren(h("b", { text: t(ko, en) }),
      h("span", { text: [t(`상승 ${up} · 하락 ${down}${flat ? ` · 보합 ${flat}` : ""}`, `${up} up · ${down} down${flat ? ` · ${flat} flat` : ""}`), quoted && t(`${quoted} 수집`, `as of ${quoted}`)].filter(Boolean).join(" · ") }));
  };
  board(leaders, "#lpGrid", "#lpCap", `코스피 시가총액 상위 ${leaders.length}종목`, `Top ${leaders.length} Korean stocks by market cap`);
  $("#lpUS").hidden = !us.length;
  board(us, "#lpGridUS", "#lpCapUS", `미국 시가총액 상위 ${us.length}종목`, `Top ${us.length} US stocks by market cap`);

  const kospi = (d.flows || []).find((f) => f.market === "KOSPI");
  const filings = (d.filings?.items || []).length;
  const freeNote = $("#lpFoot .lp-free-note");  // 무료·무가입 안내는 시세가 바뀌어도 늘 남긴다
  $("#lpFoot").replaceChildren(...[
    // 건수는 대시보드의 주요 공시 칸으로 바로 가는 링크(대시보드를 열고 그 칸으로 옮겨 잠깐 밝힌다)
    filings ? h("a", { href: "./?view=terminal#filings", class: "lp-filings", onclick: openFilingsFromLanding,
      text: t(`최근 7일 주요 공시 ${filings}${filings >= 30 ? "+" : ""}건, 원문 링크 포함 →`,
        `${filings}${filings >= 30 ? "+" : ""} key filings in the last 7 days, linked to the source →`) }) : null,
    kospi ? h("span", { text: kospi.rise == null ? t(`${kospi.date} 코스피 외국인 ${netText(kospi.foreign)}`, `${kospi.date} KOSPI foreign ${netText(kospi.foreign)}`)
      : t(`${kospi.date} 코스피 외국인 ${netText(kospi.foreign)} · 상승 ${kospi.rise} · 하락 ${kospi.fall}종목`,
        `${kospi.date} KOSPI foreign ${netText(kospi.foreign)} · ${kospi.rise} up · ${kospi.fall} down`) }) : null,
    freeNote,
  ].filter(Boolean));
}

if (LANDING) {
  // 시세 띠가 한 바퀴에 갈 거리 = 한 줄의 길이. 시세·언어·통화·글꼴이 바뀌어 길이가 달라질 때마다 다시 잰다(움직임은 style.css .lp-track.on)
  new ResizeObserver(([strip]) => {
    const run = strip.target.children.length === 2 ? strip.contentRect.width / 2 : 0;  // 시세가 오기 전의 빈 줄은 하나뿐
    strip.target.style.setProperty("--lp-run", `${-run}px`);
    strip.target.classList.toggle("on", run > 0);
  }).observe($("#lpTrack"));
  if (window.PT_TOSS) document.documentElement.classList.remove("landing-on");
  if (landingOn()) $(".app").inert = true;
  for (const el of document.querySelectorAll("[data-lp-open]")) el.addEventListener("click", openTerminal);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && landingOn()) openTerminal(); });
  document.addEventListener("pt:language", () => { paintLanding(); if (typeof DATA !== "undefined" && DATA) renderLanding(DATA); });
  document.addEventListener("pt:ccy", () => { if (typeof DATA !== "undefined" && DATA) renderLanding(DATA); });
  paintLanding();
  if (typeof DATA !== "undefined" && DATA) renderLanding(DATA);
}
