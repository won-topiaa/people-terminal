"""차트 패턴 탐지기 시험: 교과서 모양을 숫자로 만들어, 찾아야 할 것은 찾고 아닌 것은 지나치는지 본다.

원본 won-topiaa/ma-radar 의 tests/test_patterns.py (커밋 ce7f8fa) 에서 탐지기(terminal/patterns.py)만 쓰는
시험 78개를 그대로 옮겼다. 원본의 스캐너·공급자 시험 34개는 이 저장소의 스캐너가 달라 옮기지 않았고,
이쪽 스캐너는 tests/test_pattern_scan.py 가 본다. 원본은 pytest 라 시험이 맨 함수다: 맨 아래 load_tests 가 unittest 에 싣는다.
"""
import unittest

import numpy as np

from terminal.patterns import (
    PatternHit,
    detect_cup_handle,
    detect_head_shoulders,
    detect_stage,
    detect_triangle,
    run_all,
    zigzag,
    _prep,
)


def _df(closes, noise_seed=None, volume=None):
    """종가 목록 → 탐지기가 받는 봉 묶음(원본은 DataFrame 을 만들었다)."""
    closes = np.asarray(closes, dtype=float)
    if noise_seed is not None:
        rng = np.random.default_rng(noise_seed)
        closes = closes * (1 + rng.normal(0, 0.002, len(closes)))
    n = len(closes)
    return {
        "date": list(range(n)),
        "open": closes.copy(),
        "high": closes * 1.006,
        "low": closes * 0.994,
        "close": closes,
        "volume": np.asarray(volume, float) if volume is not None else np.full(n, 1000.0),
    }


def _seg(a, b, n):
    return np.linspace(a, b, n, endpoint=False)


# ---------- zigzag ----------

def test_zigzag_alternates_on_sine():
    x = np.arange(300)
    closes = 100 + 10 * np.sin(x / 12)
    ctx = _prep(_df(closes))
    kinds = [k for _, _, k in ctx["pivots"]]
    assert len(kinds) >= 6
    assert all(kinds[i] != kinds[i + 1] for i in range(len(kinds) - 1)), "피벗 미교대"


# ---------- 헤드 앤 숄더 ----------

def _hs_series():
    parts = [
        _seg(100, 100, 30),      # 진입 전 횡보
        _seg(100, 115, 20), _seg(115, 100, 20),   # 왼어깨
        _seg(100, 130, 22), _seg(130, 100, 22),   # 머리
        _seg(100, 114, 20), _seg(114, 99, 20),    # 오른어깨 -> 넥라인 이탈
    ]
    return np.concatenate(parts)


def test_head_shoulders_detected():
    ctx = _prep(_df(_hs_series(), noise_seed=1))
    hit = detect_head_shoulders(ctx)
    assert hit.matched, hit
    assert abs(hit.detail["head"] - 130) < 5
    assert any(ov["name"] == "넥라인" for ov in hit.overlays)


def test_inverse_head_shoulders_detected():
    inv = 200 - _hs_series()   # 상하 반전 (바닥형)
    ctx = _prep(_df(inv, noise_seed=2))
    hit = detect_head_shoulders(ctx, inverse=True)
    assert hit.matched, hit


def test_head_shoulders_rejects_trend():
    ctx = _prep(_df(_seg(100, 200, 250)))
    assert not detect_head_shoulders(ctx).matched


# ---------- 삼각수렴 ----------

def _triangle_series(n=120, kind="sym"):
    x = np.arange(n, dtype=float)
    amp = 12 * (1 - x / n * 0.85)      # 진폭이 좁아짐
    wave = np.sin(x / 7 * np.pi) * amp
    if kind == "sym":
        base = np.full(n, 100.0)
    elif kind == "asc":                # 상승 삼각형: 고점 수평, 저점 상승
        base = 100 + (12 - amp) / 2
        wave = np.sin(x / 7 * np.pi).clip(-1, 1) * amp
    return np.concatenate([np.full(60, 100.0), base + wave])


def test_triangle_detected():
    ctx = _prep(_df(_triangle_series(), noise_seed=3))
    hit = detect_triangle(ctx)
    assert hit.matched, hit
    assert "수렴" in hit.summary or "삼각형" in hit.summary
    assert len(hit.overlays) == 2


def test_triangle_rejects_constant_channel():
    x = np.arange(180)
    closes = 100 + 8 * np.sin(x / 9)   # 진폭 일정한 박스권
    ctx = _prep(_df(closes))
    assert not detect_triangle(ctx).matched


# ---------- 컵 앤 핸들 ----------

def _cup_series():
    x = np.linspace(-1, 1, 120)
    cup = 100 - 25 * (1 - x ** 2)      # 둥근 바닥 (75까지)
    handle = np.concatenate([_seg(100, 94, 10), _seg(94, 98, 10)])
    return np.concatenate([_seg(80, 100, 40), cup, handle])


def test_cup_handle_detected():
    ctx = _prep(_df(_cup_series(), noise_seed=4))
    hit = detect_cup_handle(ctx)
    assert hit.matched, hit
    assert 0.12 <= hit.detail["depth"] <= 0.5
    assert hit.detail["r2"] >= 0.7


def test_cup_handle_rejects_v_bottom():
    v = np.concatenate([
        _seg(80, 100, 40), _seg(100, 70, 15), _seg(70, 100, 15),  # 뾰족한 V
        np.full(20, 98.0),
    ])
    ctx = _prep(_df(v))
    assert not detect_cup_handle(ctx).matched


def test_cup_handle_rejects_wide_v_bottom():
    """넓은 V(길이 80·깊이 25%)는 길이 게이트(30~220)를 통과한다 — 2차
    적합도만으로는 대칭 V 의 r²가 0.94까지 올라가 배제되지 않으므로,
    V-모델 대비 비교로 걸러내야 한다 (O'Neil: 컵은 U자, V자 아님)."""
    wide_v = np.concatenate([
        _seg(80, 100, 40),                       # 진입 전 상승
        _seg(100, 75, 40), _seg(75, 100, 40),    # 넓은 대칭 V (깊이 25%)
        _seg(100, 96, 12), _seg(96, 98, 12),     # 얕은 핸들
    ])
    ctx = _prep(_df(wide_v, noise_seed=44))
    assert not detect_cup_handle(ctx).matched, "넓은 V가 둥근 컵으로 오탐됨"


