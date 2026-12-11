"""@workersterminal X 자동 게시 — 후보 고르기부터 게시까지.

피클의 check.sh가 2시간마다(하루 12번) GET /api/x/candidates를 보고, 올릴 만한 것이 있고 오늘 한도가 남았으면
피클이 기사 본문 발췌를 읽어 280자 영문 요약(끝에 `Sources: 언론사명`)을 써서
POST /api/x/publish로 보낸다. 이 모듈은 그 두 API 뒤의 일을 맡는다.

- 후보는 무료로 읽히는 RSS·구글 뉴스 검색에서만 모은다(X API 검색은 건마다 과금). 해외 소스는 world.py의 24개 피드
  (공개 RSS + 구글 뉴스 site: 검색)로 넓혔고, 그 위에 한국 언론 영문판·한국 관련 구글 뉴스 검색을 더한다.
- 사장님 지시(2026-12-06): "해외 기사를 집중적으로 분석해서 올리고 도저히 없으면 한국 기사로 올려".
  그래서 후보마다 origin(global/korea)을 붙이고 global을 먼저, 그 안에서만 점수 순으로 놓는다. korea는 해외 후보가
  전혀 없을 때 쓰는 예비 후보다(이야기를 다룬 언론사가 모두 한국 언론 영문판(krnews.FEEDS)일 때만 korea).
- 한 번에 12건(LIMIT)까지 후보를 만들고 상위 8건의 기사 본문 발췌를 읽는다(EXCERPT_MAX).
- 12시간이 지난 기사, 최근에 이미 올린 이야기(같은 제목·낱말이 겹치는 이야기)는 뺀다.
- 점수 = 증시 낱말 무게(world.TERMS) + 종목 티커 + 같은 이야기를 다룬 언론사 수(교차 보도 2곳 이상 우선)
  + 최신성. 한 곳만 다룬 기사는 1점 깎아, 확인된 이야기가 먼저 올라가게 한다.
- 본문 발췌는 결제 없이 읽히는 기사만, 앞부분 1,200자. 직접 RSS를 주는 언론사 기사에서만 읽는다
  (구글 뉴스 주소는 자바스크립트로 넘겨 서버가 본문을 받을 수 없다). 못 읽으면 제목·RSS 요약만 준다.
- 게시는 X API v2(POST https://api.twitter.com/2/tweets). 인증은 OAuth 2.0 사용자 토큰이 기본이다
  (2026-12-01 이후 만든 X 앱은 OAuth 1.0a를 못 쓴다). 콘솔에서 만든 갱신 토큰(X_OAUTH2_REFRESH_TOKEN)으로
  2시간짜리 액세스 토큰을 받아 쓰고, X가 갱신할 때마다 새로 주는 갱신 토큰은 S.CACHE/x/oauth2.json(0600)에 남긴다.
  예전 앱의 OAuth 1.0a 키 네 개(X_API_KEY…)도 그대로 받는다(둘 다 있으면 OAuth 2.0).
- 게시 이력과 오늘 올린 수는 캐시(S.CACHE/x/publish.json)에 남긴다. 서버를 다시 켜도 한도가 되살아나지 않는다.
  한도는 KST 날짜 기준(X_DAILY_LIMIT, 기본 12, 6~24만 받는다). 글 사이 최소 간격 30분.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from . import krnews as K
from . import sources as S
from . import world as W

log = logging.getLogger("terminal.x_publisher")

TWEET_URL = "https://api.twitter.com/2/tweets"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
KEYS = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")      # OAuth 1.0a(예전 앱)
OAUTH2_KEYS = ("X_CLIENT_ID", "X_CLIENT_SECRET", "X_OAUTH2_REFRESH_TOKEN")           # OAuth 2.0(지금 앱)
REFRESH_EARLY = 120      # 액세스 토큰이 이 초 안에 끝나면 미리 새로 받는다

MAX_CHARS = 280          # X 글자 수(URL은 길이와 상관없이 23자로 센다)
URL_LEN = 23
DAILY_DEFAULT, DAILY_MIN, DAILY_MAX = 12, 6, 24
MIN_GAP = timedelta(minutes=30)
HOURS = 12               # 이보다 오래된 기사는 후보에서 뺀다
LIMIT = 12               # 한 번에 보여 줄 후보 수(해외 먼저)
MAX_LIMIT = 15           # API가 받는 limit 상한(후보를 만드는 양은 LIMIT까지만)
EXCERPT_CHARS = 1200
EXCERPT_MAX = 8          # 한 번에 읽어 줄 기사 본문 수(상위 후보들이 대부분 발췌를 갖도록)
EXCERPT_TIMEOUT = 8
MIN_SCORE = 4.5          # 한 곳만 다룬 기사는 증시 낱말이 무겁거나 티커가 있어야 넘는다
DEDUPE_DAYS = 2          # 이 안에 올린 이야기와 겹치면 다시 올리지 않는다
KEEP_DAYS = 14           # 이력은 2주만(중복 판단·한도 집계에 충분)
TTL = timedelta(minutes=10)  # 후보 모음은 10분 재사용(check.sh가 2시간마다 불러도 바깥 출처는 한 번씩만)

# 한국 증시를 영어로 전하는 계정이라 한국 관련 구글 뉴스 검색을 더한다(무료).
QUERIES = (
    "KOSPI OR KOSDAQ Korea stocks when:1d",
    "Korea economy OR \"Bank of Korea\" when:1d",
    "Samsung Electronics OR \"SK Hynix\" when:1d",
)


def _google(q: str) -> str:
    return ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q)
            + "&hl=en-US&gl=US&ceid=US:en")


# 세계 시장 RSS(world) + 한국 언론 영문판(krnews) + 한국 관련 구글 뉴스 검색.
FEEDS: list[tuple[str, str]] = list(W.FEEDS) + [(name, url) for name, url, _ in K.FEEDS] \
    + [("Google News", _google(q)) for q in QUERIES]

# 같은 기사를 여러 곳이 썼을 때 대표로 쓸 순서(통신사·공신력 있는 곳 먼저). 구글 뉴스는 언론사 이름의
# 대소문자가 들쭉날쭉해('BusinessKorea'·'Businesskorea') 소문자로 맞춰 둔다.
PRIORITY = {k.lower(): v for k, v in {**W.PRIORITY, "Yonhap": 3, "Korea Herald": 2, "Korea Times": 2, "KED Global": 2,
                                      "BusinessKorea": 1, "Korea JoongAng Daily": 2, "MarketWatch": 1, "Bloomberg": 3,
                                      "Financial Times": 3, "The Wall Street Journal": 3, "Nikkei Asia": 2}.items()}


def prio(source: str) -> int:
    return PRIORITY.get((source or "").lower(), 0)

STORE = S.CACHE / "x" / "publish.json"
TOKENS = S.CACHE / "x" / "oauth2.json"   # 갱신될 때마다 바뀌는 OAuth 2.0 토큰(0600). 지우면 .env의 갱신 토큰부터 다시
_lock = threading.Lock()
_tok_lock = threading.Lock()
_collect_lock = threading.Lock()
_DATA: dict = {"at": None, "candidates": [], "errors": []}


class XError(Exception):
    """게시 API가 화면에 그대로 돌려줄 오류(HTTP 코드를 함께)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- 설정

