"""X(트위터) 자동 게시 — 지금 X에서 뜨는 증시·경제 뉴스 하나를 골라, 관련 기사를 더 읽고, 영어로 요약해 올린다.

한 시간에 한 번, 공개 서버에서만(deploy/gce/workers-terminal.service의 XPOST_ENABLED=1 + .env의 X 키 넷):
1. X 뉴스 검색(GET /2/news/search): X가 지금 많이 퍼지는 게시물을 이야기별로 묶은 것. 묶인 게시물 수가 인기.
   이야기 요약은 Grok이 쓴 것이라 틀릴 수 있어 고르는 데만 쓰고, 게시물 내용은 언론 기사에서만 가져온다.
2. 점수: 인기(묶인 게시물 수·X 검색 순서) + 증시·경제 관련도(world.TERMS·종목 기호·주제)
   + 우리가 읽는 RSS(해외 언론·한국 언론 영문판)에서 같은 이야기를 쓴 곳 수. 최근 올린 이야기는 뺀다.
3. 관련 기사 더 찾기: 우리 RSS + 구글 뉴스 검색(제목) + 묶인 게시물에 달린 기사 링크. 결제 없이 읽히는 곳(OUTLETS)은
   본문 앞부분도 읽는다. 두 곳 이상이 썼거나 본문을 읽은 기사가 있어야 쓴다. 아니면 다음 이야기, 그래도 없으면 건너뛴다.
4. Gemini(terminal/ai.py)가 기사에 있는 사실만으로 영어 게시물을 쓰고, 끝에 출처 언론사 이름을 붙인다. 투자 권유·전망 단정 없이.
5. OAuth 1.0a로 POST /2/tweets. 링크가 든 글은 X 요금이 0.015 → 0.20달러라 기본은 링크 없이(XPOST_LINK=1이면 첫 출처 링크).

피클(pickle.com)은 공개 API가 없고 서버가 자동 접근을 허락하지 않는다고 밝혀 두어 연결하지 않았다.

    python -m terminal.xpost          # 미리 보기: 고른 이야기·기사·게시물 글만 보여 주고 올리지 않는다

올리는 건 서버만 한다(손으로 올리는 명령은 없다). 올린 기록이 한 곳(서버 캐시)에만 있어야 같은 이야기를 두 번 올리지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import List
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, Field

from . import ai
from . import krnews as K
from . import sources as S
from . import world as W

log = logging.getLogger("terminal.xpost")

API = "https://api.x.com/2"
PATH = S.CACHE / "xpost.json"
EVERY = timedelta(hours=1)
RETRY = timedelta(minutes=30)
KEEP = timedelta(days=7)            # 올린 기록을 두는 기간(같은 이야기 id 거르기)
SAME_STORY = timedelta(hours=24)    # 이 안에 올린 이야기와 제목이 같으면 다시 올리지 않는다
MAX_AGE_HOURS = 12                  # X 뉴스 검색: 이 시간 안에 갱신된 이야기만
RSS_HOURS = 36
TRY = 3                             # 관련 기사를 못 찾으면 다음 이야기로, 이만큼까지
MAX_CHARS = 280                     # X 글자 수(가중치: 한글·한자 2, 링크 23)
URL_LEN = 23
BODY_CHARS = 1500                   # 기사 본문은 앞부분만
BODIES = 4                          # 본문을 읽는 기사 수
KEYS = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")
NEWS_FIELDS = "id,name,summary,hook,category,contexts,keywords,cluster_posts_results,updated_at"
GNEWS = "https://news.google.com/rss/search?q={q}+when:1d&hl=en-US&gl=US&ceid=US:en"
FIN_TOPICS = re.compile(r"stock|market|financ|econom|business|crypto|bitcoin|invest|bank|trade|earning|commodit|oil|currenc", re.I)
# 결제 없이 읽히는 언론사만(블룸버그·WSJ·FT 등은 구글 뉴스 제목으로만 쓴다). 묶인 게시물의 링크도 이 곳들만 읽는다
OUTLETS = {
    "reuters.com": "Reuters", "apnews.com": "AP", "cnbc.com": "CNBC", "bbc.com": "BBC", "bbc.co.uk": "BBC",
    "theguardian.com": "The Guardian", "finance.yahoo.com": "Yahoo Finance", "investing.com": "Investing.com",
    "marketwatch.com": "MarketWatch", "cnn.com": "CNN", "axios.com": "Axios", "foxbusiness.com": "Fox Business",
    "businessinsider.com": "Business Insider", "fortune.com": "Fortune", "coindesk.com": "CoinDesk",
    "techcrunch.com": "TechCrunch", "aljazeera.com": "Al Jazeera",
    "yna.co.kr": "Yonhap", "koreaherald.com": "Korea Herald", "koreatimes.co.kr": "Korea Times",
    "kedglobal.com": "KED Global", "businesskorea.co.kr": "BusinessKorea",
}
JUNK = re.compile(r"cookie|subscribe|sign up|newsletter|all rights reserved|©|advertisement|javascript", re.I)
# 구글 뉴스에 섞여 나오는 SNS·영상(언론 기사가 아니다)
SOCIAL = re.compile(r"^(facebook|youtube|x|twitter|reddit|linkedin|instagram|tiktok|threads|msn|substack)\b", re.I)
SAME_OUTLET = {"AP News": "AP", "Associated Press": "AP", "Yahoo Finance UK": "Yahoo Finance", "BBC News": "BBC"}
# 같은 이야기인지 볼 때 빼는 시세 움직임·분위기 낱말('비트코인 급락 우려'와 'OpenAI 우려에 급락'이 같은 이야기가 되지 않게)
MOVES = {"tumble", "plunge", "surge", "soar", "slump", "fall", "falling", "rise", "rising", "jump", "drop", "sink", "slide",
         "rally", "gain", "climb", "worrie", "worry", "fear", "concern", "rattle", "hit", "high", "low", "boost", "lift",
         "weigh", "sell", "selloff", "warn", "report", "data", "news", "today", "down", "mixed", "risk", "world", "deal"}

_DATA: dict = {"at": None, "posted": [], "last": None, "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


class Skip(Exception):
    """이번 시간은 올리지 않는다(이유는 메시지)."""


class XError(Exception):
    """X API가 2xx가 아닌 답을 줬다. 메시지는 상태 번호와 X가 준 제목만(키·주소는 넣지 않는다)."""


# ---------------------------------------------------------------- 설정

def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def _queries() -> list[str]:
    q = os.environ.get("XPOST_QUERY") or "stock market|economy"
    return [x.strip() for x in q.split("|") if x.strip()][:5]


def missing() -> list[str]:
    return [k for k in KEYS if not os.environ.get(k, "").strip()]


def enabled() -> bool:
    """서버가 저절로 올리는지. 맥 개발 서버엔 XPOST_ENABLED가 없어 올리지 않는다."""
    return os.environ.get("XPOST_ENABLED") == "1" and os.environ.get("XPOST_PAUSE") != "1" and not missing()


# ---------------------------------------------------------------- 글자 수

_URL = re.compile(r"https?://\S+")
# X는 'Investing.com'처럼 http 없이 도메인 같은 글자도 링크로 바꾼다(23자로 세고, 링크 든 글 요금)
_DOMAIN = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9-]*)\.(?:com|net|org|io|co|ai|news|kr|uk|us|info|biz|app|xyz|me|tv)\b", re.I)


def weighted_len(text: str) -> int:
    """X가 세는 글자 수(twitter-text v3): 라틴 문자 등 1, 그 밖(한글·한자·이모지) 2, 링크는 길이와 상관없이 23."""
    text = unicodedata.normalize("NFC", text)
    n = URL_LEN * len(_URL.findall(text))
    text = _URL.sub("", text)
    n += URL_LEN * len(_DOMAIN.findall(text))
    for ch in _DOMAIN.sub("", text):
        c = ord(ch)
        n += 1 if c <= 4351 or 8192 <= c <= 8205 or 8208 <= c <= 8223 or 8242 <= c <= 8247 else 2
    return n


# ---------------------------------------------------------------- X API

def _pct(s) -> str:
    return quote(str(s), safe="")


def _keys() -> dict:
    return {k: os.environ.get(k, "").strip() for k in KEYS}


def oauth_header(method: str, url: str, params: dict, keys: dict, nonce: str | None = None, stamp: int | None = None) -> str:
    """OAuth 1.0a(HMAC-SHA1) 서명 머리. params는 주소 뒤 질의·폼 값(JSON 본문은 서명에 넣지 않는다)."""
    oauth = {"oauth_consumer_key": keys["X_API_KEY"], "oauth_nonce": nonce or secrets.token_hex(16),
             "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": str(stamp or int(time.time())),
             "oauth_token": keys["X_ACCESS_TOKEN"], "oauth_version": "1.0"}
    pairs = sorted((_pct(k), _pct(v)) for k, v in {**params, **oauth}.items())
    base = "&".join([method.upper(), _pct(url), _pct("&".join(f"{k}={v}" for k, v in pairs))])
    key = f"{_pct(keys['X_API_SECRET'])}&{_pct(keys['X_ACCESS_TOKEN_SECRET'])}"
    oauth["oauth_signature"] = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{_pct(k)}="{_pct(v)}"' for k, v in sorted(oauth.items()))


def _check(r) -> dict:
    if r.status_code // 100 == 2:
        return r.json()
    title = ""
    try:
        j = r.json()
        title = str(j.get("title") or j.get("detail") or "")[:80]
    except ValueError:
        pass
    raise XError(f"{r.status_code} {title}".strip())


def _get(path: str, params: dict) -> dict:
    """읽기: X_BEARER_TOKEN이 있으면 앱 인증, 없으면 사용자 키(OAuth 1.0a)로."""
    url = API + path
    bearer = os.environ.get("X_BEARER_TOKEN", "").strip()
    auth = f"Bearer {bearer}" if bearer else oauth_header("GET", url, params, _keys())
    qs = "&".join(f"{_pct(k)}={_pct(v)}" for k, v in params.items())
    return _check(S._S.get(f"{url}?{qs}", headers={"Authorization": auth}, timeout=15))


def _post_tweet(text: str) -> str:
    url = API + "/tweets"
    r = S._S.post(url, json={"text": text}, headers={"Authorization": oauth_header("POST", url, {}, _keys())}, timeout=20)
    return str(_check(r)["data"]["id"])


def news(queries: list[str]) -> list[dict]:
    """X 뉴스 검색. 같은 이야기는 하나만, _rank는 검색 결과 안의 순서(앞일수록 X가 더 뜬다고 본 것)."""
    seen, out = set(), []
    for q in queries:
        d = _get("/news/search", {"query": q, "max_results": _int("XPOST_NEWS_MAX", 10),
                                  "max_age_hours": MAX_AGE_HOURS, "news.fields": NEWS_FIELDS})
        for i, st in enumerate(d.get("data") or []):
            if st.get("id") and st["id"] not in seen:
                seen.add(st["id"])
                out.append({**st, "_rank": i})
    return out


def _lookup(ids: list[str]) -> list[dict]:
    d = _get("/tweets", {"ids": ",".join(ids), "tweet.fields": "public_metrics,entities,created_at"})
    return d.get("data") or []


# ---------------------------------------------------------------- 이야기 고르기

def _story_tokens(st: dict) -> set[str]:
    return W.tokens(" ".join([st.get("name") or ""] + list(st.get("keywords") or [])))


def _related(toks: set[str], text: str) -> bool:
    """흔한 시장 낱말·움직임 낱말을 빼고 두 낱말 넘게 겹치면 같은 이야기."""
    return len((toks & W.tokens(text)) - W.GENERIC - MOVES) >= 2


def _when(p: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(p["at"])
    except (TypeError, KeyError, ValueError):
        return None


def _posted_before(st: dict, posted: list[dict], now: datetime) -> bool:
    name = W.tokens(st.get("name") or "")
    for p in posted:
        at = _when(p)
        if not at:
            continue
        if p.get("story_id") == st.get("id") and now - at < KEEP:
            return True
        if now - at < SAME_STORY and W._same(name, W.tokens(p.get("name") or "")):
            return True
    return False


def candidates(stories: list[dict], items: list[dict], posted: list[dict], now: datetime) -> list[dict]:
    """증시·경제 이야기만, 점수 높은 순."""
    n = max(1, len(stories))
    out = []
    for st in stories:
        name = (st.get("name") or "").strip()
        if not name or _posted_before(st, posted, now):
            continue
        ctx = st.get("contexts") or {}
        tickers = [t for t in ((ctx.get("finance") or {}).get("tickers") or []) if t]
        rel = W.relevance({"title": name, "summary": st.get("summary") or ""})
        fin = (2 if tickers else 0) + (1 if any(FIN_TOPICS.search(t or "") for t in ctx.get("topics") or []) else 0)
        if rel + fin < 2:
            continue  # 증시·경제와 먼 이야기(연예·스포츠 등)
        toks = _story_tokens(st)
        matches = [it for it in items if _related(toks, it["title"])]
        outlets = sorted({it["source"] for it in matches})
        posts = len(st.get("cluster_posts_results") or [])
        score = rel + fin + math.log2(1 + posts) + 1.5 * min(len(outlets), 4) + (1 - st.get("_rank", 0) / n)
        out.append({"story": st, "score": round(score, 2), "tickers": tickers, "posts": posts,
                    "outlets": outlets, "matches": matches, "tokens": toks})
    return sorted(out, key=lambda c: -c["score"])


# ---------------------------------------------------------------- 관련 기사

def _rss_items(now: datetime) -> list[dict]:
    """해외 언론(world) + 한국 언론 영문판(krnews) RSS, 최근 RSS_HOURS시간."""
    items, _ = W.fetch_all()
    with ThreadPoolExecutor(max_workers=len(K.FEEDS)) as ex:
        for res in ex.map(K._safe, K.FEEDS):
            if not isinstance(res, Exception):
                items += res
    cut = now - timedelta(hours=RSS_HOURS)
    return [it for it in items if it.get("published") and it["published"] >= cut]


def _outlet(url: str) -> str | None:
    host = (urlsplit(url or "").hostname or "").removeprefix("www.")
    return next((name for dom, name in OUTLETS.items() if host == dom or host.endswith("." + dom)), None)


def _readable(url: str) -> bool:
    return bool(_outlet(url)) and not any(p in url for p in W.PAYWALL)


def _search_words(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9$&.'-]+", name or "")
             if len(w.strip("$")) >= 3 and w.lower() not in W.STOP and not re.fullmatch(r"[\d.,$]+", w)]
    return " ".join(words[:7])


def _gnews(words: str, now: datetime) -> list[dict]:
    """구글 뉴스 검색 RSS: 여러 언론사의 제목(링크는 구글 주소라 본문은 읽지 않는다)."""
    if not words:
        return []
    r = S._S.get(GNEWS.format(q=quote(words)), timeout=10, headers={"User-Agent": W.FEED_UA})
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).findall("./channel/item")[:20]:
        title, outlet = W._clean(it.findtext("title")), (it.findtext("source") or "").strip()
        if outlet and title.endswith(" - " + outlet):
            title = title[: -(len(outlet) + 3)].strip()
        outlet = re.sub(r"\.com$", "", SAME_OUTLET.get(outlet, outlet))
        if not title or not outlet or SOCIAL.search(outlet) or W.PAYWALL_TITLE.search(title):
            continue
        try:
            published = parsedate_to_datetime(it.findtext("pubDate")).astimezone(S.KST)
        except (TypeError, ValueError):
            published = None
        if published and now - published > timedelta(hours=RSS_HOURS):
            continue
        out.append({"outlet": outlet, "title": title, "text": "", "link": (it.findtext("link") or "").strip(),
                    "published": published})
    return out


def _page(url: str) -> dict | None:
    """기사 쪽에서 제목과 본문 앞부분(og:description + 문단)."""
    r = S._S.get(url, timeout=8, headers={"User-Agent": W.FEED_UA})
    r.raise_for_status()
    if "html" not in (r.headers.get("content-type") or ""):
        return None
    h = re.sub(r"<(script|style|noscript|svg)\b.*?</\1\s*>", " ", r.text[:800_000], flags=re.S | re.I)
    meta = {}
    for tag in re.findall(r"<meta\b[^>]*>", h, re.I):
        a = {k.lower(): v1 or v2 for k, v1, v2 in re.findall(r'([\w:-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', tag)}
        key = (a.get("property") or a.get("name") or "").lower()
        if key and a.get("content") and key not in meta:
            meta[key] = W._clean(a["content"])
    m = re.search(r"<title[^>]*>(.*?)</title>", h, re.S | re.I)
    title = meta.get("og:title") or (W._clean(m.group(1)) if m else "")
    paras, n = [], 0
    for p in re.findall(r"<p\b[^>]*>(.*?)</p>", h, re.S | re.I):
        t = W._clean(p)
        if len(t) < 60 or JUNK.search(t) or t in paras:
            continue
        paras.append(t)
        n += len(t) + 1
        if n >= BODY_CHARS:
            break
    desc = meta.get("og:description") or meta.get("description") or ""
    text = " ".join(([desc] if desc and not any(desc in p for p in paras) else []) + paras)[:BODY_CHARS]
    return {"title": title, "text": text} if title and len(text) >= 80 else None


def _safe_page(url: str):
    try:
        return _page(url)
    except Exception:
        return None


def _dedup(arts: list[dict]) -> list[dict]:
    """같은 기사는 하나만, 한 언론사는 둘까지, 모두 열 건까지."""
    out = []
    for a in arts:
        t = W.tokens(a["title"])
        if any(a["title"] == b["title"] or (a["outlet"] == b["outlet"] and W._same(t, W.tokens(b["title"]))) for b in out):
            continue
        if sum(1 for b in out if b["outlet"] == a["outlet"]) >= 2:
            continue
        out.append(a)
    return out[:10]


def gather(c: dict, now: datetime, errors: list[str]) -> list[dict]:
    """같은 이야기를 쓴 기사: 우리 RSS(요약 포함) + 구글 뉴스 검색(제목)."""
    old = datetime.min.replace(tzinfo=S.KST)
    arts = [{"outlet": it["source"], "title": it["title"], "text": it.get("summary") or "", "link": it.get("link") or "",
             "published": it.get("published")}
            for it in sorted(c["matches"], key=lambda x: x.get("published") or old, reverse=True)[:6]]
    try:
        arts += [a for a in _gnews(_search_words(c["story"].get("name")), now) if _related(c["tokens"], a["title"])][:6]
    except Exception as e:
        errors.append(f"구글 뉴스: {type(e).__name__}")
    return _dedup(arts)


def enrich(c: dict, arts: list[dict], errors: list[str]) -> tuple[list[dict], int | None]:
    """묶인 게시물을 몇 개 읽어 반응 수와 기사 링크를 얻고, 읽히는 기사는 본문 앞부분을 붙인다."""
    ids = [str(p["post_id"]) for p in c["story"].get("cluster_posts_results") or [] if p.get("post_id")][:_int("XPOST_LOOKUP", 5)]
    engagement, urls = None, []
    if ids:
        try:
            posts = _lookup(ids)
            engagement = sum(sum((p.get("public_metrics") or {}).get(k, 0) for k in
                                 ("like_count", "retweet_count", "reply_count", "quote_count")) for p in posts)
            for p in posts:
                for u in (p.get("entities") or {}).get("urls") or []:
                    link = u.get("unwound_url") or u.get("expanded_url") or ""
                    if _readable(link) and link not in urls:
                        urls.append(link)
        except XError as e:
            errors.append(f"X 게시물: {e}")
        except Exception as e:
            errors.append(f"X 게시물: {type(e).__name__}")
    known = {a["link"] for a in arts}
    todo = list(dict.fromkeys([a["link"] for a in arts if _readable(a["link"])] + [u for u in urls if u not in known]))[:BODIES]
    if todo:
        with ThreadPoolExecutor(max_workers=len(todo)) as ex:
            pages = dict(zip(todo, ex.map(_safe_page, todo)))
        for a in arts:
            pg = pages.get(a["link"])
            if pg and len(pg["text"]) > len(a["text"]):
                a["text"] = pg["text"]
        for u in todo:
            pg = pages.get(u)
            if u not in known and pg and _related(c["tokens"], pg["title"] + " " + pg["text"][:400]):
                arts.append({"outlet": _outlet(u), "title": pg["title"], "text": pg["text"], "link": u, "published": None})
    return _dedup(arts), engagement


def _enough(arts: list[dict]) -> bool:
    return len({a["outlet"] for a in arts}) >= 2 or any(len(a.get("text") or "") >= 200 for a in arts)


# ---------------------------------------------------------------- 글쓰기

class XPostDraft(BaseModel):
    skip: bool = Field(description="True if the articles do not clearly support an accurate post")
    text: str = Field(description="The post in English, plain text, no links")
    sources: List[int] = Field(description="Numbers of the articles the facts came from")


def _ago(t: datetime | None, now: datetime) -> str:
    if not t:
        return ""
    h = int((now - t).total_seconds() // 3600)
    return "just now" if h < 1 else f"{h}h ago"


def _prompt(story: dict, arts: list[dict], budget: int, now: datetime) -> str:
    lines = []
    for i, a in enumerate(arts, 1):
        ago = _ago(a.get("published"), now)
        lines.append(f"[{i}] ({a['outlet']}{', ' + ago if ago else ''}) {a['title']}" + (f"\n    {a['text']}" if a.get("text") else ""))
    kw = ", ".join((story.get("keywords") or [])[:8])
    return f"""You write posts for a global markets news account on X. Write ONE post in English about the story below,
