"""해외 언론 핵심 기사.

- 결제 없이 읽히는 곳만: CNBC(증시·경제·기술·세계)·BBC·가디언·마켓워치·테크크런치(AI)는 공개 RSS,
  로이터·AP·야후 파이낸스(블룸버그 기사 포함)·닛카이 아시아·코인데스크는 구글 뉴스 검색 RSS(site: 그 매체 기사만).
- 유럽·중국·일본 증시와 빅테크 실적은 구글 뉴스 주제 검색으로 넓게 받는다(언론사는 기사마다 다르다).
- 제목과 RSS 요약(언론사가 배포용으로 낸 한두 문장)만 쓰고 본문은 가져오지 않는다. 카드를 누르면 원문으로 간다.
- 순서는 규칙으로 정한다: 여러 곳이 함께 다룬 기사 > 시장 낱말이 많은 기사 > 최근 기사. 한 언론사는 최대 4건.
- AI가 켜져 있으면(terminal/ai.py) 후보 가운데 한국 투자자에게 중요한 순서로 고르고 한국어 제목·한 줄 요약을 붙인다.
  후보에 새 기사가 없으면 AI를 다시 부르지 않고 지난번 결과를 그대로 쓴다(요금 절약).
  다만 지난번 고른 기사가 24시간을 넘겨 빠져 CARRY_MIN건보다 적게 남으면 다시 고른다(목록이 줄기만 하지 않게).
  AI가 실패하면 지난번 AI 결과(아직 후보에 있는 기사만), 그것도 없으면 영어 원문. AI를 끄면 바로 영어 원문.
"""
from __future__ import annotations

import html
import logging
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import List

import requests
from pydantic import BaseModel, Field

from . import ai
from .sources import KST, _S, GoogleNewsPaused, TTLCache, get_tls, gnews_paused, via

log = logging.getLogger("terminal.world")

# 결제 없이 읽을 수 있는 곳만(블룸버그·FT·WSJ는 본문이 유료라 직접 RSS를 넣지 않았다. 블룸버그 기사는 야후가 싣는 것만).
# 로이터·AP·야후 파이낸스·블룸버그·닛카이 아시아·코인데스크는 공개 RSS가 없거나 막혀 구글 뉴스 검색(site:)으로 받는다.
# 2026-12-07 확인: 아래 24개 피드 모두 200 응답. 닛카이 아시아 직접 RSS(asia.nikkei.com/rss/feed/nar)는 빈 문서,
# 코인데스크 직접 RSS(coindesk.com/arc/outboundfeeds/rss/)는 429(Too Many Requests)가 계속 나 구글 뉴스로 받는다.
GN = "https://news.google.com/rss/search?q={}&hl=en-US&gl=US&ceid=US:en"


def _gn(query: str) -> str:
    return GN.format(urllib.parse.quote(query))


