"""출퇴근 3분 브리핑 터미널 서버.

    .venv/bin/uvicorn server:app --port 8787

갱신 주기는 기획서(docs/PLAN.md 4장) 그대로다.
- 지수·환율·히트맵·수급: 1분마다. 접속자가 몇 명이든 바깥 API는 서버만 부른다.
- 뉴스: 30분마다(브리핑 모드가 바뀌면 바로). 해외 핵심 기사도 30분마다.
- AI 3줄 브리핑·시장 날씨: 06:30 · 12:00 · 15:50 정기 + 장중 급변 때(코스피·코스닥 ±1.5%, 외국인 5,000억 원).
"""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from terminal import briefing as B
from terminal import build
from terminal import sources as S
from terminal import world as W

log = logging.getLogger("terminal.server")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

QUOTES_EVERY = 60
NEWS_EVERY = 30 * 60
STORE = S.ROOT / "data" / "cache" / "briefing.json"  # 서버를 다시 켜도 마지막 브리핑을 이어 쓴다

state: dict = {"market": None, "items": [], "news_at": None, "news_mode": None, "brief": None, "fired": set(), "world": None}


def _load_brief() -> None:
    try:
        state["brief"] = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state["brief"] = None


def _save_brief(b: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")


def tick(now: datetime) -> None:
    market = S.collect_market()
    if not market["indices"] and state["market"]:
        log.warning("시세를 하나도 못 받음, 직전 값 유지: %s", market["errors"])
        return
    state["market"] = market
    mode = B.mode_for(now, build.kr_last_trade_day(market))

    stale = not state["news_at"] or (now - datetime.fromisoformat(state["news_at"])).total_seconds() >= NEWS_EVERY
    if stale or state["news_mode"] != mode:
        try:
            state["items"] = S.news(mode)
            state["news_at"], state["news_mode"] = now.isoformat(timespec="seconds"), mode
        except Exception as e:
            log.warning("뉴스 수집 실패, 직전 뉴스 유지: %s", e)

    w = state["world"]
    if not w or (now - datetime.fromisoformat(w["at"])).total_seconds() >= NEWS_EVERY:
        try:
            fresh = W.world_top(now)
            if fresh["articles"] or not w:
                state["world"] = fresh
            log.info("해외 기사 %d건(%s) %s", len(fresh["articles"]), fresh["by"], fresh["errors"] or "")
        except Exception as e:
            log.warning("해외 기사 수집 실패, 직전 목록 유지: %s", e)

    marks = B.surge_marks(market, now.date().isoformat())
    new_marks = {k: v for k, v in marks.items() if k not in state["fired"]}
    state["fired"].update(marks)

    brief = state["brief"]
    reason = None
    if not brief or brief.get("slot") != B.current_slot(now) or brief.get("mode") != mode:
        reason = "정기"
    elif mode == "LIVE" and new_marks:
        reason = "긴급 · " + " · ".join(new_marks.values())
    if reason:
        b = B.make_briefing(mode, market, state["items"], now, reason)
        state["brief"] = b
        _save_brief(b)
        log.info("브리핑 생성(%s, %s): %s", b["by"], reason, b["label"])


async def loop() -> None:
    while True:
        try:
            await asyncio.to_thread(tick, S.now_kst())
        except Exception:
            log.exception("갱신 실패")
        await asyncio.sleep(QUOTES_EVERY)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _load_brief()
    task = asyncio.create_task(loop())
    yield
    task.cancel()


app = FastAPI(title="people terminal", lifespan=lifespan)


@app.get("/api/terminal")
def terminal() -> JSONResponse:
    if not state["market"] or not state["brief"]:
        return JSONResponse({"error": "첫 데이터를 모으는 중입니다. 잠시 뒤 다시 열어 주세요."}, status_code=503)
    data = build.assemble(state["market"], state["items"], state["brief"], S.now_kst(), state["news_at"],
                          state["world"])
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health() -> dict:
    m = state["market"] or {}
    return {"quotes": m.get("fetched_at"), "news": state["news_at"],
            "briefing": (state["brief"] or {}).get("at"), "world": (state["world"] or {}).get("at"),
            "errors": m.get("errors", [])}


app.mount("/", StaticFiles(directory=S.ROOT / "web", html=True), name="web")
