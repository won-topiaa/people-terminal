"""주요 기업 실적 발표일 — 화면 '주요 일정'의 '실적'.

- 미국: Nasdaq 실적 달력(api.nasdaq.com/api/calendar/earnings?date=미국 날짜). 키 없음. 공식 API가 아니라 막힐 수 있다.
  날짜마다 그날 발표하는 회사가 모두 오고, 그중 US에 적은 회사만 쓴다. 회사가 날짜를 정해야 올라온다(추정 날짜는 안 나옴).
  장 마감 뒤 발표(time-after-hours)는 한국 시간 다음 날 새벽, 장 전 발표(time-pre-market)는 그날 밤이다.
- 국내: OpenDART(.env의 DART_KEY) '기업설명회(IR)개최(안내공시)' 중 개최목적에 실적이 든 것. 본문의 '일시'가 발표일.
  보통 2~3주 전에 공시한다. 삼성전자·LG전자 잠정실적처럼 미리 알리지 않는 발표는 여기 없다.
- 6시간마다 뒤에서 새로 받아 CACHE/earnings.json에 둔다(서버의 1분 갱신을 막지 않게). 한쪽을 못 받으면 그쪽은 지난 자료를 쓴다.
  못 받은 게 있거나 갱신이 통째로 실패하면 30분 뒤 다시(1분마다 바깥을 두드리지 않게).
- Nasdaq은 날짜가 지난 발표의 시각을 지운다(time-not-supplied). 그래서 전에 받은 같은 회사·같은 미국 날짜의 시각을 이어 쓴다
  (안 그러면 '오늘 새벽' 발표가 당일 아침 갱신 때 하루 앞 날짜로 바뀌어 사라진다).
- 오류 문구엔 예외 이름만 남긴다(DART 주소엔 키가 들어 있다).

회사와 '왜 보나' 한 줄은 손으로 고른다. 국내 증시에 영향이 큰 곳 + 미국 섹터마다 대장주(시가총액 1위). 별 3개는 휴대폰 첫 화면·브리핑에도 나간다.
"""
from __future__ import annotations

import html
import io
import json
import logging
import os
import re
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from . import sources as S

log = logging.getLogger("terminal.earnings")

PATH = S.CACHE / "earnings.json"
IR_PATH = S.CACHE / "dart_ir.json"  # 공시 번호 → 본문에서 읽은 일시·목적(같은 공시를 다시 받지 않게)
EVERY = timedelta(hours=6)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
DAYS = 30            # 화면에 싣는 기간(오늘부터)
NASDAQ = "https://api.nasdaq.com/api/calendar/earnings"
DART = "https://opendart.fss.or.kr/api"

