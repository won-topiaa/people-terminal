"""X 자동 게시(terminal/x_publisher.py, server.py의 /api/x/*) 시험.

바깥으로 나가지 않는다: RSS·기사 본문·X API는 모두 모킹하고, 게시 이력은 임시 파일에 쓴다.
    .venv/bin/python -m unittest tests.test_x_publisher -v
"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from terminal import x_publisher as XP
from terminal.sources import KST


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=KST)


def art(source, title, hours=1.0, now=None, link=None, summary=None):
    now = now or at("2026-12-05T09:00")
    return {"source": source, "title": title, "summary": summary,
            "link": link or f"https://example.com/{abs(hash((source, title))) % 10**8}",
            "published": now - timedelta(hours=hours)}


class TempStore(unittest.TestCase):
    """게시 이력 파일을 임시 폴더로 돌리고, 후보 캐시·환경변수를 매 시험마다 비운다."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._store, self._tokens = XP.STORE, XP.TOKENS
        XP.STORE = Path(self._dir.name) / "x" / "publish.json"
        XP.TOKENS = Path(self._dir.name) / "x" / "oauth2.json"
        self._data = XP._DATA
        XP._DATA = {"at": None, "candidates": [], "errors": []}
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for k in XP.KEYS + XP.OAUTH2_KEYS + ("X_RELAY_SECRET", "X_DAILY_LIMIT"):
            os.environ.pop(k, None)

    def tearDown(self):
        self._env.stop()
        XP.STORE, XP.TOKENS = self._store, self._tokens
        XP._DATA = self._data
        self._dir.cleanup()

    def save_posts(self, posts):
        XP._save({"posts": posts})

    def post(self, when, i=0, keywords=(), story="x", title="t"):
        return {"at": when.isoformat(timespec="seconds"), "date": when.date().isoformat(),
                "id": str(1000 + i), "text": "text", "story_id": story, "sources": [],
                "title": title, "links": [], "keywords": list(keywords)}


class StoriesTest(TempStore):
    """점수(증시 낱말·티커·교차 보도), 12시간 필터, 중복 제거."""

    NOW = at("2026-12-05T09:00")
    KOSPI = [art("Reuters", "KOSPI jumps 2% as Samsung Electronics rallies", 1, now=NOW, link="https://r/1"),
             art("Yonhap", "KOSPI rises 2% led by Samsung Electronics", 2, now=NOW, link="https://y/1")]
    HYUNDAI = [art("CNBC", "Hyundai Motor shares fall after Korea export data", 1, now=NOW, link="https://c/1"),
               art("AP", "Hyundai Motor falls as Korea exports shrink", 2, now=NOW, link="https://a/1")]

    def test_cross_covered_stories_come_first_with_their_outlets(self):
        got = XP.stories(self.KOSPI + self.HYUNDAI, self.NOW)
        self.assertEqual(len(got), 2)
        for s in got:
            self.assertTrue(s["cross"], s["title"])
            self.assertEqual(s["outlets"], 2)
            self.assertTrue(len(s["story_id"]) == 12)
        self.assertEqual(sorted([got[0]["source"], *got[0]["also"]]), ["Reuters", "Yonhap"])

    def test_single_outlet_off_topic_and_old_articles_are_dropped(self):
        items = [art("CNBC", "Oil prices jump on Middle East supply fears", 1, now=self.NOW),      # 한 곳뿐(점수 미달)
                 art("CNBC", "Google removes 19,000 YouTube channels", 1, now=self.NOW),          # 증시 낱말 없음
                 art("Reuters", "Fed signals rate cut as inflation cools", 13, now=self.NOW),     # 12시간 지남
                 art("Reuters", "Treasury yields slide after weak jobs report", 11.5, now=self.NOW)]
        got = XP.stories(items, self.NOW)
        self.assertEqual([s["title"] for s in got], ["Treasury yields slide after weak jobs report"])

    def test_already_posted_story_is_skipped_by_keywords_link_or_id(self):
        posts = [{"at": at("2026-12-05T07:00").isoformat(), "keywords": ["kospi", "samsung"], "links": [], "story_id": "zzz"}]
        got = XP.stories(self.KOSPI, self.NOW, posts)
        self.assertEqual(got, [])                                    # 낱말이 겹치는 이야기는 다시 안 올린다
        posts = [{"at": at("2026-12-05T07:00").isoformat(), "keywords": [], "links": ["https://c/1"], "story_id": "zzz"}]
        self.assertEqual([s["title"] for s in XP.stories(self.KOSPI + self.HYUNDAI, self.NOW, posts)],
                         ["KOSPI jumps 2% as Samsung Electronics rallies"])  # 같은 기사 주소만 빠진다
        sid = XP.stories(self.KOSPI, self.NOW)[0]["story_id"]
        self.assertEqual(XP.stories(self.KOSPI, self.NOW, [{"at": "x", "story_id": sid}]), [])  # 같은 이야기 번호

    def test_tickers_and_feed_parsing(self):
        self.assertEqual(XP.tickers("$NVDA and Samsung, maybe (NASDAQ: TSM)"), ["NVDA", "TSM"])
        self.assertEqual(XP.tickers("Rain check for retail"), [])
        xml = ('<rss><channel>'
               '<item><title>KOSPI rises 1% - Reuters</title><source>Reuters</source>'
               '<link>https://news.google.com/rss/articles/abc</link><pubDate>Fri, 05 Dec 2026 00:00:00 GMT</pubDate></item>'
               '<item><title>Stocks to buy now, analysts say</title><link>https://www.cnbc.com/2026/12/05/x.html</link></item>'
               '<item><title>코스피 상승 마감</title><link>https://example.com/kr</link></item>'
               '</channel></rss>').encode("utf-8")
        got = XP.parse_feed("Google News", xml)
        self.assertEqual([(i["source"], i["title"]) for i in got], [("Reuters", "KOSPI rises 1%")])  # 유료·권유·한국어 제목은 뺀다
        self.assertIsNone(got[0]["summary"])  # 구글 뉴스 요약은 링크 목록이라 쓰지 않는다


