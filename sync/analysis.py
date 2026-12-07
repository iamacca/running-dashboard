"""Analisi di ogni allenamento: zone, carico, deriva cardiaca, tipo e paragrafo di efficacia.

Tutto deterministico (nessun modello AI): stessa attività, stesso risultato, costo zero.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

ZONE_NAMES = ["Z1 recupero", "Z2 aerobico", "Z3 medio", "Z4 soglia", "Z5 VO2max"]

TYPE_LABELS = {
    "recovery": "corsa di recupero",
    "easy": "corsa facile",
    "long": "lungo",
    "tempo": "medio/soglia",
    "intervals": "ripetute",
    "race": "gara",
}

# Quota di tempo che ci si aspetta in ciascun gruppo di zone per tipo di seduta.
# low = Z1+Z2, mid = Z3, high = Z4+Z5
EXPECTED = {
    "recovery": {"low": (0.9, 1.0)},
    "easy": {"low": (0.8, 1.0)},
    "long": {"low": (0.7, 1.0)},
    "tempo": {"mid_high": (0.35, 1.0)},
    "intervals": {"high": (0.15, 1.0)},
}


@dataclass
class Settings:
    hr_max: float | None = None
    hr_rest: float | None = None
    lthr: float | None = None
    threshold_pace_s_per_km: float | None = None

    @classmethod
    def from_row(cls, row: dict | None) -> "Settings":
        row = row or {}
        return cls(row.get("hr_max"), row.get("hr_rest"), row.get("lthr"), row.get("threshold_pace_s_per_km"))

    def filled(self, activities: list[dict]) -> "Settings":
        """Stima i valori mancanti dallo storico, così l'analisi funziona da subito."""
        s = Settings(self.hr_max, self.hr_rest, self.lthr, self.threshold_pace_s_per_km)
        if not s.hr_max:
            peaks = [a["max_hr"] for a in activities if a.get("max_hr")]
            s.hr_max = max(peaks) if peaks else 190
        if not s.hr_rest:
            s.hr_rest = 55
        return s


def zone_bounds(s: Settings) -> list[float]:
    """Limiti inferiori di Z2..Z5 in bpm."""
    if s.lthr:
        return [s.lthr * p for p in (0.85, 0.90, 0.95, 1.00)]
    hrr = s.hr_max - s.hr_rest
    return [s.hr_rest + hrr * p for p in (0.60, 0.70, 0.80, 0.90)]


def zone_of(hr: float, bounds: list[float]) -> int:
    z = 0
    for b in bounds:
        if hr >= b:
            z += 1
    return z


def zone_seconds(records: list[dict], bounds: list[float], fallback_hr: float | None, duration_s: float | None) -> list[float]:
    zones = [0.0] * 5
    prev = None
    for r in records:
        hr = r.get("heart_rate")
        ts = r.get("timestamp")
        if prev is not None and hr and ts:
            dt = (ts - prev).total_seconds()
            if 0 < dt <= 30:  # ignora pause
                zones[zone_of(hr, bounds)] += dt
        prev = ts
    if sum(zones) == 0 and fallback_hr and duration_s:
        zones[zone_of(fallback_hr, bounds)] = duration_s
    return zones


def trimp(duration_s: float | None, avg_hr: float | None, s: Settings) -> float | None:
    """TRIMP di Banister (coefficiente maschile 1.92)."""
    if not duration_s or not avg_hr:
        return None
    hrr = (avg_hr - s.hr_rest) / max(s.hr_max - s.hr_rest, 1)
    hrr = min(max(hrr, 0), 1)
    return round(duration_s / 60 * hrr * 0.64 * math.exp(1.92 * hrr), 1)


def decoupling(records: list[dict]) -> float | None:
    """Deriva aerobica (Pa:HR): quanto peggiora il rapporto velocità/FC nella seconda metà."""
    pts = [(r["speed"], r["heart_rate"]) for r in records if r.get("speed") and r.get("heart_rate") and r["speed"] > 1.5]
    if len(pts) < 600:  # meno di ~10 minuti di dati utili
        return None
    half = len(pts) // 2
    def ef(chunk):
        return (sum(p[0] for p in chunk) / len(chunk)) / (sum(p[1] for p in chunk) / len(chunk))
    first, second = ef(pts[:half]), ef(pts[half:])
    return round((first - second) / first * 100, 1)


