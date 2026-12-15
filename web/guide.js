"use strict";
// 한국 시장 101(guide.html): 글은 HTML에 한국어·영어 두 벌(data-l). 여기선 제목과 '내 시각으로 본 장 시간'만 언어를 따른다
mountIcons();
function localizeGuide() {
  document.title = t("한국 시장 101 · worker's terminal", "Korea Stock Market 101 for Foreign Investors — Hours, Limits, Taxes · Worker's Terminal");
  const today = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
  $("#hoursLocal").textContent = AWAY ? krHoursText(today) : "";
  $("#hoursLocal").hidden = !AWAY;
  $("#stamp").textContent = "";
}
localizeGuide();
document.addEventListener("pt:language", localizeGuide);
