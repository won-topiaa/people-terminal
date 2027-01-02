"use strict";

(() => {
  const form = $("#screenForm"), size = 30;
  $("#screenQuery").value = new URLSearchParams(location.search).get("q") || "";
  let directory, pbCount = 0, yieldCount = 0, flowCount = 0, failed = false, archived = false, page = 0;
  const normalize = s => String(s || "").normalize("NFKC").toLowerCase().replace(/\s+/g, "");
  const threshold = id => $(id).value === "" ? null : $(id).valueAsNumber;
  const moreIds = ["#screenMarket", "#screenCap", "#screenPb", "#screenYield", "#screenHold", "#screenFlow"];
  // 고른 조건은 주소에 남긴다(새로고침·공유해도 같은 결과). 주소 이름 → 칸
  const PARAMS = { market: "#screenMarket", cap: "#screenCap", pb: "#screenPb", yield: "#screenYield", hold: "#screenHold", flow: "#screenFlow", sort: "#screenSort" };
  {
    const q = new URLSearchParams(location.search);
    for (const [k, id] of Object.entries(PARAMS)) {
      const v = q.get(k), el = $(id);
      if (v == null) continue;
      if (el.tagName === "SELECT") { if ([...el.options].some((o) => o.value === v)) el.value = v; }
      else if (/^\d+(\.\d+)?$/.test(v)) el.value = v;
    }
    if (!q.has("sort") && $("#screenFlow").value) $("#screenSort").value = $("#screenFlow").value;
    if (moreIds.some((id) => $(id).value !== "")) form.classList.add("more-open");
  }
  function saveParams() {
    const u = new URL(location.href);
    const query = $("#screenQuery").value.trim();
    query ? u.searchParams.set("q", query) : u.searchParams.delete("q");
    for (const [k, id] of Object.entries(PARAMS)) {
      const v = $(id).value;
      v && !(k === "sort" && v === "cap") ? u.searchParams.set(k, v) : u.searchParams.delete(k);
    }
    if (u.href !== location.href) history.replaceState(history.state, "", u);
  }
  // 걸러 낸 뒤 정렬: 시총 큰 순(기본) · 외국인 5일 순매수 큰 순 · 순매도 큰 순. 수급 값이 없는 종목은 수급 정렬에서 맨 뒤
  const SORTS = {
    cap: (a, b) => (b.cap ?? -Infinity) - (a.cap ?? -Infinity),
    buy: (a, b) => (Number.isFinite(b.net5) ? b.net5 : -Infinity) - (Number.isFinite(a.net5) ? a.net5 : -Infinity),
    sell: (a, b) => (Number.isFinite(a.net5) ? a.net5 : Infinity) - (Number.isFinite(b.net5) ? b.net5 : Infinity),
  };
  const ccy = ccyToggle();
  $("#screenCcy").append(ccy);
  function paintMore() {
    const active = moreIds.filter(id => $(id).value !== "").length;
    $("#screenActive").textContent = active ? ` ${active}` : "";
    $("#screenMoreBtn").classList.toggle("on", active > 0);
  }
  function paint() {
    paintMore();
    document.title = `${t("종목 스크리너", "Stock screener")} · worker's terminal`;
    $("#screenMarket").options[0].textContent = t("전체", "All");
    [...$("#screenFlow").options].forEach((o, i) => { o.textContent = [t("전체", "All"), t("순매수", "Net buying"), t("순매도", "Net selling")][i]; });
    [...$("#screenSort").options].forEach((o, i) => { o.textContent = [t("시가총액"), t("외국인 순매수"), t("외국인 순매도")][i]; });
    $("#screenStatus").textContent = failed ? t("종목 목록을 불러오지 못했습니다.", "Could not load the stock directory.") :
      !directory ? t("불러오는 중") : [
        archived && t("저장된 자료", "Saved snapshot"),
        directory.directory ? t("코스피·코스닥 · 시총 순", "KOSPI & KOSDAQ · by market cap") : t("일부 대형주 자료만 제공", "Partial large-cap coverage"),
        `Naver Finance · ${stampText(directory.date) || "—"}`,
        t(`P/B 제공 ${fmt(pbCount, 0)}종목 · 배당률 제공 ${fmt(yieldCount, 0)}종목(무배당 제외) · 외국인 수급 ${fmt(flowCount, 0)}종목`,
          `P/B available for ${fmt(pbCount, 0)} stocks · yield for ${fmt(yieldCount, 0)} (dividend payers) · foreign flows for ${fmt(flowCount, 0)}`),
        stampText(directory.valuation_date)].filter(Boolean).join(" · ");
    $("#screenRetry").hidden = !failed;
    $("#screenResults").hidden = !directory;
    if (!directory) return;
    const query = normalize($("#screenQuery").value), market = $("#screenMarket").value;
    const cap = threshold("#screenCap"), pb = threshold("#screenPb"), div = threshold("#screenYield");
    const hold = threshold("#screenHold"), flow = $("#screenFlow").value;
    const rows = directory.rows.filter(r => (!market || r.market === market)
      && [r.code, r.name, r.name_en].some(s => normalize(s).includes(query))
      && (cap === null || (Number.isFinite(r.cap) && r.cap >= cap * 10))
      && (pb === null || (Number.isFinite(r.pbr) && r.pbr <= pb))
      && (div === null || (Number.isFinite(r.div) && r.div >= div))
      && (hold === null || (Number.isFinite(r.hold) && r.hold >= hold))
      && (!flow || (Number.isFinite(r.net5) && (flow === "buy" ? r.net5 > 0 : r.net5 < 0))));
    const sort = SORTS[$("#screenSort").value] ? $("#screenSort").value : "cap";
    rows.sort(SORTS[sort]);
    saveParams();
    const start = page * size, slice = rows.slice(start, start + size);
    $("#screenCount").textContent = !form.checkValidity() ? t("필터에는 0 이상의 숫자를 입력하세요.", "Enter a non-negative number for each threshold.") :
      !rows.length ? t("조건에 맞는 종목이 없습니다.", "No stocks match these filters.") :
      t(`${fmt(rows.length, 0)}종목 · ${start + 1}–${start + slice.length} · ${{ cap: "시가총액 큰 순", buy: "외국인 5일 순매수 큰 순", sell: "외국인 5일 순매도 큰 순" }[sort]}`,
        `${fmt(rows.length, 0)} matches · ${start + 1}–${start + slice.length} · ${{ cap: "largest market cap first", buy: "most 5-day foreign net buying first", sell: "most 5-day foreign net selling first" }[sort]}`);
    const shown = form.checkValidity() ? slice : [];
    $("#screenRows").replaceChildren(...shown.map(r => h("tr", null,
      h("td", null, link(archived ? r.url : stockUrl(r.code), null, nameOf(r)), h("small", {text: r.code})),
      h("td", {text: r.market}), h("td", null, r.cap == null ? "—" : moneyEl(r.cap, "eok")),
      h("td", {text: r.pbr == null ? "—" : `${fmt(r.pbr)}x`}), h("td", {text: r.div == null ? "—" : `${fmt(r.div)}%` }),
      h("td", {text: r.hold == null ? "—" : `${fmt(r.hold)}%`}),
      h("td", {class: tone(r.net5)}, r.net5 == null ? "—" : moneyEl(r.net5, "eok", {sign: true})))),
      ...(shown.length ? [] : [h("tr", {class: "screen-empty"}, h("td", {colspan: "7"},
        form.checkValidity() ? t("조건에 맞는 종목이 없습니다. 필터를 줄여 보세요.", "No stocks match these filters. Try loosening them.") : t("필터 값을 확인해 주세요.", "Check the filter values."),
        " ", h("button", {type: "reset", form: "screenForm", class: "text-btn", text: t("필터 초기화", "Clear filters")})))]));
    $("#screenPrev").disabled = !form.checkValidity() || page === 0;
    $("#screenNext").disabled = !form.checkValidity() || start + size >= rows.length;
    matches = form.checkValidity() ? rows : [];
    document.dispatchEvent(new Event("pt:ask-context"));
  }
  // Ask AI 예시 질문: 지금 건 조건과 걸린 종목(앞 8개 이름·코드). 질문은 800자 이내
  let matches = [];
  function filterText() {
    const parts = [], market = $("#screenMarket").value, flow = $("#screenFlow").value;
    const val = id => threshold(id);
    if ($("#screenQuery").value.trim()) parts.push(t(`검색어 '${$("#screenQuery").value.trim().slice(0, 30)}'`, `search "${$("#screenQuery").value.trim().slice(0, 30)}"`));
    if (market) parts.push(market);
    if (val("#screenCap") !== null) parts.push(t(`시총 ${val("#screenCap")}조 이상`, `market cap ≥ ₩${val("#screenCap")}tn`));
    if (val("#screenPb") !== null) parts.push(t(`PBR ${val("#screenPb")}배 이하`, `P/B ≤ ${val("#screenPb")}`));
    if (val("#screenYield") !== null) parts.push(t(`배당률 ${val("#screenYield")}% 이상`, `yield ≥ ${val("#screenYield")}%`));
    if (val("#screenHold") !== null) parts.push(t(`외국인 지분 ${val("#screenHold")}% 이상`, `foreign ownership ≥ ${val("#screenHold")}%`));
    if (flow) parts.push(flow === "buy" ? t("5일 외국인 순매수", "5-day foreign net buying") : t("5일 외국인 순매도", "5-day foreign net selling"));
    return parts.join(", ");
  }
  window.ptAskSamples = () => {
    if (!directory || !matches.length) return [];
    const names = matches.slice(0, 8).map(r => `${nameOf(r)} (${r.code})`).join(", ");
    const filters = filterText();
    const sample = filters
      ? t(`스크리너 조건(${filters})에 ${fmt(matches.length, 0)}종목이 걸렸어요. 상위 종목 ${names}의 공통 특징과 주의할 점은?`,
        `My screener filters (${filters}) match ${fmt(matches.length, 0)} ${matches.length === 1 ? "stock" : "stocks"}. What do the top names — ${names} — have in common, and what are the risks?`)
      : t(`시총 상위 ${names}의 최근 외국인 수급 흐름을 비교해 줘`, `Compare recent foreign investor flows for the largest caps: ${names}`);
    return [sample];
  };
  // 종목 목록: 가벼운 /api/screener(칸 이름 + 배열 행)를 받고, 이 브라우저에 저장한 직전 목록으로 먼저 그린다
  const SAVED = "pt.screener.v1";
  const unpack = d => ({...d, rows: d.rows.map(r => Object.fromEntries(d.fields.map((f, i) => [f, r[i]])))});
  function use(companies) {
    directory = companies;
    setFx(companies.fx?.value, companies.fx?.as_of, companies.fx_rates);  // 새 자료에 환율이 없으면 예전 환율로 바꾸지 않고 원화만
    pbCount = directory.rows.filter(row => Number.isFinite(row.pbr)).length;
    yieldCount = directory.rows.filter(row => Number.isFinite(row.div)).length;
    flowCount = directory.rows.filter(row => Number.isFinite(row.net5)).length;
  }
  try {
    const saved = JSON.parse(localStorage.getItem(SAVED) || "null");
    if (Array.isArray(saved?.fields) && Array.isArray(saved.rows) && saved.rows.length) use(unpack(saved));
  } catch (_) { /* 저장본 없음 */ }
  async function load() {
    failed = false; paint();
    try {
      const light = await getJSON(`${API}api/screener`);
      if (light.ok && Array.isArray(light.data?.fields) && Array.isArray(light.data.rows) && light.data.rows.length) {
        use(unpack(light.data));
        try { localStorage.setItem(SAVED, JSON.stringify(light.data)); } catch (_) { /* 저장 공간이 없으면 이번만 */ }
      } else {
        let r = await getJSON(`${API}api/research`);
        archived = !API && r.status === 404;
        if (archived) r = await getJSON("data/research.json");
        if (!r.ok || !Array.isArray(r.data?.companies?.rows) || !r.data.companies.rows.length) throw new Error(`Missing directory (${r.status})`);
        use(r.data.companies);
      }
    } catch (e) { console.warn("Screener:", e.message); failed = !directory; }
    paint();
  }
  form.addEventListener("submit", e => e.preventDefault());
  $("#screenMoreBtn").addEventListener("click", () => {
    const open = !form.classList.contains("more-open");
    form.classList.toggle("more-open", open);
    $("#screenMoreBtn").setAttribute("aria-expanded", String(open));
  });
  // 드롭다운은 브라우저에 따라 input 없이 change만 오기도 한다: 둘 다 받고 한 번만 다시 그린다
  let queued = false;
  const repaint = () => { page = 0; if (queued) return; queued = true; queueMicrotask(() => { queued = false; paint(); }); };
  form.addEventListener("input", repaint);
  form.addEventListener("change", (e) => {
    if (e.target.tagName !== "SELECT") return;  // 글자 칸은 input으로 이미 그렸다(포커스가 빠질 때 오는 change로 쪽 번호를 되돌리지 않게)
    if (e.target === $("#screenFlow")) $("#screenSort").value = $("#screenFlow").value || "cap";  // 수급 필터를 고르면 그 순서로
    repaint();
  });
  $("#screenFlow").addEventListener("input", () => { $("#screenSort").value = $("#screenFlow").value || "cap"; });
  form.addEventListener("reset", () => { page = 0; queueMicrotask(paint); });
  document.addEventListener("pt:ccy", paint);
  $("#screenPrev").addEventListener("click", () => { page--; paint(); });
  $("#screenNext").addEventListener("click", () => { page++; paint(); });
  $("#screenRetry").addEventListener("click", load);
  document.addEventListener("pt:language", paint);
  load();
})();
