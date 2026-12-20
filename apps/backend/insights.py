"""Проверяемые входные данные GigaChat: справочник FIA и выбранные круги."""
from statistics import median
from fastapi import HTTPException

from . import telemetry


RULES = {
    "C2.3.3": "Максимальная колёсная база в 2026 году — 3400 мм, в 2025 году — 3600 мм.",
    "C16.1.2": "Требуется топливо Advanced Sustainable из сертифицированных компонентов. Это не отсутствие выбросов.",
    "C5.2.3–6": "Предел потока энергии топлива 3000 МДж/ч. На низких оборотах и при частичной нагрузке есть дополнительные ограничения.",
    "A2.2": "При полной шкале гонки первые десять получают 25,18,15,12,10,8,6,4,2,1. "
            "В спринте первая восьмёрка получает от 8 до 1. Очки идут и пилоту, и команде. "
            "Бонуса за лучший круг нет. Для полной шкалы нужно от 75% дистанции гонки или от 50% спринта "
            "и минимум два последовательных полных круга лидера без SC и VSC.",
    "B2.1–B2.3": "В спринтерский уикенд обычно в пятницу FP1 и SQ1–SQ3 (12,10,8 минут), "
                 "в субботу спринт около 100 км без обязательной смены шин и квалификация Гран-при, "
                 "в воскресенье гонка. Результат спринта не определяет стартовую решётку Гран-при.",
    "B2.4.2": "При 22 машинах после Q1 (18 минут) и Q2 (15 минут) выбывают по шесть, "
              "в Q3 (13 минут) участвуют десять. Время между сегментами не переносится.",
    "B6.3.6": "В гонке без использования промежуточных или дождевых шин пилоту нужны минимум два "
              "разных состава сликов, включая минимум один обязательный гоночный. Это не требование двух пит-стопов.",
    "B7.1–B7.2": "Straight Mode меняет положение элементов крыльев в разрешённых зонах независимо от отставания. "
                 "Overtake меняет предел электрической мощности. В гонке учитывается отставание на линии детекции "
                 "и разрешение электроники; при SC или Low Grip Overtake отключён.",
    "B7.2.1": "Минимум за четыре недели до этапа FIA сообщает участникам ограничения рекуперации, мощности, "
              "особые участки, порог отставания и линии детекции и активации. Возможны исключительные изменения. "
              "Эти параметры не раскрывают стратегию расходования энергии команды.",
    "C5.2.7–10": "Абсолютный предел электрической мощности ERS-K — 350 кВт. При 330 км/ч базовый потолок "
                 "150 кВт без Overtake, 350 кВт с Overtake, без специальных ограничений. "
                 "Допустимый перепад запаса энергии — 4 МДж. Базовый предел рекуперации 8,5 МДж за круг "
                 "может меняться по этапу, сессии и режиму. Это не ёмкость батареи.",
}
RELATED = {
    "C2.3.3": ["B7.1–B7.2", "C5.2.7–10", "B2.4.2"],
    "C16.1.2": ["C5.2.3–6"],
    "B2.1–B2.3": ["A2.2"],
    "B7.2.1": ["B7.1–B7.2", "C5.2.7–10"],
    "C5.2.7–10": ["B7.2.1"],
}


def rule_facts(ref):
    if ref not in RULES:
        raise HTTPException(422, "Выберите статью из справочника")
    return dict(topic=ref, year=2026, rules={k: RULES[k] for k in [ref, *RELATED.get(ref, [])]})


