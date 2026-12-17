"""내 종목 점검표: 회원이 등록한 보유 종목(한국·미국 전 종목)을 장 마감 뒤 하루 한 번 점검하고,
전날 점검과 달라진 것을 사이트 알림(머리말 종)으로 보여 준다.

원칙(사이트 공통): 사실과 출처만 보여 주고 '사라·팔아라·계속 들고 가라' 같은 판단은 하지 않는다.
상태는 세 가지뿐이다 — 그대로(same) · 달라짐(changed) · 확인 필요(check, 큰 변화). 처음 점검은 first(비교 기준 없음).

- 계산은 종목 단위: 같은 종목을 여러 회원이 등록해도 거래일마다 한 번만 받아 저장한다(AI 비용도 종목 수만큼).
- 점검 날짜 = 그 종목의 마지막 거래일(일봉 마지막 날). 휴장일엔 새 점검을 만들지 않는다.
- 네 칸: 추세(이동평균·52주·거래량) · 모멘텀(수익률·지수 대비·한국은 외국인/기관 순매수)
         · 펀더멘털(분기 실적·증권사 목표가 평균/의견 평균) · 소식(뉴스·DART 공시, '산 이유' AI 대조)
- 기능 스위치: FOLLOW_ENABLED=1일 때만 API(/api/community/follow)와 follow.html이 열린다(기본 꺼짐 → 404).
  로그인은 커뮤니티 구글 로그인을 쓴다.
  FOLLOW_DEV_MEMBER=1이면 이 컴퓨터(loopback)에서 온 요청은 로그인 없이 시험 회원(0번)으로 본다 — 로컬 미리보기용.
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import sqlite3
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import ai as AI
from . import community as CM
from . import earnings as EARN
from . import filings as FL
from . import sources as S
from . import watch as WL

log = logging.getLogger("follow")

DB = S.CACHE / "follow" / "follow.sqlite3"
MAX_HOLDINGS = 30          # 회원 한 명이 등록할 수 있는 종목 수
THESIS_MAX = 120           # '산 이유' 한 줄 글자 수
HISTORY_DAYS = 400         # 일봉을 받는 달력 일수(약 270거래일: 120일선·52주에 넉넉)
KEEP_CHECKS = 120          # 종목마다 남기는 점검 수(거래일)
NEWS_DAYS = 3              # 처음 점검·비교 기준이 없을 때 소식으로 보는 기간
FILING_DAYS = 7
AI_MAX_PER_DAY = int(os.environ.get("FOLLOW_AI_MAX_PER_DAY", "300"))  # '산 이유' AI 대조, 하루 전체 상한(비용)
# 큰 변화로 보는 문턱(사실 기준). 넘으면 '확인 필요'
TARGET_CHANGED, TARGET_CHECK = 1.0, 5.0     # 목표가 평균 변화율(%)
RECOMM_CHANGED = 0.2                        # 의견 평균(5점 만점) 변화
CHECK_FILINGS = {"raise", "ma", "control", "rumor"}  # 자금 조달·인수합병·최대주주 변경·보도 해명
# 장 마감 뒤 점검 시각(한국 시간). 한국 장은 15:30 마감, 미국 장은 한국 시간 다음 날 05:00~06:00 마감
RUN_AT = {"KOR": (16, 20), "USA": (7, 30)}

_lock = threading.Lock()
_running: set[str] = set()
_ai_used = {"day": "", "n": 0}


def _ai_take(now: datetime) -> bool:
    """'산 이유' AI 대조 한 번을 하루 상한 안에서 쓴다. 다 쓰면 False(다음 날 다시)."""
    day = now.date().isoformat()
    with _lock:
        if _ai_used["day"] != day:
            _ai_used.update(day=day, n=0)
        if _ai_used["n"] >= AI_MAX_PER_DAY:
            return False
        _ai_used["n"] += 1
        return True


# ---------------------------------------------------------------- 저장소

@lru_cache(maxsize=1)
def _init(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS holdings(member INTEGER NOT NULL, code TEXT NOT NULL, name TEXT, nation TEXT NOT NULL,
                thesis TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL, seen TEXT NOT NULL DEFAULT '',
                PRIMARY KEY(member, code));
            CREATE INDEX IF NOT EXISTS holdings_code ON holdings(code);
            CREATE TABLE IF NOT EXISTS checks(code TEXT NOT NULL, date TEXT NOT NULL, at TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY(code, date));
            CREATE TABLE IF NOT EXISTS theses(code TEXT NOT NULL, key TEXT NOT NULL, date TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY(code, key, date));
            CREATE TABLE IF NOT EXISTS runs(market TEXT PRIMARY KEY, day TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS corps(code TEXT PRIMARY KEY, corp_code TEXT);
            CREATE TABLE IF NOT EXISTS prefs(member INTEGER PRIMARY KEY, weights TEXT NOT NULL);
        """)


@contextmanager
def connection(write=False):
    _init(DB)
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db


def thesis_key(thesis: str) -> str:
    return hashlib.sha256(" ".join(thesis.split()).casefold().encode()).hexdigest()[:16]


def latest_check(db, code: str, before: str | None = None) -> dict | None:
    row = (db.execute("SELECT body FROM checks WHERE code=? AND date<? ORDER BY date DESC LIMIT 1", (code, before)).fetchone()
           if before else db.execute("SELECT body FROM checks WHERE code=? ORDER BY date DESC LIMIT 1", (code,)).fetchone())
    return json.loads(row[0]) if row else None


def save_check(db, check: dict) -> None:
    db.execute("INSERT OR REPLACE INTO checks(code,date,at,body) VALUES(?,?,?,?)",
               (check["code"], check["date"], check["at"], json.dumps(check, ensure_ascii=False)))
    db.execute("DELETE FROM checks WHERE code=? AND date NOT IN (SELECT date FROM checks WHERE code=? ORDER BY date DESC LIMIT ?)",
               (check["code"], check["code"], KEEP_CHECKS))


# ---------------------------------------------------------------- 자료 받기(네트워크)

def _day(d: date) -> str:
    return d.strftime("%Y%m%d")


def _bars(url: str) -> list[dict]:
    rows = S._history(url)
    out = []
    for r in rows:
        close = S.num(r.get("closePrice"))
        if close and r.get("localDate"):
            out.append({"date": str(r["localDate"]), "close": close, "volume": S.num(r.get("accumulatedTradingVolume")) or 0})
    return sorted(out, key=lambda r: r["date"])


