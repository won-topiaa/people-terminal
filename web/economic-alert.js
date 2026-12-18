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
  let seen = {}, message = "", current = null, latest = 0;
  const queue = new Map();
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
  // 경제 일정 공급처(Trading Economics)는 영어 이름만 준다: 한국어 화면에선 흔한 지표를 한국어로, 모르는 건 '나라 경제지표'로
  const KO_EVENTS = [[/core pce/i, "근원 PCE 물가"], [/pce/i, "PCE 물가"], [/core (?:inflation|cpi)/i, "근원 소비자물가"],
    [/inflation|cpi/i, "소비자물가"], [/ppi|producer price/i, "생산자물가"], [/gdp/i, "GDP 성장률"],
    [/non ?farm|payroll/i, "비농업 고용"], [/unemployment/i, "실업률"], [/retail sales/i, "소매판매"],
    [/fed interest rate|fomc/i, "FOMC 금리 결정"], [/interest rate/i, "기준금리 결정"], [/ism|pmi/i, "구매관리자지수(PMI)"],
    [/balance of trade|exports/i, "무역수지·수출"], [/personal (?:income|spending)/i, "개인소득·소비"]];
  const KO_COUNTRY = { US: "미국", KR: "한국", CN: "중국", JP: "일본", EU: "유로존", EA: "유로존", DE: "독일", GB: "영국" };
  function koTitle(event) {
    const title = event.title || "";
    if (/[가-힣]/.test(title)) return title;
    const name = (KO_EVENTS.find(([re]) => re.test(title)) || [])[1] || "경제지표 발표";
    return `${KO_COUNTRY[event.country] || ""} ${name}`.trim();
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
  const dayOf = now => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  const safeUrl = url => {
    try { return new URL(url).protocol === "https:" ? url : null; } catch (_) { return null; }
  };
  function enqueue(key, event) {
    if (!seen[key]) queue.set(key, event);
  }
  function advance(now) {
    latest = Math.max(latest, now.getTime());
    const today = dayOf(new Date(latest));
    for (const [key, event] of queue) if (key !== current &&
        (event.date < today || (event.release_at && Date.parse(event.release_at) <= latest))) queue.delete(key);
  }
  function show(d) {
    if (!d || d.stale) return;
    const now = new Date(d.now);
    if (!Number.isFinite(now.getTime())) return;
    advance(now);
    const today = dayOf(now);
    const cal = d.economic_calendar;
    const events = cal && (cal.state === "ok" || cal.state === "stale") ? (cal.upcoming || [])
      : (d.schedule || d.checkpoints || []).filter((e) => !e.kind || e.kind === "macro");
    const rows = events.filter((event) => {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(event.date || "") || !event.title) return false;
      const days = (Date.parse(`${event.date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000;
      return days >= 0 && days <= 7 && !seen[`${event.date}:${event.title}`]
        && (!event.release_at || Date.parse(event.release_at) > now.getTime());
    });
    for (const event of rows) enqueue(`${event.date}:${event.title}`, {type: "macro", today, ...event});
    drain();
  }
  function releases(d) {
    if (!d || !Array.isArray(d.items)) return;
    const now = new Date(d.now);
    if (!Number.isFinite(now.getTime())) return;
    advance(now);
    const today = dayOf(now);
    for (const event of d.items) if (event.date === today && event.id && event.materials?.length)
      enqueue(`earnings:${event.id}`, {...event, type: "earnings", today, partial: !!d.errors?.length});
    drain();
  }
  function drain() {
    if (current || document.querySelector("dialog[open]")) return;
    const first = queue.entries().next().value;
    if (!first) return;
    const [key, event] = first;
    current = key;
    const earnings = event.type === "earnings";
    const dialog = h("dialog", { id: "economicAlert", class: "economic-alert", "aria-labelledby": "economicAlertTitle" });
    const body = h("div"), status = h("p", { class: "muted small", role: "status" });
    function paint() {
      $("#economicAlertTitle").textContent = earnings ? t(`${event.corp} 실적 발표`, `${event.corp_en || event.corp} earnings release`)
        : t("다가오는 경제지표", "Upcoming economic releases");
      dialog.querySelector(".text-btn").textContent = t("닫기", "Close");
      if (earnings) {
        // 한국어 화면엔 한국어만: 미국 자료는 서버가 옮긴 title_ko·summary_ko, 아직 없으면 한국어 안내 + 접힌 영어 원문
        body.replaceChildren(...event.materials.map(material => {
          const us = material.country === "US";
          const title = language === "ko" ? (us ? material.title_ko || `${event.corp} 실적 자료` : material.title)
            : us ? material.title : material.kind_en || "Earnings";
          const summary = language === "ko" ? material.summary_ko : material.summary_en;
          const original = language === "ko" && !summary && us && material.summary_en;
          return h("article", {class: "economic-alert-event"},
            h("h3", {lang: language === "en" && !us ? "en" : language, text: title}),
            h("p", {lang: language, text: summary || (original
              ? "한국어 요약을 준비하고 있습니다. 원문(영어)에서 확인하세요."
              : t("요약 자료가 없습니다. 원문을 확인하세요.", "A summary is unavailable. Read the original release."))}),
            original ? h("details", {class: "muted small"}, h("summary", {text: "영어 원문 요약 보기"}),
              h("p", {lang: "en", text: material.summary_en})) : null,
            material.corrected ? h("p", {text: t("정정 공시", "Corrected filing")}) : null,
            safeUrl(material.url) ? h("a", {href: material.url, target: "_blank", rel: "noopener noreferrer",
              text: t(`원문 확인 · ${material.source}${us ? " (영어)" : ""}`, `Read source · ${material.source}`)}) : null);
        }));
        return;
      }
      const item = impact(event);
      const title = language === "en" ? event.title_en || event.title : event.title_ko || koTitle(event);
      body.replaceChildren(h("article", { class: "economic-alert-event" },
          h("h3", { text: `${event.date} · ${title}` }),
          event.time_kst ? h("p", { class: "muted small", text: `${event.time_kst} KST` }) : null,
          h("p", { text: t(item.ko, item.en) }),
          h("p", { class: "muted small", text: t("영향은 상황에 따라 달라지며 방향이 보장되지 않습니다.", "The direction and impact depend on conditions and are not guaranteed.") }),
          h("div", null, ...item.ids.map((id) => h("button", { class: "ind-chip", type: "button",
            text: `${has(id) ? "✓" : "+"} ${t(IND[id][0], IND[id][1])}`,
            onclick: async () => { await add(id); status.textContent = message; paint(); } })))));
    }
    const close = () => {
      seen[key] = event.type === "earnings" ? event.today : event.date;
      seen = Object.fromEntries(Object.entries(seen).filter(([, day]) => day >= event.today).slice(-200));
      try { localStorage.setItem(SEEN, JSON.stringify(seen)); } catch (_) { /* Remains in memory. */ }
      queue.delete(key);
      dialog.close(); dialog.remove(); current = null;
      document.removeEventListener("pt:language", paint);
      drain();
    };
    dialog.append(h("div", { class: "economic-alert-head" }, h("h2", { id: "economicAlertTitle",
      text: earnings ? t(`${event.corp} 실적 발표`, `${event.corp_en || event.corp} earnings release`) : t("다가오는 경제지표", "Upcoming economic releases") }),
      h("button", { class: "text-btn", type: "button", onclick: close, text: t("닫기", "Close") })),
      h("p", { class: "muted small", text: earnings
        ? t(`${event.date} 공개 자료 · 한국 시간 기준 · 공시·보도 자료의 요약이며 투자 권유가 아닙니다.`,
          `${event.date} published materials · Korea time · Filing and news summaries, not investment advice.`)
        : t("발표 7일 전부터 표시합니다. 일정은 바뀔 수 있으니 발표처에서 확인하세요.", "Shown within seven days. Dates may change; verify with the source.") }),
      body, status);
    if (event.partial) body.before(h("p", {class: "warn", text: t("일부 자료 수집이 지연되어 확인된 자료만 표시합니다.",
      "Some sources are unavailable; only verified materials are shown.")}));
    status.textContent = t("닫으면 다음 알림이 표시됩니다.", "Close to see the next notification.");
    dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
    document.addEventListener("pt:language", paint);
    document.body.append(dialog); paint(); dialog.showModal();
  }
  // 일정·실적 알림에 필요한 것만 한 번에 받는다(예전엔 페이지마다 시세 전체 50KB + 실적을 따로 받았다).
  // 대시보드는 app.js가 받은 시세도 pt:economic-data로 넘겨준다(같은 일정은 queue에서 한 번만)
  async function load() {
    try {
      const r = await getJSON(`${API}api/alerts`, { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      show(r.data?.calendar);
      releases(r.data?.releases);
    } catch (e) { console.warn("alerts unavailable", e); }
  }
  document.addEventListener("pt:economic-data", (event) => show(event.detail));
  document.addEventListener("close", () => queueMicrotask(drain), true);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  load();
  setInterval(load, 15 * 60 * 1000);
})();
