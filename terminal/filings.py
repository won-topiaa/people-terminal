"""주요 공시(DART) — 코스피 시가총액 상위 회사의 큰 공시를 한국어·영어 한 줄로.

- 20분마다 뒤에서: OpenDART list.json(corp_cls=Y, 코스피)에서 시가총액 상위 TOP개 회사의 공시 중 KINDS에 드는 것만.
  처음엔 최근 DAYS일, 그 뒤엔 어제·오늘만 다시 본다(늦게 올라온 공시·정정 공시).
- 새 공시만 본문(document.xml)을 받아 AI에 한 번에 묻는다(본문에 있는 숫자·사실만). 결과는 CACHE/filings.json
  (접수 번호 → 요약)에 KEEP일 둔다. 같은 공시는 다시 묻지 않는다.
- AI가 꺼졌거나 실패하면 요약 없이 공시 제목과 종류 이름표만(영어 화면은 회사 영어 이름 · 종류).
- 오류 문구엔 예외 이름만 남긴다(DART 주소엔 키가 들어 있다).
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta
from typing import List

from pydantic import BaseModel, Field

from . import ai
from . import earnings as EARN
from . import names as N
from . import sources as S

log = logging.getLogger("terminal.filings")

PATH = S.CACHE / "filings.json"
TOP = 50
DAYS = 7               # 화면에 싣는 기간
KEEP = 14              # 파일에 두는 기간
EVERY = timedelta(minutes=20)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
SHOW = 30              # 화면에 싣는 개수
BODY = 2500            # AI에 보내는 본문 글자 수
ASK = 12               # 한 번에 묻는 공시 수
# 주주환원 공시(자사주·배당·밸류업)는 밸류업 판에 '최근 주주환원'으로 쓰려고 더 오래 둔다. 처음 한 번 BACKFILL일을 거슬러 받는다
RETURN_KINDS = {"buyback", "dividend", "valueup"}
KEEP_RETURN = 120
BACKFILL = 90

# (종류, 공시 이름 정규식, 한국어 이름표, 영어 이름표). 위에서부터 먼저 맞는 것
KINDS = [
    ("earnings", r"잠정\)?실적|영업실적", "실적", "Earnings"),
    # 자사주는 결정·계약·결과를 나눠 적는다(결정 공시만으로 매입·소각이 끝났다고 읽히지 않게)
    ("buyback", r"자기주식취득결과보고서", "자사주 취득 결과", "Buyback completed (result report)"),
    ("buyback", r"주식소각결정", "자사주 소각 결정", "Share cancellation decision"),
    ("buyback", r"자기주식취득신탁계약체결결정", "자사주 신탁계약 결정", "Buyback trust contract decision"),
    ("buyback", r"자기주식취득결정", "자사주 취득 결정", "Buyback decision"),
    ("dividend", r"배당결정", "배당", "Dividend"),
    ("valueup", r"기업가치제고계획", "밸류업", "Value-up plan"),
    ("raise", r"유상증자결정|전환사채권발행결정|신주인수권부사채권발행결정|교환사채권발행결정", "자금 조달", "Capital raise"),
    ("bonus", r"무상증자결정", "무상증자", "Bonus issue"),
    ("ma", r"합병결정|분할결정|분할합병결정|영업양수결정|영업양도결정|타법인주식및출자증권(취득|처분)결정", "인수·합병", "M&A"),
    ("contract", r"단일판매ㆍ공급계약(체결|해지)", "수주·계약", "Contract"),
    ("control", r"최대주주변경", "최대주주 변경", "Change of control"),
    ("capex", r"신규시설투자", "시설 투자", "Capex"),
    ("rumor", r"풍문또는보도에대한해명", "보도 해명", "Clarification"),
]
_KINDS = [(k, re.compile(rx), ko, en) for k, rx, ko, en in KINDS]
_SKIP = re.compile(r"결과보고서|자율공시\)?\s*\(.*?결과")  # 결과 보고는 결정 공시와 겹친다(자사주 취득 결과만 따로 싣는다)
_KEEP_RESULT = re.compile(r"자기주식취득결과보고서")
_BRACKET = re.compile(r"^\s*\[[^\]]*\]\s*")

_DATA: dict = {"at": None, "through": None, "items": {}, "errors": []}
_lock = threading.Lock()
_running = False
_tried: datetime | None = None


def kind_of(report_nm: str) -> tuple[str, str, str] | None:
    name = re.sub(r"\s", "", report_nm)
    if _SKIP.search(name) and not _KEEP_RESULT.search(name):
        return None
    for k, rx, ko, en in _KINDS:
        if rx.search(name):
            return k, ko, en
    return None


def pick(rows: list[dict], codes: dict[str, str]) -> list[dict]:
    """목록 → 상위 회사(종목 코드 → 화면 이름)의 큰 공시. 같은 회사·같은 공시 이름의 정정은 마지막 것만.
    회사 이름은 DART 이름(현대자동차) 대신 화면의 이름(현대차)으로 — 영어 이름 사전과 맞게."""
    best: dict[tuple, dict] = {}
    for it in rows:
        code = (it.get("stock_code") or "").strip()
        if code not in codes:
            continue
        k = kind_of(it.get("report_nm") or "")
        if not k:
            continue
        base = re.sub(r"\s", "", _BRACKET.sub("", it["report_nm"]))
        key = (code, base, it.get("rcept_dt"))
        if key not in best or it["rcept_no"] > best[key]["rcept_no"]:
            best[key] = {"rcept_no": it["rcept_no"], "date": it.get("rcept_dt"), "code": code, "base": base,
                         "corp": codes[code] or (it.get("corp_name") or "").strip(), "title": re.sub(r"\s+", " ", it["report_nm"]).strip(),
                         "kind": k[0], "kind_ko": k[1], "kind_en": k[2],
                         "corrected": "정정" in it["report_nm"]}
    return sorted(best.values(), key=lambda x: x["rcept_no"], reverse=True)


def _base(v: dict) -> str:
    return v.get("base") or re.sub(r"\s", "", _BRACKET.sub("", v.get("title") or ""))


def drop_corrected(items: dict[str, dict], fresh: list[dict]) -> None:
    """새로 받은 정정 공시가 있으면 같은 회사·같은 공시 이름의 바로 앞 공시(정정 전)를 지운다.
    정정은 대개 며칠 뒤에 올라와 같은 목록에서 합쳐지지 않는다. 같은 이름의 다른 계약(수주가 여러 건)은 정정이 아니면 그대로."""
    for x in sorted((x for x in fresh if x.get("corrected")), key=lambda x: x["rcept_no"]):
        older = [(k, v) for k, v in items.items() if v["code"] == x["code"] and _base(v) == _base(x) and v["rcept_no"] < x["rcept_no"]]
        if older:
            items.pop(max(older, key=lambda kv: kv[1]["rcept_no"])[0], None)


def _list_day(day: date) -> list[dict]:
    out, page = [], 1
    while True:
        d = EARN._dart("list.json", bgn_de=day.strftime("%Y%m%d"), end_de=day.strftime("%Y%m%d"),
                       corp_cls="Y", page_no=page, page_count=100).json()
        if d.get("status") == "013":  # 공시 없음
            return out
        if d.get("status") != "000":
            raise RuntimeError(f"DART {d.get('status')}")
        out += d.get("list") or []
        if page >= int(d.get("total_page") or 1):
            return out
        page += 1


# OpenDART가 막히면 DART 웹의 최근 공시 RSS(오늘 것, 시장 전체 최근 50건쯤). 종목 코드가 없어 회사 이름으로 맞춘다.
# 빠진 공시는 OpenDART가 살아나면 채워진다(다음 갱신이 어제부터 다시 받는다)
DART_RSS = "https://dart.fss.or.kr/api/todayRSS.xml"
DART_NAME = {"현대자동차": "현대차", "한국전력공사": "한국전력", "삼성화재해상보험": "삼성화재", "케이티앤지": "KT&G"}  # DART 이름 → 화면 이름


def _list_rss(day: date, codes: dict[str, str]) -> list[dict]:
    if day != S.now_kst().date():
        raise LookupError("DART RSS는 오늘 것만")
    by_name = {re.sub(r"\s", "", n): c for c, n in codes.items()}
    r = S._S.get(DART_RSS, timeout=20)
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).findall("./channel/item"):
        title = (it.findtext("title") or "").strip()
        m = re.match(r"\((유가|코스닥|코넥스|기타)\)(.+?) - (.+)$", title)
        rno = re.search(r"rcpNo=(\d{14})", it.findtext("link") or "")
        if not m or not rno or m.group(1) != "유가":
            continue
        corp = m.group(2).strip()
        code = by_name.get(re.sub(r"\s", "", DART_NAME.get(corp, corp)))
        if code:
            out.append({"stock_code": code, "corp_name": corp, "report_nm": m.group(3).strip(), "rcept_no": rno.group(1),
                        "rcept_dt": rno.group(1)[:8], "corp_cls": "Y"})
    return out


_VIEWDOC = re.compile(r'viewDoc\("(\d+)",\s*"(\d+)",\s*"(\d*)",\s*"(\d*)",\s*"(\d*)",\s*"(\w*)"')


def _body_web(rno: str) -> str:
    """거래소 공시(접수 번호 9~10번째가 80 — 공정공시·판매 실적 등)는 OpenDART 본문(document.xml)이 없다(014).
    DART 웹 화면의 본문 뷰어를 읽는다. 뷰어는 EUC-KR."""
    page = S._S.get("https://dart.fss.or.kr/dsaf001/main.do", params={"rcpNo": rno}, timeout=20)
    page.raise_for_status()
    m = _VIEWDOC.search(page.text)
    if not m:
        return ""
    r = S._S.get("https://dart.fss.or.kr/report/viewer.do", timeout=20, params=dict(zip(
        ("rcpNo", "dcmNo", "eleId", "offset", "length", "dtd"), m.groups())))
    r.raise_for_status()
    enc = re.search(rb"charset=([\w-]+)", r.content[:2000])
    return EARN.doc_text(r.content.decode(enc.group(1).decode() if enc else "utf-8", "replace").encode())


def _body(rno: str) -> str:
    if rno[8:10] == "80":  # 거래소 공시는 OpenDART 본문이 늘 없다
        return _body_web(rno)[:BODY]
    r = EARN._dart("document.xml", rcept_no=rno)
    try:
        z = zipfile.ZipFile(io.BytesIO(r.content))
        text = EARN.doc_text(z.read(z.namelist()[0]))
    except zipfile.BadZipFile:  # 014(파일 없음): 거래소 공시
        text = _body_web(rno)
    return text[:BODY]


class FilingSummary(BaseModel):
    rcept_no: str = Field(description="입력의 접수 번호 그대로")
    summary_ko: str = Field(description="공시 핵심 한 문장(60자 이내, 합니다체). 본문에 있는 숫자·사실만")
    summary_en: str = Field(description="Same point in one plain English sentence (under 170 characters). "
                                        "KRW amounts as ₩…bn / ₩…tn (1억 원 = ₩0.1bn, 1조 원 = ₩1tn). No Korean characters")


class FilingList(BaseModel):
    filings: List[FilingSummary]


def _ask(items: list[dict]) -> dict[str, dict]:
    parts = []
    for it in items:
        parts.append(f"[{it['rcept_no']}] {it['corp']} · {it['title']}\n{it.get('body') or '(본문 없음)'}")
    prompt = ("아래는 한국 상장사의 공시입니다. 공시마다 투자자가 알아야 할 핵심을 한국어 한 문장과 영어 한 문장으로 요약하세요.\n"
              "- 본문에 있는 숫자·날짜·사실만 씁니다. 짐작이나 전망, 매수·매도 권유는 쓰지 않습니다.\n"
              "- 실적은 매출·영업이익과 전년 같은 기간 대비 변화, 자사주는 금액·주식 수·목적(소각 여부), 배당은 주당 금액,\n"
              "  계약은 상대방·금액·매출 대비 비율처럼 숫자를 넣습니다. 표의 단위(백만원·억원)를 꼭 확인합니다.\n"
              "- 회사 이름은 영어 문장에선 영어 이름을 씁니다.\n\n" + "\n\n".join(parts))
    out = ai.structured(prompt, FilingList)
    hangul = re.compile(r"[가-힣]")
    got = {}
    for f in (out.filings if out else []):
        en = f.summary_en.strip()
        got[f.rcept_no.strip()] = {"summary_ko": f.summary_ko.strip() or None,
                                   "summary_en": en if en and not hangul.search(en) else None}
    return got


def refresh(now: datetime) -> dict:
    if not os.environ.get("DART_KEY"):
        return {**_DATA, "errors": ["공시: DART_KEY 없음"]}
    today = now.date()
    leaders = S.kr_leaders(TOP)
    codes = {r["code"]: r["name"] for r in leaders}
    N.want(r["name"] for r in leaders)
    items = {k: dict(v) for k, v in (_DATA.get("items") or {}).items()}  # 화면이 읽는 것과 따로
    try:
        start = max(date.fromisoformat(_DATA["through"]) - timedelta(days=1), today - timedelta(days=DAYS))
    except (TypeError, KeyError, ValueError):
        start = today - timedelta(days=DAYS)
    rows, errs = [], []
    d = start
    while d <= today:
        try:
            rows += S.via("공시 목록", [("opendart", lambda: _list_day(d)), ("dart-rss", lambda: _list_rss(d, codes))]) \
                if d == today else _list_day(d)
        except Exception as e:
            errs.append(f"{d:%m/%d} {type(e).__name__}")
        d += timedelta(days=1)
    fresh = [x for x in pick(rows, codes) if x["rcept_no"] not in items]
    for x in fresh:
        items[x["rcept_no"]] = {**x, "summary_ko": None, "summary_en": None, "by": "rules"}
    drop_corrected(items, fresh)
    backfilled = _DATA.get("backfilled")
    if not backfilled:  # 처음 한 번: 지난 BACKFILL일의 주주환원 공시(제목·이름표만, AI는 묻지 않는다)
        old, d = [], today - timedelta(days=BACKFILL)
        try:
            while d < start:
                if d.weekday() < 5:
                    old += _list_day(d)
                d += timedelta(days=1)
            for x in pick(old, codes):
                if x["kind"] in RETURN_KINDS and x["rcept_no"] not in items:
                    items[x["rcept_no"]] = {**x, "summary_ko": None, "summary_en": None, "by": "rules", "asked": True}
            backfilled = today.isoformat()
        except Exception as e:
            errs.append(f"지난 공시 {type(e).__name__}")
    # 본문 + AI는 아직 요약이 없는 최근 것부터 ASK개씩(한 번 갱신에 한 묶음)
    todo = [v for v in sorted(items.values(), key=lambda v: v["rcept_no"], reverse=True)
            if v.get("by") == "rules" and not v.get("asked")][:ASK]
    if todo and ai.enabled():
        for v in todo:
            try:
                v["body"] = _body(v["rcept_no"])
            except Exception as e:
                v["body"] = ""
                errs.append(f"본문 {type(e).__name__}")
        ask = [v for v in todo if len(v.get("body") or "") >= 80]  # 본문이 없으면 묻지 않는다(제목·이름표만)
        try:
            got = _ask(ask) if ask else {}
            for v in todo:
                s = got.get(v["rcept_no"])
                if s and (s["summary_ko"] or s["summary_en"]):
                    v.update(s, by="ai")
                v["asked"] = True  # 답이 빠져도 다시 묻지 않는다(제목·이름표로 보인다)
        except Exception as e:
            errs.append(f"AI {type(e).__name__}")
        for v in todo:
            v.pop("body", None)
    cut = (today - timedelta(days=KEEP)).strftime("%Y%m%d")
    cut_ret = (today - timedelta(days=KEEP_RETURN)).strftime("%Y%m%d")
    items = {k: v for k, v in items.items()
             if (v.get("date") or "") >= (cut_ret if v.get("kind") in RETURN_KINDS else cut)}
    return {"at": now.isoformat(timespec="seconds"), "through": today.isoformat() if not errs else _DATA.get("through"),
            "backfilled": backfilled, "items": items, "errors": [f"공시: {', '.join(errs[:3])}"] if errs else []}


def load() -> None:
    global _DATA
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(d.get("items"), dict):
            _DATA = d
    except (OSError, ValueError, AttributeError):
        pass


def _save(obj) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


def stale(now: datetime) -> bool:
    if _tried and now - _tried < _RETRY.gap(EVERY):
        return False
    try:
        return now - datetime.fromisoformat(_DATA["at"]) >= _RETRY.wait(EVERY, bool(_DATA.get("errors")))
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
            n_ai = sum(1 for v in data["items"].values() if v.get("by") == "ai")
            log.info("공시 %d건(AI 요약 %d) %s", len(data["items"]), n_ai, data["errors"] or "")
        except Exception as e:
            log.warning("공시 갱신 실패: %s", type(e).__name__)
            _RETRY.record(True)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="filings", daemon=True).start()


def _labeled(v: dict) -> dict:
    """저장본의 이름표를 지금 규칙으로 다시 붙인다(예전 '자사주' 한 이름표 → 결정·결과를 가른 이름표)."""
    k = kind_of(v.get("title") or "")
    return {**v, "kind_ko": k[1], "kind_en": k[2]} if k and k[0] == v.get("kind") else v


def _published(data: dict, today: date, days: int, limit: int, *, returns_only: bool = False) -> list[dict]:
    cut = (today - timedelta(days=days)).strftime("%Y%m%d")
    items = sorted((v for v in (data.get("items") or {}).values() if (v.get("date") or "") >= cut
                    and (not returns_only or v.get("kind") in RETURN_KINDS)),
                   key=lambda v: v["rcept_no"], reverse=True)[:limit]
    items = [_labeled(v) for v in items]
    keep = ("rcept_no", "date", "code", "corp", "title", "kind", "kind_ko", "kind_en", "summary_ko", "summary_en", "by", "corrected")
    return [{**{k: v.get(k) for k in keep}, "corp_en": N.en(v.get("corp")),
             "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={v['rcept_no']}"} for v in items]


def recent(today: date, limit: int = SHOW) -> dict | None:
    """화면용: 최근 DAYS일 공시, 새것부터. 회사 영어 이름은 지금 아는 것으로."""
    data = _DATA
    items = _published(data, today, DAYS, limit)
    return {"at": data.get("at"), "items": items} if items or data.get("at") else None


def research(today: date) -> dict:
    """리서치 공시 두 목록: 기존 캐시만 읽고, 수집 범위와 누락 가능성을 함께 알린다."""
    data = _DATA
    return {"at": data.get("at"), "days": DAYS, "return_days": BACKFILL,
            "partial": data.get("through") != today.isoformat() or bool(data.get("errors")),
            "return_partial": not data.get("backfilled"),
            "major": _published(data, today, DAYS, SHOW),
            "returns": _published(data, today, BACKFILL, SHOW, returns_only=True)}


def earnings_today(today: date) -> list[dict]:
    """All same-day results, without the dashboard's newest-30-filings cap."""
    data = _DATA
    items = {key: row for key, row in data.get("items", {}).items()
             if row.get("kind") == "earnings" and row.get("date") == today.strftime("%Y%m%d")}
    return _published({**data, "items": items}, today, 0, len(items))


