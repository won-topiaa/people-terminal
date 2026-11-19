// 토스 SDK 다리: 화면 코드(web/*.js, 빌드 도구 없음)가 쓸 수 있게 필요한 것만 window에 둔다.
// - openURL: 바깥 사이트(기사·네이버 증권)를 토스 방식으로 연다(common.js의 링크 가로채기가 부른다)
// - 안전 영역: 아래 여백을 --toss-bottom(px)으로 알려 떠 있는 탭 막대가 홈 표시줄에 가리지 않게 한다
import { Device, SafeArea } from '@apps-in-toss/web-framework';

const setBottom = (insets) => {
  const px = insets && Number(insets.bottom) > 0 ? Number(insets.bottom) : 0;
  document.documentElement.style.setProperty('--toss-bottom', `${px}px`);
};

try {
  Promise.resolve(SafeArea.get()).then(setBottom).catch(() => {});
  SafeArea.subscribe({ onEvent: setBottom });
} catch (_) {
  // 토스 밖(로컬 브라우저)에선 없을 수 있다 — env(safe-area-inset-bottom)만 쓴다
}

// SDK 3.10: 최상위 openURL·SafeAreaInsets는 옛 이름(deprecated·v2 별칭) → Device.openURL·SafeArea
window.TossBridge = { openURL: (url) => Device.openURL(url) };
