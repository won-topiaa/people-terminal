"""Long-only buy-and-hold basket valued in USD at observed daily closes."""
from __future__ import annotations

import csv
import html
import io
import math
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

from requests import HTTPError

from . import backtest as BT
from . import headlines_en as HE
from . import life as L
from . import sources as S
from . import watch as WL

MAX_HOLDINGS = 8
_LISTINGS = S.TTLCache(256)
_FX = S.TTLCache(96)


class InsufficientHistory(LookupError):
    """A selected listing or its required overlapping observations are unavailable."""


def _closes(code: str, end: date) -> dict[date, float]:
    korean = WL.KR_CODE.fullmatch(code)

    def listing():
        if korean:
            data = S._json(f"{S.NAVER_M}/api/stock/{code}/basic")
            return data.get("itemCode") == code and data.get("stockExchangeName") in {"KOSPI", "KOSDAQ"}
        data = S._json(f"{S.NAVER_API}/stock/{code}/basic")
        return (data.get("nationType") == "USA" and data.get("reutersCode") == code
                and (data.get("currencyType") or {}).get("code") == "USD")

    try:
        listed = _LISTINGS.get(code, 86400, listing)
    except HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise InsufficientHistory("unknown listing") from exc
        raise
    if not listed:
        raise InsufficientHistory("unsupported listing")
    return {d: close for d, (_, close) in BT._history("domestic" if korean else "foreign", code, end).items()}


# FRED가 막히면 같은 값(DEXKOUS = 연준 H.10 원/달러)을 연준 H.10 과거 자료 쪽(2000년부터 일별 표)에서
H10_KRW = "https://www.federalreserve.gov/releases/h10/hist/dat00_ko.htm"
_H10_ROW = re.compile(r"<th[^>]*>\s*(\d{1,2}-[A-Za-z]{3}-\d{2})\s*</th>\s*<td[^>]*>\s*([\d.]+)\s*</td>")


def h10_krw(text: str, start: date, end: date) -> dict[date, float]:
    out = {}
    for day, raw in _H10_ROW.findall(text):
        try:
            d = datetime.strptime(day, "%d-%b-%y").date()
        except ValueError:
            continue
        if start <= d <= end and (v := S.num(raw)) is not None and math.isfinite(v) and v > 0:
            out[d] = v
    if len(out) < 2:
        raise ValueError("H.10 원/달러 값이 없습니다")
    return out


def _exchange_rates(start: date, end: date) -> dict[date, float]:
    def load():
        try:
            rows = csv.DictReader(io.StringIO(S.fred_csv("DEXKOUS", start.isoformat(), end.isoformat(), timeout=15).lstrip("\ufeff")))
            if not {"observation_date", "DEXKOUS"}.issubset(rows.fieldnames or []):
                raise ValueError("unexpected FRED response")
            # 날짜 없이 받았으면 전체 기간이 와서 다시 거른다
            return {d: v for r in rows if start <= (d := date.fromisoformat(r["observation_date"])) <= end
                    and (v := S.num(r["DEXKOUS"])) is not None and math.isfinite(v) and v > 0}
        except (HTTPError, OSError, ValueError) as e:
            S.log.warning("FRED 원/달러 실패(%s): 연준 H.10에서 받습니다", type(e).__name__)
        response = S._S.get(H10_KRW, headers={"User-Agent": L.FRED_UA}, timeout=30)
        response.raise_for_status()
        return h10_krw(response.text, start, end)
    return _FX.get((start, end), S.HISTORY_TTL, load)


def simulate(weights: dict[str, int], closes: dict[str, dict[date, float]],
             fx: dict[date, float], start: date, end: date) -> dict:
    """Weights are initial basis points. Use only dates priced for every holding and required FX."""
    days = set.intersection(*(set(closes[c]) for c in weights))
    korean = {c for c in weights if WL.KR_CODE.fullmatch(c)}
    if korean:
        days.intersection_update(fx)
    dates = sorted(d for d in days if start <= d <= end)
    if len(dates) < 2:
        raise InsufficientHistory("not enough common closes")

    def usd(code, day):
        return closes[code][day] / fx[day] if code in korean else closes[code][day]

    base = {c: usd(c, dates[0]) for c in weights}
    peak, drawdown = 1.0, 0.0
    curve = []
    for day in dates:
        value = sum(weight / 10000 * usd(c, day) / base[c] for c, weight in weights.items())
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
        curve.append({"date": day.isoformat(), "return_pct": (value - 1) * 100})
    last = dates[-1]
    return {"currency": "USD", "requested_from": start.isoformat(), "requested_to": end.isoformat(),
            "curve": curve, "return_pct": curve[-1]["return_pct"], "drawdown_pct": drawdown * 100,
            "holdings": [{"code": c, "weight_pct": w / 100, "return_pct": (usd(c, last) / base[c] - 1) * 100}
                         for c, w in weights.items()]}