def test_inv_hs_deep_head_symmetric_shoulders_detected():
    """머리가 깊은 역H&S에서 어깨 대칭도 넥라인 기준으로 재야 한다.

    넥라인 100·머리 60·어깨 78/82(간격 4)는 넥라인 대비 4%로 대칭 조건
    (5% 이내)을 만족한다. 머리(60)를 분모로 쓰면 6.7%가 되어, 정형과
    거울상인 같은 기하가 부당하게 탈락한다."""
    parts = [
        _seg(100, 78, 22), _seg(78, 100, 22),   # 왼어깨(78) -> 넥라인
        _seg(100, 60, 26), _seg(60, 100, 26),   # 깊은 머리(60) -> 넥라인
        _seg(100, 82, 22), _seg(82, 96, 14),    # 오른어깨(82) -> 넥라인 이탈
    ]
    ctx = _prep(_df(np.concatenate(parts), noise_seed=45))
    hit = detect_head_shoulders(ctx, inverse=True)
    assert hit.matched, "넥라인 대비 4% 대칭인데 머리 깊이 때문에 탈락하면 안 됨"


# ---------- 와인스타인 단계 ----------

def test_stage2_uptrend():
    closes = np.concatenate([np.full(150, 100.0), _seg(100, 180, 200)])
    hit = detect_stage(_prep(_df(closes, noise_seed=5)))
    assert hit.matched and hit.detail["stage"] == 2, hit.summary


def test_stage4_downtrend():
    closes = np.concatenate([np.full(150, 100.0), _seg(100, 55, 200)])
    hit = detect_stage(_prep(_df(closes, noise_seed=6)))
    assert hit.matched and hit.detail["stage"] == 4, hit.summary


def test_stage3_topping_after_rise():
    x = np.arange(120)
    closes = np.concatenate([
        _seg(100, 200, 200),                       # 큰 상승
        200 + 6 * np.sin(x / 6),                   # 150일선 주변 횡보 난타
    ])
    hit = detect_stage(_prep(_df(closes, noise_seed=7)))
    assert hit.matched and hit.detail["stage"] in (2, 3), hit.summary


def test_stage_insufficient_data():
    hit = detect_stage(_prep(_df(np.full(100, 100.0))))
    assert not hit.matched


# ---------- 와인스타인 초기 2단계 ----------

def _stage2_series(rally_to=118.0, breakout_volume=3000.0, rally_len=40):
    """하락 -> 1단계 베이스 박스 -> 거래량 실린 돌파 -> 초기 상승."""
    decline = _seg(120, 100, 150)
    rng = np.random.default_rng(11)
    base = 102 + 2 * np.sin(np.arange(130) / 5) + rng.normal(0, 0.3, 130)
    rally = np.linspace(base.max() + 4, rally_to, rally_len)  # 베이스 상단 위로 점프
    closes = np.concatenate([decline, base, rally])
    volume = np.full(len(closes), 1000.0)
    volume[len(decline) + len(base):len(decline) + len(base) + 5] = breakout_volume
    return closes, volume


def test_stage2_early_detected():
    from terminal.patterns import detect_stage2_early

    closes, volume = _stage2_series()
    hit = detect_stage2_early(_prep(_df(closes, volume=volume)))
    assert hit.matched, hit.summary
    assert hit.detail["vol_ratio"] >= 1.3
    assert hit.detail["ext"] <= 0.25
    assert any("베이스" in ov["name"] for ov in hit.overlays)


def test_stage2_rejects_no_volume():
    """돌파 거래량이 베이스 평균 수준이면 와인스타인 기준 미달."""
    from terminal.patterns import detect_stage2_early

    closes, _ = _stage2_series(breakout_volume=1000.0)
    volume = np.full(len(closes), 1000.0)
    hit = detect_stage2_early(_prep(_df(closes, volume=volume)))
    assert not hit.matched


def test_stage2_rejects_extended():
    """돌파 후 +25% 를 넘어 이미 확장된 종목은 '초기'가 아님 (추격 배제)."""
    from terminal.patterns import detect_stage2_early

    closes, volume = _stage2_series(rally_to=150.0)
    hit = detect_stage2_early(_prep(_df(closes, volume=volume)))
    assert not hit.matched


def test_stage2_relative_strength_bonus():
    from terminal.patterns import detect_stage2_early

    closes, volume = _stage2_series()
    flat_index = np.full(300, 1000.0)
    hit = detect_stage2_early(_prep(_df(closes, volume=volume)), index_close=flat_index)
    assert hit.matched
    assert "RS" in hit.summary


# ---------- run_all / 스캐너 통합 ----------

def test_run_all_returns_all_patterns():
    df = _df(_cup_series(), noise_seed=8)
    hits = run_all(df)
    assert set(hits.keys()) == {
        "head_shoulders", "inv_head_shoulders", "triangle", "cup_handle", "stage2",
        "double_top", "double_bottom", "rectangle", "wedge",
        "triple_top", "triple_bottom", "downtrend_break", "uptrend_break", "flag",
    }
    for hit in hits.values():
        assert isinstance(hit, PatternHit)
        assert "_ctx_len" in hit.detail


# ---------- 강화 회귀 테스트 (v4 하드닝) ----------

def test_stage2_nan_volume_no_crash():
    """거래량이 전부 NaN 이어도 죽지 않고 '매칭 없음'으로 처리한다."""
    from terminal.patterns import detect_stage2_early

    closes, _ = _stage2_series()
    volume = np.full(len(closes), np.nan)
    hit = detect_stage2_early(_prep(_df(closes, volume=volume)))
    assert not hit.matched


def test_stage2_sparse_nan_volume_still_detected():
    """베이스 구간에 NaN 거래량이 며칠 섞여도 정상 돌파는 살아남는다."""
    from terminal.patterns import detect_stage2_early

    closes, volume = _stage2_series()
    volume[160:170] = np.nan  # 베이스 중간 열흘 결측
    hit = detect_stage2_early(_prep(_df(closes, volume=volume)))
    assert hit.matched, hit.summary


def test_hs_summary_states_prices_only():
    """카드 요약은 가격만 — '천장·바닥 머리'(앞날로 읽힘)와 '어깨 대칭 N점'(평가 점수로 읽힘)은 뺐다."""
    ctx = _prep(_df(_hs_series(), noise_seed=1))
    hit = detect_head_shoulders(ctx)
    assert hit.matched
    assert hit.summary.startswith("머리 ") and "두 어깨" in hit.summary, hit.summary
    for word in ("천장", "바닥", "점 ·", "대칭"):
        assert word not in hit.summary, hit.summary


# ---------- 정석 부합도 (0~100) 채점 ----------

