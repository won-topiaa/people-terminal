"use strict";

const tablist = $("#researchTabs");
const tabs = [...tablist.querySelectorAll('[role="tab"]')];
const sidebar = matchMedia("(min-width: 820px)");
function syncTabOrientation() {
  tablist.setAttribute("aria-orientation", sidebar.matches ? "vertical" : "horizontal");
}
sidebar.addEventListener("change", syncTabOrientation);
syncTabOrientation();

function selectTab(tab) {
  for (const item of tabs) {
    const active = item === tab;
    item.setAttribute("aria-selected", String(active));
    item.tabIndex = active ? 0 : -1;
    document.getElementById(item.getAttribute("aria-controls")).hidden = !active;
  }
}
// 고른 탭을 주소(?tab=)에 남긴다: 새로 고침·공유 링크가 같은 탭으로 열리게
function rememberTab(tab) {
  const key = ["", "industry", "companies"][tabs.indexOf(tab)];
  const u = new URL(location.href);
  if (key) u.searchParams.set("tab", key); else u.searchParams.delete("tab");
  history.replaceState(null, "", u.pathname + u.search + u.hash);
}
for (const tab of tabs) {
  tab.addEventListener("click", () => { selectTab(tab); rememberTab(tab); });
  tab.addEventListener("keydown", (event) => {
    const i = tabs.indexOf(tab);
    const next = { [sidebar.matches ? "ArrowDown" : "ArrowRight"]: (i + 1) % tabs.length,
      [sidebar.matches ? "ArrowUp" : "ArrowLeft"]: (i + tabs.length - 1) % tabs.length,
      Home: 0, End: tabs.length - 1 }[event.key];
    if (typeof next !== "number") return;
    event.preventDefault();
    selectTab(tabs[next]);
    rememberTab(tabs[next]);
    tabs[next].focus();
  });
}
const initialTab = { industry: tabs[1], companies: tabs[2] }[new URLSearchParams(location.search).get("tab")];
if (tabs.includes(initialTab)) selectTab(initialTab);

const PAGE_SIZE = 8;
const feed = $("#researchFeed");
let snapshot = null, isStatic = false, failed = false, shown = PAGE_SIZE;
let preliminaryData = null, selectedPreliminaryRelease = "";
let selectedIndustryCycle = "semiconductors";
const note = (text) => h("p", { class: "muted small", text });
const companyLink = (item, name, englishName, fallback) => link(isStatic ? fallback : stockUrl(item.code),
  { lang: language === "en" && !englishName ? "ko" : language }, h("b", { text: enOr(name, englishName) }));

function filingRow(item) {
  const summary = language === "en" ? item.summary_en : item.summary_ko;
  const text = summary || t(item.title, "No English summary. See the original filing for details.");
  // 서버가 결정·신탁·소각·결과를 가른 이름표를 준다. 예전 저장본처럼 영어 이름표가 없을 때만 넓은 이름으로
  const kind = t(item.kind_ko, item.kind_en || (item.kind === "buyback" ? "Treasury shares" : englishCopy(item.kind_ko)));
  const date = stampText(item.date);
  return h("li", { class: "fi" },
    h("div", { class: "research-filing-top" }, companyLink(item, item.corp, item.corp_en),
      h("span", { class: `ci-tag k-${item.kind}`, text: kind }),
      item.corrected ? h("span", { class: "chip", text: t("정정", "Amended") }) : null,
      h("time", { class: "fi-d", datetime: date, text: date })),
    h("p", { class: "fi-sum", text }),
    h("div", { class: "research-sources" },
      link(item.url, { class: "ki-source" }, t("DART 원문", "DART original (Korean)")),
      item.by === "ai" && summary ? h("span", { class: "chip", text: t("AI 요약") }) : null));
}