def view(weights: dict[str, int], start: date, end: date) -> dict:
    with ThreadPoolExecutor(max_workers=4) as pool:
        fx_job = pool.submit(_exchange_rates, start, end) if any(WL.KR_CODE.fullmatch(c) for c in weights) else None
        closes = dict(zip(weights, pool.map(lambda c: _closes(c, end), weights)))
        return simulate(weights, closes, fx_job.result() if fx_job else {}, start, end)


# ---------------------------------------------------------------- 대시보드 데모 계좌
# 2025-01-02(두 시장 모두 그해 첫 거래일) 종가로 한국·미국 대형주 10종목을 1만 달러어치씩(정수 주) 사서 들고 있는 가상 계좌.
# 원화 종목의 매수 환율은 FRED DEXKOUS 2025-01-02 = 1,472.52원.
DEMO_START = date(2025, 1, 2)
DEMO_FX = 1472.52
DEMO = (  # 코드, 이름, 영어 이름, 약칭, 주식 수, 산 값(현지 통화)
    ("005930", "삼성전자", "Samsung Electronics", "SEC", 275, 53400),
    ("000660", "SK하이닉스", "SK hynix", "SKH", 86, 171200),
    ("005380", "현대차", "Hyundai Motor", "HMC", 69, 211500),
    ("035420", "NAVER", "NAVER", "NAVER", 75, 193800),
    ("105560", "KB금융", "KB Financial", "KB", 176, 83400),
    ("AAPL.O", "애플", "Apple", "AAPL", 41, 243.85),
    ("NVDA.O", "엔비디아", "NVIDIA", "NVDA", 72, 138.31),
    ("MSFT.O", "마이크로소프트", "Microsoft", "MSFT", 23, 418.58),
    ("GOOGL.O", "알파벳", "Alphabet", "GOOGL", 52, 189.43),
    ("JPM", "JP모건 체이스", "JPMorgan Chase", "JPM", 41, 240.0),
)
CARD_DAYS = 91  # 대시보드 카드(데모·내 포트폴리오)의 그래프·'3M' 변동 기간
MAX_LOTS = 20     # 내 포트폴리오 거래 수(브라우저에 저장한 목록을 서버가 계산만)


def _fx_daily() -> dict[date, float]:
    """원/달러 일별 종가(네이버, 최근 120거래일쯤)."""
    rows = []
    for page in (1, 2):
        rows += S._history(f"{S.NAVER_M}/front-api/marketIndex/prices?category=exchange&reutersCode=FX_USDKRW"
                           f"&page={page}&pageSize=60")
    out = {}
    for row in rows:
        try:
            day = date.fromisoformat(str(row.get("localTradedAt"))[:10])
        except ValueError:
            continue
        if (v := S.num(row.get("closePrice"))) and v > 0:
            out[day] = v
    return out


def _fx_series(start: date, today: date) -> dict[date, float]:
    """매수일부터의 원/달러: 예전은 FRED(1주쯤 늦게 올라온다), 최근 120거래일은 네이버 종가가 덮는다."""
    out, failed = {}, None
    for load in (lambda: _exchange_rates(start - timedelta(days=10), today), _fx_daily):
        try:
            out.update(load())
        except Exception as e:  # 한쪽만 살아도 그 범위 안이면 계산한다
            failed = e
    if not out or (failed and min(out) > start):
        raise InsufficientHistory("no exchange rates") from failed
    return out


def _on(series: dict[date, float], day: date) -> float | None:
    """그날 또는 그 전 마지막 값(휴장일은 직전 종가)."""
    past = [d for d in series if d <= day]
    return series[max(past)] if past else None


def _fill(series: dict[date, float], days: list[date]) -> list[float | None]:
    """정렬된 날짜마다 그날 또는 직전 값(한 번 훑기)."""
    keys, out, i, last = sorted(series), [], 0, None
    for day in days:
        while i < len(keys) and keys[i] <= day:
            last = series[keys[i]]
            i += 1
        out.append(last)
    return out


