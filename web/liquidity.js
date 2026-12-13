"use strict";
(() => {
  const colors = { us: "#2196d2", cn: "#e56758", eu: "#8a70ce", jp: "#21a77a", gb: "#d89a25" };
  const metadata = {
    us_money: ["M2 · Fed", "M2 · Fed", "https://fred.stlouisfed.org/series/M2SL", "월간 · 계절조정 · 현금성 통화와 예금 등", "Monthly · seasonally adjusted · cash and deposits"],
    us_assets: ["연준 총자산", "Fed total assets", "https://fred.stlouisfed.org/series/WALCL", "주간 · 비계절조정 · 연준 대차대조표 총자산", "Weekly · not seasonally adjusted · Fed balance-sheet assets"],
    eu_money: ["M2 · ECB", "M2 · ECB", "https://data.ecb.europa.eu/data/datasets/BSI/BSI.M.U2.Y.V.M20.X.1.U2.2300.Z01.E", "월간 · 계절조정 · 현금과 단기 예금 등", "Monthly · seasonally adjusted · cash and short-term deposits"],
    eu_assets: ["유로시스템 총자산", "Eurosystem total assets", "https://fred.stlouisfed.org/series/ECBASSETSW", "주간 · 비계절조정 · 유로시스템 연결 자산", "Weekly · not seasonally adjusted · Eurosystem consolidated assets"],
    jp_money: ["광의통화 · 세계은행", "Broad money · World Bank", "https://data.worldbank.org/indicator/FM.LBL.BMNY.CN?locations=JP", "연간 · 자국 통화 · 광의통화", "Annual · local currency · broad money"],
    cn_money: ["광의통화 · 세계은행", "Broad money · World Bank", "https://data.worldbank.org/indicator/FM.LBL.BMNY.CN?locations=CN", "연간 · 자국 통화 · 광의통화", "Annual · local currency · broad money"],
    gb_money: ["광의통화 · 세계은행", "Broad money · World Bank", "https://data.worldbank.org/indicator/FM.LBL.BMNY.CN?locations=GB", "연간 · 자국 통화 · 광의통화", "Annual · local currency · broad money"],
    jp_assets: ["일본은행 총자산", "Bank of Japan total assets", "https://fred.stlouisfed.org/series/JPNASSETS", "월간 말 · 비계절조정 · 일본은행 총자산", "Monthly, end of period · not seasonally adjusted · Bank of Japan total assets"]
  };
  let data = null, kind = "money", selected = new URLSearchParams(location.search).get("country") || "", retry = null;
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = (tag, attrs, text) => { const el = document.createElementNS(svgNS, tag); for (const [k,v] of Object.entries(attrs)) el.setAttribute(k, v); if (text != null) el.textContent = text; return el; };
  const countryName = (id) => t(data.countries[id][0], data.countries[id][1]);
  const series = (id, type = kind) => data.series[`${id}_${type}`]?.points || [];
  const valid = (points) => points.filter((p) => Array.isArray(p) && Number.isFinite(p[1]) && Number.isFinite(Date.parse(p[0])));
  const stamp = (day, key) => key.endsWith("_money") && ["cn", "jp", "gb"].includes(key.slice(0, 2)) ? day.slice(0, 4)
    : ["us_money", "eu_money", "jp_assets"].includes(key) ? day.slice(0, 7) : day;
  function chart(lines, indexed) {
    lines = lines.map((line) => ({ ...line, points: valid(line.points) })).filter((line) => line.points.length >= 2);
    if (!lines.length) return h("p", { class: "muted", text: t("그래프 자료가 없습니다.", "No chart data available.") });
    const values = lines.flatMap((line) => line.points.map((p) => indexed ? p[1] / line.points[0][1] * 100 : p[1]));
    const dates = lines.flatMap((line) => line.points.map((p) => Date.parse(p[0])));
    const minX = Math.min(...dates), maxX = Math.max(...dates), minY = Math.min(...values), maxY = Math.max(...values);
    const x = (n) => 70 + (n-minX) / (maxX-minX || 1) * 810;
    const y = (n) => 210 - (n-minY) / (maxY-minY || 1) * 175;
    const out = svg("svg", { viewBox: "0 0 900 245", class: "liq-chart", role: "img", "aria-label": indexed ? t("국가별 지수화 추이", "Indexed country trends") : t("지표 추이", "Indicator history") });
    for (let i = 0; i <= 4; i++) {
      const value = minY + (maxY-minY)*i/4, yy = y(value);
      out.append(svg("line", { x1: 70, x2: 880, y1: yy, y2: yy, class: "grid" }),
        svg("text", { x: 63, y: yy+4, "text-anchor": "end" }, fmt(value, indexed ? 0 : 1)));
    }
    out.append(svg("text", { x: 70, y: 235 }, new Date(minX).getUTCFullYear()),
      svg("text", { x: 880, y: 235, "text-anchor": "end" }, new Date(maxX).getUTCFullYear()));
    for (const line of lines) {
      const points = line.points.map((p) => `${x(Date.parse(p[0]))},${y(indexed ? p[1]/line.points[0][1]*100 : p[1])}`).join(" ");
      const path = svg("polyline", { points, fill: "none", stroke: line.color, "stroke-width": "2.5", "vector-effect": "non-scaling-stroke" });
      path.append(svg("title", {}, line.name)); out.append(path);
    }
    return out;
  }
  function render() {
    if (!data) return;
    $("#liqStatus").textContent = data.errors?.length ? t("일부 자료를 갱신하지 못했습니다. 저장된 값이 있으면 이전 값을 표시합니다.", "Some sources failed to refresh. Cached data is shown where available.") : data.at ? `${t("수집", "Fetched")}: ${stampText(data.at)}` : t("자료를 수집하고 있습니다.", "Collecting data.");
    $("#liqKinds").replaceChildren(...[["money", "통화량", "Money stock"], ["assets", "중앙은행 자산", "Central-bank assets"]].map(([id, ko, en]) =>
      h("button", { type: "button", "aria-pressed": String(kind === id), text: t(ko, en), onclick: () => { kind = id; render(); } })));
    const lines = Object.keys(data.countries).map((id) => ({ id, name: countryName(id), color: colors[id], points: series(id) })).filter((line) => line.points.length >= 2);
    $("#liqChart").replaceChildren(chart(lines, true));
    $("#liqLegend").replaceChildren(...lines.map((line) => h("span", { class: "small" }, h("i", { style: `background:${line.color}` }), `${line.name} · ${stamp(line.points[0][0], `${line.id}_${kind}`)}–${stamp(line.points.at(-1)[0], `${line.id}_${kind}`)}`)));
    $("#liqCountries").replaceChildren(...Object.keys(data.countries).map((id) => h("button", {
      class: "liq-country", type: "button", "aria-current": String(id === selected),
      onclick: () => { selected = id; history.replaceState(null, "", `?country=${id}#liqDetail`); render(); $("#liqDetail").scrollIntoView({ behavior: "smooth" }); }
    }, h("b", { text: countryName(id) }), h("small", { text: data.countries[id][2] }))));
    const detail = $("#liqDetail");
    detail.hidden = !data.countries[selected];
    if (detail.hidden) return;
    $("#liqDetailTitle").textContent = countryName(selected);
    const sections = ["money", "assets"].map((type) => {
      const key = `${selected}_${type}`, m = metadata[key], points = valid(series(selected, type));
      const title = type === "money" ? t("통화량", "Money stock") : t("중앙은행 자산", "Central-bank assets");
      if (!m || points.length < 2) return h("section", { class: "liq-metric" }, h("h3", { text: title }), h("p", { class: "muted", text: t("확인 가능한 자료가 없습니다.", "Data is unavailable.") }));
      const last = points.at(-1), unit = data.countries[selected][2];
      return h("section", { class: "liq-metric" }, h("h3", { text: `${title} · ${t(m[0], m[1])}` }),
        h("p", { class: "muted small", text: t(m[3], m[4]) }),
        h("p", null, h("b", { text: `${fmt(last[1], 1)} ${t("십억", "billion")} ${unit}` }), ` · ${t("기준", "Period")}: ${stamp(last[0], key)}`),
        data.errors?.includes(key) ? h("p", { class: "muted small", text: t("갱신 실패로 마지막 성공 자료를 표시합니다.", "Showing the last successful data after a refresh failure.") }) : null,
        data.series[key]?.fetched_at ? h("p", { class: "muted small", text: `${t("마지막 성공 수집", "Last successful fetch")}: ${stampText(data.series[key].fetched_at)}` }) : null,
        chart([{ name: t(m[0], m[1]), points, color: colors[selected] }], false),
        h("p", { class: "muted small", text: t(`단위: 십억 ${unit} · 원 자료를 단위 환산`, `Unit: billion ${unit} · scaled from the source`) }),
        h("a", { class: "liq-source", href: m[2], target: "_blank", rel: "noopener noreferrer", text: t("원 자료와 정의 보기 ↗", "Source and definition ↗") }));
    });
    $("#liqDetailBody").replaceChildren(...sections);
  }
  async function load() {
    try {
      const r = await getJSON(`${API}api/liquidity`, { cache: "no-store" }, 12000);
      if (!r.ok || !r.data?.countries) throw new Error("unavailable");
      data = r.data; render();
      if (!Object.keys(data.series).length) retry = setTimeout(load, 5000);
    } catch (e) {
      $("#liqStatus").textContent = t("자료를 불러오지 못했습니다. 잠시 뒤 다시 시도합니다.", "Could not load data. Retrying shortly.");
      retry = setTimeout(load, 15000);
    }
  }
  document.addEventListener("pt:language", render);
  window.addEventListener("pagehide", () => clearTimeout(retry));
  load();
})();
