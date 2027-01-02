"use strict";
// 그룹 지도(groups.html): 여섯 그룹의 상장 계열사를 지분으로 이은 마인드맵. 가운데에서 그룹으로 갈라지고, 회사마다 자기를 가장 많이 가진
// 그룹 안 회사에서 선이 나온다(굵을수록 지분이 크다). 누르면 주소 #그룹 · #그룹/종목코드로 그 그룹의 지도와 자세한 정보가 열린다.
// 아래는 우선주 괴리율. 서버 /api/groups(terminal/groups.py). 1분마다 다시 받는다.
let GR = null, here = "", mapTop = 0;  // here: 지금 보는 주소(#…), mapTop: 전체 지도에서 보던 높이
const view = $("#grView");
const cellG = (cls, text) => h("span", { class: cls, text });
const groupName = (g) => enOr(g.name, g.name_en);
const wonG = (v) => (v == null ? "-" : t(`${fmt(v, 0)}원`, `₩${fmt(v, 0)}`));
const reportText = (r) => {
  if (!r) return "";
  const [y, rc] = r.split("-");
  const ko = { 11014: "3분기", 11012: "반기", 11013: "1분기", 11011: "사업" }[rc] || "";
  const en = { 11014: "Q3", 11012: "H1", 11013: "Q1", 11011: "annual" }[rc] || "";
  return t(`${y}년 ${ko}보고서`, `${y} ${en} report`);
};
const ownersText = (owners) => { const list = owners.map((o) => `${nameOf(o)} ${fmt(o.pct, 2)}%`).join(" · "); return t(`주주: ${list}`, `Owned by ${list}`); };
const relatedText = (m) => (m.related == null ? "" : `${t(`최대주주·특수관계인 합계 ${fmt(m.related, 2)}%`, `Largest holder & related parties: ${fmt(m.related, 2)}%`)} · ${reportText(m.report)}`);
const ownedText = (m) => (m.owners.length ? ownersText(m.owners) : !m.report ? t("자료 없음", "No data")
  : t("그룹 지배 회사(위에 계열사 주주 없음)", "Group holding company (no listed affiliate above it)"));

// 주소에서 고른 그룹과 회사. 모르는 주소면 전체 지도
function route() {
  const [id, code] = location.hash.slice(1).split("/");
  const group = GR.groups.find((g) => g.id === id);
  return { group, firm: group?.members.find((m) => m.code === code) };
}

// 지분을 나무로: 맨 위는 첫 회사(서버가 지배 구조 위쪽부터 준다), 나머지는 가장 많이 가진 그룹 안 회사 아래에 단다.
// 서로 물린 지분(현대모비스 → 현대차 → 기아 → 현대모비스)은 이미 자기 아래에 달린 회사를 건너뛰어 끊는다.
function treeOf(members) {
  const up = new Map(), inside = new Set(members.map((m) => m.code));
  const isUnder = (code, top) => { for (let c = code; c; c = up.get(c)?.code) if (c === top) return true; return false; };
  for (const m of members.slice(1)) {
    const owner = m.owners.filter((o) => inside.has(o.code) && !isUnder(o.code, m.code)).sort((a, b) => b.pct - a.pct)[0];
    if (owner) up.set(m.code, owner);
  }
  const under = (code) => members.filter((m) => up.get(m.code)?.code === code).map((m) => ({ m, owner: up.get(m.code), kids: under(m.code) }));
  return under();
}