def adjust_splits(bars: list[dict]) -> list[dict]:
    """한국 종목: 하루 ±30%(가격제한폭)를 넘는 움직임은 액면분할·병합이라 그 앞 주가를 같은 비율로 맞춘다.
    그대로 두면 이동평균·52주 고점이 분할 전 값으로 계산된다."""
    out = [dict(b) for b in bars]
    for i in range(len(out) - 1, 0, -1):
        ratio = out[i]["close"] / out[i - 1]["close"] if out[i - 1]["close"] else 1
        if ratio < 0.69 or ratio > 1.31:
            for b in out[:i]:
                b["close"] *= ratio
                b["volume"] = b["volume"] / ratio if ratio else b["volume"]
    return out


def prices(code: str, today: date) -> list[dict]:
    kind = "domestic" if WL.nation(code) == "KOR" else "foreign"
    if kind == "domestic":
        return adjust_splits(_bars(f"{S.NAVER_API}/chart/{kind}/item/{code}/day?startDateTime={_day(today - timedelta(days=HISTORY_DAYS))}"
                                   f"&endDateTime={_day(today)}"))
    return _bars(f"{S.NAVER_API}/chart/{kind}/item/{code}/day?startDateTime={_day(today - timedelta(days=HISTORY_DAYS))}"
                 f"&endDateTime={_day(today)}")


def bench(key: str, today: date) -> list[dict]:
    """비교 지수 일봉: KOSPI·KOSDAQ(국내), .INX(S&P 500)."""
    kind = "domestic" if key in ("KOSPI", "KOSDAQ") else "foreign"
    return _bars(f"{S.NAVER_API}/chart/{kind}/index/{key}/day?startDateTime={_day(today - timedelta(days=120))}"
                 f"&endDateTime={_day(today)}")


def _rows(info: dict) -> tuple[list[dict], dict[str, dict]]:
    periods = [{"key": t["key"], "title": t.get("title"), "estimate": t.get("isConsensus") == "Y"}
               for t in info.get("trTitleList") or []]
    rows = {r["title"]: {k: S.num((v or {}).get("value")) for k, v in (r.get("columns") or {}).items()}
            for r in info.get("rowList") or [] if r.get("title")}
    return periods, rows


def fundamentals_raw(code: str) -> dict:
    """분기 실적(최근 5분기 + 한국은 컨센서스 1분기)과 증권사 컨센서스(목표가 평균·의견 평균)."""
    if WL.nation(code) == "KOR":
        q = S._json(f"{S.NAVER_M}/api/stock/{code}/finance/quarter").get("financeInfo") or {}
        integ = S._json(f"{S.NAVER_M}/api/stock/{code}/integration")
        flows = integ.get("dealTrendInfos") or []
    else:
        q = S._json(f"{S.NAVER_API}/stock/{code}/finance/quarter")
        integ = S._json(f"{S.NAVER_API}/stock/{code}/integration")
        flows = []
    periods, rows = _rows(q)
    c = integ.get("consensusInfo") or {}
    consensus = {"target": S.num(c.get("priceTargetMean")), "high": S.num(c.get("priceTargetHigh")),
                 "low": S.num(c.get("priceTargetLow")), "recomm": S.num(c.get("recommMean")), "date": c.get("createDate")}
    flow_rows = [{"date": str(r.get("bizdate") or ""), "foreign": S.num(r.get("foreignerPureBuyQuant")),
                  "organ": S.num(r.get("organPureBuyQuant")), "close": S.num(r.get("closePrice"))} for r in flows]
    return {"periods": periods, "rows": rows, "consensus": consensus, "flows": flow_rows}


def _corp_code(code: str) -> str | None:
    """종목 코드 → DART 고유번호(한 번 찾으면 저장. corpCode.xml은 약 3.6MB라 모르는 종목이 있을 때만 받는다)."""
    with connection() as db:
        row = db.execute("SELECT corp_code FROM corps WHERE code=?", (code,)).fetchone()
    if row:
        return row[0]
    with connection() as db:
        wanted = {c for (c,) in db.execute("SELECT DISTINCT code FROM holdings WHERE nation='KOR'")} | {code}
    z = zipfile.ZipFile(io.BytesIO(EARN._dart("corpCode.xml").content))
    x = z.read(z.namelist()[0]).decode("utf-8")
    found = {}
    for blk in re.finditer(r"<list>(.*?)</list>", x, re.S):
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", blk.group(1))
        if sc and sc.group(1) in wanted:
            found[sc.group(1)] = re.search(r"<corp_code>(\d+)</corp_code>", blk.group(1)).group(1)
    with connection(write=True) as db:
        for c in wanted:  # 못 찾은 종목(상장 폐지 등)은 빈 값으로 남겨 다시 받지 않게
            db.execute("INSERT OR REPLACE INTO corps(code,corp_code) VALUES(?,?)", (c, found.get(c)))
    return found.get(code)


def filings(code: str, today: date) -> list[dict]:
    """한국 종목 공시(DART, 최근 FILING_DAYS일). 미국 종목은 없음."""
    if WL.nation(code) != "KOR" or not os.environ.get("DART_KEY"):
        return []
    corp = _corp_code(code)
    if not corp:
        return []
    d = EARN._dart("list.json", corp_code=corp, bgn_de=_day(today - timedelta(days=FILING_DAYS)), end_de=_day(today),
                   page_count=30).json()
    if d.get("status") == "013":
        return []
    if d.get("status") != "000":
        raise RuntimeError(f"DART {d.get('status')}")
    out = []
    for r in d.get("list") or []:
        kind = FL.kind_of(r.get("report_nm") or "")
        day = r.get("rcept_dt") or ""
        out.append({"kind": "filing", "title": re.sub(r"\s+", " ", r.get("report_nm") or "").strip(),
                    "label": kind[1] if kind else None, "label_en": kind[2] if kind else None, "type": kind[0] if kind else None,
                    "source": "DART", "at": f"{day[:4]}-{day[4:6]}-{day[6:8]}T18:00:00+09:00" if len(day) == 8 else "",
                    "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r.get('rcept_no')}"})
    return out


