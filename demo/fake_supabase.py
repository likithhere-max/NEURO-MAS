"""A small in-memory stand-in for the parts of Supabase the API uses, FOR DEMO MODE ONLY.

It is not a database. It approximates the access rules (a patient sees their own record, a clinician sees the patients
assigned to them) so the demo behaves sensibly, but the real enforcement is PostgreSQL row-level security, which is
tested separately in backend/tests/local_db. Everything here is lost when the demo server stops.
"""
from __future__ import annotations

import copy
import datetime as dt
import re
import threading
import uuid
from types import SimpleNamespace

from postgrest.exceptions import APIError

# column defaults the real schema provides (backend/scripts/schema_reconstructed.sql)
DEFAULTS = {
    "patients": {"notification_opt_in": True, "user_id": None, "clinician_id": None, "external_ai_consent": False,
                 "external_ai_consent_at": None, "external_ai_consent_by": None},
    "medications": {"active": True, "schedule": None, "adherence_pct_30d": None},
    "longitudinal_metrics": {"window": "unspecified"},
    "alerts": {"status": "open", "acknowledged_by": None, "acknowledged_at": None},
    "actions": {"requires_human_approval": True, "approved_by": None},
}
TIME_COLUMN = {"metric_readings": "recorded_at", "agent_event_log": "timestamp", "audit_events": "timestamp"}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _denied() -> APIError:
    return APIError({"code": "42501", "message": "demo access rule", "hint": None, "details": None})


class Store:
    def __init__(self, tables: dict[str, list[dict]]):
        self.tables = tables
        self.lock = threading.RLock()

    def role_of(self, user_id: str) -> str | None:
        return next((p["role"] for p in self.tables.get("profiles", []) if p["id"] == user_id), None)

    def visible_patients(self, user_id: str) -> set[str]:
        return {p["id"] for p in self.tables.get("patients", [])
                if user_id in (p.get("user_id"), p.get("clinician_id"))}


class Query:
    def __init__(self, store: Store, user_id: str | None, table: str):
        self.store, self.user_id, self.table = store, user_id, table
        self.op, self.payload, self.tests = "select", None, []
        self.sort, self.window, self.one, self.counted = None, None, False, False

    # -- building
    def select(self, *_a, count=None, **_k):
        self.counted = bool(count)
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def upsert(self, payload, on_conflict=None):
        self.op, self.payload, self.key = "upsert", payload, on_conflict
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, column, value):
        self.tests.append(lambda r: r.get(column) == value)
        return self

    def neq(self, column, value):
        self.tests.append(lambda r: r.get(column) != value)
        return self

    def in_(self, column, values):
        allowed = set(values)
        self.tests.append(lambda r: r.get(column) in allowed)
        return self

    def ilike(self, column, pattern):
        parts = [re.escape(p.replace("\\", "")) for p in re.split(r"(?<!\\)%", pattern)]
        rx = re.compile("^" + ".*".join(parts) + "$", re.IGNORECASE)
        self.tests.append(lambda r: bool(rx.match(str(r.get(column) or ""))))
        return self

    def order(self, column, desc=False, **_k):
        self.sort = (column, desc)
        return self

    def limit(self, n, **_k):
        self.window = (0, n)
        return self

    def range(self, start, end):
        self.window = (start, end + 1)
        return self

    def single(self):
        self.one = True
        return self

    # -- access
    def _allowed(self, row: dict) -> bool:
        if self.user_id is None:            # server-side (service role) client
            return True
        if self.table == "profiles":
            return True
        if self.table == "patients":
            return self.user_id in (row.get("user_id"), row.get("clinician_id"))
        if "patient_id" in row:
            return row["patient_id"] in self.store.visible_patients(self.user_id)
        return True

    def execute(self):
        with self.store.lock:
            rows = self.store.tables.setdefault(self.table, [])
            if self.op in ("insert", "upsert"):
                return self._write(rows)
            hits = [r for r in rows if self._allowed(r) and all(t(r) for t in self.tests)]
            if self.op == "update":
                for r in hits:
                    r.update(copy.deepcopy(self.payload))
            elif self.op == "delete":
                self.store.tables[self.table] = [r for r in rows if all(r is not h for h in hits)]
            if self.sort:
                column, desc = self.sort
                hits = sorted(hits, key=lambda r: (r.get(column) is None, str(r.get(column) or "")), reverse=desc)
            total = len(hits)
            if self.window:
                hits = hits[self.window[0]:self.window[1]]
            data = copy.deepcopy(hits)
            if self.one:
                data = data[0] if data else None
            return SimpleNamespace(data=data, count=total if self.counted else None)

    def _write(self, rows):
        stored = []
        for item in self.payload if isinstance(self.payload, list) else [self.payload]:
            row = {**DEFAULTS.get(self.table, {}), **copy.deepcopy(item)}
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault(TIME_COLUMN.get(self.table, "created_at"), now())
            if not self._allowed(row):
                raise _denied()
            existing = next((r for r in rows if r["id"] == row["id"]), None)
            if self.op == "upsert":
                key = getattr(self, "key", None) or "id"
                match = next((r for r in rows if r.get(key) == row.get(key)), None)
                if match:
                    match.update(copy.deepcopy(item))
                    stored.append(match)
                    continue
            elif existing is not None:
                raise APIError({"code": "23505", "message": "duplicate", "hint": None, "details": None})
            rows.append(row)
            stored.append(row)
        return SimpleNamespace(data=copy.deepcopy(stored), count=None)


class Client:
    def __init__(self, store: Store, user_id: str | None = None):
        self.store, self.user_id = store, user_id

    def table(self, name: str) -> Query:
        return Query(self.store, self.user_id, name)

    def rpc(self, name: str, _args: dict):
        # Caregiver linking and vector search live in database functions that demo mode does not imitate.
        raise APIError({"code": "PGRST202", "message": f"{name} is not available in demo mode",
                        "hint": None, "details": None})
