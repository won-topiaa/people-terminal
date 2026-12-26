"""브리핑 모드, 시장 온도, 3줄 요약, 급변 감지.

- 온도(0~100)는 코드가 계산한다. 같은 숫자에서 늘 같은 온도가 나와야 믿을 수 있어서다.
  온도 구간 이름은 아파트 공포탐욕지수와 같은 말(극단적 공포~극단적 탐욕)만 쓴다. 비유 이름표는 쓰지 않는다.
  AI는 3줄 요약, 뉴스 묶음, 매크로 한 줄만 쓴다.
- AI(terminal/ai.py)가 꺼져 있거나 호출이 실패하면 규칙 방식으로 같은 모양의 결과를 만든다.
- 매수·매도 권유는 하지 않는다. 숫자와 그 원인을 쉬운 말로 옮기는 것까지만 한다.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, datetime, time, timedelta
from typing import List

from pydantic import BaseModel, Field

from . import ai
from . import earnings as EARN
from . import sources as S
from . import news as newsmod

log = logging.getLogger("terminal.briefing")

MODES = {
    "MORNING": {"label": "출근 브리핑", "sub": "미 증시 마감"},
    "LIVE": {"label": "장중 브리핑", "sub": "국내 증시 진행 중"},
    "EVENING": {"label": "퇴근 브리핑", "sub": "국내 증시 마감"},
    "WEEKEND": {"label": "주말 브리핑", "sub": "한 주 정리"},
}
# 간밤에 미국장이 안 열린 출근 브리핑(월요일 아침·미국 휴장 다음 날)의 부제
QUIET_SUB = {"weekend": "주말 사이 소식", "holiday": "간밤 미국장 휴장"}
WEEKEND_REDO = timedelta(hours=2)  # 주말엔 새 큰 소식이 있을 때만, 그것도 이 간격 넘게 지났을 때만 다시 쓴다
DAYS_KO = "월화수목금토일"
# 정기 브리핑 시각(KST). 출근 06:30 · 점심 12:00 · 퇴근 15:50
SLOTS = [time(6, 30), time(12, 0), time(15, 50)]

SURGE_PCT = 1.5        # 코스피·코스닥 ±1.5% 이상이면 긴급 브리핑
FOREIGN_EOK = 5000     # 외국인 순매수·순매도 5,000억 원 이상이면 긴급 브리핑


# ---------------------------------------------------------------- 시간

def is_weekend(now: datetime) -> bool:
    """토 09:00 ~ 월 06:30. 한국·미국 장이 모두 쉬어 시세가 금요일 마감 그대로인 때."""
    t, wd = now.time(), now.weekday()
    return (wd == 5 and t >= time(9, 0)) or wd == 6 or (wd == 0 and t < time(6, 30))


def weekend_start(now: datetime) -> date:
    """이번(또는 막 지난) 주말의 토요일."""
    return now.date() - timedelta(days=(now.weekday() - 5) % 7)


def mode_for(now: datetime, kr_last_trade_day: str | None = None) -> str:
    """지금 보여 줄 브리핑 모드.

    06:30~09:00 출근(월~토 — 토요일 아침엔 금요일 밤 미국장), 09:00~15:50 장중(평일),
    토 09:00 ~ 월 06:30 주말(한 주 정리), 그 밖은 퇴근.
    평일인데 09:05가 지나도 코스피 마지막 거래일이 오늘이 아니면 휴장일로 보고 퇴근 모드.
    """
    if is_weekend(now):
        return "WEEKEND"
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


def slot_for(mode: str, now: datetime) -> str:
    """정기 브리핑 칸. 주말은 시세가 안 바뀌어 주말 전체가 한 칸이다(새 큰 소식 때만 다시 씀: weekend_redo)."""
    if mode == "WEEKEND":
        return f"{weekend_start(now).isoformat()} 주말"
    return current_slot(now)


def us_quiet(market: dict, now: datetime) -> str | None:
    """간밤에 미국장이 안 열렸으면 'weekend'(월요일 아침) 또는 'holiday'(미국 휴장 다음 날). 열렸으면 None.
    미국 마지막 거래일(미국 날짜)이 한국 날짜 하루 전보다 이르면 안 열린 것이다."""
    q = find(market["indices"], ".INX")
    if not q or q.get("status") == "OPEN" or not q.get("as_of"):
        return None
    try:
        last = date.fromisoformat(q["as_of"][:10])
    except ValueError:
        return None
    if (now.date() - last).days <= 1:
        return None
    return "weekend" if now.weekday() == 0 else "holiday"


def mode_sub(mode: str, market: dict, now: datetime) -> str:
    quiet = us_quiet(market, now) if mode == "MORNING" else None
    return QUIET_SUB[quiet] if quiet else MODES[mode]["sub"]


def news_key(mode: str, market: dict, now: datetime) -> str:
    """뉴스 검색 종류. 주말과 미국장이 쉰 출근 시간엔 이틀 치 증시 뉴스(그 사이 나온 소식)."""
    if mode == "WEEKEND" or (mode == "MORNING" and us_quiet(market, now)):
        return "WEEKEND"
    return mode


# ---------------------------------------------------------------- 숫자 꾸미기

def pct(v: float | None) -> str:
    return "-" if v is None else f"{v:+.2f}%"


def eok(v: float | None) -> str:
    """억 원 단위 숫자를 '1조 2,345억'처럼."""
    if v is None:
        return "-"
    a = abs(round(v))
    s = f"{a // 10000}조 {a % 10000:,}억" if a >= 10000 else f"{a:,}억"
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


def day_text(iso: str) -> str:
    """'2026-11-26' → '11/26(목)'."""
    d = date.fromisoformat(iso[:10])
    return f"{d.month}/{d.day}({DAYS_KO[d.weekday()]})"


# ---------------------------------------------------------------- 주말: 한 주 정리 · 다음 주 일정

WEEK_KEYS = ["KOSPI", "KOSDAQ", ".INX", ".IXIC"]


def week_change(q: dict) -> dict | None:
    """마지막 거래일이 든 주의 등락: 지난주 마지막 종가 → 이번 주 마지막 값, 그리고 날마다 등락."""
    days, s = q.get("days") or [], q.get("spark") or []
    if len(days) != len(s) or len(s) < 2:
        return None
    try:
        dd = [date.fromisoformat(d) for d in days]
    except ValueError:
        return None
    wk = dd[-1].isocalendar()[:2]
    base = next((i for i in range(len(dd) - 1, -1, -1) if dd[i].isocalendar()[:2] < wk), None)
    if base is None or not s[base]:
        return None
    daily = [{"date": days[i], "change_pct": round((s[i] / s[i - 1] - 1) * 100, 2)} for i in range(base + 1, len(s)) if s[i - 1]]
    return {"change_pct": round((s[-1] / s[base] - 1) * 100, 2), "from": days[base], "to": days[-1], "daily": daily}


def week_summary(market: dict, now: datetime) -> dict | None:
    """주말 브리핑의 '이번 주' 칸: 코스피·코스닥·S&P 500·나스닥의 한 주 등락.
    이번 주말 직전 주에 거래가 없던 지수(연휴로 한 주 내내 쉰 경우)는 뺀다."""
    wk = weekend_start(now).isocalendar()[:2]
    rows = []
    for k in WEEK_KEYS:
        q = find(market["indices"], k)
        w = week_change(q) if q else None
        if w and date.fromisoformat(w["to"]).isocalendar()[:2] == wk:
            rows.append({"key": k, "name": q["name"], "url": q.get("url"), **w})
    return {"indices": rows} if rows else None


def week_events(now: datetime) -> dict:
    """주말엔 다음 주(월~일), 월요일 아침·평일엔 이번 주 남은 날의 큰 일정(경제 일정 + 별 3개 회사 실적).
    없으면 가장 가까운 큰 경제 일정 하나."""
    today = now.date()
    start = weekend_start(now) + timedelta(days=2)  # 그 주말 다음 월요일
    label = "이번 주" if today >= start else "다음 주"
    days = (start - today).days + 6
    evs = [e for e in S.checkpoints(today, days=days, limit=10) if date.fromisoformat(e["date"]) >= start]
    evs = sorted(evs + EARN.upcoming(today, days=days, min_stars=3, start=start), key=EARN.order_key)
    if evs:
        return {"label": label, "events": evs}
    return {"label": "다음 큰 일정", "events": S.checkpoints(today)[:1]}


def _events_line(ev: dict) -> str | None:
    if not ev["events"]:
        return None
    two = sorted(ev["events"], key=lambda e: e.get("kind") == "earnings")[:2]  # 경제 일정 먼저, 남으면 실적
    return f"{ev['label']}: " + ", ".join(f"{day_text(e['date'])} {e['title']}" for e in sorted(two, key=EARN.order_key)) + "."


def earnings_near(mode: str, now: datetime) -> list[dict]:
    """평일 브리핑이 알아 둘 실적: 출근 = 오늘(간밤 새벽에 나온 미국 실적 포함), 장중·퇴근 = 오늘 남은 것과 내일."""
    today = now.date()
    evs = EARN.upcoming(today, days=0 if mode == "MORNING" else 1, min_stars=2)
    if mode != "MORNING":  # 내일은 새벽(오늘 밤 미국 장 마감 뒤)까지만, 국내는 내일 것도
        evs = [e for e in evs if e["d_day"] == 0 or e["country"] == "KR" or e["time_kst"] == "새벽"]
    return evs


def _when_rel(e: dict) -> str:
    day = {0: "오늘", 1: "내일"}.get(e.get("d_day"), day_text(e["date"]))
    return f"{day} {e.get('time_kst') or ''}".strip()


def _seen_key(title: str) -> str:
    return hashlib.sha1(re.sub(r"\W", "", title).encode()).hexdigest()[:10]


def weekend_redo(brief: dict, items: list[dict], now: datetime) -> str | None:
    """주말 브리핑을 쓴 뒤 여러 곳(3건 이상)이 같이 쓴 새 이슈가 생겼으면 그 제목. 이때만 다시 쓴다."""
    try:
        if now - datetime.fromisoformat(brief["at"]) < WEEKEND_REDO:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    seen = set(brief.get("seen") or [])
    for c in newsmod.cluster(items)[:3]:
        if c["count"] >= 3 and not any(_seen_key(a["title"]) in seen for a in c["articles"]):
            return c["headline"]
    return None


# ---------------------------------------------------------------- 온도

# 구간은 CNN·실질·반도체 게이지와 같은 것 하나를 쓴다(한 화면에서 같은 점수에 다른 이름이 붙지 않게)
band = S.band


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
        comps.append({"name": "VIX", "score": _clamp((35 - vix["value"]) / 23 * 100),
                      "value": f"{vix['value']:.1f}", "note": "12 이하 100점, 35 이상 0점"})
    for key, name, scale in (("KOSPI", "코스피 vs 20일 평균", 5), (".INX", "S&P 500 vs 20일 평균", 7)):
        m = _momentum(find(market["indices"], key), scale)
        if m:
            comps.append({"name": name, "score": m[0], "value": f"{m[1]:+.1f}%", "note": ""})
    fl = find(market["flows"], "KOSPI")
    if fl and fl.get("rise") is not None and (fl["rise"] + fl["fall"]):  # 예비 경로로 받은 날엔 종목 수가 없다
        comps.append({"name": "코스피 상승 종목 비율", "score": fl["rise"] / (fl["rise"] + fl["fall"]) * 100,
                      "value": f"{fl['rise']} / {fl['fall']}", "note": "상승 ÷ (상승 + 하락)"})
    if fl and fl.get("foreign") is not None:
        comps.append({"name": "외국인 순매수", "score": _clamp(50 + fl["foreign"] / 10000 * 50),
                      "value": ("-" if fl["foreign"] < 0 else "+") + eok(fl["foreign"]), "note": "+1조 100점, -1조 0점"})
    if not comps:
        return {"score": None, "label": "데이터 없음", "components": []}
    for c in comps:
        c["score"] = round(c["score"])
    score = round(sum(c["score"] for c in comps) / len(comps))
    return {"score": score, "label": band(score), "components": comps}


# ---------------------------------------------------------------- 매크로 한 줄

TIPS = {
    "usdkrw": "원화 약세. 외국인 매도가 늘기 쉽고, 수출주엔 유리합니다.",
    "us10y": "기술·성장주에 부담입니다.",
    "wti": "물가·금리 부담이 커집니다. 정유주엔 유리합니다.",
    "btc": "위험을 즐기는 분위기라는 뜻입니다.",
}


def macro_today(q: dict) -> str:
    k, p, c = q["key"], q.get("change_pct") or 0, q.get("change") or 0
    if k == "usdkrw":
        if p >= 0.3:
            return "원화가 약해졌습니다."
        if p <= -0.3:
            return "원화가 강해졌습니다."
    if k == "us10y":
        if c >= 0.05:
            return "기술주에 부담입니다."
        if c <= -0.05:
            return "성장주에 숨통입니다."
    if k == "wti":
        if p >= 2:
            return "물가 걱정이 커집니다."
        if p <= -2:
            return "물가 부담이 줄었습니다."
    if k == "btc":
        if p >= 3:
            return "위험 선호가 살아났습니다."
        if p <= -3:
            return "위험을 피하는 분위기입니다."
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
        s += f", {up[0]['name']} {pct(up[0]['change_pct'])}"
    if down:
        s += f", {down[0]['name']} {pct(down[0]['change_pct'])}"
    return s + "."


def _flow_line(fl: dict | None) -> str | None:
    if not fl or fl.get("foreign") is None:
        return None
    who = {"외국인": fl["foreign"], "기관": fl["institution"], "개인": fl["individual"]}
    who = {k: v for k, v in who.items() if v is not None}
    buy = sorted((k for k in who if who[k] > 0), key=lambda k: -who[k])
    sell = sorted((k for k in who if who[k] < 0), key=lambda k: who[k])
    parts = []
    if buy:
        parts.append(f"{buy[0]} {eok(who[buy[0]])} 순매수")
    if sell:
        parts.append(f"{sell[0]} {eok(-who[sell[0]])} 순매도")
    if not parts:
        return None
    return ", ".join(parts) + "."


def _index_line(market: dict, keys: list[str], verb: str) -> str | None:
    parts = []
    for k in keys:
        q = find(market["indices"], k)
        if q and q.get("value") is not None:
            parts.append(f"{q['name']} {pct(q.get('change_pct'))}")
    if not parts:
        return None
    avg = [find(market["indices"], k).get("change_pct") or 0 for k in keys if find(market["indices"], k)]
    trend = "상승" if sum(avg) > 0 else "하락" if sum(avg) < 0 else "보합"
    return f"{'·'.join(parts)} {trend}{verb}."


def _week_line(week: dict | None) -> str | None:
    if not week:
        return None
    parts = [f"{r['name']} {pct(r['change_pct'])}" for r in week["indices"]]
    kr = [p for r, p in zip(week["indices"], parts) if r["key"] in ("KOSPI", "KOSDAQ")]
    us = [p for r, p in zip(week["indices"], parts) if r["key"] not in ("KOSPI", "KOSDAQ")]
    return "이번 주 " + ", ".join(x for x in ("·".join(kr), "·".join(us)) if x) + "."


def _quiet_line(market: dict, quiet: str) -> str:
    q = find(market["indices"], ".IXIC") or find(market["indices"], ".INX")
    head = "주말이라 미국장은 쉬었습니다." if quiet == "weekend" else "간밤 미국장은 휴장했습니다."
    if q and q.get("change_pct") is not None and q.get("as_of"):
        head += f" {day_text(q['as_of'])} {q['name']} {pct(q['change_pct'])}."
    return head


def rule_lines(mode: str, market: dict, clusters: list[dict], week: dict | None = None,
               events: dict | None = None, quiet: str | None = None) -> list[str]:
    """1줄 지수 결과, 2줄 수급(미국장이면 대형주), 3줄 원인이 담긴 가장 큰 뉴스. 빈 줄은 다음 후보로 채운다.
    주말: 1줄 한 주 등락, 2줄 가장 큰 뉴스, 3줄 다음 주 일정. 미국장이 쉰 출근: 쉬었다는 말, 뉴스, 이번 주 일정."""
    fl = find(market["flows"], "KOSPI")
    top = f"핵심 이슈: {clusters[0]['headline']}" if clusters else None
    ev = _events_line(events) if events else None
    if mode == "WEEKEND":
        first = [_week_line(week), top, ev]
        spare = [_index_line(market, ["KOSPI", "KOSDAQ"], " 마감"), _index_line(market, [".INX", ".IXIC"], " 마감")]
    elif mode == "MORNING" and quiet:
        first = [_quiet_line(market, quiet), top, ev]
        spare = [_macro_line(market)]
    elif mode == "MORNING":
        first = [_index_line(market, [".INX", ".IXIC"], " 마감" if _us_closed(market) else " 중"),
                 _leaders_line(market["leaders"].get("US", []), "미국 대형주"), top]
        spare = [_macro_line(market)]
    else:
        # 수능일처럼 장이 늦게 끝나는 날엔 15:50에도 장중일 수 있다
        first = [_index_line(market, ["KOSPI", "KOSDAQ"], " 중" if kr_open(market) else " 마감"),
                 _flow_line(fl), top]
        spare = [_leaders_line(market["leaders"].get("KR", []), "대장주")]
    return [x for x in first + spare if x][:3]


# ---------------------------------------------------------------- 영어 화면용 규칙 3줄(AI가 꺼졌거나 영어를 못 받았을 때)

EN_INDEX = {"KOSPI": "KOSPI", "KOSDAQ": "KOSDAQ", ".INX": "S&P 500", ".IXIC": "Nasdaq", ".DJI": "Dow Jones", ".VIX": "VIX"}
EN_MACRO = {"usdkrw": "USD/KRW", "us10y": "US 10Y Treasury", "wti": "WTI crude", "btc": "Bitcoin"}
EN_EVENTS = {"이번 주": "This week", "다음 주": "Next week", "다음 큰 일정": "Next big event"}
HANGUL = re.compile(r"[\uac00-\ud7a3]")


def eok_en(v: float | None) -> str:
    """억 원 → '₩573.3bn'(화면 common.js eok와 같은 꼴)."""
    return "-" if v is None else f"₩{abs(round(v)) / 10:,.1f}bn"


def day_text_en(iso: str) -> str:
    """'2026-11-26' → 'Nov 26 (Thu)'."""
    d = date.fromisoformat(iso[:10])
    return f"{d:%b} {d.day} ({d:%a})"


def value_text_en(q: dict) -> str:
    v = q.get("value")
    if v is None:
        return "-"
    if q["key"] == "btc" and (q.get("usd") or {}).get("value") is not None:
        return f"${q['usd']['value']:,.0f}"
    if q["key"] in ("btc", "usdkrw"):
        return f"₩{v:,.0f}" if q["key"] == "btc" else f"₩{v:,.1f}"
    return value_text(q)


def _name_en(r: dict) -> str:
    from . import names  # 영어 이름을 모르면 한국어 그대로
    return r.get("name_en") or names.en(r.get("name")) or r.get("name") or ""


def _index_line_en(market: dict, keys: list[str], closed: bool) -> str | None:
    qs = [q for q in (find(market["indices"], k) for k in keys) if q and q.get("value") is not None]
    if not qs:
        return None
    total = sum(q.get("change_pct") or 0 for q in qs)
    trend = "higher" if total > 0 else "lower" if total < 0 else "flat"
    parts = ", ".join(f"{EN_INDEX.get(q['key'], q['name'])} {pct(q.get('change_pct'))}" for q in qs)
    return f"{parts}: {trend} {'at the close' if closed else 'so far'}."


def _leaders_line_en(rows: list[dict], label: str) -> str | None:
    up, down, n = _movers(rows)
    if not n:
        return None
    s = f"{len(up)} of {n} {label} rose"
    movers = [f"{_name_en(r)} {pct(r['change_pct'])}" for r in (up[:1] + down[:1])]
    return s + (f"; {', '.join(movers)}" if movers else "") + "."


def _flow_line_en(fl: dict | None) -> str | None:
    if not fl or fl.get("foreign") is None:
        return None
    who = {"Foreign investors": fl["foreign"], "Institutions": fl["institution"], "Retail investors": fl["individual"]}
    who = {k: v for k, v in who.items() if v is not None}
    buy = sorted((k for k in who if who[k] > 0), key=lambda k: -who[k])
    sell = sorted((k for k in who if who[k] < 0), key=lambda k: who[k])
    parts = []
    if buy:
        parts.append(f"{buy[0]} net bought {eok_en(who[buy[0]])}")
    if sell:
        clause = f"{sell[0]} net sold {eok_en(who[sell[0]])}"
        parts.append(clause[0].lower() + clause[1:] if parts else clause)
    return "; ".join(parts) + "." if parts else None


def _week_line_en(week: dict | None) -> str | None:
    if not week:
        return None
    return "This week: " + ", ".join(f"{EN_INDEX.get(r['key'], r['name'])} {pct(r['change_pct'])}" for r in week["indices"]) + "."


def _events_line_en(ev: dict) -> str | None:
    if not ev["events"]:
        return None
    two = sorted(ev["events"], key=lambda e: e.get("kind") == "earnings")[:2]
    title = lambda e: e.get("title_en") or e["title"]
    return (f"{EN_EVENTS.get(ev['label'], 'Coming up')}: "
            + ", ".join(f"{day_text_en(e['date'])} {title(e)}" for e in sorted(two, key=EARN.order_key)) + ".")


def _quiet_line_en(market: dict, quiet: str) -> str:
    q = find(market["indices"], ".IXIC") or find(market["indices"], ".INX")
    head = "US markets were closed for the weekend." if quiet == "weekend" else "US markets were closed overnight for a holiday."
    if q and q.get("change_pct") is not None and q.get("as_of"):
        head += f" {EN_INDEX.get(q['key'], q['name'])} {pct(q['change_pct'])} on {day_text_en(q['as_of'])}."
    return head


def _macro_line_en(market: dict) -> str | None:
    parts = []
    for k in ("us10y", "usdkrw"):
        q = find(market["macro"], k)
        if q and q.get("value") is not None:
            parts.append(f"{EN_MACRO[k]} {value_text_en(q)} ({change_text(q)})")
    return ("Overnight: " + ", ".join(parts) + ".") if parts else None


def rule_lines_en(mode: str, market: dict, clusters: list[dict], week: dict | None = None,
                  events: dict | None = None, quiet: str | None = None) -> list[str]:
    """rule_lines와 같은 순서의 영어 3줄. 뉴스 묶음은 영어 제목(AI)이 있을 때만 쓴다."""
    fl = find(market["flows"], "KOSPI")
    top = f"Top story: {clusters[0]['headline_en']}" if clusters and clusters[0].get("headline_en") else None
    ev = _events_line_en(events) if events else None
    if mode == "WEEKEND":
        first = [_week_line_en(week), top, ev]
        spare = [_index_line_en(market, ["KOSPI", "KOSDAQ"], True), _index_line_en(market, [".INX", ".IXIC"], True)]
    elif mode == "MORNING" and quiet:
        first = [_quiet_line_en(market, quiet), top, ev]
        spare = [_macro_line_en(market)]
    elif mode == "MORNING":
        first = [_index_line_en(market, [".INX", ".IXIC"], _us_closed(market)),
                 _leaders_line_en(market["leaders"].get("US", []), "US large caps"), top]
        spare = [_macro_line_en(market)]
    else:
        first = [_index_line_en(market, ["KOSPI", "KOSDAQ"], not kr_open(market)), _flow_line_en(fl), top]
        spare = [_leaders_line_en(market["leaders"].get("KR", []), "KOSPI leaders")]
    return [x for x in first + spare if x][:3]


def reason_en(reason: str | None) -> str | None:
    if not reason:
        return None
    if reason == "정기":
        return "Scheduled"
    if reason.startswith("주말 새 소식"):
        return "Weekend update"
    return None  # 긴급은 server.py가 surge_marks(…, "en")으로 따로 만든다


def kr_open(market: dict) -> bool:
    q = find(market["indices"], "KOSPI")
    return bool(q and q.get("status") == "OPEN")


def us_summary(market: dict) -> dict | None:
    """브리핑의 '미국장' 줄: S&P 500·나스닥·다우 등락, 마감 날짜(미국 날짜) 또는 거래 중, 대형주 강세·약세."""
    idx = [find(market["indices"], k) for k in (".INX", ".IXIC", ".DJI")]
    idx = [q for q in idx if q and q.get("change_pct") is not None]
    if not idx:
        return None
    up, down, n = _movers(market["leaders"].get("US", []))
    pick = lambda r: {"name": r["name"], "name_en": r.get("name_en"), "change_pct": r["change_pct"], "url": r.get("url")}
    return {"open": idx[0].get("status") == "OPEN", "date": (idx[0].get("as_of") or "")[:10],
            "indices": [{"name": q["name"], "change_pct": q["change_pct"], "url": q.get("url")} for q in idx],
            "leaders": {"n": n, "up": len(up), "best": pick(up[0]) if up else None, "worst": pick(down[0]) if down else None}}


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


# ---------------------------------------------------------------- AI(Gemini)

class MacroComment(BaseModel):
    key: str = Field(description="usdkrw, us10y, wti, btc 중 하나")
    easy_comment: str = Field(description="오늘 이 수치의 움직임이 증시에 주는 의미를 초보자 눈높이 한 문장(25자 이내)으로. 움직임이 작아 할 말이 없으면 빈 문자열")


class NewsCluster(BaseModel):
    headline: str = Field(description="같은 이슈 기사들을 하나로 묶은 대표 헤드라인")
    summary: str = Field(description="핵심 내용 한 문장(40자 이내) 요약. 주어진 제목에 없는 사실은 쓰지 않는다")
    related_tags: List[str] = Field(description="관련 섹터·종목 태그 1~3개 (예: ['#반도체', '#엔비디아'])")
    article_ids: List[int] = Field(description="이 이슈에 속한 기사 번호들")
    # 영어 칸은 비어도 된다: 모델이 빼먹어도 한국어 브리핑까지 버려지지 않게(빠지면 화면은 한국어 원문)
    headline_en: str = Field("", description="headline을 영어로 옮긴 것(영어 화면용). 한글 없이. "
                             "한국 시장 고유 용어는 해외 독자가 알 수 있게 짧게 풀어 쓴다(예: 사이드카 → sidecar (program-trading pause), "
                             "서킷브레이커 → circuit breaker (market-wide halt), 밸류업 → Value-up (shareholder-return reform), "
                             "재벌 → chaebol (family-run conglomerate), 신용융자 → margin loans)")
    summary_en: str = Field("", description="summary를 영어 한 문장으로 옮긴 것. 한글 없이. 한국 고유 용어는 headline_en처럼 풀어 쓴다")
    related_tags_en: List[str] = Field(default_factory=list, description="related_tags를 같은 순서로 영어로 (예: ['#Semiconductors', '#Nvidia'])")


class CommuterBriefing(BaseModel):
    three_line_summary: List[str] = Field(description="출퇴근길 3줄 핵심 브리핑. 확인된 사실 중심, 각 줄 40자 이내")
    three_line_summary_en: List[str] = Field(default_factory=list, description="three_line_summary 3줄을 같은 순서로 영어로 옮긴 것(영어 화면용). "
                                             "짧은 영어 기사체, 한글 없이. 지수·종목은 영어 이름(KOSPI, Samsung Electronics), "
                                             "원화 금액은 ₩와 bn/tn(예: ₩573.3bn)")
    macro_comments: List[MacroComment]
    top_news: List[NewsCluster] = Field(description="중요한 이슈 3~5개")


def _facts(mode: str, market: dict, temp: dict, items: list[dict], week: dict | None = None,
           events: dict | None = None, quiet: str | None = None, now: datetime | None = None) -> str:
    sub = QUIET_SUB[quiet] if quiet else MODES[mode]["sub"]
    L = [f"[모드] {mode} ({MODES[mode]['label']} · {sub})"]
    if mode == "WEEKEND":
        L.append("[장 상태] 주말이라 한국·미국 증시가 모두 쉽니다. 아래 시세·수급은 마지막 거래일(보통 금요일) 마감 값입니다.")
    if quiet:
        q = find(market["indices"], ".INX") or {}
        why = "주말이라" if quiet == "weekend" else "휴장으로"
        L.append(f"[간밤 미국장] {why} 열리지 않았습니다. 아래 미국 지수는 {(q.get('as_of') or '')[:10]}(미국 날짜) 마감 값입니다.")
    if week:
        L.append("[이번 주 등락] 지난주 마지막 종가 → 이번 주 마지막 종가")
        for r in week["indices"]:
            daily = ", ".join(f"{day_text(x['date'])} {pct(x['change_pct'])}" for x in r["daily"])
            L.append(f"- {r['name']}: {pct(r['change_pct'])} (날마다: {daily})")
    if events:
        L.append(f"[{events['label']} 일정]" + ("" if events["events"] else " 없음"))
        for e in events["events"]:
            L.append(f"- {day_text(e['date'])} {e.get('time_kst', '')} {e['title']}: {e.get('why', '')}")
    earn = earnings_near(mode, now) if now and mode != "WEEKEND" else []
    if earn:
        L.append(f"[실적 발표 일정] 지금 {now:%m/%d %H:%M}. 발표 일정만 있습니다. 결과 숫자는 뉴스 헤드라인에 있을 때만 씁니다.")
        for e in earn:
            L.append(f"- {_when_rel(e)} {e['title']}({'미국' if e['country'] == 'US' else '국내'}): {e['why']}")
    L += [f"[시장 온도] {temp['score']} / 100 ({temp['label']})", "[지수]"]
    for q in market["indices"]:
        if q.get("value") is None:
            continue
        L.append(f"- {q['name']}: {q['value']:,.2f} ({pct(q.get('change_pct'))}), 기준 {q.get('as_of', '')[:16]}, 상태 {q.get('status')}")
    L.append("[매크로]")
    for q in market["macro"]:
        L.append(f"- {q['key']} {q['name']}: {value_text(q)} ({change_text(q)})")
    for fl in market["flows"]:
        L.append(f"[{fl['market']} 수급 {fl['date']}] 외국인 {eok(fl['foreign'])}, 기관 {eok(fl['institution'])}, "
                 f"개인 {eok(fl['individual'])}" + (f" / 오른 종목 {fl['rise']}, 내린 종목 {fl['fall']}" if fl.get("rise") is not None else ""))
    for mkt, rows in market["leaders"].items():
        if rows:
            L.append(f"[{mkt} 시총 상위 등락] " + ", ".join(f"{r['name']} {pct(r['change_pct'])}" for r in rows))
    L.append("[뉴스 헤드라인]")
    for it in items:
        L.append(f"[{it['id']}] {it['title']} ({it['source']}, {(it['published'] or '')[5:16]})")
    return "\n".join(L)


def _mode_rule(mode: str, events: dict | None, quiet: str | None) -> str:
    """모드마다 3줄에 무엇을 쓸지. 평일 출근·장중·퇴근은 원래대로(빈 문자열)."""
    label = (events or {}).get("label", "다음 주")
    if mode == "WEEKEND":
        return f"""