def lap_variability(laps: list[dict]) -> float:
    paces = [l["pace_s_per_km"] for l in laps if l.get("pace_s_per_km") and (l.get("distance_m") or 0) >= 150]
    if len(paces) < 3:
        return 0.0
    mean = sum(paces) / len(paces)
    return (sum((p - mean) ** 2 for p in paces) / len(paces)) ** 0.5 / mean


def classify(a: dict, zones: list[float], laps: list[dict], race_dates: set[date], planned: dict | None) -> str:
    day = date.fromisoformat(str(a["start_time"])[:10])
    if day in race_dates:
        return "race"
    if planned and planned.get("workout_type") in TYPE_LABELS:
        return planned["workout_type"]
    # Il nome che dai all'attività su Garmin vince sulle stime
    name = (a.get("name") or "").lower()
    for words, t in ((("gara", "race", "maratona", "mezza"), "race"),
                     (("ripetute", "interval", "fartlek", "test"), "intervals"),
                     (("lungo", "long"), "long"),
                     (("medio", "soglia", "tempo", "progressivo"), "tempo"),
                     (("recupero", "rigenerante", "scarico"), "recovery"),
                     (("lento", "facile", "easy"), "easy")):
        if any(w in name for w in words):
            return t
    total = sum(zones) or 1
    high = (zones[3] + zones[4]) / total
    mid = zones[2] / total
    dur_min = (a.get("duration_s") or 0) / 60
    if lap_variability(laps) > 0.12 and high > 0.1:
        return "intervals"
    if high + mid > 0.4 and dur_min < 80:
        return "tempo"
    if dur_min >= 80 or (a.get("distance_m") or 0) >= 16000:
        return "long"
    if dur_min < 35 and (zones[0] / total) > 0.5:
        return "recovery"
    return "easy"


def fmt_pace(s_per_km: float | None) -> str:
    if not s_per_km:
        return "n.d."
    m, s = divmod(int(round(s_per_km)), 60)
    return f"{m}:{s:02d}/km"


def fmt_dur(sec: float) -> str:
    h, rem = divmod(int(sec), 3600)
    m = rem // 60
    return f"{h}h{m:02d}" if h else f"{m} min"


