"""주식시장 신용 — 금융투자협회 FreeSIS.

- 투자자예탁금: 증권 계좌에 넣어 둔 돈(주식을 살 수 있는 대기 자금). 늘면 개인의 매수 여력이 커진다.
- 신용거래융자 잔고와 위탁매매 미수금 대비 실제 반대매매는 별개다.
- FreeSIS 화면이 쓰는 조회(meta/getMetaDataList.do). 단위는 백만 원 → 억 원으로 바꿔 둔다.
  STATSCU0100000060BO 증시자금추이(TMPV2 예탁금, TMPV5 미수금, TMPV6 실제 반대매매금액,
  TMPV7 미수금 대비 반대매매 비중[%]), STATSCU0100000070BO 신용공여잔고추이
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
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)

_DATA: dict = {"at": None, "deposit": [], "credit": [], "settlement": [], "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def _query(obj: str, start: str, end: str) -> list[dict]:
    body = {"dmSearch": {"tmpV40": "1000000", "tmpV41": "1", "tmpV1": "D", "tmpV45": start, "tmpV46": end, "OBJ_NM": obj}}
    r = S._S.post(URL, json=body, timeout=20, headers={"Referer": "https://freesis.kofia.or.kr/"})
    r.raise_for_status()
    return r.json().get("ds1") or []


def series(rows: list[dict], *keys: str, rates: tuple[str, ...] = ()) -> list[dict]:
    """[{TMPV1: '20261130', TMPV2: 87679428, …}] → 오래된 것부터 [{date, <key>: 억 원}]."""
    out = []
    for r in rows:
        d = str(r.get("TMPV1") or "")
        if len(d) != 8 or not all(isinstance(r.get(k), (int, float)) for k in (*keys, *rates)):
            continue
        out.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", **{k: round(r[k] / 100) for k in keys},
                    **{k: r[k] for k in rates}})
    return sorted(out, key=lambda x: x["date"])


def refresh(now: datetime) -> dict:
    end = now.strftime("%Y%m%d")
    start = (now - timedelta(days=DAYS)).strftime("%Y%m%d")
    out, errs = {"settlement": [], **_DATA}, []
    for name, obj, keys in (("deposit", DEPOSIT, ("TMPV2",)), ("credit", CREDIT, ("TMPV2", "TMPV3", "TMPV4"))):
        try:
            rows = _query(obj, start, end)
            s = series(rows, *keys)
            if s:
                out[name] = s
            else:
                errs.append(f"{name} 빈 응답")
            if name == "deposit":
                settlement = series(rows, "TMPV5", "TMPV6", rates=("TMPV7",))
                if settlement:
                    out["settlement"] = settlement
                else:
                    errs.append("settlement 빈 응답")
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
    if _tried and now - _tried < _RETRY.gap(EVERY):
        return False
    if "settlement" not in _DATA:  # 이전 캐시에는 새 통계가 없으므로 다음 정기 갱신까지 기다리지 않는다
        return True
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
            log.info("개인 투자자 온도: 예탁금 %d일 · 신용융자 %d일 %s", len(data["deposit"]), len(data["credit"]), data["errors"] or "")
        except Exception as e:
            log.warning("개인 투자자 온도 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="retail", daemon=True).start()


def _change(s: list[dict], key: str, back: int) -> float | None:
    if len(s) <= back or not s[-1 - back].get(key):
        return None
    return round((s[-1][key] / s[-1 - back][key] - 1) * 100, 1)


def _balance(s: list[dict], key: str) -> dict:
    return {"date": s[-1]["date"], "value": s[-1][key],
            "d1": s[-1][key] - s[-2][key] if len(s) > 1 else None,
            "w1": _change(s, key, 5), "m1": _change(s, key, 20), "spark": [x[key] for x in s[-60:]]}


def view() -> dict | None:
    """잔고·전 거래일 증감·5/20거래일 변화율과 별도 미수금 통계."""
    dep, cre = _DATA.get("deposit") or [], _DATA.get("credit") or []
    settlement = _DATA.get("settlement") or []
    if not dep and not cre and not settlement:
        return None
    out = {"at": _DATA.get("at")}
    if dep:
        out["deposit"] = _balance(dep, "TMPV2")
    if cre:
        last = cre[-1]
        out["credit"] = {**_balance(cre, "TMPV2"), "kospi": last["TMPV3"], "kosdaq": last["TMPV4"],
                         "segments": {"kospi": _balance(cre, "TMPV3"), "kosdaq": _balance(cre, "TMPV4")}}
    if dep and cre and dep[-1]["date"] == cre[-1]["date"] and dep[-1]["TMPV2"]:
        out["credit_to_deposit"] = round(cre[-1]["TMPV2"] / dep[-1]["TMPV2"] * 100, 1)
    if settlement:
        last = settlement[-1]
        out["settlement"] = {"date": last["date"], "receivables": last["TMPV5"], "forced_sales": last["TMPV6"],
                             "forced_sales_pct": last["TMPV7"]}
    return out


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "deposit": len(_DATA.get("deposit") or []), "credit": len(_DATA.get("credit") or []),
            "errors": errors()}
