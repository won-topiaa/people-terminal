"use strict";
// 공유 카드: 외국인 수급을 그림(PNG) 한 장으로 만들어 내려받거나 복사한다.
//   투자자 화면 = 시장 요약(코스피 · 핵심 종목 · 순매수 상위 5), 종목 화면 = 그 종목의 순매수 · 보유율 · 최근 20거래일
// - 1080×1350(4:5 세로)을 2배로 그린다(PNG는 2160×2700). 글꼴은 기기에 있는 것만 쓰고 밖에서 아무것도 받지 않는다.
// - 숫자는 API가 준 값만 쓰고 없으면 '—'. 금액은 고른 통화(common.js fxMoney), 글은 지금 화면 언어.
// - 매수·매도는 금색·파랑과 +/−로 나눈다. 빨강·초록은 한국·중국 본토와 미국·홍콩에서 뜻이 반대라 공유 그림엔 쓰지 않는다.

window.ptShareCard = (() => {
  const W = 1080, H = 1350, SCALE = 2, L = 72, R = W - L;
  const INK = { bg: "#0F172A", line: "#2A3650", track: "#1C2740", ink: "#F1F5F9", sub: "#CBD5E1", muted: "#94A3B8", buy: "#C98F2B", sell: "#5B8DD6" };
  // 언어마다 기기 글꼴. 그 글꼴에 없는 글자(중국어 카드의 한글 이름 등)는 뒤의 글꼴이 맡는다
  const KOREAN = '"Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", "Noto Sans CJK KR"';
  const FONT = {
    ko: `${KOREAN}, sans-serif`,
    en: `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, ${KOREAN}, sans-serif`,
    zh: `"PingFang SC", "Noto Sans SC", "Noto Sans CJK SC", "Microsoft YaHei", ${KOREAN}, sans-serif`,
  };
  const KEY_STOCKS = [{ code: "005930", name: "삼성전자", name_en: "Samsung Electronics" }, { code: "000660", name: "SK하이닉스", name_en: "SK hynix" }];

  // ---------- 값 → 글. 없는 값은 모두 '—'
  const NONE = "—";
  const num = (v) => typeof v === "number" && Number.isFinite(v);
  const ymd = (v) => { const m = /^(\d{4})(\d{2})(\d{2})$/.exec(v || ""); return m ? `${m[1]}-${m[2]}-${m[3]}` : kstYmd(v || ""); };  // 20261230 · ISO 시각 → 한국 날짜
  const asOfDay = (v) => (ymd(v) ? t(`${ymd(v)} 기준`, `As of ${ymd(v)}`) : NONE);
  const minus = (s) => s.replace(/^-/, "−");  // 카드 안의 빼기 기호는 모두 −(한국어 억 원 글만 -로 온다)
  const net = (v) => (num(v) ? minus(netText(v)) : NONE);
  // 외화로 바꿔 쓴 금액의 원래 원화 금액(원화 보기·환율이 없을 때는 큰 글자가 이미 원화)
  const inWon = (v, unit = "eok") => (num(v) && fxRate() ? minus(fxMoney(v, unit, { sign: unit === "eok" }).alt) : "");
  const percent = (v) => (num(v) ? `${fmt(v, 2)}%` : NONE);
  const points = (v) => (num(v) ? `${v > 0 ? "+" : v < 0 ? "−" : ""}${fmt(Math.abs(v), 2)}%p` : NONE);
  const moved = (v) => (num(v) ? `${v > 0 ? "+" : v < 0 ? "−" : ""}${fmt(Math.abs(v), 2)}%` : NONE);
  const held20 = (v) => t(`20거래일 ${points(v)}`, `${points(v)} over 20 sessions`);
  const color = (v) => (!num(v) || v === 0 ? INK.muted : v > 0 ? INK.buy : INK.sell);
  // 시세의 기준: 장중이면 시각까지, 장이 끝났으면 '날짜 종가'
  const quoteAt = (q) => (!q?.as_of ? NONE : q.status === "OPEN" ? stampText(q.as_of) || NONE : `${ymd(q.as_of)} ${t("종가", "close")}`);

  // ---------- 그리기 도우미. 그린 글은 모두 words에 모아 그림의 대체 글(alt)로 쓴다
  function painter(ctx, words) {
    const font = FONT[language] || FONT.en;
    // 한 줄: max보다 길면 글자를 70%까지 줄이고, 그래도 길면 끝을 '…'로. 돌려주는 값은 그린 너비
    function text(value, x, y, { size = 24, weight = 400, fill = INK.ink, align = "left", max = R - L } = {}) {
      let s = String(value || NONE), px = size;
      const wide = (str) => { ctx.font = `${weight} ${px}px ${font}`; return ctx.measureText(str).width; };
      while (px > size * 0.7 && wide(s) > max) px -= 1;
      if (wide(s) > max) {
        let cut = [...s];
        while (cut.length > 1 && wide(`${cut.join("")}…`) > max) cut = cut.slice(0, -1);
        s = `${cut.join("").trimEnd()}…`;
      }
      const width = wide(s);
      if (align === "center") x = Math.min(Math.max(x, L + width / 2), R - width / 2);  // 끝 막대의 글이 그림 여백을 넘지 않게
      ctx.fillStyle = fill;
      ctx.textAlign = align;
      ctx.fillText(s, x, y);
      words.push(s);
      return width;
    }
    const rule = (y) => { ctx.fillStyle = INK.line; ctx.fillRect(L, y, R - L, 1); };
    // 막대 하나: 값이 있는 끝만 둥글게(top·right·bottom)
    function bar(x, y, w, h, fill, end) {
      const r = Math.min(4, w / 2, h / 2), c = { top: [r, r, 0, 0], right: [0, r, r, 0], bottom: [0, 0, r, r] }[end];
      ctx.fillStyle = fill;
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(x, y, w, h, c) : ctx.rect(x, y, w, h);
      ctx.fill();
    }
    const mark = (x, y, v) => { ctx.fillStyle = color(v); ctx.fillRect(x, y, 10, 10); };
    // 오른쪽 맞춤 금액 + 왼쪽에 매수·매도 색 점
    function amount(v, x, y, opts) {
      const width = text(net(v), x, y, { align: "right", ...opts });
      if (num(v) && v !== 0) mark(x - width - 20, y - (opts.size || 24) * 0.36 - 5, v);
    }
    // 이름표 · 큰 값 · 작은 설명
    function stat(x, y, max, label, value, sub, size = 50) {
      text(label, x, y, { size: 24, fill: INK.muted, max });
      text(value, x, y + 14 + size, { size, weight: 600, max });
      if (sub) text(sub, x, y + 56 + size, { size: 24, fill: INK.sub, max });
    }
    return { text, rule, bar, mark, amount, stat };
  }

  function head(p, kicker, when, title) {
    p.text(kicker, L, 106, { size: 26, fill: INK.muted, max: 560 });
    p.text(when, R, 106, { size: 26, fill: INK.sub, align: "right", max: 360 });
    p.text(title, L, 184, { size: 60, weight: 700 });
    p.rule(222);
  }
  const indexStat = (p, x, y, max, q, name) => p.stat(x, y, max, name, num(q?.value) ? fmt(q.value, 2) : NONE, `${moved(q?.change_pct)} · ${quoteAt(q)}`);

  // 금액 단위 · 환율과 그 기준 시각 · 출처(실제로 쓴 곳만) · 종목 순매수액을 낸 방법(terminal/foreign.py) · 워터마크
  function foot(ctx, p, quotes) {
    const rate = fxRate(), fx = FX[CCY];
    p.rule(1130);
    p.text(CCY === "krw" ? t("금액 단위: 원(KRW)", "Amounts in Korean won (KRW)")
      : !rate ? t("환율 미제공 · 원화로만 표시", `${CCYS[CCY].pair[1]} unavailable · showing KRW only`)
        : `${t("환율", "FX")} ${t(...CCYS[CCY].pair)} ${fmt(rate, CCYS[CCY].digits)} · ${stampText(fx.as_of) || t("기준 시각 없음", "no timestamp")}`,
    L, 1174, { size: 24, fill: INK.sub });
    const others = [...quotes, rate ? fx : null].map((q) => (q?.source || "").replace(/\(.*$/, "")).filter((name) => name && name !== "Naver Finance");
    p.text([`${t("출처", "Source")}: ${[t("네이버 증권", "Naver Finance"), ...new Set(others)].join(", ")}`,
      t("종목 순매수액 = 순매수 수량 × 종가", "Stock net buy = net shares × close"), t("투자 권유가 아닙니다.", "Not investment advice.")].join(" · "),
    L, 1210, { size: 22, fill: INK.muted });
    // 로고(favicon.svg와 같은 그림) + 주소
    ctx.save();
    ctx.translate(L, 1240);
    ctx.scale(1.5, 1.5);
    ctx.fillStyle = INK.track;
    ctx.beginPath();
    ctx.roundRect ? ctx.roundRect(0, 0, 32, 32, 8) : ctx.rect(0, 0, 32, 32);
    ctx.fill();
    ctx.strokeStyle = "#35C48F";
    ctx.lineWidth = 2.6;
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.stroke(new Path2D("M7 11 L12 16 L7 21"));
    for (const [x, y, h, alpha] of [[15, 17, 5, 0.5], [19.5, 13, 9, 0.78]]) { ctx.fillStyle = `rgba(232, 237, 244, ${alpha})`; ctx.fillRect(x, y, 3, h); }
    ctx.fillStyle = "#35C48F";
    ctx.fillRect(24, 8.5, 3, 13.5);
    ctx.restore();
    p.text("workersterminal.com", L + 66, 1277, { size: 36, weight: 700 });
  }

  // ---------- 카드 1: 시장 요약(대시보드와 같은 /api/terminal 자료)
  function drawMarket(ctx, p, d) {
    const day = d.foreign?.date, rows = (d.foreign?.rows || []).filter((r) => !r.date || r.date === day);  // 기준일이 다른 종목(거래 정지 등)은 빼고 '—'
    const kospi = (d.indices || []).find((q) => q.key === "KOSPI"), all = (d.flows || []).find((f) => f.market === "KOSPI");
    head(p, t("코스피 · 외국인 투자자", "KOSPI · Foreign investors"), asOfDay(day || all?.date), t("외국인 수급 요약", "Foreign Flows"));
    indexStat(p, L, 272, 440, kospi, t("코스피 지수", "KOSPI index"));
    // 오늘의 코스피 전체 순매수는 종목별 자료까지 오늘 것으로 바뀌는 저녁까지 계속 움직인다. 그전에는 '잠정'과 받은 시각을 적는다
    const early = num(all?.foreign) && ymd(all.date) === ymd(d.now) && ymd(all.date) !== ymd(day);
    p.stat(560, 272, 448, early ? t("코스피 전체 외국인 순매수(잠정)", "Foreign net buying, all KOSPI (provisional)") : t("코스피 전체 외국인 순매수", "Foreign net buying, all KOSPI"),
      net(all?.foreign), [inWon(all?.foreign), early ? stampText(d.updated?.quotes || d.now) : ymd(all?.date)].filter(Boolean).join(" · ") || NONE);
    p.rule(416);

    const cols = [602, 812, R], colMax = 190;
    p.text(t("핵심 종목", "Key stocks"), L, 468, { size: 28, weight: 700, max: 300 });
    [t("하루", "1D"), t("5거래일", "5 sessions"), t("외국인 보유율", "Foreign-owned")].forEach((s, i) => p.text(s, cols[i], 468, { size: 22, fill: INK.muted, align: "right", max: colMax }));
    KEY_STOCKS.forEach((key, i) => {
      const r = rows.find((x) => x.code === key.code) || key, y = 528 + i * 82;
      p.text(nameOf(r), L, y, { size: 32, weight: 600, max: 318 });
      p.text(key.code, L, y + 30, { size: 20, fill: INK.muted });
      p.amount(r.net, cols[0], y, { size: 32, weight: 600, max: colMax - 20 });
      p.amount(r.net5, cols[1], y, { size: 32, weight: 600, max: colMax - 20 });
      p.text(percent(r.hold), cols[2], y, { size: 32, weight: 600, align: "right", max: colMax });
      p.text(held20(r.hold_chg20), cols[2], y + 30, { size: 20, fill: INK.muted, align: "right", max: colMax + 30 });
    });
    p.rule(672);

    const top = rows.filter((r) => num(r.net) && r.net > 0).sort((a, b) => b.net - a.net).slice(0, 5), most = top[0]?.net || 1;
    const titled = p.text(t("외국인 순매수 TOP 5", "Top 5 by foreign net buying"), L, 724, { size: 28, weight: 700, max: 480 });
    p.text(t("하루 · 코스피 시가총액 상위 50종목 가운데", "1D · among the 50 largest KOSPI stocks"), R, 724, { size: 22, fill: INK.muted, align: "right", max: R - L - titled - 24 });
    for (let i = 0; i < 5; i++) {
      const r = top[i], y = 786 + i * 70;
      p.text(String(i + 1), L, y, { size: 24, fill: INK.muted });
      p.text(r ? nameOf(r) : NONE, L + 40, y, { size: 30, weight: 600, max: 340 });
      if (r) p.bar(480, y - 17, Math.max(4, (r.net / most) * 290), 14, INK.buy, "right");
      p.text(net(r?.net), R, y, { size: 30, weight: 600, align: "right", max: 210 });
    }
    foot(ctx, p, [kospi]);
  }

  // ---------- 카드 2: 종목 한 장(/api/stock 자료)
  function drawStock(ctx, p, s) {
    const flows = (s.flows || []).filter((f) => num(f.net)), last = flows.at(-1), name = nameOf(s);
    const market = (s.indices || []).find((q) => q.key === (s.market === "KOSDAQ" ? "KOSDAQ" : "KOSPI"));
    head(p, [s.code, s.market].filter(Boolean).join(" · "), asOfDay(last?.date), t(`${name} 외국인 수급`, `${name} · Foreign Flows`));
    const price = num(s.price) ? fxMoney(s.price, "won").main : NONE;
    p.stat(L, 272, 440, t("주가", "Price"), price, [moved(s.change_pct), inWon(s.price, "won"), quoteAt(s)].filter(Boolean).join(" · "));
    indexStat(p, 560, 272, 448, market, s.market === "KOSDAQ" ? t("코스닥 지수", "KOSDAQ index") : t("코스피 지수", "KOSPI index"));
    p.rule(416);

    [[t("외국인 순매수(하루)", "Foreign net buy (1D)"), net(s.net), inWon(s.net)],
      [t("외국인 순매수(5거래일)", "Foreign net buy (5D)"), net(s.net5), inWon(s.net5)],
      [t("외국인 보유율", "Foreign-owned"), percent(s.hold), held20(s.hold_chg20)]]
      .forEach(([label, value, sub], i) => p.stat(L + i * 320, 466, 290, label, value, sub, 42));
    p.rule(600);

    // 최근 순매수(보통 20거래일): 가운데 선 위가 매수, 아래가 매도. 가장 큰 날에만 금액을 적는다
    const n = flows.length || 20;
    p.text(t(`최근 ${n}거래일 외국인 순매수`, `Foreign net buying, last ${n} sessions`), L, 652, { size: 28, weight: 700, max: 620 });
    let x = R;
    for (const [v, word] of [[-1, t("순매도", "Net selling")], [1, t("순매수", "Net buying")]]) {
      x -= p.text(word, x, 652, { size: 22, fill: INK.sub, align: "right", max: 150 }) + 18;
      p.mark(x, 639, v);
      x -= 26;
    }
    const top = 702, base = 866, high = Math.max(0, ...flows.map((f) => f.net)), low = Math.min(0, ...flows.map((f) => f.net));
    if (flows.length && high - low > 0) {
      const unit = (base - top) / (high - low), zero = top + high * unit, step = (R - L) / flows.length, thick = Math.min(24, step * 0.62);
      flows.forEach((f, i) => {
        const size = Math.max(2, Math.abs(f.net) * unit), left = L + i * step + (step - thick) / 2;
        if (f.net > 0) p.bar(left, zero - size, thick, size, INK.buy, "top");
        else if (f.net < 0) p.bar(left, zero, thick, size, INK.sell, "bottom");
      });
      ctx.fillStyle = INK.muted;
      ctx.fillRect(L, zero, R - L, 1);
      for (const [v, y] of [[high, top - 10], [low, base + 24]]) {
        if (!v) continue;
        p.text(net(v), L + (flows.findIndex((f) => f.net === v) + 0.5) * step, y, { size: 20, fill: INK.sub, align: "center", max: 220 });
      }
      p.text(ymd(flows[0].date), L, 926, { size: 20, fill: INK.muted });
      p.text(ymd(last.date), R, 926, { size: 20, fill: INK.muted, align: "right" });
    } else p.text(NONE, W / 2, 790, { size: 32, fill: INK.muted, align: "center" });

    // 보유율 추이: 처음과 마지막 값만 적는다
    const held = (s.flows || []).filter((f) => num(f.hold));
    p.text(t("외국인 보유 비율 추이", "Foreign ownership trend"), L, 984, { size: 28, weight: 700, max: 620 });
    if (held.length >= 2) {
      const v = held.map((f) => f.hold), lo = Math.min(...v), span = Math.max(...v) - lo || 1, x0 = L + 130, x1 = R - 130;
      const at = (i) => [x0 + (i / (v.length - 1)) * (x1 - x0), 1090 - ((v[i] - lo) / span) * 64];
      ctx.beginPath();
      v.forEach((_, i) => ctx.lineTo(...at(i)));
      ctx.strokeStyle = INK.sub;
      ctx.lineWidth = 3;
      ctx.lineCap = ctx.lineJoin = "round";
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(...at(v.length - 1), 6, 0, Math.PI * 2);
      ctx.fillStyle = INK.ink;
      ctx.fill();
      p.text(percent(v[0]), L, at(0)[1] + 8, { size: 22, fill: INK.muted, max: 116 });
      p.text(percent(v.at(-1)), R, at(v.length - 1)[1] + 8, { size: 24, weight: 600, align: "right", max: 116 });
    } else p.text(NONE, W / 2, 1066, { size: 32, fill: INK.muted, align: "center" });
    foot(ctx, p, [market]);
  }

  // 지금 언어·통화로 그린 그림: {url: 미리보기(data:), blob: PNG, alt: 그림 속 글}
  function render(card) {
    const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d"), words = [];
    canvas.width = W * SCALE;
    canvas.height = H * SCALE;
    canvas.lang = document.documentElement.lang;  // 기기 글꼴로 넘어갈 때 간체·한글 글꼴을 맞게 고르게
    ctx.scale(SCALE, SCALE);
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = INK.bg;
    ctx.fillRect(0, 0, W, H);
    card.draw(ctx, painter(ctx, words), card.data);
    // 미리보기는 blob: 대신 data: 주소: 휴대폰 앱 안 브라우저에서 길게 눌러 저장할 때 더 잘 된다
    const url = canvas.toDataURL("image/png"), raw = atob(url.slice(url.indexOf(",") + 1)), bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return { url, blob: new Blob([bytes], { type: "image/png" }), alt: words.join(" · ") };
  }

  // ---------- 미리보기 창
  const canCopy = () => window.isSecureContext && typeof window.ClipboardItem === "function" && typeof navigator.clipboard?.write === "function";
  let ui = null, card = null, failed = false, loader = null, turn = 0, shot = null;

  function build() {
    const img = h("img", { class: "sc-img", width: W, height: H }), state = h("p", { class: "sc-state muted", role: "status" });
    const title = h("h2", { id: "shareCardT" }), close = h("button", { type: "button", class: "icon-btn", onclick: () => box.close() }, icon("x"));
    const save = h("a", { class: "ws-action sc-save" }), copy = h("button", { type: "button", class: "ws-action secondary sc-copy", onclick: copyImage });
    const retry = h("button", { type: "button", class: "ws-action secondary sc-retry", onclick: () => open(loader) });
    const said = h("p", { class: "sc-said", role: "status" }), hint = h("p", { class: "sc-hint muted small" });
    const side = h("div", { class: "sc-side" }, ccyToggle(), h("div", { class: "sc-acts" }, save, copy), said, hint);
    const box = h("dialog", { class: "share-card", id: "shareCard", "aria-labelledby": "shareCardT" },
      h("div", { class: "sc-head" }, title, close), h("div", { class: "sc-body" }, h("div", { class: "sc-view" }, img, state, retry), side));
    box.addEventListener("click", (e) => {  // 창 바깥(어두운 곳)을 누르면 닫는다. 창 안쪽 여백은 아니다
      const r = box.getBoundingClientRect();
      if (e.target === box && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) box.close();
    });
    box.addEventListener("close", () => { turn++; card = null; drop(); });
    document.addEventListener("pt:ccy", paint);
    document.addEventListener("pt:language", paint);
    document.body.append(box);
    return { box, img, state, title, close, save, copy, retry, said, hint, side };
  }
  // 앞서 만든 내려받기 주소를 놓아준다. 방금 누른 내려받기가 끊기지 않게 1분 뒤에
  function drop() {
    const href = shot?.href;
    if (href) setTimeout(() => URL.revokeObjectURL(href), 60000);
    shot = null;
    ui.img.removeAttribute("src");
    ui.save.removeAttribute("href");
  }
  async function copyImage() {
    let ok = true;
    try { await navigator.clipboard.write([new ClipboardItem({ "image/png": shot.blob })]); } catch (_) { ok = false; }
    ui.said.textContent = ok ? t("이미지를 복사했습니다", "Image copied")
      : t("이미지를 복사하지 못했습니다. PNG로 내려받아 주세요.", "Could not copy the image. Download the PNG instead.");
  }
  function paint() {
    if (!ui?.box.open) return;
    drop();
    if (card) {
      try { shot = render(card); shot.href = URL.createObjectURL(shot.blob); } catch (e) { console.warn("Share card:", e.message); shot = card = null; failed = true; }
    }
    ui.title.textContent = t("공유 카드", "Share card");
    ui.close.title = t("닫기", "Close");
    ui.close.setAttribute("aria-label", ui.close.title);
    ui.retry.textContent = t("다시 시도", "Retry");
    ui.save.textContent = t("PNG 다운로드", "Download PNG");
    ui.copy.textContent = t("이미지 복사", "Copy image");
    ui.hint.textContent = t("휴대폰에서는 그림을 길게 눌러 저장할 수도 있습니다.", "On a phone, you can also press and hold the image to save it.");
    ui.state.textContent = shot ? "" : failed ? t("카드를 만들지 못했습니다. 잠시 뒤 다시 시도해 주세요.", "Could not create the card. Please try again shortly.")
      : t("카드를 만드는 중…", "Preparing the card…");
    ui.said.textContent = "";
    ui.retry.hidden = !failed;
    ui.img.hidden = ui.side.hidden = !shot;
    ui.copy.hidden = !canCopy();
    if (!shot) return;
    ui.img.src = shot.url;
    ui.img.alt = shot.alt;
    ui.save.href = shot.href;
    ui.save.download = `workersterminal-flows-${card.date || kstYmd(new Date().toISOString())}.png`;
  }
  // load = 카드 자료를 주는 함수(market·stock). 누를 때마다 새로 받는다
  async function open(load) {
    ui = ui || build();
    loader = load;
    card = null;
    failed = false;
    if (!ui.box.open) ui.box.showModal();
    paint();
    const mine = ++turn;
    let got = null;
    try { got = await load(); } catch (e) { console.warn("Share card:", e.message); }
    if (mine !== turn) return;  // 그 사이 닫았거나 다시 눌렀다
    card = got;
    failed = !got;
    paint();
  }
  async function market() {
    const r = await getJSON(`${API}api/terminal`, { cache: "no-store" }, 15000), d = r.data;
    if (!d?.foreign?.rows?.length && !d?.flows?.length) throw new Error(`no flow data (${r.status})`);
    setFxFrom(d);
    return { draw: drawMarket, data: d, date: ymd(d.foreign?.date || d.flows?.[0]?.date) };
  }
  const stock = (s) => ({ draw: drawStock, data: s, date: ymd(s.flows?.at(-1)?.date) });
  return { open, market, stock };
})();
