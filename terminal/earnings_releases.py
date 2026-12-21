"""Same-day earnings releases: Korean DART filings and US results in public RSS."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import List

from pydantic import BaseModel, Field

from . import ai
from . import earnings as E
from . import filings as F
from . import sources as S
from . import world as W

log = logging.getLogger(__name__)
PATH = S.CACHE / "earnings_releases.json"
EVERY = timedelta(minutes=20)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnFail()  # 실패하면 받을 때까지 10분마다 다시(받으면 원래 주기)
_DATA = {"at": None, "items": [], "errors": []}
_lock = threading.Lock()
_running = False
_tried = None
RESULT = re.compile(r"\b(?:reports?|announces?|releases?|posts?)\b.{0,100}\b(?:results|earnings|revenue|profit)\b", re.I)
PREVIEW = re.compile(r"\b(?:will|to report|to announce|preview|expected|expects|ahead of|scheduled|"
                     r"earnings date|earnings call|conference call|next week)\b", re.I)
ALIASES = {"TSM": ("TSMC", "Taiwan Semiconductor"), "GOOGL": ("Alphabet", "Google"),
           "GE": ("GE Aerospace",), "MU": ("Micron",), "LLY": ("Eli Lilly", "Lilly")}


def pick_us(ticker, rows, now):
    name, _ = E.EN[ticker]
    aliases = ALIASES.get(ticker, (name,))
    out = []
    for row in rows:
        published, title = row.get("published"), row.get("title", "")
        if not isinstance(published, datetime) or published.tzinfo is None:
            continue
        published = published.astimezone(S.KST)
        if published.date() != now.astimezone(S.KST).date() or published > now:
            continue
        if not any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", title, re.I) for alias in aliases):
            continue
        if not RESULT.search(title) or PREVIEW.search(title) or not row.get("summary"):
            continue
        url = row.get("link", "")
        if not url.startswith("https://"):
            continue
        out.append({"id": url, "date": published.date().isoformat(), "published": published.isoformat(),
                    "code": ticker, "country": "US", "corp": next(x[1] for x in E.US if x[0] == ticker),
                    "corp_en": name, "title": title, "summary_en": row["summary"], "summary_ko": None,
                    "url": url, "source": "Yahoo Finance RSS", "by": "source"})
    return out


class EarningsKo(BaseModel):
    id: int = Field(description="자료 번호")
    title_ko: str = Field(description="한국어 제목. 40자 이내. 원문 제목에 없는 사실은 쓰지 않는다")
    summary_ko: str = Field(description="한국어 한두 문장 요약(80자 이내, 합니다체). 주어진 제목·요약에 있는 내용만")


class EarningsKoBatch(BaseModel):
    items: List[EarningsKo] = Field(description="받은 자료마다 하나씩")


def translate(rows, previous):
    """미국 실적 자료에 한국어 제목·요약을 붙인다(한국어 화면의 실적 알림이 영어로 뜨지 않게).
    이미 옮긴 자료(같은 id)는 그 번역을 다시 쓰고, 새 자료만 한 번에 AI로 옮긴다. AI가 꺼졌거나 실패하면 그대로 둔다."""
    done = {r["id"]: r for r in previous if r.get("summary_ko") and r.get("title_ko")}
    out, todo = [], []
    for row in rows:
        old = done.get(row["id"])
        if old:
            row = {**row, "title_ko": old["title_ko"], "summary_ko": old["summary_ko"]}
        elif row.get("country") == "US" and not row.get("summary_ko"):
            todo.append(len(out))
        out.append(row)
    if not todo or not ai.enabled():
        return out
    lines = [f"[{i}] ({out[i]['corp']}) {out[i]['title']} — {out[i].get('summary_en') or ''}" for i in todo]
    prompt = """미국 기업 실적 발표 기사 제목·요약을 한국 개인 투자자가 읽을 한국어로 옮기세요.

[원칙]
1. 주어진 제목·요약에 있는 내용만 씁니다. 숫자·사실을 지어내지 않습니다.
2. 매수·매도 권유나 전망 단정은 쓰지 않습니다.
3. 회사 이름은 괄호 안 한국어 표기를 씁니다. 숫자·단위는 원문 그대로 옮깁니다.

