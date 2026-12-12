"""누적 방문자 수.

화면이 기기마다 하루 한 번(localStorage에 오늘 날짜를 적어 둠) POST /api/visit을 보내면 날짜별 숫자만 더한다.
그래서 '누적 방문자' = 날마다 처음 연 기기 수를 모두 더한 값이다(같은 사람이 웹과 토스에서 열면 두 번).
나라별 수도 날짜마다 더한다: 나라는 Cloudflare가 접속 IP로 붙여 주는 CF-IPCountry(KR·US…, 모르면 XX, Tor는 T1).
나라별 기록은 2026-12-12부터라 그 전 날짜엔 합계만 있다(방문 통계 화면은 '기록 전'으로 보인다).
기기 정보·IP는 저장하지 않는다. IP는 한곳에서 하루에 너무 많이 세지 않게 그날 메모리에서만 본다(해시).
IPv6는 /64(한 집·한 기기가 주소를 바꿔 쓰는 범위)로 묶어 센다.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import threading
from datetime import date, timedelta
from pathlib import Path

from .sources import CACHE

PATH = CACHE / "visits.json"
# 화면이 이미 기기마다 하루 한 번만 보내므로 넉넉히. 통신사 NAT 뒤엔 휴대폰 수백 대가 한 IP를 같이 쓴다
# (예전 20은 휴대폰 방문을 깎았다). 이건 한곳에서 숫자를 마구 부풀리는 것만 막는다
PER_IP_DAY = 500
KEEP_DAYS = 400
BOT = re.compile(r"bot|crawl|spider|slurp|headless|lighthouse|python|curl|wget|httpx|okhttp|axios|preview|monitor", re.I)
COUNTRY = re.compile(r"[A-Z]{2}|T1")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def country_code(raw: str | None) -> str:
    """CF-IPCountry 값을 두 글자 코드로. 없거나 이상하면 XX(모름)."""
    code = (raw or "").strip().upper()
    return code if COUNTRY.fullmatch(code) else "XX"


def _countries(raw) -> dict[str, dict[str, int]]:
    """저장된 나라별 수. 망가진 칸만 버린다(합계까지 0으로 만들지 않게)."""
    out: dict[str, dict[str, int]] = {}
    for day, row in (raw.items() if isinstance(raw, dict) else ()):
        if not (isinstance(day, str) and DAY.fullmatch(day) and isinstance(row, dict)):
            continue
        clean = {}
        for code, n in row.items():
            try:
                if isinstance(code, str) and COUNTRY.fullmatch(code) and int(n) > 0:
                    clean[code] = int(n)
            except (TypeError, ValueError):
                continue
        if clean:
            out[day] = clean
    return out


def net_key(ip: str | None) -> str | None:
    """IP를 세는 단위: IPv4는 그대로, IPv6는 앞 64비트."""
    if not ip:
        return None
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    return str(ipaddress.ip_network(f"{a}/64", strict=False).network_address) if a.version == 6 else str(a)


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
            return {"total": int(d.get("total", 0)), "days": {k: int(v) for k, v in (d.get("days") or {}).items()},
                    "countries": _countries(d.get("countries"))}
        except (OSError, ValueError, TypeError, AttributeError):
            return {"total": 0, "days": {}, "countries": {}}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)  # 쓰다 꺼져도 반쪽 파일이 남지 않게

    def summary(self, today: str) -> dict:
        return {"total": self.data["total"], "today": self.data["days"].get(today, 0)}

    def report(self, today: str, days: int = KEEP_DAYS) -> dict:
        """방문 통계 화면용: 첫 기록일(길면 days일 전)부터 오늘까지 날마다 합계·나라별 수. 기록 없는 날은 0."""
        with self.lock:
            counts = dict(self.data["days"])
            countries = {k: dict(v) for k, v in self.data["countries"].items()}
            total = self.data["total"]
        end = date.fromisoformat(today)
        first = min([k for k in (*counts, *countries) if k <= today] or [today])
        d = max(date.fromisoformat(first), end - timedelta(days=max(days, 1) - 1))
        rows = []
        while d <= end:
            k = d.isoformat()
            rows.append({"date": k, "total": counts.get(k, 0), "countries": countries.get(k, {})})
            d += timedelta(days=1)
        return {"today": today, "since": min(countries) if countries else None, "total": total, "days": rows}

    def hit(self, today: str, ip: str | None, ua: str | None, country: str | None = None) -> tuple[bool, dict]:
        """(셌는지, 요약). 로봇이거나 같은 IP가 오늘 PER_IP_DAY번을 넘으면 세지 않는다. country는 CF-IPCountry."""
        if not ua or BOT.search(ua):
            return False, self.summary(today)
        with self.lock:
            if self.ip_day != today:
                self.ips, self.ip_day = {}, today
            if ip:
                key = hashlib.sha256(f"{today}|{net_key(ip)}".encode()).hexdigest()[:16]
                if self.ips.get(key, 0) >= PER_IP_DAY:
                    return False, self.summary(today)
                self.ips[key] = self.ips.get(key, 0) + 1
            self.data["total"] += 1
            self.data["days"][today] = self.data["days"].get(today, 0) + 1
            row = self.data["countries"].setdefault(today, {})
            code = country_code(country)
            row[code] = row.get(code, 0) + 1
            if len(self.data["days"]) > KEEP_DAYS:  # 날짜별 숫자는 오래된 것부터 버린다(누적은 그대로)
                for k in sorted(self.data["days"])[:-KEEP_DAYS]:
                    del self.data["days"][k]
                first = min(self.data["days"])
                self.data["countries"] = {k: v for k, v in self.data["countries"].items() if k >= first}
            self._save()
            return True, self.summary(today)
