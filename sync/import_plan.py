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


def main(path: str):
    plan = json.load(open(path, encoding="utf-8"))
    db = Supabase()
    month = plan["month"] + "-01"
    row = db.upsert("training_plans", {"month": month, "summary": plan.get("summary")}, on_conflict="month")[0]
    db.delete("planned_workouts", {"plan_id": row["id"]})
    rows = [{**w, "plan_id": row["id"]} for w in plan["workouts"]]
    db.upsert("planned_workouts", rows)
    print(f"Piano {plan['month']}: {len(rows)} sedute importate")


if __name__ == "__main__":
    main(sys.argv[1])