def returns_by_code(today: date, days: int = BACKFILL) -> dict[str, list[dict]]:
    """종목 코드 → 최근 주주환원 공시(자사주·배당·밸류업), 새것부터. 밸류업 판·종목 페이지가 쓴다."""
    cut = (today - timedelta(days=days)).strftime("%Y%m%d")
    out: dict[str, list[dict]] = {}
    for v in sorted((_DATA.get("items") or {}).values(), key=lambda v: v["rcept_no"], reverse=True):
        if v.get("kind") in RETURN_KINDS and (v.get("date") or "") >= cut:
            out.setdefault(v["code"], []).append({k: _labeled(v).get(k) for k in ("kind", "kind_ko", "kind_en", "date", "title", "rcept_no")})
    return out


def for_code(code: str, today: date, days: int = KEEP_RETURN) -> list[dict]:
    """종목 페이지: 그 회사의 공시(남아 있는 것), 새것부터."""
    cut = (today - timedelta(days=days)).strftime("%Y%m%d")
    keep = ("rcept_no", "date", "title", "kind", "kind_ko", "kind_en", "summary_ko", "summary_en", "by")
    return [{**{k: _labeled(v).get(k) for k in keep}, "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={v['rcept_no']}"}
            for v in sorted((_DATA.get("items") or {}).values(), key=lambda v: v["rcept_no"], reverse=True)
            if v.get("code") == code and (v.get("date") or "") >= cut]


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])


def status() -> dict:
    return {"at": _DATA.get("at"), "count": len(_DATA.get("items") or {}), "errors": errors()}
