"""Обновление данных чемпионата из публичного API Jolpica, Python 3.11+."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "https://api.jolpi.ca/ergast/f1"
DATA = Path(__file__).resolve().parent / "data"


def pages(season, resource):
    offset = 0
    while True:
        url = f"{BASE}/{season}{resource}.json?limit=100&offset={offset}"
        sleep(0.5)
        request = Request(url, headers={"User-Agent": "F1Insight/0.1.0"})
        for attempt in range(3):
            try:
                with urlopen(request, timeout=30) as response:
                    data = json.load(response)["MRData"]
                break
            except HTTPError as exc:
                delay = exc.headers.get("Retry-After", str(10 * (attempt + 1)))
                if (exc.code not in (429, 502, 503, 504) or attempt == 2
                        or not delay.isdecimal() or int(delay) > 60):
                    raise
                sleep(int(delay) + 1)
        if int(data["offset"]) != offset:
            raise ValueError(f"Неверное смещение: {url}")
        yield data
        offset += int(data["limit"])
        if offset >= int(data["total"]):
            return


def standings(season, kind):
    page = next(pages(season, f"/{kind.lower()}standings"))
    table, = page["StandingsTable"]["StandingsLists"]
    rows = table[kind + "Standings"]
    if int(table["season"]) != season or not rows or len(rows) != int(page["total"]):
        raise ValueError("Неполная таблица зачёта")
    return int(table["round"]), rows


def sessions(season, resource, key, races):
    count = 0
    seen = set()
    for page in pages(season, "/" + resource):
        for race in page["RaceTable"]["Races"]:
            number = int(race["round"])
            target = races[number]
            if int(race["season"]) != season or target["date"] != race["date"]:
                raise ValueError(f"Этап {number} не совпадает с календарём")
            for entry in race[key]:
                identity = number, entry["Driver"]["driverId"]
                if identity in seen:
                    raise ValueError(f"Повтор результата {identity}")
                seen.add(identity)
                target.setdefault(key, []).append(entry)
                count += 1
    if count != int(page["total"]):
        raise ValueError(f"Неполные результаты: {resource}")
    print(resource, count, flush=True)


def fetch(season):
    round_no, drivers = standings(season, "Driver")
    team_round, teams = standings(season, "Constructor")
    if round_no != team_round:
        raise ValueError("Зачёты за разные этапы")
    calendar = next(pages(season, ""))
    races = {int(r["round"]): r for r in calendar["RaceTable"]["Races"]}
    if len(races) != int(calendar["total"]) or any(int(r["season"]) != season for r in races.values()):
        raise ValueError("Календарь не прошёл проверку")
    for resource, key in [("results", "Results"), ("qualifying", "QualifyingResults"),
                          ("sprint", "SprintResults")]:
        sessions(season, resource, key, races)
    if {n for n, r in races.items() if r.get("Results")} != set(range(1, round_no + 1)):
        raise ValueError("Этапы гонок не совпадают с зачётами")
    return dict(season=season, round=round_no, source=f"{BASE}/{season}",
                fetched_at=datetime.now(timezone.utc).isoformat(),
                drivers=drivers, constructors=teams, races=list(races.values()))


def save(snapshot, directory=DATA):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{snapshot['season']}.json"
    if path.exists() and json.loads(path.read_text(encoding="utf-8"))["round"] > snapshot["round"]:
        raise ValueError("Источник вернул более старый этап")
    with NamedTemporaryFile("w", dir=directory, encoding="utf-8", delete=False) as file:
        json.dump(snapshot, file, ensure_ascii=False, separators=(",", ":"))
    Path(file.name).replace(path)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", type=int, default=datetime.now(timezone.utc).year)
    args = parser.parse_args()
    print(save(fetch(args.season)))
