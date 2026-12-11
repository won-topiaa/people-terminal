import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import server
from terminal import sources as S
from terminal import targets as TG

TODAY = date(2026, 12, 11)
NOW = datetime(2026, 12, 11, 20, 0, tzinfo=S.KST)
DIRECTORY = {"삼성전자": {"code": "005930", "name": "삼성전자"}, "SK하이닉스": {"code": "000660", "name": "SK하이닉스"}}


def item(i, title):
    return {"key": f"k{i}", "title": title, "source": "연합뉴스", "link": f"https://example.org/{i}",
            "published": f"2026-12-{10 - i:02d}T09:00:00+09:00"}


class AmountTest(unittest.TestCase):
    def test_korean_amounts_in_headlines(self):
        cases = {"삼전닉스 30만9천원·160만원": {309000, 1600000}, "코스피 1만 2027년 전망": {10000},
                 "목표가 9만→10만원": {90000, 100000}, "코스피 4,600~5,200 밴드": {4600, 5200},
                 "코스피 5천 간다": {5000}, "12.5만원": {125000}, "2026년 3분기 20% 상향 1.5배": set()}
        for title, want in cases.items():
            self.assertEqual(TG.amounts(title), want, title)


class SanitizeTest(unittest.TestCase):
    def test_keeps_only_extractions_backed_by_the_headline(self):
        items = [item(0, "골드만삭스, 삼전 목표가 30만9천원→35만원 상향"),
                 item(1, "모건스탠리 \"SK하이닉스 목표가 160만원\""),
                 item(2, "JP모건 코스피 목표 5,000…강세 시 6,000"),
                 item(3, "키움증권 \"내년 코스피 밴드 4,200~5,200\""),
                 item(4, "코스닥 1000 간다…씨티 전망"),
                 item(5, "NH투자증권 \"코스피 상단 9,200선\"")]
        got = TG.Extracted(stock_targets=[
            TG.StockTarget(id=0, broker="goldman", company="삼성전자", target=350000, previous=309000),
            TG.StockTarget(id=0, broker="goldman", company="삼성전자", target=400000),          # 제목에 없는 숫자
            TG.StockTarget(id=1, broker="citi", company="SK하이닉스", target=1600000),          # 제목에 없는 증권사
            TG.StockTarget(id=1, broker="morgan_stanley", company="삼성전자", target=1600000),   # 제목에 없는 종목
            TG.StockTarget(id=1, broker="morgan_stanley", company="LG전자", target=1600000),     # 목록에 없는 종목
            TG.StockTarget(id=1, broker="morgan_stanley", company="SK하이닉스", target=1600000),
            TG.StockTarget(id=9, broker="goldman", company="삼성전자", target=350000)],          # 없는 번호
            kospi_targets=[
            TG.KospiTarget(id=2, broker="JP모건", target=6000, horizon="12개월", scenario="bull"),
            TG.KospiTarget(id=3, broker="키움증권", target=5200, low=4200, horizon="내년"),
            TG.KospiTarget(id=3, broker="키움증권", target=5300),                                 # 제목에 없는 숫자
            TG.KospiTarget(id=4, broker="씨티", target=1000),                                     # 코스피가 아니다
            TG.KospiTarget(id=2, broker="삼성증권", target=5000, scenario="weird"),               # 제목에 없는 증권사
            TG.KospiTarget(id=5, broker="NH투자증권", target=9200, scenario="bull")])             # '상단'은 강세가 아니다
        stocks, kospi = TG.sanitize(got, items, DIRECTORY)
        self.assertEqual([(s["code"], s["broker"], s["target"], s["previous"]) for s in stocks],
                         [("005930", "goldman", 350000, 309000), ("000660", "morgan_stanley", 1600000, None)])
        self.assertEqual(stocks[0]["link"], "https://example.org/0")
        self.assertEqual([(k["broker"], k["target"], k["low"], k["scenario"]) for k in kospi],
                         [("jpmorgan", 6000, None, "bull"), ("키움증권", 5200, 4200, "base"), ("NH투자증권", 9200, None, "base")])

    def test_relevant_titles_need_a_number_and_a_target(self):
        self.assertTrue(TG.relevant({"title": "골드만삭스, 삼성전자 목표가 35만원"}))
        self.assertTrue(TG.relevant({"title": "코스피 5000 간다…NH투자증권 전망"}))
        self.assertFalse(TG.relevant({"title": "골드만삭스, 삼성전자 목표가 상향"}))
        self.assertFalse(TG.relevant({"title": "골드만삭스 3분기 실적 발표"}))