FEEDS = [
    # 공개 RSS — 증시·경제 (CNBC는 섹션 피드가 따로 있다: 종합·증시·경제·기술·세계)
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069"),
    ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258"),
    ("CNBC", "https://www.cnbc.com/id/19854910/device/rss/rss.html"),
    ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362"),
    ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("The Guardian", "https://www.theguardian.com/business/rss"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    # 공개 RSS — AI (AI 칩·모델 기사가 여기서 먼저 나온다)
    ("TechCrunch", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    # 공개 RSS — 구글 뉴스가 429로 15분 쉬어도 같은 주제가 비지 않게 둔 직접 피드(2026-12-18 확인, 모두 200).
    # 인베스팅닷컴은 로이터 기사를 그대로 싣는다(증시·경제·원자재). CNBC 아시아·유럽 = 중국·일본·유럽 증시,
    # 코인텔레그래프·디크립트 = 코인, 유로뉴스 = 유럽, SCMP = 중국, 연준 = 발표문
    ("Investing.com", "https://www.investing.com/rss/news_25.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_14.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_11.rss"),
    ("CNBC", "https://www.cnbc.com/id/19832390/device/rss/rss.html"),
    ("CNBC", "https://www.cnbc.com/id/19794221/device/rss/rss.html"),
    ("Fortune", "https://fortune.com/feed/"),
    ("Euronews", "https://www.euronews.com/rss?level=vertical&name=business"),
    ("SCMP", "https://www.scmp.com/rss/92/feed"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    # 구글 뉴스 검색 — 통신사·매체별(site: 그 매체 기사만, 최근 1일)
    ("Reuters", _gn("site:reuters.com (stocks OR markets OR economy OR fed) when:1d")),
    ("Reuters", _gn('site:reuters.com ("Federal Reserve" OR FOMC OR "rate cut" OR inflation OR Powell) when:1d')),
    ("Reuters", _gn('site:reuters.com (semiconductor OR chipmaker OR Nvidia OR "artificial intelligence") when:1d')),
    ("Reuters", _gn('site:reuters.com (tariffs OR "trade war" OR sanctions OR "China economy") when:1d')),
    ("Reuters", _gn("site:reuters.com (oil OR OPEC OR gold OR commodities) when:1d")),
    ("AP", _gn("site:apnews.com (stocks OR markets OR economy OR fed) when:1d")),
    ("AP", _gn('site:apnews.com ("Federal Reserve" OR inflation OR earnings OR tariffs) when:1d')),
    ("Yahoo Finance", _gn("site:finance.yahoo.com (stocks OR markets OR fed) when:1d")),
    ("Bloomberg", _gn("site:finance.yahoo.com Bloomberg when:1d")),  # 야후 파이낸스가 싣는 블룸버그 기사
    ("Nikkei Asia", _gn("site:asia.nikkei.com (economy OR stocks OR chip OR China) when:1d")),
    ("CoinDesk", _gn("site:coindesk.com (bitcoin OR crypto) when:1d")),
    # 구글 뉴스 주제 검색 — 유럽·중국·일본 증시, 빅테크 실적(언론사가 기사마다 달라 이름을 'Google News'로 둔다)
    ("Google News", _gn('("European stocks" OR DAX OR FTSE OR ECB) when:1d')),
    ("Google News", _gn('("China stocks" OR yuan OR "People\'s Bank of China") when:1d')),
    ("Google News", _gn('("Japan stocks" OR Nikkei OR yen OR "Bank of Japan") when:1d')),
    ("Google News", _gn('("Big Tech" OR Nvidia OR Microsoft OR Apple OR Amazon) earnings when:1d')),
]
# 결제해야 읽는 기사 주소(CNBC Pro 등)는 뺀다
PAYWALL = ("cnbc.com/pro/", "/pro/news", "investing.com/pro/")
# 제목으로 거르는 것: CNBC Pro(유료)에 흔한 제목과, 사라·팔라는 투자 권유(이 터미널은 매수·매도 신호를 보이지 않는다)
PAYWALL_TITLE = re.compile(r"buy it now|analyst calls|biggest calls|stocks? to buy|to buy now|stock picks|top picks|"
                           r"should you buy|is it a buy|buy the dip|sell it now", re.I)
# 같은 기사를 여러 곳이 썼을 때 대표로 보여 줄 순서
PRIORITY = {"Reuters": 3, "AP": 3, "Bloomberg": 3, "CNBC": 2, "Yahoo Finance": 2, "BBC": 2, "The Guardian": 2,
            "MarketWatch": 2, "Nikkei Asia": 2, "Federal Reserve": 2, "Investing.com": 2, "Fortune": 1, "Euronews": 1,
            "SCMP": 1, "CoinDesk": 1, "Cointelegraph": 1, "Decrypt": 1, "TechCrunch": 1}
PER_FEED = 25
HOURS = 24
LIMIT = 10
PER_SOURCE = 4
FETCH_WORKERS = 20  # 피드를 동시에 받는 수(35개 피드가 두 바퀴 안에 끝난다)

# 시장 낱말과 무게. 제목에 있으면 그대로, 요약에만 있으면 절반.
TERMS = {
    "fed": 2, "powell": 2, "rate cut": 2, "rate cuts": 2, "rates": 1, "inflation": 2, "cpi": 2, "payrolls": 2,
    "jobs report": 2, "unemployment": 1, "gdp": 1, "recession": 2, "treasury": 2, "treasuries": 2, "yield": 2,
    "yields": 2, "bond": 1, "bonds": 1, "dollar": 1, "yen": 1, "yuan": 1, "ecb": 1, "boj": 1,
    "central bank": 1, "tariff": 2, "tariffs": 2, "trade war": 2, "sanctions": 1,
    "stocks": 2, "stock": 1, "shares": 1, "equities": 2, "s&p": 2, "s&p 500": 2, "nasdaq": 2, "dow": 1,
    "wall street": 2, "selloff": 2, "sell-off": 2, "rally": 1, "rout": 2, "ipo": 1, "earnings": 2,
    "oil": 2, "crude": 2, "opec": 2, "gold": 1, "bitcoin": 2, "crypto": 1,
    "ai": 1, "chip": 2, "chips": 2, "chipmaker": 2, "chipmakers": 2, "semiconductor": 2, "semiconductors": 2,
    "nvidia": 3, "tsmc": 2, "apple": 1, "microsoft": 1, "alphabet": 1, "amazon": 1, "meta": 1, "tesla": 1,
    "openai": 1, "anthropic": 1,
    "korea": 3, "korean": 3, "kospi": 3, "samsung": 3, "hynix": 3, "hyundai": 2,
    "china": 1, "chinese": 1, "japan": 1, "asia": 1, "asian": 1,
}
_TERM_RE = {t: re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])") for t in TERMS}

STOP = set("""
the and for with from over after into amid its his her their says said will new more than that this are was were
has have had how why what who whom which when where while about against between under above below again just
not but all any can could may might would should one two first last year years week weeks day days per amid
as at by in of on or to up out off is it be an
""".split())


# ---------------------------------------------------------------- 받기

def _clean(text: str | None) -> str:
    t = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", t).strip()


def _summary(desc: str) -> str | None:
    """RSS 요약. 잘린 문장은 앞 문장까지, 문장이 하나뿐이면 말줄임표."""
    d = _clean(desc)
    if len(d) < 20:
        return None
    if len(d) > 220:
        d = d[:220]
    if d[-1] in ".!?\"”’":
        return d
    cut = max(d.rfind(". "), d.rfind("? "), d.rfind("! "))
    return d[: cut + 1] if cut >= 60 else d.rsplit(" ", 1)[0] + "…"


def _published(text: str | None) -> datetime | None:
    """RFC 822 날짜. 인베스팅닷컴은 '2026-12-17 22:24:16'(UTC)으로 준다."""
    try:
        return parsedate_to_datetime(text).astimezone(KST)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.strptime((text or "").strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(KST)
    except ValueError:
        return None


def parse_feed(source: str, xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    out = []
    for it in root.findall("./channel/item")[:PER_FEED]:
        title = _clean(it.findtext("title"))
        src = it.find("source")
        outlet = (src.text or "").strip() if src is not None else ""
        if outlet and title.endswith(" - " + outlet):
            title = title[: -(len(outlet) + 3)].strip()
        link_url = (it.findtext("link") or "").strip()
        if not title or any(p in link_url for p in PAYWALL) or title.startswith(("CNBC Pro", "PRO:")) or PAYWALL_TITLE.search(title):
            continue
        published = _published(it.findtext("pubDate"))
        # 구글 뉴스 요약은 기사 링크 목록이라 쓰지 않는다
        summary = None if "news.google.com" in (it.findtext("link") or "") else _summary(it.findtext("description"))
        out.append({"source": source, "title": title, "summary": summary,
                    "link": (it.findtext("link") or "").strip(), "published": published})
    return out


# RSS는 프로그램이 읽으라고 내놓은 것이라 우리 이름을 밝힌다. 가디언은 2026-11 무렵부터 크롬 흉내 UA(공통 세션 _S의 기본값)를
# 403으로 막고 이 UA는 받아 준다(맥·공개 서버 모두 확인). 나머지 피드도 이 UA로 똑같이 받힌다
FEED_UA = "workers-terminal/1.0 (+https://workersterminal.com)"
RETRY_AFTER = 3


# 언론사 RSS가 막히면(빈 응답·502·인증서) 구글 뉴스의 그 사이트 검색으로 같은 언론사 기사를 받는다.
# 주소의 호스트가 기사 사이트와 다른 피드만 따로 적는다
SITE_OF = {"feeds.content.dowjones.io": "marketwatch.com", "search.cnbc.com": "cnbc.com", "feeds.bbci.co.uk": "bbc.com",
           "feed.koreatimes.co.kr": "koreatimes.co.kr"}
_SITE_CACHE = TTLCache(100)  # 같은 사이트의 피드가 여럿 막혀도(CNBC 7개) 구글엔 10분에 한 번


def _site(url: str) -> str:
    host = urllib.parse.urlsplit(url).hostname or ""
    return SITE_OF.get(host) or re.sub(r"^(www|feeds?|rss)\.", "", host)


def _fetch(feed: tuple[str, str]) -> list[dict]:
    """언론사 RSS → 구글 뉴스 site: 검색(구글 뉴스 피드는 그대로)."""
    source, url = feed
    if urllib.parse.urlsplit(url).hostname == "news.google.com":
        return _fetch_direct(feed)
    site = _site(url)
    return via(f"RSS {source} {url}", [
        ("rss", lambda: _fetch_direct(feed)),
        ("google-news", lambda: _SITE_CACHE.get(site, 600, lambda: _fetch_direct((source, _gn(f"site:{site} when:2d")))))])


def _fetch_direct(feed: tuple[str, str]) -> list[dict]:
    source, url = feed
    r = get_tls(url, timeout=10, headers={"User-Agent": FEED_UA})  # 중간 인증서를 빼먹은 피드(KED Global)도
    r.raise_for_status()
    return parse_feed(source, r.content)


def fetch_all() -> tuple[list[dict], list[str]]:
    items, errors = [], []
    with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(FEEDS))) as ex:
        for feed, res in zip(FEEDS, ex.map(_safe_fetch, FEEDS)):
            if isinstance(res, Exception):
                status = res.response.status_code if isinstance(res, requests.HTTPError) and res.response is not None else None
                if isinstance(res, GoogleNewsPaused) or (urllib.parse.urlsplit(feed[1]).hostname == "news.google.com" and status == 429):
                    error = "Google News: HTTP 429 (요청 제한 · 자동 재시도)"
                else:
                    error = f"{feed[0]}: HTTP {status}" if status is not None else f"{feed[0]}: {type(res).__name__}"
                if error not in errors:
                    errors.append(error)
            else:
                items.extend(res)
    return items, errors


def _safe_fetch(feed):
    for attempt in range(2):
        try:
            return _fetch(feed)
        except requests.RequestException as e:  # 구글 뉴스가 가끔(갱신의 7%쯤) 한 번 거절한다: 잠깐 쉬고 한 번 더
            google = urllib.parse.urlsplit(feed[1]).hostname == "news.google.com"
            limited = isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code == 429
            if attempt or (google and (gnews_paused() or limited)):  # 직접 RSS의 재시도는 구글 제한과 무관하다
                return e
            time.sleep(RETRY_AFTER)
        except Exception as e:  # 한 곳이 막혀도 나머지는 보여 준다
            return e


# ---------------------------------------------------------------- 고르기

SHORT = {"xi", "ai", "uk", "eu"}  # 두 글자지만 뜻이 분명한 낱말


def tokens(title: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9$&]+", title.lower().replace("’", "'")):
        w = w.strip("$")
        if (len(w) < 3 and w not in SHORT) or w in STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return out


def relevance(item: dict) -> float:
    t, s = item["title"].lower(), (item.get("summary") or "").lower()
    score = 0.0
    for term, w in TERMS.items():
        if _TERM_RE[term].search(t):
            score += w
        elif _TERM_RE[term].search(s):
            score += w / 2
    return min(score, 8.0)


# 고른 기사끼리 주제가 겹치는지 볼 때 빼는 흔한 낱말
GENERIC = {"stock", "market", "share", "investor", "price", "rate", "wall", "street", "earning", "global", "trade",
           "economy", "bank", "us", "ai", "billion", "million", "record", "top"}


def _same_topic(a: set[str], b: set[str]) -> bool:
    return len((a & b) - GENERIC) >= 2


def _same(a: set[str], b: set[str]) -> bool:
    common = len(a & b)
    jac = common / max(1, len(a | b))
    return (common >= 3 and jac >= 0.2) or (common >= 2 and jac >= 0.4)


def rank(items: list[dict], now: datetime, limit: int = LIMIT) -> list[dict]:
    """같은 기사끼리 묶고 점수 순으로. 한 언론사는 PER_SOURCE건까지."""
    fresh, seen = [], set()
    for it in items:
        key = re.sub(r"\W", "", it["title"].lower())
        age = (now - it["published"]).total_seconds() / 3600 if it.get("published") else HOURS
        if key in seen or age >= HOURS or age < -1:
            continue
        seen.add(key)
        fresh.append({**it, "_tok": tokens(it["title"]), "_rel": relevance(it), "_age": max(age, 0)})

    # 묶음의 첫 기사(최신)와만 견준다. 아무 기사하고나 견주면 '연준 회의록 → 월러 발언 → 영국 물가'처럼 꼬리를 문다.
    fresh.sort(key=lambda x: x["_age"])
    groups: list[list[dict]] = []
    for it in fresh:
        for g in groups:
            if _same(it["_tok"], g[0]["_tok"]):
                g.append(it)
                break
        else:
            groups.append([it])

    scored = []
    for g in groups:
        outlets = {x["source"] for x in g}
        rel = max(x["_rel"] for x in g)
        if rel == 0 and len(outlets) == 1:
            continue  # 시장과 상관없어 보이는 단독 기사
        newest = min(x["_age"] for x in g)
        # 대표 기사: 묶음 안 다른 제목들과 가장 많이 겹치는 것(가운데 기사), 같으면 언론사 순서
        lead = max(g, key=lambda x: (sum(len(x["_tok"] & y["_tok"]) for y in g if y is not x),
                                     PRIORITY.get(x["source"], 0), bool(x["summary"]), -x["_age"]))
        score = 3 * (len(outlets) - 1) + rel + (2 if newest <= 6 else 1 if newest <= 12 else 0) \
            + PRIORITY.get(lead["source"], 0) * 0.5
        scored.append((score, lead, sorted(outlets - {lead["source"]})))

    out, per, taken = [], {}, []
    for score, lead, also in sorted(scored, key=lambda x: -x[0]):
        if per.get(lead["source"], 0) >= PER_SOURCE or any(_same_topic(lead["_tok"], t) for t in taken):
            continue
        per[lead["source"]] = per.get(lead["source"], 0) + 1
        taken.append(lead["_tok"])
        out.append({"id": len(out), "source": lead["source"], "title": lead["title"], "summary": lead["summary"],
                    "link": lead["link"], "published": lead["published"].isoformat(timespec="minutes")
                    if lead.get("published") else None, "also": also, "score": round(score, 1)})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- AI: 고르고 한국어로

class WorldPick(BaseModel):
    id: int = Field(description="후보 기사 번호")
    title_ko: str = Field(description="한국어 제목. 35자 이내. 원문 제목에 없는 사실은 쓰지 않는다")
    summary_ko: str = Field(description="한국어 한 문장 요약(50자 이내, 합니다체). 주어진 제목·요약에 있는 내용만")
    why_ko: str = Field(description="한국 증시·투자자에게 왜 중요한지 한 줄(25자 이내). 확실하지 않으면 빈 문자열")


class WorldBriefing(BaseModel):
    picks: List[WorldPick] = Field(description="중요한 순서로 최대 10개. 같은 사건은 하나만")


def ai_pick(cands: list[dict], limit: int = LIMIT) -> list[dict] | None:
    if not ai.enabled() or not cands:
        return None
    lines = [f"[{c['id']}] ({c['source']}) {c['title']}" + (f" — {c['summary']}" if c["summary"] else "") for c in cands]
    prompt = f"""당신은 한국 직장인을 위한 해외 증시 뉴스 에디터입니다.
아래 해외 언론 기사 후보 중 한국 투자자가 출퇴근길에 꼭 알아야 할 기사를 중요한 순서로 최대 {limit}개 고르고,
한국어 제목과 한 문장 요약을 붙이세요.

[원칙]
1. 주어진 제목·요약에 있는 내용만 씁니다. 숫자·사실을 지어내지 않습니다.
2. 매수·매도 권유나 전망 단정은 쓰지 않습니다.
3. 회사·인물 이름은 한국 언론에서 흔히 쓰는 표기로 옮깁니다(예: Nvidia → 엔비디아).
4. 최대한 짧게 씁니다.

[후보]
""" + "\n".join(lines)
    b = ai.structured(prompt, WorldBriefing)
    if not b:
        return None
    by_id = {c["id"]: c for c in cands}
    out, used = [], set()
    for p in b.picks:
        c = by_id.get(p.id)
        if not c or p.id in used or not p.title_ko.strip():
            continue  # 없는 번호·겹친 번호는 버린다
        used.add(p.id)
        out.append({**c, "title_ko": p.title_ko.strip(), "summary_ko": p.summary_ko.strip() or None,
                    "why_ko": p.why_ko.strip() or None})
        if len(out) >= limit:
            break
    return out if len(out) >= 3 else None


# 새 기사가 없어도 지난 AI 결과가 이보다 적게 남으면 다시 고른다(그 전엔 3건까지 줄어든 채로 있었다)
CARRY_MIN = 7

# 새 기사가 있어도 AI에 다시 묻기까지 두는 간격(요금). 새벽(0~6시, 한국 시간)엔 보는 사람이 적어 더 길게 둔다
AI_GAP = timedelta(hours=1)
AI_GAP_NIGHT = timedelta(hours=3)
NIGHT_END = 6


def _hold(prev: dict | None, now: datetime) -> bool:
    """지난번 AI가 고른 지 얼마 안 됐으면 True. 새 기사는 버리지 않고 간격이 지난 뒤 한꺼번에 묻는다."""
    if not prev or prev.get("by") != "ai" or not prev.get("articles"):
        return False
    try:
        asked = datetime.fromisoformat(prev["ai_at"])
    except (KeyError, TypeError, ValueError):
        return False
    return now - asked < (AI_GAP_NIGHT if now.astimezone(KST).hour < NIGHT_END else AI_GAP)


def _carry(prev: dict | None, links: set[str]) -> list[dict] | None:
    """지난번 AI 결과 가운데 이번 후보에도 있는 기사. 3건이 안 되면 None."""
    if not prev or prev.get("by") != "ai":
        return None
    kept = [a for a in prev.get("articles", []) if a.get("link") in links]
    return kept if len(kept) >= 3 else None


_latest: list[dict] = []


def latest() -> list[dict]:
    """마지막으로 받은 해외 기사 모두(고르기 전). 해외 속보(breaking.py)가 같은 기사를 다시 묻지 않고 쓴다."""
    return _latest


def world_top(now: datetime, use_ai: bool = True, prev: dict | None = None) -> dict:
    """prev = 직전 결과. 지난번 AI가 고른 지 얼마 안 됐거나(_hold), 후보 링크가 모두 지난번 AI에 보낸 것이고
    지난 결과가 충분히 남아 있으면 AI를 부르지 않는다."""
    global _latest
    items, errors = fetch_all()
    _latest = items or _latest
    cands = rank(items, now, limit=25)
    links = {c["link"] for c in cands}
    seen = set((prev or {}).get("ai_links") or [])
    picked, ai_links, ai_at, ai_error = None, None, None, None
    if use_ai and ai.enabled() and cands:
        kept = _carry(prev, links) if prev and links <= seen else None
        if _hold(prev, now):
            picked, ai_links, ai_at = prev["articles"], prev.get("ai_links"), prev["ai_at"]  # ai_links는 그대로: 새 기사는 다음에 묻는다
        elif kept and len(kept) >= min(CARRY_MIN, len(prev.get("articles") or [])):
            picked, ai_links, ai_at = kept, sorted(seen), prev.get("ai_at")  # 새 기사 없음 → 지난번 그대로
        else:
            try:
                picked = ai_pick(cands)
                if picked:
                    ai_links, ai_at = sorted(links), now.isoformat(timespec="seconds")
            except Exception as e:  # 모델 장애·쿼터 초과
                log.warning("해외 기사 AI 실패: %s", e)
                ai_error = type(e).__name__
            if not picked and (picked := _carry(prev, links)):
                ai_links, ai_at = (prev or {}).get("ai_links"), (prev or {}).get("ai_at")
    if errors and len(cands) >= LIMIT:
        # 피드 몇 곳이 막혀도 다른 곳에서 기사가 충분히 모였으면 화면엔 알리지 않는다(기록에만).
        # 구글 뉴스 429는 하루 몇 번씩 15분 쉬고 저절로 풀리는데, 그때마다 '못 읽은 출처'가 떠서 고장처럼 보였다
        log.info("해외 피드 일부 못 읽음(후보 %d건으로 충분): %s", len(cands), " / ".join(errors))
        errors = []
    if ai_error and not picked:
        errors.append(f"AI: {ai_error}")  # 지난 AI 기사로 메웠으면 화면엔 알리지 않는다(기록에만)
    articles = picked or cands[:LIMIT]
    out = {"at": now.isoformat(timespec="seconds"), "by": "ai" if picked else "rules",
           "articles": articles, "errors": errors}
    if picked:
        out["ai_links"], out["ai_at"] = ai_links, ai_at
        # 고른 목록에 아직 들지 못한 새 기사가 있으면(AI 간격을 기다리는 중이거나 AI 실패) 화면의 '수집' 시각은
        # 목록을 고른 때 그대로 둔다. at은 피드를 본 시각이라 서버가 다음 수집 때를 정하는 데 쓴다
        waiting = prev and not links <= set(ai_links or [])
        if waiting and (since := prev.get("listed_at") or prev.get("at")):
            out["listed_at"] = since
    if ai_error:
        out["ai_error"] = ai_error  # 서버가 30분을 기다리지 않고 WORLD_RETRY 뒤 다시 부른다
    return out
