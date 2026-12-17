"""상세 시세·밸류에이션을 제공할 미국 종목 — 실적 일정에 등록된 25개."""
from __future__ import annotations

import re

from . import earnings as E
from . import sources as S
from . import watch as WL

_METRICS = {
    "per": "per",
    "pbr": "pbr",
    "eps": "eps",
    "bps": "bps",
    "dividend": "dividend",
    "dividendYieldRatio": "dividend_yield",
    "highPriceOf52Weeks": "high52",
    "lowPriceOf52Weeks": "low52",
    "openPrice": "open",
    "highPrice": "high",
    "lowPrice": "low",
}
_ALIASES = {"GOOGL": ("Google",)}


def _ticker(query: str) -> str | None:
    symbol = re.fullmatch(r"([A-Z]+)(?:\.[A-Z]{1,2})?", query.strip(), re.IGNORECASE)
    if symbol:
        ticker = symbol.group(1).upper()
        if any(ticker == item[0] for item in E.US):
            return ticker
    text = query.casefold()
    compact = re.sub(r"[^a-z0-9가-힣]", "", text)
    for ticker, name, *_ in E.US:
        aliases = (ticker, name, *E.EN[ticker][:1], *_ALIASES.get(ticker, ()))
        for alias in aliases:
            normalized = re.sub(r"[^a-z0-9가-힣]", "", alias.casefold())
            if (compact == normalized or (len(normalized) >= 4 and normalized in compact)
                    or (len(normalized) < 4 and re.search(rf"(?<![a-z0-9]){re.escape(alias.casefold())}(?![a-z0-9])", text))):
                return ticker
    return None


def _reuters_code(ticker: str, matches: list[dict]) -> str | None:
    for result in matches:
        code = result.get("code")
        if (result.get("nation") == "USA" and isinstance(code, str)
                and code.split(".")[0].casefold() == ticker.casefold()):
            return code
    for result in WL.search(ticker, country="USA"):
        code = result.get("code")
        if (result.get("nation") == "USA" and isinstance(code, str)
                and code.split(".")[0].casefold() == ticker.casefold()):
            return code
    return None


def lookup(query: str, matches: list[dict] | None = None) -> dict | None:
    """Return one of the earnings-calendar US stocks, without falling back to arbitrary overseas symbols."""
    ticker = _ticker(query)
    if not ticker:
        return None
    code = _reuters_code(ticker, matches or [])
    if not code:
        raise LookupError("US stock symbol unavailable")

    quote = WL.quote(code)
    if quote.get("error"):
        raise LookupError("US stock quote unavailable")
    quote = {key: value for key, value in quote.items() if key != "spark"}
    basic = S._json(f"{S.NAVER_API}/stock/{code}/basic")
    info = {item.get("code"): item for item in basic.get("stockItemTotalInfos", []) if isinstance(item, dict)}
    details = {}
    for source, target in _METRICS.items():
        item = info.get(source)
        if item and item.get("value") not in (None, "", "N/A"):
            details[target] = item["value"]
            if item.get("keyDesc"):
                details[f"{target}_as_of"] = item["keyDesc"]

    return {
        **quote,
        **details,
        "code": ticker,
        "symbol": code,
        "market": basic.get("stockExchangeName"),
        "currency": (basic.get("currencyType") or {}).get("code", "USD"),
        "delay": basic.get("delayTimeName"),
        "market_cap_usd": info.get("marketValue", {}).get("value"),
        "market_cap_krw": info.get("marketValue", {}).get("valueDesc"),
        "naver": basic.get("endUrl") or f"https://m.stock.naver.com/worldstock/stock/{code}/total",
    }
