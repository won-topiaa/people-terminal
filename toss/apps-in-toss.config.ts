import { defineConfig } from '@apps-in-toss/web-framework/config';

/**
 * worker's terminal 앱인토스 미니앱(웹뷰, SDK 3.x).
 * - appName은 앱인토스 콘솔에 등록한 값과 정확히 같아야 하고, 한 번 정하면 바꿀 수 없다.
 *   서버의 CORS 허용 목록(server.py TOSS_APP)도 이 이름으로 만든다.
 * - 앱 이름(표시)·로고는 콘솔의 앱 정보에서 정한다(3.x엔 brand 블록이 없다).
 * - 화면은 web/의 휴대폰 화면 그대로다. scripts/bundle-web.mjs가 dist/로 옮기고 토스 모드를 켠다.
 */
export default defineConfig({
  appName: 'workers-terminal',
  webView: {},
  permissions: [],
  webBundleDir: 'dist',
});
