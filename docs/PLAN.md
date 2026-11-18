# 📊 출퇴근 3분 브리핑 주식 터미널 기획 및 설계서

## 1. 프로젝트 배경 및 핵심 컨셉

### 1.1 기획 배경
* **기존 금융 터미널의 한계:** Bloomberg, Koyfin, TradingView 및 CLI 기반 터미널(OpenBB 등)은 전문가와 퀀트 중심으로 설계되어 있어, 일반 직장인이 출퇴근길에 가볍게 시장 흐름을 파악하기에는 정보 과부하가 심함.
* **타겟 유저의 니즈:** 일반 투자자는 20개의 보조지표나 복잡한 재무제표보다 **"오늘 내 계좌와 시장이 왜 움직였는지, 오늘 밤엔 무엇을 봐야 하는지"**를 한눈에 이해하고 싶어 함.

### 1.2 핵심 컨셉: "출퇴근 3분 브리핑 터미널"
* **Push + Glance (떠먹여 주는 대시보드):** 사용자가 데이터를 직접 파고드는(Pull) 대신, 핵심 시황과 뉴스를 한 화면에서 직관적으로 브리핑.
* **숫자 → 맥락 번역기:** 단순 수치(환율, 국채금리, 지수) 나열이 아닌, *"미 10년물 국채금리 급등 → 빅테크 기술주 차익실현 부담"*처럼 원인과 결과를 쉬운 일상 언어로 해설.
* **모바일 퍼스트 & 한 화면 완결성:** 지하철에서는 한 손 스크롤로 3분 안에 읽히고, 회사 PC에서는 한 화면에 깔끔하게 띄워둘 수 있는 카드형 레이아웃.

---

## 2. 전문가용 터미널 vs 출퇴근 라이트 터미널 비교

| 구분 | 기존 전문가용 터미널 (GUI / CLI) | 일반인 친화적 출퇴근 터미널 |
| :--- | :--- | :--- |
| **정보 밀도** | 한 화면에 차트·표·호가창 10개 이상 배치 | 여백이 충분한 카드형 UI, 핵심 지표 5~6개 집중 |
| **차트 방식** | 캔들차트, 이동평균선, 거래량, RSI 등 보조지표 | 최근 1주/1개월 추세를 직관적으로 보여주는 **스파크라인(선 차트)** |
| **용어 처리** | 금융·경제 전문 용어 그대로 노출 | 용어 옆에 쉬운 한 줄 해석 제공 (예: *VIX = 시장 공포지수*) |
| **뉴스 소비** | 실시간 속보 단순 나열 (중복 기사 다수) | 동일 이슈를 하나로 묶은 **뉴스 클러스터링 + 종목 태그** |
| **개인화** | 복잡한 재무·기술적 조건식 스크리너 | 내 관심 종목 5개 등록 시 관련 뉴스·수급만 상단 요약 |

---

## 3. 메인 화면 구성 (4대 핵심 모듈)

접속 시간대에 따라 상단 상태 배지와 브리핑 모드가 자연스럽게 전환됩니다.
* `[06:30~09:00 출근 브리핑: 미 증시 마감]` → `[09:00~15:30 장중 LIVE: 국내 증시 진행 중]` → `[15:50~ 퇴근 브리핑: 국내 증시 마감]`

### ① 상단: 오늘의 시장 날씨 & AI 3줄 요약
* **시장 온도계 (0~100):** 공포·탐욕 지수를 변형하여 직관적인 날씨/상태 라벨로 표시 (예: *과열 주의*, *숨고르기 장세*, *반도체 훈풍*).
* **시간대별 AI 3줄 요약:**
  * **출근 모드:** 간밤의 미국 증시(나스닥·S&P500) 결과 + 주도 섹터 + 핵심 원인 3줄 요약.
  * **장중 모드:** 국내 증시 실시간 흐름 및 외국인·기관 수급 특징 요약.
  * **퇴근 모드:** 코스피·코스닥 마감 시황 + 외국인·기관 확정 수급 + 당일 주도 테마 3가지.

### ② 중단: 4대 핵심 매크로 카드 & 미니 히트맵
* **4대 매크로 카드:** 원/달러 환율, 미국 10년물 국채금리, WTI 유가, 비트코인 시세와 함께 **"이 수치가 오르면 오늘 증시에 어떤 영향인지"** 한 줄 툴팁 제공.
* **라이트 섹터 히트맵:** 수백 개 종목 대신 시장 대표 대장주 15~20개만 타일로 배치해, 초록/빨강 색상 비중만으로 오늘 시장 분위기를 즉시 파악.

