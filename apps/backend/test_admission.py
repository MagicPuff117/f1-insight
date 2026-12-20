import os
import threading
import unittest
from contextlib import contextmanager
from time import monotonic, sleep
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from . import admission

ENV_KEYS = ("AI_CONCURRENCY", "AI_QUEUE_SIZE", "AI_QUEUE_TIMEOUT", "AI_MAX_RETRIES")


@contextmanager
def configured(**values):
    """Временное окружение без унаследованных AI_*-настроек."""
    with patch.dict(os.environ, {}):
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        for key, value in values.items():
            os.environ[key] = str(value)
        yield


def wait_until(predicate, timeout=2.0, interval=0.005):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if predicate():
            return True
        sleep(interval)
    return predicate()


def worker(gate, body, *args):
    """Поток, который занимает слот, выполняет body и копит исключения."""
    errors = []

    def run():
        try:
            with gate.slot():
                body(*args)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.errors = errors
    thread.start()
    return thread


def join_all(test, threads, timeout=5):
    for thread in threads:
        thread.join(timeout)
        test.assertFalse(thread.is_alive(), "поток не завершился")


class Holder:
    """Поток, удерживающий слот до явного освобождения."""

    def __init__(self, gate):
        self.gate = gate
        self.entered = threading.Event()
        self.release = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        try:
            with self.gate.slot():
                self.entered.set()
                if not self.release.wait(5):
                    self.error = AssertionError("слот не освобождён вовремя")
        except BaseException as exc:
            self.error = exc

    def start(self):
        self.thread.start()
        if not self.entered.wait(2):
            self.release.set()
            raise AssertionError("поток не занял слот")
        return self

    def stop(self):
        self.release.set()
        self.thread.join(3)
        if self.thread.is_alive():
            raise AssertionError("поток удержания слота не завершился")
        if self.error is not None:
            error, self.error = self.error, None
            raise error


class QueueLimits(unittest.TestCase):
    def test_defaults_one_active_eight_waiting_then_overflow(self):
        gate = admission.Admission()
        with configured():
            self.assertEqual((admission._concurrency(), admission._queue_size(),
                              admission._queue_timeout(), admission._max_retries()), (1, 8, 10.0, 1))
            holder = Holder(gate)
            self.addCleanup(holder.stop)
            holder.start()
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 0, "rejected": 0, "timeouts": 0})
            order = []
            waiters = []
            for i in range(8):
                waiters.append(worker(gate, order.append, i))
                expected = i + 1
                self.assertTrue(wait_until(lambda expected=expected:
                                           gate.snapshot()["waiting"] == expected))
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 8, "rejected": 0, "timeouts": 0})
            with self.assertRaises(HTTPException) as caught:
                with gate.slot():
                    self.fail("слот не должен быть выдан при переполненной очереди")
            self.assertEqual(caught.exception.status_code, 503)
            self.assertEqual(caught.exception.headers["Retry-After"], "1")
            self.assertTrue(caught.exception.detail)
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 8, "rejected": 1, "timeouts": 0})
            with self.assertRaises(HTTPException):
                with gate.slot():
                    pass
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 8, "rejected": 2, "timeouts": 0})
            holder.stop()
            join_all(self, waiters)
            for thread in waiters:
                self.assertEqual(thread.errors, [])
            self.assertEqual(order, list(range(8)))
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 2, "timeouts": 0})

    def test_fifo_order_with_two_slots(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=2, AI_QUEUE_SIZE=5, AI_QUEUE_TIMEOUT=5):
            holders = [Holder(gate), Holder(gate)]
            for holder in holders:
                self.addCleanup(holder.stop)
                holder.start()
            order = []
            waiters = []
            for i in range(5):
                waiters.append(worker(gate, order.append, i))
                expected = i + 1
                self.assertTrue(wait_until(lambda expected=expected:
                                           gate.snapshot()["waiting"] == expected))
            self.assertEqual(gate.snapshot()["active"], 2)
            holders[0].stop()
            # Освободившийся слот последовательно проходят ожидающие, поэтому
            # проверяем, что первым стартовал именно глава очереди.
            self.assertTrue(wait_until(lambda: bool(order) and order[0] == 0))
            holders[1].stop()
            join_all(self, waiters)
            for thread in waiters:
                self.assertEqual(thread.errors, [])
            self.assertEqual(order, [0, 1, 2, 3, 4])
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 0})

    def test_zero_queue_rejects_second_request(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=0, AI_QUEUE_TIMEOUT=5):
            with gate.slot():
                with self.assertRaises(HTTPException) as caught:
                    with gate.slot():
                        self.fail("при AI_QUEUE_SIZE=0 ожидание недопустимо")
                self.assertEqual(caught.exception.status_code, 503)
                self.assertEqual(caught.exception.headers["Retry-After"], "1")
                self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 0, "rejected": 1, "timeouts": 0})
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 1, "timeouts": 0})

    def test_queue_full_of_one_rejects_newcomer(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=1, AI_QUEUE_TIMEOUT=5):
            holder = Holder(gate)
            self.addCleanup(holder.stop)
            holder.start()
            done = []
            waiter = worker(gate, done.append, "ожидающий")
            self.assertTrue(wait_until(lambda: gate.snapshot()["waiting"] == 1))
            with self.assertRaises(HTTPException) as caught:
                with gate.slot():
                    self.fail("очередь из одного места уже занята")
            self.assertEqual(caught.exception.status_code, 503)
            self.assertEqual(caught.exception.headers["Retry-After"], "1")
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 1, "rejected": 1, "timeouts": 0})
            holder.stop()
            join_all(self, [waiter])
            self.assertEqual(waiter.errors, [])
            self.assertEqual(done, ["ожидающий"])
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 1, "timeouts": 0})