def secret() -> str:
    """피클이 보내는 Bearer 토큰. 없으면 자동 게시는 통째로 꺼진 상태(다른 기능엔 영향 없음)."""
    return os.environ.get("X_RELAY_SECRET", "").strip()


def enabled() -> bool:
    return bool(secret())


def auth_mode() -> str | None:
    """게시에 쓸 인증. OAuth 2.0 세 값이 다 있으면 'oauth2', 아니면 OAuth 1.0a 네 값이 다 있으면 'oauth1'."""
    if all(os.environ.get(k, "").strip() for k in OAUTH2_KEYS):
        return "oauth2"
    if all(os.environ.get(k, "").strip() for k in KEYS):
        return "oauth1"
    return None


def configured() -> bool:
    """X에 실제로 올릴 수 있는 키가 다 있는지(OAuth 2.0 세 개 또는 OAuth 1.0a 네 개)."""
    return auth_mode() is not None


def daily_limit() -> int:
    """X_DAILY_LIMIT. 기본 12건, 합의한 6~24건 밖의 값은 경계로 맞춘다(계정 스팸 필터·팔로워 피로)."""
    try:
        n = int(os.environ.get("X_DAILY_LIMIT", "").strip())
    except ValueError:
        return DAILY_DEFAULT
    return max(DAILY_MIN, min(DAILY_MAX, n))


# ---------------------------------------------------------------- 받기

