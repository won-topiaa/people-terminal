""".html을 뺀 화면 주소 시험: /community·/discover·/stock?code=… 가 404가 아니라 그 화면으로 가는지.
바깥으로 나가는 요청은 없고, 화면 파일은 web/에 있는 그대로 읽는다."""
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import server

WEB = Path(__file__).resolve().parents[1] / "web"
PAGES = sorted(p.stem for p in WEB.glob("*.html"))


class CleanPageUrlTest(unittest.TestCase):
    """정식 주소(.html)는 그대로 두고, 확장자를 뺀 주소만 301로 그쪽에 넘긴다."""

    def setUp(self):
        # 기능 스위치로 숨긴 화면(follow.html)도 켜진 상태에서 다른 화면과 똑같이 열려야 한다(꺼짐은 test_follow가 본다)
        p = patch.dict("os.environ", {"FOLLOW_ENABLED": "1"})
        p.start()
        self.addCleanup(p.stop)

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app)  # with 없이: 갱신 고리(바깥 API)는 돌리지 않는다

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def test_every_page_opens_without_the_extension(self):
        self.assertIn("community", PAGES)
        for name in PAGES:
            with self.subTest(page=name):
                r = self.client.get(f"/{name}", follow_redirects=False)
                self.assertEqual(r.status_code, 301)
                self.assertEqual(r.headers["location"], f"/{name}.html")
                page = self.client.get(f"/{name}")
                self.assertEqual(page.status_code, 200)
                self.assertTrue(page.headers["content-type"].startswith("text/html"))
                # 넘어간 뒤 화면은 .html로 연 것과 같다(서버가 언어·자산 버전을 같은 방식으로 매긴다).
                self.assertEqual(page.text, self.client.get(f"/{name}.html").text)

    def test_reported_pages_are_not_404(self):
        for path in ("/community", "/discover", "/visitors", "/screener", "/politics", "/portfolio", "/etf",
                     "/groups", "/research", "/onchain", "/backtest", "/basket", "/guide", "/privacy"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_query_string_travels_with_the_redirect(self):
        r = self.client.get("/stock?code=005930", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/stock.html?code=005930"))
        self.assertEqual(self.client.get("/stock?code=005930").text, self.client.get("/stock.html?code=005930").text)
        # 넘어간 뒤 화면도 code를 받는다(미리보기 제목·공유 주소가 종목으로 바뀌는 자리).
        with patch.object(server, "stock_meta", side_effect=lambda html, code, lang: html.replace("</head>", f"<!--{code}--></head>")):
            self.assertIn("<!--005930-->", self.client.get("/stock?code=005930").text)
            self.assertIn("<!--005930-->", self.client.get("/stock.html?code=005930").text)

        r = self.client.get("/community?lang=en&utm_source=x", follow_redirects=False)
        self.assertEqual(r.headers["location"], "/community.html?lang=en&utm_source=x")
        english = self.client.get("/community?lang=en").text
        self.assertEqual(english, self.client.get("/community.html?lang=en").text)
        self.assertNotEqual(english, self.client.get("/community.html").text)  # 언어도 그대로 넘어간다

    def test_trailing_slash_and_head(self):
        r = self.client.get("/visitors/", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/visitors.html"))
        self.assertEqual(self.client.get("/visitors/").status_code, 200)

        r = self.client.head("/community", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (301, "/community.html"))
        self.assertEqual(self.client.head("/community").status_code, 200)

    def test_menu_without_a_page_file_opens_the_dashboard_view(self):
        for path, target in (("/watchlist", "/?view=watchlist"), ("/watchlist/", "/?view=watchlist"),
                             ("/dashboard", "/")):
            with self.subTest(path=path):
                r = self.client.get(path, follow_redirects=False)
                self.assertEqual((r.status_code, r.headers["location"]), (301, target))
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/watchlist?lang=en", follow_redirects=False).headers["location"],
                         "/?view=watchlist&lang=en")

    def test_unknown_names_still_404(self):
        for path in ("/no-such-page", "/watchlists", "/terminal", "/community/extra", "/Community", "/api"):
            with self.subTest(path=path):
                r = self.client.get(path, follow_redirects=False)
                self.assertEqual(r.status_code, 404)
                self.assertEqual(r.json(), {"detail": "Not Found"})

    def test_static_files_and_api_are_untouched(self):
        for path, kind in (("/style.css", "text/css"), ("/app.js", "text/javascript"),
                           ("/mobile.js", "text/javascript"), ("/sitemap.xml", "text/xml"),
                           ("/robots.txt", "text/plain"), ("/favicon.svg", "image/svg+xml")):
            with self.subTest(path=path):
                r = self.client.get(path, follow_redirects=False)
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.headers["content-type"].startswith(kind))
                self.assertEqual(r.headers["cache-control"], "no-cache")

        # API 경로는 이 mount보다 먼저 붙어 있어 301을 받지 않는다.
        self.assertEqual(self.client.get("/api/health", follow_redirects=False).status_code, 200)
        self.assertEqual(self.client.get("/api/nonexistent", follow_redirects=False).status_code, 404)
        self.assertEqual(self.client.get("/sitemap.xml", follow_redirects=False).headers["content-type"], "text/xml; charset=utf-8")

    def test_existing_html_addresses_do_not_redirect(self):
        for name in PAGES:
            with self.subTest(page=name):
                r = self.client.get(f"/{name}.html", follow_redirects=False)
                self.assertEqual(r.status_code, 200)
                self.assertNotIn("location", r.headers)
        self.assertEqual(self.client.get("/", follow_redirects=False).status_code, 200)


if __name__ == "__main__":
    unittest.main()
