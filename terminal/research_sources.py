"""Collectors for public data used by Korea Research."""

import io
import json
import logging
import math
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date
from html import unescape as html_unescape
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZipFile

import requests
from concurrent.futures import ThreadPoolExecutor

from . import exports as X
from . import foreign as F
from . import names as N
from . import sources as S

log = logging.getLogger(__name__)

COMTRADE = "https://comtradeapi.un.org/public/v1"
PREVIEW_LIMIT = 500
MOF = "https://www.mof.go.kr"
MOF_BOARD = {"bbsSeq": "10", "menuSeq": "971"}
MOF_ITEM = re.compile(r"""fn_selectDoc\('(\d+)'\)[^>]+title="\[게시글 바로가기\] ([^"]+)""")
PORT_TITLE = re.compile(r"^(\d{4})년\s*(?:([1-4])\s*분기)?[,\s]*(?:전국\s*(?:무역항|항만)|국내\s*항만)")
FREIGHT_TITLE = re.compile(r"^(\d{4})년\s*(\d{1,2})월\s*수출입\s*운송비용")
PORTS = {"부산항": "Busan", "인천항": "Incheon", "광양항": "Gwangyang"}
ROUTES = {"미국서부": ("미국 서부", "US West Coast"), "미국동부": ("미국 동부", "US East Coast"),
          "유럽연합": ("유럽연합", "European Union"), "중동": ("중동", "Middle East"),
          "중국": ("중국", "China"), "일본": ("일본", "Japan"), "베트남": ("베트남", "Vietnam")}
MAX_BYTES = 8 * 1024 * 1024
MAX_ECOS_BYTES = 2 * 1024 * 1024
ECOS = "https://ecos.bok.or.kr/api/StatisticSearch"
INDUSTRY_CYCLE = {
    "semiconductors": {
        "code": "I11ACQ",
        "industry_ko": "전자부품, 컴퓨터, 영상 음향 및 통신장비 제조업",
        "industry_en": "Electronics, computers, video, audio and communications equipment manufacturing",
        "mapping_ko": "반도체를 포함하지만 컴퓨터·영상·통신장비도 포함하는 넓은 대리지표입니다.",
        "mapping_en": "Broad proxy that includes semiconductors as well as computers, video and communications equipment.",
    },
    "passenger_cars": {
        "code": "I11ACU",
        "industry_ko": "자동차 및 트레일러 제조업",
        "industry_en": "Motor vehicles and trailers manufacturing",
        "mapping_ko": "승용차 외 자동차·트레일러를 포함하는 산업 분류입니다.",
        "mapping_en": "Industry classification includes vehicles and trailers beyond passenger cars.",
    },
    "ships": {
        "code": "I11ACV",
        "industry_ko": "기타 운송장비 제조업",
        "industry_en": "Other transportation equipment manufacturing",
        "mapping_ko": "선박 외 운송장비도 포함합니다. 현재 조회 범위에는 재고지수 자료가 없습니다.",
        "mapping_en": "Includes transportation equipment beyond ships. No inventory index data is available in the queried period.",
    },
}


class SourceError(ValueError):
    pass


class RetryLater(SourceError):
    def __init__(self, status: int, retry_after: str | None):
        super().__init__(f"HTTP {status}")
        self.retry_after = retry_after


def _ecos_json(session: requests.Session, key: str, path: str) -> dict:
    url = f"{ECOS}/{key}/json/kr/1/2000/{path}"
    try:
        with session.get(url, timeout=(5, 15), stream=True) as response:
            if response.status_code != 200:
                raise SourceError(f"ECOS request failed (HTTP {response.status_code})")
            body = bytearray()
            for chunk in response.iter_content(64 * 1024):
                body.extend(chunk)
                if len(body) > MAX_ECOS_BYTES:
                    raise SourceError("ECOS response exceeds size limit")
    except requests.RequestException as error:
        raise SourceError(f"ECOS request failed ({type(error).__name__})") from None
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SourceError("ECOS returned invalid JSON") from None
    if not isinstance(payload, dict):
        raise SourceError("ECOS returned an invalid response")
    return payload