def parse_feed(default_source: str, xml_bytes: bytes) -> list[dict]:
    """RSS 한 피드 → 기사 목록. 구글 뉴스는 <source>에 진짜 언론사가 들어 있어 그 이름을 쓴다."""
    root = ET.fromstring(xml_bytes)
    out = []
    for it in root.findall("./channel/item")[:W.PER_FEED]:
        title = W._clean(it.findtext("title"))
        src = it.find("source")
        outlet = (src.text or "").strip() if src is not None else ""
        source = outlet or default_source
        if outlet and title.endswith(" - " + outlet):
            title = title[: -(len(outlet) + 3)].strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link or K.HANGUL.search(title):
            continue  # 영어로 쓰는 계정이라 한국어 제목은 뺀다
        if any(p in link for p in W.PAYWALL) or title.startswith(("CNBC Pro", "PRO:")) or W.PAYWALL_TITLE.search(title):
            continue  # 유료 기사·'사라/팔아라' 제목
        try:
            published = parsedate_to_datetime(it.findtext("pubDate")).astimezone(S.KST)
        except (TypeError, ValueError):
            published = None
        summary = None if "news.google.com" in link else W._summary(it.findtext("description"))
        out.append({"source": source, "title": title, "summary": summary, "link": link, "published": published})
    return out


def _fetch(feed: tuple[str, str]) -> list[dict]:
    label, url = feed
    r = S._S.get(url, timeout=10, headers={"User-Agent": W.FEED_UA})
    r.raise_for_status()
    return parse_feed(label, r.content)


def _safe_fetch(feed):
    try:
        return _fetch(feed)
    except Exception as e:  # 한 곳이 막혀도 나머지로 후보를 만든다
        return e


def fetch_all() -> tuple[list[dict], list[str]]:
    items, errors = [], []
    with ThreadPoolExecutor(max_workers=min(W.FETCH_WORKERS, len(FEEDS))) as ex:
        for feed, res in zip(FEEDS, ex.map(_safe_fetch, FEEDS)):
            if isinstance(res, Exception):
                errors.append(f"{feed[0]}: {type(res).__name__}")
            else:
                items.extend(res)
    return K._drop_fake_times(items), errors


# ---------------------------------------------------------------- 점수

TICKERS = {  # 제목에 대문자로 그냥 나와도 종목으로 보는 큰 이름들
    "NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AMD", "MU", "INTC", "TSM", "AVGO",
    "ASML", "QCOM", "JPM", "GS", "NFLX", "BABA", "PDD", "SONY", "TM", "EWY",
}
_DOLLAR = re.compile(r"\$([A-Za-z]{1,5})\b")


def tickers(text: str) -> list[str]:
    """$NVDA·(NASDAQ: NVDA)·제목에 그냥 나온 큰 종목 이름. 화면·점수에만 쓰고 글에는 넣지 않는다."""
    found = {m.upper() for m in _DOLLAR.findall(text)}
    found |= {w for w in re.findall(r"\b[A-Z]{2,5}\b", text) if w in TICKERS}
    return sorted(found)


def story_id(tokens: set[str]) -> str:
    return hashlib.sha1(" ".join(sorted(tokens)).encode("utf-8")).hexdigest()[:12]


# 한국 언론 영문판(krnews.FEEDS) 이름. 'The Korea Herald'처럼 관사가 붙는 표기도 같은 곳으로 본다.
KR_SOURCES = {n for name, _, _ in K.FEEDS for n in (name.lower(), "the " + name.lower())}


def origin_of(outlets: set[str]) -> str:
    """그 이야기를 다룬 언론사가 모두 한국 언론 영문판이면 'korea', 아니면 'global'.

    로이터·CNBC가 다룬 한국 관련 뉴스도 해외 보도라 global이다(사장님 지시: 해외 먼저, 한국은 예비).
    """
    names = {(o or "").strip().lower() for o in outlets if (o or "").strip()}
    return "korea" if names and names <= KR_SOURCES else "global"


def _posted(tokens: set[str], sid: str, links: set[str], posts: list[dict]) -> bool:
    """최근 게시 이력과 같은 이야기인지(번호·낱말 겹침·같은 기사 주소)."""
    for p in posts:
        if sid and p.get("story_id") == sid:
            return True
        if links & set(p.get("links") or []):
            return True
        if W._same_topic(tokens, set(p.get("keywords") or [])):
            return True
    return False


