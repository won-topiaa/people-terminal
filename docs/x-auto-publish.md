# @workersterminal X 자동 게시 파이프라인

`workersterminal.com`(people-terminal 공개 서버)이 후보 기사를 고르고, 피클이 280자 영문 요약을 써서
서버가 `@workersterminal` 계정으로 올린다. X API **검색**은 건마다 과금이라 쓰지 않고, 무료인 RSS·구글 뉴스로
후보를 모은다. 코드는 `terminal/x_publisher.py`, API는 `server.py`의 `/api/x/*` 두 개다.

**해외 우선(2026-12-07)**: 사장님 지시 "해외 기사를 집중적으로 분석해서 올리고 도저히 없으면 한국 기사로 올려"에 맞춰
해외 소스를 24개 피드로 넓히고, 후보마다 `origin`(global/korea)을 붙여 **global을 먼저, 그 안에서 점수 순**으로 놓는다.
korea 후보는 해외 후보가 하나도 없을 때만 쓰는 예비다. 한 번에 후보 12건까지 만든다.

```
[RSS · 구글 뉴스(무료)]  →  후보·점수·중복 제거·본문 발췌   ← terminal/x_publisher.py
        ↓  GET /api/x/candidates (Bearer X_RELAY_SECRET)
[피클 check.sh 2시간마다(하루 12번)]  →  올릴 것이 있고 한도가 남으면 피클을 깨움
        ↓  피클이 기사 발췌를 읽고 280자 영문 요약 작성(끝에 Sources: 언론사명)
        ↓  POST /api/x/publish
[X API v2 POST /2/tweets, OAuth 2.0 사용자 토큰]  →  이력·오늘 수는 /opt/workers-terminal/cache/x/publish.json
```

## 1. 서버에 넣는 설정

1. **X 앱 키 발급** — <https://console.x.com>에 **@workersterminal로 로그인**한 채로 → 앱 → *Keys & Tokens*
   - **2026-12-01 이후 만든 앱은 OAuth 1.0a를 쓸 수 없다**(콘솔 안내). 그래서 OAuth 2.0 사용자 토큰으로 올린다.
   - *사용자 인증 설정*: 앱 유형 **웹 앱, 자동화 앱 또는 봇**(기밀 클라이언트), 권한 읽기 및 쓰기,
     콜백 `http://127.0.0.1:8976/callback`(콘솔에서 토큰을 바로 만들므로 실제로는 쓰지 않음), 웹사이트 `https://workersterminal.com`.
     저장하면 나오는 **클라이언트 ID**(`X_CLIENT_ID`)·**클라이언트 시크릿**(`X_CLIENT_SECRET`)을 받아 둔다.
   - *액세스 토큰 → 생성*: 범위는 `tweet.read`·`tweet.write`·`users.read` + **갱신 토큰 포함(offline.access)**만.
     여기서 나오는 **갱신 토큰**을 `X_OAUTH2_REFRESH_TOKEN`에 넣는다(액세스 토큰은 2시간짜리라 넣지 않는다).
   - 서버는 갱신 토큰으로 액세스 토큰을 받아 쓰고, X가 갱신 때마다 새로 주는 갱신 토큰을
     `/opt/workers-terminal/cache/x/oauth2.json`(0600)에 남긴다. 옛 갱신 토큰은 X가 바로 죽이므로
     **같은 갱신 토큰을 맥과 서버 두 곳에서 쓰지 않는다**(맥에서 이 `.env`로 서버를 띄우면 서버 쪽이 끊긴다).
     갱신 토큰은 6개월 안 쓰면 끝난다. 끊기면 게시가 503(`X 토큰 갱신 실패`)으로 돌아오니 콘솔에서 토큰을 다시 만들어
     `.env`의 `X_OAUTH2_REFRESH_TOKEN`만 바꾸고 `scripts/cloud.sh env`(값이 바뀌면 서버가 저장본을 버리고 새 값부터 쓴다).
   - 예전 앱이면 OAuth 1.0a 네 개(`X_API_KEY`·`X_API_SECRET`·`X_ACCESS_TOKEN`·`X_ACCESS_TOKEN_SECRET`)도 받는다. 둘 다 있으면 OAuth 2.0.