using only facts stated in the numbered news articles.

Rules:
1. Every fact, number and name must come from the articles. Never invent or estimate. If the articles conflict
   or do not clearly support a post, set skip=true.
2. Lead with what happened and the key number. Say why it matters for markets only if an article says so.
3. Neutral news style. No investment advice, price targets, predictions, hype, emojis or questions.
4. At most 2 cashtags or hashtags (e.g. $NVDA, #Fed), only if natural.
5. No links and no outlet names; sources are added after your text.
6. At most {budget} characters.
7. sources: the numbers of the articles you used.

Story trending on X (topic only; it may be inaccurate, do not take facts from it): {story.get('name')}
{('Keywords: ' + kw) if kw else ''}

Articles:
""" + "\n".join(lines)


def _finish(body: str, used: list[dict], link: bool) -> str | None:
    """본문 + 출처 언론사(+ 링크). 280자를 넘으면 뒤쪽 출처부터 뺀다. 그래도 넘으면 None."""
    # 링크는 우리가 정한다(요금 13배). 'Amazon.com'·'Investing.com'도 X가 링크로 바꾸니 이름만 남긴다
    body = re.sub(r"[ \t]+", " ", _DOMAIN.sub(r"\1", _URL.sub("", body or ""))).strip().strip('"').strip()
    if not body:
        return None
    outlets = list(dict.fromkeys(_DOMAIN.sub(r"\1", a["outlet"]) for a in used if a.get("outlet")))[:3]
    url = next((a["link"] for a in used if _readable(a.get("link") or "")), None) if link else None
    while outlets:
        text = f"{body}\n\n{'Sources' if len(outlets) > 1 else 'Source'}: {', '.join(outlets)}" + (f"\n{url}" if url else "")
        if weighted_len(text) <= MAX_CHARS:
            return text
        outlets.pop()
    return None


def compose(story: dict, arts: list[dict], now: datetime, link: bool = False) -> dict:
    budget = MAX_CHARS - 45 - (URL_LEN + 1 if link else 0)  # 출처 줄·링크 자리
    for _ in range(2):
        d = ai.structured(_prompt(story, arts, budget, now), XPostDraft)
        if d is None:
            raise Skip("AI 꺼짐")
        if d.skip:
            raise Skip("AI가 기사만으로는 쓰기 어렵다고 봄")
        used = [arts[i - 1] for i in dict.fromkeys(d.sources) if 1 <= i <= len(arts)]
        if not used:
            raise Skip("AI가 출처를 대지 못함")
        text = _finish(d.text, used, link)
        if text:
            return {"text": text, "used": used}
        budget -= 40  # 길면 한 번 더 짧게
    raise Skip("글이 너무 김")


# ---------------------------------------------------------------- 한 번 돌기

def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _today(posted: list[dict], now: datetime) -> int:
    return sum(1 for p in posted if (_when(p) or now - KEEP).astimezone(S.KST).date() == now.date())


def run(now: datetime, post: bool = False, posted: list[dict] | None = None) -> dict:
    """이야기를 골라 글을 쓰고, post면 올린다. 실패·건너뜀도 결과로 돌려준다(던지지 않는다)."""
    posted = posted or []
    res: dict = {"at": _iso(now), "status": "skipped", "reason": None, "errors": []}
    try:
        if post and _today(posted, now) >= _int("XPOST_DAILY_MAX", 24):
            raise Skip("하루 한도")
        if post and not ai.enabled():
            raise Skip("AI 꺼짐")  # 쓸 수 없으면 X 읽기 요금도 쓰지 않는다
        stories = news(_queries())
        cands = candidates(stories, _rss_items(now), posted, now)
        res["candidates"] = [{"name": c["story"]["name"], "score": c["score"], "posts": c["posts"],
                              "tickers": c["tickers"], "outlets": c["outlets"]} for c in cands[:5]]
        if not cands:
            raise Skip(f"고를 이야기 없음(X 뉴스 {len(stories)}건)")
        chosen = arts = engagement = None
        for c in cands[:TRY]:
            got = gather(c, now, res["errors"])
            if not got:
                continue
            got, engagement = enrich(c, got, res["errors"])
            if _enough(got):
                chosen, arts = c, got
                break
        if not chosen:
            raise Skip("관련 기사 부족")
        st = chosen["story"]
        res["story"] = {"id": st.get("id"), "name": st.get("name"), "tickers": chosen["tickers"],
                        "posts": chosen["posts"], "engagement": engagement}
        res["articles"] = [{"outlet": a["outlet"], "title": a["title"], "link": a["link"], "body": len(a["text"]) >= 200}
                           for a in arts]
        draft = compose(st, arts, now, link=os.environ.get("XPOST_LINK") == "1")
        res["text"], res["sources"] = draft["text"], list(dict.fromkeys(a["outlet"] for a in draft["used"]))
        if post:
            try:
                res["tweet_id"] = _post_tweet(draft["text"])
            except XError as e:
                res["unsure"] = not str(e).startswith("4")  # 5xx: X가 올려 놓고 답만 못 줬을 수도
                raise
            except Exception:
                res["unsure"] = True  # 보낸 뒤 시간 초과·끊김: 올라갔을 수도
                raise
            res["status"] = "posted"
        else:
            res["status"] = "preview"
    except Skip as e:
        res["reason"] = str(e)
    except XError as e:
        res["status"] = "error"
        res["errors"].append(f"X API {e}")
    except Exception as e:
        res["status"] = "error"
        res["errors"].append(type(e).__name__)
    return res


def _recent(now: datetime) -> list[dict]:
    return [p for p in (_DATA.get("posted") or []) if (at := _when(p)) and now - at < KEEP]


def _record(res: dict, now: datetime, posted: list[dict], prev_at: str | None = None) -> dict:
    if res.get("tweet_id") or res.get("unsure"):
        # 올라갔는지 모를 때도 올린 것으로 적어 다시 돌 때 같은 이야기를 두 번 올리지 않는다
        st = res.get("story") or {}
        posted = posted + [{"at": res["at"], "tweet_id": res.get("tweet_id"), "story_id": st.get("id"),
                            "name": st.get("name"), "text": res.get("text"), **({"unsure": True} if res.get("unsure") else {})}]
    last = {k: res.get(k) for k in ("at", "status", "reason", "story", "text", "sources", "tweet_id")}
    # 오류면 지난 시각을 두어 한 시간 대신 RETRY 뒤 다시 돈다(건너뜀은 정상: 한 시간 뒤)
    at = prev_at if res["status"] == "error" else _iso(now)
    return {"at": at, "posted": posted, "last": last, "errors": res["errors"]}


def refresh(now: datetime) -> dict:
    posted = _recent(now)
    return _record(run(now, post=True, posted=posted), now, posted, _DATA.get("at"))


# ---------------------------------------------------------------- 뒤에서 돌기(server.py)

def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("posted"), list):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def _save(obj) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


def stale(now: datetime) -> bool:
    if _tried and now - _tried < RETRY:
        return False
    try:
        return now - datetime.fromisoformat(_DATA["at"]) >= EVERY
    except (TypeError, KeyError, ValueError):
        return True


def refresh_soon(now: datetime) -> None:
    global _running, _tried
    if not enabled():
        return
    with _lock:
        if _running or not stale(now):
            return
        _running, _tried = True, now

    def go():
        global _DATA, _running
        try:
            data = refresh(now)
            with _lock:
                _DATA = data
            _save(data)
            last = data["last"]
            if last.get("tweet_id"):
                log.info("X에 올림: %s (%s)", last["tweet_id"], (last.get("story") or {}).get("name"))
            else:
                log.info("X 게시 %s: %s %s", last.get("status"), last.get("reason") or "", data["errors"] or "")
        except Exception as e:
            log.warning("X 게시 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=go, name="xpost", daemon=True).start()


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    last = _DATA.get("last") or {}
    now = S.now_kst()
    out = {"on": enabled(), "at": _DATA.get("at"), "last": last.get("status"), "reason": last.get("reason"),
           "today": _today(_recent(now), now), "errors": errors()}
    if os.environ.get("XPOST_ENABLED") == "1" and missing():
        out["missing"] = missing()  # 키 이름만(값은 내보내지 않는다)
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m terminal.xpost",
                                 description="X 뉴스 자동 게시 미리 보기(올리지 않음). 올리는 건 공개 서버만 한다")
    ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if missing() and not os.environ.get("X_BEARER_TOKEN", "").strip():
        print("X 키가 없습니다(.env): X_BEARER_TOKEN 또는 " + "·".join(KEYS))
        return 1
    load()
    now = S.now_kst()
    res = run(now, post=False, posted=_recent(now))
    print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    return 0 if res["status"] != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
