"""미국 현물 종가 신호 → 다음 한국 정규장 시가 매수·종가 매도."""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from . import sources as S

MAX_DAYS = 365
_CACHE = S.TTLCache(96)
Bars = dict[date, tuple[float, float]]


def _bars(rows: list[dict]) -> Bars:
    bars = {}
    for row in rows:
        opened, closed = S.num(row.get("openPrice")), S.num(row.get("closePrice"))
        if (opened is None or closed is None or not all(math.isfinite(p) and p > 0 for p in (opened, closed))
                or S.num(row.get("accumulatedTradingVolume")) == 0):
            continue
        bars[date.fromisoformat(row["localDate"])] = (opened, closed)
    return bars


def _history(market: str, code: str, end: date) -> Bars:
    def load():
        start = end - timedelta(days=MAX_DAYS + 30)
        data = S._json(f"{S.NAVER_API}/chart/{market}/item/{code}/day?startDateTime={start:%Y%m%d}&endDateTime={end:%Y%m%d}")
        rows = (data.get("result") or []) if isinstance(data, dict) else data
        return _bars(rows)
    return _CACHE.get((market, code, end), S.HISTORY_TTL, load)


def run(kr: Bars, us: Bars, start: date, end: date, direction: str, threshold_bps: int, cost_bps: int) -> dict:
    """US dates are New York session dates; KR dates are Seoul session dates."""
    us_days = sorted(d for d in us if d < end)
    if len(us_days) < 2:
        raise LookupError("not enough US sessions")
    curve, trades = [], []
    i = matched = wins = 0
    cumulative = benchmark = peak = 1.0
    drawdown = total = 0.0
    cost = cost_bps / 10000
    for day, (opened, closed) in sorted(kr.items()):
        if day > end:
            break
        before = i
        # A US close on the same local calendar date is after that day's KR open.
        while i < len(us_days) and us_days[i] < day:
            i += 1
        if day < start:
            continue
        net = closed / opened - 1 - cost
        benchmark *= 1 + net
        # Use only the latest new signal. Never trade an old signal again on a US holiday.
        if i > before and i >= 2:
            matched += 1
            signal_day = us_days[i - 1]
            signal = us[signal_day][1] / us[us_days[i - 2]][1] - 1
            signed = signal if direction == "up" else -signal
            if round(signed * 10000, 8) >= threshold_bps:
                cumulative *= 1 + net
                peak = max(peak, cumulative)
                drawdown = min(drawdown, cumulative / peak - 1)
                wins += net > 0
                total += net
                trades.append({"date": day.isoformat(), "us_date": signal_day.isoformat(),
                               "signal_pct": signal * 100, "return_pct": net * 100})
        curve.append({"date": day.isoformat(), "strategy_pct": (cumulative - 1) * 100,
                      "benchmark_pct": (benchmark - 1) * 100})
    if not curve or not matched:
        raise LookupError("no paired sessions")
    return {"curve": curve, "sessions": len(curve), "matched": matched, "trades": len(trades),
            "recent": list(reversed(trades[-10:])), "return_pct": curve[-1]["strategy_pct"],
            "benchmark_pct": curve[-1]["benchmark_pct"], "drawdown_pct": drawdown * 100,
            "avg_pct": total / len(trades) * 100 if trades else None,
            "win_pct": wins / len(trades) * 100 if trades else None}


def view(kr: str, us: str, today: date, days: int, direction: str, threshold_bps: int, cost_bps: int) -> dict:
    end = today - timedelta(days=1)
    info = _CACHE.get(("us-info", us), 86400, lambda: S._json(f"{S.NAVER_API}/stock/{us}/basic"))
    if info.get("nationType") != "USA":
        raise LookupError("not a US listing")
    with ThreadPoolExecutor(max_workers=2) as pool:
        kr_history = pool.submit(_history, "domestic", kr, end)
        us_history = pool.submit(_history, "foreign", us, end)
        kr_bars, us_bars = kr_history.result(), us_history.result()
    return run(kr_bars, us_bars,
               end - timedelta(days=days - 1), end, direction, threshold_bps, cost_bps)
