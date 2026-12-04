"""화면 한 장에 들어갈 JSON을 만든다.

서버(server.py)는 이 함수들을 주기별로 따로 부르고, 한 번만 돌릴 때는:

    python -m terminal.build                 # web/data/terminal.json 생성
    python -m terminal.build --no-ai         # AI 키가 있어도 규칙 방식으로
"""
from __future__ import annotations

import argparse
import json
import math
import os
from datetime import datetime

from . import briefing as B
from . import earnings as EARN
from . import sources as S
from . import etf as E
from . import life as L
from . import world as W


def kr_last_trade_day(market: dict) -> str | None:
    q = B.find(market["indices"], "KOSPI")
    return (q or {}).get("as_of", "")[:10] or None


def usd_kospi_return(market: dict) -> dict | None:
    """같은 날짜의 지수와 원/달러 일별 값으로 계산한 가격지수 수익률."""
    kospi = B.find(market["indices"], "KOSPI") or {}
    fx = B.find(market["macro"], "usdkrw") or {}

    def points(q):
        days, values = q.get("days") or [], q.get("spark") or []
        if len(days) != len(values):
            return {}
        return {day: value for day, value in zip(days, values)
                if isinstance(day, str) and isinstance(value, (int, float))
                and not isinstance(value, bool) and math.isfinite(value) and value > 0}

    indices, rates = points(kospi), points(fx)
    days = sorted(indices.keys() & rates.keys())
    if len(days) < 2:
        return None
    start, end = days[0], days[-1]
    return {"from": start, "to": end,
            "krw_pct": round((indices[end] / indices[start] - 1) * 100, 2),
            "usd_pct": round(((indices[end] / rates[end]) / (indices[start] / rates[start]) - 1) * 100, 2),
            "observations": len(days)}


def _life(market: dict, life: dict | None, checkpoints: list[dict]) -> dict:
    """생활 경제 칸: 달러는 매크로 값을 같이 쓰고, 금리 칸엔 다음 금통위를 붙인다."""
    life = life or {}
    usd = B.find(market["macro"], "usdkrw")
    fx = ([{**usd, "name": "달러"}] if usd else []) + list(life.get("fx") or [])
    rates = life.get("rates")
    if rates:
        mpc = next((e for e in checkpoints if "금통위" in e["title"]), None)
        rates = {**rates, "next_mpc": {"date": mpc["date"], "d_day": mpc["d_day"]} if mpc else None}
    return {"rates": rates, "fx": [{k: q.get(k) for k in ("key", "name", "value", "change", "change_pct", "spark", "url", "status", "as_of")} for q in fx],
            "usd_broad": life.get("usd_broad"), "semiconductor_exports": life.get("semiconductor_exports"),
            "house": life.get("house"), "prices": life.get("prices"), "fear_greed": life.get("fg"),
            "semi": life.get("semi"), "us_rates": _us_rates(market, life, rates, checkpoints), "us_prices": life.get("us_prices")}


def _us_rates(market: dict, life: dict, rates: dict | None, checkpoints: list[dict]) -> dict | None:
    """금리 칸 '미국': 연준 목표 범위 + 다음 FOMC, 미 국채 2년·10년(10년은 매크로 값), 30년 주담대, 한미 금리차."""
    fed = life.get("fed")
    fomc = next((e for e in checkpoints if "FOMC" in e["title"]), None)
    items = []
    for q in (life.get("us2y"), B.find(market["macro"], "us10y")):
        if q and q.get("value") is not None:
            items.append({"key": q["key"], "name": q["name"], "value": q["value"], "change": q.get("change"), "as_of": (q.get("as_of") or "")[:10]})
    two = next((q for q in items if q["key"] == "us2y"), None)
    ten = next((q for q in items if q["key"] == "us10y"), None)
    if two and ten and two.get("as_of") and two["as_of"] == ten.get("as_of"):
        items.append({"key": "us10y2y", "name": "미 국채 장단기 금리차 (10Y-2Y)",
                      "value": round(ten["value"] - two["value"], 3),
                      "change": round(ten["change"] - two["change"], 3)
                      if ten.get("change") is not None and two.get("change") is not None else None,
                      "as_of": ten["as_of"]})
    if life.get("us_mortgage"):
        items.append(life["us_mortgage"])
    if not fed and not items:
        return None
    kr = (rates or {}).get("base", {}).get("value")
    return {"policy": fed, "next_fomc": {"date": fomc["date"], "d_day": fomc["d_day"]} if fomc else None, "items": items,
            "gap": round(kr - fed["high"], 2) if kr is not None and fed else None,  # 한국 − 미국(상단)
            "source": "뉴욕 연준 · 프레디맥 · 네이버 증권"}


