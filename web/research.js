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
for (const tab of tabs) {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", (event) => {
    const i = tabs.indexOf(tab);
    const next = { [sidebar.matches ? "ArrowDown" : "ArrowRight"]: (i + 1) % tabs.length,
      [sidebar.matches ? "ArrowUp" : "ArrowLeft"]: (i + tabs.length - 1) % tabs.length,
      Home: 0, End: tabs.length - 1 }[event.key];
    if (typeof next !== "number") return;
    event.preventDefault();
    selectTab(tabs[next]);
    tabs[next].focus();
  });
}
const initialTab = { industry: tabs[1], companies: tabs[2] }[new URLSearchParams(location.search).get("tab")];
if (tabs.includes(initialTab)) selectTab(initialTab);

const PAGE_SIZE = 8;
const feed = $("#researchFeed");
let snapshot = null, isStatic = false, failed = false, shown = PAGE_SIZE;
const note = (text) => h("p", { class: "muted small", text });
const companyLink = (item, name, englishName, fallback) => link(isStatic ? fallback : stockUrl(item.code),
  { lang: language === "en" && !englishName ? "ko" : language }, h("b", { text: enOr(name, englishName) }));

function filingRow(item) {
  const summary = language === "en" ? item.summary_en : item.summary_ko;
  const text = summary || t(item.title, "No English summary. See the original filing for details.");
  const kind = item.kind === "buyback" ? t("자사주", "Treasury shares") : t(item.kind_ko, item.kind_en);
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
  const names = { trade: t("교역", "Trade"), ports: t("항만", "Ports"), freight: t("운임", "Freight") };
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

function renderCompanies() {
  const data = snapshot?.companies;
  $("#researchGroups").hidden = isStatic || !snapshot;
  renderInvestorProfiles(snapshot?.investor_profiles, snapshot?.ownership);
  $("#researchCompanyRows").replaceChildren(...(data ? [
    h("p", { class: "muted small" }, t("시가총액 기준 최대 10개 종목", "Up to 10 stocks by market cap"), " · ",
      link("https://m.stock.naver.com/", null, t("출처: 네이버 증권", "Source: Naver Finance"))),
    dataTime(data.date),
    h("table", { class: "etf-t research-companies" },
      h("thead", null, h("tr", null, ...[t("기업", "Company"), "PBR", t("배당수익률", "Dividend yield")].map((text) => h("th", { scope: "col", text })))),
      h("tbody", null, ...data.rows.map((row) => h("tr", null,
        h("td", null, companyLink(row, row.name, row.name_en, row.url), h("small", { class: "muted", text: row.code })),
        h("td", { text: row.pbr == null ? "—" : `${fmt(row.pbr)}${t("배", "x")}` }),
        h("td", { text: row.div == null ? "—" : `${fmt(row.div)}%` })))))
  ] : snapshot ? [note(t("기업 자료를 사용할 수 없습니다.", "Company data is unavailable."))] : []));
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
document.addEventListener("pt:language", renderResearch);
loadResearch();