class ViewTest(unittest.TestCase):
    def setUp(self):
        rec = lambda target, day: {"target": target, "previous": None, "date": f"2026-{day}", "title": "제목",
                                   "source": "연합뉴스", "link": "https://example.org/x"}
        data = {"stocks": {"005930": {"goldman": rec(350000, "12-01"), "citi": rec(9000000, "12-02"), "jpmorgan": rec(300000, "05-01")}},
                "kospi": {"morgan_stanley": {**rec(6000, "12-01"), "low": None, "horizon": "", "scenario": "bull", "title": "MS 코스피 강세 6000"},
                          "키움증권": {**rec(5200, "11-20"), "low": 4200, "horizon": "내년", "scenario": "bull"},  # 예전에 잘못 붙은 강세
                          "삼성증권": {**rec(5500, "07-01"), "low": None, "horizon": "", "scenario": "base"},
                          "씨티": {**rec(50000, "12-05"), "low": None, "horizon": "", "scenario": "base"}},
                "ai_at": "2026-12-11T09:00:00+09:00"}
        for p in (patch.object(TG, "_DATA", data), patch.object(TG.HE, "want")):
            p.start()
            self.addCleanup(p.stop)

    def test_us_targets_drop_old_and_implausible_numbers(self):
        out = TG.us_targets("005930", TODAY, 180000)
        self.assertEqual([(x["broker_en"], x["region"], x["target"]) for x in out], [("Goldman Sachs", "US", 350000)])
        self.assertEqual(out[0]["source_en"], "Yonhap")

    def test_kospi_view_sorts_korean_brokers_first_and_drops_old_or_far_targets(self):
        view = TG.kospi_view(TODAY, 4800)
        self.assertEqual([(x["broker_en"], x["region"], x["target"], x["scenario"]) for x in view["items"]],
                         [("Kiwoom Securities", "KR", 5200, "base"), ("Morgan Stanley", "US", 6000, "bull")])
        self.assertEqual(view["days"], TG.KOSPI_DAYS)
        self.assertIsNone(TG.kospi_view(date(2027, 12, 1), 4800))


class KoreanBrokerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(TG, "REPORTS_PATH", Path(tmp.name) / "reports.json"), patch.object(TG, "_REPORTS", {}),
                  patch.object(TG, "_KR", S.TTLCache(max_items=10)), patch.object(TG.HE, "want_sources")):
            p.start()
            self.addCleanup(p.stop)

    def test_latest_report_per_broker_within_half_a_year(self):
        reports = [{"brokerName": "키움증권", "writeDate": "2026-12-01", "researchId": 3, "title": "새 리포트"},
                   {"brokerName": "키움증권", "writeDate": "2026-11-01", "researchId": 2, "title": "지난 리포트"},
                   {"brokerName": "하나증권", "writeDate": "2026-11-15", "researchId": 4, "title": "목표가 없음"},
                   {"brokerName": "대신증권", "writeDate": "2026-03-01", "researchId": 1, "title": "오래된 리포트"}]
        details = {3: {"goalPrice": "250,000", "opinion": "매수", "priceAtWriteDate": "200000"},
                   4: {"goalPrice": "0", "opinion": "Not Rated"}}
        calls = []

        def fake(url):
            calls.append(url)
            if "/research/stock/" in url:
                return reports
            return {"researchContent": details[int(url.rsplit("/", 1)[1])]}

        with patch.object(TG, "_get", side_effect=fake):
            out = TG.kr_targets("005930", TODAY)
            self.assertEqual(TG.kr_targets("005930", TODAY), out)  # 6시간 캐시
        self.assertEqual(len(calls), 3)
        self.assertEqual(out, [{"broker": "키움증권", "broker_en": "Kiwoom Securities", "region": "KR", "target": 250000,
                                "opinion": "매수", "opinion_en": "Buy", "price_then": 200000, "date": "2026-12-01",
                                "title": "새 리포트", "url": "https://m.stock.naver.com/investment/research/company/3"}])
        self.assertTrue(TG.REPORTS_PATH.exists())


class TargetsApiTest(unittest.TestCase):
    def test_code_is_checked_and_price_is_attached(self):
        view = {"code": "005930", "days": 180, "kr": [], "us": [], "error": None}
        with patch.object(server.WL, "quote", return_value={"price": 180000}), \
             patch.object(server.TG, "stock_view", return_value=view) as stock_view, \
             patch.object(server.HE, "refresh_soon"):
            client = TestClient(server.app)
            try:
                self.assertEqual(client.get("/api/stock/targets?code=abc").status_code, 400)
                r = client.get("/api/stock/targets?code=005930")
            finally:
                client.close()
        self.assertEqual(r.json(), {**view, "price": 180000})
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(stock_view.call_args.args[2], 180000)


if __name__ == "__main__":
    unittest.main()