class OriginTest(TempStore):
    """해외 우선: global 후보가 점수가 낮아도 korea 후보보다 앞에 온다(2026-12-06 사장님 지시)."""

    NOW = at("2026-12-05T09:00")
    KOREA = [art("Yonhap", "KOSPI surges 3% on Samsung Electronics, SK Hynix rally", 1, now=NOW, link="https://y/1"),
             art("Korea Herald", "KOSPI jumps 3% led by Samsung, SK Hynix", 2, now=NOW, link="https://k/1"),
             art("KED Global", "KOSPI rallies 3% as Samsung, SK Hynix gain", 0.5, now=NOW, link="https://kg/1")]
    GLOBAL = [art("CNBC", "S&P 500 slips as traders weigh Fed rate cut", 5, now=NOW, link="https://c/1"),
              art("Reuters", "S&P 500 edges lower before Fed decision", 6, now=NOW, link="https://r/1")]

    def test_global_candidates_come_before_korea_ones(self):
        got = XP.stories(self.KOREA + self.GLOBAL, self.NOW)
        self.assertEqual([s["origin"] for s in got], ["global", "korea"])
        self.assertGreater(got[1]["score"], got[0]["score"])  # 점수는 한국이 높아도 순서는 해외가 먼저
        self.assertIn(got[0]["title"], ["S&P 500 slips as traders weigh Fed rate cut",
                                       "S&P 500 edges lower before Fed decision"])
        self.assertEqual(got[0]["source"], "Reuters")  # 대표 기사는 통신사가 먼저

    def test_korea_is_reserved_until_no_global_candidate_is_left(self):
        self.assertEqual([s["origin"] for s in XP.stories(self.KOREA, self.NOW)], ["korea"])  # 해외가 없으면 한국이 나온다
        self.assertNotEqual(XP.stories(self.KOREA, self.NOW), [])

    def test_origin_field_judges_by_the_outlets_that_covered_the_story(self):
        self.assertEqual(XP.origin_of({"Yonhap"}), "korea")
        self.assertEqual(XP.origin_of({"Yonhap", "Korea Herald", "KED Global"}), "korea")
        self.assertEqual(XP.origin_of({"The Korea Herald"}), "korea")        # 관사가 붙어도 같은 곳
        self.assertEqual(XP.origin_of({"Yonhap", "Reuters"}), "global")     # 로이터가 다룬 한국 뉴스 = 해외 보도
        self.assertEqual(XP.origin_of({"CNBC"}), "global")
        self.assertEqual(XP.origin_of({"매일경제"}), "global")               # krnews.FEEDS에 없는 곳은 해외 후보로
        # 후보 dict에 실제로 실린다
        self.assertEqual(XP.stories(self.KOREA, self.NOW)[0]["origin"], "korea")


