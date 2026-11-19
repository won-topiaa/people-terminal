"""누적 방문자 수.

화면이 기기마다 하루 한 번(localStorage에 오늘 날짜를 적어 둠) POST /api/visit을 보내면 날짜별 숫자만 더한다.
그래서 '누적 방문자' = 날마다 처음 연 기기 수를 모두 더한 값이다(같은 사람이 웹과 토스에서 열면 두 번).
기기 정보·IP는 저장하지 않는다. IP는 한곳에서 하루에 너무 많이 세지 않게 그날 메모리에서만 본다(해시).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

from .sources import ROOT

PATH = ROOT / "data" / "cache" / "visits.json"
PER_IP_DAY = 20  # 회사·학교처럼 한 IP 뒤에 여럿이 있어도 세되, 같은 곳에서 숫자를 부풀리진 못하게
KEEP_DAYS = 400
BOT = re.compile(r"bot|crawl|spider|slurp|headless|lighthouse|python|curl|wget|httpx|okhttp|axios|preview|monitor", re.I)


class Visits:
    def __init__(self, path: Path = PATH):
        self.path = path
        self.lock = threading.Lock()
        self.data = self._load()
        self.ips: dict[str, int] = {}
        self.ip_day: str | None = None

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return {"total": int(d.get("total", 0)), "days": {k: int(v) for k, v in (d.get("days") or {}).items()}}
        except (OSError, ValueError, TypeError, AttributeError):
            return {"total": 0, "days": {}}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)  # 쓰다 꺼져도 반쪽 파일이 남지 않게

    def summary(self, today: str) -> dict:
        return {"total": self.data["total"], "today": self.data["days"].get(today, 0)}

    def hit(self, today: str, ip: str | None, ua: str | None) -> tuple[bool, dict]:
        """(셌는지, 요약). 로봇이거나 같은 IP가 오늘 PER_IP_DAY번을 넘으면 세지 않는다."""
        if not ua or BOT.search(ua):
            return False, self.summary(today)
        with self.lock:
            if self.ip_day != today:
                self.ips, self.ip_day = {}, today
            if ip:
                key = hashlib.sha256(f"{today}|{ip}".encode()).hexdigest()[:16]
                if self.ips.get(key, 0) >= PER_IP_DAY:
                    return False, self.summary(today)
                self.ips[key] = self.ips.get(key, 0) + 1
            self.data["total"] += 1
            self.data["days"][today] = self.data["days"].get(today, 0) + 1
            if len(self.data["days"]) > KEEP_DAYS:  # 날짜별 숫자는 오래된 것부터 버린다(누적은 그대로)
                for k in sorted(self.data["days"])[:-KEEP_DAYS]:
                    del self.data["days"][k]
            self._save()
            return True, self.summary(today)
