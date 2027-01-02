"""해외 속보 알림: 전쟁·금융 충격·해킹처럼 시장을 크게 흔들 수 있는 큰일만(알림 종 · 화면 위 속보 띠).

- 재료: 언론사가 내놓은 공개 RSS의 제목·요약(FEEDS, 10분마다)과 해외 기사 칸이 이미 받아 둔 기사(world.latest).
  구글 뉴스에는 따로 묻지 않는다(429가 나면 뉴스를 쓰는 다른 화면까지 15분 쉰다).
- 규칙이 먼저 거른다: 큰일 낱말이 든 제목만 남겨 '갈래:대상'(예: war.strike:iran)으로 묶고, 서로 다른 언론사 NEED곳 이상이
  12시간 안에 같이 썼을 때만 후보로 본다. 며칠째 이어지는 이야기는 앞 사흘에도 비슷한 수가 쓰므로, 갑자기 는 것만 남는다.
  2026-2027년 실제 기사(쿠바·이란 공습, 제미나이 코드 도난)와 지난 충격일(우크라이나 침공, SVB, 2024-08-05 등)로 맞춘 값이다.
- AI가 켜져 있으면(공개 서버) 후보를 한 번 더 걸러 '시장을 크게 흔들 새 사건'만 남기고 한국어 제목·한 줄 설명을 붙인다.
  AI가 꺼졌거나 실패하면 더 엄격한 규칙만으로 정하고 제목은 원문 그대로다. 사실·숫자를 지어내지 않는다.
- 알림은 이틀 동안 남는다. 어느 언론사가 썼는지와 원문 주소를 늘 같이 준다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import List

from pydantic import BaseModel, Field

from . import ai
from . import sources as S
from . import world as W

log = logging.getLogger("terminal.breaking")

PATH = S.CACHE / "breaking.json"
EVERY = timedelta(minutes=10)
WINDOW = timedelta(hours=12)     # 이 안에 나온 기사로 몇 곳이 썼는지 센다
POOL_KEEP = timedelta(days=4)    # 큰일 낱말이 든 기사는 나흘 둔다(앞 사흘과 견주려고)
KEEP = timedelta(days=2)         # 알림이 서랍에 남는 시간
ASK_AGAIN = timedelta(hours=3)   # AI가 한 번 본 사건을 다시 묻기까지(새 기사가 또 여러 곳에서 나왔을 때만)
SAME_GAP = timedelta(hours=6)    # 같은 대상(예: 이란)의 다음 알림까지. AI 없이 규칙만으로 정할 때는 하루
DAY_MAX = 5                      # 하루에 이보다 많이 알리지 않는다
WORKERS = 8

# 결제 없이 제목을 읽을 수 있는 공개 RSS. 2027-01-03에 모두 200 응답을 확인했다
FEEDS = [
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("The Guardian", "https://www.theguardian.com/world/rss"),
    ("The Guardian", "https://www.theguardian.com/business/rss"),
    ("The Guardian", "https://www.theguardian.com/technology/rss"),
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362"),
    ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069"),
    ("CNBC", "https://www.cnbc.com/id/19854910/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
    ("Investing.com", "https://www.investing.com/rss/news_25.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_14.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_11.rss"),
    ("Investing.com", "https://www.investing.com/rss/news_1.rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("NPR", "https://feeds.npr.org/1004/rss.xml"),
    ("Sky News", "https://feeds.skynews.com/feeds/rss/world.xml"),
    ("France 24", "https://www.france24.com/en/rss"),
    ("Euronews", "https://www.euronews.com/rss?level=theme&name=news"),
    ("DW", "https://rss.dw.com/xml/rss-en-world"),
    ("CBS News", "https://www.cbsnews.com/latest/rss/world"),
    ("ABC News", "https://abcnews.go.com/abcnews/internationalheadlines"),
    ("SCMP", "https://www.scmp.com/rss/91/feed"),
    ("Japan Times", "https://www.japantimes.co.jp/feed/"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("BleepingComputer", "https://www.bleepingcomputer.com/feed/"),
    ("The Hacker News", "https://feeds.feedburner.com/TheHackersNews"),
]
# 대표 기사(눌러서 여는 원문)로 먼저 고르는 곳: 결제 없이 본문까지 읽히는 종합 언론
LEAD = {"BBC": 4, "The Guardian": 3, "CNBC": 3, "Al Jazeera": 3, "NPR": 3, "AP": 2, "Reuters": 2, "Sky News": 2, "France 24": 2,
        "CBS News": 2, "ABC News": 2, "DW": 2, "Euronews": 1, "Investing.com": 1, "TechCrunch": 1}
# 한 분야만 다루는 곳. 작은 해킹 소식도 매일 쓰므로 종합 언론이 함께 써야 센다
NICHE = {"TechCrunch", "BleepingComputer", "The Hacker News", "Decrypt", "Cointelegraph", "CoinDesk"}

# ---------------------------------------------------------------- 큰일 낱말


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


# 대상(나라·지역). 미국은 거의 모든 기사에 나와 사건을 가르지 못하므로 넣지 않는다
PLACES = {k: _rx(rf"\b(?:{v})\b") for k, v in {
    "iran": r"iran|iranians?|tehran|khamenei|irgc", "israel": r"israel|israelis?|netanyahu|tel aviv",
    "gaza": r"gaza|hamas|rafah|west bank", "lebanon": r"lebanon|lebanese|hezbollah|beirut", "yemen": r"yemen|houthis?|red sea",
    "russia": r"russia|russians?|moscow|kremlin|putin", "ukraine": r"ukraine|ukrainians?|kyiv|kiev|zelenskyy?",
    "china": r"china|chinese|beijing|xi jinping", "taiwan": r"taiwan|taiwanese|taipei",
    "nkorea": r"north korea|north koreans?|pyongyang|kim jong[- ]un", "skorea": r"south korea|south koreans?|seoul",
    "japan": r"japan|japanese|tokyo", "india": r"india|indian|new delhi|kashmir", "pakistan": r"pakistan|pakistani|islamabad",
    "saudi": r"saudis?|saudi arabia|riyadh|aramco", "venezuela": r"venezuela|venezuelans?|caracas",
    "syria": r"syria|syrians?|damascus", "iraq": r"iraq|iraqi|baghdad", "turkey": r"turkey|turkish|ankara|erdogan", "nato": r"nato",
    "cuba": r"cuba|cubans?|havana", "greenland": r"greenland", "mexico": r"mexico|mexican", "canada": r"canada|canadian",
    "qatar": r"qatar|qatari|doha", "uae": r"uae|dubai|abu dhabi", "kuwait": r"kuwait|kuwaiti", "panama": r"panama",
    "europe": r"eu|european union|europe", "uk": r"uk|britain|british", "germany": r"germany|german|berlin",
    "france": r"france|french|paris", "poland": r"poland|polish|warsaw", "philippines": r"philippines|philippine|manila",
    "california": r"california|san francisco|los angeles",
}.items()}

WAR = {
    "peace": _rx(r"\b(?:cease-?fire|truce|armistice|peace (?:deal|agreement|accord|treaty)|(?:end|ends|ended|ending) (?:the |of )?(?:\w+ )?war)\b"),
    "strait": _rx(r"\bstrait of hormuz\b|\bhormuz\b|\btaiwan strait\b|\bbab[- ]al[- ]mandeb\b|\b(?:naval )?blockades?\b"),
    "nuclear": _rx(r"\bnuclear (?:tests?|strikes?|attack|weapons?|bombs?|warheads?|sites?|plants?|facilit\w+)\b|\bdirty bomb\b"),
    "invade": _rx(r"\binva(?:de|des|ded|ding|sion)\b|\bdeclar(?:e|es|ed|ing|ation of) war\b|\bstate of war\b|\bat war\b|\bground (?:offensive|operation|troops|forces)\b|"
                  r"\bmobili[sz](?:e|es|ed|ation)\b|\bmartial law\b|\bcoup\b"),
    "strike": _rx(r"\b(?:air ?|missile |drone |military |rocket |pre-?emptive |retaliatory )?strikes?\b|\bairstrikes?\b|\bmissiles?\b|\brockets?\b|"
                  r"\bbomb(?:s|ed|ing|ings|ardment)?\b|\bshell(?:s|ed|ing)\b|\bdrones?\b|\battack(?:s|ed|ing)?\b|\bassault\b|\bexplosions?\b"),
}
# 전쟁 낱말이 다른 뜻으로 쓰인 제목. 영화·경기·해킹은 종류를 가리지 않고 뺀다
NOT_WAR = _rx(r"\bcyber|\bhack|\b(?:film|movie|box office|book|podcast|world cup|premier league)\b")
# 아래 둘은 '공격'(strike)에서만 뺀다: 휴전 합의(strike a deal)나 항구 폭격까지 놓치지 않게
NOT_STRIKE = _rx(r"\bheart attack|\bpanic attack|\bshark|\bknife|\bstabbing|\battack ads?\b|\bstrikes? (?:an? )?(?:[\w-]+ )?(?:deal|agreement|vote|action|pay)\b(?!.{0,15}\bblow)")
LABOUR = _rx(r"\b(?:workers?|staff|drivers?|dockers?|nurses|doctors|pilots|teachers|(?<!european )(?<!african )unions?|walkouts?)\b.{0,40}\bstrikes?\b|\bstrikes?\b.{0,30}\b(?:workers?|unions?|pay|wages?|walkouts?)\b|"
             r"\b(?:rail|train|airport|port|bus|tube|transport|transit|general|nationwide|hunger|labou?r) strikes?\b")
ARMS = _rx(r"\b(?:missiles?|drones?|rockets?|bomb\w*|air ?strikes?|warplanes?|military|troops|kill\w*|dead|wounded|casualt\w+)\b")  # 이 말이 있으면 파업이 아니다
FALL = (r"(?:crash\w*|plung\w*|plummet\w*|nosediv\w*|crater\w*|collaps\w*|meltdowns?|rout|turmoil|bloodbath|circuit breakers?|tumbl\w*|slump\w*|wipe-?outs?|"
        r"sell-?offs?|sink\w*|worst (?:day|week|drop|fall|loss|session|rout|one-day)|biggest (?:one-day |single-day |daily )?(?:drop|fall|loss|decline|plunge|rout))")
MARKET = (r"(?:(?:global|world|asian?|us|u\.s\.|european|japan(?:ese)?|tech) (?:stocks?|shares|markets?|equities)|stock markets?|stocks|wall street|s&p(?: 500)?|dow|nasdaq|nikkei|"
          r"kospi|equities|financial markets)")
FINANCE = {
    "carry": _rx(r"\bcarry[- ]trades?\b"),
    "crash": _rx(rf"\b{MARKET}\b.{{0,60}}\b{FALL}\b|\b{FALL}\b.{{0,40}}\b{MARKET}\b|\b(?:stock|global|tech|market|ai) (?:sell-?off|wipe-?out|rout|crash|slump)\b|"
                 r"\b(?:largest|biggest|record)\b.{0,40}\b(?:loss|drop|rout|wipe-?out)\b.{0,30}\bhistory\b|\bblack monday\b"),
    "crypto": _rx(rf"\b(?:bitcoin|ether(?:eum)?|crypto\w*)\b.{{0,40}}\b{FALL}\b"),
    "bank": _rx(r"\b(?:bank|lender|svb|credit suisse)\b.{0,50}\b(?:collaps\w*|fail(?:s|ed|ure)|seiz\w*|rescue[ds]?|bail-?out|insolven\w*|shut ?down|bankrupt\w*)\b|"
                r"\b(?:collapse|failure|rescue|bail-?out|seizure) of\b.{0,40}\b(?:bank|svb)\b|\bbank runs?\b|\bbanking crisis\b"),
    "default": _rx(r"\b(?:sovereign|national|government|u\.?s\.?) (?:debt )?default\b|\bdefaults? on (?:its |their )?(?:\w+ )?(?:debt|bonds?)\b|\bdebt crisis\b|"
                   r"\b(?:cuts?|strips?|downgrad\w+|loses?)\b.{0,40}\bcredit rating\b|\bcredit rating\b.{0,40}\b(?:cut|downgrad\w+|stripped)\b"),
    "emergency": _rx(r"\b(?:fed|federal reserve|ecb|boj|bank of japan|bank of england|bank of korea|central banks?)\b.{0,50}\b(?:emergency|unscheduled)\b|"
                     r"\bemergency\b.{0,20}\brate (?:cut|hike|move)\b"),
    "yen": _rx(r"\byen\b.{0,30}\b(?:surg\w*|soar\w*|spik\w*|rocket\w*|interven\w*)\b|\binterven\w*\b.{0,30}\byen\b"),
    "oil": _rx(r"\b(?:oil|crude|brent)\b.{0,40}\b(?:surg\w*|soar\w*|spik\w*|rocket\w*|skyrocket\w*|plung\w*|crash\w*)\b"),
}
CYBER = {
    "hack": _rx(r"\bcyber ?-?(?:attacks?|espionage|assault|heist)\b|\bhack(?:s|ed|ers?|ing)?\b|\bransomware\b|\bdata breach\b|\bbreached\b|\bzero-day\b|"
                r"\b(?:crypto\w*|bitcoin|exchange)\b.{0,60}\b(?:theft|heist|stolen|stole|steals?)\b"),
    "outage": _rx(r"\b(?:global|worldwide|massive|major|widespread|it|internet|cloud)\b.{0,25}\boutages?\b|\boutages?\b.{0,40}\b(?:global\w*|worldwide|flights?|airlines?|banks?)\b"),
}
# 해킹은 매일 있다. 여러 나라 시장에 번질 만한 대상(은행·거래소·전력망·정부·큰 기술 회사·AI)일 때만 본다
SYSTEMIC = _rx(r"\bai\b|\bai-|artificial intelligence|\bbanks?\b|\bexchanges?\b|\bcrypto|\bbitcoin|\bgrid\b|\bpower\b|\binfrastructure\b|\bgovernments?\b|\bpentagon\b|\btreasury\b|\bfed\b|"
               r"\bmilitary\b|\bglobal|\bworldwide\b|\bbillions?\b|\d ?bn\b|\bgoogle\b|\bgemini\b|\bmicrosoft\b|\bapple\b|\bamazon\b|\baws\b|\bmeta\b|\bnvidia\b|\bopenai\b|\bchatgpt\b|"
               r"\banthropic\b|\bclaude\b|\bsamsung\b|\bhynix\b|\btsmc\b|\bcrowdstrike\b|\bcloudflare\b|\bairlines?\b|\bflights?\b|\bstock market\b|\bpayments?\b")
TRADE = _rx(r"\btariffs?\b|\btrade war\b|\bexport (?:bans?|controls?|curbs?|restrictions?)\b|\b(?:sweeping|new|fresh|tough\w*) sanctions\b")
TRADE_ACT = _rx(r"\b(?:impos\w+|announc\w+|unveil\w*|slap\w*|rais\w+|hik\w+|doubl\w+|sweeping|reciprocal|retaliat\w+|take effect|takes effect|threaten\w*|ban(?:s|ned)?|block(?:s|ed)?|halt\w*|suspend\w*|"
                r"struck down|strikes down|hit(?:s|ting)?)\b")
DISASTER = {
    "quake": _rx(r"\bearthquakes?\b|\bquakes?\b|\btsunami\b"),
    "virus": _rx(r"\bpandemic\b|\b(?:global|public|international) health emergency\b|\bwho declares\b"),
    "nuclear": _rx(r"\bnuclear (?:accident|meltdown|leak|disaster)\b"),
}
QUAKE_PLACES = {"taiwan", "japan", "china", "skorea", "california"}  # 반도체·공급망이 멈출 수 있는 곳의 지진만
_ROLE = r"(?:presidents?|prime minister|supreme leader|chancellor|(?:fed|federal reserve|central bank) (?:chair(?:man|woman)?|chief|governor|head)|treasury secretary)"
_WHO = rf"(?:{_ROLE}|trump|putin|xi jinping|khamenei|netanyahu|zelenskyy?)"
LEADER = _rx(rf"\b{_WHO}\b")
# 지도자와 그 일 사이에 낄 수 있는 말(이름·직함) 넷까지. 'Trump says 30 killed'처럼 남의 일로 넘어가는 말이 끼면 잇지 않는다
_GAP = (r"(?:(?!(?:says?|said|saying|warns?|warned|vows?|vowed|urges?|urged|claims?|claimed|threatens?|tells?|told|calls?|called|orders?|ordered|confirms|announces?|hails?|condemns?|mourns?|blames?|"
        r"denies|wants?|as|after|before|if|over|for|on|amid|and|while|but|at|in|to|with|who)\b)[\w'’.-]+ ){0,4}")
LEADER_OUT = _rx(
    rf"\b{_WHO},? {_GAP}(?:to )?(?:assassinated|shot(?! down)|wounded|killed|dies|died|dead|resigns?|resigned|steps? down|stepped down|ousted|impeached|arrested|detained|captured|toppled|overthrown)\b|"
    rf"\b(?:assassinat\w+(?: attempts?| plots?)?|killing|death|resignation|ouster|impeachment|capture|overthrow|arrest) (?:of|on|against) {_GAP}{_WHO}\b|"
    rf"\b(?:assassinates|assassinated|kills|killed|ousts|ousted|impeaches|impeached|topples|toppled|overthrows|overthrew|captures|captured|arrests|arrested) {_GAP}{_WHO}\b|"  # '~하려 한'(to kill)은 아니다
    rf"\b(?:fires|fired|sacks|sacked|dismisses|dismissed) (?:[\w'’.-]+ ){{0,2}}{_ROLE}\b|\b{_ROLE} {_GAP}(?:fired|sacked|dismissed)\b|"
    rf"\b{_WHO}['’]s (?:\w+ )?(?:assassination|death|resignation|ouster|impeachment|capture|arrest)\b")

# 사건을 가르지 못하는 흔한 말. 해킹 기사는 회사·기관 이름처럼 남는 낱말로 묶는다
PLAIN = W.GENERIC | {
    "cyber", "attack", "cyberattack", "hack", "hacker", "hacked", "hacking", "breach", "breached", "data", "security", "ransomware", "zero", "zero-day", "stolen", "steal", "stole", "theft",
    "outage", "warn", "warning", "say", "sai", "claim", "report", "million", "billion", "customer", "user", "firm", "company", "group", "online", "system", "service", "hit", "massive", "major", "global",
    "worldwide", "emergency", "government", "state", "official", "expert", "threat", "risk", "targeted", "linked", "code", "model", "using", "used", "use", "tool", "new", "biggest", "ever", "latest",
    "exclusive", "world", "flight", "airline", "crypto", "exchange", "china", "chinese", "russia", "russian", "korea", "north", "access", "account", "email", "website", "network", "software",
}

KINDS = {"war": "전쟁·군사", "finance": "금융 충격", "cyber": "해킹·AI", "trade": "관세·제재", "disaster": "재난", "leader": "정치 격변"}
# 몇 곳이 같이 써야 후보인가. 금융·해킹은 쓰는 곳이 적어 낮다
NEED = {"war": 5, "finance": 4, "cyber": 3, "trade": 5, "disaster": 4, "leader": 5}
NEED_KEY = {"finance.carry": 3, "finance.emergency": 3, "finance.yen": 3}


def keys(title: str) -> set[str]:
    """제목 → 사건 열쇠('갈래.종류:대상'). 큰일 낱말이 없으면 빈 집합."""
    out: set[str] = set()
    places = [k for k, r in PLACES.items() if r.search(title)]
    if not NOT_WAR.search(title):
        labour = NOT_STRIKE.search(title) or (LABOUR.search(title) and not ARMS.search(title))
        for kind, r in WAR.items():
            if r.search(title) and not (kind == "strike" and labour):
                out |= {f"war.{kind}:{p}" for p in places}
                if kind == "strait":
                    out.add("war.strait:hormuz" if "hormuz" in title.lower() else "war.strait:blockade")
    out |= {f"finance.{kind}:" for kind, r in FINANCE.items() if r.search(title)}
    if CYBER["hack"].search(title) and SYSTEMIC.search(title):
        out |= {f"cyber.hack:{w}" for w in W.tokens(title) - PLAIN - {"ai"}}
        if re.search(r"\bai\b|\bai-|artificial intelligence", title, re.I):
            out.add("cyber.hack:ai")
    if CYBER["outage"].search(title) and SYSTEMIC.search(title):
        out.add("cyber.outage:")
    if TRADE.search(title) and TRADE_ACT.search(title):
        out |= {f"trade.act:{p}" for p in places}
        if re.search(r"\btariffs?\b", title, re.I):
            out.add("trade.act:tariff")
    for kind, r in DISASTER.items():
        if r.search(title):
            out |= {f"disaster.quake:{p}" for p in places if p in QUAKE_PLACES} if kind == "quake" else {f"disaster.{kind}:"}
    if LEADER_OUT.search(title):
        who = re.sub(r"(?:wo)?man$", "", LEADER.search(title).group(0).lower()).replace(" ", "")
        out |= {f"leader.out:{p}" for p in places} or {f"leader.out:{who}"}
    return out


def _kind(key: str) -> str:
    return key.split(".", 1)[0]


def _need(key: str) -> int:
    return NEED_KEY.get(key.split(":", 1)[0], NEED[_kind(key)])


def _target(key: str) -> str:
    """알림이 겹치는지 볼 이름: 갈래 + 대상(종류는 뺀다). 'war.strike:iran'과 'war.nuclear:iran'은 같은 대상."""
    return f"{_kind(key)}:{key.split(':', 1)[1] or key.split(':', 1)[0]}"


# ---------------------------------------------------------------- 묶기

# 사건을 알리는 기사가 아니라 풀어 쓴 글. 몇 곳이 썼는지 셀 때는 넣고, 대표 기사로는 뒤로 민다
SOFT = _rx(r"^(?:what|why|how|who|when|where|is|are|can|will|could|does|do|watch|photos?|video|podcast|opinion|analysis|explainer|live)\b|\?\s*$|\bwhat we know\b|\bwhat to know\b|\blive updates?\b|"
           r"\| \w+ \w+$|\bexplained\b|\bnewsletter\b|\bbriefing\b")


def _when(value) -> datetime | None:
    try:
        d = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else None


def _outlets(rows: list[dict]) -> set[str]:
    return {x["source"] for x in rows}


def _heat(rows: list[dict]) -> int:
    """얼마나 떠들썩한가: 기사 수. 한 언론사가 쏟아 낸 것은 4건까지만 센다."""
    return sum(min(4, n) for n in Counter(x["source"] for x in rows).values())


def merge(pool: list[dict], items: list[dict], now: datetime) -> list[dict]:
    """큰일 낱말이 든 기사만 모아 둔 것에 새로 받은 것을 더한다. 오래된 것·미래 시각·같은 기사는 버린다."""
    out, seen = [], set()
    for x in [*pool, *items]:
        at, title, link = _when(x.get("published")), (x.get("title") or "").strip(), x.get("link") or ""
        if not at or not title or not link.startswith("https://") or x.get("source") in (None, "", "Google News"):
            continue
        if not timedelta(minutes=-10) <= now - at <= POOL_KEEP:
            continue
        mark = (x["source"], re.sub(r"\W", "", title.lower()))
        found = keys(title)
        if mark in seen or not found:
            continue
        seen.add(mark)
        out.append({"source": x["source"], "title": title, "summary": x.get("summary"), "link": link,
                    "published": at.isoformat(timespec="minutes"), "keys": sorted(found)})
        if now - at > WINDOW:
            out[-1]["summary"] = None  # 견줄 때만 쓰는 묵은 기사는 제목만 둔다
    return out


def _lead_first(rows: list[dict]) -> list[dict]:
    """대표 기사를 맨 앞으로: 다른 언론사 제목과 낱말이 많이 겹치는 것이 그 사건을 가장 잘 알린다. 풀어 쓴 글은 뒤로."""
    words = [W.tokens(x["title"]) for x in rows]
    shared = [sum(len(a & b) for y, b in zip(rows, words) if y["source"] != x["source"]) / max(7, len(a)) for x, a in zip(rows, words)]
    top = max(shared) or 1
    score = [s / top + LEAD.get(x["source"], 0) * .04 - (.6 if SOFT.search(x["title"]) else 0) for s, x in zip(shared, rows)]
    return [x for _, _, x in sorted(zip(score, range(len(rows)), rows), key=lambda t: (-t[0], t[1]))]


def clusters(pool: list[dict], now: datetime) -> list[dict]:
    """같은 사건끼리 묶어 여러 언론사가 쓴 순서로. 같은 갈래에서 이미 앞 사건에 든 기사는 다시 세지 않는다.
    갑자기 는 열쇠를 먼저 본다: 매일 나오는 'AI 해킹'에 새 사건(구글 제미나이 코드 도난)이 묻히지 않게."""
    recent, before = defaultdict(list), defaultdict(lambda: defaultdict(list))
    for x in pool:
        age = now - _when(x["published"])
        for k in x["keys"]:
            if age <= WINDOW:
                recent[k].append(x)
            elif age >= timedelta(days=1):
                before[k][age.days].append(x)  # 1·2·3일 전 하루하루
    daily = {k: max((_heat(v) for v in before[k].values()), default=0) for k in recent}
    out, used = [], defaultdict(set)
    for k in sorted(recent, key=lambda k: (daily[k] > _heat(recent[k]) * .6, -len(_outlets(recent[k])), -len(recent[k]), k)):
        kind = _kind(k)
        rows = [x for x in recent[k] if x["link"] not in used[kind]]
        names = _outlets(rows)
        if len(names) < _need(k) or len(names - NICHE) < 2:
            continue
        used[kind] |= {x["link"] for x in rows}
        out.append({"key": k, "kind": kind, "rows": _lead_first(rows), "n": len(names), "heat": _heat(rows), "before": daily[k]})
    return sorted(out, key=lambda c: (-c["n"], -len(c["rows"])))


# 앞 사흘의 하루치 기사가 최근 12시간치의 몇 배까지면 '새로 는 것'으로 보나. 며칠째 이어지는 전쟁은 2배 안팎이다(하루와 반나절).
# 휴전처럼 며칠 말만 오가다 맺어지는 일도 놓치지 않게 AI에는 넉넉히 묻고, 규칙만으로 정할 때는 훨씬 엄하게 본다
ASK_RATIO, RULE_RATIO = 1.2, .34


def sudden(c: dict, ratio: float) -> bool:
    return c["before"] <= c["heat"] * ratio


# ---------------------------------------------------------------- AI: 큰일인지 다시 보고 한국어로

class BreakingPick(BaseModel):
    event: str = Field(description="사건 표시(A, B, …) 그대로")
    alert: bool = Field(description="지금 알림을 보낼 만큼 시장에 큰 새 사건이면 true")
    article: int = Field(description="제목의 근거로 삼은 기사 번호. 사건을 가장 분명하게 알리는 기사")
    title_ko: str = Field(description="한국어 속보 제목. 30자 이내. 고른 기사 제목에 있는 사실만")
    summary_ko: str = Field(description="한국어 한 문장(60자 이내, 합니다체). 주어진 제목·요약에 있는 내용만. 쓸 것이 없으면 빈 문자열")


class BreakingCall(BaseModel):
    picks: List[BreakingPick] = Field(description="사건마다 하나씩")


def ask(cands: list[dict], sent: list[dict]) -> dict[str, dict] | None:
    """후보 → {key: {"alert", "lead", "title_ko", "summary_ko"}}. AI가 꺼졌거나 실패하면 None."""
    if not ai.enabled() or not cands:
        return None
    marks, articles, lines = {}, {}, []
    for i, c in enumerate(cands):
        mark = chr(65 + i)
        marks[mark] = c
        lines.append(f"[{mark}] {KINDS[c['kind']]} · 최근 12시간에 언론사 {c['n']}곳 {c['heat']}건 · 앞 사흘에는 하루에 많아야 {c['before']}건")
        seen: Counter = Counter()
        for x in c["rows"]:
            if seen[x["source"]] >= 2 or seen.total() >= 14:  # 한 언론사는 둘까지
                continue
            seen[x["source"]] += 1
            no = len(articles) + 1
            articles[no] = (c["key"], x)
            lines.append(f"  {no}. {_when(x['published']):%m-%d %H:%M} ({x['source']}) {x['title']}" + (f" — {x['summary'][:140]}" if x.get("summary") else ""))
    past = "\n".join(f"- {a['at'][5:16].replace('T', ' ')} {a.get('title_ko') or a['title']}" for a in sent) or "- 없음"
    prompt = f"""당신은 한국 투자자에게 보내는 해외 속보 알림을 고르는 편집자입니다.