def _industry_cycle_series(rows: list[dict], code: str, metadata: dict, start: str, end: str) -> dict:
    values: dict[str, dict[str, float]] = {}
    for row in rows:
        month, industry_code, measure = row.get("TIME"), row.get("ITEM_CODE1"), row.get("ITEM_CODE2")
        if (not isinstance(month, str) or not re.fullmatch(r"\d{6}", month)
                or not start <= month <= end or industry_code != code or measure not in {"1", "2", "3", "4", "5", "6"}
                or row.get("ITEM_NAME1") != metadata["industry_ko"]):
            raise SourceError(f"Unexpected ECOS industry series for {code}")
        raw_value = row.get("DATA_VALUE")
        if raw_value in (None, ""):
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            raise SourceError(f"Invalid ECOS index value for {code}") from None
        if not math.isfinite(value) or value < 0:
            raise SourceError(f"Invalid ECOS index value for {code}")
        period = values.setdefault(month, {})
        if measure in period:
            raise SourceError(f"Duplicate ECOS index value for {code}/{month}")
        period[measure] = value
    production = {month: measures["1"] for month, measures in values.items() if "1" in measures}
    inventory = {month: measures["5"] for month, measures in values.items() if "5" in measures}
    points = []
    for month in sorted(production):
        prior = f"{int(month[:4]) - 1}{month[4:]}"
        if prior not in production or production[prior] <= 0:
            continue
        inventory_yoy = None
        if month in inventory and prior in inventory and inventory[prior] > 0:
            inventory_yoy = round((inventory[month] / inventory[prior] - 1) * 100, 1)
        points.append({"month": f"{month[:4]}-{month[4:]}",
                       "production_yoy_pct": round((production[month] / production[prior] - 1) * 100, 1),
                       "inventory_yoy_pct": inventory_yoy})
    if not production or len(points) < 12:
        raise SourceError(f"ECOS industry series is incomplete for {code}")
    return {**metadata, "rows": points[-24:]}


def industry_cycle(session: requests.Session, today: date) -> dict:
    key = os.environ.get("ECOS_KEY")
    if not key:
        raise SourceError("ECOS_KEY is not configured")
    # 2년 전부터 받으면 해마다 1월엔 작년과 견줄 달이 11개뿐이라 아래에서 멈춘다(2027-01-01에 겪음). 3년 전부터면 1월에도 23개월이 나온다
    start, end = f"{today.year - 3}01", today.strftime("%Y%m")
    series = {}
    for name, metadata in INDUSTRY_CYCLE.items():
        payload = _ecos_json(session, key, f"901Y032/M/{start}/{end}/{metadata['code']}")
        root = payload.get("StatisticSearch") or {}
        rows = root.get("row") or []
        if not rows:
            result = payload.get("RESULT") or {}
            raise SourceError(f"ECOS series unavailable ({result.get('CODE', 'empty response')})")
        series[name] = _industry_cycle_series(rows, metadata["code"], metadata, start, end)
    through = max(row["month"] for item in series.values() for row in item["rows"])
    return {"through": through, "source": "Bank of Korea ECOS / National Data Office",
            "source_url": "https://ecos.bok.or.kr/", "series": series}


def listed_companies(session: requests.Session, today: date) -> dict:
    """Fetch both boards in bulk without querying individual stock pages."""
    page_size = 100
    rows = {}
    through = ""
    for market, exchange in (("KOSPI", "KS"), ("KOSDAQ", "KQ")):
        page, first_total = 1, None
        url = f"{S.NAVER_M}/api/stocks/marketValue/{market}"
        while True:
            data = json.loads(get(session, url, {"page": page, "pageSize": page_size}))
            total, stocks = data["totalCount"], data["stocks"]
            if (data["page"] != page or data["pageSize"] != page_size or not 1 <= total <= 10000
                    or len(stocks) != min(page_size, total - (page - 1) * page_size)
                    or (first_total is not None and total != first_total)):
                raise SourceError(f"Incomplete listing page: {market} {page}")
            first_total = total
            for stock in stocks:
                if stock.get("stockEndType") != "stock":
                    continue
                code, name = stock["itemCode"], stock["stockName"]
                if (not re.fullmatch(r"[0-9][0-9A-Z]{5}", code) or not name or code in rows
                        or stock["stockExchangeType"]["code"] != exchange):
                    raise SourceError(f"Inconsistent stock listing: {market} {page}")
                traded = (stock.get("localTradedAt") or "")[:10]
                if traded and date.fromisoformat(traded) <= today:
                    through = max(through, traded)
                cap = S.num(stock.get("marketValue"))
                rows[code] = {"code": code, "name": name, "market": market,
                              "cap": int(cap) if cap and math.isfinite(cap) and cap > 0 else None}
            if page * page_size >= total:
                break
            page += 1
    if not through or {r["market"] for r in rows.values()} != {"KOSPI", "KOSDAQ"}:
        raise SourceError("Incomplete KOSPI/KOSDAQ stock directory")
    return {"through": through, "source": "Naver Finance",
            "rows": sorted(rows.values(), key=lambda r: (-(r["cap"] or 0), r["code"]))}