[주말 브리핑]
지금은 주말이라 한국·미국 증시가 모두 쉽니다. 3줄은 이 순서로 씁니다.
1줄: 이번 주 한국·미국 증시가 어떻게 움직였고 왜 그랬는지([이번 주 등락] 숫자를 씁니다).
2줄: 주말 사이 나온 큰 소식. 주말 기사가 없으면 이번 주 가장 큰 이슈.
3줄: {label} 볼 일정([{label} 일정]에 있는 것만. 없으면 이번 주 흐름에서 계속 볼 점).
'오늘', '간밤'은 쓰지 않고 '이번 주', '금요일'처럼 씁니다. 다음 주 시장을 점치지 않습니다.
"""
    if quiet:
        why = "주말이라" if quiet == "weekend" else "휴장으로"
        return f"""
[간밤 미국장 없음]
간밤 미국장은 {why} 열리지 않았습니다. 미국 숫자를 간밤 소식처럼 쓰지 않습니다. 3줄은 이 순서로 씁니다.
1줄: 미국장이 쉬었다는 것과 마지막 거래일 흐름 한마디.
2줄: 그 사이 나온 큰 소식.
3줄: {label} 볼 일정([{label} 일정]에 있는 것만. 없으면 오늘 국내 장에서 볼 점).
"""
    return ""


def ai_briefing(mode: str, market: dict, temp: dict, items: list[dict], week: dict | None = None,
                events: dict | None = None, quiet: str | None = None, now: datetime | None = None) -> CommuterBriefing | None:
    if not ai.enabled():
        return None
    prompt = f"""당신은 출퇴근길 직장인이 시장 상황을 3분 만에 이해하도록 돕는 금융 브리핑 에디터입니다.