US = [  # (티커, 이름, 별, 왜 보나)
    ("NVDA", "엔비디아", 3, "AI 칩 수요를 봅니다. HBM을 대는 SK하이닉스·삼성전자와 이어집니다."),
    ("MU", "마이크론", 3, "메모리 업황을 먼저 보여 줍니다. 삼성전자·SK하이닉스와 같이 움직입니다."),
    ("TSM", "TSMC", 3, "AI 칩 생산 주문을 봅니다. 반도체 업황의 잣대입니다."),
    ("AVGO", "브로드컴", 3, "빅테크가 맡기는 맞춤 AI 칩 수요를 봅니다."),
    ("AAPL", "애플", 3, "아이폰 판매를 봅니다. 국내 부품주와 이어집니다."),
    ("MSFT", "마이크로소프트", 3, "클라우드 성장과 AI 투자 규모를 봅니다."),
    ("GOOGL", "알파벳", 3, "검색 광고와 AI 투자 규모를 봅니다."),
    ("AMZN", "아마존", 3, "클라우드(AWS)와 미국 소비를 봅니다."),
    ("META", "메타", 3, "AI 데이터센터 투자 규모를 봅니다."),
    ("TSLA", "테슬라", 3, "전기차 판매를 봅니다. 2차전지주와 이어집니다."),
    ("AMD", "AMD", 2, "AI 칩·PC 수요를 봅니다."),
    ("ASML", "ASML", 2, "반도체 장비 주문으로 업계 투자를 봅니다."),
    ("ORCL", "오라클", 2, "AI 데이터센터 주문을 봅니다."),
    ("DELL", "델", 2, "AI 서버 주문을 봅니다."),
    ("MRVL", "마벨", 2, "데이터센터용 맞춤 칩 수요를 봅니다."),
    ("QCOM", "퀄컴", 2, "스마트폰 칩 수요를 봅니다."),
    ("INTC", "인텔", 2, "PC·파운드리 업황을 봅니다."),
    ("JPM", "JP모건", 2, "금융 대장주. 미국 실적 시즌을 여는 은행으로, 미국 경기를 봅니다."),
    ("WMT", "월마트", 2, "필수소비재 대장주. 미국 소비 경기를 봅니다."),
    # 섹터 대장주(2026-11-22 사용자: 미국 섹터마다 대장주는 기본으로). S&P 500 11개 섹터에서 시가총액 1위.
    # 정보기술·커뮤니케이션·임의소비재·필수소비재·금융은 위에 이미 있다(금융은 주말에 발표하는 버크셔 대신 JP모건)
    ("LLY", "일라이릴리", 2, "헬스케어 대장주. 비만약 판매로 국내 제약·바이오 흐름을 봅니다."),
    ("XOM", "엑슨모빌", 2, "에너지 대장주. 유가와 정유·화학 업황을 봅니다."),
    ("GE", "GE에어로스페이스", 2, "산업재 대장주. 항공기 엔진 주문으로 항공·방산 경기를 봅니다."),
    ("LIN", "린데", 2, "소재 대장주. 산업용 가스 수요로 제조업 경기를 봅니다."),
    ("NEE", "넥스트에라에너지", 2, "유틸리티 대장주. AI 전력 수요와 전력기기주 흐름을 봅니다."),
    ("WELL", "웰타워", 2, "부동산(리츠) 대장주. 금리와 부동산 경기를 봅니다."),
]
KR = [  # (DART 고유번호, 이름, 별, 왜 보나)
    ("00126380", "삼성전자", 3, "메모리·스마트폰 업황을 봅니다. 코스피에서 비중이 가장 큽니다."),
    ("00164779", "SK하이닉스", 3, "HBM·메모리 업황을 봅니다."),
    ("01515323", "LG에너지솔루션", 2, "2차전지 업황을 봅니다."),
    ("00877059", "삼성바이오로직스", 2, "바이오 위탁생산 수요를 봅니다."),
    ("00164742", "현대차", 2, "자동차 판매와 환율 효과를 봅니다."),
    ("00106641", "기아", 2, "자동차 판매와 환율 효과를 봅니다."),
    ("00413046", "셀트리온", 2, "바이오시밀러 판매를 봅니다."),
    ("00266961", "네이버", 2, "국내 광고·커머스 경기를 봅니다."),
    ("00258801", "카카오", 2, "국내 광고·플랫폼 경기를 봅니다."),
    ("00688996", "KB금융", 2, "은행 이익과 주주환원을 봅니다."),
    ("00126566", "한화에어로스페이스", 2, "방산 수출을 봅니다."),
    ("00401731", "LG전자", 2, "가전·전장 업황을 봅니다."),
]
# 영어 화면용 이름과 '왜 보나'(티커·DART 고유번호 → (이름, 한 줄)). 위 목록에 회사를 넣으면 여기도 넣는다
EN = {
    "NVDA": ("Nvidia", "Shows AI chip demand, which links to HBM suppliers SK hynix and Samsung Electronics."),
    "MU": ("Micron", "An early read on memory chips; tends to move with Samsung Electronics and SK hynix."),
    "TSM": ("TSMC", "Shows AI chip production orders, a gauge of the chip cycle."),
    "AVGO": ("Broadcom", "Shows demand for custom AI chips ordered by big tech."),
    "AAPL": ("Apple", "Shows iPhone sales, which link to Korean parts makers."),
    "MSFT": ("Microsoft", "Shows cloud growth and the size of AI spending."),
    "GOOGL": ("Alphabet", "Shows search advertising and the size of AI spending."),
    "AMZN": ("Amazon", "Shows cloud (AWS) and US consumer spending."),
    "META": ("Meta", "Shows how much is being spent on AI data centers."),
    "TSLA": ("Tesla", "Shows EV sales, which link to battery stocks."),
    "AMD": ("AMD", "Shows AI chip and PC demand."),
    "ASML": ("ASML", "Chip equipment orders show industry investment."),
    "ORCL": ("Oracle", "Shows AI data center orders."),
    "DELL": ("Dell", "Shows AI server orders."),
    "MRVL": ("Marvell", "Shows demand for custom data center chips."),
    "QCOM": ("Qualcomm", "Shows smartphone chip demand."),
    "INTC": ("Intel", "Shows PC and foundry conditions."),
    "JPM": ("JPMorgan", "Financials leader. The bank that opens US earnings season; a read on the US economy."),
    "WMT": ("Walmart", "Consumer staples leader. A read on US consumer spending."),
    "LLY": ("Eli Lilly", "Health care leader. Obesity drug sales steer Korean pharma and biotech."),
    "XOM": ("ExxonMobil", "Energy leader. Shows oil prices and refining and chemical conditions."),
    "GE": ("GE Aerospace", "Industrials leader. Jet engine orders show the aviation and defense cycle."),
    "LIN": ("Linde", "Materials leader. Industrial gas demand shows manufacturing activity."),
    "NEE": ("NextEra Energy", "Utilities leader. Shows AI power demand and power equipment stocks."),
    "WELL": ("Welltower", "Real estate (REIT) leader. Shows rates and the property cycle."),
    "00126380": ("Samsung Electronics", "Shows memory and smartphone conditions. The largest weight in the KOSPI."),
    "00164779": ("SK hynix", "Shows HBM and memory conditions."),
    "01515323": ("LG Energy Solution", "Shows battery industry conditions."),
    "00877059": ("Samsung Biologics", "Shows demand for contract biomanufacturing."),
    "00164742": ("Hyundai Motor", "Shows car sales and the currency effect."),
    "00106641": ("Kia", "Shows car sales and the currency effect."),
    "00413046": ("Celltrion", "Shows biosimilar sales."),
    "00266961": ("NAVER", "Shows Korean advertising and e-commerce."),
    "00258801": ("Kakao", "Shows Korean advertising and platform activity."),
    "00688996": ("KB Financial Group", "Shows bank profits and shareholder returns."),
    "00126566": ("Hanwha Aerospace", "Shows defense exports."),
    "00401731": ("LG Electronics", "Shows home appliance and auto parts conditions."),
}
_EN_BY_NAME = {name: EN[code] for code, name, *_ in KR}  # 저장된 국내 일정엔 고유번호가 없어 이름으로 찾는다
US_TIME = {"time-after-hours": "새벽", "time-pre-market": "밤"}  # 한국 시간으로
# 장 전·장중·장 뒤 어느 때 발표해도 한국 시간으론 그 미국 날짜의 밤(21시쯤)부터 다음 날 새벽~아침 사이
NO_TIME = "밤~새벽"
ORDER = {"새벽": "06:00", "오전": "09:00", "오후": "14:00", "밤": "21:00", NO_TIME: "21:00"}  # 같은 날 안에서 줄 세우기

