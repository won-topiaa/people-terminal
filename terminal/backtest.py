"""미국 현물 종가 신호 → 다음 한국 정규장 시가 매수·종가 매도."""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from . import sources as S

MAX_DAYS = 1095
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
    def period(rows: list[dict], initial: dict | None) -> dict:
        base = initial or {"strategy_pct": 0.0, "benchmark_pct": 0.0}
        last = rows[-1]
        start_day, end_day = rows[0]["date"], last["date"]
        return {"from": start_day, "to": end_day,
                "return_pct": ((100 + last["strategy_pct"]) / (100 + base["strategy_pct"]) - 1) * 100
                    if base["strategy_pct"] != -100 else None,
                "benchmark_pct": ((100 + last["benchmark_pct"]) / (100 + base["benchmark_pct"]) - 1) * 100
                    if base["benchmark_pct"] != -100 else None,
                "trades": sum(start_day <= trade["date"] <= end_day for trade in trades)}

    annual = []
    for year in sorted({point["date"][:4] for point in curve}):
        indexes = [i for i, point in enumerate(curve) if point["date"].startswith(year)]
        start_index, end_index = indexes[0], indexes[-1]
        annual.append(period(curve[start_index:end_index + 1], curve[start_index - 1] if start_index else None))
    split = max(1, int(len(curve) * 0.7))
    training = period(curve[:split], None)
    holdout = period(curve[split:], curve[split - 1]) if split < len(curve) else None
    return {"curve": curve, "sessions": len(curve), "matched": matched, "trades": len(trades),
            "recent": list(reversed(trades[-10:])), "return_pct": curve[-1]["strategy_pct"],
            "benchmark_pct": curve[-1]["benchmark_pct"], "drawdown_pct": drawdown * 100,
            "avg_pct": total / len(trades) * 100 if trades else None,
            "win_pct": wins / len(trades) * 100 if trades else None,
            "annual": annual, "training": training, "holdout": holdout}


def view(kr: str, us: str, today: date, days: int, direction: str, threshold_bps: int, cost_bps: int) -> dict:
    end = today - timedelta(days=1)
    info = _CACHE.get(("us-info", us), 86400, lambda: S._json(f"{S.NAVER_API}/stock/{us}/basic"))
    if info.get("nationType") != "USA":
        raise LookupError("not a US listing")
    with ThreadPoolExecutor(max_workers=2) as pool:
        kr_history = pool.submit(_history, "domestic", kr, end)
        us_history = pool.submit(_history, "foreign", us, end)
        kr_bars, us_bars = kr_history.result(), us_history.result()
    start = end - timedelta(days=days - 1)
    return {**run(kr_bars, us_bars, start, end, direction, threshold_bps, cost_bps),
            "requested_from": start.isoformat()}
