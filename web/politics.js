"use strict";

(() => {
  const DIRECTION = {
    positive: ["수혜 가능", "Possible tailwind", "▲"], negative: ["부담 가능", "Possible headwind", "▼"],
    mixed: ["엇갈림", "Mixed", "◆"], watch: ["관련 업종", "Related", "•"],
  };
  let data = null, failed = false, waiting = false, tries = 0, timer = 0;

  const filterOf = () => {
    const [kind, key] = decodeURIComponent(location.hash.slice(1)).split("/");
    return (kind === "category" || kind === "sector") && key ? {kind, key} : null;
  };
  const categoryName = key => {
    const c = (data?.categories || []).find(x => x.key === key);
    return c ? enOr(c.name, c.name_en) : key;
  };
  const sectorName = key => {
    const s = data?.sectors?.[key];
    return s ? enOr(s.name, s.name_en) : key;
  };
  const when = iso => stampText(iso).replace(/^\d{4}-/, "");
  const textOf = (ko, en) => language === "en" && en ? {text: en, lang: null} : {text: ko, lang: language === "en" ? "ko" : null};

  function sectorLink(key, cls, ...kids) {
    const hint = data?.sectors?.[key]?.discover;
    return hint && /^[\w-]+\/[\w-]+$/.test(hint) ? h("a", {class: cls, href: `discover.html#${hint}`}, ...kids) : h("span", {class: cls}, ...kids);
  }

  function focus(issues) {
    const tally = new Map();
    for (const issue of issues) for (const m of issue.impacts || []) {
      const row = tally.get(m.sector) || {sector: m.sector, total: 0, positive: 0, negative: 0, mixed: 0, watch: 0};
      row.total++;
      row[m.direction] = (row[m.direction] || 0) + 1;
      tally.set(m.sector, row);
    }
    const rows = [...tally.values()].sort((a, b) => b.total - a.total || sectorName(a.sector).localeCompare(sectorName(b.sector)));
    const active = filterOf();
    $("#polFocus").hidden = !rows.length;
    $("#polSectors").replaceChildren(...rows.map(r => {
      const parts = ["positive", "negative", "mixed", "watch"].filter(d => r[d]);
      const label = t(`${sectorName(r.sector)}: 이슈 ${r.total}건`, `${sectorName(r.sector)}: ${r.total} ${r.total === 1 ? "issue" : "issues"}`)
        + (parts.some(d => d !== "watch") ? ` (${parts.map(d => `${t(...DIRECTION[d].slice(0, 2))} ${r[d]}`).join(", ")})` : "");
      return h("a", {class: "pol-sector-chip", href: `#sector/${r.sector}`, "aria-label": label,
        "aria-current": active?.kind === "sector" && active.key === r.sector ? "true" : null},
        h("b", {text: sectorName(r.sector)}),
        h("span", {class: "pol-bar", "aria-hidden": "true"}, ...parts.map(d => h("i", {class: d, style: `flex:${r[d]}`}))),
        h("small", {text: String(r.total), "aria-hidden": "true"}));
    }));
  }

  function filters(issues) {
    const active = filterOf();
    const counts = new Map();
    for (const issue of issues) counts.set(issue.category, (counts.get(issue.category) || 0) + 1);
    const cats = (data.categories || []).filter(c => counts.has(c.key));
    $("#polFilters").setAttribute("aria-label", t("정치·정책 분류", "Issue types"));
    $("#polFilters").replaceChildren(
      h("a", {href: "#", "aria-current": active ? null : "true", text: `${t("전체", "All")} ${issues.length}`}),
      ...cats.map(c => h("a", {href: `#category/${c.key}`, "aria-current": active?.kind === "category" && active.key === c.key ? "true" : null,
        text: `${enOr(c.name, c.name_en)} ${counts.get(c.key)}`})));
    $("#polFilters").hidden = !issues.length;
  }

  function impact(m) {
    const [ko, en, mark] = DIRECTION[m.direction] || DIRECTION.watch;
    const why = m.why ? textOf(m.why, m.why_en) : null;
    return h("li", {class: `pol-impact ${m.direction}`},
      sectorLink(m.sector, "pol-sector", h("i", {"aria-hidden": "true", text: mark}), sectorName(m.sector)),
      h("span", {class: "pol-dir", text: t(ko, en)}),
      why && h("p", {lang: why.lang, text: why.text}));
  }

  function card(issue) {
    const head = textOf(issue.headline, issue.headline_en);
    const summary = issue.summary ? textOf(issue.summary, issue.summary_en) : null;
    const impacts = issue.impacts || [];
    return h("article", {class: "ws-card pol-issue", id: `issue-${issue.id}`},
      h("div", {class: "pol-meta"},
        h("a", {class: "pol-cat", "data-cat": issue.category, href: `#category/${issue.category}`, text: categoryName(issue.category)}),
        issue.latest && h("time", {datetime: issue.latest, text: when(issue.latest)}),
        h("span", {text: t(`기사 ${issue.count}건`, `${issue.count} ${issue.count === 1 ? "article" : "articles"}`)})),
      h("h2", {lang: head.lang, text: head.text}),
      summary && h("p", {class: "pol-summary", lang: summary.lang, text: summary.text}),
      h("section", {class: "pol-impacts", "aria-label": t("영향을 줄 수 있는 업종", "Sectors it could affect")},
        h("h3", {text: impacts.length ? t("영향을 줄 수 있는 업종", "Could affect") : t("뚜렷한 영향 업종 없음", "No clear sector link")}),
        impacts.length > 0 && h("ul", null, impacts.map(impact))),
      issue.companies?.length > 0 && h("p", {class: "pol-companies"}, h("span", {text: t("기사에 나온 회사", "Companies named")}),
        ...issue.companies.map(c => link(stockUrl(c.code), null, nameOf(c)))),
      // 영향 업종의 대표주(추천 아님): 이슈에서 종목 한 장으로 바로 넘어간다
      issue.stocks?.length > 0 && h("div", {class: "pol-stocks", role: "group", "aria-label": t("관련 대표주", "Related stocks")},
        h("span", {text: t("관련 대표주", "Related stocks")}),
        ...issue.stocks.map(c => link(stockUrl(c.code), {class: "pol-stock",
          title: t(`${sectorName(c.sector)} 대표주 · 추천이 아닙니다`, `Large cap in ${sectorName(c.sector)} · not a recommendation`)}, nameOf(c)))),
      h("ul", {class: "pol-sources", "aria-label": t("원문 기사", "Original articles (Korean)")}, (issue.articles || []).map(a =>
        h("li", null, articleLink(a),
          h("small", {text: [language === "en" ? a.source_en : a.source, when(a.published), t("", "in Korean")].filter(Boolean).join(" · ")})))));
  }

  function paint() {
    document.title = `${t("정치·정책", "Politics & policy")} · worker's terminal`;
    $("#polRetry").hidden = !failed;
    if (!data) {
      $("#polStatus").textContent = failed ? t("정치·정책 뉴스를 불러오지 못했습니다.", "Could not load political news.")
        : waiting ? t("정치·정책 뉴스를 모으는 중입니다. 잠시 뒤 다시 불러옵니다.", "Collecting political news. We'll try again shortly.") : t("불러오는 중");
      return;
    }
    const issues = data.issues || [];
    const ai = data.by === "ai";
    $("#polStatus").textContent = [
      ai ? t("AI 정리", "AI digest") : t("키워드 분류 · AI 정리 아님", "Keyword match · not an AI digest"),
      t(`최근 ${data.hours}시간 제목 ${fmt(data.headlines, 0)}건`, `${fmt(data.headlines, 0)} headlines in the last ${data.hours} hours`),
      (data.sources || []).map(s => enOr(s.name, s.name_en)).join(", "),
      data.partial && t("일부 출처를 받지 못함", "Some sources unavailable"),
      stampText(ai ? data.ai_at : data.at) && t(`${stampText(ai ? data.ai_at : data.at)} 정리`, `Updated ${stampText(ai ? data.ai_at : data.at)}`),
    ].filter(Boolean).join(" · ");
    focus(issues);
    filters(issues);
    const active = filterOf();
    const shown = issues.filter(i => !active || (active.kind === "category" ? i.category === active.key
      : (i.impacts || []).some(m => m.sector === active.key)));
    $("#polHeading").hidden = !active && issues.length > 0;
    $("#polClear").hidden = !active;
    $("#polCount").textContent = !issues.length ? t("지금은 증시와 이어진 정치·정책 이슈가 없습니다.", "No market-relevant political issues right now.")
      : active ? t(`${active.kind === "category" ? categoryName(active.key) : sectorName(active.key)} · 이슈 ${shown.length}건`,
        `${active.kind === "category" ? categoryName(active.key) : sectorName(active.key)} · ${shown.length} ${shown.length === 1 ? "issue" : "issues"}`) : "";
    $("#polIssues").replaceChildren(...shown.map(card));
    top = shown[0] || null;
    document.dispatchEvent(new Event("pt:ask-context"));
  }
  // Ask AI 예시 질문: 지금 맨 위 이슈 + 전체 중 증시 영향이 큰 이슈
  let top = null;
  window.ptAskSamples = () => {
    if (!top) return [];
    const head = textOf(top.headline, top.headline_en).text;
    return [t(`'${head}' 이슈가 코스피와 관련 업종에 줄 영향은?`, `How could "${head}" affect KOSPI and the related sectors?`),
      t("지금 정치·정책 이슈 중 증시 영향이 가장 큰 것은?", "Which political issue matters most for Korean stocks right now?")];
  };

  async function load() {
    clearTimeout(timer);
    failed = false;
    if (!data) {  // 아래 메뉴로 갔다 돌아왔으면 이 탭에서 막 받아 둔 것부터(새로 받으면 다시 그림)
      const kept = keptJSON("politics");
      if (Array.isArray(kept?.issues)) data = kept;
    }
    paint();
    try {
      const r = await getJSON(`${API}api/politics`);
      if (r.status === 503 && !data) {
        waiting = true;
        timer = setTimeout(load, retryIn(tries++));
      } else if (!r.ok || !Array.isArray(r.data?.issues)) {
        throw new Error(`Politics ${r.status}`);
      } else {
        data = r.data; waiting = false; tries = 0;
        keepJSON("politics", r.data);
      }
    } catch (e) {
      console.warn("Politics:", e.message);
      failed = !data;
      waiting = false;
    }
    paint();
  }
  $("#polRetry").addEventListener("click", load);
  $("#polClear").addEventListener("click", e => { e.preventDefault(); history.pushState(null, "", location.pathname + location.search); paint(); });
  window.addEventListener("hashchange", paint);
  document.addEventListener("pt:language", paint);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && data && Date.now() - Date.parse(data.at) > 10 * 60 * 1000) load();
  });
  setInterval(() => { if (data && !document.hidden) load(); }, 10 * 60 * 1000);  // 띄워 둔 화면도 새 정리로
  load();
})();