function renderFilings() {
  const returns = feed.value === "returns";
  const filings = snapshot?.filings;
  $("#researchCaution").hidden = !returns;
  $("#researchCoverage").textContent = !filings ? "" : t(
    `수집 당시 코스피 시가총액 상위 50개 회사의 선별 공시 · 최근 ${returns ? filings.return_days : filings.days}일`,
    `Selected filings from companies in the KOSPI top 50 at collection · last ${returns ? filings.return_days : filings.days} days`);
  const entries = filings?.[returns ? "returns" : "major"] || [];
  const status = $("#researchFilingStatus");
  const collected = dataTime(filings?.at, "수집");
  status.replaceChildren(...(collected ? [collected] : []));
  if (filings?.at && (filings.partial || (returns && filings.return_partial))) {
    status.append(collected ? " · " : "", t("일부 공시가 빠졌을 수 있습니다. DART에서 확인하세요.",
      "Coverage may be incomplete. Check DART for newer or missing filings."));
  }
  $("#researchList").replaceChildren(...(entries.length ? entries.slice(0, shown).map(filingRow)
    : filings ? [h("li", { class: "fi muted small", text: filings.at
      ? t("표시할 공시가 없습니다.", "No filings to show in this feed.")
      : t("공시 자료를 아직 사용할 수 없습니다.", "Filings data is not yet available.") })] : []));
  $("#researchMoreBox").hidden = entries.length <= shown;
}

function renderIndustry() {
  const status = $("#researchIndustryStatus");
  const names = { trade: t("교역", "Trade"), ports: t("항만", "Ports"), freight: t("운임", "Freight"),
    industry: t("생산·재고", "Production/inventory") };
  const delayed = Object.keys(names).filter((key) => snapshot?.refresh?.[key]?.error).map((key) => names[key]);
  status.hidden = isStatic || !delayed.length;
  status.textContent = delayed.length ? t(
    `${delayed.join(" · ")}: 공식 자료 갱신이 지연되어 마지막으로 확인된 기준 기간을 표시합니다.`,
    `${delayed.join(" · ")}: refresh delayed. Showing the last verified reporting period.`) : "";
  const data = snapshot?.semiconductor_exports;
  $("#researchExports").replaceChildren(...(data ? [
    h("div", { class: "ki-row" }, h("span", { text: t("수출금액지수 · 전년 대비", "Export value index · year over year") }),
      h("b", { text: pct(data.change_pct) })),
    dataTime(data.as_of),
    note(t("한국은행 ECOS 월별 지표입니다. 수출액 자체나 출하량이 아니며 HBM만 따로 집계한 수치도 아닙니다.",
      "Monthly Bank of Korea ECOS series. It is not an export amount or shipment volume, and does not isolate HBM.")),
    link(data.url, { class: "ki-source" }, t("출처: 한국은행 ECOS", "Source: Bank of Korea ECOS"))
  ] : snapshot ? [note(t("반도체 수출 지수 자료를 사용할 수 없습니다.", "The semiconductor export index is unavailable."))] : []));
}

