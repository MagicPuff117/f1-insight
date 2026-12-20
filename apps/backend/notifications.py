"""Расписание и доставка. Один экземпляр observer на том state."""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from time import monotonic
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from . import analytics, metrics, observer


def local_time():
    name = os.getenv("OBSERVER_TIMEZONE") or "Europe/Moscow"
    try:
        zone = ZoneInfo(name)
    except ZoneInfoNotFoundError:
        zone = {"Europe/Moscow": timezone(timedelta(hours=3)), "UTC": timezone.utc}[name]
    return datetime.now(zone)


def history():
    path = metrics.database().with_name("observer-history.json")
    return json.loads(path.read_text("utf8")) if path.exists() else []


class LocalJournal:
    """Последние 100 уведомлений без внешней доставки."""
    def send(self, message):
        path = metrics.database().with_name("observer-history.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        item = {"utc": datetime.now(timezone.utc).isoformat(), "message": message}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps([item, *history()[:99]], ensure_ascii=False), encoding="utf8")
        tmp.replace(path)


class Relay:
    def __init__(self):
        self.url = os.environ["OBSERVER_RELAY_URL"].rstrip("/")
        self.secret = os.environ["OBSERVER_RELAY_SECRET"]
        self.chat = os.environ["OBSERVER_CHAT_ID"]
        parsed = urlsplit(self.url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query
                or parsed.fragment or len(self.secret) < 32 or not self.chat.isdecimal()):
            raise ValueError("Invalid relay settings")

    def post(self, path, **params):
        response = httpx.post(self.url + path, headers={"Authorization": f"Bearer {self.secret}"},
                              json={"chat_id": self.chat, **params}, timeout=12, trust_env=False)
        response.raise_for_status()
        return response.json()

    def send(self, message):
        if self.post("/send", text=message[:3800]).get("ok") is not True:
            raise ValueError("Delivery failed")


class Monitor:
    def __init__(self, relay):
        self.relay = relay
        self.path = metrics.database().with_name("observer.json")
        self.state = json.loads(self.path.read_text("utf8")) if self.path.exists() else {}
        self.started = monotonic()
        self.hour = int(os.getenv("OBSERVER_REPORT_HOUR") or 9)
        if not 0 <= self.hour <= 23:
            raise ValueError("Invalid report hour")

    def save(self, **changes):
        state = self.state | changes
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf8")
        tmp.replace(self.path)
        self.state = state

    def check(self, now):
        current = set(analytics.alerts())
        host = observer.server()
        if not host["api"]:
            current.add("api_unavailable")
        for key in ("ram", "disk"):
            if host[key] is None:
                current.add(key + "_unknown")
            elif host[key] > 85:
                current.add(key + "_high")
        previous = set(self.state.get("active", []))
        # При запуске первая выборка Prometheus может ещё отсутствовать.
        if monotonic() - self.started < 45:
            for key in ("ram_unknown", "disk_unknown"):
                if key not in previous:
                    current.discard(key)
        if current != previous:
            lines = ["F1 Insight · изменение состояния"]
            if current - previous:
                lines.append("Сработали пороги: " + ", ".join(sorted(current - previous)))
            if previous - current:
                lines.append("Больше не срабатывают: " + ", ".join(sorted(previous - current)))
            def percent(n):
                return "н/д" if n is None else f"{n}%"
            lines.append(f"RAM: {percent(host['ram'])}, диск: {percent(host['disk'])} (порог 85%).")
            lines.append(observer.overview(analytics.report(5)))
            self.relay.send("\n".join(lines))
            self.save(active=sorted(current))
        today = now.date().isoformat()
        if now.hour == self.hour and self.state.get("sent") != today:
            self.relay.send("F1 Insight · за последние 24 часа\n" + observer.overview(analytics.report(1440)))
            self.save(sent=today)

    def poll(self):
        updates = self.relay.post("/poll", offset=self.state.get("offset", 0))["updates"]
        for update in updates:
            uid = update["id"]
            if type(uid) is not int or uid < self.state.get("offset", 0):
                continue
            text = update.get("text")
            if isinstance(text, str) and text.strip():
                if text in ("/start", "/help"):
                    response = ("F1 Insight · /report /incident /errors /tokens /slow /tools /health /compare\n"
                                "Пример: /errors 15 мин. Для выбора инструмента моделью: /ai Что произошло за 15 минут?")
                else:
                    response = observer.answer(text[:400])
                self.relay.send(response)
            self.save(offset=uid + 1)


def run(stop):
    log = logging.getLogger("uvicorn.error")
    remote = bool(os.getenv("OBSERVER_RELAY_URL"))
    if not remote:
        log.info("Telegram disabled; keeping reports in the local journal")
    try:
        monitor = Monitor(Relay() if remote else LocalJournal())
        local_time()
    except (ValueError, KeyError, OSError):
        log.error("Check observer configuration and state")
        return
    due = 0
    while not stop.is_set():
        if monotonic() >= due:
            try:
                monitor.check(local_time())
            except Exception:
                log.warning("Observer check or delivery failed")
            due = monotonic() + 30
        if remote:
            try:
                monitor.poll()
            except Exception:
                log.warning("Observer relay unavailable")
        stop.wait(10)