def news(code: str) -> list[dict]:
    from . import portfolio as PF  # 종목 뉴스(네이버 증권): 포트폴리오 화면과 같은 곳
    return [{"kind": "news", "title": x["title"], "summary": x.get("summary"), "source": x.get("source"),
             "at": x.get("at") or "", "url": x["url"]} for x in PF._stock_news(code)]


def gather(code: str, now: datetime) -> dict:
    """종목 하나의 재료를 모두 받는다. 한 갈래가 실패해도 나머지로 점검한다(실패는 errors에 적는다)."""
    today, errors = now.date(), []

    def safe(label, fn, default):
        try:
            return fn()
        except Exception as e:
            errors.append(f"{label}: {type(e).__name__}")
            return default

    q = safe("quote", lambda: WL.quote(code), {})
    nation = WL.nation(code)
    market = q.get("market") or ""
    bkey = "KOSDAQ" if nation == "KOR" and "KOSDAQ" in market.upper() else ("KOSPI" if nation == "KOR" else ".INX")
    return {"code": code, "nation": nation, "name": q.get("name"), "name_en": q.get("name_en"), "url": q.get("url"),
            "bench_key": bkey, "prices": safe("prices", lambda: prices(code, today), []),
            "bench": safe("bench", lambda: bench(bkey, today), []),
            "fund": safe("fundamentals", lambda: fundamentals_raw(code), {}),
            "news": safe("news", lambda: news(code), []), "filings": safe("filings", lambda: filings(code, today), []),
            "errors": errors}


# ---------------------------------------------------------------- 계산(순수 함수)

def _ma(closes: list[float], n: int) -> float | None:
    return sum(closes[-n:]) / n if len(closes) >= n else None


def _ret(closes: list[float], n: int) -> float | None:
    return (closes[-1] / closes[-1 - n] - 1) * 100 if len(closes) > n and closes[-1 - n] else None


def trend(bars: list[dict]) -> dict | None:
    if not bars:
        return None
    closes = [b["close"] for b in bars]
    vols = [b["volume"] for b in bars]
    last = closes[-1]
    out = {"close": last, "date": bars[-1]["date"]}
    for n in (20, 60, 120):
        ma = _ma(closes, n)
        out[f"ma{n}"] = ma
        out[f"above{n}"] = None if ma is None else last >= ma
    # 120일선 위(아래)에 연속으로 머문 거래일 수
    streak = 0
    if out["above120"] is not None:
        for i in range(len(closes) - 1, 118, -1):
            ma = sum(closes[i - 119:i + 1]) / 120
            if (closes[i] >= ma) != out["above120"]:
                break
            streak += 1
    out["streak120"] = streak or None
    year = closes[-250:]
    out["high52"], out["low52"] = max(year), min(year)
    out["from_high"] = (last / out["high52"] - 1) * 100
    out["new_high"] = len(closes) >= 2 and last >= out["high52"] and max(closes[-250:-1] or [last]) < last
    out["new_low"] = len(closes) >= 2 and last <= out["low52"] and min(closes[-250:-1] or [last]) > last
    v20, v60 = _ma(vols, 20), _ma(vols, 60)
    out["vol_ratio"] = v20 / v60 if v20 and v60 else None
    out["days"] = len(closes)
    return out


def momentum(bars: list[dict], bench_bars: list[dict], flows: list[dict]) -> dict | None:
    if not bars:
        return None
    closes = [b["close"] for b in bars]
    # 지수는 종목의 마지막 거래일까지만(지수가 하루 늦거나 빠르면 날짜를 맞춘다)
    bcl = [b["close"] for b in bench_bars if b["date"] <= bars[-1]["date"]]
    out = {"ret20": _ret(closes, 20), "ret60": _ret(closes, 60), "bench20": _ret(bcl, 20)}
    out["rel20"] = out["ret20"] - out["bench20"] if out["ret20"] is not None and out["bench20"] is not None else None
    five = [f for f in flows if f.get("close")][:5]  # 네이버는 최근 날짜부터 준다
    if five:
        out["foreign5"] = round(sum((f.get("foreign") or 0) * f["close"] for f in five) / 1e8, 1)  # 억 원
        out["organ5"] = round(sum((f.get("organ") or 0) * f["close"] for f in five) / 1e8, 1)
        out["flow_days"] = len(five)
    return out


_REVENUE = ("매출액",)
_PROFIT = ("영업이익", "EBIT")


def _row(rows: dict, names: tuple) -> dict | None:
    return next((rows[n] for n in names if n in rows), None)


def _yoy(row: dict | None, periods: list[dict], key: str) -> float | None:
    """같은 분기 전년 대비(%). 분기 열이 4개 앞에 있어야 한다."""
    keys = [p["key"] for p in periods]
    if not row or key not in keys or keys.index(key) < 4:
        return None
    now, before = row.get(key), row.get(keys[keys.index(key) - 4])
    if now is None or not before or before < 0:
        return None
    return (now / before - 1) * 100


def fundamentals(fund: dict) -> dict | None:
    if not fund:
        return None
    periods = fund.get("periods") or []
    actual = [p for p in periods if not p["estimate"]]
    out = {"consensus": fund.get("consensus") or {}}
    if actual:
        key = actual[-1]["key"]
        rows = fund.get("rows") or {}
        rev, prof = _row(rows, _REVENUE), _row(rows, _PROFIT)
        out["quarter"] = {"key": key, "title": actual[-1]["title"], "revenue": (rev or {}).get(key),
                          "profit": (prof or {}).get(key), "revenue_yoy": _yoy(rev, periods, key),
                          "profit_yoy": _yoy(prof, periods, key)}
    est = next((p for p in periods if p["estimate"]), None)
    if est:
        prof = _row(fund.get("rows") or {}, _PROFIT)
        out["estimate"] = {"key": est["key"], "title": est["title"], "profit": (prof or {}).get(est["key"])}
    return out


