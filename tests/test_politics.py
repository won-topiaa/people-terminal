import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from terminal import politics as P
from terminal import sources as S

NOW = datetime(2026, 12, 11, 20, 0, tzinfo=S.KST)


def item(i, title, feed="press", source="연합뉴스", minutes=0, summary=None):
    return {"key": P._key(title), "title": title, "source": source, "feed": feed, "link": f"https://example.org/{i}",
            "published": (NOW - timedelta(minutes=minutes)).isoformat(timespec="minutes"), "summary": summary}


ITEMS = [
    item(0, "상속세법 개정에 지주사 주주환원 확대 기대…SK·삼성물산 주목", feed="google", source="Chosunbiz", minutes=30),
    item(1, "국회, 상법 개정안 본회의 처리 예고", minutes=10),
    item(2, "北, 동해상으로 탄도미사일 발사…국방부 대응", minutes=5),
]


# AI에는 새것부터 보낸다: [0] 北 미사일, [1] 상법, [2] 상속세법(SK)
def digest(*issues):
    return P.PoliticsDigest(issues=[P.PoliticalIssue(**x) for x in issues])


GOOD = digest(
    {"category": "markets", "headline": "상속세법·상법 개정 논의", "headline_en": "Tax and Commercial Act revisions",
     "summary": "지주사 주주환원 확대 기대가 나옵니다.", "summary_en": "Holding companies may pay out more.",
     "impacts": [{"sector": "holding", "direction": "positive", "why": "주주환원이 늘 수 있습니다.", "why_en": "Payouts could rise."}],
     "companies": ["SK"], "article_ids": [1, 2]},
    {"category": "security", "headline": "북한 탄도미사일 발사", "summary": "북한이 미사일을 쐈습니다.",
     "impacts": [{"sector": "defense", "direction": "mixed", "why": "관심이 커질 수 있습니다."}], "article_ids": [0]},
)


class PoliticsFeedTest(unittest.TestCase):
    def test_google_items_use_the_outlet_and_notices_are_dropped(self):
        xml = """<rss><channel>
          <item><title>상속세법 개정에 지주사 주주환원 기대 - 조선비즈</title><source url="https://biz.chosun.com">조선비즈</source>
            <link>https://news.google.com/rss/articles/a</link><pubDate>Fri, 11 Dec 2026 10:00:00 GMT</pubDate>
            <description>&lt;a href="x"&gt;link list&lt;/a&gt;</description></item>
          <item><title>[게시판] 국방부 예비전력 세미나</title><link>https://example.org/b</link>
            <pubDate>Fri, 11 Dec 2026 10:00:00 GMT</pubDate></item>
        </channel></rss>""".encode()
        got = P.parse("google", xml, 10, NOW)
        self.assertEqual([(x["title"], x["source"], x["feed"], x["summary"], x["published"]) for x in got],
                         [("상속세법 개정에 지주사 주주환원 기대", "조선비즈", "google", None, "2026-12-11T19:00+09:00")])

    def test_pool_keeps_one_copy_of_recent_headlines_newest_first(self):
        old = [item(1, "A 법안 통과", minutes=60), item(2, "오래된 기사", minutes=60 * 25)]
        fresh = [item(3, "A 법안 통과!", minutes=5), item(4, "B 관세 협상", minutes=1)]
        self.assertEqual([x["title"] for x in P.merge(old, fresh, NOW)], ["B 관세 협상", "A 법안 통과!"])