RANKING = "https://stock.naver.com/api/domestic/market/stock/ranking"
DART_CORPS = "https://opendart.fss.or.kr/api/corpCode.xml"
FLOW_WORKERS = 4
MAX_FLOW_FAILURES = 100


def _finite(value) -> float | None:
    number = S.num(value)
    return number if number is not None and math.isfinite(number) else None


def stock_metrics(session: requests.Session) -> dict[str, dict]:
    """P/E, P/B, ROE, dividend yield and foreign ownership for every listed stock (Naver ranking, 100 a page)."""
    out, index, total = {}, 0, None
    while True:
        data = json.loads(get(session, RANKING, {"exchangeType": "krx", "index": index, "size": 100,
                                                  "listingType": "marketCapDesc"}))
        items, count = data.get("items"), int(_finite(data.get("totalCount")) or 0)
        if not isinstance(items, list) or not 1 <= count <= 10000 or (total is not None and count != total):
            raise SourceError(f"Incomplete ranking page {index}")
        total = count
        for item in items:
            code = item.get("itemCode")
            if isinstance(code, str) and re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
                out[code] = {"per": _finite(item.get("per")), "pbr": _finite(item.get("pbr")), "roe": _finite(item.get("roe")),
                             "div": _finite(item.get("dividendRate")), "hold": _finite(item.get("foreignHoldRatio"))}
        index += 1
        if not data.get("hasNext"):
            break
        if index * 100 > total + 100:
            raise SourceError("Ranking pages do not end")
    if len(out) < total * 0.95:
        raise SourceError("Incomplete stock metrics")
    return out


def english_names(session: requests.Session, rows: list[dict]) -> dict[str, str]:
    """Official English names from DART's company list; preferred shares take the common share's name + Pref."""
    key = os.environ.get("DART_KEY")
    if not key:
        return {}
    response = session.get(DART_CORPS, params={"crtfc_key": key}, timeout=(5, 30))
    response.raise_for_status()
    archive = ZipFile(io.BytesIO(response.content))
    text = archive.read(archive.namelist()[0]).decode("utf-8")
    official = {}
    for block in re.finditer(r"<list>(.*?)</list>", text, re.S):
        body = block.group(1)
        code = re.search(r"<stock_code>\s*([0-9][0-9A-Z]{5})\s*</stock_code>", body)
        eng = re.search(r"<corp_eng_name>(.*?)</corp_eng_name>", body, re.S)
        if code and eng and (name := N.official_name(html_unescape(eng.group(1)))):
            official[code.group(1)] = name
    out = {}
    for row in rows:
        common = row["code"][:5] + "0"
        name = official.get(row["code"]) or N.pref_name(row["name"], row["code"], official.get(common))
        if name:
            out[row["code"]] = name
    return out


def foreign_flows(codes: list[str]) -> dict[str, dict]:
    """Per stock: 5-session foreign net buying (KRW 100m) and 20-session ownership change (Naver investor trend)."""
    failures = 0

    def one(code):
        nonlocal failures
        if failures > MAX_FLOW_FAILURES:
            return code, None
        try:
            row = F.stock_row({"code": code, "name": ""}, F._trend(code))
        except Exception:
            failures += 1
            return code, None
        return code, row and {"net5": row["net5"], "hold_chg20": row["hold_chg20"], "flow_date": row["date"]}
    with ThreadPoolExecutor(max_workers=FLOW_WORKERS) as pool:
        found = {code: row for code, row in pool.map(one, codes) if row}
    if failures:
        log.warning("Foreign flows unavailable for %d stocks", failures)
    return found


