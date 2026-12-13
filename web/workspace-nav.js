"use strict";

(() => {
  if (TOSS) return;
  const alerts = document.createElement("script");
  alerts.src = "economic-alert.js";
  document.body.append(alerts);
  document.documentElement.classList.add("workspace");
  const views = [
    ["dashboard", "대시보드", "Dashboard", "grid", "./?view=terminal"],
    ["portfolio", "포트폴리오", "Portfolio", "briefcase", "portfolio.html"],
    ["watchlist", "왓치리스트", "Watchlist", "star", "./?view=watchlist"],
    ["discover", "발견", "Discover", "layers", "discover.html"],
    ["screener", "스크리너", "Screener", "search", "screener.html"],
    ["liquidity", "세계 유동성", "Global liquidity", "chart", "liquidity.html"],
    ["politics", "정치", "Politics", "landmark", "politics.html"],
    ["community", "커뮤니티", "Community", "users", "community.html"],
  ];
  const page = location.pathname.split("/").pop().replace(".html", "").replace(/^basket$/, "portfolio");
  const watch = (!page || page === "index") && new URLSearchParams(location.search).get("view") === "watchlist";
  if (watch) document.documentElement.classList.add("watch-only");
  const menu = h("div", { class: "ws-links", id: "wsLinks" });
  const about = h("small");
  const brand = h("a", { class: "ws-brand", href: "./?view=about" },
    h("img", {src: "favicon.svg", alt: "", width: "32", height: "32"}), h("span", {text: "worker's terminal"}), about);
  const search = h("input", {type: "search", name: "q", maxlength: "60", required: true});
  const find = h("form", {class: "ws-find", role: "search", action: "screener.html", method: "get"},
    h("button", {type: "submit"}, icon("search")), search);
  const quick = h("a", {class: "ws-quick icon-btn", href: "screener.html#screenQuery"}, icon("search"));
  const homeSearch = !watch && $("#topSearch");
  const tools = h("div", {class: "ws-utils"}, homeSearch || find, quick, $("#languageBtn"), $("#themeBtn"), $("#shareBtn"));
  $(".ws-tools")?.remove();
  const nav = h("nav", {class: "ws-nav"}, h("div", {class: "ws-bar"}, brand, menu, tools));
  function paint() {
    const active = document.documentElement.classList.contains("landing-on") ? "about" :
      watch ? "watchlist" : views.some(v => v[0] === page) ? page : page === "visitors" ? null : "dashboard";
    nav.setAttribute("aria-label", t("전체 메뉴", "Workspace"));
    brand.setAttribute("aria-label", t("Workers Terminal 사이트 소개", "About Workers Terminal"));
    brand.title = brand.getAttribute("aria-label");
    about.textContent = t("소개", "About");
    if (active === "about") brand.setAttribute("aria-current", "page"); else brand.removeAttribute("aria-current");
    search.placeholder = t("한국 종목 검색", "Find Korean stocks");
    search.setAttribute("aria-label", search.placeholder);
    quick.setAttribute("aria-label", search.placeholder);
    find.querySelector("button").setAttribute("aria-label", t("종목 검색 실행", "Search directory"));
    const localBrand = $(".tb-nav .brand");
    if (localBrand) {
      localBrand.href = "./?view=terminal";
      localBrand.title = t("대시보드", "Dashboard");
      const label = localBrand.querySelector(".brand-t");
      if (label) label.textContent = localBrand.title;
    }
    menu.replaceChildren(...views.map(([key, ko, en, ic, href]) =>
      h("a", {href, "aria-current": key === active ? "page" : null}, icon(ic), h("span", {text: t(ko, en)}))));
  }
  document.body.prepend(nav);
  if ($("#deskOverview") && !watch) {
    $("#deskOverview").hidden = false;
    $("#deskQuotes").append($("#tickers"));
    $("#board").before($(".tabbar"));
    $(".board-head").append($(".dz-pick"));
  }
  for (const a of document.querySelectorAll('.back[href="./"], .tb-link[href="./"]')) a.href = "./?view=terminal";
  // 종목 한 장: 위 메뉴와 겹치는 예전 메뉴 줄은 빼고, 갱신 시각만 뒤로 가기 옆으로 옮긴다
  const stockBack = page === "stock" && $(".page.stock > .back"), stamp = $(".topbar #stamp");
  if (stockBack && stamp) {
    const row = h("div", { class: "st-toprow" });
    stockBack.before(row);
    row.append(stockBack, stamp);
    $(".topbar").remove();
  }
  document.addEventListener("pt:language", paint);
  document.addEventListener("pt:open-dashboard", paint);
  if (watch) {
    const heading = h("header", { class: "ws-hero watch-heading" });
    const describe = () => {
      document.title = `${t("왓치리스트", "Watchlist")} · worker's terminal`;
      heading.replaceChildren(h("small", { class: "ws-eyebrow", text: t("나의 작업 공간", "Personal workspace") }),
        h("h1", { text: t("왓치리스트", "Watchlist") }),
        h("p", { text: t("한국·미국 종목과 시장 지표를 한곳에서 비교하세요. 최대 10개까지 이 브라우저에만 저장됩니다.",
          "Follow Korean and US stocks alongside market indicators. Your list of up to 10 stays in this browser.") }));
    };
    $("#board").before(heading);
    $("#board").before(h("p", { id: "watchLoad", class: "muted", role: "status", text: t("불러오는 중") }));
    document.addEventListener("pt:language", describe);
    describe();
  }
  paint();
})();
