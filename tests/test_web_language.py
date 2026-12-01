"""Optional browser checks for the static terminal; requests never leave the fixture."""
import json
import unittest
from datetime import datetime
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ModuleNotFoundError:
    sync_playwright = None

WEB = Path(__file__).resolve().parents[1] / "web"
SITE = "http://terminal.test/"
STORY = {"title": "Original headline", "title_ko": "번역 제목", "summary": "Original summary",
         "summary_ko": "번역 요약", "source": "Example", "link": "https://example.org/story"}
NOW = "2026-11-24T16:00:00+09:00"
DATA = {"now": NOW, "mode": "EVENING", "mode_label": "퇴근 브리핑", "briefing": {
    "temperature": {"score": 50}, "label": "중립", "lines": ["브리핑 원문"]},
    "indices": [{"key": "KOSPI", "name": "코스피", "value": 2500, "change_pct": 0.5}],
    "macro": [], "sources": [], "world": {"by": "ai", "articles": [STORY]}}
ETF = {"at": NOW, "sectors": [{"id": "semi", "name": "반도체", "today": 1, "m1": 2,
       "m3": 3, "count": 1, "etfs": [{"name": "ETF A", "vol": 1}]}]}


@unittest.skipUnless(sync_playwright, "optional: install playwright and its Chromium browser")
class WebLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        cls.addClassCleanup(cls.driver.stop)
        cls.browser = cls.driver.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        context = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(context.close)
        self.offline = False
        self.data = DATA
        context.route("**/*", self.serve)
        self.page = context.new_page()
        errors = []
        self.page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(self.assertEqual, errors, [])
        self.page.set_default_timeout(5000)

    def serve(self, route):
        path = route.request.url.removeprefix(SITE).partition("?")[0]
        payload = {"api/terminal": self.data, "api/etf": ETF, "api/search": []}.get(path)
        if payload is not None and not self.offline:
            route.fulfill(content_type="application/json", body=json.dumps(payload))
        elif path == "" or path in {p.name for p in WEB.iterdir() if p.is_file()}:
            route.fulfill(path=WEB / (path or "index.html"))
        else:
            route.fulfill(status=404, body="")

    def test_watchlist_world_and_etf_share_the_preference(self):
        page = self.page
        page.goto(SITE)
        self.assertEqual(page.locator("#stories h3").inner_text(), STORY["title_ko"])
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("html").get_attribute("lang"), "en")
        self.assertEqual(page.locator("#boardTitle").inner_text(), "Evening briefing")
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
        self.assertIn("2026-11-24 06:00 KST", page.locator("#marketTbl time").inner_text())
        self.assertEqual(page.locator("#pricesDate").inner_text(), "2026년 10월 기준")
        page.locator('#pricesSeg [data-c="US"]').click()
        self.assertEqual(page.locator("#pricesDate").inner_text(), "2026년 9월 기준")
        self.assertIn("5점 하락", page.locator("#briefChange").inner_text())
        page.clock.set_fixed_time(datetime.fromisoformat("2026-11-24T17:00:00+09:00"))
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#marketDate").inner_text(), "Fetched 2026-11-24 15:59 KST")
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
        self.assertFalse(page.locator("#marketDate time").count())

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
        page.evaluate("mGo('market')")
        page.get_by_role("tab", name="환율·금리").click()
        self.assertIn("미 연준 광의 달러지수", page.locator("#m").inner_text())
        page.get_by_role("tab", name="생활").click()
        self.assertIn("미 국채 장단기 금리차", page.locator("#m").inner_text())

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
        page.evaluate("mGo('market')")
        page.get_by_role("tab", name="생활").click()
        self.assertIn("미 국채 장단기 금리차", page.locator("#m").inner_text())

    def test_offline_switch_with_storage_blocked(self):
        self.offline = True
        page = self.page
        page.add_init_script("Object.defineProperty(window, 'localStorage', {get() { throw new DOMException('Blocked', 'SecurityError'); }});")
        page.goto(SITE)
        page.get_by_text("데이터를 불러오지 못했습니다.", exact=True).wait_for()
        page.locator("#languageBtn").click()
        self.assertEqual(page.locator("#stamp").inner_text(), "Could not load data.")
        self.assertEqual(page.locator("#q").get_attribute("placeholder"), "Find stocks or indicators")
