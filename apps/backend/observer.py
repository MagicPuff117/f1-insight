"""Внутренний сервис наблюдения. Не подключать к публичному роутеру приложения."""
from contextlib import asynccontextmanager
import json
import re
import threading
from uuid import uuid4

import httpx
import uvicorn
from fastapi import FastAPI, Query, Response

from . import analytics, exporter, main


@asynccontextmanager
async def lifespan(app):
    from .notifications import run
    stop = threading.Event()
    worker = threading.Thread(target=run, args=(stop,), daemon=True)
    worker.start()
    yield
    stop.set()
    worker.join(timeout=3)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/metrics")
def scrape():
    text = exporter.render()
    try:
        response = httpx.get("http://app:8000/internal/queue", timeout=1, trust_env=False)
        response.raise_for_status()
        queue = response.json()
        for field in ("active", "waiting", "rejected", "timeouts"):
            counter = field in ("rejected", "timeouts")
            name = "f1_queue_" + field + ("_total" if counter else "")
            text += f"# TYPE {name} {'counter' if counter else 'gauge'}\n{name} {int(queue[field])}\n"
    except (httpx.HTTPError, LookupError, TypeError, ValueError):
        pass  # Недоступная очередь не должна обнулять остальные метрики.
    return Response(text, media_type="text/plain; version=0.0.4")


@app.get("/report")
def report(minutes: int = Query(60, ge=1, le=10080), offset: int = Query(0, ge=0, le=10080)):
    return analytics.report(minutes, offset)


@app.get("/alerts")
def active():
    return {"alerts": analytics.alerts()}


@app.get("/history")
def recent_notifications():
    from .notifications import history
    return history()


PROMQL = {
    "cpu": '100*(1-avg(irate(node_cpu_seconds_total{mode="idle"}[2m])))',
    "ram": "100*(1-node_memory_MemAvailable_bytes/node_memory_MemTotal_bytes)",
    "disk": '100*(1-node_filesystem_avail_bytes{mountpoint="/"}/node_filesystem_size_bytes{mountpoint="/"})',
}


@app.get("/server")
def server():
    result = {}
    with httpx.Client(timeout=3, trust_env=False) as client:
        for key, query in PROMQL.items():
            try:
                body = client.get("http://prometheus:9090/api/v1/query", params={"query": query}).json()
                number = float(body["data"]["result"][0]["value"][1])
                result[key] = round(number, 1) if 0 <= number <= 100 else None
            except (httpx.HTTPError, LookupError, TypeError, ValueError):
                result[key] = None
        try:
            result["api"] = client.get("http://app:8000/api/health").is_success
        except httpx.HTTPError:
            result["api"] = False
    return result


TOPICS = {
    "get_overview": "Сводка работы приложения",
    "get_token_usage": "Расход токенов по операциям",
    "get_errors": "Ошибки модели и инструментов",
    "get_slow_requests": "Самые медленные запросы",
    "get_tool_stats": "Частота, ошибки и задержки инструментов",
    "get_server_health": "Состояние сервера, память, диск и процессор",
    "compare_periods": "Сравнение с предыдущим равным периодом",
    "get_incident_details": "Диагностика сбоя и причины ошибок",
}


def intent(text):
    text = text.lower()
    for pattern, name in [
        ("сравн|вчера|compare", "compare_periods"),
        ("сервер|памят|диск|cpu|ram|/health", "get_server_health"),
        ("токен|расход|/tokens", "get_token_usage"),
        ("инструмент|/tools", "get_tool_stats"),
        ("медлен|задерж|долго|/slow", "get_slow_requests"),
        ("произош|причин|сбой|почему|/incident", "get_incident_details"),
        ("ошиб|/errors", "get_errors"),
    ]:
        if re.search(pattern, text):
            return name
    return "get_overview"


def window(text):
    match = re.search(r"\b(\d{1,5})\s*(мин|час|ч\b|дн|сут|h\b|m\b|d\b)", text.lower())
    if not match:
        return 1440 if re.search("сут|день|вчера|сегодня", text.lower()) else 15
    factor = {"ч": 60, "h": 60, "д": 1440, "с": 1440, "d": 1440}
    return min(10080, max(1, int(match[1]) * factor.get(match[2][0], 1)))


