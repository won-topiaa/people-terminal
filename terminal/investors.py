"""Global institutions' Korean shareholding disclosures, not inferred trades or portfolios.

- 공시 목록(events): 최근 DAYS(90일)에 접수된 대량보유 보고. 하루 한 번 받는다.
- 핵심 투자 업종(sectors): 기관·회사마다 최근 HOLD_DAYS(2년) 안의 마지막 보고 하나씩, 그중 5% 이상만 모아 업종별로 묶는다.
  비중은 추정 평가액(보고된 보유비율 × 지금 시가총액)으로 낸다. 90일 치만 쓰면 그사이 1%p 넘게 바뀌지 않은 큰 지분이 빠져 크게 틀린다
  (2027-01-02에 견줌: 90일 치는 금융 66%·반도체 1%, 마지막 보고는 반도체 55%·금융 24%).
- 90일보다 앞선 보고는 처음 한 번만 한 달씩 거슬러 받아(_backfill) 저장해 두고, 그 뒤로는 매일 받는 90일 치를 더한다.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from . import earnings as EARN
from . import names as N
from . import research as RS
from . import sources as S

log = logging.getLogger(__name__)
PATH = S.CACHE / "investors.json"
DAYS = 90
HOLD_DAYS = 730  # 마지막 보고를 찾는 기간. 금융감독원의 '지분공시 종합정보조회'도 최근 2년 안에 보고한 곳만 보여 준다
HOLD_RATIO = 5   # 5% 아래로 내려간 뒤에는 보고 의무가 없어 지금도 갖고 있는지 알 수 없다(2년·5%는 화면 글에도 적혀 있다)
STEP = 30        # 지난 보고를 거슬러 받을 때 한 번에 보는 날짜 수(한 달에 8~12쪽이라 MAX_PAGES에 걸리지 않는다)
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
_FIL = {_name("FIL Limited"), _name("에프아이엘리미티드")}  # 같은 피델리티지만 FMR(미국)과 다른 회사라 지분을 따로 보고한다
# 저장본에 같이 적어 두고, 등록 이름이 바뀌면(기관을 더하면) 2년 치를 처음부터 다시 받는다
SCOPE = hashlib.sha256("|".join(sorted(_ALIASES)).encode()).hexdigest()[:12]

# '핵심 투자 업종' 그림의 여섯 축(시계 방향 순서). 기관끼리 모양을 견주게 늘 같은 축을 쓴다
AXES = [("chips", "반도체", "Chips"), ("tech", "IT·통신", "Tech"), ("industry", "산업재·소재", "Industrials"),
        ("health", "바이오·의료", "Health"), ("consumer", "소비·서비스", "Consumer"), ("financials", "금융", "Financials")]
# 네이버 증권의 업종 79개를 읽기 쉽게 묶은 것: (축, 한국어, 영어, 네이버 업종 번호)
SECTORS = [
    ("chips", "반도체", "Chips", (278,)),
    ("tech", "전자·IT기기", "Electronics & hardware", (269, 282, 292, 293, 294, 307, 327, 338)),
    ("tech", "인터넷·게임·소프트웨어", "Internet, games & software", (263, 267, 287, 300)),
    ("tech", "통신", "Telecom", (333, 336)),
    ("industry", "자동차", "Autos", (270, 273)),
    ("industry", "화학·2차전지", "Chemicals & batteries", (272, 283)),
    ("industry", "철강·금속", "Steel & metals", (304, 322)),
    ("industry", "기계·전력기기", "Machinery & power equipment", (295, 299, 306)),
    ("industry", "조선", "Shipbuilding", (291,)),
    ("industry", "방산·우주항공", "Defense & aerospace", (284,)),
    ("industry", "건설·부동산", "Construction & property", (279, 280, 289, 320)),
    ("industry", "운송·물류", "Transport & logistics", (296, 305, 323, 326, 329)),
    ("industry", "에너지·유틸리티", "Energy & utilities", (312, 313, 325, 331)),
    ("industry", "종이·포장재", "Paper & packaging", (311, 318)),
    ("industry", "지주·상사", "Conglomerates & trading", (276, 334)),
    ("health", "제약·바이오·의료", "Pharma, biotech & healthcare", (261, 262, 281, 286, 288, 316)),
    ("consumer", "화장품", "Cosmetics", (266,)),
    ("consumer", "음식료·담배", "Food, drinks & tobacco", (268, 275, 309)),
    ("consumer", "유통·소비재", "Retail & consumer goods", (264, 265, 271, 274, 297, 298, 302, 303, 308, 317, 328, 332)),
    ("consumer", "미디어·엔터", "Media & entertainment", (285, 310, 314)),
    ("consumer", "서비스·교육", "Business & education services", (290, 324, 339)),
    ("financials", "금융", "Financials", (277, 301, 315, 319, 321, 330, 337)),
]
_SECTOR_OF = {str(number): (axis, ko, en) for axis, ko, en, numbers in SECTORS for number in numbers}
_OTHER = ("other", "기타", "Other")  # 모르는 번호: 그림의 축에는 없고 목록에만 나온다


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


def _listings(start: date, end: date) -> tuple[dict[str, dict[str, dict]], bool]:
    """그 기간에 접수된 최종 공시 중 등록된 기관의 것(회사 고유번호 → 접수번호 → 목록 한 줄)과, 쪽수 한도에 걸려 다 못 봤는지."""
    by_corp: dict[str, dict[str, dict]] = {}
    # No corp_code: DART permits at most three months. 90 inclusive days stays within that window.
    for page in range(1, MAX_PAGES + 1):
        data = _request("list.json", bgn_de=start.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                        pblntf_detail_ty="D001", last_reprt_at="Y", sort="date", sort_mth="desc",
                        page_no=page, page_count=100)
        if data["status"] == "013":
            break
        for row in data["list"]:
            if (row.get("corp_cls") in ("Y", "K") and manager_of(str(row.get("flr_nm") or ""))
                    and re.fullmatch(r"\d{8}", str(row.get("corp_code") or ""))):
                by_corp.setdefault(row["corp_code"], {})[row["rcept_no"]] = row
        if page >= int(data.get("total_page") or 1):
            break
    else:
        return by_corp, True
    return by_corp, False


def _reports(corp: str, listings: dict[str, dict]) -> dict[str, dict]:
    """회사 하나의 대량보유 자료(majorstock) 중 목록에 있는 접수번호의 것만: 접수번호 → 공시."""
    events = {}
    for raw in _request("majorstock.json", corp_code=corp).get("list") or []:
        listing = listings.get(raw.get("rcept_no"))
        if listing is not None and (event := event_of(raw, listing)):
            events[event["id"]] = event
    return events


def _sorted(events: dict[str, dict]) -> list[dict]:
    return sorted(events.values(), key=lambda e: e["id"], reverse=True)


def _first_day(today: date, days: int) -> date:
    """오늘까지 days일의 첫날."""
    return today - timedelta(days=days - 1)


def collect(now: datetime) -> dict:
    today = now.date()
    start = _first_day(today, DAYS)
    by_corp, partial = _listings(start, today)
    events = {}
    failed = set()
    for corp, listings in by_corp.items():
        try:
            found = _reports(corp, listings)
            events |= found
            if set(listings) - set(found):
                failed.add(corp)
        except (OSError, ValueError, TypeError, KeyError) as error:
            log.warning("Investor disclosure %s unavailable: %s", corp, type(error).__name__)
            failed.add(corp)
    # Failed detail retrieval must not erase previously verified events.
    unverified = {rid for corp in failed for rid in by_corp[corp]}
    for event in _DATA["events"]:
        day = date.fromisoformat(event["date"])
        if (_first_day(today, HOLD_DAYS) <= day < start  # 90일을 지난 보고는 다시 받지 않고 저장해 둔 것을 쓴다
                or start <= day <= today and (partial or event["id"] in unverified)):
            events.setdefault(event["id"], event)
    partial = partial or bool(failed)
    # 처음이거나 90일 넘게 못 받아 사이가 비었으면 여기서부터 다시 거슬러 받는다
    joined = _DATA.get("scope") == SCOPE and date.fromisoformat(_DATA["through"]) >= start
    return {"at": now.isoformat(timespec="seconds"), "through": today.isoformat(),
            "since": _DATA["since"] if joined else start.isoformat(), "scope": SCOPE,
            "events": _sorted(events), "industry": _DATA.get("industry") or {}, "industry_day": _DATA.get("industry_day"),
            "partial": partial, "errors": ["partial"] if partial else []}


def _backfill(today: date) -> None:
    """90일보다 앞선 보고를 한 달씩 2년 전까지 거슬러 받는다(처음 한 번: 목록 200쪽 남짓과 회사별 자료 100여 건).
    달마다 저장해서, 끊기면 10분 뒤 그 앞 달부터 잇는다. 수치를 확인할 수 없는 공시는 다시 받아도 같으므로 건너뛴다."""
    first = _first_day(today, HOLD_DAYS)
    while (since := date.fromisoformat(_DATA["since"])) > first:
        start, end = max(first, since - timedelta(days=STEP)), since - timedelta(days=1)
        by_corp, partial = _listings(start, end)
        found = {}
        for corp, listings in by_corp.items():
            found |= _reports(corp, listings)
        missed = sum(map(len, by_corp.values())) - len(found)
        if partial or missed:
            log.warning("Investor history %s to %s: %s", start, end, "too many pages" if partial else f"{missed} filings without figures")
        _publish({**_DATA, "since": start.isoformat(),
                  "events": _sorted({**found, **{event["id"]: event for event in _DATA["events"]}})})


def _held(data: dict, today: date) -> tuple[str, list[dict]] | None:
    """(시가총액 날짜, 보유 목록). 기관·회사마다 마지막 보고 하나씩, 그중 5% 이상이고 지금 상장된 종목만.
    value = 추정 평가액(억 원) = 보고된 보유비율 × 시가총액. 수량 × 주가로 내면 보고 뒤 액면분할을 한 종목이 틀린다.
    이름은 공시의 것(케이티앤지) 대신 다른 화면과 같은 종목 목록의 것(KT&G)을 쓴다."""
    directory = RS.snapshot("companies")
    if not directory:
        return None
    listed = {row["code"]: row for row in directory["rows"] if row.get("cap")}
    first = _first_day(today, HOLD_DAYS).isoformat()
    latest: dict[tuple, dict] = {}
    for event in sorted(data["events"], key=lambda e: e["id"], reverse=True):
        if event["date"] >= first:
            latest.setdefault((event["manager"], _name(event["reporter"]) in _FIL, event["code"]), event)
    return directory["through"], [
        {**event, "name": row["name"], "value": round(event["ratio"] / 100 * row["cap"], 1)} for event in latest.values()
        if event["ratio"] is not None and event["ratio"] >= HOLD_RATIO and (row := listed.get(event["code"]))]


def _classify(today: date) -> None:
    """보유 종목의 네이버 업종 번호를 받아 둔다. 하루 한 번은 모두, 그 사이에는 모르는 것만 묻는다.
    못 받았거나 답에 번호가 없으면 전에 받은 번호를 쓴다."""
    held, known, day = _held(_DATA, today), _DATA.get("industry") or {}, today.isoformat()
    codes = {event["code"] for event in held[1]} if held else set()
    ask = sorted(codes - known.keys() if _DATA.get("industry_day") == day else codes)
    if not ask:
        return

    def one(code):
        try:
            return str(S._json(f"{S.NAVER_M}/api/stock/{code}/integration").get("industryCode") or "")
        except Exception as error:
            log.warning("Industry of %s unavailable: %s", code, type(error).__name__)
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        found = {code: number or known.get(code, "") for code, number in zip(ask, pool.map(one, ask)) if number is not None}
    _publish({**_DATA, "industry_day": day, "industry": {code: number for code, number in {**known, **found}.items() if code in codes}})


def _publish(data: dict) -> None:
    """파일에 먼저 적고 나서 화면 자료를 바꾼다."""
    global _DATA
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)
    with _lock:
        _DATA = data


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
        # 저장한 뒤에 등록 이름을 지우거나 다른 기관으로 옮겼으면 지금 등록대로 읽는다
        data["events"] = [{**event, "manager": mid} for event in data["events"] if (mid := manager_of(str(event["reporter"])))]
        for event in data["events"]:
            date.fromisoformat(event["date"])
            if (not re.fullmatch(r"\d{14}", event["id"])
                    or not re.fullmatch(r"\d{6}", event["code"])
                    or event["url"] != f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={event["id"]}'
                    or not all(key in event for key in ("name", "reporter", "market", "reason", "corrected", "report_type"))
                    or any(value is not None and (type(value) not in (int, float) or not math.isfinite(value))
                           for value in (event[k] for k in ("quantity", "quantity_change", "ratio", "ratio_change")))
                    or event["quantity"] is not None and (event["quantity"] < 0 or int(event["quantity"]) != event["quantity"])
                    or event["ratio"] is not None and not 0 <= event["ratio"] <= 100):
                raise ValueError("Invalid investor event")
        if data.get("scope") == SCOPE:  # 없거나 다르면 90일 치만 있던 예전 저장본이거나 등록 기관이 바뀐 것: 바로 다시 받는다
            date.fromisoformat(data["since"])
        if not all(isinstance(number, str) for number in (data.get("industry") or {}).values()):
            raise ValueError("Invalid investor industries")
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
        today = now.date()
        stale = (not _DATA["at"] or _DATA.get("scope") != SCOPE
                 or now - datetime.fromisoformat(_DATA["at"]) >= _RETRY.wait(EVERY, bool(_DATA["errors"])))
        if not stale:
            sectors = _sectors(_DATA, today)
            if sectors["ready"] and all(row["code"] in _DATA["industry"] for row in sectors["holdings"]):
                return
        _running, _tried = True, now

    def run():
        global _DATA, _running
        try:
            if stale:
                _publish(collect(now))
            try:  # 지난 보고나 업종을 못 받아도 공시 목록은 그대로 두고, 업종 비중만 10분 뒤 이어서 채운다
                _backfill(today)
                _classify(today)
            except Exception as error:
                log.warning("Investor holdings incomplete: %s", type(error).__name__)
            _RETRY.record(bool(_DATA["errors"]))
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


def _sectors(data: dict, today: date) -> dict | None:
    """'핵심 투자 업종'. 2년 치 보고와 시가총액이 다 모이고 평가액의 90% 이상에서 업종을 알기 전에는 ready가 False이고 보유도 비운다
    (일부로 낸 비중은 크게 틀린다). 업종을 아직 모르는 나머지 종목은 '기타'로 둔다."""
    if not data["at"]:
        return None
    (day, events), industry = _held(data, today) or (None, []), data.get("industry") or {}
    known = sum(event["value"] for event in events if industry.get(event["code"]))
    ready = (day is not None and data.get("scope") == SCOPE
             and date.fromisoformat(data["since"]) <= _first_day(today, HOLD_DAYS)
             and known >= .9 * sum(event["value"] for event in events))
    if not ready:
        day, events = None, []
    rows = []
    for event in events:
        axis, ko, en = _SECTOR_OF.get(industry.get(event["code"]), _OTHER)
        rows.append({**{key: event[key] for key in ("manager", "code", "name", "ratio", "date", "url", "value")},
                     "name_en": N.en(event["name"]), "axis": axis, "sector": ko, "sector_en": en})
    return {"ready": ready, "cap_date": day, "holdings": rows,
            "axes": [{"key": key, "name": ko, "name_en": en} for key, ko, en in (*AXES, _OTHER)]}


def view() -> dict:
    now = S.now_kst()
    with _lock:
        data, running = _DATA, _running
    start = _first_day(now.date(), DAYS).isoformat()
    events = [{**e, "name_en": N.en(e["name"])} for e in data["events"] if start <= e["date"] <= now.date().isoformat()]
    stale = bool(data["at"] and now - datetime.fromisoformat(data["at"]) >= EVERY)
    status = ("unavailable" if data["errors"] and not data["at"] else
              "loading" if not data["at"] else "partial" if data["errors"] or data["partial"] else
              "stale" if stale else "ready")
    return {**{key: data[key] for key in ("at", "through", "partial", "errors")},
            "events": events, "status": status, "refreshing": running, "days": DAYS, "start": start,
            "sectors": _sectors(data, now.date()), "source_url": GUIDE,
            "managers": [{"id": mid, "name": ko, "name_en": en, "aliases": list(aliases)}
                         for mid, ko, en, aliases in MANAGERS]}