// ---------- 지도
function mapOf(groups, firm) {
  const whole = groups.length > 1, sides = [[], []], rows = [0, 0];
  for (const g of [...groups].sort((a, b) => b.members.length - a.members.length)) {  // 양쪽 높이가 비슷하게 나눈다
    const i = whole && rows[0] <= rows[1] ? 0 : 1;
    sides[i].push(g); rows[i] += g.members.length + 1;
  }
  const company = (g) => ({ m, owner, kids }) => h("li", null,
    h("a", { class: "gm-co", href: `#${g.id}/${m.code}`, "data-code": m.code, "data-owner": owner?.code, "data-share": owner?.pct,
      "aria-current": m === firm ? "true" : null, title: ownedText(m) },
      owner ? h("span", { class: "gm-share", text: `${fmt(owner.pct, whole ? 1 : 2)}%` }) : null,
      h("b", { text: nameOf(m) }), h("span", { class: tone(m.change_pct), text: pct(m.change_pct) })),
    kids.length ? h("ul", null, kids.map(company(g))) : null);
  const branch = (g) => h("section", { class: "gm-branch", "data-g": GR.groups.indexOf(g) },
    h("a", { class: "gm-group", href: `#${g.id}`, text: groupName(g) }), h("ul", null, treeOf(g.members).map(company(g))));
  const side = (i) => h("div", { class: `gm-side ${i ? "right" : "left"}` }, groups.filter((g) => sides[i].includes(g)).map(branch));
  return h("div", { class: whole ? "gmap" : "gmap one" }, svgG("svg", { class: "gm-lines", "aria-hidden": "true" }),
    whole ? h("p", { class: "gm-root", text: t("한국 대기업 그룹", "Korean business groups") }) : null, whole ? side(0) : null, side(1));
}

function svgG(tag, attrs) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

// 선은 상자들의 실제 자리를 재서 그린다: 펼친 지도는 옆으로 뻗는 S자, 접은 지도(.fold)는 위 상자에서 내려와 꺾이는 선. 굵을수록 지분이 크다
function drawLines(map) {
  const fold = map.classList.contains("fold"), one = map.classList.contains("one"), box = map.getBoundingClientRect(), out = [];
  const spot = (el) => {
    const r = el.getBoundingClientRect(), l = r.left - box.left, top = r.top - box.top;
    return { l, r: l + r.width, x: l + r.width / 2, b: top + r.height, y: top + r.height / 2 };
  };
  const root = map.querySelector(".gm-root"), middle = root && spot(root);
  for (const side of map.querySelectorAll(".gm-side")) {
    const dir = side.classList.contains("left") ? -1 : 1, branches = [...side.children];
    const near = (a) => (dir < 0 ? a.r : a.l), far = (a) => (dir < 0 ? a.l : a.r);  // 가운데 쪽 끝, 바깥쪽 끝
    const line = (g, width, a, to, { from, curve, gap = 0 }) => {
      const x0 = from ?? (fold ? near(a) + dir * (one ? 8 : 4) : far(a)), x1 = near(to) - dir * gap;
      const bend = dir * Math.min(curve, Math.abs(x1 - x0)), y = to.y;
      out.push(svgG("path", { "data-g": g, "stroke-width": width, d: fold
        ? `M${x0} ${a.b - 3}V${y - Math.abs(bend)}Q${x0} ${y} ${x0 + bend} ${y}H${x1}`
        : `M${x0} ${a.y}C${x0 + bend * 0.6} ${a.y} ${x0 + bend * 0.4} ${y} ${x0 + bend} ${y}H${x1}` }));
    };
    branches.forEach((branch, i) => {
      const g = branch.dataset.g, pill = branch.querySelector(".gm-group");
      // 접은 지도에서는 그룹 수만큼의 줄이 가운데로 나란히 내려와 차례로 갈라진다(위쪽 그룹이 바깥 줄)
      if (root) line(g, fold ? 2.5 : 3, middle, spot(pill), fold ? { from: middle.x + dir * ((branches.length - i) * 3 - 1.5), curve: 10 } : { curve: Infinity });
      for (const co of branch.querySelectorAll(".gm-co")) {
        const above = co.closest("li").parentElement.closest("li")?.querySelector(".gm-co") || pill;
        line(g, 1.5 + (co.dataset.share || 15) / (fold && !one ? 32 : 20), spot(above), spot(co), { curve: fold ? 10 : 24, gap: fold && !one ? 3 : 0 });
      }
    });
  }
  if (one) out.push(...otherStakes(map, spot, fold));
  map.querySelector(".gm-lines").replaceChildren(...out);
}
// 그룹 하나를 연 화면: 나무에 못 단 나머지 지분은 점선으로 잇는다(고른 회사의 것은 진하게)
function otherStakes(map, spot, fold) {
  const { group, firm } = route(), at = (code) => map.querySelector(`[data-code="${code}"]`);
  return group.members.flatMap((m) => m.owners.filter((o) => at(o.code) && at(m.code).dataset.owner !== o.code).map((o) => {
    const a = spot(at(o.code)), b = spot(at(m.code)), x = Math.max(a.r, b.r) + 12 + Math.abs(a.y - b.y) / 8;
    return svgG("path", { class: `side${m === firm || o.code === firm?.code ? " on" : ""}`, "data-g": GR.groups.indexOf(group), "stroke-width": 1.5 + o.pct / 20,
      d: fold ? `M${a.r} ${a.y}C${x} ${a.y} ${x} ${b.y} ${b.r} ${b.y}`
        : `M${a.x} ${a.y}Q${(a.x + b.x) / 2 + (a.y - b.y) * 0.3} ${(a.y + b.y) / 2 - (b.x - a.x) * 0.5} ${b.x} ${b.y}` });
  }));
}
// 옆으로 다 펼쳐서 들어가면 펼치고, 넘치면 접는다. 창 폭이나 글꼴 때문에 상자 크기가 바뀌면 다시 맞춘다
const sizes = new ResizeObserver(() => requestAnimationFrame(fitMap));
function fitMap() {
  const map = view.querySelector(".gmap");
  if (!map) return;
  map.classList.remove("fold");
  map.classList.toggle("fold", map.scrollWidth > map.clientWidth + 1);
  drawLines(map);
}

