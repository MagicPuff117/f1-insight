"""Ограниченная FIFO-очередь к AI для синхронных обработчиков FastAPI.

Слоты и очередь живут в памяти процесса: ожидающий поток блокируется на
Condition, поэтому модуль рассчитан на sync-обработчики (threadpool FastAPI),
а не на async-корутины. Настройки читаются из окружения при каждом входе:

    AI_CONCURRENCY      число одновременных обращений к модели (по умолчанию 1)
    AI_QUEUE_SIZE       длина очереди ожидания (по умолчанию 8)
    AI_QUEUE_TIMEOUT    ожидание слота в секундах (по умолчанию 10)
    AI_MAX_RETRIES      допустимые повторы 0..2 (по умолчанию 1)

При переполнении очереди или таймауте поднимается HTTPException 503 с
заголовком Retry-After. Слот освобождается при любом выходе из with-блока.
"""

from collections import deque
from contextlib import contextmanager
import math
import os
import threading
from time import monotonic

from fastapi import HTTPException

DEFAULT_CONCURRENCY = 1
DEFAULT_QUEUE_SIZE = 8
DEFAULT_QUEUE_TIMEOUT = 10.0
DEFAULT_MAX_RETRIES = 1
MAX_RETRIES_LIMIT = 2
RETRYABLE_ERRORS = frozenset({"http_502", "http_503", "http_504", "network"})
RETRY_BASE_DELAY = 0.5
RETRY_MAX_DELAY = 2.0
RETRY_AFTER = "1"
BUSY_OVERFLOW = "Модель занята: очередь запросов заполнена. Повторите позже."
BUSY_TIMEOUT = "Модель занята: не дождались очереди. Повторите позже."


def _env_int(name, default, low):
    raw = os.getenv(name)
    try:
        value = int(raw.strip())
    except (AttributeError, ValueError):
        return default
    return max(low, value)


def _env_float(name, default, low):
    raw = os.getenv(name)
    try:
        value = float(raw.strip())
    except (AttributeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return max(low, value)


def _concurrency():
    return _env_int("AI_CONCURRENCY", DEFAULT_CONCURRENCY, 1)


def _queue_size():
    return _env_int("AI_QUEUE_SIZE", DEFAULT_QUEUE_SIZE, 0)


def _queue_timeout():
    return _env_float("AI_QUEUE_TIMEOUT", DEFAULT_QUEUE_TIMEOUT, 0.0)


def _max_retries():
    raw = os.getenv("AI_MAX_RETRIES")
    try:
        value = int(raw.strip())
    except (AttributeError, ValueError):
        return DEFAULT_MAX_RETRIES
    return min(MAX_RETRIES_LIMIT, max(0, value))


def _busy(detail):
    return HTTPException(503, detail, headers={"Retry-After": RETRY_AFTER})


class Admission:
    """Потокобезопасная FIFO-очередь с ограничением одновременных слотов."""

    def __init__(self):
        self._condition = threading.Condition(threading.Lock())
        self._active = 0
        self._queue = deque()
        self._rejected = 0
        self._timeouts = 0

    def snapshot(self):
        with self._condition:
            return {"active": self._active, "waiting": len(self._queue),
                    "rejected": self._rejected, "timeouts": self._timeouts}

    @contextmanager
    def slot(self):
        limit = _concurrency()
        capacity = _queue_size()
        timeout = _queue_timeout()
        waiter = object()
        with self._condition:
            if self._active < limit and not self._queue:
                self._active += 1
            else:
                if len(self._queue) >= capacity:
                    self._rejected += 1
                    raise _busy(BUSY_OVERFLOW)
                self._queue.append(waiter)
                deadline = monotonic() + timeout
                try:
                    # Слот получает только первый в очереди; новые запросы
                    # встают в хвост и не обгоняют ожидающих.
                    while not (self._queue[0] is waiter and self._active < limit):
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            self._timeouts += 1
                            raise _busy(BUSY_TIMEOUT)
                        self._condition.wait(remaining)
                finally:
                    # Снимаем ожидающего и при получении слота, и при
                    # таймауте/исключении, чтобы не копить призраков в очереди.
                    self._queue.remove(waiter)
                    self._condition.notify_all()
                self._active += 1
        try:
            yield
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify_all()


_limiter = Admission()


def slot():
    """Занять слот модели или дождаться его в FIFO-очереди."""
    return _limiter.slot()


def snapshot():
    """Текущие счётчики очереди: active, waiting, rejected, timeouts."""
    return _limiter.snapshot()


def retry_delay(error: str, attempt: int) -> float | None:
    """Задержка перед следующей попыткой или None, если повтор не положен.

    ``attempt`` — номер только что завершившейся неудачной попытки (с 1).
    Повторяются только http_502, http_503, http_504 и network; число
    дополнительных попыток ограничено AI_MAX_RETRIES (0..2, по умолчанию 1).
    """
    if not isinstance(error, str) or type(attempt) is not int or attempt < 1:
        return None
    if error.strip().lower() not in RETRYABLE_ERRORS:
        return None
    if attempt > _max_retries():
        return None
    return min(RETRY_BASE_DELAY * 2 ** (attempt - 1), RETRY_MAX_DELAY)
