import json
import unittest
from datetime import datetime
from pathlib import Path

from terminal import life as L
from terminal import macro_note as MN

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime.fromisoformat("2026-12-20T10:00:00+09:00")
DAYS = ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"]
PAYLOAD = {
    "now": NOW.isoformat(),
    "indices": [{"key": "KOSPI", "value": 5000.0, "change_pct": -0.5, "status": "CLOSE", "as_of": "2026-12-14T20:15:00+09:00",
                 "days": DAYS, "spark": [5100.0, 5200.0, 5300.0, 5100.0, 5000.0]}],
    "macro": [{"key": "usdkrw", "value": 1340.0, "change_pct": 0.1, "as_of": "2026-12-15T06:48:00+09:00",
               "days": DAYS, "spark": [1310.0, 1320.0, 1330.0, 1335.0, 1340.0]},
              {"key": "us10y", "value": 4.5, "change": 0.02, "as_of": "2026-12-14T17:00:00-05:00"}],
    "flows": [{"market": "KOSPI", "date": "2026-12-14", "foreign": -500.0}],
    "korea_insight": {"foreign_flow": [{"date": d, "foreign": v} for d, v in zip(DAYS, [-1.0, -2.0, -100.0, -200.0, -500.0])]},
    "life": {"fx": [{"key": "usdkrw", "value": 1340.0, "change_pct": 0.1, "as_of": "2026-12-15T06:48:00+09:00"}],
             "us_rates": {"policy": {"low": 4.0, "high": 4.25, "as_of": "2026-12-12", "changed_at": "2026-12-10", "delta": 0.25}}},
}
NOTES = {
    "templates": {"fomc": {"title": "FOMC 금리 결정", "title_en": "FOMC rate decision",
                           "auto": ["us_policy", "us10y", "usdkrw", "kospi", "kospi_foreign_flow", "usd_broad"]}},
    "notes": [{"id": "fomc-12", "template": "fomc", "status": "published", "event_at": "2026-12-10T04:00:00+09:00",
               "source": "https://www.federalreserve.gov/x", "manual": [], "korea": ""},
              {"id": "fomc-next", "template": "fomc", "status": "draft", "event_at": "2026-12-19T04:00:00+09:00", "source": ""}],
}


