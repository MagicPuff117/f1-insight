"""Инструменты помощника F1 Insight и проверка на публичном вопросе."""

import argparse
import json
import re
from pathlib import Path
from time import monotonic
from typing import Literal
from uuid import uuid4

from dotenv import dotenv_values
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import insights, main, metrics, regulations


class ToolNavigation(BaseModel):
    """Типизированный переход к данным инструмента внутри приложения."""
    model_config = ConfigDict(extra="forbid", strict=True)
    view: Literal["calendar", "drivers", "weekend", "results", "telemetry", "strategy", "rules"]
    season: Literal[2025, 2026]
    round: int | None = Field(default=None, ge=1, le=50)
    session: Literal["FP1", "FP2", "FP3", "SQ", "S", "Q", "R"] | None = None
    position: int | None = Field(default=None, ge=1, le=30)
    drivers: list[str] = Field(default_factory=list, max_length=2)
    laps: list[int] = Field(default_factory=list, max_length=2)
    query: str | None = Field(default=None, max_length=400)
    ref: str | None = Field(default=None, max_length=32)


def navigation(args, result):
    """Связать карточку только с проверенными аргументами и результатом backend."""
    if isinstance(args, FinalRace):
        target = ToolNavigation(view="weekend", season=args.season, round=result["round"])
    elif isinstance(args, RaceResult):
        target = ToolNavigation(view="results", season=args.season, round=args.round,
                                session="R", position=args.position)
    elif isinstance(args, CompareLaps):
        target = ToolNavigation(view="strategy", season=args.season, round=args.round,
                                drivers=[args.left, args.right], laps=[args.leftLap, args.rightLap])
    elif isinstance(args, DriverPair):
        target = ToolNavigation(view="drivers", season=args.season, drivers=[args.left, args.right])
    elif isinstance(args, SearchRules):
        target = ToolNavigation(view="rules", season=2026, query=args.query,
                                ref=result[0]["ref"] if result else None)
    else:
        return None
    return target.model_dump(exclude_none=True)


class FinalRace(BaseModel):
    """Найти заключительный этап сезона по календарю."""
    model_config = ConfigDict(extra="forbid", strict=True)
    season: Literal[2025, 2026]

    def run(self):
        race = max(main.standings(self.season)["calendar"], key=lambda r: r["round"])
        return {key: race[key] for key in ("round", "name", "date")}


class RaceResult(BaseModel):
    """Найти результат гонки по номеру этапа из календаря и месту на финише."""
    model_config = ConfigDict(extra="forbid", strict=True)
    season: Literal[2025, 2026]
    round: int = Field(ge=1, le=50)
    position: int = Field(ge=1, le=30)

    def run(self):
        sessions = main.race_details(self.season, self.round)["sessions"]
        for session in sessions:
            if session["code"] == "R":
                for row in session["rows"]:
                    if row["position"] == str(self.position):
                        return {key: row[key] for key in ("driver", "team", "position", "grid")}
        raise HTTPException(404, "Нет результата")


class DriverPair(BaseModel):
    """Сравнить очки, победы и подиумы двух пилотов за сезон по трёхбуквенным кодам."""
    model_config = ConfigDict(extra="forbid", strict=True)
    season: Literal[2025, 2026]
    left: str = Field(pattern="^[A-Z]{3}$")
    right: str = Field(pattern="^[A-Z]{3}$")

    def drivers(self):
        index = {d["code"]: d for d in main.standings(self.season)["drivers"]}
        if self.left == self.right or not {self.left, self.right} <= index.keys():
            raise HTTPException(422, "Проверьте пилотов")
        return index[self.left], index[self.right]

    def run(self):
        a, b = self.drivers()
        return dict(drivers=[{k:d[k] for k in ("name","points","wins","podiums","position")} for d in (a,b)],
                    gap=abs(a["points"]-b["points"]))


class CompareLaps(DriverPair):
    """Сравнить время, секторы и стратегию двух пилотов по кодам на выбранных кругах гонки."""
    round: int = Field(ge=1, le=50)
    leftLap: int = Field(ge=1, le=200)
    rightLap: int = Field(ge=1, le=200)

    def run(self):
        a, b = self.drivers()
        plan = main.LapPair(**(self.model_dump() | dict(left=a["id"], right=b["id"], focus="strategy")))
        return insights.race_facts(main.DATA, plan, main.standings(self.season))


