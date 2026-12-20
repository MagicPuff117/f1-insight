"""Read-only analytics over the existing local AI metrics journal.

The module reads ``metrics.database()`` in SQLite read-only mode.  It never
writes to the journal, performs no network requests and never returns request
or message contents: only aggregate counters and the safe fields already
stored in the ``events`` table (trace id, error code, timings, token counts).
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import sqlite3

from .metrics import database

ALERT_WINDOW_MINUTES = 5
MODEL_ERROR_RATE = 0.10
MODEL_ERROR_MIN_CALLS = 10
MODEL_CONSECUTIVE_ERRORS = 3
MODEL_SLOW_P95_MS = 15000.0
MODEL_SLOW_MIN_CALLS = 10
TOOL_CONSECUTIVE_ERRORS = 3
TOP_EVENTS = 5

def _utcnow():
    return datetime.now(timezone.utc)


def _iso_utc(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_utc(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _as_text(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


def _label(value):
    text = _as_text(value)
    return text if text else "unknown"


def _token(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


def _duration(value):
    if type(value) in (int, float):
        number = float(value)
        if math.isfinite(number) and number >= 0:
            return number
    return None


def _attempt(value):
    return value if type(value) is int and value >= 0 else None


def _event_id(value):
    return value if type(value) is int else None


def _load_events(start, end):
    """Return ``(available, events)``; unavailable never raises."""
    try:
        path = Path(database())
    except (OSError, TypeError, ValueError):
        return False, []
    if not path.exists():
        return False, []
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """SELECT id, finished_utc, trace_id, kind, operation, model,
                          attempt, duration_ms, error, input_tokens, output_tokens
                   FROM events WHERE finished_utc BETWEEN ? AND ?
                   AND julianday(finished_utc) BETWEEN julianday(?) AND julianday(?)""",
                ((start-timedelta(days=1)).date().isoformat(), (end+timedelta(days=2)).date().isoformat(),
                 (start-timedelta(seconds=1)).isoformat(), (end+timedelta(seconds=1)).isoformat())
            ).fetchall()
    except (OSError, sqlite3.Error, ValueError):
        return False, []

    events = []
    for row in rows:
        raw_time = row["finished_utc"]
        ts = _parse_utc(raw_time)
        if ts is None:
            continue
        error = _as_text(row["error"])
        events.append(
            {
                "id": _event_id(row["id"]),
                "finished_utc": raw_time,
                "ts": ts,
                "trace_id": _as_text(row["trace_id"]),
                "kind": _as_text(row["kind"]),
                "operation": _as_text(row["operation"]),
                "model": _as_text(row["model"]),
                "attempt": _attempt(row["attempt"]),
                "duration_ms": _duration(row["duration_ms"]),
                "error": error,
                "has_error": error is not None,
                "input_tokens": _token(row["input_tokens"]),
                "output_tokens": _token(row["output_tokens"]),
            }
        )
    return True, events


def _percentile(sorted_values, percent):
    """Nearest-rank percentile (small-sample friendly, deterministic)."""
    if not sorted_values:
        return None
    n = len(sorted_values)
    rank = math.ceil((percent / 100.0) * n)
    index = min(max(rank - 1, 0), n - 1)
    return round(float(sorted_values[index]), 2)


def _stats(events):
    calls = len(events)
    errors = sum(1 for event in events if event["has_error"])
    input_tokens = sum(event["input_tokens"] or 0 for event in events)
    output_tokens = sum(event["output_tokens"] or 0 for event in events)
    missing_usage = sum(
        1
        for event in events
        if event["kind"] == "model"
        and (event["input_tokens"] is None or event["output_tokens"] is None)
    )
    retries = sum(
        1
        for event in events
        if event["attempt"] is not None and event["attempt"] > 1
    )
    durations = sorted(
        event["duration_ms"]
        for event in events
        if event["duration_ms"] is not None
    )
    avg_ms = round(sum(durations) / len(durations), 2) if durations else None
    return {
        "calls": calls,
        "errors": errors,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "missing_usage": missing_usage,
        "retries": retries,
        "avg_ms": avg_ms,
        "p50_ms": _percentile(durations, 50),
        "p95_ms": _percentile(durations, 95),
    }


def _empty_stats():
    return {
        "calls": 0,
        "errors": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "missing_usage": 0,
        "retries": 0,
        "avg_ms": None,
        "p50_ms": None,
        "p95_ms": None,
    }


def _empty_report(start, end, available):
    return {
        "start_utc": _iso_utc(start),
        "end_utc": _iso_utc(end),
        "available": available,
        "model": _empty_stats(),
        "tool": _empty_stats(),
        "cache": _empty_stats(),
        "joined": _empty_stats(),
        "observer": _empty_stats(),
        "operations": [],
        "slowest": [],
        "largest": [],
        "latest_errors": [],
    }


def _total_tokens(event):
    return (event["input_tokens"] or 0) + (event["output_tokens"] or 0)


def _event_view(event):
    return {
        "finished_utc": event["finished_utc"],
        "trace_id": event["trace_id"],
        "kind": event["kind"],
        "operation": event["operation"],
        "model": event["model"],
        "attempt": event["attempt"],
        "duration_ms": event["duration_ms"],
        "error": event["error"],
        "input_tokens": event["input_tokens"],
        "output_tokens": event["output_tokens"],
        "total_tokens": _total_tokens(event),
    }


def _validate_window(minutes, offset):
    for name, value in (("minutes", minutes), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer")
        if value < 0:
            raise ValueError(f"{name} must be non-negative")


def report(minutes: int, offset: int = 0) -> dict:
    """Aggregate metrics for the UTC window ``[end - minutes, end]``.

    ``end`` is shifted ``offset`` minutes back from the current UTC time.
    The returned structure is fully JSON-serialisable.  ``operation='observer'``
    is excluded from ``model``/``tool``/``cache`` and reported separately in
    ``observer`` (it remains visible in ``operations`` and top event lists).
    """
    _validate_window(minutes, offset)
    end = _utcnow() - timedelta(minutes=offset)
    start = end - timedelta(minutes=minutes)
    available, events = _load_events(start, end)
    result = _empty_report(start, end, available)
    if not available:
        return result

    window = [event for event in events if start <= event["ts"] <= end]
    observer = [e for e in window if e["operation"] == "observer"]
    model = [
        e
        for e in window
        if e["kind"] == "model" and e["operation"] != "observer"
    ]
    tool = [
        e
        for e in window
        if e["kind"] == "tool" and e["operation"] != "observer"
    ]
    cache = [
        e
        for e in window
        if e["kind"] == "cache" and e["operation"] != "observer"
    ]
    result["model"] = _stats(model)
    result["tool"] = _stats(tool)
    result["cache"] = _stats(cache)
    result["joined"] = _stats([e for e in window if e["kind"] == "joined"])
    result["observer"] = _stats(observer)

    grouped = {}
    for event in window:
        key = (_label(event["operation"]), _label(event["kind"]))
        grouped.setdefault(key, []).append(event)
    operations = []
    for (operation, kind) in sorted(grouped):
        entry = {"operation": operation, "kind": kind}
        entry.update(_stats(grouped[(operation, kind)]))
        operations.append(entry)
    result["operations"] = operations

    slowest = [event for event in window if event["duration_ms"] is not None]
    slowest.sort(
        key=lambda e: (e["duration_ms"], e["id"] if e["id"] is not None else -1),
        reverse=True,
    )
    result["slowest"] = [_event_view(e) for e in slowest[:TOP_EVENTS]]

    largest = [event for event in window if _total_tokens(event) > 0]
    largest.sort(
        key=lambda e: (_total_tokens(e), e["id"] if e["id"] is not None else -1),
        reverse=True,
    )
    result["largest"] = [_event_view(e) for e in largest[:TOP_EVENTS]]
    failures = _ordered(e for e in window if e["has_error"] and e["operation"] != "observer")
    result["latest_errors"] = [_event_view(e) for e in reversed(failures[-TOP_EVENTS:])]
    return result


def _ordered(events):
    return sorted(
        events,
        key=lambda e: (e["ts"], e["id"] if e["id"] is not None else -1),
    )


def _trailing_errors(events):
    streak = 0
    for event in reversed(events):
        if event["has_error"]:
            streak += 1
        else:
            break
    return streak


def alerts() -> list[str]:
    """Return stable codes of active problems in the last 5 minutes.

    Only model/tool events other than ``operation='observer'`` are used for
    thresholds.  Consecutive-error alerts are active only while the latest
    events form an uninterrupted error streak, so a success clears them.
    """
    end = _utcnow()
    start = end - timedelta(minutes=ALERT_WINDOW_MINUTES)
    available, events = _load_events(start, end)
    if not available:
        return ["metrics_unavailable"]

    window = [event for event in events if start <= event["ts"] <= end]
    model_events = _ordered(
        [
            e
            for e in window
            if e["kind"] == "model" and e["operation"] != "observer"
        ]
    )
    active = []

    calls = len(model_events)
    errors = sum(1 for event in model_events if event["has_error"])
    if calls >= MODEL_ERROR_MIN_CALLS and errors / calls > MODEL_ERROR_RATE:
        active.append("model_error_rate")

    if _trailing_errors(model_events) >= MODEL_CONSECUTIVE_ERRORS:
        active.append("model_consecutive")

    durations = sorted(
        event["duration_ms"]
        for event in model_events
        if event["duration_ms"] is not None
    )
    if len(durations) >= MODEL_SLOW_MIN_CALLS:
        p95 = _percentile(durations, 95)
        if p95 is not None and p95 > MODEL_SLOW_P95_MS:
            active.append("model_slow")

    tool_groups = {}
    for event in window:
        if event["kind"] != "tool" or event["operation"] == "observer":
            continue
        tool_groups.setdefault(_label(event["operation"]), []).append(event)
    for operation in sorted(tool_groups):
        if _trailing_errors(_ordered(tool_groups[operation])) >= TOOL_CONSECUTIVE_ERRORS:
            active.append(f"tool_consecutive:{operation}")

    return active


if __name__ == "__main__":
    import json

    print(json.dumps({"report": report(60), "alerts": alerts()}, ensure_ascii=False, indent=2))
