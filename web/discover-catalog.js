"use strict";

const ideaGroups = {
  industry: ["산업·테마", "Industries"],
  size: ["기업 규모", "Market size"],
  value: ["밸류에이션", "Valuation"],
  income: ["배당", "Dividends"],
  estimates: ["이익 전망", "Earnings outlook"],
  moves: ["가격 흐름", "Price moves"],
  flows: ["외국인 수급", "Foreign flows"],
  filings: ["주주환원 공시", "Shareholder filings"],
};

function discoverIdeas(market, research) {
  const ideas = [], finite = Number.isFinite, quotes = market?.themes || [];
  const directory = research?.companies, valuations = market?.valuation, flows = market?.foreign, filings = research?.filings;
  const valid = rows => (rows || []).filter(r => stockUrl(r?.code));
  const listed = valid(directory?.rows), priced = valid(valuations?.rows), owned = valid(flows?.rows);
  const themeStocks = [...new Map(quotes.flatMap(g => valid(g.stocks)).map(s => [s.code, s])).values()];
  const byCode = new Map(listed.map(r => [r.code, r]));
  const metrics = {
    quotes: ["change_pct", "w1", "m1"], size: ["cap"], value: ["pbr", "per", "div"],
    income: ["div", "pbr", "per"], estimates: ["per", "cns_per"], flows: ["net5", "hold", "hold_chg20"],
  };
  const source = (label, date) => [label, stampText(date)].filter(Boolean).join(" · ");
  const quoteSource = source(t("네이버 증권 · 테마 대표 종목", "Naver Finance · selected theme stocks"), market?.updated?.quotes || market?.now);
  const directorySource = source(directory?.directory ? t("네이버 증권 · 코스피·코스닥 종목 목록", "Naver Finance · KOSPI & KOSDAQ directory")
    : t("네이버 증권 · 대형주 부분 목록", "Naver Finance · partial large-cap directory"), directory?.date);
  const valSource = source(t("네이버 증권 · 코스피 시총 상위 50종목", "Naver Finance · top 50 KOSPI stocks by size"), valuations?.date);
  const flowSource = source(t("네이버 증권 · 코스피 시총 상위 50종목", "Naver Finance · top 50 KOSPI stocks by size"), flows?.date);
  // 종목 목록에 전 종목 PER·PBR·배당·외국인 수급이 있으면 그걸로, 없으면(예전 자료) 시총 상위 50종목으로 고른다
  const allSource = source(t("네이버 증권 · 코스피·코스닥 전 종목", "Naver Finance · all KOSPI & KOSDAQ stocks"), directory?.date);
  const full = key => listed.filter(r => finite(r[key])).length > 100;
  const valuePool = full("pbr") ? listed : priced, valueScope = full("pbr") ? allSource : valSource;
  const flowPool = full("net5") ? listed : owned, flowScope = full("net5") ? allSource : flowSource;

  function add(id, group, art, title, rule, rows, cols, scope, available = true, summary = null) {
    ideas.push({id, group, art, title, rule, rows, cols, scope, available, summary});
  }
  const covers = {"ai-chips": "chips", battery: "battery", ships: "ship", defense: "orbit",
    power: "grid", beauty: "beauty", content: "media", bio: "lab"};
  for (const g of quotes) {
    const rows = valid(g.stocks);
    add(`theme-${g.id}`, "industry", covers[g.id] || "layers", nameOf(g), enOr(g.why, g.why_en),
      rows, metrics.quotes, quoteSource, rows.length > 0, [g.today, g.w1, g.m1]);
  }
  const baskets = [
    ["autos", "auto", "자동차 생산망", "From assembly line to road", "완성차·부품·물류 대표 기업", "Selected automakers, suppliers and vehicle logistics firms", ["005380", "000270", "012330", "086280"]],
    ["banks", "bank", "한국의 은행 그룹", "Korean banking groups", "국내 주요 은행 지주사", "Selected financial groups that own major Korean banks", ["105560", "055550", "086790", "316140"]],
    ["food", "food", "K-푸드 브랜드", "Korean food brands", "면·제과·가공식품 대표 기업", "Selected noodle, snack and packaged-food makers", ["003230", "004370", "271560", "097950"]],
    ["telecom", "orbit", "통신망 운영사", "Mobile network operators", "국내 이동통신 3사", "The three national mobile network operators", ["017670", "030200", "032640"]],
    ["platforms", "media", "플랫폼과 디지털 금융", "Platforms & digital finance", "포털·메신저·결제·온라인 은행 대표 기업", "Selected portals, messaging, payments and online banking firms", ["035420", "035720", "377300", "323410"]],
    ["metals", "layers", "철강과 비철금속", "Steel & nonferrous metals", "철강·제련과 관련 지주사", "Selected steelmakers, smelters and their holding companies", ["005490", "004020", "010130", "001230"]],
  ];
  for (const [id, art, ko, en, why, whyEn, codes] of baskets) {
    const rows = codes.map(c => byCode.get(c)).filter(Boolean);
    add(id, "industry", art, t(ko, en), t(why, whyEn), rows, ["cap", "pbr", "div"], directorySource, listed.length > 0);
  }

  // A missing input is not a zero or an eligible stock. Thresholds use the source units (cap: KRW 100m).
  function screen(id, group, art, ko, en, why, whyEn, pool, keys, match, cols, scope, order) {
    const eligible = pool.filter(r => keys.every(k => finite(r[k])));
    const rows = eligible.filter(match);
    if (order) rows.sort(order);
    add(id, group, art, t(ko, en), t(why, whyEn), rows, cols, scope, eligible.length > 0);
  }
  const desc = key => (a, b) => b[key] - a[key];
  const asc = key => (a, b) => a[key] - b[key];
  const size = (id, ko, en, why, whyEn, match) => screen(id, "size", "city", ko, en, why, whyEn,
    listed, ["cap"], match, metrics.size, directorySource, desc("cap"));
  size("ten-trillion", "시총 10조원 이상", "The ₩10tn club", "시가총액 10조원 이상.", "Market cap of at least ₩10 trillion.", r => r.cap >= 100000);
  size("one-trillion", "시총 1조~10조원", "The next tier", "시가총액 1조원 이상, 10조원 미만.", "Market cap from ₩1tn to under ₩10tn.", r => r.cap >= 10000 && r.cap < 100000);
  size("mid-size", "시총 1천억~1조원", "Mid-sized listings", "시가총액 1천억원 이상, 1조원 미만.", "Market cap from ₩100bn to under ₩1tn.", r => r.cap >= 1000 && r.cap < 10000);
  size("small-size", "시총 1천억원 미만", "Below ₩100 billion", "시가총액이 0보다 크고 1천억원 미만.", "Positive market cap below ₩100bn.", r => r.cap > 0 && r.cap < 1000);
  const fundamental = (id, group, ko, en, why, whyEn, keys, match, order) => {
    const pool = group === "estimates" ? priced : valuePool, scope = group === "estimates" ? valSource : valueScope;
    // 전 종목에서 고르면 극단값(초소형주의 P/B 0.02배 등)이 앞에 오지 않게 시가총액 큰 순으로
    screen(id, group, {value: "book", income: "coins", estimates: "lens"}[group], ko, en, why, whyEn, pool, keys, match, metrics[group], scope,
      pool === listed ? desc("cap") : order);
  };
  fundamental("below-book", "value", "장부가 아래", "Below book value", "P/B가 0배 초과, 1배 미만.", "Positive P/B below 1×.", ["pbr"], r => r.pbr > 0 && r.pbr < 1, asc("pbr"));
  fundamental("low-pe", "value", "한 자릿수 PER", "Single-digit P/E", "후행 PER이 0배 초과, 10배 미만.", "Positive trailing P/E below 10×.", ["per"], r => r.per > 0 && r.per < 10, asc("per"));
  fundamental("dual-discount", "value", "이익·장부가 함께 보기", "Two valuation lenses", "0 < PER < 10, 0 < PBR < 1을 모두 충족.", "Both a positive P/E below 10× and a positive P/B below 1×.", ["per", "pbr"], r => r.per > 0 && r.per < 10 && r.pbr > 0 && r.pbr < 1, asc("pbr"));
  fundamental("premium-book", "value", "장부가 프리미엄", "Book-value premiums", "P/B 3배 이상. 높은 배수가 성장이나 우량성을 보장하지 않습니다.", "P/B of at least 3×. A premium is not proof of quality.", ["pbr"], r => r.pbr >= 3, desc("pbr"));
  fundamental("yield-three", "income", "배당수익률 3% 이상", "Yields of 3% or more", "공시된 배당수익률 기준. 향후 배당은 보장되지 않습니다.", "Reported yield of at least 3%; future payments are not guaranteed.", ["div"], r => r.div >= 3, desc("div"));
  fundamental("yield-middle", "income", "배당수익률 1~3%", "Yields between 1% and 3%", "배당수익률 1% 이상, 3% 미만.", "Reported yield of at least 1% and below 3%.", ["div"], r => r.div >= 1 && r.div < 3, desc("div"));
  fundamental("income-book", "income", "배당과 장부가 할인", "Income below book", "배당수익률 2% 이상, 0 < P/B < 1.", "Yield of at least 2% with positive P/B below 1×.", ["div", "pbr"], r => r.div >= 2 && r.pbr > 0 && r.pbr < 1, desc("div"));
  fundamental("forward-lower", "estimates", "예상 PER이 더 낮은 종목", "Lower forward multiples", "후행·예상 PER 모두 양수이며 예상 PER이 더 낮습니다.", "Both P/Es are positive; consensus forward P/E is lower than trailing P/E.", ["cns_per", "per"], r => r.cns_per > 0 && r.cns_per < r.per, asc("cns_per"));
  fundamental("forward-higher", "estimates", "예상 PER이 더 높은 종목", "Higher forward multiples", "후행·예상 PER 모두 양수이며 예상 PER이 더 높습니다.", "Both P/Es are positive; consensus forward P/E is higher than trailing P/E.", ["cns_per", "per"], r => r.per > 0 && r.cns_per > r.per, desc("cns_per"));
  fundamental("forward-loss", "estimates", "예상 적자", "Forecast losses", "예상 PER이 음수인 종목. 확정 실적이 아닙니다.", "Negative consensus forward P/E, not a reported loss.", ["cns_per"], r => r.cns_per < 0, asc("cns_per"));

  const move = (id, ko, en, why, whyEn, keys, match, order) => screen(id, "moves", "wave", ko, en, why, whyEn,
    themeStocks, keys, match, metrics.quotes, quoteSource, order);
  move("three-up", "세 기간 모두 상승", "Up across three windows", "오늘·5거래일·20거래일 등락률이 모두 양수.", "Positive moves today and over both 5 and 20 sessions.", metrics.quotes, r => r.change_pct > 0 && r.w1 > 0 && r.m1 > 0, desc("m1"));
  move("weekly-recovery", "최근 한 주 반등", "A week of recovery", "20거래일 등락률은 음수, 5거래일은 양수.", "Down over 20 sessions but up over the last five.", ["m1", "w1"], r => r.m1 < 0 && r.w1 > 0, desc("w1"));
  move("weekly-pullback", "상승 뒤 주간 조정", "Momentum on pause", "20거래일 등락률은 양수, 5거래일은 음수.", "Up over 20 sessions but down over the last five.", ["m1", "w1"], r => r.m1 > 0 && r.w1 < 0, asc("w1"));
  move("month-slide", "한 달 두 자릿수 하락", "Double-digit declines", "20거래일 가격 하락률 10% 이상.", "Price down at least 10% over 20 sessions.", ["m1"], r => r.m1 <= -10, asc("m1"));
  const flow = (id, ko, en, why, whyEn, keys, match, order) => screen(id, "flows", "tides", ko, en, why, whyEn,
    flowPool, keys, match, metrics.flows, flowScope, order);
  flow("foreign-buy", "외국인 주간 순매수", "Foreign net buying", "최근 5거래일 외국인 누적 순매수액이 양수.", "Positive cumulative foreign net purchases over five sessions.", ["net5"], r => r.net5 > 0, desc("net5"));
  flow("foreign-sell", "외국인 주간 순매도", "Foreign net selling", "최근 5거래일 외국인 누적 순매수액이 음수.", "Negative cumulative foreign net purchases over five sessions.", ["net5"], r => r.net5 < 0, asc("net5"));
  flow("ownership-rising", "외국인 지분 확대", "Rising foreign ownership", "외국인 보유 비중이 20거래일 전보다 1%p 이상 증가.", "Foreign ownership increased by at least 1 percentage point over 20 sessions.", ["hold_chg20"], r => r.hold_chg20 >= 1, desc("hold_chg20"));
  flow("foreign-half", "외국인 과반 보유", "Majority foreign-owned", "외국인 보유 비중이 50%를 초과.", "Foreign investors hold more than half the shares.", ["hold"], r => r.hold > 50, desc("hold"));

  const recent = filings?.returns || [];
  const filingSource = source(t(`DART · 수집 당시 코스피 시총 상위 50개사 · 최근 ${filings?.return_days || 90}일 주주환원 공시 중 최신 30건 이내`,
    `DART · KOSPI top 50 at collection · up to 30 latest shareholder filings in ${filings?.return_days || 90} days`), filings?.at)
    + (filings?.return_partial || filings?.partial ? t(" · 부분 자료", " · Partial coverage") : "");
  for (const [id, ko, en, why, whyEn] of [
    ["dividend", "배당 결정 공시", "Dividend announcements", "배당 결정을 공시한 기업. 지급 완료를 뜻하지 않습니다.", "Companies with a dividend filing, not necessarily a completed payment."],
    ["buyback", "자사주 관련 공시", "Treasury-share activity", "자사주 취득·신탁·소각 관련 결정 또는 결과 공시.", "Decisions or reports on repurchases, trusts or share cancellations."],
    ["valueup", "기업가치 제고 계획", "Korea’s value-up plans", "기업가치 제고 계획을 공시한 기업.", "Companies that filed a corporate value enhancement plan."],
  ]) {
    const unique = new Map();
    for (const f of valid(recent)) if (f.kind === id && !unique.has(f.code)) {
      unique.set(f.code, {...byCode.get(f.code), code: f.code, name: f.corp, name_en: f.corp_en || byCode.get(f.code)?.name_en, filing: f});
    }
    add(`filing-${id}`, "filings", "report", t(ko, en), t(why, whyEn), [...unique.values()],
      ["div", "pbr"], filingSource, !!filings?.at || recent.length > 0);
  }
  return ideas;
}