def enrich_companies(session: requests.Session, data: dict) -> dict:
    """Add valuation, foreign ownership/flows and English names to the directory. Metrics must load; names and flows
    are best-effort (a missing DART key or a slow trend page leaves those fields empty)."""
    metrics = stock_metrics(session)
    try:
        names = english_names(session, data["rows"])
    except Exception as error:  # the request URL carries the DART key: log the type only
        log.warning("DART English names unavailable: %s", type(error).__name__)
        names = {}
    flows = foreign_flows([row["code"] for row in data["rows"]])
    rows = []
    for row in data["rows"]:
        code = row["code"]
        rows.append({**row, **metrics.get(code, {}), **flows.get(code, {}),
                     "name_en": N.SEED.get(row["name"]) or names.get(code)})
    return {**data, "rows": rows, "metrics": len(metrics), "flows": len(flows)}


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def get(session: requests.Session, url: str, params: dict) -> bytes:
    for attempt in range(3):
        try:
            with session.get(url, params=params, timeout=(5, 15), stream=True) as response:
                retry_after = response.headers.get("Retry-After")
                if response.status_code == 429 or (response.status_code == 503 and retry_after):
                    raise RetryLater(response.status_code, retry_after)
                if response.status_code not in (500, 502, 503, 504) or attempt == 2:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_content(64 * 1024):
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            raise SourceError("Response exceeds size limit")
                    return bytes(body)
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)
    raise AssertionError("HTTP retry loop exhausted without a response")


def _comtrade_rows(payload: dict, *, limit: int | None = None) -> list[dict]:
    rows = payload.get("data")
    if (payload.get("error") != "" or not isinstance(rows, list)
            or payload.get("count") != len(rows) or (limit is not None and len(rows) >= limit)):
        raise SourceError("Incomplete Comtrade response")
    return rows


def _trade_flows(payload: dict, product: str, year: int) -> dict:
    flows: dict[str, dict] = {"X": {}, "M": {}}
    for row in _comtrade_rows(payload, limit=PREVIEW_LIMIT):
        code, flow = row["partnerCode"], row["flowCode"]
        if (row["freqCode"], row["refYear"], row["reporterCode"], row["cmdCode"],
                row["partner2Code"], row["customsCode"], row["motCode"]) != ("A", year, 410, product, 0, "C00", 0):
            raise SourceError(f"Unexpected Comtrade series for HS {product} ({year})")
        key = str(code)
        if type(code) is not int or code < 0 or flow not in flows or key in flows[flow]:
            raise SourceError(f"Duplicate or invalid Comtrade partner for HS {product} ({year})")
        usd, kg = row["primaryValue"], row["netWgt"]
        if type(usd) not in (int, float) or not math.isfinite(usd) or usd < 0:
            raise SourceError(f"Invalid Comtrade value for HS {product} ({year})")
        if kg is not None and (type(kg) not in (int, float) or not math.isfinite(kg) or kg < 0):
            raise SourceError(f"Invalid Comtrade net weight for HS {product} ({year})")
        estimated = row["isNetWgtEstimated"]
        if kg and type(estimated) is not bool:
            raise SourceError(f"Unknown Comtrade weight flag for HS {product} ({year})")
        flows[flow][key] = {"usd": usd, "kg": kg or None, "estimated": bool(kg and estimated), "name": row["partnerDesc"]}
    for flow, partners in flows.items():
        world = partners.get("0", {}).get("usd", 0)
        amounts = [row["usd"] for code, row in partners.items() if code != "0"]
        if not world or sum(v > 0 for v in amounts) < 6 or not math.isclose(math.fsum(amounts), world, rel_tol=0, abs_tol=1):
            raise SourceError(f"Comtrade partners do not reconcile with world total for HS {product}/{flow} ({year})")
    return flows


def _concentration(partners: dict, year: int) -> dict:
    world = partners["0"]["usd"]
    top = sorted(((code, row) for code, row in partners.items() if code != "0" and row["usd"] > 0),
                 key=lambda item: (-item[1]["usd"], int(item[0])))
    if world <= 0 or len(top) < 3:
        raise SourceError(f"Insufficient Comtrade partners for concentration ({year})")
    return {"year": year, "top1_code": top[0][0],
            "top1_share_pct": round(top[0][1]["usd"] / world * 100, 1),
            "top3_share_pct": round(math.fsum(row["usd"] for _, row in top[:3]) / world * 100, 1)}


