"use strict";

(() => {
  const samsung = {code: "005930", name: "삼성전자", name_en: "Samsung Electronics", nation: "KOR"};
  const apple = {code: "AAPL.O", name: "애플", name_en: "Apple", nation: "USA"};
  const samples = {mixed: [samsung, apple], kr: [samsung, {code: "000660", name: "SK하이닉스", name_en: "SK hynix", nation: "KOR"}],
    us: [apple, {code: "JPM", name: "JP모건 체이스", name_en: "JPMorgan Chase", nation: "USA"}]};
  let holdings = samples.mixed.map(s => ({...s, weight: "50"}));
  const form = $("#basketForm"), controls = $("#basketControls"), from = $("#basketFrom"), to = $("#basketTo");
  const tabs = [...document.querySelectorAll(".ws-tabs [role=tab]")];
  function selectTab(selected, remember = true) {
    for (const tab of tabs) {
      const active = tab === selected;
      tab.tabIndex = active ? 0 : -1;
      tab.setAttribute("aria-selected", String(active));
      document.getElementById(tab.getAttribute("aria-controls")).hidden = !active;
    }
    if (remember) history.replaceState(null, "", `#${selected.getAttribute("aria-controls")}`);
  }
  const restoreTab = () => selectTab(tabs.find(tab => `#${tab.getAttribute("aria-controls")}` === location.hash) || tabs[0], false);
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", e => {
      const index = {ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1}[e.key];
      if (index === undefined) return;
      e.preventDefault(); selectTab(tabs[index]); tabs[index].focus();
    });
  });
  window.addEventListener("hashchange", restoreTab);
  restoreTab();
  const todayNY = new Date().toLocaleDateString("sv-SE", { timeZone: "America/New_York" });
  const todayKR = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
  const day = 86400000, iso = ms => new Date(ms).toISOString().slice(0, 10);
  from.max = to.max = to.value = iso(Date.parse(todayNY) - day);
  from.value = iso(Date.parse(to.value) - 364 * day);
  const bps = stock => Math.round(Number(stock.weight) * 100);
  const messages = {
    loading: ["종가와 과거 환율로 계산 중입니다…", "Calculating with historical closes and FX…"],
    missing: ["공통 관측일이 부족하거나 지원하지 않는 종목입니다. 기간 또는 종목을 바꿔 주세요.", "Insufficient common history or unsupported listing. Change the dates or holdings."],
    failed: ["과거 자료를 불러올 수 없습니다. 잠시 뒤 다시 실행해 주세요.", "Historical data unavailable. Try again shortly."],
    busy: ["서버가 다른 계산을 처리 중입니다. 잠시 뒤 다시 실행해 주세요.", "All calculators are busy. Try again shortly."],
    duplicate: ["이미 편입한 종목입니다.", "This holding is already in your basket."],
    full: ["종목은 최대 8개까지입니다.", "Choose up to eight holdings."],
    weights: ["각 비중을 양수로 설정하고 합계를 100%로 맞춰 주세요.", "Use positive weights that add to 100%."],
    dates: ["종료일은 시작일 이후여야 하며 기간은 최대 1,095일입니다.", "End after the start date and choose at most 1,095 calendar days."],
  };
  let message = "", result = null;
  const total = () => holdings.reduce((sum, s) => sum + bps(s), 0);
  function summary() {
    $("#basketTotal").textContent = `${t("시작 비중 합계", "Total starting weight")}: ${fmt(total() / 100, 2)}% / 100%`;
    $("#basketMessage").textContent = message ? t(...messages[message]) : "";
    $("#basketResult").hidden = !result;
    $("#basketEmpty").hidden = !!result;
    $("#equalWeights").disabled = holdings.length === 0;
    const allocation = $("#basketAllocation");
    const weights = ["KOR", "USA"].map(nation => holdings.filter(s => s.nation === nation).reduce((sum, s) => sum + bps(s), 0) / 100);
    const complete = total() === 10000 && holdings.every(s => bps(s) > 0);
    allocation.replaceChildren(h("small", {class: "ws-eyebrow", text: t("포트폴리오 구성", "Portfolio mix")}),
        h("h2", {text: t("시장별 시작 비중", "Starting allocation by market")}),
        h("div", {class: `ws-ring${complete ? " complete" : ""}`, style: `--kr-weight:${weights[0]}%`, "aria-hidden": "true"},
          h("div", null, h("b", {text: holdings.length}), h("small", {text: t("종목", holdings.length === 1 ? "Holding" : "Holdings")}))),
        ...[t("한국", "Korea"), t("미국", "United States")].map((label, i) =>
          h("div", {class: "ws-allocation"}, h("b", {text: label}), `${fmt(weights[i], 2)}%`)));
  }
  function clear(msg = "") { result = null; message = msg; summary(); }
  function rows() {
    from.max = to.max = iso(Date.parse(holdings.some(s => s.nation === "USA") ? todayNY : todayKR) - day);
    $("#allocations").replaceChildren(...holdings.map(stock => {
      const input = h("input", { type: "number", min: ".01", max: "100", step: ".01", required: true,
        value: stock.weight, "aria-label": `${nameOf(stock)} · ${t("시작 비중", "starting weight")} (%)`,
        oninput: e => { stock.weight = e.target.value; clear(); } });
      return h("div", { class: "ws-holding" }, h("span", { class: "ws-market", text: stock.nation === "KOR" ? "KR" : "US" }),
        h("div", null, h("b", {text: nameOf(stock)}), h("small", {text: stock.code})), h("label", null, input, "%"),
        h("button", { class: "icon-btn", type: "button", "aria-label": `${t("제거", "Remove")} ${nameOf(stock)}`,
          onclick: () => { holdings.splice(holdings.indexOf(stock), 1); clear(); rows(); } }, icon("x")));
    }));
    summary();
  }
  function paintResult() {
    if (!result) return;
    const r = result, first = r.curve[0], last = r.curve.at(-1);
    const metric = (label, val, cls) => h("div", null, h("dt", {text: label}), h("dd", {class: cls, text: val}));
    $("#basketResult").replaceChildren(h("small", {class: "ws-eyebrow", text: "USD / BUY & HOLD"}),
      h("h2", {id: "performanceTitle", text: t("포트폴리오 성과", "Portfolio performance")}),
      h("dl", {class: "ws-mini-stats"}, metric(t("누적 수익률", "Price return"), pct(r.return_pct), tone(r.return_pct)),
        metric(t("최대 낙폭", "Max drawdown"), pct(r.drawdown_pct), tone(r.drawdown_pct)), metric(t("공통 관측일", "Common closes"), fmt(r.curve.length, 0))),
      h("p", {class: "muted small", text: `${t("요청 기간", "Requested range")}: ${r.requested_from} — ${r.requested_to}`}),
      h("figure", {class: "ws-curve"}, spark(r.curve.map(p => p.return_pct)),
        h("figcaption", null, `${first.date} — ${last.date} · ${t("관측일별 누적 수익률", "Cumulative return by observation")}`)),
      h("div", {class: "ws-scroll"}, h("table", {class: "ws-table"}, h("thead", null, h("tr", null,
        [t("종목", "Holding"), t("시작 비중", "Initial weight"), t("수익률 (USD)", "Return (USD)")].map(s => h("th", {text: s})))),
      h("tbody", null, r.holdings.map(s => h("tr", null, h("td", {text: nameOf(holdings.find(h => h.code === s.code))}),
        h("td", {text: `${fmt(s.weight_pct, 2)}%`}), h("td", {class: tone(s.return_pct), text: pct(s.return_pct)})))))));
  }
  const search = bindSearch($("#basketSearch"), $("#basketMatches"), stock => {
    if (holdings.some(s => s.code === stock.code)) { message = "duplicate"; summary(); return; }
    if (holdings.length >= 8) { message = "full"; summary(); return; }
    holdings.push({...stock, weight: String(Math.max(0, 10000 - total()) / 100)});
    clear(); rows();
  });
  for (const button of form.querySelectorAll("[data-basket]")) button.addEventListener("click", () => {
    holdings = samples[button.dataset.basket].map(s => ({...s, weight: "50"}));
    $("#basketSearch").value = ""; search.clear(); clear(); rows();
  });
  $("#equalWeights").addEventListener("click", () => {
    const unit = Math.floor(10000 / holdings.length), remainder = 10000 % holdings.length;
    holdings.forEach((s, i) => { s.weight = String((unit + (i < remainder ? 1 : 0)) / 100); });
    clear(); rows();
  });
  for (const input of [from, to]) input.addEventListener("input", () => clear());
  form.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.type === "search") e.preventDefault(); });
  form.addEventListener("submit", async e => {
    e.preventDefault();
    if (controls.disabled) return;
    if (!holdings.length || total() !== 10000 || holdings.some(s => bps(s) <= 0)) { clear("weights"); return; }
    const diff = (to.valueAsNumber - from.valueAsNumber) / day;
    if (!(diff > 0 && diff < 1095)) { clear("dates"); return; }
    clear("loading"); controls.disabled = true; search.clear();
    try {
      const response = await getJSON(`${API}api/portfolio/backtest`, { method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({holdings: holdings.map(s => ({code: s.code, weight_bps: bps(s)})), start: from.value, end: to.value}) }, 60000);
      if (!response.ok || !response.data?.curve?.length) message = ({422:"missing", 429:"busy"})[response.status] || "failed";
      else { result = response.data; message = ""; paintResult(); }
    } catch (e) { console.warn("Portfolio:", e.message); message = "failed"; }
    finally { controls.disabled = false; summary(); }
    if (result && $("#methodology").hidden) {
      selectTab($("#returnsTab"));
      $("#returnsTab").focus({preventScroll: true});
      $(".ws-tabs").scrollIntoView({block: "start", behavior: "instant"});
    }
  });
  function paint() {
    document.title = `${t("비중 백테스트", "Basket backtest")} · worker's terminal`;
    rows(); paintResult();
  }
  document.addEventListener("pt:language", paint);
  paint();
})();