class SearchRules(BaseModel):
    """Поиск по регламенту FIA 2026. Передай вопрос о правилах или точный номер статьи."""
    model_config = ConfigDict(extra="forbid", strict=True)
    season: Literal[2026]
    query: str = Field(min_length=1, max_length=400)

    def run(self):
        return regulations.search(self.query, self.season)


class SaveComparison(DriverPair):
    """Предложить сохранение пары пилотов с выбранными этапом и кругами. Требуется подтверждение."""


class UpdateComparison(DriverPair):
    """Предложить замену выбранного сравнения. Передай итоговую пару пилотов."""


REGISTRY = {"find_final_race": FinalRace, "filter_results": RaceResult, "search_rules": SearchRules,
            "save_comparison":SaveComparison, "update_comparison":UpdateComparison,
            "compare_drivers": DriverPair, "compare_laps": CompareLaps}
TOOLS = [{"type": "function", "function": {
    "name": name, "description": schema.__doc__, "parameters": schema.model_json_schema()
}} for name, schema in REGISTRY.items()]


def execute(call, trace_id, check=None):
    started = monotonic()
    name = "unknown"
    error = "invalid_arguments"
    try:
        function = call["function"]
        schema = REGISTRY[function["name"]]
        name = function["name"]
        args = schema.model_validate_json(function["arguments"])
        if check:
            proposal = check(args)
            if proposal is not None:
                error = None
                return proposal
        if isinstance(args, SaveComparison | UpdateComparison):
            raise ValueError("Требуется авторизованный запрос")
        error = "unavailable"
        result = args.run()
        error = None
        return result
    finally:
        metrics.record(trace_id, name, None, started, kind="tool", error=error)


ROUND_PATTERN = r"(?:этап\w*|round)\s*№?\s*(\d{1,2})\b|\b(\d{1,2})[- ]*(?:й|м|го)?\s*этап"
RACE_NAMES = {
    "yas_marina":"Абу-Даби", "albert_park":"Мельбурн", "shanghai":"Шанхай",
    "suzuka":"Судзука", "bahrain":"Сахир", "jeddah":"Джидда", "miami":"Майами",
    "imola":"Имола", "monaco":"Монако", "catalunya":"Барселона", "villeneuve":"Монреаль",
    "red_bull_ring":"Шпильберг", "silverstone":"Сильверстоун", "spa":"Спа",
    "hungaroring":"Будапешт", "zandvoort":"Зандворт", "monza":"Монца",
    "madring":"Мадрид", "baku":"Баку", "sepang":"Сепанг", "marina_bay":"Сингапур",
    "americas":"Остин", "rodriguez":"Мехико", "interlagos":"Сан-Паулу",
    "vegas":"Лас-Вегас", "losail":"Лусаил",
}


