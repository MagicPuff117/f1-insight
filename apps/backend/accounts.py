"""Учётные записи, непрозрачные сессии и личные подборки."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
from time import time
from typing import Literal
from uuid import uuid4

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.concurrency import run_in_threadpool


owner = ContextVar("account", default=None)
COOKIE = "f1_session"
SESSION_TTL = 30 * 86400
_DUMMY = bcrypt.hashpw(secrets.token_bytes(32), bcrypt.gensalt())


@contextmanager
def store():
    root = Path(os.getenv("F1_STATE_DIR", ".state"))
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    with closing(sqlite3.connect(root / "accounts.sqlite")) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id TEXT PRIMARY KEY, login TEXT UNIQUE COLLATE NOCASE, password_hash BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                digest TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), expires INTEGER);
            CREATE TABLE IF NOT EXISTS attempts(bucket TEXT, created INTEGER);
            CREATE INDEX IF NOT EXISTS attempt_time ON attempts(created);
            CREATE TABLE IF NOT EXISTS comparisons(
                id TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), data TEXT, version INTEGER);
            CREATE INDEX IF NOT EXISTS comparisons_owner ON comparisons(user_id);
            CREATE TABLE IF NOT EXISTS proposals(
                token TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), target TEXT,
                version INTEGER, data TEXT, expires INTEGER);
        """)
        yield db


def digest(value):
    return sha256(value.encode()).hexdigest()


