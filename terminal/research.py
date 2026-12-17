"""Korea Research: independent refresh schedules and last-known-good snapshots."""

import json
import logging
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import lru_cache
from zipfile import BadZipFile

import requests

from . import names as N
from . import research_sources as feeds
from . import sources as S

log = logging.getLogger(__name__)
PATH = S.CACHE / "research"
EVERY = {"trade": timedelta(days=7), "ports": timedelta(days=1), "freight": timedelta(days=1),
         "industry": timedelta(days=1), "companies": timedelta(days=1)}
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
MAX_RETRIES = 1  # 실패하면 10분 뒤 한 번만 다시
_records: dict[str, dict] = {}
_running: set[str] = set()
_lock = threading.Lock()


@lru_cache(maxsize=3)
def _seed(name: str) -> dict | None:
    path = S.ROOT / "data" / "research" / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data
    except (OSError, ValueError) as error:
        log.warning("Research snapshot %s unavailable: %s", name, error)
        return None


def _current(name: str, record: dict) -> dict | None:
    seed = None
    if name == "trade":
        seed = _seed("trade")
    elif name in ("ports", "freight"):
        seed = (_seed("logistics") or {}).get(name)
    return record.get("data") or seed


# UN Comtrade lists Taiwan as "Other Asia, nes" (code 490); show the name readers recognise.
COUNTRY_LABELS = {"490": {"ko": "대만(기타 아시아)", "en": "Taiwan (Other Asia, nes)"}}


def _trade_labels(data: dict | None) -> dict | None:
    countries = (data or {}).get("countries")
    if not isinstance(countries, dict) or not COUNTRY_LABELS.keys() & countries.keys():
        return data
    fixed = {code: {**info, **COUNTRY_LABELS[code]} if code in COUNTRY_LABELS else info for code, info in countries.items()}
    return {**data, "countries": fixed}


def snapshot(name: str) -> dict | None:
    records = _records
    if name == "trade":
        return _trade_labels(_current(name, records.get(name, {})))
    if name == "logistics":
        return {key: _current(key, records.get(key, {})) for key in ("ports", "freight")}
    if name in ("industry", "companies"):
        return _current(name, records.get(name, {}))
    return _seed(name)


def _period(name: str, data: dict) -> str:
    return str(data[{"trade": "year", "ports": "through", "freight": "month", "industry": "through", "companies": "through"}[name]])


def load() -> None:
    global _records
    loaded = {}
    for name in EVERY:
        path = PATH / f"{name}.json"
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if type(record["failures"]) is not int or record["failures"] < 0:
                raise ValueError("Invalid failure count")
            for key in ("checked_at", "updated_at", "next_check_at"):
                stamp = record[key]
                if stamp is not None or key != "updated_at":
                    if datetime.fromisoformat(stamp).utcoffset() is None:
                        raise ValueError("Missing timezone")
            data = record["data"]
            if data is not None:
                seed = _current(name, {})
                if seed is not None and _period(name, data) < _period(name, seed):
                    log.info("Research %s cache is older than the bundled snapshot", name)
                    continue
                if not data["source"]:
                    raise ValueError("Missing source")
                if name == "trade":
                    if (not data["countries"] or data["previous_year"] != data["year"] - 1
                            or data["products"].keys() != (seed or data)["products"].keys()
                            or not all(len(product["flows"][flow]["partners"]) == 6 and product["flows"][flow]["world"]["usd"] > 0
                                       and len(product["flows"][flow].get("concentration", [])) == 2
                                       for product in data["products"].values() for flow in ("X", "M"))):
                        raise ValueError("Incomplete trade cache")
                elif name in ("ports", "freight"):
                    if len(data["rows"]) != (4 if name == "ports" else len(feeds.ROUTES)):
                        raise ValueError("Incomplete logistics cache")
                elif name == "industry":
                    if (not isinstance(data.get("series"), dict)
                            or data["series"].keys() != feeds.INDUSTRY_CYCLE.keys()
                            or any(not item.get("rows") for item in data["series"].values())):
                        raise ValueError("Incomplete industry-cycle cache")
                elif name == "companies":
                    if ({r["market"] for r in data["rows"]} != {"KOSPI", "KOSDAQ"}
                            or len({r["code"] for r in data["rows"]}) != len(data["rows"])
                            or any(not r["name"] or "cap" not in r for r in data["rows"])):
                        raise ValueError("Incomplete stock directory cache")
                    if "metrics" not in data:  # 예전 목록(가치 지표·영문 이름 없음)이면 곧 다시 받는다
                        record = {**record, "next_check_at": None}
            loaded[name] = record
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log.warning("Research %s cache ignored: %s", name, error)
    _records = loaded
    _publish_names()