const INDUSTRY_EN = {
  "반도체": "Semiconductors", "석유제품": "Petroleum products", "승용차": "Passenger cars",
  "철강제품": "Steel products", "선박": "Ships", "컴퓨터주변기기": "Computer peripherals",
  "무선통신기기": "Wireless communication devices", "자동차부품": "Automotive parts",
  "정밀기기": "Precision instruments", "가전제품": "Home appliances",
  "반도체제조장비": "Semiconductor equipment", "기계류": "Machinery"
};
const preliminaryKey = (row) => `${row.kind}:${row.start}:${row.end}`;
function preliminaryLabel(row) {
  if (!row?.start || !row?.end) return t("기간 미상", "Unknown period");
  if (language === "en") return `${row.start}–${row.end} · preliminary`;
  const [year, month, day] = row.start.split("-").map(Number);
  return `${year}년 ${month}월 ${day}~${Number(row.end.slice(-2))}일 · 잠정치`;
}
function preliminaryAmount(value) {
  if (!Number.isFinite(value)) return noValue;
  return language === "en" ? `$${fmt(value / 1000, 2)}B` : `${fmt(value / 100, 1)}억 달러`;
}
function preliminaryBar(value, series, max) {
  if (!Number.isFinite(value)) return null;
  const width = Math.min(48, Math.abs(value) / max * 48);
  const left = value < 0 ? 50 - width : 50;
  return h("span", { class: `preliminary-bar ${series} ${tone(value)}`, style: `left:${left}%;width:${width}%`, "aria-hidden": "true" });
}
function renderPreliminaryExports(data) {
  preliminaryData = data;
  const select = $("#preliminaryRelease"), controls = $("#preliminaryReleaseControls");
  const period = $("#preliminaryPeriod");
  const workdays = $("#preliminaryWorkdays"), chart = $("#preliminaryExportsChart");
  const source = $("#preliminaryExportSource");
  const releases = data?.releases || [];
  select.replaceChildren(...releases.map((row) => h("option", { value: preliminaryKey(row), text: preliminaryLabel(row) })));
  if (!releases.length) {
    controls.hidden = true;
    period.textContent = isStatic ? t("저장본 미포함", "Not in snapshot") : t("갱신 대기", "Refresh pending");
    workdays.textContent = "";
    chart.replaceChildren(note(isStatic
      ? t("저장된 스냅샷에는 관세청의 품목별 잠정 수출 상세가 없습니다. 공개 서버의 실시간 자료에서 확인할 수 있습니다.",
        "The saved snapshot does not include Customs product-level export estimates. They are available from the live service.")
      : t("관세청의 최신 10일·20일 품목별 잠정 자료를 기다리고 있습니다. 월간 발표에는 같은 품목표가 없어 표시하지 않습니다.",
        "Waiting for the latest Customs 10-day/20-day product estimates. Monthly releases do not include the same product table.")));
    source.replaceChildren(link("https://www.customs.go.kr", { class: "ki-source" },
      t("출처: 관세청", "Source: Korea Customs Service")));
    return;
  }
  controls.hidden = false;
  const release = releases.find((row) => preliminaryKey(row) === selectedPreliminaryRelease)
    || releases.find((row) => Array.isArray(row.industries) && row.industries.length) || releases[0];
  const latestMissingDetails = release !== releases[0] && !releases[0].industries?.length;
  selectedPreliminaryRelease = preliminaryKey(release);
  select.value = selectedPreliminaryRelease;
  period.textContent = preliminaryLabel(release);
  const currentDays = release.workdays, previousDays = release.workdays_prev;
  workdays.textContent = Number.isFinite(currentDays) && Number.isFinite(previousDays)
    ? t(`전체 조업일수 ${fmt(previousDays, 1)}일 → ${fmt(currentDays, 1)}일을 적용한 일평균 보정 추정치입니다. 업종별 조업일수는 별도로 제공되지 않습니다.`,
      `The adjusted estimate applies total working days (${fmt(previousDays, 1)} → ${fmt(currentDays, 1)}). Industry-specific working days are not published.`)
    : t("조업일수 자료가 없어 일평균 보정치를 계산할 수 없습니다.", "Working-day counts are missing, so an adjusted estimate cannot be calculated.");
  const items = release.industries;
  if (!Array.isArray(items) || !items.length) {
    chart.replaceChildren(note(t("관세청 첨부표의 품목별 자료를 읽지 못했습니다. 총수출 잠정치와 혼합하지 않고 별도로 표시합니다.",
      "Could not read the product table in the Customs attachment. It is kept separate from the preliminary total exports.")));
  } else {
    const max = Math.max(1, ...items.flatMap((item) => [Math.abs(item.yoy_pct), Math.abs(item.daily_avg_yoy || 0)]).filter(Number.isFinite));
    chart.replaceChildren(
      h("div", { class: "preliminary-legend" },
        h("span", { class: "preliminary-legend-raw", text: t("원자료 전년 대비", "Published YoY") }),
        h("span", { class: "preliminary-legend-adjusted", text: t("일평균 보정 추정", "Daily-average estimate") })),
      h("div", { class: "preliminary-industry-chart" }, ...items.map((item) => {
        const label = t(item.name, INDUSTRY_EN[item.name] || item.name);
        const raw = Number.isFinite(item.yoy_pct) ? `${item.yoy_pct > 0 ? "+" : ""}${fmt(item.yoy_pct, 1)}%` : noValue;
        const adjusted = Number.isFinite(item.daily_avg_yoy) ? `${item.daily_avg_yoy > 0 ? "+" : ""}${fmt(item.daily_avg_yoy, 1)}%` : noValue;
        const description = `${label}, ${t("원자료", "published")}: ${raw}, ${t("보정 추정", "adjusted estimate")}: ${adjusted}`;
        return h("div", { class: "preliminary-industry-row" },
          h("div", { class: "preliminary-industry-name" }, h("b", { text: label }), h("small", { class: "muted", text: preliminaryAmount(item.exports_usd_m) })),
          h("div", { class: "preliminary-track", role: "img", "aria-label": description },
            h("span", { class: "preliminary-zero", "aria-hidden": "true" }),
            preliminaryBar(item.yoy_pct, "raw", max),
            preliminaryBar(item.daily_avg_yoy, "adjusted", max)),
          h("div", { class: "preliminary-values" },
            h("span", { class: tone(item.yoy_pct), text: raw }),
            h("span", { class: tone(item.daily_avg_yoy), text: adjusted })));
      })),
      ...(latestMissingDetails ? [note(t("최신 발표에는 품목별 표가 없어, 가장 최근 품목표가 있는 발표 기간을 표시합니다.",
        "The latest release has no product table; showing the most recent release that has one."))] : []),
      note(t("관세청 첨부표의 주요 수출 품목만 표시합니다. 표에 없는 품목은 0이 아니라 미수록이며, 일평균 보정치는 전체 조업일수를 적용한 추정치입니다.",
        "Only major export products listed in the customs attachment are shown. Omitted products are not zero; the adjusted daily average is an estimate using total working days.")),
      note(t("막대는 0%를 가운데 두며, 길이는 선택한 발표 기간 내 최대 절댓값을 기준으로 합니다.",
        "Bars are centered at 0%; lengths are scaled to the largest absolute change in the selected release.")));
  }
  const sourceItems = [];
  if (release.industry_error) sourceItems.push(h("span", { class: "chip" }, t("업종별 자료 갱신 지연", "Industry detail refresh delayed")));
  sourceItems.push(link(release.url, { class: "ki-source" }, t("출처: 관세청 원문", "Source: Korea Customs Service")));
  source.replaceChildren(...sourceItems);
}

