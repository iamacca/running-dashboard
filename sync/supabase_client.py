"""Accesso minimo a Supabase via REST (PostgREST) con la service_role key.

La service_role key bypassa RLS: deve vivere SOLO nei GitHub Secrets, mai nel browser.
"""
import os

import requests


def _check(r: requests.Response) -> None:
    if not r.ok:
        raise RuntimeError(f"Supabase {r.status_code} su {r.request.method} {r.url.split('?')[0]}: {r.text[:500]}")


class Supabase:
    def __init__(self, url: str | None = None, key: str | None = None):
        self.url = (url or os.environ["SUPABASE_URL"]).rstrip("/") + "/rest/v1"
        key = key or os.environ["SUPABASE_SERVICE_KEY"]
        self.s = requests.Session()
        self.s.headers.update({
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        })

    def select(self, table: str, params: dict | None = None) -> list[dict]:
        r = self.s.get(f"{self.url}/{table}", params=params or {}, timeout=30)
        _check(r)
        return r.json()

    def upsert(self, table: str, rows: list[dict] | dict, on_conflict: str | None = None) -> list[dict]:
        if isinstance(rows, dict):
            rows = [rows]
        if not rows:
            return []
        params = {"on_conflict": on_conflict} if on_conflict else {}
        r = self.s.post(
            f"{self.url}/{table}",
            params=params,
            json=rows,
            headers={"Prefer": "resolution=merge-duplicates,return=representation"},
            timeout=60,
        )
        _check(r)
        return r.json()

    def update(self, table: str, match: dict, values: dict) -> None:
        params = {k: f"eq.{v}" for k, v in match.items()}
        r = self.s.patch(f"{self.url}/{table}", params=params, json=values, timeout=30)
        _check(r)

    def delete(self, table: str, match: dict) -> None:
        params = {k: f"eq.{v}" for k, v in match.items()}
        r = self.s.delete(f"{self.url}/{table}", params=params, timeout=30)
        _check(r)
