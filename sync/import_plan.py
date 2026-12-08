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


def main(path: str):
    plan = json.load(open(path, encoding="utf-8"))
    validate(plan)
    db = Supabase()
    month = plan["month"] + "-01"
    row = db.upsert("training_plans", {"month": month, "summary": plan.get("summary")}, on_conflict="month")[0]
    # La revisione settimanale riscrive il piano: conserva i collegamenti alle corse già fatte.
    old = db.select("planned_workouts", {"select": "day,completed_activity_id", "plan_id": f"eq.{row['id']}"})
    done = {str(w["day"]): w["completed_activity_id"] for w in old if w.get("completed_activity_id")}
    db.delete("planned_workouts", {"plan_id": row["id"]})
    cols = ("day", "workout_type", "title", "description", "target_distance_km",
            "target_duration_min", "target_pace", "target_hr_zone")
    rows = [{**{k: w.get(k) for k in cols}, "plan_id": row["id"],
             "completed_activity_id": done.get(str(w["day"])) if w.get("workout_type") != "rest" else None}
            for w in plan["workouts"]]
    saved = db.upsert("planned_workouts", rows)
    for w in saved or []:
        if w.get("completed_activity_id"):
            db.update("activities", {"id": w["completed_activity_id"]}, {"planned_workout_id": w["id"]})
    print(f"Piano {plan['month']}: {len(rows)} sedute importate, {len(done)} già fatte collegate")


if __name__ == "__main__":
    main(sys.argv[1])
