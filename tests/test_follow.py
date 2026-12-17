"""내 종목 점검표(terminal/follow.py): 계산·전날 비교·저장·알림·API. 네트워크 없이(재료는 가짜로 만든다)."""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from terminal import follow as FW
from terminal.sources import KST
from tests.test_community import CommunityCase, ORIGIN


def bars(closes, start=date(2026, 1, 2), volume=100):
    out, d = [], start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append({"date": d.strftime("%Y%m%d"), "close": float(c), "volume": volume})
        d += timedelta(days=1)
    return out


def raw(code="005930", closes=None, target=100.0, recomm=4.0, quarter="202609", news=(), filings=(), flows=None, bench_closes=None):
    closes = closes or [100 + i * 0.5 for i in range(200)]
    b = bars(closes)
    periods = [{"key": k, "title": k[:4] + "." + k[4:], "estimate": False} for k in ("202509", "202512", "202603", "202606", quarter)]
    rows = {"매출액": {"202509": 100.0, quarter: 120.0}, "영업이익": {"202509": 10.0, quarter: 15.0}}
    return {"code": code, "nation": "KOR" if code.isdigit() else "USA", "name": "삼성전자", "name_en": "Samsung Electronics",
            "url": "https://m.stock.naver.com/domestic/stock/005930/total", "bench_key": "KOSPI", "prices": b,
            "bench": bars(bench_closes or [100] * len(closes)),
            "fund": {"periods": periods, "rows": rows, "consensus": {"target": target, "recomm": recomm, "high": None, "low": None},
                     "flows": flows or []},
            "news": list(news), "filings": list(filings), "errors": []}


NOW = datetime(2026, 12, 17, 16, 30, tzinfo=KST)


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        FW._init.cache_clear()
        p = patch.object(FW, "DB", Path(self.tmp.name) / "follow.sqlite3")
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(FW._init.cache_clear)


