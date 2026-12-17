"""First-party, public-read discussions. Google credentials are verified, never stored."""
from __future__ import annotations

import hashlib
import logging
import ipaddress
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from collections import defaultdict, deque
from contextlib import closing, contextmanager
from functools import lru_cache, partial
from pathlib import Path
from typing import Annotated

import requests
from fastapi import APIRouter, Depends, File, HTTPException, Path as PathParam, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from google.auth import exceptions as google_errors
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from pydantic import BaseModel, ConfigDict, Field

from .sources import CACHE

log = logging.getLogger("community")

MAX_BODY = 16384
# 글에 붙이는 그림: 5MB까지, 매직 바이트로 실제 꼴을 확인한 뒤 무작위 이름으로 저장한다.
MAX_IMAGE = 5 * 1024 * 1024
IMAGE_HOURLY = 20
IMAGE_ORPHAN_TTL = 86400  # 글에 붙지 않은 업로드는 하루 뒤 지운다(올릴 때 1시간에 한 번 청소)
IMAGE_URL = "/api/community/uploads/"
IMAGE_NAME = re.compile(r"[0-9a-f]{32}\.(?:png|jpg|gif|webp)")
IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
IMAGE_SUFFIXES = {"png", "jpg", "jpeg", "gif", "webp"}
DB = CACHE / "community" / "board.sqlite3"
COOKIE_PATH = "/api/community"
SESSION = "pt_community_session"
CHALLENGE = "pt_community_challenge"
SESSION_TTL = 7 * 86400
CHALLENGE_TTL = 300
PAGE = 20
MAX_ID = 2**63 - 1
# 자동 글(장 마감 브리핑·정치 이슈)을 올리는 계정. 구글 회원 subject는 sub의 SHA-256(64자 16진수)이라 겹치지 않고,
# 회원 별칭은 'Investor-…'로만 만들어 이 이름과도 겹치지 않는다. 세션이 없어 로그인·탈퇴할 수 없다.
SYSTEM_SUBJECT = "system:workers-terminal"
SYSTEM_ALIAS = "Workers Terminal"
# 회원이 직접 정하는 이름: 2~20자, 글자·숫자로 시작·끝(사이엔 공백·_·-·.). 대소문자·공백·기호만 다른 이름은 같은 이름으로 본다.
# 사이트·운영자로 보일 이름과 자동 별칭 꼴(Investor-8자리)은 못 쓰고, 하루(24시간)에 3번까지 바꾼다
AUTO_ALIAS = re.compile(r"Investor-[0-9a-f]{8}")
ALIAS_MIN, ALIAS_MAX, ALIAS_CHANGES_PER_DAY = 2, 20, 3
_ALIAS = re.compile(r"[^\W_](?:[\w .\-]*[^\W_])?")
_RESERVED = ("workersterminal", "워커스터미널", "관리자", "운영자", "운영진", "공식")  # 붙여 써도 막는다
_RESERVED_WORD = re.compile(r"(?<![a-z])(?:admin|administrator|moderator|official)(?![a-z])")  # 낱말일 때만(Badminton은 됨)
ItemId = Annotated[int, PathParam(gt=0, le=MAX_ID)]
Cursor = Annotated[int | None, Query(gt=0, le=MAX_ID)]
_challenge_lock = threading.Lock()
_challenge_hits: dict[str, deque[float]] = defaultdict(deque)
_sweep_lock = threading.Lock()
_swept = 0.0  # 마지막으로 붙지 않은 업로드를 청소한 때(초)


class BoundedBodyRoute(APIRoute):
    """본문 크기를 미리 막는 라우트. 넘으면 413이고, 본문을 끝까지 받지 않고 끊는다."""
    limit = MAX_BODY

    def get_route_handler(self):
        handler = super().get_route_handler()
        limit = self.limit

        async def bounded(request: Request):
            length = request.headers.get("content-length")
            if length:
                try:
                    size = int(length)
                except ValueError as exc:
                    raise HTTPException(400, "invalid_content_length") from exc
                if size > limit:
                    raise HTTPException(413, "request_too_large")

            received = 0

            async def receive():
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, "request_too_large")
                return message

            return await handler(Request(request.scope, receive))

        return bounded


