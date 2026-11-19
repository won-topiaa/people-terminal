"""생활 경제: 금리 · 환율 · 집 · 물가.

- 금리·물가: 한국은행 ECOS(.env의 ECOS_KEY). 기준금리·국고채는 매일, 예금·대출 금리와 소비자물가는 매달 바뀐다.
- 환율: 네이버 증권(하나은행 고시) — 엔(100엔)·유로·위안. 달러는 매크로 칸 값을 같이 쓴다.
- 집: 원토피아 아파트 공포탐욕지수 공개 API(키 없음, 매달 갱신). 화면에 '자료: 원토피아 아파트 공포탐욕지수'를 적는다.
- 공포탐욕지수: 실질 공포탐욕지수(RFG) 공개 snapshot.json 한 장에서 CNN 공포·탐욕 지수(기존)와
  실질 공포탐욕지수(S&P 500·나스닥 100)를 함께 받는다. 미국 장 마감 뒤 하루 한 번(07:20 KST쯤) 바뀐다.

오류 문구에는 예외 이름만 남긴다. requests 오류 문구엔 주소가 들어가고, ECOS 주소엔 키가 들어 있다.
"""
from __future__ import annotations

import os
import time
from datetime import date, timedelta

from . import semi as SEMI
from . import sources as S

ECOS = "https://ecos.bok.or.kr/api/StatisticSearch"
APT = "https://aptfeargreed.com/api/v1/latest.json"
APT_SITE = "https://aptfeargreed.com/"
APT_REGIONS = ["경기", "인천", "부산", "대구", "대전", "광주", "울산"]
RFG = "https://won-topiaa.github.io/Real-Fear-Greed-Index/v1/snapshot.json"
RFG_SITE = "https://won-topiaa.github.io/Real-Fear-Greed-Index/"
FX = [("FX_JPYKRW", "jpy", "엔(100엔)"), ("FX_EURKRW", "eur", "유로"), ("FX_CNYKRW", "cny", "위안")]

_CACHE: dict[str, tuple[float, object]] = {}


def cached(key: str, ttl: float, fn):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (time.time(), val)
    return val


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

    ktb = ecos("817Y002", "D", (today - timedelta(days=20)).strftime("%Y%m%d"), d1, "010200000")
    return {
        "base": {"value": base[-1][1], "as_of": _iso(base[-1][0]),
                 "changed_at": _iso(ch[0]) if ch else None, "delta": ch[1] if ch else None},
        "items": [
            monthly("deposit", "예금(정기)", "121Y002", "BEABAA211"),
            monthly("mortgage", "주담대", "121Y006", "BECBLA0302"),
            monthly("credit", "신용대출", "121Y006", "BECBLA03051"),
            {"key": "ktb3y", "name": "국고채 3년", "value": ktb[-1][1], "change": round(ktb[-1][1] - ktb[-2][1], 3),
             "as_of": _iso(ktb[-1][0])},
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


def fg_band(score: float) -> str:
    """정수로 반올림한 점수의 구간(CNN·RFG와 같은 경계). 화면 숫자와 구간이 어긋나지 않게 반올림 뒤에 나눈다."""
    s = round(score)
    return "극단적 공포" if s < 25 else "공포" if s < 45 else "중립" if s <= 55 else "탐욕" if s <= 75 else "극단적 탐욕"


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

def collect(today: date) -> dict:
    errors: list[str] = []

    def safe(label: str, ttl: float, fn):
        try:
            return cached(label, ttl, fn)
        except Exception as e:  # 못 받으면 직전 값을 계속 보여 준다
            errors.append(f"{label}: {type(e).__name__}")
            hit = _CACHE.get(label)
            return hit[1] if hit else None

    return {"rates": safe("금리", 3 * 3600, lambda: rates(today)),
            "prices": safe("물가", 6 * 3600, lambda: prices(today)),
            "house": safe("집", 6 * 3600, house),
            "fg": safe("공포탐욕지수", 3600, fear_greed),
            "semi": safe("반도체 공포탐욕지수", 600, lambda: SEMI.semis(today)) or SEMI.load_saved(),
            "fx": safe("환율", 50, fx) or [],
            "errors": errors}
