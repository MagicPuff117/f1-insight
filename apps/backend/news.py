"""Публичные RSS-ленты. Адреса и содержание для AI выбирает только сервер."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import unescape
import re
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import httpx

FEEDS = {
    "F1News.ru": "https://www.f1news.ru/export/news.xml",
    "Motorsport": "https://www.motorsport.com/rss/f1/news/",
    "RaceFans": "https://www.racefans.net/feed/",
    "Formula 1": "https://www.formula1.com/en/latest/all.xml",
}
_lock = Lock()
_expires = 0
_cache = {}
_unavailable = []


def clean(value, size):
    return " ".join(re.sub(r"<[^>]*>", " ", unescape(value or "")).split())[:size]


def parse(source, raw):
    if len(raw) > 1024 * 1024 or b"<!DOCTYPE" in raw.upper():
        raise ValueError("Недопустимый RSS")
    items = {}
    for item in ET.fromstring(raw).findall("./channel/item")[:80]:
        title = clean(item.findtext("title"), 220)
        url = urlsplit((item.findtext("link") or "").strip())
        if not title or url.scheme != "https" or url.netloc != urlsplit(FEEDS[source]).netloc:
            continue
        link = url._replace(query="", fragment="").geturl()
        uid = sha256(link.encode()).hexdigest()[:16]
        try:
            date = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc).isoformat()
        except (ValueError, TypeError, OverflowError):
            date = None
        items[uid] = dict(id=uid, source=source, title=title, url=link, date=date,
                          excerpt=clean(item.findtext("description"), 420))
    if not items:
        raise ValueError("Пустая лента")
    return list(items.values())


def fetch(source):
    try:
        with httpx.stream("GET", FEEDS[source], timeout=6, headers={"User-Agent": "F1Insight/0.1"}) as response:
            response.raise_for_status()
            raw = bytearray()
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw) > 1024 * 1024:
                    return None
        return parse(source, bytes(raw))
    except (httpx.HTTPError, ET.ParseError, ValueError):
        return None


def refresh():
    global _expires, _unavailable, _cache
    with _lock:
        if monotonic() < _expires:
            return
        updated = dict(_cache)
        failed = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for source, rows in zip(FEEDS, pool.map(fetch, FEEDS)):
                if rows:
                    updated[source] = (datetime.now(timezone.utc).isoformat(), rows)
                else:
                    failed.append(source)
        _cache, _unavailable = updated, failed
        _expires = monotonic() + (900 if updated else 60)


def feed(background=None):
    if monotonic() >= _expires:
        if _cache and background:
            background.add_task(refresh)
        else:
            refresh()
    cache = _cache
    items = sorted((row for _, rows in cache.values() for row in rows),
                   key=lambda row: row["date"] or "", reverse=True)
    return dict(items=items, unavailable=_unavailable,
                updated={name: stamp for name, (stamp, _) in cache.items()})
