"""Client per la Garmin Connect Personal API, tramite la libreria ufficiale di Garmin
(github.com/garmin/connect-personal-api-python).

La chiave si crea da Garmin Connect -> Impostazioni -> Personal API Key
(connect.garmin.com/app/settings/personalApiToken) e va nel GitHub Secret
GARMIN_PERSONAL_API_KEY. A ogni esecuzione la chiave viene scambiata con un
token temporaneo; nessun token viene salvato nel repo.
"""
import io
import os
import zipfile
from datetime import date, datetime, timezone

from garmin_personal_api import GarminPersonalApiClient, PersonalApiAuthenticator

PAGE = 100


class GarminPersonalAPI:
    def __init__(self):
        key = os.environ.get("GARMIN_PERSONAL_API_KEY", "").strip()
        if not key:
            raise SystemExit("Manca il secret GARMIN_PERSONAL_API_KEY.")
        with PersonalApiAuthenticator() as auth:
            token = auth.obtain_token(key)
        self.client = GarminPersonalApiClient(token.access_token)

    def activities(self, start: date, end: date) -> list[dict]:
        """Tutte le attività (di ogni sport) tra start e end (inclusi)."""
        out, offset = [], 0
        while True:
            page = self.client.search_activities(
                start=offset, limit=PAGE, start_date=start, end_date=end
            ) or []
            out.extend(page)
            if len(page) < PAGE:
                return out
            offset += PAGE

    def hr_settings(self) -> dict:
        """FC massima, a riposo, di soglia e passo di soglia da Garmin (quelli disponibili).

        - zone FC impostate su Garmin: FC max, riposo, soglia
        - profilo utente: soglia e passo di soglia rilevati dall'orologio (più aggiornati)
        - riepiloghi giornalieri: FC a riposo reale, mediana degli ultimi 7 giorni
        """
        out: dict = {}
        try:
            data = self.client.get_heart_rate_zones() or []
            items = data if isinstance(data, list) else [data]
            items.sort(key=lambda z: 0 if str(z.get("sport", "")).upper() == "RUNNING" else 1)
            for z in items:
                if z.get("maxHeartRateUsed"):
                    out = {
                        "hr_max": z.get("maxHeartRateUsed"),
                        "hr_rest": z.get("restingHeartRateUsed") or z.get("restingHrAutoUpdateUsed"),
                        "lthr": z.get("lactateThresholdHeartRateUsed"),
                    }
                    break
        except Exception as e:
            print(f"  Zone FC Garmin non disponibili: {type(e).__name__}")
        try:
            prof = self.client.get_user_profile_settings() or {}
            ud = prof.get("userData", prof) if isinstance(prof, dict) else {}
            if ud.get("lactateThresholdHeartRate"):
                out["lthr"] = ud["lactateThresholdHeartRate"]
            spd = ud.get("lactateThresholdSpeed")
            if spd:
                spd = float(spd)
                spd = spd * 10 if spd < 1.5 else spd  # Garmin a volte la salva in decimi di m/s
                if 1.5 <= spd <= 7:
                    out["threshold_pace_s_per_km"] = round(1000 / spd)
        except Exception as e:
            print(f"  Profilo Garmin non disponibile: {type(e).__name__}")
        try:
            today = datetime.now(timezone.utc).date()
            from datetime import timedelta
            res = self.client.get_daily_summaries(today - timedelta(days=7), today) or {}
            rows = res.get("data", res) if isinstance(res, dict) else res
            vals = sorted(r["restingHeartRate"] for r in rows or [] if isinstance(r, dict) and r.get("restingHeartRate"))
            if vals:
                out["hr_rest"] = vals[len(vals) // 2]
        except Exception as e:
            print(f"  Riepiloghi giornalieri Garmin non disponibili: {type(e).__name__}")
        return {k: v for k, v in out.items() if v}

    def fit_file(self, activity_id: str) -> bytes | None:
        """File originale dell'attività (ZIP con dentro il .FIT)."""
        try:
            data = self.client.download_activity(activity_id)
        except Exception as e:  # file non disponibile: si analizza solo il riepilogo
            print(f"  FIT non disponibile: {type(e).__name__}")
            return None
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                fits = [n for n in z.namelist() if n.lower().endswith(".fit")]
                return z.read(fits[0]) if fits else None
        return data


def _first(d: dict, *keys):
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def _type_key(summary: dict) -> str:
    t = summary.get("activityType")
    if isinstance(t, dict):
        t = t.get("typeKey")
    return str(t or "").lower()


def is_run_sport(sport: str | None) -> bool:
    return "run" in (sport or "").lower()


def is_running(summary: dict) -> bool:
    return is_run_sport(_type_key(summary))


def _start_time(summary: dict) -> str:
    gmt = summary.get("startTimeGMT")
    if gmt:  # "2026-08-01 07:00:00" in UTC
        return datetime.fromisoformat(gmt.replace(" ", "T")).replace(tzinfo=timezone.utc).isoformat()
    if summary.get("startTimeInSeconds") is not None:
        return datetime.fromtimestamp(summary["startTimeInSeconds"], tz=timezone.utc).isoformat()
    return _first(summary, "startTimeLocal", "startTime")


def normalize(summary: dict) -> dict:
    """Converte un riepilogo Garmin nel formato della tabella `activities`."""
    distance = _first(summary, "distance", "distanceInMeters")
    # Nelle attività al chiuso (CrossFit, cardio, nuoto in vasca) Garmin mette movingDuration a 0:
    # si usa la durata totale. Per le corse si preferisce il tempo in movimento, se valido.
    total = _first(summary, "duration", "durationInSeconds", "elapsedDuration")
    moving = summary.get("movingDuration")
    duration = moving if moving and "run" in _type_key(summary) else (total or moving)
    pace = duration / (distance / 1000) if distance and duration and "run" in _type_key(summary) else None
    return {
        "id": str(_first(summary, "activityId", "summaryId")),
        "start_time": _start_time(summary),
        "name": _first(summary, "activityName"),
        "sport": _type_key(summary),
        "distance_m": distance,
        "duration_s": duration,
        "elapsed_s": _first(summary, "elapsedDuration", "duration"),
        "elevation_gain_m": _first(summary, "elevationGain", "totalElevationGainInMeters"),
        "avg_hr": _first(summary, "averageHR", "averageHeartRateInBeatsPerMinute"),
        "max_hr": _first(summary, "maxHR", "maxHeartRateInBeatsPerMinute"),
        "avg_cadence": _first(summary, "averageRunningCadenceInStepsPerMinute", "averageRunCadenceInStepsPerMinute"),
        "avg_pace_s_per_km": pace,
        "training_effect_aerobic": _first(summary, "aerobicTrainingEffect"),
        "training_effect_anaerobic": _first(summary, "anaerobicTrainingEffect"),
        "vo2max": _first(summary, "vO2MaxValue"),
        "raw": summary,
    }