class CandidateLimitTest(TempStore):
    """후보 상한 확대(LIMIT 12, API le=15)."""

    NOW = at("2026-12-05T09:00")
    NAMES = [("Nvidia", "NVDA"), ("Tesla", "TSLA"), ("Apple", "AAPL"), ("Microsoft", "MSFT"),
             ("Amazon", "AMZN"), ("Alphabet", "GOOGL"), ("Meta", "META"), ("Broadcom", "AVGO"),
             ("Oracle", "ORCL"), ("Netflix", "NFLX"), ("Boeing", "BA"), ("Walmart", "WMT"),
             ("Disney", "DIS"), ("Pfizer", "PFE"), ("Ford", "F")]

    def items(self):
        out = []
        for i, (name, ticker) in enumerate(self.NAMES):
            title = f"{name} shares rise ${ticker}"
            out.append(art("Reuters", title, 1, now=self.NOW, link=f"https://r/{i}"))
            out.append(art("CNBC", title, 1.5, now=self.NOW, link=f"https://c/{i}"))
        return out

    def test_stories_returns_twelve_candidates(self):
        self.assertEqual(XP.LIMIT, 12)
        got = XP.stories(self.items(), self.NOW)
        self.assertEqual(len(got), 12)
        self.assertEqual(len({s["story_id"] for s in got}), 12)
        self.assertTrue(all(s["origin"] == "global" for s in got))
        self.assertEqual(len(XP.stories(self.items(), self.NOW, limit=5)), 5)

    def test_candidates_accepts_limit_up_to_fifteen_but_serves_at_most_twelve(self):
        with mock.patch.object(XP, "fetch_all", return_value=(self.items(), [])), \
             mock.patch.object(XP, "excerpt", return_value=None):
            self.assertEqual(len(XP.candidates(self.NOW, limit=12, force=True)["candidates"]), 12)
            self.assertEqual(len(XP.candidates(self.NOW, limit=15, force=True)["candidates"]), 12)
            self.assertEqual(len(XP.candidates(self.NOW, force=True)["candidates"]), 12)  # 기본값


class StatusTest(TempStore):
    """일일 한도(KST 날짜 기준)와 최소 간격."""

    def test_daily_limit_counts_today_only_and_clamps_setting(self):
        now = at("2026-12-05T09:00")
        self.save_posts([self.post(now - timedelta(minutes=40 * i), i) for i in range(1, 9)])
        st = XP.status(now)
        self.assertEqual((st["limit"], st["posted"], st["remaining"]), (12, 8, 4))  # 기본 12건
        tomorrow = at("2026-12-06T00:10")
        self.assertEqual((XP.status(tomorrow)["posted"], XP.status(tomorrow)["remaining"]), (0, 12))  # KST 자정에 새로 센다
        self.save_posts([self.post(now - timedelta(minutes=40 * i), i) for i in range(1, 13)])
        st = XP.status(now)
        self.assertEqual((st["limit"], st["posted"], st["remaining"]), (12, 12, 0))  # 12건을 채우면 0
        for raw, want in (("", 12), ("7", 7), ("3", 6), ("12", 12), ("99", 24), ("x", 12)):
            os.environ["X_DAILY_LIMIT"] = raw
            self.assertEqual(XP.daily_limit(), want, raw)

    def test_minimum_gap(self):
        now = at("2026-12-05T09:00")
        self.save_posts([self.post(now - timedelta(minutes=10))])
        self.assertIn("최소", XP.status(now)["wait"] or "")
        self.assertEqual(XP.status(now + timedelta(minutes=25))["wait"], None)