def lap_facts(root, plan, driver, n):
    args = root, plan.season, plan.round, driver["id"]
    data = telemetry.pace(*args)
    lap = next((row for row in data["laps"] if row["n"] == n), None)
    if not lap:
        raise HTTPException(404, "Выбранный круг не найден")
    stint = next((s for s in data["stints"] if s["first"] <= n <= s["last"]), None)
    age = n-stint["first"]+stint["age"] if stint and stint["age"] is not None else None
    result = dict(name=driver["name"], lap=n, seconds=lap["seconds"], sectors=lap["sectors"],
                  averageKmh=round(data["length"]*3.6/lap["seconds"], 2), trapKmh=lap["trap"],
                  pitOut=lap["out"], pitIn=any(p["n"] == n for p in data["pits"]),
                  compound=stint["tyre"] if stint else None, estimatedAgeBeforeLap=age,
                  stints=data["stints"], pits=data["pits"])
    if plan.sensors:
        key, car, (length, _) = telemetry.entry(*args)
        samples = telemetry.trace(key, car, n, length)
        result["sensors"] = dict(peakKmh=max(s[1] for s in samples), minimumKmh=min(s[1] for s in samples))
        for field, column, active in (("fullThrottleSamplePct", 2, lambda x: 98 <= x <= 100),
                                      ("brakeSamplePct", 3, bool)):
            values = [s[column] for s in samples if s[column] is not None]
            if values:
                result["sensors"][field] = round(100*sum(map(active, values))/len(values), 1)
    return result, data


def paired_pace(laps, sources):
    """Сравниваем одни и те же номера кругов на выбранных комплектах шин."""
    n = laps[0]["lap"]
    if n != laps[1]["lap"]:
        return None
    times = []
    for selected, data in zip(laps, sources):
        stint = next((s for s in data["stints"] if s["first"] <= n <= s["last"]), None)
        if not stint:
            return None
        pits = {p["n"] for p in data["pits"]}
        times.append({r["n"]: r["seconds"] for r in data["laps"]
                      if abs(r["n"] - n) <= 3 and stint["first"] <= r["n"] <= stint["last"]
                      and r["n"] > 1 and not r["out"] and r["n"] not in pits})
    numbers = sorted(times[0].keys() & times[1].keys())
    if len(numbers) < 3:
        return None
    differences = [round(times[0][i] - times[1][i], 3) for i in numbers]
    delta = median(differences)
    return dict(numbers=numbers, faster=laps[int(delta > 0)]["name"] if delta else None,
                medianGap=abs(delta), winsByDriver=[sum(d < 0 for d in differences),
                                                   sum(d > 0 for d in differences)])


def ghost_comment(text, sector, lang):
    """Допустимы обозначение ключевого сектора и проверенный выигрыш в нём."""
    import re
    if re.search(r"\b(?:different[_ ]?laps|true|false|null|pit(?:In|Out)?\b[\"'`\s]*[:=])", text, re.I):
        return ""
    expected = f"{max(sector['gains']):.3f}"
    unit = r"(?:секунд(?:а|ы|у)?|с)" if lang == "ru" else r"(?:seconds?|s)"
    pattern = r"(?<![\w.,+−-])" + re.escape(expected).replace(r"\.", "[.,]") + r"\s+" + unit + r"\b"
    remainder = re.sub(rf"\bS{sector['sector']}\b", "", text, flags=re.I)
    if any(c.isdigit() for c in re.sub(pattern, "", remainder)):
        return ""
    text = text.strip()
    return text.replace(expected, expected.replace(".", ",")) if lang == "ru" else text


def ghost_summary(sector, lang):
    ru = lang == "ru"
    def seconds(value):
        return f"{value:.3f}".replace(".", ",") + " с" if ru else f"{value:.3f} s"
    winner, other = sector["winner"], sector["other"]
    if ru:
        winner = SURNAMES.get(winner.split()[-1], winner)
    gain, gap = seconds(max(sector["gains"])), seconds(sector["gap"])
    key = sector["sector"]
    text = (f"{winner} быстрее на {gap} за круг. Самый большой выигрыш — {gain} на S{key}."
            if ru else f"{winner} beat {other} by {gap}. Biggest gain: {gain} in S{key}.")
    for i, delta in enumerate(sector["gains"], 1):
        if delta < 0:
            loss = seconds(-delta)
            text += f" На S{i} потерял {loss}." if ru else f" Lost {loss} in S{i}."
    if sector["differentLaps"]:
        text += " Сравниваются разные круги." if ru else " The lap numbers differ."
    if sector["pit"]:
        text += " Пит-стоп мог повлиять на время." if ru else " A pit stop may have affected timing."
    return text


