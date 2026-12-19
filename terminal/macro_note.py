"""Macro → Korea 노트: 해외 큰 이벤트(FOMC·일본은행·ECB·영란은행) 하나와, 그 뒤 한국 증시·수급·환율을 짧게.

data/macro_notes.json(손으로 적는 곳)
  templates.<event>: 제목 + auto(서버가 지금 자료로 채우는 숫자 키 목록)
  notes[]: id · template · status(draft|published) · event_at(한국 시각, 출처에서 확인) · source · checked
           · manual[](손으로 확인한 숫자: text·text_en·as_of·source 필수) · korea/korea_en(한국 쪽 해석 1~2줄, 선택)

서버가 채우는 것(지어내지 않는다: 자료가 없으면 value=None → 화면에 '—')
  facts[]: AUTO의 숫자마다 값·등락·기준일(as_of)·이동할 행 id(row)
  since: 발표가 한국에 닿기 전 마지막 한국 거래일 종가 → 지금 최신 거래일 종가(코스피·원/달러·외국인 누적 순매수).
         외국인은 그 사이 거래일 기록이 하나라도 빠지면 합을 내지 않는다
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta

from . import sources as S

log = logging.getLogger("terminal.macro_note")
PATH = S.ROOT / "data" / "macro_notes.json"
SHOW_DAYS = 45  # 발표 뒤 이만큼 지나면 노트를 내린다
KR_CLOSE = "15:30"

# auto 키 → (이름, 영어 이름, 이동할 행 id). 행 id는 web/app.js의 표 행 id와 같아야 한다
AUTO = {
    "kospi": ("코스피", "KOSPI", "row-kospi"),
    "kosdaq": ("코스닥", "KOSDAQ", "row-kosdaq"),
    "usdkrw": ("원/달러", "USD/KRW", "row-usdkrw"),
    "jpykrw": ("엔(100엔)", "JPY/KRW (100 yen)", "row-jpykrw"),
    "eurkrw": ("유로", "EUR/KRW", "row-eurkrw"),
    "usd_broad": ("미 연준 광의 달러지수", "Fed broad dollar index", "row-usd-broad"),
    "us10y": ("미 국채 10년", "US 10-year Treasury", "row-us10y"),
    "kospi_foreign_flow": ("코스피 외국인 순매수", "KOSPI foreign net buying", "row-kospi-foreign-flow"),
    "us_policy": ("미국 기준금리", "US policy rate", "row-rate-us-policy"),
    "kr_base_rate": ("한국 기준금리", "Korea base rate", "row-rate-base"),
}
FX_KEYS = {"usdkrw": "usdkrw", "jpykrw": "jpy", "eurkrw": "eur"}


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _ts(raw) -> datetime | None:
    try:
        t = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else None


def load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.warning("Macro→Korea 노트를 읽지 못했습니다: %s", type(e).__name__)
        return {}
    return data if isinstance(data, dict) else {}


def problems(data: dict) -> list[str]:
    """published 노트가 화면에 나갈 수 있는지. 시험과 서버가 같이 쓴다(문제가 있는 노트는 내보내지 않는다)."""
    out, templates = [], data.get("templates") or {}
    for name, tpl in templates.items():
        if not isinstance(tpl, dict) or not tpl.get("title") or not tpl.get("title_en"):
            out.append(f"{name}: 제목이 없습니다")
        for key in (tpl or {}).get("auto") or []:
            if key not in AUTO:
                out.append(f"{name}: 모르는 auto 키 {key}")
    seen = set()
    for i, n in enumerate(data.get("notes") or []):
        nid = n.get("id") if isinstance(n, dict) else None
        if not nid or nid in seen:
            out.append(f"notes[{i}]: id가 없거나 겹칩니다")
            continue
        seen.add(nid)
        if n.get("status") not in ("draft", "published"):
            out.append(f"{nid}: status는 draft 또는 published")
        if n.get("template") not in templates:
            out.append(f"{nid}: 모르는 template")
        if n.get("status") != "published":
            continue
        if not _ts(n.get("event_at")):
            out.append(f"{nid}: event_at(시간대 포함 ISO)이 없습니다")
        if not str(n.get("source", "")).startswith("https://"):
            out.append(f"{nid}: source(https)가 없습니다")
        for j, m in enumerate(n.get("manual") or []):
            if not (isinstance(m, dict) and m.get("text") and m.get("text_en") and m.get("as_of")
                    and str(m.get("source", "")).startswith("https://")):
                out.append(f"{nid}.manual[{j}]: text·text_en·as_of·source가 모두 있어야 합니다")
    return out


def pick(data: dict, now: datetime) -> dict | None:
    """발표 뒤 SHOW_DAYS 안의 가장 최근 published 노트(문제가 있는 노트는 건너뛴다)."""
    bad = {p.split(":")[0].split(".")[0] for p in problems(data)}
    best = None
    for n in data.get("notes") or []:
        if not isinstance(n, dict) or n.get("status") != "published" or n.get("id") in bad:
            continue
        at = _ts(n.get("event_at"))
        if at and at <= now and now - at <= timedelta(days=SHOW_DAYS) and (best is None or at > best[0]):
            best = (at, n)
    return best[1] if best else None


def _fact(key: str, value=None, change=None, unit="", change_unit="", as_of=None, close=False, **extra) -> dict:
    name, name_en, row = AUTO[key]
    return {"key": key, "label": name, "label_en": name_en, "value": value, "change": change, "unit": unit,
            "change_unit": change_unit, "as_of": as_of, "close": close, "row": row, "by": "auto", **extra}


def _auto(key: str, d: dict, event_kst: datetime) -> dict:
    life = d.get("life") or {}
    if key in ("kospi", "kosdaq"):
        q = next((x for x in d.get("indices") or [] if x.get("key") == key.upper()), None) or {}
        return _fact(key, _num(q.get("value")), _num(q.get("change_pct")), "index", "pct", q.get("as_of"),
                     close=q.get("status") != "OPEN")
    if key in FX_KEYS:
        q = next((x for x in life.get("fx") or [] if x.get("key") == FX_KEYS[key]), None)
        if q is None and key == "usdkrw":
            q = next((x for x in d.get("macro") or [] if x.get("key") == "usdkrw"), None)
        q = q or {}
        return _fact(key, _num(q.get("value")), _num(q.get("change_pct")), "krw", "pct", q.get("as_of"))
    if key == "usd_broad":
        q = life.get("usd_broad") or {}
        return _fact(key, _num(q.get("value")), _num(q.get("change_pct")), "index", "pct", q.get("as_of"))
    if key == "us10y":
        q = next((x for x in d.get("macro") or [] if x.get("key") == "us10y"), None) or {}
        return _fact(key, _num(q.get("value")), _num(q.get("change")), "pct", "pctp", q.get("as_of"))
    if key == "kospi_foreign_flow":
        f = next((x for x in d.get("flows") or [] if x.get("market") == "KOSPI"), None) or {}
        return _fact(key, _num(f.get("foreign")), None, "eok", "", f.get("date"))
    if key == "us_policy":
        p = (life.get("us_rates") or {}).get("policy") or {}
        lo, hi = _num(p.get("low")), _num(p.get("high"))
        # 이번 이벤트의 변화만 등락으로: 발표일~이틀 뒤에 바뀌었으면 그 폭(연준 목표 범위는 발표 다음 날부터 적용),
        # 마지막 변경이 발표 전이면 동결(0), 발표 뒤 다른 회의에서 또 바뀌었으면 이번 회의 몫을 알 수 없어 비운다
        changed, day = p.get("changed_at") or "", event_kst.date()
        if not changed or lo is None:
            moved = None
        elif changed < day.isoformat():
            moved = 0.0
        elif changed <= (day + timedelta(days=2)).isoformat():
            moved = _num(p.get("delta"))
        else:
            moved = None
        return _fact(key, {"low": lo, "high": hi} if lo is not None and hi is not None else None,
                     moved, "range", "pctp", p.get("as_of"))
    if key == "kr_base_rate":
        b = (life.get("rates") or {}).get("base") or {}
        return _fact(key, _num(b.get("value")), None, "pct", "", b.get("as_of"))
    raise KeyError(key)


def _series(q: dict) -> list[tuple[str, float]]:
    days, spark = q.get("days") or [], q.get("spark") or []
    return [(d, float(v)) for d, v in zip(days, spark) if isinstance(d, str) and _num(v) is not None]


def since(d: dict, event_at: datetime) -> dict | None:
    """발표가 한국에 닿기 전 마지막 한국 거래일 종가 → 지금 최신 거래일 종가."""
    kospi = next((x for x in d.get("indices") or [] if x.get("key") == "KOSPI"), None)
    if not kospi:
        return None
    sessions = _series(kospi)
    if kospi.get("status") == "OPEN":  # 장중엔 마지막 점이 오늘 지금 값이라 '종가 → 종가'가 아니다: 닫힌 거래일까지만
        sessions = sessions[:-1]
    if not sessions:
        return None
    event_kst = event_at.astimezone(S.KST)
    before = [(day, v) for day, v in sessions if datetime.fromisoformat(f"{day}T{KR_CLOSE}:00+09:00") <= event_kst]
    if not before or before[-1] == sessions[-1]:
        return None  # 30거래일 밖이거나 아직 발표 뒤 한국장이 없다
    (base, k0), (last, k1) = before[-1], sessions[-1]
    after = [day for day, _ in sessions if day > base]
    out = {"from": base, "to": last, "sessions": len(after),
           "kospi": {"from": k0, "to": k1, "change_pct": round((k1 / k0 - 1) * 100, 2), "row": "row-kospi"}}
    fx = next((x for x in d.get("macro") or [] if x.get("key") == "usdkrw"), None)
    fxs = _series(fx or {})
    f0 = [v for day, v in fxs if day <= base]
    f1 = [v for day, v in fxs if day <= last]
    if f0 and f1:
        out["usdkrw"] = {"from": f0[-1], "to": f1[-1], "change": round(f1[-1] - f0[-1], 1), "row": "row-usdkrw"}
    flows = {x.get("date"): _num(x.get("foreign")) for x in (d.get("korea_insight") or {}).get("foreign_flow") or []}
    if after and all(flows.get(day) is not None for day in after):
        out["foreign"] = {"sum": round(sum(flows[day] for day in after), 1), "row": "row-kospi-foreign-flow"}
    return out


def view(d: dict, now: datetime, data: dict | None = None) -> dict | None:
    data = load() if data is None else data
    note = pick(data, now)
    if not note:
        return None
    tpl = (data.get("templates") or {}).get(note["template"]) or {}
    event_at = _ts(note["event_at"])
    facts = [_auto(k, d, event_at.astimezone(S.KST)) for k in note.get("auto") or tpl.get("auto") or []]
    facts += [{"key": f"manual-{i}", "label": m["text"], "label_en": m["text_en"], "as_of": m["as_of"], "source": m["source"],
               "row": m.get("row"), "by": "manual"} for i, m in enumerate(note.get("manual") or [])]
    return {"id": note["id"], "event": note["template"], "title": note.get("title") or tpl["title"],
            "title_en": note.get("title_en") or tpl["title_en"], "event_at": note["event_at"], "source": note["source"],
            "facts": facts, "since": since(d, event_at), "korea": note.get("korea") or "", "korea_en": note.get("korea_en") or ""}
