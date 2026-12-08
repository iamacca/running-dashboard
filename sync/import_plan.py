"""Importa un piano mensile da plans/YYYY-MM.json in Supabase.

Formato:
{
  "month": "2027-01",
  "summary": "Obiettivo del mese...",
  "workouts": [
    {"day": "2027-01-04", "workout_type": "easy", "title": "Corsa facile",
     "description": "...", "target_distance_km": 8, "target_pace": "5:45-6:00/km",
     "target_hr_zone": "Z2"}
  ]
}
"""
import json
import sys

from supabase_client import Supabase


TYPES = {"easy", "long", "tempo", "intervals", "recovery", "rest", "race"}


def validate(plan: dict) -> None:
    """Ferma l'import se il piano è malformato, prima di toccare Supabase."""
    month = plan.get("month", "")
    if len(month) != 7 or month[4] != "-":
        raise SystemExit("month deve essere YYYY-MM")
    for i, w in enumerate(plan.get("workouts") or []):
        if not str(w.get("day", "")).startswith(month):
            raise SystemExit(f"seduta {i + 1}: giorno fuori dal mese")
        if w.get("workout_type") not in TYPES:
            raise SystemExit(f"seduta {i + 1}: workout_type non valido")
        if not w.get("title"):
            raise SystemExit(f"seduta {i + 1}: manca il titolo")
    if not plan.get("workouts"):
        raise SystemExit("nessuna seduta nel piano")


def apply_moves(workouts: list[dict], old: list[dict]) -> list[dict]:
    """Riporta sul piano nuovo le sedute spostate da Andrea.

    Se il coach ha già messo la seduta nel giorno nuovo, scrive `original_day` nel JSON e qui
    non si tocca nulla. Se invece il piano nuovo ha ancora, nel giorno originale, una seduta
    con lo stesso titolo e tipo, la si sposta di nuovo nel giorno scelto da Andrea.
    Se il coach ha cambiato la seduta (titolo o tipo diversi), vale il piano nuovo.
    """
    moves = {(str(w["original_day"]), w["title"], w["workout_type"]): str(w["day"])
             for w in old if w.get("original_day") and str(w["original_day"]) != str(w["day"])}
    out = []
    for w in workouts:
        w = dict(w)
        key = (str(w.get("day")), w.get("title"), w.get("workout_type"))
        if not w.get("original_day") and key in moves:
            w["original_day"], w["day"] = w["day"], moves[key]
        out.append(w)
    return out


def main(path: str):
    plan = json.load(open(path, encoding="utf-8"))
    validate(plan)
    db = Supabase()
    month = plan["month"] + "-01"
    row = db.upsert("training_plans", {"month": month, "summary": plan.get("summary")}, on_conflict="month")[0]
    # La revisione settimanale riscrive il piano: conserva i collegamenti alle corse già fatte
    # e gli spostamenti fatti dalla dashboard.
    try:
        old = db.select("planned_workouts", {"select": "day,title,workout_type,completed_activity_id,original_day",
                                             "plan_id": f"eq.{row['id']}"})
        can_move = True
    except RuntimeError:  # migrazione 2026-12-08_move_workouts.sql non ancora eseguita
        old = db.select("planned_workouts", {"select": "day,title,workout_type,completed_activity_id",
                                             "plan_id": f"eq.{row['id']}"})
        can_move = False
    workouts = apply_moves(plan["workouts"], old)
    done = {(str(w["day"]), w["title"]): w["completed_activity_id"] for w in old if w.get("completed_activity_id")}
    done_day = {str(w["day"]): w["completed_activity_id"] for w in old
                if w.get("completed_activity_id") and w.get("workout_type") != "rest"}
    db.delete("planned_workouts", {"plan_id": row["id"]})
    cols = ("day", "workout_type", "title", "description", "target_distance_km",
            "target_duration_min", "target_pace", "target_hr_zone") + (("original_day",) if can_move else ())
    rows = [{**{k: w.get(k) for k in cols}, "plan_id": row["id"],
             "completed_activity_id": (done.get((str(w["day"]), w["title"])) or done_day.get(str(w["day"])))
             if w.get("workout_type") != "rest" else None}
            for w in workouts]
    saved = db.upsert("planned_workouts", rows)
    for w in saved or []:
        if w.get("completed_activity_id"):
            db.update("activities", {"id": w["completed_activity_id"]}, {"planned_workout_id": w["id"]})
    print(f"Piano {plan['month']}: {len(rows)} sedute importate, {len(done)} già fatte collegate")


if __name__ == "__main__":
    main(sys.argv[1])