2. **피클이 쓸 열쇠 하나** — 피클이 이 서버에만 보내는 토큰. X 키와 별개다.
   ```bash
   python3 -c "import secrets;print(secrets.token_urlsafe(32))"   # → X_RELAY_SECRET
   ```
3. **`.env`에 적고 올린다** (저장소에는 올리지 않는다)
   ```
   X_RELAY_SECRET=...
   X_CLIENT_ID=...
   X_CLIENT_SECRET=...
   X_OAUTH2_REFRESH_TOKEN=...
   X_DAILY_LIMIT=12       # 하루 상한. KST 날짜 기준, 6~24만 받는다(기본 12)
   ```
   ```bash
   scripts/cloud.sh env      # 허용 키(ECOS·DART·ANTHROPIC·X_* 등)만 골라 서버 .env를 통째로 바꾸고 다시 켬(640 root:terminal)
   scripts/cloud.sh deploy   # 이 브랜치를 합친 뒤 코드도 올린다
   ```
4. **확인**
   ```bash
   curl -s https://workersterminal.com/api/health | python3 -c "import json,sys;print(json.load(sys.stdin)['x'])"
   # {'enabled': True, 'configured': True, 'auth': 'oauth2', 'date': '2026-12-05', 'posted': 0, 'limit': 12, 'remaining': 12, 'last_at': None}

   curl -s https://workersterminal.com/api/x/candidates \
        -H "Authorization: Bearer $X_RELAY_SECRET" | python3 -m json.tool | head -40
   ```
   `enabled`는 `X_RELAY_SECRET`이, `configured`는 X 키(OAuth 2.0 세 개 또는 OAuth 1.0a 네 개)가 다 있는지, `auth`는 쓰는 인증을 뜻한다. 둘 다 `true`여야 실제 게시가 된다.

## 2. API

두 API 모두 `Authorization: Bearer <X_RELAY_SECRET>`가 필요하다. `X_RELAY_SECRET`이 없으면 **503**(자동 게시 꺼짐),
토큰이 틀리면 **401**. 이 값이 없을 때 다른 화면·API는 예전과 똑같이 동작한다.

### `GET /api/x/candidates?limit=12`

`limit`은 1~15(기본 12, 넘는 요청은 422). 응답 후보는 많아야 `LIMIT`(12)건이다.

```json
{
  "ok": true,
  "at": "2026-12-05T00:49:36+09:00",
  "wake": true,
  "status": {"date": "2026-12-05", "limit": 8, "posted": 3, "remaining": 5,
             "last_at": "2026-12-04T22:10:04+09:00", "next_at": "2026-12-04T22:40:04+09:00",
             "min_gap_minutes": 30, "wait": null, "enabled": true, "configured": true},
  "candidates": [
    {
      "story_id": "3f9c1a7b2d40",
      "title": "Neoclouds, chip stocks plunge as WSJ reports OpenAI revenue weakness",
      "source": "CNBC",
      "origin": "global",
      "also": ["Chosunbiz", "theoptimist.news"],
      "outlets": 3, "cross": true, "score": 15.0,
      "published": "2026-12-04T23:40+09:00",
      "tickers": ["NVDA"], "summary": "…RSS 요약(있으면)…",
      "url": "https://www.cnbc.com/2026/12/04/…",
      "links": [{"source": "CNBC", "url": "https://www.cnbc.com/…"},
                {"source": "theoptimist.news", "url": "https://news.google.com/rss/articles/…"}],
      "excerpts": [{"source": "CNBC", "url": "https://www.cnbc.com/…", "chars": 1015,
                    "paywalled": false, "text": "Neoclouds and semiconductor stocks fell sharply…"}]
    }
  ],
  "errors": ["Reuters: Timeout"]
}
```

- `wake`: 후보가 있고, 오늘 한도가 남았고, 최소 간격(30분)도 지났을 때만 `true`. **피클은 이 값이 `true`일 때만 깨어난다.**
- `candidates`: 최대 12건. **`origin`이 `global`인 후보가 먼저**(그 안에서 점수 순), 그다음 `korea` 후보(해외 후보가 없을 때만 나온다).
  같은 사건을 여러 곳이 다룬 기사는 묶어서 한 건으로 센다(`outlets`·`also`).