def answer(request):
    trace_id = uuid4().hex
    ru = request.lang == "ru"
    steps = []
    text = " ".join(filter(None, (request.previous, request.question))).lower()
    context = request.model_dump(exclude={"public","question","previous","lang","target"}, exclude_none=True)
    season = request.season
    years = re.findall(r"\b(?:19|20)\d\d\b", text)
    if years:
        season = int(years[-1])

    def reply(status, message):
        return dict(status=status, answer=message, steps=steps, traceId=trace_id)

    rules = regulations.is_rules(text)
    update = bool(re.search(r"\b(замени|измени|обнови|поменяй|replace|update|change)\b", request.question, re.I))
    save = bool(re.search(r"\b(сохрани|сохранить|запомни|добавь|save|remember)\b", request.question, re.I))
    if update and not request.target:
        return reply("clarify","Выберите сравнение в «Моих сравнениях»." if ru else
                     "Select a comparison in My comparisons.")
    unavailable = ("В индексе FIA только редакции 2026 года. Для другого сезона подтверждённого ответа нет."
                   if ru else "Only 2026 FIA regulations are indexed. I cannot verify other seasons.")
    if rules and (season != 2026 or set(years) - {"2026"}):
        return reply("error", unavailable)
    if season not in main.seasons():
        return reply("clarify", "Выберите сезон 2025 или 2026." if ru else "Choose 2025 or 2026.")
    drivers = main.standings(season)["drivers"]
    mentioned = []
    for d in drivers:
        surname = d["name"].split()[-1]
        local = insights.SURNAMES.get(surname, surname).lower()
        if (surname.lower() in text or local in text or
                re.search(rf"\b{re.escape(d['code'].lower())}\b", text)):
            mentioned.append(d["code"])
    pair = mentioned if len(mentioned) >= 2 or not set(mentioned) <= set(request.drivers) else request.drivers
    if update and request.target:
        new = set(mentioned) - set(request.drivers)
        old = set(mentioned) & set(request.drivers)
        if len(new) == len(old) == 1:
            pair = [next(iter(new)) if code in old else code for code in request.drivers]
    final = bool(re.search(r"финальн|заключительн|\bfinal\b|последн\w* (?:гонк|этап|гран)|last (?:race|round)", text))
    race = None if final or season != request.season else request.round
    explicit = re.findall(ROUND_PATTERN, text)
    if explicit and not final:
        race = int("".join(explicit[-1]))
    for r in main.standings(season)["calendar"]:
        names = [r["city"], r["name"], RACE_NAMES.get(r["circuit"])]
        if not final and not explicit and any(re.search(rf"\b{re.escape(n.lower())}\b", text) for n in names if n):
            race = r["round"]
    lap_question = not rules and re.search(r"круг|телеметр|стратег|\blaps?\b|strateg|telemetry", text)
    requested_laps = [int(x) for x in re.findall(r"\b\d{1,3}\b", re.sub(ROUND_PATTERN, "", text))]
    selected = requested_laps or request.laps
    prompt = ("Укажите этап, двух пилотов и номер круга. Например: «Этап 23, Антонелли и Ферстаппен, круг 36»."
              if ru else "Specify the round, two drivers and lap, e.g. “Round 23, ANT and VER, lap 36”.")
    if lap_question:
        missing = []
        if not (race or final):
            missing.append("этап" if ru else "round")
        if len(pair) != 2:
            missing.append("двух пилотов" if ru else "two drivers")
        if not 1 <= len(selected) <= 2:
            missing.append("номер круга" if ru else "lap number")
        if missing:
            return reply("clarify", ("Уточните: " if ru else "Please specify: ") + ", ".join(missing) + ".")
    context.update(season=season, round=race, drivers=pair, laps=selected if lap_question or save or update else [])
    roster = {d["code"]: insights.SURNAMES.get(d["name"].split()[-1], d["name"]) if ru else d["name"]
              for d in drivers}
    system = insights.voice(request.lang) + (
        "Отвечай только о сезонах Формулы-1 с помощью доступных инструментов. Один вызов за шаг. "
        "Сначала найди финальный этап, если о нём спрашивают, затем используй его номер. "
        "Для общего круга укажи одинаковые номера у обоих пилотов. "
        "При явной просьбе сохранить сравнение вызови save_comparison; при изменении — update_comparison. "
        "Передай пару из контекста. Не утверждай, что запись уже выполнена. "
        "Вопрос важнее контекста страницы. Не угадывай параметры, запрашивай уточнение. "
        "После получения нужных данных ответь до 70 слов, без пересказа инструкций. "
        "По вопросам регламента вызови search_rules с исходным вопросом. Опирайся только на полученные "
        "выдержки FIA, приведи номер статьи латиницей. Не выдумывай примеры, ссылки и наказания. "
        "Если ответа в выдержках нет, скажи об этом. Не путай число составов с числом остановок. "
        "Для сравнения кругов дай только короткий качественный комментарий без цифр: расчёт показан отдельно. "
        "Коды пилотов: " + json.dumps(roster, ensure_ascii=False))
    messages = [{"role":"system","content":system}, {"role":"user","content":json.dumps(
        dict(context=context, previous=request.previous, question=request.question), ensure_ascii=False)}]

    def check(args):
        if rules and not isinstance(args, SearchRules):
            raise ValueError()
        if isinstance(args, SearchRules):
            if season != 2026 or set(years) - {"2026"}:
                raise ValueError()
            if regulations.ARTICLE.search(text):
                args.query = text
        if args.season != season or (hasattr(args,"round") and args.round != race):
            raise ValueError()
        if isinstance(args, FinalRace) and not final:
            raise ValueError()
        if isinstance(args, DriverPair) and {args.left,args.right} != set(pair):
            raise ValueError()
        if isinstance(args, (SaveComparison,UpdateComparison)):
            editing = isinstance(args,UpdateComparison)
            if editing != update or not (save or update) or (final and not race):
                raise ValueError()
            laps = selected*2 if len(selected)==1 else selected
            return main.propose_comparison(main.Comparison(
                season=season, view=request.view, round=race, drivers=pair, laps=laps,
                target=request.target if editing else None))
        if lap_question and not isinstance(args, (CompareLaps, FinalRace)):
            raise ValueError()
        if isinstance(args, CompareLaps):
            if not lap_question or {args.leftLap,args.rightLap} != set(selected):
                raise ValueError()
            if not requested_laps and dict(zip(request.drivers, request.laps)) != {
                    args.left:args.leftLap, args.right:args.rightLap}:
                raise ValueError()

    for step in range(3):
        try:
            message = main.completion(main.reserve_call(), messages, "assistant", trace_id, tools=TOOLS)
        except HTTPException as error:
            if not steps:
                raise
            return reply("error", ("Исчерпан лимит обращений." if ru else "Request limit reached.")
                         if error.status_code == 429 else
                         ("GigaChat не ответил. Выше — проверенные данные." if ru else
                          "GigaChat did not respond. Verified data is shown above."))
        calls = message.get("tool_calls")
        if not calls:
            content = message["content"].strip()
            if not steps:
                return reply("clarify", content if content.endswith("?") else
                             ("Могу сравнить пилотов и круги или найти результат гонки. Уточните вопрос."
                              if ru else "I can compare drivers or laps and look up race results. Please clarify."))
            if lap_question and steps[-1]["tool"] != "compare_laps":
                return reply("clarify", prompt)
            if steps[-1]["tool"] == "search_rules":
                sources = steps[-1]["sources"]
                if not regulations.valid_citations(content, sources):
                    return reply("error", "Не могу подтвердить ответ по найденным статьям. См. оригиналы FIA."
                                 if ru else "Cannot verify the answer against these articles. See the FIA excerpts.")
                # A valid citation alone cannot distinguish two compounds from two stops.
                if (sources[0]["ref"] == "B6.3.6"
                        and re.search(r"\b(?:два|двух|двумя|two|2)[ -]+(?:пит[ -]?стоп|pit[ -]?stop)", text)
                        and re.search(r"обязател|требу|нужн|mandatory|required|require|must|need", text)):
                    content = "B6.3.6: " + (insights.RULES["B6.3.6"] if ru else
                        "This article does not require two pit stops. Unless intermediate or wet tyres "
                        "are used, drivers must use at least two different dry compounds, including "
                        "at least one mandatory race compound.")
            if steps[-1]["tool"] == "compare_laps" and any(c.isdigit() for c in content):
                content = ""
            return reply("ok", content)
        if step == 2 or not isinstance(calls, list) or len(calls) != 1:
            break
        call = calls[0]
        try:
            if not isinstance(call["id"], str):
                raise ValueError()
            result = execute(call, trace_id, check)
            args = REGISTRY[call["function"]["name"]].model_validate_json(call["function"]["arguments"])
        except (ValueError, LookupError, TypeError):
            if rules:
                return reply("clarify", "Уточните номер статьи FIA." if ru else "Please specify the FIA article.")
            return reply("clarify", prompt if lap_question else
                         ("Уточните сезон, этап и пилотов." if ru else "Please specify the season, round and drivers."))
        except HTTPException as error:
            tool = call["function"]["name"]
            steps.append(dict(tool=tool, error=True))
            if tool == "search_rules":
                return reply("error", "Индекс FIA недоступен." if ru else "FIA index unavailable.")
            if error.status_code == 503:
                return reply("error", "OpenF1 недоступен. Не удалось сравнить круги." if ru else
                             "OpenF1 is unavailable. Could not compare laps.")
            return reply("error", "Нет данных для этого запроса. Проверьте этап и участников." if ru else
                         "No data for this selection. Check the round and drivers.")
        name = call["function"]["name"]
        if name in ("save_comparison","update_comparison"):
            steps.append(dict(tool=name,proposal=result))
            return reply("ok","Проверьте изменения. Подтверждение действует 10 минут." if ru else
                         "Review the changes. Confirmation expires in 10 minutes.")
        if name == "find_final_race":
            race = result["round"]
        if name == "search_rules":
            if not result:
                return reply("clarify", "Статья не найдена. Уточните термин или номер пункта FIA." if ru else
                             "No matching article. Please specify an FIA term or article number.")
            steps.append(dict(tool=name, sources=result, navigation=navigation(args, result)))
            messages.extend([{"role":"assistant","content":message.get("content") or "", "tool_calls":calls},
                             {"role":"tool","tool_call_id":call["id"],
                              "content":json.dumps(regulations.excerpts(result), ensure_ascii=False)}])
            continue
        if name == "compare_laps":
            evidence = insights.lap_summary(result, request.lang)
        elif name == "compare_drivers":
            evidence = "\n".join(f"{roster[d['code']]}: {d['points']:g} " + ("очк." if ru else "pts")
                                 for d in drivers if d["code"] in pair)
        elif name == "filter_results":
            driver = insights.SURNAMES.get(result["driver"], result["driver"]) if ru else result["driver"]
            evidence = f"{driver} · {result['team']} · " + (f"старт {result['grid']}, финиш {result['position']}"
                       if ru else f"grid {result['grid']}, finish {result['position']}")
        else:
            row = next(r for r in main.standings(season)["calendar"] if r["round"] == race)
            title = RACE_NAMES.get(row["circuit"], result["name"]) if ru else result["name"]
            evidence = f"{season} · №{race} · {title}"
        steps.append(dict(tool=name, evidence=evidence, navigation=navigation(args, result)))
        value = evidence if name == "compare_laps" else json.dumps(insights.readable(result), ensure_ascii=False)
        messages.extend([{"role":"assistant","content":message.get("content") or "", "tool_calls":calls},
                         {"role":"tool","tool_call_id":call["id"], "content":value}])
    return reply("error", "Достигнут лимит шагов. Задайте более узкий вопрос." if ru else
                 "Step limit reached. Please narrow your question.")


