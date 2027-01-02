"""온체인에서 보는 주식: Hyperliquid HIP-3 주식 무기한선물의 가격·미결제약정·펀딩.

키 없이 열리는 Hyperliquid 공개 info API만 쓴다(POST https://api.hyperliquid.xyz/info).
- xyz(trade.xyz)가 한국·미국 주식 무기한선물을 가장 크게 연다. 가격·펀딩은 xyz 기준.
- io(EntropyIO)에 같은 종목이 있으면 미결제약정·거래대금만 더한다.
- 무기한선물은 롱 합계와 숏 합계가 같아 '롱숏 비율'은 만들 수 없다. 쏠림은 펀딩 부호로만 짐작한다.
- 한국 종목 가격은 국내 주가를 달러로 바꾼 값(예: 삼성전자 186,200원 ÷ 1,319.4원 ≈ $141.1)이라
  원·달러 환율을 곱해 국내 종가와 비교한다.
- 코스피200(KR200)은 달러가 아니라 지수 포인트로 거래된다(2026-12-22~30 여섯 거래일의 16시 값이 코스피200 종가와 0.3% 안에서
  같았다). 그래서 환율 없이 지수와 바로 비교한다.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from . import sources as S
from . import watch as WL

INFO = "https://api.hyperliquid.xyz/info"
DEXES = ("xyz", "io")
CTX_TTL = 60
CANDLE_TTL = 15 * 60
# xyz가 평소에 매기는 시간당 기본 펀딩(0.000625%). 이 근처면 어느 쪽으로도 쏠리지 않았다고 본다.
BASE_FUNDING = 0.00000625
NEUTRAL_BAND = 0.000005

KR = [
    ("KR200", "코스피200", "KOSPI 200", None),
    ("SKHX", "SK하이닉스", "SK hynix", "000660"),
    ("SMSN", "삼성전자", "Samsung Electronics", "005930"),
    ("HYUNDAI", "현대차", "Hyundai Motor", "005380"),
    ("EWY", "한국 ETF (EWY)", "Korea ETF (EWY)", None),
]
US = [
    ("SP500", "S&P 500", "S&P 500"),
    ("XYZ100", "나스닥100 추종", "Nasdaq-100 tracker"),
    ("NVDA", "엔비디아", "NVIDIA"),
    ("AAPL", "애플", "Apple"),
    ("MSFT", "마이크로소프트", "Microsoft"),
    ("GOOGL", "알파벳", "Alphabet"),
    ("AMZN", "아마존", "Amazon"),
    ("META", "메타", "Meta"),
    ("TSLA", "테슬라", "Tesla"),
    ("AMD", "AMD", "AMD"),
    ("MU", "마이크론", "Micron"),
    ("TSM", "TSMC", "TSMC"),
]

_C = S.TTLCache(64)


def _post(body: dict):
    r = S._S.post(INFO, json=body, timeout=10)
    r.raise_for_status()
    return r.json()


def _contexts(dex: str) -> dict[str, dict]:
    def get():
        meta, ctxs = _post({"type": "metaAndAssetCtxs", "dex": dex})
        return {u["name"].split(":", 1)[-1]: c for u, c in zip(meta["universe"], ctxs)}
    return _C.get(("ctx", dex), CTX_TTL, get)


def _candles(symbol: str) -> list[float]:
    def get():
        end = int(time.time() * 1000)
        rows = _post({"type": "candleSnapshot", "req": {"coin": f"xyz:{symbol}", "interval": "1h",
                                                         "startTime": end - 48 * 3600 * 1000, "endTime": end}})
        return [float(x["c"]) for x in rows if x.get("c")]
    try:
        return _C.get(("candle", symbol), CANDLE_TTL, get)
    except Exception:
        return _C.peek(("candle", symbol), [])


def _kospi200() -> dict:
    """코스피200 지수의 지금 값(마감 뒤에는 종가). 종목 시세(watch.quote)와 같은 이름으로 준다."""
    try:
        q = _C.get("kospi200", CTX_TTL, lambda: S.kr_index("KPI200", "코스피200"))
    except Exception:
        q = _C.peek("kospi200", {})
    return {"price": q.get("value"), "as_of": q.get("as_of"), "status": q.get("status")}


def bias(funding: float | None) -> str | None:
    if funding is None:
        return None
    if funding > BASE_FUNDING + NEUTRAL_BAND:
        return "long"
    if funding < BASE_FUNDING - NEUTRAL_BAND:
        return "short"
    return "neutral"


def _row(symbol: str, ko: str, en: str, books: dict[str, dict[str, dict]]) -> dict | None:
    main = books.get("xyz", {}).get(symbol)
    price = S.num((main or {}).get("markPx"))
    if not price:
        return None
    prev = S.num(main.get("prevDayPx"))
    funding = S.num(main.get("funding"))
    oi = volume = 0.0
    venues = []
    for dex, book in books.items():
        ctx = book.get(symbol)
        mark = S.num((ctx or {}).get("markPx"))
        size = S.num((ctx or {}).get("openInterest"))
        if not mark or not size:
            continue
        oi += size * mark
        volume += S.num(ctx.get("dayNtlVlm")) or 0
        venues.append(dex)
    return {"symbol": symbol, "name": ko, "name_en": en, "price": price,
            "change_pct": (price / prev - 1) * 100 if prev else None,
            "oi_usd": oi, "volume_usd": volume, "venues": venues,
            "funding_apr": funding * 24 * 365 * 100 if funding is not None else None,
            "bias": bias(funding)}


def view(usdkrw: float | None) -> dict:
    books: dict[str, dict[str, dict]] = {}
    errors = []
    for dex in DEXES:
        try:
            books[dex] = _contexts(dex)
        except Exception as e:
            stale = _C.peek(("ctx", dex))
            if stale:
                books[dex] = stale
            errors.append(f"{dex}: {type(e).__name__}")
    if "xyz" not in books:
        raise RuntimeError("Hyperliquid xyz unavailable")

    korea = [r for s, ko, en, _ in KR if (r := _row(s, ko, en, books))]
    us = [r for s, ko, en in US if (r := _row(s, ko, en, books))]
    codes = {s: code for s, _, _, code in KR if code}
    with ThreadPoolExecutor(max_workers=8) as ex:
        index = ex.submit(_kospi200) if any(r["symbol"] == "KR200" for r in korea) else None
        sparks = dict(zip([r["symbol"] for r in korea + us], ex.map(_candles, [r["symbol"] for r in korea + us])))
        quotes = dict(zip(codes, ex.map(WL.quote, codes.values())))
        if index:
            quotes["KR200"] = index.result()
    for row in korea + us:
        row["spark"] = sparks.get(row["symbol"], [])
    for row in korea:
        q = quotes.get(row["symbol"])
        close = (q or {}).get("price")
        if not close:
            continue
        row.update(krx_close=close, krx_as_of=q.get("as_of"), krx_status=q.get("status"))
        if row["symbol"] not in codes:  # 지수는 포인트끼리
            row["gap_pct"] = (row["price"] / close - 1) * 100
            continue
        row["code"] = codes[row["symbol"]]
        if usdkrw:
            row["krw"] = row["price"] * usdkrw
            row["gap_pct"] = (row["krw"] / close - 1) * 100
    return {"at": S.now_kst().isoformat(timespec="seconds"), "usdkrw": usdkrw, "korea": korea, "us": us,
            "errors": errors, "source": "https://app.hyperliquid.xyz/"}
