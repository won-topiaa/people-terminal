"""반도체 공포탐욕지수 v2 (0 극단적 공포 ~ 100 극단적 탐욕).

미국 반도체(필라델피아 반도체지수 SOX)와 국내 반도체(KODEX 반도체 091160) 점수의 평균.
재료를 묶음으로 나눠 묶음 점수의 평균을 낸다(가격 재료가 많아도 한쪽으로 쏠리지 않게).

  묶음      재료                                                       방향
  추세      모멘텀(종가/125일 평균−1) · 1년 고점 대비 · RSI(14)            높을수록 탐욕
  변동성    20일 변동성 · VIX(50일 평균 대비, 미국만)                       낮을수록 탐욕
  종목 폭   50일선 위 종목 비율 · 52주 신고가 근처 − 신저가 근처 종목        넓을수록 탐욕
  자금 흐름  대표지수 대비 상대 강도(60일) · 오른 날 거래대금 비중(20일)      높을수록 탐욕
            · 삼성전자·SK하이닉스 외국인 보유율 20일 변화(국내만)
  업황      반도체 수출금액지수 1년 전 대비(국내만, 한국은행 ECOS, 매달)      높을수록 탐욕

묶음 무게는 모두 1, 업황만 0.5(공포탐욕지수는 심리 지수라 업황은 받침 정도로. research/semi_eval.py 참고).
점수: 종목 폭 두 재료와 RSI는 원래 0~100이라 그대로, 나머지는 지난 3년(756거래일, 수출은 60개월) 안의
백분위. 종목: 미국 18개(SOX 대형주, TSMC는 네이버에 없어 뺌), 국내 16개(반도체 대표·장비·소재).
자료: 네이버 증권 일별 차트(2019년부터), ECOS. 매수·매도 신호가 아니라 지금 분위기를 숫자로 옮긴 것이다.
"""
from __future__ import annotations

import math
import os
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from . import sources as S

START = "20190101"
WINDOW = 756
MIN_WINDOW = 252
SPARK = 60
TTL_FAST = 10 * 60     # 지수·ETF(장중 값이 바뀜)
TTL_SLOW = 6 * 3600    # 종목 묶음·수출

CHART_D = "https://api.stock.naver.com/chart/domestic/item/{}/day"
CHART_F = "https://api.stock.naver.com/chart/foreign/item/{}/day"
CHART_FI = "https://api.stock.naver.com/chart/foreign/index/{}/day"

US = {"key": "US", "name": "미국 · 필라델피아 반도체", "url": "https://m.stock.naver.com/worldstock/index/.SOX",
      "chart": CHART_FI.format(".SOX"), "bench": CHART_FI.format(".INX"), "bench_name": "S&P 500"}
KR = {"key": "KR", "name": "국내 · KODEX 반도체", "url": "https://m.stock.naver.com/domestic/stock/091160/total",
      "chart": CHART_D.format("091160"), "bench": CHART_D.format("069500"), "bench_name": "코스피 200"}
VIX = CHART_FI.format(".VIX")
US_STOCKS = ["NVDA.O", "AVGO.O", "AMD.O", "ASML.O", "QCOM.O", "TXN.O", "MU.O", "AMAT.O", "LRCX.O", "KLAC.O",
             "ADI.O", "MRVL.O", "INTC.O", "NXPI.O", "MCHP.O", "ON.O", "MPWR.O", "ARM.O"]
KR_STOCKS = ["005930", "000660", "042700", "000990", "058470", "095340", "240810", "039030", "036930",
             "403870", "357780", "005290", "031980", "067310", "140860", "089030"]
KR_FOREIGN = ["005930", "000660"]
KOSDAQ = {"058470", "095340", "240810", "039030", "036930", "403870", "357780", "005290", "031980", "067310",
          "140860", "089030"}  # KR_STOCKS 중 코스닥(야후 기호 .KQ). 나머지·ETF는 코스피(.KS)
EXPORT = ("403Y001", "3091AA")  # 수출금액지수(반도체), 월

_CACHE = S.TTLCache(500)


def _cached(key: str, ttl: float, fn):
    return _CACHE.get(key, ttl, fn)


