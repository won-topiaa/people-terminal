# worker's terminal — 앱인토스 미니앱 (웹뷰, SDK 3.x)

화면은 `web/`의 **휴대폰 화면 그대로**다. 새로 짜지 않고, 묶을 때 '토스 모드'만 켠다.
시세·뉴스는 공개 서버(`https://workersterminal.com/api/…`)에서 받는다.

## 묶는 방법

```bash
cd toss
npm install
npm run build
```

- `npm run build` = `vite build`(토스 SDK 다리 `src/bridge.js` → `dist/bridge.js`)
  → `scripts/bundle-web.mjs`(web/ 화면 복사 + 토스 모드) → `ait build`(`workers-terminal.ait`)
- 서버 주소는 `TOSS_API`(기본 `https://workersterminal.com/`). 끝에 `/`를 붙인다.
- 로컬 시험: `npm run dev` → http://localhost:5174 (로컬 서버 http://localhost:8787 을 부른다.
  토스 SDK는 토스 앱 밖이라 "웹뷰 환경이 아니에요" 오류를 한 번 내는데 정상이다)
- SDK 3.x에는 샌드박스 앱이 없다. 실기기 시험은 콘솔에 올린 뒤 QR(`intoss-private://…`)로 한다.

## 올리기

```bash
npx ait deploy -m "메모"
```

- `ait`는 전역이 아니다. 반드시 `npx ait`.
- 키는 `~/.ait/credentials`의 저장된 프로필을 쓴다. 키를 바꿀 땐 `npx ait token remove` 먼저.
- 콘솔에 올린 뒤 **토스 앱에서 QR로 한 번 이상 열어 봐야** 검토 요청을 할 수 있다. 검토는 영업일 3~7일.

## 토스 모드가 바꾸는 것 (출시 기준 때문)

| 바뀌는 것 | 이유 |
|---|---|
| 휴대폰 화면만(PC 판·전체 보기·간단히 보기 버튼 숨김) | 토스 뒤로가기와 자체 뒤로가기를 함께 보이면 안 됨 |
| 우리 머리줄(로고·이름·시계·테마 버튼) 숨김 | 이름·로고는 토스 내비게이션 바가 보여 줌. 자체 로고 추가 불가 |
| ETF 섹터 쪽의 `← 터미널` 숨김 | 위와 같음(뒤로가기는 토스 바) |
| 밝은 화면 고정 | 미니앱은 라이트 모드 기준 |
| 첫 연결이 안 되면 3·5·8·12초 뒤, 그다음 15초마다 다시(화면에 안내). 요청은 8초에 끊음 | 묶음엔 data/*.json이 없다. 배포·터널 재시작 중에 열어도 멈추지 않게 |
| 바깥 CDN 글꼴(Pretendard) 안 묶음 → 기기 기본 글꼴. 숫자 글꼴 JetBrains Mono(OFL)는 라틴 40KB만 묶음 안에(`fonts.css`, npm `@fontsource-variable/jetbrains-mono`). `<head>`에 바깥 주소가 남으면 묶기 실패 | 2026-11-20 첫 검수 반려: '앱 스킴 접속 불가' · '최초 접속 20초 초과'. 화면을 막는 바깥 스타일시트가 원인 후보 |
| 맨 아래 '더 자세히 보기 · workersterminal.com'(토스에서만) | 웹·PC의 전체 터미널로 가는 길. 바깥 링크라 openURL |
| 맨 아래 '개인정보처리방침'은 서버 주소로(`Device.openURL`) | 방침 페이지는 묶지 않는다. 문의(이메일 선택)를 받아서 방침 링크를 화면에 둠 |
| 아파트 공포탐욕지수 칸·지표 뺌 | 부동산(시세 조회 포함) 앱 입점 한시 제한 |
| 바깥 링크는 `Device.openURL` | 웹뷰에서 새 창 링크가 막히거나 미니앱을 덮어씀 |
| 회사용 위장 화면 안 묶음 | 토스 안에선 쓸 일 없음 |
| 모든 탭 맨 아래 "정보 제공용이며 투자 권유가 아닙니다" | 투자 정보 앱(이평선 레이더와 같게). 웹에도 있음 |

종목 추천·매수/매도 신호·투자 전략 안내는 원래 없다(서비스 오픈 정책 3-6 투자 자문 금지).
AI 요약(공개 서버는 Vertex Gemini)이 켜져 있다. 생성형 AI 표시: 브리핑 'AI 요약', 뉴스 탭(국내 이슈·해외 기사)은 제목 옆 'AI' 표시,
AI 글이 있으면 모든 탭 맨 아래에 "AI 표시 글은 생성형 AI(Google Gemini)가 … 틀릴 수 있습니다" 안내. AI 글이 새로 생기는 자리를 늘리면 표시도 같이.

## 서버 쪽 전제

- 공개 서버: GCE `workers-terminal`(서울), `scripts/cloud.sh` (저장소 README의 '공개 서버')
- CORS: `server.py`의 `TOSS_APP`(= `apps-in-toss.config.ts`의 `appName`)으로
  `https://workers-terminal.{apps,private-apps,web,private-web}.tossmini.com`만 허용한다.
- HTTPS만 된다(토스 앱이 HTTP API를 막는다).

## 콘솔 등록 정보 (2026-11-20 앱 초안 만듦 · 워크스페이스 '아무래도 가능하다')

| 항목 | 값 |
|---|---|
| appName | `workers-terminal` — **한 번 정하면 못 바꾼다.** 여기·`server.py` `TOSS_APP`과 같아야 함 |
| 앱 유형 | 비게임 (못 바꿈) |
| 한국어 앱 이름 | 워커스 터미널 (최대 10자라 "worker's terminal"은 안 들어감. 나중에 바꿀 수 있음) |
| 영어 앱 이름 | Workers Terminal (띄어쓰기 빼고 15자까지) |
| 부제 | 출퇴근길 3분 주식 시장 브리핑 (20자까지) |
| 카테고리 | 금융 > 투자 > 종목·시장 정보 |
| 사용 연령 | 만 19세 이상 (콘솔이 정함) |
| 앱 로고 | `store/icon-600.png` (600×600 PNG, 배경색 있음, 모서리 직각). 다크모드 로고는 안 올림(원래 어두운 바탕) |
| 스크린샷 | 'AI로 자동으로 채우기'(검토 때 토스가 찍음) |
| 검색 키워드 | 주식·증시·코스피·나스닥·공포탐욕지수·시황·환율·해외증시·반도체·주식뉴스 |
| 주요 기능(3개까지) | 오늘의 3줄 브리핑 / 공포탐욕지수 / 해외 기사 한국어 번역 (영어는 단어마다 첫 글자 대문자) |
| 고객 문의 | wontopiaaa@gmail.com |
| 개인정보처리방침 | `https://workersterminal.com/privacy.html` (앱 안 맨 아래 링크) |
| 첫 번들 | 20261120-1 (콘솔에서 .ait 파일 올림, 빌드 몇 분) |
| 확인 체크 5개·검토 요청 | 운영자가 직접(인허가·책임 확인) |