아래 [사건]마다 여러 해외 언론이 최근 12시간 안에 함께 쓴 기사가 있습니다. 지금 알림을 보낼지 사건마다 정하세요.

[보낸다] 세계 증시·환율·유가를 크게 흔들 수 있는 새 사건:
- 전쟁이 시작되거나 크게 번짐(새 공습, 다른 나라의 참전, 해협 봉쇄, 핵 사용·실험), 휴전·종전 합의
- 금융 충격: 증시 폭락, 엔캐리 청산, 큰 은행의 파산·구제, 국가 부도, 긴급 금리 결정, 유가 급등락
- 은행·거래소·정부·큰 기술 회사가 당한 해킹, AI를 쓴 큰 해킹, 여러 나라가 멈춘 전산 장애
- 큰 관세·수출 통제, 주요국 정상이나 중앙은행 수장의 갑작스러운 교체·사망, 반도체 공급망을 멈출 재난, 세계적 감염병
[보내지 않는다]
- 며칠째 이어지는 일의 하루치 소식, 해설·의견·전망·기념일 기사, 한 회사나 한 지역에 그치는 일
- [이미 보낸 알림]과 같은 사건. 상황이 새 국면으로 바뀐 것이 기사에 분명할 때만 다시 보낸다
- 한 가지 일이 여러 [사건]으로 나뉘어 들어왔으면 가장 알맞은 하나만 보낸다
확실하지 않으면 보내지 않습니다. 기사에 적힌 일은 사실로 보고 판단하되, 기사에 없는 내용은 쓰지 않습니다.

