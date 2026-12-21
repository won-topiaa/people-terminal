"""수출 선행지표 — 관세청 '수출입 현황 [잠정치]' 보도자료(매달 11일쯤 1~10일, 21일쯤 1~20일, 1일 지난달).

한국 증시는 수출에 민감하고, 이 숫자는 한 달이 끝나기 전에 나오는 거의 유일한 공식 수치다. API가 없어 관세청 누리집
보도자료 게시판(목록 → 글)에서 요약 문단을 읽는다.
- 숫자(기간·수출·수입·무역수지·전년 대비·조업일수 고려 일평균 수출)는 정규식으로만 뽑는다(같은 글에서 늘 같은 숫자가 나오게).
- 반도체 수출과 영어 한 줄은 AI가 켜져 있을 때만 보탠다(본문에 있는 숫자만).
- 6시간마다(발표가 있는 날 아침엔 1시간마다) 뒤에서 받아 CACHE/exports.json에 최근 RELEASES개를 둔다.
"""
from __future__ import annotations

import html
import io
import json
import logging
import math
import os
import re
import threading
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, Field
import requests

from . import ai
from . import sources as S

log = logging.getLogger("terminal.exports")

PATH = S.CACHE / "exports.json"
LIST = "https://www.customs.go.kr/kcs/na/ntt/selectNttList.do"
INFO = "https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do"
BOARD = {"mi": "2891", "bbsId": "1362"}  # 관세청 > 알림·소식 > 보도자료
EVERY = timedelta(hours=6)
SOON = timedelta(hours=1)   # 발표일(1·11·21일 앞뒤) 오전 9시~오후 6시
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
RELEASES = 6
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024

_ITEM = re.compile(r'data-id="(\d+)"\s+data-url="(\w+)"\s+class="nttInfoBtn"\s+title="([^"]+)"')
_TITLE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(?:(\d{1,2})일\s*~\s*(\d{1,2})월\s*(\d{1,2})일\s*)?수출입\s*현황\s*\[잠정치\]")
_HWPX = re.compile(r'<a\s+href="(/common/nttFileDownload\.do\?fileKey=[A-Za-z0-9_-]+)"[^>]*title="[^"]+\.hwpx\s+다운로드"', re.I)

_DATA: dict = {"at": None, "releases": [], "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def _text(raw: str) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def title_period(title: str) -> dict | None:
    """'2026년 11월 1일 ~ 11월 20일 수출입 현황 [잠정치]' → {kind: '20d', start, end}. 확정치·운송비용 글은 None."""
    m = _TITLE.search(title)
    if not m:
        return None
    y, mo, d0, mo2, d1 = m.groups()
    y, mo = int(y), int(mo)
    if d0:
        start, end = date(y, mo, int(d0)), date(y, int(mo2), int(d1))
        kind = "10d" if end.day <= 10 else "20d"
    else:
        start = date(y, mo, 1)
        end = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1))
        kind = "month"
    return {"kind": kind, "start": start.isoformat(), "end": end.isoformat()}


def _amount(v: str) -> float:
    return float(v.replace(",", ""))


def _signed(v: str, word: str) -> float:
    return -_amount(v) if word in ("감소", "적자") else _amount(v)


def parse(text: str) -> dict:
    """보도자료 요약 문단 → 숫자. 띄어쓰기가 제멋대로라(HTML 칸마다 공백) 공백을 다 지우고 찾는다."""
    t = re.sub(r"\s+", "", text)
    out: dict = {}
    m = re.search(r"수출은([\d,.]+)억달러로전년동기대비([\d.]+)%(증가|감소)", t)
    if m:
        out["exports"], out["exports_yoy"] = _amount(m.group(1)), _signed(m.group(2), m.group(3))
    m = re.search(r"수입은([\d,.]+)억달러로([\d.]+)%(증가|감소)", t)
    if m:
        out["imports"], out["imports_yoy"] = _amount(m.group(1)), _signed(m.group(2), m.group(3))
    m = re.search(r"무역수지는([\d,.]+)억달러(흑자|적자)", t)
    if m:
        out["balance"] = _signed(m.group(1), m.group(2))
    m = re.search(r"일평균수출액\[\(’?\d{2}\.\d{1,2}\.?\)([\d.]+),\(’?\d{2}\.\d{1,2}\.?\)([\d.]+)억달러\]([\d.]+)%(증가|감소)", t)
    if m:
        out["daily_avg"], out["daily_avg_yoy"] = _amount(m.group(2)), _signed(m.group(3), m.group(4))
    m = re.search(r"조업일수\[\(’?\d{2}\)([\d.]+)일,\(’?\d{2}\)([\d.]+)일\]", t)
    if m:
        out["workdays"], out["workdays_prev"] = _amount(m.group(2)), _amount(m.group(1))
    return out