class CheckTextTest(unittest.TestCase):
    def test_length_rule_counts_url_as_23(self):
        body = "KOSPI closed up 1.2% on chip gains. " * 20
        self.assertGreater(XP.weighted_length(body), 280)
        self.assertEqual(XP.weighted_length("x" * 200 + " https://example.com/" + " y" * 100), 200 + 1 + 23 + 200)
        self.assertEqual(XP.check_text("x" * 281 + "\n\nSources: Reuters")["ok"], False)
        self.assertEqual(XP.check_text("x" * 250 + "\n\nSources: Reuters")["ok"], True)

    def test_url_emoji_and_sources_line(self):
        ok = "KOSPI rose 1.2% as chipmakers rallied.\n\nSources: Reuters, Yonhap"
        self.assertEqual(XP.check_text(ok), {"ok": True, "errors": [], "warnings": [], "chars": len(ok), "weighted_length": len(ok)})
        self.assertIn("URL", XP.check_text(ok + " https://x.com/a")["errors"][0])
        self.assertTrue(XP.check_text(ok + " https://x.com/a", allow_links=True)["ok"])
        self.assertIn("이모지", " ".join(XP.check_text(ok + " 🚀")["errors"]))
        self.assertIn("Sources", " ".join(XP.check_text("KOSPI rose 1.2%.")["errors"]))
        self.assertTrue(XP.check_text("KOSPI rose. Investors should buy now.\n\nSources: Reuters")["ok"])  # 권유는 경고만
        self.assertIn("권유", " ".join(XP.check_text("KOSPI rose. Investors should buy now.\n\nSources: Reuters")["warnings"]))


class PublishTest(TempStore):
    """게시: dry_run·한도·간격·중복·키 없음."""

    NOW = at("2026-12-05T09:00")
    TEXT = "KOSPI rose 1.2% as chipmakers rallied.\n\nSources: Reuters, Yonhap"

    def test_dry_run_checks_without_posting_or_writing(self):
        with mock.patch.object(XP, "post_tweet", side_effect=AssertionError("should not post")):
            out = XP.publish(self.TEXT, story_id="s1", sources=["Reuters"], dry_run=True, now=self.NOW)
        self.assertTrue(out["ok"] and out["dry_run"] and out["id"] is None)
        self.assertIsNone(out["would_block"])
        self.assertFalse(XP.STORE.exists())                      # 이력은 그대로
        self.assertEqual(XP.status(self.NOW)["posted"], 0)

    def test_posts_once_then_blocks_duplicate_gap_and_limit(self):
        os.environ.update({k: "v" for k in XP.KEYS})
        calls = []

        def fake(text):
            calls.append(text)
            return "1900000000000000001"

        with mock.patch.object(XP, "post_tweet", side_effect=fake):
            out = XP.publish(self.TEXT, story_id="s1", sources=["Reuters"], now=self.NOW)
            self.assertEqual((out["ok"], out["id"], out["status"]["posted"]), (True, "1900000000000000001", 1))
            with self.assertRaises(XP.XError) as e:  # 30분 안 재게시
                XP.publish(self.TEXT, story_id="s2", now=self.NOW + timedelta(minutes=5))
            self.assertEqual((e.exception.status, "최소" in str(e.exception)), (429, True))
            with self.assertRaises(XP.XError) as e:  # 같은 이야기
                XP.publish(self.TEXT, story_id="s1", now=self.NOW + timedelta(minutes=31))
            self.assertEqual(e.exception.status, 409)
        self.assertEqual(len(calls), 1)
        rows = json.loads(XP.STORE.read_text(encoding="utf-8"))["posts"]
        self.assertEqual([(r["id"], r["story_id"], r["date"]) for r in rows], [("1900000000000000001", "s1", "2026-12-05")])

    def test_accepts_twelve_posts_a_day(self):
        """X_DAILY_LIMIT=12가 예전 상한(10)으로 깎이지 않고, 12건까지 올린 뒤에 막힌다."""
        os.environ.update({k: "v" for k in XP.KEYS})
        os.environ["X_DAILY_LIMIT"] = "12"
        self.assertEqual(XP.daily_limit(), 12)
        self.save_posts([self.post(self.NOW - timedelta(minutes=40 * i), i) for i in range(1, 12)])
        self.assertEqual(XP.status(self.NOW)["remaining"], 1)   # 11건을 올렸어도 1건 남뜄다
        with mock.patch.object(XP, "post_tweet", return_value="1900000000000000012"):
            out = XP.publish(self.TEXT, story_id="s12", now=self.NOW)
        self.assertEqual((out["ok"], out["status"]["posted"]), (True, 12))
        with self.assertRaises(XP.XError) as e:
            XP.publish(self.TEXT, story_id="s13", now=self.NOW + timedelta(minutes=31))
        self.assertEqual(e.exception.status, 429)

    def test_daily_limit_stops_posting(self):
        os.environ.update({k: "v" for k in XP.KEYS})
        os.environ["X_DAILY_LIMIT"] = str(XP.DAILY_DEFAULT)  # 기본 12건을 다 채운 상태
        self.save_posts([self.post(self.NOW - timedelta(minutes=40 * i), i) for i in range(1, XP.DAILY_DEFAULT + 1)])
        with mock.patch.object(XP, "post_tweet") as post:
            with self.assertRaises(XP.XError) as e:
                XP.publish(self.TEXT, now=self.NOW)
        self.assertEqual(e.exception.status, 429)
        self.assertIn("한도", str(e.exception))
        post.assert_not_called()
        dry = XP.publish(self.TEXT, dry_run=True, now=self.NOW)   # dry_run은 막힌 이유를 보여만 준다
        self.assertTrue(dry["ok"])
        self.assertIn("한도", dry["would_block"])

    def test_needs_keys_and_rejects_bad_text(self):
        with self.assertRaises(XP.XError) as e:
            XP.publish(self.TEXT, now=self.NOW)
        self.assertEqual(e.exception.status, 503)                 # X 키 없음
        os.environ.update({k: "v" for k in XP.KEYS})
        for bad, code in (("KOSPI rose 1.2%", 400), ("KOSPI rose 1.2% 🚀\n\nSources: Reuters", 400), ("x" * 400, 400)):
            with self.assertRaises(XP.XError) as e:
                XP.publish(bad, now=self.NOW)
            self.assertEqual(e.exception.status, code, bad[:20])


