"""문의 받기.

화면의 '문의하기'에서 보낸 글을 data/cache/inquiries.jsonl에 한 줄씩 쌓는다(읽기: scripts/cloud.sh inbox).
남기는 것: 받은 시각·어디서(web·toss)·문의 내용·답장 받을 이메일(적은 경우만). IP·기기 정보는 남기지 않는다.
받은 날부터 KEEP_DAYS일이 지나면 지운다(개인정보처리방침 1장과 같게).
같은 IP는 한 시간에 PER_IP_HOUR건, 전체는 하루 PER_DAY건까지(IP는 메모리에서만 해시로 센다).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .sources import ROOT

PATH = ROOT / "data" / "cache" / "inquiries.jsonl"
KEEP_DAYS = 365
PER_IP_HOUR = 5
PER_DAY = 200
MAX_LEN = 1000
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s.]{2,}$")


class Inbox:
    def __init__(self, path: Path = PATH):
        self.path = path
        self.lock = threading.Lock()
        self.recent: dict[str, list[datetime]] = {}  # IP 해시 → 최근 한 시간 보낸 시각
        self.day: str | None = None
        self.day_count = 0

    def _rows(self) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def _write(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        os.chmod(tmp, 0o600)  # 이메일이 들어 있다: 서비스 계정만 읽게
        os.replace(tmp, self.path)

    def prune(self, now: datetime) -> int:
        """KEEP_DAYS일 지난 문의를 지운다. 지운 건수."""
        with self.lock:
            rows = self._rows()
            cut = now - timedelta(days=KEEP_DAYS)
            keep = [r for r in rows if _at(r) is None or _at(r) >= cut]
            if len(keep) != len(rows):
                self._write(keep)
            return len(rows) - len(keep)

    def add(self, now: datetime, ip: str | None, message: str, email: str = "", via: str = "web") -> str | None:
        """저장하면 None, 아니면 화면에 보일 한 줄 안내."""
        message = (message or "").strip()
        email = (email or "").strip()
        if len(message) < 2:
            return "문의 내용을 적어 주세요."
        if len(message) > MAX_LEN:
            return f"{MAX_LEN}자 안으로 줄여 주세요."
        if email and (len(email) > 100 or not EMAIL.match(email)):
            return "이메일 주소를 다시 확인해 주세요."
        with self.lock:
            today = now.date().isoformat()
            if self.day != today:
                self.day, self.day_count = today, 0
            if self.day_count >= PER_DAY:
                return "오늘은 문의를 더 받을 수 없습니다. 내일 다시 보내 주세요."
            if ip:
                key = hashlib.sha256(ip.encode()).hexdigest()[:16]
                hour = [t for t in self.recent.get(key, []) if now - t < timedelta(hours=1)]
                if len(hour) >= PER_IP_HOUR:
                    return "잠시 뒤 다시 보내 주세요."
                self.recent[key] = hour + [now]
                if len(self.recent) > 5000:  # 메모리가 끝없이 늘지 않게
                    self.recent = {k: v for k, v in self.recent.items() if v and now - v[-1] < timedelta(hours=1)}
            row = {"at": now.isoformat(timespec="seconds"), "via": via if via in ("web", "toss") else "web",
                   "message": message, "email": email or None}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fresh = not self.path.exists()
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if fresh:
                os.chmod(self.path, 0o600)
            self.day_count += 1
        return None


def _at(row: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(row["at"])
    except (KeyError, TypeError, ValueError):
        return None
