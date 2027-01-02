"""차트 패턴(한국·미국 주식): 교과서 차트 모양 14가지를 규칙으로 찾아, 모양마다 그에 가장 가까운 종목을 고른다.

시장마다 하루에 한 번, 그날 일봉이 굳은 뒤 훑는다.
- 한국(kr): 코스피·코스닥에서 시가총액이 큰 회사와 거래대금이 많은 종목. 한국 시간 16:40 뒤
- 미국(us): 나스닥·뉴욕·아멕스에 상장된 회사 가운데 시가총액 상위 300곳(ADR 포함). 뉴욕 시간 17:00 뒤
- 탐지·채점: terminal/patterns.py (원본 won-topiaa/ma-radar 의 app/patterns.py)
- 종목 고르기·봉 정리·겹쳐 그릴 선의 좌표: 같은 저장소 app/pattern_scan.py · app/providers/base.py 의 규칙을 옮겼다.
  미국 종목은 원본(S&P500 목록)과 달리, 이 사이트가 대장주에 이미 쓰는 네이버 시가총액 순위에서 고른다.
교과서 정의에 얼마나 가까운지(정석 부합도)만 본다. 오르내림을 미리 알려 주는 신호가 아니다.

numpy 를 쓰는 곳은 patterns.py 하나뿐이고 처음 훑을 때 올린다: numpy 가 없어도 서버와 다른 화면은 그대로 뜬다.
두 시장을 한꺼번에 훑지 않는다: 한 번에 한 시장씩(네이버를 몰아서 두드리지 않게).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import names as N
from . import sources as S

log = logging.getLogger(__name__)
MARKETS = ("kr", "us")
PATHS = {"kr": S.CACHE / "patterns.json", "us": S.CACHE / "patterns-us.json"}
VERSION = 1          # 저장 형식이나 탐지 규칙을 바꾸면 올린다(예전 저장본을 버리고 다시 훑는다)
ZONE = {"kr": S.KST, "us": ZoneInfo("America/New_York")}
# 이 시각(그 시장의 시간)부터 그날 일봉을 확정으로 본다. 한국: 16:30 마감하는 날 + 10분. 미국: 16:00 마감 + 1시간(늦게 고쳐지는 종가까지)
CLOSE_MIN = {"kr": 16 * 60 + 40, "us": 17 * 60}
CHART = {"kr": "domestic", "us": "foreign"}              # 네이버 일봉 주소의 나라 자리
INDEX = {"kr": "index/KOSPI", "us": "index/.INX"}        # 상대강도를 견줄 지수
INDEX_NAME = {"kr": "코스피", "us": "S&P 500"}
EXCHANGES = {"kr": ("KOSPI", "KOSDAQ"), "us": ("NASDAQ", "NYSE", "AMEX")}
CODE = {"kr": re.compile(r"[0-9][0-9A-Z]{5}"), "us": re.compile(r"[A-Z]{1,6}(\.[A-Z]{1,2})?")}   # 화면에 쓰는 종목코드

# 화면 순서(묶음별). terminal/patterns.py 의 PATTERN_KEYS 와 같은 열네 개다(tests/test_pattern_scan.py 가 확인)
KEYS = ("downtrend_break", "uptrend_break",
        "head_shoulders", "inv_head_shoulders", "double_top", "double_bottom", "triple_top", "triple_bottom",
        "triangle", "wedge", "rectangle", "flag",
        "cup_handle", "stage2")

MEGA = 30            # 한국: 시가총액 상위(회사 기준)는 거래대금과 상관없이 늘 본다
LIQUID = 300         # 한국: 나머지 중 거래대금 상위
US_TOP = 300         # 미국: 시가총액 상위 회사 수
US_PAGES = {"NASDAQ": 3, "NYSE": 3, "AMEX": 1}   # 거래소마다 받을 쪽 수(한 쪽 100종목, 시가총액 큰 순). 모자라면 us_universe 가 알린다
US_STOCK_URL = "https://m.stock.naver.com/worldstock/stock/"
TOP = 8              # 모양마다 보여 줄 종목 수(정석 부합도 순, 한 회사에 하나)
CHART_BARS = 200     # 카드에 그릴 봉 수
SPAN_DAYS = 800      # 받을 기간(달력 날짜). 거래일로 약 540개: 탐지는 뒤쪽 500개까지 쓴다
INDEX_BARS = 300     # 상대강도 비교에 쓸 지수 봉 수
MIN_BARS = 60        # 이보다 짧으면(갓 상장) 보지 않는다
PAUSE = 0.25         # 종목 사이에 쉬는 시간(초): 네이버를 몰아서 두드리지 않고, 서버의 다른 일도 숨 쉬게
PROBE = 16           # 처음 이만큼이 모두 실패하면 출처 장애로 보고 그만둔다
MIN_COVER = 0.5      # 이만큼도 못 받았으면 결과를 내지 않고 직전 결과를 둔다
FULL_COVER = 0.9     # 이만큼 받았으면 다 훑은 것으로 본다(몇 종목의 일시 오류로 하루 내내 다시 돌지 않게)
OHLC_REPAIR_TOL = 0.005   # 고가·저가가 시가·종가와 이만큼(종가 대비)까지 어긋난 것은 반올림으로 보고 고친다
GAP = timedelta(minutes=10)       # 어떤 경우에도 이보다 자주 시도하지 않는다
MAX_WAIT = timedelta(hours=2)     # 실패가 이어질 때 다시 해 보는 간격의 상한(10분 → 20분 → … → 2시간)
ERRORS = ("partial", "refresh_failed", "detector_missing")

_EMPTY: dict = {"v": VERSION, "at": None, "day": None, "universe": 0, "scanned": 0, "skipped": 0, "failed": 0,
                "elapsed": None, "partial": False, "errors": [], "counts": {}, "patterns": {}}
# 시장마다 따로 갖는 것
_DATA: dict[str, dict] = {m: dict(_EMPTY) for m in MARKETS}
_tried: dict[str, datetime | None] = {m: None for m in MARKETS}
_checked: dict[str, datetime | None] = {m: None for m in MARKETS}   # 새 일봉이 있는지 마지막으로 확인한 확정 시각(slot). 같은 시각을 두 번 묻지 않는다
_progress: dict[str, tuple[int, int]] = {m: (0, 0) for m in MARKETS}   # 훑는 중: (끝낸 종목 수, 전체)
_RETRY = {m: S.RetryOnFail() for m in MARKETS}
_lock = threading.Lock()
_running: str | None = None        # 지금 훑고 있는 시장. 한 번에 한 시장만 훑는다


def _detector():
    from . import patterns
    return patterns


# ---------------------------------------------------------------- 종목 고르기

def company_key(code: str) -> str:
    """같은 회사면 같은 값. 국내 종목코드는 앞 5자리가 회사다(보통주 …0, 우선주 …5·7·9·K)."""
    code = str(code).upper()
    return code[:5] if len(code) == 6 and code[0].isdigit() else code


def one_per_company(items: list[dict]) -> list[dict]:
    """순위대로 놓인 목록에서 회사마다 첫(가장 높은) 항목만 남긴다."""
    seen: set[str] = set()
    out = []
    for item in items:
        key = company_key(item["code"])
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def universe(rows: list[dict]) -> list[dict]:
    """훑을 종목: 시가총액 상위 MEGA 개 회사 + 나머지 중 거래대금 상위 LIQUID 개. 큰 회사가 앞에 온다."""
    seen: set[str] = set()
    pool = []
    for row in rows:
        cap, value = row.get("cap"), row.get("value")
        if (row["code"] in seen or not isinstance(cap, (int, float)) or not isinstance(value, (int, float))
                or not math.isfinite(cap) or not math.isfinite(value)):
            continue
        seen.add(row["code"])
        pool.append(row)
    mega = one_per_company(sorted(pool, key=lambda r: r["cap"], reverse=True))[:MEGA]
    chosen = {r["code"] for r in mega}
    rest = sorted((r for r in pool if r["code"] not in chosen), key=lambda r: r["value"], reverse=True)[:LIQUID]
    return mega + rest


def listing() -> list[dict]:
    """코스피·코스닥 주식(ETF·ETN 제외)의 이름·시가총액·거래대금. 한 번에 100종목씩 받는다."""
    rows = []
    for market in ("KOSPI", "KOSDAQ"):
        page = 1
        while True:
            data = S._json(f"{S.NAVER_M}/api/stocks/marketValue/{market}?page={page}&pageSize=100")
            stocks = data["stocks"]
            total = int(data["totalCount"])
            if not isinstance(stocks, list) or not 1 <= total <= 10000 or (not stocks and (page - 1) * 100 < total):
                raise ValueError(f"종목 목록이 이상하다: {market} {page}")
            for stock in stocks:
                code, name = str(stock.get("itemCode") or ""), str(stock.get("stockName") or "")
                if stock.get("stockEndType") != "stock" or not re.fullmatch(r"[0-9][0-9A-Z]{5}", code) or not name:
                    continue
                rows.append({"code": code, "name": name, "market": market,
                             "cap": S.num(stock.get("marketValueRaw")), "value": S.num(stock.get("accumulatedTradingValueRaw"))})
            if page * 100 >= total:
                break
            page += 1
    if {r["market"] for r in rows} != {"KOSPI", "KOSDAQ"}:
        raise ValueError("종목 목록이 비었다")
    return rows


_US_NAME_TAIL = re.compile(r"\s*(Class [A-Z]|ADR)$|\s*\(.*?\)")
_US_REUTERS = re.compile(r"[A-Za-z0-9]{1,8}(\.[A-Z]{1,2})?")


def us_name(name) -> str:
    """'알파벳 Class A' → '알파벳' · 'TSMC ADR' → 'TSMC' · 'AMD(어드밴스드 …)' → 'AMD'. 대시보드의 미국 대장주와 같은 규칙."""
    return _US_NAME_TAIL.sub("", str(name or "")).strip()


def us_listing() -> list[dict]:
    """미국 거래소(나스닥·뉴욕·아멕스) 주식(ETF 제외)의 이름·시가총액. 거래소마다 시가총액이 큰 쪽부터 몇 쪽만 받는다.

    rest = 그 거래소 목록에 받은 것 뒤로 더 있는가(us_universe 가 덜 받지 않았는지 볼 때 쓴다).
    """
    rows = []
    for exchange, pages in US_PAGES.items():
        rest = False
        for page in range(1, pages + 1):
            data = S._json(f"{S.NAVER_API}/stock/exchange/{exchange}/marketValue?page={page}&pageSize=100")
            stocks = data["stocks"]
            total = int(data["totalCount"])
            if not isinstance(stocks, list) or not 1 <= total <= 20000 or (not stocks and (page - 1) * 100 < total):
                raise ValueError(f"종목 목록이 이상하다: {exchange} {page}")
            for stock in stocks:
                symbol = str(stock.get("symbolCode") or "").strip().upper()
                code = re.sub(r"\s+", ".", symbol)            # 'BRK B' → 'BRK.B'
                reuters = str(stock.get("reutersCode") or "")
                name = us_name(stock.get("stockName"))
                if (stock.get("stockEndType") != "stock" or not CODE["us"].fullmatch(code)
                        or not _US_REUTERS.fullmatch(reuters) or not name):
                    continue
                rows.append({"code": code, "reuters": reuters, "name": name,
                             "name_en": N.us_name(stock.get("stockNameEng"), symbol), "market": exchange,
                             "cap": S.num(stock.get("marketValueRaw")), "url": US_STOCK_URL + reuters})
            rest = page * 100 < total
            if not rest:
                break
        for row in rows:
            if row["market"] == exchange:
                row["rest"] = rest
    if not {"NASDAQ", "NYSE"} <= {r["market"] for r in rows}:
        raise ValueError("종목 목록이 비었다")
    return rows


def us_universe(rows: list[dict]) -> list[dict]:
    """훑을 미국 종목: 시가총액 상위 US_TOP 개 회사. 같은 회사의 다른 주식(알파벳 A·C, 버크셔 A·B)은 큰 것 하나만.

    거래소 목록을 앞쪽 몇 쪽만 받으므로, 받지 않은 쪽에 더 큰 회사가 남아 있을 수 있으면(그 거래소에서 받은
    가장 작은 회사가 우리 커트라인보다 크면) 틀린 목록을 내지 않고 오류로 알린다.
    """
    seen: set[str] = set()
    pool = []
    for row in rows:
        cap = row.get("cap")
        if row["code"] in seen or not isinstance(cap, (int, float)) or not math.isfinite(cap) or cap <= 0:
            continue
        seen.add(row["code"])
        pool.append(row)
    picks, names, bases = [], set(), set()
    for row in sorted(pool, key=lambda r: r["cap"], reverse=True):
        base = row["code"].split(".")[0]              # 'BRK.A'·'BRK.B' → 'BRK'
        if row["name"] in names or base in bases:
            continue
        names.add(row["name"])
        bases.add(base)
        picks.append(row)
        if len(picks) == US_TOP:
            break
    if picks:
        cut = picks[-1]["cap"] if len(picks) == US_TOP else 0
        for exchange in sorted({r["market"] for r in pool if r.get("rest")}):
            if min(r["cap"] for r in pool if r["market"] == exchange) > cut:
                raise ValueError(f"{exchange} 목록을 덜 받았다")
    return picks


# ---------------------------------------------------------------- 일봉

def clean(rows) -> dict:
    """네이버 일봉 → 날짜 오름차순 목록 묶음. 값이 이상한 봉은 버린다(거래정지일은 시가·고가·저가가 0으로 온다).

    규칙은 원본 validate_candles 와 같다: 같은 날짜는 뒤의 것, 양수·유한한 값만, 고가·저가가 시가·종가와
    조금(0.5%) 어긋난 것은 넓혀 고치고 그보다 크게 어긋난 봉은 버린다.
    """
    if not isinstance(rows, list):
        raise ValueError("일봉이 목록이 아니다")
    by_day: dict[str, tuple] = {}
    for row in rows:
        try:
            raw = str(row["localDate"])
            day = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])).isoformat() if len(raw) == 8 else None
            o, h, lo, c = (float(row[k]) for k in ("openPrice", "highPrice", "lowPrice", "closePrice"))
        except (KeyError, TypeError, ValueError):
            continue
        if day is None or any(math.isnan(x) for x in (o, h, lo, c)):
            continue
        try:
            volume = float(row.get("accumulatedTradingVolume"))
        except (TypeError, ValueError):
            volume = math.nan
        by_day[day] = (o, h, lo, c, volume)   # 같은 날짜가 또 오면 뒤의 것
    days: list[str] = []
    cols: tuple[list, ...] = ([], [], [], [], [])
    for day in sorted(by_day):
        o, h, lo, c, volume = by_day[day]
        low_body, high_body, tol = min(o, c), max(o, c), abs(c) * OHLC_REPAIR_TOL
        if (not all(math.isfinite(x) and x > 0 for x in (o, h, lo, c))
                or lo - low_body > tol or high_body - h > tol):
            continue
        days.append(day)
        for col, x in zip(cols, (o, max(h, high_body), min(lo, low_body), c, volume)):
            col.append(x)
    return {"dates": days, "open": cols[0], "high": cols[1], "low": cols[2], "close": cols[3], "volume": cols[4]}


def confirmed(bars: dict, now: datetime, market: str = "kr") -> dict:
    """오늘 일봉은 장이 끝나 값이 굳은 뒤(한국 16:40 · 뉴욕 17:00)에만 쓴다. 그 전이면 떼어 낸다.
    '오늘'과 시각은 그 시장의 시간으로 본다(일봉의 날짜가 그 시장 날짜다)."""
    now = now.astimezone(ZONE[market])
    if bars["dates"] and bars["dates"][-1] == now.date().isoformat() and now.hour * 60 + now.minute < CLOSE_MIN[market]:
        return {k: v[:-1] for k, v in bars.items()}
    return bars


def _chart(kind: str, now: datetime, market: str = "kr") -> dict:
    now = now.astimezone(ZONE[market])
    start = now.date() - timedelta(days=SPAN_DAYS)
    url = f"{S.NAVER_API}/chart/{CHART[market]}/{kind}/day?startDateTime={start:%Y%m%d}&endDateTime={now:%Y%m%d}"
    return confirmed(clean(S._json(url)), now, market)


# ---------------------------------------------------------------- 찾은 모양 → 화면용

def _price(value: float):
    """원 단위 값은 정수로(저장본·응답이 작아진다). 달러 같은 소수는 둘째 자리(센트)까지."""
    return int(value) if float(value).is_integer() else round(value, 2)


def overlay_points(hit, n: int) -> list[dict]:
    """탐지기가 준 선(탐지 구간의 봉 번호, 값) → 카드 차트의 봉 번호.

    탐지 구간(뒤쪽 300봉)과 차트(뒤쪽 200봉)는 마지막 봉이 같아 번호만 밀면 된다.
    차트 왼쪽 밖에서 들어오는 선은 왼쪽 끝에서 잘라 그 자리의 값을 잇는다.
    """
    shift = int(hit.detail.get("_ctx_len", n)) - n
    out = []
    for overlay in hit.overlays:
        raw = [(int(i) - shift, float(v)) for i, v in overlay["points"]]
        if not all(math.isfinite(v) for _, v in raw):
            continue
        points = []
        for j, (i, v) in enumerate(raw):
            if i >= 0:
                points.append([min(i, n - 1), round(v, 2)])
            elif j + 1 < len(raw) and raw[j + 1][0] > 0:
                ni, nv = raw[j + 1]
                points.append([0, round(v + (nv - v) * (0 - i) / (ni - i), 2)])
        if len(points) >= 2:
            out.append({"name": str(overlay.get("name", "")), "points": points})
    return out


def found_in(stock: dict, bars: dict, hits: dict) -> dict[str, dict]:
    """한 종목에서 맞은 모양들 → {모양: 화면에 보낼 것}. 차트 봉은 종목마다 한 번만 만들어 같이 쓴다."""
    n = min(CHART_BARS, len(bars["dates"]))
    chart = None
    extra = {k: stock[k] for k in ("name_en", "url") if stock.get(k)}   # 미국 종목: 영어 이름 · 네이버 종목 화면
    out = {}
    for key in KEYS:
        hit = hits.get(key)
        if hit is None or not hit.matched or not math.isfinite(float(hit.score)):
            continue
        if chart is None:
            chart = {"dates": bars["dates"][-n:], **{k[0]: [_price(x) for x in bars[k][-n:]]
                                                    for k in ("open", "high", "low", "close")}}
        out[key] = {"code": stock["code"], "name": stock["name"], "market": stock["market"], **extra,
                    "score": round(float(hit.score), 1), "summary": hit.summary,
                    "summary_en": hit.summary_en or hit.summary, "overlays": overlay_points(hit, n), **chart}
    return out


def rank(found: list[dict[str, dict]]) -> tuple[dict, dict]:
    """종목별로 찾은 것 → (모양마다 정석 부합도 상위 TOP 개, 모양마다 맞은 회사 수)."""
    patterns, counts = {}, {}
    for key in KEYS:
        ranked = one_per_company(sorted((f[key] for f in found if key in f), key=lambda m: m["score"], reverse=True))
        patterns[key], counts[key] = ranked[:TOP], len(ranked)
    return patterns, counts


# ---------------------------------------------------------------- 훑기

def collect(now: datetime, index: dict | None = None, market: str = "kr") -> dict:
    detector = _detector()
    started = time.monotonic()
    index = index or _chart(INDEX[market], now, market)
    if len(index["dates"]) < 2:
        raise ValueError(f"{INDEX_NAME[market]} 일봉이 없다")
    day = index["dates"][-1]
    index_close = detector.np.asarray(index["close"][-INDEX_BARS:], dtype=float)
    picks = us_universe(us_listing()) if market == "us" else universe(listing())
    if not picks:
        raise ValueError("훑을 종목이 없다")
    found, failed, skipped = [], 0, 0
    for i, stock in enumerate(picks):
        _progress[market] = (i, len(picks))
        if i:
            time.sleep(PAUSE)
        try:
            bars = _chart(f"item/{stock.get('reuters') or stock['code']}", now, market)
            if len(bars["dates"]) < MIN_BARS or bars["dates"][-1] != day:
                skipped += 1   # 갓 상장했거나 그날 거래가 없었다(거래정지): 오류가 아니다
                continue
            hits = detector.run_all(detector.bars_of(bars["dates"], bars["open"], bars["high"], bars["low"],
                                                     bars["close"], bars["volume"]), index_close)
            found.append(found_in(stock, bars, hits))
        except Exception as error:  # 한 종목의 오류로 전체를 버리지 않는다
            failed += 1
            log.info("차트 패턴(%s): %s 건너뜀 (%s)", market, stock["code"], type(error).__name__)
            if failed == i + 1 >= PROBE:
                raise RuntimeError("처음 종목들의 시세를 하나도 받지 못했다") from error
    _progress[market] = (len(picks), len(picks))
    cover = 1 - failed / len(picks)
    if cover < MIN_COVER:
        raise RuntimeError(f"시세를 절반도 받지 못했다({failed}/{len(picks)})")
    patterns, counts = rank(found)
    partial = cover < FULL_COVER
    return {"v": VERSION, "at": S.now_kst().isoformat(timespec="seconds"), "day": day, "universe": len(picks),
            "scanned": len(found), "skipped": skipped, "failed": failed,
            "elapsed": round(time.monotonic() - started, 1), "partial": partial,
            "errors": ["partial"] if partial else [], "counts": counts, "patterns": patterns}


def _valid(data, market: str = "kr") -> bool:
    """저장본이 이 코드가 만든 모양인가(형식이 바뀌었거나 깨졌으면 버리고 다시 훑는다)."""
    try:
        if (data["v"] != VERSION or datetime.fromisoformat(data["at"]).utcoffset() is None
                or not date.fromisoformat(data["day"]) or type(data["partial"]) is not bool
                or any(e not in ERRORS for e in data["errors"]) or set(data["counts"]) != set(KEYS)
                or set(data["patterns"]) != set(KEYS)
                or any(type(data[k]) is not int or data[k] < 0 for k in ("universe", "scanned", "skipped", "failed"))):
            return False
        for key in KEYS:
            matches = data["patterns"][key]
            if type(data["counts"][key]) is not int or not len(matches) <= min(TOP, data["counts"][key]):
                return False
            for m in matches:
                n = len(m["dates"])
                if (not CODE[market].fullmatch(m["code"]) or not m["name"] or not 1 <= n <= CHART_BARS
                        or m["market"] not in EXCHANGES[market]
                        or not isinstance(m["score"], (int, float)) or not math.isfinite(m["score"])
                        or not isinstance(m["summary"], str) or not isinstance(m["summary_en"], str)
                        or any(len(m[k]) != n for k in "ohlc")
                        or any(not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for k in "ohlc" for x in m[k])
                        or any(not isinstance(d, str) or not date.fromisoformat(d) for d in m["dates"])
                        or ("name_en" in m and (not isinstance(m["name_en"], str) or not m["name_en"]))
                        or ("url" in m and (market != "us" or not isinstance(m["url"], str)
                                            or not m["url"].startswith(US_STOCK_URL)
                                            or not _US_REUTERS.fullmatch(m["url"][len(US_STOCK_URL):])))):
                    return False
                for overlay in m["overlays"]:
                    if (not isinstance(overlay["name"], str) or len(overlay["points"]) < 2
                            or any(type(i) is not int or not 0 <= i < n or not isinstance(v, (int, float))
                                   or not math.isfinite(v) for i, v in overlay["points"])):
                        return False
        return True
    except (KeyError, TypeError, ValueError):
        return False


def load() -> None:
    for market in MARKETS:
        try:
            data = json.loads(PATHS[market].read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as error:
            log.warning("차트 패턴(%s) 저장본을 읽지 못했다: %s", market, type(error).__name__)
            continue
        if _valid(data, market):
            _DATA[market] = data
        else:
            log.warning("차트 패턴(%s) 저장본이 지금 형식과 달라 다시 훑는다", market)


def _save(data: dict, market: str = "kr") -> None:
    path = PATHS[market]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


def slot(now: datetime, market: str = "kr") -> datetime:
    """now 이전의 가장 가까운 평일 확정 시각(한국 16:40 · 뉴욕 17:00, 그 시장의 시간).
    이때마다 새 일봉이 굳을 수 있다(휴장일이면 새 봉이 없다)."""
    now = now.astimezone(ZONE[market])
    at = now.replace(hour=CLOSE_MIN[market] // 60, minute=CLOSE_MIN[market] % 60, second=0, microsecond=0)
    if now < at:
        at -= timedelta(days=1)
    while at.weekday() >= 5:
        at -= timedelta(days=1)
    return at


def _wait(failed: bool, market: str = "kr") -> timedelta:
    return min(MAX_WAIT, GAP * 2 ** max(0, _RETRY[market].fails - 1)) if failed else GAP


def refresh_soon(now: datetime) -> None:
    """새 일봉이 굳은 시장만 다시 훑는다: 확정 시각(한국 평일 16:40 · 뉴욕 평일 17:00) 뒤 첫 확인에서 지수 일봉 날짜를
    보고, 새 날이면 훑는다. 실패했거나 덜 받았으면 10분 뒤부터 간격을 늘려 가며 다시 한다.
    한 번에 한 시장만 훑는다: 둘 다 할 일이 있으면 한국 먼저, 미국은 그다음 부름(1분 뒤)에."""
    global _running
    with _lock:
        if _running:
            return
        for market in MARKETS:
            local = now.astimezone(ZONE[market])
            due = slot(local, market)
            failed = bool(_DATA[market]["errors"]) or not _DATA[market]["at"]
            if _tried[market] and local - _tried[market] < _wait(failed, market):
                continue
            if not failed and _checked[market] is not None and _checked[market] >= due:
                continue
            _running, _tried[market] = market, local
            break
        else:
            return
    threading.Thread(target=_run, args=(local, due, market), name=f"patterns-{market}", daemon=True).start()


def _run(now: datetime, due: datetime, market: str = "kr") -> None:
    global _running
    try:
        try:
            _detector()
        except ImportError:
            log.warning("차트 패턴: numpy 가 없어 훑지 못한다")
            with _lock:
                _DATA[market] = {**_DATA[market], "errors": ["detector_missing"]}
            _RETRY[market].record(True)
            return
        index = _chart(INDEX[market], now, market)
        with _lock:
            have = _DATA[market]
        if have["at"] and not have["errors"] and index["dates"] and have["day"] == index["dates"][-1]:
            _checked[market] = due     # 휴장일이거나 다시 켠 것: 이미 그날 것을 갖고 있다
            _RETRY[market].record(False)
            return
        data = collect(now, index, market)
        _save(data, market)
        with _lock:
            _DATA[market] = data
        _checked[market] = due
        _RETRY[market].record(bool(data["errors"]))
        log.info("차트 패턴(%s): %s 기준 %d종목 훑음(건너뜀 %d · 실패 %d) %.0f초",
                 market, data["day"], data["scanned"], data["skipped"], data["failed"], data["elapsed"])
    except Exception as error:
        log.warning("차트 패턴(%s) 훑기 실패: %s", market, type(error).__name__)
        with _lock:
            _DATA[market] = {**_DATA[market], "errors": ["refresh_failed"]}
        _RETRY[market].record(True)
    finally:
        with _lock:
            _running = None
            _progress[market] = (0, 0)


def status() -> dict:
    with _lock:
        return {market: {k: _DATA[market][k] for k in ("at", "day", "scanned", "errors")} for market in MARKETS}


def view(pattern: str | None = None, market: str = "kr") -> dict:
    """한 시장의 모양별 종목 수와 상태. pattern 을 주면 그 모양의 종목(차트 봉·겹쳐 그릴 선 포함)도 같이."""
    with _lock:
        data, running, progress = _DATA[market], _running == market, _progress[market]
    state = ("unavailable" if data["errors"] and not data["at"] else "loading" if not data["at"]
             else "stale" if "refresh_failed" in data["errors"] or "detector_missing" in data["errors"]
             else "partial" if data["partial"] else "ready")
    out = {"market": market, "markets": list(MARKETS), "status": state, "refreshing": running,
           "progress": {"done": progress[0], "total": progress[1]} if running and progress[1] else None,
           "at": data["at"], "day": data["day"], "universe": data["universe"], "scanned": data["scanned"],
           "errors": data["errors"], "top": TOP, "keys": list(KEYS),
           "counts": {key: data["counts"].get(key, 0) for key in KEYS},
           **({"caps": US_TOP} if market == "us" else {"mega": MEGA, "liquid": LIQUID})}
    if pattern is not None:
        out["pattern"] = pattern
        # 영어 이름: 미국 종목은 훑을 때 받아 둔 것, 한국 종목은 이름 사전(DART 공식 영문명)
        out["matches"] = [{**m, "name_en": m.get("name_en") if market == "us" else N.en(m["name"])}
                          for m in data["patterns"].get(pattern, [])]
    return out
