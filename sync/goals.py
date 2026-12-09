"""Score obiettivo: quanto un allenamento ti avvicina ai tuoi obiettivi.

Valore = Utilità × Esecuzione × Tempismo
- Utilità: quanto lo stimolo della seduta serve agli obiettivi, dato il loro fabbisogno di 6 capacità,
  il tuo gap attuale su ciascuna e la fase (lontano dalla data si privilegia la base).
- Esecuzione: lo score di efficacia classico (zone, deriva, piano), in analysis.py.
- Tempismo: era il giorno giusto (forma, vicinanza all'obiettivo)?

Obiettivi = righe della tabella races, gare o personali, con priorità
A = stagionale (una sola), B = importante (max 3), C = generico.
Score unico: 60% obiettivo A + 40% media dei B; i C contano solo se non ci sono A né B.

Tutto deterministico, come analysis.py.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import median

CAPS = ["base", "threshold", "vo2", "durability", "climb", "descent"]
CAP_LABELS = {
    "base": "base aerobica",
    "threshold": "soglia",
    "vo2": "VO2max",
    "durability": "resistenza sulla distanza",
    "climb": "salita",
    "descent": "discesa",
}
MAX_B = 3


# ---------------------------------------------------------------------------
# Utilità di base
# ---------------------------------------------------------------------------
def _day(a: dict) -> date:
    return date.fromisoformat(str(a["start_time"])[:10])


def effort_km(a: dict) -> float:
    """km-sforzo = km + D+/100, come le previsioni gara della dashboard."""
    return (a.get("distance_m") or 0) / 1000 + (a.get("elevation_gain_m") or 0) / 100


def is_run(a: dict) -> bool:
    s = (a.get("sport") or "running").lower()
    return "run" in s


def is_strength(a: dict) -> bool:
    s = (a.get("sport") or "").lower()
    return any(k in s for k in ("strength", "hiit", "crossfit", "cardio", "fitness", "training"))


def is_hike(a: dict) -> bool:
    s = (a.get("sport") or "").lower()
    return any(k in s for k in ("hik", "walk", "mountaineer", "backcountry", "ski_tour", "skitour"))


def vdot(distance_m: float, time_s: float) -> float | None:
    """VDOT di Daniels da distanza e tempo."""
    if not distance_m or not time_s:
        return None
    t = time_s / 60
    v = distance_m / t
    pct = 0.8 + 0.1894393 * math.exp(-0.012778 * t) + 0.2989558 * math.exp(-0.1932605 * t)
    vo2 = -4.60 + 0.182258 * v + 0.000104 * v * v
    return vo2 / pct


def speed_at_vo2_fraction(vd: float, frac: float) -> float:
    """Velocità (m/min) a cui il consumo è frac × VDOT."""
    target = frac * vd
    a, b, c = 0.000104, 0.182258, -4.60 - target
    return (-b + math.sqrt(b * b - 4 * a * c)) / (2 * a)


def pace(v_m_min: float | None) -> str:
    if not v_m_min:
        return "n.d."
    m, s = divmod(int(round(1000 / v_m_min * 60)), 60)
    return f"{m}:{s:02d}/km"


# ---------------------------------------------------------------------------
# 1. Capacità attuali (dallo storico prima di una data)
# ---------------------------------------------------------------------------
def hr_refs(hr_max: float | None, hr_rest: float | None, lthr: float | None) -> tuple[float, float, float]:
    hr_max = hr_max or 190
    hr_rest = hr_rest or 55
    lthr = lthr or 0.9 * hr_max
    aet = 0.89 * lthr  # soglia aerobica stimata (LTHR 157 -> 140)
    return hr_rest, aet, lthr


def _speed_at(a: dict, hr: float, hr_rest: float) -> float | None:
    """Velocità-sforzo (m/min) stimata alla FC hr, scalando sulla riserva cardiaca."""
    if not (a.get("avg_hr") and a.get("duration_s") and a.get("distance_m")) or a["avg_hr"] <= hr_rest + 10:
        return None
    v = effort_km(a) * 1000 / (a["duration_s"] / 60)
    return v * (hr - hr_rest) / (a["avg_hr"] - hr_rest)


def capacities(history: list[dict], day: date, hr_max=None, hr_rest=None, lthr=None) -> dict[str, float | None]:
    """Livello attuale delle 6 capacità, usando solo le attività prima di `day`.

    base/threshold: velocità-sforzo (m/min) alla soglia aerobica / alla LTHR
    vo2: ultimo VO2max di Garmin
    durability: lungo più lungo delle ultime 6 settimane in km-sforzo (ridotto se la deriva era alta)
    climb: D+ medio a settimana nelle ultime 4 settimane (corsa + escursioni)
    descent: come climb (D- ~ D+ sui giri ad anello) + 150 m equivalenti per seduta di forza a settimana
    """
    hr_rest, aet, lt = hr_refs(hr_max, hr_rest, lthr)
    past = [a for a in history if _day(a) < day]
    runs42 = [a for a in past if is_run(a) and _day(a) >= day - timedelta(days=42)]
    out: dict[str, float | None] = {c: None for c in CAPS}

    easy = [v for a in runs42 if a.get("workout_type") in ("easy", "long", "recovery")
            for v in [_speed_at(a, aet, hr_rest)] if v]
    if easy:
        out["base"] = median(easy)

    hard = [a for a in past if is_run(a) and _day(a) >= day - timedelta(days=60)
            and a.get("avg_hr") and a["avg_hr"] >= 0.88 * lt and (a.get("duration_s") or 0) >= 900]
    thr = sorted((v for a in hard for v in [_speed_at(a, lt, hr_rest)] if v), reverse=True)[:3]
    if thr:
        out["threshold"] = median(thr)
    elif out["base"]:
        out["threshold"] = out["base"] * (lt - hr_rest) / (aet - hr_rest)

    vo2s = [a for a in past if a.get("vo2max")]
    if vo2s:
        out["vo2"] = float(max(vo2s, key=lambda a: a["start_time"])["vo2max"])

    if runs42:
        longest = max(runs42, key=effort_km)
        decoup = longest.get("decoupling_pct") or 0
        out["durability"] = effort_km(longest) * (1 - max(0.0, decoup - 5) / 50)

    last28 = [a for a in past if _day(a) >= day - timedelta(days=28)]
    if any(is_run(a) for a in last28):
        dplus = sum(a.get("elevation_gain_m") or 0 for a in last28 if is_run(a) or is_hike(a)) / 4
        strength = sum(1 for a in last28 if is_strength(a)) / 4
        out["climb"] = dplus
        out["descent"] = dplus + 150 * strength
    return out


# ---------------------------------------------------------------------------
# 2. Fabbisogno di ogni obiettivo
# ---------------------------------------------------------------------------
# Pesi per durata dell'obiettivo in ore (interpolati): base, threshold, vo2, durability
_W_BY_HOURS = [
    (0.33, (0.20, 0.35, 0.35, 0.10)),
    (1.0, (0.25, 0.40, 0.20, 0.15)),
    (2.0, (0.30, 0.30, 0.15, 0.25)),
    (4.0, (0.30, 0.15, 0.05, 0.50)),
]


def _interp_weights(hours: float) -> tuple[float, ...]:
    if hours <= _W_BY_HOURS[0][0]:
        return _W_BY_HOURS[0][1]
    for (h0, w0), (h1, w1) in zip(_W_BY_HOURS, _W_BY_HOURS[1:]):
        if hours <= h1:
            f = (math.log(hours) - math.log(h0)) / (math.log(h1) - math.log(h0))
            return tuple(a + (b - a) * f for a, b in zip(w0, w1))
    return _W_BY_HOURS[-1][1]


CAPACITY_KEYS = {"base", "threshold", "vo2", "durability", "climb"}


def demand(goal: dict, current: dict[str, float | None]) -> dict:
    """Pesi (somma 1) e livello richiesto per ciascuna capacità."""
    kind = goal.get("kind") or "race"
    if kind == "capacity":
        key = goal.get("capacity_key")
        tv = goal.get("target_value")
        if key not in CAPACITY_KEYS or not tv:
            return {"weights": {}, "required": {}}
        # I passi si inseriscono in s/km: li converto in velocità (m/min) come le capacità.
        req = 60000 / tv if key in ("base", "threshold") else float(tv)
        w = {key: 0.8, "base": 0.2} if key != "base" else {"base": 1.0}
        return {"weights": w, "required": {key: req}}

    km = goal.get("distance_km") or 0
    if not km:
        return {"weights": {}, "required": {}}
    dplus = goal.get("elevation_gain_m") or 0
    E = km + dplus / 100
    t = goal.get("goal_time_s")
    if not t:
        # Senza tempo target: tempo stimato col passo di soglia attuale (85%), o 7 min/km-sforzo.
        v = (current.get("threshold") or 0) * 0.85
        t = E * 1000 / v * 60 if v else E * 420
    hours = t / 3600
    wb, wt, wv, wd = _interp_weights(hours)
    h = min(1.0, (dplus / km) / 40) if km else 0
    if (goal.get("terrain") or "road") == "trail":
        h = max(h, 0.3)
    scale = 1 - 0.35 * h
    weights = {"base": wb * scale, "threshold": wt * scale, "vo2": wv * scale, "durability": wd * scale,
               "climb": 0.20 * h, "descent": 0.15 * h}

    vd = vdot(E * 1000, t)
    required: dict[str, float] = {}
    if vd:
        required["vo2"] = vd
        required["threshold"] = speed_at_vo2_fraction(vd, 0.88)
        required["base"] = speed_at_vo2_fraction(vd, 0.72)
    required["durability"] = min(40.0, max(10.0, E * (0.8 if E <= 42 else 0.6)))
    if h > 0:
        required["climb"] = max(300.0, dplus * 0.8)
        required["descent"] = required["climb"]
    return {"weights": weights, "required": required}


def gaps(current: dict[str, float | None], required: dict[str, float]) -> dict[str, float]:
    """0 = ci sei già, 1 = lontanissimo. Capacità non misurabile -> 0.5."""
    out = {}
    for c, req in required.items():
        cur = current.get(c)
        out[c] = 0.5 if cur is None else max(0.0, min(1.0, 1 - cur / req))
    return out


def utility_weights(goal: dict, current: dict, day: date) -> tuple[dict[str, float], dict[str, float], dict]:
    """Pesi effettivi oggi: fabbisogno × gap × fase. Restituisce (pesi, gap, fabbisogno)."""
    d = demand(goal, current)
    g = gaps(current, d["required"])
    gmax = max(g.values(), default=0) or 0.05
    # La base aerobica resta il fondamento anche senza gap (Uphill Athlete): pesa almeno il 75%.
    u = {c: w * ((0.75 if c == "base" else 0.5) + (0.25 if c == "base" else 0.5) * g.get(c, 0) / gmax)
         for c, w in d["weights"].items()}
    # Fase (Uphill Athlete): a più di 12 settimane si costruisce la base.
    weeks = _weeks_to(goal, day)
    if weeks is not None and weeks > 12:
        for c, f in (("base", 1.3), ("durability", 1.2), ("vo2", 0.7), ("threshold", 0.9)):
            if c in u:
                u[c] *= f
    tot = sum(u.values()) or 1
    return {c: v / tot for c, v in u.items()}, g, d


def _weeks_to(goal: dict, day: date) -> float | None:
    rd = goal.get("race_date")
    if not rd:
        return None
    return (date.fromisoformat(str(rd)[:10]) - day).days / 7


# ---------------------------------------------------------------------------
# 3. Stimolo della seduta su ciascuna capacità (0-1)
# ---------------------------------------------------------------------------
def stimulus(a: dict, zones: list[float] | None, req_long: float = 25, req_climb: float = 1000,
             wtype: str | None = None) -> dict[str, float]:
    s = {c: 0.0 for c in CAPS}
    if is_strength(a):
        s["descent"] = 0.5  # eccentrico e forza
        s["durability"] = 0.15
        return s
    z = zones or [0, 0, 0, 0, 0]
    low_min = (z[0] + z[1]) / 60
    if not any(z) and a.get("duration_s"):
        low_min = a["duration_s"] / 60 * 0.8  # senza FC: tutto facile
    dplus = a.get("elevation_gain_m") or 0
    if not is_run(a):
        # Bici, nuoto, escursioni, scialpinismo: utili alla base (metà), salita solo se si sale a piedi/sci.
        s["base"] = min(1.0, low_min / 90) * 0.5
        if is_hike(a):
            s["climb"] = min(1.0, dplus / (0.35 * req_climb))
            s["descent"] = s["climb"] * 0.8
        return s
    s["base"] = min(1.0, low_min / 60)
    s["threshold"] = min(1.0, (0.5 * z[2] + z[3]) / 60 / 20)
    s["vo2"] = min(1.0, (z[4] + 0.3 * z[3]) / 60 / 12)
    ratio = effort_km(a) / req_long if req_long else 0
    s["durability"] = max(0.0, min(1.0, (ratio - 0.4) / 0.5))
    s["climb"] = min(1.0, dplus / (0.35 * req_climb))
    s["descent"] = s["climb"] * 0.9
    if wtype == "long":
        # Nei lunghi collinari la FC sale in Z3-Z4 sulle salite: non è lavoro di soglia vero.
        s["threshold"] *= 0.5
        s["vo2"] *= 0.5
    elif wtype in ("easy", "recovery"):
        # Una facile corsa troppo forte non diventa una seduta di qualità: lo dice già l'esecuzione.
        s["threshold"] = s["vo2"] = 0.0
    return s


# ---------------------------------------------------------------------------
# 4. Score
# ---------------------------------------------------------------------------
def active_goals(goals: list[dict], day: date) -> dict[str, list[dict]]:
    """Obiettivi validi in quel giorno, per priorità. Una sola A (la più vicina), al massimo 3 B."""
    def open_(g):
        if g.get("result_time_s"):
            return False
        rd = g.get("race_date")
        if rd:
            return date.fromisoformat(str(rd)[:10]) >= day
        # Obiettivi senza data restano attivi finché non li chiudi (anche per lo storico).
        return True

    def key(g):
        rd = g.get("race_date")
        return date.fromisoformat(str(rd)[:10]) if rd else date.max

    act = sorted((g for g in goals if open_(g)), key=key)
    by = {p: [g for g in act if (g.get("priority") or "B") == p] for p in "ABC"}
    return {"A": by["A"][:1], "B": by["B"][:MAX_B], "C": by["C"]}


def goal_value(a: dict, goal: dict, current: dict, zones, exec_score: int | None,
               wtype: str | None, ctl: float, atl: float) -> dict:
    day = _day(a)
    u, g, d = utility_weights(goal, current, day)
    if not u:
        return {}
    req = d["required"]
    st = stimulus(a, zones, req.get("durability", 25), req.get("climb", 1000), wtype)
    util = sum(u[c] * st.get(c, 0) for c in u)
    util = min(1.0, util / 0.6)
    tsb = ctl - atl
    if wtype == "recovery" and tsb < -10:
        util = max(util, 0.7)  # recuperare quando sei carico è la scelta giusta

    # Tempismo
    tf, notes = 1.0, []
    hard = wtype in ("tempo", "intervals", "long")
    if hard and ctl > 0 and tsb < -30:
        tf -= 0.15
        notes.append("arrivavi molto affaticato")
    weeks = _weeks_to(goal, day)
    is_goal_day = goal.get("race_date") and str(goal["race_date"])[:10] == day.isoformat()
    if weeks is not None and 0 < weeks * 7 <= 10 and wtype in ("long", "intervals"):
        tf -= 0.15
        notes.append("troppo vicino all'obiettivo per una seduta così pesante")

    ef = 0.55 + 0.45 * ((exec_score if exec_score is not None else 70) / 100)
    if is_goal_day:
        value = round(100 * ef)
    else:
        value = round(100 * (0.25 + 0.75 * util) * ef * tf)
    value = max(0, min(100, value))

    contrib = sorted(((u[c] * st.get(c, 0), c) for c in u), reverse=True)
    top = [c for v, c in contrib if v > 0.03][:2]
    weakest = max(g, key=g.get) if g else None
    return {
        "id": goal.get("id"), "name": goal.get("name"), "tier": goal.get("priority") or "B",
        "score": value, "utility": round(util, 2), "top": top,
        "weakest": weakest if weakest and g.get(weakest, 0) > 0.05 else None,
        "timing": notes, "goal_day": bool(is_goal_day),
    }


def combine(per_goal: dict[str, list[dict]]) -> int | None:
    A = [g["score"] for g in per_goal.get("A", [])]
    B = [g["score"] for g in per_goal.get("B", [])]
    C = [g["score"] for g in per_goal.get("C", [])]
    if A and B:
        return round(0.6 * A[0] + 0.4 * sum(B) / len(B))
    if A:
        return A[0]
    if B:
        return round(sum(B) / len(B))
    if C:
        return round(sum(C) / len(C))
    return None


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " e " + items[-1]


def describe(score: int, per_goal: dict[str, list[dict]]) -> str:
    parts = [f"Valore per i tuoi obiettivi: {score}/100."]
    for tier in "AB":
        for g in per_goal.get(tier, []):
            if g.get("goal_day"):
                parts.append(f"Era {g['name']}: il valore dipende solo da come l'hai eseguita.")
                continue
            s = f"Per {g['name']} ({g['score']}/100)"
            if g["top"]:
                s += f" ha allenato soprattutto {_join([CAP_LABELS[c] for c in g['top']])}."
                if g.get("weakest") in g["top"]:
                    s += f" Bene: {CAP_LABELS[g['weakest']]} è la capacità in cui sei più lontano dall'obiettivo."
                elif g.get("weakest"):
                    s += f" La capacità in cui sei più lontano è {CAP_LABELS[g['weakest']]}."
            else:
                s += " ha dato uno stimolo poco utile."
                if g.get("weakest"):
                    s += f" Ti serve di più {CAP_LABELS[g['weakest']]}."
            if g["timing"]:
                s += " Valore ridotto: " + " e ".join(g["timing"]) + "."
            parts.append(s)
    return " ".join(parts)


def score_activity(a: dict, goals: list[dict], history: list[dict], zones, exec_score: int | None,
                   wtype: str | None, ctl: float, atl: float, hr: dict) -> tuple[int | None, dict | None]:
    """(score unico, dettaglio) per un'attività. None se non ci sono obiettivi."""
    day = _day(a)
    act = active_goals(goals, day)
    if not any(act.values()):
        return None, None
    current = capacities(history, day, hr.get("hr_max"), hr.get("hr_rest"), hr.get("lthr"))
    per = {t: [v for g in gs for v in [goal_value(a, g, current, zones, exec_score, wtype, ctl, atl)] if v]
           for t, gs in act.items()}
    score = combine(per)
    if score is None:
        return None, None
    detail = {"score": score, "text": describe(score, per),
              "goals": [g for t in "ABC" for g in per[t]]}
    return score, detail


