"use strict";
// 내 종목 점검표(follow.html): 등록한 보유 종목마다 장 마감 뒤 점검(추세·모멘텀·펀더멘털·소식)과 전날 대비 바뀐 점.
// 서버 /api/community/follow(terminal/follow.py). 로그인은 커뮤니티 구글 로그인. 판단(사라·팔아라)은 하지 않고 사실만 보여 준다.
let FW = null, picked = null, polls = 0;
const L = (x) => (!x ? "" : language === "en" ? x.en || x.ko : x.ko);
const STATUS = {
  first: ["첫 점검", "First check"], same: ["그대로", "Unchanged"],
  changed: ["달라짐", "Changed"], check: ["확인 필요", "Worth a look"],
};
const SECTIONS = [["trend", "추세", "Trend"], ["momentum", "모멘텀", "Momentum"],
  ["fundamentals", "펀더멘털", "Fundamentals"], ["news", "소식", "News & filings"]];
const ERRORS = {
  invalid_code: ["종목 코드가 올바르지 않습니다.", "Invalid symbol."],
  stock_not_found: ["종목을 찾지 못했습니다.", "Stock not found."],
  already_following: ["이미 등록한 종목입니다.", "Already on your list."],
  too_many: ["종목은 30개까지 등록할 수 있습니다.", "You can follow up to 30 stocks."],
};
const chip = (status) => h("span", { class: `fw-chip ${status}`, text: t(...(STATUS[status] || STATUS.same)) });
const dayText = (ymd) => (ymd && ymd.length === 8 ? `${ymd.slice(0, 4)}-${ymd.slice(4, 6)}-${ymd.slice(6)}` : "");

async function send(method, path, body) {
  const r = await fetch(`${API}api/community/follow${path}`, {
    method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined, credentials: "same-origin",
  });
  let data = null;
  try { data = await r.json(); } catch (_) { /* 본문 없음 */ }
  return { ok: r.ok, status: r.status, data };
}

function sectionBox(item, key, ko, en) {
  const c = item.check;
  const sec = (c.sections || {})[key] || { status: "same", notes: [] };
  const facts = (c.facts || {})[key] || [];
  const kids = [h("div", { class: "fw-sec-h" }, h("b", { text: t(ko, en) }), chip(sec.status))];
  if (sec.notes.length) kids.push(h("ul", { class: "fw-notes" }, sec.notes.map((n) => h("li", { text: L(n) }))));
  if (key === "news") {
    const items = c.new_items || [];
    kids.push(items.length
      ? h("ul", { class: "fw-news" }, items.map((x) => h("li", null,
          link(x.url, null, x.kind === "filing" && x.label ? `[${language === "en" ? x.label_en : x.label}] ${x.title}` : x.title),
          h("small", { class: "muted", text: [x.source, stampText(x.at)].filter(Boolean).join(" · ") }))))
      : h("p", { class: "muted small", text: t("새 소식 없음", "No new items") }));
  } else if (facts.length) {
    kids.push(h("ul", { class: "fw-facts" }, facts.map((f) => h("li", { text: L(f) }))));
  } else {
    kids.push(h("p", { class: "muted small", text: t("자료 없음", "No data") }));
  }
  return h("div", { class: `fw-sec ${sec.status}` }, ...kids);
}

