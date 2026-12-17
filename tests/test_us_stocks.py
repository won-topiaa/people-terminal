import unittest
from unittest.mock import Mock, patch

from terminal import us_stocks


class USStocksTest(unittest.TestCase):
    def test_only_earnings_calendar_companies_resolve(self):
        self.assertEqual(us_stocks._ticker("AAPL"), "AAPL")
        self.assertEqual(us_stocks._ticker("AAPL.O"), "AAPL")
        self.assertEqual(us_stocks._ticker("Apple"), "AAPL")
        self.assertEqual(us_stocks._ticker("Google shares"), "GOOGL")
        self.assertIsNone(us_stocks._ticker("IBM"))

    @patch("terminal.us_stocks.S._json")
    @patch("terminal.us_stocks.WL.quote")
    def test_lookup_returns_quote_and_available_valuation(self, quote, get_json):
        quote.return_value = {"name": "애플", "name_en": "Apple", "price": 338.65, "as_of": "2026-12-11T16:00:00-05:00",
                              "market": "NASDAQ", "spark": [1, 2]}
        get_json.return_value = {
            "currencyType": {"code": "USD"},
            "endUrl": "https://m.stock.naver.com/worldstock/stock/AAPL.O",
            "stockItemTotalInfos": [
                {"code": "per", "value": "37.73배", "keyDesc": "2026.09."},
                {"code": "pbr", "value": "43.90배"},
                {"code": "dividendYieldRatio", "value": "0.32%"},
                {"code": "marketValue", "value": "4조 9,213억 USD", "valueDesc": "6,533조 569억원"},
            ],
        }
        result = us_stocks.lookup("Apple", [{"code": "AAPL.O", "nation": "USA"}])
        self.assertEqual(result["code"], "AAPL")
        self.assertEqual(result["symbol"], "AAPL.O")
        self.assertEqual((result["per"], result["per_as_of"], result["pbr"]), ("37.73배", "2026.09.", "43.90배"))
        self.assertEqual(result["dividend_yield"], "0.32%")
        self.assertEqual(result["market_cap_usd"], "4조 9,213억 USD")
        self.assertEqual(result["market_cap_krw"], "6,533조 569억원")
        self.assertNotIn("spark", result)

    @patch("terminal.us_stocks.S._json")
    @patch("terminal.us_stocks.WL.quote")
    def test_unlisted_stock_is_not_fetched(self, quote, get_json):
        self.assertIsNone(us_stocks.lookup("IBM", [{"code": "IBM.N", "nation": "USA"}]))
        quote.assert_not_called()
        get_json.assert_not_called()