class CalcTest(unittest.TestCase):
    def test_trend_uptrend_and_new_high(self):
        t = FW.trend(bars([100 + i for i in range(200)]))
        self.assertTrue(t["above20"] and t["above60"] and t["above120"])
        self.assertEqual(t["streak120"], 81)  # 120일선을 셀 수 있는 첫날부터 쭉 위
        self.assertAlmostEqual(t["from_high"], 0)
        self.assertTrue(t["new_high"])
        self.assertFalse(t["new_low"])

    def test_trend_short_history_has_no_long_averages(self):
        t = FW.trend(bars([10] * 30))
        self.assertIsNone(t["ma60"])
        self.assertIsNone(t["above120"])
        self.assertIsNone(t["streak120"])

    def test_momentum_relative_and_flows(self):
        m = FW.momentum(bars([100] * 20 + [110]), bars([100] * 20 + [105]),
                        [{"foreign": 1000, "organ": -2000, "close": 10000}] * 5)
        self.assertAlmostEqual(m["ret20"], 10)
        self.assertAlmostEqual(m["rel20"], 5)
        self.assertEqual(m["foreign5"], 0.5)   # 1000주 × 1만 원 × 5일 = 5천만 원 = 0.5억
        self.assertEqual(m["organ5"], -1.0)

    def test_fundamentals_year_over_year(self):
        f = FW.fundamentals(raw()["fund"])
        self.assertEqual(f["quarter"]["key"], "202609")
        self.assertAlmostEqual(f["quarter"]["revenue_yoy"], 20)
        self.assertAlmostEqual(f["quarter"]["profit_yoy"], 50)

    def test_first_check_has_facts_but_no_comparison(self):
        c = FW.build_check(raw(), NOW)
        s = FW.compare(c, None)
        self.assertEqual({v["status"] for v in s.values()}, {"first"})
        self.assertEqual(FW.overall(s), "first")
        facts = FW.facts(c)
        self.assertIn("20일선 위 · 60일선 위 · 120일선 위", facts["trend"][0]["ko"])
        self.assertTrue(any("목표가 평균 100원" in f["ko"] for f in facts["fundamentals"]))
        self.assertTrue(any("매출 +20.0%" in f["ko"] for f in facts["fundamentals"]))

    def test_compare_flags_changes_and_big_changes(self):
        prev = FW.build_check(raw(target=100), NOW - timedelta(days=1))
        closes = [100 + i * 0.5 for i in range(199)] + [80]  # 마지막 날 급락: 20·60·120일선 아래로
        cur = FW.build_check(raw(closes=closes, target=106, recomm=3.7, quarter="202612"), NOW)
        s = FW.compare(cur, prev)
        self.assertEqual(s["trend"]["status"], "check")  # 120일선 이탈은 큰 변화
        notes = [n["ko"] for n in s["trend"]["notes"]]
        self.assertIn("120일선 아래로 내려감", notes)
        self.assertIn("20일선 아래로 내려감", notes)
        self.assertEqual(s["fundamentals"]["status"], "check")  # 목표가 평균 +6%
        fnotes = " | ".join(n["ko"] for n in s["fundamentals"]["notes"])
        self.assertIn("새 분기 실적 반영", fnotes)
        self.assertIn("목표가 평균 100원 → 106원 (+6.0%)", fnotes)
        self.assertIn("투자의견 평균 4.00 → 3.70", fnotes)
        self.assertEqual(FW.overall(s), "check")

    def test_small_target_change_is_only_changed_and_tiny_is_same(self):
        prev = FW.build_check(raw(target=100), NOW - timedelta(days=1))
        s = FW.compare(FW.build_check(raw(target=102), NOW), prev)
        self.assertEqual(s["fundamentals"]["status"], "changed")
        s = FW.compare(FW.build_check(raw(target=100.5), NOW), prev)
        self.assertEqual(s["fundamentals"]["status"], "same")
        self.assertEqual(FW.overall(s), "same")

    def test_news_new_items_and_important_filings(self):
        old = {"kind": "news", "title": "어제 기사", "url": "https://n/1", "at": "2026-12-16T09:00:00+09:00"}
        prev = FW.build_check(raw(news=[old]), datetime(2026, 12, 16, 16, 30, tzinfo=KST))
        new = {"kind": "news", "title": "오늘 기사", "url": "https://n/2", "at": "2026-12-17T10:00:00+09:00"}
        filing = {"kind": "filing", "type": "raise", "label": "자금 조달", "label_en": "Capital raise",
                  "title": "유상증자결정", "url": "https://dart/1", "at": "2026-12-17T18:00:00+09:00"}
        cur = FW.build_check(raw(news=[old, new]), NOW)
        s = FW.compare(cur, prev)
        self.assertEqual(s["news"]["status"], "changed")
        self.assertEqual([x["title"] for x in cur["new_items"]], ["오늘 기사"])
        cur = FW.build_check(raw(news=[old, new], filings=[filing]), NOW)
        s = FW.compare(cur, prev)
        self.assertEqual(s["news"]["status"], "check")
        self.assertIn("공시: 자금 조달 — 유상증자결정", [n["ko"] for n in s["news"]["notes"]])

    def test_split_adjusts_earlier_prices(self):
        b = FW.adjust_splits(bars([200, 202, 204, 102, 103]))  # 2:1 액면분할
        self.assertEqual([x["close"] for x in b], [100, 101, 102, 102, 103])
        self.assertEqual(b[0]["volume"], 200)
        self.assertEqual([x["close"] for x in FW.adjust_splits(bars([100, 129, 100]))], [100, 129, 100])  # 제한폭 안은 그대로

    def test_duplicate_titles_shown_once(self):
        x = {"kind": "news", "title": "TSMC, 텍사스 공장", "url": "https://n/1", "at": "2026-12-17T01:00:00+09:00"}
        c = FW.build_check(raw(news=[x, {**x, "url": "https://n/2", "title": "TSMC 텍사스 공장"}]), NOW)
        self.assertEqual(len(c["items"]), 1)

    def test_us_money_format(self):
        c = FW.build_check({**raw(code="AAPL.O"), "bench_key": ".INX"}, NOW)
        facts = FW.facts(c)
        self.assertTrue(any("$100.00" in f["ko"] for f in facts["fundamentals"]))
        self.assertIn("S&P 500", facts["momentum"][0]["ko"])

    def test_due_times(self):
        with patch.object(FW, "connection") as conn:
            conn.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
            self.assertFalse(FW.due(datetime(2026, 12, 17, 16, 0, tzinfo=KST), "KOR"))   # 아직 이르다
            self.assertTrue(FW.due(datetime(2026, 12, 17, 16, 25, tzinfo=KST), "KOR"))
            self.assertFalse(FW.due(datetime(2026, 12, 19, 17, 0, tzinfo=KST), "KOR"))   # 토요일
            self.assertTrue(FW.due(datetime(2026, 12, 19, 8, 0, tzinfo=KST), "USA"))     # 토요일 아침 = 미국 금요일 장
            self.assertFalse(FW.due(datetime(2026, 12, 21, 8, 0, tzinfo=KST), "USA"))    # 월요일 아침엔 새 미국 장 없음