class TimeoutAndErrors(unittest.TestCase):
    def test_timeout_returns_503_and_frees_queue_position(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=1, AI_QUEUE_TIMEOUT=0.15):
            holder = Holder(gate)
            self.addCleanup(holder.stop)
            holder.start()
            started = monotonic()
            with self.assertRaises(HTTPException) as caught:
                with gate.slot():
                    self.fail("слот не должен быть выдан до освобождения")
            elapsed = monotonic() - started
            self.assertGreaterEqual(elapsed, 0.10)
            self.assertLess(elapsed, 2.0)
            self.assertEqual(caught.exception.status_code, 503)
            self.assertEqual(caught.exception.headers["Retry-After"], "1")
            self.assertTrue(caught.exception.detail)
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 0, "rejected": 0, "timeouts": 1})
            done = []
            waiter = worker(gate, done.append, "после таймаута")
            self.assertTrue(wait_until(lambda: gate.snapshot()["waiting"] == 1))
            holder.stop()
            join_all(self, [waiter])
            self.assertEqual(waiter.errors, [])
            self.assertEqual(done, ["после таймаута"])
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 1})

    def test_zero_timeout_fails_immediately_but_counts_as_timeout(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=4, AI_QUEUE_TIMEOUT=0):
            with gate.slot():
                started = monotonic()
                with self.assertRaises(HTTPException) as caught:
                    with gate.slot():
                        self.fail("нулевой таймаут не может ждать")
                self.assertLess(monotonic() - started, 1.0)
                self.assertEqual(caught.exception.status_code, 503)
                self.assertEqual(caught.exception.headers["Retry-After"], "1")
                self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 0, "rejected": 0, "timeouts": 1})
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 1})

    def test_exceptions_release_slot_and_wake_next(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=2, AI_QUEUE_TIMEOUT=2):
            for error in (RuntimeError("сбой"), ValueError("сбой"), HTTPException(502, "upstream"),
                          KeyboardInterrupt()):
                with self.subTest(error=type(error).__name__):
                    with self.assertRaises(type(error)):
                        with gate.slot():
                            raise error
                    self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0,
                                                       "rejected": 0, "timeouts": 0})
            entered = threading.Event()
            release = threading.Event()
            errors = []

            def failing():
                try:
                    with gate.slot():
                        entered.set()
                        release.wait(2)
                        raise RuntimeError("сбой модели")
                except RuntimeError as exc:
                    errors.append(exc)

            failing_thread = threading.Thread(target=failing, daemon=True)
            failing_thread.start()
            self.assertTrue(entered.wait(2))
            done = []
            waiter = worker(gate, done.append, "после ошибки")
            self.assertTrue(wait_until(lambda: gate.snapshot()["waiting"] == 1))
            release.set()
            join_all(self, [failing_thread, waiter])
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], RuntimeError)
            self.assertEqual(waiter.errors, [])
            self.assertEqual(done, ["после ошибки"])
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 0})

    def test_waiters_timeout_under_contention(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=8, AI_QUEUE_TIMEOUT=0.3):
            holder = Holder(gate)
            self.addCleanup(holder.stop)
            holder.start()
            waiters = [worker(gate, lambda: None) for _ in range(8)]
            self.assertTrue(wait_until(lambda: gate.snapshot()["waiting"] == 8))
            join_all(self, waiters, timeout=3)
            for thread in waiters:
                self.assertEqual(len(thread.errors), 1)
                exc = thread.errors[0]
                self.assertIsInstance(exc, HTTPException)
                self.assertEqual(exc.status_code, 503)
                self.assertEqual(exc.headers["Retry-After"], "1")
            self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 0, "rejected": 0, "timeouts": 8})
            holder.stop()
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 8})


