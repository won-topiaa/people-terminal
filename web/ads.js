"use strict";
// 광고(구글 애드센스) 한 칸: 대시보드 맨 아래(#adSlot). 서버가 ads.json을 읽어 window.PT_ADS를 줄 때만 켜진다.
// - 회사용 화면·첫 소개 화면에선 숨기고, 토스 미니앱에선 아예 켜지 않는다(style.css .ad-slot)
// - 칸이 실제로 보일 때 처음 한 번만 스크립트를 불러와 채운다. 1분마다 다시 그리는 휴대폰 화면(#m) 바깥이라 광고가 저절로 다시 불리지 않는다
// - 광고가 안 채워지면(unfilled) 칸째 숨긴다
(() => {
  const conf = window.PT_ADS, slot = document.getElementById("adSlot");
  if (!slot || window.PT_TOSS || !conf || !/^ca-pub-\d+$/.test(conf.client || "") || !/^\d+$/.test(conf.slot || "")) return;
  const root = document.documentElement;
  root.classList.add("has-ad");
  slot.hidden = false;
  let started = false;
  function start() {
    if (started || root.classList.contains("disguise-on") || root.classList.contains("landing-on") || !slot.offsetWidth) return;
    started = true;
    const script = h("script", { async: true, crossorigin: "anonymous",
      src: `https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=${encodeURIComponent(conf.client)}` });
    script.addEventListener("error", () => { slot.hidden = true; root.classList.remove("has-ad"); });  // 광고 차단기 등
    document.head.append(script);
    slot.append(h("ins", { class: "adsbygoogle", style: "display:block", "data-ad-client": conf.client, "data-ad-slot": conf.slot,
      "data-ad-format": "horizontal", "data-full-width-responsive": "true" }));
    (window.adsbygoogle = window.adsbygoogle || []).push({});
  }
  new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) start(); }, { rootMargin: "300px" }).observe(slot);
})();
