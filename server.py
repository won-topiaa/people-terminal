"""출퇴근 3분 브리핑 터미널 서버.

    .venv/bin/uvicorn server:app --port 8787

갱신 주기는 기획서(docs/PLAN.md 4장) 그대로다.
- 지수·환율·히트맵·수급: 1분마다. 접속자가 몇 명이든 바깥 API는 서버만 부른다.
- 뉴스: 30분마다(브리핑 모드가 바뀌면 바로). 해외 핵심 기사도 30분마다.
- 생활 경제: 환율 1분, 금리 3시간, 물가·집 6시간(각자 캐시). ETF 시세·자세히 1분(일별 가격은 6시간 캐시).
- 관심 종목: 사용자 브라우저에 목록이 있고, /api/search·/api/quotes가 네이버에 대신 묻는다(시세 30초 캐시).
- AI 3줄 브리핑·시장 온도: 06:30 · 12:00 · 15:50 정기 + 장중 급변 때(코스피·코스닥 ±1.5%, 외국인 5,000억 원).
- 누적 방문자(/api/visit, terminal/visits.py)와 문의(/api/contact, terminal/contact.py)는 S.CACHE에 쌓는다
  (공개 서버 /opt/workers-terminal/cache, 맥 data/cache).
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import math
import os
import queue
import re
import secrets
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from html import escape
from html.parser import HTMLParser
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import Cookie, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from terminal import briefing as B
from terminal import ask as ASK
from terminal import ask_limits as AL
from terminal import backtest as BT
from terminal import breaking as BR
from terminal import portfolio as PF
from terminal import build
from terminal import contact as CT
from terminal import community
from terminal import community_seed as CS
from terminal import sources as S
from terminal import etf as E
from terminal import filings as FL
from terminal import foreign as F
from terminal import exports as X
from terminal import groups as G
from terminal import headlines_en as HE
from terminal import krnews as K
from terminal import research as RS
from terminal import themes as TH
from terminal import retail as R
from terminal import shorts as SH
from terminal import targets as TG
from terminal import life as L
from terminal import liquidity as LIQ
from terminal import investors as INV
from terminal import indicator_popularity as IP
from terminal import names as N
from terminal import onchain as OC
from terminal import politics as PO
from terminal import pattern_scan as PS
from terminal import onchain_trends as OT
from terminal import fomc_calendar as FC
from terminal import bea_calendar as BC
from terminal import economic_calendar as ECON
from terminal import spillover as SP
from terminal import visits as VS
from terminal import watch as WL
from terminal import us_stocks as US
from terminal import world as W
from terminal import x_publisher as XP
from terminal import earnings as EARN
from terminal import earnings_releases as ER
from terminal import agent_data as AGENT

log = logging.getLogger("terminal.server")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

QUOTES_EVERY = 60
NEWS_EVERY = 30 * 60
# 시장 뉴스·해외 기사가 실패하면(AI 실패·못 읽은 출처 포함) 30분 대신 이만큼 뒤 다시, 받을 때까지(S.RetryOnFail).
# 받으면 원래 30분 주기로 돌아간다.
# 같은 갱신 안에서 바로 다시 부르면 1분 시세 갱신이 3분까지 밀린다.
WORLD_RETRY = int(S.RETRY.total_seconds())
STORE = S.CACHE / "briefing.json"  # 서버를 다시 켜도 마지막 브리핑을 이어 쓴다
FIRED = S.CACHE / "fired.json"     # 오늘 이미 알린 급변 문턱(다시 켜도 같은 긴급 브리핑을 또 내지 않게)
FLOW_HISTORY = S.CACHE / "kospi_foreign_flow.json"
FLOW_HISTORY_LIMIT = 252
# 마지막으로 내보낸 화면 자료. 서버를 다시 켜면 첫 수집(15초~1분)이 끝날 때까지 503 대신 이걸 준다.
# (앱인토스 검수 반려 2026-11-20: '최초 접속 20초 초과' — 배포 직후 열면 '모으는 중'으로 기다렸다)
# SNAP_MAX_AGE보다 오래된 저장본은 안 준다(밤새 꺼졌다 켜진 서버가 어제 시세를 실시간처럼 내보내지 않게).
SNAP = S.CACHE / "terminal.json"
ETF_SNAP = S.CACHE / "etf.json"
SNAP_MAX_AGE = 30 * 60
SNAP_EVERY = 5 * 60

VISITS = VS.Visits()
INBOX = CT.Inbox()

state: dict = {"snap": None, "etf_snap": None, "snap_at": 0.0, "payload": None, "market": None, "items": [], "news_at": None, "news_mode": None, "brief": None, "fired": set(), "world": None, "overnight": None, "flow_history": [],
         "life": None, "etf_rows": [], "etf_at": None, "etf_detail": None}


def _load_brief() -> None:
    try:
        state["brief"] = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state["brief"] = None
    try:
        state["fired"] = set(json.loads(FIRED.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        state["fired"] = set()
    try:
        history = json.loads(FLOW_HISTORY.read_text(encoding="utf-8"))
        if not isinstance(history, list) or not all(
            isinstance(x, dict) and isinstance(x.get("date"), str)
            and isinstance(x.get("foreign"), (int, float)) and math.isfinite(x["foreign"]) for x in history
        ):
            raise ValueError("수급 기록이 배열이 아닙니다")
        state["flow_history"] = history
    except FileNotFoundError:
        state["flow_history"] = []
    except (OSError, ValueError) as e:
        log.warning("외국인 수급 기록을 읽지 못했습니다: %s", type(e).__name__)
        state["flow_history"] = []
    for key, path in (("snap", SNAP), ("etf_snap", ETF_SNAP)):
        try:
            state[key] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state[key] = None


def _save(path, obj) -> None:
    """임시 파일에 다 쓴 뒤 바꿔 끼운다(쓰다 꺼지거나 배포가 복사해도 반쪽 JSON이 남지 않게)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _fresh(snap: dict | None, key: str) -> bool:
    """저장본이 SNAP_MAX_AGE 안에 만든 것인지(key = 'now' 또는 'at')."""
    try:
        return (S.now_kst() - datetime.fromisoformat(snap[key])).total_seconds() <= SNAP_MAX_AGE
    except (TypeError, KeyError, ValueError):
        return False


def _save_brief(b: dict) -> None:
    _save(STORE, b)


def _record_foreign_flow(market: dict) -> None:
    flow = B.find(market.get("flows", []), "KOSPI")
    if not flow or not flow.get("date") or not isinstance(flow.get("foreign"), (int, float)) \
            or not math.isfinite(flow["foreign"]):
        return
    entry = {"date": flow["date"], "foreign": flow["foreign"]}
    if market.get("fetched_at"):
        entry["observed_at"] = market["fetched_at"]
    history = [x for x in state["flow_history"] if x.get("date") != entry["date"]]
    history = sorted(history + [entry], key=lambda x: x["date"])[-FLOW_HISTORY_LIMIT:]
    if history != state["flow_history"]:
        try:
            _save(FLOW_HISTORY, history)
        except OSError:
            log.exception("외국인 수급 기록을 저장하지 못했습니다")
            return
        state["flow_history"] = history


def _want_english_headlines() -> None:
    """영어 화면에 보일 한국어 기사 제목(브리핑 입력·정치 이슈 원문)과 언론사 이름을 뒤에서 번역해 두게 한다."""
    heads = ((state["brief"] or {}).get("basis") or {}).get("headlines") or []
    arts = [a for i in (PO.view() or {}).get("issues") or [] for a in i.get("articles") or []]
    HE.want(x.get("title") for x in heads + arts)
    HE.want_sources(x.get("source") for x in heads + arts)
    HE.refresh_soon()


