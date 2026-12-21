"""Global institutions' Korean shareholding disclosures, not inferred trades or portfolios."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
from datetime import date, datetime, timedelta

from . import earnings as EARN
from . import names as N
from . import sources as S

log = logging.getLogger(__name__)
PATH = S.CACHE / "investors.json"
DAYS = 90
EVERY = timedelta(hours=24)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
MAX_PAGES = 60
GUIDE = "https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS004&apiId=2019021"

# Match explicit reporting entities only; never attribute all "Capital" funds to one manager.
MANAGERS = [
    ("blackrock", "블랙록", "BlackRock",
     ("BlackRock, Inc.", "BlackRock Fund Advisors", "BlackRock Investment Management (UK) Limited",
      "블랙록", "블랙록펀드어드바이저스", "블랙록펀드어드바이저", "블랙록인베스트먼트매니지먼트")),
    ("vanguard", "뱅가드", "Vanguard",
     ("The Vanguard Group, Inc.", "Vanguard Group", "뱅가드그룹", "더뱅가드그룹")),
    ("fidelity", "피델리티", "Fidelity",
     ("FMR LLC", "FIL Limited", "Fidelity Management & Research Company LLC",
      "에프엠알엘엘씨", "에프아이엘리미티드", "피델리티매니지먼트앤리서치컴퍼니")),
    ("capital", "캐피탈 그룹", "Capital Group",
     ("Capital Research and Management Company", "Capital Group Companies, Inc.",
      "캐피탈리서치앤매니지먼트컴퍼니", "캐피탈그룹컴퍼니즈")),
    ("norges", "노르웨이 중앙은행", "Norges Bank",
     ("Norges Bank", "Norges Bank Investment Management", "노르웨이중앙은행", "노르웨이은행")),
    ("templeton", "프랭클린 템플턴", "Franklin Templeton",
     ("Templeton Asset Management Ltd.", "Franklin Resources, Inc.",
      "템플턴에셋매니지먼트", "프랭클린리소시스")),
]


def _name(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.casefold().replace("주식회사", "").replace("㈜", "").replace("(주)", ""))


_ALIASES = {_name(alias): mid for mid, ko, en, aliases in MANAGERS for alias in (*aliases, ko, en)}


def manager_of(reporter: str) -> str | None:
    return _ALIASES.get(_name(reporter))


def _number(raw, *, quantity=False) -> int | float | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).replace(",", "").strip()
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        value = float(text)
    except ValueError:
        return None
    if not math.isfinite(value) or (quantity and not value.is_integer()):
        return None
    return int(value) if quantity else value


def event_of(raw: dict, listing: dict) -> dict | None:
    reporter = str(raw.get("repror") or "").strip()
    manager = manager_of(reporter)
    receipt = str(raw.get("rcept_no") or "")
    code = str(listing.get("stock_code") or "").strip()
    if (not manager or manager != manager_of(str(listing.get("flr_nm") or ""))
            or not re.fullmatch(r"\d{14}", receipt)
            or receipt != listing.get("rcept_no") or not re.fullmatch(r"\d{6}", code)
            or listing.get("corp_cls") not in ("Y", "K")
            or raw.get("corp_code") != listing.get("corp_code")):
        return None
    try:
        # Live majorstock responses use ISO dates; list.json and the guide use YYYYMMDD.
        raw_day = str(raw["rcept_dt"])
        day = (date.fromisoformat(raw_day) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_day)
               else datetime.strptime(raw_day, "%Y%m%d").date()).isoformat()
    except (KeyError, ValueError):
        return None
    quantity, ratio = _number(raw.get("stkqy"), quantity=True), _number(raw.get("stkrt"))
    if (quantity is not None and quantity < 0) or (ratio is not None and not 0 <= ratio <= 100):
        return None
    return {
        "id": receipt, "manager": manager, "reporter": reporter, "code": code,
        "name": str(raw.get("corp_name") or listing.get("corp_name") or code),
        "market": "KOSPI" if listing["corp_cls"] == "Y" else "KOSDAQ", "date": day,
        "quantity": quantity, "quantity_change": _number(raw.get("stkqy_irds"), quantity=True),
        "ratio": ratio, "ratio_change": _number(raw.get("stkrt_irds")),
        "report_type": str(raw.get("report_tp") or ""),
        "reason": str(raw.get("report_resn") or ""),
        "corrected": "정정" in str(listing.get("report_nm") or ""),
        "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
    }


_DATA: dict = {"at": None, "through": None, "events": [], "partial": False, "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def _request(path: str, **params) -> dict:
    data = EARN._dart(path, **params).json()
    if data.get("status") not in ("000", "013"):
        raise ValueError("DART response unavailable")
    if data.get("status") == "000" and not isinstance(data.get("list"), list):
        raise ValueError("DART report list missing")
    return data


def collect(now: datetime) -> dict:
    start = now.date() - timedelta(days=DAYS - 1)
    rows = []
    partial = False
    # No corp_code: DART permits at most three months. 90 inclusive days stays within that window.
    for page in range(1, MAX_PAGES + 1):
        data = _request("list.json", bgn_de=start.strftime("%Y%m%d"), end_de=now.strftime("%Y%m%d"),
                        pblntf_detail_ty="D001", last_reprt_at="Y", sort="date", sort_mth="desc",
                        page_no=page, page_count=100)
        if data["status"] == "013":
            break
        rows.extend(data["list"])
        total = int(data.get("total_page") or 1)
        if page >= total:
            break
        if page == MAX_PAGES:
            partial = True
    selected = [r for r in rows if r.get("corp_cls") in ("Y", "K") and manager_of(str(r.get("flr_nm") or ""))]
    by_corp: dict[str, dict[str, dict]] = {}
    for row in selected:
        if re.fullmatch(r"\d{8}", str(row.get("corp_code") or "")):
            by_corp.setdefault(row["corp_code"], {})[row["rcept_no"]] = row
    events = {}
    failed = set()
    for corp, listings in by_corp.items():
        try:
            data = _request("majorstock.json", corp_code=corp)
            found = set()
            for raw in data.get("list") or []:
                listing = listings.get(raw.get("rcept_no"))
                if listing is not None and (event := event_of(raw, listing)):
                    events[event["id"]] = event
                    found.add(event["id"])
            if set(listings) - found:
                failed.add(corp)
        except (OSError, ValueError, TypeError, KeyError) as error:
            log.warning("Investor disclosure %s unavailable: %s", corp, type(error).__name__)
            failed.add(corp)
    # Failed detail retrieval must not erase previously verified events.
    for event in _DATA["events"]:
        if start.isoformat() <= event["date"] <= now.date().isoformat() and (
                partial or event["id"] in {rid for corp in failed for rid in by_corp[corp]}):
            events.setdefault(event["id"], event)
    partial = partial or bool(failed)
    return {"at": now.isoformat(timespec="seconds"), "through": now.date().isoformat(),
            "events": sorted(events.values(), key=lambda e: e["id"], reverse=True),
            "partial": partial, "errors": ["partial"] if partial else []}


def load() -> None:
    global _DATA
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(data["at"])
        date.fromisoformat(data["through"])
        if (stamp.utcoffset() is None or not isinstance(data["events"], list)
                or type(data["partial"]) is not bool or not isinstance(data["errors"], list)
                or any(e not in ("partial", "key_missing", "refresh_failed") for e in data["errors"])):
            raise ValueError("Invalid investor cache")
        for event in data["events"]:
            date.fromisoformat(event["date"])
            if (event["manager"] not in {m[0] for m in MANAGERS}
                    or not re.fullmatch(r"\d{14}", event["id"])
                    or not re.fullmatch(r"\d{6}", event["code"])
                    or event["url"] != f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={event["id"]}'
                    or not all(key in event for key in ("name", "reporter", "market", "reason", "corrected", "report_type"))
                    or any(value is not None and (type(value) not in (int, float) or not math.isfinite(value))
                           for value in (event[k] for k in ("quantity", "quantity_change", "ratio", "ratio_change")))
                    or event["quantity"] is not None and (event["quantity"] < 0 or int(event["quantity"]) != event["quantity"])
                    or event["ratio"] is not None and not 0 <= event["ratio"] <= 100):
                raise ValueError("Invalid investor event")
        _DATA = data
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError) as error:
        log.warning("Investor cache unavailable: %s", type(error).__name__)


def refresh_soon(now: datetime) -> None:
    global _running, _tried, _DATA
    with _lock:
        if not os.environ.get("DART_KEY"):
            _DATA = {**_DATA, "errors": ["key_missing"]}
            return
        if _running or (_tried and now - _tried < _RETRY.gap(EVERY)):
            return
        if _DATA["at"] and now - datetime.fromisoformat(_DATA["at"]) < _RETRY.wait(EVERY, bool(_DATA["errors"])):
            return
        _running, _tried = True, now

    def run():
        global _DATA, _running
        try:
            data = collect(now)
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_name(PATH.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, PATH)
            with _lock:
                _DATA = data
            _RETRY.record(bool(data["errors"]))
        except Exception as error:
            # HTTP exception messages can contain the authentication key in a request URL.
            log.warning("Investor refresh failed: %s", type(error).__name__)
            with _lock:
                _DATA = {**_DATA, "errors": ["refresh_failed"]}
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="investors", daemon=True).start()


def view() -> dict:
    now = S.now_kst()
    with _lock:
        data, running = _DATA, _running
    start = (now.date() - timedelta(days=DAYS - 1)).isoformat()
    events = [{**e, "name_en": N.en(e["name"])} for e in data["events"] if start <= e["date"] <= now.date().isoformat()]
    stale = bool(data["at"] and now - datetime.fromisoformat(data["at"]) >= EVERY)
    status = ("unavailable" if data["errors"] and not data["at"] else
              "loading" if not data["at"] else "partial" if data["errors"] or data["partial"] else
              "stale" if stale else "ready")
    return {**data, "events": events, "status": status, "refreshing": running, "days": DAYS, "start": start,
            "source_url": GUIDE,
            "managers": [{"id": mid, "name": ko, "name_en": en, "aliases": list(aliases)}
                         for mid, ko, en, aliases in MANAGERS]}
