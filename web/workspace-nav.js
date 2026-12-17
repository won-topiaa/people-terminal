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
  // 내 종목 점검표 알림: 기능이 켜져 있고 로그인한 회원에게만 보인다(꺼져 있으면 404, 비로그인은 401 → 숨김)
  const bellCount = h("span", { class: "ws-bell-n", hidden: true });
  const bell = h("a", { class: "ws-bell icon-btn", href: "follow.html", hidden: true }, icon("bell"), bellCount);
  const tools = h("div", {class: "ws-utils"}, homeSearch || find, quick, bell, $("#languageBtn"), $("#themeBtn"), $("#shareBtn"));
  async function paintBell() {
    try {
      const r = await getJSON(`${API}api/community/follow/alerts`, { cache: "no-store", credentials: "same-origin" });
      bell.hidden = !r.ok;
      if (!r.ok) return;
      const n = r.data.unread || 0;
      bellCount.hidden = !n;
      bellCount.textContent = n > 9 ? "9+" : String(n);
      const label = n ? t(`내 종목 점검표 · 새 변화 ${n}개`, `My stock check-up · ${n} new`) : t("내 종목 점검표", "My stock check-up");
      bell.setAttribute("aria-label", label);
      bell.title = label;
      if (page === "follow") bell.setAttribute("aria-current", "page");
    } catch (_) { bell.hidden = true; }
  }
  paintBell();
  setInterval(() => { if (document.visibilityState === "visible") paintBell(); }, 5 * 60000);
  document.addEventListener("pt:language", paintBell);
  document.addEventListener("pt:follow-seen", paintBell);  // 점검표에서 종목을 열어 읽으면 바로 줄인다
  $(".ws-tools")?.remove();
  const nav = h("nav", {class: "ws-nav"}, h("div", {class: "ws-bar"}, brand, menu, tools));
  function paint() {
    const active = document.documentElement.classList.contains("landing-on") ? "about" :
      watch ? "watchlist" : views.some(v => v[0] === page) ? page : page === "visitors" || page === "follow" ? null : "dashboard";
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
      h("a", {href, "data-view": key, "aria-current": key === active ? "page" : null}, icon(ic), h("span", {text: t(ko, en)}))));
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
    const panel = $("#watch"), toolbar = panel.querySelector(".ph");
    const eyebrow = h("small", { class: "ws-eyebrow" }), title = h("h1", { id: "watchT" }), tagline = h("p");
    const add = $("#watchAdd");
    $("#watchT").replaceWith(h("div", { class: "watch-heading" }, eyebrow, title, tagline));
    toolbar.after(h("p", { id: "watchLoad", class: "muted small", role: "status", text: t("불러오는 중") }), $("#watchMsg"));
    add.hidden = true;
    panel.hidden = false;
    const describe = () => {
      title.textContent = t("왓치리스트", "Watchlist");
      document.title = `${title.textContent} · worker's terminal`;
      eyebrow.textContent = t("나의 작업 공간", "Personal workspace");
      tagline.textContent = t("팔로우하는 종목과 지표를 한눈에.", "The stocks and indicators you follow, at a glance.");
      add.replaceChildren(icon("plus"), t("추가", "Add"));
    };
    document.addEventListener("pt:language", describe);
    describe();
  }
  paint();
})();