def _publish_names() -> None:
    """종목 목록의 공식 영문 이름을 다른 화면(테마·검색·정치 탭 등)도 쓰게 한다."""
    rows = (snapshot("companies") or {}).get("rows") or []
    N.set_official({r["name"]: r["name_en"] for r in rows if r.get("name_en")})


def _retry_after(value: str | None, now: datetime) -> timedelta:
    if value:
        try:
            if value.isdecimal():
                stamp = now + timedelta(seconds=int(value))
            else:
                stamp = parsedate_to_datetime(value)
            return max(timedelta(0), stamp - now)
        except (TypeError, ValueError, OverflowError):
            log.warning("Ignoring invalid Research Retry-After header")
    return timedelta(0)


def _backoff(name: str, failures: int) -> timedelta:
    # A failure gets one retry after RETRY; if that also fails, wait for the regular cycle.
    # Retry-After from the source still wins when it is longer.
    attempt = (failures - 1) % (MAX_RETRIES + 1)
    return RETRY if attempt < MAX_RETRIES else EVERY[name]


def _refresh(name: str, now: datetime) -> None:
    record = _records.get(name, {})
    current = _current(name, record)
    data, failures, wait = record.get("data"), 0, EVERY[name]
    updated = record.get("updated_at")
    try:
        if current is None and name not in ("industry", "companies"):
            raise feeds.SourceError("No bundled or cached snapshot")
        with requests.Session() as session:
            session.headers["User-Agent"] = S._S.headers["User-Agent"]
            if name == "trade":
                fresh = feeds.trade(session, now.date(), current, staging=PATH / "trade-staging.json")
            elif name == "industry":
                fresh = feeds.industry_cycle(session, now.date())
            elif name == "companies":
                fresh = feeds.enrich_companies(session, feeds.listed_companies(session, now.date()))
            else:
                fresh = getattr(feeds, name)(session, now.date(), current)
        if current is not None and _period(name, fresh) < _period(name, current):
            raise feeds.SourceError("Refusing an older release")
        data = fresh
        if fresh != current:
            updated = S.now_kst().isoformat(timespec="seconds")
    except (requests.RequestException, OSError, ValueError, LookupError, TypeError, AttributeError,
            OverflowError, BadZipFile, ET.ParseError) as error:
        failures = record.get("failures", 0) + 1
        wait = _backoff(name, failures)
        if isinstance(error, feeds.RetryLater):
            wait = max(wait, _retry_after(error.retry_after, S.now_kst()))
        log.warning("Research %s refresh failed; keeping the previous release: %s", name, error)
    finished = S.now_kst()
    new = {"data": data, "failures": failures, "updated_at": updated,
           "checked_at": finished.isoformat(timespec="seconds"),
           "next_check_at": (finished + wait).isoformat(timespec="seconds")}
    try:
        feeds.save_json(PATH / f"{name}.json", new)
    except (OSError, ValueError) as error:
        log.error("Research %s cache write failed; keeping the previous release: %s", name, error)
        failures = failures or record.get("failures", 0) + 1
        new = {**record, "checked_at": new["checked_at"], "failures": failures,
               "next_check_at": (finished + max(wait if new["failures"] else timedelta(0),
                                                _backoff(name, failures))).isoformat(timespec="seconds")}
    _records[name] = new
    if name == "companies":
        _publish_names()
    if data is not None and updated != record.get("updated_at") and new["failures"] == 0:
        log.info("Research %s updated to %s", name, _period(name, data))


def refresh_soon(now: datetime) -> None:
    def run(name: str) -> None:
        try:
            _refresh(name, now)
        finally:
            with _lock:
                _running.remove(name)

    with _lock:
        for name in EVERY:
            next_check = _records.get(name, {}).get("next_check_at")
            if name not in _running and (not next_check or now >= datetime.fromisoformat(next_check)):
                _running.add(name)
                try:
                    threading.Thread(target=run, args=(name,), name=f"research-{name}", daemon=True).start()
                except RuntimeError:
                    _running.remove(name)
                    log.exception("Could not start Research %s worker", name)


def status() -> dict:
    records = _records
    out = {}
    for name in EVERY:
        record = records.get(name, {})
        data = _current(name, record)
        out[name] = {"period": _period(name, data) if data else None,
                     "checked_at": record.get("checked_at"), "updated_at": record.get("updated_at"),
                     "next_check_at": record.get("next_check_at"),
                     "error": record.get("failures", 0) > MAX_RETRIES}
    return out