def select_tool(text, minutes):
    """Передаём только темы из фиксированного словаря. Ответ выбирает модель."""
    topics = [label for pattern, label in [
        ("сервер|памят|диск|cpu|ram|/health", "ресурсы сервера"),
        ("ошиб|errors", "ошибки"), ("медлен|задерж|долго|slow", "задержка"),
        ("инструмент|tools", "инструменты"), ("токен|расход|tokens", "токены"),
        ("сравн|вчера|compare", "сравнить два периода"),
        ("произош|причин|сбой|почему|incident", "диагностика происшествия"),
    ] if re.search(pattern, text.lower())]
    request = ", ".join(topics) or "общий отчёт"
    tools = [{"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {"minutes": {"type": "integer"}},
                       "required": ["minutes"], "additionalProperties": False},
    }} for name, description in TOPICS.items()]
    messages = [{"role": "system", "content": "Вызови ровно один подходящий инструмент за указанный период."},
                {"role": "user", "content": f"{request} за {minutes} минут."}]
    message = main.completion(main.reserve_call(), messages, "observer", uuid4().hex, tools=tools)
    call, = message["tool_calls"]
    fn = call["function"]
    args = json.loads(fn["arguments"])
    if fn["name"] not in TOPICS or args != {"minutes": minutes} or type(args["minutes"]) is not int:
        raise ValueError("Invalid observer tool")
    return fn["name"]


def overview(data):
    if not data["available"]:
        return "Журнал метрик недоступен. Проверьте том state и права чтения."
    model, tool = data["model"], data["tool"]
    return "\n".join([
        f"UTC: {data['start_utc'][:19]} → {data['end_utc'][:19]}",
        f"Модель: {model['calls']} выз., ошибок {model['errors']}/{model['calls']}, повторов {model['retries']}.",
        f"Токены вход/выход: {model['input_tokens']} / {model['output_tokens']}. Без полного usage: {model['missing_usage']}.",
        f"P95 модели: {model['p95_ms'] if model['p95_ms'] is not None else 'н/д'} мс.",
        f"Инструменты: {tool['calls']} выз., ошибок {tool['errors']}/{tool['calls']}.",
        f"Кеш: {data['cache']['calls']}. Объединено: {data['joined']['calls']}. "
        f"Наблюдатель отдельно: {data['observer']['calls']} выз.",
    ])


def details(data, topic):
    rows = [r for r in data["operations"] if r["operation"] != "observer"]
    if topic == "get_tool_stats":
        return [f"{r['operation']}: ошибок {r['errors']}/{r['calls']}, P95 {r['p95_ms']} мс."
                for r in rows if r["kind"] == "tool"] or ["Вызовов инструментов не было."]
    if topic == "get_slow_requests":
        return [f"{r['operation']}: {r['duration_ms']} мс, {r['finished_utc']}"
                for r in data["slowest"]] or ["Нет замеров."]
    if topic == "get_token_usage":
        lines = [f"{r['operation']}: вход {r['input_tokens']}, выход {r['output_tokens']}."
                 for r in rows if r["kind"] == "model"]
        if data["largest"]:
            r = data["largest"][0]
            lines.append(f"Самый объёмный вызов: {r['operation']}, {r['total_tokens']} токенов.")
        return lines
    lines = [f"{r['operation']}: ошибок {r['errors']}/{r['calls']}." for r in rows if r["errors"]]
    if not lines:
        return ["В журнале за этот период ошибок приложения нет."]
    for r in data["latest_errors"]:
        lines.append(f"{r['finished_utc']} · {r['operation']} · {r['error']}")
    if topic == "get_incident_details":
        actions = {
            "unavailable": "Проверьте доступность источника данных и локального снимка.",
            "invalid_arguments": "Сопоставьте параметры вызова со схемой инструмента.",
            "timeout": "Сопоставьте задержку модели с таймаутом и состоянием сети.",
            "network": "Проверьте доступ к провайдеру с сервера.",
            "http_429": "Провайдер ограничил частоту запросов. Проверьте повторы.",
            "invalid_response": "Проверьте формат ответа провайдера.",
        }
        lines.extend(dict.fromkeys(actions[r["error"]] for r in data["latest_errors"] if r["error"] in actions))
    return lines


def answer(text):
    minutes = window(text)
    topic = intent(text)
    source = "Локальный отчёт"
    if text.lower().startswith("/ai "):
        try:
            topic = select_tool(text, minutes)
            source = "GigaChat → " + topic
        except (main.HTTPException, LookupError, ValueError, TypeError):
            source = "Выбор инструмента недоступен. Локальный отчёт"
    if topic == "get_server_health":
        stats = server()
        return source + "\n" + "\n".join(
            [f"API: {'доступен' if stats['api'] else 'нет ответа'}"] +
            [f"{k.upper()}: {v}%" if v is not None else f"{k.upper()}: н/д"
             for k, v in stats.items() if k != "api"])
    data = analytics.report(minutes)
    parts = [source, TOPICS[topic], overview(data)]
    if data["available"]:
        if topic == "compare_periods":
            parts += ["Предыдущий период:", overview(analytics.report(minutes, minutes))]
        elif topic != "get_overview":
            parts += details(data, topic)
    return "\n".join(parts)[:3800]


if __name__ == "__main__":
    uvicorn.run("apps.backend.observer:app", host="0.0.0.0", port=9101, access_log=False)