const INDUSTRY_CYCLE_LABELS = {
    semiconductors: { ko: "반도체", en: "Semiconductors" },
    passenger_cars: { ko: "승용차", en: "Passenger cars" },
    ships: { ko: "선박", en: "Ships" }
};
function industryCycleSvg(rows, label) {
    const width = 720, height = 220, left = 44, right = 704, top = 14, bottom = 184;
    const values = rows.flatMap((row) => [row.production_yoy_pct, row.inventory_yoy_pct]).filter(Number.isFinite);
    if (!values.length) return null;
    const limit = Math.max(5, Math.ceil(Math.max(...values.map(Math.abs)) / 5) * 5);
    const x = (index) => left + index / Math.max(1, rows.length - 1) * (right - left);
    const y = (value) => top + (limit - value) / (limit * 2) * (bottom - top);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "industry-cycle-svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
    for (const tick of [limit, 0, -limit]) {
      const line = document.createElementNS(svg.namespaceURI, "line");
      line.setAttribute("x1", String(left));
      line.setAttribute("x2", String(right));
      line.setAttribute("y1", String(y(tick)));
      line.setAttribute("y2", String(y(tick)));
      line.setAttribute("class", tick === 0 ? "industry-cycle-zero" : "industry-cycle-grid");
      svg.append(line);
      const text = document.createElementNS(svg.namespaceURI, "text");
      text.setAttribute("x", String(left - 7));
      text.setAttribute("y", String(y(tick) + 4));
      text.setAttribute("text-anchor", "end");
      text.textContent = `${tick}%`;
      svg.append(text);
    }
    for (const [key, css] of [["production_yoy_pct", "production"], ["inventory_yoy_pct", "inventory"]]) {
      let pathData = "", connected = false;
      rows.forEach((row, index) => {
        const value = row[key];
        if (!Number.isFinite(value)) {
          connected = false;
          return;
        }
        pathData += `${connected ? "L" : "M"}${x(index).toFixed(1)},${y(value).toFixed(1)}`;
        connected = true;
      });
      if (pathData) {
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.setAttribute("d", pathData);
        path.setAttribute("class", `industry-cycle-line ${css}`);
        svg.append(path);
      }
    }
    for (const index of [...new Set([0, Math.floor((rows.length - 1) / 2), rows.length - 1])]) {
      const text = document.createElementNS(svg.namespaceURI, "text");
      text.setAttribute("x", String(x(index)));
      text.setAttribute("y", "210");
      text.setAttribute("text-anchor", index === 0 ? "start" : index === rows.length - 1 ? "end" : "middle");
      text.textContent = rows[index].month;
      svg.append(text);
    }
    return svg;
}
function renderIndustryCycle(data) {
    const select = $("#industryCycleSector"), controls = $("#industryCycleControls");
    const period = $("#industryCyclePeriod");
    const metrics = $("#industryCycleMetrics"), chart = $("#industryCycleChart");
    const mapping = $("#industryCycleMapping"), caveat = $("#industryCycleCaveat"), source = $("#industryCycleSource");
    const series = data?.series || {};
    const available = Object.keys(INDUSTRY_CYCLE_LABELS).filter((key) =>
      Array.isArray(series[key]?.rows) && series[key].rows.length > 0);
    select.replaceChildren(...available.map((key) =>
      h("option", { value: key, text: t(INDUSTRY_CYCLE_LABELS[key].ko, INDUSTRY_CYCLE_LABELS[key].en) })));
    if (!available.length) {
      controls.hidden = true;
      period.textContent = isStatic ? t("저장본 미포함", "Not in snapshot") : t("갱신 대기", "Refresh pending");
      metrics.replaceChildren();
      chart.replaceChildren(note(isStatic
        ? t("저장된 스냅샷에는 ECOS 월별 산업 지수가 포함되지 않습니다. 공개 서버의 실시간 자료에서 확인할 수 있습니다.",
          "The saved snapshot does not include monthly ECOS indices. They are available from the live service.")
        : t("ECOS 월별 산업 지수를 기다리고 있습니다. 자료 연결이 복구되면 자동으로 표시됩니다.",
          "Waiting for monthly ECOS indices. They will appear automatically when the source refresh succeeds.")));
      mapping.textContent = "";
      caveat.textContent = "";
      source.replaceChildren(link("https://ecos.bok.or.kr/", { class: "ki-source" },
        t("출처: 한국은행 ECOS", "Source: Bank of Korea ECOS")));
      return;
    }
    controls.hidden = false;
    if (!available.includes(selectedIndustryCycle)) selectedIndustryCycle = available[0];
    select.value = selectedIndustryCycle;
    const item = series[selectedIndustryCycle], rows = item.rows;
    const lastValue = (key) => [...rows].reverse().find((row) => Number.isFinite(row[key]))?.[key];
    const production = lastValue("production_yoy_pct"), inventory = lastValue("inventory_yoy_pct");
    const inventoryAvailable = rows.some((row) => Number.isFinite(row.inventory_yoy_pct));
    period.textContent = `${t("기준", "Through")} ${item.rows.at(-1)?.month || data.through || "—"}`;
    metrics.replaceChildren(...[
      ["생산지수", "Production index", production, "production"],
      ["재고지수", "Inventory index", inventory, "inventory"]
    ].map(([ko, en, value, css]) => h("div", { class: `industry-cycle-metric ${css}` },
      h("span", { class: "muted small", text: t(ko, en) }),
      h("b", { class: Number.isFinite(value) ? tone(value) : "", text: Number.isFinite(value) ? `${value > 0 ? "+" : ""}${fmt(value, 1)}%` : noValue }),
      h("small", { class: "muted", text: t("전년 동월 대비", "year over year") }))));
    const label = `${t(INDUSTRY_CYCLE_LABELS[selectedIndustryCycle].ko, INDUSTRY_CYCLE_LABELS[selectedIndustryCycle].en)} · ${t("월별 생산·재고 지수 전년 대비", "monthly production and inventory index year over year")}`;
    const svg = industryCycleSvg(rows, label);
    const chartItems = [svg || note(t("비교 가능한 전년 동월 지수가 없습니다.", "No year-over-year index values are available yet."))];
    if (!inventoryAvailable) chartItems.push(note(t("현재 조회 범위에는 이 산업 분류의 재고지수 자료가 없습니다.",
      "ECOS returned no inventory-index values for this industry classification in the queried period.")));
    chart.replaceChildren(...chartItems);
    const industryName = language === "en" ? item.industry_en : item.industry_ko;
    mapping.textContent = `${industryName} · ${language === "en" ? item.mapping_en : item.mapping_ko}`;
    caveat.textContent = t("월별 원지수의 전년 동월 대비입니다. 위 관세청 품목별 수출 잠정치와 주기·산업 분류가 달라 직접 비교나 인과 해석에 주의하세요.",
      "Monthly unadjusted indices, year over year. The Customs product export estimates above use a different frequency and classification; compare cautiously and do not infer causation.");
    source.replaceChildren(link(data.source_url, { class: "ki-source" },
      t("출처: 한국은행 ECOS · 국가데이터처 산업별 지수(901Y032)",
        "Source: Bank of Korea ECOS · National Data Office industry indices (901Y032)")));
}

