"use strict";

// 차트 패턴: 시장(한국·미국)과 모양을 고르면 그 모양에 가까운 종목을 봉 차트와 함께 보여 준다
// (자료는 /api/patterns?market=…, 시장마다 하루 한 번 바뀐다). 주소의 # 뒤: 모양(한국) · us/모양(미국).
// 휴대폰에서는 종목을 작은 칸(이름 + 약식 차트)으로 늘어놓고, 칸을 누르면 그 종목만 자세히 보인다(주소 뒤에 /종목코드가 붙는다)
(() => {
  const MARKETS = { kr: ["한국", "Korea"], us: ["미국", "US"] };
  const EXCHANGES = { KOSPI: ["코스피", "KOSPI"], KOSDAQ: ["코스닥", "KOSDAQ"],
    NASDAQ: ["나스닥", "NASDAQ"], NYSE: ["뉴욕", "NYSE"], AMEX: ["아멕스", "AMEX"] };
  // 묶음 → 모양. 순서는 서버(terminal/pattern_scan.py KEYS)와 같다
  const GROUPS = [
    ["추세선", "Trendlines", ["downtrend_break", "uptrend_break"]],
    ["봉우리·골짜기", "Peaks & troughs", ["head_shoulders", "inv_head_shoulders", "double_top", "double_bottom", "triple_top", "triple_bottom"]],
    ["두 선 사이", "Between two lines", ["triangle", "wedge", "rectangle", "flag"]],
    ["그 밖의 모양", "Other shapes", ["cup_handle", "stage2"]],
  ];
  // 모양마다: 이름(한·영) · 생김새 한 줄(한·영, 앞으로의 방향은 말하지 않는다) · 작은 그림(40×20 칸, [가격 선, 기준선 …])
  const PATTERNS = {
    downtrend_break: ["하락 추세선 돌파", "Downtrend line break",
      "점점 낮아지던 고점들을 이은 선(하락 추세선) 위에서 종가가 처음 마감한 모양입니다.",
      "Price has closed above a line drawn through falling highs (the downtrend line) for the first time.",
      ["M3,7 L7,12 L11,6.6 L16,13 L20,9 L25,16 L29,11.3 L33,14.5 L37,8", "M3,4 L37,13"]],
    uptrend_break: ["상승 추세선 이탈", "Uptrend line break",
      "점점 높아지던 저점들을 이은 선(상승 추세선) 아래에서 종가가 처음 마감한 모양입니다.",
      "Price has closed below a line drawn through rising lows (the uptrend line) for the first time.",
      ["M3,13 L7,8 L11,13.4 L16,7 L20,11 L25,4 L29,8.7 L33,5.5 L37,12", "M3,16 L37,7"]],
    head_shoulders: ["헤드 앤 숄더", "Head & shoulders",
      "봉우리 셋 중 가운데가 가장 높은 모양입니다. 머리와 두 어깨를 닮아 붙은 이름입니다.",
      "Three peaks with the middle one highest, named after a head between two shoulders.",
      ["M2,17 L8,9 L12,13 L20,3 L28,13 L32,9 L38,16", "M6,13 L34,13"]],
    inv_head_shoulders: ["역헤드 앤 숄더", "Inverse head & shoulders",
      "헤드 앤 숄더를 뒤집은 모양입니다. 골짜기 셋 중 가운데가 가장 깊습니다.",
      "A head & shoulders turned upside down: three troughs with the middle one deepest.",
      ["M2,3 L8,11 L12,7 L20,17 L28,7 L32,11 L38,4", "M6,7 L34,7"]],
    double_top: ["쌍봉", "Double top",
      "비슷한 높이에서 고점을 두 번 만든 모양입니다. 알파벳 M을 닮았습니다.",
      "Two highs at about the same level, like the letter M.",
      ["M2,17 L11,4 L20,12 L29,4 L38,17", "M8,12 L34,12"]],
    double_bottom: ["쌍바닥", "Double bottom",
      "비슷한 높이에서 저점을 두 번 만든 모양입니다. 알파벳 W를 닮았습니다.",
      "Two lows at about the same level, like the letter W.",
      ["M2,3 L11,16 L20,8 L29,16 L38,3", "M8,8 L34,8"]],
    triple_top: ["삼중천장", "Triple top",
      "비슷한 높이에서 고점을 세 번 만든 모양입니다.",
      "Three highs at about the same level.",
      ["M2,17 L8,4 L14,12 L20,4 L26,12 L32,4 L38,17", "M6,12 L34,12"]],
    triple_bottom: ["삼중바닥", "Triple bottom",
      "비슷한 높이에서 저점을 세 번 만든 모양입니다.",
      "Three lows at about the same level.",
      ["M2,3 L8,16 L14,8 L20,16 L26,8 L32,16 L38,3", "M6,8 L34,8"]],
    triangle: ["삼각수렴", "Triangle",
      "위아래 두 선이 한 점으로 모이며 오르내리는 폭이 좁아지는 모양입니다. 한쪽 선이 수평일 수도 있습니다.",
      "Two lines converge toward a point as the swings get narrower. One of the lines may be flat.",
      ["M2,3 L8,17 L14,5.2 L20,14.6 L26,7.4 L32,12.2 L38,9.8", "M2,3 L38,9.6", "M8,17 L38,11"]],
    wedge: ["쐐기형", "Wedge",
      "위아래 두 선이 같은 쪽으로 기울면서 폭이 좁아지는 모양입니다.",
      "Two lines slope the same way while the range between them narrows.",
      ["M2,2 L8,11 L14,5.9 L20,13.4 L26,9.7 L32,15.8 L38,13.8", "M2,2 L38,13.5", "M8,11 L38,17"]],
    rectangle: ["박스권", "Rectangle",
      "거의 수평인 두 선 사이를 여러 번 오간 모양입니다.",
      "Price has moved back and forth between two nearly flat lines.",
      ["M2,5 L8,15 L14,5 L20,15 L26,5 L32,15 L38,8", "M2,5 L38,5", "M2,15 L38,15"]],
    flag: ["깃발형·페넌트형", "Flag / pennant",
      "짧은 기간 크게 움직인 구간(깃대) 뒤에, 좁은 폭 안에서 쉬어 가는 구간(깃발)이 붙은 모양입니다.",
      "A short, sharp move (the pole) followed by a pause in a narrow range (the flag).",
      ["M2,18 L5,17 L13,3.5 L17,7.5 L21,5 L25,9 L29,6.5 L33,10.5 L37,8", "M13,3.5 L37,8", "M15,7.1 L37,11.25"]],
    cup_handle: ["컵 앤 핸들", "Cup & handle",
      "U자로 완만히 회복한 뒤, 살짝 눌려 쉬어 가는 모양입니다.",
      "A rounded U-shaped recovery (the cup) followed by a small dip (the handle).",
      ["M2,4 C9,21 23,21 30,4 L34,8.5 L38,5", "M2,4 L38,4"]],
    stage2: ["와인스타인 초기 2단계", "Weinstein early Stage 2",
      "오래 옆으로 움직이던 주가가 장기 이동평균선 위로 올라선 모양입니다.",
      "After a long sideways stretch, price has moved above its long-term moving average.",
      ["M2,14 L7,15.5 L12,13.6 L17,15.6 L22,13.8 L26,15 L30,10 L34,7.5 L38,3", "M2,14.8 L26,14.5 L38,11"]],
  };
  const KEYS = GROUPS.flatMap((g) => g[2]);
  // 겹쳐 그리는 선(서버가 준 한국어 이름) → [영어 이름, 색 자리(a 파랑 · b 호박 · n 글자색), 점선인가]
  // 색은 자리가 아니라 선의 역할을 따른다: 위쪽 선·기준선은 a, 아래쪽 선·이동평균은 b, 뼈대는 n
  const LINES = {
    "넥라인": ["Neckline", "a", true], "골격": ["Skeleton", "n", false],
    "저항선": ["Resistance", "a", false], "지지선": ["Support", "b", false],
    "컵 테두리": ["Cup rim", "a", true], "베이스 상단": ["Base top", "a", true],
    "150일선(≈30주선)": ["150-day MA (≈30-week)", "b", false],
    "박스 위쪽 선": ["Box top", "a", false], "박스 아래쪽 선": ["Box bottom", "b", false],
    "위 추세선": ["Upper line", "a", false], "아래 추세선": ["Lower line", "b", false],
    "하락 추세선": ["Downtrend line", "a", false], "상승 추세선": ["Uptrend line", "b", false],
    "깃발 위쪽 선": ["Flag top", "a", false], "깃발 아래쪽 선": ["Flag bottom", "b", false], "깃대": ["Pole", "n", false],
  };
  const VIEW = { flag: 90 };  // 깃발형은 최근 40봉 안팎의 짧은 모양이라 200봉 차트에선 오른쪽 끝에 눌려 안 보인다
  const NS = "http://www.w3.org/2000/svg";
  const sv = (tag, attrs, ...kids) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) el.setAttribute(k, v);
    el.append(...kids.flat(Infinity).filter((k) => k != null && k !== false));
    return el;
  };

  let market = "kr", picked = null, failed = false, timer = 0, tries = 0, seq = 0, drawn = "", aboutDrawn = "";
  const infos = { kr: null, us: null };   // 시장 → 서버가 준 요약(상태·모양별 종목 수)
  const gots = { kr: 0, us: 0 };          // 시장 → 그 요약을 받은 때
  const store = new Map();   // "시장/모양" → {at: 그 결과를 만든 시각, matches}
  const watchers = [];       // 차트 너비를 지켜보는 것들(카드를 다시 그릴 때 끊는다)
  const phone = matchMedia("(max-width: 640px)");   // 휴대폰 폭: 작은 칸으로 보여 준다
  let shown = null;          // 휴대폰에서 지금 자세히 보는 종목 코드(목록이면 null)
  let back = null;           // 칸을 눌러 들어올 때 적어 둔 자리 {list: "시장/모양", y: 목록에서 보던 높이}

  const nameOfPattern = (key) => t(PATTERNS[key][0], PATTERNS[key][1]);
  const lineName = (ko) => t(ko, (LINES[ko] || [ko])[0]);
  // 주소의 # 뒤를 읽는다: "" · "flag" · "kr" · "us" · "us/flag" · 모양 뒤에 "/종목코드"(휴대폰에서 자세히 볼 종목)
  const hashState = () => {
    let text = location.hash.slice(1);
    try { text = decodeURIComponent(text); } catch (_) { /* 깨진 주소(% 하나만 있는 등)는 적힌 그대로 읽는다 */ }
    const parts = text.split("/");
    const mk = Object.hasOwn(MARKETS, parts[0]) ? parts.shift() : "kr";   // 모르는 시장 이름이면 한국
    const key = KEYS.includes(parts[0]) ? parts[0] : null;
    return { market: mk, key, code: (key && parts[1]) || null };
  };
  const hashOf = (mk, key, code) => (mk === "kr" ? `#${key || "kr"}` : `#${mk}${key ? `/${key}` : ""}`)
    + (key && code ? `/${encodeURIComponent(code)}` : "");
  const firstWithMatches = () => KEYS.find((k) => (infos[market]?.counts?.[k] || 0) > 0) || KEYS[0];
  const dayText = (ymd) => (ymd ? shortDay(ymd, new Date().getFullYear()) : "");
  // 읽기 줄의 날짜는 늘 연도까지 쓴다: 해가 바뀌는 자리에서 글자 수가 달라져 줄이 바뀌지 않게
  const dayFull = (ymd) => t(ymd, new Date(`${ymd}T00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }));
  // 값: 원은 정수(100 미만 소수 종목만 둘째 자리), 달러는 $와 센트까지
  const money = (v, us) => (us ? `$${fmt(v, 2)}` : fmt(v, Number.isInteger(v) || Math.abs(v) >= 100 ? 0 : 2));
  const stocks = (n) => t(`${n}종목`, `${n} ${n === 1 ? "stock" : "stocks"}`);
  // 지금 글이 어느 말로 나오는가. 중국어 번역표는 늦게 도착할 수 있고(그 전엔 영어로 나온다), 도착하면 언어 이벤트가 한 번 더 온다:
  // 그때 이미 그린 설명·카드도 다시 그리도록, 다시 그릴지 가르는 표시(mark)에 언어 대신 이것을 넣는다
  const words = () => `${language}/${t("정석 부합도", "Textbook fit")}`;

  function glyph(key, cls) {
    const [priceLine, ...guides] = PATTERNS[key][4];
    return sv("svg", { class: cls, viewBox: "0 0 40 20", "aria-hidden": "true", focusable: "false" },
      guides.map((d) => sv("path", { class: "g-line", d })), sv("path", { class: "g-price", d: priceLine }));
  }

  // 최근 bars 봉만 남긴다. 창 밖에서 들어오는 선은 창 왼쪽 끝에서 잘라 그 자리의 값을 잇는다(서버 overlay_points 와 같은 방식)
  function windowed(m, bars) {
    const n = m.dates.length;
    if (!bars || n <= bars) return m;
    const cut = n - bars, overlays = [];
    for (const ov of m.overlays) {
      const pts = [];
      ov.points.forEach(([i, v], j) => {
        if (i >= cut) pts.push([i - cut, v]);
        else if (j + 1 < ov.points.length && ov.points[j + 1][0] > cut) {
          const [ni, nv] = ov.points[j + 1];
          pts.push([0, v + (nv - v) * (cut - i) / (ni - i)]);
        }
      });
      if (pts.length >= 2) overlays.push({ name: ov.name, points: pts });
    }
    return { ...m, dates: m.dates.slice(cut), o: m.o.slice(cut), h: m.h.slice(cut), l: m.l.slice(cut), c: m.c.slice(cut), overlays };
  }

  // 그 봉 자리에서 선의 값. 선이 그 자리를 지나지 않으면 null
  function lineAt(points, i) {
    for (let j = 0; j + 1 < points.length; j++) {
      const [a, va] = points[j], [b, vb] = points[j + 1];
      if (i >= a && i <= b) return b === a ? vb : va + (vb - va) * (i - a) / (b - a);
    }
    return null;
  }

  // 세로 범위: 봉의 고가·저가에, 선이 조금 벗어나면 같이 보이게 넓히되 멀리 벗어난 선 때문에 봉이 납작해지지 않게 위아래 1/4까지만
  function priceRange(v, lines) {
    const low = Math.min(...v.l), high = Math.max(...v.h), span = high - low || high * 0.02 || 1;
    let lo = low, hi = high;
    for (const ln of lines) for (const [, y] of ln.points) { lo = Math.min(lo, y); hi = Math.max(hi, y); }
    return { span, lo: Math.max(lo, low - span * 0.25) - span * 0.04, hi: Math.min(hi, high + span * 0.25) + span * 0.04 };
  }

  function niceTicks(lo, hi, count) {
    const raw = (hi - lo) / count, mag = 10 ** Math.floor(Math.log10(raw)), norm = raw / mag;
    const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag, out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.round(v / step) * step);
    return out;
  }
  // 가격 눈금: 만 원 미만은 그대로, 넘으면 한 축에 한 가지 단위로 줄여 쓴다(한국어 '만', 그 밖은 K·M). 정확한 값은 위 읽기 줄에.
  // 달러는 $를 붙여 그대로 쓴다
  function axisText(v, top, us) {
    if (us) return `$${fmt(v, Number.isInteger(v) ? 0 : 2)}`;
    if (top < 10000) return fmt(v, Number.isInteger(v) ? 0 : 2);
    if (language === "ko") return `${+(v / 1e4).toFixed(2)}만`;
    return top >= 1e6 ? `${+(v / 1e6).toFixed(2)}M` : `${+(v / 1e3).toFixed(1)}K`;
  }
  const monthText = (ymd) => {
    const m = Number(ymd.slice(5, 7));
    if (m === 1) return ymd.slice(0, 4);
    return t(`${m}월`, new Date(Date.UTC(2000, m - 1, 1)).toLocaleDateString("en-US", { month: "short", timeZone: "UTC" }));
  };

  const lineKey = (style) => sv("svg", { viewBox: "0 0 22 8", "aria-hidden": "true", focusable: "false" },
    sv("path", { class: `cp-line cp-${style[1]}${style[2] ? " cp-dash" : ""}`, d: "M1,4 L21,4" }));

  // 봉 차트 한 장: 위에 읽기 줄(날짜·시가·고가·저가·종가), 가운데 봉과 선, 아래 선 이름과 그 날 선의 값.
  // 마우스·손가락을 올리거나 좌우 화살표 키로 날짜를 옮기면 그 날 값으로 바뀐다.
  // 읽기 줄은 가장 긴 값이 들어갈 높이를 미리 잡아 둔다: 어느 날을 읽어도 차트가 밀리지 않는다
  function chart(m, key, us) {
    const v = windowed(m, VIEW[key]);
    const n = v.dates.length;
    const lines = v.overlays.map((ov) => ({ ...ov, style: LINES[ov.name] || [ov.name, "a", false] }));
    const day = h("time"), cells = ["o", "h", "l", "c"].map(() => h("b"));
    const read = h("p", { class: "cp-read" }, day,
      [t("시가", "Open"), t("고가", "High"), t("저가", "Low"), t("종가", "Close")].map((label, j) => h("span", null, h("i", { text: label }), " ", cells[j])));
    const values = lines.map((ln) => (ln.style[1] === "n" ? null : h("b")));   // 뼈대 선(골격·깃대)은 그 날 값을 읽는 선이 아니다
    const plot = h("div", { class: "cp-plot", tabindex: "0", role: "group",
      "aria-label": t(`${nameOf(m)} 일봉 ${n}개. 좌우 화살표 키로 날짜를 옮기면 그 날 값을 읽습니다.`,
        `${nameOf(m)}: ${n} daily bars. Use the left and right arrow keys to read each day.`) });
    let at = n - 1, width = 0, geo = null, hair = null;

    function show(i, live) {
      at = Math.max(0, Math.min(n - 1, i));
      read.setAttribute("aria-live", live ? "polite" : "off");
      day.dateTime = v.dates[at];
      day.textContent = dayFull(v.dates[at]);
      [v.o, v.h, v.l, v.c].forEach((series, j) => { cells[j].textContent = money(series[at], us); });
      lines.forEach((ln, j) => {
        if (!values[j]) return;
        const y = lineAt(ln.points, at);
        values[j].textContent = y == null ? "–" : money(y, us);
      });
      if (hair && geo) {
        const x = geo.x(at).toFixed(1);
        hair.setAttribute("x1", x);
        hair.setAttribute("x2", x);
      }
    }

    // 읽기 줄의 높이: 값마다 가장 긴 글자를 넣어 보고 그 높이를 잡아 둔다(너비가 바뀔 때마다 다시 잰다)
    function reserve() {
      const longest = (series) => series.reduce((a, x) => { const text = money(x, us); return text.length > a.length ? text : a; }, "");
      read.setAttribute("aria-live", "off");   // 재 보려고 잠깐 넣는 글은 읽어 주지 않는다(바로 뒤 show 가 제 값으로 되돌린다)
      read.style.minHeight = "";
      [v.o, v.h, v.l, v.c].forEach((series, j) => { cells[j].textContent = longest(series); });
      read.style.minHeight = `${Math.ceil(read.getBoundingClientRect().height)}px`;
    }

    function draw() {
      const w = Math.floor(plot.getBoundingClientRect().width);   // 소수점 너비를 올림하면 1px 넘친다
      if (!w || w === width) return;
      width = w;
      reserve();
      const H = Math.round(Math.max(190, Math.min(300, w * 0.5)));
      const padL = 4, padR = 50, padT = 8, padB = 20, pw = w - padL - padR, ph = H - padT - padB;
      const { span, lo, hi } = priceRange(v, lines);
      const step = pw / n;
      const x = (i) => padL + (i + 0.5) * step, y = (p) => padT + (hi - p) / (hi - lo) * ph;
      geo = { x, step, padL };
      const body = Math.max(1, Math.min(9, Math.floor(step * 0.7)));
      const parts = { up: ["", ""], down: ["", ""] };
      for (let i = 0; i < n; i++) {
        const side = parts[v.c[i] >= v.o[i] ? "up" : "down"], cx = x(i);
        const top = y(Math.max(v.o[i], v.c[i])), bottom = y(Math.min(v.o[i], v.c[i]));
        side[0] += `M${cx.toFixed(1)},${y(v.h[i]).toFixed(1)}V${y(v.l[i]).toFixed(1)}`;
        side[1] += `M${(cx - body / 2).toFixed(1)},${top.toFixed(1)}h${body}v${Math.max(1, bottom - top).toFixed(1)}h${-body}z`;
      }
      const ticks = niceTicks(lo + span * 0.02, hi - span * 0.02, H < 230 ? 3 : 4);
      const months = [];
      for (let i = 1, last = -99; i < n; i++) {
        if (v.dates[i].slice(0, 7) === v.dates[i - 1].slice(0, 7)) continue;
        const mx = padL + i * step;
        months.push(sv("line", { class: "cp-rule", x1: mx, x2: mx, y1: padT, y2: padT + ph }));
        if (mx - last >= 38 && mx <= padL + pw - 22) {
          months.push(sv("text", { class: "cp-axis", x: mx + 3, y: H - 6 }, monthText(v.dates[i])));
          last = mx;
        }
      }
      const clip = `cpClip${chart.count = (chart.count || 0) + 1}`;
      hair = sv("line", { class: "cp-hair", y1: padT, y2: padT + ph, hidden: plot.matches(":hover, :focus") ? null : "" });
      plot.replaceChildren(sv("svg", { width: w, height: H, viewBox: `0 0 ${w} ${H}`, "aria-hidden": "true", focusable: "false" },
        sv("clipPath", { id: clip }, sv("rect", { x: padL, y: padT, width: pw, height: ph })),
        ticks.map((p) => [sv("line", { class: "cp-rule", x1: padL, x2: padL + pw, y1: y(p).toFixed(1), y2: y(p).toFixed(1) }),
          sv("text", { class: "cp-axis", x: padL + pw + 6, y: (y(p) + 3.5).toFixed(1) }, axisText(p, hi, us))]),
        months,
        sv("g", { "shape-rendering": "crispEdges" },
          sv("path", { class: "cp-wick cp-up", d: parts.up[0] }), sv("path", { class: "cp-wick cp-down", d: parts.down[0] }),
          sv("path", { class: "cp-body cp-up", d: parts.up[1] }), sv("path", { class: "cp-body cp-down", d: parts.down[1] })),
        sv("g", { "clip-path": `url(#${clip})` }, lines.map((ln) => sv("polyline", {
          class: `cp-line cp-${ln.style[1]}${ln.style[2] ? " cp-dash" : ""}`,
          points: ln.points.map(([i, p]) => `${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ") }))),
        hair));
      show(at, false);
    }

    const pointAt = (e) => Math.floor((e.clientX - plot.getBoundingClientRect().left - geo.padL) / geo.step);
    plot.addEventListener("pointermove", (e) => { if (geo) { hair.removeAttribute("hidden"); show(pointAt(e), false); } });
    plot.addEventListener("pointerdown", (e) => { if (geo) { hair.removeAttribute("hidden"); show(pointAt(e), false); } });
    plot.addEventListener("pointerleave", () => { if (hair && document.activeElement !== plot) { hair.setAttribute("hidden", ""); show(n - 1, false); } });
    plot.addEventListener("focus", () => { if (hair) hair.removeAttribute("hidden"); });
    plot.addEventListener("blur", () => { if (hair) { hair.setAttribute("hidden", ""); show(n - 1, false); } });
    plot.addEventListener("keydown", (e) => {
      const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: n - 1 }[e.key];
      if (to == null) return;
      e.preventDefault();
      show(to, true);
    });
    const watch = new ResizeObserver(() => requestAnimationFrame(draw));
    watch.observe(plot);
    watchers.push(watch);
    show(at, false);
    return h("figure", { class: "cp-chart" }, read, plot,
      lines.length > 0 && h("figcaption", null, h("ul", { class: "cp-legend", "aria-label": t("차트에 그은 선", "Lines on the chart") },
        lines.map((ln, j) => h("li", null, lineKey(ln.style), h("span", { text: lineName(ln.name) }), values[j] && " ", values[j])))));
  }

  // 약식 차트: 종가를 이은 선 하나와, 그 모양을 이루는 선(봉 차트와 같은 색·점선). 눈금·값은 없다(자세한 것은 칸을 누르면 나온다)
  function mini(m, key) {
    const v = windowed(m, VIEW[key]), n = v.c.length, W = 120, H = 60, pad = 4;
    const { lo, hi } = priceRange(v, v.overlays);
    const at = (i, p) => `${(pad + (n > 1 ? i / (n - 1) : 0.5) * (W - 2 * pad)).toFixed(1)},${(pad + (hi - p) / (hi - lo) * (H - 2 * pad)).toFixed(1)}`;
    return sv("svg", { class: "cp-mini", viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true", focusable: "false" },
      sv("polyline", { class: "cp-mini-price", points: v.c.map((p, i) => at(i, p)).join(" ") }),
      v.overlays.map((ov) => {
        const style = LINES[ov.name] || [ov.name, "a", false];
        return sv("polyline", { class: `cp-line cp-${style[1]}${style[2] ? " cp-dash" : ""}`, points: ov.points.map(([i, p]) => at(i, p)).join(" ") });
      }));
  }

  // 휴대폰용 작은 칸: 이름과 약식 차트. 칸마다 크기가 같다. 누르면 그 종목만 자세히 보인다
  function tile(m, key) {
    return h("a", { class: "cp-tile", href: hashOf(market, key, m.code), "data-code": m.code }, h("b", { text: nameOf(m) }), mini(m, key));
  }

  function card(m, key, rank) {
    const us = market === "us";
    // 한국 종목은 이 사이트의 종목 화면으로, 미국 종목은 네이버 종목 화면(새 창)으로 잇는다(대시보드의 미국 종목과 같다)
    const url = us ? m.url : stockUrl(m.code), exchange = EXCHANGES[m.market] ? t(...EXCHANGES[m.market]) : m.market;
    const score = Math.max(0, Math.min(100, m.score));
    return h("article", { class: "ws-card cp-card" },
      h("header", { class: "cp-card-head" },
        h("div", { class: "cp-id" },
          h("h3", null, h("span", { class: "cp-rank", "aria-hidden": "true", text: String(rank) }), link(url, { class: "cp-name" }, nameOf(m))),
          h("small", { text: `${m.code} · ${exchange}` })),
        h("div", { class: "cp-score" },
          h("span", { text: t("정석 부합도", "Textbook fit") }), h("b", { text: fmt(score, 0) }),
          h("span", { class: "cp-meter", "aria-hidden": "true" }, h("i", { style: `width:${score.toFixed(0)}%` })))),
      h("p", { class: "cp-summary", lang: langOf(m.summary, m.summary_en), text: enOr(m.summary, m.summary_en) }),
      chart(m, key, us));
  }

  function statusText() {
    const info = infos[market], p = info.progress;
    const doing = !info.refreshing ? "" : p ? t(`새로 훑는 중 ${p.done}/${p.total}`, `Rescanning ${p.done}/${p.total}`) : t("새로 훑는 중", "Rescanning");
    if (!info.at) {
      if (info.status === "unavailable" && !info.refreshing) {
        return t("지금은 차트 모양을 찾지 못했습니다. 잠시 뒤 다시 해 봅니다.", "The scan could not run just now. It will try again shortly.");
      }
      return [t("처음 훑는 중입니다. 몇 분쯤 걸립니다.", "Running the first scan. This takes a few minutes."),
        p && `${p.done}/${p.total}`].filter(Boolean).join(" ");
    }
    return [
      t(`${dayText(info.day)} 종가 기준`, `As of the ${dayText(info.day)} close`),
      t(`${fmt(info.scanned, 0)}종목 확인`, `${fmt(info.scanned, 0)} stocks scanned`),
      stampText(info.at) && t(`${stampText(info.at)} 정리`, `Updated ${stampText(info.at)}`),
      info.status === "partial" && t("일부 종목을 받지 못함", "Some stocks unavailable"),
      info.status === "stale" && t("새 일봉을 아직 받지 못해 이전 결과입니다", "Showing the previous scan: new daily bars are not in yet"),
      doing,
    ].filter(Boolean).join(" · ");
  }

  // 시장 고르기: 고른 모양은 그대로 두고 시장만 바꾼다. 단추는 한 번만 만들고 글과 주소만 고친다(누른 단추에 초점이 남는다)
  function markets() {
    const nav = $("#cpMarket");
    nav.setAttribute("aria-label", t("시장 고르기", "Choose a market"));
    if (!nav.children.length) nav.replaceChildren(...Object.keys(MARKETS).map((mk) => h("a", { "data-market": mk })));
    for (const a of nav.children) {
      const mk = a.dataset.market;
      a.href = hashOf(mk, picked);
      a.textContent = t(...MARKETS[mk]);
      if (mk === market) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    }
  }

  function picker() {
    const nav = $("#cpPicker"), info = infos[market];
    const focused = document.activeElement?.closest?.("#cpPicker a")?.getAttribute("href");
    nav.setAttribute("aria-label", t("차트 모양 고르기", "Choose a chart pattern"));
    nav.replaceChildren(...GROUPS.map(([ko, en, keys]) => h("div", { class: "cp-group", role: "group", "aria-label": t(ko, en) },
      h("p", { class: "cp-group-t", "aria-hidden": "true", text: t(ko, en) }),
      h("div", { class: "cp-chips" }, keys.map((key) => {
        const n = info.counts?.[key] || 0;
        return h("a", { href: hashOf(market, key), class: n ? null : "none", "aria-current": key === picked ? "true" : null,
          "aria-label": `${nameOfPattern(key)}: ${stocks(n)}` },
          glyph(key, "cp-glyph"), h("span", { text: nameOfPattern(key) }), h("b", { text: String(n) }));
      })))));
    if (focused) nav.querySelector(`a[href="${focused}"]`)?.focus({ preventScroll: true });
  }

  function about() {
    const info = infos[market], n = info.counts?.[picked] || 0, top = info.top || 8;
    const mark = `${market}|${picked}|${words()}|${n}|${top}`;
    if (mark === aboutDrawn) return;   // 펼쳐 읽는 중인 글을 갱신 때마다 다시 그리지 않는다
    aboutDrawn = mark;
    $("#cpGlyph").replaceChildren(glyph(picked, "cp-glyph"));
    $("#cpTitle").replaceChildren(nameOfPattern(picked), h("small", { text: n > top
      ? t(`${n}종목 중 정석 부합도 상위 ${top}종목`, `Top ${top} of ${n} stocks by textbook fit`) : stocks(n) }));
    $("#cpPlain").textContent = t(PATTERNS[picked][2], PATTERNS[picked][3]);
    const guide = window.PT_PATTERN_GUIDE?.[picked], body = guide && (language === "ko" ? guide.ko : guide.en);
    $("#cpGuide").hidden = !body;
    // 긴 글은 한국어·영어판만 있다(중국어 화면은 영어판)
    $("#cpGuideBody").replaceChildren(...(body ? [
      ...body.paras.map((parts) => h("p", { lang: language === "zh" ? "en" : null }, parts.map((s, i) => (i % 2 ? h("b", { text: s }) : s)))),
      h("p", { class: "cp-src", lang: language === "zh" ? "en" : null, text: `${t("기준 출처", "Sources")}: ${body.src}` })] : []));
  }

  // 부드러운 스크롤(사이트 공통)을 거치지 않고 바로 옮긴다: 화면이 통째로 바뀌는 자리라서
  function jump(move) {
    const root = document.documentElement, old = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    move();
    root.style.scrollBehavior = old;
  }

  // PC: 카드 전부. 휴대폰: 작은 칸(이름 + 약식 차트)을 늘어놓고, 주소에 종목이 있으면 그 종목 카드 하나만
  function cards() {
    const info = infos[market], entry = store.get(`${market}/${picked}`), fresh = entry && entry.at === info.at;
    const small = phone.matches, code = hashState().code;
    const one = (small && fresh && code && entry.matches.find((m) => m.code === code)) || null;
    const mark = `${market}|${picked}|${info.at}|${words()}|${fresh ? entry.matches.length : failed ? "failed" : "wait"}|${small ? `tiles/${one ? one.code : ""}` : "cards"}`;
    if (mark === drawn) return;
    drawn = mark;
    while (watchers.length) watchers.pop().disconnect();
    const empty = $("#cpEmpty"), grid = $("#cpMatches"), was = shown;
    shown = one ? one.code : null;
    $(".cp-page").classList.toggle("cp-one", !!one);   // 자세히 볼 때는 그 종목과 돌아가기만 남긴다(patterns.css)
    grid.classList.toggle("cp-tiles", small && !one);
    grid.setAttribute("aria-label", t(`${nameOfPattern(picked)}에 가까운 종목`, `Stocks closest to: ${nameOfPattern(picked)}`));
    if (!fresh || !entry.matches.length) {
      grid.replaceChildren();
      empty.hidden = false;
      empty.textContent = !fresh ? (failed ? t("종목을 불러오지 못했습니다.", "Could not load the stocks.") : t("불러오는 중"))
        : t(`${dayText(info.day)} 종가 기준으로 이 모양에 맞는 종목이 없습니다. 조건이 엄격해서 없는 날이 많습니다.`,
          `No stock matches this pattern as of the ${dayText(info.day)} close. The rules are strict, so many days have none.`);
      return;
    }
    empty.hidden = true;
    if (one) {
      const list = h("a", { class: "cp-back", href: hashOf(market, picked) },
        h("span", { "aria-hidden": "true", text: "←" }), `${nameOfPattern(picked)} · ${stocks(entry.matches.length)}`);
      grid.replaceChildren(list, card(one, picked, entry.matches.indexOf(one) + 1));
      if (was !== shown) {   // 막 들어왔다: 맨 위에서부터 보이게 하고, 초점은 돌아가기에
        jump(() => scrollTo(0, 0));
        list.focus({ preventScroll: true });
      }
    } else if (small) {
      grid.replaceChildren(...entry.matches.map((m) => tile(m, picked)));
      if (was) {             // 자세히 보다 돌아왔다: 보던 자리로, 초점은 보던 종목의 칸에
        const y = back && back.list === `${market}/${picked}` ? back.y : null;
        jump(() => (y == null ? $("#cpAbout").scrollIntoView({ block: "start" }) : scrollTo(0, y)));
        [...grid.children].find((a) => a.dataset.code === was)?.focus({ preventScroll: true });
      }
      back = null;
    } else {
      grid.replaceChildren(...entry.matches.map((m, i) => card(m, picked, i + 1)));
    }
  }

  function paint() {
    const info = infos[market];
    document.title = t("차트 패턴 · worker's terminal", "Korean & US Stock Chart Patterns — Double Bottoms, Triangles, Cup & Handle · Worker's Terminal");
    markets();
    $("#cpRetry").hidden = !failed;
    const ready = !!info?.at;
    $("#cpPicker").hidden = $("#cpAbout").hidden = !ready;
    if (!ready) {
      $("#cpStatus").textContent = info ? statusText() : failed ? t("차트 패턴을 불러오지 못했습니다.", "Could not load chart patterns.") : t("불러오는 중");
      $("#cpEmpty").hidden = true;
      $("#cpMatches").replaceChildren();
      $(".cp-page").classList.remove("cp-one");
      drawn = "";
      shown = null;
      return;
    }
    $("#cpStatus").textContent = statusText();
    picked = hashState().key || picked || firstWithMatches();
    markets();   // 모양이 정해졌으니 시장 단추의 주소도 그 모양으로
    picker();
    about();
    cards();
  }

  const current = () => hashState().key || picked || (infos[market]?.at ? firstWithMatches() : null);
  // 지금 시장의 지금 결과(같은 훑기)에서 그 모양의 종목을 갖고 있는가
  const have = (key) => !!key && !!infos[market]?.at && store.get(`${market}/${key}`)?.at === infos[market].at;

  async function load(again) {
    clearTimeout(timer);
    failed = false;
    const mk = market, want = current(), mine = ++seq;
    let ok = false;
    paint();
    try {
      // 고른 모양의 종목을 이미 갖고 있으면 요약만 묻는다(새로 훑는 동안 5초마다 묻는다)
      const r = await getJSON(`${API}api/patterns?market=${mk}${want && !have(want) ? `&pattern=${want}` : ""}`);
      if (!r.ok || !r.data?.counts) throw new Error(`Patterns ${r.status}`);
      if (r.data.at && r.data.pattern === want && Array.isArray(r.data.matches)) store.set(`${mk}/${want}`, { at: r.data.at, matches: r.data.matches });
      if (mine !== seq && mk === market) return;   // 그 사이 같은 시장을 다시 물었다(다른 모양을 골랐다): 그쪽 응답이 화면을 그린다
      infos[mk] = r.data;
      gots[mk] = Date.now();
      if (mine !== seq) return;                    // 그 사이 다른 시장으로 갔다: 받은 것은 두고, 화면은 그쪽 응답이 그린다
      tries = 0;
      ok = true;
      // 요약만 받았거나 그 사이 결과가 새로 바뀌었다: 고른 모양의 종목을 이어서 받는다(한 번만)
      if (r.data.at && !have(current()) && again !== true) return load(true);
    } catch (e) {
      console.warn("Patterns:", e.message);
      if (mine !== seq) return;
    }
    const info = infos[market];
    failed = !info || (!!info.at && !have(current()));
    paint();
    // 못 받았으면 간격을 늘려 다시, 처음 훑는 중이거나 새로 훑는 중이면 5초마다 진행을 따라간다
    if (failed || !info.at || info.refreshing) timer = setTimeout(load, ok ? 5000 : retryIn(tries++));
  }

  $("#cpRetry").addEventListener("click", load);
  // 모양을 골랐는데 종목 칸이 화면 아래에 있으면(휴대폰) 그리로 옮긴다
  $("#cpPicker").addEventListener("click", (e) => {
    const box = $("#cpAbout");
    if (!e.target.closest("a") || box.hidden || box.getBoundingClientRect().top < innerHeight * 0.6) return;
    box.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  });
  $("#cpMatches").addEventListener("click", (e) => {
    const a = e.target.closest("a");
    if (a?.classList.contains("cp-tile")) back = { list: `${market}/${picked}`, y: scrollY };
    // 칸을 눌러 들어왔으면 돌아가기는 '뒤로'와 같다(방문 기록에 목록이 두 번 쌓이지 않게). 새 탭으로 여는 누름은 그대로 둔다
    else if (a?.classList.contains("cp-back") && back && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button)) {
      e.preventDefault();
      history.back();
    }
  });
  window.addEventListener("hashchange", () => {
    const to = hashState(), moved = to.market !== market;
    market = to.market;
    picked = to.key || picked;
    paint();
    // 시장을 바꿨으면 그 시장의 요약부터 다시 받는다. 같은 시장이면 아직 없는 모양의 종목만 받는다
    if (moved || (infos[market]?.at && !have(picked))) load();
  });
  document.addEventListener("pt:language", paint);
  phone.addEventListener("change", paint);   // 창 폭이 휴대폰 폭을 넘나들면 작은 칸과 카드를 바꿔 그린다
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && infos[market]?.at && Date.now() - gots[market] > 10 * 60 * 1000) load();
  });
  setInterval(() => { if (infos[market]?.at && !infos[market].refreshing && !document.hidden) load(); }, 10 * 60 * 1000);  // 띄워 둔 화면도 새 결과로
  market = hashState().market;
  load();
})();