def current(request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with store() as db:
        return db.execute("""SELECT id, login FROM users JOIN sessions ON users.id=sessions.user_id
                             WHERE digest=? AND expires>?""", (digest(token), time())).fetchone()


def client_header(request: Request):
    # Cross-origin POST requires a successful CORS preflight.
    if request.method == "POST" and request.headers.get("x-f1-client") != "1":
        raise HTTPException(403, "Недопустимый источник запроса")


async def authenticated(request: Request, response: Response, _=Depends(client_header)):
    user = await run_in_threadpool(current, request)
    if not user:
        raise HTTPException(401, "Войдите в аккаунт")
    response.headers["Cache-Control"] = "no-store"
    token = owner.set(user["id"])
    try:
        yield user["id"]
    finally:
        owner.reset(token)


router = APIRouter(prefix="/api", dependencies=[Depends(client_header)])


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login: str = Field(pattern=r"^[a-zA-Z0-9_-]{3,32}$")
    password: SecretStr
    remember: bool = True
    lang: Literal["ru", "en"] = "ru"


class Registration(Credentials):
    confirmation: SecretStr


def throttle(request, login):
    now = int(time())
    ip = request.client.host if request.client else "local"
    if os.getenv("F1_BEHIND_CADDY") == "1":
        ip = request.headers.get("x-f1-remote", ip)
    buckets = [(digest("client:"+ip), 30), (digest("login:"+login.lower()), 10)]
    with store() as db:
        db.execute("DELETE FROM attempts WHERE created<=?", (now-300,))
        for key, limit in buckets:
            if db.execute("SELECT COUNT(*) FROM attempts WHERE bucket=?", (key,)).fetchone()[0] >= limit:
                raise HTTPException(429, "Слишком много попыток. Повторите через 5 минут.")
            db.execute("INSERT INTO attempts VALUES(?,?)", (key, now))


def sign_in(account, request, response):
    raw = account.password.get_secret_value()
    if len(raw) < 10 or len(raw.encode()) > 72 or not raw.strip():
        raise HTTPException(422, "Пароль: от 10 символов до 72 байт UTF-8")
    if isinstance(account, Registration) and account.password != account.confirmation:
        raise HTTPException(422, "Пароли не совпадают")
    throttle(request, account.login)
    with store() as db:
        if isinstance(account, Registration):
            user_id, login = uuid4().hex, account.login
            hashed = bcrypt.hashpw(raw.encode(), bcrypt.gensalt(rounds=12))
            try:
                db.execute("INSERT INTO users VALUES(?,?,?)", (user_id, login, hashed))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Этот логин занят") from None
        else:
            user = db.execute("SELECT * FROM users WHERE login=?", (account.login,)).fetchone()
            if not bcrypt.checkpw(raw.encode(), user["password_hash"] if user else _DUMMY) or not user:
                raise HTTPException(401, "Неверный логин или пароль")
            user_id, login = user["id"], user["login"]
        session = secrets.token_urlsafe(32)
        now = int(time())
        db.execute("DELETE FROM sessions WHERE expires<=? OR digest=?",
                   (now, digest(request.cookies.get(COOKIE,""))))
        db.execute("INSERT INTO sessions VALUES(?,?,?)",
                   (digest(session), user_id, now+(SESSION_TTL if account.remember else 43200)))
    secure = request.url.scheme == "https" or request.url.hostname not in ("localhost","127.0.0.1","::1")
    android = request.headers.get("origin") == "https://localhost"
    response.set_cookie(COOKIE, session, httponly=True, secure=secure, path="/api",
                        samesite="none" if android and secure else "lax",
                        max_age=SESSION_TTL if account.remember else None)
    response.headers["Cache-Control"] = "no-store"
    return {"login":login}


@router.post("/auth/register")
def register(account: Registration, request: Request, response: Response):
    return sign_in(account, request, response)


@router.post("/auth/login")
def login(account: Credentials, request: Request, response: Response):
    return sign_in(account, request, response)


@router.get("/auth/me")
def me(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    user = current(request)
    return {"login":user["login"] if user else None}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    with store() as db:
        db.execute("DELETE FROM sessions WHERE digest=?", (digest(request.cookies.get(COOKIE,"")),))
    android = request.headers.get("origin") == "https://localhost"
    response.delete_cookie(COOKIE, path="/api", secure=android or request.url.scheme=="https",
                           httponly=True, samesite="none" if android else "lax")
    return {"login":None}


@router.get("/comparisons")
def collection(user=Depends(authenticated)):
    with store() as db:
        rows = db.execute("SELECT id,data FROM comparisons WHERE user_id=? ORDER BY rowid DESC", (user,))
        return [dict(id=row["id"], **json.loads(row["data"])) for row in rows]


def propose(data, target=None):
    user = owner.get()
    if not user:
        raise HTTPException(401, "Войдите в аккаунт")
    token, now = secrets.token_urlsafe(24), int(time())
    old = None
    with store() as db:
        db.execute("DELETE FROM proposals WHERE expires<=?", (now,))
        if target:
            old = db.execute("SELECT version,data FROM comparisons WHERE user_id=? AND id=?",
                             (user, target)).fetchone()
            if not old:
                raise HTTPException(404, "Сравнение не найдено")
        db.execute("INSERT INTO proposals VALUES(?,?,?,?,?,?)",
                   (digest(token), user, target, old["version"] if old else 0, json.dumps(data), now+600))
    return dict(token=token, before=json.loads(old["data"]) if old else None, after=data)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    token: str = Field(min_length=32,max_length=32)
    confirm: bool
    lang: Literal["ru","en"] = "ru"


@router.post("/comparisons/decide")
def decide(decision: Decision, user=Depends(authenticated)):
    with store() as db:
        db.execute("BEGIN IMMEDIATE")
        key = digest(decision.token)
        row = db.execute("SELECT * FROM proposals WHERE token=? AND user_id=? AND expires>?",
                         (key,user,time())).fetchone()
        if not row:
            raise HTTPException(409, "Предложение недоступно или уже обработано")
        db.execute("DELETE FROM proposals WHERE token=?", (key,))
        if not decision.confirm:
            return {"saved":False}
        if row["target"]:
            changed = db.execute("""UPDATE comparisons SET data=?,version=version+1
                                    WHERE user_id=? AND id=? AND version=?""",
                                 (row["data"],user,row["target"],row["version"]))
            if not changed.rowcount:
                raise HTTPException(409, "Сравнение изменилось. Обновите список.")
        else:
            db.execute("INSERT INTO comparisons VALUES(?,?,?,1)", (uuid4().hex,user,row["data"]))
    return {"saved":True}
