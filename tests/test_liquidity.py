import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from terminal import indicator_popularity as pop
from terminal import liquidity


class Response:
    def __init__(self, text="", data=None):
        self.text, self.data = text, data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class LiquidityTest(unittest.TestCase):
    def test_fred_conversion_and_missing_values(self):
        response = Response("observation_date,WALCL\n2020-01-01,1000000\n2020-01-08,.\n2020-01-15,2000000\n")
        with patch.object(liquidity.S._S, "get", return_value=response):
            self.assertEqual(liquidity.fetch_series(liquidity.SERIES["us_assets"]),
                             [["2020-01-01", 1000], ["2020-01-15", 2000]])

    def test_world_bank_annual_null_and_order(self):
        rows = [None, [{"date": "2024", "value": 2e12}, {"date": "2025", "value": None},
                       {"date": "2023", "value": 1e12}]]
        with patch.object(liquidity.S._S, "get", return_value=Response(data=rows)):
            result = liquidity.fetch_series(liquidity.SERIES["cn_money"])
            self.assertEqual([row[0] for row in result], ["2023-12-31", "2024-12-31"])
            self.assertAlmostEqual(result[0][1], 1000)
            self.assertAlmostEqual(result[1][1], 2000)

    def test_bad_provider_response_is_not_a_success(self):
        with patch.object(liquidity.S._S, "get", return_value=Response("<html>error</html>")):
            with self.assertRaises(ValueError):
                liquidity.fetch_series(liquidity.SERIES["us_money"])


class PopularityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(pop, "PATH", Path(tmp.name) / "popularity.json")
        p.start()
        self.addCleanup(p.stop)

    def test_threshold_replacement_and_opt_out(self):
        for i in range(29):
            pop.update(f"{i:064x}", ["usd", "us10y"])
        self.assertEqual(pop.ranking(), {"ready": False, "items": []})
        pop.update(f"{29:064x}", ["usd", "us10y"])
        self.assertEqual(pop.ranking()["items"], [{"id": "us10y", "count": 30}, {"id": "usd", "count": 30}])
        pop.update(f"{0:064x}", ["usd"])
        self.assertEqual(pop.ranking()["items"][0], {"id": "usd", "count": 30})
        pop.update(f"{0:064x}", [], remove=True)
        self.assertFalse(pop.ranking()["ready"])
        self.assertNotIn(f"{1:064x}", pop.PATH.read_text())

    def test_pruning_and_invalid_input(self):
        now = datetime.now(timezone.utc)
        pop.PATH.write_text(json.dumps({"old": {"at": (now - timedelta(days=91)).isoformat(), "indicators": ["usd"]}}))
        self.assertEqual(pop.prune(), 1)
        self.assertEqual(json.loads(pop.PATH.read_text()), {})
        with self.assertRaises(ValueError):
            pop.update("bad", ["usd"])
        with self.assertRaises(ValueError):
            pop.update("a" * 64, ["not-a-real-indicator"])

    def test_limit_new_browser_ids_without_blocking_existing_id(self):
        with patch.object(pop, "_requests", {}), patch.object(pop, "_total", pop.deque()):
            for i in range(5):
                self.assertTrue(pop.allowed("192.0.2.1", f"{i:064x}"))
            self.assertFalse(pop.allowed("192.0.2.1", f"{5:064x}"))
            self.assertTrue(pop.allowed("192.0.2.1", f"{0:064x}"))


if __name__ == "__main__":
    unittest.main()