class ExportNotes(BaseModel):
    semis: float | None = Field(None, description="본문에 반도체 수출액(억 달러)이 있으면 그 숫자, 없으면 null")
    semis_yoy: float | None = Field(None, description="본문에 반도체 수출의 전년 대비 증감률(%)이 있으면(감소는 음수), 없으면 null")
    summary_ko: str = Field("", description="이번 발표 핵심 한 문장(합니다체, 50자 이내). 본문 숫자만")
    summary_en: str = Field("", description="Same point in one plain English sentence (USD amounts as $…bn; 1억 달러 = $0.1bn). No Korean")


def _notes(text: str) -> dict:
    out = ai.structured("아래는 관세청 수출입 현황(잠정치) 보도자료 본문입니다. 스키마대로 답하세요. 본문에 없는 숫자는 쓰지 않습니다.\n\n"
                        + text[:3500], ExportNotes)
    if not out:
        return {}
    en = out.summary_en.strip()
    return {"semis": out.semis, "semis_yoy": out.semis_yoy, "summary_ko": out.summary_ko.strip() or None,
            "summary_en": en if en and not re.search(r"[가-힣]", en) else None}


def _list(pages: int = 3) -> list[dict]:
    """보도자료 목록 앞 몇 쪽에서 잠정치 글(한 달에 셋: 1~10일·1~20일·한 달)."""
    out = []
    for page in range(1, pages + 1):
        r = S._S.get(LIST, params={**BOARD, "currPage": page}, timeout=20)
        r.raise_for_status()
        for sn, key, title in _ITEM.findall(r.text):
            p = title_period(html.unescape(title))
            if p and all(x["id"] != sn for x in out):
                out.append({"id": sn, "key": key, "title": html.unescape(title), **p})
        if len(out) >= RELEASES:
            break
    return out


def _article(item: dict) -> tuple[str, str | None]:
    r = S._S.post(INFO, data={**BOARD, "nttSn": item["id"], "nttSnUrl": item["key"]}, timeout=20)
    r.raise_for_status()
    match = _HWPX.search(r.text)
    t = _text(r.text)
    i, j = t.find("요 약"), t.find("첨부파일")
    return t[i if i >= 0 else 0: j if j > i else None], match.group(1) if match else None


def _body(item: dict) -> str:
    return _article(item)[0]


def _industry_rows(blob: bytes, workdays: float | None, workdays_prev: float | None) -> list[dict]:
    if not blob or len(blob) > MAX_ATTACHMENT_BYTES:
        raise ValueError("Invalid customs attachment size")
    try:
        with ZipFile(io.BytesIO(blob)) as archive:
            sections = [name for name in archive.namelist()
                        if re.fullmatch(r"Contents/section\d+\.xml", name)]
            if not sections or sum(archive.getinfo(name).file_size for name in sections) > MAX_ATTACHMENT_BYTES:
                raise ValueError("Invalid customs HWPX sections")
            roots = [ET.fromstring(archive.read(name)) for name in sections]
    except BadZipFile as error:
        raise ValueError("Invalid customs HWPX attachment") from error

    def cell_text(cell: ET.Element) -> str:
        return re.sub(r"\s+", " ", "".join(node.text or "" for node in cell.iter() if node.tag.endswith("}t"))).strip()

    rows = []
    for root in roots:
        for table in (node for node in root.iter() if node.tag.endswith("}tbl")):
            table_rows = []
            for row in (node for node in table.iter() if node.tag.endswith("}tr")):
                cells = [cell_text(cell) for cell in row if cell.tag.endswith("}tc")]
                if cells:
                    table_rows.append(cells)
            header = next((i for i, cells in enumerate(table_rows)
                           if len(cells) >= 6 and cells[:3] == ["주요품목", "금액", "증감률"]), None)
            if header is None:
                continue
            for cells in table_rows[header + 1:]:
                if len(cells) < 3 or not cells[0] or not re.fullmatch(r"[\d,]+(?:\.\d+)?", cells[1]):
                    continue
                try:
                    amount = _amount(cells[1])
                    rate_text = cells[2].replace("%", "").replace(",", "").strip()
                    rate = float(rate_text.replace("△", "-").replace("▲", "-").replace("−", "-"))
                except ValueError:
                    continue
                if not math.isfinite(amount) or not math.isfinite(rate):
                    continue
                adjusted = None
                if workdays and workdays_prev and workdays > 0 and workdays_prev > 0 and rate >= -100:
                    adjusted = round(((1 + rate / 100) * workdays_prev / workdays - 1) * 100, 1)
                rows.append({"name": cells[0], "exports_usd_m": amount, "yoy_pct": rate,
                             "daily_avg_yoy": adjusted})
            if rows:
                return rows
    raise ValueError("Customs attachment has no product export table")