def stories(items: list[dict], now: datetime, posts: list[dict] | None = None, limit: int = LIMIT) -> list[dict]:
    """기사 → 이야기(같은 사건 묶음) 목록. 12시간·중복을 거르고 **해외 먼저**, 그 안에서 점수 순으로 돌려준다."""
    fresh, seen = [], set()
    for it in items:
        if not it.get("published"):
            continue  # 시각을 모르는 기사는 '12시간 안'을 확인할 수 없어 뺀다
        age = (now - it["published"]).total_seconds() / 3600
        key = re.sub(r"\W", "", it["title"].lower())
        if age >= HOURS or age < -1 or key in seen:
            continue
        seen.add(key)
        fresh.append({**it, "_tok": W.tokens(it["title"]), "_rel": W.relevance(it), "_age": max(age, 0)})

    # 묶음의 첫 기사(최신)와만 견준다(world.rank와 같은 이유: 꼬리를 물고 이어지지 않게).
    fresh.sort(key=lambda x: x["_age"])
    groups: list[list[dict]] = []
    for it in fresh:
        for g in groups:
            if W._same(it["_tok"], g[0]["_tok"]):
                g.append(it)
                break
        else:
            groups.append([it])

    scored = []
    for g in groups:
        outlets = {x["source"] for x in g if x["source"]}
        rel = max(x["_rel"] for x in g)
        if rel == 0 and len(outlets) <= 1:
            continue  # 증시와 상관없어 보이는 단독 기사
        # 대표 기사: 묶음 안 다른 제목들과 가장 많이 겹치는 것. 통신사·주요 언론사(prio)에 무게를 더 줘
        # 'Moomoo·TradingKey'보다 Reuters·CNBC·연합 영문 제목이 대표로 나오게 한다.
        lead = max(g, key=lambda x: (sum(len(x["_tok"] & y["_tok"]) for y in g if y is not x) + 2 * prio(x["source"]),
                                     prio(x["source"]), bool(x["summary"]), -x["_age"]))
        sid = story_id(lead["_tok"])
        if _posted(lead["_tok"], sid, {x["link"] for x in g}, posts or []):
            continue  # 이미 올린 이야기(묶음 안 어느 기사든 그 주소를 올렸으면)
        newest = min(x["_age"] for x in g)
        tk = tickers(" ".join(x["title"] for x in g))
        score = (3 * (len(outlets) - 1) + rel + (2 if newest <= 3 else 1 if newest <= 6 else 0)
                 + min(4, 2 * len(tk)) - (1 if len(outlets) <= 1 else 0)
                 + (1 if prio(lead["source"]) >= 2 else 0))  # 확인된 언론사가 대표인 이야기를 조금 더 위로
        if score < MIN_SCORE:
            continue
        also = sorted(outlets - {lead["source"]})
        ordered = [lead] + [x for x in g if x is not lead]
        scored.append((score, {
            "story_id": sid,
            "title": lead["title"],
            "source": lead["source"],
            "origin": origin_of(outlets),  # global 먼저, korea는 해외 후보가 없을 때의 예비
            "also": also,
            "outlets": len(outlets),
            "cross": len(outlets) >= 2,  # 두 곳 이상이 함께 다룬 이야기
            "published": lead["published"].isoformat(timespec="minutes") if lead.get("published") else None,
            "score": round(score, 1),
            "tickers": tk,
            "summary": lead["summary"],
            "url": lead["link"],
            # 이 이야기를 다룬 기사들(대표 먼저). 구글 뉴스 주소는 본문을 읽을 수 없어(자바스크립트로 넘긴다)
            # 발췌는 직접 RSS를 주는 언론사 몫으로만 읽는다.
            "links": [{"source": x["source"], "url": x["link"]} for x in ordered],
            "keywords": sorted(lead["_tok"]),
        }))
    # 해외 후보가 먼저, 그 안에서 점수 내림차순, 그다음 한국 후보(해외가 없을 때만 쓰이는 예비).
    # 점수가 같으면 묶음 순서(=최신순)를 지켜 최신 이야기가 먼저 온다.
    scored.sort(key=lambda x: (0 if x[1]["origin"] == "global" else 1, -x[0]))
    return [c for _, c in scored[:limit]]


# ---------------------------------------------------------------- 본문 앞부분

_BLOCK = re.compile(r"<(script|style|noscript|nav|header|footer|aside|form|figure|figcaption)\b[^>]*>.*?</\1>", re.S | re.I)
_P = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
_BOILER = re.compile(r"(subscribe|sign up|newsletter|cookies?|all rights reserved|follow us|download the app|"
    r"read more|advertisement|share this|related stories)\b", re.I)
_PAYWALL = re.compile(r"(subscribe to (continue|read)|already a subscriber|sign in to continue|log in to continue|"
                      r"register to continue|to (read|continue) the full|this (article|content) is (for|exclusive))", re.I)


