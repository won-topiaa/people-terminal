import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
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
TWO_YEARS = "2024-12-14"  # NOW까지 730일의 첫날
COMPANIES = {"through": "2026-12-11", "rows": [
    {"code": "005930", "name": "삼성전자", "cap": 9000000}, {"code": "000660", "name": "SK하이닉스", "cap": 8000000},
    {"code": "105560", "name": "KB금융", "cap": 500000}, {"code": "033780", "name": "KT&G", "cap": 200000},
    {"code": "900000", "name": "시총 없음", "cap": None}]}


class Response:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class InlineThread:
    """뒤에서 도는 수집을 그 자리에서 돌린다."""
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


INLINE = SimpleNamespace(Thread=InlineThread)  # inv 모듈의 threading만 바꾼다(ThreadPoolExecutor는 진짜 스레드를 쓴다)
REPORTERS = {"blackrock": "BlackRock Fund Advisors", "capital": "Capital Research and Management Company",
             "fidelity": "FIL Limited", "norges": "Norges Bank"}


def report(day, manager, code, ratio, name="회사", reporter=None):
    return {"id": f"{day}000001", "manager": manager, "reporter": reporter or REPORTERS[manager], "code": code, "name": name, "market": "KOSPI",
            "date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "quantity": 1, "quantity_change": 0, "ratio": ratio, "ratio_change": 0,
            "report_type": "", "reason": "", "corrected": False, "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={day}000001"}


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
        data = {**inv._DATA, "at": NOW.isoformat(), "through": NOW.date().isoformat(), "since": TWO_YEARS, "scope": inv.SCOPE,
                "events": [inv.event_of(RAW, LISTING)]}
        with patch.dict("os.environ", {"DART_KEY": "test"}), patch.object(inv, "threading", INLINE), \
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

    def holdings(self, **changes):
        """2년 치가 다 모인 상태로 두고(changes만 바꿔) 화면에 주는 업종 자료를 본다."""
        inv._DATA = {"at": NOW.isoformat(), "through": "2026-12-13", "partial": False, "errors": [], "since": TWO_YEARS, "scope": inv.SCOPE,
                     "industry": {"000660": "278", "105560": "321", "033780": "275", "005930": "278"}, "events": [], **changes}
        with patch.object(inv.S, "now_kst", return_value=NOW), patch.object(inv.RS, "snapshot", return_value=COMPANIES):
            return inv.view()["sectors"]

    def test_sectors_use_only_the_last_report_of_each_manager_and_company(self):
        sectors = self.holdings(events=[
            report("20251101", "blackrock", "000660", 7.5), report("20261201", "blackrock", "000660", 5.0),  # 마지막 보고만
            report("20250601", "capital", "000660", 6.0),                                                    # 기관이 다르면 따로
            report("20250701", "blackrock", "105560", 6.2), report("20261001", "blackrock", "105560", 4.99),  # 5% 아래로 내려감
            report("20261102", "norges", "105560", None),                                                    # 비율 미공개
            report("20260303", "capital", "033780", 8.0, name="케이티앤지"),
            report("20241214", "fidelity", "033780", 5.5), report("20241213", "capital", "005930", 9.0),       # 2년의 첫날까지만
            report("20260404", "fidelity", "999990", 8.0), report("20260405", "fidelity", "900000", 8.0)])     # 지금 상장·시가총액 없음
        self.assertTrue(sectors["ready"])
        self.assertEqual(sectors["cap_date"], "2026-12-11")
        self.assertEqual({(h["manager"], h["name"]): (h["ratio"], h["value"], h["axis"], h["sector"], h["sector_en"]) for h in sectors["holdings"]}, {
            ("blackrock", "SK하이닉스"): (5.0, 400000, "chips", "반도체", "Chips"), ("capital", "SK하이닉스"): (6.0, 480000, "chips", "반도체", "Chips"),
            ("capital", "KT&G"): (8.0, 16000, "consumer", "음식료·담배", "Food, drinks & tobacco"),
            ("fidelity", "KT&G"): (5.5, 11000, "consumer", "음식료·담배", "Food, drinks & tobacco")})
        self.assertEqual([axis["key"] for axis in sectors["axes"]], ["chips", "tech", "industry", "health", "consumer", "financials", "other"])

    def test_separate_fidelity_companies_do_not_replace_each_other(self):
        sectors = self.holdings(events=[
            report("20260301", "fidelity", "000660", 7.0, reporter="FMR LLC"), report("20260601", "fidelity", "000660", 4.5),  # FIL은 따로 보고한다
            report("20260302", "fidelity", "105560", 5.5, reporter="FMR LLC"), report("20260602", "fidelity", "105560", 6.5)])
        self.assertEqual(sorted((h["name"], h["ratio"]) for h in sectors["holdings"]), [("KB금융", 5.5), ("KB금융", 6.5), ("SK하이닉스", 7.0)])

    def test_one_unknown_industry_is_shown_as_other_and_asked_again(self):
        """새로 가진 종목 하나의 업종을 못 받았다고 전체 그림을 감추지 않는다. 모르는 몫이 10%를 넘으면 그리지 않는다."""
        held = [report("20261201", "blackrock", "000660", 5.0), report("20261202", "blackrock", "105560", 5.0)]  # 400,000 + 25,000
        sectors = self.holdings(events=held, industry={"000660": "278"})
        self.assertTrue(sectors["ready"])
        self.assertEqual([(h["name"], h["axis"], h["sector"]) for h in sectors["holdings"]], [("KB금융", "other", "기타"), ("SK하이닉스", "chips", "반도체")])
        self.assertFalse(self.holdings(events=held, industry={"105560": "321"})["ready"])
        inv._DATA.update(industry={"000660": "278"}, industry_day="2026-12-13")
        with patch.dict("os.environ", {"DART_KEY": "test"}), patch.object(inv, "threading", INLINE), patch.object(inv.RS, "snapshot", return_value=COMPANIES), \
                patch.object(inv, "collect") as collect, patch.object(inv.S, "_json", return_value={"industryCode": "321"}) as lookup:
            inv.refresh_soon(NOW + timedelta(minutes=10))
            self.assertEqual(inv._DATA["industry"], {"000660": "278", "105560": "321"})
            inv.refresh_soon(NOW + timedelta(minutes=20))  # 다 알면 하루 뒤까지 쉰다
        self.assertEqual((collect.call_count, lookup.call_count), (0, 1))

    def test_sectors_stay_hidden_until_two_years_are_complete(self):
        held = [report("20261201", "blackrock", "000660", 5.0)]
        self.assertEqual(len(self.holdings(events=held)["holdings"]), 1)
        for changes in ({"since": "2024-12-15"}, {"scope": "other"}, {"industry": {}}):
            with self.subTest(changes=changes):
                sectors = self.holdings(events=held, **changes)
                self.assertEqual((sectors["ready"], sectors["holdings"], sectors["cap_date"]), (False, [], None))
        with patch.dict(COMPANIES, clear=True):  # 시가총액을 못 받았다
            self.assertFalse(self.holdings(events=held)["ready"])
        self.assertIsNone(self.holdings(at=None))
        self.assertFalse(self.holdings(events=held, industry={"000660": ""})["ready"])  # 번호가 빈 답은 모르는 것이다
        self.assertEqual(self.holdings(events=held, industry={"000660": "25"})["holdings"][0]["axis"], "other")  # 네이버의 '기타'

    def test_every_industry_has_one_axis_and_three_languages(self):
        numbers = [number for *_, group in inv.SECTORS for number in group]
        self.assertEqual((len(numbers), len(set(numbers))), (78, 78))  # 네이버 업종 79개에서 '기타'만 뺀 것
        self.assertEqual({axis for axis, *_ in inv.SECTORS}, {key for key, *_ in inv.AXES})
        chinese = (server.WEB / "i18n-zh.js").read_text(encoding="utf-8")
        for _, ko, en in [*inv.AXES, inv._OTHER, *(row[:3] for row in inv.SECTORS)]:
            self.assertRegex(en, r"^[A-Z][A-Za-z,& ]+$")
            self.assertIn(f'  "{ko}": "', chinese)

    def test_history_is_collected_once_and_resumes_where_it_stopped(self):
        old = {**LISTING, "rcept_no": "20250610000001", "corp_code": "00164779", "stock_code": "000660", "corp_name": "SK하이닉스"}
        figures = {**RAW, "rcept_no": old["rcept_no"], "rcept_dt": "2025-06-10", "corp_code": old["corp_code"], "corp_name": "SK하이닉스"}
        windows, companies = [], []
        broken = [True]

        def request(path, **params):
            if path == "majorstock.json":
                companies.append(params["corp_code"])
                return {"status": "000", "list": [figures if params["corp_code"] == old["corp_code"] else RAW]}
            if broken and len(windows) == 3:
                raise OSError("network")
            windows.append((params["bgn_de"], params["end_de"]))
            rows = [row for row in (LISTING, old, {**old, "rcept_no": "20250611000009"})  # 마지막 것은 수치가 끝내 없는 공시
                    if params["bgn_de"] <= row["rcept_no"][:8] <= params["end_de"]]
            return {"status": "000", "total_page": 1, "list": rows} if rows else {"status": "013"}

        with patch.dict("os.environ", {"DART_KEY": "test"}), patch.object(inv, "threading", INLINE), \
                patch.object(inv, "_request", side_effect=request), patch.object(inv.RS, "snapshot", return_value=COMPANIES), \
                patch.object(inv.S, "_json", return_value={"industryCode": "278"}) as industry, \
                patch.object(inv.S, "now_kst", return_value=NOW):
            inv.refresh_soon(NOW)
            self.assertEqual(windows, [("20260915", "20261213"), ("20260816", "20260914"), ("20260717", "20260815")])
            self.assertEqual(json.loads(inv.PATH.read_text())["since"], "2026-07-17")  # 받은 데까지는 적어 둔다
            self.assertEqual((inv.view()["status"], len(inv.view()["events"]), inv.view()["sectors"]["ready"]), ("ready", 1, False))
            broken.clear()
            inv.refresh_soon(NOW + timedelta(minutes=5))  # 같은 곳을 10분 안에 다시 두드리지 않는다
            self.assertEqual(len(windows), 3)
            inv.refresh_soon(NOW + timedelta(minutes=10))
            days = [tuple(datetime.strptime(day, "%Y%m%d") for day in window) for window in windows]
            for (start, _), (_, end) in zip(days, days[1:]):
                self.assertEqual(end, start - timedelta(days=1))  # 빈 날도 겹치는 날도 없다
            self.assertEqual(days[-1][0].date().isoformat(), TWO_YEARS)
            self.assertEqual(len(companies), 2)
            view = inv.view()
            self.assertEqual([event["code"] for event in view["events"]], ["005930"])  # 공시 목록은 그대로 90일 치
            self.assertTrue(view["sectors"]["ready"])
            self.assertEqual({h["name"] for h in view["sectors"]["holdings"]}, {"삼성전자", "SK하이닉스"})
            done = len(windows), industry.call_count
            inv.refresh_soon(NOW + timedelta(hours=2))  # 다 모았으면 하루 뒤까지 쉰다
            self.assertEqual((len(windows), industry.call_count), done)
            inv.refresh_soon(NOW + timedelta(days=1))  # 다음 날은 90일 치만 새로 받고 지난 것은 저장본을 쓴다
            self.assertEqual(windows[done[0]:], [("20260916", "20261214")])
            self.assertEqual(len(inv._DATA["events"]), 2)
        inv.load()
        self.assertEqual(inv._DATA["since"], TWO_YEARS)

    def test_collect_keeps_older_reports_but_refills_after_a_long_gap(self):
        kept = [report("20260301", "blackrock", "000660", 5.0)]
        inv._DATA = {**inv._DATA, "through": "2026-12-12", "since": "2024-12-01", "scope": inv.SCOPE,
                     "events": [*kept, report("20241213", "capital", "105560", 6.0), report("20261120", "capital", "033780", 6.0)]}
        with patch.object(inv, "_request", return_value={"status": "013"}):
            data = inv.collect(NOW)
            self.assertEqual(data["events"], kept)  # 2년보다 오래된 것과, 90일 안인데 목록에서 사라진 것(취소)은 뺀다
            self.assertEqual(data["since"], "2024-12-01")
            inv._DATA["through"] = "2026-09-15"
            self.assertEqual(inv.collect(NOW)["since"], "2024-12-01")
            inv._DATA["through"] = "2026-09-14"  # 그날 수집한 뒤에 접수된 공시가 비었을 수 있다
            self.assertEqual(inv.collect(NOW)["since"], "2026-09-15")
            inv._DATA.update(through="2026-12-12", scope="other")  # 추적 기관이 바뀌었다
            self.assertEqual(inv.collect(NOW)["since"], "2026-09-15")

    def test_cache_from_before_sectors_is_shown_and_refreshed_at_once(self):
        event = inv.event_of(RAW, LISTING)
        inv.PATH.write_text(json.dumps({"at": NOW.isoformat(), "through": "2026-12-13", "events": [event], "partial": False, "errors": []}))
        inv.load()
        with patch.object(inv.S, "now_kst", return_value=NOW):
            self.assertEqual((inv.view()["status"], len(inv.view()["events"])), ("ready", 1))
        with patch.dict("os.environ", {"DART_KEY": "test"}), patch.object(inv, "threading", INLINE), \
                patch.object(inv, "_backfill"), patch.object(inv, "_request", return_value={"status": "013"}) as request:
            inv.refresh_soon(NOW + timedelta(minutes=1))
        self.assertEqual(request.call_count, 1)
        self.assertEqual(inv._DATA["scope"], inv.SCOPE)

    def test_cache_follows_the_registered_names(self):
        """등록 이름을 지우거나 다른 기관으로 옮기면, 저장해 둔 지난 보고도 그대로 따라간다."""
        events = [report("20260301", "blackrock", "000660", 5.0), report("20260302", "blackrock", "105560", 6.0, reporter="Removed Alias LLC"),
                  {**report("20260303", "norges", "033780", 7.0), "manager": "retired"}]
        inv.PATH.write_text(json.dumps({"at": NOW.isoformat(), "through": "2026-12-13", "since": TWO_YEARS, "scope": inv.SCOPE,
                                        "events": events, "partial": False, "errors": []}))
        inv.load()
        self.assertEqual([(e["manager"], e["code"]) for e in inv._DATA["events"]], [("blackrock", "000660"), ("norges", "033780")])

    def test_known_industry_survives_a_failed_lookup(self):
        inv._DATA = {**inv._DATA, "industry": {"000660": "278", "033780": "275"}, "events": [
            report("20261201", "blackrock", "000660", 5.0), report("20261202", "blackrock", "105560", 6.0)]}
        asked = []

        def lookup(url):
            asked.append(url.split("/")[-2])
            if "000660" in url:
                if failure:
                    raise OSError("network")
                return {"stockName": "SK하이닉스"}  # 정상 답인데 업종 번호만 없다
            return {"industryCode": 321}
        with patch.object(inv.RS, "snapshot", return_value=COMPANIES), patch.object(inv.S, "_json", side_effect=lookup):
            for failure in (True, False):
                with self.subTest(failure=failure):
                    asked.clear()
                    inv._DATA.update(industry={"000660": "278", "033780": "275"}, industry_day="2026-12-12")
                    inv._classify(NOW.date())
                    self.assertEqual(sorted(asked), ["000660", "105560"])  # 하루 한 번은 모두
                    self.assertEqual(inv._DATA["industry"], {"000660": "278", "105560": "321"})  # 이제 안 가진 종목은 지운다
                    asked.clear()
                    inv._classify(NOW.date())
                    self.assertEqual(asked, [])  # 10분마다 다시 시도할 때 아는 것을 또 묻지 않는다
                    del inv._DATA["industry"]["105560"]
                    inv._classify(NOW.date())
                    self.assertEqual(asked, ["105560"])  # 모르는 것만 묻는다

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
