import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from terminal import earnings_releases as er
from terminal import sources as s


NOW = datetime(2026, 12, 13, 9, tzinfo=s.KST)


class EarningsReleasesTest(unittest.TestCase):
    def test_us_requires_published_results_and_matching_company(self):
        result = {"title": "Nvidia reports third quarter financial results",
                  "summary": "Revenue rose to $50 billion.", "published": NOW - timedelta(hours=1),
                  "link": "https://example.org/results"}
        rows = [result, {**result, "title": "Nvidia will report financial results"},
                {**result, "title": "Nvidia announces quarterly earnings date"},
                {**result, "title": "Micron reports quarterly results"},
                {**result, "published": NOW + timedelta(hours=1)},
                {**result, "published": NOW - timedelta(days=1)},
                {**result, "summary": None}, {**result, "link": "javascript:alert(1)"}]
        picked = er.pick_us("NVDA", rows, NOW)
        self.assertEqual(len(picked), 1)
        self.assertEqual(picked[0]["summary_en"], result["summary"])
        self.assertEqual(picked[0]["date"], "2026-12-13")
        self.assertEqual(picked[0]["country"], "US")

    def test_us_release_uses_korea_day_across_us_midnight(self):
        utc = datetime.fromisoformat("2026-12-12T23:30:00+00:00")
        row = {"title": "Micron announces quarterly financial results", "published": utc,
               "summary": "Revenue was $10 billion.", "link": "https://example.org/micron"}
        self.assertEqual(len(er.pick_us("MU", [row], NOW)), 1)
        self.assertEqual(er.pick_us("MU", [row], NOW + timedelta(days=1)), [])

    def test_groups_all_same_day_filings_and_keeps_kr_when_us_unavailable(self):
        filing = {"rcept_no": "20261213000001", "date": "20261213", "code": "005930",
                  "corp": "삼성전자", "title": "영업실적", "kind": "earnings", "summary_ko": "매출 10조 원"}
        other = {**filing, "rcept_no": "20261213000002", "title": "[정정]영업실적", "corrected": True}
        unrelated = {str(i): {**filing, "rcept_no": str(i), "kind": "dividend"} for i in range(40)}
        data = {"items": {**unrelated, "a": filing, "b": other,
                         "old": {**filing, "date": "20261212"}}, "errors": []}
        with patch.object(er.F, "_DATA", data), patch.object(er, "_DATA", {"items": [], "errors": ["US feed unavailable"]}):
            view = er.view(NOW)
        self.assertEqual(len(view["items"]), 1)
        self.assertEqual(len(view["items"][0]["materials"]), 2)
        self.assertEqual(view["items"][0]["id"], "2026-12-13:KR:005930")
        self.assertTrue(view["errors"])

    def test_refresh_preserves_today_only_on_feed_failure(self):
        cached = {"id": "today", "date": "2026-12-13"}
        with patch.object(er, "_DATA", {"items": [cached, {"id": "old", "date": "2026-12-12"}]}), \
                patch.object(er.E, "US", [("NVDA", "엔비디아")]), \
                patch.object(er.W, "_fetch_direct", side_effect=OSError("offline")) as fetch:
            er.S._PATH_DOWN.clear()
            result = er.refresh(NOW)
        er.S._PATH_DOWN.clear(); er.S.VIA.clear()
        self.assertEqual(fetch.call_count, 2)  # 야후 RSS → 같은 RSS의 다른 서버까지 다 막혔을 때만 오류
        self.assertEqual(result["items"], [cached])
        self.assertEqual(result["errors"], ["NVDA: OSError"])

    def test_us_materials_get_korean_once_and_keep_it_on_refetch(self):
        us = {"id": "https://example.org/mu", "date": "2026-12-13", "country": "US", "corp": "마이크론",
              "title": "Micron reports record results", "summary_en": "Revenue rose.", "summary_ko": None}
        kr = {"id": "20261213000001", "country": "KR", "summary_ko": "매출 10조 원"}
        batch = er.EarningsKoBatch(items=[er.EarningsKo(id=0, title_ko="마이크론, 사상 최대 실적",
                                                         summary_ko="매출이 늘었습니다.")])
        with patch.object(er.ai, "enabled", return_value=True), \
                patch.object(er.ai, "structured", return_value=batch) as call:
            first = er.translate([us, kr], [])
            again = er.translate([us, kr], first)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(first[0]["title_ko"], "마이크론, 사상 최대 실적")
        self.assertEqual(again[0]["summary_ko"], "매출이 늘었습니다.")
        self.assertEqual(again[1], kr)
        with patch.object(er.ai, "enabled", return_value=True), \
                patch.object(er.ai, "structured", side_effect=RuntimeError("quota")):
            self.assertIsNone(er.translate([us], [])[0]["summary_ko"])

    def test_api_does_not_depend_on_market_snapshot(self):
        import server
        payload = {"now": NOW.isoformat(), "items": [], "errors": ["partial"]}
        with patch.object(server.ER, "refresh_soon"), patch.object(server.ER, "view", return_value=payload):
            response = TestClient(server.app).get("/api/earnings-releases")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), payload)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_alerts_sends_only_calendar_fields_and_releases(self):
        import server
        releases = {"now": NOW.isoformat(), "items": [], "errors": []}
        payload = {"now": NOW.isoformat(), "economic_calendar": {"state": "ok", "upcoming": []},
                   "schedule": [{"date": "2026-12-14", "title": "CPI"}], "checkpoints": [{"x": 1}],
                   "briefing": {"lines": ["big"]}, "foreign": {"rows": [1, 2, 3]}}
        news = {"now": NOW.isoformat(), "items": [{"id": "x"}]}
        with patch.object(server.ER, "refresh_soon"), patch.object(server.ER, "view", return_value=releases), \
                patch.object(server.BR, "view", return_value=news), patch.dict(server.state, {"payload": payload}):
            body = TestClient(server.app).get("/api/alerts")
        self.assertEqual(body.status_code, 200)
        self.assertEqual(body.headers["cache-control"], "no-store")
        self.assertEqual(body.json(), {"calendar": {k: payload[k] for k in ("now", "economic_calendar", "schedule")},
                                       "releases": releases, "breaking": news})

    def test_alerts_without_market_data_still_sends_releases(self):
        import server
        releases = {"now": NOW.isoformat(), "items": [], "errors": []}
        with patch.object(server.ER, "refresh_soon"), patch.object(server.ER, "view", return_value=releases), \
                patch.dict(server.state, {"payload": None, "snap": None}):
            body = TestClient(server.app).get("/api/alerts").json()
        self.assertIsNone(body["calendar"])
        self.assertEqual(body["releases"], releases)