def _text_of(html_text: str) -> tuple[str, bool]:
    """기사 HTML → (본문 앞부분, 유료벽에 막혔는지). 문단 하나가 60자 미만이면 광고·메뉴로 본다."""
    body = _BLOCK.sub(" ", html_text)
    parts, paywalled = [], False
    for raw in _P.findall(body):
        t = W._clean(re.sub(r"<[^>]+>", " ", raw))
        if _PAYWALL.search(t):
            paywalled = True
            break
        if len(t) < 60 or _BOILER.search(t):
            continue
        parts.append(t)
        if sum(len(p) + 1 for p in parts) >= EXCERPT_CHARS:
            break
    text = " ".join(parts)
    if len(text) > EXCERPT_CHARS:  # 문장 중간에서 자르지 않는다
        cut = max(text.rfind(". ", 0, EXCERPT_CHARS), text.rfind("? ", 0, EXCERPT_CHARS))
        text = text[: cut + 1] if cut >= 200 else text[:EXCERPT_CHARS].rsplit(" ", 1)[0] + "…"
    return text, paywalled


def excerpt(url: str) -> dict | None:
    """기사 한 건의 앞부분. 못 읽거나(막힘·시간 초과) 본문이 없으면 None — 후보는 그대로 준다."""
    try:
        r = S._S.get(url, timeout=EXCERPT_TIMEOUT, headers={"User-Agent": W.FEED_UA})
        r.raise_for_status()
        text, paywalled = _text_of(r.text)
    except Exception as e:
        log.info("본문 못 읽음(%s): %s", type(e).__name__, url[:80])
        return None
    if len(text) < 200:
        return None  # 문단이 거의 없으면(영상·사진 기사) 발췌로 쓸 수 없다
    return {"url": url, "text": text, "chars": len(text), "paywalled": paywalled}


def _with_excerpts(cands: list[dict]) -> None:
    """직접 RSS로 받은 기사(구글 뉴스 주소가 아닌 것)의 본문 앞부분을 병렬로 읽는다. 모두 EXCERPT_MAX건까지."""
    jobs = []
    for c in cands:
        c["excerpts"] = []
        for link in c["links"]:
            if "news.google.com" in link["url"]:
                continue  # 구글 뉴스 주소는 자바스크립트로 넘겨 서버가 본문을 못 읽는다
            jobs.append((c, link["source"], link["url"]))
            if sum(1 for job in jobs if job[0] is c) >= 2:
                break
    jobs = jobs[:EXCERPT_MAX]
    if not jobs:
        return
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        for (c, source, _), got in zip(jobs, ex.map(lambda j: excerpt(j[2]), jobs)):
            if got:
                c["excerpts"].append({**got, "source": source})


# ---------------------------------------------------------------- 게시 이력·한도

def _load() -> dict:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("posts"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"posts": []}


def _save(data: dict) -> None:
    """서버의 다른 저장본처럼 임시 파일에 다 쓴 뒤 바꿔 끼운다(반쪽 JSON이 남지 않게)."""
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_name(STORE.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STORE)


def _recent(posts: list[dict], now: datetime, days: int = KEEP_DAYS) -> list[dict]:
    cut = now - timedelta(days=days)
    out = []
    for p in posts:
        try:
            if datetime.fromisoformat(p["at"]) >= cut:
                out.append(p)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def status(now: datetime | None = None) -> dict:
    """지금 남은 한도와 마지막 게시 시각. check.sh가 이걸 보고 피클을 깨울지 정한다."""
    now = now or S.now_kst()
    posts = _recent(_load()["posts"], now)
    today = now.date().isoformat()
    posted = sum(1 for p in posts if p.get("date") == today)
    last = max((p["at"] for p in posts if p.get("at")), default=None)
    limit = daily_limit()
    next_at = None
    if last:
        next_at = (datetime.fromisoformat(last) + MIN_GAP).isoformat(timespec="seconds")
    return {"date": today, "limit": limit, "posted": posted, "remaining": max(0, limit - posted),
            "last_at": last, "next_at": next_at, "min_gap_minutes": int(MIN_GAP.total_seconds() // 60),
            "wait": _too_soon(posts, now),  # 아직 올리면 안 되는 이유(없으면 None)
            "enabled": enabled(), "configured": configured(), "auth": auth_mode()}


def _too_soon(posts: list[dict], now: datetime) -> str | None:
    last = max((p["at"] for p in posts if p.get("at")), default=None)
    if not last:
        return None
    gap = now - datetime.fromisoformat(last)
    if gap < MIN_GAP:
        return f"마지막 게시({last})에서 {int(gap.total_seconds() // 60)}분밖에 안 지났습니다(최소 {int(MIN_GAP.total_seconds() // 60)}분)."
    return None


# ---------------------------------------------------------------- 글 검사

URL_RE = re.compile(r"https?://\S+")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")
SOURCES = re.compile(r"(?im)^\s*sources?\s*:")
# 투자 권유·전망으로 읽힐 말. 막지는 않고(사실 보도에도 쓰인다) 경고로 돌려준다.
ADVICE = re.compile(r"\b(buy|sell|shorting|price target|target price|bullish|bearish|overweight|underweight|"
                    r"we recommend|should buy|should sell|will rise|will fall|will surge|will plunge)\b", re.I)


def weighted_length(text: str) -> int:
    """X가 세는 길이: URL은 길이와 상관없이 23자, 나머지는 글자 수."""
    return len(text) + sum(URL_LEN - len(u) for u in URL_RE.findall(text))


def check_text(text: str, allow_links: bool = False) -> dict:
    """게시 전 검사. 고치지 않고 오류·경고로 돌려준다(초안은 피클이 쓴 그대로 올라간다)."""
    t = (text or "").strip()
    errors, warnings = [], []
    n = weighted_length(t)
    if not t:
        errors.append("빈 글입니다.")
    if n > MAX_CHARS:
        errors.append(f"{MAX_CHARS}자를 넘습니다({n}자).")
    if URL_RE.search(t) and not allow_links:
        errors.append("URL은 넣지 않습니다. 주소 대신 끝에 'Sources: 언론사명'만 적어 주세요.")
    urls = URL_RE.findall(t)
    if urls:
        warnings.append(f"URL {len(urls)}개는 23자씩으로 셉니다.")
    if EMOJI.search(t):
        errors.append("이모지는 넣지 않습니다.")
    if t and not SOURCES.search(t):
        errors.append("끝에 'Sources: 언론사명' 줄이 없습니다(주소 없이 이름만).")
    if m := ADVICE.search(t):
        warnings.append(f"투자 권유·전망으로 읽힐 수 있는 말: '{m.group(0)}'")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "chars": len(t), "weighted_length": n}


