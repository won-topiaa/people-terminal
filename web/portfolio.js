"use strict";

// 포트폴리오(Simply Wall St 데모 포트폴리오 흐름): 데모 계좌 → '내 포트폴리오 만들기' → 종목 검색·추가 → 주식 수·평균가·매수일 →
// 같은 화면으로 내 포트폴리오. 내 거래 목록은 이 브라우저(localStorage)에만 두고 서버는 계산만 한다.
(() => {
  const KEY = "pt.portfolio";
  const MAX = 20, DAY = 86400000;
  const params = new URLSearchParams(location.search);
  const TINT = { SEC: "#1428a0", SKH: "#ea002c", HMC: "#002c5f", NAVER: "#03a94e", KB: "#8a6d00", AAPL: "#1d1d1f",
    NVDA: "#5f9600", MSFT: "#0078d4", GOOGL: "#4285f4", JPM: "#5a4636" };
  const PALETTE = ["#4f7cff", "#2fb3a3", "#e0a43a", "#9c6ade", "#e05d7b", "#4bb3e6", "#8bbf4a", "#d9783d", "#6f7fa3", "#c4a0e8",
    "#3e9c6e", "#b5525e", "#7a6cd6", "#d6b24a", "#5aa0c8", "#a3763c", "#5f6b7a", "#d47fb0", "#64b0a0", "#9aa83c"];
  const PERIODS = [["1M", 30], ["3M", 91], ["YTD", "ytd"], ["1Y", 365], ["2Y", 730], ["ALL", null]];
  let data = null, news = null, period = "ALL", mode = "stacked", hover = null, failed = "";

  const loadMine = () => {
    try {
      const v = JSON.parse(localStorage.getItem(KEY) || "null");
      return v && Array.isArray(v.lots) && v.lots.length ? v : null;
    } catch (_) { return null; }
  };
  const saveMine = (lots) => localStorage.setItem(KEY, JSON.stringify({ v: 1, lots, saved: new Date().toISOString() }));
  let mine = loadMine();
  const isMine = params.get("p") === "mine" && !!mine;
  const creating = params.get("view") === "new";

  // ---------- 숫자
  const money = (v, d = 0) => (v == null ? "-" : `${v < 0 ? "-" : ""}US$${fmt(Math.abs(v), d)}`);
  const abs1 = (v) => (v == null ? "-" : `${fmt(Math.abs(v), 1)}%`);
  const sp = (v) => (v == null ? "-" : `${v < 0 ? "-" : ""}${fmt(Math.abs(v), 1)}%`);
  const absMoney = (v) => (v == null ? "-" : `US$${fmt(Math.abs(v), Math.abs(v) < 1000 ? 2 : 0)}`);
  const arrow = (v) => (v > 0 ? "↗" : v < 0 ? "↘" : "→");
  const local = (x, v) => (x.currency === "KRW" ? `₩${fmt(v, 0)}` : `US$${fmt(v, 2)}`);
  const ticker = (x) => x.label || x.code.replace(/\.[A-Z]$/, "");
  const shares = (v) => (v == null ? "-" : v.toLocaleString(t("ko-KR", "en-US"), { maximumFractionDigits: 4 }));
  const colorOf = (x, i) => TINT[x.label] || PALETTE[i % PALETTE.length];
  const ago = (iso) => {
    const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
    if (!Number.isFinite(m)) return "";
    if (m < 60) return t(`${Math.max(m, 1)}분 전`, `${Math.max(m, 1)}m ago`);
    if (m < 1440) return t(`${Math.round(m / 60)}시간 전`, `${Math.round(m / 60)}h ago`);
    return new Date(iso).toLocaleDateString(t("ko-KR", "en-US"), { month: "short", day: "numeric", timeZone: "Asia/Seoul" });
  };
  // 한국 종목은 코드 대신 영문 이름 머리글자(Samsung Electronics → SE)를 로고 자리에 쓴다
  const mark = (x) => {
    if (x.label || x.nation !== "KOR" || !x.name_en) return ticker(x).slice(0, 5);
    const words = x.name_en.replace(/[^A-Za-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
    return (words.length > 1 ? words.slice(0, 3).map((w) => w[0]).join("") : words[0] || x.code).slice(0, 4).toUpperCase();
  };
  const badge = (x, i) => h("span", { class: "pf-logo", style: `background:${colorOf(x, i)}`, "aria-hidden": "true", text: mark(x) });

  // ---------- 탭
  const tabs = [...document.querySelectorAll(".ws-tabs [role=tab]")];
  function selectTab(tab, remember = true) {
    for (const x of tabs) {
      const on = x === tab;
      x.tabIndex = on ? 0 : -1;
      x.setAttribute("aria-selected", String(on));
      document.getElementById(x.getAttribute("aria-controls")).hidden = !on;
    }
    if (remember) history.replaceState(null, "", `${location.search}#${tab.getAttribute("aria-controls")}`);
    if (tab.id === "updatesTab") loadNews();
    if (tab.id === "holdingsTab") drawChart();
  }
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", (e) => {
      const next = { ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1 }[e.key];
      if (next === undefined) return;
      e.preventDefault(); selectTab(tabs[next]); tabs[next].focus();
    });
  });

  // ---------- 머리: 제목·전환·버튼
  function paintHead() {
    const name = isMine ? t("내 포트폴리오", "My portfolio") : t("데모 포트폴리오", "Demo portfolio");
    document.title = `${name} · worker's terminal`;
    $("#pfEmoji").textContent = isMine ? "💼" : "🍿";
    $("#pfTitle").textContent = name;
    $("#pfBanner").hidden = isMine || creating;
    const pick = $("#pfPick");
    pick.setAttribute("aria-label", t("다른 포트폴리오 보기", "Switch portfolio"));
    pick.replaceChildren(h("option", { value: "demo", text: t("데모 포트폴리오", "Demo portfolio") }),
      h("option", { value: "mine", text: mine ? t("내 포트폴리오", "My portfolio") : t("+ 내 포트폴리오 만들기", "+ Create my portfolio") }));
    pick.value = isMine ? "mine" : "demo";
    $("#pfAdd").href = "portfolio.html?view=new";
    $("#pfEdit").href = isMine ? "portfolio.html?view=new&step=2" : "portfolio.html?view=new";
    const stamp = data?.as_of ? stampText(data.as_of) : "";
    $("#pfStamp").textContent = isMine
      ? [mine && t(`이 브라우저에 저장한 거래 ${mine.lots.length}건`, `${mine.lots.length} saved ${mine.lots.length === 1 ? "transaction" : "transactions"} in this browser`), stamp && t(`${stamp} 시세`, `Prices as of ${stamp}`)].filter(Boolean).join(" · ")
      : [t("2025년 1월 2일에 한국·미국 대형주 10종목을 1만 달러어치씩 산 가상 계좌", "A virtual account that bought US$10k each of 10 Korean and US large caps on Jan 2, 2025"), stamp && t(`${stamp} 시세`, `prices as of ${stamp}`)].filter(Boolean).join(" · ");
  }
  $("#pfPick").addEventListener("change", (e) => {
    location.href = e.target.value === "mine" ? (mine ? "portfolio.html?p=mine" : "portfolio.html?view=new") : "portfolio.html";
  });

  // ---------- 보유 종목 탭: 요약 4칸
  function paintStats() {
    const d = data, n = d.holdings.length;
    const stat = (big, label, extra, cls) => h("div", { class: "pf-stat" }, h("strong", { text: big }),
      h("span", null, label, extra != null ? h("b", { class: cls, text: ` ${extra}` }) : null));
    $("#pfStats").replaceChildren(
      stat(money(d.value), t(`평가액 · ${n}종목`, `Total Value · ${n} ${n === 1 ? "holding" : "holdings"}`)),
      stat(money(d.day.change), t("1일 수익", "1D Returns"), d.day.change_pct == null ? null : sp(d.day.change_pct), tone(d.day.change)),
      stat(money(d.gain), t("총수익", "Total Returns"), sp(d.gain_pct), tone(d.gain)),
      stat(d.irr_pct == null ? "-" : `${fmt(d.irr_pct, 1)}%`, t("연환산(IRR)", "Annualised (IRR)")));
  }

  // ---------- 가치 추이 그래프(종목별로 쌓기 / 합계), 원가선, 기간
  function range() {
    const dates = data.history.dates, last = Date.parse(dates.at(-1));
    const p = PERIODS.find(([k]) => k === period)[1];
    const from = p == null ? -Infinity : p === "ytd" ? Date.parse(`${dates.at(-1).slice(0, 4)}-01-01`) : last - p * DAY;
    const i = Math.max(0, dates.findIndex((d) => Date.parse(d) >= from));
    return i >= dates.length - 1 ? Math.max(0, dates.length - 2) : i;
  }
  function niceStep(span) {
    const raw = span / 4, mag = 10 ** Math.floor(Math.log10(raw || 1));
    return [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || mag * 10;
  }
  const short = (v) => (Math.abs(v) >= 1e6 ? `US$${fmt(v / 1e6, 1)}m` : Math.abs(v) >= 1e3 ? `US$${fmt(v / 1e3, 1)}k` : `US$${fmt(v, 0)}`);
  function paintLegend(i) {
    const hd = data.history, at = i ?? hd.dates.length - 1;
    const day = i == null ? t("지금", "Now") : hd.dates[at];
    $("#pfLegend").replaceChildren(
      h("div", { class: "pf-key value" }, h("span", { text: t("평가액", "Portfolio value") }), h("b", { text: money(hd.value[at]) })),
      h("div", { class: "pf-key cost" }, h("span", { text: t("원가", "Cost basis") }), h("b", { text: money(hd.cost[at]) })),
      h("small", { class: "pf-day", text: day }));
  }
  function drawChart() {
    const box = $("#pfChart");
    if (!data || !box || box.offsetParent === null) return;
    const hd = data.history, from = range(), n = hd.dates.length - from;
    const W = Math.max(280, box.clientWidth), H = W < 600 ? 210 : 290, top = 20, bottom = 26, left = 4;
    const values = hd.value.slice(from), costs = hd.cost.slice(from), parts = hd.parts.slice(from);
    let lo = 0, hi = Math.max(...values, ...costs);
    if (mode === "combined") lo = Math.min(...values, ...costs);
    const step = niceStep(hi - lo || hi || 1);
    lo = mode === "combined" ? Math.max(0, Math.floor(lo / step) * step) : 0;
    hi = Math.ceil(hi / step) * step || step;
    const x = (i) => left + (n === 1 ? 0 : (i / (n - 1)) * (W - left - 2));
    const y = (v) => top + (1 - (v - lo) / (hi - lo)) * (H - top - bottom);
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    const mk = (name, attrs, parent = svg) => { const e = document.createElementNS(NS, name); for (const k in attrs) e.setAttribute(k, attrs[k]); parent.append(e); return e; };
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("width", W);
    svg.setAttribute("height", H);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", t(`평가액 추이: ${hd.dates[from]} ${money(values[0])} → 지금 ${money(values.at(-1))}, 원가 ${money(costs.at(-1))}`,
      `Value over time: ${money(values[0])} on ${hd.dates[from]} to ${money(values.at(-1))} now, cost basis ${money(costs.at(-1))}`));
    for (let v = lo; v <= hi + step / 2; v += step) mk("line", { x1: 0, x2: W, y1: y(v), y2: y(v), class: "pf-grid" });
    const ticks = Math.min(6, n);
    const spanDays = (Date.parse(hd.dates.at(-1)) - Date.parse(hd.dates[from])) / DAY;
    for (let k = 0; k < ticks; k++) {
      const i = Math.round((k / Math.max(1, ticks - 1)) * (n - 1));
      const d = new Date(`${hd.dates[from + i]}T00:00:00`);
      const label = spanDays > 200 ? d.toLocaleDateString(t("ko-KR", "en-US"), { year: "2-digit", month: "short" })
        : d.toLocaleDateString(t("ko-KR", "en-US"), { month: "short", day: "numeric" });
      mk("text", { x: Math.min(W - 4, Math.max(4, x(i))), y: H - 6, class: "pf-axis", "text-anchor": k === 0 ? "start" : k === ticks - 1 ? "end" : "middle" }).textContent = label;
    }
    const line = (arr) => arr.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    if (mode === "stacked") {
      let base = new Array(n).fill(0);
      data.holdings.forEach((holding, j) => {
        const topLine = base.map((b, i) => b + (parts[i][j] || 0));
        const pts = topLine.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).concat(base.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse());
        mk("polygon", { points: pts.join(" "), fill: PALETTE[j % PALETTE.length], class: "pf-layer" });
        base = topLine;
      });
    } else {
      mk("polygon", { points: `${x(0)},${y(lo)} ${line(values)} ${x(n - 1)},${y(lo)}`, class: "pf-area" });
    }
    mk("polyline", { points: line(values), class: "pf-line value" });
    mk("polyline", { points: line(costs), class: "pf-line cost" });
    for (let v = lo; v <= hi + step / 2; v += step) mk("text", { x: 2, y: y(v) - 4, class: "pf-axis" }).textContent = short(v);
    const guide = mk("line", { y1: top, y2: H - bottom, class: "pf-guide", visibility: "hidden" });
    const dot = mk("circle", { r: 4, class: "pf-dot", visibility: "hidden" });
    const pickAt = (e) => {
      const r = svg.getBoundingClientRect();
      const i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width * W - left) / (W - left - 2) * (n - 1))));
      for (const el of [guide, dot]) el.setAttribute("visibility", "visible");
      guide.setAttribute("x1", x(i)); guide.setAttribute("x2", x(i));
      dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(values[i]));
      hover = from + i;
      paintLegend(hover);
    };
    svg.addEventListener("pointermove", pickAt);
    svg.addEventListener("pointerdown", pickAt);
    svg.addEventListener("pointerleave", () => {
      for (const el of [guide, dot]) el.setAttribute("visibility", "hidden");
      hover = null; paintLegend(null);
    });
    box.replaceChildren(svg);
    paintLegend(null);
  }
  function paintControls() {
    const sel = $("#pfPeriod");
    sel.replaceChildren(...PERIODS.map(([k]) => h("option", { value: k, text: k === "ALL" ? t("전체", "All Time") : k })));
    sel.value = period;
    for (const b of $("#pfMode").querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
    $("#pfMode").setAttribute("aria-label", t("그래프 보기", "Chart view"));
  }
  $("#pfPeriod").addEventListener("change", (e) => { period = e.target.value; drawChart(); });
  $("#pfMode").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-mode]");
    if (!b) return;
    mode = b.dataset.mode; paintControls(); drawChart();
  });
  let resizeTimer = null;
  window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(drawChart, 120); });

  // ---------- 요약 카드
  function paintCards() {
    const d = data;
    const card = (title, v, pctV, note) => h("div", { class: "pf-card" }, h("span", { text: title }), h("strong", { text: money(v) }),
      h("b", { class: tone(v), text: sp(pctV) }), note ? h("small", { text: note }) : null);
    $("#pfCards").replaceChildren(
      card(t("미실현 수익", "Unrealized Returns"), d.gain, d.gain_pct),
      card(t("주가 효과", "Price Effect"), d.price_gain, d.price_gain / d.cost * 100, t("현지 통화 기준 주가 변동", "Share-price moves in local currency")),
      card(t("환율 효과", "Currency Impact"), d.fx_gain, d.fx_gain / d.cost * 100,
        d.fx ? t(`원/달러 지금 ${fmt(d.fx, 2)}원`, `USD/KRW now ${fmt(d.fx, 2)}`) : t("원화 종목 없음", "No KRW holdings")));
  }

  // ---------- 보유 종목 표
  function partSpark(j) {
    const from = range();
    return spark(data.history.parts.slice(from).map((p) => p[j]));
  }
  function latestFor(code) {
    return (news?.items || []).find((x) => x.codes.includes(code));
  }
  function nameCell(x, i) {
    const url = stockUrl(x.code);
    const label = h("span", null, h("b", { text: ticker(x) }), h("small", { text: nameOf(x) }));
    return h("td", null, h("div", { class: "pf-sym" }, badge(x, i), url ? h("a", { href: url }, label) : label));
  }
  function paintTable() {
    const d = data;
    $("#pfHoldCount").textContent = d.holdings.length;
    const head = [t("종목", "Symbol"), t("1일 수익 / 평가액", "1D Return / Total Value"), t("현재가 / 평균가", "Price / Avg cost"),
      t("비중", "Weight"), t("최근 소식", "Last Update"), t("기간 추이", "Trend")];
    $("#pfTable").replaceChildren(h("thead", null, h("tr", null, head.map((s) => h("th", { scope: "col", text: s })))),
      h("tbody", null, d.holdings.map((x, i) => {
        const latest = latestFor(x.code);
        return h("tr", null, nameCell(x, i),
          h("td", null, h("span", { class: tone(x.day_change), text: `${arrow(x.day_change)} ${absMoney(x.day_change)} | ${abs1(x.change_pct)}` }),
            h("small", null, money(x.value), " ", h("span", { class: tone(x.gain), text: `${arrow(x.gain)} ${abs1(x.gain_pct)}` }))),
          h("td", null, h("span", { text: local(x, x.price) }), h("small", { text: `${t("평균", "Avg")} ${local(x, x.avg_price)} · ${shares(x.shares)}${t("주", " sh")}` })),
          h("td", { text: `${fmt(x.weight_pct, 1)}%` }),
          h("td", { class: "pf-last" }, latest ? [h("span", { text: `${latest.kind === "filing" ? t("공시", "Filing") : t("뉴스", "News")} · ${ago(latest.at)}` }),
            link(latest.url, null, newsTitle(latest))] : h("small", { text: news ? "-" : "…" })),
          h("td", { class: "pf-trend" }, partSpark(i)));
      })));
  }

  // ---------- 수익률 탭
  function csv() {
    const rows = [["Ticker", "Name", "Shares", "Price", "Currency", "Value USD", "Cost USD", "Price gain USD", "Currency gain USD", "Total gain USD", "Total gain %", "IRR %"],
      ...data.holdings.map((x) => [x.code, x.name_en || x.name, x.shares, x.price, x.currency, x.value.toFixed(2), x.cost.toFixed(2),
        (x.gain - x.fx_gain).toFixed(2), x.fx_gain.toFixed(2), x.gain.toFixed(2), x.gain_pct.toFixed(2), x.irr_pct == null ? "" : x.irr_pct.toFixed(2)])];
    const text = rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
    const a = h("a", { href: URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/csv" })), download: `${isMine ? "my" : "demo"}-portfolio-returns.csv` });
    document.body.append(a); a.click(); a.remove();
  }
  function paintReturns() {
    const d = data, today = d.history.dates.at(-1);
    const items = [[t("주가", "Price"), d.price_gain], [t("환율", "Currency"), d.fx_gain], [t("배당", "Dividends"), null], [t("합계", "Total"), d.gain]];
    const max = Math.max(...items.map(([, v]) => Math.abs(v || 0)), 1);
    const sorted = [...d.holdings].sort((a, b) => b.gain - a.gain);
    // 종목이 적으면 위·아래 목록이 겹치지 않게 반씩 나눈다(1종목이면 아래 목록은 없음)
    const low = Math.min(3, Math.floor(sorted.length / 2)), high = Math.max(1, low);
    const who = (x) => h("li", null, badge(x, d.holdings.indexOf(x)), h("span", null, h("b", { text: ticker(x) }), h("small", { text: nameOf(x) })),
      h("span", { class: "pf-who-num" }, h("b", { class: tone(x.gain), text: money(x.gain) }), h("small", { text: sp(x.gain_pct) })));
    const num = (v, d0 = 2) => h("td", { class: `num ${tone(v)}`, text: fmt(v, d0) });
    const pctOf = (v) => h("td", { class: `num ${tone(v)}`, text: `${fmt(v / d.cost * 100, 1)}%` });
    $("#returns").replaceChildren(
      h("section", { class: "ws-card" }, h("small", { class: "ws-eyebrow", text: t("처음부터", "Since inception") }),
        h("h2", { text: `${d.start} → ${today}` }),
        h("h3", { text: t("수익 구성", "Returns Breakdown") }),
        h("ul", { class: "pf-bars" }, items.map(([label, v]) => h("li", null, h("span", { text: label }),
          h("i", null, h("em", { class: v == null ? "" : tone(v), style: `width:${v == null ? 0 : Math.max(1, Math.abs(v) / max * 100)}%` })),
          h("b", { class: v == null ? "muted" : tone(v), text: v == null ? t("미포함", "Not included") : money(v) }))))),
      h("section", { class: "ws-card" }, h("h3", { text: t("수익 기여", "Contributors to Returns") }),
        h("div", { class: "pf-who" }, h("div", null, h("small", { text: t("가장 많이 번 종목", "Highest contributors") }), h("ul", null, sorted.slice(0, high).map(who))),
          low ? h("div", null, h("small", { text: t("가장 적게 번 종목", "Lowest contributors") }), h("ul", null, sorted.slice(-low).reverse().map(who))) : null)),
      h("section", { class: "ws-card" }, h("div", { class: "ws-card-top" }, h("h3", { text: t("종목별 수익", "Detailed Returns") }),
        h("button", { type: "button", class: "text-btn", onclick: csv }, icon("download"), t("CSV 내려받기", "Download as CSV"))),
        h("div", { class: "ws-scroll" }, h("table", { class: "ws-table pf-returns" },
          h("thead", null, h("tr", null, [t("종목", "Ticker"), t("주식 수", "Shares"), t("현재가", "Price"), t("평가액", "Value"), t("원가", "Cost Basis"),
            t("주가 수익", "Price Gains"), t("환율 수익", "Currency Gains"), t("총수익", "Total Gains"), t("연환산(IRR)", "Annualized (IRR)")]
            .map((s, i) => h("th", { scope: "col", class: i ? "num" : null, text: i > 2 && i < 8 ? `${s} (USD)` : s })))),
          h("tbody", null, d.holdings.map((x, i) => h("tr", null, nameCell(x, i), h("td", { class: "num", text: shares(x.shares) }),
            h("td", { class: "num", text: local(x, x.price) }), h("td", { class: "num", text: fmt(x.value, 2) }), h("td", { class: "num", text: fmt(x.cost, 2) }),
            num(x.gain - x.fx_gain), num(x.fx_gain), num(x.gain), h("td", { class: `num ${tone(x.irr_pct)}`, text: x.irr_pct == null ? "-" : `${fmt(x.irr_pct, 1)}%` })))),
          h("tfoot", null, h("tr", null, h("th", { scope: "row", text: t("합계", "Total") }), h("td"), h("td"), h("td", { class: "num", text: fmt(d.value, 2) }),
            h("td", { class: "num", text: fmt(d.cost, 2) }), num(d.price_gain), num(d.fx_gain), num(d.gain),
            h("td", { class: `num ${tone(d.irr_pct)}`, text: d.irr_pct == null ? "-" : `${fmt(d.irr_pct, 1)}%` })),
            h("tr", { class: "pf-share" }, h("td"), h("td"), h("td"), h("td"), h("td"), pctOf(d.price_gain), pctOf(d.fx_gain), pctOf(d.gain), h("td")))))),
      h("section", { class: "ws-card" }, h("h3", { text: t("거래 내역", "Transactions") }),
        d.holdings.map((x, i) => h("details", { class: "pf-lot" }, h("summary", null, badge(x, i), h("b", { text: ticker(x) }), ` ${nameOf(x)} · ${t(`${x.lots.length}건`, `${x.lots.length} ${x.lots.length === 1 ? "transaction" : "transactions"}`)}`),
          h("div", { class: "ws-scroll" }, h("table", { class: "ws-table" }, h("thead", null, h("tr", null, [t("유형", "Type"), t("날짜", "Date"), t("주식 수", "Shares"), t("가격", "Price"), t("현금 흐름(USD)", "Cashflow (USD)")].map((s) => h("th", { scope: "col", text: s })))),
            h("tbody", null, x.lots.map((lot) => h("tr", null, h("td", { text: t("매수", "BUY") }), h("td", { text: lot.date }), h("td", { text: shares(lot.shares) }),
              h("td", { text: local(x, lot.price) }), h("td", { class: "down", text: `-${fmt(lot.cost, 2)}` }))))))))));
  }

  // ---------- 소식 탭(보유 종목 뉴스·공시). 영어 화면은 영어 기사(구글 뉴스 영어판)와 번역한 공시 제목
  let newsFilter = "all", newsLoading = false;
  const newsTitle = (x) => (language === "ko" ? x.title : x.kind === "filing" ? x.title_en || x.label_en || "DART filing" : x.title);
  async function loadNews(force = false) {
    if (!data || newsLoading || (news && !force)) return;
    newsLoading = true;
    const lang = dataLang();
    const url = `${API}api/portfolio/news?codes=${encodeURIComponent(data.holdings.map((x) => x.code).join(","))}&lang=${lang}`;
    try {
      const r = await getJSON(url, { cache: "no-store" }, 15000);
      news = r.ok ? { ...r.data, lang } : { items: [], error: true, lang };
      if (r.ok) keepJSON(url, news);
    } catch (_) { news = { items: [], error: true, lang }; }
    newsLoading = false;
    if (news.lang !== dataLang()) { news = null; loadNews(); return; }  // 받는 사이 언어를 바꿨으면 그 언어로 다시
    paintNews(); paintTable();
  }
  function paintNews() {
    const recent = (news?.items || []).filter((x) => Date.now() - Date.parse(x.at) < DAY).length;
    $("#pfNewsCount").hidden = !recent;
    $("#pfNewsCount").textContent = recent;
    if (!news) { $("#updates").replaceChildren(h("p", { class: "muted", text: t("불러오는 중…", "Loading…") })); return; }
    const byCode = Object.fromEntries(data.holdings.map((x, i) => [x.code, [x, i]]));
    const shown = news.items.filter((x) => newsFilter === "all" || x.kind === newsFilter);
    const chip = (key, ko, en) => h("button", { type: "button", class: "text-btn", "aria-pressed": String(newsFilter === key),
      onclick: () => { newsFilter = key; paintNews(); } }, t(ko, en));
    $("#updates").replaceChildren(...[
      h("div", { class: "pf-chips", role: "group", "aria-label": t("소식 종류", "Update type") }, chip("all", "전체", "All"), chip("news", "뉴스", "Live News"), chip("filing", "공시", "Filings")),
      news.error ? h("p", { class: "muted", text: t("소식을 불러오지 못했습니다. 잠시 뒤 다시 열어 주세요.", "Updates are unavailable. Try again shortly.") }) : null,
      !news.error && !shown.length ? h("p", { class: "muted", text: t("보유 종목의 최근 소식이 없습니다.", "No recent updates for these holdings.") }) : null,
      h("ul", { class: "pf-feed" }, shown.map((x) => {
        const who = x.codes.map((c) => byCode[c]).filter(Boolean);
        return h("li", { class: "ws-card" },
          h("div", { class: "pf-feed-top" }, who.map(([holding, i]) => badge(holding, i)),
            h("b", { text: who.map(([holding]) => nameOf(holding)).join(" · ") }),
            h("small", { text: [x.kind === "filing" ? t(x.label || "공시", x.label_en || "Filing") : t("뉴스", "Live News"), x.source, ago(x.at)].filter(Boolean).join(" · ") })),
          link(x.url, { class: "pf-feed-title" }, newsTitle(x)),
          (language !== "ko" ? x.summary_en : x.summary) ? h("p", { class: "muted small", text: language !== "ko" ? x.summary_en : x.summary }) : null);
      })),
      h("p", { class: "muted small", text: t("출처: 네이버 증권 종목 뉴스, DART 공시. 원문은 한국어입니다.",
        "Sources: Google News (English-language coverage) and DART filings (Korean originals; titles machine-translated).") })].filter(Boolean));
  }

  // ---------- 불러오기
  // 아래 메뉴로 다른 페이지에 갔다 돌아오면 이 탭에서 막 계산한 결과·소식부터 보여 주고(keptJSON), 새로 받아 다시 그린다
  async function load() {
    failed = "";
    const body = isMine ? JSON.stringify({ lots: mine.lots.map(({ code, shares: s, price, date }) => ({ code, shares: s, price, date })) }) : null;
    const key = isMine ? `pf-track:${body}` : "pf-demo-full";
    if (!data) {
      const kept = keptJSON(key);
      if (kept?.history?.dates?.length) {
        data = kept;
        const keptNews = keptJSON(`${API}api/portfolio/news?codes=${encodeURIComponent(data.holdings.map((x) => x.code).join(","))}&lang=${dataLang()}`);
        if (keptNews) news = keptNews;
        paint();
      }
    }
    try {
      const r = isMine
        ? await getJSON(`${API}api/portfolio/track`, { method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store", body }, 30000)
        : await getJSON(`${API}api/portfolio/demo?full=1`, { cache: "no-store" }, 30000);
      if (r.ok && r.data?.history?.dates?.length) {
        // 종목이 같으면 보이던 소식은 그대로 두고 뒤에서 새로 받는다(깜빡이지 않게)
        const codes = (d) => d.holdings.map((x) => x.code).join(",");
        if (!data || !news || codes(data) !== codes(r.data)) news = null;
        data = r.data; keepJSON(key, r.data);
      }
      else failed = r.status === 422 ? "missing" : r.status === 429 ? "busy" : "failed";
    } catch (_) { failed = "failed"; }
    paint();
    if (data) loadNews(true);
  }
  function paint() {
    paintHead();
    paintControls();
    const messages = {
      missing: [t("가격이나 환율 자료가 부족한 거래가 있습니다. 종목과 매수일을 확인해 주세요.", "Some transactions lack price or exchange-rate history. Check the holdings and purchase dates."), true],
      busy: [t("계산이 몰렸습니다. 잠시 뒤 새로고침해 주세요.", "The calculator is busy. Refresh shortly."), false],
      failed: [t("시세를 불러오지 못했습니다. 잠시 뒤 새로고침해 주세요.", "Prices are unavailable. Refresh shortly."), false],
    };
    const [msg, fixable] = messages[failed] || [data ? "" : t("불러오는 중…", "Loading…"), false];
    $("#pfStatus").replaceChildren(msg, fixable ? h("a", { href: "portfolio.html?view=new&step=2", text: t(" 거래 수정 →", " Edit transactions →") }) : "");
    for (const id of ["holdings", "returns", "updates"]) $(`#${id}`).classList.toggle("pf-empty", !data);
    document.dispatchEvent(new Event("pt:ask-context"));
    if (!data) return;
    paintStats(); paintCards(); paintTable(); paintReturns(); paintNews(); drawChart();
  }
  // Ask AI 예시 질문: 이 포트폴리오의 큰 종목(이름·티커·비중) 6개
  window.ptAskSamples = () => {
    if (!data?.holdings?.length || !data.value) return [];
    const top = [...data.holdings].sort((a, b) => b.value - a.value).slice(0, 6)
      .map((x) => `${nameOf(x)} (${ticker(x)}) ${fmt(x.value / data.value * 100, 0)}%`).join(", ");
    return [t(`이 포트폴리오(${top})에 이번 주 영향을 줄 이슈는?`, `What could move this portfolio this week? Holdings: ${top}`),
      t(`이 포트폴리오(${top})의 쏠림 위험과 분산 방법은?`, `How concentrated is this portfolio (${top}), and how could it diversify?`)];
  };

  // ---------- 내 포트폴리오 만들기·고치기(1: 종목 고르기, 2: 주식 수·평균가·매수일)
  let draft = (mine?.lots || []).map((x) => ({ ...x }));
  let step = creating && params.get("step") === "2" && draft.length ? 2 : 1;
  const todayKR = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
  const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
  const oldest = iso(Date.parse(todayKR) - 1094 * DAY);
  const prices = {};
  async function fetchPrices() {
    const codes = draft.map((x) => x.code).filter((c) => !(c in prices));
    for (let i = 0; i < codes.length; i += 10) {
      try {
        const r = await getJSON(`${API}api/quotes?codes=${encodeURIComponent(codes.slice(i, i + 10).join(","))}`);
        for (const q of r.ok ? r.data : []) if (q.price) prices[q.code] = q.price;
      } catch (_) { /* 자리표시만 비어 있다 */ }
    }
    if (step === 2) paintLots();
  }
  function validLot(x) {
    return Number(x.shares) > 0 && Number(x.price) > 0 && x.date >= oldest && x.date <= todayKR;
  }
  function paintNew() {
    $("#pfStep1").hidden = step !== 1;
    $("#pfStep2").hidden = step !== 2;
    $("#pfStep2Bar").classList.toggle("on", step === 2);
    $("#pfBack").setAttribute("aria-label", t("뒤로", "Back"));
    $("#pfSearch").placeholder = t("종목 이름 또는 티커 검색", "Search for a company or ticker");
    $("#pfPicked").replaceChildren(h("b", { text: t(`${draft.length}개 종목`, `${draft.length} ${draft.length === 1 ? "holding" : "holdings"}`) }),
      draft.length < MAX ? t(", 검색해 더 넣으세요", ", add more by searching") : t(" (최대)", " (maximum)"));
    $("#pfChosen").replaceChildren(...draft.map((x, i) => h("li", null, badge({ ...x, label: null }, i),
      h("span", null, h("b", { text: ticker(x) }), h("small", { text: nameOf(x) })),
      h("button", { type: "button", class: "icon-btn", "aria-label": `${t("빼기", "Remove")} ${nameOf(x)}`,
        onclick: () => { draft.splice(i, 1); paintNew(); } }, icon("x")))));
    $("#pfDelete").hidden = !mine;
    $("#pfNext").textContent = step === 1 ? t("계속", "Continue") : mine ? t("저장하고 보기", "Save and view") : t("포트폴리오 만들기", "Create portfolio");
    $("#pfNext").disabled = !draft.length || (step === 2 && !draft.every(validLot));
    if (step === 2) paintLots();
  }
  function paintLots() {
    const input = (x, key, attrs) => h("input", { ...attrs, value: x[key] ?? "", required: true,
      oninput: (e) => { x[key] = attrs.type === "date" ? e.target.value : e.target.value === "" ? "" : Number(e.target.value);
        $("#pfNext").disabled = !draft.every(validLot); } });
    $("#pfLots").replaceChildren(h("thead", null, h("tr", null, [t("종목", "Name"), t("주식 수", "No. of shares"), t("평균 매수가", "Avg price"), t("매수일", "Purchase date"), ""]
      .map((s) => h("th", { scope: "col", text: s })))),
      h("tbody", null, draft.map((x, i) => h("tr", null,
        h("td", null, h("div", { class: "pf-sym" }, badge({ ...x, label: null }, i), h("span", null, h("b", { text: ticker(x) }), h("small", { text: nameOf(x) })))),
        h("td", { "data-label": t("주식 수", "No. of shares") }, input(x, "shares", { type: "number", min: "0", step: "any", inputmode: "decimal", "aria-label": `${nameOf(x)} · ${t("주식 수", "shares")}` })),
        h("td", { "data-label": t("평균 매수가", "Avg price") }, h("label", { class: "pf-money" }, h("span", { text: x.nation === "KOR" ? "₩" : "US$" }),
          input(x, "price", { type: "number", min: "0", step: "any", inputmode: "decimal", placeholder: prices[x.code] ? fmt(prices[x.code], x.nation === "KOR" ? 0 : 2) : "",
            "aria-label": `${nameOf(x)} · ${t("평균 매수가", "average price")} (${x.nation === "KOR" ? "KRW" : "USD"})` }))),
        h("td", { "data-label": t("매수일", "Purchase date") }, input(x, "date", { type: "date", min: oldest, max: todayKR, "aria-label": `${nameOf(x)} · ${t("매수일", "purchase date")}` })),
        h("td", null, h("button", { type: "button", class: "icon-btn", "aria-label": `${t("빼기", "Remove")} ${nameOf(x)}`,
          onclick: () => { draft.splice(i, 1); paintNew(); } }, icon("x")))))));
  }
  function setStep(n) {
    step = n;
    history.replaceState(null, "", `portfolio.html?view=new${n === 2 ? "&step=2" : ""}`);
    $("#pfNewMsg").textContent = "";
    paintNew();
    if (n === 2) fetchPrices();
    ($(n === 1 ? "#pfSearch" : "#pfLots input") || $("#pfNext")).focus();
  }
  function startNew() {
    $("#pfView").hidden = true;
    $("#pfNew").hidden = false;
    document.title = `${t("내 포트폴리오 만들기", "Create my portfolio")} · worker's terminal`;
    bindSearch($("#pfSearch"), $("#pfMatches"), (stock) => {
      if (!stock.code || stock.kind === "ind") return;
      if (draft.some((x) => x.code === stock.code)) { $("#pfNewMsg").textContent = t("이미 넣은 종목입니다.", "Already in your portfolio."); return; }
      if (draft.length >= MAX) { $("#pfNewMsg").textContent = t(`종목은 ${MAX}개까지입니다.`, `Up to ${MAX} holdings.`); return; }
      draft.push({ code: stock.code, name: stock.name, name_en: stock.name_en, nation: stock.nation || (/^[0-9]/.test(stock.code) ? "KOR" : "USA"),
        shares: "", price: "", date: iso(Date.parse(todayKR) - 365 * DAY) });
      $("#pfNewMsg").textContent = "";
      paintNew();
    });
    $("#pfBack").addEventListener("click", () => {
      if (step === 2) setStep(1);
      else location.href = mine ? "portfolio.html?p=mine" : "portfolio.html";
    });
    $("#pfNext").addEventListener("click", () => {
      if (step === 1) { if (draft.length) setStep(2); return; }
      if (!draft.every(validLot)) { $("#pfNewMsg").textContent = t("주식 수·평균가를 양수로, 매수일을 최근 3년 안으로 넣어 주세요.", "Enter positive shares and prices and a purchase date within three years."); return; }
      saveMine(draft.map(({ code, name, name_en, nation, shares: s, price, date }) => ({ code, name, name_en, nation, shares: Number(s), price: Number(price), date })));
      location.href = "portfolio.html?p=mine";
    });
    $("#pfDelete").addEventListener("click", () => {
      if (!confirm(t("이 브라우저에 저장한 내 포트폴리오를 지울까요?", "Delete the portfolio saved in this browser?"))) return;
      localStorage.removeItem(KEY);
      location.href = "portfolio.html";
    });
    paintNew();
    if (step === 2) fetchPrices();
  }

  mountIcons();
  document.addEventListener("pt:language", () => {
    if (news && news.lang !== dataLang()) { news = null; loadNews(); }  // 소식은 언어마다 다른 기사
    if (creating) paintNew(); else paint();
  });
  if (creating) { startNew(); return; }
  if (params.get("p") === "mine" && !mine) history.replaceState(null, "", "portfolio.html");
  selectTab(tabs.find((x) => `#${x.getAttribute("aria-controls")}` === location.hash) || tabs[0], false);
  paint();
  load();
  setInterval(() => { if (document.visibilityState === "visible" && hover == null) load(); }, 5 * 60000);
})();