- `origin`: 그 이야기를 다룬 언론사가 **모두** 한국 언론 영문판(`krnews.FEEDS` — 연합 영문·코리아헤럴드·코리아타임스·KED Global·BusinessKorea)일 때만 `korea`,
  아니면 `global`이다. 로이터·CNBC가 다룬 한국 관련 뉴스도 해외 보도라 `global`이다.
- `excerpts`: 직접 RSS를 주는 언론사(CNBC·BBC·가디언·마켓워치·테크크런치·연합 영문·코리아헤럴드 등)의 **본문 앞부분 1,200자**.
  구글 뉴스 주소는 자바스크립트로 넘겨 서버가 본문을 못 읽으므로, 그런 기사만 있는 이야기는 `excerpts: []`로 온다.
  상위 후보부터 최대 8건(이야기마다 2건까지)의 본문을 병렬로 읽는다(한 건 8초 제한).
  그때는 피클이 기사 제목으로 원문을 찾아 읽는다.
- 후보 모음은 10분 재사용한다(피클이 두 시간에 한 번 불러도 바깥 출처는 한 번씩만 부른다).

### `POST /api/x/publish`

```json
{"text": "KOSPI closed up 1.2% on chip gains…\n\nSources: Reuters, Yonhap",
 "story_id": "3f9c1a7b2d40", "sources": ["Reuters", "Yonhap"], "dry_run": false}
```

| 필드 | 설명 |
| --- | --- |
| `text` | 올릴 영문 글. 280자(X는 URL을 23자로 센다). 이모지 금지, URL 금지, 끝에 `Sources: 언론사명` 줄 필수 |
| `story_id` | 후보의 `story_id`(또는 `topic_key`). 같은 이야기를 두 번 올리지 않게 이력에 남긴다 |
| `sources` | 글의 `Sources:` 줄과 대조만 한다(다르면 경고로 돌려준다) |
| `dry_run` | `true`면 게시·기록 없이 판정만. 남은 한도·간격·중복에 걸릴지(`would_block`)까지 보여 준다 |

응답(성공): `{"ok": true, "dry_run": false, "id": "1900…", "weighted_length": 214, "warnings": [], "status": {…}}`

오류는 `{"ok": false, "error": "이유"}`로 온다.

| 코드 | 뜻 |
| --- | --- |
| 400 | 글 검사 실패(280자 초과·이모지·URL·`Sources:` 줄 없음) — 고쳐서 다시 보낸다 |
| 401 | Bearer 토큰이 틀림 |
| 409 | 이미 올린 이야기(`story_id` 또는 기사 주소가 이력에 있음) |
| 429 | 오늘 한도(기본 12건)를 다 썼거나 마지막 게시에서 30분이 안 지남 — 다음 시간에 |
| 502 | X가 거절(권한·중복 글·지출 한도) 또는 응답 없음 — `error`에 X가 준 이유가 들어 있다 |
| 503 | `X_RELAY_SECRET`(꺼짐) 또는 X 키 네 개 중 빠진 것 |

## 3. 피클 쪽 (2시간마다 · 하루 12번)

`scheduled-action`의 `check.sh`는 아래처럼 **후보가 있고 한도가 남았을 때만 0으로 끝나** 피클을 깨운다.

```bash
#!/bin/bash
# 2시간마다(하루 12번): 올릴 만한 후보가 있으면 0, 없으면 1
out=$(curl -sf --max-time 30 https://workersterminal.com/api/x/candidates \
      -H "Authorization: Bearer $X_RELAY_SECRET") || exit 1
python3 - "$out" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
sys.exit(0 if d.get("wake") else 1)
PY
```

깨어난 피클이 지킬 것:

1. `candidates`의 `excerpts`를 읽고, 없으면 `links`·`title`로 원문을 찾아 읽는다. **본문에서 확인한 사실만** 쓴다.
2. 영문 280자 이내. 매수·매도 권유, 전망 단정, 이모지 없이. 끝에 `Sources: Reuters, CNBC`(URL 없이).
3. `POST /api/x/publish`에 `text`·`story_id`·`sources`를 보낸다. 먼저 `dry_run: true`로 한 번 보내 검사·한도를 확인하면 안전하다.
4. 400이면 글을 고쳐 한 번 더, 409·429면 그 시간은 쉰다. 502면 `error`를 남기고 다음 시간에 다시.

