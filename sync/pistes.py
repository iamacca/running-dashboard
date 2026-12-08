"""Scarica da OpenStreetMap (Overpass) le piste da sci delle Alpi occidentali
e le salva semplificate in web/data/piste.json per la sezione Percorsi.

In inverno le piste di discesa e di fondo sono chiuse a chi va a piedi:
la dashboard le usa per scartare gli anelli che ci passano sopra.
Gira una volta al mese da GitHub Actions (una sola richiesta a Overpass).
Dati © OpenStreetMap contributors, licenza ODbL.
"""
import json
import math
import os
import sys
from datetime import datetime, timezone

import requests

# Alpi occidentali: Piemonte, Valle d'Aosta e lato francese vicino (Via Lattea, Monginevro)
BBOX = (44.0, 6.3, 46.1, 8.3)  # sud, ovest, nord, est
TYPES = "downhill|nordic|sled"
ENDPOINTS = [  # server Overpass pubblici, in ordine; si passa al successivo se uno rifiuta
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
# Overpass rifiuta (406) le richieste che non si identificano
HEADERS = {"User-Agent": "running-dashboard-pistes/1.0 (personal training app; one query per month)",
           "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
OUT = "web/data/piste.json"
TOLERANCE_M = 12  # semplificazione: scarto massimo dalla linea originale


def query() -> dict:
    s, w, n, e = BBOX
    q = f'[out:json][timeout:240];way["piste:type"~"^({TYPES})$"]({s},{w},{n},{e});out geom;'
    last = None
    for url in ENDPOINTS:
        host = url.split("/")[2]
        try:
            r = requests.post(url, data={"data": q}, timeout=300, headers=HEADERS)
            if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
                last = f"{host}: HTTP {r.status_code} {r.headers.get('content-type', '')}"
                print(f"Overpass rifiuta: {last} {r.text[:160]!r}", file=sys.stderr)
                continue
            data = r.json()
            print(f"Dati da {host}: {len(data.get('elements', []))} elementi")
            return data
        except (requests.RequestException, ValueError) as ex:  # prova il server successivo
            last = f"{host}: {type(ex).__name__}"
            print(f"Overpass non disponibile: {last}", file=sys.stderr)
    raise SystemExit(f"Overpass non raggiungibile: {last}")


def _dist_m(p, a, b) -> float:
    """Distanza (m) del punto p dal segmento a-b, in approssimazione piana locale."""
    k = 111320 * math.cos(math.radians(p[1]))
    px, py = p[0] * k, p[1] * 110540
    ax, ay, bx, by = a[0] * k, a[1] * 110540, b[0] * k, b[1] * 110540
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def simplify(pts: list, tol: float) -> list:
    """Douglas-Peucker iterativo."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        best, idx = 0.0, -1
        for k in range(i + 1, j):
            d = _dist_m(pts[k], pts[i], pts[j])
            if d > best:
                best, idx = d, k
        if best > tol:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(pts, keep) if k]


def main():
    data = query()
    lines = []
    for el in data.get("elements", []):
        geom = el.get("geometry") or []
        pts = [(g["lon"], g["lat"]) for g in geom]
        if len(pts) < 2:
            continue
        pts = simplify(pts, TOLERANCE_M)
        kind = (el.get("tags") or {}).get("piste:type", "downhill")
        lines.append({"t": kind[0], "c": [[round(x, 5), round(y, 5)] for x, y in pts]})
    if len(lines) < 100:  # protezione: una risposta vuota non sovrascrive i dati buoni
        raise SystemExit(f"Solo {len(lines)} piste trovate: non aggiorno il file")
    out = {"updated": datetime.now(timezone.utc).date().isoformat(), "bbox": BBOX,
           "attribution": "© OpenStreetMap contributors (ODbL)", "lines": lines}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"Piste salvate: {len(lines)}")


if __name__ == "__main__":
    main()
