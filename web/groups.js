"use strict";
// 그룹 지도(groups.html): 그룹마다 상장 계열사 · 오늘 등락 · 그룹 안 주주(지분) · 최대주주와 특수관계인 합계, 그리고 우선주 괴리율.
// 서버 /api/groups(terminal/groups.py). 1분마다 다시 받는다.
let GR = null;
const cellG = (cls, text) => h("span", { class: cls, text });
const reportText = (r) => {
  if (!r) return "";
  const [y, rc] = r.split("-");
  const ko = { 11014: "3분기", 11012: "반기", 11013: "1분기", 11011: "사업" }[rc] || "";
  const en = { 11014: "Q3", 11012: "H1", 11013: "Q1", 11011: "annual" }[rc] || "";
  return t(`${y}년 ${ko}보고서`, `${y} ${en} report`);
};
function render() {
  document.title = t("그룹 지도 · worker's terminal", "Korean Chaebol Ownership Map — Samsung, SK, Hyundai, LG · Worker's Terminal");
  $("#grTitle").textContent = t("그룹 지도", "Korean business groups");
  $("#grIntro").textContent = t("한국 대기업 그룹(재벌)의 상장 계열사를 누가 얼마나 가졌는지. 지분은 각 회사 정기보고서의 최대주주 현황(DART)입니다.",
    "Who owns the listed companies of Korea's big business groups (chaebol). Stakes come from each company's latest periodic report on DART (largest shareholder and related parties).");
  $("#grGrid").replaceChildren(...GR.groups.map((g) => h("section", { class: "panel" },
    h("div", { class: "ph" }, h("h2", { text: language === "en" ? g.name_en : g.name })),
    h("div", { class: "tbl gr" }, ...g.members.map((m) => {
      const owners = m.owners.map((o) => `${nameOf(o)} ${fmt(o.pct, 2)}%`).join(" · ");
      const rel = m.related != null ? t(`최대주주·특수관계인 합계 ${fmt(m.related, 2)}%`, `Largest holder & related parties: ${fmt(m.related, 2)}%`) : "";
      return link(stockUrl(m.code), { class: "tr" },
        h("span", { class: "nm col" }, h("b", { text: nameOf(m) }),
          h("small", { class: "own", text: owners ? t(`주주: ${owners}`, `Owned by ${owners}`) : t("그룹 지배 회사(위에 계열사 주주 없음)", "Group holding company (no listed affiliate above it)") }),
          rel ? h("small", { class: "own", text: `${rel} · ${reportText(m.report)}` }) : null),
        cellG(`c ${tone(m.change_pct)}`, pct(m.change_pct)));
    })))));
  $("#pfT").textContent = t("우선주 괴리율", "Preferred-share discount");
  $("#pfTbl").replaceChildren(h("div", { class: "tr head" }, h("span"), h("span", { text: t("보통주", "Common") }), h("span", { text: t("우선주", "Preferred") }), h("span", { text: t("괴리율", "Discount") })),
    ...GR.prefs.map((p) => link(stockUrl(p.pref), { class: "tr" },
      h("span", { class: "nm col" }, h("b", { text: nameOf(p) }), h("small", { text: language === "en" ? `${p.pref} (preferred)` : p.pref_name })),
      cellG("v", t(`${fmt(p.common_price, 0)}원`, `₩${fmt(p.common_price, 0)}`)), cellG("v", t(`${fmt(p.pref_price, 0)}원`, `₩${fmt(p.pref_price, 0)}`)),
      cellG("v", `${fmt(p.discount, 1)}%`))));
  $("#pfFoot").textContent = t("괴리율 = 1 − 우선주 값 ÷ 보통주 값. 우선주는 의결권이 없는 대신 배당을 조금 더 받는 주식으로, 보통 보통주보다 싸게 거래됩니다.",
    "Discount = 1 − preferred price ÷ common price. Preferred shares carry no voting rights (with a slightly higher dividend) and usually trade below common shares.");
  $("#grSrc").replaceChildren(`${t("출처")} `, link("https://dart.fss.or.kr", null, t("DART(최대주주 현황)", "DART (largest shareholders)")), " · ", link("https://m.stock.naver.com", null, t("네이버 증권")));
}
let retryTimer = null, fails = 0;
async function load() {
  clearTimeout(retryTimer);
  try {
    const r = await getJSON(`${API}api/groups`, { cache: "no-store" });
    if (r.ok) { GR = r.data; fails = 0; render(); $("#stamp").textContent = stampText(GR.at) ? `${t("지분", "Stakes")} ${stampText(GR.at)}` : ""; return; }
  } catch (_) { /* 잠깐 끊김 */ }
  if (!GR) $("#grGrid").replaceChildren(h("p", { class: "muted small", text: t("데이터를 불러오지 못했습니다.") }));
  retryTimer = setTimeout(load, GR ? 15000 : retryIn(fails++));
}
mountIcons();
document.addEventListener("pt:language", () => { if (GR) render(); });
load();
setInterval(() => { if (document.visibilityState === "visible") load(); }, 60000);
