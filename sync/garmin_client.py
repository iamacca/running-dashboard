"""Client per la Garmin Connect Personal API (pull-only).

Il token si genera da Garmin Connect -> Impostazioni -> Personal API Token
(connect.garmin.com/app/settings/personalApiToken) e va messo nei GitHub Secrets.

NOTA: Garmin non pubblica ancora la documentazione dei percorsi della Personal API.
Base URL ed endpoint sono quindi configurabili via variabili d'ambiente e vanno
confermati appena vediamo la pagina del token. La normalizzazione usa i nomi di
campo dell'Activity API ufficiale di Garmin (summary JSON).
"""
import os
from datetime import datetime, timezone

import requests

RUNNING_TYPES = {
    "RUNNING", "TRAIL_RUNNING", "TREADMILL_RUNNING", "TRACK_RUNNING",
    "STREET_RUNNING", "INDOOR_RUNNING", "VIRTUAL_RUN", "ULTRA_RUN",
}


class GarminPersonalAPI:
    def __init__(self):
        self.base = os.environ.get("GARMIN_API_BASE", "").rstrip("/")
        self.activities_path = os.environ.get("GARMIN_ACTIVITIES_PATH", "/activities")
        self.fit_path = os.environ.get("GARMIN_FIT_PATH", "/activities/{id}/fit")
        token = os.environ["GARMIN_TOKEN"]
        if not self.base:
            raise SystemExit("GARMIN_API_BASE non configurato: vedi README, sezione Garmin.")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json"})

    def activities(self, start: datetime, end: datetime) -> list[dict]:
        """Riepiloghi delle attività tra start e end (UTC)."""
        params = {
            "uploadStartTimeInSeconds": int(start.timestamp()),
            "uploadEndTimeInSeconds": int(end.timestamp()),
        }
        r = self.s.get(self.base + self.activities_path, params=params, timeout=60)
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else data.get("activities", [])

    def fit_file(self, activity_id: str) -> bytes | None:
        try:
            r = self.s.get(self.base + self.fit_path.format(id=activity_id), timeout=120)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            return None


def _first(d: dict, *keys):
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def is_running(summary: dict) -> bool:
    t = str(_first(summary, "activityType", "activityTypeKey") or "").upper()
    return t in RUNNING_TYPES or "RUN" in t


def normalize(summary: dict) -> dict:
    """Converte un riepilogo Garmin nel formato della tabella `activities`."""
    start = _first(summary, "startTimeInSeconds")
    start_time = (
        datetime.fromtimestamp(start, tz=timezone.utc).isoformat()
        if start is not None
        else _first(summary, "startTimeGMT", "startTime")
    )
    distance = _first(summary, "distanceInMeters", "distance")
    duration = _first(summary, "movingDurationInSeconds", "durationInSeconds", "duration")
    pace = duration / (distance / 1000) if distance and duration else None
    return {
        "id": str(_first(summary, "activityId", "summaryId")),
        "start_time": start_time,
        "name": _first(summary, "activityName", "activityType"),
        "sport": str(_first(summary, "activityType", "activityTypeKey") or "").lower(),
        "distance_m": distance,
        "duration_s": duration,
        "elapsed_s": _first(summary, "durationInSeconds", "elapsedDuration"),
        "elevation_gain_m": _first(summary, "totalElevationGainInMeters", "elevationGain"),
        "avg_hr": _first(summary, "averageHeartRateInBeatsPerMinute", "averageHR"),
        "max_hr": _first(summary, "maxHeartRateInBeatsPerMinute", "maxHR"),
        "avg_cadence": _first(summary, "averageRunCadenceInStepsPerMinute", "averageRunningCadenceInStepsPerMinute"),
        "avg_pace_s_per_km": pace,
        "training_effect_aerobic": _first(summary, "aerobicTrainingEffect"),
        "training_effect_anaerobic": _first(summary, "anaerobicTrainingEffect"),
        "vo2max": _first(summary, "vO2MaxValue", "vo2Max"),
        "raw": summary,
    }