def build_check(raw: dict, now: datetime) -> dict | None:
    """재료 → 점검 한 건(비교 전). 일봉이 없으면 점검하지 않는다."""
    t = trend(raw.get("prices") or [])
    if not t:
        return None
    items, titles = [], set()  # 같은 기사가 두 번 오면(제목이 같으면) 한 번만
    for x in sorted((raw.get("filings") or []) + (raw.get("news") or []), key=lambda x: x.get("at") or "", reverse=True):
        key = re.sub(r"\W", "", x.get("title") or "")
        if key and key not in titles:
            titles.add(key)
            items.append(x)
    return {"code": raw["code"], "nation": raw["nation"], "name": raw.get("name"), "name_en": raw.get("name_en"),
            "url": raw.get("url"), "date": t["date"], "at": now.isoformat(timespec="seconds"),
            "bench_key": raw.get("bench_key"), "trend": t,
            "momentum": momentum(raw.get("prices") or [], raw.get("bench") or [], (raw.get("fund") or {}).get("flows") or []),
            "fundamentals": fundamentals(raw.get("fund") or {}), "items": items[:20], "errors": raw.get("errors") or []}


# 화면 글(한국어·영어 한 쌍). 판단 대신 사실만 적는다.
def _l(ko: str, en: str) -> dict:
    return {"ko": ko, "en": en}


def _pct(v: float | None, digits=1) -> str:
    return "-" if v is None else f"{v:+.{digits}f}%"


def _money(v: float | None, nation: str) -> str:
    if v is None:
        return "-"
    return f"{v:,.0f}원" if nation == "KOR" else f"${v:,.2f}"


def _money_en(v: float | None, nation: str) -> str:
    if v is None:
        return "-"
    return f"₩{v:,.0f}" if nation == "KOR" else f"${v:,.2f}"


BENCH_NAME = {"KOSPI": ("코스피", "KOSPI"), "KOSDAQ": ("코스닥", "KOSDAQ"), ".INX": ("S&P 500", "S&P 500")}


def facts(check: dict) -> dict[str, list[dict]]:
    """칸마다 늘 보여 주는 사실 줄."""
    n, out = check["nation"], {"trend": [], "momentum": [], "fundamentals": [], "news": []}
    t = check.get("trend") or {}
    marks = [(f"{k}일선 {'위' if t.get(f'above{k}') else '아래'}", f"{'Above' if t.get(f'above{k}') else 'Below'} {k}-day MA")
             for k in (20, 60, 120) if t.get(f"above{k}") is not None]
    if marks:
        out["trend"].append(_l(" · ".join(m[0] for m in marks), " · ".join(m[1] for m in marks)))
    if t.get("streak120"):
        side = ("위", "above") if t.get("above120") else ("아래", "below")
        out["trend"].append(_l(f"120일선 {side[0]} {t['streak120']}거래일째", f"{t['streak120']} trading days {side[1]} the 120-day MA"))
    if t.get("high52"):
        out["trend"].append(_l(f"52주 고점 대비 {_pct(t['from_high'])} (고점 {_money(t['high52'], n)})",
                               f"{_pct(t['from_high'])} from 52-week high ({_money_en(t['high52'], n)})"))
    if t.get("vol_ratio"):
        out["trend"].append(_l(f"최근 20일 거래량, 60일 평균의 {t['vol_ratio']:.1f}배",
                               f"20-day volume {t['vol_ratio']:.1f}x the 60-day average"))
    m = check.get("momentum") or {}
    bname = BENCH_NAME.get(check.get("bench_key"), ("지수", "index"))
    if m.get("ret20") is not None:
        line_ko = f"20거래일 {_pct(m['ret20'])}"
        line_en = f"20 days {_pct(m['ret20'])}"
        if m.get("bench20") is not None:
            line_ko += f" · {bname[0]} {_pct(m['bench20'])} (차이 {m['rel20']:+.1f}%p)"
            line_en += f" · {bname[1]} {_pct(m['bench20'])} (gap {m['rel20']:+.1f} pts)"
        out["momentum"].append(_l(line_ko, line_en))
    if m.get("ret60") is not None:
        out["momentum"].append(_l(f"60거래일 {_pct(m['ret60'])}", f"60 days {_pct(m['ret60'])}"))
    if m.get("foreign5") is not None:
        out["momentum"].append(_l(f"최근 {m['flow_days']}거래일 외국인 {m['foreign5']:+,.0f}억 · 기관 {m['organ5']:+,.0f}억 원 순매수",
                                  f"Last {m['flow_days']} days net buying: foreigners ₩{m['foreign5']:+,.0f}00m · institutions ₩{m['organ5']:+,.0f}00m"))
    f = check.get("fundamentals") or {}
    qt = f.get("quarter")
    if qt:
        parts_ko, parts_en = [], []
        if qt.get("revenue_yoy") is not None:
            parts_ko.append(f"매출 {_pct(qt['revenue_yoy'])}")
            parts_en.append(f"revenue {_pct(qt['revenue_yoy'])}")
        if qt.get("profit_yoy") is not None:
            parts_ko.append(f"영업이익 {_pct(qt['profit_yoy'])}")
            parts_en.append(f"operating profit {_pct(qt['profit_yoy'])}")
        if parts_ko:
            out["fundamentals"].append(_l(f"최근 분기({qt['title']}) {' · '.join(parts_ko)} (전년 같은 분기 대비)",
                                          f"Latest quarter ({qt['title']}): {', '.join(parts_en)} year over year"))
        else:
            out["fundamentals"].append(_l(f"최근 반영 분기 {qt['title']}", f"Latest reported quarter {qt['title']}"))
    c = f.get("consensus") or {}
    if c.get("target"):
        rng = f" (범위 {_money(c['low'], n)}~{_money(c['high'], n)})" if c.get("low") and c.get("high") else ""
        rng_en = f" (range {_money_en(c['low'], n)}–{_money_en(c['high'], n)})" if c.get("low") and c.get("high") else ""
        gap = (c["target"] / t["close"] - 1) * 100 if t.get("close") else None
        out["fundamentals"].append(_l(f"증권사 목표가 평균 {_money(c['target'], n)}{rng} · 현재가 대비 {_pct(gap)}",
                                      f"Analyst target mean {_money_en(c['target'], n)}{rng_en} · {_pct(gap)} vs price"))
    if c.get("recomm"):
        out["fundamentals"].append(_l(f"투자의견 평균 {c['recomm']:.2f} (5점 만점, 높을수록 매수 의견)",
                                      f"Average rating {c['recomm']:.2f} of 5 (higher = more buy ratings)"))
    return out


