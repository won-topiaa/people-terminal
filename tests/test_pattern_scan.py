"""차트 패턴 훑기(terminal/pattern_scan.py) 시험: 종목 고르기(한국·미국)·봉 정리·선 좌표·순위·시장마다 하루 한 번 갱신·화면용 응답.

네트워크 없이 돈다: 네이버 응답은 가짜로 바꾸고, 탐지기는 대부분 가짜(정해 둔 결과를 돌려준다)로 바꾼다.
탐지기 자체는 tests/test_patterns.py 가 본다. 맨 아래에 진짜 탐지기로 끝까지 가 보는 시험이 하나 있다.
"""
import json
import math
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import server
from terminal import pattern_scan as PS
from terminal.sources import KST

ROOT = Path(__file__).resolve().parents[1]


def kst(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=KST)


def ny(text: str) -> datetime:
    """뉴욕 시간(서머타임은 날짜에 따라 알아서)."""
    return datetime.fromisoformat(text).replace(tzinfo=PS.ZONE["us"])


def row(day: str, o, h, lo, c, volume=1000) -> dict:
    """네이버 일봉 한 줄."""
    return {"localDate": day.replace("-", ""), "openPrice": o, "highPrice": h, "lowPrice": lo, "closePrice": c,
            "accumulatedTradingVolume": volume}


def weekdays(last: str, count: int) -> list[str]:
    """last 로 끝나는 평일 count 개(오름차순)."""
    day, out = date.fromisoformat(last), []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day -= timedelta(days=1)
    return out[::-1]


def bars(last: str, count: int = 250, close: float = 1000.0) -> dict:
    """clean() 이 돌려주는 모양의 평평한 일봉."""
    days = weekdays(last, count)
    return {"dates": days, "open": [close] * count, "high": [close + 0.5] * count, "low": [close - 0.5] * count,
            "close": [close] * count, "volume": [1000.0] * count}


def stock(code: str, name: str = "", market: str = "KOSPI", cap=100.0, value=100.0) -> dict:
    return {"code": code, "name": name or f"회사{code}", "market": market, "cap": cap, "value": value}


def hit(score=80.0, matched=True, overlays=(), ctx=300, summary="요약", summary_en="summary"):
    """탐지기가 돌려주는 결과(PatternHit) 흉내."""
    return SimpleNamespace(matched=matched, score=score, summary=summary, summary_en=summary_en,
                           overlays=list(overlays), detail={"_ctx_len": ctx})


class FakeDetector:
    """탐지기 대신: 종목마다(봉의 마지막 종가 = 종목코드 숫자) 미리 정한 결과를 준다."""
    np = SimpleNamespace(asarray=lambda values, dtype=None: list(values))

    def __init__(self, found: dict[str, dict]):
        self.found = found
        self.index_seen = None

    def bars_of(self, dates, opens, highs, lows, closes, volumes):
        return {"date": dates, "close": closes}

    def run_all(self, frame, index_close):
        self.index_seen = index_close
        return self.found.get(f"{int(frame['close'][-1]):06d}", {})


class InlineThread:
    """뒤에서 돌 일을 그 자리에서 돌린다. 만든 스레드 이름을 names 에 남긴다."""
    names: list[str] = []

    def __init__(self, target, args=(), name="", **kwargs):
        self.target, self.args = target, args
        InlineThread.names.append(name)

    def start(self):
        self.target(*self.args)


def result(day: str, at: str, errors=(), matches=None) -> dict:
    """collect() 가 돌려주는 모양의 결과. matches = {모양: [종목, …]}"""
    patterns = {key: list((matches or {}).get(key, [])) for key in PS.KEYS}
    return {"v": PS.VERSION, "at": at, "day": day, "universe": 330, "scanned": 320, "skipped": 6, "failed": 4,
            "elapsed": 98.0, "partial": "partial" in errors, "errors": list(errors),
            "counts": {key: len(patterns[key]) for key in PS.KEYS}, "patterns": patterns}


def match(code="005930", name="삼성전자", score=88.8, n=30) -> dict:
    days = weekdays("2026-12-30", n)
    return {"code": code, "name": name, "market": "KOSPI", "score": score, "summary": "쌍바닥 100 · 101",
            "summary_en": "Double bottom 100 · 101", "overlays": [{"name": "넥라인", "points": [[3, 120], [n - 1, 120]]}],
            "dates": days, "o": [100] * n, "h": [110] * n, "l": [95] * n, "c": [105] * n}


def us_match(code="AAPL", name="애플", name_en="Apple", market="NASDAQ", reuters="AAPL.O", score=77.7, n=30) -> dict:
    """미국 종목 카드: 영어 이름·네이버 종목 화면 주소가 같이 있고 값은 달러(소수)."""
    return {**match(code, name, score, n), "market": market, "name_en": name_en, "url": PS.US_STOCK_URL + reuters,
            "o": [100.5] * n, "h": [110.25] * n, "l": [95.75] * n, "c": [105.5] * n}


def us_row(symbol, name, eng, cap, reuters=None, kind="stock") -> dict:
    """네이버 미국 종목 목록 한 줄."""
    return {"symbolCode": symbol, "reutersCode": reuters or symbol, "stockName": name, "stockNameEng": eng,
            "stockEndType": kind, "marketValueRaw": str(cap)}


