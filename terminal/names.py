"""종목·ETF의 영어 이름(영어 화면용).

- 미국 종목: 네이버가 주는 영어 이름(stockNameEng)에서 Inc.·Corporation 같은 꼬리를 뗀다. 몇 곳은 흔히 부르는 짧은 이름.
- 국내 종목: 코스피 대형주는 SEED(손으로 적음). 그 밖 상장사는 DART 회사 목록(corpCode.xml)의 공식 영문 이름
  (official — 종목 목록을 새로 받을 때 research가 채운다. 우선주는 보통주 이름 + Pref).
  그래도 없는 이름(ETF 등)은 CACHE/names_en.json — 공개 서버가 화면 목록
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
RETRY = 10 * 60         # 실패하면(성공하면 원래 주기)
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

_ACRONYMS = {"POSCO", "NAVER", "HYBE", "KEPCO", "KOGAS", "NCSOFT"}
_SMALL = {"AND": "and", "OF": "of", "THE": "the", "FOR": "for"}
_LEGAL = re.compile(r"(?:[\s,.]+(?:co\s*\.?\s*,?\s*\.?\s*ltd|company(?:\s+(?:limited|ltd))?|co|corp|corporation|inc|incorporated"
                    r"|ltd|limited|plc)\.?)+\s*$", re.I)
# 띄어쓰기 없이 붙은 꼬리('OSCOTECInc.' · 'SeoulAuctionCo.Ltd'). 대문자 꼬리는 소문자 뒤에서만(ESCO·SAMCO는 이름)
_GLUED = re.compile(r"(?:(?<=[A-Za-z0-9])(?:Co\.?,?\s*Ltd|Corporation|Corp|Inc|Co|Ltd)|(?<=[a-z])(?:CO\.?,?\s*LTD|CORP|INC|CO|LTD))\.?$")
_CAMEL = re.compile(r"([A-Z][a-z]{3,})(?=[A-Z][a-z]{3,})")
_PREF = re.compile(r"(\d)?우([A-Z])?(\(전환\))?$")

_lock = threading.Lock()
_official: dict[str, str] = {}          # 한국어 종목명 → DART 공식 영문 이름(종목 목록에서)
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


def official_name(raw: str | None) -> str | None:
    """DART 영문 회사명 → 화면용: 법인 꼬리를 떼고, 전부 대문자인 단어는 첫 글자만 대문자로(약어·짧은 단어는 그대로).
    'SAMSUNG ELECTRONICS CO,.LTD' → 'Samsung Electronics' · 'SK hynix Inc.' → 'SK hynix' · 'POSCO INTERNATIONAL' → 'POSCO International'."""
    s = re.sub(r"\s+", " ", raw or "").strip(" ,.;")
    for _ in range(3):
        s = _GLUED.sub("", _LEGAL.sub("", s)).strip(" ,.;")
    s = _CAMEL.sub(r"\1 ", s)  # 'SeoulAuction' → 'Seoul Auction'
    if not s or HANGUL.search(s):
        return None

    def word(i, w):
        if not w.isupper() or re.search(r"\d", w):
            return w
        if i and w in _SMALL:
            return _SMALL[w]
        return re.sub(r"[A-Z]+", lambda m: m.group(0) if len(m.group(0)) <= 3 or m.group(0) in _ACRONYMS
                      else m.group(0).capitalize(), w)
    return " ".join(word(i, w) for i, w in enumerate(s.split(" ")))


def pref_name(name: str, code: str, common_en: str | None) -> str | None:
    """우선주(삼성전자우·현대차2우B): 보통주 영문 이름 + Pref(B·2B…). 코드 끝자리가 0이면 보통주."""
    m = _PREF.search(name or "")
    if not m or not common_en or code.endswith("0"):
        return None
    tail = f"{m.group(1) or ''}{m.group(2) or ''}"
    return f"{common_en} Pref{' ' + tail if tail else ''}{' (Conv.)' if m.group(3) else ''}"


def set_official(pairs: dict[str, str]) -> None:
    """종목 목록에서 받은 공식 영문 이름(한국어 → 영어)을 en()이 쓰게 한다."""
    global _official
    _official = {k: v for k, v in pairs.items() if k and v and HANGUL.search(k) and not HANGUL.search(v)}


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
    if ko in _official:
        return _official[ko]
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