class RunTest(TempDB):
    def add(self, member, code, thesis=""):
        with FW.connection(write=True) as db:
            db.execute("INSERT INTO holdings(member,code,name,nation,thesis,created) VALUES(?,?,?,?,?,0)",
                       (member, code, "삼성전자", "KOR", thesis))

    def test_run_stores_compares_and_flags_unread(self):
        self.add(1, "005930")
        day1 = raw(closes=[100 + i * 0.5 for i in range(199)])
        FW.run_code("005930", NOW - timedelta(days=1), fetch=lambda c, n: day1)
        with FW.connection() as db:
            view = FW._view(db.execute("SELECT * FROM holdings").fetchone(), db)
        self.assertEqual(view["check"]["status"], "first")
        self.assertFalse(view["unread"])  # 첫 점검은 알림이 아니다
        day2 = raw(closes=[100 + i * 0.5 for i in range(199)] + [80], target=110)
        FW.run_code("005930", NOW, fetch=lambda c, n: day2)
        with FW.connection() as db:
            view = FW._view(db.execute("SELECT * FROM holdings").fetchone(), db)
        self.assertEqual(view["check"]["status"], "check")
        self.assertEqual(view["check"]["prev_date"], day1["prices"][-1]["date"])
        self.assertTrue(view["unread"])
        # 같은 거래일을 다시 점검해도 비교 기준은 그 전 거래일이다(덮어쓰기)
        FW.run_code("005930", NOW, fetch=lambda c, n: day2)
        with FW.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM checks").fetchone()[0], 2)

    def test_thesis_checked_once_per_code_and_day(self):
        self.add(1, "005930", "HBM 수요 증가")
        self.add(2, "005930", "HBM  수요 증가")  # 띄어쓰기만 다르면 같은 이유
        item = {"kind": "news", "title": "HBM 공급 계약", "url": "https://n/9", "at": "2026-12-17T10:00:00+09:00", "source": "연합"}
        got = FW.ThesisCheck(related=True, items=[1], note_ko="HBM 공급 계약 체결 기사", note_en="HBM supply deal")
        with patch.object(FW.AI, "enabled", return_value=True), patch.object(FW.AI, "structured", return_value=got) as ai:
            FW.run_code("005930", NOW, fetch=lambda c, n: raw(news=[item]))
            FW.run_code("005930", NOW, fetch=lambda c, n: raw(news=[item]))
        self.assertEqual(ai.call_count, 1)
        self.assertIn("투자 판단(사라·팔아라·유지하라·좋다·나쁘다)은 쓰지 마라", ai.call_args[0][0])
        with FW.connection() as db:
            view = FW._view(db.execute("SELECT * FROM holdings WHERE member=1").fetchone(), db)
        self.assertTrue(view["thesis_check"]["related"])
        self.assertEqual(view["thesis_check"]["items"][0]["url"], "https://n/9")
        self.assertTrue(view["unread"])  # 첫 점검이어도 산 이유 관련 소식은 알린다

    def view(self, member=1):
        with FW.connection() as db:
            return FW._view(db.execute("SELECT * FROM holdings WHERE member=?", (member,)).fetchone(), db)

    def test_us_news_with_shared_url_still_counts_as_new(self):
        # 네이버 해외 뉴스는 기사마다 같은 종목 페이지 URL을 준다
        url = "https://m.stock.naver.com/worldstock/stock/AAPL.O/total"
        old = {"kind": "news", "title": "어제 기사", "url": url, "at": "2026-12-16T09:00:00+09:00"}
        new = {"kind": "news", "title": "오늘 기사", "url": url, "at": "2026-12-17T09:00:00+09:00"}
        got = FW._new_items({"items": [new, old]}, {"items": [old], "at": "2026-12-16T16:30:00+09:00"})
        self.assertEqual([x["title"] for x in got], ["오늘 기사"])

    def test_missed_alert_stays_until_read(self):
        """월요일 '확인 필요'를 못 보고 화요일이 '그대로'여도 알림은 남는다. 읽으면 사라진다."""
        self.add(1, "005930")
        base = [100 + i * 0.5 for i in range(198)]
        FW.run_code("005930", NOW - timedelta(days=2), fetch=lambda c, n: raw(closes=base))
        FW.run_code("005930", NOW - timedelta(days=1), fetch=lambda c, n: raw(closes=base + [80]))  # 추세 '확인 필요'
        FW.run_code("005930", NOW, fetch=lambda c, n: raw(closes=base + [80, 80]))  # 그대로
        v = self.view()
        self.assertEqual(v["check"]["status"], "same")
        self.assertTrue(v["unread"])
        self.assertGreater(v["changes"], 0)
        self.assertEqual(len(v["missed"]), 1)
        with FW.connection(write=True) as db:
            db.execute("UPDATE holdings SET seen=?", (FW.latest_check(db, "005930")["at"],))
        self.assertEqual((self.view()["unread"], self.view()["missed"]), (False, []))

    def test_same_day_rerun_keeps_read_unless_something_new(self):
        """휴장일 다시 점검: 바뀐 게 없으면 읽음 그대로, 중요 공시가 새로 나오면 다시 알린다."""
        self.add(1, "005930")
        base = [100 + i * 0.5 for i in range(199)]
        FW.run_code("005930", NOW - timedelta(days=1), fetch=lambda c, n: raw(closes=base))
        FW.run_code("005930", NOW, fetch=lambda c, n: raw(closes=base + [80]))
        with FW.connection(write=True) as db:
            db.execute("UPDATE holdings SET seen=?", (FW.latest_check(db, "005930")["at"],))
        FW.run_code("005930", NOW + timedelta(days=1), fetch=lambda c, n: raw(closes=base + [80]))  # 휴장일, 같은 일봉
        self.assertFalse(self.view()["unread"])
        filing = {"kind": "filing", "title": "최대주주변경", "label": "최대주주 변경", "label_en": "Change of control", "type": "control",
                  "url": "https://dart/1", "at": "2026-12-18T18:00:00+09:00", "source": "DART"}
        FW.run_code("005930", NOW + timedelta(days=1, hours=1), fetch=lambda c, n: raw(closes=base + [80], filings=[filing]))
        self.assertTrue(self.view()["unread"])

    def test_old_thesis_hit_does_not_alert_again(self):
        self.add(1, "005930", "HBM")
        FW.run_code("005930", NOW - timedelta(days=1), fetch=lambda c, n: raw())
        with FW.connection(write=True) as db:
            day1 = FW.latest_check(db, "005930")
            db.execute("INSERT INTO theses(code,key,date,body) VALUES(?,?,?,?)",
                       ("005930", FW.thesis_key("HBM"), day1["date"], '{"related": true, "note": {"ko": "x"}, "items": []}'))
            db.execute("UPDATE holdings SET seen=?", (day1["at"],))
        FW.run_code("005930", NOW, fetch=lambda c, n: raw(closes=[100 + i * 0.5 for i in range(201)]))  # 다음 날, 새 소식 없음
        v = self.view()
        self.assertIsNone(v["thesis_check"])
        self.assertFalse(v["unread"])

    def test_thesis_ai_has_a_daily_cap(self):
        self.add(1, "005930", "HBM 수요")
        self.add(2, "005930", "파운드리 수주")
        self.add(3, "005930", "배당 확대")
        item = {"kind": "news", "title": "HBM 공급 계약", "url": "https://n/9", "at": "2026-12-17T10:00:00+09:00", "source": "연합"}
        got = FW.ThesisCheck(related=False, items=[], note_ko="", note_en="")
        with patch.object(FW, "AI_MAX_PER_DAY", 2), patch.dict(FW._ai_used, {"day": "", "n": 0}), \
                patch.object(FW.AI, "enabled", return_value=True), patch.object(FW.AI, "structured", return_value=got) as ai:
            FW.run_code("005930", NOW, fetch=lambda c, n: raw(news=[item]))
        self.assertEqual(ai.call_count, 2)

    def test_run_market_only_codes_of_that_market(self):
        self.add(1, "005930")
        with FW.connection(write=True) as db:
            db.execute("INSERT INTO holdings(member,code,name,nation,created) VALUES(1,'AAPL.O','애플','USA',0)")
        seen = []
        FW.run_market("USA", NOW, fetch=lambda c, n: seen.append(c) or {**raw(code=c), "bench_key": ".INX"})
        self.assertEqual(seen, ["AAPL.O"])
        with FW.connection() as db:
            self.assertEqual(db.execute("SELECT day FROM runs WHERE market='USA'").fetchone()[0], "2026-12-17")