def _new_items(check: dict, prev: dict | None) -> list[dict]:
    """비교 기준보다 새 소식. 기준이 없으면 최근 NEWS_DAYS일."""
    if prev:
        # 미국 뉴스는 네이버가 기사마다 같은 종목 페이지 URL을 주므로 URL만으로는 못 거른다 → URL + 제목
        seen = {(x["url"], x["title"]) for x in prev.get("items") or []}
        since = prev.get("at") or ""
        return [x for x in check.get("items") or [] if (x["url"], x["title"]) not in seen and (x.get("at") or "") > since[:10]]
    cut = (datetime.fromisoformat(check["at"]) - timedelta(days=NEWS_DAYS)).isoformat()
    return [x for x in check.get("items") or [] if (x.get("at") or "") >= cut[:19]]


def compare(check: dict, prev: dict | None) -> dict:
    """전날 점검과 비교해 칸마다 상태와 바뀐 점(notes)을 붙인다."""
    sections = {k: {"status": "first" if prev is None else "same", "notes": []} for k in ("trend", "momentum", "fundamentals", "news")}

    def mark(sec, level, ko, en):
        s = sections[sec]
        s["notes"].append(_l(ko, en))
        if level == "check" or s["status"] in ("same", "first"):
            s["status"] = level if s["status"] != "check" else "check"

    new = _new_items(check, prev)
    for x in new:
        if x["kind"] == "filing" and x.get("type") in CHECK_FILINGS:
            mark("news", "check", f"공시: {x['label']} — {x['title']}", f"Filing: {x['label_en']} — {x['title']}")
    if new and sections["news"]["status"] != "check" and prev is not None:
        filings_n = sum(x["kind"] == "filing" for x in new)
        mark("news", "changed", f"새 소식 {len(new)}건" + (f"(공시 {filings_n}건)" if filings_n else ""),
             f"{len(new)} new items" + (f" ({filings_n} filings)" if filings_n else ""))
    check["new_items"] = new[:8]
    if prev is None:
        return sections

    t, pt = check.get("trend") or {}, prev.get("trend") or {}
    for k in (20, 60, 120):
        a, b = t.get(f"above{k}"), pt.get(f"above{k}")
        if a is not None and b is not None and a != b:
            mark("trend", "check" if k == 120 else "changed",
                 f"{k}일선 {'위로 올라섬' if a else '아래로 내려감'}", f"Moved {'above' if a else 'below'} the {k}-day MA")
    # 신고가·신저가는 처음 찍은 날만(오르는 동안 날마다 알리지 않게)
    if t.get("new_high") and not pt.get("new_high"):
        mark("trend", "changed", "52주 신고가", "New 52-week high")
    if t.get("new_low") and not pt.get("new_low"):
        mark("trend", "check", "52주 신저가", "New 52-week low")

    m, pm = check.get("momentum") or {}, prev.get("momentum") or {}
    bname = BENCH_NAME.get(check.get("bench_key"), ("지수", "index"))
    if m.get("rel20") is not None and pm.get("rel20") is not None and (m["rel20"] >= 0) != (pm["rel20"] >= 0):
        mark("momentum", "changed", f"20거래일 수익률이 {bname[0]}보다 {'높아짐' if m['rel20'] >= 0 else '낮아짐'}",
             f"20-day return now {'above' if m['rel20'] >= 0 else 'below'} the {bname[1]}")
    for key, ko, en in (("foreign5", "외국인", "Foreigners"), ("organ5", "기관", "Institutions")):
        a, b = m.get(key), pm.get(key)
        if a is not None and b is not None and a and b and (a > 0) != (b > 0):
            mark("momentum", "changed", f"{ko} 5일 합계 {'순매수로' if a > 0 else '순매도로'} 바뀜",
                 f"{en} 5-day total turned to net {'buying' if a > 0 else 'selling'}")

    f, pf = check.get("fundamentals") or {}, prev.get("fundamentals") or {}
    q, pq = f.get("quarter") or {}, pf.get("quarter") or {}
    if q.get("key") and pq.get("key") and q["key"] != pq["key"]:
        mark("fundamentals", "changed", f"새 분기 실적 반영({q['title']})", f"New quarter reported ({q['title']})")
    c, pc = f.get("consensus") or {}, pf.get("consensus") or {}
    n = check["nation"]
    if c.get("target") and pc.get("target"):
        chg = (c["target"] / pc["target"] - 1) * 100
        if abs(chg) >= TARGET_CHANGED:
            mark("fundamentals", "check" if abs(chg) >= TARGET_CHECK else "changed",
                 f"목표가 평균 {_money(pc['target'], n)} → {_money(c['target'], n)} ({_pct(chg)})",
                 f"Target mean {_money_en(pc['target'], n)} → {_money_en(c['target'], n)} ({_pct(chg)})")
    if c.get("recomm") and pc.get("recomm") and abs(c["recomm"] - pc["recomm"]) >= RECOMM_CHANGED:
        mark("fundamentals", "changed", f"투자의견 평균 {pc['recomm']:.2f} → {c['recomm']:.2f}",
             f"Average rating {pc['recomm']:.2f} → {c['recomm']:.2f}")
    return sections


STATUS_RANK = {"first": 0, "same": 0, "changed": 1, "check": 2}
KEYS = ("trend", "momentum", "fundamentals", "news")
# 회원이 조이스틱으로 정하는 칸별 비중(%, 합 100). 정하기 전엔 고르게
DEFAULT_WEIGHTS = {k: 25 for k in KEYS}
# 변화 크기 = Σ 비중 × 수준(그대로 0 · 달라짐 1 · 확인 필요 2) ÷ 2 → 0~100. 이 값 이상이어야 알림(배지)
# 고른 비중(25)이면 한 칸만 달라져도 12.5로 알린다. 비중을 낮춘 칸의 '달라짐'은 알리지 않을 수 있다.
# '확인 필요'(120일선 이탈·목표가 크게 바뀜·중요 공시 등)는 비중과 상관없이 늘 알린다(사용자 결정 2026-12-17)
ALERT_MIN = 10


def alerting(sections: dict, weights: dict, related: bool = False) -> bool:
    if related or any((sections.get(k) or {}).get("status") == "check" for k in KEYS):
        return True
    return change_score(sections, weights) >= ALERT_MIN