_DATA: dict = {"at": None, "events": [], "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None  # 마지막으로 받으러 간 시각


# ---------------------------------------------------------------- 읽기(서버·화면·브리핑)

def order_key(e: dict) -> tuple[str, str]:
    """(날짜, 시각) — '새벽'·'밤'처럼 말로 적힌 시각도 같은 날 안에서 순서가 맞게."""
    t = e.get("time_kst") or ""
    return e["date"], t if re.fullmatch(r"\d{2}:\d{2}", t) else ORDER.get(t, "12:00" if t else "23:59")


def upcoming(today: date, days: int = DAYS, min_stars: int = 2, start: date | None = None) -> list[dict]:
    """오늘(또는 start)부터 days일 안의 실적 일정. 파일에서 읽은 것만 쓴다(여기선 바깥에 묻지 않는다)."""
    start = start or today
    out = []
    for e in _DATA.get("events") or []:
        d = date.fromisoformat(e["date"])
        if start <= d and 0 <= (d - today).days <= days and e.get("stars", 0) >= min_stars:
            out.append({**e, **english(e), "d_day": (d - today).days})
    return sorted(out, key=order_key)


def english(e: dict) -> dict:
    """영어 화면용 name_en·title_en·why_en. 저장된 일정(earnings.json)에도 읽을 때 붙인다."""
    en = EN.get(e.get("ticker") or "") or _EN_BY_NAME.get(e.get("name") or "")
    if not en:
        return {}
    return {"name_en": en[0], "title_en": f"{en[0]} earnings", "why_en": en[1]}


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "count": len(_DATA.get("events") or []), "errors": errors()}


