"""반도체 공포탐욕지수 (0 극단적 공포 ~ 100 극단적 탐욕).

미국 반도체(필라델피아 반도체지수 SOX)와 국내 반도체(KODEX 반도체 091160) 점수의 평균이다.
재료마다 지난 3년(756거래일) 안에서 지금 값의 위치(백분위)를 0~100으로 바꿔 평균한다.

  모멘텀      종가 / 125일 평균 − 1                 (높을수록 탐욕, CNN 공포·탐욕 지수와 같은 방식)
  고점 거리   종가 / 252일 최고가 − 1               (고점에 가까울수록 탐욕)
  변동성      20일 하루 수익률 표준편차(연율)         (낮을수록 탐욕)
  RSI        14일 RSI 그대로(0~100)                (단기 과열)
  외국인 수급  삼성전자·SK하이닉스 외국인 보유율 20일 변화 평균 (국내만, 늘수록 탐욕)

자료: 네이버 증권 일별 차트(2019년부터). 매수·매도 신호가 아니라 지금 분위기를 숫자로 옮긴 것이다.
"""
from __future__ import annotations

import math
import time
from datetime import date

from . import sources as S

START = "20190101"
WINDOW = 756          # 백분위를 재는 기간(약 3년)
MIN_WINDOW = 252      # 이보다 짧으면 백분위를 내지 않는다
SPARK = 60
TTL = 10 * 60

US = {"key": "US", "name": "미국 · 필라델피아 반도체", "url": "https://m.stock.naver.com/worldstock/index/.SOX",
      "chart": "https://api.stock.naver.com/chart/foreign/index/.SOX/day"}
KR = {"key": "KR", "name": "국내 · KODEX 반도체", "url": "https://m.stock.naver.com/domestic/stock/091160/total",
      "chart": "https://api.stock.naver.com/chart/domestic/item/091160/day"}
KR_FOREIGN = ["005930", "000660"]  # 삼성전자, SK하이닉스

_CACHE: dict[str, tuple[float, list]] = {}


def _chart(url: str, today: date) -> list[dict]:
    hit = _CACHE.get(url)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    rows = S._json(f"{url}?startDateTime={START}&endDateTime={today.strftime('%Y%m%d')}")
    rows = [r for r in rows if r.get("closePrice")]
    _CACHE[url] = (time.time(), rows)
    return rows


# ---------------------------------------------------------------- 지표 (순수 함수)

def pct_rank(window: list[float], x: float) -> float:
    """window 안에서 x의 위치(0~100). 같은 값은 반만 센다."""
    below = sum(1 for v in window if v < x)
    same = sum(1 for v in window if v == x)
    return 100 * (below + 0.5 * same) / len(window)


