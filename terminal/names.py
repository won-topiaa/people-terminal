"""종목·ETF의 영어 이름(영어 화면용).

- 미국 종목: 네이버가 주는 영어 이름(stockNameEng)에서 Inc.·Corporation 같은 꼬리를 뗀다. 몇 곳은 흔히 부르는 짧은 이름.
- 국내 종목: 코스피 대형주는 SEED(손으로 적음). 그 밖(ETF 포함)은 CACHE/names_en.json — 공개 서버가 화면 목록
  (시총 상위·ETF)에 나온 이름만 모아 Gemini에 한 번에 묻고 적어 둔다. 사용자가 검색창에 친 말은 묻지 않는다
  (아무 글이나 AI에 보내 요금이 늘지 않게).
- 모르는 이름은 None → 화면은 한국어 이름 그대로.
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

log = logging.getLogger("terminal.names")

PATH = S.CACHE / "names_en.json"
BATCH = 80              # 한 번에 묻는 이름 수
EVERY = 10 * 60         # 묻고 난 뒤 다음 묻기까지(새 이름이 조금씩 생겨도 자주 부르지 않게)
RETRY = 30 * 60         # 실패하면
HANGUL = re.compile(r"[가-힣ㄱ-ㆎ]")

SEED = {
    # 코스피 시가총액 상위(2026-12)와 실적 일정의 국내 회사. 회사가 쓰는 영어 이름
    "삼성전자": "Samsung Electronics", "SK하이닉스": "SK hynix", "SK스퀘어": "SK Square",
    "LG에너지솔루션": "LG Energy Solution", "삼성전기": "Samsung Electro-Mechanics", "삼성바이오로직스": "Samsung Biologics",
    "현대차": "Hyundai Motor", "삼성생명": "Samsung Life Insurance", "KB금융": "KB Financial Group", "셀트리온": "Celltrion",
    "삼성물산": "Samsung C&T", "신한지주": "Shinhan Financial Group", "기아": "Kia", "삼성SDI": "Samsung SDI",
    "한화에어로스페이스": "Hanwha Aerospace", "하나금융지주": "Hana Financial Group", "두산에너빌리티": "Doosan Enerbility",
    "현대모비스": "Hyundai Mobis", "HD현대중공업": "HD Hyundai Heavy Industries", "네이버": "NAVER", "NAVER": "NAVER",
    "카카오": "Kakao", "LG전자": "LG Electronics", "LG화학": "LG Chem", "POSCO홀딩스": "POSCO Holdings",
    "삼성화재": "Samsung Fire & Marine Insurance", "삼성중공업": "Samsung Heavy Industries", "한국전력": "KEPCO",
    "고려아연": "Korea Zinc", "메리츠금융지주": "Meritz Financial Group", "HMM": "HMM", "우리금융지주": "Woori Financial Group",
    "기업은행": "Industrial Bank of Korea", "크래프톤": "Krafton", "SK이노베이션": "SK Innovation", "SK": "SK Inc.",
    "SK텔레콤": "SK Telecom", "KT": "KT", "KT&G": "KT&G", "LG": "LG Corp.", "한화오션": "Hanwha Ocean",
    "HD한국조선해양": "HD Korea Shipbuilding & Offshore Engineering", "HD현대일렉트릭": "HD Hyundai Electric",
    "HD현대": "HD Hyundai", "한국항공우주": "Korea Aerospace Industries", "현대로템": "Hyundai Rotem",
    "LS ELECTRIC": "LS Electric", "효성중공업": "Hyosung Heavy Industries", "삼성에스디에스": "Samsung SDS",
    "포스코퓨처엠": "POSCO Future M", "에코프로비엠": "EcoPro BM", "에코프로": "EcoPro", "알테오젠": "Alteogen",
    "아모레퍼시픽": "Amorepacific", "한미반도체": "Hanmi Semiconductor", "삼양식품": "Samyang Foods",
    "한화시스템": "Hanwha Systems", "미래에셋증권": "Mirae Asset Securities", "한국금융지주": "Korea Investment Holdings",
    "키움증권": "Kiwoom Securities", "삼성증권": "Samsung Securities", "대한항공": "Korean Air", "하이브": "HYBE",
    "LG유플러스": "LG Uplus", "카카오뱅크": "KakaoBank", "두산": "Doosan", "한화": "Hanwha Corp.",
    "현대글로비스": "Hyundai Glovis", "S-Oil": "S-Oil", "LS": "LS Corp.", "한국가스공사": "KOGAS",
    # 테마 지도·그룹 지도 종목(2026-12)
    "이수페타시스": "ISU Petasys", "리노공업": "Leeno Industrial", "LIG디펜스앤에어로스페이스": "LIG Defense & Aerospace",
    "LIG넥스원": "LIG Nex1", "한전기술": "KEPCO E&C", "에이피알": "APR", "코스맥스": "Cosmax", "한국콜마": "Kolmar Korea",
    "실리콘투": "Silicon2", "JYP Ent.": "JYP Entertainment", "에스엠": "SM Entertainment", "유한양행": "Yuhan",
    "현대제철": "Hyundai Steel", "한화생명": "Hanwha Life Insurance", "LG디스플레이": "LG Display", "삼성E&A": "Samsung E&A",
    "LG생활건강": "LG H&H", "엔씨소프트": "NCSOFT", "넷마블": "Netmarble",
}
# 미국: 네이버 영어 이름보다 짧고 흔한 이름(티커 → 이름)
US_SHORT = {"GOOGL": "Alphabet", "GOOG": "Alphabet", "AMZN": "Amazon", "META": "Meta", "SPCX": "SpaceX",
            "TSM": "TSMC", "XOM": "ExxonMobil", "GE": "GE Aerospace", "BRK B": "Berkshire Hathaway",
            "BRK A": "Berkshire Hathaway", "PG": "Procter & Gamble", "AMD": "AMD"}
_TAIL = re.compile(r"(,?\s+(Inc\.?|Incorporated|Corporation|Corp\.?|Co\.?|Company|Limited|Ltd\.?|PBC|plc|PLC|N\.V\.|S\.A\.|AG|SE))+$")

_lock = threading.Lock()
_known: dict[str, str] | None = None   # 한국어 이름 → 영어 이름(SEED 제외, 파일에 적는 것)
_pending: set[str] = set()
_skipped: set[str] = set()              # 물었는데 답이 없던 이름(서버를 다시 켤 때까지 다시 묻지 않는다)
_running = False
_next = 0.0                             # time.monotonic() 기준 다음에 물어도 되는 때


def us_name(eng: str | None, symbol: str | None = None) -> str | None:
    """'Meta Platforms  Inc.' → 'Meta'(짧은 이름) · 'Micron Technology  Inc.' → 'Micron Technology'."""
    if symbol and symbol in US_SHORT:
        return US_SHORT[symbol]
    if not eng:
        return None
    s = re.sub(r"\s+", " ", eng).strip()
    s = re.sub(r"\s+(ADR|Class [A-Z])$", "", s)
    s = re.sub(r"\s+(ADR|Class [A-Z])$", "", s)
    s = re.sub(r"\s+(and|&)\s+(Company|Co\.?)(\s+Inc\.?)?$", "", s)
    s = _TAIL.sub("", s)
    s = re.sub(r"^The\s+", "", s)
    return s or None


def _load() -> dict[str, str]:
    global _known
    if _known is None:
        try:
            d = json.loads(PATH.read_text(encoding="utf-8"))
            _known = {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str)}
        except (OSError, ValueError, AttributeError):
            _known = {}
    return _known


def en(ko: str | None) -> str | None:
    """한국어 이름의 영어 이름. 모르면 None. 이미 한글이 없는 이름(KODEX 200, ASML)은 그대로."""
    if not ko:
        return None
    if ko in SEED:  # 'SK' → 'SK Inc.'처럼 한글 없는 이름도 회사 이름으로
        return SEED[ko]
    if not HANGUL.search(ko):
        return ko
    with _lock:
        return _load().get(ko)


def remember(ko: str | None, eng: str | None) -> None:
    """확실한 짝(미국 종목의 네이버 영어 이름)을 적어 둔다. 검색 결과·관심 종목에도 쓰이게."""
    if not ko or not eng or not HANGUL.search(ko) or HANGUL.search(eng):
        return
    with _lock:
        k = _load()
        if k.get(ko) == eng:
            return
        k[ko] = eng
        _pending.discard(ko)
        _save_locked()


def want(names: Iterable[str | None]) -> None:
    """화면 목록(시총 상위·ETF)에 나온 이름 중 모르는 것을 물을 목록에 넣는다."""
    with _lock:
        k = _load()
        for n in names:
            if n and HANGUL.search(n) and n not in SEED and n not in k and n not in _skipped:
                _pending.add(n)


def _save_locked() -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(PATH.name + ".tmp")
    tmp.write_text(json.dumps(_known, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.replace(tmp, PATH)


class NamePair(BaseModel):
    ko: str = Field(description="입력에 있던 한국어 이름 그대로")
    en: str = Field(description="영어 이름")


class NameList(BaseModel):
    names: List[NamePair]


def _ask(batch: list[str]) -> dict[str, str]:
    prompt = (
        "Translate these Korean stock and ETF names into the English names used by the issuer or the Korea Exchange.\n"
        "- Companies: the company's official English name without legal suffixes (삼성전기 → Samsung Electro-Mechanics).\n"
        "- ETFs: keep the brand prefix exactly (KODEX, TIGER, ACE, SOL, RISE, PLUS, HANARO, KoAct, TIME, 1Q, WON …), "
        "keep tickers, numbers and Latin letters, translate the Korean words (KODEX 미국반도체 → KODEX US Semiconductors, "
        "TIGER 미국S&P500 → TIGER US S&P500, 합성 → Synthetic, 액티브 → Active, 커버드콜 → Covered Call, (H) stays).\n"
        "- Answer in English only, no Korean characters. Return every input exactly once with its original Korean in 'ko'.\n\n"
        + "\n".join(batch)
    )
    out = ai.structured(prompt, NameList)
    got = {}
    for p in (out.names if out else []):
        ko, eng = p.ko.strip(), re.sub(r"\s+", " ", p.en).strip()
        if ko in batch and eng and len(eng) <= 90 and not HANGUL.search(eng):
            got[ko] = eng
    return got


def refresh_soon() -> None:
    """물을 이름이 있고 AI가 켜져 있으면 뒤에서 한 묶음 묻는다(1분 갱신을 기다리게 하지 않는다)."""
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
                _skipped.update(n for n in batch if n not in got)  # 답이 빠진 이름은 한국어로 둔다
                if got:
                    _save_locked()
            log.info("영어 이름 %d/%d개 받음", len(got), len(batch))
            if len(_pending):
                wait = 60  # 남은 묶음은 곧 이어서
        except Exception as e:
            wait = RETRY
            log.warning("영어 이름 묻기 실패: %s", type(e).__name__)
        finally:
            with _lock:
                _running = False
                _next = time.monotonic() + wait
    threading.Thread(target=run, name="names", daemon=True).start()
