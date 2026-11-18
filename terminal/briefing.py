"""브리핑 모드, 시장 온도, 3줄 요약, 급변 감지.

- 온도(0~100)는 코드가 계산한다. 같은 숫자에서 늘 같은 온도가 나와야 믿을 수 있어서다.
  AI는 온도를 받아 '반도체 훈풍' 같은 이름표와 3줄 요약, 뉴스 묶음만 쓴다.
- GEMINI_API_KEY가 없거나 호출이 실패하면 규칙 방식으로 같은 모양의 결과를 만든다.
- 매수·매도 권유는 하지 않는다. 숫자와 그 원인을 쉬운 말로 옮기는 것까지만 한다.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, time, timedelta
from typing import List

from pydantic import BaseModel, Field

from . import news as newsmod

log = logging.getLogger("terminal.briefing")

MODES = {
    "MORNING": {"label": "출근 브리핑", "sub": "미 증시 마감"},
    "LIVE": {"label": "장중 LIVE", "sub": "국내 증시 진행 중"},
    "EVENING": {"label": "퇴근 브리핑", "sub": "국내 증시 마감"},
}
# 정기 브리핑 시각(KST). 출근 06:30 · 점심 12:00 · 퇴근 15:50
SLOTS = [time(6, 30), time(12, 0), time(15, 50)]

SURGE_PCT = 1.5        # 코스피·코스닥 ±1.5% 이상이면 긴급 브리핑
FOREIGN_EOK = 5000     # 외국인 순매수·순매도 5,000억 원 이상이면 긴급 브리핑


# ---------------------------------------------------------------- 시간

def mode_for(now: datetime, kr_last_trade_day: str | None = None) -> str:
    """지금 보여 줄 브리핑 모드.

    06:30~09:00 출근(월~토 — 토요일 아침엔 금요일 밤 미국장), 09:00~15:50 장중(평일),
    그 밖은 퇴근. 평일인데 09:05가 지나도 코스피 마지막 거래일이 오늘이 아니면 휴장일로 보고 퇴근 모드.
    """
    t, wd = now.time(), now.weekday()
    if time(6, 30) <= t < time(9, 0) and wd <= 5:
        return "MORNING"
    if time(9, 0) <= t < time(15, 50) and wd < 5:
        holiday = t >= time(9, 5) and kr_last_trade_day and kr_last_trade_day != now.date().isoformat()
        return "EVENING" if holiday else "LIVE"
    return "EVENING"


def current_slot(now: datetime) -> str:
    """지금 시각 직전의 정기 브리핑 칸. 이 값이 바뀌면 새 브리핑을 만든다."""
    for s in reversed(SLOTS):
        if now.time() >= s:
            return f"{now.date().isoformat()} {s.strftime('%H:%M')}"
    prev = now.date() - timedelta(days=1)
    return f"{prev.isoformat()} {SLOTS[-1].strftime('%H:%M')}"


# ---------------------------------------------------------------- 숫자 꾸미기

def pct(v: float | None) -> str:
    return "-" if v is None else f"{v:+.2f}%"


def eok(v: float | None) -> str:
    """억 원 단위 숫자를 '1조 2,345억 원'처럼."""
    if v is None:
        return "-"
    a = abs(round(v))
    s = f"{a // 10000}조 {a % 10000:,}억 원" if a >= 10000 else f"{a:,}억 원"
    return s.replace(" 0억", "")


def value_text(q: dict) -> str:
    v = q.get("value")
    if v is None:
        return "-"
    if q["key"] == "us10y":
        return f"{v:.3f}%"
    if q["key"] == "btc":
        return f"{v / 1e4:,.0f}만 원"
    if q["key"] == "usdkrw":
        return f"{v:,.1f}원"
    if q["key"] == "wti":
        return f"${v:,.2f}"
    return f"{v:,.2f}"


def change_text(q: dict) -> str:
    if q["key"] == "us10y" and q.get("change") is not None:
        return f"{q['change']:+.3f}%p"
    return pct(q.get("change_pct"))


def find(items: list[dict], key: str) -> dict | None:
    return next((x for x in items if x.get("key") == key or x.get("market") == key), None)


# ---------------------------------------------------------------- 온도

BANDS = [(20, "꽁꽁 언 시장"), (40, "찬바람 경계"), (60, "숨고르기 장세"), (80, "훈풍 부는 시장"), (101, "과열 주의")]


def band(score: int) -> str:
    return next(label for top, label in BANDS if score < top)


def _clamp(v: float) -> float:
    return max(0.0, min(100.0, v))


def _momentum(q: dict | None, scale: float) -> tuple[float, float] | None:
    if not q or len(q.get("spark") or []) < 10:
        return None
    s = q["spark"]
    base = sum(s[-20:]) / len(s[-20:])
    dev = (s[-1] / base - 1) * 100
    return _clamp(50 + dev * scale), dev


def temperature(market: dict) -> dict:
    """공포·탐욕 지수를 단순하게 바꾼 0~100 온도. 각 재료 점수의 평균."""
    comps = []
    vix = find(market["indices"], ".VIX")
    if vix and vix.get("value") is not None:
        comps.append({"name": "VIX 공포지수", "score": _clamp((35 - vix["value"]) / 23 * 100),
                      "value": f"{vix['value']:.1f}", "note": "12 이하면 100점, 35 이상이면 0점"})
    for key, name, scale in (("KOSPI", "코스피 20일 평균 대비", 5), (".INX", "S&P 500 20일 평균 대비", 7)):
        m = _momentum(find(market["indices"], key), scale)
        if m:
            comps.append({"name": name, "score": m[0], "value": f"{m[1]:+.1f}%",
                          "note": "평균보다 높을수록 뜨거움"})
    fl = find(market["flows"], "KOSPI")
    if fl and (fl["rise"] + fl["fall"]):
        comps.append({"name": "코스피 오른 종목 비율", "score": fl["rise"] / (fl["rise"] + fl["fall"]) * 100,
                      "value": f"{fl['rise']}개 / {fl['fall']}개", "note": "오른 종목 ÷ (오른 + 내린 종목)"})
    if fl and fl.get("foreign") is not None:
        comps.append({"name": "코스피 외국인 순매수", "score": _clamp(50 + fl["foreign"] / 10000 * 50),
                      "value": eok(fl["foreign"]), "note": "±1조 원이면 100점·0점"})
    if not comps:
        return {"score": None, "label": "데이터 없음", "components": []}
    for c in comps:
        c["score"] = round(c["score"])
    score = round(sum(c["score"] for c in comps) / len(comps))
    return {"score": score, "label": band(score), "components": comps}


# ---------------------------------------------------------------- 매크로 한 줄

TIPS = {
    "usdkrw": "오르면(원화 약세) 외국인 돈이 빠지기 쉬워 코스피엔 부담, 수출주엔 도움이 됩니다.",
    "us10y": "오르면 기술·성장주 몸값에 부담이고, 내리면 숨통이 트입니다.",
    "wti": "오르면 물가·금리 걱정이 커지고 항공·화학주 비용이 늘어납니다. 정유주엔 도움이 됩니다.",
    "btc": "위험을 즐기는 분위기를 보여 주는 체온계입니다. 크게 빠지면 투자 심리도 움츠러들기 쉽습니다.",
}


def macro_today(q: dict) -> str:
    k, p, c = q["key"], q.get("change_pct") or 0, q.get("change") or 0
    if k == "usdkrw":
        if p >= 0.3:
            return "원화가 약해졌습니다. 외국인 매도 압력이 커질 수 있습니다."
        if p <= -0.3:
            return "원화가 강해졌습니다. 외국인 돈이 들어오기 좋은 환경입니다."
        return "환율은 큰 변화가 없습니다."
    if k == "us10y":
        if c >= 0.05:
            return "금리가 올라 기술주에 부담이 될 수 있습니다."
        if c <= -0.05:
            return "금리가 내려 성장주에 숨통이 트였습니다."
        return "금리는 제자리걸음입니다."
    if k == "wti":
        if p >= 2:
            return "유가가 크게 올랐습니다. 물가 걱정이 커질 수 있습니다."
        if p <= -2:
            return "유가가 크게 내렸습니다. 물가 부담은 줄었습니다."
        return "유가는 잠잠합니다."
    if k == "btc":
        if p >= 3:
            return "코인 시장에 위험 선호가 살아났습니다."
        if p <= -3:
            return "코인 시장이 움츠러들었습니다. 위험을 피하려는 분위기입니다."
        return "코인 시장은 잔잔합니다."
    return ""


# ---------------------------------------------------------------- 규칙 방식 3줄

def _movers(rows: list[dict]) -> tuple[list[dict], list[dict], int]:
    rows = [r for r in rows if r.get("change_pct") is not None]
    up = sorted([r for r in rows if r["change_pct"] > 0], key=lambda r: -r["change_pct"])
    down = sorted([r for r in rows if r["change_pct"] < 0], key=lambda r: r["change_pct"])
    return up, down, len(rows)


def _leaders_line(rows: list[dict], label: str) -> str | None:
    up, down, n = _movers(rows)
    if not n:
        return None
    s = f"{label} {n}개 중 {len(up)}개 상승"
    if up:
        s += " · 강세 " + ", ".join(f"{r['name']} {pct(r['change_pct'])}" for r in up[:2])
    if down:
        s += f" · 약세 {down[0]['name']} {pct(down[0]['change_pct'])}"
    return s + "."


def _flow_line(fl: dict | None, live: bool) -> str | None:
    if not fl or fl.get("foreign") is None:
        return None
    who = {"외국인": fl["foreign"], "기관": fl["institution"], "개인": fl["individual"]}
    who = {k: v for k, v in who.items() if v is not None}
    buy = sorted((k for k in who if who[k] > 0), key=lambda k: -who[k])
    sell = sorted((k for k in who if who[k] < 0), key=lambda k: who[k])
    parts = []
    if buy:
        parts.append("·".join(f"{k} {eok(who[k])}" for k in buy) + " 순매수")
    if sell:
        parts.append("·".join(f"{k} {eok(-who[k])}" for k in sell) + " 순매도")
    if not parts:
        return None
    return f"{'잠정 ' if live else ''}수급: " + ", ".join(parts) + "."


def _index_line(market: dict, keys: list[str], verb: str) -> str | None:
    parts = []
    for k in keys:
        q = find(market["indices"], k)
        if q and q.get("value") is not None:
            parts.append(f"{q['name']} {q['value']:,.2f}({pct(q.get('change_pct'))})")
    if not parts:
        return None
    avg = [find(market["indices"], k).get("change_pct") or 0 for k in keys if find(market["indices"], k)]
    trend = "상승" if sum(avg) > 0 else "하락" if sum(avg) < 0 else "보합"
    return f"{'·'.join(parts)} {trend}{verb}."


def rule_lines(mode: str, market: dict, clusters: list[dict]) -> list[str]:
    """1줄 지수 결과, 2줄 수급(미국장이면 대형주), 3줄 원인이 담긴 가장 큰 뉴스. 빈 줄은 다음 후보로 채운다."""
    fl = find(market["flows"], "KOSPI")
    top = f"가장 많이 다룬 뉴스는 '{clusters[0]['headline']}'입니다." if clusters else None
    if mode == "MORNING":
        first = [_index_line(market, [".INX", ".IXIC"], " 마감" if _us_closed(market) else " 중"),
                 _leaders_line(market["leaders"].get("US", []), "미국 대형주"), top]
        spare = [_macro_line(market)]
    else:
        first = [_index_line(market, ["KOSPI", "KOSDAQ"], " 중" if mode == "LIVE" else " 마감"),
                 _flow_line(fl, live=mode == "LIVE"), top]
        spare = [_leaders_line(market["leaders"].get("KR", []), "코스피 대장주")]
    return [x for x in first + spare if x][:3]


def _us_closed(market: dict) -> bool:
    q = find(market["indices"], ".INX")
    return bool(q and q.get("status") != "OPEN")


def _macro_line(market: dict) -> str | None:
    parts = []
    for k in ("us10y", "usdkrw"):
        q = find(market["macro"], k)
        if q and q.get("value") is not None:
            parts.append(f"{q['name']} {value_text(q)}({change_text(q)})")
    return ("간밤 " + ", ".join(parts) + ".") if parts else None


def rule_label(score: int | None, mode: str, market: dict, clusters: list[dict]) -> str:
    if score is None:
        return "데이터 없음"
    key = ".INX" if mode == "MORNING" else "KOSPI"
    q = find(market["indices"], key)
    move = (q or {}).get("change_pct") or 0
    tag = next((t for c in clusters[:1] for t in c["tags"]), None)
    if tag and abs(move) >= 1:
        return f"{tag.lstrip('#')} {'훈풍' if move > 0 else '한파'}"
    return band(score)


# ---------------------------------------------------------------- AI(Gemini)

class MacroComment(BaseModel):
    key: str = Field(description="usdkrw, us10y, wti, btc 중 하나")
    easy_comment: str = Field(description="오늘 이 수치의 움직임이 증시에 주는 의미를 초보자 눈높이 한 문장(40자 안팎)으로")


class NewsCluster(BaseModel):
    headline: str = Field(description="같은 이슈 기사들을 하나로 묶은 대표 헤드라인")
    summary: str = Field(description="핵심 내용 1~2문장 요약. 주어진 제목에 없는 사실은 쓰지 않는다")
    related_tags: List[str] = Field(description="관련 섹터·종목 태그 1~3개 (예: ['#반도체', '#엔비디아'])")
    article_ids: List[int] = Field(description="이 이슈에 속한 기사 번호들")


class CommuterBriefing(BaseModel):
    weather_label: str = Field(description="직관적인 시장 상태 라벨 10자 이내 (예: '숨고르기 장세', '반도체 훈풍')")
    three_line_summary: List[str] = Field(description="출퇴근길 3줄 핵심 브리핑. 각 줄에 원인과 결과를 함께, 60자 안팎")
    macro_comments: List[MacroComment]
    top_news: List[NewsCluster] = Field(description="중요한 이슈 3~5개")


def _facts(mode: str, market: dict, temp: dict, items: list[dict]) -> str:
    L = [f"[모드] {mode} ({MODES[mode]['label']} · {MODES[mode]['sub']})",
         f"[시장 온도] {temp['score']} / 100 (규칙 이름표: {temp['label']})", "[지수]"]
    for q in market["indices"]:
        if q.get("value") is None:
            continue
        L.append(f"- {q['name']}: {q['value']:,.2f} ({pct(q.get('change_pct'))}), 기준 {q.get('as_of', '')[:16]}, 상태 {q.get('status')}")
    L.append("[매크로]")
    for q in market["macro"]:
        L.append(f"- {q['key']} {q['name']}: {value_text(q)} ({change_text(q)})")
    for fl in market["flows"]:
        L.append(f"[{fl['market']} 수급 {fl['date']}] 외국인 {eok(fl['foreign'])}, 기관 {eok(fl['institution'])}, "
                 f"개인 {eok(fl['individual'])} / 오른 종목 {fl['rise']}, 내린 종목 {fl['fall']}")
    for mkt, rows in market["leaders"].items():
        if rows:
            L.append(f"[{mkt} 시총 상위 등락] " + ", ".join(f"{r['name']} {pct(r['change_pct'])}" for r in rows))
    L.append("[뉴스 헤드라인]")
    for it in items:
        L.append(f"[{it['id']}] {it['title']} ({it['source']}, {(it['published'] or '')[5:16]})")
    return "\n".join(L)


def ai_briefing(mode: str, market: dict, temp: dict, items: list[dict]) -> CommuterBriefing | None:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    from google import genai  # 키가 있을 때만 불러온다

    prompt = f"""당신은 출퇴근길 직장인이 시장 상황을 3분 만에 이해하도록 돕는 금융 브리핑 에디터입니다.
