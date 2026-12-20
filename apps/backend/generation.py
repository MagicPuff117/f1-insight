"""Кешируем только готовые публичные сводки. Ожидание вне блокировки."""
from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock
from time import monotonic

from fastapi import HTTPException


class GenerationCache:
    def __init__(self, maxsize=256, ttl=300, wait=45):
        self.maxsize, self.ttl, self.wait = maxsize, ttl, wait
        self._lock = Lock()
        self._store = OrderedDict()
        self._pending = {}

    def get(self, operation, payload, compute):
        key = operation, payload
        with self._lock:
            if key in self._store:
                expires, text = self._store.pop(key)
                if expires > monotonic():
                    self._store[key] = expires, text
                    return text, "cache"
            future = self._pending.get(key)
            leader = future is None
            if leader:
                future = self._pending[key] = Future()
        if not leader:
            try:
                return future.result(timeout=self.wait), "joined"
            except TimeoutError:
                raise HTTPException(503, "Разбор ещё выполняется.", headers={"Retry-After": "1"}) from None
        try:
            text = compute()
            with self._lock:
                if text and self._pending.get(key) is future:
                    self._store[key] = monotonic() + self.ttl, text
                    if len(self._store) > self.maxsize:
                        self._store.popitem(last=False)
            future.set_result(text)
            return text, "miss"
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self._lock:
                if self._pending.get(key) is future:
                    del self._pending[key]

    def cache_clear(self):
        with self._lock:
            self._store.clear()
            self._pending.clear()


cache = GenerationCache()