function thesisRow(item) {
  const box = h("div", { class: "fw-thesis" });
  const show = () => {
    const tc = item.thesis_check;
    box.replaceChildren(...[
      h("div", { class: "fw-thesis-line" },
        h("b", { text: t("산 이유", "Why I own it") }),
        h("span", { text: item.thesis || t("적지 않음", "Not set"), class: item.thesis ? "" : "muted" }),
        h("button", { type: "button", class: "text-btn", onclick: edit, text: item.thesis ? t("고치기", "Edit") : t("적기", "Add") })),
      item.thesis && tc ? h("p", { class: `fw-thesis-ai ${tc.related ? "hit" : ""}` },
        h("span", { class: "m-ai", text: "AI" }), " ",
        tc.related ? `${t("관련 소식 있음", "Related news")} — ${L(tc.note)}` : t("새 소식 가운데 산 이유와 직접 관련된 것은 없었습니다.", "None of the new items relate directly to this."),
        ...(tc.items || []).map((x) => [" ", link(x.url, { class: "fw-ref" }, "↗")])) : null].filter(Boolean));
  };
  const edit = () => {
    const input = h("input", { type: "text", maxlength: "120", value: item.thesis || "",
      placeholder: t("예: HBM 수요가 계속 늘 것", "e.g. HBM demand keeps growing") });
    const save = async () => {
      const r = await send("PUT", `/holdings/${encodeURIComponent(item.code)}`, { thesis: input.value });
      if (r.ok) { item.thesis = input.value.trim().replace(/\s+/g, " "); item.thesis_check = null; }
      show();
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") show(); });
    box.replaceChildren(h("div", { class: "fw-thesis-line" }, h("b", { text: t("산 이유", "Why I own it") }), input,
      h("button", { type: "button", class: "fw-btn sm", onclick: save, text: t("저장", "Save") }),
      h("button", { type: "button", class: "text-btn", onclick: show, text: t("취소", "Cancel") })));
    input.focus();
  };
  show();
  return box;
}

function card(item) {
  const c = item.check;
  const name = language === "en" && c?.name_en ? c.name_en : item.name;
  const href = stockUrl(item.code) || c?.url;
  let armed = false;
  const remove = h("button", { type: "button", class: "text-btn fw-remove", text: t("빼기", "Remove") });
  remove.addEventListener("click", async () => {
    if (!armed) { armed = true; remove.textContent = t("정말 뺄까요?", "Remove?"); setTimeout(() => { armed = false; remove.textContent = t("빼기", "Remove"); }, 4000); return; }
    const r = await send("DELETE", `/holdings/${encodeURIComponent(item.code)}`);
    if (r.ok) load();
  });
  const head = h("div", { class: "fw-head" },
    h("div", { class: "fw-name" }, href ? link(href, null, h("b", { text: name })) : h("b", { text: name }),
      h("small", { class: "muted", text: item.code.split(".")[0] }), c ? chip(c.status) : null,
      item.unread ? h("span", { class: "fw-new", text: t("새 변화", "New") }) : null),
    h("div", { class: "fw-meta" },
      c ? h("small", { class: "muted", text: c.prev_date
        ? t(`${dayText(c.date)} 점검 · ${dayText(c.prev_date)}와 비교`, `Checked ${dayText(c.date)} · vs ${dayText(c.prev_date)}`)
        : t(`${dayText(c.date)} 첫 점검 · 다음 거래일부터 비교`, `First check ${dayText(c.date)} · comparisons start next session`) }) : null,
      item.unread ? h("button", { type: "button", class: "text-btn", text: t("확인", "Mark read"), onclick: async () => {
        const r = await send("POST", "/seen", { code: item.code });
        if (r.ok) load();
      } }) : null,
      remove));
  if (!c) {
    return h("article", { class: "panel fw-card" }, head, thesisRow(item),
      h("p", { class: "muted small", text: t("첫 점검을 만드는 중입니다. 잠시 뒤 자동으로 나타납니다.", "Building the first check. It will appear shortly.") }));
  }
  return h("article", { class: `panel fw-card ${item.unread ? "unread" : ""}` }, head, thesisRow(item),
    h("div", { class: "fw-grid" }, SECTIONS.map(([k, ko, en]) => sectionBox(item, k, ko, en))),
    (c.errors || []).length ? h("p", { class: "muted small", text: t("일부 자료를 받지 못했습니다: ", "Some data was unavailable: ") + c.errors.join(", ") }) : null);
}

function signInPrompt() {
  $("#fwAddBox").hidden = true;
  $("#fwToolbar").hidden = true;
  $("#fwList").replaceChildren(h("section", { class: "panel fw-empty" },
    h("p", { text: t("내 종목 점검표는 로그인한 회원만 쓸 수 있습니다.", "Sign in to use your stock check-up.") }),
    h("a", { class: "fw-btn", href: "community.html", text: t("구글로 로그인하러 가기", "Sign in with Google") })));
}

function render() {
  document.title = t("내 종목 점검표 · worker's terminal", "My stock check-up · Worker's Terminal");
  $("#fwTitle").textContent = t("내 종목 점검표", "My stock check-up");
  $("#fwIntro").textContent = t("보유 종목을 등록하면 장 마감 뒤 매일 추세·모멘텀·펀더멘털·소식을 점검해, 전날과 달라진 것을 알려 드립니다.",
    "Add the stocks you hold. After each close we check trend, momentum, fundamentals and news, and flag what changed since the last session.");
  $("#fwAddT").textContent = t("종목 추가", "Add a stock");
  $("#fwQuery").placeholder = t("종목 검색 (한국·미국)", "Search Korean or US stocks");
  $("#fwThesis").placeholder = t("산 이유 한 줄 (선택)", "Why you own it, one line (optional)");
  $("#fwAddBtn").textContent = t("추가", "Add");
  $("#fwSeenAll").textContent = t("모두 읽음", "Mark all read");
  $("#fwNote").textContent = t("정보 제공용이며 투자 권유가 아닙니다. 점검표는 사실만 모아 보여 줄 뿐 사고팔 때를 알려 주지 않습니다.",
    "For information only, not investment advice. The check-up gathers facts; it does not tell you when to buy or sell.");
  if (!FW) return;
  $("#fwAddBox").hidden = false;
  $("#fwCount").textContent = `${FW.holdings.length}/${FW.max}`;
  $("#fwToolbar").hidden = !FW.unread;
  $("#fwUnread").textContent = t(`새 변화가 있는 종목 ${FW.unread}개`, `${FW.unread} stock(s) with new changes`);
  $("#fwList").replaceChildren(...(FW.holdings.length ? FW.holdings.map(card)
    : [h("p", { class: "muted small", text: t("아직 등록한 종목이 없습니다. 위에서 보유 종목을 찾아 추가하세요.", "No stocks yet. Search above to add one you hold.") })]));
}

async function load() {
  let r;
  try { r = await getJSON(`${API}api/community/follow`, { cache: "no-store", credentials: "same-origin" }); } catch (_) { r = { ok: false, status: 0 }; }
  if (r.status === 401) return signInPrompt();
  if (r.status === 404) {
    $("#fwList").replaceChildren(h("p", { class: "muted small", text: t("준비 중인 기능입니다.", "Coming soon.") }));
    return;
  }
  if (!r.ok) {
    if (!FW) $("#fwList").replaceChildren(h("p", { class: "muted small", text: t("데이터를 불러오지 못했습니다.") }));
    return;
  }
  FW = r.data;
  render();
  // 첫 점검을 기다리는 종목이 있으면 잠깐씩 다시 본다(최대 2분)
  if (FW.holdings.some((x) => !x.check) && polls++ < 15) setTimeout(load, 8000);
}

const pickedText = () => {
  $("#fwPicked").textContent = picked ? t(`선택: ${nameOf(picked)} (${picked.code})`, `Selected: ${nameOf(picked)} (${picked.code})`) : "";
  $("#fwAddBtn").disabled = !picked;
};
bindSearch($("#fwQuery"), $("#fwResults"), (it) => { if (it.kind !== "ind") { picked = it; pickedText(); } });
$("#fwAddBtn").addEventListener("click", async () => {
  if (!picked) return;
  $("#fwAddBtn").disabled = true;
  const r = await send("POST", "/holdings", { code: picked.code, thesis: $("#fwThesis").value });
  if (r.ok) {
    picked = null; $("#fwThesis").value = ""; polls = 0; pickedText(); load();
  } else {
    const msg = ERRORS[(r.data || {}).detail];
    $("#fwPicked").textContent = msg ? t(...msg) : t("추가하지 못했습니다.", "Could not add.");
    $("#fwAddBtn").disabled = false;
  }
});
$("#fwSeenAll").addEventListener("click", async () => { const r = await send("POST", "/seen", {}); if (r.ok) load(); });
document.addEventListener("pt:language", () => { render(); pickedText(); });
render();
load();
setInterval(() => { if (document.visibilityState === "visible") load(); }, 5 * 60000);