class OAuthTest(TempStore):
    def test_signature_matches_oauth_core_example(self):
        """OAuth Core 1.0 Appendix A.2(사진 예시)의 알려진 서명과 같아야 한다."""
        params = {"oauth_consumer_key": "dpf43f3p2l4k3l03", "oauth_token": "nnch734d00sl2jdk",
                  "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": "1191242096",
                  "oauth_nonce": "kllo9940pd9333jh", "oauth_version": "1.0",
                  "file": "vacation.jpg", "size": "original"}
        got = XP.signature("GET", "http://photos.example.net/photos", params,
                           "kd94hf93k423kf44", "pfkkdhi9sl3r4s00")
        self.assertEqual(got, "tR3+Ty81lMeYAr/Fid0kMTYa/WM=")

    def test_header_carries_every_oauth_field_and_is_stable(self):
        os.environ.update(X_API_KEY="ck", X_API_SECRET="cs", X_ACCESS_TOKEN="tk", X_ACCESS_TOKEN_SECRET="ts")
        with mock.patch.object(XP.time, "time", return_value=1191242096), \
             mock.patch.object(XP.secrets, "token_hex", return_value="kllo9940pd9333jh"):
            first = XP._oauth_header("POST", XP.TWEET_URL)
            second = XP._oauth_header("POST", XP.TWEET_URL)
        self.assertTrue(first.startswith("OAuth "))
        for field in ("oauth_consumer_key", "oauth_nonce", "oauth_signature", "oauth_signature_method",
                      "oauth_timestamp", "oauth_token", "oauth_version"):
            self.assertIn(field + "=", first)
        self.assertEqual(first, second)  # 같은 입력이면 같은 서명
        self.assertNotIn("ck", first.split("oauth_signature=")[1])  # 본문이 아니라 헤더에만

    def test_post_tweet_success_and_failure(self):
        os.environ.update({k: "v" for k in XP.KEYS})
        ok = mock.Mock(status_code=201)
        ok.json.return_value = {"data": {"id": "123"}}
        with mock.patch.object(XP.S._S, "post", return_value=ok) as post:
            self.assertEqual(XP.post_tweet("hello"), "123")
        self.assertEqual(post.call_args.kwargs["json"], {"text": "hello"})
        self.assertTrue(post.call_args.kwargs["headers"]["Authorization"].startswith("OAuth "))
        bad = mock.Mock(status_code=403)
        bad.json.return_value = {"title": "Forbidden", "detail": "You are not allowed to create a Tweet with duplicate content."}
        with mock.patch.object(XP.S._S, "post", return_value=bad):
            with self.assertRaises(XP.XError) as e:
                XP.post_tweet("hello")
        self.assertEqual(e.exception.status, 502)
        self.assertIn("403", str(e.exception))


