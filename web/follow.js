"use strict";
// 내 종목 점검표(follow.html). 서버 /api/community/follow(terminal/follow.py), 로그인은 커뮤니티 구글 로그인.
// 첫 화면은 종목 로고 + 티커 아이콘만(바뀐 점이 있으면 카톡처럼 숫자 배지). 아이콘을 누르면 그 종목 점검표(#코드).
// 점검표의 네 칸은 접어 두고 바뀐 칸만 펼친다. 판단(사라·팔아라)은 하지 않고 사실만 보여 준다.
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
const ticker = (code) => code.split(".")[0];
const current = () => decodeURIComponent(location.hash.slice(1));

async function send(method, path, body) {
  const r = await fetch(`${API}api/community/follow${path}`, {
    method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined, credentials: "same-origin",
  });
  let data = null;
  try { data = await r.json(); } catch (_) { /* 본문 없음 */ }
  return { ok: r.ok, status: r.status, data };
}

// 종목 로고(네이버 증권, 한국·미국 같은 주소 규칙). 없으면 티커 글자 아이콘
function logo(code, size = "") {
  const box = h("span", { class: `fw-logo ${size}` });
  const fallback = () => {
    const tk = ticker(code);
    let hue = 0;
    for (const ch of tk) hue = (hue * 31 + ch.charCodeAt(0)) % 360;
    box.style.setProperty("--fw-hue", hue);
    box.classList.add("text");
    box.replaceChildren(h("span", { text: /^\d/.test(tk) ? tk.slice(0, 3) : tk.slice(0, 4) }));
  };
  const img = h("img", { src: `https://ssl.pstatic.net/imgstock/fn/real/logo/stock/Stock${encodeURIComponent(code)}.svg`,
    alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
  img.addEventListener("error", fallback, { once: true });
  box.append(img);
  return box;
}

// ---------------------------------------------------------------- 비중 조이스틱
// 위 = 펀더멘털, 오른쪽 = 모멘텀, 아래 = 추세, 왼쪽 = 소식. 가운데 = 넷 다 25%.
// 손잡이 위치 p에서 칸별 비중 ∝ exp(K · p·방향) — 끝까지 밀어도 반대쪽이 0이 되지는 않는다.
const DIRS = { fundamentals: [0, 1], momentum: [1, 0], trend: [0, -1], news: [-1, 0] };
const KEYS = ["trend", "momentum", "fundamentals", "news"];
const NAMES = Object.fromEntries(SECTIONS.map(([k, ko, en]) => [k, [ko, en]]));
const K = 1.6;

// 소수 비중을 정수 %로, 합은 정확히 100(나머지가 큰 칸부터 1씩)
function to100(exact) {
  const ks = Object.keys(exact);
  const out = Object.fromEntries(ks.map((k) => [k, Math.floor(exact[k])]));
  const left = 100 - ks.reduce((a, k) => a + out[k], 0);
  [...ks].sort((a, b) => (exact[b] - out[b]) - (exact[a] - out[a])).slice(0, left).forEach((k) => out[k]++);
  return out;
}

function weightsAt(x, y) {
  const raw = Object.fromEntries(KEYS.map((k) => [k, Math.exp(K * (x * DIRS[k][0] + y * DIRS[k][1]))]));
  const total = KEYS.reduce((a, k) => a + raw[k], 0);
  return to100(Object.fromEntries(KEYS.map((k) => [k, (raw[k] * 100) / total])));
}

// 한 칸을 숫자로 정하면 free 칸들이 지금 비율대로 남은 %를 나눠 갖는다(합은 늘 100).
// free에 없는 칸(앞서 직접 적은 칸)은 그대로 둔다. 적은 값이 남은 몫보다 크면 남은 몫까지만
function rebalance(w, key, value, free) {
  const fixed = KEYS.filter((k) => k !== key && !free.includes(k));
  const fixedSum = fixed.reduce((a, k) => a + w[k], 0);
  const v = Math.max(0, Math.min(100 - fixedSum, Math.round(Number(value) || 0)));
  const rest = 100 - fixedSum - v;
  const sum = free.reduce((a, k) => a + w[k], 0);
  const exact = {};
  for (const k of free) exact[k] = sum > 0 ? (w[k] * rest) / sum : rest / free.length;
  const out = { ...w, [key]: v };
  if (free.length) Object.assign(out, to100({ ...exact, _: 100 - rest }));
  delete out._;
  return out;
}

function pointOf(w) {
  const lg = (a, b) => Math.log(Math.max(w[a], 0.5) / Math.max(w[b], 0.5)) / (2 * K);
  let x = lg("momentum", "news"), y = lg("fundamentals", "trend");
  const r = Math.hypot(x, y);
  if (r > 1) { x /= r; y /= r; }
  return [x, y];
}

function weightsPanel() {
  const box = $("#fwWeights");
  let w = { ...FW.weights };
  const SUM_NOTE = () => t("숫자를 적으면 아직 안 적은 칸이 비율대로 맞춰져 합계는 늘 100%입니다.", "Typed numbers stay; the other areas rescale so the total stays 100%.");
  const sumNote = h("p", { class: "muted small fw-wsum", role: "status", text: SUM_NOTE() });
  let typed = []; // 숫자로 직접 적은 칸(나중에 다른 칸을 고쳐도 그대로)
  let [x, y] = pointOf(w);
  const knob = h("span", { class: "fw-knob" });
  const pad = h("div", { class: "fw-pad", tabindex: "0", role: "slider", "aria-label": t("칸별 비중 조이스틱", "Weight joystick") },
    h("span", { class: "fw-ring" }), h("span", { class: "fw-axis h" }), h("span", { class: "fw-axis v" }),
    knob);
  const dirLabel = (k, pos) => h("span", { class: `fw-dir ${pos}`, text: t(...NAMES[k]) });
  const bars = Object.fromEntries(KEYS.map((k) => [k, h("i")]));
  // 세부 조정: 칸마다 숫자 칸(%). 적고 나면(엔터·칸 이동) 나머지 칸이 비율대로 맞춰지고 손잡이도 따라간다
  const nums = Object.fromEntries(KEYS.map((k) => {
    const input = h("input", { type: "number", min: "0", max: "100", step: "1", inputmode: "numeric",
      "aria-label": `${t(...NAMES[k])} %` });
    input.addEventListener("change", () => {
      typed = [...typed.filter((o) => o !== k), k];
      let free = KEYS.filter((o) => !typed.includes(o));
      if (!free.length) { typed = [k]; free = KEYS.filter((o) => o !== k); } // 넷 다 적었으면 방금 칸만 고정
      const asked = Math.round(Number(input.value) || 0);
      w = rebalance(w, k, input.value, free);
      sumNote.textContent = asked > w[k]
        ? t(`직접 적은 다른 칸이 ${100 - w[k]}%라서 ${t(...NAMES[k])} 칸은 ${w[k]}%까지만 됩니다.`, `Other typed areas take ${100 - w[k]}%, so ${t(...NAMES[k])} is capped at ${w[k]}%.`)
        : SUM_NOTE();
      [x, y] = pointOf(w);
      paint(false);
    });
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") input.blur(); });
    input.addEventListener("focus", () => input.select());
    return [k, input];
  }));
  const paint = (fromKnob = true) => {
    knob.style.left = `${50 + x * 50}%`;
    knob.style.top = `${50 - y * 50}%`;
    if (fromKnob) { w = weightsAt(x, y); typed = []; }
    for (const k of KEYS) { bars[k].style.width = `${w[k]}%`; nums[k].value = w[k]; }
    pad.setAttribute("aria-valuetext", KEYS.map((k) => `${t(...NAMES[k])} ${w[k]}%`).join(", "));
  };
  const moveTo = (e) => {
    const r = pad.getBoundingClientRect();
    x = ((e.clientX - r.left) / r.width) * 2 - 1;
    y = 1 - ((e.clientY - r.top) / r.height) * 2;
    const d = Math.hypot(x, y);
    if (d > 1) { x /= d; y /= d; }
    if (d < 0.08) { x = 0; y = 0; } // 가운데 근처는 딱 고르게
    paint();
  };
  pad.addEventListener("pointerdown", (e) => { pad.setPointerCapture(e.pointerId); moveTo(e); });
  pad.addEventListener("pointermove", (e) => { if (pad.hasPointerCapture(e.pointerId)) moveTo(e); });
  pad.addEventListener("keydown", (e) => {
    const step = { ArrowUp: [0, 0.1], ArrowDown: [0, -0.1], ArrowLeft: [-0.1, 0], ArrowRight: [0.1, 0] }[e.key];
    if (!step) return;
    e.preventDefault();
    x += step[0]; y += step[1];
    const d = Math.hypot(x, y);
    if (d > 1) { x /= d; y /= d; }
    paint();
  });
  const save = h("button", { type: "button", class: "fw-btn", text: t("이대로 저장", "Save") });
  save.addEventListener("click", async () => {
    save.disabled = true;
    const r = await send("PUT", "/weights", w);
    save.disabled = false;
    if (r.ok) { box.hidden = true; load(); }
  });
  box.replaceChildren(
    h("div", { class: "ph" }, h("h2", { text: t("무엇을 더 중요하게 볼까요?", "What matters most to you?") }),
      FW.weights_set ? h("button", { type: "button", class: "text-btn", text: t("닫기", "Close"), onclick: () => { box.hidden = true; } }) : null),
    h("p", { class: "muted small", text: t("손잡이를 끌어 정하고, 숫자 칸에 직접 적어 세밀하게 고칠 수 있습니다. 비중이 큰 칸은 달라지기만 해도 알림이 뜹니다. '확인 필요'는 비중과 상관없이 늘 알립니다.",
      "Drag the knob, or type exact numbers. Heavier areas alert on any change; 'Worth a look' always alerts, whatever the weight.") }),
    h("div", { class: "fw-joy" },
      h("div", { class: "fw-padwrap" }, h("span", { class: "fw-zone co", text: t("↖ 회사 중심", "↖ Company") }), h("span", { class: "fw-zone ch", text: t("차트 중심 ↘", "Chart ↘") }),
        dirLabel("fundamentals", "d-up"), dirLabel("momentum", "d-right"), dirLabel("trend", "d-down"), dirLabel("news", "d-left"), pad),
      h("div", { class: "fw-wlist" },
        ...KEYS.map((k) => h("div", { class: "fw-wrow" }, h("span", { text: t(...NAMES[k]) }), h("span", { class: "fw-wbar" }, bars[k]),
          h("label", { class: "fw-wnum" }, nums[k], h("span", { text: "%" })))),
        sumNote,
        h("div", { class: "fw-wact" },
          h("button", { type: "button", class: "text-btn", text: t("고르게", "Even"), onclick: () => { x = 0; y = 0; paint(); } }), save))));
  paint(false);
  box.hidden = false;
}

// ---------------------------------------------------------------- 첫 화면: 아이콘 바둑판

function tile(item) {
  const label = item.changes ? t(`${item.name}, 새 변화 ${item.changes}개`, `${item.name}, ${item.changes} new changes`) : item.name;
  return h("button", { type: "button", class: "fw-tile", title: item.name, "aria-label": label,
    onclick: () => { location.hash = encodeURIComponent(item.code); } },
    h("span", { class: "fw-icon" }, logo(item.code),
      item.changes ? h("span", { class: "fw-badge", text: item.changes > 99 ? "99+" : String(item.changes) }) : null,
      !item.check ? h("span", { class: "fw-pending", title: t("첫 점검 중", "Checking") }) : null),
    h("span", { class: "fw-tk", text: ticker(item.code) }));
}

function addTile() {
  return h("button", { type: "button", class: "fw-tile add", "aria-label": t("종목 추가", "Add a stock"), onclick: openAdd },
    h("span", { class: "fw-icon" }, h("span", { class: "fw-logo plus" }, icon("plus"))),
    h("span", { class: "fw-tk", text: t("추가", "Add") }));
}

function openAdd() {
  $("#fwAddBox").hidden = false;
  $("#fwQuery").focus();
}

function renderHome() {
  $("#fwWeightsBtn").hidden = !FW.weights_set;
  if (!FW.weights_set && $("#fwWeights").hidden) weightsPanel();
  $("#fwTiles").replaceChildren(...FW.holdings.map(tile), ...(FW.holdings.length < FW.max ? [addTile()] : []));
}

// ---------------------------------------------------------------- 종목 점검표

function scoreBox(item) {
  const sc = item.score || 0;
  return h("div", { class: "fw-score" },
    h("span", { text: t("변화 크기", "Change score") }),
    h("span", { class: "fw-sbar" }, h("i", { style: `width:${sc}%`, class: sc >= FW.alert_min ? "on" : "" })),
    h("b", { text: `${sc}` }), h("small", { class: "muted", text: "/100" }));
}

function weightTable(item) {
  const c = item.check;
  const rows = [...KEYS].sort((a, b) => FW.weights[b] - FW.weights[a]).map((k) => {
    const sec = (c.sections || {})[k] || { status: "same", notes: [] };
    const now = sec.notes.length ? L(sec.notes[0]) : L((item.short || {})[k]) || "-";
    return h("tr", { class: sec.status },
      h("th", { scope: "row", text: t(...NAMES[k]) }),
      h("td", { class: "w" }, h("span", { text: `${FW.weights[k]}%` }), h("span", { class: "fw-wbar mini" }, h("i", { style: `width:${FW.weights[k]}%` }))),
      h("td", { class: "now", text: now }),
      h("td", { class: "st" }, chip(sec.status)));
  });
  return h("table", { class: "fw-table" },
    h("thead", null, h("tr", null, h("th", { text: t("항목", "Area") }), h("th", { text: t("비중", "Weight") }),
      h("th", { text: t("지금", "Now") }), h("th", { text: t("전날 대비", "Vs prev.") }))),
    h("tbody", null, rows));
}

function sectionBox(c, key, ko, en) {
  const sec = (c.sections || {})[key] || { status: "same", notes: [] };
  const facts = (c.facts || {})[key] || [];
  const items = key === "news" ? c.new_items || [] : [];
  const summary = sec.notes.length ? L(sec.notes[0]) + (sec.notes.length > 1 ? t(` 외 ${sec.notes.length - 1}개`, ` +${sec.notes.length - 1} more`) : "")
    : key === "news" ? (items.length ? t(`새 소식 ${items.length}건`, `${items.length} new items`) : t("새 소식 없음", "No new items"))
    : facts.length ? L(facts[0]) : t("자료 없음", "No data");
  const body = [];
  if (sec.notes.length > 1 || (sec.notes.length && key !== "news")) body.push(h("ul", { class: "fw-notes" }, sec.notes.map((n) => h("li", { text: L(n) }))));
  if (key === "news") {
    if (items.length) body.push(h("ul", { class: "fw-news" }, items.map((x) => h("li", null,
      link(x.url, null, x.kind === "filing" && x.label ? `[${language === "en" ? x.label_en : x.label}] ${x.title}` : x.title),
      h("small", { class: "muted", text: [x.source, stampText(x.at)].filter(Boolean).join(" · ") })))));
  } else if (facts.length) {
    body.push(h("ul", { class: "fw-facts" }, facts.map((f) => h("li", { text: L(f) }))));
  }
  return h("details", { class: `fw-sec ${sec.status}`, open: true },
    h("summary", null, h("span", { class: "fw-sec-t" }, h("b", { text: t(ko, en) }), chip(sec.status)),
      h("span", { class: "fw-sec-s", text: summary })),
    ...(body.length ? [h("div", { class: "fw-sec-b" }, ...body)] : []));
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

let showMore = false;
function detailBlock(item) {
  const c = item.check;
  const order = [...SECTIONS].sort((a, b) => FW.weights[b[0]] - FW.weights[a[0]]);  // 표와 같은 순서(비중 큰 칸부터)
  const secs = h("div", { class: "fw-secs", hidden: !showMore }, order.map(([k, ko, en]) => sectionBox(c, k, ko, en)));
  const more = h("button", { type: "button", class: "fw-more" });
  const paint = () => {
    secs.hidden = !showMore;
    more.replaceChildren(t(showMore ? "간단히 보기" : "자세히 보기", showMore ? "Show less" : "Show details"), icon(showMore ? "chevU" : "chevD"));
  };
  more.addEventListener("click", () => { showMore = !showMore; paint(); });
  paint();
  // 지난번에 읽은 뒤, 오늘 점검 전에 지나간 알림(예: 어제 '확인 필요'를 못 보고 오늘은 '그대로')
  const missed = (item.missed || []).filter((m) => m.notes.length);
  const missedBox = missed.length ? h("div", { class: "fw-missed" },
    h("b", { text: t("지난번에 본 뒤 지나간 변화", "Changes since you last looked") }),
    h("ul", null, missed.map((m) => h("li", null, h("span", { class: "muted", text: dayText(m.date) }), " ", m.notes.map(L).join(" · "))))) : null;
  return [missedBox, weightTable(item), scoreBox(item), more, secs].filter(Boolean);
}

function renderDetail(item) {
  const c = item.check;
  const name = language === "en" && c?.name_en ? c.name_en : item.name;
  let armed = false;
  const remove = h("button", { type: "button", class: "text-btn fw-remove", text: t("목록에서 빼기", "Remove from list") });
  remove.addEventListener("click", async () => {
    if (!armed) {
      armed = true; remove.textContent = t("한 번 더 누르면 뺍니다", "Tap again to remove");
      setTimeout(() => { armed = false; remove.textContent = t("목록에서 빼기", "Remove from list"); }, 4000);
      return;
    }
    const r = await send("DELETE", `/holdings/${encodeURIComponent(item.code)}`);
    if (r.ok) { location.hash = ""; load(); }
  });
  const href = stockUrl(item.code) || c?.url;
  $("#fwDetail").replaceChildren(...[
    h("button", { type: "button", class: "text-btn back", onclick: () => { location.hash = ""; } }, icon("chevL"), t("내 종목", "My stocks")),
    h("div", { class: "fw-dhead" }, logo(item.code, "lg"),
      h("div", { class: "fw-dname" },
        h("h1", null, href ? link(href, null, name) : name),
        h("p", { class: "muted small" }, h("span", { text: ticker(item.code) }), c ? " · " : "",
          c ? (c.prev_date ? t(`${dayText(c.date)} 점검 · ${dayText(c.prev_date)}와 비교`, `Checked ${dayText(c.date)} · vs ${dayText(c.prev_date)}`)
            : t(`${dayText(c.date)} 첫 점검 · 다음 거래일부터 비교`, `First check ${dayText(c.date)} · comparisons start next session`)) : "")),
      c ? chip(c.status) : null),
    thesisRow(item),
    ...(c ? detailBlock(item) : [h("p", { class: "muted small", text: t("첫 점검을 만드는 중입니다. 잠시 뒤 자동으로 나타납니다.", "Building the first check. It will appear shortly.") })]),
    c && (c.errors || []).length ? h("p", { class: "muted small", text: t("일부 자료를 받지 못했습니다: ", "Some data was unavailable: ") + c.errors.join(", ") }) : null,
    h("div", { class: "fw-dfoot" }, remove)].filter(Boolean));
  // 열어 본 종목은 읽은 것으로(배지를 지운다)
  if (item.unread) {
    item.unread = false; item.changes = 0;
    send("POST", "/seen", { code: item.code }).then(() => document.dispatchEvent(new Event("pt:follow-seen")));
  }
}

// ---------------------------------------------------------------- 화면 전환·불러오기

function route() {
  const code = current();
  const item = FW && FW.holdings.find((x) => x.code === code);
  $("#fwHome").hidden = !!item;
  $("#fwDetail").hidden = !item;
  if (item) { renderDetail(item); window.scrollTo(0, 0); } else if (FW) renderHome();
}

function signInPrompt() {
  $("#fwTiles").replaceChildren(h("section", { class: "panel fw-empty" },
    h("p", { text: t("내 종목 점검표는 로그인한 회원만 쓸 수 있습니다.", "Sign in to use your stock check-up.") }),
    h("a", { class: "fw-btn", href: "community.html", text: t("구글로 로그인하러 가기", "Sign in with Google") })));
}

function paintStatic() {
  document.title = t("내 종목 점검표 · worker's terminal", "My stock check-up · Worker's Terminal");
  $("#fwTitle").textContent = t("내 종목 점검표", "My stock check-up");
  $("#fwIntro").textContent = t("변화가 생기면 아이콘에 숫자가 뜹니다.", "A number appears on the icon when something changes.");
  $("#fwWeightsBtn").textContent = t("비중 조절", "Weights");
  $("#fwAddT").textContent = t("종목 추가", "Add a stock");
  $("#fwAddClose").textContent = t("닫기", "Close");
  $("#fwQuery").placeholder = t("종목 검색 (한국·미국)", "Search Korean or US stocks");
  $("#fwThesis").placeholder = t("산 이유 한 줄 (선택)", "Why you own it, one line (optional)");
  $("#fwAddBtn").textContent = t("추가", "Add");
  $("#fwNote").textContent = t("정보 제공용이며 투자 권유가 아닙니다. 점검표는 사실만 모아 보여 줄 뿐 사고팔 때를 알려 주지 않습니다.",
    "For information only, not investment advice. The check-up gathers facts; it does not tell you when to buy or sell.");
}

async function load() {
  let r;
  try { r = await getJSON(`${API}api/community/follow`, { cache: "no-store", credentials: "same-origin" }); } catch (_) { r = { ok: false, status: 0 }; }
  if (r.status === 401) return signInPrompt();
  if (r.status === 404) return $("#fwTiles").replaceChildren(h("p", { class: "muted small", text: t("준비 중인 기능입니다.", "Coming soon.") }));
  if (!r.ok) {
    if (!FW) $("#fwTiles").replaceChildren(h("p", { class: "muted small", text: t("데이터를 불러오지 못했습니다.") }));
    return;
  }
  FW = r.data;
  route();
  // 첫 점검을 기다리는 종목이 있으면 잠깐씩 다시 본다(최대 2분)
  if (FW.holdings.some((x) => !x.check) && polls++ < 15) setTimeout(load, 8000);
}

const pickedText = () => {
  $("#fwPicked").textContent = picked ? t(`선택: ${nameOf(picked)} (${ticker(picked.code)})`, `Selected: ${nameOf(picked)} (${ticker(picked.code)})`) : "";
  $("#fwAddBtn").disabled = !picked;
};
bindSearch($("#fwQuery"), $("#fwResults"), (it) => { if (it.kind !== "ind") { picked = it; pickedText(); } });
$("#fwWeightsBtn").addEventListener("click", () => { if ($("#fwWeights").hidden) weightsPanel(); else $("#fwWeights").hidden = true; });
$("#fwAddClose").addEventListener("click", () => { $("#fwAddBox").hidden = true; picked = null; pickedText(); });
$("#fwAddBtn").addEventListener("click", async () => {
  if (!picked) return;
  $("#fwAddBtn").disabled = true;
  const r = await send("POST", "/holdings", { code: picked.code, thesis: $("#fwThesis").value });
  if (r.ok) {
    picked = null; $("#fwThesis").value = ""; polls = 0; pickedText(); $("#fwAddBox").hidden = true; load();
  } else {
    const msg = ERRORS[(r.data || {}).detail];
    $("#fwPicked").textContent = msg ? t(...msg) : t("추가하지 못했습니다.", "Could not add.");
    $("#fwAddBtn").disabled = false;
  }
});
window.addEventListener("hashchange", route);
document.addEventListener("pt:language", () => { paintStatic(); pickedText(); route(); if (!$("#fwWeights").hidden) weightsPanel(); });
paintStatic();
load();
setInterval(() => { if (document.visibilityState === "visible" && !current()) load(); }, 5 * 60000);
