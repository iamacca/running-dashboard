"""Riepilogo di un mese di corsa per chi scrive il piano del mese dopo.

Solo dati Garmin (la tabella activities arriva solo da Garmin): i dati Strava non
vanno mai dati a un modello AI. Niente nomi di attività né luoghi.

Uso:
  python month_summary.py --month 2026-11 --out ../inbox/2026-11.json
  python month_summary.py --out riepilogo.json      # mese appena finito

Il file va scritto SOLO in un posto privato: il repo pubblico e i log delle Action
sono visibili a tutti. A schermo stampa solo conteggi.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone

import analysis as an

WEEKS_HISTORY = 12


def _d(s: str) -> date:
    return date.fromisoformat(str(s)[:10])


def _month_bounds(month: str) -> tuple[date, date]:
    first = date.fromisoformat(month + "-01")
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first, nxt - timedelta(days=1)


def _r(x, n=1):
    return None if x is None else round(x, n)


def build_summary(month: str, activities: list[dict], races: list[dict], settings: dict | None,
                  plans: list[dict], planned: list[dict]) -> dict:
    first, last = _month_bounds(month)
    # Mese in corso (revisione settimanale): i conti si fermano a oggi.
    as_of = min(last, datetime.now(timezone.utc).date())
    everything = sorted(activities, key=lambda a: a["start_time"])
    is_run = lambda a: "run" in (a.get("sport") or "running").lower()  # noqa: E731
    acts = [a for a in everything if is_run(a)]
    others = [a for a in everything if not is_run(a)]
    in_month = [a for a in acts if first <= _d(a["start_time"]) <= last]
    km = lambda a: (a.get("distance_m") or 0) / 1000  # noqa: E731

    # Volume settimanale (lunedì-domenica) delle ultime settimane fino a fine mese
    last_monday = as_of - timedelta(days=as_of.weekday())
    weeks = []
    for i in range(WEEKS_HISTORY - 1, -1, -1):
        start = last_monday - timedelta(weeks=i)
        end = start + timedelta(days=6)
        wk = [a for a in acts if start <= _d(a["start_time"]) <= end]
        wk_other = [a for a in others if start <= _d(a["start_time"]) <= end]
        weeks.append({
            "week_start": start.isoformat(),
            "km": _r(sum(km(a) for a in wk)),
            "runs": len(wk),
            "long_run_km": _r(max((km(a) for a in wk), default=0)),
            "trimp": _r(sum(a.get("trimp") or 0 for a in wk), 0),
            "elevation_m": _r(sum(a.get("elevation_gain_m") or 0 for a in wk), 0),
            "other_sports_hours": _r(sum(a.get("duration_s") or 0 for a in wk_other) / 3600),
            "other_sports_trimp": _r(sum(a.get("trimp") or 0 for a in wk_other), 0),
            "total_trimp": _r(sum(a.get("trimp") or 0 for a in wk + wk_other), 0),
            "run_hours": _r(sum(a.get("duration_s") or 0 for a in wk) / 3600),
        })

    # Forma e fatica a fine mese
    daily: dict[date, float] = {}
    for a in everything:
        if a.get("trimp"):
            daily[_d(a["start_time"])] = daily.get(_d(a["start_time"]), 0) + a["trimp"]
    ctl = atl = None
    if daily and min(daily) <= as_of:
        series = an.load_series(daily, min(daily), as_of)
        ctl, atl = series[as_of]

    by_type: dict[str, dict] = {}
    zones = [0.0] * 5
    for a in in_month:
        t = by_type.setdefault(a.get("workout_type") or "unknown", {"runs": 0, "km": 0.0})
        t["runs"] += 1
        t["km"] += km(a)
        for i, z in enumerate(a.get("hr_zone_s") or []):
            if i < 5:
                zones[i] += z or 0
    for t in by_type.values():
        t["km"] = _r(t["km"])
    ztot = sum(zones)

    easy = [a for a in in_month if a.get("workout_type") in ("easy", "recovery") and a.get("avg_pace_s_per_km")]
    scores = [a["effectiveness_score"] for a in in_month if a.get("effectiveness_score") is not None]

    # Piano del mese e aderenza
    plan = next((p for p in plans if str(p["month"])[:7] == month), None)
    plan_part = None
    if plan:
        items = [w for w in planned if w.get("plan_id") == plan["id"]]
        runs_planned = [w for w in items if w.get("workout_type") not in ("rest",)]
        done = [w for w in runs_planned if w.get("completed_activity_id")]
        due = [w for w in runs_planned if _d(w["day"]) < as_of]
        plan_part = {
            "summary": plan.get("summary"),
            "sessions_planned": len(runs_planned),
            "sessions_due": len(due),
            "sessions_completed": len(done),
            "km_planned": _r(sum(w.get("target_distance_km") or 0 for w in runs_planned)),
            "missed": [{"day": w["day"], "type": w["workout_type"], "title": w.get("title")}
                       for w in runs_planned if not w.get("completed_activity_id") and _d(w["day"]) < as_of],
            # Sedute spostate da Andrea dalla dashboard: il coach le lascia nel giorno nuovo.
            "moved": [{"from": w["original_day"], "to": w["day"], "type": w["workout_type"], "title": w.get("title")}
                      for w in runs_planned if w.get("original_day") and w["original_day"] != w["day"]],
        }

    horizon = last + timedelta(days=200)
    upcoming = [{
        "name": r.get("name"),
        "date": r["race_date"],
        "days_from_month_end": (_d(r["race_date"]) - last).days,
        "distance_km": r.get("distance_km"),
        "terrain": r.get("terrain") or "road",
        "elevation_gain_m": r.get("elevation_gain_m"),
        "priority": r.get("priority"),
        "goal": an.fmt_dur(r["goal_time_s"]) if r.get("goal_time_s") else None,
        "notes": r.get("notes"),
    } for r in races if last < _d(r["race_date"]) <= horizon]
    recent_results = [{
        "date": r["race_date"], "distance_km": r.get("distance_km"), "priority": r.get("priority"),
        "terrain": r.get("terrain") or "road", "elevation_gain_m": r.get("elevation_gain_m"),
        "goal": an.fmt_dur(r["goal_time_s"]) if r.get("goal_time_s") else None,
        "result": an.fmt_dur(r["result_time_s"]) if r.get("result_time_s") else None,
    } for r in races if last - timedelta(days=120) <= _d(r["race_date"]) <= last]

    other_month: dict[str, dict] = {}
    for a in others:
        if first <= _d(a["start_time"]) <= last:
            o = other_month.setdefault(a.get("sport") or "other", {"sessions": 0, "hours": 0.0, "trimp": 0.0})
            o["sessions"] += 1
            o["hours"] += (a.get("duration_s") or 0) / 3600
            o["trimp"] += a.get("trimp") or 0
    for o in other_month.values():
        o["hours"], o["trimp"] = _r(o["hours"]), _r(o["trimp"], 0)

    vo2 = [a["vo2max"] for a in acts if a.get("vo2max")]
    s = settings or {}
    return {
        "month": month,
        "as_of": as_of.isoformat(),
        "source": "garmin",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "athlete": {
            "hr_max": s.get("hr_max"), "hr_rest": s.get("hr_rest"), "lthr": s.get("lthr"),
            "threshold_pace": an.fmt_pace(s.get("threshold_pace_s_per_km")) if s.get("threshold_pace_s_per_km") else None,
            "vo2max_latest": vo2[-1] if vo2 else None,
            "utmb_index": s.get("utmb_index"), "itra_score": s.get("itra_score"),
            "weekly_schedule": s.get("weekly_schedule"),
        },
        "month_totals": {
            "runs": len(in_month),
            "km": _r(sum(km(a) for a in in_month)),
            "hours": _r(sum(a.get("duration_s") or 0 for a in in_month) / 3600),
            "elevation_m": _r(sum(a.get("elevation_gain_m") or 0 for a in in_month), 0),
            "longest_run_km": _r(max((km(a) for a in in_month), default=0)),
            "by_type": by_type,
            "hr_zone_share_pct": [_r(z / ztot * 100, 0) for z in zones] if ztot else None,
            "easy_avg_pace": an.fmt_pace(sum(a["avg_pace_s_per_km"] for a in easy) / len(easy)) if easy else None,
            "easy_avg_hr": _r(sum(a["avg_hr"] for a in easy if a.get("avg_hr")) / max(1, sum(1 for a in easy if a.get("avg_hr"))), 0) if easy else None,
            "effectiveness_avg": _r(sum(scores) / len(scores), 0) if scores else None,
        },
        "other_sports_month": other_month,
        "load_at_month_end": {"fitness_ctl": _r(ctl), "fatigue_atl": _r(atl),
                              "form_tsb": _r(ctl - atl) if ctl is not None else None},
        "weekly_history": weeks,
        "runs": [{
            "date": str(a["start_time"])[:10],
            "type": a.get("workout_type"),
            "km": _r(km(a), 2),
            "duration": an.fmt_dur(a["duration_s"]) if a.get("duration_s") else None,
            "pace": an.fmt_pace(a.get("avg_pace_s_per_km")) if a.get("avg_pace_s_per_km") else None,
            "avg_hr": _r(a.get("avg_hr"), 0),
            "elevation_m": _r(a.get("elevation_gain_m"), 0),
            "decoupling_pct": _r(a.get("decoupling_pct")),
            "trimp": _r(a.get("trimp"), 0),
            "effectiveness": a.get("effectiveness_score"),
        } for a in in_month],
        "plan": plan_part,
        "upcoming_races": upcoming,
        "recent_race_results": recent_results,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", help="YYYY-MM; default: il mese appena finito")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not args.month:
        prev = datetime.now(timezone.utc).date().replace(day=1) - timedelta(days=1)
        args.month = prev.strftime("%Y-%m")

    from supabase_client import Supabase
    db = Supabase()
    first, _ = _month_bounds(args.month)
    since = (first - timedelta(weeks=WEEKS_HISTORY + 26)).isoformat()
    acts = db.select("activities", {
        "select": "start_time,sport,distance_m,duration_s,elevation_gain_m,avg_hr,avg_pace_s_per_km,vo2max,"
                  "workout_type,trimp,hr_zone_s,decoupling_pct,effectiveness_score",
        "start_time": f"gte.{since}", "order": "start_time.asc"})
    races = db.select("races", {"order": "race_date.asc"})
    settings = (db.select("athlete_settings", {"id": "eq.1"}) or [None])[0]
    plans = db.select("training_plans", {"select": "*"})
    planned = db.select("planned_workouts", {"select": "*"})

    out = build_summary(args.month, acts, races, settings, plans, planned)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"Riepilogo {args.month}: {out['month_totals']['runs']} corse, {len(out['upcoming_races'])} gare in arrivo")


if __name__ == "__main__":
    main()
