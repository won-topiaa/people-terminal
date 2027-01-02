"""Optional browser checks for the static terminal; requests never leave the fixture."""
import json
import math
import re
import sys
import unittest
from datetime import datetime
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

import server
from terminal import investors as INV

try:
    from playwright.sync_api import sync_playwright
except ModuleNotFoundError:
    sync_playwright = None

WEB = Path(__file__).resolve().parents[1] / "web"
SITE = "http://terminal.test/"
# 글자가 단추 가운데에서 위아래·좌우로 벗어난 만큼(px)
OFF_CENTRE = """e => { const range = document.createRange(); range.selectNodeContents(e); const text = range.getBoundingClientRect(), box = e.getBoundingClientRect();
  return Math.max(Math.abs(text.x + text.width / 2 - box.x - box.width / 2), Math.abs(text.y + text.height / 2 - box.y - box.height / 2)); }"""
# 세션의 첫 방문은 사이트 소개부터 열린다. 소개를 이미 본 세션으로 두고 대시보드부터 시험한다.
INTRO_SEEN = 'try { sessionStorage.setItem("pt.terminal", "1"); } catch (_) {}'
STORY = {"title": "Original headline", "title_ko": "번역 제목", "summary": "Original summary",
         "summary_ko": "번역 요약", "source": "Example", "link": "https://example.org/story"}
NOW = "2026-11-24T16:00:00+09:00"
DATA = {"now": NOW, "mode": "EVENING", "mode_label": "퇴근 브리핑", "briefing": {
    "temperature": {"score": 50}, "label": "중립", "lines": ["브리핑 원문"]},
    "indices": [{"key": "KOSPI", "name": "코스피", "value": 2500, "change_pct": 0.5}],
    "macro": [], "sources": [], "world": {"by": "ai", "articles": [STORY]}}
STOCK = {"code": "017670", "name": "SK텔레콤", "name_en": "SK Telecom", "ticker": "017670.KS", "market": "KOSPI",
         "price": 66900, "price_usd": 50.43, "fx": 1326.6, "fx_as_of": "2026-11-24T06:48:00+09:00", "change_pct": -0.74, "as_of": NOW, "spark": [1, 2, 3], "cap": 143695, "cap_usd_bn": 10.8,
         "per": 10.9, "cns_per": 10.09, "pbr": 0.92, "div": None, "dps": None, "high52": 140300, "low52": 52200,
         "hold": 35.0, "hold_chg20": -0.31, "limit_rate": 71.4, "net": 151.0, "net5": -147.0,
         "flows": [{"date": "20261127", "net": -50.0, "hold": 34.8}, {"date": "20261130", "net": 151.0, "hold": 35.0}], "adr": {"ticker": "SKM", "code": "SKM"},
         "overnight": {"price": 27.49, "change_pct": 1.59}, "earnings": None, "naver": "https://m.stock.naver.com/x",
         "filings": [{"rcept_no": "1", "date": "20261029", "title": "현금ㆍ현물배당결정", "kind": "dividend", "kind_ko": "배당", "kind_en": "Dividend",
                      "summary_ko": None, "summary_en": None, "by": "rules", "url": "https://dart.fss.or.kr/x"}]}
def group(gid, name, name_en, *rows):
    """그룹 지도 한 그룹. rows: (종목 코드, 이름, 영어 이름, 등락, 최대주주 합계, {주주 코드: 지분})"""
    names = {code: {"code": code, "name": ko, "name_en": en} for code, ko, en, *_ in rows}
    return {"id": gid, "name": name, "name_en": name_en, "members": [
        {**names[code], "price": 100000, "change_pct": change, "report": "2026-11014", "related": related,
         "owners": [{**names[o], "pct": pct} for o, pct in owners.items()]} for code, _, _, change, related, owners in rows]}


GROUPS = {"at": NOW, "groups": [
    group("samsung", "삼성", "Samsung", ("028260", "삼성물산", "Samsung C&T", 3.8, 37.72, {}),
          ("032830", "삼성생명", "Samsung Life Insurance", -2.0, 43.56, {"028260": 19.34}),
          ("005930", "삼성전자", "Samsung Electronics", 1.5, 19.69, {"032830": 8.51, "028260": 5.11})),
    group("hyundai", "현대차", "Hyundai Motor", ("012330", "현대모비스", "Hyundai Mobis", 0.2, 33.03, {"000270": 18.29}),  # 서로 물린 지분
          ("005380", "현대차", "Hyundai Motor", 0.1, 30.86, {"012330": 22.5}), ("000270", "기아", "Kia", 0.0, 36.99, {"005380": 35.17}))],
    "prefs": [{"common": "005930", "pref": "005935", "name": "삼성전자", "name_en": "Samsung Electronics", "pref_name": "삼성전자우",
               "common_price": 194600, "pref_price": 159200, "discount": 18.2}]}
ETF = {"at": NOW, "sectors": [{"id": "semi", "name": "반도체", "today": 1, "m1": 2,
       "m3": 3, "count": 1, "etfs": [{"name": "ETF A", "vol": 1}]}]}
EARNINGS_FILING = {"code": "017670", "corp": "SK텔레콤", "corp_en": "SK Telecom", "date": "20261124",
                   "kind": "earnings", "kind_ko": "실적", "kind_en": "Earnings", "title": "영업실적",
                   "summary_en": "Preliminary earnings", "by": "ai", "url": "https://dart.fss.or.kr/earnings"}
RESEARCH = {
    "filings": {"at": NOW, "days": 7, "return_days": 90, "partial": False, "return_partial": True,
                "major": [EARNINGS_FILING] * 9, "returns": [{
                    "code": "005930", "corp": "삼성전자", "corp_en": "Samsung Electronics", "date": "20261024",
                    "kind": "buyback", "kind_ko": "자사주 소각 결정", "kind_en": "Share cancellation decision", "title": "주식소각결정", "corrected": True,
                    "url": "https://dart.fss.or.kr/cancellation"}]},
    "semiconductor_exports": {"as_of": "2026-10", "change_pct": 12.3, "url": "https://ecos.bok.or.kr/"},
    "industry_exports": {"at": NOW, "releases": [
        {"kind": "20d", "start": "2026-11-01", "end": "2026-11-20", "workdays": 16.0, "workdays_prev": 15.5,
         "industry_error": True, "url": "https://www.customs.go.kr/latest", "industries": None},
        {"kind": "10d", "start": "2026-11-01", "end": "2026-11-10", "workdays": 7.5, "workdays_prev": 7.0,
         "industry_error": False, "url": "https://www.customs.go.kr/release",
         "industries": [{"name": "반도체", "exports_usd_m": 16632, "yoy_pct": 331.2, "daily_avg_yoy": 302.5},
                        {"name": "승용차", "exports_usd_m": 1474, "yoy_pct": -4.3, "daily_avg_yoy": -10.7}]}]},
    "industry_cycle": {"through": "2026-10", "source": "Bank of Korea ECOS / Statistics Korea",
        "source_url": "https://ecos.bok.or.kr/", "series": {
            "semiconductors": {"industry_ko": "전자부품, 컴퓨터, 영상 음향 및 통신장비 제조업",
                "industry_en": "Electronics, computers, video, audio and communications equipment manufacturing",
                "mapping_ko": "반도체를 포함하지만 컴퓨터·영상·통신장비도 포함하는 넓은 대리지표입니다.",
                "mapping_en": "Broad proxy that includes semiconductors as well as computers, video and communications equipment.",
                "rows": [{"month": "2025-01", "production_yoy_pct": 10.0, "inventory_yoy_pct": 3.0},
                         {"month": "2026-10", "production_yoy_pct": 12.5, "inventory_yoy_pct": 22.3}]},
            "passenger_cars": {"industry_ko": "자동차 및 트레일러 제조업",
                "industry_en": "Motor vehicles and trailers manufacturing",
                "mapping_ko": "승용차 외 자동차·트레일러를 포함하는 산업 분류입니다.",
                "mapping_en": "Industry classification includes vehicles and trailers beyond passenger cars.",
                "rows": [{"month": "2025-01", "production_yoy_pct": 1.0, "inventory_yoy_pct": -2.0}]},
            "ships": {"industry_ko": "기타 운송장비 제조업",
                "industry_en": "Other transportation equipment manufacturing",
                "mapping_ko": "선박 외 운송장비도 포함합니다. 이 분류에는 재고지수가 제공되지 않습니다.",
                "mapping_en": "Includes transportation equipment beyond ships. No inventory index is published for this category.",
                "rows": [{"month": "2025-01", "production_yoy_pct": 3.0, "inventory_yoy_pct": None}]}}},
    "companies": {"date": NOW, "rows": [{"code": "017670", "name": "SK텔레콤", "name_en": "SK Telecom",
                  "pbr": 0.92, "div": None, "url": STOCK["naver"]}]}}


def onchain_row(symbol, name, name_en, **extra):
    return {"symbol": symbol, "name": name, "name_en": name_en, "price": 141.15, "change_pct": 1.2, "oi_usd": 25_400_000,
            "volume_usd": 1e6, "venues": ["xyz"], "funding_apr": -23.4, "bias": "short", "spark": [1, 2, 3], **extra}


ONCHAIN = {"at": NOW, "usdkrw": 1319.4, "errors": [], "source": "Hyperliquid",
           "korea": [onchain_row("SMSN", "삼성전자", "Samsung Electronics", code="005930", krx_close=186200,
                                 krx_status="CLOSE", krw=186235, gap_pct=0.02)],
           "us": [onchain_row("NVDA", "엔비디아", "NVIDIA", bias="long", funding_apr=18.1)],
           "trends": {"prices": [
               {"at": "2026-11-24T05:00:00+00:00", "values": {"BTC": 0, "ETH": 0, "xyz:SKHX": 0, "xyz:SMSN": 0}},
               {"at": "2026-11-24T06:00:00+00:00", "values": {"BTC": 1, "ETH": 2, "xyz:SKHX": -1, "xyz:SMSN": 0.5}}],
               "market_history": [
                   {"at": "2026-11-24T05:00:00+00:00", "markets": {"SKHX": {"oi_usd": 100000, "funding_apr": 1}}},
                   {"at": "2026-11-24T06:00:00+00:00", "markets": {"SKHX": {"oi_usd": 110000, "funding_apr": 2}}}]},
           "spillover": {"status": "ready", "sampled_at": NOW, "interval_minutes": 5,
                         "events": [{"at": NOW, "drivers": ["BTC"], "moves_pct": {"BTC": -3.2},
                                     "status": "complete", "results": [
                                         {"symbol": "xyz:SKHX", "crypto_long": {"ready": True, "accounts": 5, "median_change_pct": -12.0},
                                          "no_crypto_long": {"ready": True, "accounts": 6, "median_change_pct": -2.0}}]}]}}

POLITICS_LABELS = {
    "categories": [{"key": "security", "name": "북한·안보", "name_en": "North Korea & security"},
                   {"key": "diplomacy", "name": "외교·통상", "name_en": "Diplomacy & trade"},
                   {"key": "markets", "name": "증시 제도", "name_en": "Market rules"}],
    "sectors": {"market": {"name": "증시 전반", "name_en": "Broad market", "discover": None},
                "defense": {"name": "방산", "name_en": "Defense", "discover": "industry/theme-defense"},
                "holding": {"name": "지주사·주주환원", "name_en": "Holding cos & shareholder returns", "discover": None},
                "travel": {"name": "화장품·여행", "name_en": "Cosmetics & travel", "discover": "industry/theme-beauty"}},
    "sources": [{"name": "연합뉴스", "name_en": "Yonhap"}, {"name": "구글 뉴스 검색", "name_en": "Google News search"}]}


def politics_issue(iid, category, headline, headline_en, impacts, **extra):
    return {"id": iid, "category": category, "headline": headline, "headline_en": headline_en,
            "summary": f"{headline} 요약입니다.", "summary_en": f"{headline_en} summary." if headline_en else None,
            "count": 2, "sources": ["연합뉴스"], "impacts": impacts, "companies": [], "latest": "2026-12-11T18:56+09:00",
            "articles": [{"title": f"{headline} 원문", "title_en": f"{headline_en} report" if headline_en else None,
                          "source": "연합뉴스", "source_en": "Yonhap",
                          "link": f"https://example.org/{iid}", "published": "2026-12-11T18:56+09:00"}], **extra}


POLITICS = {"at": "2026-12-11T20:30:00+09:00", "ai_at": "2026-12-11T20:30:00+09:00", "by": "ai", "model": "gemini-test",
            "hours": 24, "headlines": 170, "partial": False, "issues": [
    politics_issue("a1", "markets", "상속세법 개정 논의", "Inheritance-tax revision debated",
                   [{"sector": "holding", "direction": "positive", "why": "주주환원이 늘 수 있습니다.", "why_en": "Payouts could rise."}],
                   companies=[{"code": "028260", "name": "삼성물산", "name_en": "Samsung C&T"}],
                   stocks=[{"code": "034730", "name": "SK", "name_en": "SK Inc.", "sector": "holding"}]),
    politics_issue("b2", "security", "북한 탄도미사일 발사", "North Korea fires ballistic missiles",
                   [{"sector": "defense", "direction": "mixed", "why": "관심이 커질 수 있습니다.", "why_en": "Attention could rise."},
                    {"sector": "market", "direction": "negative", "why": "위험 회피가 커질 수 있습니다.", "why_en": None}]),
    politics_issue("c3", "diplomacy", "한중 FTA 후속 협상 타결", None,
                   [{"sector": "travel", "direction": "positive", "why": "중국 관광 수요가 늘 수 있습니다.", "why_en": None}])],
    **POLITICS_LABELS}


DEMO_ACCOUNT = {
    "start": "2025-01-02", "currency": "USD", "invested": 98994.82, "value": 217225.91, "return_pct": 119.43,
    "day": {"change": -9981.94, "change_pct": -4.39}, "m3": {"from": "2026-09-11", "change": -79055.46, "change_pct": -26.68},
    "curve": [296281.37, 284746.65, 301368.55, 223051.31, 217225.91], "as_of": NOW,
    "holdings": [{"code": "000660", "name": "SK하이닉스", "name_en": "SK hynix", "label": "SKH", "nation": "KOR",
                  "shares": 86, "value": 77462.28, "return_pct": 674.7, "weight_pct": 35.66},
                 {"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "label": "SEC", "nation": "KOR",
                  "shares": 275, "value": 37237.85, "return_pct": 273.4, "weight_pct": 17.14}] + [
                 {"code": f"T{i}", "name": f"종목{i}", "name_en": f"Stock {i}", "label": f"T{i}", "nation": "USA",
                  "shares": 1, "value": 12815.7, "return_pct": 1.0, "weight_pct": 5.9} for i in range(8)]}

def holding(code, name, name_en, label, nation, price, value):
    return {"code": code, "name": name, "name_en": name_en, "label": label, "nation": nation,
            "currency": "KRW" if nation == "KOR" else "USD", "shares": 10, "price": price, "change_pct": -2.0,
            "avg_price": price * 0.8, "value": value, "day_change": -1.0, "cost": 50.0, "gain": value - 50, "gain_pct": (value / 50 - 1) * 100,
            "fx_gain": 4.0 if nation == "KOR" else 0.0, "irr_pct": 12.0, "weight_pct": 50.0,
            "lots": [{"date": "2025-01-02", "shares": 10, "price": price * 0.8, "cost": 50.0}]}


# 포트폴리오 화면(데모·내 포트폴리오 같은 모양): 추이(history)와 종목별 거래까지
TRACKED = {"currency": "USD", "start": "2025-01-02", "value": 130.0, "cost": 100.0, "day": {"change": -2.0, "change_pct": -1.5},
           "gain": 30.0, "gain_pct": 30.0, "price_gain": 26.0, "fx_gain": 4.0, "fx": 1400.0, "irr_pct": 15.5, "as_of": NOW,
           "holdings": [holding("005930", "삼성전자", "Samsung Electronics", "SEC", "KOR", 84000, 70.0),
                        holding("AAPL.O", "애플", "Apple", "AAPL", "USA", 120.0, 60.0)],
           "history": {"dates": ["2025-01-02", "2025-06-02", "2026-11-25"], "value": [100, 110, 130],
                       "cost": [100, 100, 100], "parts": [[50, 50], [55, 55], [70, 60]]}}


# 한국어를 고른 방문자(새 방문자는 영어로 시작). 주소의 ?lang과 화면에서 바꾼 선택은 그대로 따른다
CHOSE_KOREAN = 'try { localStorage.getItem("pt.lang") || localStorage.setItem("pt.lang", "ko"); } catch (e) {}'
# 대시보드 기본은 '핵심 칸만'이다. 칸별 시험은 '모든 칸'을 고른 방문자로(핵심만 보기는 따로 시험)
ALL_PANELS = 'try { localStorage.getItem("pt.dashView") || localStorage.setItem("pt.dashView", "all"); } catch (e) {}'


def pattern_match(code, name, name_en, score, bars=60, overlays=None, market="KOSPI"):
    """차트 패턴 카드 하나: 날짜·시가·고가·저가·종가가 봉 번호로 정해지는 가짜 일봉."""
    days = [f"2026-{9 + i // 28:02d}-{1 + i % 28:02d}" for i in range(bars)]
    close = [1000 + 10 * ((i * 7) % 13) for i in range(bars)]
    return {"code": code, "name": name, "name_en": name_en, "market": market, "score": score,
            "summary": "쌍바닥 1,000 · 1,010 · 넥라인 1,120", "summary_en": "Double bottom 1,000 · 1,010 · neckline 1,120",
            "overlays": overlays or [{"name": "넥라인", "points": [[10, 1120], [bars - 1, 1120]]},
                                     {"name": "골격", "points": [[10, 1000], [20, 1120], [30, 1010]]}],
            "dates": days, "o": [c - 5 for c in close], "h": [c + 20 for c in close], "l": [c - 20 for c in close], "c": close}


PATTERN_KEYS = ["downtrend_break", "uptrend_break", "head_shoulders", "inv_head_shoulders", "double_top", "double_bottom",
                "triple_top", "triple_bottom", "triangle", "wedge", "rectangle", "flag", "cup_handle", "stage2"]
PATTERNS = {"status": "ready", "refreshing": False, "progress": None, "at": "2026-12-30T16:43:00+09:00", "day": "2026-12-30",
            "universe": 330, "scanned": 315, "errors": [], "top": 8, "keys": PATTERN_KEYS, "mega": 30, "liquid": 300,
            "counts": {**{key: 0 for key in PATTERN_KEYS}, "double_bottom": 12, "flag": 1},
            "matches": {"double_bottom": [pattern_match("005930", "삼성전자", "Samsung Electronics", 88.6),
                                          pattern_match("247540", "에코프로비엠", None, 61.2, market="KOSDAQ")],
                        "flag": [pattern_match("000660", "SK하이닉스", "SK hynix", 74.0, bars=112, overlays=[
                            {"name": "깃발 위쪽 선", "points": [[92, 1130], [111, 1110]]},
                            {"name": "깃발 아래쪽 선", "points": [[92, 1040], [111, 1030]]},
                            {"name": "깃대", "points": [[12, 900], [92, 1130]]}])]}}



def us_pattern_match(code, name, name_en, score, market="NASDAQ", reuters=None, bars=60, long_day=None):
    """미국 종목 카드: 값은 달러(센트까지), 영어 이름과 네이버 종목 화면 주소가 같이 온다.
    long_day = 값이 열 배(자릿수가 하나 더)인 날: 좁은 화면에서 읽기 줄의 줄 수가 달라지는 날."""
    base = pattern_match(code, name, name_en, score, bars=bars, market=market)
    close = [(10 if i == long_day else 1) * (100.5 + 1.25 * ((i * 7) % 13)) for i in range(bars)]
    return {**base, "url": "https://m.stock.naver.com/worldstock/stock/" + (reuters or code),
            "summary": "쌍바닥 100.50 · 101.75 · 넥라인 112.25", "summary_en": "Double bottom 100.50 · 101.75 · neckline 112.25",
            "overlays": [{"name": "넥라인", "points": [[10, 112.25], [bars - 1, 112.25]]},
                         {"name": "골격", "points": [[10, 100.5], [20, 112.25], [30, 101.75]]}],
            "o": [round(c - 0.5, 2) for c in close], "h": [round(c + 2.25, 2) for c in close],
            "l": [round(c - 2.25, 2) for c in close], "c": close}


PATTERNS_US = {"status": "ready", "refreshing": False, "progress": None, "at": "2026-12-31T07:03:00+09:00", "day": "2026-12-30",
               "universe": 300, "scanned": 299, "errors": [], "top": 8, "keys": PATTERN_KEYS, "caps": 300, "market": "us",
               "counts": {**{key: 0 for key in PATTERN_KEYS}, "double_bottom": 3, "wedge": 1},
               "matches": {"double_bottom": [us_pattern_match("AAPL", "애플", "Apple", 91.4, reuters="AAPL.O", long_day=1),
                                             us_pattern_match("BRK.B", "버크셔 해서웨이", "Berkshire Hathaway", 80.0, market="NYSE", reuters="BRKb"),
                                             us_pattern_match("IMO", "임페리얼 오일", None, 55.5, market="AMEX", reuters="IMO.A")],
                           "wedge": [us_pattern_match("TSM", "TSMC", "Taiwan Semiconductor", 70.0, market="NYSE")]}}

# 첫 화면(사이트 소개)은 따로 시험하고, 나머지 시험은 소개를 본 세션으로 대시보드부터 연다
@unittest.skipUnless(sync_playwright, "optional: install playwright and its Chromium browser")
class WebLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        cls.addClassCleanup(cls.driver.stop)
        cls.browser = cls.driver.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        # 한국어를 고른 적 있는 방문자로(새 방문자의 기본은 영어 — 따로 시험)
        context = self.browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR")
        context.add_init_script(INTRO_SEEN)
        context.add_init_script(ALL_PANELS)
        context.add_init_script(CHOSE_KOREAN)
        self.addCleanup(context.close)
        self.offline = False
        self.data = DATA
        self.research = RESEARCH
        self.research_snapshot = None
        self.onchain = ONCHAIN
        self.politics = POLITICS
        self.patterns = None             # 차트 패턴: 한국 결과(없으면 서버가 404)
        self.patterns_us = None          # 차트 패턴: 미국 결과
        self.pattern_requests = []       # 화면이 물은 것: "kr"(요약만) · "kr/double_bottom" · "us" · "us/flag"
        self.pattern_hold = set()        # 답을 붙잡아 둘 시장(늦게 오는 답 시험). 붙잡은 답은 pattern_held 의 함수를 불러 보낸다
        self.pattern_held = []
        self.hold_files = set()          # 늦게 보낼 파일 이름(예: 중국어 번역표 i18n-zh.js). 붙잡은 것은 held_files 의 함수를 불러 보낸다
        self.held_files = []
        self.investors = None
        self.demo = None
        self.chat_status = None
        self.chat_requests = []
        self.stock = STOCK
        self.screener = None
        self.targets = None
        self.releases = None
        self.breaking = None             # 해외 속보 알림(/api/alerts의 breaking)
        context.route("**/*", self.serve)
        self.page = context.new_page()
        errors = []
        self.page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(self.assertEqual, errors, [])
        self.page.set_default_timeout(5000)

    def test_world_rate_limit_notice_in_both_languages(self):
        notice = "해외 Google News: HTTP 429 (요청 제한 · 자동 재시도)"
        self.data = {**DATA, "errors": [notice]}
        self.page.goto(SITE + "?view=terminal&lang=ko")
        status = self.page.locator("#sourceStatus")
        status.wait_for()
        self.assertFalse(self.page.locator("#errors").is_visible())
        status.locator("summary").click()
        self.page.locator("#errors").filter(has_text="요청 제한").wait_for()
        self.assertIn("HTTP 429", self.page.locator("#errors").inner_text())
        self.page.locator("#languageBtn").click()
        errors = self.page.locator("#errors").inner_text()
        self.assertIn("World news: Google News: HTTP 429 (rate limited; retrying automatically)", errors)
        self.assertNotRegex(errors, r"[가-힣]")
        self.assertEqual(status.locator("summary").inner_text(), "Data collection status (1)")
        self.assertIn("Original headline", self.page.locator("#world").inner_text())
        status.locator("summary").click()
        self.assertFalse(self.page.locator("#errors").is_visible())
        status.locator("summary").focus()
        self.page.keyboard.press("Enter")
        self.assertTrue(self.page.locator("#errors").is_visible())
        self.page.evaluate("renderFoot({...DATA, errors: []})")
        self.assertFalse(status.is_visible())
        self.page.evaluate("renderFoot({...DATA, errors: ['영문 한국 뉴스 Yonhap: ConnectionError']})")
        self.assertTrue(status.is_visible())
        self.assertFalse(self.page.locator("#errors").is_visible())
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.locator("#m .m-fullbtn").click()
        status.locator("summary").click()
        self.assertIn("Korean news in English: Yonhap: ConnectionError", self.page.locator("#errors").inner_text())

    def test_server_english_first_copy_switches_back_to_korean(self):
        # 언어 지정 없는 주소는 서버가 영어 첫 문구로 보낸다(크롤러용). 한국어를 고른 방문자에겐 원문(data-ko)으로 되돌린다
        raw = server.page_html("etf.html")
        self.assertIn('<h1 data-ko="ETF 섹터">ETF sectors</h1>', raw)
        self.assertIn('aria-label="Menu" data-ko-aria-label="메뉴"', raw)
        page = self.page
        page.goto(SITE + "etf.html")
        nav = page.locator(".tb-nav")
        self.assertEqual(page.locator("main h1, h1").first.inner_text(), "ETF 섹터")
        self.assertEqual(nav.get_attribute("aria-label"), "메뉴")
        back = page.locator("a.back")
        self.assertEqual(back.inner_text(), "← 터미널")
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("h1").first.inner_text(), "ETF sectors")
        self.assertEqual(nav.get_attribute("aria-label"), "Menu")
        self.assertEqual(back.inner_text(), "← Terminal")
        page.locator("#languageBtn").click()
        self.assertEqual(back.inner_text(), "← 터미널")

    def test_chinese_button_translates_screen_and_returns_to_english_and_korean(self):
        # 언어 버튼은 지금 언어를 뺀 나머지 둘: 한국어 화면 = EN·中. 중국어는 번역표(i18n-zh.js)를 그때 받아 화면 문구를 바꾼다
        page = self.page
        page.goto(SITE + "etf.html")
        first, more = page.locator("#languageBtn"), page.locator("#languageBtnMore")
        self.assertEqual([first.inner_text(), more.inner_text()], ["EN", "中"])
        more.click()
        page.wait_for_function("document.querySelector('h1').textContent === 'ETF 板块'")
        self.assertEqual(page.evaluate("document.documentElement.lang"), "zh-Hans")
        self.assertEqual(page.locator(".tb-nav").get_attribute("aria-label"), "菜单")
        self.assertEqual(page.locator("a.back").inner_text(), "← 终端")
        self.assertEqual([first.inner_text(), more.inner_text()], ["한", "EN"])
        self.assertEqual(page.evaluate("[localStorage.getItem('pt.lang'), document.cookie.includes('pt_lang=zh')]"), ["zh", True])
        # 변수가 든 문구는 규칙으로, 번역표에 없는 글은 영어로, 서버 자료에 쓰는 언어는 영어
        self.assertEqual(page.evaluate("[t('3종목', '3 stocks'), t('없는 글', 'No such copy'), dataLang(), nameOf({name: '삼성전자', name_en: 'Samsung Electronics'})]"),
                         ["3 只股票", "No such copy", "en", "三星电子"])
        more.click()
        self.assertEqual(page.locator("h1").first.inner_text(), "ETF sectors")
        self.assertEqual([first.inner_text(), more.inner_text()], ["한", "中"])
        first.click()
        self.assertEqual(page.locator("h1").first.inner_text(), "ETF 섹터")
        # 중국어를 고른 사람은 다음 방문도 중국어(영어 HTML을 받아 번역표를 받은 뒤 보인다)
        page.goto(SITE + "guide.html?lang=zh")
        page.wait_for_function("document.querySelector('h1').textContent.includes('韩国市场入门')")
        self.assertFalse(page.evaluate("document.documentElement.classList.contains('lang-swap')"))
        # 괄호에 잡힌 말에 $& 같은 글자가 있어도 그대로 들어간다(치환 특수문자로 읽지 않는다)
        self.assertEqual(page.evaluate("t('x', 'Also covered by A$&B')"), "A$&B 也有报道")
        # 개인정보처리방침은 i18n.js 없이 영문 판을 번역표로 바꾼다
        page.goto(SITE + "privacy.html")
        page.wait_for_function("document.querySelector('h1 [data-l=en], h1').textContent.includes('隐私政策')")
        self.assertEqual(page.evaluate("[document.documentElement.lang, document.title]"), ["zh-Hans", "隐私政策 · worker's terminal"])

    def serve(self, route):
        path = route.request.url.removeprefix(SITE).partition("?")[0]
        if path == "api/community/session":
            route.fulfill(content_type="application/json", body=json.dumps({"member": None, "google_client_id": None}))
            return
        if path == "api/community/topics":
            route.fulfill(content_type="application/json", body=json.dumps({
                "items": [{"id": 42, "title": "<img src=x onerror=alert(1)>", "author": "Investor-a1b2c3d4",
                           "created": 1797000000, "replies": 1}], "next": None}))
            return
        if path == "api/community/topics/42":
            route.fulfill(content_type="application/json", body=json.dumps({
                "topic": {"id": 42, "title": "<img src=x onerror=alert(1)>", "body": "Public body",
                          "author": "Investor-a1b2c3d4", "created": 1797000000},
                "replies": {"items": [{"id": 7, "body": "<script>unsafe</script>", "author": "Investor-e5f6a7b8",
                                       "created": 1797000001}], "next": None}}))
            return
        if path == "api/ask/status" and self.chat_status is not None:
            route.fulfill(content_type="application/json", body=json.dumps(self.chat_status))
            return
        if path == "api/ask" and self.chat_status is not None:
            self.chat_requests.append(route.request.post_data_json)
            quota = {}
            if self.chat_status.get("public"):
                self.chat_status["remaining"] = max(0, self.chat_status["remaining"] - 1)
                quota = {"remaining": self.chat_status["remaining"]}
            events = [{"type": "status", "status": "web_search"}, {"type": "text", "text": "**Research** result"},
                      {"type": "text", "text": " More context"}, {
                "type": "done",
                "parts": [{"text": "**Research** result", "citations": [{"title": "Source", "url": "https://example.org/news"}]},
                          {"text": " More context", "citations": [{"title": "Source", "url": "https://example.org/news"}]}],
                "web_search_failed": True, "market_as_of": NOW,
                "site_sources": [{"title": "Samsung", "url": "https://example.org/stock", "as_of": NOW}], **quota}]
            route.fulfill(content_type="application/x-ndjson", body="\n".join(map(json.dumps, events)) + "\n")
            return
        if path == "api/patterns" and not self.offline:
            query = parse_qs(urlsplit(route.request.url).query)
            market, key = query.get("market", [None])[0], query.get("pattern", [None])[0]
            source = {"kr": self.patterns, "us": self.patterns_us}.get(market)   # 화면은 늘 시장을 적어 묻는다
            if source is not None:
                self.pattern_requests.append(f"{market}/{key}" if key else market)
                body = {"market": market, **{k: v for k, v in source.items() if k != "matches"}}
                if key:
                    body.update(pattern=key, matches=source["matches"].get(key, []))
                send = lambda: route.fulfill(content_type="application/json", body=json.dumps(body))
                if market in self.pattern_hold:
                    self.pattern_held.append(send)
                else:
                    send()
                return
        payload = {"api/terminal": self.data, "api/etf": ETF, "api/search": [], "api/stock": self.stock, "api/groups": GROUPS,
                   "api/research": self.research, "data/research.json": self.research_snapshot,
                   "api/onchain": self.onchain, "api/politics": self.politics, "api/investors": self.investors, "api/portfolio/demo": self.demo,
                   "api/screener": self.screener, "api/stock/targets": self.targets, "api/alerts": self.alerts()}.get(path)
        if payload is not None and not self.offline:
            route.fulfill(content_type="application/json", body=json.dumps(payload))
        elif (path or "index.html") in server.EN_META:
            # 운영과 같이 서버가 고친 HTML(언어 지정 없으면 영어 첫 문구 + data-ko 원문)
            query = parse_qs(urlsplit(route.request.url).query)
            route.fulfill(content_type="text/html; charset=utf-8",
                          body=server.page_html(path or "index.html", *(query.get(k, [None])[0] for k in ("lang", "code"))))
        elif path in {p.name for p in WEB.iterdir() if p.is_file()}:
            if path in self.hold_files:
                self.held_files.append(lambda: route.fulfill(path=WEB / path))
            else:
                route.fulfill(path=WEB / path)
        else:
            route.fulfill(status=404, body="")

    def alerts(self):
        # 서버 /api/alerts와 같은 모양: 시세 중 일정 칸만 + 실적 발표 + 해외 속보
        cal = {k: self.data[k] for k in ("now", "economic_calendar", "schedule", "checkpoints") if k in self.data} if self.data else None
        return {"calendar": cal, "releases": self.releases or {"now": NOW, "items": []}, "breaking": {"now": NOW, "items": self.breaking or []}}

    def test_investor_disclosures_filter_and_localize_on_mobile(self):
        self.investors = {"at": NOW, "status": "ready", "days": 90, "source_url": "https://opendart.fss.or.kr/",
            "managers": [
                {"id": "vanguard", "name": "뱅가드", "name_en": "Vanguard"},
                {"id": "blackrock", "name": "블랙록", "name_en": "BlackRock"}],
            "events": [{"id": "20261210000001", "manager": "blackrock", "reporter": "BlackRock Fund Advisors",
                        "name": "삼성전자", "name_en": "Samsung Electronics", "code": "005930", "market": "KOSPI",
                        "date": "2026-12-10", "ratio": 5.12, "ratio_change": 0.12, "quantity": 1234000,
                        "quantity_change": None, "corrected": True, "reason": "<script>unsafe</script>",
                        "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261210000001"}]}
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "investors.html?lang=en")
        page.get_by_role("button", name="Vanguard", exact=False).wait_for()
        self.assertIn("No matching filing", page.locator("#invManagers").inner_text())
        self.assertEqual(page.locator("#invTabs").count(), 0)
        page.get_by_role("button", name="BlackRock", exact=False).click()
        self.assertIn("Correction", page.locator("#invEvents").inner_text())
        self.assertIn("Not disclosed", page.locator("#invEvents").inner_text())
        self.assertIn("<script>unsafe</script>", page.locator("#invEvents").inner_text())
        self.assertEqual(page.locator("#invEvents script").count(), 0)
        self.assertEqual(page.locator("#invCharts svg circle").count(), 1)
        self.assertIn("005930", page.locator("#invEvents h3 a").get_attribute("href"))
        page.locator("#invSearch").fill("no-such-stock")
        self.assertEqual(page.locator(".inv-event").count(), 0)
        page.locator("#invSearch").fill("005930")
        self.assertEqual(page.locator(".inv-event").count(), 1)
        page.locator("#languageBtn").click()
        self.assertIn("정정 보고", page.locator("#invEvents").inner_text())
        self.assertEqual("투자자", page.locator("h1").inner_text())
        self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))

    def test_investor_manager_grid_is_compact_and_marks_selection(self):
        self.investors = {"at": NOW, "status": "ready", "days": 90,
            "source_url": "https://opendart.fss.or.kr/", "events": [],
            "managers": [
                {"id": "blackrock", "name": "블랙록", "name_en": "BlackRock"},
                {"id": "vanguard", "name": "뱅가드", "name_en": "Vanguard"},
                {"id": "fidelity", "name": "피델리티", "name_en": "Fidelity"},
                {"id": "capital", "name": "캐피탈 그룹", "name_en": "Capital Group"},
                {"id": "norges", "name": "노르웨이 중앙은행", "name_en": "Norges Bank"},
                {"id": "franklin", "name": "프랭클린 템플턴", "name_en": "Franklin Templeton"}]}
        page = self.page
        # 누르면 화면이 밀릴 수 있어 묶음 안에서의 자리로 잰다
        place = """buttons => { const grid = document.querySelector("#invManagers").getBoundingClientRect();
          return buttons.map(b => b.getBoundingClientRect()).map(b => ({x: b.x - grid.x, y: b.y - grid.y, width: b.width, height: b.height})); }"""
        for width in (320, 390, 760):
            page.set_viewport_size({"width": width, "height": 844})
            for language in ("ko", "en"):
                page.goto(SITE + f"investors.html?lang={language}")
                buttons = page.locator("#invManagers button")
                buttons.nth(6).wait_for()
                boxes = buttons.evaluate_all(place)
                self.assertEqual(len({box["y"] for box in boxes}), 3)
                self.assertTrue(all(44 <= box["height"] <= 90 for box in boxes))
                self.assertLessEqual(page.locator("#invManagers").bounding_box()["height"], 270)
                buttons.nth(5).click()
                selected = page.locator('#invManagers button[aria-pressed="true"]')
                self.assertEqual(selected.count(), 1)
                self.assertIn(self.investors["managers"][4]["name" if language == "ko" else "name_en"],
                              selected.inner_text())
                self.assertEqual(selected.evaluate("b => getComputedStyle(b).borderTopWidth"), "3px")
                self.assertEqual(buttons.first.evaluate("b => getComputedStyle(b).borderTopWidth"), "1px")
                self.assertEqual(boxes, buttons.evaluate_all(place))
                buttons.first.click()
                self.assertEqual(buttons.first.get_attribute("aria-pressed"), "true")
                self.assertEqual(buttons.nth(5).get_attribute("aria-pressed"), "false")
                self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))

    def test_investor_sectors_follow_the_selected_manager_in_every_language(self):
        """핵심 투자 업종: 발견 화면의 둥근 그림과 큰 것부터 적은 줄. 기관을 고르면 그 기관 것만. 펼친 줄은 다시 그려도 그대로."""
        def hold(manager, code, name, name_en, axis, sector, sector_en, value):
            return {"manager": manager, "code": code, "name": name, "name_en": name_en, "ratio": 5.01, "date": "2026-02-20", "value": value,
                    "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260220{code}", "axis": axis, "sector": sector, "sector_en": sector_en}
        chips, bank = ("chips", "반도체", "Chips"), ("financials", "금융", "Financials")
        self.investors = {"at": NOW, "status": "ready", "days": 90, "source_url": "https://opendart.fss.or.kr/", "events": [],
            "managers": [{"id": "blackrock", "name": "블랙록", "name_en": "BlackRock"}, {"id": "capital", "name": "캐피탈 그룹", "name_en": "Capital Group"},
                         {"id": "vanguard", "name": "뱅가드", "name_en": "Vanguard"}],
            "sectors": {"ready": True, "cap_date": "2026-12-09", "axes": [{"key": key, "name": ko, "name_en": en} for key, ko, en in (*INV.AXES, INV._OTHER)], "holdings": [
                hold("blackrock", "105560", "KB금융", "KB Financial Group", *bank, 1000), hold("capital", "105560", "KB금융", "KB Financial Group", *bank, 1000),
                hold("blackrock", "055550", "신한지주", "Shinhan Financial Group", *bank, 300), hold("capital", "086790", "하나금융지주", "Hana Financial Group", *bank, 200),
                hold("blackrock", "316140", "우리금융지주", "Woori Financial Group", *bank, 100), hold("blackrock", "000660", "SK하이닉스", "SK hynix", *chips, 6000),
                hold("blackrock", "035420", "NAVER", "NAVER", "tech", "인터넷·게임·소프트웨어", "Internet, games & software", 650),
                hold("blackrock", "005490", "POSCO홀딩스", "POSCO Holdings", "industry", "철강·금속", "Steel & metals", 400),
                hold("blackrock", "267260", "HD현대일렉트릭", "HD Hyundai Electric", "industry", "기계·전력기기", "Machinery & power equipment", 300),
                hold("blackrock", "278470", "에이피알", "APR", "consumer", "화장품", "Cosmetics", 47), hold("blackrock", "999999", "새 업종", "New kind", "other", "기타", "Other", 3)]}}
        page = self.page
        box, rows, figure = (page.locator(f"#invSectors {part}") for part in ("> p", ".inv-sector > summary", ".profile"))

        def shape():
            """그림에서 여섯 축의 길이를 거꾸로 읽는다: 가운데에서 잰 거리 → 가장 큰 업종을 1로 본 비율."""
            size = float(figure.locator("svg").get_attribute("width"))
            numbers = [float(x) for x in re.findall(r"-?[\d.]+", figure.locator(".profile-blob").get_attribute("d"))]
            points = [numbers[:2]] + [numbers[i + 4:i + 6] for i in range(2, len(numbers) - 6, 6)]
            return [round((math.dist(point, (size / 2, size / 2)) / (size * .37) - .12) / .88, 2) for point in points]

        for width in (320, 390, 1280):
            page.set_viewport_size({"width": width, "height": 844})
            for lang, title, names, note in (
                    ("ko", "전체 투자자 · 핵심 투자 업종", ["반도체", "금융", "산업재·소재", "IT·통신", "소비·서비스", "기타"], "5% 이상 보유 11건의 추정 평가액 비중 · 블랙록 보유분이 88%"),
                    ("en", "All investors · Core industries", ["Chips", "Financials", "Industrials", "Tech", "Consumer", "Other"],
                     "Share of estimated value across 11 stakes of 5% or more · BlackRock accounts for 88%"),
                    ("zh", "全部投资者 · 核心投资行业", ["半导体", "金融", "工业与材料", "科技与通信", "消费与服务", "其他"], "11 笔 5% 以上持股的估算市值占比 · 其中 BlackRock 占 88%")):
                with self.subTest(width=width, lang=lang):
                    page.goto(SITE + f"investors.html?lang={lang}")
                    page.locator("#invSectorTitle", has_text=title).wait_for()
                    self.assertEqual(rows.locator("b").all_inner_texts(), names)
                    self.assertEqual(rows.locator("strong").all_inner_texts(), ["60.0%", "26.0%", "7.0%", "6.5%", "0.5%", "<0.1%"])
                    self.assertEqual(box.first.inner_text(), note)
                    self.assertIn("2026-12-09", box.last.inner_text())
                    # 축 여섯은 늘 같은 자리. 보유가 없는 축(바이오·의료)의 이름은 흐리게, 모르는 업종(기타)은 그림에 없다
                    self.assertEqual(shape(), [1, .11, .12, 0, .01, .43])
                    self.assertEqual(figure.get_attribute("data-strong"), "chips")
                    self.assertEqual(figure.locator(".profile-axis.absent").count(), 1)
                    lengths = figure.locator(".profile-axis").evaluate_all("labels => labels.map(l => l.getComputedTextLength())")
                    self.assertEqual(len(lengths), 6)
                    self.assertTrue(all((a + b) / 2 < 260 * .37 * math.tau / 6 for a, b in zip(lengths, lengths[1:] + lengths[:1])), lengths)  # 이웃 이름과 겹치지 않는다
                    main = page.locator("main").inner_text()
                    if lang != "ko":
                        self.assertNotRegex(main, "[가-힣]")
                    if lang == "zh":
                        self.assertNotRegex(main, r"[A-Za-z]+ (of|the|in|are|only) [A-Za-z]+")  # 번역이 빠져 영어로 남은 문장
                    self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))
        # 줄을 누르면 그 업종의 보유 종목: 세부 업종(줄 이름과 같으면 뺀다)·기관·보유비율·공시 원문과 전체 중 비중
        page.goto(SITE + "investors.html?lang=ko")
        rows.nth(1).click()
        items = page.locator("#invSectors details[open] li:not(.head)")
        self.assertEqual(items.count(), 5)
        self.assertEqual([" ".join(items.nth(i).inner_text().split()) for i in (0, 4)],
                         ["KB금융 블랙록 · 보유비율 5.01% · 공시 2026-02-20 10.0%", "우리금융지주 블랙록 · 보유비율 5.01% · 공시 2026-02-20 1.0%"])
        self.assertEqual([a.get_attribute("href") for a in items.first.locator("a").all()],
                         ["stock.html?code=105560", "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260220105560"])
        self.assertIn("KB금융, 신한지주, 하나금융지주 외 1종목", rows.nth(1).inner_text())
        page.locator("#invSearch").fill("없는 종목")  # 찾기는 공시 목록만 거른다. 펼친 줄은 그대로
        self.assertEqual((rows.count(), items.count()), (6, 5))
        rows.nth(2).click()
        self.assertIn("철강·금속 · 블랙록 · 보유비율 5.01%", items.nth(5).inner_text())
        # 기관을 고르면 그 기관의 보유만으로 다시 나누고, 그림의 모양과 색도 바뀐다
        page.get_by_role("button", name="캐피탈 그룹").click()
        self.assertEqual(page.locator("#invSectorTitle").inner_text(), "캐피탈 그룹 · 핵심 투자 업종")
        self.assertEqual(rows.locator("strong").all_inner_texts(), ["100.0%"])
        self.assertEqual((shape(), figure.get_attribute("data-strong")), ([0, 0, 0, 0, 0, 1], "financials"))
        self.assertEqual([" ".join(x.split()) for x in items.all_inner_texts()],
                         ["KB금융 보유비율 5.01% · 공시 2026-02-20 83.3%", "하나금융지주 보유비율 5.01% · 공시 2026-02-20 16.7%"])
        self.assertNotIn("보유분이", box.first.inner_text())
        page.get_by_role("button", name="뱅가드").click()
        self.assertEqual((rows.count(), figure.count()), (0, 0))
        self.assertIn("미보유를 뜻하지 않습니다", box.inner_text())
        # 모르는 업종(기타)이 가장 커도 그림은 여섯 축 가운데 가장 큰 것을 원 끝에 맞춘다. 기타뿐이면 빈 그림
        held = self.investors["sectors"]["holdings"]
        held[-1]["value"] = 90000
        for holdings, expected in ((held, [1, .11, .12, 0, .01, .43]), (held[-1:], [0] * 6)):
            self.investors["sectors"]["holdings"] = holdings
            page.goto(SITE + "investors.html?lang=ko")
            rows.first.wait_for()
            self.assertEqual((rows.locator("b").first.inner_text(), shape()), ("기타", expected))

    def test_investor_sectors_wait_for_complete_data_or_stay_hidden(self):
        """2년 치가 다 모이기 전에는 비중을 그리지 않는다. 자료가 아예 없으면(예전 서버) 칸도 없다."""
        base = {"at": NOW, "status": "ready", "days": 90, "source_url": "https://opendart.fss.or.kr/", "events": [],
                "managers": [{"id": "blackrock", "name": "블랙록", "name_en": "BlackRock"}]}
        page = self.page
        for lang, text in (("ko", "지난 2년 공시와 시가총액을 모으는 중입니다"), ("en", "Collecting 2 years of filings"), ("zh", "正在收集过去 2 年的公告")):
            self.investors = {**base, "sectors": {"ready": False, "cap_date": None, "holdings": [], "axes": []}}
            page.goto(SITE + f"investors.html?lang={lang}")
            page.locator("#invSectors", has_text=text).wait_for()
            self.assertEqual(page.locator("#invSectors :is(details, svg)").count(), 0)
        for missing in (base, {**base, "sectors": None}):
            self.investors = missing
            page.goto(SITE + "investors.html?lang=en")
            page.get_by_role("button", name="BlackRock", exact=False).wait_for()
            self.assertTrue(page.locator("#invSectors").is_hidden())

    def test_investor_failure_never_shows_no_holdings(self):
        self.page.goto(SITE + "investors.html?lang=en")
        self.page.get_by_role("button", name="Retry", exact=True).wait_for()
        self.assertIn("Could not load disclosures", self.page.locator("#invStatus").inner_text())
        self.assertEqual(self.page.locator(".inv-event").count(), 0)
        self.investors = {"status": "unavailable", "days": 90, "managers": [], "events": [],
                          "source_url": "https://opendart.fss.or.kr/"}
        self.page.get_by_role("button", name="Retry", exact=True).click()
        self.page.wait_for_function("document.querySelector('#invStatus').textContent.includes('unavailable')")
        self.assertIn("Unknown does not mean no holdings", self.page.locator("#invStatus").inner_text())

    def test_plain_pages_keep_gaps_between_cards_and_centre_the_back_label(self):
        for name in ("liquidity.html", "semiconductor-exports.html", "backtest.html"):
            with self.subTest(page=name):
                self.page.goto(SITE + name + "?lang=ko")
                self.assertLess(self.page.locator("a.back").evaluate(OFF_CENTRE), 1.5)
                gaps = self.page.locator(".page > .panel:visible").evaluate_all("""cards => cards.slice(1).map((card, i) =>
                  card.getBoundingClientRect().top - cards[i].getBoundingClientRect().bottom)""")
                self.assertTrue(gaps and all(8 <= gap <= 24 for gap in gaps), gaps)

    def test_every_style_variable_is_defined(self):
        """없는 이름을 쓴 선언은 조용히 버려지거나 예비 색이 늘 쓰인다(알림 종 숫자가 처지고, 어두운 화면의 선이 하얗던 까닭)."""
        files = {path.name: path.read_text(encoding="utf-8") for path in WEB.glob("*.*") if path.suffix in (".css", ".js", ".html")}
        text = "\n".join(files.values())
        defined = {*re.findall(r"(--[\w-]+)\s*:", text), *re.findall(r"""["'`](--[\w-]+)["'`]""", text), "--toss-bottom"}  # 마지막 것은 toss/src/bridge.js가 넣는다
        used = {(name, var) for name, body in files.items() for var in re.findall(r"var\((--[\w-]+)[,)]", body)}
        self.assertGreater(len(used), 100)
        self.assertEqual(sorted((name, var) for name, var in used if var not in defined), [])

    def test_liquidity_comparison_and_detail(self):
        data = {"at": NOW, "errors": [], "countries": {"us": ["미국", "United States", "USD"],
                "cn": ["중국", "China", "CNY"]},
                "series": {"us_money": {"points": [["2024-01-01", 100], ["2025-01-01", 120]]},
                           "cn_money": {"points": [["2023-12-31", 200], ["2024-12-31", 250]]},
                           "us_assets": {"points": [["2024-01-01", 50], ["2025-01-01", 60]]}}}
        self.page.route("**/api/liquidity", lambda route: route.fulfill(json=data))
        self.page.goto(SITE + "liquidity.html?lang=en")
        self.page.get_by_role("button", name="United States").click()
        self.assertIn("120.0 billion USD", self.page.locator("#liqDetail").inner_text())
        self.assertEqual(self.page.locator("#liqChart polyline").count(), 2)
        self.page.get_by_role("button", name="Central-bank assets", exact=True).click()
        self.assertEqual(self.page.locator("#liqChart polyline").count(), 1)
        self.assertIn("2024", self.page.locator("#liqLegend").inner_text())

    def test_economic_alert_waits_behind_bell_on_other_pages_and_saves_watchlist(self):
        """알림은 스스로 뜨지 않는다: 머리줄 종 아이콘에 새 알림 수, 누르면 화면을 막지 않는 서랍."""
        self.data = {**DATA, "schedule": [{"date": "2026-11-29", "title": "미 GDP 발표",
                     "title_en": "US GDP release", "kind": "macro"}]}
        page = self.page
        page.goto(SITE + "groups.html?lang=en")
        bell = page.locator("#alertBell")
        bell.wait_for(state="visible")
        self.assertEqual(page.locator(".alert-badge").inner_text(), "1")
        self.assertLess(page.locator(".alert-badge").evaluate(OFF_CENTRE), 1)
        self.assertEqual(page.locator("dialog[open]").count(), 0)
        self.assertTrue(page.locator("#alertDrawer").is_hidden())
        bell.click()
        drawer = page.locator("#alertDrawer")
        drawer.wait_for(state="visible")
        self.assertEqual(drawer.get_attribute("aria-modal"), "false")
        self.assertIn("US GDP release", drawer.inner_text())
        self.assertTrue(page.locator(".alert-badge").is_hidden())  # 서랍을 열면 읽음
        drawer.get_by_role("button", name="+ US 10-year yield").click()
        self.assertTrue(page.evaluate('JSON.parse(localStorage.getItem("pt.watch.v1")).some(x => x.code === "ind:us10y")'))
        drawer.get_by_role("button", name="Close", exact=True).click()
        self.assertTrue(drawer.is_hidden())
        page.reload()
        bell.wait_for(state="visible")
        page.wait_for_timeout(300)
        self.assertTrue(page.locator(".alert-badge").is_hidden())
        self.assertTrue(page.locator("#alertDrawer").is_hidden())

    def test_alert_drawer_shows_over_the_intro_and_leaves_with_office_mode(self):
        """서랍은 사이트 소개(첫 화면) 위에도 보이고, 회사용 위장 화면 위에는 남지 않는다."""
        self.data = {**DATA, "schedule": [{"date": "2026-11-29", "title": "미 GDP 발표", "title_en": "US GDP release", "kind": "macro"}]}
        on_top = """() => { const d = document.querySelector('#alertDrawer'), r = d.getBoundingClientRect();
          return d.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }"""
        page = self.page
        bell, drawer, intro = page.locator("#alertBell"), page.locator("#alertDrawer"), page.locator("#landing")
        for width in (390, 1280):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": 800})
                page.goto(SITE + "?view=about")
                intro.wait_for(state="visible")
                bell.click()
                self.assertTrue(page.evaluate(on_top))
                page.keyboard.press("Escape")  # 서랍만 닫고, 한 번 더 누르면 소개를 닫는다
                self.assertEqual((drawer.is_visible(), intro.is_visible()), (False, True))
                page.keyboard.press("Escape")
                intro.wait_for(state="hidden")
        bell.click()
        self.assertTrue(page.evaluate(on_top))
        page.evaluate("toast('관심에 넣었습니다')")
        page.keyboard.press("`")
        page.locator("#disguise").wait_for(state="visible")
        self.assertEqual((drawer.is_visible(), page.locator("#ptToast").is_visible()), (False, False))
        page.keyboard.press("`")
        page.locator("#disguise").wait_for(state="hidden")
        self.assertTrue(bell.is_visible())

    def test_earnings_and_economic_alerts_list_in_drawer_safely(self):
        self.data = {**DATA, "schedule": [{"date": "2026-11-29", "title": "미 GDP 발표",
                                         "title_en": "US GDP release", "kind": "macro"}]}
        material = {"title": "<script>unsafe</script>", "summary_en": "Revenue rose 20%.",
                    "url": "https://example.org/results", "source": "DART", "country": "KR"}
        kr = {"id": "2026-11-24:KR:005930", "date": "2026-11-24", "corp": "삼성전자",
              "corp_en": "Samsung Electronics", "materials": [material]}
        us = {**kr, "id": "2026-11-24:US:NVDA", "corp": "엔비디아", "corp_en": "Nvidia",
              "materials": [{**material, "country": "US", "title": "Nvidia reports quarterly results",
                             "url": "javascript:alert(1)", "source": "Yahoo Finance RSS"}]}
        self.releases = {"now": NOW, "items": [kr, us, {**kr, "id": "old", "date": "2026-11-23"}], "errors": []}
        page = self.page
        page.goto(SITE + "groups.html?lang=en")
        page.wait_for_function("performance.getEntriesByType('resource').some(e => e.name.includes('api/alerts'))")
        page.locator(".alert-badge").filter(has_text="3").wait_for()  # 어제 실적은 빠진다
        self.assertEqual(page.locator("dialog[open]").count(), 0)
        page.locator("#alertBell").click()
        drawer = page.locator("#alertDrawer")
        self.assertEqual(drawer.locator(".economic-alert-event").count(), 3)
        text = drawer.inner_text()
        for title in ("Samsung Electronics earnings release", "Nvidia earnings release", "US GDP release"):
            self.assertIn(title, text)
        self.assertEqual(drawer.locator("script").count(), 0)
        self.assertEqual(drawer.locator('a[href^="javascript:"]').count(), 0)
        self.assertEqual(len(page.evaluate('JSON.parse(localStorage.getItem("pt.economicAlerts.seen"))')), 3)
        page.mouse.click(200, 600)  # 바깥을 누르면 닫힌다
        self.assertTrue(drawer.is_hidden())
        page.reload()
        page.locator("#alertBell").wait_for(state="visible")
        page.wait_for_timeout(300)
        self.assertTrue(page.locator(".alert-badge").is_hidden())

    def news_alert(self, **extra):
        return {"id": "202611241550-war.strike:iran", "kind": "war", "at": "2026-11-24T15:50:00+09:00", "until": "2026-11-26T15:50:00+09:00",
                "title": "US and Israel launch airstrikes against Iran", "title_ko": "미국·이스라엘, 이란 공습", "summary_ko": "두 나라가 이란을 공습했습니다.",
                "source": "BBC", "url": "https://example.org/bbc", "published": "2026-11-24T15:20:00+09:00", "outlets": 7,
                "also": [{"source": "CNBC", "url": "https://example.org/cnbc"}, {"source": "Bad", "url": "javascript:alert(1)"}], **extra}

    def test_breaking_news_shows_as_a_strip_under_the_header_until_read(self):
        """해외 속보: 머리줄 바로 아래 제자리 띠(아무것도 가리지 않음) → 누르면 알림 서랍 맨 위. 읽으면 띠는 다시 나오지 않고 서랍에는 남는다."""
        self.data = {**DATA, "schedule": [{"date": "2026-11-29", "title": "미 GDP 발표", "title_en": "US GDP release", "kind": "macro"}]}
        self.breaking = [self.news_alert(), self.news_alert(id="old", at="2026-11-23T20:00:00+09:00", until="2026-11-25T20:00:00+09:00", title="Stocks crash", title_ko="증시 폭락", kind="finance"),
                         self.news_alert(id="gone", until="2026-11-24T10:00:00+09:00", title="Expired"), self.news_alert(id="unsafe", url="javascript:alert(1)", title="Unsafe")]
        page = self.page
        strip, drawer, badge = page.locator(".news-strip"), page.locator("#alertDrawer"), page.locator(".alert-badge")
        for width, path in ((390, "?view=terminal&lang=ko"), (1280, "groups.html?lang=ko")):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": 844})
                page.goto(SITE + path)
                page.evaluate("localStorage.removeItem('pt.economicAlerts.seen')")
                page.reload()
                strip.wait_for()
                self.assertEqual(strip.locator(".ns-open").inner_text().split("\n")[:2], ["속보", "미국·이스라엘, 이란 공습"])
                self.assertIn("40분 전 · BBC 등 7곳 보도", strip.inner_text())
                self.assertEqual(badge.inner_text(), "3")  # 속보 둘 + 경제 일정 하나
                # 머리줄과 본문 사이 제자리라 아무것도 가리지 않는다
                top, bottom = strip.evaluate("e => { const a = e.getBoundingClientRect(), n = document.querySelector('.ws-nav').getBoundingClientRect(); let x = e.nextElementSibling; while (!x.getBoundingClientRect().height) x = x.nextElementSibling; return [a.top - n.bottom, x.getBoundingClientRect().top - a.bottom]; }")
                self.assertGreaterEqual((round(top), round(bottom)), (0, 0))
                self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))
                strip.locator(".ns-open").click()
                drawer.wait_for()
                self.assertTrue(strip.is_hidden())
                self.assertEqual(drawer.locator("h3").all_inner_texts(), ["미국·이스라엘, 이란 공습", "증시 폭락", "2026-11-29 · 미 GDP 발표"])
                card = drawer.locator(".economic-alert-event").first
                self.assertIn("전쟁·군사", card.inner_text())
                self.assertIn("두 나라가 이란을 공습했습니다.", card.inner_text())
                self.assertEqual(card.locator("a").evaluate_all("a => a.map(e => [e.textContent, e.href, e.rel])"),
                                 [["BBC", "https://example.org/bbc", "noopener noreferrer"], ["CNBC", "https://example.org/cnbc", "noopener noreferrer"]])
                self.assertIn("외 5곳", card.inner_text())
                page.keyboard.press("Escape")
                page.reload()
                page.locator("#alertBell").wait_for()
                page.wait_for_timeout(200)
                self.assertEqual((strip.is_visible(), badge.is_visible()), (False, False))
                page.locator("#alertBell").click()
                self.assertIn("미국·이스라엘, 이란 공습", drawer.inner_text())
        # 읽은 것은 이틀이 지날 때까지 기억한다(하루가 바뀌었다고 다시 새 알림이 되지 않게)
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.economicAlerts.seen'))['breaking:202611241550-war.strike:iran']"), "2026-11-26")

    def test_breaking_news_strip_can_be_closed_and_hides_on_intro_and_office_screens(self):
        self.breaking = [self.news_alert()]
        page = self.page
        page.goto(SITE + "?view=terminal&lang=en")
        strip = page.locator(".news-strip")
        strip.wait_for()
        text = strip.inner_text()
        self.assertIn("US and Israel launch airstrikes against Iran", text)
        self.assertIn("40m ago · 7 outlets incl. BBC", text)
        self.assertNotRegex(text, "[가-힣]")
        page.locator("#languageBtnMore").click()  # 중국어
        page.get_by_text("BBC 等 7 家媒体报道").wait_for()
        self.assertIn("突发", strip.inner_text())
        page.keyboard.press("`")
        page.locator("#disguise").wait_for(state="visible")
        self.assertFalse(strip.is_visible())
        page.keyboard.press("`")
        page.locator("#disguise").wait_for(state="hidden")
        page.goto(SITE + "?view=about")
        page.locator("#landing").wait_for(state="visible")
        page.locator("#alertBell").wait_for()
        self.assertFalse(strip.is_visible())      # 소개 화면을 가리지 않는다. 종에는 뜬다
        page.goto(SITE + "portfolio.html?lang=zh")
        strip.wait_for()
        # 다른 화면으로 옮기면 서버 답을 기다리지 않고 바로 그린다(늦게 끼어들어 화면이 밀리지 않게)
        held = []
        page.route("**/api/alerts", held.append)
        page.goto(SITE + "groups.html?lang=zh")
        strip.wait_for()
        self.assertEqual(len(held), 1)
        held[0].abort()
        page.unroute("**/api/alerts")
        # 안 본 속보가 둘이면 ×는 보이는 하나만 읽음으로 하고 다음 것이 나온다
        self.breaking.append(self.news_alert(id="second", at="2026-11-24T12:00:00+09:00", title="Japan stocks plunge", kind="finance"))
        page.reload()
        badge, close = page.locator(".alert-badge"), strip.get_by_role("button", name="关闭突发新闻")
        badge.get_by_text("2", exact=True).wait_for()
        strip.get_by_text("US and Israel launch airstrikes against Iran").wait_for()  # 새로고침 때는 첫 그림이 나온 뒤에 끼운다
        close.click()
        self.assertIn("Japan stocks plunge", strip.inner_text())
        self.assertEqual((badge.inner_text(), page.evaluate("document.activeElement.className.includes('ns-x')")), ("1", True))
        close.click()
        self.assertEqual((strip.is_visible(), page.locator("#alertDrawer").is_visible(), badge.is_visible()), (False, False, False))
        self.assertEqual(page.evaluate("document.activeElement.id"), "alertBell")
        page.reload()
        page.locator("#alertBell").wait_for()
        page.wait_for_timeout(200)
        self.assertFalse(strip.is_visible())

    def test_earnings_alert_survives_market_outage_and_escape_closes(self):
        self.data = None
        material = {"title": "Results", "summary_en": "Revenue was $50 billion.",
                    "country": "US", "source": "Yahoo Finance RSS", "url": "https://example.org/results"}
        items = [{"id": name, "date": "2026-11-24", "corp": name, "corp_en": name, "materials": [material]}
                 for name in ("Nvidia", "Micron")]
        self.releases = {"now": NOW, "items": items}
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "groups.html?lang=en")
        bell = page.locator("#alertBell")
        bell.wait_for(state="visible")
        self.assertEqual(page.locator("dialog[open]").count(), 0)
        bell.click()
        drawer = page.locator("#alertDrawer")
        self.assertIn("Nvidia", drawer.inner_text())
        self.assertIn("Micron", drawer.inner_text())
        self.assertIn("$50 billion", drawer.inner_text())
        box = drawer.bounding_box()
        self.assertLessEqual(box["x"] + box["width"], 390)
        page.keyboard.press("Escape")
        self.assertTrue(drawer.is_hidden())
        page.locator("#languageBtn").evaluate("button => button.click()")
        bell.click()
        self.assertIn("Micron 실적 발표", drawer.inner_text())
        drawer.get_by_role("button", name="닫기", exact=True).click()
        self.assertTrue(drawer.is_hidden())

    def test_dashboard_ad_loads_once_when_seen_and_never_in_office_view(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        ads = Path(tempfile.mkdtemp()) / "ads.json"
        ads.write_text('{"client": "ca-pub-1234567890123456", "slot": "1234567890"}')
        self.addCleanup(ads.unlink)
        hits = []
        def adsense(route):
            hits.append(route.request.url)
            route.fulfill(content_type="text/javascript", body="")
        self.page.context.route("https://pagead2.googlesyndication.com/**", adsense)
        with patch.object(server, "ADS_FILE", ads):
            self.page.goto(SITE)
            slot = self.page.locator("#adSlot")
            slot.scroll_into_view_if_needed()
            self.page.locator("#adSlot ins.adsbygoogle").wait_for(state="attached")
            self.assertEqual(self.page.locator("#adSlot ins").get_attribute("data-ad-slot"), "1234567890")
            self.assertEqual(slot.locator(".ad-label").inner_text(), "광고")
            self.assertEqual(len(hits), 1)
            self.page.evaluate("document.dispatchEvent(new Event('pt:language'))")
            self.page.wait_for_timeout(200)
            self.assertEqual(self.page.locator("#adSlot ins").count(), 1)  # 다시 그려도 광고를 새로 부르지 않는다

            office = self.page.context.new_page()
            office.add_init_script('localStorage.setItem("pt.disguise", "sheet")')
            office.goto(SITE)
            office.wait_for_timeout(800)
            self.assertFalse(office.locator("#adSlot").is_visible())
            self.assertEqual(office.locator("#adSlot ins").count(), 0)
            self.assertEqual(len(hits), 1)
            office.close()

    def test_no_ad_code_without_configuration(self):
        requests = []
        self.page.on("request", lambda r: requests.append(r.url) if "googlesyndication" in r.url else None)
        self.page.goto(SITE)
        self.page.wait_for_timeout(500)
        self.assertTrue(self.page.locator("#adSlot").is_hidden())
        self.assertEqual(requests, [])

    def test_us_earnings_alert_stays_korean_in_korean_view(self):
        self.data = None
        base = {"title": "Micron Reports Record Results", "summary_en": "Revenue rose to $13.6 billion.",
                "country": "US", "source": "Yahoo Finance RSS", "url": "https://example.org/mu"}
        items = [{"id": "mu", "date": "2026-11-24", "corp": "마이크론", "corp_en": "Micron", "country": "US",
                  "materials": [{**base, "title_ko": "마이크론, 사상 최대 실적", "summary_ko": "매출이 136억 달러로 늘었습니다."}]},
                 {"id": "nvda", "date": "2026-11-24", "corp": "엔비디아", "corp_en": "Nvidia", "country": "US",
                  "materials": [{**base, "id": "x", "title": "Nvidia reports results"}]}]
        self.releases = {"now": NOW, "items": items}
        page = self.page
        page.goto(SITE + "groups.html?lang=ko")
        page.locator("#alertBell").click()
        drawer = page.locator("#alertDrawer")
        drawer.wait_for(state="visible")
        self.assertIn("마이크론, 사상 최대 실적", drawer.inner_text())
        self.assertNotIn("Revenue", drawer.inner_text())
        self.assertIn("엔비디아 실적 자료", drawer.inner_text())
        self.assertIn("한국어 요약을 준비하고 있습니다", drawer.inner_text())
        self.assertFalse(drawer.locator("details p").is_visible())  # 영어 원문은 접혀 있다
        self.assertNotIn("Nvidia reports", drawer.inner_text())

    def test_indicator_popularity_requires_opt_in_and_removes_record(self):
        requests = []
        def popularity(route):
            if route.request.method == "POST":
                requests.append(route.request.post_data_json)
                route.fulfill(json={"ok": True})
            else:
                route.fulfill(json={"ready": False, "items": []})
        self.page.route("**/api/indicator-popularity", popularity)
        self.page.goto(SITE + "?view=watchlist&lang=en")
        box = self.page.locator("#indicatorPopularity")
        box.get_by_role("button", name="Share my indicators for the ranking").click()
        box.get_by_role("button", name="Stop sharing and delete").wait_for()
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["indicators"], [])
        self.assertEqual(len(requests[0]["token"]), 64)
        box.get_by_role("button", name="Stop sharing and delete").click()
        box.get_by_role("button", name="Share my indicators for the ranking").wait_for()
        self.assertTrue(requests[-1]["remove"])
        self.assertIsNone(self.page.evaluate('localStorage.getItem("pt.indicatorPopularity.token")'))

    def test_mobile_watchlist_offers_indicator_popularity(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.route("**/api/indicator-popularity", lambda route: route.fulfill(json={"ready": False, "items": []}))
        self.page.goto(SITE + "?view=terminal&lang=en")
        self.page.locator("#mTabs").get_by_role("button", name="Watchlist").click()  # 탭 줄은 대시보드 묶음 위(#mTabs)
        self.page.locator("#mIndicatorPopularity").get_by_role("button", name="Share my indicators for the ranking").wait_for()

    def test_first_visit_opens_about_then_dashboard_with_real_quotes(self):
        context = self.browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR")
        context.add_init_script(CHOSE_KOREAN)
        self.addCleanup(context.close)
        context.route("**/*", self.serve)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(self.assertEqual, errors, [])
        page.set_default_timeout(5000)
        self.data = {**DATA, "leaders": {"KR": [
            {"name": "삼성전자", "name_en": "Samsung Electronics", "code": "005930", "price": 186700, "change_pct": 2.36},
            {"name": "SK하이닉스", "name_en": "SK hynix", "code": "000660", "price": 1253000, "change_pct": -1.2},
            {"name": "기아", "name_en": "Kia", "code": "000270", "price": 120000, "change_pct": 0.0}], "US": [
            {"name": "엔비디아", "name_en": "NVIDIA", "code": "NVDA", "price": 181.25, "change_pct": 1.5},
            {"name": "애플", "name_en": "Apple", "code": "AAPL", "price": 271.4, "change_pct": -0.4}]},
            "flows": [{"market": "KOSPI", "date": "2026-11-24", "foreign": -5429, "rise": 432, "fall": 426}]}

        page.goto(SITE)
        landing = page.locator("#landing")
        landing.wait_for(state="visible")
        self.assertEqual(page.locator(".ws-brand").get_attribute("aria-current"), "page")
        self.assertEqual(page.locator("#lpTitle").inner_text(), "한국·미국 주식, 한눈에.")
        page.locator("#lpGrid .lp-cell").first.wait_for()
        self.assertEqual(page.locator("#lpGrid .lp-cell").count(), 3)
        self.assertIn("+2.36%", page.locator("#lpGrid").inner_text())
        self.assertIn("코스피", page.locator("#lpTrack .lp-run").first.inner_text())
        self.assertIn("상승 1 · 하락 1 · 보합 1", page.locator("#lpCap").inner_text())
        self.assertEqual(page.locator("#lpGridUS .lp-cell").count(), 2)
        self.assertIn("미국 시가총액 상위 2종목", page.locator("#lpCapUS").inner_text())
        self.assertIn("$181.25", page.locator("#lpTrack .lp-run").first.inner_text())
        self.assertIn("코스피 외국인", page.locator("#lpFoot").inner_text())
        self.assertTrue(page.locator(".app").evaluate("el => el.inert"))

        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#lpTitle").inner_text(), "Korean & US stocks, at a glance.")
        self.assertIn("NVIDIA", page.locator("#lpGridUS").inner_text())
        self.assertIn("Samsung Electronics", page.locator("#lpGrid").inner_text())
        self.assertIn("1 up · 1 down · 1 flat", page.locator("#lpCap").inner_text())
        page.locator("#languageBtn").click()

        for width, height in ((1440, 480), (390, 844), (320, 640)):
            with self.subTest(width=width, height=height):
                page.set_viewport_size({"width": width, "height": height})
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                self.assertLessEqual(page.locator("#lpOpen").bounding_box()["x"] + page.locator("#lpOpen").bounding_box()["width"], width)
                kr, us = page.locator("#lpGrid").bounding_box(), page.locator("#lpGridUS").bounding_box()
                if width >= 1000:
                    self.assertAlmostEqual(kr["y"], us["y"], delta=1)
                else:
                    self.assertGreater(us["y"], kr["y"] + kr["height"])
                    page.locator("#lpGridUS").scroll_into_view_if_needed()
                    us = page.locator("#lpGridUS").bounding_box()
                    self.assertLessEqual(us["y"] + us["height"], page.locator(".ws-links").bounding_box()["y"] + 1)
                # 화면이 낮아도 흐르는 시세 띠가 줄어들어 글자 아래가 잘리지 않는다
                scroll, client = page.locator("#lpTicker").evaluate("el => [el.scrollHeight, el.clientHeight]")
                self.assertLessEqual(scroll, client)
        page.set_viewport_size({"width": 1440, "height": 900})

        page.locator("#lpOpen").click()
        landing.wait_for(state="hidden")
        self.assertFalse(page.locator(".app").evaluate("el => el.inert"))
        self.assertIn("view=terminal", page.url)
        self.assertTrue(page.locator('.ws-links a[aria-current="page"]').evaluate("el => el === document.activeElement"))
        page.reload()
        page.locator("#q").wait_for(state="visible")
        self.assertFalse(landing.is_visible())
        page.goto(SITE)  # 같은 세션에서는 소개를 다시 띄우지 않는다
        page.locator("#deskTitle").wait_for()
        self.assertFalse(landing.is_visible())
        page.locator(".ws-brand").click()
        landing.wait_for(state="visible")
        page.keyboard.press("Escape")
        landing.wait_for(state="hidden")

        # 새 세션이라도 화면을 직접 연 주소와 위장 모드는 소개 없이 연다
        fresh = self.browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR")
        self.addCleanup(fresh.close)
        fresh.route("**/*", self.serve)
        other = fresh.new_page()
        other.on("pageerror", lambda error: errors.append(str(error)))
        landing_on = "document.documentElement.classList.contains('landing-on')"
        for url, shown in ((f"{SITE}?view=terminal", False), (f"{SITE}#research", False),
                           (f"{SITE}?view=watchlist", False), (f"{SITE}?lang=en", True), (f"{SITE}?view=about", True)):
            with self.subTest(url=url):
                other.goto(url)
                self.assertEqual(other.evaluate(landing_on), shown)
        other.add_init_script('localStorage.setItem("pt.disguise", "sheet")')
        other.goto(SITE)
        self.assertFalse(other.evaluate(landing_on))

    def test_intro_quotes_flow_once_they_arrive_and_a_tap_does_not_stop_them(self):
        """첫 화면의 흐르는 시세 줄. 아이폰(사파리)은 갈 거리를 움직임이 시작될 때의 줄 길이로 정하므로 빈 줄에서 시작하면 시세가 와도 멈춰 있다.
        손가락으로 쓰는 기기는 한 번 누르면 마우스를 올린 것으로 남는데, 그래도 계속 흘러야 한다(PC는 마우스를 올리면 멈춘다)."""
        self.data = {**DATA, "indices": [{"key": key, "name": name, "value": value, "change_pct": change} for key, name, value, change in (
            ("KOSPI", "코스피", 5177.8, -1.16), ("KOSDAQ", "코스닥", 779.11, 2.27), (".INX", "S&P 500", 7265.61, -0.9), (".IXIC", "나스닥", 24493.17, -0.96))]}
        look = """el => { const s = getComputedStyle(el); return {name: s.animationName, play: s.animationPlayState,
          x: s.transform === "none" ? 0 : new DOMMatrix(s.transform).m41}; }"""
        moved = """x => new DOMMatrix(getComputedStyle(document.querySelector("#lpTrack")).transform).m41 < x - 3"""
        # 한 줄의 길이와, 움직임이 실제로 가는 거리(px로 적혀 있어야 한다: %면 아이폰은 시작할 때의 길이로 굳는다)
        trip = """el => [el.firstElementChild.getBoundingClientRect().width,
          parseFloat(el.getAnimations()[0].effect.getKeyframes().at(-1).transform.match(/^translateX\\((-[\\d.]+)px\\)$/)[1])]"""
        for touch, options in ((True, {"viewport": {"width": 360, "height": 640}, "is_mobile": True, "has_touch": True}),
                               (False, {"viewport": {"width": 1440, "height": 900}})):
            with self.subTest(touch=touch):
                context = self.browser.new_context(locale="ko-KR", **options)
                context.add_init_script(CHOSE_KOREAN)
                self.addCleanup(context.close)
                context.route("**/*", self.serve)
                page = context.new_page()
                page.set_default_timeout(5000)
                held, released = [], []
                page.route("**/api/terminal*", lambda route: route.fallback() if released else held.append(route))
                page.goto(SITE, wait_until="domcontentloaded")
                track, strip = page.locator("#lpTrack"), page.locator("#lpTicker")
                # 시세가 오기 전: 같은 높이의 빈 줄, 아직 움직이지 않는다
                self.assertEqual(track.locator(".skel-t").count(), 12)
                self.assertEqual(track.evaluate(look)["name"], "none")
                height = strip.bounding_box()["height"]
                released.append(True)
                for route in held:
                    route.fallback()
                page.locator("#lpTrack.on").wait_for()
                self.assertEqual(strip.bounding_box()["height"], height)
                run, end = track.evaluate(trip)
                self.assertGreater(run, 300)
                self.assertAlmostEqual(-end, run, delta=0.5)
                if touch:  # 처음부터 두 지수의 등락률이 폰 화면 안에 보인다
                    for left, right in page.evaluate("[...document.querySelectorAll('#lpTrack .c')].slice(0, 2).map(e => e.getBoundingClientRect()).map(r => [r.left, r.right])"):
                        self.assertGreaterEqual(left, 0)
                        self.assertLessEqual(right, 360)
                page.wait_for_function(moved, arg=track.evaluate(look)["x"])
                box = strip.bounding_box()
                spot = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                if touch:
                    page.touchscreen.tap(*spot)
                    self.assertEqual(track.evaluate(look)["play"], "running")
                    page.wait_for_function(moved, arg=track.evaluate(look)["x"])
                else:
                    page.mouse.move(*spot)
                    self.assertEqual(track.evaluate(look)["play"], "paused")
                    page.mouse.move(spot[0], box["y"] - 60)
                    self.assertEqual(track.evaluate(look)["play"], "running")
                # 시세가 바뀌어 줄 길이가 달라지면 갈 거리도 따라간다
                page.evaluate("renderLanding({...DATA, indices: DATA.indices.slice(0, 3)})")
                page.wait_for_function("([trip, before]) => { const [run, end] = eval(trip)(document.querySelector('#lpTrack')); return run < before - 50 && Math.abs(run + end) < 0.5; }",
                                       arg=[trip, run])
                page.emulate_media(reduced_motion="reduce")  # '동작 줄이기'를 켠 기기에선 멈추고 손가락으로 밀어 본다
                self.assertEqual(track.evaluate(look)["name"], "none")
                self.assertEqual(strip.evaluate("el => getComputedStyle(el).overflowX"), "auto")

    def test_top_search_placeholder_fits_in_both_languages(self):
        self.chat_status = {"enabled": True, "configured": True}  # 웹 폭에선 AI 버튼도 같은 막대에
        page = self.page
        for language in ("ko", "en"):
            page.goto(f"{SITE}?lang={language}")
            search = page.locator("#q")
            search.wait_for(state="visible")
            page.locator(".ask-launch").wait_for()
            for width in (641, 820, 900, 960, 1000, 1024, 1099, 1100, 1199, 1200, 1279, 1280, 1440, 1920):
                with self.subTest(language=language, width=width):
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function("(innerWidth >= 1200) === !!document.querySelector('.ws-utils .ask-launch')")
                    sizes = search.evaluate("""input => {
                        const style = getComputedStyle(input);
                        const context = document.createElement("canvas").getContext("2d");
                        context.font = style.font;
                        return {
                            available: input.getBoundingClientRect().width - parseFloat(style.paddingLeft)
                                - parseFloat(style.paddingRight) - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth),
                            text: context.measureText(input.placeholder).width,
                            right: input.getBoundingClientRect().right,
                            ask: document.querySelector(".ws-utils .ask-launch")?.getBoundingClientRect().toJSON(),
                            controls: document.querySelector("#languageBtn").getBoundingClientRect()
                        };
                    }""")
                    self.assertGreaterEqual(sizes["available"], sizes["text"])
                    self.assertLessEqual(sizes["right"], sizes["controls"]["left"])
                    self.assertLessEqual(sizes["controls"]["right"], width)
                    if sizes["ask"]:
                        self.assertLessEqual(sizes["right"], sizes["ask"]["left"])
                        self.assertLessEqual(sizes["ask"]["right"], sizes["controls"]["left"])
                        self.assertGreaterEqual(sizes["ask"]["width"] + 1, page.locator(".ask-launch").evaluate("el => el.scrollWidth"))

    def test_calendar_source_failure_is_visible_on_desktop_and_mobile(self):
        self.data = {**DATA, "bea_calendar_status": {"state": "unavailable", "at": None}}
        page = self.page
        page.goto(SITE)
        self.assertIn("일정 확인 불가", page.locator("#calStatus").inner_text())
        self.assertEqual(page.locator("#calStatus a").get_attribute("href"), "https://www.bea.gov/news/schedule")
        page.locator("#languageBtn").click()
        self.assertIn("calendar unavailable", page.locator("#calStatus").inner_text())
        page.set_viewport_size({"width": 390, "height": 800})
        page.evaluate("mChip.news = 'cal'; mGo('news')")
        self.assertTrue(page.locator("#m").get_by_text("BEA GDP/PCE calendar unavailable. Check the source.").is_visible())

    def test_economic_calendar_and_email_are_visible_on_desktop_and_mobile(self):
        release = {"country": "US", "title": "Inflation Rate YoY", "date": "2026-12-10",
                   "time_kst": "22:30", "reference": "Nov", "unit": "%",
                   "forecast": "3.2%", "forecast_at": NOW, "actual": "3.3%", "actual_at": NOW,
                   "source_name": "BLS"}
        self.data = {**DATA, "economic_calendar": {"state": "ok", "at": NOW, "upcoming": [],
                                                    "recent": [release]}}
        page = self.page
        page.goto(SITE)
        calendar = page.locator("#economicCalendar")
        self.assertIn("예상: 3.2% · 실제: 3.3%", calendar.inner_text())
        self.assertIn("대상: Nov", calendar.inner_text())
        self.assertTrue(page.locator(".foot a[href='mailto:wontopiaaa@gmail.com']").is_visible())
        page.locator("#languageBtn").click()
        self.assertIn("Consensus: 3.2% · Actual: 3.3%", calendar.inner_text())
        page.set_viewport_size({"width": 390, "height": 800})
        page.evaluate("mChip.news = 'cal'; mGo('news')")
        self.assertIn("Consensus: 3.2% · Actual: 3.3%", page.locator("#m .econ-calendar").inner_text())
        self.assertTrue(page.locator("#m a[href='mailto:wontopiaaa@gmail.com']").is_visible())

    def test_first_visit_dashboard_shows_essentials_until_all_panels_or_a_direct_link(self):
        """처음 온 사람은 핵심 칸만 본다. '모든 칸'은 기억하고, 핵심 밖 칸 주소(#…)·메뉴로 가면 그때만 모든 칸을 편다."""
        context = self.browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR")
        context.add_init_script(INTRO_SEEN)
        self.addCleanup(context.close)
        context.route("**/*", self.serve)
        page = context.new_page()
        page.goto(SITE + "?lang=en")
        page.locator(".dash-view button").first.wait_for()
        self.assertTrue(page.locator("#brief").is_visible())
        self.assertFalse(page.locator("#marketCredit").is_visible())
        self.assertEqual(page.locator('.dash-view [data-dv="core"]').get_attribute("aria-selected"), "true")
        page.locator(".home-nav a[href='#marketCredit']").click()           # 메뉴로 핵심 밖 칸 → 이번만 모든 칸
        self.assertTrue(page.locator("#marketCredit").is_visible())
        self.assertIsNone(page.evaluate("localStorage.getItem('pt.dashView')"))
        page.goto(SITE + "?lang=en")
        page.locator(".dash-view button").first.wait_for()
        self.assertFalse(page.locator("#marketCredit").is_visible())
        page.locator('.dash-view [data-dv="all"]').click()
        self.assertTrue(page.locator("#marketCredit").is_visible())
        page.reload()
        page.locator(".dash-view button").first.wait_for()
        self.assertTrue(page.locator("#marketCredit").is_visible())          # 고른 보기는 기억한다
        page.set_viewport_size({"width": 700, "height": 900})
        self.assertFalse(page.locator(".dash-view").is_visible())           # 좁은 화면은 탭이라 보기 단추가 없다

    def test_watchlist_world_and_etf_share_the_preference(self):
        page = self.page
        page.goto(SITE)
        self.assertEqual(page.locator("#stories h3").inner_text(), STORY["title_ko"])
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("html").get_attribute("lang"), "en")
        self.assertEqual(page.locator("#boardTitle").inner_text(), "Korea close recap")
        self.assertEqual(page.locator("#lines").inner_text(), "브리핑 원문")
        self.assertEqual(page.locator("#stories h3").inner_text(), STORY["title"])
        self.assertEqual(page.locator("#stories .st-sum").inner_text(), STORY["summary"])
        page.locator("#watchInput").fill("bitcoin")
        page.locator("#watchResults button").first.click()
        self.assertEqual(page.locator("#watchTbl b").inner_text(), "Bitcoin")
        page.reload()
        self.assertEqual(page.locator("#watchTbl b").inner_text(), "Bitcoin")
        page.locator('#etf a[href="etf.html"]').click()
        page.locator("#semi button").click()
        page.locator('[data-p="m1"]').click()
        self.assertEqual(page.locator(".sx-name b").inner_text(), "Semiconductors")
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator(".sx-name b").inner_text(), "반도체")
        self.assertTrue(page.locator("#semi table").is_visible())
        self.assertEqual(page.locator('[data-p="m1"]').get_attribute("aria-selected"), "true")
        page.locator(".back").click()
        self.assertEqual(page.locator("#watchTbl b").inner_text(), "비트코인")
        self.assertEqual(page.locator("#stories h3").inner_text(), STORY["title_ko"])

    def test_english_copy_from_server_and_office_views(self):
        """영어 화면: 서버의 영어판(…_en·name_en)을 쓰고, 회사용 화면(표·슬라이드·메일)에도 한글이 남지 않는다."""
        self.data = {**DATA,
            "briefing": {**DATA["briefing"], "by": "ai", "lines_en": ["English line"], "lines_en_by": "ai",
                         "temperature": {"score": 50, "components": [{"name": "외국인 순매수", "value": "+5,733억", "score": 70, "note": ""}]},
                         "clusters": [{"headline": "한글 제목", "headline_en": "English headline", "summary": "한글 요약",
                                       "summary_en": "English summary", "tags": ["#코스피"], "tags_en": ["#KOSPI"], "count": 2,
                                       "articles": [{"link": "https://example.org/a", "title": "기사", "source": "출처"}]}]},
            "leaders": {"KR": [{"name": "삼성전자", "name_en": "Samsung Electronics", "change_pct": 1.0}], "US": []},
            "schedule": [{"date": "2026-12-04", "time_kst": "22:30", "title": "미 고용보고서", "title_en": "US jobs report",
                          "why": "한글 설명", "why_en": "English why", "kind": "macro", "d_day": 3, "source": "https://www.bls.gov"}]}
        page = self.page
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        page.goto(SITE)
        self.assertEqual(page.locator("#lines").inner_text(), "English line")
        self.assertFalse(page.locator(".source-language").is_visible())
        self.assertEqual(page.locator("#heatGrid .t-name").inner_text(), "Samsung Electronics")
        self.assertEqual(page.locator("#newsList .ni-h").inner_text(), "English headline")
        self.assertEqual(page.locator("#newsList .tag").inner_text(), "#KOSPI")
        self.assertEqual(page.locator("#calList .ci-why").inner_text(), "English why")
        self.assertIn("+₩573.3bn", page.locator("#tempComps").text_content())  # 접힌 칸(details) 안
        hangul = """(root) => { const out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          while (w.nextNode()) { const el = w.currentNode.parentElement;
            if (/[가-힣]/.test(w.currentNode.data) && el.offsetParent !== null && !el.closest('.language-btn')) out.push(w.currentNode.data.trim()); }
          return out; }"""
        self.assertEqual(page.locator(".board").evaluate(hangul), [])
        for mode, title in (("sheet", "Status_Report_"), ("slides", "Work Report.pptx"), ("mail", "Inbox - Mail")):
            page.evaluate(f"setDisguise('{mode}')")
            self.assertIn(title, page.title())
            self.assertEqual(page.locator("#disguise").evaluate(hangul), [], mode)
        page.keyboard.press("`")
        self.assertEqual(page.title(), "worker's terminal")

    def test_foreign_investor_panels_and_local_time(self):
        """외국인 눈으로: 달러 기준 지수 · 밤사이 EWY·ADR · 종목별 외국인 수급 · 공시, 해외 시간대의 현지 시각."""
        self.data = {**DATA, "leaders": {"KR": [{"name": "삼성전자", "name_en": "Samsung Electronics", "change_pct": 1.0}], "US": []},
            "usd_view": {"fx": {"value": 1326.0, "change_pct": -0.08}, "rows": [
                {"key": "KOSPI", "name": "코스피", "krw": 1.21, "usd": 1.29, "fx_effect": 0.08,
                 "month": {"from": "2026-10-21", "krw": -7.86, "usd": -7.76, "fx": -0.11}}]},
            "overnight": {"ewy": {"ticker": "EWY", "name": "EWY", "price": 144.75, "change_pct": 6.54, "as_of": "2026-11-30T16:00:00-05:00", "status": "CLOSE"},
                          "adrs": [{"ticker": "SKHY", "name": "SK하이닉스 ADR", "name_en": "SK hynix", "price": 127.46, "change_pct": 6.66,
                                    "as_of": "2026-11-30T16:00:00-05:00", "url": "https://example.org/skhy"}]},
            "foreign": {"date": "20261130", "rows": [
                {"code": "000660", "name": "SK하이닉스", "name_en": "SK hynix", "net": 14919.3, "net5": 20000.0, "hold": 49.5, "hold_chg20": 0.82, "limit_rate": None},
                {"code": "017670", "name": "SK텔레콤", "name_en": "SK Telecom", "net": -47.1, "net5": -10.0, "hold": 35.0, "hold_chg20": -0.1, "limit_rate": 71.4}]},
            "filings": {"at": NOW, "items": [
                {"rcept_no": "1", "date": "20261201", "corp": "POSCO홀딩스", "corp_en": "POSCO Holdings", "kind": "buyback", "kind_ko": "자사주",
                 "kind_en": "Buyback", "title": "자기주식취득결정", "summary_ko": "자사주 2,500억 원 매입", "summary_en": "Buys back ₩250bn", "by": "ai",
                 "url": "https://dart.fss.or.kr/x"},
                {"rcept_no": "2", "date": "20261130", "corp": "카카오", "corp_en": "Kakao", "kind": "buyback", "kind_ko": "자사주",
                 "kind_en": "Buyback", "title": "주식소각결정", "summary_ko": None, "summary_en": None, "by": "rules", "url": "https://dart.fss.or.kr/y"}]},
            "schedule": [{"date": "2026-12-10", "time_kst": "04:00", "title": "FOMC 금리 결정", "title_en": "FOMC rate decision",
                          "why": "설명", "why_en": "Why", "kind": "macro", "d_day": 9, "source": "https://example.org"}]}
        context = self.browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="America/New_York")
        context.add_init_script(INTRO_SEEN)
        context.add_init_script(ALL_PANELS)
        self.addCleanup(context.close)
        context.route("**/*", self.serve)
        page = context.new_page()
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        page.goto(SITE)
        usd = page.locator("#usdTbl").inner_text()
        self.assertIn("+1.29%", usd)
        self.assertIn("Since Oct 21", usd)
        self.assertIn("SK hynix", page.locator("#foreignTbl").inner_text())
        self.assertIn("+₩1,491.9bn", page.locator("#foreignTbl").inner_text())
        self.assertIn("71.4%", page.locator("#foreignTbl").inner_text())          # 외국인 한도 소진율
        page.locator('#foreignSeg [data-fp="5"]').click()
        self.assertIn("+₩2,000.0bn", page.locator("#foreignTbl").inner_text())   # 5거래일 합
        self.assertIn("+6.54%", page.locator("#ewyBig").inner_text())
        self.assertIn("SK hynix", page.locator("#adrTbl").inner_text())
        self.assertIn("7:00 PM–1:30 AM EST", page.locator("#krHours").inner_text())  # 한국 장 시간을 뉴욕 시각으로
        fil = page.locator("#filingsList").inner_text()
        self.assertIn("Buys back ₩250bn", fil)
        self.assertIn("Buyback filing · details in Korean on DART", fil)          # 영어 요약이 없으면 영어 안내
        self.assertIn("(Dec 9, 2:00 PM EST)", page.locator("#calList").inner_text())
        self.assertIn("EST", page.locator("#stamp").inner_text())
        page.locator("#tabKR").click()
        page.locator('#heatCur [data-cur="USD"]').click()
        self.assertEqual(page.locator("#heatGrid .t-pct").first.inner_text(), "+1.08%")  # (1+1%) ÷ (1−0.08%) − 1

    def test_stock_page_value_up_and_signals_in_english(self):
        """종목 한 장 · 밸류업 판 · 한국 경제 신호(수출·개인 투자자 온도) · 지수·휴장 일정 — 영어 화면에 한글이 남지 않는다."""
        hangul = """(root) => { const out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          while (w.nextNode()) { const el = w.currentNode.parentElement;
            if (/[가-힣]/.test(w.currentNode.data) && el.offsetParent !== null && !el.closest('.language-btn')) out.push(w.currentNode.data.trim()); }
          return out; }"""
        page = self.page
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        page.goto(SITE + "stock.html?code=017670")
        page.locator("#stKey .tr").first.wait_for()
        self.assertEqual(page.locator("#stName").inner_text(), "SK Telecom")
        self.assertIn("$50.43", page.locator("#stPrice").inner_text())
        self.assertIn("₩14.4tn\n≈ $10.8B", page.locator("#stKey").inner_text())
        self.assertIn("SKM $27.49 +1.59%", page.locator("#stKey").inner_text())
        self.assertIn("71.4%", page.locator("#stFor").inner_text())
        self.assertEqual(page.locator("#stBars .bar.up").count(), 1)
        self.assertIn("Foreign ownership trend", page.locator("#stHoldHistory").inner_text())
        self.assertIn("35.00%", page.locator("#stHoldHistory").inner_text())
        recent = page.locator("#stRecent").inner_text()
        self.assertEqual(page.locator("#stRecentT").inner_text(), "Recent changes")
        self.assertIn("Not scheduled", recent)
        self.assertIn("No tracked key filings", recent)  # 시험 공시(10/29)는 기준일 11/24의 14일 밖
        self.assertEqual([x for x in page.locator("main").evaluate(hangul) if x != "017670.KS · KOSPI · SK텔레콤"], [])  # 원래 이름 한 번만
        self.data = {**DATA,
            "valuation": {"date": NOW, "n": 2, "per": 6.5, "cns_per": 4.86, "pbr": 1.55, "div": 2.49, "below_book": 1, "rows": [
                {"code": "005490", "name": "POSCO홀딩스", "name_en": "POSCO Holdings", "per": 17.8, "pbr": 0.35, "div": 3.28,
                 "returns": [{"kind": "buyback", "kind_ko": "자사주", "kind_en": "Buyback", "date": "20261201", "title": "자기주식취득결정"}]},
                {"code": "000660", "name": "SK하이닉스", "name_en": "SK hynix", "per": 4.8, "pbr": 2.9, "div": 1.8, "returns": []}]},
            "exports": {"releases": [{"kind": "20d", "start": "2026-11-01", "end": "2026-11-20", "exports": 774.0, "exports_yoy": 101.5,
                                      "daily_avg_yoy": 95.2, "summary_en": "Exports doubled.", "summary_ko": "수출이 두 배", "by": "ai", "url": "https://example.org"}]},
            "retail": {"deposit": {"date": "2026-11-30", "value": 876794, "w1": 2.7, "m1": -3.1, "spark": [1, 2]},
                       "credit": {"date": "2026-11-30", "value": 247624, "kospi": 191041, "kosdaq": 56583, "w1": -4.5, "m1": -15.2, "spark": [2, 1]},
                       "credit_to_deposit": 28.2},
            "schedule": [{"date": "2026-12-31", "time_kst": "", "title": "증시 휴장(연말)", "title_en": "Korean market closed (year-end)",
                          "why": "쉽니다", "why_en": "Closed.", "kind": "index", "tag": "holiday", "d_day": 30, "source": "https://www.krx.co.kr"}]}
        page.goto(SITE)
        self.assertIn("Below book 1 stocks", page.locator("#valueSum").inner_text())
        self.assertIn("POSCO Holdings", page.locator("#valueTbl").inner_text())
        self.assertEqual(page.locator('#valueTbl a[href="stock.html?code=005490"]').count(), 1)
        page.locator('#valueSeg [data-vs="ret"]').click()
        self.assertEqual(page.locator("#valueTbl .rtag").inner_text(), "Buyback")
        self.assertIn("Nov 1–20", page.locator("#exportsTbl").inner_text())
        self.assertIn("$77.4bn", page.locator("#exportsTbl").inner_text())
        self.assertIn("₩87.7tn", page.locator("#marketCredit").inner_text())
        page.locator('#calSeg [data-cal="index"]').click()
        self.assertIn("Market closed", page.locator("#calList").inner_text())
        for sel in ("#valueup", "#signals", "#marketCredit", "#cal"):
            self.assertEqual(page.locator(sel).evaluate(hangul), [], sel)

    def test_market_credit_has_separate_settlement_stats_on_desktop_and_mobile(self):
        page = self.page
        segment = {"date": "2026-12-09", "value": 59966, "d1": 113, "w1": 2.5, "m1": -2.0, "spark": [59853, 59966]}
        self.data = {**DATA, "retail": {
            "credit": {**segment, "value": 249072, "d1": 611, "w1": 1.6, "m1": -3.9,
                       "segments": {"kospi": {**segment, "value": 189106, "d1": 498}, "kosdaq": segment}},
            "settlement": {"date": "2026-12-08", "receivables": 9705, "forced_sales": 36, "forced_sales_pct": 0.4}}}
        page.goto(SITE + "?lang=ko")
        page.locator(".home-nav").get_by_role("link", name="주식시장 신용").click()
        self.assertTrue(page.locator("#marketCredit.picked").is_visible())
        body = page.locator("#marketCredit")
        self.assertIn("24.91조 원", body.inner_text())
        self.assertIn("+611억", body.inner_text())
        self.assertIn("-3.9%", body.inner_text())
        self.assertIn("36억 원", body.inner_text())
        self.assertEqual(body.locator(".credit-balance svg").count(), 3)
        self.assertEqual(body.locator("time").evaluate_all("nodes => nodes.map(n => n.dateTime)"), ["2026-12-09", "2026-12-08"])

        page.set_viewport_size({"width": 320, "height": 800})
        page.goto(SITE + "?lang=en")
        page.locator(".m-nav").get_by_role("button", name="Market", exact=True).click()
        page.locator("#m").get_by_role("tab", name="Market credit").click()
        market = page.locator("#m .market-credit")
        self.assertIn("Actual forced sales", market.inner_text())
        self.assertIn("₩3.6bn", market.inner_text())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_new_visitors_open_in_english_even_on_korean_browsers_and_lang_param_wins(self):
        context = self.browser.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR")
        context.add_init_script(INTRO_SEEN)
        context.add_init_script(ALL_PANELS)
        self.addCleanup(context.close)
        context.route("**/*", self.serve)
        page = context.new_page()
        page.goto(SITE)
        self.assertEqual(page.locator("html").get_attribute("lang"), "en")
        self.assertEqual(page.locator("#boardTitle").inner_text(), "Korea close recap")
        page.goto(SITE + "politics.html")
        page.get_by_role("heading", name="Politics & policy", level=1).wait_for()
        self.assertEqual(page.title(), "Politics & policy · worker's terminal")
        page.goto(SITE + "?lang=ko")
        self.assertEqual(page.locator("html").get_attribute("lang"), "ko")
        page.goto(SITE)  # ?lang=ko를 기억한다
        self.assertEqual(page.locator("html").get_attribute("lang"), "ko")

    def test_group_map_connects_companies_by_stake_and_opens_details(self):
        """그룹 지도: 가운데 → 그룹 → 회사가 지분 선으로 이어져 한눈에 보이고, 누르면 그 회사의 주주와 가진 계열사가 열린다."""
        # 모든 상자가 지도 안에 겹치지 않게 있고, 회사마다 위 상자에서 나온 선이 닿는가. 아니면 그 상자 이름을 돌려준다
        broken = """() => { const map = document.querySelector('.gmap'), at = (e) => e.getBoundingClientRect(), o = at(map), bad = [];
          const boxes = [...map.querySelectorAll('.gm-root, .gm-group, .gm-co')], ends = [...map.querySelectorAll('path:not(.side)')].map(p => [p.getPointAtLength(0), p.getPointAtLength(p.getTotalLength())]);
          const touches = (p, e) => { const b = at(e), x = p.x + o.left, y = p.y + o.top; return x > b.left - 5 && x < b.right + 5 && y > b.top - 5 && y < b.bottom + 5; };
          for (const e of boxes) { const b = at(e);
            if (b.left < o.left || b.right > o.right || b.top < o.top || b.bottom > o.bottom) bad.push('밖: ' + e.textContent);
            for (const f of boxes) if (e !== f && b.left < at(f).right - 1 && b.right > at(f).left + 1 && b.top < at(f).bottom - 1 && b.bottom > at(f).top + 1) bad.push('겹침: ' + e.textContent); }
          for (const e of map.querySelectorAll('.gm-group, .gm-co')) {
            const up = e.matches('.gm-group') ? map.querySelector('.gm-root') : e.closest('li').parentElement.closest('li')?.querySelector('.gm-co') || e.closest('.gm-branch').querySelector('.gm-group');
            if (up && !ends.some(([a, b]) => touches(a, up) && touches(b, e))) bad.push('선 없음: ' + e.textContent); }
          return bad; }"""
        page = self.page
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for width, fold in ((1440, False), (390, True)):
            page.set_viewport_size({"width": width, "height": 844})
            page.goto(SITE + "groups.html")
            firms = page.locator(".gm-co")
            firms.first.wait_for()
            with self.subTest(width=width):
                self.assertEqual(page.locator(".gmap").evaluate("e => e.classList.contains('fold')"), fold)
                self.assertEqual(page.locator(".gm-group").all_inner_texts(), ["삼성", "현대차"])
                # 가장 많이 가진 그룹 안 회사 아래에 단다. 기아가 현대모비스를 다시 가졌지만(순환출자) 맨 위는 현대모비스
                self.assertEqual(firms.evaluate_all("list => Object.fromEntries(list.map(e => [e.dataset.code, e.dataset.owner || null]))"),
                                 {"028260": None, "032830": "028260", "005930": "032830", "012330": None, "005380": "012330", "000270": "005380"})
                self.assertEqual(page.evaluate(broken), [])
                self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))
                thin, thick = (page.evaluate(f"parseFloat([...document.querySelectorAll('.gm-lines path')][{i}].getAttribute('stroke-width'))") for i in (3, 6))
                self.assertLess(thin, thick)  # 삼성전자(8.51%)보다 현대차(22.5%)의 선이 굵다
        # 휴대폰: 회사를 누르면 그 회사가 먼저 나온다
        page.set_viewport_size({"width": 390, "height": 560})
        self.assertEqual(page.evaluate("(scrollTo({top: 90, behavior: 'instant'}), scrollY)"), 90)
        page.locator('.gm-co[data-code="005930"]').click()
        card = page.locator(".gm-card")
        card.wait_for()
        self.assertTrue(page.url.endswith("#samsung/005930"))
        self.assertEqual(page.locator("#grTitle").inner_text(), "삼성 그룹")
        text = " ".join(card.inner_text().split())
        self.assertIn("삼성전자 100,000원 +1.50% 이 회사의 주주(그룹 안) 삼성생명 8.51% 삼성물산 5.11%", text)
        self.assertIn("최대주주·특수관계인 합계 19.69% · 2026년 3분기보고서", text)
        self.assertEqual(card.get_by_role("link", name="종목 화면 보기").get_attribute("href"), "stock.html?code=005930")
        self.assertEqual(page.evaluate("[document.activeElement.id, scrollY]"), ["grFirm", 0])
        self.assertLess(card.bounding_box()["y"], page.locator(".gmap").bounding_box()["y"])
        # 나무에 못 단 지분(삼성물산 → 삼성전자 5.11%)은 점선
        self.assertEqual(page.locator(".gm-lines .side.on").count(), 1)
        self.assertEqual(page.evaluate(broken), [])
        card.get_by_role("link", name="삼성물산").click()
        page.get_by_role("heading", name="삼성물산").wait_for()
        page.evaluate("load()")  # 1분마다 다시 받아도 보던 회사 그대로
        self.assertIn("그룹 지배 회사(위에 계열사 주주 없음) 이 회사가 가진 계열사 삼성생명 19.34% 삼성전자 5.11%", " ".join(card.inner_text().split()))
        page.go_back()
        page.go_back()  # 전체 지도에서 보던 자리와 누른 회사로
        page.locator(".gm-root").wait_for()
        self.assertEqual(page.evaluate("[document.activeElement.hash, scrollY, document.querySelector('#pfPanel').hidden]"), ["#samsung/005930", 90, False])
        # PC: 지도 옆에 정보. 순환출자는 점선으로 보인다
        page.set_viewport_size({"width": 1440, "height": 900})
        page.locator(".gmap:not(.fold)").wait_for()
        page.get_by_role("link", name="현대차", exact=True).click()
        page.locator(".gm-info .tr").first.wait_for()
        self.assertEqual(page.locator(".gm-info .tr").count(), 3)
        self.assertEqual(page.locator(".gm-lines .side").count(), 1)
        self.assertLess(page.locator(".gmap").bounding_box()["x"], page.locator(".gm-info").bounding_box()["x"])
        self.assertEqual(page.evaluate(broken), [])
        page.locator("#grAll").click()
        page.locator(".gm-root").wait_for()
        page.goto(SITE + "groups.html?lang=zh#hyundai/012330")
        page.get_by_text("起亚").first.wait_for()
        self.assertNotRegex(page.locator("main").inner_text(), "[가-힣]")
        self.assertIn("2026 年第 3 季度报告", page.locator(".gm-card").inner_text())
        self.assertEqual(errors, [])

    def test_group_map_without_stakes_or_data(self):
        """지분 자료가 아직 없으면 회사를 그룹에 바로 잇고 '자료 없음'이라 한다. 못 받으면 알리고 죽지 않는다."""
        bare = json.loads(json.dumps(GROUPS))
        for g in bare["groups"]:
            for m in g["members"]:
                m.update(owners=[], report=None, related=None)
        page = self.page
        page.route("**/api/groups", lambda route: route.fulfill(json=bare))
        page.goto(SITE + "groups.html#samsung/005930")
        card = page.locator(".gm-card")
        card.wait_for()
        self.assertIn("자료 없음", card.inner_text())
        self.assertNotIn("그룹 지배 회사", card.inner_text())
        page.goto(SITE + "groups.html#none")  # 모르는 주소는 전체 지도
        self.assertEqual(page.locator(".gm-branch > ul > li").count(), 6)
        page.route("**/api/groups", lambda route: route.fulfill(status=503, json={}))
        page.reload()
        page.get_by_text("데이터를 불러오지 못했습니다.").wait_for()

    def test_groups_guide_themes_and_english_news(self):
        hangul = """(root) => { const out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          while (w.nextNode()) { const el = w.currentNode.parentElement;
            if (/[가-힣]/.test(w.currentNode.data) && el.offsetParent !== null && !el.closest('.language-btn')) out.push(w.currentNode.data.trim()); }
          return out; }"""
        page = self.page
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        page.goto(SITE + "groups.html")
        page.locator(".gm-co").first.wait_for()
        self.assertIn("18.2%", page.locator("#pfTbl").inner_text())
        self.assertEqual(page.locator("main").evaluate(hangul), [])
        page.get_by_role("link", name="Samsung", exact=True).click()
        rows = page.locator(".gm-info").inner_text()
        self.assertIn("3 listed companies", rows)
        self.assertIn("Owned by Samsung Life Insurance 8.51% · Samsung C&T 5.11%", rows)
        self.assertIn("Largest holder & related parties: 19.69% · 2026 Q3 report", rows)
        self.assertIn("Group holding company", rows)
        self.assertEqual(page.locator("main").evaluate(hangul), [])
        page.goto(SITE + "guide.html")
        self.assertEqual(page.locator("h1").inner_text(), "Korea market 101")
        self.assertIn("T+2", page.locator("main").inner_text())
        self.assertEqual([x for x in page.locator("main").evaluate(hangul) if "이코노미스트" not in x and "증권거래세율" not in x], [])
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("h1").inner_text(), "한국 시장 101")
        page.locator("#languageBtn").click()
        self.data = {**DATA,
            "themes": [{"id": "ships", "name": "조선", "name_en": "Shipbuilding", "why": "수주", "why_en": "Orders.", "today": 4.0, "w1": 10.0, "m1": -9.0,
                        "stocks": [{"code": "042660", "name": "한화오션", "name_en": "Hanwha Ocean", "change_pct": 4.85, "w1": 15.3, "m1": -2.0}]}],
            "kr_en": {"at": NOW, "items": [{"title": "Seoul stocks rise for 4th day", "link": "https://en.yna.co.kr/x", "source": "Yonhap", "published": NOW}]}}
        page.goto(SITE)
        self.assertIn("Hanwha Ocean", page.locator("#themeGrid").inner_text())
        self.assertEqual(page.locator('#themeGrid a[href="stock.html?code=042660"]').count(), 1)
        self.assertTrue(page.locator("#krnews").is_visible())
        self.assertIn("Seoul stocks rise for 4th day", page.locator("#krnewsList").inner_text())
        page.locator("#languageBtn").click()
        self.assertFalse(page.locator("#krnews").is_visible())  # 한국어 화면엔 영문 뉴스 칸이 없다

    def test_review_fixes_on_screen(self):
        """점검 고침: 'Korea (EN)'을 고른 채 kr_en이 없어도 안 멈춤 · 등락 없는 칸은 '-' · 배당 합계 없음 · 연준 금리 없는 국채."""
        page = self.page
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        self.data = {**DATA, "leaders": {"KR": [{"name": "삼성전자", "name_en": "Samsung Electronics", "change_pct": None}], "US": []},
                     "kr_en": {"at": NOW, "items": [{"title": "Seoul stocks rise", "link": "https://x", "source": "Yonhap", "published": None}]},
                     "valuation": {"date": NOW, "n": 1, "per": 6.5, "pbr": 1.5, "div": None, "below_book": 0, "rows": []},
                     "life": {"us_rates_partial": {"policy": None, "items": [{"key": "us10y2y", "name": "미 국채 장단기 금리차 (10Y-2Y)",
                              "value": -0.25, "change": -0.03, "as_of": "2026-11-24"}], "gap": None}}}
        page.goto(SITE)
        page.locator("#tabKR").click()
        self.assertEqual(page.locator("#heatGrid .t-pct").inner_text(), "-")
        self.assertIn("-0.250%p", page.locator("#ratesTbl").inner_text())
        page.set_viewport_size({"width": 360, "height": 800})
        page.evaluate("mGo('news')")
        page.get_by_role("tab", name="Korea (EN)").click()
        self.assertIn("Seoul stocks rise", page.locator("#m").inner_text())
        page.evaluate("render({...DATA, kr_en: null})")                     # 서버를 다시 켜 영문 뉴스가 아직 없을 때
        self.assertIn("Korean news", page.locator("#m .m-chips").inner_text())
        self.assertNotIn("Korea (EN)", page.locator("#m .m-chips").inner_text())
        for chip in ("all", "idx", "credit", "foreign", "mood"):
            page.evaluate("c => { mChip.market = c; mGo('market'); }", chip)
            self.assertNotRegex(page.locator("#m").inner_text(), r"null|undefined|NaN")

    def test_mobile_switch_preserves_tab_and_survives_refresh(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 800})
        page.goto(SITE)
        page.get_by_role("button", name="뉴스", exact=True).last.click()
        page.get_by_role("tab", name="해외 기사").click()
        page.get_by_role("button", name="Switch to English").click()
        self.assertEqual(page.locator("#m .m-story b").inner_text(), STORY["title"])
        page.evaluate("render(DATA)")
        self.assertEqual(page.locator('.m-nav [aria-current="page"]').inner_text(), "News")
        self.assertEqual(page.locator("#m .m-story p").inner_text(), STORY["summary"])
        page.get_by_role("button", name="한국어로 전환").click()
        self.assertEqual(page.locator("#m .m-story b").inner_text(), STORY["title_ko"])

    def test_korea_insights_and_translated_briefing(self):
        self.data = {**DATA,
                     "briefing": {**DATA["briefing"], "lines_en": ["English briefing"]},
                     "korea_insight": {"usd_return": {"from": "2026-11-01", "to": "2026-11-24",
                                                        "usd_pct": 5.0, "krw_pct": 10.0},
                                        "foreign_flow": [{"date": "2026-11-24", "foreign": -1000}],
                                        "events": [{"date": "2026-11-26", "time_kst": "오전", "title": "금통위 금리 결정",
                                                    "title_en": "Bank of Korea rate decision",
                                                    "source": "https://www.bok.or.kr", "calendar_as_of": "2026-11-19"}]},
                     "life": {"semiconductor_exports": {"as_of": "2026-10", "change_pct": 12.3,
                                                            "url": "https://ecos.bok.or.kr/"}}}
        page = self.page
        page.goto(SITE)
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#lines").inner_text(), "English briefing")
        self.assertEqual(page.locator("#lines").get_attribute("lang"), "en")
        self.assertFalse(page.locator("#briefLanguage").is_visible())
        text = page.locator("#koreaBody").inner_text() + page.locator("#koreaMoreBody").inner_text()
        for expected in ("KOSPI in US dollars", "+5.00%", "Export value index", "2026-10", "−₩100.0bn",
                         "Bank of Korea rate decision", "2026-11-19"):
            self.assertIn(expected, text)
        page.set_viewport_size({"width": 360, "height": 800})
        self.assertEqual(page.locator("#m .m-lines").inner_text(), "English briefing")
        self.assertEqual(page.locator("#m .m-korea-primary, #m .m-trade").count(), 0)
        # 휴대폰 첫 화면에선 수출·일정 칸을 뺐다(데스크톱·전체 터미널엔 그대로)
        self.assertEqual(page.locator("#m .m-korea-more").count(), 0)

    def test_korea_research_navigation_and_source_labels(self):
        page = self.page
        page.goto(SITE)
        self.assertTrue(page.locator("#korea").get_by_role("link", name="한국 리서치").is_visible())
        page.locator("#languageBtn").click()
        self.assertTrue(page.locator("#korea").get_by_role("link", name="Korea Research").is_visible())
        page.set_viewport_size({"width": 320, "height": 800})
        self.assertEqual(page.locator(".m-nav button").count(), 4)
        page.set_viewport_size({"width": 1280, "height": 800})
        page.locator("#korea").get_by_role("link", name="Korea Research").click()
        page.set_viewport_size({"width": 320, "height": 800})
        filings = page.get_by_role("tabpanel", name="Filings & returns")
        filings.get_by_text("Preliminary earnings", exact=True).first.wait_for()
        self.assertEqual(filings.locator("li").count(), 8)
        self.assertEqual(filings.get_by_role("link", name="DART original (Korean)").first.get_attribute("href"),
                         EARNINGS_FILING["url"])
        self.assertTrue(filings.get_by_text("AI summary", exact=True).first.is_visible())
        filings.get_by_role("button", name="Show more filings").click()
        self.assertEqual(filings.locator("li").count(), 9)

        filings.get_by_role("combobox", name="Filing feed").select_option("returns")
        self.assertIn("They do not verify", filings.inner_text())
        self.assertIn("Coverage may be incomplete", filings.inner_text())
        self.assertIn("No English summary.", filings.inner_text())
        self.assertIn("Amended", filings.inner_text())
        self.assertIn("Share cancellation decision", filings.inner_text())
        self.assertNotIn("Preliminary earnings", filings.inner_text())
        self.assertNotIn("AI summary", filings.inner_text())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

        page.get_by_role("tab", name="Filings & returns").press("ArrowRight")
        self.assertFalse(filings.is_visible())
        industry = page.get_by_role("tabpanel", name="Industry")
        self.assertIn("+12.30%", industry.inner_text())
        self.assertIn("does not isolate HBM", industry.inner_text())
        self.assertIn("Semiconductors", industry.inner_text())
        self.assertIn("+302.5%", industry.inner_text())
        self.assertIn("Industry-specific working days are not published.", industry.inner_text())
        self.assertIn("The latest release has no product table", industry.locator("#preliminaryExportsChart").inner_text())
        self.assertIn("2026-11-01–2026-11-10", industry.locator("#preliminaryPeriod").inner_text())
        self.assertNotIn("null", industry.locator("#preliminaryExportSource").inner_text())
        self.assertIn("+12.5%", industry.locator("#industryCycleMetrics").inner_text())
        self.assertIn("+22.3%", industry.locator("#industryCycleMetrics").inner_text())
        self.assertEqual(industry.locator("#industryCycleChart svg").count(), 1)
        self.assertIn("Electronics, computers", industry.locator("#industryCycleMapping").inner_text())
        industry.get_by_role("combobox", name="Industry").select_option("ships")
        self.assertIn("ECOS returned no inventory-index values", industry.locator("#industryCycleChart").inner_text())
        self.assertEqual(industry.locator("#industryCycleChart .industry-cycle-line.inventory").count(), 0)
        page.get_by_role("tab", name="Companies").click()
        companies = page.get_by_role("tabpanel", name="Companies")
        self.assertIn("0.92x", companies.inner_text())
        companies.get_by_role("link", name="SK Telecom").click()
        page.wait_for_url(SITE + "stock.html?code=017670")
        self.assertEqual(page.locator("#stName").inner_text(), "SK Telecom")

    def test_research_company_filters_and_pages_cover_rows_beyond_first_page(self):
        rows = [{"code": f"{i:06}", "name": f"종목{i:02}", "name_en": f"Stock {i:02}", "cap": 100 - i,
                 "market": "KOSPI" if i < 32 else "KOSDAQ", "pbr": None, "div": None} for i in range(1, 35)]
        self.research = {**RESEARCH, "companies": {"directory": True, "date": "2026-12-10", "rows": rows}}
        page = self.page
        page.set_viewport_size({"width": 320, "height": 800})
        page.goto(SITE + "research.html?tab=companies&lang=en")
        panel = page.get_by_role("tabpanel", name="Companies")
        page.get_by_text("Showing 1–30 of 34 stocks").wait_for()
        panel.get_by_role("button", name="Next").click()
        self.assertEqual(panel.locator("tbody tr").count(), 4)
        self.assertTrue(panel.get_by_role("link", name="Stock 34").is_visible())
        panel.get_by_role("button", name="Previous").click()
        panel.get_by_role("combobox", name="Market").select_option("KOSDAQ")
        self.assertEqual(panel.locator("tbody tr").count(), 3)
        search = panel.get_by_role("searchbox", name="Stock name or code")
        for query in ("000034", "stock 34", "종목34"):
            search.fill(query)
            self.assertEqual(panel.locator("tbody tr").count(), 1)
            self.assertEqual(panel.get_by_role("link", name="Stock 34").get_attribute("href"), "stock.html?code=000034")
        search.fill("not listed")
        self.assertIn("No stocks match these filters.", panel.inner_text())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_research_tabs_move_left_on_desktop_and_keep_keyboard_navigation(self):
        page = self.page
        page.goto(SITE + "research.html?tab=industry&lang=en")
        tablist = page.get_by_role("tablist", name="Korea Research")
        industry = tablist.get_by_role("tab", name="Industry", selected=True)
        panel = page.get_by_role("tabpanel", name="Industry")
        self.assertEqual(tablist.get_attribute("aria-orientation"), "vertical")
        tabs_box, panel_box = tablist.bounding_box(), panel.bounding_box()
        self.assertLess(tabs_box["x"] + tabs_box["width"], panel_box["x"])

        industry.press("ArrowDown")
        companies = tablist.get_by_role("tab", name="Companies", selected=True)
        self.assertTrue(companies.evaluate("(el) => el === document.activeElement"))
        self.assertFalse(panel.is_visible())
        companies.press("ArrowUp")
        self.assertTrue(panel.is_visible())

        page.set_viewport_size({"width": 390, "height": 800})
        page.wait_for_function("document.getElementById('researchTabs').getAttribute('aria-orientation') === 'horizontal'")
        tabs_box, panel_box = tablist.bounding_box(), panel.bounding_box()
        self.assertLessEqual(tabs_box["y"] + tabs_box["height"], panel_box["y"])
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        industry.press("ArrowLeft")
        self.assertTrue(page.get_by_role("tabpanel", name="Filings & returns").is_visible())

    def test_home_trade_map_and_research_tab_open_research(self):
        trade = json.loads((WEB.parent / "data" / "research" / "trade.json").read_text(encoding="utf-8"))
        self.research = {**RESEARCH, "trade": trade}
        page = self.page
        page.set_viewport_size({"width": 900, "height": 900})
        page.goto(SITE + "?lang=en")
        self.assertTrue(page.locator(".home-nav").get_by_role("link", name="Research").is_visible())
        card = page.locator("#tradeHome")
        card.locator(".trade-map").wait_for()
        export_zoom = card.locator(".trade-map image").evaluate("(image) => image.transform.baseVal.consolidate().matrix.a")
        self.assertGreaterEqual(export_zoom, 2)
        export_dots = card.locator(".trade-dot circle").evaluate_all(
            "(dots) => dots.map((dot) => [+dot.getAttribute('cx'), +dot.getAttribute('cy')])")
        self.assertEqual(len(export_dots), sum(bool(trade["countries"][row["code"]].get("at"))
                                              for row in trade["products"]["8542"]["flows"]["X"]["partners"]))
        self.assertTrue(all(10 <= x <= 790 and 10 <= y <= 340 for x, y in export_dots))
        self.assertGreaterEqual(min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5
                                    for i, a in enumerate(export_dots) for b in export_dots[i + 1:]), 21)
        card.get_by_role("button", name="Imports").click()
        self.assertIn("Imports from world", card.inner_text())
        self.assertEqual(card.locator(".trade-home-top3 li").count(), 3)
        dots = page.evaluate("""[...document.querySelectorAll('#tradeHome .trade-dot circle')]
            .map((c) => [+c.getAttribute('cx'), +c.getAttribute('cy')])""")
        self.assertTrue(all(10 <= x <= 790 and 10 <= y <= 340 for x, y in dots))
        self.assertLess(card.locator(".trade-map image").evaluate(
            "(image) => image.transform.baseVal.consolidate().matrix.a"), export_zoom)
        self.assertGreaterEqual(min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5
                                    for i, a in enumerate(dots) for b in dots[i + 1:]), 21)
        card.get_by_role("link", name="Open the full trade map in Research").click()
        page.wait_for_url(SITE + "research.html?tab=industry&flow=M")
        industry = page.get_by_role("tabpanel", name="Industry")
        for width in (900, 390):
            page.set_viewport_size({"width": width, "height": 900})
            self.assertEqual(industry.locator(":scope > section").first.locator("#tradeBody .trade-map").count(), 1)
            self.assertLess(industry.locator("#tradeBody").bounding_box()["y"],
                            industry.locator("#preliminaryExportsPanel").bounding_box()["y"])
        self.assertEqual(industry.get_by_role("button", name="Imports").get_attribute("aria-pressed"), "true")
        industry.get_by_role("button", name="Zoom in").click()
        image = industry.locator(".trade-map image")
        self.assertIn("scale(1.6)", image.get_attribute("transform"))
        self.assertEqual(industry.locator(".trade-dot circle").first.get_attribute("r"), "8")
        industry.locator('.trade-dot[data-partner="392"]').click()
        self.assertEqual(industry.locator("#tradeDetails h3").inner_text(), "Japan")
        self.assertIn("scale(1.6)", image.get_attribute("transform"))
        industry.get_by_role("button", name="Reset map").click()
        self.assertEqual(image.get_attribute("transform"), "translate(0 0) scale(1)")
        self.assertEqual(page.locator(".tb-nav a[aria-current=page]").inner_text(), "Research")

    def test_home_category_sidebar_keeps_section_navigation_and_mobile_menu(self):
        page = self.page
        page.emulate_media(reduced_motion="reduce")
        page.goto(SITE + "?lang=en#korea")
        nav = page.get_by_role("navigation", name="Dashboard categories")
        active = nav.locator('[aria-current="location"]')
        active.filter(has_text="Briefing").wait_for()
        rail, board = nav.bounding_box(), page.locator("#board").bounding_box()
        self.assertLessEqual(rail["x"] + rail["width"], board["x"])
        self.assertFalse(page.locator(".tb-nav a[href='research.html']").is_visible())
        self.assertEqual(nav.get_by_role("link", name="On-chain").get_attribute("href"), "onchain.html")
        self.assertEqual(nav.get_by_role("link", name="Backtest").get_attribute("href"), "backtest.html")
        self.assertEqual(nav.get_by_role("link", name="Groups").get_attribute("href"), "groups.html")
        self.assertEqual(nav.get_by_role("link", name="ETF sectors").get_attribute("href"), "etf.html")
        liquidity = page.locator(".home-nav a[href='liquidity.html']")
        investors = page.locator(".home-nav a[href='investors.html']")
        self.assertEqual(liquidity.inner_text(), "Global liquidity")
        self.assertEqual(investors.inner_text(), "Investors")
        self.assertTrue(investors.is_visible())
        self.assertEqual(page.locator(".ws-nav a[href='liquidity.html']").count(), 0)
        self.assertEqual(page.locator(".ws-nav a[href='investors.html']").count(), 0)
        page.locator("#languageBtn").click()
        self.assertEqual(liquidity.inner_text(), "세계 유동성")
        self.assertEqual(investors.inner_text(), "투자자")
        page.locator("#languageBtn").click()
        self.assertEqual(liquidity.inner_text(), "Global liquidity")

        nav.get_by_role("link", name="Calendar").click()
        page.wait_for_url(SITE + "?lang=en#cal")
        self.assertEqual(active.inner_text(), "Calendar")
        self.assertTrue(page.locator("#cal.picked").is_visible())
        self.assertLess(nav.bounding_box()["y"], 100)

        page.set_viewport_size({"width": 390, "height": 800})
        self.assertFalse(page.locator(".home-nav").is_visible())
        self.assertTrue(page.locator("#m").get_by_role("link", name="On-chain").is_visible())
        self.assertTrue(page.locator("#m").get_by_role("link", name="Backtest").is_visible())
        for name in ("Groups", "ETF sectors", "Global liquidity"):
            self.assertTrue(page.locator("#m .m-pages").get_by_role("link", name=name).is_visible())
        page.set_viewport_size({"width": 320, "height": 700})
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        self.assertLessEqual(page.locator("#m .m-backtest").bounding_box()["x"] + page.locator("#m .m-backtest").bounding_box()["width"], 320)

        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(SITE + "stock.html?code=017670")
        self.assertEqual(page.locator(".topbar, .tb-nav").count(), 0)
        self.assertTrue(page.locator(".st-toprow #stamp").is_visible())
        for path in ("guide.html", "research.html", "onchain.html", "backtest.html"):
            with self.subTest(path=path):
                page.set_viewport_size({"width": 1280, "height": 800})
                page.goto(SITE + path)
                top = page.locator(".tb-nav")
                for href in ("groups.html", "etf.html"):
                    self.assertTrue(top.locator(f"a.tb-page[href='{href}']").is_visible())

    def test_investors_opens_from_dashboard_on_mobile_and_tablet(self):
        page = self.page
        for width, menu in ((320, "#m .m-pages"), (390, "#m .m-pages"), (740, ".home-main .tb-nav")):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": 740})
                page.goto(SITE + "?view=terminal&lang=en")
                page.locator(menu).get_by_role("link", name="Investors").click()
                page.wait_for_url(SITE + "investors.html")
                page.get_by_role("heading", name="Investors", exact=True).wait_for()
                links = page.locator(".ws-links a")
                self.assertEqual(links.count(), 8)
                active = page.locator('.ws-links a[aria-current="page"]')
                self.assertEqual(active.inner_text(), "Dashboard")
                bounds = links.evaluate_all("""links => links.map(link => {
                    const cell = link.getBoundingClientRect();
                    const label = link.querySelector("span");
                    const range = document.createRange();
                    range.selectNodeContents(label);
                    const text = range.getBoundingClientRect();
                    return [cell.x, cell.right, text.x, text.right];
                })""")
                self.assertAlmostEqual(bounds[0][0], 0, delta=1)
                self.assertAlmostEqual(bounds[-1][1], width, delta=1)
                for left, right, text_left, text_right in bounds:
                    self.assertGreaterEqual(text_left, left - 0.5)
                    self.assertLessEqual(text_right, right + 0.5)
                active.click()
                page.wait_for_url(SITE + "?view=terminal")
                self.assertTrue(page.locator(menu).get_by_role("link", name="Investors").is_visible())

    def test_dashboard_layout_does_not_jump_when_data_arrives(self):
        # 자료가 오기 전 빈 카드·칸이 다 찬 모양과 같은 자리를 잡아, 자료가 와도 위쪽 칸이 밀리지 않는다(휴대폰·PC)
        self.demo = DEMO_ACCOUNT
        spots = ["#deskDemo", "#deskQuotes", ".desk-section-head", "#m .m-hello", ".board-head", "#valueProp", "#board"]
        where = ("(s) => s.map(q => { const e = document.querySelector(q); if (!e) return null;"
                 " const r = e.getBoundingClientRect(); return r.height ? [q, Math.round(r.top + scrollY), Math.round(r.height)] : null; })"
                 ".filter(Boolean)")
        for width, height in ((390, 844), (1440, 900)):
            page = self.page.context.new_page()  # 폭마다 새 쪽(붙잡은 요청이 앞 쪽과 섞이지 않게)
            self.addCleanup(page.close)
            page.set_viewport_size({"width": width, "height": height})
            held, released = [], []
            page.route("**/api/**", lambda route: route.fallback() if released else held.append(route))
            page.goto(SITE + "?view=terminal&lang=ko", wait_until="domcontentloaded")
            page.wait_for_function("document.querySelector('#deskDemo.demo-skel')")
            before = page.evaluate(where, spots)
            released.append(True)
            for route in held:
                route.fallback()  # 붙잡아 둔 요청을 시험 서버(serve)로 보낸다
            page.wait_for_function("!document.querySelector('#deskDemo.demo-skel') && document.querySelectorAll('#deskQuotes .tk:not(.tk-skel)').length")
            after = page.evaluate(where, spots)
            # 판(#board)은 칸이 차며 아래로 길어질 수 있다: 위치만 같으면 된다
            self.assertEqual([x[:2] for x in before], [x[:2] for x in after], f"{width}px")
            self.assertEqual([x for x in before if x[0] != "#board"], [x for x in after if x[0] != "#board"], f"{width}px")

    def note_data(self):
        """Macro → Korea 노트와 기준일 규칙을 볼 자료: 코스피 11/24 종가, 수급은 하루 밀린 11/23, 국채는 기준일 없음."""
        kospi = {"key": "KOSPI", "name": "코스피", "value": 2500, "change_pct": 0.5, "status": "CLOSE",
                 "as_of": "2026-11-24T16:10:00+09:00", "spark": [1, 2, 3], "days": ["2026-11-20", "2026-11-21", "2026-11-24"]}
        note = {"id": "fomc-test", "event": "fomc", "title": "FOMC 금리 결정", "title_en": "FOMC rate decision",
                "event_at": "2026-11-20T04:00:00+09:00", "source": "https://www.federalreserve.gov/x",
                "facts": [{"key": "kospi", "label": "코스피", "label_en": "KOSPI", "value": 2500, "change": 0.5, "unit": "index",
                           "change_unit": "pct", "as_of": kospi["as_of"], "close": True, "row": "row-kospi", "by": "auto"},
                          {"key": "usdkrw", "label": "원/달러", "label_en": "USD/KRW", "value": None, "change": None, "unit": "krw",
                           "change_unit": "pct", "as_of": None, "close": False, "row": "row-usdkrw", "by": "auto"},
                          {"key": "kospi_foreign_flow", "label": "코스피 외국인 순매수", "label_en": "KOSPI foreign net buying",
                           "value": -1200, "change": None, "unit": "eok", "change_unit": "", "as_of": "2026-11-23", "close": False,
                           "row": "row-kospi-foreign-flow", "by": "auto"}],
                "since": {"from": "2026-11-20", "to": "2026-11-24", "sessions": 2,
                          "kospi": {"from": 2400, "to": 2500, "change_pct": 4.17, "row": "row-kospi"},
                          "foreign": {"sum": -3000, "row": "row-kospi-foreign-flow"}},
                "korea": "", "korea_en": ""}
        return {**DATA, "indices": [kospi],
                "flows": [{"market": "KOSPI", "date": "2026-11-23", "foreign": -1200, "institution": 300, "individual": 900,
                           "rise": 400, "fall": 450, "steady": 50}],
                "macro": [{"key": "us10y", "name": "미 국채 10년", "value": 4.4, "value_text": "4.400%", "change": 0.01,
                           "change_text": "+0.010%p", "as_of": None}],
                "life": {"fx": [{"key": "usdkrw", "name": "달러", "value": 1400, "change_pct": 0.1, "as_of": "2026-11-24T15:30:00+09:00"}],
                         "rates": {"base": {"value": 3.25, "as_of": "2026-11-24"}, "items": [
                             {"key": "ktb3y", "name": "국고채 3년", "value": 2.9, "change": 0.01, "as_of": "2026-11-21"},
                             {"key": "ktb10y", "name": "국고채 10년", "value": 3.1, "change": 0.01, "as_of": "2026-11-20"}]}},
                "macro_note": note}

    def test_macro_note_cites_rows_with_as_of_and_marks_late_or_missing_dates(self):
        self.data = self.note_data()
        page = self.page
        page.clock.set_fixed_time(datetime.fromisoformat(NOW))  # 해가 바뀌면 지난해 날짜에는 연도가 붙는다
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(SITE + "?view=terminal&lang=ko")
        note = page.locator("#macroNote .macro-note")
        self.assertIn("FOMC 금리 결정", note.locator("summary").inner_text())
        self.assertIn("11/20 04:00 발표", note.locator("summary").inner_text())
        facts = note.locator(".mn-facts li")
        self.assertEqual(facts.nth(0).locator("time").inner_text(), "11/24 종가")
        self.assertEqual(facts.nth(1).locator(".mn-v").inner_text(), "—")  # 값이 없으면 지어내지 않는다
        self.assertEqual(facts.nth(1).locator(".asof-none").inner_text(), "—")
        self.assertIn("지연", facts.nth(2).locator("time").inner_text())  # 수급 11/23 < 코스피 최신 거래일 11/24
        self.assertIn("11/20 종가 → 11/24 종가 · 2거래일", note.locator(".mn-since").inner_text())
        # 표: 지수 칩·시장 현황 행에 기준일, 수급은 밀린 날짜라 '지연', 기준일 없는 행은 '—'
        self.assertEqual(page.locator("#deskQuotes .tk .tk-asof").first.inner_text(), "11/24 종가")
        self.assertEqual(page.locator("#row-kospi time").inner_text(), "11/24 종가")
        self.assertIn("is-stale", page.locator("#row-kospi-flow .fl-h time").get_attribute("class"))
        self.assertEqual(page.locator("#row-us10y .asof-none").inner_text(), "—")
        # 툴팁의 '종가'는 마감 값에만(환율처럼 장중 값은 '기준')
        self.assertIn("종가", page.locator("#row-kospi time").get_attribute("title"))
        self.assertNotIn("종가", page.locator("#row-usdkrw time").get_attribute("title"))
        # 국고채(ECOS)는 전 거래일 값이 정상: 코스피 11/24의 전 거래일 11/21이면 지연 아님, 그보다 밀리면 지연
        self.assertNotIn("is-stale", page.locator("#row-rate-ktb3y time").get_attribute("class"))
        self.assertIn("is-stale", page.locator("#row-rate-ktb10y time").get_attribute("class"))
        # 노트 이름 → 그 행으로 옮기고 잠깐 밝힌다(주소도 그 행)
        note.locator("a.mn-cite", has_text="코스피 외국인 순매수").first.click()
        page.wait_for_function("document.querySelector('#row-kospi-foreign-flow').classList.contains('row-flash')")
        self.assertEqual(page.evaluate("location.hash"), "#row-kospi-foreign-flow")
        # 부드럽게 옮겨 가므로 다 옮겨 간 뒤 화면 안에 있는지
        page.wait_for_function("(() => { const r = document.querySelector('#row-kospi-foreign-flow').getBoundingClientRect();"
                               " return r.top >= 0 && r.bottom <= innerHeight; })()", timeout=3000)
        page.wait_for_function("!document.querySelector('.row-flash')", timeout=4000)
        # 영어 화면도 같은 규칙
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#row-kospi time").inner_text(), "Nov 24 close")
        self.assertIn("delayed", page.locator("#row-kospi-flow .fl-h time").inner_text())

    def test_row_address_opens_its_panel_and_phone_note_switches_tab(self):
        self.data = self.note_data()
        page = self.page
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(SITE + "?view=terminal&lang=ko&focus=kospi-flow")
        page.wait_for_function("document.querySelector('#row-kospi-flow')?.classList.contains('row-flash')")
        self.assertEqual(page.evaluate("location.hash"), "#row-kospi-flow")
        # 휴대폰 간단 화면: 시장 탭에 같은 행이 있으면 탭을 바꿔 그 행으로, 없으면(수급) 전체 터미널의 그 칸으로
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "?view=terminal&lang=ko")
        # 휴대폰 노트는 접힌 채로 시작(제목 줄을 눌러야 숫자가 보인다). 1분 갱신으로 다시 그려도 펼친 그대로
        note = page.locator("#m .macro-note")
        self.assertFalse(note.evaluate("e => e.open"))
        self.assertFalse(note.locator(".mn-facts").is_visible())
        note.locator("summary").click()
        page.wait_for_function("mNoteOpen")  # toggle 이벤트가 닿은 뒤
        page.evaluate("renderMobile(DATA, true)")
        self.assertTrue(page.locator("#m .macro-note").evaluate("e => e.open"))
        page.locator("#m .macro-note a.mn-cite", has_text="코스피").first.click()
        page.wait_for_function("document.querySelector('#m [data-row=\"row-kospi\"]')?.classList.contains('row-flash')")
        self.assertEqual(page.locator('#mTabs [aria-current="page"]').inner_text(), "시장")
        self.assertFalse(page.evaluate("document.documentElement.classList.contains('m-full')"))
        page.locator('#mTabs button', has_text="오늘").click()
        page.evaluate("focusPhoneRow('row-usdkrw')")  # 환율은 시장 탭에 없다: 오늘 탭의 알약 칩으로
        page.wait_for_function("document.querySelector('#m .m-pill[data-row=\"row-usdkrw\"]')?.classList.contains('row-flash')")
        self.assertEqual(page.locator('#mTabs [aria-current="page"]').inner_text(), "오늘")
        page.locator("#m .macro-note a.mn-cite", has_text="코스피 외국인 순매수").first.click()
        page.wait_for_function("document.querySelector('#row-kospi-foreign-flow')?.classList.contains('row-flash')")
        self.assertTrue(page.evaluate("document.documentElement.classList.contains('m-full')"))

    def test_phone_simple_view_defers_pc_panels_but_keeps_visitor_count(self):
        # 휴대폰 간단 화면은 숨은 PC 칸을 미루지만(pcStale), 누적 방문자 줄은 시세 응답으로 계속 채운다
        self.data = {**DATA, "visits": {"total": 1234, "today": 56}}
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "?view=terminal&lang=ko")
        visits = page.locator("#m [data-visits]")
        visits.wait_for()
        self.assertTrue(page.evaluate("pcStale"))
        self.assertTrue(visits.inner_text().strip())
        self.assertFalse(any("api/research" in e for e in page.evaluate("performance.getEntriesByType('resource').map(e => e.name)")))
        page.locator(".m-fullbtn").first.click()  # 전체 터미널을 열면 미룬 칸을 그린다
        page.wait_for_function("!pcStale")

    def test_mobile_workspace_omits_watchlist_but_keeps_dashboard_interest(self):
        page = self.page
        page.goto(SITE + "?view=terminal&lang=en")
        watch = page.locator('.ws-links a[data-view="watchlist"]')
        self.assertTrue(watch.is_visible())
        for width in (959, 390, 320):
            page.set_viewport_size({"width": width, "height": 844})
            self.assertFalse(watch.is_visible())
            self.assertEqual(page.locator(".ws-links a:visible").count(), 7)
        page.locator("#mTabs").get_by_role("button", name="Watchlist", exact=True).click()
        self.assertTrue(page.locator("#m .m-search input").is_visible())
        page.locator("#languageBtn").click()
        self.assertFalse(watch.is_visible())
        page.set_viewport_size({"width": 960, "height": 844})
        self.assertTrue(watch.is_visible())
        self.assertEqual(page.locator(".ws-links a:visible").count(), 8)

    def test_workspace_watchlist_shares_existing_data_and_mobile_menu(self):
        page = self.page
        page.goto(SITE + "?view=terminal&lang=en")
        workspace = page.get_by_role("navigation", name="Workspace", exact=True)
        page.locator("#watchChips button").first.click()
        workspace.get_by_role("link", name="Watchlist", exact=True).click()
        page.set_viewport_size({"width": 320, "height": 720})
        title = page.get_by_role("heading", name="Watchlist", exact=True, level=1)
        add = page.get_by_role("button", name="Add", exact=True)
        add.wait_for()
        title_box, add_box = title.bounding_box(), add.bounding_box()
        self.assertLess(title_box["x"] + title_box["width"], add_box["x"])
        self.assertLess(title_box["y"], add_box["y"] + add_box["height"])
        self.assertGreater(title_box["y"] + title_box["height"], add_box["y"])
        add.click()
        self.assertTrue(page.locator("#watchInput").is_visible())
        add.click()
        self.assertFalse(page.locator("#watchInput").is_visible())
        self.assertFalse(page.locator("#watchTbl .del").is_visible())
        self.assertFalse(page.locator("#brief").is_visible())
        self.assertFalse(page.locator("#m").is_visible())
        page.get_by_role("button", name="Edit", exact=True).click()
        self.assertTrue(page.locator("#watchTbl .del").is_visible())
        page.locator("#watchTbl .del").click()
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1'))"), [])
        self.assertFalse(page.locator("#watchEdit").is_visible())
        self.assertTrue(page.locator("#watchInput").is_visible())
        self.assertEqual(workspace.locator(".ws-links a:visible").count(), 7)
        self.assertEqual(workspace.locator(".ws-links").bounding_box()["y"], 664)
        self.assertEqual(workspace.get_by_role("link", name="Community").get_attribute("href"), "community.html")
        workspace.get_by_role("link", name="About Workers Terminal").click()
        self.assertTrue(page.locator("#landing").is_visible())
        page.locator("#lpOpen").click()
        self.assertIn("view=terminal", page.url)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_watchlist_dashboard_uses_individual_cards_sized_for_their_content(self):
        page = self.page
        self.data = {**DATA, "indices": [{**DATA["indices"][0], "spark": [2490, 2520, 2500], "as_of": NOW}],
                     "life": {"rates": {"base": {"value": 3.25, "as_of": NOW}, "items": []}}}
        items = [{"kind": "ind", "code": "ind:base", "name": "기준금리"},
                 {"kind": "ind", "code": "ind:KOSPI", "name": "코스피"},
                 {"code": STOCK["code"], "name": STOCK["name"], "market": "KOSPI"}]
        page.add_init_script(f"localStorage.setItem('pt.watch.v1', {json.dumps(json.dumps(items))})")
        page.route("**/api/quotes?*", lambda route: route.fulfill(json=[{**STOCK, "nation": "KOR", "price_text": "66,900원"}]))
        page.goto(SITE + "?view=watchlist&lang=en")
        base = page.locator('.watch-card[data-watch-code="ind:base"]')
        kospi = page.locator('.watch-card[data-watch-code="ind:KOSPI"]')
        stock = page.locator(f'.watch-card[data-watch-code="{STOCK["code"]}"]')
        page.wait_for_function("document.querySelectorAll('.watch-card.with-chart').length === 2")
        self.assertEqual(page.locator("#watchTbl .watch-card").count(), 3)
        self.assertEqual(page.locator("#watchTbl .tr").count(), 0)
        self.assertEqual(base.locator(".watch-value").inner_text(), "3.25%")
        self.assertEqual(stock.locator("h3").inner_text(), "SK Telecom")
        self.assertIn("Nov 24", kospi.locator(".data-time").inner_text())
        self.assertIn("2026-11-24", kospi.locator(".data-time").get_attribute("title"))
        self.assertGreater(kospi.bounding_box()["width"], base.bounding_box()["width"])
        self.assertGreater(kospi.bounding_box()["height"], base.bounding_box()["height"])
        self.assertFalse(base.locator(".watch-card-controls").is_visible())
        for width in (768, 390, 320):
            page.set_viewport_size({"width": width, "height": 900})
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            for card in (base, kospi, stock):
                self.assertGreaterEqual(card.bounding_box()["x"], 0)
                self.assertLessEqual(card.bounding_box()["x"] + card.bounding_box()["width"], width)
                if width < 600:
                    self.assertLessEqual(card.bounding_box()["height"], 112)
                    self.assertTrue(card.locator("h3").is_visible())
                    self.assertTrue(card.locator(".watch-value").is_visible())
                    self.assertFalse(card.locator(".watch-category").is_visible())
                    self.assertFalse(card.locator(".data-time").is_visible())
                    self.assertFalse(card.locator(".del").is_visible())
            if width < 600:
                self.assertAlmostEqual(kospi.bounding_box()["width"], base.bounding_box()["width"], delta=1)
                self.assertAlmostEqual(kospi.bounding_box()["y"], base.bounding_box()["y"], delta=1)
                self.assertFalse(kospi.locator(".watch-trend").is_visible())
                self.assertTrue(kospi.locator(".watch-change").is_visible())
                self.assertFalse(page.locator(".watch-heading p").is_visible())
                self.assertFalse(page.locator("#watchHint").is_visible())
        page.set_viewport_size({"width": 1440, "height": 900})
        self.assertTrue(kospi.locator(".watch-trend").is_visible())
        self.assertTrue(kospi.locator(".data-time").is_visible())
        self.assertTrue(kospi.locator(".del").is_visible())
        self.assertGreater(kospi.bounding_box()["width"], base.bounding_box()["width"])

    def test_mobile_watchlist_fits_ten_cards_without_scrolling(self):
        page = self.page
        items = [{"kind": "ind", "code": f"ind:{code}", "name": code}
                 for code in ("usd", "fg_cnn", "semi", "base", "btc", "us10y", "cpi", "apt", "KOSPI")]
        items.append({"code": STOCK["code"], "name": STOCK["name"], "market": "KOSPI"})
        page.add_init_script(f"localStorage.setItem('pt.watch.v1', {json.dumps(json.dumps(items))})")
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "?view=watchlist&lang=en")
        page.wait_for_function("document.querySelectorAll('.watch-card').length === 10")
        for language in ("en", "ko"):
            if language == "ko":
                page.locator("#languageBtn").click()
            self.assertEqual(page.locator(".watch-card").count(), 10)
            self.assertLessEqual(page.locator(".watch-grid").bounding_box()["height"], 600)
            last = page.locator(".watch-card").last.bounding_box()
            menu = page.locator(".ws-links").bounding_box()
            self.assertLessEqual(last["y"] + last["height"], menu["y"])
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_watchlist_card_reordering_is_saved_and_works_on_mobile(self):
        page = self.page
        items = [{"kind": "ind", "code": "ind:base", "name": "기준금리"},
                 {"kind": "ind", "code": "ind:KOSPI", "name": "코스피"},
                 {"kind": "ind", "code": "ind:.VIX", "name": "VIX"}]
        page.add_init_script(f"if (!localStorage.getItem('pt.watch.v1')) localStorage.setItem('pt.watch.v1', {json.dumps(json.dumps(items))})")
        page.goto(SITE + "?view=watchlist&lang=en")
        order = lambda: page.locator(".watch-card").evaluate_all("(cards) => cards.map(card => card.dataset.watchCode)")
        saved = lambda: page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1')).map(item => item.code)")
        page.locator("#watchEdit").click()
        self.assertEqual(page.locator("#watchEdit").get_attribute("aria-pressed"), "true")
        first = page.locator('.watch-card[data-watch-code="ind:base"]')
        self.assertTrue(first.locator('[data-watch-move="-1"]').is_disabled())
        first.locator('[data-watch-move="1"]').click()
        self.assertEqual(order(), ["ind:KOSPI", "ind:base", "ind:.VIX"])
        self.assertEqual(saved(), order())
        page.reload()
        page.locator(".watch-card").first.wait_for()
        self.assertEqual(order(), ["ind:KOSPI", "ind:base", "ind:.VIX"])
        page.locator("#watchEdit").click()
        first.locator(".watch-handle").drag_to(page.locator('.watch-card[data-watch-code="ind:.VIX"]'))
        self.assertEqual(order(), ["ind:KOSPI", "ind:.VIX", "ind:base"])
        self.assertEqual(saved(), order())
        self.assertTrue(first.locator('[data-watch-move="1"]').is_disabled())
        page.set_viewport_size({"width": 320, "height": 900})
        first.locator('[data-watch-move="-1"]').click()
        self.assertEqual(order(), ["ind:KOSPI", "ind:base", "ind:.VIX"])
        self.assertEqual(saved(), order())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        for card in page.locator(".watch-card").all():
            bounds = card.bounding_box()
            for button in card.locator(".watch-card-controls button").all():
                box = button.bounding_box()
                self.assertGreaterEqual(box["x"], bounds["x"])
                self.assertLessEqual(box["x"] + box["width"], bounds["x"] + bounds["width"])
        first.locator(".del").click()
        self.assertEqual(saved(), ["ind:KOSPI", "ind:.VIX"])
        page.locator("#watchEdit").click()
        self.assertFalse(page.locator(".watch-card-controls").first.is_visible())

    def test_watchlist_cards_drag_without_editing_and_keep_links_clickable(self):
        page = self.page
        items = [{"kind": "ind", "code": "ind:base", "name": "기준금리"},
                 {"kind": "ind", "code": "ind:KOSPI", "name": "코스피"},
                 {"code": STOCK["code"], "name": STOCK["name"], "market": "KOSPI"}]
        page.add_init_script(f"if (!localStorage.getItem('pt.watch.v1')) localStorage.setItem('pt.watch.v1', {json.dumps(json.dumps(items))})")
        page.route("**/api/quotes?*", lambda route: route.fulfill(json=[{**STOCK, "url": "stock.html?code=017670"}]))
        page.goto(SITE + "?view=watchlist&lang=en")
        stock = page.locator(f'.watch-card[data-watch-code="{STOCK["code"]}"]')
        title = stock.locator("h3 a")
        title.wait_for()
        title.drag_to(page.locator('.watch-card[data-watch-code="ind:base"]'))
        expected = [STOCK["code"], "ind:base", "ind:KOSPI"]
        self.assertEqual(page.locator("#watchTbl .watch-card").evaluate_all("(cards) => cards.map(c => c.dataset.watchCode)"), expected)
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1')).map(c => c.code)"), expected)
        self.assertEqual(page.locator("#watchEdit").get_attribute("aria-pressed"), "false")
        self.assertFalse(stock.locator(".watch-card-controls").is_visible())
        stock.drag_to(page.locator("#watchT"))
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1')).map(c => c.code)"), expected)
        page.reload()
        title.wait_for()
        self.assertEqual(page.locator("#watchTbl .watch-card").evaluate_all("(cards) => cards.map(c => c.dataset.watchCode)"), expected)
        title.click()
        page.wait_for_url(SITE + "stock.html?code=017670")

    def test_mobile_watchlist_long_press_drag_preserves_scrolling_and_taps(self):
        page = self.page
        codes = ["base", "KOSPI", "usd", "fg_cnn", "semi", "btc", "us10y", "cpi", "apt"]
        items = [{"kind": "ind", "code": f"ind:{code}", "name": code} for code in codes]
        items.append({"code": STOCK["code"], "name": STOCK["name"], "market": "KOSPI"})
        page.add_init_script(f"if (!localStorage.getItem('pt.watch.v1')) localStorage.setItem('pt.watch.v1', {json.dumps(json.dumps(items))})")
        page.route("**/api/quotes?*", lambda route: route.fulfill(json=[{**STOCK, "url": "stock.html?code=017670"}]))
        page.set_viewport_size({"width": 390, "height": 480})
        session = page.context.new_cdp_session(page)
        self.addCleanup(session.detach)
        session.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
        page.goto(SITE + "?view=watchlist&lang=en")
        page.wait_for_function("document.querySelectorAll('#watchTbl .watch-card').length === 10")
        saved = lambda: page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1')).map(c => c.code)")
        original = saved()
        base = page.locator('.watch-card[data-watch-code="ind:base"]')
        kospi = page.locator('.watch-card[data-watch-code="ind:KOSPI"]')
        center = lambda card: card.evaluate("""card => {
            const r = card.getBoundingClientRect(); return {x: r.x + r.width/2, y: r.y + r.height/2};
        }""")
        def touch(kind, point=None):
            session.send("Input.dispatchTouchEvent", {"type": kind,
                         "touchPoints": [{"id": 1, **point}] if point else []})

        start = center(base)
        touch("touchStart", start)
        touch("touchMove", {**start, "y": start["y"] - 70})
        touch("touchEnd")
        page.wait_for_function("scrollY > 0")
        self.assertEqual(page.locator(".watch-drag-preview").count(), 0)
        self.assertEqual(saved(), original)
        page.evaluate("window.scrollTo(0, 0)")

        touch("touchStart", center(base))
        page.wait_for_function("document.querySelector('.watch-drag-preview')")
        self.assertEqual(page.locator("#watchEdit").get_attribute("aria-pressed"), "false")
        self.assertLess(base.bounding_box()["width"], 200)
        page.evaluate("renderWatch()")
        self.assertTrue(base.evaluate("card => card.classList.contains('dragging')"))
        touch("touchMove", {"x": 100, "y": 414})
        page.wait_for_function("scrollY > 0")
        touch("touchCancel")
        self.assertEqual(page.locator(".watch-drag-preview").count(), 0)
        self.assertEqual(page.locator(".watch-card.dragging, .watch-card.drop-target").count(), 0)
        self.assertEqual(saved(), original)
        page.evaluate("window.scrollTo(0, 0)")

        touch("touchStart", center(base))
        page.wait_for_function("document.querySelector('.watch-drag-preview')")
        touch("touchMove", center(kospi))
        self.assertTrue(kospi.evaluate("card => card.classList.contains('drop-target')"))
        self.assertEqual(page.evaluate("scrollY"), 0)
        touch("touchEnd")
        expected = ["ind:KOSPI", "ind:base", *original[2:]]
        self.assertEqual(saved(), expected)
        self.assertEqual(page.locator(".watch-drag-preview").count(), 0)
        page.reload()
        page.wait_for_function("document.querySelectorAll('#watchTbl .watch-card').length === 10")
        self.assertEqual(page.locator("#watchTbl .watch-card").evaluate_all("(cards) => cards.map(c => c.dataset.watchCode)"), expected)
        page.set_viewport_size({"width": 390, "height": 844})
        title = page.locator(f'.watch-card[data-watch-code="{STOCK["code"]}"] h3 a')
        title.wait_for()
        touch("touchStart", center(title))
        touch("touchEnd")
        page.wait_for_url(SITE + "stock.html?code=017670")

    def test_community_public_read_is_localized_and_renders_user_text_safely(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.goto(SITE + "community.html?lang=en")
        page.get_by_role("heading", name="Community", exact=True).wait_for()
        item = page.locator("#discussionList a")
        item.wait_for()
        self.assertIn("<img", item.inner_text())
        self.assertEqual(page.locator("#discussionList img").count(), 0)
        self.assertTrue(page.get_by_text("Discussions are public.", exact=False).is_visible())
        self.assertFalse(page.locator("#signIn").is_visible())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

        item.click()
        page.get_by_role("heading", name="<img src=x onerror=alert(1)>", exact=True, level=2).wait_for()
        self.assertEqual(page.locator("#thread img, #thread script").count(), 0)
        self.assertIn("<script>unsafe</script>", page.locator("#discussionList").inner_text())
        page.locator("#languageBtn").click()
        self.assertTrue(page.get_by_role("heading", name="커뮤니티", exact=True).is_visible())

    def test_signed_in_member_can_publish_a_topic_and_reply(self):
        page = self.page
        writes = []
        created = {"id": 42, "title": "First topic", "body": "A member post",
                   "author": "Investor-a1b2c3d4", "created": 1797000000}

        def community_api(route):
            request = route.request
            path = urlsplit(request.url).path.removeprefix("/")
            if path == "api/community/session":
                route.fulfill(json={"member": "Investor-a1b2c3d4", "google_client_id": "test-client"})
            elif path == "api/community/topics" and request.method == "POST":
                writes.append((path, request.post_data_json))
                route.fulfill(status=201, json={"id": 42})
            elif path == "api/community/topics":
                route.fulfill(json={"items": [], "next": None})
            elif path == "api/community/topics/42/replies" and request.method == "POST":
                writes.append((path, request.post_data_json))
                route.fulfill(status=201, json={"id": 7})
            elif path == "api/community/topics/42":
                route.fulfill(json={"topic": created, "replies": {"items": [
                    {"id": 7, "body": "A member reply", "author": "Investor-a1b2c3d4", "created": 1797000001}
                ], "next": None}})
            else:
                route.fulfill(status=404, json={"detail": "not found"})

        page.route("**/api/community/**", community_api)
        page.set_viewport_size({"width": 320, "height": 740})
        page.goto(SITE + "community.html?lang=en")
        page.get_by_role("button", name="New discussion").wait_for()
        self.assertIn("assigned automatically", page.locator("#memberNote").inner_text())
        self.assertTrue(page.locator("#memberNote").is_visible())
        self.assertFalse(page.locator(".forum .ws-hero p").is_visible())
        self.assertLess(page.get_by_role("heading", name="Latest discussions").bounding_box()["y"], 420)
        self.assertTrue(page.get_by_role("link", name="Community privacy notice").is_visible())
        page.get_by_role("button", name="New discussion").click()
        page.get_by_label("Title").fill("First topic")
        page.get_by_label("Message").fill("A member post")
        page.get_by_role("button", name="Publish discussion").click()
        page.get_by_role("heading", name="First topic", exact=True, level=2).wait_for()
        page.get_by_label("Your reply").fill("A member reply")
        page.get_by_role("button", name="Post reply").click()
        page.get_by_text("Reply posted.", exact=True).wait_for()
        self.assertIn("A member reply", page.locator("#discussionList").inner_text())
        self.assertEqual(writes, [
            ("api/community/topics", {"title": "First topic", "body": "A member post"}),
            ("api/community/topics/42/replies", {"body": "A member reply"}),
        ])
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_dashboard_demo_account_card_in_both_languages_and_without_server(self):
        page = self.page
        page.goto(SITE)
        card = page.locator("#deskDemo")
        card.get_by_text("한국·미국 종목으로 과거 수익률 비교").wait_for()  # 계좌를 못 받으면 원래 바로가기
        self.demo = DEMO_ACCOUNT
        page.reload()
        page.locator("#deskDemo.demo-on").wait_for()
        self.assertEqual(card.get_attribute("href"), "portfolio.html")
        self.assertEqual(card.locator(".demo-logos").inner_text().split(), ["SKH", "SEC", "+8"])
        self.assertEqual(card.locator(".demo-value").inner_text().split(), ["US$217,226", "↗", "119.4%"])
        self.assertEqual([m.inner_text().split("\n") for m in card.locator(".demo-move").all()],
                         [["1일", "↘ US$9,982 (4.4%)"], ["3개월", "↘ US$79,055 (26.7%)"]])
        self.assertEqual(card.locator(".demo-move .down").count(), 2)
        self.assertEqual(card.locator(".spark polyline").count(), 1)
        self.assertIn("SK하이닉스 35.7%", card.get_attribute("title"))
        page.locator("#languageBtn").click()
        self.assertEqual(card.locator(".demo-title").inner_text(), "Demo portfolio")
        self.assertEqual(card.locator(".demo-move b").all_inner_texts(), ["1D", "3M"])
        self.assertIn("since Jan 2, 2025", card.locator(".demo-note").inner_text())
        self.assertIn("SK hynix 35.7%", card.get_attribute("title"))
        page.set_viewport_size({"width": 320, "height": 740})
        widths = page.evaluate("""() => [...document.querySelectorAll('.desk-shortcut')]
            .map((e) => [e.getBoundingClientRect().width, e.scrollWidth, e.clientWidth])""")
        self.assertEqual(widths[0][0], widths[1][0])  # 휴대폰에선 한 줄에 하나씩
        self.assertTrue(all(scroll <= client for _, scroll, client in widths))

    def test_dashboard_card_shows_my_portfolio_instead_of_the_demo_once_it_exists(self):
        """내 포트폴리오를 만들면 대시보드 카드는 데모 대신 그것을 보인다(거래는 이 브라우저에만, 서버는 계산만). 지우면 데모로 돌아간다."""
        page, sent, answers = self.page, [], []
        self.demo = DEMO_ACCOUNT
        lots = [{"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "nation": "KOR", "shares": 10, "price": 67200, "date": "2025-01-02"},
                {"code": "AAPL.O", "name": "애플", "name_en": "Apple", "nation": "USA", "shares": 10, "price": 96, "date": "2025-01-02"}]
        mine = {**{k: v for k, v in TRACKED.items() if k != "history"}, "return_pct": 30.0, "curve": [120.0, 125.0, 130.0],
                "m3": {"from": "2026-08-26", "change": 10.0, "change_pct": 8.33}, "holdings": [{**x, "label": None} for x in TRACKED["holdings"]]}

        def track(route):
            sent.append(route.request.post_data_json)
            answer = answers.pop(0) if answers else mine
            route.fulfill(status=answer, json={"error": "x"}) if isinstance(answer, int) else route.fulfill(json=answer)
        page.route("**/api/portfolio/track?card=1", track)
        save = "lots => lots ? localStorage.setItem('pt.portfolio', JSON.stringify({v: 1, lots})) : localStorage.removeItem('pt.portfolio')"
        card, ready = page.locator("#deskDemo"), page.locator("#deskDemo:not(.demo-skel)")
        moves = lambda: [m.inner_text().split("\n") for m in card.locator(".demo-move").all()]

        page.goto(SITE + "?view=terminal")
        ready.get_by_text("데모 포트폴리오").wait_for()
        self.assertEqual(sent, [])  # 만든 것이 없으면 아무것도 보내지 않는다
        # 만들고 '뒤로'로 돌아오면 브라우저가 보관해 둔 화면이 그대로 되살아난다: 그때도 바뀐다
        page.evaluate(save, lots)
        page.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        ready.get_by_text("내 포트폴리오").wait_for()
        self.assertEqual(sent, [{"lots": [{k: x[k] for k in ("code", "shares", "price", "date")} for x in lots]}])
        self.assertEqual(card.get_attribute("href"), "portfolio.html?p=mine")
        self.assertEqual(card.locator(".demo-logos").inner_text().split(), ["SE", "AAPL"])
        self.assertEqual(card.locator(".demo-value").inner_text().split(), ["US$130", "↗", "30.0%"])
        self.assertEqual(moves(), [["1일", "↘ US$2.00 (1.5%)"], ["3개월", "↗ US$10.00 (8.3%)"]])
        self.assertEqual(card.locator(".demo-note").inner_text(), "2종목 · 이 브라우저에만 저장돼 있습니다")
        self.assertEqual(card.locator(".spark polyline").count(), 1)
        self.assertNotIn("데모", card.inner_text())
        page.locator("#languageBtn").click()
        self.assertEqual(card.locator(".demo-title").inner_text(), "My portfolio")
        self.assertEqual(card.locator(".demo-note").inner_text(), "2 holdings · saved only in this browser")
        page.goto(SITE + "?view=terminal&lang=zh")  # 막 계산해 둔 것부터 바로 보인다
        ready.get_by_text("我的投资组合").wait_for()
        self.assertEqual(card.locator(".demo-note").inner_text(), "2 只持仓 · 仅保存在此浏览器中")

        # 산 지 3개월이 안 됐으면 3개월 대신 산 뒤 전체 손익
        answers.append({**mine, "m3": None})
        page.evaluate("sessionStorage.clear()")
        page.goto(SITE + "?view=terminal&lang=ko")
        ready.get_by_text("전체").wait_for()
        self.assertEqual(moves()[1], ["전체", "↗ US$30.00 (30.0%)"])

        # 계산이 몰리면(429) 빈 카드로 기다렸다 다시 묻고, 계산할 수 없으면 데모가 아니라 내 포트폴리오로 가는 바로가기
        page.clock.install()
        answers += [429, 422]
        page.evaluate("sessionStorage.clear()")
        page.goto(SITE + "?view=terminal&lang=ko")
        page.wait_for_function("document.querySelector('#deskQuotes .tk:not(.tk-skel)')")
        self.assertEqual(len(answers), 1)
        self.assertEqual(page.locator("#deskDemo.demo-skel .demo-title").inner_text(), "내 포트폴리오")
        page.clock.run_for(3000)
        ready.get_by_text("2종목 · 지금은 평가액을 계산하지 못했습니다").wait_for()
        self.assertEqual(card.get_attribute("href"), "portfolio.html?p=mine")
        self.assertNotIn("데모", card.inner_text())

        # 다른 탭에서 지우면 다시 데모
        page.evaluate(save, None)
        page.evaluate("dispatchEvent(new StorageEvent('storage', {key: 'pt.portfolio'}))")
        ready.get_by_text("데모 포트폴리오").wait_for()
        self.assertEqual(card.get_attribute("href"), "portfolio.html")
        self.assertEqual(card.locator(".demo-logos").inner_text().split(), ["SKH", "SEC", "+8"])

    def test_mobile_dashboard_deep_link_opens_market_and_can_return_to_overview(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.goto(SITE + "?lang=en")
        page.locator("#deskQuotes button").first.wait_for()
        page.goto(SITE + "?lang=en#market")
        page.locator("#market.picked").wait_for()
        self.assertFalse(page.locator("#deskOverview").is_visible())
        page.locator(".m-back").click()
        self.assertNotIn("#market", page.url)
        page.reload()
        page.locator("#deskQuotes button").first.click()
        self.assertEqual(page.locator('.m-nav [aria-current="page"]').inner_text(), "Market")
        self.assertEqual(page.locator(".ws-links a[aria-current]").inner_text(), "Dashboard")

    def test_patterns_page_lists_matches_with_candles_for_the_picked_pattern(self):
        self.patterns = PATTERNS
        page = self.page
        page.emulate_media(reduced_motion="reduce")
        page.set_viewport_size({"width": 700, "height": 740})   # 카드가 전부 보이는 가장 좁은 쪽(태블릿). 휴대폰 폭은 작은 칸 시험들이 본다
        page.goto(SITE + "patterns.html?lang=en")
        page.get_by_role("heading", name="Chart patterns", level=1).wait_for()
        cards = page.locator("#cpMatches article")
        cards.first.wait_for()
        self.assertEqual(page.title(), "Korean & US Stock Chart Patterns — Double Bottoms, Triangles, Cup & Handle · Worker's Terminal")
        self.assertRegex(page.locator("#cpStatus").inner_text(),
                         r"^As of the Dec 30(, 2026)? close · 315 stocks scanned · Updated 2026-12-30 16:43 KST$")
        # 주소에 모양이 없으면 요약을 받고, 종목이 있는 첫 모양을 이어서 받는다
        self.assertEqual(self.pattern_requests, ["kr", "kr/double_bottom"])
        picker = page.get_by_role("navigation", name="Choose a chart pattern")
        self.assertEqual(picker.get_by_role("link").count(), 14)
        self.assertEqual([g.get_attribute("aria-label") for g in picker.get_by_role("group").all()],
                         ["Trendlines", "Peaks & troughs", "Between two lines", "Other shapes"])
        current = picker.locator("a[aria-current]")
        self.assertEqual((current.get_attribute("href"), current.get_attribute("aria-label")), ("#double_bottom", "Double bottom: 12 stocks"))
        self.assertEqual(current.locator("svg").get_attribute("aria-hidden"), "true")
        title = page.locator("#cpTitle").inner_text()
        self.assertIn("Double bottom", title)
        self.assertIn("Top 8 of 12 stocks by textbook fit", title)
        self.assertEqual(page.locator("#cpPlain").inner_text(), "Two lows at about the same level, like the letter W.")
        guide = page.locator("#cpGuide")
        self.assertFalse(guide.locator("#cpGuideBody").is_visible())     # 긴 기준 글은 접어 둔다
        guide.locator("summary").click()
        self.assertIn("Sources: ", guide.locator(".cp-src").inner_text())
        self.assertNotRegex(guide.inner_text(), r"[가-힣]")

        self.assertEqual(cards.count(), 2)
        first = cards.first
        name = first.get_by_role("heading", level=3).get_by_role("link")
        self.assertEqual((name.inner_text(), name.get_attribute("href")), ("Samsung Electronics", "stock.html?code=005930"))
        self.assertIn("005930 · KOSPI", first.inner_text())
        self.assertEqual(first.locator(".cp-score b").inner_text(), "89")
        self.assertIn("Textbook fit", first.locator(".cp-score").inner_text())
        summary = first.locator(".cp-summary")
        self.assertEqual((summary.inner_text(), summary.get_attribute("lang")), ("Double bottom 1,000 · 1,010 · neckline 1,120", "en"))
        self.assertEqual(cards.nth(1).get_by_role("heading", level=3).get_by_role("link").inner_text(), "에코프로비엠")   # 영어 이름을 모르면 한국어 이름
        self.assertIn("247540 · KOSDAQ", cards.nth(1).inner_text())
        plot = first.locator(".cp-plot")
        self.assertEqual(plot.get_attribute("aria-label"), "Samsung Electronics: 60 daily bars. Use the left and right arrow keys to read each day.")
        plot.locator("svg polyline").nth(1).wait_for(state="attached")
        self.assertEqual(plot.locator("svg polyline").count(), 2)
        self.assertEqual(plot.locator("svg path.cp-body").count(), 2)     # 오른 봉 · 내린 봉
        self.assertEqual(first.locator(".cp-legend li").all_inner_texts(), ["Neckline 1,120", "Skeleton"])
        self.assertEqual(first.get_by_role("list", name="Lines on the chart").get_by_role("listitem").count(), 2)
        self.assertLessEqual(plot.locator("svg").bounding_box()["width"], plot.bounding_box()["width"] + 0.5)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 700)
        self.assertTrue(page.get_by_text("not investment advice or price forecasts", exact=False).is_visible())

        # 종목이 없는 모양: 없다고 알려 준다. 고른 모양의 칸이 화면 아래쪽에 있으면 그리로 화면을 옮긴다
        picker.get_by_role("link", name="Triple top: 0 stocks").click()
        page.get_by_text("No stock matches this pattern as of the Dec 30", exact=False).wait_for()
        self.assertTrue(page.url.endswith("#triple_top"))
        self.assertEqual(cards.count(), 0)
        self.assertEqual(picker.locator("a[aria-current]").get_attribute("href"), "#triple_top")
        self.assertLess(page.locator("#cpAbout").bounding_box()["y"], 740 * 0.6)
        # 깃발형은 최근 90봉만 그린다(짧은 모양이 오른쪽 끝에 눌리지 않게). 선 이름은 영어로
        picker.get_by_role("link", name="Flag / pennant: 1 stock").click()
        cards.first.wait_for()
        self.assertIn("SK hynix: 90 daily bars.", cards.first.locator(".cp-plot").get_attribute("aria-label"))
        self.assertEqual(cards.first.locator(".cp-legend li").all_inner_texts(), ["Flag top 1,110", "Flag bottom 1,030", "Pole"])
        cards.first.locator(".cp-plot svg polyline").nth(2).wait_for(state="attached")   # 차트는 자리가 잡힌 다음 프레임에 그린다
        self.assertEqual(cards.first.locator(".cp-plot svg polyline").count(), 3)
        # 이미 받은 모양으로 돌아가면 다시 묻지 않는다
        asked = len(self.pattern_requests)
        picker.get_by_role("link", name="Double bottom: 12 stocks").click()
        cards.nth(1).wait_for()
        self.assertEqual(len(self.pattern_requests), asked)
        page.go_back()                                                   # 뒤로 가기 = 직전에 본 모양
        page.locator("#cpTitle", has_text="Flag / pennant").wait_for()
        self.assertEqual(cards.count(), 1)

    def test_patterns_chart_reads_each_day_by_pointer_and_keyboard(self):
        self.patterns = PATTERNS
        page = self.page
        page.emulate_media(reduced_motion="reduce")                      # 부드러운 스크롤이 끝나기 전에 위치를 재지 않게
        page.clock.set_fixed_time(datetime(2026, 12, 31, 12))            # 일봉과 같은 해: 그래도 읽기 줄의 날짜는 연도까지 쓴다
        page.goto(SITE + "patterns.html?lang=ko#double_bottom")
        card = page.locator("#cpMatches article").first
        card.wait_for()
        self.assertEqual(self.pattern_requests, ["kr/double_bottom"])   # 주소에 모양이 있으면 한 번에 받는다
        self.assertIn("12/30 종가 기준", page.locator("#cpStatus").inner_text())   # 위 상태 줄은 올해 날짜를 짧게 쓴다
        self.assertEqual(page.title(), "차트 패턴 · worker's terminal")
        self.assertEqual(page.get_by_role("navigation", name="차트 모양 고르기").locator("a[aria-current]").get_attribute("aria-label"), "쌍바닥: 12종목")
        self.assertEqual(card.get_by_role("heading", level=3).get_by_role("link").inner_text(), "삼성전자")
        self.assertIn("정석 부합도", card.locator(".cp-score").inner_text())
        self.assertEqual(card.locator(".cp-summary").inner_text(), "쌍바닥 1,000 · 1,010 · 넥라인 1,120")
        match = PATTERNS["matches"]["double_bottom"][0]

        def line(i):                                                     # 읽기 줄의 날짜는 늘 연도까지 쓴다
            return " ".join([match["dates"][i], f"시가 {match['o'][i]:,}", f"고가 {match['h'][i]:,}", f"저가 {match['l'][i]:,}",
                             f"종가 {match['c'][i]:,}"])
        read = card.locator(".cp-read")
        text = lambda: " ".join(read.inner_text().split())
        self.assertEqual(text(), line(59))                               # 처음엔 마지막 날
        self.assertEqual(card.locator(".cp-legend li").all_inner_texts(), ["넥라인 1,120", "골격"])
        plot = card.locator(".cp-plot")
        self.assertEqual(plot.get_attribute("aria-label"), "삼성전자 일봉 60개. 좌우 화살표 키로 날짜를 옮기면 그 날 값을 읽습니다.")
        shown = lambda: plot.locator(".cp-hair").get_attribute("hidden") is None   # 십자선(세로선)이 보이는가
        self.assertFalse(shown())
        plot.focus()
        self.assertTrue(shown())
        page.keyboard.press("ArrowLeft")
        self.assertEqual(text(), line(58))
        self.assertEqual(read.get_attribute("aria-live"), "polite")      # 키보드로 옮긴 값은 읽어 준다
        page.keyboard.press("Home")
        self.assertEqual(text(), line(0))
        self.assertEqual(card.locator(".cp-legend li").first.inner_text(), "넥라인 –")   # 선이 지나지 않는 날
        page.keyboard.press("ArrowLeft")
        self.assertEqual(text(), line(0))                                # 끝에서 멈춘다
        page.keyboard.press("End")
        self.assertEqual(text(), line(59))
        page.evaluate("document.activeElement.blur()")
        self.assertFalse(shown())
        # 마우스: 가운데 봉 위에 올리면 그 날 값, 벗어나면 마지막 날로
        plot.scroll_into_view_if_needed()
        box = plot.bounding_box()
        page.mouse.move(box["x"] + 4 + (box["width"] - 54) * 30.5 / 60, box["y"] + box["height"] / 2)
        self.assertEqual(text(), line(30))
        self.assertEqual(read.get_attribute("aria-live"), "off")
        self.assertTrue(shown())
        self.assertEqual(card.locator(".cp-legend li").first.inner_text(), "넥라인 1,120")
        self.assertAlmostEqual(plot.bounding_box()["y"], box["y"], delta=0.5)   # 읽기 줄이 바뀌어도 차트가 밀리지 않는다
        page.mouse.move(2, 2)
        self.assertEqual(text(), line(59))
        self.assertFalse(shown())
        # 언어를 바꾸면 차트 글자도 바뀐다
        page.locator("#languageBtn").click()
        page.locator(".cp-legend li", has_text="Neckline").first.wait_for()
        self.assertIn("Close 1,", " ".join(page.locator("#cpMatches article").first.locator(".cp-read").inner_text().split()))
        self.assertIn("Double bottom", page.locator("#cpTitle").inner_text())

    def test_patterns_page_in_chinese(self):
        self.patterns = PATTERNS
        page = self.page
        page.goto(SITE + "patterns.html?lang=zh#double_bottom")
        card = page.locator("#cpMatches article").first
        card.wait_for()
        page.get_by_role("heading", name="图表形态", level=1).wait_for()
        # 중국어는 화면을 그린 뒤에 글을 옮긴다: 카드의 글이 옮겨질 때까지 기다렸다가 읽는다
        card.locator(".cp-legend li", has_text="颈线").wait_for()
        card.locator(".cp-read", has_text="收盘").wait_for()
        card.locator(".cp-score", has_text="形态契合度").wait_for()
        page.locator("#cpTitle", has_text="只股票").wait_for()
        self.assertEqual(page.evaluate("document.documentElement.lang"), "zh-Hans")
        picker = page.get_by_role("navigation", name="选择图表形态")
        self.assertEqual(picker.locator("a[aria-current]").get_attribute("aria-label"), "双底: 12 只股票")
        self.assertEqual([g.get_attribute("aria-label") for g in picker.get_by_role("group").all()], ["趋势线", "波峰与波谷", "两线之间", "其他形态"])
        self.assertNotRegex(picker.inner_text(), r"[A-Za-z가-힣]")        # 모양 이름은 모두 옮겼다
        self.assertRegex(page.locator("#cpStatus").inner_text(), r"^截至 Dec 30(, 2026)? 收盘 · 已扫描 315 只股票 · 更新于 2026-12-30 16:43 KST$")
        self.assertIn("12 只股票中形态契合度最高的 8 只", page.locator("#cpTitle").inner_text())
        self.assertEqual(page.locator("#cpPlain").inner_text(), "在相近的价位两次形成低点，形似字母 W。")
        self.assertIn("形态契合度", card.locator(".cp-score").inner_text())
        self.assertEqual(card.locator(".cp-legend li").all_inner_texts(), ["颈线 1,120", "形态骨架"])
        self.assertRegex(" ".join(card.locator(".cp-read").inner_text().split()), r"开盘 [\d,]+ 最高 [\d,]+ 最低 [\d,]+ 收盘 [\d,]+$")
        self.assertEqual(page.locator(".cp-method summary").inner_text(), "扫描方式")
        self.assertEqual(page.locator("#cpGuide summary").inner_text(), "识别标准与评分方法")
        self.assertEqual(page.locator("#cpGuideBody p").first.get_attribute("lang"), "en")   # 긴 기준 글은 영어판

    def test_patterns_page_turns_chinese_when_the_word_table_arrives_late(self):
        """중국어 번역표(i18n-zh.js)가 종목 자료보다 늦게 오면: 먼저 영어로 그렸다가, 표가 오면 설명과 카드까지 중국어로 다시 그린다."""
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        self.hold_files = {"i18n-zh.js"}
        page = self.page
        page.goto(SITE + "patterns.html?lang=zh#us/double_bottom", wait_until="domcontentloaded")   # 붙잡힌 번역표를 기다리지 않는다
        cards = page.locator("#cpMatches article")
        cards.nth(2).wait_for()
        for _ in range(150):
            if self.held_files:
                break
            page.wait_for_timeout(20)
        self.assertEqual(len(self.held_files), 1)
        # 번역표가 오기 전: 영어로 보인다(빈 화면이 아니다)
        self.assertEqual([c.locator(".cp-id small").inner_text() for c in cards.all()], ["AAPL · NASDAQ", "BRK.B · NYSE", "IMO · AMEX"])
        self.assertIn("Double bottom", page.locator("#cpTitle").inner_text())
        self.assertEqual(cards.first.locator(".cp-legend li").all_inner_texts(), ["Neckline $112.25", "Skeleton"])
        self.held_files[0]()                                             # 번역표 도착
        page.get_by_role("navigation", name="选择市场").wait_for()
        cards.nth(2).locator(".cp-id small", has_text="美交所").wait_for()
        self.assertEqual([c.locator(".cp-id small").inner_text() for c in cards.all()], ["AAPL · 纳斯达克", "BRK.B · 纽交所", "IMO · 美交所"])
        self.assertEqual(cards.first.locator(".cp-legend li").all_inner_texts(), ["颈线 $112.25", "形态骨架"])
        self.assertIn("形态契合度", cards.first.locator(".cp-score").inner_text())
        self.assertRegex(" ".join(cards.first.locator(".cp-read").inner_text().split()), r"开盘 \$[\d.,]+ 最高 \$[\d.,]+ 最低 \$[\d.,]+ 收盘 \$[\d.,]+$")
        self.assertIn("双底", page.locator("#cpTitle").inner_text())
        self.assertIn("3 只股票", page.locator("#cpTitle").inner_text())
        self.assertEqual(page.locator("#cpPlain").inner_text(), "在相近的价位两次形成低点，形似字母 W。")
        self.assertEqual(page.get_by_role("navigation", name="选择图表形态").locator("a[aria-current]").get_attribute("aria-label"), "双底: 3 只股票")
        self.assertEqual(self.pattern_requests, ["us/double_bottom"])   # 다시 그릴 뿐, 서버에 다시 묻지 않는다

    def test_patterns_page_follows_a_scan_in_progress(self):
        waiting = {**PATTERNS, "status": "loading", "refreshing": True, "progress": {"done": 120, "total": 330}, "at": None,
                   "day": None, "scanned": 0, "counts": {key: 0 for key in PATTERN_KEYS}, "matches": {}}
        self.patterns = waiting
        page = self.page
        page.clock.install()
        page.goto(SITE + "patterns.html?lang=en")
        page.get_by_text("Running the first scan. This takes a few minutes. 120/330", exact=True).wait_for()
        self.assertFalse(page.locator("#cpPicker").is_visible())
        self.assertFalse(page.locator("#cpAbout").is_visible())
        self.assertFalse(page.get_by_role("button", name="Retry").is_visible())
        self.patterns = {**PATTERNS, "status": "partial", "errors": ["partial"], "refreshing": True, "progress": {"done": 10, "total": 330}}
        page.clock.run_for(5000)                                         # 훑는 동안 5초마다 따라간다
        cards = page.locator("#cpMatches article")
        cards.first.wait_for()
        self.assertTrue(page.locator("#cpPicker").is_visible())
        self.assertIn("Some stocks unavailable · Rescanning 10/330", page.locator("#cpStatus").inner_text())
        asked = len(self.pattern_requests)
        self.patterns = PATTERNS
        page.clock.run_for(5000)
        page.locator("#cpStatus").filter(has_not_text="Rescanning").wait_for()
        self.assertEqual(self.pattern_requests[asked:], ["kr"])          # 종목을 이미 받았으면 요약만 묻는다
        self.assertNotIn("Some stocks unavailable", page.locator("#cpStatus").inner_text())

    def test_open_patterns_page_picks_up_the_next_scan(self):
        self.patterns = PATTERNS
        page = self.page
        page.clock.install()
        page.goto(SITE + "patterns.html?lang=en")
        cards = page.locator("#cpMatches article")
        cards.nth(1).wait_for()
        # 다음 날 결과가 나오면 띄워 둔 화면도 새 종목으로 바뀐다
        asked = len(self.pattern_requests)
        self.patterns = {**PATTERNS, "at": "2026-12-31T16:43:00+09:00", "day": "2026-12-31", "counts": {**PATTERNS["counts"], "double_bottom": 1},
                         "matches": {"double_bottom": PATTERNS["matches"]["double_bottom"][1:]}}
        page.clock.run_for(10 * 60 * 1000)
        page.locator("#cpStatus", has_text="Updated 2026-12-31 16:43 KST").wait_for()
        cards.first.get_by_role("link", name="에코프로비엠").wait_for()
        self.assertEqual(self.pattern_requests[asked:], ["kr", "kr/double_bottom"])
        self.assertEqual(cards.count(), 1)
        self.assertIn("1 stock", page.locator("#cpTitle").inner_text())
        # 낡은 결과(새 일봉을 못 받음)도 그렇다고 적는다
        self.patterns = {**self.patterns, "status": "stale", "errors": ["refresh_failed"]}
        page.clock.run_for(10 * 60 * 1000)
        page.locator("#cpStatus", has_text="Showing the previous scan: new daily bars are not in yet").wait_for()

    def test_patterns_page_offers_retry_when_the_server_is_unreachable(self):
        page = self.page                                                 # self.patterns 가 없다: 서버가 404
        page.clock.install()
        page.goto(SITE + "patterns.html?lang=en")
        page.get_by_text("Could not load chart patterns.", exact=True).wait_for()
        retry = page.get_by_role("button", name="Retry")
        self.assertTrue(retry.is_visible())
        self.assertFalse(page.locator("#cpPicker").is_visible())
        self.patterns = PATTERNS
        retry.click()
        cards = page.locator("#cpMatches article")
        cards.first.wait_for()
        self.assertFalse(retry.is_visible())
        # 다른 모양을 고르는 순간 서버가 끊기면: 그 칸에 알리고 다시 시도 단추를 보인다
        self.offline = True
        page.locator('#cpPicker a[href="#flag"]').click()
        page.get_by_text("Could not load the stocks.", exact=True).wait_for()
        self.assertTrue(retry.is_visible())
        self.assertEqual(cards.count(), 0)
        self.offline = False
        retry.click()
        cards.first.wait_for()
        self.assertIn("SK hynix", cards.first.inner_text())
        self.assertFalse(retry.is_visible())
        # 아직 한 번도 못 훑었고 지금도 못 하는 서버
        self.patterns = {**PATTERNS, "status": "unavailable", "errors": ["detector_missing"], "at": None, "day": None, "scanned": 0,
                         "counts": {key: 0 for key in PATTERN_KEYS}, "matches": {}}
        page.goto(SITE + "patterns.html?lang=en")
        page.get_by_text("The scan could not run just now. It will try again shortly.", exact=True).wait_for()
        self.assertFalse(page.locator("#cpPicker").is_visible())

    def test_patterns_page_switches_between_korea_and_the_us(self):
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        page.emulate_media(reduced_motion="reduce")
        page.set_viewport_size({"width": 700, "height": 740})   # 카드가 전부 보이는 폭
        page.goto(SITE + "patterns.html?lang=en")
        cards = page.locator("#cpMatches article")
        cards.nth(1).wait_for()
        switch = page.get_by_role("navigation", name="Choose a market")
        self.assertEqual([(a.inner_text(), a.get_attribute("href"), a.get_attribute("aria-current")) for a in switch.get_by_role("link").all()],
                         [("Korea", "#double_bottom", "true"), ("US", "#us/double_bottom", None)])
        cards.first.locator(".cp-plot svg polyline").nth(1).wait_for(state="attached")
        korean_axis = cards.first.locator(".cp-plot svg text.cp-axis").all_text_contents()
        self.assertGreaterEqual(len(korean_axis), 4)
        self.assertFalse([text for text in korean_axis if "$" in text], korean_axis)
        # 미국으로: 고른 모양(쌍바닥)은 그대로 두고, 그 시장의 요약과 종목을 한 번에 받는다
        switch.get_by_role("link", name="US").click()
        cards.nth(2).wait_for()
        self.assertTrue(page.url.endswith("#us/double_bottom"), page.url)
        self.assertEqual(self.pattern_requests, ["kr", "kr/double_bottom", "us/double_bottom"])
        self.assertEqual([(a.inner_text(), a.get_attribute("href"), a.get_attribute("aria-current")) for a in switch.get_by_role("link").all()],
                         [("Korea", "#double_bottom", None), ("US", "#us/double_bottom", "true")])
        self.assertRegex(page.locator("#cpStatus").inner_text(),
                         r"^As of the Dec 30(, 2026)? close · 299 stocks scanned · Updated 2026-12-31 07:03 KST$")
        picker = page.get_by_role("navigation", name="Choose a chart pattern")
        current = picker.locator("a[aria-current]")
        self.assertEqual((current.get_attribute("href"), current.get_attribute("aria-label")), ("#us/double_bottom", "Double bottom: 3 stocks"))
        self.assertEqual(picker.get_by_role("link", name="Flag / pennant: 0 stocks").get_attribute("href"), "#us/flag")   # 한국에는 1종목이 있던 모양
        self.assertIn("3 stocks", page.locator("#cpTitle").inner_text())
        # 미국 종목 카드: 영어 이름, 기호·거래소, 네이버 종목 화면(새 창), 달러 값
        first = cards.first
        name = first.get_by_role("heading", level=3).get_by_role("link")
        self.assertEqual((name.inner_text(), name.get_attribute("href"), name.get_attribute("target"), name.get_attribute("rel")),
                         ("Apple", "https://m.stock.naver.com/worldstock/stock/AAPL.O", "_blank", "noopener noreferrer"))
        self.assertIn("AAPL · NASDAQ", first.inner_text())
        second = cards.nth(1).get_by_role("heading", level=3).get_by_role("link")
        self.assertEqual((second.inner_text(), second.get_attribute("href")), ("Berkshire Hathaway", "https://m.stock.naver.com/worldstock/stock/BRKb"))
        self.assertIn("BRK.B · NYSE", cards.nth(1).inner_text())
        self.assertEqual(cards.nth(2).get_by_role("heading", level=3).get_by_role("link").inner_text(), "임페리얼 오일")   # 영어 이름을 못 받은 종목
        self.assertIn("IMO · AMEX", cards.nth(2).inner_text())
        match = PATTERNS_US["matches"]["double_bottom"][0]
        line = lambda i: " ".join([f"Open ${match['o'][i]:,.2f}", f"High ${match['h'][i]:,.2f}", f"Low ${match['l'][i]:,.2f}", f"Close ${match['c'][i]:,.2f}"])
        read = first.locator(".cp-read")
        text = lambda: " ".join(read.inner_text().split())
        self.assertEqual(text(), "Nov 4, 2026 " + line(59))
        self.assertEqual(first.locator(".cp-legend li").all_inner_texts(), ["Neckline $112.25", "Skeleton"])
        plot = first.locator(".cp-plot")
        plot.locator("svg polyline").nth(1).wait_for(state="attached")
        axis = plot.locator("svg text.cp-axis").all_text_contents()
        prices = [label for label in axis if "$" in label]
        self.assertGreaterEqual(len(prices), 2, axis)
        self.assertTrue(all(re.fullmatch(r"\$\d[\d,]*(\.\d\d?)?", label) for label in prices), prices)
        self.assertLessEqual(plot.locator("svg").bounding_box()["width"], plot.bounding_box()["width"] + 0.5)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 700)
        # 좁은 화면(휴대폰에서 그 종목만 자세히 볼 때)의 읽기 줄은 여러 줄이다. 값이 한 자리 더 긴 날(줄 수가 늘어나는 날)을 읽어도 차트가 밀리지 않는다
        page.set_viewport_size({"width": 320, "height": 740})
        page.goto(SITE + "patterns.html?lang=en#us/double_bottom/AAPL")
        page.locator("a.cp-back").wait_for()
        self.assertEqual(cards.count(), 1)
        plot.locator("svg polyline").nth(1).wait_for(state="attached")
        self.assertEqual(text(), "Nov 4, 2026 " + line(59))
        self.assertLessEqual(plot.locator("svg").bounding_box()["width"], plot.bounding_box()["width"] + 0.5)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        self.assertGreater(read.bounding_box()["height"], 30)            # 두 줄 이상
        plot.scroll_into_view_if_needed()
        top, height = plot.bounding_box()["y"], read.bounding_box()["height"]
        plot.focus()
        for key, want in (("Home", "Sep 1, 2026 " + line(0)), ("ArrowRight", "Sep 2, 2026 " + line(1)),
                          ("End", "Nov 4, 2026 " + line(59)), ("ArrowLeft", "Nov 3, 2026 " + line(58))):
            page.keyboard.press(key)
            self.assertEqual(text(), want, key)
            self.assertAlmostEqual(plot.bounding_box()["y"], top, delta=0.5, msg=key)
            self.assertAlmostEqual(read.bounding_box()["height"], height, delta=0.5, msg=key)
        self.assertIn("Open $1,", "Sep 2, 2026 " + line(1))                # 그 날은 천 달러대
        page.keyboard.press("Home")
        self.assertEqual(first.locator(".cp-legend li").first.inner_text(), "Neckline –")
        page.evaluate("document.activeElement.blur()")
        page.set_viewport_size({"width": 700, "height": 740})
        page.goto(SITE + "patterns.html?lang=en#us/double_bottom")
        cards.nth(2).wait_for()
        self.assertEqual(self.pattern_requests, ["kr", "kr/double_bottom", "us/double_bottom"])   # 폭을 바꾸고 종목을 드나들어도 다시 묻지 않는다

        # 미국 안에서 다른 모양
        picker.get_by_role("link", name="Wedge: 1 stock").click()
        cards.first.get_by_role("link", name="Taiwan Semiconductor").wait_for()
        self.assertTrue(page.url.endswith("#us/wedge"), page.url)
        self.assertEqual(self.pattern_requests[3:], ["us/wedge"])
        self.assertIn("TSM · NYSE", cards.first.inner_text())
        self.assertEqual(cards.count(), 1)
        # 한국으로 돌아가도 고른 모양은 그대로다(한국에는 쐐기형 종목이 없다)
        self.assertEqual(switch.get_by_role("link", name="Korea").get_attribute("href"), "#wedge")
        switch.get_by_role("link", name="Korea").click()
        page.get_by_text("No stock matches this pattern as of the Dec 30", exact=False).wait_for()
        self.assertTrue(page.url.endswith("#wedge"), page.url)
        self.assertEqual(self.pattern_requests[4:], ["kr/wedge"])
        self.assertEqual(switch.locator("a[aria-current]").inner_text(), "Korea")
        self.assertEqual(picker.locator("a[aria-current]").get_attribute("href"), "#wedge")
        self.assertRegex(page.locator("#cpStatus").inner_text(), r"315 stocks scanned")
        self.assertEqual(cards.count(), 0)
        # 이미 받은 한국 쌍바닥: 다시 받지 않고 바로 그린다
        picker.get_by_role("link", name="Double bottom: 12 stocks").click()
        cards.first.get_by_role("link", name="Samsung Electronics").wait_for()
        self.assertEqual(self.pattern_requests[5:], [])
        self.assertEqual(cards.first.get_by_role("link", name="Samsung Electronics").get_attribute("href"), "stock.html?code=005930")
        self.assertIsNone(cards.first.get_by_role("link", name="Samsung Electronics").get_attribute("target"))
        # 뒤로 가기: 한국 쐐기형 → 미국 쐐기형. 시장이 바뀌면 그 시장의 요약을 다시 묻는다(종목은 갖고 있다)
        page.go_back()
        page.get_by_text("No stock matches this pattern as of the Dec 30", exact=False).wait_for()
        page.go_back()
        cards.first.get_by_role("link", name="Taiwan Semiconductor").wait_for()
        self.assertEqual(switch.locator("a[aria-current]").inner_text(), "US")
        self.assertEqual(self.pattern_requests[5:], ["us"])
        self.assertEqual(" ".join(cards.first.locator(".cp-legend li").first.inner_text().split()), "Neckline $112.25")

    def test_patterns_page_opens_a_us_link_in_korean_and_chinese(self):
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        page.goto(SITE + "patterns.html?lang=ko#us/wedge")
        card = page.locator("#cpMatches article").first
        card.wait_for()
        self.assertEqual(self.pattern_requests, ["us/wedge"])           # 주소에 시장과 모양이 있으면 한 번에 받는다(한국 것은 묻지 않는다)
        switch = page.get_by_role("navigation", name="시장 고르기")
        self.assertEqual([(a.inner_text(), a.get_attribute("href"), a.get_attribute("aria-current")) for a in switch.get_by_role("link").all()],
                         [("한국", "#wedge", None), ("미국", "#us/wedge", "true")])
        name = card.get_by_role("heading", level=3).get_by_role("link")
        self.assertEqual((name.inner_text(), name.get_attribute("href")), ("TSMC", "https://m.stock.naver.com/worldstock/stock/TSM"))
        self.assertIn("TSM · 뉴욕", card.inner_text())
        match = PATTERNS_US["matches"]["wedge"][0]
        self.assertEqual(" ".join(card.locator(".cp-read").inner_text().split()),
                         f"2026-11-04 시가 ${match['o'][-1]:,.2f} 고가 ${match['h'][-1]:,.2f} 저가 ${match['l'][-1]:,.2f} 종가 ${match['c'][-1]:,.2f}")
        self.assertEqual(card.locator(".cp-legend li").all_inner_texts(), ["넥라인 $112.25", "골격"])
        self.assertEqual(page.get_by_role("navigation", name="차트 모양 고르기").locator("a[aria-current]").get_attribute("aria-label"), "쐐기형: 1종목")
        self.assertRegex(page.locator("#cpStatus").inner_text(), r"^(12/30|2026-12-30) 종가 기준 · 299종목 확인 · 2026-12-31 07:03 KST 정리$")
        self.assertIn("한국·미국 종목", page.locator(".ws-hero").inner_text())
        page.locator(".cp-method summary").click()
        method = page.locator(".cp-method").inner_text()
        for words in ("시가총액이 큰 300곳", "ADR 포함", "뉴욕 시간 17:00 이후", "S&P 500(미국)", "코스피(한국)"):
            self.assertIn(words, method)
        # 나스닥·아멕스 이름
        page.goto(SITE + "patterns.html?lang=ko#us/double_bottom")
        cards = page.locator("#cpMatches article")
        cards.nth(2).wait_for()
        self.assertEqual([c.locator(".cp-id small").inner_text() for c in cards.all()], ["AAPL · 나스닥", "BRK.B · 뉴욕", "IMO · 아멕스"])
        self.assertEqual(cards.first.get_by_role("heading", level=3).get_by_role("link").inner_text(), "애플")
        # 중국어
        page.goto(SITE + "patterns.html?lang=zh#us/double_bottom")
        cards.nth(2).wait_for()
        # 중국어는 화면을 그린 뒤에 글을 옮긴다: 옮겨질 때까지 기다렸다가 읽는다
        cards.nth(2).locator(".cp-id small", has_text="美交所").wait_for()
        cards.first.locator(".cp-legend li", has_text="颈线").wait_for()
        cards.first.locator(".cp-read", has_text="收盘").wait_for()
        switch = page.get_by_role("navigation", name="选择市场")
        self.assertEqual([(a.inner_text(), a.get_attribute("aria-current")) for a in switch.get_by_role("link").all()], [("韩国", None), ("美国", "true")])
        self.assertEqual([c.locator(".cp-id small").inner_text() for c in cards.all()], ["AAPL · 纳斯达克", "BRK.B · 纽交所", "IMO · 美交所"])
        self.assertRegex(" ".join(cards.first.locator(".cp-read").inner_text().split()),
                         r"开盘 \$[\d.]+ 最高 \$[\d.]+ 最低 \$[\d.]+ 收盘 \$[\d.]+$")
        self.assertEqual(cards.first.locator(".cp-legend li").all_inner_texts(), ["颈线 $112.25", "形态骨架"])
        page.locator(".cp-method summary").click()
        page.locator(".cp-method", has_text="纽约时间 17:00").wait_for()
        self.assertNotRegex(page.locator(".cp-method").inner_text(), r"[가-힣]")
        # 모르는 시장·모양이 주소에 오면 한국의 첫 모양으로
        del self.pattern_requests[:]
        page.goto(SITE + "patterns.html?lang=en#constructor/__proto__")
        cards.nth(1).wait_for()
        self.assertEqual(self.pattern_requests, ["kr", "kr/double_bottom"])
        self.assertEqual(page.get_by_role("navigation", name="Choose a market").locator("a[aria-current]").inner_text(), "Korea")

    def test_patterns_page_keeps_the_market_switch_while_one_market_is_not_ready(self):
        waiting = {**PATTERNS_US, "status": "loading", "at": None, "day": None, "scanned": 0, "universe": 0,
                   "counts": {key: 0 for key in PATTERN_KEYS}, "matches": {}}
        self.patterns, self.patterns_us = PATTERNS, waiting
        page = self.page
        page.clock.install()
        page.goto(SITE + "patterns.html?lang=en#us")
        # 한국을 먼저 훑느라 미국은 아직 시작 전(진행 숫자가 없다): 기다린다고만 알린다
        page.get_by_text("Running the first scan. This takes a few minutes.", exact=True).wait_for()
        switch = page.get_by_role("navigation", name="Choose a market")
        self.assertTrue(switch.is_visible())
        self.assertEqual(switch.locator("a[aria-current]").inner_text(), "US")
        self.assertFalse(page.locator("#cpPicker").is_visible())
        self.assertEqual(self.pattern_requests, ["us"])
        # 그동안 한국은 볼 수 있다
        switch.get_by_role("link", name="Korea").click()
        cards = page.locator("#cpMatches article")
        cards.first.get_by_role("link", name="Samsung Electronics").wait_for()
        self.assertTrue(page.locator("#cpPicker").is_visible())
        self.assertEqual(self.pattern_requests[1:], ["kr", "kr/double_bottom"])
        # 미국으로 돌아오면 다시 기다리고, 5초마다 물어 결과가 나오면 보여 준다
        switch.get_by_role("link", name="US").click()
        page.get_by_text("Running the first scan. This takes a few minutes.", exact=True).wait_for()
        self.assertEqual(cards.count(), 0)
        self.assertFalse(page.locator("#cpPicker").is_visible())
        self.patterns_us = {**waiting, "refreshing": True, "progress": {"done": 45, "total": 300}}
        page.clock.run_for(5000)
        page.get_by_text("Running the first scan. This takes a few minutes. 45/300", exact=True).wait_for()
        self.patterns_us = PATTERNS_US
        page.clock.run_for(5000)
        cards.first.get_by_role("link", name="Apple").wait_for()
        self.assertEqual(cards.count(), 3)
        self.assertTrue(page.url.endswith("#us/double_bottom"), page.url)   # 한국에서 고른 모양이 이어진다
        # 미국 서버 응답이 끊겨도 시장 단추는 남아 한국으로 갈 수 있다
        self.patterns_us = None
        page.goto(SITE + "patterns.html?lang=en#us")
        page.reload()                                                    # 주소의 # 뒤만 바뀌면 새로 열리지 않는다
        page.get_by_text("Could not load chart patterns.", exact=True).wait_for()
        retry = page.get_by_role("button", name="Retry")
        self.assertTrue(retry.is_visible())
        switch.get_by_role("link", name="Korea").click()
        cards.first.get_by_role("link", name="Samsung Electronics").wait_for()
        self.assertFalse(retry.is_visible())

    def test_patterns_page_ignores_a_late_answer_for_the_market_it_left(self):
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        page.goto(SITE + "patterns.html?lang=en#flag")
        cards = page.locator("#cpMatches article")
        cards.first.get_by_role("link", name="SK hynix").wait_for()
        switch = page.get_by_role("navigation", name="Choose a market")
        picker = page.get_by_role("navigation", name="Choose a chart pattern")

        def held(count):                                                 # 붙잡힌 답이 count 개가 될 때까지 기다린다
            for _ in range(150):
                if len(self.pattern_held) >= count:
                    break
                page.wait_for_timeout(20)
            page.wait_for_timeout(100)
            self.assertEqual(len(self.pattern_held), count, self.pattern_requests)

        self.pattern_hold = {"kr", "us"}
        picker.get_by_role("link", name="Double bottom: 12 stocks").click()   # 한국 쌍바닥을 물었는데 답이 늦는다
        held(1)
        switch.get_by_role("link", name="US").click()                    # 그 사이 미국으로 간다(미국 답도 아직)
        held(2)
        self.assertEqual(self.pattern_requests[-2:], ["kr/double_bottom", "us/double_bottom"])
        self.assertEqual(page.locator("#cpStatus").inner_text(), "Loading…")
        self.pattern_held[0]()                                           # 늦은 한국 답이 먼저 온다
        held(2)                                                          # 그 답 때문에 미국을 다시 묻지 않는다
        # 화면은 미국을 기다리는 그대로다: 오류도, 한국 종목도 보이지 않는다
        self.assertEqual(page.locator("#cpStatus").inner_text(), "Loading…")
        self.assertFalse(page.get_by_role("button", name="Retry").is_visible())
        self.assertEqual(cards.count(), 0)
        self.assertEqual(switch.locator("a[aria-current]").inner_text(), "US")
        self.pattern_held[1]()                                           # 미국 답
        cards.first.get_by_role("link", name="Apple").wait_for()
        self.assertRegex(page.locator("#cpStatus").inner_text(), r"299 stocks scanned")
        self.assertEqual(cards.count(), 3)
        # 늦게 온 한국 답은 버리지 않고 한국 자리에 넣어 두었다: 한국으로 가면 요약만 묻고 바로 그린다
        self.pattern_hold = set()
        asked = len(self.pattern_requests)
        switch.get_by_role("link", name="Korea").click()
        cards.first.get_by_role("link", name="Samsung Electronics").wait_for()
        self.assertEqual(cards.count(), 2)
        page.locator("#cpStatus", has_text="315 stocks scanned").wait_for()
        self.assertEqual(self.pattern_requests[asked:], ["kr"])

    def test_patterns_page_shows_same_sized_tiles_on_a_phone(self):
        """휴대폰: 종목마다 이름과 약식 차트만 든 같은 크기의 칸. 봉 차트·점수·읽기 줄은 칸을 눌러야 나온다."""
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        tiles = page.locator("#cpMatches a.cp-tile")
        for width, height in ((390, 844), (320, 640), (640, 900)):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": height})
                page.goto(SITE + "patterns.html?lang=ko#us/double_bottom")
                page.reload()
                tiles.nth(2).wait_for()
                self.assertEqual(tiles.count(), 3)
                self.assertEqual(page.locator(".cp-card, .cp-plot, .cp-read, .cp-score").count(), 0)
                self.assertEqual(tiles.locator("b").all_inner_texts(), ["애플", "버크셔 해서웨이", "임페리얼 오일"])
                self.assertEqual([t.get_attribute("href") for t in tiles.all()],
                                 ["#us/double_bottom/AAPL", "#us/double_bottom/BRK.B", "#us/double_bottom/IMO"])
                boxes = [t.bounding_box() for t in tiles.all()]
                self.assertEqual(len({(round(b["width"], 1), round(b["height"], 1)) for b in boxes}), 1)     # 칸 크기가 모두 같다
                self.assertGreaterEqual(boxes[0]["width"], 132)
                self.assertEqual(boxes[0]["y"], boxes[1]["y"])                                               # 한 줄에 둘 이상
                self.assertGreater(boxes[1]["x"], boxes[0]["x"] + boxes[0]["width"])
                if width < 450:                                                                              # 휴대폰 폭에서는 두 칸씩
                    self.assertEqual(boxes[2]["x"], boxes[0]["x"])
                    self.assertGreater(boxes[2]["y"], boxes[0]["y"] + boxes[0]["height"])
                self.assertLessEqual(boxes[1]["x"] + boxes[1]["width"], width)
                self.assertTrue(page.evaluate("document.querySelector('.cp-page').scrollWidth <= document.querySelector('.cp-page').clientWidth"))
        # 약식 차트: 종가를 이은 선 하나(봉 60개) + 그 모양의 선(넥라인은 점선 · 골격). 값은 위가 비싸고, 왼쪽이 옛날이다
        page.set_viewport_size({"width": 390, "height": 844})
        chart = tiles.nth(1).locator("svg.cp-mini")
        self.assertEqual((chart.get_attribute("aria-hidden"), chart.get_attribute("viewBox")), ("true", "0 0 120 60"))
        self.assertEqual(tiles.nth(1).locator("svg").count(), 1)
        box, tile = chart.bounding_box(), tiles.nth(1).bounding_box()
        self.assertAlmostEqual(box["width"] / box["height"], 2, delta=0.02)
        self.assertGreater(box["x"], tile["x"])
        self.assertGreaterEqual(box["width"], tile["width"] - 30)                                            # 칸의 너비를 채운다
        self.assertLess(box["y"] + box["height"], tile["y"] + tile["height"])
        points = [tuple(map(float, pt.split(","))) for pt in chart.locator("polyline.cp-mini-price").get_attribute("points").split()]
        self.assertEqual(len(points), 60)
        # 버크셔(가짜 일봉): 저가 98.25 ~ 고가 117.75, 위아래 4%씩 여유 → 97.47 ~ 118.53 을 높이 4~56 에, 봉 0~59 를 너비 4~116 에 편다
        at = lambda i, price: (4 + i / 59 * 112, 4 + (118.53 - price) / 21.06 * 52)
        for i, price in ((0, 100.5), (11, 115.5), (59, 100.5 + 1.25 * ((59 * 7) % 13))):
            self.assertAlmostEqual(points[i][0], at(i, price)[0], delta=0.06)
            self.assertAlmostEqual(points[i][1], at(i, price)[1], delta=0.06)
        self.assertLess(points[11][1], points[0][1])                                                         # 비싼 날이 위
        self.assertEqual([x for x, _ in points], sorted(x for x, _ in points))
        lines = chart.locator("polyline.cp-line")
        self.assertEqual(lines.evaluate_all("els => els.map(e => e.getAttribute('class'))"), ["cp-line cp-a cp-dash", "cp-line cp-n"])
        neck = [tuple(map(float, pt.split(","))) for pt in lines.first.get_attribute("points").split()]
        self.assertEqual(len(neck), 2)
        for got, want in zip(neck, (at(10, 112.25), at(59, 112.25))):
            self.assertAlmostEqual(got[0], want[0], delta=0.06)
            self.assertAlmostEqual(got[1], want[1], delta=0.06)
        self.assertEqual(len(lines.nth(1).get_attribute("points").split()), 3)
        # 선 굵기는 칸 크기와 상관없이 그대로(늘어나도 굵어지지 않는다)
        self.assertEqual(chart.locator("polyline").evaluate_all("els => [...new Set(els.map(e => getComputedStyle(e).vectorEffect))]"), ["non-scaling-stroke"])
        # 긴 영어 이름은 한 줄에서 말줄임표로 끊되(칸 높이가 같게), 읽어 주는 이름은 온전하다
        page.set_viewport_size({"width": 320, "height": 640})
        page.goto(SITE + "patterns.html?lang=en#us/double_bottom")
        page.reload()
        long = page.get_by_role("link", name="Berkshire Hathaway", exact=True)
        long.wait_for()
        self.assertTrue(long.locator("b").evaluate("b => b.scrollWidth > b.clientWidth && getComputedStyle(b).textOverflow === 'ellipsis'"))
        self.assertEqual(len({round(t.bounding_box()["height"], 1) for t in tiles.all()}), 1)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        # 태블릿·PC 폭(641px 이상)에서는 작은 칸이 아니라 카드 전부. 폭이 바뀐다고 서버에 다시 묻지는 않는다
        asked = len(self.pattern_requests)
        page.set_viewport_size({"width": 641, "height": 900})
        page.locator("#cpMatches article .cp-plot svg").nth(2).wait_for()
        self.assertEqual((tiles.count(), page.locator("#cpMatches article").count()), (0, 3))
        page.set_viewport_size({"width": 640, "height": 900})
        tiles.nth(2).wait_for()
        self.assertEqual(page.locator("#cpMatches article").count(), 0)
        self.assertEqual(len(self.pattern_requests), asked)
        # 모양을 고르면 그 모양의 설명과 칸이 보이게 화면을 옮긴다(휴대폰에서는 모양 단추가 첫 화면을 다 차지한다)
        page.emulate_media(reduced_motion="reduce")
        page.set_viewport_size({"width": 320, "height": 640})
        self.assertGreater(page.locator("#cpAbout").bounding_box()["y"], 640 * 0.6)
        page.get_by_role("navigation", name="Choose a chart pattern").get_by_role("link", name="Wedge: 1 stock").click()
        page.get_by_role("link", name="Taiwan Semiconductor", exact=True).wait_for()
        self.assertEqual(tiles.count(), 1)
        self.assertLess(page.locator("#cpAbout").bounding_box()["y"], 640 * 0.6)
        self.assertEqual(tiles.first.get_attribute("href"), "#us/wedge/TSM")
        # 깃발형은 약식 차트도 봉 차트처럼 최근 90봉만 그린다(112봉 가운데). 창 밖에서 시작한 깃대는 왼쪽 끝에서 잘라 잇는다
        page.goto(SITE + "patterns.html?lang=ko#flag")
        page.reload()
        page.get_by_role("link", name="SK하이닉스", exact=True).wait_for()
        flag = tiles.first.locator("svg.cp-mini")
        self.assertEqual(len(flag.locator("polyline.cp-mini-price").get_attribute("points").split()), 90)
        self.assertEqual(flag.locator("polyline.cp-line").evaluate_all("els => els.map(e => e.getAttribute('class'))"),
                         ["cp-line cp-a", "cp-line cp-b", "cp-line cp-n"])
        pole = [tuple(map(float, pt.split(","))) for pt in flag.locator("polyline.cp-line").nth(2).get_attribute("points").split()]
        self.assertEqual(len(pole), 2)
        self.assertAlmostEqual(pole[0][0], 4, delta=0.06)
        self.assertAlmostEqual(pole[1][0], 4 + 70 / 89 * 112, delta=0.06)

    def test_patterns_page_opens_one_stock_from_a_phone_tile_and_comes_back(self):
        """휴대폰에서 칸을 누르면 그 종목만 자세히(봉 차트 · 점수 · 선의 값), 뒤로 가면 보던 자리의 목록으로."""
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        page.set_viewport_size({"width": 390, "height": 360})   # 낮은 화면(눕힌 휴대폰처럼): 자세히 보는 쪽도, 차트가 그려지기 전에도 화면보다 길다
        page.emulate_media(reduced_motion="reduce")
        page.goto(SITE + "patterns.html?lang=ko#us/double_bottom")
        tiles, cards = page.locator("#cpMatches a.cp-tile"), page.locator("#cpMatches article")
        tiles.nth(2).wait_for()
        # 칸을 누르는 순간 보던 자리를 적어 둔다(시험 도구가 누르기 직전에 화면을 조금 옮길 수 있어서, 누른 순간의 값을 쓴다)
        page.evaluate("addEventListener('click', () => { window.clickedAt = scrollY; }, true)")
        tiles.nth(1).click()
        cards.locator(".cp-plot svg").wait_for()
        seen = page.evaluate("clickedAt")
        self.assertGreater(seen, 300)
        self.assertEqual(page.url, SITE + "patterns.html?lang=ko#us/double_bottom/BRK.B")
        self.assertEqual((cards.count(), tiles.count()), (1, 0))
        self.assertGreater(page.evaluate("document.documentElement.scrollHeight - innerHeight"), 100)
        self.assertEqual(page.evaluate("scrollY"), 0)                                   # 맨 위에서부터 보인다
        # 그 종목과 돌아가기만 남는다: 소개 · 시장 · 모양 고르기 · 모양 설명은 숨는다
        for hidden in (".ws-hero", "#cpMarket", "#cpStatus", "#cpPicker", "#cpAbout", ".cp-method"):
            self.assertFalse(page.locator(hidden).is_visible(), hidden)
        self.assertTrue(page.locator(".cp-note").is_visible())
        back = page.locator("a.cp-back")
        self.assertEqual(back.text_content(), "←쌍바닥 · 3종목")
        self.assertEqual(back.get_attribute("href"), "#us/double_bottom")
        self.assertTrue(back.evaluate("a => a === document.activeElement"))
        self.assertLess(back.bounding_box()["width"], 250)                               # 글자만큼만 눌린다(줄 전체가 아니라)
        self.assertGreaterEqual(back.bounding_box()["height"], 44)
        card = cards.first
        self.assertEqual(card.get_by_role("heading", level=3).inner_text().split(), ["2", "버크셔", "해서웨이"])   # 목록에서의 순위 그대로
        self.assertEqual(card.get_by_role("link", name="버크셔 해서웨이").get_attribute("href"), "https://m.stock.naver.com/worldstock/stock/BRKb")
        self.assertEqual(card.locator(".cp-id small").inner_text(), "BRK.B · 뉴욕")
        self.assertEqual(card.locator(".cp-score b").inner_text(), "80")
        self.assertEqual(card.locator(".cp-legend li").all_inner_texts(), ["넥라인 $112.25", "골격"])
        self.assertRegex(" ".join(card.locator(".cp-read").inner_text().split()), r"^2026-11-04 시가 \$[\d.]+ 고가 \$[\d.]+ 저가 \$[\d.]+ 종가 \$[\d.]+$")
        self.assertGreater(card.locator(".cp-plot svg path.cp-body").count(), 0)
        self.assertTrue(page.evaluate("document.querySelector('.cp-page').scrollWidth <= document.querySelector('.cp-page').clientWidth"))
        # 뒤로: 목록이 보던 자리 그대로, 초점은 보던 종목의 칸에
        page.go_back()
        tiles.nth(2).wait_for()
        self.assertEqual(page.url, SITE + "patterns.html?lang=ko#us/double_bottom")
        self.assertEqual((cards.count(), page.locator("a.cp-back").count()), (0, 0))
        self.assertTrue(page.locator(".ws-hero").is_visible())
        self.assertTrue(page.locator("#cpPicker").is_visible())
        self.assertEqual(page.evaluate("scrollY"), seen)
        self.assertEqual(page.evaluate("document.activeElement.dataset.code"), "BRK.B")
        # 칸을 눌러 들어왔을 때 '돌아가기'는 뒤로 가기와 같다: 방문 기록에 목록이 또 쌓이지 않는다.
        # 보던 자리는 브라우저가 되돌려 주지 않아도 돌아온다(여기서는 브라우저의 그 기능을 끄고 본다)
        page.evaluate("history.scrollRestoration = 'manual'")
        tiles.nth(2).click()
        cards.locator(".cp-plot svg").wait_for()
        lower = page.evaluate("clickedAt")
        self.assertGreater(lower, 300)
        self.assertEqual(page.evaluate("scrollY"), 0)
        self.assertEqual(card.locator(".cp-id small").inner_text(), "IMO · 아멕스")
        visits = page.evaluate("history.length")
        page.locator("a.cp-back").click()
        tiles.nth(2).wait_for()
        self.assertEqual(page.evaluate("history.length"), visits)
        self.assertEqual(page.url, SITE + "patterns.html?lang=ko#us/double_bottom")
        self.assertEqual(page.evaluate("scrollY"), lower)
        self.assertEqual(page.evaluate("document.activeElement.dataset.code"), "IMO")
        page.go_forward()                                                               # 앞으로 가면 다시 그 종목
        cards.locator(".cp-plot svg").wait_for()
        self.assertEqual(card.locator(".cp-id small").inner_text(), "IMO · 아멕스")
        self.assertEqual(page.evaluate("scrollY"), 0)
        self.assertEqual(self.pattern_requests, ["us/double_bottom"])                   # 들어가고 나올 때 서버에 다시 묻지 않는다

    def test_patterns_stock_links_open_directly_and_never_break_the_page(self):
        """종목까지 적힌 주소: 휴대폰은 그 종목을 바로 자세히, PC는 카드 전부. 없는 종목이나 깨진 주소는 목록으로."""
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_viewport_size({"width": 390, "height": 844})
        page.emulate_media(reduced_motion="reduce")
        tiles, cards = page.locator("#cpMatches a.cp-tile"), page.locator("#cpMatches article")
        # 한국 종목의 주소는 모양/코드
        page.goto(SITE + "patterns.html?lang=en#double_bottom/247540")
        cards.locator(".cp-plot svg").wait_for()
        self.assertEqual(cards.count(), 1)
        self.assertEqual(cards.first.locator(".cp-id small").inner_text(), "247540 · KOSDAQ")
        self.assertEqual(cards.first.get_by_role("heading", level=3).get_by_role("link").get_attribute("href"), "stock.html?code=247540")
        back = page.locator("a.cp-back")
        self.assertEqual((back.text_content(), back.get_attribute("href")), ("←Double bottom · 2 stocks", "#double_bottom"))
        self.assertFalse(page.locator("#cpPicker").is_visible())
        # 바로 들어온 주소에서는 '돌아가기'가 목록 주소로 간다(그 앞 방문 기록은 다른 곳이므로). 목록은 모양 설명부터 보인다
        visits = page.evaluate("history.length")
        back.click()
        tiles.nth(1).wait_for()
        self.assertEqual((page.url, page.evaluate("history.length")), (SITE + "patterns.html?lang=en#double_bottom", visits + 1))
        self.assertEqual(tiles.locator("b").all_inner_texts(), ["Samsung Electronics", "에코프로비엠"])
        self.assertEqual(page.evaluate("document.activeElement.dataset.code"), "247540")
        # 모양 설명이 화면 맨 위(윗줄 바로 아래)에 오게 옮긴다. 쪽이 짧아 거기까지 못 가면 맨 아래까지
        top = page.locator("#cpAbout").bounding_box()["y"]
        self.assertTrue(70 <= top <= 80 or (top > 80 and page.evaluate("scrollY + innerHeight >= document.documentElement.scrollHeight - 1")), top)
        self.assertGreater(page.evaluate("scrollY"), 0)
        self.assertEqual(tiles.nth(1).get_attribute("href"), "#double_bottom/247540")
        # 없는 종목 · 깨진 주소(% 하나, 덜 적힌 %글자): 오류 없이 목록
        for tail, count in (("#us/double_bottom/NOPE", 3), ("#us/double_bottom/%", 3), ("#us/%E0%A4%A", 3), ("#%", 2), ("#double_bottom/", 2)):
            with self.subTest(tail=tail):
                page.goto(SITE + "patterns.html?lang=en" + tail)
                page.reload()
                tiles.nth(count - 1).wait_for()
                self.assertEqual((tiles.count(), cards.count()), (count, 0))
                self.assertTrue(page.locator("#cpPicker").is_visible())
                self.assertEqual(page.get_by_role("navigation", name="Choose a market").locator("a[aria-current]").inner_text(), "US" if "us" in tail else "Korea")
        self.assertEqual(errors, [])
        # PC: 종목이 붙은 주소여도 그 모양의 카드 전부. 폭을 줄이면 그 종목만, 다시 넓히면 전부
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(SITE + "patterns.html?lang=en#us/double_bottom/BRK.B")
        page.reload()
        cards.nth(2).locator(".cp-plot svg").wait_for()
        self.assertEqual((cards.count(), tiles.count(), page.locator("a.cp-back").count()), (3, 0, 0))
        self.assertTrue(page.get_by_role("heading", name="Chart patterns", level=1).is_visible())
        self.assertEqual(page.get_by_role("navigation", name="Choose a chart pattern").locator("a[aria-current]").get_attribute("aria-label"), "Double bottom: 3 stocks")
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("a.cp-back").wait_for()
        self.assertEqual(cards.count(), 1)
        self.assertEqual(cards.first.get_by_role("heading", level=3).get_by_role("link").inner_text(), "Berkshire Hathaway")
        self.assertFalse(page.get_by_role("heading", name="Chart patterns", level=1).is_visible())
        page.set_viewport_size({"width": 1280, "height": 900})
        cards.nth(2).locator(".cp-plot svg").wait_for()
        self.assertEqual(cards.count(), 3)
        self.assertTrue(page.get_by_role("heading", name="Chart patterns", level=1).is_visible())
        # 자세히 보다가 아직 처음 훑는 중인 시장으로 가면: 숨겼던 소개와 상태 글이 다시 보인다
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("a.cp-back").wait_for()
        self.patterns = {**PATTERNS, "status": "loading", "at": None, "day": None, "scanned": 0, "universe": 0,
                         "counts": {key: 0 for key in PATTERN_KEYS}, "matches": {}}
        page.goto(SITE + "patterns.html?lang=en#double_bottom/005930")
        page.locator("#cpStatus", has_text="Running the first scan").wait_for()
        self.assertTrue(page.get_by_role("heading", name="Chart patterns", level=1).is_visible())
        self.assertEqual((cards.count(), tiles.count(), page.locator("a.cp-back").count()), (0, 0, 0))
        self.patterns = PATTERNS
        # 중국어: 돌아가기 글도 옮겨진다
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "patterns.html?lang=zh#us/double_bottom/AAPL")
        page.reload()
        page.locator("a.cp-back", has_text="双底 · 3 只股票").wait_for()
        cards.first.locator(".cp-score", has_text="形态契合度").wait_for()
        self.assertEqual(page.locator('.ws-links a[aria-current="page"]').inner_text(), "图表")
        self.assertEqual(errors, [])

    def test_top_menu_has_a_charts_tab_and_the_dashboard_menus_do_not(self):
        """차트 패턴은 대시보드 안 메뉴가 아니라 맨 위 탭 '차트'로 들어간다(휴대폰에서는 아래 막대의 한 칸)."""
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        page.goto(SITE + "?view=terminal&lang=en")
        workspace = page.get_by_role("navigation", name="Workspace", exact=True)
        self.assertEqual(workspace.locator(".ws-links a").all_inner_texts(),
                         ["Dashboard", "Portfolio", "Watchlist", "Discover", "Screener", "Charts", "Politics", "Community"])
        self.assertEqual(page.locator('.ws-links a[aria-current="page"]').inner_text(), "Dashboard")
        # 대시보드 안의 메뉴 세 곳(왼쪽 카테고리 · 태블릿 윗줄 · 휴대폰 칩)에는 없다
        page.get_by_role("navigation", name="Dashboard categories").get_by_role("link", name="ETF sectors").wait_for()
        self.assertEqual(page.locator(".home-nav a[href='patterns.html'], .tb-nav a[href='patterns.html'], #m a[href='patterns.html']").count(), 0)
        tab = workspace.get_by_role("link", name="Charts", exact=True)
        self.assertEqual(tab.get_attribute("href"), "patterns.html")
        tab.click()
        page.wait_for_url(SITE + "patterns.html")
        page.get_by_role("heading", name="Chart patterns", level=1).wait_for()
        current = page.locator('.ws-links a[aria-current="page"]')
        self.assertEqual(current.all_inner_texts(), ["Charts"])               # 대시보드가 아니라 차트 탭이 켜진다
        fits = """links => links.filter(link => link.getClientRects().length).map(link => {
            const cell = link.getBoundingClientRect(), range = document.createRange();
            range.selectNodeContents(link.querySelector("span"));
            const text = range.getBoundingClientRect();
            return [link.textContent, cell.x, cell.right, text.x, text.right, range.getClientRects().length];
        })"""
        for language, names in (("en", ["Dashboard", "Portfolio", "Discover", "Screener", "Charts", "Politics", "Community"]),
                                ("ko", ["대시보드", "포트폴리오", "발견", "스크리너", "차트", "정치", "커뮤니티"])):
            if language == "ko":
                page.set_viewport_size({"width": 1440, "height": 900})
                page.locator("#languageBtn").click()
                self.assertEqual(current.all_inner_texts(), ["차트"])
            # 휴대폰: 아래 막대에 일곱 칸(왓치리스트는 빠진다). 좁아도 이름이 칸 밖으로 나가거나 두 줄이 되지 않고, 이웃 이름과 붙지 않는다
            for width in (430, 390, 360, 320, 310):
                with self.subTest(language=language, width=width):
                    page.set_viewport_size({"width": width, "height": 740})
                    cells = page.locator(".ws-links a").evaluate_all(fits)
                    self.assertEqual([c[0] for c in cells], names)
                    self.assertAlmostEqual(cells[0][1], 0, delta=0.5)
                    self.assertAlmostEqual(cells[-1][2], width, delta=0.5)           # 막대가 화면 폭을 꼭 채우고 넘지 않는다
                    for name, left, right, text_left, text_right, lines in cells:
                        self.assertGreaterEqual(text_left, left - 0.5, name)
                        self.assertLessEqual(text_right, right + 0.5, name)
                        self.assertEqual(lines, 1, name)
                    for (_, _, _, _, a_right, _), (name, _, _, b_left, _, _) in zip(cells, cells[1:]):
                        self.assertGreaterEqual(b_left - a_right, 3.5, name)
                    if language == "ko":                                             # 한국어는 이름이 짧아 칸 너비가 모두 같다
                        self.assertLess(max(c[2] - c[1] for c in cells) - min(c[2] - c[1] for c in cells), 0.6)
                    self.assertTrue(current.locator("svg.ic").is_visible())
        # 아주 좁은 화면(310px 미만)은 글자만큼 줄 자리가 없다: 막대가 화면 밖으로 나가지 않게 똑같이 나눈다
        page.set_viewport_size({"width": 280, "height": 700})
        cells = page.locator(".ws-links a").evaluate_all(fits)
        self.assertAlmostEqual(cells[-1][2], 280, delta=0.5)
        self.assertLess(max(c[2] - c[1] for c in cells) - min(c[2] - c[1] for c in cells), 0.6)

    def test_english_top_bar_keeps_room_for_the_search_box_with_eight_tabs(self):
        """영어 탭 이름은 길다: 탭이 여덟이 되어도 PC 윗줄에서 검색칸이 눌리거나 탭과 겹치지 않는다."""
        self.patterns, self.patterns_us = PATTERNS, PATTERNS_US
        page = self.page
        page.goto(SITE + "patterns.html?lang=en")
        page.get_by_role("heading", name="Chart patterns", level=1).wait_for()
        page.locator("#cpMatches article .cp-plot svg").nth(1).wait_for()
        # 960px(카드 한 줄에 하나, 넓은 차트) → 1099px(한 줄에 둘): 차트를 다시 그리기 전 그 순간에도 쪽이 옆으로 넘치지 않는다
        for width in (960, 1099, 1100, 1199, 1200, 1240, 1279, 1280, 1440):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": 800})
                box = page.evaluate("""() => {
                    const rect = (q) => document.querySelector(q).getBoundingClientRect();
                    const find = document.querySelector(".ws-find"), bar = document.querySelector(".ws-bar");
                    return { tabs: document.querySelectorAll(".ws-links a").length, linksRight: rect(".ws-links").right, utilsLeft: rect(".ws-utils").left,
                             find: find.getBoundingClientRect().width, inside: find.scrollWidth <= find.clientWidth, over: bar.scrollWidth - bar.clientWidth,
                             page: document.documentElement.scrollWidth - innerWidth };
                }""")
                self.assertEqual(box["tabs"], 8)
                self.assertGreaterEqual(box["utilsLeft"] - box["linksRight"], 12)      # 탭과 검색칸 사이가 붙지 않는다
                self.assertGreaterEqual(box["find"], 140)                               # 검색칸이 눌리지 않는다(단추 30 + 입력 110 이상)
                self.assertTrue(box["inside"])                                          # 입력 칸이 테두리 밖으로 나가지 않는다
                self.assertEqual((box["over"], box["page"]), (0, 0))
        # 봉 차트 그림이 칸보다 넓게 남아 있어도(창을 줄인 직후) 칸 안에 머문다
        self.assertEqual(page.evaluate("""() => {
            const svg = document.querySelector(".cp-plot svg");
            svg.setAttribute("width", 2000);
            return [svg.getBoundingClientRect().width <= svg.parentElement.getBoundingClientRect().width + 0.5, document.documentElement.scrollWidth - innerWidth];
        }"""), [True, 0])
        # 자리가 모자란 폭(1100~1479px)에서만 탭 사이를 좁힌다. 지금 탭의 밑줄은 좁힌 글자 너비에 맞춘다
        tab = page.locator('.ws-links a[aria-current="page"]')
        look = "a => [getComputedStyle(a).paddingLeft, getComputedStyle(a, '::after').left, getComputedStyle(a, '::after').right]"
        for width, want in ((1099, ["2px", "4px", "4px"]), (1100, ["4px", "4px", "4px"]), (1479, ["4px", "4px", "4px"]), (1480, ["10.36px", "8px", "8px"])):
            page.set_viewport_size({"width": width, "height": 800})
            self.assertEqual(tab.evaluate(look), want, width)
        # 대시보드: 윗줄 검색창의 안내 글자가 잘리지 않는다. AI 버튼이 윗줄에 있을 때도(1200px 이상), 없을 때도, 10px마다
        for ask in (False, True):
            self.chat_status = {"enabled": True, "configured": True} if ask else None
            page.goto(f"{SITE}?lang=en")
            page.reload()
            search = page.locator("#q")
            search.wait_for(state="visible")
            if ask:
                page.locator(".ask-launch").wait_for()
            for width in (960, 1024, 1099, *range(1100, 1481, 10), 1199, 1279, 1399, 1479, 1536):
                with self.subTest(ask=ask, width=width):
                    page.set_viewport_size({"width": width, "height": 800})
                    if ask:
                        page.wait_for_function("(innerWidth >= 1200) === !!document.querySelector('.ws-utils .ask-launch')")
                    sizes = search.evaluate("""input => {
                        const style = getComputedStyle(input), context = document.createElement("canvas").getContext("2d");
                        context.font = style.font;
                        const bar = document.querySelector(".ws-bar");
                        return { room: input.getBoundingClientRect().width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
                                       - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth),
                                 text: context.measureText(input.placeholder).width, over: bar.scrollWidth - bar.clientWidth,
                                 tabs: document.querySelectorAll(".ws-links a").length,
                                 gap: document.querySelector(".ws-utils").getBoundingClientRect().left - document.querySelector(".ws-links").getBoundingClientRect().right };
                    }""")
                    self.assertEqual(sizes["tabs"], 8)
                    self.assertGreaterEqual(sizes["room"], sizes["text"])
                    self.assertGreaterEqual(sizes["gap"], 12)
                    self.assertEqual(sizes["over"], 0)

    def test_politics_page_groups_issues_by_type_and_sector(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        page.goto(SITE + "politics.html?lang=en")
        page.get_by_role("heading", name="Politics & policy", level=1).wait_for()
        issues = page.locator("#polIssues article")
        issues.first.wait_for()
        workspace = page.get_by_role("navigation", name="Workspace", exact=True)
        self.assertEqual(workspace.locator(".ws-links a:visible").count(), 7)
        self.assertEqual(page.locator(".ws-links a[aria-current]").inner_text(), "Politics")
        self.assertIn("AI digest · 170 headlines in the last 24 hours · Yonhap, Google News search", page.locator("#polStatus").inner_text())
        self.assertEqual(issues.count(), 3)
        first = issues.first
        self.assertEqual(first.get_by_role("heading", level=2).inner_text(), "Inheritance-tax revision debated")
        self.assertIn("Possible tailwind", first.inner_text())
        self.assertIn("Payouts could rise.", first.inner_text())
        self.assertEqual(first.get_by_role("link", name="Samsung C&T").get_attribute("href"), "stock.html?code=028260")
        chip = first.get_by_role("group", name="Related stocks").get_by_role("link")
        self.assertEqual((chip.inner_text(), chip.get_attribute("href")), ("SK Inc.", "stock.html?code=034730"))
        self.assertIn("not a recommendation", chip.get_attribute("title"))
        # 원문 기사: 영어 화면은 번역 제목(없으면 '한국어 기사')과 영어 언론사 이름, 한국어 제목은 안 보인다
        self.assertEqual(first.get_by_role("link", name="Inheritance-tax revision debated report").get_attribute("lang"), "en")
        self.assertIn("Yonhap", first.locator(".pol-sources").inner_text())
        self.assertNotIn("원문", first.locator(".pol-sources").inner_text())
        # 영어 칸이 비면 한국어 원문을 그대로(한국어로 표시)
        third = issues.nth(2).get_by_role("heading", level=2)
        self.assertEqual((third.inner_text(), third.get_attribute("lang")), ("한중 FTA 후속 협상 타결", "ko"))
        self.assertEqual(issues.nth(2).locator(".pol-sources a").inner_text(), "Korean-language article")
        self.assertEqual(issues.nth(1).get_by_role("link", name="Defense").get_attribute("href"), "discover.html#industry/theme-defense")

        focus = page.locator("#polSectors a")
        self.assertEqual(focus.count(), 4)
        self.assertFalse(page.locator(".pol-page .ws-hero p").is_visible())
        self.assertLessEqual(page.locator("#polFocus").bounding_box()["height"], 130)
        self.assertLess(issues.first.bounding_box()["y"], 520)
        self.assertEqual(len({round(box["y"]) for box in focus.evaluate_all("els => els.map(e => e.getBoundingClientRect().toJSON())")}), 1)
        self.assertEqual(focus.filter(has_text="Defense").get_attribute("aria-label"), "Defense: 1 issue (Mixed 1)")
        focus.filter(has_text="Defense").click()
        page.get_by_text("Defense · 1 issue", exact=True).wait_for()
        self.assertIn("#sector/defense", page.url)
        self.assertEqual(issues.count(), 1)
        page.get_by_role("link", name="Show all issues").click()
        self.assertEqual(issues.count(), 3)
        page.locator("#polFilters").get_by_role("link", name="Diplomacy & trade 1").click()
        page.get_by_text("Diplomacy & trade · 1 issue", exact=True).wait_for()
        self.assertEqual(issues.count(), 1)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

        page.locator("#languageBtn").click()
        self.assertEqual(page.get_by_role("heading", level=1).inner_text(), "정치·정책")
        self.assertEqual(issues.first.get_by_role("heading", level=2).inner_text(), "한중 FTA 후속 협상 타결")
        self.assertIsNone(issues.first.get_by_role("heading", level=2).get_attribute("lang"))
        self.assertEqual(issues.first.locator(".pol-sources a").inner_text(), "한중 FTA 후속 협상 타결 원문")

        self.politics = {**POLITICS_LABELS, "at": "2026-12-11T20:30:00+09:00", "ai_at": None, "by": "rules", "model": None,
                         "hours": 24, "headlines": 12, "partial": True, "issues": [politics_issue(
                             "d4", "policy", "정부, 원전 수출 지원 대책", None,
                             [{"sector": "defense", "direction": "watch", "why": None, "why_en": None}], summary=None)]}
        page.goto(SITE + "politics.html?lang=en")
        issues.first.wait_for()
        self.assertIn("Keyword match · not an AI digest", page.locator("#polStatus").inner_text())
        self.assertIn("Some sources unavailable", page.locator("#polStatus").inner_text())
        self.assertIn("Related", issues.first.inner_text())
        self.assertEqual(page.locator("#polSectors a").get_attribute("aria-label"), "Defense: 1 issue")

        page.route("**/api/politics", lambda route: route.fulfill(status=503, json={"error": "collecting"}))
        page.goto(SITE + "politics.html?lang=en")  # 이 탭에서 막 본 자료가 있으면 서버가 모으는 중이어도 그것을 보여 준다
        issues.first.wait_for()
        self.assertIn("Related", issues.first.inner_text())
        page.evaluate("sessionStorage.clear()")  # 받아 둔 것이 없으면 '모으는 중'
        page.goto(SITE + "politics.html?lang=en")
        page.get_by_text("Collecting political news. We'll try again shortly.", exact=True).wait_for()

    def test_open_politics_page_picks_up_the_next_digest(self):
        page = self.page
        page.clock.install()
        page.goto(SITE + "politics.html?lang=en")
        issues = page.locator("#polIssues article")
        issues.first.wait_for()
        self.assertEqual(issues.count(), 3)
        self.politics = {**POLITICS, "at": "2026-12-11T21:30:00+09:00", "ai_at": "2026-12-11T21:30:00+09:00",
                         "issues": POLITICS["issues"][:1]}
        page.clock.run_for(10 * 60 * 1000)
        page.locator("#polStatus", has_text="Updated 2026-12-11 21:30 KST").wait_for()
        self.assertEqual(issues.count(), 1)

    def test_discover_collections_preserve_units_zero_and_missing(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        names = [
            ("ai-chips", "반도체", "Semiconductors"), ("battery", "배터리", "Batteries"),
            ("ships", "조선", "Shipbuilding"), ("defense", "방산", "Defense"),
            ("power", "전력", "Power"), ("beauty", "화장품", "Beauty"),
            ("content", "콘텐츠", "Media"), ("bio", "바이오", "Biotech"),
        ]
        samsung = {"name": "삼성전자", "name_en": "Samsung Electronics", "code": "005930", "change_pct": 1.5, "w1": 2, "m1": None}
        flat = {"name": "Zero move", "code": "123456", "change_pct": 0, "w1": 0, "m1": 0}
        self.data = {**DATA, "updated": {"quotes": NOW},
            "themes": [{"id": code, "name": ko, "name_en": en, "why": "산업 설명", "why_en": "Industry description",
                        "today": 1.5, "w1": 2, "m1": 3, "stocks": [samsung, flat] if code == "ai-chips" else [samsung]}
                       for code, ko, en in names],
            "valuation": {"date": "2026-11-24", "rows": [
                {"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "pbr": 0.8, "per": 8, "cns_per": 6, "div": 3.2}]},
            "foreign": {"date": "2026-11-24", "rows": [
                {"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "net5": 2, "hold": 55, "hold_chg20": 1.2}]}}
        self.research = {**RESEARCH, "companies": {"directory": True, "date": "2026-11-24", "valuation_date": "2026-11-24", "rows": [
            {"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "market": "KOSPI", "cap": 100000, "pbr": 0.8, "div": 3.2, "per": 8, "cns_per": 6},
            {"code": "123456", "name": "Other", "market": "KOSDAQ", "cap": 300, "pbr": None, "div": None, "per": None, "cns_per": None}]}}
        page.goto(SITE + "discover.html?lang=en")
        page.get_by_role("heading", name="All collections").wait_for()
        self.assertEqual(page.locator("#ideaFilters a").count(), 9)
        self.assertEqual(page.locator("#themesGrid a.idea-card").count(), 39)
        self.assertIn("The ₩10tn club", page.locator("#themesGrid").inner_text())
        page.get_by_role("link", name="The ₩10tn club").click()
        page.get_by_role("heading", name="The ₩10tn club", level=2, exact=True).wait_for()
        self.assertEqual(page.get_by_role("link", name="Samsung Electronics").get_attribute("href"), "stock.html?code=005930")
        self.assertIn("₩10,000.0bn", page.locator("#themesGrid").inner_text())
        page.get_by_role("link", name="← Back to collections").click()
        page.get_by_role("heading", name="All collections").wait_for()
        page.get_by_role("link", name="Semiconductors").click()
        page.get_by_role("heading", name="Semiconductors", level=2, exact=True).wait_for()
        self.assertIn("+1.50%", page.locator("#ideaHeading").inner_text())
        self.assertIn("—", page.locator("#themesGrid").inner_text())
        self.assertIn("0.00%", page.locator("#themesGrid").inner_text())
        page.get_by_role("link", name="← Back to collections").click()
        page.get_by_role("heading", name="All collections").wait_for()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.set_viewport_size({"width": 1280, "height": 800})
        page.locator("#languageBtn").click()
        self.assertIn("전체 아이디어 묶음", page.locator("#ideaHeading").inner_text())

    def test_discover_refreshes_both_feeds_and_preserves_last_good_data(self):
        page = self.page
        page.clock.install()
        self.data = {**DATA, "themes": []}
        row = {"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics",
               "market": "KOSPI", "cap": 200000, "pbr": 1, "div": 2}
        self.research = {**RESEARCH, "companies": {"directory": True, "date": "2026-11-24", "rows": [row]}}
        page.route("**/api/research", lambda route: route.fulfill(json=self.research) if self.research
                   else route.fulfill(status=503, body="unavailable"))
        page.goto(SITE + "discover.html?lang=en")
        page.get_by_role("link", name="The ₩10tn club").click()
        page.locator(".idea-stock").wait_for()
        self.research = {**self.research, "companies": {**self.research["companies"], "rows": [
            {**row, "code": "000660", "name": "SK하이닉스", "name_en": "SK hynix"}]}}
        page.clock.run_for(5 * 60 * 1000)
        page.get_by_role("link", name="SK hynix", exact=True).wait_for()
        self.assertEqual(page.get_by_role("link", name="Samsung Electronics", exact=True).count(), 0)
        self.research = None
        page.clock.run_for(5 * 60 * 1000)
        page.locator("#discoverStatus", has_text="Could not load research data").wait_for()
        self.assertIn("Research: saved snapshot", page.locator("#discoverStatus").inner_text())
        self.assertTrue(page.get_by_role("link", name="SK hynix", exact=True).is_visible())
        self.research = {**RESEARCH, "companies": {"directory": True, "date": "2026-11-24", "rows": [row]}}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.get_by_role("link", name="Samsung Electronics", exact=True).wait_for()
        self.assertNotIn("Could not load", page.locator("#discoverStatus").inner_text())

    def test_discover_collection_cards_show_profile_radar(self):
        # 전 종목(500개 이상)일 때만 그린다. 앞 10종목(시총 10조 이상)은 모든 축에서 상위
        rows = [{"code": f"{100000 + i}", "name": f"Co{i}", "market": "KOSPI", "cap": 200000 if i < 10 else 100 + i,
                 "pbr": 0.3 if i < 10 else 1 + i / 100, "per": 5 if i < 10 else 10 + i / 10, "roe": 20 if i < 10 else i / 100,
                 "div": 5 if i < 10 else i % 2, "hold": 60 if i < 10 else i / 20, "hold_chg20": 2 if i < 10 else 0} for i in range(600)]
        self.research = {**RESEARCH, "companies": {"directory": True, "date": "2026-11-24", "valuation_date": "2026-11-24", "rows": rows}}
        page = self.page
        page.goto(SITE + "discover.html?lang=en")
        page.get_by_role("heading", name="All collections").wait_for()
        club = page.get_by_role("link", name="The ₩10tn club")
        self.assertIn("Stands out for:", club.get_attribute("aria-label"))
        self.assertEqual(club.locator("figure.profile").count(), 1)
        self.assertEqual(club.locator("textPath").all_text_contents(), ["VALUE", "PROFIT", "DIVIDEND", "FOREIGN", "BUYING"])
        club.click()
        page.get_by_role("heading", name="Collection profile").wait_for()
        profile = page.locator(".idea-profile").inner_text()
        self.assertIn("Not a score", profile)
        self.assertIn("99 · Lower P/B and P/E", profile)
        self.assertIn("Value", profile)
        self.assertNotRegex(page.locator(".idea-profile").inner_text(), "[가-힣]")
        self.research = {**RESEARCH, "companies": {**self.research["companies"], "rows": rows[:100]}}  # 부분 목록이면 안 그린다
        page.goto(SITE + "discover.html?lang=en")
        page.get_by_role("heading", name="All collections").wait_for()
        self.assertEqual(page.locator("figure.profile").count(), 0)

    def test_discover_saved_filings_remain_usable_when_market_feed_fails(self):
        page = self.page
        self.data = self.research = None
        filings = RESEARCH["filings"]
        self.research_snapshot = {**RESEARCH, "filings": {**filings, "returns": filings["returns"] * 2}}
        page.goto(SITE + "discover.html?lang=en#filings/filing-buyback")
        page.get_by_role("heading", level=2, name="Treasury-share activity").wait_for()
        self.assertIn("Could not load market data", page.locator("#discoverStatus").inner_text())
        self.assertIn("Research: saved snapshot", page.locator("#discoverStatus").inner_text())
        self.assertIn("Partial coverage", page.locator("#ideaHeading").inner_text())
        self.assertEqual(page.locator(".idea-stock").count(), 1)
        stock = page.get_by_role("link", name="Samsung Electronics")
        self.assertEqual(stock.get_attribute("href"), "https://m.stock.naver.com/domestic/stock/005930/total")
        self.assertEqual(page.get_by_role("link", name="Share cancellation decision", exact=False).get_attribute("href"),
                         filings["returns"][0]["url"])
        self.data = {**DATA, "themes": []}
        page.get_by_role("button", name="Retry").click()
        page.get_by_text("Research: saved snapshot", exact=True).wait_for()
        self.assertFalse(page.locator("#discoverRetry").is_visible())

    def test_screener_filters_distinguish_zero_from_missing(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 740})
        self.research = {**RESEARCH, "companies": {"directory": True, "date": "2026-11-24", "rows": [
            {"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "market": "KOSPI", "cap": 2500, "pbr": 1, "div": 0},
            {"code": "123456", "name": "Other", "market": "KOSDAQ", "cap": 300, "pbr": None, "div": None}]}}
        page.goto(SITE + "discover.html?lang=en")
        page.get_by_role("link", name="Find stocks by criteria").click()
        page.get_by_text("2 matches", exact=False).wait_for()
        self.assertFalse(page.get_by_label("Min yield (%)").is_visible())
        self.assertLess(page.locator("#screenResults").bounding_box()["y"], 500)
        filters = page.get_by_role("button", name="Filters", exact=True)
        filters.click()
        self.assertEqual(filters.get_attribute("aria-expanded"), "true")
        page.get_by_label("Min yield (%)").fill("0")
        self.assertEqual(page.locator("#screenActive").inner_text().strip(), "1")
        self.assertEqual(page.locator("#screenRows tr").count(), 1)
        page.get_by_label("Min cap (₩bn)").fill("251")
        self.assertIn("No stocks match", page.locator("#screenCount").inner_text())
        self.assertIn("No stocks match", page.locator("#screenRows").inner_text())  # 표 안에도 빈 결과 안내 + 초기화 버튼
        page.locator("#screenForm").get_by_role("button", name="Clear filters").click()
        page.get_by_role("combobox", name="Market", exact=True).select_option("KOSDAQ")
        self.assertIn("Other", page.locator("#screenRows").inner_text())
        page.get_by_label("Name or code").fill("삼성")
        self.assertIn("No stocks match", page.locator("#screenCount").inner_text())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.set_viewport_size({"width": 1280, "height": 800})
        find = page.get_by_role("searchbox", name="Find Korean stocks")
        find.fill("005930")
        find.press("Enter")
        page.wait_for_url("**/screener.html?q=005930")
        self.assertEqual(page.get_by_label("Name or code").input_value(), "005930")
        self.assertEqual(page.locator("#screenRows tr").count(), 1)

    def test_screener_uses_light_list_saved_copy_and_ask_ai_samples(self):
        self.chat_status = {"enabled": True, "configured": True}
        self.research = None
        self.screener = {"date": "2026-11-24", "valuation_date": "2026-11-24", "directory": True,
                         "fields": ["code", "name", "name_en", "market", "cap", "pbr", "div", "hold", "net5"],
                         "rows": [["005930", "삼성전자", "Samsung Electronics", "KOSPI", 2500, 1.1, 2.0, 50.1, 120.0],
                                  ["123456", "기타", None, "KOSDAQ", 300, None, None, None, -5.0]]}
        page = self.page
        page.goto(SITE + "screener.html?lang=en")
        page.get_by_text("2 matches", exact=False).wait_for()
        self.assertIn("Samsung Electronics", page.locator("#screenRows").inner_text())
        page.get_by_role("combobox", name="Foreign flow, 5 sessions").select_option("buy")
        page.locator(".ask-launch").click()
        sample = page.locator(".ask-examples button")
        self.assertEqual(sample.count(), 1)
        self.assertIn("filters (5-day foreign net buying) match 1 stock.", sample.inner_text())
        self.assertIn("Samsung Electronics (005930)", sample.inner_text())
        # 다음 방문: 서버가 늦어도 이 브라우저에 저장한 목록으로 바로 그린다
        self.screener = None
        page.route("**/api/screener", lambda route: None)  # 응답 없음(멈춘 서버)
        page.goto(SITE + "screener.html?lang=en")
        page.get_by_text("2 matches", exact=False).wait_for()

    SCREENER_ROWS = {"date": "2026-11-24", "valuation_date": "2026-11-24", "directory": True, "fx": {"value": 1350.0, "as_of": "2026-11-24T06:48:00+09:00"},
                     "fields": ["code", "name", "name_en", "market", "cap", "pbr", "div", "hold", "net5"],
                     "rows": [["005930", "삼성전자", "Samsung Electronics", "KOSPI", 9000000, 1.9, 3.3, 45.6, -24000.0],
                              ["000660", "SK하이닉스", "SK hynix", "KOSPI", 8000000, 2.8, 1.8, 49.0, 300.0],
                              ["196170", "알테오젠", "Alteogen", "KOSDAQ", 128000, 23.7, 0.1, 17.0, 25.8],
                              ["222800", "심텍", "Simmtech", "KOSDAQ", 43000, 6.4, 0.1, 10.1, 42.4],
                              ["108490", "로보티즈", "Robotis", "KOSDAQ", 39000, 11.2, None, 6.5, -41.0],
                              ["000001", "무자료", "No flow", "KOSDAQ", 200000, None, None, None, None]]}

    def test_screener_flow_and_market_filters_refilter_and_sort_by_flow(self):
        """Net buying + KOSDAQ: 순매도 종목은 절대 안 나오고 순매수 큰 순. 드롭다운은 change만 와도(일부 브라우저) 다시 거른다."""
        self.screener = self.SCREENER_ROWS
        page = self.page
        page.goto(SITE + "screener.html?lang=en")
        page.get_by_text("6 matches", exact=False).wait_for()
        names = lambda: page.locator("#screenRows tr td:first-child a").all_inner_texts()
        self.assertEqual(names()[0], "Samsung Electronics")  # 기본은 시가총액 큰 순
        page.get_by_role("combobox", name="Foreign flow, 5 sessions").select_option("buy")
        self.assertEqual(names(), ["SK hynix", "Simmtech", "Alteogen"])  # 순매수만, 순매수 큰 순
        self.assertEqual(page.locator("#screenSort").input_value(), "buy")
        self.assertIn("most 5-day foreign net buying first", page.locator("#screenCount").inner_text())
        # input 없이 change만 오는 브라우저: 시장을 바꿔도 곧바로 다시 거른다
        page.evaluate("""() => { const s = document.querySelector('#screenMarket'); s.value = 'KOSDAQ';
          s.dispatchEvent(new Event('change', {bubbles: true})); }""")
        page.wait_for_function("document.querySelector('#screenCount').innerText.startsWith('2 matches')")
        self.assertEqual(names(), ["Simmtech", "Alteogen"])
        flows = page.locator("#screenRows tr td:last-child .money-main").all_inner_texts()
        self.assertTrue(all(f.startswith("+") for f in flows), flows)
        self.assertIn("flow=buy", page.url)
        self.assertIn("market=KOSDAQ", page.url)
        page.get_by_role("combobox", name="Foreign flow, 5 sessions").select_option("sell")
        self.assertEqual(names(), ["Robotis"])
        page.get_by_role("combobox", name="Sort by").select_option("cap")  # 정렬은 따로 바꿀 수 있다
        self.assertIn("largest market cap first", page.locator("#screenCount").inner_text())
        page.reload()  # 주소에 남은 조건으로 같은 결과
        page.get_by_text("1 matches", exact=False).wait_for()
        self.assertEqual((page.locator("#screenFlow").input_value(), page.locator("#screenMarket").input_value()), ("sell", "KOSDAQ"))

    def test_screener_and_stock_page_switch_krw_usd_with_rate_and_as_of(self):
        self.screener = self.SCREENER_ROWS
        page = self.page
        page.goto(SITE + "screener.html?lang=en")
        page.get_by_text("6 matches", exact=False).wait_for()
        self.assertIn("USD/KRW 1,350.0", page.locator(".ccy-fx").inner_text())
        self.assertIn("Nov 24", page.locator(".ccy-fx").inner_text())
        first = page.locator("#screenRows tr").first
        self.assertIn("₩900.0tn", first.inner_text())
        self.assertIn("≈ $667B", first.inner_text())  # 9,000,000억 원 / 1,350 = 6,667억 달러
        page.get_by_role("button", name="USD $").click()
        self.assertEqual(first.locator(".money-main").first.inner_text(), "$667B")
        self.assertEqual(page.evaluate("localStorage.getItem('pt.ccy')"), "usd")
        # 종목 화면도 같은 선택(이 브라우저에 기억) · 같은 공통 표기
        page.goto(SITE + "stock.html?code=017670&lang=en")
        page.locator("#stKey .tr").first.wait_for()
        self.assertTrue(page.locator("#stPrice").inner_text().startswith("$50.43"))
        self.assertIn("USD/KRW 1,326.6", page.locator(".ccy-fx").inner_text())
        rows = page.locator("#stKey").inner_text() + page.locator("#stFor").inner_text()
        for text in ("$39.35 ~ $105.76", "₩52,200 ~ ₩140,300", "+$11.4M", "−$11.1M"):
            self.assertIn(text, rows)
        page.get_by_role("button", name="KRW ₩").click()
        self.assertTrue(page.locator("#stPrice").inner_text().startswith("₩66,900"))
        self.assertIn("≈ +$11.4M", page.locator("#stFor").inner_text())
        # 환율이 없으면 지어내지 않는다: 원화만 + 미제공
        self.stock = {k: v for k, v in STOCK.items() if k not in ("fx", "fx_as_of", "price_usd", "cap_usd_bn")}
        page.reload()
        page.locator("#stKey .tr").first.wait_for()
        self.assertIn("USD/KRW unavailable", page.locator(".ccy-fx").inner_text())
        self.assertNotIn("$", page.locator("#stFor").inner_text())
        self.assertIn("USD n/a", page.locator("#stPrice").inner_text())

    FX_AT = "2026-11-24T06:48:00+09:00"
    FX_RATES = {"usdkrw": {"value": 1350.0, "as_of": FX_AT, "source": "Naver Finance"},
                "hkdkrw": {"value": 170.0, "as_of": "2026-11-24T06:49:00+09:00", "source": "Naver Finance"},
                "cnykrw": {"value": 200.0, "as_of": "2026-11-24T06:50:00+09:00", "source": "Yahoo Finance(교차 환율)"}}

    def test_money_converts_to_hkd_and_cny_with_signs_units_and_missing_rates(self):
        """common.js fxMoney: 통화마다 기호(₩·$·HK$·¥)와 단위(T·B·M·K), 보조 표기, 환율이 없을 때."""
        page = self.page
        page.goto(SITE + "guide.html?lang=en")
        money = lambda ccy, v, unit="won", **opts: tuple(page.evaluate(
            "([c, v, u, o]) => { setCcy(c); const m = fxMoney(v, u, o); return [m.main, m.alt]; }", [ccy, v, unit, opts]))
        page.evaluate("r => setFx(r.usdkrw.value, r.usdkrw.as_of, r)", self.FX_RATES)
        for args, opts, want in (
                (("usd", 9000000, "eok"), {}, ("$667B", "₩900.0tn")),
                (("hkd", 9000000, "eok"), {}, ("HK$5.29T", "₩900.0tn")),           # 900조 원 ÷ 170
                (("cny", 9000000, "eok"), {}, ("¥4.50T", "₩900.0tn")),             # 900조 원 ÷ 200
                (("cny", -2798.3, "eok"), {"sign": True}, ("−¥1.4B", "−₩279.8bn")),
                (("hkd", 54, "eok"), {"sign": True}, ("+HK$31.8M", "+₩5.4bn")),
                (("hkd", 0.05, "eok"), {"sign": True}, ("+HK$29.4K", "+₩0.0bn")),
                (("hkd", 176500), {}, ("HK$1,038.24", "₩176,500")),
                (("cny", 3500000), {}, ("¥17,500.00", "₩3,500,000")),              # 한 주 가격은 1만을 넘어도 K로 줄이지 않는다
                (("krw", 176500), {}, ("₩176,500", "≈ $130.74")),
                (("cny", None), {}, ("-", None))):
            with self.subTest(args=args):
                self.assertEqual(money(*args, **opts), want)
        # 예전처럼 원/달러만 넘겨도 된다: 달러는 그대로, 나머지는 원화 + 미제공
        page.evaluate("setFx(1350, '2026-11-24T06:48:00+09:00')")
        self.assertEqual(money("usd", 176500), ("$130.74", "₩176,500"))
        self.assertEqual(money("hkd", 176500), ("₩176,500", "HKD n/a"))
        self.assertEqual(money("cny", -2798.3, "eok", sign=True), ("−₩279.8bn", "CNY n/a"))
        # 한 통화만 못 받아도 나머지는 그대로. 이상한 값은 환율로 쓰지 않는다
        for broken in (None, {"value": 0, "as_of": self.FX_AT}, {"value": "170", "as_of": self.FX_AT}):
            page.evaluate("r => setFx(r.usdkrw.value, r.usdkrw.as_of, r)", {**self.FX_RATES, "hkdkrw": broken})
            self.assertEqual((money("hkd", 176500)[1], money("cny", 176500)[0]), ("HKD n/a", "¥882.50"), broken)
        page.evaluate("setFx(null, null)")
        self.assertEqual(money("usd", 176500), ("₩176,500", "USD n/a"))

    def test_ccy_address_memory_and_toggle_cover_four_currencies_in_three_languages(self):
        self.stock = {**STOCK, "fx_rates": self.FX_RATES}
        page = self.page
        pressed = lambda: page.locator(".page-head .ccy-toggle [aria-pressed=true]").inner_text()
        for query, name, price, note in (("hkd", "HKD HK$", "HK$393.53", "HKD/KRW 170.00"), ("cny", "CNY ¥", "¥334.50", "CNY/KRW 200.00")):
            page.goto(SITE + f"stock.html?code=017670&lang=en&ccy={query}")
            page.locator("#stKey .tr").first.wait_for()
            self.assertEqual(pressed(), name)
            self.assertTrue(page.locator("#stPrice").inner_text().startswith(price), page.locator("#stPrice").inner_text())
            self.assertIn("₩66,900", page.locator("#stPrice").inner_text())
            self.assertIn(note, page.locator(".ccy-fx").inner_text())
            self.assertIn("Nov 24", page.locator(".ccy-fx").inner_text())
        # 누르면 바로 바뀐다: 숫자 · 막대 설명 · 환율 줄 · 주소. 고른 통화는 기억된다
        page.get_by_role("button", name="HKD HK$").click()
        self.assertIn("HK$307.06 ~ HK$825.29", page.locator("#stKey").inner_text())
        self.assertIn("+HK$88.8M", page.locator("#stFor").inner_text())
        self.assertIn("+HK$88.8M", page.locator("#stBars .bcol").last.get_attribute("title"))
        self.assertIn("HKD/KRW 170.00", page.locator(".ccy-fx").inner_text())
        self.assertIn("ccy=hkd", page.url)
        self.assertEqual(page.evaluate("localStorage.getItem('pt.ccy')"), "hkd")
        page.goto(SITE + "stock.html?code=017670&lang=zh")
        page.get_by_role("button", name="港元 HK$").wait_for()  # 중국어 이름, 기억한 통화
        self.assertEqual(page.locator(".page-head .ccy-toggle button").all_inner_texts(), ["韩元 ₩", "美元 $", "港元 HK$", "人民币 ¥"])
        self.assertEqual(pressed(), "港元 HK$")
        self.assertTrue(page.locator(".ccy-fx").inner_text().startswith("港元/韩元 170.00"))
        self.assertEqual(page.locator(".ccy-fx").get_attribute("title"), "港元金额按此汇率换算")
        # 모르는 통화는 원화로
        page.evaluate("localStorage.setItem('pt.ccy', 'constructor')")
        page.goto(SITE + "stock.html?code=017670&lang=ko&ccy=jpy")
        page.locator("#stKey .tr").first.wait_for()
        self.assertEqual(pressed(), "KRW ₩")
        # 못 받은 통화: 원화 + '환율 미제공'(범위 칸에 같은 말이 두 번 나오지 않는다)
        self.stock = {**STOCK, "fx_rates": {**self.FX_RATES, "cnykrw": None}}
        page.goto(SITE + "stock.html?code=017670&lang=ko&ccy=cny")
        page.locator("#stKey .tr").first.wait_for()
        self.assertEqual(page.locator(".ccy-fx").inner_text(), "환율 미제공 · 원화로만 표시")
        self.assertIn("66,900원", page.locator("#stPrice").inner_text())
        self.assertIn("52,200원 ~ 140,300원\n환율 미제공", page.locator("#stKey").inner_text())
        self.assertNotIn("미제공 ~", page.locator("#stKey").inner_text())
        self.assertNotIn("¥", page.locator(".page.stock .st-grid").inner_text())

    def test_screener_converts_to_hkd_and_cny(self):
        self.screener = {**self.SCREENER_ROWS, "fx_rates": self.FX_RATES}
        page = self.page
        page.goto(SITE + "screener.html?lang=en&ccy=cny")
        page.get_by_text("6 matches", exact=False).wait_for()
        first = page.locator("#screenRows tr").first
        self.assertEqual(first.locator(".money-main").all_inner_texts(), ["¥4.50T", "−¥12.0B"])
        self.assertIn("₩900.0tn", first.inner_text())
        page.get_by_role("button", name="HKD HK$").click()
        self.assertEqual(first.locator(".money-main").all_inner_texts(), ["HK$5.29T", "−HK$14.1B"])

    def flow_data(self, **extra):
        """수급·신용·외국인 표가 있는 대시보드 자료."""
        row = lambda code, name, name_en, net, **more: {"code": code, "name": name, "name_en": name_en, "date": "20261124", "net": net, "net5": net * 2,
                                                        "hold": 45.48, "hold_chg20": -0.56, "limit_rate": None, "url": "https://example.org", **more}
        segment = {"date": "2026-11-24", "value": 59966, "d1": 113, "w1": 2.5, "m1": -2.0, "spark": [59853, 59966]}
        return {**DATA, "macro": [{"key": "usdkrw", "name": "환율", "value": 1350.0, "value_text": "1,350.0원", "change_pct": 0.1, "as_of": self.FX_AT}],
                "indices": [{"key": "KOSPI", "name": "코스피", "value": 5177.8, "change_pct": -1.16, "as_of": NOW, "status": "CLOSE"}],
                "fx_rates": self.FX_RATES,
                "flows": [{"market": "KOSPI", "date": "2026-11-24", "foreign": -2408.0, "institution": -9307.0, "individual": 11490.0, "rise": 548, "fall": 318, "steady": 43}],
                "foreign": {"at": NOW, "date": "20261124", "rows": [
                    row("005930", "삼성전자", "Samsung Electronics", -2798.3), row("000660", "SK하이닉스", "SK hynix", 54.0),
                    row("028260", "삼성물산", "Samsung C&T", 172.0), row("207940", "삼성바이오로직스", "Samsung Biologics", 159.0),
                    row("034730", "SK", "SK Inc.", 99.0), row("003670", "포스코퓨처엠", "POSCO Future M", 206.0),
                    row("012450", "한화에어로스페이스", "Hanwha Aerospace", 30.0), row("999990", "멈춘종목", "Halted Co", 9999.0, date="20261101")]},
                "retail": {"credit": {**segment, "value": 249072, "d1": 611, "segments": {"kospi": {**segment, "value": 189106, "d1": 498}, "kosdaq": segment}},
                           "settlement": {"date": "2026-11-23", "receivables": 9705, "forced_sales": 36, "forced_sales_pct": 0.4}}, **extra}

    def test_dashboard_amounts_follow_the_currency_at_once_and_return_to_won(self):
        """메인: 수급 · 외국인 · 신용 칸이 새로고침 없이 같이 바뀌고, 원화로 돌아오면 처음과 똑같다. 휴대폰 간단 화면도."""
        self.data = self.flow_data()
        page = self.page
        page.goto(SITE + "?view=terminal&lang=ko&ccy=krw")
        page.locator("#foreign .ccy-toggle").wait_for()
        panels = ("#flows", "#foreignTbl", "#marketCredit")
        read = lambda: [page.locator(p).text_content() for p in panels]
        won = read()
        self.assertIn("-2,408억", won[0])
        self.assertIn("-2,798억", won[1])
        self.assertNotIn("멈춘종목", won[1])  # 거래가 멈춘 종목의 지난 순매수를 오늘 상위로 치지 않는다
        self.assertIn("24.91조 원", won[2])
        for name, flow, stock, credit in (("HKD HK$", "−HK$1.4B", "−HK$1.6B", "HK$147B"), ("CNY ¥", "−¥1.2B", "−¥1.4B", "¥125B"), ("USD $", "−$178.4M", "−$207.3M", "$18.4B")):
            page.locator("#foreign").get_by_role("button", name=name).click()
            now = read()
            for text, panel in zip((flow, stock, credit), now):
                self.assertIn(text, panel)
            self.assertNotRegex(now[0] + now[2], r"\d(?:억|조)")
        page.locator("#foreign").get_by_role("button", name="KRW ₩").click()
        self.assertEqual(read(), won)
        # 중국어: 통화 버튼이 있는 외국인 칸에 영어 제목이 남지 않는다
        page.goto(SITE + "?view=terminal&lang=zh&ccy=cny")
        page.locator("#foreignTbl").get_by_text("外资净买入前列", exact=True).wait_for()
        self.assertNotRegex(page.locator("#foreign").inner_text(), r"Top foreign|Flows as of|n/a")
        self.assertIn("−¥1.4B", page.locator("#foreignTbl").inner_text())
        # 홍콩달러를 못 받은 날: 지어내지 않고 원화 + 미제공
        self.data = self.flow_data(fx_rates={**self.FX_RATES, "hkdkrw": None})
        page.goto(SITE + "?view=terminal&lang=ko&ccy=hkd")
        page.locator("#foreign .ccy-toggle").wait_for()
        self.assertEqual(page.locator("#foreign .ccy-fx").inner_text(), "환율 미제공 · 원화로만 표시")
        self.assertIn("환율 미제공", page.locator("#foreignTbl").inner_text())
        self.assertEqual(page.locator("#flows").text_content(), won[0])

    def test_phone_currency_buttons_stay_on_one_line_without_clipping(self):
        """통화 네 칸: 320·360·390px, 세 언어 모두 한 줄이고 글자가 잘리거나 화면이 옆으로 밀리지 않는다. 누르면 카드 금액이 바로 바뀐다."""
        self.data = self.flow_data()
        self.stock = {**STOCK, "fx_rates": self.FX_RATES}
        self.screener = {**self.SCREENER_ROWS, "fx_rates": self.FX_RATES}
        page = self.page
        fits = """sel => { const box = document.querySelector(sel), bs = [...box.querySelectorAll('button')];
          return [bs.length, new Set(bs.map(b => Math.round(b.getBoundingClientRect().top))).size,
            bs.filter(b => b.scrollWidth > b.clientWidth || b.scrollHeight > b.clientHeight).map(b => b.textContent),
            box.getBoundingClientRect().right <= innerWidth]; }"""
        for width in (320, 360, 390):
            page.set_viewport_size({"width": width, "height": 844})
            for lang in ("ko", "en", "zh"):
                for path, sel in (("?view=terminal&", "#m .ccy-toggle"), ("stock.html?code=017670&", ".page-head .ccy-toggle"), ("screener.html?", "#screenCcy .ccy-toggle")):
                    with self.subTest(width=width, lang=lang, page=path):
                        page.goto(SITE + f"{path}lang={lang}&ccy=hkd")
                        if sel.startswith("#m"):
                            page.locator("#m > *").first.wait_for()
                            page.evaluate("mChip.market = 'foreign'; mGo('market')")
                        page.locator(sel).wait_for()
                        self.assertEqual(page.evaluate(fits, sel), [4, 1, [], True])
        page.goto(SITE + "?view=terminal&lang=en&ccy=krw")
        page.locator("#m > *").first.wait_for()
        page.evaluate("mChip.market = 'foreign'; mGo('market')")
        self.assertIn("−₩279.8bn", page.locator("#m").inner_text())
        page.locator("#m .ccy-toggle").get_by_role("button", name="CNY ¥").click()
        self.assertIn("−¥1.4B", page.locator("#m").inner_text())
        self.assertEqual(page.evaluate("document.activeElement.dataset.ccy"), "cny")  # 다시 그려도 누른 버튼에 그대로

    def phone_data(self):
        """휴대폰 오늘·시장 탭이 쓰는 자료를 모두 채운 것(전에 시장 탭에 있던 환율·금리·밸류업·테마·수출까지)."""
        sector = lambda sid, name, today: {"id": sid, "name": name, "today": today}
        gauge = lambda score, band: {"score": score, "band": band, "fg_date": "2026-11-24"}
        return self.flow_data(
            etf={"up": [], "down": [], "industries": [sector("battery", "2차전지", 3.57), sector("bio", "바이오·헬스", 2.74), sector("green", "친환경에너지", 0.0),
                                                      sector("fin", "금융", -0.68), sector("semi", "반도체", -2.9)]},
            life={"fear_greed": {"cnn": gauge(40, "공포"), "rfg": [gauge(50, "중립"), gauge(61, "탐욕")], "as_of": "2026-11-24"}, "semi": {**gauge(33, "공포"), "as_of": "2026-11-24", "markets": [{**gauge(30, "공포"), "key": "US", "date": "2026-11-24"}, {**gauge(36, "공포"), "key": "KR", "date": "2026-11-24"}]}},
            shorts={"trades": {"KOSPI": {"date": "2026-11-24", "value": 12690, "share": 6.43, "avg20": 4.39}}, "lending": {"date": "2026-11-23", "value": 1379000, "w1": -2.0, "m1": 1.0, "spark": [1, 2]}},
            valuation={"date": NOW, "n": 1, "per": 6.5, "pbr": 1.5, "div": 2.0, "below_book": 0, "rows": []}, exports={"rel": [], "note": None},
            themes=[{"id": "ships", "name": "조선", "name_en": "Shipbuilding", "why": "수주", "why_en": "Orders.", "today": 4.0, "w1": 10.0, "m1": -9.0, "stocks": []}])

    def test_phone_market_tab_shows_only_five_short_parts(self):
        """휴대폰 시장 탭은 칩 다섯 개만. '전체'는 네 칸의 핵심만 짧게, 칩이나 '자세히'는 그 칸을 모두. 다른 화면 단추 줄은 이 탭에만 없다."""
        self.data = self.phone_data()
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "?view=terminal&lang=ko")
        page.locator("#m .m-card").first.wait_for()
        self.assertTrue(page.locator("#m .m-settings").is_visible())
        page.locator("#mTabs button", has_text="시장").click()
        chips, heads = page.locator("#m .m-chips button"), page.locator("#m .m-card h2")
        self.assertEqual(chips.all_inner_texts(), ["전체", "지수", "주식시장 신용", "외국인", "심리"])
        self.assertEqual(heads.all_inner_texts(), ["지수", "주식시장 신용", "외국인 순매수·순매도", "투자 심리"])
        self.assertEqual(page.locator("#m .m-settings").count(), 0)
        self.assertEqual(page.locator("#m .ccy-toggle").count(), 0)
        text = page.locator("#m").inner_text()
        for shown in ("24.9조 원", "+2.5%", "평소 4.4%", "+2.04%p", "137.9조 원"):
            self.assertIn(shown, text)
        for gone in ("같이 보", "밸류업", "테마", "수출", "ETF 섹터", "멈춘종목"):
            self.assertNotIn(gone, text)
        foreign = page.locator("#m .m-card").nth(2)
        self.assertEqual(foreign.locator(".m-row").count(), 4)          # 사들인 위 세 종목 + 판 한 종목
        self.assertIn("포스코퓨처엠", foreign.locator(".m-row").first.inner_text())
        page.locator("#m .m-card").nth(1).get_by_role("button", name="자세히").click()
        self.assertEqual(page.locator("#m .m-chips [aria-selected='true']").inner_text(), "주식시장 신용")
        self.assertEqual(heads.all_inner_texts(), ["주식시장 신용", "공매도·대차"])
        for chip, want in (("외국인", ["외국인 순매수·순매도"]), ("심리", ["투자 심리"]), ("지수", ["지수"])):
            chips.filter(has_text=chip).click()
            self.assertEqual(heads.all_inner_texts(), want)
        page.locator("#mTabs button", has_text="관심").click()
        self.assertNotIn("묶음으로 넣기", page.locator("#m").inner_text())
        self.assertTrue(page.locator("#m .m-settings").is_visible())
        for lang in ("en", "zh"):
            for width in (320, 390):
                with self.subTest(lang=lang, width=width):
                    page.set_viewport_size({"width": width, "height": 844})
                    page.goto(SITE + f"?view=terminal&lang={lang}")
                    page.locator("#m .m-card").first.wait_for()
                    page.evaluate("mChip.market = 'all'; mGo('market')")
                    self.assertNotRegex(page.locator("#m").inner_text(), "[가-힣]")
                    self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))
                    if width == 390:  # 다섯 칩이 밀지 않아도 다 보인다
                        self.assertLessEqual(page.locator("#m .m-chips").evaluate("e => e.scrollWidth - e.clientWidth"), 0)
        self.assertIn("平时 4.4%", page.locator("#m").inner_text())

    def test_phone_today_tab_shows_etf_sectors_as_even_colour_tiles(self):
        """오늘 탭의 ETF 섹터: 같은 크기의 칸을 받은 순서(많이 오른 것부터)로, 색이 등락이고 누르면 그 섹터의 ETF 목록."""
        self.data = self.phone_data()
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "?view=terminal&lang=ko")
        tiles = page.locator(".m-sectors a")
        tiles.first.wait_for()
        self.assertEqual([t.split("\n") for t in tiles.all_inner_texts()],
                         [["2차전지", "+3.57%"], ["바이오·헬스", "+2.74%"], ["친환경에너지", "0.00%"], ["금융", "-0.68%"], ["반도체", "-2.90%"]])
        self.assertEqual(tiles.evaluate_all("a => a.map(e => e.getAttribute('href'))"), [f"etf.html#{x}" for x in ("battery", "bio", "green", "fin", "semi")])
        self.assertEqual(len(set(map(tuple, tiles.evaluate_all("a => a.map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; })")))), 1)
        red, green = (tiles.nth(i).evaluate("e => getComputedStyle(e).backgroundColor") for i in (4, 0))
        self.assertNotEqual(red, green)
        self.assertNotIn(tiles.nth(2).evaluate("e => getComputedStyle(e).backgroundColor"), (red, green))  # 그대로인 섹터는 색이 없다
        order = page.locator("#m .m-card h2").all_inner_texts()
        self.assertEqual(order.index("투자 심리") - order.index("ETF 섹터"), 1)
        self.assertNotIn("같이 보면 좋은 지표", page.locator("#m").inner_text())
        for lang in ("en", "zh"):
            page.goto(SITE + f"?view=terminal&lang={lang}")
            tiles.first.wait_for()
            self.assertNotRegex(page.locator("#m .m-card", has=tiles).inner_text(), "[가-힣]")
            self.assertEqual(tiles.evaluate_all("a => a.filter(e => e.scrollWidth > e.clientWidth || e.querySelector('b').scrollWidth > e.querySelector('b').clientWidth).map(e => e.textContent)"), [])
        page.evaluate("render({...DATA, etf: {up: [], down: []}})")  # 섹터를 아직 못 받았으면 빈 칸을 두지 않는다
        self.assertEqual(tiles.count(), 0)
        self.assertNotIn("ETF 板块", page.locator("#m .m-card h2").all_inner_texts())

    def test_phone_header_keeps_every_button_inside_the_margin(self):
        """맨 위 줄: 휴대폰 폭·세 언어 모두 공유 버튼까지 오른쪽 여백 안에 있다. 자리가 모자라면 글자가 반쯤 잘리지 않고 '소개'부터 통째로 가려진다.
        7일 안에 중요한 일정이 있으면 알림 종이 더해져 버튼이 여섯이다. 그때도 390px부터는 이름이 남는다."""
        self.stock = {**STOCK, "fx_rates": self.FX_RATES}
        page = self.page
        measure = """() => { const box = (e) => e.getBoundingClientRect(), brand = document.querySelector('.ws-brand'), b = box(brand);
          const seen = (e) => { const r = box(e); return !r.width || r.top >= b.bottom ? 'hidden' : r.right <= b.right + 0.5 && r.bottom <= b.bottom + 0.5 ? 'whole' : 'cut'; };
          const buttons = [...document.querySelectorAll('.ws-utils > *')].filter((e) => box(e).width);
          return {wide: document.documentElement.scrollWidth - innerWidth, margin: innerWidth - Math.max(...buttons.map((e) => box(e).right)), count: buttons.length,
            gap: Math.min(...buttons.map((e) => box(e).left)) - b.right, name: seen(brand.querySelector('span')), about: seen(brand.querySelector('small'))}; }"""
        soon = {**DATA, "schedule": [{"date": "2026-11-29", "title": "미 GDP 발표", "title_en": "US GDP release", "kind": "macro"}]}
        for bell, data in ((False, DATA), (True, soon)):
            self.data = data
            for path in ("investors.html?", "stock.html?code=017670&", "research.html?", "?view=terminal&", "?view=watchlist&"):
                for lang in ("ko", "en", "zh"):
                    page.goto(SITE + f"{path}lang={lang}")
                    page.locator(".ws-utils #shareBtn").wait_for()
                    if bell:
                        page.locator("#alertBell").wait_for(state="visible")
                    for width in (430, 402, 393, 390, 375, 360, 320):
                        with self.subTest(bell=bell, page=path, lang=lang, width=width):
                            page.set_viewport_size({"width": width, "height": 844})
                            got = page.evaluate(measure)
                            self.assertLessEqual(got["wide"], 0)
                            self.assertGreaterEqual(got["margin"], 13.5)
                            self.assertGreaterEqual(got["gap"], 0)
                            self.assertEqual(got["count"], 6 if bell else 5)
                            self.assertNotIn("cut", (got["name"], got["about"]))
                            if width >= (390 if bell else 375):
                                self.assertEqual(got["name"], "whole")
                            if width == 430:
                                self.assertEqual(got["about"], "whole")

    def card_open(self, button=".sc-make"):
        """공유 카드를 열고 (그림 크기, 그림 속 글, 파일 이름)을 돌려준다."""
        page = self.page
        page.locator(f"{button}:not([disabled])").click()
        return self.card_read()

    def card_read(self):
        page = self.page
        page.locator("#shareCard .sc-img[src]").wait_for()
        size = page.evaluate("""async () => { const r = await fetch(document.querySelector('#shareCard .sc-save').href), b = await createImageBitmap(await r.blob());
          return [r.headers.get('content-type'), b.width, b.height]; }""")
        return size, page.locator("#shareCard .sc-img").get_attribute("alt"), page.locator("#shareCard .sc-save").get_attribute("download")

    def test_share_card_on_investors_page_draws_real_flows_in_each_language_and_currency(self):
        self.investors = {"at": NOW, "status": "ready", "days": 90, "source_url": "https://opendart.fss.or.kr/", "managers": [], "events": []}
        self.data = self.flow_data()
        page = self.page
        asked = []
        page.on("request", lambda r: asked.append(r.url))
        page.goto(SITE + "investors.html?lang=zh&ccy=cny")
        page.get_by_role("button", name="制作分享卡片").wait_for()
        size, text, name = self.card_open()
        self.assertEqual(size, ["image/png", 2160, 2700])              # 1080×1350의 2배
        self.assertEqual(name, "workersterminal-flows-2026-11-24.png")  # 자료 날짜
        for part in ("外资流向", "截至 2026-11-24", "KOSPI 指数 · 5,177.80 · −1.16% · 2026-11-24 收盘", "−¥1.2B · −₩240.8bn", "三星电子 · 005930 · −¥1.4B · −¥2.8B · 45.48%",
                     "SK 海力士 · 000660 · +¥27.0M", "汇率 人民币/韩元 200.00 · 2026-11-24 06:50 KST", "来源: Naver 证券, Yahoo Finance", "workersterminal.com"):
            self.assertIn(part, text)
        # 순매수 상위 5: 기준일이 다른 종목(거래 정지)은 섞지 않는다
        self.assertRegex(text, r"1 · 浦项 Future M · \+¥103\.0M · 2 · 三星物产 · \+¥86\.0M · 3 · .+? · \+¥79\.5M · 4 · SK Inc\. · \+¥49\.5M · 5 · SK 海力士 · \+¥27\.0M")
        self.assertNotRegex(text, r"[가-힣]|Halted|免费|[Ff]ree")
        # 창 안에서 통화를 바꾸면 그림도 바로 다시 그린다
        before = page.locator("#shareCard .sc-img").get_attribute("src")
        page.locator("#shareCard").get_by_role("button", name="港元 HK$").click()
        _, text, _ = self.card_read()
        self.assertNotEqual(page.locator("#shareCard .sc-img").get_attribute("src"), before)
        self.assertIn("三星电子 · 005930 · −HK$1.6B", text)
        self.assertIn("汇率 港元/韩元 170.00 · 2026-11-24 06:49 KST", text)
        page.locator("#shareCard").get_by_role("button", name="韩元 ₩").click()
        self.assertIn("金额单位：韩元（KRW）", self.card_read()[1])
        page.keyboard.press("Escape")
        self.assertFalse(page.locator("#shareCard").is_visible())
        self.assertEqual(page.evaluate("document.activeElement.id"), "invCard")  # 닫으면 누르던 버튼으로
        # 바깥에서 글꼴·그림을 받지 않는다
        self.assertEqual([u for u in asked if not u.startswith((SITE, "data:", "blob:"))], [])
        # 한국어 카드: 빼기 기호는 모두 같은 모양(−)
        page.goto(SITE + "investors.html?lang=ko&ccy=cny")
        _, text, _ = self.card_open()
        self.assertIn("코스피 전체 외국인 순매수 · −¥1.2B · −2,408억 · 2026-11-24", text)
        self.assertNotRegex(text, r" -\d")
        # 한국어 · 환율을 못 받은 통화: 원화로 그리고 그렇게 적는다
        self.data = self.flow_data(fx_rates={**self.FX_RATES, "hkdkrw": None})
        page.goto(SITE + "investors.html?lang=ko&ccy=hkd")
        _, text, _ = self.card_open()
        for part in ("외국인 수급 요약", "2026-11-24 기준", "삼성전자 · 005930 · −2,798억", "환율 미제공 · 원화로만 표시", "출처: 네이버 증권 ·"):
            self.assertIn(part, text)
        self.assertNotIn("HK$", text)

    def test_share_card_marks_todays_market_flow_as_provisional_until_the_day_is_settled(self):
        """종목별 자료가 아직 전날 것이면 오늘의 코스피 전체 순매수는 바뀌는 중이다: '잠정'과 받은 시각을 적는다. 다 바뀐 뒤와 쉬는 날엔 날짜만."""
        self.investors = {"at": NOW, "status": "ready", "days": 90, "source_url": "https://opendart.fss.or.kr/", "managers": [], "events": []}
        page = self.page
        settled = self.flow_data()
        rows = [{**r, "date": "20261123"} for r in settled["foreign"]["rows"]]
        live = {**settled, "foreign": {**settled["foreign"], "date": "20261123", "rows": rows}, "updated": {"quotes": "2026-11-24T10:31:05+09:00"}}
        expected = (
            ("ko", "코스피 전체 외국인 순매수(잠정) · −$178.4M · −2,408억 · 2026-11-24 10:31 KST", "2026-11-23 기준", "코스피 전체 외국인 순매수 · −$178.4M · −2,408억 · 2026-11-24 · "),
            ("en", "Foreign net buying, all KOSPI (provisional) · −$178.4M · −₩240.8bn · 2026-11-24 10:31 KST", "As of 2026-11-23", "Foreign net buying, all KOSPI · −$178.4M · −₩240.8bn · 2026-11-24 · "),
            ("zh", "KOSPI 全市场外资净买入（暂定） · −$178.4M · −₩240.8bn · 2026-11-24 10:31 KST", "截至 2026-11-23", "KOSPI 全市场外资净买入 · −$178.4M · −₩240.8bn · 2026-11-24 · "))
        for lang, early, day, final in expected:
            with self.subTest(lang=lang):
                self.data = live
                page.goto(SITE + f"investors.html?lang={lang}&ccy=usd")
                _, text, _ = self.card_open()
                self.assertIn(early, text)
                self.assertIn(day, text)
                for data in (settled, {**live, "now": "2026-11-25T09:00:00+09:00"}):
                    self.data = data
                    page.goto(SITE + f"investors.html?lang={lang}&ccy=usd")
                    _, text, _ = self.card_open()
                    self.assertIn(final, text)
                    self.assertNotRegex(text, "잠정|provisional|暂定")

    def test_share_card_shows_dashes_for_missing_values_and_retries_after_a_failure(self):
        self.investors = {"at": NOW, "status": "ready", "days": 90, "source_url": "https://opendart.fss.or.kr/", "managers": [], "events": []}
        self.data = {**DATA, "indices": []}  # 수급 자료가 없다
        page = self.page
        page.goto(SITE + "investors.html?lang=en&ccy=usd")
        page.locator(".sc-make").click()
        page.get_by_text("Could not create the card.", exact=False).wait_for()
        self.assertFalse(page.locator("#shareCard .sc-save").is_visible())
        self.data = {**DATA, "indices": [], "flows": [{"market": "KOSPI", "date": "2026-11-24", "foreign": None}], "foreign": None}
        page.locator("#shareCard").get_by_role("button", name="Retry").click()
        _, text, name = self.card_read()
        self.assertEqual(name, "workersterminal-flows-2026-11-24.png")
        self.assertIn("KOSPI index · — · — · —", text)
        self.assertIn("Foreign net buying, all KOSPI · — · 2026-11-24", text)
        self.assertIn("Samsung Electronics · 005930 · — · — · — · — over 20 sessions", text)
        self.assertIn("1 · — · — · 2 · — · —", text)
        self.assertNotRegex(text, r"NaN|undefined|null|\$")
        # 창 안쪽 여백을 눌러도 닫히지 않고, 바깥을 누르면 닫힌다
        box = page.locator("#shareCard").bounding_box()
        page.mouse.click(box["x"] + 4, box["y"] + 4)
        self.assertTrue(page.locator("#shareCard").is_visible())
        page.mouse.click(5, 5)
        self.assertFalse(page.locator("#shareCard").is_visible())

    def test_share_card_on_stock_page_draws_flow_bars_and_ownership(self):
        days = [{"date": f"202611{d:02d}", "net": n, "hold": 46.0 + i / 100} for i, (d, n) in enumerate(((18, 120.0), (19, -950.0), (20, 300.0), (23, 0.0), (24, 151.0)))]
        self.stock = {**STOCK, "fx_rates": self.FX_RATES, "status": "CLOSE", "flows": days,
                      "indices": [{"key": "KOSPI", "name": "코스피", "value": 5177.8, "change_pct": -1.16, "as_of": NOW, "status": "OPEN", "source": None}]}
        page = self.page
        page.goto(SITE + "stock.html?code=017670&lang=en&ccy=hkd")
        page.get_by_role("button", name="Create share card").wait_for()
        size, text, name = self.card_open()
        self.assertEqual((size, name), (["image/png", 2160, 2700], "workersterminal-flows-2026-11-24.png"))
        for part in ("017670 · KOSPI · As of 2026-11-24 · SK Telecom · Foreign Flows", "HK$393.53 · −0.74% · ₩66,900 · 2026-11-24 close",
                     "KOSPI index · 5,177.80 · −1.16% · 2026-11-24 16:00 KST", "+HK$88.8M · +₩15.1bn", "−HK$86.5M", "35.00% · −0.31%p over 20 sessions",
                     "Foreign net buying, last 5 sessions", "+HK$176.5M · −HK$558.8M · 2026-11-18 · 2026-11-24", "46.00% · 46.04%", "FX HKD/KRW 170.00", "Source: Naver Finance ·"):
            self.assertIn(part, text)
        # 언어를 바꾸면(중국어 번역표가 늦게 와도) 그림도 그 언어로
        page.evaluate("setLanguage('zh')")
        page.wait_for_function("document.querySelector('#shareCard .sc-img').alt.includes('SK 电讯 外资流向') || document.querySelector('#shareCard .sc-img').alt.includes('外资流向')")
        self.assertIn("近 5 个交易日外资净买入", self.card_read()[1])
        # 수급·지수가 아직 없는 종목
        self.stock = {k: v for k, v in STOCK.items() if k not in ("flows", "net", "net5", "hold", "hold_chg20", "change_pct")}
        page.goto(SITE + "stock.html?code=017670&lang=en&ccy=krw")
        _, text, _ = self.card_open()
        self.assertIn("Foreign net buy (1D) · — · Foreign net buy (5D) · — · Foreign-owned · — · — over 20 sessions", text)
        self.assertIn("KOSPI index · — · — · —", text)
        self.assertNotRegex(text, r"NaN|undefined|null")

    def test_share_card_bar_labels_sit_on_their_own_bar_inside_the_margins(self):
        """가장 큰 날의 금액은 제 막대 가운데에 적는다(옆 막대 값으로 읽히지 않게). 끝 막대라 여백을 넘을 때만 안쪽으로 민다."""
        nets = [10.0, 300.0, *[-20.0] * 17, -950.0]
        self.stock = {**STOCK, "fx_rates": self.FX_RATES, "flows": [{"date": f"202611{i + 1:02d}", "net": n, "hold": 46.0} for i, n in enumerate(nets)]}
        page = self.page
        page.add_init_script("""const draw = CanvasRenderingContext2D.prototype.fillText; window.drawn = {};
          CanvasRenderingContext2D.prototype.fillText = function (s, x, y) { window.drawn[s] = [this.textAlign, x, this.measureText(s).width]; draw.call(this, s, x, y); };""")
        page.goto(SITE + "stock.html?code=017670&lang=en&ccy=hkd")
        self.card_open()
        align, x, width = page.evaluate("window.drawn['+HK$176.5M']")
        self.assertEqual((align, round(x, 1)), ("center", 142.2))  # 왼쪽 여백 72 + 막대 1.5칸 × 936/20
        align, x, width = page.evaluate("window.drawn['−HK$558.8M']")
        self.assertEqual(align, "center")
        self.assertAlmostEqual(x + width / 2, 1008, delta=0.5)     # 오른쪽 여백에 딱 맞춘다

    def test_share_card_is_left_out_of_the_toss_mini_app(self):
        """토스 안에서는 그림을 내려받을 수 없어 버튼도 파일도 두지 않는다(toss/scripts/bundle-web.mjs가 부르는 줄을 뺀다)."""
        page = self.page
        page.add_init_script("window.PT_TOSS = true")
        page.route("**/share-card.js*", lambda route: route.abort())
        page.goto(SITE + "stock.html?code=017670&lang=ko")
        page.locator("#stKey .tr").first.wait_for()
        self.assertTrue(page.get_by_role("button", name="관심에 추가").is_visible())
        self.assertEqual(page.locator(".sc-make").count(), 0)
        line = re.search(r'<script src="share-card\.js"></script>\n', (WEB / "stock.html").read_text(encoding="utf-8"))[0]
        self.assertIn(f".replace('{line.strip()}\\n', '')", (WEB.parent / "toss/scripts/bundle-web.mjs").read_text(encoding="utf-8"))

    def test_share_card_image_copy_appears_only_where_the_browser_allows_it(self):
        self.stock = {**STOCK, "fx_rates": self.FX_RATES}
        page = self.page
        page.goto(SITE + "stock.html?code=017670&lang=ko")  # http 주소: 브라우저가 이미지 복사를 막는다
        self.card_open()
        self.assertFalse(page.get_by_role("button", name="이미지 복사").is_visible())
        self.assertTrue(page.get_by_role("link", name="PNG 다운로드").is_visible())
        # https에서는 복사 버튼이 보이고 PNG가 클립보드로 간다(시험에선 실제 클립보드를 건드리지 않는다)
        page.add_init_script("if (navigator.clipboard) navigator.clipboard.write = async items => { if (window.copyFails) throw new Error('no'); window.copied = items; }")
        with patch.object(sys.modules[__name__], "SITE", SITE.replace("http://", "https://")):
            page.goto(SITE + "stock.html?code=017670&lang=ko")
            self.card_open()
            page.get_by_role("button", name="이미지 복사").click()
            page.get_by_text("이미지를 복사했습니다").wait_for()
            self.assertEqual(page.evaluate("""async () => { const b = await window.copied[0].getType('image/png'), i = await createImageBitmap(b);
              return [window.copied.length, b.type, i.width, i.height]; }"""), [1, "image/png", 2160, 2700])
            page.evaluate("window.copyFails = true")
            page.get_by_role("button", name="이미지 복사").click()
            page.get_by_text("이미지를 복사하지 못했습니다", exact=False).wait_for()

    def test_screener_drops_a_saved_rate_when_fresh_list_has_none_and_stock_page_follows_other_tabs(self):
        self.screener = self.SCREENER_ROWS
        page = self.page
        page.goto(SITE + "screener.html?lang=en")
        page.get_by_text("6 matches", exact=False).wait_for()
        self.assertIn("≈ $", page.locator("#screenRows").inner_text())
        self.screener = {k: v for k, v in self.SCREENER_ROWS.items() if k != "fx"}  # 저장본엔 환율이 있고, 새 목록엔 없다
        page.reload()
        page.wait_for_function("document.querySelector('.ccy-fx').innerText.includes('unavailable')")
        self.assertNotIn("$", page.locator("#screenRows").inner_text())
        # 종목 화면: 다른 탭에서 관심을 바꾸면 버튼이 따라 바뀐다(storage 이벤트)
        page.goto(SITE + "stock.html?code=017670&lang=en")
        page.get_by_role("button", name="Add to watchlist").wait_for()
        other = page.context.new_page()
        other.goto(SITE + "stock.html?code=017670&lang=en")
        other.get_by_role("button", name="Add to watchlist").click()
        page.get_by_role("button", name="On watchlist").wait_for()
        other.close()

    def test_top_search_opens_stock_page_and_watch_button_is_separate(self):
        self.page.route("**/api/search?*", lambda r: r.fulfill(json=[
            {"code": "017670", "name": "SK텔레콤", "name_en": "SK Telecom", "market": "KOSPI", "nation": "KOR"}]))
        page = self.page
        page.goto(SITE + "?view=terminal&lang=en")
        search = page.locator("#q")
        search.fill("SK Tele")
        row = page.locator("#qResults li.has-watch").filter(has_text="SK Telecom")
        row.wait_for()
        toggle = row.get_by_role("button", name="Add SK Telecom to watchlist")
        self.assertEqual(toggle.inner_text(), "+ Watch")
        toggle.click()
        self.assertIn("SK Telecom added to your watchlist", page.locator("#ptToast").inner_text())
        self.assertEqual(row.locator(".watch-toggle").inner_text(), "Watching")
        self.assertIn("view=terminal", page.url)  # 관심 버튼은 페이지를 옮기지 않는다
        self.assertTrue(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1')).some(x => x.code === '017670')"))
        row.locator(".watch-toggle").click()
        self.assertIn("removed", page.locator("#ptToast").inner_text())
        search.press("Enter")  # Enter = 첫 줄 고르기 → 종목 화면
        page.wait_for_url("**/stock.html?code=017670")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1') || '[]').length"), 0)

    def test_essentials_shows_key_filings_under_foreign_and_hero_link_jumps_there(self):
        filing = {"rcept_no": "1", "date": "20261124", "corp": "POSCO홀딩스", "corp_en": "POSCO Holdings", "code": "005490", "kind": "buyback",
                  "kind_ko": "자사주", "kind_en": "Buyback", "title": "자기주식취득결정", "summary_ko": "자사주 매입", "summary_en": "Buys back ₩250bn",
                  "by": "ai", "url": "https://dart.fss.or.kr/x"}
        self.data = {**DATA, "filings": {"at": NOW, "items": [filing]},
                     "foreign": {"date": "20261124", "rows": [{"code": "000660", "name": "SK하이닉스", "name_en": "SK hynix", "net": 100.0,
                                                               "net5": 200.0, "hold": 49.5, "hold_chg20": 0.82, "limit_rate": None}]}}
        page = self.page
        page.add_init_script('localStorage.setItem("pt.dashView", "core"); sessionStorage.removeItem("pt.terminal")')
        page.goto(SITE + "?lang=en")
        link = page.locator("a.lp-filings")
        link.wait_for()
        self.assertEqual(page.locator("dialog[open]").count(), 0)
        cta = page.locator("#lpOpen")
        self.assertTrue(cta.evaluate("b => { const r = b.getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return e === b || b.contains(e); }"))
        link.click()
        page.wait_for_function("!document.documentElement.classList.contains('landing-on')")
        self.assertTrue(page.evaluate("document.documentElement.classList.contains('dash-core')"))
        order = page.evaluate("[...document.querySelectorAll('#board .col-a > .panel')].filter(p => p.offsetHeight).map(p => p.id)")
        self.assertEqual(order[order.index("foreign") + 1] if "foreign" in order else order[-1], "filings")
        page.wait_for_function("document.querySelector('#filings').classList.contains('row-flash')")
        self.assertIn("#filings", page.url)
        page.wait_for_function("(() => { const r = document.querySelector('#filings').getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight - 80; })()")
        # 휴대폰: 뉴스 탭의 '공시'로 바로
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "?view=about&lang=en")
        page.locator("a.lp-filings").click()
        page.wait_for_function("document.querySelector('#m .m-fil.row-flash')")
        self.assertTrue(page.locator("#m .m-fil").first.is_visible())

    def test_stock_page_watchlist_button_dedupes_filings_and_asks_about_the_stock(self):
        self.chat_status = {"enabled": True, "configured": True}
        old = STOCK["filings"][0]
        new = {**old, "rcept_no": "2", "date": "20261120", "url": "https://dart.fss.or.kr/y"}
        self.stock = {**STOCK, "filings": [new, old]}
        page = self.page
        page.goto(SITE + "stock.html?code=017670&lang=en")
        page.locator("#stKey .tr").first.wait_for()
        self.assertEqual(page.locator("#stRecent .rc-fl").count(), 1)
        self.assertEqual(page.locator("#stFilT").inner_text(), "Earlier filings")
        self.assertEqual(page.locator("#stFil li").count(), 1)
        self.assertEqual(page.locator("#stFil a").first.get_attribute("href"), "https://dart.fss.or.kr/x")

        add = page.get_by_role("button", name="Add to watchlist")
        add.click()
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1'))"),
                         [{"code": "017670", "name": "SK텔레콤", "name_en": "SK Telecom", "market": "KOSPI"}])
        self.assertEqual(page.get_by_role("link", name="View watchlist").get_attribute("href"), "./?view=watchlist")
        page.get_by_role("button", name="On watchlist").click()
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('pt.watch.v1'))"), [])

        page.locator(".ask-launch").click()
        samples = page.locator(".ask-examples button").all_inner_texts()
        self.assertEqual(samples[0], "Summarize foreign investor flows and recent filings for SK Telecom (017670)")
        self.assertEqual(len(samples), 2)

        self.stock = {**STOCK, "filings": [new]}  # 위 칸에 다 보이면 아래 목록은 숨긴다
        page.goto(SITE + "stock.html?code=017670&lang=en")
        page.locator("#stKey .tr").first.wait_for()
        self.assertFalse(page.locator("#stFil").is_visible())

    def test_stock_page_broker_targets_split_korean_and_us_brokers(self):
        kr = [{"broker": f"증권{i}", "broker_en": f"Broker {i}", "region": "KR", "target": 80000 + i * 1000, "opinion": "매수",
               "opinion_en": "Buy", "price_then": 60000, "date": f"2026-11-{10 + i:02d}", "title": "리포트 제목",
               "url": f"https://m.stock.naver.com/investment/research/company/{i}"} for i in range(7)]
        us = [{"broker": "골드만삭스", "broker_en": "Goldman Sachs", "region": "US", "target": 90000, "previous": 85000,
               "date": "2026-11-20", "title": "골드만 SKT 목표가 9만원", "title_en": None, "source": "연합뉴스", "source_en": "Yonhap",
               "link": "https://example.org/gs"}]
        self.targets = {"code": "017670", "days": 180, "kr": kr, "us": us, "error": None}
        page = self.page
        page.goto(SITE + "stock.html?code=017670&lang=en")
        page.get_by_role("heading", name="Analyst price targets").wait_for()
        panel = page.locator("#stTargets")
        stats = panel.locator(".tg-stats").inner_text()
        self.assertIn("₩83,875", stats)       # 8개 평균
        self.assertIn("+25.4%", stats)        # 현재가 66,900 대비
        self.assertIn("Korean brokers", panel.inner_text())
        self.assertEqual(panel.locator(".tg-group").first.locator("li:visible").count(), 6)
        panel.get_by_role("button", name="Show all 7").click()
        self.assertEqual(panel.locator(".tg-group").first.locator("li:visible").count(), 7)
        gs = panel.locator(".tg-group").nth(1)
        self.assertIn("Goldman Sachs", gs.inner_text())
        self.assertIn("from ₩85,000", gs.inner_text())
        self.assertEqual(gs.get_by_role("link", name="Yonhap").get_attribute("href"), "https://example.org/gs")
        self.assertEqual(panel.locator(".tg-bar .tg-dot").count(), 8)
        self.assertNotRegex(panel.inner_text(), "[가-힣]")
        page.locator("#languageBtn").click()
        self.assertIn("증권사 목표주가", page.locator("#stTgtT").inner_text())
        self.assertIn("골드만삭스", panel.inner_text())

        self.targets = {"code": "017670", "days": 180, "kr": [], "us": [], "error": None}  # 목표가가 없으면 칸을 숨긴다
        page.goto(SITE + "stock.html?code=017670&lang=en")
        page.locator("#stKey .tr").first.wait_for()
        page.wait_for_timeout(300)
        self.assertFalse(panel.is_visible())

    def test_dashboard_kospi_outlook_on_desktop_and_mobile(self):
        item = {"broker": "모건스탠리", "broker_en": "Morgan Stanley", "region": "US", "target": 3000, "low": None, "horizon": "2027년 말",
                "scenario": "bull", "date": "2026-11-20", "title": "모건스탠리 코스피 3000", "source": "연합뉴스", "source_en": "Yonhap",
                "title_en": "Morgan Stanley sees KOSPI at 3,000", "link": "https://example.org/ms"}
        band = {**item, "broker": "키움증권", "broker_en": "Kiwoom Securities", "region": "KR", "target": 2900, "low": 2400,
                "horizon": "내년 상반기", "scenario": None, "source_en": None, "title_en": None, "link": "https://example.org/kw"}
        self.data = {**DATA, "kospi_targets": {"at": NOW, "days": 120, "items": [band, item]}}
        page = self.page
        page.goto(SITE + "?lang=en")
        panel = page.locator("#kospiTgt")
        panel.get_by_role("heading", name="KOSPI outlook").wait_for()
        text = panel.inner_text()
        self.assertIn("2,950", text)         # 중간값
        self.assertIn("+18.0%", text)        # 지금 2,500 대비
        self.assertIn("2,400–2,900", text)
        self.assertIn("end-2027", text)
        self.assertIn("1H next year", text)
        self.assertIn("Bull case", text)
        self.assertNotRegex(text, "[가-힣]")
        self.assertEqual(panel.get_by_role("link", name="Article").get_attribute("title"), "Korean-language article")
        page.set_viewport_size({"width": 390, "height": 800})
        page.evaluate("mChip.market = 'idx'; mGo('market')")
        card = page.locator(".m-tg")
        card.wait_for()
        self.assertIn("Morgan Stanley", card.inner_text())
        page.evaluate("render({...DATA, kospi_targets: null})")
        self.assertFalse(panel.is_visible())
        self.assertEqual(page.locator(".m-tg").count(), 0)

    def test_portfolio_demo_tabs_then_create_flow_saves_only_in_browser(self):
        page, tracked = self.page, []
        page.set_viewport_size({"width": 360, "height": 800})
        self.demo = TRACKED
        news = {"items": [{"codes": ["005930"], "kind": "filing", "title": "분기보고서 (2026.09)", "title_en": "Quarterly report (Sep 2026)",
                           "label": "분기보고서", "label_en": "Quarterly report", "summary": "한국어 요약", "summary_en": None,
                           "url": "https://dart.fss.or.kr/x", "at": "2026-11-24T18:00:00+09:00"},
                          {"codes": ["AAPL.O"], "kind": "news", "title": "Apple news", "source": "Wire",
                           "url": "https://example.org/apple", "at": "2026-11-24T09:00:00+09:00"}]}
        news_urls = []
        page.route("**/api/portfolio/news?*", lambda r: (news_urls.append(r.request.url), r.fulfill(json=news)))
        page.route("**/api/search?*", lambda r: r.fulfill(json=[{"code": "JPM", "name": "JP모건", "name_en": "JPMorgan Chase", "nation": "USA"}]))
        page.route("**/api/quotes?*", lambda r: r.fulfill(json=[{"code": "JPM", "price": 300.5}]))

        def track(route):
            tracked.append(route.request.post_data_json)
            route.fulfill(json={**TRACKED, "holdings": [holding("JPM", "JP모건", "JPMorgan Chase", None, "USA", 300.5, 130.0)]})
        page.route("**/api/portfolio/track", track)

        page.goto(SITE + "portfolio.html?lang=en")
        page.get_by_role("heading", name="Demo portfolio").wait_for()
        stats = page.locator("#pfStats")
        stats.get_by_text("US$130").wait_for()
        self.assertIn("Annualised (IRR)", stats.inner_text())
        self.assertEqual(page.locator("#pfChart svg .pf-layer").count(), 2)
        self.assertEqual(page.locator("#pfTable tbody tr").count(), 2)
        page.get_by_role("tab", name="Returns").click()
        returns = page.get_by_role("tabpanel", name="Returns")
        returns.get_by_role("heading", name="Detailed Returns").wait_for()
        self.assertIn("Not included", returns.inner_text())
        page.get_by_role("tab", name="Updates").click()
        page.get_by_role("link", name="Apple news").wait_for()
        self.assertIn("lang=en", news_urls[-1])
        page.get_by_role("link", name="Quarterly report (Sep 2026)").wait_for()
        self.assertNotRegex(page.locator("#updates").inner_text(), "[가-힣]")  # 영어 요약이 없으면 한국어 요약도 숨긴다
        page.get_by_role("button", name="Filings").click()
        self.assertEqual(page.locator(".pf-feed li").count(), 1)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

        page.get_by_role("link", name="Create my portfolio").click()
        page.get_by_role("heading", name="Add all your current holdings").wait_for()
        page.get_by_placeholder("Search for a company or ticker").fill("JPM")
        page.get_by_role("button", name="JPMorgan Chase").click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("heading", name="Add your holding details").wait_for()
        page.locator('[placeholder="300.50"]').wait_for()  # 지금 시세를 평균가 자리표시로
        save = page.get_by_role("button", name="Create portfolio")
        self.assertTrue(save.is_disabled())
        page.get_by_label("JPMorgan Chase · shares").fill("2.5")
        page.get_by_label("JPMorgan Chase · average price (USD)").fill("250")
        page.get_by_label("JPMorgan Chase · purchase date").fill("2025-03-04")
        save.click()
        page.get_by_role("heading", name="My portfolio").wait_for()
        self.assertEqual(tracked[-1], {"lots": [{"code": "JPM", "shares": 2.5, "price": 250, "date": "2025-03-04"}]})
        saved = json.loads(page.evaluate("localStorage.getItem('pt.portfolio')"))
        self.assertEqual(saved["lots"][0]["name_en"], "JPMorgan Chase")
        self.assertIn("JPM", page.locator("#pfTable").inner_text())
        # 다른 화면에 갔다가 메뉴로 돌아와도 내 포트폴리오 그대로. 데모는 고를 때만 보이고, 그 뒤에 돌아와도 다시 내 것
        mine, demo = page.get_by_role("heading", name="My portfolio"), page.get_by_role("heading", name="Demo portfolio")
        menu = page.locator('.ws-links a[data-view="portfolio"]')
        page.locator('.ws-links a[data-view="discover"]').click()
        page.wait_for_url("**/discover.html*")
        menu.click()
        mine.wait_for()
        self.assertTrue(page.url.endswith("/portfolio.html"))
        page.locator("#pfPick").select_option("demo")
        page.wait_for_url("**/portfolio.html?p=demo")
        demo.wait_for()
        menu.click()
        mine.wait_for()
        page.evaluate("localStorage.removeItem('pt.portfolio')")  # 지우면 데모
        page.reload()
        demo.wait_for()

    def test_portfolio_mixed_request_results_and_changing_basket_invalidates_output(self):
        page, runs = self.page, []
        page.set_viewport_size({"width": 320, "height": 740})
        def simulate(route):
            request = route.request.post_data_json
            runs.append(request)
            route.fulfill(json={"currency": "USD", "requested_from": request["start"], "requested_to": request["end"],
                                "return_pct": 5.0, "drawdown_pct": -1.5,
                                "curve": [{"date": "2025-01-03", "return_pct": 0}, {"date": "2025-01-08", "return_pct": 5}],
                                "holdings": [{"code": h["code"], "weight_pct": h["weight_bps"] / 100, "return_pct": 5} for h in request["holdings"]]})
        page.route("**/api/portfolio/backtest", simulate)
        page.route("**/api/search?*", lambda r: r.fulfill(json=[{"code": "JPM", "name": "JP모건", "name_en": "JPMorgan Chase", "nation": "USA"}]))
        page.goto(SITE + "basket.html?lang=en")
        page.get_by_role("tab", name="Holdings").focus()
        page.keyboard.press("ArrowRight")
        page.get_by_role("heading", name="No backtest yet").wait_for()
        page.keyboard.press("End")
        page.get_by_role("tabpanel", name="Methodology").wait_for()
        page.keyboard.press("Home")
        page.get_by_label("Start date").fill("2025-01-01")
        page.get_by_label("End date").fill("2025-01-10")
        run = page.get_by_role("button", name="Run portfolio backtest")
        run.click()
        out = page.locator("#basketResult")
        out.get_by_role("heading", name="Portfolio performance").wait_for()
        self.assertEqual(runs[0]["holdings"], [{"code": "005930", "weight_bps": 5000}, {"code": "AAPL.O", "weight_bps": 5000}])
        self.assertIn("2025-01-03 — 2025-01-08", out.inner_text())
        self.assertIn("-1.50%", out.inner_text())
        self.assertEqual(page.get_by_role("tab", name="Returns").get_attribute("aria-selected"), "true")
        page.get_by_role("tab", name="Holdings").click()
        page.get_by_role("button", name="Remove Apple").click()
        self.assertFalse(out.is_visible())
        run.click()
        self.assertIn("100%", page.locator("#basketMessage").inner_text())
        page.get_by_label("Add a Korean or US stock").fill("JPM")
        page.get_by_role("button", name="JPMorgan Chase").click()
        run.click()
        out.wait_for()
        self.assertEqual(runs[-1]["holdings"][-1], {"code": "JPM", "weight_bps": 5000})
        page.get_by_role("tab", name="Holdings").click()
        page.get_by_role("button", name="Korea", exact=True).click()
        page.route("**/api/portfolio/backtest", lambda r: r.fulfill(status=422, json={"error": "insufficient_history"}))
        run.click()
        page.get_by_text("Insufficient common history", exact=False).wait_for()
        self.assertFalse(out.is_visible())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_backtest_selects_stock_and_renders_comparison_on_mobile(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 800})
        searches, runs = [], []

        def search(route):
            searches.append(parse_qs(urlsplit(route.request.url).query))
            route.fulfill(json=[{"name": "애플", "name_en": "Apple", "code": "AAPL.O", "nation": "USA"}])

        def run(route):
            runs.append(parse_qs(urlsplit(route.request.url).query))
            if len(runs) == 2:
                route.fulfill(status=422, json={"error": "not_enough_history"})
                return
            route.fulfill(json={"sessions": 40, "matched": 38, "trades": 12, "return_pct": 6.5, "benchmark_pct": 1.2,
                                "win_pct": 50, "avg_pct": 0.5, "drawdown_pct": -3,
                                "curve": [{"date": "2026-11-24", "strategy_pct": 6.5, "benchmark_pct": 1.2}],
                                "recent": [{"date": "2026-11-24", "us_date": "2026-11-23", "signal_pct": -2, "return_pct": 0.5}]})

        page.route("**/api/search?*", search)
        page.route("**/api/backtest?*", run)
        page.goto(SITE + "?lang=en")
        page.locator("#m").get_by_role("link", name="Backtest").click()
        explainer = page.locator("#btExplainer")
        self.assertTrue(explainer.is_visible())
        self.assertTrue(explainer.evaluate("(dialog) => dialog.open"))
        self.assertIn("Turn a US move into a next-session Korea strategy", explainer.inner_text())
        self.assertEqual(explainer.locator("svg").count(), 3)
        self.assertEqual(page.locator("body").evaluate("e => e.scrollWidth"), 360)
        page.get_by_role("button", name="Start setting up").click()
        self.assertFalse(explainer.evaluate("(dialog) => dialog.open"))
        page.wait_for_function("localStorage.getItem('pt.backtest.explainer.seen') === '1'")
        self.assertEqual(page.evaluate("localStorage.getItem('pt.backtest.explainer.seen')"), "1")
        page.get_by_role("button", name="How this backtest works").click()
        self.assertTrue(explainer.evaluate("(dialog) => dialog.open"))
        page.get_by_role("button", name="Close").click()
        page.get_by_role("button", name="Tesla → Hyundai Motor").click()
        page.get_by_label("US stock · signal").fill("AAPL")
        page.get_by_role("button", name="Apple").click()
        page.get_by_label("US signal", exact=True).select_option("down")
        page.get_by_label("Minimum move (%)").fill("1.25")
        page.get_by_label("Round-trip cost (%)").fill("0.35")
        page.get_by_role("button", name="Run backtest").click()
        output = page.locator("#btOutput")
        output.get_by_role("heading", name="Apple → Hyundai Motor").wait_for()
        self.assertEqual(searches, [{"q": ["AAPL"], "nation": ["USA"]}])
        self.assertEqual(runs, [{"kr": ["005380"], "us": ["AAPL.O"], "days": ["180"], "direction": ["down"],
                                 "threshold_bps": ["125"], "cost_bps": ["35"]}])
        self.assertIn("Fewer than 20 trades", output.inner_text())
        self.assertIn("+6.50%", output.inner_text())
        self.assertIn("+1.20%", output.inner_text())
        self.assertIn("2026-11-23", output.get_by_role("table").inner_text())
        self.assertTrue(output.locator(".bt-strategy-line").is_visible())
        self.assertEqual(page.locator("body").evaluate("e => e.scrollWidth"), 360)

        page.route("**/api/backtest?*", lambda route: route.fulfill(json={
            "sessions": 40, "matched": 38, "trades": 25, "return_pct": 6.5, "benchmark_pct": 1.2,
            "win_pct": 50, "avg_pct": 0.5, "drawdown_pct": -3,
            "curve": [{"date": "2026-11-24", "strategy_pct": 6.5, "benchmark_pct": 1.2}], "recent": [],
            "annual": [{"from": "2026-01-01", "to": "2026-11-24", "return_pct": 6.5, "benchmark_pct": 1.2, "trades": 25}],
            "training": {"from": "2026-01-01", "to": "2026-08-01", "return_pct": 4, "benchmark_pct": 1, "trades": 17},
            "holdout": {"from": "2026-08-02", "to": "2026-11-24", "return_pct": 2, "benchmark_pct": 0.2, "trades": 8}}))
        page.get_by_role("button", name="Run backtest").click()
        page.get_by_text("Backtest complete.", exact=True).wait_for()
        self.assertNotIn("null", output.inner_text())
        self.assertIn("Annual performance", output.inner_text())
        self.assertIn("not independent out-of-sample validation", output.inner_text())
        page.unroute("**/api/backtest?*")
        page.route("**/api/backtest?*", run)
        page.get_by_role("button", name="Run backtest").click()
        page.get_by_text("Not enough matching sessions", exact=False).wait_for()
        self.assertFalse(page.locator("#btResults").is_visible())
        page.reload()
        self.assertFalse(page.locator("#btExplainer").evaluate("(dialog) => dialog.open"))

    def test_onchain_page_in_both_languages_and_failure(self):
        page = self.page
        page.goto(SITE + "onchain.html")
        korea = page.locator("#onchainKoreaRows li")
        korea.first.wait_for()
        self.assertIn("186,235원", korea.inner_text())
        trend = page.locator("#onchainTrends")
        self.assertTrue(trend.is_visible())
        self.assertEqual(trend.locator("svg").first.locator("polyline").count(), 4)
        self.assertEqual(trend.locator("svg").count(), 3)
        self.assertIn("미결제약정 $100.0K → $110.0K", trend.inner_text())
        self.assertIn("+10.0%", trend.inner_text())
        self.assertIn("+1.0 퍼센트포인트", trend.inner_text())
        spillover = page.locator("#onchainSpillover")
        self.assertTrue(spillover.is_visible())
        self.assertIn("코인 충격 → 주식 DEX 포지션", spillover.inner_text())
        self.assertIn("BTC·ETH 롱 보유", spillover.inner_text())
        self.assertIn("-12.0%", spillover.inner_text())
        self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))
        page.set_viewport_size({"width": 390, "height": 800})
        self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))
        self.assertIn("+0.02%", korea.inner_text())
        self.assertIn("숏 쏠림", korea.inner_text())
        self.assertEqual(korea.get_by_role("link", name="삼성전자").get_attribute("href"), "stock.html?code=005930")
        self.assertIn("롱 쏠림", page.locator("#onchainUsRows").inner_text())
        self.assertEqual(page.locator(".tb-nav a[aria-current=page]").inner_text(), "온체인")
        page.get_by_role("button", name="EN").click()
        self.assertIn("Samsung Electronics", korea.inner_text())
        self.assertIn("Crypto shocks → stock DEX positions", spillover.inner_text())
        self.assertIn("+10.0%", trend.inner_text())
        self.assertIn("+1.0 percentage points", trend.inner_text())
        self.assertIn("since the close", korea.inner_text())

        self.onchain = None
        page.goto(SITE + "onchain.html?lang=en")
        page.get_by_role("button", name="Retry").wait_for()
        self.assertIn("Could not load on-chain data.", page.locator("#onchainStatus").inner_text())
        self.assertFalse(page.locator("#onchainKorea").is_visible())

    def test_onchain_page_starts_with_how_far_prices_moved_after_the_kospi_close(self):
        """온체인 화면을 열면 맨 위에서 '코스피 마감 이후 가격'이 먼저, 가장 크게 보인다: 마감 값 → 지금 온체인 값과 그 차이."""
        spark = [800.0, 790.0, 753.6]
        rows = [onchain_row("KR200", "코스피200", "KOSPI 200", price=753.6, change_pct=-2.7, krx_close=786.79, krx_status="CLOSE",
                            krx_as_of="2026-12-30T20:15:00+09:00", gap_pct=-4.22, spark=spark),
                onchain_row("SMSN", "삼성전자", "Samsung Electronics", price=125.0, change_pct=-3.8, code="005930", krx_close=176500,
                            krx_status="CLOSE", krx_as_of="2026-12-30T20:20:24+09:00", krw=164925, gap_pct=-6.56, spark=[140.0, 130.0, 125.0]),
                onchain_row("EWY", "한국 ETF (EWY)", "Korea ETF (EWY)", price=120.15, change_pct=3.1)]
        self.onchain = {**ONCHAIN, "korea": rows}
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(SITE + "onchain.html")
        cards = page.locator("#onchainKoreaRows li")
        cards.first.wait_for()
        text = lambda i: " ".join(cards.nth(i).inner_text().split())
        # 첫 칸이고, 화면을 내리지 않아도 지수와 첫 종목이 보인다
        self.assertEqual(page.locator("main > .panel:visible").first.get_attribute("id"), "onchainKorea")
        self.assertEqual(page.locator("#afterTitle").inner_text(), "코스피 마감 이후 가격")
        self.assertNotIn("국내 장 밖의 가격", page.locator("main").inner_text())
        self.assertLess(cards.nth(1).locator("strong").bounding_box()["y"], 844 - 80)
        self.assertEqual(page.locator("#onchainKoreaNote").inner_text(), "12월 30일 (수) 마감 가격과, 그 뒤에도 24시간 거래되는 온체인 가격의 차이입니다.")
        self.assertTrue(text(0).startswith("코스피200 -4.22% 마감 대비 마감 786.79 → 753.60"), text(0))  # 지수는 원화가 아니라 포인트
        self.assertTrue(text(1).startswith("삼성전자 -6.56% 마감 대비 마감 176,500원 → 164,925원"), text(1))
        self.assertTrue(text(2).startswith("한국 ETF (EWY) +3.10% 24시간 $120.15"), text(2))         # 견줄 국내 값이 없으면 24시간 변동
        self.assertEqual(text(2).count("24시간"), 1)
        sizes = cards.first.evaluate("el => [...el.querySelectorAll('strong, b, small, span')].map(e => [e.tagName, parseFloat(getComputedStyle(e).fontSize)])")
        self.assertEqual(max(sizes, key=lambda x: x[1])[0], "STRONG")
        # 그래프의 점선은 마감 값이고, 색은 마감보다 높은지로 정한다(48시간 전보다 낮아도 마감보다 높으면 초록)
        level = "el => { const y = (e) => parseFloat(e.getAttribute('y1')), last = el.querySelector('polyline').getAttribute('points').split(' ').at(-1).split(',')[1]; return [y(el.querySelector('line')), parseFloat(last), el.querySelector('.dot').className]; }"
        close, now, dot = cards.first.locator(".spark").evaluate(level)
        self.assertLess(close, now)
        self.assertEqual(dot, "dot down")
        page.evaluate("renderKorea([{...onchain.korea[0], krx_close: 700, gap_pct: 7.66}])")
        close, now, dot = cards.first.locator(".spark").evaluate(level)
        self.assertGreater(close, now)
        self.assertEqual(dot, "dot up")
        # 지수 값을 못 받은 때: 24시간 변동으로 보이되 포인트에 달러 표시를 붙이지 않는다
        page.evaluate("renderKorea([{...onchain.korea[0], krx_close: undefined, krx_status: undefined, gap_pct: undefined}])")
        self.assertTrue(text(0).startswith("코스피200 -2.70% 24시간 753.60"), text(0))
        # 코스피가 열려 있을 때는 국내 현재가와 견준다고 알린다
        page.evaluate("renderKorea(onchain.korea.map(r => ({...r, krx_status: r.krx_status && 'OPEN'})))")
        self.assertIn("지금은 코스피가 열려 있어 국내 현재가와 견줍니다.", page.locator("#onchainKoreaNote").inner_text())
        self.assertIn("국내 현재가 대비 국내 176,500원 → 164,925원", text(1))
        # 마감 뒤 저녁에는 지수는 멈추고 종목만 넥스트레이드에서 거래된다: 칸마다 제 상태대로 적는다
        page.evaluate("renderKorea(onchain.korea.map(r => ({...r, krx_status: r.code ? 'OPEN' : r.krx_status})))")
        self.assertIn("마감 대비 마감 786.79", text(0))
        self.assertIn("국내 현재가 대비 국내 176,500원", text(1))
        self.assertIn("12월 30일 (수) 마감 가격과", page.locator("#onchainKoreaNote").inner_text())
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#afterTitle").inner_text(), "Prices after the KOSPI close")
        self.assertIn("Samsung Electronics -6.56% since the close Closed at ₩176,500 → ₩164,925", text(1))
        page.goto(SITE + "onchain.html?lang=zh")
        page.get_by_role("heading", name="KOSPI 收盘后的价格").wait_for()
        self.assertNotRegex(page.locator("#onchainKoreaFoot").inner_text(), "[A-Za-z]{4}")
        self.assertFalse(page.evaluate("document.documentElement.scrollWidth > innerWidth"))

    def test_research_failure_and_saved_snapshot_fallback(self):
        self.research = None
        page = self.page
        page.goto(SITE + "research.html?lang=en")
        retry = page.get_by_role("button", name="Retry")
        retry.wait_for()
        self.assertIn("Could not load research data.", page.locator("#researchStatus").inner_text())
        self.assertFalse(page.locator("#preliminaryReleaseControls").is_visible())
        self.assertFalse(page.locator("#industryCycleControls").is_visible())

        self.research_snapshot = {**RESEARCH, "industry_exports": None, "industry_cycle": None,
            "filings": {**RESEARCH["filings"], "at": None, "major": [], "returns": []}}
        retry.click()
        page.get_by_text("Filings data is not yet available.").wait_for()
        self.assertIn("saved snapshot", page.locator("#researchStatus").inner_text())
        self.assertIn("The saved snapshot does not include Customs", page.locator("#preliminaryExportsChart").inner_text())
        self.assertIn("The saved snapshot does not include monthly ECOS", page.locator("#industryCycleChart").inner_text())
        page.get_by_role("tab", name="Industry").click()
        self.assertTrue(page.locator("#preliminaryExportSource a").is_visible())
        self.assertTrue(page.locator("#industryCycleSource a").is_visible())
        page.get_by_role("tab", name="Companies").click()
        self.assertEqual(page.get_by_role("link", name="SK Telecom").get_attribute("href"), STOCK["naver"])
        self.assertFalse(page.locator("#researchGroups").is_visible())

    def test_research_trade_direction_amounts_and_source_links(self):
        dataset = WEB.parent / "data" / "research"
        self.research = {**RESEARCH, **{
            key: json.loads((dataset / f"{name}.json").read_text(encoding="utf-8"))
            for key, name in (("trade", "trade"), ("logistics", "logistics"), ("investor_profiles", "investors"))
        }, "refresh": {"freight": {"error": True}, "trade": {"error": False}},
            "ownership": {"005930": {"period": "2026-09", "pct": 19.69, "url": EARNINGS_FILING["url"]}}}
        page = self.page
        page.goto(SITE + "research.html?tab=industry&lang=en")
        trade_map = page.get_by_role("img", name="Arrows showing exports from Korea to trading partners")
        trade_map.wait_for()
        self.assertEqual(trade_map.locator("image").get_attribute("href"), "trade-map-light.svg")
        page.locator("#themeBtn").click()
        page.wait_for_function("document.querySelector('.trade-map image')?.getAttribute('href') === 'trade-map.svg'")
        page.locator("#themeBtn").click()
        page.wait_for_function("document.querySelector('.trade-map image')?.getAttribute('href') === 'trade-map-light.svg'")
        page.get_by_role("combobox", name="Product").select_option("8703")
        self.assertIn("Buses and goods vehicles", page.locator("#tradeProductDescription").inner_text())
        industry = page.get_by_role("tabpanel", name="Industry")
        concentration = industry.locator("#tradeConcentration")
        self.assertIn("44.5%", concentration.inner_text())
        self.assertIn("57.1%", concentration.inner_text())
        self.assertIn("-7.1 pp", concentration.inner_text())
        self.assertIn("United States", concentration.inner_text())
        usa = trade_map.locator('.trade-route[data-partner="842"]')
        country_path = usa.get_attribute("d")
        self.assertGreater(float(usa.get_attribute("stroke-width")),
                           float(trade_map.locator('.trade-route[data-partner="124"]').get_attribute("stroke-width")))
        industry.get_by_role("button", name="Imports").click()
        reversed_path = page.locator('.trade-route[data-partner="842"]').get_attribute("d")
        self.assertEqual(country_path.split()[1], reversed_path.split()[-1])
        self.assertEqual(country_path.split()[-1], reversed_path.split()[1])
        industry.get_by_role("button", name="United States").click()
        self.assertEqual(industry.locator("#tradeDetails h3").inner_text(), "United States")
        self.assertIn("/kg", industry.locator("#tradeDetails").inner_text())
        self.assertTrue(industry.get_by_role("link", name="Korea Customs Service", exact=True).is_visible())
        self.assertTrue(industry.get_by_role("columnheader", name="Transshipment").is_visible())
        self.assertIn("Freight: refresh delayed.", industry.locator("#researchIndustryStatus").inner_text())
        self.assertNotIn("Trade", industry.locator("#researchIndustryStatus").inner_text())

        page.set_viewport_size({"width": 320, "height": 800})
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.locator("#languageBtn").click()
        self.assertIn("운임: 공식 자료 갱신이 지연", page.locator("#researchIndustryStatus").inner_text())
        self.assertEqual(page.locator("#tradeDetails h3").inner_text(), "미국")
        self.assertIn("버스·화물차", page.locator("#tradeProductDescription").inner_text())
        page.get_by_role("tab", name="기업").click()
        panel = page.get_by_role("tabpanel", name="기업")
        self.assertIn("주주환원 이행", panel.inner_text())
        self.assertIn("73,359,314주", panel.inner_text())
        self.assertIn("19.69%", panel.inner_text())
        self.assertEqual(panel.get_by_role("link", name="DART 원문").get_attribute("href"), EARNINGS_FILING["url"])
        self.assertTrue(panel.locator('a[href$="/listing-Info/"]').first.is_visible())

    def test_market_colors_are_green_up_red_down_everywhere_without_toggle(self):
        page = self.page
        page.add_init_script("localStorage.setItem('pt.marketColors', 'korea')")
        page.goto(SITE)
        colors = lambda: page.evaluate("""() => {
            const s = getComputedStyle(document.documentElement);
            return [s.getPropertyValue('--up').trim(), s.getPropertyValue('--down').trim(),
                    s.getPropertyValue('--sentiment-up').trim(), s.getPropertyValue('--heat-up').trim()];
        }""")
        self.assertEqual(colors(), ["#08733f", "#c32c3c", "#d2323e", "#08733f"])
        self.assertEqual(page.locator("#marketTbl .up").first.evaluate("(e) => getComputedStyle(e).color"), "rgb(8, 115, 63)")
        self.assertEqual(page.locator("[data-market-color-toggle], .market-colors").count(), 0)
        page.locator("#themeBtn").click()
        self.assertEqual(colors(), ["#43d698", "#ff6a74", "#ff5c68", "#168859"])
        for path in ("etf.html", "stock.html?code=017670", "groups.html", "guide.html"):
            page.goto(SITE + path)
            self.assertEqual(colors()[:2], ["#43d698", "#ff6a74"])
            self.assertEqual(page.locator("[data-market-color-toggle], .market-colors").count(), 0)
        page.goto(SITE)
        page.locator('[data-dz="sheet"]').click()
        page.locator(".xl-tabs button", has_text="시장").click()
        self.assertEqual(page.locator("#disguise .dz-up").first.evaluate("(e) => getComputedStyle(e).color"), "rgb(8, 115, 63)")
        page.keyboard.press("`")
        page.set_viewport_size({"width": 360, "height": 800})
        page.evaluate("render(DATA)")
        self.assertEqual(page.locator("#m .market-colors, #m [data-market-color-toggle]").count(), 0)

    def test_market_colors_follow_system_dark_unless_theme_is_explicit(self):
        page = self.page
        page.emulate_media(color_scheme="dark")
        page.goto(SITE)
        color = lambda: page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--up').trim()")
        self.assertEqual(color(), "#43d698")
        page.locator("#themeBtn").click()
        self.assertEqual(color(), "#08733f")

    def test_local_ai_chat_sources_and_followup(self):
        self.chat_status = {"enabled": True, "configured": True}
        page = self.page
        page.goto(SITE + "?lang=en")
        page.locator(".ask-launch").click()
        self.assertIn("Don't enter sensitive information", page.locator(".ask-notice").inner_text())
        page.locator(".ask-form textarea").fill("How is Samsung?")
        page.locator(".ask-submit").click()
        self.assertEqual(page.locator(".ask-user").inner_text(), "How is Samsung?")
        sources = page.locator(".ask-sources")
        sources.wait_for()
        self.assertFalse(page.locator(".ask-examples").is_visible())
        self.assertEqual(page.locator(".ask-progress").count(), 0)
        self.assertEqual(page.locator(".ask-text").inner_text(), "Research result More context")
        self.assertEqual(sources.locator("summary").inner_text(), "Sources (2)")
        self.assertFalse(sources.locator("a").first.is_visible())
        self.assertEqual(page.locator(".ask-answer > :last-child").get_attribute("class"), "ask-sources")
        sources.locator("summary").click()
        self.assertTrue(sources.locator("a").first.is_visible())
        self.assertEqual(page.locator(".ask-citations a", has_text="Source").get_attribute("href"), "https://example.org/news")
        self.assertIn("Some web searches failed", page.locator(".ask-warning").inner_text())
        self.assertIn("Stock data provided", page.locator(".ask-answer").inner_text())
        self.assertEqual(sources.locator("a", has_text="Samsung").inner_text(), "Samsung · 2026-11-24 16:00 KST")
        self.assertEqual(sources.locator("a").count(), 2)
        page.locator(".ask-form textarea").fill("What about its valuation?")
        page.locator(".ask-submit").click()
        page.locator(".ask-answer").nth(1).wait_for()
        self.assertEqual(page.locator(".ask-answer").count(), 2)
        self.assertEqual([x["role"] for x in self.chat_requests[-1]["messages"]], ["user", "assistant", "user"])
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator(".ask-submit").inner_text(), "보내기")
        self.assertEqual(page.locator(".ask-answer").count(), 2)
        page.locator(".ask-clear").click()
        self.assertEqual(page.locator(".ask-message").count(), 0)
        self.assertTrue(page.locator(".ask-examples").is_visible())

    def test_ai_chat_on_touch_phone_avoids_keyboard_jump_and_zoom(self):
        self.chat_status = {"enabled": True, "configured": True}
        context = self.browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="ko-KR")
        context.add_init_script(INTRO_SEEN)
        context.add_init_script(ALL_PANELS)
        self.addCleanup(context.close)
        context.route("**/*", self.serve)
        page = context.new_page()
        page.goto(SITE)
        page.locator(".ask-launch").tap()
        textarea = page.locator(".ask-form textarea")
        textarea.wait_for()
        self.assertFalse(textarea.evaluate("el => el === document.activeElement"))
        self.assertEqual(textarea.evaluate("el => getComputedStyle(el).fontSize"), "16px")
        for selector in (".ask-move", ".ask-clear", ".ask-close"):
            box = page.locator(selector).bounding_box()
            self.assertGreaterEqual(min(box["width"], box["height"]), 40, selector)

    def test_local_ai_chat_panel_drags_and_resets(self):
        self.chat_status = {"enabled": True, "configured": True}
        page = self.page
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto(SITE + "?lang=en")
        launcher = page.locator(".ask-launch")
        # 웹 폭에선 위 막대의 검색창 옆, 대화창은 그 아래 오른쪽에서 열린다
        self.assertEqual(launcher.evaluate("el => [el.parentElement.className, el.nextElementSibling.id]"), ["ws-utils", "languageBtn"])
        launcher.click()
        panel = page.locator(".ask-panel")
        start = panel.bounding_box()
        self.assertLessEqual(abs(start["y"] - 72), 1)
        self.assertLessEqual(abs(start["x"] + start["width"] - 1260), 1)
        title = page.locator(".ask-head h2").bounding_box()
        page.mouse.move(title["x"] + 5, title["y"] + 5)
        page.mouse.down()
        page.mouse.move(title["x"] - 395, title["y"] + 205, steps=4)
        page.mouse.up()
        moved = panel.bounding_box()
        self.assertIn("moved", panel.get_attribute("class"))
        self.assertAlmostEqual(moved["x"], start["x"] - 400, delta=2)
        self.assertAlmostEqual(moved["y"], start["y"] + 200, delta=2)
        page.mouse.move(title["x"] - 395, title["y"] + 205)
        page.mouse.down()
        page.mouse.move(-500, -500, steps=4)
        page.mouse.up()
        self.assertEqual((panel.bounding_box()["x"], panel.bounding_box()["y"]), (8, 8))
        page.reload()
        page.locator(".ask-launch").click()
        self.assertEqual((panel.bounding_box()["x"], panel.bounding_box()["y"]), (8, 8))
        close = page.locator(".ask-close").bounding_box()
        page.mouse.move(close["x"] + 5, close["y"] + 5)
        page.mouse.down()
        page.mouse.move(close["x"] + 300, close["y"] + 300, steps=4)
        page.mouse.up()
        self.assertTrue(panel.is_visible())
        self.assertEqual((panel.bounding_box()["x"], panel.bounding_box()["y"]), (8, 8))
        page.locator(".ask-head h2").dblclick()
        self.assertNotIn("moved", panel.get_attribute("class"))
        self.assertEqual(panel.bounding_box(), start)
        page.locator(".ask-move").focus()
        page.keyboard.press("ArrowLeft")
        self.assertAlmostEqual(panel.bounding_box()["x"], start["x"] - 10, delta=1)
        page.set_viewport_size({"width": 390, "height": 680})
        page.wait_for_function("""() => {
            const rect = document.querySelector('.ask-panel').getBoundingClientRect();
            return rect.left >= 8 && rect.top >= 8 && rect.right <= innerWidth - 8 && rect.bottom <= innerHeight - 8;
        }""")
        self.assertEqual(launcher.evaluate("el => el.parentElement.className"), "ask-widget")  # 휴대폰 폭은 오른쪽 아래 그대로

    def test_local_ai_stream_displays_text_before_completion_and_handles_failure(self):
        self.chat_status = {"enabled": True, "configured": True}
        page = self.page
        page.add_init_script("""(() => {
          const original = window.fetch;
          window.fetch = (url, options) => {
            if (url !== '/api/ask') return original(url, options);
            return Promise.resolve(new Response(new ReadableStream({
              start(controller) {
                window.askPush = event => controller.enqueue(new TextEncoder().encode(JSON.stringify(event) + '\\n'));
                window.askEnd = () => controller.close();
              }
            }), {headers: {'Content-Type': 'application/x-ndjson'}}));
          };
        })()""")
        page.goto(SITE + "?lang=en")
        page.locator(".ask-launch").click()
        page.locator(".ask-form textarea").fill("How is KOSPI?")
        page.locator(".ask-submit").click()
        page.wait_for_function("typeof window.askPush === 'function'")
        page.evaluate("askPush({type: 'text', text: '첫 글자'})")
        page.wait_for_function("document.querySelector('.ask-text').textContent === '첫 글자'")
        self.assertEqual(page.locator(".ask-answer").get_attribute("aria-busy"), "true")
        self.assertTrue(page.locator(".ask-submit").is_disabled())
        page.evaluate("askPush({type: 'error', error: 'incomplete_response'}); askEnd()")
        page.wait_for_function("!document.querySelector('.ask-submit').disabled")
        self.assertEqual(page.locator(".ask-answer").count(), 0)
        self.assertIn("incomplete", page.locator(".ask-status").inner_text())
        self.assertEqual(page.locator(".ask-form textarea").input_value(), "How is KOSPI?")

    def test_local_ai_chat_missing_key(self):
        self.chat_status = {"enabled": True, "configured": False}
        page = self.page
        page.goto(SITE)
        page.locator(".ask-launch").click()
        self.assertIn("API 키", page.locator(".ask-status").inner_text())
        self.assertTrue(page.locator(".ask-submit").is_disabled())

    def test_public_ai_chat_shows_and_spends_the_daily_quota(self):
        self.chat_status = {"enabled": True, "configured": True, "public": True, "limit": 5, "remaining": 1}
        page = self.page
        page.goto(SITE + "?lang=en")
        page.locator(".ask-launch").click()
        self.assertEqual(page.locator(".ask-sub").inner_text(), "Claude Haiku · 1 of 5 questions left today")
        page.locator(".ask-form textarea").fill("How is Samsung?")
        page.locator(".ask-submit").click()
        page.locator(".ask-sources").wait_for()
        self.assertEqual(page.locator(".ask-sub").inner_text(), "Claude Haiku · 0 of 5 questions left today")
        self.assertTrue(page.locator(".ask-form textarea").is_disabled())
        self.assertTrue(page.locator(".ask-submit").is_disabled())
        self.assertTrue(page.locator(".ask-examples button").first.is_disabled())
        self.assertIn("used all 5 questions", page.locator(".ask-status").inner_text())
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator(".ask-sub").inner_text(), "Claude Haiku · 오늘 0/5회 남음")

    def test_primary_insights_and_briefing_share_desktop_top_row(self):
        page = self.page
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        page.goto(SITE)
        for width in (900, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            korea = page.locator("#korea").bounding_box()
            brief = page.locator("#brief").bounding_box()
            self.assertAlmostEqual(korea["y"], brief["y"], delta=1)
            self.assertGreater(brief["x"], korea["x"] + korea["width"])
            self.assertLess(brief["y"], page.locator("#koreaMore").bounding_box()["y"])
        blocks = page.locator("#koreaBody .ki-block")
        self.assertIn("KOSPI in US dollars", blocks.nth(0).inner_text())
        self.assertIn("Not enough matching", blocks.nth(0).inner_text())
        self.assertIn("Foreign flows into KOSPI", blocks.nth(1).inner_text())
        self.assertIn("Collecting flow history", blocks.nth(1).inner_text())
        page.set_viewport_size({"width": 360, "height": 800})
        self.assertTrue(page.locator("#m .m-hero").is_visible())
        self.assertEqual(page.locator("#m .m-korea-more").count(), 0)
        page.locator("#m .m-fullbtn").click()
        self.assertTrue(page.locator("#koreaMore").is_visible())

    def test_highlights_flow_history_and_briefing_inputs(self):
        history = [{"date": f"2026-11-{n:02}", "foreign": n, "observed_at": f"2026-11-{n:02}T14:00:00+09:00"}
                   for n in range(1, 8)]
        basis = {"quotes_at": "2026-11-24T14:00:00+09:00",
                 "kospi": {"as_of": "2026-11-24T13:59:00+09:00", "change_pct": -1},
                 "flow": {"date": "2026-11-24", "foreign": -1000, "institution": -500},
                 "news_at": "2026-11-24T13:30:00+09:00",
                 "headlines": [{"title": "입력 기사 제목", "title_en": "Input headline", "source": "연합뉴스", "source_en": "Yonhap",
                                "link": "https://example.org/a"},
                               {"title": "번역 안 된 제목", "title_en": None, "source": "재경일보", "source_en": None,
                                "link": "https://example.org/b"}]}
        self.data = {**DATA, "briefing": {**DATA["briefing"], "basis": basis},
                     "korea_insight": {"foreign_flow": history}}
        page = self.page
        page.add_init_script('localStorage.setItem("pt.lang", "en")')
        page.goto(SITE)
        self.assertIn("Korean stocks in USD", page.locator("#valueProp").inner_text())
        self.assertIn("current quotes and flows may differ", page.locator("#briefBasis").inner_text())
        page.locator("#briefBasis summary").click()
        self.assertIn("2026-11-24 14:00 KST", page.locator("#briefBasis").inner_text())
        self.assertIn("Institutional −₩50.0bn", page.locator("#briefBasis").inner_text())
        self.assertEqual(page.locator("#briefBasis a", has_text="Input headline").get_attribute("href"), "https://example.org/a")
        self.assertEqual(page.locator("#briefBasis a", has_text="Korean-language article").get_attribute("href"), "https://example.org/b")
        self.assertIn("Input headline · Yonhap", page.locator("#briefBasis").inner_text())
        self.assertNotRegex(page.locator("#briefBasis").inner_text(), "[가-힣]")
        self.assertIn("2026-11-07", page.locator("#koreaBody").inner_text())
        self.assertNotIn("2026-11-06", page.locator("#koreaBody").inner_text())
        page.locator("#koreaBody .ki-history summary").click()
        self.assertIn("2026-11-01", page.locator("#koreaBody .ki-history").inner_text())
        page.evaluate("render(DATA)")
        self.assertTrue(page.locator("#briefBasis details").evaluate("(e) => e.open"))
        self.assertTrue(page.locator("#koreaBody .ki-history").evaluate("(e) => e.open"))
        page.set_viewport_size({"width": 390, "height": 800})
        self.assertIn("Foreign investor flows", page.locator("#m .value-prop").inner_text())
        self.assertIn("current quotes and flows may differ", page.locator("#m .brief-context").inner_text())
        self.assertIn("Input headline", page.locator("#m .brief-basis").inner_text())

    def test_prediction_source_notes_clear_rounded_panel_edges(self):
        source = {"source": "Kalshi", "url": "https://kalshi.com"}
        self.data = {**DATA, "life": {
            "us_rates": {"items": []},
            "us_prices": {"cpi": {"value": 3, "as_of": "2026-09"}, "items": []},
            "us_fomc_market": {**source, "meeting": NOW, "outcomes": [{"key": "H0", "name": "동결", "name_en": "Hold", "prob": 0.5}]},
            "us_cpi_market": {**source, "close": NOW, "buckets": [{"value": 3.7, "prob": 0.5}]},
        }}
        page = self.page
        page.set_viewport_size({"width": 960, "height": 800})
        page.goto(SITE)
        for panel_id in ("rates", "prices"):
            with self.subTest(panel=panel_id):
                panel = page.locator(f"#{panel_id}")
                note = panel.locator(".mkt-note")
                note.wait_for()
                bounds = note.evaluate("""note => {
                    const range = document.createRange();
                    range.selectNodeContents(note);
                    const text = range.getBoundingClientRect();
                    const panel = note.closest(".panel").getBoundingClientRect();
                    return [text.left - panel.left, panel.right - text.right, panel.bottom - text.bottom];
                }""")
                self.assertGreaterEqual(min(bounds), 10)
                self.assertTrue(note.get_by_role("link", name="Kalshi").is_visible())

    def test_source_dates_and_temperature_comparison(self):
        self.data = {**DATA, "updated": {"quotes": "2026-11-24T15:59:00+09:00"},
                     "indices": [{**DATA["indices"][0], "as_of": "2026-11-23T16:00:00-05:00"}],
                     "briefing": {**DATA["briefing"], "at": NOW, "previous": {"at": "2026-11-24T12:00+09:00", "score": 55}},
                     "life": {"prices": {"cpi": {"value": 2.1, "as_of": "2026-10"}, "items": []},
                              "us_prices": {"cpi": {"value": 3.0, "as_of": "2026-09"}, "items": []}}}
        page = self.page
        page.clock.set_fixed_time(datetime.fromisoformat(NOW))
        page.goto(SITE)
        self.assertEqual(page.locator("#marketDate").inner_text(), "1분 전 수집")
        # 숫자 옆엔 짧게(장 마감 값 = 그 시장 날짜의 종가), 마우스를 올리면 전체 시각
        self.assertEqual(page.locator("#marketTbl time").inner_text(), "11/23 종가")
        self.assertIn("2026-11-24 06:00 KST", page.locator("#marketTbl time").get_attribute("title"))
        self.assertEqual(page.locator("#pricesDate").inner_text(), "2026년 10월 기준")
        page.locator('#pricesSeg [data-c="US"]').click()
        self.assertEqual(page.locator("#pricesDate").inner_text(), "2026년 9월 기준")
        self.assertIn("5점 하락", page.locator("#briefChange").inner_text())
        page.clock.set_fixed_time(datetime.fromisoformat("2026-11-24T17:00:00+09:00"))
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#marketDate").inner_text(), "Fetched Nov 24, 15:59 KST")
        self.assertIn("down 5 points", page.locator("#briefChange").inner_text())
        self.assertEqual(page.locator("#pricesDate").inner_text(), "As of Sep 2026")
        page.set_viewport_size({"width": 360, "height": 800})
        self.assertIn("down 5 points", page.locator(".m-hero .brief-change").inner_text())
        page.evaluate("render({...DATA, briefing: {...DATA.briefing, temperature: {score: 55}}})")
        self.assertIn("unchanged", page.locator(".m-hero .brief-change").inner_text())
        page.evaluate("render({...DATA, briefing: {...DATA.briefing, temperature: {score: 60}}})")
        self.assertIn("up 5 points", page.locator(".m-hero .brief-change").inner_text())
        page.evaluate("render({...DATA, briefing: {...DATA.briefing, previous: null}, updated: {}})")
        self.assertFalse(page.locator(".m-hero .brief-change").is_visible())
        page.set_viewport_size({"width": 1440, "height": 900})  # 휴대폰 폭에선 PC 칸을 미뤘다가, 넓히면 마지막 자료로 그린다
        page.wait_for_function("!pcStale")  # 폭이 바뀐 알림(matchMedia change)은 조금 뒤에 온다
        self.assertFalse(page.locator("#marketDate time").count())

    def test_source_fallback_and_short_update_delay_are_localized(self):
        self.data = {**DATA, "life": {"us_prices": {
            "cpi": {"value": 3.0, "change": 0.1, "as_of": "2026-11", "spark": [2.9, 3.0]},
            "items": [], "source": "미 노동통계국(BLS) · FRED"}},
            "shorts": {"trades": {"KOSPI": {"date": "2026-12-11", "value": 12690, "share": 6.43, "avg20": 4.39}},
                       "balance": {}, "errors": ["공매도·대차: trades KOSPI HTTP 500"]}}
        page = self.page
        page.goto(SITE + "?lang=en#shorts")
        self.assertIn("US Bureau of Labor Statistics via FRED", page.locator("#pricesTbl").inner_text())
        self.assertIn("Showing last available data", page.locator("#shortsBody [role=status]").inner_text())
        self.assertNotRegex(page.locator("#shortsBody").inner_text(), "[가-힣]")
        page.locator("#languageBtn").click()
        self.assertIn("미 노동통계국(BLS) · FRED", page.locator("#pricesTbl").inner_text())
        self.assertIn("마지막 정상 자료", page.locator("#shortsBody [role=status]").inner_text())
        page.evaluate("render({...DATA, shorts: {...DATA.shorts, errors: []}})")
        self.assertEqual(page.locator("#shortsBody [role=status]").count(), 0)
        self.assertIn("KOSPI", page.locator("#shortsBody").inner_text())

    def test_bitcoin_shows_upbit_won_in_korean_and_coinbase_dollars_in_english(self):
        btc = {"key": "btc", "name": "비트코인", "value": 71098000.0, "change_pct": -1.2, "value_text": "7,110만 원",
               "change_text": "-1.20%", "as_of": NOW, "spark": [1, 2, 3], "url": "https://upbit.com/x",
               "usd": {"value": 52215.07, "change": -545.63, "change_pct": 1.03, "as_of": NOW, "spark": [4, 5, 6],
                       "currency": "USD", "url": "https://www.coinbase.com/advanced-trade/spot/BTC-USD"}}
        self.data = {**DATA, "macro": [btc]}
        page = self.page
        page.goto(SITE + "?lang=ko")
        market = page.locator("#marketTbl")
        self.assertIn("7,110만 원", market.inner_text())
        self.assertIn("-1.20%", market.inner_text())
        page.goto(SITE + "?lang=en")
        self.assertIn("$52,215", market.inner_text())
        self.assertIn("+1.03%", market.inner_text())
        self.assertNotIn("₩", market.inner_text())
        self.assertEqual(market.locator("a", has_text="Bitcoin").get_attribute("href"),
                         "https://www.coinbase.com/advanced-trade/spot/BTC-USD")
        self.assertIn("+1.03%", page.locator("#tickers").inner_text())

    def open_phone_rates(self):
        """휴대폰에서 금리 표까지: 시장 탭 → 전체 터미널 보기 → 생활."""
        self.page.evaluate("mGo('market')")
        self.page.get_by_role("button", name="전체 터미널 보기").click()
        self.page.locator(".tabbar").get_by_role("link", name="생활").click()
        self.page.locator("#ratesTbl").wait_for()

    def test_new_macro_indicators_render_on_desktop_and_mobile(self):
        self.data = {**DATA, "life": {
            "usd_broad": {"name": "미 연준 광의 달러지수", "key": "usd_broad", "value": 121.2,
                          "change_pct": 0.66, "as_of": "2026-11-24", "spark": [120.0, 120.5, 121.2],
                          "url": "https://fred.stlouisfed.org/series/DTWEXBGS"},
            "us_rates": {"policy": {"low": 3.75, "high": 4.0, "as_of": "2026-11-19"},
                         "items": [
                             {"key": "us2y", "name": "미 국채 2년", "value": 4.5, "change": 0.01, "as_of": "2026-11-24"},
                             {"key": "us10y", "name": "미 국채 10년", "value": 4.25, "change": -0.02, "as_of": "2026-11-24"},
                             {"key": "us10y2y", "name": "미 국채 장단기 금리차 (10Y-2Y)", "value": -0.25,
                              "change": -0.03, "as_of": "2026-11-24"}], "gap": None}},
            "updated": {"quotes": NOW}}
        page = self.page
        page.add_init_script("""localStorage.setItem("pt.watch.v1", JSON.stringify([
          {kind:"ind",code:"ind:usd_broad",name:"미 연준 광의 달러지수",market:"지표 · 환율"},
          {kind:"ind",code:"ind:us10y2y",name:"미 국채 장단기 금리차 (10Y-2Y)",market:"지표 · 금리"}
        ]));""")
        page.goto(SITE)
        self.assertIn("미 연준 광의 달러지수", page.locator("#marketTbl").inner_text())
        self.assertIn("121.2", page.locator("#marketTbl").inner_text())
        self.assertIn("121.2", page.locator("#watchTbl").inner_text())
        self.assertIn("-0.250%p", page.locator("#watchTbl").inner_text())
        self.assertIn("-0.250%p", page.locator("#ratesTbl").inner_text())
        page.set_viewport_size({"width": 360, "height": 800})
        self.assertIn("미 연준 광의 달러지수", page.locator("#m .m-pills").inner_text())
        self.open_phone_rates()
        self.assertIn("미 국채 장단기 금리차", page.locator("#ratesTbl").inner_text())

    def test_treasury_spread_renders_without_fed_policy_data(self):
        self.data = {**DATA, "life": {"us_rates": {"policy": None, "items": [
            {"key": "us2y", "name": "미 국채 2년", "value": 4.5, "change": 0.01, "as_of": "2026-11-24"},
            {"key": "us10y", "name": "미 국채 10년", "value": 4.25, "change": -0.02, "as_of": "2026-11-24"},
            {"key": "us10y2y", "name": "미 국채 장단기 금리차 (10Y-2Y)", "value": -0.25,
             "change": -0.03, "as_of": "2026-11-24"}], "gap": None}}}
        page = self.page
        page.goto(SITE)
        self.assertIn("-0.250%p", page.locator("#ratesTbl").inner_text())
        self.assertFalse(page.locator("#ratesBig").is_visible())
        page.set_viewport_size({"width": 360, "height": 800})
        self.open_phone_rates()
        self.assertIn("미 국채 장단기 금리차", page.locator("#ratesTbl").inner_text())

    def test_offline_switch_with_storage_blocked(self):
        self.offline = True
        page = self.page
        page.add_init_script("Object.defineProperty(window, 'localStorage', {get() { throw new DOMException('Blocked', 'SecurityError'); }});")
        page.goto(SITE)  # 기억할 수 없으면 기본(영어)으로
        page.get_by_text("Could not load data.", exact=True).wait_for()
        self.assertEqual(page.locator("#q").get_attribute("placeholder"), "Find stocks or indicators")
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#stamp").inner_text(), "데이터를 불러오지 못했습니다.")
        self.assertNotEqual(page.locator("#q").get_attribute("placeholder"), "Find stocks or indicators")
