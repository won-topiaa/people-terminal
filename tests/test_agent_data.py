import asyncio
import unittest
from unittest.mock import patch

import httpx
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import server
from terminal import agent_data


MARKET = {
    "now": "2026-12-10T18:00:00+09:00",
    "sources": [{"name": "Example source", "url": "https://example.com"}],
    "retail": {"credit": {"date": "2026-12-10", "value": 123}},
}


async def idle_loop():
    await asyncio.Event().wait()


class AgentDataTests(unittest.TestCase):
    def setUp(self):
        server._agent_requests.clear()
        server._agent_total.clear()

    def test_disabled_and_nested_data(self):
        providers = {"market": lambda: MARKET}
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": ""}):
            with self.assertRaisesRegex(ValueError, "not enabled"):
                agent_data.read("market.retail", "", 0, providers)
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": "market.retail"}):
            data = agent_data.read("market.retail", "credit", 0, providers)
            self.assertEqual(data["metadata"]["now"], MARKET["now"])
            self.assertEqual(data["context"][-1]["date"], "2026-12-10")
            self.assertIn("100 million KRW", data["dataset_metadata"]["units"])
            self.assertEqual(data["data"], [{"key": "date", "value": "2026-12-10"},
                                             {"key": "value", "value": 123}])
            self.assertIn("path=credit", data["citation_url"])
            with self.assertRaisesRegex(ValueError, "not found"):
                agent_data.read("market.retail", "credit/missing", 0, providers)

    def test_pagination_and_html_escaping(self):
        providers = {"market": lambda: {"retail": {"rows": list(range(30)), "name": "<script>"}}}
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": "market.retail"}):
            first = agent_data.read("market.retail", "rows", 0, providers)
            self.assertEqual(first["next_offset"], 25)
            self.assertEqual(len(agent_data.read("market.retail", "rows", 25, providers)["data"]), 5)
            page = agent_data.html(agent_data.read("market.retail", "", 0, providers))
            self.assertIn("&lt;script&gt;", page)
            self.assertNotIn("<script>", page)

    def test_stock_path_is_bounded_and_citable(self):
        providers = {"stock": lambda code: {"code": code, "price": {"value": 70000}}}
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": "stock"}):
            root = agent_data.read("stock", "", 0, providers)
            self.assertIn("005930", root["data"][0]["value"])
            result = agent_data.read("stock", "005930/price", 0, providers)
            self.assertEqual(result["data"][0]["value"], 70000)
            self.assertIn("path=005930%2Fprice", result["citation_url"])
            with self.assertRaisesRegex(ValueError, "stock code"):
                agent_data.read("stock", "../private", 0, providers)

    def test_mcp_and_citation_page(self):
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": "market.retail"}), \
             patch.object(server, "loop", idle_loop), \
             patch.object(server, "terminal", return_value=JSONResponse(MARKET)):
            with TestClient(server.app) as client:
                headers = {"Accept": "application/json, text/event-stream"}
                init = client.post("/mcp", headers=headers, json={
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                               "clientInfo": {"name": "test", "version": "1"}},
                })
                self.assertEqual(init.status_code, 200, init.text)
                response = client.post("/mcp", headers=headers, json={
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "read_dataset",
                               "arguments": {"dataset": "market.retail", "path": "credit"}},
                })
                self.assertEqual(response.status_code, 200, response.text)
                payload = response.json()["result"]
                self.assertFalse(payload.get("isError", False), payload)
                self.assertEqual(payload["structuredContent"]["data"][1]["value"], 123)
                page = client.get("/agent-data/market.retail?path=credit")
                self.assertEqual(page.status_code, 200)
                self.assertIn("2026-12-10", page.text)
                self.assertIn("123", page.text)
                self.assertEqual(client.get("/agent-data/market.exports").status_code, 404)
                denied = client.post("/mcp", headers={**headers, "Origin": "https://evil.example"}, json={})
                self.assertEqual(denied.status_code, 403)

    def test_temporary_failure_and_rate_limit(self):
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": "market.retail"}), \
             patch.object(server, "terminal", return_value=JSONResponse({}, status_code=503)):
            client = TestClient(server.app)
            try:
                self.assertEqual(client.get("/agent-data/market.retail").status_code, 503)
                for _ in range(29):
                    self.assertEqual(client.get("/agent-data").status_code, 200)
                self.assertEqual(client.get("/agent-data").status_code, 429)
            finally:
                client.close()


class OfficialClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_streamable_http_client(self):
        providers = {"market": lambda: MARKET}
        mcp = agent_data.create_mcp(lambda dataset, path, offset: agent_data.read(dataset, path, offset, providers))
        app = mcp.streamable_http_app()
        with patch.dict("os.environ", {"PT_AGENT_DATASETS": "market.retail"}):
            async with mcp.session_manager.run():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                    async with streamable_http_client("http://testserver/mcp", http_client=client) as streams:
                        async with ClientSession(streams[0], streams[1]) as session:
                            await session.initialize()
                            tools = await session.list_tools()
                            self.assertEqual({tool.name for tool in tools.tools}, {"list_datasets", "read_dataset"})
                            result = await session.call_tool(
                                "read_dataset", {"dataset": "market.retail", "path": "credit"})
                            self.assertFalse(result.isError)
                            self.assertEqual(result.structuredContent["data"][1]["value"], 123)


if __name__ == "__main__":
    unittest.main()
