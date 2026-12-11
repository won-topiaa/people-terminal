"""커뮤니티 자동 글 — 빈 게시판 대신 방문자가 바로 댓글을 달 수 있는 글을 하루에 몇 개 올려 둔다.

- 장 마감: 거래일 15:50 퇴근 브리핑(장이 끝난 뒤 쓴 것)을 그날 한 번. 열쇠 close:YYYY-MM-DD
- 정치·정책: AI가 정리한 주요 정치 이슈 상위 3개와 영향 업종을 하루 한 번(08:00 이후 첫 정리). 열쇠 politics:YYYY-MM-DD
- 한국어·영어를 같이 저장하고 화면 언어에 맞춰 보여 준다. 실패해도 화면 갱신은 막지 않는다.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time

from . import community

log = logging.getLogger("terminal.community_seed")

POLITICS_FROM = time(8, 0)
POLITICS_TOP = 3
DIRECTION = {"positive": ("긍정", "positive"), "negative": ("부정", "negative"), "mixed": ("엇갈림", "mixed"), "watch": ("주시", "watch")}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_done: set[str] = set()  # 이 프로세스에서 이미 처리한 열쇠(매분 DB에 쓰지 않게)


def _days(day: str) -> tuple[str, str]:
    d = date.fromisoformat(day)
    return f"{d.month}월 {d.day}일", f"{MONTHS[d.month - 1]} {d.day}"


def close_topic(brief: dict | None, day: str, trade_day: str | None) -> dict | None:
    """오늘이 거래일이고, 15:50 칸 퇴근 브리핑을 장이 끝난 뒤 썼을 때만."""
    if not brief or trade_day != day or brief.get("mode") != "EVENING" or brief.get("slot") != f"{day} 15:50" \
            or brief.get("kr_open"):
        return None
    lines, lines_en = [x for x in brief.get("lines") or [] if x], [x for x in brief.get("lines_en") or [] if x]
    if not lines:
        return None
    ko_day, en_day = _days(day)
    topic = {"key": f"close:{day}", "title": f"[장 마감] {ko_day} · {lines[0].rstrip('.')}",
             "body": "\n".join(f"• {x}" for x in lines) + "\n\n오늘 장 어떻게 보셨나요? 댓글로 의견을 나눠 주세요."
                     "\n\n워커스터미널 퇴근 브리핑(15:50) 자동 게시"}
    if lines_en:
        topic.update(title_en=f"[Market close] {en_day} · {lines_en[0].rstrip('.')}",
                     body_en="\n".join(f"• {x}" for x in lines_en) + "\n\nHow did you read today's session? Share your view in the replies."
                             "\n\nPosted automatically from the Workers Terminal close briefing (15:50 KST)")
    return topic


def _impacts(issue: dict, sectors: dict, en: bool) -> str:
    out = []
    for x in issue.get("impacts") or []:
        s = sectors.get(x.get("sector")) or {}
        name = s.get("name_en" if en else "name")
        if name:
            word = DIRECTION.get(x.get("direction"), ("주시", "watch"))[1 if en else 0]
            out.append(f"{name} ({word})")
    return ", ".join(out)


def politics_topic(politics: dict | None, day: str) -> dict | None:
    """AI 정리(요약·영어 제목이 있는 것)만 올린다. 규칙 모드 제목 목록은 글로 쓰기엔 정보가 모자란다."""
    if not politics or politics.get("by") != "ai":
        return None
    issues = [x for x in politics.get("issues") or [] if x.get("headline") and x.get("summary")][:POLITICS_TOP]
    if len(issues) < 2:
        return None
    sectors = politics.get("sectors") or {}
    ko_day, en_day = _days(day)
    ko, en = [], []
    for n, x in enumerate(issues, 1):
        hit = _impacts(x, sectors, False)
        ko.append(f"{n}. {x['headline']}\n{x['summary']}" + (f"\n영향 업종: {hit}" if hit else ""))
        if x.get("headline_en") and x.get("summary_en"):
            hit = _impacts(x, sectors, True)
            en.append(f"{n}. {x['headline_en']}\n{x['summary_en']}" + (f"\nSectors: {hit}" if hit else ""))
    topic = {"key": f"politics:{day}", "title": f"[정치·정책] {ko_day} 증시에 영향 줄 수 있는 이슈 {len(issues)}가지",
             "body": "\n\n".join(ko) + "\n\n어떤 이슈가 가장 크게 작용할까요? 댓글로 의견을 나눠 주세요."
                     "\n\n워커스터미널 정치 탭(AI 정리) 자동 게시 · 투자 권유가 아닙니다."}
    if len(en) == len(issues):
        topic.update(title_en=f"[Politics & policy] {en_day}: {len(issues)} issues that could move Korean stocks",
                     body_en="\n\n".join(en) + "\n\nWhich one matters most for the market? Share your view in the replies."
                             "\n\nPosted automatically from the Workers Terminal politics tab (AI summary) · Not investment advice.")
    return topic


def run(now: datetime, brief: dict | None, trade_day: str | None, politics: dict | None) -> list[int]:
    """올릴 만한 자동 글을 올리고 새로 올린 글 번호를 돌려준다(같은 날 같은 글은 열쇠로 한 번만)."""
    day = now.date().isoformat()
    topics = [close_topic(brief, day, trade_day)]
    if now.time() >= POLITICS_FROM:
        topics.append(politics_topic(politics, day))
    made = []
    for t in filter(None, topics):
        if t["key"] in _done:
            continue
        try:
            key = community.seed_topic(t["key"], t["title"], t["body"], t.get("title_en"), t.get("body_en"), int(now.timestamp()))
        except Exception as e:  # 게시판 DB 문제로 화면 갱신까지 멈추지 않게
            log.warning("커뮤니티 자동 글 실패(%s): %s", t["key"], type(e).__name__)
            continue
        _done.add(t["key"])
        if key:
            made.append(key)
            log.info("커뮤니티 자동 글 %s → #%d", t["key"], key)
    return made
