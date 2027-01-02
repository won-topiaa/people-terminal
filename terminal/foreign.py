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
import re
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
RETRY = timedelta(minutes=10)  # 못 받았을 때(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
INFO_EVERY = timedelta(hours=6)  # 종목 요약(외국인 한도 소진율·PER·PBR·배당 — 천천히 바뀜)
OVERNIGHT_TTL = 300            # EWY·ADR 시세(미국 장중엔 5분마다)

# (네이버 해외 코드, 티커, 국내 종목 코드). ADR 1주가 국내 몇 주인지(비율)는 회사마다 달라 값 비교는 하지 않고 등락만 본다
ADRS = [("EWY", "EWY", None), ("SKHY.O", "SKHY", "000660"), ("KB", "KB", "105560"), ("SHG", "SHG", "055550"),
        ("WF", "WF", "316140"), ("PKX", "PKX", "005490"), ("KEP", "KEP", "015760"), ("SKM", "SKM", "017670"),
        ("KT", "KT", "030200"), ("LPL", "LPL", "034220")]
EWY_NAME = ("아이셰어즈 MSCI 한국 ETF", "iShares MSCI South Korea ETF")

_DATA: dict = {"at": None, "date": None, "rows": [], "info_at": None, "info": {}, "errors": []}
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
    if qd[-1] not in fx_by:  # 끝 날짜가 다르면(지수 휴장·환율 먼저 바뀐 날) 섞지 않는다
        return None
    (d0, v0), (d1, v1) = common[0], (qd[-1], q["spark"][-1])
    f0, f1 = fx_by[d0], fx_by[d1]
    krw = (v1 / v0 - 1) * 100
    fx = (f1 / f0 - 1) * 100
    return {"from": d0, "krw": round(krw, 2), "usd": _usd(krw, fx), "fx": round(fx, 2)}


def usd_view(market: dict) -> dict | None:
    usd = next((q for q in market.get("macro", []) if q.get("key") == "usdkrw"), None)
    if not usd or usd.get("change_pct") is None:
        return None
    rows = []
    fx_day = (usd.get("as_of") or "")[:10]
    for key in ("KOSPI", "KOSDAQ"):
        q = next((x for x in market.get("indices", []) if x.get("key") == key), None)
        # 등락이 같은 날의 것일 때만(지수 휴장일에 환율만 움직인 날 등은 섞지 않는다)
        if not q or q.get("change_pct") is None or (q.get("as_of") or "")[:10] != fx_day:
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
    """새 날짜부터 22거래일. 20거래일 변화에 21일이 들고, 하루는 _common_day가 맨 앞을 뺄 때의 여유."""
    return S._json(f"{S.NAVER_M}/api/stock/{code}/trend?pageSize=22")