def effectiveness(a: dict, wtype: str, zones: list[float], decoup: float | None,
                  planned: dict | None, ctl: float, atl: float, next_race: dict | None) -> tuple[int, str]:
    """Restituisce (punteggio 0-100, paragrafo in italiano)."""
    score = 70
    parts: list[str] = []
    total = sum(zones) or 1
    low = (zones[0] + zones[1]) / total
    mid = zones[2] / total
    high = (zones[3] + zones[4]) / total
    km = (a.get("distance_m") or 0) / 1000
    label = TYPE_LABELS.get(wtype, "allenamento")

    parts.append(
        f"{label.capitalize()} di {km:.1f} km in {fmt_dur(a.get('duration_s') or 0)} "
        f"a {fmt_pace(a.get('avg_pace_s_per_km'))}"
        + (f", FC media {int(a['avg_hr'])} bpm." if a.get("avg_hr") else ".")
    )

    # 1. Coerenza con lo scopo della seduta (distribuzione nelle zone)
    exp = EXPECTED.get(wtype)
    if exp:
        if "low" in exp:
            lo = exp["low"][0]
            if low >= lo:
                score += 15
                parts.append(f"Hai tenuto l'intensità giusta: {low:.0%} del tempo in Z1-Z2, quindi lo stimolo aerobico è pulito e il recupero non ne risente.")
            else:
                score -= 20
                parts.append(f"Solo {low:.0%} del tempo in Z1-Z2 (obiettivo almeno {lo:.0%}): troppo veloce per una {label}. Rischi di accumulare fatica senza guadagnare base aerobica.")
        if "mid_high" in exp:
            if mid + high >= exp["mid_high"][0]:
                score += 15
                parts.append(f"Hai passato {mid + high:.0%} del tempo tra Z3 e Z5, uno stimolo adeguato per alzare la soglia.")
            else:
                score -= 15
                parts.append(f"Solo {mid + high:.0%} del tempo sopra Z2: la parte a ritmo è stata troppo breve o troppo blanda per stimolare la soglia.")
        if "high" in exp:
            if high >= exp["high"][0]:
                score += 15
                parts.append(f"{fmt_dur(zones[3] + zones[4])} in Z4-Z5: le ripetute hanno raggiunto l'intensità che serve per il VO2max.")
            else:
                score -= 15
                parts.append("Le frazioni veloci non hanno portato la FC abbastanza in alto (poco tempo in Z4-Z5). Prova recuperi più brevi o ritmo più deciso.")

    # 2. Deriva cardiaca (resistenza aerobica)
    if decoup is not None and wtype in ("easy", "long", "tempo"):
        if decoup <= 5:
            score += 10
            parts.append(f"Deriva cardiaca del {decoup}%: ottima tenuta aerobica.")
        elif decoup <= 10:
            parts.append(f"Deriva cardiaca del {decoup}%: accettabile, ma nella seconda metà hai faticato di più. Idratazione, caldo o base aerobica ancora da costruire.")
        else:
            score -= 10
            parts.append(f"Deriva cardiaca del {decoup}%: nella seconda metà la FC è salita parecchio a parità di ritmo, segno che la durata è al limite della tua resistenza attuale.")

    # 3. Rispetto del piano
    if planned:
        tgt = planned.get("target_distance_km")
        if tgt:
            ratio = km / tgt
            if 0.9 <= ratio <= 1.1:
                score += 5
                parts.append(f"Distanza in linea col piano ({tgt:g} km).")
            elif ratio < 0.9:
                score -= 5
                parts.append(f"Hai fatto {km:.1f} km sui {tgt:g} previsti.")
            else:
                parts.append(f"Sei andato oltre il piano ({km:.1f} km contro {tgt:g}): bene se ti sentivi fresco, ma attenzione al carico.")
        if planned.get("workout_type") and planned["workout_type"] != wtype and wtype != "race":
            parts.append(f"Il piano prevedeva una {TYPE_LABELS.get(planned['workout_type'], planned['workout_type'])}, ma i dati dicono {label}.")

    # 4. Contesto di carico (forma = CTL - ATL)
    tsb = ctl - atl
    if ctl > 0:
        if tsb < -30:
            score -= 5
            parts.append(f"Sei in un periodo di carico alto (forma {tsb:.0f}): nei prossimi giorni privilegia sedute facili e sonno.")
        elif tsb > 10 and wtype not in ("race", "recovery"):
            parts.append(f"Arrivavi fresco (forma +{tsb:.0f}), il momento giusto per una seduta di qualità.")

    # 5. Collegamento alla prossima gara
    if next_race:
        days = (date.fromisoformat(next_race["race_date"]) - date.fromisoformat(str(a["start_time"])[:10])).days
        if 0 < days <= 60:
            parts.append(f"Mancano {days} giorni a {next_race['name']} ({next_race['distance_km']:g} km).")

    score = max(0, min(100, score))
    verdict = "molto efficace" if score >= 85 else "efficace" if score >= 70 else "poco efficace" if score >= 50 else "da rivedere"
    parts.insert(1, f"Valutazione: {verdict} ({score}/100).")
    return score, " ".join(parts)


def load_series(daily_trimp: dict[date, float], start: date, end: date) -> dict[date, tuple[float, float]]:
    """CTL (42 giorni) e ATL (7 giorni) con media esponenziale."""
    ctl = atl = 0.0
    out = {}
    d = start
    from datetime import timedelta
    while d <= end:
        t = daily_trimp.get(d, 0.0)
        ctl += (t - ctl) / 42
        atl += (t - atl) / 7
        out[d] = (ctl, atl)
        d += timedelta(days=1)
    return out
