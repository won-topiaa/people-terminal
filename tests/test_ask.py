import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import requests
from fastapi.testclient import TestClient

import server
from terminal import ask
from terminal import ask_limits


def sse(*events):
    return [f"data: {json.dumps(event, ensure_ascii=False)}" for event in events]


def stream(lines):
    """An HTTP response whose body is split into lines by the real requests reader, as the API sends it (raw UTF-8)."""
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.lines = lines

    def iter_lines(**kwargs):
        real = requests.Response()
        real.raw = io.BytesIO("\n".join(lines).encode() + b"\n")
        return real.iter_lines(**kwargs)
    mock.iter_lines.side_effect = iter_lines
    return mock


def response(content, reason="end_turn", usage=None):
    """Stream content blocks the way the Messages API does: deltas for text, tool input and thinking."""
    usage = usage or {}
    lines = sse({"type": "message_start", "message": {"content": [], "usage": {
        k: v for k, v in usage.items() if k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}}})
    for index, block in enumerate(content):
        kind = block["type"]
        if kind == "text":
            lines += sse({"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}},
                         {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": block["text"]}},
                         *({"type": "content_block_delta", "index": index, "delta": {"type": "citations_delta", "citation": c}}
                           for c in block.get("citations", [])))
        elif kind in ("tool_use", "server_tool_use"):
            lines += sse({"type": "content_block_start", "index": index, "content_block": {**block, "input": {}}},
                         {"type": "content_block_delta", "index": index,
                          "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}})
        elif kind == "thinking":
            lines += sse({"type": "content_block_start", "index": index, "content_block": {"type": "thinking", "thinking": ""}},
                         {"type": "content_block_delta", "index": index, "delta": {"type": "thinking_delta", "thinking": block["thinking"]}},
                         {"type": "content_block_delta", "index": index,
                          "delta": {"type": "signature_delta", "signature": block["signature"][:1]}},
                         {"type": "content_block_delta", "index": index,
                          "delta": {"type": "signature_delta", "signature": block["signature"][1:]}})
        else:
            lines += sse({"type": "content_block_start", "index": index, "content_block": block})
        lines += ["", "event: content_block_stop", *sse({"type": "content_block_stop", "index": index})]
    delta = {"output_tokens": usage.get("output_tokens", 0)}
    if "web_search_requests" in usage:
        delta["server_tool_use"] = {"web_search_requests": usage["web_search_requests"]}
    lines += sse({"type": "ping"}, {"type": "message_delta", "delta": {"stop_reason": reason}, "usage": delta},
                 {"type": "message_stop"})
    return stream(lines)


class AskTest(unittest.TestCase):
    def setUp(self):
        no_cache = patch.object(server, "ASK_ANSWERS", ask.AnswerCache(ttl=0))
        no_cache.start()
        self.addCleanup(no_cache.stop)

    def test_snapshot_gives_site_data_in_the_answer_language(self):
        data = {"now": "2026-12-04T21:21:00+09:00", "retail": {"deposit": {"date": "2026-12-03", "value": 904695, "w1": 6.3}},
                "macro": [{"key": "btc", "change_pct": -1.57, "note": "업비트 원화 시세, 오전 9시 대비"}],
                "life": {"rates": {"base": {"value": 3.25, "changed": "2026-11-26"}}},
                "filings": {"items": [{"date": "20261204", "corp": "엘에스일렉트릭", "corp_en": "LS ELECTRIC",
                                       "summary_ko": "공급 계약 증액", "summary_en": "Supply contract raised"}]},
                "leaders": {"KR": [{"name": "삼성전자", "name_en": "Samsung Electronics", "code": "005930", "price": 190900,
                                    "change_pct": -5.02, "url": "https://example.org"}]},
                "foreign": {"rows": [{"code": "005930", "net": -2758.6, "net5": 18388.5}]},
                "briefing": {"clusters": [{"headline": "급락", "headline_en": "Plunge", "articles": [{"title": "코스피 5% 급락"}]}]}}
        ko, en = ask.snapshot(data, "ko"), ask.snapshot(data, "en")
        self.assertEqual(en["top_stocks"], [{"name": "Samsung Electronics", "code": "005930", "price": 190900, "change_pct": -5.02,
                                             "foreign_net": "-275.86 billion won", "foreign_net_5d": "1.84 trillion won"}])
        self.assertEqual((ko["top_stocks"][0]["name"], ko["filings"]["items"][0]["summary"]), ("삼성전자", "공급 계약 증액"))
        self.assertEqual(en["filings"]["items"][0]["company"], "LS ELECTRIC")
        self.assertEqual(en["briefing"]["domestic_news"], [{"headline": "Plunge", "summary": None}])
        self.assertEqual(ko["briefing"]["domestic_news"][0]["titles"], ["코스피 5% 급락"])
        self.assertEqual((ko["top_stocks"][0]["foreign_net"], ko["top_stocks"][0]["foreign_net_5d"]), ("-2,759억원", "1조 8,388억원"))
        self.assertEqual((ko["retail"]["deposit"]["value"], ko["korea_rates"]["base"]["value"]), ("90조 4,695억원", 3.25))
        self.assertEqual(ko["macro"][0]["note"], data["macro"][0]["note"])
        data["macro"][0].update(value=71098000.0, usd={"value": 52215.07, "change_pct": 1.03, "note": "Coinbase BTC-USD"})
        ko, en = ask.snapshot(data, "ko"), ask.snapshot(data, "en")
        self.assertEqual((ko["macro"][0]["value"], ko["macro"][0]["usd"]["value"]), (71098000.0, 52215.07))
        self.assertEqual({k: en["macro"][0][k] for k in ("value", "change_pct", "currency", "upbit_krw", "note")},
                         {"value": 52215.07, "change_pct": 1.03, "currency": "USD", "upbit_krw": 71098000.0,
                          "note": "Coinbase BTC-USD"})
        self.assertEqual((ko["weekdays"]["2026-12-04"], en["weekdays"]["2026-12-05"]), ("금", "Sat"))
        self.assertEqual(ko["calendar_weeks"], {"this_week": {"start": "2026-11-30", "end": "2026-12-06"},
                                               "next_week": {"start": "2026-12-07", "end": "2026-12-13"}})
        january = ask.snapshot({"now": "2027-01-01"}, "en")
        self.assertEqual(january["calendar_weeks"], {"this_week": {"start": "2026-12-28", "end": "2027-01-03"},
                                                    "next_week": {"start": "2027-01-04", "end": "2027-01-10"}})

    def test_snapshot_includes_todays_earnings_and_prompt_states_limits(self):
        data = {"now": "2026-12-13T09:00:00+09:00", "earnings_releases": {"items": [
            {"corp": "삼성전자", "corp_en": "Samsung Electronics", "country": "KR", "code": "005930",
             "materials": [{"title": "영업실적", "summary_ko": "매출 80조 원", "source": "DART", "corrected": True}]},
            {"corp": "엔비디아", "corp_en": "Nvidia", "country": "US", "code": "NVDA",
             "materials": [{"title": "Nvidia reports results", "summary_en": "Revenue rose.", "source": "Yahoo Finance RSS"}]}]}}
        ko, en = ask.snapshot(data, "ko"), ask.snapshot(data, "en")
        self.assertEqual(ko["earnings_today"][0]["materials"][0], {"title": "영업실적", "summary": "매출 80조 원",
                                                                   "source": "DART", "corrected": True})
        self.assertEqual(ko["earnings_today"][1]["materials"][0]["summary"], "Revenue rose.")
        self.assertEqual(en["earnings_today"][1]["company"], "Nvidia")
        rules = ask.system_blocks(None, "ko")[0]["text"]
        self.assertIn("outside the 25 US companies", rules)
        self.assertIn("Do not use web_search or infer its quote or valuation", rules)
        self.assertIn("Investors, Global liquidity and Politics pages", rules)

    def test_lookup_supports_us_stock_details_and_rejects_other_overseas_stocks(self):
        search = Mock(side_effect=[
            [{"code": "AAPL.O", "nation": "USA"}],
            [{"code": "IBM.N", "nation": "USA"}],
        ])
        domestic = Mock()
        us_stock = Mock(side_effect=lambda query, results: (
            {"code": "AAPL", "name": "애플", "name_en": "Apple", "price": 338.65, "per": "37.73배",
             "pbr": "43.90배", "dividend_yield": "0.32%", "market_cap_usd": "4조 9,213억 USD"}
            if query == "Apple" else None
        ))
        result = ask._lookup("Apple", search, domestic, us_stock)
        self.assertEqual(result["code"], "AAPL")
        self.assertNotIn("other_matches", result)
        self.assertEqual(ask._stock_view(result, True)["per"], "37.73x")
        unsupported = ask._lookup("IBM", search, domestic, us_stock)
        self.assertTrue(unsupported["unsupported_overseas"])
        self.assertIn("not enough data", ask._stock_view(unsupported, True)["note"])
        domestic.assert_not_called()
        self.assertEqual([call.args[0] for call in us_stock.call_args_list], ["Apple", "IBM"])

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
    @patch("terminal.ask._HTTP.post")
    def test_unlisted_overseas_stock_gets_fixed_insufficient_data_answer(self, post):
        post.return_value = response(
            [{"type": "tool_use", "id": "tool-1", "name": "stock_lookup", "input": {"query": "IBM"}}], "tool_use"
        )
        search = Mock(return_value=[{"code": "IBM.N", "nation": "USA"}])
        us_stock = Mock(return_value=None)
        events = []
        result = ask.answer([{"role": "user", "content": "What is IBM's PER?"}], None, search, Mock(), "en",
                            on_event=events.append, us_stock=us_stock)
        self.assertIn("not enough terminal data", result["parts"][0]["text"])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(events[-1], {"type": "text", "text": result["parts"][0]["text"]})
        us_stock.assert_called_once()

    def test_stock_view_spells_out_fractional_won_amounts(self):
        data = {"code": "035720", "net": -75.7, "net5": 33.4,
                "flows": [{"date": "20261202", "net": -0.7}, {"date": "20261203", "net": 10},
                          {"date": "20261204", "net": 0}]}
        ko, en = ask._stock_view(data, False), ask._stock_view(data, True)
        self.assertEqual((ko["foreign_net"], ko["foreign_net_5d"]), ("-75억 7,000만원", "33억 4,000만원"))
        self.assertEqual([f["net"] for f in ko["foreign_daily"]], ["-7,000만원", "10억원", "0원"])
        self.assertEqual((en["foreign_net"], en["foreign_net_5d"]), ("-7.57 billion won", "3.34 billion won"))

    def test_stock_view_gives_dollar_amounts_at_the_site_rate(self):
        """영어 화면 'Korean stocks in USD': 모델이 제 환율로 바꾸지 않게 사이트 환율·시각과 달러 금액을 미리 준다."""
        data = {"code": "005930", "price": 177800.0, "price_usd": 132.19, "high52": 380000.0, "low52": 106200.0, "dps": 5913.0,
                "net": -690.5, "net5": -24013.8, "fx": 1345.0, "fx_as_of": "2026-12-19T06:48:38+09:00"}
        view = ask._stock_view(data, True)
        self.assertEqual(view["usd_krw"]["rate"], 1345.0)
        self.assertEqual(view["usd_krw"]["as_of"], "2026-12-19T06:48:38+09:00")
        self.assertIn("Do not convert", view["usd_krw"]["note"])
        self.assertEqual((view["high52_usd"], view["low52_usd"], view["dps_usd"]), ("$282.53", "$78.96", "$4.40"))
        self.assertEqual((view["foreign_net_usd"], view["foreign_net_5d_usd"]), ("-$51.3 million", "-$1.79 billion"))
        self.assertNotIn("usd_krw", ask._stock_view({k: v for k, v in data.items() if k != "fx"}, True))

    def test_answer_cache_matches_wording_language_and_data(self):
        market = {"mode": "CLOSE", "briefing": {"at": "2026-12-04T15:40"}}
        key = lambda text, language="ko", data=market: ask.AnswerCache.key([{"role": "user", "content": text}], data, language)
        self.assertEqual(key("오늘 코스피는  어땠나요?"), key("오늘 코스피는 어땠나요"))
        self.assertNotEqual(key("KOSPI?"), key("KOSPI?", "en"))
        self.assertNotEqual(key("KOSPI?"), key("KOSPI?", data={**market, "briefing": {"at": "2026-12-04T18:00"}}))
        self.assertIsNone(ask.AnswerCache.key([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                                               {"role": "user", "content": "KOSPI?"}], market, "ko"))
        cache = ask.AnswerCache(ttl=10, size=1)
        with patch("terminal.ask.time.monotonic", return_value=0):
            cache.put("a", {"parts": [], "web_search_failed": True})
            self.assertIsNone(cache.get("a"))
            cache.put("a", {"parts": ["A"]})
            cache.put("b", {"parts": ["B"]})
            self.assertEqual((cache.get("a"), cache.get("b")), (None, {"parts": ["B"]}))
        with patch("terminal.ask.time.monotonic", return_value=10):
            self.assertIsNone(cache.get("b"))

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_EFFORT": ""})
    @patch("terminal.ask._HTTP.post")
    def test_stock_lookup_streams_text_and_citations(self, post):
        post.side_effect = [
            response([{"type": "tool_use", "id": "tool-1", "name": "stock_lookup", "input": {"query": "Samsung"}}], "tool_use"),
            response([{"type": "tool_use", "id": "tool-2", "name": "stock_lookup", "input": {"query": "000660"}}], "tool_use"),
            response([{"type": "text", "text": "Result", "citations": [
                {"type": "web_search_result_location", "url": "https://example.org/news", "title": "News"},
                {"type": "web_search_result_location", "url": "javascript:alert(1)", "title": "unsafe"}]}]),
        ]
        search = Mock(return_value=[{"code": "SSNLF", "nation": "USA"}, {"code": "005930", "name": "Samsung", "nation": "KOR"},
                                    {"code": "005935", "name": "Samsung Pref", "nation": "KOR"}])
        stock = Mock(side_effect=lambda code: {"code": code, "name": code, "naver": f"https://m.stock.naver.com/{code}",
                                               "as_of": "2026-12-04", "spark": [1, 2]})
        events = []
        result = ask.answer([{"role": "user", "content": "Samsung?"}], {"now": "2026-12-04"}, search, stock, "en", on_event=events.append)
        self.assertEqual(result["parts"][0]["citations"], [{"url": "https://example.org/news", "title": "News"}])
        self.assertEqual([s["url"] for s in result["site_sources"]], ["https://m.stock.naver.com/005930", "https://m.stock.naver.com/000660"])
        search.assert_called_once_with("Samsung")
        self.assertEqual([c.args[0] for c in stock.call_args_list], ["005930", "000660"])
        self.assertIn({"type": "status", "status": "stock"}, events)
        self.assertEqual(events[-1], {"type": "text", "text": "Result"})
        first = json.loads(post.call_args.kwargs["json"]["messages"][2]["content"][0]["content"])
        self.assertEqual(first["other_matches"], [{"code": "005935", "name": "Samsung Pref"}])
        self.assertNotIn("spark", first)
        sent = post.call_args.kwargs["json"]
        self.assertTrue(post.call_args.kwargs["stream"] and sent["stream"])
        self.assertEqual(sent["output_config"], {"effort": "medium"})
        self.assertEqual(sent["cache_control"], {"type": "ephemeral"})
        self.assertEqual([b.get("cache_control") for b in sent["system"]], [{"type": "ephemeral"}] * 2)
        self.assertIn("Write the whole answer in English", sent["system"][0]["text"])
        self.assertIn('"as_of":"2026-12-04"', sent["system"][1]["text"])
        self.assertEqual(sent["messages"][-1]["content"][0]["tool_use_id"], "tool-2")
        self.assertEqual(sent["messages"][-2]["content"], [{"type": "tool_use", "id": "tool-2", "name": "stock_lookup",
                                                           "input": {"query": "000660"}}])

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
    @patch("terminal.ask._HTTP.post")
    def test_pause_passes_streamed_blocks_back_unchanged(self, post):
        original = [{"type": "thinking", "thinking": "plan", "signature": "sig"},
                    {"type": "server_tool_use", "id": "srv-1", "name": "web_search", "input": {"query": "KOSPI"}},
                    {"type": "web_search_tool_result", "tool_use_id": "srv-1",
                     "content": {"type": "web_search_tool_result_error", "error_code": "unavailable"}}]
        found = {"type": "web_search_tool_result", "tool_use_id": "srv-2", "content": [
            {"type": "web_search_result", "url": "https://example.org/a", "title": "A"},
            {"type": "web_search_result", "url": "javascript:alert(1)", "title": "unsafe"}]}
        post.side_effect = [response(original, "pause_turn"), response([found, {"type": "text", "text": "Limited answer"}])]
        events = []
        result = ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "ko", on_event=events.append)
        self.assertTrue(result["web_search_failed"])
        self.assertEqual(result["search_results"], [{"url": "https://example.org/a", "title": "A"}])
        self.assertEqual(post.call_args.kwargs["json"]["messages"][-1]["content"], original)
        self.assertIn({"type": "status", "status": "web_search"}, events)

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
    @patch("terminal.ask._HTTP.post")
    def test_stream_preserves_spacing_and_requires_completion(self, post):
        content = [{"type": "text", "text": "First"}, {"type": "text", "text": " "},
                   {"type": "text", "text": "second"}]
        post.return_value = response(content)
        events = []
        result = ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en", on_event=events.append)
        self.assertEqual("".join(part["text"] for part in result["parts"]), "First second")
        self.assertEqual("".join(event["text"] for event in events), "First second")
        post.return_value = response(content)
        post.return_value = stream(post.return_value.lines[:-1])
        with self.assertRaisesRegex(ask.AskError, "incomplete_response"):
            ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
    @patch("terminal.ask._HTTP.post")
    def test_stream_keeps_unicode_line_separators_inside_events(self, post):
        text = "KOSPI\u2028news\u2029today\x85closed"
        post.return_value = response([{"type": "text", "text": text}])
        self.assertEqual(ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")["parts"][0]["text"],
                         text)

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
    @patch("terminal.ask._HTTP.post")
    def test_incomplete_or_failed_provider_is_not_success(self, post):
        post.return_value = response([{"type": "text", "text": "Cut off"}], "max_tokens")
        with self.assertLogs("terminal.ask", level="WARNING") as logs:
            with self.assertRaisesRegex(ask.AskError, "incomplete_response"):
                ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")
        self.assertIn("iteration 1: max_tokens", logs.output[0])
        post.return_value = response([{"type": "text", "text": "Cut off"}], "untrusted provider text")
        with self.assertLogs("terminal.ask", level="WARNING") as logs:
            with self.assertRaisesRegex(ask.AskError, "incomplete_response"):
                ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")
        self.assertIn("iteration 1: unknown", logs.output[0])
        self.assertNotIn("untrusted provider text", logs.output[0])
        post.return_value = stream(sse({"type": "error", "error": {"type": "overloaded_error"}}))
        with self.assertLogs("terminal.ask", level="WARNING") as logs:
            with self.assertRaisesRegex(ask.AskError, "provider_error"):
                ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")
        self.assertIn("overloaded_error", logs.output[0])
        post.return_value.raise_for_status.side_effect = ask.requests.HTTPError("failed")
        with self.assertRaisesRegex(ask.AskError, "provider_error"):
            ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")

    def test_local_gate_and_validation(self):
        client = TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 1234))
        question = {"messages": [{"role": "user", "content": "KOSPI?"}], "language": "en"}
        with patch.dict("os.environ", {"PT_AI_LOCAL": "0", "PT_AI_PUBLIC": "0", "ANTHROPIC_API_KEY": "test-key"}):
            self.assertFalse(client.get("/api/ask/status").json()["enabled"])
            self.assertEqual(client.post("/api/ask", json=question).status_code, 404)
        def streamed(*args, on_event, on_cost, max_usd, us_stock):
            on_event({"type": "text", "text": "O"})
            return {"parts": [{"text": "OK", "citations": []}]}

        with patch.dict("os.environ", {"PT_AI_LOCAL": "1", "PT_AI_PUBLIC": "0", "ANTHROPIC_API_KEY": "test-key"}), \
                patch.object(server.ASK, "answer", side_effect=streamed) as answer:
            self.assertTrue(client.get("/api/ask/status").json()["enabled"])
            self.assertEqual(client.post("/api/ask", json=question, headers={"origin": "https://evil.example"}).status_code, 404)
            self.assertEqual(client.post("/api/ask", json=question, headers={"x-forwarded-for": "1.2.3.4"}).status_code, 404)
            self.assertEqual(client.post("/api/ask", json={"messages": [{"role": "user", "content": " " }]}).status_code, 400)
            result = client.post("/api/ask", json=question, headers={"origin": "http://localhost"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual([json.loads(line) for line in result.text.splitlines()],
                             [{"type": "text", "text": "O"}, {"type": "done", "parts": [{"text": "OK", "citations": []}]}])
            answer.assert_called_once()
            self.assertIsNone(answer.call_args.kwargs["max_usd"])
            answer.side_effect = ask.AskError("incomplete_response")
            failed = client.post("/api/ask", json=question)
            self.assertEqual(failed.text.splitlines()[-1], json.dumps({"type": "error", "error": "incomplete_response"}))
            remote = TestClient(server.app, base_url="http://localhost", client=("192.0.2.1", 1234))
            self.assertEqual(remote.post("/api/ask", json=question).status_code, 404)
            rebinding = TestClient(server.app, base_url="http://evil.example", client=("127.0.0.1", 1234))
            self.assertEqual(rebinding.post("/api/ask", json=question).status_code, 404)

    def streamed_with_cost(self, *args, on_event, on_cost, max_usd, us_stock):
        self.assertEqual(max_usd, ask_limits.RESERVE_USD)
        on_cost(0.01)
        return {"parts": [{"text": "OK", "citations": []}]}

    def test_public_mode_limits_each_visitor_and_daily_budget(self):
        question = {"messages": [{"role": "user", "content": "KOSPI?"}], "language": "en"}
        last = lambda result: json.loads(result.text.splitlines()[-1])
        client = TestClient(server.app, base_url="https://workersterminal.com", client=("127.0.0.1", 1234))
        visitor = {"cf-connecting-ip": "203.0.113.7"}
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict("os.environ", {"PT_AI_LOCAL": "0", "PT_AI_PUBLIC": "1", "ANTHROPIC_API_KEY": "test-key"}), \
                patch.object(server, "_today", return_value="2026-12-04"), \
                patch.object(server.ASK, "answer", side_effect=self.streamed_with_cost) as answer:
            path = Path(folder) / "ask_budget.json"
            with patch.object(server, "AI_LIMITS", ask_limits.Limits(path, per_visitor=2, budget_usd=1.0)):
                self.assertEqual(client.get("/api/ask/status", headers=visitor).json(),
                                 {"enabled": True, "configured": True, "public": True, "limit": 2, "remaining": 2})
                self.assertEqual([last(client.post("/api/ask", json=question, headers=visitor))["remaining"] for _ in range(2)],
                                 [1, 0])
                refused = client.post("/api/ask", json=question, headers=visitor)
                self.assertEqual((refused.status_code, refused.json()), (429, {"error": "rate_limited", "remaining": 0}))
                self.assertEqual(last(client.post("/api/ask", json=question, headers={"cf-connecting-ip": "2001:db8:1:2::1"}))
                                 ["remaining"], 1)
                self.assertEqual(client.get("/api/ask/status", headers={"cf-connecting-ip": "2001:db8:1:2:ffff::9"})
                                 .json()["remaining"], 1)
                answer.side_effect = ask.AskError("provider_error")
                self.assertEqual(last(client.post("/api/ask", json=question, headers={"cf-connecting-ip": "198.51.100.2"})),
                                 {"type": "error", "error": "provider_error", "remaining": 2})
                answer.side_effect = self.streamed_with_cost
                long = {"messages": [{"role": "user", "content": "a" * 3000}, {"role": "assistant", "content": "b" * 3000},
                                     {"role": "user", "content": "KOSPI?"}]}
                client.post("/api/ask", json=long, headers={"cf-connecting-ip": "198.51.100.3"})
                self.assertEqual(answer.call_args.args[0], [{"role": "user", "content": "KOSPI?"}])
            self.assertEqual(json.loads(path.read_text()), {"date": "2026-12-04", "spent_usd": 0.04})

            # 다시 켜도 오늘 쓴 비용은 이어지고, 질문 하나의 최대 비용을 더하면 넘는 순간 멈춘다
            with patch.object(server, "AI_LIMITS", ask_limits.Limits(path, per_visitor=5, budget_usd=0.095)):
                self.assertEqual(client.post("/api/ask", json=question, headers=visitor).status_code, 200)
                with self.assertLogs("terminal.ask", level="WARNING"):
                    exhausted = client.post("/api/ask", json=question, headers=visitor)
                self.assertEqual((exhausted.status_code, exhausted.json()["error"]), (503, "budget_exhausted"))

        with patch.dict("os.environ", {"PT_AI_LOCAL": "0", "PT_AI_PUBLIC": "1", "ANTHROPIC_API_KEY": ""}):
            self.assertFalse(client.get("/api/ask/status", headers=visitor).json()["enabled"])
            self.assertEqual(client.post("/api/ask", json=question, headers=visitor).status_code, 404)

    def test_repeated_opening_question_is_answered_from_cache_for_free(self):
        lines = lambda result: [json.loads(line) for line in result.text.splitlines()]
        ask_ = lambda *turns, language="en": client.post("/api/ask", headers=visitor, json={
            "messages": [{"role": role, "content": text} for role, text in zip(("user", "assistant") * 2, turns)],
            "language": language})
        client = TestClient(server.app, base_url="https://workersterminal.com", client=("127.0.0.1", 1234))
        visitor = {"cf-connecting-ip": "203.0.113.7"}
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict("os.environ", {"PT_AI_LOCAL": "0", "PT_AI_PUBLIC": "1", "ANTHROPIC_API_KEY": "test-key"}), \
                patch.dict(server.state, {"payload": {"now": "2026-12-04T21:21", "mode": "CLOSE", "briefing": {"at": "15:40"}}}), \
                patch.object(server, "_today", return_value="2026-12-04"), \
                patch.object(server, "AI_LIMITS", ask_limits.Limits(Path(folder) / "budget.json", per_visitor=5, budget_usd=1.0)), \
                patch.object(server, "ASK_ANSWERS", ask.AnswerCache()), \
                patch.object(server.ASK, "answer", side_effect=self.streamed_with_cost) as answer:
            self.assertEqual(lines(ask_("KOSPI?"))[-1]["remaining"], 4)
            self.assertEqual(lines(ask_(" kospi ")), [{"type": "text", "text": "OK"}, {"type": "done", "cached": True, "remaining": 4,
                                                                                     "parts": [{"text": "OK", "citations": []}]}])
            self.assertEqual(answer.call_count, 1)
            ask_("KOSPI?", language="ko")
            ask_("Samsung?", "Down 5%.", "KOSPI?")
            server.state["payload"] = {**server.state["payload"], "briefing": {"at": "18:00"}}
            ask_("KOSPI?")
            self.assertEqual(answer.call_count, 4)

    def test_limits_cap_concurrency_and_group_ipv6(self):
        limits = ask_limits.Limits(Path(tempfile.gettempdir()) / "unused.json", per_visitor=5, budget_usd=1.0, concurrent=1)
        self.assertIsNone(limits.start("a", "2026-12-04"))
        self.assertEqual(limits.start("b", "2026-12-04"), "busy")
        limits.finish("a", "2026-12-04", "2026-12-04", 0)
        self.assertEqual(limits.remaining("a", "2026-12-04"), 5)
        self.assertIsNone(limits.start("b", "2026-12-04"))
        self.assertEqual(ask_limits.visitor("2001:db8:1:2:aaaa::1"), "2001:db8:1:2::/64")
        self.assertEqual(ask_limits.visitor("::ffff:203.0.113.7"), "203.0.113.7")
        self.assertIsNone(ask_limits.visitor("unknown"))

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_HAIKU_MODEL": "claude-haiku-5-5"})
    @patch("terminal.ask._HTTP.post")
    def test_each_call_reports_its_estimated_cost(self, post):
        search = [{"type": "server_tool_use", "id": "srv-1", "name": "web_search", "input": {"query": "KOSPI"}}]
        post.side_effect = [
            response(search, "pause_turn", usage={"input_tokens": 1000, "cache_creation_input_tokens": 2000,
                                                  "output_tokens": 50, "web_search_requests": 1}),
            response([{"type": "text", "text": "OK"}], usage={"input_tokens": 200_000, "output_tokens": 100}),
        ]
        costs = []
        ask.answer([{"role": "user", "content": "KOSPI?"}], None, Mock(), Mock(), "en", on_cost=costs.append)
        self.assertEqual([round(c, 8) for c in costs], [0.010375, 0.10025])
        post.side_effect = None
        post.return_value = response([{"type": "text", "text": "Cut"}], usage={"input_tokens": 1000, "output_tokens": 5})
        post.return_value = stream(post.return_value.lines[:-1])
        costs = []
        with self.assertLogs("terminal.ask", level="WARNING"), self.assertRaises(ask.AskError):
            ask.answer([{"role": "user", "content": "KOSPI?"}], None, Mock(), Mock(), "en", on_cost=costs.append)
        self.assertEqual([round(c, 8) for c in costs], [0.002148])
        self.assertEqual(ask.cost("another-model", {"input_tokens": 1_000_000, "complete": True}), 5.0)

    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_HAIKU_MODEL": "claude-haiku-5-5"})
    @patch("terminal.ask._HTTP.post")
    def test_question_cost_limit_drops_tools_then_stops(self, post):
        tool = lambda: response([{"type": "tool_use", "id": "t", "name": "stock_lookup", "input": {"query": ""}}], "tool_use",
                                usage={"input_tokens": 80_000, "output_tokens": 100})
        sent = lambda: [(c.kwargs["json"].get("tool_choice"), c.kwargs["json"]["system"][-1] == {"type": "text", "text": ask.FINAL})
                        for c in post.call_args_list]
        question = [{"role": "user", "content": "KOSPI?"}]
        # 80k 토큰 뒤 검색 결과까지 더하면 장문 요금 구간이라 0.05달러를 넘을 수 있다: 도구 없이 바로 답하게 한다
        post.side_effect = [tool(), response([{"type": "text", "text": "Brief"}])]
        self.assertEqual(ask.answer(question, None, Mock(), Mock(), "en", max_usd=0.05)["parts"][0]["text"], "Brief")
        self.assertEqual(sent(), [(None, False), ({"type": "none"}, True)])
        post.reset_mock()
        post.side_effect = [tool()]
        with self.assertLogs("terminal.ask", level="WARNING"), self.assertRaisesRegex(ask.AskError, "incomplete_response"):
            ask.answer(question, None, Mock(), Mock(), "en", max_usd=0.018)
        self.assertEqual(sent(), [(None, False)])
        post.reset_mock()
        post.side_effect = [tool(), tool(), tool(), response([{"type": "text", "text": "Done"}])]
        ask.answer(question, None, Mock(), Mock(), "en")
        self.assertEqual(sent(), [(None, False)] * 3 + [({"type": "none"}, True)])

    def test_missing_key_is_explicit(self):
        client = TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 1234))
        with patch.dict("os.environ", {"PT_AI_LOCAL": "1", "ANTHROPIC_API_KEY": ""}):
            self.assertFalse(client.get("/api/ask/status").json()["configured"])
            result = client.post("/api/ask", json={"messages": [{"role": "user", "content": "KOSPI?"}]})
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json()["error"], "not_configured")