def tick(now: datetime) -> None:
    market = S.collect_market()
    _record_foreign_flow(market)
    # 지수를 하나도 못 받으면 시세는 직전 값으로 두되, 뉴스·해외 기사·생활·ETF는 출처가 달라 계속 갱신한다.
    # 브리핑(정기·긴급)은 낡은 시세로 쓰지 않고, 시세가 돌아오면 그때 쓴다.
    quotes_ok = bool(market["indices"])
    if not quotes_ok:
        log.warning("지수 수집 실패, 새 브리핑 생략: %s", market["errors"])
        if state["market"]:
            # 홍콩달러·위안 환율은 이번에 받은 것만 쓴다(못 받았으면 비운다: 화면은 '환율 미제공')
            market = {**state["market"], "errors": market["errors"], "fx_rates": market.get("fx_rates", [])}
    mode = B.mode_for(now, build.kr_last_trade_day(market))
    # 영어 화면용 이름: 미국은 네이버 영어 이름을 적어 두고(검색·관심에도 쓰이게), 국내 시총 상위는 모르는 것만 AI에 묻는다
    for r in (market.get("leaders") or {}).get("US", []):
        N.remember(r.get("name"), r.get("name_en"))
    N.want(r.get("name") for r in (market.get("leaders") or {}).get("KR", []))

    state["life"] = L.collect(now.date())  # 각 항목은 자기 주기로만 다시 받는다
    EARN.refresh_soon(now)  # 실적 발표일: 6시간마다 뒤에서(이번 화면은 지난 자료로)
    ER.refresh_soon(now)
    F.refresh_soon(now)     # 종목별 외국인 수급: 1시간마다 뒤에서
    FL.refresh_soon(now)    # 주요 공시(DART + AI 요약): 20분마다 뒤에서
    X.refresh_soon(now)     # 수출 잠정치(관세청 보도자료): 6시간(발표일 낮엔 1시간)마다
    R.refresh_soon(now)     # 개인 투자자 온도(금융투자협회 예탁금·신용융자): 6시간마다
    SH.refresh_soon(now)    # 공매도 거래·잔고(거래소) · 대차잔고(금융투자협회): 3시간마다
    K.refresh_soon(now)     # 영어로 읽는 한국 뉴스(한국 언론 영문판 RSS): 30분마다, 연결 실패 시 10분
    PO.refresh_soon(now)    # 정치·정책 이슈와 영향 업종(정치면 RSS 1시간마다 + AI 정리 3시간마다, 새 제목이 많이 쌓이면 바로)
    TG.refresh_soon(now)    # 미국 증권사 목표주가·코스피 목표치(뉴스 제목 + AI, 숫자는 제목과 대조): 6시간마다
    G.refresh_soon(now)     # 그룹 지도(DART 최대주주 현황): 1주일마다
    INV.refresh_soon(now)
    PS.refresh_soon(now)    # 차트 패턴(교과서 차트 모양 14가지): 새 일봉이 굳으면 시장마다 하루 한 번(한국 16:40 · 뉴욕 17:00 뒤)
    SP.refresh_soon(now)    # 코인 충격 → 주식 DEX 포지션 관측: 5분 표본, 주소는 메모리에만
    FC.refresh_soon(now)
    BC.refresh_soon(now)
    ECON.refresh_soon(now)
    try:
        state["overnight"] = F.overnight() or state["overnight"]  # EWY·ADR(5분 캐시)
    except Exception as e:
        log.warning("EWY·ADR 시세 실패, 직전 값 유지: %s", type(e).__name__)
    try:
        state["etf_rows"], state["etf_at"] = E.fetch_list(), S.now_kst().isoformat(timespec="seconds")
    except Exception as e:
        log.warning("ETF 시세 실패, 직전 값 유지: %s", type(e).__name__)
    if state["etf_rows"]:
        # ETF 자세히(etf.html)는 여기서 1분마다 만들어 두고 /api/etf는 그대로 준다.
        # 일별 가격은 6시간 캐시라 처음 한 번만 바깥에 묻고, 그 뒤엔 메모리 계산만 한다.
        try:
            state["etf_detail"] = {"at": state["etf_at"], **E.detail(state["etf_rows"], now.date())}
        except Exception as e:
            log.warning("ETF 자세히 실패, 직전 값 유지: %s", type(e).__name__)
    if state["etf_detail"]:
        N.want(e.get("name") for s in state["etf_detail"]["sectors"] for e in s["etfs"])
    N.refresh_soon()  # 모르는 이름이 있으면 뒤에서 한 묶음(공개 서버만, AI가 꺼진 맥은 한국어 이름 그대로)

    nkey = B.news_key(mode, market, now)  # 주말·미국장이 쉰 출근 시간엔 이틀 치 뉴스
    every = timedelta(seconds=NEWS_EVERY)
    stale = not state["news_at"] or now - datetime.fromisoformat(state["news_at"]) >= every
    retry = state.setdefault("news_retry", S.RetryOnFail())  # 실패하면 받을 때까지 10분마다 다시(받으면 30분 주기)
    tried = state.get("news_tried")
    waiting = retry.fails and tried is not None and now - tried < retry.gap(every)
    if (stale or state["news_mode"] != nkey) and not waiting:
        state["news_tried"] = now
        try:
            state["items"] = S.news(nkey)
            state["news_at"], state["news_mode"] = now.isoformat(timespec="seconds"), nkey
            retry.record(False)
        except Exception as e:
            retry.record(True)
            log.warning("뉴스 수집 실패, 직전 뉴스 유지(%d분 뒤 다시): %s", retry.gap(every).total_seconds() // 60, e)

    w = state["world"]
    retry = state.setdefault("world_retry", S.RetryOnFail())
    tried = state.get("world_tried")
    failed = bool(w and (w.get("ai_error") or w.get("errors")))
    due = not w or now - datetime.fromisoformat(w["at"]) >= retry.wait(every, failed)
    if due and not (retry.fails and tried is not None and now - tried < retry.gap(every)):
        state["world_tried"] = now
        try:
            fresh = W.world_top(now, prev=w)
            if fresh["articles"] or not w:
                state["world"] = fresh
            retry.record(bool(fresh.get("ai_error") or fresh.get("errors")))
            how = fresh["by"] if fresh["by"] != "ai" else ("ai 새로" if fresh.get("ai_at") == fresh["at"] else "ai 그대로")
            if fresh.get("ai_error"):
                how += f" · AI {fresh['ai_error']}"
            if retry.fails:
                how += f" · {retry.gap(every).total_seconds() // 60:.0f}분 뒤 다시"
            log.info("해외 기사 %d건(%s) %s", len(fresh["articles"]), how, fresh["errors"] or "")
        except Exception as e:
            retry.record(True)
            log.warning("해외 기사 수집 실패, 직전 목록 유지: %s", e)

    today = now.date().isoformat()
    # 장중에만 본다: 장 전엔 네이버가 지난 거래일 등락을 그대로 줘서, 그걸 오늘 표시로 남기면 정작 장중 급변에 긴급 브리핑이 안 나간다
    marks = B.surge_marks(market, today) if quotes_ok and mode == "LIVE" else {}
    new_marks = {k: v for k, v in marks.items() if k not in state["fired"]}
    if new_marks or any(not k.startswith(today) for k in state["fired"]):
        state["fired"] = {k for k in state["fired"] | set(marks) if k.startswith(today)}  # 지난날 표시는 버린다
        _save(FIRED, sorted(state["fired"]))

    brief = state["brief"]
    reason = reason_en = None
    if not quotes_ok:
        pass  # 낡은 시세로는 브리핑을 쓰지 않는다
    elif not brief or brief.get("slot") != B.slot_for(mode, now) or brief.get("mode") != mode:
        reason = "정기"  # 주말은 주말 전체가 한 칸(시세가 안 바뀐다)
    elif mode == "WEEKEND" and (story := B.weekend_redo(brief, state["items"], now)):
        reason = "주말 새 소식 · " + story[:40]
    elif mode == "EVENING" and brief.get("kr_open") and not B.kr_open(market):
        reason = "정기"  # 퇴근 브리핑을 장 마감 전에 썼다면(수능일 등) 마감 뒤 한 번 더
    elif mode == "LIVE" and new_marks:
        reason = "긴급 · " + " · ".join(new_marks.values())
        en = B.surge_marks(market, today, "en")
        reason_en = "Alert · " + " · ".join(en[k] for k in new_marks if k in en)
    if reason:
        b = B.make_briefing(mode, market, state["items"], now, reason, brief, reason_en, state["news_at"])
        state["brief"] = b
        _save_brief(b)
        log.info("브리핑 생성(%s, %s): %s", b["by"], reason, b["label"])
    if quotes_ok:  # 커뮤니티 자동 글: 거래일 장 마감 브리핑 · 하루 한 번 정치·정책 이슈
        CS.run(now, state["brief"], build.kr_last_trade_day(market), PO.view())
    _want_english_headlines()
    # 시세는 맨 끝에 바꾼다. 첫 수집이 다 끝나야 새 자료로 바뀐다(그 전엔 지난번 저장본, 그것도 없으면 503).
    state["market"] = market
    if not market["indices"] or not state["brief"]:
        return  # 지수를 하나도 못 받았으면(다시 켠 직후 네이버 장애 등) 화면 자료·저장본을 빈 것으로 바꾸지 않는다
    state["payload"] = _payload()  # 요청마다 다시 조립하지 않게 여기서 한 번(요청은 방문 수만 붙인다)
    if time.monotonic() - state["snap_at"] >= SNAP_EVERY:  # 다음 재시작 때 바로 줄 저장본(5분마다)
        state["snap_at"] = time.monotonic()
        try:
            _save(SNAP, state["payload"])
            if state["etf_detail"]:
                _save(ETF_SNAP, state["etf_detail"])
        except Exception:
            log.exception("저장본 쓰기 실패")


async def loop() -> None:
    pruned = None
    while True:
        now = S.now_kst()
        RS.refresh_soon(now)
        BR.refresh_soon(now)
        try:
            await asyncio.to_thread(tick, now)
        except Exception:
            log.exception("갱신 실패")
        if pruned != now.date():  # 하루 한 번: 1년 지난 문의 지우기
            pruned = now.date()
            try:
                if n := await asyncio.to_thread(INBOX.prune, now):
                    log.info("오래된 문의 %d건 지움", n)
            except Exception:
                log.exception("문의 정리 실패")
            try:
                await asyncio.to_thread(IP.prune)
            except Exception:
                log.exception("인기 지표 오래된 기록 정리 실패")
        await asyncio.sleep(QUOTES_EVERY)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _load_brief()
    EARN.load()
    ER.load()
    F.load()
    FL.load()
    X.load()
    R.load()
    SH.load()
    G.load()
    INV.load()
    PS.load()
    PO.load()
    TG.load()
    RS.load()
    async with agent_mcp.session_manager.run():
        task = asyncio.create_task(loop())
        try:
            yield
        finally:
            task.cancel()


app = FastAPI(title="worker's terminal", lifespan=lifespan)
app.include_router(community.router)
app.include_router(community.image_router)  # 글 그림 올리기·받기(본문이 커서 16KB 제한 밖)

# 토스 미니앱은 화면이 토스 주소(https://<appName>.apps.tossmini.com)에서 열려 우리 API를 다른 출처로 부른다.
# 실서비스·콘솔 QR 시험(private-apps)과 SDK 3.0.x 주소(web·private-web)만 허용한다. 쓰기는 방문 세기·문의 두 개뿐.
# 헤더는 캐시 끄기 두 개(웹뷰(WebKit)가 cache:'no-store' 요청에 붙여 사전 확인을 보내도 막히지 않게)와
# Content-Type(방문 세기·문의 보내기 POST가 JSON)만.
TOSS_APP = "workers-terminal"  # 앱인토스 콘솔의 appName(한 번 정하면 못 바꾼다) — toss/apps-in-toss.config.ts와 같게
ORIGINS = [f"https://{TOSS_APP}.{host}.tossmini.com" for host in ("apps", "private-apps", "web", "private-web")]
ORIGINS += ["http://localhost:5174"] + [o.strip() for o in os.environ.get("TERMINAL_ORIGINS", "").split(",") if o.strip()]
# 위 네 곳 말고도 토스가 검수·새 환경에서 다른 하위 주소를 쓸 수 있어, 우리 appName의 tossmini.com 주소는 모두 허용한다
# (tossmini.com은 토스만 쓰는 도메인. 2026-11-20 검수 반려 때 검수 환경 주소를 몰라 넓힘)
ORIGIN_RE = rf"https://{TOSS_APP}\.[a-z0-9-]+(\.[a-z0-9-]+)*\.tossmini\.com"
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_origin_regex=ORIGIN_RE, allow_methods=["GET", "POST"],
                   allow_headers=["Cache-Control", "Pragma", "Content-Type"], max_age=600)
_seen_origins: set[str] = set()
TOSSY = re.compile(r"https?://[^/]*\btoss(mini)?\.(im|com)(:\d+)?$", re.I)