def _candidates(req_long: float, climb_goal: bool) -> list[tuple[str, str, dict, list[float] | None, str | None]]:
    """Sedute tipo da confrontare per domani: (chiave, titolo, attività finta, zone in s, tipo)."""
    m = 60
    lk = max(12.0, round(req_long * 0.85))
    dplus = round(lk * 25) if climb_goal else 100
    km = max(8.0, round(lk - dplus / 100))
    return [
        ("easy", "Facile 60' in Z1-Z2", {"sport": "running", "distance_m": 9000, "duration_s": 60 * m, "elevation_gain_m": 60},
         [20 * m, 40 * m, 0, 0, 0], "easy"),
        ("long", f"Lungo {km:.0f} km" + (f" con {dplus} m D+" if climb_goal else ""),
         {"sport": "trail_running" if climb_goal else "running", "distance_m": km * 1000,
          "duration_s": lk * 7.5 * m, "elevation_gain_m": dplus}, [lk * 2 * m, lk * 5 * m, lk * 0.4 * m, 0, 0], "long"),
        ("hill", "Salita facile, 800 m D+", {"sport": "trail_running", "distance_m": 12000, "duration_s": 120 * m,
                                            "elevation_gain_m": 800}, [30 * m, 80 * m, 10 * m, 0, 0], "easy"),
        ("tempo", "Medio: 3 × 10' in Z4", {"sport": "running", "distance_m": 11000, "duration_s": 65 * m, "elevation_gain_m": 50},
         [15 * m, 15 * m, 5 * m, 30 * m, 0], "tempo"),
        ("intervals", "Ripetute: 6 × 3' in Z5", {"sport": "running", "distance_m": 10000, "duration_s": 60 * m, "elevation_gain_m": 40},
         [20 * m, 15 * m, 4 * m, 6 * m, 15 * m], "intervals"),
        ("strength", "Forza / CrossFit", {"sport": "strength_training", "duration_s": 60 * m}, None, None),
    ]