### ③ 하단: 클러스터링 뉴스 큐레이션
* 쏟아지는 중복 속보를 AI로 묶어 **상위 3~5개 핵심 이슈**만 대표 헤드라인과 2문장 요약으로 노출.
* 각 뉴스 카드 하단에 `[#반도체]`, `[#엔비디아]`, `[#금리인하]` 등 **관련 섹터·종목 태그**를 부착해 시세와 뉴스를 직접 연결.

### ④ 우측/하단 고정: 오늘의 체크포인트 (라이트 경제 캘린더)
* 자잘한 지표를 제외하고 시장에 실질적 충격을 주는 **중요도 별 3개 이벤트(FOMC, CPI, 고용보고서, 빅테크 실적 등)**만 D-Day 카운트다운 형태로 노출.

---

## 4. 하이브리드 데이터 갱신 아키텍처 (실시간 + 배치 + 트리거)

출퇴근 시간뿐만 아니라 **장중 언제 접속해도 살아있는 터미널**처럼 작동하면서, **LLM API 비용은 최소화**하기 위해 데이터 성격에 따라 갱신 주기를 3단계로 이원화합니다.

| 데이터 영역 | 갱신 주기 | 작동 방식 및 비용 최적화 전략 |
| :--- | :--- | :--- |
| **1. 지수·환율·미니 히트맵** | **실시간 ~ 1분 주기** | 백엔드가 1분마다 시세 API(KIS, Yahoo 등)를 호출해 인메모리/DB에 캐싱. 유저가 장중 언제 접속해도 LLM 비용 없이 실시간 시세 반영. |
| **2. 뉴스 클러스터링** | **30분 ~ 1시간 주기** | 장중 쏟아지는 속보를 30분 단위로 수집·그룹화하여 주요 헤드라인과 태그만 가볍게 교체. |
| **3. AI 3줄 브리핑·시장 날씨** | **일 3회 정기 배치 + 급변 시** | 출근(06:30)·점심(12:00)·퇴근(15:50) 정기 생성에 더해, **장중 시장 급변 시에만 이벤트 트리거**로 추가 AI 요약 실행. |

### 💡 장중 생동감을 유지하는 핵심 설계 포인트
1. **시세 캐싱(Caching)을 통한 무제한 실시간 뷰:** 유저 1,000명이 동시 접속해도 각자 외부 API를 호출하지 않고, 서버가 1분 주기로 갱신해 둔 캐시 데이터를 즉시 반환(0.1초 이내 로딩).
2. **돌발 장세 감지 트리거 (Event-Driven AI 갱신):** 장중 코스피·코스닥이 **$\pm 1.5\%$ 이상 급등락**하거나 **외국인 순매도/순매수가 5,000억 원을 돌파**하는 등 임계치 도달 시 자동으로 AI 파이프라인을 가동해 `[10:45 긴급 업데이트]` 브리핑으로 상단 교체.

---

## 5. 데이터 수집 및 AI 요약 파이프라인 상세 설계

### 5.1 데이터 소스 (Data Ingestion)
* **글로벌 지수 및 매크로:** Python `yfinance` (S&P 500, 나스닥, VIX, 미 10년물 국채금리, 원/달러 환율, WTI 유가 등)
* **국내 증시 시세 및 수급:** 한국투자증권(KIS Developers) REST API 또는 `pykrx`, `FinanceDataReader` (코스피·코스닥 지수, 투자자별 매매동향, 시총 상위주 등락률)
* **뉴스 수집:** Google News RSS 및 네이버 금융 주요 뉴스 크롤링
* **경제 일정:** 주요 거시경제 캘린더 주 1회 배치 수집

### 5.2 파이프라인 핵심 구현 코드 (Python + Gemini Structured Output)

