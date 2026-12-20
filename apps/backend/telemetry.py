"""Исторические гонки: протоколы OpenF1 и выборка датчиков за один круг."""
from collections import deque
from datetime import datetime, timedelta
from functools import lru_cache
from math import hypot
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

import httpx
from fastapi import HTTPException

from .weekend import snapshot

# Длина круга в метрах (Formula 1 Circuit Length), ключ трассы OpenF1.
TRACKS = {
    "albert_park": (5278, 10), "shanghai": (5451, 49), "suzuka": (5807, 46),
    "bahrain": (5412, 63), "jeddah": (6174, 149), "miami": (5412, 151),
    "imola": (4909, 6), "monaco": (3337, 22), "catalunya": (4657, 15),
    "villeneuve": (4361, 23), "red_bull_ring": (4326, 19), "silverstone": (5891, 2),
    "spa": (7004, 7), "hungaroring": (4381, 4), "zandvoort": (4259, 55),
    "monza": (5793, 39), "baku": (6003, 144), "marina_bay": (4927, 61),
    "americas": (5513, 9), "rodriguez": (4304, 65), "interlagos": (4309, 14),
    "vegas": (6201, 152), "losail": (5419, 150), "yas_marina": (5281, 70),
    "madring": (5414, 153), "sepang": (5543, 12),
}
requests = deque()
lock = Lock()


def fetch(endpoint, **params):
    with lock:
        if requests:
            sleep(max(0, .35 - (monotonic() - requests[-1])))
        while requests and monotonic() - requests[0] >= 60:
            requests.popleft()
        if len(requests) >= 30:
            raise HTTPException(429, "Лимит OpenF1. Повторите через минуту.")
        requests.append(monotonic())
    try:
        r = httpx.get("https://api.openf1.org/v1/" + endpoint, params=params, timeout=9)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "OpenF1 временно недоступен. Повторите позже.")


@lru_cache(maxsize=48)
def timing(key):
    laps = {}
    for r in fetch("laps", session_key=key):
        if r.get("lap_number") and r.get("lap_duration"):
            laps.setdefault(r["driver_number"], {})[r["lap_number"]] = dict(
                n=r["lap_number"], seconds=r["lap_duration"], start=r.get("date_start"),
                sectors=[r.get(f"duration_sector_{i}") for i in (1, 2, 3)],
                trap=r.get("st_speed"), out=r.get("is_pit_out_lap"))
    return laps


@lru_cache(maxsize=96)
def strategy(key, endpoint):
    return fetch(endpoint, session_key=key)


def entry(root, year, number, driver):
    race = next((r for r in snapshot(root / f"{year}.json")["races"]
                 if int(r["round"]) == number), None)
    if not race:
        raise HTTPException(404, "Этап не найден")
    result = next((r for r in race.get("Results", []) if r["Driver"]["driverId"] == driver), None)
    if not result:
        raise HTTPException(404, "Пилот не участвовал в этом Гран-при")
    path = root / f"sessions-{year}.json"
    key = snapshot(path).get(race["date"], {}).get("sessions", {}).get("R", {}).get("key") if path.exists() else None
    track = TRACKS.get(race["Circuit"]["circuitId"])
    if not key or not track:
        raise HTTPException(404, "Нет данных для этого этапа")
    return key, int(result["number"]), track


def pace(root, year, number, driver):
    key, car, (length, _) = entry(root, year, number, driver)
    if key == 11436 and car in (12, 3) and (root / "ghost-11436.json").exists():
        return snapshot(root / "ghost-11436.json")[str(car)]["pace"]
    laps = timing(key).get(car, {})
    if not laps:
        raise HTTPException(404, "У пилота нет завершённых кругов в OpenF1")
    stints = [dict(first=s["lap_start"], last=s["lap_end"], tyre=s.get("compound"),
                   age=s.get("tyre_age_at_start")) for s in strategy(key, "stints")
              if s["driver_number"] == car and s.get("lap_start") and s.get("lap_end")]
    pits = [dict(n=p["lap_number"], lane=p.get("lane_duration") or p.get("pit_duration"),
                 stop=p.get("stop_duration")) for p in strategy(key, "pit") if p["driver_number"] == car]
    return dict(length=length, stints=sorted(stints, key=lambda s:s["first"]), pits=pits,
                laps=[laps[n] for n in sorted(laps)])


@lru_cache(maxsize=56)
def corners(circuit, year):
    if circuit == 70 and year == 2026:
        return snapshot(Path(__file__).with_name("data") / "ghost-11436.json")["corners"]
    try:
        r = httpx.get(f"https://api.multiviewer.app/api/v1/circuits/{circuit}/{year}", timeout=4)
        r.raise_for_status()
        data = r.json()
        points = list(zip(data["x"], data["y"]))
        distance = sum(hypot(a-c, b-d) for (a,b),(c,d) in zip(points, points[1:]))
        if not distance or int(data["circuitKey"]) != circuit:
            return []
        return [dict(name=str(c["number"])+(c.get("letter") or ""),
                     fraction=round(c["length"]/distance, 5))
                for c in data["corners"] if 0 < c["length"] < distance]
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return []


def integrate(rows, start, duration, length):
    """Дистанция по трапециям; разрывы более 1,5 с не интерполируем."""
    data = [((datetime.fromisoformat(r["date"])-start).total_seconds(), r)
            for r in rows if r.get("speed") is not None]
    data.sort(key=lambda point: point[0])
    if len(data)<2 or not 0 <= data[0][0] <= 1 or not 0 <= duration-data[-1][0] <= 1:
        return []
    distance = 0
    samples = []
    prev, speed = 0, data[0][1]["speed"]
    for t, row in data:
        if t-prev > 1.5:
            return []
        distance += (t-prev)*(speed+row["speed"])/7.2
        prev, speed = t, row["speed"]
        samples.append([distance, speed, row.get("throttle"), row.get("brake"),
                        row.get("n_gear"), row.get("rpm"), t])
    distance += (duration-prev)*speed/3.6
    if abs(distance-length) > .05*length:
        return []
    for point in samples:
        point[0] = round(point[0]*length/distance, 1)
    return samples


@lru_cache(maxsize=128)
def trace(key, car, n, length):
    featured = Path(__file__).with_name("data") / "ghost-11436.json"
    if key == 11436 and car in (12, 3) and n == 36 and length == 5281 and featured.exists():
        return snapshot(featured)[str(car)]["samples"]
    lap = timing(key).get(car, {}).get(n)
    if not lap or not lap["start"] or lap["seconds"] > 240:
        raise HTTPException(404, "Нет непрерывной записи круга")
    start = datetime.fromisoformat(lap["start"])
    end = start + timedelta(seconds=lap["seconds"])
    rows = fetch("car_data", session_key=key, driver_number=car,
                 **{"date>":start.isoformat(), "date<":end.isoformat()})
    samples = integrate(rows, start, lap["seconds"], length)
    if not samples:
        raise HTTPException(404, "Неполная телеметрия. Выберите другой круг.")
    return samples