def ghost_sector(facts):
    """Максимальный выигрыш победителя круга, по протоколу, без оценок GPS."""
    a, b = facts["laps"]
    if a["seconds"] == b["seconds"]:
        raise HTTPException(422, "Одинаковое время круга")
    winner, other = sorted([a, b], key=lambda row: row["seconds"])
    if any(not s or s <= 0 for row in (a, b) for s in row["sectors"]):
        raise HTTPException(422, "Нет полного протокола секторов")
    gains = [round(y-x, 3) for x, y in zip(winner["sectors"], other["sectors"])]
    if max(gains) <= 0:
        raise HTTPException(422, "Нет подтверждённого выигрыша в секторе")
    return dict(winner=winner["name"], other=other["name"], sector=gains.index(max(gains))+1,
                gains=gains, gap=round(other["seconds"]-winner["seconds"], 3),
                differentLaps=a["lap"] != b["lap"],
                pit=any(row["pitIn"] or row["pitOut"] for row in (a, b)))


def race_facts(root, plan, season):
    drivers = {d["id"]:d for d in season["drivers"]}
    race = next((r for r in season["calendar"] if r["round"] == plan.round), None)
    if not race or plan.left == plan.right or not {plan.left, plan.right} <= drivers.keys():
        raise HTTPException(422, "Проверьте этап и выбранную пару")
    a, first = lap_facts(root, plan, drivers[plan.left], plan.leftLap)
    b, second = lap_facts(root, plan, drivers[plan.right], plan.rightLap)
    gaps = {}
    for label, x, y in zip(("S1", "S2", "S3", "lap"), [*a["sectors"], a["seconds"]],
                           [*b["sectors"], b["seconds"]]):
        if x is not None and y is not None:
            gaps[label] = dict(faster=None if x == y else (a if x < y else b)["name"],
                               seconds=round(abs(x-y), 3))
    rules = {k:RULES[k] for k in ("B6.3.6", "B7.2.1")} if plan.season == 2026 else {}
    return dict(year=plan.season, race=race["name"], laps=[a,b], gaps=gaps, rules=rules,
                focus=plan.focus, pairedPace=paired_pace([a,b], [first,second]))


STYLE = (
    "Говори как гоночный инженер, который объясняет происходящее болельщику у экрана. "
    "Сначала прямой ответ, затем конкретные цифры и что они значат. Пиши короткими абзацами, "
    "без Markdown, канцелярита и общих похвал. Не показывай код, имена полей, функций, "
    "служебные значения и названия инструментов. Термины объясняй при первом упоминании. "
    "Не выдавай предположения за факты. Не заполняй пробелы в данных догадками. ")


def voice(lang):
    return STYLE + ("Respond entirely in natural English. " if lang == "en" else
                    "Пиши по-русски. Имена пилотов и названия гонок пиши кириллицей. "
                    "Переводи названия шин и режимов на русский. Сохраняй номера статей, "
                    "названия источников и общепринятые обозначения FIA. ")


