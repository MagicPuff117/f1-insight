"""Локальный журнал AI. Не хранит сообщения, заголовки HTTP и тела ошибок."""

from contextlib import closing
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sqlite3
from time import monotonic

from .accounts import owner


def database():
    return Path(os.getenv("F1_STATE_DIR", ".state")) / "metrics.sqlite"


def tokens(usage, key):
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if type(value) is int and 0 <= value < 2**63 else None


def record(trace_id, operation, model, started, *, kind="model", attempt=1,
           error=None, usage=None):
    duration = round((monotonic() - started) * 1000, 2)
    incoming = tokens(usage, "prompt_tokens")
    outgoing = tokens(usage, "completion_tokens")
    reason = "missing_usage" if None in (incoming, outgoing) else "unverified_tariff"
    if kind != "model":
        reason = kind
    try:
        path = database()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, finished_utc TEXT, trace_id TEXT, kind TEXT,
                operation TEXT, model TEXT, attempt INTEGER, duration_ms REAL,
                error TEXT, input_tokens INTEGER, output_tokens INTEGER,
                estimated_cost REAL, currency TEXT, cost_reason TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS event_time ON events(finished_utc)")
            if owner.get():
                db.execute("CREATE TABLE IF NOT EXISTS trace_owners(trace_id TEXT PRIMARY KEY, user_id TEXT)")
                db.execute("INSERT OR IGNORE INTO trace_owners VALUES(?,?)", (trace_id,owner.get()))
            db.execute("""INSERT INTO events
                (finished_utc, trace_id, kind, operation, model, attempt, duration_ms,
                 error, input_tokens, output_tokens, cost_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (datetime.now(timezone.utc).isoformat(), trace_id, kind, operation,
                 model, attempt, duration, error, incoming, outgoing, reason))
    except (OSError, sqlite3.Error):
        logging.getLogger(__name__).warning("AI metrics unavailable: %s", trace_id)


def summary(hours=24):
    path = database()
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT operation, kind, count(*) AS events,
            count(error) AS errors, round(avg(duration_ms), 2) AS avg_ms,
            sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
            sum(cost_reason='missing_usage') AS missing_usage,
            sum(estimated_cost) AS estimated_cost, currency,
            sum(kind='model' AND estimated_cost IS NULL) AS unpriced_calls
            FROM events WHERE finished_utc >= strftime('%Y-%m-%dT%H:%M:%f','now',?)
            GROUP BY operation, kind, currency ORDER BY operation, kind""", (f"-{hours} hours",))
        return [dict(row) for row in rows]


if __name__ == "__main__":
    print(json.dumps({"hours": 24, "groups": summary()}, indent=2))