@app.middleware("http")
async def note_origin(request: Request, call_next):
    """토스 쪽 출처(…tossmini.com·…toss.im)가 API를 처음 부를 때 한 번 기록한다(허용 여부와 함께).
    검수 환경 주소를 알아내려고. 같은 사이트·아무 출처는 안 남겨 기록이 쓸데없는 것으로 차지 않게. IP는 안 남긴다."""
    origin = request.headers.get("origin")
    if (origin and request.url.path.startswith("/api/") and TOSSY.match(origin)
            and origin not in _seen_origins and len(_seen_origins) < 50):
        _seen_origins.add(origin)
        ok = origin in ORIGINS or re.fullmatch(ORIGIN_RE, origin) is not None
        log.info("API 출처 %s: %s", "허용" if ok else "막음", origin[:100])
    return await call_next(request)


def _payload() -> dict:
    return build.assemble(state["market"], state["items"], state["brief"], S.now_kst(), state["news_at"],
                          state["world"], state["life"], E.summary(state["etf_rows"]) if state["etf_rows"] else None,
                          etf_at=state["etf_at"], overnight=state["overnight"], themes=_themes(),
                          flow_history=state["flow_history"])


def _themes() -> list[dict] | None:
    """테마 지도(대표 종목 묶음 시세 1분·일별 종가 30분 캐시). 못 받으면 빼고 화면은 그대로."""
    try:
        return TH.view({s["id"]: s for s in (state["etf_detail"] or {}).get("sectors", [])})
    except Exception as e:
        log.warning("테마 지도 실패: %s", type(e).__name__)
        return None


@app.get("/api/terminal")
def terminal() -> JSONResponse:
    m = state["market"]
    if state["payload"]:
        data = dict(state["payload"])
    elif _fresh(state["snap"], "now"):
        data = {**state["snap"], "stale": True}  # 다시 켠 직후: 30분 안의 저장본(화면은 곧 다시 묻는다)
    elif m and state["brief"]:
        data = _payload()  # 저장본도 없고 지수도 못 받았을 때: 있는 것만이라도
    else:
        return JSONResponse({"error": "첫 데이터를 모으는 중입니다. 잠시 뒤 다시 열어 주세요."}, status_code=503)
    data["visits"] = VISITS.summary(S.now_kst().date().isoformat())
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/api/alerts")
def alerts() -> JSONResponse:
    """해외 속보·경제 일정·실적 발표 알림(economic-alert.js)에 쓰는 것만 한 번에.
    알림은 모든 페이지에서 돌아서, 시세 전체(/api/terminal, 50KB)를 페이지마다 받던 것을 몇 KB로 줄인다."""
    now = S.now_kst()
    ER.refresh_soon(now)
    src, stale = state["payload"], False
    if not src and _fresh(state["snap"], "now"):
        src, stale = state["snap"], True
    calendar = None
    if src:
        calendar = {k: src[k] for k in ("now", "economic_calendar", "schedule") if k in src}
        if not calendar.get("schedule") and src.get("checkpoints"):
            calendar["checkpoints"] = src["checkpoints"]
        if stale:
            calendar["stale"] = True
    return JSONResponse({"calendar": calendar, "releases": ER.view(now), "breaking": BR.view(now)}, headers={"Cache-Control": "no-store"})


@app.get("/api/etf")
def etf_detail() -> JSONResponse:
    if state["etf_detail"]:
        return JSONResponse(state["etf_detail"], headers={"Cache-Control": "no-store"})
    if _fresh(state["etf_snap"], "at"):
        return JSONResponse(state["etf_snap"], headers={"Cache-Control": "no-store"})
    return JSONResponse({"error": "ETF 시세를 모으는 중입니다."}, status_code=503)


@app.get("/api/earnings-releases")
def earnings_releases() -> JSONResponse:
    now = S.now_kst()
    ER.refresh_soon(now)
    return JSONResponse(ER.view(now), headers={"Cache-Control": "no-store"})


@app.get("/api/investors")
def investors() -> JSONResponse:
    INV.refresh_soon(S.now_kst())
    return JSONResponse(INV.view(), headers={"Cache-Control": "no-store"})


@app.get("/api/patterns")
def chart_patterns(pattern: str | None = None, market: str = "kr") -> JSONResponse:
    """차트 패턴: 한 시장(kr 한국 · us 미국)의 모양별 종목 수와 상태. ?pattern=<모양>이면 그 모양에 가까운 종목(봉·겹쳐 그릴 선)도 같이."""
    if market not in PS.MARKETS:
        return JSONResponse({"error": "모르는 시장입니다."}, status_code=404, headers={"Cache-Control": "no-store"})
    if pattern is not None and pattern not in PS.KEYS:
        return JSONResponse({"error": "모르는 차트 모양입니다."}, status_code=404, headers={"Cache-Control": "no-store"})
    return JSONResponse(PS.view(pattern, market), headers={"Cache-Control": "no-store"})


@app.get("/api/politics")
def politics() -> JSONResponse:
    data = PO.view()
    if not data:
        return JSONResponse({"error": "정치·정책 뉴스를 모으는 중입니다."}, status_code=503, headers={"Cache-Control": "no-store"})
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/api/research")
def korea_research() -> JSONResponse:
    data = build.research_view(S.now_kst().date(), state["life"])
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


SCREENER_TTL = 300  # 종목 목록은 하루 한 번, 수급은 1시간마다 바뀐다: 5분이면 충분히 새롭다
SCREENER_NO_FX_TTL = 30  # 환율이 빠진 채 만든 목록(다시 켠 직후·한 통화를 못 받은 때)은 이만큼만 쓰고 다시 만든다
_screener = {"at": 0.0, "body": None, "ttl": SCREENER_TTL}


@app.get("/api/screener")
def screener_directory() -> Response:
    """스크리너 첫 화면용 가벼운 종목 목록(build.screener_view). 만든 JSON을 5분 동안 그대로 주고 브라우저도 5분 캐시.
    환율이 빠진 채 만든 것은 30초만 쓰고 브라우저에도 저장시키지 않는다(그 통화 환산이 5분 동안 빠지지 않게)."""
    if not _screener["body"] or time.monotonic() - _screener["at"] >= _screener.get("ttl", SCREENER_TTL):
        data = build.screener_view()
        if not data:
            return JSONResponse({"error": "종목 목록을 모으는 중입니다."}, status_code=503, headers={"Cache-Control": "no-store"})
        market = state["market"] or {}
        usd = next((q for q in market.get("macro", []) if q.get("key") == "usdkrw"), None)
        if usd and usd.get("value"):  # 달러 환산용 원/달러(값 + 기준 시각). 없으면 화면은 원화만
            data["fx"] = {"value": usd["value"], "as_of": usd.get("as_of")}
        data["fx_rates"] = build.fx_rates(market)  # 달러·홍콩달러·위안. 못 받은 통화는 null
        missing = "fx" not in data or ("fx_rates" in market and None in data["fx_rates"].values())
        _screener.update(at=time.monotonic(), body=json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                         ttl=SCREENER_NO_FX_TTL if missing else SCREENER_TTL)
    full = _screener.get("ttl", SCREENER_TTL) == SCREENER_TTL
    return Response(_screener["body"], media_type="application/json",
                    headers={"Cache-Control": "public, max-age=300" if full else "no-store"})


@app.get("/api/onchain")
def onchain_stocks() -> JSONResponse:
    market = state["market"] or state["snap"] or {}
    fx = next((q.get("value") for q in market.get("macro", []) if q.get("key") == "usdkrw"), None)
    try:
        data = OC.view(fx)
        SP.refresh_soon()
        data["spillover"] = SP.view()
        data["trends"] = OT.view()
    except Exception as e:
        log.warning("Onchain view failed: %s", e)
        return JSONResponse({"error": "온체인 시세를 불러오지 못했습니다."}, status_code=503)
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/api/liquidity")
def liquidity() -> JSONResponse:
    return JSONResponse(LIQ.view(), headers={"Cache-Control": "no-store"})


class IndicatorPopularityIn(BaseModel):
    token: str = Field(min_length=64, max_length=64)
    indicators: list[str] = Field(default_factory=list, max_length=10)
    remove: bool = False


@app.get("/api/indicator-popularity")
def indicator_popularity() -> JSONResponse:
    try:
        return JSONResponse(IP.ranking(), headers={"Cache-Control": "no-store"})
    except (OSError, ValueError):
        log.exception("Indicator popularity read failed")
        return JSONResponse({"error": "인기 지표를 불러오지 못했습니다."}, status_code=503)


@app.post("/api/indicator-popularity")
def update_indicator_popularity(body: IndicatorPopularityIn, request: Request) -> JSONResponse:
    if not IP.allowed(_ip(request), body.token):
        return JSONResponse({"error": "잠시 뒤 다시 시도해 주세요."}, status_code=429)
    try:
        IP.update(body.token, body.indicators, body.remove)
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    except ValueError:
        raise HTTPException(422, "잘못된 지표입니다.")
    except OSError:
        log.exception("Indicator popularity update failed")
        return JSONResponse({"error": "인기 지표 설정을 저장하지 못했습니다."}, status_code=503)


@app.get("/api/search")
def stock_search(q: str = Query("", max_length=30), nation: Literal["KOR", "USA"] | None = None) -> JSONResponse:
    try:
        return JSONResponse(WL.search(q, country=nation))
    except Exception as e:
        log.warning("종목 검색 실패: %s", type(e).__name__)
        return JSONResponse([], status_code=502)


@app.get("/api/backtest")
def stock_backtest(kr: str = Query(max_length=6), us: str = Query(max_length=13),
                   days: int = Query(180, ge=30, le=BT.MAX_DAYS), direction: Literal["up", "down"] = "up",
                   threshold_bps: int = Query(100, ge=1, le=1000), cost_bps: int = Query(20, ge=0, le=200)) -> JSONResponse:
    if not WL.KR_CODE.fullmatch(kr) or not WL.US_CODE.fullmatch(us):
        return JSONResponse({"error": "invalid_symbols"}, status_code=400)
    try:
        return JSONResponse(BT.view(kr, us, S.now_kst().date(), days, direction, threshold_bps, cost_bps))
    except LookupError:
        return JSONResponse({"error": "not_enough_history"}, status_code=422)
    except Exception as e:
        log.warning("백테스트 시세 조회 실패: %s", type(e).__name__)
        return JSONResponse({"error": "history_unavailable"}, status_code=502)


class Allocation(BaseModel):
    code: str = Field(min_length=1, max_length=13)
    weight_bps: int = Field(strict=True, gt=0, le=10000)