[쓰는 법]
- 제목과 설명은 주어진 기사에 있는 사실·숫자만 씁니다. 매수·매도 권유나 전망은 쓰지 않습니다.
- 나라·회사·사람 이름은 한국 언론에서 흔히 쓰는 표기로 옮깁니다.

[이미 보낸 알림]
{past}

[사건]
""" + "\n".join(lines)
    b = ai.structured(prompt, BreakingCall)
    if not b:
        return None
    out = {}
    for p in b.picks:
        c = marks.get(p.event.strip().strip("[]").upper())
        if not c:
            continue
        key, lead = articles.get(p.article, (None, None))
        title = re.sub(r"\s+", " ", p.title_ko).strip()
        out[c["key"]] = {"alert": p.alert, "lead": lead if key == c["key"] else c["rows"][0],
                         "title_ko": title[:60] if re.search(r"[가-힣]", title) else None,
                         "summary_ko": re.sub(r"\s+", " ", p.summary_ko).strip()[:120] or None}
    return out


# ---------------------------------------------------------------- 정하기

def _alert(c: dict, now: datetime, said: dict | None = None) -> dict:
    lead = (said or {}).get("lead") or c["rows"][0]
    links, seen = [], {lead["source"]}
    for x in c["rows"]:
        if x["source"] not in seen:
            seen.add(x["source"])
            links.append({"source": x["source"], "url": x["link"]})
    return {"id": f"{now:%Y%m%d%H%M}-{c['key']}", "key": c["key"], "kind": c["kind"], "at": now.isoformat(timespec="seconds"),
            "title": lead["title"], "title_ko": (said or {}).get("title_ko"), "summary_ko": (said or {}).get("summary_ko"),
            "source": lead["source"], "url": lead["link"], "published": lead["published"], "outlets": c["n"], "also": links[:4],
            "by": "ai" if said else "rules", "links": [x["link"] for x in c["rows"]]}


def decide(data: dict, now: datetime) -> dict:
    """모아 둔 기사(data['pool'])로 새 알림을 정해 새 data를 돌려준다."""
    alerts = [a for a in data.get("alerts", []) if (at := _when(a.get("at"))) and now - at < KEEP]
    judged = {k: v for k, v in data.get("judged", {}).items() if (at := _when(v.get("at"))) and now - at < POOL_KEEP}
    found = clusters(data.get("pool", []), now)
    for a in alerts:  # 남아 있는 알림에는 그 뒤로 더 쓴 언론사 수를 맞춰 준다
        c = next((c for c in found if c["key"] == a["key"]), None)
        if c and c["n"] > a["outlets"]:
            a["outlets"] = c["n"]

    def since(c):  # 같은 대상의 마지막 알림 뒤로 지난 시간
        return min((now - _when(a["at"]) for a in alerts if _target(a["key"]) == _target(c["key"])), default=KEEP)

    def told(c):  # 기사 절반 넘게가 이미 보낸 알림의 것이면 갈래만 다를 뿐 같은 일이다(공습으로 숨진 지도자: 전쟁과 정치 격변)
        links = {x["link"] for x in c["rows"]}
        return any(len(links.intersection(a.get("links", []))) * 2 > len(links) for a in alerts)

    def room():  # 하루치가 남았나
        return sum(now - _when(a["at"]) < timedelta(days=1) for a in alerts) < DAY_MAX

    due = []
    for c in found if room() else []:  # 하루치를 다 썼으면 AI에도 묻지 않고 자리가 날 때까지 기다린다
        last = judged.get(c["key"])
        if last:
            fresh = _outlets([x for x in c["rows"] if x["link"] not in set(last.get("links", []))])
            grown = c["n"] >= last.get("n", 0) + 3  # 처음 볼 때보다 부쩍 커졌으면 기다리지 않는다
            if not grown and (now - _when(last["at"]) < ASK_AGAIN or len(fresh) < _need(c["key"])):
                continue
        if sudden(c, ASK_RATIO) and since(c) >= SAME_GAP and not told(c):
            due.append(c)
    due = due[:6]
    said = None
    if due and ai.enabled():
        try:
            said = ask(due, alerts)
        except Exception as e:  # 모델 장애·쿼터 초과: 이번에는 엄격한 규칙만으로
            log.warning("해외 속보 AI 실패: %s", type(e).__name__)
    for c in due:
        answer = (said or {}).get(c["key"])
        if said is None:  # AI가 없거나 실패. 모자란 것은 적어 두지 않고 10분 뒤에 다시 본다(퍼지는 중일 수 있다)
            yes, gap = c["n"] > _need(c["key"]) and sudden(c, RULE_RATIO), timedelta(days=1)
        else:
            yes, gap = bool(answer and answer["alert"]), SAME_GAP
        send = yes and since(c) >= gap and not told(c) and room()  # 바로 앞에서 보낸 알림과 겹치는지도 본다
        if send:
            alerts.append(_alert(c, now, answer))
        if send or answer:
            log.info("해외 속보 %s(%s, %d곳 %d건, 앞 사흘 하루 %d건): %s", "알림" if send else "미룸" if yes else "보류", "AI" if answer else "규칙", c["n"], c["heat"], c["before"],
                     (alerts[-1]["title_ko"] if send else None) or c["rows"][0]["title"][:90])
        if send or (said is not None and not yes):  # 보내려다 겹치거나 하루치가 차서 미룬 것도 적지 않는다: 자리가 나면 다시 본다
            judged[c["key"]] = {"at": now.isoformat(timespec="seconds"), "n": c["n"], "links": [x["link"] for x in c["rows"]]}
    return {**data, "alerts": alerts, "judged": judged}


# ---------------------------------------------------------------- 받기 · 내주기

def fetch() -> tuple[list[dict], int]:
    def one(feed):
        try:
            return W._fetch_direct(feed)
        except Exception as e:  # 한 곳이 막혀도 나머지로 본다
            log.info("해외 속보 %s 못 읽음(%s)", feed[0], type(e).__name__)
            return None
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        got = list(ex.map(one, FEEDS))
    return [x for rows in got if rows for x in rows], sum(rows is None for rows in got)


_lock = threading.Lock()
_data: dict | None = None
_running = False
_tried: datetime | None = None


def _load() -> dict:
    global _data
    if _data is None:
        try:
            raw = json.loads(PATH.read_text(encoding="utf-8"))
            _data = raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            _data = {}
    return _data


def refresh(now: datetime) -> dict:
    items, _ = fetch()
    with _lock:
        data = dict(_load())
    data["pool"] = merge(data.get("pool", []), [*items, *W.latest()], now)
    return {**decide(data, now), "checked": now.isoformat(timespec="seconds") if items else data.get("checked")}


def refresh_soon(now: datetime) -> None:
    """10분마다 뒤에서 한 번(1분 갱신을 막지 않게)."""
    global _running, _tried
    with _lock:
        if _running or (_tried and now - _tried < EVERY):
            return
        _running, _tried = True, now

    def run():
        global _data, _running
        try:
            data = refresh(now)
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, PATH)
            with _lock:
                _data = data
        except Exception:
            log.exception("해외 속보 갱신 실패")
        finally:
            with _lock:
                _running = False
    threading.Thread(target=run, name="breaking", daemon=True).start()


FIELDS = ("id", "kind", "at", "title", "title_ko", "summary_ko", "source", "url", "published", "outlets", "also")


def view(now: datetime) -> dict:
    """화면에 줄 것: 이틀 안의 알림, 새것부터."""
    with _lock:
        alerts = list(_load().get("alerts", []))
        checked = _load().get("checked")
    live = [a for a in alerts if (at := _when(a.get("at"))) and timedelta(0) <= now - at < KEEP]
    return {"now": now.isoformat(timespec="seconds"), "checked": checked,
            "items": [{**{k: a.get(k) for k in FIELDS}, "until": (_when(a["at"]) + KEEP).isoformat(timespec="seconds")}
                      for a in sorted(live, key=lambda a: a["at"], reverse=True)]}
