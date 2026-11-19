"""반도체 공포탐욕지수 v1(가격 재료만) vs v2(묶음: 추세·변동성·종목 폭·자금 흐름·업황) 비교.

    .venv/bin/python -m research.semi_eval

잣대 (지수 품질. 앞날 수익률 예측이 아니다):
- 바닥·고점 구별(AUC): 앞뒤 30거래일 안의 최저가이면서 1년 고점보다 15% 넘게 빠진 날(바닥)과,
  앞뒤 30거래일 안의 최고가이면서 1년 고점에서 3% 안인 날(고점). 고점 점수 > 바닥 점수인 짝의 비율(1이 만점).
- 바닥 평균·고점 평균: 바닥은 낮을수록, 고점은 높을수록 좋다.
- 하루 출렁임: 하루 점수 변화의 절댓값 평균. 작을수록 덜 흔들린다.
가격 재료가 들어간 지수라 이 잣대에서 가격 재료만 쓴 v1이 유리할 수 있다. 그래도 v2가 비슷하면, 가격 밖의
정보(종목 폭·자금 흐름·업황)를 더하고도 지수의 기본 성질을 잃지 않았다는 뜻이다.
"""
from __future__ import annotations

from datetime import date

from terminal import semi as M

V1 = {"US": ["mom", "dd", "rv", "rsi"], "KR": ["mom", "dd", "rv", "rsi", "foreign"]}


def v1_total(m: dict) -> list[float | None]:
    ks = V1[m["meta"]["key"]]
    return [M.mean([m["score"][k][i] for k in ks]) if all(m["score"][k][i] is not None for k in ks) else None
            for i in range(len(m["dates"]))]


def extremes(closes: list[float], dd: list[float | None], k: int = 30) -> tuple[list[int], list[int]]:
    lows, highs = [], []
    for i in range(k, len(closes) - k):
        w = closes[i - k:i + k + 1]
        if dd[i] is None:
            continue
        if closes[i] == min(w) and dd[i] <= -0.15:
            lows.append(i)
        if closes[i] == max(w) and dd[i] >= -0.03:
            highs.append(i)
    return lows, highs


def auc(hi: list[float], lo: list[float]) -> float | None:
    if not hi or not lo:
        return None
    win = sum((h > l) + 0.5 * (h == l) for h in hi for l in lo)
    return win / (len(hi) * len(lo))


def report(m: dict) -> None:
    chart = M._chart(m["meta"]["chart"], date.today())
    closes = [float(r["closePrice"]) for r in chart]
    t1, t2 = v1_total(m), m["total"]
    ok = [i for i in range(len(closes)) if t1[i] is not None and t2[i] is not None]
    lows, highs = extremes(closes, m["raw"]["dd"])
    lows, highs = [i for i in lows if i in set(ok)], [i for i in highs if i in set(ok)]
    print(f"\n[{m['meta']['name']}] 비교 구간 {m['dates'][ok[0]]}~{m['dates'][ok[-1]]} ({len(ok)}일), 바닥 {len(lows)} · 고점 {len(highs)}")
    for name, t in (("v1", t1), ("v2", t2)):
        jit = M.mean([abs(t[ok[k]] - t[ok[k - 1]]) for k in range(1, len(ok))])
        a = auc([t[i] for i in highs], [t[i] for i in lows])
        print(f"  {name}: AUC {a:.3f} · 바닥 평균 {M.mean([t[i] for i in lows]):.1f} · 고점 평균 {M.mean([t[i] for i in highs]):.1f}"
              f" · 하루 출렁임 {jit:.2f}")
    for d in ("20221013", "20230718", "20240710", "20240805", "20250407", "20251029"):
        if d in m["dates"]:
            i = m["dates"].index(d)
            if t1[i] is not None and t2[i] is not None:
                print(f"    {d}: v1 {t1[i]:.0f} · v2 {t2[i]:.0f}  " +
                      " ".join(f"{M.GROUPS[g][0]} {s[i]:.0f}" for g, s in m["groups"].items() if s[i] is not None))


if __name__ == "__main__":
    us, kr, total = M.build(date.today())
    report(us)
    report(kr)
    print(f"\n지금: 합계 {total[-1][1]:.0f} ({total[-1][0]})")
