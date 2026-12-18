"""Подготовить компактные сводки OpenF1. Не вызывается при просмотре сайта."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import mean
from time import sleep

import httpx

DATA = Path(__file__).with_name("data")
NAMES = {"Practice 1": "FP1", "Practice 2": "FP2", "Practice 3": "FP3",
         "Qualifying": "Q", "Sprint Qualifying": "SQ", "Sprint Shootout": "SQ",
         "Sprint": "S", "Race": "R"}


def weather(rows, session):
    rows = [r for r in rows if r["session_key"] == session["session_key"]
            and session["date_start"] <= r["date"] <= session["date_end"]]
    if not rows:
        return None

    def avg(field):
        values = [r[field] for r in rows if r.get(field) is not None]
        return round(mean(values), 1) if values else None

    rain = [r["rainfall"] for r in rows if r.get("rainfall") is not None]
    return dict(air=avg("air_temperature"), track=avg("track_temperature"),
                wind=avg("wind_speed"), humidity=avg("humidity"),
                rain=any(rain) if rain else None, samples=len(rows))


def lap(seconds):
    if not isinstance(seconds, (float, int)) or seconds <= 0:
        return None
    minutes, rest = divmod(round(seconds * 1000), 60000)
    return f"{minutes}:{rest // 1000:02d}.{rest % 1000:03d}"


def summarize(sessions, drivers, results, observations):
    people = {(d["session_key"], d["driver_number"]): d for d in drivers}
    out = {}
    for session in sessions:
        code = NAMES.get(session["session_name"])
        if not code:
            continue
        key = session["session_key"]
        rows = []
        if code.startswith("FP") or code == "SQ":
            for entry in results:
                if entry["session_key"] != key:
                    continue
                num = entry["driver_number"]
                d = people.get((key, num), {})
                duration = entry.get("duration")
                times = duration if isinstance(duration, list) else [duration]
                rows.append(dict(driver=d.get("last_name") or f"№{num}", team=d.get("team_name"),
                                 position=entry.get("position"), laps=entry.get("number_of_laps"),
                                 times=[lap(t) for t in times],
                                 status=next((k.upper() for k in ("dsq","dns","dnf") if entry.get(k)), None)))
        out[code] = dict(start=session["date_start"], weather=weather(observations, session),
                         rows=sorted(rows, key=lambda x: x["position"] or 999), key=key)
    return out


def get(client, endpoint, **params):
    for attempt in range(3):
        sleep(2.1)  # OpenF1: 30 запросов в минуту
        try:
            response = client.get(endpoint, params=params)
            if response.status_code == 429 and attempt < 2:
                sleep(max(30, int(response.headers.get("Retry-After", "30"))))
                continue
            response.raise_for_status()
            return response.json()
        except httpx.TransportError:
            if attempt == 2:
                raise


def sync(client, year, refresh):
    races = json.loads((DATA / f"{year}.json").read_text(encoding="utf-8"))["races"]
    path = DATA / f"sessions-{year}.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    sessions = get(client, "sessions", year=year)
    meetings = {s["date_start"][:10]: s["meeting_key"] for s in sessions if s["session_name"] == "Race"}
    for race in reversed(races):
        date = race["date"]
        if date in data and not refresh or not race.get("Results"):
            continue
        meeting = meetings.get(date)
        if not meeting:
            print("Нет соответствия:", date, flush=True)
            continue
        try:
            selected = [s for s in sessions if s["meeting_key"] == meeting]
            summary = summarize(selected, *(get(client, k, meeting_key=meeting)
                                 for k in ("drivers", "session_result", "weather")))
            data[date] = dict(fetched=datetime.now(timezone.utc).isoformat(), sessions=summary)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            temp.replace(path)
            print(date, list(summary), flush=True)
        except (ValueError, httpx.HTTPError) as error:
            print(date, error, flush=True)
    if any(r.get("Results") and r["date"] not in data for r in races):
        raise ValueError(f"{year}: не все этапы получены")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("years", nargs="+", type=int)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    with httpx.Client(base_url="https://api.openf1.org/v1/", timeout=25) as client:
        for year in args.years:
            sync(client, year, args.refresh)