class PortfolioRequest(BaseModel):
    holdings: list[Allocation] = Field(min_length=1, max_length=PF.MAX_HOLDINGS)
    start: date
    end: date

    @model_validator(mode="after")
    def validate_basket(self):
        codes = [item.code for item in self.holdings]
        if len(set(codes)) != len(codes) or not all(WL.KR_CODE.fullmatch(c) or WL.US_CODE.fullmatch(c) for c in codes):
            raise ValueError("invalid or duplicate symbol")
        if sum(item.weight_bps for item in self.holdings) != 10000:
            raise ValueError("initial weights must sum to 100%")
        if not 0 < (self.end - self.start).days < BT.MAX_DAYS:
            raise ValueError("choose a range of 2 to 1095 days")
        today = S.now_kst()
        if self.end >= today.date() or (any(WL.US_CODE.fullmatch(c) for c in codes)
                                        and self.end >= today.astimezone(ZoneInfo("America/New_York")).date()):
            raise ValueError("exclude the current local trading date")
        return self


_portfolio_slots = threading.BoundedSemaphore(3)


@app.post("/api/portfolio/backtest")
def portfolio_backtest(basket: PortfolioRequest) -> JSONResponse:
    if not _portfolio_slots.acquire(blocking=False):
        return JSONResponse({"error": "busy"}, status_code=429)
    try:
        return JSONResponse(PF.view({i.code: i.weight_bps for i in basket.holdings}, basket.start, basket.end))
    except PF.InsufficientHistory:
        return JSONResponse({"error": "insufficient_history"}, status_code=422)
    except Exception as e:
        log.warning("포트폴리오 과거 자료 조회 실패: %s", type(e).__name__)
        return JSONResponse({"error": "history_unavailable"}, status_code=502)
    finally:
        _portfolio_slots.release()


_demo_cache, _demo_lock = S.TTLCache(1), threading.Lock()


def _usdkrw() -> dict:
    return next((q for q in (state["market"] or {}).get("macro", []) if q.get("key") == "usdkrw"), None) or {}


@app.get("/api/portfolio/demo")
def portfolio_demo(full: bool = False) -> JSONResponse:
    """데모 계좌(5분마다 다시 계산, 못 읽으면 직전 값). 대시보드 카드는 요약만, 포트폴리오 화면은 full=1로 추이·종목까지."""
    def load():
        now = S.now_kst()
        usd = _usdkrw()
        return {**PF.demo(now.date(), usd.get("value"), usd.get("change_pct")), "as_of": now.isoformat(timespec="seconds")}
    with _demo_lock:
        try:
            data = _demo_cache.get("demo", 300, load)
        except Exception as e:
            log.warning("데모 계좌 계산 실패: %s", type(e).__name__)
            data = _demo_cache.peek("demo")
    if data is None:
        return JSONResponse({"error": "history_unavailable"}, status_code=502)
    if not full:
        data = {k: v for k, v in data.items() if k != "history"}
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


class Lot(BaseModel):
    code: str = Field(min_length=1, max_length=13)
    shares: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    price: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    date: date


class TrackRequest(BaseModel):
    lots: list[Lot] = Field(min_length=1, max_length=PF.MAX_LOTS)

    @model_validator(mode="after")
    def validate_lots(self):
        today = S.now_kst().date()
        for lot in self.lots:
            if not WL.nation(lot.code):
                raise ValueError("invalid symbol")
            if not 0 <= (today - lot.date).days < BT.MAX_DAYS:
                raise ValueError("purchase date must be within the last 1,095 days")
        return self


@app.post("/api/portfolio/track")
def portfolio_track(body: TrackRequest, card: bool = False) -> JSONResponse:
    """내 포트폴리오: 브라우저에 저장한 거래(종목·주식 수·평균가·매수일)를 지금 시세·환율로 평가(서버엔 저장 안 함).
    대시보드 카드는 card=1로 요약만(날짜별 추이 표 없이)."""
    if not _portfolio_slots.acquire(blocking=False):
        return JSONResponse({"error": "busy"}, status_code=429)
    try:
        usd, today = _usdkrw(), S.now_kst().date()
        data = PF.track([lot.model_dump() for lot in body.lots], today, usd.get("value"), usd.get("change_pct"))
        if card:
            data = {k: v for k, v in PF.summary(data, today).items() if k != "history"}
        return JSONResponse({**data, "as_of": S.now_kst().isoformat(timespec="seconds")}, headers={"Cache-Control": "no-store"})
    except PF.InsufficientHistory:
        return JSONResponse({"error": "insufficient_history"}, status_code=422)
    except Exception as e:
        log.warning("내 포트폴리오 계산 실패: %s", type(e).__name__)
        return JSONResponse({"error": "history_unavailable"}, status_code=502)
    finally:
        _portfolio_slots.release()


@app.get("/api/portfolio/news")
def portfolio_news(codes: str = Query("", max_length=300), lang: str = Query("ko", pattern="^(ko|en)$")) -> JSONResponse:
    """보유 종목 소식: 종목별 최근 뉴스(네이버 증권 · 영어 화면은 구글 뉴스 영어판)와 한국 종목 공시(DART)."""
    picked = [c for c in dict.fromkeys(codes.split(",")) if WL.nation(c)][:PF.MAX_LOTS]
    if not picked:
        return JSONResponse({"error": "종목 코드가 없습니다."}, status_code=400)
    now = S.now_kst()
    names_en = None
    if lang == "en":
        with ThreadPoolExecutor(max_workers=6) as pool:
            names_en = {c: (q or {}).get("name_en") for c, q in zip(picked, pool.map(WL.quote, picked))}
    items = PF.news(picked, now, names_en)
    filings = []
    for code in picked:
        if WL.KR_CODE.fullmatch(code):
            filings += [{"codes": [code], "kind": "filing", "title": f["title"], "summary": f.get("summary_ko"),
                         "summary_en": f.get("summary_en"), "label": f.get("kind_ko"), "label_en": f.get("kind_en"),
                         "at": f"{f['date'][:4]}-{f['date'][4:6]}-{f['date'][6:8]}T18:00:00+09:00", "url": f["url"]}
                        for f in FL.for_code(code, now.date(), days=30)[:3]]
    if filings:  # 영어 화면용 공시 제목(DART 제목만 번역해 둔다)
        HE.want(f["title"] for f in filings)
        HE.refresh_soon()
        for f in filings:
            f["title_en"] = HE.en(f["title"])
    items += filings
    items.sort(key=lambda x: x["at"], reverse=True)
    return JSONResponse({"items": items[:60], "as_of": now.isoformat(timespec="seconds")})


@app.get("/api/stock")
def stock_page(code: str = Query("", max_length=6)) -> JSONResponse:
    """종목 한 장(web/stock.html): 국내 6자리 코드만."""
    if not WL.KR_CODE.match(code):
        return JSONResponse({"error": "국내 종목 코드(6자리)만 됩니다."}, status_code=400)
    now, market = S.now_kst(), state["market"] or {}
    usd = next((q for q in market.get("macro", []) if q.get("key") == "usdkrw"), None)
    name = WL.quote(code).get("name")
    extra = {"fx_rates": build.fx_rates(market),  # 통화 전환용(달러·홍콩달러·위안). 못 받은 통화는 null
             # 공유 카드에 적는 시장 지수(값·등락·기준 시각)
             "indices": [{k: q.get(k) for k in ("key", "name", "value", "change_pct", "as_of", "status", "source")}
                         for q in market.get("indices", []) if q.get("key") in ("KOSPI", "KOSDAQ")],
             "filings": FL.for_code(code, now.date()),
             "earnings": next((e for e in EARN.upcoming(now.date(), days=90, min_stars=0) if e.get("country") == "KR" and e.get("name") == name), None),
             "overnight": next((a for a in ((state["overnight"] or {}).get("adrs") or []) if a.get("local") == code), None)}
    try:
        return JSONResponse(F.stock_page(code, (usd or {}).get("value"), now.date(), extra, (usd or {}).get("as_of")),
                            headers={"Cache-Control": "no-store"})
    except LookupError:
        return JSONResponse({"error": "종목을 찾지 못했습니다."}, status_code=404)
    except Exception as e:
        log.warning("종목 한 장 실패: %s", type(e).__name__)
        return JSONResponse({"error": "잠시 뒤 다시 시도해 주세요."}, status_code=502)


@app.get("/api/stock/targets")
def stock_targets(code: str = Query("", max_length=6)) -> JSONResponse:
    """종목 한 장의 증권사 목표주가: 국내 증권사(네이버 리포트) + 미국 증권사(뉴스 제목). 현재가와 동떨어진 값은 뺀다."""
    if not WL.KR_CODE.match(code):
        return JSONResponse({"error": "국내 종목 코드(6자리)만 됩니다."}, status_code=400)
    price = WL.quote(code).get("price")
    data = TG.stock_view(code, S.now_kst().date(), price)
    HE.refresh_soon()
    return JSONResponse({**data, "price": price}, headers={"Cache-Control": "no-store"})


def _local_ai_allowed(request: Request) -> bool:
    if os.environ.get("PT_AI_LOCAL") != "1" or not request.client:
        return False
    try:
        if not ipaddress.ip_address(request.client.host).is_loopback:
            return False
    except ValueError:
        return False
    if request.url.hostname not in ("localhost", "127.0.0.1", "::1"):
        return False
    if any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "cf-connecting-ip")):
        return False
    origin = request.headers.get("origin")
    return not origin or origin == f"{request.url.scheme}://{request.headers.get('host')}"


def _env_number(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except ValueError:
        return default
    return value if math.isfinite(value) and value >= 0 else default


# 공개 AI 질문(PT_AI_PUBLIC=1): 방문자(IP, IPv6는 /64)당 하루 횟수와 하루 예상 비용(USD)을 넘으면 멈춘다. 날짜는 한국 시간
AI_LIMITS = AL.Limits(S.CACHE / "ask_budget.json", per_visitor=int(_env_number("PT_AI_DAILY_PER_IP", 5)),
                      budget_usd=_env_number("PT_AI_DAILY_BUDGET_USD", 1))
ASK_HISTORY_CHARS = 6000  # 앞선 대화가 길면 오래된 문답부터 빼서 질문 하나의 비용을 묶는다
ASK_ANSWERS = ASK.AnswerCache()  # 같은 자료에 같은 첫 질문이면 5분 동안 저장한 답을 비용 없이(횟수 차감 없이) 다시 보낸다


def _ai_configured() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _public_visitor(request: Request) -> str | None:
    """공개 모드에서 질문할 수 있는 방문자 키. 공개가 꺼졌거나 키가 없거나 IP를 모르면 None."""
    if os.environ.get("PT_AI_PUBLIC") != "1" or not _ai_configured():
        return None
    return AL.visitor(_ip(request))


def _today() -> str:
    return S.now_kst().date().isoformat()


class AskTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=8000)


