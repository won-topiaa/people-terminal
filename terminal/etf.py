"""ETF 섹터: 오늘 가장 많이 오른·내린 섹터, 섹터별 ETF의 1개월·3개월 수익률과 변동성.

- 목록: 네이버 증권 ETF 전체 시세(한 번에 1,000여 개). 1분마다.
- 섹터: ETF 이름의 낱말로 나눈다(SECTORS 순서대로 먼저 맞는 것). 레버리지·인버스·단일종목·현금성(머니마켓·CD금리)은 뺀다.
- 섹터 등락: 그 섹터 ETF 등락률의 가운데 값(중앙값). 큰 ETF 하나에 끌려가지 않게.
- 변동성: 최근 20거래일 하루 수익률의 표준편차(%) = '하루에 보통 이만큼 움직인다'.
  일별 가격은 섹터마다 시가총액 상위 ETF만 받고 6시간 동안 다시 쓴다.
"""
from __future__ import annotations

import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from . import names as N
from . import sources as S

LIST_URL = "https://finance.naver.com/api/sise/etfItemList.nhn?etfType=0&targetColumn=market_sum&sortOrder=desc"
CHART_URL = "https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={s}&endDateTime={e}"
PAGE_URL = "https://m.stock.naver.com/domestic/stock/{code}/total"
HISTORY_TTL = 6 * 3600
PER_SECTOR = 10

EXCLUDE = re.compile(r"레버리지|인버스|2X|3X|곱버스|단일종목|머니마켓|CD\S*금리|KOFR|SOFR|단기|전단채|MMF|혼합|TDF|TRF")

# (id, 이름, 이름 낱말). 위에서부터 먼저 맞는 섹터로 넣는다.
# 'AI반도체'는 반도체, 'AI전력'은 전력, '금융채'는 채권, '신재생에너지'는 친환경으로 가도록 순서를 맞췄다.
SECTORS = [
    ("gold", "금·원자재", r"골드|금현물|금선물|KRX금|국제금|금액티브|은선물|은액티브|실버|구리|원자재|농산물"),
    ("bond", "채권", r"국채|국공채|국고채|채권|회사채|금융채|특수채|은행채|여전채|통안채|장기채|크레딧|TLT"),
    ("battery", "2차전지", r"2차전지|이차전지|배터리|리튬|전기차"),
    ("green", "친환경에너지", r"신재생|태양광|수소|ESS|풍력|탄소"),
    ("oil", "원유·에너지", r"원유|WTI|천연가스|에너지"),
    ("semi", "반도체", r"반도체|HBM|메모리|필라델피아|TSMC|파운드리"),
    ("power", "전력·원자력", r"전력|원자력|원전|SMR|전기설비|그리드|유틸리티"),
    ("ship", "조선", r"조선"),
    ("defense", "방산·우주", r"방산|우주"),
    ("robot", "로봇", r"로봇|휴머노이드"),
    ("bio", "바이오·헬스", r"바이오|헬스케어|제약|의료|비만"),
    ("auto", "자동차", r"자동차|현대차그룹|모빌리티"),
    ("fin", "금융", r"은행|금융|증권|보험"),
    ("build", "건설·소재", r"건설|철강|화학|소재|기계"),
    ("content", "게임·콘텐츠", r"게임|K-?POP|엔터|미디어|콘텐츠|컨텐츠"),
    ("consumer", "화장품·소비", r"화장품|뷰티|소비재|음식료|여행"),
    ("ai", "AI·빅테크", r"AI|(?<![A-Za-z])IT(?![A-Za-z])|인공지능|빅테크|테크|FANG|매그니피센트|클라우드|소프트웨어|인터넷|플랫폼"
                       r"|엔비디아|구글|테슬라|애플|마이크로소프트|아마존|메타"),
    ("dividend", "배당·커버드콜", r"배당|커버드콜|인컴|리츠"),
    ("china", "중국", r"중국|차이나|항셍|CSI|홍콩"),
    ("japan", "일본", r"일본|닛케이|니케이|TOPIX"),
    ("emerging", "인도·신흥국", r"인도|Nifty|베트남|VN30|브라질|신흥"),
    ("us", "미국 지수", r"S&P500|S&P 500|나스닥|다우|미국"),
    ("global", "글로벌", r"선진국|월드|글로벌|ACWI|유로|유럽"),
    ("kr", "국내 지수", r"200|코스피|코스닥|KRX300|TOP10|Top5|MSCI Korea|밸류업|그룹|지주|우량주|성장주|가치주|핵심기업|경기방어"),
]
_SECTOR_RE = [(sid, name, re.compile(p)) for sid, name, p in SECTORS]
# 업종이 아닌 묶음(지수·나라·채권·금·배당). 휴대폰 첫 화면의 업종 칸에서만 뺀다
BROAD = {"gold", "bond", "dividend", "china", "japan", "emerging", "us", "global", "kr"}


def classify(name: str) -> tuple[str, str] | None:
    if EXCLUDE.search(name):
        return None
    for sid, sname, rx in _SECTOR_RE:
        if rx.search(name):
            return sid, sname
    return None


ETF_PAGES = "https://m.stock.naver.com/api/stocks/etf?page={}&pageSize=100"  # 예비 경로(시가총액 순 목록, 시총 값은 없다)


def fetch_list() -> list[dict]:
    """ETF 전체 목록: 네이버 금융 목록 → 네이버 모바일 ETF 목록(같은 시세·등락·3개월 수익률, 시총은 없어 None)."""
    return S.via("ETF 목록", [("naver-finance", _fetch_list_finance), ("naver-mobile", _fetch_list_mobile)])