// ---------- 누르면 열리는 자세한 정보: 그룹은 계열사 목록, 회사는 주주와 가진 회사
const firmList = (g) => [h("div", { class: "ph" }, h("h2", { text: t(`상장 계열사 ${g.members.length}곳`, `${g.members.length} listed companies`) })),
  h("div", { class: "tbl gr" }, g.members.map((m) => h("a", { class: "tr", href: `#${g.id}/${m.code}` },
    h("span", { class: "nm col" }, h("b", { text: nameOf(m) }), h("small", { class: "own", text: ownedText(m) }),
      m.related != null ? h("small", { class: "own", text: relatedText(m) }) : null),
    cellG(`c ${tone(m.change_pct)}`, pct(m.change_pct)))))];
function firmCard(g, m) {
  const owned = g.members.flatMap((x) => x.owners.filter((o) => o.code === m.code).map((o) => ({ ...x, pct: o.pct }))).sort((a, b) => b.pct - a.pct);
  const stakes = (title, list, none) => h("div", { class: "gm-stakes" }, h("h3", { text: title }),
    list.length ? h("ul", null, list.map((x) => h("li", null, h("a", { href: `#${g.id}/${x.code}`, text: nameOf(x) }), h("b", { text: `${fmt(x.pct, 2)}%` }),
      h("i", { "aria-hidden": "true", style: `width:${Math.max(x.pct, 0.5)}%` })))) : h("p", { class: "muted small", text: none }));
  return h("div", { class: "gm-card", "data-g": GR.groups.indexOf(g) },
    h("div", { class: "gm-card-top" }, h("h2", { id: "grFirm", tabindex: "-1", text: nameOf(m) }),
      h("p", null, h("b", { text: wonG(m.price) }), " ", h("span", { class: tone(m.change_pct), text: pct(m.change_pct) }))),
    stakes(t("이 회사의 주주(그룹 안)", "Owned by (listed affiliates)"), m.owners, ownedText(m)),
    stakes(t("이 회사가 가진 계열사", "Owns (listed affiliates)"), owned, t("그룹 안 상장 계열사 지분이 없습니다.", "No stake in a listed affiliate.")),
    m.related != null ? h("p", { class: "muted small", text: relatedText(m) }) : null,
    link(stockUrl(m.code), { class: "text-btn" }, t("종목 화면 보기 →", "Open stock page →")));
}

