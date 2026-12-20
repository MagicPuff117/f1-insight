"""Tests for apps.backend.analytics on temporary SQLite databases.

No network calls, no real metrics database, no third-party test runner needed:
``python -m unittest apps.backend.test_analytics``.
"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.backend import analytics  # noqa: E402

NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)

SCHEMA = """CREATE TABLE events (
    id INTEGER PRIMARY KEY, finished_utc TEXT, trace_id TEXT, kind TEXT,
    operation TEXT, model TEXT, attempt INTEGER, duration_ms REAL,
    error TEXT, input_tokens INTEGER, output_tokens INTEGER)"""


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat()


def make_db(path, rows=(), with_schema=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        if with_schema:
            db.execute(SCHEMA)
            db.executemany(
                """INSERT INTO events
                   (finished_utc, trace_id, kind, operation, model, attempt,
                    duration_ms, error, input_tokens, output_tokens)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
        db.commit()


def row(ts, trace_id="trace", kind="model", operation="generate",
        model="GigaChat", attempt=1, duration_ms=1000.0, error=None,
        input_tokens=10, output_tokens=5):
    return (
        iso(ts) if isinstance(ts, datetime) else ts,
        trace_id,
        kind,
        operation,
        model,
        attempt,
        duration_ms,
        error,
        input_tokens,
        output_tokens,
    )


class AnalyticsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "metrics.sqlite"
        self.patch_db(self.path)
        patcher = patch.object(analytics, "_utcnow", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch_db(self, path):
        patcher = patch.object(analytics, "database", return_value=path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_empty_database_is_available_and_quiet(self):
        make_db(self.path)
        data = analytics.report(60)
        self.assertTrue(data["available"])
        self.assertEqual(data["start_utc"], "2026-12-20T11:00:00Z")
        self.assertEqual(data["end_utc"], "2026-12-20T12:00:00Z")
        for group in ("model", "tool", "cache", "observer"):
            self.assertEqual(
                data[group],
                {
                    "calls": 0,
                    "errors": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "missing_usage": 0,
                    "retries": 0,
                    "avg_ms": None,
                    "p50_ms": None,
                    "p95_ms": None,
                },
            )
        self.assertEqual(data["operations"], [])
        self.assertEqual(data["slowest"], [])
        self.assertEqual(data["largest"], [])
        self.assertEqual(analytics.alerts(), [])
        json.dumps(data, allow_nan=False)

    def test_missing_database_is_unavailable_and_not_created(self):
        data = analytics.report(60)
        self.assertFalse(data["available"])
        self.assertEqual(data["start_utc"], "2026-12-20T11:00:00Z")
        self.assertEqual(data["end_utc"], "2026-12-20T12:00:00Z")
        for group in ("model", "tool", "cache", "observer"):
            self.assertEqual(data[group]["calls"], 0)
            self.assertIsNone(data[group]["p95_ms"])
        self.assertEqual(analytics.alerts(), ["metrics_unavailable"])
        self.assertFalse(self.path.exists())
        json.dumps(data, allow_nan=False)

    def test_corrupt_or_schemaless_database_is_unavailable(self):
        self.path.write_bytes(b"not a sqlite database")
        self.assertFalse(analytics.report(60)["available"])
        self.assertEqual(analytics.alerts(), ["metrics_unavailable"])

        self.path.unlink()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE other (x INTEGER)")
            db.commit()
        self.assertFalse(analytics.report(60)["available"])
        self.assertEqual(analytics.alerts(), ["metrics_unavailable"])

    def test_database_is_opened_read_only_and_not_modified(self):
        make_db(self.path, [row(NOW - timedelta(minutes=5))])
        before = self.path.read_bytes()
        real_connect = sqlite3.connect
        with patch.object(analytics.sqlite3, "connect", wraps=real_connect) as connect:
            analytics.report(60)
            analytics.alerts()
        self.assertGreaterEqual(connect.call_count, 2)
        for call in connect.call_args_list:
            uri = call.args[0]
            self.assertIn("mode=ro", uri)
            self.assertTrue(call.kwargs["uri"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_offset_and_utc_window_boundaries(self):
        make_db(
            self.path,
            [
                row(NOW - timedelta(minutes=121), trace_id="too-old"),
                row(NOW - timedelta(minutes=90), trace_id="previous"),
                row(NOW - timedelta(minutes=60), trace_id="start-edge"),
                row(NOW - timedelta(minutes=30), trace_id="inside"),
                row(NOW, trace_id="end-edge"),
                row(NOW + timedelta(seconds=1), trace_id="future"),
            ],
        )
        current = analytics.report(60)
        self.assertEqual(current["model"]["calls"], 3)
        self.assertEqual(current["model"]["input_tokens"], 30)
        previous = analytics.report(60, 60)
        self.assertEqual(previous["end_utc"], "2026-12-20T11:00:00Z")
        self.assertEqual(previous["start_utc"], "2026-12-20T10:00:00Z")
        self.assertEqual(previous["model"]["calls"], 2)
        self.assertEqual(previous["model"]["input_tokens"], 20)
        self.assertEqual(analytics.report(29, 0)["model"]["calls"], 1)

    def test_z_and_offset_timestamps_and_invalid_rows(self):
        make_db(
            self.path,
            [
                row("2026-12-20T11:30:00Z", trace_id="z"),
                row("2026-12-20T14:45:00+03:00", trace_id="offset"),
                row("not-a-timestamp", trace_id="broken", duration_ms=999999,
                    input_tokens=999),
                row(NOW - timedelta(minutes=2), trace_id="negative-duration",
                    duration_ms=-5, input_tokens=None, output_tokens=None),
            ],
        )
        data = analytics.report(60)
        self.assertEqual(data["model"]["calls"], 3)
        self.assertEqual(data["model"]["input_tokens"], 20)
        self.assertEqual(data["model"]["missing_usage"], 1)
        trace_ids = {e["trace_id"] for e in data["slowest"]}
        self.assertEqual(trace_ids, {"z", "offset"})
        self.assertNotIn("broken", trace_ids)
        self.assertNotIn("negative-duration", trace_ids)

    def test_group_stats_observer_separation_and_operations(self):
        events = [
            row(NOW - timedelta(minutes=10), trace_id="m1", duration_ms=100,
                input_tokens=10, output_tokens=5),
            row(NOW - timedelta(minutes=9), trace_id="m2", duration_ms=200,
                attempt=2, error="timeout", input_tokens=None, output_tokens=None),
            row(NOW - timedelta(minutes=8), trace_id="m3", duration_ms=300,
                input_tokens=20, output_tokens=10),
            row(NOW - timedelta(minutes=7), trace_id="o1", kind="model",
                operation="observer", duration_ms=99999, error="timeout",
                input_tokens=1000, output_tokens=500, attempt=2),
            row(NOW - timedelta(minutes=6), trace_id="c1", kind="cache",
                operation="generate", duration_ms=5, attempt=0,
                input_tokens=None, output_tokens=None),
            row(NOW - timedelta(minutes=5), trace_id="t1", kind="tool",
                operation="filter_results", model=None, duration_ms=15,
                input_tokens=None, output_tokens=None),
            row(NOW - timedelta(minutes=4), trace_id="t2", kind="tool",
                operation="filter_results", model=None, duration_ms=25,
                error="unavailable", input_tokens=None, output_tokens=None),
        ]
        make_db(self.path, events)
        data = analytics.report(60)
        self.assertEqual(
            data["model"],
            {
                "calls": 3,
                "errors": 1,
                "input_tokens": 30,
                "output_tokens": 15,
                "missing_usage": 1,
                "retries": 1,
                "avg_ms": 200.0,
                "p50_ms": 200.0,
                "p95_ms": 300.0,
            },
        )
        self.assertEqual(data["observer"]["calls"], 1)
        self.assertEqual(data["observer"]["errors"], 1)
        self.assertEqual(data["observer"]["input_tokens"], 1000)
        self.assertEqual(data["observer"]["output_tokens"], 500)
        self.assertEqual(data["observer"]["retries"], 1)
        self.assertEqual(data["observer"]["avg_ms"], 99999.0)
        self.assertEqual(data["tool"]["calls"], 2)
        self.assertEqual(data["tool"]["errors"], 1)
        self.assertEqual(data["tool"]["missing_usage"], 0)
        self.assertEqual(data["tool"]["avg_ms"], 20.0)
        self.assertEqual(data["tool"]["p50_ms"], 15.0)
        self.assertEqual(data["tool"]["p95_ms"], 25.0)
        self.assertEqual(data["cache"]["calls"], 1)
        self.assertEqual(data["cache"]["retries"], 0)
        self.assertEqual(data["cache"]["missing_usage"], 0)

        operations = {
            (entry["operation"], entry["kind"]): entry
            for entry in data["operations"]
        }
        self.assertEqual(
            set(operations),
            {
                ("generate", "model"),
                ("observer", "model"),
                ("generate", "cache"),
                ("filter_results", "tool"),
            },
        )
        self.assertEqual(operations[("generate", "model")]["calls"], 3)
        self.assertEqual(operations[("generate", "cache")]["calls"], 1)
        self.assertEqual(operations[("observer", "model")]["calls"], 1)
        self.assertEqual(operations[("filter_results", "tool")]["calls"], 2)
        json.dumps(data, allow_nan=False)

    def test_slowest_and_largest_top_five_events(self):
        events = []
        for index in range(7):
            events.append(
                row(
                    NOW - timedelta(minutes=20 - index),
                    trace_id=f"model-{index}",
                    duration_ms=100.0 + index * 100,
                    input_tokens=10 * (index + 1),
                    output_tokens=5 * (index + 1),
                    error="invalid_response" if index == 0 else None,
                )
            )
        events.append(
            row(NOW - timedelta(minutes=1), trace_id="tool", kind="tool",
                operation="search_rules", model=None, duration_ms=50,
                input_tokens=None, output_tokens=None)
        )
        make_db(self.path, events)
        data = analytics.report(60)

        self.assertEqual(
            [e["trace_id"] for e in data["slowest"]],
            ["model-6", "model-5", "model-4", "model-3", "model-2"],
        )
        self.assertEqual(
            [e["trace_id"] for e in data["largest"]],
            ["model-6", "model-5", "model-4", "model-3", "model-2"],
        )
        for event in data["slowest"] + data["largest"]:
            self.assertIn("trace_id", event)
            self.assertIn("error", event)
            self.assertIn("total_tokens", event)
            self.assertNotIn("prompt", event)
            self.assertNotIn("question", event)

        all_events = analytics.report(60)["slowest"]
        self.assertTrue(all(e["error"] is None or e["error"] == "invalid_response"
                            for e in all_events))
        largest_event = data["largest"][0]
        self.assertEqual(largest_event["input_tokens"], 70)
        self.assertEqual(largest_event["output_tokens"], 35)
        self.assertEqual(largest_event["total_tokens"], 105)
        json.dumps(data, allow_nan=False)

    def test_error_details_in_top_events(self):
        make_db(
            self.path,
            [row(NOW - timedelta(minutes=1), trace_id="bad", duration_ms=42,
                 error="http_503", input_tokens=None, output_tokens=None)],
        )
        data = analytics.report(60)
        self.assertEqual(data["slowest"][0]["trace_id"], "bad")
        self.assertEqual(data["slowest"][0]["error"], "http_503")
        self.assertEqual(data["largest"], [])

    def test_observer_excluded_from_thresholds(self):
        events = []
        for index in range(12):
            events.append(
                row(NOW - timedelta(seconds=30 - index), trace_id=f"obs-{index}",
                    operation="observer", error="timeout", duration_ms=30000,
                    attempt=2)
            )
        events.append(row(NOW - timedelta(seconds=1), trace_id="ok"))
        make_db(self.path, events)
        self.assertEqual(analytics.alerts(), [])
        data = analytics.report(5)
        self.assertEqual(data["model"]["calls"], 1)
        self.assertEqual(data["model"]["errors"], 0)
        self.assertEqual(data["observer"]["calls"], 12)
        self.assertEqual(data["observer"]["errors"], 12)

    def test_model_error_rate_threshold_and_minimum_calls(self):
        nine_errors = [
            row(NOW - timedelta(seconds=20 - i), trace_id=f"e{i}", error="timeout")
            for i in range(9)
        ]
        make_db(self.path, nine_errors)
        self.assertNotIn("model_error_rate", analytics.alerts())

        # Exactly 10% is not > 10%.
        self.path.unlink()
        one_of_ten = [
            row(NOW - timedelta(seconds=20 - i),
                trace_id=f"x{i}", error="timeout" if i == 0 else None)
            for i in range(10)
        ]
        make_db(self.path, one_of_ten)
        self.assertEqual(analytics.alerts(), [])

        self.path.unlink()
        two_of_ten = [
            row(NOW - timedelta(seconds=20 - i),
                trace_id=f"y{i}", error="timeout" if i < 2 else None)
            for i in range(10)
        ]
        make_db(self.path, two_of_ten)
        self.assertEqual(analytics.alerts(), ["model_error_rate"])

    def test_model_consecutive_and_recovery_with_chronological_order(self):
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=1), trace_id="last-ok"),
                row(NOW - timedelta(seconds=4), trace_id="err-3", error="timeout"),
                row(NOW - timedelta(seconds=3), trace_id="err-2", error="timeout"),
                row(NOW - timedelta(seconds=2), trace_id="err-1", error="timeout"),
            ],
        )
        # Events are ordered by timestamp, not insertion id: latest is success.
        self.assertNotIn("model_consecutive", analytics.alerts())

        self.path.unlink()
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=4), trace_id="ok", error=None),
                row(NOW - timedelta(seconds=3), trace_id="err-1", error="timeout"),
                row(NOW - timedelta(seconds=2), trace_id="err-2", error="network"),
                row(NOW - timedelta(seconds=1), trace_id="err-3", error="invalid_response"),
            ],
        )
        self.assertEqual(analytics.alerts(), ["model_consecutive"])

    def test_model_slow_p95_and_minimum_calls(self):
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=20 - i), trace_id=f"s{i}",
                    duration_ms=16000 if i == 0 else 100)
                for i in range(9)
            ],
        )
        self.assertEqual(analytics.alerts(), [])

        self.path.unlink()
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=20 - i), trace_id=f"s{i}",
                    duration_ms=15000 if i == 0 else 100)
                for i in range(10)
            ],
        )
        self.assertEqual(analytics.alerts(), [])

        self.path.unlink()
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=20 - i), trace_id=f"s{i}",
                    duration_ms=16000 if i == 0 else 100)
                for i in range(10)
            ],
        )
        self.assertEqual(analytics.alerts(), ["model_slow"])
        report = analytics.report(5)
        self.assertEqual(report["model"]["p95_ms"], 16000.0)
        self.assertEqual(report["model"]["p50_ms"], 100.0)

    def test_tool_consecutive_per_operation_and_recovery(self):
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=10), trace_id="a1", kind="tool",
                    operation="search_rules", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=9), trace_id="b1", kind="tool",
                    operation="compare_laps", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=8), trace_id="a2", kind="tool",
                    operation="search_rules", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=7), trace_id="b2", kind="tool",
                    operation="compare_laps", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=6), trace_id="a3", kind="tool",
                    operation="search_rules", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
            ],
        )
        self.assertEqual(analytics.alerts(), ["tool_consecutive:search_rules"])

        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                """INSERT INTO events
                   (finished_utc, trace_id, kind, operation, model, attempt,
                    duration_ms, error, input_tokens, output_tokens)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row(NOW - timedelta(seconds=1), trace_id="a4", kind="tool",
                    operation="search_rules", model=None, error=None,
                    input_tokens=None, output_tokens=None),
            )
            db.commit()
        self.assertEqual(analytics.alerts(), [])

    def test_observer_does_not_break_or_trigger_tool_streak(self):
        make_db(
            self.path,
            [
                row(NOW - timedelta(seconds=5), trace_id="t1", kind="tool",
                    operation="filter_results", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=4), trace_id="o1", kind="tool",
                    operation="observer", model=None, error=None,
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=3), trace_id="t2", kind="tool",
                    operation="filter_results", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
                row(NOW - timedelta(seconds=2), trace_id="t3", kind="tool",
                    operation="filter_results", model=None, error="unavailable",
                    input_tokens=None, output_tokens=None),
            ],
        )
        self.assertEqual(
            analytics.alerts(), ["tool_consecutive:filter_results"]
        )

    def test_alert_order_is_stable(self):
        events = []
        for i in range(10):
            events.append(
                row(NOW - timedelta(seconds=30 - i), trace_id=f"m{i}",
                    duration_ms=16000, error="timeout")
            )
        for op in ("zeta", "alpha"):
            for i in range(3):
                events.append(
                    row(NOW - timedelta(seconds=10 - i), trace_id=f"{op}{i}",
                        kind="tool", operation=op, model=None,
                        duration_ms=10, error="unavailable",
                        input_tokens=None, output_tokens=None)
                )
        # Give each tool the right chronological order: latest three errors.
        make_db(self.path, events)
        self.assertEqual(
            analytics.alerts(),
            [
                "model_error_rate",
                "model_consecutive",
                "model_slow",
                "tool_consecutive:alpha",
                "tool_consecutive:zeta",
            ],
        )

    def test_old_events_outside_five_minutes_do_not_alert(self):
        old = NOW - timedelta(minutes=5, seconds=1)
        events = [
            row(old - timedelta(seconds=20 - i), trace_id=f"old{i}",
                duration_ms=30000, error="timeout")
            for i in range(12)
        ]
        make_db(self.path, events)
        self.assertEqual(analytics.alerts(), [])
        self.assertEqual(analytics.report(5)["model"]["calls"], 0)

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            analytics.report(-1)
        with self.assertRaises(ValueError):
            analytics.report(5, -1)
        with self.assertRaises(TypeError):
            analytics.report(True)
        with self.assertRaises(TypeError):
            analytics.report("5")


if __name__ == "__main__":
    unittest.main()
