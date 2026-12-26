"""Published FOMC meeting dates, not a forecast of the announcement time."""
from __future__ import annotations

import calendar
import json
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

from . import sources as S

log = logging.getLogger("terminal.fomc_calendar")
URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
PATH = S.CACHE / "fomc-calendar.json"
_lock = threading.Lock()
_data: dict = {}
_loaded = False
_running = False
_tried: datetime | None = None
_failed = False
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 하루 주기)


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.year = None
        self.month = None
        self.capture = None
        self.text = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "h4":
            self.capture, self.text = "heading", []
        elif tag == "div" and "fomc-meeting__month" in classes:
            self.capture, self.text = "month", []
        elif tag == "div" and "fomc-meeting__date" in classes:
            self.capture, self.text = "date", []

    def handle_data(self, data):
        if self.capture:
            self.text.append(data)

    def handle_endtag(self, tag):
        if not self.capture or (self.capture == "heading" and tag != "h4") or (self.capture != "heading" and tag != "div"):
            return
        text = " ".join(self.text).strip()
        if self.capture == "heading":
            match = re.fullmatch(r"(\d{4}) FOMC Meetings", text)
            self.year = int(match.group(1)) if match else None
        elif self.capture == "month":
            self.month = text
        elif self.year and self.month:
            self.rows.append((self.year, self.month, text))
        self.capture, self.text = None, []


def parse(html: str) -> list[str]:
    parser = _Parser()
    parser.feed(html)
    months = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
    out = set()
    for year, month, days in parser.rows:
        names = [name.strip().lower() for name in month.split("/")]
        match = re.fullmatch(r"\s*\d{1,2}\s*[-–]\s*(\d{1,2})\s*\*?\s*", days)
        if not match or names[-1] not in months:
            continue
        try:
            out.add(date(year, months[names[-1]], int(match.group(1))).isoformat())
        except ValueError:
            log.warning("Invalid FOMC meeting date: %s %s %s", year, month, days)
    return sorted(out)


def _load():
    global _loaded, _data
    with _lock:
        if _loaded:
            return
        _loaded = True
        try:
            value = json.loads(PATH.read_text(encoding="utf-8"))
            if isinstance(value, dict) and isinstance(value.get("dates"), list):
                _data = value
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.exception("Could not load FOMC calendar")


def refresh_soon(now: datetime) -> None:
    global _running, _tried
    _load()
    with _lock:
        if _running or (_tried and now - _tried < _RETRY.wait(timedelta(hours=24), _failed)):
            return
        _running, _tried = True, now
    def run():
        global _running, _data, _failed
        try:
            response = S._S.get(URL, timeout=15)
            response.raise_for_status()
            dates = parse(response.text)
            if sum(date.fromisoformat(d).year == now.year for d in dates) < 7:
                raise ValueError("incomplete current-year meeting calendar")
            value = {"at": now.isoformat(timespec="seconds"), "dates": dates}
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps(value), encoding="utf-8")
                os.replace(tmp, PATH)
            finally:
                tmp.unlink(missing_ok=True)
            with _lock:
                _data, _failed = value, False
            _RETRY.record(False)
        except Exception:
            _failed = True
            _RETRY.record(True)
            log.exception("FOMC calendar refresh failed; retaining previous dates")
        finally:
            with _lock:
                _running = False
    try:
        threading.Thread(target=run, name="fomc-calendar", daemon=True).start()
    except RuntimeError:
        with _lock:
            _running = False
        log.exception("Could not start FOMC calendar refresh")


def events(today: date, days: int) -> list[dict]:
    _load()
    with _lock:
        data = dict(_data)
    result = []
    for value in data.get("dates", []):
        try:
            day = date.fromisoformat(value)
        except (TypeError, ValueError):
            log.warning("Invalid stored FOMC meeting date")
            continue
        if 0 <= (day - today).days <= days:
            result.append({"date": value, "time_kst": "", "title": "FOMC 회의 마지막 날 (미국 현지일)",
                "title_en": "Final day of FOMC meeting (US local date)",
                "why": "연준 공식 회의 일정입니다. 발표 시각은 원문에서 확인하세요.",
                "why_en": "Official Fed meeting calendar. Check the source for announcement time.",
                "country": "US", "stars": 3, "source": URL, "d_day": (day - today).days,
                "calendar_as_of": (data.get("at") or "")[:10]})
    return result
