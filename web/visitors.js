"use strict";
// 방문 통계(운영자만): /api/visits/stats(STATS_KEY Bearer)로 날마다 처음 연 기기 수를 받아
// 나라별 막대(쌓기)·선 그래프와 표로 그린다. 키는 주소 #key=…로 한 번 열면 이 브라우저(pt.statsKey)에 두고 주소에선 지운다.
(() => {
  const STORE = "pt.statsKey";
  const REFRESH = 5 * 60 * 1000;
  const RANGES = [[7, "7일", "7 days"], [30, "30일", "30 days"], [90, "90일", "90 days"], [0, "전체", "All"]];
  const KINDS = [["bar", "막대", "Bars"], ["line", "선", "Lines"]];
  const PALETTE = ["#2f80ed", "#1fa67a", "#e08a1e", "#8a63d2", "#e0507a", "#1aa9bc"];
  const OTHER = "_other", BEFORE = "_before", OTHER_COLOR = "#98a0ad";
  const SVG_NS = "http://www.w3.org/2000/svg";
  let stats = null, fetchedAt = null, range = 30, kind = "bar", picked = null, memKey = "", loading = false, chartWidth = 0;

  function storedKey() {
    try { return localStorage.getItem(STORE) || memKey; } catch (_) { return memKey; }
  }
  function keepKey(value) {
    memKey = value;
    try { if (value) localStorage.setItem(STORE, value); else localStorage.removeItem(STORE); } catch (_) { /* 이 창에서만 기억 */ }
  }
  const fromHash = location.hash.match(/(?:^#|&)key=([^&]+)/);
  if (fromHash) {
    try { keepKey(decodeURIComponent(fromHash[1])); } catch (_) { keepKey(fromHash[1]); }
    history.replaceState(null, "", location.pathname + location.search);  // 주소창·기록에 키를 남기지 않는다
  }

  let regions = null, regionsLang = "";
  function countryName(code) {
    if (code === OTHER) return t("기타 나라", "Other countries");
    if (code === BEFORE) return t("나라 기록 전", "Before country tracking");
    if (code === "XX") return t("알 수 없음", "Unknown");
    if (code === "T1") return "Tor";
    if (regionsLang !== language) {
      regionsLang = language;
      try { regions = new Intl.DisplayNames([language === "zh" ? "zh-Hans" : language], { type: "region" }); } catch (_) { regions = null; }
    }
    try { return (regions && regions.of(code)) || code; } catch (_) { return code; }
  }
  const flagOf = (code) => (/^[A-Z]{2}$/.test(code) && code !== "XX"
    ? String.fromCodePoint(...[...code].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65)) : "");
  const label = (code) => [flagOf(code), countryName(code)].filter(Boolean).join(" ");
  const people = (n) => t(`${fmt(n, 0)}명`, fmt(n, 0));
  const md = (iso) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;
  const dayText = (iso) => localDay(`${iso}T12:00:00+09:00`);
  const status = (text) => { $("#vsStatus").textContent = text; };
  const tracked = (d) => Object.values(d.countries).reduce((a, n) => a + n, 0);
  const untracked = (d) => Math.max(0, d.total - tracked(d));
  const visible = () => (range ? stats.days.slice(-range) : stats.days);

  // 기간 안에서 많은 나라 순으로 색을 준다. 6개 넘으면 5개 + 기타. 나라를 세기 전 방문은 '나라 기록 전'
  function seriesOf(days) {
    const sums = new Map();
    for (const d of days) for (const [code, n] of Object.entries(d.countries)) sums.set(code, (sums.get(code) || 0) + n);
    const ranked = [...sums].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const top = ranked.slice(0, ranked.length > PALETTE.length ? PALETTE.length - 1 : PALETTE.length).map(([code]) => code);
    const topSet = new Set(top), keys = [...top];
    if (ranked.length > top.length) keys.push(OTHER);
    if (days.some(untracked)) keys.push(BEFORE);
    const value = (d, k) => (k === BEFORE ? untracked(d)
      : k === OTHER ? Object.entries(d.countries).reduce((a, [code, n]) => a + (topSet.has(code) ? 0 : n), 0)
        : d.countries[k] || 0);
    const color = (k) => (k === OTHER ? OTHER_COLOR : k === BEFORE ? "currentColor" : PALETTE[top.indexOf(k)]);
    return { keys, ranked, topSet, value, color, total: (k) => days.reduce((a, d) => a + value(d, k), 0) };
  }

  function swatch(s, code) {
    if (code === BEFORE) return h("span", { class: "vs-sw vs-sw-before", "aria-hidden": "true" });
    const color = s.topSet.has(code) || code === OTHER ? s.color(code) : OTHER_COLOR;
    return h("span", { class: "vs-sw", style: `background:${color}`, "aria-hidden": "true" });
  }

  function renderCards() {
    const days = stats.days, today = days.at(-1), yesterday = days.at(-2);
    const last = (n) => days.slice(-n).reduce((a, d) => a + d.total, 0);
    const daily = (n) => fmt(last(n) / Math.min(n, days.length), 1);
    const countries = Object.keys(today.countries).length;
    const card = (title, value, note) => h("div", { class: "pf-card" }, h("span", { text: title }), h("strong", { text: value }),
      note ? h("small", { text: note }) : null);
    $("#vsCards").replaceChildren(
      card(t("오늘", "Today"), people(today.total),
        countries ? t(`${countries}개 나라`, `${countries} ${countries === 1 ? "country" : "countries"}`) : dayText(today.date)),
      card(t("어제", "Yesterday"), yesterday ? people(yesterday.total) : "-", yesterday ? dayText(yesterday.date) : null),
      card(t("최근 7일", "Last 7 days"), people(last(7)), t(`하루 평균 ${daily(7)}명`, `${daily(7)} a day`)),
      card(t("최근 30일", "Last 30 days"), people(last(30)), t(`하루 평균 ${daily(30)}명`, `${daily(30)} a day`)),
      card(t("누적", "All time"), people(stats.total), t(`${days[0].date}부터`, `Since ${days[0].date}`)));
  }

  function renderControls() {
    const group = (box, items, current, pick, ko, en) => {
      box.setAttribute("aria-label", t(ko, en));
      box.replaceChildren(...items.map(([value, k, e]) => h("button", {
        type: "button", "data-v": String(value), "aria-pressed": String(value === current), text: t(k, e),
        onclick: () => { pick(value); render(); box.querySelector(`[data-v="${value}"]`)?.focus(); }
      })));
    };
    group($("#vsRange"), RANGES, range, (v) => { range = v; }, "기간", "Period");
    group($("#vsKind"), KINDS, kind, (v) => { kind = v; }, "그래프 모양", "Chart type");
  }

  function svgEl(tag, attrs, ...kids) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) node.setAttribute(k, v);
    node.append(...kids);
    return node;
  }
  function niceStep(raw) {
    const p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
  }

  function showDetail(d, s) {
    const parts = Object.entries(d.countries).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    if (untracked(d)) parts.push([BEFORE, untracked(d)]);
    const shown = parts.slice(0, 8), rest = parts.length - shown.length;
    $("#vsDetail").replaceChildren(h("b", { text: dayText(d.date) }), " · ", t("전체 ", "Total "), h("b", { text: people(d.total) }),
      ...shown.flatMap(([code, n], i) => [i ? " · " : " — ", h("span", { class: "vs-part" }, swatch(s, code), `${label(code)} `, h("b", { text: fmt(n, 0) }))]),
      rest ? t(` 외 ${rest}개 나라`, ` and ${rest} more`) : "");
  }

  function drawChart(days, s) {
    const box = $("#vsChart");
    const W = Math.max(280, Math.floor(box.clientWidth || 640)), H = W < 560 ? 220 : 290;
    chartWidth = Math.floor(box.clientWidth);
    const pad = { l: 40, r: 12, t: 12, b: 26 }, pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
    const peak = Math.max(1, ...days.map((d) => d.total));
    const step = Math.max(1, niceStep(peak / 4)), yMax = Math.ceil(peak / step) * step;
    const y = (v) => pad.t + ph - (v / yMax) * ph;
    const band = pw / days.length, x = (i) => pad.l + band * (i + 0.5);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: "vs-svg", role: "img", tabindex: "0",
      "aria-label": t(`일별 방문자 ${kind === "bar" ? "막대" : "선"} 그래프(${days[0].date} – ${days.at(-1).date}). 왼쪽·오른쪽 방향키로 날짜를 고릅니다.`,
        `Daily visitors ${kind === "bar" ? "bar" : "line"} chart (${days[0].date} – ${days.at(-1).date}). Use the left and right arrow keys to pick a day.`) });
    const sel = svgEl("rect", { class: "vs-sel", x: pad.l, y: pad.t, width: band.toFixed(1), height: ph });
    svg.append(sel);
    for (let v = 0; v <= yMax; v += step) {
      svg.append(svgEl("line", { class: "vs-grid", x1: pad.l, x2: W - pad.r, y1: y(v).toFixed(1), y2: y(v).toFixed(1) }),
        svgEl("text", { class: "vs-ylab", x: pad.l - 8, y: (y(v) + 4).toFixed(1), "text-anchor": "end" }, fmt(v, 0)));
    }
    const every = Math.ceil(days.length / Math.max(1, Math.floor(pw / 48)));
    days.forEach((d, i) => {
      if ((days.length - 1 - i) % every === 0) svg.append(svgEl("text", { class: "vs-xlab", x: x(i).toFixed(1), y: H - 6, "text-anchor": "middle" }, md(d.date)));
    });
    const marks = svgEl("g", { class: "vs-marks" }), focus = svgEl("g");
    const lines = [];  // 선 그래프: [값 고르기, 색, 시작 칸]
    if (kind === "bar") {
      const bw = Math.max(2, Math.min(band * 0.7, 36));
      days.forEach((d, i) => {
        let acc = 0;
        for (const k of s.keys) {
          const v = s.value(d, k);
          if (!v) continue;
          marks.append(svgEl("rect", { x: (x(i) - bw / 2).toFixed(1), y: y(acc + v).toFixed(1), width: bw.toFixed(1),
            height: Math.max(1, y(acc) - y(acc + v)).toFixed(1), fill: s.color(k), "fill-opacity": k === BEFORE ? "0.35" : null }));
          acc += v;
        }
      });
    } else {
      const start = stats.since ? days.findIndex((d) => d.date >= stats.since) : -1;
      lines.push([(d) => d.total, null, 0]);  // 전체(굵은 선)
      if (start >= 0) for (const k of s.keys) if (k !== BEFORE) lines.push([(d) => s.value(d, k), s.color(k), start]);
      for (const [pick, color, from] of lines) {
        const pts = days.slice(from).map((d, j) => [x(from + j), y(pick(d))]);
        marks.append(svgEl("polyline", { class: color ? "vs-line" : "vs-total-line", stroke: color,
          points: pts.map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`).join(" ") }));
        if (pts.length <= 45) for (const [px, py] of pts) marks.append(svgEl("circle", { class: color ? null : "vs-total-dot", cx: px.toFixed(1), cy: py.toFixed(1), r: 2.2, fill: color }));
      }
    }
    const hits = svgEl("g");
    days.forEach((d, i) => {
      const hit = svgEl("rect", { class: "vs-hit", x: (pad.l + band * i).toFixed(1), y: pad.t, width: band.toFixed(1), height: ph + pad.b });
      hit.addEventListener("pointerenter", () => select(i));
      hit.addEventListener("click", () => select(i));
      hits.append(hit);
    });
    svg.append(marks, focus, hits);
    function select(i) {
      i = Math.max(0, Math.min(days.length - 1, i));
      picked = days[i].date;
      sel.setAttribute("x", (pad.l + band * i).toFixed(1));
      focus.replaceChildren(...lines.filter(([, , from]) => i >= from).map(([pick, color]) =>
        svgEl("circle", { class: color ? "vs-focus" : "vs-focus vs-total-dot", cx: x(i).toFixed(1), cy: y(pick(days[i])).toFixed(1), r: 4.5, fill: color })));
      showDetail(days[i], s);
    }
    svg.addEventListener("keydown", (e) => {
      const i = days.findIndex((d) => d.date === picked);
      const next = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: days.length - 1 }[e.key];
      if (next == null) return;
      e.preventDefault();
      select(next);
    });
    box.replaceChildren(svg);
    const at = days.findIndex((d) => d.date === picked);
    select(at >= 0 ? at : days.length - 1);
  }

  function renderLegend(days, s) {
    const items = kind === "line" ? [h("li", null, h("span", { class: "vs-sw vs-sw-total", "aria-hidden": "true" }), t("전체", "Total"),
      h("b", { text: fmt(days.reduce((a, d) => a + d.total, 0), 0) }))] : [];
    for (const k of s.keys) {
      if (kind === "line" && k === BEFORE) continue;
      items.push(h("li", null, swatch(s, k), label(k), h("b", { text: fmt(s.total(k), 0) })));
    }
    $("#vsLegend").replaceChildren(...items);
  }

  function renderTable(days, s) {
    const sum = days.reduce((a, d) => a + d.total, 0), before = days.reduce((a, d) => a + untracked(d), 0);
    const today = stats.days.at(-1);
    const share = (n) => (sum ? `${fmt((n / sum) * 100, 1)}%` : "-");
    $("#vsTableRange").textContent = `${days[0].date} – ${days.at(-1).date}`;
    if (!sum) {
      $("#vsTable").replaceChildren(h("p", { class: "muted", text: t("이 기간엔 방문 기록이 없습니다.", "No visits in this period.") }));
      return;
    }
    const head = [t("나라", "Country"), t("방문자", "Visitors"), t("비중", "Share"), t("오늘", "Today")];
    const row = (code, n, now, cls) => h("tr", { class: cls },
      h("td", null, h("span", { class: "vs-country" }, swatch(s, code), label(code))),
      h("td", { text: fmt(n, 0) }), h("td", { text: share(n) }), h("td", { text: now ? fmt(now, 0) : "-" }));
    $("#vsTable").replaceChildren(h("table", { class: "etf-t vs-table" },
      h("thead", null, h("tr", null, ...head.map((text) => h("th", { scope: "col", text })))),
      h("tbody", null, ...s.ranked.map(([code, n]) => row(code, n, today.countries[code] || 0)),
        before ? row(BEFORE, before, untracked(today), "vs-muted") : null)));
  }

  function renderNote() {
    const here = stats.viewer_country ? label(stats.viewer_country) : "";
    $("#vsNote").textContent = t(
      `방문자는 그날 사이트를 처음 연 기기 수입니다(같은 기기는 하루 한 번, 로봇·자동 브라우저 제외). 웹과 토스 앱에서 따로 열면 두 번 셉니다. 나라는 Cloudflare가 접속 IP로 판단한 것이라 VPN을 쓰면 다른 나라로 잡힐 수 있습니다. 날짜는 한국 시간입니다. ${stats.since ? `나라별 기록은 ${stats.since}부터이며, 그 전 방문은 '나라 기록 전'으로 보입니다.` : "나라별 기록은 다음 방문부터 쌓입니다."}${here ? ` 지금 접속한 곳: ${here}.` : ""}`,
      `A visitor is a device that opened the site that day (once a day per device; bots and automated browsers excluded). Opening the site on the web and in the Toss app counts twice. Country comes from Cloudflare's lookup of the visitor's IP address, so VPN users can appear under another country. Dates are in Korea time. ${stats.since ? `Country data starts on ${stats.since}; earlier visits appear as "Before country tracking".` : "Country data starts with the next visit."}${here ? ` You are viewing from: ${here}.` : ""}`);
  }

  function render() {
    document.title = `${t("방문 통계", "Visitor stats")} · worker's terminal`;
    if (!stats.days.length) {
      status(t("아직 방문 기록이 없습니다.", "No visits recorded yet."));
      return;
    }
    const days = visible(), s = seriesOf(days);
    renderCards();
    renderControls();
    drawChart(days, s);
    renderLegend(days, s);
    renderTable(days, s);
    renderNote();
    status(`${t("갱신", "Updated")} ${hm(fetchedAt.toISOString())}${t("", " KST")} · ${t("5분마다 새로 고칩니다", "refreshes every 5 minutes")}`);
  }

  function showForm(message) {
    $("#vsBody").hidden = true;
    $("#keyForm").hidden = false;
    status(message);
    $("#keyInput").focus();
  }

  async function load() {
    const key = storedKey();
    if (!key) {
      showForm("");
      return;
    }
    if (loading) return;
    loading = true;
    $("#vsRetry").hidden = true;
    if (!stats) status(t("불러오는 중", "Loading…"));
    try {
      const r = await getJSON(`${API}api/visits/stats`, { headers: { Authorization: `Bearer ${key}` }, cache: "no-store" }, 10000);
      if (r.status === 401) {
        keepKey("");
        stats = null;
        showForm(t("키가 맞지 않습니다. 다시 넣어 주세요.", "That key didn't work. Please enter it again."));
        return;
      }
      if (r.status === 503) {
        status(t("서버에 STATS_KEY가 없어 방문 통계가 꺼져 있습니다.", "Visitor stats are off: STATS_KEY isn't set on the server."));
        return;
      }
      if (!r.ok || !r.data || !Array.isArray(r.data.days)) throw new Error(`HTTP ${r.status}`);
      stats = r.data;
      fetchedAt = new Date();
      $("#keyForm").hidden = true;
      $("#vsBody").hidden = false;
      render();
    } catch (_) {
      status(t("방문 통계를 불러오지 못했습니다.", "Couldn't load the visitor stats."));
      $("#vsRetry").hidden = false;
    } finally {
      loading = false;
    }
  }

  $("#keyForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const value = $("#keyInput").value.trim();
    if (!value) return;
    keepKey(value);
    $("#keyInput").value = "";
    load();
  });
  $("#forgetKey").addEventListener("click", () => {
    keepKey("");
    stats = null;
    showForm(t("이 브라우저에서 키를 지웠습니다.", "The key was removed from this browser."));
  });
  $("#vsRetry").addEventListener("click", load);
  document.addEventListener("pt:language", () => { if (stats) render(); });
  new ResizeObserver(() => {
    if (stats && stats.days.length && Math.floor($("#vsChart").clientWidth) !== chartWidth) {
      const days = visible();
      drawChart(days, seriesOf(days));
    }
  }).observe($("#vsChart"));
  setInterval(() => { if (!document.hidden && stats) load(); }, REFRESH);
  load();
})();