def _industry_attachment(path: str | None, workdays: float | None, workdays_prev: float | None) -> list[dict]:
    if not path:
        raise ValueError("Customs release has no HWPX attachment")
    with S._S.get(f"https://www.customs.go.kr{path}", timeout=30, stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            response.raise_for_status()
            raise ValueError("Customs attachment download failed")
        blob = bytearray()
        for chunk in response.iter_content(64 * 1024):
            blob.extend(chunk)
            if len(blob) > MAX_ATTACHMENT_BYTES:
                raise ValueError("Customs attachment exceeds size limit")
    return _industry_rows(bytes(blob), workdays, workdays_prev)


def refresh(now: datetime) -> dict:
    known = {x["id"]: x for x in _DATA.get("releases") or []}
    rel, errs = [], []
    for it in _list():
        old = known.get(it["id"])
        has_expected_details = it["kind"] == "month" or bool(old and old.get("industries"))
        if (old and old.get("exports") is not None and has_expected_details
                and (old.get("by") == "ai" or not ai.enabled())):
            rel.append(old)
            continue
        try:
            text, attachment = _article(it)
            row = {**it, **parse(text), "by": "rules",
                   "url": f"{INFO}?mi={BOARD['mi']}&bbsId={BOARD['bbsId']}&nttSn={it['id']}"}
            row["industries"], row["industry_error"] = None, False
            if it["kind"] in ("10d", "20d"):
                try:
                    row["industries"] = _industry_attachment(attachment, row.get("workdays"), row.get("workdays_prev"))
                except (OSError, ValueError, BadZipFile, ET.ParseError, requests.RequestException) as e:
                    errs.append(f"품목별 수출 {type(e).__name__}")
                    row["industries"] = old.get("industries") if old else None
                    row["industry_error"] = True
            if ai.enabled():
                try:
                    row.update(_notes(text), by="ai")
                except Exception as e:
                    errs.append(f"AI {type(e).__name__}")
            rel.append(row)
        except Exception as e:
            errs.append(f"{it['title'][:20]} {type(e).__name__}")
            if old:
                rel.append(old)
    rel = sorted(rel, key=lambda x: (x["end"], x["kind"] != "month"), reverse=True)[:RELEASES]
    if not rel and known:
        rel = list(known.values())
    return {"at": now.isoformat(timespec="seconds"), "releases": rel,
            "errors": [f"수출 잠정치: {', '.join(errs[:2])}"] if errs else []}


def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("releases"), list):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def _save(obj) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


def _release_day(now: datetime) -> bool:
    """1·11·21일 앞뒤(주말이면 다음 평일에 나온다) 업무 시간 — 더 자주 본다."""
    return now.day in (1, 2, 3, 11, 12, 13, 21, 22, 23, 24) and 9 <= now.hour < 18


def stale(now: datetime) -> bool:
    normal = SOON if _release_day(now) else EVERY
    if _tried and now - _tried < _RETRY.gap(normal):
        return False
    if any(row.get("kind") in ("10d", "20d")
           and not {"industries", "industry_error"}.issubset(row)
           for row in _DATA.get("releases") or []):
        return True
    try:
        interval = _RETRY.wait(normal, bool(_DATA.get("errors")))
        return now - datetime.fromisoformat(_DATA["at"]) >= interval
    except (TypeError, KeyError, ValueError):
        return True


def refresh_soon(now: datetime) -> None:
    global _running, _tried
    with _lock:
        if _running or not stale(now):
            return
        _running, _tried = True, now

    def run():
        global _DATA, _running
        try:
            data = refresh(now)
            with _lock:
                _DATA = data
            _RETRY.record(bool(data.get("errors")))
            _save(data)
            r = data["releases"][0] if data["releases"] else {}
            log.info("수출 잠정치 %d건(최근 %s %s억 달러 %s%%) %s", len(data["releases"]), r.get("end"), r.get("exports"),
                     r.get("exports_yoy"), data["errors"] or "")
        except Exception as e:
            log.warning("수출 잠정치 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="exports", daemon=True).start()


def latest() -> dict | None:
    rel = [x for x in _DATA.get("releases") or [] if x.get("exports") is not None]
    if not rel:
        return None
    keep = ("kind", "start", "end", "title", "exports", "exports_yoy", "imports", "imports_yoy", "balance", "daily_avg",
            "daily_avg_yoy", "workdays", "semis", "semis_yoy", "summary_ko", "summary_en", "by", "url")
    return {"at": _DATA.get("at"), "releases": [{k: x.get(k) for k in keep} for x in rel]}


def industry_releases() -> dict | None:
    rel = [x for x in _DATA.get("releases") or []
           if x.get("kind") in ("10d", "20d") and x.get("exports") is not None]
    if not rel:
        return None
    keep = ("kind", "start", "end", "title", "workdays", "workdays_prev", "industries", "url")
    return {"at": _DATA.get("at"), "releases": [
        {**{k: x.get(k) for k in keep},
         "industry_error": bool(x.get("industry_error")) or not bool(x.get("industries"))}
        for x in rel]}


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "count": len(_DATA.get("releases") or []), "errors": errors()}