def test_conformity_membership_shapes():
    """사다리꼴/램프 멤버십: 이상 밴드 1.0, poor 경계 밖 0, 사이 선형, NaN→None."""
    from terminal.patterns import _down, _trap, _up

    # 사다리꼴: poor_lo=0, ideal=[2,4], poor_hi=6
    assert _trap(3.0, 0, 2, 4, 6) == 1.0          # 이상 밴드 안
    assert _trap(1.0, 0, 2, 4, 6) == 0.5          # 상승 램프 중간
    assert _trap(5.0, 0, 2, 4, 6) == 0.5          # 하강 램프 중간
    assert _trap(-1.0, 0, 2, 4, 6) == 0.0         # 경계 밖
    assert _trap(7.0, 0, 2, 4, 6) == 0.0
    assert _trap(float("nan"), 0, 2, 4, 6) is None  # 측정 불가
    # 단조 램프
    assert _up(2.0, 1.0, 2.0) == 1.0 and _up(1.5, 1.0, 2.0) == 0.5
    assert _up(0.5, 1.0, 2.0) == 0.0 and _up(float("nan"), 1, 2) is None
    assert _down(0.5, 0.5, 1.0) == 1.0 and _down(0.75, 0.5, 1.0) == 0.5
    assert _down(1.2, 0.5, 1.0) == 0.0


def test_conformity_aggregation_gates_single_flaw():
    """합산 규칙: 치명적 결함 하나(0점 차원)는 산술평균보다 점수를 크게
    끌어내려야 한다 (기하 성분 — 패턴은 전 요건 동시 충족 게슈탈트)."""
    from terminal.patterns import _conformity

    perfect, _ = _conformity([("a", 1.0, 1.0), ("b", 1.0, 1.0), ("c", 1.0, 1.0)])
    assert perfect == 100.0
    flawed, _ = _conformity([("a", 1.0, 1.0), ("b", 1.0, 1.0), ("c", 1.0, 0.0)])
    arith_only = 100 * (2 / 3)
    assert flawed < arith_only - 10, f"결함이 평균에 묻힘: {flawed} vs {arith_only}"
    # 경계: 0~100 를 벗어나지 않는다
    assert 0.0 <= flawed <= 100.0


def test_conformity_renormalizes_missing_dims():
    """측정 불가(None) 차원은 0 벌점이 아니라 제외 + 가중치 재정규화 —
    거래량 데이터가 없는 종목이 결함 취급을 받으면 안 된다."""
    from terminal.patterns import _conformity

    with_missing, detail = _conformity(
        [("geo", 1.0, 0.8), ("vol", 1.0, None), ("sym", 1.0, 0.8)])
    no_missing, _ = _conformity([("geo", 1.0, 0.8), ("sym", 1.0, 0.8)])
    assert with_missing == no_missing, "None 차원이 점수에 영향을 줌"
    assert "vol" not in detail and detail["_coverage"] < 1.0
    # 전부 측정 불가면 0점 (신뢰할 근거 없음)
    empty, d = _conformity([("a", 1.0, None)])
    assert empty == 0.0 and d == {}


def test_pattern_scores_bounded_0_100():
    """모든 탐지 결과의 score 는 정석 부합도 0~100 범위."""
    from terminal.patterns import detect_stage2_early

    hits = []
    hits.append(detect_head_shoulders(_prep(_df(_hs_series(), noise_seed=1))))
    hits.append(detect_head_shoulders(
        _prep(_df(200 - _hs_series(), noise_seed=2)), inverse=True))
    hits.append(detect_triangle(_prep(_df(_triangle_series(), noise_seed=3))))
    hits.append(detect_cup_handle(_prep(_df(_cup_series(), noise_seed=4))))
    closes, volume = _stage2_series()
    hits.append(detect_stage2_early(_prep(_df(closes, volume=volume))))
    for hit in hits:
        assert hit.matched, hit
        assert 0.0 <= hit.score <= 100.0, f"{hit.pattern}: {hit.score}"
        assert "conformity" in hit.detail, "채점 세부 내역이 없음"
        conf = hit.detail["conformity"]
        assert 0.0 < conf.get("_coverage", 0) <= 1.0
        for k, v in conf.items():
            if k != "_coverage":
                assert 0.0 <= v <= 1.0, f"{hit.pattern}.{k}={v}"


def test_hs_textbook_volume_ranks_higher():
    """거래량 정석(왼어깨>머리>오른어깨 감소)이 거꾸로(오른어깨로 증가)보다
    높은 부합도를 받아야 한다 — Bulkowski 의 핵심 품질 신호."""
    closes = _hs_series()
    n = len(closes)
    declining = np.linspace(3000, 600, n)   # 교과서: 오른쪽으로 갈수록 마름
    rising = np.linspace(600, 3000, n)      # 경고: 오른어깨로 거래량 증가
    hit_good = detect_head_shoulders(
        _prep(_df(closes, noise_seed=1, volume=declining)))
    hit_bad = detect_head_shoulders(
        _prep(_df(closes, noise_seed=1, volume=rising)))
    assert hit_good.matched and hit_bad.matched
    assert hit_good.score > hit_bad.score, (
        f"감소 거래량 {hit_good.score} <= 증가 거래량 {hit_bad.score}")
    assert hit_good.detail["conformity"]["vol_trend"] > \
        hit_bad.detail["conformity"]["vol_trend"]


def test_triangle_volume_contraction_ranks_higher():
    """수렴하며 거래량이 마르는 삼각형(교과서, ~86%)이 거래량이 늘어나는
    삼각형(경고 신호)보다 높은 부합도를 받아야 한다."""
    closes = _triangle_series()
    n = len(closes)
    drying = np.linspace(2500, 700, n)
    swelling = np.linspace(700, 2500, n)
    hit_good = detect_triangle(_prep(_df(closes, noise_seed=3, volume=drying)))
    hit_bad = detect_triangle(_prep(_df(closes, noise_seed=3, volume=swelling)))
    assert hit_good.matched and hit_bad.matched
    assert hit_good.score > hit_bad.score


def test_stage2_stronger_breakout_volume_scores_higher():
    """돌파 거래량 3배(와인스타인 교과서 초과)가 1.4배(최소 통과)보다
    높은 부합도 — 다른 조건이 같을 때 거래량 확증이 순위를 가른다."""
    from terminal.patterns import detect_stage2_early

    closes, strong_vol = _stage2_series(breakout_volume=3000.0)
    _, weak_vol = _stage2_series(breakout_volume=1400.0)
    hit_strong = detect_stage2_early(_prep(_df(closes, volume=strong_vol)))
    hit_weak = detect_stage2_early(_prep(_df(closes, volume=weak_vol)))
    assert hit_strong.matched and hit_weak.matched
    assert hit_strong.score > hit_weak.score
    assert hit_strong.detail["conformity"]["breakout_vol"] > \
        hit_weak.detail["conformity"]["breakout_vol"]