## 4. 점수와 거르기 (운영자가 알면 좋은 것)

- **소스**: `terminal/world.py`의 `FEEDS` 24개 — 공개 RSS(CNBC 종합·증시·경제·기술·세계, BBC, 가디언, 마켓워치, 테크크런치 AI)
  + 구글 뉴스 `site:` 검색(로이터 5종[증시·연준·반도체·관세·원자재], AP 2종, 야후 파이낸스, 야후 경유 블룸버그, 닛카이 아시아, 코인데스크)
  + 주제 검색(유럽·중국·일본 증시, 빅테크 실적). 여기에 한국 언론 영문판 5곳(`terminal/krnews.py`)과 한국 관련 구글 뉴스 3개가 더해진다.
  피드는 20개씩 병렬로 받는다(`world.FETCH_WORKERS`).
- **해외 우선**: 후보마다 `origin`(global/korea)을 붙여 **global 후보를 먼저**, 그 안에서 점수 내림차순, 그다음 korea 후보 순으로 정렬한다.
  korea 후보는 해외 후보가 전혀 없을 때만 쓰이는 예비다(점수·`MIN_SCORE`·중복 제거·교차 보도 규칙은 그대로다).
- **거르기**: 12시간이 지난 기사, 시각을 모르는 기사, 한국어 제목, 유료(CNBC Pro 등)와 'Buy it now'·'애널리스트 콜' 같은
  투자 권유형 제목은 후보에서 뺀다. 최근 48시간 안에 올린 이야기(`story_id`·기사 주소·제목 낱말 2개 이상 겹침)도 뺀다.
- **점수** = `3 × (함께 다룬 언론사 수 − 1)` + 증시 낱말 무게(`terminal/world.py`의 `TERMS`) + 최신성(3시간 안 +2, 6시간 안 +1)
  + 티커(`$NVDA`·제목의 큰 종목 이름, 개당 2점·최대 4점) + 대표가 통신사·주요 언론사면 1점. 한 곳만 다룬 기사는 −1점.
  이 점수가 4.5 미만이면 후보에서 뺀다. 같은 이야기에서 대표 기사는 통신사·주요 언론사(Reuters·AP·CNBC·연합 영문 등)를 우선한다.
- **한도**: `X_DAILY_LIMIT`(기본 12, 6~24). KST 날짜로 센다. 글 사이 최소 30분. `check.sh`가 두 시간에 한 번이라 실제로는
  두 시간에 최대 1건, 하루 12건(2시간 간격) 안쪽이다.
- **이력**: `TERMINAL_CACHE/x/publish.json`(`/opt/workers-terminal/cache/x/publish.json`, 2주 보관). 배포해도 남는다.
  지우면 한도와 중복 기억이 같이 사라지니 지우지 않는다. `cat`으로 오늘 올린 글을 볼 수 있다(글 전문이 들어 있다).

## 5. 비용·주의

- **X API는 무료 등급에서 쓰기가 막혀 있다.** 게시는 Basic 이상 또는 종량 과금이 필요하고, 계정에 **월 지출 한도(spend cap)**가
  걸려 있으면 502와 함께 `Your monthly spend cap has been reached` 같은 이유가 돌아온다. 2026-12-05 현재 @workersterminal 연결은
  읽기 한도가 이미 소진된 상태라, 게시 전에 console.x.com에서 요금제·지출 한도를 먼저 확인한다.
- 280자를 넘기면 400으로 돌려주므로 잘린 글이 올라가지 않는다.
- 실패·성공 기록은 `scripts/cloud.sh log 50`(서버 기록)과 위 이력 파일에서 본다. 게시 로그는 `X 게시 완료 <id> …`로 남는다.
- 이 기능은 `X_RELAY_SECRET`을 지우면 통째로 꺼진다(503). 화면·다른 API에는 영향이 없다.
