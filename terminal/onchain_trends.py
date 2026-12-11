"""Aggregate market observations; never records account-level data."""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

from . import onchain as OC
from . import sources as S

log = logging.getLogger("terminal.onchain_trends")
PATH = S.CACHE / "onchain-market-trends.json"
SYMBOLS = ("SKHX", "SMSN")
_lock = threading.Lock()
_cache = S.TTLCache(1)


def _read() -> list[dict]:
    try:
        rows = json.loads(PATH.read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("at"), str)
                                                 and isinstance(row.get("markets"), dict) for row in rows):
            raise ValueError("invalid market history")
        return rows
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        log.exception("Could not read on-chain market history")
        return []


def record(stamp: datetime) -> None:
    book = OC._contexts("xyz")
    markets = {}
    for symbol in SYMBOLS:
        ctx = book.get(symbol) or {}
        price, size, funding = (S.num(ctx.get(k)) for k in ("markPx", "openInterest", "funding"))
        if (all(v is not None and math.isfinite(v) for v in (price, size, funding)) and price > 0
                and size >= 0 and math.isfinite(price * size) and math.isfinite(funding * 24 * 365 * 100)):
            markets[symbol] = {"oi_usd": price * size, "funding_apr": funding * 24 * 365 * 100}
    if not markets:
        raise ValueError("no valid on-chain market observations")
    with _lock:
        rows = _read()
        cutoff = stamp.astimezone(timezone.utc) - timedelta(hours=48)
        recent = []
        for row in rows:
            try:
                if datetime.fromisoformat(row["at"]) >= cutoff:
                    recent.append(row)
            except (KeyError, TypeError, ValueError):
                log.warning("Invalid on-chain market observation omitted")
        recent.append({"at": stamp.astimezone(timezone.utc).isoformat(timespec="seconds"), "markets": markets})
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(recent, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, PATH)
        finally:
            tmp.unlink(missing_ok=True)


def aligned_prices(series: dict[str, list[dict]]) -> list[dict]:
    """Align closed hourly candles across markets and normalize from the first shared hour."""
    maps = {}
    for symbol, rows in series.items():
        points = {}
        for row in rows:
            try:
                at, close = int(row["t"]), float(row["c"])
                if math.isfinite(close) and close > 0:
                    points[at] = close
            except (KeyError, TypeError, ValueError):
                continue
        maps[symbol] = points
    if not maps:
        return []
    common = sorted(set.intersection(*(set(points) for points in maps.values())))
    if len(common) < 2:
        return []
    first = common[0]
    return [{"at": datetime.fromtimestamp(at / 1000, timezone.utc).isoformat(timespec="seconds"),
             "values": {symbol: (points[at] / points[first] - 1) * 100 for symbol, points in maps.items()}}
            for at in common]


def _prices() -> list[dict]:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    closed_before = now_ms // 3_600_000 * 3_600_000
    def fetch(symbol: str) -> list[dict]:
        try:
            rows = OC._post({"type": "candleSnapshot", "req": {"coin": symbol, "interval": "1h",
                "startTime": closed_before - 48 * 3_600_000, "endTime": closed_before}})
            return [row for row in rows if isinstance(row, dict) and isinstance(row.get("t"), int)
                    and row["t"] < closed_before]
        except Exception as error:
            log.warning("On-chain hourly candles unavailable (%s): %s", symbol, type(error).__name__)
            return None
    symbols = ("BTC", "ETH", "xyz:SKHX", "xyz:SMSN")
    with ThreadPoolExecutor(max_workers=4) as pool:
        series = dict(zip(symbols, pool.map(fetch, symbols)))
    if any(rows is None for rows in series.values()):  # 한 시장이라도 빠지면 겹치는 시간이 없다: 빈 차트를 15분 두지 않는다
        raise RuntimeError("hourly candles incomplete")
    return aligned_prices(series)


def view() -> dict:
    try:
        prices = _cache.get("hourly", 15 * 60, _prices)
    except RuntimeError:
        prices = _cache.peek("hourly", [])
    with _lock:
        history = _read()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    recent = []
    for row in history:
        try:
            if datetime.fromisoformat(row["at"]) >= cutoff:
                recent.append(row)
        except (TypeError, ValueError):
            log.warning("Invalid on-chain market observation time")
    return {"prices": prices, "market_history": recent,
            "source": "https://app.hyperliquid.xyz/"}
