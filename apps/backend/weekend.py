"""Соединение календаря Jolpica со сводками OpenF1 по дате Гран-при."""
from functools import lru_cache
import json


@lru_cache(maxsize=6)
def read(path, version):
    return json.loads(path.read_text(encoding="utf-8"))


def snapshot(path):
    return read(path, path.stat().st_mtime_ns)


def classification(entry, code):
    row = dict(position=entry.get("positionText", entry["position"]),
               driver=entry["Driver"]["familyName"], driverId=entry["Driver"]["driverId"],
               team=entry["Constructor"]["name"])
    if code == "Q":
        return dict(**row, times=[entry.get(q) for q in ("Q1", "Q2", "Q3")])
    fastest = entry.get("FastestLap", {})
    return dict(**row, points=float(entry["points"]), grid=entry["grid"], laps=entry["laps"],
                status=entry["status"], time=entry.get("Time", {}).get("time"),
                best=fastest.get("Time", {}).get("time"), lap=fastest.get("lap"),
                fastest=fastest.get("rank") == "1")


def weekend(data_dir, year, number):
    races = snapshot(data_dir / f"{year}.json")["races"]
    race = next((r for r in races if int(r["round"]) == number), None)
    if not race:
        return None
    path = data_dir / f"sessions-{year}.json"
    extra = snapshot(path).get(race["date"], {}).get("sessions", {}) if path.exists() else {}
    schedule = {"FP1": "FirstPractice", "FP2": "SecondPractice", "FP3": "ThirdPractice",
                "SQ": "SprintQualifying", "S": "Sprint", "Q": "Qualifying", "R": None}
    tables = {"R": "Results", "S": "SprintResults", "Q": "QualifyingResults"}
    sessions = []
    for code, field in schedule.items():
        slot = race.get(field) if field else race
        info = extra.get(code, {})
        if not slot and not info:
            continue
        start = info.get("start")
        if not start and slot:
            start = slot["date"] + ("T" + slot["time"] if slot.get("time") else "")
        rows = info.get("rows", [])
        if code in tables:
            rows = [classification(e, code) for e in race.get(tables[code], [])]
        sessions.append(dict(code=code, start=start, weather=info.get("weather"), rows=rows))
    return dict(sessions=sorted(sessions, key=lambda s: s["start"] or ""))
