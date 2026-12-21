"""생활 경제: 금리 · 환율 · 집 · 물가.

- 금리·물가: 한국은행 ECOS(.env의 ECOS_KEY). 기준금리·국고채는 매일, 예금·대출 금리와 소비자물가는 매달 바뀐다.
- 미국 금리·물가(키 없음): 기준금리 = 뉴욕 연준 EFFR 자료의 목표 범위(상·하단), 30년 주담대 = 프레디맥 주간 조사(PMMS),
  미 국채 2년 = 네이버 증권, 소비자물가·근원물가 = 미 노동통계국(BLS) 공개 API v1(하루 25번 한도라 6시간 파일 캐시).
  BLS를 못 읽으면 FRED의 같은 비계절조정 지수(CPIAUCNS·CPILFENS)를 쓴다. 없는 달은 보간하지 않는다.
- 환율: 네이버 증권(하나은행 고시) — 엔(100엔)·유로·위안. 달러는 매크로 칸 값을 같이 쓴다.
- 집: 원토피아 아파트 공포탐욕지수 공개 API(키 없음, 매달 갱신). 화면에 '자료: 원토피아 아파트 공포탐욕지수'를 적는다.
- 공포탐욕지수: 실질 공포탐욕지수(RFG) 공개 snapshot.json 한 장에서 CNN 공포·탐욕 지수(기존)와
  실질 공포탐욕지수(S&P 500·나스닥 100)를 함께 받는다. 미국 장 마감 뒤 하루 한 번(07:20 KST쯤) 바뀐다.
- 예측시장: 다음 FOMC 결정·다음 미국 CPI(전년 대비)의 Kalshi 시세(terminal/predict.py, 5분 캐시).

오류 문구에는 예외 이름만 남긴다. requests 오류 문구엔 주소가 들어가고, ECOS 주소엔 키가 들어 있다.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import time
from datetime import date, timedelta

import requests

from . import predict as PR
from . import semi as SEMI
from . import sources as S

log = logging.getLogger("terminal.life")

ECOS = "https://ecos.bok.or.kr/api/StatisticSearch"
APT = "https://aptfeargreed.com/api/v1/latest.json"
APT_SITE = "https://aptfeargreed.com/"
APT_REGIONS = ["경기", "인천", "부산", "대구", "대전", "광주", "울산"]
RFG = "https://won-topiaa.github.io/Real-Fear-Greed-Index/v1/snapshot.json"
RFG_SITE = "https://won-topiaa.github.io/Real-Fear-Greed-Index/"
FX = [("FX_JPYKRW", "jpy", "엔(100엔)"), ("FX_EURKRW", "eur", "유로"), ("FX_CNYKRW", "cny", "위안")]
NYFED = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"
PMMS = "https://www.freddiemac.com/pmms/docs/PMMS_history.csv"
BLS = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_CPI, BLS_CORE = "CUUR0000SA0", "CUUR0000SA0L1E"  # 도시 소비자물가(계절 조정 전) 전체 · 식품·에너지 뺀 근원
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_PRICES = {BLS_CPI: "CPIAUCNS", BLS_CORE: "CPILFENS"}
BROAD_DOLLAR = "DTWEXBGS"  # 연준 무역가중 광의 달러지수(재화·서비스)
# FRED가 막히면 같은 지수를 연준 H.10 자료 내려받기에서(광의·주요국·OITP 달러지수 묶음, 최근 30일, 열 JRXWTFB_N.B)
H10_DOLLAR = ("https://www.federalreserve.gov/datadownload/Output.aspx?rel=H10&series=122e3bcb627e8e53f1bf72a1a09cfb81"
              "&lastobs=30&from=&to=&filetype=csv&label=include&layout=seriescolumn")
H10_BROAD = "JRXWTFB_N.B"
# GCE 서버에서 FRED CSV는 크롬 흉내 UA면 응답이 멈추고 우리 이름 UA면 바로 온다
FRED_UA = "workers-terminal/1.0 (+https://workersterminal.com)"

_CACHE = S.TTLCache(100)
# BLS v1은 IP당 하루 25번. 배포·재시작 때마다 다시 묻다가 한도에 걸린 적이 있어 마지막 값을 파일에 둔다
US_PRICES_PATH = S.CACHE / "us_prices.json"
US_PRICES_TTL = 6 * 3600
_FAILED: dict[str, tuple[float, str, int]] = {}  # 항목 → (못 받은 시각, 오류 이름, 연속 실패 수). 곧바로 다시 두드리지 않게


def cached(key: str, ttl: float, fn):
    return _CACHE.get(key, ttl, fn)


# ---------------------------------------------------------------- ECOS

class EcosError(RuntimeError):
    pass


def ecos(stat: str, cycle: str, start: str, end: str, item: str) -> list[tuple[str, float]]:
    key = os.environ.get("ECOS_KEY")
    if not key:
        raise EcosError("ECOS_KEY 없음")
    d = S._json(f"{ECOS}/{key}/json/kr/1/2000/{stat}/{cycle}/{start}/{end}/{item}")
    rows = (d.get("StatisticSearch") or {}).get("row") or []
    if not rows:
        raise EcosError((d.get("RESULT") or {}).get("CODE", "빈 응답"))
    return [(r["TIME"], float(r["DATA_VALUE"])) for r in rows if r.get("DATA_VALUE") not in (None, "")]


def _ym(t: str) -> str:
    return f"{t[:4]}-{t[4:6]}"


def _iso(t: str) -> str:
    return f"{t[:4]}-{t[4:6]}-{t[6:8]}"


def last_change(series: list[tuple[str, float]]) -> tuple[str, float] | None:
    """날짜순 [(YYYYMMDD, 값)]에서 마지막으로 값이 바뀐 날과 폭."""
    for i in range(len(series) - 1, 0, -1):
        if series[i][1] != series[i - 1][1]:
            return series[i][0], round(series[i][1] - series[i - 1][1], 2)
    return None


def yoy(series: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """월별 지수 [(YYYYMM, 값)] → 전년 같은 달 대비 %."""
    by = dict(series)
    out = []
    for t, v in series:
        prev = by.get(f"{int(t[:4]) - 1}{t[4:]}")
        if prev:
            out.append((t, round((v / prev - 1) * 100, 1)))
    return out


def rates(today: date) -> dict:
    d1 = today.strftime("%Y%m%d")
    base = ecos("722Y001", "D", (today - timedelta(days=3 * 365)).strftime("%Y%m%d"), d1, "0101000")
    ch = last_change(base)
    m0, m1 = (today - timedelta(days=400)).strftime("%Y%m"), today.strftime("%Y%m")

    def monthly(key: str, name: str, stat: str, item: str) -> dict:
        s = ecos(stat, "M", m0, m1, item)
        return {"key": key, "name": name, "value": s[-1][1], "change": round(s[-1][1] - s[-2][1], 2),
                "as_of": _ym(s[-1][0])}

    recent = (today - timedelta(days=20)).strftime("%Y%m%d")
    ktb = ecos("817Y002", "D", recent, d1, "010200000")

    def ktb10() -> list[dict]:
        try:
            s = ecos("817Y002", "D", recent, d1, "010210000")
        except Exception:  # 10년물만 못 읽으면 3년물까지는 보인다
            return []
        return [{"key": "ktb10y", "name": "국고채 10년", "value": s[-1][1], "change": round(s[-1][1] - s[-2][1], 3),
                 "as_of": _iso(s[-1][0])}]
    return {
        "base": {"value": base[-1][1], "as_of": _iso(base[-1][0]),
                 "changed_at": _iso(ch[0]) if ch else None, "delta": ch[1] if ch else None},
        "items": [
            monthly("deposit", "예금(정기)", "121Y002", "BEABAA211"),
            monthly("mortgage", "주담대", "121Y006", "BECBLA0302"),
            monthly("credit", "신용대출", "121Y006", "BECBLA03051"),
            {"key": "ktb3y", "name": "국고채 3년", "value": ktb[-1][1], "change": round(ktb[-1][1] - ktb[-2][1], 3),
             "as_of": _iso(ktb[-1][0])},
            *ktb10(),
        ],
        "source": "한국은행 ECOS",
    }


def prices(today: date) -> dict:
    m0, m1 = f"{today.year - 2}01", today.strftime("%Y%m")

    def pack(name: str, stat: str, item: str) -> dict:
        s = yoy(ecos(stat, "M", m0, m1, item))
        return {"name": name, "value": s[-1][1], "change": round(s[-1][1] - s[-2][1], 1), "as_of": _ym(s[-1][0]),
                "spark": [v for _, v in s[-13:]]}

    return {"cpi": pack("소비자물가", "901Y009", "0"),
            "items": [pack("생활물가", "901Y010", "110"), pack("근원물가", "901Y010", "QB")],
            "source": "한국은행 ECOS(통계청 소비자물가지수)"}


# ---------------------------------------------------------------- 미국 금리 · 물가

def fed_from_rows(rows: list[dict]) -> dict:
    """뉴욕 연준 EFFR 행 → 지금 목표 범위와 마지막으로 바뀐 날·폭(상단 기준)."""
    rows = sorted((r for r in rows if r.get("targetRateTo") is not None), key=lambda r: r["effectiveDate"])
    last = rows[-1]
    ch = last_change([(r["effectiveDate"].replace("-", ""), float(r["targetRateTo"])) for r in rows])
    return {"low": float(last["targetRateFrom"]), "high": float(last["targetRateTo"]), "as_of": last["effectiveDate"],
            "changed_at": _iso(ch[0]) if ch else None, "delta": ch[1] if ch else None}


def fed(today: date) -> dict:
    """미국 기준금리 목표 범위: 뉴욕 연준 EFFR 표 → FRED의 목표 범위 하단·상단(DFEDTARL·DFEDTARU, 같은 값)."""
    return S.via("미국 기준금리", [("nyfed", lambda: _fed_nyfed(today)), ("fred", lambda: _fed_fred(today))])


def _fed_fred(today: date) -> dict:
    start = (today - timedelta(days=3 * 365)).isoformat()
    rows = []
    for row in csv.DictReader(io.StringIO(S.fred_csv("DFEDTARL,DFEDTARU", start, today.isoformat()).lstrip("\ufeff"))):
        try:
            day, low, high = row["observation_date"], float(row["DFEDTARL"]), float(row["DFEDTARU"])
        except (KeyError, TypeError, ValueError):
            continue
        if day >= start:  # 날짜 없이 받으면 전체 기간이 온다
            rows.append({"effectiveDate": day, "targetRateFrom": low, "targetRateTo": high})
    if len(rows) < 2:
        raise ValueError("FRED 목표 범위 자료가 부족합니다")
    return fed_from_rows(rows)


def _fed_nyfed(today: date) -> dict:
    r = S._S.get(NYFED, params={"startDate": (today - timedelta(days=3 * 365)).isoformat(), "endDate": today.isoformat()}, timeout=20)
    r.raise_for_status()
    return fed_from_rows(r.json()["refRates"])


def pmms_from_csv(text: str) -> dict:
    """프레디맥 PMMS 표(date=월/일/연, pmms30=30년 고정) → 마지막 주 값과 한 주 전보다.
    2022-11 뒤 행부터 칸이 따옴표로 싸여 온다("12/17/2026","7.15"). 예전엔 줄을 쉼표로만 갈라 따옴표 행을 다 버려서
    2022-11-10 값이 계속 '최신'으로 나갔다 → csv로 읽고, 날짜순으로 정렬한다."""
    rows = []
    for c in list(csv.reader(io.StringIO(text.lstrip("\ufeff").strip())))[1:]:
        try:  # 빈 칸·설명 줄 같은 이상한 줄 하나로 전체를 못 읽지 않게
            m, d, y = (int(x) for x in c[0].strip().split("/"))
            rows.append((date(y, m, d).isoformat(), float(c[1])))
        except (ValueError, IndexError):
            continue
    rows.sort()
    if len(rows) < 2:
        raise ValueError("PMMS 자료가 부족합니다")
    (d1, v1), (_, v0) = rows[-1], rows[-2]
    return {"key": "us_mortgage", "name": "30년 주담대", "value": v1, "change": round(v1 - v0, 2), "as_of": d1}


def us_mortgage() -> dict:
    """미국 30년 주담대: 프레디맥 PMMS → FRED MORTGAGE30US(프레디맥이 FRED에 올리는 같은 계열)."""
    return S.via("미국 주담대", [("freddiemac", _us_mortgage_pmms), ("fred", _us_mortgage_fred)])


def _us_mortgage_pmms() -> dict:
    r = S._S.get(PMMS, timeout=20)
    r.raise_for_status()
    return pmms_from_csv(r.text)


def _us_mortgage_fred() -> dict:
    start = (date.today() - timedelta(days=120)).isoformat()
    rows = sorted((d, float(v)) for d, v in _dated_values(
        csv.DictReader(io.StringIO(S.fred_csv("MORTGAGE30US", start).lstrip("\ufeff"))), "observation_date", "MORTGAGE30US")
        if d >= start)
    if len(rows) < 2:
        raise ValueError("FRED 주담대 자료가 부족합니다")
    (d1, v1), (_, v0) = rows[-1], rows[-2]
    return {"key": "us_mortgage", "name": "30년 주담대", "value": v1, "change": round(v1 - v0, 2), "as_of": d1}


def bls_series(data: list[dict]) -> list[tuple[str, float]]:
    """BLS 한 시리즈 → 날짜순 [(YYYYMM, 지수)]. 연평균(M13)과 '-'(못 낸 달)은 뺀다."""
    out = []
    for x in data:
        p = x.get("period", "")
        if not (p.startswith("M") and p != "M13"):
            continue
        try:
            out.append((f"{x['year']}{p[1:]}", float(x["value"])))
        except (KeyError, ValueError):
            continue
    return sorted(out)


class BlsError(RuntimeError):
    pass


def _us_prices_pack(series: dict[str, list[tuple[str, float]]], source: str) -> dict:
    def pack(name: str, sid: str) -> dict:
        s = yoy(sorted((month, value) for month, value in series.get(sid, []) if math.isfinite(value) and value > 0))
        if len(s) < 2:
            raise ValueError("US CPI observations are insufficient")
        return {"name": name, "value": s[-1][1], "change": round(s[-1][1] - s[-2][1], 1), "as_of": _ym(s[-1][0]),
                "spark": [v for _, v in s[-13:]]}

    return {"cpi": pack("소비자물가", BLS_CPI), "items": [pack("근원물가", BLS_CORE)], "source": source}


def fred_us_prices(today: date) -> dict:
    first = date(today.year - 2, 1, 1)
    text = S.fred_csv(",".join(FRED_PRICES.values()), first.isoformat(), today.isoformat())
    series: dict[str, list[tuple[str, float]]] = {sid: [] for sid in FRED_PRICES}
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        try:
            day = date.fromisoformat(row.get("observation_date", ""))
        except (TypeError, ValueError):
            continue
        if not first <= day <= today:
            continue
        for sid, column in FRED_PRICES.items():
            try:
                value = float(row.get(column, ""))
            except (TypeError, ValueError):
                continue
            series[sid].append((day.strftime("%Y%m"), value))
    return _us_prices_pack(series, "미 노동통계국(BLS) · FRED")


def us_prices(today: date) -> dict:
    try:
        r = S._S.post(BLS, json={"seriesid": [BLS_CPI, BLS_CORE], "startyear": str(today.year - 2), "endyear": str(today.year)}, timeout=20)
        r.raise_for_status()
        d = r.json()
        if not isinstance(d, dict) or d.get("status") != "REQUEST_SUCCEEDED":
            raise BlsError("BLS request not processed")
        series = {x["seriesID"]: bls_series(x["data"]) for x in d["Results"]["series"]}
        return _us_prices_pack(series, "미 노동통계국(BLS)")
    except (requests.RequestException, BlsError, KeyError, TypeError, ValueError) as e:
        log.warning("BLS 미국 물가 조회 실패: %s; FRED의 같은 비계절조정 지수로 재시도", type(e).__name__)
    return fred_us_prices(today)


def _saved_us_prices() -> tuple[float, dict] | None:
    try:
        d = json.loads(US_PRICES_PATH.read_text(encoding="utf-8"))
        return float(d["fetched"]), d["data"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def us_prices_kept(today: date) -> dict:
    """파일 값이 6시간 안이면 재사용, 아니면 BLS/FRED에서 받은 값으로 바꾼다(재시작 때 한도 보호)."""
    saved = _saved_us_prices()
    if saved and time.time() - saved[0] < US_PRICES_TTL:
        return saved[1]
    data = us_prices(today)
    try:
        US_PRICES_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = US_PRICES_PATH.with_name(US_PRICES_PATH.name + ".tmp")
        tmp.write_text(json.dumps({"fetched": time.time(), "data": data}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, US_PRICES_PATH)
    except OSError as e:
        log.warning("미국 물가 캐시 저장 실패: %s", type(e).__name__)
    return data


def broad_dollar_from_csv(text: str) -> dict:
    """FRED CSV의 광의 달러지수를 날짜순으로 정리하고 최근 30거래일 값을 돌려준다."""
    return _broad_pack(_dated_values(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))), "observation_date", BROAD_DOLLAR),
                       "미 연방준비제도(FRED)")


def broad_dollar_from_h10(text: str) -> dict:
    """연준 H.10 자료 내려받기 CSV(설명 줄 몇 개 뒤 'Time Period' 머리줄)에서 광의 달러지수. 휴일 값은 'ND'."""
    lines = text.lstrip("\ufeff").splitlines()
    head = next((i for i, line in enumerate(lines) if line.startswith('"Time Period"')), None)
    if head is None:
        raise ValueError("H.10 CSV 머리줄이 없습니다")
    return _broad_pack(_dated_values(csv.DictReader(io.StringIO("\n".join(lines[head:]))), "Time Period", H10_BROAD),
                       "미 연방준비제도(H.10)")


def _dated_values(rows, day_col: str, value_col: str) -> list[tuple[str, float]]:
    series = []
    for row in rows:
        day, raw = row.get(day_col, ""), row.get(value_col, "")
        try:
            date.fromisoformat(day)
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            series.append((day, value))
    return series


def _broad_pack(series: list[tuple[str, float]], source: str) -> dict:
    series.sort()
    if len(series) < 2:
        raise ValueError("FRED 광의 달러지수 자료가 부족합니다")
    (_, prev), (day, value) = series[-2:]
    if prev <= 0:
        raise ValueError("FRED 광의 달러지수 기준값이 올바르지 않습니다")
    recent = series[-30:]
    return {"key": "usd_broad", "name": "미 연준 광의 달러지수", "value": round(value, 3),
            "change": round(value - prev, 3), "change_pct": round((value / prev - 1) * 100, 2),
            "as_of": day, "spark": [v for _, v in recent], "days": [d for d, _ in recent],
            "url": f"https://fred.stlouisfed.org/series/{BROAD_DOLLAR}", "source": source}


def broad_dollar(today: date) -> dict:
    """FRED(막히면 날짜 없이·한 번 더) → 그래도 안 되면 같은 지수의 원 발표처인 연준 H.10."""
    start = today - timedelta(days=60)
    try:
        return broad_dollar_from_csv(S.fred_csv(BROAD_DOLLAR, start.isoformat(), today.isoformat()))
    except (requests.RequestException, ValueError) as e:
        log.warning("FRED 광의 달러지수 실패(%s): 연준 H.10에서 받습니다", type(e).__name__)
    r = S._S.get(H10_DOLLAR, headers={"User-Agent": FRED_UA}, timeout=20)
    r.raise_for_status()
    return broad_dollar_from_h10(r.text)


def semiconductor_exports(today: date) -> dict | None:
    series = SEMI.exports(today)
    if not series:
        return None
    month = max(series)
    return {"as_of": f"{month[:4]}-{month[4:]}", "change_pct": round(series[month], 1),
            "source": "한국은행 ECOS", "url": "https://ecos.bok.or.kr/"}


# ---------------------------------------------------------------- 집 · 환율

def house() -> dict:
    d = S._json(APT)
    regs = {r["name"]: r for r in d["regions"] if r.get("level") in ("seoul", "region")}

    def pick(r: dict) -> dict:
        return {"id": r["id"], "name": r["name"], "score": r.get("score"), "band": (r.get("band") or {}).get("label"),
                "band_key": (r.get("band") or {}).get("key"), "change_1m": (r.get("change") or {}).get("1m")}

    return {"month": d.get("month"), "updated": d.get("updated"), "seoul": pick(regs["서울"]),
            "regions": [pick(regs[n]) for n in APT_REGIONS if n in regs],
            "url": APT_SITE, "source": "원토피아 아파트 공포탐욕지수"}


fg_band = S.band  # 구간은 터미널 전체가 하나를 쓴다(sources.band)


def _fg_pack(name: str, now: float, series: list[float], **extra) -> dict:
    prev = series[-2] if len(series) >= 2 else None
    return {"name": name, "score": round(now), "band": fg_band(now),
            "change": round(now - prev, 1) if prev is not None else None,
            "spark": [round(v, 1) for v in series], **extra}


def fear_greed() -> dict:
    """CNN 공포·탐욕 지수(기존)와 실질 공포탐욕지수. snapshot의 fear = 100 − CNN 값."""
    d = S._json(RFG)
    spx, ndx = d["markets"]["SPX"], d["markets"]["NDX"]
    hist = lambda m, k: [h[k] for h in m["history"] if h.get(k) is not None]
    cnn_series = [100 - v for v in hist(spx, "fear")]
    return {
        "as_of": spx["latest"]["date"],
        "cnn": _fg_pack("CNN 공포탐욕지수", spx["latest"]["fg"], cnn_series,
                        fg_date=spx["latest"].get("fgDate"), stale_days=spx["latest"].get("fgStaleDays", 0)),
        "rfg": [_fg_pack("S&P 500", spx["latest"]["rfg"], hist(spx, "rfg"), key="SPX"),
                _fg_pack("나스닥 100", ndx["latest"]["rfg"], hist(ndx, "rfg"), key="NDX")],
        "url": RFG_SITE,
    }


def fx() -> list[dict]:
    return [S.market_index("exchange", code, key, name, "원") for code, key, name in FX]


# ---------------------------------------------------------------- 한 묶음

def retry_after(ttl: float) -> float:
    """못 받았을 때 다시 가기까지(초): 받을 때까지 10분마다(주기가 더 짧으면 주기). 받으면 원래 주기(ttl).
    BLS(키 없는 v1, 하루 25번)도 같다: 한도가 찬 동안은 다시 받기도 실패하고, 풀린 뒤 첫 성공에서 6시간 주기로 돌아간다."""
    return min(ttl, 600.0)


def stamps() -> dict[str, float]:
    """항목마다 마지막으로 새로 받은 시각(epoch 초). /api/health로 갱신을 확인한다."""
    return _CACHE.stamps()


def collect(today: date) -> dict:
    errors: list[str] = []

    def safe(label: str, ttl: float, fn, fallback=None):
        now = time.time()
        fail = _FAILED.get(label)
        if fail and now - fail[0] < retry_after(ttl):
            errors.append(f"{label}: {fail[1]}")
            return _CACHE.peek(label) or (fallback and fallback())
        try:
            val = cached(label, ttl, fn)
            _FAILED.pop(label, None)
            return val
        except Exception as e:  # 못 받으면 직전 값을 계속 보여 준다
            _FAILED[label] = (now, type(e).__name__, (fail[2] if fail else 0) + 1)
            errors.append(f"{label}: {type(e).__name__}")
            return _CACHE.peek(label) or (fallback and fallback())

    return {"rates": safe("금리", 3 * 3600, lambda: rates(today)),
            "prices": safe("물가", 6 * 3600, lambda: prices(today)),
            "house": safe("집", 6 * 3600, house),
            "fg": safe("공포탐욕지수", 3600, fear_greed),
            "semi": safe("반도체 공포탐욕지수", 600, lambda: SEMI.semis(today)) or SEMI.load_saved(),
            "fx": safe("환율", 50, fx) or [],
            "fed": safe("미국 기준금리", 3 * 3600, lambda: fed(today)),
            "us_mortgage": safe("미국 주담대", 6 * 3600, us_mortgage),
            "us2y": safe("미 국채 2년", 50, lambda: S.market_index("bond", "US2YT=RR", "us2y", "미 국채 2년", "%")),
            "usd_broad": safe("미 연준 광의 달러지수", 6 * 3600, lambda: broad_dollar(today)),
            "semiconductor_exports": safe("반도체 수출금액지수", 6 * 3600, lambda: semiconductor_exports(today)),
            "us_prices": safe("미국 물가", US_PRICES_TTL, lambda: us_prices_kept(today),
                              lambda: (_saved_us_prices() or (0, None))[1]),  # 다시 켠 뒤 실패해도 파일의 마지막 값
            "fomc_market": safe("FOMC 예측시장", 300, PR.fomc),
            "cpi_market": safe("미국 CPI 예측시장", 300, PR.cpi),
            "errors": errors}
