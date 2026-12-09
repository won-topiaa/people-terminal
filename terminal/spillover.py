"""Short-lived, aggregate-only observations of crypto/stock HIP-3 account positions.

Wallets are discovered from recent SKHX/SMSN fills and held in memory for at
most three hours. They are never written to disk or returned to clients. Only
completed, cohort-suppressed event aggregates are persisted.
"""
from __future__ import annotations

import json
import copy
import logging
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import onchain as OC
from . import onchain_trends as OT
from . import sources as S

log = logging.getLogger("terminal.spillover")
SAMPLE_EVERY = 5 * 60
ACCOUNT_TTL = 3 * 60 * 60
MAX_ACCOUNTS = 60
MIN_COHORT = 5
SHOCK_WINDOW = 15
SHOCK_DROP = -0.03
FOLLOWUP = 30 * 60
SAMPLE_WINDOW = 10 * 60
WALLET = re.compile(r"^0x[0-9a-fA-F]{40}$")
CRYPTO = ("BTC", "ETH")
STOCKS = {"SKHX": "xyz:SKHX", "SMSN": "xyz:SMSN"}
EVENTS_PATH = S.CACHE / "onchain-spillover.json"

_lock = threading.Lock()
_sample_lock = threading.Lock()
_running = False
_last_started = 0.0
_accounts: dict[str, float] = {}
_samples: list[dict] = []
_events: list[dict] = []
_loaded = False


