"""네트워크 없이 도는 순수 로직 시험.  .venv/bin/python -m unittest -v"""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from terminal import briefing as B
from terminal import news as N
from terminal import etf as E
from terminal import life as L
from terminal import semi as SM
from terminal import watch as WL
from terminal import world as W
from terminal.sources import KST


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=KST)


def market(kospi=1.0, kosdaq=0.5, foreign=-1000.0, rise=500, fall=300, vix=20.0, spark=None):
    return {
        "indices": [
            {"key": "KOSPI", "name": "코스피", "value": 5000.0, "change_pct": kospi, "spark": spark or [5000.0] * 20, "status": "CLOSE"},
            {"key": "KOSDAQ", "name": "코스닥", "value": 700.0, "change_pct": kosdaq, "spark": [700.0] * 20, "status": "CLOSE"},
            {"key": ".VIX", "name": "VIX", "value": vix, "change_pct": 0.0, "spark": [], "status": "OPEN"},
        ],
        "macro": [],
        "flows": [{"market": "KOSPI", "date": "2026-11-18", "foreign": foreign, "institution": 2000.0,
                   "individual": -1000.0, "rise": rise, "fall": fall, "steady": 10}],
        "leaders": {"KR": [], "US": []},
    }


class ModeTest(unittest.TestCase):
    def test_weekday_windows(self):
        self.assertEqual(B.mode_for(at("2026-11-19T06:29")), "EVENING")
        self.assertEqual(B.mode_for(at("2026-11-19T06:30")), "MORNING")
        self.assertEqual(B.mode_for(at("2026-11-19T09:00"), "2026-11-18"), "LIVE")  # 9시 정각엔 아직 어제 값일 수 있다
        self.assertEqual(B.mode_for(at("2026-11-19T15:49"), "2026-11-19"), "LIVE")
        self.assertEqual(B.mode_for(at("2026-11-19T15:50"), "2026-11-19"), "EVENING")

    def test_weekend_and_holiday(self):
        self.assertEqual(B.mode_for(at("2026-11-21T07:00")), "MORNING")   # 토요일 아침 = 금요일 밤 미국장
        self.assertEqual(B.mode_for(at("2026-11-21T09:00")), "WEEKEND")   # 토요일 낮부터 주말 브리핑
        self.assertEqual(B.mode_for(at("2026-11-22T07:00")), "WEEKEND")   # 일요일 아침
        self.assertEqual(B.mode_for(at("2026-11-23T06:29")), "WEEKEND")   # 월요일 첫 브리핑 전까지
        self.assertEqual(B.mode_for(at("2026-11-23T06:30")), "MORNING")
        self.assertEqual(B.mode_for(at("2026-11-21T03:00")), "EVENING")   # 토요일 새벽은 금요일 퇴근 브리핑 그대로
        self.assertEqual(B.mode_for(at("2026-12-25T10:00"), "2026-12-24"), "EVENING")  # 휴장일

    def test_slots(self):
        self.assertEqual(B.current_slot(at("2026-11-19T03:00")), "2026-11-18 15:50")
        self.assertEqual(B.current_slot(at("2026-11-19T06:30")), "2026-11-19 06:30")
        self.assertEqual(B.current_slot(at("2026-11-19T13:10")), "2026-11-19 12:00")


def week_market():
    """11/16~11/20 한 주. 지난주 마지막 종가(11/13) 100 → 이번 주 90."""
    days = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    m = market(spark=[101.0, 100.0, 99.0, 98.0, 97.0, 95.0, 90.0])
    m["indices"][0]["days"] = days
    m["indices"].append({"key": ".IXIC", "name": "나스닥", "value": 200.0, "change_pct": -5.0, "status": "CLOSE",
                         "as_of": "2026-11-20T17:15:59-05:00", "spark": [210.0, 200.0, 190.0], "days": ["2026-11-06", "2026-11-13", "2026-11-20"]})
    m["indices"].append({"key": ".INX", "name": "S&P 500", "value": 7000.0, "change_pct": -3.0, "status": "CLOSE",
                         "as_of": "2026-11-20T16:35:54-05:00", "spark": [7000.0], "days": ["2026-11-20"]})
    m["fetched_at"] = "2026-11-21T09:00:00+09:00"
    return m


class WeekendTest(unittest.TestCase):
    EVENTS = [{"date": "2026-11-26", "time_kst": "오전", "title": "금통위 금리 결정", "why": "", "source": "", "stars": 3},
              {"date": "2026-12-04", "time_kst": "22:30", "title": "미 고용보고서", "why": "", "source": "", "stars": 3}]

    def setUp(self):
        import terminal.sources as S
        from datetime import date
        self.S, self.real = S, S.checkpoints

        def fake(today, days=30, limit=4):
            out = [{**e, "d_day": (date.fromisoformat(e["date"]) - today).days} for e in self.EVENTS]
            return [e for e in out if 0 <= e["d_day"] <= days][:limit]
        S.checkpoints = fake

    def tearDown(self):
        self.S.checkpoints = self.real

    def test_one_slot_for_the_whole_weekend(self):
        slots = {B.slot_for("WEEKEND", at(t)) for t in ("2026-11-21T09:00", "2026-11-22T15:50", "2026-11-23T06:00")}
        self.assertEqual(slots, {"2026-11-21 주말"})
        self.assertEqual(B.slot_for("EVENING", at("2026-11-20T16:00")), "2026-11-20 15:50")

    def test_week_change_from_last_week_close(self):
        w = B.week_change(week_market()["indices"][0])
        self.assertEqual((w["from"], w["to"], w["change_pct"]), ("2026-11-13", "2026-11-20", -10.0))
        self.assertEqual([x["date"] for x in w["daily"]][:1] + [w["daily"][-1]["change_pct"]], ["2026-11-16", -5.26])
        self.assertIsNone(B.week_change({"spark": [1.0, 2.0], "days": ["2026-11-20"]}))  # 날짜 수가 안 맞으면 계산 안 함

    def test_week_summary_skips_indices_without_this_week(self):
        m = week_market()
        rows = B.week_summary(m, at("2026-11-22T10:00"))["indices"]
        self.assertEqual([r["key"] for r in rows], ["KOSPI", ".IXIC"])  # 코스닥은 날짜 없음, S&P는 지난주 종가 없음
        self.assertIsNone(B.week_summary(m, at("2026-11-28T10:00")))     # 그다음 주말이면 '이번 주'가 아니다

    def test_us_quiet(self):
        m = week_market()
        self.assertEqual(B.us_quiet(m, at("2026-11-23T07:00")), "weekend")  # 월요일 아침: 금요일 뒤로 안 열림
        self.assertIsNone(B.us_quiet(m, at("2026-11-21T07:00")))             # 토요일 아침: 금요일 밤 미국장
        m["indices"][-1]["as_of"] = "2026-11-25T16:00:00-05:00"
        self.assertEqual(B.us_quiet(m, at("2026-11-27T07:00")), "holiday")  # 추수감사절 다음 날
        self.assertEqual(B.news_key("MORNING", m, at("2026-11-27T07:00")), "WEEKEND")
        self.assertEqual(B.news_key("LIVE", m, at("2026-11-27T10:00")), "LIVE")

    def test_week_events(self):
        ev = B.week_events(at("2026-11-21T10:00"))
        self.assertEqual((ev["label"], [e["title"] for e in ev["events"]]), ("다음 주", ["금통위 금리 결정"]))
        self.assertEqual(B.week_events(at("2026-11-23T07:00"))["label"], "이번 주")
        ev = B.week_events(at("2026-11-27T10:00"))  # 그 주에 남은 일정이 없으면 가장 가까운 것
        self.assertEqual((ev["label"], ev["events"][0]["title"]), ("다음 큰 일정", "미 고용보고서"))

    def test_rule_lines(self):
        m, now = week_market(), at("2026-11-21T10:00")
        cl = [{"headline": "코스피 급락", "count": 3, "articles": []}]
        lines = B.rule_lines("WEEKEND", m, cl, B.week_summary(m, now), B.week_events(now))
        self.assertEqual(lines, ["이번 주 코스피 -10.00%, 나스닥 -5.00%.", "핵심 이슈: 코스피 급락", "다음 주: 11/26(목) 금통위 금리 결정."])
        mon = at("2026-11-23T07:00")
        lines = B.rule_lines("MORNING", m, cl, None, B.week_events(mon), B.us_quiet(m, mon))
        self.assertEqual(lines[0], "주말이라 미국장은 쉬었습니다. 11/20(금) 나스닥 -5.00%.")
        self.assertEqual(lines[2], "이번 주: 11/26(목) 금통위 금리 결정.")

    def test_redo_only_for_new_big_story_after_two_hours(self):
        def items(titles):
            return [{"id": i, "title": t, "source": f"s{i}", "link": "", "published": None} for i, t in enumerate(titles)]
        old = items(["코스피 급락 마감", "코스피 급락에 사이드카"])
        new = old + items(["엔비디아 실적 쇼크 여파 계속", "엔비디아 실적 쇼크 주말 반응", "엔비디아 실적 쇼크 해외 반응"])
        b = B.make_briefing("WEEKEND", week_market(), old, at("2026-11-21T09:00"), "정기")
        self.assertNotIn("seen", __import__("terminal.build", fromlist=["x"]).assemble(
            week_market(), old, b, at("2026-11-21T09:00"), None)["briefing"])  # 화면엔 안 보냄
        self.assertIsNone(B.weekend_redo(b, new, at("2026-11-21T10:30")))          # 2시간 안
        self.assertIsNone(B.weekend_redo(b, old, at("2026-11-21T12:00")))          # 새 이슈 없음
        self.assertIn("엔비디아", B.weekend_redo(b, new, at("2026-11-21T12:00")))


class CloseWordTest(unittest.TestCase):
    def test_evening_before_close_says_ongoing(self):
        m = market()
        m["indices"][0]["status"] = "OPEN"   # 수능일 15:50, 장은 16:30에 끝남
        self.assertIn("하락 중" if m["indices"][0]["change_pct"] < 0 else "상승 중", B.rule_lines("EVENING", m, [])[0])
        m["indices"][0]["status"] = "CLOSE"
        self.assertIn("마감", B.rule_lines("EVENING", m, [])[0])


class BitcoinUsdTest(unittest.TestCase):
    def setUp(self):
        from terminal import sources as S
        S._COINBASE_DOWN["until"] = 0.0
        S._HISTORY.clear()
        self.addCleanup(S._COINBASE_DOWN.update, {"until": 0.0})
        self.addCleanup(S._HISTORY.clear)

    def test_recovers_from_connection_reset(self):
        from io import BytesIO
        from unittest import mock
        from urllib3.connectionpool import HTTPSConnectionPool
        from urllib3.exceptions import ProtocolError
        from urllib3.response import HTTPResponse
        from terminal import sources as S

        reset = ProtocolError("Connection aborted.", ConnectionResetError(104, "Connection reset by peer"))
        response = HTTPResponse(body=BytesIO(b'{"price": "90000"}'), status=200, preload_content=False)
        with mock.patch.object(HTTPSConnectionPool, "_make_request", side_effect=[reset, response]) as request:
            self.assertEqual(S._json(f"{S.COINBASE}/ticker"), {"price": "90000"})
        self.assertEqual(request.call_count, 2)

    def test_persistent_connection_reset_remains_an_error(self):
        from unittest import mock
        from urllib3.connectionpool import HTTPSConnectionPool
        from urllib3.exceptions import ProtocolError
        from terminal import sources as S

        reset = ProtocolError("Connection aborted.", ConnectionResetError(104, "Connection reset by peer"))
        errors = []
        with mock.patch.object(HTTPSConnectionPool, "_make_request", side_effect=reset) as request, \
                mock.patch("urllib3.util.retry.time.sleep"):
            result = S._safe(S.bitcoin_usd, errors=errors, label="비트코인(달러)")
        self.assertIsNone(result)
        self.assertEqual(request.call_count, 6)  # 코인베이스 3번 + 크라켄 3번
        self.assertEqual(len(errors), 1)
        self.assertIn("Coinbase ConnectionError", errors[0])
        self.assertIn("Kraken ConnectionError", errors[0])

    def test_busy_or_maintenance_answers_are_retried(self):
        """503(점검)·429 같은 응답도 잠깐 쉬고 다시. Retry-After는 따르지 않는다(1분 수집을 붙잡지 않게)."""
        from io import BytesIO
        from unittest import mock
        from urllib3.connectionpool import HTTPSConnectionPool
        from urllib3.response import HTTPResponse
        from terminal import sources as S

        busy = lambda: HTTPResponse(body=BytesIO(b'{"message":"maintenance"}'), status=503, headers={"Retry-After": "3600"}, preload_content=False)
        ok = HTTPResponse(body=BytesIO(b'{"price": "90000"}'), status=200, preload_content=False)
        with mock.patch.object(HTTPSConnectionPool, "_make_request", side_effect=[busy(), busy(), ok]) as request, \
                mock.patch("urllib3.util.retry.time.sleep") as sleep:
            self.assertEqual(S._json(f"{S.COINBASE}/ticker"), {"price": "90000"})
        self.assertEqual(request.call_count, 3)
        self.assertTrue(all(c.args[0] < 5 for c in sleep.call_args_list))
        with mock.patch.object(HTTPSConnectionPool, "_make_request", side_effect=[busy(), busy(), busy()]), \
                mock.patch("urllib3.util.retry.time.sleep"):
            with self.assertRaises(S.requests.HTTPError):  # 다 실패하면 이유(503)가 남는 HTTPError
                S._json(f"{S.COINBASE}/ticker")

    def test_falls_back_to_kraken_and_checks_coinbase_again_later(self):
        from unittest import mock
        from terminal import sources as S
        kraken = {"value": 47000.0, "note": "Kraken BTC/USD, change since 00:00 UTC"}
        down = S.requests.HTTPError("503 Server Error")
        with mock.patch.object(S, "bitcoin_usd_coinbase", side_effect=down) as cb, \
                mock.patch.object(S, "bitcoin_usd_kraken", return_value=kraken) as kr, mock.patch.object(S.time, "time", return_value=1000.0):
            self.assertEqual(S.bitcoin_usd(), kraken)
            self.assertEqual(S.bitcoin_usd(), kraken)  # 5분 안엔 코인베이스를 다시 두드리지 않는다
        self.assertEqual((cb.call_count, kr.call_count), (1, 2))
        with mock.patch.object(S, "bitcoin_usd_coinbase", return_value={"value": 1.0}) as cb, \
                mock.patch.object(S.time, "time", return_value=1000.0 + S.COINBASE_PAUSE):
            self.assertEqual(S.bitcoin_usd(), {"value": 1.0})  # 쉬는 시간이 지나면 다시 코인베이스
        self.assertEqual(S._COINBASE_DOWN["until"], 0.0)

    def test_kraken_quote_compares_with_todays_utc_open(self):
        from datetime import timezone
        from unittest import mock
        from terminal import sources as S
        now = datetime.now(timezone.utc)
        today = int(datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp())
        ticker = {"error": [], "result": {"XXBTZUSD": {"c": ["47165.0", "0.1"], "o": "45700.0"}}}
        ohlc = {"error": [], "result": {"XXBTZUSD": [[today - 2 * 86400, "1", "1", "1", "44000.0", "1", "1", 1],
                                                   [today - 86400, "1", "1", "1", "45700.0", "1", "1", 1],
                                                   [today, "45700.0", "1", "1", "47000.0", "1", "1", 1]], "last": today}}
        with mock.patch.object(S, "_json", side_effect=lambda url: ohlc if "OHLC" in url else ticker):
            q = S.bitcoin_usd_kraken()
        self.assertEqual((q["value"], q["change"], q["change_pct"], q["currency"]), (47165.0, 1465.0, 3.21, "USD"))
        self.assertEqual(q["spark"], [44000.0, 45700.0, 47165.0])  # 오늘 일봉 대신 현재가
        self.assertIn("Kraken", q["note"])
        with mock.patch.object(S, "_json", return_value={"error": ["EGeneral:Unavailable"], "result": {}}):
            with self.assertRaisesRegex(ValueError, "Kraken error"):
                S.bitcoin_usd_kraken()

    def test_coinbase_quote_compares_with_todays_utc_open(self):
        from datetime import timezone
        from unittest import mock
        from terminal import sources as S
        now = datetime.now(timezone.utc)
        today = int(datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp())
        candles = [[today, 50000, 53000, 50000.0, 52000.0, 1], [today - 86400, 49000, 51000, 49500, 49800.0, 1],
                   [today - 2 * 86400, 48000, 50000, 48500, 49000.0, 1]]
        ticker = {"price": "52215.07", "time": "2026-12-04T13:31:49.112202708Z"}
        with mock.patch.object(S, "_json", return_value=ticker), mock.patch.object(S, "_history", return_value=candles):
            q = S.bitcoin_usd()
        self.assertEqual((q["value"], q["change"], q["change_pct"], q["currency"]), (52215.07, 2215.07, 4.43, "USD"))
        self.assertEqual(q["spark"], [49000.0, 49800.0, 52215.07])  # 오늘 일봉 종가 대신 현재가
        self.assertEqual(q["as_of"], "2026-12-04T22:31:49+09:00")
        self.assertEqual(B.value_text_en({"key": "btc", "value": 71098000.0, "usd": q}), "$52,215")
        self.assertEqual(B.value_text_en({"key": "btc", "value": 71098000.0}), "₩71,098,000")


class SurgeTest(unittest.TestCase):
    def test_thresholds_fire_once_per_level(self):
        self.assertEqual(B.surge_marks(market(kospi=1.4), "d"), {})
        m1 = B.surge_marks(market(kospi=-1.6), "d")
        self.assertIn("d:KOSPI:down:0", m1)
        m2 = B.surge_marks(market(kospi=-2.6), "d")
        self.assertIn("d:KOSPI:down:1", m2)
        self.assertIn("2026-11-18:foreign:sell:1", B.surge_marks(market(foreign=-5200), "2026-11-18"))
        self.assertEqual(B.surge_marks(market(foreign=-4900), "2026-11-18"), {})

    def test_previous_session_numbers_are_not_todays_surge(self):
        # 장 전엔 네이버가 지난 거래일 등락·수급을 그대로 준다. 오늘 표시로 남기면 장중 급변 때 긴급 브리핑이 막힌다
        m = market(kospi=-2.0, foreign=-5200)
        m["indices"][0]["as_of"] = "2026-11-18T15:30:00+09:00"
        self.assertEqual(B.surge_marks(m, "2026-11-19"), {})
        self.assertEqual(set(B.surge_marks(m, "2026-11-18")), {"2026-11-18:KOSPI:down:0", "2026-11-18:foreign:sell:1"})


class RetryOnFailTest(unittest.TestCase):
    def test_failure_retries_every_ten_minutes_until_success_then_regular_cycle(self):
        from datetime import timedelta
        from terminal import life, sources as S

        every = timedelta(hours=6)
        retry = S.RetryOnFail()
        self.assertEqual(retry.wait(every, failed=True), timedelta(minutes=10))  # 다시 켠 뒤 남은 오류도 10분 뒤
        steps = []
        for failed in (True, True, True, False, False):
            retry.record(failed)
            steps.append((retry.gap(every), retry.wait(every, failed)))
        ten = timedelta(minutes=10)
        # 실패하면 받을 때까지 10분마다(두 번째·세 번째 실패 뒤에도 6시간을 기다리지 않는다), 받으면 원래 주기
        self.assertEqual(steps, [(ten, ten), (ten, ten), (ten, ten), (ten, every), (ten, every)])
        self.assertEqual(retry.fails, 0)
        self.assertEqual(retry.wait(timedelta(minutes=5), failed=True), timedelta(minutes=5))  # 주기가 더 짧으면 주기
        self.assertEqual([life.retry_after(t) for t in (86400, 6 * 3600, 50)], [600, 600, 50])