function render() {
  const { group, firm } = route(), focused = document.activeElement?.closest("#grView a")?.getAttribute("href");
  here = location.hash;
  document.title = group ? t(`${groupName(group)} · 그룹 지도 · worker's terminal`, `${groupName(group)} · Korean business groups · Worker's Terminal`)
    : t("그룹 지도 · worker's terminal", "Korean Chaebol Ownership Map — Samsung, SK, Hyundai, LG · Worker's Terminal");
  $("#grTitle").textContent = group ? t(`${groupName(group)} 그룹`, `${groupName(group)} group`) : t("그룹 지도", "Korean business groups");
  $("#grAll").textContent = t("← 전체 지도", "← All groups");
  $("#grAll").hidden = !group;
  for (const el of document.querySelectorAll(".page > .back, #grIntro, #pfPanel")) el.hidden = !!group;
  const map = h("section", { class: "panel gm-panel" }, mapOf(group ? [group] : GR.groups, firm), h("p", { class: "pfoot", text: group
    ? t("선은 지분이고, 굵을수록 큽니다. 실선은 가장 많이 가진 계열사, 점선은 다른 계열사의 지분입니다.", "Lines are stakes: the thicker, the larger. Solid lines come from the affiliate that holds the most, dotted lines from the others.")
    : t("선이 굵을수록 지분이 큽니다. 색 숫자는 오늘 등락입니다. 지분은 각 회사 정기보고서의 최대주주 현황(DART)입니다.",
      "The thicker the line, the larger the stake. Colored numbers are today's change. Stakes come from each company's latest periodic report on DART (largest shareholder and related parties).") }));
  const info = group && h("section", { class: "panel gm-info" }, firm ? firmCard(group, firm) : firmList(group));
  view.replaceChildren(...(!group ? [map] : firm ? [info, map] : [map, info]));
  fitMap();
  sizes.disconnect();
  for (const el of [view, ...view.querySelectorAll(".gmap a")]) sizes.observe(el);
  if (focused) view.querySelector(`a[href="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  $("#pfT").textContent = t("우선주 괴리율", "Preferred-share discount");
  $("#pfTbl").replaceChildren(h("div", { class: "tr head" }, h("span"), h("span", { text: t("보통주", "Common") }), h("span", { text: t("우선주", "Preferred") }), h("span", { text: t("괴리율", "Discount") })),
    ...GR.prefs.map((p) => link(stockUrl(p.pref), { class: "tr" },
      h("span", { class: "nm col" }, h("b", { text: nameOf(p) }), h("small", { text: language !== "ko" ? `${p.pref} (preferred)` : p.pref_name })),
      cellG("v", wonG(p.common_price)), cellG("v", wonG(p.pref_price)), cellG("v", `${fmt(p.discount, 1)}%`))));
  $("#pfFoot").textContent = t("괴리율 = 1 − 우선주 값 ÷ 보통주 값. 우선주는 의결권이 없는 대신 배당을 조금 더 받는 주식으로, 보통 보통주보다 싸게 거래됩니다.",
    "Discount = 1 − preferred price ÷ common price. Preferred shares carry no voting rights (with a slightly higher dividend) and usually trade below common shares.");
  $("#grSrc").replaceChildren(`${t("출처")} `, link("https://dart.fss.or.kr", null, t("DART(최대주주 현황)", "DART (largest shareholders)")), " · ", link("https://m.stock.naver.com", null, t("네이버 증권")));
}
// 눌러서 들어가면 맨 위부터, 전체 지도로 돌아오면 보던 자리와 눌렀던 상자로
function moved() {
  if (!GR || location.hash === here) return;
  const before = here, inside = !!route().group;
  render();
  scrollTo({ top: inside ? 0 : mapTop, behavior: "instant" });
  (inside ? $("#grFirm") || $("#grTitle") : view.querySelector(`a[href="${CSS.escape(before)}"]`))?.focus({ preventScroll: true });
}
let retryTimer = null, fails = 0;
async function load() {
  clearTimeout(retryTimer);
  try {
    const r = await getJSON(`${API}api/groups`, { cache: "no-store" });
    if (r.ok) { GR = r.data; fails = 0; render(); $("#stamp").textContent = stampText(GR.at) ? `${t("지분", "Stakes")} ${stampText(GR.at)}` : ""; return; }
  } catch (_) { /* 잠깐 끊김 */ }
  if (!GR) view.replaceChildren(h("p", { class: "muted small", text: t("데이터를 불러오지 못했습니다.") }));
  retryTimer = setTimeout(load, GR ? 15000 : retryIn(fails++));
}
mountIcons();
$("#grTitle").tabIndex = -1;  // 들어간 화면의 제목으로 초점을 옮긴다
view.addEventListener("click", () => { if (GR && !route().group) mapTop = scrollY; });
addEventListener("hashchange", moved);
document.addEventListener("pt:language", () => { if (GR) render(); });
load();
setInterval(() => { if (document.visibilityState === "visible") load(); }, 60000);