class ThreadLoad(unittest.TestCase):
    def test_all_admitted_under_load_without_leaks(self):
        gate = admission.Admission()
        total = 24
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=total, AI_QUEUE_TIMEOUT=10):
            lock = threading.Lock()
            inside = 0
            max_inside = 0
            completed = 0

            def body():
                nonlocal inside, max_inside, completed
                with lock:
                    inside += 1
                    max_inside = max(max_inside, inside)
                sleep(0.005)
                with lock:
                    inside -= 1
                    completed += 1

            violations = []
            samples = 0
            stop = threading.Event()

            def observe():
                nonlocal samples
                while not stop.is_set():
                    snap = gate.snapshot()
                    if not (0 <= snap["active"] <= 1 and 0 <= snap["waiting"] <= total
                            and snap["rejected"] >= 0 and snap["timeouts"] >= 0):
                        violations.append(snap)
                    samples += 1

            observer = threading.Thread(target=observe, daemon=True)
            observer.start()
            threads = []
            try:
                threads = [worker(gate, body) for _ in range(total)]
                join_all(self, threads, timeout=10)
            finally:
                stop.set()
                observer.join(2)
            for thread in threads:
                self.assertEqual(thread.errors, [])
            self.assertEqual(max_inside, 1)
            self.assertEqual(completed, total)
            self.assertEqual(violations, [])
            self.assertGreater(samples, 0)
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 0})
            holder = Holder(gate)
            self.addCleanup(holder.stop)
            holder.start()
            self.assertEqual(gate.snapshot()["active"], 1)

    def test_mixed_failures_restore_all_slots(self):
        gate = admission.Admission()
        total = 60
        with configured(AI_CONCURRENCY=3, AI_QUEUE_SIZE=total, AI_QUEUE_TIMEOUT=10):
            lock = threading.Lock()
            inside = 0
            max_inside = 0
            finished = 0

            def body(i):
                nonlocal inside, max_inside, finished
                with lock:
                    inside += 1
                    max_inside = max(max_inside, inside)
                sleep(0.004)
                try:
                    if i % 4 == 0:
                        raise RuntimeError(f"сбой {i}")
                finally:
                    with lock:
                        inside -= 1
                        finished += 1

            threads = [worker(gate, body, i) for i in range(total)]
            join_all(self, threads, timeout=10)
            for i, thread in enumerate(threads):
                if i % 4 == 0:
                    self.assertEqual(len(thread.errors), 1)
                    self.assertIsInstance(thread.errors[0], RuntimeError)
                else:
                    self.assertEqual(thread.errors, [])
            self.assertEqual(finished, total)
            self.assertLessEqual(max_inside, 3)
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 0})
            holders = [Holder(gate) for _ in range(3)]
            for holder in holders:
                self.addCleanup(holder.stop)
                holder.start()
            self.assertEqual(gate.snapshot()["active"], 3)
            for holder in holders:
                holder.stop()
            self.assertEqual(gate.snapshot()["active"], 0)

    def test_pressure_accounting_of_rejections_and_timeouts(self):
        gate = admission.Admission()
        with configured(AI_CONCURRENCY=2, AI_QUEUE_SIZE=2, AI_QUEUE_TIMEOUT=0.03):
            total = 48
            outcomes = {"done": 0, "busy": 0, "error": 0}
            lock = threading.Lock()

            def task(i):
                try:
                    with gate.slot():
                        sleep(0.01)
                        if i % 6 == 0:
                            raise ValueError("сбой")
                    outcome = "done"
                except HTTPException as exc:
                    outcome = ("busy" if exc.status_code == 503
                               and exc.headers.get("Retry-After") else "error")
                except ValueError:
                    outcome = "done"
                with lock:
                    outcomes[outcome] += 1

            threads = [threading.Thread(target=task, args=(i,), daemon=True) for i in range(total)]
            for thread in threads:
                thread.start()
            join_all(self, threads, timeout=10)
            snap = gate.snapshot()
            self.assertEqual(snap["active"], 0)
            self.assertEqual(snap["waiting"], 0)
            self.assertEqual(outcomes["error"], 0)
            self.assertEqual(outcomes["done"] + outcomes["busy"], total)
            self.assertEqual(snap["rejected"] + snap["timeouts"], outcomes["busy"])
            self.assertEqual(gate.snapshot()["active"], 0)
            holders = [Holder(gate) for _ in range(2)]
            for holder in holders:
                self.addCleanup(holder.stop)
                holder.start()
            self.assertEqual(gate.snapshot()["active"], 2)
            for holder in holders:
                holder.stop()


