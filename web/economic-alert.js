"use strict";
(() => {
  const SEEN = "pt.economicAlerts.seen", WATCH = "pt.watch.v1", TOKEN = "pt.indicatorPopularity.token";
  const IND = {
    us_cpi: ["미국 소비자물가", "US CPI", "물가"], cpi: ["소비자물가", "CPI", "물가"],
    us10y: ["미 국채 10년", "US 10-year yield", "금리"], us2y: ["미 국채 2년", "US 2-year yield", "금리"],
    ktb3y: ["국고채 3년", "Korea 3-year yield", "금리"], fed: ["미국 기준금리", "Fed policy rate", "금리"],
    base: ["기준금리", "Korea policy rate", "금리"], ".IXIC": ["나스닥", "Nasdaq", "지수"],
    ".INX": ["S&P 500", "S&P 500", "지수"], KOSPI: ["코스피", "KOSPI", "지수"], usd: ["달러 환율", "USD/KRW", "환율"]
  };
  let seen = {}, message = "";
  try { seen = JSON.parse(localStorage.getItem(SEEN) || "{}"); } catch (_) { seen = {}; }
  if (!seen || typeof seen !== "object" || Array.isArray(seen)) seen = {};
  function impact(event) {
    const title = `${event.title || ""} ${event.title_en || ""}`.toLowerCase();
    const korea = event.country === "KR" || /한국|korea/.test(title);
    if (/cpi|pce|inflation|물가|개인소득|personal income|personal spending/.test(title))
      return { ids: korea ? ["cpi", "ktb3y", "KOSPI", "usd"] : ["us_cpi", "us10y", ".IXIC", "usd"], ko: "물가와 소비의 변화는 금리 전망·채권금리·환율·주식에 영향을 줄 수 있습니다.", en: "Inflation and spending can affect rate expectations, bond yields, currencies and stocks." };
    if (/gdp|국내총생산/.test(title))
      return { ids: korea ? ["ktb3y", "KOSPI", "usd"] : ["us10y", ".INX", "usd"], ko: "성장률은 경기 전망과 금리·주식·환율에 영향을 줄 수 있습니다.", en: "Growth can affect the economic outlook, rates, stocks and currencies." };
    if (/employment|payroll|unemployment|고용|실업/.test(title))
      return { ids: korea ? ["ktb3y", "KOSPI", "usd"] : ["us2y", "us10y", ".INX", "usd"], ko: "고용은 경기와 금리 전망에 영향을 줄 수 있습니다.", en: "Employment can affect the growth and interest-rate outlook." };
    if (/fomc|interest rate|금리|연준/.test(title))
      return { ids: korea ? ["base", "ktb3y", "KOSPI", "usd"] : ["fed", "us2y", "us10y", ".IXIC", "usd"], ko: "정책금리 전망은 채권금리·환율·주식에 영향을 줄 수 있습니다.", en: "Rate expectations can affect bond yields, currencies and stocks." };
    return { ids: korea ? ["KOSPI", "ktb3y", "usd"] : [".INX", "us10y", "usd"], ko: "발표 결과는 경기와 금리 전망에 영향을 줄 수 있습니다.", en: "The release may affect growth and rate expectations." };
  }
  function watchlist() {
    const value = JSON.parse(localStorage.getItem(WATCH) || "[]");
    if (!Array.isArray(value)) throw new Error("invalid watchlist");
    return value;
  }
  function has(id) {
    try { return watchlist().some((item) => item?.code === `ind:${id}`); } catch (_) { return false; }
  }
  async function add(id) {
    if (window.ptEconomicAdd) {
      message = window.ptEconomicAdd(id) ? t("왓치리스트에 추가했습니다.", "Added to your watchlist.") : t("왓치리스트는 10개까지입니다.", "The watchlist is limited to 10 items.");
      return;
    }
    try {
      const list = watchlist();
      if (list.some((item) => item?.code === `ind:${id}`)) return;
      if (list.length >= 10) { message = t("왓치리스트는 10개까지입니다.", "The watchlist is limited to 10 items."); return; }
      list.push({ kind: "ind", code: `ind:${id}`, name: IND[id][0], market: `지표 · ${IND[id][2]}` });
      localStorage.setItem(WATCH, JSON.stringify(list));
      message = t("왓치리스트에 추가했습니다.", "Added to your watchlist.");
      const token = localStorage.getItem(TOKEN);
      if (token) {
        const result = await getJSON(`${API}api/indicator-popularity`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token, indicators: list.filter((item) => item.kind === "ind").map((item) => item.code.slice(4)) }) });
        if (!result.ok) throw new Error("popularity update failed");
      }
    } catch (e) { message = t("저장 또는 인기 지표 갱신에 실패했습니다. 왓치리스트에서 확인해 주세요.", "Could not save or update popularity. Check your watchlist."); }
  }
  function show(d) {
    if (!d || d.stale || document.querySelector("#economicAlert")) return;
    const now = new Date(d.now);
    if (!Number.isFinite(now.getTime())) return;
    const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
    const cal = d.economic_calendar;
    const events = cal && (cal.state === "ok" || cal.state === "stale") ? (cal.upcoming || [])
      : (d.schedule || d.checkpoints || []).filter((e) => !e.kind || e.kind === "macro");
    const rows = events.filter((event) => {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(event.date || "") || !event.title) return false;
      const days = (Date.parse(`${event.date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000;
      return days >= 0 && days <= 7 && !seen[`${event.date}:${event.title}`]
        && (!event.release_at || Date.parse(event.release_at) > now.getTime());
    });
    if (!rows.length) return;
    const dialog = h("dialog", { id: "economicAlert", class: "economic-alert", "aria-labelledby": "economicAlertTitle" });
    const body = h("div"), status = h("p", { class: "muted small", role: "status" });
    function paint() {
      body.replaceChildren(...rows.map((event) => {
        const item = impact(event);
        const title = language === "en" ? event.title_en || event.title : event.title;
        return h("article", { class: "economic-alert-event" },
          h("h3", { text: `${event.date} · ${title}` }),
          event.time_kst ? h("p", { class: "muted small", text: `${event.time_kst} KST` }) : null,
          h("p", { text: t(item.ko, item.en) }),
          h("p", { class: "muted small", text: t("영향은 상황에 따라 달라지며 방향이 보장되지 않습니다.", "The direction and impact depend on conditions and are not guaranteed.") }),
          h("div", null, ...item.ids.map((id) => h("button", { class: "ind-chip", type: "button",
            text: `${has(id) ? "✓" : "+"} ${t(IND[id][0], IND[id][1])}`,
            onclick: async () => { await add(id); status.textContent = message; paint(); } }))));
      }));
    }
    const close = () => {
      for (const event of rows) seen[`${event.date}:${event.title}`] = event.date;
      seen = Object.fromEntries(Object.entries(seen).filter(([, day]) => day >= today).slice(-200));
      try { localStorage.setItem(SEEN, JSON.stringify(seen)); } catch (_) { /* Remains in memory. */ }
      dialog.close(); dialog.remove();
    };
    dialog.append(h("div", { class: "economic-alert-head" }, h("h2", { id: "economicAlertTitle", text: t("다가오는 경제지표", "Upcoming economic releases") }),
      h("button", { class: "text-btn", type: "button", onclick: close, text: t("닫기", "Close") })),
      h("p", { class: "muted small", text: t("발표 7일 전부터 표시합니다. 일정은 바뀔 수 있으니 발표처에서 확인하세요.", "Shown within seven days. Dates may change; verify with the source.") }),
      body, status);
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
    document.body.append(dialog); paint(); dialog.showModal();
  }
  async function load() {
    try { const r = await getJSON(`${API}api/terminal`, { cache: "no-store" }); if (r.ok) show(r.data); }
    catch (e) { console.warn("Economic alerts unavailable", e); }
  }
  document.addEventListener("pt:economic-data", (event) => show(event.detail));
  load();
  setInterval(load, 15 * 60 * 1000);
})();
