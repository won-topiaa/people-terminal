"""Collectors for the public trade and logistics releases used by Korea Research."""

import io
import json
import logging
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZipFile

import requests

from . import exports as X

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


class SourceError(ValueError):
    pass


class RetryLater(SourceError):
    def __init__(self, status: int, retry_after: str | None):
        super().__init__(f"HTTP {status}")
        self.retry_after = retry_after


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
    if revision == current.get("revision"):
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
            flows[flow] = {"world": entry("0"), "partners": [entry(code) for code in top]}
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