class AskIn(BaseModel):
    messages: list[AskTurn] = Field(min_length=1, max_length=7)
    language: str = Field("ko", pattern="^(ko|en|zh)$")


@app.get("/api/ask/status")
def ask_status(request: Request) -> JSONResponse:
    if _local_ai_allowed(request):
        body = {"enabled": True, "configured": _ai_configured()}
    elif who := _public_visitor(request):
        body = {"enabled": True, "configured": True, "public": True, "limit": AI_LIMITS.per_visitor,
                "remaining": AI_LIMITS.remaining(who, _today())}
    else:
        body = {"enabled": False, "configured": False}
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@app.post("/api/ask", response_model=None)
def ask(body: AskIn, request: Request) -> JSONResponse | StreamingResponse:
    """답을 만드는 대로 한 줄씩(NDJSON) 보낸다: status·text 조각, 끝에 done 또는 error."""
    who = None if _local_ai_allowed(request) else _public_visitor(request)
    if who is None and not _local_ai_allowed(request):
        return JSONResponse({"error": "disabled"}, status_code=404)
    turns = body.messages
    if (turns[-1].role != "user" or len(turns[-1].content.strip()) > 800 or not turns[-1].content.strip()
            or any(turn.role != ("user" if i % 2 == 0 else "assistant") for i, turn in enumerate(turns))):
        return JSONResponse({"error": "invalid_input"}, status_code=400)
    if not _ai_configured():
        return JSONResponse({"error": "not_configured"}, status_code=503)
    market = state["payload"] or ({**state["snap"], "stale": True} if _fresh(state["snap"], "now") else None)
    if market:
        market = {**market, "earnings_releases": ER.view(S.now_kst())}
    cache_key = ASK_ANSWERS.key([turn.model_dump() for turn in turns], market, body.language)
    if cached := ASK_ANSWERS.get(cache_key):
        done = {"type": "done", **cached, "cached": True}
        if who:
            done["remaining"] = AI_LIMITS.remaining(who, _today())
        text = {"type": "text", "text": "".join(part["text"] for part in cached["parts"])}
        return StreamingResponse((json.dumps(event, ensure_ascii=False) + "\n" for event in (text, done)),
                                 media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})
    while len(turns) > 1 and sum(len(turn.content) for turn in turns) > ASK_HISTORY_CHARS:
        turns = turns[2:]
    started = _today()
    if who and (refused := AI_LIMITS.start(who, started)):
        return JSONResponse({"error": refused, "remaining": AI_LIMITS.remaining(who, started)},
                            status_code=429 if refused == "rate_limited" else 503, headers={"Cache-Control": "no-store"})

    def stock(code: str) -> dict:
        if not WL.KR_CODE.fullmatch(code):
            raise ValueError("invalid code")
        response = stock_page(code)
        if response.status_code != 200:
            raise LookupError("stock unavailable")
        return json.loads(response.body)

    events: queue.Queue = queue.Queue()
    closed = threading.Event()

    def emit(event: dict) -> None:
        if closed.is_set():
            raise ASK.AskError("cancelled")
        events.put(event)

    def run() -> None:
        spent = 0.0

        def add(usd: float) -> None:
            nonlocal spent
            spent += usd

        event: dict = {"type": "error", "error": "provider_error"}
        try:
            result = ASK.answer([turn.model_dump() for turn in turns], market, WL.search, stock, body.language,
                                on_event=emit, on_cost=add, max_usd=AL.RESERVE_USD if who else None,
                                us_stock=US.lookup)
            ASK_ANSWERS.put(cache_key, result)
            event = {"type": "done", **result}
        except ASK.AskError as exc:
            event = {"type": "error", "error": str(exc)}
        except Exception as exc:
            log.warning("AI 답변 실패: %s", type(exc).__name__)
        finally:
            if who:
                AI_LIMITS.finish(who, started, _today(), spent)
                event["remaining"] = AI_LIMITS.remaining(who, _today())
            events.put(event)

    def lines():
        try:
            while True:
                event = events.get()
                yield json.dumps(event, ensure_ascii=False) + "\n"
                if event["type"] in ("done", "error"):
                    return
        finally:
            closed.set()

    threading.Thread(target=run, name="ask", daemon=True).start()
    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/api/groups")
def groups() -> JSONResponse:
    """그룹 지도(web/groups.html): 계열사 시세·그룹 안 주주(DART)·우선주 괴리율."""
    try:
        return JSONResponse(G.view(), headers={"Cache-Control": "no-store"})
    except Exception as e:
        log.warning("그룹 지도 실패: %s", type(e).__name__)
        return JSONResponse({"error": "잠시 뒤 다시 시도해 주세요."}, status_code=502)


@app.get("/api/quotes")
def stock_quotes(codes: str = Query("", max_length=400)) -> JSONResponse:  # 10개 × 미국 코드 최대 13자 + 쉼표
    return JSONResponse(WL.quotes(codes.split(",")), headers={"Cache-Control": "no-store"})


def _ip(request: Request) -> str | None:
    """Cloudflare Tunnel 뒤라 실제 IP는 CF-Connecting-IP. 중복 세기·도배 막기에만 메모리에서 쓰고 저장하지 않는다."""
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else None)


class VisitIn(BaseModel):
    via: str = Field("web", max_length=10)


@app.post("/api/visit")
def visit(body: VisitIn, request: Request) -> JSONResponse:
    """기기마다 하루 한 번(화면이 정함). 날짜별 숫자만 더한다."""
    _, summary = VISITS.hit(S.now_kst().date().isoformat(), _ip(request), request.headers.get("user-agent"),
                            request.headers.get("cf-ipcountry"))
    return JSONResponse(summary, headers={"Cache-Control": "no-store"})


# 방문 통계(운영자만): visitors.html이 .env의 STATS_KEY를 Bearer로 보낸다. 키가 없으면 503(통계 화면만 꺼짐)
def _stats_auth(request: Request) -> None:
    want = os.environ.get("STATS_KEY", "").strip()
    if len(want) < 16:  # 짧은 키는 맞혀 볼 수 있어 켜지 않는다
        raise HTTPException(503, "방문 통계가 꺼져 있습니다(STATS_KEY 미설정).")
    got = request.headers.get("authorization", "")
    if not secrets.compare_digest(got.encode("utf-8"), f"Bearer {want}".encode("utf-8")):
        raise HTTPException(401, "STATS_KEY가 맞지 않습니다.", headers={"WWW-Authenticate": "Bearer"})


@app.get("/api/visits/stats")
def visit_stats(request: Request, days: int = Query(VS.KEEP_DAYS, ge=1, le=VS.KEEP_DAYS)) -> JSONResponse:
    """날마다 처음 연 기기 수(합계·나라별). viewer_country는 지금 보는 사람의 나라(나라 판별이 되는지 확인용)."""
    _stats_auth(request)
    data = VISITS.report(S.now_kst().date().isoformat(), days)
    data["viewer_country"] = VS.country_code(request.headers.get("cf-ipcountry"))
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


class ContactIn(BaseModel):
    message: str = Field("", max_length=CT.MAX_LEN + 200)  # 넘치면 Inbox가 알아듣게 알린다
    email: str = Field("", max_length=200)
    agree: bool = False  # 이메일 수집·이용 동의(이메일을 적었으면 꼭 true)
    hp: str = Field("", max_length=200)  # 사람에겐 안 보이는 칸(로봇 덫). 자동 채우기일 수도 있어 버리진 않고 표시만
    via: str = Field("web", max_length=10)


@app.post("/api/contact")
def contact(body: ContactIn, request: Request) -> JSONResponse:
    err = INBOX.add(S.now_kst(), _ip(request), body.message, body.email, body.via, agree=body.agree, suspect=bool(body.hp))
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=400)
    log.info("새 문의 1건(%s)", body.via)
    return JSONResponse({"ok": True})


@app.get("/api/health")
def health() -> dict:
    m = state["market"] or {}
    try:  # X 자동 게시 현황(비밀값은 빼고 오늘 올린 수·남은 한도만)
        xs = XP.status()
        x = {k: xs.get(k) for k in ("enabled", "configured", "auth", "date", "posted", "limit", "remaining", "last_at")}
    except Exception:
        x = {"enabled": XP.enabled()}
    return {"quotes": m.get("fetched_at"), "news": state["news_at"],
            "briefing": (state["brief"] or {}).get("at"), "world": (state["world"] or {}).get("at"),
            "earnings": EARN.status(), "foreign": F.status(), "filings": FL.status(), "exports": X.status(), "retail": R.status(), "shorts": SH.status(), "groups": G.status(),
            "politics": PO.status(), "patterns": PS.status(), "targets": TG.status(), "research": RS.status(), "errors": m.get("errors", []), "x": x,
            # 생활 경제 항목마다 마지막으로 새로 받은 시각(주기대로 갱신되는지 보려고) + 못 받은 것
            "life": {k: datetime.fromtimestamp(t, S.KST).isoformat(timespec="seconds") for k, t in sorted(L.stamps().items(), key=lambda x: x[1])},
            "life_errors": (state["life"] or {}).get("errors", []),
            # 주 경로가 막혀 예비 경로로 받는 데이터 → 그 경로(비어 있으면 모두 주 경로)
            "via": dict(sorted(S.VIA.items()))}


# ---------- X 자동 게시(@workersterminal): 피클의 check.sh가 2시간마다(하루 12번) 부르는 두 API.
# X_RELAY_SECRET이 없으면 둘 다 503 — 공개 화면·나머지 API 동작은 그대로다.
# 후보 모으기·점수·중복·한도·OAuth 서명·게시는 terminal/x_publisher.py가 맡는다.
def _x_relay(request: Request) -> None:
    want = XP.secret()
    if not want:
        raise HTTPException(503, "X 자동 게시가 꺼져 있습니다(X_RELAY_SECRET 미설정).")
    got = request.headers.get("authorization", "")
    if not secrets.compare_digest(got.encode("utf-8"), f"Bearer {want}".encode("utf-8")):
        raise HTTPException(401, "X_RELAY_SECRET가 맞지 않습니다.", headers={"WWW-Authenticate": "Bearer"})


