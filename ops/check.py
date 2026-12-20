"""Проверка API сайта и Android без учётных данных и обращения к модели."""

import argparse
import gzip
import json
import re
import ssl
from http.client import IncompleteRead
from time import sleep
from urllib.error import URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def check_origin(origin):
    require(re.fullmatch(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",origin)
            and not origin.endswith(".invalid"), "Expected https://your.domain without path, port or trailing /")


def check_apk(filename, origin):
    with ZipFile(filename) as apk:
        scripts = [p for p in apk.namelist() if p.startswith("assets/public/assets/") and p.endswith(".js")]
        require(any(origin.encode() in apk.read(p) for p in scripts), "APK: API URL missing")
        require("assets/public/index.html" in apk.namelist(), "APK: index.html missing")
    print("APK assets:", origin)


def download(req, tls):
    attempts = 3 if req.get_method() in ("GET", "OPTIONS") else 1
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(req, timeout=25, context=tls) as response:
                require(response.url == req.full_url, "Unexpected redirect")
                body = response.read()
                if response.headers.get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
                return response.headers, body
        except (URLError, TimeoutError, ConnectionResetError, IncompleteRead) as exc:
            cause = exc.reason if isinstance(exc, URLError) else exc
            if attempt == attempts or not isinstance(cause, (TimeoutError, ConnectionResetError, IncompleteRead)):
                raise
            print(f"{req.get_method()} {req.selector}: {type(cause).__name__}, retry {attempt}/{attempts-1}", flush=True)
            sleep(2 * attempt)


def check_server(origin, revision=None):
    android = "https://localhost"
    tls = ssl.create_default_context()

    def fetch(path, method="GET", headers=None, data=None):
        req = Request(origin+path, method=method, headers={"Accept-Encoding":"gzip", **(headers or {})}, data=data)
        return download(req, tls)

    def cors(headers):
        require(headers.get("Access-Control-Allow-Origin")==android and
                headers.get("Access-Control-Allow-Credentials")=="true", "Android CORS failed")

    _, html = fetch("/")
    require(b"F1 Insight" in html, "Wrong site")
    script = re.search(rb'src="(/assets/[^"]+\.js)"', html)
    require(script and len(fetch(script[1].decode())[1])>1000, "Web bundle missing")
    _, body = fetch("/api/health")
    health = json.loads(body)
    require(2026 in health["seasons"], "Season missing")
    require(not revision or health["revision"]==revision, "Wrong API revision")
    headers,_ = fetch("/api/auth/login","OPTIONS",{
        "Origin":android, "Access-Control-Request-Method":"POST",
        "Access-Control-Request-Headers":"content-type,x-f1-client"})
    cors(headers)
    require("x-f1-client" in headers.get("Access-Control-Allow-Headers","").lower(), "Android header blocked")
    headers,body = fetch("/api/auth/me",headers={"Origin":android})
    cors(headers)
    require(json.loads(body)=={"login":None}, "Expected anonymous session")
    headers,body = fetch("/api/rules/search","POST",{
        "Origin":android,"X-F1-Client":"1","Content-Type":"application/json"}, b'{"query":"B6.3.6"}')
    cors(headers)
    hit = json.loads(body)["sources"][0]
    require(hit["ref"]=="B6.3.6" and hit["page"]==59, "FIA index missing")
    print("OK: web, API, Android CORS, FIA. Revision:",health["revision"],"AI configured:",health["ai"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--revision")
    parser.add_argument("--apk")
    parser.add_argument("--validate-only",action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1)(?::\d+)?",args.origin) or args.validate_only or args.apk:
        check_origin(args.origin)
    if args.apk:
        check_apk(args.apk,args.origin)
    elif not args.validate_only:
        check_server(args.origin,args.revision)
