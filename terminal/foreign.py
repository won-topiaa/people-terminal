"""외국인 투자자 눈으로 본 한국 시장.

- 달러로 본 코스피·코스닥(usd_view): 원화 등락과 원/달러 변화로 달러 기준 등락·환율 효과를 낸다. 오늘과 30거래일.
  달러 기준 등락 = (1 + 원화 등락) ÷ (1 + 원/달러 변화) − 1. 원/달러가 오르면(원화 약세) 달러로 바꾼 값은 덜 오른다.
- 밤사이 미국에서 본 한국(overnight): EWY(아이셰어즈 MSCI 한국 ETF)와 한국 기업 ADR의 미국 종가·등락.
  네이버 해외 시세(terminal/watch.py와 같은 길). 역외 원/달러(NDF)·코스피200 야간선물은 무료로 받을 곳이 없어 뺐다.
- 종목별 외국인 수급(flows): 코스피 시가총액 상위 50개의 외국인 순매수(주식 수 × 종가)·보유 비율·20거래일 보유 비율 변화,
  외국인 한도가 있는 종목(통신·항공·전력 등)의 한도 소진율. 네이버 종목 투자자 동향(/api/stock/{code}/trend)과
  종목 요약(/integration의 외인소진율). 하루에 한 번 바뀌는 자료라 1시간마다 뒤에서 받아 CACHE/foreign.json에 둔다.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import names as N
from . import sources as S
from . import watch as WL

log = logging.getLogger("terminal.foreign")

PATH = S.CACHE / "foreign.json"
TOP = 50                       # 수급을 보는 코스피 시가총액 상위 종목 수
EVERY = timedelta(hours=1)     # 종목별 수급(하루 한 번 바뀜)
RETRY = timedelta(minutes=20)  # 못 받았을 때
LIMIT_EVERY = timedelta(hours=6)  # 외국인 한도 소진율(천천히 바뀜)
OVERNIGHT_TTL = 300            # EWY·ADR 시세(미국 장중엔 5분마다)

# (네이버 해외 코드, 티커, 국내 종목 코드). ADR 1주가 국내 몇 주인지(비율)는 회사마다 달라 값 비교는 하지 않고 등락만 본다
ADRS = [("EWY", "EWY", None), ("SKHY.O", "SKHY", "000660"), ("KB", "KB", "105560"), ("SHG", "SHG", "055550"),
        ("WF", "WF", "316140"), ("PKX", "PKX", "005490"), ("KEP", "KEP", "015760"), ("SKM", "SKM", "017670"),
        ("KT", "KT", "030200"), ("LPL", "LPL", "034220")]
EWY_NAME = ("아이셰어즈 MSCI 한국 ETF", "iShares MSCI South Korea ETF")

_DATA: dict = {"at": None, "date": None, "rows": [], "limits_at": None, "limits": {}, "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None
_ON = S.TTLCache(20)


# ---------------------------------------------------------------- 달러로 본 코스피·코스닥

def _usd(r: float | None, fx: float | None) -> float | None:
    """원화 등락 r%, 원/달러 변화 fx% → 달러 기준 등락%."""
    if r is None or fx is None:
        return None
    return round(((1 + r / 100) / (1 + fx / 100) - 1) * 100, 2)


def _window(q: dict, usd: dict) -> dict | None:
    """두 30일 흐름이 같이 있는 첫날부터 오늘까지: 원화·달러 기준 등락과 시작 날짜."""
    qd, ud = q.get("days") or [], usd.get("days") or []
    if not qd or not ud or len(qd) != len(q.get("spark") or []) or len(ud) != len(usd.get("spark") or []):
        return None
    fx_by = dict(zip(ud, usd["spark"]))
    common = [(d, v) for d, v in zip(qd, q["spark"]) if d in fx_by]
    if len(common) < 10:
        return None
    (d0, v0), (_, v1) = common[0], (qd[-1], q["spark"][-1])
    f0, f1 = fx_by[d0], usd["spark"][-1]
    krw = (v1 / v0 - 1) * 100
    fx = (f1 / f0 - 1) * 100
    return {"from": d0, "krw": round(krw, 2), "usd": _usd(krw, fx), "fx": round(fx, 2)}


def usd_view(market: dict) -> dict | None:
    usd = next((q for q in market.get("macro", []) if q.get("key") == "usdkrw"), None)
    if not usd or usd.get("change_pct") is None:
        return None
    rows = []
    for key in ("KOSPI", "KOSDAQ"):
        q = next((x for x in market.get("indices", []) if x.get("key") == key), None)
        if not q or q.get("change_pct") is None:
            continue
        today = _usd(q["change_pct"], usd["change_pct"])
        rows.append({"key": key, "name": q["name"], "krw": q["change_pct"], "usd": today,
                     "fx_effect": round(today - q["change_pct"], 2), "month": _window(q, usd), "as_of": q.get("as_of")})
    if not rows:
        return None
    return {"fx": {"value": usd.get("value"), "change_pct": usd["change_pct"], "as_of": usd.get("as_of")}, "rows": rows}


# ---------------------------------------------------------------- 밤사이 미국에서 본 한국(EWY·ADR)

def overnight() -> dict | None:
    def get():
        with ThreadPoolExecutor(max_workers=len(ADRS)) as ex:
            quotes = list(ex.map(lambda a: WL.quote(a[0]), ADRS))
        out = []
        for (code, ticker, local), q in zip(ADRS, quotes):
            if q.get("error") or q.get("price") is None:
                continue
            ko, en = EWY_NAME if ticker == "EWY" else (q.get("name") or ticker, q.get("name_en") or ticker)
            out.append({"ticker": ticker, "code": code, "local": local, "name": ko, "name_en": en,
                        "price": q["price"], "change_pct": q.get("change_pct"), "as_of": q.get("as_of"),
                        "status": q.get("status"), "url": q.get("url"), "spark": q.get("spark")})
        ewy = next((x for x in out if x["ticker"] == "EWY"), None)
        return {"ewy": ewy, "adrs": [x for x in out if x["ticker"] != "EWY"]} if out else None
    return _ON.get("overnight", OVERNIGHT_TTL, get)


# ---------------------------------------------------------------- 종목별 외국인 수급

def _int(v) -> int | None:
    n = S.num(v)
    return None if n is None else int(n)


def _pct(v) -> float | None:
    return S.num(str(v or "").replace("%", ""))


def _trend(code: str) -> list[dict]:
    return S._json(f"{S.NAVER_M}/api/stock/{code}/trend?pageSize=21")


def _limit_rate(code: str) -> float | None:
    d = S._json(f"{S.NAVER_M}/api/stock/{code}/integration")
    return next((_pct(t.get("value")) for t in d.get("totalInfos", []) if t.get("code") == "foreignRate"), None)


def stock_row(leader: dict, trend: list[dict], limit_rate: float | None = None) -> dict | None:
    """종목 하나: 마지막 거래일 외국인 순매수(억 원), 5거래일 합, 보유 비율과 20거래일 변화, 한도 소진율."""
    if not trend:
        return None
    day = lambda r: (_int(r.get("foreignerPureBuyQuant")) or 0) * (S.num(r.get("closePrice")) or 0) / 1e8
    hold = _pct(trend[0].get("foreignerHoldRatio"))
    old = _pct(trend[20].get("foreignerHoldRatio")) if len(trend) > 20 else None
    # 한도가 있는 종목은 소진율(보유 ÷ 한도)이 보유 비율보다 크다. 차이가 작으면 한도 없음(소진율 = 보유 비율)
    limited = limit_rate is not None and hold is not None and limit_rate - hold > 1.0
    return {"code": leader["code"], "name": leader["name"], "name_en": N.en(leader["name"]),
            "date": str(trend[0].get("bizdate") or ""), "close": S.num(trend[0].get("closePrice")),
            "net": round(day(trend[0]), 1), "net5": round(sum(day(r) for r in trend[:5]), 1),
            "hold": hold, "hold_chg20": round(hold - old, 2) if hold is not None and old is not None else None,
            "limit_rate": limit_rate if limited else None,
            "url": f"https://m.stock.naver.com/domestic/stock/{leader['code']}/total"}


def refresh(now: datetime) -> dict:
    leaders = S.kr_leaders(TOP)
    N.want(r["name"] for r in leaders)
    errs = []

    def trend(r):
        try:
            return _trend(r["code"])
        except Exception as e:
            errs.append(type(e).__name__)
            return []
    with ThreadPoolExecutor(max_workers=8) as ex:
        trends = list(ex.map(trend, leaders))
    limits = dict(_DATA.get("limits") or {})
    stale = not _DATA.get("limits_at") or now - datetime.fromisoformat(_DATA["limits_at"]) >= LIMIT_EVERY
    if stale:
        def rate(r):
            try:
                return r["code"], _limit_rate(r["code"])
            except Exception:
                return r["code"], limits.get(r["code"])
        with ThreadPoolExecutor(max_workers=8) as ex:
            limits.update({c: v for c, v in ex.map(rate, leaders) if v is not None})
    rows = [x for x in (stock_row(r, t, limits.get(r["code"])) for r, t in zip(leaders, trends)) if x]
    dates = sorted({r["date"] for r in rows if r["date"]})
    data = {"at": now.isoformat(timespec="seconds"), "date": dates[-1] if dates else None, "rows": rows,
            "limits_at": now.isoformat(timespec="seconds") if stale else _DATA.get("limits_at"), "limits": limits,
            "errors": [f"외국인 종목 수급: {len(errs)}종목 못 읽음({errs[0]})"] if errs else []}
    if not rows and _DATA.get("rows"):  # 통째로 못 받았으면 지난 자료를 둔다
        data = {**_DATA, "errors": [f"외국인 종목 수급: 못 읽음({errs[0] if errs else '빈 응답'})"]}
    return data


def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("rows"), list):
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
        return now - datetime.fromisoformat(_DATA["at"]) >= (RETRY if _DATA.get("errors") else EVERY)
    except (TypeError, KeyError, ValueError):
        return True


def refresh_soon(now: datetime) -> None:
    """낡았으면 뒤에서 새로 받는다(1분 갱신은 지난 자료로 화면을 만든다)."""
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
            log.info("외국인 종목 수급 %d종목(%s)", len(data["rows"]), data.get("date"))
        except Exception as e:
            log.warning("외국인 종목 수급 갱신 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="foreign", daemon=True).start()


def flows() -> dict | None:
    """화면용: 종목 행(이름은 지금 아는 영어 이름으로 다시 붙인다)."""
    d = _DATA
    if not d.get("rows"):
        return None
    return {"at": d.get("at"), "date": d.get("date"),
            "rows": [{**r, "name_en": r.get("name_en") or N.en(r["name"])} for r in d["rows"]]}


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "date": _DATA.get("date"), "count": len(_DATA.get("rows") or []), "errors": errors()}