LABELS = {
    "year":"сезон", "drivers":"пилоты", "name":"имя", "position":"место", "team":"команда",
    "points":"очки", "wins":"победы", "podiums":"подиумы", "gap":"итоговая разница в очках",
    "peakGap":"наибольшая разница в очках", "peakRound":"номер этапа максимального разрыва",
    "peakRace":"этап максимального разрыва", "shrank":"разрыв хотя бы раз уменьшался",
    "swing":"наибольшая разница набранных очков за уикенд", "race":"Гран-при",
    "earned":"очки за уикенд", "topic":"статья", "rules":"справка FIA", "excerpts":"оригиналы FIA",
    "stories":"публикации", "source":"источник", "date":"дата", "title":"заголовок", "excerpt":"анонс",
    "laps":"выбранные круги", "lap":"круг", "seconds":"секунды", "sectors":"секторы 1–3, с",
    "averageKmh":"средняя скорость, км/ч", "trapKmh":"скорость в точке замера, км/ч",
    "pitIn":"заезд в боксы", "pitOut":"выезд из боксов", "compound":"состав шин",
    "estimatedAgeBeforeLap":"примерный пробег шин к началу круга, кр.", "stints":"отрезки на шинах",
    "first":"с круга", "last":"по круг", "tyre":"шины", "age":"начальный пробег, кр.",
    "pits":"заезды в боксы за гонку", "n":"круг", "lane":"проезд по пит-лейну, с",
    "stop":"неподвижная остановка, с", "sensors":"датчики", "peakKmh":"максимум, км/ч",
    "minimumKmh":"минимум, км/ч", "fullThrottleSamplePct":"доля замеров с газом 98–100%, %",
    "brakeSamplePct":"доля замеров с торможением, %", "gaps":"разница во времени",
    "faster":"быстрее", "pairedPace":"темп на общих кругах на тех же комплектах без заездов и выездов",
    "numbers":"номера учтённых кругов", "medianGap":"медиана разницы за круг, с",
    "winsByDriver":"число более быстрых кругов в порядке пилотов",
    "S1":"первый сектор", "S2":"второй сектор", "S3":"третий сектор",
}
TYRES = {"SOFT":"мягкие", "MEDIUM":"средние", "HARD":"жёсткие",
         "INTERMEDIATE":"промежуточные", "WET":"дождевые", "UNKNOWN":"нет данных"}
SURNAMES = {
    "Albon":"Албон", "Antonelli":"Антонелли", "Lindblad":"Линдблад", "Sainz":"Сайнс",
    "Leclerc":"Леклер", "Ocon":"Окон", "Alonso":"Алонсо", "Colapinto":"Колапинто",
    "Bortoleto":"Бортолето", "Russell":"Расселл", "Hadjar":"Аджар", "Doohan":"Дуэн",
    "Stroll":"Стролл", "Norris":"Норрис", "Hamilton":"Хэмилтон", "Lawson":"Лоусон",
    "Verstappen":"Ферстаппен", "Hülkenberg":"Хюлькенберг", "Bearman":"Берман",
    "Piastri":"Пиастри", "Gasly":"Гасли", "Camara":"Камара", "Hirakawa":"Хиракава",
    "Pérez":"Перес", "Bottas":"Боттас", "Tsunoda":"Цунода",
}


