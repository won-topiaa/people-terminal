"""Same-day earnings releases: Korean DART filings and US results in public RSS."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import earnings as E
from . import filings as F
from . import sources as S
from . import world as W

log = logging.getLogger(__name__)
PATH = S.CACHE / "earnings_releases.json"
EVERY = timedelta(minutes=20)
RETRY = timedelta(minutes=10)  # 실패하면 10분 뒤 다시(성공하면 원래 주기)
_RETRY = S.RetryOnce()  # 실패하면 10분 뒤 한 번만 다시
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


def refresh(now):
    now = now.astimezone(S.KST)
    def fetch(company):
        ticker = company[0]
        try:
            rows = W._fetch(("Yahoo Finance RSS", f"https://finance.yahoo.com/rss/headline?s={ticker}"))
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
    return {"at": now.isoformat(), "items": list(items.values()), "errors": errors}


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
