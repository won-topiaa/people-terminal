"""개인 투자자 온도 — 금융투자협회 통계(FreeSIS)의 투자자예탁금과 신용거래융자 잔고.

- 투자자예탁금: 증권 계좌에 넣어 둔 돈(주식을 살 수 있는 대기 자금). 늘면 개인의 매수 여력이 커진다.
- 신용거래융자: 빚을 내 산 주식(코스피·코스닥). 크게 늘면 과열, 급히 줄면 반대매매·투매 신호로 읽힌다.
- 매수·매도 신호가 아니라 개인 쏠림의 크기를 보여 준다. 하루 늦게(전 거래일 기준) 나온다.
- FreeSIS 화면이 쓰는 조회(meta/getMetaDataList.do). 단위는 백만 원 → 억 원으로 바꿔 둔다.
  STATSCU0100000060BO 증시자금추이(TMPV2 투자자예탁금), STATSCU0100000070BO 신용공여잔고추이
  (TMPV2 신용거래융자 전체, TMPV3 유가증권시장, TMPV4 코스닥시장).
- 6시간마다 뒤에서 받아 CACHE/retail.json에 둔다.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta

from . import sources as S

log = logging.getLogger("terminal.retail")

PATH = S.CACHE / "retail.json"
URL = "https://freesis.kofia.or.kr/meta/getMetaDataList.do"
DEPOSIT, CREDIT = "STATSCU0100000060BO", "STATSCU0100000070BO"
DAYS = 100           # 받는 기간(달력 날짜) — 약 60거래일
EVERY = timedelta(hours=6)
RETRY = timedelta(minutes=30)

_DATA: dict = {"at": None, "deposit": [], "credit": [], "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def _query(obj: str, start: str, end: str) -> list[dict]:
    body = {"dmSearch": {"tmpV40": "1000000", "tmpV41": "1", "tmpV1": "D", "tmpV45": start, "tmpV46": end, "OBJ_NM": obj}}
    r = S._S.post(URL, json=body, timeout=20, headers={"Referer": "https://freesis.kofia.or.kr/"})
    r.raise_for_status()
    return r.json().get("ds1") or []


def series(rows: list[dict], *keys: str) -> list[dict]:
    """[{TMPV1: '20261130', TMPV2: 87679428, …}] → 오래된 것부터 [{date, <key>: 억 원}]."""
    out = []
    for r in rows:
        d = str(r.get("TMPV1") or "")
        if len(d) != 8 or not all(isinstance(r.get(k), (int, float)) for k in keys):
            continue
        out.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", **{k: round(r[k] / 100) for k in keys}})
    return sorted(out, key=lambda x: x["date"])


def refresh(now: datetime) -> dict:
    end = now.strftime("%Y%m%d")
    start = (now - timedelta(days=DAYS)).strftime("%Y%m%d")
    out, errs = dict(_DATA), []
    for name, obj, keys in (("deposit", DEPOSIT, ("TMPV2",)), ("credit", CREDIT, ("TMPV2", "TMPV3", "TMPV4"))):
        try:
            s = series(_query(obj, start, end), *keys)
            if s:
                out[name] = s
            else:
                errs.append(f"{name} 빈 응답")
        except Exception as e:
            errs.append(f"{name} {type(e).__name__}")
    out.update(at=now.isoformat(timespec="seconds"), errors=[f"개인 투자자 온도: {', '.join(errs)}"] if errs else [])
    return out


def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("deposit"), list):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def _save(obj) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


def stale(now: datetime) -> bool:
    if _tried and now - _tried < RETRY:
        return False
    try:
        return now - datetime.fromisoformat(_DATA["at"]) >= EVERY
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
            _save(data)
            log.info("개인 투자자 온도: 예탁금 %d일 · 신용융자 %d일 %s", len(data["deposit"]), len(data["credit"]), data["errors"] or "")
        except Exception as e:
            log.warning("개인 투자자 온도 갱신 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="retail", daemon=True).start()


def _change(s: list[dict], key: str, back: int) -> float | None:
    if len(s) <= back or not s[-1 - back].get(key):
        return None
    return round((s[-1][key] / s[-1 - back][key] - 1) * 100, 1)


def view() -> dict | None:
    """화면용: 마지막 값 · 1주(5거래일)·1개월(20거래일) 변화율 · 60거래일 흐름."""
    dep, cre = _DATA.get("deposit") or [], _DATA.get("credit") or []
    if not dep and not cre:
        return None
    out = {"at": _DATA.get("at")}
    if dep:
        out["deposit"] = {"date": dep[-1]["date"], "value": dep[-1]["TMPV2"], "w1": _change(dep, "TMPV2", 5),
                          "m1": _change(dep, "TMPV2", 20), "spark": [x["TMPV2"] for x in dep[-60:]]}
    if cre:
        last = cre[-1]
        out["credit"] = {"date": last["date"], "value": last["TMPV2"], "kospi": last["TMPV3"], "kosdaq": last["TMPV4"],
                         "w1": _change(cre, "TMPV2", 5), "m1": _change(cre, "TMPV2", 20), "spark": [x["TMPV2"] for x in cre[-60:]]}
    if dep and cre and dep[-1]["TMPV2"]:
        out["credit_to_deposit"] = round(cre[-1]["TMPV2"] / dep[-1]["TMPV2"] * 100, 1)  # 예탁금 대비 빚투 비율
    return out


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "deposit": len(_DATA.get("deposit") or []), "credit": len(_DATA.get("credit") or []),
            "errors": errors()}