def trade(session: requests.Session, today: date, current: dict, *, staging: Path) -> dict:
    known = current["year"]
    years = ",".join(map(str, range(known - 1, max(known, today.year - 1) + 1)))
    payload = json.loads(get(session, f"{COMTRADE}/getDA/C/A/HS", {"period": years, "reporterCode": 410}))
    releases = {row["period"]: (row["datasetChecksum"], row["lastReleased"])
                for row in _comtrade_rows(payload)
                if row.get("isOriginalClassification") is True and
                (row["reporterCode"], row["freqCode"], row["classificationSearchCode"]) == (410, "A", "HS")}
    year = max(releases, default=0)
    if not known <= year <= max(known, today.year - 1) or year - 1 not in releases:
        raise SourceError("Comtrade availability omitted a required annual release")
    revision = {str(y): list(releases[y]) for y in (year - 1, year)}
    has_concentration = all(
        len(product.get("flows", {}).get(flow, {}).get("concentration", [])) == 2
        for product in current.get("products", {}).values() for flow in ("X", "M"))
    if revision == current.get("revision") and has_concentration:
        return current
    try:
        progress = json.loads(staging.read_text(encoding="utf-8"))
    except FileNotFoundError:
        progress = {}
    except ValueError:
        log.warning("Discarding unreadable Comtrade staging file")
        progress = {}
    staged = progress.get("series", {}) if isinstance(progress, dict) and progress.get("revision") == revision else {}
    if not isinstance(staged, dict):
        log.warning("Discarding invalid Comtrade staging file")
        staged = {}
    countries, products = dict(current["countries"]), {}
    for product, info in current["products"].items():
        years_data = []
        for y in (year - 1, year):
            key = f"{product}-{y}"
            if key in staged:
                try:
                    years_data.append(_trade_flows(staged[key], product, y))
                    continue
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    log.warning("Discarding invalid staged Comtrade series %s: %s", key, error)
                    del staged[key]
            time.sleep(2)  # The unauthenticated preview throttles bursts.
            params = {"period": y, "reporterCode": 410, "cmdCode": product, "flowCode": "X,M",
                      "partner2Code": 0, "customsCode": "C00", "motCode": 0,
                      "maxRecords": PREVIEW_LIMIT, "includeDesc": "true"}
            payload = json.loads(get(session, f"{COMTRADE}/preview/C/A/HS", params))
            years_data.append(_trade_flows(payload, product, y))
            staged[key] = payload
            save_json(staging, {"revision": revision, "series": staged})
        prev, latest = years_data
        flows = {}
        for flow, rows in latest.items():
            top = sorted((c for c in rows if c != "0" and rows[c]["usd"] > 0), key=lambda c: (-rows[c]["usd"], int(c)))[:6]

            def metrics(row: dict) -> dict:
                return {k: row[k] for k in ("usd", "kg", "estimated")}

            def entry(code: str) -> dict:
                prior = prev[flow].get(code)
                return {"code": code, **metrics(rows[code]), "previous": metrics(prior) if prior is not None else None}

            for code in top:
                if code not in countries:
                    label = rows[code]["name"]
                    if not isinstance(label, str) or not label.strip():
                        raise SourceError(f"No Comtrade label for partner {code}")
                    countries[code] = {"ko": label, "en": label, "at": None}
            concentration = [_concentration(prev[flow], y - 1), _concentration(rows, y)]
            for source_rows, summary in ((prev[flow], concentration[0]), (rows, concentration[1])):
                code = summary["top1_code"]
                if code not in countries:
                    label = source_rows[code]["name"]
                    if not isinstance(label, str) or not label.strip():
                        raise SourceError(f"No Comtrade label for leading partner {code}")
                    countries[code] = {"ko": label, "en": label, "at": None}
            flows[flow] = {"world": entry("0"), "partners": [entry(code) for code in top],
                           "concentration": concentration}
        products[product] = {**info, "flows": flows}
    return {**current, "year": year, "previous_year": year - 1, "revision": revision,
            "countries": countries, "products": products}


def _compact(raw: str) -> str:
    return "".join(X._text(raw).split())


