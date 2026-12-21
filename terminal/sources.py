"""시세·수급·뉴스·일정 수집.

키 없이 열리는 공개 엔드포인트만 쓴다.
- 네이버 증권: 국내·해외 지수, 원/달러 환율, 미 국채 10년물, WTI, 투자자별 매매동향, 시총 상위 종목
- 업비트: 비트코인 원화 시세
- 코인베이스: 비트코인 달러 시세(영어 화면)
- 구글 뉴스 RSS: 증시 헤드라인

야후(yfinance)는 짧은 시간에 여러 번 부르면 'Too Many Requests'로 막혀서 기본 출처에서 뺐다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

KST = timezone(timedelta(hours=9))
log = logging.getLogger("terminal.sources")
ROOT = Path(__file__).resolve().parent.parent
# 서버가 쓰는 파일(마지막 브리핑·급변 표시·화면 저장본·방문 수·문의). 공개 서버는 코드 폴더 밖
# (/opt/workers-terminal/cache, workers-terminal.service의 TERMINAL_CACHE): 배포가 코드 폴더를 통째로 바꿔도
# 복사할 필요가 없고, 지운 문의의 사본이 옛 코드 폴더(app.old)에 남지 않는다. 맥 개발은 저장소의 data/cache
CACHE = Path(os.environ.get("TERMINAL_CACHE") or ROOT / "data" / "cache")

NAVER_M = "https://m.stock.naver.com"
NAVER_API = "https://api.stock.naver.com"
UPBIT = "https://api.upbit.com/v1"
COINBASE = "https://api.exchange.coinbase.com/products/BTC-USD"

_S = requests.Session()
_S.headers["User-Agent"] = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
KRAKEN = "https://api.kraken.com/0/public"
# 코인 시세: 연결 오류뿐 아니라 잠깐 막힌 응답(429·5xx)도 0.5초·1초 쉬고 두 번 더. 1분 수집을 붙잡지 않게
# 서버의 Retry-After(점검 중이면 길다)는 따르지 않고, 다 실패하면 마지막 응답 그대로(HTTPError로 이유가 남게)
_COIN_RETRY = Retry(total=2, connect=2, read=2, status=2, other=0, status_forcelist=frozenset({429, 500, 502, 503, 504}),
                    allowed_methods=frozenset({"GET"}), backoff_factor=0.5, respect_retry_after_header=False, raise_on_status=False)
for _base in (COINBASE, KRAKEN):
    _S.mount(_base + "/", HTTPAdapter(max_retries=_COIN_RETRY))

RETRY = timedelta(minutes=10)

# ---------------------------------------------------------------- 중간 인증서가 빠진 사이트(AIA)
# 어떤 사이트(2026-12 KED Global)는 인증서를 보낼 때 중간 인증서를 빼먹는다. 브라우저·맥 curl은 시스템에 둔 것이나
# 인증서에 적힌 주소(AIA caIssuers)에서 받아 채우지만, requests(certifi)는 'unable to get local issuer certificate'로 끊는다.
# 그럴 때만 그 주소에서 중간 인증서를 받아, certifi의 최상위 인증서가 직접 서명한 것인지 확인하고, 맞으면 certifi에 더한
# 묶음으로 다시 연결한다. 검증은 끄지 않는다(받은 중간 인증서가 가짜면 서명 확인에서 떨어지고 원래 오류가 그대로 난다)
_AIA: dict[str, str | None] = {}  # 호스트 → 묶음 파일(못 만들었으면 None: 다음 갱신에 다시)
_AIA_LOCK = threading.Lock()


def _missing_issuer(e: Exception) -> bool:
    return isinstance(e, requests.exceptions.SSLError) and "unable to get local issuer certificate" in str(e)


def _aia_bundle(host: str, port: int = 443) -> str | None:
    import ssl
    import tempfile
    import warnings

    import certifi
    from cryptography import x509
    from cryptography.x509.oid import AuthorityInformationAccessOID

    leaf = x509.load_pem_x509_certificate(ssl.get_server_certificate((host, port), timeout=10).encode())  # 아직 믿지 않는 사본
    try:
        aia = leaf.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value
    except x509.ExtensionNotFound:
        return None
    with warnings.catch_warnings():  # certifi의 오래된 최상위 몇 개가 내는 일련번호 경고(검증과 무관)
        warnings.simplefilter("ignore")
        roots = x509.load_pem_x509_certificates(Path(certifi.where()).read_bytes())
    for d in aia:
        if d.access_method != AuthorityInformationAccessOID.CA_ISSUERS:
            continue
        url = d.access_location.value
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            continue
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        body = r.content
        try:
            mid = x509.load_der_x509_certificate(body)
        except ValueError:
            mid = x509.load_pem_x509_certificate(body)
        try:
            ca = mid.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        except x509.ExtensionNotFound:
            ca = False
        if not ca or mid.subject != leaf.issuer:
            continue
        leaf.verify_directly_issued_by(mid)  # 사이트 인증서를 정말 이 중간 인증서가 서명했는지
        for root in roots:
            if root.subject != mid.issuer:
                continue
            try:
                mid.verify_directly_issued_by(root)  # 중간 인증서는 certifi가 믿는 최상위가 서명한 것이어야
            except Exception:
                continue
            from cryptography.hazmat.primitives.serialization import Encoding
            fd, path = tempfile.mkstemp(prefix=f"pt-aia-{host}-", suffix=".pem")
            with os.fdopen(fd, "wb") as f:
                f.write(Path(certifi.where()).read_bytes() + b"\n" + mid.public_bytes(Encoding.PEM))
            log.info("%s: 중간 인증서를 AIA에서 받아 채움(%s)", host, mid.subject.rfc4514_string())
            return path
    return None


def get_tls(url: str, **kw) -> requests.Response:
    """_S.get과 같고, 사이트가 중간 인증서를 빼먹어 검증이 끊기면 AIA로 채워 한 번 더(검증은 그대로)."""
    host = urllib.parse.urlsplit(url).hostname or ""
    with _AIA_LOCK:
        bundle = _AIA.get(host)
    if bundle:
        return _S.get(url, verify=bundle, **kw)
    try:
        return _S.get(url, **kw)
    except requests.exceptions.SSLError as e:
        if not _missing_issuer(e):
            raise
        try:
            bundle = _aia_bundle(host, urllib.parse.urlsplit(url).port or 443)
        except Exception as aia_err:
            log.warning("%s: AIA 중간 인증서 받기 실패: %s", host, type(aia_err).__name__)
            bundle = None
        if not bundle:
            raise
        with _AIA_LOCK:
            _AIA[host] = bundle
        return _S.get(url, verify=bundle, **kw)



class RetryOnFail:
    """수집이 실패하면 RETRY(10분, 원래 주기가 더 짧으면 그 주기) 뒤 다시 받고, 또 실패하면 또 10분 뒤 — 받을 때까지.
    받으면 원래 주기(30분·6시간·하루·일주일 …)로 돌아간다.

    - record(failed): 시도가 끝날 때마다 부른다(오류가 하나라도 남았거나 예외가 났으면 True).
    - gap(every): 마지막 시도 뒤 다음 시도까지 최소 간격(늘 min(RETRY, every): 같은 곳을 그보다 자주 두드리지 않게).
    - wait(every, failed): 저장된 자료 시각 기준 다음 갱신까지. failed는 저장된 자료에 오류가 있는지
      (서버를 다시 켜 실패 횟수를 잊었어도 오류가 남아 있으면 10분 뒤 다시 본다).
    """

    def __init__(self):
        self.fails = 0

    def record(self, failed: bool) -> None:
        self.fails = self.fails + 1 if failed else 0

    def gap(self, every):
        return min(RETRY, every)

    def wait(self, every, failed: bool):
        return min(RETRY, every) if failed else every


GNEWS_PAUSE = 15 * 60
GNEWS_SPACING = 1.0


class GoogleNewsPaused(requests.ConnectionError):
    """Google News requests are paused after an HTTP 429 response."""


class _GoogleNews(HTTPAdapter):
    """구글 뉴스는 시장 뉴스·해외 기사·정치·목표가·X 후보가 이 세션으로 같이 묻는다. 한꺼번에 몰려 429를 받지 않게
    요청 시작을 1초 이상 띄우고, 429를 받으면 15분 동안 아무도 묻지 않는다."""

    def __init__(self):
        super().__init__(pool_maxsize=4, pool_block=True)
        self.paused_until = 0.0
        self._next_start = 0.0
        self._condition = threading.Condition()

    def send(self, request, **kwargs):
        with self._condition:
            while True:
                now = time.monotonic()
                if now < self.paused_until:
                    raise GoogleNewsPaused("Google News paused after 429")
                wait = self._next_start - now
                if wait <= 0:
                    self._next_start = now + GNEWS_SPACING
                    break
                self._condition.wait(timeout=wait)
        r = super().send(request, **kwargs)
        if r.status_code == 429:
            with self._condition:
                self.paused_until = max(self.paused_until, time.monotonic() + GNEWS_PAUSE)
                self._condition.notify_all()
        return r


_GNEWS = _GoogleNews()
_S.mount("https://news.google.com/", _GNEWS)


def gnews_paused() -> bool:
    return time.monotonic() < _GNEWS.paused_until



class TTLCache:
    """키별 (넣은 시각, 값) 캐시. 모듈마다 따로 쓰던 같은 코드를 하나로 모았다.

    - get(key, ttl, fn): ttl초 안이면 저장값, 아니면 fn()을 불러 저장(fn이 예외를 내면 저장하지 않는다).
    - peek(key): 만료됐어도 마지막 값(바깥 출처를 못 읽을 때 직전 값을 보여 주려고).
    - 넣은 지 오래된 것부터 지워 max_items개를 넘지 않는다(날짜가 든 주소·사용자가 보낸 종목 코드로 끝없이 커지지 않게).
    """

    def __init__(self, max_items: int = 1000):
        self._d: dict = {}
        self._max = max_items
        self._lock = threading.Lock()

    def peek(self, key, default=None):
        hit = self._d.get(key)
        return hit[1] if hit else default

    def put(self, key, val) -> None:
        with self._lock:
            self._d.pop(key, None)
            self._d[key] = (time.time(), val)
            while len(self._d) > self._max:
                self._d.pop(next(iter(self._d)))

    def get(self, key, ttl: float, fn):
        hit = self._d.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        val = fn()
        self.put(key, val)
        return val

    def stamps(self) -> dict:
        """키 → 넣은 시각(epoch 초)."""
        return {k: v[0] for k, v in list(self._d.items())}

    def clear(self) -> None:
        with self._lock:
            self._d.clear()

    def __len__(self) -> int:
        return len(self._d)


def band(score: float) -> str:
    """공포탐욕 점수의 구간. 이 터미널의 모든 게이지(시장 온도·CNN·실질·반도체)가 이것 하나를 쓴다.

    경계는 CNN 공포탐욕지수와 같다: 0–24 극단적 공포, 25–44 공포, 45–55 중립, 56–75 탐욕, 76–100 극단적 탐욕.
    화면 숫자와 구간이 어긋나지 않게 정수로 반올림한 뒤에 나눈다.
    """
    s = round(score)
    return "극단적 공포" if s < 25 else "공포" if s < 45 else "중립" if s <= 55 else "탐욕" if s <= 75 else "극단적 탐욕"


# 30일 추세(스파크라인)는 1분마다 다시 받을 필요가 없어 30분 동안 재사용한다.
HISTORY_TTL = 30 * 60
_HISTORY = TTLCache(1500)


def now_kst() -> datetime:
    return datetime.now(KST)


def _json(url: str):
    r = _S.get(url, timeout=10)
    r.raise_for_status()
    return r.json()


def _history(url: str) -> list:
    def get():
        data = _json(url)
        return (data.get("result") or []) if isinstance(data, dict) else data
    return _HISTORY.get(url, HISTORY_TTL, get)


def num(v) -> float | None:
    """'1,234.5' · '+98.96' · 'N/A' 같은 문자열을 숫자로."""
    if v is None:
        return None
    s = str(v).replace(",", "").replace("+", "").strip()
    if s in ("", "N/A", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _signed(v: float | None, direction: dict | None) -> float | None:
    """네이버가 하락인데 부호 없이 줄 때를 대비해 방향 코드로 부호를 맞춘다."""
    if v is None or not direction:
        return v
    if direction.get("name") in ("FALLING", "LOWER_LIMIT") and v > 0:
        return -v
    return v


def _series(history_newest_first: list, current: float | None, current_day: str,
            day_key: str = "localTradedAt", value_key: str = "closePrice") -> list[tuple[str, float]]:
    """최근 30거래일 (날짜, 종가). 오늘 값이 아직 일봉에 없으면 현재가를 붙인다."""
    pts = [(str(h.get(day_key, ""))[:10], num(h.get(value_key))) for h in reversed(history_newest_first)]
    pts = [(d, v) for d, v in pts if v is not None]
    if current is not None and (not pts or pts[-1][0] != current_day):
        pts.append((current_day, current))
    return pts[-30:]


def _spark(history_newest_first: list, current: float | None, current_day: str, **kw) -> list[float]:
    return [v for _, v in _series(history_newest_first, current, current_day, **kw)]


def _spark_days(history_newest_first: list, current: float | None, current_day: str) -> tuple[list[float], list[str]]:
    """(값, 날짜). 날짜는 화면이 두 지표를 날짜끼리 맞춰 '같이 움직인 날'을 셀 때 쓴다(같이 보기 묶음)."""
    pts = _series(history_newest_first, current, current_day)
    return [v for _, v in pts], [d for d, _ in pts]


def _quote(key, name, value, change, pct, as_of, status, spark, *, unit="", url="", delay="", note="", days=None):
    q = {
        "key": key, "name": name, "value": value, "change": change, "change_pct": pct,
        "as_of": as_of, "status": status, "spark": spark, "unit": unit, "url": url,
        "delay": delay, "note": note,
    }
    if days and len(days) == len(spark):
        q["days"] = days
    return q


# ---------------------------------------------------------------- 지수

def kr_index(code: str, name: str) -> dict:
    """코스피·코스닥."""
    b = _json(f"{NAVER_M}/api/index/{code}/basic")
    h = _history(f"{NAVER_M}/api/index/{code}/price?pageSize=30&page=1")
    d = b.get("compareToPreviousPrice")
    v = num(b.get("closePrice"))
    as_of = b.get("localTradedAt", "")
    spark, days = _spark_days(h, v, as_of[:10])
    return _quote(code, name, v, _signed(num(b.get("compareToPreviousClosePrice")), d),
                  _signed(num(b.get("fluctuationsRatio")), d), as_of, b.get("marketStatus"),
                  spark, url=b.get("endUrl", ""), delay=b.get("delayTimeName", ""), days=days)


def world_index(code: str, name: str, note: str = "") -> dict:
    """S&P 500(.INX) · 나스닥(.IXIC) · VIX(.VIX)."""
    b = _json(f"{NAVER_API}/index/{code}/basic")
    h = _history(f"{NAVER_API}/index/{code}/price?page=1&pageSize=30")
    v = num(b.get("closePriceRaw") or b.get("closePrice"))
    as_of = b.get("localTradedAt", "")
    spark, days = _spark_days(h, v, as_of[:10])
    return _quote(code, name, v, num(b.get("compareToPreviousClosePriceRaw")),
                  num(b.get("fluctuationsRatioRaw")), as_of, b.get("marketStatus"),
                  spark, url=b.get("endUrl", ""), delay=b.get("delayTimeName", ""), note=note, days=days)


# 네이버가 CME 상품(WTI 등)의 일별 가격을 2026-12부터 로그인 뒤로 숨겼다(401). 현재가는 주지만 등락도 '-'.
# 그래서 이력이 막히면 같은 상품을 다른 곳에서 받는다: 야후(현재가·등락·30일 한 묶음) → FRED(30일선만, 1~2일 늦음).
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_UA = "workers-terminal/1.0 (+https://workersterminal.com)"  # GCE에서 FRED는 크롬 흉내 UA면 멈춘다(life.py)
BACKUP = {"CLcv1": {"yahoo": "CL=F", "fred": "DCOILWTICO"}}
FRED_RETRY_WAIT = 2.0  # 막힌 뒤 마지막으로 한 번 더 묻기 전 쉬는 초
# FRED와 같은 곳(세인트루이스 연은)의 과거 판(빈티지) 보관소. 같은 계열·같은 최신 값을 주고, FRED가 막힌
# 2026-12-19에도 날짜 범위를 붙인 요청까지 받았다(맥·서버 모두). 열 이름에 판 날짜가 붙는다(DEXKOUS_20261218).
ALFRED_CSV = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
_VINTAGE = re.compile(r"^([A-Z0-9]+)_\d{8}$")


def _plain_header(text: str) -> str:
    """ALFRED 머리줄의 'ID_판날짜'를 FRED처럼 'ID'로."""
    head, nl, rest = text.lstrip("\ufeff").partition("\n")
    return ",".join(_VINTAGE.sub(r"\1", col.strip()) for col in head.split(",")) + nl + rest


def fred_csv(ids: str, start: str | None = None, end: str | None = None, timeout: float = 20) -> str:
    """FRED 그래프 CSV 본문. 2026-12-19부터 FRED(앞단 Akamai)가 날짜 범위(cosd·coed)를 붙인 요청을 403으로 막는다
    (날짜 없이 물으면 주는 계열도 있지만 계열마다 다르다). 그래서
    FRED 그대로 → ALFRED 그대로 → FRED 날짜 없이 → 2초 쉬고 ALFRED 한 번 더.
    날짜 없이 받으면 전체 기간이 오니, 부르는 쪽이 늘 날짜를 다시 거른다."""
    dated = {"id": ids, **({"cosd": start} if start else {}), **({"coed": end} if end else {})}
    tries = [(FRED_CSV, dated), (ALFRED_CSV, dated)]
    if start or end:
        tries.append((FRED_CSV, {"id": ids}))
    tries.append((ALFRED_CSV, dated))
    last: Exception | None = None
    for i, (url, params) in enumerate(tries):
        if i == len(tries) - 1:
            time.sleep(FRED_RETRY_WAIT)
        try:
            r = _S.get(url, params=params, headers={"User-Agent": FRED_UA}, timeout=timeout)
            r.raise_for_status()
            if "observation_date" not in r.text[:200]:
                raise ValueError("FRED CSV가 아닌 응답")
            if url == ALFRED_CSV:
                log.info("FRED %s: ALFRED에서 받음", ids)
            return _plain_header(r.text)
        except (requests.RequestException, ValueError) as e:
            last = e
    log.info("FRED %s 실패(%d번): %s", ids, len(tries), type(last).__name__)
    raise last
_NAVER_BLOCKED: dict[str, float] = {}  # 이력이 막힌 상품 → 막힌 시각. 6시간은 네이버를 다시 두드리지 않는다
NAVER_RETRY_AFTER = 6 * 3600


def _yahoo_daily(symbol: str) -> dict:
    """야후 일봉 한 묶음 → 현재가·전일 대비·최근 30거래일(날짜는 거래소 시각 기준)."""
    def get():
        # 야후는 크롬 흉내 UA를 429로 막고 우리 이름 UA는 받는다(2026-12-18 확인). query1이 막히면 query2
        for host in ("query1", "query2"):
            try:
                r = _S.get(f"{YAHOO_CHART.replace('query1', host)}/{urllib.parse.quote(symbol)}",
                           params={"range": "2mo", "interval": "1d"}, headers={"User-Agent": FRED_UA}, timeout=10)
            except requests.RequestException:
                if host == "query2":
                    raise
                continue
            if r.status_code != 429:
                break
        r.raise_for_status()
        res = ((r.json().get("chart") or {}).get("result") or [None])[0]
        if not res:
            raise ValueError("야후 빈 응답")
        m = res.get("meta") or {}
        tz = timezone(timedelta(seconds=int(m.get("gmtoffset") or 0)))
        closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
        rows = [(datetime.fromtimestamp(t, tz).date().isoformat(), round(c, 4))
                for t, c in zip(res.get("timestamp") or [], closes) if c is not None]
        v = num(m.get("regularMarketPrice"))
        if v is None or len(rows) < 2:
            raise ValueError("야후 값 없음")
        at = datetime.fromtimestamp(int(m.get("regularMarketTime") or 0), tz)
        day = at.date().isoformat()
        past = [c for d, c in rows if d < day]
        prev = past[-1] if past else None
        return {"value": v, "as_of": at.isoformat(), "day": day, "prev": prev,
                "history": [{"localTradedAt": d, "closePrice": c} for d, c in reversed(rows)]}
    return _HISTORY.get(f"yahoo:{symbol}", 5 * 60, get)


def _fred_daily(series: str) -> list:
    """FRED 일별 값(최근 → 과거). 30일선만 그린다(하루 이틀 늦게 올라온다)."""
    def get():
        start = (date.today() - timedelta(days=60)).isoformat()
        rows = []
        for line in fred_csv(series, start, timeout=15).splitlines()[1:]:
            d, _, v = line.partition(",")
            if d >= start and num(v) is not None:  # 날짜 없이 받으면 전체 기간이 온다
                rows.append({"localTradedAt": d, "closePrice": v})
        if len(rows) < 2:
            raise ValueError("FRED 값 없음")
        return list(reversed(rows))
    return _HISTORY.get(f"fred:{series}", HISTORY_TTL, get)


_BACKUP_COOL: dict[str, float] = {}  # 예비 출처 → 다시 물어도 되는 시각. 실패는 캐시에 안 남으니 1분마다 두드리지 않게
BACKUP_COOL = 15 * 60


def _cooled(name: str, fn):
    """예비 출처 부르기. 실패하면 15분 쉰다(그 사이 1분 갱신이 매번 타임아웃을 기다리지 않게)."""
    if time.time() < _BACKUP_COOL.get(name, 0):
        raise RuntimeError(f"{name} 쉬는 중")
    try:
        return fn()
    except Exception as e:
        _BACKUP_COOL[name] = time.time() + BACKUP_COOL
        log.warning("예비 시세 %s 실패(15분 쉼): %s", name, type(e).__name__)
        raise


def _market_backup(code: str, b: dict, key: str, name: str, unit: str, naver_err: Exception) -> dict:
    """네이버 이력이 막혔을 때. 다 막히면 처음 오류(네이버)를 그대로 올린다."""
    alt = BACKUP.get(code)
    if not alt:
        raise naver_err
    url = b.get("endUrl", "") or b.get("newPcUrl", "")
    try:
        y = _cooled("yahoo", lambda: _yahoo_daily(alt["yahoo"]))
        v, prev = y["value"], y["prev"]
        change = round(v - prev, 4) if prev else None
        pct = round(change / prev * 100, 2) if change is not None else None
        spark, days = _spark_days(y["history"], v, y["day"])
        return _quote(key, name, v, change, pct, y["as_of"], b.get("marketStatus"), spark, unit=unit,
                      url=url, delay=b.get("delayTimeName", ""), days=days)
    except Exception:
        pass
    v = num(b.get("closePrice"))
    if v is None:
        raise naver_err
    as_of = b.get("localTradedAt", "")
    try:
        h = _cooled("fred", lambda: _fred_daily(alt["fred"]))
    except Exception:
        h = []  # 선은 없어도 현재가는 보인다
    spark, days = _spark_days(h, v, as_of[:10])
    return _quote(key, name, v, None, None, as_of, b.get("marketStatus"), spark, unit=unit,
                  url=url, delay=b.get("delayTimeName", ""), days=days)


def market_index(category: str, code: str, key: str, name: str, unit: str) -> dict:
    """환율(exchange) · 유가(energy) · 국채(bond)."""
    b = _json(f"{NAVER_M}/front-api/marketIndex/productDetail?category={category}&reutersCode={code}")["result"]
    blocked = _NAVER_BLOCKED.get(code)
    if blocked and time.time() - blocked < NAVER_RETRY_AFTER:
        return _market_backup(code, b, key, name, unit, RuntimeError("네이버 이력 막힘(401)"))
    try:
        h = _history(f"{NAVER_M}/front-api/marketIndex/prices?category={category}&reutersCode={code}&page=1&pageSize=30")
    except Exception as e:
        if code in BACKUP:
            _NAVER_BLOCKED[code] = time.time()
        return _market_backup(code, b, key, name, unit, e)
    _NAVER_BLOCKED.pop(code, None)
    v = num(b.get("closePrice"))
    as_of = b.get("localTradedAt", "")
    spark, days = _spark_days(h, v, as_of[:10])
    return _quote(key, name, v, num(b.get("fluctuations")), num(b.get("fluctuationsRatio")), as_of,
                  b.get("marketStatus"), spark, unit=unit,
                  url=b.get("endUrl", "") or b.get("newPcUrl", ""), delay=b.get("delayTimeName", ""), days=days)


def bitcoin() -> dict:
    """업비트 KRW-BTC. 등락은 업비트 기준(매일 오전 9시 KST 시작가 대비)."""
    t = _json(f"{UPBIT}/ticker?markets=KRW-BTC")[0]
    h = _history(f"{UPBIT}/candles/days?market=KRW-BTC&count=30")
    v = num(t.get("trade_price"))
    spark = [num(c.get("trade_price")) for c in reversed(h) if num(c.get("trade_price")) is not None]
    if spark and v is not None:
        spark[-1] = v  # 가장 최근 일봉은 아직 진행 중이라 현재가로 바꿔 둔다
    d, tm = str(t.get("trade_date_kst", "")), str(t.get("trade_time_kst", ""))
    as_of = f"{d[:4]}-{d[4:6]}-{d[6:]}T{tm[:2]}:{tm[2:4]}:{tm[4:]}+09:00" if len(d) == 8 and len(tm) == 6 else ""
    pct = t.get("signed_change_rate")
    return _quote("btc", "비트코인", v, num(t.get("signed_change_price")),
                  round(pct * 100, 2) if pct is not None else None, as_of, "OPEN", spark[-30:],
                  unit="원", url="https://upbit.com/exchange?code=CRIX.UPBIT.KRW-BTC",
                  note="업비트 원화 시세, 오전 9시 대비")


COINBASE_PAUSE = 5 * 60  # 코인베이스가 못 주면(점검·503) 이만큼은 크라켄에서 받고 그 뒤 다시 코인베이스를 본다
_COINBASE_DOWN = {"until": 0.0}


def bitcoin_usd() -> dict:
    """영어 화면용 BTC 달러 시세: 코인베이스 → 못 받으면 크라켄(같은 BTC/USD, 등락도 같은 0시 UTC 기준).
    2026-12-20 코인베이스 거래소 API가 점검으로 503을 계속 줬다. 둘 다 안 되면 두 이유를 함께 올린다."""
    errors = []
    if time.time() >= _COINBASE_DOWN["until"]:
        try:
            out = bitcoin_usd_coinbase()
            _COINBASE_DOWN["until"] = 0.0
            return out
        except Exception as e:  # 바로 크라켄으로. 잠깐 쉬었다 다시 본다
            _COINBASE_DOWN["until"] = time.time() + COINBASE_PAUSE
            errors.append(f"Coinbase {type(e).__name__}: {e}")
            log.info("코인베이스 BTC-USD 실패(%s): 크라켄에서 받습니다", type(e).__name__)
    try:
        return bitcoin_usd_kraken()
    except Exception as e:
        errors.append(f"Kraken {type(e).__name__}: {e}")
    raise RuntimeError(" · ".join(errors) if errors else "Coinbase 쉬는 중 · Kraken 실패")


def _kraken(path: str):
    d = _json(f"{KRAKEN}/{path}")
    if not isinstance(d, dict) or d.get("error"):
        raise ValueError(f"Kraken error {d.get('error') if isinstance(d, dict) else 'bad response'}")
    r = d.get("result") or {}
    key = next((k for k in r if k != "last"), None)
    if key is None:
        raise ValueError("Kraken empty result")
    return r[key]


def bitcoin_usd_kraken() -> dict:
    """크라켄 XBT/USD. 등락은 오늘 0시(UTC) 시작가('o') 대비, 30일선은 일봉 종가 + 현재가. 시세 시각은 받은 시각."""
    t = _kraken("Ticker?pair=XBTUSD")
    v = num((t.get("c") or [None])[0])
    if v is None:
        raise ValueError("Kraken 값 없음")
    base = num(t.get("o"))
    rows = _HISTORY.get(f"{KRAKEN}/OHLC?pair=XBTUSD&interval=1440", HISTORY_TTL, lambda: _kraken("OHLC?pair=XBTUSD&interval=1440"))
    now = datetime.now(timezone.utc)
    start = int(datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp())
    past = sorted((c for c in rows if isinstance(c, list) and len(c) >= 5 and isinstance(c[0], (int, float)) and c[0] < start),
                  key=lambda c: c[0])
    spark = [x for x in (num(c[4]) for c in past[-29:]) if x is not None] + [v]
    change = v - base if base else None
    return {"value": v, "change": round(change, 2) if change is not None else None,
            "change_pct": round(change / base * 100, 2) if change is not None else None,
            "as_of": now_kst().isoformat(timespec="seconds"), "spark": spark, "currency": "USD",
            "url": "https://pro.kraken.com/app/trade/btc-usd", "note": "Kraken BTC/USD, change since 00:00 UTC"}


def bitcoin_usd_coinbase() -> dict:
    """코인베이스 BTC-USD(영어 화면용 달러 시세). 등락은 오늘 0시(UTC) 일봉 시작가 대비."""
    t = _json(f"{COINBASE}/ticker")
    candles = _history(f"{COINBASE}/candles?granularity=86400")
    rows = sorted((c for c in candles if isinstance(c, list) and len(c) >= 5), key=lambda c: c[0])
    v = num(t.get("price"))
    now = datetime.now(timezone.utc)
    start = int(datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp())
    today = next((c for c in rows if c[0] == start), None)
    past = [c for c in rows if c[0] < start]
    base = num(today[3]) if today else (num(past[-1][4]) if past else None)  # 오늘 일봉이 아직 없으면 어제 종가
    spark = [x for x in (num(c[4]) for c in past[-29:]) if x is not None] + ([v] if v is not None else [])
    stamp = str(t.get("time", ""))
    as_of = (datetime.fromisoformat(stamp[:19] + "+00:00").astimezone(KST).isoformat(timespec="seconds")
             if len(stamp) >= 19 else "")
    change = v - base if v is not None and base else None
    return {"value": v, "change": round(change, 2) if change is not None else None,
            "change_pct": round(change / base * 100, 2) if change is not None else None,
            "as_of": as_of, "spark": spark, "currency": "USD",
            "url": "https://www.coinbase.com/advanced-trade/spot/BTC-USD",
            "note": "Coinbase BTC-USD, change since 00:00 UTC"}


# ---------------------------------------------------------------- 수급·대장주

def kr_flows(code: str) -> dict:
    """투자자별 순매수(억 원)와 오른·내린 종목 수. 장중에는 잠정치다."""
    d = _json(f"{NAVER_M}/api/index/{code}/integration")
    deal = d.get("dealTrendInfo") or {}
    ud = d.get("upDownStockInfo") or {}
    biz = str(deal.get("bizdate", ""))
    return {
        "market": code,
        "date": f"{biz[:4]}-{biz[4:6]}-{biz[6:]}" if len(biz) == 8 else None,
        "foreign": num(deal.get("foreignValue")),
        "institution": num(deal.get("institutionalValue")),
        "individual": num(deal.get("personalValue")),
        "rise": int(num(ud.get("riseCount")) or 0) + int(num(ud.get("upperCount")) or 0),
        "fall": int(num(ud.get("fallCount")) or 0) + int(num(ud.get("lowerCount")) or 0),
        "steady": int(num(ud.get("steadyCount")) or 0),
        "unit": "억 원",
    }


_PREFERRED = re.compile(r"\d?우[A-C]?$")  # 삼성전자우, 현대차2우B 같은 우선주


def kr_leaders(n: int = 20) -> list[dict]:
    """코스피 시총 상위 n개(우선주 제외)."""
    d = _json(f"{NAVER_M}/api/stocks/marketValue/KOSPI?page=1&pageSize={n + 10}")
    out = []
    for s in d.get("stocks", []):
        if s.get("stockEndType") != "stock" or _PREFERRED.search(s.get("stockName", "")):
            continue
        out.append({
            "name": s["stockName"], "code": s.get("itemCode"),
            "change_pct": _signed(num(s.get("fluctuationsRatio")), s.get("compareToPreviousPrice")),
            "price": num(s.get("closePrice")), "cap": num(s.get("marketValue")),
            "url": s.get("endUrl", ""),
        })
        if len(out) == n:
            break
    return out


def us_leaders(n: int = 20) -> list[dict]:
    """나스닥 + 뉴욕거래소 시총 상위를 합쳐 n개."""
    from . import names  # names가 이 모듈(CACHE)을 불러 쓰므로 여기서
    rows, seen = [], set()
    for ex, size in (("NASDAQ", n), ("NYSE", n // 2)):
        d = _json(f"{NAVER_API}/stock/exchange/{ex}/marketValue?page=1&pageSize={size}")
        for s in d.get("stocks", []):
            name = re.sub(r"\s*(Class [A-Z]|ADR)$|\s*\(.*?\)", "", s.get("stockName", "")).strip()
            if s.get("stockEndType") != "stock" or name in seen:
                continue
            seen.add(name)
            rows.append({
                "name": name, "code": s.get("symbolCode"), "reuters": s.get("reutersCode"),
                "name_en": names.us_name(s.get("stockNameEng"), s.get("symbolCode")),
                "change_pct": _signed(num(s.get("fluctuationsRatioRaw") or s.get("fluctuationsRatio")),
                                      s.get("compareToPreviousPrice")),
                "price": num(s.get("closePriceRaw")), "cap": num(s.get("marketValueRaw")),
                "url": s.get("endUrl", ""),
            })
    rows.sort(key=lambda r: r["cap"] or 0, reverse=True)
    rows = rows[:n]
    # 네이버 목록은 미국 장이 열리기 전(한국 낮)엔 등락을 0으로 비운다 → 종목별 시세에서 직전 거래일 등락을 받는다
    if rows and all(not r["change_pct"] for r in rows):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as ex:
            for r, v in zip(rows, ex.map(_us_last_change, [r["reuters"] for r in rows])):
                if v is not None:
                    r["change_pct"] = v
    return rows


_LAST = TTLCache(500)


def _us_last_change(reuters: str | None) -> float | None:
    """마지막 두 일별 종가로 직전 거래일 등락률(%). 30분 캐시."""
    if not reuters:
        return None
    def get():
        today = now_kst().date()
        try:
            rows = _json(f"{NAVER_API}/chart/foreign/item/{reuters}/day?startDateTime="
                         f"{(today - timedelta(days=12)).strftime('%Y%m%d')}&endDateTime={today.strftime('%Y%m%d')}")
            closes = [float(r["closePrice"]) for r in rows if r.get("closePrice")]
            return round((closes[-1] / closes[-2] - 1) * 100, 2) if len(closes) >= 2 else None
        except Exception:
            return None
    return _LAST.get(reuters, HISTORY_TTL, get)


# ---------------------------------------------------------------- 뉴스

NEWS_QUERIES = {
    "MORNING": "뉴욕증시 OR 나스닥 OR 미국증시 when:1d",
    "LIVE": "코스피 OR 코스닥 OR 증시 when:1d",
    "EVENING": "코스피 OR 코스닥 OR 증시 when:1d",
    "WEEKEND": "증시 OR 코스피 OR 나스닥 OR 뉴욕증시 when:2d",  # 주말·미국장이 쉰 출근: 그 사이 나온 소식
}


def news(mode: str, limit: int = 40) -> list[dict]:
    q = NEWS_QUERIES.get(mode, NEWS_QUERIES["EVENING"])
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&hl=ko&gl=KR&ceid=KR:ko"
    r = _S.get(url, timeout=10)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    items, seen = [], set()
    for it in root.findall("./channel/item"):
        title = (it.findtext("title") or "").strip()
        src = it.find("source")
        source = (src.text or "").strip() if src is not None else ""
        if source and title.endswith(" - " + source):
            title = title[: -(len(source) + 3)].strip()
        key = re.sub(r"\W", "", title)
        if not title or key in seen:
            continue
        seen.add(key)
        try:
            published = parsedate_to_datetime(it.findtext("pubDate")).astimezone(KST).isoformat(timespec="minutes")
        except (TypeError, ValueError):
            published = None
        items.append({"id": len(items), "title": title, "source": source,
                      "link": it.findtext("link") or "", "published": published})
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------- 일정

def checkpoints(today: date, days: int = 30, limit: int = 4) -> list[dict]:
    """data/calendar.json에서 오늘부터 days일 안의 별 3개 일정만."""
    path = ROOT / "data" / "calendar.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for e in data.get("events", []):
        d = date.fromisoformat(e["date"])
        left = (d - today).days
        if 0 <= left <= days and e.get("stars", 0) >= 3:
            out.append({**e, "d_day": left, "calendar_as_of": data.get("updated")})
    from . import fomc_calendar, bea_calendar
    for event in fomc_calendar.events(today, days):
        meeting = date.fromisoformat(event["date"])
        if not any("FOMC" in e.get("title", "") and abs((date.fromisoformat(e["date"]) - meeting).days) <= 1
                   for e in out):
            out.append(event)
    for event in bea_calendar.events(today, days):
        aliases = ("PCE", "개인소득") if event["calendar_type"] == "pce" else ("GDP",)
        out = [e for e in out if not (not e.get("calendar_type") and e.get("country") == "US" and e["date"] == event["date"]
               and any(alias in (e.get("title", "") + e.get("title_en", "")) for alias in aliases))]
        out.append(event)
    out.sort(key=lambda e: (e["date"], e.get("time_kst", "")))
    return out[:limit]


# ---------------------------------------------------------------- 묶음

def _safe(fn, *args, errors: list, label: str):
    try:
        return fn(*args)
    except Exception as e:  # 한 출처가 죽어도 나머지는 보여 준다
        errors.append(f"{label}: {type(e).__name__}: {e}")
        return None


def collect_market() -> dict:
    """1분마다 부르는 시세 묶음."""
    errors: list[str] = []
    indices = [
        _safe(kr_index, "KOSPI", "코스피", errors=errors, label="코스피"),
        _safe(kr_index, "KOSDAQ", "코스닥", errors=errors, label="코스닥"),
        _safe(world_index, ".INX", "S&P 500", errors=errors, label="S&P 500"),
        _safe(world_index, ".IXIC", "나스닥", errors=errors, label="나스닥"),
        _safe(world_index, ".DJI", "다우", errors=errors, label="다우"),
        _safe(world_index, ".VIX", "VIX", "시장 공포지수", errors=errors, label="VIX"),
    ]
    macro = [
        _safe(market_index, "exchange", "FX_USDKRW", "usdkrw", "환율", "원", errors=errors, label="환율"),
        _safe(market_index, "bond", "US10YT=RR", "us10y", "미 국채 10년", "%", errors=errors, label="미 10년물"),
        _safe(market_index, "energy", "CLcv1", "wti", "유가(WTI)", "달러", errors=errors, label="WTI"),
        _safe(bitcoin, errors=errors, label="비트코인"),
    ]
    btc = next((q for q in macro if q and q["key"] == "btc"), None)
    usd = _safe(bitcoin_usd, errors=errors, label="비트코인(달러)") if btc else None
    if usd and usd.get("value") is not None:
        btc["usd"] = usd
    flows = [
        _safe(kr_flows, "KOSPI", errors=errors, label="코스피 수급"),
        _safe(kr_flows, "KOSDAQ", errors=errors, label="코스닥 수급"),
    ]
    return {
        "fetched_at": now_kst().isoformat(timespec="seconds"),
        "indices": [q for q in indices if q],
        "macro": [q for q in macro if q],
        "flows": [f for f in flows if f],
        "leaders": {
            "KR": _safe(kr_leaders, errors=errors, label="코스피 대장주") or [],
            "US": _safe(us_leaders, errors=errors, label="미국 대장주") or [],
        },
        "errors": errors,
    }