class ModuleAPI(unittest.TestCase):
    def test_snapshot_is_a_copy_with_exact_keys(self):
        gate = admission.Admission()
        snap = gate.snapshot()
        self.assertEqual(snap, {"active": 0, "waiting": 0, "rejected": 0, "timeouts": 0})
        snap["active"] = 999
        self.assertEqual(gate.snapshot()["active"], 0)

    def test_singleton_slot_and_snapshot(self):
        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=1, AI_QUEUE_TIMEOUT=0.1):
            before = admission.snapshot()
            self.assertEqual(set(before), {"active", "waiting", "rejected", "timeouts"})
            with admission.slot():
                self.assertEqual(admission.snapshot()["active"], before["active"] + 1)
                started = monotonic()
                with self.assertRaises(HTTPException) as caught:
                    with admission.slot():
                        self.fail("единственный слот уже занят")
                self.assertGreaterEqual(monotonic() - started, 0.05)
                self.assertEqual(caught.exception.status_code, 503)
                self.assertEqual(caught.exception.headers["Retry-After"], "1")
            after = admission.snapshot()
            self.assertEqual(after["active"], before["active"])
            self.assertEqual(after["waiting"], 0)
            self.assertEqual(after["timeouts"], before["timeouts"] + 1)
            self.assertEqual(after["rejected"], before["rejected"])


class FastAPIIntegration(unittest.TestCase):
    def test_sync_endpoint_returns_503_with_retry_after(self):
        gate = admission.Admission()
        app = FastAPI()
        entered = threading.Event()
        release = threading.Event()

        @app.post("/work")
        def work():
            with gate.slot():
                entered.set()
                release.wait(3)
                return {"ok": True}

        with configured(AI_CONCURRENCY=1, AI_QUEUE_SIZE=0, AI_QUEUE_TIMEOUT=0.5):
            result = {}

            def first():
                with TestClient(app) as client:
                    result["first"] = client.post("/work")

            thread = threading.Thread(target=first, daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(2))
                with TestClient(app) as client:
                    busy = client.post("/work")
                self.assertEqual(busy.status_code, 503)
                self.assertEqual(busy.headers["retry-after"], "1")
                self.assertTrue(busy.json()["detail"])
                self.assertEqual(gate.snapshot(), {"active": 1, "waiting": 0, "rejected": 1, "timeouts": 0})
            finally:
                release.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result["first"].status_code, 200)
            self.assertEqual(result["first"].json(), {"ok": True})
            self.assertEqual(gate.snapshot(), {"active": 0, "waiting": 0, "rejected": 1, "timeouts": 0})