class GoogleNewsPauseTest(unittest.TestCase):
    def test_429_pauses_every_google_news_caller(self):
        import requests
        from unittest import mock
        from terminal import sources as S
        self.addCleanup(setattr, S._GNEWS, "paused_until", 0.0)
        limited = requests.Response()
        limited.status_code = 429
        with mock.patch("requests.adapters.HTTPAdapter.send", return_value=limited) as send:
            self.assertEqual(S._S.get("https://news.google.com/rss/search?q=a").status_code, 429)
            self.assertTrue(S.gnews_paused())
            with self.assertRaises(S.GoogleNewsPaused):
                W._S.get("https://news.google.com/rss/search?q=b")  # 해외 기사도 같은 세션: 15분 동안 묻지 않는다
            self.assertEqual(send.call_count, 1)
            S._S.get("https://m.stock.naver.com/x")  # 다른 곳은 그대로
            self.assertEqual(send.call_count, 2)

    def test_google_requests_are_spaced_across_callers(self):
        import time
        from concurrent.futures import ThreadPoolExecutor
        from unittest import mock
        from terminal import sources as S

        adapter = S._GoogleNews()
        starts = []

        def send(*args, **kwargs):
            starts.append(time.monotonic())
            return mock.Mock(status_code=200)

        with mock.patch.object(S, "GNEWS_SPACING", 0.03), \
             mock.patch("requests.adapters.HTTPAdapter.send", side_effect=send), \
             ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: adapter.send(None), range(3)))
        self.assertEqual(len(starts), 3)
        self.assertGreaterEqual(starts[-1] - starts[0], 0.055)

    def test_rate_limit_wakes_waiting_requests_without_sending(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from unittest import mock
        from terminal import sources as S

        adapter = S._GoogleNews()
        entered, release = threading.Event(), threading.Event()

        def limited(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            return mock.Mock(status_code=429)

        with mock.patch.object(S, "GNEWS_SPACING", 5), \
             mock.patch("requests.adapters.HTTPAdapter.send", side_effect=limited) as send, \
             ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(adapter.send, None)
            self.assertTrue(entered.wait(2))
            second = pool.submit(adapter.send, None)
            release.set()
            self.assertEqual(first.result(timeout=2).status_code, 429)
            with self.assertRaises(S.GoogleNewsPaused):
                second.result(timeout=2)
            self.assertEqual(send.call_count, 1)


class TemperatureTest(unittest.TestCase):
    def test_no_comparison_without_a_dated_previous_score(self):
        from unittest.mock import patch
        now = at("2026-11-19T15:50")
        with patch.object(B, "ai_briefing", return_value=None):
            for previous in (None, {"at": "2026-11-19T12:00+09:00", "temperature": {"score": None}},
                             {"at": "2026-11-19T12:00", "temperature": {"score": 50}},
                             {"at": now.isoformat(), "temperature": {"score": 50}}):
                with self.subTest(previous=previous):
                    b = B.make_briefing("EVENING", market(), [], now, "정기", previous)
                    self.assertNotIn("previous", b)

    def test_range_and_band(self):
        t = B.temperature(market(vix=12, rise=900, fall=100, foreign=10000, spark=[4500.0] * 19 + [5000.0]))
        self.assertGreaterEqual(t["score"], 80)
        self.assertEqual(t["label"], "극단적 탐욕")
        cold = B.temperature(market(vix=40, rise=50, fall=900, foreign=-12000, spark=[5500.0] * 19 + [5000.0]))
        self.assertLessEqual(cold["score"], 20)
        for c in t["components"] + cold["components"]:
            self.assertTrue(0 <= c["score"] <= 100)
        self.assertEqual(cold["components"][-1]["value"], "-1조 2,000억")  # 순매도는 부호를 붙인다

    def test_eok(self):
        self.assertEqual(B.eok(4926), "4,926억")
        self.assertEqual(B.eok(-12345), "1조 2,345억")
        self.assertEqual(B.eok(20000), "2조")


class NewsTest(unittest.TestCase):
    def test_same_issue_groups_together(self):
        titles = [
            "[증시-마감] 엔비디아 호실적에 5,000선 탈환…코스피 1.99% 상승",
            "코스피, 5000선 탈환 마감…엔비디아발 불확실성은 여전",
            "엔비디아 호실적에 코스피 5000선 회복",
            "코스피200에 두산퓨얼셀·일진전기 편입…SKIET·영풍 편출",
        ]
        items = [{"id": i, "title": t, "source": f"s{i}", "link": "", "published": None} for i, t in enumerate(titles)]
        cs = N.cluster(items)
        self.assertEqual(cs[0]["count"], 3)
        self.assertIn("#엔비디아", cs[0]["tags"])

    def test_ascii_tags_need_word_edges(self):
        self.assertEqual(N.tags_for(["Rain check for retail"]), [])
        self.assertIn("#AI", N.tags_for(["AI 반도체 랠리"]))


class WorldTest(unittest.TestCase):
    TITLES = ["Fed signals rate cut as inflation cools", "Oil prices jump on Middle East supply fears",
              "Nvidia earnings beat lifts chip stocks", "Treasury yields slide after weak jobs report"]

    def setUp(self):
        self.now = at("2026-11-19T12:00")

    def art(self, source, title, hours=1, summary=None):
        from datetime import timedelta
        return {"source": source, "title": title, "summary": summary, "link": f"https://x/{title}",
                "published": self.now - timedelta(hours=hours)}

    def test_story_many_outlets_ranks_first_and_off_topic_dropped(self):
        items = [
            self.art("CNBC", "Gold edges up as dollar softens", 1),
            self.art("Bloomberg", "Anthropic IPO Raises $107 Billion to Top SpaceX Record Debut", 3),
            self.art("CNBC", "Anthropic IPO raises over $81 billion in largest offering on record, topping SpaceX", 2),
            self.art("Financial Times", "Anthropic raises $81bn in record IPO", 4),
            self.art("Bloomberg", "Google Removes 19,000 YouTube Channels", 1),   # 시장 낱말 없음
            self.art("Reuters", "Old story about stocks", 30),                     # 하루 지남
        ]
        out = W.rank(items, self.now)
        self.assertTrue(out[0]["title"].startswith("Anthropic"))
        self.assertEqual(sorted([out[0]["source"]] + out[0]["also"]), ["Bloomberg", "CNBC", "Financial Times"])
        titles = [a["title"] for a in out]
        self.assertNotIn("Google Removes 19,000 YouTube Channels", titles)
        self.assertNotIn("Old story about stocks", titles)

    def test_no_chaining_between_different_stories(self):
        items = [
            self.art("Bloomberg", "Fed Minutes Show Almost All Officials Expect More Rate Hikes", 1),
            self.art("CNBC", "Fed officials expect more rate hikes, minutes show", 2),
            self.art("Reuters", "UK inflation rises to one-year high but markets trim rate hike bets", 3),
            self.art("Reuters", "Bank of Japan governor says central bank should keep raising rates", 4),
        ]
        out = W.rank(items, self.now)
        lead = next(a for a in out if a["title"].startswith("Fed"))
        self.assertEqual(lead["also"], ["CNBC"] if lead["source"] == "Bloomberg" else ["Bloomberg"])
        self.assertTrue(any(a["title"].startswith("UK inflation") for a in out))

    def test_feed_parsing_strips_outlet_and_trims_summary(self):
        xml = (b'<rss><channel><item><title>Stocks rally - Reuters</title><source>Reuters</source>'
               b'<link>https://news.google.com/rss/articles/abc</link><description>&lt;a href="x"&gt;link&lt;/a&gt;</description>'
               b'<pubDate>Thu, 19 Nov 2026 01:00:00 GMT</pubDate></item></channel></rss>')
        it = W.parse_feed("Reuters", xml)[0]
        self.assertEqual(it["title"], "Stocks rally")
        self.assertIsNone(it["summary"])  # 구글 뉴스 요약은 링크 목록이라 버린다
        cut = W._summary("Oil climbed as traders assessed the outlook for the conflict. " + "x " * 120)
        self.assertTrue(cut.endswith("conflict."))

    def test_paywall_and_advice_titles_dropped(self):
        xml = (b'<rss><channel>'
               b'<item><title>This cruise stock is set for smoother sailing. Buy it now, Mizuho says</title><link>https://www.cnbc.com/2026/11/16/a.html</link></item>'
               b'<item><title>Members only</title><link>https://www.cnbc.com/pro/news/x.html</link></item>'
               b'<item><title>Stocks rally as yields ease</title><link>https://www.cnbc.com/2026/11/16/b.html</link></item>'
               b'</channel></rss>')
        self.assertEqual([i["title"] for i in W.parse_feed("CNBC", xml)], ["Stocks rally as yields ease"])

    def test_feeds_use_own_user_agent(self):
        # 가디언이 크롬 흉내 UA를 403으로 막는다: RSS는 우리 이름(FEED_UA)으로 받는다
        from unittest import mock
        resp = mock.Mock(content=b"<rss><channel></channel></rss>")
        with mock.patch.object(W._S, "get", return_value=resp) as get:
            W._fetch(("The Guardian", "https://www.theguardian.com/business/rss"))
        self.assertEqual(get.call_args.kwargs["headers"]["User-Agent"], W.FEED_UA)
        self.assertNotIn("Mozilla", W.FEED_UA)

    def test_feed_retries_one_refusal(self):
        import requests
        from unittest import mock
        feed = ("AP", "https://news.google.com/rss/search?q=x")
        ok = mock.Mock(content=b"<rss><channel><item><title>Stocks rise</title></item></channel></rss>")
        refused = mock.Mock(**{"raise_for_status.side_effect": requests.HTTPError("503")})
        with mock.patch.object(W, "RETRY_AFTER", 0), mock.patch.object(W._S, "get", side_effect=[refused, ok]):
            self.assertEqual([i["title"] for i in W._safe_fetch(feed)], ["Stocks rise"])
        with mock.patch.object(W, "RETRY_AFTER", 0), mock.patch.object(W._S, "get", side_effect=[refused, refused]) as get:
            self.assertIsInstance(W._safe_fetch(feed), requests.HTTPError)
        self.assertEqual(get.call_count, 2)

    def test_google_rate_limit_is_one_notice_and_direct_feed_errors_remain(self):
        import requests
        from unittest import mock
        from terminal import sources as S
        limited = requests.Response()
        limited.status_code = 429
        unavailable = requests.Response()
        unavailable.status_code = 503
        feeds = [("Reuters", W._gn("a")), ("Reuters", W._gn("b")), ("AP", W._gn("c")),
                 ("CNBC", "https://www.cnbc.com/rss"), ("BBC", "https://feeds.bbci.co.uk/rss"),
                 ("The Guardian", "https://www.theguardian.com/business/rss")]

        def fetch(feed):
            if feed == feeds[0]:
                return requests.HTTPError(response=limited)
            if feed[1].startswith("https://news.google.com/"):
                return S.GoogleNewsPaused("Google News paused after 429")
            if feed[0] == "CNBC":
                return requests.ConnectionError("reset")
            if feed[0] == "The Guardian":
                return requests.HTTPError(response=unavailable)
            return [self.art("BBC", "Stocks rally")]

        with mock.patch.object(W, "FEEDS", feeds), mock.patch.object(W, "_safe_fetch", side_effect=fetch):
            items, errors = W.fetch_all()
        self.assertEqual([item["source"] for item in items], ["BBC"])
        self.assertEqual(errors, ["Google News: HTTP 429 (요청 제한 · 자동 재시도)",
                                  "CNBC: ConnectionError", "The Guardian: HTTP 503"])
        with mock.patch.object(W, "FEEDS", feeds), mock.patch.object(W, "_safe_fetch", return_value=[]):
            self.assertEqual(W.fetch_all(), ([], []))

    def test_google_pause_does_not_disable_direct_feed_retry(self):
        import requests
        from unittest import mock
        import terminal.sources as S_
        ok = mock.Mock(content=b"<rss><channel><item><title>Stocks rise</title></item></channel></rss>")
        S_._PATH_DOWN.clear(); W._SITE_CACHE.clear()
        self.addCleanup(S_._PATH_DOWN.clear); self.addCleanup(S_.VIA.clear)
        # 직접 피드 실패 → 예비 경로(구글 site:)도 멈춤 → 3초 쉬고 다시: 직접 피드가 받힌다
        with mock.patch.object(W, "gnews_paused", return_value=True), \
                mock.patch.object(W.time, "sleep") as sleep, \
                mock.patch.object(W._S, "get", side_effect=[requests.ConnectionError("reset"), W.GoogleNewsPaused("paused"), ok]) as get:
            items = W._safe_fetch(("BBC", "https://feeds.bbci.co.uk/rss"))
        self.assertEqual([item["title"] for item in items], ["Stocks rise"])
        self.assertEqual(get.call_count, 3)
        sleep.assert_called_once_with(W.RETRY_AFTER)

    def test_google_429_is_not_immediately_retried(self):
        import requests
        from unittest import mock
        response = requests.Response()
        response.status_code = 429
        error = requests.HTTPError(response=response)
        with mock.patch.object(W, "gnews_paused", return_value=False), \
                mock.patch.object(W.time, "sleep") as sleep, \
                mock.patch.object(W._S, "get", side_effect=error) as get:
            self.assertIs(W._safe_fetch(("Reuters", W._gn("stocks"))), error)
        self.assertEqual(get.call_count, 1)
        sleep.assert_not_called()

    def test_ai_off_without_key(self):
        import os
        for k in ("GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI"):
            os.environ.pop(k, None)
        self.assertIsNone(W.ai_pick([{"id": 0, "source": "CNBC", "title": "t", "summary": None}]))

    def test_ai_called_only_when_new_articles(self):
        from unittest import mock
        feed = [self.art("Reuters", t, i + 1) for i, t in enumerate(self.TITLES)]
        calls = []

        def fake_pick(cands, limit=W.LIMIT):
            calls.append(len(cands))
            return [{**c, "title_ko": f"제목 {c['id']}", "summary_ko": None, "why_ko": None} for c in cands]

        with mock.patch.object(W, "fetch_all", side_effect=lambda: (list(feed), [])), \
             mock.patch.object(W.ai, "enabled", return_value=True), \
             mock.patch.object(W, "ai_pick", side_effect=fake_pick):
            first = W.world_top(self.now)
            again = W.world_top(self.now, prev=first)          # 같은 후보 → AI 안 부름
            feed.append(self.art("CNBC", "Yen hits record low as Bank of Japan holds", 0.5))
            held = W.world_top(self.now + timedelta(minutes=30), prev=again)   # 새 기사지만 1시간이 안 됨 → 그대로
            self.assertEqual((len(calls), held["articles"], held["ai_at"]), (1, first["articles"], first["ai_at"]))
            still = W.world_top(self.now + timedelta(minutes=40), prev=held)
            # 새 기사가 기다리는 동안 화면의 '수집' 시각은 목록을 고른 때 그대로(방금 수집한 것처럼 보이지 않게)
            self.assertEqual((held["at"], held["listed_at"], still["listed_at"]), ("2026-11-19T12:30:00+09:00", first["at"], first["at"]))
            newer = W.world_top(self.now + timedelta(hours=1), prev=still)     # 1시간 뒤 → 모인 새 기사까지 AI에
        self.assertEqual(len(calls), 2)
        self.assertFalse([x for x in (first, again, newer) if "listed_at" in x])
        self.assertIn("Yen hits record low as Bank of Japan holds", [a["title"] for a in newer["articles"]])
        self.assertEqual((first["by"], again["by"], newer["by"]), ("ai", "ai", "ai"))
        self.assertEqual(again["articles"], first["articles"])
        self.assertEqual(again["ai_at"], first["ai_at"])

    def test_ai_gap_is_longer_at_night(self):
        def hold(asked, now):
            at = "2026-11-19T{}:00+09:00"
            return W._hold({"by": "ai", "ai_at": at.format(asked), "articles": [{}]}, datetime.fromisoformat(at.format(now)))
        self.assertTrue(hold("01:00", "03:30"))
        self.assertFalse(hold("01:00", "04:00"))
        self.assertFalse(hold("04:30", "06:00"))  # 6시부터는 낮 간격: 출근 전에 새로 고른다
        self.assertTrue(hold("12:00", "12:59"))
        self.assertFalse(hold("12:00", "13:00"))
        self.assertFalse(W._hold({"by": "rules", "articles": [{}]}, self.now))  # AI가 실패했던 뒤엔 기다리지 않는다
        self.assertFalse(W._hold(None, self.now))

    def test_ai_failure_keeps_last_ai_result(self):
        from unittest import mock
        feed = [self.art("Reuters", t, i + 1) for i, t in enumerate(self.TITLES)]
        prev = {"by": "ai", "ai_links": [], "ai_at": "2026-11-19T11:00:00+09:00",
                "articles": [{"link": a["link"], "title_ko": "옛 제목"} for a in feed]}
        with mock.patch.object(W, "fetch_all", return_value=(feed, [])), \
             mock.patch.object(W.ai, "enabled", return_value=True), \
             mock.patch.object(W, "ai_pick", side_effect=RuntimeError("quota")):
            out = W.world_top(self.now, prev=prev)
        self.assertEqual(out["by"], "ai")
        self.assertEqual({a["title_ko"] for a in out["articles"]}, {"옛 제목"})
        self.assertEqual(out["errors"], [])  # 지난 AI 기사로 메웠으면 '못 읽은 출처'에 안 띄운다
        self.assertEqual(out["ai_error"], "RuntimeError")

    def test_ai_failure_without_last_result_reports_error(self):
        from unittest import mock
        feed = [self.art("Reuters", t, i + 1) for i, t in enumerate(self.TITLES)]
        with mock.patch.object(W, "fetch_all", return_value=(feed, [])), \
             mock.patch.object(W.ai, "enabled", return_value=True), \
             mock.patch.object(W, "ai_pick", side_effect=RuntimeError("504")):
            out = W.world_top(self.now)
        self.assertEqual(out["by"], "rules")  # 원문 제목으로 떨어졌을 때만 화면에 알린다
        self.assertEqual(out["errors"], ["AI: RuntimeError"])
        self.assertEqual(out["ai_error"], "RuntimeError")


    def test_feed_errors_hidden_when_other_feeds_fill_the_list(self):
        """구글 뉴스 429 같은 피드 오류는 다른 피드로 기사가 충분하면 화면에 안 띄운다. 모자라면 그대로 알린다."""
        from unittest import mock
        err = ["Google News: HTTP 429 (요청 제한 · 자동 재시도)"]
        titles = ["Fed holds rates steady", "Oil jumps on supply fears", "Nvidia earnings beat estimates",
                  "Treasury yields slide", "Bitcoin rallies past record", "Tariffs hit European carmakers",
                  "Kospi climbs on Samsung", "Gold slips as dollar firms", "Tesla shares tumble",
                  "ECB raises rates", "Yen weakens after BOJ", "Apple unveils AI chip"]
        many = [self.art(src, t, 1) for t, src in zip(titles, ["CNBC", "BBC", "Investing.com", "Fortune"] * 3)]
        with mock.patch.object(W, "fetch_all", return_value=(many, list(err))), \
             mock.patch.object(W.ai, "enabled", return_value=False):
            self.assertEqual(W.world_top(self.now, use_ai=False)["errors"], [])
        few = [self.art("CNBC", t, 1) for t in self.TITLES]
        with mock.patch.object(W, "fetch_all", return_value=(few, list(err))), \
             mock.patch.object(W.ai, "enabled", return_value=False):
            self.assertEqual(W.world_top(self.now, use_ai=False)["errors"], err)

    def test_investing_com_plain_utc_date(self):
        xml = (b"<rss><channel><item><title>Oil prices settle up</title><pubDate>2026-12-17 22:24:16</pubDate>"
               b"<link>https://www.investing.com/news/a</link></item></channel></rss>")
        got = W.parse_feed("Investing.com", xml)[0]["published"]
        self.assertEqual(got.isoformat(), "2026-12-18T07:24:16+09:00")

    def test_ai_repicks_when_last_picks_aged_out(self):
        """새 기사가 없어도 지난번 고른 기사가 빠져 7건 밑으로 남으면 다시 고른다(목록이 줄기만 하지 않게)."""
        from unittest import mock
        feed = [self.art("Reuters", t, i + 1) for i, t in enumerate(self.TITLES)]
        old = [f"https://x/old-{i}" for i in range(5)]  # 24시간을 넘겨 후보에서 빠진 기사
        prev = {"by": "ai", "ai_at": "2026-11-19T06:00:00+09:00", "ai_links": [a["link"] for a in feed] + old,
                "articles": [{"link": a["link"], "title_ko": "옛 제목"} for a in feed[:3]] + [{"link": l} for l in old]}
        calls = []

        def fake_pick(cands, limit=W.LIMIT):
            calls.append(len(cands))
            return [{**c, "title_ko": "새 제목", "summary_ko": None, "why_ko": None} for c in cands]

        with mock.patch.object(W, "fetch_all", return_value=(feed, [])), \
             mock.patch.object(W.ai, "enabled", return_value=True), \
             mock.patch.object(W, "ai_pick", side_effect=fake_pick):
            out = W.world_top(self.now, prev=prev)
        self.assertEqual(len(calls), 1)
        self.assertEqual({a["title_ko"] for a in out["articles"]}, {"새 제목"})
        self.assertEqual(out["ai_at"], self.now.isoformat(timespec="seconds"))


class AiConfigTest(unittest.TestCase):
    """terminal/ai.py: 어떤 연결로 부를지, 모델 세대에 맞는 설정을 보내는지."""
    ENV = ("GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_CLOUD_PROJECT", "GEMINI_MODEL", "GEMINI_THINKING")

    def setUp(self):
        import os
        from unittest import mock
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for k in self.ENV:
            os.environ.pop(k, None)

    def tearDown(self):
        self._env.stop()

    def sent_config(self):
        from unittest import mock
        from pydantic import BaseModel

        class S(BaseModel):
            x: int

        seen = {}

        def gen(model, contents, config):
            seen.update(model=model, config=config)
            return mock.Mock(parsed=S(x=1))

        client = mock.Mock()
        client.models.generate_content.side_effect = gen
        from terminal import ai
        with mock.patch.object(ai, "_get_client", return_value=client):
            self.assertEqual(ai.structured("p", S).x, 1)
        return seen

    def test_mode(self):
        import os
        from terminal import ai
        self.assertIsNone(ai._mode())
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "true"
        self.assertIsNone(ai._mode())  # 프로젝트 없이 표시만 → 꺼짐(예전엔 켜짐으로 보고 KeyError)
        os.environ["GEMINI_API_KEY"] = "k"
        self.assertEqual(ai._mode(), "studio")
        os.environ["GOOGLE_CLOUD_PROJECT"] = "p"
        self.assertEqual(ai._mode(), "vertex")

    def test_gemini3_thinking_level_without_temperature(self):
        import os
        os.environ["GEMINI_API_KEY"] = "k"
        seen = self.sent_config()
        self.assertEqual(seen["model"], "gemini-3.8-flash")
        self.assertEqual(seen["config"]["thinking_config"], {"thinking_level": "low"})
        self.assertNotIn("temperature", seen["config"])

    def test_gemini25_gets_temperature_not_thinking_level(self):
        import os
        os.environ.update(GEMINI_API_KEY="k", GEMINI_MODEL="gemini-2.5-flash")
        seen = self.sent_config()
        self.assertNotIn("thinking_config", seen["config"])
        self.assertEqual(seen["config"]["temperature"], 0.2)

class VisitsTest(unittest.TestCase):
    UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "visits.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_counts_by_day_skips_bots_and_survives_restart(self):
        from terminal import visits as VS
        v = VS.Visits(self.path)
        self.assertTrue(v.hit("2026-11-20", "1.1.1.1", self.UA)[0])
        self.assertTrue(v.hit("2026-11-20", "2.2.2.2", self.UA)[0])
        self.assertFalse(v.hit("2026-11-20", "3.3.3.3", "Mozilla/5.0 HeadlessChrome/140")[0])
        self.assertFalse(v.hit("2026-11-20", "3.3.3.3", None)[0])
        self.assertTrue(v.hit("2026-11-21", "1.1.1.1", self.UA)[0])
        again = VS.Visits(self.path)  # 서버를 다시 켜도 이어 센다
        self.assertEqual(again.summary("2026-11-21"), {"total": 3, "today": 1})
        self.assertEqual(again.summary("2026-11-20"), {"total": 3, "today": 2})
        self.assertNotIn("1.1.1.1", self.path.read_text())  # IP는 저장하지 않는다

    def test_ipv6_grouped_by_64(self):
        from terminal import visits as VS
        self.assertEqual(VS.net_key("2001:db8:1:2:aaaa::1"), VS.net_key("2001:db8:1:2:bbbb::9"))
        self.assertNotEqual(VS.net_key("2001:db8:1:2::1"), VS.net_key("2001:db8:1:3::1"))
        self.assertEqual(VS.net_key("1.2.3.4"), "1.2.3.4")

    def test_one_ip_capped_per_day(self):
        from terminal import visits as VS
        v = VS.Visits(self.path)
        counted = sum(v.hit("2026-11-20", "9.9.9.9", self.UA)[0] for _ in range(VS.PER_IP_DAY + 5))
        self.assertEqual(counted, VS.PER_IP_DAY)
        self.assertTrue(v.hit("2026-11-21", "9.9.9.9", self.UA)[0])  # 다음 날은 다시

    def test_broken_file_starts_from_zero(self):
        from terminal import visits as VS
        self.path.write_text("{oops", encoding="utf-8")
        self.assertEqual(VS.Visits(self.path).summary("2026-11-20"), {"total": 0, "today": 0})

    def test_counts_countries_and_reports_every_day(self):
        from terminal import visits as VS
        v = VS.Visits(self.path)
        v.data["days"]["2026-11-18"] = 4  # 나라를 세기 전 날짜: 합계만 있다
        for ip, country in (("1.1.1.1", "KR"), ("2.2.2.2", " us"), ("3.3.3.3", None), ("4.4.4.4", "<b>")):
            self.assertTrue(v.hit("2026-11-20", ip, self.UA, country)[0])
        self.assertFalse(v.hit("2026-11-20", "5.5.5.5", "curl/8", "JP")[0])  # 로봇은 나라별로도 안 센다
        r = VS.Visits(self.path).report("2026-11-21")
        self.assertEqual(r["since"], "2026-11-20")
        self.assertEqual([(d["date"], d["total"]) for d in r["days"]],
                         [("2026-11-18", 4), ("2026-11-19", 0), ("2026-11-20", 4), ("2026-11-21", 0)])
        self.assertEqual(r["days"][0]["countries"], {})
        self.assertEqual(r["days"][2]["countries"], {"KR": 1, "US": 1, "XX": 2})
        self.assertEqual([d["date"] for d in v.report("2026-11-21", days=2)["days"]], ["2026-11-20", "2026-11-21"])
        self.assertNotIn("1.1.1.1", self.path.read_text())

    def test_broken_country_rows_keep_totals(self):
        import json
        from terminal import visits as VS
        self.path.write_text(json.dumps({"total": 5, "days": {"2026-11-20": 5},
                                         "countries": {"2026-11-20": {"KR": "x", "US": 2, "zz": 1}, "bad": {"KR": 1}}}))
        v = VS.Visits(self.path)
        self.assertEqual(v.summary("2026-11-20"), {"total": 5, "today": 5})
        self.assertEqual(v.data["countries"], {"2026-11-20": {"US": 2}})

    def test_stats_api_needs_long_key(self):
        import os
        from unittest import mock
        from fastapi.testclient import TestClient
        import server
        from terminal import visits as VS
        c, key, stats = TestClient(server.app), "k" * 32, "/api/visits/stats"
        with mock.patch.object(server, "VISITS", VS.Visits(self.path)):
            with mock.patch.dict(os.environ, {"STATS_KEY": ""}):
                self.assertEqual(c.get(stats).status_code, 503)
            with mock.patch.dict(os.environ, {"STATS_KEY": "short"}):
                self.assertEqual(c.get(stats, headers={"Authorization": "Bearer short"}).status_code, 503)
            with mock.patch.dict(os.environ, {"STATS_KEY": key}):
                self.assertEqual(c.get(stats).status_code, 401)
                self.assertEqual(c.get(stats, headers={"Authorization": "Bearer nope"}).status_code, 401)
                c.post("/api/visit", json={"via": "web"},
                       headers={"user-agent": self.UA, "cf-ipcountry": "JP", "cf-connecting-ip": "203.0.113.5"})
                r = c.get(stats, headers={"Authorization": f"Bearer {key}", "cf-ipcountry": "KR"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers["cache-control"], "no-store")
                self.assertEqual(r.json()["viewer_country"], "KR")
                self.assertEqual(r.json()["days"][-1], {"date": r.json()["today"], "total": 1, "countries": {"JP": 1}})


class InboxTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "inquiries.jsonl"
        self.now = at("2026-11-20T09:00")

    def tearDown(self):
        self.dir.cleanup()

    def rows(self):
        import json
        return [json.loads(l) for l in self.path.read_text(encoding="utf-8").splitlines()]

    def test_saves_message_and_optional_email_without_ip(self):
        from terminal import contact as CT
        box = CT.Inbox(self.path)
        self.assertIsNone(box.add(self.now, "1.1.1.1", "  환율 칸이 안 보여요  ", "", "toss"))
        self.assertIsNone(box.add(self.now, "1.1.1.1", "답장 부탁해요", "me@example.com", agree=True))
        rows = self.rows()
        self.assertEqual([r["message"] for r in rows], ["환율 칸이 안 보여요", "답장 부탁해요"])
        self.assertEqual([r["email"] for r in rows], [None, "me@example.com"])
        self.assertEqual(rows[0]["via"], "toss")
        self.assertNotIn("1.1.1.1", self.path.read_text())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        box.prune(self.now)  # 다시 쓴 파일도 0600
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIsNotNone(box.add(self.now, "2.2.2.2", "이메일만 있고 동의 없음", "me@example.com"))

    def test_rejects_bad_input_and_flooding(self):
        from terminal import contact as CT
        box = CT.Inbox(self.path)
        self.assertIsNotNone(box.add(self.now, "1.1.1.1", " "))
        self.assertIsNotNone(box.add(self.now, "1.1.1.1", "x" * (CT.MAX_LEN + 1)))
        self.assertIsNotNone(box.add(self.now, "1.1.1.1", "안녕하세요", "not-an-email"))
        for i in range(CT.PER_IP_HOUR):
            self.assertIsNone(box.add(self.now, "2.2.2.2", f"문의 {i}"))
        self.assertIsNotNone(box.add(self.now, "2.2.2.2", "하나 더"))      # 같은 IP 한 시간에 5건까지
        self.assertIsNone(box.add(self.now, "3.3.3.3", "다른 사람"))
        from datetime import timedelta
        self.assertIsNone(box.add(self.now + timedelta(hours=1, minutes=1), "2.2.2.2", "한 시간 뒤"))

    def test_prune_after_a_year(self):
        from datetime import timedelta
        from terminal import contact as CT
        box = CT.Inbox(self.path)
        box.add(self.now - timedelta(days=CT.KEEP_DAYS + 1), None, "오래된 문의")
        box.add(self.now, None, "새 문의")
        self.assertEqual(box.prune(self.now), 1)
        self.assertEqual([r["message"] for r in self.rows()], ["새 문의"])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)  # 다시 쓴 파일도 처음부터 0600

class PageTest(unittest.TestCase):
    """html 쪽은 js·css 주소에 내용 꼬리표(?v=)를 붙여 준다(Cloudflare가 js·css를 4시간 저장하게 바꿔 보내서)."""

    def test_assets_get_content_version(self):
        import re
        from fastapi.testclient import TestClient
        import server
        c = TestClient(server.app)  # with 없이: 갱신 고리(바깥 API)는 돌리지 않는다
        r = c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-cache")
        tags = re.findall(r'(?:src|href)="([\w.-]+\.(?:js|css))(\?v=[0-9a-f]{10})?"', r.text)
        self.assertTrue(tags and all(v for _, v in tags), tags)
        self.assertIn("https://cdn.jsdelivr.net", r.text)  # 바깥 주소는 그대로
        self.assertIn("?v=", c.get("/etf.html").text)
        self.assertEqual(c.get("/privacy.html").status_code, 200)
        self.assertEqual(c.get("/nope.html").status_code, 404)
        self.assertEqual(c.get("/common.js").status_code, 200)  # 파일 자체는 그대로 정적 서빙

    def test_stock_share_preview_title(self):
        from unittest import mock
        from fastapi.testclient import TestClient
        import server
        c = TestClient(server.app)
        rows = {"rows": [{"code": "005930", "name": "삼성전자"}, {"code": "000001", "name": "<b>\"x\"</b>"}]}
        with mock.patch.object(server.RS, "snapshot", return_value=rows):
            ko = c.get("/stock.html?code=005930&lang=ko").text
            self.assertIn("<title>삼성전자(005930) · worker&#x27;s terminal</title>", ko)
            self.assertIn('og:title" content="삼성전자(005930)', ko)
            for en in (c.get("/stock.html?code=005930&lang=en").text, c.get("/stock.html?code=005930").text):
                self.assertIn("<title>Samsung Electronics (005930) · Korean stock", en)
            self.assertNotIn("<b>", c.get("/stock.html?code=000001").text)  # 이름은 이스케이프
            for bad in ("999999", "abc", "0059301", ""):
                r = c.get(f"/stock.html?code={bad}")
                self.assertEqual(r.status_code, 200)
                self.assertNotIn("(999999)", r.text)

class ServeSnapshotTest(unittest.TestCase):
    """다시 켠 직후(첫 수집 전)엔 503 대신 지난번 저장본을 준다. 토스 검수 '첫 접속 20초' 대비."""

    def setUp(self):
        import server
        self.server = server
        self.saved = {k: server.state[k] for k in ("market", "brief", "snap", "etf_detail", "etf_snap", "payload")}

    def tearDown(self):
        self.server.state.update(self.saved)

    def test_snapshot_then_503(self):
        from datetime import timedelta
        from fastapi.testclient import TestClient
        from terminal import sources as S
        c = TestClient(self.server.app)
        fresh = (S.now_kst() - timedelta(minutes=3)).isoformat(timespec="seconds")
        old = (S.now_kst() - timedelta(hours=10)).isoformat(timespec="seconds")
        self.server.state.update(market=None, brief=None, payload=None, snap={"now": fresh, "indices": []},
                                 etf_detail=None, etf_snap={"at": fresh, "sectors": []})
        r = c.get("/api/terminal")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["now"], fresh)
        self.assertTrue(r.json()["stale"])  # 화면은 곧 다시 묻고 '실시간' 점을 끈다
        self.assertIn("visits", r.json())
        self.assertEqual(c.get("/api/etf").json()["at"], fresh)
        # 밤새 꺼졌다 켜진 서버: 오래된 저장본은 실시간처럼 내보내지 않는다
        self.server.state.update(snap={"now": old, "indices": []}, etf_snap={"at": old, "sectors": []})
        self.assertEqual(c.get("/api/terminal").status_code, 503)
        self.assertEqual(c.get("/api/etf").status_code, 503)
        self.server.state.update(snap=None, etf_snap=None)
        self.assertEqual(c.get("/api/terminal").status_code, 503)

    def test_home_ignores_page_query(self):
        from fastapi.testclient import TestClient
        c = TestClient(self.server.app)
        for url in ("/?page=2", "/?page=privacy"):
            r = c.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertIn("app.js?v=", r.text, url)  # 첫 화면 그대로(개인정보처리방침으로 바뀌지 않음)

    def test_contact_needs_consent_for_email_and_keeps_trap_hits(self):
        import json, tempfile
        from pathlib import Path
        from unittest import mock
        from fastapi.testclient import TestClient
        from terminal import contact as CT
        with tempfile.TemporaryDirectory() as tmp:
            box = CT.Inbox(Path(tmp) / "inq.jsonl")
            with mock.patch.object(self.server, "INBOX", box):
                c = TestClient(self.server.app)
                r = c.post("/api/contact", json={"message": "답장 주세요", "email": "me@example.com"})
                self.assertEqual(r.status_code, 400)  # 동의 없이 이메일은 안 받는다(화면 밖에서 보내도)
                self.assertTrue(c.post("/api/contact", json={"message": "답장 주세요", "email": "me@example.com", "agree": True}).json()["ok"])
                self.assertTrue(c.post("/api/contact", json={"message": "자동 채우기 된 사람", "hp": "https://x"}).json()["ok"])
            rows = [json.loads(l) for l in (Path(tmp) / "inq.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([r["email"] for r in rows], ["me@example.com", None])
            self.assertTrue(rows[1].get("suspect"))  # 버리지 않고 표시만

    def test_cors_allows_any_tossmini_host_of_our_app_only(self):
        from fastapi.testclient import TestClient
        c = TestClient(self.server.app)
        def pre(origin):
            return c.options("/api/terminal", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
        for ok in ("https://workers-terminal.apps.tossmini.com", "https://workers-terminal.review.apps.tossmini.com"):
            self.assertEqual(pre(ok).headers.get("access-control-allow-origin"), ok, ok)
        for bad in ("https://evil.example", "https://other.apps.tossmini.com", "https://workers-terminal.apps.tossmini.com.evil.example"):
            self.assertNotEqual(pre(bad).headers.get("access-control-allow-origin"), bad, bad)

class EtfTest(unittest.TestCase):
    def test_classify_order_and_exclusions(self):
        cases = {
            "SOL AI반도체TOP2플러스": "semi", "KODEX AI전력핵심설비": "power", "TIGER 미국테크TOP10 INDXX": "ai",
            "TIGER 미국S&P500": "us", "KODEX 200": "kr", "KODEX 신재생에너지액티브": "green",
            "KODEX 전고체배터리ESS TOP2플러스": "battery", "TIGER 12월자동연장금융채(AA-이상)액티브": "bond",
            "KODEX 금융고배당TOP10타겟위클리커버드콜": "fin", "ACE KRX금현물": "gold", "KODEX WTI원유선물(H)": "oil",
        }
        for name, sid in cases.items():
            self.assertEqual((E.classify(name) or (None,))[0], sid, name)
        for name in ["KODEX 200선물인버스2X", "KODEX 삼성전자단일종목레버리지", "KODEX CD1년금리플러스액티브(합성)",
                     "RISE 삼성전자SK하이닉스채권혼합50", "KODEX 머니마켓액티브"]:
            self.assertIsNone(E.classify(name), name)

    def test_summary_splits_up_and_down_with_min_move(self):
        rows = [{"code": str(i), "name": n, "today": t, "m3": 0, "cap": 10 - i, "price": 1}
                for i, (n, t) in enumerate([("TIGER 조선TOP10", 3.0), ("KODEX 조선", 2.0),
                                            ("KODEX 국고채3년", 0.1), ("TIGER 국채10년", 0.0),
                                            ("KODEX 2차전지산업", -2.5), ("TIGER 2차전지테마", -1.5)])]
        s = E.summary(rows)
        self.assertEqual([x["id"] for x in s["up"]], ["ship"])
        self.assertEqual([x["id"] for x in s["down"]], ["battery"])
        self.assertEqual(s["up"][0]["today"], 2.5)  # 중앙값
        self.assertEqual(s["up"][0]["lead"]["name"], "TIGER 조선TOP10")  # 시가총액 1위

    def test_summary_lists_every_industry_for_the_phone_tiles(self):
        """휴대폰 ETF 섹터 칸: 많이 움직였는지와 상관없이 업종만, 많이 오른 것부터. 금·채권·나라 지수와 ETF가 하나뿐인 것은 뺀다."""
        names = [("TIGER 조선TOP10", 0.1), ("KODEX 조선", 0.1), ("KODEX 2차전지산업", -2.5), ("TIGER 2차전지테마", -1.5), ("KODEX 반도체", 1.0), ("TIGER 반도체", 2.0),
                 ("KODEX 국고채3년", 5.0), ("TIGER 국채10년", 5.0), ("ACE KRX금현물", 5.0), ("TIGER KRX금현물", 5.0), ("TIGER 미국S&P500", 5.0), ("KODEX 미국S&P500", 5.0),
                 ("KODEX 바이오", 9.0)]
        rows = [{"code": str(i), "name": n, "today": t, "m3": 0, "cap": 10, "price": 1} for i, (n, t) in enumerate(names)]
        self.assertEqual([(x["id"], x["today"]) for x in E.summary(rows)["industries"]], [("semi", 1.5), ("ship", 0.1), ("battery", -2.0)])
        self.assertEqual(set(E.summary(rows)["industries"][0]), {"id", "name", "today"})

    def test_stats_skip_today_bar(self):
        from datetime import date
        closes = [(f"2026{10 + (i // 28):02d}{i % 28 + 1:02d}", 100.0 + (i % 2)) for i in range(30)]
        closes.append(("20261119", 999.0))  # 오늘 장중 봉
        st = E.stats(closes, 110.0, date(2026, 11, 19))
        self.assertTrue(0.9 <= st["vol"] <= 1.1, st)  # 오늘 장중 봉(999)이 섞이면 수백 %가 된다
        self.assertIsNotNone(st["m1"])


class LifeTest(unittest.TestCase):
    def test_last_change_and_yoy(self):
        self.assertEqual(L.last_change([("20260801", 2.75), ("20260827", 3.0), ("20261116", 3.0)]), ("20260827", 0.25))
        self.assertIsNone(L.last_change([("20260801", 3.0), ("20260901", 3.0)]))
        s = [("202509", 100.0), ("202510", 101.0), ("202609", 102.0), ("202610", 103.02)]
        self.assertEqual(L.yoy(s), [("202609", 2.0), ("202610", 2.0)])

    def test_semiconductor_exports_latest_month_and_unavailable(self):
        from datetime import date
        from unittest.mock import patch
        with patch.object(SM, "exports", return_value={"202610": 12.34, "202609": -2}):
            got = L.semiconductor_exports(date(2026, 11, 26))
        self.assertEqual((got["as_of"], got["change_pct"]), ("2026-10", 12.3))
        with patch.object(SM, "exports", return_value={}):
            self.assertIsNone(L.semiconductor_exports(date(2026, 11, 26)))


class KoreaInsightTest(unittest.TestCase):
    def test_dollar_return_reuses_production_view(self):
        from terminal import build, foreign
        days = [f"2026-11-{n:02}" for n in range(1, 11)]
        m = {"indices": [{"key": "KOSPI", "name": "KOSPI", "days": days, "spark": [100] * 9 + [120],
                          "as_of": "2026-11-10", "change_pct": 1}],
             "macro": [{"key": "usdkrw", "days": days, "spark": [1000] * 9 + [1200],
                        "as_of": "2026-11-10", "change_pct": 1}]}
        result = build.usd_kospi_return(m, foreign.usd_view(m))
        self.assertEqual((result["from"], result["to"]), ("2026-11-01", "2026-11-10"))
        self.assertEqual((result["krw_pct"], result["usd_pct"]), (20.0, 0.0))
        m["macro"][0]["days"] = days[:-1] + ["2026-11-11"]
        self.assertIsNone(build.usd_kospi_return(m, foreign.usd_view(m)))

    def test_dollar_return_uses_matching_history_after_midnight(self):
        from terminal import build, foreign
        days = [f"2026-11-{n:02}" for n in range(1, 13)]
        m = {"indices": [{"key": "KOSPI", "name": "KOSPI", "days": days, "spark": [100] * 11 + [120],
                          "as_of": "2026-11-12", "change_pct": 1}],
             "macro": [{"key": "usdkrw", "days": days[1:] + ["2026-11-13"], "spark": [1000] * 12,
                        "as_of": "2026-11-13", "change_pct": 1}]}
        self.assertIsNone(foreign.usd_view(m))
        result = build.usd_kospi_return(m, None)
        self.assertEqual((result["from"], result["to"]), ("2026-11-02", "2026-11-12"))
        self.assertEqual(result["usd_pct"], 20.0)
        m["macro"][0]["days"] = days[1:-1] + ["2026-11-13", "2026-11-14"]
        self.assertIsNone(build.usd_kospi_return(m, None))

    def test_english_lines_are_only_used_when_complete(self):
        from unittest.mock import patch
        b = B.CommuterBriefing(three_line_summary=["하나", "둘", "셋"], three_line_summary_en=["One", "Two", "Three"],
                                macro_comments=[], top_news=[])
        with patch.object(B, "ai_briefing", return_value=b):
            result = B.make_briefing("LIVE", market(), [], at("2026-11-19T12:00"), "정기")
            self.assertEqual(result["lines_en"], ["One", "Two", "Three"])
            self.assertEqual(result["lines_en_by"], "ai")
            b.three_line_summary_en = ["One", ""]
            result = B.make_briefing("LIVE", market(), [], at("2026-11-19T12:00"), "정기")
            self.assertTrue(result["lines_en"])
            self.assertNotEqual(result.get("lines_en_by"), "ai")
            self.assertNotIn("One", result["lines_en"])

    def test_flow_history_updates_and_survives_reload(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import server
        saved = server.state.copy()
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(server, "FLOW_HISTORY", Path(tmp) / "flow.json"):
                server.state["flow_history"] = []
                m = market(foreign=10)
                server._record_foreign_flow(m)
                m["flows"][0]["foreign"] = 20
                server._record_foreign_flow(m)
                m["flows"][0]["date"], m["flows"][0]["foreign"] = "2026-11-19", -30
                server._record_foreign_flow(m)
                server.state["flow_history"] = []
                server._load_brief()
                self.assertEqual(server.state["flow_history"], [{"date": "2026-11-18", "foreign": 20},
                                                                 {"date": "2026-11-19", "foreign": -30}])
        finally:
            server.state.clear()
            server.state.update(saved)

    def test_flow_history_retains_252_dates_and_observation_time(self):
        import tempfile
        from datetime import date, timedelta
        from pathlib import Path
        from unittest.mock import patch
        import server
        saved = server.state.copy()
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(server, "FLOW_HISTORY", Path(tmp) / "flow.json"):
                server.state["flow_history"] = []
                m = market()
                for n in range(255):
                    day = (date(2025, 1, 1) + timedelta(days=n)).isoformat()
                    m["flows"][0]["date"] = day
                    m["flows"][0]["foreign"] = n
                    m["fetched_at"] = f"{day}T14:00:00+09:00"
                    server._record_foreign_flow(m)
                self.assertEqual(len(server.state["flow_history"]), 252)
                self.assertEqual(server.state["flow_history"][0]["foreign"], 3)
                self.assertEqual(server.state["flow_history"][-1]["observed_at"], m["fetched_at"])
                server.state["flow_history"] = []
                server._load_brief()
                self.assertEqual(len(server.state["flow_history"]), 252)
        finally:
            server.state.clear()
            server.state.update(saved)

    def test_briefing_basis_is_a_snapshot_of_inputs(self):
        from unittest.mock import patch
        m = market(foreign=-1000)
        m["fetched_at"] = "2026-11-19T12:00:00+09:00"
        m["indices"][0]["as_of"] = "2026-11-19T11:59:00+09:00"
        items = [{"id": 0, "title": "Original headline", "source": "Example",
                  "link": "https://example.com/news", "published": "2026-11-19T11:00:00+09:00"}]
        with patch.object(B, "ai_briefing", return_value=None):
            result = B.make_briefing("LIVE", m, items, at("2026-11-19T12:01"), "정기",
                                     news_at="2026-11-19T11:58:00+09:00")
        m["flows"][0]["foreign"] = 3000
        m["indices"][0]["change_pct"] = -5
        items[0]["title"] = "Changed"
        basis = result["basis"]
        self.assertEqual(basis["quotes_at"], "2026-11-19T12:00:00+09:00")
        self.assertEqual(basis["news_at"], "2026-11-19T11:58:00+09:00")
        self.assertEqual(basis["kospi"]["change_pct"], 1.0)
        self.assertEqual(basis["flow"]["foreign"], -1000)
        self.assertEqual(basis["headlines"][0]["title"], "Original headline")


class UsLifeTest(unittest.TestCase):
    """미국 지표: 연준 목표 범위, 장단기 금리차, 광의 달러지수, 프레디맥 주담대, BLS 물가."""

    def test_fed_range_and_last_change(self):
        rows = [{"effectiveDate": "2026-09-16", "targetRateFrom": 3.5, "targetRateTo": 3.75},
                {"effectiveDate": "2026-09-17", "targetRateFrom": 3.75, "targetRateTo": 4.0},
                {"effectiveDate": "2026-11-19", "targetRateFrom": 3.75, "targetRateTo": 4.0}]
        self.assertEqual(L.fed_from_rows(list(reversed(rows))),
                         {"low": 3.75, "high": 4.0, "as_of": "2026-11-19", "changed_at": "2026-09-17", "delta": 0.25})

    def test_pmms_csv(self):
        csv = "date,pmms30,pmms30p,pmms15\n11/12/2026,7.11,,6.45\n1/2/2026,,,\n11/19/2026,7.28,,6.66\n"
        self.assertEqual(L.pmms_from_csv(csv), {"key": "us_mortgage", "name": "30년 주담대", "value": 7.28, "change": 0.17, "as_of": "2026-11-19"})

    def test_bls_missing_month_keeps_last_computable(self):
        data = [{"year": "2025", "period": "M09", "value": "100.0"}, {"year": "2025", "period": "M10", "value": "-"},
                {"year": "2025", "period": "M13", "value": "101.0"}, {"year": "2026", "period": "M08", "value": "103.0"},
                {"year": "2025", "period": "M08", "value": "100.0"}, {"year": "2026", "period": "M09", "value": "103.7"},
                {"year": "2026", "period": "M10", "value": "104.0"}]
        s = L.bls_series(data)
        self.assertNotIn("202510", dict(s))       # 셧다운으로 못 낸 달('-')은 뺀다
        self.assertNotIn("202513", dict(s))       # 연평균
        self.assertEqual(L.yoy(s)[-1], ("202609", 3.7))  # 2026년 10월은 1년 전 값이 없어 9월이 최신

    def test_us_prices_prefers_bls_when_available(self):
        from datetime import date
        from unittest.mock import Mock, patch

        rows = [{"year": str(year), "period": period, "value": str(value)}
                for year, period, value in [(2025, "M09", 100), (2025, "M11", 100),
                                            (2026, "M09", 104), (2026, "M11", 105)]]
        response = Mock()
        response.json.return_value = {"status": "REQUEST_SUCCEEDED", "Results": {
            "series": [{"seriesID": sid, "data": rows} for sid in (L.BLS_CPI, L.BLS_CORE)]}}
        with patch.object(L.S._S, "post", return_value=response), patch.object(L.S._S, "get") as get:
            got = L.us_prices(date(2026, 12, 12))
        self.assertEqual((got["cpi"]["value"], got["cpi"]["change"], got["cpi"]["as_of"]), (5.0, 1.0, "2026-11"))
        self.assertEqual(got["source"], "미 노동통계국(BLS)")
        get.assert_not_called()

    def test_us_prices_fred_fallback_matches_indices_and_survives_restart(self):
        import json
        from datetime import date
        from unittest.mock import Mock, patch

        csv = ("\ufeffobservation_date,CPIAUCNS,CPILFENS\n1957-01-01,,28.5\n"
               "2025-09-01,100,200\n2025-10-01,.,.\n2025-11-01,100,200\n2025-12-01,100,200\n"
               "2026-11-01,105,208\n2026-10-01,106,210\n2026-09-01,104,206\n"
               "2026-12-01,NaN,Infinity\ninvalid,900,900\n2027-01-01,900,900\n")
        bls = Mock()
        bls.json.return_value = {"status": "REQUEST_NOT_PROCESSED", "Results": {}}
        for failure in (None, L.requests.ReadTimeout("BLS timed out")):
            with self.subTest(failure=type(failure).__name__), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "us_prices.json"
                with patch.object(L, "US_PRICES_PATH", path), \
                        patch.object(L.S._S, "post", return_value=bls, side_effect=failure) as post, \
                        patch.object(L.S._S, "get", return_value=Mock(text=csv)) as get, self.assertLogs(L.log, "WARNING"):
                    got = L.us_prices_kept(date(2026, 12, 12))
                    self.assertEqual(L.us_prices_kept(date(2026, 12, 12)), got)
                self.assertEqual(got["cpi"], {"name": "소비자물가", "value": 5.0, "change": 1.0,
                                             "as_of": "2026-11", "spark": [4.0, 5.0]})
                self.assertEqual(got["items"][0]["value"], 4.0)
                self.assertEqual(got["source"], "미 노동통계국(BLS) · FRED")
                self.assertEqual(json.loads(path.read_text())["data"], got)
                self.assertEqual(post.call_count, 1)
                self.assertEqual(get.call_count, 1)
                self.assertEqual(get.call_args.kwargs["params"]["id"], "CPIAUCNS,CPILFENS")
                self.assertEqual(get.call_args.kwargs["headers"]["User-Agent"], L.FRED_UA)

    def test_us_prices_failed_fallback_does_not_replace_saved_data(self):
        import json
        from datetime import date
        from unittest.mock import Mock, patch

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "us_prices.json"
            saved = json.dumps({"fetched": 1, "data": {"cpi": {"value": 3.0}}})
            path.write_text(saved)
            for text, why in (("<html>Service unavailable</html>", "FRED CSV가 아닌 응답"),
                              ("observation_date,CPIAUCNS,CPILFENS\n2026-11-01,105,208\n", "observations are insufficient")):
                with self.subTest(text=text), patch.object(L, "US_PRICES_PATH", path), patch.object(L.S, "FRED_RETRY_WAIT", 0), \
                        patch.object(L.S._S, "post", side_effect=L.requests.ReadTimeout), \
                        patch.object(L.S._S, "get", return_value=Mock(text=text)), self.assertLogs(L.log, "WARNING"):
                    with self.assertRaisesRegex(ValueError, why):
                        L.us_prices_kept(date(2026, 12, 12))
                self.assertEqual(path.read_text(), saved)

    def test_broad_dollar_uses_last_valid_daily_observations(self):
        csv = "\ufeffobservation_date,DTWEXBGS\n2026-11-20,120.0\n2026-11-24,121.2\n2026-11-21,120.4\n2026-11-23,.\n"
        got = L.broad_dollar_from_csv(csv)
        self.assertEqual(got["key"], "usd_broad")
        self.assertEqual(got["as_of"], "2026-11-24")
        self.assertEqual((got["value"], got["change"], got["change_pct"]), (121.2, 0.8, 0.66))
        self.assertEqual(got["days"], ["2026-11-20", "2026-11-21", "2026-11-24"])
        self.assertEqual(len(got["spark"]), 3)
        with self.assertRaisesRegex(ValueError, "자료가 부족"):
            L.broad_dollar_from_csv("observation_date,DTWEXBGS\n2026-11-24,.\n")

    def test_broad_dollar_uses_own_user_agent(self):
        from datetime import date
        from unittest import mock
        resp = mock.Mock(text="observation_date,DTWEXBGS\n2026-11-20,120.0\n2026-11-21,121.0\n")
        with mock.patch.object(L.S._S, "get", return_value=resp) as get:
            L.broad_dollar(date(2026, 11, 26))
        self.assertEqual(get.call_args.kwargs["headers"]["User-Agent"], L.FRED_UA)
        self.assertNotIn("Mozilla", L.FRED_UA)

    def test_fred_retries_alfred_then_without_dates(self):
        """FRED가 날짜 붙인 요청을 403으로 막으면(2026-12-19) ALFRED → FRED 날짜 없이 → 잠깐 쉬고 ALFRED 한 번 더."""
        import requests
        from unittest import mock

        def reply(code, text="observation_date,X\n2026-12-01,1\n"):
            r = mock.Mock(status_code=code, text=text if code == 200 else "<HTML>Access Denied</HTML>")
            r.raise_for_status.side_effect = None if code == 200 else requests.HTTPError(f"{code}")
            return r
        dated = {"id": "X", "cosd": "2026-11-01", "coed": "2026-12-19"}
        with mock.patch.object(L.S, "FRED_RETRY_WAIT", 0):
            # ALFRED는 열 이름에 판 날짜가 붙는다 → FRED처럼 'X'로
            with mock.patch.object(L.S._S, "get", side_effect=[reply(403), reply(200, "observation_date,X_20261218\n2026-12-01,1\n")]) as get:
                self.assertEqual(L.S.fred_csv("X", "2026-11-01", "2026-12-19"), "observation_date,X\n2026-12-01,1\n")
            self.assertEqual([(c.args[0], c.kwargs["params"]) for c in get.call_args_list],
                             [(L.S.FRED_CSV, dated), (L.S.ALFRED_CSV, dated)])
            with mock.patch.object(L.S._S, "get", side_effect=[reply(403), reply(403), reply(403), reply(200)]) as get:
                L.S.fred_csv("X", "2026-11-01", "2026-12-19")
            self.assertEqual([(c.args[0], c.kwargs["params"]) for c in get.call_args_list],
                             [(L.S.FRED_CSV, dated), (L.S.ALFRED_CSV, dated), (L.S.FRED_CSV, {"id": "X"}), (L.S.ALFRED_CSV, dated)])
            with mock.patch.object(L.S._S, "get", side_effect=[reply(200, "<HTML>blocked</HTML>")] * 4):
                with self.assertRaises(ValueError):  # 200이어도 CSV가 아니면 실패
                    L.S.fred_csv("X", "2026-11-01")
        self.assertEqual(L.S._plain_header("observation_date,CPIAUCNS_20261218,CPILFENS_20261218\n1,2,3"),
                         "observation_date,CPIAUCNS,CPILFENS\n1,2,3")

    def test_broad_dollar_falls_back_to_fed_h10(self):
        from datetime import date
        from unittest import mock
        import requests
        h10 = ('"Series Description","Broad Dollar Index -- Nominal, Daily","Major Dollar Index -- Nominal, Daily"\n'
               '"Unit:","Number","Number"\n"Unique Identifier: ","H10/H10/JRXWTFB_N.B","H10/H10/JRXWTFN_N.B"\n'
               '"Time Period","JRXWTFB_N.B","JRXWTFN_N.B"\n2026-12-09,124.5577,117.5\n2026-12-10,ND,ND\n'
               '2026-12-11,125.1602,118.3\n')
        resp = mock.Mock(text=h10)
        with mock.patch.object(L.S, "fred_csv", side_effect=requests.HTTPError("403")), \
                mock.patch.object(L.S._S, "get", return_value=resp) as get:
            got = L.broad_dollar(date(2026, 12, 19))
        self.assertIn("federalreserve.gov", get.call_args.args[0])
        self.assertEqual((got["value"], got["as_of"], got["days"]), (125.16, "2026-12-11", ["2026-12-09", "2026-12-11"]))
        self.assertEqual(got["source"], "미 연방준비제도(H.10)")
        with self.assertRaisesRegex(ValueError, "머리줄"):
            L.broad_dollar_from_h10("<html>error</html>")

    def test_pmms_skips_odd_lines(self):
        csv = "date,pmms30\n11/12/2026,7.11\n주: 설명 줄\n11/19/2026,7.28\n,\n"
        self.assertEqual(L.pmms_from_csv(csv)["value"], 7.28)

    def test_refresh_cycle_and_failure_backoff(self):
        """주기가 지나면 다시 받고, 못 받으면 직전 값을 보이면서 잠시 쉬었다 다시 간다."""
        import terminal.sources as S
        from datetime import date

        class Clock:
            t = 1_000_000.0
            def time(self): return self.t
        clock, calls, fail = Clock(), {"fed": 0, "bls": 0}, {"bls": False}

        def bls(today):
            calls["bls"] += 1
            if fail["bls"]:
                raise L.BlsError("REQUEST_NOT_PROCESSED")
            return {"cpi": {"value": calls["bls"]}, "items": []}

        def fed(today):
            calls["fed"] += 1
            return {"high": 4.0 + calls["fed"]}
        names = ["rates", "prices", "house", "fear_greed", "fx", "fed", "us_mortgage", "us_prices", "broad_dollar"]
        saved = {n: getattr(L, n) for n in names}
        saved_semi, saved_mi, saved_lt, saved_st = L.SEMI.semis, S.market_index, L.time, S.time
        tmp = tempfile.TemporaryDirectory()
        saved_path, L.US_PRICES_PATH = L.US_PRICES_PATH, Path(tmp.name) / "us_prices.json"
        try:
            for n in names:
                setattr(L, n, lambda *a: {})
            L.fed, L.us_prices, L.SEMI.semis = fed, bls, lambda today: {}
            S.market_index = lambda *a: {}
            L.time, S.time = clock, clock
            L._CACHE.clear(); L._FAILED.clear()
            today = date(2026, 11, 22)
            first = L.collect(today)
            self.assertEqual((first["fed"]["high"], first["us_prices"]["cpi"]["value"]), (5.0, 1))
            clock.t += 3 * 3600 - 1
            self.assertEqual(L.collect(today)["fed"]["high"], 5.0)            # 3시간 안: 그대로
            clock.t += 2
            self.assertEqual(L.collect(today)["fed"]["high"], 6.0)            # 3시간 지남: 새로 받음
            clock.t += 3 * 3600
            fail["bls"] = True
            got = L.collect(today)
            self.assertEqual(got["us_prices"]["cpi"]["value"], 1)             # 못 받으면 직전 값
            self.assertIn("미국 물가: BlsError", got["errors"])
            n = calls["bls"]
            clock.t += 9 * 60
            got = L.collect(today)
            self.assertEqual(calls["bls"], n)                                 # 10분 안엔 다시 안 감
            self.assertIn("미국 물가: BlsError", got["errors"])               # 화면엔 계속 알림
            fail["bls"] = False
            clock.t += 2 * 60
            got = L.collect(today)
            self.assertEqual((calls["bls"], got["us_prices"]["cpi"]["value"]), (n + 1, n + 1))  # 10분 뒤 다시 받음
            self.assertNotIn("미국 물가: BlsError", got["errors"])
            self.assertEqual(set(L.stamps()) >= {"미국 기준금리", "미국 물가", "환율"}, True)
            # 다시 켠 뒤(메모리 캐시가 빈 상태): 6시간 안이면 BLS에 묻지 않고 파일 값, 실패해도 파일의 마지막 값
            L._CACHE.clear(); L._FAILED.clear()
            got = L.collect(today)
            self.assertEqual((calls["bls"], got["us_prices"]["cpi"]["value"]), (n + 1, n + 1))
            L._CACHE.clear(); L._FAILED.clear()
            clock.t += 7 * 3600
            fail["bls"] = True
            got = L.collect(today)
            self.assertEqual((calls["bls"], got["us_prices"]["cpi"]["value"]), (n + 2, n + 1))
            self.assertIn("미국 물가: BlsError", got["errors"])
        finally:
            L.US_PRICES_PATH = saved_path
            tmp.cleanup()
            for n, f in saved.items():
                setattr(L, n, f)
            L.SEMI.semis, S.market_index, L.time, S.time = saved_semi, saved_mi, saved_lt, saved_st
            L._CACHE.clear(); L._FAILED.clear()

    def test_retry_after(self):
        self.assertEqual([L.retry_after(t) for t in (50, 600, 3 * 3600, 6 * 3600)], [50, 600, 600, 600])

    def test_us_rates_panel(self):
        from terminal import build
        m = {"macro": [{"key": "us10y", "name": "미 국채 10년", "value": 4.4, "change": -0.05, "as_of": "2026-11-20T17:00:00-05:00"}]}
        life = {"fed": {"low": 3.75, "high": 4.0, "as_of": "2026-11-19", "changed_at": "2026-09-17", "delta": 0.25},
                "us2y": {"key": "us2y", "name": "미 국채 2년", "value": 4.649, "change": -0.13, "as_of": "2026-11-20T17:05:00-05:00"},
                "us_mortgage": {"key": "us_mortgage", "name": "30년 주담대", "value": 7.28, "change": 0.17, "as_of": "2026-11-19"}}
        cps = [{"date": "2026-12-10", "title": "FOMC 금리 결정", "d_day": 18}]
        u = build._us_rates(m, life, {"base": {"value": 2.5}}, cps)
        self.assertEqual([x["key"] for x in u["items"]], ["us2y", "us10y", "us10y2y", "us_mortgage"])
        self.assertEqual(u["items"][1]["as_of"], "2026-11-20")
        self.assertEqual(u["items"][2], {"key": "us10y2y", "name": "미 국채 장단기 금리차 (10Y-2Y)",
                                         "value": -0.249, "change": 0.08, "as_of": "2026-11-20"})
        self.assertEqual((u["gap"], u["next_fomc"]), (-1.5, {"date": "2026-12-10", "d_day": 18}))
        m["macro"][0]["as_of"] = "2026-11-19T17:00:00-05:00"
        self.assertNotIn("us10y2y", [x["key"] for x in build._us_rates(m, life, None, [])["items"]])
        m["macro"][0]["as_of"] = "2026-11-20T17:00:00-05:00"
        no_fed = {"us2y": life["us2y"]}
        partial = build._us_rates(m, no_fed, None, cps)
        self.assertEqual([x["key"] for x in partial["items"]], ["us2y", "us10y", "us10y2y"])
        self.assertEqual(partial["items"][-1]["value"], -0.249)
        self.assertIsNone(partial["policy"])
        self.assertIsNone(partial["gap"])
        self.assertEqual([x["key"] for x in build._us_rates(m, {}, None, cps)["items"]], ["us10y"])
        self.assertIsNone(build._us_rates(m, life, None, [])["gap"])
        # 다음 FOMC가 일정 칸(30일) 밖이면 연준 공식 일정에서 직접 찾는다(12월 회의 뒤 1월 말까지 빈칸이던 것)
        from datetime import date
        from unittest import mock
        far = [{"date": "2027-01-27", "d_day": 35, "title": "FOMC 회의 마지막 날 (미국 현지일)"}]
        with mock.patch.object(build.FC, "events", return_value=far) as fc:
            self.assertEqual(build._us_rates(m, life, None, [], date(2026, 12, 23))["next_fomc"], {"date": "2027-01-27", "d_day": 35})
            fc.assert_called_once_with(date(2026, 12, 23), build.NEXT_FOMC_DAYS)
            self.assertEqual(build._us_rates(m, life, None, cps, date(2026, 12, 23))["next_fomc"]["date"], "2026-12-10")
        with mock.patch.object(build.FC, "events", return_value=[]):
            self.assertIsNone(build._us_rates(m, life, None, [], date(2026, 12, 23))["next_fomc"])


    def test_kr_rates_add_ten_year_and_spread_against_us_ten_year(self):
        from terminal import build
        rates = {"base": {"value": 2.5}, "items": [{"key": "ktb3y", "name": "국고채 3년", "value": 3.555, "change": 0.01, "as_of": "2026-12-10"},
                                                   {"key": "ktb10y", "name": "국고채 10년", "value": 3.878, "change": -0.05, "as_of": "2026-12-10"}]}
        spread = build._kr_us_spread(rates, {"key": "us10y", "value": 4.901})
        self.assertEqual(spread, [{"key": "krus10y", "name": "한미 10년 금리차", "value": -1.023, "change": None,
                                   "as_of": "2026-12-10", "us10y": 4.901}])
        self.assertEqual(build._kr_us_spread(rates, None), [])
        self.assertEqual(build._kr_us_spread({"items": rates["items"][:1]}, {"value": 4.9}), [])

class WatchTest(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(WL.nation("005930"), "KOR")
        self.assertEqual(WL.nation("0162Z0"), "KOR")
        self.assertEqual(WL.nation("NVDA.O"), "USA")
        self.assertEqual(WL.nation("JPM"), "USA")
        self.assertEqual(WL.nation("BRK_b"), "USA")
        for bad in ["../etc", "005930/../x", "", "NVDA.", "ABC\n", "1234567"]:
            self.assertIsNone(WL.nation(bad), bad)

    def test_find_korean_listing_by_english_name_without_duplicate(self):
        from unittest.mock import patch
        rows = [{"code": "005930", "name": "삼성전자", "market": "KOSPI"}]
        with patch.object(WL.S, "_json", return_value={"items": []}) as upstream, \
                patch.object(WL.RS, "snapshot", return_value={"rows": rows}):
            self.assertEqual(WL.search("Samsung")[0]["code"], "005930")
            self.assertFalse(WL.search("Samsung", country="USA"))
            upstream.return_value = {"items": [{"code": "005930", "name": "삼성전자", "nationCode": "KOR"}]}
            self.assertEqual(len(WL.search("Samsung")), 1)


class PortfolioTest(unittest.TestCase):
    def test_won_dollar_falls_back_to_fed_h10_table(self):
        from datetime import date
        from unittest import mock
        import requests
        from terminal import portfolio as P
        page = ("<tr>\n<th id=\"r1\" headers=\"a1\"> 9-DEC-26 </th>\n<td headers=\"a2 a1 r1\">   1330.7100   </td>\n</tr>"
                "<tr>\n<th id=\"r1\" headers=\"a1\">10-DEC-26 </th>\n<td headers=\"a2 a1 r1\">  ND  </td>\n</tr>"
                "<tr>\n<th id=\"r1\" headers=\"a1\">11-DEC-26 </th>\n<td headers=\"a2 a1 r1\">   1325.2800   </td>\n</tr>"
                "<tr>\n<th id=\"r1\" headers=\"a1\"> 3-JAN-00 </th>\n<td headers=\"a2 a1 r1\">   1128.0000   </td>\n</tr>")
        P._FX.clear()
        with mock.patch.object(P.S, "fred_csv", side_effect=requests.HTTPError("403")), \
                mock.patch.object(P.S._S, "get", return_value=mock.Mock(text=page)) as get:
            got = P._exchange_rates(date(2026, 12, 1), date(2026, 12, 19))
        P._FX.clear()
        self.assertIn("federalreserve.gov", get.call_args.args[0])
        self.assertEqual(got, {date(2026, 12, 9): 1330.71, date(2026, 12, 11): 1325.28})  # 휴일(ND)·범위 밖은 뺀다

    def test_common_sessions_historical_fx_and_initial_not_rebalanced_weights(self):
        from terminal import portfolio as P
        a, b, c, d, e = [date(2025, 1, i) for i in range(1, 6)]
        prices = {"005930": {a: 1000, b: 2000, c: 500, d: 3000, e: 4000},
                  "JPM": {a: 100, b: 900, c: 200, e: 50}}
        fx = {a: 1000, c: 1000, d: 2000, e: 4000}
        result = P.simulate({"005930": 6000, "JPM": 4000}, prices, fx, a, e)
        self.assertEqual([x["date"] for x in result["curve"]], [i.isoformat() for i in (a, c, e)])
        self.assertAlmostEqual(result["curve"][1]["return_pct"], 10)
        self.assertAlmostEqual(result["return_pct"], -20)
        self.assertAlmostEqual(result["drawdown_pct"], (0.8 / 1.1 - 1) * 100)
        self.assertEqual([h["return_pct"] for h in result["holdings"]], [0, -50])
        with self.assertRaises(LookupError):
            P.simulate({"005930": 10000}, prices, fx, a, b)

    def test_us_only_skips_fx_korea_only_uses_observed_rate(self):
        from unittest.mock import patch
        from terminal import portfolio as P
        a, b = date(2025, 1, 2), date(2025, 1, 3)
        with patch.object(P, "_closes", return_value={a: 100, b: 125}), \
                patch.object(P, "_exchange_rates", return_value={a: 1000, b: 1250}) as rates:
            self.assertAlmostEqual(P.view({"JPM": 10000}, a, b)["return_pct"], 25)
            rates.assert_not_called()
            self.assertAlmostEqual(P.view({"005930": 10000}, a, b)["return_pct"], 0)
            rates.assert_called_once_with(a, b)

    def test_api_rejects_bad_baskets_before_lookup_and_distinguishes_unavailable(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server
        client = TestClient(server.app)
        endpoint = "/api/portfolio/backtest"
        def basket(code="JPM", bp=10000):
            return {"code": code, "weight_bps": bp}
        valid = {"holdings": [basket()], "start": "2025-01-02", "end": "2025-02-02"}
        with patch.object(server.PF, "view", side_effect=server.PF.InsufficientHistory("history")) as calculate:
            for override in ({"holdings": []}, {"holdings": [basket(bp=5000)] * 2}, {"holdings": [basket(bp=9999)]},
                             {"holdings": [basket("../JPM")]}, {"holdings": [basket(bp=1.5)]}, {"end": "2025-01-02"},
                             {"end": "2021-01-01"}, {"start": "2020-01-01"}, {"end": "2100-01-01", "start": "2099-12-01"}):
                with self.subTest(override=override):
                    self.assertEqual(client.post(endpoint, json={**valid, **override}).status_code, 422)
            calculate.assert_not_called()
            self.assertEqual(client.post(endpoint, json=valid).json(), {"error": "insufficient_history"})
            calculate.side_effect = TimeoutError()
            self.assertEqual(client.post(endpoint, json=valid).status_code, 502)

    def test_us_listing_must_match_country_code_and_currency(self):
        from unittest.mock import patch
        from terminal import portfolio as P
        valid = {"nationType": "USA", "reutersCode": "JPM", "currencyType": {"code": "USD"}}
        with patch.object(P, "_LISTINGS", P.S.TTLCache(1)), patch.object(P.BT, "_history") as history, \
                patch.object(P.S, "_json", return_value={**valid, "currencyType": {"code": "CAD"}}):
            with self.assertRaises(LookupError):
                P._closes("JPM", date(2024, 1, 9))
            history.assert_not_called()

    def track_fixture(self):
        from unittest.mock import patch
        from contextlib import ExitStack
        from terminal import portfolio as P
        self.today = date(2026, 12, 11)
        a, b, c, d = date(2026, 9, 1), date(2026, 10, 1), date(2026, 10, 2), date(2026, 12, 10)
        self.days = (a, b, c, d)
        bars = {"005930": {a: 1000, b: 1500, d: 2000, self.today: 2900},
                "JPM": {a: 5, b: 20, c: 25, d: 30, self.today: 36}}
        live = {"005930": {"code": "005930", "name": "삼성전자", "price": 3000, "change_pct": 50},
                "JPM": {"code": "JPM", "error": "Timeout"}}
        stack = ExitStack()
        stack.enter_context(patch.object(P.BT, "_history", side_effect=lambda m, code, e: {k: (v, v) for k, v in bars[code].items()}))
        stack.enter_context(patch.object(P, "_fx_series", return_value={a: 1000, b: 1000, d: 2000}))
        stack.enter_context(patch.object(P.WL, "quote", side_effect=lambda code: live[code]))
        self.addCleanup(stack.close)
        return P

    def test_track_values_lots_from_purchase_date_at_daily_prices_and_fx(self):
        P = self.track_fixture()
        a, b, c, d = self.days
        r = P.track([{"code": "005930", "shares": 2, "price": 1000, "date": a},
                     {"code": "005930", "shares": 1, "price": 1500, "date": b},
                     {"code": "JPM", "shares": 1, "price": 20, "date": c}], self.today, 2500, 25)
        hist = r["history"]
        # 매수일부터, 빠진 종가·환율은 직전 값, 오늘 장중 봉 대신 지금 시세(없으면 마지막 종가)·환율
        self.assertEqual(hist["dates"], [x.isoformat() for x in (a, b, c, d, self.today)])
        self.assertEqual(hist["value"], [2, 4.5, 29.5, 33, 33.6])
        self.assertEqual(hist["cost"], [2, 3.5, 23.5, 23.5, 23.5])
        self.assertEqual(hist["parts"][0], [0, 2])
        self.assertEqual([(x["code"], x["value"]) for x in r["holdings"]], [("JPM", 30), ("005930", 3.6)])
        kr = r["holdings"][1]
        self.assertEqual((kr["shares"], kr["cost"], kr["avg_price"]), (3, 3.5, 3500 / 3))
        self.assertAlmostEqual(kr["fx_gain"], 3 * 3000 * (1 / 2500 - 1 / 1000))
        self.assertAlmostEqual(r["price_gain"] + r["fx_gain"], r["gain"])
        self.assertAlmostEqual(r["day"]["change"], 0.6)
        self.assertEqual(r["fx"], 2500)
        self.assertGreater(r["irr_pct"], 0)
        self.assertEqual(kr["lots"][0], {"date": a.isoformat(), "shares": 2, "price": 1000, "cost": 2})

    def test_track_rejects_codes_without_any_price(self):
        from unittest.mock import patch
        P = self.track_fixture()
        with patch.object(P.BT, "_history", return_value={}), self.assertRaises(P.InsufficientHistory):
            P.track([{"code": "JPM", "shares": 1, "price": 20, "date": self.days[0]}], self.today)

    def test_irr_annualises_and_skips_short_holdings(self):
        from terminal import portfolio as P
        a = date(2025, 1, 1)
        self.assertAlmostEqual(P._irr([(a, -100), (date(2026, 1, 1), 110)], date(2026, 1, 1)), 10, places=4)
        self.assertIsNone(P._irr([(a, -100), (date(2025, 1, 20), 110)], date(2025, 1, 20)))

    def test_demo_labels_holdings_and_summarises_last_three_months(self):
        from unittest.mock import patch
        P = self.track_fixture()
        a, b, c, d = self.days
        demo = (("005930", "삼성전자", "Samsung Electronics", "SEC", 2, 1000), ("JPM", "JP모건", "JPMorgan", "JPM", 1, 10))
        with patch.object(P, "DEMO", demo), patch.object(P, "DEMO_FX", 1000), patch.object(P, "DEMO_START", a):
            r = P.demo(self.today, 2500, 25)
        self.assertEqual([(x["label"], x["name_en"]) for x in r["holdings"]], [("JPM", "JPMorgan"), ("SEC", "Samsung Electronics")])
        self.assertEqual(r["invested"], 12)
        self.assertEqual(r["curve"], [23, 28, 32, 32.4])  # 9/11 이후(10/1부터)
        self.assertEqual(r["m3"]["from"], b.isoformat())
        self.assertAlmostEqual(r["return_pct"], (32.4 / 12 - 1) * 100)

    def test_card_summary_does_not_count_new_money_as_gain(self):
        P = self.track_fixture()
        a, b, c, d = self.days
        samsung = {"code": "005930", "shares": 2, "price": 1000, "date": a}
        # 10/2에 20달러어치를 더 샀다: 평가액은 3 → 32.4로 늘었지만 3개월 변동은 손익이 는 만큼(1 → 10.4)만
        r = P.summary(P.track([samsung, {"code": "JPM", "shares": 1, "price": 20, "date": c}], self.today, 2500, 25), self.today)
        self.assertEqual(r["history"]["value"], [2, 3, 28, 32, 32.4])
        self.assertEqual(r["curve"], [23, 28, 32, 32.4])
        self.assertEqual(r["m3"]["from"], b.isoformat())
        self.assertAlmostEqual(r["m3"]["change"], 9.4)
        self.assertAlmostEqual(r["m3"]["change_pct"], (32.4 / 23 - 1) * 100)
        self.assertAlmostEqual(r["return_pct"], (32.4 / 22 - 1) * 100)
        # 산 지 3개월이 안 됐으면 3개월 변동은 없고 추이는 원가에서 시작한다
        young = P.summary(P.track([{"code": "JPM", "shares": 1, "price": 20, "date": c}], self.today), self.today)
        self.assertIsNone(young["m3"])
        self.assertEqual(young["curve"], [20, 25, 30, 30])
        today = P.summary(P.track([{"code": "005930", "shares": 1, "price": 2500, "date": self.today}], self.today, 2500), self.today)
        self.assertEqual((today["m3"], today["curve"]), (None, [1.25, 1.2]))
        # 1센트가 안 되는 계좌도 계산이 멈추지 않는다
        tiny = P.summary(P.track([{**samsung, "shares": 0.001}], self.today, 2500), self.today)
        self.assertIsNone(tiny["m3"]["change_pct"])

    def test_track_and_news_api_validate_before_lookup(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server
        client = TestClient(server.app)
        today = server.S.now_kst().date()
        lot = {"code": "JPM", "shares": 1, "price": 10, "date": today.isoformat()}
        with patch.object(server.PF, "track", side_effect=server.PF.InsufficientHistory("x")) as track:
            for lots in ([], [{**lot, "code": "../JPM"}], [{**lot, "shares": 0}], [{**lot, "price": -1}],
                         [{**lot, "date": "2000-01-01"}], [{**lot, "date": "2999-01-01"}], [lot] * 21):
                with self.subTest(lots=lots):
                    self.assertEqual(client.post("/api/portfolio/track", json={"lots": lots}).status_code, 422)
            track.assert_not_called()
            self.assertEqual(client.post("/api/portfolio/track", json={"lots": [lot]}).json(), {"error": "insufficient_history"})
            # 대시보드 카드는 요약만, 포트폴리오 화면은 날짜별 추이까지
            track.side_effect, track.return_value = None, {"value": 12.0, "cost": 10.0, "gain_pct": 20.0, "holdings": [],
                "history": {"dates": [today.isoformat()], "value": [12.0], "cost": [10.0], "parts": [[12.0]]}}
            full, card = (client.post(f"/api/portfolio/track{q}", json={"lots": [lot]}).json() for q in ("", "?card=1"))
            self.assertEqual((full["history"]["value"], "curve" in full), ([12.0], False))
            self.assertEqual((card["curve"], card["m3"], card["return_pct"], "history" in card), ([10.0, 12.0], None, 20.0, False))
        self.assertEqual(client.get("/api/portfolio/news?codes=../x").status_code, 400)
        item = {"codes": ["JPM"], "kind": "news", "title": "t", "url": "u", "at": "2026-12-11T09:00:00+09:00"}
        with patch.object(server.PF, "news", return_value=[item]) as news, patch.object(server.FL, "for_code", return_value=[]):
            self.assertEqual(client.get("/api/portfolio/news?codes=JPM,../x").json()["items"], [item])
            self.assertEqual(news.call_args.args[0], ["JPM"])

    def test_demo_api_caches_and_keeps_last_value_when_sources_fail(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server
        client = TestClient(server.app)
        with patch.object(server, "_demo_cache", server.S.TTLCache(1)), \
                patch.object(server.PF, "demo", side_effect=TimeoutError()) as demo:
            self.assertEqual(client.get("/api/portfolio/demo").status_code, 502)
            demo.side_effect, demo.return_value = None, {"value": 1.0, "holdings": []}
            self.assertEqual(client.get("/api/portfolio/demo").json()["value"], 1.0)
            self.assertIn("as_of", client.get("/api/portfolio/demo").json())
            self.assertEqual(demo.call_count, 2)
            server._demo_cache._d["demo"] = (0, {"value": 2.0})  # 5분 지난 직전 값
            demo.side_effect = TimeoutError()
            self.assertEqual(client.get("/api/portfolio/demo").json(), {"value": 2.0})

    def test_english_updates_use_english_news_and_translated_filing_titles(self):
        from unittest.mock import MagicMock, patch
        from fastapi.testclient import TestClient
        import server
        from terminal import headlines_en as HE
        from terminal import portfolio as PF
        rss = """<rss><channel>
<item><title>Old Apple story - Reuters</title><source>Reuters</source><link>https://x/1</link><pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Apple (AAPL) Stock Price and Data - Business Insider</title><source>Business Insider</source><link>https://x/2</link><pubDate>Thu, 10 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>KB Financial replaces heads - 조선일보</title><source>조선일보</source><link>https://x/3</link><pubDate>Wed, 09 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>한국어 제목</title><source>Yonhap</source><link>https://x/4</link><pubDate>Thu, 10 Dec 2026 11:00:00 GMT</pubDate></item>
</channel></rss>""".encode()
        with patch.object(PF.S._S, "get", return_value=MagicMock(content=rss)) as get:
            got = PF._english_news("AAPL.O", "Apple")
        self.assertIn("%22Apple%22%20AAPL%20when%3A7d", get.call_args.args[0])
        # 시세 화면 링크·한국어 제목은 빼고, 언론사 꼬리는 떼고 영어 이름으로, 새것부터
        self.assertEqual([(x["title"], x["source"]) for x in got],
                         [("KB Financial replaces heads", "Chosun Ilbo"), ("Old Apple story", "Reuters")])
        # 429를 받으면 한동안 묻지 않는다(같은 서버 주소로 받는 정치·브리핑 뉴스까지 막히지 않게)
        limited = MagicMock(status_code=429)
        limited.raise_for_status.side_effect = PF.HTTPError("429")
        with patch.object(PF, "_gnews_paused_until", 0.0), patch.object(PF.S._S, "get", return_value=limited) as get:
            self.assertRaises(PF.HTTPError, PF._english_news, "AAPL.O", "Apple")
            self.assertRaises(RuntimeError, PF._english_news, "JPM", "JPMorgan Chase")
            self.assertEqual(get.call_count, 1)

        client = TestClient(server.app)
        filing = {"title": "기업가치제고계획(자율공시)", "date": "20261210", "url": "https://dart/x", "kind_en": "Value-up plan"}
        with patch.object(server.WL, "quote", side_effect=lambda c: {"code": c, "name_en": {"JPM": "JPMorgan Chase"}.get(c, "Samsung Electronics")}), \
                patch.object(server.PF, "news", return_value=[]) as news, \
                patch.object(server.FL, "for_code", return_value=[filing]), \
                patch.object(HE, "_known", {"기업가치제고계획(자율공시)": "Corporate value-up plan (voluntary)"}), \
                patch.object(HE, "refresh_soon"):
            items = client.get("/api/portfolio/news?codes=JPM,005930&lang=en").json()["items"]
            self.assertEqual(news.call_args.args[2], {"JPM": "JPMorgan Chase", "005930": "Samsung Electronics"})
            self.assertEqual(items[0]["title_en"], "Corporate value-up plan (voluntary)")
            client.get("/api/portfolio/news?codes=JPM")
            self.assertIsNone(news.call_args.args[2])  # 한국어 화면은 그대로 네이버 뉴스
            self.assertEqual(client.get("/api/portfolio/news?codes=JPM&lang=fr").status_code, 422)


class HeadlinesEnTest(unittest.TestCase):
    def test_outlet_names_cache_and_ai_answers_without_korean(self):
        from unittest.mock import patch
        from terminal import headlines_en as HE
        with patch.object(HE, "_known", {"재경일보": "Jaekyung Ilbo", "코스피 급락": "KOSPI plunges"}), \
                patch.object(HE, "_pending", set()), patch.object(HE, "_skipped", set()):
            self.assertEqual(HE.source_en("연합뉴스"), "Yonhap")
            self.assertEqual(HE.source_en("폴리뉴스 Polinews"), "Polinews")
            self.assertEqual(HE.source_en("재경일보"), "Jaekyung Ilbo")
            self.assertIsNone(HE.source_en("모르는일보"))
            self.assertEqual(HE.label({"title": "코스피 급락", "source": "Reuters"}),
                             {"title": "코스피 급락", "source": "Reuters", "title_en": "KOSPI plunges", "source_en": "Reuters"})
            HE.want(["코스피 급락", "새 제목", "English already", None])
            HE.want_sources(["연합뉴스", "모르는일보", "재경일보"])
            self.assertEqual(HE._pending, {"새 제목", "모르는일보"})
            answer = HE.PairList(items=[HE.Pair(ko="새 제목", en="New headline"), HE.Pair(ko="모르는일보", en="모르는 Daily"),
                                        HE.Pair(ko="지어낸 제목", en="Made up")])
            with patch.object(HE.ai, "structured", return_value=answer):
                self.assertEqual(HE._ask(["새 제목", "모르는일보"]), {"새 제목": "New headline"})


class BacktestTest(unittest.TestCase):
    @staticmethod
    def bars(rows):
        return {date.fromisoformat(day): (opened, closed) for day, opened, closed in rows}

    def test_uses_new_prior_us_close_once_and_compounds_net_of_costs(self):
        from terminal import backtest as BT
        kr = self.bars([
            ("2026-11-20", 100, 90), ("2026-11-23", 100, 110), ("2026-11-24", 100, 96),
            ("2026-11-25", 100, 101), ("2026-11-30", 100, 105),
        ])
        us = self.bars([
            ("2026-11-19", 100, 100), ("2026-11-20", 100, 101), ("2026-11-23", 101, 105),
            ("2026-11-25", 105, 120), ("2026-11-27", 120, 114), ("2026-11-30", 114, 200),
        ])
        start, end = date(2026, 11, 23), date(2026, 11, 30)
        r = BT.run(kr, us, start, end, "up", 100, 100)
        self.assertEqual((r["sessions"], r["matched"], r["trades"]), (4, 3, 2))
        self.assertEqual([(x["date"], x["us_date"]) for x in r["recent"]],
                         [("2026-11-24", "2026-11-23"), ("2026-11-23", "2026-11-20")])
        self.assertAlmostEqual(r["return_pct"], (1.09 * 0.95 - 1) * 100)
        self.assertAlmostEqual(r["benchmark_pct"], (1.09 * 0.95 * 1.00 * 1.04 - 1) * 100)
        self.assertAlmostEqual(r["drawdown_pct"], -5)
        self.assertEqual(r["win_pct"], 50)
        self.assertEqual(r["annual"][0]["trades"], 2)
        self.assertEqual((r["holdout"]["from"], r["holdout"]["trades"]), ("2026-11-25", 0))
        self.assertAlmostEqual(r["holdout"]["return_pct"], 0)
        self.assertAlmostEqual(r["holdout"]["benchmark_pct"], 4)
        r = BT.run(kr, us, start, end, "down", 100, 100)
        self.assertEqual([(x["date"], x["us_date"]) for x in r["recent"]], [("2026-11-30", "2026-11-27")])
        self.assertAlmostEqual(r["return_pct"], 4)  # 미국 하락 신호여도 한국 종목은 매수

    def test_no_signals_at_threshold_stays_in_cash(self):
        from terminal import backtest as BT
        kr = self.bars([("2026-11-23", 100, 110)])
        us = self.bars([("2026-11-19", 100, 100), ("2026-11-20", 100, 101)])
        day = date(2026, 11, 23)
        r = BT.run(kr, us, day, day, "up", 200, 20)
        self.assertEqual((r["return_pct"], r["trades"], r["win_pct"], r["avg_pct"]), (0, 0, None, None))
        self.assertAlmostEqual(r["benchmark_pct"], 9.8)

    def test_annual_returns_rebase_and_include_year_end(self):
        from terminal import backtest as BT
        kr = self.bars([("2025-12-30", 100, 110), ("2026-01-02", 100, 90)])
        us = self.bars([("2025-12-26", 100, 100), ("2025-12-29", 100, 105),
                        ("2025-12-31", 100, 110)])
        r = BT.run(kr, us, date(2025, 12, 30), date(2026, 1, 2), "up", 100, 0)
        self.assertEqual(len(r["annual"]), 2)
        self.assertAlmostEqual(r["annual"][0]["return_pct"], 10)
        self.assertAlmostEqual(r["annual"][1]["return_pct"], -10)
        self.assertAlmostEqual(r["training"]["return_pct"], 10)
        self.assertAlmostEqual(r["holdout"]["return_pct"], -10)


class FomcCalendarTest(unittest.TestCase):
    def test_official_dates_parse_and_fallback_avoids_duplicate(self):
        from unittest import mock
        from terminal import fomc_calendar as FC, sources as S
        html = """<h4><a>2027 FOMC Meetings</a></h4>
            <div class="fomc-meeting__month"><strong>January</strong></div>
            <div class="fomc-meeting__date">26-27*</div>
            <div class="fomc-meeting__month"><strong>April/May</strong></div>
            <div class="fomc-meeting__date">30-1</div>"""
        self.assertEqual(FC.parse(html), ["2027-01-27", "2027-05-01"])
        automatic = {"date": "2026-12-09", "title": "FOMC 회의", "d_day": 9}
        with mock.patch.object(FC, "events", return_value=[automatic]):
            events = S.checkpoints(date(2026, 12, 1), days=30, limit=100)
        self.assertEqual(sum("FOMC" in x.get("title", "") for x in events), 1)


class BeaCalendarTest(unittest.TestCase):
    def test_release_parsing_timezone_and_duplicate(self):
        from unittest import mock
        from terminal import bea_calendar as BC, sources as S
        text = """BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:GDP (Third Estimate)\\, Industries\\, 3rd Quarter 2026
DTSTART:20261223T133000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:Personal Income and Outlays\\, Novem
 ber 2026
DTSTART;VALUE=DATE-TIME:20261223T133000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:GDP by County and Personal Income by County\\, 2025
DTSTART:20261202T133000Z
END:VEVENT
END:VCALENDAR"""
        rows = BC.parse(text)
        self.assertEqual([x["kind"] for x in rows], ["gdp", "pce"])
        self.assertIn("November 2026", rows[1]["summary"])
        value = {"at": "2026-12-22T12:00:00+09:00", "events": rows}
        with mock.patch.object(BC, "_loaded", True), mock.patch.object(BC, "_data", value), \
             mock.patch.object(BC, "_failed", False), \
             mock.patch.object(S, "now_kst", return_value=datetime.fromisoformat("2026-12-22T13:00:00+09:00")):
            events = BC.events(date(2026, 12, 22), 30)
        self.assertEqual([(x["date"], x["time_kst"]) for x in events], [("2026-12-23", "22:30")] * 2)
        self.assertIn("3rd Quarter 2026", events[0]["why"])

    def test_invalid_calendar_and_refresh_failure_are_explicit(self):
        from unittest import mock
        from terminal import bea_calendar as BC, sources as S
        with self.assertRaises(ValueError):
            BC.parse("BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:GDP (Advance Estimate)\nDTSTART:20270101\nEND:VEVENT\nEND:VCALENDAR")
        value = {"at": "2026-12-22T12:00:00+09:00", "events": [
            {"kind": "pce", "release_at": "2026-12-23T13:30:00+00:00",
             "summary": "Personal Income and Outlays, November 2026"}]}
        with mock.patch.object(BC, "_loaded", True), mock.patch.object(BC, "_data", value), \
             mock.patch.object(BC, "_failed", True), \
             mock.patch.object(S, "now_kst", return_value=datetime.fromisoformat("2026-12-22T13:00:00+09:00")):
            event = BC.events(date(2026, 12, 22), 30)[0]
        self.assertIn("갱신이 지연", event["why"])

    def test_official_event_replaces_matching_manual_only(self):
        import json
        from unittest import mock
        from terminal import bea_calendar as BC, fomc_calendar as FC, sources as S
        manual = {"updated": "2026-11-01", "events": [
            {"date": "2026-12-23", "title": "미 PCE 물가", "country": "US", "stars": 3},
            {"date": "2026-12-23", "title": "한국 GDP", "country": "KR", "stars": 3},
        ]}
        automatic = {"date": "2026-12-23", "title": "BEA PCE", "country": "US",
                     "calendar_type": "pce", "d_day": 22}
        with mock.patch("pathlib.Path.read_text", return_value=json.dumps(manual)), \
             mock.patch.object(BC, "events", return_value=[automatic]), \
             mock.patch.object(FC, "events", return_value=[]):
            events = S.checkpoints(date(2026, 12, 1), limit=100)
        self.assertEqual({e["title"] for e in events}, {"BEA PCE", "한국 GDP"})


class EconomicCalendarTest(unittest.TestCase):
    def test_forecast_snapshot_and_actual_require_release_boundaries(self):
        from terminal import economic_calendar as EC
        parse = datetime.fromisoformat
        before = parse("2026-12-10T13:20:00+00:00")
        release = parse("2026-12-10T13:30:00+00:00")
        after = parse("2026-12-10T13:35:00+00:00")
        row = {"CalendarId": "123", "Country": "United States", "Importance": 3,
               "DateSpan": 0, "Date": "2026-12-10T13:30:00", "Event": "Inflation Rate YoY",
               "Reference": "Nov", "ReferenceDate": "2026-11-30T00:00:00",
               "Forecast": "3.2%", "TEForecast": "9%", "Actual": "3.3%", "Unit": "%"}
        first = EC.merge({}, [([row], before, before)])
        self.assertEqual(first["events"]["123"]["forecast"], "3.2%")
        self.assertIsNone(first["events"]["123"]["actual"])
        crossing = EC.merge(first, [([{**row, "Forecast": "4%"}], before, after)])
        self.assertEqual(crossing["events"]["123"]["forecast"], "3.2%")
        self.assertIsNone(crossing["events"]["123"]["actual"])
        published = EC.merge(crossing, [([{**row, "Forecast": "4%"}], release, after)])
        self.assertEqual((published["events"]["123"]["forecast"], published["events"]["123"]["actual"]), ("3.2%", "3.3%"))
        changed = EC.merge(published, [([{**row, "Date": "2026-12-11T13:30:00"}], after, after)])
        self.assertIsNone(changed["events"]["123"]["actual"])
        self.assertEqual(changed["events"]["123"]["forecast"], "3.2%")
        late_only = EC.merge({}, [([row], release, after)])
        self.assertIsNone(late_only["events"]["123"]["forecast"])
        self.assertEqual(late_only["events"]["123"]["actual"], "3.3%")
        estimated = EC.merge({}, [([{**row, "DateSpan": 1}], before, before)])
        self.assertEqual(estimated["events"], {})
        pce = EC.merge({}, [([{**row, "Importance": 1, "Event": "Core PCE Price Index MoM"}], before, before)])
        self.assertIn("123", pce["events"])

    def test_display_is_gated_and_never_leaks_future_values(self):
        import os
        from unittest import mock
        from terminal import economic_calendar as EC
        now = datetime.fromisoformat("2026-12-10T13:20:00+00:00")
        row = {"release_at": "2026-12-10T13:30:00+00:00", "title": "CPI",
               "forecast": "3%", "forecast_at": "2026-12-10T13:25:00+00:00",
               "actual": "4%", "actual_at": "2026-12-10T13:35:00+00:00"}
        data = {"at": "2026-12-10T13:19:00+00:00", "events": {"1": row}}
        with mock.patch.dict(os.environ, {"TE_CALENDAR_PUBLIC_DISPLAY": "0", "TE_API_KEY": "test-key"}):
            self.assertEqual(EC.view(now)["state"], "disabled")
        with mock.patch.dict(os.environ, {"TE_CALENDAR_PUBLIC_DISPLAY": "1", "TE_API_KEY": ""}):
            self.assertEqual(EC.view(now)["state"], "missing_key")
        with mock.patch.dict(os.environ, {"TE_CALENDAR_PUBLIC_DISPLAY": "1", "TE_API_KEY": "test-key"}), \
             mock.patch.object(EC, "_loaded", True), mock.patch.object(EC, "_data", data), \
             mock.patch.object(EC, "_failed", False):
            result = EC.view(now)
        self.assertEqual(result["state"], "ok")
        self.assertIsNone(result["upcoming"][0]["forecast"])
        self.assertIsNone(result["upcoming"][0]["actual"])
        self.assertEqual(result["upcoming"][0]["time_kst"], "22:30")

    def test_refresh_persists_and_retains_previous_data_on_failure(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        from terminal import economic_calendar as EC, sources as S
        now = datetime.fromisoformat("2026-12-10T13:20:00+00:00")
        row = {"CalendarId": "123", "Country": "United States", "Importance": 3,
               "DateSpan": 0, "Date": "2026-12-10T13:30:00", "Event": "CPI",
               "Reference": "Nov", "Forecast": "3.2%"}
        response = mock.Mock()
        response.json.return_value = [row]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"TE_CALENDAR_PUBLIC_DISPLAY": "1", "TE_API_KEY": "test-key"}), \
             mock.patch.object(EC, "PATH", Path(tmp) / "calendar.json"), \
             mock.patch.object(EC, "_loaded", True), mock.patch.object(EC, "_data", {}), \
             mock.patch.object(EC, "_tried", None), mock.patch.object(EC, "_running", False), \
             mock.patch.object(EC, "_failed", False), mock.patch.object(S, "now_kst", return_value=now), \
             mock.patch.object(S._S, "get", return_value=response) as get, \
             mock.patch.object(EC.threading, "Thread") as thread:
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
            EC.refresh_soon(now)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "test-key")
            self.assertNotIn("test-key", get.call_args.args[0])
            self.assertTrue(EC.PATH.exists())
            self.assertEqual(EC.view(now)["upcoming"][0]["forecast"], "3.2%")
            get.side_effect = RuntimeError("unavailable")
            EC.refresh_soon(now + EC.INTERVAL)
            result = EC.view(now + EC.INTERVAL)
            self.assertEqual(result["state"], "stale")
            self.assertEqual(result["recent"][0]["forecast"], "3.2%")


class FearGreedTest(unittest.TestCase):
    def test_band_uses_rounded_score(self):
        self.assertEqual(L.fg_band(24.58), "공포")        # 화면엔 25로 보이니 공포
        self.assertEqual(L.fg_band(24.4), "극단적 공포")
        self.assertEqual(L.fg_band(55.4), "중립")
        self.assertEqual(L.fg_band(75.6), "극단적 탐욕")


class UsSummaryTest(unittest.TestCase):
    def test_indices_and_movers(self):
        m = market()
        m["indices"] += [
            {"key": ".INX", "name": "S&P 500", "value": 7000.0, "change_pct": -0.2, "status": "CLOSE", "as_of": "2026-11-18T16:00:00-05:00"},
            {"key": ".IXIC", "name": "나스닥", "value": 24000.0, "change_pct": 0.4, "status": "CLOSE", "as_of": "2026-11-18T16:00:00-05:00"},
        ]
        m["leaders"]["US"] = [{"name": "AMD", "change_pct": 5.3}, {"name": "엔비디아", "change_pct": -2.9}, {"name": "애플", "change_pct": 0.1}]
        us = B.us_summary(m)
        self.assertFalse(us["open"])
        self.assertEqual(us["date"], "2026-11-18")
        self.assertEqual([q["name"] for q in us["indices"]], ["S&P 500", "나스닥"])
        self.assertEqual((us["leaders"]["up"], us["leaders"]["best"]["name"], us["leaders"]["worst"]["name"]), (2, "AMD", "엔비디아"))


class SemiTest(unittest.TestCase):
    def test_pct_rank_rsi_rolling(self):
        self.assertEqual(SM.pct_rank([1, 2, 3, 4], 4), 87.5)
        self.assertEqual(SM.rsi([float(i) for i in range(1, 30)])[-1], 100.0)
        self.assertEqual(SM.rolling_ext([1, 3, 2, 5, 4], 3, True), [None, None, 3, 5, 5])
        self.assertEqual(SM.rolling_ext([1, 3, 2, 5, 4], 3, False), [None, None, 1, 2, 2])

    def test_breadth_all_rising(self):
        rows = [{"localDate": f"D{i:04d}", "closePrice": 100 + i, "accumulatedTradingVolume": 10} for i in range(300)]
        b = SM.breadth([r["localDate"] for r in rows], [rows] * 5)
        self.assertEqual((b["breadth"][-1], b["strength"][-1], b["upratio"][-1]), (100.0, 100.0, 1.0))

    def test_export_no_lookahead(self):
        yoy = {f"{y}{m:02d}": float(m) for y in (2022, 2023, 2024) for m in range(1, 13)}
        raw, _ = SM.export_by_day(["20241019", "20241020"], yoy)
        self.assertEqual(raw, [8.0, 9.0])   # 9월 값은 10월 20일부터

    def test_rising_is_greed_and_falling_is_fear(self):
        import math
        def rows(xs):
            return [{"localDate": f"D{i:04d}", "closePrice": x, "accumulatedTradingVolume": 10} for i, x in enumerate(xs)]
        base = [100 * (1 + 0.1 * math.sin(i / 9)) for i in range(800)]
        up = base + [base[-1] * (1.004 ** k) for k in range(1, 80)]
        down, x = list(base), base[-1]
        for k in range(79):                       # 출렁이며 빠지는 하락(-3.5%, +1.5% 번갈아)
            x *= 0.965 if k % 2 == 0 else 1.015
            down.append(x)
        flat = rows([100.0] * len(up))
        meta = {"key": "T", "name": "t", "url": ""}
        hi = SM.market(meta, rows(up), flat, [rows(up)] * 5)["total"][-1]
        lo = SM.market(meta, rows(down), flat, [rows(down)] * 5)["total"][-1]
        self.assertGreater(hi, 65)
        self.assertLess(lo, 25)
        self.assertEqual(SM.band(24.6), "공포")


class SharedTest(unittest.TestCase):
    def test_one_band_for_every_gauge(self):
        from terminal import sources as S
        for v in (24.4, 24.6, 44.6, 55, 55.6, 75, 75.6):
            self.assertEqual({B.band(v), L.fg_band(v), SM.band(v)}, {S.band(v)})
        self.assertEqual(S.band(55), "중립")
        self.assertEqual(S.band(75), "탐욕")

    def test_ttl_cache_cap_peek_and_errors(self):
        from terminal.sources import TTLCache
        c = TTLCache(3)
        for k in "abcd":
            c.put(k, k)
        self.assertEqual((len(c), c.peek("a"), c.peek("d")), (3, None, "d"))  # 오래된 것부터 지움
        self.assertEqual(c.get("d", 60, lambda: "new"), "d")                  # 아직 신선
        self.assertEqual(c.get("d", 0, lambda: "new"), "new")                 # 만료면 다시
        with self.assertRaises(RuntimeError):
            c.get("e", 60, lambda: (_ for _ in ()).throw(RuntimeError()))
        self.assertIsNone(c.peek("e"))                                        # 실패는 저장하지 않음

    def test_quotes_take_all_ten(self):
        orig = WL.quote
        try:
            WL.quote = lambda code: {"code": code}
            codes = [f"00{i}930" for i in range(10)] + ["005930"]
            self.assertEqual(len(WL.quotes(codes)), 10)
        finally:
            WL.quote = orig


class EarningsTest(unittest.TestCase):
    """실적 발표일: 미국 시각 → 한국 시각, 공시 본문 읽기, 일정 칸·주말 일정·브리핑 자료."""
    SAMSUNG = ("삼성전자/기업설명회(IR) 개최(안내공시) 1. 일시 및 장소 일시 2026-10-29 10:00 장소 - 2. 참가 대상자 투자자 "
               "3. 개최목적 2026년 3분기 경영실적 발표 4. 개최방법 Conference Call 5. 후원기관 -")
    FORUM = ("1. 일시 및 장소 일시 2026-11-18 13:00 장소 싱가포르 2. 참가 대상자 글로벌 투자자 "
             "3. 개최목적 당사의 기술 경쟁력과 사업 전략을 투자자에게 전달 4. 개최방법 Investor Forum")

    def setUp(self):
        from terminal import earnings as EARN
        self.EARN, self.real = EARN, EARN._DATA
        ev = [
            {"date": "2026-11-25", "time_kst": "새벽", "title": "델 실적", "name": "델", "country": "US", "kind": "earnings", "stars": 2, "why": "AI 서버"},
            {"date": "2026-11-26", "time_kst": "10:00", "title": "삼성전자 실적", "name": "삼성전자", "country": "KR", "kind": "earnings", "stars": 3, "why": "메모리"},
            {"date": "2026-11-26", "time_kst": "밤", "title": "애플 실적", "name": "애플", "country": "US", "kind": "earnings", "stars": 3, "why": "아이폰"},
            {"date": "2026-11-27", "time_kst": "새벽", "title": "마이크론 실적", "name": "마이크론", "country": "US", "kind": "earnings", "stars": 3, "why": "메모리"},
        ]
        EARN._DATA = {"at": "2026-11-22T10:00:00+09:00", "events": ev, "errors": []}

    def tearDown(self):
        self.EARN._DATA = self.real

    def test_us_time_to_kst(self):
        from datetime import date
        d = date(2026, 12, 9)
        ah = self.EARN.us_event({"symbol": "AVGO", "time": "time-after-hours"}, d)
        self.assertEqual((ah["date"], ah["time_kst"], ah["title"], ah["stars"]), ("2026-12-10", "새벽", "브로드컴 실적", 3))
        pm = self.EARN.us_event({"symbol": "JPM", "time": "time-pre-market"}, d)
        self.assertEqual((pm["date"], pm["time_kst"]), ("2026-12-09", "밤"))
        self.assertEqual(self.EARN.us_event({"symbol": "MU", "time": "time-not-supplied"}, d)["time_kst"], "밤~새벽")
        self.assertIsNone(self.EARN.us_event({"symbol": "BHP", "time": "time-pre-market"}, d))  # 목록에 없는 회사

    def test_parse_ir(self):
        self.assertEqual(self.EARN.parse_ir(self.SAMSUNG), {"date": "2026-10-29", "time": "10:00", "purpose": "2026년 3분기 경영실적 발표"})
        self.assertIsNone(self.EARN.parse_ir(self.FORUM))  # 실적 설명회가 아닌 IR(포럼·NDR)은 버린다
        t = "1. 일시 2027년 1월 29일 (목) 9:30 2. 대상 3. 개최목적 2026년 4분기 실적발표 4. 방법"
        self.assertEqual(self.EARN.parse_ir(t)["date"], "2027-01-29")
        self.assertEqual(self.EARN.parse_ir(t)["time"], "09:30")
        self.assertEqual(self.EARN.doc_text("<style>x{}</style><p>2026년 &nbsp;4분기</p>".encode()), "2026년 4분기")

    def test_upcoming_order_and_stars(self):
        from datetime import date
        got = self.EARN.upcoming(date(2026, 11, 22))
        self.assertEqual([e["title"] for e in got], ["델 실적", "삼성전자 실적", "애플 실적", "마이크론 실적"])  # 새벽 < 10:00 < 밤
        self.assertEqual(got[0]["d_day"], 3)
        self.assertEqual(len(self.EARN.upcoming(date(2026, 11, 22), min_stars=3)), 3)
        self.assertEqual(self.EARN.upcoming(date(2026, 11, 26))[0]["title"], "삼성전자 실적")  # 지난 일정은 빠짐

    def test_one_per_company_and_failed_day_keeps_old(self):
        from datetime import date
        EARN = self.EARN
        a = {"date": "2026-12-01", "time_kst": "새벽", "ticker": "MU"}
        b = {"date": "2027-03-01", "time_kst": "새벽", "ticker": "MU"}
        self.assertEqual(EARN._first_per_company([b, a], "ticker"), [a])
        real = EARN._nasdaq_day

        def fake(d):
            if d == date(2026, 11, 24):
                raise TimeoutError()
            return [{"symbol": "MRVL", "time": "time-after-hours"}] if d == date(2026, 12, 1) else []
        def no_backup():
            raise ConnectionError()
        real_backup = EARN._backup_rows
        EARN._nasdaq_day, EARN._backup_rows = fake, no_backup
        try:
            prev = [{"date": "2026-11-25", "us_date": "2026-11-24", "time_kst": "새벽", "ticker": "DELL", "country": "US", "title": "델 실적"}]
            got, errs = EARN.us_events(date(2026, 11, 22), prev, days=12)
        finally:
            EARN._nasdaq_day, EARN._backup_rows = real, real_backup
        self.assertEqual([e["ticker"] for e in got], ["DELL", "MRVL"])
        self.assertEqual(errs, ["실적(미국) 1일 못 읽음: TimeoutError"])

    def test_nasdaq_down_uses_backup_dates_and_known_time(self):
        """Nasdaq이 막히면 예비 출처의 날짜를 쓰고, 시각은 전에 받은 값을 잇는다. 예비에서 빠진 회사는 지난 자료."""
        from datetime import date
        from unittest import mock
        EARN = self.EARN

        def down(d):
            raise TimeoutError()
        backup = ({"2026-11-24": [{"symbol": "DELL"}], "2026-11-25": [{"symbol": "MU"}]}, {"MRVL"})
        prev = [{"date": "2026-11-25", "us_date": "2026-11-24", "time_kst": "새벽", "ticker": "DELL", "country": "US"},
                {"date": "2026-12-02", "us_date": "2026-12-01", "time_kst": "새벽", "ticker": "MRVL", "country": "US"}]
        with mock.patch.object(EARN, "_nasdaq_day", down), mock.patch.object(EARN, "_backup_rows", return_value=backup):
            got, errs = EARN.us_events(date(2026, 11, 22), prev, days=12)
        self.assertEqual(errs, [])
        by = {e["ticker"]: e for e in got}
        self.assertEqual(sorted(by), ["DELL", "MRVL", "MU"])
        self.assertEqual((by["DELL"]["date"], by["DELL"]["time_kst"]), ("2026-11-25", "새벽"))  # 아는 시각
        self.assertEqual((by["MU"]["date"], by["MU"]["time_kst"]), ("2026-11-25", EARN.NO_TIME))  # 모르는 시각

    def test_backup_date_parses_stockanalysis_data(self):
        from unittest import mock
        EARN = self.EARN

        def page(*data):
            return mock.Mock(json=lambda: {"nodes": [None, {"type": "data", "data": list(data)}]}, raise_for_status=lambda: None)
        with mock.patch.object(EARN.S._S, "get", return_value=page({"earningsDate": 1, "earningsDateLabel": 2},
                                                                   "Jan 14, 2027", "Earnings Date")) as get:
            self.assertEqual(EARN._backup_date("JPM"), "2027-01-14")
        self.assertIn("/stocks/jpm/", get.call_args[0][0])
        # 추정 날짜는 쓰지 않는다(Nasdaq처럼 회사가 정한 날짜만)
        with mock.patch.object(EARN.S._S, "get", return_value=page({"earningsDate": 1, "earningsDateLabel": 2},
                                                                   "Jan 14, 2027", "Est. Earnings")):
            self.assertIsNone(EARN._backup_date("TSM"))
        # 음수 칸 번호(undefined 표시)·True를 값으로 읽지 않는다. 날짜 꼴이 다르면 못 읽은 것으로 센다
        for bad in ({"earningsDate": -1}, {"earningsDate": True}, {"earningsDate": 1}):
            with mock.patch.object(EARN.S._S, "get", return_value=page(bad, "Jan 28, 2027 (est.)", "Dec 17, 2026")):
                with self.assertRaises(ValueError):
                    EARN._backup_date("MSFT")

    def test_backup_keeps_old_event_for_estimated_or_unreadable(self):
        """예비 출처에 확정 날짜가 없는 회사(추정·못 읽음)는 지난 자료의 일정을 지우지 않는다."""
        from unittest import mock
        EARN = self.EARN
        got = {"MSFT": (None, None), "MU": ("2026-12-17", None), "AAPL": (None, "ValueError")}
        with mock.patch.object(EARN, "US", [("MSFT", "", 3, ""), ("MU", "", 3, ""), ("AAPL", "", 3, "")]), \
             mock.patch.object(EARN, "_try", side_effect=lambda fn, sym: got[sym]):
            rows, missing = EARN._backup_rows()
        self.assertEqual(rows, {"2026-12-17": [{"symbol": "MU", "source": "https://stockanalysis.com/stocks/mu/"}]})
        self.assertEqual(missing, {"MSFT", "AAPL"})

    def test_past_report_keeps_known_time(self):
        """Nasdaq은 지난 발표의 시각을 지운다. 발표 당일(한국 새벽) 아침 갱신에도 '오늘 새벽'으로 남아야 한다."""
        from datetime import date
        EARN = self.EARN
        real = EARN._nasdaq_day
        EARN._nasdaq_day = lambda d: [{"symbol": "DELL", "time": "time-not-supplied"}] if d == date(2026, 11, 24) else []
        try:
            prev = [{"date": "2026-11-25", "us_date": "2026-11-24", "time_kst": "새벽", "ticker": "DELL", "country": "US"}]
            got, _ = EARN.us_events(date(2026, 11, 25), prev, days=3)
            self.assertEqual([(e["ticker"], e["date"], e["time_kst"]) for e in got], [("DELL", "2026-11-25", "새벽")])
            got, _ = EARN.us_events(date(2026, 11, 25), [], days=3)  # 전에 받은 시각이 없으면 미국 날짜라 지난 일정
            self.assertEqual(got, [])
        finally:
            EARN._nasdaq_day = real

    def test_refresh_timing(self):
        EARN = self.EARN
        saved = EARN._tried
        try:
            EARN._tried = None
            self.assertFalse(EARN.stale(at("2026-11-22T15:59")))                  # 10:00에 받음, 6시간 안
            self.assertTrue(EARN.stale(at("2026-11-22T16:00")))
            EARN._DATA = {**EARN._DATA, "errors": ["실적(미국) 1일 못 읽음: TimeoutError"]}
            self.assertFalse(EARN.stale(at("2026-11-22T10:09")))
            self.assertTrue(EARN.stale(at("2026-11-22T10:10")))                   # 못 받은 게 있으면 10분 뒤
            EARN._tried = at("2026-11-22T16:10")
            self.assertFalse(EARN.stale(at("2026-11-22T16:19")))                  # 마지막 시도 10분 안엔 다시 안 감
            self.assertTrue(EARN.stale(at("2026-11-22T16:20")))
        finally:
            EARN._tried = saved

    def test_kr_correction_wins_and_forum_skipped(self):
        import os
        import tempfile
        from datetime import date
        from pathlib import Path
        EARN = self.EARN
        lists = {"00164779": [{"rcept_no": "20260915800005", "report_nm": "기업설명회(IR)개최(안내공시)"},
                              {"rcept_no": "20261015800006", "report_nm": "기업설명회(IR)개최(안내공시)"}],
                 "00126380": [{"rcept_no": "20261008800001", "report_nm": "기업설명회(IR)개최(안내공시)"},
                              {"rcept_no": "20261010800002", "report_nm": "[기재정정]기업설명회(IR)개최(안내공시)"},
                              {"rcept_no": "20261011800003", "report_nm": "기업설명회(IR)개최(안내공시)"},
                              {"rcept_no": "20261012800004", "report_nm": "연결재무제표기준영업(잠정)실적(공정공시)"}]}
        docs = {"20261008800001": {"date": "2026-10-29", "time": "10:00", "purpose": "2026년 3분기 경영실적 발표"},
                "20261010800002": {"date": "2026-10-30", "time": "10:00", "purpose": "2026년 3분기 경영실적 발표"},
                "20261011800003": None,  # 포럼
                "20260915800005": {"date": "2026-09-20", "time": "", "purpose": "경영실적 발표"},  # 지난 설명회
                "20261015800006": {"date": "2026-11-01", "time": "09:00", "purpose": "경영실적 발표"}}

        class R:
            def __init__(self, d): self.d = d
            def json(self): return self.d
        saved = (EARN._dart, EARN._ir_doc, EARN.IR_PATH, os.environ.get("DART_KEY"))
        tmp = tempfile.TemporaryDirectory()
        EARN.IR_PATH = Path(tmp.name) / "ir.json"
        EARN._dart = lambda path, **kw: R({"status": "000", "list": lists.get(kw["corp_code"], [])} if kw["corp_code"] in lists else {"status": "013"})
        EARN._ir_doc = lambda rno: docs[rno]
        os.environ["DART_KEY"] = "test"
        try:
            got, errs = EARN.kr_events(date(2026, 10, 20), [])
        finally:
            EARN._dart, EARN._ir_doc, EARN.IR_PATH = saved[:3]
            if saved[3] is None:
                os.environ.pop("DART_KEY", None)
            else:
                os.environ["DART_KEY"] = saved[3]
            tmp.cleanup()
        self.assertEqual(errs, [])
        self.assertEqual([(e["name"], e["date"], e["source"][-14:]) for e in got],
                         [("삼성전자", "2026-10-30", "20261010800002"), ("SK하이닉스", "2026-11-01", "20261015800006")])

    def test_schedule_merges_with_kind(self):
        from datetime import date
        from terminal import build
        macro = [{"date": "2026-11-26", "time_kst": "오전", "title": "금통위 금리 결정", "stars": 3, "d_day": 4}]
        got = build.schedule(date(2026, 11, 22), macro)
        self.assertEqual([(e["title"], e["kind"]) for e in got][:3],
                         [("델 실적", "earnings"), ("금통위 금리 결정", "macro"), ("삼성전자 실적", "earnings")])  # 오전 < 10:00

    def test_week_events_add_big_earnings(self):
        import terminal.sources as S
        real = S.checkpoints
        S.checkpoints = lambda today, days=30, limit=4: [{"date": "2026-11-26", "time_kst": "오전", "title": "금통위 금리 결정",
                                                          "why": "", "source": "", "stars": 3, "d_day": 5}]
        try:
            ev = B.week_events(at("2026-11-21T10:00"))
        finally:
            S.checkpoints = real
        titles = [e["title"] for e in ev["events"]]
        self.assertEqual(titles, ["금통위 금리 결정", "삼성전자 실적", "애플 실적", "마이크론 실적"])  # 델(별 2개)은 빠짐
        self.assertEqual(B._events_line(ev), "다음 주: 11/26(목) 금통위 금리 결정, 11/26(목) 삼성전자 실적.")

    def test_briefing_facts_name_near_earnings(self):
        m = market()
        self.assertEqual([e["title"] for e in B.earnings_near("MORNING", at("2026-11-25T06:30"))], ["델 실적"])
        # 퇴근: 오늘 남은 것 + 내일 국내 + 오늘 밤 미국 장 마감 뒤(내일 새벽)
        self.assertEqual([e["title"] for e in B.earnings_near("EVENING", at("2026-11-25T15:50"))], ["델 실적", "삼성전자 실적"])
        self.assertEqual([e["title"] for e in B.earnings_near("EVENING", at("2026-11-26T15:50"))], ["삼성전자 실적", "애플 실적", "마이크론 실적"])
        facts = B._facts("EVENING", m, B.temperature(m), [], now=at("2026-11-26T15:50"))
        self.assertIn("- 내일 새벽 마이크론 실적(미국): 메모리", facts)
        self.assertIn("결과 숫자는 뉴스 헤드라인에 있을 때만", facts)
        self.assertNotIn("[실적 발표 일정]", B._facts("EVENING", m, B.temperature(m), [], now=at("2026-11-23T15:50")))


class ServerTickTest(unittest.TestCase):
    """지수를 못 받아도 뉴스·생활 등은 계속 갱신하고, 낡은 시세로 브리핑은 쓰지 않는다."""

    def test_previous_temperature_is_saved_at_publication_not_quote_refresh(self):
        from contextlib import ExitStack
        from unittest.mock import patch
        import server
        prev_at = "2026-11-19T12:00+09:00"
        previous = {"at": prev_at, "temperature": {"score": 0}, "slot": "2026-11-19 12:00", "mode": "LIVE"}
        now = at("2026-11-19T15:50")
        quotes = dict(market(), fetched_at=now.isoformat(), errors=[])
        with ExitStack() as stack:
            def stub(obj, name, **kw):
                return stack.enter_context(patch.object(obj, name, **kw))
            stack.enter_context(patch.dict(server.state, brief=previous, fired=set(), market=None, etf_rows=[],
                                          news_mode="EVENING", news_at=now.isoformat(), items=[],
                                          world={"by": "rules", "at": now.isoformat(), "articles": [], "errors": []}))
            get_quotes = stub(server.S, "collect_market", return_value={**quotes, "indices": []})
            stub(server.S, "now_kst", return_value=now)
            stub(server.L, "collect", return_value={})
            stub(server.E, "fetch_list", return_value=[])
            stub(server.EARN, "refresh_soon")
            stub(server.F, "refresh_soon")
            stub(server.FL, "refresh_soon")
            stub(server.X, "refresh_soon")
            stub(server.R, "refresh_soon")
            stub(server.K, "refresh_soon")
            stub(server.G, "refresh_soon")
            stub(server.PS, "refresh_soon")
            stub(server.TH, "view", return_value=[])
            stub(server.F, "overnight", return_value=None)
            stub(server.B, "ai_briefing", return_value=None)
            save = stub(server, "_save")
            server.tick(now)  # 재시작 직후 빈 시세가 어제 저장된 브리핑을 덮지 않는다
            self.assertIs(server.state["brief"], previous)
            get_quotes.return_value = quotes
            server.tick(now)
            published = server.state["brief"]
            self.assertEqual(published["previous"], {"at": prev_at, "score": 0})
            save.assert_any_call(server.STORE, published)
            get_quotes.return_value = dict(market(vix=35), fetched_at=now.isoformat(), errors=[])
            server.tick(at("2026-11-19T15:51"))
            self.assertIs(server.state["brief"], published)
            self.assertEqual(server.state["payload"]["briefing"]["previous"], published["previous"])

    def test_no_indices_keeps_other_parts_running(self):
        import server
        calls = []
        patches = {
            (server.S, "collect_market"): lambda: {"indices": [], "macro": [], "flows": [], "errors": ["지수: 503"],
                                                   "fx_rates": [{"key": "hkdkrw", "value": 170.34, "as_of": "2026-11-19T10:05:00+09:00"}]},
            (server.L, "collect"): lambda today: calls.append("life") or {"fx": []},
            (server.E, "fetch_list"): lambda: calls.append("etf") or [{"code": "1"}],
            (server.E, "detail"): lambda rows, today: {"sectors": [], "errors": []},
            (server.S, "news"): lambda mode: calls.append("news") or [],
            (server.W, "world_top"): lambda now, prev=None: calls.append("world") or {"articles": [], "by": "rule", "errors": [], "at": now.isoformat()},
            (server.B, "make_briefing"): lambda *a: calls.append("brief") or {},
            (server, "_save"): lambda *a: None,
            (server.EARN, "refresh_soon"): lambda now: None,  # 시험에선 바깥에 묻지 않는다
            (server.F, "refresh_soon"): lambda now: None,
            (server.FL, "refresh_soon"): lambda now: None,
            (server.X, "refresh_soon"): lambda now: None,
            (server.R, "refresh_soon"): lambda now: None,
            (server.K, "refresh_soon"): lambda now: None,
            (server.G, "refresh_soon"): lambda now: None,
            (server.PS, "refresh_soon"): lambda now: None,
            (server.TH, "view"): lambda sectors=None: [],
            (server.F, "overnight"): lambda: None,
        }
        saved = {k: getattr(*k) for k in patches}
        old_state = dict(server.state)
        try:
            for (mod, name), fn in patches.items():
                setattr(mod, name, fn)
            prev = {"indices": [{"key": "KOSPI", "change_pct": -3.0}], "macro": [], "flows": [], "errors": [],
                    "fx_rates": [{"key": "hkdkrw", "value": 169.0}, {"key": "cnykrw", "value": 199.0}],
                    "fetched_at": "2026-11-19T10:00:00+09:00"}
            server.state.update(market=prev, brief=None, news_at=None, world=None, fired=set())
            server.tick(datetime(2026, 11, 19, 10, 5, tzinfo=KST))
            self.assertEqual(sorted(calls), ["etf", "life", "news", "world"])      # 브리핑은 안 씀
            self.assertEqual(server.state["market"]["indices"], prev["indices"])    # 시세는 직전 값
            self.assertEqual(server.state["market"]["errors"], ["지수: 503"])      # 오류는 지금 것
            rates = server.build.fx_rates(server.state["market"])                   # 홍콩달러·위안은 이번에 받은 것만(위안은 못 받아 null)
            self.assertEqual((rates["hkdkrw"]["value"], rates["cnykrw"]), (170.34, None))
            self.assertEqual(server.state["fired"], set())                          # 낡은 시세로 급변 표시 안 함
        finally:
            for (mod, name), fn in saved.items():
                setattr(mod, name, fn)
            server.state.clear()
            server.state.update(old_state)

    def test_world_ai_failure_retries_before_news_interval(self):
        import server
        from contextlib import ExitStack
        from datetime import timedelta
        from unittest import mock
        start = datetime(2026, 11, 19, 10, 0, tzinfo=KST)
        later = start + timedelta(seconds=server.WORLD_RETRY)
        calls = []
        old_state = dict(server.state)
        try:
            with ExitStack() as stack:
                for mod, name, fn in (
                    (server.S, "collect_market", lambda: {"indices": [], "macro": [], "flows": [], "errors": []}),
                    (server.L, "collect", lambda today: {}),
                    (server.E, "fetch_list", lambda: []),
                    (server.S, "news", lambda mode: []),
                    (server.W, "world_top", lambda now, prev=None: calls.append(now) or
                     {"articles": [{"link": "x"}], "by": "ai", "errors": [], "at": now.isoformat()}),
                    (server.EARN, "refresh_soon", lambda now: None),
                    (server.F, "refresh_soon", lambda now: None),
                    (server.FL, "refresh_soon", lambda now: None),
                    (server.X, "refresh_soon", lambda now: None),
                    (server.R, "refresh_soon", lambda now: None),
                    (server.K, "refresh_soon", lambda now: None),
                    (server.G, "refresh_soon", lambda now: None),
                    (server.PS, "refresh_soon", lambda now: None),
                    (server.TH, "view", lambda sectors=None: []),
                    (server.F, "overnight", lambda: None),
                    (server, "_save", lambda *a: None),
                ):
                    stack.enter_context(mock.patch.object(mod, name, fn))
                market = {"indices": [{"key": "KOSPI", "change_pct": 0.1}], "macro": [], "flows": [], "errors": []}
                for ai_error, errors, expected in ((None, [], 0), ("ServerError", [], 1),
                                                   (None, ["Reuters: ConnectionError"], 1)):
                    world = {"at": start.isoformat(), "articles": [{"link": "x"}], "by": "ai", "errors": errors}
                    if ai_error:
                        world["ai_error"] = ai_error
                    calls.clear()
                    server.state.update(market=market, brief=None, news_at=later.isoformat(), news_mode=None,
                                        world=world, fired=set(), etf_rows=[])
                    server.tick(later)
                    self.assertEqual(len(calls), expected)
        finally:
            server.state.clear()
            server.state.update(old_state)

    def test_market_news_failure_retries_in_ten_minutes_then_normal_cycle(self):
        import server
        from contextlib import ExitStack
        from datetime import timedelta
        from unittest import mock
        start = datetime(2026, 11, 19, 10, 0, tzinfo=KST)
        calls, fail = [], [True]

        def news(mode):
            calls.append(mode)
            if fail[0]:
                raise ConnectionError("Google News paused after 429")
            return [{"title": "t"}]
        old_state = dict(server.state)
        try:
            with ExitStack() as stack:
                for mod, name, fn in (
                    (server.S, "collect_market", lambda: {"indices": [], "macro": [], "flows": [], "errors": []}),
                    (server.L, "collect", lambda today: {}),
                    (server.E, "fetch_list", lambda: []),
                    (server.S, "news", news),
                    (server.W, "world_top", lambda now, prev=None: {"articles": [], "by": "rules", "errors": [],
                                                                     "at": now.isoformat()}),
                    (server.EARN, "refresh_soon", lambda now: None),
                    (server.F, "refresh_soon", lambda now: None),
                    (server.FL, "refresh_soon", lambda now: None),
                    (server.X, "refresh_soon", lambda now: None),
                    (server.R, "refresh_soon", lambda now: None),
                    (server.K, "refresh_soon", lambda now: None),
                    (server.G, "refresh_soon", lambda now: None),
                    (server.PS, "refresh_soon", lambda now: None),
                    (server.TH, "view", lambda sectors=None: []),
                    (server.F, "overnight", lambda: None),
                    (server, "_save", lambda *a: None),
                ):
                    stack.enter_context(mock.patch.object(mod, name, fn))
                market = {"indices": [{"key": "KOSPI", "change_pct": 0.1}], "macro": [], "flows": [], "errors": []}
                server.state.update(market=market, brief=None, news_at=None, news_mode=None, news_failed_at=None,
                                    world={"at": start.isoformat(), "articles": [], "by": "rules", "errors": []},
                                    fired=set(), etf_rows=[])
                with self.assertLogs("terminal.server", level="WARNING"):
                    server.tick(start)
                server.tick(start + timedelta(minutes=9))
                self.assertEqual(len(calls), 1)                                # 1분마다 두드리지 않는다
                fail[0] = False
                recovered = start + timedelta(minutes=10)
                server.tick(recovered)
                self.assertEqual((len(calls), server.state["news_at"]), (2, recovered.isoformat()))
                server.tick(recovered + timedelta(minutes=29))
                self.assertEqual(len(calls), 2)                                # 성공하면 원래 30분 주기
        finally:
            server.state.clear()
            server.state.update(old_state)

    def test_collectors_with_errors_retry_in_ten_minutes(self):
        from datetime import timedelta
        from unittest.mock import patch
        from terminal import exports as X, filings as FL, groups as G, retail as R
        now = at("2026-12-15T02:00")
        for mod, extra in ((X, {"releases": []}), (FL, {}), (G, {}), (R, {"settlement": {}})):
            with self.subTest(mod.__name__):
                data = {"at": now.isoformat(), "errors": ["down"], **extra}
                with patch.object(mod, "_DATA", data), patch.object(mod, "_tried", now):
                    self.assertFalse(mod.stale(now + timedelta(minutes=10) - timedelta(seconds=1)))
                    self.assertTrue(mod.stale(now + timedelta(minutes=10)))
                    data["errors"] = []
                    self.assertFalse(mod.stale(now + timedelta(minutes=10)))  # 성공하면 원래 주기

    def test_calendars_retry_failures_in_ten_minutes(self):
        from datetime import timedelta
        from unittest.mock import patch
        from terminal import earnings_releases as ER, fomc_calendar as FC
        now = at("2026-12-15T02:00")
        for mod, flag, value, normal in ((ER, "_DATA", {"at": None, "items": [], "errors": ["down"]}, timedelta(minutes=20)),
                                         (FC, "_failed", True, timedelta(hours=24))):
            with self.subTest(mod.__name__), patch.object(mod, flag, value), patch.object(mod, "_tried", now), \
                    patch.object(mod, "_running", False), patch.object(mod.threading, "Thread") as thread, \
                    patch.object(mod, "_load", lambda: None, create=True):
                mod.refresh_soon(now + timedelta(minutes=9))
                self.assertEqual(thread.call_count, 0)
                mod.refresh_soon(now + timedelta(minutes=10))
                self.assertEqual(thread.call_count, 1)
            ok = {"at": None, "items": [], "errors": []} if flag == "_DATA" else False
            with patch.object(mod, flag, ok), patch.object(mod, "_tried", now), patch.object(mod, "_running", False), \
                    patch.object(mod.threading, "Thread") as thread, patch.object(mod, "_load", lambda: None, create=True):
                mod.refresh_soon(now + normal - timedelta(seconds=1))
                self.assertEqual(thread.call_count, 0)                         # 성공하면 원래 주기

class OilBackupTest(unittest.TestCase):
    """네이버가 WTI 일별 가격을 로그인 뒤로 숨겼다(401). 야후 → FRED 순으로 받고, 화면 오류는 내지 않는다."""

    def setUp(self):
        from terminal import sources as S
        self.S = S
        S._NAVER_BLOCKED.clear()
        S._BACKUP_COOL.clear()
        self.detail = {"result": {"closePrice": "81.17", "fluctuations": "-", "fluctuationsRatio": "-",
                                  "localTradedAt": "2026-12-17T16:05:00-06:00", "marketStatus": "CLOSE",
                                  "endUrl": "https://m.stock.naver.com/marketindex/energy/CLcv1"}}

    def tearDown(self):
        self.S._NAVER_BLOCKED.clear()
        self.S._BACKUP_COOL.clear()

    def _blocked(self, *a, **k):
        import requests
        resp = requests.Response()
        resp.status_code = 401
        raise requests.HTTPError("401", response=resp)

    def test_yahoo_fills_price_change_and_line(self):
        from unittest import mock
        S = self.S
        y = {"value": 80.64, "prev": 78.34, "day": "2026-12-17", "as_of": "2026-12-17T16:59:58-05:00",
             "history": [{"localTradedAt": "2026-12-17", "closePrice": 80.64},
                         {"localTradedAt": "2026-12-16", "closePrice": 78.34}]}
        with mock.patch.object(S, "_json", return_value=self.detail), \
             mock.patch.object(S, "_history", side_effect=self._blocked) as hist, \
             mock.patch.object(S, "_yahoo_daily", return_value=y):
            q = S.market_index("energy", "CLcv1", "wti", "유가(WTI)", "달러")
            S.market_index("energy", "CLcv1", "wti", "유가(WTI)", "달러")
        self.assertEqual((q["value"], q["change"], q["change_pct"]), (80.64, 2.3, 2.94))
        self.assertEqual(q["spark"], [78.34, 80.64])
        self.assertEqual(q["url"], "https://m.stock.naver.com/marketindex/energy/CLcv1")
        self.assertEqual(hist.call_count, 1)  # 막힌 걸 알면 6시간은 네이버를 다시 두드리지 않는다

    def test_fred_line_when_yahoo_also_fails(self):
        from unittest import mock
        S = self.S
        fred = [{"localTradedAt": "2026-12-15", "closePrice": "77.73"}, {"localTradedAt": "2026-12-14", "closePrice": "79.19"}]
        with mock.patch.object(S, "_json", return_value=self.detail), \
             mock.patch.object(S, "_history", side_effect=self._blocked), \
             mock.patch.object(S, "_yahoo_daily", side_effect=RuntimeError("429")), \
             mock.patch.object(S, "_fred_daily", return_value=fred):
            q = S.market_index("energy", "CLcv1", "wti", "유가(WTI)", "달러")
        self.assertEqual((q["value"], q["change"]), (81.17, None))  # 네이버는 등락을 '-'로 가린다 → 비워 둔다
        self.assertEqual(q["spark"], [79.19, 77.73, 81.17])

    def test_failed_backup_rests_instead_of_retrying_every_minute(self):
        from unittest import mock
        S = self.S
        S._BACKUP_COOL.clear()
        fred = [{"localTradedAt": "2026-12-15", "closePrice": "77.73"}]
        try:
            with mock.patch.object(S, "_json", return_value=self.detail), \
                 mock.patch.object(S, "_history", side_effect=self._blocked), \
                 mock.patch.object(S, "_yahoo_daily", side_effect=RuntimeError("timeout")) as yahoo, \
                 mock.patch.object(S, "_fred_daily", return_value=fred):
                for _ in range(3):
                    q = S.market_index("energy", "CLcv1", "wti", "유가(WTI)", "달러")
            self.assertEqual(yahoo.call_count, 1)  # 실패한 뒤 15분은 야후를 다시 부르지 않는다
            self.assertEqual(q["value"], 81.17)
        finally:
            S._BACKUP_COOL.clear()

    def test_other_products_still_raise(self):
        from unittest import mock
        S = self.S
        S._PATH_DOWN.clear(); self.addCleanup(S._PATH_DOWN.clear); self.addCleanup(S.VIA.clear)
        # 네이버 이력이 막히고 예비 경로(야후·FRED)도 막히면 네이버 오류가 그대로 오른다
        with mock.patch.object(S, "_json", return_value=self.detail), \
             mock.patch.object(S, "_history", side_effect=self._blocked), \
             mock.patch.object(S, "_yahoo_daily", side_effect=RuntimeError("yahoo down")), \
             mock.patch.object(S, "_fred_daily", side_effect=RuntimeError("fred down")):
            with self.assertRaises(Exception) as caught:
                S.market_index("exchange", "FX_USDKRW", "usdkrw", "환율", "원")
        self.assertNotIn("down", str(caught.exception))


if __name__ == "__main__":
    unittest.main()


class EnglishTest(unittest.TestCase):
    """영어 화면용 글(…_en)·이름(name_en)에 한글이 섞이지 않는지."""

    def assertNoHangul(self, texts):
        for s in texts:
            self.assertIsNone(B.HANGUL.search(s or ""), s)

    def test_rule_lines_en_follow_each_mode(self):
        from terminal import names as NM
        m = market(kospi=1.2, kosdaq=-0.4, foreign=7303.0)
        m["indices"] += [
            {"key": ".INX", "name": "S&P 500", "value": 7000.0, "change_pct": 0.65, "status": "CLOSE", "as_of": "2026-11-27T16:00:00-05:00"},
            {"key": ".IXIC", "name": "나스닥", "value": 24000.0, "change_pct": 1.45, "status": "CLOSE", "as_of": "2026-11-27T16:00:00-05:00"},
        ]
        m["macro"] = [{"key": "usdkrw", "name": "환율", "value": 1324.4, "change_pct": -0.2},
                      {"key": "us10y", "name": "미 국채 10년", "value": 4.984, "change": 0.058}]
        m["leaders"] = {"KR": [{"name": "삼성생명", "change_pct": 4.8}, {"name": "현대모비스", "change_pct": -4.1}],
                        "US": [{"name": "앤트로픽", "name_en": "Anthropic", "change_pct": 15.9}, {"name": "월마트", "name_en": "Walmart", "change_pct": -2.3}]}
        self.assertEqual(NM.en("삼성생명"), "Samsung Life Insurance")
        live = B.rule_lines_en("LIVE", m, [])
        self.assertEqual(live[0], "KOSPI +1.20%, KOSDAQ -0.40%: higher at the close.")
        # 순매수·순매도 1위만(기관 2,000억 순매수는 외국인 7,303억보다 작아 빠진다)
        self.assertEqual(live[1], "Foreign investors net bought ₩730.3bn; retail investors net sold ₩100.0bn.")
        self.assertIn("Samsung Life Insurance +4.80%", live[2])
        morning = B.rule_lines_en("MORNING", m, [{"headline": "코스피", "headline_en": "KOSPI rallies"}])
        self.assertEqual(morning[1], "1 of 2 US large caps rose; Anthropic +15.90%, Walmart -2.30%.")
        self.assertEqual(morning[2], "Top story: KOSPI rallies")
        quiet = B.rule_lines_en("MORNING", m, [], quiet="weekend")
        self.assertEqual(quiet[0], "US markets were closed for the weekend. Nasdaq +1.45% on Nov 27 (Fri).")
        for mode in ("MORNING", "LIVE", "EVENING", "WEEKEND"):
            self.assertNoHangul(B.rule_lines_en(mode, m, [{"headline": "한글 제목"}]))  # 영어 제목이 없으면 그 줄은 뺀다

    def test_briefing_carries_english_and_reason(self):
        from unittest import mock
        with mock.patch.object(B, "ai_briefing", return_value=None):
            b = B.make_briefing("LIVE", market(), [], at("2026-11-18 10:00"), "정기")
        self.assertEqual(b["reason_en"], "Scheduled")
        self.assertEqual(len(b["lines_en"]), len(b["lines"]))
        self.assertNoHangul(b["lines_en"])
        marks = B.surge_marks(market(kospi=-1.6, foreign=-5200), "2026-11-18", "en")
        self.assertEqual(sorted(marks.values()), ["Foreign investors net sold ₩520.0bn", "KOSPI -1.60%"])

    def test_ai_clusters_drop_english_with_hangul(self):
        c = B.NewsCluster(headline="코스피 상승", summary="요약", related_tags=["#코스피"], article_ids=[1],
                          headline_en="KOSPI rises", summary_en="요약 그대로", related_tags_en=["#KOSPI", "#코스피"])
        b = B.CommuterBriefing(three_line_summary=["a", "b", "c"], three_line_summary_en=["a", "b", "c"], macro_comments=[], top_news=[c])
        out = B._ai_clusters(b, [{"id": 1, "title": "t", "source": "s"}])[0]
        self.assertEqual((out["headline_en"], out["summary_en"], out["tags_en"]), ("KOSPI rises", None, ["#KOSPI"]))

    def test_us_names_drop_legal_suffixes(self):
        from terminal import names as NM
        cases = {("Apple Inc.", "AAPL"): "Apple", ("Micron Technology  Inc.", "MU"): "Micron Technology",
                 ("Eli Lilly and Company", "LLY"): "Eli Lilly", ("JPMorgan Chase & Co.", "JPM"): "JPMorgan Chase",
                 ("Taiwan Semiconductor Manufacturing Company Limited ADR", "TSM"): "TSMC",
                 ("The Home Depot  Inc.", "HD"): "Home Depot", ("Johnson & Johnson", "JNJ"): "Johnson & Johnson",
                 ("Alphabet Inc. Class A", "GOOGL.O"): "Alphabet", ("Anthropic  PBC", "ANT"): "Anthropic"}
        for (eng, sym), want in cases.items():
            self.assertEqual(NM.us_name(eng, sym.split(".")[0]), want)
        self.assertEqual(NM.en("SK"), "SK Inc.")      # 한글 없는 이름도 SEED가 먼저
        self.assertEqual(NM.en("KODEX 200"), "KODEX 200")
        self.assertIsNone(NM.en("처음 보는 회사"))

    def test_earnings_english_for_every_company(self):
        from terminal import earnings as EARN
        self.assertEqual(set(EARN.EN), {t for t, *_ in EARN.US} | {c for c, *_ in EARN.KR})
        self.assertEqual(EARN.english({"ticker": "MRVL"})["title_en"], "Marvell earnings")
        self.assertEqual(EARN.english({"name": "삼성전자", "country": "KR"})["name_en"], "Samsung Electronics")
        self.assertNoHangul(v for pair in EARN.EN.values() for v in pair)

    def test_calendar_events_have_english(self):
        import json
        from pathlib import Path
        cal = json.loads((Path(__file__).resolve().parents[1] / "data" / "calendar.json").read_text(encoding="utf-8"))
        for e in cal["events"]:
            self.assertTrue(e.get("title_en") and e.get("why_en"), e["title"])
            self.assertNoHangul([e["title_en"], e["why_en"]])


class OldBriefingEnglishTest(unittest.TestCase):
    def test_saved_briefing_without_english_gets_rule_lines(self):
        from terminal import build
        b = {"mode": "LIVE", "at": "2026-11-18T10:00+09:00", "by": "ai", "lines": ["한", "글", "줄"], "clusters": [],
             "macro_comments": {}, "temperature": {"score": 50, "components": []}, "label": "중립"}
        m = {**market(), "fetched_at": "2026-11-18T10:00:00+09:00"}
        out = build.assemble(m, [], b, at("2026-11-18 10:00"), None)
        self.assertTrue(out["briefing"]["lines_en"])
        self.assertIsNone(B.HANGUL.search(" ".join(out["briefing"]["lines_en"])))
        self.assertNotIn("lines_en", b)  # 저장본은 건드리지 않는다

    def test_world_time_on_screen_is_when_the_list_was_made(self):
        from terminal import build
        b = {"mode": "LIVE", "at": "2026-11-18T10:00+09:00", "by": "rules", "lines": ["한", "글", "줄"], "clusters": [],
             "macro_comments": {}, "temperature": {"score": 50, "components": []}, "label": "중립"}
        m = {**market(), "fetched_at": "2026-11-18T10:00:00+09:00"}
        world = {"at": "2026-11-18T10:00:00+09:00", "by": "ai", "articles": [], "errors": []}
        shown = lambda w: build.assemble(m, [], b, at("2026-11-18 10:00"), None, w)["updated"]["world"]
        self.assertEqual(shown(world), "2026-11-18T10:00:00+09:00")
        self.assertEqual(shown({**world, "listed_at": "2026-11-18T09:20:00+09:00"}), "2026-11-18T09:20:00+09:00")


class ForeignViewTest(unittest.TestCase):
    """외국인 눈으로: 달러 기준 등락 · 종목별 외국인 수급 · 공시 고르기."""

    def test_usd_view_today_and_window(self):
        from terminal import foreign as F
        days = [f"2026-11-{d:02d}" for d in range(1, 13)]
        m = {"indices": [{"key": "KOSPI", "name": "코스피", "change_pct": 1.21, "spark": [100.0] * 11 + [110.0], "days": days}],
             "macro": [{"key": "usdkrw", "value": 1326.0, "change_pct": -0.08, "spark": [1300.0] * 11 + [1313.0], "days": days}]}
        v = F.usd_view(m)
        r = v["rows"][0]
        self.assertEqual(r["usd"], round((1.0121 / 0.9992 - 1) * 100, 2))  # 원화가 강해지면 달러로 본 수익이 크다
        self.assertEqual(r["fx_effect"], round(r["usd"] - 1.21, 2))
        self.assertEqual(r["month"]["from"], "2026-11-01")
        self.assertEqual((r["month"]["krw"], r["month"]["fx"]), (10.0, 1.0))
        self.assertEqual(r["month"]["usd"], round((1.10 / 1.01 - 1) * 100, 2))
        self.assertIsNone(F.usd_view({"indices": [], "macro": []}))

    def test_stock_row_net_buy_and_ownership_cap(self):
        from terminal import foreign as F
        trend = [{"bizdate": "20261130", "foreignerPureBuyQuant": "+1,000,000", "foreignerHoldRatio": "35.00%", "closePrice": "100,000"}] \
            + [{"foreignerPureBuyQuant": "-100,000", "foreignerHoldRatio": "34.50%", "closePrice": "90,000"}] * 20
        leader = {"code": "017670", "name": "SK텔레콤"}
        r = F.stock_row(leader, trend, {"foreign_rate": 71.42, "pbr": 1.2})
        self.assertEqual((r["net"], r["date"]), (1000.0, "20261130"))   # 100만 주 × 10만 원 = 1,000억
        self.assertEqual(r["net5"], 1000.0 - 4 * 90.0)
        self.assertEqual(r["hold_chg20"], 0.5)
        self.assertEqual(r["limit_rate"], 71.42)                          # 보유 35% < 소진율 71% → 한도 있는 종목
        self.assertIsNone(F.stock_row(leader, trend, {"foreign_rate": 35.0})["limit_rate"])  # 소진율 = 보유 비율 → 한도 없음
        self.assertIsNone(F.stock_row(leader, []))

    def test_foreign_flows_move_to_a_new_day_only_when_most_stocks_have_it(self):
        """네이버가 종목마다 새 날짜로 바꾸는 도중에 받아도, 먼저 바뀐 몇 종목끼리 순위를 매기지 않고 모두 같은 날의 값을 쓴다."""
        from unittest import mock
        from terminal import foreign as F
        days = [f"202612{d:02d}" for d in range(30, 7, -1)]  # 새 날짜부터 23일
        leaders = [{"code": f"{i:06d}", "name": f"종목{i}"} for i in range(20)]

        def flows(ahead, halted=0):
            """앞의 ahead개만 12월 30일 자료가 나왔다. 뒤의 halted개는 12월 10일부터 거래가 멈췄다."""
            def trend(code):
                i = int(code)
                mine = days if i < ahead else days[20:] if i >= len(leaders) - halted else days[1:]
                return [{"bizdate": d, "foreignerPureBuyQuant": f"+{int(d[-2:]) * 1000:,}", "foreignerHoldRatio": f"{int(d[-2:])}.00%", "closePrice": "100,000"}
                        for d in mine[:22]]
            empty = {"at": None, "date": None, "rows": [], "info_at": None, "info": {}, "errors": []}
            with mock.patch.object(F.S, "kr_leaders", return_value=leaders), mock.patch.object(F, "_trend", side_effect=trend), \
                    mock.patch.object(F, "stock_info", return_value={}), mock.patch.object(F, "_DATA", empty), mock.patch.object(F.N, "want"):
                return F.refresh(at("2026-12-30 20:20"))

        early = flows(ahead=3)
        self.assertEqual((early["date"], {r["date"] for r in early["rows"]}), ("20261229", {"20261229"}))
        self.assertEqual({(r["net"], r["net5"], r["hold"], r["hold_chg20"]) for r in early["rows"]}, {(29.0, 135.0, 29.0, 20.0)})  # 먼저 바뀐 종목도 29일 값
        most = flows(ahead=18)
        self.assertEqual((most["date"], [r["date"] for r in most["rows"]].count("20261230")), ("20261230", 18))
        # 거래가 멈춘 종목은 기다리지 않는다
        halted = flows(ahead=18, halted=2)
        self.assertEqual((halted["date"], halted["rows"][-1]["date"]), ("20261230", "20261210"))

    def test_filings_pick_big_disclosures_of_top_companies(self):
        from terminal import filings as FL
        rows = [
            {"stock_code": "005380", "corp_name": "현대자동차", "report_nm": "영업(잠정)실적(공정공시)", "rcept_no": "20261201800598", "rcept_dt": "20261201"},
            {"stock_code": "005490", "corp_name": "POSCO홀딩스", "report_nm": "주요사항보고서(자기주식취득결정)", "rcept_no": "20261201000100", "rcept_dt": "20261201"},
            {"stock_code": "005490", "corp_name": "POSCO홀딩스", "report_nm": "자기주식취득결과보고서", "rcept_no": "20261201000101", "rcept_dt": "20261201"},
            {"stock_code": "010140", "corp_name": "삼성중공업", "report_nm": "단일판매ㆍ공급계약체결", "rcept_no": "20261201000200", "rcept_dt": "20261201"},
            {"stock_code": "010140", "corp_name": "삼성중공업", "report_nm": "[기재정정]단일판매ㆍ공급계약체결", "rcept_no": "20261201000300", "rcept_dt": "20261201"},
            {"stock_code": "999999", "corp_name": "작은회사", "report_nm": "주식소각결정", "rcept_no": "20261201000400", "rcept_dt": "20261201"},
            {"stock_code": "005930", "corp_name": "삼성전자", "report_nm": "임원ㆍ주요주주특정증권등소유상황보고서", "rcept_no": "20261201000500", "rcept_dt": "20261201"},
        ]
        codes = {"005380": "현대차", "005490": "POSCO홀딩스", "010140": "삼성중공업", "005930": "삼성전자"}
        got = FL.pick(rows, codes)
        # 접수 번호 순(새것부터). 시각이 없어 같은 날 안에선 거래소 공시(…80…)가 먼저 온다. 회사 이름은 화면 이름(현대차)
        self.assertEqual([(x["corp"], x["kind"]) for x in got],
                         [("현대차", "earnings"), ("삼성중공업", "contract"), ("POSCO홀딩스", "buyback"), ("POSCO홀딩스", "buyback")])
        self.assertEqual(got[1]["rcept_no"], "20261201000300")  # 같은 날 같은 공시의 정정본만
        self.assertTrue(got[1]["corrected"])
        # 자사주는 결정과 결과를 다른 이름표로: 결정 공시만으로 매입이 끝났다고 읽히지 않게
        self.assertEqual([(x["kind_ko"], x["kind_en"]) for x in got[2:]],
                         [("자사주 취득 결과", "Buyback completed (result report)"), ("자사주 취득 결정", "Buyback decision")])
        self.assertEqual(FL.kind_of("주식소각결정")[1:], ("자사주 소각 결정", "Share cancellation decision"))
        self.assertEqual(FL.kind_of("기업가치제고계획(자율공시)")[0], "valueup")
        self.assertIsNone(FL.kind_of("자기주식처분결과보고서"))


class ResearchRefreshTest(unittest.TestCase):
    def test_listed_companies_reads_both_markets_and_rejects_incomplete_pages(self):
        import json
        from datetime import date
        from unittest.mock import patch
        from terminal import research_sources as feeds

        def stock(code, name, exchange, cap, kind="stock"):
            return {"itemCode": code, "stockName": name, "stockExchangeType": {"code": exchange},
                    "stockEndType": kind, "marketValue": cap, "localTradedAt": "2026-12-10T16:00:00+09:00"}

        def page(number, total, stocks):
            return json.dumps({"page": number, "pageSize": 100, "totalCount": total, "stocks": stocks}).encode()

        first = page(1, 101, [stock("005930", "삼성전자", "KS", "10,000")] +
                     [stock(f"{i:06}", "ETF", "KS", 100, "etf") for i in range(99)])
        second = page(2, 101, [stock("005935", "삼성전자우", "KS", 500)])
        kosdaq = page(1, 1, [stock("196170", "알테오젠", "KQ", 1000)])
        with patch.object(feeds, "get", side_effect=[first, second, kosdaq]) as get:
            data = feeds.listed_companies(None, date(2026, 12, 11))
        self.assertEqual([call.args[2]["page"] for call in get.call_args_list], [1, 2, 1])
        self.assertEqual(data["through"], "2026-12-10")
        self.assertEqual([(r["code"], r["market"], r["cap"]) for r in data["rows"]],
                         [("005930", "KOSPI", 10000), ("196170", "KOSDAQ", 1000), ("005935", "KOSPI", 500)])
        with patch.object(feeds, "get", side_effect=[first, page(2, 101, [])]):
            with self.assertRaisesRegex(feeds.SourceError, "Incomplete listing page"):
                feeds.listed_companies(None, date(2026, 12, 11))

    def test_stock_metrics_pages_until_end_and_rejects_short_listings(self):
        import json
        from unittest.mock import patch
        from terminal import research_sources as feeds

        def page(items, total=3, more=False):
            return json.dumps({"totalCount": str(total), "hasNext": more, "items": items}).encode()
        item = lambda code, pbr: {"itemCode": code, "per": "5.64", "pbr": pbr, "roe": "N/A", "dividendRate": None, "foreignHoldRatio": "45.98"}
        with patch.object(feeds, "get", side_effect=[page([item("005930", "1.93"), item("000660", None)], more=True),
                                                     page([item("196170", "9.1")])]) as get:
            data = feeds.stock_metrics(None)
        self.assertEqual([c.args[2]["index"] for c in get.call_args_list], [0, 1])
        self.assertEqual(data["005930"], {"per": 5.64, "pbr": 1.93, "roe": None, "div": None, "hold": 45.98})
        self.assertIsNone(data["000660"]["pbr"])
        with patch.object(feeds, "get", return_value=page([item("005930", "1.93")], total=50)):
            with self.assertRaisesRegex(feeds.SourceError, "Incomplete stock metrics"):
                feeds.stock_metrics(None)

    def test_official_english_names_drop_legal_suffixes_and_name_preferred_shares(self):
        from terminal import names as N
        for raw, name in [("SAMSUNG ELECTRONICS CO,.LTD", "Samsung Electronics"), ("POSCO INTERNATIONAL", "POSCO International"),
                          ("NONGSHIM CO.,LTD", "Nongshim"), ("SK hynix Inc.", "SK hynix"), ("OSCOTECInc.", "Oscotec"),
                          ("SeoulAuctionCo.Ltd..", "Seoul Auction"), ("SAMSUNG C&T CORPORATION", "Samsung C&T"),
                          ("UNION SEMICONDUCTOR EQUIPMENT  CO.,LTD;", "Union Semiconductor Equipment"), ("e-STARCO", "e-STARCO")]:
            self.assertEqual(N.official_name(raw), name)
        self.assertEqual(N.pref_name("삼성전자우", "005935", "Samsung Electronics"), "Samsung Electronics Pref")
        self.assertEqual(N.pref_name("현대차2우B", "005387", "Hyundai Motor"), "Hyundai Motor Pref 2B")
        self.assertIsNone(N.pref_name("대우", "000000", "Daewoo"))

    def test_enriched_directory_prefers_curated_names_and_feeds_other_screens(self):
        from unittest.mock import patch
        from terminal import research_sources as feeds
        from terminal import names as N
        data = {"through": "2026-12-11", "source": "Naver Finance",
                "rows": [{"code": "005930", "name": "삼성전자", "market": "KOSPI", "cap": 1000},
                         {"code": "082920", "name": "비츠로셀", "market": "KOSDAQ", "cap": 10}]}
        with patch.object(feeds, "stock_metrics", return_value={"082920": {"pbr": 1.2, "div": 2.5, "hold": 9.1}}), \
                patch.object(feeds, "english_names", return_value={"005930": "SAMSUNG", "082920": "Vitzrocell"}), \
                patch.object(feeds, "foreign_flows", return_value={"082920": {"net5": 45.5, "hold_chg20": 1.9}}):
            out = feeds.enrich_companies(None, data)
        self.assertEqual([r["name_en"] for r in out["rows"]], ["Samsung Electronics", "Vitzrocell"])
        self.assertEqual({k: out["rows"][1][k] for k in ("pbr", "div", "hold", "net5")}, {"pbr": 1.2, "div": 2.5, "hold": 9.1, "net5": 45.5})
        with patch.object(feeds, "stock_metrics", return_value={}), patch.object(feeds, "foreign_flows", return_value={}), \
                patch.object(feeds, "english_names", side_effect=RuntimeError("https://x?crtfc_key=secret")), \
                self.assertLogs(feeds.log, level="WARNING") as logs:
            self.assertIsNone(feeds.enrich_companies(None, data)["rows"][1]["name_en"])
        self.assertNotIn("secret", "".join(logs.output))
        with patch.object(N, "_official", {}):
            N.set_official({"비츠로셀": "Vitzrocell"})
            self.assertEqual(N.en("비츠로셀"), "Vitzrocell")

    def test_ecos_industry_cycle_computes_yoy_and_preserves_missing_inventory(self):
        from datetime import date
        from unittest.mock import patch
        from terminal import research_sources as feeds

        payloads = {}
        for name, metadata in feeds.INDUSTRY_CYCLE.items():
            rows = []
            for year in (2024, 2025):
                for month in range(1, 13):
                    period = f"{year}{month:02d}"
                    baseline = month - 1
                    production = 100 + baseline + (0 if year == 2024 else 15)
                    inventory = 80 + baseline + (0 if year == 2024 else 16)
                    rows.append({"TIME": period, "ITEM_CODE1": metadata["code"], "ITEM_NAME1": metadata["industry_ko"],
                                 "ITEM_CODE2": "1", "DATA_VALUE": str(production)})
                    if name != "ships":
                        rows.append({"TIME": period, "ITEM_CODE1": metadata["code"], "ITEM_NAME1": metadata["industry_ko"],
                                     "ITEM_CODE2": "5", "DATA_VALUE": str(inventory)})
            payloads[metadata["code"]] = {"StatisticSearch": {"row": rows}}

        def response(_session, _key, path):
            return payloads[path.rsplit("/", 1)[-1]]

        with patch.dict("os.environ", {"ECOS_KEY": "test-key"}), patch.object(feeds, "_ecos_json", side_effect=response):
            data = feeds.industry_cycle(None, date(2026, 2, 1))

        self.assertEqual(data["through"], "2025-12")
        self.assertEqual(data["series"]["semiconductors"]["rows"][0], {
            "month": "2025-01", "production_yoy_pct": 15.0, "inventory_yoy_pct": 20.0})
        self.assertEqual(len(data["series"]["semiconductors"]["rows"]), 12)
        self.assertIsNone(data["series"]["ships"]["rows"][0]["inventory_yoy_pct"])

    def test_industry_cycle_keeps_its_months_when_the_year_changes(self):
        """해가 바뀐 1월엔 11월치까지만 나와 있다. 그래도 견줄 작년 달이 모자라 멈추지 않고(2027-01-01에 겪음) 그래프도 짧아지지 않는다."""
        from datetime import date
        from unittest.mock import patch
        from terminal import research_sources as feeds

        def published(last):
            def response(_session, _key, path):  # 물은 기간 가운데 last까지만 나온 것처럼 답한다
                _, _, start, end, code = path.split("/")
                name = next(m["industry_ko"] for m in feeds.INDUSTRY_CYCLE.values() if m["code"] == code)
                months = [f"{y}{m:02d}" for y in range(2020, 2030) for m in range(1, 13)]
                return {"StatisticSearch": {"row": [
                    {"TIME": x, "ITEM_CODE1": code, "ITEM_NAME1": name, "ITEM_CODE2": measure, "DATA_VALUE": "100"}
                    for x in months if start <= x <= min(end, last) for measure in ("1", "5")]}}
            return response

        for today, last, count in ((date(2026, 12, 31), "202611", 24), (date(2027, 1, 1), "202611", 23), (date(2027, 1, 31), "202611", 23),
                                   (date(2027, 2, 1), "202612", 24), (date(2028, 1, 1), "202711", 23)):
            with self.subTest(today=today.isoformat()), patch.dict("os.environ", {"ECOS_KEY": "test-key"}), \
                    patch.object(feeds, "_ecos_json", side_effect=published(last)):
                data = feeds.industry_cycle(None, today)
                self.assertEqual(data["through"], f"{last[:4]}-{last[4:]}")
                self.assertEqual({len(series["rows"]) for series in data["series"].values()}, {count})

    def test_ecos_transport_error_does_not_expose_api_key(self):
        import requests
        from unittest.mock import Mock
        from terminal import research_sources as feeds

        key = "do-not-leak-this-key"
        session = Mock()
        session.get.side_effect = requests.Timeout(f"request URL includes {key}")
        with self.assertRaises(feeds.SourceError) as error:
            feeds._ecos_json(session, key, "901Y032/M/202401/202612/I11ACQ")
        self.assertNotIn(key, str(error.exception))
        self.assertIn("Timeout", str(error.exception))

    def test_trade_resumes_without_publishing_partial_or_mismatched_flows(self):
        import json
        from datetime import date
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from terminal import research as RS
        from terminal import research_sources as feeds

        seed = RS._seed("trade")
        requested = []

        def encoded(rows):
            return json.dumps({"data": rows, "count": len(rows), "error": ""}).encode()

        def official(session, url, params):
            if "getDA" in url:
                return encoded([{"period": y, "datasetChecksum": y, "lastReleased": f"{y + 1}-04-01",
                                 "isOriginalClassification": True, "reporterCode": 410,
                                 "freqCode": "A", "classificationSearchCode": "HS"} for y in (2025, 2026)])
            product, year = params["cmdCode"], params["period"]
            requested.append((product, year))
            if len(requested) == 2 and not resume:
                raise feeds.RetryLater(429, "3600")
            partners = (156, 490, 704, 344, 702, 999)
            rows = [{"freqCode": "A", "refYear": year, "reporterCode": 410, "cmdCode": product,
                     "partner2Code": 0, "customsCode": "C00", "motCode": 0, "partnerCode": partner,
                     "flowCode": flow, "primaryValue": 210 if partner == 0 else (i * 10 if year == 2026 else (7-i)*10),
                     "netWgt": 0 if partner == 0 else year, "isNetWgtEstimated": True, "partnerDesc": "Official partner label"}
                    for flow in ("X", "M") for i, partner in enumerate((0, *partners))]
            if incomplete and product == "3304" and year == 2026:
                rows.pop()
            return encoded(rows)

        with TemporaryDirectory() as directory, patch.object(feeds, "get", side_effect=official), \
                patch.object(feeds.time, "sleep"):
            path = Path(directory) / "staging.json"
            resume, incomplete = False, True
            with self.assertRaises(feeds.RetryLater):
                feeds.trade(None, date(2027, 5, 1), seed, staging=path)
            self.assertEqual(len(json.loads(path.read_text())["series"]), 1)
            resume = True
            with self.assertRaisesRegex(feeds.SourceError, "do not reconcile"):
                feeds.trade(None, date(2027, 5, 1), seed, staging=path)
            self.assertEqual(requested.count(("8542", 2025)), 1)
            incomplete = False
            data = feeds.trade(None, date(2027, 5, 1), seed, staging=path)
        flow = data["products"]["8542"]["flows"]["X"]
        self.assertEqual((data["year"], data["previous_year"]), (2026, 2025))
        self.assertEqual([r["usd"] for r in flow["partners"]], [60, 50, 40, 30, 20, 10])
        self.assertEqual(flow["partners"][0]["previous"]["usd"], 10)
        self.assertEqual(flow["concentration"], [
            {"year": 2025, "top1_code": "156", "top1_share_pct": 28.6, "top3_share_pct": 71.4},
            {"year": 2026, "top1_code": "999", "top1_share_pct": 28.6, "top3_share_pct": 71.4}])
        self.assertIsNone(flow["world"]["kg"])
        self.assertIsNone(data["countries"]["999"]["at"])
        self.assertIsNone(data["countries"]["490"]["at"])

    def test_schedule_retries_independently_and_survives_reload(self):
        from datetime import timedelta
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from terminal import research as RS

        now = at("2026-12-08T09:00:00")
        freight = {**RS._seed("logistics")["freight"], "month": "2026-11"}

        with TemporaryDirectory() as directory, patch.object(RS, "PATH", Path(directory)), \
                patch.object(RS, "_records", {}), patch.object(RS, "_running", set()), \
                patch.object(RS.S, "now_kst", return_value=now), patch.object(RS.threading, "Thread") as thread, \
                patch.object(RS.feeds, "trade", side_effect=RS.feeds.RetryLater(429, "7200")), \
                patch.object(RS.feeds, "freight", return_value=freight), \
                patch.object(RS.feeds, "ports", side_effect=lambda session, today, current: current), \
                patch.object(RS.feeds, "industry_cycle", return_value={
                    "through": "2026-10", "source": "ECOS", "source_url": "https://ecos.bok.or.kr/",
                    "series": {key: {"rows": [{"month": "2026-10", "production_yoy_pct": 1.0,
                                               "inventory_yoy_pct": None}]}
                               for key in RS.feeds.INDUSTRY_CYCLE}}), \
                patch.object(RS.feeds, "enrich_companies", side_effect=lambda session, data: {**data, "metrics": 2}), \
                patch.object(RS.feeds, "listed_companies", return_value={"through": "2026-12-07", "source": "Naver Finance",
                    "rows": [{"code": "005930", "name": "삼성전자", "market": "KOSPI", "cap": 1000},
                             {"code": "196170", "name": "알테오젠", "market": "KOSDAQ", "cap": 500}]}):
            RS.refresh_soon(now)
            RS.refresh_soon(now)
            self.assertEqual(thread.call_count, 5)
            trade, ports, freight_worker, industry_worker, companies_worker = [c.kwargs for c in thread.call_args_list]
            with self.assertLogs(RS.log, level="WARNING"):
                trade["target"](*trade["args"])
            for worker in (ports, freight_worker, industry_worker, companies_worker):
                worker["target"](*worker["args"])
            self.assertEqual(RS.snapshot("trade")["year"], 2025)
            self.assertEqual(RS.snapshot("trade")["countries"]["490"]["en"], "Taiwan (Other Asia, nes)")  # UN 코드 490 = 대만
            self.assertEqual(RS.snapshot("logistics")["freight"]["month"], "2026-11")
            self.assertFalse(RS.status()["trade"]["error"])                   # 재시도가 남아 있으면 알림 없음
            self.assertFalse(RS.status()["freight"]["error"])
            self.assertEqual(RS.status()["industry"]["period"], "2026-10")

            RS._records.clear()
            RS.load()
            self.assertEqual(RS.snapshot("logistics")["freight"], freight)
            self.assertEqual(len(RS.snapshot("companies")["rows"]), 2)
            self.assertEqual(RS.snapshot("industry")["through"], "2026-10")
            self.assertEqual(RS.status()["trade"]["next_check_at"], (now + timedelta(hours=2)).isoformat())
            thread.reset_mock()
            RS.refresh_soon(now + timedelta(hours=1))
            thread.assert_not_called()
            RS.refresh_soon(now + timedelta(hours=2))
            self.assertEqual(thread.call_args.kwargs["args"], ("trade",))

    def test_failure_retries_every_ten_minutes_until_success_then_regular_cycle(self):
        from datetime import timedelta
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from terminal import research as RS

        now = at("2026-12-08T09:00:00")
        good = {**RS._seed("logistics")["freight"], "month": "2026-11"}
        with TemporaryDirectory() as directory, patch.object(RS, "PATH", Path(directory)), \
                patch.object(RS, "_records", {}), patch.object(RS.S, "now_kst", return_value=now), \
                patch.object(RS.feeds, "freight", side_effect=RS.feeds.SourceError("down")) as fetch:
            waits = []
            for _ in range(3):
                with self.assertLogs(RS.log, level="WARNING"):
                    RS._refresh("freight", now)
                waits.append(RS.status()["freight"]["next_check_at"])
            retry, regular = (now + timedelta(minutes=10)).isoformat(), (now + RS.EVERY["freight"]).isoformat()
            self.assertEqual(waits, [retry, retry, retry])  # 실패하면 받을 때까지 10분마다
            self.assertTrue(RS.status()["freight"]["error"])  # 재시도까지 실패하면 알림
            fetch.side_effect, fetch.return_value = None, good
            RS._refresh("freight", now)
            self.assertFalse(RS.status()["freight"]["error"])
            self.assertEqual(RS.status()["freight"]["next_check_at"], regular)  # 받으면 원래 주기
            self.assertEqual(RS.snapshot("logistics")["freight"], good)

    def test_older_release_and_failed_commit_keep_last_good_freight(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from terminal import research as RS

        now = at("2026-12-08T09:00:00")
        last = {**RS._seed("logistics")["freight"], "month": "2026-11"}

        with TemporaryDirectory() as directory, patch.object(RS, "PATH", Path(directory)), \
                patch.object(RS, "_records", {}), patch.object(RS.S, "now_kst", return_value=now), \
                patch.object(RS.feeds, "freight", return_value=last) as fetch:
            RS._refresh("freight", now)
            fetch.return_value = {**last, "month": "2026-10"}
            with self.assertLogs(RS.log, level="WARNING"):
                RS._refresh("freight", now)
            fetch.return_value = {**last, "month": "2026-12"}
            with patch.object(Path, "replace", side_effect=OSError("disk error")), self.assertLogs(RS.log, level="ERROR"):
                RS._refresh("freight", now)
            self.assertEqual(RS._records["freight"]["failures"], 2)
            self.assertEqual(RS.snapshot("logistics")["freight"], last)
            self.assertFalse((Path(directory) / "freight.tmp").exists())
            RS.load()
            self.assertEqual(RS.snapshot("logistics")["freight"], last)

    def test_freight_reads_only_complete_export_table_in_published_units(self):
        from terminal import research_sources as feeds

        header = "<tr><th>구분</th><th>평균 운송비용</th><th>증감률(전월대비)</th></tr>"
        rows = [f"<tr><td>{route}</td><td>9,377천원</td><td>−0.01%</td></tr>" for route in feeds.ROUTES]
        lead = "2026년 11월 수출입 운송비용 · 2TEU = 40피트 <p>〔<b>해상수출</b>〕</p>"
        imports = "<p>〔해상수입〕</p><table>" + header + "".join(rows).replace("9,377천원", "1천원") + "</table>"
        release = lambda r: lead + "<table>" + header + "".join(r) + "</table>" + imports
        self.assertEqual(feeds.freight_rows(release(rows), "2026-11")[0]["krw"], 9377000)
        self.assertEqual(feeds.freight_rows(release(rows), "2026-11")[0]["mom"], -0.01)
        with self.assertRaisesRegex(feeds.SourceError, "incomplete"):
            feeds.freight_rows(release(rows[:-1]), "2026-11")
        with self.assertRaisesRegex(feeds.SourceError, "period"):
            feeds.freight_rows(release(rows), "2026-10")

    def test_ports_use_annual_column_and_never_mix_monthly_or_prior_values(self):
        from io import BytesIO
        from zipfile import ZipFile
        from terminal import research_sources as feeds

        rows = [("구분", "2024년", "’25년"), ("12월", "4분기", "1~4분기"),
                ("총물동량", "31,735", "2,725", "7,966", "32,109"),
                ("수출입", "17,685", "1,523", "4,302", "17,532(△0.9)"),
                ("환적", "13,889", "1,184", "3,616", "14,414(3.8)"),
                ("연안", "162", "18", "48", "163(1.1)")]
        xml = "<doc><tbl>" + "".join("<tr>" + "".join(f"<tc>{v}</tc>" for v in cells) + "</tr>" for cells in rows) + "</tbl></doc>"
        doc = BytesIO()
        with ZipFile(doc, "w") as archive:
            archive.writestr("Contents/section0.xml", xml)
        html = ("컨테이너 물동량(2025년) · 단위: 천 TEU · 주요 항만별 물동량을 살펴보면, "
                "부산항은 전년(2,440만 TEU) 대비 2,488만 TEU, 수출입 1,078만 TEU, 환적 1,410만 TEU. "
                "인천항은 344만 TEU, 수출입 340만 TEU, 환적 3.9만 TEU. "
                "광양항은 206만 TEU, 수출입 180만 TEU, 환적 25만 TEU. 《 비컨테이너 화물 》")
        data = feeds.port_rows(html, doc.getvalue(), 2025, None)
        self.assertEqual((data[0]["total"], data[0]["trade"], data[0]["transshipment"]), (32109, 17532, 14414))
        self.assertEqual((data[1]["total"], data[2]["transshipment"]), (24880, 39))
        self.assertTrue(data[1]["rounded"])
        with self.assertRaisesRegex(feeds.SourceError, "광양항"):
            feeds.port_rows(html.replace("환적 25만 TEU", ""), doc.getvalue(), 2025, None)


class SecondTierTest(unittest.TestCase):
    def test_research_endpoint_keeps_major_and_return_feeds_independent(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server
        from terminal import filings as FL

        now = at("2026-12-01T11:00:00")
        def filing(day, kind, **extra):
            return {"rcept_no": f"{day}000001", "date": day, "code": "005930", "corp": "삼성전자",
                    "kind": kind, **extra}

        latest = filing("20261201", "earnings", summary_en="Preliminary earnings")
        buyback = filing("20261001", "buyback", corrected=True)
        fixtures = [latest, buyback, filing("20261002", "contract"), filing("20260831", "dividend")]
        cache = {"at": now.isoformat(), "through": "2026-12-01", "items": {r["rcept_no"]: r for r in fixtures}}
        with patch.object(FL, "_DATA", cache), patch.object(server.S, "now_kst", return_value=now), \
                patch.dict(server.state, market=None, life=None, payload=None, snap=None):
            response = TestClient(server.app).get("/api/research")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        data = response.json()["filings"]
        self.assertEqual([r["rcept_no"] for r in data["major"]], [latest["rcept_no"]])
        self.assertEqual(data["major"][0]["summary_en"], "Preliminary earnings")
        self.assertEqual([r["rcept_no"] for r in data["returns"]], [buyback["rcept_no"]])
        self.assertTrue(data["returns"][0]["corrected"])
        self.assertEqual(data["returns"][0]["url"], "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261001000001")
        self.assertFalse(data["partial"])
        self.assertTrue(data["return_partial"])

    def test_screener_list_is_compact_cached_and_waits_for_data(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server

        companies = {"date": "2026-11-24", "valuation_date": "2026-11-24", "directory": True, "metrics": {"pbr": 1},
                     "rows": [{"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "market": "KOSPI", "cap": 2500,
                               "per": 10, "pbr": 1.1, "div": 2.0, "hold": 50.1, "net5": 120.0, "url": "https://x"}]}
        client = TestClient(server.app)
        with patch.dict(server._screener, at=0.0, body=""), patch.object(server.build, "_research_companies", return_value=None):
            self.assertEqual(client.get("/api/screener").status_code, 503)
        with patch.dict(server._screener, at=0.0, body=""), \
                patch.object(server.build, "_research_companies", return_value=companies) as source:
            first = client.get("/api/screener")
            second = client.get("/api/screener")
            self.assertEqual(server._screener["ttl"], server.SCREENER_NO_FX_TTL)
        self.assertEqual(source.call_count, 1)
        # 원/달러 없이 만든 목록은 브라우저에 저장시키지 않고 30초 뒤 다시 만든다(다시 켠 직후 달러 환산이 5분 빠지지 않게)
        self.assertEqual((first.headers["cache-control"], second.headers["cache-control"]), ("no-store", "no-store"))
        self.assertEqual(first.json(), second.json())
        data = first.json()
        self.assertEqual(data["fields"], ["code", "name", "name_en", "market", "cap", "pbr", "div", "hold", "net5"])
        self.assertEqual(data["rows"], [["005930", "삼성전자", "Samsung Electronics", "KOSPI", 2500, 1.1, 2.0, 50.1, 120.0]])
        self.assertEqual((data["date"], data["directory"]), ("2026-11-24", True))
        self.assertNotIn("fx", data)  # 원/달러가 없으면 지어내지 않는다(화면은 원화만)
        usd = {"key": "usdkrw", "value": 1345.0, "as_of": "2026-12-19T06:48:38+09:00"}
        with patch.dict(server._screener, at=0.0, body=""), patch.dict(server.state, market={"macro": [usd]}), \
                patch.object(server.build, "_research_companies", return_value=companies):
            with_fx = client.get("/api/screener")
            self.assertEqual(with_fx.json()["fx"], {"value": 1345.0, "as_of": "2026-12-19T06:48:38+09:00"})
            self.assertEqual(with_fx.headers["cache-control"], "public, max-age=300")

    def test_stock_page_carries_the_rate_and_its_time_with_dollar_values(self):
        from unittest.mock import patch
        from terminal import foreign as F
        page = {"code": "005930", "price": 177800.0, "cap": 10394683.0}
        with patch.object(F._PAGE, "get", return_value=page):
            out = F.stock_page("005930", 1345.0, None, {}, "2026-12-19T06:48:38+09:00")
            bare = F.stock_page("005930", None, None, {})
        self.assertEqual((out["fx"], out["fx_as_of"], out["price_usd"], out["cap_usd_bn"]), (1345.0, "2026-12-19T06:48:38+09:00", 132.19, 772.8))
        self.assertFalse({"fx", "fx_as_of", "price_usd", "cap_usd_bn"} & set(bare))

    def test_research_supplements_exist_without_market_cache(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server

        with patch.dict(server.state, life=None), patch.object(server.F, "valuation", return_value=None):
            data = TestClient(server.app).get("/api/research").json()
        self.assertIsNone(data["companies"])
        self.assertIsNone(data["semiconductor_exports"])
        self.assertTrue(data["logistics"]["ports"]["rows"])
        self.assertTrue(data["logistics"]["freight"]["rows"])
        self.assertIn("005930", data["investor_profiles"])
        self.assertIn("industry_exports", data)
        self.assertIn("industry_cycle", data)
        for product in data["trade"]["products"].values():
            for flow in product["flows"].values():
                values = [r["usd"] for r in flow["partners"]]
                self.assertEqual(values, sorted(values, reverse=True))
                self.assertGreater(flow["world"]["usd"], sum(values))
                self.assertEqual(len(flow["concentration"]), 2)

    def test_research_joins_valuation_without_limiting_directory_coverage(self):
        from unittest.mock import patch
        from terminal import build

        rows = [{"code": f"{i:06}", "name": f"Company {i}", "market": "KOSPI" if i < 10 else "KOSDAQ",
                 "cap": 1000 - i} for i in range(1, 21)]
        valuation = {"date": "2026-12-09", "rows": [{"code": "000001", "name_en": "First company", "pbr": 1.2, "div": 0.0}]}
        with patch.object(build.RS, "snapshot", return_value={"through": "2026-12-10", "rows": rows}), \
                patch.object(build.F, "valuation", return_value=valuation):
            companies = build._research_companies()
        self.assertEqual(len(companies["rows"]), 20)
        self.assertEqual(companies["valuation_date"], "2026-12-09")
        self.assertEqual(companies["rows"][0]["div"], 0.0)
        self.assertEqual(companies["rows"][-1]["market"], "KOSDAQ")
        self.assertIsNone(companies["rows"][-1]["pbr"])

    def test_research_ownership_uses_only_a_linked_dart_report(self):
        from unittest.mock import patch
        import server

        holdings = {"005930": {"report": "2026-11014", "related": 19.69, "receipt": "20261113000001"},
                    "000660": {"report": "2026-11014", "related": 20.05},  # Old cache has no report link.
                    "123456": {"report": "2026-11014", "related": 25, "receipt": "20261113000002"}}
        with patch.dict(server.G._DATA, holders=holdings):
            data = server.build.research_view(at("2026-12-08T09:00:00").date(), None)
        self.assertEqual(data["ownership"], {"005930": {"period": "2026-09", "pct": 19.69,
                                                        "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261113000001"}})

    """밸류업 판 · 수출 잠정치 · 개인 투자자 온도 · 종목 한 장."""

    def test_valuation_cap_weighted(self):
        from terminal import foreign as F
        saved = F._DATA
        try:
            F._DATA = {"info_at": "2026-12-01T17:00:00+09:00", "rows": [
                {"code": "A", "name": "가", "cap": 300.0, "per": 10.0, "cns_per": 8.0, "pbr": 2.0, "div": 1.0},
                {"code": "B", "name": "나", "cap": 100.0, "per": -5.0, "cns_per": None, "pbr": 0.5, "div": 5.0}]}
            v = F.valuation({"B": [{"kind": "buyback", "date": "20261130"}]})
            self.assertEqual(v["per"], 10.0)                                  # 적자(음수 PER)는 뺀다
            self.assertEqual(v["pbr"], round(400 / (300 / 2.0 + 100 / 0.5), 2))  # 시가총액 가중 조화평균
            self.assertEqual(v["div"], 2.0)                                   # (300·1 + 100·5) ÷ 400
            self.assertEqual(v["below_book"], 1)
            self.assertEqual(v["rows"][1]["returns"][0]["kind"], "buyback")
        finally:
            F._DATA = saved
        self.assertEqual(F._eok_of("1,124조 2,394억"), 11242394)
        self.assertEqual(F._eok_of("5,000억"), 5000)
        self.assertIsNone(F._eok_of("N/A"))

    def test_export_release_title_and_numbers(self):
        from terminal import exports as X
        self.assertEqual(X.title_period("2026년 11월 1일 ~ 11월 20일 수출입 현황 [잠정치]"), {"kind": "20d", "start": "2026-11-01", "end": "2026-11-20"})
        self.assertEqual(X.title_period("2026년 11월 1일 ~ 11월 10일 수출입 현황 [잠정치]")["kind"], "10d")
        self.assertEqual(X.title_period("2026년 12월 수출입 현황 [잠정치]"), {"kind": "month", "start": "2026-12-01", "end": "2026-12-31"})
        self.assertIsNone(X.title_period("2026년 10월 월간 수출입 현황 [확정치]"))
        text = ("◇ 동기간 수출은 774 억 달러 로 전년동기대비 101.5% 증가 , 수입은 503 억 달러 로 39.4% 감소 했으며 , "
                "무역수지는 271 억 달러 흑자 를 기록 ※ 조업일수 [(’25) 15.5 일 , (’26) 16.0 일 ] 고려 시 "
                "일평균수출액 [(’25.11.) 24.8, (’26.11.) 48.4 억 달러 ] 95.2% 증가")
        self.assertEqual(X.parse(text), {"exports": 774.0, "exports_yoy": 101.5, "imports": 503.0, "imports_yoy": -39.4,
                                         "balance": 271.0, "daily_avg": 48.4, "daily_avg_yoy": 95.2, "workdays": 16.0, "workdays_prev": 15.5})

    def test_export_cache_missing_product_detail_schema_refreshes_immediately(self):
        from unittest.mock import patch
        from terminal import exports as X

        now = at("2026-12-09T12:00:00")
        previous = {"at": now.isoformat(), "releases": [{"kind": "20d", "start": "2026-11-01",
                    "end": "2026-11-20", "exports": 774.0}]}
        with patch.object(X, "_DATA", previous), patch.object(X, "_tried", None):
            self.assertTrue(X.stale(now))
            self.assertTrue(X.industry_releases()["releases"][0]["industry_error"])

    def test_preliminary_export_attachment_extracts_industries_and_workday_estimates(self):
        import io
        from zipfile import ZipFile
        from terminal import exports as X

        xml = """<hp:root xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
          <hp:tbl><hp:tr>
            <hp:tc><hp:p><hp:run><hp:t>주요품목</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>금액</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>증감률</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>주요품목</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>금액</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>증감률</hp:t></hp:run></hp:p></hp:tc>
          </hp:tr><hp:tr>
            <hp:tc><hp:p><hp:run><hp:t>반도체</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>16,632</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>331.2</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>원유</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>3,253</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>75.8</hp:t></hp:run></hp:p></hp:tc>
          </hp:tr><hp:tr>
            <hp:tc><hp:p><hp:run><hp:t>승용차</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>1,474</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>△4.3</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>가스</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>1,404</hp:t></hp:run></hp:p></hp:tc>
            <hp:tc><hp:p><hp:run><hp:t>192.1</hp:t></hp:run></hp:p></hp:tc>
          </hp:tr></hp:tbl></hp:root>"""
        archive = io.BytesIO()
        with ZipFile(archive, "w") as zipped:
            zipped.writestr("Contents/section0.xml", xml)

        rows = X._industry_rows(archive.getvalue(), 7.5, 7.0)
        self.assertEqual(rows[0], {"name": "반도체", "exports_usd_m": 16632.0, "yoy_pct": 331.2, "daily_avg_yoy": 302.5})
        self.assertEqual(rows[1]["yoy_pct"], -4.3)
        self.assertEqual(rows[1]["daily_avg_yoy"], -10.7)
        self.assertIsNone(X._industry_rows(archive.getvalue(), None, None)[0]["daily_avg_yoy"])

    def test_retail_series_and_changes(self):
        from terminal import retail as R
        rows = [{"TMPV1": f"202611{d:02d}", "TMPV2": 80000000 + d * 100000} for d in range(1, 26)]
        s = R.series(rows, "TMPV2")
        self.assertEqual((s[0]["date"], s[0]["TMPV2"]), ("2026-11-01", 801000))  # 백만 원 → 억 원
        saved = R._DATA
        try:
            R._DATA = {"at": "x", "deposit": s, "credit": [{"date": "2026-11-25", "TMPV2": 247624, "TMPV3": 191041, "TMPV4": 56583}]}
            v = R.view()
            self.assertEqual(v["deposit"]["w1"], round((s[-1]["TMPV2"] / s[-6]["TMPV2"] - 1) * 100, 1))
            self.assertIsNone(v["credit"]["w1"])                              # 하루치뿐이면 변화 없음
            self.assertIsNone(v["credit"]["d1"])
            self.assertEqual(v["credit_to_deposit"], round(247624 / s[-1]["TMPV2"] * 100, 1))
        finally:
            R._DATA = saved

    def test_retail_separates_credit_changes_and_unsettled_forced_sales(self):
        from unittest.mock import patch
        from terminal import retail as R

        deposit = [{"TMPV1": "20261208", "TMPV2": 91325878, "TMPV5": 970518, "TMPV6": 3590, "TMPV7": 0.4}]
        credit = [{"TMPV1": "20261209", "TMPV2": 24907200, "TMPV3": 18910645, "TMPV4": 5996555},
                  {"TMPV1": "20261208", "TMPV2": 24846105, "TMPV3": 18860839, "TMPV4": 5985266}]
        with patch.object(R, "_query", side_effect=[deposit, credit]):
            fresh = R.refresh(at("2026-12-10T09:00:00"))
        with patch.object(R, "_DATA", fresh):
            view = R.view()
        self.assertEqual(view["credit"]["d1"], 611)
        self.assertEqual(view["credit"]["segments"]["kosdaq"]["spark"], [59853, 59966])
        self.assertEqual(view["credit"]["segments"]["kospi"]["d1"], 498)
        self.assertNotIn("credit_to_deposit", view)
        self.assertEqual(view["settlement"], {"date": "2026-12-08", "receivables": 9705,
                                             "forced_sales": 36, "forced_sales_pct": 0.4})

    def test_retail_refreshes_legacy_cache_without_waiting_six_hours(self):
        from unittest.mock import patch
        from terminal import retail as R

        now = at("2026-12-10T09:00:00")
        previous = {"at": "2026-12-10T08:55:00+09:00", "credit": [], "deposit": []}
        with patch.object(R, "_DATA", previous), patch.object(R, "_tried", None), patch.object(R, "_query", return_value=[]):
            self.assertTrue(R.stale(now))
            refreshed = R.refresh(now)
        with patch.object(R, "_DATA", refreshed), patch.object(R, "_tried", None):
            self.assertFalse(R.stale(now))

    def test_shorts_parse_krx_rows_and_keep_last_good_market_on_failure(self):
        from unittest.mock import patch
        from terminal import shorts as SH

        trade_rows = [{"TRD_DD": f"2026/11/{d:02d}", "CVSRTSELL_TRDVAL": "1,000,000,000,000", "TRDVAL_WT": "4.00"} for d in range(1, 21)]
        trade_rows.insert(0, {"TRD_DD": "2026/12/11", "CVSRTSELL_TRDVAL": "1,268,962,650,873", "TRDVAL_WT": "6.43"})
        bal_rows = [{"RPT_DUTY_OCCR_DD": "2026/12/09", "BAL_AMT": "15,607,126,280,222", "BAL_RTO2": "0.36"},
                    {"RPT_DUTY_OCCR_DD": "2026/12/08", "BAL_AMT": "15,535,136,188,031", "BAL_RTO2": "0.36"},
                    {"RPT_DUTY_OCCR_DD": "-", "BAL_AMT": "-", "BAL_RTO2": "-"}]
        lending = [{"TMPV1": "20261211", "TMPV2": "전체", "TMPV3": 21331163, "TMPV4": 35071510, "TMPV5": 3301053275, "TMPV6": 136616494},
                   {"TMPV1": "20261210", "TMPV2": "전체", "TMPV3": 39153821, "TMPV4": 44567280, "TMPV5": 3314793622, "TMPV6": 143655473}]
        kosdaq_before = [{"date": "2026-12-10", "value": 4066, "share": 3.35}]
        previous = {"at": None, "trades": {"KOSDAQ": kosdaq_before}, "balance": {}, "lending": [], "errors": []}

        def krx(screen, bld, market, start, end):
            if market == "KOSDAQ" and screen == "MDCSTAT302":
                raise TimeoutError
            return trade_rows if screen == "MDCSTAT302" else bal_rows
        with patch.object(SH, "_DATA", previous), patch.object(SH, "_krx", side_effect=krx), \
                patch.object(SH.R, "_query", return_value=lending):
            fresh = SH.refresh(at("2026-12-11T19:00:00"))
        self.assertEqual(fresh["trades"]["KOSDAQ"], kosdaq_before)            # 실패한 시장은 지난 자료
        self.assertEqual(fresh["errors"], ["공매도·대차: trades KOSDAQ TimeoutError"])
        self.assertEqual(fresh["balance"]["KOSPI"][-1], {"date": "2026-12-09", "value": 156071, "ratio": 0.36})
        with patch.object(SH, "_DATA", fresh):
            v = SH.view()
        self.assertEqual(v["errors"], fresh["errors"])
        self.assertEqual({k: v["trades"]["KOSPI"][k] for k in ("date", "value", "share", "avg20")},
                         {"date": "2026-12-11", "value": 12690, "share": 6.43, "avg20": 4.0})  # 평소 = 오늘을 뺀 직전 20거래일
        self.assertEqual((v["balance"]["KOSPI"]["d1"], v["balance"]["KOSPI"]["ratio"]), (720, 0.36))
        self.assertEqual((v["lending"]["date"], v["lending"]["value"], v["lending"]["d1"]), ("2026-12-11", 1366165, -70390))
        with patch.object(SH, "_DATA", {"trades": {}, "balance": {}, "lending": []}):
            self.assertIsNone(SH.view())

    def test_shorts_reports_http_status_without_exposing_response_url(self):
        from unittest.mock import patch
        from terminal import shorts as SH

        response = SH.requests.Response()
        response.status_code = 500
        error = SH.requests.HTTPError("https://example.test/?private=value", response=response)
        previous = {"at": None, "trades": {"KOSPI": [{"date": "2026-12-11", "value": 12690, "share": 6.43}]},
                    "balance": {}, "lending": [], "errors": []}
        with patch.object(SH, "_DATA", previous), patch.object(SH, "_krx", side_effect=error), \
                patch.object(SH.R, "_query", return_value=[{"TMPV1": "20261211", "TMPV6": 136616494}]):
            fresh = SH.refresh(at("2026-12-12T12:00:00"))
        self.assertEqual(fresh["trades"], previous["trades"])
        self.assertEqual(fresh["errors"], ["공매도·대차: trades KOSPI HTTP 500, balance KOSPI HTTP 500, "
                                          "trades KOSDAQ HTTP 500, balance KOSDAQ HTTP 500"])
        self.assertTrue(fresh["lending"])

    def test_shorts_retries_errors_in_ten_minutes_and_success_in_three_hours(self):
        from datetime import timedelta
        from unittest.mock import patch
        from terminal import shorts as SH

        now = at("2026-12-12T12:00:00")
        data = {"at": now.isoformat(), "errors": ["공매도·대차: trades KOSPI HTTP 500"]}
        with patch.object(SH, "_DATA", data), patch.object(SH, "_tried", None):
            self.assertFalse(SH.stale(now + timedelta(minutes=10) - timedelta(seconds=1)))
            self.assertTrue(SH.stale(now + timedelta(minutes=10)))
            with patch.object(SH, "_tried", now + timedelta(minutes=10)):
                self.assertFalse(SH.stale(now + timedelta(minutes=20) - timedelta(seconds=1)))
                self.assertTrue(SH.stale(now + timedelta(minutes=20)))
            data["errors"] = []
            self.assertFalse(SH.stale(now + timedelta(hours=3) - timedelta(seconds=1)))
            self.assertTrue(SH.stale(now + timedelta(hours=3)))

    def test_shorts_hides_refresh_errors_while_saved_data_is_latest(self):
        from unittest.mock import patch
        from terminal import shorts as SH

        days = ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
        trades = [{"date": d, "value": 1, "share": 4.0} for d in days]
        data = {"at": "2026-12-12T13:16:08+09:00", "trades": {"KOSPI": trades, "KOSDAQ": trades},
                "balance": {"KOSPI": [{"date": "2026-12-09", "value": 1, "ratio": 0.3}],
                            "KOSDAQ": [{"date": "2026-12-08", "value": 1, "ratio": 0.3}]},
                "lending": [{"date": "2026-12-10", "TMPV6": 1}],
                "errors": ["공매도·대차: trades KOSPI HTTP 500, balance KOSPI HTTP 500, trades KOSDAQ HTTP 500, "
                           "balance KOSDAQ HTTP 500, lending HTTP 500"]}
        with patch.object(SH, "_DATA", data):
            # 토요일(마지막 거래일 12/11): 거래·KOSPI 잔고(T+2 = 12/9)는 최신이라 숨기고, 늦은 KOSDAQ 잔고·대차만 알린다
            self.assertEqual(SH.visible_errors("2026-12-11"), ["공매도·대차: balance KOSDAQ HTTP 500, lending HTTP 500"])
            self.assertEqual(SH.view("2026-12-11")["errors"], SH.visible_errors("2026-12-11"))
            self.assertEqual(SH.status()["errors"], data["errors"])                     # 운영 확인엔 그대로
            self.assertEqual(SH.visible_errors(None), data["errors"])                    # 거래일을 모르면 그대로
            # 다음 거래일(12/14)이 열렸는데 못 받으면 모두 알린다
            self.assertEqual(SH.visible_errors("2026-12-14"), data["errors"])
            data["balance"]["KOSDAQ"][0]["date"], data["lending"][0]["date"] = "2026-12-09", "2026-12-11"
            self.assertEqual(SH.visible_errors("2026-12-11"), [])
            self.assertEqual(SH.view("2026-12-11")["errors"], [])

    def test_shareholder_returns_by_code(self):
        from datetime import date
        from terminal import filings as FL
        saved = FL._DATA
        try:
            FL._DATA = {"items": {
                "1": {"rcept_no": "20261130000001", "date": "20261130", "code": "005490", "kind": "buyback", "kind_ko": "자사주", "kind_en": "Buyback", "title": "자기주식취득결정"},
                "2": {"rcept_no": "20260801000001", "date": "20260801", "code": "005490", "kind": "dividend", "kind_ko": "배당", "kind_en": "Dividend", "title": "배당"},
                "3": {"rcept_no": "20261130000002", "date": "20261130", "code": "005490", "kind": "contract", "kind_ko": "수주", "kind_en": "Contract", "title": "계약"}}}
            got = FL.returns_by_code(date(2026, 12, 1))
            self.assertEqual([x["kind"] for x in got["005490"]], ["buyback"])  # 90일 밖·주주환원 아닌 공시는 빼고
            self.assertEqual(got["005490"][0]["kind_en"], "Buyback decision")  # 예전 저장본의 '자사주' 이름표도 지금 규칙으로
            self.assertEqual(len(FL.for_code("005490", date(2026, 12, 1))), 2)    # 종목 한 장: 120일 안 공시 모두
        finally:
            FL._DATA = saved


class CurrencyRatesTest(unittest.TestCase):
    """통화 전환(KRW·USD·HKD·CNY)용 환율: 원/달러와 같은 길로 받고, 못 받은 통화는 지어내지 않고 null."""
    AT = "2026-12-21T13:02:49+09:00"
    VALUES = {"FX_USDKRW": 1336.0, "FX_HKDKRW": 170.34, "FX_CNYKRW": 200.35}

    def collect(self, down=()):
        """바깥에 묻지 않는 collect_market. down에 든 시세는 출처가 죽은 것으로."""
        from contextlib import ExitStack
        from unittest.mock import patch
        from terminal import sources as S

        def quote(category, code, key, name, unit):
            self.asked.append((category, code, unit))
            if code in down:
                raise OSError("down")
            return {"key": key, "name": name, "value": self.VALUES.get(code, 1.0), "as_of": self.AT, "change_pct": 0.1}
        self.asked = []
        with ExitStack() as stack:
            stack.enter_context(patch.object(S, "market_index", side_effect=quote))
            for name, value in (("kr_index", {"key": "KOSPI", "value": 1.0}), ("world_index", {"key": ".INX", "value": 1.0}), ("bitcoin", {"key": "btc"}),
                                ("bitcoin_usd", None), ("kr_flows", {"market": "KOSPI"}), ("kr_leaders", []), ("us_leaders", [])):
                stack.enter_context(patch.object(S, name, return_value=value))
            return S.collect_market()

    def test_hkd_and_cny_come_the_same_way_as_usd_with_their_own_time(self):
        from terminal import build
        m = self.collect()
        self.assertEqual([a for a in self.asked if a[0] == "exchange"],
                         [("exchange", "FX_USDKRW", "원"), ("exchange", "FX_HKDKRW", "원"), ("exchange", "FX_CNYKRW", "원")])
        self.assertEqual([q["key"] for q in m["macro"]], ["usdkrw", "us10y", "wti", "btc"])  # 대시보드 매크로 칸은 그대로
        self.assertEqual(build.fx_rates(m), {
            "usdkrw": {"value": 1336.0, "as_of": self.AT, "source": "Naver Finance"},
            "hkdkrw": {"value": 170.34, "as_of": self.AT, "source": "Naver Finance"},
            "cnykrw": {"value": 200.35, "as_of": self.AT, "source": "Naver Finance"}})
        self.assertEqual(m["errors"], [])

    def test_a_currency_that_fails_is_null_and_does_not_touch_the_others(self):
        from terminal import build
        for code, key, label in (("FX_HKDKRW", "hkdkrw", "홍콩달러 환율"), ("FX_CNYKRW", "cnykrw", "위안 환율"), ("FX_USDKRW", "usdkrw", "환율")):
            with self.subTest(code):
                m = self.collect(down={code})
                rates = build.fx_rates(m)
                self.assertIsNone(rates.pop(key))
                self.assertTrue(all(r["value"] > 0 and r["as_of"] == self.AT for r in rates.values()), rates)
                self.assertEqual(m["errors"], [f"{label}: OSError: down"])
        self.assertEqual(build.fx_rates(None), {"usdkrw": None, "hkdkrw": None, "cnykrw": None})
        for broken in (0, -1, None, float("nan"), float("inf"), "170"):  # 값이 이상하면 환산하지 않는다
            self.assertIsNone(build.fx_rates({"macro": [], "fx_rates": [{"key": "hkdkrw", "value": broken, "as_of": self.AT}]})["hkdkrw"], broken)

    def test_backup_source_is_named(self):
        from terminal import build
        rates = build.fx_rates({"macro": [], "fx_rates": [{"key": "cnykrw", "value": 199.0, "as_of": self.AT, "source": "Yahoo Finance(교차 환율)"}]})
        self.assertEqual(rates["cnykrw"]["source"], "Yahoo Finance(교차 환율)")

    def test_terminal_screener_and_stock_apis_carry_the_rates_next_to_the_old_fields(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server
        m = dict(market(), fetched_at=self.AT, errors=[])
        m["macro"] = [{"key": "usdkrw", "name": "환율", "value": 1336.0, "as_of": self.AT, "unit": "원"}]
        m["fx_rates"] = [{"key": "hkdkrw", "value": 170.34, "as_of": self.AT}]  # 위안은 이번에 못 받았다
        m["indices"][0].update(value=5177.8, as_of=self.AT, status="CLOSE")
        want = {"usdkrw": {"value": 1336.0, "as_of": self.AT, "source": "Naver Finance"},
                "hkdkrw": {"value": 170.34, "as_of": self.AT, "source": "Naver Finance"}, "cnykrw": None}
        brief = {"mode": "LIVE", "at": "2026-12-21T16:00+09:00", "by": "rule", "lines": ["한", "글", "줄"], "clusters": [],
                 "macro_comments": {}, "temperature": {"score": 50, "components": []}, "label": "중립"}
        out = server.build.assemble(m, [], brief, at("2026-12-21T16:00"), None)
        self.assertEqual(out["fx_rates"], want)
        self.assertEqual([q["key"] for q in out["macro"]], ["usdkrw"])

        client = TestClient(server.app)
        companies = {"date": "2026-12-21", "valuation_date": "2026-12-21", "directory": True, "metrics": {}, "rows": []}
        with patch.dict(server.state, market=m), patch.object(server.build, "_research_companies", return_value=companies):
            with patch.dict(server._screener, at=0.0, body=""):
                r = client.get("/api/screener")
                self.assertEqual(r.json()["fx"], {"value": 1336.0, "as_of": self.AT})  # 예전 칸은 그대로
                self.assertEqual(r.json()["fx_rates"], want)
                self.assertEqual(r.headers["cache-control"], "no-store")  # 한 통화가 빠진 목록은 오래 저장시키지 않는다
            full = {**m, "fx_rates": [*m["fx_rates"], {"key": "cnykrw", "value": 200.35, "as_of": self.AT}]}
            with patch.dict(server.state, market=full), patch.dict(server._screener, at=0.0, body=""):
                r = client.get("/api/screener")
                self.assertEqual(r.json()["fx_rates"]["cnykrw"]["value"], 200.35)
                self.assertEqual(r.headers["cache-control"], "public, max-age=300")
            page = {"code": "005930", "price": 176500.0, "cap": 10318682.0}
            with patch.object(server.F._PAGE, "get", return_value=page), patch.object(server.WL, "quote", return_value={"name": "삼성전자"}), \
                    patch.object(server.FL, "for_code", return_value=[]), patch.object(server.EARN, "upcoming", return_value=[]):
                d = client.get("/api/stock?code=005930").json()
        self.assertEqual((d["fx"], d["fx_as_of"], d["price_usd"]), (1336.0, self.AT, 132.11))
        self.assertEqual(d["fx_rates"], want)
        self.assertEqual([(q["key"], q["value"], q["as_of"], q["status"]) for q in d["indices"]][:1], [("KOSPI", 5177.8, self.AT, "CLOSE")])
        self.assertLessEqual({q["key"] for q in d["indices"]}, {"KOSPI", "KOSDAQ"})


class ThirdTierTest(unittest.TestCase):
    """테마 지도 · 그룹 지도 · 영문 한국 뉴스 · 검색 노출(영어 HTML)."""

    def test_group_holders_exact_names_total_and_self(self):
        from terminal import groups as G
        corp = {"032830": {"corp_name": "삼성생명"}, "028260": {"corp_name": "삼성물산"}, "000880": {"corp_name": "한화"},
                "005930": {"corp_name": "삼성전자"}, "402340": {"corp_name": "SK스퀘어"}}
        rows = [{"nm": "삼성생명보험㈜", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "8.51"},
                {"nm": "삼성물산㈜", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "5.11"},
                {"nm": "삼성물산㈜", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "5.11"},   # 같은 표가 두 번
                {"nm": "삼성생명공익재단", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "0.07"},  # 재단은 계열사 아님
                {"nm": "삼성전자㈜", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "10.0"},      # 자기 자신(자사주)
                {"nm": "이재용", "stock_knd": "우선주", "trmend_posesn_stock_qota_rt": "0.02"},
                {"nm": "계", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "19.69"},
                {"nm": "계", "stock_knd": "합 계", "trmend_posesn_stock_qota_rt": "19.69"}]
        got = G.holders_of(rows, corp, "005930")
        self.assertEqual(got, {"firms": [{"code": "032830", "pct": 8.51}, {"code": "028260", "pct": 5.11}], "related": 19.69})
        self.assertEqual(G.holders_of([{"nm": "에스케이스퀘어 주식회사", "stock_knd": "보통주식", "trmend_posesn_stock_qota_rt": "20.5"}], corp)["firms"],
                         [{"code": "402340", "pct": 20.5}])  # 한글로 적은 영문 머리·'보통주식'

    def test_theme_changes(self):
        from terminal import themes as T
        cs = [100.0 + i for i in range(25)]  # 100 … 124
        self.assertEqual(T._back(cs, 130.0, 5), round((130 / 119 - 1) * 100, 2))
        self.assertIsNone(T._back(cs[:3], 130.0, 5))
        self.assertEqual(T._avg([1.0, None, 3.0]), 2.0)
        self.assertEqual({th[5] for th in T.THEMES} - {"semi", "battery", "ship", "defense", "power", "consumer", "content", "bio"}, set())

    def test_krnews_drops_fake_times_and_caps_sources(self):
        from terminal import krnews as K
        now = at("2026-12-01 18:00")
        same = at("2026-12-01 17:27")
        items = [{"source": "Korea Times", "title": f"Story {i}", "link": f"k{i}", "published": same} for i in range(5)]
        items += [{"source": "Yonhap", "title": "Seoul stocks rise", "link": "y1", "published": at("2026-12-01 16:41")},
                  {"source": "Korea Herald", "title": "Seoul stocks rise!", "link": "h1", "published": at("2026-12-01 16:14")},
                  {"source": "Yonhap", "title": "Old news", "link": "y2", "published": at("2026-11-28 10:00")}]
        got = K.pick(items, now)
        self.assertEqual([x["link"] for x in got[:1]], ["y1"])                 # 시각이 있는 글이 먼저
        self.assertNotIn("h1", [x["link"] for x in got])                        # 같은 제목은 하나만
        self.assertNotIn("y2", [x["link"] for x in got])                        # 36시간 넘은 글은 빼고
        self.assertEqual(sum(1 for x in got if x["source"] == "Korea Times"), K.PER_SOURCE)
        self.assertTrue(all(x["published"] is None for x in got if x["source"] == "Korea Times"))  # 똑같은 시각은 믿지 않는다
        self.assertTrue(K.MARKET.search("Seoul stocks rise for 4th day"))
        self.assertIsNone(K.MARKET.search("Seoul Philharmonic to perform carol"))

    def test_krnews_retries_connection_reset_and_keeps_failures_visible(self):
        import requests
        from unittest import mock
        from terminal import krnews as K
        feed = K.FEEDS[0]
        ok = mock.Mock(content=b"<rss><channel><item><title>Seoul stocks rise</title></item>"
                               b"<item><title>Seoul orchestra performs</title></item></channel></rss>")
        error = requests.ConnectionError("reset")
        import terminal.sources as S_
        reset = lambda: (S_._PATH_DOWN.clear(), S_.VIA.clear(), W._SITE_CACHE.clear())
        reset(); self.addCleanup(reset)
        # 직접 RSS가 끊기면 구글 뉴스의 그 사이트 검색으로 받는다(같은 거르기)
        with mock.patch.object(W.time, "sleep"), mock.patch.object(W, "gnews_paused", return_value=True), \
                mock.patch.object(W._S, "get", side_effect=[error, ok]) as get:
            got = K._safe(feed)
        self.assertEqual([x["title"] for x in got], ["Seoul stocks rise"])
        self.assertEqual(get.call_count, 2)
        self.assertIn("site%3Aen.yna.co.kr", get.call_args_list[1].args[0])
        reset()
        # 두 경로가 다 막히면 3초 뒤 한 번 더(두 경로 모두), 그래도 안 되면 직접 RSS의 오류를 그대로 보인다
        with mock.patch.object(W.time, "sleep"), mock.patch.object(W._S, "get", side_effect=error) as get:
            self.assertIs(K._safe(feed), error)
        self.assertEqual(get.call_count, 4)

    def test_krnews_rechecks_connection_failure_early_and_restores_normal_interval(self):
        from datetime import timedelta
        from unittest import mock

        import requests

        from terminal import krnews as K

        now = at("2026-12-15 02:34")
        ked, yonhap = (next(f for f in K.FEEDS if f[0] == name) for name in ("KED Global", "Yonhap"))
        ked_items = [{"source": "KED Global", "title": "Korean exports grow", "link": "ked", "published": now}]
        yonhap_items = [{"source": "Yonhap", "title": "Seoul stocks rise", "link": "yna", "published": now}]
        result = requests.ConnectionError("reset")

        with mock.patch.object(K, "_DATA", {"at": None, "items": [], "errors": []}), \
                mock.patch.dict(K._LAST, clear=True), \
                mock.patch.object(K, "_running", False), mock.patch.object(K, "FEEDS", [ked, yonhap]), \
                mock.patch.object(K, "_safe", side_effect=lambda f: result if f == ked else yonhap_items), \
                mock.patch.object(K, "threading") as threading:
            thread = threading.Thread
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
            K.refresh_soon(now)
            self.assertEqual(K.errors(), ["영문 한국 뉴스 KED Global: ConnectionError"])
            self.assertEqual([x["source"] for x in K.latest()["items"]], ["Yonhap"])
            K.refresh_soon(now + timedelta(minutes=9))
            self.assertEqual(thread.call_count, 1)

            result = ked_items
            recovered = now + timedelta(minutes=10)
            K.refresh_soon(recovered)
            self.assertEqual(K.errors(), [])
            self.assertEqual({x["source"] for x in K.latest()["items"]}, {"KED Global", "Yonhap"})
            K.refresh_soon(recovered + timedelta(minutes=29))
            self.assertEqual(thread.call_count, 2)
            K.refresh_soon(recovered + timedelta(minutes=30))
            self.assertEqual(thread.call_count, 3)

    def test_krnews_carries_last_good_items_through_a_short_outage(self):
        from datetime import timedelta
        from unittest import mock
        from xml.etree.ElementTree import ParseError

        from terminal import krnews as K

        now = at("2026-12-31 16:16")
        ked = next(f for f in K.FEEDS if f[0] == "KED Global")
        result = [{"source": "KED Global", "title": "Korean exports grow", "link": "ked", "published": now}]
        with mock.patch.object(K, "_DATA", {"at": None, "items": [], "errors": []}), mock.patch.dict(K._LAST, clear=True), \
                mock.patch.object(K, "FEEDS", [ked]), mock.patch.object(K, "_safe", side_effect=lambda f: result):
            self.assertFalse(K.refresh(now)["retry"])
            result = ParseError("no element found")
            for wait in (timedelta(minutes=30), K.CARRY):  # 메워도 10분마다 다시 받는다(retry), 메운 것이 3시간을 늘리지 않는다
                got = K.refresh(now + wait)
                self.assertEqual(([x["link"] for x in got["items"]], got["errors"], got["retry"]), (["ked"], [], True))
            got = K.refresh(now + K.CARRY + timedelta(minutes=1))
            self.assertEqual((got["errors"], got["retry"]), (["영문 한국 뉴스 KED Global: ParseError"], True))

    def test_english_html_for_search_engines(self):
        import re
        import server
        html = server.page_html("index.html", "en")
        self.assertIn('<html lang="en">', html)
        self.assertIn("<title>Worker&#x27;s Terminal — Korean Stocks in USD, Foreign Flows &amp; DART Filings</title>", html)
        self.assertRegex(html, r'<meta name="description" content="[^"]*KOSPI and KOSDAQ in USD[^"]*DART filings')
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', html)
        self.assertIn('<meta property="og:image" content="https://workersterminal.com/og-image.png">', html)
        self.assertIn('<link rel="canonical" href="https://workersterminal.com/?lang=en">', html)
        self.assertIn('hreflang="ko" href="https://workersterminal.com/?lang=ko"', html)
        self.assertIn('<h1 id="lpTitle" data-ko="한국·미국 주식, 한눈에.">Korean &amp; US stocks, at a glance.</h1>', html)
        plain = server.page_html("index.html")  # 언어 지정 없는 크롤러도 영어(화면 기본 언어와 같다)
        self.assertIn('<html lang="en">', plain)
        self.assertIn('<link rel="canonical" href="https://workersterminal.com/">', plain)
        self.assertNotIn(">한국·미국 주식, 한눈에.<", plain)
        ko = server.page_html("index.html", "ko")
        self.assertIn('<html lang="ko">', ko)
        self.assertIn("한국·미국 주식, 한눈에.", ko)
        self.assertIn('og:locale" content="ko_KR"', ko)
        self.assertIn('og:image" content="https://workersterminal.com/og-image.png"', ko)
        for name in sorted(server.EN_META):
            page = server.page_html(name, "en")
            self.assertIn('<html lang="en">', page, name)
            if name in ("etf.html", "discover.html", "groups.html", "community.html", "guide.html"):
                self.assertIn("Worker&#x27;s Terminal</title>", page, name)
                self.assertIn('summary_large_image', page, name)
            self.assertNotRegex(page, r'<meta (name="description"|property="og:(title|description)") content="[^"]*[가-힣]', name)
            # 자바스크립트를 안 돌리는 크롤러가 보는 본문 첫 문구도 영어(한국어 원문은 data-ko, 영문 짝이 있는 data-l="ko"는 그대로)
            body = re.sub(r'<script.*?</script>|<(\w+)[^>]*(data-l="ko"|lang="ko")[^>]*>.*?</\1>', '', page[page.index('<body'):], flags=re.S)
            self.assertEqual([x for x in re.findall(r'>([^<]*)<', body) if re.search('[가-힣]', x)], [], name)
            self.assertNotRegex(re.sub(r'data-ko[\w-]*="[^"]*"', '', body), r'(aria-label|title|placeholder)="[^"]*[가-힣]', name)
        self.assertIn('<h1 id="grTitle" data-ko="그룹 지도">Korean business groups</h1>', server.page_html("groups.html"))
        research = server.page_html("research.html", "en")
        self.assertIn("<title>Korea Research", research)
        self.assertIn('src="research.js?v=', research)
        self.assertIn("<title>Stocks on-chain", server.page_html("onchain.html", "en"))
        stock = server.page_html("stock.html", "en", "005930")
        self.assertIn('<link rel="canonical" href="https://workersterminal.com/stock.html?code=005930&amp;lang=en">', stock)

    def test_korean_choice_cookie_serves_korean_first_html(self):
        from fastapi.testclient import TestClient
        import server
        client = TestClient(server.app)
        plain = client.get("/")
        self.assertIn('<html lang="en">', plain.text)
        self.assertIn("Cookie", plain.headers["vary"])
        ko = client.get("/", cookies={"pt_lang": "ko"}).text
        self.assertIn('<html lang="ko">', ko)
        self.assertIn(">한국·미국 주식, 한눈에.<", ko)
        self.assertIn('<link rel="canonical" href="https://workersterminal.com/">', ko)  # 정식 주소는 쿠키와 상관없이 같다
        self.assertIn('<html lang="en">', client.get("/?lang=en", cookies={"pt_lang": "ko"}).text)  # 주소의 lang이 이긴다
        self.assertIn('<html lang="ko">', client.get("/research.html", cookies={"pt_lang": "ko"}).text)
        self.assertIn('<html lang="en">', client.get("/research.html", cookies={"pt_lang": "xx"}).text)
        # 쿠키가 아직 없는 사람: 기억한 언어와 HTML 언어가 다르면 i18n.js가 칠할 때까지 가린다(실패해도 1.5초 뒤 보임)
        self.assertIn("lang-swap", plain.text[:plain.text.index("</head>")])
        self.assertIn('pt_lang=', plain.text)
        self.assertNotIn("lang-swap", server.page_html("korean-stocks.html"))  # i18n.js가 없는 쪽은 가리지 않는다
        # 중국어: 영어 HTML을 주고(검색용 제목·설명은 영어), 화면이 번역표를 받아 바꾼다
        zh = client.get("/?lang=zh").text
        self.assertIn('<html lang="en">', zh)
        self.assertIn('<link rel="canonical" href="https://workersterminal.com/?lang=zh">', zh)
        self.assertRegex(zh, r'PT_ZH_SRC="i18n-zh\.js\?v=\w{10}"')
        self.assertIn('<html lang="en">', client.get("/", cookies={"pt_lang": "zh"}).text)

    def test_chinese_copy_table_is_valid(self):
        import json, subprocess
        import server
        web = server.WEB
        out = subprocess.run(["node", "-e", "global.window={};require(process.argv[1]);const z=window.PT_ZH,r=window.PT_ZH_RULES;"
                              "r.forEach(([s])=>new RegExp(s));console.log(JSON.stringify({n:Object.keys(z).length,rules:r.length,"
                              "empty:Object.entries(z).filter(([k,v])=>!k||typeof v!=='string'||!v.trim()).length,"
                              "hangul:Object.values(z).filter(v=>/[\uac00-\ud7a3]/.test(v)).length}))", str(web / "i18n-zh.js")],
                             capture_output=True, text=True, timeout=30)
        if out.returncode and "not found" in out.stderr:
            self.skipTest("node가 없다")
        info = json.loads(out.stdout)
        self.assertGreater(info["n"], 1500)
        self.assertGreater(info["rules"], 100)
        self.assertEqual((info["empty"], info["hangul"]), (0, 0))  # 빈 번역·한글이 섞인 번역 없음

    def test_adsense_is_off_until_configured_and_only_on_dashboard(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        import server
        client = TestClient(server.app)
        ads = Path(tempfile.mkdtemp()) / "ads.json"
        with patch.object(server, "ADS_FILE", ads):
            self.assertEqual(client.get("/ads.txt").status_code, 404)  # 파일 없음
            self.assertNotIn("adsense", server.page_html("index.html"))
            ads.write_text(json.dumps({"client": "ca-pub-12<script>", "slot": "1"}))
            self.assertNotIn("adsense", server.page_html("index.html"))  # 형식이 틀리면 꺼 둔다
            ads.write_text(json.dumps({"client": "ca-pub-1234567890123456", "slot": ""}))
            index = server.page_html("index.html")
            self.assertIn('<meta name="google-adsense-account" content="ca-pub-1234567890123456">', index)
            self.assertNotIn("PT_ADS", index)  # 광고 단위가 없으면 계정 확인용만
            self.assertEqual(client.get("/ads.txt").text, "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0\n")
            ads.write_text(json.dumps({"client": "ca-pub-1234567890123456", "slot": "9876543210"}))
            self.assertIn('"slot": "9876543210"', server.page_html("index.html", "ko"))
            self.assertNotIn("adsense", server.page_html("research.html"))
            self.assertNotIn("pagead2", server.page_html("index.html"))  # 스크립트는 ads.js가 칸이 보일 때만
        repo = json.loads((server.S.ROOT / "ads.json").read_text())  # 저장소 값은 비었거나 올바른 형식
        self.assertRegex(repo["client"], r"^(ca-pub-\d{16})?$")
        self.assertRegex(repo["slot"], r"^\d*$")

    def test_free_access_is_stated_for_people_and_crawlers(self):
        import server
        en = server.page_html("index.html")
        self.assertRegex(en, r'<meta name="description" content="A free [^"]*no sign-up required')
        self.assertIn("100% free · No sign-up or login required", en)
        ko = server.page_html("index.html", "ko")
        self.assertRegex(ko, r'<meta name="description" content="100% 무료·회원가입 없이')
        self.assertIn("100% 무료 · 회원가입·로그인 없이 바로 이용", ko)
        self.assertIn("100% 무료 · 가입·로그인 없이 모든 화면 이용", ko)  # 대시보드 머리말에도

    def test_sitemap_lists_every_language_of_public_pages(self):
        import re
        import server
        xml = (server.WEB / "sitemap.xml").read_text()
        locs = set(re.findall(r"<loc>([^<]+)</loc>", xml))
        for name in server.EN_META:
            if name == "stock.html":
                continue
            base = "https://workersterminal.com/" + ("" if name == "index.html" else name)
            self.assertLessEqual({base, base + "?lang=en", base + "?lang=ko"}, locs, name)

    def test_korean_stock_directory_and_sitemap_link_english_stock_pages(self):
        import json
        import re
        import server
        from unittest.mock import patch

        rows = [{"code": "005930", "name": "삼성전자", "name_en": "Samsung Electronics", "market": "KOSPI",
                 "cap": 4_000_000, "hold": 51.234},
                {"code": "196170", "name": "알테오젠", "name_en": None, "market": "KOSDAQ", "cap": 500, "hold": None}]
        market = {"macro": [{"key": "usdkrw", "value": 1400}]}
        with patch.object(server.RS, "snapshot", return_value={"through": "2026-12-16", "rows": rows}), \
                patch.dict(server.state, {"market": market}):
            page = server.page_html("korean-stocks.html")
            xml = server.stock_sitemap()
            stock = server.page_html("stock.html", "en", "005930")
        self.assertIn('<a href="stock.html?code=005930&amp;lang=en">Samsung Electronics</a>', page)
        self.assertIn("₩400.0tn · $285.7bn", page)
        self.assertIn("51.2%", page)
        self.assertIn("Market caps as of 2026-12-16", page)
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1])
        self.assertEqual(data["itemListElement"][0]["url"], "https://workersterminal.com/stock.html?code=005930&lang=en")
        self.assertNotIn("__STOCKS_", page)
        self.assertIn("<loc>https://workersterminal.com/stock.html?code=196170&amp;lang=en</loc>", xml)
        self.assertIn('hreflang="ko" href="https://workersterminal.com/stock.html?code=005930&amp;lang=ko"', xml)
        self.assertRegex(stock, r'<meta name="description" content="Samsung Electronics \(005930\) Korean stock: share price in won and US dollars')

        with patch.object(server.RS, "snapshot", return_value=None):
            self.assertIn("Directory unavailable.", server.page_html("korean-stocks.html"))

    def test_semiconductor_export_page_renders_latest_index_with_limits_and_source(self):
        import re
        import server
        from unittest.mock import patch

        life = {"semiconductor_exports": {"as_of": "2026-11", "change_pct": 270.5,
                                          "source": "한국은행 ECOS", "url": "https://ecos.bok.or.kr/"}}
        with patch.dict(server.state, {"life": life}):
            page = server.page_html("semiconductor-exports.html")
            self.assertIn("<html lang=\"en\">", page)
            self.assertIn("<title>Korea Semiconductor Exports: Latest Export Value Index Change", page)
            self.assertIn("Latest observation", page)
            self.assertIn(">2026-11</time>", page)
            self.assertIn(">+270.5%</strong>", page)
            self.assertIn("It is not export revenue in US dollars, shipment volume", page)
            self.assertIn("https://ecos.bok.or.kr/", page)
            body = re.sub(r"<[^>]+>", "", page[page.index("<body"):])
            self.assertNotRegex(body, r"[가-힣]")

            korean = server.page_html("semiconductor-exports.html", "ko")
            self.assertIn("<html lang=\"ko\">", korean)
            self.assertIn("한국 반도체 수출금액지수의 최신 변화는?", korean)
            self.assertIn(">+270.5%</strong>", korean)

        with patch.dict(server.state, {"life": None}):
            unavailable = server.page_html("semiconductor-exports.html")
        self.assertIn("Data unavailable.", unavailable)


class OnchainTest(unittest.TestCase):
    def test_api_uses_saved_market_fx_while_live_quotes_load(self):
        import json
        from unittest import mock
        import server

        with mock.patch.object(server, "state", {"market": None, "snap": {"macro": [{"key": "usdkrw", "value": 1319.4}]}}), \
                mock.patch.object(server.OC, "view", side_effect=lambda fx: {"usdkrw": fx}), \
                mock.patch.object(server.SP, "refresh_soon") as refresh, \
                mock.patch.object(server.OT, "view", return_value={}), \
                mock.patch.object(server.SP, "view", return_value={"status": "collecting", "events": []}):
            response = server.onchain_stocks()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.body), {"usdkrw": 1319.4, "spillover": {"status": "collecting", "events": []}, "trends": {}})
        refresh.assert_called_once_with()

    def test_onchain_trends_align_and_normalize_shared_hours(self):
        from terminal.onchain_trends import aligned_prices
        rows = aligned_prices({"BTC": [{"t": 0, "c": "100"}, {"t": 3600000, "c": "110"}, {"t": 7200000, "c": "120"}],
                               "xyz:SKHX": [{"t": 3600000, "c": "200"}, {"t": 7200000, "c": "180"}]})
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[1]["values"]["BTC"], (120 / 110 - 1) * 100)
        self.assertAlmostEqual(rows[1]["values"]["xyz:SKHX"], -10)
        self.assertEqual(aligned_prices({"BTC": [], "xyz:SKHX": [{"t": 0, "c": "100"}]}), [])

    def test_onchain_market_history_retains_only_recent_aggregate_samples(self):
        import tempfile
        from pathlib import Path
        from datetime import datetime, timedelta, timezone
        from unittest import mock
        from terminal import onchain_trends as OT
        now = datetime.now(timezone.utc)
        book = {"SKHX": {"markPx": "100", "openInterest": "20", "funding": "0.00001"}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(OT, "PATH", Path(tmp) / "history.json"), \
                mock.patch.object(OT.OC, "_contexts", return_value=book), \
                mock.patch.object(OT, "_prices", return_value=[]), \
                mock.patch.object(OT, "_cache", OT.S.TTLCache(1)):
            OT.record(now - timedelta(hours=49))
            OT.record(now)
            rows = OT.view()["market_history"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["markets"]["SKHX"]["oi_usd"], 2000)
            self.assertNotIn("wallet", repr(rows))

    def test_onchain_missing_market_keeps_last_hourly_chart(self):
        from unittest import mock
        from terminal import onchain_trends as OT
        cache = OT.S.TTLCache(1)
        cache.put("hourly", [{"at": "kept"}])
        cache._d["hourly"] = (0, cache._d["hourly"][1])  # 15분이 지나 다시 읽을 때

        def candles(body):
            if body["req"]["coin"] == "ETH":
                raise OSError("down")
            return [{"t": 0, "c": "1"}]
        with mock.patch.object(OT.OC, "_post", side_effect=candles), mock.patch.object(OT, "_cache", cache), \
                mock.patch.object(OT, "_read", return_value=[]):
            self.assertEqual(OT.view()["prices"], [{"at": "kept"}])
        self.assertEqual(cache._d["hourly"][0], 0)  # 빈 차트로 덮지 않았다

    def test_spillover_shock_threshold_and_freshness(self):
        from terminal import spillover as SP
        start, minute = 1_800_000_000_000, 60_000
        prices = [(start + i * minute, 100.0 if i < 16 else 96.9) for i in range(18)]
        shock = SP.detect_shocks(prices, start + 18 * minute)
        self.assertEqual(shock, [{"at": start + 16 * minute, "change_pct": -3.1}])
        self.assertEqual(SP.detect_shocks([(t, 100 if i < 16 else 97.1)
                                          for i, (t, _) in enumerate(prices)], start + 16 * minute), [])
        self.assertEqual(SP.detect_shocks(prices, start + 31 * minute), [])

    def test_spillover_deduplicates_one_crossing_but_keeps_later_shocks(self):
        from datetime import datetime, timezone
        from terminal import spillover as SP
        original = SP._events
        SP._events = []
        at = 1_800_000_000_000
        try:
            SP._add_shocks({"BTC": {"at": at, "change_pct": -3.2}},
                           datetime.fromtimestamp(at / 1000, timezone.utc))
            SP._add_shocks({"BTC": {"at": at, "change_pct": -3.2}},
                           datetime.fromtimestamp(at / 1000, timezone.utc))
            self.assertEqual(len(SP._events), 1)
            later = at + 30 * 60 * 1000
            SP._add_shocks({"BTC": {"at": later, "change_pct": -3.5}},
                           datetime.fromtimestamp(later / 1000, timezone.utc))
            self.assertEqual(len(SP._events), 2)
        finally:
            SP._events = original

    def test_spillover_suppresses_small_cohorts_and_returns_only_aggregates(self):
        from terminal import spillover as SP
        before, after = {"positions": {}}, {"positions": {}}
        for i in range(10):
            address = f"0x{i:040x}"
            before["positions"][address] = {"xyz:SKHX": 10.0, **({"BTC": 1.0} if i < 5 else {})}
            after["positions"][address] = {"xyz:SKHX": 8.0}
        result = SP._cohorts(before, after)
        skhx = result[0]
        self.assertEqual(skhx["crypto_long"], {"ready": True, "accounts": 5, "median_change_pct": -20.0})
        self.assertEqual(skhx["no_crypto_long"], {"ready": True, "accounts": 5, "median_change_pct": -20.0})
        selected = list(before["positions"].items())
        keep = dict(selected[:4] + selected[5:9])
        before["positions"] = keep
        after["positions"] = {address: after["positions"][address] for address in keep}
        suppressed = SP._cohorts(before, after)[0]
        self.assertEqual(suppressed["crypto_long"], {"ready": False})
        self.assertEqual(suppressed["no_crypto_long"], {"ready": False})
        self.assertNotIn("0x", repr(result))

    def test_view_sums_venues_and_compares_with_krx_close(self):
        from unittest import mock
        from terminal import onchain as OC

        def ctx(mark, oi, funding, prev):
            return {"markPx": str(mark), "openInterest": str(oi), "funding": str(funding), "dayNtlVlm": "1000", "prevDayPx": str(prev)}

        books = {
            "xyz": {"SMSN": ctx(141.15, 1000, -0.00003, 140), "SKHX": ctx(955.75, 100, 0.00003, 950),
                    "NVDA": ctx(130, 10, 0.000007, 131), "KR200": ctx(753.6, 20, 0.00000625, 774)},
            "io": {"SKHX": ctx(956, 50, 0.0, 950)},
        }

        def post(body):
            if body["type"] == "candleSnapshot":
                return [{"c": "1"}, {"c": "2"}]
            names = books[body["dex"]]
            return [{"universe": [{"name": f"{body['dex']}:{n}"} for n in names]}, list(names.values())]

        quotes = {"005930": {"price": 186200, "status": "CLOSE", "as_of": "x"}, "000660": {"price": 1261000, "status": "CLOSE", "as_of": "x"}}
        index = mock.Mock(return_value={"value": 786.79, "status": "CLOSE", "as_of": "2026-12-30T20:15:00+09:00"})
        with mock.patch.object(OC, "_post", post), mock.patch.object(OC.WL, "quote", lambda code: quotes.get(code)), \
                mock.patch.object(OC.S, "kr_index", index), mock.patch.object(OC, "_C", OC.S.TTLCache(64)):
            got = OC.view(1319.4)
            index.side_effect = ValueError("naver")
            OC._C.clear()
            failed = {r["symbol"]: r for r in OC.view(None)["korea"]}
        kr = {r["symbol"]: r for r in got["korea"]}
        self.assertEqual(list(kr), ["KR200", "SKHX", "SMSN"])  # 상장 안 된 종목은 뺀다
        # 코스피200은 환율 없이 지수 포인트끼리 비교한다. 지수를 못 받으면 비교만 빠진다
        self.assertAlmostEqual(kr["KR200"]["gap_pct"], (753.6 / 786.79 - 1) * 100)
        self.assertEqual((kr["KR200"]["krx_close"], kr["KR200"]["krx_as_of"]), (786.79, "2026-12-30T20:15:00+09:00"))
        self.assertFalse({"krw", "code"} & kr["KR200"].keys())
        self.assertEqual(failed["KR200"]["price"], 753.6)
        self.assertNotIn("gap_pct", failed["KR200"])
        self.assertEqual((failed["SMSN"]["krx_close"], "gap_pct" in failed["SMSN"]), (186200, False))  # 환율이 없으면 원화로 못 바꾼다
        self.assertAlmostEqual(kr["SKHX"]["oi_usd"], 955.75 * 100 + 956 * 50)
        self.assertEqual(kr["SKHX"]["venues"], ["xyz", "io"])
        self.assertEqual(kr["SKHX"]["bias"], "long")
        self.assertEqual(kr["SMSN"]["bias"], "short")
        self.assertAlmostEqual(kr["SMSN"]["gap_pct"], (141.15 * 1319.4 / 186200 - 1) * 100)
        self.assertEqual([r["symbol"] for r in got["us"]], ["NVDA"])
        self.assertEqual(got["us"][0]["bias"], "neutral")
        self.assertEqual(got["us"][0]["spark"], [1.0, 2.0])


class ReviewFixTest(unittest.TestCase):
    """2026-12-01 코드 점검에서 나온 문제들."""

    def test_groups_fall_back_to_last_year_quarterly_and_keep_old(self):
        from datetime import date
        from unittest import mock
        from terminal import groups as G
        asked = []

        class R:
            def __init__(self, d): self.d = d
            def json(self): return self.d

        def dart(path, **p):
            asked.append((p["bsns_year"], p["reprt_code"]))
            ok = (p["bsns_year"], p["reprt_code"]) == ("2026", "11014")
            return R({"status": "000" if ok else "013", "list": [{"nm": "계", "stock_knd": "보통주", "trmend_posesn_stock_qota_rt": "20.0"}] if ok else []})
        with mock.patch.object(G.EARN, "_dart", side_effect=dart):
            rows, rep = G._latest("x", date(2027, 1, 10))  # 1월: 올해 보고서도 지난해 사업보고서도 아직 없다
        self.assertEqual(rep, "2026-11014")
        self.assertEqual(asked[:4], [("2027", "11014"), ("2027", "11012"), ("2027", "11013"), ("2026", "11011")])
        saved = G._DATA
        try:
            G._DATA = {"holders": {"005930": {"firms": [{"code": "032830", "pct": 8.51}], "related": 19.69, "report": "2026-11014"}}}
            with mock.patch.dict("os.environ", {"DART_KEY": "k"}), \
                 mock.patch.object(G, "corp_codes", return_value={"005930": {"corp_code": "1", "corp_name": "삼성전자"}}), \
                 mock.patch.object(G, "_latest", return_value=([], "")):
                d = G.refresh(at("2027-01-10 10:00"))
            self.assertEqual(d["holders"]["005930"]["related"], 19.69)  # 못 찾았으면 지난번 지분을 지우지 않는다
        finally:
            G._DATA = saved

    def test_usd_view_needs_same_day(self):
        from terminal import foreign as F
        days = [f"2026-11-{d:02d}" for d in range(1, 13)]
        kospi = {"key": "KOSPI", "name": "코스피", "change_pct": 1.0, "as_of": "2026-11-12T16:15:00+09:00", "spark": [100.0] * 12, "days": days}
        usd = {"key": "usdkrw", "value": 1400.0, "change_pct": 0.5, "as_of": "2026-11-13T09:00:00+09:00", "spark": [1300.0] * 11 + [1400.0],
               "days": days[1:] + ["2026-11-13"]}
        self.assertIsNone(F.usd_view({"indices": [kospi], "macro": [usd]}))   # 지수는 12일, 환율은 13일 → 오늘 칸은 섞지 않는다
        self.assertEqual(F._window(kospi, usd)["fx"], 0.0)                    # 1개월은 지수 마지막 날(12일)의 환율로 맞춘다(13일 1400이 아니라)
        self.assertIsNone(F._window(kospi, {**usd, "days": days[1:-1] + ["2026-11-13", "2026-11-14"]}))  # 그날 환율이 없으면 빼고

    def test_correction_replaces_earlier_filing_of_another_day(self):
        from terminal import filings as FL
        items = {v["rcept_no"]: v for v in (
            {"rcept_no": "20261128000001", "code": "005490", "title": "주요사항보고서(자기주식취득결정)", "date": "20261128"},
            {"rcept_no": "20261127000001", "code": "010140", "title": "단일판매ㆍ공급계약체결", "date": "20261127"},
            {"rcept_no": "20261128000009", "code": "010140", "title": "단일판매ㆍ공급계약체결", "date": "20261128"})}
        fresh = [{"rcept_no": "20261201000001", "code": "005490", "title": "[기재정정]주요사항보고서(자기주식취득결정)", "corrected": True,
                  "base": "주요사항보고서(자기주식취득결정)"}]
        items[fresh[0]["rcept_no"]] = fresh[0]
        FL.drop_corrected(items, fresh)
        self.assertEqual(sorted(items), ["20261127000001", "20261128000009", "20261201000001"])  # 정정 전 것만 빠지고 다른 계약 둘은 그대로

    def test_us_rates_without_fed_policy_goes_to_partial(self):
        from terminal import build
        self.assertEqual(build._us_rates_keys({"policy": None, "items": [1]}), {"us_rates": None, "us_rates_partial": {"policy": None, "items": [1]}})
        self.assertEqual(build._us_rates_keys({"policy": {"low": 3.75}}), {"us_rates": {"policy": {"low": 3.75}}})
        self.assertEqual(build._us_rates_keys(None), {"us_rates": None})


class PredictionMarketTest(unittest.TestCase):
    NOW = datetime.fromisoformat("2026-12-09T03:00:00+00:00")

    @staticmethod
    def mk(ticker, bid, ask, close="2026-12-09T18:59:00Z", status="active", **kw):
        return {"ticker": ticker, "yes_bid_dollars": bid, "yes_ask_dollars": ask, "close_time": close, "status": status, **kw}

    def test_fomc_picks_next_live_meeting_and_flags_thin_quotes(self):
        from terminal import predict as P
        past = {"event_ticker": "KXFEDDECISION-26OCT", "markets": [self.mk("KXFEDDECISION-26OCT-H0", "0.5", "0.6", close="2026-10-28T17:59:00Z")]}
        later = {"event_ticker": "KXFEDDECISION-27JAN", "markets": [self.mk("KXFEDDECISION-27JAN-H0", "0.4", "0.5", close="2027-01-27T18:59:00Z")]}
        nxt = {"event_ticker": "KXFEDDECISION-26DEC", "strike_date": "2026-12-09T19:00:00Z", "markets": [
            self.mk("KXFEDDECISION-26DEC-H25", "0.98", "0.99", previous_yes_bid_dollars="0.96", previous_yes_ask_dollars="0.97"),
            self.mk("KXFEDDECISION-26DEC-H0", "0.01", "0.02"),
            self.mk("KXFEDDECISION-26DEC-C25", "0.00", "0.30")]}
        r = P.fomc_from([later, past, nxt], self.NOW)
        self.assertEqual(r["event"], "KXFEDDECISION-26DEC")
        self.assertEqual([o["key"] for o in r["outcomes"]], ["H25", "H0", "C25"])  # 인상 → 동결 → 인하 순
        self.assertEqual((r["outcomes"][0]["prob"], r["outcomes"][0]["change"], r["top"]), (0.985, 2.0, "H25"))
        self.assertIsNone(r["outcomes"][2]["prob"])  # 호가 차 30센트 → 거래 부족

    def test_cpi_turns_overlapping_thresholds_into_buckets(self):
        from terminal import predict as P
        ev = {"event_ticker": "KXCPIYOY-26NOV", "markets": [
            self.mk(f"KXCPIYOY-26NOV-T{s}", b, a, close="2026-12-10T13:29:00Z", floor_strike=s)
            for s, b, a in [(3.5, "0.90", "0.91"), (3.6, "0.66", "0.67"), (3.7, "0.20", "0.21"), (3.8, "0.02", "0.03"), (3.9, "0.00", "0.50")]]}
        r = P.cpi_from([ev], self.NOW)
        self.assertEqual((r["month"], r["median"]), ("2026-11", 3.7))
        self.assertEqual(r["buckets"], [{"value": 3.6, "prob": 0.24}, {"value": 3.7, "prob": 0.46}, {"value": 3.8, "prob": 0.18}])