@app.get("/api/x/candidates")
def x_candidates(request: Request, limit: int = Query(XP.LIMIT, ge=1, le=XP.MAX_LIMIT)) -> JSONResponse:
    """남은 일일 한도·마지막 게시 시각·상위 후보(제목·언론사·점수·본문 발췌). 해외 후보가 먼저 온다."""
    _x_relay(request)
    try:
        data = XP.candidates(limit=limit)
    except Exception as e:
        log.warning("X 후보 실패: %s", type(e).__name__)
        return JSONResponse({"ok": False, "error": "잠시 뒤 다시 시도해 주세요."}, status_code=502,
                            headers={"Cache-Control": "no-store"})
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


class XPostIn(BaseModel):
    text: str = Field("", max_length=4000)
    story_id: str = Field("", max_length=64)
    topic_key: str = Field("", max_length=64)  # story_id의 다른 이름(합의대로 둘 다 받는다)
    sources: list[str] = Field(default_factory=list, max_length=10)  # 글의 Sources 줄과 대조만 한다
    dry_run: bool = False


@app.post("/api/x/publish")
def x_publish(body: XPostIn, request: Request) -> JSONResponse:
    """글 검증 → 한도·간격·중복 확인 → X 게시(또는 dry_run) → 이력 기록."""
    _x_relay(request)
    try:
        out = XP.publish(body.text, story_id=(body.story_id or body.topic_key).strip(),
                         sources=body.sources, dry_run=body.dry_run)
    except XP.XError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=e.status,
                            headers={"Cache-Control": "no-store"})
    except Exception as e:
        log.warning("X 게시 실패: %s", type(e).__name__)
        return JSONResponse({"ok": False, "error": "잠시 뒤 다시 시도해 주세요."}, status_code=502,
                            headers={"Cache-Control": "no-store"})
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


# ---------- 화면 쪽(html): 쪽이 부르는 js·css 주소에 내용 꼬리표(?v=해시)를 붙여 준다.
# Cloudflare가 js·css의 Cache-Control을 'max-age=14400'(4시간)으로 바꿔 보내서, 고친 화면을 배포해도
# 이미 열어 본 브라우저는 최대 4시간 동안 예전 스크립트를 썼다(2026-11-20 누적 방문자·문의가 안 보임).
# html은 Cloudflare가 저장하지 않으니(DYNAMIC) 새로 고치면 새 꼬리표 → 새 파일을 받는다.
WEB = S.ROOT / "web"
ASSET = re.compile(r'\b(src|href)="([\w.-]+\.(?:js|css))"')
_versions: dict[str, tuple[float, str]] = {}


def _ver(name: str) -> str | None:
    path = WEB / name
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    hit = _versions.get(name)
    if not hit or hit[0] != mtime:
        hit = (mtime, hashlib.sha256(path.read_bytes()).hexdigest()[:10])
        _versions[name] = hit
    return hit[1]


# 검색 노출: 기본(언어 지정 없음)과 ?lang=en은 자바스크립트가 돌기 전 HTML부터 영어(html lang·제목·설명·첫 문구).
# 화면 기본 언어(i18n.js)도 영어라 크롤러(구글·X·레딧 등)와 사람이 같은 쪽을 본다. 한국어 원문은 ?lang=ko.
SITE = "https://workersterminal.com"
EN_META = {
    "index.html": ("Worker's Terminal — Korean Stocks in USD, Foreign Flows & DART Filings",
                   "A free English terminal for Korean stocks, no sign-up required: KOSPI and KOSDAQ in USD, daily "
                   "foreign and institutional flows, DART filings and an AI market briefing, with links to the original sources."),
    "etf.html": ("Korean Sector ETFs — Returns & Volatility · Worker's Terminal",
                 "Korean sector ETF returns today, over 1 and 3 months, with volatility — next to KOSPI in USD, "
                 "foreign flows and DART filings."),
    "stock.html": ("Korean stock · worker's terminal", "A Korean stock on one page: price in won and dollars, valuation, foreign ownership and flows, recent filings."),
    "guide.html": ("Korea Stock Market 101 for Foreign Investors — Hours, Limits, Taxes · Worker's Terminal",
                   "Trading hours, price limits, settlement, taxes, accounts and short selling for foreign investors "
                   "in Korean stocks, plus KOSPI in USD and foreign flows."),
    "groups.html": ("Korean Chaebol Ownership Map — Samsung, SK, Hyundai, LG · Worker's Terminal",
                    "Who owns what inside Samsung, SK, Hyundai Motor, LG, Hanwha and HD Hyundai, from DART "
                    "largest-shareholder filings, plus preferred-share discounts."),
    "research.html": ("Korea Research · worker's terminal",
                      "Key Korean filings, product-by-partner trade, port volumes and ocean freight, and company profiles for overseas investors."),
    "onchain.html": ("Stocks on-chain · worker's terminal",
                     "Korean and US stock perpetuals on Hyperliquid: on-chain price vs the KRX close, open interest and funding."),
    "liquidity.html": ("Global liquidity · worker's terminal",
                       "Compare money stocks and central-bank assets across major economies."),
    "backtest.html": ("Korea–US stock backtest · worker's terminal",
                      "Test whether a US stock's regular-session move carried over to a Korean stock the next session."),
    "portfolio.html": ("Demo portfolio · worker's terminal",
                       "Track a demo or your own portfolio of Korean and US stocks in USD: value over time, cost basis, returns, currency impact and holding news."),
    "basket.html": ("Basket backtest · worker's terminal",
                    "Backtest Korean and US stocks alone or together, with historical exchange rates and buy-and-hold returns in USD."),
    "discover.html": ("Discover Korean Stocks — Themes, Value, Dividends & Foreign Flows · Worker's Terminal",
                      "Explore Korean stock collections by industry, valuation, dividends, price moves, foreign and "
                      "institutional flows and DART shareholder filings."),
    "screener.html": ("Stock screener · worker's terminal", "Filter KOSPI and KOSDAQ stocks by market cap, P/B and dividend yield."),
    "community.html": ("Korean Stock Market Community — Investor Discussions · Worker's Terminal",
                       "Discuss Korean stocks with other investors: KOSPI moves, foreign flows and DART filings. "
                       "Anyone can read; sign in with Google to post or reply."),
    "politics.html": ("Korean politics & policy · worker's terminal",
                      "Korean political and policy news that can move KOSPI, grouped by issue, with the sectors each could affect."),
    "patterns.html": ("Korean & US Stock Chart Patterns — Double Bottoms, Triangles, Cup & Handle · Worker's Terminal",
                      "Korean and US stocks that currently match 14 textbook chart patterns, found with fixed rules and ranked by "
                      "how closely each shape fits its definition. Daily candlestick charts included. Not a trading signal."),
    "investors.html": ("Investors in Korean stocks · worker's terminal",
                       "Track global managers' Korean large-holding disclosures, reported changes and original DART filings. Not a live trade feed."),
    "semiconductor-exports.html": (
        "Korea Semiconductor Exports: Latest Export Value Index Change · Worker's Terminal",
        "The latest year-over-year change in South Korea's monthly semiconductor export value index, with observation month, calculation, and the original Bank of Korea ECOS source. This is an index change, not export dollars or shipment volume."),
}
# 자바스크립트가 직접 다시 칠하는 첫 문구만 영어로(i18n.js bindStaticCopy가 한국어 원문을 열쇠로 쓰는 글은 그대로 둔다).
EN_BODY = {  # 번역표와 다르게 쓸 곳(빈 칸 채우기·검색용 제목). 화면이 열리면 각 쪽 js가 언어에 맞게 다시 쓴다
    "index.html": (('<p class="lp-sub" id="lpSub"></p>',
                    '<p class="lp-sub" id="lpSub">Foreign flows, filings and chip data — with the original sources.</p>'),),
    "groups.html": (('<h1 id="grTitle">그룹 지도</h1>', '<h1 id="grTitle" data-ko="그룹 지도">Korean business groups</h1>'),),
}

# 정적 첫 문구: 화면이 쓰는 번역표(i18n.js의 EN_COPY)로 본문 글자·aria-label·title·placeholder를 영어로 바꾼다.
# 원문은 data-ko(속성은 data-ko-<이름>)에 남겨, 한국어를 고른 사람이 언어 지정 없는 주소로 와도 i18n.js가 되돌린다.
# data-l="ko"·lang="ko" 묶음(영문 짝이 따로 있다)과 script·style 안은 건드리지 않는다.
I18N = WEB / "i18n.js"
_COPY_PAIR = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)"')
_copy: tuple[float, dict[str, str]] = (-1.0, {})


def _en_copy() -> tuple[float, dict[str, str]]:
    global _copy
    mtime = I18N.stat().st_mtime
    if _copy[0] != mtime:
        src = I18N.read_text(encoding="utf-8")
        start = src.index("const EN_COPY = {")
        block = src[start:src.index("\n};", start)]
        _copy = (mtime, {json.loads(f'"{ko}"'): json.loads(f'"{en}"') for ko, en in _COPY_PAIR.findall(block)})
    return _copy