# 네이버 차트가 막히면 같은 종목·지수의 야후 일봉(START부터). 네이버 기호 → 야후 기호.
# 국내 종목은 야후가 KRX 종가, 네이버가 넥스트레이드를 합친 통합 종가라 1% 안팎 다를 수 있다(둘 다 실제 종가)
_YAHOO_INDEX = {".SOX": "^SOX", ".INX": "^GSPC", ".VIX": "^VIX"}


def _yahoo_symbols(url: str) -> list[str]:
    code = url.rstrip("/").split("/")[-2]
    if "/foreign/index/" in url:
        return [_YAHOO_INDEX[code]] if code in _YAHOO_INDEX else []
    if "/foreign/item/" in url:
        return [code.split(".")[0]]  # NVDA.O → NVDA
    # 시장을 틀리면 야후가 옛 상장 기록 같은 엉뚱한 값을 준다(2026-12-21 확인) → 시장을 정해 둔다
    return [f"{code}.KQ" if code in KOSDAQ else f"{code}.KS"]


def _yahoo_chart(url: str, today: date) -> list[dict]:
    last: Exception = LookupError("야후 기호 없음")
    for sym in _yahoo_symbols(url):
        try:
            r = S._S.get(f"{S.YAHOO_CHART}/{quote(sym)}", params={"period1": int(datetime.strptime(START, "%Y%m%d").timestamp()),
                         "period2": int(time.time()), "interval": "1d"}, headers={"User-Agent": S.FRED_UA}, timeout=20)
            r.raise_for_status()
            res = (r.json()["chart"]["result"] or [None])[0]
            tz = timezone(timedelta(seconds=int((res.get("meta") or {}).get("gmtoffset") or 0)))
            closes = res["indicators"]["quote"][0]["close"]
            rows = [{"localDate": datetime.fromtimestamp(t, tz).strftime("%Y%m%d"), "closePrice": round(c, 4)}
                    for t, c in zip(res.get("timestamp") or [], closes) if c is not None]
            if len(rows) > 20:
                return rows
            last = ValueError(f"야후 {sym} 값 부족")
        except Exception as e:
            last = e
    raise last


def _chart(url: str, today: date, ttl: float = TTL_FAST) -> list[dict]:
    """일봉 종가: 네이버 차트 → 야후 일봉(같은 종목·지수)."""
    def naver():
        rows = S._json(f"{url}?startDateTime={START}&endDateTime={today.strftime('%Y%m%d')}")
        return [r for r in rows if r.get("closePrice")]
    return _cached(url, ttl, lambda: S.via(f"반도체 차트 {url.split('/')[-2]}", [("naver", naver), ("yahoo", lambda: _yahoo_chart(url, today))]))


# ---------------------------------------------------------------- 지표 (순수 함수)

def pct_rank(window: list[float], x: float) -> float:
    below = sum(1 for v in window if v < x)
    same = sum(1 for v in window if v == x)
    return 100 * (below + 0.5 * same) / len(window)


def rsi(closes: list[float], n: int = 14) -> list[float | None]:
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


def sma(xs: list[float], n: int) -> list[float | None]:
    out, s = [None] * len(xs), 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def rolling_ext(xs: list[float], n: int, high: bool) -> list[float | None]:
    """n일 최고(high) 또는 최저. 단조 덱으로 O(len)."""
    out, dq = [None] * len(xs), deque()
    for i, x in enumerate(xs):
        while dq and ((xs[dq[-1]] <= x) if high else (xs[dq[-1]] >= x)):
            dq.pop()
        dq.append(i)
        if dq[0] <= i - n:
            dq.popleft()
        if i >= n - 1:
            out[i] = xs[dq[0]]
    return out


