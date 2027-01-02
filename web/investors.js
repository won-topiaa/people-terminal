"use strict";

(() => {
  let data = null, selected = "", failed = false, timer = 0;
  const number = value => value == null ? t("미공개", "Not disclosed") : fmt(value, 0);
  const ratio = value => value == null ? t("미공개", "Not disclosed") : `${fmt(value)}%`;
  const change = value => value == null ? t("미공개", "Not disclosed") : `${value > 0 ? "+" : ""}${fmt(value, 0)}`;
  const pp = value => value == null ? t("미공개", "Not disclosed") : `${value > 0 ? "+" : ""}${fmt(value)} pp`;
  const manager = id => data.managers.find(m => m.id === id);
  const label = m => enOr(m.name, m.name_en);

  function eventCard(e) {
    const action = e.corrected ? t("정정 보고", "Correction") : e.quantity_change > 0 ? t("보유 수량 증가", "Reported quantity increase")
      : e.quantity_change < 0 ? t("보유 수량 감소", "Reported quantity decrease")
        : e.quantity_change === 0 ? t("보유 수량 변동 없음", "No reported quantity change") : t("보유 보고", "Holding disclosure");
    return h("article", {class: "ws-card inv-event"},
      h("div", {class: "inv-meta"}, h("time", {datetime: e.date, text: t(`공시 ${e.date}`, `Filed ${e.date}`)}),
        h("strong", {text: action}), h("span", {text: e.market})),
      h("h3", null, h("a", {href: stockUrl(e.code), text: `${nameOf(e)} · ${e.code}`})),
      h("p", {text: `${label(manager(e.manager))} · ${t("대표보고자", "Reporting entity")}: ${e.reporter}`}),
      h("dl", {class: "inv-metrics"},
        ...[[t("보고된 보유비율", "Reported holding ratio"), ratio(e.ratio)],
          [t("비율 증감", "Ratio change"), pp(e.ratio_change)],
          [t("주식등 보유 수량", "Securities held"), number(e.quantity)],
          [t("수량 증감", "Quantity change"), change(e.quantity_change)]].map(([title, value]) =>
          h("div", null, h("dt", {text: title}), h("dd", {text: value})))),
      e.reason && h("p", {lang: "ko", text: `${t("보고사유(원문)", "Reason (original Korean)")}: ${e.reason}`}),
      h("a", {href: e.url, target: "_blank", rel: "noopener noreferrer", text: t("DART 원문 확인", "Read original DART filing")}));
  }

  function chart(rows) {
    const ordered = rows.filter(e => e.ratio != null).sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
    if (!ordered.length) return null;
    const first = ordered[0], last = ordered.at(-1), high = Math.max(1, ...ordered.map(e => e.ratio));
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 600 140");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", t(`${nameOf(first)} 공시별 보유비율`, `${nameOf(first)} disclosed holding ratios`));
    for (const [value, y] of [[high, 17], [0, 133]]) {
      const text = document.createElementNS(NS, "text");
      text.setAttribute("x", "5"); text.setAttribute("y", String(y)); text.setAttribute("font-size", "11");
      text.setAttribute("fill", "currentColor"); text.textContent = ratio(value); svg.append(text);
    }
    const start = Date.parse(`${first.date}T00:00:00Z`), end = Date.parse(`${last.date}T00:00:00Z`);
    for (const e of ordered) {
      const dot = document.createElementNS(NS, "circle"), title = document.createElementNS(NS, "title");
      dot.setAttribute("cx", String(end === start ? 300 : 24 + 552 * (Date.parse(`${e.date}T00:00:00Z`) - start) / (end - start)));
      dot.setAttribute("cy", String(114 - e.ratio / high * 90));
      dot.setAttribute("r", "5"); dot.setAttribute("fill", "currentColor");
      title.textContent = `${e.date}: ${ratio(e.ratio)}${e.corrected ? t(" (정정)", " (correction)") : ""}`;
      dot.append(title); svg.append(dot);
    }
    return h("figure", {class: "ws-card inv-chart"},
      h("h3", {text: `${nameOf(first)} · ${first.reporter}`}), svg,
      h("figcaption", {text: t(`공시 접수일별 보유비율 · ${first.date} ~ ${last.date} · 점 사이 보유를 추정하지 않습니다.`,
        `Ratios by filing date · ${first.date} to ${last.date} · Holdings between points are unknown.`)}));
  }

  // 핵심 투자 업종: 기관마다 마지막 보고로 본 5% 이상 보유(서버의 sectors)를 여섯 업종으로 묶은 비중.
  // 그림은 발견 화면의 둥근 그림(discover-profile.js)이고, 가장 큰 업종이 원 끝에 닿는다.
  // 줄을 누르면 그 업종의 보유 종목이 펼쳐진다(opened = 펼쳐 둔 줄. 다시 그리기 직전에 화면에서 읽어 두었다가 그대로 편다)
  const opened = new Set();
  const percent = value => value < .001 ? "<0.1%" : `${fmt(value * 100, 1)}%`;

  function sectors(who) {
    const s = data.sectors, title = h("h2", {id: "invSectorTitle", text: `${who} · ${t("핵심 투자 업종", "Core industries")}`});
    const held = s.holdings.filter(e => !selected || e.manager === selected).sort((a, b) => b.value - a.value);
    if (!held.length) return [title, h("p", {text: s.ready
      ? t("최근 2년 안에 5% 이상 보유를 보고한 공시를 확인하지 못했습니다. 미보유를 뜻하지 않습니다.", "No report of a stake of 5% or more found in the past 2 years. This does not mean no holdings.")
      : t("지난 2년 공시와 시가총액을 모으는 중입니다. 다 모이면 업종별 비중이 나타납니다.", "Collecting 2 years of filings and market caps. Industry weights will appear when complete.")})];
    const sum = rows => rows.reduce((total, e) => total + e.value, 0), all = sum(held), share = rows => sum(rows) / all;
    const groups = s.axes.map(a => ({key: a.key, name: enOr(a.name, a.name_en), held: held.filter(e => e.axis === a.key)}))
      .filter(g => g.held.length).sort((a, b) => sum(b.held) - sum(a.held));
    const axes = s.axes.filter(a => a.key !== "other").map(a => [a.key, a.name, a.name_en]);
    const profile = Object.fromEntries(groups.map(g => [g.key, share(g.held)]));
    const holding = (e, group) => h("li", null,
      h("span", null, h("a", {href: stockUrl(e.code), text: nameOf(e)}),
        h("small", null, [enOr(e.sector, e.sector_en), !selected && label(manager(e.manager)), `${t("보유비율", "Holding ratio")} ${ratio(e.ratio)}`]
          .filter(x => x && x !== group).join(" · "), " · ",
          h("a", {href: e.url, target: "_blank", rel: "noopener noreferrer", text: t(`공시 ${e.date}`, `Filed ${e.date}`)}))),
      h("strong", {text: percent(share([e]))}));
    const row = g => {
      const names = [...new Set(g.held.map(nameOf))], more = names.length - 3;
      return h("details", {class: "inv-sector", "data-key": g.key, open: opened.has(g.key)},
        h("summary", null, h("b", {text: g.name}), h("strong", {text: percent(share(g.held))}),
          h("small", {text: names.slice(0, 3).join(", ") + (more > 0 ? t(` 외 ${more}종목`, ` and ${more} more`) : "")})),
        h("ul", null, h("li", {class: "head"}, h("span", {text: t("보유 종목", "Holding")}), h("span", {text: t("비중", "Weight")})),
          g.held.map(e => holding(e, g.name))));
    };
    const [lead] = data.managers.map(m => ({m, share: share(held.filter(e => e.manager === m.id))})).sort((a, b) => b.share - a.share);
    return [title,
      h("p", {text: [t(`5% 이상 보유 ${held.length}건의 추정 평가액 비중`, `Share of estimated value across ${held.length} stakes of 5% or more`),
        !selected && lead.share >= .5 && t(`${label(lead.m)} 보유분이 ${fmt(lead.share * 100, 0)}%`, `${label(lead.m)} accounts for ${fmt(lead.share * 100, 0)}%`),
      ].filter(Boolean).join(" · ")}),
      h("div", {class: "inv-shape"}, profileChart(profile, {size: 260, axes, max: Math.max(...axes.map(([key]) => profile[key] ?? 0)) || 1}), h("div", null, groups.map(row))),
      h("p", {text: t(`그림은 가장 큰 업종을 원 끝에 맞췄습니다. 추정 평가액 = 마지막 보고의 보유비율 × 시가총액(${s.cap_date}). 5% 미만이거나 2년 넘게 새 보고가 없는 지분은 빠져 있어 전체 포트폴리오가 아닙니다.`,
        `The largest industry reaches the rim. Estimated value = ratio in the latest report × market cap (${s.cap_date}). Stakes under 5%, or with no new report in 2 years, are left out, so this is not the full portfolio.`)})];
  }

  // 공유 카드(share-card.js): 이 화면의 공시가 아니라 대시보드와 같은 외국인 수급 자료로 그린다
  mountIcons();
  $("#invCard").addEventListener("click", () => ptShareCard.open(ptShareCard.market));

  function paint() {
    document.title = `${t("투자자", "Investors")} · worker's terminal`;
    $("#invRetry").hidden = !failed && !["unavailable", "partial", "stale"].includes(data?.status);
    const state = data?.status;
    $("#invStatus").textContent = failed ? t("공시를 불러오지 못했습니다. 다시 시도해 주세요.", "Could not load disclosures. Please retry.")
      : !data ? t("불러오는 중") : [
        t(`최근 ${data.days}일 공시`, `Filings in the last ${data.days} days`),
        data.at && t(`${stampText(data.at)} 수집`, `Fetched ${stampText(data.at)}`),
        state === "loading" && t("첫 공시를 수집 중입니다.", "Collecting the first disclosures."),
        state === "unavailable" && t("공시 수집을 사용할 수 없습니다. 확인 안 됨은 미보유를 뜻하지 않습니다.", "Disclosure collection is unavailable. Unknown does not mean no holdings."),
        state === "partial" && t("일부 공시를 확인하지 못했습니다. 이전 확인 자료가 포함될 수 있습니다.", "Some filings could not be verified; previously verified data may be included."),
        state === "stale" && t("갱신이 지연되어 이전 공시를 보여줍니다.", "Refresh is delayed; showing earlier disclosures."),
      ].filter(Boolean).join(" · ");
    if (!data) return;
    $("#invSource").href = data.source_url;
    const managers = data.managers;
    const events = data.events.filter(e => managers.some(m => m.id === e.manager));
    $("#invManagers").replaceChildren(
      h("button", {type: "button", "aria-pressed": String(!selected), onclick: () => { selected = ""; paint(); }, text: t("전체 대상", "All managers")}),
      ...managers.map(m => {
        const count = events.filter(e => e.manager === m.id).length;
        return h("button", {type: "button", "aria-pressed": String(selected === m.id), onclick: () => { selected = m.id; paint(); }},
          h("strong", {text: label(m)}),
          h("small", {text: count ? t(`공시 ${count}건`, `${count} filings`) : t("공시 확인 안 됨", "No matching filing")}));
      }));
    const who = selected ? label(manager(selected)) : t("전체 투자자", "All investors"), box = $("#invSectors");
    for (const row of box.querySelectorAll("details")) opened[row.open ? "add" : "delete"](row.dataset.key);
    box.hidden = !data.sectors;
    box.replaceChildren(...(data.sectors ? sectors(who) : []));
    $("#invTitle").textContent = `${who} · ${t("보유 공시", "Holding disclosures")}`;
    const query = $("#invSearch").value.trim().toLocaleLowerCase();
    const shown = events.filter(e => (!selected || e.manager === selected) && `${e.name} ${e.name_en} ${e.code}`.toLocaleLowerCase().includes(query));
    $("#invSummary").textContent = t(`확인된 공시 ${shown.length}건 · 공시별 수치는 합산하지 않습니다.`, `${shown.length} verified filings · Figures are not aggregated across reports.`);
    const groups = new Map();
    for (const e of shown) {
      const key = `${e.code}/${e.reporter}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(e);
    }
    $("#invCharts").replaceChildren(...[...groups.values()].map(chart).filter(Boolean));
    $("#invHistory").hidden = !$("#invCharts").children.length;
    $("#invEvents").replaceChildren(...(shown.length ? shown.map(eventCard) : [
      h("p", {class: "inv-empty", text: ["loading", "unavailable"].includes(state) ? t("아직 확인된 공시가 없습니다.", "No verified disclosures yet.")
        : t("이 범위에서 일치하는 공시를 확인하지 못했습니다. 미보유·미매수를 뜻하지 않습니다.", "No matching filing in this scope. This does not establish no holdings or purchases.")})]));
  }

  async function load() {
    clearTimeout(timer);
    failed = false;
    paint();
    try {
      const r = await getJSON(`${API}api/investors`);
      if (!r.ok || !Array.isArray(r.data?.events) || !Array.isArray(r.data?.managers)) throw new Error(`Investors ${r.status}`);
      data = r.data;
      if (data.status === "loading" || data.refreshing) timer = setTimeout(load, 15000);
    } catch (error) {
      console.warn("Investors:", error.message);
      failed = true;
    }
    paint();
  }
  $("#invRetry").addEventListener("click", load);
  $("#invSearch").addEventListener("input", paint);
  document.addEventListener("pt:language", paint);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  load();
})();