def test_cup_handle_volume_dryup_ranks_higher():
    """핸들에서 거래량이 마르는 컵(오닐: 매도 소진)이 핸들에서 거래량이
    급증하는 컵(분산 경고)보다 높은 부합도를 받아야 한다."""
    closes = _cup_series()
    n = len(closes)
    dry = np.full(n, 1000.0); dry[-20:] = 400.0     # 핸들 거래량 마름
    churn = np.full(n, 1000.0); churn[-20:] = 1600.0  # 핸들 거래량 급증
    hit_dry = detect_cup_handle(_prep(_df(closes, noise_seed=4, volume=dry)))
    hit_churn = detect_cup_handle(_prep(_df(closes, noise_seed=4, volume=churn)))
    assert hit_dry.matched and hit_churn.matched
    assert hit_dry.score > hit_churn.score


def test_hs_no_throwback_scores_full_for_clean_runaway():
    """이탈 후 되돌림 없이 쭉 멀어진 정석 패턴은 no_throwback 만점(≈1.0) —
    이탈봉 자체의 종가 마진에 점수가 고정되던 왜곡의 회귀 테스트."""
    # 이탈(넥라인 ~100 아래) 뒤 5% 룰 안에서 계속 하락 (되돌림 없음) — 첫
    # 이탈-후 봉부터 넥라인에서 0.5 ATR 이상 떨어져 있어야 만점 밴드에 든다
    closes = np.concatenate([_hs_series(), _seg(98.6, 95.4, 6)])
    hit = detect_head_shoulders(_prep(_df(closes)))
    assert hit.matched and hit.detail["since"] is not None and "마감" in hit.detail["state"]
    conf = hit.detail["conformity"]
    assert conf.get("no_throwback", 0) >= 0.9, conf


def test_hs_no_throwback_unmeasurable_on_break_day():
    """이탈 당일(이탈 후 관찰 봉 없음)은 되돌림을 잴 수 없다 — 채점에서
    제외(None)돼야 하며 0점 벌점으로 잡히면 안 된다."""
    hit = detect_head_shoulders(_prep(_df(_hs_series())))  # 마지막 봉이 첫 이탈
    assert hit.matched and hit.detail["since"] == 0 and hit.detail["state"].endswith("최근 거래일")
    assert "no_throwback" not in hit.detail["conformity"]


def test_cup_confirmed_breakout_not_penalized():
    """테두리 돌파가 '완료'된 교과서 컵(돌파 거래량 급증)이 돌파 전 후보보다
    낮게 랭크되면 안 된다 — 돌파 급등봉이 핸들 창에 섞여 핸들 마름/하향
    점수를 깎던 자기모순의 회귀 테스트."""
    pre = _cup_series()                       # 돌파 전 (테두리 ~100 근접)
    post = np.concatenate([pre, [100.8, 102.2, 103.5]])  # 테두리 돌파 (+5% 이내)
    vol_pre = np.full(len(pre), 1000.0)
    vol_post = np.full(len(post), 1000.0)
    vol_post[-3:] = 3500.0                    # 돌파 거래량 3.5배 (오닐 교과서)
    hit_pre = detect_cup_handle(_prep(_df(pre, volume=vol_pre)))
    hit_post = detect_cup_handle(_prep(_df(post, volume=vol_post)))
    assert hit_pre.matched and hit_post.matched
    conf_pre, conf_post = hit_pre.detail["conformity"], hit_post.detail["conformity"]
    # 핸들 품질(마름)은 돌파 '이전' 창으로만 재므로 두 변형이 같아야 한다
    assert conf_post.get("handle_vol") == conf_pre.get("handle_vol"), (conf_pre, conf_post)
    # 돌파 거래량 확증은 만점으로 반영
    assert conf_post.get("breakout_vol") == 1.0
    # 확증된 돌파가 미확증 후보보다 낮게 랭크되지 않는다
    assert hit_post.score >= hit_pre.score, (hit_pre.score, hit_post.score)


# ---------- 패턴 이탈(무효화) 자동 탈락 기준 ----------

def test_hs_dropped_after_deep_breakdown():
    """넥라인 붕괴 후 5% 넘게 진행된 H&S 는 신호 소진으로 탈락.

    근거: 5% 룰 + 되돌림은 넥라인 부근까지 (Bulkowski 2005),
    패턴 정보력은 완성 직후에 집중 (Lo·Mamaysky·Wang 2000).
    """
    fallen = np.concatenate([_hs_series(), _seg(99, 88, 30)])  # 넥라인 -10%+
    ctx = _prep(_df(fallen, noise_seed=21))
    assert not detect_head_shoulders(ctx).matched


def test_inv_hs_dropped_after_deep_breakout():
    """넥라인 위로 5% 넘게 오른 역H&S 는 진입 신호 소진으로 탈락."""
    inv = 200 - np.concatenate([_hs_series(), _seg(99, 88, 30)])
    ctx = _prep(_df(inv, noise_seed=22))
    assert not detect_head_shoulders(ctx, inverse=True).matched


def test_hs_still_valid_near_neckline():
    """넥라인 부근(±5~6%)에 있는 패턴은 계속 유효해야 한다 (탈락 기준 과잉 방지)."""
    ctx = _prep(_df(_hs_series(), noise_seed=1))  # 끝값 ~99, 넥라인 ~100
    assert detect_head_shoulders(ctx).matched


def test_hs_busted_when_price_above_head():
    """종가가 머리를 넘어 회복하면 패턴 무효 (busted — Bulkowski 2005)."""
    busted = np.concatenate([_hs_series(), _seg(99, 134, 40)])  # 머리(130) 위로
    ctx = _prep(_df(busted, noise_seed=26))
    assert not detect_head_shoulders(ctx).matched


def test_triangle_dropped_at_apex():
    """돌파 없이 꼭짓점까지 수렴해 버린 삼각형은 탈락.

    근거: 돌파는 평균적으로 꼭짓점까지 73~75% 지점에서 발생, 꼭짓점에
    닿도록 못 뚫으면 실패 경향 (Bulkowski 2005).
    """
    base = _triangle_series()
    tail = 100 + 0.5 * np.sin(np.arange(40) / 7 * np.pi)  # 사실상 꼭짓점 도달
    ctx = _prep(_df(np.concatenate([base, tail]), noise_seed=23))
    assert not detect_triangle(ctx).matched


def test_triangle_dropped_after_breakout():
    """추세선 밖으로 1 ATR 넘게 이탈(돌파 완료)한 종목은 수렴 후보에서 탈락."""
    brk = _seg(100, 118, 12)  # 상방 돌파 후 상승 진행
    ctx = _prep(_df(np.concatenate([_triangle_series(), brk]), noise_seed=24))
    assert not detect_triangle(ctx).matched


