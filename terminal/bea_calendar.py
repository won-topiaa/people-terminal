"""BEA's published GDP and personal income release schedule."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone

from . import sources as S

log = logging.getLogger("terminal.bea_calendar")
URL = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
SOURCE = "https://www.bea.gov/news/schedule"
PATH = S.CACHE / "bea-calendar.json"
_lock = threading.Lock()
_data: dict = {}
_loaded = False
_running = False
_tried: datetime | None = None
_failed = False
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 하루 주기)


def parse(text: str) -> list[dict]:
    text = re.sub(r"\r?\n[ \t]", "", text)
    if "BEGIN:VCALENDAR" not in text or "END:VCALENDAR" not in text:
        raise ValueError("invalid BEA calendar")
    result = []
    seen = set()
    for block in text.split("BEGIN:VEVENT")[1:]:
        if "END:VEVENT" not in block:
            raise ValueError("incomplete BEA event")
        lines = block.split("END:VEVENT", 1)[0].splitlines()
        summary = next((line[8:] for line in lines if line.startswith("SUMMARY:")), "")
        summary = summary.replace(r"\,", ",").replace(r"\;", ";").replace(r"\n", " ").replace(r"\\", "\\")
        if summary.startswith("Personal Income and Outlays,"):
            kind = "pce"
        elif summary.startswith(("Gross Domestic Product,", "GDP (")):
            kind = "gdp"
        else:
            continue
        raw = next((line.split(":", 1)[1] for line in lines if re.fullmatch(r"DTSTART(?:;VALUE=DATE-TIME)?:\d{8}T\d{6}Z", line)), None)
        if not raw:
            raise ValueError("missing exact UTC release time")
        release = datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        key = (kind, release.isoformat(), summary)
        if key not in seen:
            result.append({"kind": kind, "release_at": release.isoformat(), "summary": summary})
            seen.add(key)
    return sorted(result, key=lambda x: x["release_at"])


def _load() -> None:
    global _loaded, _data
    with _lock:
        if _loaded:
            return
        _loaded = True
        try:
            value = json.loads(PATH.read_text(encoding="utf-8"))
            if isinstance(value, dict) and isinstance(value.get("events"), list):
                _data = value
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.exception("Could not load BEA calendar")


def refresh_soon(now: datetime) -> None:
    global _running, _tried, _failed
    _load()
    with _lock:
        if _running or (_tried and now - _tried < _RETRY.wait(timedelta(hours=24), _failed)):
            return
        _running, _tried = True, now

    def run():
        global _running, _data, _failed
        try:
            response = S._S.get(URL, timeout=20)
            response.raise_for_status()
            rows = parse(response.text)
            for kind in ("pce", "gdp"):
                if sum(x["kind"] == kind and datetime.fromisoformat(x["release_at"]).year == now.year for x in rows) < 3:
                    raise ValueError(f"incomplete current-year BEA {kind} calendar")
            value = {"at": now.isoformat(timespec="seconds"), "events": rows}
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
            with _lock:
                _failed = True
            _RETRY.record(True)
            log.exception("BEA calendar refresh failed; retaining previous dates")
        finally:
            with _lock:
                _running = False
    try:
        threading.Thread(target=run, name="bea-calendar", daemon=True).start()
    except RuntimeError:
        with _lock:
            _running = False
            _failed = True
        log.exception("Could not start BEA calendar refresh")


def status() -> dict:
    _load()
    with _lock:
        data, failed = dict(_data), _failed
    if not data:
        return {"state": "unavailable", "at": None}
    try:
        fetched = datetime.fromisoformat(data["at"])
        if fetched.tzinfo is None:
            raise ValueError("missing cache timezone")
        stale = failed or S.now_kst() - fetched > timedelta(hours=48)
    except (KeyError, TypeError, ValueError):
        stale = True
    return {"state": "stale" if stale else "ok", "at": data.get("at")}


def events(today: date, days: int) -> list[dict]:
    state = status()
    with _lock:
        data = dict(_data)
    stale = state["state"] != "ok"
    out = []
    for row in data.get("events", []):
        try:
            instant = datetime.fromisoformat(row["release_at"])
            if instant.tzinfo is None or row["kind"] not in ("pce", "gdp"):
                raise ValueError("invalid cached release")
            local = instant.astimezone(S.KST)
            summary = row["summary"]
        except (KeyError, TypeError, ValueError):
            log.warning("Invalid cached BEA release")
            continue
        left = (local.date() - today).days
        if not 0 <= left <= days:
            continue
        pce = row["kind"] == "pce"
        why = f"미 상무부 BEA 공식 발표 일정: {summary}. 일정은 변경될 수 있습니다."
        why_en = "Official BEA release schedule. Check the source for the reference period and GDP estimate stage."
        if stale:
            why += " 일정 갱신이 지연되어 변경 여부를 확인하세요."
            why_en += " Calendar refresh is delayed; check for changes."
        out.append({"date": local.date().isoformat(), "time_kst": local.strftime("%H:%M"),
                    "release_at": instant.isoformat(), "calendar_type": row["kind"],
                    "title": "미 개인소득·지출 (PCE 포함)" if pce else "미 GDP 발표",
                    "title_en": summary, "why": why, "why_en": why_en, "country": "US", "stars": 3,
                    "source": SOURCE, "d_day": left, "calendar_as_of": (data.get("at") or "")[:10]})
    return out
