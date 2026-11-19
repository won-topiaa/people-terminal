"""네트워크 없이 도는 순수 로직 시험.  .venv/bin/python -m unittest -v"""
import unittest
from datetime import datetime

from terminal import briefing as B
from terminal import news as N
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
        self.assertEqual(B.mode_for(at("2026-11-21T11:00")), "EVENING")   # 토요일 낮
        self.assertEqual(B.mode_for(at("2026-11-22T07:00")), "EVENING")   # 일요일 아침
        self.assertEqual(B.mode_for(at("2026-12-25T10:00"), "2026-12-24"), "EVENING")  # 휴장일

    def test_slots(self):
        self.assertEqual(B.current_slot(at("2026-11-19T03:00")), "2026-11-18 15:50")
        self.assertEqual(B.current_slot(at("2026-11-19T06:30")), "2026-11-19 06:30")
        self.assertEqual(B.current_slot(at("2026-11-19T13:10")), "2026-11-19 12:00")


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
        self.assertEqual(t["label"], "과열 주의")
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

    def test_ai_off_without_key(self):
        import os
        os.environ.pop("GEMINI_API_KEY", None)
        self.assertIsNone(W.ai_pick([{"id": 0, "source": "CNBC", "title": "t", "summary": None}]))


if __name__ == "__main__":
    unittest.main()