class ImageBodyRoute(BoundedBodyRoute):
    """그림 한 장(MAX_IMAGE)과 multipart 머리를 넉넉히 담는 본문 한도."""
    limit = MAX_IMAGE + 64 * 1024


router = APIRouter(prefix="/api/community", route_class=BoundedBodyRoute)
# 그림 올리기·받기는 본문이 커서(BoundedBodyRoute의 16KB 제한) 따로 둔다. 크기는 올리는 곳에서 MAX_IMAGE로 막는다.
image_router = APIRouter(prefix="/api/community", route_class=ImageBodyRoute)


@lru_cache(maxsize=1)
def _init(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS members(id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT UNIQUE NOT NULL,
                alias TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, member INTEGER NOT NULL REFERENCES members ON DELETE CASCADE,
                expires INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS challenges(nonce TEXT PRIMARY KEY, expires INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS topics(id INTEGER PRIMARY KEY AUTOINCREMENT, member INTEGER NOT NULL REFERENCES members ON DELETE CASCADE,
                title TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY AUTOINCREMENT, topic INTEGER NOT NULL REFERENCES topics ON DELETE CASCADE,
                member INTEGER NOT NULL REFERENCES members ON DELETE CASCADE, body TEXT NOT NULL, created INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS replies_topic ON replies(topic,id);
            CREATE INDEX IF NOT EXISTS topics_member ON topics(member,created);
            CREATE INDEX IF NOT EXISTS replies_member ON replies(member,created);
            CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires);
            CREATE TABLE IF NOT EXISTS alias_changes(member INTEGER NOT NULL REFERENCES members ON DELETE CASCADE, at INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS alias_changes_member ON alias_changes(member,at);
            CREATE TABLE IF NOT EXISTS uploads(name TEXT PRIMARY KEY, member INTEGER NOT NULL REFERENCES members ON DELETE CASCADE,
                type TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS uploads_member ON uploads(member,created);
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(members)")}
        if "alias" not in columns:
            db.execute("ALTER TABLE members ADD COLUMN alias TEXT")
        for (member,) in db.execute("SELECT id FROM members WHERE alias IS NULL OR alias=''").fetchall():
            db.execute("UPDATE members SET alias=? WHERE id=?", (_new_alias(db), member))
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS members_alias ON members(alias)")
        # 자동 글: seed = 같은 글을 두 번 올리지 않는 열쇠, title_en·body_en = 영어 화면용,
        # image = 글에 붙인 그림의 파일 이름(예전 글은 비어 있어 그대로 읽힌다)
        topic_columns = {row[1] for row in db.execute("PRAGMA table_info(topics)")}
        for column in ("seed", "title_en", "body_en", "image"):
            if column not in topic_columns:
                db.execute(f"ALTER TABLE topics ADD COLUMN {column} TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS topics_seed ON topics(seed)")


def _new_alias(db) -> str:
    while True:
        alias = f"Investor-{secrets.token_hex(4)}"
        if not db.execute("SELECT 1 FROM members WHERE alias=?", (alias,)).fetchone():
            return alias


@contextmanager
def connection(write=False):
    _init(DB)
    with closing(sqlite3.connect(DB)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            db.execute("DELETE FROM challenges WHERE expires<=?", (now,))
            db.execute("DELETE FROM alias_changes WHERE at<=?", (now - 86400,))
        yield db


def alias_key(alias: str) -> str:
    """같은 이름인지 볼 때 쓰는 꼴: 호환 문자 정리·대소문자 무시, 공백·_·-·. 빼기."""
    return re.sub(r"[\s_.\-]", "", unicodedata.normalize("NFKC", alias).casefold())


def clean_alias(raw: str) -> str:
    """회원이 적은 이름을 정리한다(전각→반각, 겹친 공백 하나로). 규칙에 안 맞으면 422."""
    alias = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", raw)).strip()
    if not ALIAS_MIN <= len(alias) <= ALIAS_MAX or not _ALIAS.fullmatch(alias):
        raise HTTPException(422, "invalid_alias")
    return alias


def reserved_alias(alias: str) -> bool:
    key = alias_key(alias)
    return (any(word in key for word in _RESERVED) or re.fullmatch(r"investor[0-9a-f]{8}", key) is not None
            or _RESERVED_WORD.search(unicodedata.normalize("NFKC", alias).casefold()) is not None)


def _named(alias: str | None) -> bool:
    return bool(alias) and not AUTO_ALIAS.fullmatch(alias)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def image_dir() -> Path:
    """올린 그림은 게시판 DB 옆(CACHE/community/uploads)에 둔다. CACHE는 코드 폴더 밖이라 배포해도 남는다."""
    return DB.parent / "uploads"


def _image_kind(head: bytes) -> str | None:
    """파일 앞부분(매직 바이트)으로 실제 그림 꼴을 알아본다. 이름·Content-Type은 보낸 쪽이 정할 수 있다."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def _image_name(raw: str | None) -> str | None:
    """글에 붙일 그림 이름. 주소(/api/community/uploads/…)로 보내도 받고, 꼴이 다르면 422."""
    name = (raw or "").strip().removeprefix(IMAGE_URL)
    if not name:
        return None
    if not IMAGE_NAME.fullmatch(name):
        raise HTTPException(422, "invalid_image")
    return name


def _sweep_uploads(now: int) -> None:
    """글에 붙지 않은 채 하루가 지난 업로드를 지운다(올릴 때 한 시간에 한 번)."""
    global _swept
    if now - _swept < 3600:
        return
    with _sweep_lock:
        if now - _swept < 3600:
            return
        _swept = now
        with connection(write=True) as db:
            stale = [row[0] for row in db.execute("""SELECT name FROM uploads WHERE created<=? AND name NOT IN
                (SELECT image FROM topics WHERE image IS NOT NULL)""", (now - IMAGE_ORPHAN_TTL,)).fetchall()]
            db.executemany("DELETE FROM uploads WHERE name=?", [(name,) for name in stale])
        for name in stale:
            (image_dir() / name).unlink(missing_ok=True)


def _client_id() -> str:
    return os.environ.get("COMMUNITY_GOOGLE_CLIENT_ID", "").strip()


def _member(db, request: Request, required=True) -> int | None:
    token = request.cookies.get(SESSION)
    row = token and db.execute("SELECT member FROM sessions WHERE token=? AND expires>?",
                               (_digest(token), time.time())).fetchone()
    if not row and required:
        raise HTTPException(401, "sign_in_required")
    return row[0] if row else None


def same_origin(request: Request) -> None:
    origin = f"{request.url.scheme}://{request.url.netloc}"
    if (request.headers.get("origin") != origin or
            (request.url.scheme != "https" and request.url.hostname not in {"localhost", "127.0.0.1", "::1"})):
        raise HTTPException(403, "same_origin_required")


def _cookie(response: Response, request: Request, name: str, value: str, ttl: int) -> None:
    response.set_cookie(name, value, max_age=ttl, path=COOKIE_PATH, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict")


def _verify(credential: str, client_id: str) -> dict:
    try:
        with requests.Session() as session:
            return id_token.verify_oauth2_token(credential, partial(GoogleRequest(session=session), timeout=5), client_id)
    except google_errors.TransportError as exc:
        raise HTTPException(503, "identity_service_unavailable") from exc
    except (ValueError, google_errors.GoogleAuthError) as exc:
        raise HTTPException(401, "invalid_google_credential") from exc


class Credential(BaseModel):
    credential: str = Field(min_length=1, max_length=8192)


class Reply(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    body: str = Field(min_length=1, max_length=3000)


class Topic(Reply):
    title: str = Field(min_length=1, max_length=140)
    image: str | None = Field(default=None, max_length=200)


def _challenge_limited(request: Request, now: float) -> bool:
    raw_ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
    try:
        address = str(ipaddress.ip_address(raw_ip.strip()))
    except ValueError:
        address = "unknown"
    key = _digest(address)
    with _challenge_lock:
        for visitor, hits in list(_challenge_hits.items()):
            while hits and hits[0] <= now - 600:
                hits.popleft()
            if not hits:
                del _challenge_hits[visitor]
        if key not in _challenge_hits and len(_challenge_hits) >= 10000:
            return True
        hits = _challenge_hits[key]
        if len(hits) >= 10:
            return True
        hits.append(now)
        return False


@router.get("/session")
def session(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    with connection() as db:
        member = _member(db, request, required=False)
        alias = db.execute("SELECT alias FROM members WHERE id=?", (member,)).fetchone()[0] if member else None
    return {"member": alias, "named": _named(alias), "google_client_id": _client_id() or None}


@router.post("/challenge", dependencies=[Depends(same_origin)])
def challenge(request: Request, response: Response):
    if not _client_id():
        raise HTTPException(503, "sign_in_not_configured")
    secret = secrets.token_urlsafe(32)
    nonce = _digest(secret)
    now = int(time.time())
    if _challenge_limited(request, now):
        raise HTTPException(429, "try_later")
    with connection(write=True) as db:
        db.execute("DELETE FROM challenges WHERE expires<=? OR nonce=?", (now, _digest(request.cookies.get(CHALLENGE, ""))))
        if db.execute("SELECT count(*) FROM challenges").fetchone()[0] >= 1000:
            raise HTTPException(429, "try_later")
        db.execute("INSERT INTO challenges VALUES(?,?)", (nonce, now + CHALLENGE_TTL))
    response.headers["Cache-Control"] = "no-store"
    _cookie(response, request, CHALLENGE, secret, CHALLENGE_TTL)
    return {"nonce": nonce}


@router.post("/login", dependencies=[Depends(same_origin)])
def login(data: Credential, request: Request, response: Response):
    client = _client_id()
    if not client:
        raise HTTPException(503, "sign_in_not_configured")
    nonce = _digest(request.cookies.get(CHALLENGE, ""))
    now = int(time.time())
    with connection(write=True) as db:
        if not db.execute("DELETE FROM challenges WHERE nonce=? AND expires>?", (nonce, now)).rowcount:
            raise HTTPException(401, "login_expired")
    claims = _verify(data.credential, client)
    sub = claims.get("sub")
    if claims.get("nonce") != nonce or not isinstance(sub, str) or not 1 <= len(sub) <= 255:
        raise HTTPException(401, "invalid_google_credential")
    subject, token = _digest(sub), secrets.token_urlsafe(32)
    with connection(write=True) as db:
        db.execute("INSERT INTO members(subject,alias) VALUES(?,?) ON CONFLICT(subject) DO NOTHING",
                   (subject, _new_alias(db)))
        member = db.execute("SELECT id,alias FROM members WHERE subject=?", (subject,)).fetchone()
        db.execute("DELETE FROM sessions WHERE expires<=? OR token=?", (now, _digest(request.cookies.get(SESSION, ""))))
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (_digest(token), member["id"], now + SESSION_TTL))
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(CHALLENGE, path=COOKIE_PATH)
    _cookie(response, request, SESSION, token, SESSION_TTL)
    return {"member": member["alias"], "named": _named(member["alias"])}


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: str = Field(min_length=1, max_length=60)


@router.put("/profile", dependencies=[Depends(same_origin)])
def profile(data: Profile, request: Request, response: Response):
    """회원 이름 바꾸기. 지난 글·댓글에도 새 이름이 보인다. 쓰는 이름·못 쓰는 이름 409, 하루 3번 넘으면 429."""
    alias = clean_alias(data.alias)
    response.headers["Cache-Control"] = "no-store"
    with connection(write=True) as db:  # BEGIN IMMEDIATE: 두 사람이 같은 이름을 동시에 가져가지 못한다
        member, now = _member(db, request), int(time.time())
        current = db.execute("SELECT alias FROM members WHERE id=?", (member,)).fetchone()[0]
        if alias == current:
            return {"member": alias, "named": _named(alias)}
        key = alias_key(alias)
        if reserved_alias(alias) or any(alias_key(other) == key for (other,) in
                                        db.execute("SELECT alias FROM members WHERE id<>?", (member,))):
            raise HTTPException(409, "alias_unavailable")
        if db.execute("SELECT count(*) FROM alias_changes WHERE member=? AND at>?",
                      (member, now - 86400)).fetchone()[0] >= ALIAS_CHANGES_PER_DAY:
            raise HTTPException(429, "alias_change_limit")
        try:
            db.execute("UPDATE members SET alias=? WHERE id=?", (alias, member))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "alias_unavailable") from exc
        db.execute("INSERT INTO alias_changes VALUES(?,?)", (member, now))
    return {"member": alias, "named": True}


@router.post("/logout", dependencies=[Depends(same_origin)])
def logout(request: Request, response: Response):
    with connection(write=True) as db:
        db.execute("DELETE FROM sessions WHERE token=?", (_digest(request.cookies.get(SESSION, "")),))
    response.delete_cookie(SESSION, path=COOKIE_PATH)
    return {"ok": True}


# 탈퇴할 때 부를 정리 함수들(회원 번호를 받는다). 커뮤니티를 가져다 쓰는 기능이 스스로 등록한다
ON_WITHDRAW: list = []


@router.delete("/membership", dependencies=[Depends(same_origin)])
def withdraw(request: Request, response: Response):
    with connection(write=True) as db:
        member = _member(db, request)
        names = [row[0] for row in db.execute("SELECT name FROM uploads WHERE member=?", (member,)).fetchall()]
        db.execute("DELETE FROM members WHERE id=?", (member,))
    for name in names:  # 탈퇴하면 올린 그림 파일도 같이 지운다(행은 위에서 지워졌다)
        (image_dir() / name).unlink(missing_ok=True)
    for hook in ON_WITHDRAW:  # 다른 기능(내 종목 점검표 등)이 그 회원 자료를 지운다
        try:
            hook(member)
        except Exception:
            log.exception("탈퇴 정리 실패")
    response.delete_cookie(SESSION, path=COOKIE_PATH)
    return {"ok": True}


@image_router.post("/uploads", status_code=201, dependencies=[Depends(same_origin)])
def upload_image(request: Request, file: UploadFile = File(...)):
    """글에 붙일 그림 하나를 올린다. 로그인한 회원만, 매직 바이트가 맞는 그림만, 5MB까지. 무작위 이름으로 보관한다."""
    with connection() as db:  # 본문을 읽기 전에 로그인부터 본다
        _member(db, request)
    declared = (file.content_type or "").split(";")[0].strip().lower()
    suffix = Path(file.filename or "").suffix.lower().removeprefix(".")
    if (declared not in {"", "application/octet-stream", *IMAGE_TYPES.values()}
            or (suffix and suffix not in IMAGE_SUFFIXES)):
        raise HTTPException(415, "unsupported_image_type")
    data = bytearray()
    while chunk := file.file.read(64 * 1024):
        data += chunk
        if len(data) > MAX_IMAGE:
            raise HTTPException(413, "image_too_large")
    kind = _image_kind(bytes(data[:12]))
    if not kind:
        raise HTTPException(415, "unsupported_image_type")
    now, name = int(time.time()), f"{secrets.token_hex(16)}.{kind}"
    _sweep_uploads(now)
    with connection(write=True) as db:
        member = _member(db, request)
        if db.execute("SELECT count(*) FROM uploads WHERE member=? AND created>?",
                      (member, now - 3600)).fetchone()[0] >= IMAGE_HOURLY:
            raise HTTPException(429, "posting_limit")
        path = image_dir() / name
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(bytes(data))
            db.execute("INSERT INTO uploads(name,member,type,size,created) VALUES(?,?,?,?,?)",
                       (name, member, IMAGE_TYPES[kind], len(data), now))
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(503, "image_storage_unavailable") from exc
    return {"name": name, "url": IMAGE_URL + name, "type": IMAGE_TYPES[kind], "size": len(data)}


@image_router.get("/uploads/{name}")
def uploaded_image(name: str):
    """올린 그림을 내보낸다. 이름은 무작위 32자라 바뀌지 않는다(오래 캐시해도 된다). 꼴이 다르면 404."""
    if not IMAGE_NAME.fullmatch(name) or not (image_dir() / name).is_file():
        raise HTTPException(404, "image_not_found")
    return FileResponse(image_dir() / name, media_type=IMAGE_TYPES[name.rsplit(".", 1)[1]],
                        headers={"Cache-Control": "public, max-age=31536000, immutable",
                                 "X-Content-Type-Options": "nosniff"})


def _public(row) -> dict:
    item = dict(row)
    item["author"] = item.pop("alias")
    item.pop("member", None)
    if "image" in item:  # 저장한 파일 이름 대신 화면이 바로 쓰는 주소로 내보낸다
        name = item.pop("image")
        item["image_url"] = IMAGE_URL + name if name else None
    if "official" in item:
        item["official"] = bool(item["official"])
    return item


def _page(rows) -> dict:
    return {"items": [_public(row) for row in rows[:PAGE]], "next": rows[PAGE - 1]["id"] if len(rows) > PAGE else None}


@router.get("/topics")
def topics(before: Cursor = None):
    with connection() as db:
        rows = db.execute("""SELECT t.id,t.title,t.title_en,m.alias,t.created,t.image,t.seed IS NOT NULL AS official,
            (SELECT count(*) FROM replies r WHERE r.topic=t.id) AS replies
            FROM topics t JOIN members m ON m.id=t.member WHERE t.id<=? ORDER BY t.id DESC LIMIT ?""",
                          (before - 1 if before else MAX_ID, PAGE + 1)).fetchall()
    return _page(rows)


@router.get("/topics/{topic}")
def discussion(topic: ItemId, before: Cursor = None):
    with connection() as db:
        row = db.execute("""SELECT t.id,t.title,t.body,t.title_en,t.body_en,t.created,t.image,m.alias,t.seed IS NOT NULL AS official
            FROM topics t JOIN members m ON m.id=t.member WHERE t.id=?""", (topic,)).fetchone()
        if not row:
            raise HTTPException(404, "topic_not_found")
        replies = db.execute("""SELECT r.id,r.body,m.alias,r.created FROM replies r
            JOIN members m ON m.id=r.member WHERE r.topic=? AND r.id<=? ORDER BY r.id DESC LIMIT ?""",
                             (topic, before - 1 if before else MAX_ID, PAGE + 1)).fetchall()
    return {"topic": _public(row), "replies": _page(replies)}


@router.post("/topics", status_code=201, dependencies=[Depends(same_origin)])
def new_topic(data: Topic, request: Request):
    image = _image_name(data.image)
    with connection(write=True) as db:
        member, now = _member(db, request), int(time.time())
        if db.execute("SELECT count(*) FROM topics WHERE member=? AND created>?", (member, now - 3600)).fetchone()[0] >= 5:
            raise HTTPException(429, "posting_limit")
        # 내가 올린 그림만 붙일 수 있다(남의 파일 이름을 넣어 보는 요청은 422)
        if image and not db.execute("SELECT 1 FROM uploads WHERE name=? AND member=?", (image, member)).fetchone():
            raise HTTPException(422, "invalid_image")
        key = db.execute("INSERT INTO topics(member,title,body,created,image) VALUES(?,?,?,?,?)",
                         (member, data.title, data.body, now, image)).lastrowid
    return {"id": key}


@router.post("/topics/{topic}/replies", status_code=201, dependencies=[Depends(same_origin)])
def reply(topic: ItemId, data: Reply, request: Request):
    with connection(write=True) as db:
        member, now = _member(db, request), int(time.time())
        if not db.execute("SELECT 1 FROM topics WHERE id=?", (topic,)).fetchone():
            raise HTTPException(404, "topic_not_found")
        if db.execute("SELECT count(*) FROM replies WHERE member=? AND created>?", (member, now - 3600)).fetchone()[0] >= 30:
            raise HTTPException(429, "posting_limit")
        key = db.execute("INSERT INTO replies(topic,member,body,created) VALUES(?,?,?,?)",
                         (topic, member, data.body, now)).lastrowid
    return {"id": key}


def seed_topic(key: str, title: str, body: str, title_en: str | None = None, body_en: str | None = None,
               created: int | None = None) -> int | None:
    """자동 글 하나. 같은 key는 한 번만 올린다(재시작·여러 번 불려도). 새로 올렸으면 글 번호, 이미 있으면 None."""
    with connection(write=True) as db:
        db.execute("INSERT INTO members(subject,alias) VALUES(?,?) ON CONFLICT(subject) DO NOTHING", (SYSTEM_SUBJECT, SYSTEM_ALIAS))
        member = db.execute("SELECT id FROM members WHERE subject=?", (SYSTEM_SUBJECT,)).fetchone()[0]
        cur = db.execute("""INSERT INTO topics(member,title,body,created,seed,title_en,body_en) VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(seed) DO NOTHING""", (member, title[:140], body[:3000], created or int(time.time()), key,
                                              title_en[:140] if title_en else None, body_en[:3000] if body_en else None))
        return cur.lastrowid if cur.rowcount else None