def test_cup_handle_dropped_after_handle_collapse():
    """핸들이 컵 깊이의 절반/15% 넘게 무너지면 무효 (O'Neil 핸들 규칙)."""
    collapsed = np.concatenate([_cup_series(), _seg(98, 84, 15)])  # 핸들 붕괴
    ctx = _prep(_df(collapsed, noise_seed=25))
    assert not detect_cup_handle(ctx).matched


def test_cup_handle_dropped_when_extended_above_rim():
    """테두리 +5% 를 넘어 이미 상승한 종목은 추격 구간이라 탈락 (O'Neil)."""
    extended = np.concatenate([_cup_series(), _seg(98, 112, 15)])  # 테두리 +12%
    ctx = _prep(_df(extended, noise_seed=27))
    assert not detect_cup_handle(ctx).matched


def test_stage2_dropped_after_failed_breakout():
    """돌파 후 돌파선 아래로 크게 되밀리면 실패 돌파로 탈락 (와인스타인)."""
    from terminal.patterns import detect_stage2_early

    closes, volume = _stage2_series()
    end = closes[-1]
    closes2 = np.concatenate([closes, _seg(end, end * 0.80, 30)])  # 30주선 아래로
    volume2 = np.concatenate([volume, np.full(30, 1000.0)])
    hit = detect_stage2_early(_prep(_df(closes2, volume=volume2)))
    assert not hit.matched


def test_inv_hs_band_measured_from_neckline():
    """5% 소진 밴드는 돌파가(넥라인) 기준으로 재야 한다 (Bulkowski 5% 룰).

    머리가 깊은 역H&S에서 머리 가격을 분모로 쓰면 밴드가 비정상적으로
    좁아져(예: 머리 60·넥라인 100이면 5%가 실제로는 3%), 넥라인 +4%의
    멀쩡한 진입 후보가 부당하게 탈락한다.
    """
    parts = [
        _seg(100, 80, 25), _seg(80, 100, 25),   # 왼어깨(80) -> 넥라인(100)
        _seg(100, 60, 30), _seg(60, 100, 30),   # 깊은 머리(60) -> 넥라인(100)
        _seg(100, 82, 25), _seg(82, 104, 25),   # 오른어깨(82) -> 넥라인 +4%
    ]
    ctx = _prep(_df(np.concatenate(parts), noise_seed=28))
    hit = detect_head_shoulders(ctx, inverse=True)
    assert hit.matched, "넥라인 +4%는 5% 밴드 안 — 머리 깊이 때문에 탈락하면 안 됨"


def test_hs_dropped_when_completed_long_ago():
    """넥라인 이탈(완성) 후 10봉 넘게 지난 패턴은 신호 소진으로 탈락.

    현재 거리만 보는 무기억 판정이면 완성 후 넥라인 근처에서 횡보만 해도
    계속 목록에 남는다 — 완성 '시점' 추적으로 걸러야 한다
    (Lo·Mamaysky·Wang 2000 completion · Bulkowski 되돌림 ~10일).
    """
    stale = np.concatenate([_hs_series(), np.full(30, 97.0)])  # 완성 후 30봉 횡보
    ctx = _prep(_df(stale, noise_seed=31))
    assert not detect_head_shoulders(ctx).matched


def test_hs_dropped_after_recovery_above_neckline():
    """완성 후 종가가 넥라인 위(몸통 쪽)로 2% 넘게 회복하면 실패 돌파로 탈락.

    스크린샷 사례(BDX·ECL·NRG): 넥라인이 무너졌다가 가격이 회복해 밴드에
    재진입 — 되돌림(throwback)은 넥라인 부근까지가 정상이므로 그 이상의
    회복은 무효로 본다 (Bulkowski 2005).
    """
    recovered = np.concatenate([_hs_series(), _seg(99, 104, 8)])  # 넥라인 +4%
    ctx = _prep(_df(recovered, noise_seed=32))
    assert not detect_head_shoulders(ctx).matched


def test_hs_fresh_breakdown_reports_state():
    """방금 완성된 패턴은 유효하고, 요약에 이탈 경과가 표시된다."""
    ctx = _prep(_df(_hs_series(), noise_seed=1))
    hit = detect_head_shoulders(ctx)
    assert hit.matched
    st = hit.detail["state"]
    assert st == "넥라인 근처" or st.startswith("넥라인 아래에서 마감 · "), st
    assert (hit.detail["since"] is None) == (st == "넥라인 근처")


def test_cup_handle_detects_slow_shallow_cup():
    """완만하게 내려가는 얕은 컵(깊이 13%·길이 200)도 문서화된 범위
    (깊이 12~50%, 길이 30~220) 안이므로 탐지돼야 한다.

    오른쪽 테두리를 '테두리 +20봉 뒤 첫 95% 교차'로 찾으면, 하락이 끝나기
    전의 가짜 회복점에 걸려 길이 미달로 영영 탐지되지 않는다 — 바닥(argmin)
    이후에서 찾아야 한다.
    """
    x = np.linspace(-1, 1, 200)
    cup = 100 - 13 * (1 - x ** 2)
    handle = np.concatenate([_seg(100, 96, 12), _seg(96, 98.5, 12)])
    closes = np.concatenate([_seg(85, 100, 40), cup, handle])
    ctx = _prep(_df(closes, noise_seed=33))
    assert detect_cup_handle(ctx).matched


def test_every_pattern_summary_has_english_twin():
    """요약문을 새로 추가할 때 영문판을 빠뜨리면 영어 모드 카드에 한국어가
    그대로 새어 나온다 — 숫자가 끼워진 문장이라 프런트에서 번역할 수 없다.
    PatternHit(summary=...) 가 있으면 summary_en 도 반드시 함께 있어야 한다."""
    import ast
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "terminal" / "patterns.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    missing = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "PatternHit"):
            continue
        kw = {k.arg for k in node.keywords}
        if "summary" in kw and "summary_en" not in kw:
            missing.append(node.lineno)
    assert not missing, f"summary_en 이 빠진 PatternHit (줄 번호): {missing}"

    # 영문 요약 리터럴에 한글이 섞여 있지 않은지도 확인
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "PatternHit"):
            continue
        for k in node.keywords:
            if k.arg != "summary_en":
                continue
            text = ast.unparse(k.value)
            assert not re.search(r"[가-힣]", text), f"영문 요약에 한글: {text[:80]}"


# ---------- 쌍봉 / 쌍바닥 · 박스권 · 쐐기 ----------

