import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import server
from terminal import investors as inv

NOW = datetime(2026, 12, 13, 18, tzinfo=timezone(timedelta(hours=9)))
LISTING = {"rcept_no": "20261210000001", "corp_code": "00126380", "stock_code": "005930",
           "corp_cls": "Y", "corp_name": "삼성전자", "flr_nm": "BlackRock Fund Advisors",
           "report_nm": "주식등의대량보유상황보고서"}
RAW = {"rcept_no": LISTING["rcept_no"], "rcept_dt": "20261210", "corp_code": LISTING["corp_code"],
       "corp_name": "삼성전자", "repror": "BlackRock Fund Advisors", "stkqy": "1,234,000",
       "stkqy_irds": "10,000", "stkrt": "5.12", "stkrt_irds": "0.12", "report_resn": "보유주식수 변동"}


class Response:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class InvestorsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for key, value in (("PATH", Path(tmp.name) / "investors.json"),
                           ("_DATA", {"at": None, "through": None, "events": [], "partial": False, "errors": []}),
                           ("_running", False), ("_tried", None)):
            p = patch.object(inv, key, value)
            p.start()
            self.addCleanup(p.stop)

    def test_exact_entities_not_similar_names(self):
        self.assertEqual(inv.manager_of(" BlackRock Fund Advisors "), "blackrock")
        self.assertEqual(inv.manager_of("㈜블랙록"), "blackrock")
        self.assertIsNone(inv.manager_of("BlackRock unrelated company"))
        self.assertIsNone(inv.manager_of("Other Capital Management"))
        self.assertIsNone(inv.manager_of("Ray Dalio"))  # a person's name is not the reporting firm

    def test_reported_change_is_not_a_trade_and_missing_is_not_zero(self):
        event = inv.event_of(RAW, LISTING)
        self.assertEqual((event["quantity"], event["quantity_change"], event["ratio_change"]), (1234000, 10000, 0.12))
        self.assertEqual(event["date"], "2026-12-10")
        self.assertEqual(inv.event_of({**RAW, "rcept_dt": "2026-12-10"}, LISTING), event)
        self.assertNotIn("purchase_date", event)
        self.assertNotIn("purchase_price", event)
        missing = inv.event_of({**RAW, "stkqy_irds": "-", "stkrt": "", "stkrt_irds": "NaN"}, LISTING)
        self.assertIsNone(missing["quantity_change"])
        self.assertIsNone(missing["ratio"])
        self.assertIsNone(missing["ratio_change"])
        decrease = inv.event_of({**RAW, "stkqy_irds": "(1,000)"}, LISTING)
        self.assertEqual(decrease["quantity_change"], -1000)
        self.assertTrue(inv.event_of(RAW, {**LISTING, "report_nm": "[기재정정]주식등의대량보유상황보고서"})["corrected"])

    def test_reject_wrong_corporation_receipt_and_unlisted_stock(self):
        for raw, listing in (({**RAW, "corp_code": "99999999"}, LISTING),
                             (RAW, {**LISTING, "rcept_no": "20261210000002"}),
                             (RAW, {**LISTING, "corp_cls": "E"}),
                             ({**RAW, "repror": "Norges Bank"}, LISTING),
                             (RAW, {**LISTING, "stock_code": ""}),
                             ({**RAW, "rcept_dt": "20261340"}, LISTING),
                             ({**RAW, "stkrt": "101"}, LISTING)):
            with self.subTest(raw=raw, listing=listing):
                self.assertIsNone(inv.event_of(raw, listing))

    def test_pagination_and_verified_receipt_join(self):
        def dart(path, **params):
            if path == "list.json":
                self.assertEqual(params["pblntf_detail_ty"], "D001")
                self.assertEqual(params["last_reprt_at"], "Y")
                self.assertEqual(params["bgn_de"], "20260915")
                return Response({"status": "000", "total_page": 2,
                                 "list": [LISTING] if params["page_no"] == 2 else [{**LISTING, "flr_nm": "Unknown Capital"}]})
            self.assertEqual(params, {"corp_code": "00126380"})
            return Response({"status": "000", "list": [RAW, {**RAW, "rcept_no": "20251210000001"}]})
        with patch.object(inv.EARN, "_dart", side_effect=dart):
            data = inv.collect(NOW)
        self.assertEqual(len(data["events"]), 1)
        self.assertFalse(data["partial"])

    def test_partial_detail_keeps_previous_verified_event(self):
        event = inv.event_of(RAW, LISTING)
        inv._DATA["events"] = [event]
        with patch.object(inv, "_request", side_effect=[
            {"status": "000", "total_page": 1, "list": [LISTING]}, ValueError("private provider failure")]):
            data = inv.collect(NOW)
        self.assertEqual(data["events"], [event])
        self.assertEqual(data["errors"], ["partial"])

    def test_page_limit_and_bad_provider_status_are_explicit(self):
        with patch.object(inv, "MAX_PAGES", 1), patch.object(inv, "_request", return_value={
                "status": "000", "total_page": 2, "list": []}):
            self.assertTrue(inv.collect(NOW)["partial"])
        with patch.object(inv.EARN, "_dart", return_value=Response({"status": "020", "message": "secret"})):
            with self.assertRaisesRegex(ValueError, "DART response unavailable"):
                inv.collect(NOW)

    def test_no_filings_is_distinct_from_missing_key(self):
        with patch.object(inv, "_request", return_value={"status": "013"}):
            inv._DATA = inv.collect(NOW)
        with patch.object(inv.S, "now_kst", return_value=NOW):
            self.assertEqual(inv.view()["status"], "ready")
            self.assertEqual(inv.view()["events"], [])
            inv._DATA = {**inv._DATA, "at": None}
            with patch.dict("os.environ", {}, clear=True):
                inv.refresh_soon(NOW)
            self.assertEqual(inv.view()["status"], "unavailable")
            self.assertEqual(inv.view()["errors"], ["key_missing"])

    def test_refresh_persists_before_publishing_and_retries_safely(self):
        class InlineThread:
            def __init__(self, target, **kwargs):
                self.target = target
            def start(self):
                self.target()
        data = {**inv._DATA, "at": NOW.isoformat(), "through": NOW.date().isoformat(),
                "events": [inv.event_of(RAW, LISTING)]}
        with patch.dict("os.environ", {"DART_KEY": "test"}), patch.object(inv.threading, "Thread", InlineThread), \
                patch.object(inv, "collect", return_value=data) as collect:
            inv.refresh_soon(NOW)
            self.assertEqual(json.loads(inv.PATH.read_text()), data)
            inv.refresh_soon(NOW + timedelta(hours=1))
            self.assertEqual(collect.call_count, 1)
            inv._tried = None
            with patch.object(inv.os, "replace", side_effect=OSError("disk failure")):
                inv.refresh_soon(NOW + timedelta(days=1))
            self.assertEqual(inv._DATA["events"], data["events"])
            self.assertEqual(inv._DATA["errors"], ["refresh_failed"])

    def test_invalid_cache_is_not_published(self):
        inv.PATH.write_text(json.dumps({"at": NOW.isoformat(), "through": "2026-12-13", "events": [{"id": "bad"}]}))
        inv.load()
        self.assertIsNone(inv._DATA["at"])

    def test_api_and_localized_page(self):
        client = TestClient(server.app)
        self.addCleanup(client.close)
        with patch.object(inv, "refresh_soon"), patch.object(inv.S, "now_kst", return_value=NOW):
            response = client.get("/api/investors")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "loading")
        self.assertEqual(response.headers["cache-control"], "no-store")
        html = client.get("/investors.html?lang=en").text
        self.assertIn('<html lang="en">', html)
        self.assertIn("<title>Investors in Korean stocks", html)
        self.assertIn("investors.js?v=", html)


if __name__ == "__main__":
    unittest.main()