class OAuth2Test(TempStore):
    """2026-12-01 이후 만든 X 앱은 OAuth 2.0 사용자 토큰만 된다. 갱신 토큰은 쓸 때마다 바뀐다."""

    ENV = {"X_CLIENT_ID": "cid", "X_CLIENT_SECRET": "csec", "X_OAUTH2_REFRESH_TOKEN": "seed-rt"}

    def fake_x(self, tweet_codes=(201,), token_status=200):
        """토큰 갱신마다 새 액세스·갱신 토큰을 주고, 글 올리기는 tweet_codes 순서대로 답하는 가짜 X."""
        calls = {"token": [], "tweet": []}
        codes = list(tweet_codes)

        def post(url, **kw):
            r = mock.Mock()
            if url == XP.TOKEN_URL:
                n = len(calls["token"]) + 1
                calls["token"].append(kw)
                r.status_code = token_status
                r.json.return_value = ({"access_token": f"at{n}", "refresh_token": f"rt{n}", "expires_in": 7200}
                                       if token_status == 200 else {"error": "invalid_request",
                                                                     "error_description": "Value passed for the token was invalid."})
                return r
            calls["tweet"].append(kw)
            r.status_code = codes.pop(0) if codes else 201
            r.json.return_value = {"data": {"id": str(100 + len(calls["tweet"]))}} if r.status_code == 201 else {"title": "Unauthorized"}
            return r
        return calls, post

    def test_mode_prefers_oauth2_and_needs_all_values(self):
        self.assertIsNone(XP.auth_mode())
        os.environ.update({k: "v" for k in XP.KEYS})
        self.assertEqual(XP.auth_mode(), "oauth1")
        os.environ.update(X_CLIENT_ID="cid", X_CLIENT_SECRET="csec")
        self.assertEqual(XP.auth_mode(), "oauth1")       # 갱신 토큰이 없으면 아직 OAuth 1.0a
        os.environ["X_OAUTH2_REFRESH_TOKEN"] = "rt"
        self.assertEqual(XP.auth_mode(), "oauth2")
        self.assertEqual(XP.status()["auth"], "oauth2")

    def test_refreshes_once_keeps_rotated_token_private_and_reuses_access_token(self):
        os.environ.update(self.ENV)
        calls, post = self.fake_x()
        with mock.patch.object(XP.S._S, "post", side_effect=post):
            self.assertEqual(XP.post_tweet("one"), "101")
            self.assertEqual(XP.post_tweet("two"), "102")
        self.assertEqual(len(calls["token"]), 1)          # 두 번째 글은 저장한 액세스 토큰을 그대로
        first = calls["token"][0]
        self.assertEqual(first["data"]["grant_type"], "refresh_token")
        self.assertEqual(first["data"]["refresh_token"], "seed-rt")
        self.assertEqual(first["auth"], ("cid", "csec"))  # 기밀 클라이언트는 Basic 인증
        self.assertEqual([c["headers"]["Authorization"] for c in calls["tweet"]], ["Bearer at1", "Bearer at1"])
        saved = json.loads(XP.TOKENS.read_text())
        self.assertEqual(saved["refresh_token"], "rt1")    # X가 바꿔 준 갱신 토큰을 남긴다
        self.assertNotIn("seed-rt", XP.TOKENS.read_text())  # .env 값은 해시로만
        self.assertEqual(os.stat(XP.TOKENS).st_mode & 0o777, 0o600)

    def test_expired_access_token_and_new_seed(self):
        os.environ.update(self.ENV)
        calls, post = self.fake_x()
        with mock.patch.object(XP.S._S, "post", side_effect=post):
            XP.post_tweet("one")
            saved = json.loads(XP.TOKENS.read_text())
            saved["expires_at"] = 0
            XP._save_tokens(saved)
            XP.post_tweet("two")                          # 끝난 토큰 → 저장된 갱신 토큰(rt1)으로
            os.environ["X_OAUTH2_REFRESH_TOKEN"] = "new-seed"
            XP.post_tweet("three")                        # .env 값이 바뀌면 그 값부터
        self.assertEqual([c["data"]["refresh_token"] for c in calls["token"]], ["seed-rt", "rt1", "new-seed"])

    def test_401_forces_one_refresh_then_retries(self):
        os.environ.update(self.ENV)
        calls, post = self.fake_x(tweet_codes=(401, 201))
        with mock.patch.object(XP.S._S, "post", side_effect=post):
            self.assertEqual(XP.post_tweet("hello"), "102")
        self.assertEqual(len(calls["token"]), 2)
        self.assertEqual([c["headers"]["Authorization"] for c in calls["tweet"]], ["Bearer at1", "Bearer at2"])
        calls, post = self.fake_x(tweet_codes=(401, 401))
        with mock.patch.object(XP.S._S, "post", side_effect=post):
            with self.assertRaises(XP.XError) as e:
                XP.post_tweet("hello")
        self.assertEqual((e.exception.status, len(calls["tweet"])), (502, 2))  # 두 번째 401에서 멈춘다

    def test_dead_refresh_token_is_503_without_leaking_values(self):
        os.environ.update(self.ENV)
        calls, post = self.fake_x(token_status=400)
        with mock.patch.object(XP.S._S, "post", side_effect=post):
            with self.assertRaises(XP.XError) as e:
                XP.post_tweet("hello")
        self.assertEqual(e.exception.status, 503)
        self.assertEqual(calls["tweet"], [])
        for secret_value in self.ENV.values():
            self.assertNotIn(secret_value, str(e.exception))
        self.assertFalse(XP.TOKENS.exists())


