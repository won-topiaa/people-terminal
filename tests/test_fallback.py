"""같은 데이터를 여러 경로로: 주 경로가 막히면 예비 경로로 받고, 주 경로가 살아나면 돌아간다."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from terminal import sources as S


def _reset(test):
    S._PATH_DOWN.clear()
    S.VIA.clear()
    test.addCleanup(S._PATH_DOWN.clear)
    test.addCleanup(S.VIA.clear)


class ViaTest(unittest.TestCase):
    def setUp(self):
        _reset(self)

    def test_falls_back_rests_the_failed_path_and_returns_when_it_recovers(self):
        main, backup = Mock(side_effect=OSError("down")), Mock(return_value="backup")
        clock = [1000.0]
        with patch.object(S.time, "time", side_effect=lambda: clock[0]):
            self.assertEqual(S.via("x", [("main", main), ("alt", backup)]), "backup")
            self.assertEqual(S.VIA, {"x": "alt"})
            clock[0] += 60
            self.assertEqual(S.via("x", [("main", main), ("alt", backup)]), "backup")
            self.assertEqual(main.call_count, 1)  # 5분 쉬는 동안 주 경로를 다시 두드리지 않는다
            clock[0] += S.PATH_REST
            main.side_effect, main.return_value = None, "main"
            self.assertEqual(S.via("x", [("main", main), ("alt", backup)]), "main")  # 살아나면 주 경로로
        self.assertEqual(S.VIA, {})

    def test_all_paths_down_raises_the_main_error_and_tries_resting_paths(self):
        main, backup = Mock(side_effect=OSError("main")), Mock(side_effect=ValueError("alt"))
        for _ in range(2):  # 둘 다 쉬는 중이어도 다 시도한다
            with self.assertRaises(OSError):
                S.via("y", [("main", main), ("alt", backup)])
        self.assertEqual((main.call_count, backup.call_count), (2, 2))


class MarketPathsTest(unittest.TestCase):
    def setUp(self):
        _reset(self)

    def test_kospi_comes_from_naver_polling_with_its_market_status(self):
        poll = {"datas": [{"closePriceRaw": "5290.34", "compareToPreviousClosePriceRaw": "139.86",
                           "fluctuationsRatioRaw": "2.72", "compareToPreviousPrice": {"name": "RISING"},
                           "marketStatus": "OPEN", "localTradedAt": "2026-12-21T10:00:00+09:00"}]}

        def fake(url):
            if url.startswith(S.POLL_INDEX):
                return poll
            raise OSError("naver down")
        with patch.object(S, "_json", side_effect=fake), patch.object(S, "_yahoo_daily", side_effect=OSError("no yahoo")):
            q = S.kr_index("KOSPI", "코스피")
        self.assertEqual((q["value"], q["change"], q["change_pct"], q["status"]), (5290.34, 139.86, 2.72, "OPEN"))
        self.assertEqual(S.VIA, {"지수 KOSPI": "naver-polling"})

    def test_yahoo_quote_scales_yen_per_100_and_keeps_market_state(self):
        y = {"value": 8.2280, "prev": 8.2900, "as_of": "2026-12-21T09:31:45+00:00", "day": "2026-12-21", "status": "OPEN",
             "history": [{"localTradedAt": "2026-12-21", "closePrice": 8.228}, {"localTradedAt": "2026-12-18", "closePrice": 8.29}]}
        with patch.object(S, "_yahoo_daily", return_value=y):
            q = S._yahoo_quote("FX_JPYKRW", "jpy", "엔(100엔)", "원")
        self.assertEqual((q["value"], q["change"], q["status"], q["source"]), (822.8, -6.2, "OPEN", "Yahoo Finance"))

    def test_yuan_cross_rate_from_two_dollar_rates(self):
        krw = {"value": 1333.0, "prev": 1340.0, "as_of": "t", "day": "2026-12-21", "status": "OPEN",
               "history": [{"localTradedAt": "2026-12-21", "closePrice": 1333.0}, {"localTradedAt": "2026-12-18", "closePrice": 1340.0}]}
        cny = {"value": 6.70, "prev": 6.70, "as_of": "t", "day": "2026-12-21", "status": "OPEN",
               "history": [{"localTradedAt": "2026-12-21", "closePrice": 6.70}, {"localTradedAt": "2026-12-18", "closePrice": 6.70}]}
        with patch.object(S, "_yahoo_daily", side_effect=lambda sym, ttl=0: {"KRW=X": krw, "CNY=X": cny}[sym]):
            q = S._yahoo_cross("FX_CNYKRW", "cny", "위안", "원")
        self.assertEqual((q["value"], q["change"]), (198.9552, -1.0448))

    def test_hong_kong_dollar_moves_to_yahoo_when_naver_is_down(self):
        y = {"value": 168.75, "prev": 169.10, "as_of": "2026-12-21T10:55:41+00:00", "day": "2026-12-21", "status": "CLOSE",
             "history": [{"localTradedAt": "2026-12-21", "closePrice": 168.75}, {"localTradedAt": "2026-12-18", "closePrice": 169.10}]}
        code, key, name = S.FX_RATES[0]
        with patch.object(S, "_json", side_effect=OSError("naver down")), patch.object(S, "_yahoo_daily", side_effect=lambda sym, ttl=0: {"HKDKRW=X": y}[sym]):
            q = S.market_index("exchange", code, key, name, "원")
        self.assertEqual((q["key"], q["value"], q["as_of"], q["source"]), ("hkdkrw", 168.75, "2026-12-21T10:55:41+00:00", "Yahoo Finance"))

    def test_bitcoin_krw_moves_to_bithumb_with_its_own_basis(self):
        tick = [{"trade_price": 61384000, "signed_change_price": -1341000, "signed_change_rate": -0.0214,
                 "trade_date_kst": "20261221", "trade_time_kst": "182828"}]

        def fake(url):
            if url.startswith(S.UPBIT):
                raise OSError("upbit down")
            return tick
        with patch.object(S, "_json", side_effect=fake), patch.object(S, "_history", return_value=[]):
            q = S.bitcoin()
        self.assertEqual((q["value"], q["change_pct"], q["note"]), (61384000, -2.14, "빗썸 원화 시세, 자정 대비"))

    def test_flows_from_the_trend_path_have_no_breadth_and_the_briefing_skips_it(self):
        from terminal import briefing as B

        def fake(url):
            if "/integration" in url:
                raise OSError("down")
            return {"bizdate": "20261221", "personalValue": "-8,630", "foreignValue": "-4,798", "institutionalValue": "+13,016"}
        with patch.object(S, "_json", side_effect=fake):
            f = S.kr_flows("KOSPI")
        self.assertEqual((f["date"], f["foreign"], f["institution"], f["rise"]), ("2026-12-21", -4798.0, 13016.0, None))
        source = Path(B.__file__).read_text(encoding="utf-8")
        self.assertIn('fl.get("rise") is not None and', source)

    def test_leaders_reprice_the_last_list_when_the_list_api_is_down(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(S, "LEADERS_PATH", Path(tmp) / "leaders.json"), \
                patch.dict(S._LEADERS, clear=True):
            (Path(tmp) / "leaders.json").write_text(json.dumps({"KR": [
                {"name": "A", "code": "000001", "price": 100.0, "cap": 1000.0, "change_pct": 0},
                {"name": "B", "code": "000002", "price": 100.0, "cap": 900.0, "change_pct": 0}]}), encoding="utf-8")
            poll = {"datas": [{"itemCode": "000001", "closePriceRaw": "100", "fluctuationsRatioRaw": "0"},
                              {"itemCode": "000002", "closePriceRaw": "120", "fluctuationsRatioRaw": "20",
                               "compareToPreviousPrice": {"name": "RISING"}}]}
            with patch.object(S, "_json", side_effect=lambda url: poll if url.startswith(S.POLL_STOCK) else (_ for _ in ()).throw(OSError())):
                rows = S.kr_leaders()
        self.assertEqual([(r["code"], r["price"], r["cap"]) for r in rows], [("000002", 120.0, 1080.0), ("000001", 100.0, 1000.0)])


class NewsPathsTest(unittest.TestCase):
    def setUp(self):
        _reset(self)

    def test_market_news_falls_back_to_press_rss_filtered_by_the_same_words(self):
        now = S.now_kst()
        stamp = now.strftime("%a, %d %b %Y %H:%M:%S +0900")
        rss = ("<rss><channel>"
               f"<item><title>코스피 2% 상승 마감</title><link>https://a/1</link><pubDate>{stamp}</pubDate></item>"
               f"<item><title>날씨 맑음</title><link>https://a/2</link><pubDate>{stamp}</pubDate></item>"
               "<item><title>코스닥 옛 기사</title><link>https://a/3</link><pubDate>Mon, 01 Jan 2024 09:00:00 +0900</pubDate></item>"
               "</channel></rss>").encode()

        def get(url, **kw):
            if "news.google.com" in url:
                raise S.GoogleNewsPaused("paused")
            return Mock(content=rss, raise_for_status=Mock())
        with patch.object(S._S, "get", side_effect=get):
            items = S.news("LIVE")
        self.assertEqual([x["title"] for x in items], ["코스피 2% 상승 마감"])  # 같은 제목은 한 번, 주제어·하루 안만
        self.assertEqual(S.VIA, {"시장 뉴스": "rss"})

    def test_press_feed_falls_back_to_google_news_site_search(self):
        from terminal import world as W
        W._SITE_CACHE.clear()
        self.addCleanup(W._SITE_CACHE.clear)
        self.assertEqual(W._site("https://feeds.content.dowjones.io/public/rss/mw_topstories"), "marketwatch.com")
        self.assertEqual(W._site("https://www.kedglobal.com/rss/allArticle.xml"), "kedglobal.com")
        google = Mock(content=b"<rss><channel><item><title>Hanwha wins order - KED Global</title>"
                              b"<source>KED Global</source><link>https://news.google.com/x</link></item></channel></rss>")
        with patch.object(W, "get_tls", side_effect=[Mock(content=b"", raise_for_status=Mock()), google]) as get:
            items = W._fetch(("KED Global", "https://www.kedglobal.com/rss/allArticle.xml"))
        self.assertEqual([x["title"] for x in items], ["Hanwha wins order"])
        self.assertIn("site%3Akedglobal.com", get.call_args_list[1].args[0])


class LifePathsTest(unittest.TestCase):
    def setUp(self):
        _reset(self)

    def test_fed_range_from_fred_when_new_york_fed_is_down(self):
        from terminal import life as L
        csv = ("observation_date,DFEDTARL,DFEDTARU\n2026-12-08,4.25,4.50\n2026-12-09,4.25,4.50\n"
               "2026-12-10,4.00,4.25\n2026-12-11,4.00,4.25\n")
        with patch.object(L.S._S, "get", side_effect=OSError("nyfed down")), patch.object(L.S, "fred_csv", return_value=csv):
            got = L.fed(date(2026, 12, 12))
        self.assertEqual(got, {"low": 4.0, "high": 4.25, "as_of": "2026-12-11", "changed_at": "2026-12-10", "delta": -0.25})

    def test_mortgage_from_fred_matches_the_freddie_mac_shape(self):
        from terminal import life as L
        today = date.today().isoformat()
        csv = f"observation_date,MORTGAGE30US\n2000-01-01,8.0\n{today},7.15\n"
        prev = (date.today().replace(day=1)).isoformat() if date.today().day > 1 else today
        csv = f"observation_date,MORTGAGE30US\n2000-01-01,8.0\n{prev},7.23\n{today},7.15\n" if prev != today else csv
        with patch.object(L.S._S, "get", side_effect=OSError("freddie down")), patch.object(L.S, "fred_csv", return_value=csv):
            got = L.us_mortgage()
        self.assertEqual((got["key"], got["value"], got["as_of"]), ("us_mortgage", 7.15, today))


class ModulePathsTest(unittest.TestCase):
    def setUp(self):
        _reset(self)

    def test_dart_rss_rows_match_top_companies_by_name(self):
        from terminal import filings as F
        rss = ("<rss><channel>"
               "<item><title>(유가)현대자동차 - 주요사항보고서(자기주식취득결정)</title>"
               "<link>https://dart.fss.or.kr/api/link.jsp?rcpNo=20261221000500</link></item>"
               "<item><title>(코스닥)어떤회사 - 단일판매ㆍ공급계약체결</title>"
               "<link>https://dart.fss.or.kr/api/link.jsp?rcpNo=20261221000501</link></item>"
               "</channel></rss>").encode()
        with patch.object(F.S._S, "get", return_value=Mock(content=rss, raise_for_status=Mock())):
            rows = F._list_rss(S.now_kst().date(), {"005380": "현대차"})
        self.assertEqual(rows, [{"stock_code": "005380", "corp_name": "현대자동차", "report_nm": "주요사항보고서(자기주식취득결정)",
                                 "rcept_no": "20261221000500", "rcept_dt": "20261221", "corp_cls": "Y"}])
        with self.assertRaises(LookupError):
            F._list_rss(date(2020, 1, 1), {})

    def test_etf_list_from_the_mobile_api(self):
        from terminal import etf as E
        page = {"totalCount": 1, "stocks": [{"itemCode": "069500", "stockName": "KODEX 200", "closePriceRaw": "82410",
                                             "fluctuationsRatio": "2.92", "threeMonthEarningRate": "-26.62",
                                             "accumulatedTradingValueRaw": "1447809000000"}] * 120}
        with patch.object(E.S, "_json", return_value=page):
            rows = E._fetch_list_mobile()
        self.assertEqual(rows[0], {"code": "069500", "name": "KODEX 200", "price": 82410.0, "today": 2.92, "m3": -26.62,
                                   "cap": None, "amount": 14478})

    def test_semi_chart_symbols_pin_the_market(self):
        from terminal import semi as M
        self.assertEqual(M._yahoo_symbols(M.CHART_FI.format(".SOX")), ["^SOX"])
        self.assertEqual(M._yahoo_symbols(M.CHART_F.format("NVDA.O")), ["NVDA"])
        self.assertEqual(M._yahoo_symbols(M.CHART_D.format("005930")), ["005930.KS"])
        self.assertEqual(M._yahoo_symbols(M.CHART_D.format("058470")), ["058470.KQ"])
        self.assertTrue(M.KOSDAQ <= set(M.KR_STOCKS))


if __name__ == "__main__":
    unittest.main()