def lap_summary(facts, lang):
    """Числа и их принадлежность пилотам не зависят от генерации."""
    ru = lang == "ru"

    def name(full):
        surname = full.split()[-1]
        return SURNAMES.get(surname, surname) if ru else surname

    def seconds(n):
        return f"{n:.3f} с".replace(".", ",") if ru else f"{n:.3f} s"

    a, b = facts["laps"]
    gap = facts["gaps"]["lap"]
    lines = []
    if a["lap"] != b["lap"]:
        lines.append("Сравниваются разные круги." if ru else "Different laps are being compared.")
    if gap["faster"]:
        leader = name(gap["faster"])
        delta = seconds(gap["seconds"])
        lines.append(f"{leader} быстрее на {delta}." if ru else f"{leader} was faster by {delta}.")
        sectors = [(v["seconds"], k[1]) for k,v in facts["gaps"].items()
                   if k.startswith("S") and v["faster"] == gap["faster"]]
        if sectors:
            gain, sector = max(sectors)
            lines.append(f"В секторе {sector} выигрыш составил {seconds(gain)}." if ru else
                         f"The gain in sector {sector} was {seconds(gain)}.")
    else:
        lines.append("Время совпало." if ru else "The lap times were equal.")
    for row in (a, b):
        label = "круг" if ru else "lap"
        detail = [f"{name(row['name'])}: {label} {row['lap']} — {seconds(row['seconds'])}"]
        if row["pitIn"]:
            detail.append("заезд в боксы" if ru else "pit entry")
        if row["pitOut"]:
            detail.append("выезд из боксов" if ru else "pit exit")
        if facts["focus"] == "strategy":
            age = row["estimatedAgeBeforeLap"]
            if age is not None:
                detail.append(f"пробег шин перед кругом ≈ {age} кр." if ru else
                              f"tyre age before lap ≈ {age} {'lap' if age == 1 else 'laps'}")
            stints = [f"{TYRES.get(s['tyre'], '—') if ru else s['tyre'] or '—'} ({s['first']}–{s['last']})"
                      for s in row["stints"]]
            if stints:
                detail.append(" → ".join(stints))
            stops = sorted(p["n"] for p in row["pits"] if p["n"] is not None)
            if stops:
                detail.append(("заезды в боксы: " if ru else "pit entries: ") + ", ".join(map(str, stops)))
        else:
            speed, trap = row["averageKmh"], row["trapKmh"]
            detail.append(f"средняя скорость {str(speed).replace('.', ',')} км/ч" if ru else f"average {speed} km/h")
            if trap is not None:
                detail.append(f"в точке замера {trap} км/ч" if ru else f"speed trap {trap} km/h")
        lines.append("; ".join(detail) + ".")
    if facts["focus"] == "strategy" and a["lap"] == b["lap"]:
        starts = [next((s["first"] for s in row["stints"] if s["first"] <= row["lap"] <= s["last"]), None)
                  for row in (a, b)]
        if None not in starts and starts[0] != starts[1]:
            earlier, later = (a,b) if starts[0] < starts[1] else (b,a)
            first, last = sorted(starts)
            lines.append(f"{name(earlier['name'])} начал этот отрезок раньше — на круге {first}, "
                         f"а {name(later['name'])} — на круге {last}." if ru else
                         f"{name(earlier['name'])} started this stint earlier, on lap {first}; "
                         f"{name(later['name'])} started on lap {last}.")
    pace = facts["pairedPace"]
    if pace:
        numbers = ", ".join(map(str, pace["numbers"]))
        counts = ", ".join(f"{name(row['name'])} — {wins}" for row, wins in
                           zip((a, b), pace["winsByDriver"]))
        lines.append(f"Круги {numbers}. Сколько раз каждый был быстрее: {counts}." if ru else
                     f"Laps {numbers}. Faster lap counts: {counts}.")
    return "\n".join(lines)


def readable(value):
    """Подписи для модели отделены от стабильного контракта веба и Android."""
    if isinstance(value, dict):
        return {LABELS.get(k, k): TYRES.get(v, v) if k in ("tyre", "compound") and v else readable(v)
                for k, v in value.items() if k not in ("id", "code", "teamId", "history", "lang", "translate", "focus")}
    if isinstance(value, list):
        return [readable(item) for item in value]
    if isinstance(value, bool):
        return "да" if value else "нет"
    return "нет данных" if value is None else value


def prompt(facts):
    common = ("Только переданные факты. Справка FIA на конец сезона 2026 — не полный регламент. "
              "Называй только переданные номера статей. Не выдумывай цитаты или штрафы. ")
    if "topic" in facts:
        return common + ("Обязательно укажи номер статьи латиницей из оригинала FIA. Ссылайся только на статьи "
                         "из оригиналов, не на связанные статьи из справочника. Если сведений мало, скажи об этом. "
                         "Объясни новичку выбранную статью простыми словами. Дай один явно условный пример "
                         "и объясни частую ошибку. Не более 90 слов.")
    focus = ("Объясни компромисс между ранней и поздней сменой шин с учётом их пробега. "
             "Не утверждай, что пробег доказывает износ или объясняет результат. "
             if facts["focus"] == "strategy" else
             "Объясни, почему скорость в одной точке не определяет время круга. "
             "Если есть датчики, поясни, что доля замеров с полным газом не равна доле времени. ")
    return ("Под таблицей с результатами нужен только короткий инженерный комментарий. "
            "Два предложения без цифр, имён, перечисления результатов и пересказа инструкций. "
            "Не обсуждай регламент, порядок остановок или победителя. " + focus)