class ExcerptTest(unittest.TestCase):
    HTML = ("<html><head><style>p{}</style></head><body><nav>menu</nav>"
            + "<p>" + "KOSPI closed higher as foreign investors bought chips. " * 6 + "</p>"
            + "<p>Subscribe to continue reading this article.</p>"
            + "<p>" + "Never shown paragraph. " * 5 + "</p></body></html>")

    def test_extracts_paragraphs_and_stops_at_paywall(self):
        resp = mock.Mock(text=self.HTML, status_code=200)
        resp.raise_for_status = lambda: None
        with mock.patch.object(XP.S._S, "get", return_value=resp):
            got = XP.excerpt("https://example.com/a")
        self.assertTrue(got["paywalled"])
        self.assertIn("foreign investors", got["text"])
        self.assertNotIn("Never shown", got["text"])
        self.assertNotIn("menu", got["text"])

    def test_blocked_or_empty_article_returns_none(self):
        with mock.patch.object(XP.S._S, "get", side_effect=TimeoutError):
            self.assertIsNone(XP.excerpt("https://example.com/a"))
        resp = mock.Mock(text="<html><body></body></html>")
        resp.raise_for_status = lambda: None
        with mock.patch.object(XP.S._S, "get", return_value=resp):
            self.assertIsNone(XP.excerpt("https://example.com/b"))  # 문단이 없으면 발췌로 쓰지 않는다


