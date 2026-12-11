"""Long-only buy-and-hold basket valued in USD at observed daily closes."""
from __future__ import annotations

import csv
import io
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from requests import HTTPError

from . import backtest as BT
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


def _exchange_rates(start: date, end: date) -> dict[date, float]:
    def load():
        response = S._S.get(L.FRED_CSV, params={"id": "DEXKOUS", "cosd": start.isoformat(), "coed": end.isoformat()},
                            headers={"User-Agent": L.FRED_UA}, timeout=15)
        response.raise_for_status()
        rows = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
        if not {"observation_date", "DEXKOUS"}.issubset(rows.fieldnames or []):
            raise ValueError("unexpected FRED response")
        return {date.fromisoformat(r["observation_date"]): v for r in rows
                if (v := S.num(r["DEXKOUS"])) is not None and math.isfinite(v) and v > 0}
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
DEMO_DAYS = 91  # 그래프·'3M' 변동 기간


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


def _on(series: dict[date, float], day: date) -> float | None:
    """그날 또는 그 전 마지막 값(휴장일은 직전 종가)."""
    past = [d for d in series if d <= day]
    return series[max(past)] if past else None


def demo(today: date, fx_now: float | None = None, fx_change_pct: float | None = None) -> dict:
    """데모 계좌의 지금 평가액(USD)·누적 수익률·1일·3개월 변동·3개월 추이. 원화 종목은 그날 환율로 달러 환산."""
    codes = [row[0] for row in DEMO]
    korean = {c for c in codes if WL.KR_CODE.fullmatch(c)}
    with ThreadPoolExecutor(max_workers=4) as pool:
        fx_job = pool.submit(_fx_daily)
        bars = dict(zip(codes, pool.map(lambda c: BT._history("domestic" if c in korean else "foreign", c, today), codes)))
        fx = fx_job.result()
    if not fx:
        raise InsufficientHistory("no exchange rates")
    closes = {c: {d: close for d, (_, close) in bars[c].items()} for c in codes}
    live = {q["code"]: q for q in WL.quotes(codes) if q.get("price")}
    if not fx_now:
        fx_now, fx_change_pct = fx[max(fx)], None
    fx_prev = fx_now / (1 + fx_change_pct / 100) if fx_change_pct is not None else fx_now

    def usd(code, price, rate):
        return price / rate if code in korean else price

    curve, first = [], None
    since = today - timedelta(days=DEMO_DAYS)
    for day in sorted({d for c in codes for d in closes[c] if since <= d < today}):
        prices, rate = [_on(closes[c], day) for c in codes], _on(fx, day)
        if rate is None or None in prices:
            continue
        curve.append(sum(row[4] * usd(c, p, rate) for row, c, p in zip(DEMO, codes, prices)))
        first = first or day
    if not curve:
        raise InsufficientHistory("no common closes")

    holdings, value, prev, cost = [], 0.0, 0.0, 0.0
    for code, name, name_en, label, shares, bought in DEMO:
        q = live.get(code) or {}
        price = q.get("price") or _on(closes[code], today)
        if price is None:
            raise InsufficientHistory(f"no price for {code}")
        change = q.get("change_pct")
        now_usd, paid = shares * usd(code, price, fx_now), shares * usd(code, bought, DEMO_FX)
        value += now_usd
        cost += paid
        prev += shares * usd(code, price / (1 + change / 100) if change is not None else price, fx_prev)
        holdings.append({"code": code, "name": name, "name_en": name_en, "label": label,
                         "nation": "KOR" if code in korean else "USA", "shares": shares,
                         "value": round(now_usd, 2), "return_pct": (now_usd / paid - 1) * 100})
    for x in holdings:
        x["weight_pct"] = x["value"] / value * 100
    holdings.sort(key=lambda x: -x["value"])
    curve.append(value)
    return {"start": DEMO_START.isoformat(), "currency": "USD", "invested": round(cost, 2), "value": round(value, 2),
            "return_pct": (value / cost - 1) * 100,
            "day": {"change": value - prev, "change_pct": (value / prev - 1) * 100},
            "m3": {"from": first.isoformat(), "change": value - curve[0], "change_pct": (value / curve[0] - 1) * 100},
            "curve": [round(v, 2) for v in curve], "holdings": holdings}