const COMPANY_PAGE_SIZE = 30;
let companyPage = 0;
const companySearch = $("#researchCompanySearch"), companyMarket = $("#researchCompanyMarket");
const normalizeCompanyQuery = (text) => (text || "").normalize("NFKC").toLowerCase().replace(/\s+/g, "");

function renderCompanyRows() {
  const rows = snapshot?.companies?.rows || [], market = companyMarket.value;
  const query = normalizeCompanyQuery(companySearch.value);
  const matching = rows.filter((row) => (!market || (row.market || "KOSPI") === market)
    && (!query || [row.code, row.name, row.name_en].some((value) => normalizeCompanyQuery(value).includes(query))));
  const total = matching.length;
  companyPage = Math.min(companyPage, Math.max(0, Math.ceil(total / COMPANY_PAGE_SIZE) - 1));
  const start = companyPage * COMPANY_PAGE_SIZE, end = Math.min(start + COMPANY_PAGE_SIZE, total);
  $("#researchCompanyCount").textContent = total ? t(
    `${fmt(total, 0)}종목 중 ${fmt(start + 1, 0)}–${fmt(end, 0)} 표시`,
    `Showing ${fmt(start + 1, 0)}–${fmt(end, 0)} of ${fmt(total, 0)} stocks`) : "";
  $("#researchCompanyPages").hidden = total <= COMPANY_PAGE_SIZE;
  $("#researchCompanyPrev").disabled = start === 0;
  $("#researchCompanyNext").disabled = end === total;
  const capText = (cap) => {
    if (cap == null) return "—";
    if (cap >= 10000) return t(`${fmt(cap / 10000)}조`, `₩${fmt(cap / 10000)}tn`);
    return t(`${fmt(cap, 0)}억`, `₩${fmt(cap / 10)}bn`);
  };
  $("#researchCompanyRows").replaceChildren(...(total ? [
    h("table", { class: "etf-t research-companies" },
      h("thead", null, h("tr", null, ...[t("기업", "Company"), t("시총", "Market cap"), t("PBR", "P/B"), t("배당률", "Yield")].map((text) => h("th", { scope: "col", text })))),
      h("tbody", null, ...matching.slice(start, end).map((row) => h("tr", null,
        h("td", null, companyLink(row, row.name, row.name_en, row.url),
          h("small", { class: "muted", text: `${row.market || "KOSPI"} · ${row.code}` })),
        h("td", { text: capText(row.cap) }),
        h("td", { text: row.pbr == null ? "—" : `${fmt(row.pbr)}${t("배", "x")}` }),
        h("td", { text: row.div == null ? "—" : `${fmt(row.div)}%` })))))
  ] : rows.length ? [note(t("조건에 맞는 종목이 없습니다.", "No stocks match these filters."))]
    : snapshot ? [note(t("기업 자료를 사용할 수 없습니다.", "Company data is unavailable."))] : []));
}

