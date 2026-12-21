"""증권사 목표주가와 코스피 목표치.

- 종목 · 국내 증권사: 네이버 증권 종목분석 리포트. 목록(/api/research/stock/{code}) → 상세(/api/research/company/{id})의
  goalPrice·opinion. 증권사마다 가장 최근 리포트 1건(180일 안). 종목마다 6시간 캐시, 상세는 바뀌지 않아 id로 디스크에 모은다.
  삼성·KB·NH·한국투자처럼 리포트를 공개 사이트에 올리지 않는 증권사는 여기 없다.
- 종목 · 미국 증권사, 코스피 목표치(국내·미국 증권사): 구글 뉴스 제목을 모아 두고 새 제목이 있을 때만 AI(Gemini)가
  (증권사, 종목/코스피, 목표치)를 뽑는다. 증권사 이름과 숫자가 실제 제목에 있는 것만 남긴다(지어낸 숫자를 막는다). 6시간마다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import List, Optional

from pydantic import BaseModel, Field

from . import ai
from . import headlines_en as HE
from . import politics as PO
from . import research as RS
from . import sources as S
from . import world as W

log = logging.getLogger("terminal.targets")

PATH = S.CACHE / "targets.json"
REPORTS_PATH = S.CACHE / "broker_reports.json"
EVERY = timedelta(hours=6)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
STOCK_DAYS = 180      # 종목 목표가는 반년 안의 것만
KOSPI_DAYS = 120      # 코스피 목표치는 넉 달 안의 것만
POOL_DAYS = 180
POOL = 1500
BATCH = 80            # AI 한 번에 보내는 제목 수
KR_TTL = 6 * 3600
KR_BROKERS = 10       # 종목마다 국내 증권사 최대 수
KEEP_REPORTS = 6000

_GOOGLE = PO._GOOGLE
REPORT_URL = "https://m.stock.naver.com/investment/research/company/{}"

# 미국 대표 증권사: 키 → (영어 이름, 한국어 이름, 제목에서 찾는 이름들)
US_BROKERS = {
    "goldman": ("Goldman Sachs", "골드만삭스", ("골드만삭스", "골드만", "Goldman")),
    "morgan_stanley": ("Morgan Stanley", "모건스탠리", ("모건스탠리", "모건 스탠리", "Morgan Stanley")),
    "jpmorgan": ("JPMorgan", "JP모건", ("JP모건", "제이피모건", "J.P.모건", "JP Morgan", "JPMorgan", "J.P. Morgan")),
    "citi": ("Citi", "씨티", ("씨티그룹", "씨티", "시티그룹", "Citi")),
    "bofa": ("BofA Securities", "뱅크오브아메리카", ("뱅크오브아메리카", "BofA", "BoA", "BOA", "메릴린치")),
    "jefferies": ("Jefferies", "제프리스", ("제프리스", "Jefferies")),
    "bernstein": ("Bernstein", "번스타인", ("번스타인", "Bernstein")),
}
# 국내 증권사: 네이버 표기 → 영어 이름. 앞의 것은 코스피 전망 제목에서 찾는 대표 증권사(이름들)
KR_BROKERS_EN = {
    "삼성증권": "Samsung Securities", "미래에셋증권": "Mirae Asset Securities", "한국투자증권": "Korea Investment & Securities",
    "NH투자증권": "NH Investment & Securities", "KB증권": "KB Securities", "키움증권": "Kiwoom Securities",
    "신한투자증권": "Shinhan Securities", "하나증권": "Hana Securities", "대신증권": "Daishin Securities",
    "메리츠증권": "Meritz Securities", "한화투자증권": "Hanwha Investment & Securities", "유안타증권": "Yuanta Securities Korea",
    "교보증권": "Kyobo Securities", "IBK투자증권": "IBK Securities", "iM증권": "iM Securities", "DS투자증권": "DS Investment & Securities",
    "유진투자증권": "Eugene Investment & Securities", "SK증권": "SK Securities", "LS증권": "LS Securities",
    "현대차증권": "Hyundai Motor Securities", "BNK투자증권": "BNK Securities", "상상인증권": "Sangsangin Securities",
    "다올투자증권": "Daol Investment & Securities", "흥국증권": "Heungkuk Securities", "부국증권": "Bookook Securities",
    "신영증권": "Shinyoung Securities", "한양증권": "Hanyang Securities", "케이프투자증권": "Cape Investment & Securities",
    "리딩투자증권": "Leading Investment & Securities", "한국IR협의회": "Korea IR Council", "나이스디앤비": "NICE D&B",
    "카카오페이증권": "KakaoPay Securities", "토스증권": "Toss Securities", "우리투자증권": "Woori Investment & Securities",
}
KR_ALIASES = {
    "삼성증권": ("삼성증권",), "미래에셋증권": ("미래에셋증권", "미래에셋"), "한국투자증권": ("한국투자증권", "한투증권", "한국투자"),
    "NH투자증권": ("NH투자증권", "NH투자", "NH증권"), "KB증권": ("KB증권",), "키움증권": ("키움증권", "키움"),
    "신한투자증권": ("신한투자증권", "신한투자", "신한증권"), "하나증권": ("하나증권",), "대신증권": ("대신증권",),
    "메리츠증권": ("메리츠증권", "메리츠"), "한화투자증권": ("한화투자증권",), "유안타증권": ("유안타증권", "유안타"),
    "교보증권": ("교보증권",), "IBK투자증권": ("IBK투자증권",), "iM증권": ("iM증권",), "유진투자증권": ("유진투자증권",),
    "SK증권": ("SK증권",), "LS증권": ("LS증권",), "현대차증권": ("현대차증권",), "다올투자증권": ("다올투자증권",),
    "신영증권": ("신영증권",), "상상인증권": ("상상인증권",), "BNK투자증권": ("BNK투자증권",),
}
# 제목의 줄임말 → 종목 이름(이 외엔 정식 이름이 제목에 있어야 한다)
COMPANY_ALIASES = {"삼성전자": ("삼전",), "SK하이닉스": ("하이닉스", "하닉", "닉스"), "LG에너지솔루션": ("LG엔솔", "엔솔"),
                   "삼성바이오로직스": ("삼바",), "현대자동차": ("현대차",), "삼성전기": ("삼전기",)}

OPINION_EN = {"매수": "Buy", "적극매수": "Strong Buy", "강력매수": "Strong Buy", "단기매수": "Trading Buy", "중립": "Hold",
              "보유": "Hold", "비중확대": "Overweight", "비중축소": "Underweight", "매도": "Sell", "시장수익률": "Market Perform",
              "투자의견없음": "Not Rated", "없음": "Not Rated"}

US_QUERIES = [(k, f"{names[1]} 목표가 when:90d") for k, names in US_BROKERS.items()]
KOSPI_QUERIES = ["코스피 목표치 when:90d", "코스피 전망 상단 증권 when:90d", "코스피 밴드 증권사 when:90d",
                 "코스피 목표 골드만삭스 OR 모건스탠리 OR JP모건 OR 씨티 when:90d", "내년 코스피 전망 증권 when:60d"]
FEEDS = [("stock", q) for _, q in US_QUERIES] + [("kospi", q) for q in KOSPI_QUERIES]

_DATA: dict = {"at": None, "pool": [], "asked": [], "stocks": {}, "kospi": {}, "errors": []}
_REPORTS: dict = {}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None
_KR = S.TTLCache(max_items=600)
_naver = threading.Semaphore(3)


# ---------------------------------------------------------------- 제목 속 숫자

# 30만9천원 → 309000, 262만원 → 2620000, 4,600 → 4600, 1만 → 10000, 5천 → 5000. 연도·%·배 같은 수는 뺀다
# ('만' 뒤 숫자는 붙어 있을 때만 이어 읽는다: '1만 2027년'은 10000)
_AMOUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*만(?:(\d{1,4})(천)?(?![\d,.]))?|(\d[\d,]*(?:\.\d+)?)\s*천|"
                     r"(\d[\d,]*(?:\.\d+)?)(?![\d,.]|\s*(?:년|월|일|%|％|배|조|억|분기|개|명|위|차|호|bp|주|거래일|시간))")


def amounts(text: str) -> set[int]:
    out = set()
    for m in _AMOUNT.finditer(text or ""):
        try:
            if m.group(1):
                v = float(m.group(1).replace(",", "")) * 10000
                if m.group(2):
                    v += float(m.group(2).replace(",", "")) * (1000 if m.group(3) else 1)
            elif m.group(4):
                v = float(m.group(4).replace(",", "")) * 1000
            else:
                v = float(m.group(5).replace(",", ""))
        except ValueError:
            continue
        out.add(round(v))
    return out


def _in_title(value: int | None, title: str) -> bool:
    return value is not None and any(abs(v - value) <= max(1, value * 0.002) for v in amounts(title))


def _found(aliases, title: str) -> bool:
    return any(a in title for a in aliases)


# ---------------------------------------------------------------- 국내 증권사(네이버 리포트)

def _get(url: str):
    with _naver:
        r = S._S.get(url, timeout=10)
    r.raise_for_status()
    return r.json()


def _int(v) -> int | None:
    try:
        n = int(float(str(v).replace(",", "")))
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def _report(rid: int) -> dict:
    """리포트 상세(목표가·의견·작성일 주가). 한 번 받으면 바뀌지 않는다."""
    key = str(rid)
    if key in _REPORTS:
        return _REPORTS[key]
    c = (_get(f"{S.NAVER_M}/api/research/company/{rid}") or {}).get("researchContent") or {}
    rec = {"goal": _int(c.get("goalPrice")), "opinion": (c.get("opinion") or "").strip() or None, "price": _int(c.get("priceAtWriteDate"))}
    with _lock:
        _REPORTS[key] = rec
    return rec


def opinion_en(op: str | None) -> str | None:
    if not op:
        return None
    key = op.replace(" ", "")
    if key in OPINION_EN:
        return OPINION_EN[key]
    if re.fullmatch(r"[A-Za-z /().-]+", op):
        return op.strip().title().replace("N/R", "Not Rated").replace("Nr", "NR")
    return None


def broker_en(name: str) -> str:
    return KR_BROKERS_EN.get(name) or HE.source_en(name) or name


def kr_targets(code: str, today: date) -> list[dict]:
    """국내 증권사별 가장 최근 목표가(180일 안, 최대 KR_BROKERS곳), 새것부터."""
    def get():
        rows = _get(f"{S.NAVER_M}/api/research/stock/{code}?pageSize=40&page=1") or []
        cut = (today - timedelta(days=STOCK_DAYS)).isoformat()
        latest = {}
        for r in rows:
            name, when = (r.get("brokerName") or "").strip(), (r.get("writeDate") or "")[:10]
            if name and when >= cut and name not in latest and r.get("researchId"):
                latest[name] = r
        picked = list(latest.values())[:KR_BROKERS]
        with ThreadPoolExecutor(max_workers=3) as ex:
            details = list(ex.map(lambda r: _safe_report(r["researchId"]), picked))
        out = []
        for r, d in zip(picked, details):
            if not d or not d.get("goal"):
                continue
            name = r["brokerName"].strip()
            out.append({"broker": name, "broker_en": broker_en(name), "region": "KR", "target": d["goal"],
                        "opinion": d.get("opinion"), "opinion_en": opinion_en(d.get("opinion")), "price_then": d.get("price"),
                        "date": r["writeDate"][:10], "title": (r.get("title") or "").strip(), "url": REPORT_URL.format(r["researchId"])})
        HE.want_sources(x["broker"] for x in out if x["broker"] not in KR_BROKERS_EN)
        _save_reports()
        return out
    return _KR.get(code, KR_TTL, get)


def _safe_report(rid):
    try:
        return _report(rid)
    except Exception as e:
        log.info("리포트 %s 상세 실패: %s", rid, type(e).__name__)
        return None


def _save_reports() -> None:
    with _lock:
        items = list(_REPORTS.items())[-KEEP_REPORTS:]
    _write(REPORTS_PATH, dict(items))


# ---------------------------------------------------------------- 미국 증권사·코스피(뉴스 + AI)

class StockTarget(BaseModel):
    id: int = Field(description="제목 번호")
    broker: str = Field(description="미국 증권사 키: goldman, morgan_stanley, jpmorgan, citi, bofa, jefferies, bernstein 중 하나")
    company: str = Field(description="한국 상장 종목의 정식 한국어 이름(예: 삼전→삼성전자, 하닉·닉스→SK하이닉스)")
    target: int = Field(description="새 목표주가(원, 정수). 예: 30만9천원 → 309000")
    previous: Optional[int] = Field(None, description="제목에 이전 목표가가 있으면 그 값(원, 정수)")


class KospiTarget(BaseModel):
    id: int = Field(description="제목 번호")
    broker: str = Field(description="증권사 이름, 제목 표기 그대로(예: 삼성증권, 키움증권, JP모건, 모건스탠리)")
    target: int = Field(description="코스피 목표치 또는 전망 밴드 상단(포인트, 정수). 예: 1만 → 10000, 5천 → 5000")
    low: Optional[int] = Field(None, description="전망 밴드 하단(포인트, 정수). 없으면 비운다")
    horizon: str = Field("", description="제목에 나온 시점(예: 2027년, 12개월, 연말, 상반기). 없으면 빈 문자열")
    scenario: str = Field("base", description="base(기본), bull(제목에 강세·낙관 시나리오라고 쓴 경우), bear(약세·비관 시나리오) 중 하나. '상단'·'밴드'만 있으면 base")


class Extracted(BaseModel):
    stock_targets: List[StockTarget] = Field(default_factory=list)
    kospi_targets: List[KospiTarget] = Field(default_factory=list)


def _prompt(items: list[dict]) -> str:
    lines = "\n".join(f"{i}. {x['title']}" for i, x in enumerate(items))
    brokers = ", ".join(f"{k}({v[1]})" for k, v in US_BROKERS.items())
    return f"""아래는 증권사 목표주가·코스피 전망 관련 뉴스 제목이다. 제목에 적힌 숫자만 옮겨라. 추측하거나 계산하지 마라.