def suggestions(goals: list[dict], history: list[dict], day: date, hr: dict, ctl: float, atl: float) -> list[dict]:
    """Valore atteso di alcune sedute tipo per `day`, dalla più utile. Esecuzione ipotizzata buona (85)."""
    act = active_goals(goals, day)
    ref = (act["A"] or act["B"] or act["C"] or [None])[0]
    if not ref:
        return []
    current = capacities(history, day, hr.get("hr_max"), hr.get("hr_rest"), hr.get("lthr"))
    req = demand(ref, current)["required"]
    hard_types = ("long", "tempo", "intervals", "race")
    last_hard = max((_day(h) for h in history if h.get("workout_type") in hard_types and _day(h) < day), default=None)
    recent_hard = last_hard is not None and (day - last_hard).days <= 2
    out = []
    for key, title, a, zones, wtype in _candidates(req.get("durability", 25), "climb" in req):
        a = {**a, "id": key, "start_time": day.isoformat()}
        per = {t: [v for g in gs for v in [goal_value(a, g, current, zones, 85, wtype, ctl, atl)] if v]
               for t, gs in act.items()}
        sc = combine(per)
        if sc is None:
            continue
        top = next((g["top"] for t in "AB" for g in per[t]), [])
        timing = list(next((g["timing"] for t in "AB" for g in per[t] if g["timing"]), []))
        if recent_hard and wtype in hard_types:
            # Due sedute dure di fila: meglio alternare (polarizzato, Uphill Athlete).
            sc = round(sc * 0.75)
            timing.append("hai già fatto una seduta dura negli ultimi 2 giorni")
        out.append({"key": key, "title": title, "score": sc, "trains": top, "timing": timing})
    out.sort(key=lambda x: -x["score"])
    tsb = ctl - atl
    if ctl > 0 and tsb < -25:
        out.insert(0, {"key": "rest", "title": "Riposo o recupero 30'", "score": None, "trains": [],
                       "timing": ["sei molto affaticato: prima recupera"]})
    return out


def snapshot(goals: list[dict], history: list[dict], day: date, hr: dict,
             ctl: float = 0.0, atl: float = 0.0) -> dict:
    """Capacità di oggi, gap per gli obiettivi A e B e sedute consigliate per domani."""
    current = capacities(history, day + timedelta(days=1), hr.get("hr_max"), hr.get("hr_rest"), hr.get("lthr"))
    act = active_goals(goals, day)
    out_goals = []
    for t in "AB":
        for g in act[t]:
            u, gp, d = utility_weights(g, current, day)
            if not u:
                continue
            out_goals.append({"id": g.get("id"), "name": g.get("name"), "tier": t,
                              "weights": {c: round(v, 3) for c, v in u.items()},
                              "required": {c: round(v, 1) for c, v in d["required"].items()},
                              "gaps": {c: round(v, 2) for c, v in gp.items()},
                              "focus": sorted(u, key=u.get, reverse=True)[:2]})
    tomorrow = day + timedelta(days=1)
    return {"as_of": day.isoformat(),
            "values": {c: (round(v, 1) if v is not None else None) for c, v in current.items()},
            "goals": out_goals,
            "tomorrow": {"day": tomorrow.isoformat(), "options": suggestions(goals, history, tomorrow, hr, ctl, atl)}}