def _load() -> None:
    global _loaded, _events
    with _lock:
        if _loaded:
            return
        _loaded = True
        try:
            data = json.loads(EVENTS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                _events = [x for x in data if isinstance(x, dict) and x.get("status") == "complete"][-20:]
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.warning("Spillover aggregate history could not be loaded")


def _persist() -> None:
    tmp = EVENTS_PATH.with_suffix(".tmp")
    try:
        EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        completed = [event for event in _events if event.get("status") == "complete"][-20:]
        tmp.write_text(json.dumps(completed, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, EVENTS_PATH)
    except OSError:
        log.exception("Spillover aggregate history could not be saved")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            log.exception("Could not remove temporary spillover file")


def _post_positions(address: str) -> dict[str, float] | None:
    try:
        main, stocks = OC._post({"type": "clearinghouseState", "user": address}), \
            OC._post({"type": "clearinghouseState", "user": address, "dex": "xyz"})
        values: dict[str, float] = {}
        for state, symbols in ((main, CRYPTO), (stocks, tuple(STOCKS.values()))):
            for entry in state.get("assetPositions", []):
                position = entry.get("position") or {}
                coin = position.get("coin")
                if coin not in symbols:
                    continue
                size = S.num(position.get("szi"))
                if size is not None and math.isfinite(size):
                    values[coin] = size
        return values
    except Exception as error:
        log.debug("Spillover position sample unavailable: %s", type(error).__name__)
        return None


def _shock_rows(coin: str, now_ms: int) -> list[tuple[int, float]]:
    start = now_ms - 24 * 60 * 1000
    rows = OC._post({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1m",
                                                         "startTime": start, "endTime": now_ms}})
    points = []
    for row in rows:
        try:
            stamp, close = int(row["t"]), float(row["c"])
            if close > 0 and math.isfinite(close):
                points.append((stamp, close))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(points)


def detect_shocks(points: list[tuple[int, float]], now_ms: int | None = None) -> list[dict]:
    """Find fresh crossings into a 15-minute close-to-close fall of at least 3%."""
    if len(points) <= SHOCK_WINDOW + 1:
        return []
    now_ms = now_ms or int(time.time() * 1000)
    fresh_after = now_ms - 2 * SAMPLE_EVERY * 1000
    out = []
    for index in range(SHOCK_WINDOW + 1, len(points)):
        at, close = points[index]
        previous = points[index - SHOCK_WINDOW][1]
        change = close / previous - 1
        prior_change = points[index - 1][1] / points[index - SHOCK_WINDOW - 1][1] - 1
        if at >= fresh_after and prior_change > SHOCK_DROP >= change:
            out.append({"at": at, "change_pct": round(change * 100, 2)})
    return out[-1:]


def _snapshot(addresses: list[str], stamp: datetime) -> dict:
    positions = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for address, result in zip(addresses, pool.map(_post_positions, addresses)):
            if result is not None:
                positions[address] = result
    return {"at": stamp, "positions": positions}


def _cohorts(before: dict, after: dict) -> list[dict]:
    results = []
    common = before["positions"].keys() & after["positions"].keys()
    for symbol in STOCKS.values():
        exposed, unexposed = [], []
        for address in common:
            initial = before["positions"][address]
            quantity = initial.get(symbol, 0)
            if quantity <= 0:
                continue
            follow = after["positions"][address].get(symbol, 0)
            change = (follow / quantity - 1) * 100
            if not math.isfinite(change):
                continue
            crypto_long = any(initial.get(coin, 0) > 0 for coin in CRYPTO)
            (exposed if crypto_long else unexposed).append(change)
        def summarize(values: list[float]) -> dict:
            if len(values) < MIN_COHORT:
                return {"ready": False}
            values.sort()
            mid = len(values) // 2
            median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
            return {"ready": True, "accounts": len(values), "median_change_pct": round(median, 1)}
        results.append({"symbol": symbol, "crypto_long": summarize(exposed),
                        "no_crypto_long": summarize(unexposed)})
    return results


def _save_completed() -> None:
    _persist()


def _finish_events() -> None:
    changed = False
    with _lock:
        for event in _events:
            if event.get("status") != "pending":
                continue
            at = datetime.fromisoformat(event["at"])
            baseline = [sample for sample in _samples
                        if at - timedelta(seconds=SAMPLE_WINDOW) <= sample["at"] <= at]
            follow = [sample for sample in _samples
                      if at + timedelta(seconds=FOLLOWUP) <= sample["at"] <= at + timedelta(seconds=FOLLOWUP + SAMPLE_WINDOW)]
            if baseline and follow:
                before, after = baseline[-1], follow[0]
                event["results"] = _cohorts(before, after)
                event["status"] = "complete"
                event["compared_at"] = after["at"].isoformat(timespec="seconds")
                changed = True
            elif datetime.now(timezone.utc) > at + timedelta(seconds=FOLLOWUP + SAMPLE_WINDOW):
                event["status"] = "insufficient_history"
                event["results"] = []
                changed = True
    if changed:
        _save_completed()


def _add_shocks(found: dict[str, dict], stamp: datetime) -> None:
    if not found:
        return
    latest = max(datetime.fromtimestamp(item["at"] / 1000, timezone.utc) for item in found.values())
    with _lock:
        for event in reversed(_events):
            event_at = datetime.fromisoformat(event["at"])
            same_shock = any(
                coin in event.get("drivers", [])
                and abs((datetime.fromtimestamp(data["at"] / 1000, timezone.utc) - event_at).total_seconds()) <= 2 * 60
                for coin, data in found.items()
            )
            if same_shock:
                return
        recent = next((event for event in reversed(_events)
                       if event.get("status") == "pending"
                       and abs((latest - datetime.fromisoformat(event["at"])).total_seconds()) <= 20 * 60
                       and any(coin not in event.get("drivers", []) for coin in found)), None)
        if recent:
            for coin, data in found.items():
                when = datetime.fromtimestamp(data["at"] / 1000, timezone.utc)
                if abs((when - datetime.fromisoformat(recent["at"])).total_seconds()) <= 20 * 60:
                    recent["moves_pct"][coin] = data["change_pct"]
                    recent["drivers"] = sorted(set(recent["drivers"] + [coin]))
            return
        _events.append({"at": latest.isoformat(timespec="seconds"), "detected_at": stamp.isoformat(timespec="seconds"),
                        "drivers": sorted(found), "moves_pct": {coin: data["change_pct"] for coin, data in found.items()},
                        "status": "pending", "results": []})
        del _events[:-20]


def _collect(stamp: datetime) -> None:
    try:
        OT.record(stamp)
    except Exception:
        log.exception("On-chain market observation failed")
    now_ms = int(stamp.timestamp() * 1000)
    found = {}
    for coin in CRYPTO:
        try:
            shocks = detect_shocks(_shock_rows(coin, now_ms), now_ms)
            if shocks:
                found[coin] = shocks[-1]
        except Exception as error:
            log.warning("Spillover price read failed (%s): %s", coin, type(error).__name__)

    discovered = set()
    for symbol in STOCKS:
        try:
            trades = OC._post({"type": "recentTrades", "coin": STOCKS[symbol]})
            for trade in trades if isinstance(trades, list) else []:
                discovered.update(address for address in trade.get("users", [])
                                  if isinstance(address, str) and WALLET.fullmatch(address))
        except Exception as error:
            log.warning("Spillover trade sample failed (%s): %s", symbol, type(error).__name__)
    now = stamp.timestamp()
    with _lock:
        for address in discovered:
            _accounts[address] = now
        for address, seen in list(_accounts.items()):
            if now - seen > ACCOUNT_TTL:
                del _accounts[address]
        if len(_accounts) > MAX_ACCOUNTS:
            for address, _ in sorted(_accounts.items(), key=lambda item: item[1])[:len(_accounts) - MAX_ACCOUNTS]:
                del _accounts[address]
        addresses = list(_accounts)
    sample = _snapshot(addresses, stamp)
    with _sample_lock:
        _samples.append(sample)
        cutoff = stamp - timedelta(seconds=ACCOUNT_TTL)
        _samples[:] = [item for item in _samples if item["at"] >= cutoff]
        _add_shocks(found, stamp)
        _finish_events()


def refresh_soon(now: datetime | None = None) -> None:
    global _running, _last_started
    _load()
    now = now or S.now_kst()
    with _lock:
        current = time.monotonic()
        if _running or current - _last_started < SAMPLE_EVERY:
            return
        _running, _last_started = True, current
    def run() -> None:
        global _running
        try:
            _collect(now.astimezone(timezone.utc))
        except Exception:
            log.exception("Spillover sample failed")
        finally:
            with _lock:
                _running = False
    try:
        threading.Thread(target=run, name="onchain-spillover", daemon=True).start()
    except RuntimeError:
        with _lock:
            _running = False
        log.exception("Could not start spillover sampler")


def view() -> dict:
    _load()
    with _sample_lock:
        latest = _samples[-1]["at"] if _samples else None
    with _lock:
        events = [{key: value for key, value in copy.deepcopy(event).items() if key != "wallets"}
                  for event in _events]
    return {"status": "ready" if events else "collecting", "sampled_at": latest.isoformat(timespec="seconds") if latest else None,
            "interval_minutes": SAMPLE_EVERY // 60, "event_threshold_pct": abs(SHOCK_DROP) * 100,
            "window_minutes": SHOCK_WINDOW, "followup_minutes": FOLLOWUP // 60,
            "min_cohort": MIN_COHORT, "events": list(reversed(events[-10:]))}
