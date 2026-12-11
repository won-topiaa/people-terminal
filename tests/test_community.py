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