def load() -> None:
    """서버를 켤 때 마지막 자료를 읽는다(없으면 빈 채로, 첫 갱신 때 받는다)."""
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("events"), list):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def stale(now: datetime) -> bool:
    """받을 때가 됐는지: 6시간 지남(못 받은 게 있었으면 30분). 마지막 시도 뒤 30분 안엔 다시 안 간다."""
    if _tried and now - _tried < _RETRY.gap(EVERY):
        return False
    try:
        age = now - datetime.fromisoformat(_DATA["at"])
    except (TypeError, KeyError, ValueError):
        return True
    return age >= _RETRY.wait(EVERY, bool(_DATA.get("errors")))


def refresh_soon(now: datetime) -> None:
    """낡았으면 뒤에서 새로 받는다(1분 갱신은 기다리지 않고 지금 자료로 화면을 만든다)."""
    global _running, _tried
    with _lock:
        if _running or not stale(now):
            return
        _running, _tried = True, now

    def run():
        global _running
        try:
            refresh(now)
            _RETRY.record(bool(_DATA.get("errors")))
        except Exception as e:  # 예외 이름만(requests 오류 문구엔 DART 키가 든 주소가 들어간다)
            _RETRY.record(True)
            log.warning("실적 일정 갱신 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="earnings", daemon=True).start()


# ---------------------------------------------------------------- 미국(Nasdaq)

def _nasdaq_day(d: date) -> list[dict]:
    r = S._S.get(NASDAQ, params={"date": d.isoformat()}, headers={"Accept": "application/json"}, timeout=15)
    r.raise_for_status()
    return ((r.json() or {}).get("data") or {}).get("rows") or []


# 예비 출처: StockAnalysis 종목 페이지 자료(__data.json)의 다음(또는 막 지난) 실적 발표일. 시각(장 전·장 후)은 없어서
# 전에 Nasdaq에서 받은 같은 회사·같은 날의 시각을 이어 쓴다(us_events의 known). 25종목을 4개씩 받아 2초 안팎
BACKUP_URL = "https://stockanalysis.com/stocks/{}/__data.json"
BACKUP_UA = "workers-terminal/1.0 (+https://workersterminal.com)"


BACKUP_PAGE = "https://stockanalysis.com/stocks/{}/"


def _backup_date(sym: str) -> str | None:
    """확정된 실적 발표일(미국 날짜). 추정 날짜('Est. Earnings')면 None — Nasdaq처럼 회사가 정한 날짜만 쓴다.
    자료 모양이 달라 날짜를 못 읽으면 ValueError(못 받은 것과 같이 센다)."""
    r = S._S.get(BACKUP_URL.format(sym.lower()), headers={"User-Agent": BACKUP_UA}, timeout=10)
    r.raise_for_status()
    for node in r.json().get("nodes") or []:
        data = (node or {}).get("data") or []
        ref = lambda k, v: v.get(k) if type(v.get(k)) is int and 0 <= v.get(k) < len(data) else None  # noqa: E731
        for v in data:  # SvelteKit 자료: 값은 data의 칸 번호. 음수는 undefined 같은 표시라 값이 아니다
            if not isinstance(v, dict) or "earningsDate" not in v:
                continue
            i, label = ref("earningsDate", v), ref("earningsDateLabel", v)
            if label is not None and str(data[label]).strip().lower().startswith("est"):
                return None
            if i is None:
                raise ValueError("earningsDate 없음")
            return datetime.strptime(str(data[i]).strip(), "%b %d, %Y").date().isoformat()
    raise ValueError("earningsDate 없음")


def _backup_rows() -> tuple[dict[str, list[dict]], set[str]]:
    """(미국 날짜 → Nasdaq 모양의 줄 목록, 확정 날짜를 못 얻은 티커). 못 얻은 회사는 지난 자료를 그대로 둔다.
    추정 날짜뿐인 회사도 여기에 든다(지난번 Nasdaq이 준 확정 날짜를 지우지 않게). 절반 넘게 못 읽으면 실패."""
    syms = [x[0] for x in US]
    with ThreadPoolExecutor(max_workers=4) as pool:
        got = list(pool.map(lambda sym: _try(_backup_date, sym), syms))
    if sum(1 for _, err in got if err) * 2 > len(syms):
        raise RuntimeError(next(err for _, err in got if err))
    out: dict[str, list[dict]] = {}
    for sym, (day, _) in zip(syms, got):
        if day:
            out.setdefault(day, []).append({"symbol": sym, "source": BACKUP_PAGE.format(sym.lower())})
    return out, {sym for sym, (day, _) in zip(syms, got) if not day}


def us_event(row: dict, us_day: date) -> dict | None:
    """Nasdaq 한 줄 → 한국 시간 일정. 목록에 없는 회사면 None."""
    hit = next((x for x in US if x[0] == (row.get("symbol") or "").upper()), None)
    if not hit:
        return None
    sym, name, stars, why = hit
    when = US_TIME.get(row.get("time") or "")
    kst = us_day + timedelta(days=1) if when == "새벽" else us_day
    return {"date": kst.isoformat(), "time_kst": when or NO_TIME, "us_date": us_day.isoformat(),
            "title": f"{name} 실적", "name": name, "ticker": sym, "country": "US", "kind": "earnings",
            "stars": stars, "why": why, "quarter": row.get("fiscalQuarterEnding") or "",
            "source": row.get("source") or f"https://www.nasdaq.com/market-activity/stocks/{sym.lower()}/earnings"}


def us_events(today: date, prev: list[dict], days: int = DAYS + 3) -> tuple[list[dict], list[str]]:
    """어제(미국 날짜) ~ days일 뒤 평일. 못 받은 날은 지난 자료의 그날 일정을 그대로 둔다.
    시각이 빠졌으면(지난 발표) 전에 받은 같은 회사·같은 날의 시각을 쓴다."""
    known = {(e.get("ticker"), e.get("us_date")): e for e in prev if e.get("time_kst") in US_TIME.values()}
    span = [today - timedelta(days=1) + timedelta(days=i) for i in range(days + 1)]
    span = [d for d in span if d.weekday() < 5]
    with ThreadPoolExecutor(max_workers=4) as pool:
        got = list(pool.map(lambda d: _try(_nasdaq_day, d), span))
    backup = None
    if any(err for _, err in got):  # Nasdaq이 막히면(2026-12-18 하루 내내 응답 없음) 다른 곳에서 날짜만이라도
        backup, backup_err = _try(_backup_rows)
        if backup_err:
            log.info("실적(미국) 예비 출처도 실패: %s", backup_err)
    out, failed = [], []
    for d, (rows, err) in zip(span, got):
        if err and backup is not None:
            rows, missing = backup[0].get(d.isoformat(), []), backup[1]
            # 예비 출처에서 못 받은 회사는 지난 자료의 그날 일정을 둔다
            out += [e for e in prev if e.get("country") == "US" and e.get("us_date") == d.isoformat()
                    and e.get("ticker") in missing]
        elif err:
            failed.append(err)
            out += [e for e in prev if e.get("country") == "US" and e.get("us_date") == d.isoformat()]
            continue
        for e in (us_event(r, d) for r in rows):
            if e and e["time_kst"] == NO_TIME and (e["ticker"], e["us_date"]) in known:
                old = known[(e["ticker"], e["us_date"])]
                e = {**e, "date": old["date"], "time_kst": old["time_kst"]}
            if e and e["date"] >= today.isoformat():
                out.append({**e, "calendar_as_of": today.isoformat()})
    errs = [f"실적(미국) {len(failed)}일 못 읽음: {failed[0]}"] if failed else []
    return _first_per_company(out, "ticker"), errs


# ---------------------------------------------------------------- 국내(DART)

_WHEN = [re.compile(r"일시\s*(\d{4})\s*[-.]\s*(\d{1,2})\s*[-.]\s*(\d{1,2})\.?\s*(?:\(\S\)\s*)?(\d{1,2}:\d{2})?"),
         re.compile(r"일시\s*(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*(?:\(\S\)\s*)?(?:오전|오후)?\s*(\d{1,2}:\d{2})?")]
_PURPOSE = re.compile(r"개최\s*목적\s*(.+?)\s*4\s*\.\s")
_EARN = re.compile(r"실적|\d\s*분기\s*(?:기업설명회|컨퍼런스|conference)|(?:연간|결산)\s*(?:기업설명회|컨퍼런스)", re.I)
_PERIOD = re.compile(r"\d\s*분기|연간|결산|상반기|하반기")  # 같은 설명회를 묶는 열쇠(연도는 공시마다 적기도 빼기도 한다)


def doc_text(raw: bytes) -> str:
    """공시 원문(XML) → 한 줄 글자."""
    t = raw.decode("utf-8", "replace")
    t = re.sub(r"<style.*?</style>", " ", t, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def parse_ir(text: str) -> dict | None:
    """'기업설명회(IR)개최' 본문 → {date, time, purpose}. 실적 설명회가 아니면(해외 포럼·NDR 등) None."""
    purpose = _PURPOSE.search(text)
    purpose = purpose.group(1).strip() if purpose else ""
    if not _EARN.search(purpose):
        return None
    for rx in _WHEN:
        m = rx.search(text)
        if m:
            y, mo, d, hm = m.groups()
            try:
                day = date(int(y), int(mo), int(d))
            except ValueError:
                return None
            if hm and len(hm) == 4:
                hm = "0" + hm
            return {"date": day.isoformat(), "time": hm or "", "purpose": purpose[:60]}
    return None


def _dart(path: str, **params):
    r = S._S.get(f"{DART}/{path}", params={"crtfc_key": os.environ["DART_KEY"], **params}, timeout=20)
    r.raise_for_status()
    return r


def _ir_doc(rno: str) -> dict | None:
    r = _dart("document.xml", rcept_no=rno)
    try:
        z = zipfile.ZipFile(io.BytesIO(r.content))
    except zipfile.BadZipFile:
        raise RuntimeError("공시 본문 없음")  # 키·한도 오류면 zip 대신 짧은 XML이 온다
    return parse_ir(doc_text(z.read(z.namelist()[0])))


def kr_events(today: date, prev: list[dict]) -> tuple[list[dict], list[str]]:
    if not os.environ.get("DART_KEY"):
        return [e for e in prev if e.get("country") == "KR"], ["실적(국내): DART_KEY 없음"]
    try:
        cache = json.loads(IR_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    out, errs = [], []
    bgn = (today - timedelta(days=60)).strftime("%Y%m%d")
    for code, name, stars, why in KR:
        rows, err = _try(lambda: _dart("list.json", corp_code=code, bgn_de=bgn, end_de=today.strftime("%Y%m%d"),
                                       pblntf_ty="I", page_count=100).json())
        if err or rows.get("status") not in ("000", "013"):
            errs.append(f"{name} {err or rows.get('status')}")
            out += [e for e in prev if e.get("country") == "KR" and e.get("name") == name]
            continue
        found: dict[str, dict] = {}
        doc_failed = False
        for it in sorted(rows.get("list") or [], key=lambda x: x["rcept_no"]):
            if "기업설명회" not in it["report_nm"]:
                continue
            rno = it["rcept_no"]
            if rno not in cache:
                ir, err = _try(_ir_doc, rno)
                if err:
                    errs.append(f"{name} 본문 {err}")
                    doc_failed = True
                    continue
                cache[rno] = ir
            ir = cache[rno]
            if not ir or ir["date"] < today.isoformat():  # 실적 설명회가 아니거나 이미 지난 것
                continue
            period = _PERIOD.search(ir["purpose"])
            key = re.sub(r"\s", "", period.group(0)) if period else "실적"
            # 같은 분기 설명회가 둘이면 먼저 하는 것, 정정 공시면 그걸로
            if key not in found or "정정" in it["report_nm"] or ir["date"] < found[key]["date"]:
                found[key] = {"date": ir["date"], "time_kst": ir["time"], "title": f"{name} 실적", "name": name,
                              "calendar_as_of": today.isoformat(),
                              "country": "KR", "kind": "earnings", "stars": stars, "why": why, "what": ir["purpose"],
                              "source": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rno}"}
        if doc_failed and not found:  # 설명회 본문을 못 읽었으면 직전에 알던 일정을 그대로 둔다
            out += [e for e in prev if e.get("country") == "KR" and e.get("name") == name]
            continue
        out += list(found.values())
    cut = (today - timedelta(days=120)).strftime("%Y%m%d")
    cache = {k: v for k, v in cache.items() if k[:8] >= cut}
    _save(IR_PATH, cache)
    return _first_per_company(out, "name"), ([f"실적(국내): {', '.join(errs[:3])}"] if errs else [])


# ---------------------------------------------------------------- 묶기

def _try(fn, *args):
    try:
        return fn(*args), None
    except Exception as e:
        return None, type(e).__name__


def _first_per_company(events: list[dict], key: str) -> list[dict]:
    """한 회사는 가장 가까운 발표 하나만(정해진 다음 분기 날짜가 미리 올라와도 겹치지 않게)."""
    best: dict[str, dict] = {}
    for e in sorted(events, key=order_key):
        best.setdefault(e[key], e)
    return sorted(best.values(), key=order_key)


def _save(path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def refresh(now: datetime) -> dict:
    """미국·국내를 새로 받아 바꿔 끼운다. 지난 날짜는 버린다."""
    global _DATA
    today = now.date()
    prev = [e for e in _DATA.get("events") or [] if e["date"] >= today.isoformat()]
    us, e1 = us_events(today, prev)
    kr, e2 = kr_events(today, prev)
    data = {"at": now.isoformat(timespec="seconds"), "events": sorted(us + kr, key=order_key), "errors": e1 + e2}
    _DATA = data
    try:
        _save(PATH, data)
    except OSError as e:
        log.warning("실적 일정 저장 실패: %s", type(e).__name__)
    log.info("실적 일정 %d건(미국 %d · 국내 %d) %s", len(data["events"]), len(us), len(kr), data["errors"] or "")
    return data