class RetryDelay(unittest.TestCase):
    def test_default_single_retry_only_for_transient_errors(self):
        with configured():
            for error in ("http_502", "http_503", "http_504", "network"):
                with self.subTest(error=error):
                    delay = admission.retry_delay(error, 1)
                    self.assertIsInstance(delay, float)
                    self.assertGreater(delay, 0.0)
                    self.assertLessEqual(delay, 2.0)
                    self.assertIsNone(admission.retry_delay(error, 2))
            for error in ("http_500", "http_429", "http_400", "http_401", "timeout",
                          "invalid_response", "connection", "", None, 502, b"network"):
                with self.subTest(error=error):
                    self.assertIsNone(admission.retry_delay(error, 1))
            for attempt in (0, -1, 3, True, False, 1.0, "1", None):
                with self.subTest(attempt=attempt):
                    self.assertIsNone(admission.retry_delay("http_502", attempt))
            self.assertIsInstance(admission.retry_delay(" http_504 ", 1), float)

    def test_max_retries_environment(self):
        with configured(AI_MAX_RETRIES=0):
            for attempt in (1, 2):
                self.assertIsNone(admission.retry_delay("http_503", attempt))
        with configured(AI_MAX_RETRIES=2):
            first = admission.retry_delay("http_503", 1)
            second = admission.retry_delay("network", 2)
            self.assertIsInstance(first, float)
            self.assertIsInstance(second, float)
            self.assertGreater(first, 0.0)
            self.assertLessEqual(second, 2.0)
            self.assertGreaterEqual(second, first)
            self.assertIsNone(admission.retry_delay("http_503", 3))
        with configured(AI_MAX_RETRIES=7):
            self.assertIsNotNone(admission.retry_delay("http_502", 2))
            self.assertIsNone(admission.retry_delay("http_502", 3))
        with configured(AI_MAX_RETRIES=-3):
            self.assertIsNone(admission.retry_delay("http_502", 1))
        with configured(AI_MAX_RETRIES="много"):
            self.assertIsNotNone(admission.retry_delay("http_502", 1))
            self.assertIsNone(admission.retry_delay("http_502", 2))


class EnvironmentConfig(unittest.TestCase):
    def test_defaults_parsing_and_clamping(self):
        with configured():
            self.assertEqual((admission._concurrency(), admission._queue_size(),
                              admission._queue_timeout(), admission._max_retries()), (1, 8, 10.0, 1))
        with configured(AI_CONCURRENCY="3", AI_QUEUE_SIZE="0", AI_QUEUE_TIMEOUT="0.25", AI_MAX_RETRIES="2"):
            self.assertEqual((admission._concurrency(), admission._queue_size(),
                              admission._queue_timeout(), admission._max_retries()), (3, 0, 0.25, 2))
        with configured(AI_CONCURRENCY="abc", AI_QUEUE_SIZE="-5", AI_QUEUE_TIMEOUT="nan", AI_MAX_RETRIES="abc"):
            self.assertEqual((admission._concurrency(), admission._queue_size(),
                              admission._queue_timeout(), admission._max_retries()), (1, 0, 10.0, 1))
        with configured(AI_CONCURRENCY="0", AI_QUEUE_SIZE=" 4 ", AI_QUEUE_TIMEOUT="inf", AI_MAX_RETRIES="9"):
            self.assertEqual((admission._concurrency(), admission._queue_size(),
                              admission._queue_timeout(), admission._max_retries()), (1, 4, 10.0, 2))
        with configured(AI_QUEUE_TIMEOUT="-2", AI_MAX_RETRIES="-1"):
            self.assertEqual((admission._queue_timeout(), admission._max_retries()), (0.0, 0))


if __name__ == "__main__":
    unittest.main()