from terminal.patterns import detect_double, detect_rectangle, detect_wedge  # noqa: E402


def _double_top_series():
    return np.concatenate([
        _seg(100, 100, 40),                       # 진입 전 횡보
        _seg(100, 130, 25), _seg(130, 112, 20),   # 첫 봉우리 → 골(넥라인 112)
        _seg(112, 129, 20), _seg(129, 110, 16),   # 두 번째 봉우리 → 넥라인 이탈
    ])


def _zigzag_between(lo_fn, hi_fn, n, half=12, start_low=True):
    """lo_fn(t)·hi_fn(t) 두 선 사이를 half 봉마다 오가는 톱니 — 선 패턴 합성용."""
    out = []
    at_low = start_low
    t = 0
    while t < n:
        a = lo_fn(t) if at_low else hi_fn(t)
        b = hi_fn(t + half) if at_low else lo_fn(t + half)
        out.append(_seg(a, b, half))
        at_low = not at_low
        t += half
    return np.concatenate(out)[:n]


def test_double_top_detected():
    hit = detect_double(_prep(_df(_double_top_series(), noise_seed=11)))
    assert hit.matched, hit
    assert hit.pattern == "double_top"
    assert abs(hit.detail["neckline"] - 112) < 3
    assert hit.detail["since"] is not None           # 넥라인 이탈까지 완성
    assert "쌍봉" in hit.summary and "넥라인" in hit.summary


def test_double_bottom_detected():
    hit = detect_double(_prep(_df(250 - _double_top_series(), noise_seed=12)), bottom=True)
    assert hit.matched, hit
    assert hit.pattern == "double_bottom"
    assert "쌍바닥" in hit.summary


def test_double_top_rejects_unequal_peaks():
    closes = np.concatenate([
        _seg(100, 100, 40), _seg(100, 130, 25), _seg(130, 112, 20),
        _seg(112, 120, 20), _seg(120, 110, 16),       # 두 번째가 8% 낮다
    ])
    assert not detect_double(_prep(_df(closes, noise_seed=13))).matched


def test_double_top_rejects_busted():
    # 넥라인을 깼다가 첫 봉우리 위로 다시 올라가면 무효
    closes = np.concatenate([_double_top_series(), _seg(110, 135, 10)])
    assert not detect_double(_prep(_df(closes, noise_seed=14))).matched


def test_rectangle_detected():
    closes = np.concatenate([
        _seg(90, 100, 20),
        _zigzag_between(lambda t: 100.0, lambda t: 115.0, 120),
    ])
    hit = detect_rectangle(_prep(_df(closes, noise_seed=15)))
    assert hit.matched, hit
    assert 99 < hit.detail["bottom"] < 102 and 113 < hit.detail["top"] < 116
    assert 0.0 <= hit.detail["pos"] <= 1.1
    assert "박스권" in hit.summary


def test_rectangle_rejects_triangle_and_triangle_rejects_rectangle():
    assert not detect_rectangle(_prep(_df(_triangle_series(), noise_seed=16))).matched
    closes = np.concatenate([
        _seg(90, 100, 20),
        _zigzag_between(lambda t: 100.0, lambda t: 115.0, 120),
    ])
    assert not detect_triangle(_prep(_df(closes, noise_seed=17))).matched


def test_rising_wedge_detected():
    closes = np.concatenate([
        _seg(80, 90, 20),
        _zigzag_between(lambda t: 90 + 0.22 * t, lambda t: 112 + 0.12 * t, 120),
    ])
    hit = detect_wedge(_prep(_df(closes, noise_seed=18)))
    assert hit.matched, hit
    assert hit.detail["kind"].startswith("상승 쐐기")
    # 같은 모양을 삼각수렴이 잡으면 안 된다 (두 선이 같은 방향)
    assert not detect_triangle(_prep(_df(closes, noise_seed=18))).matched


def test_falling_wedge_detected():
    closes = np.concatenate([
        _seg(170, 160, 20),
        _zigzag_between(lambda t: 138 - 0.12 * t, lambda t: 160 - 0.22 * t, 120),
    ])
    hit = detect_wedge(_prep(_df(closes, noise_seed=19)))
    assert hit.matched, hit
    assert hit.detail["kind"].startswith("하락 쐐기")


def test_wedge_rejects_parallel_channel():
    closes = np.concatenate([
        _seg(80, 90, 20),
        _zigzag_between(lambda t: 90 + 0.2 * t, lambda t: 105 + 0.2 * t, 120),
    ])
    assert not detect_wedge(_prep(_df(closes, noise_seed=20))).matched


def test_new_patterns_scores_bounded_and_run_all_has_them():
    hits = [
        detect_double(_prep(_df(_double_top_series(), noise_seed=21))),
        detect_double(_prep(_df(250 - _double_top_series(), noise_seed=22)), bottom=True),
        detect_rectangle(_prep(_df(np.concatenate([
            _seg(90, 100, 20), _zigzag_between(lambda t: 100.0, lambda t: 115.0, 120)]),
            noise_seed=23))),
        detect_wedge(_prep(_df(np.concatenate([
            _seg(80, 90, 20),
            _zigzag_between(lambda t: 90 + 0.22 * t, lambda t: 112 + 0.12 * t, 120)]),
            noise_seed=24))),
    ]
    for hit in hits:
        assert hit.matched, hit
        assert 0.0 <= hit.score <= 100.0
        conf = hit.detail["conformity"]
        assert 0.0 < conf["_coverage"] <= 1.0
        for k, v in conf.items():
            if k != "_coverage":
                assert 0.0 <= v <= 1.0, f"{hit.pattern}.{k}={v}"
    keys = set(run_all(_df(_double_top_series(), noise_seed=25)).keys())
    assert {"double_top", "double_bottom", "rectangle", "wedge"} <= keys


def test_px_keeps_cents_for_cheap_prices():
    from terminal.patterns import _px
    assert _px(3.456) == "3.46"
    assert _px(123456.7) == "123,457"


# ---------- 삼중천장·삼중바닥 · 추세선 돌파·이탈 · 깃발형 ----------

from terminal.patterns import (  # noqa: E402
    PATTERN_KEYS,
    detect_flag,
    detect_trendline_break,
    detect_triple,
)