def rsi(closes: list[float], n: int = 14) -> list[float | None]:
    """Wilder RSI."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for i in range(n, len(closes)):
        if i > n:
            ag = (ag * (n - 1) + gains[i - 1]) / n
            al = (al * (n - 1) + losses[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def raw_series(closes: list[float]) -> dict[str, list[float | None]]:
    """날짜마다 모멘텀·고점 거리·변동성 원값."""
    n = len(closes)
    mom, dd, vol = [None] * n, [None] * n, [None] * n
    rets = [None] + [math.log(closes[i] / closes[i - 1]) for i in range(1, n)]
    for i in range(n):
        if i >= 124:
            mom[i] = closes[i] / (sum(closes[i - 124:i + 1]) / 125) - 1
        if i >= 251:
            dd[i] = closes[i] / max(closes[i - 251:i + 1]) - 1
        if i >= 20:
            w = rets[i - 19:i + 1]
            m = sum(w) / 20
            vol[i] = math.sqrt(sum((r - m) ** 2 for r in w) / 19) * math.sqrt(252)
    return {"mom": mom, "dd": dd, "vol": vol}


def scored(raw: list[float | None], i: int, invert: bool = False) -> float | None:
    """i번째 날 원값의 지난 WINDOW일 백분위(invert면 100 − 백분위)."""
    if raw[i] is None:
        return None
    win = [v for v in raw[max(0, i - WINDOW + 1):i + 1] if v is not None]
    if len(win) < MIN_WINDOW:
        return None
    p = pct_rank(win, raw[i])
    return 100 - p if invert else p


def foreign_change(rates: list[float | None], days: int = 20) -> list[float | None]:
    return [None if i < days or rates[i] is None or rates[i - days] is None else rates[i] - rates[i - days]
            for i in range(len(rates))]


def market_scores(closes: list[float], extra: dict[str, list[float | None]] | None = None) -> list[dict]:
    """날짜 순서대로 각 날의 재료 점수와 합계. extra = 추가 재료 원값(늘수록 탐욕)."""
    raw = raw_series(closes)
    r = rsi(closes)
    out = []
    for i in range(len(closes)):
        comps = {"mom": scored(raw["mom"], i), "dd": scored(raw["dd"], i),
                 "vol": scored(raw["vol"], i, invert=True), "rsi": r[i]}
        for k, series in (extra or {}).items():
            comps[k] = scored(series, i)
        vals = [v for v in comps.values() if v is not None]
        out.append({"comps": comps, "score": sum(vals) / len(vals) if len(vals) == len(comps) else None})
    return out


# ---------------------------------------------------------------- 화면용 한 묶음

def band(score: float) -> str:
    s = round(score)
    return "극단적 공포" if s < 25 else "공포" if s < 45 else "중립" if s <= 55 else "탐욕" if s <= 75 else "극단적 탐욕"


LABEL = {"mom": "모멘텀(125일 평균 대비)", "dd": "1년 고점 대비", "vol": "변동성(20일, 낮을수록 탐욕)",
         "rsi": "RSI(14일)", "foreign": "외국인 보유율 20일 변화"}


def _pack(meta: dict, dates: list[str], closes: list[float], days: list[dict], raw_text: dict[str, str]) -> dict:
    last, prev = days[-1], days[-2]
    return {
        "key": meta["key"], "name": meta["name"], "url": meta["url"], "date": dates[-1],
        "score": round(last["score"]), "band": band(last["score"]),
        "change": round(last["score"] - prev["score"], 1) if prev["score"] is not None else None,
        "components": [{"key": k, "name": LABEL[k], "value": raw_text.get(k, ""), "score": round(v)}
                       for k, v in last["comps"].items() if v is not None],
        "series": {d: x["score"] for d, x in zip(dates, days) if x["score"] is not None},
    }


def semis(today: date) -> dict:
    us_rows = _chart(US["chart"], today)
    kr_rows = _chart(KR["chart"], today)
    us_dates = [r["localDate"] for r in us_rows]
    us_close = [float(r["closePrice"]) for r in us_rows]
    kr_dates = [r["localDate"] for r in kr_rows]
    kr_close = [float(r["closePrice"]) for r in kr_rows]

    # 외국인 보유율: 두 종목의 날짜별 값을 KODEX 반도체 날짜에 맞춘다
    fr_by = []
    for code in KR_FOREIGN:
        rows = _chart(f"https://api.stock.naver.com/chart/domestic/item/{code}/day", today)
        fr_by.append({r["localDate"]: r.get("foreignRetentionRate") for r in rows})
    chg = [foreign_change([fr.get(d) for d in kr_dates]) for fr in fr_by]
    foreign = [None if any(c[i] is None for c in chg) else sum(c[i] for c in chg) / len(chg) for i in range(len(kr_dates))]

    us_days = market_scores(us_close)
    kr_days = market_scores(kr_close, {"foreign": foreign})

    def text(closes: list[float], extra: float | None = None) -> dict[str, str]:
        raw = raw_series(closes)
        t = {"mom": f"{raw['mom'][-1] * 100:+.1f}%", "dd": f"{raw['dd'][-1] * 100:+.1f}%",
             "vol": f"{raw['vol'][-1] * 100:.0f}%", "rsi": f"{rsi(closes)[-1]:.0f}"}
        if extra is not None:
            t["foreign"] = f"{extra:+.2f}%p"
        return t

    us = _pack(US, us_dates, us_close, us_days, text(us_close))
    kr = _pack(KR, kr_dates, kr_close, kr_days, text(kr_close, foreign[-1]))

    # 합계: 국내 날짜마다 그날까지 나온 가장 최근 미국 점수와 평균
    us_items = sorted(us["series"].items())
    total, j, last_us = [], 0, None
    for d in sorted(kr["series"]):
        while j < len(us_items) and us_items[j][0] <= d:
            last_us = us_items[j][1]
            j += 1
        if last_us is not None:
            total.append((d, (kr["series"][d] + last_us) / 2))
    for m in (us, kr):
        m["spark"] = [round(v, 1) for v in list(m.pop("series").values())[-SPARK:]]
    now, before = total[-1][1], total[-2][1]
    return {"score": round(now), "band": band(now), "change": round(now - before, 1),
            "spark": [round(v, 1) for _, v in total[-SPARK:]], "as_of": total[-1][0],
            "markets": [us, kr]}