def freight_rows(raw: str, month: str) -> list[dict]:
    year, mo = map(int, month.split("-"))
    text = _compact(raw)
    if f"{year}년{mo}월수출입운송비용" not in text or "2TEU=40피트" not in text:
        raise SourceError("Customs release period or container unit is missing")
    start = re.search(r"〔(?:\s|<[^>]+>)*해상(?:\s|<[^>]+>)*수출(?:\s|<[^>]+>)*〕", raw)
    end = re.search(r"〔(?:\s|<[^>]+>)*해상(?:\s|<[^>]+>)*수입(?:\s|<[^>]+>)*〕", raw)
    if not start or not end or end.start() <= start.end():
        raise SourceError("Cannot locate the Customs sea export table")
    found = {}
    for table in re.findall(r"<table\b[^>]*>(.*?)</table>", raw[start.end():end.start()], re.S | re.I):
        rows = [[_compact(cell) for cell in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
                for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.S | re.I)]
        if not rows or rows[0][:3] != ["구분", "평균운송비용", "증감률(전월대비)"]:
            continue
        for row in rows[1:]:
            if len(row) != len(rows[0]) or row[0] not in ROUTES or row[0] in found:
                raise SourceError("Unexpected Customs sea export route")
            cost = re.fullmatch(r"([\d,]+)천원", row[1])
            mom = re.fullmatch(r"([+\-−]?\d+(?:\.\d+)?)%", row[2])
            if not cost or not mom or int(cost[1].replace(",", "")) <= 0:
                raise SourceError(f"Invalid Customs cost or change for {row[0]}")
            ko, en = ROUTES[row[0]]
            found[row[0]] = {"ko": ko, "en": en, "krw": int(cost[1].replace(",", "")) * 1000,
                             "mom": float(mom[1].replace("−", "-"))}
    if found.keys() != ROUTES.keys():
        raise SourceError("Customs sea export table is incomplete")
    return [found[route] for route in ROUTES]


def freight(session: requests.Session, today: date, current: dict) -> dict:
    raw = get(session, X.LIST, {**X.BOARD, "searchType": "sj", "searchValue": "수출입 운송비용"}).decode("utf-8")
    items = []
    for id_, key, title in X._ITEM.findall(raw):
        if m := FREIGHT_TITLE.match(title):
            period = date(int(m[1]), int(m[2]), 1)
            if period < today.replace(day=1):
                items.append((period.isoformat()[:7], int(id_), key))
    month, id_, key = max(items, default=("", 0, ""))
    if month < current["month"]:
        raise SourceError("Customs board omitted the current freight release")
    params = {**X.BOARD, "nttSn": id_, "nttSnUrl": key}
    raw = get(session, X.INFO, params).decode("utf-8")
    return {"month": month, "source": f"{X.INFO}?{urlencode(params)}", "rows": freight_rows(raw, month)}


def _national_ports(content: bytes, year: int, column: str) -> dict:
    labels = {"총물동량": "total", "수출입": "trade", "환적": "transshipment", "연안": "coastal"}
    headers = {f"{year}년", *(f"{quote}{year % 100:02d}년" for quote in ("'", "‘", "’"))}
    matches = []
    with ZipFile(io.BytesIO(content)) as archive:
        for info in archive.infolist():
            if not re.fullmatch(r"Contents/section\d+\.xml", info.filename):
                continue
            if info.file_size > MAX_BYTES:
                raise SourceError("Port attachment XML exceeds size limit")
            for table in ET.fromstring(archive.read(info)).findall(".//{*}tbl"):
                rows = [["".join("".join(cell.itertext()).split()) for cell in row.findall("{*}tc")]
                        for row in table.findall("{*}tr")]
                if (len(rows) < 2 or not rows[0] or rows[0][-1] not in headers
                        or not rows[1] or rows[1][-1] != column):
                    continue
                width = len(rows[0]) + len(rows[1]) - 1
                values = {}
                for row in rows[2:]:
                    cells = [c for c in row if c]
                    if len(cells) > 1 and cells[0] in labels:
                        val = re.fullmatch(r"([\d,]+)(?:\([^()]+\))?", cells[-1])
                        if not val or len(cells) != width or labels[cells[0]] in values:
                            raise SourceError("Invalid national port quantity")
                        values[labels[cells[0]]] = int(val[1].replace(",", ""))
                if values.keys() == set(labels.values()):
                    matches.append(values)
    if len(matches) != 1:
        raise SourceError("Expected one national container throughput table")
    values = matches[0]
    if not values["total"] or abs(values["total"] - sum(values[k] for k in ("trade", "transshipment", "coastal"))) > 2:
        raise SourceError("National container throughput does not reconcile")
    return {k: values[k] for k in ("total", "trade", "transshipment")}