def schedule(today, checkpoints: list[dict], limit: int = 40) -> list[dict]:
    """주요 일정 칸: 경제 일정(별 3개, 8개까지)과 실적(30일 안, 회사마다 하나라 31개까지)을 날짜·시각 순으로.
    kind로 화면이 나눠 보여 준다. 실적 시즌에도 경제 일정이 잘리지 않게 넉넉히."""
    macro = [{**e, "kind": "macro"} for e in checkpoints]
    return sorted(macro + EARN.upcoming(today), key=EARN.order_key)[:limit]


def assemble(market: dict, items: list[dict], brief: dict, now: datetime, news_at: str | None,
             world: dict | None = None, life: dict | None = None, etf: dict | None = None, etf_at: str | None = None,
             flow_history: list[dict] | None = None) -> dict:
    """1분 시세 + 30분 뉴스 + 정기·긴급 브리핑을 화면용 한 덩어리로."""
    mode = B.mode_for(now, kr_last_trade_day(market))
    macro = []
    for q in market["macro"]:
        macro.append({**q, "value_text": B.value_text(q), "change_text": B.change_text(q),
                      "tip": B.TIPS.get(q["key"], ""),
                      # 규칙 한 줄은 지금 숫자로 다시 쓴다(저장된 브리핑의 옛 문장이 남지 않게). AI 문장만 브리핑 시점 것을 쓴다.
                      "today": (brief.get("by") == "ai" and brief["macro_comments"].get(q["key"])) or B.macro_today(q)})
    world = world or {"at": None, "by": "rules", "articles": [], "errors": []}
    brief = {k: v for k, v in brief.items() if k != "seen"}  # 새 소식 가리개는 서버만 쓴다
    t = brief.get("temperature") or {}
    if t.get("score") is not None:  # 저장된 옛 브리핑의 이름표도 지금 구간 이름으로
        brief = {**brief, "label": B.band(t["score"]), "temperature": {**t, "label": B.band(t["score"])}}
    all_checkpoints = S.checkpoints(now.date(), limit=100)
    checkpoints = all_checkpoints[:8]
    order = [".INX", ".IXIC", ".DJI", ".VIX", "KOSPI", "KOSDAQ"] if mode == "MORNING" else ["KOSPI", "KOSDAQ", ".INX", ".IXIC", ".DJI", ".VIX"]
    indices = sorted(market["indices"], key=lambda q: order.index(q["key"]) if q["key"] in order else 99)
    return {
        "now": now.isoformat(timespec="seconds"),
        "mode": mode,
        "mode_label": B.MODES[mode]["label"],
        "mode_sub": B.mode_sub(mode, market, now),
        "briefing": brief,
        "us": B.us_summary(market),
        # 주말: 한 주 등락과 다음 주 일정. 미국장이 쉰 출근 시간: 이번 주 일정
        "week": B.week_summary(market, now) if mode == "WEEKEND" else None,
        "week_events": B.week_events(now) if mode == "WEEKEND" or (mode == "MORNING" and B.us_quiet(market, now)) else None,
        "indices": indices,
        "macro": macro,
        "flows": market["flows"],
        "korea_insight": {"usd_return": usd_kospi_return(market), "foreign_flow": flow_history or [],
                          "events": [e for e in all_checkpoints if e.get("country") == "KR"]},
        "leaders": market["leaders"],
        "heatmap_default": "US" if mode == "MORNING" else "KR",
        "world": {"by": world["by"], "articles": world["articles"]},
        "life": _life(market, life, checkpoints),
        "etf": etf or {"up": [], "down": []},
        "checkpoints": checkpoints[:4],  # 예전 화면(검토 중인 토스 묶음)용. 새 화면은 schedule을 쓴다
        "schedule": schedule(now.date(), checkpoints),
        "updated": {"quotes": market["fetched_at"], "news": news_at, "briefing": brief["at"], "world": world["at"], "etf": etf_at},
        "errors": market.get("errors", []) + [f"해외 {e}" for e in world.get("errors", [])]
        + list((life or {}).get("errors", [])) + EARN.errors(),
        "sources": [
            {"name": "네이버 증권", "what": "지수·환율·금리·유가·수급·시총 상위", "url": "https://m.stock.naver.com"},
            {"name": "업비트", "what": "비트코인 원화 시세", "url": "https://upbit.com"},
            {"name": "구글 뉴스", "what": "증시 헤드라인", "url": "https://news.google.com"},
            {"name": "Reuters·AP·CNBC·Yahoo Finance·BBC·Guardian·Investing.com", "what": "해외 기사 RSS(제목·요약만, 무료로 읽히는 곳)", "url": None},
            {"name": "한국은행 ECOS", "what": "금리·물가", "url": "https://ecos.bok.or.kr"},
            {"name": "뉴욕 연준", "what": "미국 기준금리(목표 범위)", "url": "https://www.newyorkfed.org/markets/reference-rates/effr"},
            {"name": "미 노동통계국(BLS)", "what": "미국 소비자물가", "url": "https://www.bls.gov/cpi/"},
            {"name": "프레디맥", "what": "미국 30년 주담대 금리(주간)", "url": "https://www.freddiemac.com/pmms"},
            {"name": "Nasdaq", "what": "미국 기업 실적 발표일", "url": "https://www.nasdaq.com/market-activity/earnings"},
            {"name": "DART", "what": "국내 기업 실적 설명회 일정(공시)", "url": "https://dart.fss.or.kr"},
            {"name": "원토피아 아파트 공포탐욕지수", "what": "집", "url": L.APT_SITE},
            {"name": "실질 공포탐욕지수", "what": "CNN·실질 공포탐욕지수", "url": L.RFG_SITE},
        ],
    }


