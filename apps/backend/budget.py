"""Опциональные персональные ограничения по журналу за скользящий час."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import os
import sqlite3
from threading import Lock
from fastapi import HTTPException

from . import accounts, metrics

_lock = Lock()
_active = set()


def _usage(user):
    path = metrics.database()
    if not path.exists():
        return 0, 0, 0
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='trace_owners'").fetchone():
            return 0, 0, 0
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        return db.execute("""SELECT count(*), coalesce(sum(input_tokens+output_tokens),0),
                    coalesce(sum(input_tokens IS NULL OR output_tokens IS NULL),0)
                FROM events JOIN trace_owners USING(trace_id)
                WHERE finished_utc>=? AND kind='model' AND user_id=?""", (since, user)).fetchone()


@contextmanager
def check():
    user = accounts.owner.get()
    calls = int(os.getenv("AI_USER_CALLS_HOUR") or 0)
    tokens = int(os.getenv("AI_USER_TOKENS_HOUR") or 0)
    if not user or not (calls or tokens):
        yield
        return
    with _lock:
        if user in _active:
            raise HTTPException(429, "Дождитесь завершения предыдущего обращения.")
        _active.add(user)
    try:
        try:
            count, used, missing = _usage(user)
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Не удалось проверить персональный лимит.") from None
        if calls and count >= calls:
            raise HTTPException(429, "Исчерпан личный лимит обращений за час.")
        if tokens and (used >= tokens or missing):
            raise HTTPException(429, "Личный бюджет токенов исчерпан или расход неизвестен.")
        yield
    finally:
        with _lock:
            _active.discard(user)
