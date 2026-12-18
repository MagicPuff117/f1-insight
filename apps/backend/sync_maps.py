"""Подготовить локальную карту Natural Earth и контуры трасс для веба и Android."""
import json
import math
from pathlib import Path
from time import sleep

import httpx

from .telemetry import TRACKS
from .weekend import snapshot

PUBLIC = Path(__file__).parents[1] / "web" / "public"
LAND = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_land.geojson"


def world(client):
    shapes = client.get(LAND).raise_for_status().json()["features"]
    paths = []
    for item in shapes:
        geom = item["geometry"]
        polygons = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for polygon in polygons:
            for ring in polygon:
                paths.append("M"+" ".join(f"{(x+180)*3:.1f},{(84-y)*3:.1f}" for x,y in ring)+"Z")
    (PUBLIC/"land.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 432">'
        f'<path fill="#758399" fill-rule="evenodd" d="{"".join(paths)}"/></svg>', encoding="utf8")


def outline(x, y, length):
    # Совмещаем длинную ось с горизонталью, сохраняем направление движения.
    mx, my = sum(x)/len(x), sum(y)/len(y)
    x = [v-mx for v in x]
    y = [v-my for v in y]
    angle = .5*math.atan2(sum(2*a*b for a,b in zip(x,y)), sum(a*a-b*b for a,b in zip(x,y)))
    c, s = math.cos(angle), math.sin(angle)
    points = [(a*c+b*s, a*s-b*c) for a,b in zip(x,y)]
    dist = [0]
    for a,b in zip(points,points[1:]):
        dist.append(dist[-1]+math.dist(a,b))
    if abs(dist[-1]/10/length-1) > .05 or math.dist(points[0],points[-1]) > dist[-1]*.03:
        raise ValueError(f"Длина или разрыв: {dist[-1]/10:.0f} м")
    xs, ys = zip(*points)
    scale = min(560/(max(xs)-min(xs)), 290/(max(ys)-min(ys)))
    cx, cy = (max(xs)+min(xs))/2, (max(ys)+min(ys))/2
    result = []
    j = 1
    for i in range(241):
        target = dist[-1]*(i/240)
        while j<len(dist)-1 and dist[j]<target:
            j+=1
        f = (target-dist[j-1])/(dist[j]-dist[j-1] or 1)
        a,b = [u+(v-u)*f for u,v in zip(points[j-1],points[j])]
        result.append([round(300+(a-cx)*scale),round(165+(b-cy)*scale)])
    return result


def fallback(client, name, year, length):
    root = Path(__file__).with_name("data")
    race = next(r for r in snapshot(root/f"{year}.json")["races"] if r["Circuit"]["circuitId"] == name)
    key = snapshot(root/f"sessions-{year}.json")[race["date"]]["sessions"]["R"]["key"]
    from .telemetry import timing, fetch
    car = int(race["Results"][0]["number"])
    laps = [l for l in timing(key)[car].values() if l["start"] and not l["out"]]
    from datetime import datetime, timedelta
    lap = min(laps, key=lambda l:l["seconds"])
    start = datetime.fromisoformat(lap["start"])
    end = start+timedelta(seconds=lap["seconds"])
    rows = fetch("location", session_key=key, driver_number=car,
                 **{"date>":start.isoformat(),"date<":end.isoformat()})
    xy = [(r["x"],r["y"]) for r in rows if r.get("x") and r.get("y")]
    return dict(source="OpenF1", year=year, points=outline(*zip(*xy),length))


if __name__ == "__main__":
    PUBLIC.mkdir(exist_ok=True)
    with httpx.Client(timeout=15, follow_redirects=True) as client:
        world(client)
        for name,(length,key) in TRACKS.items():
            path = PUBLIC/f"{name}.json"
            if path.exists():
                continue
            year = 2025 if name in ("imola","jeddah","bahrain") else 2026
            sleep(.4)
            try:
                d = client.get(f"https://api.multiviewer.app/api/v1/circuits/{key}/{year}").raise_for_status().json()
                drawing = dict(source="MultiViewer", year=d["year"], points=outline(d["x"],d["y"],length))
            except (httpx.HTTPError, ValueError, KeyError) as error:
                print(name, error, flush=True)
                try:
                    drawing = fallback(client,name,year,length)
                except (ValueError, KeyError, httpx.HTTPError) as error:
                    print("Нет схемы", name, error, flush=True)
                    continue
            path.write_text(json.dumps(drawing,separators=(",",":")),encoding="utf8")
            print(name,drawing["source"],drawing["year"],flush=True)
