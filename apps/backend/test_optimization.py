"""Интеграция очереди, бюджета, кеша и метрик без внешней сети."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import os
import secrets
import sqlite3
from threading import Barrier
from time import sleep
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from . import accounts, admission, analytics, exporter, main, metrics, observer


def response(status=200):
    return httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"),
                          json={"choices": [{"message": {"content": "ok"}}],
                                "usage": {"prompt_tokens": 10, "completion_tokens": 2}})


class Optimization(unittest.TestCase):
    def setUp(self):
        state = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=state, GIGACHAT4_API_KEY="mock",
                                     AI_HOURLY_LIMIT="0", AI_RUN_LIMIT="10", AI_USER_CALLS_HOUR="0",
                                     AI_USER_TOKENS_HOUR="0", AI_MAX_RETRIES="1", AI_CONCURRENCY="1"))
        self.enterContext(patch.object(main, "run_calls", 0))
        self.post = self.enterContext(patch.object(httpx, "post", return_value=response()))
        self.enterContext(patch.object(main, "sleep"))
        self.addCleanup(accounts.owner.reset, accounts.owner.set("first"))
        main.cached_generation.cache_clear()
        self.addCleanup(main.cached_generation.cache_clear)
        self.facts = dict(lang="ru", translate=True, stories=[dict(title="Test", excerpt="Rain")])

    def test_retry_trace(self):
        self.post.side_effect = [response(503), response()]
        self.assertEqual(main.generate(self.facts), "ok")
        self.assertEqual(main.generate(self.facts), "ok")
        with closing(sqlite3.connect(metrics.database())) as db:
            rows = db.execute("SELECT trace_id,attempt,error FROM events ORDER BY id").fetchall()
        self.assertEqual(rows[0][0], rows[1][0])
        self.assertEqual([r[1:] for r in rows], [(1, "http_503"), (2, None), (0, None)])
        self.assertEqual(analytics.report(15)["model"]["retries"], 1)
        self.assertEqual(main.run_calls, 2)

    def test_calendar_translation(self):
        for year in (2025, 2026):
            for name in main.standings(year)["rounds"]:
                self.assertNotIn("Grand Prix", main.prompts.localize_races(name))

    def test_six_accounts_share_public_result(self):
        clients = []
        for i in range(6):
            client = TestClient(main.app, base_url="https://testserver", headers={"X-F1-Client": "1"})
            password = secrets.token_urlsafe(18)
            created = client.post("/api/auth/register", json=dict(
                login=f"Driver_{i}", password=password, confirmation=password))
            self.assertEqual(created.status_code, 200)
            clients.append(client)
        barrier = Barrier(len(clients))

        def ask(client):
            barrier.wait(5)
            return client.post("/api/compare", json=dict(season=2026, left="antonelli", right="max_verstappen"))

        def slow(*args, **kwargs):
            sleep(.25)
            return response()

        self.post.side_effect = slow
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(ask, clients))
        self.assertEqual([r.status_code for r in results], [200]*6)
        self.assertEqual({r.json()["analysis"] for r in results}, {"ok"})
        self.assertEqual(self.post.call_count, 1)
        report = analytics.report(15)
        self.assertEqual(report["joined"]["calls"] + report["cache"]["calls"], 5)
        with closing(sqlite3.connect(metrics.database())) as db:
            self.assertEqual(db.execute("SELECT COUNT(DISTINCT user_id) FROM trace_owners").fetchone()[0], 6)

    def test_retry_respects_budget(self):
        os.environ["AI_USER_CALLS_HOUR"] = "1"
        self.post.return_value = response(502)
        with self.assertRaises(main.HTTPException) as exc:
            main.generate(self.facts)
        self.assertEqual(exc.exception.status_code, 429)
        self.assertEqual(self.post.call_count, 1)

    def test_personal_budget_and_cache(self):
        os.environ["AI_USER_TOKENS_HOUR"] = "12"
        main.generate(self.facts)
        self.assertEqual(main.generate(self.facts), "ok")
        other = self.facts | {"lang": "en"}
        with self.assertRaises(main.HTTPException) as exc:
            main.generate(other)
        self.assertEqual(exc.exception.status_code, 429)
        accounts.owner.set("second")
        self.assertEqual(main.generate(other), "ok")
        self.assertEqual(self.post.call_count, 2)

    def test_full_queue_does_not_spend_quota(self):
        with patch.dict(os.environ, AI_QUEUE_SIZE="0"), admission.slot():
            with self.assertRaises(main.HTTPException) as exc:
                main.generate(self.facts)
        self.assertEqual(exc.exception.status_code, 503)
        self.assertEqual(main.run_calls, 0)
        self.assertEqual(main.generate(self.facts), "ok")

    def test_queue_and_joined_export(self):
        client = TestClient(main.app)
        self.assertEqual(client.get("/internal/queue", headers={"X-F1-Remote":"test"}).status_code, 404)
        with admission.slot():
            snapshot = client.get("/internal/queue")
        self.assertEqual(snapshot.json()["active"], 1)
        metrics.record("t", "news", main.MODEL, main.monotonic(), kind="joined", attempt=0)
        self.assertEqual(analytics.report(15)["joined"]["calls"], 1)
        self.assertIn('f1_events_total{kind="joined",operation="news"} 1', exporter.render())
        with patch.object(httpx, "get", return_value=snapshot):
            self.assertIn(b"f1_queue_active 1\n", observer.scrape().body)
        with patch.object(httpx, "get", side_effect=httpx.ConnectError("offline")):
            self.assertNotIn(b"f1_queue_active", observer.scrape().body)
