#!/usr/bin/env python3
"""Статическая и runtime-проверка monitoring-stack; секреты не выводятся."""

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "ops/monitoring/grafana/dashboards/f1-insight.json"
REQUIRED_METRICS = {
    "f1_events_total",
    "f1_errors_total",
    "f1_tokens_total",
    "f1_retries_total",
    "f1_duration_seconds_sum",
    "f1_duration_seconds_count",
    "f1_duration_seconds_bucket",
    "f1_metrics_available",
    "f1_queue_active",
    "f1_queue_waiting",
    "f1_queue_rejected_total",
    "f1_queue_timeouts_total",
}
REQUIRED_JOBS = {"f1-app", "prometheus", "node-exporter", "grafana"}
MONITORED_SERVICES = {"observer", "prometheus", "node-exporter", "grafana"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compose_config():
    result = subprocess.run(
        ["docker", "compose", "config", "--format", "json"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return json.loads(result.stdout)


def targets(panels):
    for panel in panels:
        yield from panel.get("targets", [])
        yield from targets(panel.get("panels", []))


def validate_dashboard():
    dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    require(dashboard.get("uid") == "f1-insight", "Неверный UID dashboard")
    require("F1 Insight" in dashboard.get("title", ""), "Dashboard должен называться F1 Insight")
    dashboard_text = json.dumps(dashboard, ensure_ascii=False)
    for metric in REQUIRED_METRICS:
        require(metric in dashboard_text, f"В dashboard отсутствует {metric}")
    for target in targets(dashboard.get("panels", [])):
        expression = target.get("expr", "")
        if "f1_" not in expression:
            continue
        require('job="f1-app"' in expression,
                f"Запрос метрик приложения должен использовать только job=f1-app: {expression}")
        if "f1_metrics_available" in expression:
            continue
        if "f1_queue_" in expression:
            require("operation" not in expression,
                    f"У метрик очереди не должно быть метки operation: {expression}")
            continue
        if 'operation!="observer"' not in expression:
            require('operation="observer"' in expression,
                    f"Запрос не отделяет operation=observer: {expression}")

    prometheus_text = (ROOT / "ops/monitoring/prometheus.yml").read_text(encoding="utf-8")
    for job in REQUIRED_JOBS:
        require(f"job_name: {job}" in prometheus_text, f"В Prometheus отсутствует job {job}")
    datasource = (ROOT / "ops/monitoring/grafana/provisioning/datasources/prometheus.yml").read_text(encoding="utf-8")
    require("url: http://prometheus:9090" in datasource and "uid: prometheus" in datasource,
            "Datasource Prometheus provisioned неверно")
    return dashboard


def validate_static():
    config = compose_config()
    services = config.get("services", {})
    require(MONITORED_SERVICES | {"app", "edge"} <= services.keys(), "Не все сервисы найдены в Compose")

    for name, service in services.items():
        image = service.get("image", "")
        require(":" in image and image.rsplit(":", 1)[1] not in {"", "latest"},
                f"Образ {name} должен иметь зафиксированный тег")
        logging = service.get("logging", {})
        options = logging.get("options", {})
        require(options.get("max-size") == "10m" and options.get("max-file") == "3",
                f"Не ограничены журналы {name}")

    for name in MONITORED_SERVICES:
        require(bool(services[name].get("mem_limit")), f"Не задан mem_limit для {name}")

    for name in ("app", "observer", "prometheus", "node-exporter"):
        require(not services[name].get("ports"), f"{name} не должен публиковать порты")

    grafana_ports = services["grafana"].get("ports", [])
    require(len(grafana_ports) == 1, "Grafana должна публиковать ровно один порт")
    port = grafana_ports[0]
    require(port.get("host_ip") == "127.0.0.1" and str(port.get("published")) == "3000"
            and int(port.get("target")) == 3000,
            "Grafana должна слушать только 127.0.0.1:3000")

    app = services["app"]
    observer = services["observer"]
    require(observer.get("image") == app.get("image"), "observer и app должны использовать один образ")
    require("build" not in observer, "observer не должен собираться отдельно")
    command = observer.get("command", [])
    command_text = " ".join(command) if isinstance(command, list) else str(command)
    require(command_text == "python -m apps.backend.observer", "Неверная команда observer")
    environment = observer.get("environment", {})
    for key in ("GIGACHAT4_API_KEY", "OBSERVER_RELAY_URL", "OBSERVER_RELAY_SECRET",
                "OBSERVER_CHAT_ID", "OBSERVER_REPORT_HOUR", "OBSERVER_TIMEZONE"):
        require(key in environment, f"В observer отсутствует переменная {key}")
    require(str(environment.get("OBSERVER_REPORT_HOUR")) == "9", "Час отчёта по умолчанию должен быть 9")
    require(environment.get("OBSERVER_TIMEZONE") == "Europe/Moscow", "Неверный часовой пояс observer")
    require(any(volume.get("target") == "/srv/.state" and volume.get("type") == "volume"
                for volume in observer.get("volumes", [])),
            "observer должен получать named volume state в /srv/.state")

    node = services["node-exporter"]
    require(node.get("read_only") is True, "Корневая ФС node-exporter должна быть read-only")
    require(node.get("user") == "65534:65534", "node-exporter должен работать как nobody")
    require("ALL" in node.get("cap_drop", []), "node-exporter должен сбросить capabilities")
    require(not node.get("privileged") and not node.get("network_mode") and not node.get("pid"),
            "node-exporter не должен получать host/privileged режимы")
    node_mounts = node.get("volumes", [])
    require(node_mounts and all(volume.get("read_only") is True for volume in node_mounts
                               if volume.get("type") == "bind"),
            "Все host mounts node-exporter должны быть read-only")
    require(any(volume.get("source") == "/" and volume.get("target") == "/host"
                and volume.get("read_only") is True for volume in node_mounts),
            "Ожидался host root / -> /host:ro")
    require(all("docker.sock" not in str(volume.get("source", ""))
                for service in services.values() for volume in service.get("volumes", [])),
            "Docker socket запрещён во всём monitoring-stack")

    prometheus = services["prometheus"]
    require(prometheus.get("read_only") is True, "Корневая ФС Prometheus должна быть read-only")
    prometheus_command = prometheus.get("command", [])
    require("--storage.tsdb.retention.time=14d" in prometheus_command
            and "--storage.tsdb.retention.size=1GB" in prometheus_command,
            "Должны быть ограничены срок и размер хранения Prometheus")
    require(any(volume.get("target") == "/etc/prometheus/prometheus.yml"
                and volume.get("read_only") is True for volume in prometheus.get("volumes", [])),
            "Конфиг Prometheus должен монтироваться read-only")

    grafana = services["grafana"]
    grafana_environment = grafana.get("environment", {})
    admin_password = grafana_environment.get("GF_SECURITY_ADMIN_PASSWORD")
    require(isinstance(admin_password, str) and len(admin_password) >= 32
            and admin_password != "admin",
            "Grafana должна получать сгенерированный пароль из отдельного env_file")
    del admin_password
    require(grafana_environment.get("GF_AUTH_ANONYMOUS_ENABLED") == "false",
            "Анонимный доступ к Grafana должен быть выключен")
    require(all(volume.get("read_only") is True for volume in grafana.get("volumes", [])
                if volume.get("type") == "bind"),
            "Provisioning Grafana должен монтироваться read-only")

    validate_dashboard()
    print("Static monitoring validation: OK")


def runtime_validation():
    subprocess.run(
        ["docker", "compose", "exec", "-T", "prometheus", "promtool", "check", "config",
         "/etc/prometheus/prometheus.yml"],
        cwd=ROOT,
        check=True,
    )
    password_path = Path(os.environ.get(
        "GRAFANA_ADMIN_PASSWORD_FILE", str(ROOT.parent / ".monitoring/grafana-admin-password")))
    password_line = password_path.read_text(encoding="utf-8").strip()
    require(password_line.startswith("GF_SECURITY_ADMIN_PASSWORD="),
            "Файл Grafana должен содержать GF_SECURITY_ADMIN_PASSWORD")
    password = password_line.split("=", 1)[1]
    del password_line
    require(len(password) >= 32 and password != "admin",
            "Временный пароль Grafana отсутствует или слишком короткий")
    token = base64.b64encode(f"admin:{password}".encode()).decode()
    del password
    base = "http://127.0.0.1:3000"

    def fetch(path, authenticated=True):
        headers = {"Authorization": f"Basic {token}"} if authenticated else {}
        request = Request(base + path, headers=headers)
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    def wait_for(path, authenticated=True):
        last_error = None
        for _ in range(24):
            try:
                return fetch(path, authenticated)
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
                last_error = error
                time.sleep(5)
        raise RuntimeError(f"Grafana API не готов: {path}: {type(last_error).__name__}")

    health = wait_for("/api/health", authenticated=False)
    require(health.get("database") == "ok", "База Grafana не готова")
    datasources = wait_for("/api/datasources")
    require(any(item.get("uid") == "prometheus" and item.get("url") == "http://prometheus:9090"
                for item in datasources), "Provisioned datasource не найден")
    dashboard = wait_for("/api/dashboards/uid/f1-insight")
    require(dashboard.get("dashboard", {}).get("uid") == "f1-insight", "Provisioned dashboard не найден")

    query = urlencode({"query": "up"})
    path = "/api/datasources/proxy/uid/prometheus/api/v1/query?" + query
    scrape_state = {}
    for _ in range(24):
        result = wait_for(path)
        require(result.get("status") == "success", "Prometheus query через datasource не выполнен")
        scrape_state = {
            item.get("metric", {}).get("job"): item.get("value", [None, "0"])[1]
            for item in result.get("data", {}).get("result", [])
        }
        if REQUIRED_JOBS <= scrape_state.keys() and all(scrape_state[job] == "1" for job in REQUIRED_JOBS):
            break
        time.sleep(5)
    require(REQUIRED_JOBS <= scrape_state.keys(), f"Не все scrape-цели найдены: {sorted(scrape_state)}")
    unavailable = sorted(job for job in REQUIRED_JOBS if scrape_state[job] != "1")
    require(not unavailable, "Недоступны scrape-цели: " + ", ".join(unavailable))

    availability_query = urlencode({"query": "f1_metrics_available"})
    for _ in range(8):
        availability = wait_for("/api/datasources/proxy/uid/prometheus/api/v1/query?" + availability_query)
        samples = availability["data"]["result"]
        if len(samples) == 1 and samples[0]["metric"]["job"] == "f1-app" and samples[0]["value"][1] == "1":
            break
        time.sleep(5)
    else:
        raise RuntimeError("Ожидается один доступный источник метрик F1")
    def query_samples(expr):
        response = fetch("/api/datasources/proxy/uid/prometheus/api/v1/query?" + urlencode({"query":expr}))
        require(response["status"] == "success", "PromQL: " + expr)
        return response["data"]["result"]

    queries = list(targets(dashboard["dashboard"]["panels"]))
    for metric in sorted(REQUIRED_METRICS):
        if metric.startswith("f1_queue_"):
            require(len(query_samples(metric + '{job="f1-app"}')) == 1, "Нет данных очереди: " + metric)
    for target in queries:
        expr = target["expr"].replace("$__rate_interval", "2m").replace("$__range", "1h")
        query_samples(expr)
    for _ in range(10):
        if query_samples('rate(node_cpu_seconds_total{mode="idle"}[5m])'):
            break
        time.sleep(4)
    else:
        raise RuntimeError("Нет двух измерений CPU")
    require(query_samples('node_memory_MemAvailable_bytes') and query_samples('node_filesystem_size_bytes{mountpoint="/"}'),
            "Нет данных RAM или диска")
    print(f"Runtime monitoring validation: OK (datasource, dashboard, 4 scrape targets, {len(queries)} queries)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true", help="Дополнительно проверить запущенный stack")
    args = parser.parse_args()
    try:
        validate_static()
        if args.runtime:
            runtime_validation()
    except (ValueError, OSError, subprocess.CalledProcessError, RuntimeError) as error:
        print(f"Monitoring validation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