1) stock_targets: 미국 증권사 [{brokers}]가 한국 상장 종목에 제시한 목표주가.
   - 한 제목에 종목·증권사가 여럿이면 각각 따로. '글로벌 IB'처럼 증권사 이름이 없거나 목표주가 숫자가 없으면 넣지 않는다.
   - 'A→B'나 'A에서 B로'면 target=B, previous=A. 다른 종목의 숫자와 섞지 마라.
2) kospi_targets: 증권사(국내·미국)가 제시한 코스피 지수 목표치나 전망 밴드.
   - 밴드면 target=상단, low=하단. 코스닥·S&P 등 다른 지수는 넣지 않는다. 증권사 이름이 없으면 넣지 않는다.

[제목]
{lines}"""


def parse_feed(kind: str, xml_bytes: bytes, now: datetime) -> list[dict]:
    return [{**x, "kind": kind} for x in PO.parse("google", xml_bytes, 100, now)]


def _fetch(feed: tuple[str, str], now: datetime) -> list[dict]:
    kind, q = feed
    r = W._S.get(_GOOGLE + urllib.parse.quote(q), timeout=10, headers={"User-Agent": W.FEED_UA})
    r.raise_for_status()
    return parse_feed(kind, r.content, now)


def merge(old: list[dict], fresh: list[dict], now: datetime) -> list[dict]:
    cut = now - timedelta(days=POOL_DAYS)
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


_HAS_NUM = re.compile(r"\d")


def relevant(x: dict) -> bool:
    """AI에 보낼 만한 제목: 숫자가 있고, 미국 증권사 + 목표(주)가 또는 코스피 + 목표·전망·밴드·상단."""
    t = x["title"]
    if not _HAS_NUM.search(t):
        return False
    us = any(_found(v[2], t) for v in US_BROKERS.values())
    if us and "목표" in t:
        return True
    return ("코스피" in t or "KOSPI" in t.upper()) and bool(re.search(r"목표|전망|밴드|상단|간다|제시", t))


def _directory() -> dict[str, dict]:
    return {r["name"]: r for r in (RS.snapshot("companies") or {}).get("rows") or [] if r.get("name") and r.get("code")}


def _article(x: dict) -> dict:
    return {"date": x["published"][:10], "title": x["title"], "source": x["source"], "link": x["link"]}


_BULL = re.compile(r"강세|낙관|최대|불\s*케이스|bull", re.I)
_BEAR = re.compile(r"약세|비관|최악|베어|bear", re.I)


def _scenario(value: str, title: str) -> str:
    """강세·약세는 제목에 그 말이 있을 때만(밴드 '상단'을 강세로 잘못 붙이는 것을 막는다)."""
    v = (value or "").strip().lower()
    return v if (v == "bull" and _BULL.search(title)) or (v == "bear" and _BEAR.search(title)) else "base"


def sanitize(got: Extracted, items: list[dict], directory: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """AI가 뽑은 것 중 증권사 이름·종목·숫자가 실제 제목에 있는 것만."""
    stocks, kospi = [], []
    for s in got.stock_targets:
        if not 0 <= s.id < len(items):
            continue
        x, key = items[s.id], s.broker.strip().lower()
        title = x["title"]
        row = directory.get(s.company.strip())
        if key not in US_BROKERS or not _found(US_BROKERS[key][2], title) or not row:
            continue
        if not _found((row["name"], *COMPANY_ALIASES.get(row["name"], ())), title):
            continue
        if not 1000 <= s.target <= 50_000_000 or not _in_title(s.target, title):
            continue
        prev = s.previous if s.previous and _in_title(s.previous, title) and s.previous != s.target else None
        stocks.append({"code": row["code"], "broker": key, "target": s.target, "previous": prev, **_article(x)})
    for k in got.kospi_targets:
        if not 0 <= k.id < len(items):
            continue
        x = items[k.id]
        title = x["title"]
        if "코스피" not in title and "KOSPI" not in title.upper():
            continue
        name = k.broker.strip()
        broker = next((b for b, v in US_BROKERS.items() if _found(v[2], name) and _found(v[2], title)), None)
        if not broker:
            broker = next((b for b, al in KR_ALIASES.items() if _found(al, name) and _found(al, title)), None)
        if not broker or not 1000 <= k.target <= 30000 or not _in_title(k.target, title):
            continue
        low = k.low if k.low and k.low < k.target and _in_title(k.low, title) else None
        scenario = _scenario(k.scenario, title)
        kospi.append({"broker": broker, "target": k.target, "low": low, "horizon": k.horizon.strip()[:20],
                      "scenario": scenario, **_article(x)})
    return stocks, kospi


def _newest(old: dict | None, new: dict) -> dict:
    return new if not old or (new["date"], new["link"]) >= (old["date"], old["link"]) else old


def refresh(now: datetime) -> dict:
    prev = _DATA
    fresh, errs = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for feed, res in zip(FEEDS, ex.map(lambda f: _safe(f, now), FEEDS)):
            if isinstance(res, Exception):
                errs.append(f"{feed[1].split(' when')[0]} {type(res).__name__}")
            else:
                fresh += res
    pool = merge(prev.get("pool") or [], fresh, now)
    data = {**prev, "at": now.isoformat(timespec="seconds"), "pool": pool, "ai_error": None,
            "errors": [f"목표가 뉴스: {', '.join(errs[:3])}"] if errs else []}
    asked = set(prev.get("asked") or [])
    todo = [x for x in pool if x["key"] not in asked and relevant(x)]
    stocks = {c: dict(v) for c, v in (prev.get("stocks") or {}).items()}
    kospi = dict(prev.get("kospi") or {})
    failed = bool(errs)  # 한 곳이라도 못 읽으면 6시간 대신 RETRY 뒤 다시
    if ai.enabled() and todo:
        directory = _directory()
        for i in range(0, len(todo), BATCH):
            chunk = todo[i:i + BATCH]
            try:
                got = ai.structured(_prompt(chunk), Extracted)
            except Exception as e:  # 이번 묶음은 다음 갱신 때 다시
                data["ai_error"] = type(e).__name__
                failed = True
                break
            if got is None:
                break
            st, ko = sanitize(got, chunk, directory)
            for s in st:
                rec = {k: s[k] for k in ("target", "previous", "date", "title", "source", "link")}
                stocks.setdefault(s["code"], {})[s["broker"]] = _newest(stocks.get(s["code"], {}).get(s["broker"]), rec)
            for k in ko:
                rec = {f: k[f] for f in ("target", "low", "horizon", "scenario", "date", "title", "source", "link")}
                kospi[k["broker"]] = _newest(kospi.get(k["broker"]), rec)
            asked.update(x["key"] for x in chunk)
        data["ai_at"] = data["at"]
    pool_keys = {x["key"] for x in pool}
    data.update(stocks=stocks, kospi=kospi, asked=[k for k in asked if k in pool_keys], retry=failed)
    return data


def _safe(feed, now):
    try:
        return _fetch(feed, now)
    except Exception as e:
        return e


# ---------------------------------------------------------------- 화면

def _name(key: str) -> tuple[str, str, str]:
    """(한국어, 영어, 지역)"""
    if key in US_BROKERS:
        return US_BROKERS[key][1], US_BROKERS[key][0], "US"
    return key, KR_BROKERS_EN.get(key, key), "KR"


def _label(rec: dict) -> dict:
    return {**rec, "source_en": HE.source_en(rec.get("source")), "title_en": HE.en(rec.get("title"))}


def us_targets(code: str, today: date, price: float | None = None) -> list[dict]:
    cut = (today - timedelta(days=STOCK_DAYS)).isoformat()
    out = []
    for key, rec in ((_DATA.get("stocks") or {}).get(code) or {}).items():
        if rec["date"] < cut:
            continue
        if price and not 0.2 <= rec["target"] / price <= 5:  # 다른 종목 숫자를 잘못 붙인 경우를 거른다
            continue
        ko, en, region = _name(key)
        out.append({"broker": ko, "broker_en": en, "region": region, **_label(rec)})
    HE.want(x["title"] for x in out)
    return sorted(out, key=lambda x: x["date"], reverse=True)


def kospi_view(today: date, level: float | None = None) -> dict | None:
    cut = (today - timedelta(days=KOSPI_DAYS)).isoformat()
    items = []
    for key, rec in (_DATA.get("kospi") or {}).items():
        if rec["date"] < cut or (level and not 0.4 <= rec["target"] / level <= 3):
            continue
        ko, en, region = _name(key)
        items.append({"broker": ko, "broker_en": en, "region": region, **_label(rec), "scenario": _scenario(rec.get("scenario"), rec["title"])})
    if not items:
        return None
    HE.want(x["title"] for x in items)
    items.sort(key=lambda x: (x["region"] != "KR", -x["target"]))
    return {"at": _DATA.get("ai_at") or _DATA.get("at"), "days": KOSPI_DAYS, "items": items}


def stock_view(code: str, today: date, price: float | None = None) -> dict:
    kr, err = [], None
    try:
        kr = kr_targets(code, today)
    except Exception as e:
        err = type(e).__name__
        kr = _KR.peek(code) or []
    if price:
        kr = [x for x in kr if 0.2 <= x["target"] / price <= 5]
    return {"code": code, "days": STOCK_DAYS, "kr": kr, "us": us_targets(code, today, price), "error": err,
            "us_at": _DATA.get("ai_at") or _DATA.get("at")}


# ---------------------------------------------------------------- 상태

def _write(path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load() -> None:
    global _DATA, _REPORTS
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("pool"), list) and isinstance(d.get("stocks"), dict):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass
    try:
        r = json.loads(REPORTS_PATH.read_text(encoding="utf-8"))
        if isinstance(r, dict):
            _REPORTS = r
    except (OSError, ValueError):
        pass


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
            _write(PATH, data)
            log.info("목표가 뉴스: 종목 %d · 코스피 %d · 제목 %d %s", sum(len(v) for v in data["stocks"].values()),
                     len(data["kospi"]), len(data["pool"]), data["errors"] + ([f"AI {data['ai_error']}"] if data.get("ai_error") else []) or "")
        except Exception as e:
            log.warning("목표가 뉴스 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False

    threading.Thread(target=run, daemon=True, name="targets").start()


def status() -> dict:
    d = _DATA
    return {"at": d.get("at"), "ai_at": d.get("ai_at"), "stocks": sum(len(v) for v in (d.get("stocks") or {}).values()),
            "kospi": len(d.get("kospi") or {}), "headlines": len(d.get("pool") or []), "ai_error": d.get("ai_error"),
            "errors": d.get("errors") or []}
