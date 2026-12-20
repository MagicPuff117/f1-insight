"""F1 Insight. В модель передаются только публичные сводки и анонсы RSS."""

from collections import deque
from contextvars import ContextVar
from functools import lru_cache
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import accounts, admission, budget, generation, insights, metrics, news, prompts, regulations, telemetry
from .teams import leadership
from .weekend import weekend

DATA = Path(__file__).with_name("data")
MODEL = "GigaChat-4-37B-A4B"
app = FastAPI(title="F1 Insight")
app.add_middleware(GZipMiddleware, minimum_size=1200, compresslevel=4)
app.add_middleware(CORSMiddleware, allow_origins=["https://localhost"],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type","X-F1-Client"],
                   allow_credentials=True)
app.include_router(accounts.router)
private = [Depends(accounts.authenticated)]


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, error: RequestValidationError):
    # Не отражаем содержимое полей авторизации и сообщений в ответах валидации.
    return JSONResponse({"detail":"Проверьте введённые данные"}, status_code=422)


calls = deque()
gate = Lock()
run_calls = 0
current_trace = ContextVar("current_trace")


class Localized(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lang: Literal["ru", "en"] = "ru"


class Pair(Localized):
    season: int = Field(ge=1950, le=2100)
    left: str = Field(max_length=60)
    right: str = Field(max_length=60)


class Selection(Localized):
    translate: bool = False
    ids: list[str] = Field(min_length=1, max_length=5)


class LapPair(Pair):
    focus: Literal["telemetry", "strategy"] = "telemetry"
    round: int = Field(ge=1, le=50)
    leftLap: int = Field(ge=1, le=200)
    rightLap: int = Field(ge=1, le=200)
    sensors: bool = False


class Rule(Localized):
    ref: str = Field(max_length=32)


class RuleQuery(Localized):
    query: str = Field(min_length=1, max_length=400)
    season: int = 2026


@app.post("/api/rules/search")
def search_rules(request: RuleQuery):
    return {"sources": regulations.search(request.query, request.season)}


class Comparison(Localized):
    season: Literal[2025, 2026]
    view: Literal["calendar", "drivers", "teams", "news", "weekend", "results",
                  "telemetry", "strategy", "rules"] | None = None
    round: int | None = Field(default=None, ge=1, le=50)
    drivers: list[str] = Field(default_factory=list, max_length=2)
    laps: list[int] = Field(default_factory=list, max_length=2)
    target: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class Chat(Comparison):
    public: Literal[True]
    question: str = Field(min_length=1, max_length=400)
    previous: str | None = Field(default=None, min_length=1, max_length=400)


def validate_context(request):
    data = standings(request.season)
    known = {d["code"] for d in data["drivers"]}
    if (any(code not in known for code in request.drivers)
            or len(set(request.drivers)) != len(request.drivers)
            or (request.round and not any(r["round"] == request.round for r in data["calendar"]))
            or (request.laps and (not request.round or len(request.drivers) != 2 or len(request.laps) != 2
                                  or any(not 1 <= lap <= 200 for lap in request.laps)))):
        raise HTTPException(422, "Проверьте вопрос и выбранный контекст")


@app.post("/api/comparisons/propose", dependencies=private)
def propose_comparison(request: Comparison):
    validate_context(request)
    if len(request.drivers) != 2:
        raise HTTPException(422, "Выберите двух пилотов")
    if request.round:
        data = standings(request.season)
        race = next(r for r in data["calendar"] if r["round"] == request.round)
        eligible = {d["code"] for d in data["drivers"] if d["id"] in race["participants"]}
        if not set(request.drivers) <= eligible or any(n > (race["laps"] or 0) for n in request.laps):
            raise HTTPException(422, "Проверьте участников и круги этапа")
    return accounts.propose(request.model_dump(exclude={"lang","target"}, exclude_none=True), request.target)


@app.post("/api/chat", dependencies=private)
def chat(request: Chat):
    from .agent import answer
    validate_context(request)
    if not request.question.strip():
        raise HTTPException(422, "Введите вопрос")
    return answer(request)


@app.post("/api/rules/analysis", dependencies=private)
def explain_rule(rule: Rule):
    facts = insights.rule_facts(rule.ref)
    hits = regulations.search(rule.ref, limit=5)
    if rule.ref == "B6.3.6":
        example = (facts["rules"][rule.ref] + "\n\nНапример, допустим, что средний состав входит в число "
                   "обязательных. Пилот стартует на нём и за одну остановку переходит на жёсткий. "
                   "Условие о двух составах выполнено. Смена на другой комплект того же состава не подошла бы."
                   if rule.lang == "ru" else
                   "If neither intermediates nor wet tyres are used, a driver must use at least two different "
                   "slick compounds, including a mandatory race compound. Suppose medium is mandatory. "
                   "Starting on medium and switching to hard in one stop satisfies this requirement. "
                   "Changing to another set of mediums alone would not.")
        return dict(analysis=example, model="FIA · B6.3.6", refs=[rule.ref], sources=hits)
    if not hits:
        raise HTTPException(404, "Статья не найдена в индексе FIA")
    answer = generate(dict(facts, lang=rule.lang, excerpts=regulations.excerpts(hits)))
    if not regulations.valid_citations(answer, hits):
        answer = ("Не удалось подтвердить ссылки в ответе. Сверьтесь с оригиналом ниже." if rule.lang=="ru"
                  else "Could not verify the references in the answer. See the source below.")
    return dict(analysis=answer, model=MODEL, refs=list(facts["rules"]), sources=hits)


@app.post("/api/ghost/analysis", dependencies=private)
def ghost_analysis(plan: LapPair):
    if plan.season not in seasons():
        raise HTTPException(404, "Сезон не найден")
    facts = insights.race_facts(DATA, plan.model_copy(update={"sensors": False}), standings(plan.season))
    sector = insights.ghost_sector(facts)
    comment = generate(dict(ghost=sector, lang=plan.lang))
    summary = insights.ghost_summary(sector, plan.lang)
    # Older Android clients display model + commentary and ignore new fields.
    return dict(sector=sector, summary=summary, commentary=comment or summary,
                source="ai" if comment else "timing",
                model=MODEL if comment else ("По протоколу" if plan.lang == "ru" else "Recorded timing"))


@app.post("/api/telemetry/analysis", dependencies=private)
def analyze_laps(plan: LapPair):
    facts = insights.race_facts(DATA, plan, standings(plan.season))
    summary = insights.lap_summary(facts, plan.lang)
    comment = generate(dict(facts,lang=plan.lang))
    if any(c.isdigit() for c in comment):
        comment = ""
    return dict(analysis=summary, commentary=comment, model=MODEL if comment else "OpenF1", refs=list(facts["rules"]),
                evidence=facts["laps"], pairedPace=facts["pairedPace"])


@app.get("/api/news")
def headlines(background: BackgroundTasks):
    return news.feed(background)


@app.post("/api/news/analysis", dependencies=private)
def analyze_news(selection: Selection):
    if len(set(selection.ids)) != len(selection.ids) or any(len(i) != 16 for i in selection.ids):
        raise HTTPException(422, "Выберите разные публикации")
    index = {item["id"]: item for item in news.feed()["items"]}
    if not all(uid in index for uid in selection.ids):
        raise HTTPException(404, "Лента обновилась. Загрузите новости ещё раз.")
    stories = [{field: index[uid][field] for field in ("source", "date", "title", "excerpt")}
               for uid in selection.ids]
    if selection.translate and len(stories)!=1:
        raise HTTPException(422, "Select a single story")
    return dict(analysis=generate(dict(stories=stories,lang=selection.lang,translate=selection.translate)), model=MODEL)


def seasons():
    return sorted([int(p.stem) for p in DATA.glob("????.json") if p.stem.isdigit()], reverse=True)


@app.get("/internal/queue", include_in_schema=False)
def queue_status(request: Request):
    if request.headers.get("X-F1-Remote") or request.headers.get("X-Forwarded-For"):
        raise HTTPException(404)
    return admission.snapshot()


@app.get("/api/health")
def health():
    available = seasons()
    if not available:
        raise HTTPException(503, "Нет данных")
    return {"seasons": available, "ai": bool(os.getenv("GIGACHAT4_API_KEY")),
            "revision":os.getenv("APP_REVISION","local")}


@app.get("/api/seasons/{year}")
def standings(year: int):
    if year not in seasons():
        raise HTTPException(404, "Сезон не найден")
    path = DATA / f"{year}.json"
    return summarize(path, path.stat().st_mtime_ns)


@app.get("/api/seasons/{year}/races/{number}")
def race_details(year: int, number: int):
    if year not in seasons():
        raise HTTPException(404, "Сезон не найден")
    result = weekend(DATA, year, number)
    if not result:
        raise HTTPException(404, "Этап не найден")
    return result


@app.get("/api/seasons/{year}/races/{number}/pace/{driver}")
def race_pace(year: int, number: int, driver: str):
    if year not in seasons():
        raise HTTPException(404, "Сезон не найден")
    return telemetry.pace(DATA, year, number, driver)


@app.get("/api/seasons/{year}/races/{number}/trace/{driver}/{lap}")
def race_trace(year: int, number: int, driver: str, lap: int):
    if year not in seasons():
        raise HTTPException(404, "Сезон не найден")
    key, car, (length, circuit) = telemetry.entry(DATA, year, number, driver)
    return dict(samples=telemetry.trace(key, car, lap, length),
                corners=telemetry.corners(circuit, year))


@lru_cache(maxsize=12)
def summarize(path, version):
    data = json.loads(path.read_text(encoding="utf-8"))
    races = [r for r in data["races"] if r.get("Results")]
    drivers = []
    for row in data["drivers"]:
        d = row["Driver"]
        total = podiums = 0
        history = []
        for race in races:
            for entry in race["Results"] + race.get("SprintResults", []):
                if entry["Driver"]["driverId"] == d["driverId"]:
                    total += float(entry["points"])
            podiums += sum(int(e["position"]) <= 3 and e["Driver"]["driverId"] == d["driverId"]
                           for e in race["Results"])
            history.append(total)
        team = row["Constructors"][0]
        drivers.append(dict(id=d["driverId"], code=d.get("code", d["familyName"][:3].upper()),
                            name=f'{d["givenName"]} {d["familyName"]}', team=team["name"],
                            teamId=team["constructorId"], points=float(row["points"]),
                            wins=int(row["wins"]), position=int(row["position"]),
                            podiums=podiums, history=history))
    contributions = {}
    for race in races:
        for entry in race["Results"] + race.get("SprintResults", []):
            scores = contributions.setdefault(entry["Constructor"]["constructorId"], {})
            driver_id = entry["Driver"]["driverId"]
            scores[driver_id] = scores.get(driver_id, 0) + float(entry["points"])
    teams = [dict(position=int(row["position"]), name=row["Constructor"]["name"],
                  scores=contributions.get(row["Constructor"]["constructorId"], {}),
                  leadership=leadership(data["season"], row["Constructor"]["constructorId"]),
                  drivers=sorted({e["Driver"]["familyName"] for r in races for e in r["Results"]
                                  if e["Constructor"]["constructorId"] == row["Constructor"]["constructorId"]}),
                  points=float(row["points"]), wins=int(row["wins"]))
             for row in data["constructors"]]
    return dict(year=data["season"], updated=data["fetched_at"], source=data["source"],
                rounds=[r["raceName"] for r in races], drivers=drivers, teams=teams,
                calendar=[race_summary(r) for r in data["races"]])


def race_summary(race):
    length = telemetry.TRACKS.get(race["Circuit"]["circuitId"], (None,))[0]
    speeds = {}
    for e in race.get("Results", []):
        time = e.get("FastestLap", {}).get("Time", {}).get("time")
        if length and time:
            minutes, seconds = time.split(":")
            speeds[e["Driver"]["driverId"]] = round(length*3.6/(60*int(minutes)+float(seconds)), 2)
    circuit = race["Circuit"]
    location = circuit["Location"]
    return dict(round=int(race["round"]), name=race["raceName"], date=race["date"],
                circuit=circuit["circuitId"], lat=float(location["lat"]), lon=float(location["long"]),
                city=location["locality"], length=length, start=race.get("FirstPractice",race)["date"],
                laps=int(race["Results"][0]["laps"]) if race.get("Results") else None,
                participants=[r["Driver"]["driverId"] for r in race.get("Results",[]) if int(r["laps"])>0],
                track=race["Circuit"]["circuitName"], sprint="Sprint" in race, speeds=speeds)


def generate(facts):
    operation = ("ghost" if "ghost" in facts else "translation" if facts.get("translate") else "news" if "stories" in facts
                 else facts["focus"] if "laps" in facts else "rules" if "rules" in facts else "compare")
    trace_id = uuid4().hex
    token = current_trace.set(trace_id)
    started = monotonic()
    try:
        payload = json.dumps(facts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        text, status = cached_generation(operation, payload)
        if status != "miss":
            metrics.record(trace_id, operation, MODEL, started, kind=status, attempt=0)
        if operation == "compare" and facts["lang"] == "ru":
            return prompts.localize_races(text)
        return text
    finally:
        current_trace.reset(token)


def reserve_call():
    global run_calls
    key = os.getenv("GIGACHAT4_API_KEY")
    if not key:
        raise HTTPException(503, "Для AI-разбора нужен серверный ключ GigaChat 4.")
    with gate:
        if "AI_RUN_LIMIT" in os.environ and run_calls >= int(os.environ["AI_RUN_LIMIT"]):
            raise HTTPException(429, "Лимит новых разборов на этот запуск исчерпан.")
        limit = int(os.getenv("AI_HOURLY_LIMIT", "0"))
        # The previous release treats 0 as a total ban. Accept its migration value too.
        if limit not in (0, 2**63 - 1):
            now = monotonic()
            while calls and calls[0] <= now - 3600:
                calls.popleft()
            if len(calls) >= limit:
                raise HTTPException(429, "Лимит разборов на этот час исчерпан.")
            calls.append(now)
        run_calls += 1
    return key


def cached_generation(operation, payload):
    def compute():
        text = provider_call(ask_model, payload, operation, current_trace.get())
        if operation == "ghost":
            facts = json.loads(payload)
            return insights.ghost_comment(text, facts["ghost"], facts["lang"])
        return text
    return generation.cache.get(operation, payload, compute)


cached_generation.cache_clear = generation.cache.cache_clear


def ask_model(key, payload, operation, trace_id, attempt=1):
    return completion(key, prompts.messages(json.loads(payload)), operation, trace_id, attempt)


class ProviderError(HTTPException):
    def __init__(self, category):
        super().__init__(502, "GigaChat не ответил. Статистика доступна.")
        self.category = category


def provider_call(send, *args, **kwargs):
    # Повторяется только HTTP-вызов модели, никогда не выполнение инструмента.
    attempt = 1
    while True:
        try:
            with admission.slot(), budget.check():
                return send(reserve_call(), *args, attempt=attempt, **kwargs)
        except ProviderError as exc:
            delay = admission.retry_delay(exc.category, attempt)
            if delay is None:
                raise
        sleep(delay)
        attempt += 1


def completion(key, messages, operation, trace_id, attempt=1, *, tools=None):
    started = monotonic()
    usage = None
    error = "invalid_response"
    try:
        request = {"model": MODEL, "messages": messages}
        if tools:
            request.update(tools=tools, max_tokens=256)
        response = httpx.post("https://api.aistudio.giga.chat/v1/chat/completions",
                              headers={"Authorization": f"Bearer {key}"},
                              json=request, timeout=httpx.Timeout(float(os.getenv("AI_TIMEOUT", "30")), connect=5))
        response.raise_for_status()
        body = response.json()
        if isinstance(body, dict):
            usage = body.get("usage")
        message = body["choices"][0]["message"]
        if tools and isinstance(message, dict) and message.get("tool_calls"):
            error = None
            return message
        text = message["content"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError()
        error = None
        return message if tools else text.strip()
    except (httpx.HTTPError, LookupError, TypeError, ValueError) as exc:
        if isinstance(exc, httpx.HTTPStatusError):
            error = f"http_{exc.response.status_code}"
        elif isinstance(exc, httpx.TimeoutException):
            error = "timeout"
        elif isinstance(exc, httpx.RequestError):
            error = "network"
        raise ProviderError(error) from None
    finally:
        metrics.record(trace_id, operation, MODEL, started, attempt=attempt, error=error, usage=usage)


@app.post("/api/compare", dependencies=private)
def compare(pair: Pair):
    data = standings(pair.season)
    drivers = {d["id"]: d for d in data["drivers"]}
    if pair.left == pair.right or not {pair.left, pair.right} <= drivers.keys():
        raise HTTPException(422, "Выберите двух разных пилотов сезона")
    a, b = drivers[pair.left], drivers[pair.right]
    gaps = [abs(x-y) for x,y in zip(a["history"], b["history"])]
    earned = [[x-y for x,y in zip(d["history"], [0, *d["history"]])] for d in (a,b)]
    swing = max(range(len(gaps)), key=lambda i: abs(earned[0][i]-earned[1][i]))
    facts = dict(year=pair.season, drivers=[a, b], gap=abs(a["points"] - b["points"]),
                 peakGap=max(gaps), peakRound=gaps.index(max(gaps))+1,
                 peakRace=data["rounds"][gaps.index(max(gaps))],
                 swing=dict(race=data["rounds"][swing], earned=[e[swing] for e in earned]),
                 shrank=any(x>y for x,y in zip(gaps, gaps[1:])))
    return dict(analysis=generate(dict(facts,lang=pair.lang)), model=MODEL, source=data["source"])


web = Path(__file__).resolve().parents[1] / "web" / "dist"
if web.is_dir():
    app.mount("/", StaticFiles(directory=web, html=True))
