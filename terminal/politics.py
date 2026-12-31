"""정치·정책 — 코스피를 움직일 수 있는 정치·정책 뉴스와, 영향을 받을 수 있는 업종.

- 1시간마다 뒤에서: 연합뉴스·매일경제·한국경제 정치면 RSS와 구글 뉴스 검색(입법, 정치·정책 × 증시, 정부 대책·통상)을 받는다.
  최근 HOURS시간 제목을 POOL개까지 모아 두고(CACHE/politics.json) 다시 켜도 이어 쓴다.
- 지난번에 묻지 않은 제목이 있으면 AI(Gemini)에 3시간마다(AI_EVERY), 새 제목이 많이 쌓였으면 그 전에라도(_piled) 한 번 묻는다: 증시와 이어질 수 있는 이슈, 분류, 영향 업종·방향·이유(한국어·영어).
  분류·업종·방향은 정해 둔 목록 밖이면 버리고, 회사는 그 이슈 기사 제목·요약에 이름이 나오고 종목 목록에 있는 것만 남긴다.
- AI가 꺼졌거나(맥 개발 서버) 실패하면 직전 AI 결과를 AI_KEEP 동안 두고, 그것도 없으면 키워드 규칙으로
  정치·정책 낱말과 업종 낱말이 함께 든 제목만 묶어 '관련 업종'만 단다(방향·이유 없음).
- 오류 문구엔 예외 이름만 남긴다.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import List

from pydantic import BaseModel, Field

from . import ai
from . import headlines_en as HE
from . import names as N
from . import news as newsmod
from . import research as RS
from . import sources as S
from . import world as W

log = logging.getLogger("terminal.politics")

PATH = S.CACHE / "politics.json"
EVERY = timedelta(hours=1)     # 기사 모으기(요금 없음)
AI_EVERY = timedelta(hours=3)  # AI 정리(요금). 그 사이 새 제목은 pool에 모아 두었다가 한꺼번에 묻는다
AI_PILE = 3                    # 다만 보낼 자리의 1/AI_PILE이 새 제목으로 차면 AI_EVERY를 기다리지 않는다(_piled)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
HOURS = 24
POOL = 300          # 모아 두는 제목 수
ASK = 100           # AI에 보내는 제목 수(언론사 정치면 + 구글 검색)
ASK_GOOGLE = 40
AI_KEEP = timedelta(hours=12)  # AI가 실패해도 이만큼은 직전 AI 정리를 둔다
SHOW = 8
MIN_AI = 2          # AI가 이보다 적게 골랐으면 실패로 본다

_GOOGLE = "https://news.google.com/rss/search?hl=ko&gl=KR&ceid=KR:ko&q="
FEEDS = [  # (피드 이름, 주소, 최대 건수). 구글 뉴스는 기사마다 언론사 이름을 쓴다
    ("연합뉴스", "https://www.yna.co.kr/rss/politics.xml", 60),
    ("매일경제", "https://www.mk.co.kr/rss/30200030/", 30),
    ("한국경제", "https://www.hankyung.com/feed/politics", 30),
    ("google", _GOOGLE + urllib.parse.quote("국회 본회의 통과 OR 상법 개정 OR 세법 개정 OR 법안 처리 when:1d"), 30),
    ("google", _GOOGLE + urllib.parse.quote("정치 증시 OR 정책 증시 OR 국회 증시 when:1d"), 30),
    ("google", _GOOGLE + urllib.parse.quote("정부 대책 OR 규제 완화 OR 관세 협상 OR 통상 협상 when:1d"), 30),
]
SOURCE_LIST = [("연합뉴스", "Yonhap"), ("매일경제", "Maeil Business"), ("한국경제", "Korea Economic Daily"),
               ("구글 뉴스 검색", "Google News search")]

# 분류: (키, 한국어, 영어, 규칙용 정규식). 규칙은 위에서부터 먼저 맞는 것, 아무것도 안 맞으면 마지막(정국)
CATEGORIES = [
    ("security", "북한·안보", "North Korea & security", r"북한|北|김정은|김여정|미사일|핵실험|안보|국방|NCG|합참|파병"),
    ("diplomacy", "외교·통상", "Diplomacy & trade", r"관세|통상|FTA|정상회담|순방|G20|APEC|외교|한미|한중|한일|미중|트럼프|부총리|방미|방중|방일"),
    ("markets", "증시 제도", "Market rules", r"공매도|밸류업|상법|금투세|배당소득|자본시장|증시|코스피|MSCI|주주"),
    ("legislation", "국회·법안", "Legislation", r"법안|개정안|본회의|입법|특별법|상임위|국회 통과"),
    ("policy", "정부 정책", "Government policy", r"정부|대책|예산|세제|세법|규제|추경|부처|장관"),
    ("politics", "정국·선거", "Political climate", r""),
]
_CATEGORY = {k: (ko, en) for k, ko, en, _ in CATEGORIES}
_CATEGORY_RX = [(k, re.compile(rx)) for k, _, _, rx in CATEGORIES if rx]

# 업종: 키 → (한국어, 영어, 발견 묶음 주소 discover.html#…, 규칙용 정규식)
SECTORS = {
    "market": ("증시 전반", "Broad market", None, r"코스피|코스닥|증시|주식시장|환율|원화|외국인 자금"),
    "semiconductors": ("반도체", "Semiconductors", "industry/theme-ai-chips", r"반도체|HBM"),
    "batteries": ("2차전지", "Batteries", "industry/theme-battery", r"배터리|2차전지|이차전지|전기차"),
    "autos": ("자동차", "Autos", "industry/autos", r"자동차|완성차|현대차|미래차"),
    "shipbuilding": ("조선", "Shipbuilding", "industry/theme-ships", r"조선|선박|마스가|MASGA|핵잠|잠수함"),
    "defense": ("방산", "Defense", "industry/theme-defense", r"방산|방위산업|무기 수출|국방|파병|전투기"),
    "nuclear_power": ("원전·전력기기", "Nuclear & power grid", "industry/theme-power", r"원전|원자력|SMR|전력망|송전|두코바니"),
    "energy": ("에너지·유틸리티", "Energy & utilities", None, r"전기요금|가스요금|한전|한국전력|재생에너지|태양광|풍력|탄소"),
    "construction": ("건설·부동산", "Construction & property", None, r"부동산|주택|재건축|재개발|정비사업|분양|공급대책|건설"),
    "banks": ("은행·금융지주", "Banks & financial groups", "industry/banks", r"은행|대출|가계부채|가계 빚|금융지주"),
    "brokers": ("증권·보험", "Brokers & insurers", None, r"증권|공매도|금투세|거래세|보험|퇴직연금|자본시장"),
    "holding": ("지주사·주주환원", "Holding cos & shareholder returns", None, r"상법|지주사|지배구조|자사주|배당소득|상속세|밸류업|소액주주|주주환원"),
    "platforms": ("인터넷·플랫폼", "Internet platforms", "industry/platforms", r"플랫폼|네이버|카카오|배달|쿠팡|인공지능|AI 기본법"),
    "telecom": ("통신", "Telecom", "industry/telecom", r"이동통신|통신사|단통법|통신비"),
    "bio": ("바이오·헬스케어", "Biotech & healthcare", "industry/theme-bio", r"바이오|제약|의대|의료|건강보험|건보|약가"),
    "consumer": ("유통·내수", "Retail & consumer", None, r"유통|내수|소상공인|최저임금|소비쿠폰|물가"),
    "content": ("콘텐츠·게임", "Media & games", "industry/theme-content", r"게임|콘텐츠|K팝|드라마|한한령"),
    "travel": ("화장품·여행", "Cosmetics & travel", "industry/theme-beauty", r"화장품|면세|관광|여행|비자"),
    "materials": ("철강·화학", "Steel & chemicals", "industry/metals", r"철강|알루미늄|석유화학|비철"),
    "transport": ("항공·해운", "Airlines & shipping", None, r"항공|해운|운임|항만"),
    "inter_korea": ("남북 경협", "Inter-Korean projects", None, r"남북 경협|개성공단|금강산|대북 제재"),
}
_SECTOR_RX = {k: re.compile(v[3]) for k, v in SECTORS.items()}
# 업종별 대표주(시가총액이 큰 상장사, 손으로 고름 · 2026-12): 이슈 카드의 '관련 대표주' 칩(stock.html).
# 추천이 아니라 그 업종을 대표하는 종목이다. 남북 경협은 테마주 성격이 강해 고르지 않는다
SECTOR_STOCKS = {
    "market": ["005930", "000660", "005380"], "semiconductors": ["005930", "000660", "042700"],
    "batteries": ["373220", "006400", "247540"], "autos": ["005380", "000270", "012330"],
    "shipbuilding": ["329180", "009540", "042660"], "defense": ["012450", "064350", "079550"],
    "nuclear_power": ["034020", "052690", "267260"], "energy": ["015760", "036460", "096770"],
    "construction": ["000720", "028260", "006360"], "banks": ["105560", "055550", "086790"],
    "brokers": ["006800", "071050", "032830"], "holding": ["028260", "034730", "003550"],
    "platforms": ["035420", "035720", "377300"], "telecom": ["017670", "030200", "032640"],
    "bio": ["207940", "068270", "000100"], "consumer": ["139480", "023530", "004170"],
    "content": ["352820", "041510", "259960"], "travel": ["090430", "008770", "039130"],
    "materials": ["005490", "004020", "051910"], "transport": ["003490", "011200", "086280"],
}
RELATED = 3
# 규칙 모드에서 정치·정책 기사로 보는 낱말(구글 검색엔 해외 증시 기사도 섞인다)
POLITICAL = re.compile(r"대통령|李|尹|청와대|대통령실|정부|당정|총리|장관|국회|여야|與|野|민주당|국민의힘|정당|의원|특위|위원회|"
                       r"법안|개정|입법|정책|규제|대책|예산|세제|세법|선거|탄핵|외교|통상|관세|협상|북한|北|국방|안보")
DIRECTIONS = ("positive", "negative", "mixed")
HANGUL = re.compile(r"[가-힣]")
NOTICE = re.compile(r"^\[(게시판|포토|인사|부고|영상|사진|동정)\]")  # 알림·사진 기사는 이슈가 아니다

_DATA: dict = {"at": None, "pool": [], "issues": [], "by": None, "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


# ---------------------------------------------------------------- 받기

def _key(title: str) -> str:
    return re.sub(r"\W+", "", title.lower())[:60]


def parse(feed: str, xml_bytes: bytes, limit: int, now: datetime) -> list[dict]:
    """RSS → 제목·출처·링크·시각·요약. 구글 뉴스는 제목 끝 ' - 언론사'를 떼고 그 언론사를 출처로 쓴다(요약은 링크 목록이라 버린다)."""
    out = []
    for it in ET.fromstring(xml_bytes).findall("./channel/item")[:limit]:
        title = W._clean(it.findtext("title"))
        source = feed
        if feed == "google":
            src = it.find("source")
            source = (src.text or "").strip() if src is not None else ""
            if source and title.endswith(" - " + source):
                title = title[: -(len(source) + 3)].strip()
        link = (it.findtext("link") or "").strip()
        if not title or NOTICE.match(title) or not link.startswith(("http://", "https://")):
            continue
        try:
            published = parsedate_to_datetime(it.findtext("pubDate")).astimezone(S.KST)
        except (TypeError, ValueError):
            published = now  # 시각이 없으면 처음 본 시각
        summary = None if feed == "google" else W._summary(it.findtext("description") or "")
        out.append({"key": _key(title), "title": title, "source": source or "Google News", "feed": "google" if feed == "google" else "press",
                    "link": link, "published": published.isoformat(timespec="minutes"), "summary": summary})
    return out


def _fetch(feed: tuple[str, str, int], now: datetime) -> list[dict]:
    """언론사 정치면 RSS → 막히면 구글 뉴스의 그 언론사 정치 기사 검색(같은 언론사, 정치면 기사로 다룬다)."""
    name, url, limit = feed
    if name == "google":
        return _fetch_direct(feed, now)
    query = f"site:{W._site(url)} (정치 OR 국회 OR 대통령 OR 정부 OR 여당 OR 야당) when:1d"
    return S.via(f"정치 RSS {name}", [
        ("rss", lambda: _fetch_direct(feed, now)),
        ("google-news", lambda: [{**x, "source": name, "feed": "press", "summary": None}
                                 for x in _fetch_direct(("google", _GOOGLE + urllib.parse.quote(query), limit), now)])])


def _fetch_direct(feed: tuple[str, str, int], now: datetime) -> list[dict]:
    name, url, limit = feed
    r = W._S.get(url, timeout=10, headers={"User-Agent": W.FEED_UA})
    r.raise_for_status()
    return parse(name, r.content, limit, now)


def merge(old: list[dict], fresh: list[dict], now: datetime) -> list[dict]:
    """새 제목 + 모아 둔 제목, 같은 제목은 하나(먼저 받은 것), 최근 HOURS시간, 새것부터 POOL개."""
    cut = now - timedelta(hours=HOURS)
    seen, out = set(), []
    for x in fresh + old:
        try:
            when = datetime.fromisoformat(x["published"])
        except (KeyError, TypeError, ValueError):
            continue
        if x["key"] in seen or when < cut or when > now + timedelta(minutes=10):
            continue
        seen.add(x["key"])
        out.append(x)
    out.sort(key=lambda x: x["published"], reverse=True)
    return out[:POOL]


def candidates(pool: list[dict]) -> list[dict]:
    """AI에 보낼 제목: 구글 검색(증시·정책과 이어진 기사)은 ASK_GOOGLE개까지, 나머지는 정치면에서 새것부터."""
    google = [x for x in pool if x["feed"] == "google"][:ASK_GOOGLE]
    press = [x for x in pool if x["feed"] != "google"][:ASK - len(google)]
    return sorted(google + press, key=lambda x: x["published"], reverse=True)


# ---------------------------------------------------------------- 정리

def _issue_id(articles: list[dict]) -> str:
    return hashlib.sha1("|".join(sorted(a["key"] for a in articles)).encode()).hexdigest()[:10]


def _article(x: dict) -> dict:
    return {**{k: x.get(k) for k in ("title", "source", "link", "published")}, "source_en": HE.source_en(x.get("source"))}


def _directory() -> dict[str, dict]:
    return {r["name"]: r for r in (RS.snapshot("companies") or {}).get("rows") or [] if r.get("name") and r.get("code")}


def _category_of(text: str) -> str:
    return next((k for k, rx in _CATEGORY_RX if rx.search(text)), "politics")


def rules(pool: list[dict]) -> list[dict]:
    """AI 없이: 정치·정책 낱말과 업종 낱말이 함께 든 제목만 묶어 관련 업종(방향·이유 없음)을 단다."""
    linked = [x for x in pool if POLITICAL.search(x["title"]) and any(rx.search(x["title"]) for rx in _SECTOR_RX.values())]
    out = []
    for c in newsmod.cluster(linked, limit=SHOW):
        arts = c["articles"]
        text = " ".join(a["title"] for a in arts)
        sectors = [k for k, rx in _SECTOR_RX.items() if rx.search(text)][:3]
        out.append({"id": _issue_id(arts), "category": _category_of(text), "headline": c["headline"], "headline_en": None,
                    "summary": None, "summary_en": None, "count": c["count"], "sources": c["sources"],
                    "impacts": [{"sector": s, "direction": "watch", "why": None, "why_en": None} for s in sectors],
                    "companies": [], "articles": [_article(a) for a in arts],
                    "latest": max(a["published"] for a in arts)})
    return out


class Impact(BaseModel):
    sector: str = Field(description="업종 키. [업종 키] 목록의 영어 키 하나")
    direction: str = Field(description="positive(수혜 가능), negative(부담 가능), mixed(엇갈리거나 불확실) 중 하나")
    why: str = Field(description="그 업종에 영향이 갈 수 있는 이유 한 문장(45자 이내, 합니다체). '~수 있습니다'처럼 가능성으로")
    why_en: str = Field("", description="why를 영어 한 문장으로. 한글 없이. 'could', 'may'처럼 가능성으로")


class PoliticalIssue(BaseModel):
    category: str = Field(description="분류 키. [분류 키] 목록의 영어 키 하나")
    headline: str = Field(description="같은 사안의 기사들을 하나로 묶은 대표 제목(35자 이내)")
    headline_en: str = Field("", description="headline을 영어로. 한글 없이")
    summary: str = Field(description="무슨 일인지 한 문장(70자 이내, 합니다체). 기사 제목·요약에 있는 사실만")
    summary_en: str = Field("", description="summary를 영어 한 문장으로. 한글 없이")
    impacts: List[Impact] = Field(default_factory=list, description="영향을 받을 수 있는 업종 0~3개. 연결이 약하면 비운다")
    companies: List[str] = Field(default_factory=list, description="기사 제목·요약에 이름이 직접 나온 상장사만, 기사 표기 그대로, 최대 3개")
    article_ids: List[int] = Field(description="이 이슈에 속한 기사 번호들")


class PoliticsDigest(BaseModel):
    issues: List[PoliticalIssue] = Field(description="증시에 영향을 줄 수 있는 정치·정책 이슈 4~8개, 중요한 순서")


def _prompt(items: list[dict]) -> str:
    sectors = "\n".join(f"- {k}: {ko}" for k, (ko, *_rest) in SECTORS.items())
    cats = "\n".join(f"- {k}: {ko}" for k, ko, _, _ in CATEGORIES)
    lines = "\n".join(f"[{i}] {x['title']} ({x['source']}, {x['published'][5:16].replace('T', ' ')})"
                      + (f" — {x['summary']}" if x.get("summary") else "") for i, x in enumerate(items))
    return f"""당신은 한국 정치·정책 뉴스가 한국 증시에 주는 의미를 국내·해외 투자자에게 짧게 정리하는 편집자입니다.