def badge_count(sections: dict, weights: dict, related: bool = False) -> int:
    """아이콘 위 숫자: 알릴 만한 바뀐 점 수('확인 필요' 칸은 늘, '달라짐' 칸은 비중이 있을 때만) + 산 이유 관련 소식."""
    n = 0
    for k in KEYS:
        sec = sections.get(k) or {}
        if sec.get("status") == "check" or (sec.get("status") == "changed" and weights.get(k, 0) > 0):
            n += len(sec.get("notes") or [])
    return n + bool(related)


def change_score(sections: dict, weights: dict) -> int:
    return round(sum(weights.get(k, 0) * STATUS_RANK[(sections.get(k) or {}).get("status", "same")] for k in KEYS) / 2)


def short(check: dict) -> dict[str, dict]:
    """표에 넣는 칸별 '지금' 한 마디(사실만)."""
    out = {}
    t = check.get("trend") or {}
    marks = [t.get(f"above{k}") for k in (20, 60, 120) if t.get(f"above{k}") is not None]
    out["trend"] = _l(f"이평선 {len(marks)}개 중 {sum(marks)}개 위", f"Above {sum(marks)} of {len(marks)} MAs") if marks else _l("-", "-")
    m = check.get("momentum") or {}
    if m.get("ret20") is not None and m.get("rel20") is not None:
        out["momentum"] = _l(f"20일 {_pct(m['ret20'])} · 지수보다 {m['rel20']:+.1f}%p", f"20d {_pct(m['ret20'])} · {m['rel20']:+.1f} pts vs index")
    elif m.get("ret20") is not None:
        out["momentum"] = _l(f"20일 {_pct(m['ret20'])}", f"20d {_pct(m['ret20'])}")
    else:
        out["momentum"] = _l("-", "-")
    f = check.get("fundamentals") or {}
    q, c = f.get("quarter") or {}, f.get("consensus") or {}
    if q.get("profit_yoy") is not None:
        out["fundamentals"] = _l(f"영업이익 {_pct(q['profit_yoy'])} (전년비)", f"Op. profit {_pct(q['profit_yoy'])} YoY")
    elif q.get("revenue_yoy") is not None:
        out["fundamentals"] = _l(f"매출 {_pct(q['revenue_yoy'])} (전년비)", f"Revenue {_pct(q['revenue_yoy'])} YoY")
    elif c.get("target") and t.get("close"):
        out["fundamentals"] = _l(f"목표가 평균까지 {_pct((c['target'] / t['close'] - 1) * 100)}", f"{_pct((c['target'] / t['close'] - 1) * 100)} to target mean")
    else:
        out["fundamentals"] = _l("-", "-")
    items = check.get("new_items") or []
    n_fil = sum(x.get("kind") == "filing" for x in items)
    out["news"] = (_l(f"새 소식 {len(items)}건" + (f" · 공시 {n_fil}" if n_fil else ""), f"{len(items)} new" + (f" · {n_fil} filings" if n_fil else ""))
                   if items else _l("새 소식 없음", "Nothing new"))
    return out


def get_weights(db, member: int) -> tuple[dict, bool]:
    row = db.execute("SELECT weights FROM prefs WHERE member=?", (member,)).fetchone()
    if not row:
        return dict(DEFAULT_WEIGHTS), False
    try:
        got = json.loads(row[0])
        return {k: int(got.get(k, 0)) for k in KEYS}, True
    except (ValueError, TypeError, AttributeError):
        return dict(DEFAULT_WEIGHTS), False


def normalize(weights: dict) -> dict:
    """정수 %로 합 100(큰 나머지 순으로 1씩)."""
    total = sum(max(0, float(weights.get(k, 0))) for k in KEYS)
    if total <= 0:
        raise ValueError("all_zero")
    raw = {k: max(0, float(weights.get(k, 0))) * 100 / total for k in KEYS}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(KEYS, key=lambda k: raw[k] - out[k], reverse=True)[:100 - sum(out.values())]:
        out[k] += 1
    return out


def overall(sections: dict) -> str:
    worst = max((s["status"] for s in sections.values()), key=lambda s: STATUS_RANK[s])
    return worst if worst in ("changed", "check") else ("first" if all(s["status"] == "first" for s in sections.values()) else "same")


# ---------------------------------------------------------------- '산 이유' AI 대조

class ThesisCheck(BaseModel):
    related: bool = Field(description="소식 가운데 '산 이유'와 직접 관련된 것이 하나라도 있으면 true")
    items: list[int] = Field(default_factory=list, description="관련된 소식 번호(1부터)")
    note_ko: str = Field(default="", description="관련 소식이 산 이유에 대해 무엇을 말하는지 사실만 한 문장(80자 이내). 매수·매도·보유 의견 금지")
    note_en: str = Field(default="", description="Same sentence in English, facts only, no buy/sell/hold advice")


def thesis_prompt(name: str, thesis: str, items: list[dict]) -> str:
    lines = "\n".join(f"{i}. [{x.get('source') or ''}] {x['title']} — {(x.get('summary') or '')[:200]}" for i, x in enumerate(items, 1))
    return (f"종목: {name}\n투자자가 적은 '산 이유': {thesis}\n\n오늘 소식:\n{lines}\n\n"
            "위 소식 가운데 '산 이유'와 직접 관련된 것이 있는지 판단해라. 관련 없으면 related=false.\n"
            "관련 있으면 그 소식이 산 이유에 대해 무엇을 말하는지 사실만 적어라. 투자 판단(사라·팔아라·유지하라·좋다·나쁘다)은 쓰지 마라.")


def check_thesis(name: str, thesis: str, items: list[dict]) -> dict | None:
    if not thesis or not items or not AI.enabled():
        return None
    got = AI.structured(thesis_prompt(name, thesis, items[:10]), ThesisCheck)
    if not got:
        return None
    refs = [items[i - 1] for i in got.items if 1 <= i <= min(len(items), 10)]
    return {"related": bool(got.related and refs), "note": _l(got.note_ko.strip()[:120], got.note_en.strip()[:200]),
            "items": [{"title": x["title"], "url": x["url"]} for x in refs[:3]]}


# ---------------------------------------------------------------- 하루 점검