def _irr(flows: list[tuple[date, float]], today: date) -> float | None:
    """연환산 내부수익률(XIRR, %). 매수(음수)와 오늘 평가액(양수). 30일이 안 되면 연환산하지 않는다."""
    first = min(d for d, _ in flows)
    if (today - first).days < 30 or not any(a > 0 for _, a in flows):
        return None

    def npv(rate):
        return sum(a / (1 + rate) ** ((d - first).days / 365) for d, a in flows)
    lo, hi = -0.9999, 100.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2 * 100


def track(lots: list[dict], today: date, fx_now: float | None = None, fx_change_pct: float | None = None) -> dict:
    """산 주식(lots: code, shares, price=현지 통화 평균가, date=매수일, fx=선택)을 그날그날 종가·환율로 달러 평가.

    배당·수수료·세금·매도는 없다(사서 들고 있는 가격 수익). 원화 종목은 매수일 환율로 원가를, 그 뒤는 그날 환율로 평가한다.
    """
    codes = list(dict.fromkeys(lot["code"] for lot in lots))
    korean = {c for c in codes if WL.KR_CODE.fullmatch(c)}
    start = min(lot["date"] for lot in lots)
    with ThreadPoolExecutor(max_workers=6) as pool:
        fx_job = pool.submit(_fx_series, start, today) if korean else None
        quotes_job = pool.map(WL.quote, codes)
        bars = dict(zip(codes, pool.map(lambda c: BT._history("domestic" if c in korean else "foreign", c, today), codes)))
        live = dict(zip(codes, quotes_job))
        fx = fx_job.result() if fx_job else {}
    closes = {c: {d: close for d, (_, close) in bars[c].items()} for c in codes}
    for c in codes:
        if not closes[c] and not (live[c] or {}).get("price"):
            raise InsufficientHistory(f"no prices for {c}")
    if korean:
        if not fx_now:
            fx_now, fx_change_pct = fx[max(fx)], None
        fx_prev = fx_now / (1 + fx_change_pct / 100) if fx_change_pct is not None else fx_now
    else:
        fx_now = fx_prev = 1.0

    def rate(code, value):
        return value if code in korean else 1.0

    def paid(lot):
        buy_fx = lot.get("fx") or _on(fx, lot["date"]) if lot["code"] in korean else 1.0
        if not buy_fx:
            raise InsufficientHistory("no exchange rate on purchase date")
        return lot["shares"] * lot["price"] / buy_fx, buy_fx

    costs = [paid(lot) for lot in lots]
    days = sorted({d for c in codes for d in closes[c] if start <= d < today})
    filled = {c: _fill(closes[c], days) for c in codes}
    fx_days = _fill(fx, days) if korean else [1.0] * len(days)
    history = {"dates": [], "value": [], "cost": [], "parts": []}
    for i, day in enumerate(days):
        parts = dict.fromkeys(codes, 0.0)
        cost = 0.0
        for lot, (usd_cost, _) in zip(lots, costs):
            if lot["date"] > day:
                continue
            price = filled[lot["code"]][i] or lot["price"]
            parts[lot["code"]] += lot["shares"] * price / rate(lot["code"], fx_days[i] or fx_now)
            cost += usd_cost
        if cost:
            history["dates"].append(day.isoformat())
            history["value"].append(round(sum(parts.values()), 2))
            history["cost"].append(round(cost, 2))
            history["parts"].append(parts)

    holdings = []
    for code in codes:
        q = live[code] or {}
        mine = [(lot, cost) for lot, cost in zip(lots, costs) if lot["code"] == code]
        price = q.get("price") or (filled[code][-1] if days else None) or mine[0][0]["price"]
        change = q.get("change_pct")
        prev_price = price / (1 + change / 100) if change is not None else price
        shares = sum(lot["shares"] for lot, _ in mine)
        value = shares * price / rate(code, fx_now)
        prev = shares * prev_price / rate(code, fx_prev)
        cost = sum(usd for _, (usd, _) in mine)
        fx_gain = sum(lot["shares"] * price * (1 / fx_now - 1 / buy_fx) for lot, (_, buy_fx) in mine) if code in korean else 0.0
        holdings.append({
            "code": code, "name": q.get("name") or code, "name_en": q.get("name_en") or q.get("name") or code,
            "nation": "KOR" if code in korean else "USA", "currency": "KRW" if code in korean else "USD",
            "shares": shares, "price": price, "change_pct": change,
            "avg_price": sum(lot["shares"] * lot["price"] for lot, _ in mine) / shares,
            "value": value, "day_change": value - prev, "cost": cost, "gain": value - cost,
            "gain_pct": (value / cost - 1) * 100, "fx_gain": fx_gain,
            "irr_pct": _irr([(lot["date"], -usd) for lot, (usd, _) in mine] + [(today, value)], today),
            "lots": [{"date": lot["date"].isoformat(), "shares": lot["shares"], "price": lot["price"], "cost": usd}
                     for lot, (usd, _) in sorted(mine, key=lambda x: x[0]["date"])]})
    holdings.sort(key=lambda x: -x["value"])
    value, cost = sum(x["value"] for x in holdings), sum(x["cost"] for x in holdings)
    prev = value - sum(x["day_change"] for x in holdings)
    fx_gain = sum(x["fx_gain"] for x in holdings)
    for x in holdings:
        x["weight_pct"] = x["value"] / value * 100
    order = [x["code"] for x in holdings]
    history["parts"] = [[round(p[c], 2) for c in order] for p in history["parts"]]
    history["dates"].append(today.isoformat())  # 지금(실시간 시세·환율) 값으로 끝낸다
    history["value"].append(round(value, 2))
    history["cost"].append(round(cost, 2))
    history["parts"].append([round(x["value"], 2) for x in holdings])
    return {"currency": "USD", "start": start.isoformat(), "value": value, "cost": cost,
            "day": {"change": value - prev, "change_pct": (value / prev - 1) * 100 if prev else None},
            "gain": value - cost, "gain_pct": (value / cost - 1) * 100,
            "price_gain": value - cost - fx_gain, "fx_gain": fx_gain, "fx": fx_now if korean else None,
            "irr_pct": _irr([(lot["date"], -usd) for lot, (usd, _) in zip(lots, costs)] + [(today, value)], today),
            "holdings": holdings, "history": history}