아래 기사 목록만 근거로 스키마에 맞춰 쓰세요.

[고르기]
1. 코스피·코스닥 업종이나 증시 전반에 영향을 줄 수 있는 정치·정책 이슈를 4~8개 고릅니다. 중요한 순서로 씁니다.
2. 같은 사안의 기사는 하나로 묶고 article_ids에 그 기사 번호를 모두 적습니다.
3. 증시·산업과 이어지지 않는 정쟁·인사·사건 기사는 고르지 않습니다. 정국 혼란이 커서 증시 전반에 부담이 될 수 있을 때만 업종 market으로 다룹니다.

[중립]
4. 정당·정치인을 평가하거나 편들지 않습니다. 주장은 '~측은 ~라고 밝혔습니다'처럼 누가 말했는지 밝힙니다.
5. 선거·탄핵·법안 통과 같은 정치적 결과를 예측하지 않습니다.

[영향]
6. impacts는 영향을 받을 수 있는 업종 0~3개입니다. 업종 키는 [업종 키]에서만 고르고, 연결이 약하면 비웁니다.
7. direction은 positive(수혜 가능), negative(부담 가능), mixed(엇갈리거나 불확실) 중 하나입니다. 확실하지 않으면 mixed를 씁니다.
8. why는 '~할 수 있습니다'처럼 가능성으로 씁니다. 주가가 오르거나 내린다고 단정하지 않습니다.
9. 매수·매도 권유, 목표가, '수혜주', '관련주', '테마주' 같은 표현은 쓰지 않습니다.
10. 숫자·이름·사실은 기사 제목·요약에 있는 것만 씁니다.
11. companies에는 기사 제목·요약에 이름이 직접 나온 상장사만 기사 표기 그대로 적습니다(최대 3개). 없으면 비웁니다.
12. 문장은 합니다체로 짧게 씁니다.
13. 이름이 _en으로 끝나는 칸은 같은 내용을 해외 투자자용 영어로 옮깁니다. 한글은 쓰지 않습니다.
    與는 ruling party, 野는 opposition, 더불어민주당은 Democratic Party (DP), 국민의힘은 People Power Party (PPP)로 씁니다.
    한국 고유 제도는 짧게 풀어 씁니다(예: 밸류업 → Value-up (shareholder-return reform), 재벌 → chaebol (family-run conglomerate)).

