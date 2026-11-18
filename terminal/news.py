"""뉴스 묶기(클러스터링)와 종목·섹터 태그.

AI 키가 없을 때 쓰는 규칙 방식이다. 같은 이슈를 다룬 제목은 핵심 낱말이 겹친다는 점만 쓴다.
AI 키가 있으면 briefing.py가 이 결과 대신 모델이 묶은 결과를 쓴다(기사 번호로 검증).
"""
from __future__ import annotations

import re
from collections import Counter

# 거의 모든 증시 기사에 나오는 말은 묶는 기준에서 뺀다.
STOP = {
    "코스피", "코스닥", "증시", "마감", "뉴욕증시", "나스닥", "미국", "미국증시", "장중", "오늘", "종합",
    "속보", "특징주", "시황", "주가", "지수", "뉴욕", "마켓", "출발", "상승", "하락", "거래일", "대비",
    "투자자", "시장", "국내", "기자", "이번", "전망", "포토", "영상", "단독", "the", "and",
}
PARTICLES = (
    "에서는", "으로는", "에서", "으로", "까지", "부터", "에게", "에도", "에는", "하며", "했다", "한다",
    "하는", "은", "는", "이", "가", "을", "를", "에", "의", "도", "로", "와", "과", "발", "만",
)

TAGS: list[tuple[str, tuple[str, ...]]] = [
    ("#반도체", ("반도체", "hbm", "메모리", "파운드리", "d램", "낸드", "칩")),
    ("#엔비디아", ("엔비디아", "nvidia")),
    ("#삼성전자", ("삼성전자",)),
    ("#SK하이닉스", ("하이닉스",)),
    ("#AI", ("ai", "인공지능")),
    ("#금리", ("금리", "연준", "fed", "fomc", "파월", "금통위", "기준금리", "국채")),
    ("#환율", ("환율", "달러", "원화", "원/달러")),
    ("#유가", ("유가", "원유", "wti", "opec")),
    ("#물가", ("물가", "cpi", "인플레")),
    ("#고용", ("고용", "실업", "일자리")),
    ("#2차전지", ("2차전지", "이차전지", "배터리", "에코프로", "엘앤에프")),
    ("#바이오", ("바이오", "제약", "셀트리온")),
    ("#자동차", ("현대차", "기아", "자동차")),
    ("#조선", ("조선", "한화오션", "hd현대")),
    ("#방산", ("방산", "한화에어로")),
    ("#금융주", ("은행", "금융지주", "kb금융", "신한지주", "증권주")),
    ("#비트코인", ("비트코인", "가상자산", "암호화폐", "코인")),
    ("#빅테크", ("애플", "마이크로소프트", "알파벳", "구글", "아마존", "메타", "테슬라", "빅테크")),
    ("#관세", ("관세", "무역")),
    ("#중국", ("중국", "위안")),
]

# 같은 사건을 다르게 쓴 말을 한 낱말로 맞춘다.
SYNONYMS = {
    "탈환": "회복", "재돌파": "회복", "되찾": "회복", "복귀": "회복",
    "5천피": "5000선", "5000": "5000선", "4천피": "4000선", "4000": "4000선",
    "하루만": "하루", "급반등": "반등", "급락": "약세", "급등": "강세",
}


def tokens(title: str) -> set[str]:
    t = re.sub(r"\[[^\]]*\]|<[^>]*>", " ", title)
    t = re.sub(r"(?<=\d),(?=\d)", "", t)  # 5,000 → 5000
    out = set()
    for w in re.findall(r"[0-9A-Za-z가-힣%]+", t):
        w = w.lower()
        for p in PARTICLES:
            if len(w) > len(p) + 1 and w.endswith(p):
                w = w[: -len(p)]
                break
        w = SYNONYMS.get(w, w)
        if len(w) >= 2 and w not in STOP:
            out.add(w)
    return out


def _count(blob: str, word: str) -> int:
    if word.isascii():  # 영어 낱말은 다른 영어 낱말 속에 든 경우를 빼고 센다
        return len(re.findall(rf"(?<![a-z]){re.escape(word)}(?![a-z])", blob))
    return blob.count(word)


def tags_for(texts: list[str], limit: int = 3) -> list[str]:
    blob = " ".join(texts).lower()
    hits = Counter()
    for tag, words in TAGS:
        n = sum(_count(blob, w) for w in words)
        if n:
            hits[tag] = n
    return [t for t, _ in hits.most_common(limit)]


def _sim(a: set[str], b: set[str]) -> float:
    inter = len(a & b)
    if inter < 2:
        return 0.0
    return inter / min(len(a), len(b))


def cluster(items: list[dict], limit: int = 5, threshold: float = 0.4) -> list[dict]:
    """제목이 비슷한 기사끼리 묶어 기사 수가 많은 이슈부터 돌려준다."""
    groups: list[list[tuple[dict, set[str]]]] = []
    for it in items:
        tk = tokens(it["title"])
        if not tk:
            continue
        best, best_sim = None, 0.0
        for g in groups:
            s = max(_sim(tk, m[1]) for m in g)
            if s >= threshold and s > best_sim:
                best, best_sim = g, s
        if best is not None:
            best.append((it, tk))
        else:
            groups.append([(it, tk)])

    def rank(g):
        return (len(g), len({m[0]["source"] for m in g}), max(m[0]["published"] or "" for m in g))

    groups.sort(key=rank, reverse=True)
    out = []
    for g in groups[:limit]:
        # 다른 기사와 가장 많이 겹치는 제목을 대표로 쓴다.
        lead = max(g, key=lambda m: sum(_sim(m[1], o[1]) for o in g if o is not m))
        ordered = [lead] + [m for m in g if m is not lead]
        out.append({
            "headline": lead[0]["title"],
            "summary": None,
            "tags": tags_for([m[0]["title"] for m in g]),
            "count": len(g),
            "articles": [m[0] for m in ordered[:3]],
            "sources": sorted({m[0]["source"] for m in g if m[0]["source"]}),
        })
    return out