function renderCompanies() {
  const data = snapshot?.companies;
  const delayed = snapshot?.refresh?.companies?.error;
  $("#researchGroups").hidden = isStatic || !snapshot;
  $("#researchCompanyControls").hidden = !data?.rows.length;
  companyMarket.options[0].textContent = t("전체", "All markets");
  const coverage = $("#researchCompanyCoverage");
  coverage.replaceChildren();
  if (data?.rows.length) {
    coverage.append(data.directory ?
      t("코스피·코스닥 상장 종목, 시가총액 순 · ETF·ETN 제외", "KOSPI & KOSDAQ listings by market cap · excludes ETFs and ETNs") :
      t("전체 목록이 없어 현재 확인 가능한 코스피 대형주만 표시합니다.", "Full directory unavailable; showing available KOSPI large caps."),
      " · ", link("https://m.stock.naver.com/", null, t("출처: 네이버 증권", "Source: Naver Finance")));
    const stamp = dataTime(data.date);
    if (stamp) coverage.append(" · ", stamp);
    if (data.valuation_date && data.directory) coverage.append(h("span", { class: "research-company-note" },
      t("PBR·배당수익률은 확인된 종목만 표시", "P/B and dividend yield shown where available"), " · ", dataTime(data.valuation_date)));
    if (delayed && data.directory) coverage.append(h("span", { class: "research-company-note" },
      t("목록 갱신이 지연되어 마지막 확인 자료를 표시합니다.", "Refresh delayed; showing the last verified directory.")));
  }
  renderCompanyRows();
  renderInvestorProfiles(snapshot?.investor_profiles, snapshot?.ownership);
}

