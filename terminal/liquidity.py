"""Public monetary aggregates and central-bank balance sheets."""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

import requests

from . import sources as S

log = logging.getLogger(__name__)
PATH = S.CACHE / "liquidity.json"
INTERVAL = timedelta(hours=12)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnce()  # 실패하면 10분 뒤 한 번만 다시
START = "2016-01-01"
ECB = "https://data-api.ecb.europa.eu/service/data/BSI/M.U2.Y.V.M20.X.1.U2.2300.Z01.E"
WORLD_BANK = "https://api.worldbank.org/v2/country/{}/indicator/FM.LBL.BMNY.CN"

# multiplier converts provider units to the displayed unit, billions of local currency.
SERIES = {
    "us_money": ("fred", "M2SL", 1),
    "us_assets": ("fred", "WALCL", .001),
    "eu_money": ("ecb", "M2", .001),
    "eu_assets": ("fred", "ECBASSETSW", .001),
    "jp_money": ("worldbank", "JPN", 1e-9),
    "jp_assets": ("fred", "JPNASSETS", .1),
    "cn_money": ("worldbank", "CHN", 1e-9),
    "gb_money": ("worldbank", "GBR", 1e-9),
}
COUNTRIES = {
    "us": ("미국", "United States", "USD"),
    "cn": ("중국", "China", "CNY"),
    "eu": ("유로 지역", "Euro area", "EUR"),
    "jp": ("일본", "Japan", "JPY"),
    "gb": ("영국", "United Kingdom", "GBP"),
}
_lock = threading.Lock()
_fred_lock = threading.Lock()
_data: dict = {}
_loaded = False
_running = False
_tried: datetime | None = None


def _points(rows) -> list:
    points = {}
    for day, raw in rows:
        try:
            day = str(day)
            date.fromisoformat(day)
            value = float(raw)
            if day >= START and math.isfinite(value) and value > 0:
                points[day] = value
        except (ValueError, TypeError):
            continue
    if len(points) < 2:
        raise ValueError("insufficient observations")
    return [[day, points[day]] for day in sorted(points)]


def fetch_series(spec: tuple) -> list:
    kind, code, multiplier = spec
    if kind == "fred":
        with _fred_lock:
            response = S._S.get("https://fred.stlouisfed.org/graph/fredgraph.csv",
                                params={"id": code, "cosd": START},
                                headers={"User-Agent": requests.utils.default_user_agent()}, timeout=30)
        response.raise_for_status()
        reader = csv.DictReader(io.StringIO(response.text))
        if not reader.fieldnames or code not in reader.fieldnames or "observation_date" not in reader.fieldnames:
            raise ValueError("unexpected FRED response")
        rows = ((r["observation_date"], r[code]) for r in reader)
        raw = _points(rows)
    elif kind == "ecb":
        response = S._S.get(ECB, params={"format": "csvdata", "startPeriod": START[:7]}, timeout=20)
        response.raise_for_status()
        reader = csv.DictReader(io.StringIO(response.text))
        if not reader.fieldnames or not {"TIME_PERIOD", "OBS_VALUE"} <= set(reader.fieldnames):
            raise ValueError("unexpected ECB response")
        raw = _points((r["TIME_PERIOD"] + "-01", r["OBS_VALUE"]) for r in reader)
    elif kind == "worldbank":
        response = S._S.get(WORLD_BANK.format(code), params={"format": "json", "per_page": 100}, timeout=20)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list) or len(data) != 2 or not isinstance(data[1], list):
            raise ValueError("unexpected World Bank response")
        raw = _points((r["date"] + "-12-31", r["value"]) for r in data[1])
    else:
        raise ValueError("unknown source")
    return [[day, value * multiplier] for day, value in raw]


def _load():
    global _loaded, _data
    with _lock:
        if _loaded:
            return
        _loaded = True
        try:
            data = json.loads(PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("series"), dict):
                _data = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.exception("Could not load liquidity cache")


def refresh_soon(now: datetime | None = None):
    global _running, _tried
    now = now or datetime.now(timezone.utc)
    _load()
    with _lock:
        interval = _RETRY.wait(INTERVAL, bool(_data.get("errors")) or not _data)
        if _running or (_tried and now - _tried < interval):
            return
        if not _tried and _data.get("at"):
            try:
                if now - datetime.fromisoformat(_data["at"]) < interval:
                    return
            except ValueError:
                log.warning("Invalid liquidity cache timestamp")
        _running, _tried = True, now

    def run():
        global _running, _data
        try:
            with _lock:
                series = dict(_data.get("series", {}))
            errors = []
            with ThreadPoolExecutor(max_workers=4) as executor:
                futures = {executor.submit(fetch_series, spec): key for key, spec in SERIES.items()}
                for future in as_completed(futures):
                    key = futures[future]
                    try:
                        series[key] = {"points": future.result(), "fetched_at": now.isoformat()}
                    except Exception as exc:
                        errors.append(key)
                        log.warning("Liquidity %s failed: %s", key, type(exc).__name__)
            data = {"at": now.isoformat(), "series": series, "errors": errors}
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, PATH)
            finally:
                tmp.unlink(missing_ok=True)
            with _lock:
                _data = data
            _RETRY.record(bool(errors))
        except Exception:
            _RETRY.record(True)
            log.exception("Liquidity refresh failed")
        finally:
            with _lock:
                _running = False
    try:
        threading.Thread(target=run, name="liquidity", daemon=True).start()
    except RuntimeError:
        with _lock:
            _running = False
        log.exception("Could not start liquidity refresh")


def view() -> dict:
    refresh_soon()
    with _lock:
        data = dict(_data)
    return {"at": data.get("at"), "countries": COUNTRIES, "series": data.get("series", {}),
            "errors": data.get("errors", [])}