class WeightTest(unittest.TestCase):
    def test_normalize_sums_to_100(self):
        self.assertEqual(FW.normalize({"trend": 1, "momentum": 1, "fundamentals": 1, "news": 1}), FW.DEFAULT_WEIGHTS)
        w = FW.normalize({"trend": 1, "momentum": 1, "fundamentals": 1, "news": 0})
        self.assertEqual(sum(w.values()), 100)
        self.assertEqual(sorted(w.values()), [0, 33, 33, 34])
        with self.assertRaises(ValueError):
            FW.normalize({"trend": 0})

    def test_change_score(self):
        secs = {"trend": {"status": "check"}, "news": {"status": "changed"}, "momentum": {"status": "same"}}
        self.assertEqual(FW.change_score(secs, FW.DEFAULT_WEIGHTS), 38)
        self.assertEqual(FW.change_score(secs, {"trend": 100, "momentum": 0, "fundamentals": 0, "news": 0}), 100)
        self.assertEqual(FW.change_score({"trend": {"status": "first"}}, FW.DEFAULT_WEIGHTS), 0)

    def test_check_always_alerts_changed_follows_weights(self):
        low = {"trend": 4, "momentum": 4, "fundamentals": 46, "news": 46}
        changed = {"trend": {"status": "changed", "notes": [{"ko": "a"}]}}
        check = {"trend": {"status": "check", "notes": [{"ko": "a"}, {"ko": "b"}]}}
        self.assertTrue(FW.alerting(changed, FW.DEFAULT_WEIGHTS))
        self.assertFalse(FW.alerting(changed, low))
        self.assertTrue(FW.alerting(check, low))
        self.assertTrue(FW.alerting({}, low, related=True))
        self.assertEqual(FW.badge_count(check, {**low, "trend": 0}), 2)
        self.assertEqual(FW.badge_count(changed, {**low, "trend": 0}), 0)
        self.assertEqual(FW.badge_count(changed, low, related=True), 2)


