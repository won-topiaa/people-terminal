"""영어로 읽는 한국 경제·증시 뉴스 — 한국 언론의 영문판 RSS(번역·AI 없이 원문 그대로).

- 연합뉴스 영문·코리아헤럴드는 전체 뉴스라 증시·경제 말이 든 제목만, 코리아타임스 경제·KED Global·BusinessKorea는 모두.
- 최근 HOURS시간, 같은 제목은 하나만, 새것부터 LIMIT개. 30분마다(못 읽은 곳이 있으면 다 읽을 때까지 10분마다).
- RSS 읽기는 terminal/world.py(parse_feed·FEED_UA)를 같이 쓴다.
"""
from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import sources as S
from . import world as W

log = logging.getLogger("terminal.krnews")

FEEDS = [  # (이름, 주소, 거르기: True면 증시·경제 말이 든 제목만)
    ("Yonhap", "https://en.yna.co.kr/RSS/news.xml", True),
    ("Korea Herald", "https://www.koreaherald.com/rss/newsAll", True),
    ("Korea Times", "https://feed.koreatimes.co.kr/k/business.xml", True),  # 경제면에도 행사·인물 기사가 섞여 거른다
    ("KED Global", "https://www.kedglobal.com/rss/allArticle.xml", False),
    ("BusinessKorea", "https://www.businesskorea.co.kr/rss/S1N2.xml", False),
]
MARKET = re.compile(r"\b(KOSPI|KOSDAQ|stocks?|shares?|market|investors?|won|dollar|exports?|imports?|trade|tariffs?|economy|economic|"
                    r"GDP|inflation|prices|rates?|Bank of Korea|BOK|bonds?|earnings|profit|revenue|chips?|semiconductors?|HBM|"
                    r"batter(y|ies)|shipbuild\w*|defen[cs]e|nuclear|Samsung|SK|Hyundai|Kia|LG|Hanwha|POSCO|Naver|Kakao|Celltrion|"
                    r"KB|Shinhan|Hana|Woori|Coupang|IPO|dividends?|buybacks?|value-up|FSC|FSS|KRX|short[- ]selling|MSCI|FTSE|"
                    r"fund|pension|NPS|real estate|housing)\b", re.I)
HOURS = 36
LIMIT = 15
PER_SOURCE = 4  # 한 곳이 목록을 다 차지하지 않게(코리아타임스는 글마다 같은 시각을 달기도 한다)
EVERY = timedelta(minutes=30)
CARRY = timedelta(hours=3)  # 못 읽은 곳은 마지막으로 읽은 글을 이만큼까지 이어 쓴다
_RETRY = S.RetryOnFail()  # 못 읽은 곳이 있으면 다 읽을 때까지 10분마다 다시
HANGUL = re.compile(r"[가-힣]")

_DATA: dict = {"at": None, "items": [], "errors": []}
_LAST: dict[str, tuple[datetime, list[dict]]] = {}  # 출처 → (마지막으로 읽은 시각, 그때의 글)
_lock = threading.Lock()
_running = False


def _fetch(feed):
    name, url, filt = feed
    items = W._safe_fetch((name, url))
    if isinstance(items, Exception):
        raise items
    return [x for x in items if (not filt or MARKET.search(x["title"])) and not HANGUL.search(x["title"])]


def _drop_fake_times(items: list[dict]) -> list[dict]:
    """한 피드의 글 셋 이상이 똑같은 시각이면(피드를 만든 시각을 단 것) 그 시각은 믿지 않는다 → 시각 없이 맨 뒤로."""
    from collections import Counter
    same = Counter((x["source"], x.get("published")) for x in items if x.get("published"))
    return [{**x, "published": None, "undated": True} if x.get("published") and same[(x["source"], x["published"])] >= 3 else x
            for x in items]


def pick(items: list[dict], now: datetime) -> list[dict]:
    items = _drop_fake_times(items)
    cut = now - timedelta(hours=HOURS)
    seen, per, out = set(), {}, []
    dated = sorted((x for x in items if x.get("published") and x["published"] >= cut), key=lambda x: x["published"], reverse=True)
    for x in dated + [x for x in items if x.get("undated")]:
        key = re.sub(r"\W+", " ", x["title"].lower()).strip()[:70]
        if key in seen or per.get(x["source"], 0) >= PER_SOURCE:
            continue
        seen.add(key)
        per[x["source"]] = per.get(x["source"], 0) + 1
        out.append({"title": x["title"], "summary": x.get("summary"), "link": x["link"], "source": x["source"],
                    "published": x["published"].isoformat(timespec="seconds") if x.get("published") else None})
        if len(out) >= LIMIT:
            break
    return out


def refresh(now: datetime) -> dict:
    """못 읽은 곳은 CARRY 안에 읽어 둔 글로 메우고 화면엔 알리지 않는다(기록에만). 그보다 오래 못 읽으면 오류를 보인다.
    KED Global은 2026-12-21부터 RSS가 빈 응답이라 구글 뉴스로 받는데, 구글이 429로 15분씩 쉴 때마다(길어도 1시간 남짓)
    그 기사들이 목록에서 빠지고 '못 읽은 출처'가 떴다. 메웠어도 retry는 그대로라 10분마다 다시 받는다."""
    items, errs, failed = [], [], False
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as ex:
        for feed, res in zip(FEEDS, ex.map(_safe, FEEDS)):
            if not isinstance(res, Exception):
                _LAST[feed[0]] = (now, res)
                items += res
                continue
            failed = True
            last = _LAST.get(feed[0])
            if last and now - last[0] <= CARRY:
                log.info("영문 한국 뉴스 %s 못 읽음(%s) — %s에 읽은 글로 메움", feed[0], type(res).__name__, last[0].strftime("%H:%M"))
                items += last[1]
            else:
                errs.append(f"{feed[0]}: {type(res).__name__}")
    got = pick(items, now)
    if not got and _DATA.get("items"):
        got = _DATA["items"]
    return {"at": now.isoformat(timespec="seconds"), "items": got, "errors": [f"영문 한국 뉴스 {e}" for e in errs],
            "retry": failed}


def _safe(feed):
    try:
        return _fetch(feed)
    except Exception as e:
        return e


def refresh_soon(now: datetime) -> None:
    global _running
    with _lock:
        try:
            interval = _RETRY.wait(EVERY, bool(_DATA.get("retry")))
            fresh = _DATA.get("at") and now - datetime.fromisoformat(_DATA["at"]) < interval
        except (TypeError, ValueError):
            fresh = False
        if _running or fresh:
            return
        _running = True

    def run():
        global _DATA, _running
        try:
            data = refresh(now)
            with _lock:
                _DATA = data
            _RETRY.record(bool(data.get("retry")))
        except Exception as e:
            _RETRY.record(True)
            log.warning("영문 한국 뉴스 갱신 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="krnews", daemon=True).start()


def latest() -> dict | None:
    return {"at": _DATA.get("at"), "items": _DATA["items"]} if _DATA.get("items") else None


def errors() -> list[str]:
    return list(_DATA.get("errors") or [])
