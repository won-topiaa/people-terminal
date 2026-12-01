"""영어 테마 지도 — 외국인이 한국 주식을 고르는 주제별 대표 종목과 오늘·1주·1개월 움직임.

- 테마와 종목은 손으로 고른다(대표 종목 4~5개). 종목 코드는 네이버 시세로 확인한 것(2026-12-01).
- 오늘 등락은 네이버 묶음 시세(polling, 한 번에 여러 종목) 1분 캐시, 1주·1개월은 일별 종가(30분 캐시)로 계산한다.
- 테마 값 = 종목 등락의 단순 평균(대형주에 끌려가지 않게). 매수·매도 신호가 아니다.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from . import names as N
from . import sources as S

# (id, 한국어 이름, 영어 이름, 한 줄(한), 한 줄(영), ETF 섹터 id(etf.py), 종목 코드)
THEMES = [
    ("ai-chips", "AI 반도체·HBM", "AI chips & HBM", "AI 서버용 메모리(HBM)와 장비·부품.", "Memory for AI servers (HBM) and chip equipment.",
     "semi", ["005930", "000660", "042700", "007660", "058470"]),
    ("battery", "2차전지", "Batteries", "전기차·에너지저장장치 배터리와 소재.", "EV and energy-storage batteries and materials.",
     "battery", ["373220", "006400", "247540", "003670", "086520"]),
    ("ships", "조선", "Shipbuilding", "LNG 운반선·군함 수주.", "LNG carriers and naval ship orders.",
     "ship", ["009540", "329180", "042660", "010140"]),
    ("defense", "방산", "Defense", "무기 수출(전차·자주포·전투기·미사일).", "Arms exports: tanks, howitzers, fighter jets, missiles.",
     "defense", ["012450", "064350", "047810", "079550", "272210"]),
    ("power", "원전·전력기기", "Nuclear & power grid", "원전 수출과 AI 데이터센터 전력 설비.", "Nuclear exports and power gear for AI data centers.",
     "power", ["034020", "052690", "015760", "267260", "010120", "298040"]),
    ("beauty", "K-뷰티", "K-beauty", "한국 화장품의 미국·유럽 수출.", "Korean cosmetics exports to the US and Europe.",
     "consumer", ["090430", "278470", "192820", "161890", "257720"]),
    ("content", "K-콘텐츠·게임", "K-content & games", "K-팝·드라마·게임.", "K-pop, dramas and games.",
     "content", ["352820", "035900", "041510", "035760", "259960"]),
    ("bio", "바이오", "Biotech", "위탁생산·바이오시밀러·신약 기술 수출.", "Contract manufacturing, biosimilars and drug licensing.",
     "bio", ["207940", "068270", "196170", "000100"]),
]
POLL = "https://polling.finance.naver.com/api/realtime/domestic/stock/"
QUOTE_TTL = 60
_Q = S.TTLCache(50)


def batch_quotes(codes: list[str]) -> dict[str, dict]:
    """여러 종목의 지금 시세를 한 번에(네이버 polling). 코드 → {name, price, change_pct, status}."""
    key = ",".join(codes)

    def get():
        d = S._json(POLL + key)
        out = {}
        for x in d.get("datas") or []:
            out[x["itemCode"]] = {"name": x.get("stockName"), "price": S.num(x.get("closePrice")),
                                  "change_pct": S._signed(S.num(x.get("fluctuationsRatio")), x.get("compareToPreviousPrice")),
                                  "status": x.get("marketStatus")}
        return out
    return _Q.get(key, QUOTE_TTL, get)


def closes(code: str) -> list[float]:
    """최근 약 30거래일 종가(오래된 것부터). 30분 캐시(sources._history)."""
    today = S.now_kst().date()
    rows = S._history(f"{S.NAVER_API}/chart/domestic/item/{code}/day?startDateTime="
                      f"{(today - timedelta(days=45)).strftime('%Y%m%d')}&endDateTime={today.strftime('%Y%m%d')}")
    return [float(x["closePrice"]) for x in rows if x.get("closePrice")]


def _back(cs: list[float], price: float | None, n: int) -> float | None:
    """n거래일 전 종가 대비(지금 값이 있으면 지금 값으로)."""
    if len(cs) <= n:
        return None
    now = price or cs[-1]
    return round((now / cs[-1 - n] - 1) * 100, 2)


def _avg(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def view(etf_sectors: dict[str, dict] | None = None) -> list[dict]:
    codes = sorted({c for *_, cs in THEMES for c in cs})
    q = batch_quotes(codes)
    N.want(x["name"] for x in q.values())
    with ThreadPoolExecutor(max_workers=8) as ex:
        hist = dict(zip(codes, ex.map(lambda c: _safe_closes(c), codes)))
    out = []
    for tid, ko, en, why, why_en, etf_id, cs in THEMES:
        stocks = []
        for c in cs:
            x = q.get(c)
            if not x:
                continue
            h = hist.get(c) or []
            stocks.append({"code": c, "name": x["name"], "name_en": N.en(x["name"]), "price": x["price"],
                           "change_pct": x["change_pct"], "w1": _back(h, x["price"], 5), "m1": _back(h, x["price"], 20)})
        if not stocks:
            continue
        etf = (etf_sectors or {}).get(etf_id)
        out.append({"id": tid, "name": ko, "name_en": en, "why": why, "why_en": why_en,
                    "today": _avg(s["change_pct"] for s in stocks), "w1": _avg(s["w1"] for s in stocks), "m1": _avg(s["m1"] for s in stocks),
                    "etf": {"id": etf_id, "name": etf["name"], "today": etf.get("today"), "m1": etf.get("m1")} if etf else None,
                    "stocks": stocks})
    return out


def _safe_closes(code: str) -> list[float]:
    try:
        return closes(code)
    except Exception:
        return []