class ApiTest(CommunityCase):
    def setUp(self):
        super().setUp()
        self.ftmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.ftmp.cleanup)
        FW._init.cache_clear()
        for p in (patch.object(FW, "DB", Path(self.ftmp.name) / "follow.sqlite3"),
                  patch.dict("os.environ", {"FOLLOW_ENABLED": "1"}),
                  patch.object(FW, "check_soon"),
                  patch.object(FW.WL, "quote", side_effect=lambda c: {"name": {"005930": "삼성전자", "AAPL.O": "애플"}.get(c)})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(FW._init.cache_clear)

    def backdate(self, days=3):
        """테스트 점검 시각(NOW)이 실제 시계보다 앞이라, 등록 시각을 그보다 앞으로 당긴다."""
        with FW.connection(write=True) as db:
            db.execute("UPDATE holdings SET created=?", (int((NOW - timedelta(days=days)).timestamp()),))

    def test_disabled_feature_is_404_everywhere(self):
        with patch.dict("os.environ", {"FOLLOW_ENABLED": "0"}):
            self.assertEqual(self.client.get("/api/community/follow").status_code, 404)
            self.assertEqual(self.client.get("/api/community/follow/alerts").status_code, 404)
            self.assertEqual(self.client.get("/follow.html").status_code, 404)

    def test_sign_in_required(self):
        self.assertEqual(self.client.get("/api/community/follow").status_code, 401)
        self.assertEqual(self.post("/api/community/follow/holdings", {"code": "005930"}).status_code, 401)

    def test_add_list_edit_seen_remove(self):
        self.sign_in()
        r = self.post("/api/community/follow/holdings", {"code": "005930", "thesis": "  HBM   수요 "})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["checking"])
        self.assertEqual(self.post("/api/community/follow/holdings", {"code": "005930"}).json()["detail"], "already_following")
        self.assertEqual(self.post("/api/community/follow/holdings", {"code": "AAPL.O"}).status_code, 200)
        self.assertEqual(self.post("/api/community/follow/holdings", {"code": "!!"}).json()["detail"], "invalid_code")
        data = self.client.get("/api/community/follow").json()
        self.assertEqual([x["code"] for x in data["holdings"]], ["005930", "AAPL.O"])
        self.assertEqual(data["holdings"][0]["thesis"], "HBM 수요")
        self.assertEqual(data["holdings"][1]["nation"], "USA")
        r = self.client.put("/api/community/follow/holdings/005930", json={"thesis": "파운드리"}, headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 200)
        self.backdate()
        # 점검을 하나 넣고 알림 → 읽음
        closes = [100 + i * 0.5 for i in range(199)]
        FW.run_code("005930", NOW - timedelta(days=1), fetch=lambda c, n: raw(closes=closes))
        FW.run_code("005930", NOW, fetch=lambda c, n: raw(closes=closes + [80]))
        self.assertEqual(self.client.get("/api/community/follow/alerts").json(), {"unread": 1, "changes": 5})
        self.assertEqual(self.post("/api/community/follow/seen", {"code": "005930"}).status_code, 200)
        self.assertEqual(self.client.get("/api/community/follow/alerts").json(), {"unread": 0, "changes": 0})
        r = self.client.delete("/api/community/follow/holdings/AAPL.O", headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x["code"] for x in self.client.get("/api/community/follow").json()["holdings"]], ["005930"])

    def test_weights_decide_which_changes_alert(self):
        self.sign_in()
        self.post("/api/community/follow/holdings", {"code": "005930"})
        data = self.client.get("/api/community/follow").json()
        self.assertEqual(data["weights"], FW.DEFAULT_WEIGHTS)
        self.assertFalse(data["weights_set"])
        self.backdate()
        closes = [100 + i * 0.5 for i in range(199)]
        FW.run_code("005930", NOW - timedelta(days=1), fetch=lambda c, n: raw(closes=closes))
        FW.run_code("005930", NOW, fetch=lambda c, n: raw(closes=closes + [80]))  # 추세 '확인 필요' + 모멘텀 '달라짐'
        item = self.client.get("/api/community/follow").json()["holdings"][0]
        self.assertEqual(item["score"], 38)  # (25×2 + 25×1) / 2
        self.assertTrue(item["unread"])
        self.assertEqual(set(item["short"]), set(FW.KEYS))
        # 회사 쪽만 보는 사람이라도 추세 '확인 필요'는 알린다(모멘텀 '달라짐'은 숫자에서 빠진다)
        r = self.client.put("/api/community/follow/weights", json={"trend": 0, "momentum": 0, "fundamentals": 1, "news": 1},
                            headers={"Origin": ORIGIN})
        self.assertEqual(r.json()["weights"], {"trend": 0, "momentum": 0, "fundamentals": 50, "news": 50})
        data = self.client.get("/api/community/follow").json()
        self.assertTrue(data["weights_set"])
        self.assertEqual((data["holdings"][0]["score"], data["holdings"][0]["unread"]), (0, True))
        self.assertEqual(self.client.get("/api/community/follow/alerts").json(), {"unread": 1, "changes": 4})
        r = self.client.put("/api/community/follow/weights", json={"trend": 0, "momentum": 0, "fundamentals": 0, "news": 0},
                            headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 400)
        r = self.client.put("/api/community/follow/weights", json={"trend": 1, "momentum": 1, "fundamentals": 1, "news": 1},
                            headers={"Origin": "https://evil.test"})
        self.assertEqual(r.status_code, 403)

    def test_cross_origin_writes_refused(self):
        self.sign_in()
        r = self.client.post("/api/community/follow/holdings", json={"code": "005930"}, headers={"Origin": "https://evil.test"})
        self.assertEqual(r.status_code, 403)

    def test_members_see_only_their_own_and_limit(self):
        self.sign_in("subject-a")
        self.post("/api/community/follow/holdings", {"code": "005930"})
        self.client.cookies.clear()
        self.sign_in("subject-b")
        self.assertEqual(self.client.get("/api/community/follow").json()["holdings"], [])
        with patch.object(FW, "MAX_HOLDINGS", 1):
            self.assertEqual(self.post("/api/community/follow/holdings", {"code": "005930"}).status_code, 200)
            self.assertEqual(self.post("/api/community/follow/holdings", {"code": "AAPL.O"}).json()["detail"], "too_many")

    def test_withdraw_deletes_holdings(self):
        self.sign_in()
        self.post("/api/community/follow/holdings", {"code": "005930"})
        self.client.put("/api/community/follow/weights", json={"trend": 1, "momentum": 1, "fundamentals": 1, "news": 2}, headers={"Origin": ORIGIN})
        r = self.client.delete("/api/community/membership", headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 200)
        with FW.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM holdings").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM prefs").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