현재 모드는 [{mode}]입니다. 아래 시세·수급·뉴스만 근거로 지정된 스키마에 맞춰 브리핑을 쓰세요.

[작성 원칙]
1. 어려운 금융 용어는 쉬운 일상 언어로 풉니다. 기사 제목에 명시된 이유만 보도된 설명으로 쓰고, 가격 움직임과 뉴스가 함께 있다는 이유만으로 인과관계를 단정하지 않습니다.
2. 숫자는 아래 데이터에 있는 것만 씁니다. 지어내지 않습니다. 뉴스 제목에 없는 사실도 쓰지 않습니다.
3. 매수·매도 권유, 목표가, '지금 사라/팔아라' 같은 표현은 쓰지 않습니다.
4. 중복되는 헤드라인은 하나의 이슈로 묶어 중요한 순서로 3~5개를 고르고, 각 이슈의 기사 번호를 article_ids에 적습니다.
5. 문장은 합니다체로, 최대한 짧게 씁니다. 꾸밈말과 빈말은 뺍니다.
6. '훈풍', '한파', '찬바람' 같은 날씨 비유는 쓰지 않습니다.
7. 이름이 _en으로 끝나는 칸은 같은 내용을 영어로 옮깁니다(영어 화면용). 한국어 칸에 없는 내용은 더하지 않습니다.
{_mode_rule(mode, events, quiet)}
{_facts(mode, market, temp, items, week, events, quiet, now)}
"""
    return ai.structured(prompt, CommuterBriefing)


def _ai_clusters(b: CommuterBriefing, items: list[dict]) -> list[dict]:
    by_id = {it["id"]: it for it in items}
    out = []
    for c in b.top_news[:5]:
        arts = [by_id[i] for i in dict.fromkeys(c.article_ids) if i in by_id]
        if not arts:
            continue  # 근거 기사가 없는 묶음은 버린다
        en = lambda x: x.strip() if x and x.strip() and not HANGUL.search(x) else None  # 한글이 섞이면 버린다
        tags_en = [x for x in (en(t) for t in c.related_tags_en[:3]) if x]
        out.append({
            "headline": c.headline.strip(),
            "summary": c.summary.strip(),
            "tags": [t if t.startswith("#") else f"#{t}" for t in c.related_tags[:3]],
            "headline_en": en(c.headline_en),
            "summary_en": en(c.summary_en),
            "tags_en": [t if t.startswith("#") else f"#{t}" for t in tags_en],
            "count": len(arts),
            "articles": arts[:3],
            "sources": sorted({a["source"] for a in arts if a["source"]}),
        })
    return out


# ---------------------------------------------------------------- 브리핑 한 벌

def make_briefing(mode: str, market: dict, items: list[dict], now: datetime, reason: str,
                  previous: dict | None = None, reason_en_text: str | None = None,
                  news_at: str | None = None) -> dict:
    temp = temperature(market)
    rule_clusters = newsmod.cluster(items)
    quiet = us_quiet(market, now) if mode == "MORNING" else None
    week = week_summary(market, now) if mode == "WEEKEND" else None
    events = week_events(now) if mode == "WEEKEND" or quiet else None
    result = {
        "mode": mode, "at": now.isoformat(timespec="minutes"), "slot": slot_for(mode, now), "reason": reason,
        "kr_open": kr_open(market),
        "temperature": temp, "by": "rules", "model": None,
        "label": temp["label"],
        "reason_en": reason_en_text or reason_en(reason),
        "lines": rule_lines(mode, market, rule_clusters, week, events, quiet),
        "lines_en": rule_lines_en(mode, market, rule_clusters, week, events, quiet),
        "macro_comments": {q["key"]: macro_today(q) for q in market["macro"]},
        "clusters": rule_clusters,
        "basis": {
            "quotes_at": market.get("fetched_at"),
            "kospi": {k: v for k, v in (find(market["indices"], "KOSPI") or {}).items()
                      if k in ("as_of", "change_pct")},
            "flow": {k: v for k, v in (find(market["flows"], "KOSPI") or {}).items()
                     if k in ("date", "foreign", "institution")},
            "news_at": news_at,
            "headlines": [{k: it.get(k) for k in ("title", "source", "link", "published")} for it in items],
        },
        "seen": sorted({_seen_key(it["title"]) for it in items}),  # 주말에 '새 큰 소식'을 가릴 때 쓴다(화면엔 안 보냄)
    }
    if previous and temp["score"] is not None:
        score = (previous.get("temperature") or {}).get("score")
        if isinstance(score, int) and previous.get("at"):
            try:
                prev_at = datetime.fromisoformat(previous["at"])
            except (ValueError, TypeError):
                log.warning("직전 브리핑 작성 시각을 읽지 못해 온도 비교를 생략합니다")
            else:
                if prev_at.tzinfo and prev_at < now.replace(second=0, microsecond=0):
                    result["previous"] = {"at": previous["at"], "score": score}
    try:
        b = ai_briefing(mode, market, temp, items, week, events, quiet, now)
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
            result["model"] = ai.model_name()
            for m in b.macro_comments:
                if m.key in result["macro_comments"] and m.easy_comment.strip():
                    result["macro_comments"][m.key] = m.easy_comment.strip()
            if len(clusters) >= 3:
                result["clusters"] = clusters
                result["clusters_by"] = "ai"  # 화면의 'AI 요약' 표시용(묶음은 규칙으로 남을 수도 있다)
                result["lines_en"] = rule_lines_en(mode, market, clusters, week, events, quiet)  # 'Top story'에 영어 제목
            lines_en = [x.strip() for x in b.three_line_summary_en if x.strip() and not HANGUL.search(x)][:3]
            if len(lines_en) == 3:
                result["lines_en"] = lines_en
                result["lines_en_by"] = "ai"
    return result


# ---------------------------------------------------------------- 급변 감지

def surge_marks(market: dict, today: str, lang: str = "ko") -> dict[str, str]:
    """지금 넘은 급변 문턱들. 키가 처음 보이면 긴급 브리핑 한 번. lang='en'이면 값(이유 글)만 영어."""
    marks = {}
    for code in ("KOSPI", "KOSDAQ"):
        q = find(market["indices"], code)
        p = (q or {}).get("change_pct")
        if p is None or abs(p) < SURGE_PCT or (q.get("as_of") or today)[:10] != today:  # 지난 거래일 등락은 급변이 아니다
            continue
        level = int(abs(p) - SURGE_PCT)  # 1.5%, 2.5%, 3.5% … 마다 한 번
        marks[f"{today}:{code}:{'up' if p > 0 else 'down'}:{level}"] = f"{EN_INDEX[code] if lang == 'en' else q['name']} {pct(p)}"
    fl = find(market["flows"], "KOSPI")
    f = (fl or {}).get("foreign")
    if f is not None and abs(f) >= FOREIGN_EOK and (fl.get("date") or today) == today:
        level = int(abs(f) // FOREIGN_EOK)
        marks[f"{today}:foreign:{'buy' if f > 0 else 'sell'}:{level}"] = (
            f"Foreign investors net {'bought' if f > 0 else 'sold'} {eok_en(f)}" if lang == "en"
            else f"외국인 {'순매수' if f > 0 else '순매도'} {eok(abs(f))}")
    return marks
