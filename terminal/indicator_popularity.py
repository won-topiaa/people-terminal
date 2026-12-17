"""Opt-in, pseudonymous browser-level indicator watchlist statistics."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from . import sources as S
from .visits import net_key

PATH = S.CACHE / "indicator-popularity.json"
KEEP = timedelta(days=90)
THRESHOLD = 30
MIN_ITEM = 5
INDICATORS = frozenset({
    "KOSPI", "KOSDAQ", ".INX", ".IXIC", ".DJI", ".VIX", "usd", "jpy", "eur", "cny",
    "us10y", "us10y2y", "usd_broad", "base", "deposit", "mortgage", "credit", "ktb3y",
    "ktb10y", "krus10y", "cpi", "living", "core", "fed", "us2y", "us_mortgage", "us_cpi",
    "us_core", "wti", "btc", "fg_cnn", "fg_spx", "fg_ndx", "semi", "semi_us", "semi_kr", "temp", "apt",
})
_lock = threading.Lock()
_limits_lock = threading.Lock()
_requests: dict[str, deque[tuple[float, str]]] = {}
_total: deque[float] = deque()


def allowed(ip: str | None, token: str) -> bool:
    now = time.monotonic()
    key = hashlib.sha256((net_key(ip) or "unknown").encode()).hexdigest()
    with _limits_lock:
        while _total and _total[0] <= now - 60:
            _total.popleft()
        for client, hits in list(_requests.items()):
            while hits and hits[0][0] <= now - 3600:
                hits.popleft()
            if not hits:
                del _requests[client]
        hits = _requests.setdefault(key, deque())
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        unique = {item[1] for item in hits}
        if len(hits) >= 60 or len(_total) >= 120 or (token_hash not in unique and len(unique) >= 5):
            if not hits:
                del _requests[key]
            return False
        hits.append((now, token_hash))
        _total.append(now)
        return True


def _read() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid popularity data")
        return data
    except FileNotFoundError:
        return {}


def _prune(data: dict, now: datetime) -> dict:
    out = {}
    for key, row in data.items():
        try:
            at = datetime.fromisoformat(row["at"])
            if at.tzinfo and now - KEEP <= at <= now and isinstance(row["indicators"], list):
                out[key] = row
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _write(data: dict):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            os.fchmod(file.fileno(), 0o600)
            json.dump(data, file)
        os.replace(tmp, PATH)
    finally:
        tmp.unlink(missing_ok=True)


def update(token: str, indicators: list[str], remove: bool = False):
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("invalid browser token")
    if len(indicators) > 10 or any(item not in INDICATORS for item in indicators):
        raise ValueError("invalid indicators")
    key = hashlib.sha256(token.encode()).hexdigest()
    now = datetime.now(timezone.utc)
    with _lock:
        data = _prune(_read(), now)
        if remove:
            data.pop(key, None)
        else:
            data[key] = {"at": now.isoformat(), "indicators": list(dict.fromkeys(indicators))}
        _write(data)


def ranking() -> dict:
    now = datetime.now(timezone.utc)
    with _lock:
        data = _prune(_read(), now)
    if len(data) < THRESHOLD:
        return {"ready": False, "items": []}
    counts = {}
    for row in data.values():
        for item in set(row["indicators"]) & INDICATORS:
            counts[item] = counts.get(item, 0) + 1
    items = sorted(((key, count) for key, count in counts.items() if count >= MIN_ITEM),
                   key=lambda row: (-row[1], row[0]))[:3]
    return {"ready": True, "items": [{"id": key, "count": count} for key, count in items]}


def prune() -> int:
    with _lock:
        data = _read()
        kept = _prune(data, datetime.now(timezone.utc))
        if len(kept) != len(data):
            _write(kept)
        return len(data) - len(kept)
