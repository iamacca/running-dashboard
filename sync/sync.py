"""Sync notturno: Garmin -> analisi -> Supabase.

Uso:
  python sync.py                 # ultimi 3 giorni
  python sync.py --days 365      # import storico
  python sync.py --reanalyze     # ricalcola i paragrafi di tutte le attività già salvate
"""
import argparse
from datetime import date, datetime, timedelta, timezone

import analysis as an
import goals as gl
from fit_parser import parse_fit
from garmin_client import GarminPersonalAPI, is_run_sport, is_running, normalize
from supabase_client import Supabase


def analyse_and_save(db: Supabase, acts: list[dict], fits: dict[str, dict], garmin_hr: dict | None = None) -> None:
    settings_row = (db.select("athlete_settings", {"id": "eq.1"}) or [None])[0] or {}
    # Valgono quelli di Garmin (in sola lettura nella dashboard). Se Garmin non risponde si usano
    # gli ultimi letti (garmin_hr) o quelli vecchi inseriti a mano; altrimenti stima dai dati.
    src = {}
    saved = settings_row.get("garmin_hr") or {}
    for k in ("hr_max", "hr_rest", "lthr", "threshold_pace_s_per_km"):
        if (garmin_hr or {}).get(k):
            settings_row[k] = garmin_hr[k]
            src[k] = "Garmin"
        elif saved.get(k):
            settings_row[k] = saved[k]
            src[k] = "Garmin (ultimo letto)"
        elif settings_row.get(k):
            src[k] = "a mano"
    # Solo l'origine nei log (repo pubblico): mai i valori.
    print("Parametri FC:", ", ".join(f"{k} {v}" for k, v in src.items()) or "stimati")
    if garmin_hr:
        # Salvati a parte: la dashboard li mostra in sola lettura.
        try:
            db.update("athlete_settings", {"id": 1}, {"garmin_hr": {**garmin_hr, "updated": date.today().isoformat()}})
        except Exception:
            print("Valori Garmin non salvati: manca la migrazione 2026-12-09_garmin_hr.sql")
    history = db.select("activities", {"select": "id,start_time,sport,duration_s,max_hr,trimp,distance_m,elevation_gain_m,"
                                                 "avg_hr,vo2max,workout_type,decoupling_pct", "order": "start_time.asc"})
    s = an.Settings.from_row(settings_row).filled(history + acts)
    bounds = an.zone_bounds(s)

    goals = db.select("races", {"order": "race_date.asc.nullslast"})
    # Le gare vere (non gli obiettivi personali) servono a riconoscere i giorni di gara.
    races = [r for r in goals if (r.get("kind") or "race") == "race" and r.get("race_date")]
    race_dates = {date.fromisoformat(r["race_date"]) for r in races}
    # Finché la migrazione 2026-12-09_goal_score.sql non è stata eseguita, lo score obiettivo resta spento.
    try:
        db.select("activities", {"select": "goal_score", "limit": "1"})
        goals_on = True
    except Exception:
        goals_on = False
        print("Score obiettivo spento: manca la migrazione 2026-12-09_goal_score.sql")
    hr = {"hr_max": s.hr_max, "hr_rest": s.hr_rest, "lthr": s.lthr}
    # Storico per le capacità: le attività appena analizzate sostituiscono la loro copia nel DB.
    new_ids = {a["id"] for a in acts}
    cap_history = [h for h in history if h["id"] not in new_ids]
    planned = db.select("planned_workouts", {"select": "*"})
    # Un giorno può avere più voci (es. CrossFit "rest" + una corsa spostata lì):
    # per collegare le corse conta la seduta di corsa non ancora fatta.
    planned_by_day: dict[str, dict] = {}
    for p in sorted(planned, key=lambda p: (p.get("workout_type") != "rest", not p.get("completed_activity_id"))):
        planned_by_day[p["day"]] = p

    daily = {}
    for h in history:
        if h.get("trimp"):
            d = date.fromisoformat(h["start_time"][:10])
            daily[d] = daily.get(d, 0) + h["trimp"]

    counts: dict[str, int] = {}
    for a in sorted(acts, key=lambda x: x["start_time"]):
        day = date.fromisoformat(str(a["start_time"])[:10])
        if not is_run_sport(a.get("sport")):
            # Altri sport (CrossFit, nuoto...): carico e efficacia rispetto alla settimana tipo.
            t = an.trimp(a.get("duration_s"), a.get("avg_hr"), s)
            a.update({"trimp": t, "avg_pace_s_per_km": None, "workout_type": None, "hr_zone_s": None,
                      "decoupling_pct": None, "planned_workout_id": None})
            grp = an.sport_group(a.get("sport"))
            same = [h for h in history if an.sport_group(h.get("sport")) == grp and h["start_time"] < str(a["start_time"]) and h["id"] != a["id"]]
            start = min(daily) if daily else day
            load = an.load_series(daily, start, day - timedelta(days=1)) if day > start else {}
            ctl, atl = load.get(day - timedelta(days=1), (0.0, 0.0))
            nxt = planned_by_day.get((day + timedelta(days=1)).isoformat())
            score, text = an.other_effectiveness(a, bounds, same, settings_row.get("weekly_schedule"), nxt, ctl, atl)
            a.update({"effectiveness_score": score, "effectiveness_text": text})
            gscore, gdetail = gl.score_activity(a, goals, cap_history, None, score, None, ctl, atl, hr)
            if goals_on:
                a.update({"goal_score": gscore, "goal_breakdown": gdetail})
            cap_history.append(a)
            if t:
                daily[day] = daily.get(day, 0) + t
            db.upsert("activities", a, on_conflict="id")
            counts["altri sport"] = counts.get("altri sport", 0) + 1
            continue
        fit = fits.get(a["id"], {"records": [], "laps": a.get("laps") or []})
        zones = an.zone_seconds(fit["records"], bounds, a.get("avg_hr"), a.get("duration_s"))
        if not fit["records"] and a.get("hr_zone_s") and sum(1 for z in a["hr_zone_s"] if z) > 1:
            # Senza FIT teniamo le zone già calcolate dal FIT, invece di mettere tutta la corsa
            # nella zona della FC media (che fa sembrare medi anche i facili).
            zones = [float(z) for z in a["hr_zone_s"]]
        p = planned_by_day.get(day.isoformat())
        wtype = an.classify(a, zones, fit["laps"], race_dates, p)
        decoup = an.decoupling(fit["records"]) if fit["records"] else a.get("decoupling_pct")
        t = an.trimp(a.get("duration_s"), a.get("avg_hr"), s)

        start = min(daily) if daily else day
        load = an.load_series(daily, start, day - timedelta(days=1)) if day > start else {}
        ctl, atl = load.get(day - timedelta(days=1), (0.0, 0.0))
        next_race = next((r for r in races if date.fromisoformat(r["race_date"]) > day), None)
        score, text = an.effectiveness(a, wtype, zones, decoup, p, ctl, atl, next_race)
        gscore, gdetail = gl.score_activity(a, goals, cap_history, zones, score, wtype, ctl, atl, hr)

        a.update({
            "workout_type": wtype,
            "trimp": t,
            "hr_zone_s": [round(z) for z in zones],
            "decoupling_pct": decoup,
            "effectiveness_score": score,
            "effectiveness_text": text,
            "laps": fit["laps"] or a.get("laps"),
            "planned_workout_id": p["id"] if p else None,
        })
        if goals_on:
            a.update({"goal_score": gscore, "goal_breakdown": gdetail})
        cap_history.append(a)
        if t:
            daily[day] = daily.get(day, 0) + t
        db.upsert("activities", a, on_conflict="id")
        if p and not p.get("completed_activity_id"):
            db.update("planned_workouts", {"id": p["id"]}, {"completed_activity_id": a["id"]})
        # Il repo è pubblico e i log delle Action sono visibili a tutti: nessun dettaglio personale nei log.
        counts[wtype] = counts.get(wtype, 0) + 1
    # Fotografia di oggi delle capacità e dei gap, per la dashboard e per il coach.
    today = datetime.now(timezone.utc).date()
    if goals_on:
        start = min(daily) if daily else today
        load = an.load_series(daily, start, today) if daily else {}
        ctl, atl = load.get(today, (0.0, 0.0))
        db.update("athlete_settings", {"id": 1}, {"capacities": gl.snapshot(goals, cap_history, today, hr, ctl, atl)})
    print("Analizzate:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nessuna")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--reanalyze", action="store_true")
    args = ap.parse_args()
    db = Supabase()

    if args.reanalyze:
        acts = db.select("activities", {"order": "start_time.asc"})
        for a in acts:
            a.pop("synced_at", None)
        garmin_hr, fits = {}, {}
        try:
            g = GarminPersonalAPI()
            garmin_hr = g.hr_settings()
            # Riscarica i FIT delle corse: senza, le zone FC si perdono e la classificazione sbaglia.
            for a in acts:
                if not is_run_sport(a.get("sport")):
                    continue
                raw_fit = g.fit_file(a["id"])
                if raw_fit:
                    try:
                        fits[a["id"]] = parse_fit(raw_fit)
                    except Exception as e:
                        print(f"  FIT illeggibile: {type(e).__name__}")
            print(f"FIT riscaricati: {len(fits)} su {sum(is_run_sport(a.get('sport')) for a in acts)} corse")
        except SystemExit:
            print("Garmin non raggiungibile: ricalcolo senza FIT")
        analyse_and_save(db, acts, fits, garmin_hr)
        return

    g = GarminPersonalAPI()
    today = datetime.now(timezone.utc).date()
    acts, fits = [], {}
    for summary in g.activities(today - timedelta(days=args.days), today):
        a = normalize(summary)
        acts.append(a)
        if not is_running(summary):
            continue  # il FIT serve solo per l'analisi delle corse
        raw_fit = g.fit_file(a["id"])
        if raw_fit:
            try:
                fits[a["id"]] = parse_fit(raw_fit)
            except Exception as e:
                print(f"  FIT illeggibile: {type(e).__name__}")
    # dedup
    acts = list({a["id"]: a for a in acts}.values())
    print(f"{len(acts)} attività trovate, di cui {sum(is_run_sport(a.get('sport')) for a in acts)} corse")
    analyse_and_save(db, acts, fits, g.hr_settings())


if __name__ == "__main__":
    main()