def _fetch_list_mobile() -> list[dict]:
    out, page = [], 1
    while page <= 20:
        d = S._json(ETF_PAGES.format(page))
        rows = d.get("stocks") or []
        for x in rows:
            out.append({"code": x["itemCode"], "name": x["stockName"], "price": S.num(x.get("closePriceRaw") or x.get("closePrice")),
                        "today": S.num(x.get("fluctuationsRatio")), "m3": S.num(x.get("threeMonthEarningRate")),
                        "cap": None, "amount": round(S.num(x.get("accumulatedTradingValueRaw")) / 1e8)
                        if S.num(x.get("accumulatedTradingValueRaw")) is not None else None})
        if len(out) >= int(d.get("totalCount") or 0) or len(rows) < 100:
            break
        page += 1
    if len(out) < 100:
        raise ValueError("ETF 목록이 너무 짧음")
    return out


def _fetch_list_finance() -> list[dict]:
    r = S._S.get(LIST_URL, timeout=10)
    r.raise_for_status()
    out = []
    for x in r.json()["result"]["etfItemList"]:
        out.append({"code": x["itemcode"], "name": x["itemname"], "price": x.get("nowVal"),
                    "today": x.get("changeRate"), "m3": x.get("threeMonthEarnRate"),
                    "cap": x.get("marketSum"), "amount": x.get("amonut")})  # 시가총액·거래대금은 억 원
    return out


def _median(vs: list[float | None]) -> float | None:
    vs = [v for v in vs if v is not None]
    return round(statistics.median(vs), 2) if vs else None


def group(rows: list[dict]) -> list[dict]:
    """섹터별로 묶고 시가총액 순으로 정렬."""
    by: dict[str, dict] = {}
    for r in rows:
        c = classify(r["name"])
        if not c or r.get("today") is None:
            continue
        g = by.setdefault(c[0], {"id": c[0], "name": c[1], "etfs": []})
        g["etfs"].append(r)
    out = []
    for g in by.values():
        g["etfs"].sort(key=lambda r: -(r.get("cap") or 0))
        g["count"] = len(g["etfs"])
        g["today"] = _median([r["today"] for r in g["etfs"]])
        g["m3"] = _median([r["m3"] for r in g["etfs"]])
        out.append(g)
    return out


MIN_MOVE = 0.3  # 이보다 덜 움직인 섹터는 첫 화면 '오른·내린'에 넣지 않는다(채권처럼 거의 안 움직이는 것)


def summary(rows: list[dict], n: int = 3) -> dict:
    """첫 화면용: 오늘 가장 많이 오른 섹터 n개, 가장 많이 내린 섹터 n개(2개 이상 ETF가 있는 섹터만).
    industries = 업종만 모두, 많이 오른 순서(휴대폰 대시보드의 색칠한 칸)."""
    gs = [g for g in group(rows) if g["count"] >= 2]
    gs.sort(key=lambda g: -g["today"])

    def pick(g: dict) -> dict:
        lead = g["etfs"][0]
        return {"id": g["id"], "name": g["name"], "today": g["today"], "count": g["count"],
                "lead": {"code": lead["code"], "name": lead["name"], "today": lead["today"]}}

    return {"up": [pick(g) for g in gs if g["today"] >= MIN_MOVE][:n],
            "down": [pick(g) for g in reversed(gs) if g["today"] <= -MIN_MOVE][:n],
            "industries": [{k: g[k] for k in ("id", "name", "today")} for g in gs if g["id"] not in BROAD]}


# ---------------------------------------------------------------- 일별 가격 → 1개월 수익률·변동성

_HIST = S.TTLCache(1000)


def _history(code: str, today: date) -> list[tuple[str, float]]:
    def get():
        url = CHART_URL.format(code=code, s=(today - timedelta(days=50)).strftime("%Y%m%d"), e=today.strftime("%Y%m%d"))
        return [(str(x["localDate"]), float(x["closePrice"])) for x in S._json(url) if x.get("closePrice")]
    return _HIST.get(code, HISTORY_TTL, get)


def stats(closes: list[tuple[str, float]], price: float | None, today: date) -> dict:
    """지난 거래일 종가로 변동성, 지금 값과 21거래일 전 종가로 1개월 수익률."""
    done = [v for d, v in closes if d < today.strftime("%Y%m%d")]  # 오늘 장중 봉은 뺀다
    out = {"m1": None, "vol": None}
    if len(done) >= 21:
        rets = [(b / a - 1) * 100 for a, b in zip(done[-21:-1], done[-20:])]
        out["vol"] = round(statistics.pstdev(rets), 2)
    now = price or (done[-1] if done else None)
    if now and len(done) >= 21:
        out["m1"] = round((now / done[-21] - 1) * 100, 2)
    return out


def detail(rows: list[dict], today: date, per_sector: int = PER_SECTOR) -> dict:
    gs = group(rows)
    picks = [r for g in gs for r in g["etfs"][:per_sector]]
    errors = []

    def one(r: dict):
        try:
            return r["code"], stats(_history(r["code"], today), r.get("price"), today)
        except Exception as e:
            errors.append(type(e).__name__)
            return r["code"], {"m1": None, "vol": None}

    with ThreadPoolExecutor(max_workers=8) as ex:
        st = dict(ex.map(one, picks))
    sectors = []
    for g in gs:
        etfs = [{**r, **st.get(r["code"], {}), "url": PAGE_URL.format(code=r["code"]), "name_en": N.en(r["name"])}
                for r in g["etfs"][:per_sector]]
        sectors.append({"id": g["id"], "name": g["name"], "count": g["count"], "today": g["today"], "m3": g["m3"],
                        "m1": _median([e.get("m1") for e in etfs]), "vol": _median([e.get("vol") for e in etfs]),
                        "etfs": etfs})
    sectors.sort(key=lambda s: -(s["today"] or 0))
    return {"sectors": sectors, "errors": sorted(set(errors))}
