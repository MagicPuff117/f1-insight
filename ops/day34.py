"""Контрольный набор. Без --live обращения к GigaChat заменяются локально."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
from time import monotonic, sleep
from unittest.mock import patch

import httpx

if __file__ != "<stdin>":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.backend import main


def cases():
    for year, left, right, lang in [(2026, "antonelli", "max_verstappen", "ru"),
                                     (2025, "norris", "max_verstappen", "en")]:
        with patch.object(main, "generate", side_effect=lambda facts: facts):
            facts = main.compare(main.Pair(season=year, left=left, right=right, lang=lang))["analysis"]
        yield str(year), facts
    items = [
        dict(source="Test A", date="2026-05-01", title="Rain delays practice",
             excerpt="Practice started 20 minutes late. The team tested intermediate tyres."),
        dict(source="Test B", date="2026-05-01", title="A shortened practice",
             excerpt="The team completed 12 laps after the rain delay. No qualifying times were reported."),
    ]
    yield "translation", dict(stories=items[:1], lang="ru", translate=True)
    yield "news", dict(stories=items, lang="ru", translate=False)


def benchmark(live, review=False):
    results = []
    lock = Lock()
    active = peak = 0
    sizes = []

    def fake(url, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            sizes.append(sum(len(x["content"].encode()) for x in kwargs["json"]["messages"]))
        sleep(.1)
        with lock:
            active -= 1
        return httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"),
                              json={"choices":[{"message":{"content":"mock"}}]})

    def request(facts):
        try:
            return 200, main.generate(facts)
        except main.HTTPException as exc:
            return exc.status_code, None

    def batch(label, inputs):
        nonlocal peak
        peak = 0
        sizes.clear()
        barrier = Barrier(len(inputs))
        def one(facts):
            barrier.wait(timeout=5)
            return request(facts)
        start = monotonic()
        with ThreadPoolExecutor(max_workers=len(inputs)) as pool:
            responses = list(pool.map(one, inputs))
        elapsed = round(1000*(monotonic()-start), 2)
        with closing(sqlite3.connect(main.metrics.database())) as db:
            events = db.execute("SELECT kind, input_tokens, output_tokens FROM events WHERE id>? ORDER BY id",
                                (sum(r["events"] for r in results),)).fetchall()
        row = dict(case=label, elapsed_ms=elapsed, status=[s for s,_ in responses],
                   events=len(events), calls=sum(e[0]=="model" for e in events),
                   cache=sum(e[0]=="cache" for e in events), joined=sum(e[0]=="joined" for e in events))
        if live:
            row.update(input_tokens=events[0][1] if events else None,
                       output_tokens=events[0][2] if events else None, answer=responses[0][1])
        else:
            row.update(peak=peak, prompt_bytes=sum(sizes))
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    with TemporaryDirectory() as state, patch.dict(os.environ, F1_STATE_DIR=state,
            AI_MAX_RETRIES="0", AI_HOURLY_LIMIT="0" if hasattr(main, "admission") else "100",
            AI_CONCURRENCY="1", AI_QUEUE_SIZE="8", AI_QUEUE_TIMEOUT="10",
            AI_RUN_LIMIT=("3" if review else "4") if live else "100"), (
            nullcontext() if live else patch.object(main.httpx, "post", side_effect=fake)):
        if not live:
            os.environ["GIGACHAT4_API_KEY"] = "mock"
        fixtures = list(cases())
        print(json.dumps(dict(mode="live" if live else "mock", model=main.MODEL,
                              utc=datetime.now(timezone.utc).isoformat())), flush=True)
        for label, facts in fixtures:
            if review and label == "translation":
                continue
            batch(label, [facts])
        if not live:
            batch("warm", [facts for _, facts in fixtures])
            main.cached_generation.cache_clear()
            batch("duplicates", [fixtures[0][1]]*6)
            main.cached_generation.cache_clear()
            batch("different", [facts for _, facts in fixtures])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="4 реальных вызова, только с разрешения владельца")
    parser.add_argument("--review", action="store_true", help="Три изменённых промпта без перевода")
    args = parser.parse_args()
    benchmark(args.live, args.review)