[자료]
""" + "\n".join(lines)
    try:
        batch = ai.structured(prompt, EarningsKoBatch)
    except Exception as error:  # 번역이 없어도 알림은 원문 링크로 뜬다
        log.warning("Earnings translation failed: %s", type(error).__name__)
        return out
    for item in (batch.items if batch else []):
        if item.id in todo and item.title_ko.strip() and item.summary_ko.strip():
            out[item.id] = {**out[item.id], "title_ko": item.title_ko.strip(), "summary_ko": item.summary_ko.strip()}
    return out


def refresh(now):
    now = now.astimezone(S.KST)
    def fetch(company):
        ticker = company[0]
        try:
            # 야후 종목 RSS → 같은 RSS의 다른 서버(feeds.finance.yahoo.com, 요약까지 같다). 구글 뉴스는 요약이 없어 못 쓴다
            rows = S.via(f"실적 RSS {ticker}", [
                ("yahoo", lambda: W._fetch_direct(("Yahoo Finance RSS", f"https://finance.yahoo.com/rss/headline?s={ticker}"))),
                ("yahoo-feeds", lambda: W._fetch_direct(("Yahoo Finance RSS",
                                                         f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US")))])
            return pick_us(ticker, rows, now), None
        except Exception as error:
            log.warning("Earnings feed %s unavailable: %s", ticker, type(error).__name__)
            return [], f"{ticker}: {type(error).__name__}"
    items, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows, error in pool.map(fetch, E.US):
            items.extend(rows)
            if error:
                errors.append(error)
    # Keep verified same-day releases if one feed temporarily fails.
    items = {row["id"]: row for row in _DATA["items"] + items if row.get("date") == now.date().isoformat()}
    return {"at": now.isoformat(), "items": translate(list(items.values()), _DATA["items"]), "errors": errors}


def load():
    global _DATA
    if not PATH.exists():
        return
    try:
        data = json.loads(PATH.read_text())
        if not isinstance(data.get("items"), list) or not isinstance(data.get("errors"), list):
            raise ValueError("invalid earnings cache")
        _DATA = data
    except (OSError, ValueError, AttributeError) as error:
        log.warning("Earnings cache unavailable: %s", type(error).__name__)


def refresh_soon(now):
    global _running, _tried
    with _lock:
        if _running or (_tried and now - _tried < _RETRY.wait(EVERY, bool(_DATA.get("errors")))):
            return
        _running, _tried = True, now
    def run():
        global _DATA, _running
        try:
            data = refresh(now)
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False))
            os.replace(tmp, PATH)
            with _lock:
                _DATA = data
            _RETRY.record(bool(data.get("errors")))
        except Exception as error:
            log.warning("Earnings refresh failed: %s", type(error).__name__)
            _RETRY.record(True)
            with _lock:
                _DATA = {**_DATA, "errors": [type(error).__name__]}
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="earnings-releases", daemon=True).start()


def view(now):
    today = now.astimezone(S.KST).date()
    # Read all cached filings, not the 30-item dashboard list: busy days must not hide results.
    korean = F.earnings_today(today)
    rows = [{**row, "id": row["rcept_no"], "date": today.isoformat(), "country": "KR", "source": "DART"}
            for row in korean]
    rows += [row for row in _DATA["items"] if row.get("date") == today.isoformat()]
    groups = {}
    for row in rows:
        key = f'{row["country"]}:{row["code"]}'
        if key not in groups:
            groups[key] = {"id": f'{today.isoformat()}:{key}', "date": today.isoformat(),
                           "corp": row["corp"], "corp_en": row["corp_en"], "country": row["country"],
                           "code": row["code"], "materials": []}
        groups[key]["materials"].append(row)
    return {"now": now.isoformat(), "items": list(groups.values()), "errors": F.errors() + _DATA["errors"],
            "coverage": "KOSPI top 50 DART filings; tracked US companies' published results in public RSS"}