class PoliticsDigestTest(unittest.TestCase):
    def test_ai_answer_keeps_only_known_labels_real_articles_and_named_companies(self):
        answer = digest(
            {"category": "markets", "headline": "상속세법 개정 논의", "headline_en": "Inheritance-tax revision",
             "summary": "지주사 주주환원 기대가 나옵니다.", "summary_en": "지주사 payouts",
             "impacts": [{"sector": "holding", "direction": "Positive", "why": "주주환원이 늘 수 있습니다.", "why_en": "Payouts could rise."},
                         {"sector": "holding", "direction": "negative", "why": "중복"},
                         {"sector": "crypto", "direction": "positive", "why": "목록 밖"},
                         {"sector": "brokers", "direction": "up", "why": "방향 밖"}],
             "companies": ["SK", "삼성물산", "LG"], "article_ids": [0, 1, 0, 9]},
            {"category": "unknown", "headline": "북한 미사일", "summary": "북한이 미사일을 쐈습니다.", "article_ids": [2]},
            {"category": "policy", "headline": "근거 없는 이슈", "summary": "없음", "article_ids": [42]},
        )
        directory = {"SK": {"code": "034730", "name": "SK", "name_en": "SK Inc."},
                     "삼성물산": {"code": "028260", "name": "삼성물산", "name_en": "Samsung C&T"},
                     "LG": {"code": "003550", "name": "LG", "name_en": "LG Corp."}}
        first, second = P.sanitize(answer, ITEMS, directory)
        self.assertEqual(first["category"], "markets")
        self.assertEqual(first["headline_en"], "Inheritance-tax revision")
        self.assertIsNone(first["summary_en"])
        self.assertEqual(first["impacts"], [{"sector": "holding", "direction": "positive",
                                             "why": "주주환원이 늘 수 있습니다.", "why_en": "Payouts could rise."}])
        self.assertEqual([c["code"] for c in first["companies"]], ["034730", "028260"])
        self.assertEqual(first["count"], 2)
        self.assertEqual([a["link"] for a in first["articles"]], ["https://example.org/1", "https://example.org/0"])
        self.assertEqual(second["category"], "politics")
        self.assertEqual(second["impacts"], [])

    def test_rules_need_a_political_word_and_a_sector_word(self):
        pool = [item(1, "정부, 원전 수출 지원 대책 발표"), item(2, "뉴욕증시 급락…나스닥 3%↓"), item(3, "여야, 예산안 처리 합의")]
        issues = P.rules(pool)
        self.assertEqual([i["headline"] for i in issues], ["정부, 원전 수출 지원 대책 발표"])
        self.assertEqual(issues[0]["category"], "policy")
        self.assertEqual(issues[0]["impacts"], [{"sector": "nuclear_power", "direction": "watch", "why": None, "why_en": None}])


class PoliticsRefreshTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, P, "_DATA", P._DATA)
        P._DATA = {"at": None, "pool": [], "issues": [], "by": None, "errors": []}
        self.feed = list(ITEMS)
        patcher = patch.object(P, "_fetch", side_effect=lambda feed, now: self.feed if feed is P.FEEDS[0] else [])
        patcher.start()
        self.addCleanup(patcher.stop)
        directory = {r["name"]: r for r in ({"code": "034730", "name": "SK", "name_en": "SK Inc."},
                                            {"code": "028260", "name": "삼성물산", "name_en": "Samsung C&T"},
                                            {"code": "003550", "name": "LG", "name_en": "LG Corp."},
                                            {"code": "012450", "name": "한화에어로스페이스", "name_en": "Hanwha Aerospace"})}
        for target, value in (("_directory", directory),):
            p = patch.object(P, target, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_ai_is_asked_only_for_new_headlines_and_rules_replace_a_stale_digest(self):
        with patch.object(P.ai, "enabled", return_value=True), patch.object(P.ai, "structured", return_value=GOOD) as ask:
            P._DATA = P.refresh(NOW)
            self.assertEqual((P._DATA["by"], len(P._DATA["issues"]), ask.call_count), ("ai", 2, 1))
            P._DATA = P.refresh(NOW + timedelta(hours=1))
            self.assertEqual(ask.call_count, 1)

            self.feed.append(item(5, "정부, 반도체 지원 대책 발표", minutes=-50))
            P._DATA = P.refresh(NOW + timedelta(hours=2))  # 새 제목이 있어도 AI는 3시간에 한 번: 제목만 모아 둔다
            self.assertEqual((ask.call_count, P._DATA["ai_at"], len(P._DATA["pool"])), (1, NOW.isoformat(timespec="seconds"), 4))
            ask.side_effect = RuntimeError("quota")
            P._DATA = P.refresh(NOW + timedelta(hours=3))
            self.assertEqual((P._DATA["by"], P._DATA["ai_error"], ask.call_count), ("ai", "RuntimeError", 2))
            P._DATA = P.refresh(NOW + timedelta(hours=3, minutes=10))  # 실패한 뒤엔 3시간을 또 기다리지 않는다
            self.assertEqual(ask.call_count, 3)

        with patch.object(P.ai, "enabled", return_value=False):
            P._DATA = P.refresh(NOW + timedelta(hours=13))
        self.assertEqual(P._DATA["by"], "rules")
        self.assertIn("정부, 반도체 지원 대책 발표", [i["headline"] for i in P._DATA["issues"]])

    def test_ai_is_asked_early_when_new_headlines_pile_up(self):
        """새 제목이 보낼 자리의 1/3만큼 쌓이면 3시간을 기다리지 않는다(기사가 몰리는 날 먼저 나온 제목이 밀려나지 않게)."""
        with patch.object(P.ai, "enabled", return_value=True), patch.object(P.ai, "structured", return_value=GOOD) as ask:
            P._DATA = P.refresh(NOW)
            slots = P.ASK - 1  # 구글 검색 제목이 1건이라 정치면 자리는 99
            need = -(-slots // P.AI_PILE)
            self.feed += [item(100 + i, f"국회 본회의 법안 {i}호 처리", minutes=-30) for i in range(need - 1)]
            P._DATA = P.refresh(NOW + timedelta(hours=1))
            self.assertEqual(ask.call_count, 1)  # 아직 1/3에 못 미침
            self.feed.append(item(999, "정부, 반도체 지원 대책 발표", minutes=-50))
            P._DATA = P.refresh(NOW + timedelta(hours=1))
            self.assertEqual((ask.call_count, P._DATA["ai_at"]), (2, (NOW + timedelta(hours=1)).isoformat(timespec="seconds")))
            self.assertEqual(len(P._DATA["asked"]), 3 + need)

    def test_failures_retry_after_ten_minutes_instead_of_an_hour(self):
        self.addCleanup(setattr, P, "_tried", None)
        P._tried = None
        with patch.object(P.ai, "enabled", return_value=True), patch.object(P.ai, "structured", return_value=GOOD) as ask:
            P._DATA = P.refresh(NOW)
            self.assertEqual([P.stale(NOW + timedelta(minutes=m)) for m in (20, 60)], [False, True])
            self.feed.append(item(5, "정부, 반도체 지원 대책 발표", minutes=1))
            ask.side_effect = RuntimeError("quota")
            later = NOW + P.AI_EVERY
            P._DATA = P.refresh(later)
            self.assertEqual([P.stale(later + timedelta(minutes=m)) for m in (9, 10)], [False, True])
            ask.side_effect = None
            with patch.object(P, "_fetch", side_effect=ConnectionError("down")):
                P._DATA = P.refresh(later)
            self.assertEqual((P._DATA["by"], len(P._DATA["pool"]), P.stale(later + timedelta(minutes=20))), ("ai", 4, True))

    def test_related_stocks_rotate_through_sectors_and_skip_named_companies(self):
        by_code = {c: {"code": c, "name": f"종목{c}", "name_en": f"Stock {c}"} for c in ("005930", "000660", "012450", "064350", "079550")}
        issue = {"impacts": [{"sector": "semiconductors"}, {"sector": "defense"}, {"sector": "inter_korea"}],
                 "companies": [{"code": "005930"}]}
        self.assertEqual([(s["code"], s["sector"], s["name_en"]) for s in P.related_stocks(issue, by_code)],
                         [("012450", "defense", "Stock 012450"), ("000660", "semiconductors", "Stock 000660"), ("064350", "defense", "Stock 064350")])
        self.assertEqual(P.related_stocks({"impacts": [{"sector": "inter_korea"}], "companies": []}, by_code), [])

    def test_api_waits_for_the_first_collection_then_serves_labels(self):
        from fastapi.testclient import TestClient
        import server

        client = TestClient(server.app)
        self.assertEqual(client.get("/api/politics").status_code, 503)
        with patch.object(P.ai, "enabled", return_value=True), patch.object(P.ai, "structured", return_value=GOOD):
            P._DATA = P.refresh(NOW)
        r = client.get("/api/politics")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        data = r.json()
        self.assertEqual(data["by"], "ai")
        self.assertEqual(data["issues"][0]["companies"], [{"code": "034730", "name": "SK", "name_en": "SK Inc."}])
        # 관련 대표주: 영향 업종(지주사)의 대표주 중 기사에 이름이 나온 SK는 빼고
        self.assertEqual([(s["code"], s["sector"]) for s in data["issues"][0]["stocks"]], [("028260", "holding"), ("003550", "holding")])
        self.assertEqual(data["issues"][1]["stocks"], [{"code": "012450", "name": "한화에어로스페이스", "name_en": "Hanwha Aerospace", "sector": "defense"}])
        self.assertEqual(data["sectors"]["defense"], {"name": "방산", "name_en": "Defense", "discover": "industry/theme-defense"})
        self.assertNotIn("pool", data)
        self.assertEqual(client.get("/api/health").json()["politics"]["issues"], 2)


if __name__ == "__main__":
    unittest.main()
