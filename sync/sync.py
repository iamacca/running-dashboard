"""Sync notturno: Garmin -> analisi -> Supabase.

Uso:
  python sync.py                 # ultimi 3 giorni
  python sync.py --days 365      # import storico
  python sync.py --reanalyze     # ricalcola i paragrafi di tutte le attività già salvate
"""
import argparse
from datetime import date, datetime, timedelta, timezone

import analysis as an
from fit_parser import parse_fit
from garmin_client import GarminPersonalAPI, is_running, normalize
from supabase_client import Supabase


def analyse_and_save(db: Supabase, acts: list[dict], fits: dict[str, dict]) -> None:
    settings_row = (db.select("athlete_settings", {"id": "eq.1"}) or [None])[0]
    history = db.select("activities", {"select": "id,start_time,max_hr,trimp", "order": "start_time.asc"})
    s = an.Settings.from_row(settings_row).filled(history + acts)
    bounds = an.zone_bounds(s)

    races = db.select("races", {"order": "race_date.asc"})
    race_dates = {date.fromisoformat(r["race_date"]) for r in races}
    planned = db.select("planned_workouts", {"select": "*"})
    planned_by_day = {p["day"]: p for p in planned}

    daily = {}
    for h in history:
        if h.get("trimp"):
            d = date.fromisoformat(h["start_time"][:10])
            daily[d] = daily.get(d, 0) + h["trimp"]

    for a in sorted(acts, key=lambda x: x["start_time"]):
        fit = fits.get(a["id"], {"records": [], "laps": a.get("laps") or []})
        day = date.fromisoformat(str(a["start_time"])[:10])
        zones = an.zone_seconds(fit["records"], bounds, a.get("avg_hr"), a.get("duration_s"))
        p = planned_by_day.get(day.isoformat())
        wtype = an.classify(a, zones, fit["laps"], race_dates, p)
        decoup = an.decoupling(fit["records"])
        t = an.trimp(a.get("duration_s"), a.get("avg_hr"), s)

        start = min(daily) if daily else day
        load = an.load_series(daily, start, day - timedelta(days=1)) if day > start else {}
        ctl, atl = load.get(day - timedelta(days=1), (0.0, 0.0))
        next_race = next((r for r in races if date.fromisoformat(r["race_date"]) > day), None)
        score, text = an.effectiveness(a, wtype, zones, decoup, p, ctl, atl, next_race)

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
        if t:
            daily[day] = daily.get(day, 0) + t
        db.upsert("activities", a, on_conflict="id")
        if p and not p.get("completed_activity_id"):
            db.update("planned_workouts", {"id": p["id"]}, {"completed_activity_id": a["id"]})
        print(f"{day} {wtype:9s} {score:3d}/100  {a.get('name')}")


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
        analyse_and_save(db, acts, {})
        return

    g = GarminPersonalAPI()
    end = datetime.now(timezone.utc)
    acts, fits = [], {}
    # La finestra massima per richiesta nelle API Garmin è di solito 24h: procediamo a giorni.
    for i in range(args.days, 0, -1):
        s = end - timedelta(days=i)
        for summary in g.activities(s, s + timedelta(days=1)):
            if not is_running(summary):
                continue
            a = normalize(summary)
            acts.append(a)
            raw_fit = g.fit_file(a["id"])
            if raw_fit:
                fits[a["id"]] = parse_fit(raw_fit)
    # dedup
    acts = list({a["id"]: a for a in acts}.values())
    print(f"{len(acts)} corse trovate")
    analyse_and_save(db, acts, fits)


if __name__ == "__main__":
    main()