def _downtrend_series(break_now=True, early_poke=False):
    """하락 추세선 L(i) 에 봉우리 4번이 닿고(고가 = 선), 골은 선보다 12~14% 아래.
    break_now 면 마지막 20봉이 선 위로 올라선다."""
    L = lambda i: 150 - 0.15 * (i - 40)          # noqa: E731
    parts = [_seg(120, 150 / 1.006, 40)]
    peaks = [40, 90, 140, 190]
    for a, b in zip(peaks, peaks[1:]):
        mid = (a + b) // 2
        top_mid = L(mid) * (1.03 if (early_poke and a == 90) else 0.86)
        parts.append(_seg(L(a) / 1.006, top_mid, mid - a))
        parts.append(_seg(top_mid, L(b) / 1.006, b - mid))
    last = peaks[-1]
    parts.append(_seg(L(last) / 1.006, L(last + 25) * 0.88, 25))
    end = L(last + 44) * (1.02 if break_now else 0.97)
    parts.append(_seg(L(last + 25) * 0.88, end, 20))
    return np.concatenate(parts)


def test_downtrend_break_detected():
    hit = detect_trendline_break(_prep(_df(_downtrend_series(), noise_seed=31)))
    assert hit.matched, hit
    assert hit.pattern == "downtrend_break"
    assert hit.detail["touches"] >= 3 and hit.detail["since"] <= 10
    assert hit.overlays[0]["name"] == "하락 추세선"
    assert "하락 추세선" in hit.summary and "위에서 마감 · " in hit.summary
    assert "0봉" not in hit.summary and "봉 전" not in hit.summary
    # 선의 두 끝: 시작(첫 봉우리 고가) > 지금 선 — 내려가는 선
    (i0, v0), (i1, v1) = hit.overlays[0]["points"]
    assert i0 < i1 and v0 > v1


def test_downtrend_break_needs_a_close_above_the_line():
    assert not detect_trendline_break(
        _prep(_df(_downtrend_series(break_now=False), noise_seed=31))).matched


def test_downtrend_break_rejects_line_already_broken_earlier():
    # 두 번째·세 번째 봉우리 사이에 이미 선 위에서 마감한 적이 있으면 그 선은 예전에 깨진 선이다
    assert not detect_trendline_break(
        _prep(_df(_downtrend_series(early_poke=True), noise_seed=31))).matched


def test_uptrend_break_is_the_mirror():
    hit = detect_trendline_break(_prep(_df(300 - _downtrend_series(), noise_seed=32)),
                                 downtrend=False)
    assert hit.matched, hit
    assert hit.pattern == "uptrend_break" and "상승 추세선" in hit.summary
    assert not detect_trendline_break(
        _prep(_df(_downtrend_series(), noise_seed=31)), downtrend=False).matched


def test_downtrend_break_dropped_when_far_past_the_line():
    closes = np.concatenate([_downtrend_series(), _seg(135, 150, 6)])   # 선보다 10% 넘게 위
    assert not detect_trendline_break(_prep(_df(closes, noise_seed=33))).matched


def _triple_top_series():
    return np.concatenate([
        _seg(100, 100, 40), _seg(100, 130, 25), _seg(130, 112, 20),
        _seg(112, 129.5, 20), _seg(129.5, 111.5, 20), _seg(111.5, 130.5, 20), _seg(130.5, 114, 14),
    ])


def test_triple_top_detected_and_double_top_yields():
    df = _df(_triple_top_series(), noise_seed=33)
    hit = detect_triple(_prep(df))
    assert hit.matched, hit
    assert hit.pattern == "triple_top" and len(hit.detail["peaks"]) == 3
    assert abs(hit.detail["neckline"] - 111.5) < 3
    assert "삼중천장" in hit.summary
    # 마지막 두 봉우리는 쌍봉으로도 잡히지만 run_all 은 같은 모양을 두 이름으로 부르지 않는다
    assert detect_double(_prep(df)).matched
    hits = run_all(df)
    assert hits["triple_top"].matched and not hits["double_top"].matched


def test_triple_bottom_detected():
    hit = detect_triple(_prep(_df(250 - _triple_top_series(), noise_seed=34)), bottom=True)
    assert hit.matched, hit
    assert hit.pattern == "triple_bottom" and "삼중바닥" in hit.summary


def test_triple_top_busted_after_third_peak():
    # 세 번째 봉우리 뒤 봉우리들 위로 올라갔다 내려오면 — 지금 가격이 넥라인 근처여도 무효
    closes = np.concatenate([_triple_top_series()[:-14], _seg(130.5, 136, 6), _seg(136, 116, 12)])
    assert not detect_triple(_prep(_df(closes, noise_seed=35))).matched


def test_triple_top_rejects_hs_like_head():
    # 가운데가 8% 높으면 헤드앤숄더지 삼중천장이 아니다
    closes = np.concatenate([
        _seg(100, 100, 40), _seg(100, 130, 25), _seg(130, 112, 20),
        _seg(112, 140, 20), _seg(140, 111.5, 20), _seg(111.5, 130.5, 20), _seg(130.5, 114, 14),
    ])
    assert not detect_triple(_prep(_df(closes, noise_seed=36))).matched


def _flag_series(exit_=False):
    parts = [_seg(100, 100, 150), _seg(100, 104, 20), _seg(104, 130, 8)]    # 깃대 +25%/8봉
    parts.append(np.array([128 - 0.35 * k + (1.2 if k % 2 == 0 else -1.2) for k in range(12)]))
    if exit_:
        parts.append(np.array([133.0, 136.0]))                              # 위로 빠져나감
    return np.concatenate(parts)


def test_flag_after_sharp_rise_detected():
    hit = detect_flag(_prep(_df(_flag_series())))
    assert hit.matched, hit
    assert hit.detail["kind"] == "크게 오른 뒤 깃발형" and hit.detail["up"] is True
    assert 0.15 <= hit.detail["pole"] and 3 <= hit.detail["pole_bars"] <= 20
    assert 5 <= hit.detail["flag_bars"] <= 20
    assert [ov["name"] for ov in hit.overlays] == ["깃발 위쪽 선", "깃발 아래쪽 선", "깃대"]


def test_flag_after_sharp_drop_and_pennant():
    bear = np.concatenate([
        _seg(200, 200, 150), _seg(200, 196, 20), _seg(196, 150, 8),
        np.array([152 + 0.35 * k + (1.2 if k % 2 == 0 else -1.2) for k in range(12)]),
    ])
    hit = detect_flag(_prep(_df(bear)))
    assert hit.matched and hit.detail["kind"] == "크게 내린 뒤 깃발형" and hit.detail["up"] is False
    pennant = np.concatenate([
        _seg(100, 100, 150), _seg(100, 104, 20), _seg(104, 130, 8),
        np.array([127 + (2.5 - 0.16 * k) * (1 if k % 2 == 0 else -1) for k in range(14)]),
    ])
    hit = detect_flag(_prep(_df(pennant)))
    assert hit.matched and hit.detail["kind"] == "크게 오른 뒤 페넌트형"
    # 급락 뒤에도 모이는 두 선은 페넌트다 (깃대 방향으로 부호를 뒤집으면 벌어지는 선을 찾게 된다)
    bear_pennant = np.concatenate([
        _seg(200, 200, 150), _seg(200, 196, 20), _seg(196, 150, 8),
        np.array([153 + (3.0 - 0.2 * k) * (1 if k % 2 == 0 else -1) for k in range(14)]),
    ])
    hit = detect_flag(_prep(_df(bear_pennant)))
    assert hit.matched and hit.detail["kind"] == "크게 내린 뒤 페넌트형", hit