def summary(r: dict, today: date) -> dict:
    """track() 결과에 대시보드 카드에 쓸 누적 수익률·3개월 변동(m3)·3개월 추이(curve)를 붙인다.

    추이는 지금 원가에 그날까지의 손익을 얹은 값이다: 그사이 더 산 돈이 '오른 것'으로 보이지 않는다(더 산 적이 없으면 평가액과 같다).
    산 지 3개월이 안 됐으면 m3는 None이고 추이는 원가에서 시작한다.
    """
    hist, since = r["history"], (today - timedelta(days=CARD_DAYS)).isoformat()
    first = next(i for i, d in enumerate(hist["dates"]) if d >= since)
    cost = hist["cost"][-1]
    curve = [round(v - c + cost, 2) for v, c in zip(hist["value"][first:], hist["cost"][first:])]
    if hist["dates"][0] > since:
        m3, curve = None, [cost, *curve]
    else:
        m3 = {"from": hist["dates"][first], "change": r["value"] - curve[0],
              "change_pct": (r["value"] / curve[0] - 1) * 100 if curve[0] else None}
    return {**r, "invested": round(r["cost"], 2), "return_pct": r["gain_pct"], "m3": m3, "curve": curve}


def demo(today: date, fx_now: float | None = None, fx_change_pct: float | None = None) -> dict:
    """대시보드 데모 계좌(카드 요약 + 포트폴리오 화면 전체)."""
    names = {code: (name, name_en, label) for code, name, name_en, label, *_ in DEMO}
    r = track([{"code": code, "shares": shares, "price": bought, "date": DEMO_START, "fx": DEMO_FX}
               for code, _, _, _, shares, bought in DEMO], today, fx_now, fx_change_pct)
    for x in r["holdings"]:
        x["name"], x["name_en"], x["label"] = names[x["code"]]
    return summary(r, today)


# ---------------------------------------------------------------- 보유 종목 소식(네이버 증권 종목 뉴스 · 영어 화면은 구글 뉴스 영어판)
_NEWS = S.TTLCache(256)
NEWS_TTL = 10 * 60
GNEWS_EN = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="
NEWS_TTL_EN = 30 * 60   # 구글 뉴스는 정치·브리핑 뉴스도 같은 서버 주소로 받는다: 종목마다 30분에 한 번만
GNEWS_PAUSE = 15 * 60   # 429(너무 잦음)를 받으면 이만큼 영어 종목 뉴스를 묻지 않는다(직전 값으로)
_gnews_paused_until = 0.0
_QUOTE_PAGE = re.compile(r"\b(stock (price|quote)|price and data|quote price)\b", re.I)  # 시세 화면 링크는 기사가 아니다