def realized_vol(closes: list[float], n: int = 20) -> list[float | None]:
    out = [None] * len(closes)
    rets = [None] + [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    for i in range(n, len(closes)):
        w = rets[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = math.sqrt(sum((r - m) ** 2 for r in w) / (n - 1)) * math.sqrt(252)
    return out


def pct_series(raw: list[float | None], invert: bool = False, window: int = WINDOW,
               min_window: int = MIN_WINDOW) -> list[float | None]:
    """날마다 지난 window 기간 안의 백분위(invert면 100 − 백분위)."""
    out: list[float | None] = [None] * len(raw)
    for i, x in enumerate(raw):
        if x is None:
            continue
        win = [v for v in raw[max(0, i - window + 1):i + 1] if v is not None]
        if len(win) >= min_window:
            p = pct_rank(win, x)
            out[i] = 100 - p if invert else p
    return out


def align(dates: list[str], by_date: dict[str, float]) -> list[float | None]:
    """dates마다 그날 또는 그 전 가장 최근 값(휴장일 차이 메우기)."""
    out, last, keys, j = [], None, sorted(by_date), 0
    for d in dates:
        while j < len(keys) and keys[j] <= d:
            last = by_date[keys[j]]
            j += 1
        out.append(last)
    return out


def breadth(dates: list[str], stocks: list[list[dict]]) -> dict[str, list[float | None]]:
    """종목 묶음의 날짜별 50일선 위 비율, 신고가−신저가 강도, 20일 오른 날 거래대금 비중."""
    above, hi_cnt, lo_cnt, n50, n252 = ({d: 0 for d in dates} for _ in range(5))
    upv, totv = {d: 0.0 for d in dates}, {d: 0.0 for d in dates}
    want = set(dates)
    for rows in stocks:
        ds = [r["localDate"] for r in rows]
        c = [float(r["closePrice"]) for r in rows]
        v = [float(r.get("accumulatedTradingVolume") or 0) for r in rows]
        m50, hi, lo = sma(c, 50), rolling_ext(c, 252, True), rolling_ext(c, 252, False)
        for i, d in enumerate(ds):
            if d not in want:
                continue
            if m50[i] is not None:
                n50[d] += 1
                above[d] += c[i] > m50[i]
            if hi[i] is not None:
                n252[d] += 1
                hi_cnt[d] += c[i] >= 0.95 * hi[i]
                lo_cnt[d] += c[i] <= 1.05 * lo[i]
            if i:
                val = c[i] * v[i]
                totv[d] += val
                if c[i] > c[i - 1]:
                    upv[d] += val
    b = [100 * above[d] / n50[d] if n50[d] >= 5 else None for d in dates]
    s = [50 + 50 * (hi_cnt[d] - lo_cnt[d]) / n252[d] if n252[d] >= 5 else None for d in dates]
    ratio = []
    for i in range(len(dates)):
        if i < 19:
            ratio.append(None)
            continue
        tot = sum(totv[d] for d in dates[i - 19:i + 1])
        ratio.append(sum(upv[d] for d in dates[i - 19:i + 1]) / tot if tot else None)
    return {"breadth": b, "strength": s, "upratio": ratio}


def mean(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


# ---------------------------------------------------------------- 시장 하나

GROUPS = {  # 묶음 → 재료(이름, 원값 글자 만드는 법은 아래)
    "trend": ("추세", ["mom", "dd", "rsi"]),
    "vol": ("변동성", ["rv", "vix"]),
    "breadth": ("종목 폭", ["breadth", "strength"]),
    "flow": ("자금 흐름", ["rs", "upratio", "foreign"]),
    "cycle": ("업황", ["export"]),
}
GROUP_WEIGHT = {"cycle": 0.5}  # 나머지 묶음은 1

LABEL = {"mom": "125일 평균 대비", "dd": "1년 고점 대비", "rsi": "RSI(14일)", "rv": "20일 변동성(낮을수록 탐욕)",
         "vix": "VIX(50일 평균 대비, 낮을수록 탐욕)", "breadth": "50일선 위 종목 비율",
         "strength": "52주 신고가 근처 − 신저가 근처", "rs": "상대 강도(60일)", "upratio": "오른 날 거래대금 비중(20일)",
         "foreign": "외국인 보유율 20일 변화", "export": "반도체 수출 1년 전 대비"}


def market(meta: dict, rows: list[dict], bench: list[dict], stocks: list[list[dict]],
           extra_raw: dict[str, list] | None = None, extra_scores: dict[str, list] | None = None) -> dict:
    """한 시장의 날짜별 재료 원값·점수와 묶음 점수."""
    dates = [r["localDate"] for r in rows]
    c = [float(r["closePrice"]) for r in rows]
    m125, hi = sma(c, 125), rolling_ext(c, 252, True)
    raw = {
        "mom": [None if m is None else x / m - 1 for x, m in zip(c, m125)],
        "dd": [None if h is None else x / h - 1 for x, h in zip(c, hi)],
        "rsi": rsi(c),
        "rv": realized_vol(c),
    }
    bc = align(dates, {r["localDate"]: float(r["closePrice"]) for r in bench})
    ratio = [None if b is None else x / b for x, b in zip(c, bc)]
    raw["rs"] = [None if i < 60 or ratio[i] is None or ratio[i - 60] is None else ratio[i] / ratio[i - 60] - 1
                 for i in range(len(c))]
    br = breadth(dates, stocks)
    raw.update(br)
    raw.update(extra_raw or {})
    score = {
        "mom": pct_series(raw["mom"]), "dd": pct_series(raw["dd"]), "rsi": raw["rsi"],
        "rv": pct_series(raw["rv"], invert=True), "rs": pct_series(raw["rs"]),
        "breadth": raw["breadth"], "strength": raw["strength"], "upratio": pct_series(raw["upratio"]),
    }
    score.update(extra_scores or {})
    groups = {}
    for g, (_, keys) in GROUPS.items():
        ks = [k for k in keys if k in score]
        if ks:
            groups[g] = [mean([score[k][i] for k in ks]) if all(score[k][i] is not None for k in ks) else None
                         for i in range(len(dates))]
    w = {g: GROUP_WEIGHT.get(g, 1.0) for g in groups}
    total = [sum(groups[g][i] * w[g] for g in groups) / sum(w.values()) if all(groups[g][i] is not None for g in groups)
             else None for i in range(len(dates))]
    return {"meta": meta, "dates": dates, "raw": raw, "score": score, "groups": groups, "total": total}


# ---------------------------------------------------------------- 업황: 반도체 수출

def exports(today: date) -> dict[str, float]:
    """월 → 수출금액지수(반도체) 1년 전 대비 %. 키가 없으면 빈 값."""
    key = os.environ.get("ECOS_KEY")
    if not key:
        return {}

    def get():
        stat, item = EXPORT
        d = S._json(f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/1000/{stat}/M/201301/"
                    f"{today.strftime('%Y%m')}/{item}")
        rows = (d.get("StatisticSearch") or {}).get("row") or []
        by = {r["TIME"]: float(r["DATA_VALUE"]) for r in rows if r.get("DATA_VALUE")}
        return {m: (v / by[f"{int(m[:4]) - 1}{m[4:]}"] - 1) * 100 for m, v in by.items() if f"{int(m[:4]) - 1}{m[4:]}" in by}
    return _cached("export", TTL_SLOW, get)


def export_by_day(dates: list[str], yoy: dict[str, float]) -> tuple[list, list]:
    """날마다 그날 알 수 있던 가장 최근 달의 값(발표를 다음 달 20일로 잡아 미리 보지 않게)과 그 60개월 백분위."""
    months = sorted(yoy)
    pct = {m: pct_rank([yoy[x] for x in months[max(0, i - 59):i + 1]], yoy[m])
           for i, m in enumerate(months) if i >= 23}
    avail = {}
    for m in months:
        y, mo = int(m[:4]), int(m[4:])
        y2, mo2 = (y + 1, 1) if mo == 12 else (y, mo + 1)
        avail[f"{y2}{mo2:02d}20"] = m
    raw, sc, keys, j, cur = [], [], sorted(avail), 0, None
    for d in dates:
        while j < len(keys) and keys[j] <= d:
            cur = avail[keys[j]]
            j += 1
        raw.append(yoy.get(cur) if cur else None)
        sc.append(pct.get(cur) if cur else None)
    return raw, sc


# ---------------------------------------------------------------- 두 시장 + 합계

band = S.band  # 구간은 터미널 전체가 하나를 쓴다


def build(today: date) -> tuple[dict, dict, list[tuple[str, float]]]:
    """(미국, 국내, 합계 시계열). 평가 스크립트도 이걸 쓴다."""
    with ThreadPoolExecutor(max_workers=8) as ex:
        us_st = list(ex.map(lambda c: _chart(CHART_F.format(c), today, TTL_SLOW), US_STOCKS))
        kr_st = list(ex.map(lambda c: _chart(CHART_D.format(c), today, TTL_SLOW), KR_STOCKS))
    us_rows, kr_rows = _chart(US["chart"], today), _chart(KR["chart"], today)

    vix_rows = _chart(VIX, today)
    us_dates = [r["localDate"] for r in us_rows]
    vix = align(us_dates, {r["localDate"]: float(r["closePrice"]) for r in vix_rows})
    vm = sma([v or 0.0 for v in vix], 50)
    vix_raw = [None if v is None or m is None or i < 60 else v / m - 1 for i, (v, m) in enumerate(zip(vix, vm))]
    us = market(US, us_rows, _chart(US["bench"], today), us_st,
                extra_raw={"vix": vix_raw}, extra_scores={"vix": pct_series(vix_raw, invert=True)})

    kr_dates = [r["localDate"] for r in kr_rows]
    fr = []
    for code in KR_FOREIGN:
        rows = kr_st[KR_STOCKS.index(code)]
        rates = align(kr_dates, {r["localDate"]: r.get("foreignRetentionRate") for r in rows if r.get("foreignRetentionRate") is not None})
        fr.append([None if i < 20 or rates[i] is None or rates[i - 20] is None else rates[i] - rates[i - 20] for i in range(len(rates))])
    foreign = [mean([f[i] for f in fr]) if all(f[i] is not None for f in fr) else None for i in range(len(kr_dates))]
    ex_raw, ex_score = export_by_day(kr_dates, exports(today))
    extra_raw, extra_sc = {"foreign": foreign}, {"foreign": pct_series(foreign)}
    if any(v is not None for v in ex_score):
        extra_raw["export"], extra_sc["export"] = ex_raw, ex_score
    kr = market(KR, kr_rows, _chart(KR["bench"], today), kr_st, extra_raw, extra_sc)

    us_by = {d: v for d, v in zip(us["dates"], us["total"]) if v is not None}
    us_al = align(kr["dates"], us_by)
    total = [(d, (k + u) / 2) for d, k, u in zip(kr["dates"], kr["total"], us_al) if k is not None and u is not None]
    return us, kr, total


def _raw_text(k: str, v: float | None) -> str:
    if v is None:
        return "-"
    if k in ("mom", "dd", "rs"):
        return f"{v * 100:+.1f}%"
    if k == "rv":
        return f"{v * 100:.0f}%"
    if k == "vix":
        return f"{v * 100:+.0f}%"
    if k in ("rsi", "breadth"):
        return f"{v:.0f}" + ("%" if k == "breadth" else "")
    if k == "strength":
        return f"{v:.0f}점"
    if k == "upratio":
        return f"{v * 100:.0f}%"
    if k == "foreign":
        return f"{v:+.2f}%p"
    if k == "export":
        return f"{v:+.1f}%"
    return f"{v}"


def _last_valid(xs: list) -> int:
    for i in range(len(xs) - 1, -1, -1):
        if xs[i] is not None:
            return i
    return -1


def _pack(m: dict) -> dict:
    i = _last_valid(m["total"])
    j = _last_valid(m["total"][:i])
    groups = []
    for g, series in m["groups"].items():
        name, keys = GROUPS[g]
        items = [{"key": k, "name": LABEL[k], "value": _raw_text(k, m["raw"][k][i]),
                  "score": None if m["score"][k][i] is None else round(m["score"][k][i])}
                 for k in keys if k in m["score"]]
        groups.append({"key": g, "name": name, "score": round(series[i]), "weight": GROUP_WEIGHT.get(g, 1.0), "items": items})
    now, prev = m["total"][i], m["total"][j] if j >= 0 else None
    meta = m["meta"]
    return {"key": meta["key"], "name": meta["name"], "url": meta["url"], "date": m["dates"][i],
            "score": round(now), "band": band(now), "change": None if prev is None else round(now - prev, 1),
            "groups": groups, "spark": [round(v, 1) for v in [x for x in m["total"] if x is not None][-SPARK:]]}


def semis(today: date, built: tuple | None = None) -> dict:
    us, kr, total = built or build(today)
    now, before = total[-1][1], total[-2][1]
    return {"version": 2, "score": round(now), "band": band(now), "change": round(now - before, 1),
            "spark": [round(v, 1) for _, v in total[-SPARK:]], "as_of": total[-1][0],
            "markets": [_pack(us), _pack(kr)]}


SAVED = S.ROOT / "data" / "semi" / "latest.json"


def load_saved() -> dict | None:
    """매일 기록(terminal/semi_daily.py)한 마지막 값. 실시간 계산이 실패할 때 화면이 대신 쓴다."""
    import json
    try:
        d = json.loads(SAVED.read_text(encoding="utf-8"))
        d.pop("generated_at", None)
        return d
    except (OSError, ValueError):
        return None
