"use strict";

(() => {
  const feeds = {terminal: {}, research: {}}, batch = 24;
  const filters = $("#ideaFilters"), heading = $("#ideaHeading"), grid = $("#themesGrid"), more = $("#moreStocks");
  let busy = false, limit = batch, ideas = [], previousIdea = "";
  const periods = ["change_pct", "w1", "m1"];
  const labels = {
    change_pct: ["오늘", "Today"], w1: ["5거래일", "5 sessions"], m1: ["20거래일", "20 sessions"],
    cap: ["시가총액", "Market cap"], pbr: ["PBR", "P/B"], per: ["후행 PER", "Trailing P/E"], cns_per: ["예상 PER", "Forward P/E"],
    div: ["배당수익률", "Dividend yield"], net5: ["5일 순매수", "5D net buying"], hold: ["외국인 보유", "Foreign ownership"],
    hold_chg20: ["20일 보유 변화", "20D ownership Δ"],
  };
  const number = (v, d = 2) => fmt(v, d);
  const value = (key, v) => {
    if (!Number.isFinite(v)) return "—";
    if (periods.includes(key)) return pct(v);
    if (key === "cap" || key === "net5") return t(`${number(v, v % 1 ? 1 : 0)}억원`, `₩${number(v / 10, 1)}bn`);
    if (["per", "pbr", "cns_per"].includes(key)) return `${number(v)}×`;
    return `${key === "hold_chg20" && v > 0 ? "+" : ""}${number(v)}${key === "hold_chg20" ? " pp" : "%"}`;
  };
  const groupName = g => g === "all" ? t("전체", "All") : t(...ideaGroups[g]);
  const stockCount = n => t(`${number(n, 0)}종목`, `${number(n, 0)} ${n === 1 ? "stock" : "stocks"}`);
  const svg = (tag, attrs) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  function cover(idea) {
    const image = svg("svg", {viewBox: "0 0 200 90", "aria-hidden": "true", focusable: "false"});
    image.append(svg("use", {href: `discover-art.svg#${idea.art}`}));
    return h("div", {class: "idea-art", "data-art": idea.art}, image,
      h("span", {class: "idea-region", text: "KOR / EQUITIES", "aria-hidden": "true"}));
  }
  function chart(idea, stock, scales) {
    return h("dl", {class: "idea-chart"}, idea.cols.map(key => {
      const v = stock[key], scale = scales[key], known = Number.isFinite(v);
      const extent = known && scale.max ? Math.abs(v) / scale.max * (scale.signed ? 50 : 100) : 0;
      const left = (scale.signed ? 50 : 0) - (v < 0 ? extent : 0);
      const color = key === "net5" || key === "hold_chg20" || periods.includes(key) ? tone(v) : "";
      return h("div", {class: "idea-reading"},
        h("dt", {text: t(...labels[key])}), h("dd", null,
          h("span", {class: `idea-track${scale.signed ? " signed" : ""}${known ? "" : " absent"}`, "aria-hidden": "true"},
            known && h("i", {class: `${color}${v === 0 ? " zero" : ""}`, style: `left:${left}%;width:${extent}%`})),
          h("span", {class: color, text: value(key, v), "aria-label": known ? null : t("자료 없음", "Not available")})));
    }));
  }
  function scalesFor({rows, cols}) {
    const scales = Object.fromEntries(cols.map(k => [k, {max: 0, signed: periods.includes(k) || k === "net5" || k === "hold_chg20"}]));
    for (const r of rows) for (const k of cols) if (Number.isFinite(r[k])) {
      scales[k].max = Math.max(scales[k].max, Math.abs(r[k]));
      if (r[k] < 0) scales[k].signed = true;
    }
    const priceMax = Math.max(0, ...periods.map(k => scales[k]?.max || 0));
    for (const k of periods) if (scales[k]) scales[k].max = priceMax;
    return scales;
  }
  function stockCard(idea, r, scales) {
    const url = feeds.terminal.archived || feeds.research.archived
      ? `https://m.stock.naver.com/domestic/stock/${r.code}/total` : stockUrl(r.code);
    return h("article", {class: "ws-card idea-stock"},
      h("small", {class: "ws-eyebrow", text: [r.market, r.code].filter(Boolean).join(" / ")}),
      h("h3", null, link(url, null, nameOf(r))), chart(idea, r, scales),
      r.filing && h("p", {class: "idea-filing"}, link(r.filing.url, null,
        [t(r.filing.kind_ko, r.filing.kind_en), stampText(r.filing.date)].filter(Boolean).join(" · "))));
  }
  function tile(idea, group) {
    const strong = idea.profile && profileStrongest(idea.profile);
    return h("a", {class: "idea-card", href: `#${group}/${idea.id}`, "aria-label": t(`${idea.title} 묶음 열기`, `Explore ${idea.title}`) +
        (strong ? t(` · 가장 두드러진 성격: ${profileLabel(strong)}`, ` · Stands out for: ${profileLabel(strong)}`) : "")},
      cover(idea), h("div", {class: "idea-copy"},
        h("div", {class: "idea-top"}, h("div", null,
          h("small", {class: "ws-eyebrow", text: groupName(idea.group)}),
          h("h3", {text: idea.title}), h("p", {text: idea.rule})),
          idea.profile && profileChart(idea.profile)),
        h("div", {class: "idea-footer"}, h("b", {text: idea.available ? stockCount(idea.rows.length) : t("자료 없음", "No data")}),
          h("span", {text: idea.rows.slice(0, 2).map(nameOf).join(" · ")}), h("i", {"aria-hidden": "true", text: "↗"}))));
  }
  function route() {
    const [group, id] = location.hash.slice(1).split("/");
    return {group: group || "all", id};
  }
  function paint() {
    const {group, id} = route(), validGroup = group === "all" || Object.hasOwn(ideaGroups, group);
    const idea = id && ideas.find(x => x.id === id && (group === "all" || x.group === group));
    const fail = Object.entries(feeds).filter(([, f]) => f.failed).map(([k]) => k === "terminal" ? t("시세", "market data") : t("리서치", "research data"));
    document.title = idea ? `${idea.title} · worker's terminal`
      : t("발견 · worker's terminal", "Discover Korean Stocks — Themes, Value, Dividends & Foreign Flows · Worker's Terminal");
    filters.setAttribute("aria-label", t("아이디어 분류", "Idea categories"));
    for (const [i, g] of ["all", ...Object.keys(ideaGroups)].entries()) {
      const a = filters.children[i] || filters.appendChild(h("a", {href: `#${g}`}));
      a.textContent = groupName(g);
      if (g === group) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    }
    $("#discoverRetry").hidden = !fail.length || busy;
    $("#discoverStatus").textContent = [busy && t("불러오는 중"), fail.length && t(`${fail.join(" · ")}를 불러오지 못했습니다.`, `Could not load ${fail.join(" / ")}.`),
      ...Object.entries(feeds).filter(([, f]) => f.saved).map(([k]) => k === "terminal" ? t("시세: 저장본", "Market data: saved snapshot") : t("리서치: 저장본", "Research: saved snapshot"))].filter(Boolean).join(" · ");
    heading.replaceChildren(); grid.replaceChildren(); more.hidden = true;
    document.dispatchEvent(new Event("pt:ask-context"));
    if (!ideas.length) return;
    const title = text => h("h2", {id: "ideaTitle", tabindex: "-1", text});
    if (!validGroup || (id && !idea)) {
      heading.append(title(t("이 묶음을 불러올 수 없습니다.", "This collection is unavailable.")), h("a", {href: "#all", text: t("전체 묶음", "All collections")}));
    } else if (idea) {
      heading.append(h("a", {class: "idea-back", href: `#${group}`, text: t("← 묶음 목록", "← Back to collections")}),
        title(idea.title), h("p", {text: idea.rule}), h("p", {class: "small muted", text: idea.scope}));
      if (idea.profile) heading.append(h("div", {class: "idea-profile"}, profileChart(idea.profile, {size: 200}),
        h("div", null, h("h3", {text: t("묶음 성격", "Collection profile")}),
          h("p", {text: t("묶음 종목이 코스피·코스닥 전 종목 가운데 어디쯤인지(백분위, 0~100)의 중앙값입니다. 투자 점수나 추천이 아닙니다.",
            "Median percentile (0–100) of this collection's stocks among all KOSPI & KOSDAQ listings. Not a score or a recommendation.")}),
          h("dl", null, PROFILE_AXES.map(([k, ko, en, howKo, howEn]) => h("div", null, h("dt", {text: t(ko, en)}),
            h("dd", {text: `${idea.profile[k] == null ? t("자료 부족", "Not enough data") : Math.round(idea.profile[k] * 100)} · ${t(howKo, howEn)}`})))))));
      if (idea.summary) heading.append(h("dl", {class: "ws-mini-stats idea-averages", "aria-label": t("테마 평균", "Theme averages")}, idea.summary.map((v, i) =>
        h("div", null, h("dt", {text: t(...labels[periods[i]]) + t(" 평균", " avg.")}), h("dd", {class: tone(v), text: value(periods[i], v)})))));
      if (!idea.available || !idea.rows.length) {
        heading.append(h("p", {role: "status", text: idea.available ? t("현재 조건을 만족하는 종목이 없습니다.", "No stocks currently match these rules.")
          : t("분류에 필요한 자료가 없습니다.", "The data needed for this collection is unavailable.")}));
        return;
      }
      const scales = scalesFor(idea);
      const valuationDate = stampText(feeds.research.data?.companies?.valuation_date);
      if ((idea.group === "filings" || (idea.group === "industry" && !idea.summary)) && valuationDate) {
        heading.append(h("small", {class: "muted", text: t(`PBR·배당률 기준: ${valuationDate}`, `P/B & yield as of ${valuationDate}`)}));
      }
      heading.append(h("p", {class: "idea-key", text: `${stockCount(idea.rows.length)} · ` +
        t("막대는 묶음 안에서 같은 지표끼리 비교합니다. —는 자료 없음입니다.", "Bars compare like metrics within this collection. A dash means no data.")}));
      grid.append(...idea.rows.slice(0, limit).map(r => stockCard(idea, r, scales)));
      more.hidden = limit >= idea.rows.length;
      more.textContent = t(`종목 더 보기 (${Math.min(limit, idea.rows.length)}/${idea.rows.length})`, `Show more stocks (${Math.min(limit, idea.rows.length)}/${idea.rows.length})`);
    } else {
      const groups = Object.keys(ideaGroups).filter(g => group === "all" || g === group).map(g => ideas.filter(i => i.group === g));
      const list = Array.from({length: Math.max(...groups.map(a => a.length))}, (_, n) => groups.map(a => a[n]).filter(Boolean)).flat();
      heading.append(title(group === "all" ? t("전체 아이디어 묶음", "All collections") : groupName(group)),
        h("span", {class: "idea-count", text: t(`${list.length}개 묶음`, `${list.length} collections`)}));
      grid.append(...list.map(s => tile(s, group)));
    }
  }
  // Ask AI 예시 질문: 연 묶음(이름·규칙 + 앞 6종목), 목록 화면이면 오늘의 외국인 수급
  window.ptAskSamples = () => {
    const {group, id} = route();
    const idea = id && ideas.find(x => x.id === id && (group === "all" || x.group === group));
    if (idea?.rows?.length) {
      const names = idea.rows.slice(0, 6).map(r => `${nameOf(r)} (${r.code})`).join(", ");
      return [t(`'${idea.title}' 묶음(${names})의 공통점과 지금 주의할 점은?`,
        `What ties the "${idea.title}" collection together (${names}), and what should I watch out for now?`)];
    }
    return ideas.length ? [t("오늘 외국인 순매수가 몰린 종목과 그 이유는?", "Which stocks are foreign investors buying today, and why?")] : [];
  };
  function rebuild() {
    ideas = feeds.terminal.data || feeds.research.data ? discoverIdeas(feeds.terminal.data, feeds.research.data) : [];
    const ranks = collectionRanks(feeds.research.data?.companies?.rows);
    for (const idea of ideas) idea.profile = idea.available ? collectionProfile(ranks, idea.rows) : null;
    paint();
  }
  function valid(name, data) {
    if (!data || typeof data !== "object" || Array.isArray(data)) return false;
    const sets = name === "terminal" ? [data.themes, data.valuation?.rows, data.foreign?.rows] : [data.companies?.rows, data.filings?.returns];
    return sets.some(Array.isArray) && !sets.some(a => a != null && !Array.isArray(a)) &&
      !data.themes?.some(g => !g || typeof g.id !== "string" || !Array.isArray(g.stocks));
  }
  async function load() {
    if (busy) return;
    const focused = document.activeElement;
    const focusHref = focused?.tagName === "A" && (grid.contains(focused) || heading.contains(focused)) ? focused.href : null;
    busy = true;
    // 대시보드·리서치에서 막 받아 둔 시세·리서치가 있으면 그것으로 먼저 그린다(새로 받으면 다시 그림)
    if (!ideas.length) {
      for (const [name, feed] of Object.entries(feeds)) {
        const kept = !feed.data && keptJSON(name);
        if (kept && valid(name, kept)) { feed.data = kept; feed.saved = true; }
      }
      if (feeds.terminal.data || feeds.research.data) rebuild(); else paint();
    }
    await Promise.all(Object.entries(feeds).map(async ([name, feed]) => {
      try {
        let r = await getJSON(`${API}api/${name}`, {cache: "no-store"});
        const archived = !API && r.status === 404;
        if (archived) r = await getJSON(`data/${name}.json`);
        if (!r.ok || !r.data || typeof r.data !== "object" || Array.isArray(r.data)) throw new Error(`Invalid ${name} response (${r.status})`);
        if (!valid(name, r.data)) throw new Error(`Invalid ${name} collection data`);
        if (!archived) keepJSON(name, r.data);
        feed.data = r.data; feed.archived = archived; feed.saved = archived || !!r.data.stale; feed.failed = false;
      } catch (e) { console.warn("Discover:", e.message); feed.failed = true; feed.saved = !!feed.data; }
    }));
    busy = false; rebuild();
    if (focusHref) [...heading.querySelectorAll("a"), ...grid.querySelectorAll("a")]
      .find(a => a.href === focusHref)?.focus({preventScroll: true});
  }
  window.addEventListener("hashchange", () => {
    limit = batch; paint();
    const {group, id} = route();
    const back = !id && previousIdea && [...grid.querySelectorAll("a.idea-card")].find(a => a.hash === `#${group}/${previousIdea}`);
    (back || $("#ideaTitle"))?.focus();
    previousIdea = id || "";
  });
  more.addEventListener("click", () => {
    const start = limit; limit += batch; paint();
    grid.children[start]?.querySelector("a")?.focus();
  });
  document.addEventListener("pt:language", rebuild);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  setInterval(() => { if (!document.hidden) load(); }, 5 * 60 * 1000);
  $("#discoverRetry").addEventListener("click", load);
  previousIdea = route().id || ""; load();
})();