def _when(raw: str) -> str | None:
    """네이버 '202612112151'·'20261211022735'(한국 시각) → ISO."""
    raw = re.sub(r"\D", "", str(raw or ""))
    try:
        return datetime.strptime(raw[:12], "%Y%m%d%H%M").replace(tzinfo=S.KST).isoformat()
    except ValueError:
        return None


def _clean(text) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", str(text or "")))).strip()


def _stock_news(code: str) -> list[dict]:
    if WL.KR_CODE.fullmatch(code):
        rows = S._json(f"{S.NAVER_M}/api/news/stock/{code}?pageSize=5&page=1") or []
        items = [x for cluster in rows for x in (cluster.get("items") or [])[:1]]
        return [{"code": code, "kind": "news", "title": _clean(x.get("title")), "summary": _clean(x.get("body"))[:220],
                 "source": x.get("officeName"), "at": _when(x.get("datetime")),
                 "url": f"https://n.news.naver.com/mnews/article/{x.get('officeId')}/{x.get('articleId')}"}
                for x in items if x.get("title") and x.get("officeId") and x.get("articleId")]
    rows = S._json(f"{S.NAVER_API}/news/worldStock/{code}?pageSize=5&page=1") or []
    return [{"code": code, "kind": "news", "title": _clean(x.get("tit")), "summary": _clean(x.get("subcontent"))[:220],
             "source": x.get("ohnm"), "at": _when(x.get("dt")),
             "url": f"https://m.stock.naver.com/worldstock/stock/{code}/total"}
            for x in rows if x.get("tit")]


def _english_news(code: str, name_en: str) -> list[dict]:
    """영어 화면: 회사 영어 이름(미국 종목은 + 티커)으로 구글 뉴스 영어판 최근 7일, 새것부터 5건."""
    global _gnews_paused_until
    if time.time() < _gnews_paused_until:
        raise RuntimeError("google news paused")
    q = f'"{name_en}"' + ("" if WL.KR_CODE.fullmatch(code) else f" {code.split('.')[0]}") + " when:7d"
    r = S._S.get(GNEWS_EN + urllib.parse.quote(q), timeout=10)
    if r.status_code == 429:
        _gnews_paused_until = time.time() + GNEWS_PAUSE
    r.raise_for_status()
    out, seen = [], set()
    for it in ET.fromstring(r.content).findall("./channel/item"):
        title = _clean(it.findtext("title"))
        src = it.find("source")
        outlet = (src.text or "").strip() if src is not None else ""
        if outlet and title.endswith(" - " + outlet):
            title = title[: -(len(outlet) + 3)].strip()
        outlet = HE.source_en(outlet) if outlet else None
        try:
            at = parsedate_to_datetime(it.findtext("pubDate")).astimezone(S.KST).isoformat()
        except (TypeError, ValueError):
            continue
        key = re.sub(r"\W", "", title.lower())
        if not title or key in seen or HE.HANGUL.search(title) or _QUOTE_PAGE.search(title):
            continue
        seen.add(key)
        out.append({"code": code, "kind": "news", "title": title, "summary": None, "source": outlet, "at": at,
                    "url": (it.findtext("link") or "").strip()})
    return sorted(out, key=lambda x: x["at"], reverse=True)[:5]


def news(codes: list[str], now: datetime, names_en: dict[str, str] | None = None) -> list[dict]:
    """종목마다 최근 뉴스 몇 건(10분 캐시). 못 읽은 종목은 건너뛴다.
    names_en(코드 → 영어 이름)을 주면 영어 화면용: 그 이름으로 영어 기사를 찾는다(이름이 없는 종목은 건너뜀)."""
    def one(code):
        if names_en is not None:
            name = names_en.get(code)
            if not name or HE.HANGUL.search(name):
                return []
            key, ttl, fetch = f"en:{code}", NEWS_TTL_EN, lambda: _english_news(code, name)
        else:
            key, ttl, fetch = code, NEWS_TTL, lambda: _stock_news(code)
        try:
            return _NEWS.get(key, ttl, fetch)
        except Exception:
            return _NEWS.peek(key, [])
    with ThreadPoolExecutor(max_workers=6 if names_en is None else 3) as pool:
        rows = [x for found in pool.map(one, codes) for x in found if x.get("at") and x["at"] <= now.isoformat()]
    merged = {}  # 한 기사가 여러 보유 종목에 걸리면 한 번만, 종목을 모아서
    for x in rows:
        hit = merged.setdefault(x["url"] if x["code"] not in x["url"] else (x["url"], x["title"]), {**x, "codes": []})
        hit["codes"].append(x["code"])
    return [{k: v for k, v in x.items() if k != "code"} for x in merged.values()]
