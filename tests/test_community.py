"""Community API and privacy-boundary tests; Google signature verification is mocked."""
import re
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import HTTPException
from google.auth import exceptions as google_errors

from terminal import community
import server


ORIGIN = "https://terminal.test"


class CommunityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        community._init.cache_clear()
        self.db = Path(self.tmp.name) / "community.sqlite3"
        self.db_patch = patch.object(community, "DB", self.db)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.env_patch = patch.dict("os.environ", {"COMMUNITY_GOOGLE_CLIENT_ID": "test-client.apps.googleusercontent.com"})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        with community._challenge_lock:
            community._challenge_hits.clear()
        self.client = TestClient(server.app, base_url=ORIGIN)
        self.addCleanup(self.client.close)

    def post(self, path, body=None, headers=None):
        return self.client.post(path, json=body, headers={"Origin": ORIGIN, **(headers or {})})

    def sign_in(self, subject="google-subject-1"):
        challenge = self.post("/api/community/challenge")
        self.assertEqual(challenge.status_code, 200)
        nonce = challenge.json()["nonce"]
        with patch.object(community, "_verify", return_value={"sub": subject, "nonce": nonce}):
            login = self.post("/api/community/login", {"credential": "fixture"})
        self.assertEqual(login.status_code, 200, login.text)
        self.last_login = login
        self.assertRegex(login.json()["member"], re.compile(r"^Investor-[0-9a-f]{8}$"))
        return login.json()["member"]

    def test_public_read_member_writes_and_logout(self):
        self.assertEqual(self.client.get("/api/community/topics").json(), {"items": [], "next": None})
        self.assertEqual(self.post("/api/community/topics", {"title": "Unauthenticated", "body": "Blocked"}).status_code, 401)

        alias = self.sign_in()
        topic = self.post("/api/community/topics", {"title": "Evidence", "body": "A useful discussion."})
        self.assertEqual(topic.status_code, 201, topic.text)
        topic_id = topic.json()["id"]
        reply = self.post(f"/api/community/topics/{topic_id}/replies", {"body": "A sourced reply."})
        self.assertEqual(reply.status_code, 201, reply.text)

        listing = self.client.get("/api/community/topics").json()
        detail = self.client.get(f"/api/community/topics/{topic_id}").json()
        self.assertEqual(listing["items"][0]["author"], alias)
        self.assertEqual(detail["topic"]["author"], alias)
        self.assertEqual(detail["replies"]["items"][0]["body"], "A sourced reply.")
        self.assertNotIn("subject", str(listing) + str(detail))
        self.assertNotIn("email", str(listing) + str(detail))

        with closing(sqlite3.connect(self.db)) as db:
            stored_subject = db.execute("SELECT subject FROM members").fetchone()[0]
        self.assertNotIn("google-subject-1", stored_subject)
        cookie_header = self.last_login.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie_header)
        self.assertIn("samesite=strict", cookie_header)
        self.assertIn("secure", cookie_header)
        self.assertEqual(self.sign_in(), alias)

        logout = self.post("/api/community/logout")
        self.assertEqual(logout.status_code, 200)
        blocked = self.post(f"/api/community/topics/{topic_id}/replies", {"body": "After logout"})
        self.assertEqual(blocked.status_code, 401)
        self.assertEqual(self.client.get("/api/community/topics").status_code, 200)

        self.assertEqual(self.sign_in(), alias)
        token = self.client.cookies.get(community.SESSION)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE sessions SET expires=? WHERE token=?", (int(time.time()) - 1, community._digest(
                token)))
        self.assertIsNone(self.client.get("/api/community/session").json()["member"])

    def test_nonce_and_origin_are_required_and_nonce_is_single_use(self):
        challenge = self.post("/api/community/challenge")
        nonce = challenge.json()["nonce"]
        with patch.object(community, "_verify", return_value={"sub": "subject", "nonce": "wrong"}):
            self.assertEqual(self.post("/api/community/login", {"credential": "fixture"}).status_code, 401)
        self.assertEqual(self.post("/api/community/login", {"credential": "fixture"}).status_code, 401)

        foreign = self.client.post("/api/community/challenge", headers={"Origin": "https://attacker.example"})
        self.assertEqual(foreign.status_code, 403)
        missing = self.client.post("/api/community/challenge")
        self.assertEqual(missing.status_code, 403)
        self.assertTrue(nonce)

    def test_google_verifier_uses_client_audience_and_surfaces_transport_errors(self):
        with patch.object(community.id_token, "verify_oauth2_token", return_value={"sub": "verified"}) as verify:
            claims = community._verify("google-id-token", "web-client-id")
        self.assertEqual(claims, {"sub": "verified"})
        self.assertEqual(verify.call_args.args[0], "google-id-token")
        self.assertEqual(verify.call_args.args[2], "web-client-id")

        with patch.object(community.id_token, "verify_oauth2_token", side_effect=google_errors.TransportError("offline")):
            with self.assertRaises(HTTPException) as error:
                community._verify("google-id-token", "web-client-id")
        self.assertEqual(error.exception.status_code, 503)

        with patch.object(community.id_token, "verify_oauth2_token", side_effect=ValueError("invalid")):
            with self.assertRaises(HTTPException) as error:
                community._verify("bad-token", "web-client-id")
        self.assertEqual(error.exception.status_code, 401)

    def test_challenge_requests_are_rate_limited(self):
        for _ in range(10):
            self.assertEqual(self.post("/api/community/challenge").status_code, 200)
        self.assertEqual(self.post("/api/community/challenge").status_code, 429)

    def test_validation_rate_limit_and_membership_deletion(self):
        self.sign_in()
        too_long = self.post("/api/community/topics", {"title": "x" * 141, "body": "y"})
        self.assertEqual(too_long.status_code, 422)
        too_large = self.post("/api/community/topics", {"title": "x", "body": "y" * 17000})
        self.assertEqual(too_large.status_code, 413)
        streamed = self.client.post("/api/community/topics", headers={"Origin": ORIGIN, "Content-Type": "application/json"},
                                    content=iter([b'{"title":"Test","body":"', b"x" * community.MAX_BODY, b'"}']))
        self.assertEqual(streamed.status_code, 413)

        created = self.post("/api/community/topics", {"title": "Remove me", "body": "Will be deleted"})
        topic_id = created.json()["id"]
        self.assertEqual(self.post(f"/api/community/topics/{topic_id}/replies", {"body": "Also deleted"}).status_code, 201)
        for index in range(4):
            self.assertEqual(self.post("/api/community/topics", {"title": f"Topic {index}", "body": "Within limit"}).status_code, 201)
        self.assertEqual(self.post("/api/community/topics", {"title": "Too many", "body": "Rate limit"}).status_code, 429)
        deleted = self.client.delete("/api/community/membership", headers={"Origin": ORIGIN})
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/community/topics").json()["items"], [])
        self.assertEqual(self.client.get(f"/api/community/topics/{topic_id}").status_code, 404)

    def test_members_choose_their_own_unique_name(self):
        put = lambda alias, origin=ORIGIN: self.client.put("/api/community/profile", json={"alias": alias},
                                                         headers={"Origin": origin} if origin else {})
        self.assertEqual(put("여의도 개미").status_code, 401)  # 로그인 전
        auto = self.sign_in()
        self.assertFalse(self.last_login.json()["named"])
        self.assertFalse(self.client.get("/api/community/session").json()["named"])
        self.assertEqual(put("여의도 개미", origin=None).status_code, 403)

        renamed = put("  여의도   개미 ")
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json(), {"member": "여의도 개미", "named": True})
        self.assertEqual(self.client.get("/api/community/session").json()["member"], "여의도 개미")
        self.assertTrue(self.client.get("/api/community/session").json()["named"])
        topic = self.post("/api/community/topics", {"title": "Named", "body": "Posted under my name"}).json()["id"]
        self.assertEqual(self.client.get(f"/api/community/topics/{topic}").json()["topic"]["author"], "여의도 개미")
        self.assertNotIn(auto, str(self.client.get("/api/community/topics").json()))

        for bad in ("a", "x" * 21, "-dash", "ends_", "name😀", "two\u200bparts"):
            self.assertEqual(put(bad).status_code, 422, bad)
        for taken in ("Workers Terminal", "workers_terminal", "운영자 김", "Admin", "Investor-0a1b2c3d"):
            self.assertEqual(put(taken).status_code, 409, taken)

        self.sign_in("google-subject-2")  # 두 번째 회원
        self.assertEqual(put("여의도_개미").status_code, 409)  # 띄어쓰기·기호만 다르면 같은 이름
        self.assertEqual(put("ＹＥＯＵＩＤＯ").json()["member"], "YEOUIDO")
        self.assertEqual(put("Badminton").status_code, 200)
        self.assertEqual(put("Badminton").status_code, 200)  # 같은 이름으로 다시: 바꾼 횟수에 안 들어간다
        self.assertEqual(put("Seoul Value").status_code, 200)
        self.assertEqual(put("Busan Value").status_code, 429)  # 하루 3번
        self.assertEqual(put("seoul value").status_code, 429)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM alias_changes").fetchone()[0], 4)
        self.assertEqual(self.client.delete("/api/community/membership", headers={"Origin": ORIGIN}).status_code, 200)
        with closing(sqlite3.connect(self.db)) as db:  # 탈퇴하면 바꾼 기록도 지운다
            self.assertEqual(db.execute("SELECT count(*) FROM alias_changes").fetchone()[0], 1)

    def test_login_disabled_keeps_public_reads_open(self):
        with patch.dict("os.environ", {"COMMUNITY_GOOGLE_CLIENT_ID": ""}):
            state = self.client.get("/api/community/session").json()
            self.assertIsNone(state["google_client_id"])
            self.assertEqual(self.client.get("/api/community/topics").status_code, 200)
            self.assertEqual(self.post("/api/community/challenge").status_code, 503)

    def test_schema_migration_assigns_private_random_aliases(self):
        with self.db.open("wb"):
            pass
        import sqlite3
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE members(id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT UNIQUE NOT NULL)")
            db.execute("INSERT INTO members(subject) VALUES('hashed-subject')")
        community._init.cache_clear()
        community._init(self.db)
        with closing(sqlite3.connect(self.db)) as db:
            alias = db.execute("SELECT alias FROM members").fetchone()[0]
        self.assertRegex(alias, r"^Investor-[0-9a-f]{8}$")
        self.assertNotIn("hashed-subject", alias)

    def test_auto_posts_are_bilingual_once_per_key_and_marked_official(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from terminal import community_seed as CS

        brief = {"mode": "EVENING", "slot": "2026-12-11 15:50", "kr_open": False,
                 "lines": ["코스피 -5.36%·코스닥 -3.53% 하락 마감.", "외국인 2조 6,647억 순매도."],
                 "lines_en": ["KOSPI -5.36%, KOSDAQ -3.53%: lower at the close.", "Foreign investors net sold ₩2,664.7bn."]}
        issue = {"headline": "체코 원전 협력 논의", "headline_en": "Czech nuclear talks", "summary": "원전 협력을 논의했습니다.",
                 "summary_en": "Leaders discussed nuclear cooperation.", "impacts": [{"sector": "nuclear_power", "direction": "positive"}]}
        politics = {"by": "ai", "issues": [issue, {**issue, "headline": "관세 협상", "headline_en": "Tariff talks", "impacts": []}],
                    "sectors": {"nuclear_power": {"name": "원전·전력기기", "name_en": "Nuclear & power grid"}}}
        kst = ZoneInfo("Asia/Seoul")
        self.assertIsNone(CS.close_topic(brief, "2026-12-11", "2026-12-10"))          # 휴장일(마지막 거래일이 오늘이 아님)
        self.assertIsNone(CS.close_topic({**brief, "kr_open": True}, "2026-12-11", "2026-12-11"))  # 장 마감 전에 쓴 브리핑
        self.assertIsNone(CS.politics_topic({**politics, "by": "rules"}, "2026-12-11"))
        with patch.object(CS, "_done", set()):
            early = CS.run(datetime(2026, 12, 11, 7, 0, tzinfo=kst), None, "2026-12-11", politics)
            made = CS.run(datetime(2026, 12, 11, 16, 0, tzinfo=kst), brief, "2026-12-11", politics)
        with patch.object(CS, "_done", set()):  # 재시작해도 같은 날 같은 글은 다시 안 올린다
            again = CS.run(datetime(2026, 12, 11, 17, 0, tzinfo=kst), brief, "2026-12-11", politics)
        self.assertEqual((early, len(made), again), ([], 2, []))

        listing = self.client.get("/api/community/topics").json()["items"]
        self.assertEqual([x["official"] for x in listing], [True, True])
        self.assertEqual(listing[1]["title"], "[장 마감] 12월 11일 · 코스피 -5.36%·코스닥 -3.53% 하락 마감")
        self.assertEqual(listing[1]["title_en"], "[Market close] Dec 11 · KOSPI -5.36%, KOSDAQ -3.53%: lower at the close")
        self.assertEqual({x["author"] for x in listing}, {community.SYSTEM_ALIAS})
        detail = self.client.get(f"/api/community/topics/{listing[0]['id']}").json()["topic"]
        self.assertIn("영향 업종: 원전·전력기기 (긍정)", detail["body"])
        self.assertIn("Sectors: Nuclear & power grid (positive)", detail["body_en"])

        self.sign_in()  # 회원 글은 자동 글 표시가 없고 영어 칸도 비어 있다
        self.post("/api/community/topics", {"title": "My view", "body": "Rebound next week."})
        mine = self.client.get("/api/community/topics").json()["items"][0]
        self.assertEqual((mine["official"], mine["title_en"]), (False, None))