def port_rows(raw: str, content: bytes, year: int, quarter: int | None) -> list[dict]:
    text = _compact(raw)
    period = f"{year}년" + (f"{quarter}분기" if quarter else "")
    if f"컨테이너물동량({period})" not in text or "단위:천TEU" not in text:
        raise SourceError("Port release period or TEU unit is missing")
    rows = [{"ko": "전국 무역항", "en": "All trade ports",
             **_national_ports(content, year, f"{quarter}분기" if quarter else "1~4분기")}]
    section = re.search(r"주요항만별물동량을살펴보면,(.*?)《비컨테이너화물》", text)
    if not section:
        raise SourceError("No container breakdown by port")
    body = re.sub(r"\([^()]*\)", "", section[1])
    names = list(PORTS)
    for i, name in enumerate(names):
        start = body.find(f"{name}은")
        stop = body.find(f"{names[i+1]}은", start + 1) if i + 1 < len(names) else len(body)
        if start < 0 or stop <= start:
            raise SourceError(f"Missing throughput narrative for {name}")
        block = body[start:stop].split("전년동월", 1)[0]
        values = list(re.finditer(r"([\d,]+(?:\.\d+)?)만TEU", block))
        if (len(values) < 3 or "수출입" not in block[values[0].end():values[1].start()]
                or "환적" not in block[values[1].end():values[2].start()]):
            raise SourceError(f"Incomplete throughput breakdown for {name}")
        total, trade_, transshipment = [round(float(m[1].replace(",", "")) * 10, 3) for m in values[:3]]
        if not 0 <= trade_ <= total or not 0 <= transshipment <= total or abs(total - trade_ - transshipment) > 15:
            raise SourceError(f"Rounded throughput does not reconcile for {name}")
        rows.append({"ko": name, "en": PORTS[name], "total": total, "trade": trade_,
                     "transshipment": transshipment, "rounded": True})
    return rows


def ports(session: requests.Session, today: date, current: dict) -> dict:
    board = {**MOF_BOARD, "searchSelect": "title", "searchValue": "물동량"}
    raw = get(session, f"{MOF}/doc/ko/selectDocList.do", board).decode("utf-8")
    items = []
    for id_, title in MOF_ITEM.findall(raw):
        if "물동량" not in title or not (m := PORT_TITLE.match(title)):
            continue
        year, quarter = int(m[1]), int(m[2] or 0)
        end = date(year, (quarter or 4) * 3, 1)
        if end < today.replace(day=1):
            items.append((end.isoformat()[:7], int(id_), year, quarter))
    through, id_, year, quarter = max(items, default=("", 0, 0, 0))
    if through < current["through"]:
        raise SourceError("Ministry board omitted the current port release")
    params = {"docSeq": id_, **MOF_BOARD}
    url = f"{MOF}/doc/ko/selectDoc.do"
    raw = get(session, url, params).decode("utf-8")
    attach = re.search(rf'fileType=MOF_ARTICLE&amp;fileTypeSeq={id_}&amp;fileNum=(\d+)'
                       r'"[^>]*>[^<]*(?:<span[^>]*>[^<]*</span>)?[^<]*\.hwpx\s*</a>', raw, re.I)
    if not attach:
        raise SourceError("No HWPX attachment for port release")
    content = get(session, f"{MOF}/jfile/readDownloadFile.do",
                  {"fileType": "MOF_ARTICLE", "fileTypeSeq": id_, "fileNum": attach[1]})
    rows = port_rows(raw, content, year, quarter or None)
    period = {"ko": f"{year}년 {quarter}분기" if quarter else f"{year}년 연간",
              "en": f"Q{quarter} {year}" if quarter else f"Full year {year}"}
    return {"through": through, "period": period, "source": f"{url}?{urlencode(params)}", "rows": rows}