현재 모드는 [{mode}]입니다. 아래 시세·수급·뉴스만 근거로 지정된 스키마에 맞춰 브리핑을 쓰세요.

[작성 원칙]
1. 어려운 금융 용어는 쉬운 일상 언어로 풀고, 왜 올랐고 왜 떨어졌는지 인과관계를 설명합니다.
2. 숫자는 아래 데이터에 있는 것만 씁니다. 지어내지 않습니다. 뉴스 제목에 없는 사실도 쓰지 않습니다.
3. 매수·매도 권유, 목표가, '지금 사라/팔아라' 같은 표현은 쓰지 않습니다.
4. 중복되는 헤드라인은 하나의 이슈로 묶어 중요한 순서로 3~5개를 고르고, 각 이슈의 기사 번호를 article_ids에 적습니다.
5. 문장은 합니다체로 씁니다.

{_facts(mode, market, temp, items)}
"""
    client = genai.Client(api_key=key)
    resp = client.models.generate_content(
        model=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        contents=prompt,
        config={"response_mime_type": "application/json", "response_schema": CommuterBriefing, "temperature": 0.2},
    )
    parsed = resp.parsed
    if isinstance(parsed, CommuterBriefing):
        return parsed
    return CommuterBriefing.model_validate_json(resp.text)


def _ai_clusters(b: CommuterBriefing, items: list[dict]) -> list[dict]:
    by_id = {it["id"]: it for it in items}
    out = []
    for c in b.top_news[:5]:
        arts = [by_id[i] for i in dict.fromkeys(c.article_ids) if i in by_id]
        if not arts:
            continue  # 근거 기사가 없는 묶음은 버린다
        out.append({
            "headline": c.headline.strip(),
            "summary": c.summary.strip(),
            "tags": [t if t.startswith("#") else f"#{t}" for t in c.related_tags[:3]],
            "count": len(arts),
            "articles": arts[:3],
            "sources": sorted({a["source"] for a in arts if a["source"]}),
        })
    return out


# ---------------------------------------------------------------- 브리핑 한 벌

def make_briefing(mode: str, market: dict, items: list[dict], now: datetime, reason: str) -> dict:
    temp = temperature(market)
    rule_clusters = newsmod.cluster(items)
    result = {
        "mode": mode, "at": now.isoformat(timespec="minutes"), "slot": current_slot(now), "reason": reason,
        "temperature": temp, "by": "rules", "model": None,
        "label": rule_label(temp["score"], mode, market, rule_clusters),
        "lines": rule_lines(mode, market, rule_clusters),
        "macro_comments": {q["key"]: macro_today(q) for q in market["macro"]},
        "clusters": rule_clusters,
    }
    try:
        b = ai_briefing(mode, market, temp, items)
    except Exception as e:  # 모델 장애·쿼터 초과 때도 규칙 결과는 나간다
        log.warning("AI 브리핑 실패, 규칙 결과 사용: %s", e)
        result["ai_error"] = f"{type(e).__name__}"
        b = None
    if b:
        lines = [x.strip() for x in b.three_line_summary if x.strip()][:3]
        clusters = _ai_clusters(b, items)
        if len(lines) == 3:
            result["lines"] = lines
            result["by"] = "ai"
            result["model"] = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
            if b.weather_label.strip():
                result["label"] = b.weather_label.strip()[:16]
            for m in b.macro_comments:
                if m.key in result["macro_comments"] and m.easy_comment.strip():
                    result["macro_comments"][m.key] = m.easy_comment.strip()
            if len(clusters) >= 3:
                result["clusters"] = clusters
    return result


# ---------------------------------------------------------------- 급변 감지

def surge_marks(market: dict, today: str) -> dict[str, str]:
    """지금 넘은 급변 문턱들. 키가 처음 보이면 긴급 브리핑 한 번."""
    marks = {}
    for code in ("KOSPI", "KOSDAQ"):
        q = find(market["indices"], code)
        p = (q or {}).get("change_pct")
        if p is None or abs(p) < SURGE_PCT:
            continue
        level = int(abs(p) - SURGE_PCT)  # 1.5%, 2.5%, 3.5% … 마다 한 번
        marks[f"{today}:{code}:{'up' if p > 0 else 'down'}:{level}"] = f"{q['name']} {pct(p)}"
    fl = find(market["flows"], "KOSPI")
    f = (fl or {}).get("foreign")
    if f is not None and abs(f) >= FOREIGN_EOK:
        level = int(abs(f) // FOREIGN_EOK)
        marks[f"{today}:foreign:{'buy' if f > 0 else 'sell'}:{level}"] = \
            f"외국인 {'순매수' if f > 0 else '순매도'} {eok(abs(f))}"
    return marks