def _sources_line(text: str) -> str | None:
    m = SOURCES.search(text)
    return text[m.start():].strip() if m else None


# ---------------------------------------------------------------- X API v2 (OAuth 1.0a)

def _enc(s) -> str:
    """OAuth 퍼센트 인코딩(RFC 5849 3.6). quote의 안전 문자를 ~-._ 만 남긴다."""
    return urllib.parse.quote(str(s), safe="~-._")


def signature(method: str, url: str, params: dict, consumer_secret: str, token_secret: str) -> str:
    """서명 기준 문자열 → HMAC-SHA1 → Base64. X API v2는 JSON 본문을 서명에 넣지 않는다(쿼리만)."""
    norm = "&".join(f"{_enc(k)}={_enc(v)}" for k, v in sorted(params.items()))
    base = "&".join([method.upper(), _enc(url), _enc(norm)])
    key = f"{_enc(consumer_secret)}&{_enc(token_secret)}"
    return b64encode(hmac.new(key.encode("utf-8"), base.encode("utf-8"), hashlib.sha1).digest()).decode("ascii")


def _oauth_header(method: str, url: str, params: dict | None = None) -> str:
    oauth = {
        "oauth_consumer_key": os.environ.get("X_API_KEY", "").strip(),
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": os.environ.get("X_ACCESS_TOKEN", "").strip(),
        "oauth_version": "1.0",
    }
    oauth["oauth_signature"] = signature(method, url, {**oauth, **(params or {})},
                                         os.environ.get("X_API_SECRET", "").strip(),
                                         os.environ.get("X_ACCESS_TOKEN_SECRET", "").strip())
    return "OAuth " + ", ".join(f'{_enc(k)}="{_enc(v)}"' for k, v in sorted(oauth.items()))


# ---------------------------------------------------------------- X API v2 (OAuth 2.0 사용자 토큰)

