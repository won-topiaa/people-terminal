"""Licensed Trading Economics calendar, including pre-release forecast snapshots."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from . import sources as S

log = logging.getLogger("terminal.economic_calendar")
API = "https://api.tradingeconomics.com/calendar/country"
SITE = "https://tradingeconomics.com/calendar"
PATH = S.CACHE / "economic-calendar.json"
COUNTRIES = {"United States": "US", "South Korea": "KR"}
INTERVAL = timedelta(minutes=15)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
_lock = threading.Lock()
_data: dict = {}
_loaded = False
_running = False
_failed = False
_tried: datetime | None = None


def _enabled() -> bool:
    return os.environ.get("TE_CALENDAR_PUBLIC_DISPLAY") == "1"


def _load() -> None:
    global _loaded, _data
    with _lock:
        if _loaded:
            return
        _loaded = True
        try:
            value = json.loads(PATH.read_text(encoding="utf-8"))
            if isinstance(value, dict) and isinstance(value.get("events"), dict):
                _data = value
            else:
                raise ValueError("invalid economic calendar cache")
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.exception("Could not load economic calendar cache")


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def merge(previous: dict, batches: list[tuple[list, datetime, datetime]]) -> dict:
    """Keep forecasts only when observed before an exact scheduled release."""
    events = dict(previous.get("events") or {})
    for rows, started, received in batches:
        if not isinstance(rows, list) or started.tzinfo is None or received.tzinfo is None or received < started:
            raise ValueError("invalid calendar response")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("invalid calendar event")
            pce = row.get("Country") == "United States" and any(
                re.fullmatch(r"(?:core )?pce price index (?:mom|yoy)", str(row.get(field) or ""), re.IGNORECASE)
                for field in ("Category", "Event"))
            if (str(row.get("Importance")) != "3" and not pce) or row.get("Country") not in COUNTRIES:
                continue
            if str(row.get("DateSpan")) != "0":
                continue
            event_id = _text(row.get("CalendarId") or row.get("CalendarID"))
            title = _text(row.get("Event"))
            if not event_id or not title or not isinstance(row.get("Date"), str):
                raise ValueError("incomplete calendar event")
            release = _timestamp(row["Date"])
            reference = _text(row.get("Reference"))
            reference_date = _text(row.get("ReferenceDate"))
            old = events.get(event_id) or {}
            identity = (release.isoformat(), reference, reference_date, row["Country"], title)
            old_identity = (old.get("release_at"), old.get("reference"), old.get("reference_date"),
                            old.get("country_name"), old.get("title"))
            if identity != old_identity:
                old = {}
            event = {"id": event_id, "release_at": release.isoformat(), "reference": reference,
                     "reference_date": reference_date, "country_name": row["Country"],
                     "country": COUNTRIES[row["Country"]], "title": title, "unit": _text(row.get("Unit")),
                     "source_name": _text(row.get("Source")), "provider_updated_at": _text(row.get("LastUpdate")),
                     "forecast": old.get("forecast"), "forecast_at": old.get("forecast_at"),
                     "actual": old.get("actual"), "actual_at": old.get("actual_at")}
            forecast = _text(row.get("Forecast"))
            if received < release and forecast is not None:
                event["forecast"], event["forecast_at"] = forecast, received.isoformat()
            actual = _text(row.get("Actual"))
            if started >= release and actual is not None:
                event["actual"], event["actual_at"] = actual, received.isoformat()
            events[event_id] = event
    cutoff = max(received for _, _, received in batches)
    events = {key: event for key, event in events.items()
              if cutoff - timedelta(days=8) <= _timestamp(event["release_at"]) <= cutoff + timedelta(days=32)}
    return {"at": cutoff.isoformat(), "events": events}


def refresh_soon(now: datetime) -> None:
    global _running, _tried, _failed
    if not _enabled():
        return
    key = os.environ.get("TE_API_KEY", "").strip()
    if not key:
        return
    _load()
    with _lock:
        if _running or (_tried and now - _tried < _RETRY.wait(INTERVAL, _failed)):
            return
        _running, _tried = True, now

    def run():
        global _data, _running, _failed
        try:
            start = (now.date() - timedelta(days=8)).isoformat()
            end = (now.date() + timedelta(days=31)).isoformat()
            batches = []
            for country in COUNTRIES:
                started = S.now_kst()
                response = S._S.get(f"{API}/{quote(country)}/{start}/{end}",
                                    headers={"Authorization": key},
                                    params={"f": "json"}, timeout=20)
                response.raise_for_status()
                rows = response.json()
                received = S.now_kst()
                batches.append((rows, started, received))
            with _lock:
                value = merge(_data, batches)
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, PATH)
            finally:
                tmp.unlink(missing_ok=True)
            with _lock:
                _data, _failed = value, False
            _RETRY.record(False)
        except Exception as exc:
            with _lock:
                _failed = True
            _RETRY.record(True)
            log.warning("Economic calendar refresh failed (%s); retaining previous data", type(exc).__name__)
        finally:
            with _lock:
                _running = False
    try:
        threading.Thread(target=run, name="economic-calendar", daemon=True).start()
    except RuntimeError:
        with _lock:
            _running, _failed = False, True
        log.exception("Could not start economic calendar refresh")


def view(now: datetime) -> dict:
    if not _enabled():
        return {"state": "disabled", "at": None, "upcoming": [], "recent": []}
    if not os.environ.get("TE_API_KEY", "").strip():
        return {"state": "missing_key", "at": None, "upcoming": [], "recent": []}
    _load()
    with _lock:
        data, failed = dict(_data), _failed
    if not data:
        return {"state": "unavailable", "at": None, "upcoming": [], "recent": []}
    try:
        at = _timestamp(data["at"])
        state = "stale" if failed or now - at > INTERVAL * 3 else "ok"
        upcoming, recent = [], []
        for row in data["events"].values():
            release = _timestamp(row["release_at"])
            local = release.astimezone(S.KST)
            if not now - timedelta(days=7) <= release <= now + timedelta(days=30):
                continue
            event = {**row, "date": local.date().isoformat(), "time_kst": local.strftime("%H:%M")}
            forecast_at = _timestamp(event["forecast_at"]) if event.get("forecast_at") else None
            actual_at = _timestamp(event["actual_at"]) if event.get("actual_at") else None
            if not forecast_at or forecast_at >= release or forecast_at > now:
                event["forecast"], event["forecast_at"] = None, None
            if not actual_at or actual_at < release or actual_at > now:
                event["actual"], event["actual_at"] = None, None
            if now < release:
                event["actual"], event["actual_at"] = None, None
                upcoming.append(event)
            else:
                recent.append(event)
        upcoming.sort(key=lambda x: x["release_at"])
        recent.sort(key=lambda x: x["release_at"], reverse=True)
        return {"state": state, "at": data["at"], "upcoming": upcoming[:30], "recent": recent[:8]}
    except (KeyError, TypeError, ValueError):
        log.exception("Invalid economic calendar cache")
        return {"state": "unavailable", "at": None, "upcoming": [], "recent": []}
