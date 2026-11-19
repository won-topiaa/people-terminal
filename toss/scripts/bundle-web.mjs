// web/의 화면 파일을 토스 미니앱 묶음(dist/)으로 옮기고 토스 모드를 켠다. vite가 먼저 dist/bridge.js를 만든다.
//   TOSS_API=https://workersterminal.com/ node scripts/bundle-web.mjs
// 토스 모드(toss-config.js): 휴대폰 화면만·밝은 화면·우리 머리줄/전체 보기 숨김·아파트 지표 뺌·바깥 링크는 openURL,
// API는 TOSS_API 주소로 부른다(토스 화면은 https://<appName>.apps.tossmini.com에서 열려 상대 주소가 우리 서버가 아니다).
import { copyFileSync, readFileSync, writeFileSync, existsSync } from 'node:fs';

const WEB = new URL('../../web/', import.meta.url);
const DIST = new URL('../dist/', import.meta.url);
const API = process.env.TOSS_API || 'https://workersterminal.com/';
if (!/^https:\/\/[^/]+\/$/.test(API) && !/^http:\/\/localhost:\d+\/$/.test(API)) {
  throw new Error(`TOSS_API는 https://도메인/ 꼴이어야 합니다(로컬 시험만 http://localhost:포트/): ${API}`);
}
if (!existsSync(new URL('bridge.js', DIST))) throw new Error('dist/bridge.js가 없습니다 — vite build를 먼저');

// 회사용 위장 화면·휴대폰 미리보기(iframe)·개인정보처리방침은 묶지 않는다(방침은 서버 주소로 링크)
const FILES = ['common.js', 'app.js', 'mobile.js', 'etf.js', 'style.css', 'mobile.css', 'favicon.svg', 'apple-touch-icon.png'];
for (const f of FILES) copyFileSync(new URL(f, WEB), new URL(f, DIST));

const HEAD = '<script src="toss-config.js"></script>\n<script src="bridge.js"></script>\n</head>';
for (const page of ['index.html', 'etf.html']) {
  let html = readFileSync(new URL(page, WEB), 'utf8');
  html = html
    .replace(/^<script>try\{var m=localStorage\.getItem\("pt\.disguise"\).*<\/script>\n/m, '')
    .replace('<link rel="stylesheet" href="disguise.css">\n', '')
    .replace('<script src="disguise.js"></script>\n', '');
  if (html.includes('src="disguise.js"') || html.includes('href="disguise.css"')) throw new Error(`${page}: 위장 화면 태그를 못 뺐습니다`);
  if (!html.includes('</head>')) throw new Error(`${page}: </head>가 없습니다`);
  writeFileSync(new URL(page, DIST), html.replace('</head>', HEAD));
}

writeFileSync(new URL('toss-config.js', DIST), `// bundle-web.mjs가 만든다. 화면 코드보다 먼저 읽힌다.
window.PT_TOSS = true;
window.PT_API = ${JSON.stringify(API)};
document.documentElement.classList.add("toss");
document.documentElement.dataset.theme = "light"; // 토스 미니앱은 밝은 화면 기준
`);
console.log(`dist/ 준비 끝 · API ${API}`);