def probe(key, limit, clarify=False):
    trace_id = uuid4().hex
    print("trace:", trace_id)
    messages = [
        {"role": "system", "content": insights.voice("ru") + "Проверяй факты инструментами, по одному за шаг. "
         "Если пользователь не указал год сезона, не вызывай инструменты, "
         "спроси только: «Какой сезон вас интересует?». Не выбирай год по умолчанию. "
         "Не угадывай номер этапа. Если данных недостаточно, задай уточняющий вопрос. Ответь кратко."},
        {"role": "user", "content": "Кто выиграл финальную гонку Формулы-1?" if clarify else
         "Кто выиграл финальную гонку Формулы-1 сезона 2026 и с какой позиции стартовал?"},
    ]
    for step in range(limit):
        message = main.completion(key, messages, "agent_probe", trace_id, tools=TOOLS)
        calls = message.get("tool_calls")
        if not calls:
            print(message["content"])
            return
        if clarify:
            raise SystemExit("Вместо уточнения модель запросила инструмент")
        if len(calls) != 1 or step + 1 == limit:
            raise SystemExit("Остановка: число инструментов или лимит шагов")
        call = calls[0]
        result = execute(call, trace_id)
        print(call["function"], "=>", result)
        messages.extend([{"role": "assistant", "content": message.get("content") or "", "tool_calls": calls},
                         {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)}])
    raise SystemExit("Лимит шагов")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--limit", type=int, choices=range(1, 6), required=True)
    parser.add_argument("--clarify", action="store_true", help="Проверить вопрос без сезона")
    args = parser.parse_args()
    key = dotenv_values(args.key_file, interpolate=False, encoding="utf-8-sig").get("GIGACHAT4_API_KEY")
    if not key:
        parser.error("Нужен серверный ключ")
    try:
        probe(key, args.limit, args.clarify)
    except (HTTPException, ValidationError, LookupError, TypeError) as exc:
        raise SystemExit(f"Остановка: {type(exc).__name__}. Проверьте журнал метрик.") from None
