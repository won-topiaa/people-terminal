"""Long-only buy-and-hold basket valued in USD at observed daily closes."""
from __future__ import annotations

import csv
import io
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date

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
