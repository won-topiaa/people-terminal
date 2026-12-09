"""예측시장: 다음 FOMC 금리 결정과 다음 미국 소비자물가(전년 대비) — Kalshi 공개 시세(키 없음).

- FOMC(KXFEDDECISION): 한 회의의 '변동 폭' 다섯 갈래(25bp 넘게 인상·25bp 인상·동결·25bp 인하·25bp 넘게 인하)는
  서로 배타적이다. 갈래마다 매수·매도 호가의 가운데를 시장이 매긴 확률로 본다(합이 정확히 100%는 아닐 수 있다).
- CPI(KXCPIYOY): 'X%보다 높다' 문턱이 겹쳐 있다. 문턱 값끼리 더하면 안 된다.
  발표값은 소수 한 자리라 'X% 초과' = 'X+0.1% 이상'. 이웃 문턱의 차이로 칸(예: 3.7%)마다 확률을 구한다.
- 호가가 벌어졌거나(10센트 넘게) 비어 있으면 '거래 부족'으로 둔다(prob None).
- 24시간 변화는 Kalshi가 주는 하루 전 호가(previous_yes_bid/ask)의 가운데와 비교한다.
시장이 매긴 값일 뿐 연준·노동통계국 전망이 아니다. 화면에 출처(Kalshi)와 받은 시각을 같이 적는다.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import sources as S

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
SITE = "https://kalshi.com/markets/"
MAX_SPREAD = 0.10
MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
FOMC_ORDER = [("H26", "25bp 넘게 인상", "Hike >25bp"), ("H25", "25bp 인상", "Hike 25bp"), ("H0", "동결", "Hold"),
              ("C25", "25bp 인하", "Cut 25bp"), ("C26", "25bp 넘게 인하", "Cut >25bp")]


def _f(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _mid(bid, ask) -> float | None:
    b, a = _f(bid), _f(ask)
    if b is None or a is None or a <= 0 or a - b > MAX_SPREAD + 1e-9:
        return None
    return (b + a) / 2


def quote(m: dict) -> dict:
    """한 계약 → 확률(0~1, 거래 부족이면 None)과 24시간 변화(%p)."""
    p = _mid(m.get("yes_bid_dollars"), m.get("yes_ask_dollars"))
    prev = _mid(m.get("previous_yes_bid_dollars"), m.get("previous_yes_ask_dollars"))
    return {"prob": round(p, 3) if p is not None else None,
            "change": round((p - prev) * 100, 1) if p is not None and prev is not None else None,
            "volume_24h": round(_f(m.get("volume_24h_fp")) or 0)}


def _live(markets: list[dict], now: datetime) -> list[dict]:
    out = []
    for m in markets:
        close = m.get("close_time")
        if m.get("status") in ("active", "open") and close and datetime.fromisoformat(close.replace("Z", "+00:00")) > now:
            out.append(m)
    return out


def _events(series: str) -> list[dict]:
    d = S._json(f"{KALSHI}/events?series_ticker={series}&status=open&limit=4&with_nested_markets=true")
    return d.get("events") or []


def _next(events: list[dict], now: datetime) -> tuple[dict, list[dict]] | None:
    """거래 중인 계약이 남은 가장 이른 이벤트."""
    best = None
    for e in events:
        live = _live(e.get("markets") or [], now)
        if not live:
            continue
        close = min(m["close_time"] for m in live)
        if best is None or close < best[0]:
            best = (close, e, live)
    return (best[1], best[2]) if best else None


def fomc_from(events: list[dict], now: datetime) -> dict | None:
    nx = _next(events, now)
    if not nx:
        return None
    e, live = nx
    by = {m["ticker"].rsplit("-", 1)[-1]: m for m in live}
    outcomes = [{"key": k, "name": ko, "name_en": en, **quote(by[k])} for k, ko, en in FOMC_ORDER if k in by]
    if not outcomes:
        return None
    usable = [o for o in outcomes if o["prob"] is not None]
    top = max(usable, key=lambda o: o["prob"]) if usable else None
    return {"event": e["event_ticker"], "meeting": e.get("strike_date") or min(m["close_time"] for m in live),
            "outcomes": outcomes, "top": top["key"] if top else None,
            "url": SITE + e.get("series_ticker", "KXFEDDECISION").lower(), "source": "Kalshi"}


def cpi_from(events: list[dict], now: datetime) -> dict | None:
    """문턱('X% 초과') 확률 → 칸별 확률과 중앙값. 칸 v의 확률 = P(> v−0.1) − P(> v)."""
    nx = _next(events, now)
    if not nx:
        return None
    e, live = nx
    th = sorted(((s, quote(m)) for m in live if (s := _f(m.get("floor_strike"))) is not None), key=lambda x: x[0])
    th = [(s, q) for s, q in th if q["prob"] is not None]
    if len(th) < 2:
        return None
    # 시장 호가가 조금씩 어긋나도 확률이 문턱을 따라 늘지 않게(누적 분포는 내려가기만 한다)
    probs, run = [], 1.0
    for s, q in th:
        run = min(run, q["prob"])
        probs.append((s, run))
    buckets = []
    for (s0, p0), (s1, p1) in zip(probs, probs[1:]):
        buckets.append({"value": round(s1, 1), "prob": round(max(p0 - p1, 0.0), 3)})
    # 중앙값: P(> s) < 50%가 되는 첫 문턱 s(= 발표값이 s 이하일 확률이 50%를 넘는 가장 작은 값)
    median = next((round(s, 1) for s, p in probs[1:] if p < 0.5), None) if probs[0][1] >= 0.5 else None
    top = sorted(buckets, key=lambda b: -b["prob"])[:3]
    tail = e["event_ticker"].rsplit("-", 1)[-1]  # KXCPIYOY-26NOV → 2026-11
    month = f"20{tail[:2]}-{MONTHS[tail[2:]]:02d}" if tail[2:] in MONTHS and tail[:2].isdigit() else None
    return {"event": e["event_ticker"], "month": month, "close": min(m["close_time"] for m in live),
            "median": median, "buckets": sorted(top, key=lambda b: b["value"]),
            "url": SITE + e.get("series_ticker", "KXCPIYOY").lower(), "source": "Kalshi"}


def fomc(now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    r = fomc_from(_events("KXFEDDECISION"), now)
    return {**r, "as_of": now.isoformat(timespec="seconds")} if r else None


def cpi(now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    r = cpi_from(_events("KXCPIYOY"), now)
    return {**r, "as_of": now.isoformat(timespec="seconds")} if r else None