function renderInvestorProfiles(profiles, ownership) {
  const box = $("#investorProfiles");
  if (!snapshot) return;
  if (!profiles || !Object.keys(profiles).length) {
    box.replaceChildren(note(t("확인된 기업별 자료를 사용할 수 없습니다.", "Verified company profiles are unavailable.")));
    return;
  }
  const labels = {
    securities: t("상장 증권", "Listed securities"),
    english: t("영문 자료", "English resources"),
    returns: t("주주환원 이행", "Shareholder returns delivered"),
    governance: t("지배구조", "Governance")
  };
  const opened = new Set([...box.querySelectorAll("details[open]")].map((item) => item.dataset.code));
  box.replaceChildren(
    note(t("증권·영문 자료·주주환원 이행은 원문으로 확인한 기록입니다. 실제 매매 가능 여부는 거주국과 증권사에 따라 다릅니다.",
      "Securities, English resources and completed returns are manually verified. Trading eligibility depends on your residence and broker.")),
    ...Object.entries(profiles).map(([code, profile], i) => h("details", {
      class: "research-profile", "data-code": code, open: box.querySelector("details") ? opened.has(code) : i === 0
    },
    h("summary", null, h("b", { text: t(profile.name.ko, profile.name.en) }), h("span", { class: "muted", text: `KRX ${code}` })),
    h("dl", { class: "profile-grid" }, ...Object.entries(labels).map(([key, label]) => {
      const item = profile[key];
      const dart = key === "governance" ? ownership?.[code] : null;
      return h("div", null, h("dt", { text: label }), h("dd", null,
        item ? t(item.ko, item.en) : !dart ? t("확인된 자료 없음", "No verified data") : null,
        item ? h("div", null, link(item.url, { class: "ki-source" }, t("원문", "Source"))) : null,
        dart ? h("p", { class: "small" }, t("최대주주·특수관계인 지분(보통주 또는 의결권주)", "Largest shareholder and related parties (common or voting shares)"),
          `: ${fmt(dart.pct)}% · `, dataTime(dart.period), " ",
          link(dart.url, { class: "ki-source" }, t("DART 원문", "DART original (Korean)"))) : null));
    })))));
}

