"""고전 차트 패턴 탐지기 (규칙 기반).

원본: won-topiaa/ma-radar 의 app/patterns.py (커밋 ce7f8fa). 판정·채점 규칙은 원본 그대로이고,
이 서버(메모리 450MB)에 pandas 를 올리지 않으려고 입력만 바꿨다: DataFrame 대신
{"date","open","high","low","close","volume"} 배열 묶음(bars)을 받고, 원본이 app/analysis.py 에서
가져오던 sma·atr 를 이 파일에 둔다. 판정·점수·요약은 실제 시세 159종목에서 원본과 값 하나까지 같았다.
원본과 다른 곳은 하나: 겹쳐 그릴 150일선을 마지막 봉까지 잇는다(_line_points. 원본은 5봉 간격이라 끝이 모자란다).
원본이 바뀌면 같은 자리만 바꿔 다시 옮기고, tests/test_patterns.py 와 실제 시세 대조로 확인한다.

'학습된 AI 모델'이 아니라 각 패턴의 교과서 정의를 기하학적 규칙으로 옮긴
탐지기다 — 결정적이고, 어떤 근거로 매칭됐는지 수치로 설명할 수 있다.
모든 탐지는 일봉 위에서 동작하며, ATR 적응형 지그재그 피벗(추세 전환점)을
공통 기반으로 쓴다.

지원 패턴:
- head_shoulders / inv_head_shoulders : 헤드 앤 숄더 (천장형/바닥형)
- triangle                            : 삼각수렴 (대칭/상승/하락)
- cup_handle                          : 컵 앤 핸들
- double_top / double_bottom          : 쌍봉 / 쌍바닥
- rectangle                           : 박스권 (수평 두 선)
- wedge                               : 쐐기 (상승/하락 — 두 선이 같은 방향으로 좁아짐)
- stage                               : 와인스타인 4단계 (1 바닥다지기 /
                                        2 상승 / 3 천장다지기 / 4 하락)
- triple_top / triple_bottom           : 삼중천장 / 삼중바닥
- downtrend_break / uptrend_break      : 하락 추세선 돌파 / 상승 추세선 이탈
- flag                                : 깃발형·페넌트형 (크게 오른 뒤 / 크게 내린 뒤)

순위 점수 = '정석 부합도' (0~100)
--------------------------------
매칭된 패턴들의 표시 순서는 문헌 기반 정석 부합도 점수로 정한다. 탐지·탈락
게이트(패턴인가/무효인가)는 이진 판정으로 먼저 돌고, 부합도는 '살아남은'
패턴들만 순위 매긴다 — 부합도가 높다고 무효 패턴이 살아나거나, 낮다고
유효 패턴이 목록에서 빠지는 일은 없다 (게이트와 채점의 엄격한 분리).

채점 방법론 (다기준 퍼지 멤버십):
- 각 품질 차원(거래량 추세·대칭성·돌파 거래량 등)의 측정값을 사다리꼴
  멤버십 함수로 0~1 부분점수화 — 교과서 이상 밴드 안은 1.0, 문헌상 나쁜
  경계에서 0 (Lo·Mamaysky·Wang 2000 의 커널 템플릿 매칭과 같은 발상의
  단순화). 단조-좋음 지표(돌파 거래량 등)는 한쪽 램프만 쓴다.
- 가중치는 각 저자(Bulkowski 2005 성과 통계·O'Neil·Weinstein·Edwards &
  Magee)가 신뢰도와 가장 강하게 연결한 요인일수록 크게 준다.
- 합산은 가중 산술평균(A)과 가중 기하평균(G)의 혼합 sqrt(A*G) — 패턴은
  '전 요건 동시 충족' 게슈탈트라, 치명적 결함 하나가 산술평균에 묻히지
  않게 기하 성분으로 끌어내린다 (다기준 의사결정의 일반화 평균).
- 측정 불가 차원(거래량 데이터 없음 등)은 0 으로 벌점하지 않고 제외 후
  가중치 재정규화 — 데이터 결측이 결함으로 둔갑하지 않게 한다.
- 원측정값은 ATR·자기 패턴 크기·거래량 평균으로 정규화해 종목·변동성
  체제가 달라도 비교 가능(scale-free)하고, 점수는 스캔 배치와 무관하게
  결정적이다 (같은 차트는 언제나 같은 점수).
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from typing import Any

import numpy as np

PATTERN_KEYS = ("head_shoulders", "inv_head_shoulders", "triangle", "cup_handle", "stage2",
                "double_top", "double_bottom", "rectangle", "wedge",
                "triple_top", "triple_bottom", "downtrend_break", "uptrend_break", "flag")

# ---------- 이동평균·ATR (원본 app/analysis.py 의 sma·atr 와 같은 값) ----------

def sma(values: np.ndarray, window: int) -> np.ndarray:
    """단순이동평균 — 누적합으로 창 평균을 낸다. 앞쪽 window-1 칸은 NaN(워밍업).
    유한하지 않은 값이 든 창은 NaN 으로 둔다(원본의 rolling 폴백과 같은 뜻)."""
    values = np.asarray(values, dtype=float)
    n = len(values)
    out = np.full(n, np.nan)
    if window <= 0 or n < window:
        return out
    bad = ~np.isfinite(values)
    c = np.cumsum(np.where(bad, 0.0, values))
    out[window - 1] = c[window - 1] / window
    out[window:] = (c[window:] - c[:-window]) / window
    if bad.any():
        b = np.cumsum(bad)
        hit = np.empty(n - window + 1, dtype=bool)
        hit[0] = b[window - 1] > 0
        hit[1:] = (b[window:] - b[:-window]) > 0
        out[window - 1:][hit] = np.nan
    return out


def atr_fn(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int) -> np.ndarray:
    prev_close = np.concatenate([[np.nan], close[:-1]])
    tr = np.nanmax(
        np.vstack([
            high - low,
            np.abs(high - prev_close),
            np.abs(low - prev_close),
        ]),
        axis=0,
    )
    return sma(tr, period)  # 창 평균 + NaN 워밍업


def _fill_gaps(a: np.ndarray) -> np.ndarray:
    """NaN 을 뒤쪽 첫 유효값으로, 그래도 남으면(끝자리) 앞쪽 마지막 유효값으로 채운다
    (원본의 bfill 뒤 ffill 과 같다). 전부 NaN 이면 그대로."""
    a = np.array(a, dtype=float)
    n = len(a)
    miss = np.isnan(a)
    if n == 0 or not miss.any() or miss.all():
        return a
    idx = np.arange(n)
    nxt = np.minimum.accumulate(np.where(miss, n, idx)[::-1])[::-1]   # 자기 자리 이후 첫 유효 칸
    back = miss & (nxt < n)
    a[back] = a[nxt[back]]
    miss = np.isnan(a)
    if miss.any():
        prv = np.maximum.accumulate(np.where(miss, -1, idx))          # 자기 자리 이전 마지막 유효 칸
        fwd = miss & (prv >= 0)
        a[fwd] = a[prv[fwd]]
    return a


def bars_of(dates, opens, highs, lows, closes, volumes) -> dict:
    """날짜 오름차순 목록 여섯 개 → 탐지기가 받는 봉 묶음(값은 float 배열)."""
    return {"date": list(dates), "open": np.asarray(opens, dtype=float), "high": np.asarray(highs, dtype=float),
            "low": np.asarray(lows, dtype=float), "close": np.asarray(closes, dtype=float),
            "volume": np.asarray(volumes, dtype=float)}


def tail(bars: dict, count: int) -> dict:
    """봉 묶음의 마지막 count 개(번호는 0부터 다시 센다)."""
    return {k: v[-count:] for k, v in bars.items()}


@dataclass
class PatternHit:
    pattern: str
    matched: bool
    score: float = 0.0
    summary: str = ""
    summary_en: str = ""
    detail: dict[str, Any] = field(default_factory=dict)
    # 차트에 그릴 보조선: [{"name", "points": [(bar_idx, price), ...]}]
    overlays: list[dict[str, Any]] = field(default_factory=list)


# ---------- 공통 도구 ----------

def zigzag(close: np.ndarray, thr: np.ndarray) -> list[tuple[int, float, int]]:
    """ATR 적응형 지그재그. 반환: (봉 인덱스, 가격, +1=고점 / -1=저점)."""
    n = len(close)
    if n < 3:
        return []
    pivots: list[tuple[int, float, int]] = []
    direction = 0  # +1 고점 탐색, -1 저점 탐색, 0 미정
    ext_i, ext_p = 0, close[0]
    for i in range(1, n):
        p = close[i]
        t = thr[i] if np.isfinite(thr[i]) else 0.0
        if direction >= 0:
            if p >= ext_p:
                ext_i, ext_p = i, p
            elif ext_p - p >= t and t > 0:
                pivots.append((ext_i, float(ext_p), +1))
                direction, ext_i, ext_p = -1, i, p
        else:
            if p <= ext_p:
                ext_i, ext_p = i, p
            elif p - ext_p >= t and t > 0:
                pivots.append((ext_i, float(ext_p), -1))
                direction, ext_i, ext_p = +1, i, p
    return pivots


def _fit_line(xs: np.ndarray, ys: np.ndarray) -> tuple[float, float, float]:
    """1차 적합. 반환: (기울기, 절편, 평균절대잔차)."""
    slope, intercept = np.polyfit(xs, ys, 1)
    resid = float(np.mean(np.abs(ys - (slope * xs + intercept))))
    return float(slope), float(intercept), resid


def _prep(bars: dict) -> dict[str, Any]:
    close = np.asarray(bars["close"], dtype=float)
    high = np.asarray(bars["high"], dtype=float)
    low = np.asarray(bars["low"], dtype=float)
    volume = np.asarray(bars["volume"], dtype=float) if "volume" in bars else np.zeros(len(close))
    a = atr_fn(high, low, close, 14)
    # 워밍업 NaN 은 앞쪽 유효값으로 채움 (지그재그 문턱용)
    a = _fill_gaps(a)
    thr = np.maximum(2.5 * a, 0.03 * close)
    return {
        "close": close, "high": high, "low": low, "volume": volume, "atr": a,
        "pivots": zigzag(close, thr), "n": len(close),
    }


# ---------- 정석 부합도(0~100) 채점 도구 ----------
# 모듈 docstring 의 방법론 구현: 사다리꼴/램프 멤버십 + 가중 산술·기하 혼합.
# 부분점수 None = '측정 불가'(데이터 결측) — 벌점 없이 제외하고 재정규화한다.

def _trap(x: float, poor_lo: float, ideal_lo: float,
          ideal_hi: float, poor_hi: float) -> float | None:
    """사다리꼴 멤버십: 이상 밴드 [ideal_lo, ideal_hi] 안 1.0, poor 경계 밖 0,
    사이는 선형. 값이 유한하지 않으면 None(측정 불가)."""
    if not np.isfinite(x):
        return None
    if x <= poor_lo or x >= poor_hi:
        return 0.0
    if ideal_lo <= x <= ideal_hi:
        return 1.0
    if x < ideal_lo:
        return float((x - poor_lo) / (ideal_lo - poor_lo))
    return float((poor_hi - x) / (poor_hi - ideal_hi))


def _up(x: float, poor: float, ideal: float) -> float | None:
    """단조-상승 램프 (클수록 좋음: 돌파 거래량 배수 등). poor 이하 0, ideal 이상 1."""
    if not np.isfinite(x):
        return None
    return float(np.clip((x - poor) / (ideal - poor), 0.0, 1.0))


def _down(x: float, ideal: float, poor: float) -> float | None:
    """단조-하락 램프 (작을수록 좋음: 비대칭도·거래량 비율 등). ideal 이하 1, poor 이상 0."""
    if not np.isfinite(x):
        return None
    return float(np.clip((poor - x) / (poor - ideal), 0.0, 1.0))


def _vol_mean(volume: np.ndarray, lo: int, hi: int) -> float:
    """구간 평균 거래량 (NaN 무시). 구간이 비었거나 전부 NaN/0 이면 NaN —
    호출부의 비율 계산이 NaN 이 되어 해당 차원이 자연히 '측정 불가'로 빠진다."""
    seg = volume[max(0, lo):max(0, hi)]
    if seg.size == 0:
        return float("nan")
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        m = float(np.nanmean(seg))
    return m if np.isfinite(m) and m > 0 else float("nan")


def _conformity(dims: list[tuple[str, float, float | None]]) -> tuple[float, dict]:
    """[(차원, 가중치, 부분점수 0~1 | None)] → (정석 부합도 0~100, 세부 내역).

    None(측정 불가) 차원은 제외하고 가중치를 재정규화한다. 합산은 가중
    산술평균(A)·기하평균(G)의 혼합 sqrt(A*G) — 결함 하나가 평균에 묻히지
    않게 하되(기하 성분), 전반적 우수함도 반영한다(산술 성분)."""
    usable = [(name, w, s) for name, w, s in dims if s is not None and w > 0]
    if not usable:
        return 0.0, {}
    total_w = sum(w for _, w, _ in usable)
    arith = sum(w * s for _, w, s in usable) / total_w
    eps = 0.01  # ln(0) 방지 — 진짜 0 결함도 기하 성분을 완전히 죽이지는 않게
    geo = math.exp(sum(w * math.log(max(s, eps)) for _, w, s in usable) / total_w)
    base = math.sqrt(arith * geo)
    detail = {name: round(s, 3) for name, _, s in usable}
    # 측정 가능한 가중치 비중 — 낮으면(데이터 결측 다수) 점수 신뢰도가 낮다는 표시
    detail["_coverage"] = round(total_w / sum(w for _, w, _ in dims), 2) if dims else 0.0
    return round(100.0 * base, 1), detail


# ---------- 헤드 앤 숄더 ----------

def _hs_conformity(ctx: dict, sign: int, window: list, nk_slope: float,
                   break_bar: int | None, recovered_tb: float | None,
                   neck_at, ref: float) -> tuple[float, dict]:
    """헤드 앤 숄더 정석 부합도 — 문헌 기반 품질 차원을 채점한다.

    천장형(sign=+1)과 바닥형(sign=-1)은 가중치가 다르다: 바닥형은 돌파
    거래량이 필수(Edwards & Magee 의 천장/바닥 비대칭 — 바닥은 거래량
    급증 없이 넥라인을 못 넘는다)라 그 비중이 가장 크고, 천장형은 세
    봉우리 거래량 감소·사전 상승 추세의 비중이 크다 (Bulkowski 2005 의
    성과 분해: 거래량 추세·돌파 거래량·넥라인 기울기·throwback)."""
    close, high, low = ctx["close"], ctx["high"], ctx["low"]
    volume, a, n = ctx["volume"], ctx["atr"], ctx["n"]
    (i1, p1, _), (t1i, t1p, _), (hi, hp, _), (t2i, t2p, _), (i3, p3, _) = window
    atr_h = max(float(a[hi]), 1e-9)

    # [사전 추세] 반전 패턴은 반전할 추세가 있어야 한다 (Edwards & Magee).
    # 천장형: 왼어깨까지 30% 이상 상승이 만점 / 바닥형: 20% 이상 하락이 만점.
    lookback = max(63, 3 * (i3 - i1))
    lb0 = max(0, i1 - lookback)
    prior = None
    if i1 - lb0 >= 30:
        if sign > 0:
            swing_low = float(np.min(low[lb0:i1]))
            prior = _up((p1 - swing_low) / swing_low, 0.05, 0.30) \
                if swing_low > 0 else None
        else:
            swing_high = float(np.max(high[lb0:i1]))
            prior = _up((swing_high - p1) / swing_high, 0.03, 0.20) \
                if swing_high > 0 else None

    # [봉우리 거래량 감소] 왼어깨 > 머리 > 오른어깨 — 고전에서 가장 강조되는
    # 거래량 신호 (Bulkowski: 오른어깨가 왼어깨보다 30% 이상 가벼우면 이상적,
    # 오른어깨로 거래량이 '늘면' 0점).
    k = int(np.clip(round(0.075 * (i3 - i1)), 2, 5))
    vol_l = _vol_mean(volume, i1 - k, i1 + k + 1)
    vol_r = _vol_mean(volume, i3 - k, i3 + k + 1)
    vol_trend = (_up((vol_l - vol_r) / vol_l, 0.0, 0.30)
                 if np.isfinite(vol_l) and np.isfinite(vol_r) else None)

    # [돌파 거래량] 완성(넥라인 이탈)된 패턴만 측정 가능. 천장형은 1.5배면
    # 만점(가벼워도 유효 — Bulkowski), 바닥형은 2배 만점에 바닥 특유의
    # 하한(0.1)을 둔다 (저거래 돌파도 자동 실패는 아님 — Bulkowski).
    bo_vol = None
    if break_bar is not None and break_bar >= 20:
        avg_v = _vol_mean(volume, break_bar - 50, break_bar)
        brk_v = _vol_mean(volume, break_bar, break_bar + 2)
        if np.isfinite(avg_v) and np.isfinite(brk_v):
            ratio = brk_v / avg_v
            if sign > 0:
                bo_vol = _up(ratio, 0.8, 1.5)
            else:
                s = _up(ratio, 0.7, 2.0)
                bo_vol = max(0.1, s) if s is not None else None

    # [머리 탈출 랠리 거래량 — 바닥형 전용] 머리로의 하락(음봉) 대비 머리
    # 탈출 랠리(양봉)의 거래량 증가 = 수요 등장의 신호 (Edwards & Magee).
    rally_vol = None
    if sign < 0 and hi - t1i >= 2 and t2i - hi >= 2:
        seg_dn = volume[t1i + 1:hi + 1][close[t1i + 1:hi + 1] < close[t1i:hi]]
        seg_up = volume[hi + 1:t2i + 1][close[hi + 1:t2i + 1] > close[hi:t2i]]
        if seg_dn.size and seg_up.size:
            dn_v = _vol_mean(seg_dn, 0, seg_dn.size)
            up_v = _vol_mean(seg_up, 0, seg_up.size)
            if np.isfinite(dn_v) and np.isfinite(up_v):
                rally_vol = _up(up_v / dn_v, 0.8, 1.5)

    # [어깨 가격 대칭] 탐지 게이트(5% 초과 탈락)의 생존 범위 안을 등급화 —
    # 1.5% 이내면 교과서적 대칭, 게이트 경계(5%)에서 0.
    sym = abs(p1 - p3) / ref
    shoulder_sym = _down(sym, 0.015, 0.05)

    # [머리 돌출] ATR 정규화 — 머리가 어깨보다 1.5 ATR 이상 높아야(낮아야)
    # 만점, 0.3 ATR 이하면 삼중천장과 구분이 안 되는 모호한 머리 (Bulkowski).
    extreme_shoulder = max(p1, p3) if sign > 0 else min(p1, p3)
    head_prom = _up(sign * (hp - extreme_shoulder) / atr_h, 0.3, 1.5)

    # [어깨 시간 대칭] 머리까지의 좌우 소요 봉수 비율 (Bulkowski 식별 지침;
    # Lo·Mamaysky·Wang 2000 도 어깨 시간 대칭을 정의에 포함).
    d_l, d_r = hi - i1, i3 - hi
    time_sym = (_up(min(d_l, d_r) / max(d_l, d_r), 0.33, 0.75)
                if min(d_l, d_r) > 0 else 0.0)

    # [넥라인 기울기] 천장형은 수평~완만한 하향이 유리 (Bulkowski: 하향
    # 넥라인이 더 큰 하락), 바닥형은 거울상(완만한 상향 유리). sign 을 곱해
    # 한 밴드로 판정한다.
    neck = _trap(sign * (nk_slope / atr_h), -0.25, -0.10, 0.02, 0.10)

    # [되돌림 없음] 완성 '이후' 가격이 넥라인 쪽으로 얼마나 회복했나 — 넥라인
    # 0.5 ATR 밖에서 멈추면 만점, 넥라인에 닿으면 0 (Bulkowski: throwback
    # 없는 패턴이 더 멀리 간다). recovered_tb 는 이탈봉 이후만 본 값(넥라인
    # 대비 비율 → ATR 환산). 이탈 당일엔 None = 측정 불가(제외·재정규화).
    throwback = None
    if break_bar is not None and recovered_tb is not None:
        neck_b = abs(float(neck_at(break_bar)))
        atr_b = max(float(a[break_bar]), 1e-9)
        throwback = _down(recovered_tb * neck_b / atr_b, -0.5, 0.0)

    if sign > 0:
        dims = [
            ("prior_trend", 0.85, prior), ("vol_trend", 0.90, vol_trend),
            ("breakout_vol", 0.60, bo_vol), ("shoulder_sym", 0.70, shoulder_sym),
            ("head_prom", 0.65, head_prom), ("time_sym", 0.45, time_sym),
            ("neckline", 0.50, neck), ("no_throwback", 0.55, throwback),
        ]
    else:
        dims = [
            ("prior_trend", 0.75, prior), ("vol_trend", 0.60, vol_trend),
            ("breakout_vol", 1.00, bo_vol), ("rally_vol", 0.60, rally_vol),
            ("shoulder_sym", 0.55, shoulder_sym), ("head_prom", 0.70, head_prom),
            ("time_sym", 0.40, time_sym), ("neckline", 0.45, neck),
            ("no_throwback", 0.50, throwback),
        ]
    return _conformity(dims)


def detect_head_shoulders(ctx: dict, inverse: bool = False) -> PatternHit:
    key = "inv_head_shoulders" if inverse else "head_shoulders"
    close, n = ctx["close"], ctx["n"]
    sign = -1 if inverse else +1
    # 역헤드앤숄더는 저점 3개(-1), 정형은 고점 3개(+1) 가 골격
    want = [sign, -sign, sign, -sign, sign]
    pivots = ctx["pivots"]
    best: PatternHit | None = None
    for i in range(len(pivots) - 4):
        window = pivots[i:i + 5]
        if [k for _, _, k in window] != want:
            continue
        (i1, p1, _), (t1i, t1p, _), (hi, hp, _), (t2i, t2p, _), (i3, p3, _) = window
        if i3 < n - 90:  # 오른어깨가 최근 90봉 안이어야 '지금' 유효
            continue
        # 분모는 넥라인(되돌림 저/고점 평균 = 돌파 기준 가격대). 머리 가격을
        # 쓰면 머리가 깊은 역H&S 에서 밴드가 비정상적으로 좁아져, 정형과
        # 거울상인 역형이 같은 기하인데도 탈락한다 (dist_now 5% 룰과 동일 이유).
        ref = max(abs(t1p + t2p) / 2, 1e-9)
        # 머리가 양쪽 어깨보다 유의미하게 돌출 (3% 이상)
        prom1 = sign * (hp - p1) / ref
        prom3 = sign * (hp - p3) / ref
        if prom1 < 0.03 or prom3 < 0.03:
            continue
        # 어깨 높이 대칭 (넥라인 대비 5% 이내)
        sym = abs(p1 - p3) / ref
        if sym > 0.05:
            continue
        # 넥라인 (두 되돌림점 연결), 과한 기울기 배제
        nk_slope = (t2p - t1p) / max(t2i - t1i, 1)
        if abs(nk_slope) * (n - t1i) / ref > 0.10:
            continue
        neck_now = t1p + nk_slope * (n - 1 - t1i)
        # 탈락 기준 1 (busted 패턴, Bulkowski 2005): 가격이 머리를 넘어 회복하면
        # 패턴 무효 — 천장형은 머리 위 종가, 바닥형은 머리 아래 종가.
        if sign * (hp - close[-1]) <= 0:
            continue
        # 분모는 넥라인(=돌파 기준가) — 5% 룰이 돌파가 기준이기 때문. 머리를
        # 분모로 쓰면 머리가 깊은 역H&S에서 밴드가 비정상적으로 좁아진다.
        dist_now = sign * (close[-1] - neck_now) / max(abs(neck_now), 1e-9)

        # 완성(넥라인 종가 이탈) '시점'을 추적한다. 현재 거리만 보면 이미
        # 완성돼 소진된 패턴이 가격 회복으로 밴드에 재진입해 되살아나는
        # 무기억(memoryless) 함정이 생긴다. 오른어깨 이후 첫 넥라인 종가
        # 이탈 봉 = 완성 시점 (Lo·Mamaysky·Wang 2000 의 completion 정의).
        def _neck_at(j: int) -> float:
            return t1p + nk_slope * (j - t1i)

        break_bar = None
        for j in range(i3 + 1, n):
            if sign * (close[j] - _neck_at(j)) < 0:
                break_bar = j
                break

        recovered_tb: float | None = None
        if break_bar is None:
            # [미완성 = 넥라인 접근 중] 몸통 한복판(넥라인 +6% 초과)이면 아직
            # 이르다 — 넥라인 부근까지 온 형태만 실전 의미가 있음.
            if dist_now > 0.06:
                continue
            state, state_en = _neck_state(None, inverse)
            since = None
        else:
            since = n - 1 - break_bar
            # 탈락 기준 2 (신호 소진): 완성 후 10봉 초과 경과 — 패턴 정보력은
            # 완성 직후에 집중되고(Lo·Mamaysky·Wang 2000), 되돌림(throwback)도
            # 평균 ~10일 안에 넥라인으로 돌아온다 (Bulkowski 2005).
            if since > 10:
                continue
            # 탈락 기준 3 (실패 돌파): 완성 후 종가가 넥라인 반대편(몸통 쪽)으로
            # 2% 넘게 회복 — 정상 되돌림은 넥라인 '부근까지'다 (Bulkowski 2005).
            recovered = max(
                sign * (close[j] - _neck_at(j)) / max(abs(_neck_at(j)), 1e-9)
                for j in range(break_bar, n)
            )
            if recovered > 0.02:
                continue
            # 탈락 기준 4 (5% 룰): 돌파 방향으로 5% 넘게 이미 진행 — 진입 늦음.
            if dist_now < -0.05:
                continue
            state, state_en = _neck_state(since, inverse)
            # 채점용 되돌림은 이탈봉 '이후'만 본다 — 게이트용 recovered 는
            # 이탈봉 자체를 포함해, 되돌림 없이 쭉 멀어진 정석 패턴도 이탈봉의
            # 종가 마진에 영원히 고정된 값(0점대 중반)을 받는 왜곡이 있었다.
            # 이탈 당일(관찰 봉 없음)은 측정 불가 → None (채점 제외·재정규화).
            if break_bar < n - 1:
                recovered_tb = max(
                    sign * (close[j] - _neck_at(j)) / max(abs(_neck_at(j)), 1e-9)
                    for j in range(break_bar + 1, n)
                )

        # 정석 부합도 (0~100) — 게이트를 통과한 후보만 채점해 순위를 정한다
        score, conf = _hs_conformity(ctx, sign, window, nk_slope,
                                     break_bar, recovered_tb, _neck_at, ref)
        # '천장·바닥 머리'는 고점·저점이 끝났다는 앞날로 읽히고, '어깨 대칭 N점'은 이 화면에서
        # 유일한 점수라 평가 점수로 읽힌다(점검 반영) — 가격만 쓴다
        summary = (f"머리 {_px(hp)} · 두 어깨 {_px(p1)} · {_px(p3)} · 넥라인 {_px(neck_now)} · {state}")
        summary_en = (f"Head {_px(hp)} · shoulders {_px(p1)} · {_px(p3)} · neckline {_px(neck_now)} "
                      f"· {state_en}")
        hit = PatternHit(
            pattern=key, matched=True, score=score,
            summary=summary, summary_en=summary_en,
            detail={"head": hp, "shoulders": [p1, p3], "neckline": neck_now,
                    "peak_idx": [i1, hi, i3], "state": state, "since": since, "conformity": conf},
            overlays=[
                {"name": "넥라인", "points": [(t1i, t1p), (n - 1, neck_now)]},
                {"name": "골격", "points": [(i1, p1), (t1i, t1p), (hi, hp),
                                            (t2i, t2p), (i3, p3)]},
            ],
        )
        if best is None or hit.score > best.score:
            best = hit
    return best or PatternHit(pattern=key, matched=False)


# ---------- 삼각수렴 ----------

def detect_triangle(ctx: dict) -> PatternHit:
    close, n = ctx["close"], ctx["n"]
    win_start = max(0, n - 130)
    pivots = [p for p in ctx["pivots"] if p[0] >= win_start]
    highs = [(i, p) for i, p, k in pivots if k > 0]
    lows = [(i, p) for i, p, k in pivots if k < 0]
    if len(highs) < 2 or len(lows) < 2 or len(highs) + len(lows) < 5:
        return PatternHit(pattern="triangle", matched=False)
    hx = np.array([i for i, _ in highs], float)
    hy = np.array([p for _, p in highs], float)
    lx = np.array([i for i, _ in lows], float)
    ly = np.array([p for _, p in lows], float)
    su, bu, ru = _fit_line(hx, hy)   # 상단 저항선
    sl, bl, rl = _fit_line(lx, ly)   # 하단 지지선
    price = float(np.mean(close[win_start:]))
    atr_mean = float(np.mean(ctx["atr"][win_start:]))
    # 피벗들이 추세선에 잘 붙어야 함
    if ru > 1.6 * atr_mean or rl > 1.6 * atr_mean:
        return PatternHit(pattern="triangle", matched=False)
    x0, x1 = float(min(hx.min(), lx.min())), float(n - 1)
    w0 = (su * x0 + bu) - (sl * x0 + bl)
    w1 = (su * x1 + bu) - (sl * x1 + bl)
    if w0 <= 0 or w1 <= 0:
        return PatternHit(pattern="triangle", matched=False)
    ratio = w1 / w0
    # 0.80 상한: 뚜렷하게 좁아지는 중이어야 함.
    # 0.15 하한 = 탈락 기준 (꼭짓점 소멸): 폭이 처음의 15% 미만(≈꼭짓점까지
    # 85% 이상 진행)인데 돌파가 없으면 예측력이 소멸 — 삼각형 돌파는 평균적으로
    # 꼭짓점까지 약 73~75% 지점에서 발생하고, 꼭짓점에 닿도록 못 뚫으면
    # 실패 경향 (Bulkowski, Encyclopedia of Chart Patterns 2005).
    if not (0.15 <= ratio <= 0.80):
        return PatternHit(pattern="triangle", matched=False)
    # 유형 분류 (기울기를 %/봉으로 정규화)
    nu = su / price * 100
    nl = sl / price * 100
    eps = 0.02
    if nu < -eps and nl > eps:
        kind = "대칭 삼각수렴"
        kind_en = "Symmetrical triangle"
    elif abs(nu) <= eps and nl > eps:
        kind = "상승 삼각형 (수평 저항 + 저점 상승)"
        kind_en = "Ascending triangle (flat resistance + rising lows)"
    elif nu < -eps and abs(nl) <= eps:
        kind = "하락 삼각형 (수평 지지 + 고점 하락)"
        kind_en = "Descending triangle (flat support + falling highs)"
    else:
        return PatternHit(pattern="triangle", matched=False)
    # 탈락 기준 (이탈 = 돌파 완료): 종가가 추세선 밖으로 1 ATR 넘게 나가면
    # 이미 돌파가 일어난 것 — '수렴 중' 후보에서 제외한다. ±1 ATR 여유는
    # 돌파 직전의 노이즈성 삐져나옴(premature breakout, Bulkowski 2005)을 허용.
    up_now, lo_now = su * x1 + bu, sl * x1 + bl
    if not (lo_now - atr_mean <= close[-1] <= up_now + atr_mean):
        return PatternHit(pattern="triangle", matched=False)

    # ── 정석 부합도 채점 ──
    volume = ctx["volume"]
    x0i = int(x0)

    # [추세선 터치 수] 선당 3회 이상이 교과서 최소+이상 (Bulkowski/Edwards &
    # Magee: 각 선에 2회는 최소, 3회 이상이어야 진짜 수렴). 지그재그 피벗은
    # 정의상 고저 교대라 교대성은 자동 충족 — 개수만 등급화한다.
    touches = _up(float(min(len(highs), len(lows))), 1.0, 3.0)

    # [수렴 기간 거래량 감소] 대칭 삼각형의 ~86%에서 관찰되는 하향 거래량
    # (Bulkowski) — 마지막 1/3 평균이 처음 1/3 의 55% 이하면 만점, 늘었으면 0.
    # 회귀 기울기가 양수면(감소 추세가 아님) 30% 감점.
    vol_contract = None
    span = n - x0i
    if span >= 15:
        third = span // 3
        v_first = _vol_mean(volume, x0i, x0i + third)
        v_last = _vol_mean(volume, n - third, n)
        if np.isfinite(v_first) and np.isfinite(v_last):
            vol_contract = _down(v_last / v_first, 0.55, 1.05)
            if vol_contract is not None and vol_contract > 0:
                seg = volume[x0i:n]
                fin = np.isfinite(seg)
                if fin.sum() >= 6 and float(np.polyfit(
                        np.flatnonzero(fin), seg[fin], 1)[0]) >= 0:
                    vol_contract *= 0.7

    # [꼭짓점 진행도] 폭이 선형으로 좁아지므로 진행도 = 1 - 폭비율. 돌파는
    # 평균적으로 꼭짓점까지 60~78% 지점에 몰린다 (Bulkowski ~73%) — 그
    # 밴드가 만점, 게이트 경계(85% = 폭 15%)에서 0.
    progress = _trap(1.0 - ratio, 0.35, 0.60, 0.78, 0.85)

    # [추세선 밀착도] 피벗이 추세선에 얼마나 붙어 있나 (ATR 정규화 평균 잔차).
    # 0.5 ATR 이내면 만점, 게이트 경계(1.6 ATR)에서 0.
    fit = _down(((ru + rl) / 2) / max(atr_mean, 1e-9), 0.5, 1.6)

    # [유형 정합] 대칭: 두 선의 기울기 크기가 비슷(0.70 이상이 만점) /
    # 상승·하락: 수평선이 진짜 수평(가파른 선의 15% 이하면 만점).
    if kind.startswith("대칭"):
        shape = _up(min(abs(nu), abs(nl)) / max(abs(nu), abs(nl), 1e-9), 0.33, 0.70)
    elif kind.startswith("상승"):
        shape = _down(abs(nu) / max(abs(nl), 1e-9), 0.15, 1.0)
    else:
        shape = _down(abs(nl) / max(abs(nu), 1e-9), 0.15, 1.0)

    # [최근 거래량 마름] 꼭짓점 부근의 침묵 — 돌파 직전 거래량 고갈이 고품질
    # 돌파에 선행 (O'Neil·Edwards & Magee). 최근 5봉 / 패턴 전체 평균.
    v_whole = _vol_mean(volume, x0i, n)
    v_tail = _vol_mean(volume, n - 5, n)
    dryup = (_down(v_tail / v_whole, 0.50, 1.10)
             if np.isfinite(v_whole) and np.isfinite(v_tail) else None)

    # [유형 신뢰도 사전값] Bulkowski 성과 통계: 상승 삼각형이 최상(상방 돌파
    # ~63%·이탈 실패율 낮음), 대칭은 양방향, 하락이 최하.
    prior = (1.0 if kind.startswith("상승")
             else 0.85 if kind.startswith("대칭") else 0.78)

    score, conf = _conformity([
        ("touches", 0.90, touches), ("vol_contract", 0.90, vol_contract),
        ("apex_progress", 0.85, progress), ("line_fit", 0.70, fit),
        ("shape", 0.65, shape), ("vol_dryup", 0.55, dryup),
        ("type_prior", 0.30, prior),
    ])
    return PatternHit(
        pattern="triangle", matched=True, score=score,
        # '꼭짓점 접근 중'은 곧 돌파한다는 시점으로 읽힌다(넥라인 '접근 중'을 뺀 것과 같은 이유) — 폭만 쓴다
        summary=f"{kind} · 폭이 처음의 {ratio * 100:.0f}%로 좁아짐",
        summary_en=(f"{kind_en} · range narrowed to {ratio * 100:.0f}% of its start"),
        detail={"ratio": ratio, "kind": kind, "conformity": conf},
        overlays=[
            {"name": "저항선", "points": [(int(x0), su * x0 + bu), (n - 1, up_now)]},
            {"name": "지지선", "points": [(int(x0), sl * x0 + bl), (n - 1, lo_now)]},
        ],
    )


# ---------- 컵 앤 핸들 ----------

def detect_cup_handle(ctx: dict) -> PatternHit:
    close, n = ctx["close"], ctx["n"]
    best: PatternHit | None = None
    rims = [(i, p) for i, p, k in ctx["pivots"] if k > 0 and i < n - 40]
    for li, lp in rims:
        if lp <= 0:
            continue  # 방어: 테두리 가격 0 이면 depth 계산이 0으로 나눠진다
        # 컵의 오른쪽 테두리: '바닥 이후' 왼쪽 테두리의 95% 이상 회복한 첫 지점.
        # 테두리 직후 20봉 뒤 첫 교차만 보면, 완만하게 내려가는 얕은 컵은
        # 하락이 끝나기도 전의 가짜 회복점(아직 95% 위)에 걸려 길이 미달로
        # 영영 탐지되지 않는다 — 바닥(argmin)을 먼저 찾고 그 뒤를 검색한다.
        seg = close[li:]
        if seg.size < 21:
            continue
        bot_rel = int(np.argmin(seg))
        search_from = max(bot_rel, 20)
        rel = np.flatnonzero(seg[search_from:] >= lp * 0.95)
        if rel.size == 0:
            continue
        ri = li + search_from + int(rel[0])
        length = ri - li
        if not (30 <= length <= 220) or n - 1 - ri > 45:
            continue
        cup = close[li:ri + 1]
        bottom = float(cup.min())
        depth = (lp - bottom) / lp
        if not (0.12 <= depth <= 0.50):
            continue
        bpos = int(np.argmin(cup)) / length
        if not (0.25 <= bpos <= 0.75):  # 바닥이 가운데 있어야 U자
            continue
        # 둥근 바닥: 2차 곡선 적합도
        xs = np.linspace(-1, 1, len(cup))
        coef = np.polyfit(xs, cup, 2)
        fit = np.polyval(coef, xs)
        ss_res = float(np.sum((cup - fit) ** 2))
        ss_tot = float(np.sum((cup - cup.mean()) ** 2)) or 1.0
        r2 = 1 - ss_res / ss_tot
        # 위로 볼록(∪)이 아니면 컵이 아니고, 적합도가 노이즈 수준이면 배제.
        if coef[0] <= 0 or r2 < 0.70:
            continue
        # V자 배제: 대칭 V 는 2차 적합도가 0.94 수준까지 올라가 단순 r² 문턱을
        # 넘어버린다. 그래서 같은 바닥을 'V-모델'(꼭짓점 절댓값 선형)로도
        # 맞춰 보고, 포물선이 V 보다 확실히 더 잘 맞을 때만 둥근 컵으로 본다
        # (V 는 V-모델이 r²≈1 로 이기고, 진짜 ∪ 는 포물선이 이긴다).
        vx = xs[int(np.argmin(cup))]
        vfeat = np.abs(xs - vx)
        vA = np.vstack([vfeat, np.ones_like(vfeat)]).T
        (va, vb), *_ = np.linalg.lstsq(vA, cup, rcond=None)
        r2_v = 1 - float(np.sum((cup - (va * vfeat + vb)) ** 2)) / ss_tot
        if r2 <= r2_v:  # V(또는 직선)가 포물선만큼/더 잘 맞으면 둥근 바닥 아님
            continue
        # 핸들: 테두리 회복 후 얕은 되돌림, 현재가는 테두리 부근.
        # 탈락 기준 1 (핸들 붕괴, O'Neil 1988): 핸들 조정이 컵 깊이의 50% 를
        # 넘거나(컵 하반부 침범) 15% 를 넘으면 패턴 무효.
        handle = close[ri:]
        h_low = float(handle.min())
        h_depth = (close[ri] - h_low) / lp
        if h_depth > depth * 0.5 or h_depth > 0.15:
            continue
        # 탈락 기준 2: 테두리 -15% 아래로 무너지면 패턴 실패, 테두리 +5% 를
        # 넘게 이미 상승했으면 추격 구간 (O'Neil 의 매수점 규칙: 피벗 +5% 이내).
        if not (lp * 0.85 <= close[-1] <= lp * 1.05):
            continue
        # ── 정석 부합도 채점 (오닐의 컵앤핸들 규칙 기반) ──
        volume, low = ctx["volume"], ctx["low"]

        # [사전 상승 추세] 지속 패턴의 전제 — 컵 이전 30% 이상 상승이 만점
        # (오닐: 베이스 앞에 유의미한 상승이 있어야 한다), 10% 이하는 0.
        prior = None
        look = int(np.clip(length, 120, 250))
        lb0 = max(0, li - look)
        if li - lb0 >= 20:
            pre_low = float(np.min(low[lb0:li]))
            prior = _up((lp - pre_low) / pre_low, 0.10, 0.30) if pre_low > 0 else None

        # [컵 깊이] 오닐 이상 밴드 12~33% 만점, 게이트 경계(50%)에서 0 —
        # 너무 얕으면 흔들어 털기(shakeout)가 없고, 깊으면 실손상 (Bulkowski).
        dep = _trap(depth, 0.06, 0.12, 0.33, 0.50)

        # [둥근 바닥] 2차 적합도(게이트 0.70 위를 등급화, 0.88 이상 만점) 70% +
        # 바닥이 컵 중앙(40~60%)에 있는지 30% (오닐: U자, V자 아님).
        rd_r2 = _up(r2, 0.70, 0.88)
        rd_pos = _trap(bpos, 0.25, 0.40, 0.60, 0.75)
        roundness = (0.7 * rd_r2 + 0.3 * rd_pos
                     if rd_r2 is not None and rd_pos is not None else None)

        # [컵 기간] 오닐 7~35주(35~175봉)가 핵심 밴드 — 게이트(30~220) 안을 등급화.
        duration = _trap(float(length), 30.0, 35.0, 175.0, 220.0)

        # 테두리 돌파봉을 먼저 찾는다 — 핸들 '품질' 차원(기울기·거래량 마름)은
        # 돌파 '이전'까지만 봐야 한다. 게이트가 돌파 후 +5% 이내 상태를 일부러
        # 남겨두므로, 돌파 급등봉이 핸들 창에 섞이면 돌파 거래량으로 가점하고
        # 같은 봉으로 핸들 마름/하향을 감점하는 자기모순이 생긴다 (교과서적
        # 돌파 완료가 돌파 전 후보보다 낮게 랭크되는 역전).
        after = np.flatnonzero(close[ri:] > lp)
        h_end = ri + int(after[0]) if after.size else n  # 핸들 창의 끝 = 돌파봉 직전

        # [핸들 위치·기울기] 오닐의 최우선 판별: 핸들은 컵 '상단 절반'에서
        # 완만히 '하향'해야 한다 (하단 절반 핸들·상향 쐐기 핸들 = 불량 베이스).
        h_frac = (h_low - bottom) / max(lp - bottom, 1e-9)
        place = _up(h_frac, 0.35, 0.65)
        drift = None
        handle_pre = close[ri:h_end]  # 돌파 이전의 핸들만 (돌파 랠리 제외)
        if handle_pre.size >= 5:
            slope_h = float(np.polyfit(np.arange(handle_pre.size), handle_pre, 1)[0])
            drift_pct = slope_h * (handle_pre.size - 1) / max(float(close[ri]), 1e-9)
            drift = _trap(drift_pct, -0.20, -0.12, -0.005, 0.03)
        hp_dim = (0.6 * place + 0.4 * drift if place is not None and drift is not None
                  else place)

        # [핸들 깊이] 5~15%가 이상적(게이트가 15%에서 자름), 5% 미만은 털기
        # 부족으로 절반부터 시작하는 완만한 감점 (오닐: 핸들 되돌림 ~10-15%).
        hd_dim = 1.0 if h_depth >= 0.05 else 0.5 + (max(h_depth, 0.0) / 0.05) * 0.5

        # [핸들 거래량 마름] 돌파 전 핸들에서 거래량이 컵 평균의 60% 이하로
        # 마르면 만점 — 매도세 소진의 신호 (오닐), 오히려 늘면(1.2배) 0.
        # (창이 비면 _vol_mean 이 NaN → 측정 불가로 자연히 제외된다)
        h_vol = _vol_mean(volume, ri, h_end)
        c_vol = _vol_mean(volume, li, ri)
        hv_dim = (_down(h_vol / c_vol, 0.60, 1.20)
                  if np.isfinite(h_vol) and np.isfinite(c_vol) else None)

        # [돌파 거래량] 테두리(피벗) 상향 돌파가 이미 나왔으면 그 봉의 거래량
        # 급증을 채점 (오닐: 평균의 40% 이상 증가 필수) — 아직 돌파 전이면
        # 측정 불가로 제외 (돌파 전 접근 상태도 유효한 매수 준비 구간).
        bo_dim = None
        if after.size:
            bj = h_end
            if bj >= 20:
                avg_v = _vol_mean(volume, bj - 50, bj)
                with np.errstate(invalid="ignore"), warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    brk_v = float(np.nanmax(volume[bj:bj + 2]))
                if np.isfinite(avg_v) and np.isfinite(brk_v) and brk_v > 0:
                    bo_dim = _up(brk_v / avg_v, 1.0, 1.4)

        score, conf = _conformity([
            ("prior_trend", 0.85, prior), ("cup_depth", 0.80, dep),
            ("roundness", 0.60, roundness), ("duration", 0.40, duration),
            ("handle_place", 0.85, hp_dim), ("handle_depth", 0.70, hd_dim),
            ("handle_vol", 0.65, hv_dim), ("breakout_vol", 0.90, bo_dim),
        ])
        hit = PatternHit(
            pattern="cup_handle", matched=True, score=score,
            summary=(f"컵 깊이 {depth * 100:.0f}% · 둥근바닥 적합도 {r2 * 100:.0f}% · "
                     f"핸들 조정 {h_depth * 100:.1f}% · 테두리 {_px(lp)}"),
            summary_en=(f"Cup depth {depth * 100:.0f}% · roundness fit {r2 * 100:.0f}% · "
                        f"handle pullback {h_depth * 100:.1f}% · rim {_px(lp)}"),
            detail={"rim": lp, "depth": depth, "r2": r2, "handle_depth": h_depth,
                    "conformity": conf},
            overlays=[{"name": "컵 테두리", "points": [(li, lp), (n - 1, lp)]}],
        )
        if best is None or hit.score > best.score:
            best = hit
    return best or PatternHit(pattern="cup_handle", matched=False)


# ---------- 와인스타인 4단계 ----------

STAGE_NAMES = {1: "1단계 (바닥 다지기)", 2: "2단계 (상승 추세)",
               3: "3단계 (천장 다지기)", 4: "4단계 (하락 추세)"}
STAGE_NAMES_EN = {1: "Stage 1 (basing)", 2: "Stage 2 (advancing)",
                  3: "Stage 3 (topping)", 4: "Stage 4 (declining)"}



def _line_points(values, start: int, n: int, step: int = 5) -> list:
    """이동평균선을 차트에 그릴 점들: step 봉마다 하나씩, 마지막 봉은 꼭 넣는다.

    원본은 5봉 간격으로만 담아 선이 오른쪽 끝에서 최대 4봉 모자랐다(차트에서 선이 오늘까지 닿지 않는다).
    """
    idx = list(range(start, n, step))
    if idx and idx[-1] != n - 1:
        idx.append(n - 1)
    return [(i, float(values[i])) for i in idx if np.isfinite(values[i])]


def detect_stage(ctx: dict) -> PatternHit:
    """30주선(≈150일선) 기울기와 가격 위치로 현재 단계를 분류."""
    close, n = ctx["close"], ctx["n"]
    if n < 220:
        return PatternHit(pattern="stage", matched=False,
                          summary="데이터 부족 (150일선 계산 불가)",
                          summary_en="Not enough data (150d MA unavailable)")
    ma150 = sma(close, 150)
    ma_now, ma_m1 = ma150[-1], ma150[-22]
    slope_m = (ma_now / ma_m1 - 1)          # 최근 1개월 기울기
    ma_q = ma150[-66] if n >= 216 else ma_m1
    prior = (ma_m1 / ma_q - 1)              # 그 이전 분기 흐름 (전 단계 문맥)
    pos = close[-1] / ma_now - 1
    # 최근 40봉 동안 가격이 150일선을 몇 번 넘나들었나 (횡보 판별)
    diffs = np.sign(close[-40:] - ma150[-40:])
    crosses = int(np.sum(diffs[1:] != diffs[:-1]))
    flat = abs(slope_m) < 0.005

    if flat and crosses >= 3:
        stage = 3 if prior > 0.01 else 1
        conf = min(1.0, crosses / 6) * (1 - abs(slope_m) / 0.005 * 0.3)
    elif slope_m >= 0.005 and pos > 0:
        stage, conf = 2, min(1.0, slope_m / 0.02) * 0.6 + min(0.4, pos)
    elif slope_m <= -0.005 and pos < 0:
        stage, conf = 4, min(1.0, -slope_m / 0.02) * 0.6 + min(0.4, -pos)
    elif pos > 0:
        # 하락 중인 30주선 '위'로 올라온 상태 = 바닥 전환 시도 (1단계).
        # 선이 이미 오르고 있을 때만 2단계로 본다 (와인스타인 정의).
        stage, conf = (1, 0.3) if slope_m < 0 else (2, 0.3)
    else:
        # 상승 중인 선 '아래'로 내려간 상태 = 천장 형성 신호 (3단계)
        stage, conf = (3, 0.3) if slope_m > 0 else (4, 0.3)
    # 52주 신고가 근접도 (2단계 초입 판별에 유용)
    yr = close[-min(250, n):]
    near_high = close[-1] / float(yr.max())
    if stage == 2:
        conf += max(0.0, near_high - 0.85)
    summary = (f"{STAGE_NAMES[stage]} · 150일선 월기울기 {slope_m * 100:+.1f}% · "
               f"이격 {pos * 100:+.1f}% · 52주고점 대비 {near_high * 100:.0f}%")
    summary_en = (f"{STAGE_NAMES_EN[stage]} · 150d MA monthly slope {slope_m * 100:+.1f}% · "
                  f"distance {pos * 100:+.1f}% · {near_high * 100:.0f}% of 52w high")
    idx0 = max(0, n - 260)
    return PatternHit(
        pattern="stage", matched=True, score=round(float(conf), 4),
        summary=summary, summary_en=summary_en,
        detail={"stage": stage, "slope_month": slope_m, "pos": pos,
                "near_52w_high": near_high},
        overlays=[{"name": "150일선(≈30주선)", "points": _line_points(ma150, idx0, n)}],
    )


def detect_stage2_early(ctx: dict, index_close: np.ndarray | None = None) -> PatternHit:
    """와인스타인 '초기 2단계' — 이론상 손익비가 가장 좋은 매수 국면.

    와인스타인(1988)의 실전 기준을 그대로 옮김:
    1. 1단계 베이스(박스권)의 상단을 최근에 상향 돌파
    2. 돌파 거래량이 베이스 평균의 1.3배 이상 (2배 이상이면 교과서적)
    3. 30주선(≈150일선)이 하락/횡보에서 '막' 상승으로 전환
    4. 아직 확장되지 않음 — 돌파가 최근이고 이격이 크지 않음 (추격 아님)
    5. (보너스) 시장 지수 대비 상대강도(RS) 양전환
    """
    key = "stage2"
    close, volume, n = ctx["close"], ctx["volume"], ctx["n"]
    if n < 260:
        return PatternHit(pattern=key, matched=False, summary="데이터 부족",
                          summary_en="Not enough data")
    ma = sma(close, 150)
    # 탈락 기준 1 (와인스타인의 매도 규칙): 종가가 30주선 아래면 2단계가 아니다
    # — 그의 손절 기준이 '30주선 하향 이탈'이므로 그 즉시 후보에서 제외.
    if not np.isfinite(ma[-1]) or close[-1] <= ma[-1]:
        return PatternHit(pattern=key, matched=False)
    # 조건 3: 30주선 신선한 상승 전환 (지금은 오르고, 3~4개월 전엔 아니었음)
    # ma[-88] 은 n >= 238 이면 유한 — 그 아래에서만 신선도 검사를 생략한다
    slope_now = ma[-1] / ma[-22] - 1
    slope_prev = (ma[-66] / ma[-88] - 1) if n >= 238 else 0.0
    if slope_now < 0.004 or slope_prev > 0.004:
        return PatternHit(pattern=key, matched=False)

    # 조건 1: 최근 60봉 안의 '베이스 상단 돌파' 탐색
    best = None
    for b in range(max(160, n - 60), n):
        base = close[b - 130:b - 5]
        if base.size < 60:
            continue
        base_high, base_low = float(base.max()), float(base.min())
        if base_low <= 0 or (base_high - base_low) / base_low > 0.35:
            continue  # 박스가 아니라 추세 구간
        if close[b] <= base_high or close[b - 1] > base_high:
            continue  # b 가 '첫' 돌파 봉이어야 함
        # 조건 2: 돌파 거래량 확인 — NaN 거래량이 섞여도 필터가 뚫리거나
        # (NaN < 1.3 은 False) 정상 돌파가 죽지 않도록 nan-안전하게 계산하고
        # 긍정형(>=)으로 판정한다.
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            # 전 구간 NaN 이면 nanmean 이 'Mean of empty slice' 경고와 함께
            # NaN 을 돌려준다 — 아래에서 isfinite 로 걸러지므로 경고만 끈다
            warnings.simplefilter("ignore", RuntimeWarning)
            base_vol = float(np.nanmean(volume[b - 130:b - 5]))
            brk_vol = float(np.nanmean(volume[b:min(b + 5, n)]))
        vol_ratio = (
            brk_vol / base_vol
            if np.isfinite(brk_vol) and np.isfinite(base_vol) and base_vol > 0
            else 0.0
        )
        if not (vol_ratio >= 1.3):
            continue
        # 조건 4: 아직 초기 — 현재가가 돌파선의 +25% 이내.
        # 탈락 기준 2 (실패 돌파): 종가가 돌파선 3% 아래로 되밀리면 돌파가
        # 유지되지 못한 것 (와인스타인: 돌파는 지지로 바뀌어야 한다).
        # 탈락 기준 3 (확장): +25% 초과는 더 이상 '초기'가 아님 — 추격 배제.
        ext = close[-1] / base_high - 1
        if not (-0.03 <= ext <= 0.25):
            continue
        cand = (b, base_high, vol_ratio, ext)
        if best is None or b > best[0]:
            best = cand
    if best is None:
        return PatternHit(pattern=key, matched=False)
    b, base_high, vol_ratio, ext = best

    # 조건 5(보너스): 6개월 상대강도 vs 지수 — 맨스필드 RS 의 근사.
    # 와인스타인: RS 가 0선 위(양수)이며 '상승 중'이어야 확증. 지수 대비
    # 뒤처지는(RS<=0) 종목은 오닐·와인스타인 모두 거부 → 0점.
    rs_txt = ""
    rs_dim: float | None = None
    if index_close is not None and len(index_close) >= 126 and n >= 126:
        stock_r = close[-1] / close[-126] - 1
        idx_r = float(index_close[-1] / index_close[-126]) - 1
        rs = stock_r - idx_r
        rs_txt = f" · RS {'+' if rs > 0 else ''}{rs * 100:.0f}%p"
        if rs <= 0:
            rs_dim = 0.0
        else:
            pos_c = min(rs / 0.10, 1.0)   # 6개월 +10%p 초과성과면 만점
            if len(index_close) >= 147 and n >= 147:
                # 20일 전의 같은 6개월 RS 와 비교해 '상승 중' 여부를 등급화
                rs_prev = ((close[-21] / close[-147] - 1)
                           - (float(index_close[-21] / index_close[-147]) - 1))
                rise_c = float(np.clip((rs - rs_prev) / 0.05, 0.0, 1.0))
            else:
                rise_c = 0.5  # 판단 근거 부족 — 중립
            rs_dim = 0.5 * pos_c + 0.5 * rise_c

    days_ago = n - 1 - b

    # ── 정석 부합도 채점 (와인스타인·오닐 기준) ──
    volume_arr, atr_arr = volume, ctx["atr"]

    # [돌파 거래량] 와인스타인 '돌파에서 거래량은 극적으로 늘어야'(경험칙
    # ~2배), 오닐 최소 +40~50%. 2배 이상 만점 — 게이트(1.3배)의 생존자는
    # 최소 0.3 부터 시작한다.
    bo_dim = _up(vol_ratio, 1.0, 2.0)

    # [30주선 위치·기울기] 2단계의 정의 자체 — 종가가 30주선 0~8% 위(만점),
    # +25% 이상 이격은 과열(0점) × 선의 상승 기울기(월 +2% 이상 만점). 둘의
    # 곱: 어느 한쪽이 나쁘면 전체가 깎인다 (와인스타인의 결합 조건).
    pos = float(close[-1] / ma[-1] - 1)
    pos_c = _trap(pos, -1e-9, 0.0, 0.08, 0.25)
    slope_c = _up(slope_now, 0.0, 0.02)
    ma_dim = (pos_c * slope_c if pos_c is not None and slope_c is not None else None)

    # [전환 신선도] 30주선이 상승으로 돌아선 지 25봉(~5주) 이내면 초기
    # 2단계(만점), 75봉(~15주) 이상이면 중·후기 (와인스타인: 2단계 '초입'이
    # 손익비 최적).
    dm = np.diff(ma)
    fin = np.isfinite(dm)
    nonpos = np.flatnonzero(fin & (dm <= 0))
    t_turn = float(len(dm) - 1 - nonpos[-1]) if nonpos.size else float(fin.sum())
    fresh_dim = _down(t_turn, 25.0, 75.0)

    # [피벗 근접] 오닐의 5% 룰 — 돌파선 위 0~5%가 매수 구간(만점), +15%
    # 이상 추격은 0점 (게이트는 +25%까지 허용하나 순위는 뒤로 밀린다).
    prox_dim = _trap(ext, -0.03, 0.0, 0.05, 0.15)

    # [베이스 품질] (a) 타이트함: 베이스 구간 평균 ATR 이 가격의 4% 이하면
    # 만점, 8% 이상(느슨·급등락 박스)이면 0 (오닐: 타이트한 마감이 강함).
    # (b) 베이스 후반 거래량 마름 (오닐의 dry-up) — 마지막 구간이 전체
    # 평균의 85% 이하면 만점.
    b0, b1 = b - 130, b - 5
    base_close = close[b0:b1]
    base_atr = atr_arr[b0:b1]
    tight = None
    if base_close.size and np.isfinite(base_atr).any():
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            atr_pct = float(np.nanmean(base_atr)) / max(float(np.nanmean(base_close)), 1e-9)
        tight = _down(atr_pct, 0.04, 0.08)
    late_v = _vol_mean(volume_arr, b - 30, b1)
    base_v = _vol_mean(volume_arr, b0, b1)
    dry = (_down(late_v / base_v, 0.85, 1.00)
           if np.isfinite(late_v) and np.isfinite(base_v) else None)
    if tight is not None and dry is not None:
        base_dim: float | None = 0.6 * tight + 0.4 * dry
    else:
        base_dim = tight if tight is not None else dry

    score, conf = _conformity([
        ("breakout_vol", 0.95, bo_dim), ("rel_strength", 0.85, rs_dim),
        ("ma30", 0.85, ma_dim), ("freshness", 0.55, fresh_dim),
        ("pivot_prox", 0.70, prox_dim), ("base_quality", 0.60, base_dim),
    ])
    summary = (f"베이스 상단 {_px(base_high)} 돌파 ({days_ago}거래일 전) · "
               f"돌파 거래량 {vol_ratio:.1f}배 · 30주선 상승 전환{rs_txt}")
    summary_en = (f"Broke base top {_px(base_high)} ({days_ago} sessions ago) · "
                  f"breakout volume {vol_ratio:.1f}x · 30w MA turned up{rs_txt}")
    idx0 = max(0, n - 260)
    return PatternHit(
        pattern=key, matched=True, score=score, summary=summary,
        summary_en=summary_en,
        detail={"breakout": base_high, "vol_ratio": vol_ratio, "ext": ext,
                "days_ago": days_ago, "conformity": conf},
        overlays=[
            {"name": "베이스 상단", "points": [(b - 130, base_high), (n - 1, base_high)]},
            {"name": "150일선(≈30주선)", "points": _line_points(ma, idx0, n)},
        ],
    )


# ---------- 넥라인·선 상태 문구 ----------
# '넥라인 이탈'은 바닥형(위로 넘음)에도 쓰여 방향이 헷갈리고, '접근 중'은 코드가 보지 않는
# 움직임 방향을 말한다(점검 반영) — 넘은 쪽과 지난 거래일 수만, 아니면 '근처'라고만 쓴다.

def _ago(since: int) -> str:
    return "최근 거래일" if since == 0 else f"{since}거래일 전"


def _ago_en(since: int) -> str:
    return "on the latest session" if since == 0 else f"{since} session{'s' if since != 1 else ''} ago"


def _neck_state(since: int | None, bottom: bool) -> tuple[str, str]:
    """(한국어, 영어) — 넥라인 모양(헤드앤숄더·쌍봉·삼중천장과 바닥형)의 지금 상태."""
    if since is None:
        return "넥라인 근처", "near the neckline"
    side, side_en = ("위", "above") if bottom else ("아래", "below")
    return (f"넥라인 {side}에서 마감 · {_ago(since)}",
            f"closed {side_en} the neckline {_ago_en(since)}")


# ---------- 가격 표기 ----------

def _px(v: float) -> str:
    """요약문용 가격 표기. 100 미만(미국 저가주·ETF)은 소수 둘째 자리까지 —
    ',.0f' 로 쓰면 3.45 달러가 '3' 이 돼 선끼리 구분이 안 된다."""
    return f"{v:,.2f}" if abs(v) < 100 else f"{v:,.0f}"


# ---------- 쌍봉 / 쌍바닥 ----------

def detect_double(ctx: dict, bottom: bool = False) -> PatternHit:
    """쌍봉(천장형) / 쌍바닥(바닥형).

    골격은 지그재그 피벗 3개 — 봉우리·골·봉우리(쌍바닥은 거울상). 두 봉우리
    사이의 골이 넥라인(수평)이고, 종가가 그 아래(쌍바닥은 위)로 마감하면 완성.
    완성·무효화·소진 규칙은 헤드 앤 숄더와 같은 기준을 쓴다 — 같은 앱 안에서
    '넥라인'이라는 말이 패턴마다 다른 규칙으로 움직이지 않게.

    기준 (Bulkowski, Encyclopedia of Chart Patterns 2005 · Edwards & Magee):
    - 두 봉우리 가격 차 3% 이내 (이상적으로 1.5% 이내)
    - 봉우리 사이 15~130봉 (너무 붙으면 한 번의 흔들림, 너무 멀면 별개의 고점)
    - 골의 깊이 10% 이상 · 2.5 ATR 이상 (얕으면 박스권 잔물결)
    - 반전할 추세가 있어야 한다: 첫 봉우리까지 약 11% 이상 상승(쌍바닥은 하락)
    - 두 번째 봉우리가 최근 60봉 안, 넥라인과 5% 이내까지 왔거나 넥라인을 넘어섬

    처음엔 4%·6%·10봉으로 느슨하게 잡았더니 실데이터(44종목 × 2년, 5봉 간격
    재생)에서 쌍봉 4.9% · 쌍바닥 4.5% 의 종목-일에 떠서 헤드앤숄더(0.2%)의
    20배가 됐다 — '모양이 나왔다'는 말이 흔해지면 뜻이 없어진다. 위 기준으로
    각각 약 2% (컵앤핸들 2.9% · 초기 상승추세 2.8% 와 비슷한 수준)로 맞췄다.
    """
    key = "double_bottom" if bottom else "double_top"
    close, n = ctx["close"], ctx["n"]
    a, volume, high, low = ctx["atr"], ctx["volume"], ctx["high"], ctx["low"]
    sign = -1 if bottom else +1
    want = [sign, -sign, sign]
    pivots = ctx["pivots"]
    best: PatternHit | None = None
    for i in range(len(pivots) - 2):
        window = pivots[i:i + 3]
        if [k for _, _, k in window] != want:
            continue
        (i1, p1, _), (ti, tp, _), (i2, p2, _) = window
        if i2 < n - 60:
            continue
        gap = i2 - i1
        if not (15 <= gap <= 130):
            continue
        ref = max(abs(tp), 1e-9)                      # 넥라인 = 돌파 기준가
        peak_diff = abs(p1 - p2) / ref
        if peak_diff > 0.03:
            continue
        peak_mid = (p1 + p2) / 2
        depth = sign * (peak_mid - tp) / ref
        if depth < 0.10 or sign * (peak_mid - tp) < 2.5 * float(a[ti]):
            continue
        # 탈락 (busted): 종가가 두 봉우리 중 더 극단을 넘어 회복하면 무효
        extreme = max(p1, p2) if sign > 0 else min(p1, p2)
        if sign * (extreme - close[-1]) <= 0:
            continue
        dist_now = sign * (close[-1] - tp) / ref

        break_bar = None
        for j in range(i2 + 1, n):
            if sign * (close[j] - tp) < 0:
                break_bar = j
                break

        since = None
        recovered_tb: float | None = None
        if break_bar is None:
            if dist_now > 0.05:                      # 아직 몸통 한복판 — 이르다
                continue
            state, state_en = _neck_state(None, bottom)
        else:
            since = n - 1 - break_bar
            if since > 10:                           # 신호 소진
                continue
            recovered = max(sign * (close[j] - tp) / ref for j in range(break_bar, n))
            if recovered > 0.02:                     # 실패 돌파
                continue
            if dist_now < -0.05:                     # 5% 룰 — 이미 멀리 갔다
                continue
            state, state_en = _neck_state(since, bottom)
            if break_bar < n - 1:
                recovered_tb = max(sign * (close[j] - tp) / ref
                                   for j in range(break_bar + 1, n))

        # ── 정석 부합도 ──
        atr_t = max(float(a[ti]), 1e-9)
        lookback = max(63, 2 * gap)
        lb0 = max(0, i1 - lookback)
        prior = None
        if i1 - lb0 >= 30:
            if sign > 0:
                swing = float(np.min(low[lb0:i1]))
                prior = _up((p1 - swing) / swing, 0.05, 0.25) if swing > 0 else None
            else:
                swing = float(np.max(high[lb0:i1]))
                prior = _up((swing - p1) / swing, 0.05, 0.20) if swing > 0 else None
        # 반전할 추세가 없으면 쌍봉이 아니라 박스권의 두 고점일 뿐이다
        if prior is None or prior < 0.3:
            continue
        k = int(np.clip(round(0.1 * gap), 2, 5))
        v1 = _vol_mean(volume, i1 - k, i1 + k + 1)
        v2 = _vol_mean(volume, i2 - k, i2 + k + 1)
        # 두 번째 봉우리(바닥)의 거래량이 첫 번째보다 가벼운 것이 전형 (Bulkowski)
        vol_trend = (_up((v1 - v2) / v1, 0.0, 0.30)
                     if np.isfinite(v1) and np.isfinite(v2) else None)
        bo_vol = None
        if break_bar is not None and break_bar >= 20:
            avg_v = _vol_mean(volume, break_bar - 50, break_bar)
            brk_v = _vol_mean(volume, break_bar, break_bar + 2)
            if np.isfinite(avg_v) and np.isfinite(brk_v):
                bo_vol = (_up(brk_v / avg_v, 0.8, 1.5) if sign > 0
                          else _up(brk_v / avg_v, 0.7, 2.0))
        throwback = None
        if recovered_tb is not None:
            throwback = _down(recovered_tb * ref / atr_t, -0.5, 0.0)
        dims = [
            ("prior_trend", 0.80, prior),
            ("peak_sym", 0.80, _down(peak_diff, 0.015, 0.03)),
            ("depth", 0.70, _trap(depth, 0.10, 0.12, 0.30, 0.45)),
            ("time_sep", 0.50, _trap(float(gap), 15, 20, 80, 130)),
            ("vol_trend", 0.60, vol_trend),
            ("breakout_vol", 0.90 if bottom else 0.50, bo_vol),
            ("no_throwback", 0.50, throwback),
        ]
        score, conf = _conformity(dims)
        name = "쌍바닥" if bottom else "쌍봉"
        name_en = "Double bottom" if bottom else "Double top"
        summary = (f"{name} {_px(p1)} · {_px(p2)} · 넥라인 {_px(tp)} · {state}")
        summary_en = (f"{name_en} {_px(p1)} · {_px(p2)} · neckline {_px(tp)} · {state_en}")
        hit = PatternHit(
            pattern=key, matched=True, score=score,
            summary=summary, summary_en=summary_en,
            detail={"peaks": [p1, p2], "peak_idx": [i1, i2], "neckline": tp, "state": state,
                    "dist_now": dist_now, "since": since, "conformity": conf},
            overlays=[
                {"name": "넥라인", "points": [(i1, tp), (n - 1, tp)]},
                {"name": "골격", "points": [(i1, p1), (ti, tp), (i2, p2)]},
            ],
        )
        if best is None or hit.score > best.score:
            best = hit
    return best or PatternHit(pattern=key, matched=False)


# ---------- 두 선 패턴 공통: 박스권 · 쐐기 ----------

def _two_lines(ctx: dict, win: int = 130, fit_max: float = 1.6) -> dict[str, Any] | None:
    """최근 win 봉의 고점 피벗·저점 피벗에 각각 직선을 맞춘다 (삼각수렴과 같은
    방식). 피벗이 선에 잘 붙지 않으면 None — 선이 '있다'고 말할 근거가 없다."""
    close, n = ctx["close"], ctx["n"]
    win_start = max(0, n - win)
    pivots = [p for p in ctx["pivots"] if p[0] >= win_start]
    highs = [(i, p) for i, p, k in pivots if k > 0]
    lows = [(i, p) for i, p, k in pivots if k < 0]
    if len(highs) < 2 or len(lows) < 2 or len(highs) + len(lows) < 5:
        return None
    hx = np.array([i for i, _ in highs], float)
    hy = np.array([p for _, p in highs], float)
    lx = np.array([i for i, _ in lows], float)
    ly = np.array([p for _, p in lows], float)
    su, bu, ru = _fit_line(hx, hy)
    sl, bl, rl = _fit_line(lx, ly)
    atr_mean = float(np.mean(ctx["atr"][win_start:]))
    if ru > fit_max * atr_mean or rl > fit_max * atr_mean:
        return None
    price = float(np.mean(close[win_start:]))
    x0, x1 = float(min(hx.min(), lx.min())), float(n - 1)
    w0 = (su * x0 + bu) - (sl * x0 + bl)
    w1 = (su * x1 + bu) - (sl * x1 + bl)
    if w0 <= 0 or w1 <= 0:
        return None
    return {
        "su": su, "bu": bu, "sl": sl, "bl": bl, "ru": ru, "rl": rl,
        "x0": x0, "x1": x1, "w0": w0, "w1": w1, "ratio": w1 / w0,
        "nu": su / price * 100, "nl": sl / price * 100,   # 기울기 %/봉
        "atr_mean": atr_mean, "price": price,
        "touches": min(len(highs), len(lows)),
        "up_now": su * x1 + bu, "lo_now": sl * x1 + bl,
    }


def _vol_contraction(volume: np.ndarray, x0i: int, n: int) -> float | None:
    """패턴 기간 거래량이 줄어드는가 (마지막 1/3 ÷ 처음 1/3). 삼각수렴과 같은 잣대."""
    span = n - x0i
    if span < 15:
        return None
    third = span // 3
    v_first = _vol_mean(volume, x0i, x0i + third)
    v_last = _vol_mean(volume, n - third, n)
    if not (np.isfinite(v_first) and np.isfinite(v_last)):
        return None
    return _down(v_last / v_first, 0.55, 1.05)


def detect_rectangle(ctx: dict) -> PatternHit:
    """박스권(직사각형) — 수평에 가까운 두 선 사이를 오가는 구간.

    삼각수렴과 같은 선 맞춤을 쓰되 조건이 반대다: 두 선이 거의 수평이고
    (±0.02 %/봉 이내) 폭이 좁아지지 않는다(처음 대비 80~125%). 삼각수렴의
    폭 게이트(80% 이하)와 겹치지 않는다. 종가가 이미 박스 밖으로 1 ATR 넘게
    나갔으면 '박스권 안'이 아니므로 제외한다 (Bulkowski 2005 · Edwards & Magee).
    실데이터에서는 드물다(종목-일 약 0.2%) — 깔끔한 박스가 원래 드물다.
    """
    close, n = ctx["close"], ctx["n"]
    # 박스는 길이가 제각각이다 — 130봉 한 창만 보면 박스 앞의 추세 피벗이
    # 섞여 선이 기운다(실데이터 0.0%). 짧은 창부터 보고 처음 맞는 것을 쓴다.
    L = None
    for win in (60, 90, 130):
        cand = _two_lines(ctx, win=win, fit_max=1.2)
        if cand is None:
            continue
        # 창 전체에서 선이 오르내린 폭이 가격의 3.5% 이내면 '수평'
        if max(abs(cand["nu"]), abs(cand["nl"])) * win > 3.5:
            continue
        if not (0.80 <= cand["ratio"] <= 1.25):
            continue
        up_c, lo_c, am = cand["up_now"], cand["lo_now"], cand["atr_mean"]
        h = (up_c - lo_c) / max(lo_c, 1e-9)
        if not (0.05 <= h <= 0.35) or (up_c - lo_c) < 3 * am:
            continue
        if n - 1 - int(cand["x0"]) < 30:
            continue
        if not (lo_c - am <= close[-1] <= up_c + am):
            continue
        L = cand
        break
    if L is None:
        return PatternHit(pattern="rectangle", matched=False)
    up_now, lo_now, atr_m = L["up_now"], L["lo_now"], L["atr_mean"]
    height = (up_now - lo_now) / max(lo_now, 1e-9)
    x0i = int(L["x0"])
    span = n - 1 - x0i
    eps = 0.02

    fit = _down(((L["ru"] + L["rl"]) / 2) / max(atr_m, 1e-9), 0.5, 1.6)
    flat = _down(max(abs(L["nu"]), abs(L["nl"])) / eps, 0.25, 1.0)
    score, conf = _conformity([
        ("touches", 0.90, _up(float(L["touches"]), 1.0, 3.0)),
        ("line_fit", 0.80, fit),
        ("flatness", 0.60, flat),
        ("duration", 0.50, _trap(float(span), 25, 40, 120, 140)),
        ("height", 0.50, _trap(height, 0.04, 0.08, 0.25, 0.35)),
        ("vol_contract", 0.40, _vol_contraction(ctx["volume"], x0i, n)),
    ])
    pos = (close[-1] - lo_now) / max(up_now - lo_now, 1e-9)
    return PatternHit(
        pattern="rectangle", matched=True, score=score,
        summary=f"박스권 {_px(lo_now)}~{_px(up_now)} · 높이 {height * 100:.0f}% · {span}거래일째",
        summary_en=(f"Rectangle {_px(lo_now)}–{_px(up_now)} · height {height * 100:.0f}% "
                    f"· {span} sessions"),
        detail={"top": up_now, "bottom": lo_now, "height": height, "span": span,
                "pos": pos, "conformity": conf},
        overlays=[
            {"name": "박스 위쪽 선", "points": [(x0i, L["su"] * L["x0"] + L["bu"]),
                                               (n - 1, up_now)]},
            {"name": "박스 아래쪽 선", "points": [(x0i, L["sl"] * L["x0"] + L["bl"]),
                                                (n - 1, lo_now)]},
        ],
    )


def detect_wedge(ctx: dict) -> PatternHit:
    """쐐기형 — 두 선이 '같은 방향'으로 기울면서 좁아진다.

    삼각수렴은 두 선이 서로 마주 보며(또는 한쪽이 수평) 좁아지는 모양이고,
    쐐기는 둘 다 오르거나(상승 쐐기) 둘 다 내리며(하락 쐐기) 좁아진다 —
    지금 삼각수렴 탐지기가 '분류 불가'로 버리던 모양이다. 수렴 폭·이탈 판정은
    삼각수렴과 같은 기준을 쓴다 (Bulkowski 2005).
    """
    close, n = ctx["close"], ctx["n"]
    # 선마다 3번 이상 닿고(교과서 최소 5회보다 엄격) 선에 더 바짝 붙어야 한다 —
    # 느슨하게 두면 오르는 종목의 평범한 흔들림이 전부 '상승 쐐기'가 됐다
    # (실데이터 5.4% → 이 기준에서 약 2.4%).
    L = _two_lines(ctx, fit_max=1.2)
    if L is None or L["touches"] < 3:
        return PatternHit(pattern="wedge", matched=False)
    ratio, nu, nl = L["ratio"], L["nu"], L["nl"]
    if not (0.15 <= ratio <= 0.70):
        return PatternHit(pattern="wedge", matched=False)
    eps = 0.02
    if nu > eps and nl > eps:
        kind, kind_en = "상승 쐐기 (두 선 모두 오르며 좁아짐)", "Rising wedge"
    elif nu < -eps and nl < -eps:
        kind, kind_en = "하락 쐐기 (두 선 모두 내리며 좁아짐)", "Falling wedge"
    else:
        return PatternHit(pattern="wedge", matched=False)
    up_now, lo_now, atr_m = L["up_now"], L["lo_now"], L["atr_mean"]
    if not (lo_now - atr_m <= close[-1] <= up_now + atr_m):
        return PatternHit(pattern="wedge", matched=False)
    x0i = int(L["x0"])
    fit = _down(((L["ru"] + L["rl"]) / 2) / max(atr_m, 1e-9), 0.5, 1.6)
    # 두 기울기가 너무 같으면 평행 채널, 너무 다르면 삼각형에 가깝다
    slope_ratio = min(abs(nu), abs(nl)) / max(abs(nu), abs(nl), 1e-9)
    score, conf = _conformity([
        ("touches", 0.90, _up(float(L["touches"]), 1.0, 3.0)),
        ("line_fit", 0.80, fit),
        ("apex_progress", 0.70, _trap(1.0 - ratio, 0.35, 0.60, 0.78, 0.85)),
        ("vol_contract", 0.70, _vol_contraction(ctx["volume"], x0i, n)),
        ("shape", 0.55, _trap(slope_ratio, 0.10, 0.25, 0.75, 0.95)),
    ])
    return PatternHit(
        pattern="wedge", matched=True, score=score,
        summary=f"{kind} · 폭 {ratio * 100:.0f}%까지 수렴",
        summary_en=f"{kind_en} · range compressed to {ratio * 100:.0f}%",
        detail={"ratio": ratio, "kind": kind, "conformity": conf},
        overlays=[
            {"name": "위 추세선", "points": [(x0i, L["su"] * L["x0"] + L["bu"]),
                                            (n - 1, up_now)]},
            {"name": "아래 추세선", "points": [(x0i, L["sl"] * L["x0"] + L["bl"]),
                                              (n - 1, lo_now)]},
        ],
    )


# ---------- 삼중천장 / 삼중바닥 ----------

def detect_triple(ctx: dict, bottom: bool = False) -> PatternHit:
    """삼중천장 / 삼중바닥 — 비슷한 높이의 봉우리(골) 세 개.

    골격은 헤드앤숄더와 같은 지그재그 피벗 5개(봉우리·골·봉우리·골·봉우리)지만,
    가운데가 튀어나오지 않는다: 세 봉우리가 넥라인 대비 3% 안에 모인다(헤드앤숄더는
    머리가 두 어깨보다 3% 이상 높아야 한다 — 바닥형은 기준 가격이 달라 둘 다 맞는 좁은 틈이
    있어, run_all 이 같은 골격이면 헤드앤숄더 쪽만 남긴다). 넥라인은 두 골 중
    더 낮은 쪽(삼중바닥은 더 높은 쪽)을 지나는 수평선이다 (Bulkowski 2005 — 확인선).

    완성·무효화·소진 규칙은 쌍봉·헤드앤숄더와 같다(넥라인 10봉·2%·5% 규칙).
    """
    key = "triple_bottom" if bottom else "triple_top"
    close, n = ctx["close"], ctx["n"]
    a, volume, high, low = ctx["atr"], ctx["volume"], ctx["high"], ctx["low"]
    sign = -1 if bottom else +1
    want = [sign, -sign, sign, -sign, sign]
    pivots = ctx["pivots"]
    best: PatternHit | None = None
    for i in range(len(pivots) - 4):
        window = pivots[i:i + 5]
        if [k for _, _, k in window] != want:
            continue
        (i1, p1, _), (t1i, t1p, _), (i2, p2, _), (t2i, t2p, _), (i3, p3, _) = window
        # 첫 봉우리도 결과 카드(200봉) 안에 있어야 세 봉우리가 다 보인다 — 추세선과 같은 한도
        if i3 < n - 60 or i1 < n - TREND_MAX_AGE:
            continue
        gap = i3 - i1
        if not (30 <= gap <= 200) or min(i2 - i1, i3 - i2) < 8:
            continue
        neck = min(t1p, t2p) if sign > 0 else max(t1p, t2p)
        ref = max(abs(neck), 1e-9)
        peaks = (p1, p2, p3)
        band = (max(peaks) - min(peaks)) / ref
        if band >= 0.03:
            continue
        peak_mid = float(np.mean(peaks))
        depth = sign * (peak_mid - neck) / ref
        if depth < 0.08 or sign * (peak_mid - neck) < 2.5 * float(a[min(t1i, t2i)]):
            continue
        # 두 골도 비슷해야 세 번 '같은 자리'에서 돌아선 모양이다 — 한 골만 깊으면 두 개의 쌍봉
        if abs(t1p - t2p) / ref > 0.35 * depth:
            continue
        # 봉우리 간격이 너무 치우치면(둘은 붙고 하나는 멀리) 세 번의 같은 자리가 아니다
        if min(i2 - i1, i3 - i2) / max(i2 - i1, i3 - i2) < 0.25:
            continue
        extreme = max(peaks) if sign > 0 else min(peaks)
        # busted — 세 번째 봉우리 뒤에 종가가 봉우리들 너머로 간 적이 있으면(지금 돌아왔어도) 무효
        if np.any(sign * (close[i3 + 1:] - extreme) >= 0):
            continue
        dist_now = sign * (close[-1] - neck) / ref

        break_bar = None
        for j in range(i3 + 1, n):
            if sign * (close[j] - neck) < 0:
                break_bar = j
                break
        since = None
        recovered_tb: float | None = None
        if break_bar is None:
            if dist_now > 0.05:
                continue
            state, state_en = _neck_state(None, bottom)
        else:
            since = n - 1 - break_bar
            if since > 10:
                continue
            recovered = max(sign * (close[j] - neck) / ref for j in range(break_bar, n))
            if recovered > 0.02 or dist_now < -0.05:
                continue
            state, state_en = _neck_state(since, bottom)
            if break_bar < n - 1:
                recovered_tb = max(sign * (close[j] - neck) / ref
                                   for j in range(break_bar + 1, n))

        # ── 정석 부합도 ──
        lookback = max(63, gap)
        lb0 = max(0, i1 - lookback)
        prior = None
        if i1 - lb0 >= 30:
            if sign > 0:
                swing = float(np.min(low[lb0:i1]))
                prior = _up((p1 - swing) / swing, 0.05, 0.25) if swing > 0 else None
            else:
                swing = float(np.max(high[lb0:i1]))
                prior = _up((swing - p1) / swing, 0.05, 0.20) if swing > 0 else None
        if prior is None or prior < 0.3:               # 반전할 추세가 없으면 박스권의 세 고점
            continue
        k = int(np.clip(round(0.05 * gap), 2, 5))
        v1 = _vol_mean(volume, i1 - k, i1 + k + 1)
        v3 = _vol_mean(volume, i3 - k, i3 + k + 1)
        # 봉우리마다 거래량이 가벼워지는 것이 전형 (Bulkowski — 삼중천장의 하향 거래량)
        vol_trend = (_up((v1 - v3) / v1, 0.0, 0.30)
                     if np.isfinite(v1) and np.isfinite(v3) else None)
        bo_vol = None
        if break_bar is not None and break_bar >= 20:
            avg_v = _vol_mean(volume, break_bar - 50, break_bar)
            brk_v = _vol_mean(volume, break_bar, break_bar + 2)
            if np.isfinite(avg_v) and np.isfinite(brk_v):
                bo_vol = (_up(brk_v / avg_v, 0.8, 1.5) if sign > 0
                          else _up(brk_v / avg_v, 0.7, 2.0))
        throwback = None
        if recovered_tb is not None:
            atr_t = max(float(a[break_bar]), 1e-9)
            throwback = _down(recovered_tb * ref / atr_t, -0.5, 0.0)
        d1, d2 = i2 - i1, i3 - i2
        dims = [
            ("prior_trend", 0.80, prior),
            ("peak_sym", 0.85, _down(band, 0.015, 0.03)),
            ("depth", 0.70, _trap(depth, 0.08, 0.10, 0.30, 0.45)),
            ("time_sym", 0.45, _up(min(d1, d2) / max(d1, d2), 0.33, 0.70)),
            ("vol_trend", 0.60, vol_trend),
            ("breakout_vol", 0.90 if bottom else 0.50, bo_vol),
            ("no_throwback", 0.50, throwback),
        ]
        score, conf = _conformity(dims)
        name = "삼중바닥" if bottom else "삼중천장"
        name_en = "Triple bottom" if bottom else "Triple top"
        summary = (f"{name} {_px(p1)} · {_px(p2)} · {_px(p3)} · 넥라인 {_px(neck)} · {state}")
        summary_en = (f"{name_en} {_px(p1)} · {_px(p2)} · {_px(p3)} · neckline {_px(neck)} "
                      f"· {state_en}")
        hit = PatternHit(
            pattern=key, matched=True, score=score,
            summary=summary, summary_en=summary_en,
            detail={"peaks": [p1, p2, p3], "peak_idx": [i1, i2, i3], "neckline": neck,
                    "state": state, "dist_now": dist_now, "since": since,
                    "conformity": conf},
            overlays=[
                {"name": "넥라인", "points": [(i1, neck), (n - 1, neck)]},
                {"name": "골격", "points": [(i1, p1), (t1i, t1p), (i2, p2),
                                            (t2i, t2p), (i3, p3)]},
            ],
        )
        if best is None or hit.score > best.score:
            best = hit
    return best or PatternHit(pattern=key, matched=False)


# ---------- 추세선 돌파 / 이탈 ----------

TREND_MIN_SPAN = 40          # 첫 닿음부터 돌파 봉까지 최소 봉 수 (약 두 달)
TREND_MAX_AGE = 195          # 첫 닿음은 최근 195봉 안 — 결과 카드(200봉)에 선의 시작이 보이게
TREND_MIN_TOUCHES = 3        # 두 점은 선을 정할 뿐이고, 세 번째 닿음이 선을 확인한다 (Edwards & Magee)
TREND_MAX_SINCE = 10         # 넥라인과 같은 소진 기준 — 돌파 후 10봉까지만
TREND_WICK_ATR = 0.5         # 선을 그은 뒤 고가(저가) 꼬리가 선을 넘어도 되는 폭
TREND_TOUCH_ATR = 0.5        # 봉우리가 선에서 이만큼(또는 1%) 안이면 '닿았다'
TREND_MIN_MOVE = 0.08        # 선이 그동안 내려(올라)온 비율 하한


def detect_trendline_break(ctx: dict, downtrend: bool = True) -> PatternHit:
    """하락 추세선 돌파 / 상승 추세선 이탈.

    하락 추세선: 점점 낮아지는 고점(지그재그 봉우리의 고가)들을 이은 직선. 선을 그은 뒤로
    종가가 한 번도 선 위에서 마감하지 않다가, 최근 10봉 안에 처음으로 선 위에서 마감한
    종목을 찾는다. 상승 추세선은 거울상(높아지는 저점들의 저가, 선 아래 마감).

    - 선은 봉우리 두 개(A·B)로 긋고, A 부터 첫 돌파 전까지 **종가가 선을 넘은 적이 없어야**
      한다(고가 꼬리는 0.5 ATR 까지 봐준다). 넘은 적이 있으면 이미 깨진 선이다.
    - 선에 닿은 봉우리(A·B 포함, 선에서 0.5 ATR·1% 안)가 3번 이상 — 두 점만 이은 선은 어떤
      두 고점으로도 그을 수 있다.
    - A 부터 돌파까지 40봉 이상, 선이 그동안 8% 이상 내려(올라)와야 '추세'선이다.
    - 무효: 돌파 뒤 종가가 선 반대편으로 2% 넘게 돌아감(실패 돌파), 돌파 방향으로 5% 넘게
      이미 감(넥라인과 같은 5% 규칙).
    여러 선이 맞으면 정석 부합도가 가장 높은 선 하나만 쓴다.
    """
    key = "downtrend_break" if downtrend else "uptrend_break"
    close, high, low, a, n = ctx["close"], ctx["high"], ctx["low"], ctx["atr"], ctx["n"]
    volume = ctx["volume"]
    s = +1 if downtrend else -1                      # +1: 고점 선 위로 / -1: 저점 선 아래로
    ext = high if downtrend else low
    lo_age = max(0, n - TREND_MAX_AGE)
    # 봉우리(골)의 가격은 종가 지그재그가 아니라 그 봉의 고가(저가) — 캔들 위에 선이 얹히게
    anchors = [(i, float(ext[i])) for i, _p, k in ctx["pivots"] if k == s and i >= lo_age]
    if len(anchors) < 2:
        return PatternHit(pattern=key, matched=False)
    idx = np.arange(n, dtype=float)
    # 작은 봉우리(골): 앞뒤 3봉 안에서 가장 높은 고가(가장 낮은 저가)인 봉
    w = 3
    pad = np.concatenate([np.full(w, -np.inf), s * ext, np.full(w, -np.inf)])
    win = np.lib.stride_tricks.sliding_window_view(pad, 2 * w + 1)
    swing = np.flatnonzero(s * ext >= win.max(axis=1))
    best: PatternHit | None = None
    for ai in range(len(anchors) - 1):
        ia, pa = anchors[ai]
        for bi in range(ai + 1, len(anchors)):
            ib, pb = anchors[bi]
            if ib - ia < 10 or s * (pb - pa) >= 0:   # 하락 선은 B 가 A 보다 낮아야
                continue
            m = (pb - pa) / (ib - ia)
            line = pa + m * (idx - ia)
            if np.any(line[ia:] <= 0):
                continue
            # 첫 돌파 봉: B 이후 처음으로 종가가 선 너머에서 마감
            over = s * (close - line) > 0
            after = np.flatnonzero(over[ib + 1:])
            if after.size == 0:
                continue
            j0 = ib + 1 + int(after[0])
            since = n - 1 - j0
            if since > TREND_MAX_SINCE or j0 - ia < TREND_MIN_SPAN:
                continue
            seg = slice(ia, j0)
            if np.any(over[seg]):
                continue
            if np.any(s * (ext[seg] - line[seg]) > TREND_WICK_ATR * a[seg]):
                continue
            # 닿음: 선 근처의 작은 봉우리도 센다(앞뒤 3봉 안에서 가장 높은 고가) — 큰 봉우리만
            # 세면 눈에 보이는 닿음을 놓친다. 붙어 있는 봉우리는 5봉 간격으로 하나만 센다.
            touches: list[tuple[int, float]] = []
            for i in swing[(swing >= ia) & (swing < j0)]:
                i = int(i)
                if (abs(ext[i] - line[i]) <= max(TREND_TOUCH_ATR * float(a[i]), 0.01 * abs(line[i]))
                        and (not touches or i - touches[-1][0] >= 5)):
                    touches.append((i, float(ext[i])))
            if len(touches) < TREND_MIN_TOUCHES:
                continue
            move = -s * (line[j0] - pa) / pa            # 선이 그동안 내려(올라)온 비율
            if move < TREND_MIN_MOVE:
                continue
            ln = float(line[n - 1])
            dist_now = s * (close[-1] - ln) / ln
            if dist_now > 0.05:
                continue
            back = min(s * (close[j] - line[j]) / line[j] for j in range(j0, n))
            if back < -0.02:                             # 실패 돌파 — 선 반대편으로 돌아감
                continue

            # ── 정석 부합도 ──
            span = j0 - ia
            fit_err = float(np.mean([abs(p - line[i]) / max(float(a[i]), 1e-9)
                                     for i, p in touches]))
            bo_vol = None
            if j0 >= 20:
                avg_v = _vol_mean(volume, j0 - 50, j0)
                brk_v = _vol_mean(volume, j0, j0 + 2)
                if np.isfinite(avg_v) and np.isfinite(brk_v):
                    bo_vol = _up(brk_v / avg_v, 0.8, 1.5)
            throwback = None
            if j0 < n - 1:
                back_tb = min(s * (close[j] - line[j]) / line[j] for j in range(j0 + 1, n))
                throwback = _up(back_tb * ln / max(float(a[-1]), 1e-9), 0.0, 0.5)
            score, conf = _conformity([
                ("touches", 0.90, _up(float(len(touches)), 2.0, 4.0)),
                ("line_fit", 0.70, _down(fit_err, 0.15, 0.5)),
                ("span", 0.60, _trap(float(span), 30, 60, 180, 200)),
                ("trend_move", 0.60, _trap(move, 0.06, 0.15, 0.50, 0.70)),
                ("breakout_vol", 0.70, bo_vol),
                ("no_throwback", 0.45, throwback),
            ])
            name = "하락 추세선" if downtrend else "상승 추세선"
            act = "위에서 마감" if downtrend else "아래에서 마감"
            summary = (f"{name} {len(touches)}번 닿음 · {span}거래일 이어진 선 · 지금 선 {_px(ln)} · "
                       f"선 {act} · {_ago(since)}")
            name_en = "Downtrend line" if downtrend else "Uptrend line"
            act_en = "closed above the line" if downtrend else "closed below the line"
            summary_en = (f"{name_en} · {len(touches)} touches · {span} sessions · line now {_px(ln)} · "
                          f"{act_en} {_ago_en(since)}")
            hit = PatternHit(
                pattern=key, matched=True, score=score,
                summary=summary, summary_en=summary_en,
                detail={"line_now": ln, "touches": len(touches), "span": span, "since": since,
                        "move": move, "dist_now": dist_now, "start": pa,
                        "state": f"선 {act} · {_ago(since)}", "conformity": conf},
                overlays=[{"name": name, "points": [(ia, pa), (n - 1, ln)]}],
            )
            if best is None or hit.score > best.score:
                best = hit
    return best or PatternHit(pattern=key, matched=False)


# ---------- 깃발형 / 페넌트형 ----------

FLAG_MIN_BARS, FLAG_MAX_BARS = 5, 20     # 깃발 구간 길이 (Bulkowski 는 3주 안팎을 전형으로 본다 — 4주까지 허용)
POLE_MIN_BARS, POLE_MAX_BARS = 3, 20     # 깃대 길이
POLE_MIN_MOVE = 0.15                     # 깃대: 짧은 기간에 15% 이상


def detect_flag(ctx: dict) -> PatternHit:
    """깃발형 · 페넌트형 — 짧은 기간의 큰 움직임(깃대) 뒤의 좁은 쉬어 가는 구간(깃발).

    깃대: 3~20봉 동안 15% 이상 · 5 ATR 이상 오르거나(크게 오른 뒤) 내린(크게 내린 뒤) 구간.
    깃발: 깃대 끝(가장 높은/낮은 봉) 다음부터 지금까지 5~20봉. 그동안
    - 깃대 끝을 넘어서지 않았고, 깃대의 절반 넘게 되돌리지 않았다 (Bulkowski 2005)
    - 고가·저가에 맞춘 두 직선이 깃대 반대쪽(또는 수평)으로 나란히 가면 '깃발형',
      서로 모이면 '페넌트형'. 선이 가격에 잘 붙어야 한다(평균 잔차 0.8 ATR 이하).
    - 마지막 종가가 두 선 사이 — 이미 빠져나갔으면 쉬어 가는 구간이 아니다.
    이름에 방향 말('상승 깃발')을 쓰지 않고 지난 사실('크게 오른 뒤')로 부른다.
    """
    close, high, low, a, n = ctx["close"], ctx["high"], ctx["low"], ctx["atr"], ctx["n"]
    volume = ctx["volume"]
    best: PatternHit | None = None
    for s in (+1, -1):                                   # +1 크게 오른 뒤 / -1 크게 내린 뒤
        for m in range(FLAG_MIN_BARS, FLAG_MAX_BARS + 1):
            t = n - 1 - m                                # 깃대 끝 봉
            if t - POLE_MAX_BARS < 1:
                continue
            fh, fl = high[t + 1:], low[t + 1:]
            if s > 0:
                tip = float(high[t])
                if fh.max() > tip or high[t - 1] > tip:
                    continue
                lo_seg = low[t - POLE_MAX_BARS:t]
                # 깃대 시작 = 가파른 움직임이 시작된 봉: 구간 최저가 근처(깃대 높이의 20% 안)에
                # 머문 마지막 봉. 최저가 봉을 그대로 쓰면 그 앞의 옆걸음까지 깃대에 들어간다.
                floor = float(lo_seg.min())
                if not tip > floor > 0:
                    continue
                near = np.flatnonzero(lo_seg <= floor + 0.2 * (tip - floor))
                st = t - POLE_MAX_BARS + int(near[-1])
                # 끝 봉 바로 앞까지 옆걸음이었으면(갭 하루짜리 움직임) 3봉짜리 깃대가 아니다(점검 반영)
                if t - st < POLE_MIN_BARS:
                    continue
                base = float(low[st])
                # 깃대 끝은 깃대 전체에서 가장 높은 봉이어야 한다 — 아니면 깃발 안의 작은 봉우리가
                # 깃대 끝으로 뽑혀 되돌림 50% 한도를 비켜 간다(점검 반영)
                if base <= 0 or float(high[st:t].max()) > tip:
                    continue
                pole = (tip - base) / base
                retrace = (tip - float(fl.min())) / max(tip - base, 1e-9)
            else:
                tip = float(low[t])
                if fl.min() < tip or low[t - 1] < tip:
                    continue
                hi_seg = high[t - POLE_MAX_BARS:t]
                ceil = float(hi_seg.max())
                if not ceil > tip > 0:
                    continue
                near = np.flatnonzero(hi_seg >= ceil - 0.2 * (ceil - tip))
                st = t - POLE_MAX_BARS + int(near[-1])
                if t - st < POLE_MIN_BARS:
                    continue
                base = float(high[st])
                if base <= 0 or float(low[st:t].min()) < tip:
                    continue
                pole = (base - tip) / base
                retrace = (float(fh.max()) - tip) / max(base - tip, 1e-9)
            if pole < POLE_MIN_MOVE or abs(tip - base) < 5 * float(a[t]) or retrace > 0.5:
                continue
            # 깃대 안에서 방향이 곧아야 — 깃대 시작 뒤 반대로 크게 되돌린 적이 없게(깃대의 1/3 이내)
            if s > 0:
                dd = float(np.max(np.maximum.accumulate(high[st:t + 1]) - low[st:t + 1]))
            else:
                dd = float(np.max(high[st:t + 1] - np.minimum.accumulate(low[st:t + 1])))
            if dd > abs(tip - base) / 3:
                continue
            # 두 선은 깃발 안의 작은 봉우리(앞뒤 봉보다 높은 고가)·골짜기에 맞춘다 — 모든 봉의
            # 고가에 맞추면 오르내림의 가운데를 지나, 모이는 모양(페넌트)도 나란하게 나온다
            xs_all = np.arange(t + 1, n)
            hi_pk = [i for i in xs_all if high[i] >= high[i - 1] and (i == n - 1 or high[i] >= high[i + 1])]
            lo_pk = [i for i in xs_all if low[i] <= low[i - 1] and (i == n - 1 or low[i] <= low[i + 1])]
            hx = np.array(hi_pk if len(hi_pk) >= 2 else xs_all, dtype=float)
            lx = np.array(lo_pk if len(lo_pk) >= 2 else xs_all, dtype=float)
            su, bu, ru = _fit_line(hx, high[hx.astype(int)])
            sl, bl, rl = _fit_line(lx, low[lx.astype(int)])
            atr_f = float(np.mean(a[t + 1:]))
            if ru > 0.8 * atr_f or rl > 0.8 * atr_f:
                continue
            # 깃발 안의 봉이 두 선 밖으로 크게(0.6 ATR 넘게) 삐져나오면 선이 구간을 담지 못한다
            if (np.any(fh - (su * xs_all + bu) > 0.6 * atr_f)
                    or np.any((sl * xs_all + bl) - fl > 0.6 * atr_f)):
                continue
            x0, x1 = float(t + 1), float(n - 1)
            w0 = (su * x0 + bu) - (sl * x0 + bl)
            w1 = (su * x1 + bu) - (sl * x1 + bl)
            if w0 <= 0 or w1 <= 0:
                continue
            # 깃발 폭(평균)이 깃대 높이의 절반을 넘으면 '좁은 구간'이 아니다
            if (w0 + w1) / 2 > 0.5 * abs(tip - base):
                continue
            ratio = w1 / w0
            price = float(np.mean(close[t + 1:]))
            nu, nl = su / price * 100, sl / price * 100      # %/봉
            # 깃대 방향으로 오르는(급등 뒤) 구간은 깃발이 아니라 계속 오르는 중이다
            if s * (nu + nl) / 2 > 0.05:
                continue
            # 페넌트: 위 선은 내려오고 아래 선은 올라와 모인다 — 깃대 방향과 상관없이 같은 모양
            # 같은 가격 두 점에 맞춘 수평선의 기울기는 ±1e-12 쯤의 반올림 오차 — 부호로 가르지 않는다
            if ratio < 0.6 and nu <= 1e-9 and nl >= -1e-9:
                kind_shape = "페넌트형"
            elif 0.6 <= ratio <= 1.4:
                kind_shape = "깃발형"
            else:
                continue
            up_now, lo_now = su * x1 + bu, sl * x1 + bl
            tol = 0.25 * float(a[-1])
            if not (lo_now - tol <= close[-1] <= up_now + tol):
                continue

            pole_bars = t - st
            v_pole = _vol_mean(volume, st, t + 1)
            v_flag = _vol_mean(volume, t + 1, n)
            vol_dry = (_down(v_flag / v_pole, 0.6, 1.1)
                       if np.isfinite(v_pole) and np.isfinite(v_flag) else None)
            score, conf = _conformity([
                ("pole_move", 0.80, _up(pole, 0.15, 0.30)),
                ("pole_speed", 0.60, _down(float(pole_bars), 8, 20)),
                ("retrace", 0.70, _down(retrace, 0.25, 0.5)),
                ("line_fit", 0.70, _down(((ru + rl) / 2) / max(atr_f, 1e-9), 0.35, 0.8)),
                ("duration", 0.40, _trap(float(m), 4, 6, 15, 21)),
                ("vol_dryup", 0.70, vol_dry),
            ])
            # '급등·급락'은 과장·권유 문구 거름(photo._BANNED)에 걸리는 말이라 쓰지 않는다
            lead = "크게 오른 뒤" if s > 0 else "크게 내린 뒤"
            kind = f"{lead} {kind_shape}"
            summary = (f"{kind} · 깃대 {pole_bars}거래일 동안 {pole * 100:.0f}% "
                       f"{'오름' if s > 0 else '내림'} · 그 뒤 {m}거래일째 좁은 구간")
            kind_en = (("Flag" if kind_shape == "깃발형" else "Pennant")
                       + (" after a sharp rise" if s > 0 else " after a sharp drop"))
            summary_en = (f"{kind_en} · pole {pole * 100:.0f}% in {pole_bars} sessions · "
                          f"{m} sessions of narrow range since")
            hit = PatternHit(
                pattern="flag", matched=True, score=score,
                summary=summary, summary_en=summary_en,
                detail={"kind": kind, "pole": pole, "pole_bars": pole_bars, "flag_bars": m,
                        "retrace": retrace, "ratio": ratio, "up": s > 0, "conformity": conf},
                overlays=[
                    {"name": "깃발 위쪽 선", "points": [(t + 1, su * x0 + bu), (n - 1, up_now)]},
                    {"name": "깃발 아래쪽 선", "points": [(t + 1, sl * x0 + bl), (n - 1, lo_now)]},
                    {"name": "깃대", "points": [(st, base), (t, tip)]},
                ],
            )
            if best is None or hit.score > best.score:
                best = hit
    return best or PatternHit(pattern="flag", matched=False)


def run_all(bars: dict, index_close: np.ndarray | None = None) -> dict[str, PatternHit]:
    """한 종목의 일봉(bars: 날짜 오름차순 배열 묶음)에 모든 탐지기를 실행."""
    total = len(bars["close"])
    recent = tail(bars, 300) if total > 300 else bars
    ctx = _prep(recent)
    # stage2 는 더 긴 문맥(베이스+30주선 이력)이 필요해 뒤쪽 500봉으로 계산
    ctx_full = _prep(tail(bars, 500)) if total > 300 else ctx
    offset = min(total, 500) - 300 if total > 300 else 0
    hits = {
        "head_shoulders": detect_head_shoulders(ctx, inverse=False),
        "inv_head_shoulders": detect_head_shoulders(ctx, inverse=True),
        "triangle": detect_triangle(ctx),
        "cup_handle": detect_cup_handle(ctx),
        "stage2": detect_stage2_early(ctx_full, index_close),
        "double_top": detect_double(ctx, bottom=False),
        "double_bottom": detect_double(ctx, bottom=True),
        "rectangle": detect_rectangle(ctx),
        "wedge": detect_wedge(ctx),
        "triple_top": detect_triple(ctx, bottom=False),
        "triple_bottom": detect_triple(ctx, bottom=True),
        "downtrend_break": detect_trendline_break(ctx, downtrend=True),
        "uptrend_break": detect_trendline_break(ctx, downtrend=False),
        "flag": detect_flag(ctx),
    }
    # 같은 모양을 두 이름으로 부르지 않는다. 가격이 아니라 봉 위치로 비교한다(원화는 호가 단위라
    # 다른 날 같은 가격이 흔하다). 순서가 중요하다 — 삼중이 헤드앤숄더에 밀려 빠진 뒤에 쌍봉을
    # 정리해야, 보이지도 않는 삼중 때문에 쌍봉까지 사라지지 않는다(점검 반영).
    # 1) 삼중바닥과 역헤드앤숄더는 기준 가격이 달라 같은 세 골을 둘 다 잡는 틈이 있다 — 더 좁은
    #    정의(가운데가 튀어나온 헤드앤숄더)를 남긴다
    for tri, hs in (("triple_top", "head_shoulders"), ("triple_bottom", "inv_head_shoulders")):
        t_hit, h_hit = hits[tri], hits[hs]
        if (t_hit.matched and h_hit.matched
                and set(t_hit.detail.get("peak_idx") or []) == set(h_hit.detail.get("peak_idx") or [])):
            hits[tri] = PatternHit(pattern=tri, matched=False)
    # 2) 쌍봉(쌍바닥)의 봉우리가 하나라도 삼중에 들어 있으면 삼중 쪽만 남긴다
    for tri, dbl in (("triple_top", "double_top"), ("triple_bottom", "double_bottom")):
        t_hit, d_hit = hits[tri], hits[dbl]
        if (t_hit.matched and d_hit.matched
                and set(d_hit.detail.get("peak_idx") or []) & set(t_hit.detail.get("peak_idx") or [])):
            hits[dbl] = PatternHit(pattern=dbl, matched=False)
    # stage2 오버레이 인덱스를 tail(300) 좌표계로 보정
    st = hits["stage2"]
    if st.matched and offset:
        for ov in st.overlays:
            ov["points"] = [(i - offset, v) for i, v in ov["points"] if i - offset >= 0]
    # 오버레이 좌표계 길이를 기록 (차트 좌표 변환용)
    for hit in hits.values():
        hit.detail["_ctx_len"] = len(recent["close"])
    return hits