class CollectTest(TempStore):
    def test_candidates_attach_excerpts_and_wake_flag(self):
        now = at("2026-12-05T09:00")
        items = [art("Reuters", "KOSPI jumps 2% as Samsung Electronics rallies", 1, now=now, link="https://r/1"),
                 art("Yonhap", "KOSPI rises 2% led by Samsung Electronics", 2, now=now, link="https://y/1")]
        got_ex = {"url": "https://r/1", "text": "body " * 50, "chars": 250, "paywalled": False}
        with mock.patch.object(XP, "fetch_all", return_value=(items, ["CNBC: Timeout"])), \
             mock.patch.object(XP, "excerpt", side_effect=lambda u: dict(got_ex, url=u)):
            data = XP.candidates(now, limit=3, force=True)
        self.assertTrue(data["wake"])
        self.assertEqual(data["errors"], ["CNBC: Timeout"])
        self.assertEqual(data["status"]["remaining"], XP.DAILY_DEFAULT)  # 기본 12건
        cand = data["candidates"][0]
        self.assertEqual((cand["title"], cand["outlets"], cand["cross"]), ("KOSPI jumps 2% as Samsung Electronics rallies", 2, True))
        self.assertEqual([e["source"] for e in cand["excerpts"]], ["Reuters", "Yonhap"])  # 교차 보도 두 곳을 읽어 준다
        self.assertTrue(all(len(e["text"]) > 0 for e in cand["excerpts"]))

    def test_no_candidates_no_wake_and_failed_feeds_keep_serving(self):
        now = at("2026-12-05T09:00")
        with mock.patch.object(XP, "fetch_all", return_value=([], ["Reuters: HTTPError"])):
            data = XP.candidates(now, force=True)
        self.assertEqual((data["candidates"], data["wake"]), ([], False))
        self.assertEqual(data["errors"], ["Reuters: HTTPError"])


class ServerApiTest(TempStore):
    """server.py의 /api/x/* — Bearer 인증, 503(미설정), dry_run."""

    def setUp(self):
        super().setUp()
        import server
        self.server = server
        self.client = __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(server.app)

    def test_secret_unset_is_503_and_wrong_bearer_is_401(self):
        self.assertEqual(self.client.get("/api/x/candidates").status_code, 503)
        self.assertEqual(self.client.post("/api/x/publish", json={"text": "x"}).status_code, 503)
        os.environ["X_RELAY_SECRET"] = "s3cret"
        self.assertEqual(self.client.get("/api/x/candidates").status_code, 401)
        self.assertEqual(self.client.get("/api/x/candidates", headers={"Authorization": "Bearer nope"}).status_code, 401)
        self.assertEqual(self.client.post("/api/x/publish", json={"text": "x"},
                                          headers={"Authorization": "Bearer nope"}).status_code, 401)

    def test_candidates_with_bearer(self):
        os.environ["X_RELAY_SECRET"] = "s3cret"
        with mock.patch.object(XP, "fetch_all", return_value=([], [])):
            r = self.client.get("/api/x/candidates", headers={"Authorization": "Bearer s3cret"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["status"]["limit"], XP.DAILY_DEFAULT)  # 기본 12건
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_candidates_limit_is_accepted_up_to_fifteen(self):
        """limit=12(기본)까지 422 없이 통과, 상한을 넘는 요청만 422."""
        os.environ["X_RELAY_SECRET"] = "s3cret"
        h = {"Authorization": "Bearer s3cret"}
        with mock.patch.object(XP, "fetch_all", return_value=([], [])):
            for q, code in (("?limit=12", 200), ("?limit=15", 200), ("?limit=16", 422), ("?limit=0", 422)):
                self.assertEqual(self.client.get("/api/x/candidates" + q, headers=h).status_code, code, q)

    def test_publish_dry_run_and_validation(self):
        os.environ["X_RELAY_SECRET"] = "s3cret"
        h = {"Authorization": "Bearer s3cret"}
        text = "KOSPI rose 1.2% as chipmakers rallied.\n\nSources: Reuters"
        with mock.patch.object(XP, "post_tweet") as post:
            r = self.client.post("/api/x/publish", json={"text": text, "topic_key": "k1", "dry_run": True}, headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["dry_run"])
        post.assert_not_called()
        r = self.client.post("/api/x/publish", json={"text": "KOSPI rose" + "x" * 300}, headers=h)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_health_shows_publish_state_without_secrets(self):
        os.environ["X_RELAY_SECRET"] = "s3cret"
        body = self.client.get("/api/health").json()["x"]
        self.assertEqual((body["enabled"], body["posted"]), (True, 0))
        self.assertNotIn("s3cret", json.dumps(body))


if __name__ == "__main__":
    unittest.main()