```python
import yfinance as yf
import feedparser
from pydantic import BaseModel, Field
from typing import List
from google import genai

# 1. 프론트엔드 위젯 바인딩용 고정 JSON 스키마 정의
class MacroIndicator(BaseModel):
    name: str = Field(description="지표명 (예: 원/달러 환율, 미 10년물 국채금리)")
    value: str = Field(description="현재 수치")
    change: str = Field(description="전일 대비 등락폭 및 등락률")
    easy_comment: str = Field(description="초보자를 위한 한 줄 해석 (예: 금리 상승으로 기술주에 부담)")

class NewsCluster(BaseModel):
    headline: str = Field(description="중복 기사를 하나로 묶은 대표 헤드라인")
    summary: str = Field(description="핵심 내용 1~2문장 요약")
    related_tags: List[str] = Field(description="관련 섹터 및 종목 태그 (예: ['#반도체', '#엔비디아'])")

class CommuterBriefing(BaseModel):
    mode: str = Field(description="MORNING(출근-미국장), LIVE(장중), EVENING(퇴근-한국장)")
    market_temperature: int = Field(description="0(극도의 공포) ~ 100(극도의 과열) 사이 시장 온도")
    weather_label: str = Field(description="직관적인 시장 상태 라벨 (예: '숨고르기 장세', '반도체 훈풍')")
    three_line_summary: List[str] = Field(description="출퇴근길 3줄 핵심 브리핑 (원인+결과 포함)")
    macro_cards: List[MacroIndicator]
    top_news: List[NewsCluster]

# 2. 주요 시세 및 매크로 데이터 수집 함수
def fetch_market_snapshot() -> str:
    tickers = {
        "S&P 500": "^GSPC",
        "나스닥": "^IXIC",
        "VIX(공포지수)": "^VIX",
        "미 10년물 금리": "^TNX",
        "원/달러 환율": "KRW=X",
        "WTI 유가": "CL=F",
        "엔비디아": "NVDA",
        "애플": "AAPL"
    }
    lines = []
    for name, symbol in tickers.items():
        hist = yf.Ticker(symbol).history(period="2d")
        if len(hist) >= 2:
            prev, curr = hist["Close"].iloc[-2], hist["Close"].iloc[-1]
            pct = ((curr - prev) / prev) * 100
            lines.append(f"- {name}: {curr:.2f} ({pct:+.2f}%)")
    return "\n".join(lines)

# 3. 주요 경제/증시 뉴스 RSS 수집 함수
def fetch_news_headlines(limit: int = 20) -> str:
    rss_url = "https://news.google.com/rss/search?q=미국+증시+마감+OR+나스닥&hl=ko&gl=KR&ceid=KR:ko"
    feed = feedparser.parse(rss_url)
    headlines = [f"- {entry.title}" for entry in feed.entries[:limit]]
    return "\n".join(headlines)

# 4. LLM 기반 구조화 브리핑 생성 함수
def generate_briefing(mode: str = "MORNING") -> str:
    market_data = fetch_market_snapshot()
    news_data = fetch_news_headlines()

    prompt = f"""
    당신은 출퇴근길 직장인을 위해 시장 상황을 3분 만에 이해시켜 주는 금융 브리핑 에디터입니다.
    현재 모드는 [{mode}]입니다. 제공된 시세 데이터와 뉴스 헤드라인을 결합해 지정된 스키마에 맞춰 브리핑을 작성하세요.

    [작성 원칙]
    1. 어려운 금융 용어는 쉬운 일상 언어로 풀어서 인과관계(왜 올랐고 왜 떨어졌는지)를 설명할 것.
    2. 중복되는 뉴스 헤드라인은 하나의 핵심 이슈로 묶어서(클러스터링) 3개만 선정할 것.

    [시세 데이터]
    {market_data}

    [주요 뉴스 헤드라인]
    {news_data}
    """

    client = genai.Client()
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": CommuterBriefing,
            "temperature": 0.2,
        },
    )
    return response.text
```

---

## 6. 추천 기술 스택 및 서빙 아키텍처

* **프론트엔드:** Next.js (React) 또는 단일 웹 대시보드 + Tailwind CSS (모바일/데스크톱 반응형 카드 레이아웃, 스파크라인 및 미니 히트맵 시각화)
* **백엔드 API:** Python **FastAPI** (시세 데이터 1분 캐싱 서빙 및 최신 AI 브리핑 JSON 반환)
* **데이터베이스 & 캐시:** **Supabase** 또는 **Neon** (Serverless PostgreSQL의 `JSONB` 컬럼에 시간대별 브리핑 저장) + 인메모리 캐시(또는 Redis)
* **배치 스케줄러:** `APScheduler` (FastAPI 내장 스케줄러) 또는 `GitHub Actions` / 클라우드 크론잡을 활용해 정해진 시간 및 급변 트리거 발생 시 파이프라인 구동