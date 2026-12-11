"""관심 종목: 이름 검색과 시세(국내 주식·ETF, 미국 주식).

종목 목록은 사용자 브라우저(localStorage)에만 둔다. 서버는 검색어와 종목 코드를 받아 네이버 증권에 대신 물어볼 뿐이다.
- 국내: 6자리 코드(005930, 0162Z0) → m.stock.naver.com/api/stock/{code}/basic
- 미국: 로이터 코드(NVDA.O, TSLA.O, BRK_b.N) → api.stock.naver.com/stock/{code}/basic
"""
from __future__ import annotations

import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from . import names as N
from . import research as RS
from . import sources as S

MAX = 10  # 화면의 관심 최대 개수(web/app.js WMAX)와 같게. 모두 종목이어도 시세를 다 준다
KR_CODE = re.compile(r"^[0-9][0-9A-Z]{5}$")
# Naver returns bare Reuters codes for NYSE listings (JPM, BRK_b).
US_CODE = re.compile(r"^[A-Z][A-Za-z0-9_\-]{0,9}(?:\.[A-Z]{1,2})?$")
QUOTE_TTL = 30
_Q = S.TTLCache(500)  # 사용자가 보낸 코드로 끝없이 커지지 않게 개수 제한


def nation(code: str) -> str | None:
    if KR_CODE.fullmatch(code):
        return "KOR"
    if US_CODE.fullmatch(code):
        return "USA"
    return None


def search(q: str, limit: int = 8, *, country: str | None = None) -> list[dict]:
    q = q.strip()[:30]
    if not q:
        return []
    d = S._json("https://ac.stock.naver.com/ac?q=" + urllib.parse.quote(q) + "&target=stock,etf"
                + (f"&nationCode={country}" if country else ""))
    out = []
    for it in d.get("items", []):
        code = it.get("code") if it.get("nationCode") == "KOR" else it.get("reutersCode")
        if (it.get("nationCode") not in ("KOR", "USA") or (country and it.get("nationCode") != country)
                or not code or not nation(code)):
            continue
        name_en = N.en(it.get("name")) or (it.get("code") if it["nationCode"] == "USA" else None)
        out.append({"code": code, "name": it.get("name"), "name_en": name_en, "market": (it.get("typeName") if it["nationCode"] == "KOR" else it.get("typeCode")) or "",
                    "nation": it["nationCode"]})
        if len(out) >= limit:
            break
    # Naver autocomplete doesn't index English names for many Korean listings.
    if country != "USA" and len(out) < limit and re.search(r"[A-Za-z]{2}", q):
        needle = "".join(q.casefold().split())
        seen = {s["code"] for s in out}
        for row in (RS.snapshot("companies") or {}).get("rows", []):
            name_en = N.en(row["name"])
            if row["code"] not in seen and name_en and needle in "".join(name_en.casefold().split()):
                out.append({"code": row["code"], "name": row["name"], "name_en": name_en,
                            "market": row["market"], "nation": "KOR"})
                if len(out) >= limit:
                    break
    return out


def _kr(code: str) -> dict:
    b = S._json(f"{S.NAVER_M}/api/stock/{code}/basic")
    today = S.now_kst().date()
    h = S._history(f"{S.NAVER_API}/chart/domestic/item/{code}/day?startDateTime="
                   f"{(today - timedelta(days=45)).strftime('%Y%m%d')}&endDateTime={today.strftime('%Y%m%d')}")
    price = S.num(b.get("closePrice"))
    return {"code": code, "nation": "KOR", "name": b.get("stockName"), "name_en": N.en(b.get("stockName")), "price": price,
            "market": b.get("stockExchangeName"),
            "as_of": b.get("localTradedAt"),
            "price_text": f"{price:,.0f}원" if price is not None else "-",
            "change_pct": S.num(b.get("fluctuationsRatio")), "status": b.get("marketStatus"),
            "spark": [float(x["closePrice"]) for x in h if x.get("closePrice")][-30:],
            "url": f"https://m.stock.naver.com/domestic/stock/{code}/total"}


def _us(code: str) -> dict:
    b = S._json(f"{S.NAVER_API}/stock/{code}/basic")
    today = S.now_kst().date()
    h = S._history(f"{S.NAVER_API}/chart/foreign/item/{code}/day?startDateTime="
                   f"{(today - timedelta(days=45)).strftime('%Y%m%d')}&endDateTime={today.strftime('%Y%m%d')}")
    price = S.num(b.get("closePrice"))
    change = S.num(b.get("fluctuationsRatio"))
    if b.get("marketStatus") == "PREOPEN" and not change:
        change = S._us_last_change(code)  # 개장 전엔 0으로 비어 있어 직전 거래일 등락을 쓴다
    name_en = N.us_name(b.get("stockNameEng"), code.split(".")[0])
    return {"code": code, "nation": "USA", "name": b.get("stockName"), "name_en": name_en, "price": price,
            "as_of": b.get("localTradedAt"),
            "price_text": f"${price:,.2f}" if price is not None else "-",
            "change_pct": change, "status": b.get("marketStatus"),
            "spark": [float(x["closePrice"]) for x in h if x.get("closePrice")][-30:],
            "url": f"https://m.stock.naver.com/worldstock/stock/{code}/total"}


def quote(code: str) -> dict:
    def get():
        try:
            return _kr(code) if nation(code) == "KOR" else _us(code)
        except Exception as e:
            return {"code": code, "error": type(e).__name__}
    return _Q.get(code, QUOTE_TTL, get)


def quotes(codes: list[str]) -> list[dict]:
    codes = [c for c in dict.fromkeys(codes) if nation(c)][:MAX]
    if not codes:
        return []
    with ThreadPoolExecutor(max_workers=MAX) as ex:
        return list(ex.map(quote, codes))
