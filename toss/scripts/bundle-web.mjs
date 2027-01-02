// web/의 화면 파일을 토스 미니앱 묶음(dist/)으로 옮기고 토스 모드를 켠다. vite가 먼저 dist/bridge.js를 만든다.
//   TOSS_API=https://workersterminal.com/ node scripts/bundle-web.mjs
// 토스 모드(toss-config.js): 휴대폰 화면만·밝은 화면·우리 머리줄/전체 보기 숨김·아파트 지표 뺌·바깥 링크는 openURL,
// API는 TOSS_API 주소로 부른다(토스 화면은 https://<appName>.apps.tossmini.com에서 열려 상대 주소가 우리 서버가 아니다).
import { copyFileSync, readFileSync, writeFileSync, existsSync, mkdirSync } from 'node:fs';

const WEB = new URL('../../web/', import.meta.url);
const DIST = new URL('../dist/', import.meta.url);
const API = process.env.TOSS_API || 'https://workersterminal.com/';
if (!/^https:\/\/[^/]+\/$/.test(API) && !/^http:\/\/localhost:\d+\/$/.test(API)) {
  throw new Error(`TOSS_API는 https://도메인/ 꼴이어야 합니다(로컬 시험만 http://localhost:포트/): ${API}`);
}
if (!existsSync(new URL('bridge.js', DIST))) throw new Error('dist/bridge.js가 없습니다 — vite build를 먼저');

// 회사용 위장 화면·휴대폰 미리보기(iframe)·개인정보처리방침은 묶지 않는다(방침은 서버 주소로 링크)
const FILES = ['i18n.js', 'common.js', 'app.js', 'mobile.js', 'ask.js', 'etf.js', 'stock.js', 'guide.js', 'groups.js', 'research.js', 'trade-map.js', 'research-trade.js', 'trade-map.svg', 'trade-map-light.svg', 'style.css', 'mobile.css', 'favicon.svg', 'apple-touch-icon.png'];
for (const f of FILES) copyFileSync(new URL(f, WEB), new URL(f, DIST));

// 숫자 글꼴(JetBrains Mono, OFL)은 묶음 안에 넣는다. 웹은 jsdelivr에서 받지만 토스 묶음은 <head>에 바깥 주소를 둘 수 없다.
// 라틴 글자(숫자·영문·기호)만 40KB. 한글은 기기 기본 글꼴로 넘어간다. font-display: swap이라 첫 화면을 막지 않는다
const FONT = new URL('../node_modules/@fontsource-variable/jetbrains-mono/', import.meta.url);
if (!existsSync(new URL('index.css', FONT))) throw new Error('JetBrains Mono 글꼴이 없습니다 — toss/에서 npm install을 먼저');
const latin = readFileSync(new URL('index.css', FONT), 'utf8').match(/\/\* jetbrains-mono-latin-wght-normal \*\/\s*(@font-face \{[^}]+\})/);
if (!latin) throw new Error('JetBrains Mono index.css에서 latin 글꼴 정의를 못 찾았습니다');
mkdirSync(new URL('fonts/', DIST), { recursive: true });
copyFileSync(new URL('files/jetbrains-mono-latin-wght-normal.woff2', FONT), new URL('fonts/jetbrains-mono-latin-wght-normal.woff2', DIST));
copyFileSync(new URL('LICENSE', FONT), new URL('fonts/JetBrainsMono-OFL.txt', DIST));
writeFileSync(new URL('fonts.css', DIST), `/* JetBrains Mono (SIL Open Font License 1.1, fonts/JetBrainsMono-OFL.txt) — bundle-web.mjs가 만든다 */\n${
  latin[1].replace('./files/', 'fonts/')}\n`);

// API 서버에 미리 연결(첫 요청의 DNS·TLS 시간을 화면 그리기와 겹친다)
const HEAD = `<link rel="preconnect" href="${API}" crossorigin>\n<script src="toss-config.js"></script>\n<script src="bridge.js"></script>\n</head>`;
for (const page of ['index.html', 'etf.html', 'stock.html', 'guide.html', 'groups.html', 'research.html']) {
  let html = readFileSync(new URL(page, WEB), 'utf8');
  html = html
    .replace(/^<script>try\{var m=localStorage\.getItem\("pt\.disguise"\).*<\/script>\n/m, '')
    .replace('<link rel="stylesheet" href="disguise.css">\n', '')
    .replace('<script src="disguise.js"></script>\n', '')
    .replace('<script src="workspace-nav.js"></script>\n', '')
    .replace('<script src="share-card.js"></script>\n', '')
    .replace(/^<script>if\(new URLSearchParams\(location\.search\)\.get\("view"\).*<\/script>\n/m, '')
    .replace(/<section class="landing" id="landing"[\s\S]*?<\/section>\n/, '')
    .replace(/<section class="desk-overview" id="deskOverview"[\s\S]*?<\/section>\n/, '')
    .replace('<script src="landing.js"></script>\n', '')
    // 바깥 CDN 글꼴(Pretendard, jsdelivr)은 묶지 않는다: 화면을 막는 스타일시트라 CDN이 느리거나 막힌 곳에선
    // 첫 화면이 그만큼 늦는다(2026-11-20 검수 반려 '최초 접속 20초 초과'). 토스 안에선 기기 기본 글꼴을 쓴다
    .replace(/^<link rel="preconnect" href="https:\/\/cdn\.jsdelivr\.net" crossorigin>\n/m, '')
    // 검색 노출용 언어별 주소(hreflang)는 웹에만(토스 <head>엔 바깥 주소를 두지 않는다)
    .replace(/^<link rel="alternate" hreflang="[^"]+" href="https:[^"]+">\n/gm, '')
    .replace(/^<link rel="stylesheet" href="https:\/\/cdn\.jsdelivr\.net\/[^"]+">\n/gm, '')
    // 숫자 글꼴은 묶음 안의 fonts.css로(위에서 만든다)
    .replace('<link rel="stylesheet" href="style.css">', '<link rel="stylesheet" href="fonts.css">\n<link rel="stylesheet" href="style.css">');
  if (html.includes('src="disguise.js"') || html.includes('href="disguise.css"')) throw new Error(`${page}: 위장 화면 태그를 못 뺐습니다`);
  if (/landing-on|id="landing"|src="(?:landing|workspace-nav)\.js"/.test(html)) throw new Error(`${page}: 웹 전용 작업 공간이 남았습니다`);
  if (/(src|href)="https?:\/\//.test(html.split('<body')[0])) throw new Error(`${page}: <head>에 바깥 주소가 남았습니다(첫 접속이 느려짐)`);
  if (!html.includes('</head>')) throw new Error(`${page}: </head>가 없습니다`);
  if (!html.includes('href="fonts.css"')) throw new Error(`${page}: 숫자 글꼴(fonts.css) 줄을 못 넣었습니다`);
  writeFileSync(new URL(page, DIST), html.replace('</head>', HEAD));
}

writeFileSync(new URL('toss-config.js', DIST), `// bundle-web.mjs가 만든다. 화면 코드보다 먼저 읽힌다.
window.PT_TOSS = true;
window.PT_API = ${JSON.stringify(API)};
document.documentElement.classList.add("toss");
document.documentElement.dataset.theme = "light"; // 토스 미니앱은 밝은 화면 기준
`);
console.log(`dist/ 준비 끝 · API ${API}`);