class MacroNoteTest(unittest.TestCase):
    def test_repo_notes_file_is_valid_and_rows_exist_in_the_page(self):
        data = json.loads((ROOT / "data" / "macro_notes.json").read_text(encoding="utf-8"))
        self.assertEqual(MN.problems(data), [])
        self.assertEqual(set(data["templates"]), {"fomc", "boj", "ecb", "boe"})
        app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        for _, _, row in MN.AUTO.values():  # 노트가 가리키는 행 id를 화면(app.js)이 실제로 만든다
            made = f'"{row}"' in app or (row == "row-kospi-foreign-flow" and "`row-${m}-${who}-flow`" in app)
            self.assertTrue(made, row)

    def test_view_fills_facts_from_data_and_korea_since_the_event(self):
        v = MN.view(PAYLOAD, NOW, NOTES)
        self.assertEqual(v["id"], "fomc-12")  # draft는 내보내지 않는다
        facts = {f["key"]: f for f in v["facts"]}
        self.assertEqual(facts["us_policy"]["value"], {"low": 4.0, "high": 4.25})
        self.assertEqual(facts["us_policy"]["change"], 0.25)  # 발표 다음 날 적용된 변화
        self.assertEqual((facts["kospi"]["value"], facts["kospi"]["as_of"], facts["kospi"]["close"]), (5000.0, "2026-12-14T20:15:00+09:00", True))
        self.assertEqual((facts["kospi_foreign_flow"]["value"], facts["kospi_foreign_flow"]["row"]), (-500.0, "row-kospi-foreign-flow"))
        self.assertIsNone(facts["usd_broad"]["value"])  # 자료가 없으면 지어내지 않는다
        self.assertIsNone(facts["usd_broad"]["as_of"])
        s = v["since"]
        # 발표(12/10 04:00 KST) 전 마지막 한국 종가 = 12/9, 그 뒤 12/10·11·14 세 거래일
        self.assertEqual((s["from"], s["to"], s["sessions"]), ("2026-12-09", "2026-12-14", 3))
        self.assertEqual(s["kospi"]["change_pct"], round((5000 / 5200 - 1) * 100, 2))
        self.assertEqual(s["usdkrw"]["change"], 20.0)
        self.assertEqual(s["foreign"]["sum"], -800.0)

    def test_open_market_stops_at_the_last_close(self):
        """장중엔 코스피 마지막 점이 오늘 지금 값: '종가 → 종가'를 지키려고 닫힌 거래일까지만."""
        live = {**PAYLOAD, "indices": [{**PAYLOAD["indices"][0], "status": "OPEN", "days": DAYS + ["2026-12-15"],
                                        "spark": PAYLOAD["indices"][0]["spark"] + [4900.0]}]}
        s = MN.view(live, NOW, NOTES)["since"]
        self.assertEqual((s["to"], s["sessions"], s["kospi"]["to"]), ("2026-12-14", 3, 5000.0))
        self.assertEqual(s["foreign"]["sum"], -800.0)

    def test_foreign_total_is_left_out_when_a_session_is_missing(self):
        gap = {**PAYLOAD, "korea_insight": {"foreign_flow": [x for x in PAYLOAD["korea_insight"]["foreign_flow"] if x["date"] != "2026-12-11"]}}
        self.assertNotIn("foreign", MN.view(gap, NOW, NOTES)["since"])

    def test_policy_change_belongs_to_this_meeting_only(self):
        def change(changed_at):
            p = {**PAYLOAD, "life": {**PAYLOAD["life"], "us_rates": {"policy": {**PAYLOAD["life"]["us_rates"]["policy"], "changed_at": changed_at}}}}
            return next(f for f in MN.view(p, NOW, NOTES)["facts"] if f["key"] == "us_policy")["change"]
        self.assertEqual(change("2026-09-17"), 0.0)  # 그 전에 바뀌었으면 이번엔 동결
        self.assertIsNone(change("2026-12-18"))  # 발표 뒤 다른 때 또 바뀌었으면 이번 몫을 모른다

    def test_old_or_broken_notes_are_not_shown(self):
        self.assertIsNone(MN.view(PAYLOAD, datetime.fromisoformat("2027-02-10T10:00:00+09:00"), NOTES))  # 45일 지남
        bad = {**NOTES, "notes": [{**NOTES["notes"][0], "source": "", "manual": [{"text": "숫자", "as_of": "2026-12-10"}]}]}
        self.assertIn("fomc-12: source(https)가 없습니다", MN.problems(bad))
        self.assertTrue(any("manual[0]" in p for p in MN.problems(bad)))
        self.assertIsNone(MN.view(PAYLOAD, NOW, bad))


class PmmsTest(unittest.TestCase):
    def test_quoted_rows_after_2022_are_read(self):
        """프레디맥 표는 2022-11 뒤 행이 따옴표로 싸여 온다. 예전엔 다 버려서 2022-11-10 값이 '최신'이었다."""
        text = ('date,pmms30,pmms30p,pmms15\n11/3/2022,6.95, ,6.29\n11/10/2022,7.08, ,6.38\n'
                '"12/10/2026","7.23","","6.51"\n"12/17/2026","7.15","","6.55"\n')
        got = L.pmms_from_csv(text)
        self.assertEqual((got["as_of"], got["value"], got["change"]), ("2026-12-17", 7.15, -0.08))
        with self.assertRaisesRegex(ValueError, "부족"):
            L.pmms_from_csv("date,pmms30\n")


if __name__ == "__main__":
    unittest.main()
