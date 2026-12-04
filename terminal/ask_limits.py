"""Limits for the public AI assistant: questions per visitor per KST day and an estimated daily spending cap.

Visitor counts stay in memory (IP addresses are never written to disk). The day's estimated spend is saved
in the cache folder so a restart cannot reset the cap. While a question runs, RESERVE_USD is held against
the cap so concurrent questions cannot overshoot it."""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger("terminal.ask")
RESERVE_USD = 0.05  # also each public question's own ceiling: ask.answer drops tools, then stops, before passing it


def visitor(ip: str | None) -> str | None:
    """IPv4 address, or the /64 network for IPv6 (one household or device usually holds a whole /64)."""
    try:
        address = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return None
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


class Limits:
    def __init__(self, path: Path, per_visitor: int, budget_usd: float, concurrent: int = 4):
        self.path, self.per_visitor, self.budget, self.concurrent = path, per_visitor, budget_usd, concurrent
        self._lock = threading.Lock()
        self._day: str | None = None
        self._spent = 0.0
        self._counts: dict[str, int] = {}
        self._reserved = 0.0
        self._running = 0
        self._warned = False

    def _roll(self, day: str) -> None:
        if day == self._day:
            return
        self._day, self._spent, self._counts, self._warned = day, 0.0, {}, False
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if saved.get("date") == day and isinstance(saved.get("spent_usd"), (int, float)):
                self._spent = float(saved["spent_usd"])
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"date": self._day, "spent_usd": round(self._spent, 6)}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("AI 비용 기록 실패: %s", type(exc).__name__)

    def remaining(self, who: str, day: str) -> int:
        with self._lock:
            self._roll(day)
            return max(0, self.per_visitor - self._counts.get(who, 0))

    def start(self, who: str, day: str) -> str | None:
        """Reserve one question. Returns an error code when it must be refused."""
        with self._lock:
            self._roll(day)
            if self._counts.get(who, 0) >= self.per_visitor:
                return "rate_limited"
            if self._spent + self._reserved + RESERVE_USD > self.budget:
                if not self._warned:
                    self._warned = True
                    log.warning("AI 하루 비용 한도 도달: $%.2f / $%.2f", self._spent, self.budget)
                return "budget_exhausted"
            if self._running >= self.concurrent:
                return "busy"
            self._counts[who] = self._counts.get(who, 0) + 1
            self._reserved += RESERVE_USD
            self._running += 1
            return None

    def finish(self, who: str, started: str, day: str, usd: float) -> None:
        """Record what a question cost. One that cost nothing (the provider never answered) is not counted."""
        with self._lock:
            self._roll(day)
            self._reserved = max(0.0, self._reserved - RESERVE_USD)
            self._running = max(0, self._running - 1)
            if usd > 0:
                self._spent += usd
                self._save()
            elif started == day and self._counts.get(who):
                self._counts[who] -= 1