def test_flag_dropped_after_exit_and_without_pole():
    assert not detect_flag(_prep(_df(_flag_series(exit_=True)))).matched
    # 깃대 없는 옆걸음은 깃발이 아니다
    flat = np.concatenate([_seg(100, 100, 150),
                           np.array([100 + (1.2 if k % 2 == 0 else -1.2) for k in range(40)])])
    assert not detect_flag(_prep(_df(flat))).matched


def test_newest_patterns_scores_bounded():
    hits = [
        detect_trendline_break(_prep(_df(_downtrend_series(), noise_seed=41))),
        detect_trendline_break(_prep(_df(300 - _downtrend_series(), noise_seed=42)), downtrend=False),
        detect_triple(_prep(_df(_triple_top_series(), noise_seed=43))),
        detect_triple(_prep(_df(250 - _triple_top_series(), noise_seed=44)), bottom=True),
        detect_flag(_prep(_df(_flag_series()))),
    ]
    for hit in hits:
        assert hit.matched, hit
        assert 0.0 <= hit.score <= 100.0
        conf = hit.detail["conformity"]
        assert 0.0 < conf["_coverage"] <= 1.0
        for k, v in conf.items():
            if k != "_coverage":
                assert 0.0 <= v <= 1.0, f"{hit.pattern}.{k}={v}"


def test_new_detectors_survive_short_flat_and_nan_input():
    """스캔은 상장 직후·거래정지 종목도 지난다 — 짧거나 평평하거나 거래량이 비어도 예외 없이 '없음'."""
    for closes in (np.full(70, 100.0), _seg(100, 90, 65), np.full(300, 5.0)):
        ctx = _prep(_df(closes, volume=np.full(len(closes), np.nan)))
        for hit in (detect_triple(ctx), detect_triple(ctx, bottom=True),
                    detect_trendline_break(ctx), detect_trendline_break(ctx, downtrend=False),
                    detect_flag(ctx)):
            assert not hit.matched


def test_flag_pole_tip_must_be_the_pole_extreme():
    """깃발 안의 작은 봉우리를 깃대 끝으로 뽑아 되돌림 50% 한도를 비켜 가면 안 된다(점검 반영)."""
    closes = np.concatenate([np.full(150, 100.0), [100.0, 110.0, 120.0, 129.0],
                             [126.94, 123.55, 124.65, 121.25, 122.35, 118.95, 120.05, 116.65,
                              117.75, 114.36]])
    df = _df(closes)
    df["high"][153] = 130.0
    hit = detect_flag(_prep(df))       # 진짜 깃대 끝(130)에서 보면 53% 되돌림 — 깃발이 아니다
    assert not hit.matched, hit.summary


def test_triple_bottom_yields_to_inverse_hs_on_the_same_lows():
    closes = np.concatenate([_seg(125, 125, 40), _seg(125, 90, 25), _seg(90, 100, 20),
                             _seg(100, 86.9, 20), _seg(86.9, 104, 20), _seg(104, 90, 20),
                             _seg(90, 103.5, 14)])
    ctx = _prep(_df(closes))
    assert detect_triple(ctx, bottom=True).matched and detect_head_shoulders(ctx, inverse=True).matched
    hits = run_all(_df(closes))
    assert hits["inv_head_shoulders"].matched and not hits["triple_bottom"].matched


def test_triple_first_peak_stays_on_the_card():
    """첫 봉우리가 결과 카드(200봉) 밖이면 카드에는 봉우리 두 개만 보인다 — 삼중으로 부르지 않는다."""
    closes = np.concatenate([_seg(100, 100, 40), _seg(100, 130, 30), _seg(130, 112, 47),
                             _seg(112, 129.5, 48), _seg(129.5, 111.5, 47), _seg(111.5, 130.5, 48),
                             _seg(130.5, 114, 40)])
    assert not detect_triple(_prep(_df(closes, noise_seed=37))).matched


def test_flag_pole_is_not_a_one_day_gap_called_three_days():
    """하루짜리 갭(+25%) 뒤의 좁은 구간을 '깃대 3거래일'로 부르면 안 된다(점검 반영) — 깃대는 3봉 이상."""
    closes = np.concatenate([np.full(200, 100.0), [125.0],
                             [124.0, 124.8, 123.9, 124.6, 123.7, 124.4, 123.6, 124.2]])
    assert not detect_flag(_prep(_df(closes))).matched
    # 진짜 3봉 깃대는 그대로 잡힌다
    closes = np.concatenate([np.full(198, 100.0), [108.0, 116.0, 125.0],
                             [124.0, 124.8, 123.9, 124.6, 123.7, 124.4, 123.6, 124.2]])
    hit = detect_flag(_prep(_df(closes)))
    assert hit.matched and hit.detail["pole_bars"] >= 3, hit


def test_run_all_dedupe_by_bar_position_and_order():
    """쌍바닥의 골 하나라도 삼중바닥에 들어 있으면 삼중바닥만, 삼중이 역헤드앤숄더에 밀려 빠지면 쌍바닥은 남는다."""
    closes = np.concatenate([_seg(125, 125, 40), _seg(125, 90, 25), _seg(90, 100, 20),
                             _seg(100, 86.9, 20), _seg(86.9, 104, 20), _seg(104, 90, 20),
                             _seg(90, 103.5, 14)])
    hits = run_all(_df(closes))
    assert hits["inv_head_shoulders"].matched and not hits["triple_bottom"].matched
    assert hits["double_bottom"].matched            # 보이지 않는 삼중 때문에 사라지지 않는다
    for k in ("head_shoulders", "inv_head_shoulders", "double_top", "double_bottom",
              "triple_top", "triple_bottom"):
        h = hits[k]
        if h.matched:
            assert h.detail.get("peak_idx"), k


def load_tests(loader, tests, pattern):
    """맨 함수로 쓴 시험(test_…)을 unittest 가 돌리게 싣는다."""
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            tests.addTest(unittest.FunctionTestCase(fn))
    return tests
