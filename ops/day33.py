"""Контрольный сбой дня 33. Только временная SQLite и локальная доставка."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.backend import metrics, notifications, observer


class Console:
    def __init__(self):
        self.sent = 0

    def send(self, message):
        self.sent += 1
        print("\n[Имитация доставки]", message)


def demo():
    print("ТЕСТ · синтетические события, без Telegram и GigaChat")
    with TemporaryDirectory() as state, patch.dict(os.environ, F1_STATE_DIR=state,
            OBSERVER_REPORT_HOUR="9", OBSERVER_TIMEZONE="Europe/Moscow"), patch.object(
            observer, "server", return_value={"api":True, "cpu":10, "disk":20, "ram":30}):
        relay = Console()
        monitor = notifications.Monitor(relay)
        now = notifications.local_time().replace(hour=10)
        metrics.record("demo", "assistant", "mock", monotonic(), usage={"prompt_tokens":42,"completion_tokens":8})
        monitor.check(now)
        for i in range(3):
            metrics.record(f"demo-{i}", "compare_laps", None, monotonic(), kind="tool", error="unavailable")
        monitor.check(now)
        monitor.check(now)
        if relay.sent != 1:
            raise SystemExit("Ошибка подавления дублей")
        print("\nЧто произошло за последние 15 минут?")
        print(observer.answer("Что произошло за последние 15 минут?"))
        metrics.record("recovered", "compare_laps", None, monotonic(), kind="tool")
        monitor.check(now)
        if relay.sent != 2 or observer.active()["alerts"]:
            raise SystemExit("Ошибка восстановления")
        print("\nOK · одно оповещение, один отбой")


if __name__ == "__main__":
    demo()