class ScanCase(unittest.TestCase):
    """모듈 상태(저장 위치·결과·시도 시각)를 시험마다 새로 둔다. 시장마다 따로 갖는 것은 시장마다 새로."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        each = lambda make: {market: make() for market in ("kr", "us")}
        for key, value in (("PATHS", {"kr": Path(tmp.name) / "patterns.json", "us": Path(tmp.name) / "patterns-us.json"}),
                           ("_DATA", each(lambda: dict(PS._EMPTY))), ("_running", None), ("_tried", each(lambda: None)),
                           ("_checked", each(lambda: None)), ("_progress", each(lambda: (0, 0))),
                           ("_RETRY", each(PS.S.RetryOnFail)), ("PAUSE", 0)):
            p = patch.object(PS, key, value)
            p.start()
            self.addCleanup(p.stop)


class PickTest(unittest.TestCase):
    def test_keys_are_the_fourteen_patterns_the_detector_knows(self):
        from terminal import patterns
        self.assertEqual(len(PS.KEYS), 14)
        self.assertEqual(len(set(PS.KEYS)), 14)
        self.assertEqual(set(PS.KEYS), set(patterns.PATTERN_KEYS))

    def test_company_key_groups_common_and_preferred_shares(self):
        self.assertEqual(PS.company_key("005930"), PS.company_key("005935"))
        self.assertEqual(PS.company_key("00088K"), PS.company_key("000880"))
        self.assertNotEqual(PS.company_key("005930"), PS.company_key("005940"))
        self.assertEqual(PS.company_key("aapl"), "AAPL")   # 국내 코드가 아니면 통째로
        ranked = [stock("005935"), stock("005930"), stock("000660"), stock("005937")]
        self.assertEqual([s["code"] for s in PS.one_per_company(ranked)], ["005935", "000660"])

    def test_universe_takes_biggest_companies_then_most_traded(self):
        rows = [stock("000010", cap=900, value=1), stock("000015", cap=800, value=50),   # 같은 회사의 우선주
                stock("000020", cap=700, value=2), stock("000030", cap=600, value=3),
                stock("000040", cap=10, value=99), stock("000050", cap=20, value=98), stock("000060", cap=30, value=4),
                stock("000070", cap=None, value=500), stock("000080", cap=5, value=float("nan")),   # 값이 없으면 뺀다
                stock("000040", cap=10, value=99)]                                                   # 두 번 온 종목
        with patch.object(PS, "MEGA", 2), patch.object(PS, "LIQUID", 3):
            picks = [r["code"] for r in PS.universe(rows)]
        # 시가총액 상위 2개 회사(우선주는 같은 회사라 자리 차지 안 함) + 나머지 중 거래대금 상위 3개
        self.assertEqual(picks, ["000010", "000020", "000040", "000050", "000015"])
        self.assertEqual(PS.universe([]), [])

    def test_listing_pages_through_both_markets_and_keeps_stocks_only(self):
        def entry(code, name, kind="stock", cap="1,000", value="20"):
            return {"itemCode": code, "stockName": name, "stockEndType": kind, "marketValueRaw": cap,
                    "accumulatedTradingValueRaw": value}
        calls = []

        def fake(url):
            market = "KOSPI" if "/KOSPI?" in url else "KOSDAQ"
            page = int(re.search(r"page=(\d+)", url).group(1))
            calls.append((market, page))
            self.assertIn("pageSize=100", url)
            if market == "KOSPI":
                return {"totalCount": 150, "stocks": [entry("005930", "삼성전자"), entry("069500", "KODEX 200", kind="etf")]
                        if page == 1 else [entry("000660", "SK하이닉스")]}
            return {"totalCount": 3, "stocks": [entry("247540", "에코프로비엠"), entry("", "코드 없음"), entry("12345", "짧은 코드")]}

        with patch.object(PS.S, "_json", fake):
            rows = PS.listing()
        self.assertEqual(calls, [("KOSPI", 1), ("KOSPI", 2), ("KOSDAQ", 1)])
        self.assertEqual([(r["code"], r["market"]) for r in rows],
                         [("005930", "KOSPI"), ("000660", "KOSPI"), ("247540", "KOSDAQ")])
        self.assertEqual((rows[0]["cap"], rows[0]["value"]), (1000.0, 20.0))
        # 한 시장이 통째로 비었거나 쪽이 모자라면 결과를 내지 않는다
        with patch.object(PS.S, "_json", lambda url: {"totalCount": 1, "stocks": [entry("069500", "KODEX 200", kind="etf")]}):
            with self.assertRaises(ValueError):
                PS.listing()
        with patch.object(PS.S, "_json", lambda url: {"totalCount": 500, "stocks": []}):
            with self.assertRaises(ValueError):
                PS.listing()

    def test_us_name_drops_share_class_and_adr(self):
        for raw, want in (("알파벳 Class A", "알파벳"), ("TSMC ADR", "TSMC"), ("AMD(어드밴스드 마이크로 디바이시스)", "AMD"),
                          ("버크셔 해서웨이 Class B", "버크셔 해서웨이"), ("  애플  ", "애플"), (None, ""), ("", "")):
            self.assertEqual(PS.us_name(raw), want, raw)

    def test_us_listing_reads_the_biggest_pages_of_each_exchange(self):
        calls = []
        pages = {
            ("NASDAQ", 1): [us_row("AAPL", "애플", "Apple Inc", "4,000", "AAPL.O"), us_row("GOOGL", "알파벳 Class A", "Alphabet Inc Class A", 3000, "GOOGL.O"),
                            us_row("QQQ", "인베스코 QQQ", "Invesco QQQ", 300, "QQQ.O", kind="etf"),          # ETF 는 뺀다
                            us_row("", "코드 없음", "No Code", 10), us_row("BAD!", "이상한 코드", "Bad", 10),
                            us_row("ODD", "이상한 주소", "Odd", 10, "ODD/../x"), us_row("NONAME", "", "No Name", 10)],
            ("NASDAQ", 2): [us_row("amd", "AMD(어드밴스드 마이크로 디바이시스)", "Advanced Micro Devices Inc", 500, "AMD.O")],
            ("NYSE", 1): [us_row("BRK B", "버크셔 해서웨이 Class B", "Berkshire Hathaway Inc Class B", 1000, "BRKb"),
                          us_row("TSM", "TSMC ADR", "Taiwan Semiconductor Manufacturing Co Ltd ADR", 900, "TSM")],
            ("AMEX", 1): [us_row("IMO", "임페리얼 오일", "Imperial Oil Ltd", 50, "IMO.A")],
        }
        totals = {"NASDAQ": 450, "NYSE": 2, "AMEX": 300}

        def fake(url):
            exchange, page = re.search(r"/stock/exchange/(\w+)/marketValue\?page=(\d+)&pageSize=100$", url).groups()
            self.assertTrue(url.startswith(PS.S.NAVER_API + "/stock/exchange/"), url)
            calls.append((exchange, int(page)))
            return {"totalCount": totals[exchange], "stocks": pages.get((exchange, int(page)), [])}

        with patch.object(PS.S, "_json", fake), patch.object(PS, "US_PAGES", {"NASDAQ": 2, "NYSE": 3, "AMEX": 1}):
            rows = PS.us_listing()
        # 나스닥은 두 쪽까지만, 뉴욕은 목록이 끝나 한 쪽에서 멈춘다
        self.assertEqual(calls, [("NASDAQ", 1), ("NASDAQ", 2), ("NYSE", 1), ("AMEX", 1)])
        self.assertEqual([(r["code"], r["reuters"], r["name"], r["market"], r["cap"], r["rest"]) for r in rows], [
            ("AAPL", "AAPL.O", "애플", "NASDAQ", 4000.0, True), ("GOOGL", "GOOGL.O", "알파벳", "NASDAQ", 3000.0, True),
            ("AMD", "AMD.O", "AMD", "NASDAQ", 500.0, True),
            ("BRK.B", "BRKb", "버크셔 해서웨이", "NYSE", 1000.0, False), ("TSM", "TSM", "TSMC", "NYSE", 900.0, False),
            ("IMO", "IMO.A", "임페리얼 오일", "AMEX", 50.0, True)])
        self.assertEqual([r["url"] for r in rows][:1] + [rows[3]["url"]],
                         ["https://m.stock.naver.com/worldstock/stock/AAPL.O", "https://m.stock.naver.com/worldstock/stock/BRKb"])
        self.assertTrue(all(r["name_en"] and not re.search("[가-힣]", r["name_en"]) for r in rows), [r["name_en"] for r in rows])
        self.assertNotIn("ADR", rows[4]["name_en"])
        # 나스닥이나 뉴욕이 통째로 비었거나 쪽이 모자라면 결과를 내지 않는다(아멕스는 비어도 된다)
        with patch.object(PS.S, "_json", lambda url: {"totalCount": 1, "stocks": [us_row("AAPL", "애플", "Apple", 1)] if "/NASDAQ/" in url else []}):
            with self.assertRaises(ValueError):
                PS.us_listing()
        with patch.object(PS.S, "_json", lambda url: {"totalCount": 500, "stocks": []}):
            with self.assertRaises(ValueError):
                PS.us_listing()
        only_etf = [us_row("SPY", "SPDR S&P 500", "SPDR S&P 500 ETF Trust", 1, kind="etf")]   # 아멕스 첫 쪽이 ETF 뿐이어도 된다
        with patch.object(PS.S, "_json", lambda url: {"totalCount": 1, "stocks": only_etf if "/AMEX/" in url
                                                      else [us_row("A" if "/NYSE/" in url else "B", "회사", "Co", 1)]}):
            self.assertEqual([r["market"] for r in PS.us_listing()], ["NASDAQ", "NYSE"])

    def test_us_universe_takes_the_biggest_companies_one_listing_each(self):
        def pick(code, name, cap, market="NASDAQ", rest=False):
            return {"code": code, "reuters": code, "name": name, "name_en": name, "market": market, "cap": cap,
                    "url": PS.US_STOCK_URL + code, "rest": rest}
        rows = [pick("GOOG", "알파벳", 2900), pick("GOOGL", "알파벳", 3000),          # 같은 회사(이름이 같다): 큰 것 하나
                pick("BRK.B", "버크셔 해서웨이 B", 990, "NYSE"), pick("BRK.A", "버크셔 해서웨이 A", 1000, "NYSE"),   # 같은 회사(기호 앞자리가 같다)
                pick("AAPL", "애플", 4000), pick("TSM", "TSMC", 900, "NYSE"), pick("IMO", "임페리얼 오일", 50, "AMEX"),
                pick("ZERO", "값이 0", 0), pick("NONE", "값이 없음", None), pick("NAN", "값이 이상함", float("nan")),
                pick("AAPL", "애플", 4000)]                                            # 두 번 온 종목
        with patch.object(PS, "US_TOP", 4):
            self.assertEqual([r["code"] for r in PS.us_universe(rows)], ["AAPL", "GOOGL", "BRK.A", "TSM"])
        with patch.object(PS, "US_TOP", 300):                                          # 회사가 모자라면 있는 만큼
            self.assertEqual([r["code"] for r in PS.us_universe(rows)], ["AAPL", "GOOGL", "BRK.A", "TSM", "IMO"])
        self.assertEqual(PS.us_universe([]), [])

    def test_us_universe_refuses_a_list_that_may_miss_bigger_companies(self):
        def pick(code, cap, market, rest):
            return {"code": code, "reuters": code, "name": f"회사 {code}", "name_en": code, "market": market, "cap": cap,
                    "url": PS.US_STOCK_URL + code, "rest": rest}
        # 뉴욕 목록을 앞쪽만 받았는데(rest) 거기서 받은 가장 작은 회사(700)가 커트라인(600)보다 크다: 못 받은 쪽에 더 큰 회사가 있을 수 있다
        rows = [pick("AA", 1000, "NASDAQ", True), pick("AB", 600, "NASDAQ", True), pick("AC", 100, "NASDAQ", True),
                pick("NA", 900, "NYSE", True), pick("NB", 700, "NYSE", True)]
        with patch.object(PS, "US_TOP", 4):
            with self.assertRaisesRegex(ValueError, "NYSE 목록을 덜 받았다"):
                PS.us_universe(rows)
        for row in rows:                                                               # 뉴욕 목록을 끝까지 받았으면 괜찮다
            if row["market"] == "NYSE":
                row["rest"] = False
        with patch.object(PS, "US_TOP", 4):
            self.assertEqual([r["code"] for r in PS.us_universe(rows)], ["AA", "NA", "NB", "AB"])
        rows.append(pick("NC", 500, "NYSE", True))                                     # 앞쪽만 받았어도 커트라인 아래까지 받았으면 괜찮다
        for row in rows:
            row["rest"] = True
        with patch.object(PS, "US_TOP", 4):
            self.assertEqual([r["code"] for r in PS.us_universe(rows)], ["AA", "NA", "NB", "AB"])
        with patch.object(PS, "US_TOP", 300):                                          # 회사가 모자란데 목록이 더 남았다: 덜 받은 것이다
            with self.assertRaisesRegex(ValueError, "목록을 덜 받았다"):
                PS.us_universe(rows)
            with self.assertRaisesRegex(ValueError, "NASDAQ 목록을 덜 받았다"):        # 한 거래소뿐이어도 마찬가지
                PS.us_universe([row for row in rows if row["market"] == "NASDAQ"])
            whole = [{**row, "rest": False} for row in rows if row["market"] == "NASDAQ"]
            self.assertEqual([r["code"] for r in PS.us_universe(whole)], ["AA", "AB", "AC"])   # 끝까지 받았으면 있는 만큼


class BarsTest(unittest.TestCase):
    def test_clean_orders_repairs_and_drops_bad_bars(self):
        rows = [
            row("2026-12-03", 100, 103, 99, 102),
            row("2026-12-01", 100, 101, 99, 100),                    # 순서가 뒤섞여 와도 날짜순
            row("2026-12-02", 0, 0, 0, 100, 0),                      # 거래정지일: 시가·고가·저가가 0
            row("2026-12-04", 100, 99.8, 100.2, 100),                # 고가·저가가 0.2% 어긋남: 반올림으로 보고 넓힌다
            row("2026-12-07", 100, 98, 97, 100),                     # 2% 어긋남: 버린다
            row("2026-12-08", 100, 101, 99, 100), row("2026-12-08", "100", "105", "99", "104"),   # 같은 날짜는 뒤의 것(글자로 온 숫자)
            row("2026-12-09", 100, 101, 99, 100), row("2026-12-09", 0, 0, 0, 100),                # 뒤의 것이 이상하면 그 날을 뺀다
            {"localDate": "20261340", "openPrice": 1, "highPrice": 1, "lowPrice": 1, "closePrice": 1},    # 없는 날짜
            {"localDate": "20261210", "openPrice": "x", "highPrice": 1, "lowPrice": 1, "closePrice": 1},  # 숫자가 아님
            {"localDate": "20261211", "openPrice": 100, "highPrice": 101, "lowPrice": 99, "closePrice": 100},   # 거래량 없음
            {"closePrice": 5}, None,
        ]
        out = PS.clean(rows)
        self.assertEqual(out["dates"], ["2026-12-01", "2026-12-03", "2026-12-04", "2026-12-08", "2026-12-11"])
        self.assertEqual(out["open"], [100, 100, 100, 100, 100])
        self.assertEqual(out["high"], [101, 103, 100, 105, 101])
        self.assertEqual(out["low"], [99, 99, 100, 99, 99])
        self.assertEqual(out["close"], [100, 102, 100, 104, 100])
        self.assertEqual(out["volume"][:4], [1000, 1000, 1000, 1000])
        self.assertTrue(math.isnan(out["volume"][4]))
        self.assertEqual({len(v) for v in out.values()}, {5})
        self.assertEqual(PS.clean([])["dates"], [])
        with self.assertRaises(ValueError):
            PS.clean({"error": "점검 중"})

    def test_todays_bar_is_used_only_after_the_close_is_final(self):
        two = PS.clean([row("2026-12-29", 100, 101, 99, 100), row("2026-12-30", 100, 102, 99, 101)])
        before = PS.confirmed(two, kst("2026-12-30T16:39"))
        self.assertEqual(before["dates"], ["2026-12-29"])
        self.assertEqual({len(v) for v in before.values()}, {1})          # 모든 칸을 같이 뗀다
        self.assertEqual(PS.confirmed(two, kst("2026-12-30T16:40"))["dates"], ["2026-12-29", "2026-12-30"])
        self.assertEqual(PS.confirmed(two, kst("2026-12-31T09:00"))["dates"], ["2026-12-29", "2026-12-30"])
        self.assertEqual(PS.confirmed(PS.clean([]), kst("2026-12-30T10:00"))["dates"], [])

    def test_us_bar_is_used_only_after_the_new_york_close_is_final(self):
        two = PS.clean([row("2026-12-29", 100.5, 101.25, 99.75, 100.5), row("2026-12-30", 100.5, 102, 99.5, 101.25)])
        self.assertEqual(PS.confirmed(two, ny("2026-12-30T16:59"), "us")["dates"], ["2026-12-29"])
        self.assertEqual(PS.confirmed(two, ny("2026-12-30T17:00"), "us")["dates"], ["2026-12-29", "2026-12-30"])
        # 한국 시간으로 받아도 뉴욕 날짜·시각으로 본다: 12월 31일 06:59 KST = 뉴욕 30일 16:59
        self.assertEqual(PS.confirmed(two, kst("2026-12-31T06:59"), "us")["dates"], ["2026-12-29"])
        self.assertEqual(PS.confirmed(two, kst("2026-12-31T07:00"), "us")["dates"], ["2026-12-29", "2026-12-30"])
        # 같은 때(한국 30일 17:00 = 뉴욕 30일 03:00)에도 시장마다 자기 시계로 본다: 한국 봉은 굳었고 뉴욕 봉은 아직이다
        self.assertEqual(PS.confirmed(two, kst("2026-12-30T17:00"), "kr")["dates"], ["2026-12-29", "2026-12-30"])
        self.assertEqual(PS.confirmed(two, kst("2026-12-30T17:00"), "us")["dates"], ["2026-12-29"])

    def test_chart_asks_naver_for_about_800_days_of_daily_bars(self):
        urls = []
        with patch.object(PS.S, "_json", lambda url: urls.append(url) or [row("2026-12-30", 100, 101, 99, 100)]):
            item = PS._chart("item/005930", kst("2026-12-30T17:00"))
            PS._chart("index/KOSPI", kst("2026-12-30T17:00"))
        self.assertEqual(item["dates"], ["2026-12-30"])
        self.assertTrue(urls[0].endswith("/chart/domestic/item/005930/day?startDateTime=20241021&endDateTime=20261230"), urls[0])
        self.assertIn("/chart/domestic/index/KOSPI/day?", urls[1])

    def test_us_chart_asks_the_foreign_chart_with_new_york_dates(self):
        urls = []
        with patch.object(PS.S, "_json", lambda url: urls.append(url) or [row("2026-12-29", 100.5, 101, 99, 100.25), row("2026-12-30", 100.5, 101, 99, 100.25)]):
            early = PS._chart("item/AAPL.O", kst("2026-12-31T06:30"), "us")      # 뉴욕 30일 16:30: 30일 봉은 아직 굳지 않았다
            late = PS._chart("index/.INX", kst("2026-12-31T07:00"), "us")        # 뉴욕 30일 17:00
        self.assertEqual((early["dates"], late["dates"]), (["2026-12-29"], ["2026-12-29", "2026-12-30"]))
        self.assertTrue(urls[0].endswith("/chart/foreign/item/AAPL.O/day?startDateTime=20241021&endDateTime=20261230"), urls[0])
        self.assertTrue(urls[1].endswith("/chart/foreign/index/.INX/day?startDateTime=20241021&endDateTime=20261230"), urls[1])
        self.assertEqual({market: PS.INDEX[market] for market in PS.MARKETS}, {"kr": "index/KOSPI", "us": "index/.INX"})

    def test_slot_is_the_latest_weekday_close(self):
        for now, want in (("2026-12-30T16:39", "2026-12-29T16:40"), ("2026-12-30T16:40", "2026-12-30T16:40"),
                          ("2026-12-30T23:59", "2026-12-30T16:40"), ("2027-01-02T10:00", "2027-01-01T16:40"),   # 토요일
                          ("2027-01-03T20:00", "2027-01-01T16:40"), ("2027-01-04T09:00", "2027-01-01T16:40"),   # 일요일 · 월요일 아침
                          ("2027-01-04T16:40", "2027-01-04T16:40")):
            self.assertEqual(PS.slot(kst(now)), kst(want), now)

    def test_us_slot_is_the_latest_new_york_weekday_close(self):
        for now, want in (("2026-12-30T16:59", "2026-12-29T17:00"), ("2026-12-30T17:00", "2026-12-30T17:00"),
                          ("2027-01-02T10:00", "2027-01-01T17:00"), ("2027-01-03T23:00", "2027-01-01T17:00"),   # 토요일 · 일요일
                          ("2027-01-04T16:59", "2027-01-01T17:00"), ("2027-01-04T17:00", "2027-01-04T17:00")):
            self.assertEqual(PS.slot(ny(now), "us"), ny(want), now)
        # 한국 시간으로 물으면: 겨울(표준시)엔 한국 아침 7시, 여름(서머타임)엔 아침 6시에 굳는다
        self.assertEqual(PS.slot(kst("2026-12-31T06:59"), "us"), ny("2026-12-29T17:00"))
        self.assertEqual(PS.slot(kst("2026-12-31T07:00"), "us"), ny("2026-12-30T17:00"))
        self.assertEqual(PS.slot(kst("2026-07-01T05:59"), "us"), ny("2026-06-29T17:00"))
        self.assertEqual(PS.slot(kst("2026-07-01T06:00"), "us"), ny("2026-06-30T17:00"))
        self.assertEqual(PS.slot(kst("2026-07-01T06:00"), "us").utcoffset(), timedelta(hours=-4))
        self.assertEqual(PS.slot(kst("2026-12-31T07:00"), "us").utcoffset(), timedelta(hours=-5))
        # 한국 토요일 아침은 뉴욕 금요일 저녁: 금요일 것이 굳는다
        self.assertEqual(PS.slot(kst("2027-01-09T07:00"), "us"), ny("2027-01-08T17:00"))


class ShapeTest(unittest.TestCase):
    def test_overlay_points_move_to_chart_bars_and_clip_at_the_left_edge(self):
        found = hit(overlays=[
            {"name": "넥라인", "points": [(150, 10.0), (299, 20.0)]},                    # 차트(뒤 200봉) 안: 번호만 100 민다
            {"name": "저항선", "points": [(50, 100.0), (150, 200.0), (299, 200.0)]},     # 왼쪽 밖에서 들어온다: 0번 봉에서 자른다
            {"name": "골격", "points": [(90, 1.0), (100, 2.0), (120, 3.0)]},             # 딱 왼쪽 끝에 점이 있으면 그 점부터
            {"name": "옛 선", "points": [(10, 1.0), (90, 2.0)]},                         # 통째로 밖: 뺀다
            {"name": "깨진 선", "points": [(200, float("nan")), (250, 5.0)]},            # 숫자가 아닌 값: 뺀다
            {"name": "한 점", "points": [(20, 1.0), (299, 2.0)][1:]},                    # 점이 둘이 안 되면 뺀다
        ])
        self.assertEqual(PS.overlay_points(found, 200), [
            {"name": "넥라인", "points": [[50, 10.0], [199, 20.0]]},
            {"name": "저항선", "points": [[0, 150.0], [50, 200.0], [199, 200.0]]},
            {"name": "골격", "points": [[0, 2.0], [20, 3.0]]}])
        # 상장한 지 얼마 안 돼 탐지 구간과 차트가 같은 봉이면 번호가 그대로다
        short = hit(ctx=120, overlays=[{"name": "지지선", "points": [(0, 5.0), (119, 6.0)]}])
        self.assertEqual(PS.overlay_points(short, 120), [{"name": "지지선", "points": [[0, 5.0], [119, 6.0]]}])

    def test_found_in_keeps_matched_patterns_with_the_last_200_bars(self):
        data = bars("2026-12-30", 250, close=1234.0)
        data["close"][-1] = 1234.5
        hits = {"double_bottom": hit(91.26, overlays=[{"name": "넥라인", "points": [(150, 1300.0), (299, 1300.0)]}]),
                "triangle": hit(70, matched=False), "wedge": hit(float("nan")),
                "flag": hit(55.04, summary="깃발", summary_en="")}
        out = PS.found_in(stock("005930", "삼성전자"), data, hits)
        self.assertEqual(list(out), ["double_bottom", "flag"])        # 맞은 것만, 화면 순서로
        first = out["double_bottom"]
        self.assertEqual((first["code"], first["name"], first["market"], first["score"]), ("005930", "삼성전자", "KOSPI", 91.3))
        self.assertEqual((len(first["dates"]), first["dates"][-1]), (200, "2026-12-30"))
        self.assertEqual(first["dates"], data["dates"][-200:])
        self.assertEqual({len(first[k]) for k in "ohlc"}, {200})
        self.assertEqual((first["o"][0], first["h"][0], first["l"][0], first["c"][-1]), (1234, 1234.5, 1233.5, 1234.5))
        self.assertIs(type(first["o"][0]), int)                       # 원 단위 값은 정수로
        self.assertEqual(first["overlays"], [{"name": "넥라인", "points": [[50, 1300.0], [199, 1300.0]]}])
        self.assertEqual(out["flag"]["summary_en"], "깃발")            # 영어 요약이 없으면 한국어 요약
        self.assertEqual(PS.found_in(stock("005930"), data, {}), {})
        self.assertNotIn("name_en", first)                             # 한국 종목의 영어 이름은 응답 때 이름 사전에서 붙인다
        self.assertNotIn("url", first)

    def test_found_in_keeps_us_names_links_and_cents(self):
        data = bars("2026-12-30", 250, close=123.456)
        apple = {"code": "BRK.B", "reuters": "BRKb", "name": "버크셔 해서웨이", "name_en": "Berkshire Hathaway", "market": "NYSE",
                 "cap": 1e12, "url": PS.US_STOCK_URL + "BRKb", "rest": True}
        one = PS.found_in(apple, data, {"flag": hit(70)})["flag"]
        self.assertEqual((one["code"], one["name"], one["name_en"], one["market"], one["url"]),
                         ("BRK.B", "버크셔 해서웨이", "Berkshire Hathaway", "NYSE", "https://m.stock.naver.com/worldstock/stock/BRKb"))
        self.assertEqual(one["c"][-1], 123.46)                         # 달러는 센트까지
        self.assertEqual(set(one), {"code", "name", "name_en", "market", "url", "score", "summary", "summary_en", "overlays",
                                    "dates", "o", "h", "l", "c"})      # 고를 때만 쓴 값(cap·reuters·rest)은 싣지 않는다
        no_english = PS.found_in({**apple, "name_en": None}, data, {"flag": hit(70)})["flag"]
        self.assertNotIn("name_en", no_english)

    def test_rank_orders_by_score_one_listing_per_company(self):
        def found(code, score, key="double_bottom"):
            return {key: {"code": code, "score": score}}
        rows = [found("000010", 50), found("000015", 70), found("000020", 90), found("000030", 60), found("000040", 10),
                found("000050", 95, key="flag")]
        with patch.object(PS, "TOP", 3):
            patterns, counts = PS.rank(rows)
        self.assertEqual([m["code"] for m in patterns["double_bottom"]], ["000020", "000015", "000030"])   # 000010 은 000015 와 같은 회사
        self.assertEqual(counts["double_bottom"], 4)                   # 맞은 회사 수(보여 주는 수가 아니라)
        self.assertEqual(([m["code"] for m in patterns["flag"]], counts["flag"]), (["000050"], 1))
        self.assertEqual(set(patterns), set(PS.KEYS))
        self.assertEqual((patterns["triangle"], counts["triangle"]), ([], 0))


class CollectTest(ScanCase):
    NOW = kst("2026-12-30T17:00")

    def run_collect(self, picks, charts, found):
        """picks: 훑을 종목, charts: {코드: 봉 묶음 | 예외}, found: {코드: 탐지 결과}"""
        detector = FakeDetector(found)
        asked = []

        def chart(kind, now, market="kr"):
            asked.append(kind)
            if kind == "index/KOSPI":
                return bars("2026-12-30", 400, close=2600.0)
            got = charts[kind.removeprefix("item/")]
            if isinstance(got, Exception):
                raise got
            return got

        with patch.object(PS, "_detector", return_value=detector), patch.object(PS, "_chart", chart), \
                patch.object(PS, "listing", return_value=picks), patch.object(PS, "universe", lambda rows: rows):
            data = PS.collect(self.NOW)
        return data, detector, asked

    def test_collect_counts_skipped_and_failed_and_ranks_matches(self):
        codes = [f"{n:06d}" for n in range(10, 210, 10)]              # 20종목
        picks = [stock(code, cap=1000 - i) for i, code in enumerate(codes)]
        charts = {code: bars("2026-12-30", 250, close=float(int(code))) for code in codes}
        charts["000030"] = bars("2026-12-30", 59, close=30.0)         # 갓 상장: 봉이 모자라다
        charts["000040"] = bars("2026-12-29", 250, close=40.0)        # 그날 거래가 없었다(거래정지)
        charts["000050"] = OSError("timeout")                          # 한 종목의 오류
        line = {"name": "넥라인", "points": [(150, 100.0), (299, 100.0)]}
        found = {"000010": {"double_bottom": hit(60, overlays=[line]), "flag": hit(40)},
                 "000020": {"double_bottom": hit(90, overlays=[line])},
                 "000030": {"double_bottom": hit(99)}, "000040": {"double_bottom": hit(99)},   # 건너뛴 종목은 탐지기에 가지 않는다
                 "000060": {"triangle": hit(75, matched=False)}}
        data, detector, asked = self.run_collect(picks, charts, found)
        self.assertEqual(asked, ["index/KOSPI"] + [f"item/{code}" for code in codes])
        self.assertEqual((data["universe"], data["scanned"], data["skipped"], data["failed"]), (20, 17, 2, 1))
        self.assertEqual((data["day"], data["partial"], data["errors"], data["v"]), ("2026-12-30", False, [], PS.VERSION))
        self.assertEqual(len(detector.index_seen), PS.INDEX_BARS)      # 코스피는 뒤쪽 300봉만 비교에 쓴다
        self.assertEqual([m["code"] for m in data["patterns"]["double_bottom"]], ["000020", "000010"])
        self.assertEqual(data["counts"], {**{key: 0 for key in PS.KEYS}, "double_bottom": 2, "flag": 1})
        self.assertIsNotNone(datetime.fromisoformat(data["at"]).utcoffset())
        self.assertTrue(PS._valid(data))
        self.assertEqual(json.loads(json.dumps(data, allow_nan=False)), data)
        self.assertEqual(PS._progress, {"kr": (20, 20), "us": (0, 0)})

    def test_collect_marks_partial_and_refuses_thin_results(self):
        codes = [f"{n:06d}" for n in range(10, 210, 10)]
        picks = [stock(code) for code in codes]

        def charts(broken):
            return {code: OSError("down") if i in broken else bars("2026-12-30", 250, close=float(int(code)))
                    for i, code in enumerate(codes)}
        ok, _, _ = self.run_collect(picks, charts({3, 7}), {})                          # 2/20 실패: 90% 받음
        self.assertEqual((ok["failed"], ok["partial"], ok["errors"]), (2, False, []))
        partial, _, _ = self.run_collect(picks, charts({3, 7, 11}), {})                 # 3/20 실패: 덜 받았다고 적는다
        self.assertEqual((partial["failed"], partial["partial"], partial["errors"]), (3, True, ["partial"]))
        self.assertTrue(PS._valid(partial))
        with self.assertRaisesRegex(RuntimeError, "절반"):
            self.run_collect(picks, charts(set(range(1, 12))), {})                      # 11/20 실패: 결과를 내지 않는다

    def test_collect_stops_early_when_the_source_is_down(self):
        codes = [f"{n:06d}" for n in range(10, 410, 10)]
        picks = [stock(code) for code in codes]
        charts = {code: OSError("down") for code in codes}
        asked = []

        def chart(kind, now, market="kr"):
            asked.append(kind)
            if kind == "index/KOSPI":
                return bars("2026-12-30", 400)
            raise charts[kind.removeprefix("item/")]
        with patch.object(PS, "_detector", return_value=FakeDetector({})), patch.object(PS, "_chart", chart), \
                patch.object(PS, "listing", return_value=picks), patch.object(PS, "universe", lambda rows: rows):
            with self.assertRaisesRegex(RuntimeError, "하나도"):
                PS.collect(self.NOW)
        self.assertEqual(len(asked), 1 + PS.PROBE)                     # 처음 16종목만 두드리고 그만둔다

    def test_collect_scans_the_us_market_with_its_own_list_chart_and_index(self):
        picks = [{"code": "AAPL", "reuters": "AAPL.O", "name": "애플", "name_en": "Apple", "market": "NASDAQ", "cap": 4e12,
                  "url": PS.US_STOCK_URL + "AAPL.O", "rest": True},
                 {"code": "BRK.B", "reuters": "BRKb", "name": "버크셔 해서웨이", "name_en": "Berkshire Hathaway", "market": "NYSE",
                  "cap": 1e12, "url": PS.US_STOCK_URL + "BRKb", "rest": True}]
        asked = []

        def chart(kind, now, market="kr"):
            asked.append((market, kind))
            return bars("2026-12-30", 400, close=5900.0 if kind.startswith("index/") else 1.0 if kind.endswith("AAPL.O") else 2.0)

        detector = FakeDetector({"000001": {"flag": hit(81)}, "000002": {"flag": hit(64), "wedge": hit(50)}})
        with patch.object(PS, "_detector", return_value=detector), patch.object(PS, "_chart", chart), \
                patch.object(PS, "us_listing", return_value=picks) as us_listing, patch.object(PS, "us_universe", lambda rows: rows), \
                patch.object(PS, "listing", side_effect=AssertionError("한국 목록을 받으면 안 된다")):
            data = PS.collect(ny("2026-12-30T17:05"), market="us")
        us_listing.assert_called_once_with()
        # 지수는 S&P 500, 종목 시세는 화면용 코드(BRK.B)가 아니라 네이버 주소에 쓰는 코드(BRKb)로 받는다
        self.assertEqual(asked, [("us", "index/.INX"), ("us", "item/AAPL.O"), ("us", "item/BRKb")])
        self.assertEqual((data["day"], data["universe"], data["scanned"], data["errors"]), ("2026-12-30", 2, 2, []))
        self.assertEqual([(m["code"], m["name_en"], m["url"][-6:]) for m in data["patterns"]["flag"]],
                         [("AAPL", "Apple", "AAPL.O"), ("BRK.B", "Berkshire Hathaway", "k/BRKb")])
        self.assertEqual(data["counts"]["wedge"], 1)
        self.assertTrue(PS._valid(data, "us"))
        self.assertFalse(PS._valid(data, "kr"))
        self.assertEqual(PS._progress, {"kr": (0, 0), "us": (2, 2)})
        with patch.object(PS, "_detector", return_value=detector), patch.object(PS, "_chart", lambda kind, now, market="kr": bars("2026-12-30", 1)):
            with self.assertRaisesRegex(ValueError, "S&P 500"):
                PS.collect(ny("2026-12-30T17:05"), market="us")

    def test_collect_needs_an_index_and_a_universe(self):
        with patch.object(PS, "_detector", return_value=FakeDetector({})), \
                patch.object(PS, "_chart", return_value=bars("2026-12-30", 1)), patch.object(PS, "listing", return_value=[]):
            with self.assertRaisesRegex(ValueError, "코스피"):
                PS.collect(self.NOW)
        with patch.object(PS, "_detector", return_value=FakeDetector({})), \
                patch.object(PS, "_chart", return_value=bars("2026-12-30", 300)), patch.object(PS, "listing", return_value=[]):
            with self.assertRaisesRegex(ValueError, "종목"):
                PS.collect(self.NOW)


class StoreTest(ScanCase):
    def test_valid_accepts_what_collect_makes_and_rejects_anything_else(self):
        good = result("2026-12-30", "2026-12-30T17:02:00+09:00", matches={"double_bottom": [match()]})
        self.assertTrue(PS._valid(good))
        self.assertTrue(PS._valid(json.loads(json.dumps(good))))       # 파일에 다녀와도

        def broken(change):
            data = json.loads(json.dumps(good))
            change(data)
            return data
        first = lambda d: d["patterns"]["double_bottom"][0]
        for name, change in {
            "다른 판": lambda d: d.update(v=PS.VERSION + 1),
            "시간대 없는 시각": lambda d: d.update(at="2026-12-30T17:02:00"),
            "날짜가 아님": lambda d: d.update(day="어제"),
            "모르는 오류": lambda d: d.update(errors=["boom"]),
            "모양이 빠짐": lambda d: d["patterns"].pop("flag"),
            "모르는 모양": lambda d: d["counts"].update(nope=1),
            "음수": lambda d: d.update(scanned=-1),
            "수보다 많은 종목": lambda d: d["counts"].update(double_bottom=0),
            "너무 많은 종목": lambda d: (d["patterns"].update(double_bottom=[match()] * (PS.TOP + 1)), d["counts"].update(double_bottom=99)),
            "이상한 코드": lambda d: first(d).update(code="5930"),
            "이름 없음": lambda d: first(d).update(name=""),
            "모르는 시장": lambda d: first(d).update(market="NYSE"),
            "점수가 글자": lambda d: first(d).update(score="높음"),
            "길이가 다른 봉": lambda d: first(d)["c"].pop(),
            "0원": lambda d: first(d)["l"].__setitem__(3, 0),
            "봉이 너무 많음": lambda d: first(d).update({**match(n=PS.CHART_BARS + 1)}),
            "날짜가 아닌 봉": lambda d: first(d)["dates"].__setitem__(0, "2026-13-40"),
            "차트 밖의 선": lambda d: first(d)["overlays"][0]["points"].__setitem__(1, [30, 120]),
            "점 하나뿐인 선": lambda d: first(d)["overlays"][0].update(points=[[3, 120]]),
            "선의 값이 글자": lambda d: first(d)["overlays"][0]["points"].__setitem__(0, [3, "x"]),
            "목록이 아님": lambda d: d.update(patterns=[]),
        }.items():
            self.assertFalse(PS._valid(broken(change)), name)
        for junk in (None, [], "text", {}, {"v": PS.VERSION}):
            self.assertFalse(PS._valid(junk))

    def test_load_reads_a_valid_file_and_ignores_the_rest(self):
        PS.load()                                                       # 파일이 없어도 그대로
        self.assertIsNone(PS._DATA["kr"]["at"])
        good = result("2026-12-30", "2026-12-30T17:02:00+09:00", matches={"double_bottom": [match()]})
        PS._save(good)
        path = PS.PATHS["kr"]
        self.assertFalse(path.with_name(path.name + ".tmp").exists())
        PS.load()
        self.assertEqual(PS._DATA["kr"], good)
        self.assertIsNone(PS._DATA["us"]["at"])                         # 다른 시장은 그대로
        with patch.object(PS, "_DATA", {market: dict(PS._EMPTY) for market in PS.MARKETS}):
            path.write_text(json.dumps({**good, "v": PS.VERSION + 1}), encoding="utf-8")   # 예전 형식
            PS.load()
            self.assertIsNone(PS._DATA["kr"]["at"])
            path.write_text("{ 깨진 파일", encoding="utf-8")
            PS.load()
            self.assertIsNone(PS._DATA["kr"]["at"])

    def test_each_market_has_its_own_file_and_its_own_rules(self):
        korea = result("2026-12-30", "2026-12-30T17:02:00+09:00", matches={"double_bottom": [match()]})
        america = result("2026-12-30", "2026-12-31T07:03:00+09:00", matches={"flag": [us_match(), us_match("BRK.B", "버크셔 해서웨이", "Berkshire Hathaway", "NYSE", "BRKb")]})
        self.assertTrue(PS._valid(america, "us"))
        self.assertTrue(PS._valid(json.loads(json.dumps(america)), "us"))
        self.assertFalse(PS._valid(america, "kr"))                      # 미국 저장본은 한국 것으로 읽히지 않는다
        self.assertFalse(PS._valid(korea, "us"))

        def broken(change):
            data = json.loads(json.dumps(america))
            change(data["patterns"]["flag"][0])
            return data
        for name, change in {
            "한국 종목코드": lambda m: m.update(code="005930"), "소문자 코드": lambda m: m.update(code="aapl"),
            "한국 거래소": lambda m: m.update(market="KOSPI"), "빈 영어 이름": lambda m: m.update(name_en=""),
            "다른 사이트 주소": lambda m: m.update(url="https://example.com/AAPL.O"),
            "비슷한 다른 사이트 주소": lambda m: m.update(url=PS.US_STOCK_URL.replace("naver", "never") + "AAPL.O"),
            "주소가 글자가 아님": lambda m: m.update(url=None),
            "주소에 다른 글자": lambda m: m.update(url=PS.US_STOCK_URL + "AAPL.O?x=1"),
            "0달러": lambda m: m["l"].__setitem__(0, 0),
        }.items():
            self.assertFalse(PS._valid(broken(change), "us"), name)
        self.assertTrue(PS._valid(broken(lambda m: m.pop("name_en")), "us"))        # 영어 이름은 없어도 된다
        self.assertFalse(PS._valid({**korea, "patterns": {**korea["patterns"], "double_bottom": [{**match(), "url": PS.US_STOCK_URL + "X"}]}}))   # 한국 종목에 바깥 주소는 없다
        PS._save(korea)
        PS._save(america, "us")
        self.assertEqual(sorted(p.name for p in PS.PATHS["kr"].parent.iterdir()), ["patterns-us.json", "patterns.json"])
        PS.PATHS["kr"].write_text("{ 깨진 파일", encoding="utf-8")       # 한 시장의 파일이 깨져도 다른 시장은 읽는다
        PS.load()
        self.assertEqual((PS._DATA["kr"]["at"], PS._DATA["us"]), (None, america))

    def test_save_refuses_nan(self):
        bad = result("2026-12-30", "2026-12-30T17:02:00+09:00", matches={"flag": [{**match(), "score": float("nan")}]})
        with self.assertRaises(ValueError):
            PS._save(bad)
        self.assertFalse(PS.PATHS["kr"].exists())


class RefreshTest(ScanCase):
    """한 시장(한국)의 하루 한 번 갱신. 다른 시장이 끼어들지 않게 한국만 켜 둔다(둘이 함께 도는 것은 TwoMarketsTest)."""

    def setUp(self):
        super().setUp()
        self.index_day = "2026-12-29"
        self.asked, self.collected = [], []
        self.collect_errors = []

        def chart(kind, now, market="kr"):
            self.asked.append(kind)
            return bars(self.index_day, 300)

        def collect(now, index=None, market="kr"):
            self.collected.append(index["dates"][-1])
            return result(index["dates"][-1], now.isoformat(timespec="seconds"), errors=self.collect_errors)

        for target, value in (("_chart", chart), ("collect", collect), ("_detector", lambda: object()), ("MARKETS", ("kr",))):
            p = patch.object(PS, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(PS.threading, "Thread", InlineThread)
        p.start()
        self.addCleanup(p.stop)

    def test_scans_once_per_trading_day(self):
        first = kst("2026-12-29T17:00")
        PS.refresh_soon(first)                                           # 처음 켰다: 훑는다
        self.assertEqual(self.collected, ["2026-12-29"])
        self.assertEqual(json.loads(PS.PATHS["kr"].read_text(encoding="utf-8"))["day"], "2026-12-29")
        self.assertFalse(PS.PATHS["us"].exists())
        self.assertEqual((PS.view()["status"], PS.view()["refreshing"], PS._running), ("ready", False, None))
        PS.refresh_soon(first + timedelta(minutes=5))                    # 10분 안에는 다시 묻지 않는다
        PS.refresh_soon(first + timedelta(hours=3))                      # 같은 날: 이미 확인했다
        PS.refresh_soon(kst("2026-12-30T16:39"))                         # 다음 날 장 마감 전
        self.assertEqual(self.asked, ["index/KOSPI"])
        self.index_day = "2026-12-30"
        PS.refresh_soon(kst("2026-12-30T16:41"))                         # 새 일봉이 굳었다: 훑는다
        self.assertEqual(self.collected, ["2026-12-29", "2026-12-30"])
        PS.refresh_soon(kst("2026-12-31T16:41"))                         # 휴장일: 코스피 일봉이 그대로라 확인만 한다
        PS.refresh_soon(kst("2026-12-31T19:00"))                         # 같은 확정 시각을 또 묻지 않는다
        self.assertEqual(self.collected, ["2026-12-29", "2026-12-30"])
        self.assertEqual(self.asked, ["index/KOSPI"] * 3)
        self.assertEqual(PS._RETRY["kr"].fails, 0)

    def test_restart_with_todays_result_does_not_scan_again(self):
        PS._save(result("2026-12-29", "2026-12-29T16:45:00+09:00"))
        PS.load()
        PS.refresh_soon(kst("2026-12-29T20:00"))
        self.assertEqual((self.asked, self.collected), (["index/KOSPI"], []))
        self.assertEqual(PS._checked["kr"], kst("2026-12-29T16:40"))
        # 시간대가 다른 now 가 와도 한국 시간으로 본다
        PS.refresh_soon(datetime.fromisoformat("2026-12-29T12:30:00+00:00"))   # = 21:30 KST
        self.assertEqual(self.asked, ["index/KOSPI"])

    def test_failure_keeps_the_last_result_and_backs_off(self):
        good = result("2026-12-29", "2026-12-29T16:45:00+09:00", matches={"double_bottom": [match()]})
        PS._DATA["kr"] = good
        start = kst("2026-12-30T16:41")
        self.index_day = "2026-12-30"
        with patch.object(PS, "collect", side_effect=OSError("down")) as collect:
            PS.refresh_soon(start)
            self.assertEqual(PS._DATA["kr"]["errors"], ["refresh_failed"])
            self.assertEqual(PS._DATA["kr"]["patterns"], good["patterns"])     # 직전 결과는 그대로 보여 준다
            self.assertEqual((PS.view()["status"], PS._running), ("stale", None))
            self.assertFalse(PS.PATHS["kr"].exists())
            PS.refresh_soon(start + timedelta(minutes=9))
            self.assertEqual(collect.call_count, 1)
            PS.refresh_soon(start + timedelta(minutes=10))               # 10분 뒤 다시
            self.assertEqual(collect.call_count, 2)
            PS.refresh_soon(start + timedelta(minutes=29))               # 두 번 실패: 20분을 기다린다
            self.assertEqual(collect.call_count, 2)
            PS.refresh_soon(start + timedelta(minutes=30))
            self.assertEqual(collect.call_count, 3)
            PS._RETRY["kr"].fails = 30                                   # 오래 실패해도 2시간보다 길게 쉬지 않는다
            PS.refresh_soon(start + timedelta(minutes=30) + PS.MAX_WAIT - timedelta(minutes=1))
            self.assertEqual(collect.call_count, 3)
            PS.refresh_soon(start + timedelta(minutes=30) + PS.MAX_WAIT)
            self.assertEqual(collect.call_count, 4)
        PS._tried["kr"] = None
        PS.refresh_soon(start + timedelta(hours=5))                      # 출처가 돌아왔다
        self.assertEqual((PS._DATA["kr"]["day"], PS._DATA["kr"]["errors"], PS._RETRY["kr"].fails), ("2026-12-30", [], 0))
        self.assertEqual(PS.view()["status"], "ready")

    def test_first_scan_failure_is_reported_as_unavailable(self):
        with patch.object(PS, "_chart", side_effect=OSError("down")):
            PS.refresh_soon(kst("2026-12-30T10:00"))
        view = PS.view("double_bottom")
        self.assertEqual((view["status"], view["at"], view["errors"], view["matches"]), ("unavailable", None, ["refresh_failed"], []))
        self.assertEqual(self.collected, [])

    def test_partial_result_is_shown_and_retried(self):
        self.collect_errors = ["partial"]
        start = kst("2026-12-29T17:00")
        PS.refresh_soon(start)
        self.assertEqual((PS.view()["status"], PS._RETRY["kr"].fails, len(self.collected)), ("partial", 1, 1))
        self.assertTrue(PS.PATHS["kr"].exists())
        PS.refresh_soon(start + timedelta(minutes=9))
        self.assertEqual(len(self.collected), 1)
        self.collect_errors = []
        PS.refresh_soon(start + timedelta(minutes=10))                   # 같은 날이어도 덜 받은 것은 다시 훑는다
        self.assertEqual((PS.view()["status"], PS._RETRY["kr"].fails, len(self.collected)), ("ready", 0, 2))

    def test_disk_failure_does_not_publish_an_unsaved_result(self):
        good = result("2026-12-28", "2026-12-28T16:45:00+09:00")
        PS._DATA["kr"] = good
        with patch.object(PS.os, "replace", side_effect=OSError("disk full")):
            PS.refresh_soon(kst("2026-12-29T17:00"))
        self.assertEqual((PS._DATA["kr"]["day"], PS._DATA["kr"]["errors"]), ("2026-12-28", ["refresh_failed"]))

    def test_missing_numpy_turns_only_this_page_off(self):
        with patch.object(PS, "_detector", side_effect=ImportError("No module named 'numpy'")):
            PS.refresh_soon(kst("2026-12-29T17:00"))
        self.assertEqual((PS._DATA["kr"]["errors"], self.asked, PS._running), (["detector_missing"], [], None))
        self.assertEqual(PS.view()["status"], "unavailable")
        self.assertEqual(PS.status()["kr"], {"at": None, "day": None, "scanned": 0, "errors": ["detector_missing"]})

    def test_does_not_start_twice(self):
        for busy in ("kr", "us"):                                        # 어느 시장이든 훑는 중이면 새로 시작하지 않는다
            PS._running = busy
            PS.refresh_soon(kst("2026-12-29T17:00"))
            self.assertEqual((self.asked, PS._running), ([], busy))


class TwoMarketsTest(ScanCase):
    """두 시장이 함께 돌 때: 한 번에 한 시장씩, 시장마다 자기 시계·자기 실패 횟수·자기 저장본."""

    def setUp(self):
        super().setUp()
        self.index_day = {"kr": "2026-12-29", "us": "2026-12-28"}
        self.asked, self.collected, self.clocks = [], [], []
        self.down: set[str] = set()

        def chart(kind, now, market="kr"):
            self.asked.append((market, kind))
            if market in self.down:
                raise OSError("down")
            return bars(self.index_day[market], 300)

        def collect(now, index=None, market="kr"):
            self.collected.append((market, index["dates"][-1]))
            self.clocks.append((market, now.utcoffset()))
            matches = {"flag": [us_match()]} if market == "us" else {"double_bottom": [match()]}
            return result(index["dates"][-1], now.astimezone(KST).isoformat(timespec="seconds"), matches=matches)

        InlineThread.names = []
        for target, value in (("_chart", chart), ("collect", collect), ("_detector", lambda: object())):
            p = patch.object(PS, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(PS.threading, "Thread", InlineThread)
        p.start()
        self.addCleanup(p.stop)

    def test_first_start_scans_korea_then_the_us(self):
        start = kst("2026-12-29T17:00")                                  # 뉴욕은 29일 03:00: 굳은 마지막 봉은 28일 것
        PS.refresh_soon(start)
        self.assertEqual((self.collected, self.asked), ([("kr", "2026-12-29")], [("kr", "index/KOSPI")]))   # 한 번에 한 시장만
        self.assertEqual(PS.view(market="us")["status"], "loading")
        PS.refresh_soon(start + timedelta(minutes=1))                    # 다음 부름(1분 뒤)에 미국
        self.assertEqual(self.collected, [("kr", "2026-12-29"), ("us", "2026-12-28")])
        self.assertEqual(self.asked, [("kr", "index/KOSPI"), ("us", "index/.INX")])
        self.assertEqual(InlineThread.names, ["patterns-kr", "patterns-us"])
        # 훑기에는 그 시장의 시각을 넘긴다(일봉을 받을 날짜와 '오늘 봉이 굳었나'를 그 시장 날짜로 보게)
        self.assertEqual(self.clocks, [("kr", timedelta(hours=9)), ("us", timedelta(hours=-5))])
        self.assertEqual({market: json.loads(PS.PATHS[market].read_text(encoding="utf-8"))["day"] for market in PS.MARKETS},
                         {"kr": "2026-12-29", "us": "2026-12-28"})
        self.assertTrue(PS._valid(json.loads(PS.PATHS["us"].read_text(encoding="utf-8")), "us"))
        self.assertEqual(PS.status(), {"kr": {"at": "2026-12-29T17:00:00+09:00", "day": "2026-12-29", "scanned": 320, "errors": []},
                                       "us": {"at": "2026-12-29T17:01:00+09:00", "day": "2026-12-28", "scanned": 320, "errors": []}})
        self.assertEqual((PS.view("flag", "us")["counts"]["flag"], PS.view("flag", "kr")["counts"]["flag"]), (1, 0))   # 시장끼리 섞이지 않는다
        for later in (2, 11, 180):                                       # 둘 다 그날 것을 가졌다: 더 묻지 않는다
            PS.refresh_soon(start + timedelta(minutes=later))
        self.assertEqual(len(self.asked), 2)
        self.assertEqual((PS._checked["kr"], PS._checked["us"]), (kst("2026-12-29T16:40"), ny("2026-12-28T17:00")))

    def test_each_market_follows_its_own_clock(self):
        PS.refresh_soon(kst("2026-12-29T17:00"))
        PS.refresh_soon(kst("2026-12-29T17:01"))
        del self.asked[:], self.collected[:]
        self.index_day = {"kr": "2026-12-30", "us": "2026-12-29"}
        PS.refresh_soon(kst("2026-12-30T06:59"))                         # 뉴욕 29일 16:59: 아직
        self.assertEqual(self.asked, [])
        PS.refresh_soon(kst("2026-12-30T07:00"))                         # 뉴욕 29일 17:00: 미국만 훑는다
        self.assertEqual(self.collected, [("us", "2026-12-29")])
        PS.refresh_soon(kst("2026-12-30T16:39"))                         # 한국은 장 마감 전
        self.assertEqual(len(self.asked), 1)
        PS.refresh_soon(kst("2026-12-30T16:40"))                         # 한국 일봉이 굳었다: 한국만 훑는다
        self.assertEqual(self.collected, [("us", "2026-12-29"), ("kr", "2026-12-30")])
        self.assertEqual(self.asked, [("us", "index/.INX"), ("kr", "index/KOSPI")])
        # 뉴욕 휴장일(지수 일봉이 그대로): 확인만 하고 훑지 않는다. 같은 확정 시각은 또 묻지 않는다
        PS.refresh_soon(kst("2026-12-31T07:00"))
        PS.refresh_soon(kst("2026-12-31T12:00"))
        self.assertEqual(self.asked[2:], [("us", "index/.INX")])
        self.assertEqual(len(self.collected), 2)
        self.assertEqual(PS._checked["us"], ny("2026-12-30T17:00"))

    def test_one_market_failing_does_not_block_the_other(self):
        self.down = {"kr"}
        start = kst("2026-12-29T17:00")
        PS.refresh_soon(start)                                           # 한국: 실패
        PS.refresh_soon(start + timedelta(minutes=1))                    # 한국은 10분을 기다리는 중: 미국이 돈다
        self.assertEqual((PS.view(market="kr")["status"], PS.view(market="us")["status"]), ("unavailable", "ready"))
        self.assertEqual(self.collected, [("us", "2026-12-28")])
        PS.refresh_soon(start + timedelta(minutes=10))                   # 한국만 다시 해 본다
        self.assertEqual(self.asked, [("kr", "index/KOSPI"), ("us", "index/.INX"), ("kr", "index/KOSPI")])
        self.assertEqual((PS._RETRY["kr"].fails, PS._RETRY["us"].fails), (2, 0))   # 실패 횟수도 시장마다 따로 센다
        PS.refresh_soon(start + timedelta(minutes=29))                   # 두 번 실패: 20분을 기다린다
        self.assertEqual(len(self.asked), 3)
        self.down = set()
        PS.refresh_soon(start + timedelta(minutes=30))
        self.assertEqual((PS.view(market="kr")["status"], self.collected[-1]), ("ready", ("kr", "2026-12-29")))
        self.assertTrue(PS.PATHS["kr"].exists() and PS.PATHS["us"].exists())

    def test_us_failures_back_off_on_their_own_count(self):
        self.down = {"us"}
        start = kst("2026-12-29T17:00")
        PS.refresh_soon(start)                                           # 한국: 성공
        PS.refresh_soon(start + timedelta(minutes=1))                    # 미국: 실패(1번째)
        self.assertEqual((PS.view(market="kr")["status"], PS.view(market="us")["status"]), ("ready", "unavailable"))
        self.assertEqual((PS._RETRY["kr"].fails, PS._RETRY["us"].fails), (0, 1))
        us_asked = lambda: sum(1 for market, _ in self.asked if market == "us")
        PS.refresh_soon(start + timedelta(minutes=10))                   # 미국을 해 본 지 9분: 아직
        self.assertEqual(us_asked(), 1)
        PS.refresh_soon(start + timedelta(minutes=11))                   # 10분 뒤 다시(2번째 실패)
        self.assertEqual((us_asked(), PS._RETRY["us"].fails), (2, 2))
        PS.refresh_soon(start + timedelta(minutes=30))                   # 두 번 실패했으니 20분을 기다린다(한국의 실패 횟수 0 으로 셈하지 않는다)
        self.assertEqual(us_asked(), 2)
        PS.refresh_soon(start + timedelta(minutes=31))
        self.assertEqual((us_asked(), PS._RETRY["us"].fails, PS._RETRY["kr"].fails), (3, 3, 0))
        self.assertEqual(sum(1 for market, _ in self.asked if market == "kr"), 1)   # 한국은 그동안 다시 묻지 않았다
        self.assertFalse(PS.PATHS["us"].exists())
        self.down = set()
        PS.refresh_soon(start + timedelta(minutes=71))                   # 세 번 실패: 40분 뒤
        self.assertEqual((PS.view(market="us")["status"], PS._RETRY["us"].fails, self.collected[-1]), ("ready", 0, ("us", "2026-12-28")))

    def test_nothing_else_starts_while_one_market_is_being_scanned(self):
        held = []

        class HeldThread(InlineThread):                                  # 시작만 하고 끝나지 않는 스레드
            def start(self):
                held.append(self)

        start = kst("2026-12-29T17:00")
        with patch.object(PS.threading, "Thread", HeldThread):
            PS.refresh_soon(start)
            self.assertEqual((PS._running, len(held)), ("kr", 1))
            self.assertEqual((PS.view(market="kr")["refreshing"], PS.view(market="us")["refreshing"]), (True, False))
            for later in (1, 2, 30):
                PS.refresh_soon(start + timedelta(minutes=later))        # 한국을 훑는 동안에는 미국도 시작하지 않는다
            self.assertEqual(len(held), 1)
            held[0].target(*held[0].args)                                # 한국이 끝났다
            self.assertIsNone(PS._running)
            PS.refresh_soon(start + timedelta(minutes=31))
            self.assertEqual((PS._running, [t.args[2] for t in held]), ("us", ["kr", "us"]))
            self.assertEqual((PS.view(market="kr")["refreshing"], PS.view(market="us")["refreshing"]), (False, True))


class ViewTest(ScanCase):
    def test_view_reports_state_counts_and_matches(self):
        empty = PS.view()
        self.assertEqual((empty["status"], empty["refreshing"], empty["progress"], empty["at"]), ("loading", False, None, None))
        self.assertEqual(empty["keys"], list(PS.KEYS))
        self.assertEqual(empty["counts"], {key: 0 for key in PS.KEYS})
        self.assertEqual((empty["top"], empty["mega"], empty["liquid"]), (PS.TOP, PS.MEGA, PS.LIQUID))
        self.assertEqual((empty["market"], empty["markets"]), ("kr", ["kr", "us"]))   # 시장을 안 주면 한국
        self.assertNotIn("caps", empty)
        self.assertNotIn("matches", empty)

        PS._DATA["kr"] = result("2026-12-30", "2026-12-30T17:02:00+09:00",
                                matches={"double_bottom": [match(), match("000660", "SK하이닉스", 70.0)]})
        summary = PS.view()
        self.assertEqual((summary["status"], summary["day"], summary["scanned"], summary["universe"]), ("ready", "2026-12-30", 320, 330))
        self.assertEqual(summary["counts"]["double_bottom"], 2)
        self.assertNotIn("matches", summary)                            # 요약에는 차트 봉을 싣지 않는다
        with patch.object(PS.N, "en", lambda name: {"삼성전자": "Samsung Electronics"}.get(name)):
            one = PS.view("double_bottom")
        self.assertEqual(one["pattern"], "double_bottom")
        self.assertEqual([(m["code"], m["name_en"]) for m in one["matches"]], [("005930", "Samsung Electronics"), ("000660", None)])
        self.assertEqual(one["matches"][0]["overlays"], match()["overlays"])
        self.assertEqual(PS.view("flag")["matches"], [])
        self.assertNotIn("name_en", PS._DATA["kr"]["patterns"]["double_bottom"][0])   # 저장본은 건드리지 않는다

        PS._running, PS._progress["kr"] = "kr", (120, 330)
        busy = PS.view()
        self.assertEqual((busy["refreshing"], busy["progress"]), (True, {"done": 120, "total": 330}))
        other = PS.view(market="us")                                    # 다른 시장은 훑는 중이 아니다
        self.assertEqual((other["refreshing"], other["progress"], other["status"]), (False, None, "loading"))
        PS._progress["kr"] = (0, 0)
        self.assertIsNone(PS.view()["progress"])                        # 종목 수를 알기 전

    def test_view_of_the_us_market(self):
        PS._DATA["kr"] = result("2026-12-30", "2026-12-30T17:02:00+09:00", matches={"double_bottom": [match()]})
        PS._DATA["us"] = result("2026-12-30", "2026-12-31T07:03:00+09:00", matches={"flag": [
            us_match(), us_match("BRK.B", "버크셔 해서웨이", "Berkshire Hathaway", "NYSE", "BRKb", 60.0)]})
        del PS._DATA["us"]["patterns"]["flag"][1]["name_en"]            # 영어 이름을 못 받은 종목
        summary = PS.view(market="us")
        self.assertEqual((summary["market"], summary["markets"], summary["caps"], summary["day"]), ("us", ["kr", "us"], PS.US_TOP, "2026-12-30"))
        self.assertNotIn("mega", summary)
        self.assertEqual((summary["counts"]["flag"], summary["counts"]["double_bottom"]), (2, 0))   # 한국 결과와 섞이지 않는다
        with patch.object(PS.N, "en", side_effect=AssertionError("미국 종목은 한국 이름 사전을 뒤지지 않는다")):
            one = PS.view("flag", "us")
        self.assertEqual([(m["code"], m["name"], m["name_en"], m["market"], m["url"]) for m in one["matches"]], [
            ("AAPL", "애플", "Apple", "NASDAQ", "https://m.stock.naver.com/worldstock/stock/AAPL.O"),
            ("BRK.B", "버크셔 해서웨이", None, "NYSE", "https://m.stock.naver.com/worldstock/stock/BRKb")])
        self.assertEqual(one["matches"][0]["c"][-1], 105.5)
        self.assertEqual(PS.view("double_bottom", "us")["matches"], [])
        self.assertEqual([m["code"] for m in PS.view("double_bottom", "kr")["matches"]], ["005930"])

    def test_api_serves_summary_and_one_pattern(self):
        PS._DATA["kr"] = result("2026-12-30", "2026-12-30T17:02:00+09:00", matches={"double_bottom": [match()]})
        PS._DATA["us"] = result("2026-12-30", "2026-12-31T07:03:00+09:00", matches={"flag": [us_match()]})
        client = TestClient(server.app)
        self.addCleanup(client.close)
        summary = client.get("/api/patterns")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.headers["cache-control"], "no-store")
        self.assertEqual((summary.json()["status"], summary.json()["counts"]["double_bottom"]), ("ready", 1))
        self.assertEqual(summary.json()["market"], "kr")                 # 시장을 안 주면 한국(예전 주소 그대로)
        self.assertNotIn("matches", summary.json())
        for key in PS.KEYS:
            response = client.get("/api/patterns", params={"pattern": key})
            self.assertEqual((response.status_code, response.json()["pattern"]), (200, key), key)
        one = client.get("/api/patterns?pattern=double_bottom").json()
        self.assertEqual([(m["code"], m["name_en"], len(m["dates"])) for m in one["matches"]], [("005930", "Samsung Electronics", 30)])
        unknown = client.get("/api/patterns?pattern=__proto__")
        self.assertEqual((unknown.status_code, unknown.headers["cache-control"]), (404, "no-store"))
        self.assertIn("error", unknown.json())
        # 미국
        us = client.get("/api/patterns?market=us")
        self.assertEqual((us.status_code, us.headers["cache-control"], us.json()["market"]), (200, "no-store", "us"))
        self.assertEqual((us.json()["counts"]["flag"], us.json()["counts"]["double_bottom"], us.json()["caps"]), (1, 0, PS.US_TOP))
        flag = client.get("/api/patterns", params={"market": "us", "pattern": "flag"}).json()
        self.assertEqual([(m["code"], m["name_en"], m["market"], m["url"]) for m in flag["matches"]],
                         [("AAPL", "Apple", "NASDAQ", "https://m.stock.naver.com/worldstock/stock/AAPL.O")])
        self.assertEqual(client.get("/api/patterns?market=kr&pattern=flag").json()["matches"], [])
        for market in ("jp", "KR", "", "__proto__", "us,kr"):
            wrong = client.get("/api/patterns", params={"market": market, "pattern": "flag"})
            self.assertEqual((wrong.status_code, wrong.headers["cache-control"]), (404, "no-store"), market)
            self.assertIn("error", wrong.json())
        self.assertEqual(client.get("/api/patterns?market=us&pattern=nope").status_code, 404)
        self.assertEqual(client.get("/api/health").json()["patterns"], {
            "kr": {"at": "2026-12-30T17:02:00+09:00", "day": "2026-12-30", "scanned": 320, "errors": []},
            "us": {"at": "2026-12-31T07:03:00+09:00", "day": "2026-12-30", "scanned": 320, "errors": []}})


class PageTest(unittest.TestCase):
    def test_page_and_menus_are_wired(self):
        self.assertIn("patterns.html", server.EN_META)
        english = server.page_html("patterns.html", "en")
        self.assertIn('<html lang="en">', english)
        self.assertIn("<title>Korean &amp; US Stock Chart Patterns", english)
        korean = server.page_html("patterns.html", "ko")
        self.assertIn('<html lang="ko">', korean)
        self.assertIn("<title>차트 패턴 · worker", korean)
        for script in ("patterns-guide.js", "patterns.js"):
            self.assertRegex(english, rf'<script src="{re.escape(script)}\?v=\w+"></script>')
        self.assertNotIn("ask.js", english)
        # 들어가는 곳은 맨 위 탭 '차트' 하나다(휴대폰에서는 아래 막대). 대시보드 안 메뉴(왼쪽 카테고리 · 윗줄 · 휴대폰 칩)에는 두지 않는다
        tabs = (ROOT / "web" / "workspace-nav.js").read_text(encoding="utf-8")
        self.assertEqual(tabs.count('["patterns", "차트", "Charts", "candles", "patterns.html"]'), 1)
        self.assertLess(tabs.index('["screener",'), tabs.index('["patterns",'))
        self.assertLess(tabs.index('["patterns",'), tabs.index('["politics",'))
        self.assertNotIn("patterns.html", (ROOT / "web" / "index.html").read_text(encoding="utf-8"))
        self.assertNotIn("patterns.html", (ROOT / "web" / "mobile.js").read_text(encoding="utf-8"))
        self.assertIn('candles:', (ROOT / "web" / "common.js").read_text(encoding="utf-8"))
        self.assertIn('"Charts": "图表"', (ROOT / "web" / "i18n-zh.js").read_text(encoding="utf-8"))

    def test_page_knows_every_market_and_exchange_the_server_serves(self):
        page = (ROOT / "web" / "patterns.html").read_text(encoding="utf-8")
        script = (ROOT / "web" / "patterns.js").read_text(encoding="utf-8")
        self.assertIn('<nav id="cpMarket"', page)
        markets = re.search(r"const MARKETS = \{(.*?)\};", script, re.S).group(1)
        self.assertEqual(tuple(re.findall(r"(\w+): \[", markets)), PS.MARKETS)        # 화면의 시장 단추 = 서버가 아는 시장
        exchanges = re.search(r"const EXCHANGES = \{(.*?)\};", script, re.S).group(1)
        self.assertEqual(set(re.findall(r"(\w+): \[", exchanges)), {e for market in PS.MARKETS for e in PS.EXCHANGES[market]})
        self.assertIn("api/patterns?market=${mk}", script)
        # 미국 종목이 잇는 바깥 화면은 한 곳뿐이고(네이버 종목 화면), 서버가 저장본을 읽을 때 그 주소인지 확인한다
        self.assertEqual(PS.US_STOCK_URL, "https://m.stock.naver.com/worldstock/stock/")

    def test_every_pattern_has_a_name_a_picture_and_a_guide_on_the_page(self):
        script = (ROOT / "web" / "patterns.js").read_text(encoding="utf-8")
        guide = (ROOT / "web" / "patterns-guide.js").read_text(encoding="utf-8")
        groups = re.search(r"const GROUPS = \[(.*?)\n  \];", script, re.S).group(1)
        self.assertEqual(tuple(re.findall(r'"([a-z0-9_]+)"', groups)), PS.KEYS)    # 화면 순서 = 서버 순서
        for key in PS.KEYS:
            self.assertRegex(script, rf'\n    {key}: \["[^"]+", "[^"]+",', key)
            self.assertRegex(guide, rf'(?<![a-z0-9_]){key}(?![a-z0-9_])', key)
        # 탐지기가 그리는 선 이름은 모두 화면이 아는 이름이다(영어 이름·색이 정해져 있다)
        source = (ROOT / "terminal" / "patterns.py").read_text(encoding="utf-8")
        names = set(re.findall(r'"name": "([^"]+)"', source))
        self.assertGreaterEqual(len(names), 10)
        lines = re.search(r"const LINES = \{(.*?)\n  \};", script, re.S).group(1)
        for name in names:
            self.assertIn(f'"{name}": [', lines, name)


class RealDetectorTest(ScanCase):
    def test_moving_average_line_reaches_the_last_bar(self):
        """원본과 다른 한 곳: 150일선을 마지막 봉까지 잇는다(원본은 5봉 간격이라 끝이 최대 4봉 모자랐다)."""
        import numpy as np
        from terminal import patterns
        from tests.test_patterns import _df, _stage2_series
        values = np.arange(23, dtype=float)
        self.assertEqual([i for i, _ in patterns._line_points(values, 0, 23)], [0, 5, 10, 15, 20, 22])
        self.assertEqual([i for i, _ in patterns._line_points(values, 2, 23)], [2, 7, 12, 17, 22])    # 딱 떨어지면 덧붙이지 않는다
        self.assertEqual(patterns._line_points(values, 0, 0), [])
        values[22] = np.nan
        self.assertEqual([i for i, _ in patterns._line_points(values, 0, 23)], [0, 5, 10, 15, 20])    # 값이 없는 점은 뺀다
        closes, volume = _stage2_series()
        found = patterns.detect_stage2_early(patterns._prep(_df(closes, volume=volume)))
        self.assertTrue(found.matched, found.summary)
        average = next(o for o in found.overlays if o["name"] == "150일선(≈30주선)")
        self.assertEqual(average["points"][-1][0], len(closes) - 1)
        self.assertAlmostEqual(average["points"][-1][1], float(np.mean(closes[-150:])), places=6)

    def test_a_real_match_survives_the_whole_path(self):
        """진짜 탐지기로 끝까지: 숫자로 만든 역헤드 앤 숄더·쌍바닥이 찾기 → 순위 → 저장 → 읽기 → 응답까지 간다."""
        import numpy as np
        from tests.test_patterns import _seg
        closes = np.concatenate([_seg(125, 125, 40), _seg(125, 90, 25), _seg(90, 100, 20), _seg(100, 86.9, 20),
                                 _seg(86.9, 104, 20), _seg(104, 90, 20), _seg(90, 103.5, 14)])   # tests/test_patterns.py 의 숫자열
        days = weekdays("2026-12-30", len(closes))
        item = [row(day, c, c * 1.006, c * 0.994, c) for day, c in zip(days, (float(x) for x in closes))]
        index = [row(day, 2600, 2610, 2590, 2600) for day in days]
        pages = {"KOSPI": [{"itemCode": "005930", "stockName": "삼성전자", "stockEndType": "stock",
                            "marketValueRaw": "500", "accumulatedTradingValueRaw": "10"}],
                 "KOSDAQ": [{"itemCode": "247540", "stockName": "에코프로비엠", "stockEndType": "stock",
                             "marketValueRaw": "50", "accumulatedTradingValueRaw": "5"}]}

        def fake(url):
            if "/marketValue/" in url:
                stocks = pages["KOSPI" if "/KOSPI?" in url else "KOSDAQ"]
                return {"totalCount": len(stocks), "stocks": stocks}
            if "/index/KOSPI/" in url:
                return index
            return item if "/item/005930/" in url else index               # 다른 종목은 평평한 봉: 아무 모양도 아니다

        with patch.object(PS.S, "_json", fake), patch.object(PS.threading, "Thread", InlineThread):
            PS.refresh_soon(kst("2026-12-30T17:00"))
        got = PS._DATA["kr"]
        self.assertEqual((got["errors"], got["day"], got["universe"], got["scanned"]), ([], "2026-12-30", 2, 2))
        self.assertEqual((got["counts"]["inv_head_shoulders"], got["counts"]["double_bottom"]), (1, 1))
        saved = json.loads(PS.PATHS["kr"].read_text(encoding="utf-8"))
        self.assertTrue(PS._valid(saved))
        with patch.object(PS, "_DATA", {market: dict(PS._EMPTY) for market in PS.MARKETS}):
            PS.load()
            found = PS.view("inv_head_shoulders")["matches"]
        self.assertEqual([(m["code"], m["name_en"], len(m["dates"])) for m in found], [("005930", "Samsung Electronics", len(closes))])
        one = found[0]
        self.assertTrue(0 <= one["score"] <= 100)
        self.assertTrue(one["summary"] and one["summary_en"] and not re.search("[가-힣]", one["summary_en"]))
        self.assertIn("넥라인", [o["name"] for o in one["overlays"]])
        for overlay in one["overlays"]:
            self.assertTrue(all(0 <= i < len(closes) for i, _ in overlay["points"]), overlay)
        self.assertEqual(one["c"][-1], round(float(closes[-1]), 2))

    def test_a_real_us_match_survives_the_whole_path(self):
        """진짜 탐지기로 미국도 끝까지: 네이버 미국 목록 → 해외 일봉 → 찾기 → 저장(patterns-us.json) → 읽기 → 응답."""
        import numpy as np
        from tests.test_patterns import _seg
        closes = np.concatenate([_seg(125, 125, 40), _seg(125, 90, 25), _seg(90, 100, 20), _seg(100, 86.9, 20),
                                 _seg(86.9, 104, 20), _seg(104, 90, 20), _seg(90, 103.5, 14)])
        days = weekdays("2026-12-30", len(closes))
        item = [row(day, c, c * 1.006, c * 0.994, c) for day, c in zip(days, (float(x) for x in closes))]
        index = [row(day, 5900.25, 5910.5, 5890.75, 5900.25) for day in days]
        pages = {"NASDAQ": [us_row("AAPL", "애플", "Apple Inc", 4_000_000_000_000, "AAPL.O"),
                            us_row("QQQ", "인베스코 QQQ", "Invesco QQQ Trust", 300_000_000_000, "QQQ.O", kind="etf")],
                 "NYSE": [us_row("BRK B", "버크셔 해서웨이 Class B", "Berkshire Hathaway Inc Class B", 1_000_000_000_000, "BRKb")],
                 "AMEX": [us_row("SPY", "SPDR S&P 500", "SPDR S&P 500 ETF Trust", 600_000_000_000, kind="etf")]}
        asked = []

        def fake(url):
            asked.append(url)
            if "/marketValue?" in url:
                stocks = pages[re.search(r"/stock/exchange/(\w+)/", url).group(1)]
                return {"totalCount": len(stocks), "stocks": stocks}
            self.assertIn("/chart/foreign/", url)                           # 한국 일봉 주소로 묻지 않는다
            return item if "/item/BRKb/" in url else index                  # 애플은 평평한 봉: 아무 모양도 아니다

        now = kst("2026-12-31T07:05")                                       # 뉴욕 30일 17:05: 30일 일봉이 굳었다
        with patch.object(PS.S, "_json", fake), patch.object(PS.threading, "Thread", InlineThread), patch.object(PS, "MARKETS", ("us",)):
            PS.refresh_soon(now)
        got = PS._DATA["us"]
        self.assertEqual((got["errors"], got["day"], got["universe"], got["scanned"]), ([], "2026-12-30", 2, 2))
        self.assertEqual((got["counts"]["inv_head_shoulders"], got["counts"]["double_bottom"]), (1, 1))
        self.assertIsNone(PS._DATA["kr"]["at"])
        self.assertTrue(any("/chart/foreign/index/.INX/day?" in url and url.endswith("endDateTime=20261230") for url in asked), asked[:2])
        self.assertTrue(any("/chart/foreign/item/AAPL.O/day?" in url for url in asked))
        self.assertFalse(PS.PATHS["kr"].exists())
        saved = json.loads(PS.PATHS["us"].read_text(encoding="utf-8"))
        self.assertTrue(PS._valid(saved, "us"))
        with patch.object(PS, "_DATA", {market: dict(PS._EMPTY) for market in PS.MARKETS}):
            PS.load()
            found = PS.view("inv_head_shoulders", "us")["matches"]
            self.assertEqual(PS.view("inv_head_shoulders", "kr")["matches"], [])
        self.assertEqual([(m["code"], m["name"], m["name_en"], m["market"], m["url"], len(m["dates"])) for m in found],
                         [("BRK.B", "버크셔 해서웨이", "Berkshire Hathaway", "NYSE", "https://m.stock.naver.com/worldstock/stock/BRKb", len(closes))])
        one = found[0]
        self.assertTrue(one["summary"] and one["summary_en"] and not re.search("[가-힣]", one["summary_en"]))
        self.assertEqual(one["c"][-1], round(float(closes[-1]), 2))
        self.assertTrue(all(round(x, 2) == x for k in "ohlc" for x in one[k]))      # 달러 값은 센트까지
        # 같은 때 한국 시계로는 아직 31일 장중이다: 미국을 훑을 때 한국 규칙(16:40)이 끼어들지 않았다
        self.assertEqual(one["dates"][-1], "2026-12-30")


if __name__ == "__main__":
    unittest.main()
