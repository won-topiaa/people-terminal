import json
import unittest
from unittest.mock import MagicMock, Mock, patch

from fastapi.testclient import TestClient

import server
from terminal import ask


def sse(*events):
    return [f"data: {json.dumps(event)}" for event in events]


def response(content, reason="end_turn"):
    """Stream content blocks the way the Messages API does: deltas for text, tool input and thinking."""
    lines = sse({"type": "message_start", "message": {"content": []}})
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
    lines += sse({"type": "ping"}, {"type": "message_delta", "delta": {"stop_reason": reason}}, {"type": "message_stop"})
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.iter_lines.return_value = lines
    return mock


class AskTest(unittest.TestCase):
    @patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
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
        self.assertEqual(sent["output_config"], {"effort": "low"})
        self.assertEqual(sent["cache_control"], {"type": "ephemeral"})
        self.assertIn("Respond in English", sent["system"])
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
        post.return_value.iter_lines.return_value = post.return_value.iter_lines.return_value[:-1]
        with self.assertRaisesRegex(ask.AskError, "incomplete_response"):
            ask.answer([{"role": "user", "content": "Market?"}], None, Mock(), Mock(), "en")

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
        post.return_value = response([])
        post.return_value.iter_lines.return_value = sse({"type": "error", "error": {"type": "overloaded_error"}})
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
        with patch.dict("os.environ", {"PT_AI_LOCAL": "0", "ANTHROPIC_API_KEY": "test-key"}):
            self.assertFalse(client.get("/api/ask/status").json()["enabled"])
            self.assertEqual(client.post("/api/ask", json=question).status_code, 404)
        def streamed(*args, on_event):
            on_event({"type": "text", "text": "O"})
            return {"parts": [{"text": "OK", "citations": []}]}

        with patch.dict("os.environ", {"PT_AI_LOCAL": "1", "ANTHROPIC_API_KEY": "test-key"}), \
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
            answer.side_effect = ask.AskError("incomplete_response")
            failed = client.post("/api/ask", json=question)
            self.assertEqual(failed.text.splitlines()[-1], json.dumps({"type": "error", "error": "incomplete_response"}))
            remote = TestClient(server.app, base_url="http://localhost", client=("192.0.2.1", 1234))
            self.assertEqual(remote.post("/api/ask", json=question).status_code, 404)
            rebinding = TestClient(server.app, base_url="http://evil.example", client=("127.0.0.1", 1234))
            self.assertEqual(rebinding.post("/api/ask", json=question).status_code, 404)

    def test_missing_key_is_explicit(self):
        client = TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 1234))
        with patch.dict("os.environ", {"PT_AI_LOCAL": "1", "ANTHROPIC_API_KEY": ""}):
            self.assertFalse(client.get("/api/ask/status").json()["configured"])
            result = client.post("/api/ask", json={"messages": [{"role": "user", "content": "KOSPI?"}]})
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json()["error"], "not_configured")