def run_code(code: str, now: datetime, fetch=gather) -> dict | None:
    """종목 하나 점검: 받기 → 계산 → 전날과 비교 → 저장 → '산 이유' 대조. 새 거래일이 아니면 기존 점검을 돌려준다."""
    raw = fetch(code, now)
    check = build_check(raw, now)
    if not check:
        log.warning("점검 실패(일봉 없음) %s: %s", code, raw.get("errors"))
        return None
    with connection(write=True) as db:
        prev = latest_check(db, code, before=check["date"])
        same_day = latest_check(db, code)
        same_day = same_day if same_day and same_day["date"] == check["date"] else None
        check["sections"] = compare(check, prev)
        check["status"] = overall(check["sections"])
        check["facts"] = facts(check)
        check["prev_date"] = prev and prev["date"]
        if same_day and same_day.get("sections") == check["sections"]:
            check["at"] = same_day["at"]
        save_check(db, check)
        theses = [r[0] for r in db.execute("SELECT DISTINCT thesis FROM holdings WHERE code=? AND thesis<>''", (code,))]
    if check["new_items"] and theses:
        name = check.get("name") or code
        for thesis in theses:
            key = thesis_key(thesis)
            with connection() as db:
                if db.execute("SELECT 1 FROM theses WHERE code=? AND key=? AND date=?", (code, key, check["date"])).fetchone():
                    continue
            if not _ai_take(now):
                log.warning("산 이유 대조 하루 상한(%d) 도달, %s 건너뜀", AI_MAX_PER_DAY, code)
                break
            try:
                got = check_thesis(name, thesis, check["new_items"])
            except Exception as e:
                log.warning("산 이유 대조 실패 %s: %s", code, type(e).__name__)
                continue
            if got:
                with connection(write=True) as db:
                    db.execute("INSERT OR REPLACE INTO theses(code,key,date,body) VALUES(?,?,?,?)",
                               (code, key, check["date"], json.dumps(got, ensure_ascii=False)))
    return check


def due(now: datetime, market: str) -> bool:
    """장 마감 뒤 하루 한 번. 한국: 평일 16:20 뒤. 미국: 한국 시간 화~토 07:30 뒤(미국 월~금 장 마감 다음 날 아침)."""
    h, m = RUN_AT[market]
    weekday_ok = now.weekday() < 5 if market == "KOR" else 1 <= now.weekday() <= 5
    if not weekday_ok or (now.hour, now.minute) < (h, m):
        return False
    with connection() as db:
        row = db.execute("SELECT day FROM runs WHERE market=?", (market,)).fetchone()
    return not row or row[0] != now.date().isoformat()


def run_market(market: str, now: datetime, fetch=gather) -> int:
    with connection() as db:
        codes = [r[0] for r in db.execute("SELECT DISTINCT code FROM holdings WHERE nation=? ORDER BY code", (market,))]
    done = 0
    with ThreadPoolExecutor(max_workers=3) as pool:  # 네이버·DART에 한꺼번에 몰리지 않게 조금씩
        for got in pool.map(lambda c: _safe_run(c, now, fetch), codes):
            done += bool(got)
    with connection(write=True) as db:
        db.execute("INSERT OR REPLACE INTO runs(market,day) VALUES(?,?)", (market, now.date().isoformat()))
    log.info("내 종목 점검(%s): %d/%d 종목", market, done, len(codes))
    return done


def _safe_run(code, now, fetch):
    try:
        return run_code(code, now, fetch)
    except Exception:
        log.exception("내 종목 점검 실패 %s", code)
        return None


def enabled() -> bool:
    return os.environ.get("FOLLOW_ENABLED") == "1"


def tick(now: datetime) -> None:
    """server.loop에서 1분마다 부른다. 할 일이 있으면 뒤에서 한 번만 돌린다."""
    if not enabled():
        return
    for market in ("KOR", "USA"):
        if due(now, market):
            with _lock:
                if market in _running:
                    continue
                _running.add(market)

            def work(mk=market):
                try:
                    run_market(mk, S.now_kst())
                finally:
                    with _lock:
                        _running.discard(mk)
            threading.Thread(target=work, name=f"follow-{market}", daemon=True).start()


def check_soon(code: str) -> None:
    """새로 등록한 종목은 저녁 점검을 기다리지 않고 바로 첫 점검을 만든다."""
    with _lock:
        if code in _running:
            return
        _running.add(code)

    def work():
        try:
            _safe_run(code, S.now_kst(), gather)
        finally:
            with _lock:
                _running.discard(code)
    threading.Thread(target=work, name=f"follow-{code}", daemon=True).start()


# ---------------------------------------------------------------- API

# 커뮤니티 로그인 쿠키(경로 /api/community)가 그대로 따라오게 그 아래에 둔다
PREFIX = "/api/community/follow"
router = APIRouter(prefix=PREFIX, route_class=CM.BoundedBodyRoute)


def _dev_allowed(request: Request) -> bool:
    if os.environ.get("FOLLOW_DEV_MEMBER") != "1" or not request.client:
        return False
    try:
        if not ipaddress.ip_address(request.client.host).is_loopback:
            return False
    except ValueError:
        return False
    return not any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-real-ip", "cf-connecting-ip"))


def member_of(request: Request) -> int:
    if not enabled():
        raise HTTPException(404, "not_found")
    if _dev_allowed(request):
        return 0
    with CM.connection() as db:
        return CM._member(db, request)


UNREAD_SCAN = 10  # 안 읽은 점검을 거슬러 보는 최대 수(약 2주)


def _seen_at(row: sqlite3.Row) -> str:
    """읽음 기준 시각(ISO). 아직 안 읽었으면 등록 시각 — 등록 전 점검으로는 알리지 않는다(첫 점검은 따로)."""
    seen = row["seen"] or ""
    if seen:
        return seen
    return datetime.fromtimestamp(row["created"], S.now_kst().tzinfo).isoformat(timespec="seconds")


def _thesis_on(db, code: str, thesis: str, day: str) -> dict | None:
    if not thesis:
        return None
    got = db.execute("SELECT body FROM theses WHERE code=? AND key=? AND date=?", (code, thesis_key(thesis), day)).fetchone()
    return json.loads(got[0]) if got else None


