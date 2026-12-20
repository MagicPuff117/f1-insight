import json
import os
import unittest
from datetime import datetime
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from . import metrics, notifications, observer


class Observer(unittest.TestCase):
    def setUp(self):
        state = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, F1_STATE_DIR=state, OBSERVER_REPORT_HOUR="9",
                                     OBSERVER_RELAY_URL="", OBSERVER_TIMEZONE="Europe/Moscow"))
        self.network = self.enterContext(patch("httpx.post", side_effect=AssertionError("network")))
        self.relay = Mock()
        self.monitor = notifications.Monitor(self.relay)
        self.now = datetime(2026, 12, 20, 10)
        self.stats = self.enterContext(patch.object(observer, "server",
            return_value=dict(cpu=10, ram=20, disk=30, api=True)))
        metrics.record("synthetic", "assistant", "mock", monotonic(), usage={"prompt_tokens": 15, "completion_tokens": 5})

    def test_api(self):
        self.enterContext(patch.object(notifications, "run"))
        with TestClient(observer.app) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/report?minutes=0").status_code, 422)
            self.assertEqual(client.get("/report?minutes=15").json()["model"]["calls"], 1)
            self.assertIn("f1_metrics_available 1", client.get("/metrics").text)
            self.assertEqual(client.get("/alerts").json(), {"alerts":[]})
            self.assertEqual(client.post("/report").status_code, 405)

    def test_local_history(self):
        self.stats.return_value["disk"] = 91
        monitor = notifications.Monitor(notifications.LocalJournal())
        monitor.check(self.now)
        monitor.check(self.now)
        self.stats.return_value["disk"] = 81
        monitor.check(self.now)
        self.assertEqual(len(observer.recent_notifications()), 2)
        self.assertIn("disk_high", observer.recent_notifications()[1]["message"])
        self.network.assert_not_called()

    def test_incident_and_recovery(self):
        for _ in range(3):
            metrics.record("synthetic", "compare_laps", None, monotonic(), kind="tool", error="unavailable")
        self.monitor.check(self.now)
        notifications.Monitor(self.relay).check(self.now)
        self.relay.send.assert_called_once()
        self.assertIn("tool_consecutive:compare_laps", self.relay.send.call_args.args[0])
        report = observer.answer("Что произошло за последние 15 минут?")
        self.assertIn("compare_laps", report)
        self.assertIn("3/3", report)
        metrics.record("synthetic", "compare_laps", None, monotonic(), kind="tool")
        self.monitor.check(self.now)
        self.assertEqual(self.relay.send.call_count, 2)
        self.assertIn("Больше не срабатывают", self.relay.send.call_args.args[0])

    def test_failed_delivery_and_restart(self):
        now = self.now.replace(hour=9)
        self.relay.send.side_effect = [OSError(), None]
        with self.assertRaises(OSError):
            self.monitor.check(now)
        self.monitor.check(now)
        notifications.Monitor(self.relay).check(now)
        self.assertEqual(self.relay.send.call_count, 2)
        self.assertEqual(notifications.local_time().utcoffset().total_seconds(), 10800)

    def test_poll_replay(self):
        self.relay.post.return_value = {"updates":[{"id":10, "text":None}, {"id":11, "text":"/tokens"}]}
        self.monitor.poll()
        notifications.Monitor(self.relay).poll()
        self.relay.send.assert_called_once()
        self.assertEqual(self.relay.post.call_args.kwargs["offset"], 12)

    def test_tool_selection(self):
        message = {"tool_calls":[{"function":{"name":"get_token_usage", "arguments":'{"minutes":15}'}}]}
        with patch.object(observer.main, "reserve_call", return_value="mock"), \
             patch.object(observer.main, "completion", return_value=message) as model:
            result = observer.answer("/ai секретные данные про токены за 15 минут")
            self.assertIn("GigaChat → get_token_usage", result)
            self.assertNotIn("секретные", json.dumps(model.call_args.args, ensure_ascii=False))
            message["tool_calls"][0]["function"]["name"] = "run_shell"
            self.assertIn("Локальный отчёт", observer.answer("/ai токены за 15 минут"))
            model.side_effect = observer.main.HTTPException(502)
            self.assertIn("15 / 5", observer.answer("/ai токены"))

    def test_all_topics(self):
        for cmd in ("tokens", "tools", "health", "incident", "errors", "slow", "report", "compare"):
            with self.subTest(cmd=cmd):
                self.assertIn("Локальный", observer.answer("/" + cmd))
        self.assertEqual(observer.window("за 2 часа"), 120)
        self.assertEqual(observer.window("за 9999 дней"), 10080)
        self.network.assert_not_called()
