"""공매도·대차 — 한국거래소 공매도 종합포털 + 금융투자협회 FreeSIS.

- 공매도 거래: 시장(코스피·코스닥) 전체 하루 공매도 금액과 거래대금 대비 비중. 네이버 증권 종목 화면이 넣어 두는
  거래소 공매도 포털(srtLoader)의 공개 조회(MDC_OUT, 로그인 없음) MDCSTAT30201_OUT — 업종 '대표 › 코스피/코스닥'.
- 공매도 순보유잔고: 같은 포털 MDCSTAT30601_OUT. 보고 의무 때문에 거래일보다 이틀(T+2) 늦게 나온다.
  BAL_AMT 잔고 금액(원), BAL_RTO2 시가총액 대비(%).
- 대차잔고: FreeSIS 대차거래추이(STATSCU0100000140BO). 빌려 간 주식 = 공매도 대기 물량으로 많이 읽는다.
  TMPV3 체결·TMPV4 상환(주), TMPV6 잔고 금액(백만 원).
- 금액은 모두 억 원으로 바꿔 둔다. 3시간마다 받아 CACHE/shorts.json에 두고, 실패한 쪽은 지난 자료와 지연 안내를 보이며 30분 뒤 재시도한다.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta

import requests

from . import retail as R
from . import sources as S

log = logging.getLogger("terminal.shorts")

PATH = S.CACHE / "shorts.json"
KRX = "https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd"
LOADER = "https://data.krx.co.kr/comm/srt/srtLoader/index.cmd?screenId="
LENDING = "STATSCU0100000140BO"
MARKETS = {"KOSPI": "1", "KOSDAQ": "2"}
DAYS = 100           # 받는 기간(달력 날짜) — 약 60거래일
EVERY = timedelta(hours=3)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)

_DATA: dict = {"at": None, "trades": {}, "balance": {}, "lending": [], "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def _krx(screen: str, bld: str, market: str, start: str, end: str) -> list[dict]:
    tp = MARKETS[market]
    body = {"bld": f"dbms/MDC_OUT/STAT/srt/{bld}", "locale": "ko_KR", "indTpCd": tp, "mktTpCd": tp,
            "indAggClssCd": "001", "idxIndCd": "001", "strtDd": start, "endDd": end}
    r = S._S.post(KRX, data=body, timeout=20, headers={"Referer": LOADER + screen, "X-Requested-With": "XMLHttpRequest"})
    r.raise_for_status()
    return r.json().get("OutBlock_1") or []


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _date(v) -> str | None:
    d = str(v or "").replace("/", "-")
    return d if len(d) == 10 and d[4] == "-" and d[7] == "-" else None


def trades(rows: list[dict]) -> list[dict]:
    """[{TRD_DD: '2026/12/11', CVSRTSELL_TRDVAL: '1,268,962,650,873', TRDVAL_WT: '6.43'}] → 오래된 것부터 [{date, value(억 원), share(%)}]."""
    out = []
    for r in rows:
        d, v, w = _date(r.get("TRD_DD")), _num(r.get("CVSRTSELL_TRDVAL")), _num(r.get("TRDVAL_WT"))
        if d and v is not None and w is not None:
            out.append({"date": d, "value": round(v / 1e8), "share": w})
    return sorted(out, key=lambda x: x["date"])


def balances(rows: list[dict]) -> list[dict]:
    """[{RPT_DUTY_OCCR_DD, BAL_AMT(원), BAL_RTO2(시총 대비 %)}] → 오래된 것부터 [{date, value(억 원), ratio}]."""
    out = []
    for r in rows:
        d, v, w = _date(r.get("RPT_DUTY_OCCR_DD")), _num(r.get("BAL_AMT")), _num(r.get("BAL_RTO2"))
        if d and v is not None and w is not None:
            out.append({"date": d, "value": round(v / 1e8), "ratio": w})
    return sorted(out, key=lambda x: x["date"])


def _error_name(error: Exception) -> str:
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


def refresh(now: datetime) -> dict:
    end = now.strftime("%Y%m%d")
    start = (now - timedelta(days=DAYS)).strftime("%Y%m%d")
    out = {"trades": {}, "balance": {}, "lending": [], **_DATA}
    out["trades"], out["balance"] = dict(out["trades"]), dict(out["balance"])
    errs = []
    for market in MARKETS:
        for name, screen, bld, parse in (("trades", "MDCSTAT302", "MDCSTAT30201_OUT", trades),
                                         ("balance", "MDCSTAT306", "MDCSTAT30601_OUT", balances)):
            try:
                s = parse(_krx(screen, bld, market, start, end))
                if s:
                    out[name][market] = s
                else:
                    errs.append(f"{name} {market} 빈 응답")
            except Exception as e:
                errs.append(f"{name} {market} {_error_name(e)}")
    try:
        s = R.series(R._query(LENDING, start, end), "TMPV6")
        if s:
            out["lending"] = s
        else:
            errs.append("lending 빈 응답")
    except Exception as e:
        errs.append(f"lending {_error_name(e)}")
    out.update(at=now.isoformat(timespec="seconds"), errors=[f"공매도·대차: {', '.join(errs)}"] if errs else [])
    return out


def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("trades"), dict):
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
        interval = _RETRY.wait(EVERY, bool(_DATA.get("errors")))
        return now - datetime.fromisoformat(_DATA["at"]) >= interval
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
            log.info("공매도·대차: 거래 %s · 잔고 %s · 대차 %d일 %s", {k: len(v) for k, v in data["trades"].items()},
                     {k: len(v) for k, v in data["balance"].items()}, len(data["lending"]), data["errors"] or "")
        except Exception as e:
            log.warning("공매도·대차 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="shorts", daemon=True).start()


def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 2) if xs else None


def _current(part: str, last_trade_day: str) -> bool:
    """실패한 한 조각('trades KOSPI HTTP 500')의 지난 자료가 이미 최신인지. 거래는 마지막 거래일,
    순보유잔고는 T+2 공시라 그 두 거래일 전, 대차잔고는 마지막 거래일까지 있으면 최신."""
    name, _, rest = part.partition(" ")
    trades = (_DATA.get("trades") or {}).get(rest.split(" ", 1)[0]) or []
    if name == "trades":
        return bool(trades) and trades[-1]["date"] >= last_trade_day
    if name == "balance":
        bal = (_DATA.get("balance") or {}).get(rest.split(" ", 1)[0]) or []
        return bool(bal) and len(trades) >= 3 and trades[-1]["date"] >= last_trade_day and bal[-1]["date"] >= trades[-3]["date"]
    if name == "lending":
        lend = _DATA.get("lending") or []
        return bool(lend) and lend[-1]["date"] >= last_trade_day
    return False


def visible_errors(last_trade_day: str | None) -> list[str]:
    """화면에 알릴 오류. 주말·휴장·거래소 점검처럼 새로 받을 자료가 없고 지난 자료가 곧 최신이면 알리지 않는다.
    last_trade_day = 코스피 마지막 거래일(YYYY-MM-DD). 운영 확인(/api/health)은 errors()를 그대로 쓴다."""
    raw = errors()
    if not raw or not last_trade_day:
        return raw
    prefix = "공매도·대차: "
    parts = [p for e in raw for p in (e[len(prefix):] if e.startswith(prefix) else e).split(", ")]
    left = [p for p in parts if not _current(p, last_trade_day)]
    return [prefix + ", ".join(left)] if left else []


def view(last_trade_day: str | None = None) -> dict | None:
    """시장별 오늘 공매도(금액·비중·20거래일 평균 비중) · 공매도 잔고 · 대차잔고(전 거래일·5/20거래일 변화)."""
    tr, bal, lend = _DATA.get("trades") or {}, _DATA.get("balance") or {}, _DATA.get("lending") or []
    if not tr and not bal and not lend:
        return None
    out: dict = {"at": _DATA.get("at"), "trades": {}, "balance": {}, "errors": visible_errors(last_trade_day)}
    for m, s in tr.items():
        if s:
            last = s[-1]
            out["trades"][m] = {"date": last["date"], "value": last["value"], "share": last["share"],
                                "avg20": _avg([x["share"] for x in s[-21:-1]]), "spark": [x["share"] for x in s[-60:]]}
    for m, s in bal.items():
        if s:
            out["balance"][m] = {**R._balance(s, "value"), "ratio": s[-1]["ratio"]}
    if lend:
        out["lending"] = R._balance(lend, "TMPV6")
    return out


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "trades": {k: len(v) for k, v in (_DATA.get("trades") or {}).items()},
            "balance": {k: len(v) for k, v in (_DATA.get("balance") or {}).items()}, "lending": len(_DATA.get("lending") or []),
            "errors": errors()}