class _EnglishBody(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    ATTRS = ("aria-label", "title", "placeholder")

    def __init__(self, html: str, copy: dict[str, str]):
        super().__init__(convert_charrefs=False)
        self.copy, self.lines = copy, [0]
        self.lines += [i + 1 for i, ch in enumerate(html) if ch == "\n"]
        self.stack: list[list] = []          # [태그, 시작 위치, 건너뛸지, 이미 data-ko를 달았는지]
        self.tags: dict[int, tuple[str, str, list[str]]] = {}  # 시작 태그 위치 → (원래 태그, 바꾼 태그, 덧붙일 속성)
        self.texts: list[tuple[int, str, str]] = []

    def _pos(self) -> int:
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def _translate(self, ko: str | None) -> str | None:
        en = self.copy.get(ko) if ko else None
        return en if en and en != ko else None

    def handle_starttag(self, tag, attrs, void=False):
        pos, orig, a = self._pos(), self.get_starttag_text(), dict(attrs)
        raw = orig
        skip = (bool(self.stack) and self.stack[-1][2]) or tag in ("script", "style", "title", "textarea") \
            or a.get("data-l") == "ko" or a.get("lang") == "ko"
        extra = []
        if not skip:
            for name in self.ATTRS:
                ko = a.get(name)
                en = self._translate(ko)
                if en and f' {name}="{ko}"' in raw:
                    raw = raw.replace(f' {name}="{ko}"', f' {name}="{escape(en, quote=True)}"', 1)
                    extra.append(f' data-ko-{name}="{escape(ko, quote=True)}"')
        self.tags[pos] = (orig, raw, extra)
        if not void and tag not in self.VOID:
            self.stack.append([tag, pos, skip, False])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, void=True)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not self.stack or self.stack[-1][2] or self.stack[-1][3]:
            return
        ko = data.strip()
        if (en := self._translate(ko)) is None:
            return
        parent = self.stack[-1]
        parent[3] = True
        self.texts.append((self._pos(), data, data.replace(ko, escape(en, quote=False), 1)))
        self.tags[parent[1]][2].append(f' data-ko="{escape(ko, quote=True)}"')

    def rewrite(self, html: str) -> str:
        self.feed(html)
        self.close()
        edits = [(pos, len(old), new) for pos, old, new in self.texts]
        for pos, (orig, raw, extra) in self.tags.items():
            if extra or raw != orig:
                cut = 2 if raw.endswith("/>") else 1
                edits.append((pos, len(orig), raw[:-cut] + "".join(extra) + raw[-cut:]))
        for pos, length, new in sorted(edits, reverse=True):
            html = html[:pos] + new + html[pos + length:]
        return html


_english_cache: dict[tuple[str, float], str] = {}


def _english_body(name: str, html: str) -> str:
    mtime, copy = _en_copy()
    key = (hashlib.sha256(html.encode()).hexdigest() + name, mtime)
    if key not in _english_cache:
        if len(_english_cache) > 64:
            _english_cache.clear()
        _english_cache[key] = _EnglishBody(html, copy).rewrite(html)
    return _english_cache[key]


def _set_meta(html: str, attr: str, value: str) -> str:
    return re.sub(rf'(<meta {attr} content=")[^"]*(")', lambda m: f"{m[1]}{value}{m[2]}", html)


# 화면 언어. 중국어(zh)는 영어 HTML을 받아 화면에서 번역표(web/i18n-zh.js)로 바꾼다(검색용 제목·설명은 영어 그대로)
LANGS = ("en", "ko", "zh")


def _page_url(name: str, lang: str | None, code: str | None = None) -> str:
    query = {}
    if name == "stock.html" and code and re.fullmatch(r"\w{6}", code):
        query["code"] = code
    if lang in LANGS:
        query["lang"] = lang
    path = "/" if name == "index.html" else f"/{name}"
    return SITE + path + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else "")


# 한국어를 고른 사람: 주소에 ?lang이 없어도 첫 HTML부터 한국어로(i18n.js가 고를 때마다 이 쿠키에 적는다).
# 검색엔진·처음 온 사람은 쿠키가 없어 지금처럼 영어. 같은 주소가 쿠키에 따라 달라지므로 Vary: Cookie
# 쿠키가 아직 없는 사람(이 기능 전에 한국어를 고른 사람)이 영어 HTML을 받으면 i18n.js가 다시 칠할 때까지 잠깐 가린다.
# 그 사이 쿠키도 적어 다음부터는 서버가 바로 한국어로 준다. 스크립트가 실패해도 1.5초 뒤엔 보인다
LANG_GUARD = ('<style>html.lang-swap body{visibility:hidden}</style>\n'
              '<script>(function(){try{var d=document.documentElement,q=new URLSearchParams(location.search).get("lang"),'
              's=localStorage.getItem("pt.lang"),k=function(x){return x==="en"||x==="ko"||x==="zh"},c=k(q)?q:k(s)?s:null,l=c||"en";'
              'if(c)document.cookie="pt_lang="+c+";path=/;max-age=31536000;samesite=lax";'
              'if(l!==d.lang.slice(0,2)){d.classList.add("lang-swap");setTimeout(function(){d.classList.remove("lang-swap")},1500)}'
              '}catch(e){}})();</script>')


def localize(html: str, name: str, lang: str | None, code: str | None = None, pref: str | None = None) -> str:
    """lang = 주소의 ?lang(정식 주소·hreflang에 쓴다), pref = 쿠키에 기억한 언어(주소에 lang이 없을 때만 본문 언어를 정한다)."""
    zh = f'<script>window.PT_ZH_SRC="i18n-zh.js?v={_ver("i18n-zh.js") or ""}"</script>'
    if "i18n.js" in html:
        html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + LANG_GUARD + "\n" + zh, 1)
    elif "PT_ZH_SRC" in html:  # i18n.js 없이 번역표만 쓰는 쪽(개인정보처리방침)
        html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + zh, 1)
    if name not in EN_META:
        return html
    shown = lang if lang in LANGS else pref if pref in LANGS else None
    if shown != "ko":
        title, desc = (escape(x, quote=True) for x in EN_META[name])
        html = html.replace('<html lang="ko">', '<html lang="en">', 1)
        html = re.sub(r"<title>.*?</title>", lambda _: f"<title>{title}</title>", html, count=1)
        for attr in ('name="description"', 'property="og:description"'):
            html = _set_meta(html, attr, desc)
        html = _set_meta(html, 'property="og:title"', title)
        for ko, en in EN_BODY.get(name, ()):
            html = html.replace(ko, en, 1)
        html = _english_body(name, html)
    url = escape(_page_url(name, lang, code), quote=True)
    alts = "".join(f'<link rel="alternate" hreflang="{hl}" href="{escape(_page_url(name, q, code), quote=True)}">\n'
                   for hl, q in (("en", "en"), ("ko", "ko"), ("x-default", None)))
    locale = "ko_KR" if shown == "ko" else "en_US"
    head = (f'<link rel="canonical" href="{url}">\n{alts}<meta property="og:url" content="{url}">\n'
            f'<meta property="og:locale" content="{locale}">\n')
    return html.replace("</head>", head + "</head>", 1)


def _stock_name(code: str) -> tuple[str, str | None] | None:
    """공유 링크 미리보기용 종목 이름. 네트워크 없이 리서치 종목 목록(코스피·코스닥 전체)에서만 찾는다."""
    for row in (RS.snapshot("companies") or {}).get("rows") or []:
        if row.get("code") == code and row.get("name"):
            return row["name"], N.en(row["name"])
    return None


def stock_meta(html: str, code: str | None, lang: str | None) -> str:
    """stock.html?code=…를 메신저·X에 붙였을 때 미리보기 제목이 종목 이름이 되게(자바스크립트를 안 돌리는 수집기용)."""
    found = _stock_name(code) if code and len(code) == 6 and WL.KR_CODE.match(code) else None
    if not found:
        return html
    ko, en = found
    label = f"{en or ko} ({code}) · Korean stock" if lang != "ko" else f"{ko}({code})"
    title = escape(f"{label} · worker's terminal", quote=True)
    html = re.sub(r"<title>.*?</title>", lambda _: f"<title>{title}</title>", html, count=1)
    html = re.sub(r'(<meta property="og:title" content=")[^"]*(")', lambda m: f"{m[1]}{title}{m[2]}", html)
    if lang != "ko":  # 해외 검색어("Samsung Electronics stock price in USD")에 맞는 종목별 설명
        name = en or ko
        desc = escape(f"{name} ({code}) Korean stock: share price in won and US dollars, valuation, "
                      f"foreign ownership and flows, and recent DART filings in English.", quote=True)
        for attr in ('name="description"', 'property="og:description"'):
            html = _set_meta(html, attr, desc)
    return html


STOCK_DIRECTORY_SIZE = 200


def _top_stocks(limit: int = STOCK_DIRECTORY_SIZE) -> tuple[list[dict], str | None]:
    """해외 방문자·검색엔진용 종목 목록: 리서치 종목 목록(시가총액 순)에서 앞쪽만 쓴다. 네트워크는 쓰지 않는다."""
    data = RS.snapshot("companies") or {}
    rows = [r for r in data.get("rows") or []
            if isinstance(r.get("code"), str) and WL.KR_CODE.match(r["code"]) and r.get("name")]
    return rows[:limit], data.get("through")


def _stock_href(code: str) -> str:
    return f"stock.html?code={code}&lang=en"


