"""네트워크 없이 도는 순수 로직 시험.  .venv/bin/python -m unittest -v"""
import unittest
from datetime import datetime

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


class SurgeTest(unittest.TestCase):
    def test_thresholds_fire_once_per_level(self):
        self.assertEqual(B.surge_marks(market(kospi=1.4), "d"), {})
        m1 = B.surge_marks(market(kospi=-1.6), "d")
        self.assertIn("d:KOSPI:down:0", m1)
        m2 = B.surge_marks(market(kospi=-2.6), "d")
        self.assertIn("d:KOSPI:down:1", m2)
        self.assertIn("d:foreign:sell:1", B.surge_marks(market(foreign=-5200), "d"))
        self.assertEqual(B.surge_marks(market(foreign=-4900), "d"), {})


class TemperatureTest(unittest.TestCase):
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
            newer = W.world_top(self.now, prev=again)          # 새 기사 → AI 부름
        self.assertEqual(len(calls), 2)
        self.assertEqual((first["by"], again["by"], newer["by"]), ("ai", "ai", "ai"))
        self.assertEqual(again["articles"], first["articles"])
        self.assertEqual(again["ai_at"], first["ai_at"])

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
        self.assertIn("AI: RuntimeError", out["errors"])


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


class WatchTest(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(WL.nation("005930"), "KOR")
        self.assertEqual(WL.nation("0162Z0"), "KOR")
        self.assertEqual(WL.nation("NVDA.O"), "USA")
        for bad in ["../etc", "005930/../x", "", "NVDA", "1234567"]:
            self.assertIsNone(WL.nation(bad), bad)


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


class ServerTickTest(unittest.TestCase):
    """지수를 못 받아도 뉴스·생활 등은 계속 갱신하고, 낡은 시세로 브리핑은 쓰지 않는다."""

    def test_no_indices_keeps_other_parts_running(self):
        import server
        calls = []
        patches = {
            (server.S, "collect_market"): lambda: {"indices": [], "macro": [], "flows": [], "errors": ["지수: 503"]},
            (server.L, "collect"): lambda today: calls.append("life") or {"fx": []},
            (server.E, "fetch_list"): lambda: calls.append("etf") or [{"code": "1"}],
            (server.E, "detail"): lambda rows, today: {"sectors": [], "errors": []},
            (server.S, "news"): lambda mode: calls.append("news") or [],
            (server.W, "world_top"): lambda now, prev=None: calls.append("world") or {"articles": [], "by": "rule", "errors": [], "at": now.isoformat()},
            (server.B, "make_briefing"): lambda *a: calls.append("brief") or {},
            (server, "_save"): lambda *a: None,
        }
        saved = {k: getattr(*k) for k in patches}
        old_state = dict(server.state)
        try:
            for (mod, name), fn in patches.items():
                setattr(mod, name, fn)
            prev = {"indices": [{"key": "KOSPI", "change_pct": -3.0}], "macro": [], "flows": [], "errors": [],
                    "fetched_at": "2026-11-19T10:00:00+09:00"}
            server.state.update(market=prev, brief=None, news_at=None, world=None, fired=set())
            server.tick(datetime(2026, 11, 19, 10, 5, tzinfo=KST))
            self.assertEqual(sorted(calls), ["etf", "life", "news", "world"])      # 브리핑은 안 씀
            self.assertEqual(server.state["market"]["indices"], prev["indices"])    # 시세는 직전 값
            self.assertEqual(server.state["market"]["errors"], ["지수: 503"])      # 오류는 지금 것
            self.assertEqual(server.state["fired"], set())                          # 낡은 시세로 급변 표시 안 함
        finally:
            for (mod, name), fn in saved.items():
                setattr(mod, name, fn)
            server.state.clear()
            server.state.update(old_state)


if __name__ == "__main__":
    unittest.main()
