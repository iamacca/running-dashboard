"""Estrae dal file .FIT i campioni secondo-per-secondo e i lap."""
import io

import fitdecode


def parse_fit(data: bytes) -> dict:
    records, laps = [], []
    with fitdecode.FitReader(io.BytesIO(data)) as fit:
        for frame in fit:
            if not isinstance(frame, fitdecode.FitDataMessage):
                continue
            if frame.name == "record":
                rec = {}
                for f in ("timestamp", "heart_rate", "enhanced_speed", "speed", "distance", "cadence"):
                    if frame.has_field(f):
                        rec[f] = frame.get_value(f)
                if "timestamp" in rec:
                    rec["speed"] = rec.pop("enhanced_speed", None) or rec.get("speed")
                    records.append(rec)
            elif frame.name == "lap":
                lap = {}
                for f in ("total_distance", "total_timer_time", "avg_heart_rate", "max_heart_rate", "enhanced_avg_speed", "avg_speed"):
                    if frame.has_field(f):
                        lap[f] = frame.get_value(f)
                speed = lap.get("enhanced_avg_speed") or lap.get("avg_speed")
                laps.append({
                    "distance_m": lap.get("total_distance"),
                    "duration_s": lap.get("total_timer_time"),
                    "avg_hr": lap.get("avg_heart_rate"),
                    "max_hr": lap.get("max_heart_rate"),
                    "pace_s_per_km": 1000 / speed if speed else None,
                })
    return {"records": records, "laps": laps}
