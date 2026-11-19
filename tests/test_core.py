"""네트워크 없이 도는 순수 로직 시험.  .venv/bin/python -m unittest -v"""
import unittest
from datetime import datetime

from terminal import briefing as B
from terminal import news as N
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


if __name__ == "__main__":
    unittest.main()