def _view(row: sqlite3.Row, db, weights: dict | None = None) -> dict:
    weights = weights or DEFAULT_WEIGHTS
    check = latest_check(db, row["code"])
    th = _thesis_on(db, row["code"], row["thesis"], check["date"]) if check else None
    score = change_score(check.get("sections") or {}, weights) if check else 0
    # 읽음 뒤의 점검을 모두 본다: 월요일 '확인 필요'를 못 보고 화요일이 '그대로'여도 알림이 남는다
    unread, changes, missed = False, 0, []
    if check:
        since = _seen_at(row)
        rows = db.execute("SELECT body FROM checks WHERE code=? AND at>? ORDER BY date DESC LIMIT ?",
                          (row["code"], since, UNREAD_SCAN)).fetchall()
        for (body,) in rows:
            c = json.loads(body)
            rel = bool((_thesis_on(db, row["code"], row["thesis"], c["date"]) or {}).get("related"))
            secs = c.get("sections") or {}
            if alerting(secs, weights, rel):
                unread = True
                changes += badge_count(secs, weights, rel)
                if c["date"] != check["date"]:
                    missed.append({"date": c["date"], "notes": [n for k in KEYS for n in (secs.get(k) or {}).get("notes") or []
                                                                 if (secs.get(k) or {}).get("status") in ("changed", "check")]})
    return {"code": row["code"], "name": row["name"], "nation": row["nation"], "thesis": row["thesis"],
            "created": row["created"], "unread": unread, "changes": changes, "score": score,
            "short": short(check) if check else None, "missed": missed,
            "check": None if not check else {k: check.get(k) for k in (
                "date", "at", "prev_date", "status", "sections", "facts", "new_items", "url", "name_en", "errors")},
            "thesis_check": th}


@router.get("")
def follow_list(request: Request):
    member = member_of(request)
    with connection() as db:
        weights, chosen = get_weights(db, member)
        rows = db.execute("SELECT * FROM holdings WHERE member=? ORDER BY created", (member,)).fetchall()
        items = [_view(r, db, weights) for r in rows]
    return {"holdings": items, "unread": sum(x["unread"] for x in items), "max": MAX_HOLDINGS,
            "weights": weights, "weights_set": chosen, "alert_min": ALERT_MIN}


@router.get("/alerts")
def follow_alerts(request: Request):
    """머리말 종 숫자만(가볍게)."""
    member = member_of(request)
    with connection() as db:
        weights, _ = get_weights(db, member)
        rows = db.execute("SELECT * FROM holdings WHERE member=?", (member,)).fetchall()
        views = [_view(r, db, weights) for r in rows]
        return {"unread": sum(v["unread"] for v in views), "changes": sum(v["changes"] for v in views)}


class Holding(BaseModel):
    code: str = Field(min_length=1, max_length=16)
    thesis: str = Field(default="", max_length=THESIS_MAX)


class Thesis(BaseModel):
    thesis: str = Field(default="", max_length=THESIS_MAX)


def _clean_thesis(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:THESIS_MAX]


@router.post("/holdings")
def follow_add(body: Holding, request: Request):
    member = member_of(request)
    if member != 0:
        CM.same_origin(request)
    code = body.code.strip()
    nation = WL.nation(code)
    if not nation:
        raise HTTPException(400, "invalid_code")
    q = WL.quote(code)
    if q.get("error") or not q.get("name"):
        raise HTTPException(404, "stock_not_found")
    with connection(write=True) as db:
        if db.execute("SELECT 1 FROM holdings WHERE member=? AND code=?", (member, code)).fetchone():
            raise HTTPException(409, "already_following")
        if db.execute("SELECT COUNT(*) FROM holdings WHERE member=?", (member,)).fetchone()[0] >= MAX_HOLDINGS:
            raise HTTPException(409, "too_many")
        db.execute("INSERT INTO holdings(member,code,name,nation,thesis,created) VALUES(?,?,?,?,?,?)",
                   (member, code, q["name"], nation, _clean_thesis(body.thesis), int(time.time())))
        fresh = latest_check(db, code) is None
    if fresh:
        check_soon(code)
    return {"ok": True, "code": code, "name": q["name"], "checking": fresh}


@router.put("/holdings/{code}")
def follow_thesis(code: str, body: Thesis, request: Request):
    member = member_of(request)
    if member != 0:
        CM.same_origin(request)
    with connection(write=True) as db:
        cur = db.execute("UPDATE holdings SET thesis=? WHERE member=? AND code=?", (_clean_thesis(body.thesis), member, code))
        if not cur.rowcount:
            raise HTTPException(404, "not_following")
    return {"ok": True}


@router.delete("/holdings/{code}")
def follow_remove(code: str, request: Request):
    member = member_of(request)
    if member != 0:
        CM.same_origin(request)
    with connection(write=True) as db:
        db.execute("DELETE FROM holdings WHERE member=? AND code=?", (member, code))
    return {"ok": True}


class Weights(BaseModel):
    trend: float = Field(ge=0, le=100)
    momentum: float = Field(ge=0, le=100)
    fundamentals: float = Field(ge=0, le=100)
    news: float = Field(ge=0, le=100)


@router.put("/weights")
def follow_weights(body: Weights, request: Request):
    """조이스틱으로 정한 칸별 비중. 합이 100이 아니어도 비율대로 맞춰 저장한다."""
    member = member_of(request)
    if member != 0:
        CM.same_origin(request)
    try:
        weights = normalize(body.model_dump())
    except ValueError:
        raise HTTPException(400, "all_zero")
    with connection(write=True) as db:
        db.execute("INSERT OR REPLACE INTO prefs(member,weights) VALUES(?,?)", (member, json.dumps(weights)))
    return {"ok": True, "weights": weights}


class Seen(BaseModel):
    code: str | None = Field(default=None, max_length=16)


@router.post("/seen")
def follow_seen(body: Seen, request: Request):
    """알림 읽음: 그 종목(없으면 전부)의 마지막 점검 시각까지 본 것으로."""
    member = member_of(request)
    if member != 0:
        CM.same_origin(request)
    with connection(write=True) as db:
        rows = db.execute("SELECT code FROM holdings WHERE member=?" + (" AND code=?" if body.code else ""),
                          (member, body.code) if body.code else (member,)).fetchall()
        for (code,) in rows:
            check = latest_check(db, code)
            if check:
                db.execute("UPDATE holdings SET seen=? WHERE member=? AND code=?", (check["at"], member, code))
    return {"ok": True}


def delete_member(member: int) -> None:
    """회원 탈퇴 때 등록 종목도 지운다."""
    with connection(write=True) as db:
        db.execute("DELETE FROM holdings WHERE member=?", (member,))
        db.execute("DELETE FROM prefs WHERE member=?", (member,))


CM.ON_WITHDRAW.append(delete_member)