[분류 키]
{cats}

[업종 키]
{sectors}

[기사]
{lines}
"""


def _clean_en(text: str | None) -> str | None:
    text = (text or "").strip()
    return text if text and not HANGUL.search(text) else None


def sanitize(digest: PoliticsDigest, items: list[dict], directory: dict[str, dict]) -> list[dict]:
    """AI 답 → 화면 이슈. 목록 밖 분류·업종·방향, 근거 기사 없는 이슈, 기사에 없는 회사는 버린다."""
    out, used = [], set()
    for issue in digest.issues:
        ids = [i for i in dict.fromkeys(issue.article_ids) if 0 <= i < len(items)]
        arts = [items[i] for i in ids]
        if not arts or not issue.headline.strip():
            continue
        iid = _issue_id(arts)
        if iid in used:
            continue
        used.add(iid)
        impacts, seen = [], set()
        for m in issue.impacts:
            sector, direction = m.sector.strip(), m.direction.strip().lower()
            if sector not in SECTORS or sector in seen or direction not in DIRECTIONS or not m.why.strip():
                continue
            seen.add(sector)
            impacts.append({"sector": sector, "direction": direction, "why": m.why.strip(), "why_en": _clean_en(m.why_en)})
        text = " ".join(f"{a['title']} {a.get('summary') or ''}" for a in arts)
        companies = []
        for name in dict.fromkeys(c.strip() for c in issue.companies):
            row = directory.get(name)
            if row and name in text and len(companies) < 3:
                companies.append({"code": row["code"], "name": name, "name_en": row.get("name_en") or N.en(name)})
        ordered = sorted(arts, key=lambda a: a["published"], reverse=True)
        category = issue.category.strip()
        out.append({"id": iid, "category": category if category in _CATEGORY else "politics",
                    "headline": issue.headline.strip(), "headline_en": _clean_en(issue.headline_en),
                    "summary": issue.summary.strip() or None, "summary_en": _clean_en(issue.summary_en),
                    "count": len(arts), "sources": sorted({a["source"] for a in arts}),
                    "impacts": impacts[:3], "companies": companies,
                    "articles": [_article(a) for a in ordered[:3]], "latest": ordered[0]["published"]})
    return out[:SHOW]


def _ask(items: list[dict]) -> list[dict]:
    digest = ai.structured(_prompt(items), PoliticsDigest)
    return sanitize(digest, items, _directory()) if digest else []


def _ai_due(ai_at: str | None, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(ai_at) >= AI_EVERY
    except (TypeError, ValueError):
        return True


def _piled(cand: list[dict], fresh: set[str]) -> bool:
    """새 제목이 많이 쌓였는가. candidates()는 새것부터 정해진 수만 보내서, 기사가 몰리는 날 AI_EVERY를 다 기다리면
    먼저 나온 제목이 한 번도 묻지 못한 채 밀려난다. 구글 검색이든 정치면이든 보낼 자리의 1/AI_PILE이 새 제목이면 바로 묻는다
    (2026-12-31 서버에 쌓인 제목 시각으로 견주니, 기사량을 4배로 늘려도 1시간마다 묻던 때와 빠지는 제목 수가 같았다)."""
    google = [x for x in cand if x["feed"] == "google"]
    press = [x for x in cand if x["feed"] != "google"]
    return any(sum(x["key"] in fresh for x in rows) * AI_PILE >= slots
               for rows, slots in ((google, ASK_GOOGLE), (press, ASK - len(google))))


def refresh(now: datetime) -> dict:
    prev = _DATA
    fresh, errs = [], []
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as ex:
        for feed, res in zip(FEEDS, ex.map(lambda f: _safe(f, now), FEEDS)):
            if isinstance(res, Exception):
                errs.append(f"{'구글 뉴스' if feed[0] == 'google' else feed[0]} {type(res).__name__}")
            else:
                fresh += res
    pool = merge(prev.get("pool") or [], fresh, now)
    cand = candidates(pool)
    keys = [x["key"] for x in cand]
    data = {"at": now.isoformat(timespec="seconds"), "pool": pool, "issues": prev.get("issues") or [], "by": prev.get("by"),
            "model": prev.get("model"), "ai_at": prev.get("ai_at"), "asked": prev.get("asked") or [], "ai_error": None,
            "errors": [f"정치 뉴스: {', '.join(errs[:3])}"] if errs else []}
    fresh_keys = set(keys) - set(data["asked"])
    failed = bool(errs)  # 한 곳이라도 못 읽으면 1시간 대신 RETRY 뒤 다시
    if ai.enabled() and cand and (data["by"] != "ai" or (fresh_keys and (_ai_due(data["ai_at"], now) or _piled(cand, fresh_keys)))):
        try:
            got = _ask(cand)
            if len(got) >= MIN_AI:
                data.update(issues=got, by="ai", model=ai.model_name(), ai_at=data["at"], asked=keys)
            else:
                data["ai_error"] = "too few issues"
        except Exception as e:  # 모델 장애·쿼터 초과 때도 직전 정리나 규칙 결과는 나간다
            data["ai_error"] = type(e).__name__
            failed = True
    data["retry"] = failed  # 출처 오류·AI 오류면 1시간 대신 RETRY 뒤 다시
    try:
        ai_fresh = data["by"] == "ai" and now - datetime.fromisoformat(data["ai_at"]) < AI_KEEP
    except (TypeError, ValueError):
        ai_fresh = False
    if not ai_fresh:
        data.update(issues=rules(pool), by="rules", model=None)
    return data


def _safe(feed, now):
    try:
        return _fetch(feed, now)
    except Exception as e:
        return e


# ---------------------------------------------------------------- 상태·화면

def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("pool"), list) and isinstance(d.get("issues"), list):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def _save(obj) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


def stale(now: datetime) -> bool:
    if _tried and now - _tried < _RETRY.gap(EVERY):
        return False
    try:
        return now - datetime.fromisoformat(_DATA["at"]) >= _RETRY.wait(EVERY, bool(_DATA.get("retry")))
    except (TypeError, KeyError, ValueError):
        return True


def refresh_soon(now: datetime) -> None:
    global _running, _tried
    with _lock:
        if _running or not stale(now):
            return
        _running, _tried = True, now

    def run():
        global _DATA, _running
        try:
            data = refresh(now)
            with _lock:
                _DATA = data
            _RETRY.record(bool(data.get("retry")))
            _save(data)
            log.info("정치·정책 이슈 %d건(%s) · 제목 %d건 %s", len(data["issues"]), data["by"], len(data["pool"]),
                     data["errors"] + ([f"AI {data['ai_error']}"] if data.get("ai_error") else []) or "")
        except Exception as e:
            log.warning("정치·정책 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="politics", daemon=True).start()


def related_stocks(issue: dict, by_code: dict[str, dict]) -> list[dict]:
    """영향 업종의 대표주를 업종마다 돌아가며 최대 3개(기사에 이름이 나온 회사는 따로 보이므로 뺀다)."""
    named = {c.get("code") for c in issue.get("companies") or []}
    lists = [(m["sector"], SECTOR_STOCKS.get(m["sector"], [])) for m in issue.get("impacts") or []]
    out, seen = [], set(named)
    for rank in range(RELATED):
        for sector, codes in lists:
            code = codes[rank] if rank < len(codes) else None
            row = by_code.get(code)
            if row and code not in seen and len(out) < RELATED:
                seen.add(code)
                out.append({"code": code, "name": row["name"], "name_en": row.get("name_en") or N.en(row["name"]), "sector": sector})
    return out


def view() -> dict | None:
    d = _DATA
    if not d.get("at"):
        return None
    by_code = {r["code"]: r for r in _directory().values()}
    return {"at": d["at"], "ai_at": d.get("ai_at") if d.get("by") == "ai" else None, "by": d.get("by"),
            "model": d.get("model") if d.get("by") == "ai" else None, "hours": HOURS,
            "headlines": len(d.get("pool") or []), "partial": bool(d.get("errors")),
            # 원문 기사: 영어 화면용 제목·언론사(HE가 뒤에서 번역해 둔 것)
            "issues": [{**i, "headline_en": i.get("headline_en") or HE.en(i.get("headline")),  # 규칙 묶음: 대표 기사 제목 번역
                        "stocks": related_stocks(i, by_code),
                        "articles": [HE.label(a) for a in i.get("articles") or []]} for i in d.get("issues") or []],
            "sources": [{"name": ko, "name_en": en} for ko, en in SOURCE_LIST],
            "categories": [{"key": k, "name": ko, "name_en": en} for k, ko, en, _ in CATEGORIES],
            "sectors": {k: {"name": ko, "name_en": en, "discover": hint} for k, (ko, en, hint, _) in SECTORS.items()}}


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "ai_at": _DATA.get("ai_at"), "by": _DATA.get("by"), "issues": len(_DATA.get("issues") or []),
            "headlines": len(_DATA.get("pool") or []), "ai_error": _DATA.get("ai_error"), "errors": errors()}
