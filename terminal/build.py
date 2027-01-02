"""화면 한 장에 들어갈 JSON을 만든다.

서버(server.py)는 이 함수들을 주기별로 따로 부르고, 한 번만 돌릴 때는:

    python -m terminal.build                 # web/data/terminal.json 생성
    python -m terminal.build --no-ai         # AI 키가 있어도 규칙 방식으로
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
from datetime import date, datetime

from . import briefing as B
from . import earnings as EARN
from . import sources as S
from . import etf as E
from . import exports as X
from . import krnews as K
from . import filings as FL
from . import foreign as F
from . import groups as G
from . import headlines_en as HE
from . import life as L
from . import names as N
from . import research as RS
from . import retail as R
from . import shorts as SH
from . import targets as TG
from . import world as W
from . import bea_calendar as BC
from . import fomc_calendar as FC
from . import economic_calendar as ECON
from . import macro_note as MN

log = logging.getLogger("terminal.build")


def kr_last_trade_day(market: dict) -> str | None:
    q = B.find(market["indices"], "KOSPI")
    return (q or {}).get("as_of", "")[:10] or None


FX_KEYS = ("usdkrw", "hkdkrw", "cnykrw")


def fx_rates(market: dict | None) -> dict[str, dict | None]:
    """화면의 통화 전환용 환율: {"usdkrw": {"value": 1달러의 원화 값, "as_of": 기준 시각, "source": 출처}, "hkdkrw": …, "cnykrw": …}.
    원/달러는 기존 fx와 같은 값(매크로 칸), 홍콩달러·위안은 이번에 받은 값만. 없으면 None으로 두고 어림값으로 채우지 않는다
    (화면은 그 통화를 '환율 미제공'으로 두고 원화만 보인다)."""
    quotes = (market or {}).get("macro", []) + (market or {}).get("fx_rates", [])
    out = {}
    for key in FX_KEYS:
        q = B.find(quotes, key) or {}
        value = q.get("value")
        ok = isinstance(value, (int, float)) and math.isfinite(value) and value > 0
        out[key] = {"value": value, "as_of": q.get("as_of"), "source": q.get("source") or "Naver Finance"} if ok else None
    return out


def usd_kospi_return(market: dict, usd_view: dict | None) -> dict | None:
    """같은 거래일의 지수·환율 기록으로 달러 기준 수익률을 계산한다."""
    kospi = B.find(market["indices"], "KOSPI") or {}
    row = B.find((usd_view or {}).get("rows", []), "KOSPI") or {}
    usd = B.find(market.get("macro", []), "usdkrw") or {}
    month = row.get("month") or F._window(kospi, usd)
    days = kospi.get("days") or []
    if not month or not days:
        return None
    return {"from": month["from"], "to": days[-1], "krw_pct": month["krw"], "usd_pct": month["usd"]}


def _research_companies() -> dict | None:
    directory = RS.snapshot("companies")
    valuation = F.valuation() or {}
    metrics = {row["code"]: row for row in valuation.get("rows", [])}
    for row in (F.flows() or {}).get("rows", []):
        if row["code"] in metrics:
            metrics[row["code"]].update({k: row.get(k) for k in ("net5", "hold", "hold_chg20")})
    if not directory and not metrics:
        return None
    rows = directory["rows"] if directory else [
        {**r, "market": "KOSPI"} for r in sorted(metrics.values(), key=lambda r: r["cap"], reverse=True)]
    return {"date": directory["through"] if directory else valuation["date"],
            "valuation_date": valuation.get("date"), "directory": directory is not None,
            "metrics": bool(directory and directory.get("metrics")),
            "rows": [_company(row, metrics.get(row["code"], {})) for row in rows]}


SCREENER_FIELDS = ("code", "name", "name_en", "market", "cap", "pbr", "div", "hold", "net5")


def screener_view() -> dict | None:
    """스크리너 전용 종목 목록: 화면이 쓰는 칸만 표(fields + rows 배열)로. 연구 자료 전체(/api/research)보다 몇 배 작다."""
    companies = _research_companies()
    if not companies:
        return None
    return {**{k: companies[k] for k in ("date", "valuation_date", "directory", "metrics")}, "fields": list(SCREENER_FIELDS),
            "rows": [[row.get(k) for k in SCREENER_FIELDS] for row in companies["rows"]]}


def _company(row: dict, top: dict) -> dict:
    """종목 목록 한 줄: 전 종목 지표(네이버 순위 표·투자자 동향)가 없으면 시총 상위 50의 밸류업 판 값으로 채운다."""
    pick = lambda k: row.get(k) if row.get(k) is not None else top.get(k)
    return {**{k: row[k] for k in ("code", "name", "market", "cap")},
            "name_en": row.get("name_en") or top.get("name_en") or N.en(row["name"]),
            **{k: pick(k) for k in ("per", "pbr", "roe", "div", "hold", "net5", "hold_chg20")},
            "url": f"{S.NAVER_M}/domestic/stock/{row['code']}/total"}


def research_view(today: date, life: dict | None) -> dict:
    profiles = RS.snapshot("investors")
    return {"filings": FL.research(today), "semiconductor_exports": (life or {}).get("semiconductor_exports"),
            "companies": _research_companies(), "trade": RS.snapshot("trade"), "logistics": RS.snapshot("logistics"),
            "investor_profiles": profiles, "ownership": G.research_ownership(profiles or {}),
            "industry_exports": X.industry_releases(),
            "industry_cycle": RS.snapshot("industry"),
            "refresh": RS.status()}


NEXT_FOMC_DAYS = 120  # 회의 사이가 가장 길 때(12월 → 1월 말, 7주)도 넉넉히 담는다


def _life(market: dict, life: dict | None, checkpoints: list[dict], today: date | None = None) -> dict:
    """생활 경제 칸: 달러는 매크로 값을 같이 쓰고, 금리 칸엔 다음 금통위를 붙인다."""
    life = life or {}
    usd = B.find(market["macro"], "usdkrw")
    fx = ([{**usd, "name": "달러"}] if usd else []) + list(life.get("fx") or [])
    rates = life.get("rates")
    if rates:
        mpc = next((e for e in checkpoints if "금통위" in e["title"]), None)
        rates = {**rates, "next_mpc": {"date": mpc["date"], "d_day": mpc["d_day"]} if mpc else None,
                 "items": rates["items"] + _kr_us_spread(rates, B.find(market["macro"], "us10y"))}
    return {"rates": rates, "fx": [{k: q.get(k) for k in ("key", "name", "value", "change", "change_pct", "spark", "url", "status", "as_of")} for q in fx],
            "usd_broad": life.get("usd_broad"), "semiconductor_exports": life.get("semiconductor_exports"),
            "house": life.get("house"), "prices": life.get("prices"), "fear_greed": life.get("fg"),
            "semi": life.get("semi"), **_us_rates_keys(_us_rates(market, life, rates, checkpoints, today)), "us_prices": life.get("us_prices"),
            "us_fomc_market": life.get("fomc_market"), "us_cpi_market": life.get("cpi_market")}


def _kr_us_spread(rates: dict, us10y: dict | None) -> list[dict]:
    """한미 10년 금리차(국고채 10년 − 미 국채 10년, %p). 국고채는 전 거래일 종가(ECOS), 미 국채는 지금 시세라
    날짜가 하루 어긋날 수 있어 변화폭은 내지 않는다. 음수면 미국 금리가 더 높다(원화 약세 압력으로 읽는다)."""
    kr = next((x for x in rates.get("items", []) if x["key"] == "ktb10y"), None)
    us = (us10y or {}).get("value")
    if not kr or us is None:
        return []
    return [{"key": "krus10y", "name": "한미 10년 금리차", "value": round(kr["value"] - us, 3), "change": None,
             "as_of": kr["as_of"], "us10y": us}]


def _us_rates_keys(u: dict | None) -> dict:
    """연준 금리(policy)가 있으면 us_rates, 없으면(뉴욕 연준을 못 읽은 때) us_rates_partial로 보낸다.
    예전 화면(검토 중인 토스 묶음)은 us_rates가 있으면 policy를 바로 읽어 null이면 멈춘다. 새 화면은 둘 다 읽는다."""
    if u and not u.get("policy"):
        return {"us_rates": None, "us_rates_partial": u}
    return {"us_rates": u}


def _us_rates(market: dict, life: dict, rates: dict | None, checkpoints: list[dict], today: date | None = None) -> dict | None:
    """금리 칸 '미국': 연준 목표 범위 + 다음 FOMC, 미 국채 2년·10년(10년은 매크로 값), 30년 주담대, 한미 금리차."""
    fed = life.get("fed")
    fomc = next((e for e in checkpoints if "FOMC" in e["title"]), None)
    if not fomc and today:  # 일정 칸은 30일 안만 담는다. 회의는 6~7주 간격이라 그 밖이면 연준 공식 일정에서 직접 찾는다
        fomc = next(iter(FC.events(today, NEXT_FOMC_DAYS)), None)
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
    macro = [{"kind": "macro", **e} for e in checkpoints]  # 지수 이벤트·휴장은 calendar.json에 kind: index
    return sorted(macro + EARN.upcoming(today), key=EARN.order_key)[:limit]


def _etf_en(etf: dict | None) -> dict | None:
    """ETF 섹터 요약의 대표 ETF에 영어 이름(아는 것만)."""
    if not etf:
        return etf
    lead = lambda s: {**s, "lead": {**s["lead"], "name_en": N.en(s["lead"].get("name"))}} if s.get("lead") else s
    return {**etf, "up": [lead(s) for s in etf.get("up", [])], "down": [lead(s) for s in etf.get("down", [])]}


def assemble(market: dict, items: list[dict], brief: dict, now: datetime, news_at: str | None,
             world: dict | None = None, life: dict | None = None, etf: dict | None = None, etf_at: str | None = None,
             overnight: dict | None = None, themes: list[dict] | None = None,
             flow_history: list[dict] | None = None) -> dict:
    """1분 시세 + 30분 뉴스 + 정기·긴급 브리핑을 화면용 한 덩어리로."""
    last_trade_day = kr_last_trade_day(market)
    mode = B.mode_for(now, last_trade_day)
    macro = []
    for q in market["macro"]:
        macro.append({**q, "value_text": B.value_text(q), "change_text": B.change_text(q),
                      "tip": B.TIPS.get(q["key"], ""),
                      # 규칙 한 줄은 지금 숫자로 다시 쓴다(저장된 브리핑의 옛 문장이 남지 않게). AI 문장만 브리핑 시점 것을 쓴다.
                      "today": (brief.get("by") == "ai" and brief["macro_comments"].get(q["key"])) or B.macro_today(q)})
    world = world or {"at": None, "by": "rules", "articles": [], "errors": []}
    brief = {k: v for k, v in brief.items() if k != "seen"}  # 새 소식 가리개는 서버만 쓴다
    if "lines_en" not in brief:  # 영어판이 생기기 전에 저장된 브리핑: 다음 정기 브리핑까지 규칙 영어 3줄로
        brief["lines_en"] = B.rule_lines_en(mode, market, brief.get("clusters") or [])
    t = brief.get("temperature") or {}
    if t.get("score") is not None:  # 저장된 옛 브리핑의 이름표도 지금 구간 이름으로
        brief = {**brief, "label": B.band(t["score"]), "temperature": {**t, "label": B.band(t["score"])}}
    basis = brief.get("basis")
    if basis and basis.get("headlines"):  # 입력 기사: 영어 화면용 제목·언론사(HE가 뒤에서 번역해 둔 것)
        brief = {**brief, "basis": {**basis, "headlines": [HE.label(x) for x in basis["headlines"]]}}
    all_checkpoints = S.checkpoints(now.date(), limit=100)
    checkpoints = all_checkpoints[:12]
    usd_view = F.usd_view(market)
    order = [".INX", ".IXIC", ".DJI", ".VIX", "KOSPI", "KOSDAQ"] if mode == "MORNING" else ["KOSPI", "KOSDAQ", ".INX", ".IXIC", ".DJI", ".VIX"]
    indices = sorted(market["indices"], key=lambda q: order.index(q["key"]) if q["key"] in order else 99)
    out = {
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
        "fx_rates": fx_rates(market),  # 통화 전환(KRW·USD·HKD·CNY)용. 못 받은 통화는 null
        "flows": market["flows"],
        "korea_insight": {"usd_return": usd_kospi_return(market, usd_view), "foreign_flow": flow_history or [],
                          "events": [e for e in all_checkpoints if e.get("country") == "KR"]},
        "leaders": {m: [{**r, "name_en": r.get("name_en") or N.en(r.get("name"))} for r in rows]
                    for m, rows in market["leaders"].items()},
        "heatmap_default": "US" if mode == "MORNING" else "KR",
        "world": {"by": world["by"], "articles": world["articles"]},
        "life": _life(market, life, checkpoints, now.date()),
        "etf": _etf_en(etf) or {"up": [], "down": []},
        "checkpoints": checkpoints[:4],  # 예전 화면(검토 중인 토스 묶음)용. 새 화면은 schedule을 쓴다
        "schedule": schedule(now.date(), checkpoints),
        "bea_calendar_status": BC.status(),
        "economic_calendar": ECON.view(now),
        # 외국인 눈으로 본 한국: 달러 기준 등락 · 밤사이 EWY·ADR · 종목별 외국인 수급 · 주요 공시(영어 요약)
        "usd_view": usd_view,
        "overnight": overnight,
        "foreign": F.flows(),
        "filings": FL.recent(now.date()),
        # 밸류업 판(상위 50 PER·PBR·배당 + 최근 주주환원 공시) · 수출 잠정치(관세청) · 개인 투자자 온도(예탁금·신용융자)
        "valuation": F.valuation(FL.returns_by_code(now.date())),
        "exports": X.latest(),
        "retail": R.view(),
        "shorts": SH.view(last_trade_day),  # 공매도 거래·순보유잔고(거래소) · 대차잔고(금융투자협회)
        # 증권사 코스피 목표치(국내·미국 대표 증권사, 뉴스 제목에서 AI가 뽑고 숫자를 제목과 맞춰 본 것)
        "kospi_targets": TG.kospi_view(now.date(), next((q.get("value") for q in market.get("indices") or [] if q.get("key") == "KOSPI"), None)),
        # 영어 테마 지도(대표 종목) · 한국 언론 영문판 뉴스
        "themes": themes,
        "kr_en": K.latest(),
        "updated": {"quotes": market["fetched_at"], "news": news_at, "briefing": brief["at"],
                    "world": world.get("listed_at") or world["at"], "etf": etf_at},  # listed_at: 새 기사가 AI를 기다리는 동안은 목록을 고른 때
        "errors": market.get("errors", []) + [f"해외 {e}" for e in world.get("errors", [])]
        + list((life or {}).get("errors", [])) + EARN.errors() + F.errors() + FL.errors() + X.errors() + R.errors() + SH.visible_errors(last_trade_day) + K.errors(),
        "sources": [
            {"name": "네이버 증권", "what": "지수·환율·금리·유가·수급·시총 상위", "url": "https://m.stock.naver.com"},
            {"name": "업비트", "what": "비트코인 원화 시세", "url": "https://upbit.com"},
            {"name": "코인베이스", "what": "비트코인 달러 시세(영어 화면)", "url": "https://www.coinbase.com"},
            {"name": "크라켄", "what": "비트코인 달러 시세(코인베이스를 못 받을 때)", "url": "https://www.kraken.com"},
            {"name": "빗썸", "what": "비트코인 원화 시세(업비트를 못 받을 때)", "url": "https://www.bithumb.com"},
            {"name": "Yahoo Finance · FRED", "what": "지수·환율·금리·유가(네이버 증권을 못 받을 때)", "url": "https://finance.yahoo.com"},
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
    # Macro → Korea 노트(data/macro_notes.json + 위 자료로 채운 숫자). 노트가 깨져도 화면 전체는 나가게
    try:
        out["macro_note"] = MN.view(out, now)
    except Exception as e:
        log.warning("Macro→Korea 노트 조립 실패: %s", type(e).__name__)
        out["macro_note"] = None
    return out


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
    FL.load()
    F.load()
    G.load()
    RS.load()
    research = research_view(date.fromisoformat(data["now"][:10]), data["life"])
    (out.parent / "research.json").write_text(json.dumps(research, ensure_ascii=False), encoding="utf-8")
    b = data["briefing"]
    print(f"{out} · {data['mode_label']} · 온도 {b['temperature']['score']} {b['label']} · {b['by']}")
    for line in b["lines"]:
        print("  -", line)
    for e in data["errors"]:
        print("  ! ", e)


if __name__ == "__main__":
    main()