def _common_day(trends: list[list[dict]]) -> str:
    """종목 열에 아홉 이상이 자료를 낸 가장 새 날짜. 네이버가 종목마다 새 날짜로 바꾸는 도중에 받으면 몇 종목만 앞서 있어서,
    그대로 쓰면 순매수 상위가 그 몇 종목 사이의 순위가 된다. 거래 정지 등으로 뒤처진 몇 종목은 기다리지 않는다."""
    latest = sorted((str(t[0].get("bizdate") or "") for t in trends if t), reverse=True)
    return latest[(9 * len(latest) + 9) // 10 - 1] if latest else ""


def _val(v) -> float | None:
    """'6.05배' · '3.09%' · '5,913원' · 'N/A' → 숫자."""
    return S.num(re.sub(r"[^\d.\-]", "", str(v or "")) or None)


def info_of(total_infos: list[dict]) -> dict:
    """네이버 종목 요약(totalInfos) → 외국인 소진율·PER·추정 PER·PBR·배당수익률·주당배당금·52주 고저."""
    t = {x.get("code"): x.get("value") for x in total_infos or []}
    return {"foreign_rate": _val(t.get("foreignRate")), "per": _val(t.get("per")), "cns_per": _val(t.get("cnsPer")),
            "pbr": _val(t.get("pbr")), "div": _val(t.get("dividendYieldRatio")), "dps": _val(t.get("dividend")),
            "high52": _val(t.get("highPriceOf52Weeks")), "low52": _val(t.get("lowPriceOf52Weeks"))}


def stock_info(code: str) -> dict:
    return info_of(S._json(f"{S.NAVER_M}/api/stock/{code}/integration").get("totalInfos"))


def stock_row(leader: dict, trend: list[dict], info: dict | None = None) -> dict | None:
    """종목 하나: 마지막 거래일 외국인 순매수(억 원), 5거래일 합, 보유 비율과 20거래일 변화, 한도 소진율,
    그리고 밸류업 판에 쓰는 PER·추정 PER·PBR·배당수익률·시가총액(억 원)."""
    if not trend:
        return None
    info = info or {}
    limit_rate = info.get("foreign_rate")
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
            "cap": leader.get("cap"), "per": info.get("per"), "cns_per": info.get("cns_per"), "pbr": info.get("pbr"),
            "div": info.get("div"),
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
    if day := _common_day(trends):  # 먼저 바뀐 종목도 같은 날의 값으로 맞춘다
        trends = [[r for r in t if str(r.get("bizdate") or "") <= day] for t in trends]
    infos = dict(_DATA.get("info") or {})
    stale = not _DATA.get("info_at") or now - datetime.fromisoformat(_DATA["info_at"]) >= INFO_EVERY
    if stale:
        def one(r):
            try:
                return r["code"], stock_info(r["code"])
            except Exception:
                return r["code"], infos.get(r["code"])
        with ThreadPoolExecutor(max_workers=8) as ex:
            infos.update({c: v for c, v in ex.map(one, leaders) if v})
    rows = [x for x in (stock_row(r, t, infos.get(r["code"])) for r, t in zip(leaders, trends)) if x]
    dates = sorted({r["date"] for r in rows if r["date"]})
    data = {"at": now.isoformat(timespec="seconds"), "date": dates[-1] if dates else None, "rows": rows,
            "info_at": now.isoformat(timespec="seconds") if stale else _DATA.get("info_at"), "info": infos,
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
    if _tried and now - _tried < _RETRY.gap(EVERY):
        return False
    if _DATA.get("rows") and not _DATA.get("info_at"):  # 밸류업 판 이전 저장본(PER·PBR 없음): 바로 다시
        return True
    try:
        return now - datetime.fromisoformat(_DATA["at"]) >= _RETRY.wait(EVERY, bool(_DATA.get("errors")))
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
            _RETRY.record(bool(data.get("errors")))
            _save(data)
            log.info("외국인 종목 수급 %d종목(%s)", len(data["rows"]), data.get("date"))
        except Exception as e:
            log.warning("외국인 종목 수급 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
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


def valuation(returns: dict[str, list[dict]] | None = None) -> dict | None:
    """밸류업·코리아 디스카운트 판: 시가총액 상위 50종목의 PER·PBR·배당수익률과 최근 주주환원 공시.
    합계 PER·PBR = 시가총액 합 ÷ (각 종목 시가총액 ÷ PER) 합(시가총액 가중 조화평균, 적자 종목 PER은 뺀다)."""
    rows = [r for r in _DATA.get("rows") or [] if r.get("cap")]
    if not rows or not any(r.get("pbr") for r in rows):
        return None
    def agg(key):
        xs = [(r["cap"], r[key]) for r in rows if r.get(key) and r[key] > 0]
        return round(sum(c for c, _ in xs) / sum(c / v for c, v in xs), 2) if xs else None
    divs = [(r["cap"], r["div"]) for r in rows if r.get("div") is not None]
    returns = returns or {}
    return {"date": _DATA.get("info_at"), "n": len(rows), "per": agg("per"), "cns_per": agg("cns_per"), "pbr": agg("pbr"),
            "div": round(sum(c * v for c, v in divs) / sum(c for c, _ in divs), 2) if divs else None,
            "below_book": sum(1 for r in rows if r.get("pbr") and r["pbr"] < 1),
            "rows": [{k: r.get(k) for k in ("code", "name", "cap", "per", "cns_per", "pbr", "div", "url")}
                     | {"name_en": r.get("name_en") or N.en(r["name"]), "returns": returns.get(r["code"], [])[:3]} for r in rows]}


# ---------------------------------------------------------------- 종목 한 장(stock.html, /api/stock)

_PAGE = S.TTLCache(300)
PAGE_TTL = 60
INFO_TTL = 3600
TREND_TTL = 1800


def _eok_of(text) -> float | None:
    """'1,124조 2,394억' → 11242394(억 원)."""
    m = re.match(r"\s*(?:([\d,]+)조)?\s*(?:([\d,]+)억)?", str(text or ""))
    if not m or not (m.group(1) or m.group(2)):
        return None
    n = lambda g: float((g or "0").replace(",", ""))
    return n(m.group(1)) * 10000 + n(m.group(2))


def stock_page(code: str, fx: float | None, today, extra: dict | None = None, fx_as_of: str | None = None) -> dict:
    """국내 종목 하나를 외국인 눈으로: 원화·달러 가격과 시총, PER·PBR·배당, 외국인 보유·한도·20거래일 수급,
    (extra로 받는) 최근 공시·실적일. 바깥 호출은 종목마다 캐시해 사용자가 많이 열어도 네이버에 덜 묻는다."""
    def get():
        q = WL.quote(code)
        if q.get("error") or q.get("price") is None:
            raise LookupError(q.get("error") or "no price")
        integ = _PAGE.get(f"info:{code}", INFO_TTL, lambda: S._json(f"{S.NAVER_M}/api/stock/{code}/integration"))
        info = info_of(integ.get("totalInfos"))
        cap = _eok_of(next((t.get("value") for t in integ.get("totalInfos") or [] if t.get("code") == "marketValue"), None))
        trend = _PAGE.get(f"trend:{code}", TREND_TTL, lambda: _trend(code))
        row = stock_row({"code": code, "name": q["name"], "cap": cap}, trend, info) or {}
        flows = [{"date": str(r.get("bizdate") or ""), "net": round((_int(r.get("foreignerPureBuyQuant")) or 0) * (S.num(r.get("closePrice")) or 0) / 1e8, 1),
                  "hold": _pct(r.get("foreignerHoldRatio"))} for r in reversed(trend[:20])]
        adr = next((a for a in ADRS if a[2] == code), None)
        return {"code": code, "name": q["name"], "name_en": q.get("name_en"), "market": q.get("market"),
                "ticker": f"{code}.{'KQ' if q.get('market') == 'KOSDAQ' else 'KS'}",
                "price": q["price"], "change_pct": q.get("change_pct"), "as_of": q.get("as_of"), "status": q.get("status"),
                "spark": q.get("spark"), "naver": q.get("url"),
                "cap": cap, **{k: info.get(k) for k in ("per", "cns_per", "pbr", "div", "dps", "high52", "low52")},
                "hold": row.get("hold"), "hold_chg20": row.get("hold_chg20"), "limit_rate": row.get("limit_rate"),
                "net": row.get("net"), "net5": row.get("net5"), "flows": flows,
                "adr": {"ticker": adr[1], "code": adr[0]} if adr else None}
    page = dict(_PAGE.get(f"page:{code}", PAGE_TTL, get))
    if fx:  # 달러로: 가격·시총(억 원 → 달러). 화면·Ask AI가 같은 환율과 그 기준 시각을 쓰게 함께 준다
        page["fx"] = fx
        page["fx_as_of"] = fx_as_of
        page["price_usd"] = round(page["price"] / fx, 2)
        page["cap_usd_bn"] = round(page["cap"] * 1e8 / fx / 1e9, 1) if page.get("cap") else None
    return {**page, **(extra or {})}


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "date": _DATA.get("date"), "count": len(_DATA.get("rows") or []), "errors": errors()}
