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
  // 해외 속보의 갈래(서버 terminal/breaking.py의 KINDS와 같은 열쇠)
  const KINDS = { war: ["전쟁·군사", "War & military"], finance: ["금융 충격", "Financial shock"], cyber: ["해킹·AI", "Hacking & AI"],
    trade: ["관세·제재", "Tariffs & sanctions"], disaster: ["재난", "Disaster"], leader: ["정치 격변", "Political upheaval"] };
  const STRIP_MS = 12 * 3600 * 1000;  // 속보 띠는 알린 지 12시간까지(그 뒤로는 서랍에만)
  const LAST = "pt.breaking";  // 이 탭에서 마지막으로 받은 속보. 다른 화면으로 옮겼을 때 띠가 늦게 끼어들어 화면이 밀리지 않게 먼저 그린다
  // 알림은 스스로 뜨지 않는다(첫 방문자에게 창이 연달아 뜨면 '대시보드 열기'를 가리고 스팸처럼 보였다).
  // 머리줄의 종 아이콘에 새 알림 수만 표시하고, 누르면 옆에 서랍이 열린다(화면을 막지 않음). 서랍을 열면 지금 알림은 읽음.
  // 해외 속보만은 읽기 전까지 머리줄 바로 아래 한 줄 띠로도 보인다. 제자리를 차지할 뿐 아무것도 가리지 않고, 닫으면 다시 나오지 않는다.
  let seen = {}, message = "", latest = 0;
  // 새로고침·뒤로 가기 때 브라우저는 첫 그림을 그리면서 보던 자리를 되살린다. 띠를 그보다 먼저 끼우면 띠 높이만큼 내려가 띠가 가려지므로 그 뒤에 끼운다
  let stripReady = document.readyState === "complete" || performance.getEntriesByType?.("navigation")[0]?.type === "navigate";
  if (!stripReady) addEventListener("load", () => requestAnimationFrame(() => requestAnimationFrame(() => { stripReady = true; paintStrip(); })), { once: true });
  const items = new Map();  // key → 속보·일정·실적(읽었든 안 읽었든 아직 유효한 것)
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
  function advance(now) {
    latest = Math.max(latest, now.getTime());
    const today = dayOf(new Date(latest));
    for (const [key, event] of items) if (event.date < today || (event.release_at && Date.parse(event.release_at) <= latest)
      || (event.type === "breaking" && Date.parse(event.until) <= latest)
      || (event.type === "earnings" && event.date !== today)) items.delete(key);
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
    for (const event of events) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(event.date || "") || !event.title) continue;
      const days = (Date.parse(`${event.date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86400000;
      if (days >= 0 && days <= 7 && (!event.release_at || Date.parse(event.release_at) > now.getTime()))
        items.set(`${event.date}:${event.title}`, { type: "macro", today, ...event });
    }
    render(false);
  }
  function releases(d) {
    if (!d || !Array.isArray(d.items)) return;
    const now = new Date(d.now);
    if (!Number.isFinite(now.getTime())) return;
    advance(now);
    const today = dayOf(now);
    for (const event of d.items) if (event.date === today && event.id && event.materials?.length)
      items.set(`earnings:${event.id}`, { ...event, type: "earnings", today, partial: !!d.errors?.length });
    render(false);
  }
  function breaking(d) {
    if (!d || !Array.isArray(d.items)) return;
    const now = new Date(d.now);
    if (!Number.isFinite(now.getTime())) return;
    advance(now);
    const live = new Map(d.items.filter((e) => e.id && e.title && safeUrl(e.url) && Date.parse(e.until) > now.getTime())
      .map((e) => [`breaking:${e.id}`, { ...e, type: "breaking", date: dayOf(new Date(e.until)) }]));  // date = 읽음 표시를 지워도 되는 날
    for (const [key, event] of items) if (event.type === "breaking" && !live.has(key)) items.delete(key);
    for (const [key, event] of live) items.set(key, event);
    render(false);
  }
  const unread = () => [...items.keys()].filter((key) => !seen[key]);
  function markRead(only) {  // only가 있으면 그것 하나만
    for (const [key, event] of items) if (!only || key === only) seen[key] = event.type === "earnings" ? event.today : event.date;
    const today = dayOf(new Date(latest || Date.now()));
    seen = Object.fromEntries(Object.entries(seen).filter(([, day]) => day >= today).slice(-200));
    try { localStorage.setItem(SEEN, JSON.stringify(seen)); } catch (_) { /* Remains in memory. */ }
  }

  // ---- 종 아이콘 + 서랍
  const badge = h("span", { class: "alert-badge", "aria-hidden": "true" });
  const bell = h("button", { type: "button", id: "alertBell", class: "icon-btn alert-bell", "aria-haspopup": "dialog",
    "aria-expanded": "false", "aria-controls": "alertDrawer", hidden: true }, icon("bell"), badge);
  const title = h("h2", { id: "alertDrawerTitle" });
  const closeBtn = h("button", { type: "button", class: "text-btn", onclick: () => setOpen(false) });
  const intro = h("p", { class: "muted small" }), body = h("div", { class: "alert-list" }), status = h("p", { class: "muted small", role: "status" });
  const drawer = h("section", { id: "alertDrawer", class: "alert-drawer", role: "dialog", "aria-modal": "false",
    "aria-labelledby": "alertDrawerTitle", hidden: true }, h("div", { class: "economic-alert-head" }, title, closeBtn), intro, body, status);
  const strip = h("section", { class: "news-strip", hidden: true });
  function mount() {
    const bar = document.querySelector(".ws-utils") || document.querySelector(".topbar .tb-right") || document.querySelector(".topbar");
    if (!bar) return false;
    const lang = bar.querySelector("#languageBtn");
    lang && lang.parentElement === bar ? bar.insertBefore(bell, lang) : bar.append(bell);
    document.body.append(drawer);
    document.querySelector(".ws-nav")?.after(strip);
    return true;
  }
  function setOpen(open) {
    drawer.hidden = !open;
    bell.setAttribute("aria-expanded", String(open));
    if (open) { markRead(); status.textContent = ""; render(); closeBtn.focus({ preventScroll: true }); }
    else if (drawer.contains(document.activeElement)) bell.focus({ preventScroll: true });
    paintBadge();
  }
  function paintBadge() {
    const n = unread().length;
    bell.hidden = !items.size;
    badge.textContent = n ? String(Math.min(n, 9)) + (n > 9 ? "+" : "") : "";
    badge.hidden = !n;
    const label = n ? t(`알림 ${n}개 새로 있음`, `Notifications: ${n} new`) : t("알림", "Notifications");
    bell.setAttribute("aria-label", label);
    bell.title = label;
    paintStrip();
  }
  const headline = (e) => language === "ko" && e.title_ko ? { lang: "ko", text: e.title_ko } : { lang: "en", text: e.title };
  const since = (e) => ago(e.published, new Date(latest).toISOString());
  const newest = (a, b) => Date.parse(b.at) - Date.parse(a.at);
  function paintStrip() {
    const e = stripReady && unread().map((key) => ({ ...items.get(key), key })).filter((x) => x.type === "breaking" && latest - Date.parse(x.at) < STRIP_MS).sort(newest)[0];
    strip.hidden = !e;
    if (!e) { strip.replaceChildren(); return; }
    strip.setAttribute("aria-label", t("해외 속보", "Breaking world news"));
    strip.replaceChildren(h("div", { class: "ns-in" },
      h("button", { type: "button", class: "ns-open", "aria-haspopup": "dialog", onclick: () => setOpen(true) },
        h("b", { class: "ns-tag", text: t("속보", "Breaking") }),
        h("span", { class: "ns-title", ...headline(e) }),
        h("span", { class: "ns-meta", text: `${since(e)} · ${t(`${e.source} 등 ${e.outlets}곳 보도`, `${e.outlets} outlets incl. ${e.source}`)}` })),
      h("button", { type: "button", class: "icon-btn ns-x", "aria-label": t("속보 닫기", "Dismiss breaking news"),
        onclick: () => { markRead(e.key); paintBadge(); (strip.querySelector(".ns-x") || bell).focus({ preventScroll: true }); } }, icon("x"))));  // 안 본 속보가 더 있으면 그것이 이어서 나온다
  }
  function eventCard(event) {
    if (event.type === "breaking") {
      const links = [{ source: event.source, url: event.url }, ...(event.also || [])].filter((x) => safeUrl(x.url));
      const rest = event.outlets - links.length;
      return h("article", { class: "economic-alert-event" },
        h("p", { class: "ns-kind muted small" }, h("b", { class: "ns-tag", text: t("속보", "Breaking") }),
          h("span", { text: t(...(KINDS[event.kind] || ["해외", "World"])) }), h("span", { text: since(event) })),
        h("h3", headline(event)),
        language === "ko" && event.summary_ko ? h("p", { text: event.summary_ko }) : null,
        h("p", { class: "ns-src small" }, links.map((x) => h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer", text: x.source })),
          rest > 0 ? h("span", { class: "muted", text: t(`외 ${rest}곳`, `+${rest} more`) }) : null));
    }
    if (event.type === "earnings") {
      // 한국어 화면엔 한국어만: 미국 자료는 서버가 옮긴 title_ko·summary_ko, 아직 없으면 한국어 안내 + 접힌 영어 원문
      return h("article", { class: "economic-alert-event" },
        h("h3", { text: t(`${event.corp} 실적 발표`, `${event.corp_en || event.corp} earnings release`) }),
        h("p", { class: "muted small", text: t(`${event.date} 공개 자료 · 공시·보도 자료의 요약이며 투자 권유가 아닙니다.`,
          `${event.date} published materials · Filing and news summaries, not investment advice.`) }),
        event.partial ? h("p", { class: "warn", text: t("일부 자료 수집이 지연되어 확인된 자료만 표시합니다.",
          "Some sources are unavailable; only verified materials are shown.") }) : null,
        ...event.materials.map(material => {
          const us = material.country === "US";
          const head = language === "ko" ? (us ? material.title_ko || `${event.corp} 실적 자료` : material.title)
            : us ? material.title : material.kind_en || "Earnings";
          const summary = language === "ko" ? material.summary_ko : material.summary_en;
          const original = language === "ko" && !summary && us && material.summary_en;
          return h("div", { class: "alert-material" },
            h("h4", { lang: dataLang(), text: head }),
            h("p", { lang: summary ? dataLang() : language, text: summary || (original
              ? "한국어 요약을 준비하고 있습니다. 원문(영어)에서 확인하세요."
              : t("요약 자료가 없습니다. 원문을 확인하세요.", "A summary is unavailable. Read the original release.")) }),
            original ? h("details", { class: "muted small" }, h("summary", { text: "영어 원문 요약 보기" }),
              h("p", { lang: "en", text: material.summary_en })) : null,
            material.corrected ? h("p", { text: t("정정 공시", "Corrected filing") }) : null,
            safeUrl(material.url) ? h("a", { href: material.url, target: "_blank", rel: "noopener noreferrer",
              text: t(`원문 확인 · ${material.source}${us ? " (영어)" : ""}`, `Read source · ${material.source}`) }) : null);
        }));
    }
    const item = impact(event);
    const name = language !== "ko" ? event.title_en || event.title : event.title_ko || koTitle(event);
    return h("article", { class: "economic-alert-event" },
      h("h3", { text: `${event.date} · ${name}` }),
      event.time_kst ? h("p", { class: "muted small", text: `${event.time_kst} KST` }) : null,
      h("p", { text: t(item.ko, item.en) }),
      h("div", null, ...item.ids.map((id) => h("button", { class: "ind-chip", type: "button",
        text: `${has(id) ? "✓" : "+"} ${t(IND[id][0], IND[id][1])}`,
        onclick: async () => { await add(id); status.textContent = message; render(); } }))));
  }
  // force가 아니면(1분마다 오는 시세) 알림 목록이 바뀌었을 때만 서랍을 다시 그린다(읽던 펼침·안내 문구가 날아가지 않게)
  let drawn = "";
  function render(force = true) {
    paintBadge();
    const keys = [...items.keys()].join("|");
    if (drawer.hidden || (!force && keys === drawn)) return;
    drawn = keys;
    title.textContent = t("알림", "Notifications");
    closeBtn.textContent = t("닫기", "Close");
    intro.textContent = [[...items.values()].some((e) => e.type === "breaking") ? t("해외 속보는 언론사 여러 곳이 함께 쓴 큰일만 이틀 동안 보여 줍니다. 한국어 제목은 AI가 옮겼으니 원문을 확인하세요.",
      "Breaking news covers only major events reported by several outlets, and stays for two days.") : "",
      t("경제지표는 발표 7일 전부터, 실적 자료는 공개된 날 보여 줍니다. 영향은 상황에 따라 다르며 방향이 보장되지 않습니다.",
      "Economic releases appear within seven days; earnings materials on the day they are published. Impact depends on conditions and is not guaranteed.")].filter(Boolean).join(" ");
    const order = { breaking: 0, earnings: 1, macro: 2 };
    const list = [...items.values()].sort((a, b) => order[a.type] - order[b.type] || (a.type === "breaking" ? newest(a, b) : a.date.localeCompare(b.date)));
    body.replaceChildren(...(list.length ? list.map(eventCard) : [h("p", { class: "muted small", text: t("새 알림이 없습니다.", "No notifications.") })]));
  }
  if (!mount()) return;
  bell.addEventListener("click", () => setOpen(drawer.hidden));
  // Esc는 보이는 서랍만 닫는다: 첫 화면도 Esc로 닫히므로 먼저 받아(capture) 거기까지 보내지 않는다
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !drawer.getClientRects().length) return;
    e.stopPropagation();
    setOpen(false);
  }, true);
  // 바깥을 누르면 닫는다. 서랍 안 버튼이 누르는 사이 다시 그려져 문서에서 빠져도 바깥으로 치지 않게, 누른 순간의 경로로 본다
  document.addEventListener("click", (e) => {
    const path = e.composedPath();
    if (!drawer.hidden && !path.includes(drawer) && !path.includes(bell) && !path.includes(strip)) setOpen(false);
  });
  document.addEventListener("pt:language", () => render());
  // 속보·일정·실적 알림에 필요한 것만 한 번에 받는다(예전엔 페이지마다 시세 전체 50KB + 실적을 따로 받았다).
  // 대시보드는 app.js가 받은 시세도 pt:economic-data로 넘겨준다(같은 일정은 한 번만)
  async function load() {
    try {
      const r = await getJSON(`${API}api/alerts`, { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      show(r.data?.calendar);
      releases(r.data?.releases);
      breaking(r.data?.breaking);
      try { sessionStorage.setItem(LAST, JSON.stringify(r.data?.breaking || null)); } catch (_) { /* 기억 못 하면 받은 뒤에 그린다 */ }
    } catch (e) { console.warn("alerts unavailable", e); }
  }
  document.addEventListener("pt:economic-data", (event) => show(event.detail));
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  try { breaking(JSON.parse(sessionStorage.getItem(LAST) || "null")); } catch (_) { /* 받은 뒤에 그린다 */ }
  load();
  setInterval(load, 5 * 60 * 1000);  // 서버는 해외 속보를 10분마다 확인한다
})();