def _seed_tag(seed: str) -> str:
    """.env의 갱신 토큰을 알아보는 표(값 대신 해시 앞부분만 파일에 남긴다)."""
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _load_tokens() -> dict:
    try:
        data = json.loads(TOKENS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_tokens(data: dict) -> None:
    """토큰 파일은 서버 계정만 읽게(0600) 임시 파일에 다 쓴 뒤 바꿔 끼운다."""
    TOKENS.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKENS.with_name(TOKENS.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, TOKENS)


def _access_token(force: bool = False) -> str:
    """쓸 수 있는 OAuth 2.0 액세스 토큰. 끝나 가면(또는 force) 갱신 토큰으로 새로 받는다.

    X는 갱신할 때마다 갱신 토큰도 바꾸고 옛것을 죽이므로, 새 갱신 토큰을 곧바로 TOKENS에 남긴다.
    .env의 X_OAUTH2_REFRESH_TOKEN이 바뀌면(콘솔에서 다시 만들어 cloud.sh env) 저장본을 버리고 그 값부터 쓴다.
    """
    seed = os.environ.get("X_OAUTH2_REFRESH_TOKEN", "").strip()
    cid = os.environ.get("X_CLIENT_ID", "").strip()
    csecret = os.environ.get("X_CLIENT_SECRET", "").strip()
    with _tok_lock:
        tok = _load_tokens()
        if tok.get("seed") != _seed_tag(seed) or not tok.get("refresh_token"):
            tok = {"seed": _seed_tag(seed), "refresh_token": seed}
        if not force and tok.get("access_token") and float(tok.get("expires_at") or 0) - REFRESH_EARLY > time.time():
            return tok["access_token"]
        try:
            r = S._S.post(TOKEN_URL, data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                           "client_id": cid},
                          auth=(cid, csecret), timeout=15)
        except Exception as e:
            raise XError(502, f"X 토큰 갱신 요청이 닿지 못했습니다: {type(e).__name__}") from e
        if r.status_code != 200:
            try:
                j = r.json()
                detail = j.get("error_description") or j.get("error") or j.get("detail") or ""
            except ValueError:
                detail = ""
            # 400·401 = 갱신 토큰이 죽었거나 클라이언트 키가 틀림 → 사람이 콘솔에서 토큰을 다시 만들어야 한다
            raise XError(503 if r.status_code in (400, 401) else 502,
                         f"X 토큰 갱신 실패({r.status_code}): {detail[:120]} — 콘솔에서 토큰을 다시 만들어 "
                         ".env의 X_OAUTH2_REFRESH_TOKEN을 바꾸고 scripts/cloud.sh env".strip())
        try:
            j = r.json()
            access = j["access_token"]
        except (ValueError, KeyError, TypeError) as e:
            raise XError(502, "X 토큰 갱신 응답에 액세스 토큰이 없습니다.") from e
        tok.update(access_token=access, refresh_token=j.get("refresh_token") or tok["refresh_token"],
                   expires_at=time.time() + int(j.get("expires_in") or 7200),
                   refreshed_at=S.now_kst().isoformat(timespec="seconds"))
        _save_tokens(tok)
        log.info("X 토큰 갱신(%s초)", int(j.get("expires_in") or 7200))
        return access


def _auth_header(mode: str, force: bool = False) -> str:
    return "Bearer " + _access_token(force) if mode == "oauth2" else _oauth_header("POST", TWEET_URL)


def post_tweet(text: str) -> str:
    """X에 한 건 올리고 글 번호를 돌려준다. 실패하면 XError(502/503)."""
    mode = auth_mode()
    if not mode:
        raise XError(503, "X 키가 없습니다(OAuth 2.0: X_CLIENT_ID·X_CLIENT_SECRET·X_OAUTH2_REFRESH_TOKEN, "
                          "또는 OAuth 1.0a: X_API_KEY·X_API_SECRET·X_ACCESS_TOKEN·X_ACCESS_TOKEN_SECRET).")
    for attempt in range(2):
        headers = {"Authorization": _auth_header(mode, force=attempt > 0), "Content-Type": "application/json"}
        try:
            r = S._S.post(TWEET_URL, json={"text": text}, headers=headers, timeout=15)
        except Exception as e:
            raise XError(502, f"X에 닿지 못했습니다: {type(e).__name__}") from e
        # 저장해 둔 액세스 토큰이 먼저 죽었으면(401) 한 번만 새로 받아 다시 올린다. 401이면 글은 안 올라갔다
        if not (r.status_code == 401 and mode == "oauth2" and attempt == 0):
            break
    if r.status_code not in (200, 201):
        try:
            detail = (r.json().get("detail") or r.json().get("title") or "")
        except ValueError:
            detail = r.text[:200]
        raise XError(502, f"X가 거절했습니다({r.status_code}): {detail}".strip())
    try:
        return r.json()["data"]["id"]
    except (ValueError, KeyError, TypeError) as e:
        raise XError(502, "X 응답에 글 번호가 없습니다.") from e


# ---------------------------------------------------------------- 후보

