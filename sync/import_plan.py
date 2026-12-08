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
    db.delete("planned_workouts", {"plan_id": row["id"]})
    cols = ("day", "workout_type", "title", "description", "target_distance_km",
            "target_duration_min", "target_pace", "target_hr_zone")
    rows = [{**{k: w.get(k) for k in cols}, "plan_id": row["id"]} for w in plan["workouts"]]
    db.upsert("planned_workouts", rows)
    print(f"Piano {plan['month']}: {len(rows)} sedute importate")


if __name__ == "__main__":
    main(sys.argv[1])
