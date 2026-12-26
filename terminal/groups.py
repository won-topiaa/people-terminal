"""재벌(기업집단) 지도 — 삼성·SK·현대차·LG·한화·HD현대의 상장 계열사를 누가 얼마나 가졌나, 그리고 우선주 괴리율.

- 지분: OpenDART '최대주주 현황'(hyslrSttus, 정기보고서). 가장 최근 보고서(3분기 → 반기 → 1분기 → 지난해 사업보고서 순으로 찾음).
  그룹 상장 계열사 주주는 이름과 지분, 그리고 '최대주주와 특수관계인 합계'(보고서의 '계' 행 — 총수 일가·계열사·재단 등)
  한 숫자를 보여 준다(사람 이름의 영문 표기를 지어내지 않게).
- 종목 코드 → DART 고유번호는 corpCode.xml(전체 회사 목록, 약 3.6MB)에서 우리 종목만 골라 둔다.
- 우선주 괴리율 = 1 − 우선주 값 ÷ 보통주 값. 네이버 묶음 시세(1분 캐시).
- 지분은 분기마다 바뀌니 1주일마다 뒤에서 받아 CACHE/groups.json에 둔다.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
import zipfile
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from . import earnings as EARN
from . import names as N
from . import sources as S
from . import themes as T

log = logging.getLogger("terminal.groups")

PATH = S.CACHE / "groups.json"
EVERY = timedelta(days=7)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)

GROUPS = [  # (id, 한국어, 영어, 계열사 종목 코드 — 지배 구조 위쪽부터)
    ("samsung", "삼성", "Samsung", ["028260", "032830", "005930", "006400", "207940", "009150", "000810", "010140", "018260"]),
    ("sk", "SK", "SK", ["034730", "402340", "000660", "096770", "017670"]),
    ("hyundai", "현대차", "Hyundai Motor", ["012330", "005380", "000270", "086280", "004020"]),
    ("lg", "LG", "LG", ["003550", "066570", "051910", "373220", "032640", "034220"]),
    ("hanwha", "한화", "Hanwha", ["000880", "012450", "042660", "272210", "088350"]),
    ("hd", "HD현대", "HD Hyundai", ["267250", "009540", "329180", "267260"]),
]
PREFS = [("005930", "005935"), ("005380", "005385"), ("005380", "005387"), ("051910", "051915"), ("066570", "066575"),
         ("006400", "006405"), ("000810", "000815"), ("009150", "009155"), ("051900", "051905"), ("090430", "090435")]
REPORTS = ["11014", "11012", "11013"]  # 3분기 · 반기 · 1분기(올해), 없으면 지난해 사업보고서(11011)
REPORT_MONTH = {"11013": "03", "11012": "06", "11014": "09", "11011": "12"}

_DATA: dict = {"at": None, "corp": {}, "holders": {}, "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def _codes() -> list[str]:
    return sorted({c for *_, cs in GROUPS for c in cs})


def corp_codes(codes: list[str]) -> dict[str, dict]:
    """종목 코드 → {corp_code, corp_name}(DART)."""
    r = EARN._dart("corpCode.xml")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    x = z.read(z.namelist()[0]).decode("utf-8")
    want, out = set(codes), {}
    for blk in re.finditer(r"<list>(.*?)</list>", x, re.S):
        b = blk.group(1)
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", b)
        if sc and sc.group(1) in want:
            out[sc.group(1)] = {"corp_code": re.search(r"<corp_code>(\d+)</corp_code>", b).group(1),
                                "corp_name": re.search(r"<corp_name>(.*?)</corp_name>", b, re.S).group(1).strip()}
    return out


def _clean(name: str) -> str:
    """회사 이름 맞추기: 공백·㈜·주식회사 빼고, 한글로 적은 영문 머리(에스케이·엘지·에이치디)는 영문으로."""
    n = re.sub(r"\s|㈜|\(주\)|주식회사", "", name or "")
    for ko, en in (("에스케이", "SK"), ("엘지", "LG"), ("에이치디", "HD")):
        n = n.replace(ko, en)
    return n


def _is_common(kind: str | None) -> bool:
    return bool(re.search(r"보통|의결권(?:이)?\s*있", kind or ""))


SUFFIX = ("", "보험", "생명보험", "해상보험")  # DART 주주 이름이 회사 정식 이름일 때(삼성생명보험㈜ = 삼성생명)


def holders_of(rows: list[dict], corp: dict[str, dict], self_code: str | None = None) -> dict:
    """최대주주 현황 행들 → 그룹 상장 계열사 주주와 지분(큰 순), 그리고 최대주주와 특수관계인 합계('계' 행). 보통주만.
    이름이 정확히 같을 때만(뒤에 '보험'·'해상보험'만 더 붙는 것까지) 같은 회사로 본다 — 앞부분만 같은
    재단(삼성생명공익재단)·비상장 계열사(한화에너지)를 상장 계열사로 잘못 보지 않게. 자기 자신(자사주)은 뺀다."""
    names = {_clean(v["corp_name"]) + sfx: code for code, v in corp.items() for sfx in SUFFIX}
    firms, total, seen = {}, None, set()
    for r in rows:
        nm, kind, pct = _clean(r.get("nm")), r.get("stock_knd"), S.num(r.get("trmend_posesn_stock_qota_rt"))
        if not _is_common(kind) or pct is None or (nm, kind, pct) in seen:
            continue
        seen.add((nm, kind, pct))  # 같은 표가 두 번 오는 보고서가 있다
        if nm in ("계", "합계", "소계"):
            total = pct if total is None else max(total, pct)
            continue
        code = names.get(nm)
        if code and code != self_code and pct > 0:
            firms[code] = round(firms.get(code, 0) + pct, 2)
    return {"firms": [{"code": c, "pct": p} for c, p in sorted(firms.items(), key=lambda x: -x[1])], "related": total}


def _latest(corp_code: str, today: date) -> tuple[list[dict], str]:
    """가장 최근 정기보고서의 최대주주 현황. 숫자가 빈 보고서('-'만)는 건너뛴다."""
    # 1~3월엔 올해 보고서도, 지난해 사업보고서(3월 말 공시)도 아직 없다 → 지난해 3분기·반기·1분기까지
    tries = [(str(today.year), rc) for rc in REPORTS] + [(str(today.year - 1), rc) for rc in ("11011", *REPORTS)]
    for yr, rc in tries:
        d = EARN._dart("hyslrSttus.json", corp_code=corp_code, bsns_year=yr, reprt_code=rc).json()
        rows = d.get("list") or []
        if d.get("status") not in ("000", "013"):
            raise ValueError("DART shareholder report unavailable")
        if d.get("status") == "000" and any(S.num(r.get("trmend_posesn_stock_qota_rt")) for r in rows):
            return rows, f"{yr}-{rc}"
    return [], ""


def _report_month(report: str) -> str:
    year, _, code = report.partition("-")
    return f"{year}-{REPORT_MONTH[code]}" if re.fullmatch(r"\d{4}", year) and code in REPORT_MONTH else ""


def _ownership(row: dict) -> dict | None:
    pct, receipt = row.get("related"), row.get("receipt")
    period = _report_month(row.get("report") or "")
    if period and type(pct) in (int, float) and 0 <= pct <= 100 and isinstance(receipt, str) and re.fullmatch(r"\d{14}", receipt):
        return {"pct": pct, "period": period, "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"}
    return None


def refresh(now: datetime) -> dict:
    if not os.environ.get("DART_KEY"):
        return {**_DATA, "errors": ["그룹 지도: DART_KEY 없음"]}
    corp = corp_codes(_codes())
    known = _DATA.get("holders") or {}
    holders, errs = dict(known), []
    for code, v in corp.items():
        try:
            rows, rep = _latest(v["corp_code"], now.date())
            old = known.get(code)
            if not rows or (old and _report_month(rep) < _report_month(old.get("report") or "")):
                continue
            receipts = {r.get("rcept_no") for r in rows}
            receipt = next(iter(receipts)) if len(receipts) == 1 else None
            fresh = {**holders_of(rows, corp, code), "report": rep, "receipt": receipt}
            if old and _ownership(old) and not _ownership(fresh):
                errs.append(f"{code} 지분 합계 또는 원문 누락")
                continue
            holders[code] = fresh
        except Exception as e:
            errs.append(f"{code} {type(e).__name__}")
    return {"at": now.isoformat(timespec="seconds"), "corp": corp, "holders": holders,
            "errors": [f"그룹 지도: {len(errs)}곳 못 읽음({errs[0]})"] if errs else []}


def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("holders"), dict):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def _save(obj) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


def stale(now: datetime) -> bool:
    if _tried and now - _tried < _RETRY.gap(EVERY):
        return False
    try:
        return now - datetime.fromisoformat(_DATA["at"]) >= _RETRY.wait(EVERY, bool(_DATA.get("errors")))
    except (TypeError, KeyError, ValueError):
        return True


def refresh_soon(now: datetime) -> None:
    global _running, _tried
    with _lock:
        if _running or not stale(now):
            return
        _running, _tried = True, now

    def run():
        global _DATA, _running
        try:
            data = refresh(now)
            with _lock:
                _DATA = data
            _RETRY.record(bool(data.get("errors")))
            _save(data)
            log.info("그룹 지도 %d곳 %s", len(data["holders"]), data["errors"] or "")
        except Exception as e:
            log.warning("그룹 지도 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="groups", daemon=True).start()


def view() -> dict:
    """groups.html: 그룹별 계열사(지금 값·등락)와 그룹 안 주주, 우선주 괴리율."""
    codes = sorted(set(_codes()) | {c for p in PREFS for c in p})
    q = T.batch_quotes(codes)
    name = lambda c: (q.get(c) or {}).get("name") or c
    out = []
    for gid, ko, en, cs in GROUPS:
        members = []
        for c in cs:
            x = q.get(c) or {}
            hold = (_DATA.get("holders") or {}).get(c) or {}
            members.append({"code": c, "name": name(c), "name_en": N.en(name(c)), "price": x.get("price"),
                            "change_pct": x.get("change_pct"), "report": hold.get("report"), "related": hold.get("related"),
                            "owners": [{"code": f["code"], "name": name(f["code"]), "name_en": N.en(name(f["code"])), "pct": f["pct"]}
                                       for f in hold.get("firms", [])]})
        out.append({"id": gid, "name": ko, "name_en": en, "members": members})
    prefs = []
    for common, pref in PREFS:
        a, b = q.get(common) or {}, q.get(pref) or {}
        if a.get("price") and b.get("price"):
            prefs.append({"common": common, "pref": pref, "name": name(common), "name_en": N.en(name(common)), "pref_name": name(pref),
                          "common_price": a["price"], "pref_price": b["price"],
                          "discount": round((1 - b["price"] / a["price"]) * 100, 1)})
    return {"at": _DATA.get("at"), "groups": out, "prefs": sorted(prefs, key=lambda x: -x["discount"])}


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def research_ownership(codes: Iterable[str]) -> dict:
    holders = _DATA.get("holders") or {}
    result = {}
    for code in codes:
        if row := _ownership(holders.get(code, {})):
            result[code] = row
    return result


def status() -> dict:
    return {"at": _DATA.get("at"), "count": len(_DATA.get("holders") or {}), "errors": errors()}