def build_once(use_ai: bool = True, previous: dict | None = None) -> tuple[dict, dict]:
    now = S.now_kst()
    market = S.collect_market()
    mode = B.mode_for(now, kr_last_trade_day(market))
    items = S.news(B.news_key(mode, market, now))
    try:
        EARN.refresh(now)  # 한 번 돌릴 땐 기다려서 받는다(서버는 뒤에서)
    except Exception as e:
        print(f"! 실적 일정 못 받음: {type(e).__name__}")
    if not use_ai:
        for k in ("GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI"):
            os.environ.pop(k, None)
    brief = B.make_briefing(mode, market, items, now, reason="정기", previous=previous)
    world = W.world_top(now, use_ai=use_ai)
    rows = E.fetch_list()
    etf_at = S.now_kst().isoformat(timespec="seconds")
    data = assemble(market, items, brief, now, now.isoformat(timespec="seconds"), world, L.collect(now.date()),
                    E.summary(rows), etf_at=etf_at)
    return data, {"at": etf_at, **E.detail(rows, now.date())}


def main() -> None:
    ap = argparse.ArgumentParser(description="출퇴근 3분 브리핑 JSON 한 번 만들기")
    ap.add_argument("--out", default=str(S.ROOT / "web" / "data" / "terminal.json"))
    ap.add_argument("--no-ai", action="store_true")
    a = ap.parse_args()
    out = S.Path(a.out)
    previous = None
    if out.exists():
        try:
            previous = json.loads(out.read_text(encoding="utf-8")).get("briefing")
        except (json.JSONDecodeError, AttributeError):
            print(f"! {out}: 기존 자료를 읽지 못해 직전 브리핑 비교를 생략합니다.")
    data, etf_detail = build_once(use_ai=not a.no_ai, previous=previous)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (out.parent / "etf.json").write_text(json.dumps(etf_detail, ensure_ascii=False), encoding="utf-8")
    b = data["briefing"]
    print(f"{out} · {data['mode_label']} · 온도 {b['temperature']['score']} {b['label']} · {b['by']}")
    for line in b["lines"]:
        print("  -", line)
    for e in data["errors"]:
        print("  ! ", e)


if __name__ == "__main__":
    main()
