"""한국어 기사 제목·언론사 이름의 영어판(영어 화면용).

names.py와 같은 방식: 화면에 나온 것(브리핑 입력 기사, 정치 이슈 원문 기사, 보유 종목 공시 제목)만 모아
뒤에서 한 묶음씩 Gemini에 묻고 CACHE/headlines_en.json에 적어 둔다. 사용자가 적은 글은 묻지 않는다.
모르는 제목은 None → 영어 화면은 한국어 제목 대신 '한국어 기사'와 영어 언론사 이름만 보인다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Iterable, List

from pydantic import BaseModel, Field

from . import ai
from . import sources as S

log = logging.getLogger("terminal.headlines_en")

PATH = S.CACHE / "headlines_en.json"
BATCH = 60              # 한 번에 묻는 제목 수
EVERY = 5 * 60          # 묻고 난 뒤 다음 묻기까지
RETRY = 10 * 60         # 실패하면(성공하면 원래 주기)
KEEP = 3000             # 파일에 남기는 수(오래된 것부터 버림)
MAX_LEN = 300
HANGUL = re.compile(r"[가-힣ㄱ-ㆎ]")

# 언론사가 쓰는 영어 이름. 여기 없으면 이름 속 로마자(폴리뉴스 Polinews → Polinews), 그래도 없으면 AI 번역
SOURCE_EN = {
    "연합뉴스": "Yonhap", "연합뉴스TV": "Yonhap News TV", "연합인포맥스": "Yonhap Infomax", "매일경제": "Maeil Business",
    "매경이코노미": "Maekyung Economy", "한국경제": "Korea Economic Daily", "한국경제TV": "Korea Economic TV",
    "서울경제": "Seoul Economic Daily", "머니투데이": "Money Today", "아시아경제": "Asia Economy", "이데일리": "Edaily",
    "뉴스1": "News1", "뉴시스": "Newsis", "조선일보": "Chosun Ilbo", "조선비즈": "Chosunbiz", "Chosunbiz": "Chosunbiz",
    "중앙일보": "JoongAng Ilbo", "동아일보": "Dong-A Ilbo", "주간동아": "Weekly Donga", "한겨레": "Hankyoreh",
    "경향신문": "Kyunghyang Shinmun", "파이낸셜뉴스": "Financial News", "헤럴드경제": "Herald Economy",
    "KBS": "KBS", "KBS 뉴스": "KBS", "MBC 뉴스": "MBC", "MBC": "MBC", "SBS 뉴스": "SBS", "SBS": "SBS", "SBS Biz": "SBS Biz",
    "YTN": "YTN", "JTBC": "JTBC", "MBN": "MBN", "TV조선": "TV Chosun", "채널A": "Channel A", "뉴스핌": "Newspim",
    "로이터": "Reuters", "블룸버그": "Bloomberg", "데일리안": "Dailian", "디지털데일리": "Digital Daily", "블로터": "Bloter",
    "전자신문": "Electronic Times", "디지털타임스": "Digital Times", "지디넷코리아": "ZDNet Korea", "이투데이": "Etoday",
    "아주경제": "Aju Business Daily", "비즈니스포스트": "Business Post", "더벨": "thebell", "한국일보": "Hankook Ilbo",
    "국민일보": "Kukmin Ilbo", "세계일보": "Segye Ilbo", "서울신문": "Seoul Shinmun", "문화일보": "Munhwa Ilbo",
    "아시아투데이": "Asia Today", "노컷뉴스": "CBS Nocut News", "오마이뉴스": "OhmyNews", "프레시안": "Pressian",
    "시사저널": "Sisa Journal", "글로벌이코노믹": "Global Economic", "에너지경제": "Energy Economy", "뉴데일리": "New Daily",
}

_lock = threading.Lock()
_known: dict[str, str] | None = None
_pending: set[str] = set()
_skipped: set[str] = set()
_running = False
_next = 0.0


def _load() -> dict[str, str]:
    global _known
    if _known is None:
        try:
            raw = json.loads(PATH.read_text(encoding="utf-8"))
            _known = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            _known = {}
    return _known


def en(ko: str | None) -> str | None:
    if not ko:
        return None
    if not HANGUL.search(ko):
        return ko
    with _lock:
        return _load().get(ko)


def source_en(name: str | None) -> str | None:
    """언론사 이름의 영어판. 모르면 None."""
    if not name:
        return None
    name = name.strip()
    if name in SOURCE_EN:
        return SOURCE_EN[name]
    if not HANGUL.search(name):
        return name
    latin = re.sub(r"\s+", " ", HANGUL.sub(" ", name)).strip(" ·-()[]")
    if re.search(r"[A-Za-z]{2,}", latin):
        return latin
    return en(name)


def label(item: dict) -> dict:
    """기사 한 건(title·source …)에 title_en·source_en을 붙인 새 dict."""
    return {**item, "title_en": en(item.get("title")), "source_en": source_en(item.get("source"))}


def want(texts: Iterable[str | None]) -> None:
    """화면에 나온 한국어 제목·언론사 이름 중 모르는 것을 물을 목록에 넣는다."""
    texts = list(texts)
    with _lock:
        known = _load()
        for x in texts:
            x = (x or "").strip()
            if x and len(x) <= MAX_LEN and HANGUL.search(x) and x not in SOURCE_EN and x not in known and x not in _skipped:
                _pending.add(x)


def want_sources(names: Iterable[str | None]) -> None:
    want([n for n in names if n and source_en(n) is None])  # 목록을 먼저 만든다(want가 잡은 잠금 안에서 en을 부르지 않게)


def _save_locked() -> None:
    known = _load()
    if len(known) > KEEP:
        for k in list(known)[: len(known) - KEEP]:
            del known[k]
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PATH)


class Pair(BaseModel):
    ko: str = Field(description="입력에 있던 한국어 그대로")
    en: str = Field(description="영어판")


class PairList(BaseModel):
    items: List[Pair]


def _ask(batch: list[str]) -> dict[str, str]:
    prompt = (
        "Translate each Korean line into English for an English-language markets site.\n"
        "- News headlines: a concise, natural English headline as a newswire would write it. Translate only what is there; "
        "do not add facts, context or opinions. Use common English spellings for people, companies (삼성전자 → Samsung Electronics, "
        "SK하이닉스 → SK hynix, 현대차 → Hyundai Motor) and places. Keep numbers and units.\n"
        "- Short items that are news outlet names: the outlet's own English or romanized name (재경일보 → Jaekyung Ilbo).\n"
        "- Korean regulatory filing titles: the usual English filing title (기업가치제고계획 → Corporate value-up plan).\n"
        "- Answer in English only, no Korean characters. Return every input exactly once with its original Korean in 'ko'.\n\n"
        + "\n".join(batch)
    )
    out = ai.structured(prompt, PairList)
    got = {}
    for p in (out.items if out else []):
        ko, eng = p.ko.strip(), re.sub(r"\s+", " ", p.en).strip()
        if ko in batch and eng and len(eng) <= MAX_LEN and not HANGUL.search(eng):
            got[ko] = eng
    return got


def refresh_soon() -> None:
    """물을 것이 있고 AI가 켜져 있으면 뒤에서 한 묶음 묻는다(1분 갱신을 기다리게 하지 않는다)."""
    global _running, _next
    if not ai.enabled():
        return
    with _lock:
        if _running or not _pending or time.monotonic() < _next:
            return
        batch = sorted(_pending)[:BATCH]
        _running = True

    def run():
        global _running, _next
        wait = EVERY
        try:
            got = _ask(batch)
            with _lock:
                _load().update(got)
                _pending.difference_update(batch)
                if len(_skipped) > KEEP:
                    _skipped.clear()
                _skipped.update(x for x in batch if x not in got)  # 답이 빠진 것은 다시 묻지 않는다
                if got:
                    _save_locked()
            log.info("영어 제목 %d/%d개 받음", len(got), len(batch))
            if _pending:
                wait = 60  # 남은 묶음은 곧 이어서
        except Exception as e:
            wait = RETRY
            log.warning("영어 제목 묻기 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
                _next = time.monotonic() + wait
    threading.Thread(target=run, name="headlines_en", daemon=True).start()