function renderResearch() {
  document.title = `${t("한국 리서치")} · worker's terminal`;
  feed.options[0].textContent = t("주요 공시");
  feed.options[1].textContent = t("주주환원 발표", "Shareholder-return announcements");
  const status = $("#researchStatus");
  status.hidden = !!snapshot && !isStatic;
  status.textContent = failed ? t("리서치 데이터를 불러오지 못했습니다.", "Could not load research data.")
    : isStatic ? t("저장된 스냅샷을 보고 있습니다. 실시간 데이터가 아닙니다.", "You’re viewing a saved snapshot, not live data.")
      : t("불러오는 중");
  $("#researchRetry").hidden = !failed;
  renderFilings();
  if (snapshot) {
    renderTrade(snapshot.trade);
    renderLogistics(snapshot.logistics);
  }
  renderPreliminaryExports(snapshot?.industry_exports);
  renderIndustryCycle(snapshot?.industry_cycle);
  renderIndustry();
  renderCompanies();
}

async function loadResearch() {
  failed = false;
  renderResearch();
  try {
    let r = await getJSON(`${API}api/research`, { cache: "no-store" });
    const useStatic = !API && r.status === 404;
    if (useStatic) r = await getJSON("data/research.json", { cache: "no-store" });
    if (!r.ok || !Array.isArray(r.data?.filings?.major) || !Array.isArray(r.data?.filings?.returns)) {
      throw new Error(`Invalid research response (HTTP ${r.status})`);
    }
    snapshot = r.data;
    isStatic = useStatic;
  } catch (error) {
    console.warn("Could not load research data:", error.message);
    failed = true;
  }
  renderResearch();
}

feed.addEventListener("change", () => { shown = PAGE_SIZE; renderFilings(); });
$("#researchMore").addEventListener("click", () => {
  const index = shown;
  shown += PAGE_SIZE;
  renderFilings();
  $("#researchList").children[index]?.querySelector("a")?.focus();
});
$("#researchRetry").addEventListener("click", loadResearch);
const filterCompanies = () => { companyPage = 0; renderCompanyRows(); };
companySearch.addEventListener("input", filterCompanies);
companyMarket.addEventListener("change", filterCompanies);
for (const [id, step] of [["researchCompanyPrev", -1], ["researchCompanyNext", 1]]) {
  $(`#${id}`).addEventListener("click", () => {
    companyPage += step;
    renderCompanyRows();
    $("#researchCompanyCount").focus();
  });
}
$("#preliminaryRelease").addEventListener("change", (event) => {
  selectedPreliminaryRelease = event.target.value;
  renderPreliminaryExports(preliminaryData);
});
$("#industryCycleSector").addEventListener("change", (event) => {
  selectedIndustryCycle = event.target.value;
  renderIndustryCycle(snapshot?.industry_cycle);
});
document.addEventListener("pt:language", renderResearch);
loadResearch();