def collect(now: datetime | None = None, force: bool = False) -> dict:
    """후보를 모아 10분 재사용한다. 바깥이 죽어도 예외 없이 그때까지의 결과와 오류를 돌려준다."""
    global _DATA
    with _collect_lock:  # 두 요청이 겹쳐도 바깥(구글 뉴스 등 32곳)엔 한 번만 묻는다
        now = now or S.now_kst()
        cached = _DATA
        if not force and cached.get("at"):
            try:
                if now - datetime.fromisoformat(cached["at"]) < TTL:
                    return cached
            except (TypeError, ValueError):
                pass
        items, errors = fetch_all()
        try:
            posts = _recent(_load()["posts"], now, days=DEDUPE_DAYS)  # 중복은 최근 이틀만 본다
            cands = stories(items, now, posts, limit=LIMIT)
            _with_excerpts(cands)  # 새 후보가 없으면 옛 후보를 다시 보여 주지 않는다(시간 지난 기사가 올라가지 않게)
        except Exception as e:
            log.exception("X 후보 만들기 실패")
            errors.append(f"후보: {type(e).__name__}")
            cands = []
        data = {"at": now.isoformat(timespec="seconds"), "candidates": cands, "errors": errors,
                "count": len(items)}
        _DATA = data
        return data


def candidates(now: datetime | None = None, limit: int = LIMIT, force: bool = False) -> dict:
    """check.sh가 보는 응답: 남은 한도·마지막 게시 시각·상위 후보(+본문 발췌)."""
    now = now or S.now_kst()
    data = collect(now, force=force)
    st = status(now)
    cands = data.get("candidates") or []
    return {
        "ok": True, "at": data.get("at"), "status": st,
        # 올릴 만한 게 있고 한도·간격이 남았을 때만 true. 피클은 이 값이 true일 때만 깨어난다.
        "wake": bool(cands) and st["remaining"] > 0 and not st["wait"],
        "candidates": cands[:max(1, min(limit, LIMIT))],
        "errors": data.get("errors") or [],
    }


# ---------------------------------------------------------------- 게시

def publish(text: str, story_id: str = "", sources: list[str] | None = None,
            dry_run: bool = False, now: datetime | None = None) -> dict:
    """검증 → (한도·간격·중복) → X 게시 → 이력 기록. dry_run이면 게시·기록 없이 판정만."""
    global _DATA
    now = now or S.now_kst()
    names = [s.strip() for s in (sources or []) if s and s.strip()][:10]
    check = check_text(text)
    if not check["ok"]:
        raise XError(400, " ".join(check["errors"]))
    warnings = check["warnings"]
    line = _sources_line(text)
    if names and line:
        missing = [s for s in names if s.lower() not in line.lower()]
        if missing:
            warnings.append("sources에 적은 언론사가 글의 Sources 줄에 없습니다: " + ", ".join(missing))

    with _lock:
        data = _load()
        posts = _recent(data["posts"], now)
        st = status(now)
        dup = next((p for p in posts if story_id and p.get("story_id") == story_id), None)
        gap = _too_soon(posts, now)
        blocked = (f"오늘 한도({st['limit']}건)를 다 썼습니다." if st["remaining"] <= 0 else None) or gap
        if dry_run:
            return {"ok": True, "dry_run": True, "id": None, "weighted_length": check["weighted_length"],
                    "warnings": warnings, "status": st, "duplicate": bool(dup),
                    # dry_run에서도 실제 게시라면 막혔을 이유를 그대로 보여 준다
                    "would_block": blocked or ("이미 올린 이야기입니다." if dup else None)}
        if blocked:
            raise XError(429, blocked)
        if dup:
            raise XError(409, f"이미 올린 이야기입니다({dup.get('at')}, {(dup.get('title') or '')[:40]}).")
        try:
            tweet_id = post_tweet(text)
        except XError:
            raise
        except Exception as e:  # 예상 밖 오류도 502로
            raise XError(502, f"게시 실패: {type(e).__name__}") from e
        hit = next((c for c in _DATA.get("candidates", []) if c.get("story_id") == story_id), None)
        record = {"at": now.isoformat(timespec="seconds"), "date": now.date().isoformat(), "id": tweet_id,
                  "text": text, "story_id": story_id, "sources": names,
                  "title": (hit or {}).get("title"),
                  "links": [l["url"] for l in (hit or {}).get("links", [])],
                  "keywords": (hit or {}).get("keywords") or []}
        _save({"posts": posts + [record]})
        # 방금 올린 이야기는 다음 후보에서 빠지게 후보 캐시도 비운다
        _DATA = {**_DATA, "candidates": [c for c in _DATA.get("candidates", []) if c.get("story_id") != story_id]}
    log.info("X 게시 완료 %s (%s자, 오늘 %d/%d건): %s", tweet_id, check["weighted_length"],
             st["posted"] + 1, st["limit"], text[:60])
    return {"ok": True, "dry_run": False, "id": tweet_id, "weighted_length": check["weighted_length"],
            "warnings": warnings, "status": status(now)}