def stock_directory(html: str) -> str:
    rows, through = _top_stocks()
    fx = S.num(_usdkrw().get("value"))
    lines, items = [], []
    for rank, row in enumerate(rows, 1):
        code, ko = row["code"], row["name"]
        en = row.get("name_en") or N.en(ko) or ko
        cap = row.get("cap")
        cap_text = "—"
        if isinstance(cap, (int, float)) and cap > 0:
            cap_text = f"₩{cap / 10000:,.1f}tn" if cap >= 10000 else f"₩{cap / 10:,.0f}bn"
            if fx and fx > 0:
                cap_text += f" · ${cap * 1e8 / fx / 1e9:,.1f}bn"
        hold = row.get("hold")
        hold_text = f"{hold:.1f}%" if isinstance(hold, (int, float)) and math.isfinite(hold) else "—"
        href = escape(_stock_href(code), quote=True)
        korean = f' <span class="muted small" lang="ko">{escape(ko)}</span>' if en != ko else ""
        lines.append(f'<tr><td>{rank}</td><td><a href="{href}">{escape(en)}</a>{korean}</td><td>{code}</td>'
                     f'<td>{escape(str(row.get("market") or ""))}</td><td>{cap_text}</td><td>{hold_text}</td></tr>')
        items.append({"@type": "ListItem", "position": rank, "name": f"{en} ({code})",
                      "url": f"{SITE}/{_stock_href(code)}"})
    if rows:
        status = (f"Market caps as of {escape(str(through))}" if through else "Latest available market caps") + \
                 (" · USD at the latest won–dollar rate." if fx else ".") + " Source: Naver Finance, DART."
    else:
        status = "The company directory is temporarily unavailable. Please check back later."
        lines.append('<tr><td colspan="6">Directory unavailable.</td></tr>')
    jsonld = {"@context": "https://schema.org", "@type": "ItemList",
              "name": "Largest Korean stocks by market cap", "url": f"{SITE}/korean-stocks.html",
              "numberOfItems": len(items), "itemListElement": items}
    for token, value in {"__STOCKS_ROWS__": "\n".join(lines), "__STOCKS_COUNT__": str(len(rows) or ""),
                         "__STOCKS_STATUS__": status,
                         "__STOCKS_JSONLD__": json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/")}.items():
        html = html.replace(token, value)
    return html


def stock_sitemap() -> str:
    def alt(code: str, lang: str) -> str:
        href = f"{SITE}/stock.html?code={code}&amp;lang={lang}"
        return f'    <xhtml:link rel="alternate" hreflang="{lang}" href="{href}"/>\n'

    urls = []
    for row in _top_stocks()[0]:
        code = row["code"]
        for lang in ("en", "ko"):
            urls.append(f"  <url><loc>{SITE}/stock.html?code={code}&amp;lang={lang}</loc>\n"
                        f"{alt(code, 'en')}{alt(code, 'ko')}  </url>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
            + "\n".join(urls) + "\n</urlset>\n")


def _agent_response(response: JSONResponse) -> dict | None:
    if response.status_code != 200:
        return None
    return json.loads(response.body)


_agent_slots = threading.BoundedSemaphore(4)


def _agent_read(dataset: str, path: str, offset: int) -> dict:
    if not _agent_slots.acquire(blocking=False):
        raise AGENT.DataUnavailable("Data service is busy; try again later")
    try:
        return AGENT.read(dataset, path, offset, {
            "market": lambda: _agent_response(terminal()),
            "research": lambda: _agent_response(korea_research()),
            "etf": lambda: _agent_response(etf_detail()),
            "groups": lambda: _agent_response(groups()),
            "onchain": lambda: _agent_response(onchain_stocks()),
            "stock": lambda code: _agent_response(stock_page(code)),
        })
    finally:
        _agent_slots.release()


agent_mcp = AGENT.create_mcp(_agent_read)
agent_http = agent_mcp.streamable_http_app()

_agent_requests: dict[str, deque[float]] = {}
_agent_total: deque[float] = deque()
_agent_limit_lock = threading.Lock()


@app.middleware("http")
async def agent_guard(request: Request, call_next):
    if request.url.path == "/mcp" or request.url.path.startswith("/agent-data"):
        origin = request.headers.get("origin")
        if origin and origin not in ("https://workersterminal.com", "http://localhost:8787",
                                     "http://127.0.0.1:8787"):
            return JSONResponse({"error": "Origin not allowed"}, status_code=403)
        now = time.monotonic()
        client = _ip(request) or "unknown"
        with _agent_limit_lock:
            while _agent_total and _agent_total[0] <= now - 60:
                _agent_total.popleft()
            for key, hits in list(_agent_requests.items()):
                while hits and hits[0] <= now - 60:
                    hits.popleft()
                if not hits:
                    del _agent_requests[key]
            hits = _agent_requests.setdefault(client, deque())
            if len(hits) >= 30 or len(_agent_total) >= 120:
                if not hits:
                    del _agent_requests[client]
                return JSONResponse({"error": "Rate limit exceeded"}, status_code=429,
                                    headers={"Retry-After": "60"})
            hits.append(now)
            _agent_total.append(now)
    return await call_next(request)


@app.get("/agent-data", include_in_schema=False)
def agent_data_index() -> HTMLResponse:
    links = "".join(f'<li><a href="{escape(AGENT.citation_url(name), quote=True)}">{escape(name)}</a></li>'
                    for name in sorted(AGENT.enabled()))
    availability = "" if links else "<p>No datasets are currently enabled for redistribution.</p>"
    return HTMLResponse('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                        '<title>Market data for agents · Workers Terminal</title></head><body><main>'
                        '<h1>Market data for agents</h1>'
                        '<p>Snapshots are updated and may be delayed. Check dates, units and sources before citing.</p>'
                        f'{availability}<ul>{links}</ul><p><a href="/guide.html?lang=en">Korea market guide</a></p>'
                        '</main></body></html>', headers={"Cache-Control": "no-store"})


@app.get("/agent-data/{dataset}", include_in_schema=False)
def agent_data_page(dataset: str, path: str = Query("", max_length=1024),
                    offset: int = Query(0, ge=0)) -> HTMLResponse:
    try:
        result = _agent_read(dataset, path, offset)
    except AGENT.DataUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    return HTMLResponse(AGENT.html(result), headers={"Cache-Control": "no-store"})


app.router.routes.extend(agent_http.routes)


# 광고(구글 애드센스): 저장소 맨 위 ads.json. 값이 없으면 광고 코드를 전혀 내보내지 않는다.
# 광고는 대시보드(index.html) 맨 아래 한 칸뿐이라 그 쪽에만 넣는다. 스크립트는 web/ads.js가 칸이 보일 때만 불러온다
# (회사용 화면·토스 미니앱·첫 소개 화면에선 안 불러온다). 계정 확인은 메타 태그와 /ads.txt로 한다
ADS_FILE = S.ROOT / "ads.json"
_ads: tuple[float, dict] = (-1.0, {})


def ads_config() -> dict:
    global _ads
    try:
        mtime = ADS_FILE.stat().st_mtime
    except OSError:
        return {}
    if _ads[0] != mtime:
        try:
            raw = json.loads(ADS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        client = str(raw.get("client") or "").strip()
        slot = str(raw.get("slot") or "").strip()
        conf = {}
        if re.fullmatch(r"ca-pub-\d{10,20}", client):
            conf["client"] = client
            if re.fullmatch(r"\d{6,20}", slot):
                conf["slot"] = slot
        _ads = (mtime, conf)
    return _ads[1]


def _ads_head(html: str) -> str:
    conf = ads_config()
    if not conf:
        return html
    head = f'<meta name="google-adsense-account" content="{conf["client"]}">\n'
    if conf.get("slot"):
        head += f'<script>window.PT_ADS={json.dumps(conf)};</script>\n'
    return html.replace("</head>", head + "</head>", 1)


@app.get("/ads.txt", include_in_schema=False)
def ads_txt() -> Response:
    conf = ads_config()
    if not conf:
        raise HTTPException(404)
    line = f'google.com, {conf["client"].removeprefix("ca-")}, DIRECT, f08c47fec0942fa0\n'
    return Response(line, media_type="text/plain", headers={"Cache-Control": "public, max-age=3600"})


def page_html(name: str, lang: str | None = None, code: str | None = None, pref: str | None = None) -> str:
    html = (WEB / name).read_text(encoding="utf-8")
    if name == "semiconductor-exports.html":
        metric = (state.get("life") or {}).get("semiconductor_exports")
        month = metric.get("as_of") if isinstance(metric, dict) else None
        change = metric.get("change_pct") if isinstance(metric, dict) else None
        valid_month = isinstance(month, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month)
        try:
            change = float(change)
            valid_change = math.isfinite(change)
        except (TypeError, ValueError):
            valid_change = False
        if valid_month and valid_change:
            month_text = month
            change_text = f"{change:+.1f}%"
            errors = (state.get("life") or {}).get("errors") or []
            status = ("새 자료를 가져오지 못해 마지막 관측값을 표시합니다."
                      if any(str(error).startswith("반도체 수출금액지수:") for error in errors)
                      else "최신 월별 관측값입니다. 이후 수정될 수 있습니다.")
        else:
            month_text, change_text = "—", "자료를 사용할 수 없습니다."
            status = "현재 월별 관측값을 사용할 수 없습니다."
        for token, value in {
            "__SEMI_MONTH_ISO__": month if valid_month else "",
            "__SEMI_MONTH__": month_text,
            "__SEMI_CHANGE__": change_text,
            "__SEMI_STATUS__": status,
        }.items():
            html = html.replace(token, escape(value, quote=True))
    if name == "korean-stocks.html":
        html = stock_directory(html)
    html = localize(html, name, lang, code, pref)
    if name == "index.html":
        html = _ads_head(html)
    if name == "stock.html":
        html = stock_meta(html, code, lang if lang in LANGS else pref)
    return ASSET.sub(lambda m: f'{m[1]}="{m[2]}?v={v}"' if (v := _ver(m[2])) else m[0], html)


HTML_HEADERS = {"Cache-Control": "no-cache", "Vary": "Cookie"}


@app.get("/", include_in_schema=False)
def home(lang: str | None = None, pt_lang: str | None = Cookie(None)) -> HTMLResponse:
    return HTMLResponse(page_html("index.html", lang, pref=pt_lang), headers=HTML_HEADERS)


@app.get("/sitemap-stocks.xml", include_in_schema=False)
def sitemap_stocks() -> Response:
    return Response(stock_sitemap(), media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/{page}.html", include_in_schema=False)
def page(page: str, lang: str | None = None, code: str | None = None,
         pt_lang: str | None = Cookie(None)) -> HTMLResponse:
    if not re.fullmatch(r"[\w-]+", page) or not (WEB / f"{page}.html").is_file():
        raise HTTPException(404)
    return HTMLResponse(page_html(f"{page}.html", lang, code, pt_lang), headers=HTML_HEADERS)


# .html을 뺀 화면 주소(community, discover/ …). 정식 주소는 sitemap·안쪽 링크·공유 주소가 쓰는 .html이라
# 200으로 똑같은 화면을 한 번 더 내주지 않고 그쪽으로 301을 준다.
CLEAN_PAGE = re.compile(r"/([\w-]+)/?")
# 화면 파일이 없는 메뉴(왓치리스트·대시보드)는 대시보드 안의 그 보기로 넘긴다.
CLEAN_ALIASES = {"watchlist": "/?view=watchlist", "dashboard": "/"}


class FreshStatic(StaticFiles):
    """화면 파일(html·js·css)을 브라우저가 고친 줄 모르고 예전 것을 쓰지 않게, 열 때마다 바뀌었는지 묻게 한다(안 바뀌면 304).

    `.html`을 뺀 화면 주소(`/community`, `/community/`)는 있는 화면일 때만 `community.html`로 넘긴다.
    이 mount는 마지막에 붙어 `/api/…`·`/agent-data`·`/{page}.html` 라우트가 먼저 처리하므로 그쪽은 건드리지 않고,
    화면이 아닌 파일(style.css·app.js·sitemap.xml)도 그대로 둔다.
    """

    async def get_response(self, path, scope):
        if clean := CLEAN_PAGE.fullmatch(scope["path"]):
            name = clean[1]
            target = f"/{name}.html" if (WEB / f"{name}.html").is_file() else CLEAN_ALIASES.get(name)
            if target:
                if query := scope.get("query_string"):  # ?lang=ko, ?code=005930 을 그대로 들고 간다
                    target = f"{target}{'&' if '?' in target else '?'}{query.decode('latin-1')}"
                return RedirectResponse(target, status_code=301)
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/", FreshStatic(directory=S.ROOT / "web", html=True), name="web")
