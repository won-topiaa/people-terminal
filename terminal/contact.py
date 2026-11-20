"""문의 받기.

화면의 '문의하기'에서 보낸 글을 CACHE/inquiries.jsonl에 한 줄씩 쌓는다(읽기: scripts/cloud.sh inbox).
남기는 것: 받은 시각·어디서(web·toss)·문의 내용·답장 받을 이메일(적었고 수집·이용에 동의한 경우만). IP·기기 정보는 남기지 않는다.
받은 날부터 KEEP_DAYS일이 지나면 지운다(개인정보처리방침 1장과 같게). 파일은 처음부터 0600으로 만든다(이메일).
같은 IP(IPv6는 /64)는 한 시간에 PER_IP_HOUR건, 전체는 하루 PER_DAY건까지(IP는 메모리에서만 해시로 센다).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .sources import CACHE
from .visits import net_key

PATH = CACHE / "inquiries.jsonl"
KEEP_DAYS = 365
PER_IP_HOUR = 5
PER_DAY = 500  # 디스크 보호용 전체 상한. 주소를 바꿔 가며 보내도 /64로 묶여 하나가 다 쓰긴 어렵다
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

    def _open(self, path: Path, mode: str):
        """이메일이 들어 있어 처음부터 0600(서비스 계정만)으로 만든다. 이미 있던 파일도 0600으로."""
        path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == "a" else os.O_TRUNC)
        fd = os.open(path, flags, 0o600)
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, mode, encoding="utf-8")

    def _write(self, rows: list[dict]) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        with self._open(tmp, "w") as f:
            f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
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

    def add(self, now: datetime, ip: str | None, message: str, email: str = "", via: str = "web",
            agree: bool = False, suspect: bool = False) -> str | None:
        """저장하면 None, 아니면 화면에 보일 한 줄 안내. agree = 이메일 수집·이용 동의(이메일을 적었으면 꼭 있어야 함).
        suspect = 로봇 덫 칸이 채워짐(자동 채우기일 수도 있어 버리지 않고 표시만 해 둔다)."""
        message = (message or "").strip()
        email = (email or "").strip()
        if len(message) < 2:
            return "문의 내용을 적어 주세요."
        if len(message) > MAX_LEN:
            return f"{MAX_LEN}자 안으로 줄여 주세요."
        if email and (len(email) > 100 or not EMAIL.match(email)):
            return "이메일 주소를 다시 확인해 주세요."
        if email and not agree:
            return "이메일을 적으면 수집·이용 동의가 필요합니다."
        with self.lock:
            today = now.date().isoformat()
            if self.day != today:
                self.day, self.day_count = today, 0
            if self.day_count >= PER_DAY:
                return "오늘은 문의를 더 받을 수 없습니다. 내일 다시 보내 주세요."
            if ip:
                key = hashlib.sha256(net_key(ip).encode()).hexdigest()[:16]
                hour = [t for t in self.recent.get(key, []) if now - t < timedelta(hours=1)]
                if len(hour) >= PER_IP_HOUR:
                    return "잠시 뒤 다시 보내 주세요."
                self.recent[key] = hour + [now]
                if len(self.recent) > 5000:  # 메모리가 끝없이 늘지 않게
                    self.recent = {k: v for k, v in self.recent.items() if v and now - v[-1] < timedelta(hours=1)}
            row = {"at": now.isoformat(timespec="seconds"), "via": via if via in ("web", "toss") else "web",
                   "message": message, "email": email or None}
            if suspect:
                row["suspect"] = True
            with self._open(self.path, "a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.day_count += 1
        return None


def _at(row: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(row["at"])
    except (KeyError, TypeError, ValueError):
        return None
